#!/usr/bin/env python3
"""HTML spider for multi-page apps (MPA).

Usage:
    python3 spider_mpa.py <BASE_URL> <OUTDIR> [--max 200] [--depth 3]
                          [--exclude REGEX]

Crawls same-origin links, records forms (action + fields), script/link
references, and endpoint-like paths found in HTML/JS attributes. Writes
``urls.txt``, ``forms.txt``, ``api_from_html.txt`` and ``summary.json``.

Standard library only; TLS verification disabled for authorized recon.
Elwand-native implementation (no code copied from Artex).
"""

import argparse
import json
import os
import re
import ssl
import sys
import urllib.parse
import urllib.request
from collections import deque
from html.parser import HTMLParser

UA = "Mozilla/5.0 (Elwand api-recon)"
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
TIMEOUT = 15
MAX_BYTES = 4 * 1024 * 1024

PATH_RE = re.compile(
    r"""["'`](/(?:api|rest|graphql|gql|ajax|service|services|v\d+|internal|"""
    r"""backend|rpc)(?:/[A-Za-z0-9_\-./{}:?=&%$+*~]*)?)["'`]""")


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.scripts = []
        self.forms = []
        self.inline = []
        self._form = None
        self._in_script = False
        self._script = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        elif tag == "script":
            if attrs.get("src"):
                self.scripts.append(attrs["src"])
            else:
                self._in_script = True
                self._script = []
        elif tag == "form":
            self._form = {
                "method": (attrs.get("method") or "GET").upper(),
                "action": attrs.get("action") or "",
                "fields": [],
            }
            self.forms.append(self._form)
        elif tag in ("input", "textarea", "select") and self._form is not None:
            name = attrs.get("name")
            if name:
                self._form["fields"].append({
                    "name": name,
                    "type": attrs.get("type") or tag,
                })

    def handle_endtag(self, tag):
        if tag == "script" and self._in_script:
            self._in_script = False
            text = "".join(self._script).strip()
            if text:
                self.inline.append(text)
        elif tag == "form":
            self._form = None

    def handle_data(self, data):
        if self._in_script:
            self._script.append(data)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=CTX) as resp:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "html" not in ctype and ctype:
            return None
        data = resp.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return None
        return data.decode("utf-8", "replace")


def same_origin(url, base):
    a = urllib.parse.urlsplit(url)
    b = urllib.parse.urlsplit(base)
    return (a.scheme, a.netloc) == (b.scheme, b.netloc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("outdir")
    parser.add_argument("--max", type=int, default=200)
    parser.add_argument("--depth", type=int, default=3)
    parser.add_argument("--exclude", default=r"logout|signout|delete|destroy")
    args = parser.parse_args()

    base = args.url if "://" in args.url else "https://" + args.url
    base = base.split("#", 1)[0]
    outdir = os.path.abspath(args.outdir)
    os.makedirs(outdir, exist_ok=True)
    exclude = re.compile(args.exclude, re.I) if args.exclude else None

    seen = set()
    queue = deque([(base, 0)])
    urls = []
    forms = []
    api = set()
    errors = 0

    while queue and len(seen) < args.max:
        url, depth = queue.popleft()
        url = url.split("#", 1)[0]
        if url in seen or depth > args.depth:
            continue
        if exclude and exclude.search(url):
            continue
        if not same_origin(url, base):
            continue
        seen.add(url)
        try:
            html = fetch(url)
        except Exception as e:
            errors += 1
            print(f"  [!] {url}: {e}", file=sys.stderr)
            continue
        if html is None:
            continue
        urls.append(url)
        page = _Page()
        try:
            page.feed(html)
        except Exception:
            pass
        for link in page.links:
            nxt = urllib.parse.urljoin(url, link)
            if nxt.startswith(("mailto:", "tel:", "javascript:")):
                continue
            queue.append((nxt, depth + 1))
        for form in page.forms:
            form["page"] = url
            form["target"] = urllib.parse.urljoin(url, form["action"] or url)
            forms.append(form)
        for chunk in page.inline:
            for match in PATH_RE.finditer(chunk):
                api.add(match.group(1))
        for script in page.scripts:
            target = urllib.parse.urljoin(url, script)
            for match in PATH_RE.finditer(target):
                api.add(match.group(1))

    with open(os.path.join(outdir, "urls.txt"), "w") as f:
        f.write("\n".join(urls) + ("\n" if urls else ""))
    with open(os.path.join(outdir, "forms.txt"), "w") as f:
        for form in forms:
            fields = ", ".join(f"{x['name']}:{x['type']}" for x in form["fields"])
            f.write(f"{form['method']} {form['target']}  "
                    f"(from {form['page']})  fields: {fields}\n")
    with open(os.path.join(outdir, "api_from_html.txt"), "w") as f:
        f.write("\n".join(sorted(api)) + ("\n" if api else ""))
    with open(os.path.join(outdir, "summary.json"), "w") as f:
        json.dump({"base": base, "pages": len(urls), "forms": len(forms),
                   "api_paths": len(api), "errors": errors,
                   "outdir": outdir}, f, indent=2)

    print(f"[+] Pages crawled: {len(urls)}")
    print(f"[+] Forms: {len(forms)} -> {os.path.join(outdir, 'forms.txt')}")
    print(f"[+] API paths from HTML: {len(api)} -> "
          f"{os.path.join(outdir, 'api_from_html.txt')}")
    if errors:
        print(f"[!] Errors: {errors}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
