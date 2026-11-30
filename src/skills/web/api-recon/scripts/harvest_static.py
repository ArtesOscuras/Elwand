#!/usr/bin/env python3
"""Static API/route harvester for single-page applications.

Usage:
    python3 harvest_static.py <BASE_URL> <OUTDIR> [--max-files N] [--workers N]

What it does:
  1. Fetches the entry HTML and collects every script/module reference.
  2. Downloads the JS bundles and follows new bundle references found inside
     them (webpack/Vite chunk maps, dynamic imports, micro-frontend publicPath).
  3. Extracts API endpoints and frontend routes from all downloaded JS.
  4. Writes ``api_static.txt``, ``routes.txt``, ``js/`` and ``summary.json``.

Standard library only. TLS verification is disabled (authorized recon against
self-signed/internal hosts). The output is a starting point: adapt the regexes
to the target framework after checking the first run.

This is an Elwand-native implementation inspired by the api-recon methodology
(no code copied from Artex).
"""

import argparse
import json
import os
import re
import ssl
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser

UA = "Mozilla/5.0 (Elwand api-recon)"
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 120 * 1024 * 1024
TIMEOUT = 20

JS_EXT = (".js", ".mjs", ".cjs")
ASSET_EXT = (".js", ".mjs", ".cjs", ".css", ".map", ".png", ".jpg", ".jpeg",
             ".gif", ".svg", ".ico", ".webp", ".woff", ".woff2", ".ttf",
             ".eot", ".mp4", ".webm", ".mp3", ".pdf", ".wasm")
# Paths that usually are not API endpoints or routes.
NOISE_PREFIXES = ("/static/", "/assets/", "/images/", "/img/", "/fonts/",
                  "/media/", "/.well-known/", "/favicon")

API_RE = re.compile(
    r"""["'`](/(?:api|rest|graphql|gql|ajax|service|services|v\d+|internal|"""
    r"""admin/api|backend|rpc)(?:/[A-Za-z0-9_\-./{}:?=&%$+*~]*)?)["'`]""")
PATH_RE = re.compile(
    r"""["'`](/[A-Za-z0-9_\-][A-Za-z0-9_\-./{}:?=&%$+*~]*)["'`]""")
ABS_URL_RE = re.compile(
    r"""["'`](https?://[A-Za-z0-9_.\-]+(?::\d+)?/[A-Za-z0-9_\-./{}?=&%$+*~]*)["'`]""")
JS_URL_RE = re.compile(
    r"""["'`]([^"'`\s]{0,200}?\.(?:js|mjs))(?:\?[^"'`\s]*)?["'`]""")
SOURCE_MAP_RE = re.compile(r"//[#@]\s*sourceMappingURL=(\S+)")


class _HTMLRefs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts = []
        self.inline = []
        self._in_script = False
        self._inline = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script":
            src = attrs.get("src")
            if src:
                self.scripts.append(src)
            else:
                self._in_script = True
                self._inline = []
        elif tag == "link" and attrs.get("rel", "").lower() in (
                "modulepreload", "preload") and attrs.get("href", "").endswith(
                    (".js", ".mjs")):
            self.scripts.append(attrs["href"])

    def handle_endtag(self, tag):
        if tag == "script" and self._in_script:
            self._in_script = False
            text = "".join(self._inline).strip()
            if text:
                self.inline.append(text)

    def handle_data(self, data):
        if self._in_script:
            self._inline.append(data)


def fetch(url, binary=False):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=CTX) as resp:
        data = resp.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise ValueError("file too large")
        return data if binary else data.decode("utf-8", "replace")


def same_origin(url, base):
    a = urllib.parse.urlsplit(url)
    b = urllib.parse.urlsplit(base)
    return (a.scheme, a.netloc) == (b.scheme, b.netloc)


def normalize(url, base):
    return urllib.parse.urljoin(base, url)


def safe_name(index, url):
    name = os.path.basename(urllib.parse.urlsplit(url).path) or "bundle.js"
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", name)[-80:]
    return f"{index:04d}_{name}"


def is_api_path(path):
    return bool(re.match(r"^/(?:api|rest|graphql|gql|ajax|service|services|"
                         r"v\d+|internal|backend|rpc)(?:/|$)", path))


def is_noise(path):
    low = path.lower()
    return any(low.startswith(p) for p in NOISE_PREFIXES) or \
        low.endswith(ASSET_EXT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("outdir")
    parser.add_argument("--max-files", type=int, default=400)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()

    base = args.url if "://" in args.url else "https://" + args.url
    outdir = os.path.abspath(args.outdir)
    jsdir = os.path.join(outdir, "js")
    os.makedirs(jsdir, exist_ok=True)

    try:
        html = fetch(base)
    except Exception as e:
        print(f"Error fetching {base}: {e}", file=sys.stderr)
        return 2

    refs = _HTMLRefs()
    refs.feed(html)
    queue = []
    for src in refs.scripts:
        queue.append(normalize(src, base))
    for i, inline in enumerate(refs.inline):
        path = os.path.join(jsdir, f"inline_{i:02d}.js")
        with open(path, "w") as f:
            f.write(inline)
        queue.append("inline://" + path)

    seen = set()
    files = []
    total_bytes = 0
    index = []
    dynamic = []

    def download(url):
        return url, fetch(url, binary=True)

    pending = [u for u in dict.fromkeys(queue) if u not in seen]
    while pending and len(files) < args.max_files:
        batch = []
        for url in pending:
            if url in seen or len(files) + len(batch) >= args.max_files:
                continue
            seen.add(url)
            if url.startswith("inline://"):
                path = url[len("inline://"):]
                batch.append((url, None))
            elif same_origin(url, base) or url.startswith(("http://", "https://")):
                batch.append((url, None))
        pending = []
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {}
            for url, _ in batch:
                if url.startswith("inline://"):
                    continue
                futures[pool.submit(download, url)] = url
            results = []
            for fut in as_completed(futures):
                url = futures[fut]
                try:
                    results.append(fut.result())
                except Exception as e:
                    print(f"  [!] {url}: {e}", file=sys.stderr)
        # Keep ordering deterministic.
        got = {u: (u, d) for u, d in results}
        for url, _ in batch:
            if url.startswith("inline://"):
                path = url[len("inline://"):]
                try:
                    data = open(path, "rb").read()
                except OSError:
                    continue
            else:
                if url not in got:
                    continue
                data = got[url][1]
            total_bytes += len(data)
            if total_bytes > MAX_TOTAL_BYTES:
                print("[!] download budget exhausted", file=sys.stderr)
                break
            fname = safe_name(len(files) + 1, url)
            path = os.path.join(jsdir, fname)
            with open(path, "wb") as f:
                f.write(data)
            files.append(fname)
            index.append({"url": url, "file": "js/" + fname,
                          "bytes": len(data)})
            try:
                text = data.decode("utf-8", "replace")
            except Exception:
                continue
            for match in JS_URL_RE.finditer(text):
                candidate = normalize(match.group(1), url)
                if candidate.startswith(("http://", "https://")) and \
                        candidate not in seen:
                    dynamic.append(candidate)
            for match in SOURCE_MAP_RE.finditer(text):
                dynamic.append(normalize(match.group(1), url))
        pending = list(dict.fromkeys(dynamic))
        dynamic = []

    # Extract endpoints/routes from every downloaded JS file.
    api = set()
    routes = set()
    abs_urls = set()
    for fname in files:
        try:
            text = open(os.path.join(jsdir, fname), "r",
                        errors="replace").read()
        except OSError:
            continue
        for match in API_RE.finditer(text):
            api.add(match.group(1))
        for match in ABS_URL_RE.finditer(text):
            url = match.group(1)
            if not is_noise(urllib.parse.urlsplit(url).path or ""):
                abs_urls.add(url)
        for match in PATH_RE.finditer(text):
            path = match.group(1)
            if is_noise(path) or len(path) < 2 or path.startswith("//"):
                continue
            if is_api_path(path):
                api.add(path)
            elif "." not in path.rsplit("/", 1)[-1] and len(path) < 120:
                routes.add(path)

    api = sorted(set(api) | set(abs_urls))
    routes = sorted(routes)
    with open(os.path.join(outdir, "api_static.txt"), "w") as f:
        f.write("\n".join(api) + ("\n" if api else ""))
    with open(os.path.join(outdir, "routes.txt"), "w") as f:
        f.write("\n".join(routes) + ("\n" if routes else ""))
    with open(os.path.join(outdir, "js", "index.json"), "w") as f:
        json.dump(index, f, indent=2)
    summary = {
        "base": base,
        "js_files": len(files),
        "downloaded_bytes": total_bytes,
        "api_paths": len(api),
        "routes": len(routes),
        "outdir": outdir,
    }
    with open(os.path.join(outdir, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2)

    print(f"[+] JS bundles: {len(files)} ({total_bytes // 1024} KB)")
    print(f"[+] API endpoints: {len(api)} -> {os.path.join(outdir, 'api_static.txt')}")
    print(f"[+] Frontend routes: {len(routes)} -> {os.path.join(outdir, 'routes.txt')}")
    print("[i] Do not read bundles into context; use grep/read on js/index.json.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
