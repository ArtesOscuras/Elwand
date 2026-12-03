"""GUI side of the remote API.

``RemoteBackend`` implements the contract in :mod:`src.api.backend` on top of
the running :class:`src.gui.app.App`. Anything that touches tkinter is
marshalled to the main thread with ``App._safe_after`` and awaited with a
timeout, so HTTP request threads never call Tk directly.

This module also holds the small Tailscale helper used by the settings dialog
(no tkinter imports here).
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time

from src import sessions
from src.api.backend import ApiError

_MAX_HISTORY_CHARS = 100_000
_TAILSCALE_MAC = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"


def _version():
    try:
        from importlib.metadata import version
        return version("elwand")
    except Exception:
        return "1.0.0"


def _preview(item, limit=120):
    text = " ".join(str(item.get("text", "")).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


class RemoteBackend:
    """Adapter between the HTTP server and the live application."""

    def __init__(self, app, hub):
        self.app = app
        self.hub = hub

    # ─── marshalling ────────────────────────────────────────
    def _call(self, fn, timeout=15.0):
        """Run ``fn`` on the Tk main thread and return its result."""
        app = self.app
        if getattr(app, "_closing", False):
            raise ApiError(503, "Elwand is closing.")
        box = {}
        done = threading.Event()

        def _run():
            try:
                box["value"] = fn()
            except BaseException as exc:      # noqa: BLE001 - forwarded below
                box["error"] = exc
            finally:
                done.set()

        try:
            app._safe_after(_run)
        except RuntimeError:
            raise ApiError(503, "Elwand is not available.")
        if not done.wait(timeout):
            raise ApiError(503, "Elwand did not respond in time.")
        if "error" in box:
            exc = box["error"]
            if isinstance(exc, ApiError):
                raise exc
            raise ApiError(400, str(exc) or exc.__class__.__name__)
        return box.get("value")

    # ─── metadata / status ──────────────────────────────────
    def server_info(self):
        return {
            "name": "Elwand",
            "version": _version(),
            "platform": sys.platform,
        }

    def current_session(self):
        try:
            return sessions.get_active_id()
        except Exception:
            return None

    def status(self):
        app = self.app
        provider = ""
        model = ""
        try:
            from src.llm import config as llm_config
            cfg = llm_config.load()
            provider = cfg.get("active_provider") or ""
            model = (cfg.get("active_models") or {}).get(provider) or ""
        except Exception:
            pass
        queued = list(getattr(app, "_prompt_queue", []) or [])
        mode = None
        if getattr(app, "_agent_mode", False):
            mode = "agent"
        elif getattr(app, "_consultor_mode", False):
            mode = "consultor"
        pct = getattr(app, "_last_token_pct", None)
        if pct is None:
            # In normal console mode the prompt label is never updated, so
            # compute the percentage on demand for the mobile status.
            try:
                pct = app._get_context_percentage()
            except Exception:
                pct = None
        return {
            "running": bool(getattr(app, "_llm_running", False)),
            "queued": [_preview(item) for item in queued],
            "queued_count": len(queued),
            "context_pct": pct,
            "tokens": getattr(app, "_total_api_tokens", 0) or 0,
            "session": self.current_session(),
            "mode": mode,
            "provider": provider,
            "model": model,
            "last_seq": self.hub.head() if self.hub else 0,
            "compacting": bool(getattr(app, "_remote_compacting", False)),
            "server": self.server_info(),
            "updated": time.time(),
        }

    # ─── sessions ───────────────────────────────────────────
    def sessions(self):
        items = sessions.list_sessions()
        active = sessions.get_active_id()
        out = []
        for item in items:
            out.append({
                "id": item.get("id"),
                "name": item.get("name") or item.get("id"),
                "created": item.get("created") or "",
                "updated": item.get("updated") or "",
                "target": item.get("target") or "",
                "notes": item.get("notes") or "",
                "active": bool(item.get("id") == active),
            })
        return {"sessions": out, "active": active}

    def create_session(self, name):
        name = (name or "").strip()
        sid = self._call(lambda: self.app._remote_create_session(name),
                         timeout=30.0)
        return {"session": self._session_payload(sid), "active": sid}

    def rename_session(self, sid, name):
        name = (name or "").strip()
        if not name:
            raise ApiError(400, "Session name cannot be empty.")
        self._call(lambda: self.app._remote_rename_session(sid, name),
                   timeout=10.0)
        return {"session": self._session_payload(sid), "active":
                self.current_session()}

    def delete_session(self, sid, force=False):
        ok = self._call(lambda: self.app._delete_session(sid, force=bool(force)),
                        timeout=30.0)
        if not ok:
            raise ApiError(
                409,
                "Cannot delete this session (busy, or the active session "
                "requires force).")
        return {"deleted": sid, "active": self.current_session()}

    def activate_session(self, sid):
        ok = self._call(lambda: self.app._switch_to_session(sid), timeout=30.0)
        if not ok:
            raise ApiError(409, "Cannot switch session while Elwand is busy.")
        return {"active": self.current_session(), "sessions":
                self.sessions().get("sessions", [])}

    def _session_payload(self, sid):
        for item in self.sessions().get("sessions", []):
            if item.get("id") == sid:
                return item
        return {"id": sid, "name": sid, "active":
                sid == self.current_session()}

    # ─── skills ─────────────────────────────────────────────
    def skills(self):
        from src.llm import skills as skills_mod
        groups = []
        for label, items in skills_mod.categories():
            groups.append({
                "label": label,
                "skills": [{
                    "key": s["key"],
                    "category": s.get("category") or "",
                    "name": s["name"],
                    "description": s.get("description") or "",
                    "enabled": bool(skills_mod.is_enabled(s)),
                } for s in items],
            })
        return {"categories": groups}

    def set_skill(self, key, enabled):
        from src.llm import skills as skills_mod
        key = (key or "").strip()
        match = None
        for s in skills_mod.discover():
            if s["key"] == key:
                match = s
                break
        if match is None:
            raise ApiError(404, f"Skill not found: {key}")
        skills_mod.set_enabled(key, bool(enabled))
        try:
            self.app._safe_after(self.app._refresh_skills_view)
        except Exception:
            pass
        if self.hub:
            self.hub.publish("skills_changed", {"key": key,
                                                "enabled": bool(enabled)})
        return {"key": key, "enabled": bool(enabled)}

    # ─── history ────────────────────────────────────────────
    def history(self, limit=200):
        from src.llm import session as llm_session
        data = llm_session.load() or {}
        messages = data.get("messages") or []
        notes = ""
        try:
            notes = self.app._turn_notes() or ""
        except Exception:
            notes = ""

        names = {}
        hidden = set()
        out = []
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            role = msg.get("role")
            if role == "system":
                continue
            if role == "user":
                content = msg.get("content") or ""
                if isinstance(content, str) and notes \
                        and content.endswith("\n\n" + notes):
                    content = content[:-(len(notes) + 2)]
                out.append({"role": "user",
                            "content": self._clip(content)})
            elif role == "assistant":
                content = msg.get("content") or ""
                calls = []
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    cid = tc.get("id")
                    name = fn.get("name") or ""
                    if name == "progress_append":
                        # Internal housekeeping, hidden from the console log.
                        if cid:
                            hidden.add(cid)
                        continue
                    if cid:
                        names[cid] = name
                    calls.append({
                        "id": cid or "",
                        "name": name,
                        "arguments": fn.get("arguments") or "{}",
                    })
                item = {"role": "assistant",
                        "content": self._clip(content),
                        "mode": msg.get("_elwand_mode") or "agent"}
                if calls:
                    item["tool_calls"] = calls
                out.append(item)
            elif role == "tool":
                tcid = msg.get("tool_call_id") or ""
                if tcid in hidden:
                    continue
                out.append({
                    "role": "tool",
                    "tool_call_id": tcid,
                    "name": names.get(tcid, ""),
                    "content": self._clip(msg.get("content") or ""),
                })
        if len(out) > limit:
            out = out[-limit:]
        return {
            "messages": out,
            "active_session": self.current_session(),
            "last_seq": self.hub.head() if self.hub else 0,
            "mode": data.get("mode"),
            "updated": data.get("updated"),
        }

    @staticmethod
    def _clip(text):
        text = text if isinstance(text, str) else str(text or "")
        if len(text) <= _MAX_HISTORY_CHARS:
            return text
        return text[:_MAX_HISTORY_CHARS] + "\n\n[output truncated]"

    # ─── chat control ───────────────────────────────────────
    def submit(self, text, mode="agent"):
        text = (text or "").strip()
        mode = (mode or "agent").strip().lower()
        if not text:
            raise ApiError(400, "Missing prompt text.")
        if len(text) > 32_000:
            raise ApiError(413, "Prompt too long.")
        if mode not in ("agent", "consultor"):
            raise ApiError(400, f"Unknown mode: {mode}")
        if getattr(self.app, "_remote_compacting", False):
            raise ApiError(409, "Compaction in progress.")
        busy = bool(getattr(self.app, "_llm_running", False)
                    or getattr(self.app, "_prompt_queue", None))
        self._call(lambda: self.app._remote_prompt(text, mode), timeout=10.0)
        return {"accepted": True, "queued": busy, "mode": mode}

    def compact(self):
        if getattr(self.app, "_llm_running", False):
            raise ApiError(409, "Cannot compact while a turn is running.")
        if getattr(self.app, "_remote_compacting", False):
            raise ApiError(409, "Compaction already in progress.")
        self._call(lambda: self.app._remote_compact(), timeout=10.0)
        return {"accepted": True}

    def stop(self):
        running = bool(getattr(self.app, "_llm_running", False))
        if running:
            self._call(lambda: self.app._stop_llm(), timeout=5.0)
        return {"stopped": running}


def tailscale_info():
    """Best-effort Tailscale discovery for the settings dialog."""
    binary = shutil.which("tailscale")
    if not binary and os.path.isfile(_TAILSCALE_MAC):
        binary = _TAILSCALE_MAC
    if not binary:
        return {"installed": False, "url": "", "dns_name": "", "ips": []}
    try:
        proc = subprocess.run([binary, "status", "--json"],
                              capture_output=True, text=True, timeout=4)
        data = json.loads(proc.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"installed": True, "url": "", "dns_name": "", "ips": []}
    self_info = data.get("Self") or {}
    dns = (self_info.get("DNSName") or "").rstrip(".")
    ips = self_info.get("TailscaleIPs") or []
    return {
        "installed": True,
        "dns_name": dns,
        "ips": ips,
        "url": f"https://{dns}" if dns else "",
    }
