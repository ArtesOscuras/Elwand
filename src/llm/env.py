"""Environment information appended to agent/consultor system prompts.

Pure stdlib (no tkinter). The ``<env>`` block mirrors the one OpenCode sends
(working directory, platform and date; the git fields are only included for the
``op-big-pickle`` provider, which requires the OpenCode-shaped block). The
workspace listing is Elwand-specific and bounded: it lists the working
directory and its immediate subdirectories, at most 20 entries per directory,
and says how many more there are.
"""

import datetime
import os
import sys

MAX_PER_DIR = 20
MAX_DIRS = 20
MAX_LISTING_LINES = 200
MAX_LISTING_BYTES = 12 * 1024


def working_directory():
    """Absolute path of the active session working directory."""
    try:
        from src.elwand_paths import workingdirectory
        return str(workingdirectory())
    except Exception:
        try:
            return os.getcwd()
        except OSError:
            return os.sep


def platform_name():
    return {
        "darwin": "darwin",
        "linux": "linux",
        "win32": "win32",
    }.get(sys.platform, sys.platform)


def today():
    return datetime.datetime.now().strftime("%a %b %d %Y")


def is_git_repo(path):
    """True when ``path`` or one of its parents contains a .git directory."""
    probe = os.path.abspath(path)
    while True:
        try:
            if os.path.isdir(os.path.join(probe, ".git")):
                return True
        except OSError:
            return False
        parent = os.path.dirname(probe)
        if parent == probe:
            return False
        probe = parent


def _entries(path):
    """Sorted (name, is_dir) entries; directories first, case-insensitive."""
    try:
        with os.scandir(path) as it:
            items = []
            for entry in it:
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    is_dir = False
                items.append((entry.name, is_dir))
    except OSError:
        return []
    items.sort(key=lambda item: (not item[1], item[0].lower(), item[0]))
    return items


def _name(name, is_dir):
    clean = str(name).replace("\n", " ").replace("\r", " ")
    return clean + ("/" if is_dir else "")


def workspace_listing(root, max_per_dir=MAX_PER_DIR, max_dirs=MAX_DIRS,
                      max_lines=MAX_LISTING_LINES):
    """Bounded listing of ``root`` and its immediate subdirectories."""
    lines = ['Workspace files (max %d per directory; "..." means more):'
             % max_per_dir]
    top = _entries(root)
    shown = top[:max_per_dir]
    lines.append("./")
    for name, is_dir in shown:
        lines.append("  " + _name(name, is_dir))
    if len(top) > max_per_dir:
        lines.append("  ... (%d more)" % (len(top) - max_per_dir))
    dirs = [name for name, is_dir in shown if is_dir][:max_dirs]
    for directory in dirs:
        if len(lines) >= max_lines:
            lines.append("... (listing truncated)")
            break
        sub = _entries(os.path.join(root, directory))
        lines.append(directory + "/")
        if not sub:
            lines.append("  (empty)")
            continue
        for name, is_dir in sub[:max_per_dir]:
            lines.append("  " + _name(name, is_dir))
        if len(sub) > max_per_dir:
            lines.append("  ... (%d more)" % (len(sub) - max_per_dir))
        if len(lines) >= max_lines:
            lines.append("... (listing truncated)")
            break
    text = "\n".join(lines)
    if len(text.encode("utf-8", "replace")) > MAX_LISTING_BYTES:
        text = text.encode("utf-8", "replace")[:MAX_LISTING_BYTES]
        text = text.decode("utf-8", "ignore")
        if "\n" in text:
            text = text.rsplit("\n", 1)[0]
        text += "\n... (listing truncated)"
    return text


def env_block(include_git=False, with_files=True):
    """Return the environment block (and, optionally, the workspace listing)."""
    cwd = working_directory()
    lines = ["<env>", "  Working directory: " + cwd]
    if include_git:
        lines.append("  Workspace root folder: " + cwd)
        lines.append("  Is directory a git repo: "
                     + ("yes" if is_git_repo(cwd) else "no"))
    lines.append("  Platform: " + platform_name())
    lines.append("  Today's date: " + today())
    lines.append("</env>")
    block = "\n".join(lines)
    if with_files:
        block += "\n\n" + workspace_listing(cwd)
    return block


def apply_env(system_prompt, include_git=False, with_files=True):
    """Append the environment block unless the prompt already has one."""
    if "<env>" in (system_prompt or ""):
        return system_prompt
    block = env_block(include_git=include_git, with_files=with_files)
    if system_prompt:
        return system_prompt.rstrip() + "\n\n" + block
    return block
