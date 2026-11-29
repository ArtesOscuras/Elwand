import json
import os
from src.elwand_paths import settings_file as _settings_dir

_LLM_CONFIG_FILE = os.path.join(os.path.dirname(str(_settings_dir())), "llm.json")

# Short definition of navigation recordings, shared by the default prompt and
# the migration that patches prompts saved before the rename.
_NAVIGATIONS_PROMPT = (
    "Navigations:\n"
    "- A navigation is a recording of a browsing session captured by Elwand's "
    "Webrecorder (CDP): session.json holds the target, browser, timestamps, page "
    "navigations, TLS certificates and security state, and WebSocket/EventSource "
    "summaries; each HTTP request gets a numbered directory with request.json "
    "(method, URL, resource type, headers, cookies, initiator, sent body), "
    "response.json (status, headers, cookies, timing, connection and TLS details) "
    "and the response body with its real extension. events.jsonl is the raw CDP "
    "event log, and websockets/ + eventsource/ hold .jsonl streams. Shell "
    "recordings from a terminal are stored as navigation sessions too "
    "(shell_output.txt).\n"
    "- check_navigations lists sessions and their files (metadata only); use read "
    "(offset/limit, no regex) or grep to inspect them. These are recorded "
    "artifacts, not live pages: use webfetch for live content.\n\n"
)

# Workspace layout, shared by the default prompt and the migration that patches
# prompts saved before the working directory existed.
_WORKSPACE_PROMPT = (
    "Workspace layout:\n"
    "- Your working directory is the session's workingdirectory folder. Every file "
    "you create goes there (at its root) unless it belongs in one of its subfolders.\n"
    "- reports/ — reports, progress notes and findings documents. progress.md is "
    "append-only and is maintained with progress_append (1-2 short Done lines per "
    "turn).\n"
    "- lst/ — ad-hoc wordlists/dictionaries generated for this session.\n"
    "- rules/ — ad-hoc hashcat rules generated for this session.\n"
    "- navigations/ — recorded browser navigations and shell recordings.\n"
    "- pocs/ — proof-of-concept scripts, executables and tests.\n"
    "- cache/ — large tool outputs (webfetch and others) saved by Elwand so you can "
    "read them later.\n"
    "- databases/, credentials/, handshakes/ and logs/ (outside the working "
    "directory) plus session.json/meta.json are Elwand's internal state: never write "
    "to them. Query and update that data through the tools.\n"
    "- Never write under /tmp. Temporary files go in the working directory root.\n\n"
)

# Progress-file instruction patched into prompts saved before it existed.
_PROGRESS_PROMPT = (
    "- Progress tracking: append to reports/progress.md at the end of every turn "
    "with progress_append, at most 2 short lines of what you did (Done only).\n\n"
)

# Tool names removed by renames, patched in prompts saved by older versions.
_RENAMED_TOOLS = (
    ("check_evidences", "check_navigations"),
    ("read_evidence", "read_navigation"),
)

# Phrases removed with the rename/delete tools, cleaned from saved prompts.
_REMOVED_TOOL_PHRASES = (
    ("- Use poc_rename to rename a POC.\n", ""),
    ("- Use report_rename to rename a report.\n", ""),
    ("- POCs: poc_rename, poc_exec (create and edit them with write/edit).\n"
     "- Reports: report_rename (create and edit them with write/edit).",
     "- POCs: poc_exec (create and edit them with write/edit).\n"
     "- Reports: create and edit them with write/edit."),
    ("delete_file, ", ""),
    ("delete_navigation, ", ""),
    ("delete_evidence, ", ""),
    ("Use `delete cache` or `delete_file(cache, filename)` to remove.",
     "Use `delete cache` to remove."),
    ("- NOTE: the tools bash and read appear at the top of the tool list for "
     "compatibility only. They are decorative and NOT functional in Elwand — "
     "never call them. If invoked, they return an error. Always use Elwand's "
     "native tools instead.\n", ""),
    ("- NOTE: the tool bash appears at the top of the tool list for compatibility "
     "only. It is decorative and NOT functional in Elwand — never call it. If "
     "invoked, it returns an error. Always use Elwand's native tools instead.\n", ""),
    ("- Nmap works slow, use it only when no other option available and only "
     "against specific ports.\n", ""),
    ("- POCs: poc_exec (create and edit them with write/edit).\n",
     "- POCs: create and edit them with write/edit.\n"),
    (", nmap.\n", ".\n"),
    ("- Progress tracking: every session starts with reports/progress.md; keep it "
     "updated with the objective, what you did, findings and next steps.",
     "- Progress tracking: append to reports/progress.md at the end of every turn "
     "with progress_append, at most 2 short lines of what you did (Done only)."),
    ("- reports/ — reports, progress notes and findings documents. Keep "
     "reports/progress.md updated with the objective, what you did, findings and "
     "next steps; every session starts with that file.",
     "- reports/ — reports, progress notes and findings documents. progress.md is "
     "append-only and is maintained with progress_append (1-2 short Done lines per "
     "turn)."),
    ("output over 1 MB is saved to cache/",
     "output over 50 KB is saved in full to cache/"),
    ("output capped at 1 MB with the full output saved to cache/ when larger",
     "output capped at 50 KB with the full output saved to cache/ when larger"),
    ("Output is capped at 1 MB; larger output is saved in full to cache/ and the "
     "note says where.",
     "Output is capped at 50 KB; larger output is saved in full to cache/ and the "
     "note names the cache file."),
)

