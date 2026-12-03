"""HTTP + SSE server for the Elwand mobile client.

Only the standard library is used (``http.server``, ``json``, ``hmac``...).
The server listens on loopback by default and is meant to be published through
Tailscale Serve or a tunnel; it never handles TLS itself.

Routes (all under ``/api/v1``)::

    GET    /ping                 health (no auth)
    POST   /pair                 redeem a one-time pairing code (no auth)
    GET    /status               agent/queue/context/server status
    GET    /sessions             list sessions
    POST   /sessions             create a session (and activate it)
    PATCH  /sessions/{id}        rename
    DELETE /sessions/{id}        delete (?force=1 for the active session)
    POST   /sessions/{id}/activate
    GET    /skills               categories and per-skill state
    PUT    /skills/{key}         enable/disable a skill
    GET    /chat/history         structured conversation history
    POST   /chat                 submit an agent prompt (202)
    POST   /chat/stop            interrupt the current turn
    GET    /events?since=N       server-sent events (replay + live)
"""

import hmac
import json
import os
import threading
import time
import traceback
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from src.api.auth import PairingCodes, RateLimiter, new_token
from src.api.backend import ApiError

PROTOCOL_VERSION = 2
MAX_BODY_BYTES = 1024 * 1024
SERVER_NAME = "Elwand"


def _dbg(message):
    """Best-effort diagnostics; never raises (pipx installs are read-only)."""
    try:
        from src.elwand_paths import logs_dir
        path = os.path.join(str(logs_dir()), "debugging_logs")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  [remote-api] {message}\n"
        with open(path, "a") as f:
            f.write(line)
    except (PermissionError, OSError):
        pass


class _HTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    block_on_close = False


