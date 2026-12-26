from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)

def test_health():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_password_hash_is_salted_and_verified():
    from app.core.auth import hash_password, verify_password

    first_hash = hash_password("SDL")
    second_hash = hash_password("SDL")

    assert first_hash != second_hash
    assert verify_password("SDL", first_hash)
    assert not verify_password("wrong", first_hash)


def test_local_sdl_login_protects_api_and_records_actions():
    from fastapi.testclient import TestClient
    from app.database.session import SessionLocal
    from app.models import AuditLog

    with TestClient(app) as test_client:
        # Health and login remain public; operational endpoints do not.
        assert test_client.get("/api/v1/health").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 401
        assert test_client.post(
            "/api/v1/auth/login",
            json={"username": "SDL", "password": "not-the-password"},
        ).status_code == 401

        response = test_client.post(
            "/api/v1/auth/login",
            json={"username": "SDL", "password": "SDL"},
        )
        assert response.status_code == 200
        assert response.json()["user"]["username"] == "SDL"
        assert "httponly" in response.headers.get("set-cookie", "").lower()
        assert test_client.get("/api/v1/auth/me").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 200

        # An authenticated attempt is attributable even when the requested
        # resource does not exist and the endpoint responds with a 404.
        action = test_client.post("/api/v1/experiments/NO_SUCH_EXPERIMENT/start")
        assert action.status_code == 404

        db = SessionLocal()
        try:
            audit = (
                db.query(AuditLog)
                .filter_by(
                    username="SDL",
                    method="POST",
                    path="/api/v1/experiments/NO_SUCH_EXPERIMENT/start",
                )
                .order_by(AuditLog.id.desc())
                .first()
            )
            assert audit is not None
            assert audit.status_code == 404
        finally:
            db.close()

        assert test_client.post("/api/v1/auth/logout").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 401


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
        for status in ("waiting_for_station", "pending", "waiting_for_operator", "running", "blocked"):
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
        reopen_campaign,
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
        assert [exp.status for exp in experiments] == ["stopped", "stopped", "stopped"]
        reopen_campaign(campaign.campaign_id, db)
        assert campaign.status == "paused"
        assert [exp.status for exp in experiments] == ["paused", "paused", "paused"]
        resume_campaign(campaign.campaign_id, db)
        assert campaign.status == "running"
        assert [exp.status for exp in experiments] == ["running", "running", "running"]
    finally:
        db.close()
        engine.dispose()


def test_create_next_task_waits_for_station_heartbeat_then_issues(monkeypatch, tmp_path):
    from app import services_orchestration as orchestration
    from app.models import Experiment, Instrument, Task

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
        machine.is_online = False
        instrument = Instrument(
            instrument_id="SPUTTERING",
            name="Sputtering",
            status="offline",
            is_alive=False,
            machine_id=machine.id,
        )
        db.add(instrument)
        db.flush()

        config = {
            "routes": {"sputtering": "DEPOSITION-PC"},
            "operations": {"sputtering": "sputtering"},
            "stations": {"DEPOSITION-PC": {"instruments": ["SPUTTERING"]}},
            "settings": {"demo_mode_enabled": False},
        }
        monkeypatch.setattr(orchestration, "load_config", lambda: config)
        monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
        monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")
        monkeypatch.setattr(orchestration, "INSTRUCTION_DIRECTORY", "instructions")
        published = []
        monkeypatch.setattr(
            orchestration,
            "_atomic_json",
            lambda path, payload: published.append((path, payload)),
        )

        source_yaml = """\
experiment_id: EXP_WAITING_FOR_STATION
description: Waiting for station test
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
            experiment_id="EXP_WAITING_FOR_STATION",
            name="Waiting for station",
            status="running",
            source_yaml=source_yaml,
            data_path=str(tmp_path / "data" / "EXP_WAITING_FOR_STATION"),
            current_step_index=0,
        )
        db.add(experiment)
        db.flush()

        # An empty folder from a previous failed capture must not block retry.
        empty_output = orchestration._destination_path(
            orchestration._task_output_destination(experiment, "deposition")
        )
        empty_output.mkdir(parents=True, exist_ok=True)

        orchestration._create_next_task(db, experiment)
        task = db.query(Task).filter_by(experiment_id=experiment.id).one()
        assert task.status == "waiting_for_station"
        assert published == []

        # Once both fresh heartbeat states are present, the task is published.
        machine.is_online = True
        instrument.is_alive = True
        instrument.status = "online"
        orchestration._create_next_task(db, experiment)

        assert task.status == "pending"
        assert len(published) == 1
        assert published[0][1]["instrument_id"] == "SPUTTERING"
    finally:
        db.close()
        engine.dispose()


def test_campaign_scheduler_pipelines_experiments_across_instruments(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.session import Base
    from app.models import Campaign, Experiment, Instrument, Machine, Task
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

        # Scheduler tests represent live stations: task issuance now requires
        # both machine and instrument heartbeat state to be fresh/online.
        for machine_id, instrument_id in (
            ("DEPOSITION-PC", "SPUTTERING"),
            ("RAMAN-PC", "RAMAN"),
        ):
            machine = Machine(
                machine_id=machine_id,
                name=machine_id,
                status="online",
                is_online=True,
            )
            db.add(machine)
            db.flush()
            db.add(
                Instrument(
                    instrument_id=instrument_id,
                    name=instrument_id,
                    status="online",
                    is_alive=True,
                    machine_id=machine.id,
                )
            )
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


def _write_campaign_import_fixture(
    root,
    *,
    folder_name,
    campaign_id,
    campaign_name,
    experiment_id="EXP_0001",
    experiment_name="Cu-Zn-S_SULF_t30m_P5mT_001",
    descriptive_layout=True,
):
    import yaml

    from pathlib import Path

    folder = Path(root) / folder_name
    experiments_root = folder / "experiments"
    experiment_directory = experiment_name if descriptive_layout else experiment_id
    experiment_folder = experiments_root / experiment_directory
    experiment_folder.mkdir(parents=True)

    master = {
        "campaign": {
            "id": campaign_id,
            "name": campaign_name,
            "objective": "Campaign import test",
        }
    }
    (folder / "campaign_master.yaml").write_text(
        yaml.safe_dump(master, sort_keys=False), encoding="utf-8"
    )

    setup = {
        "schema_version": "2.0",
        "campaign_id": campaign_id,
        "campaign_name": campaign_name,
        "experiment_id": experiment_id,
        "experiment_name": experiment_name if descriptive_layout else None,
        "materials": {"elements": ["Cu", "Zn", "S"]},
        "synthesis": {
            "deposition": {"enabled": True, "method": "sputtering"},
            "post_processing": {"enabled": False},
        },
        "characterization": [],
    }
    if setup["experiment_name"] is None:
        setup.pop("experiment_name")
    (experiment_folder / "experiment_setup.yaml").write_text(
        yaml.safe_dump(setup, sort_keys=False), encoding="utf-8"
    )

    if descriptive_layout:
        manifest = {
            "campaign_id": campaign_id,
            "campaign_name": campaign_name,
            "experiments": [
                {
                    "experiment_id": experiment_id,
                    "experiment_name": experiment_name,
                    "directory": experiment_directory,
                    "setup_file": "experiment_setup.yaml",
                }
            ],
        }
    else:
        manifest = {
            "campaign_id": campaign_id,
            "experiment_ids": [experiment_id],
        }
    (experiments_root / "generation_manifest.yaml").write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8"
    )
    return folder


def _campaign_import_test_config():
    return {
        "routes": {"sputtering": "DEPOSITION-PC"},
        "operations": {"sputtering": "sputtering"},
        "stations": {"DEPOSITION-PC": {"instruments": ["SPUTTERING"]}},
        "settings": {"demo_mode_enabled": False},
    }


def test_import_descriptive_campaign_and_experiment_paths_without_changing_runtime_ids(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from app import services_orchestration as orchestration
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Experiment, Task

    engine, db = _reservation_test_session()
    campaign_id = "CMP_a1b2c3d4"
    campaign_name = "Cu-Zn-S_SULF_20261225T084500Z"
    experiment_name = "Cu-Zn-S_SULF_t30m_P5mT_001"
    folder = _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        experiment_name=experiment_name,
        descriptive_layout=True,
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)
    monkeypatch.setattr(campaign_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(campaign_api, "OUTPUT_DIRECTORY", "data")
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)

def test_health():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_password_hash_is_salted_and_verified():
    from app.core.auth import hash_password, verify_password

    first_hash = hash_password("SDL")
    second_hash = hash_password("SDL")

    assert first_hash != second_hash
    assert verify_password("SDL", first_hash)
    assert not verify_password("wrong", first_hash)


def test_local_sdl_login_protects_api_and_records_actions():
    from fastapi.testclient import TestClient
    from app.database.session import SessionLocal
    from app.models import AuditLog

    with TestClient(app) as test_client:
        # Health and login remain public; operational endpoints do not.
        assert test_client.get("/api/v1/health").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 401
        assert test_client.post(
            "/api/v1/auth/login",
            json={"username": "SDL", "password": "not-the-password"},
        ).status_code == 401

        response = test_client.post(
            "/api/v1/auth/login",
            json={"username": "SDL", "password": "SDL"},
        )
        assert response.status_code == 200
        assert response.json()["user"]["username"] == "SDL"
        assert "httponly" in response.headers.get("set-cookie", "").lower()
        assert test_client.get("/api/v1/auth/me").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 200

        # An authenticated attempt is attributable even when the requested
        # resource does not exist and the endpoint responds with a 404.
        action = test_client.post("/api/v1/experiments/NO_SUCH_EXPERIMENT/start")
        assert action.status_code == 404

        db = SessionLocal()
        try:
            audit = (
                db.query(AuditLog)
                .filter_by(
                    username="SDL",
                    method="POST",
                    path="/api/v1/experiments/NO_SUCH_EXPERIMENT/start",
                )
                .order_by(AuditLog.id.desc())
                .first()
            )
            assert audit is not None
            assert audit.status_code == 404
        finally:
            db.close()

        assert test_client.post("/api/v1/auth/logout").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 401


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
        for status in ("waiting_for_station", "pending", "waiting_for_operator", "running", "blocked"):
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
        reopen_campaign,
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
        assert [exp.status for exp in experiments] == ["stopped", "stopped", "stopped"]
        reopen_campaign(campaign.campaign_id, db)
        assert campaign.status == "paused"
        assert [exp.status for exp in experiments] == ["paused", "paused", "paused"]
        resume_campaign(campaign.campaign_id, db)
        assert campaign.status == "running"
        assert [exp.status for exp in experiments] == ["running", "running", "running"]
    finally:
        db.close()
        engine.dispose()


def test_create_next_task_waits_for_station_heartbeat_then_issues(monkeypatch, tmp_path):
    from app import services_orchestration as orchestration
    from app.models import Experiment, Instrument, Task

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
        machine.is_online = False
        instrument = Instrument(
            instrument_id="SPUTTERING",
            name="Sputtering",
            status="offline",
            is_alive=False,
            machine_id=machine.id,
        )
        db.add(instrument)
        db.flush()

        config = {
            "routes": {"sputtering": "DEPOSITION-PC"},
            "operations": {"sputtering": "sputtering"},
            "stations": {"DEPOSITION-PC": {"instruments": ["SPUTTERING"]}},
            "settings": {"demo_mode_enabled": False},
        }
        monkeypatch.setattr(orchestration, "load_config", lambda: config)
        monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
        monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")
        monkeypatch.setattr(orchestration, "INSTRUCTION_DIRECTORY", "instructions")
        published = []
        monkeypatch.setattr(
            orchestration,
            "_atomic_json",
            lambda path, payload: published.append((path, payload)),
        )

        source_yaml = """\
