"""Workspace sessions: one isolated data root per engagement.

A session is a directory under ``<global home>/sessions/<id>/`` holding the
Elwand-internal state (databases, credentials, handshakes, logs, session.json)
and the agent's working directory (``workingdirectory/``), with reports,
dictionaries, rules, navigations, POCs and the tool-output cache inside it.
Global settings/assets (settings.json, llm.json, models catalog, bundled
dictionaries/rules, browser profiles, the RT2800 driver) stay shared across
sessions.

The active session is persisted in ``<global home>/active_session`` and applied
to :mod:`src.elwand_paths` so every path helper resolves inside it.
"""

import json
import os
import re
import shutil
import threading
import uuid
from datetime import datetime

import src.elwand_paths as paths

_LOCK = threading.Lock()

# The agent's working directory and the artifact folders created with it.
WORKING_DIR = "workingdirectory"
_WORKING_SUBDIRS = ("reports", "lst", "rules", "navigations", "pocs", "cache")
# Living documents seeded with every new session.
PROGRESS_FILE = "progress.md"
FINDINGS_FILE = "findings.md"
# Elwand-internal state, kept outside the working directory and created on demand.
_INTERNAL_DIRS = ("databases", "credentials", "handshakes", "logs")
# Old flat-layout artifact names mapped into the working directory.
_LEGACY_ARTIFACTS = {"evidence": "navigations"}
# Flat-layout names that must be detected at the global home root.
_LEGACY_ROOT_DIRS = _INTERNAL_DIRS + _WORKING_SUBDIRS


def _root():
    return paths.global_home()


def sessions_root():
    p = _root() / "sessions"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _active_file():
    return _root() / "active_session"


def session_dir(session_id):
    return sessions_root() / session_id


def _meta_path(session_id):
    return session_dir(session_id) / "meta.json"


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _slug(text):
    return re.sub(r"[^a-zA-Z0-9_.-]+", "-", (text or "").strip()).strip("-")[:40]


def _next_auto_name():
    """Next free `newN` name for sessions created without a custom name."""
    used = set()
    try:
        for d in sessions_root().iterdir():
            if d.is_dir():
                meta = _read_json(d / "meta.json") or {}
                name = (meta.get("name") or "").strip().lower()
                if name:
                    used.add(name)
    except OSError:
        pass
    i = 1
    while f"new{i}" in used:
        i += 1
    return f"new{i}"


def _gen_id(name=""):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = uuid.uuid4().hex[:4]
    slug = _slug(name)
    return f"{stamp}-{slug}-{suffix}" if slug else f"{stamp}-{suffix}"


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(path) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, str(path))


def _read_json(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def read_meta(session_id):
    meta = _read_json(_meta_path(session_id)) or {}
    meta.setdefault("id", session_id)
    meta.setdefault("name", session_id)
    return meta


def _write_meta(session_id, meta):
    meta["id"] = session_id
    meta["updated"] = _now()
    _write_json(_meta_path(session_id), meta)


def _touch(session_id):
    meta = read_meta(session_id)
    meta["updated"] = _now()
    _write_json(_meta_path(session_id), meta)


def get_active_id():
    try:
        sid = _active_file().read_text().strip()
    except OSError:
        return None
    return sid or None


def set_active(session_id):
    d = session_dir(session_id)
    if not d.is_dir():
        raise ValueError(f"Session not found: {session_id}")
    _migrate_layout(d)
    _seed_findings(d)
    paths.set_session_dir(d)
    _active_file().write_text(session_id)
    _touch(session_id)
    return session_id


def create(name=None, activate=True):
    with _LOCK:
        name = (name or "").strip() or _next_auto_name()
        sid = _gen_id(name)
        d = session_dir(sid)
        d.mkdir(parents=True, exist_ok=False)
        _ensure_layout(d)
        created = _now()
        _write_meta(sid, {
            "name": name,
            "created": created,
            "target": "",
            "notes": "",
        })
        _seed_progress(d, sid, name, created)
        _seed_findings(d)
    if activate:
        set_active(sid)
    return sid


def list_sessions():
    result = []
    active = get_active_id()
    try:
        entries = list(sessions_root().iterdir())
    except OSError:
        return result
    for d in entries:
        if not d.is_dir():
            continue
        meta = _read_json(d / "meta.json")
        if meta is None:
            # tolerate a directory without meta (partial copy/import)
            meta = {"id": d.name, "name": d.name,
                    "created": "", "updated": ""}
        meta.setdefault("id", d.name)
        meta["active"] = d.name == active
        result.append(meta)
    result.sort(key=lambda m: (m.get("updated") or "", m.get("id") or ""),
                reverse=True)
    return result


def rename(session_id, name):
    meta = read_meta(session_id)
    meta["name"] = (name or "").strip() or meta.get("name") or session_id
    _write_meta(session_id, meta)
    return meta["name"]


def delete(session_id):
    if session_id == get_active_id():
        raise ValueError("Cannot delete the active session; switch first.")
    d = session_dir(session_id)
    if not d.is_dir():
        raise ValueError(f"Session not found: {session_id}")
    shutil.rmtree(d)


def _ensure_layout(d):
    """Create the working directory and its artifact subfolders."""
    working = d / WORKING_DIR
    working.mkdir(parents=True, exist_ok=True)
    for sub in _WORKING_SUBDIRS:
        (working / sub).mkdir(exist_ok=True)
    return working


def _progress_template(session_id, name, created, target=""):
    """The progress file is an append-only log maintained by progress_append."""
    return "# Progress\n\n"


def _seed_progress(d, session_id, name, created, target=""):
    """Create reports/progress.md for a new session (never overwrites)."""
    path = d / WORKING_DIR / "reports" / PROGRESS_FILE
    if path.exists():
        return path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_progress_template(session_id, name, created, target))
    except OSError:
        return None
    return path


