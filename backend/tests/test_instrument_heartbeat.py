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



def test_live_instrument_heartbeat_keeps_shared_machine_online(monkeypatch, tmp_path):
    import json

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database.session import Base
    from app.models import Instrument, Machine

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    monkeypatch.setattr(orchestration, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(orchestration, "HEARTBEAT_DIRECTORY", "heartbeat")

    try:
        machine = Machine(
            machine_id="SULFURIZATION-PC",
            name="Sulfurization PC",
            status="offline",
            is_online=False,
        )
        db.add(machine)
        db.flush()
        instrument = Instrument(
            instrument_id="SULFURIZATION",
            name="Sulfurization",
            status="offline",
            is_alive=False,
            machine_id=machine.id,
        )
        db.add(instrument)
        db.commit()

        heartbeat_path = (
            tmp_path / "heartbeat" / "stations" / "SULFURIZATION.json"
        )
        heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
        heartbeat_path.write_text(
            json.dumps({
                "station_id": "SULFURIZATION",
                "machine_id": "SULFURIZATION-PC",
                "state": "online",
                "instrument_state": "ready",
                "alive": True,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }),
            encoding="utf-8",
        )

        orchestration._apply_heartbeat(db)

        assert instrument.is_alive is True
        assert machine.is_online is True
        assert machine.status == "online"
    finally:
        db.close()
        engine.dispose()