experiment_id: EXP_WAITING_FOR_STATION
description: Waiting for station test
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
            experiment_id="EXP_WAITING_FOR_STATION",
            name="Waiting for station",
            status="running",
            source_yaml=source_yaml,
            data_path=str(tmp_path / "data" / "EXP_WAITING_FOR_STATION"),
            current_step_index=0,
        )
        db.add(experiment)
        db.flush()

        # An empty folder from a previous failed capture must not block retry.
        empty_output = orchestration._destination_path(
            orchestration._task_output_destination(experiment, "deposition")
        )
        empty_output.mkdir(parents=True, exist_ok=True)

        orchestration._create_next_task(db, experiment)
        task = db.query(Task).filter_by(experiment_id=experiment.id).one()
        assert task.status == "waiting_for_station"
        assert published == []

        # Once both fresh heartbeat states are present, the task is published.
        machine.is_online = True
        instrument.is_alive = True
        instrument.status = "online"
        orchestration._create_next_task(db, experiment)

        assert task.status == "pending"
        assert len(published) == 1
        assert published[0][1]["instrument_id"] == "SPUTTERING"
    finally:
        db.close()
        engine.dispose()


def test_campaign_scheduler_pipelines_experiments_across_instruments(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.session import Base
    from app.models import Campaign, Experiment, Instrument, Machine, Task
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

        # Scheduler tests represent live stations: task issuance now requires
        # both machine and instrument heartbeat state to be fresh/online.
        for machine_id, instrument_id in (
            ("DEPOSITION-PC", "SPUTTERING"),
            ("RAMAN-PC", "RAMAN"),
        ):
            machine = Machine(
                machine_id=machine_id,
                name=machine_id,
                status="online",
                is_online=True,
            )
            db.add(machine)
            db.flush()
            db.add(
                Instrument(
                    instrument_id=instrument_id,
                    name=instrument_id,
                    status="online",
                    is_alive=True,
                    machine_id=machine.id,
                )
            )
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


def _write_campaign_import_fixture(
    root,
    *,
    folder_name,
    campaign_id,
    campaign_name,
    experiment_id="EXP_0001",
    experiment_name="Cu-Zn-S_SULF_t30m_P5mT_001",
    descriptive_layout=True,
):
    import yaml

    from pathlib import Path

    folder = Path(root) / folder_name
    experiments_root = folder / "experiments"
    experiment_directory = experiment_name if descriptive_layout else experiment_id
    experiment_folder = experiments_root / experiment_directory
    experiment_folder.mkdir(parents=True)

    master = {
        "campaign": {
            "id": campaign_id,
            "name": campaign_name,
            "objective": "Campaign import test",
        }
    }
    (folder / "campaign_master.yaml").write_text(
        yaml.safe_dump(master, sort_keys=False), encoding="utf-8"
    )

    setup = {
        "schema_version": "2.0",
        "campaign_id": campaign_id,
        "campaign_name": campaign_name,
        "experiment_id": experiment_id,
        "experiment_name": experiment_name if descriptive_layout else None,
        "materials": {"elements": ["Cu", "Zn", "S"]},
        "synthesis": {
            "deposition": {"enabled": True, "method": "sputtering"},
            "post_processing": {"enabled": False},
        },
        "characterization": [],
    }
    if setup["experiment_name"] is None:
        setup.pop("experiment_name")
    (experiment_folder / "experiment_setup.yaml").write_text(
        yaml.safe_dump(setup, sort_keys=False), encoding="utf-8"
    )

    if descriptive_layout:
        manifest = {
            "campaign_id": campaign_id,
            "campaign_name": campaign_name,
            "experiments": [
                {
                    "experiment_id": experiment_id,
                    "experiment_name": experiment_name,
                    "directory": experiment_directory,
                    "setup_file": "experiment_setup.yaml",
                }
            ],
        }
    else:
        manifest = {
            "campaign_id": campaign_id,
            "experiment_ids": [experiment_id],
        }
    (experiments_root / "generation_manifest.yaml").write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8"
    )
    return folder


def _campaign_import_test_config():
    return {
        "routes": {"sputtering": "DEPOSITION-PC"},
        "operations": {"sputtering": "sputtering"},
        "stations": {"DEPOSITION-PC": {"instruments": ["SPUTTERING"]}},
        "settings": {"demo_mode_enabled": False},
    }