class RemoteServer:
    """Owns the listening socket, token and pairing codes."""

    def __init__(self, backend, token, host="127.0.0.1", port=8787):
        self.backend = backend
        self.token = token or new_token()
        self.host = host or "127.0.0.1"
        try:
            self.port = int(port) if port is not None else 8787
        except (TypeError, ValueError):
            self.port = 8787
        self._pairing = PairingCodes()
        self._auth_failures = RateLimiter(40, 60)
        self._httpd = None
        self._thread = None
        self._stop = threading.Event()
        self._clients = 0
        self._clients_lock = threading.Lock()

    # ─── lifecycle ───────────────────────────────────────────
    @property
    def running(self):
        return self._httpd is not None

    @property
    def address(self):
        return f"http://{self.host}:{self.port}"

    @property
    def clients(self):
        with self._clients_lock:
            return self._clients

    def start(self):
        """Bind and serve. Returns ``(ok, error_message)``."""
        if self._httpd is not None:
            return True, ""
        try:
            httpd = _HTTPServer((self.host, self.port),
                                partial(_Handler, remote=self))
        except OSError as e:
            _dbg(f"bind failed on {self.host}:{self.port}: {e}")
            return False, str(e)
        self._httpd = httpd
        if int(self.port) == 0:
            try:
                self.port = int(httpd.server_address[1])
            except (IndexError, TypeError, ValueError):
                pass
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._serve, name="elwand-remote-api", daemon=True)
        self._thread.start()
        _dbg(f"listening on {self.host}:{self.port}")
        return True, ""

    def _serve(self):
        httpd = self._httpd
        try:
            httpd.serve_forever(poll_interval=0.25)
        except Exception:
            _dbg("server loop error:\n" + traceback.format_exc())
        finally:
            try:
                httpd.server_close()
            except Exception:
                pass

    def stop(self):
        self._stop.set()
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        _dbg("stopped")

    def set_token(self, token):
        self.token = token or new_token()
        self._auth_failures.reset()
        return self.token

    # ─── pairing ─────────────────────────────────────────────
    def new_pairing_code(self):
        return self._pairing.new_code()

    def redeem_pairing_code(self, code, ip):
        if self._pairing.redeem(code, ip):
            return self.token
        return None

    # ─── status for the settings dialog ─────────────────────
    def status(self):
        return {
            "running": self.running,
            "host": self.host,
            "port": self.port,
            "address": self.address,
            "clients": self.clients,
        }

    # ─── auth ────────────────────────────────────────────────
    def auth_allowed(self, client_ip):
        return self._auth_failures.allow(client_ip or "?")

    def _check_token(self, candidate):
        if not candidate or not self.token:
            return False
        return hmac.compare_digest(str(candidate), str(self.token))


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ElwandAPI/1"
    sys_version = ""

    def __init__(self, *args, **kwargs):
        self.remote = kwargs.pop("remote")
        super().__init__(*args, **kwargs)

    # Keep the console clean; diagnostics go to debugging_logs.
    def log_message(self, fmt, *args):
        return

    # ─── HTTP verbs ─────────────────────────────────────────
    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_OPTIONS(self):
        self._json(204, None)

    # ─── routing ────────────────────────────────────────────
    def _dispatch(self, method):
        parsed = urlparse(self.path)
        path = unquote(parsed.path or "/")
        query = parse_qs(parsed.query or "")

        # Consume the body up front. Handlers that do not need it would
        # otherwise leave it in the socket and a keep-alive client would send
        # its next request on top of the leftover bytes (501 Unsupported
        # method).
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            self._json(411, {"error": "Content-Length is required."})
            return
        self._body_bytes = None
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length > 0:
            if length > MAX_BODY_BYTES:
                self.close_connection = True
                self._json(413, {"error": "Request body too large."})
                return
            self._body_bytes = self.rfile.read(length)

        try:
            if method == "GET" and path == "/api/v1/ping":
                return self._ping()
            if method == "POST" and path == "/api/v1/pair":
                return self._pair()

            if not self._authorized(path, query):
                return

            if method == "GET" and path == "/api/v1/status":
                return self._json(200, self.remote.backend.status())
            if method == "GET" and path == "/api/v1/events":
                return self._events(query)

            if path == "/api/v1/sessions":
                if method == "GET":
                    return self._json(200, self.remote.backend.sessions())
                if method == "POST":
                    body = self._body()
                    return self._json(
                        201, self.remote.backend.create_session(
                            (body.get("name") or "").strip()))
            if path.startswith("/api/v1/sessions/"):
                rest = path[len("/api/v1/sessions/"):].strip("/")
                if rest.endswith("/activate") and method == "POST":
                    sid = rest[:-len("/activate")].strip("/")
                    return self._json(
                        200, self.remote.backend.activate_session(sid))
                if method == "PATCH":
                    body = self._body()
                    return self._json(
                        200, self.remote.backend.rename_session(
                            rest, (body.get("name") or "").strip()))
                if method == "DELETE":
                    force = _as_bool(query.get("force", ["0"])[0])
                    return self._json(
                        200, self.remote.backend.delete_session(rest, force))

            if method == "GET" and path == "/api/v1/skills":
                return self._json(200, self.remote.backend.skills())
            if method == "PUT" and path.startswith("/api/v1/skills/"):
                key = path[len("/api/v1/skills/"):].strip("/")
                body = self._body()
                return self._json(
                    200, self.remote.backend.set_skill(
                        key, bool(body.get("enabled"))))

            if method == "GET" and path == "/api/v1/chat/history":
                try:
                    limit = int(query.get("limit", ["200"])[0])
                except (TypeError, ValueError):
                    limit = 200
                return self._json(
                    200, self.remote.backend.history(
                        max(1, min(500, limit))))

            if method == "POST" and path == "/api/v1/chat/compact":
                return self._json(202, self.remote.backend.compact())

            if method == "POST" and path == "/api/v1/chat":
                body = self._body()
                text = body.get("text")
                if not isinstance(text, str) or not text.strip():
                    raise ApiError(400, "Missing prompt text.")
                mode = body.get("mode") or "agent"
                if not isinstance(mode, str):
                    mode = "agent"
                return self._json(
                    202, self.remote.backend.submit(text, mode.strip().lower()))

            if method == "POST" and path == "/api/v1/chat/stop":
                return self._json(200, self.remote.backend.stop())

            raise ApiError(404, "Not found.")
        except ApiError as e:
            self._json(e.status, {"error": e.message})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as e:
            _dbg(f"{method} {path} error: {e}\n{traceback.format_exc()}")
            try:
                self._json(500, {"error": "Internal server error."})
            except Exception:
                pass

    # ─── endpoints ──────────────────────────────────────────
    def _ping(self):
        info = dict(self.remote.backend.server_info())
        info.update({
            "ok": True,
            "protocol": PROTOCOL_VERSION,
            "auth_required": True,
        })
        return self._json(200, info)

    def _pair(self):
        ip = self.client_address[0] if self.client_address else "?"
        body = self._body()
        code = body.get("code") or body.get("pairing_code") or ""
        token = self.remote.redeem_pairing_code(code, ip)
        if not token:
            _dbg(f"pairing rejected from {ip}")
            return self._json(401, {"error": "Invalid or expired pairing code."})
        info = dict(self.remote.backend.server_info())
        info.update({
            "ok": True,
            "protocol": PROTOCOL_VERSION,
            "token": token,
            "server": info.get("name") or SERVER_NAME,
        })
        _dbg(f"paired device from {ip}")
        return self._json(200, info)

    def _events(self, query):
        hub = self.remote.backend.hub
        if hub is None:
            raise ApiError(503, "Events are not available.")
        try:
            since = int(query.get("since", ["0"])[0])
        except (TypeError, ValueError):
            since = 0
        since = max(0, since)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True

        with self.remote._clients_lock:
            self.remote._clients += 1
        connected_token = self.remote.token
        try:
            head = hub.head()
            if since > head:
                # The cursor is ahead of this hub: the server restarted while
                # the client was disconnected. Replay the new buffer from the
                # beginning and tell the client it is a fresh instance.
                self._sse(None, "reset", {"last_seq": 0, "restarted": True})
                since = 0
            elif since > 0 and since < hub.oldest() - 1:
                # The client fell behind the ring buffer: tell it to reload.
                self._sse(None, "reset", {"last_seq": head,
                                          "restarted": False})
                since = head

            info = dict(self.remote.backend.server_info())
            info.update({
                "protocol": PROTOCOL_VERSION,
                "last_seq": hub.head(),
                "session": self.remote.backend.current_session(),
            })
            self._sse(None, "hello", info)

            last_ping = time.monotonic()
            while not self.remote._stop.is_set():
                if self.remote.token != connected_token:
                    # The token was rotated: drop already-open streams too.
                    break
                events = hub.wait(since, 1.0)
                if events:
                    for seq, etype, data in events:
                        self.wfile.write(
                            f"id: {seq}\nevent: {etype}\ndata: {data}\n\n"
                            .encode("utf-8"))
                        since = seq
                    self.wfile.flush()
                    last_ping = time.monotonic()
                    continue
                if hub.closed:
                    break
                if time.monotonic() - last_ping >= 15.0:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    last_ping = time.monotonic()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return
        finally:
            with self.remote._clients_lock:
                self.remote._clients -= 1

    def _sse(self, seq, event_type, payload):
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"),
                          default=str)
        prefix = f"id: {seq}\n" if seq is not None else ""
        self.wfile.write(
            f"{prefix}event: {event_type}\ndata: {data}\n\n".encode("utf-8"))
        self.wfile.flush()

    # ─── helpers ────────────────────────────────────────────
    def _authorized(self, path, query):
        header = self.headers.get("Authorization") or ""
        candidate = ""
        if header.lower().startswith("bearer "):
            candidate = header[7:].strip()
        if not candidate:
            candidate = (self.headers.get("X-Elwand-Token") or "").strip()
        if not candidate and path == "/api/v1/events":
            candidate = (query.get("token", [""])[0] or "").strip()
        if self.remote._check_token(candidate):
            return True

        # Only failed attempts are rate-limited; valid clients can poll as
        # often as they need to.
        ip = self.client_address[0] if self.client_address else "?"
        if not self.remote.auth_allowed(ip):
            self._json(429, {"error": "Too many attempts. Try again later."})
            return False
        _dbg(f"unauthorized {self.command} {path} from {ip}")
        self._json(401, {"error": "Unauthorized."})
        return False

    def _body(self):
        raw = getattr(self, "_body_bytes", None)
        if not raw:
            raise ApiError(400, "Empty request body.")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "Invalid JSON body.")
        if not isinstance(data, dict):
            raise ApiError(400, "Expected a JSON object.")
        return data

    def _json(self, status, payload):
        if payload is None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        body = json.dumps(payload, ensure_ascii=False,
                          separators=(",", ":"), default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if status == 401:
            self.send_header("WWW-Authenticate", "Bearer")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


def _as_bool(value):
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")