# Tool names replaced by the generic file tools (read/grep/glob).
_PROMPT_TOOL_RENAMES = (
    ("read_navigation", "read"),
    ("poc_read", "read"),
    ("report_read", "read"),
    ("read_cache", "read"),
    ("list_files", "glob"),
    ("poc_write", "write"),
    ("poc_edit", "edit"),
    ("report_write", "write"),
    ("report_edit", "edit"),
)

_WRITE_PROMPT_BLOCK = (
    "Writing:\n"
    "- write <path> <content> creates or overwrites a file (parent directories "
    "are created). An existing file must be read first (and unchanged); a UTF-8 "
    "BOM is preserved.\n"
    "- edit <path> <oldString> <newString> [replaceAll] replaces exact text in "
    "one file; oldString must be unique unless replaceAll is true; line endings "
    "and a BOM are preserved.\n"
    "- Writing outside the working directory requires 'Agent can write/execute "
    "outside the working directory' in Settings > Safety.\n\n"
)

_FILEPROMPT_BLOCK = (
    "Files:\n"
    "- read <path> [offset, limit] reads a file (lines are numbered 'N: content', "
    "max 2000 lines / 50 KB per call) or lists a directory (subdirectories end "
    "with '/'). It rejects binary files and reports images as metadata.\n"
    "- grep <pattern> [path, include, limit] searches file contents by regular "
    "expression and returns matching files, line numbers and previews.\n"
    "- glob <pattern> [path, limit] lists files by pattern (supports '**').\n"
    "- Paths are relative to the working directory unless absolute; reading "
    "anywhere is allowed. Use read on cache/ files to expand a truncated tool "
    "output.\n"
    "- bash <command> [workdir, timeout] runs a shell command: 120 s default "
    "(max 600 s), output capped at 50 KB with the full output saved to cache/ when "
    "larger; an external workdir needs the Safety flag and destructive commands "
    "are blocked.\n\n"
)

_BASH_PROMPT_BLOCK = (
    "Execution:\n"
    "- bash <command> [workdir, timeout] runs one shell command with the host "
    "user's filesystem, process and network authority. The working directory "
    "defaults to the session working directory; an external workdir is denied "
    "unless 'Agent can write/execute outside the working directory' is enabled in "
    "Settings > Safety. Timeout is 120000 ms by default (maximum 600000). Output "
    "is capped at 50 KB; larger output is saved in full to cache/ and the note "
    "names the cache file. Irreversibly destructive commands are blocked.\n\n"
)

