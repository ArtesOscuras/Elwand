import json
import os
from datetime import datetime
from src.elwand_paths import navigations_dir as _navigations_dir

# Recording format marker stored in session.json. Sessions without it were
# written by the previous (leaner) recorder and are still readable.
FORMAT_VERSION = 2

# MIME -> body file extension. The body keeps its real type so an agent (or the
# user) can tell HTML from JSON, an image or a font at a glance.
_MIME_EXT = {
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "application/json": ".json",
    "application/ld+json": ".json",
    "application/manifest+json": ".json",
    "application/javascript": ".js",
    "text/javascript": ".js",
    "application/ecmascript": ".js",
    "text/css": ".css",
    "text/plain": ".txt",
    "text/csv": ".csv",
    "text/xml": ".xml",
    "application/xml": ".xml",
    "application/rss+xml": ".xml",
    "application/atom+xml": ".xml",
    "image/svg+xml": ".svg",
    "text/event-stream": ".txt",
    "application/x-www-form-urlencoded": ".txt",
    "application/graphql": ".txt",
    "application/wasm": ".wasm",
    "application/pdf": ".pdf",
    "application/zip": ".zip",
    "application/gzip": ".gz",
    "application/octet-stream": ".bin",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/avif": ".avif",
    "image/x-icon": ".ico",
    "image/vnd.microsoft.icon": ".ico",
    "image/bmp": ".bmp",
    "font/woff": ".woff",
    "font/woff2": ".woff2",
    "font/ttf": ".ttf",
    "font/otf": ".otf",
    "application/font-woff": ".woff",
    "application/font-woff2": ".woff2",
    "application/x-font-woff": ".woff",
    "application/x-font-ttf": ".ttf",
    "application/vnd.ms-fontobject": ".eot",
    "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
}


def _ensure_dir(target_dir):
    os.makedirs(target_dir, exist_ok=True)


def body_filename(mime_type, url=""):
    """Pick the stored body filename from the response MIME type."""
    mime = (mime_type or "").split(";")[0].strip().lower()
    if mime in _MIME_EXT:
        return "body" + _MIME_EXT[mime]
    if mime.startswith("text/"):
        return "body.txt"
    if mime.startswith("image/"):
        return "body.img"
    if mime.startswith("font/"):
        return "body.font"
    if mime.startswith("audio/"):
        return "body.audio"
    if mime.startswith("video/"):
        return "body.video"
    if "json" in mime:
        return "body.json"
    if "javascript" in mime or "ecmascript" in mime:
        return "body.js"
    if "xml" in mime:
        return "body.xml"
    # Fallback: use the URL extension when it is a sane one.
    ext = os.path.splitext((url or "").split("?")[0])[1].lower()
    if ext and len(ext) <= 6 and ext[1:].isalnum():
        return "body" + ext
    return "body.bin"


def save_session_meta(target_dir, target, browser):
    _ensure_dir(target_dir)
    meta = {
        "format": FORMAT_VERSION,
        "target": target,
        "browser": browser,
        "started_at": datetime.now().isoformat(),
        "request_count": 0,
    }
    with open(os.path.join(target_dir, "session.json"), "w") as f:
        json.dump(meta, f, indent=2)
    return meta


