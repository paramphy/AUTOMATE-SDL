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
        assert [exp.status for exp in experiments] == ["paused", "paused", "paused"]
        assert campaign.status == "stopped"
        original_steps = [exp.current_step_index for exp in experiments]

        reopen_campaign(campaign.campaign_id, db)
        assert campaign.status == "paused"
        assert [exp.status for exp in experiments] == ["paused", "paused", "paused"]
        assert [exp.current_step_index for exp in experiments] == original_steps

        resume_campaign(campaign.campaign_id, db)
        assert campaign.status == "running"
        assert [exp.status for exp in experiments] == ["running", "running", "running"]
    finally:
        db.close()
        engine.dispose()


def test_campaign_scheduler_pipelines_experiments_across_instruments(monkeypatch, tmp_path):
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
    shared_root = tmp_path / "orchestration"
    shared_root.mkdir()
    monkeypatch.setattr(orchestration, "SHARED_ROOT", shared_root)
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
    monkeypatch.setattr(
        orchestration, "load_config", lambda: _campaign_import_test_config()
    )
    shared_root = tmp_path / "orchestration"
    shared_root.mkdir()
    monkeypatch.setattr(orchestration, "SHARED_ROOT", shared_root)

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


def test_reopen_campaign_recovers_legacy_aborted_experiments_from_task_history():
    from app.api.v1.endpoints.campaigns import reopen_campaign
    from app.models import Campaign, Experiment, Task

    engine, db = _reservation_test_session()
    try:
        campaign = Campaign(
            campaign_id="LEGACY_STOPPED_CAMPAIGN",
            name="Legacy stopped campaign",
            status="stopped",
            current_experiment_id="EXP_LEGACY_FAILED",
        )
        db.add(campaign)
        db.flush()
        completed_child = Experiment(
            experiment_id="EXP_LEGACY_DONE",
            name="Previously completed step",
            campaign_id=campaign.id,
            campaign_order=1,
            status="aborted",
            current_step_index=2,
        )
        unstarted_child = Experiment(
            experiment_id="EXP_LEGACY_NEW",
            name="Never started",
            campaign_id=campaign.id,
            campaign_order=2,
            status="aborted",
            current_step_index=0,
        )
        failed_child = Experiment(
            experiment_id="EXP_LEGACY_FAILED",
            name="Failed while stopped",
            campaign_id=campaign.id,
            campaign_order=3,
            status="aborted",
            current_step_index=1,
        )
        db.add_all([completed_child, unstarted_child, failed_child])
        db.flush()
        db.add_all([
            Task(
                task_id="legacy-completed-task",
                name="Completed task",
                status="completed",
                experiment_id=completed_child.id,
            ),
            Task(
                task_id="legacy-failed-task",
                name="Failed task",
                status="failed",
                experiment_id=failed_child.id,
            ),
        ])
        db.commit()

        reopen_campaign(campaign.campaign_id, db)

        assert campaign.status == "needs_attention"
        assert completed_child.status == "paused"
        assert unstarted_child.status == "queued"
        assert failed_child.status == "needs_attention"
        assert completed_child.current_step_index == 2
        assert unstarted_child.current_step_index == 0
        assert failed_child.current_step_index == 1
        assert campaign.current_experiment_id == failed_child.experiment_id
    finally:
        db.close()
        engine.dispose()


def test_standalone_experiment_stop_reopen_and_resume_preserve_task_progress():
    from app.api.v1.endpoints.experiments import stop, reopen, resume
    from app.models import Experiment, Task

    engine, db = _reservation_test_session()
    try:
        experiment = Experiment(
            experiment_id="EXP_STANDALONE_RECOVERY",
            name="Standalone recovery",
            status="running",
            current_step_index=2,
            source_yaml="",
        )
        db.add(experiment)
        db.flush()
        task = Task(
            task_id="standalone-running-task",
            name="Current physical operation",
            status="running",
            experiment_id=experiment.id,
        )
        db.add(task)
        db.commit()

        stop(experiment.experiment_id, db)
        assert experiment.status == "stopped"
        assert experiment.current_step_index == 2
        assert task.status == "running"

        reopen(experiment.experiment_id, db)
        assert experiment.status == "paused"
        assert experiment.current_step_index == 2
        assert task.status == "running"

        resume(experiment.experiment_id, db)
        assert experiment.status == "running"
        assert experiment.current_step_index == 2
        assert task.status == "running"
    finally:
        db.close()
        engine.dispose()