def test_import_descriptive_campaign_and_experiment_paths_without_changing_runtime_ids(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from app import services_orchestration as orchestration
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Experiment, Task

    engine, db = _reservation_test_session()
    campaign_id = "CMP_a1b2c3d4"
    campaign_name = "Cu-Zn-S_SULF_20261225T084500Z"
    experiment_name = "Cu-Zn-S_SULF_t30m_P5mT_001"
    folder = _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        experiment_name=experiment_name,
        descriptive_layout=True,
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)
    monkeypatch.setattr(campaign_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(campaign_api, "OUTPUT_DIRECTORY", "data")
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")

    published = []
    monkeypatch.setattr(
        orchestration,
        "_atomic_json",
        lambda path, payload: published.append((path, payload)),
    )

    try:
        imported = campaign_api.import_campaign(
            CampaignImport(campaign_folder=folder.name), db
        )
        experiment = db.query(Experiment).one()

        assert imported["campaign_id"] == campaign_id
        assert imported["name"] == campaign_name
        assert experiment.source_experiment_id == "EXP_0001"
        assert experiment.name == experiment_name
        assert Path(experiment.source_path) == (
            folder / "experiments" / experiment_name / "experiment_setup.yaml"
        )
        assert experiment.data_path.endswith(f"/data/{experiment.experiment_id}")
        assert experiment.experiment_id.startswith("EXP_0001__")

        # The station task name, instruction filename and output destination
        # convention remain based on the existing stable runtime identifiers.
        experiment.status = "running"
        orchestration._create_next_task(db, experiment)
        task = db.query(Task).one()
        assert task.name == "Deposition (sputtering)"
        assert task.destination == (
            f"data/{experiment.experiment_id}/"
            f"{experiment.experiment_id}_deposition"
        )
        assert len(published) == 1
        instruction_path, instruction = published[0]
        assert instruction_path.name == f"{task.task_id}.json"
        assert instruction_path.parent.name == "DEPOSITION-PC"
        assert instruction["experiment_id"] == experiment.experiment_id
        assert instruction["source_experiment_id"] == "EXP_0001"
        assert instruction["campaign_id"] == campaign_id
    finally:
        db.close()
        engine.dispose()


def test_campaign_folder_discovery_exposes_folder_name_and_stable_campaign_id(
    tmp_path, monkeypatch
):
    from app.api.v1.endpoints import campaigns as campaign_api

    engine, db = _reservation_test_session()
    campaign_id = "CMP_a1b2c3d4"
    campaign_name = "Cu-Zn-S_SULF_20261225T084500Z"
    _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        descriptive_layout=True,
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)

    try:
        folders = campaign_api.list_campaign_folders(db)
        assert folders == [
            {
                "folder_name": campaign_name,
                "campaign_id": campaign_id,
                "campaign_name": campaign_name,
                "is_imported": False,
                "imported_runs": 0,
            }
        ]
    finally:
        db.close()
        engine.dispose()


def test_legacy_id_named_campaign_layout_remains_importable(tmp_path, monkeypatch):
    from pathlib import Path

    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Experiment

    engine, db = _reservation_test_session()
    campaign_id = "LEGACY_CAMPAIGN"
    folder = _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_id,
        campaign_id=campaign_id,
        campaign_name="Legacy Cu-Zn sulfurization",
        experiment_name="Legacy Cu-Zn sulfurization",
        descriptive_layout=False,
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)

    try:
        campaign_api.import_campaign(CampaignImport(campaign_id=folder.name), db)
        experiment = db.query(Experiment).one()
        assert experiment.source_experiment_id == "EXP_0001"
        assert experiment.name == "EXP_0001"
        assert Path(experiment.source_path) == (
            folder / "experiments" / "EXP_0001" / "experiment_setup.yaml"
        )
    finally:
        db.close()
        engine.dispose()


def test_campaign_import_can_resolve_descriptive_folder_using_stable_campaign_id(
    tmp_path, monkeypatch
):
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Campaign

    engine, db = _reservation_test_session()
    campaign_id = "CMP_a1b2c3d4"
    campaign_name = "Cu-Zn-S_SULF_20261225T084500Z"
    _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        descriptive_layout=True,
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)

    try:
        campaign_api.import_campaign(CampaignImport(campaign_id=campaign_id), db)
        campaign = db.query(Campaign).one()
        assert campaign.campaign_id == campaign_id
        assert campaign.name == campaign_name
    finally:
        db.close()
        engine.dispose()

def test_campaign_stop_and_reopen_preserve_completed_work_and_active_task_progress():
    from app.models import Campaign, Experiment, Task, Machine
    from app.api.v1.endpoints.campaigns import stop_campaign, reopen_campaign, resume_campaign

    engine, db = _reservation_test_session()
    try:
        campaign = Campaign(
            campaign_id="CAMPAIGN_RECOVERY",
            name="Recovery campaign",
            status="running",
            current_experiment_id="EXP_RECOVERY_002",
        )
        db.add(campaign)
        db.flush()
        exp1 = Experiment(
            experiment_id="EXP_RECOVERY_001",
            name="Completed experiment",
            campaign_id=campaign.id,
            campaign_order=1,
            status="completed",
            current_step_index=3,
            source_yaml="",
        )
        exp2 = Experiment(
            experiment_id="EXP_RECOVERY_002",
            name="In-flight experiment",
            campaign_id=campaign.id,
            campaign_order=2,
            status="running",
            current_step_index=2,
            source_yaml="",
        )
        exp3 = Experiment(
            experiment_id="EXP_RECOVERY_003",
            name="Not-started experiment",
            campaign_id=campaign.id,
            campaign_order=3,
            status="running",
            current_step_index=0,
            source_yaml="",
        )
        machine = _add_reservation_test_machine(db, "RECOVERY-PC")
        db.add_all([exp1, exp2, exp3])
        db.flush()
        active_task = Task(
            task_id="task-recovery-active",
            name="Active characterization",
            status="running",
            machine_id=machine.id,
            instrument_id="RAMAN",
            experiment_id=exp2.id,
            destination="data/EXP_RECOVERY_002/EXP_RECOVERY_002_raman",
        )
        db.add(active_task)
        db.commit()

        stop_campaign(campaign.campaign_id, db)
        assert campaign.status == "stopped"
        assert [exp1.status, exp2.status, exp3.status] == ["completed", "stopped", "stopped"]
        assert [exp1.current_step_index, exp2.current_step_index, exp3.current_step_index] == [3, 2, 0]
        assert active_task.status == "running"

        reopen_campaign(campaign.campaign_id, db)
        assert campaign.status == "paused"
        assert [exp1.status, exp2.status, exp3.status] == ["completed", "paused", "paused"]
        assert [exp1.current_step_index, exp2.current_step_index, exp3.current_step_index] == [3, 2, 0]
        assert active_task.status == "running"

        resume_campaign(campaign.campaign_id, db)
        assert campaign.status == "running"
        assert [exp1.status, exp2.status, exp3.status] == ["completed", "running", "running"]
        assert [exp1.current_step_index, exp2.current_step_index, exp3.current_step_index] == [3, 2, 0]
        assert db.query(Task).filter_by(task_id="task-recovery-active").count() == 1
    finally:
        db.close()
        engine.dispose()


def test_standalone_pause_remains_and_stopped_experiment_can_be_reopened():
    from app.models import Experiment
    from app.api.v1.endpoints.experiments import start, pause, resume, stop, reopen

    engine, db = _reservation_test_session()
    try:
        experiment = Experiment(
            experiment_id="EXP_STANDALONE_RECOVERY",
            name="Standalone recovery experiment",
            status="ready",
            current_step_index=1,
            source_yaml="",
        )
        db.add(experiment)
        db.commit()

        start(experiment.experiment_id, db)
        pause(experiment.experiment_id, db)
        assert experiment.status == "paused"
        resume(experiment.experiment_id, db)
        assert experiment.status == "running"

        stop(experiment.experiment_id, db)
        assert experiment.status == "stopped"
        assert experiment.current_step_index == 1

        reopen(experiment.experiment_id, db)
        assert experiment.status == "paused"
        assert experiment.current_step_index == 1
        resume(experiment.experiment_id, db)
        assert experiment.status == "running"
    finally:
        db.close()
        engine.dispose()


def _output_conflict_experiment(db, monkeypatch, tmp_path, experiment_id="EXP_OUTPUT_CONFLICT"):
    from app import services_orchestration as orchestration
    from app.models import Experiment

    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(
        orchestration,
        "load_config",
        lambda: {
            "routes": {"sputtering": "DEPOSITION-PC"},
            "operations": {"sputtering": "sputtering"},
            "stations": {"DEPOSITION-PC": {"instruments": ["SPUTTERING"]}},
            "settings": {"demo_mode_enabled": False},
        },
    )
    machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
    source_yaml = f"""\
experiment_id: {experiment_id}
description: Output conflict test
materials: {{}}
synthesis:
  deposition:
    enabled: true
    method: sputtering
  post_processing:
    enabled: false
characterization: []
"""
    experiment = Experiment(
        experiment_id=experiment_id,
        name=experiment_id,
        status="running",
        source_yaml=source_yaml,
        current_step_index=0,
    )
    db.add(experiment)
    db.flush()
    output = tmp_path / "data" / experiment_id / f"{experiment_id}_deposition"
    output.mkdir(parents=True)
    (output / "previous_measurement.txt").write_text("keep this previous result", encoding="utf-8")
    return experiment, output


