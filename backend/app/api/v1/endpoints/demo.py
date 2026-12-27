"""Explicit demo station simulator. It never operates real instruments."""
from datetime import datetime, timezone
import json
import uuid
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.core.config import APP_CONFIG, SHARED_ROOT, STATUS_DIRECTORY, HEARTBEAT_DIRECTORY
from app.models import Campaign, Machine, Instrument, Experiment, Task
from app.services_orchestration import _atomic_json, OUTPUT_DIRECTORY, safe_data_folder_name

router = APIRouter()
DEMO_MACHINE = "DEMO-PC"
DEMO_INSTRUMENT = "DEMO-INSTRUMENT"
DEMO_INSTRUMENT_A = "DEMO-INSTRUMENT-A"
DEMO_INSTRUMENT_B = "DEMO-INSTRUMENT-B"
DEMO_PARALLEL_INSTRUMENTS = (DEMO_INSTRUMENT_A, DEMO_INSTRUMENT_B)

DEMO_YAML = '''experiment_id: DEMO-ORCH-001
description: Orchestration demonstration experiment
materials:
  elements: [Cu, Zn, Sn]
  stoichiometry: {Cu: 1.0, Zn: 1.0, Sn: 1.0}
synthesis:
  deposition:
    enabled: false
  post_processing:
    enabled: false
characterization:
  - technique: demo_measurement
    enabled: true
    measurement_mode: simulated
  - technique: demo_analysis
    enabled: true
    analysis_mode: simulated
'''

def _now():
    return datetime.now(timezone.utc).isoformat()


def _ensure_demo_machine(db: Session, instrument_ids: tuple[str, ...]):
    machine = db.query(Machine).filter_by(machine_id=DEMO_MACHINE).first()
    if machine is None:
        machine = Machine(
            machine_id=DEMO_MACHINE,
            name="Demo Machine",
            description="Software-only orchestration simulator",
            location="Simulation",
            status="unknown",
        )
        db.add(machine)
        db.flush()

    for instrument_id in instrument_ids:
        instrument = db.query(Instrument).filter_by(instrument_id=instrument_id).first()
        if instrument is None:
            instrument = Instrument(
                instrument_id=instrument_id,
                name=instrument_id.replace("-", " ").title(),
                instrument_type="Simulation",
                status="unknown",
                machine_id=machine.id,
            )
            db.add(instrument)
        else:
            instrument.machine_id = machine.id
    return machine


def _publish_demo_heartbeats(instrument_ids: tuple[str, ...]):
    heartbeat_root = SHARED_ROOT / HEARTBEAT_DIRECTORY
    _atomic_json(
        heartbeat_root / "machines" / f"{DEMO_MACHINE}.json",
        {"timestamp": _now(), "alive": True},
    )
    _atomic_json(
        heartbeat_root / "stations" / "DEMO_SIMULATOR.json",
        {
            "station_id": "DEMO_SIMULATOR",
            "machine_id": DEMO_MACHINE,
            "timestamp": _now(),
            "alive": True,
            "state": "online",
        },
    )
    for instrument_id in instrument_ids:
        _atomic_json(
            heartbeat_root / "instruments" / f"{instrument_id}.json",
            {"timestamp": _now(), "alive": True},
        )


def _parallel_experiment_yaml(campaign_id: str, experiment_id: str, instrument_id: str) -> str:
    return f'''campaign_id: {campaign_id}
experiment_id: {experiment_id}
description: Parallel scheduler simulation on {instrument_id}
materials: {{}}
synthesis:
  deposition:
    enabled: false
  post_processing:
    enabled: false
characterization:
  - technique: demo_measurement
    enabled: true
    station_id: DEMO_SIMULATOR
    instrument_id: {instrument_id}
    experiment_type: demo_measurement
    experiment_name: Simulated measurement
    measurement_mode: simulated
'''

