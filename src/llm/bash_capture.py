"""Capture the HTTP traffic started from the agent's ``bash`` tool.

No proxy is used: the child shell gets a small PATH shim for ``curl``/``wget``
and a ``sitecustomize`` (via ``PYTHONPATH``) that wraps the common Python HTTP
clients. Both append observations to a spool file which is imported into the
inventory after every command (``src/machines/surface.py``).

Everything here is fail-open: if a shim or the interposer breaks, the command
must run exactly as it would without Elwand.
"""

import os
import shutil
import stat
import sys

_SHIM = """#!/bin/sh
# Fail-open: if the capture helper cannot run, execute the real tool directly.
if [ -n "$ELWAND_REAL_{upper}" ] && [ -x "$ELWAND_REAL_{upper}" ] \
   && [ -x "$ELWAND_PY" ] && [ -f "$ELWAND_SHIM_PY" ]; then
    exec "$ELWAND_PY" "$ELWAND_SHIM_PY" {kind} "$@"
fi
PATH="$ELWAND_ORIG_PATH" exec {kind} "$@"
"""

_CAPTURE_CLI = r'''"""Run the real downloader and record the URLs it was asked to fetch."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

_SPOOL = os.environ.get("ELWAND_HTTP_SPOOL", "")

_OPTS_WITH_VALUE = {
    "-o", "--output", "-O", "-H", "--header", "-d", "--data", "--data-raw",
    "--data-binary", "--data-urlencode", "-F", "--form", "-X", "--request",
    "-A", "--user-agent", "-e", "--referer", "-b", "--cookie", "-c",
    "--cookie-jar", "-u", "--user", "-T", "--upload-file", "-m", "--max-time",
    "--connect-timeout", "-w", "--write-out", "-x", "--proxy", "--url", "-E",
    "--cert", "--key", "--cacert", "-K", "--config", "--resolve",
    "--connect-to", "-r", "--range", "--retry", "--limit-rate", "-z",
    "--time-cond", "--interface", "--dns-servers", "--output-dir", "-P",
    "--directory-prefix", "-a", "--append-output", "-i", "--input-file",
    "-t", "--tries", "--timeout", "--post-data", "--post-file", "-U",
    "-Q", "--quota", "-l", "--level", "-B", "--base", "-D", "--domains",
    "-R", "--reject", "--include-directories", "--exclude-directories",
}


def _urls(args):
    urls = []
    method = "GET"
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-X", "--request") and i + 1 < len(args):
            method = args[i + 1].upper()
            i += 2
            continue
        if a.startswith("--request="):
            method = a.split("=", 1)[1].upper()
        elif a in ("-d", "--data", "--data-raw", "--data-binary",
                   "--data-urlencode", "-F", "--form", "-T", "--upload-file",
                   "--post-data", "--post-file"):
            if method == "GET":
                method = "POST"
        if a == "--url" and i + 1 < len(args):
            urls.append(args[i + 1])
            i += 2
            continue
        if a.startswith("--url="):
            urls.append(a.split("=", 1)[1])
        elif a in _OPTS_WITH_VALUE:
            i += 2
            continue
        elif not a.startswith("-"):
            urls.append(a)
        i += 1
    return urls, method


def _status(path):
    if not path:
        return None
    try:
        with open(path, "r", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    codes = re.findall(r"^HTTP/\S+\s+(\d{3})", text, re.M)
    return int(codes[-1]) if codes else None


def _log(url, method, status, source):
    if not _SPOOL or not url:
        return
    try:
        with open(_SPOOL, "a") as f:
            f.write(json.dumps({"url": url, "method": method,
                                "status": status, "source": source,
                                "ts": time.time()}) + "\n")
    except OSError:
        pass


def main():
    if len(sys.argv) < 2:
        return 127
    kind = sys.argv[1]
    args = sys.argv[2:]
    real = os.environ.get("ELWAND_REAL_" + kind.upper(), "")
    if not real:
        return 127
    hdr = None
    cmd = [real] + args
    if kind == "curl":
        has_dump = any(a in ("-D", "--dump-header")
                       or a.startswith("--dump-header=") for a in args)
        if not has_dump:
            try:
                fd, hdr = tempfile.mkstemp(prefix="elwand-hdr-")
                os.close(fd)
                cmd = [real, "-D", hdr] + args
            except OSError:
                hdr = None
    try:
        rc = subprocess.call(cmd)
    except OSError:
        rc = 127
    urls, method = _urls(args)
    status = _status(hdr) if kind == "curl" else None
    for url in urls:
        _log(url, method, status, kind)
    if hdr:
        try:
            os.unlink(hdr)
        except OSError:
            pass
    return rc


if __name__ == "__main__":
    sys.exit(main())
'''

_SITECUSTOMIZE = r'''"""Elwand Python interposer: report HTTP calls made by bash scripts."""
import json
import os
import sys
import threading
import time

_SPOOL = os.environ.get("ELWAND_HTTP_SPOOL")
_LOCK = threading.Lock()
_SEEN = {}


def _log(url, method="GET", status=None, source="python"):
    if not _SPOOL or not url:
        return
    try:
        method = str(method or "GET").upper()
        url = str(url)
        now = time.time()
        key = (method, url)
        with _LOCK:
            if now - _SEEN.get(key, 0) < 1.0:
                return
            _SEEN[key] = now
            if len(_SEEN) > 512:
                _SEEN.clear()
        with open(_SPOOL, "a") as f:
            f.write(json.dumps({"url": url, "method": method,
                                "status": status, "source": source,
                                "ts": now}) + "\n")
    except Exception:
        pass


def _wrap(cls, name, source, index=1):
    try:
        orig = getattr(cls, name)
    except AttributeError:
        return
    if getattr(orig, "_elwand_capture", False):
        return

    def wrapper(*args, **kwargs):
        url = kwargs.get("url")
        if url is None and len(args) > index:
            url = args[index]
        method = kwargs.get("method")
        if method is None and args:
            method = args[0]
        try:
            resp = orig(*args, **kwargs)
        except Exception:
            _log(url, method, None, source)
            raise
        _log(url, method, getattr(resp, "status_code", None), source)
        return resp

    wrapper._elwand_capture = True
    try:
        setattr(cls, name, wrapper)
    except Exception:
        pass


def _wrap_async(cls, name, source, index=1):
    try:
        orig = getattr(cls, name)
    except AttributeError:
        return
    if getattr(orig, "_elwand_capture", False):
        return

    async def wrapper(*args, **kwargs):
        url = kwargs.get("url")
        if url is None and len(args) > index:
            url = args[index]
        method = kwargs.get("method")
        if method is None and args:
            method = args[0]
        try:
            resp = await orig(*args, **kwargs)
        except Exception:
            _log(url, method, None, source)
            raise
        _log(url, method, getattr(resp, "status_code", None), source)
        return resp

    wrapper._elwand_capture = True
    try:
        setattr(cls, name, wrapper)
    except Exception:
        pass


def _wrap_urlopen(module):
    orig = getattr(module, "urlopen", None)
    if orig is None or getattr(orig, "_elwand_capture", False):
        return

    def wrapper(url, *args, **kwargs):
        target = getattr(url, "full_url", url)
        method = None
        try:
            method = url.get_method() if hasattr(url, "get_method") else None
        except Exception:
            method = None
        if method is None:
            method = "POST" if kwargs.get("data") is not None else "GET"
        try:
            resp = orig(url, *args, **kwargs)
        except Exception:
            _log(target, method, None, "python-urllib")
            raise
        _log(target, method, getattr(resp, "status", None) or
             getattr(resp, "code", None), "python-urllib")
        return resp

    wrapper._elwand_capture = True
    try:
        module.urlopen = wrapper
    except Exception:
        pass


def _conn_url(conn, url):
    text = str(url)
    if "://" in text:
        return text
    host = getattr(conn, "host", "") or ""
    port = getattr(conn, "port", None)
    scheme = "https" if getattr(conn, "default_port", None) == 443 else "http"
    if port and port not in (80, 443):
        host = "%s:%s" % (host, port)
    if not text.startswith("/"):
        text = "/" + text
    return "%s://%s%s" % (scheme, host, text)


def _wrap_http_client(module):
    cls = getattr(module, "HTTPConnection", None)
    if cls is None:
        return
    orig = getattr(cls, "request", None)
    if orig is None or getattr(orig, "_elwand_capture", False):
        return

    def wrapper(self, method, url, *args, **kwargs):
        try:
            _log(_conn_url(self, url), method, None, "python-http")
        except Exception:
            pass
        return orig(self, method, url, *args, **kwargs)

    wrapper._elwand_capture = True
    try:
        cls.request = wrapper
    except Exception:
        pass


def _wrap_aiohttp(module):
    cls = getattr(module, "ClientSession", None)
    if cls is None:
        return
    orig = getattr(cls, "_request", None)
    if orig is None or getattr(orig, "_elwand_capture", False):
        return

    def wrapper(self, method, str_or_url, *args, **kwargs):
        try:
            _log(str_or_url, method, None, "python-aiohttp")
        except Exception:
            pass
        return orig(self, method, str_or_url, *args, **kwargs)

    wrapper._elwand_capture = True
    try:
        cls._request = wrapper
    except Exception:
        pass


def _patch(name, module):
    if name == "requests":
        _wrap(module.sessions.Session, "request", "python-requests")
    elif name == "urllib.request":
        _wrap_urlopen(module)
    elif name == "http.client":
        _wrap_http_client(module)
    elif name == "httpx":
        _wrap(module.Client, "request", "python-httpx")
        _wrap_async(module.AsyncClient, "request", "python-httpx")
    elif name == "aiohttp":
        _wrap_aiohttp(module)
    elif name == "curl_cffi.requests":
        _wrap(module.Session, "request", "python-curl_cffi")
        _wrap_async(module.AsyncSession, "request", "python-curl_cffi")


class _Loader:
    def __init__(self, loader, name):
        self._loader = loader
        self._name = name

    def create_module(self, spec):
        return self._loader.create_module(spec)

    def exec_module(self, module):
        self._loader.exec_module(module)
        try:
            _patch(self._name, module)
        except Exception:
            pass

    def __getattr__(self, item):
        return getattr(self._loader, item)


_TARGETS = {"requests", "urllib.request", "http.client", "httpx", "aiohttp",
            "curl_cffi.requests"}


class _Finder:
    def find_spec(self, name, path=None, target=None):
        if name not in _TARGETS:
            return None
        for finder in sys.meta_path:
            if finder is self or not hasattr(finder, "find_spec"):
                continue
            try:
                spec = finder.find_spec(name, path, target)
            except Exception:
                spec = None
            if spec is not None and spec.loader is not None:
                try:
                    spec.loader = _Loader(spec.loader, name)
                except Exception:
                    pass
                return spec
        return None


def _install():
    if any(isinstance(f, _Finder) for f in sys.meta_path):
        return
    sys.meta_path.insert(0, _Finder())
    for name in list(_TARGETS):
        module = sys.modules.get(name)
        if module is not None:
            try:
                _patch(name, module)
            except Exception:
                pass


_install()
'''


def enabled():
    try:
        from src import settings
        return bool(settings.get("record_bash_http", True))
    except Exception:
        return True


def _which(name):
    found = shutil.which(name)
    if found:
        return found
    for candidate in ("/usr/bin/" + name, "/usr/local/bin/" + name,
                      "/opt/homebrew/bin/" + name):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return ""


def _assets_dir():
    from src.elwand_paths import runtime_logs_dir
    base = os.path.join(str(runtime_logs_dir()), "bash_shims")
    os.makedirs(base, exist_ok=True)
    return base


def _write(path, content, executable=False):
    try:
        try:
            with open(path, "r") as f:
                if f.read() == content:
                    if executable:
                        os.chmod(path, 0o755)
                    return
        except OSError:
            pass
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            f.write(content)
        if executable:
            os.chmod(tmp, os.stat(tmp).st_mode | stat.S_IXUSR |
                     stat.S_IXGRP | stat.S_IXOTH)
        os.replace(tmp, path)
    except OSError:
        pass


def _ensure_assets():
    base = _assets_dir()
    _write(os.path.join(base, "capture_cli.py"), _CAPTURE_CLI)
    py_dir = os.path.join(base, "py")
    os.makedirs(py_dir, exist_ok=True)
    _write(os.path.join(py_dir, "sitecustomize.py"), _SITECUSTOMIZE)
    _write(os.path.join(base, "curl"),
           _SHIM.format(kind="curl", upper="CURL"), executable=True)
    _write(os.path.join(base, "wget"),
           _SHIM.format(kind="wget", upper="WGET"), executable=True)
    return base


def prepare_env(env):
    """Install the shims/interposer into a ``bash`` environment (fail-open)."""
    if os.name == "nt" or not enabled():
        return False
    try:
        from src.machines import surface
        base = _ensure_assets()
        path = env.get("PATH", "")
        env["PATH"] = base + (os.pathsep + path if path else "")
        prev = env.get("PYTHONPATH", "")
        py_dir = os.path.join(base, "py")
        env["PYTHONPATH"] = py_dir + (os.pathsep + prev if prev else "")
        env["ELWAND_HTTP_SPOOL"] = surface.spool_path()
        env["ELWAND_PY"] = sys.executable
        env["ELWAND_SHIM_PY"] = os.path.join(base, "capture_cli.py")
        env["ELWAND_ORIG_PATH"] = path
        env["ELWAND_REAL_CURL"] = _which("curl")
        env["ELWAND_REAL_WGET"] = _which("wget")
        return True
    except Exception:
        return False


def _read_head(path, limit):
    try:
        with open(path, "r", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def finish(command, output_path=None):
    """Scan the command/output for URLs and drain the capture spool."""
    if os.name == "nt" or not enabled():
        return 0
    try:
        from src.machines import surface
        surface.scan_text_urls(command or "", limit=50)
        if output_path:
            surface.scan_text_urls(_read_head(output_path, 300_000),
                                   limit=150)
        return surface.import_bash_spool()
    except Exception:
        return 0
