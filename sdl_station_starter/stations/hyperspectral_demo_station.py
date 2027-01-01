from __future__ import annotations

"""
Standalone AUTOMATE-SDL demo Station.

This file is self-contained. It communicates only through the shared-folder
instruction/status/heartbeat protocol. No hardware is accessed.
"""
import csv
import json
import logging
import os
import socket
import struct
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
MACHINE_ID = "DEMO-TEST-PC"
STATION_ID = "HYPERSPECTRAL"
PUBLISH_MACHINE_HEARTBEAT = False
EXPECTED_OPERATION = "hyperspectral.capture"

SHARED_FOLDER = Path(
    r"\\argos.storage.uu.se\MyGroups$\Bronze\SOL_SDL\Orchestration"
)
POLL_INTERVAL_S = 2.0
HEARTBEAT_INTERVAL_S = 10.0
INSTRUMENT_CHECK_INTERVAL_S = 60.0

# False for unattended demo campaigns. Set True for operator confirmation.
REQUIRE_OPERATOR_CONFIRMATION = False

LOG_DIR = Path(__file__).resolve().parent / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / f"{STATION_ID.lower()}_station.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)

_HEARTBEAT_LOCK = threading.RLock()
_HEARTBEAT_STATE = ("online", "unknown", "Starting", None)


# ------------------------------- File helpers -------------------------------
def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        path.name + f".{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, default=str)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(5):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.2 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError("Instruction must contain a JSON object")
    return value


def safe_component(value: Any, field_name: str) -> str:
    value = str(value or "").strip()
    if (
        not value
        or value in {".", ".."}
        or any(char in value for char in '<>:"/\\|?*')
    ):
        raise ValueError(f"Missing or invalid {field_name}: {value!r}")
    return value


def task_id_of(task: dict[str, Any], path: Path) -> str:
    return str(task.get("task_id") or path.stem.removesuffix(".json"))


def output_directory(task: dict[str, Any]) -> Path:
    destination = task.get("destination")
    if not destination:
        destination = (task.get("parameters") or {}).get("output_path")

    if destination:
        relative = Path(str(destination))
        if relative.is_absolute() or any(
            part in {"", ".", ".."} for part in relative.parts
        ):
            raise ValueError(f"Unsafe relative task destination: {destination!r}")
        root = SHARED_FOLDER.resolve()
        output = (SHARED_FOLDER / relative).resolve()
        if output == root or root not in output.parents:
            raise ValueError(f"Destination escapes shared folder: {destination!r}")
    else:
        experiment_id = safe_component(task.get("experiment_id"), "experiment_id")
        experiment_name = safe_component(
            task.get("experiment_name"), "experiment_name"
        )
        output = (
            SHARED_FOLDER
            / "data"
            / experiment_id
            / f"{experiment_id}_{experiment_name}"
        )

    output.mkdir(parents=True, exist_ok=True)
    return output


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def publish_status(task_id: str, status: str, **extra: Any) -> None:
    atomic_write_json(
        SHARED_FOLDER / "status" / STATION_ID / f"{task_id}.json",
        {
            "machine_id": MACHINE_ID,
            "station_id": STATION_ID,
            "task_id": task_id,
            "status": status,
            "updated_at": utc_now(),
            **extra,
        },
    )


# ------------------------------- Heartbeats ---------------------------------
def _write_heartbeat_files(
    machine_state: str,
    instrument_state: str,
    message: str,
    current_task_id: str | None = None,
) -> None:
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
            "current_task_id": current_task_id,
            "instrument_state": instrument_state,
        },
    )
    if PUBLISH_MACHINE_HEARTBEAT:
        atomic_write_json(
            SHARED_FOLDER / "heartbeat" / "machines" / f"{MACHINE_ID}.json",
            {
                "machine_id": MACHINE_ID,
                "hostname": socket.gethostname(),
                "state": machine_state,
                "updated_at": timestamp,
                "message": message,
            },
        )


