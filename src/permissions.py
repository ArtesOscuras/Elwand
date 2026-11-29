"""Working-directory permissions for Elwand agent tools.

The agent's working directory is the active session's ``workingdirectory/``.
Reading is allowed by default (the agent may inspect files anywhere it can
reach). Writing and executing are allowed only inside the working directory;
anything outside is denied. A user approval layer (GUI prompt, patterns) will
be layered on top later: tools must go through :func:`require` so the policy
lives in one place.

This module is pure Python and thread-safe: it is imported from worker threads
and never touches tkinter.
"""

import os
import threading

ACTIONS = ("read", "write", "execute")


class PermissionDenied(Exception):
    """Raised when an agent action is not allowed by the current policy."""


def _working_root() -> str:
    from src.elwand_paths import workingdirectory
    return os.path.realpath(str(workingdirectory()))


def working_root() -> str:
    """Canonical path of the active session's working directory."""
    return _working_root()


def resolve(path, base=None) -> str:
    """Resolve ``path`` (``~``, relative to ``base`` or the working root).

    Symlinks are resolved, so a link that points outside the working directory
    is classified as external. A path that does not exist yet resolves through
    its closest existing ancestor, like ``os.path.realpath`` does.
    """
    if path is None:
        raise PermissionDenied("Missing path.")
    raw = str(path)
    if "\x00" in raw:
        raise PermissionDenied("Invalid path.")
    raw = os.path.expanduser(raw)
    if not os.path.isabs(raw):
        raw = os.path.join(base or _working_root(), raw)
    return os.path.realpath(raw)


def is_inside(path, root=None) -> bool:
    """True when ``path`` (already resolved) is the root or below it."""
    root = os.path.realpath(root or _working_root())
    target = os.path.realpath(str(path))
    try:
        return os.path.commonpath([root, target]) == root
    except ValueError:  # different drives on Windows
        return False


def _outside_allowed() -> bool:
    """Settings > Safety: allow write/execute outside the working directory."""
    try:
        from src import settings
        return bool(settings.get("agent_write_exec_outside", False))
    except Exception:
        return False


def _inside_action(action, target) -> bool:
    if target is None:
        # Execution defaults to the working directory itself.
        return True
    if is_inside(target):
        return True
    return _outside_allowed()


def evaluate(action, path=None, base=None):
    """Return ``(allowed, resolved_path)`` for an action without raising."""
    action = (action or "").strip().lower()
    if action not in ACTIONS:
        raise PermissionDenied(f"Unknown permission action: {action}")
    if action == "read":
        target = resolve(path, base) if path is not None else _working_root()
        return True, target
    target = resolve(path, base) if path is not None else _working_root()
    return _inside_action(action, target), target


def require(action, path=None, base=None, tool="", reason=""):
    """Check an action or raise :class:`PermissionDenied`.

    Tools call this before touching the filesystem or starting a process. Read
    is allowed anywhere; write/execute must stay inside the working directory.
    """
    allowed, target = evaluate(action, path, base)
    if not allowed:
        where = f" '{target}'" if target else ""
        tool_note = f" ({tool})" if tool else ""
        why = f" — {reason}" if reason else ""
        raise PermissionDenied(
            f"{action}{tool_note} outside the working directory{where} is not "
            f"allowed{why}. Enable 'Agent can write/execute outside the working "
            f"directory' in Settings > Safety, or stay inside {_working_root()}.")
    return target


def read_allowed(path, base=None) -> bool:
    """Reads are allowed by default; kept as a hook for future deny rules."""
    return True


def write_allowed(path, base=None) -> bool:
    return evaluate("write", path, base)[0]


def execute_allowed(path=None, base=None) -> bool:
    return evaluate("execute", path, base)[0]


_lock = threading.Lock()
_audit = None


def set_audit(callback):
    """Register a callback ``(action, path, tool, allowed)`` for auditing."""
    global _audit
    with _lock:
        _audit = callback


def audit(action, path, tool="", allowed=True):
    with _lock:
        cb = _audit
    if cb is None:
        return
    try:
        cb(action, path, tool, allowed)
    except Exception:
        pass
