[object Object]

# Instrument identity is resolved once when a task is created and then stored
# on the task record. Ambiguous multi-instrument stations must not be guessed.
def test_resolve_instrument_id_prefers_explicit_selection(monkeypatch):
    from app import services_orchestration as orchestration

    monkeypatch.setattr(orchestration, "_station_dirs", lambda: {
        "SULFURIZATION-PC": {"instruments": ["SULFURIZATION", "THORCAM"]}
    })
    step = {"step_id": "CUSTOM_STEP", "operation": "custom", "instrument_id": "THORCAM"}
    assert orchestration._resolve_instrument_id(step, "SULFURIZATION-PC") == "THORCAM"


def test_resolve_instrument_id_matches_configured_operation(monkeypatch):
    from app import services_orchestration as orchestration
    monkeypatch.setattr(orchestration, "_station_dirs", lambda: {
        "SULFURIZATION-PC": {"instruments": ["SULFURIZATION", "THORCAM"]}
    })
    step = {"step_id": "POST_PROCESSING", "operation": "sulfurization"}
    assert orchestration._resolve_instrument_id(step, "SULFURIZATION-PC") == "SULFURIZATION"


def test_resolve_instrument_id_keeps_thorcam_compatibility(monkeypatch):
    from app import services_orchestration as orchestration
    monkeypatch.setattr(orchestration, "_station_dirs", lambda: {
        "SULFURIZATION-PC": {"instruments": ["SULFURIZATION", "THORCAM"]}
    })
    step = {"step_id": "THORLABS_CAMERA", "operation": "camera.capture"}
    assert orchestration._resolve_instrument_id(step, "SULFURIZATION-PC") == "THORCAM"


def test_resolve_instrument_id_uses_single_configured_instrument(monkeypatch):
    from app import services_orchestration as orchestration
    monkeypatch.setattr(orchestration, "_station_dirs", lambda: {
        "DEPOSITION-PC": {"instruments": ["SPUTTERING"]}
    })
    step = {"step_id": "DEPOSITION", "operation": "sputtering"}
    assert orchestration._resolve_instrument_id(step, "DEPOSITION-PC") == "SPUTTERING"


def test_resolve_instrument_id_does_not_guess_on_ambiguous_station(monkeypatch):
    from app import services_orchestration as orchestration
    monkeypatch.setattr(orchestration, "_station_dirs", lambda: {
        "SULFURIZATION-PC": {"instruments": ["SULFURIZATION", "THORCAM"]}
    })
    step = {"step_id": "UNKNOWN_STEP", "operation": "unknown_operation"}
    assert orchestration._resolve_instrument_id(step, "SULFURIZATION-PC") is None


def test_task_model_exposes_persisted_instrument_identity():
    from app.models import Task
    from app.database.schema_compat import COLUMNS
    assert hasattr(Task, "instrument_id")
    assert COLUMNS["tasks"]["instrument_id"] == "VARCHAR(100)"
