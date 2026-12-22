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
