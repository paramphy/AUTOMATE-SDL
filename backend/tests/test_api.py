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


def test_local_sdl_login_protects_api_and_records_actions(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app import main as main_module
    from app.core import auth as auth_module
    from app.database import session as database_session
    from app.database.session import Base
    from app.models import AuditLog, User

    # This test must never initialize the lab database or start the real scheduler.
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session_local = sessionmaker(
        bind=engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )
    monkeypatch.setattr(database_session, "SessionLocal", test_session_local)
    monkeypatch.setattr(auth_module, "SessionLocal", test_session_local, raising=False)
    monkeypatch.setattr(main_module, "SessionLocal", test_session_local)
    monkeypatch.setattr(main_module, "ensure_schema", lambda: None)
    monkeypatch.setattr(app.state, "disable_scheduler", True, raising=False)

    # Simulate a pre-auth placeholder user row with no usable password hash.
    legacy_db = test_session_local()
    legacy_db.add(
        User(
            username="SDL",
            display_name="Legacy placeholder",
            role="researcher",
            is_active=True,
            password_hash=None,
        )
    )
    legacy_db.commit()
    legacy_db.close()

    try:
        with TestClient(app) as test_client:
            assert test_client.get("/api/v1/health").status_code == 200
            assert test_client.get("/api/v1/machines").status_code == 401
            assert test_client.get("/api/v1/auth/setup-status").json() == {
                "setup_required": True
            }

            setup = test_client.post(
                "/api/v1/auth/setup",
                json={
                    "username": "SDL",
                    "display_name": "Laboratory operator",
                    "password": "InitialLabPassphrase2026!",
                },
            )
            assert setup.status_code == 201
            assert setup.json()["user"]["username"] == "SDL"
            assert "httponly" in setup.headers.get("set-cookie", "").lower()
            upgraded_user = test_session_local().query(User).filter_by(username="SDL").one()
            assert upgraded_user.role == "admin"
            assert upgraded_user.password_hash is not None
            assert test_client.get("/api/v1/auth/setup-status").json() == {
                "setup_required": False
            }
            assert test_client.post(
                "/api/v1/auth/setup",
                json={
                    "username": "SECOND",
                    "password": "AnotherInitialPassphrase2026!",
                },
            ).status_code == 409

            assert test_client.get("/api/v1/auth/me").status_code == 200
            assert test_client.get("/api/v1/machines").status_code == 200
            assert test_client.post(
                "/api/v1/experiments/NO_SUCH_EXPERIMENT/start"
            ).status_code == 404

            db = test_session_local()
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

            changed = test_client.post(
                "/api/v1/auth/change-password",
                json={
                    "current_password": "InitialLabPassphrase2026!",
                    "new_password": "LaboratoryPassphrase2026!",
                },
            )
            assert changed.status_code == 200
            assert test_client.post("/api/v1/auth/logout").status_code == 200
            assert test_client.get("/api/v1/machines").status_code == 401
            assert test_client.post(
                "/api/v1/auth/login",
                json={
                    "username": "SDL",
                    "password": "InitialLabPassphrase2026!",
                },
            ).status_code == 401
            assert test_client.post(
                "/api/v1/auth/login",
                json={
                    "username": "SDL",
                    "password": "LaboratoryPassphrase2026!",
                },
            ).status_code == 200
            assert test_client.get("/api/v1/machines").status_code == 200
    finally:
        engine.dispose()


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
  - technique: hyperspectral
    enabled: true
    measurement_mode: reflection
"""
    _, steps = parse_experiment_yaml(source)

    assert len(steps) == 1
    assert steps[0]["experiment_type"] == "hyperspectral"
    assert steps[0]["experiment_name"] == "hyperspectral"
    assert steps[0]["parameters"]["measurement_mode"] == "reflection"



def test_task_records_station_identity():
    from app.models import Task

    task = Task(
        task_id="task-test-instrument",
        step_id="HYPERSPECTRAL",
        name="Hyperspectral measurement",
        station_id="HYPERSPECTRAL",
    )

    assert task.station_id == "HYPERSPECTRAL"


def test_legacy_task_instrument_column_remains_for_database_compatibility():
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


def _add_reservation_test_task(db, machine_id, station_id, status, task_id):
    from app.models import Task

    task = Task(
        task_id=task_id,
        name=task_id,
        status=status,
        machine_id=machine_id,
        station_id=station_id,
        instrument_id=station_id,
    )
    db.add(task)
    db.commit()
    return task


def test_active_task_reserves_same_instrument_across_experiments():
    from app.services_orchestration import _station_is_available

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db)
        _add_reservation_test_task(db, machine.id, "RAMAN", "running", "task-exp-1-raman")

        assert not _station_is_available(db, "RAMAN", machine.id)
    finally:
        db.close()
        engine.dispose()


def test_different_instrument_on_same_machine_remains_available():
    from app.services_orchestration import _station_is_available

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db, "SULFURIZATION-PC")
        _add_reservation_test_task(db, machine.id, "SULFURIZATION", "running", "task-sulfurization")

        assert _station_is_available(db, "THORCAM", machine.id)
    finally:
        db.close()
        engine.dispose()


def test_legacy_active_task_without_instrument_id_reserves_its_machine():
    from app.services_orchestration import _station_is_available

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db, "SULFURIZATION-PC")
        _add_reservation_test_task(db, machine.id, None, "running", "legacy-task")

        assert not _station_is_available(db, "THORCAM", machine.id)
        assert not _station_is_available(db, None, machine.id)
    finally:
        db.close()
        engine.dispose()


def test_active_task_on_another_machine_still_reserves_the_same_instrument():
    from app.services_orchestration import _station_is_available

    engine, db = _reservation_test_session()
    try:
        first_machine = _add_reservation_test_machine(db, "RAMAN-PC")
        second_machine = _add_reservation_test_machine(db, "OTHER-PC")
        _add_reservation_test_task(db, first_machine.id, "RAMAN", "running", "task-raman")

        assert not _station_is_available(db, "raman", second_machine.id)
    finally:
        db.close()
        engine.dispose()


def test_terminal_task_states_release_instrument_reservation():
    from app.services_orchestration import _station_is_available
    from app.models import Task

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db)
        for status in ("completed", "failed", "cancelled"):
            db.query(Task).delete()
            _add_reservation_test_task(db, machine.id, "RAMAN", status, f"task-{status}")
            assert _station_is_available(db, "RAMAN", machine.id)
    finally:
        db.close()
        engine.dispose()


def test_pending_and_blocked_tasks_also_reserve_instrument():
    from app.services_orchestration import _station_is_available
    from app.models import Task

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db)
        for status in ("waiting_for_station", "dispatch_pending", "dispatching", "pending", "waiting_for_operator", "running", "blocked"):
            db.query(Task).delete()
            _add_reservation_test_task(db, machine.id, "RAMAN", status, f"task-{status}")
            assert not _station_is_available(db, "RAMAN", machine.id)
    finally:
        db.close()
        engine.dispose()


def test_unresolved_instrument_reserves_machine_while_task_is_active():
    from app.services_orchestration import _station_is_available

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db)
        _add_reservation_test_task(db, machine.id, "RAMAN", "running", "task-known-instrument")

        assert not _station_is_available(db, None, machine.id)
    finally:
        db.close()
        engine.dispose()



def test_unidentified_legacy_task_without_machine_id_fails_closed():
    from app.models import Task
    from app.services_orchestration import _station_is_available

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db)
        _add_reservation_test_task(db, None, None, "running", "legacy-unmapped-task")

        assert not _station_is_available(db, "RAMAN", machine.id)
    finally:
        db.close()
        engine.dispose()


def test_create_next_task_waits_when_instrument_is_reserved(monkeypatch):
    from app import services_orchestration as orchestration
    from app.models import Experiment, Task

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
        _add_reservation_test_task(db, machine.id, "DEPOSITION", "running", "task-exp-1-deposition")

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



def test_create_next_task_waits_for_station_heartbeat_then_issues(monkeypatch, tmp_path):
    import json
    from datetime import datetime, timezone
    from app import services_orchestration as orchestration
    from app.models import Experiment, Instrument, Task

    engine, db = _reservation_test_session()
    try:
        machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
        machine.is_online = False
        instrument = Instrument(
            instrument_id="DEPOSITION",
            name="Sputtering",
            status="offline",
            is_alive=False,
            machine_id=machine.id,
        )
        db.add(instrument)
        db.flush()

        config = {
            "routes": {"sputtering": "DEPOSITION"},
            "operations": {"sputtering": "sputtering"},
            "stations": {"DEPOSITION": {"machine_id": "DEPOSITION-PC"}},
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

        # Empty output folders left by failed captures must not block a retry.
        empty_output = orchestration._destination_path(
            orchestration._task_output_destination(experiment, "deposition")
        )
        empty_output.mkdir(parents=True, exist_ok=True)

        orchestration._create_next_task(db, experiment)
        task = db.query(Task).filter_by(experiment_id=experiment.id).one()
        assert task.status == "waiting_for_station"
        assert published == []

        machine.is_online = True
        instrument.is_alive = True
        instrument.status = "online"
        station_heartbeat = tmp_path / "heartbeat" / "stations" / "DEPOSITION.json"
        station_heartbeat.parent.mkdir(parents=True, exist_ok=True)
        station_heartbeat.write_text(json.dumps({
            "station_id": "DEPOSITION",
            "machine_id": "DEPOSITION-PC",
            "state": "online",
            "instrument_state": "ready",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }), encoding="utf-8")
        orchestration._create_next_task(db, experiment)

        assert task.status == "dispatch_pending"
        assert published == []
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
            "sputtering": "DEPOSITION",
            "raman": "RAMAN",
        },
        "operations": {
            "sputtering": "sputtering",
            "raman": "raman",
        },
        "stations": {
            "DEPOSITION": {"machine_id": "DEPOSITION-PC"},
            "RAMAN": {"machine_id": "RAMAN-PC"},
        },
        "settings": {"demo_mode_enabled": False},
    }
    monkeypatch.setattr(orchestration, "load_config", lambda: config)
    monkeypatch.setattr(orchestration, "_refresh_demo_heartbeats", lambda: None)
    monkeypatch.setattr(orchestration, "_apply_heartbeat", lambda session: None)
    monkeypatch.setattr(orchestration, "_sync_task_status", lambda session, task: False)
    monkeypatch.setattr(
        orchestration,
        "_station_is_ready",
        lambda db, station_id, machine_id: True,
    )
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
        # This scheduling test exercises Station contention with live Stations.
        for machine_id, instrument_id in (
            ("DEPOSITION-PC", "DEPOSITION"),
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
        assert tasks[0].station_id == "DEPOSITION"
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
            (task.experiment_id, task.station_id, task.step_id)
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
        assert (refreshed_experiments[1].id, "DEPOSITION", "DEPOSITION") in issued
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
        "routes": {"sputtering": "DEPOSITION"},
        "operations": {"sputtering": "sputtering"},
        "stations": {"DEPOSITION": {"machine_id": "DEPOSITION-PC"}},
        "settings": {"demo_mode_enabled": False},
    }




def test_standalone_import_uses_descriptive_experiment_data_folder(
    tmp_path, monkeypatch
):
    from pathlib import Path

    import pytest
    from fastapi import HTTPException

    from app import services_orchestration as orchestration
    from app.api.v1.endpoints import experiments as experiment_api
    from app.api.v1.endpoints.experiments import ExperimentImport
    from app.models import Experiment

    engine, db = _reservation_test_session()
    experiment_name = "Cu-S_SULF_t30m_P5mT_001"
    source_yaml = f"""\
schema_version: '2.0'
experiment_id: EXP_STANDALONE_001
experiment_name: {experiment_name}
description: Standalone Cu-S sulfurization test
materials:
  elements: [Cu, S]
  stoichiometry: {{}}
synthesis:
  deposition:
    enabled: true
    method: sputtering
  post_processing:
    enabled: false
characterization: []
"""
    monkeypatch.setattr(experiment_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(experiment_api, "OUTPUT_DIRECTORY", "data")
    monkeypatch.setattr(
        orchestration, "load_config", lambda: _campaign_import_test_config()
    )

    try:
        result = experiment_api.import_experiment(ExperimentImport(yaml_text=source_yaml), db)
        experiment = db.query(Experiment).one()
        expected_root = tmp_path / "data" / "standalone" / experiment_name

        assert result["name"] == experiment_name
        assert experiment.name == experiment_name
        assert Path(experiment.data_path) == expected_root

        duplicate_name_yaml = source_yaml.replace(
            "EXP_STANDALONE_001", "EXP_STANDALONE_002"
        )
        with pytest.raises(HTTPException) as exc_info:
            experiment_api.import_experiment(
                ExperimentImport(yaml_text=duplicate_name_yaml), db
            )
        assert exc_info.value.status_code == 409
    finally:
        db.close()
        engine.dispose()


def test_safe_data_folder_name_produces_a_portable_single_component():
    from app.services_orchestration import safe_data_folder_name

    assert safe_data_folder_name("../Cu/S Zn", "EXP_0001") == "_Cu_S_Zn"
    assert safe_data_folder_name("CON", "EXP_0001") == "_CON"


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
    monkeypatch.setattr(
        orchestration, "load_config", lambda: _campaign_import_test_config()
    )
    # This test covers imported IDs and output naming, not heartbeat gating.
    monkeypatch.setattr(orchestration, "_station_is_ready", lambda db, station_id, machine_id: True)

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
        assert experiment.data_path == str(
            tmp_path / "data" / campaign_name / experiment_name
        )
        assert experiment.experiment_id.startswith("EXP_0001__")

        # Internal IDs remain stable for task identity, while filesystem output
        # paths use the campaign and experiment names supplied by Campaign Manager.
        experiment.status = "running"
        orchestration._create_next_task(db, experiment)
        task = db.query(Task).one()
        assert task.name == "Deposition (sputtering)"
        assert task.destination == f"data/{campaign_name}/{experiment_name}/deposition"
        assert task.status == "dispatch_pending"
        assert published == []
        instruction = orchestration._instruction_payload(experiment, task)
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
            station_id="RAMAN",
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
            "routes": {"sputtering": "DEPOSITION"},
            "operations": {"sputtering": "sputtering"},
            "stations": {"DEPOSITION": {"machine_id": "DEPOSITION-PC"}},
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
        assert not orchestration._station_is_available(db, "DEPOSITION", task.machine_id)

        orchestration.resolve_output_conflict(db, experiment, "replace")

        backup = output.with_name(f"{output.name}.replaced-{task.task_id}")
        assert backup.is_dir()
        assert (backup / "previous_measurement.txt").read_text(encoding="utf-8") == "keep this previous result"
        assert not output.exists()
        assert task.status == "dispatch_pending"
        assert task.error is None
        assert experiment.status == "running"
        assert published == []
        instruction = orchestration._instruction_payload(experiment, task)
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
        assert orchestration._station_is_available(db, "DEPOSITION", task.machine_id)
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
    monkeypatch.setattr(
        orchestration, "load_config", lambda: _campaign_import_test_config()
    )
    # This test covers rerun data-root policy, not heartbeat gating.
    monkeypatch.setattr(orchestration, "_station_is_ready", lambda db, station_id, machine_id: True)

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
        experiment_name = "Cu-Zn-S_deposition_test"
        first_root = Path(first_exp.data_path)
        assert first_root == tmp_path / "data" / campaign_name / experiment_name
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
        assert second_root == (
            tmp_path / "data" / f"{campaign_name}__RUN2" / experiment_name
        )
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
        assert not second_root.parent.exists()

        backups = list(
            second_root.parent.parent.glob(f"{second_root.parent.name}.backup-run3-*")
        )
        assert len(backups) == 1
        assert (
            backups[0] / experiment_name / "second_run.txt"
        ).read_text(encoding="utf-8") == "retain second run until backup"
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
            Path(third_exp.data_path).relative_to(tmp_path) / "deposition"
        ).as_posix()
        assert task.destination == expected_destination
        assert task.status == "dispatch_pending"
        assert published == []
        instruction = orchestration._instruction_payload(third_exp, task)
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


def test_campaign_replace_migrates_legacy_flat_experiment_roots(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from app import services_orchestration as orchestration
    from app.api.v1.endpoints import campaigns as campaign_api
    from app.api.v1.endpoints.campaigns import CampaignImport
    from app.models import Experiment

    engine, db = _reservation_test_session()
    campaign_id = "CMP_LEGACY_LAYOUT"
    campaign_name = "Cu-Zn-S_legacy_layout"
    experiment_name = "Cu-Zn-S_legacy_experiment"
    folder = _write_campaign_import_fixture(
        tmp_path,
        folder_name=campaign_name,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        experiment_name=experiment_name,
    )
    monkeypatch.setattr(campaign_api, "_campaign_root", lambda: tmp_path)
    monkeypatch.setattr(campaign_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(campaign_api, "OUTPUT_DIRECTORY", "data")
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "OUTPUT_DIRECTORY", "data")
    monkeypatch.setattr(
        orchestration, "load_config", lambda: _campaign_import_test_config()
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

        # Simulate a campaign imported by the older flat data-folder layout.
        legacy_root = tmp_path / "data" / "EXP_LEGACY_001"
        legacy_root.mkdir(parents=True)
        legacy_marker = legacy_root / "old_measurement.txt"
        legacy_marker.write_text("preserve legacy data", encoding="utf-8")
        first_exp.data_path = str(legacy_root)
        db.commit()

        second = campaign_api.import_campaign(
            CampaignImport(
                campaign_folder=folder.name,
                output_policy="replace_existing",
            ),
            db,
        )
        second_exp = (
            db.query(Experiment)
            .filter(Experiment.campaign_id == second["id"])
            .one()
        )

        assert second["run_number"] == 2
        assert second_exp.data_path == str(
            tmp_path / "data" / f"{campaign_name}__RUN2" / experiment_name
        )
        assert not legacy_root.exists()

        backups = list(
            legacy_root.parent.glob(f"{legacy_root.name}.backup-run2-*")
        )
        assert len(backups) == 1
        assert (backups[0] / "old_measurement.txt").read_text(
            encoding="utf-8"
        ) == "preserve legacy data"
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

        # Reusing a data folder must be blocked for every non-terminal
        # dispatch/queue/execution state, not only tasks already running.
        for index, active_status in enumerate((
            "waiting_for_station",
            "dispatch_pending",
            "dispatching",
            "pending",
            "waiting_for_operator",
            "running",
            "blocked",
        )):
            active_task = Task(
                task_id=f"task-active-reimport-guard-{index}",
                name="Active Raman task",
                status=active_status,
                experiment_id=first_exp.id,
            )
            db.add(active_task)
            db.commit()

            with pytest.raises(HTTPException) as exc:
                campaign_api.import_campaign(
                    CampaignImport(
                        campaign_folder=folder.name,
                        output_policy="replace_existing",
                    ),
                    db,
                )

            assert exc.value.status_code == 409, active_status
            assert "active or blocked station task" in str(exc.value.detail)
            db.delete(active_task)
            db.commit()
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
    from copy import deepcopy

    from app.core.config import APP_CONFIG
    from app.models import Campaign, Experiment, Machine, Task

    engine, db = _reservation_test_session()
    # Use the repository's real station/instrument configuration. Only enable
    # the software simulator for this test; do not mask missing config entries
    # with a test-only station registry.
    config = deepcopy(APP_CONFIG)
    config.setdefault("settings", {})["demo_mode_enabled"] = True
    monkeypatch.setattr(demo_api, "APP_CONFIG", config)
    monkeypatch.setattr(demo_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "load_config", lambda: config)
    monkeypatch.setattr(orchestration, "SessionLocal", lambda: db)

    try:
        created = demo_api.setup_parallel_demo_campaign(db)
        campaign_id = created["campaign_id"]
        campaign_api.start_campaign(campaign_id, db)

        # Two distinct demo Stations allow the first two experiments
        # to receive tasks in the same scheduler tick; experiment 3 contends
        # for Station A and must wait.
        orchestration.orchestration_tick()
        tasks = db.query(Task).order_by(Task.id).all()
        assert len(tasks) == 2
        assert {task.station_id for task in tasks} == {
            "DEMO_SIMULATOR_A",
            "DEMO_SIMULATOR_B",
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

        # Completing experiment 1 frees Station A. The waiting third
        # experiment receives A while experiment 2 continues to hold B.
        first_task = next(
            task for task in running_tasks if task.station_id == "DEMO_SIMULATOR_A"
        )
        second_task = next(
            task for task in running_tasks if task.station_id == "DEMO_SIMULATOR_B"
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
        station_available = orchestration._station_is_available(
            db, "DEMO_SIMULATOR_A", demo_machine.id
        )

        assert campaign.status == "running", (
            f"Campaign stopped scheduling: {campaign.status}; "
            f"experiments={[ (exp.experiment_id, exp.status, exp.current_step_index) for exp in experiments ]}; "
            f"tasks={[ (task.station_id, task.status) for task in tasks ]}"
        )
        assert third_experiment.status == "running", (
            f"Waiting experiment status is {third_experiment.status}"
        )
        assert not station_available, (
            "The waiting experiment should reserve Station A immediately after hand-off."
        )
        assert len(tasks) == 3
        third_task = tasks[-1]
        assert experiments[0].id == first_experiment_id
        assert experiments[0].status == "completed"
        assert second_task.status == "running"
        assert third_task.experiment_id == experiments[2].id
        assert third_task.station_id == "DEMO_SIMULATOR_A"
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


def test_experiment_id_path_traversal_is_rejected():
    import pytest
    from app.services_orchestration import parse_experiment_yaml

    source = """\
experiment_id: ../outside
materials: {}
synthesis:
  deposition:
    enabled: true
    method: sputtering
  post_processing:
    enabled: false
characterization: []
"""
    with pytest.raises(ValueError, match="experiment_id must start"):
        parse_experiment_yaml(source)


def test_unconfigured_deposition_method_is_rejected(monkeypatch):
    import pytest
    from app import services_orchestration as orchestration

    monkeypatch.setattr(
        orchestration,
        "load_config",
        lambda: {
            "routes": {"sputtering": "DEPOSITION"},
            "operations": {"sputtering": "sputtering"},
        },
    )
    source = """\
experiment_id: EXP_UNCONFIGURED_METHOD
materials: {}
synthesis:
  deposition:
    enabled: true
    method: evaporation
  post_processing:
    enabled: false
characterization: []
"""
    with pytest.raises(ValueError, match="not fully configured"):
        orchestration.parse_experiment_yaml(source)


def test_repeated_characterization_techniques_get_unique_steps_and_outputs():
    from app.services_orchestration import parse_experiment_yaml

    source = """\
experiment_id: EXP_REPEAT_THORCAM
materials: {}
synthesis:
  deposition:
    enabled: false
  post_processing:
    enabled: false
characterization:
  - technique: thorlabs_camera
    enabled: true
  - technique: thorlabs_camera
    enabled: true
"""
    _, steps = parse_experiment_yaml(source)

    assert [step["step_id"] for step in steps] == [
        "THORLABS_CAMERA",
        "THORLABS_CAMERA_02",
    ]
    assert [step["experiment_type"] for step in steps] == ["rgb", "rgb_02"]


def test_dispatch_reconciles_existing_instruction_without_overwriting(monkeypatch, tmp_path):
    from sqlalchemy.orm import sessionmaker
    from app import services_orchestration as orchestration
    from app.models import Experiment, Machine, Task

    engine, db = _reservation_test_session()
    test_session_local = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    monkeypatch.setattr(orchestration, "SessionLocal", test_session_local)
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "INSTRUCTION_DIRECTORY", "instructions")
    monkeypatch.setattr(orchestration, "STATUS_DIRECTORY", "status")

    try:
        machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
        experiment = Experiment(
            experiment_id="EXP_DISPATCH_RECOVERY",
            name="Dispatch recovery",
            status="running",
            source_yaml="",
        )
        db.add(experiment)
        db.flush()
        task = Task(
            task_id="task-stable-dispatch-id",
            name="Sputtering",
            status="dispatch_pending",
            machine_id=machine.id,
            station_id="DEPOSITION",
            instrument_id="DEPOSITION",
            experiment_id=experiment.id,
        )
        db.add(task)
        db.commit()

        instruction_path = (
            tmp_path / "instructions" / "DEPOSITION" /
            "task-stable-dispatch-id.json"
        )
        instruction_path.parent.mkdir(parents=True, exist_ok=True)
        original = '{"task_id":"task-stable-dispatch-id","sentinel":"keep"}'
        instruction_path.write_text(original, encoding="utf-8")

        orchestration._dispatch_pending_instructions()

        db.expire_all()
        recovered = db.query(Task).filter_by(task_id=task.task_id).one()
        assert recovered.status == "pending"
        assert instruction_path.read_text(encoding="utf-8") == original
    finally:
        db.close()
        engine.dispose()


def test_unissued_task_is_cancelled_but_published_task_is_preserved(monkeypatch, tmp_path):
    from app import services_orchestration as orchestration
    from app.models import Experiment, Machine, Task

    engine, db = _reservation_test_session()
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "INSTRUCTION_DIRECTORY", "instructions")
    monkeypatch.setattr(orchestration, "STATUS_DIRECTORY", "status")
    try:
        machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
        experiment = Experiment(
            experiment_id="EXP_STOP_QUEUE",
            name="Stop queue",
            status="stopped",
            source_yaml="",
        )
        db.add(experiment)
        db.flush()

        queued = Task(
            task_id="task-not-published",
            name="Queued task",
            status="waiting_for_station",
            machine_id=machine.id,
            station_id="DEPOSITION",
            instrument_id="DEPOSITION",
            experiment_id=experiment.id,
        )
        db.add(queued)
        db.flush()
        assert orchestration.cancel_unissued_task(
            db, queued, "test_stop", "Stopped before publication."
        )
        assert queued.status == "cancelled"

        dispatching = Task(
            task_id="task-already-published",
            name="Published task",
            status="dispatch_pending",
            machine_id=machine.id,
            station_id="DEPOSITION",
            instrument_id="DEPOSITION",
            experiment_id=experiment.id,
        )
        db.add(dispatching)
        db.flush()
        instruction_path = (
            tmp_path / "instructions" / "DEPOSITION" /
            "task-already-published.json"
        )
        instruction_path.parent.mkdir(parents=True, exist_ok=True)
        instruction_path.write_text("{}", encoding="utf-8")
        assert not orchestration.cancel_unissued_task(
            db, dispatching, "test_stop", "Should remain reserved."
        )
        assert dispatching.status == "dispatch_pending"

        dispatch_claimed = Task(
            task_id="task-dispatch-claimed",
            name="Dispatch already claimed",
            status="dispatching",
            machine_id=machine.id,
            station_id="DEPOSITION",
            instrument_id="DEPOSITION",
            experiment_id=experiment.id,
        )
        db.add(dispatch_claimed)
        db.flush()
        assert not orchestration.cancel_unissued_task(
            db, dispatch_claimed, "test_stop", "Dispatch claim already won."
        )
        assert dispatch_claimed.status == "dispatching"
    finally:
        db.close()
        engine.dispose()


def test_scheduler_error_is_isolated_to_one_experiment(monkeypatch):
    from app import services_orchestration as orchestration
    from app.models import Experiment

    engine, db = _reservation_test_session()
    try:
        experiment = Experiment(
            experiment_id="EXP_BROKEN_STEP",
            name="Broken step",
            status="running",
            source_yaml="",
        )
        db.add(experiment)
        db.flush()
        monkeypatch.setattr(
            orchestration,
            "_create_next_task",
            lambda _db, _exp: (_ for _ in ()).throw(ValueError("bad experiment")),
        )

        assert not orchestration._safe_create_next_task(db, experiment)
        assert experiment.status == "needs_attention"
        assert experiment.control_command == "scheduler_error"
        assert experiment.scheduler_error == "ValueError: bad experiment"
    finally:
        db.close()
        engine.dispose()


def test_active_learning_api_requires_authentication():
    assert client.get("/api/v1/active-learning/status").status_code == 401
    assert client.post("/api/v1/active-learning/start").status_code == 401


def test_active_learning_candidate_csv_summary_validates_schema_and_ids(monkeypatch, tmp_path):
    import csv

    from app.api.v1.endpoints import active_learning

    candidate_file = tmp_path / "candidate_pool.csv"
    fields = [
        active_learning.CANDIDATE_ID_COLUMN,
        *active_learning.PARAMETER_COLUMNS,
        *active_learning.OUTCOME_COLUMNS,
        active_learning.EXPERIMENT_STATUS_COLUMN,
    ]
    row = {
        active_learning.CANDIDATE_ID_COLUMN: "CAND-001",
        active_learning.EXPERIMENT_STATUS_COLUMN: "COMPLETED",
    }
    row.update({name: "1.0" for name in active_learning.PARAMETER_COLUMNS})
    row.update({name: "" for name in active_learning.OUTCOME_COLUMNS})

    with candidate_file.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerow(row)

    monkeypatch.setattr(active_learning, "CANDIDATE_FILE", candidate_file)
    summary = active_learning._candidate_file_summary()

    assert summary["exists"] is True
    assert summary["valid"] is True
    assert summary["rows"] == 1
    assert summary["completed"] == 1


def test_active_learning_candidate_csv_rejects_duplicate_ids(monkeypatch, tmp_path):
    import csv

    from app.api.v1.endpoints import active_learning

    candidate_file = tmp_path / "candidate_pool.csv"
    fields = [
        active_learning.CANDIDATE_ID_COLUMN,
        *active_learning.PARAMETER_COLUMNS,
        *active_learning.OUTCOME_COLUMNS,
    ]
    row = {active_learning.CANDIDATE_ID_COLUMN: "CAND-001"}
    row.update({name: "1.0" for name in active_learning.PARAMETER_COLUMNS})
    row.update({name: "" for name in active_learning.OUTCOME_COLUMNS})

    with candidate_file.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerow(row)
        writer.writerow(row)

    monkeypatch.setattr(active_learning, "CANDIDATE_FILE", candidate_file)
    summary = active_learning._candidate_file_summary()

    assert summary["valid"] is False
    assert "Duplicate candidate_id" in summary["error"]
