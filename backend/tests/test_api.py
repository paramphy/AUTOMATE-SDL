from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)

def test_health():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_campaign_manager_thorlabs_camera_schema_builds_station_step():
    from app.services_orchestration import parse_experiment_yaml

    source = """schema_version: '2.0'
campaign_id: CAMPAIGN_TEST
experiment_id: EXP_0001
materials:
  elements: [Rh, Os]
  stoichiometry: {}
  areal_density: null
synthesis:
  deposition:
    enabled: false
  post_processing:
    enabled: false
    methods: []
characterization:
  - technique: thorlabs_camera
    enabled: true
"""
    doc, steps = parse_experiment_yaml(source)

    assert doc["experiment_id"] == "EXP_0001"
    assert len(steps) == 1
    assert steps[0]["step_id"] == "THORLABS_CAMERA"
    assert steps[0]["machine_id"] == "SULFURIZATION-PC"
    assert steps[0]["operation"] == "camera.capture"
    assert steps[0]["experiment_name"] == "rgb"
    assert steps[0]["parameters"]["exposure_ms"] == 500.0
    assert steps[0]["parameters"]["gain"] == 0


def test_measurement_mode_does_not_replace_instrument_data_type():
    from app.services_orchestration import parse_experiment_yaml

    source = """\
schema_version: '2.0'
campaign_id: CAMPAIGN_TEST
experiment_id: EXP_0002
materials:
  elements: [Rh, Os]
  stoichiometry: {}
synthesis:
  deposition:
    enabled: false
  post_processing:
    enabled: false
characterization:
  - technique: raman
    enabled: true
    measurement_mode: map
"""
    _, steps = parse_experiment_yaml(source)

    assert len(steps) == 1
    assert steps[0]["experiment_type"] == "raman"
    assert steps[0]["experiment_name"] == "raman"
    assert steps[0]["parameters"]["measurement_mode"] == "map"



def test_task_records_instrument_identity():
    from app.models import Task

    task = Task(
        task_id="task-test-instrument",
        step_id="RAMAN",
        name="Raman measurement",
        instrument_id="RAMAN",
    )

    assert task.instrument_id == "RAMAN"


def test_task_schema_compatibility_adds_instrument_identity():
    from app.database.schema_compat import COLUMNS

    assert COLUMNS["tasks"]["instrument_id"] == "VARCHAR(100)"



def _reservation_test_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.session import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    return engine, session


def _add_reservation_test_machine(db, machine_id="TEST-PC"):
    from app.models import Machine

    machine = Machine(machine_id=machine_id, name=machine_id, status="online")
    db.add(machine)
    db.flush()
    return machine


def _add_reservation_test_task(db, machine_id, instrument_id, status, task_id):
    from app.models import Task

    task = Task(
        task_id=task_id,
        name=task_id,
        status=status,
        machine_id=machine_id,
        instrument_id=instrument_id,
    )
    db.add(task)
    db.commit()
    return task


def test_active_task_reserves_same_instrument_across_experiments():
    from app.services_orchestration import _instrument_is_available

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db)
        _add_reservation_test_task(db, machine.id, "RAMAN", "running", "task-exp-1-raman")

        assert not _instrument_is_available(db, "RAMAN", machine.id)
    finally:
        db.close()
        engine.dispose()


def test_different_instrument_on_same_machine_remains_available():
    from app.services_orchestration import _instrument_is_available

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db, "SULFURIZATION-PC")
        _add_reservation_test_task(db, machine.id, "SULFURIZATION", "running", "task-sulfurization")

        assert _instrument_is_available(db, "THORCAM", machine.id)
    finally:
        db.close()
        engine.dispose()


def test_legacy_active_task_without_instrument_id_reserves_its_machine():
    from app.services_orchestration import _instrument_is_available

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db, "SULFURIZATION-PC")
        _add_reservation_test_task(db, machine.id, None, "running", "legacy-task")

        assert not _instrument_is_available(db, "THORCAM", machine.id)
        assert not _instrument_is_available(db, None, machine.id)
    finally:
        db.close()
        engine.dispose()