def publish_heartbeats(
    machine_state: str,
    instrument_state: str,
    message: str = "",
    current_task_id: str | None = None,
) -> None:
    global _HEARTBEAT_STATE
    with _HEARTBEAT_LOCK:
        _HEARTBEAT_STATE = (
            machine_state,
            instrument_state,
            message,
            current_task_id,
        )
        _write_heartbeat_files(*_HEARTBEAT_STATE)


def heartbeat_worker(stop_event: threading.Event) -> None:
    while not stop_event.wait(HEARTBEAT_INTERVAL_S):
        try:
            with _HEARTBEAT_LOCK:
                _write_heartbeat_files(*_HEARTBEAT_STATE)
        except Exception:
            logging.exception("Could not refresh heartbeat")


# ------------------------------- Operator UI --------------------------------
def operator_confirmation(task: dict[str, Any]) -> tuple[str, str | None]:
    """Optional confirmation popup. Returns ready/problem/cancel."""
    try:
        import tkinter as tk
        from tkinter import simpledialog
    except Exception as exc:
        raise RuntimeError(f"Tkinter is unavailable: {exc}") from exc

    decision: dict[str, str | None] = {"value": "cancel", "note": None}
    root = tk.Tk()
    root.title(f"AUTOMATE-SDL — {STATION_ID}")
    root.attributes("-topmost", True)
    root.geometry("600x390")
    root.resizable(True, True)

    tk.Label(
        root,
        text="Operator confirmation required",
        font=("Segoe UI", 15, "bold"),
    ).pack(anchor="w", padx=20, pady=(18, 12))

    details = (
        f"Experiment: {task.get('experiment_id', '—')}\n"
        f"Name: {task.get('experiment_name', '—')}\n"
        f"Task: {task.get('task_id', '—')}\n"
        f"Station: {task.get('station_id', '—')}\n"
        f"Operation: {task.get('operation', '—')}\n\n"
        + str(
            task.get("operator_instructions")
            or "Prepare/check the instrument, then choose Ready / Start."
        )
    )
    tk.Label(root, text=details, justify="left", anchor="w", wraplength=550).pack(
        fill="both", expand=True, padx=20, pady=10
    )

    buttons = tk.Frame(root)
    buttons.pack(fill="x", padx=15, pady=15)

    def choose(value: str, note: str | None = None) -> None:
        decision["value"] = value
        decision["note"] = note
        root.destroy()

    def report_problem() -> None:
        note = simpledialog.askstring(
            "Problem", "Describe the problem:", parent=root
        )
        if note is not None:
            choose("problem", note.strip() or "Operator reported a problem")

    tk.Button(
        buttons, text="Ready / Start", command=lambda: choose("ready")
    ).pack(side="left", expand=True, padx=5)
    tk.Button(buttons, text="Problem", command=report_problem).pack(
        side="left", expand=True, padx=5
    )
    tk.Button(
        buttons,
        text="Cancel",
        command=lambda: choose("cancel", "Cancelled by operator"),
    ).pack(side="left", expand=True, padx=5)
    root.protocol(
        "WM_DELETE_WINDOW",
        lambda: choose("cancel", "Popup closed by operator"),
    )
    root.mainloop()
    return decision["value"], decision["note"]


# -------------------------- Station-specific hooks --------------------------
def initialise() -> None:
    logging.info("%s demo Station initialised; no hardware is used.", STATION_ID)


def check_instrument() -> tuple[bool, str]:
    return True, f"{STATION_ID} demo ready (hardware-free simulation)"