def _read_meta(target_dir):
    path = os.path.join(target_dir, "session.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path) as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


def _write_meta(target_dir, meta):
    tmp = os.path.join(target_dir, "session.json.tmp")
    with open(tmp, "w") as f:
        json.dump(meta, f, indent=2)
    os.replace(tmp, os.path.join(target_dir, "session.json"))


def merge_session_meta(target_dir, **fields):
    """Merge fields into session.json (best effort, never raises)."""
    meta = _read_meta(target_dir)
    if meta is None:
        return None
    meta.update(fields)
    try:
        _write_meta(target_dir, meta)
    except OSError:
        return None
    return meta


def update_session_count(target_dir, count):
    meta = _read_meta(target_dir)
    if meta is None:
        return
    meta["request_count"] = count
    meta["ended_at"] = datetime.now().isoformat()
    try:
        _write_meta(target_dir, meta)
    except OSError:
        pass


def save_request(target_dir, index, req_data, resp_data, body, body_file=None):
    """Write one captured request.

    ``body`` is ``None`` when the body could not be fetched, ``b""`` when the
    response had an empty body. Empty/failed bodies are recorded too (with
    metadata in response.json) so a missing capture is distinguishable from an
    empty response.
    """
    _ensure_dir(target_dir)
    method = req_data.get("method", "GET")
    path_part = req_data.get("url", "").rstrip("/").rsplit("/", 1)[-1] or "root"
    safe_path = "".join(c if c.isalnum() or c in "._-" else "_" for c in path_part)[:40]
    name = f"{index:04d}_{method}_{safe_path}"

    req_dir = os.path.join(target_dir, name)
    _ensure_dir(req_dir)

    with open(os.path.join(req_dir, "request.json"), "w") as f:
        json.dump(req_data, f, indent=2)

    if body is not None:
        fname = body_file or body_filename(resp_data.get("mimeType", ""),
                                           req_data.get("url", ""))
        body_path = os.path.join(req_dir, fname)
        written = None
        try:
            with open(body_path, "wb") as f:
                f.write(body if isinstance(body, bytes)
                        else str(body).encode(errors="replace"))
            written = fname
        except OSError as e:
            resp_data.setdefault("body", {})["write_error"] = str(e)
        size = len(body) if isinstance(body, (bytes, bytearray)) else len(
            str(body).encode("utf-8", errors="replace"))
        body_meta = resp_data.get("body") or {}
        body_meta.update({
            "file": written,
            "size": size,
            "empty": size == 0,
        })
        resp_data["body"] = body_meta

    with open(os.path.join(req_dir, "response.json"), "w") as f:
        json.dump(resp_data, f, indent=2)


def sanitize_name(target):
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in target)


def target_dir(target):
    return os.path.join(str(_navigations_dir()), sanitize_name(target))


class EventLog:
    """Append raw CDP events to ``events.jsonl`` for later inspection."""

    # High-frequency, low-value events that would dwarf the useful log.
    SKIP = frozenset({
        "Network.dataReceived",
        "Network.webSocketFrameSent",
        "Network.webSocketFrameReceived",
        "Network.webSocketFrameError",
        "Network.eventSourceMessageReceived",
    })

    def __init__(self, target_dir):
        self._path = os.path.join(target_dir, "events.jsonl")
        self._fh = None
        try:
            self._fh = open(self._path, "a", encoding="utf-8")
        except OSError:
            self._fh = None

    def write(self, method, params):
        if self._fh is None or method in self.SKIP:
            return
        try:
            self._fh.write(json.dumps(
                {"ts": datetime.now().isoformat(),
                 "method": method, "params": params}, default=str) + "\n")
            self._fh.flush()
        except (OSError, TypeError):
            pass

    def close(self):
        if self._fh is not None:
            try:
                self._fh.close()
            finally:
                self._fh = None


class StreamLog:
    """Append WebSocket / EventSource records to ``<subdir>/<id>.jsonl``."""

    def __init__(self, target_dir, subdir, stream_id):
        self._dir = os.path.join(target_dir, subdir)
        self._fh = None
        safe = "".join(c if c.isalnum() or c in "._-" else "_"
                       for c in str(stream_id))[:60] or "stream"
        self.path = os.path.join(self._dir, safe + ".jsonl")
        self.name = safe
        self.error = ""
        try:
            _ensure_dir(self._dir)
            self._fh = open(self.path, "a", encoding="utf-8")
        except OSError as e:
            self.error = str(e)

    def write(self, **record):
        if self._fh is None:
            return
        record.setdefault("ts", datetime.now().isoformat())
        try:
            self._fh.write(json.dumps(record, default=str) + "\n")
            self._fh.flush()
        except (OSError, TypeError):
            pass

    def close(self):
        if self._fh is not None:
            try:
                self._fh.close()
            finally:
                self._fh = None