def test_existing_output_blocks_instruction_until_operator_replaces_it(monkeypatch, tmp_path):
    from app import services_orchestration as orchestration
    from app.models import Task

    engine, db = _reservation_test_session()
    try:
        experiment, output = _output_conflict_experiment(db, monkeypatch, tmp_path)
        published = []
        monkeypatch.setattr(
            orchestration,
            "_atomic_json",
            lambda path, payload: published.append((path, payload)),
        )

        orchestration._create_next_task(db, experiment)
        task = db.query(Task).one()

        assert task.status == "waiting_for_operator"
        assert task.error.startswith(orchestration.OUTPUT_CONFLICT_PREFIX)
        assert experiment.status == "needs_attention"
        assert experiment.current_step_index == 1
        assert published == []
        assert not orchestration._instrument_is_available(db, "SPUTTERING", task.machine_id)

        orchestration.resolve_output_conflict(db, experiment, "replace")

        backup = output.with_name(f"{output.name}.replaced-{task.task_id}")
        assert backup.is_dir()
        assert (backup / "previous_measurement.txt").read_text(encoding="utf-8") == "keep this previous result"
        assert not output.exists()
        assert task.status == "pending"
        assert task.error is None
        assert experiment.status == "running"
        assert len(published) == 1
        instruction_path, instruction = published[0]
        assert instruction_path.name == f"{task.task_id}.json"
        assert instruction_path.parent.name == "DEPOSITION-PC"
        assert instruction["destination"] == task.destination
        assert instruction["task_id"] == task.task_id
    finally:
        db.close()
        engine.dispose()


def test_existing_output_stop_leaves_files_and_does_not_issue_instruction(monkeypatch, tmp_path):
    from app import services_orchestration as orchestration
    from app.models import Task

    engine, db = _reservation_test_session()
    try:
        experiment, output = _output_conflict_experiment(
            db, monkeypatch, tmp_path, experiment_id="EXP_OUTPUT_STOP"
        )
        published = []
        monkeypatch.setattr(
            orchestration,
            "_atomic_json",
            lambda path, payload: published.append((path, payload)),
        )

        orchestration._create_next_task(db, experiment)
        task = db.query(Task).one()
        previous_file = output / "previous_measurement.txt"

        orchestration.resolve_output_conflict(db, experiment, "stop")
        db.flush()

        assert task.status == "cancelled"
        assert orchestration.has_output_conflict_marker(task)
        assert experiment.status == "stopped"
        assert experiment.retry_step_index == 0
        assert previous_file.read_text(encoding="utf-8") == "keep this previous result"
        assert published == []
        assert orchestration._instrument_is_available(db, "SPUTTERING", task.machine_id)
    finally:
        db.close()
        engine.dispose()



def test_campaign_reimport_creates_new_data_roots_or_backs_up_previous_run(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from app import services_orchestration as orchestration
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Campaign, Experiment, Task

    engine, db = _reservation_test_session()
    campaign_id = "CMP_RERUN_001"
    campaign_name = "Cu-Zn-S_rerun_test"
    folder = _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        experiment_name="Cu-Zn-S_deposition_test",
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)
    monkeypatch.setattr(campaign_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(campaign_api, "OUTPUT_DIRECTORY", "data")
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)

def test_health():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_password_hash_is_salted_and_verified():
    from app.core.auth import hash_password, verify_password

    first_hash = hash_password("SDL")
    second_hash = hash_password("SDL")

    assert first_hash != second_hash
    assert verify_password("SDL", first_hash)
    assert not verify_password("wrong", first_hash)


def test_local_sdl_login_protects_api_and_records_actions():
    from fastapi.testclient import TestClient
    from app.database.session import SessionLocal
    from app.models import AuditLog

    with TestClient(app) as test_client:
        # Health and login remain public; operational endpoints do not.
        assert test_client.get("/api/v1/health").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 401
        assert test_client.post(
            "/api/v1/auth/login",
            json={"username": "SDL", "password": "not-the-password"},
        ).status_code == 401

        response = test_client.post(
            "/api/v1/auth/login",
            json={"username": "SDL", "password": "SDL"},
        )
        assert response.status_code == 200
        assert response.json()["user"]["username"] == "SDL"
        assert "httponly" in response.headers.get("set-cookie", "").lower()
        assert test_client.get("/api/v1/auth/me").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 200

        # An authenticated attempt is attributable even when the requested
        # resource does not exist and the endpoint responds with a 404.
        action = test_client.post("/api/v1/experiments/NO_SUCH_EXPERIMENT/start")
        assert action.status_code == 404

        db = SessionLocal()
        try:
            audit = (
                db.query(AuditLog)
                .filter_by(
                    username="SDL",
                    method="POST",
                    path="/api/v1/experiments/NO_SUCH_EXPERIMENT/start",
                )
                .order_by(AuditLog.id.desc())
                .first()
            )
            assert audit is not None
            assert audit.status_code == 404
        finally:
            db.close()

        assert test_client.post("/api/v1/auth/logout").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 401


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
        for status in ("waiting_for_station", "pending", "waiting_for_operator", "running", "blocked"):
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
        reopen_campaign,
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
        assert [exp.status for exp in experiments] == ["stopped", "stopped", "stopped"]
        reopen_campaign(campaign.campaign_id, db)
        assert campaign.status == "paused"
        assert [exp.status for exp in experiments] == ["paused", "paused", "paused"]
        resume_campaign(campaign.campaign_id, db)
        assert campaign.status == "running"
        assert [exp.status for exp in experiments] == ["running", "running", "running"]
    finally:
        db.close()
        engine.dispose()