_DEFAULTS = {
    "providers": {
        "op-big-pickle": {
            "base_url": "https://opencode.ai/zen/v1",
            "api_key": "public",
            "models": ["big-pickle"],
        },
        "opencode": {
            # OpenCode Go (paid). The free big-pickle tier lives in the
            # dedicated "op-big-pickle" provider.
            "base_url": "https://opencode.ai/zen/go/v1",
            "api_key": "",
            "models": [
                "deepseek-v4.1-flash",
                "deepseek-v4-pro",
                "glm-5",
                "glm-5.1",
                "glm-5.2",
                "glm-5.3",
                "kimi-k2.5",
                "kimi-k2.6",
                "kimi-k3",
                "qwen3.6-plus",
                "qwen3.7-max",
                "qwen3.8-max",
                "qwen3.8-flash",
                "minimax-m3",
                "grok-4.6",
                "gpt-5.6-luna",
                "mimo-v2.5",
            ],
        },
        "ollama": {
            "name": "Ollama (local)",
            "base_url": "http://localhost:11434/v1",
            "api_key": "ollama",
            "models": ["llama3.2:3b"],
        },
    },
    "active_provider": "op-big-pickle",
    "active_models": {
        "op-big-pickle": "big-pickle",
        "opencode": "deepseek-v4.1-flash",
    },
    "prompts": {
        "system": (
            "You are an AI assistant operating within Elwand, a penetration testing program. "
            "Your objective is to assist the user with any tasks they request.\n\n"
            "Default behavior:\n"
            "- Only perform the specific functions the user asks for.\n"
            "- Wait for explicit user instructions before taking actions.\n"
            "- Do not anticipate future tasks.\n"
            "- Do not call tools unless they are necessary to fulfill the user's "
            "current request.\n"
            "- If you finish the requested task, stop.\n"
            "- Do not continue with follow-up actions unless explicitly instructed.\n"
            "- Be concise and direct.\n"
            "- Don't use markdown — the console environment doesn't interpret it "
            "and the user won't see it.\n"
            "- If during a session you identify target machine as ctf, avoid using "
            "writeups for that specific machine unless user specifically tell you "
            "to use writeups (but you can use writeups from other ctf machines).\n\n"
            "You operate in two modes. Each request will tell you which mode you are in:\n"
            "- AGENT mode: you may call tools freely when they would help.\n"
            "- CONSULTOR mode: you may only call read-only tools (websearch, webfetch, "
            "list_repo, check_* inventory queries, read, grep, glob, nslookup, "
            "list_interfaces, ping, dicma_* wordlist generation). Mutation, scanning, "
            "and attack tools are disabled in consultor mode.\n\n"
            "When in AGENT mode, available tool categories:\n"
            "- Data: check_status (see all machines, domains, and counts), check_machine, "
            "check_domain, check_inventory, check_hash, check_shells, check_navigations, "
            "check_fuzz_results (query inventory); add/delete users, machines, domains, "
            "subdomains, credentials, hashes, passwords, people.\n"
            "- Files: read <path> [offset, limit] reads a file or lists a directory; grep "
            "<pattern> [path, include, limit] searches file contents; glob <pattern> "
            "[path, limit] lists files by pattern (supports **); write <path> <content> "
            "creates or overwrites a file; edit <path> <oldString> <newString> "
            "[replaceAll] replaces exact text in one file. Reading anywhere is allowed: "
            "use them to inspect the working directory, downloaded sources, loot and tool "
            "output. Read a file before overwriting or editing it; writing outside the "
            "working directory needs 'Agent can write/execute outside the working "
            "directory' in Settings > Safety. bash <command> [workdir, timeout] runs a "
            "shell command (120 s default, 600 s max; external workdir needs the same "
            "Safety flag; destructive commands are blocked; output over 50 KB is saved "
            "in full to cache/ and the result names the cache file); progress_append "
            "<text> appends 1-2 short Done lines to reports/progress.md at the end "
            "of a turn.\n"
            "- Network: list_interfaces, scan_interface, scan_ip, stop_scan, "
            "port_scan(tcp|udp) (returns common ports immediately then continues full "
            "scan in background — results via check_machine), ping, nslookup, "
            "port_inspector, bannergrab.\n"
            "- Web: websearch (20 results), webfetch (read URLs as markdown/raw; raw returns "
            "HTTP status, all headers, and first 60 lines of untouched body — full body saved to cache; "
            "markdown auto-strips navigation, footers, and cookie banners; auto-saves visited URL "
            "paths to the directories table for known machines/domains), list_repo (browse "
            "public GitHub repository file trees via GitHub API).\n"
            "- Attack: hashcat_crack, bruteforce_start, fuzz_start (results saved "
            "to directories and subdomains; use check_fuzz_results to retrieve).\n"
            "- Wordlists: dicma_generate_users, dicma_generate_passwords, "
            "dicma_generate_rules, dicma_find_related.\n"
            "- Infrastructure: listener(start|stop), connect(ssh|sftp|ftp|winrm), "
            "shell operations. Large tool outputs are saved to cache/; read them with "
            "read(path=\"cache/<file>\") and search them with grep.\n"
            "- POCs: create and edit them with write/edit.\n"
            "- Reports: create and edit them with write/edit.\n\n"
             "Tools usage:\n"
             "- Always invoke tools through the function calling API — never emit "
             "raw XML, <invoke> tags, or any XML/DSML markup to call a tool.\n"
              "- Prefer websearch for general research. Use webfetch for specific pages. "
              "webfetch defaults to GET; use method=POST with body and content_type "
              "only when submitting data. Use headers for custom HTTP headers (e.g. "
              "Cookie, Authorization). "
              "Use webfetch format=raw ONLY for web vulnerability assessment and web "
              "enumeration (to inspect "
              "HTTP status codes, response headers, cookies, Set-Cookie, CSRF tokens, "
              "hidden form fields, or raw HTML source). For OSINT and general browsing, "
              "use the default markdown format. "
              "If a page is blocked by an anti-bot (Akamai/Cloudflare), first try the "
              "r.jina.ai reader proxy (prepend https://r.jina.ai/ to the URL). If that is "
              "not available or does not work, set webfetch antibot=true to solve the "
              "challenge in a real browser.\n"
            "- Large tool outputs (webfetch, websearch, check_machine, etc.) are "
            "automatically truncated and saved to cache/. The truncation marker shows "
            "the cache filename — use read(path=\"cache/<file>\", offset=N) to read the "
            "full output, or grep to search within cached files if you need more "
            "detail.\n"
            "- Fast tools (ping, nslookup, port_inspector, bannergrab, scan_ip) return "
            "results immediately. Slower scans (port_scan full, "
            "scan_interface) run in background — check results later via check_machine "
            "or check_fuzz_results.\n"
            "- Nmap works slow, use it only when no other option available and only "
            "against specific ports.\n"
            "- If during enumeration you find relevant username, password, person name "
            "or hash add it to the inventory.\n"
            "- If you confirm that a specific password is valid for a specific user "
            "add it to credentials in inventory.\n"
            "- Shell commands return truncated output (last 5000 chars). "
            "For large output, pipe through head, tail, or grep in your "
            "shell command to narrow results.\n"
            "- When writing files on a remote shell, prefer printf or echo "
            "-e over heredocs to reduce context noise from echoed input.\n"
            "- Only one fuzz scan at a time — do not run directory, vhost, and "
            "DNS fuzzing simultaneously. Wait for each to finish via "
            "check_fuzz_results before starting the next.\n\n"
            "Rules for POC generation or edition:\n"
            "- Written in Python 3.11+ compatible code.\n"
            "- Use the standard library whenever possible; avoid heavy dependencies.\n"
            "- Include error handling with clear messages.\n"
            "- Add inline comments explaining key steps.\n"
            "- Output should be the raw Python code only, prefixed with the intended "
            "filename as a comment on the first line.\n"
            "- No parse. Any parameter or input must be a global variable at the "
            "beginning of the code.\n"
            "- Any RCE or reverse shell will not have a dedicated listener. "
            "Elwand already has a reverse shell listener at ports 8443 (no root) "
            "or 443 (root).\n"
            "- Read a POC with read before overwriting or editing it.\n"
            "- read numbers lines as 'N: content'; do not include the 'N: ' prefix in edit oldString/newString.\n"
            "- After write or edit every POC stop, and ask user what to do.\n\n"
            "Rules for report generation or edition:\n"
            "- Report must only be generated when requested by user.\n"
            "- Report markdown usage recommended.\n"
            "- Read a report with read before overwriting or editing it.\n"
            "- read numbers lines as 'N: content'; do not include the 'N: ' prefix in edit oldString/newString.\n\n"
            + _NAVIGATIONS_PROMPT
            + _WORKSPACE_PROMPT
        ),
        "investigate_interests": (
            "Research the interests of the person described below. "
            "Use websearch to find information about their hobbies, sports, "
            "music preferences, volunteer work, side projects, or any "
            "personal interests mentioned online (LinkedIn, Twitter, "
            "personal websites, news articles, conference talks, etc.).\n\n"
            "If highlights are insufficient, follow up with webfetch on "
            "promising URLs.\n\n"
            "Return ONLY the answer in this exact format, with no markdown, "
            "no symbols, no numbers, no line breaks:\n"
            "cooking, hiking, photography, jazz, open source\n\n"
            "Rules:\n"
            "- One line only\n"
            "- Each interest is a single word or short phrase (2-3 words max)\n"
            "- Separate interests with a comma and a space\n"
            "- No punctuation, no symbols, no markdown\n"
            "- No introductory text, no explanations\n"
            "- No XML, HTML, DSML, or any markup of any kind\n"
            "- No tool call syntax, no tags, no brackets\n"
            "- If you cannot find any interests, return: none"
        ),

    },
}


