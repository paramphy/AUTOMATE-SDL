"""Explicit demo station simulator. It never operates real instruments."""
from datetime import datetime, timezone
import json
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.core.config import APP_CONFIG, SHARED_ROOT, STATUS_DIRECTORY, HEARTBEAT_DIRECTORY
from app.models import Machine, Instrument, Experiment, Task
from app.services_orchestration import _atomic_json

router = APIRouter()
DEMO_MACHINE = "DEMO-PC"
DEMO_INSTRUMENT = "DEMO-INSTRUMENT"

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

def _write_status(task: Task, state: str, detail: str, output_files=None):
    machine = task.machine.machine_id if task.machine else DEMO_MACHINE
    experiment_id = task.experiment.experiment_id if task.experiment else "DEMO-ORCH-001"
    payload = {
        "protocol_version": "1.0", "task_id": task.task_id,
        "experiment_id": experiment_id,
        "step_id": task.step_id, "machine_id": machine,
        "state": state, "detail": detail, "updated_at": _now(),
    }
    if state == "running": payload["started_at"] = _now()
    if state == "completed":
        payload["completed_at"] = _now()
        payload["output_files"] = output_files or [f"data/DEMO-ORCH-001/{task.step_id.lower()}/demo_result.json"]
    _atomic_json(SHARED_ROOT / STATUS_DIRECTORY / machine / f"{task.task_id}.json", payload)

@router.post('/setup')
def setup_demo(db: Session = Depends(get_db)):
    if not APP_CONFIG.get("settings", {}).get("demo_mode_enabled", True):
        raise HTTPException(404, "Demo simulator is disabled in orchestration_config.yaml.")
    machine = db.query(Machine).filter_by(machine_id=DEMO_MACHINE).first()
    if not machine:
        machine = Machine(machine_id=DEMO_MACHINE, name="Demo Machine", description="Software-only orchestration simulator", location="Simulation", status="unknown")
        db.add(machine); db.flush()
    instrument = db.query(Instrument).filter_by(instrument_id=DEMO_INSTRUMENT).first()
    if not instrument:
        instrument = Instrument(instrument_id=DEMO_INSTRUMENT, name="Demo Instrument", instrument_type="Simulation", status="unknown", machine_id=machine.id)
        db.add(instrument)
    prior_runs = db.query(Experiment).filter(Experiment.experiment_id.like("DEMO-ORCH-%")).count()
    experiment_id = f"DEMO-ORCH-{prior_runs + 1:03d}"
    demo_yaml = DEMO_YAML.replace("DEMO-ORCH-001", experiment_id)
    # Publish independent machine and instrument heartbeats. The demo heartbeat
    # refresher in orchestration_tick keeps these alive while the backend runs.
    hb = SHARED_ROOT / HEARTBEAT_DIRECTORY
    _atomic_json(hb / "machines" / f"{DEMO_MACHINE}.json", {"timestamp": _now(), "alive": True})
    _atomic_json(hb / "instruments" / f"{DEMO_INSTRUMENT}.json", {"timestamp": _now(), "alive": True})
    from app.services_orchestration import parse_experiment_yaml
    doc, _ = parse_experiment_yaml(demo_yaml)
    exp = Experiment(experiment_id=doc["experiment_id"], name=doc["description"], status="ready", source_yaml=demo_yaml, data_path=f"data/{doc['experiment_id']}", control_command="run", current_step_index=0)
    db.add(exp); db.commit(); db.refresh(exp)
    (SHARED_ROOT / "experiments").mkdir(parents=True, exist_ok=True)
    (SHARED_ROOT / "experiments" / f"{exp.experiment_id}.yaml").write_text(demo_yaml, encoding="utf-8")
    return {"message": "Demo machine, instrument and experiment created.", "machine_id": DEMO_MACHINE, "instrument_id": DEMO_INSTRUMENT, "experiment_id": exp.experiment_id}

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
    output = f"data/{experiment_id}/{(task.step_id or 'step').lower()}/demo_result.json"
    _write_status(task, "completed", "demo_operation_completed", [output])
    outpath = SHARED_ROOT / output
    _atomic_json(outpath, {"simulated": True, "task_id": task.task_id, "completed_at": _now(), "result": "Demo operation successful"})
    return {"message": "Demo completion reported; orchestrator will issue the next step if allowed."}