def test_create_next_task_waits_for_station_heartbeat_then_issues(monkeypatch, tmp_path):
    from app import services_orchestration as orchestration
    from app.models import Experiment, Instrument, Task

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
        machine.is_online = False
        instrument = Instrument(
            instrument_id="SPUTTERING",
            name="Sputtering",
            status="offline",
            is_alive=False,
            machine_id=machine.id,
        )
        db.add(instrument)
        db.flush()

        config = {
            "routes": {"sputtering": "DEPOSITION-PC"},
            "operations": {"sputtering": "sputtering"},
            "stations": {"DEPOSITION-PC": {"instruments": ["SPUTTERING"]}},
            "settings": {"demo_mode_enabled": False},
        }
        monkeypatch.setattr(orchestration, "load_config", lambda: config)
        monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
        monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")
        monkeypatch.setattr(orchestration, "INSTRUCTION_DIRECTORY", "instructions")
        published = []
        monkeypatch.setattr(
            orchestration,
            "_atomic_json",
            lambda path, payload: published.append((path, payload)),
        )

        source_yaml = """\
experiment_id: EXP_WAITING_FOR_STATION
description: Waiting for station test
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
            experiment_id="EXP_WAITING_FOR_STATION",
            name="Waiting for station",
            status="running",
            source_yaml=source_yaml,
            data_path=str(tmp_path / "data" / "EXP_WAITING_FOR_STATION"),
            current_step_index=0,
        )
        db.add(experiment)
        db.flush()

        # An empty folder from a previous failed capture must not block retry.
        empty_output = orchestration._destination_path(
            orchestration._task_output_destination(experiment, "deposition")
        )
        empty_output.mkdir(parents=True, exist_ok=True)

        orchestration._create_next_task(db, experiment)
        task = db.query(Task).filter_by(experiment_id=experiment.id).one()
        assert task.status == "waiting_for_station"
        assert published == []

        # Once both fresh heartbeat states are present, the task is published.
        machine.is_online = True
        instrument.is_alive = True
        instrument.status = "online"
        orchestration._create_next_task(db, experiment)

        assert task.status == "pending"
        assert len(published) == 1
        assert published[0][1]["instrument_id"] == "SPUTTERING"
    finally:
        db.close()
        engine.dispose()


def test_campaign_scheduler_pipelines_experiments_across_instruments(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.session import Base
    from app.models import Campaign, Experiment, Instrument, Machine, Task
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

        # Scheduler tests represent live stations: task issuance now requires
        # both machine and instrument heartbeat state to be fresh/online.
        for machine_id, instrument_id in (
            ("DEPOSITION-PC", "SPUTTERING"),
            ("RAMAN-PC", "RAMAN"),
        ):
            machine = Machine(
                machine_id=machine_id,
                name=machine_id,
                status="online",
                is_online=True,
            )
            db.add(machine)
            db.flush()
            db.add(
                Instrument(
                    instrument_id=instrument_id,
                    name=instrument_id,
                    status="online",
                    is_alive=True,
                    machine_id=machine.id,
                )
            )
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


def _write_campaign_import_fixture(
    root,
    *,
    folder_name,
    campaign_id,
    campaign_name,
    experiment_id="EXP_0001",
    experiment_name="Cu-Zn-S_SULF_t30m_P5mT_001",
    descriptive_layout=True,
):
    import yaml

    from pathlib import Path

    folder = Path(root) / folder_name
    experiments_root = folder / "experiments"
    experiment_directory = experiment_name if descriptive_layout else experiment_id
    experiment_folder = experiments_root / experiment_directory
    experiment_folder.mkdir(parents=True)

    master = {
        "campaign": {
            "id": campaign_id,
            "name": campaign_name,
            "objective": "Campaign import test",
        }
    }
    (folder / "campaign_master.yaml").write_text(
        yaml.safe_dump(master, sort_keys=False), encoding="utf-8"
    )

    setup = {
        "schema_version": "2.0",
        "campaign_id": campaign_id,
        "campaign_name": campaign_name,
        "experiment_id": experiment_id,
        "experiment_name": experiment_name if descriptive_layout else None,
        "materials": {"elements": ["Cu", "Zn", "S"]},
        "synthesis": {
            "deposition": {"enabled": True, "method": "sputtering"},
            "post_processing": {"enabled": False},
        },
        "characterization": [],
    }
    if setup["experiment_name"] is None:
        setup.pop("experiment_name")
    (experiment_folder / "experiment_setup.yaml").write_text(
        yaml.safe_dump(setup, sort_keys=False), encoding="utf-8"
    )

    if descriptive_layout:
        manifest = {
            "campaign_id": campaign_id,
            "campaign_name": campaign_name,
            "experiments": [
                {
                    "experiment_id": experiment_id,
                    "experiment_name": experiment_name,
                    "directory": experiment_directory,
                    "setup_file": "experiment_setup.yaml",
                }
            ],
        }
    else:
        manifest = {
            "campaign_id": campaign_id,
            "experiment_ids": [experiment_id],
        }
    (experiments_root / "generation_manifest.yaml").write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8"
    )
    return folder


def _campaign_import_test_config():
    return {
        "routes": {"sputtering": "DEPOSITION-PC"},
        "operations": {"sputtering": "sputtering"},
        "stations": {"DEPOSITION-PC": {"instruments": ["SPUTTERING"]}},
        "settings": {"demo_mode_enabled": False},
    }


def test_import_descriptive_campaign_and_experiment_paths_without_changing_runtime_ids(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from app import services_orchestration as orchestration
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Experiment, Task

    engine, db = _reservation_test_session()
    campaign_id = "CMP_a1b2c3d4"
    campaign_name = "Cu-Zn-S_SULF_20261225T084500Z"
    experiment_name = "Cu-Zn-S_SULF_t30m_P5mT_001"
    folder = _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        experiment_name=experiment_name,
        descriptive_layout=True,
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)
    monkeypatch.setattr(campaign_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(campaign_api, "OUTPUT_DIRECTORY", "data")
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)

def test_health():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_password_hash_is_salted_and_verified():
    from app.core.auth import hash_password, verify_password

    first_hash = hash_password("SDL")
    second_hash = hash_password("SDL")

    assert first_hash != second_hash
    assert verify_password("SDL", first_hash)
    assert not verify_password("wrong", first_hash)


def test_local_sdl_login_protects_api_and_records_actions():
    from fastapi.testclient import TestClient
    from app.database.session import SessionLocal
    from app.models import AuditLog

    with TestClient(app) as test_client:
        # Health and login remain public; operational endpoints do not.
        assert test_client.get("/api/v1/health").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 401
        assert test_client.post(
            "/api/v1/auth/login",
            json={"username": "SDL", "password": "not-the-password"},
        ).status_code == 401

        response = test_client.post(
            "/api/v1/auth/login",
            json={"username": "SDL", "password": "SDL"},
        )
        assert response.status_code == 200
        assert response.json()["user"]["username"] == "SDL"
        assert "httponly" in response.headers.get("set-cookie", "").lower()
        assert test_client.get("/api/v1/auth/me").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 200

        # An authenticated attempt is attributable even when the requested
        # resource does not exist and the endpoint responds with a 404.
        action = test_client.post("/api/v1/experiments/NO_SUCH_EXPERIMENT/start")
        assert action.status_code == 404

        db = SessionLocal()
        try:
            audit = (
                db.query(AuditLog)
                .filter_by(
                    username="SDL",
                    method="POST",
                    path="/api/v1/experiments/NO_SUCH_EXPERIMENT/start",
                )
                .order_by(AuditLog.id.desc())
                .first()
            )
            assert audit is not None
            assert audit.status_code == 404
        finally:
            db.close()

        assert test_client.post("/api/v1/auth/logout").status_code == 200
        assert test_client.get("/api/v1/machines").status_code == 401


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
        for status in ("waiting_for_station", "pending", "waiting_for_operator", "running", "blocked"):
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
        reopen_campaign,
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
        assert [exp.status for exp in experiments] == ["stopped", "stopped", "stopped"]
        reopen_campaign(campaign.campaign_id, db)
        assert campaign.status == "paused"
        assert [exp.status for exp in experiments] == ["paused", "paused", "paused"]
        resume_campaign(campaign.campaign_id, db)
        assert campaign.status == "running"
        assert [exp.status for exp in experiments] == ["running", "running", "running"]
    finally:
        db.close()
        engine.dispose()


def test_create_next_task_waits_for_station_heartbeat_then_issues(monkeypatch, tmp_path):
    from app import services_orchestration as orchestration
    from app.models import Experiment, Instrument, Task

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
        machine.is_online = False
        instrument = Instrument(
            instrument_id="SPUTTERING",
            name="Sputtering",
            status="offline",
            is_alive=False,
            machine_id=machine.id,
        )
        db.add(instrument)
        db.flush()

        config = {
            "routes": {"sputtering": "DEPOSITION-PC"},
            "operations": {"sputtering": "sputtering"},
            "stations": {"DEPOSITION-PC": {"instruments": ["SPUTTERING"]}},
            "settings": {"demo_mode_enabled": False},
        }
        monkeypatch.setattr(orchestration, "load_config", lambda: config)
        monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
        monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")
        monkeypatch.setattr(orchestration, "INSTRUCTION_DIRECTORY", "instructions")
        published = []
        monkeypatch.setattr(
            orchestration,
            "_atomic_json",
            lambda path, payload: published.append((path, payload)),
        )

        source_yaml = """\
experiment_id: EXP_WAITING_FOR_STATION
description: Waiting for station test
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
            experiment_id="EXP_WAITING_FOR_STATION",
            name="Waiting for station",
            status="running",
            source_yaml=source_yaml,
            data_path=str(tmp_path / "data" / "EXP_WAITING_FOR_STATION"),
            current_step_index=0,
        )
        db.add(experiment)
        db.flush()

        # An empty folder from a previous failed capture must not block retry.
        empty_output = orchestration._destination_path(
            orchestration._task_output_destination(experiment, "deposition")
        )
        empty_output.mkdir(parents=True, exist_ok=True)

        orchestration._create_next_task(db, experiment)
        task = db.query(Task).filter_by(experiment_id=experiment.id).one()
        assert task.status == "waiting_for_station"
        assert published == []

        # Once both fresh heartbeat states are present, the task is published.
        machine.is_online = True
        instrument.is_alive = True
        instrument.status = "online"
        orchestration._create_next_task(db, experiment)

        assert task.status == "pending"
        assert len(published) == 1
        assert published[0][1]["instrument_id"] == "SPUTTERING"
    finally:
        db.close()
        engine.dispose()


