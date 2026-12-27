from datetime import datetime, timezone

import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.session import Base
from app.models import Campaign, Experiment, Task
from app import services_orchestration as orchestration


SOURCE_YAML = """schema_version: '2.0'
campaign_id: CMP_TEST
campaign_name: Test campaign
experiment_id: EXP_0009
generated_at: '2026-12-25T16:23:16+00:00'
materials:
  elements: [Cu, Zn]
  stoichiometry: {Cu: 0.85, Zn: 0.15}
sample_id: SAMPLE_CUS_009
sample_metadata:
  sample_name: Cu-S combinatorial sample 009
  substrate: Fused silica
  geometry: Circular
  substrate_position: P1
  operator_notes: Sample has a visible deposition gradient.
synthesis:
  deposition:
    enabled: true
    method: Sputtering
    substrate: Fused silica
    sample_geometry: Circular
    setpoints:
      thickness_AD: 784.6
      composition:
        Cu: 0.85
        Zn: 0.15
      pressure_mTorr: 1.98
      rate_%: 614.4
      combi: true
  post_processing:
    enabled: true
    methods:
    - Sulfurization
    method: Sulfurization
    atmosphere: Sulfur vapour
    setpoints:
      steps:
      - gas_pressures_hPa:
          Sulfur vapour: 21.12
        flow: false
        ramp_C/min: 24.61
        temperature_C: 427.3
        time_min: 14.73
      cool_-C/min: 71.27
      quench_at_%: 197.07
      forced_cooling: true
    recipe_reference: null
characterization:
  - technique: hyperspectral
    enabled: true
    mode: reflection_and_transmission
    processing: default
campaign_definition: ../../campaign_master.yaml
experiment_name: Cu-S_SULF_P1p982mT_009
operator_instructions: Prepare sample before characterization.
"""


def _progress_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    return engine, db


def _add_progress_experiment(db, status="running"):
    campaign = Campaign(
        campaign_id="CMP_TEST__RUN2",
        source_campaign_id="CMP_TEST",
        run_number=2,
        name="Test campaign",
        status="running",
    )
    db.add(campaign)
    db.flush()

    experiment = Experiment(
        experiment_id="EXP_0009__RUN2",
        source_experiment_id="EXP_0009",
        name="Cu-Zn-S_SULF_t30m_P5mT_001",
        campaign_id=campaign.id,
        campaign_order=9,
        status=status,
        data_path="data/CMP_TEST__RUN2/Cu-Zn-S_SULF_t30m_P5mT_001",
        source_yaml=SOURCE_YAML,
        control_command="run",
        current_step_index=2,
    )
    db.add(experiment)
    db.flush()
    return campaign, experiment


