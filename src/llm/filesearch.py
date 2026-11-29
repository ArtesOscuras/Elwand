"""File reading, globbing and content search for the agent.

Behaviour modelled on OpenCode's read/grep/glob tools:

* ``read`` reads a text file with 1-based line numbers, paging with
  offset/limit (max 2000 lines / 50 KB, lines clipped at 2000 chars), lists a
  directory one entry per line (subdirectories get a trailing ``/``), rejects
  binary files and reports image metadata. Invalid UTF-8 is an error.
* ``grep`` searches file contents with a regular expression (optional include
  glob and match limit), skipping binary files.
* ``glob`` lists files matching a pattern (``*``, ``?``, ``**``) under a root.

Pure standard library (no ripgrep dependency). Path resolution is the caller's
job (:mod:`src.permissions`); these helpers only touch the path they are given.
"""

import fnmatch
import glob as _glob
import os
import re
import stat
import time

MAX_READ_LINES = 2_000
MAX_READ_BYTES = 50 * 1024
MAX_LINE_LENGTH = 2_000
MAX_MEDIA_BYTES = 20 * 1024 * 1024
MAX_MATCHES = 100
MAX_GLOB_RESULTS = 100
MAX_GREP_LINE = 300
GREP_TIME_BUDGET = 2.5
MAX_GREP_FILE_BYTES = 10 * 1024 * 1024
MAX_GLOB_FILES = 50_000

_SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__",
    ".venv", "venv", ".tox", ".mypy_cache", ".pytest_cache",
}

_BINARY_EXTENSIONS = {
    ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar",
    ".exe", ".dll", ".so", ".dylib", ".class", ".jar", ".war",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".odt", ".ods", ".odp", ".bin", ".dat", ".obj", ".o",
    ".a", ".lib", ".wasm", ".pyc", ".pyo", ".pdf",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico",
    ".mp3", ".mp4", ".avi", ".mov", ".mkv", ".woff", ".woff2",
    ".ttf", ".otf", ".eot", ".sqlite", ".db", ".pcap", ".pcapng",
}

_IMAGE_MIMES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF8", "image/gif"),
)


class FileSearchError(Exception):
    """Raised for unreadable/binary/out-of-range files with a model-facing text."""


def _clip_line(text):
    if len(text) > MAX_LINE_LENGTH:
        return text[:MAX_LINE_LENGTH] + f"... (line truncated to {MAX_LINE_LENGTH} chars)"
    return text


def _image_mime(sample):
    for prefix, mime in _IMAGE_MIMES:
        if sample.startswith(prefix):
            return mime
    if sample.startswith(b"RIFF") and sample[8:12] == b"WEBP":
        return "image/webp"
    return None


def _looks_binary(path, sample):
    ext = os.path.splitext(path)[1].lower()
    if ext in _BINARY_EXTENSIONS:
        return True
    if not sample:
        return False
    non_printable = 0
    for byte in sample:
        if byte == 0:
            return True
        if byte < 9 or 13 < byte < 32:
            non_printable += 1
    return non_printable / len(sample) > 0.3


def _sample(path, size=4096):
    try:
        with open(path, "rb") as f:
            return f.read(size)
    except OSError as e:
        raise FileSearchError(f"Cannot read {path}: {e}")


def _decode(raw, path):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise FileSearchError(f"File is not valid UTF-8: {path}")


def _iter_lines(path):
    """Yield (text, hard_truncated) lines, never loading a whole huge line."""
    try:
        f = open(path, "rb")
    except OSError as e:
        raise FileSearchError(f"Cannot read {path}: {e}")
    with f:
        while True:
            try:
                raw = f.readline(MAX_LINE_LENGTH * 4 + 1)
            except OSError as e:
                raise FileSearchError(f"Cannot read {path}: {e}")
            if not raw:
                return
            hard = False
            if not raw.endswith(b"\n") and len(raw) > MAX_LINE_LENGTH * 4:
                # Drop the rest of this oversized line.
                while True:
                    chunk = f.readline(64 * 1024)
                    if not chunk or chunk.endswith(b"\n"):
                        break
                hard = True
            if b"\x00" in raw:
                raise FileSearchError(f"Cannot read binary file: {path}")
            text = _decode(raw, path).rstrip("\n")
            if text.endswith("\r"):
                text = text[:-1]
            yield text, hard


def file_kind(path):
    """Return 'file' or 'directory' (raising for anything else)."""
    try:
        st = os.stat(path)
    except OSError as e:
        raise FileSearchError(f"Cannot access {path}: {e}")
    if stat.S_ISDIR(st.st_mode):
        return "directory"
    if stat.S_ISREG(st.st_mode):
        return "file"
    raise FileSearchError(f"Cannot read {path}: not a regular file or directory")