def execute(
    operation: str,
    parameters: dict[str, Any],
    task: dict[str, Any],
) -> dict[str, Any]:
    if operation != EXPECTED_OPERATION:
        raise ValueError(f"Expected {EXPECTED_OPERATION!r}, got {operation!r}")
    if not isinstance(parameters, dict):
        raise ValueError("Instruction parameters must be an object")

    experiment_id = safe_component(task.get("experiment_id"), "experiment_id")
    out = output_directory(task)

    # Compact ENVI cube: 32 lines x 32 samples x 16 bands, uint16, BIL.
    lines, samples, bands = 32, 32, 16
    stem = f"{experiment_id}_hyperspectral_demo"
    bil_path = out / f"{stem}.bil"
    hdr_path = out / f"{stem}.hdr"
    metadata_path = out / f"{experiment_id}_hyperspectral_demo_metadata.json"

    temporary = bil_path.with_name(bil_path.name + f".{os.getpid()}.tmp")
    try:
        with temporary.open("wb") as stream:
            # BIL order: line, then band, then sample.
            for line in range(lines):
                for band in range(bands):
                    for sample in range(samples):
                        value = (line * 13 + sample * 7 + band * 101) % 4096
                        stream.write(struct.pack("<H", value))
        os.replace(temporary, bil_path)
    finally:
        temporary.unlink(missing_ok=True)

    wavelengths = [round(450.0 + 20.0 * band, 2) for band in range(bands)]
    header = (
        "ENVI\n"
        f"samples = {samples}\n"
        f"lines = {lines}\n"
        f"bands = {bands}\n"
        "header offset = 0\n"
        "file type = ENVI Standard\n"
        "data type = 12\n"
        "interleave = bil\n"
        "byte order = 0\n"
        "wavelength units = Nanometers\n"
        "wavelength = {" + ", ".join(map(str, wavelengths)) + "}\n"
    )
    atomic_write_text(hdr_path, header)

    atomic_write_json(
        metadata_path,
        {
            "demo": True,
            "simulation": True,
            "hardware_used": False,
            "station_id": STATION_ID,
            "machine_id": MACHINE_ID,
            "experiment_id": experiment_id,
            "experiment_name": task["experiment_name"],
            "operation": operation,
            "cube": {
                "lines": lines,
                "samples": samples,
                "bands": bands,
                "dtype": "uint16",
                "interleave": "bil",
                "wavelength_nm": wavelengths,
            },
            "files": [hdr_path.name, bil_path.name],
            "created_at": utc_now(),
        },
    )
    return {
        "demo": True,
        "experiment_directory": str(out),
        "files": [hdr_path.name, bil_path.name, metadata_path.name],
    }


