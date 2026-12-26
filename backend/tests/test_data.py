import json

from fastapi import HTTPException

from app.api.v1.endpoints import data as data_api


def _set_data_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(data_api, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(data_api, "OUTPUT_DIRECTORY", "data")
    data_directory = tmp_path / "data"
    data_directory.mkdir()
    return data_directory


def test_nomad_manifest_reader_returns_manifest_content(tmp_path, monkeypatch):
    data_directory = _set_data_directory(tmp_path, monkeypatch)
    experiment_directory = data_directory / "EXP_0008"
    experiment_directory.mkdir()
    manifest = {
        "experiment_id": "EXP_0008",
        "experiment_uuid": "6a93e2e8-3289-44d6-b293-81ff1fd9fd0d",
        "nomad": {
            "upload_id": "4W9A07SpSzyQIHGd5G6k6w",
            "upload_status": "CREATED",
            "processing_status": "NOT_STARTED",
            "upload_error": None,
        },
        "experiment_status": "DISCOVERED",
        "expected_measurements": ["RGB", "RTP"],
        "measurements": {
            "RGB": {
                "detected": False,
                "uploaded": False,
                "processed": False,
                "entry_id": None,
                "upload_status": "NOT_DETECTED",
                "source_file_count": 0,
                "archive_status": "NOT_CREATED",
            }
        },
        "updated_at": "2026-12-26T10:36:33.508521+00:00",
    }
    (experiment_directory / "experiment_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )

    result = data_api.list_nomad_manifests()

    assert result["data_directory"] == str(data_directory)
    assert len(result["experiments"]) == 1
    experiment = result["experiments"][0]
    assert experiment["experiment_id"] == "EXP_0008"
    assert experiment["manifest_status"] == "available"
    assert experiment["manifest"] == manifest
    assert experiment["manifest"]["nomad"]["upload_id"] == "4W9A07SpSzyQIHGd5G6k6w"


def test_nomad_manifest_reader_reports_missing_and_invalid_files(tmp_path, monkeypatch):
    data_directory = _set_data_directory(tmp_path, monkeypatch)
    (data_directory / "EXP_MISSING").mkdir()
    invalid_directory = data_directory / "EXP_INVALID"
    invalid_directory.mkdir()
    (invalid_directory / "experiment_manifest.json").write_text(
        "{not valid json", encoding="utf-8"
    )

    result = data_api.list_nomad_manifests()

    records = {item["folder_name"]: item for item in result["experiments"]}
    assert records["EXP_MISSING"]["manifest_status"] == "missing"
    assert "not found" in records["EXP_MISSING"]["manifest_error"]
    assert records["EXP_INVALID"]["manifest_status"] == "invalid"
    assert records["EXP_INVALID"]["manifest"] is None


def test_nomad_manifest_reader_reports_unavailable_data_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(data_api, "SHARED_ROOT", tmp_path / "missing")
    monkeypatch.setattr(data_api, "OUTPUT_DIRECTORY", "data")

    try:
        data_api.list_nomad_manifests()
    except HTTPException as error:
        assert error.status_code == 503
    else:
        raise AssertionError("Expected an unavailable data directory to return HTTP 503.")
