import json

import yaml
from urllib.error import URLError

from fastapi import HTTPException

from app.api.v1.endpoints import data as data_api


def _set_data_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(data_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(data_api, "OUTPUT_DIRECTORY", "data")
    data_directory = tmp_path / "data"
    data_directory.mkdir()
    return data_directory


def _write_manifest(directory, *, upload_status="CREATED", upload_id="upload-123", upload_error=None):
    manifest = {
        "experiment_id": directory.name,
        "nomad": {
            "upload_id": upload_id,
            "upload_status": upload_status,
            "processing_status": "NOT_STARTED",
            "upload_error": upload_error,
        },
        "expected_measurements": ["RGB"],
        "measurements": {
            "RGB": {
                "detected": False,
                "uploaded": False,
                "processed": False,
                "entry_id": None,
                "upload_status": "NOT_DETECTED",
                "source_file_count": 0,
                "archive_status": "NOT_CREATED",
                "archive_path": None,
                "last_uploaded": None,
                "upload_error": None,
            }
        },
    }
    (directory / "experiment_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    return manifest


def test_nomad_manifest_reader_summarizes_upload_states(tmp_path, monkeypatch):
    data_directory = _set_data_directory(tmp_path, monkeypatch)

    uploaded = data_directory / "EXP_UPLOADED"
    uploaded.mkdir()
    uploaded_manifest = _write_manifest(uploaded, upload_status="UPLOADED")
    uploaded_manifest["nomad"]["upload_id"] = "uploaded-id"
    (uploaded / "experiment_manifest.json").write_text(
        json.dumps(uploaded_manifest), encoding="utf-8"
    )

    in_progress = data_directory / "EXP_PROGRESS"
    in_progress.mkdir()
    _write_manifest(in_progress, upload_status="CREATED", upload_id="active-id")

    failed = data_directory / "EXP_FAILED"
    failed.mkdir()
    _write_manifest(failed, upload_status="FAILED", upload_error="Upload failed")

    missing = data_directory / "EXP_MISSING"
    missing.mkdir()

    result = data_api.list_nomad_manifests()

    assert result["summary"] == {
        "campaigns": 0,
        "total": 4,
        "uploaded": 1,
        "in_progress": 1,
        "upload_ids_in_progress": 1,
        "errors": 2,
    }
    records = {item["folder_name"]: item for item in result["experiments"]}
    assert records["EXP_PROGRESS"]["upload_state"] == "IN_PROGRESS"
    assert records["EXP_FAILED"]["upload_state"] == "ERROR"
    assert records["EXP_FAILED"]["errors"] == ["Upload failed"]
    assert records["EXP_MISSING"]["upload_state"] == "ERROR"


def test_nomad_manifest_reader_discovers_nested_campaigns_and_standalone_experiments(
    tmp_path, monkeypatch
):
    data_directory = _set_data_directory(tmp_path, monkeypatch)

    campaign = data_directory / "Cu-S_SULF_20261227T090000Z"
    first_experiment = campaign / "Cu-S_SULF_t30m_P5mT_001"
    second_experiment = campaign / "Cu-S_SULF_t60m_P5mT_002"
    first_experiment.mkdir(parents=True)
    second_experiment.mkdir(parents=True)
    _write_manifest(
        first_experiment, upload_status="UPLOADED", upload_id="uploaded-1"
    )
    _write_manifest(
        second_experiment, upload_status="CREATED", upload_id="active-2"
    )

    campaign_run_two = data_directory / "Cu-S_SULF_20261227T090000Z__RUN2"
    third_experiment = campaign_run_two / "Cu-S_SULF_t30m_P5mT_001"
    third_experiment.mkdir(parents=True)
    # Missing manifest remains visible as an experiment error.

    standalone = data_directory / "standalone" / "Cu-Zn_standalone_test"
    standalone.mkdir(parents=True)
    _write_manifest(
        standalone, upload_status="UPLOADED", upload_id="uploaded-standalone"
    )

    legacy_experiment = data_directory / "EXP_LEGACY_FLAT"
    legacy_experiment.mkdir()
    _write_manifest(
        legacy_experiment,
        upload_status="FAILED",
        upload_id=None,
        upload_error="Legacy upload failed",
    )

    backup_campaign = data_directory / "Cu-S_SULF_20261227T090000Z.backup-run3-ab12cd34"
    backup_experiment = backup_campaign / "Cu-S_SULF_t30m_P5mT_001"
    backup_experiment.mkdir(parents=True)
    _write_manifest(backup_experiment, upload_status="UPLOADED")

    result = data_api.list_nomad_manifests()

    assert result["summary"] == {
        "campaigns": 2,
        "total": 5,
        "uploaded": 2,
        "in_progress": 1,
        "upload_ids_in_progress": 1,
        "errors": 2,
    }
    records = {item["folder_name"]: item for item in result["experiments"]}
    assert records[
        "Cu-S_SULF_20261227T090000Z/Cu-S_SULF_t30m_P5mT_001"
    ]["upload_state"] == "UPLOADED"
    assert records[
        "Cu-S_SULF_20261227T090000Z/Cu-S_SULF_t60m_P5mT_002"
    ]["upload_state"] == "IN_PROGRESS"
    assert records[
        "Cu-S_SULF_20261227T090000Z__RUN2/Cu-S_SULF_t30m_P5mT_001"
    ]["upload_state"] == "ERROR"
    assert records[
        "standalone/Cu-Zn_standalone_test"
    ]["upload_state"] == "UPLOADED"
    assert records["EXP_LEGACY_FLAT"]["upload_state"] == "ERROR"
    assert not any("backup-run" in name for name in records)


def test_nomad_manifest_reader_includes_deposition_workflow_output(
    tmp_path, monkeypatch
):
    data_directory = _set_data_directory(tmp_path, monkeypatch)
    campaign = data_directory / "Cu-S_SULF_20261227T090000Z"
    experiment = campaign / "Cu-S_SULF_t30m_P5mT_001"
    deposition = experiment / "deposition"
    hyperspectral = experiment / "hyperspectral"
    deposition.mkdir(parents=True)
    hyperspectral.mkdir()
    (deposition / "deposition_log.csv").write_text(
        "time,temperature\n0,25\n", encoding="utf-8"
    )
    (deposition / "process_parameters.yaml").write_text(
        "pressure_mTorr: 5.0\n", encoding="utf-8"
    )
    (hyperspectral / "cube.hdr").write_text("ENVI\n", encoding="utf-8")
    _write_manifest(experiment, upload_status="CREATED", upload_id="upload-exp-1")

    progress = {
        "experiment_id": experiment.name,
        "progress": {
            "started": True,
            "stopped": False,
            "done": False,
            "steps": [
                {
                    "step_id": "DEPOSITION",
                    "name": "Deposition (Sputtering)",
                    "started": True,
                    "stopped": False,
                    "done": True,
                },
                {
                    "step_id": "HYPERSPECTRAL",
                    "name": "Hyperspectral characterization",
                    "started": False,
                    "stopped": False,
                    "done": False,
                },
            ],
        },
    }
    (experiment / "experiment_progress.yaml").write_text(
        yaml.safe_dump(progress, sort_keys=False), encoding="utf-8"
    )

    result = data_api.list_nomad_manifests()
    record = result["experiments"][0]
    outputs = {item["step_id"]: item for item in record["workflow_outputs"]}

    assert outputs["DEPOSITION"] == {
        "step_id": "DEPOSITION",
        "name": "Deposition (Sputtering)",
        "output_directory": "deposition",
        "file_count": 2,
        "started": True,
        "stopped": False,
        "done": True,
    }
    assert outputs["HYPERSPECTRAL"]["output_directory"] == "hyperspectral"
    assert outputs["HYPERSPECTRAL"]["file_count"] == 1
    # The experiment-level NOMAD status remains independent of workflow flags.
    assert record["upload_state"] == "IN_PROGRESS"


def test_nomad_manifest_reader_reports_invalid_json(tmp_path, monkeypatch):
    data_directory = _set_data_directory(tmp_path, monkeypatch)
    invalid_directory = data_directory / "EXP_INVALID"
    invalid_directory.mkdir()
    (invalid_directory / "experiment_manifest.json").write_text(
        "{not valid json", encoding="utf-8"
    )

    result = data_api.list_nomad_manifests()

    assert result["experiments"][0]["manifest_status"] == "invalid"
    assert result["experiments"][0]["upload_state"] == "ERROR"


def test_nomad_manifest_reader_reports_unavailable_data_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(data_api, "SHARED_ROOT", tmp_path / "missing")
    monkeypatch.setattr(data_api, "OUTPUT_DIRECTORY", "data")

    try:
        data_api.list_nomad_manifests()
    except HTTPException as error:
        assert error.status_code == 503
    else:
        raise AssertionError("Expected an unavailable data directory to return HTTP 503.")


def test_nomad_server_health_checks_info_endpoint(monkeypatch):
    calls = []

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

    def fake_urlopen(request, timeout):
        calls.append((request.full_url, request.get_method(), timeout))
        return FakeResponse()

    monkeypatch.setattr(data_api, "APP_CONFIG", {
        "nomad": {
            "base_url": "http://localhost:80/nomad-oasis/api/v1",
            "timeout_seconds": 3,
        }
    })
    monkeypatch.setattr(data_api, "urlopen", fake_urlopen)

    result = data_api.nomad_server_health()

    assert result["server_alive"] is True
    assert result["status"] == "online"
    assert calls == [("http://localhost:80/nomad-oasis/api/v1/info", "GET", 3.0)]


def test_nomad_server_health_reports_offline(monkeypatch):
    def unavailable(request, timeout):
        raise URLError("connection refused")

    monkeypatch.setattr(data_api, "APP_CONFIG", {
        "nomad": {"base_url": "http://localhost:80/nomad-oasis/api/v1"}
    })
    monkeypatch.setattr(data_api, "urlopen", unavailable)

    result = data_api.nomad_server_health()

    assert result["server_alive"] is False
    assert result["status"] == "offline"


def test_nomad_server_health_reports_not_configured(monkeypatch):
    monkeypatch.setattr(data_api, "APP_CONFIG", {"nomad": {}})

    result = data_api.nomad_server_health()

    assert result["server_alive"] is None
    assert result["status"] == "not_configured"