def _configure_progress_writer(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(
        orchestration,
        "load_config",
        lambda: {
            "routes": {
                "sputtering": "DEPOSITION-PC",
                "sulfurization": "SULFURIZATION-PC",
                "hyperspectral": "HYPERSPECTRAL-PC",
            },
            "operations": {
                "sputtering": "sputtering",
                "sulfurization": "sulfurization",
                "hyperspectral": "hyperspectral",
            },
            "stations": {},
        },
    )


def test_progress_yaml_preserves_setup_and_tracks_step_attempts(monkeypatch, tmp_path):
    engine, db = _progress_session()
    _configure_progress_writer(monkeypatch, tmp_path)
    try:
        campaign, experiment = _add_progress_experiment(db)

        db.add_all([
            Task(
                task_id="task-deposition",
                step_id="DEPOSITION",
                name="Deposition (Sputtering)",
                task_type="sputtering",
                status="completed",
                destination="data/CMP_TEST__RUN2/Cu-Zn-S_SULF_t30m_P5mT_001/sputtering",
                experiment_id=experiment.id,
                completed_at=datetime(2026, 12, 25, 16, 30, tzinfo=timezone.utc),
            ),
            Task(
                task_id="task-sulfurization",
                step_id="POST_PROCESSING",
                name="Post-processing (Sulfurization)",
                task_type="sulfurization",
                status="completed",
                destination="data/CMP_TEST__RUN2/Cu-Zn-S_SULF_t30m_P5mT_001/sulfurization",
                experiment_id=experiment.id,
                completed_at=datetime(2026, 12, 25, 16, 31, tzinfo=timezone.utc),
            ),
            Task(
                task_id="task-hyperspectral",
                step_id="HYPERSPECTRAL",
                name="Hyperspectral characterization",
                task_type="hyperspectral",
                status="running",
                destination="data/CMP_TEST__RUN2/Cu-Zn-S_SULF_t30m_P5mT_001/hyperspectral",
                experiment_id=experiment.id,
                started_at=datetime(2026, 12, 25, 16, 31, tzinfo=timezone.utc),
            ),
        ])
        db.flush()

        path = orchestration.write_experiment_progress(db, experiment)
        saved = yaml.safe_load(path.read_text(encoding="utf-8"))
        progress = saved["progress"]

        assert path.name == "experiment_progress.yaml"
        # All setup fields remain at the document root, but the output ID
        # comes from the descriptive experiment data folder, not exp001 or
        # the internal hash-based database ID.
        expected_setup = yaml.safe_load(SOURCE_YAML)
        expected_setup["experiment_id"] = path.parent.name
        assert {key: value for key, value in saved.items() if key != "progress"} == expected_setup
        assert saved["campaign_id"] == "CMP_TEST"
        assert saved["experiment_id"] == "Cu-Zn-S_SULF_t30m_P5mT_001"
        assert saved["experiment_id"] == path.parent.name
        assert saved["experiment_id"] != "EXP_0009"
        assert saved["experiment_id"] != experiment.experiment_id
        assert saved["campaign_definition"] == "../../campaign_master.yaml"
        assert saved["materials"]["elements"] == ["Cu", "Zn"]
        assert saved["materials"]["stoichiometry"] == {"Cu": 0.85, "Zn": 0.15}
        assert "areal_density" not in saved["materials"]
        assert saved["synthesis"]["deposition"]["setpoints"]["composition"] == {
            "Cu": 0.85,
            "Zn": 0.15,
        }
        assert saved["sample_id"] == "SAMPLE_CUS_009"
        assert saved["sample_metadata"]["operator_notes"] == "Sample has a visible deposition gradient."
        assert saved["synthesis"]["deposition"]["setpoints"]["pressure_mTorr"] == 1.98
        assert saved["synthesis"]["post_processing"]["setpoints"]["steps"][0]["temperature_C"] == 427.3
        assert saved["synthesis"]["post_processing"]["setpoints"]["steps"][0]["gas_pressures_hPa"]["Sulfur vapour"] == 21.12
        assert saved["characterization"][0]["processing"] == "default"

        assert set(progress) == {"started", "stopped", "done", "steps"}
        assert progress["started"] is True
        assert progress["stopped"] is False
        assert progress["done"] is False
        assert [step["step_id"] for step in progress["steps"]] == [
            "DEPOSITION",
            "POST_PROCESSING",
            "HYPERSPECTRAL",
        ]
        assert all(set(step) == {"step_id", "name", "started", "stopped", "done"} for step in progress["steps"])
        assert progress["steps"][0]["started"] is True
        assert progress["steps"][0]["done"] is True
        assert progress["steps"][0]["stopped"] is False
        assert progress["steps"][1]["started"] is True
        assert progress["steps"][1]["done"] is True
        assert progress["steps"][1]["stopped"] is False
        assert progress["steps"][2]["started"] is True
        assert progress["steps"][2]["done"] is False
        assert progress["steps"][2]["stopped"] is False

    finally:
        db.close()
        engine.dispose()


def test_stopped_progress_marks_unfinished_steps(monkeypatch, tmp_path):
    engine, db = _progress_session()
    _configure_progress_writer(monkeypatch, tmp_path)
    try:
        _, experiment = _add_progress_experiment(db, status="stopped")
        db.add(Task(
            task_id="task-deposition-still-running",
            step_id="DEPOSITION",
            name="Deposition (Sputtering)",
            task_type="sputtering",
            status="running",
            destination="data/CMP_TEST__RUN2/Cu-Zn-S_SULF_t30m_P5mT_001/sputtering",
            experiment_id=experiment.id,
            started_at=datetime(2026, 12, 25, 16, 31, tzinfo=timezone.utc),
        ))
        db.flush()

        path = orchestration.write_experiment_progress(db, experiment)
        saved = yaml.safe_load(path.read_text(encoding="utf-8"))
        progress = saved["progress"]

        assert set(progress) == {"started", "stopped", "done", "steps"}
        assert progress["started"] is True
        assert progress["stopped"] is True
        assert progress["done"] is False
        assert progress["steps"][0]["started"] is True
        assert progress["steps"][0]["stopped"] is True
        assert progress["steps"][0]["done"] is False
        assert progress["steps"][1]["started"] is False
        assert progress["steps"][1]["stopped"] is True
        assert progress["steps"][1]["done"] is False

    finally:
        db.close()
        engine.dispose()



def test_done_progress_records_boolean_completion_flags(monkeypatch, tmp_path):
    engine, db = _progress_session()
    _configure_progress_writer(monkeypatch, tmp_path)
    try:
        _, experiment = _add_progress_experiment(db, status="completed")
        deposition_done = datetime(2026, 12, 25, 16, 30, tzinfo=timezone.utc)
        hyperspectral_done = datetime(2026, 12, 25, 16, 42, tzinfo=timezone.utc)
        db.add_all([
            Task(
                task_id="task-deposition-done",
                step_id="DEPOSITION",
                name="Deposition (Sputtering)",
                task_type="sputtering",
                status="completed",
                destination="data/CMP_TEST__RUN2/Cu-Zn-S_SULF_t30m_P5mT_001/sputtering",
                experiment_id=experiment.id,
                started_at=datetime(2026, 12, 25, 16, 20, tzinfo=timezone.utc),
                completed_at=deposition_done,
            ),
            Task(
                task_id="task-sulfurization-done",
                step_id="POST_PROCESSING",
                name="Post-processing (Sulfurization)",
                task_type="sulfurization",
                status="completed",
                destination="data/CMP_TEST__RUN2/Cu-Zn-S_SULF_t30m_P5mT_001/sulfurization",
                experiment_id=experiment.id,
                started_at=datetime(2026, 12, 25, 16, 32, tzinfo=timezone.utc),
                completed_at=datetime(2026, 12, 25, 16, 34, tzinfo=timezone.utc),
            ),
            Task(
                task_id="task-hyperspectral-done",
                step_id="HYPERSPECTRAL",
                name="Hyperspectral characterization",
                task_type="hyperspectral",
                status="completed",
                destination="data/CMP_TEST__RUN2/Cu-Zn-S_SULF_t30m_P5mT_001/hyperspectral",
                experiment_id=experiment.id,
                started_at=datetime(2026, 12, 25, 16, 35, tzinfo=timezone.utc),
                completed_at=hyperspectral_done,
            ),
        ])
        db.flush()

        path = orchestration.write_experiment_progress(db, experiment)
        progress = yaml.safe_load(path.read_text(encoding="utf-8"))["progress"]

        assert set(progress) == {"started", "stopped", "done", "steps"}
        assert progress["started"] is True
        assert progress["stopped"] is False
        assert progress["done"] is True
        assert all(step["started"] is True for step in progress["steps"])
        assert all(step["done"] is True for step in progress["steps"])
        assert all(step["stopped"] is False for step in progress["steps"])
    finally:
        db.close()
        engine.dispose()



def test_legacy_areal_density_is_omitted_from_progress_file(monkeypatch, tmp_path):
    engine, db = _progress_session()
    _configure_progress_writer(monkeypatch, tmp_path)
    try:
        _, experiment = _add_progress_experiment(db)
        experiment.source_yaml = SOURCE_YAML.replace(
            "stoichiometry: {Cu: 0.85, Zn: 0.15}",
            "stoichiometry: {Cu: 0.85, Zn: 0.15}\n  areal_density: 725.5",
        )

        path = orchestration.write_experiment_progress(db, experiment)
        saved = yaml.safe_load(path.read_text(encoding="utf-8"))

        assert "areal_density" not in saved["materials"]
        assert saved["materials"]["elements"] == ["Cu", "Zn"]
    finally:
        db.close()
        engine.dispose()



def test_pending_station_task_is_not_marked_as_started(monkeypatch, tmp_path):
    engine, db = _progress_session()
    _configure_progress_writer(monkeypatch, tmp_path)
    try:
        _, experiment = _add_progress_experiment(db, status="running")
        db.add(Task(
            task_id="task-deposition-pending",
            step_id="DEPOSITION",
            name="Deposition (Sputtering)",
            task_type="sputtering",
            status="pending",
            destination="data/CMP_TEST__RUN2/Cu-Zn-S_SULF_t30m_P5mT_001/sputtering",
            experiment_id=experiment.id,
        ))
        db.flush()

        path = orchestration.write_experiment_progress(db, experiment)
        progress = yaml.safe_load(path.read_text(encoding="utf-8"))["progress"]

        # The experiment workflow has started, but the station task is still
        # pending (e.g. waiting for sample loading confirmation).
        assert progress["started"] is True
        assert progress["steps"][0]["started"] is False
        assert progress["steps"][0]["done"] is False
        assert progress["steps"][0]["stopped"] is False
    finally:
        db.close()
        engine.dispose()
