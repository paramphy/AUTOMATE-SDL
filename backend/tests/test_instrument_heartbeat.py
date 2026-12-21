from app.services_orchestration import _instrument_status


def test_fresh_heartbeat_with_unavailable_camera_is_not_marked_offline():
    assert _instrument_status(False, "unavailable", True, True) == "unavailable"


def test_fresh_fault_heartbeat_is_reported_as_error():
    assert _instrument_status(None, "fault", True, True) == "error"


def test_fresh_ready_heartbeat_is_online():
    assert _instrument_status(True, "ready", True, True) == "online"


def test_stale_instrument_heartbeat_is_offline():
    assert _instrument_status(True, "ready", False, True) == "offline"


def test_instrument_without_any_heartbeat_is_unknown():
    assert _instrument_status(None, "unknown", False, False) == "unknown"
