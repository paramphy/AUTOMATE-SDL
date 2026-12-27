from datetime import datetime, timezone
import json

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.session import Base
from app.models import Campaign, Experiment, Instrument, Machine, Task


def _session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )
    return engine, factory()


def test_repeated_thorcam_step_resolves_instrument_from_canonical_technique(monkeypatch):
    from app import services_orchestration as orchestration

    config = {
        "stations": {
            "SULFURIZATION": {
                "machine_id": "SULFURIZATION-PC",
                "instruments": ["SULFURIZATION"],
            },
            "THORCAM": {
                "machine_id": "SULFURIZATION-PC",
                "instruments": ["THORCAM"],
            }
        }
    }
    monkeypatch.setattr(orchestration, "load_config", lambda: config)

    step = {
        "step_id": "THORLABS_CAMERA_02",
        "operation": "camera.capture",
        "machine_id": "SULFURIZATION-PC",
        "station_id": "THORCAM",
    }
    assert orchestration._resolve_step_instrument(step) == "THORCAM"


def test_unresolved_instrument_is_not_silently_accepted(monkeypatch):
    from app import services_orchestration as orchestration

    config = {
        "stations": {
            "SULFURIZATION-PC": {
                "instruments": ["SULFURIZATION", "THORCAM"],
            }
        }
    }
    monkeypatch.setattr(orchestration, "load_config", lambda: config)

    step = {
        "step_id": "UNKNOWN_TECHNIQUE_02",
        "operation": "unknown.operation",
        "machine_id": "SULFURIZATION-PC",
    }
    assert orchestration._resolve_step_instrument(step) is None


def test_stop_compare_and_set_does_not_cancel_after_dispatch_claim_wins(monkeypatch, tmp_path):
    from app import services_orchestration as orchestration

    engine, db = _session()
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "INSTRUCTION_DIRECTORY", "instructions")
    monkeypatch.setattr(orchestration, "STATUS_DIRECTORY", "status")
    try:
        machine = Machine(machine_id="TEST-PC", name="Test PC")
        db.add(machine)
        db.flush()
        task = Task(
            task_id="task-stop-dispatch-race",
            name="Dispatch race",
            status="dispatch_pending",
            machine_id=machine.id,
            instrument_id="THORCAM",
        )
        db.add(task)
        db.commit()

        # Simulate the dispatcher's winning compare-and-set before Stop updates.
        db.query(Task).filter_by(id=task.id).update(
            {"status": "dispatching"},
            synchronize_session=False,
        )
        db.commit()
        db.refresh(task)

        assert not orchestration.cancel_unissued_task(
            db,
            task,
            "test_stop",
            "Must not cancel an in-flight dispatch.",
        )
        db.refresh(task)
        assert task.status == "dispatching"
    finally:
        db.close()
        engine.dispose()


def test_dispatch_recovery_quarantines_duplicate_unclaimed_instruction(monkeypatch, tmp_path):
    from app import services_orchestration as orchestration

    engine, db = _session()
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(orchestration, "SessionLocal", factory)
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "INSTRUCTION_DIRECTORY", "instructions")
    monkeypatch.setattr(orchestration, "STATUS_DIRECTORY", "status")
    try:
        machine = Machine(machine_id="TEST-PC", name="Test PC")
        db.add(machine)
        db.flush()
        experiment = Experiment(
            experiment_id="EXP_DUPLICATE_DISPATCH",
            name="Duplicate dispatch",
            status="running",
            source_yaml="",
        )
        db.add(experiment)
        db.flush()
        task = Task(
            task_id="task-duplicate-dispatch",
            name="Task with duplicate files",
            status="dispatching",
            machine_id=machine.id,
            instrument_id="THORCAM",
            experiment_id=experiment.id,
        )
        db.add(task)
        db.commit()

        inbox = tmp_path / "instructions" / "TEST-PC"
        inbox.mkdir(parents=True)
        instruction = inbox / "task-duplicate-dispatch.json"
        claimed = inbox / "task-duplicate-dispatch.json.claimed"
        instruction.write_text('{"task_id":"task-duplicate-dispatch","copy":"unclaimed"}')
        claimed.write_text('{"task_id":"task-duplicate-dispatch","copy":"claimed"}')

        orchestration._dispatch_pending_instructions()

        db.refresh(task)
        assert task.status == "pending"
        assert not instruction.exists()
        assert claimed.exists()
        assert (inbox / "task-duplicate-dispatch.json.duplicate").exists()
        assert not list(inbox.glob("task-*.json"))
    finally:
        db.close()
        engine.dispose()