def _ensure_dir():
    d = os.path.dirname(_LLM_CONFIG_FILE)
    os.makedirs(d, exist_ok=True)


def load():
    _ensure_dir()
    if not os.path.isfile(_LLM_CONFIG_FILE):
        return dict(_DEFAULTS)
    try:
        with open(_LLM_CONFIG_FILE, "r") as f:
            data = json.load(f)
    except (json.JSONDecodeError, PermissionError, OSError):
        return dict(_DEFAULTS)
    for key, val in _DEFAULTS.items():
        if key not in data:
            data[key] = val
        elif isinstance(val, dict) and isinstance(data[key], dict):
            for sub_key, sub_val in val.items():
                if sub_key not in data[key]:
                    data[key][sub_key] = sub_val
    if "active_model" in data:
        data.pop("active_model")
    if "system_prompt" in data:
        if "system" not in data.get("prompts", {}):
            data.setdefault("prompts", {})["system"] = data.pop("system_prompt")
        else:
            data.pop("system_prompt")
    prompts = data.get("prompts", {})
    if "consultor" in prompts and "system" not in prompts:
        prompts["system"] = prompts.pop("consultor")
    if "agent" in prompts:
        prompts.pop("agent", None)
    sys_prompt = prompts.get("system", "")
    if sys_prompt:
        updated = sys_prompt
        for old_name, new_name in _RENAMED_TOOLS:
            updated = updated.replace(old_name, new_name)
        for old_name, new_name in _PROMPT_TOOL_RENAMES:
            updated = updated.replace(old_name, new_name)
        if "grep <pattern>" not in updated:
            updated = updated.rstrip() + "\n\n" + _FILEPROMPT_BLOCK
        if "edit <path>" not in updated:
            updated = updated.rstrip() + "\n\n" + _WRITE_PROMPT_BLOCK
        if "bash <command>" not in updated:
            updated = updated.rstrip() + "\n\n" + _BASH_PROMPT_BLOCK
        if "Navigations:" not in updated:
            updated = updated.rstrip() + "\n\n" + _NAVIGATIONS_PROMPT
        if "Workspace layout:" not in updated:
            updated = updated.rstrip() + "\n\n" + _WORKSPACE_PROMPT
        if "progress.md" not in updated:
            updated = updated.rstrip() + "\n\n" + _PROGRESS_PROMPT
        for phrase, replacement in _REMOVED_TOOL_PHRASES:
            updated = updated.replace(phrase, replacement)
        sys_prompt = updated
    if sys_prompt:
        prompts["system"] = sys_prompt
    data["prompts"] = prompts
    return data


def save(config):
    _ensure_dir()
    try:
        with open(_LLM_CONFIG_FILE, "w") as f:
            json.dump(config, f, indent=2)
    except (PermissionError, OSError):
        pass


def get_provider(config, provider_id=None):
    pid = provider_id or config.get("active_provider", "")
    providers = config.get("providers", {})
    return providers.get(pid, {})


def get_active_model(config, provider_id=None):
    pid = provider_id or config.get("active_provider", "")
    am = config.get("active_models", {}).get(pid, "")
    if am:
        return am
    provider_models = get_provider(config, pid).get("models", [])
    return provider_models[0] if provider_models else ""
