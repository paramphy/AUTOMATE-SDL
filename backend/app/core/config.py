"""Central application configuration loaded from config/orchestration_config.yaml.

No environment variables are required. Paths are resolved relative to the backend
folder unless shared_root is an absolute path.
"""
from pathlib import Path
import re
import yaml

BACKEND_DIR = Path(__file__).resolve().parents[2]
CONFIG_FILE = BACKEND_DIR / "config" / "orchestration_config.yaml"

if not CONFIG_FILE.exists():
    raise FileNotFoundError(
        f"Configuration file not found: {CONFIG_FILE}. "
        "Restore backend/config/orchestration_config.yaml."
    )

with CONFIG_FILE.open("r", encoding="utf-8") as stream:
    APP_CONFIG = yaml.safe_load(stream) or {}

if not isinstance(APP_CONFIG, dict):
    raise ValueError(f"{CONFIG_FILE} must contain a YAML mapping.")

PATHS = APP_CONFIG.get("paths", {})
SETTINGS = APP_CONFIG.get("settings", {})

def _local_path(value: str) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (BACKEND_DIR / path).resolve()

DATA_DIR = _local_path(PATHS.get("data_directory", "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_PATH = _local_path(PATHS.get("database", "data/sdl_control.db"))
DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
DATABASE_URL = f"sqlite:///{DATABASE_PATH.as_posix()}"

_shared_root_value = str(PATHS.get("shared_root", "shared_storage")).strip()
SHARED_ROOT = Path(_shared_root_value).expanduser()
# Recognize Windows drive-letter and UNC paths when validating on non-Windows.
_is_windows_absolute = bool(re.match(r"^[A-Za-z]:[\\/]", _shared_root_value))
_is_unc = _shared_root_value.startswith("\\\\")
if not SHARED_ROOT.is_absolute() and not _is_windows_absolute and not _is_unc:
    SHARED_ROOT = (BACKEND_DIR / SHARED_ROOT).resolve()

EXPERIMENTS_DIRECTORY = PATHS.get("experiments_directory", "experiments")
INSTRUCTION_DIRECTORY = PATHS.get("instruction_directory", "instructions")
STATUS_DIRECTORY = PATHS.get("status_directory", "status")
HEARTBEAT_DIRECTORY = PATHS.get("heartbeat_directory", "heartbeat")
OUTPUT_DIRECTORY = PATHS.get("output_directory", "data")

# Active learning uses its own lightweight file workspace and a separate Python
# environment so Ax/BoTorch do not become dependencies of the orchestration API.
ACTIVE_LEARNING_SETTINGS = APP_CONFIG.get("active_learning", {}) or {}
if not isinstance(ACTIVE_LEARNING_SETTINGS, dict):
    raise ValueError("active_learning configuration must be a YAML mapping.")
ACTIVE_LEARNING_DIR = _local_path(
    ACTIVE_LEARNING_SETTINGS.get("directory", "data/active_learning")
)
ACTIVE_LEARNING_DIR.mkdir(parents=True, exist_ok=True)
ACTIVE_LEARNING_PYTHON = str(
    ACTIVE_LEARNING_SETTINGS.get(
        "python_executable", ".venv-active-learning/Scripts/python.exe"
    )
).strip()

HEARTBEAT_STALE_SECONDS = int(SETTINGS.get("heartbeat_stale_seconds", 45))
HEARTBEAT_FUTURE_TOLERANCE_SECONDS = max(0, int(SETTINGS.get("heartbeat_future_tolerance_seconds", 5)))
MONITOR_INTERVAL_SECONDS = float(SETTINGS.get("monitor_interval_seconds", 2))