def _write_status(task: Task, state: str, detail: str, output_files=None):
    machine = task.machine.machine_id if task.machine else DEMO_MACHINE
    experiment_id = task.experiment.experiment_id if task.experiment else "DEMO-ORCH-001"
    payload = {
        "protocol_version": "1.0", "task_id": task.task_id,
        "experiment_id": experiment_id,
        "step_id": task.step_id, "machine_id": machine,
        "station_id": task.station_id or "DEMO_SIMULATOR",
        "state": state, "detail": detail, "updated_at": _now(),
    }
    if state == "running": payload["started_at"] = _now()
    if state == "completed":
        payload["completed_at"] = _now()
        payload["output_files"] = output_files or [f"data/DEMO-ORCH-001/{task.step_id.lower()}/demo_result.json"]
    _atomic_json(SHARED_ROOT / STATUS_DIRECTORY / (task.station_id or "DEMO_SIMULATOR") / f"{task.task_id}.json", payload)

@router.post('/setup')
def setup_demo(db: Session = Depends(get_db)):
    if not APP_CONFIG.get("settings", {}).get("demo_mode_enabled", True):
        raise HTTPException(404, "Demo simulator is disabled in orchestration_config.yaml.")
    _ensure_demo_machine(db, (DEMO_INSTRUMENT,))
    prior_runs = db.query(Experiment).filter(Experiment.experiment_id.like("DEMO-ORCH-%")).count()
    experiment_id = f"DEMO-ORCH-{prior_runs + 1:03d}"
    demo_yaml = DEMO_YAML.replace("DEMO-ORCH-001", experiment_id)
    # Publish independent machine and instrument heartbeats. The demo heartbeat
    # refresher in orchestration_tick keeps these alive while the backend runs.
    _publish_demo_heartbeats((DEMO_INSTRUMENT,))
    from app.services_orchestration import parse_experiment_yaml
    doc, _ = parse_experiment_yaml(demo_yaml)
    demo_folder = (
        f"{safe_data_folder_name(doc['description'], experiment_id)}__{experiment_id}"
    )
    exp = Experiment(
        experiment_id=doc["experiment_id"],
        name=doc["description"],
        status="ready",
        source_yaml=demo_yaml,
        data_path=(Path(OUTPUT_DIRECTORY) / "standalone" / demo_folder).as_posix(),
        control_command="run",
        current_step_index=0,
    )
    db.add(exp); db.commit(); db.refresh(exp)
    (SHARED_ROOT / "experiments").mkdir(parents=True, exist_ok=True)
    (SHARED_ROOT / "experiments" / f"{exp.experiment_id}.yaml").write_text(demo_yaml, encoding="utf-8")
    return {"message": "Demo machine, instrument and experiment created.", "machine_id": DEMO_MACHINE, "instrument_id": DEMO_INSTRUMENT, "experiment_id": exp.experiment_id}