def test_campaign_scheduler_pipelines_experiments_across_instruments(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.session import Base
    from app.models import Campaign, Experiment, Instrument, Machine, Task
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

        # Scheduler tests represent live stations: task issuance now requires
        # both machine and instrument heartbeat state to be fresh/online.
        for machine_id, instrument_id in (
            ("DEPOSITION-PC", "SPUTTERING"),
            ("RAMAN-PC", "RAMAN"),
        ):
            machine = Machine(
                machine_id=machine_id,
                name=machine_id,
                status="online",
                is_online=True,
            )
            db.add(machine)
            db.flush()
            db.add(
                Instrument(
                    instrument_id=instrument_id,
                    name=instrument_id,
                    status="online",
                    is_alive=True,
                    machine_id=machine.id,
                )
            )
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


def _write_campaign_import_fixture(
    root,
    *,
    folder_name,
    campaign_id,
    campaign_name,
    experiment_id="EXP_0001",
    experiment_name="Cu-Zn-S_SULF_t30m_P5mT_001",
    descriptive_layout=True,
):
    import yaml

    from pathlib import Path

    folder = Path(root) / folder_name
    experiments_root = folder / "experiments"
    experiment_directory = experiment_name if descriptive_layout else experiment_id
    experiment_folder = experiments_root / experiment_directory
    experiment_folder.mkdir(parents=True)

    master = {
        "campaign": {
            "id": campaign_id,
            "name": campaign_name,
            "objective": "Campaign import test",
        }
    }
    (folder / "campaign_master.yaml").write_text(
        yaml.safe_dump(master, sort_keys=False), encoding="utf-8"
    )

    setup = {
        "schema_version": "2.0",
        "campaign_id": campaign_id,
        "campaign_name": campaign_name,
        "experiment_id": experiment_id,
        "experiment_name": experiment_name if descriptive_layout else None,
        "materials": {"elements": ["Cu", "Zn", "S"]},
        "synthesis": {
            "deposition": {"enabled": True, "method": "sputtering"},
            "post_processing": {"enabled": False},
        },
        "characterization": [],
    }
    if setup["experiment_name"] is None:
        setup.pop("experiment_name")
    (experiment_folder / "experiment_setup.yaml").write_text(
        yaml.safe_dump(setup, sort_keys=False), encoding="utf-8"
    )

    if descriptive_layout:
        manifest = {
            "campaign_id": campaign_id,
            "campaign_name": campaign_name,
            "experiments": [
                {
                    "experiment_id": experiment_id,
                    "experiment_name": experiment_name,
                    "directory": experiment_directory,
                    "setup_file": "experiment_setup.yaml",
                }
            ],
        }
    else:
        manifest = {
            "campaign_id": campaign_id,
            "experiment_ids": [experiment_id],
        }
    (experiments_root / "generation_manifest.yaml").write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8"
    )
    return folder


def _campaign_import_test_config():
    return {
        "routes": {"sputtering": "DEPOSITION-PC"},
        "operations": {"sputtering": "sputtering"},
        "stations": {"DEPOSITION-PC": {"instruments": ["SPUTTERING"]}},
        "settings": {"demo_mode_enabled": False},
    }


def test_import_descriptive_campaign_and_experiment_paths_without_changing_runtime_ids(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from app import services_orchestration as orchestration
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Experiment, Task

    engine, db = _reservation_test_session()
    campaign_id = "CMP_a1b2c3d4"
    campaign_name = "Cu-Zn-S_SULF_20261225T084500Z"
    experiment_name = "Cu-Zn-S_SULF_t30m_P5mT_001"
    folder = _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        experiment_name=experiment_name,
        descriptive_layout=True,
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)
    monkeypatch.setattr(campaign_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(campaign_api, "OUTPUT_DIRECTORY", "data")
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")

    published = []
    monkeypatch.setattr(
        orchestration,
        "_atomic_json",
        lambda path, payload: published.append((path, payload)),
    )

    try:
        imported = campaign_api.import_campaign(
            CampaignImport(campaign_folder=folder.name), db
        )
        experiment = db.query(Experiment).one()

        assert imported["campaign_id"] == campaign_id
        assert imported["name"] == campaign_name
        assert experiment.source_experiment_id == "EXP_0001"
        assert experiment.name == experiment_name
        assert Path(experiment.source_path) == (
            folder / "experiments" / experiment_name / "experiment_setup.yaml"
        )
        assert experiment.data_path.endswith(f"/data/{experiment.experiment_id}")
        assert experiment.experiment_id.startswith("EXP_0001__")

        # The station task name, instruction filename and output destination
        # convention remain based on the existing stable runtime identifiers.
        experiment.status = "running"
        orchestration._create_next_task(db, experiment)
        task = db.query(Task).one()
        assert task.name == "Deposition (sputtering)"
        assert task.destination == (
            f"data/{experiment.experiment_id}/"
            f"{experiment.experiment_id}_deposition"
        )
        assert len(published) == 1
        instruction_path, instruction = published[0]
        assert instruction_path.name == f"{task.task_id}.json"
        assert instruction_path.parent.name == "DEPOSITION-PC"
        assert instruction["experiment_id"] == experiment.experiment_id
        assert instruction["source_experiment_id"] == "EXP_0001"
        assert instruction["campaign_id"] == campaign_id
    finally:
        db.close()
        engine.dispose()


def test_campaign_folder_discovery_exposes_folder_name_and_stable_campaign_id(
    tmp_path, monkeypatch
):
    from app.api.v1.endpoints import campaigns as campaign_api

    engine, db = _reservation_test_session()
    campaign_id = "CMP_a1b2c3d4"
    campaign_name = "Cu-Zn-S_SULF_20261225T084500Z"
    _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        descriptive_layout=True,
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)

    try:
        folders = campaign_api.list_campaign_folders(db)
        assert folders == [
            {
                "folder_name": campaign_name,
                "campaign_id": campaign_id,
                "campaign_name": campaign_name,
                "is_imported": False,
                "imported_runs": 0,
            }
        ]
    finally:
        db.close()
        engine.dispose()


def test_legacy_id_named_campaign_layout_remains_importable(tmp_path, monkeypatch):
    from pathlib import Path

    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Experiment

    engine, db = _reservation_test_session()
    campaign_id = "LEGACY_CAMPAIGN"
    folder = _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_id,
        campaign_id=campaign_id,
        campaign_name="Legacy Cu-Zn sulfurization",
        experiment_name="Legacy Cu-Zn sulfurization",
        descriptive_layout=False,
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)

    try:
        campaign_api.import_campaign(CampaignImport(campaign_id=folder.name), db)
        experiment = db.query(Experiment).one()
        assert experiment.source_experiment_id == "EXP_0001"
        assert experiment.name == "EXP_0001"
        assert Path(experiment.source_path) == (
            folder / "experiments" / "EXP_0001" / "experiment_setup.yaml"
        )
    finally:
        db.close()
        engine.dispose()


def test_campaign_import_can_resolve_descriptive_folder_using_stable_campaign_id(
    tmp_path, monkeypatch
):
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Campaign

    engine, db = _reservation_test_session()
    campaign_id = "CMP_a1b2c3d4"
    campaign_name = "Cu-Zn-S_SULF_20261225T084500Z"
    _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        descriptive_layout=True,
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)

    try:
        campaign_api.import_campaign(CampaignImport(campaign_id=campaign_id), db)
        campaign = db.query(Campaign).one()
        assert campaign.campaign_id == campaign_id
        assert campaign.name == campaign_name
    finally:
        db.close()
        engine.dispose()

def test_campaign_stop_and_reopen_preserve_completed_work_and_active_task_progress():
    from app.models import Campaign, Experiment, Task, Machine
    from app.api.v1.endpoints.campaigns import stop_campaign, reopen_campaign, resume_campaign

    engine, db = _reservation_test_session()
    try:
        campaign = Campaign(
            campaign_id="CAMPAIGN_RECOVERY",
            name="Recovery campaign",
            status="running",
            current_experiment_id="EXP_RECOVERY_002",
        )
        db.add(campaign)
        db.flush()
        exp1 = Experiment(
            experiment_id="EXP_RECOVERY_001",
            name="Completed experiment",
            campaign_id=campaign.id,
            campaign_order=1,
            status="completed",
            current_step_index=3,
            source_yaml="",
        )
        exp2 = Experiment(
            experiment_id="EXP_RECOVERY_002",
            name="In-flight experiment",
            campaign_id=campaign.id,
            campaign_order=2,
            status="running",
            current_step_index=2,
            source_yaml="",
        )
        exp3 = Experiment(
            experiment_id="EXP_RECOVERY_003",
            name="Not-started experiment",
            campaign_id=campaign.id,
            campaign_order=3,
            status="running",
            current_step_index=0,
            source_yaml="",
        )
        machine = _add_reservation_test_machine(db, "RECOVERY-PC")
        db.add_all([exp1, exp2, exp3])
        db.flush()
        active_task = Task(
            task_id="task-recovery-active",
            name="Active characterization",
            status="running",
            machine_id=machine.id,
            instrument_id="RAMAN",
            experiment_id=exp2.id,
            destination="data/EXP_RECOVERY_002/EXP_RECOVERY_002_raman",
        )
        db.add(active_task)
        db.commit()

        stop_campaign(campaign.campaign_id, db)
        assert campaign.status == "stopped"
        assert [exp1.status, exp2.status, exp3.status] == ["completed", "stopped", "stopped"]
        assert [exp1.current_step_index, exp2.current_step_index, exp3.current_step_index] == [3, 2, 0]
        assert active_task.status == "running"

        reopen_campaign(campaign.campaign_id, db)
        assert campaign.status == "paused"
        assert [exp1.status, exp2.status, exp3.status] == ["completed", "paused", "paused"]
        assert [exp1.current_step_index, exp2.current_step_index, exp3.current_step_index] == [3, 2, 0]
        assert active_task.status == "running"

        resume_campaign(campaign.campaign_id, db)
        assert campaign.status == "running"
        assert [exp1.status, exp2.status, exp3.status] == ["completed", "running", "running"]
        assert [exp1.current_step_index, exp2.current_step_index, exp3.current_step_index] == [3, 2, 0]
        assert db.query(Task).filter_by(task_id="task-recovery-active").count() == 1
    finally:
        db.close()
        engine.dispose()


