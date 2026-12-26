"""Read-only reader for per-experiment NOMAD manifests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from app.core.config import OUTPUT_DIRECTORY, SHARED_ROOT

router = APIRouter()
MANIFEST_NAME = "experiment_manifest.json"


@router.get("/nomad-manifests")
def list_nomad_manifests() -> dict[str, Any]:
    """Read experiment_manifest.json from each direct experiment folder."""
    data_directory = SHARED_ROOT / OUTPUT_DIRECTORY

    try:
        experiment_directories = sorted(
            (path for path in data_directory.iterdir() if path.is_dir()),
            key=lambda path: path.name.casefold(),
        )
    except OSError as error:
        raise HTTPException(
            status_code=503,
            detail=f"Cannot read experiment data directory {data_directory}: {error}",
        ) from error

    experiments = []
    for directory in experiment_directories:
        manifest_path = directory / MANIFEST_NAME
        record: dict[str, Any] = {
            "folder_name": directory.name,
            "experiment_id": directory.name,
            "manifest_status": "missing",
            "manifest": None,
            "manifest_error": None,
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

        experiments.append(record)

    return {
        "data_directory": str(data_directory),
        "experiments": experiments,
    }
