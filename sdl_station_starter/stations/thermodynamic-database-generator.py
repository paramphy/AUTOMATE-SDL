"""Thermodynamic Database Generator Station.

Single-file, file-driven SDL Station following station_template.py.
This initial version provides lifecycle, logging, heartbeats and instruction
handling. Connect the scientific database-generation code in execute().
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import socket
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sdl_shared_storage_guard import (
    SharedStorageUnavailable,
    show_shared_storage_warning,
    verify_shared_storage,
)

# ---------------------------- Station configuration -------------------------

MACHINE_ID = "SIMULATION-PC"
STATION_ID = "THERMODYNAMIC_DATABASE_GENERATOR"

SHARED_FOLDER = Path(
    r"\\argos.storage.uu.se\MyGroups$\Bronze\SOL_SDL\Orchestration"
)

SOFTWARE_VERSION = "0.1.0"
GIT_COMMIT = "unknown"

POLL_INTERVAL_S = 2.0
HEARTBEAT_INTERVAL_S = 10.0
INSTRUMENT_CHECK_INTERVAL_S = 60.0

_HEARTBEAT_LOCK = threading.RLock()
_HEARTBEAT_STATE = ("online", "unknown", "Not checked yet")
LOG_LEVEL = logging.INFO

# No physical sample-transfer step is required for this software Station.
REQUIRE_OPERATOR_CONFIRMATION = False

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "thermodynamic_database_generator.log"


# ------------------------------- File helpers -------------------------------

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write to a temporary file in the same directory, then replace atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink(missing_ok=True)


def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError("Instruction must contain a JSON object")
    return value


def task_id_of(task: dict[str, Any], path: Path) -> str:
    return str(task.get("task_id") or path.stem.removesuffix(".json"))


def instruction_targets_station(path: Path) -> bool:
    """Only this instrument may claim an instruction addressed to its instrument ID."""
    try:
        task = read_json(path)
    except (OSError, ValueError) as exc:
        logging.warning("Skipping unreadable instruction %s: %s", path.name, exc)
        return False
    return task.get("station_id") == STATION_ID and task.get("machine_id") == MACHINE_ID


def configure_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    root_logger = logging.getLogger()
    root_logger.setLevel(LOG_LEVEL)

    if root_logger.handlers:
        return

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    )
    file_handler = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)


# -------------------------- Instrument-specific hooks -----------------------

def initialise() -> None:
    """Initialise the generator environment when its implementation is added."""
    logging.info(
        "Thermodynamic Database Generator initialising (version=%s, commit=%s)",
        SOFTWARE_VERSION,
        GIT_COMMIT,
    )


def check_instrument() -> tuple[bool, str]:
    """Basic process-level readiness check; scientific checks are not yet wired."""
    return True, (
        "Generator Station process is running; scientific dependency and "
        "database checks have not yet been configured."
    )


def execute(
    operation: str,
    parameters: dict[str, Any],
    task: dict[str, Any],
) -> dict[str, Any]:
    """Connect supported thermodynamic database operations here.

    This placeholder deliberately fails rather than reporting a simulation
    task as completed when no scientific operation has actually run.
    """
    raise NotImplementedError(
        f"Operation '{operation}' has not yet been connected to the "
        "thermodynamic database generation code."
    )


def shutdown() -> None:
    """Release resources opened by initialise() or execute()."""
    logging.info("Thermodynamic Database Generator shutdown complete.")


# ------------------------------- Station loop -------------------------------

def publish_status(task_id: str, status: str, **extra: Any) -> None:
    payload = {
        "machine_id": MACHINE_ID,
        "station_id": STATION_ID,
        "task_id": task_id,
        "status": status,
        "updated_at": utc_now(),
        **extra,
    }
    atomic_write_json(
        SHARED_FOLDER / "status" / STATION_ID / f"{task_id}.json",
        payload,
    )


def _write_heartbeat_files(machine_state: str, instrument_state: str, message: str) -> None:
    timestamp = utc_now()
    atomic_write_json(
        SHARED_FOLDER / "heartbeat" / "stations" / f"{STATION_ID}.json",
        {
            "station_id": STATION_ID,
            "machine_id": MACHINE_ID,
            "hostname": socket.gethostname(),
            "state": machine_state,
            "updated_at": timestamp,
            "message": message,
            "instrument_state": instrument_state,
        },
    )
    atomic_write_json(
        SHARED_FOLDER / "heartbeat" / "machines" / f"{MACHINE_ID}.json",
        {
            "machine_id": MACHINE_ID,
            "hostname": socket.gethostname(),
            "state": machine_state,
            "software_version": SOFTWARE_VERSION,
            "git_commit": GIT_COMMIT,
            "updated_at": timestamp,
            "message": message,
        },
    )


def publish_heartbeats(
    machine_state: str,
    instrument_state: str,
    message: str = "",
) -> None:
    global _HEARTBEAT_STATE
    with _HEARTBEAT_LOCK:
        _HEARTBEAT_STATE = (machine_state, instrument_state, message)
        _write_heartbeat_files(*_HEARTBEAT_STATE)


def _heartbeat_worker(stop_event: threading.Event) -> None:
    """Refresh the last known state while the generator is running."""
    while not stop_event.wait(HEARTBEAT_INTERVAL_S):
        try:
            with _HEARTBEAT_LOCK:
                _write_heartbeat_files(*_HEARTBEAT_STATE)
        except Exception:
            logging.exception("Could not refresh station heartbeat")


def process_instruction(instruction_path: Path) -> bool:
    """Claim and process one instruction; never auto-rerun claimed tasks."""
    try:
        verify_shared_storage(SHARED_FOLDER, STATION_ID, force=True)
    except SharedStorageUnavailable as exc:
        show_shared_storage_warning(STATION_ID, exc)
        return False
    claimed_path = instruction_path.with_name(instruction_path.name + ".claimed")

    try:
        # Atomic rename in the same folder prevents duplicate claims.
        os.replace(instruction_path, claimed_path)
    except FileNotFoundError:
        return True
    except OSError:
        logging.exception("Could not claim instruction %s", instruction_path)
        return True
    task_id = claimed_path.stem.removesuffix(".json")

    try:
        task = read_json(claimed_path)
        task_id = task_id_of(task, claimed_path)

        missing = [key for key in ("operation",) if not task.get(key)]
        if missing:
            raise ValueError(
                f"Missing required instruction field(s): {', '.join(missing)}"
            )

        if task.get("station_id") != STATION_ID:
            raise ValueError(
                f"Instruction targets Station {task.get('station_id')}, not {STATION_ID}"
            )
        if task.get("machine_id") != MACHINE_ID:
            raise ValueError(
                f"Instruction targets machine {task.get('machine_id')}, not {MACHINE_ID}"
            )
        available, message = check_instrument()
        if not available:
            publish_status(task_id, "blocked", message=message)
            publish_heartbeats("online", "unavailable", message)
            return True
        verify_shared_storage(SHARED_FOLDER, STATION_ID, force=True)
        publish_status(task_id, "running", instruction_file=claimed_path.name)
        publish_heartbeats("busy", "busy", f"Executing task {task_id}")
        logging.info("Starting task %s: %s", task_id, task["operation"])

        result = execute(
            str(task["operation"]),
            task.get("parameters", {}),
            task,
        )

        publish_status(task_id, "completed", result=result)
        publish_heartbeats("online", "ready", f"Task {task_id} completed")
        logging.info("Task %s completed", task_id)

    except Exception as exc:
        try:
            verify_shared_storage(SHARED_FOLDER, STATION_ID, force=True)
        except SharedStorageUnavailable as storage_error:
            show_shared_storage_warning(STATION_ID, storage_error)
            return False
        logging.exception("Task %s failed", task_id)
        try:
            publish_status(
                task_id,
                "failed",
                error=f"{type(exc).__name__}: {exc}",
                traceback=traceback.format_exc(),
            )
            publish_heartbeats("online", "ready", f"Task {task_id} failed: {exc}")
        except Exception:
            logging.exception("Could not publish failure status for %s", task_id)

    # Keep .claimed as a durable record. Do not automatically rerun after restart.
    return True


def main() -> None:
    configure_logging()

    try:
        verify_shared_storage(SHARED_FOLDER, STATION_ID, force=True)
    except SharedStorageUnavailable as exc:
        show_shared_storage_warning(STATION_ID, exc)
        return
    inbox = SHARED_FOLDER / "instructions" / STATION_ID
    inbox.mkdir(parents=True, exist_ok=True)

    logging.info("=" * 68)
    logging.info("Thermodynamic Database Generator Station starting")
    logging.info("Machine: %s", MACHINE_ID)
    logging.info("Station: %s", STATION_ID)
    logging.info("Shared folder: %s", SHARED_FOLDER)
    logging.info("Instruction inbox: %s", inbox)
    logging.info("=" * 68)

    initialise()
    heartbeat_stop = threading.Event()
    heartbeat_thread = threading.Thread(
        target=_heartbeat_worker,
        args=(heartbeat_stop,),
        name=f"{STATION_ID}-heartbeat",
        daemon=True,
    )
    heartbeat_thread.start()

    last_heartbeat = 0.0
    last_check = 0.0
    instrument_state = "unknown"
    instrument_message = "Not checked yet"
    stopping_reason = "Station stopped"

    try:
        while True:
            now = time.monotonic()

            if now - last_check >= INSTRUMENT_CHECK_INTERVAL_S:
                try:
                    available, instrument_message = check_instrument()
                    instrument_state = "ready" if available else "unavailable"
                except Exception as exc:
                    instrument_message = f"{type(exc).__name__}: {exc}"
                    instrument_state = "fault"
                    logging.exception("Generator availability check failed")
                last_check = now

            if now - last_heartbeat >= HEARTBEAT_INTERVAL_S:
                try:
                    publish_heartbeats(
                        "online", instrument_state, instrument_message
                    )
                    last_heartbeat = now
                except Exception:
                    logging.exception("Could not publish heartbeat")

            try:
                verify_shared_storage(SHARED_FOLDER, STATION_ID)
            except SharedStorageUnavailable as exc:
                show_shared_storage_warning(STATION_ID, exc)
                stopping_reason = "Station stopped because experimental shared storage is unavailable"
                break

            try:
                tasks = sorted(inbox.glob("task-*.json"))
            except OSError:
                logging.exception("Could not read instruction inbox")
                time.sleep(POLL_INTERVAL_S)
                continue

            target_tasks = [path for path in tasks if instruction_targets_station(path)]
            if target_tasks:
                if process_instruction(target_tasks[0]) is False:
                    stopping_reason = "Station stopped because experimental shared storage is unavailable"
                    break
                last_heartbeat = 0.0
            else:
                time.sleep(POLL_INTERVAL_S)

    except KeyboardInterrupt:
        logging.info("Station stopped by keyboard interrupt")
    except Exception:
        logging.exception("Fatal Station error")
        raise
    finally:
        heartbeat_stop.set()
        heartbeat_thread.join(timeout=HEARTBEAT_INTERVAL_S + 1.0)
        try:
            publish_heartbeats("offline", "offline", stopping_reason)
        except Exception:
            logging.exception("Could not publish offline heartbeat")
        try:
            shutdown()
        except Exception:
            logging.exception("Error during Station shutdown")


if __name__ == "__main__":
    configure_logging()
    main()