def test_standalone_pause_remains_and_stopped_experiment_can_be_reopened():
    from app.models import Experiment
    from app.api.v1.endpoints.experiments import start, pause, resume, stop, reopen

    engine, db = _reservation_test_session()
    try:
        experiment = Experiment(
            experiment_id="EXP_STANDALONE_RECOVERY",
            name="Standalone recovery experiment",
            status="ready",
            current_step_index=1,
            source_yaml="",
        )
        db.add(experiment)
        db.commit()

        start(experiment.experiment_id, db)
        pause(experiment.experiment_id, db)
        assert experiment.status == "paused"
        resume(experiment.experiment_id, db)
        assert experiment.status == "running"

        stop(experiment.experiment_id, db)
        assert experiment.status == "stopped"
        assert experiment.current_step_index == 1

        reopen(experiment.experiment_id, db)
        assert experiment.status == "paused"
        assert experiment.current_step_index == 1
        resume(experiment.experiment_id, db)
        assert experiment.status == "running"
    finally:
        db.close()
        engine.dispose()


def _output_conflict_experiment(db, monkeypatch, tmp_path, experiment_id="EXP_OUTPUT_CONFLICT"):
    from app import services_orchestration as orchestration
    from app.models import Experiment

    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(
        orchestration,
        "load_config",
        lambda: {
            "routes": {"sputtering": "DEPOSITION-PC"},
            "operations": {"sputtering": "sputtering"},
            "stations": {"DEPOSITION-PC": {"instruments": ["SPUTTERING"]}},
            "settings": {"demo_mode_enabled": False},
        },
    )
    machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
    source_yaml = f"""\
experiment_id: {experiment_id}
description: Output conflict test
materials: {{}}
synthesis:
  deposition:
    enabled: true
    method: sputtering
  post_processing:
    enabled: false
characterization: []
"""
    experiment = Experiment(
        experiment_id=experiment_id,
        name=experiment_id,
        status="running",
        source_yaml=source_yaml,
        current_step_index=0,
    )
    db.add(experiment)
    db.flush()
    output = tmp_path / "data" / experiment_id / f"{experiment_id}_deposition"
    output.mkdir(parents=True)
    (output / "previous_measurement.txt").write_text("keep this previous result", encoding="utf-8")
    return experiment, output


def test_existing_output_blocks_instruction_until_operator_replaces_it(monkeypatch, tmp_path):
    from app import services_orchestration as orchestration
    from app.models import Task

    engine, db = _reservation_test_session()
    try:
        experiment, output = _output_conflict_experiment(db, monkeypatch, tmp_path)
        published = []
        monkeypatch.setattr(
            orchestration,
            "_atomic_json",
            lambda path, payload: published.append((path, payload)),
        )

        orchestration._create_next_task(db, experiment)
        task = db.query(Task).one()

        assert task.status == "waiting_for_operator"
        assert task.error.startswith(orchestration.OUTPUT_CONFLICT_PREFIX)
        assert experiment.status == "needs_attention"
        assert experiment.current_step_index == 1
        assert published == []
        assert not orchestration._instrument_is_available(db, "SPUTTERING", task.machine_id)

        orchestration.resolve_output_conflict(db, experiment, "replace")

        backup = output.with_name(f"{output.name}.replaced-{task.task_id}")
        assert backup.is_dir()
        assert (backup / "previous_measurement.txt").read_text(encoding="utf-8") == "keep this previous result"
        assert not output.exists()
        assert task.status == "pending"
        assert task.error is None
        assert experiment.status == "running"
        assert len(published) == 1
        instruction_path, instruction = published[0]
        assert instruction_path.name == f"{task.task_id}.json"
        assert instruction_path.parent.name == "DEPOSITION-PC"
        assert instruction["destination"] == task.destination
        assert instruction["task_id"] == task.task_id
    finally:
        db.close()
        engine.dispose()


def test_existing_output_stop_leaves_files_and_does_not_issue_instruction(monkeypatch, tmp_path):
    from app import services_orchestration as orchestration
    from app.models import Task

    engine, db = _reservation_test_session()
    try:
        experiment, output = _output_conflict_experiment(
            db, monkeypatch, tmp_path, experiment_id="EXP_OUTPUT_STOP"
        )
        published = []
        monkeypatch.setattr(
            orchestration,
            "_atomic_json",
            lambda path, payload: published.append((path, payload)),
        )

        orchestration._create_next_task(db, experiment)
        task = db.query(Task).one()
        previous_file = output / "previous_measurement.txt"

        orchestration.resolve_output_conflict(db, experiment, "stop")
        db.flush()

        assert task.status == "cancelled"
        assert orchestration.has_output_conflict_marker(task)
        assert experiment.status == "stopped"
        assert experiment.retry_step_index == 0
        assert previous_file.read_text(encoding="utf-8") == "keep this previous result"
        assert published == []
        assert orchestration._instrument_is_available(db, "SPUTTERING", task.machine_id)
    finally:
        db.close()
        engine.dispose()



