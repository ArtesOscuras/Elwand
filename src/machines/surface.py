"""Attack-surface capture shared by every tool that touches the network.

Everything that fetches a URL (``webfetch``, the browser recorder, the fuzzer
and HTTP traffic captured from ``bash``) funnels through this module so the
inventory stays coherent:

* a host that is a subdomain of a registered domain is registered as its own
  domain record and listed in the parent's ``subdomains`` table (with its IP),
* ``record_url`` stores the path under the exact host record (or under the
  machine for IP hosts) once the path is known to exist,
* the ``bash`` capture spool is imported on demand.

It must stay free of tkinter so `bash` (worker thread) can use it.
"""

import json
import os
import re
import socket
import threading
import time as _time
from urllib.parse import urlsplit

_IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)

_DNS_TTL = 300
_dns_cache = {}
_dns_lock = threading.Lock()



# Sources allowed to create a brand-new root domain (not only subdomains of an
# already-known one). bash capture is deliberately excluded so a command that
# fetches an unrelated site does not pollute the inventory.
_NEW_ROOT_SOURCES = ("webfetch", "agent", "manual")

_spool_lock = threading.Lock()


def normalize_host(host):
    """Lowercase, strip brackets/trailing dot and an accidental :port."""
    h = (host or "").strip().lower()
    if not h:
        return ""
    if h.startswith("["):
        end = h.find("]")
        if end != -1:
            return h[1:end].rstrip(".")
    if h.count(":") == 1:
        name, _, port = h.rpartition(":")
        if port.isdigit():
            h = name
    return h.rstrip(".")


def is_ip(host):
    return bool(_IPV4_RE.match(normalize_host(host))) or ":" in normalize_host(host)


def _resolve(host):
    """Best-effort A lookup with a small in-process cache."""
    if not host or is_ip(host):
        return host if is_ip(host) else None
    now = _time.time()
    with _dns_lock:
        hit = _dns_cache.get(host)
        if hit and now - hit[1] < _DNS_TTL:
            return hit[0]
    ip = None
    try:
        infos = socket.getaddrinfo(host, None, socket.AF_INET,
                                   socket.SOCK_STREAM)
        if infos:
            ip = infos[0][4][0]
    except Exception:
        ip = None
    with _dns_lock:
        _dns_cache[host] = (ip, now)
    return ip


def known_parent(host):
    """Closest registered domain that is a dot-suffix of ``host``.

    ``mapa.artesoscuras.org`` -> ``artesoscuras.org`` when that domain is in
    the inventory. Returns None for a root domain or an unknown tree.
    """
    host = normalize_host(host)
    if not host or is_ip(host):
        return None
    try:
        from src.machines import domain_db
        known = set(domain_db.list_all())
    except Exception:
        return None
    parts = host.split(".")
    for i in range(1, len(parts) - 1):
        candidate = ".".join(parts[i:])
        if candidate in known:
            return candidate
    return None


def ensure_host(host, source="", scheme=None, allow_new_root=None):
    """Make sure ``host`` has an inventory record.

    Domains are registered with their DNS IP and machine link; when the host
    is a subdomain of a registered domain it is also added to that domain's
    ``subdomains`` table. IP hosts only resolve to an existing machine unless
    ``allow_new_root`` is set.

    Returns ``{"host", "kind": "domain"|"machine", ...}`` or None when the
    host is out of scope (unknown root) and cannot be registered.
    """
    host = normalize_host(host)
    if not host:
        return None
    if allow_new_root is None:
        allow_new_root = source in _NEW_ROOT_SOURCES
    from src.machines import store, machine_db, domain_db

    if is_ip(host):
        # Only map to a machine that is already in the inventory; creating
        # machines from arbitrary fetched IPs would pollute the target list.
        machine = store.get(host)
        if machine:
            return {"host": host, "kind": "machine",
                    "machine_id": machine.id}
        return None

    existed = domain_db.exists(host)
    parent = known_parent(host)
    if not existed and not parent and not allow_new_root:
        return None

    ip = None
    machine = None
    if not existed or parent:
        ip = _resolve(host)
    if ip:
        machine = store.get(ip)
        if machine is None and allow_new_root:
            machine = store.add_or_update(ip=ip, method=source or "surface")
            machine.device_type = "device unknown"
            machine_db.save_machine_info(machine)

    if not existed:
        domain_db.init_or_update(
            host, machine.id if machine else 0,
            machine.ip if machine else "", source or "surface", scheme,
            parent=parent)
        if machine:
            machine_db.save_domain(machine.id, host, source or "surface",
                                   scheme or "")
    else:
        domain_db.update_meta(host, protocol=scheme, parent=parent)

    if parent:
        domain_db.save_subdomain(parent, host, source or "surface", ip=ip)
    return {"host": host, "kind": "domain", "parent": parent, "ip": ip}