def _seed_findings(d):
    """Create reports/findings.md for a session (never overwrites)."""
    path = d / WORKING_DIR / "reports" / FINDINGS_FILE
    if path.exists():
        return path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Findings\n\n")
    except OSError:
        return None
    return path


def _merge_into(src, dst):
    """Move the entries of src into dst without overwriting; drop src if empty."""
    if not src.is_dir():
        return False
    dst.mkdir(parents=True, exist_ok=True)
    moved = False
    for item in list(src.iterdir()):
        target = dst / item.name
        if target.exists():
            continue
        try:
            shutil.move(str(item), str(target))
            moved = True
        except (OSError, shutil.Error):
            pass
    try:
        src.rmdir()
    except OSError:
        pass
    return moved


def _migrate_layout(d):
    """Move legacy session folders into the new working-directory layout."""
    working = _ensure_layout(d)
    moved = False
    for name in _WORKING_SUBDIRS:
        if _merge_into(d / name, working / name):
            moved = True
    for old_name, new_name in _LEGACY_ARTIFACTS.items():
        if _merge_into(d / old_name, working / new_name):
            moved = True
    return moved


def _migrate_legacy():
    """Best-effort move of the old flat layout into a 'default' session."""
    home = paths.global_home()
    has_legacy = any((home / n).is_dir() for n in _LEGACY_ROOT_DIRS) \
        or any((home / n).is_dir() for n in _LEGACY_ARTIFACTS) \
        or (home / "session.json").is_file()
    if not has_legacy:
        return None

    sid = "default"
    d = session_dir(sid)
    d.mkdir(parents=True, exist_ok=True)
    working = _ensure_layout(d)

    # The model catalog cache is global, not per-session.
    catalog = home / "databases" / "models_catalog.json"
    if catalog.is_file():
        try:
            shutil.move(str(catalog), str(home / "models_catalog.json"))
        except (OSError, shutil.Error):
            pass

    moved = False
    for name in _INTERNAL_DIRS:
        if _merge_into(home / name, d / name):
            moved = True
    for name in _WORKING_SUBDIRS:
        if name in ("lst", "rules"):
            # Handled below: seeded stock copies must not be migrated.
            continue
        if _merge_into(home / name, working / name):
            moved = True
    for old_name, new_name in _LEGACY_ARTIFACTS.items():
        if _merge_into(home / old_name, working / new_name):
            moved = True

    sf = home / "session.json"
    if sf.is_file():
        try:
            shutil.move(str(sf), str(d / "session.json"))
            moved = True
        except (OSError, shutil.Error):
            pass

    # Keep user-created dictionaries/rules; the seeded stock copies are
    # redundant now that the package is the stock source.
    for sub, stock in (("lst", paths.stock_lst_dir()),
                       ("rules", paths.stock_rules_dir())):
        src = home / sub
        if not src.is_dir():
            continue
        stock_names = set()
        try:
            stock_names = {f.name for f in stock.iterdir() if f.is_file()}
        except OSError:
            pass
        for f in list(src.iterdir()):
            if not f.is_file() or f.name in stock_names:
                continue
            try:
                shutil.move(str(f), str(working / sub / f.name))
                moved = True
            except (OSError, shutil.Error):
                pass

    if not moved:
        try:
            shutil.rmtree(d)
        except OSError:
            pass
        return None

    _write_meta(sid, {"name": "default", "created": _now(),
                      "target": "", "notes": ""})
    return sid


def _migrate_all_layouts():
    """Apply the working-directory layout to every existing session."""
    try:
        entries = list(sessions_root().iterdir())
    except OSError:
        return
    for d in entries:
        if d.is_dir():
            _migrate_layout(d)
            _seed_findings(d)


def bootstrap():
    """Ensure sessions exist, apply the active one, and return its id."""
    sid = _bootstrap()
    _migrate_all_layouts()
    return sid


def _bootstrap():
    existing = list_sessions()
    if not existing:
        migrated = _migrate_legacy()
        if migrated:
            set_active(migrated)
            return migrated
        sid = create(name=None, activate=False)
        set_active(sid)
        return sid

    active = get_active_id()
    if active and session_dir(active).is_dir():
        paths.set_session_dir(session_dir(active))
        return active

    sid = existing[0]["id"]
    set_active(sid)
    return sid
