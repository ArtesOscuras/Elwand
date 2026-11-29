import base64
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.request
from urllib.parse import urlparse

from src.tools.scanner.identifier import _dbg
from src.machines import store
from src.machines import machine_db
from src.machines import domain_db
from .browsers import find_browsers, BrowserSelector
from .cdp import CDPClient
from .navigations import (
    EventLog, StreamLog, merge_session_meta, save_request, save_session_meta,
    target_dir, update_session_count)

from src.elwand_paths import chrome_profile_dir as _chrome_profile_dir
from src import process_registry

DEBUG_PORT = 9222
USER_DATA_DIR = str(_chrome_profile_dir())


class Recorder:
    def __init__(self, target, browser_path, on_log=None, navigation_name=None, scope=None,
                 review_mode=False, on_review_request=None):
        self._target = target
        self._browser_path = browser_path
        self._on_log = on_log
        self._navigation_name = navigation_name or target
        self._scope = scope
        self._review_mode = review_mode
        self._on_review_request = on_review_request
        self._browser_proc = None
        self._cdp = None
        self._stop_flag = threading.Event()
        self._thread = None

    def start(self):
        pid = process_registry.register(
            "Webrecorder", detail=self._target)

        def _wrap():
            try:
                self._run()
            finally:
                process_registry.finish(pid)

        self._thread = threading.Thread(target=_wrap, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_flag.set()

    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    def _log(self, text, color=None):
        if self._on_log:
            self._on_log(text, color)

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
            result = self._cdp.call("Network.getRequestPostData", {"requestId": rid})
            if result and result.get("postData"):
                r["postData"] = result.get("postData", "")
                _dbg(f"[webrecorder] postData fetched [{stage}] rid={rid} method={r['method']} len={len(r['postData'])}")
            else:
                _dbg(f"[webrecorder] postData empty [{stage}] rid={rid} method={r['method']} url={r.get('url','')[:80]}")
        except Exception as e:
            _dbg(f"[webrecorder] postData error [{stage}] rid={rid}: {e}")

    def _run(self):
        url = self._target if "://" in self._target else f"http://{self._target}"
        tdir = target_dir(self._navigation_name)
        _dbg(f"[webrecorder] target={self._target} navigation={self._navigation_name} browser={self._browser_path}")

        self._log(f"\nStarting webrecorder: {self._target}\n", "info")

        event_log = None
        websockets = {}
        event_sources = {}

        try:
            import urllib.request
            try:
                old = urllib.request.urlopen(f"http://127.0.0.1:{DEBUG_PORT}/json/version", timeout=1)
                old.close()
                self._log(f"Port {DEBUG_PORT} busy, killing previous instance...\n", "warning")
                subprocess.run(["pkill", "-f", f"remote-debugging-port={DEBUG_PORT}"],
                               timeout=5, capture_output=True)
            except Exception:
                pass

            self._browser_proc = subprocess.Popen([
                self._browser_path,
                f"--remote-debugging-port={DEBUG_PORT}",
                "--remote-allow-origins=*",
                f"--user-data-dir={USER_DATA_DIR}",
                "--new-window", "about:blank",
                "--no-first-run", "--no-default-browser-check",
                "--disable-session-crashed-bubble",
                "--disable-restore-session-state",
                "--disable-features=WelcomePage,ChromeWhatsNewUI",
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            time.sleep(2)

            cdp_url = self._get_cdp_url()
            _dbg(f"[webrecorder] cdp_url={cdp_url}")
            if not cdp_url:
                self._log(f"Could not connect to browser CDP on port {DEBUG_PORT}\n", "error")
                return

            self._cdp = CDPClient(cdp_url)

            meta = save_session_meta(tdir, self._navigation_name, os.path.basename(self._browser_path))
            self._log(f"Recording to {tdir}\n")
            self._log(f"Browser active — navigate freely. Use 'webrecorder stop' when done.\n")

            requests = {}
            index = 0
            navigations = []
            certs = []
            security_states = []
            dialogs = []
            event_log = EventLog(tdir)

            cdp_commands = [
                ("Network.enable", {"maxTotalBufferSize": 200000000,
                                     "maxResourceBufferSize": 100000000,
                                     "maxPostDataSize": 1048576}),
                ("Network.setCacheDisabled", {"cacheDisabled": True}),
                ("Page.enable", {}),
                ("Security.enable", {}),
                ("Network.setBypassServiceWorker", {"bypass": True}),
            ]
            for cmd, cmd_params in cdp_commands:
                self._cdp.send(cmd, cmd_params)

            if self._review_mode:
                _dbg("[review] sending Fetch.enable (Document/XHR/Fetch, both stages)")
                self._cdp.send("Fetch.enable", {
                    "patterns": [
                        {"urlPattern": "*", "requestStage": "Request", "resourceType": "Document"},
                        {"urlPattern": "*", "requestStage": "Request", "resourceType": "XHR"},
                        {"urlPattern": "*", "requestStage": "Request", "resourceType": "Fetch"},
                        {"urlPattern": "*", "requestStage": "Response", "resourceType": "Document"},
                        {"urlPattern": "*", "requestStage": "Response", "resourceType": "XHR"},
                        {"urlPattern": "*", "requestStage": "Response", "resourceType": "Fetch"},
                    ],
                })
                self._log("Review mode enabled (Document, XHR, Fetch)\n", "info")

            self._cdp.send("Page.navigate", {"url": url})

            for event in self._cdp.events():
                if self._stop_flag.is_set():
                    break

                method = event.get("method")
                params = event.get("params", {})
                req_id = params.get("requestId", "")
                event_log.write(method, params)

                if method == "Network.requestWillBeSent":
                    redirect = params.get("redirectResponse")
                    if redirect and req_id in requests:
                        r = requests[req_id]
                        r["status"] = redirect.get("status", 302)
                        r["statusText"] = redirect.get("statusText", "")
                        r["redirectStatus"] = r["status"]
                        r["respHeaders"] = dict(redirect.get("headers", {}))
                        r["mimeType"] = redirect.get("mimeType", "")
                        r["protocol"] = redirect.get("protocol", "")
                        r["securityDetails"] = redirect.get("securityDetails", {})
                        self._collect_response_cookies(r)
                        self._remember_cert(certs, redirect.get("securityDetails"))
                        chain = r.setdefault("redirectChain", [])
                        chain.append({
                            "url": r["url"],
                            "status": r["status"],
                            "location": (r["respHeaders"].get("location")
                                         or r["respHeaders"].get("Location", "")),
                        })
                        index += 1
                        save_request(tdir, index, self._req_payload(r),
                                     self._resp_payload(r, {"skipped": "redirect"}),
                                     None)
                        self._log(f"  [{r['status']}] {r['method']} {self._short_url(r['url'])} (redirect)\n", "info")
                        update_session_count(tdir, index)
                        self._save_url_to_inventory(r["url"])
                        _dbg(f"[webrecorder] redirect saved [{r['method']}] {r['url'][:80]} status={r['status']}")
                        requests.pop(req_id, None)

                    req = params.get("request", {})
                    requests[req_id] = {
                        "url": req.get("url", ""),
                        "method": req.get("method", "GET"),
                        "headers": dict(req.get("headers", {})),
                        "reqHeadersExtra": {},
                        "associatedCookies": [],
                        "postData": req.get("postData", ""),
                        "hasPostData": params.get("hasPostData", bool(req.get("postData"))),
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
                    self._save_url_to_inventory(requests[req_id]["url"])

                elif method == "Network.requestWillBeSentExtraInfo":
                    if req_id in requests:
                        r = requests[req_id]
                        headers = dict(params.get("headers", {}))
                        r["reqHeadersExtra"] = headers
                        r["associatedCookies"] = params.get("associatedCookies", [])
                        cookie_header = headers.get("Cookie") or headers.get("cookie") or ""
                        if cookie_header:
                            r["cookies"] = self._parse_cookies(cookie_header)

                elif method == "Network.responseReceived":
                    if req_id in requests:
                        r = requests[req_id]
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
                            _dbg(f"[webrecorder] securityDetails for {r['url']}: "
                                 f"{json.dumps(sec, default=str)[:500]}")
                            self._remember_cert(certs, sec)

                elif method == "Network.responseReceivedExtraInfo":
                    if req_id in requests:
                        r = requests[req_id]
                        headers = dict(params.get("headers", {}))
                        code = params.get("statusCode")
                        if code:
                            r["status"] = code
                        r["respHeaders"].update(headers)
                        self._collect_response_cookies(r)

                elif method == "Network.loadingFinished":
                    if req_id in requests:
                        r = requests[req_id]
                        r["encodedDataLength"] = params.get("encodedDataLength", 0)
                        redirect_status = r.get("redirectStatus", 0)
                        body = None
                        body_meta = {"mimeType": r.get("mimeType", "")}
                        if redirect_status in (301, 302, 303, 307, 308):
                            body_meta["skipped"] = "redirect"
                        elif r.get("method", "").upper() == "HEAD":
                            body_meta["skipped"] = "HEAD request"
                        else:
                            try:
                                result = self._cdp.call("Network.getResponseBody",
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

                        index += 1
                        save_request(tdir, index, self._req_payload(r),
                                     self._resp_payload(r, body_meta), body)

                        self._log(f"  [{r.get('status', '?')}] {r['method']} {self._short_url(r['url'])}\n", "success")
                        update_session_count(tdir, index)
                        self._save_url_to_inventory(r["url"])
                        requests.pop(req_id, None)

                elif method == "Network.loadingFailed":
                    if req_id in requests:
                        r = requests[req_id]
                        r["status"] = 0
                        r["error"] = params.get("errorText", "unknown")
                        r["blockedReason"] = params.get("blockedReason", "")
                        r["corsErrorStatus"] = params.get("corsErrorStatus", {})
                        index += 1
                        save_request(tdir, index, self._req_payload(r),
                                     self._resp_payload(r, {"skipped": "request failed"}),
                                     None)
                        self._log(f"  [FAIL] {r['method']} {self._short_url(r['url'])} — {r['error']}\n", "error")
                        update_session_count(tdir, index)
                        self._save_url_to_inventory(r["url"])
                        requests.pop(req_id, None)

                elif method == "Network.requestServedFromCache":
                    # loadingFinished still arrives for cached resources and
                    # saves the record; just flag where it came from.
                    if req_id in requests:
                        requests[req_id]["fromDiskCache"] = True

                elif method == "Page.frameNavigated":
                    frame = params.get("frame", {})
                    nav_url = frame.get("url", "")
                    if nav_url and nav_url != "about:blank":
                        navigations.append({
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
                        merge_session_meta(tdir, navigations=navigations)

                elif method == "Page.javascriptDialogOpening":
                    dialogs.append({
                        "type": params.get("type", ""),
                        "message": params.get("message", ""),
                        "defaultPrompt": params.get("defaultPrompt", ""),
                        "url": params.get("url", ""),
                        "time": time.time(),
                    })
                    merge_session_meta(tdir, dialogs=dialogs)

                elif method == "Security.securityStateChanged":
                    security_states.append({
                        "securityState": params.get("securityState", ""),
                        "scheme": params.get("scheme", ""),
                        "explanations": params.get("explanations", []),
                        "summary": params.get("summary", ""),
                    })
                    merge_session_meta(tdir, security_states=security_states)

                elif method == "Security.certificateError":
                    cert_info = {
                        "eventId": params.get("eventId"),
                        "errorType": params.get("errorType", ""),
                        "requestURL": params.get("requestURL", ""),
                    }
                    certs.append(cert_info)

                elif method == "Network.webSocketCreated":
                    log = StreamLog(tdir, "websockets", req_id)
                    log.write(event="created", url=params.get("url", ""),
                              initiator=params.get("initiator", {}))
                    websockets[req_id] = {
                        "id": req_id,
                        "url": params.get("url", ""),
                        "file": "websockets/" + log.name + ".jsonl",
                        "frames": 0,
                        "log": log,
                    }

                elif method == "Network.webSocketWillSendHandshakeRequest":
                    rec = websockets.get(req_id)
                    if rec:
                        rec["log"].write(
                            event="handshake_request",
                            headers=params.get("request", {}).get("headers", {}))

                elif method == "Network.webSocketHandshakeResponseReceived":
                    rec = websockets.get(req_id)
                    if rec:
                        resp = params.get("response", {})
                        rec["status"] = resp.get("status")
                        rec["log"].write(event="handshake_response",
                                         status=resp.get("status"),
                                         statusText=resp.get("statusText", ""),
                                         headers=resp.get("headers", {}))

                elif method in ("Network.webSocketFrameSent",
                                "Network.webSocketFrameReceived"):
                    rec = websockets.get(req_id)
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
                    rec = websockets.get(req_id)
                    if rec:
                        rec["log"].write(event="error",
                                         error=params.get("errorMessage", ""))

                elif method == "Network.webSocketClosed":
                    rec = websockets.get(req_id)
                    if rec:
                        rec["log"].write(event="closed")

                elif method == "Network.eventSourceMessageReceived":
                    rec = event_sources.get(req_id)
                    if rec is None:
                        log = StreamLog(tdir, "eventsource", req_id)
                        rec = {"id": req_id,
                               "file": "eventsource/" + log.name + ".jsonl",
                               "messages": 0,
                               "log": log}
                        event_sources[req_id] = rec
                    rec["messages"] += 1
                    rec["log"].write(event="message",
                                     eventName=params.get("eventName", ""),
                                     eventId=params.get("eventId", ""),
                                     data=params.get("data", ""))

                elif method == "Fetch.requestPaused":
                    _dbg(f"[review] requestPaused: url={params.get('request',{}).get('url','')[:60]} stage={'Response' if 'responseStatusCode' in params else 'Request'} resourceType={params.get('resourceType','')}")
                    if self._on_review_request:
                        req = params.get("request", {})
                        iid = params.get("requestId", "")
                        frame_id = params.get("frameId", "")
                        req_url = req.get("url", "")
                        req_method = req.get("method", "GET")
                        req_headers = dict(req.get("headers", {}))
                        req_body = req.get("postData", "")
                        res_type = params.get("resourceType", "")
                        net_id = params.get("networkId", "")
                        stage = "Response" if "responseStatusCode" in params else "Request"
                        resp_status = params.get("responseStatusCode")
                        resp_status_text = params.get("responseStatusText", "")
                        resp_headers_list = params.get("responseHeaders", [])
                        resp_headers = {h["name"]: h["value"] for h in resp_headers_list} if resp_headers_list else {}
                        resp_body = ""
                        resp_body_raw = None
                        resp_was_base64 = False
                        if stage == "Response":
                            try:
                                result = self._cdp.call("Fetch.getResponseBody", {"requestId": iid})
                                if result:
                                    raw = result.get("body", "")
                                    resp_was_base64 = result.get("base64Encoded", False)
                                    resp_body_raw = raw
                                    if resp_was_base64:
                                        resp_body = base64.b64decode(raw).decode(errors="replace")
                                    else:
                                        resp_body = raw
                            except Exception as e:
                                _dbg(f"[review] getResponseBody error: {e}")
                        send_it = threading.Event()
                        _s = stage
                        _rt = res_type
                        _fid = frame_id
                        _tdir = tdir
                        _resp_status = resp_status
                        _resp_text = resp_status_text
                        _resp_headers = resp_headers
                        _resp_body_orig = resp_body
                        _resp_body_raw = resp_body_raw
                        _resp_was_base64 = resp_was_base64

                        def on_send(url=None, method=None, headers=None, body=None):
                            try:
                                if _s == "Response":
                                    if body is None:
                                        self._cdp.send("Fetch.continueRequest", {"requestId": iid})
                                    elif _rt == "Document":
                                        self._cdp.send("Fetch.continueRequest", {"requestId": iid})
                                        _dbg(f"[review] Document modified, setDocumentContent len={len(body)}")
                                        time.sleep(0.1)
                                        self._cdp.send("Page.setDocumentContent", {"frameId": _fid, "html": body})
                                    else:
                                        body_bytes = body.encode("utf-8")
                                        body_enc = base64.b64encode(body_bytes).decode()
                                        f_params = {"requestId": iid,
                                                     "responseCode": _resp_status or 200,
                                                     "responsePhrase": _resp_text or "OK",
                                                     "body": body_enc}
                                        merged = dict(_resp_headers or {})
                                        if headers:
                                            merged.update(headers)
                                        clean = {}
                                        for k, v in merged.items():
                                            kl = k.lower()
                                            if kl not in ("content-encoding", "transfer-encoding"):
                                                clean[k] = v
                                        clean["Content-Length"] = str(len(body_bytes))
                                        f_params["responseHeaders"] = [{"name": k, "value": v} for k, v in clean.items()]
                                        _dbg(f"[review] fulfill: {len(clean)} headers, Content-Length={clean['Content-Length']}")
                                        self._cdp.send("Fetch.fulfillRequest", f_params)
                                        time.sleep(0.2)
                                        _dbg(f"[review] fulfill: {len(clean)} headers={list(clean.keys())}, body_len={len(body_enc)}")
                                        try:
                                            with open(os.path.join(_tdir, "body_original.txt"), "w", encoding="utf-8") as f:
                                                f.write(_resp_body_orig or "")
                                            with open(os.path.join(_tdir, "body_modified.txt"), "w", encoding="utf-8") as f:
                                                f.write(body)
                                        except Exception:
                                            pass
                                else:
                                    cr_params = {"requestId": iid}
                                    if url is not None:
                                        cr_params["url"] = url
                                    if method is not None:
                                        cr_params["method"] = method
                                    if headers:
                                        cr_params["headers"] = [{"name": k, "value": v} for k, v in headers.items()]
                                    if body is not None:
                                        cr_params["postData"] = body
                                    self._cdp.send("Fetch.continueRequest", cr_params)
                            except Exception as e:
                                _dbg(f"[review] on_send error: {e}")
                                pass
                            send_it.set()

                        _dbg(f"[review] calling on_review_request")
                        self._on_review_request(req_url, req_method, req_headers,
                                                req_body, res_type, net_id, stage, on_send,
                                                resp_status, resp_status_text, resp_headers,
                                                resp_body)
                        _dbg(f"[review] back from on_review_request")
                        send_it.wait()
                        _dbg(f"[review] send_it done")

            # Anything still in flight when the recording stops: persist it
            # (without a body) so the navigation is not silently lost.
            for _rid, r in list(requests.items()):
                index += 1
                save_request(tdir, index, self._req_payload(r),
                             self._resp_payload(
                                 r, {"skipped": "incomplete (no loadingFinished)"}),
                             None)
                update_session_count(tdir, index)
            requests.clear()

            if event_log is not None:
                event_log.close()
                event_log = None
            for rec in list(websockets.values()):
                rec["log"].close()
            for rec in list(event_sources.values()):
                rec["log"].close()
            update_session_count(tdir, index)
            merge_session_meta(
                tdir,
                navigations=navigations,
                certificates=certs,
                security_states=security_states,
                dialogs=dialogs,
                websockets=[{k: v for k, v in rec.items() if k != "log"}
                            for rec in websockets.values()],
                eventsource=[{k: v for k, v in rec.items() if k != "log"}
                             for rec in event_sources.values()],
                request_count=index,
            )
            if not self._stop_flag.is_set():
                self._log(f"\nBrowser closed — recording stopped. {index} requests saved to {tdir}\n", "warning")
            else:
                self._log(f"\nRecording complete. {index} requests saved to {tdir}\n", "success")

        except Exception as e:
            _dbg(f"[webrecorder] error: {e}")
            self._log(f"Recorder error: {e}\n", "error")
        finally:
            if event_log is not None:
                event_log.close()
            for rec in list(websockets.values()):
                try:
                    rec["log"].close()
                except Exception:
                    pass
            for rec in list(event_sources.values()):
                try:
                    rec["log"].close()
                except Exception:
                    pass
            if self._cdp:
                try:
                    self._cdp.close()
                except Exception:
                    pass
            self._cdp = None

    def _get_cdp_url(self):
        for _ in range(10):
            try:
                resp = urllib.request.urlopen(f"http://127.0.0.1:{DEBUG_PORT}/json", timeout=2)
                data = json.loads(resp.read())
                for page in data:
                    if page.get("type") == "page":
                        return page.get("webSocketDebuggerUrl")
            except Exception:
                time.sleep(0.5)
        return None

    def _save_url_to_inventory(self, url):
        parsed = urlparse(url)
        host = parsed.hostname
        path = parsed.path or "/"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not host:
            return
        if self._scope:
            scope_host = self._scope
            if not (host == scope_host or host.endswith("." + scope_host)):
                return
        if re.match(r"^\d+\.\d+\.\d+\.\d+$", host):
            machine = store.get(host)
            if not machine:
                machine = store.add_or_update(ip=host, method="webrecorder")
                machine.device_type = "device unknown"
                machine_db.save_machine_info(machine)
            machine_db.save_directory(machine.id, path, port, parsed.scheme)
        else:
            if not domain_db.exists(host):
                try:
                    info = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
                    ip = info[0][4][0] if info else None
                except Exception:
                    ip = None
                if ip:
                    machine = store.get(ip)
                    if not machine:
                        machine = store.add_or_update(ip=ip, method="webrecorder")
                        machine.device_type = "device unknown"
                        machine_db.save_machine_info(machine)
                else:
                    machine = None
                domain_db.init_or_update(host, machine.id if machine else 0,
                                         machine.ip if machine else "", "webrecorder",
                                         parsed.scheme)
                if machine:
                    machine_db.save_domain(machine.id, host, "webrecorder", parsed.scheme)
            try:
                from src.machines import surface
                surface.record_url(url, source="webrecorder")
            except Exception:
                domain_db.save_directory(host, path, port, parsed.scheme)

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
        """Parse Set-Cookie header value(s), keeping cookie attributes."""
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

    @staticmethod
    def _collect_response_cookies(r):
        headers = r.get("respHeaders") or {}
        values = []
        for k, v in headers.items():
            if str(k).lower() == "set-cookie":
                if isinstance(v, (list, tuple)):
                    values.extend(v)
                else:
                    values.append(v)
        if values:
            parsed = Recorder._parse_set_cookie(values)
            if parsed:
                r["respCookies"] = parsed

    @staticmethod
    def _remember_cert(certs, sec):
        """Store the full TLS securityDetails of a response, once per cert."""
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
        for c in certs:
            if entry["certificateId"] and \
                    c.get("certificateId") == entry["certificateId"]:
                return
            if entry["subject"] and c.get("subject") == entry["subject"]:
                return
        certs.append(entry)

    @staticmethod
    def _req_payload(r):
        """Full request record (everything CDP told us about the request)."""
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
        """Full response record (status, headers, connection, TLS, timing)."""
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

    def kill_browser(self):
        if self._browser_proc:
            try:
                self._browser_proc.kill()
            except Exception:
                pass
            self._browser_proc = None