def test_existing_output_blocks_instruction_publication_and_requires_resolution(monkeypatch, tmp_path):
    import json

    from app import services_orchestration as orchestration
    from app.models import Experiment, Task

    engine, db = _reservation_test_session()
    try:
        monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
        monkeypatch.setattr(orchestration, "load_config", lambda: _campaign_import_test_config())
        machine = _add_reservation_test_machine(db, "DEPOSITION-PC")
        experiment = Experiment(
            experiment_id="EXP_OUTPUT_CONFLICT",
            name="Output conflict test",
            status="running",
            source_yaml="""\
experiment_id: EXP_OUTPUT_CONFLICT
description: Output conflict test
materials: {}
synthesis:
  deposition:
    enabled: true
    method: sputtering
  post_processing:
    enabled: false
characterization: []
""",
            current_step_index=0,
        )
        db.add(experiment)
        db.flush()

        output_dir = (
            tmp_path
            / "data"
            / experiment.experiment_id
            / f"{experiment.experiment_id}_deposition"
        )
        output_dir.mkdir(parents=True)
        (output_dir / "previous_measurement.csv").write_text("keep this data", encoding="utf-8")

        published = []
        monkeypatch.setattr(
            orchestration,
            "_atomic_json",
            lambda path, payload: published.append((path, payload)),
        )

        orchestration._create_next_task(db, experiment)
        task = db.query(Task).one()
        details = json.loads(task.error)

        assert experiment.status == "needs_attention"
        assert experiment.current_step_index == 0
        assert task.status == "blocked"
        assert details["code"] == "output_exists"
        assert details["destination"] == (
            f"data/{experiment.experiment_id}/{experiment.experiment_id}_deposition"
        )
        assert (output_dir / "previous_measurement.csv").read_text(encoding="utf-8") == "keep this data"
        assert published == []
    finally:
        db.close()
        engine.dispose()


def test_replace_output_conflict_backs_up_existing_directory_before_retry(monkeypatch, tmp_path):
    import json

    from app.api.v1.endpoints.campaigns import (
        OutputConflictResolution,
        resolve_campaign_output_conflict,
    )
    from app import services_orchestration as orchestration
    from app.models import Campaign, Experiment, Task

    engine, db = _reservation_test_session()
    try:
        monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
        destination = "data/EXP_BACKUP/EXP_BACKUP_raman"
        output_dir = tmp_path / destination
        output_dir.mkdir(parents=True)
        (output_dir / "old_spectrum.csv").write_text("preserve me", encoding="utf-8")

        campaign = Campaign(
            campaign_id="CAMPAIGN_OUTPUT_BACKUP",
            name="Output backup campaign",
            status="needs_attention",
            current_experiment_id="EXP_BACKUP",
        )
        db.add(campaign)
        db.flush()
        experiment = Experiment(
            experiment_id="EXP_BACKUP",
            name="Output backup experiment",
            campaign_id=campaign.id,
            campaign_order=1,
            status="needs_attention",
            current_step_index=2,
            source_yaml="",
        )
        db.add(experiment)
        db.flush()
        task = Task(
            task_id="task-output-conflict-1234",
            name="Raman measurement",
            step_id="RAMAN",
            status="blocked",
            destination=destination,
            experiment_id=experiment.id,
            error=json.dumps({
                "code": "output_exists",
                "message": "Output already exists.",
                "destination": destination,
                "step_index": 1,
            }),
        )
        db.add(task)
        db.commit()

        result = resolve_campaign_output_conflict(
            campaign.campaign_id,
            experiment.experiment_id,
            OutputConflictResolution(task_id=task.task_id, action="replace"),
            db,
        )

        backup = tmp_path / result["backup_destination"]
        assert backup.is_dir()
        assert (backup / "old_spectrum.csv").read_text(encoding="utf-8") == "preserve me"
        assert not output_dir.exists()
        assert task.status == "cancelled"
        assert experiment.status == "running"
        assert experiment.retry_step_index == 1
        assert campaign.status == "running"
    finally:
        db.close()
        engine.dispose()