def test_campaign_reimport_creates_new_data_roots_or_backs_up_previous_run(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from app import services_orchestration as orchestration
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Campaign, Experiment, Task

    engine, db = _reservation_test_session()
    campaign_id = "CMP_RERUN_001"
    campaign_name = "Cu-Zn-S_rerun_test"
    folder = _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        experiment_name="Cu-Zn-S_deposition_test",
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)
    monkeypatch.setattr(campaign_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(campaign_api, "OUTPUT_DIRECTORY", "data")
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")

    published = []
    monkeypatch.setattr(
        orchestration,
        "_atomic_json",
        lambda path, payload: published.append((path, payload)),
    )

    try:
        first = campaign_api.import_campaign(
            CampaignImport(campaign_folder=folder.name), db
        )
        first_exp = (
            db.query(Experiment)
            .filter(Experiment.campaign_id == first["id"])
            .one()
        )
        first_root = Path(first_exp.data_path)
        first_root.mkdir(parents=True)
        first_marker = first_root / "first_run.txt"
        first_marker.write_text("retain first run", encoding="utf-8")

        second = campaign_api.import_campaign(
            CampaignImport(campaign_folder=folder.name, output_policy="new_folder"),
            db,
        )
        second_exp = (
            db.query(Experiment)
            .filter(Experiment.campaign_id == second["id"])
            .one()
        )
        second_root = Path(second_exp.data_path)
        second_root.mkdir(parents=True)
        second_marker = second_root / "second_run.txt"
        second_marker.write_text("retain second run until backup", encoding="utf-8")

        assert first["campaign_id"] == campaign_id
        assert second["source_campaign_id"] == campaign_id
        assert second["campaign_id"] != first["campaign_id"]
        assert second["run_number"] == 2
        assert first_exp.experiment_id != second_exp.experiment_id
        assert first_root != second_root
        assert first_marker.read_text(encoding="utf-8") == "retain first run"

        third = campaign_api.import_campaign(
            CampaignImport(
                campaign_folder=folder.name,
                output_policy="replace_existing",
            ),
            db,
        )
        third_exp = (
            db.query(Experiment)
            .filter(Experiment.campaign_id == third["id"])
            .one()
        )
        assert third["run_number"] == 3
        assert third_exp.data_path == second_exp.data_path
        assert not second_root.exists()

        backups = list(
            second_root.parent.glob(f"{second_root.name}.backup-run3-*")
        )
        assert len(backups) == 1
        assert (backups[0] / "second_run.txt").read_text(encoding="utf-8") == (
            "retain second run until backup"
        )
        assert first_marker.read_text(encoding="utf-8") == "retain first run"

        third_exp.status = "running"
        db.flush()
        orchestration._create_next_task(db, third_exp)
        task = (
            db.query(Task)
            .filter(Task.experiment_id == third_exp.id)
            .one()
        )
        expected_destination = (
            Path(third_exp.data_path).relative_to(tmp_path)
            / f"{Path(third_exp.data_path).name}_deposition"
        ).as_posix()
        assert task.destination == expected_destination
        assert len(published) == 1
        instruction = published[0][1]
        assert instruction["destination"] == expected_destination
        assert instruction["parameters"]["output_path"] == expected_destination
        assert instruction["campaign_id"] == campaign_id
        assert instruction["campaign_run_id"] == third["campaign_id"]

        listed = campaign_api.list_campaign_folders(db)
        assert listed[0]["is_imported"] is True
        assert listed[0]["imported_runs"] == 3
        assert (
            db.query(Campaign)
            .filter(Campaign.source_campaign_id == campaign_id)
            .count()
            == 3
        )
    finally:
        db.close()
        engine.dispose()


def test_campaign_reimport_replace_is_blocked_while_prior_station_task_is_active(
    tmp_path, monkeypatch
):
    from pathlib import Path

    import pytest
    from fastapi import HTTPException

    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Campaign, Experiment, Task

    engine, db = _reservation_test_session()
    campaign_id = "CMP_RERUN_ACTIVE"
    campaign_name = "Cu-Zn-S_active_rerun_test"
    folder = _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        experiment_name="Cu-Zn-S_active_test",
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)
    monkeypatch.setattr(campaign_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(campaign_api, "OUTPUT_DIRECTORY", "data")

    try:
        first = campaign_api.import_campaign(
            CampaignImport(campaign_folder=folder.name), db
        )
        first_exp = (
            db.query(Experiment)
            .filter(Experiment.campaign_id == first["id"])
            .one()
        )
        old_root = Path(first_exp.data_path)
        old_root.mkdir(parents=True)
        (old_root / "keep.txt").write_text("active run output", encoding="utf-8")

        db.add(
            Task(
                task_id="task-active-reimport-guard",
                name="Active Raman task",
                status="running",
                experiment_id=first_exp.id,
            )
        )
        db.commit()

        with pytest.raises(HTTPException) as exc:
            campaign_api.import_campaign(
                CampaignImport(
                    campaign_folder=folder.name,
                    output_policy="replace_existing",
                ),
                db,
            )

        assert exc.value.status_code == 409
        assert "active or blocked station task" in str(exc.value.detail)
        assert old_root.is_dir()
        assert (old_root / "keep.txt").read_text(encoding="utf-8") == "active run output"
        assert list(old_root.parent.glob(f"{old_root.name}.backup-run*")) == []
        assert db.query(Campaign).count() == 1
    finally:
        db.close()
        engine.dispose()


def test_parallel_demo_campaign_runs_two_tasks_and_releases_instrument_to_waiting_experiment(
    tmp_path, monkeypatch
):
    from app import services_orchestration as orchestration
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints import demo as demo_api
    from app.models import Campaign, Experiment, Machine, Task

    engine, db = _reservation_test_session()
    config = {
        "routes": {"demo_measurement": "DEMO-PC"},
        "operations": {"demo_measurement": "demo_measurement"},
        "stations": {
            "DEMO-PC": {
                "name": "Demo Machine",
                "instruments": [
                    "DEMO-INSTRUMENT",
                    "DEMO-INSTRUMENT-A",
                    "DEMO-INSTRUMENT-B",
                ],
            }
        },
        "settings": {"demo_mode_enabled": True},
    }
    monkeypatch.setattr(demo_api, "APP_CONFIG", config)
    monkeypatch.setattr(demo_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "load_config", lambda: config)
    monkeypatch.setattr(orchestration, "SessionLocal", lambda: db)

    try:
        created = demo_api.setup_parallel_demo_campaign(db)
        campaign_id = created["campaign_id"]
        campaign_api.start_campaign(campaign_id, db)

        # Two different virtual instruments allow the first two experiments
        # to receive tasks in the same scheduler tick; experiment 3 contends
        # for instrument A and must wait.
        orchestration.orchestration_tick()
        tasks = db.query(Task).order_by(Task.id).all()
        assert len(tasks) == 2
        assert {task.instrument_id for task in tasks} == {
            "DEMO-INSTRUMENT-A",
            "DEMO-INSTRUMENT-B",
        }
        assert all(task.status == "pending" for task in tasks)

        for task in tasks:
            demo_api.confirm_demo_task(task.task_id, db)
        orchestration.orchestration_tick()
        running_tasks = (
            db.query(Task)
            .filter(Task.status == "running")
            .order_by(Task.id)
            .all()
        )
        assert len(running_tasks) == 2

        # Completing experiment 1 frees instrument A. The waiting third
        # experiment receives A while experiment 2 continues to hold B.
        first_task = next(
            task for task in running_tasks if task.instrument_id == "DEMO-INSTRUMENT-A"
        )
        second_task = next(
            task for task in running_tasks if task.instrument_id == "DEMO-INSTRUMENT-B"
        )
        first_experiment_id = first_task.experiment_id
        demo_api.complete_demo_task(first_task.task_id, db)
        completion_status = orchestration._read_json(orchestration._status_file(first_task))
        assert completion_status and completion_status["state"] == "completed"
        orchestration.orchestration_tick()
        assert db.query(Task).filter_by(task_id=first_task.task_id).one().status == "completed"

        campaign = db.query(Campaign).filter_by(campaign_id=campaign_id).one()
        experiments = (
            db.query(Experiment)
            .filter(Experiment.campaign_id == campaign.id)
            .order_by(Experiment.campaign_order)
            .all()
        )
        tasks = db.query(Task).order_by(Task.id).all()
        third_experiment = experiments[2]
        demo_machine = db.query(Machine).filter_by(machine_id="DEMO-PC").one()
        instrument_available = orchestration._instrument_is_available(
            db, "DEMO-INSTRUMENT-A", demo_machine.id
        )

        assert campaign.status == "running", (
            f"Campaign stopped scheduling: {campaign.status}; "
            f"experiments={[ (exp.experiment_id, exp.status, exp.current_step_index) for exp in experiments ]}; "
            f"tasks={[ (task.instrument_id, task.status) for task in tasks ]}"
        )
        assert third_experiment.status == "running", (
            f"Waiting experiment status is {third_experiment.status}"
        )
        assert not instrument_available, (
            "The waiting experiment should reserve instrument A immediately after hand-off."
        )
        assert len(tasks) == 3
        third_task = tasks[-1]
        assert experiments[0].id == first_experiment_id
        assert experiments[0].status == "completed"
        assert second_task.status == "running"
        assert third_task.experiment_id == experiments[2].id
        assert third_task.instrument_id == "DEMO-INSTRUMENT-A"
        assert third_task.status == "pending"

        # The new task can start while experiment 2 remains active on B.
        demo_api.confirm_demo_task(third_task.task_id, db)
        orchestration.orchestration_tick()
        assert (
            db.query(Task)
            .filter(Task.status == "running")
            .count()
            == 2
        )
    finally:
        db.close()
        engine.dispose()


def test_station_result_paths_are_mapped_to_task_output_files(monkeypatch, tmp_path):
    import json
    from app import services_orchestration as orchestration
    from app.models import Task

    engine, db = _reservation_test_session()
    try:
        task = Task(
            task_id="task-result-paths",
            name="ThorCam capture",
            status="pending",
            operation="camera.capture",
        )
        db.add(task)
        db.flush()

        status_file = tmp_path / "task-result-paths.json"
        status_file.write_text(
            json.dumps({
                "task_id": "task-result-paths",
                "status": "completed",
                "result": {
                    "image_path": "data/EXP_1/EXP_1_rgb/EXP_1_rgb.png",
                    "metadata_path": "data/EXP_1/EXP_1_rgb/EXP_1_rgb_metadata.json",
                },
            }),
            encoding="utf-8",
        )
        monkeypatch.setattr(orchestration, "_status_file", lambda _: status_file)

        assert orchestration._sync_task_status(db, task)
        assert task.status == "completed"
        assert task.output_files == [
            "data/EXP_1/EXP_1_rgb/EXP_1_rgb.png",
            "data/EXP_1/EXP_1_rgb/EXP_1_rgb_metadata.json",
        ]
    finally:
        db.close()
        engine.dispose()
