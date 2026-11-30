import random
import socket
import ssl
import string
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, FIRST_COMPLETED, wait

from .wordlist import load_wordlist
from src import process_registry
from src.tools.http import CHROME_UA

TIMEOUT = 5
MAX_WORKERS = 20
# How much of a response body we read when the server does not send a
# Content-Length. The reported size is still the real one when the header is
# present.
MAX_BODY = 64 * 1024
SHOW_CODES = {200, 201, 204, 301, 302, 307, 400, 401, 403, 404, 405, 500, 502, 503}
ALL_CODES = list(SHOW_CODES)
USER_AGENT = "Elwand/1.0"
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")

_ssl_context = ssl.create_default_context()
_ssl_context.check_hostname = False
_ssl_context.verify_mode = ssl.CERT_NONE


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Turn 3xx into HTTPError instead of following the Location header."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(
    _NoRedirectHandler(),
    urllib.request.HTTPSHandler(context=_ssl_context),
)


def _content_length(headers):
    try:
        value = headers.get("Content-Length") or headers.get("content-length")
        if value is None:
            return None
        return int(value)
    except (TypeError, ValueError, AttributeError):
        return None


def _result(status=None, length=0, location="", content_type="",
            final_url="", addresses=None, error=""):
    return {
        "status": status,
        "length": length,
        "location": location,
        "content_type": content_type,
        "final_url": final_url,
        "addresses": addresses or [],
        "error": error,
    }


