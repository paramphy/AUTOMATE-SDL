"""Station-side guard for the shared experimental storage.

Station agents must never redirect scientific outputs to local storage. A failed
shared-folder check blocks task execution and raises a visible local warning.
"""

from __future__ import annotations

import os
import socket
import threading
import time
import uuid
from pathlib import Path

_CACHE_LOCK = threading.Lock()
_CACHE_ROOT: str | None = None
_CACHE_AT = 0.0
_CACHE_SECONDS = 3.0


_CACHE_LOCK = threading.Lock()
_CACHE_ROOT: str | None = None
_CACHE_AT = 0.0
_CACHE_SECONDS = 3.0


class SharedStorageUnavailable(RuntimeError):
    """The configured shared experiment storage cannot be read and written."""


def verify_shared_storage(shared_folder: Path, station_id: str, *, force: bool = False) -> None:
    """Verify shared-root access and write/delete permission for heartbeat files."""
    global _CACHE_ROOT, _CACHE_AT
    root = Path(shared_folder)
    cache_key = str(root)

    with _CACHE_LOCK:
        now = time.monotonic()
        if not force and _CACHE_ROOT == cache_key and now - _CACHE_AT < _CACHE_SECONDS:
            return

        try:
            if not root.is_dir():
                raise FileNotFoundError(
                    "The configured shared folder is not mounted or is not a directory."
                )

            # Force a real directory operation against the network share.
            with os.scandir(root) as entries:
                next(entries, None)

            heartbeat_directory = root / "heartbeat"
            heartbeat_directory.mkdir(parents=True, exist_ok=True)
            probe = heartbeat_directory / (
                f".sdl-{station_id}-{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex}.tmp"
            )
            descriptor = os.open(
                str(probe),
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(b"AUTOMATE-SDL station storage probe")
                    stream.flush()
                    os.fsync(stream.fileno())
            except Exception:
                try:
                    probe.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            probe.unlink()
            _CACHE_ROOT = cache_key
            _CACHE_AT = time.monotonic()

        except OSError as exc:
            _CACHE_ROOT = None
            _CACHE_AT = 0.0
            raise SharedStorageUnavailable(
                "The experimental shared folder is unavailable or not writable. "
                "No local data fallback will be used."
            ) from exc


def show_shared_storage_warning(station_id: str, error: BaseException) -> None:
    """Show a blocking alert on the station PC; always retain a local log message."""
    import logging

    message = (
        f"Station {station_id} cannot access the experimental shared storage.\n\n"
        "No scientific data will be saved to a local fallback. New operations are "
        "blocked until the network share is restored.\n\n"
        "Contact the researcher and inspect any operation that may already have started.\n\n"
        f"Details: {error}"
    )
    logging.critical(message)

    root = None
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        messagebox.showerror(
            "AUTOMATE SDL — Shared storage unavailable",
            message,
            parent=root,
        )
    except Exception:
        logging.exception("Could not display the station shared-storage warning window.")
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass
