"""Reusable navigation recorder shared by the webrecorder and the agent browser.

``NavigationWriter`` turns CDP ``Network.*`` / ``Page.*`` / ``Security.*``
events into the on-disk navigation layout documented in ``navigations.py``:

    <name>/session.json
    <name>/events.jsonl
    <name>/NNNN_METHOD_path/{request.json,response.json,body.*}
    <name>/websockets/*.jsonl
    <name>/eventsource/*.jsonl

It does not own the CDP connection: the caller feeds events (from its own
reader loop) and provides a ``cdp_call`` for ``Network.getResponseBody`` /
``Network.getRequestPostData``. This lets the webrecorder and the browser tool
share the exact same recording system while each keeps its own socket reader.

A periodic ``flush()`` keeps ``session.json`` valid even if the process is
stopped abruptly.
"""

import base64
import json
import time

from .navigations import (
    EventLog,
    StreamLog,
    merge_session_meta,
    save_request,
    save_session_meta,
    target_dir,
    update_session_count,
)

_FLUSH_INTERVAL = 2.0


class NavigationWriter:
    def __init__(self, name, target, browser="", cdp_call=None, log=None,
                 source="webrecorder", record_inventory=True):
        self.name = name
        self.target = target
        self.browser = browser
        self.tdir = None
        self.index = 0
        self._cdp_call = cdp_call
        self._log_cb = log
        self._source = source
        self._record_inventory = record_inventory
        self._event_log = None
        self._closed = False
        self._last_flush = 0.0
        self.requests = {}
        self.navigations = []
        self.certs = []
        self.security_states = []
        self.dialogs = []
        self.websockets = {}
        self.event_sources = {}

    # ─── lifecycle ───────────────────────────────────────────

    def _log(self, text, color=None):
        if self._log_cb:
            try:
                self._log_cb(text, color)
            except Exception:
                pass

    def start(self):
        self.tdir = target_dir(self.name)
        save_session_meta(self.tdir, self.target, self.browser)
        self._event_log = EventLog(self.tdir)
        return self.tdir

    def handle_event(self, event):
        """Process one CDP event.

        Returns False for ``Fetch.requestPaused`` so the caller (webrecorder
        review mode) can handle the interception after the event is logged.
        """
        if self._closed or not self.tdir:
            return True
        method = event.get("method")
        params = event.get("params", {}) or {}
        req_id = params.get("requestId", "")
        if self._event_log is not None:
            try:
                self._event_log.write(method, params)
            except Exception:
                pass

        if method == "Fetch.requestPaused":
            return False

        if method == "Network.requestWillBeSent":
            redirect = params.get("redirectResponse")
            if redirect and req_id in self.requests:
                r = self.requests[req_id]
                r["status"] = redirect.get("status", 302)
                r["statusText"] = redirect.get("statusText", "")
                r["redirectStatus"] = r["status"]
                r["respHeaders"] = dict(redirect.get("headers", {}))
                r["mimeType"] = redirect.get("mimeType", "")
                r["protocol"] = redirect.get("protocol", "")
                r["securityDetails"] = redirect.get("securityDetails", {})
                self._collect_response_cookies(r)
                self._remember_cert(redirect.get("securityDetails"))
                chain = r.setdefault("redirectChain", [])
                chain.append({
                    "url": r["url"],
                    "status": r["status"],
                    "location": (r["respHeaders"].get("location")
                                 or r["respHeaders"].get("Location", "")),
                })
                self._save_request_record(
                    r, {"skipped": "redirect"}, None, log_status="redirect")
                self.requests.pop(req_id, None)

            req = params.get("request", {})
            self.requests[req_id] = {
                "url": req.get("url", ""),
                "method": req.get("method", "GET"),
                "headers": dict(req.get("headers", {})),
                "reqHeadersExtra": {},
                "associatedCookies": [],
                "postData": req.get("postData", ""),
                "hasPostData": params.get("hasPostData",
                                          bool(req.get("postData"))),
                "cookies": [],
                "resourceType": params.get("type", ""),
                "frameId": params.get("frameId", ""),
                "loaderId": params.get("loaderId", ""),
                "documentURL": params.get("documentURL", ""),
                "initiator": params.get("initiator", {}),
                "priority": params.get("priority", ""),
                "isSameSite": params.get("isSameSite"),
                "timestamp": params.get("timestamp"),
                "wallTime": params.get("wallTime"),
                "respHeaders": {},
                "respCookies": [],
                "status": 0,
                "statusText": "",
                "mimeType": "",
                "charset": "",
                "protocol": "",
                "remoteIPAddress": "",
                "remotePort": None,
                "connectionId": None,
                "fromDiskCache": False,
                "fromServiceWorker": False,
                "fromPrefetchCache": False,
                "encodedDataLength": 0,
                "timing": {},
                "securityDetails": {},
                "blockedReason": "",
                "corsErrorStatus": {},
                "redirectStatus": 0,
                "redirectChain": [],
                "error": "",
            }
            self._save_url_to_inventory(self.requests[req_id]["url"])

        elif method == "Network.requestWillBeSentExtraInfo":
            if req_id in self.requests:
                r = self.requests[req_id]
                headers = dict(params.get("headers", {}))
                r["reqHeadersExtra"] = headers
                r["associatedCookies"] = params.get("associatedCookies", [])
                cookie_header = (headers.get("Cookie")
                                 or headers.get("cookie") or "")
                if cookie_header:
                    r["cookies"] = self._parse_cookies(cookie_header)

        elif method == "Network.responseReceived":
            if req_id in self.requests:
                r = self.requests[req_id]
                resp = params.get("response", {})
                r["status"] = resp.get("status", 0)
                r["statusText"] = resp.get("statusText", "")
                r["respHeaders"] = dict(resp.get("headers", {}))
                r["mimeType"] = resp.get("mimeType", "")
                r["charset"] = resp.get("charset", "")
                r["protocol"] = resp.get("protocol", "")
                r["remoteIPAddress"] = resp.get("remoteIPAddress", "")
                r["remotePort"] = resp.get("remotePort")
                r["connectionId"] = resp.get("connectionId")
                r["fromDiskCache"] = resp.get("fromDiskCache", False)
                r["fromServiceWorker"] = resp.get("fromServiceWorker", False)
                r["fromPrefetchCache"] = resp.get("fromPrefetchCache", False)
                r["timing"] = resp.get("timing") or {}
                sec = resp.get("securityDetails") or {}
                r["securityDetails"] = sec
                if sec:
                    self._remember_cert(sec)

        elif method == "Network.responseReceivedExtraInfo":
            if req_id in self.requests:
                r = self.requests[req_id]
                headers = dict(params.get("headers", {}))
                code = params.get("statusCode")
                if code:
                    r["status"] = code
                r["respHeaders"].update(headers)
                self._collect_response_cookies(r)

        elif method == "Network.loadingFinished":
            if req_id in self.requests:
                r = self.requests[req_id]
                r["encodedDataLength"] = params.get("encodedDataLength", 0)
                body = None
                body_meta = {"mimeType": r.get("mimeType", "")}
                redirect_status = r.get("redirectStatus", 0)
                if redirect_status in (301, 302, 303, 307, 308):
                    body_meta["skipped"] = "redirect"
                elif r.get("method", "").upper() == "HEAD":
                    body_meta["skipped"] = "HEAD request"
                else:
                    try:
                        result = self._cdp("Network.getResponseBody",
                                           {"requestId": req_id})
                        if result is not None:
                            body_raw = result.get("body", "")
                            if result.get("base64Encoded"):
                                body = base64.b64decode(body_raw)
                                body_meta["base64"] = True
                                body_meta["encoding"] = "base64"
                            else:
                                body = body_raw.encode(errors="replace")
                                body_meta["encoding"] = "utf-8"
                            body_meta["fetched"] = True
                        else:
                            body_meta["fetched"] = False
                            body_meta["error"] = "empty getResponseBody result"
                    except Exception as e:
                        body_meta["fetched"] = False
                        body_meta["error"] = str(e)[:300]

                if self._should_fetch_body(r["method"]) and not r.get("postData"):
                    self._try_fetch_post_data(r, req_id, "loadingFinished")

                self._save_request_record(r, body_meta, body)
                self.requests.pop(req_id, None)

        elif method == "Network.loadingFailed":
            if req_id in self.requests:
                r = self.requests[req_id]
                r["status"] = 0
                r["error"] = params.get("errorText", "unknown")
                r["blockedReason"] = params.get("blockedReason", "")
                r["corsErrorStatus"] = params.get("corsErrorStatus", {})
                self._save_request_record(r, {"skipped": "request failed"},
                                          None, log_status="FAIL")
                self.requests.pop(req_id, None)

        elif method == "Network.requestServedFromCache":
            if req_id in self.requests:
                self.requests[req_id]["fromDiskCache"] = True

        elif method == "Page.frameNavigated":
            frame = params.get("frame", {})
            nav_url = frame.get("url", "")
            if nav_url and nav_url != "about:blank":
                self.navigations.append({
                    "url": nav_url,
                    "time": time.time(),
                    "frameId": frame.get("id", ""),
                    "parentId": frame.get("parentId", ""),
                    "loaderId": frame.get("loaderId", ""),
                    "type": frame.get("type", ""),
                    "name": frame.get("name", ""),
                    "securityOrigin": frame.get("securityOrigin", ""),
                    "mimeType": frame.get("mimeType", ""),
                })
                merge_session_meta(self.tdir, navigations=self.navigations)

        elif method == "Page.javascriptDialogOpening":
            self.dialogs.append({
                "type": params.get("type", ""),
                "message": params.get("message", ""),
                "defaultPrompt": params.get("defaultPrompt", ""),
                "url": params.get("url", ""),
                "time": time.time(),
            })
            merge_session_meta(self.tdir, dialogs=self.dialogs)

        elif method == "Security.securityStateChanged":
            self.security_states.append({
                "securityState": params.get("securityState", ""),
                "scheme": params.get("scheme", ""),
                "explanations": params.get("explanations", []),
                "summary": params.get("summary", ""),
            })
            merge_session_meta(self.tdir, security_states=self.security_states)

        elif method == "Security.certificateError":
            self.certs.append({
                "eventId": params.get("eventId"),
                "errorType": params.get("errorType", ""),
                "requestURL": params.get("requestURL", ""),
            })

        elif method == "Network.webSocketCreated":
            log = StreamLog(self.tdir, "websockets", req_id)
            log.write(event="created", url=params.get("url", ""),
                      initiator=params.get("initiator", {}))
            self.websockets[req_id] = {
                "id": req_id,
                "url": params.get("url", ""),
                "file": "websockets/" + log.name + ".jsonl",
                "frames": 0,
                "log": log,
            }

        elif method == "Network.webSocketWillSendHandshakeRequest":
            rec = self.websockets.get(req_id)
            if rec:
                rec["log"].write(
                    event="handshake_request",
                    headers=params.get("request", {}).get("headers", {}))

        elif method == "Network.webSocketHandshakeResponseReceived":
            rec = self.websockets.get(req_id)
            if rec:
                resp = params.get("response", {})
                rec["status"] = resp.get("status")
                rec["log"].write(event="handshake_response",
                                 status=resp.get("status"),
                                 statusText=resp.get("statusText", ""),
                                 headers=resp.get("headers", {}))

        elif method in ("Network.webSocketFrameSent",
                        "Network.webSocketFrameReceived"):
            rec = self.websockets.get(req_id)
            if rec:
                fr = params.get("response", {})
                rec["frames"] += 1
                rec["log"].write(
                    event="frame",
                    direction=("sent" if method.endswith("Sent")
                               else "received"),
                    opcode=fr.get("opcode"),
                    mask=fr.get("mask", False),
                    payload=fr.get("payloadData", ""))

        elif method == "Network.webSocketFrameError":
            rec = self.websockets.get(req_id)
            if rec:
                rec["log"].write(event="error",
                                 error=params.get("errorMessage", ""))

        elif method == "Network.webSocketClosed":
            rec = self.websockets.get(req_id)
            if rec:
                rec["log"].write(event="closed")

        elif method == "Network.eventSourceMessageReceived":
            rec = self.event_sources.get(req_id)
            if rec is None:
                log = StreamLog(self.tdir, "eventsource", req_id)
                rec = {"id": req_id,
                       "file": "eventsource/" + log.name + ".jsonl",
                       "messages": 0,
                       "log": log}
                self.event_sources[req_id] = rec
            rec["messages"] += 1
            rec["log"].write(event="message",
                             eventName=params.get("eventName", ""),
                             eventId=params.get("eventId", ""),
                             data=params.get("data", ""))

        self._maybe_flush()
        return True

    def _maybe_flush(self):
        now = time.time()
        if now - self._last_flush < _FLUSH_INTERVAL:
            return
        self._last_flush = now
        self.flush()

    # ─── persistence ─────────────────────────────────────────

    def flush(self):
        if not self.tdir or self._closed:
            return
        try:
            update_session_count(self.tdir, self.index)
            merge_session_meta(
                self.tdir,
                navigations=self.navigations,
                certificates=self.certs,
                security_states=self.security_states,
                dialogs=self.dialogs,
                websockets=[{k: v for k, v in rec.items() if k != "log"}
                            for rec in self.websockets.values()],
                eventsource=[{k: v for k, v in rec.items() if k != "log"}
                             for rec in self.event_sources.values()],
                request_count=self.index,
            )
        except Exception:
            pass

    def finalize(self, stop_requested=True):
        if self._closed or not self.tdir:
            return
        for _rid, r in list(self.requests.items()):
            self._save_request_record(
                r, {"skipped": "incomplete (no loadingFinished)"}, None)
        self.requests.clear()
        if self._event_log is not None:
            try:
                self._event_log.close()
            except Exception:
                pass
            self._event_log = None
        for rec in list(self.websockets.values()):
            try:
                rec["log"].close()
            except Exception:
                pass
        for rec in list(self.event_sources.values()):
            try:
                rec["log"].close()
            except Exception:
                pass
        self.flush()
        self._closed = True
        if stop_requested:
            self._log(f"\nRecording complete. {self.index} requests saved to "
                      f"{self.tdir}\n", "success")
        else:
            self._log(f"\nBrowser closed — recording stopped. {self.index} "
                      f"requests saved to {self.tdir}\n", "warning")

    # ─── helpers ─────────────────────────────────────────────

    def _cdp(self, method, params=None):
        if not self._cdp_call:
            return None
        return self._cdp_call(method, params)

    def _save_request_record(self, r, body_meta, body, log_status=None):
        self.index += 1
        save_request(self.tdir, self.index, self._req_payload(r),
                     self._resp_payload(r, body_meta), body)
        update_session_count(self.tdir, self.index)
        self._save_url_to_inventory(r["url"])
        status = log_status if log_status is not None else r.get("status", "?")
        color = "error" if status == "FAIL" else (
            "info" if status == "redirect" else "success")
        self._log(f"  [{status}] {r['method']} {self._short_url(r['url'])}\n",
                  color)

    @staticmethod
    def _short_url(url):
        if len(url) > 80:
            return url[:80] + "..."
        return url

    @staticmethod
    def _should_fetch_body(method):
        return method in ("POST", "PUT", "PATCH")

    def _try_fetch_post_data(self, r, rid, stage):
        if not self._should_fetch_body(r.get("method", "")):
            return
        if r.get("postData"):
            return
        try:
            result = self._cdp("Network.getRequestPostData",
                               {"requestId": rid})
            if result and result.get("postData"):
                r["postData"] = result.get("postData", "")
        except Exception:
            pass

    @staticmethod
    def _parse_cookies(text):
        if not text:
            return []
        result = []
        for part in text.split(";"):
            part = part.strip()
            if "=" in part:
                key, val = part.split("=", 1)
                result.append({"name": key.strip(), "value": val.strip()})
        return result

    @staticmethod
    def _parse_set_cookie(values):
        if not values:
            return []
        if isinstance(values, str):
            values = values.splitlines() or [values]
        result = []
        for raw in values:
            parts = [p.strip() for p in str(raw).split(";") if p.strip()]
            if not parts or "=" not in parts[0]:
                continue
            name, value = parts[0].split("=", 1)
            cookie = {"name": name.strip(), "value": value.strip()}
            for attr in parts[1:]:
                if "=" in attr:
                    k, v = attr.split("=", 1)
                    cookie[k.strip().lower()] = v.strip()
                else:
                    cookie[attr.strip().lower()] = True
            result.append(cookie)
        return result

    def _collect_response_cookies(self, r):
        headers = r.get("respHeaders") or {}
        values = []
        for k, v in headers.items():
            if str(k).lower() == "set-cookie":
                if isinstance(v, (list, tuple)):
                    values.extend(v)
                else:
                    values.append(v)
        if values:
            parsed = self._parse_set_cookie(values)
            if parsed:
                r["respCookies"] = parsed

    def _remember_cert(self, sec):
        if not sec:
            return
        entry = {
            "subject": sec.get("subjectName", ""),
            "issuer": sec.get("issuer", ""),
            "validFrom": sec.get("validFrom", 0),
            "validTo": sec.get("validTo", 0),
            "protocol": sec.get("protocol", ""),
            "sanList": sec.get("sanList", []),
            "certificateId": sec.get("certificateId", ""),
            "cipher": sec.get("cipher", ""),
            "keyExchange": sec.get("keyExchange", ""),
            "keyExchangeGroup": sec.get("keyExchangeGroup", ""),
            "serverSignatureAlgorithm": sec.get("serverSignatureAlgorithm"),
            "certificateTransparencyCompliance": sec.get(
                "certificateTransparencyCompliance", ""),
            "signedCertificateTimestampList": sec.get(
                "signedCertificateTimestampList", []),
        }
        if not (entry["certificateId"] or entry["subject"]):
            return
        for c in self.certs:
            if entry["certificateId"] and \
                    c.get("certificateId") == entry["certificateId"]:
                return
            if entry["subject"] and c.get("subject") == entry["subject"]:
                return
        self.certs.append(entry)

    @staticmethod
    def _req_payload(r):
        return {
            "url": r.get("url", ""),
            "method": r.get("method", "GET"),
            "resourceType": r.get("resourceType", ""),
            "headers": r.get("headers", {}),
            "headers_extra": r.get("reqHeadersExtra", {}),
            "cookies": r.get("cookies", []),
            "associated_cookies": r.get("associatedCookies", []),
            "postData": r.get("postData", ""),
            "hasPostData": r.get("hasPostData", bool(r.get("postData"))),
            "frameId": r.get("frameId", ""),
            "loaderId": r.get("loaderId", ""),
            "documentURL": r.get("documentURL", ""),
            "initiator": r.get("initiator", {}),
            "priority": r.get("priority", ""),
            "isSameSite": r.get("isSameSite"),
            "timestamp": r.get("timestamp"),
            "wallTime": r.get("wallTime"),
            "redirectChain": r.get("redirectChain", []),
            "error": r.get("error", ""),
        }

    @staticmethod
    def _resp_payload(r, body_meta=None):
        payload = {
            "status": r.get("status", 0),
            "statusText": r.get("statusText", ""),
            "protocol": r.get("protocol", ""),
            "mimeType": r.get("mimeType", ""),
            "charset": r.get("charset", ""),
            "headers": r.get("respHeaders", {}),
            "cookies": r.get("respCookies", []),
            "remoteIPAddress": r.get("remoteIPAddress", ""),
            "remotePort": r.get("remotePort"),
            "connectionId": r.get("connectionId"),
            "fromDiskCache": r.get("fromDiskCache", False),
            "fromServiceWorker": r.get("fromServiceWorker", False),
            "fromPrefetchCache": r.get("fromPrefetchCache", False),
            "encodedDataLength": r.get("encodedDataLength", 0),
            "timing": r.get("timing", {}),
            "securityDetails": r.get("securityDetails", {}),
            "blockedReason": r.get("blockedReason", ""),
            "corsErrorStatus": r.get("corsErrorStatus", {}),
            "error": r.get("error", ""),
        }
        if body_meta is not None:
            payload["body"] = body_meta
        return payload

    def _save_url_to_inventory(self, url):
        if not self._record_inventory:
            return
        try:
            from urllib.parse import urlparse
            from src.machines import store, machine_db, domain_db, surface
            parsed = urlparse(url)
            host = parsed.hostname
            path = parsed.path or "/"
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            if not host:
                return
            if surface.record_url(url, source=self._source):
                return
            import re
            if re.match(r"^\d+\.\d+\.\d+\.\d+$", host):
                machine = store.get(host)
                if machine:
                    machine_db.save_directory(machine.id, path, port,
                                              parsed.scheme)
            elif domain_db.exists(host):
                domain_db.save_directory(host, path, port, parsed.scheme)
        except Exception:
            pass