@router.post('/campaign')
def setup_parallel_demo_campaign(db: Session = Depends(get_db)):
    """Create a campaign that demonstrates parallel dispatch and instrument hand-off."""
    if not APP_CONFIG.get("settings", {}).get("demo_mode_enabled", True):
        raise HTTPException(404, "Demo simulator is disabled in orchestration_config.yaml.")

    _ensure_demo_machine(db, (DEMO_INSTRUMENT, *DEMO_PARALLEL_INSTRUMENTS))
    _publish_demo_heartbeats((DEMO_INSTRUMENT, *DEMO_PARALLEL_INSTRUMENTS))

    campaign_id = f"DEMO-PARALLEL-{uuid.uuid4().hex[:8].upper()}"
    campaign = Campaign(
        campaign_id=campaign_id,
        source_campaign_id=campaign_id,
        run_number=1,
        name="Parallel demo campaign",
        description=(
            "Three simulated experiments share two virtual instruments. The first two "
            "can run in parallel; the third waits for instrument A to be released."
        ),
        status="imported",
        failure_policy="pause",
    )
    db.add(campaign)
    db.flush()

    slots = (
        (1, DEMO_INSTRUMENT_A, "Parallel experiment 1 — instrument A"),
        (2, DEMO_INSTRUMENT_B, "Parallel experiment 2 — instrument B"),
        (3, DEMO_INSTRUMENT_A, "Waiting experiment 3 — reuses instrument A"),
    )
    experiments = []
    campaign_data_folder = (
        f"{safe_data_folder_name(campaign.name, campaign_id)}__{campaign_id}"
    )
    for order, instrument_id, name in slots:
        experiment_id = f"{campaign_id}-EXP-{order:02d}"
        experiment_folder = safe_data_folder_name(name, experiment_id)
        source_yaml = _parallel_experiment_yaml(campaign_id, experiment_id, instrument_id)
        experiment = Experiment(
            experiment_id=experiment_id,
            source_experiment_id=f"DEMO-EXP-{order:03d}",
            name=name,
            campaign_id=campaign.id,
            campaign_order=order,
            status="queued",
            data_path=(
                Path(OUTPUT_DIRECTORY) / campaign_data_folder / experiment_folder
            ).as_posix(),
            source_yaml=source_yaml,
            control_command="run",
            current_step_index=0,
        )
        db.add(experiment)
        experiments.append((experiment, source_yaml))

    campaign.current_experiment_id = experiments[0][0].experiment_id
    db.commit()

    experiment_root = SHARED_ROOT / "experiments"
    experiment_root.mkdir(parents=True, exist_ok=True)
    for experiment, source_yaml in experiments:
        (experiment_root / f"{experiment.experiment_id}.yaml").write_text(
            source_yaml, encoding="utf-8"
        )

    return {
        "message": "Parallel demo campaign created. Start it to issue the first two tasks.",
        "campaign_id": campaign.campaign_id,
        "experiment_ids": [experiment.experiment_id for experiment, _ in experiments],
        "instrument_ids": list(DEMO_PARALLEL_INSTRUMENTS),
        "parallel_task_count": 2,
        "waiting_experiment_id": experiments[2][0].experiment_id,
    }

@router.post('/tasks/{task_id}/confirm')
def confirm_demo_task(task_id: str, db: Session = Depends(get_db)):
    if not APP_CONFIG.get("settings", {}).get("demo_mode_enabled", True):
        raise HTTPException(404, "Demo simulator is disabled in orchestration_config.yaml.")
    task = db.query(Task).filter_by(task_id=task_id).first()
    if not task or not task.machine or task.machine.machine_id != DEMO_MACHINE:
        raise HTTPException(404, "Demo task not found")
    if task.status != "pending": raise HTTPException(409, f"Only pending demo tasks can be confirmed (current: {task.status}).")
    _write_status(task, "running", "demo_user_confirmed_sample_loaded")
    return {"message": "Demo station confirmed sample loading; task will report running on the next monitor cycle."}

@router.post('/tasks/{task_id}/complete')
def complete_demo_task(task_id: str, db: Session = Depends(get_db)):
    if not APP_CONFIG.get("settings", {}).get("demo_mode_enabled", True):
        raise HTTPException(404, "Demo simulator is disabled in orchestration_config.yaml.")
    task = db.query(Task).filter_by(task_id=task_id).first()
    if not task or not task.machine or task.machine.machine_id != DEMO_MACHINE:
        raise HTTPException(404, "Demo task not found")
    if task.status != "running": raise HTTPException(409, f"Only running demo tasks can be completed (current: {task.status}).")
    experiment_id = task.experiment.experiment_id if task.experiment else "DEMO-ORCH-001"
    destination = (task.destination or f"data/{experiment_id}/{(task.step_id or 'step').lower()}").rstrip("/")
    output = f"{destination}/demo_result.json"
    _write_status(task, "completed", "demo_operation_completed", [output])
    outpath = SHARED_ROOT / output
    _atomic_json(outpath, {"simulated": True, "task_id": task.task_id, "completed_at": _now(), "result": "Demo operation successful"})
    return {"message": "Demo completion reported; orchestrator will issue the next step if allowed."}
