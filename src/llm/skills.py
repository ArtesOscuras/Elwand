"""Bundled skills, grouped by category, injected into the system prompt.

Layout (inside the package, next to ``lst/`` and ``rules/``)::

    src/skills/
      web/
        _category.md            (optional: name / order)
        web-surface/
          SKILL.md
        api-auth.md
      active-directory/
        ad-enum/SKILL.md

Each ``SKILL.md`` may start with a small frontmatter block::

    ---
    name: web-surface
    description: Map the web attack surface.
    ---

No third-party YAML parser is used, and the module stays free of tkinter so
the LLM client can render the prompt from a worker thread.
"""

import os
import re
import time

_ENV_OVERRIDE = "ELWAND_SKILLS_DIR"
_SKILL_FILE = "SKILL.md"
_CATEGORY_FILE = "_category.md"

_MAX_SKILL_BYTES = 24 * 1024
_MAX_TOTAL_BYTES = 96 * 1024
_CACHE_TTL = 3.0

_FRONT_RE = re.compile(r"^\s*---\s*\n(.*?)\n---\s*\n?", re.DOTALL)

_cache = {"signature": None, "ts": 0.0, "skills": []}


def skills_dir():
    override = os.environ.get(_ENV_OVERRIDE)
    if override:
        return override
    from src.elwand_paths import skills_dir as _dir
    return str(_dir())


def _read(path, limit=None):
    try:
        with open(path, "r", errors="replace") as f:
            return f.read(limit) if limit else f.read()
    except OSError:
        return ""


def parse_frontmatter(text):
    """Return ``(meta, body)``; ``meta`` is a flat dict of strings."""
    meta = {}
    body = text or ""
    match = _FRONT_RE.match(body)
    if not match:
        return meta, body
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower()
        if not key:
            continue
        meta[key] = value.strip().strip('"').strip("'")
    return meta, body[match.end():].lstrip("\n")


def category_label(slug):
    return " ".join(part.capitalize()
                    for part in re.split(r"[-_\s]+", slug) if part) or slug


def _clip(text, max_bytes):
    raw = text.encode("utf-8", errors="replace")
    if len(raw) <= max_bytes:
        return text
    return (raw[:max_bytes].decode("utf-8", errors="ignore").rstrip()
            + "\n\n[... skill truncated]")


def _signature(root):
    items = []
    if not os.path.isdir(root):
        return ()
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            if name != _SKILL_FILE and not name.lower().endswith(".md"):
                continue
            path = os.path.join(base, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            items.append((os.path.relpath(path, root), st.st_mtime_ns,
                          st.st_size))
    return tuple(items)


def _entry(category, label, order, path, fallback_name):
    raw = _read(path)
    meta, body = parse_frontmatter(raw)
    name = (meta.get("name") or fallback_name or "").strip()
    if not name:
        return None
    description = (meta.get("description") or "").strip()
    if not description:
        for line in body.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                description = line
                break
    return {
        "category": category,
        "category_label": label,
        "order": order,
        "key": f"{category}/{name}",
        "name": name,
        "description": description,
        "path": path,
        "body": body.strip(),
    }


def _discover(root):
    skills = []
    if not os.path.isdir(root):
        return skills
    for category in sorted(os.listdir(root)):
        category_dir = os.path.join(root, category)
        if category.startswith(".") or not os.path.isdir(category_dir):
            continue
        label = None
        order = float("inf")
        cat_file = os.path.join(category_dir, _CATEGORY_FILE)
        if os.path.isfile(cat_file):
            meta, _ = parse_frontmatter(_read(cat_file))
            label = (meta.get("name") or "").strip() or None
            try:
                order = float(meta.get("order", "inf"))
            except (TypeError, ValueError):
                order = float("inf")
        label = label or category_label(category)
        for name in sorted(os.listdir(category_dir)):
            path = os.path.join(category_dir, name)
            if os.path.isdir(path):
                skill_file = os.path.join(path, _SKILL_FILE)
                if not os.path.isfile(skill_file):
                    continue
                entry = _entry(category, label, order, skill_file, name)
            elif name.lower().endswith(".md") and name != _CATEGORY_FILE \
                    and not name.startswith("."):
                entry = _entry(category, label, order, path,
                               os.path.splitext(name)[0])
            else:
                continue
            if entry:
                skills.append(entry)
    skills.sort(key=lambda s: (s["order"], s["category_label"].lower(),
                               s["name"].lower()))
    return skills


def discover():
    """All skills (enabled or not) sorted by category order then name."""
    root = skills_dir()
    now = time.time()
    signature = _signature(root)
    if (_cache["signature"] == signature
            and now - _cache["ts"] < _CACHE_TTL):
        return list(_cache["skills"])
    skills = _discover(root)
    _cache.update({"signature": signature, "ts": now, "skills": skills})
    return list(skills)


def _state():
    try:
        from src import settings
        state = settings.get("skills", {})
        return dict(state) if isinstance(state, dict) else {}
    except Exception:
        return {}


def is_enabled(skill):
    # Skills start disabled; only the Skills view (or settings.json) enables
    # them explicitly.
    return bool(_state().get(skill["key"], False))


def is_enabled_key(key):
    return bool(_state().get(key, False))


def set_enabled(key, enabled):
    try:
        from src import settings
        state = _state()
        state[key] = bool(enabled)
        settings.set("skills", state)
        settings.save()
        return True
    except Exception:
        return False


def categories():
    """``[(label, [skills...])]`` preserving the discovery order."""
    groups = []
    for skill in discover():
        if not groups or groups[-1][0] != skill["category_label"]:
            groups.append((skill["category_label"], []))
        groups[-1][1].append(skill)
    return groups


def active_skills():
    return [s for s in discover() if is_enabled(s)]


def render_prompt():
    """Markdown block for the system prompt ('' when nothing is enabled)."""
    skills = active_skills()
    if not skills:
        return ""
    lines = ["## Skills (apply when relevant)"]
    used = 0
    current_category = None
    for skill in skills:
        body = _clip(skill["body"], _MAX_SKILL_BYTES)
        size = len((skill["name"] + skill["description"] + body)
                   .encode("utf-8", errors="replace"))
        if used + size > _MAX_TOTAL_BYTES:
            lines.append("\\n[... remaining skills omitted (size limit)]")
            break
        used += size
        if skill["category_label"] != current_category:
            current_category = skill["category_label"]
            lines.append("")
            lines.append(f"### {current_category}")
        lines.append("")
        description = f" — {skill['description']}" if skill["description"] else ""
        lines.append(f"#### {skill['name']}{description}")
        lines.append(f"Path: {os.path.dirname(skill['path'])}")
        lines.append("")
        lines.append(body)
    return "\n".join(lines).strip()
