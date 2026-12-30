"""Control endpoints for the file-driven active-learning worker.

This API stays lightweight: Ax, BoTorch, PyTorch and pandas run in the separate
active-learning Python environment, not inside the FastAPI process.
"""

from __future__ import annotations

import csv
import math
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.core.config import (
    ACTIVE_LEARNING_DIR,
    ACTIVE_LEARNING_PYTHON,
    ACTIVE_LEARNING_SETTINGS,
    BACKEND_DIR,
)

router = APIRouter()

PARAMETER_COLUMNS = list(
    ACTIVE_LEARNING_SETTINGS.get("parameter_columns") or [
        "cu_fraction",
        "s_excess_ratio",
        "sulfurization_temp_C",
        "sulfurization_time_min",
        "sputter_pressure_mTorr",
        "substrate_temp_C",
        "total_metal_power_W",
        "deposition_time_min",
        "ramp_rate_C_min",
        "carrier_gas_flow_sccm",
    ]
)
OUTCOME_COLUMNS = list(
    ACTIVE_LEARNING_SETTINGS.get("outcome_columns") or [
        "bandgap_eV",
        "log10_sheet_resistance",
        "optical_absorption_800nm_pct",
        "spectral_homogeneity_score",
    ]
)
CANDIDATE_ID_COLUMN = str(
    ACTIVE_LEARNING_SETTINGS.get("candidate_id_column") or "candidate_id"
)
EXPERIMENT_STATUS_COLUMN = str(
    ACTIVE_LEARNING_SETTINGS.get("experiment_status_column") or "experiment_status"
)

CANDIDATE_FILE = ACTIVE_LEARNING_DIR / "candidate_pool.csv"
RECOMMENDATION_FILE = ACTIVE_LEARNING_DIR / "recommendations.csv"
STATUS_FILE = ACTIVE_LEARNING_DIR / "status.yaml"
CONTROL_FILE = ACTIVE_LEARNING_DIR / "control.yaml"
PID_FILE = ACTIVE_LEARNING_DIR / ".engine.pid"
LOG_FILE = ACTIVE_LEARNING_DIR / "logs" / "active_learning.log"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeError, yaml.YAMLError):
        return {}
    return value if isinstance(value, dict) else {}