def test_active_task_on_another_machine_still_reserves_the_same_instrument():
    from app.services_orchestration import _instrument_is_available

    engine, db = _reservation_test_session()
    try:
        first_machine = _add_reservation_test_machine(db, "RAMAN-PC")
        second_machine = _add_reservation_test_machine(db, "OTHER-PC")
        _add_reservation_test_task(db, first_machine.id, "RAMAN", "running", "task-raman")

        assert not _instrument_is_available(db, "raman", second_machine.id)
    finally:
        db.close()
        engine.dispose()


def test_terminal_task_states_release_instrument_reservation():
    from app.services_orchestration import _instrument_is_available
    from app.models import Task

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db)
        for status in ("completed", "failed", "cancelled"):
            db.query(Task).delete()
            _add_reservation_test_task(db, machine.id, "RAMAN", status, f"task-{status}")
            assert _instrument_is_available(db, "RAMAN", machine.id)
    finally:
        db.close()
        engine.dispose()


def test_pending_and_blocked_tasks_also_reserve_instrument():
    from app.services_orchestration import _instrument_is_available
    from app.models import Task

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db)
        for status in ("pending", "waiting_for_operator", "running", "blocked"):
            db.query(Task).delete()
            _add_reservation_test_task(db, machine.id, "RAMAN", status, f"task-{status}")
            assert not _instrument_is_available(db, "RAMAN", machine.id)
    finally:
        db.close()
        engine.dispose()


def test_unresolved_instrument_reserves_machine_while_task_is_active():
    from app.services_orchestration import _instrument_is_available

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db)
        _add_reservation_test_task(db, machine.id, "RAMAN", "running", "task-known-instrument")

        assert not _instrument_is_available(db, None, machine.id)
    finally:
        db.close()
        engine.dispose()



def test_unidentified_legacy_task_without_machine_id_fails_closed():
    from app.models import Task
    from app.services_orchestration import _instrument_is_available

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db)
        _add_reservation_test_task(db, None, None, "running", "legacy-unmapped-task")

        assert not _instrument_is_available(db, "RAMAN", machine.id)
    finally:
        db.close()
        engine.dispose()


def test_create_next_task_waits_when_instrument_is_reserved(monkeypatch):
    from app import services_orchestration as orchestration
    from app.models import Experiment, Task

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
        _add_reservation_test_task(db, machine.id, "SPUTTERING", "running", "task-exp-1-deposition")

        source_yaml = """\
experiment_id: EXP_0002
description: Reservation test
materials: {}
synthesis:
  deposition:
    enabled: true
    method: sputtering
  post_processing:
    enabled: false
characterization: []
"""
        experiment = Experiment(
            experiment_id="EXP_0002",
            name="EXP_0002",
            status="running",
            source_yaml=source_yaml,
            current_step_index=0,
        )
        db.add(experiment)
        db.flush()

        published_instructions = []
        monkeypatch.setattr(
            orchestration,
            "_atomic_json",
            lambda path, payload: published_instructions.append((path, payload)),
        )

        orchestration._create_next_task(db, experiment)

        assert db.query(Task).filter(Task.experiment_id == experiment.id).count() == 0
        assert experiment.current_step_index == 0
        assert published_instructions == []
    finally:
        db.close()
        engine.dispose()



def test_campaign_controls_apply_to_every_unfinished_experiment():
    from app.models import Campaign, Experiment
    from app.api.v1.endpoints.campaigns import (
        start_campaign,
        pause_campaign,
        resume_campaign,
        stop_campaign,
    )

    engine, db = _reservation_test_session()
    try:
        campaign = Campaign(
            campaign_id="CAMPAIGN_PARALLEL",
            name="Parallel campaign",
            status="imported",
        )
        db.add(campaign)
        db.flush()
        experiments = [
            Experiment(
                experiment_id=f"EXP_PARALLEL_{index}",
                name=f"Experiment {index}",
                campaign_id=campaign.id,
                campaign_order=index,
                status="queued",
                source_yaml="",
            )
            for index in (1, 2, 3)
        ]
        db.add_all(experiments)
        db.commit()

        start_campaign(campaign.campaign_id, db)
        assert [exp.status for exp in experiments] == ["running", "running", "running"]

        pause_campaign(campaign.campaign_id, db)
        assert [exp.status for exp in experiments] == ["paused", "paused", "paused"]

        resume_campaign(campaign.campaign_id, db)
        assert [exp.status for exp in experiments] == ["running", "running", "running"]

        stop_campaign(campaign.campaign_id, db)
        assert [exp.status for exp in experiments] == ["aborted", "aborted", "aborted"]
    finally:
        db.close()
        engine.dispose()


