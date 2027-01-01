from __future__ import annotations

import errno
import sys
from pathlib import Path

import pytest

from app import services_orchestration as orchestration
from app.api.v1.endpoints import health as health_api
from app.core import shared_storage


def test_control_center_probe_checks_read_write_and_cleans_probe(tmp_path, monkeypatch):
    monkeypatch.setattr(shared_storage, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(shared_storage, "HEARTBEAT_DIRECTORY", "heartbeat")

    result = shared_storage.check_shared_storage(force=True)

    assert result["available"] is True
    assert result["error_code"] is None
    assert (tmp_path / "heartbeat").is_dir()
    assert list((tmp_path / "heartbeat").glob(".sdl-control-center-probe-*.tmp")) == []


def test_control_center_probe_reports_missing_network_share(tmp_path, monkeypatch):
    missing_root = tmp_path / "not-mounted"
    monkeypatch.setattr(shared_storage, "SHARED_ROOT", missing_root)
    monkeypatch.setattr(shared_storage, "HEARTBEAT_DIRECTORY", "heartbeat")

    result = shared_storage.check_shared_storage(force=True)

    assert result["available"] is False
    assert result["error_code"] == "not_mounted"
    assert "contact the researcher" in result["message"].lower()
    assert not missing_root.exists()


def test_control_center_probe_reports_write_permission_failure(tmp_path, monkeypatch):
    heartbeat = tmp_path / "heartbeat"
    heartbeat.mkdir()
    monkeypatch.setattr(shared_storage, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(shared_storage, "HEARTBEAT_DIRECTORY", "heartbeat")

    def deny_probe(*args, **kwargs):
        raise PermissionError(errno.EACCES, "permission denied")

    monkeypatch.setattr(shared_storage.os, "open", deny_probe)

    result = shared_storage.check_shared_storage(force=True)

    assert result["available"] is False
    assert result["error_code"] == "permission_denied"


def test_health_endpoint_includes_shared_storage_condition(monkeypatch):
    expected = {
        "available": False,
        "checked_at": "2027-01-01T12:00:00+00:00",
        "error_code": "not_mounted",
        "message": "Shared storage unavailable.",
    }
    monkeypatch.setattr(health_api, "check_shared_storage", lambda: expected)

    result = health_api.health()

    assert result["status"] == "ok"
    assert result["shared_storage"] == expected


def test_orchestrator_does_not_schedule_when_shared_storage_is_unavailable(monkeypatch):
    monkeypatch.setattr(
        orchestration,
        "check_shared_storage",
        lambda **kwargs: {"available": False, "message": "Share unavailable."},
    )

    def unexpected_scheduler_work():
        raise AssertionError("Scheduler must stop before reading or writing the share.")

    monkeypatch.setattr(orchestration, "_refresh_demo_heartbeats", unexpected_scheduler_work)

    assert orchestration.orchestration_tick() is None


STATION_DIRECTORY = (
    Path(__file__).resolve().parents[2]
    / "sdl_station_starter"
    / "stations"
)
sys.path.insert(0, str(STATION_DIRECTORY))
from sdl_shared_storage_guard import (  # noqa: E402
    SharedStorageUnavailable,
    verify_shared_storage,
)


def test_station_guard_checks_shared_root_write_access_and_cleans_probe(tmp_path):
    verify_shared_storage(tmp_path, "TEST-STATION", force=True)

    heartbeat = tmp_path / "heartbeat"
    assert heartbeat.is_dir()
    assert list(heartbeat.glob(".sdl-TEST-STATION-*.tmp")) == []


def test_station_guard_blocks_when_share_is_missing(tmp_path):
    with pytest.raises(SharedStorageUnavailable):
        verify_shared_storage(tmp_path / "missing", "TEST-STATION", force=True)


def test_all_supplied_station_scripts_compile():
    station_scripts = [
        "station_template.py",
        "thorcam_station.py",
        "deposition_demo_station.py",
        "hyperspectral_demo_station.py",
        "sulfurization_demo_station.py",
        "thermodynamic-database-generator.py",
    ]
    for filename in station_scripts:
        source_path = STATION_DIRECTORY / filename
        source = source_path.read_text(encoding="utf-8")
        compile(source, str(source_path), "exec")
