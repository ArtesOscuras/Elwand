import json
import os
import threading
from src.elwand_paths import settings_file as _settings_path

_lock = threading.Lock()
_data = {}


def load():
    global _data
    path = _settings_path()
    if not path.exists():
        _data = {}
        return
    try:
        with _lock, open(str(path)) as f:
            _data = json.load(f)
    except (json.JSONDecodeError, OSError):
        _data = {}


def save():
    path = _settings_path()
    try:
        os.makedirs(str(path.parent), exist_ok=True)
        with _lock, open(str(path), "w") as f:
            json.dump(_data, f, indent=2)
    except (PermissionError, OSError):
        pass


# Prompt appended to every user turn (agent and consultor). Edited from
# Settings > Prompts; disabled or empty means nothing is appended.
DEFAULT_RECURRENT_PROMPT = (
    "[progress] Before finishing, call progress_append with at most 2 short lines "
    "of what you did (Done only).\n"
    "[style] Keep answer short, no recap, no long explanation unless asked. "
    "Expand only when the user requests detail."
)


def recurrent_prompt():
    """Return the enabled recurrent prompt text ('' when disabled/empty)."""
    data = get("recurrent_prompt")
    if not isinstance(data, dict):
        return DEFAULT_RECURRENT_PROMPT
    if not data.get("enabled", True):
        return ""
    text = data.get("text", DEFAULT_RECURRENT_PROMPT)
    return (text or "").strip()


def get(key, default=None):
    with _lock:
        return _data.get(key, default)


def set(key, value):
    with _lock:
        _data[key] = value
