"""Read-only readers for NOMAD experiment manifests and server status."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import re
from pathlib import Path
from time import perf_counter
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import yaml
from fastapi import APIRouter, HTTPException

from app.core.config import APP_CONFIG, OUTPUT_DIRECTORY, SHARED_ROOT

router = APIRouter()
MANIFEST_NAME = "experiment_manifest.json"

_UPLOADED = {"UPLOADED", "SUCCESS", "SUCCESSFUL", "COMPLETED"}
_IN_PROGRESS = {"CREATED", "UPLOADING", "PROCESSING", "PENDING", "IN_PROGRESS"}


def _status(value: Any) -> str:
    return str(value or "").strip().upper()


def _manifest_errors(manifest: dict[str, Any]) -> list[str]:
    errors = []
    nomad = manifest.get("nomad")
    if isinstance(nomad, dict) and nomad.get("upload_error"):
        errors.append(str(nomad["upload_error"]))

    measurements = manifest.get("measurements")
    if isinstance(measurements, dict):
        for name, measurement in measurements.items():
            if not isinstance(measurement, dict):
                continue
            measurement_error = measurement.get("upload_error")
            if measurement_error:
                errors.append(f"{name}: {measurement_error}")
            else:
                for field in ("upload_status", "archive_status"):
                    state = _status(measurement.get(field))
                    if "FAIL" in state or "ERROR" in state:
                        errors.append(f"{name}: {field} is {state}")

    if isinstance(nomad, dict):
        for field in ("upload_status", "processing_status"):
            state = _status(nomad.get(field))
            if ("FAIL" in state or "ERROR" in state) and not nomad.get("upload_error"):
                errors.append(f"NOMAD {field} is {state}")

    return errors


def _upload_state(record: dict[str, Any]) -> tuple[str, list[str]]:
    if record["manifest_status"] != "available":
        return "ERROR", [record["manifest_error"] or "Manifest unavailable."]

    manifest = record["manifest"] or {}
    nomad = manifest.get("nomad")
    if not isinstance(nomad, dict):
        nomad = {}
    measurements = manifest.get("measurements")
    if not isinstance(measurements, dict):
        measurements = {}

    errors = _manifest_errors(manifest)
    if errors:
        return "ERROR", errors

    upload_status = _status(nomad.get("upload_status"))
    processing_status = _status(nomad.get("processing_status"))
    expected = manifest.get("expected_measurements") or []
    all_measurements_uploaded = bool(expected) and all(
        isinstance(measurements.get(name), dict)
        and measurements[name].get("uploaded") is True
        for name in expected
    )

    if upload_status in _UPLOADED or all_measurements_uploaded:
        return "UPLOADED", []

    upload_id = nomad.get("upload_id")
    if (
        upload_id
        or upload_status in _IN_PROGRESS
        or processing_status in _IN_PROGRESS
    ):
        return "IN_PROGRESS", []

    return "NOT_STARTED", []


def _is_backup_directory(directory: Path) -> bool:
    return ".backup-run" in directory.name.casefold()


def _output_subdirectories(directory: Path) -> list[Path]:
    """List real output directories while ignoring preserved campaign backups."""
    try:
        return sorted(
            (
                path
                for path in directory.iterdir()
                if path.is_dir()
                and not path.is_symlink()
                and not _is_backup_directory(path)
            ),
            key=lambda path: path.name.casefold(),
        )
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail=f"Cannot read experiment data directory {directory}: {error}",
        ) from error


def _discover_output_folders(
    data_directory: Path,
) -> tuple[list[Path], list[Path]]:
    """Return campaign roots and experiment roots for current and legacy layouts.

    Current layout:
        data/<campaign>/<experiment>/
        data/standalone/<experiment>/

    Older flat experiment roots are still included so existing data remains
    visible while users transition to the nested folder structure.
    """
    campaign_directories = []
    experiment_directories = []

    for directory in _output_subdirectories(data_directory):
        if directory.name.casefold() == "standalone":
            experiment_directories.extend(_output_subdirectories(directory))
            continue

        technique_directories = _output_subdirectories(directory)
        is_legacy_experiment = (
            (directory / MANIFEST_NAME).is_file()
            or (directory / "experiment_progress.yaml").is_file()
            or (
                bool(technique_directories)
                and all(
                    child.name.casefold().startswith(
                        f"{directory.name}_".casefold()
                    )
                    for child in technique_directories
                )
            )
        )
        if is_legacy_experiment or not technique_directories:
            experiment_directories.append(directory)
            continue

        campaign_directories.append(directory)
        experiment_directories.extend(technique_directories)

    return campaign_directories, experiment_directories


def _normalise_output_name(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").casefold())


def _direct_file_count(directory: Path) -> int | None:
    """Count direct technique-folder files without recursively scanning large datasets."""
    try:
        return sum(
            1
            for item in directory.iterdir()
            if item.is_file() and not item.is_symlink()
        )
    except OSError:
        return None


def _workflow_outputs(experiment_directory: Path) -> list[dict[str, Any]]:
    """Combine progress step flags with technique output folders for display.

    This is local workflow/output information, not NOMAD upload state. The
    manifest reader remains responsible for NOMAD status.
    """
    progress_steps = []
    progress_path = experiment_directory / "experiment_progress.yaml"
    if progress_path.is_file():
        try:
            document = yaml.safe_load(progress_path.read_text(encoding="utf-8"))
            progress = document.get("progress") if isinstance(document, dict) else None
            steps = progress.get("steps") if isinstance(progress, dict) else None
            if isinstance(steps, list):
                progress_steps = [step for step in steps if isinstance(step, dict)]
        except (OSError, UnicodeError, yaml.YAMLError):
            progress_steps = []

    output_directories = _output_subdirectories(experiment_directory)
    unmatched = list(output_directories)
    workflow_outputs = []

    for step in progress_steps:
        step_id = str(step.get("step_id") or "")
        step_name = str(step.get("name") or "")
        aliases = [
            _normalise_output_name(step_id),
            _normalise_output_name(step_name),
        ]
        aliases = [alias for alias in aliases if alias]

        match = next(
            (
                directory
                for directory in unmatched
                if _normalise_output_name(directory.name) in aliases
            ),
            None,
        )
        if match is None:
            match = next(
                (
                    directory
                    for directory in unmatched
                    if any(
                        _normalise_output_name(directory.name) in alias
                        for alias in aliases
                    )
                ),
                None,
            )
        if match is not None:
            unmatched.remove(match)

        workflow_outputs.append(
            {
                "step_id": step_id,
                "name": step_name or step_id or "Workflow step",
                "output_directory": match.name if match else None,
                "file_count": _direct_file_count(match) if match else None,
                "started": (
                    step.get("started")
                    if isinstance(step.get("started"), bool)
                    else None
                ),
                "stopped": (
                    step.get("stopped")
                    if isinstance(step.get("stopped"), bool)
                    else None
                ),
                "done": (
                    step.get("done")
                    if isinstance(step.get("done"), bool)
                    else None
                ),
            }
        )

    # Keep technique folders visible even if an older or incomplete progress
    # file does not contain a corresponding workflow step.
    for directory in unmatched:
        workflow_outputs.append(
            {
                "step_id": directory.name.upper(),
                "name": directory.name.replace("_", " ").title(),
                "output_directory": directory.name,
                "file_count": _direct_file_count(directory),
                "started": None,
                "stopped": None,
                "done": None,
            }
        )

    return workflow_outputs


@router.get("/nomad-manifests")
def list_nomad_manifests() -> dict[str, Any]:
    """Read experiment manifests from nested campaign and standalone folders."""
    data_directory = SHARED_ROOT / OUTPUT_DIRECTORY

    campaign_directories, experiment_directories = _discover_output_folders(
        data_directory
    )

    experiments = []
    for directory in experiment_directories:
        manifest_path = directory / MANIFEST_NAME
        record: dict[str, Any] = {
            "folder_name": directory.relative_to(data_directory).as_posix(),
            "experiment_id": directory.name,
            "manifest_status": "missing",
            "manifest": None,
            "manifest_error": None,
            "workflow_outputs": _workflow_outputs(directory),
        }

        if not manifest_path.is_file():
            record["manifest_error"] = f"{MANIFEST_NAME} not found."
        else:
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if not isinstance(manifest, dict):
                    raise ValueError("Manifest root must be a JSON object.")
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
                record["manifest_status"] = "invalid"
                record["manifest_error"] = str(error)
            else:
                record.update(
                    experiment_id=str(manifest.get("experiment_id") or directory.name),
                    manifest_status="available",
                    manifest=manifest,
                )

        record["upload_state"], record["errors"] = _upload_state(record)
        experiments.append(record)

    upload_ids_in_progress = sum(
        isinstance((record.get("manifest") or {}).get("nomad"), dict)
        and bool((record["manifest"].get("nomad") or {}).get("upload_id"))
        and record["upload_state"] == "IN_PROGRESS"
        for record in experiments
    )

    return {
        "data_directory": str(data_directory),
        "summary": {
            "campaigns": len(campaign_directories),
            "total": len(experiments),
            "uploaded": sum(item["upload_state"] == "UPLOADED" for item in experiments),
            "in_progress": sum(item["upload_state"] == "IN_PROGRESS" for item in experiments),
            "upload_ids_in_progress": upload_ids_in_progress,
            "errors": sum(item["upload_state"] == "ERROR" for item in experiments),
        },
        "experiments": experiments,
    }


@router.get("/nomad-health")
def nomad_server_health() -> dict[str, Any]:
    """Probe the configured NOMAD /info endpoint without credentials or mutations."""
    settings = APP_CONFIG.get("nomad") or {}
    base_url = str(settings.get("base_url") or "").strip().rstrip("/")
    checked_at = datetime.now(timezone.utc).isoformat()

    if not base_url:
        return {
            "server_alive": None,
            "status": "not_configured",
            "message": "Set nomad.base_url in orchestration_config.yaml.",
            "base_url": None,
            "http_status": None,
            "latency_ms": None,
            "checked_at": checked_at,
        }

    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.query or parsed.fragment:
        return {
            "server_alive": None,
            "status": "invalid_configuration",
            "message": "nomad.base_url must be a valid HTTP(S) API base URL.",
            "base_url": base_url,
            "http_status": None,
            "latency_ms": None,
            "checked_at": checked_at,
        }

    timeout = max(1.0, min(float(settings.get("timeout_seconds", 3)), 10.0))
    info_url = f"{base_url}/info"
    request = Request(info_url, headers={"Accept": "application/json"}, method="GET")
    started = perf_counter()

    try:
        with urlopen(request, timeout=timeout) as response:
            http_status = int(response.status)
        alive = True
        status = "online" if 200 <= http_status < 300 else "http_error"
        message = (
            "NOMAD responded successfully."
            if status == "online"
            else f"NOMAD responded with HTTP {http_status}."
        )
    except HTTPError as error:
        alive = True
        http_status = int(error.code)
        status = "authentication_required" if http_status in {401, 403} else "http_error"
        message = (
            "NOMAD is reachable, but /info requires authentication."
            if status == "authentication_required"
            else f"NOMAD responded with HTTP {http_status}."
        )
    except (URLError, TimeoutError, OSError) as error:
        alive = False
        http_status = None
        status = "offline"
        reason = getattr(error, "reason", None)
        message = f"Could not connect to NOMAD: {str(reason or error)[:200]}"

    return {
        "server_alive": alive,
        "status": status,
        "message": message,
        "base_url": base_url,
        "http_status": http_status,
        "latency_ms": round((perf_counter() - started) * 1000, 1),
        "checked_at": checked_at,
    }
