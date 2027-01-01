"""Read/write availability checks for the configured experimental shared storage.

This module deliberately writes only a disposable probe file under the shared
heartbeat directory. It never redirects scientific output to local storage.
"""

from __future__ import annotations

import errno
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import HEARTBEAT_DIRECTORY, SHARED_ROOT

_CACHE_SECONDS = 3.0
_CACHE_LOCK = threading.Lock()
_CACHE_RESULT: dict | None = None
_CACHE_ROOT: str | None = None
_CACHE_AT = 0.0


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _perform_check(root_path: Path, heartbeat_directory: str) -> dict:
    checked_at = _utc_now()
    root = Path(root_path)

    try:
        if not root.is_dir():
            return {
                "available": False,
                "checked_at": checked_at,
                "error_code": "not_mounted",
                "message": (
                    "The configured experimental shared storage is unavailable. "
                    "New task scheduling is paused. Check the network share and contact the researcher."
                ),
            }

        # Force a directory operation against the actual share. Path.exists()
        # alone can return cached information for some network filesystems.
        with os.scandir(root) as entries:
            next(entries, None)

        probe_directory = root / heartbeat_directory
        probe_directory.mkdir(parents=True, exist_ok=True)
        probe_path = probe_directory / (
            f".sdl-control-center-probe-{os.getpid()}-{uuid.uuid4().hex}.tmp"
        )

        descriptor = os.open(
            str(probe_path),
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(b"AUTOMATE-SDL shared storage probe")
                stream.flush()
                os.fsync(stream.fileno())
        except Exception:
            try:
                probe_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

        # A successful create is not enough: the station protocol also needs
        # to remove temporary files after atomic writes.
        probe_path.unlink()

        return {
            "available": True,
            "checked_at": checked_at,
            "error_code": None,
            "message": "Experimental shared storage is reachable and writable.",
        }

    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EPERM):
            error_code = "permission_denied"
        elif exc.errno == errno.ENOENT:
            error_code = "not_mounted"
        else:
            error_code = "io_error"
        return {
            "available": False,
            "checked_at": checked_at,
            "error_code": error_code,
            "message": (
                "The configured experimental shared storage is unavailable or not writable. "
                "New task scheduling is paused. Check the network share and contact the researcher."
            ),
        }


def check_shared_storage(
    *,
    force: bool = False,
    root: Path | str | None = None,
    heartbeat_directory: str | None = None,
) -> dict:
    """Return cached storage status, probing at most once per cache window."""
    global _CACHE_AT, _CACHE_RESULT, _CACHE_ROOT

    configured_root = Path(root if root is not None else SHARED_ROOT)
    configured_heartbeat = heartbeat_directory or HEARTBEAT_DIRECTORY
    now = time.monotonic()
    with _CACHE_LOCK:
        cache_matches_root = (
            _CACHE_RESULT is not None
            and _CACHE_ROOT == str(configured_root)
        )
        if (
            not force
            and cache_matches_root
            and now - _CACHE_AT < _CACHE_SECONDS
        ):
            return dict(_CACHE_RESULT)

        result = _perform_check(configured_root, configured_heartbeat)
        _CACHE_RESULT = result
        _CACHE_ROOT = str(configured_root)
        _CACHE_AT = time.monotonic()
        return dict(result)
