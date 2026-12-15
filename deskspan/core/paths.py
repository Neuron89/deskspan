"""Where DeskSpan keeps its data: %LOCALAPPDATA%\\DeskSpan or ~/Library/Application Support/DeskSpan."""
import json
import os
import re
import sys

from .. import APP_NAME


def data_dir():
    """Root data folder. DESKSPAN_DATA_DIR overrides it (used by tests)."""
    root = os.environ.get("DESKSPAN_DATA_DIR")
    if not root:
        if sys.platform == "darwin":
            base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
        else:
            base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        root = os.path.join(base, APP_NAME)
    os.makedirs(root, exist_ok=True)
    return root


def sub_dir(name):
    path = os.path.join(data_dir(), name)
    os.makedirs(path, exist_ok=True)
    return path


def profiles_dir():
    return sub_dir("profiles")


def sets_dir():
    return sub_dir("sets")


def settings_path():
    return os.path.join(data_dir(), "settings.json")


def state_path():
    return os.path.join(data_dir(), "state.json")


def log_path():
    return os.path.join(data_dir(), "last-run.log")


_RESERVED = {"con", "prn", "aux", "nul"} | {"com%d" % i for i in range(1, 10)} | {"lpt%d" % i for i in range(1, 10)}


def safe_name(name, fallback="untitled"):
    """Turn free text into a safe file or folder name."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip().strip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)[:80].strip()
    if not cleaned or cleaned.lower() in _RESERVED:
        return fallback
    return cleaned


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def load_settings():
    data = read_json(settings_path(), {})
    return data if isinstance(data, dict) else {}


def save_settings(settings):
    write_json(settings_path(), settings)