def read_file(path, offset=1, limit=None):
    """Read a text file with OpenCode-style paging and line numbering."""
    try:
        size = os.stat(path).st_size
    except OSError as e:
        raise FileSearchError(f"Cannot read {path}: {e}")
    sample = _sample(path)
    mime = _image_mime(sample)
    if mime:
        if size > MAX_MEDIA_BYTES:
            raise FileSearchError(
                f"Media exceeds {MAX_MEDIA_BYTES // (1024 * 1024)} MB ingestion limit: {path}")
        return (f"<path>{path}</path>\n<type>file</type>\n"
                f"Image read successfully ({mime}, {size} bytes). Elwand cannot display "
                "image attachments; use this as a file reference.")
    if _looks_binary(path, sample):
        raise FileSearchError(f"Cannot read binary file: {path}")

    offset = max(1, int(offset or 1))
    limit = min(max(1, int(limit or MAX_READ_LINES)), MAX_READ_LINES)

    lines = []
    used = 0
    last = 0
    seen = 0
    more = False
    capped = False
    for number, (text, hard) in enumerate(_iter_lines(path), 1):
        seen = number
        if number < offset:
            continue
        if len(lines) >= limit:
            more = True
            break
        rendered = f"{number}: {_clip_line(text)}"
        nbytes = len(rendered.encode("utf-8")) + 1
        if lines and used + nbytes > MAX_READ_BYTES:
            capped = True
            more = True
            break
        lines.append(rendered)
        used += nbytes
        last = number

    if not lines and offset > 1:
        raise FileSearchError(
            f"Offset {offset} is out of range for this file ({seen} lines)")

    out = [f"<path>{path}</path>", "<type>file</type>", "<content>", ""]
    out.extend(lines)
    out.append("")
    if capped:
        out.append(f"(Output capped at {MAX_READ_BYTES // 1024} KB. Showing lines "
                   f"{offset}-{last}. Use offset={last + 1} to continue.)")
    elif more:
        out.append(f"(Showing lines {offset}-{last}. Use offset={last + 1} to continue.)")
    else:
        out.append(f"(End of file - total {seen} lines)")
    out.append("</content>")
    return "\n".join(out)


def list_directory(path, offset=1, limit=None):
    """List a directory (directories first, trailing slash), paginated."""
    try:
        names = os.listdir(path)
    except OSError as e:
        raise FileSearchError(f"Cannot list {path}: {e}")
    entries = []
    for name in names:
        full = os.path.join(path, name)
        try:
            st = os.stat(full)
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode):
            entries.append((name + "/", name.lower(), 0))
        elif stat.S_ISREG(st.st_mode):
            entries.append((name, name.lower(), 1))
    entries.sort(key=lambda item: (item[2], item[1]))
    visible = [item[0] for item in entries]

    offset = max(1, int(offset or 1))
    limit = min(max(1, int(limit or MAX_READ_LINES)), MAX_READ_LINES)
    start = offset - 1
    selected = visible[start:start + limit]
    truncated = start + len(selected) < len(visible)

    out = [f"<path>{path}</path>", "<type>directory</type>", "<entries>"]
    out.extend(selected)
    if truncated:
        out.append(f"(Showing {len(selected)} of {len(visible)} entries. Use 'offset' "
                   f"parameter to read beyond entry {offset + len(selected)})")
    else:
        out.append(f"({len(visible)} entries)")
    out.append("</entries>")
    return "\n".join(out)


def _iter_files(root):
    if os.path.isfile(root):
        yield root
        return
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        for name in files:
            yield os.path.join(current, name)


def grep(pattern, root, include=None, limit=None):
    """Regex content search (OpenCode-style output), skipping binary files."""
    try:
        regex = re.compile(pattern)
    except re.error as e:
        raise FileSearchError(f"Invalid regex: {e}")
    limit = min(max(1, int(limit or MAX_MATCHES)), MAX_MATCHES)
    if os.path.isdir(root):
        base = root
    else:
        base = os.path.dirname(root) or "."
    deadline = time.monotonic() + GREP_TIME_BUDGET

    rows = []
    truncated = False
    for path in _iter_files(root):
        if time.monotonic() > deadline:
            truncated = True
            break
        name = os.path.basename(path)
        rel = os.path.relpath(path, base)
        if include and not (fnmatch.fnmatch(name, include)
                            or fnmatch.fnmatch(rel, include)):
            continue
        try:
            if os.path.getsize(path) > MAX_GREP_FILE_BYTES:
                continue
            sample = _sample(path, 2048)
        except (OSError, FileSearchError):
            continue
        if _looks_binary(path, sample):
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                for number, line in enumerate(f, 1):
                    if not regex.search(line):
                        continue
                    text = line.rstrip("\n").rstrip("\r")
                    if len(text) > MAX_GREP_LINE:
                        text = text[:MAX_GREP_LINE] + "..."
                    rows.append((path, number, text))
                    if len(rows) >= limit:
                        truncated = True
                        break
        except OSError:
            continue
        if truncated:
            break

    if not rows:
        return "No files found"
    out = [f"Found {len(rows)} matches"
           + (" (more matches available)" if truncated else "")]
    current = None
    for path, number, text in rows:
        if path != current:
            if current is not None:
                out.append("")
            current = path
            out.append(f"{path}:")
        out.append(f"  Line {number}: {text}")
    if truncated:
        out.append("")
        out.append("(Results truncated. Consider using a more specific path or pattern.)")
    return "\n".join(out)


def glob_files(pattern, root, limit=None):
    """List files matching a glob pattern under ``root`` (absolute paths)."""
    pattern = (pattern or "").strip()
    if not pattern:
        raise FileSearchError("Missing pattern.")
    limit = min(max(1, int(limit or MAX_GLOB_RESULTS)), MAX_GLOB_RESULTS)
    if os.path.isabs(pattern):
        matches = _glob.glob(pattern, recursive=True)
    else:
        matches = _glob.glob(os.path.join(root, pattern), recursive=True)
    files = []
    for path in matches:
        if os.path.isfile(path):
            files.append(os.path.abspath(path))
        if len(files) >= MAX_GLOB_FILES:
            break
    files = sorted(set(files))
    truncated = len(files) > limit
    shown = files[:limit]
    if not shown:
        return "No files found"
    out = list(shown)
    if truncated:
        out.append("")
        out.append(f"(Results are truncated: showing first {limit} results. "
                   "Consider using a more specific path or pattern.)")
    return "\n".join(out)