def resolve_host(host, timeout=TIMEOUT):
    """Best-effort A/AAAA lookup with a timeout (stdlib only).

    ``socket.getaddrinfo`` has no timeout, so it runs in a daemon thread and
    the caller waits at most ``timeout`` seconds.
    """
    found = {}

    def _work():
        try:
            infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
        except OSError:
            return
        for info in infos:
            try:
                family, addr = info[0], info[4][0]
            except (IndexError, TypeError):
                continue
            if family in (socket.AF_INET, socket.AF_INET6):
                found[addr] = family

    thread = threading.Thread(target=_work, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        return []
    return sorted(found)


class FuzzEngine:
    # All running engines (console-, dialog- and agent-started), so the
    # `stop fuzzer` command can stop them without holding their reference.
    _active = set()
    _active_lock = threading.Lock()

    @classmethod
    def stop_all(cls):
        """Stop every running fuzz engine; return how many were signalled."""
        with cls._active_lock:
            engines = list(cls._active)
        for engine in engines:
            engine.stop()
        return len(engines)

    @classmethod
    def active_count(cls):
        with cls._active_lock:
            return len(cls._active)

    def __init__(self, target, wordlist_path, method, target_ip=None,
                 on_result=None, workers=None, on_progress=None, on_found=None,
                 on_done=None, url_template=None, show_codes=None,
                 hide_size_range=None, scheme="http", impersonate=True,
                 follow_redirects=False, http_method="GET", dns_only=False):
        self._target = target
        self._wordlist_path = wordlist_path
        self._method = method
        self._target_ip = target_ip
        self._url_template = url_template
        self._scheme = scheme
        self._show_codes = show_codes if show_codes is not None else SHOW_CODES
        self._hide_size_range = (hide_size_range
                                 if hide_size_range is not None else None)
        self._on_result = on_result
        self._on_progress = on_progress
        self._on_found = on_found
        self._on_done = on_done
        self._stop_flag = threading.Event()
        self._executor = None
        self._workers = workers or MAX_WORKERS
        self._impersonate = bool(impersonate)
        if self._impersonate:
            try:
                import curl_cffi  # noqa: F401
            except Exception:
                self._impersonate = False
        self._follow_redirects = bool(follow_redirects)
        verb = str(http_method or "GET").upper()
        self._http_method = verb if verb in HTTP_METHODS else "GET"
        self._dns_only = bool(dns_only) and method == "dns"
        self._local = threading.local()

    def start(self):
        self._stop_flag.clear()
        with FuzzEngine._active_lock:
            FuzzEngine._active.add(self)
        pid = process_registry.register(
            "Fuzzer", detail=f"{self._method}  {self._target}")

        def _wrap():
            try:
                self._run()
            finally:
                with FuzzEngine._active_lock:
                    FuzzEngine._active.discard(self)
                process_registry.finish(pid)

        threading.Thread(target=_wrap, daemon=True).start()

    def stop(self):
        self._stop_flag.set()

    def _emit(self, text, color=None):
        if self._on_result:
            self._on_result(text, color)

    def _display_word(self, word):
        if self._method == "directory" and self._url_template:
            return self._url_template.replace("FUZZ", word).rsplit("/", 1)[-1]
        return word

    # ─── request engine ───────────────────────────────────────

    def _session(self):
        session = getattr(self._local, "session", None)
        if session is None:
            from curl_cffi import requests as curl_requests
            session = curl_requests.Session(impersonate="chrome")
            self._local.session = session
        return session

    def _build_request(self, word):
        if self._method == "directory":
            if self._url_template:
                url = self._url_template.replace("FUZZ", word)
            else:
                url = f"{self._scheme}://{self._target}/{word}/"
            headers = {}
        elif self._method == "vhost":
            ip = self._target_ip or self._target
            url = f"{self._scheme}://{ip}/"
            headers = {"Host": f"{word}.{self._target}"}
        else:
            url = f"{self._scheme}://{word}.{self._target}/"
            headers = {}
        headers["User-Agent"] = CHROME_UA if self._impersonate else USER_AGENT
        return url, headers

    def _do_request(self, word):
        if self._method == "dns" and self._dns_only:
            return _result(addresses=resolve_host(f"{word}.{self._target}"))
        url, headers = self._build_request(word)
        if self._impersonate:
            return self._curl_request(url, headers)
        return self._urllib_request(url, headers)

    def _curl_request(self, url, headers):
        try:
            session = self._session()
            resp = session.request(
                self._http_method, url, headers=headers,
                allow_redirects=self._follow_redirects,
                timeout=TIMEOUT, verify=False, stream=True,
            )
            status = resp.status_code
            response_headers = resp.headers
            length = _content_length(response_headers)
            if length is None:
                length = 0
                try:
                    for chunk in resp.iter_content(8192):
                        length += len(chunk)
                        if length >= MAX_BODY:
                            break
                except Exception:
                    pass
            elif length <= MAX_BODY:
                # Consume the body so the connection can be reused.
                try:
                    for _chunk in resp.iter_content(8192):
                        pass
                except Exception:
                    pass
            location = response_headers.get("Location", "") or ""
            content_type = response_headers.get("Content-Type", "") or ""
            final_url = getattr(resp, "url", url) or url
            try:
                resp.close()
            except Exception:
                pass
            return _result(status, length, location, content_type, final_url)
        except Exception as e:
            return _result(error=str(e))

    def _urllib_request(self, url, headers):
        req = urllib.request.Request(url, headers=headers,
                                     method=self._http_method)
        try:
            if self._follow_redirects:
                resp = urllib.request.urlopen(
                    req, timeout=TIMEOUT, context=_ssl_context)
            else:
                resp = _NO_REDIRECT_OPENER.open(req, timeout=TIMEOUT)
            status = resp.status
            response_headers = resp.headers
            length = _content_length(response_headers)
            try:
                body = resp.read(MAX_BODY)
            except Exception:
                body = b""
            if length is None:
                length = len(body)
            location = response_headers.get("Location", "") or ""
            content_type = response_headers.get("Content-Type", "") or ""
            final_url = resp.geturl() or url
            try:
                resp.close()
            except Exception:
                pass
            return _result(status, length, location, content_type, final_url)
        except urllib.error.HTTPError as e:
            response_headers = e.headers
            length = _content_length(response_headers)
            try:
                body = e.read(MAX_BODY)
            except Exception:
                body = b""
            if length is None:
                length = len(body)
            location = response_headers.get("Location", "") or ""
            content_type = response_headers.get("Content-Type", "") or ""
            final_url = e.geturl() or url
            try:
                e.close()
            except Exception:
                pass
            return _result(e.code, length, location, content_type, final_url)
        except Exception as e:
            return _result(error=str(e))

    # ─── wildcard and results ─────────────────────────────────

    def check_wildcard(self):
        """Probe a random word with the same client/settings as the scan."""
        word = "".join(random.choices(string.ascii_lowercase, k=10))
        res = self._do_request(word)
        if self._method == "dns" and self._dns_only:
            return bool(res.get("addresses")), res
        status = res.get("status")
        detected = bool(status and status in self._show_codes)
        if detected and self._hide_size_range:
            lo, hi = self._hide_size_range
            if lo <= res.get("length", 0) <= hi:
                detected = False
        return detected, res

    def _is_hit(self, res):
        if self._method == "dns" and self._dns_only:
            return bool(res.get("addresses"))
        status = res.get("status")
        if not status or status not in self._show_codes:
            return False
        if self._hide_size_range:
            lo, hi = self._hide_size_range
            if lo <= res.get("length", 0) <= hi:
                return False
        return True

    def _result_line(self, word, res):
        if self._method == "dns" and self._dns_only:
            label = f"{word}.{self._target}"
            addresses = ", ".join(res.get("addresses") or [])
            return f"  [dns] {label:<40} {addresses}\n"
        display = self._display_word(word)
        status = res.get("status")
        length = res.get("length", 0)
        extra = ""
        if res.get("location"):
            extra = f" -> {res['location']}"
        return f"  [{status}] {display:<40} {length:>6} bytes{extra}\n"

    # ─── runner ───────────────────────────────────────────────

    def _run(self):
        words = load_wordlist(self._wordlist_path)
        total = len(words)
        self._emit(f"\n[*] Loaded {total} words\n")

        self._executor = ThreadPoolExecutor(max_workers=self._workers)
        source = iter(words)
        futures = {}
        max_inflight = max(1, self._workers * 2)

        def _submit_next():
            try:
                word = next(source)
            except StopIteration:
                return False
            futures[self._executor.submit(self._do_request, word)] = word
            return True

        for _ in range(min(total, max_inflight)):
            _submit_next()

        done = 0
        found = 0
        while futures:
            if self._stop_flag.is_set():
                self._executor.shutdown(wait=False, cancel_futures=True)
                self._emit("\n[*] Stopped.\n", "success")
                return
            finished, _ = wait(futures, return_when=FIRST_COMPLETED)
            for fut in finished:
                word = futures.pop(fut)
                done += 1
                try:
                    res = fut.result()
                except Exception as e:
                    res = _result(error=str(e))
                if self._is_hit(res):
                    found += 1
                    self._emit(self._result_line(word, res), "success")
                    if self._on_found:
                        self._on_found(word, self._display_word(word))
                _submit_next()
            if done % 50 == 0 and self._on_progress:
                self._on_progress(done, total, found)

        self._executor.shutdown(wait=False)
        if self._on_progress:
            self._on_progress(total, total, found)
        self._emit(f"\n[+] Done. {found} results from {total} requests.\n",
                   "success")
        if self._on_done:
            self._on_done(found)