# ----------------------------- Task processing ------------------------------
def instruction_targets_station(path: Path) -> bool:
    try:
        task = read_json(path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logging.warning("Skipping unreadable instruction %s: %s", path.name, exc)
        return False
    return (
        task.get("station_id") == STATION_ID
        and task.get("machine_id") == MACHINE_ID
    )


def process_instruction(instruction_path: Path) -> bool:
    try:
        verify_shared_storage(SHARED_FOLDER, STATION_ID, force=True)
    except SharedStorageUnavailable as exc:
        show_shared_storage_warning(STATION_ID, exc)
        return False
    claimed_path = instruction_path.with_name(
        instruction_path.name + ".claimed"
    )
    task_id_hint = instruction_path.stem
    publish_heartbeats(
        "online",
        "waiting_for_operator",
        f"Claiming task {task_id_hint}",
        task_id_hint,
    )
    try:
        os.replace(instruction_path, claimed_path)
    except FileNotFoundError:
        return True
    task_id = claimed_path.stem.removesuffix(".json")
    try:
        task = read_json(claimed_path)
        task_id = task_id_of(task, claimed_path)

        required = (
            "operation",
            "experiment_id",
            "experiment_name",
            "station_id",
            "machine_id",
        )
        missing = [key for key in required if not task.get(key)]
        if missing:
            raise ValueError(
                "Missing required instruction fields: " + ", ".join(missing)
            )
        if task["station_id"] != STATION_ID:
            raise ValueError("Instruction targets a different Station")
        if task["machine_id"] != MACHINE_ID:
            raise ValueError("Instruction targets a different machine")

        available, message = check_instrument()
        if not available:
            publish_status(task_id, "blocked", message=message)
            publish_heartbeats("online", "unavailable", message)
            return True
        if REQUIRE_OPERATOR_CONFIRMATION:
            publish_status(task_id, "waiting_for_operator")
            publish_heartbeats(
                "online",
                "waiting_for_operator",
                f"Waiting for operator for task {task_id}",
                task_id,
            )
            decision, note = operator_confirmation(task)
            if decision == "problem":
                publish_status(
                    task_id,
                    "blocked",
                    message=note or "Operator reported a problem",
                )
                publish_heartbeats("online", "fault", note or "Problem reported")
                return True
            if decision != "ready":
                publish_status(
                    task_id,
                    "cancelled",
                    message=note or "Cancelled by operator",
                )
                publish_heartbeats("online", "ready", "Task cancelled")
                return True
        verify_shared_storage(SHARED_FOLDER, STATION_ID, force=True)
        publish_status(task_id, "running")
        publish_heartbeats(
            "busy", "busy", f"Executing task {task_id}", task_id
        )
        result = execute(str(task["operation"]), task.get("parameters", {}), task)
        publish_status(task_id, "completed", result=result)
        publish_heartbeats(
            "online", "ready", f"Task {task_id} completed", None
        )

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
        except Exception:
            logging.exception("Could not publish failed task status")
        try:
            publish_heartbeats(
                "online", "fault", f"Task {task_id} failed: {exc}", None
            )
        except Exception:
            logging.exception("Could not publish fault heartbeat")

    # Keep .claimed as a durable record. Never auto-run a claimed task on restart.
    return True


def main() -> None:
    try:
        verify_shared_storage(SHARED_FOLDER, STATION_ID, force=True)
    except SharedStorageUnavailable as exc:
        show_shared_storage_warning(STATION_ID, exc)
        return
    inbox = SHARED_FOLDER / "instructions" / STATION_ID
    inbox.mkdir(parents=True, exist_ok=True)
    logging.info(
        "Starting Station=%s Machine=%s SharedFolder=%s",
        STATION_ID,
        MACHINE_ID,
        SHARED_FOLDER,
    )
    initialise()

    available, message = check_instrument()
    publish_heartbeats(
        "online", "ready" if available else "unavailable", message
    )

    stop_event = threading.Event()
    worker = threading.Thread(
        target=heartbeat_worker,
        args=(stop_event,),
        name=f"{STATION_ID}-heartbeat",
        daemon=True,
    )
    worker.start()

    stopping_reason = "Station stopped"
    try:
        while True:
            try:
                verify_shared_storage(SHARED_FOLDER, STATION_ID)
            except SharedStorageUnavailable as exc:
                show_shared_storage_warning(STATION_ID, exc)
                stopping_reason = "Station stopped because experimental shared storage is unavailable"
                break

            try:
                for instruction_path in sorted(inbox.glob("task-*.json")):
                    if instruction_targets_station(instruction_path):
                        if process_instruction(instruction_path) is False:
                            stopping_reason = "Station stopped because experimental shared storage is unavailable"
                            raise SharedStorageUnavailable(stopping_reason)
                        break
            except OSError:
                logging.exception("Could not scan instruction folder %s", inbox)
            time.sleep(POLL_INTERVAL_S)
    except KeyboardInterrupt:
        stopping_reason = "Stopped by keyboard interrupt"
        logging.info(stopping_reason)
    finally:
        stop_event.set()
        worker.join(timeout=HEARTBEAT_INTERVAL_S + 1)
        try:
            publish_heartbeats("offline", "offline", stopping_reason)
        except Exception:
            logging.exception("Could not publish final offline heartbeat")
        logging.info("Station shutdown complete")


if __name__ == "__main__":
    main()