def test_campaign_scheduler_pipelines_experiments_across_instruments(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.session import Base
    from app.models import Campaign, Experiment, Task
    from app import services_orchestration as orchestration

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()

    config = {
        "routes": {
            "sputtering": "DEPOSITION-PC",
            "raman": "RAMAN-PC",
        },
        "operations": {
            "sputtering": "sputtering",
            "raman": "raman",
        },
        "stations": {
            "DEPOSITION-PC": {"instruments": ["SPUTTERING"]},
            "RAMAN-PC": {"instruments": ["RAMAN"]},
        },
        "settings": {"demo_mode_enabled": False},
    }
    monkeypatch.setattr(orchestration, "load_config", lambda: config)
    monkeypatch.setattr(orchestration, "_refresh_demo_heartbeats", lambda: None)
    monkeypatch.setattr(orchestration, "_apply_heartbeat", lambda session: None)
    monkeypatch.setattr(orchestration, "_sync_task_status", lambda session, task: False)
    monkeypatch.setattr(orchestration, "SessionLocal", lambda: db)
    published = []
    monkeypatch.setattr(
        orchestration,
        "_atomic_json",
        lambda path, payload: published.append((path, payload)),
    )

    source_template = """
experiment_id: {experiment_id}
description: Scheduler pipeline test
materials: {{}}
synthesis:
  deposition:
    enabled: true
    method: sputtering
  post_processing:
    enabled: false
characterization:
  - technique: raman
    enabled: true"""
    try:
        campaign = Campaign(
            campaign_id="CAMPAIGN_PIPELINE",
            name="Scheduler pipeline",
            status="running",
            current_experiment_id="EXP_PIPELINE_1",
        )
        db.add(campaign)
        db.flush()
        experiments = [
            Experiment(
                experiment_id=f"EXP_PIPELINE_{index}",
                source_experiment_id=f"EXP_{index}",
                name=f"Experiment {index}",
                campaign_id=campaign.id,
                campaign_order=index,
                status="running",
                source_yaml=source_template.format(experiment_id=f"EXP_PIPELINE_{index}"),
                current_step_index=0,
            )
            for index in (1, 2)
        ]
        db.add_all(experiments)
        db.commit()

        # First tick: both experiments want SPUTTERING, so only the first may claim it.
        orchestration.orchestration_tick()
        tasks = db.query(Task).order_by(Task.id).all()
        assert len(tasks) == 1
        assert tasks[0].instrument_id == "SPUTTERING"
        assert tasks[0].experiment_id == experiments[0].id
        assert experiments[0].current_step_index == 1
        assert experiments[1].current_step_index == 0

        # Once EXP 1 finishes deposition, its Raman task and EXP 2 deposition
        # can be issued in the same tick because they need different instruments.
        tasks[0].status = "completed"
        db.commit()
        orchestration.orchestration_tick()

        tasks = db.query(Task).order_by(Task.id).all()
        issued = {
            (task.experiment_id, task.instrument_id, task.step_id)
            for task in tasks
        }
        refreshed_experiments = (
            db.query(Experiment)
            .filter(Experiment.campaign_id == campaign.id)
            .order_by(Experiment.campaign_order)
            .all()
        )
        assert len(tasks) == 3
        assert (refreshed_experiments[0].id, "RAMAN", "RAMAN") in issued
        assert (refreshed_experiments[1].id, "SPUTTERING", "DEPOSITION") in issued
        assert refreshed_experiments[0].current_step_index == 2
        assert refreshed_experiments[1].current_step_index == 1
        assert len(published) == 3
    finally:
        db.close()
        engine.dispose()