@pytest.mark.parametrize("task_status", ["pending", "waiting_for_operator", "running"])
def test_mark_failed_accepts_recoverable_tasks_when_heartbeat_reports_other_task(
    monkeypatch, tmp_path, task_status
):
    from app.api.v1.endpoints import tasks as task_api
    from app.api.v1.endpoints.tasks import MarkTaskFailedRequest

    engine, db = _session()
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(task_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(task_api, "HEARTBEAT_DIRECTORY", "heartbeat")
    monkeypatch.setattr(task_api, "INSTRUCTION_DIRECTORY", "instructions")
    try:
        machine = Machine(machine_id="TEST-PC", name="Test PC")
        db.add(machine)
        db.flush()
        instrument = Instrument(
            instrument_id="THORCAM",
            name="ThorCam",
            status="online",
            is_alive=True,
            last_heartbeat=now,
            machine_id=machine.id,
        )
        db.add(instrument)
        task = Task(
            task_id="task-recovery-test",
            name="Recoverable capture",
            status=task_status,
            machine_id=machine.id,
            instrument_id="THORCAM",
        )
        db.add(task)
        db.commit()

        heartbeat_path = tmp_path / "heartbeat" / "instruments" / "THORCAM.json"
        heartbeat_path.parent.mkdir(parents=True)
        heartbeat_path.write_text(json.dumps({
            "instrument_id": "THORCAM",
            "state": "ready",
            "updated_at": now.isoformat(),
            "current_task_id": None,
        }))

        inbox = tmp_path / "instructions" / "TEST-PC"
        inbox.mkdir(parents=True)
        instruction = inbox / "task-recovery-test.json"
        instruction.write_text('{"task_id":"task-recovery-test"}')
        if task_status == "waiting_for_operator":
            instruction.with_name(instruction.name + ".claimed").write_text(
                '{"task_id":"task-recovery-test"}'
            )

        result = task_api.mark_task_failed(
            "task-recovery-test",
            MarkTaskFailedRequest(
                instrument_checked=True,
                note="Checked the instrument and confirmed it is idle.",
            ),
            db,
        )

        assert result["status"] == "failed"
        assert task.status == "failed"
        assert not instruction.exists()
        assert instruction.with_name(instruction.name + ".cancelled").exists()
    finally:
        db.close()
        engine.dispose()


def test_mark_failed_refuses_when_heartbeat_still_reports_same_task(monkeypatch, tmp_path):
    from app.api.v1.endpoints import tasks as task_api
    from app.api.v1.endpoints.tasks import MarkTaskFailedRequest

    engine, db = _session()
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(task_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(task_api, "HEARTBEAT_DIRECTORY", "heartbeat")
    try:
        machine = Machine(machine_id="TEST-PC", name="Test PC")
        db.add(machine)
        db.flush()
        db.add(Instrument(
            instrument_id="THORCAM",
            name="ThorCam",
            status="online",
            is_alive=True,
            last_heartbeat=now,
            machine_id=machine.id,
        ))
        task = Task(
            task_id="task-current",
            name="Currently active capture",
            status="waiting_for_operator",
            machine_id=machine.id,
            instrument_id="THORCAM",
        )
        db.add(task)
        db.commit()

        heartbeat_path = tmp_path / "heartbeat" / "instruments" / "THORCAM.json"
        heartbeat_path.parent.mkdir(parents=True)
        heartbeat_path.write_text(json.dumps({
            "instrument_id": "THORCAM",
            "state": "waiting_for_operator",
            "updated_at": now.isoformat(),
            "current_task_id": "task-current",
        }))

        with pytest.raises(HTTPException) as exc:
            task_api.mark_task_failed(
                "task-current",
                MarkTaskFailedRequest(
                    instrument_checked=True,
                    note="Checked the instrument.",
                ),
                db,
            )
        assert exc.value.status_code == 409
        assert db.query(Task).filter_by(task_id="task-current").one().status == "waiting_for_operator"
    finally:
        db.close()
        engine.dispose()


def test_campaign_retry_can_retry_scheduler_error_without_failed_task():
    from app.api.v1.endpoints.campaigns import retry_experiment

    engine, db = _session()
    try:
        campaign = Campaign(
            campaign_id="CMP_SCHEDULER_RETRY",
            name="Scheduler retry",
            status="needs_attention",
            failure_policy="pause",
            current_experiment_id="EXP_SCHEDULER_RETRY",
        )
        db.add(campaign)
        db.flush()
        experiment = Experiment(
            experiment_id="EXP_SCHEDULER_RETRY",
            name="Scheduler retry experiment",
            campaign_id=campaign.id,
            campaign_order=1,
            status="needs_attention",
            current_step_index=1,
            scheduler_error="ValueError: station route could not be resolved",
            source_yaml="",
        )
        db.add(experiment)
        db.commit()

        result = retry_experiment(
            "CMP_SCHEDULER_RETRY",
            "EXP_SCHEDULER_RETRY",
            db,
        )

        db.refresh(experiment)
        db.refresh(campaign)
        assert experiment.status == "running"
        assert experiment.retry_step_index is None
        assert experiment.scheduler_error == "ValueError: station route could not be resolved"
        assert campaign.status == "running"
        assert result.get("current_failure") is None
    finally:
        db.close()
        engine.dispose()



def test_checked_in_technique_map_resolves_demo_and_thermodynamic_steps(monkeypatch):
    from copy import deepcopy

    from app.core.config import APP_CONFIG
    from app import services_orchestration as orchestration

    config = deepcopy(APP_CONFIG)
    config.setdefault("settings", {})["demo_mode_enabled"] = True
    monkeypatch.setattr(orchestration, "load_config", lambda: config)

    source = """\
experiment_id: EXP_CONFIG_MAPPING
materials: {}
synthesis:
  deposition:
    enabled: false
  post_processing:
    enabled: false
characterization:
  - technique: demo_measurement
    enabled: true
  - technique: demo_analysis
    enabled: true
  - technique: demo_measurement
    enabled: true
    machine_id: DEMO-PC
    instrument_id: DEMO-INSTRUMENT-A
  - technique: demo_measurement
    enabled: true
    machine_id: DEMO-PC
    instrument_id: DEMO-INSTRUMENT-B
  - technique: thermodynamic_database_generation
    enabled: true
"""

    _, steps = orchestration.parse_experiment_yaml(source)
    assert [orchestration._resolve_step_instrument(step) for step in steps] == [
        "DEMO-INSTRUMENT",
        "DEMO-INSTRUMENT",
        "DEMO-INSTRUMENT-A",
        "DEMO-INSTRUMENT-B",
        "THERMODYNAMIC_DATABASE_GENERATOR",
    ]


def test_import_validation_rejects_a_technique_mapped_to_another_station_instrument(monkeypatch):
    from app import services_orchestration as orchestration

    config = {
        "routes": {
            "sputtering": "DEPOSITION-PC",
            "demo_measurement": "DEMO-PC",
        },
        "operations": {
            "sputtering": "sputtering",
            "demo_measurement": "demo_measurement",
        },
        "technique_instruments": {
            "sputtering": "SPUTTERING",
            "demo_measurement": "NOT-REGISTERED",
        },
        "stations": {
            "DEPOSITION-PC": {"instruments": ["SPUTTERING"]},
            "DEMO-PC": {"instruments": ["DEMO-INSTRUMENT"]},
        },
        "settings": {"demo_mode_enabled": True},
    }
    monkeypatch.setattr(orchestration, "load_config", lambda: config)

    source = """\
experiment_id: EXP_BAD_INSTRUMENT_MAPPING
materials: {}
synthesis:
  deposition:
    enabled: true
    method: sputtering
  post_processing:
    enabled: false
characterization:
  - technique: demo_measurement
    enabled: true
"""

    _, steps = orchestration.parse_experiment_yaml(source)
    with pytest.raises(ValueError, match="No configured instrument matches workflow technique"):
        orchestration.validate_step_instruments(steps)


@pytest.mark.parametrize("retry_path", ["campaign", "standalone"])
def test_second_retry_after_scheduler_error_resends_failed_final_step(
    monkeypatch, tmp_path, retry_path
):
    from app import services_orchestration as orchestration
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints import experiments as experiment_api

    engine, db = _session()
    config = {
        "routes": {
            "sputtering": "DEPOSITION-PC",
            "sulfurization": "SULFURIZATION-PC",
        },
        "operations": {
            "sputtering": "sputtering",
            "sulfurization": "sulfurization",
        },
        "technique_instruments": {
            "sputtering": "SPUTTERING",
            "sulfurization": "SULFURIZATION",
        },
        "stations": {
            "DEPOSITION-PC": {"instruments": ["SPUTTERING"]},
            "SULFURIZATION-PC": {"instruments": ["SULFURIZATION"]},
        },
        "settings": {"demo_mode_enabled": False},
    }
    monkeypatch.setattr(orchestration, "load_config", lambda: config)
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")
    monkeypatch.setattr(
        orchestration, "_station_is_ready", lambda db, station_id, machine_id, instrument_id: True
    )

    try:
        deposition_machine = Machine(machine_id="DEPOSITION-PC", name="Deposition PC")
        sulfurization_machine = Machine(machine_id="SULFURIZATION-PC", name="Sulfurization PC")
        db.add_all([deposition_machine, sulfurization_machine])
        db.flush()

        campaign = None
        if retry_path == "campaign":
            campaign = Campaign(
                campaign_id="CMP_SECOND_RETRY",
                name="Second retry",
                status="needs_attention",
                failure_policy="pause",
                current_experiment_id="EXP_SECOND_RETRY",
            )
            db.add(campaign)
            db.flush()

        source_yaml = """\
experiment_id: EXP_SECOND_RETRY
materials: {}
synthesis:
  deposition:
    enabled: true
    method: sputtering
  post_processing:
    enabled: true
    method: sulfurization
characterization: []
"""
        experiment = Experiment(
            experiment_id="EXP_SECOND_RETRY",
            name="Second retry regression",
            campaign_id=campaign.id if campaign else None,
            campaign_order=1 if campaign else None,
            status="needs_attention",
            current_step_index=2,
            retry_step_index=1,
            scheduler_error="ConnectionError: temporary scheduling failure",
            data_path="data/EXP_SECOND_RETRY",
            source_yaml=source_yaml,
        )
        db.add(experiment)
        db.flush()

        failed_task = Task(
            task_id="task-EXP_SECOND_RETRY-002-failed",
            step_id="POST_PROCESSING",
            name="Sulfurization",
            status="failed",
            machine_id=sulfurization_machine.id,
            instrument_id="SULFURIZATION",
            experiment_id=experiment.id,
        )
        db.add(failed_task)
        db.commit()

        if retry_path == "campaign":
            campaign_api.retry_experiment(
                "CMP_SECOND_RETRY", "EXP_SECOND_RETRY", db
            )
        else:
            experiment_api.retry("EXP_SECOND_RETRY", db)

        db.refresh(experiment)
        assert experiment.status == "running"
        # The second Retry must not overwrite the first Retry's target (step 1).
        assert experiment.retry_step_index == 1

        assert orchestration._safe_create_next_task(db, experiment)
        db.flush()
        retried_task = (
            db.query(Task)
            .filter(Task.experiment_id == experiment.id)
            .order_by(Task.id.desc())
            .first()
        )
        assert retried_task.task_id != failed_task.task_id
        assert retried_task.step_id == "POST_PROCESSING"
        assert retried_task.status == "dispatch_pending"
        assert experiment.status == "running"
        assert experiment.retry_step_index is None
        assert experiment.current_step_index == 2
    finally:
        db.close()
        engine.dispose()