def record_url(url, status=None, method="GET", source="", verified=False):
    """Store a fetched URL: host always, path under the exact host.

    ``verified`` only marks the provenance (webfetch paths pass the canary);
    the directory row is the same either way.
    """
    try:
        raw = url if "://" in url else "http://" + url
        parts = urlsplit(raw)
    except Exception:
        return None
    host = normalize_host(parts.hostname or "")
    if not host:
        return None
    path = parts.path or "/"
    if not path.startswith("/"):
        path = "/" + path
    scheme = (parts.scheme or "").lower()
    port = parts.port or (443 if scheme == "https" else 80)
    if not scheme:
        scheme = "https" if port == 443 else "http"
    target = ensure_host(host, source=source, scheme=scheme)
    if not target:
        return None
    try:
        if target["kind"] == "machine":
            from src.machines import machine_db
            machine_db.save_directory(target["machine_id"], path, port, scheme)
        else:
            from src.machines import domain_db
            domain_db.save_directory(host, path, port, scheme)
    except Exception:
        return None
    return {"host": host, "path": path, "port": port, "scheme": scheme,
            "kind": target["kind"], "parent": target.get("parent"),
            "status": status, "method": (method or "GET").upper(),
            "source": source, "verified": bool(verified)}


def subdomain_rows(domain):
    """Subdomains of ``domain`` enriched with ip/endpoint counts."""
    from src.machines import domain_db
    rows = []
    for sub, first, method, ip, last in domain_db.load_subdomains(domain):
        count = None
        try:
            if domain_db.exists(sub):
                count = len(domain_db.load_directories(sub))
        except Exception:
            count = None
        rows.append({"host": sub, "discovered_at": first, "method": method,
                     "ip": ip, "last_seen": last, "endpoints": count})
    return rows


# ─── bash capture spool ──────────────────────────────────────────────

def spool_path():
    from src.elwand_paths import runtime_logs_dir
    directory = str(runtime_logs_dir())
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, "bash_http.jsonl")


def append_spool(entry):
    """Append one capture entry (thread/process safe enough for short lines)."""
    path = spool_path()
    try:
        line = json.dumps(entry, ensure_ascii=False)
    except Exception:
        return
    try:
        with _spool_lock, open(path, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def import_bash_spool():
    """Drain the bash spool into the inventory. Returns the number recorded."""
    path = spool_path()
    with _spool_lock:
        if not os.path.isfile(path):
            return 0
        try:
            with open(path, "r", errors="replace") as f:
                data = f.read()
        except OSError:
            return 0
        if not data:
            return 0
        complete, _, pending = data.rpartition("\n")
        lines = complete.split("\n") if complete else []
        try:
            with open(path, "w") as f:
                if pending:
                    f.write(pending + "\n")
        except OSError:
            pass
    count = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except Exception:
            continue
        try:
            if record_url(entry.get("url", ""),
                          status=entry.get("status"),
                          method=entry.get("method", "GET"),
                          source=entry.get("source", "bash"),
                          verified=bool(entry.get("verified", False))):
                count += 1
        except Exception:
            continue
    return count


def scan_text_urls(text, limit=200):
    """Append http(s) URLs found in ``text`` to the bash spool."""
    if not text:
        return 0
    found = 0
    for match in _URL_RE.finditer(text):
        if found >= limit:
            break
        append_spool({"url": match.group(0).rstrip(".,;:)"),
                      "method": "GET", "source": "bash-scan",
                      "status": None, "ts": _time.time()})
        found += 1
    return found
