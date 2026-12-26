from datetime import datetime, timedelta, timezone

from app import services_orchestration as orchestration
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



def test_small_future_heartbeat_clock_skew_is_tolerated(monkeypatch):
    monkeypatch.setattr(orchestration, "HEARTBEAT_FUTURE_TOLERANCE_SECONDS", 5)
    now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)

    assert orchestration._heartbeat_is_fresh(now + timedelta(seconds=3), now, 45)
    assert not orchestration._heartbeat_is_fresh(now + timedelta(seconds=6), now, 45)


def test_stale_heartbeat_is_still_rejected_with_clock_skew_tolerance(monkeypatch):
    monkeypatch.setattr(orchestration, "HEARTBEAT_FUTURE_TOLERANCE_SECONDS", 5)
    now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)

    assert orchestration._heartbeat_is_fresh(now - timedelta(seconds=45), now, 45)
    assert not orchestration._heartbeat_is_fresh(now - timedelta(seconds=46), now, 45)