def _atomic_write_yaml(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        yaml.safe_dump(payload, stream, sort_keys=False, allow_unicode=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _python_executable() -> Path:
    configured = Path(ACTIVE_LEARNING_PYTHON).expanduser()
    if configured.is_absolute():
        return configured
    windows_candidate = (BACKEND_DIR / configured).resolve()
    if windows_candidate.exists():
        return windows_candidate
    # Allow local API tests or development on Linux without changing the
    # Windows-first configuration shipped with AUTOMATE SDL.
    if "Scripts" in configured.parts:
        posix_candidate = (
            BACKEND_DIR / ".venv-active-learning" / "bin" / "python"
        ).resolve()
        if posix_candidate.exists():
            return posix_candidate
    return windows_candidate


def _process_running() -> bool:
    try:
        pid = int(PID_FILE.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return False
    if pid <= 0:
        return False

    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(
            process_query_limited_information, False, pid
        )
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == still_active
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(pid, 0)
        return True
    except (OSError, ProcessLookupError):
        return False


def _candidate_file_summary() -> dict[str, Any]:
    if not CANDIDATE_FILE.is_file():
        return {
            "exists": False,
            "valid": False,
            "rows": 0,
            "completed": 0,
            "running": 0,
            "failed": 0,
            "error": "candidate_pool.csv has not been added yet.",
        }

    try:
        with CANDIDATE_FILE.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            headers = set(reader.fieldnames or [])
            required = {CANDIDATE_ID_COLUMN, *PARAMETER_COLUMNS, *OUTCOME_COLUMNS}
            missing = sorted(required - headers)
            if missing:
                return {
                    "exists": True,
                    "valid": False,
                    "rows": 0,
                    "completed": 0,
                    "running": 0,
                    "failed": 0,
                    "error": "Missing columns: " + ", ".join(missing),
                }

            rows = list(reader)
        seen_ids: set[str] = set()
        for row_number, row in enumerate(rows, start=2):
            candidate_id = str(row.get(CANDIDATE_ID_COLUMN) or "").strip()
            if not candidate_id:
                return {
                    "exists": True,
                    "valid": False,
                    "rows": len(rows),
                    "completed": 0,
                    "running": 0,
                    "failed": 0,
                    "error": f"Empty {CANDIDATE_ID_COLUMN} at CSV row {row_number}.",
                }
            if candidate_id in seen_ids:
                return {
                    "exists": True,
                    "valid": False,
                    "rows": len(rows),
                    "completed": 0,
                    "running": 0,
                    "failed": 0,
                    "error": f"Duplicate candidate_id: {candidate_id}.",
                }
            seen_ids.add(candidate_id)
            for parameter in PARAMETER_COLUMNS:
                try:
                    number = float(row.get(parameter, ""))
                except (TypeError, ValueError):
                    number = float("nan")
                if not math.isfinite(number):
                    return {
                        "exists": True,
                        "valid": False,
                        "rows": len(rows),
                        "completed": 0,
                        "running": 0,
                        "failed": 0,
                        "error": (
                            f"Input parameter {parameter} is missing or non-numeric "
                            f"at CSV row {row_number}."
                        ),
                    }

        completed = running = failed = 0
        for row in rows:
            state = str(row.get(EXPERIMENT_STATUS_COLUMN) or "").strip().upper()
            all_outcomes_present = all(
                _safe_float(row.get(name)) is not None
                for name in OUTCOME_COLUMNS
            )
            if EXPERIMENT_STATUS_COLUMN in headers:
                is_completed = state in {"COMPLETED", "COMPLETE", "DONE", "FINISHED", "MEASURED"}
                if not state and all_outcomes_present:
                    is_completed = True
            else:
                is_completed = all_outcomes_present
            if is_completed:
                completed += 1
            elif state in {"RUNNING", "IN_PROGRESS", "IN PROGRESS"}:
                running += 1
            elif state in {"FAILED", "ERROR"}:
                failed += 1

        return {
            "exists": True,
            "valid": True,
            "rows": len(rows),
            "completed": completed,
            "running": running,
            "failed": failed,
            "error": None,
        }
    except (OSError, UnicodeError, csv.Error) as error:
        return {
            "exists": True,
            "valid": False,
            "rows": 0,
            "completed": 0,
            "running": 0,
            "failed": 0,
            "error": f"Could not read candidate_pool.csv: {error}",
        }


def _recent_recommendations(limit: int = 8) -> list[dict[str, Any]]:
    if not RECOMMENDATION_FILE.is_file():
        return []
    try:
        with RECOMMENDATION_FILE.open("r", encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        rows.sort(
            key=lambda row: (
                -(_safe_int(row.get("iteration")) or 0),
                _safe_int(row.get("batch_order")) or 0,
            )
        )
        result = []
        for row in rows[:limit]:
            item: dict[str, Any] = {
                "candidate_id": row.get(CANDIDATE_ID_COLUMN, ""),
                "iteration": _safe_int(row.get("iteration")),
                "batch_order": _safe_int(row.get("batch_order")),
                "recommendation_status": row.get("recommendation_status", "RECOMMENDED"),
                "combined_acquisition_score": _safe_float(
                    row.get("combined_acquisition_score")
                ),
            }
            item["parameters"] = {
                name: _safe_float(row.get(name)) for name in PARAMETER_COLUMNS
            }
            result.append(item)
        return result
    except (OSError, UnicodeError, csv.Error):
        return []


def _safe_float(value: Any) -> float | None:
    try:
        number = float(value)
        return number if number == number and abs(number) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _write_control(command: str) -> None:
    _atomic_write_yaml(
        CONTROL_FILE,
        {"command": command, "updated_at": _utc_now()},
    )


def _require_running_worker() -> None:
    if not _process_running():
        raise HTTPException(
            status_code=409,
            detail="The active-learning worker is not running. Press Start first.",
        )


@router.get("/status")
def active_learning_status() -> dict[str, Any]:
    """Return current file, worker, candidate, model and convergence status."""
    ACTIVE_LEARNING_DIR.mkdir(parents=True, exist_ok=True)
    status = _read_yaml(STATUS_FILE)
    candidate = _candidate_file_summary()
    recommendations = _recent_recommendations()
    python_path = _python_executable()
    return {
        **status,
        "state": status.get("state", "NOT_STARTED"),
        "phase": status.get("phase", "NOT_STARTED"),
        "engine_running": _process_running(),
        "engine_ready": python_path.is_file(),
        "python_executable": str(python_path),
        "directory": str(ACTIVE_LEARNING_DIR),
        "files": {
            "candidate_pool": str(CANDIDATE_FILE),
            "recommendations": str(RECOMMENDATION_FILE),
            "status": str(STATUS_FILE),
            "control": str(CONTROL_FILE),
            "log": str(LOG_FILE),
        },
        "candidate_file": candidate,
        "recent_recommendations": recommendations,
        "parameter_columns": PARAMETER_COLUMNS,
        "outcome_columns": OUTCOME_COLUMNS,
        "last_updated": status.get("last_updated"),
    }


@router.post("/start")
def start_active_learning() -> dict[str, Any]:
    """Start or resume the separate Ax/BoTorch worker."""
    ACTIVE_LEARNING_DIR.mkdir(parents=True, exist_ok=True)
    candidate = _candidate_file_summary()
    if not candidate["exists"] or not candidate["valid"]:
        raise HTTPException(
            status_code=422,
            detail=candidate.get("error") or "candidate_pool.csv is not ready.",
        )

    python_path = _python_executable()
    if not python_path.is_file():
        raise HTTPException(
            status_code=409,
            detail=(
                "The isolated Ax/BoTorch environment is not installed. "
                "Run backend\\setup-active-learning.ps1, then try again. "
                f"Expected Python: {python_path}"
            ),
        )

    _write_control("START")
    if _process_running():
        return {
            "message": "Active-learning worker is already running; start/resume command written.",
            "state": "START",
        }

    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    log_stream = LOG_FILE.open("a", encoding="utf-8")
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        process = subprocess.Popen(
            [str(python_path), "-m", "app.active_learning.engine"],
            cwd=str(BACKEND_DIR),
            stdin=subprocess.DEVNULL,
            stdout=log_stream,
            stderr=subprocess.STDOUT,
            creationflags=creation_flags,
            close_fds=True,
        )
    except OSError as error:
        log_stream.close()
        raise HTTPException(
            status_code=500,
            detail=f"Could not start active-learning worker: {error}",
        ) from error
    finally:
        if not log_stream.closed:
            log_stream.close()

    PID_FILE.write_text(str(process.pid), encoding="ascii")
    status = _read_yaml(STATUS_FILE)
    status.update({
        "state": "STARTING",
        "phase": "STARTING",
        "mode": "ACTIVE_LEARNING",
        "message": "Active-learning worker process started.",
        "last_error": None,
        "last_updated": _utc_now(),
    })
    _atomic_write_yaml(STATUS_FILE, status)
    return {"message": "Active-learning worker started.", "pid": process.pid}


@router.post("/pause")
def pause_active_learning() -> dict[str, str]:
    _require_running_worker()
    _write_control("PAUSE")
    return {"message": "Pause command sent. Current measurements and recommendations are preserved."}


@router.post("/resume")
def resume_active_learning() -> dict[str, str]:
    _require_running_worker()
    _write_control("RESUME")
    return {"message": "Resume command sent."}


@router.post("/stop")
def stop_active_learning() -> dict[str, str]:
    _require_running_worker()
    _write_control("STOP")
    return {"message": "Stop command sent. The worker will stop polling after it reads the command."}


@router.get("/recommendations.csv")
def download_recommendations():
    if not RECOMMENDATION_FILE.is_file():
        raise HTTPException(status_code=404, detail="No recommendations have been generated yet.")
    return FileResponse(
        path=RECOMMENDATION_FILE,
        media_type="text/csv",
        filename="recommendations.csv",
    )
