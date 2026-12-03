"""Agent tool definitions — OpenAI function calling schema + handlers."""

import os
import re
import tempfile

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": (
                "Execute one shell command string. It runs with the host user's "
                "filesystem, process and network authority; use it for tooling that "
                "has no dedicated Elwand tool. Each call runs in a fresh shell: 'cd', "
                "'export' and other environment changes do not persist between calls; "
                "use 'workdir' or chain commands with '&&'. Always include a clear 5-10 "
                "word description of what the command does. The working directory "
                "defaults to the session working directory; relative 'workdir' values "
                "resolve from it. An external workdir is denied unless 'Agent can "
                "write/execute outside the working directory' is enabled in Settings > "
                "Safety. Commands that are irreversibly destructive are blocked. Timeout "
                "in milliseconds (default 120000, maximum 600000). Output over 50 KB is "
                "saved in full to cache/ and the result gives you the cache filename to "
                "read or grep. HTTP(S) requests made by curl, wget or Python (requests, "
                "urllib, httpx, aiohttp, curl_cffi) and literal URLs in the "
                "command/output are recorded automatically in the inventory (host "
                "always; path when visible)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command string to execute"},
                    "description": {"type": "string", "description": "Clear, concise description of what this command does in 5-10 words, e.g. 'Lists files in current directory' or 'Shows working tree status'."},
                    "workdir": {"type": "string", "description": "Working directory (default: the session working directory; relative paths resolve from it)"},
                    "timeout": {"type": "integer", "description": "Timeout in milliseconds (default 120000, max 600000)"},
                },
                "required": ["command", "description"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": (
                "Read a file or directory from the local filesystem. Text lines are "
                "returned as '<line>: <content>' (up to 2000 lines / 50 KB per call; "
                "lines are clipped at 2000 characters). Use offset to continue a large "
                "file, and grep/glob to locate files. Directories are listed one entry "
                "per line with a trailing '/' for subdirectories. Binary files are "
                "rejected; images are reported with their MIME type and size (Elwand "
                "cannot display attachments). Relative paths resolve from the working "
                "directory; absolute paths anywhere are allowed."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filePath": {"type": "string", "description": "File or directory path (absolute, or relative to the working directory)"},
                    "offset": {"type": "integer", "description": "Line (or directory entry) to start from, 1-indexed (default 1)"},
                    "limit": {"type": "integer", "description": "Maximum lines/entries to return (default and max 2000)"},
                },
                "required": ["filePath"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep",
            "description": (
                "Search file contents with a regular expression. Returns matching file "
                "paths and line numbers with a bounded line preview. Use 'include' to "
                "filter by file glob (for example '*.js' or '*.{ts,tsx}') and 'limit' "
                "to bound matches (max 100). Binary files are skipped."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Regular expression to search for"},
                    "path": {"type": "string", "description": "File or directory to search (default: the working directory)"},
                    "include": {"type": "string", "description": "Only search files matching this glob, e.g. '*.py'"},
                    "limit": {"type": "integer", "description": "Maximum matches to return (default and max 100)"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "glob",
            "description": (
                "Find files by glob pattern (supports '**' recursion, for example "
                "'**/*.py'). Returns absolute paths; 'limit' bounds the result (max 100). "
                "Relative patterns resolve under 'path' (default: the working directory)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Glob pattern, e.g. '**/*.md'"},
                    "path": {"type": "string", "description": "Directory to search from (default: the working directory)"},
                    "limit": {"type": "integer", "description": "Maximum results (default and max 100)"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "description": (
                "Write content to a file (creates it and any missing parent directories). "
                "Prefer edit for existing files, and do NOT create new files unless the "
                "task requires it; do not create documentation/README files proactively. "
                "Relative paths resolve from the working directory; absolute paths inside "
                "it are accepted. Writing outside the working directory is denied unless "
                "'Agent can write/execute outside the working directory' is enabled in "
                "Settings > Safety. An existing file MUST be read with read first (and not "
                "changed since), otherwise the write is rejected. A UTF-8 BOM already "
                "present in the file is preserved."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filePath": {"type": "string", "description": "File path to write (absolute, or relative to the working directory)"},
                    "content": {"type": "string", "description": "Content to write to the file"},
                },
                "required": ["filePath", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit",
            "description": (
                "Replace exact text in one file. Relative paths resolve from the working "
                "directory; absolute paths inside it are accepted. Outside the working "
                "directory it is denied unless enabled in Settings > Safety. The file must "
                "exist and MUST be read with read first (and not changed since). oldString "
                "must match exactly, including whitespace and indentation, and must be "
                "unique unless replaceAll is true. The file's line endings and a UTF-8 BOM "
                "are preserved."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filePath": {"type": "string", "description": "File path to edit (absolute, or relative to the working directory)"},
                    "oldString": {"type": "string", "description": "Exact text to replace"},
                    "newString": {"type": "string", "description": "Replacement text, which must differ from oldString"},
                    "replaceAll": {"type": "boolean", "description": "Replace all exact occurrences of oldString (default false)"},
                },
                "required": ["filePath", "oldString", "newString"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "progress_append",
            "description": (
                "Append 1-2 short lines (Done only) to reports/progress.md at the end "
                "of a turn. Do not rewrite the file and do not use Goal/Next/headings; "
                "Elwand appends what you pass, capped at two lines."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "One or two short lines describing what was done (Done only)"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_user",
            "description": "Add a user to the inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {"type": "string", "description": "The username"},
                    "utype": {"type": "string", "enum": ["local", "domain"], "description": "User type"},
                    "machine": {"type": "string", "description": "Machine IP if local type"},
                    "domain": {"type": "string", "description": "Domain name if domain type"},
                    "origin": {"type": "string", "description": "How the user was found"},
                },
                "required": ["username"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_user",
            "description": "Delete a user from the inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {"type": "string", "description": "Username to delete"},
                },
                "required": ["username"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_machine",
            "description": "Add a machine (IP) to the network inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ip": {"type": "string", "description": "IPv4 address"},
                },
                "required": ["ip"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_domain",
            "description": "Add a domain to the inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "domain": {"type": "string", "description": "Domain name"},
                    "protocol": {"type": "string", "enum": ["http", "https"],
                                 "description": "Protocol the domain serves over (optional)."},
                },
                "required": ["domain"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_subdomain",
            "description": "Add a subdomain to an existing domain in the inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "domain": {"type": "string", "description": "Parent domain name (e.g. 'example.com')"},
                    "subdomain": {"type": "string", "description": "Full subdomain (e.g. 'admin.example.com')"},
                },
                "required": ["domain", "subdomain"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_machine",
            "description": "Get all known inventory info about a machine (IP, hostname, OS, ports, banners, web services, users, etc.).",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "Machine IP address or ID number (e.g. '192.168.1.100' or '5')",
                    },
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_domain",
            "description": "Get all known info about a domain (subdomains, directories, web services, associated machines).",
            "parameters": {
                "type": "object",
                "properties": {
                    "domain": {
                        "type": "string",
                        "description": "Domain name (e.g. 'example.com')",
                    },
                },
                "required": ["domain"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_inventory",
            "description": "List all inventory: users, credentials, passwords, hashes, people, tickets, dictionaries, rules, POCs. Not machines/domains — use check_machine/check_domain for those.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_status",
            "description": "Show current Elwand state: all machines, domains, and inventory counts (users, credentials, hashes, shells, recorded navigation sessions).",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_hash",
            "description": (
                "Get hash info. Without parameters: list all hashes (ID, type, "
                "truncated value). With hash_id: return full hash details "
                "(complete value, type, mode)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "hash_id": {"type": "integer", "description": "Specific hash ID to get full details"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_shells",
            "description": "List all shell sessions with ID, type, status, IP, ports, OS, and timestamps.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_navigations",
            "description": (
                "List recorded navigation sessions (metadata only — use read for "
                "file contents). A navigation session is a browsing session captured by "
                "Elwand's Webrecorder: session.json holds the target, browser, timestamps, "
                "page navigations, TLS certificates/security state, and WebSocket/EventSource "
                "summaries; each HTTP request gets a numbered directory with request.json "
                "(method, URL, resource type, headers, cookies, initiator, sent body), "
                "response.json (status, headers, cookies, timing, connection and TLS details) "
                "and the response body with its real extension. Shell recordings from a "
                "terminal are stored as navigation sessions too (session.json + "
                "shell_output.txt). Without 'name': list sessions (paginated). With 'name': "
                "list that session's files and request directories (paginated)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Optional session name. If set, list that session's files and request directories instead of listing sessions."},
                    "offset": {"type": "integer", "description": "1-indexed start (default 1)"},
                    "limit": {"type": "integer", "description": "Max entries (sessions default 20; request dirs default 60)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_fuzz_results",
            "description": (
                "Retrieve fuzz results for a machine (by IP or ID). "
                "Returns saved directories and subdomains. Use offset/limit to paginate."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "Machine IP address or ID number (e.g. '192.168.1.100' or '5')",
                    },
                    "offset": {"type": "integer", "description": "1-indexed entry to start from (default: 1)"},
                    "limit": {"type": "integer", "description": "Max entries per section (default: 60)"},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_credential",
            "description": "Add credential (username + password or NT hash). Auto-detects NT hash vs plaintext; computes NTLM for plaintext.",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {"type": "string", "description": "Username"},
                    "secret": {"type": "string", "description": "Password or 32-char NT hash"},
                },
                "required": ["username", "secret"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_hash",
            "description": "Add a hash entry to the hash inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "hash_type": {"type": "string", "description": "Hash type name (e.g. NTLM, MD5)"},
                    "hash_value": {"type": "string", "description": "The hash string"},
                    "hascat_mode": {"type": "string", "description": "Optional hashcat mode"},
                },
                "required": ["hash_type", "hash_value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_hash",
            "description": "Delete a hash from the inventory by ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "hash_id": {"type": "integer", "description": "Hash ID to delete"},
                },
                "required": ["hash_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_password",
            "description": "Add a password to the password inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "password": {"type": "string", "description": "The password string"},
                },
                "required": ["password"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_interfaces",
            "description": "List available network interfaces for scanning.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scan_interface",
            "description": "Scan the local network on a given interface, looking for machines. Use list_interfaces first to see available interfaces.",
            "parameters": {
                "type": "object",
                "properties": {
                    "iface": {"type": "string", "description": "Interface name, e.g. en0"},
                },
                "required": ["iface"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scan_ip",
            "description": "Scan a specific IP address to identify the machine (device type, OS, etc.).",
            "parameters": {
                "type": "object",
                "properties": {
                    "ip": {"type": "string", "description": "IPv4 address to scan"},
                },
                "required": ["ip"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stop_scan",
            "description": "Stop the active network scan if one is running.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "port_scan",
            "description": (
                "Scan TCP or UDP ports on an IP. Returns common ports immediately, "
                "then continues full scan in background — results via check_machine."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "method": {"type": "string", "enum": ["tcp", "udp"], "description": "TCP or UDP scan"},
                    "ip": {"type": "string", "description": "IPv4 address"},
                },
                "required": ["method", "ip"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ping",
            "description": "Ping an IP address to check if it's alive.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ip": {"type": "string", "description": "IPv4 address or hostname"},
                },
                "required": ["ip"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "nslookup",
            "description": "DNS lookup — resolve a hostname to IP addresses.",
            "parameters": {
                "type": "object",
                "properties": {
                    "host": {"type": "string", "description": "Hostname or domain to resolve"},
                },
                "required": ["host"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "port_inspector",
            "description": "Inspect a TCP port by sending service-specific probes and returning identified banners.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ip": {"type": "string", "description": "IPv4 address"},
                    "port": {"type": "integer", "description": "Port number (default 80)"},
                },
                "required": ["ip"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bannergrab",
            "description": (
                "Open a raw TCP connection to an IP and port, wait up to 2 seconds "
                "for a banner or response, and return whatever data is received. "
                "Use this to grab service banners without sending any probes."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ip": {"type": "string", "description": "IPv4 address"},
                    "port": {"type": "integer", "description": "Port number"},
                },
                "required": ["ip", "port"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_credential",
            "description": "Delete a credential by username.",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {"type": "string", "description": "Username of the credential"},
                },
                "required": ["username"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_machine",
            "description": "Delete a machine from the inventory by IP or ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Machine IP address or ID number"},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_endpoint",
            "description": "Manage the endpoints (paths) stored for a domain, subdomain or machine: add, delete or annotate. target is the exact host record (a registered domain/subdomain; an unknown host is auto-registered on add) or a machine IP/#id. path is normalized (leading '/', no trailing '/'); port and scheme are optional and inferred from each other (https->443, http->80, port->scheme). note sets/updates the comment; an empty note removes it. Deleting an endpoint also removes its note.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["add", "delete", "note"], "description": "add, delete or note."},
                    "target": {"type": "string", "description": "Domain/subdomain name, machine IP or #id."},
                    "path": {"type": "string", "description": "Endpoint path (e.g. /admin/login)."},
                    "port": {"type": "integer", "description": "Optional port (1-65535). Inferred from scheme when omitted."},
                    "scheme": {"type": "string", "enum": ["http", "https"], "description": "Optional scheme. Inferred from the port when omitted."},
                    "note": {"type": "string", "description": "Comment for action=note (empty removes it)."},
                },
                "required": ["action", "target", "path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_domain",
            "description": "Delete a domain from the inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "domain": {"type": "string", "description": "Domain name to delete"},
                },
                "required": ["domain"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_password",
            "description": "Delete a password from the inventory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "password": {"type": "string", "description": "The password to delete"},
                },
                "required": ["password"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "webfetch",
            "description": "Fetch a URL as markdown or raw. Default GET; use POST only with body+content_type. Markdown strips navigation/footers. Raw returns status, headers, and first 60 lines (full body in cache). Paginate with offset/limit. The host is registered in the inventory (and linked as a subdomain of its registered parent), and an existing path is stored under that host (with port/scheme).",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "The URL to fetch"},
                    "format": {"type": "string", "enum": ["markdown", "raw"], "description": "Output format (default: markdown). Raw: see status, headers, and raw HTML."},
                    "method": {"type": "string", "enum": ["GET", "POST"], "description": "HTTP method (default: GET). Use POST only when submitting form/JSON data."},
                    "body": {"type": "string", "description": "Request body for POST (form-encoded or JSON). Ignored if method is GET."},
                    "content_type": {"type": "string", "description": "Content-Type header for POST body (default: application/x-www-form-urlencoded). E.g. 'application/json'. Ignored for GET."},
                    "headers": {"type": "object", "description": "Extra HTTP headers as key:value pairs for GET or POST. E.g. {'Cookie': 'session=abc', 'Authorization': 'Bearer xyz'}. Optional."},
                    "offset": {"type": "integer", "description": "Line to start from (default: 1). Ignored for raw."},
                    "limit": {"type": "integer", "description": "Max lines to return (default: 500). Ignored for raw."},
                    "antibot": {"type": "boolean", "description": "If true, attempt to bypass anti-bot challenges (Akamai, Cloudflare) by solving them in a real browser."},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser",
            "description": "Drive a real Chromium browser (CDP) for JS-heavy sites, logins and multi-step flows. Open/goto a page, then run 'snapshot' to get a compact map of the page with element refs (e1, e2...), and interact by ref: click, fill, select, press. Use 'content' to read page text, 'find' to locate elements in a large page, 'eval' for custom JS, 'tabs' for tabs and 'screenshot' for an image. 'preload' installs an API collector (fetch/XHR/WS) before the page code runs and reloads; 'api_log' returns the captured calls. 'cookies' exports the browser session (including HttpOnly) as a ready Cookie header, or sets/deletes/clears cookies with full attributes. The browser is persistent (cookies/logins survive between turns) and requests are recorded in the inventory. Prefer webfetch for simple HTTP reads.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["open", "goto", "snapshot", "find", "content", "click", "fill", "type", "press", "select", "hover", "scroll", "back", "forward", "reload", "tabs", "eval", "preload", "api_log", "cookies", "screenshot", "status", "close"], "description": "Action to perform."},
                    "url": {"type": "string", "description": "URL for open/goto."},
                    "ref": {"type": "string", "description": "Element ref from snapshot (e.g. e12) for click/fill/select/hover."},
                    "selector": {"type": "string", "description": "CSS selector fallback when no ref is available (click/fill/select/hover)."},
                    "text": {"type": "string", "description": "For click/hover, visible text of the element; for fill/type/find, the text to enter or search."},
                    "value": {"type": "string", "description": "Option value for select."},
                    "key": {"type": "string", "description": "Key for press (Enter, Tab, Escape, ArrowDown, ...)."},
                    "js": {"type": "string", "description": "JavaScript expression for eval."},
                    "depth": {"type": "integer", "description": "Snapshot depth (default 6)."},
                    "tab": {"type": "string", "enum": ["list", "new", "select", "close"], "description": "Tabs sub-action (default list)."},
                    "index": {"type": "integer", "description": "Tab index for tabs select/close (default 0)."},
                    "path": {"type": "string", "description": "Screenshot path (default cache/browser_<ts>.png)."},
                    "scroll": {"type": "integer", "description": "Pixels to scroll (default 600)."},
                    "cookie_action": {"type": "string", "enum": ["get", "set", "delete", "clear"], "description": "Cookies sub-action (default get)."},
                    "cookies": {"type": "array", "description": "Cookies for set/delete: objects with name, value, domain, path, secure, httpOnly, sameSite (Strict|Lax|None), expires (Unix timestamp), url; or plain names for delete.", "items": {"type": "object", "properties": {"name": {"type": "string"}, "value": {"type": "string"}, "domain": {"type": "string"}, "path": {"type": "string"}, "secure": {"type": "boolean"}, "httpOnly": {"type": "boolean"}, "sameSite": {"type": "string"}, "expires": {"type": "number"}, "url": {"type": "string"}}, "required": ["name"]}},
                    "domain": {"type": "string", "description": "Cookie domain filter for cookies get/delete/clear (default: current page host)."},
                    "all": {"type": "boolean", "description": "cookies get: include every domain; cookies clear: wipe all browser cookies."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "websearch",
            "description": "Search the web and return results with title, URL, and snippet. Use this to find information about people, companies, or any topic.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query"},
                    "num_results": {"type": "integer", "description": "Number of results (default: 20)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_repo",
            "description": "List files and directories in a public GitHub repository using the GitHub REST API. No authentication needed for public repos.",
            "parameters": {
                "type": "object",
                "properties": {
                    "owner": {"type": "string", "description": "GitHub username or organization (e.g. 'torvalds')"},
                    "repo": {"type": "string", "description": "Repository name (e.g. 'linux')"},
                    "path": {"type": "string", "description": "Directory path inside the repo (default: root). Use to navigate subdirectories."},
                },
                "required": ["owner", "repo"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_person",
            "description": "Add a person (real human, employee, contact) to the people inventory. Use for OSINT-discovered individuals.",
            "parameters": {
                "type": "object",
                "properties": {
                    "first_name": {"type": "string", "description": "First name of the person"},
                    "last_name": {"type": "string", "description": "Last name(s) of the person"},
                    "company": {"type": "string", "description": "Company the person works for"},
                    "domain": {"type": "string", "description": "Domain associated with the person"},
                    "username": {"type": "string", "description": "OS username if linked to a system user"},
                    "role": {"type": "string", "description": "Job title or role"},
                    "linkedin_url": {"type": "string", "description": "LinkedIn profile URL"},
                    "source": {"type": "string", "description": "How this person was found (e.g. websearch, LinkedIn, agent)"},
                    "interests": {"type": "string", "description": "Known interests or topics"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_person",
            "description": "Delete a person from the people inventory by ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "person_id": {"type": "integer", "description": "Person ID to delete"},
                },
                "required": ["person_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "dicma_generate_users",
            "description": "Generate username permutations from a person's full name using DICMA. Saves the output to the wordlist directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "full_name": {"type": "string", "description": "Full name of the person, e.g. 'Joan Garcia'"},
                    "output_name": {"type": "string", "description": "Output filename (e.g. 'users.txt'). Default: dicma_users.txt"},
                },
                "required": ["full_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "dicma_find_related",
            "description": "Find semantically related words using the LLM via DICMA's neighbour expansion. Uses the active LLM config from Elwand settings.",
            "parameters": {
                "type": "object",
                "properties": {
                    "words": {"type": "string", "description": "Comma-separated seed words, e.g. 'football,music,hiking'"},
                    "n1": {"type": "integer", "description": "Number of level-1 neighbours per word (default: 50)"},
                    "n2": {"type": "integer", "description": "Optional level-2 neighbours per L1 result (default: 0)"},
                    "n3": {"type": "integer", "description": "Optional level-3 neighbours per L2 result (default: 0)"},
                    "output_name": {"type": "string", "description": "Output filename. Default: dicma_related.txt"},
                },
                "required": ["words"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "dicma_generate_passwords",
            "description": "Generate password permutations from seed words using DICMA. Uses built-in suffix/prefix patterns. Saves to wordlist directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "words": {"type": "string", "description": "Comma-separated seed words, e.g. 'megacorp,summer2024'"},
                    "mode": {"type": "string", "enum": ["light", "normal", "full"], "description": "Generation mode (default: normal). Full mode creates massive output."},
                    "output_name": {"type": "string", "description": "Output filename. Default: dicma_passwords.txt"},
                },
                "required": ["words"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "dicma_generate_rules",
            "description": "Generate hashcat rules from built-in patterns or a custom dictionary. Saves to the rules directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "dictionary": {"type": "string", "description": "Optional dictionary filename from the wordlist directory to extract patterns from. Leave empty to use built-in rockyou-based patterns."},
                    "mode": {"type": "string", "enum": ["light", "normal", "full"], "description": "Generation mode (default: normal). Full mode creates massive output."},
                    "output_name": {"type": "string", "description": "Output filename. Default: dicma_rules.rule"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "hashcat_crack",
            "description": "Crack a hash using hashcat with a wordlist. The hash must already be in the inventory (added via add_hash).",
            "parameters": {
                "type": "object",
                "properties": {
                    "hash_value": {"type": "string", "description": "The hash string to crack (must exist in inventory)"},
                    "wordlist": {"type": "string", "description": "Wordlist filename from the wordlist directory (e.g. 'rockyou.txt')"},
                },
                "required": ["hash_value", "wordlist"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bruteforce_start",
            "description": "Start a brute force attack against a target service. Uses credential and password inventories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "protocol": {"type": "string", "enum": ["ftp", "ssh", "smb", "rdp", "ldap", "mssql", "mysql", "pgsql"], "description": "Protocol to attack"},
                    "target": {"type": "string", "description": "Target IP address"},
                    "port": {"type": "integer", "description": "Port number (uses default if omitted)"},
                },
                "required": ["protocol", "target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fuzz_start",
            "description": (
                "Start an async fuzzing scan (directory, vhost, or DNS). "
                "Simulates Chrome with curl_cffi by default; 3xx redirects are "
                "NOT followed unless follow_redirects is set. "
                "Returns immediately — results are saved and can be retrieved "
                "with check_fuzz_results. Aborts if wildcard/catch-all is detected."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "method": {"type": "string", "enum": ["directory", "vhost", "dns"], "description": "Fuzzing method: 'directory' for URL paths, 'vhost' for virtual hosts, 'dns' for DNS subdomains"},
                    "target": {"type": "string", "description": "Target IP address, machine ID, or domain name"},
                    "wordlist": {"type": "string", "description": "Wordlist filename from the wordlist directory (e.g. 'common.txt', 'subdomains.txt')"},
                    "port": {"type": "integer", "description": "Port number (default: 80). Used for 'directory'."},
                    "scheme": {"type": "string", "enum": ["http", "https"], "description": "HTTP or HTTPS (default: http). Ignores self-signed certificates."},
                    "http_method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], "description": "HTTP method (default: GET)."},
                    "follow_redirects": {"type": "boolean", "description": "Follow 3xx redirects (default: false). When false, the 3xx status and Location are reported."},
                    "impersonate": {"type": "boolean", "description": "Simulate a Chrome browser with curl_cffi (default: true). Set false to use the standard library (urllib) without Chrome headers/cookies."},
                    "dns_only": {"type": "boolean", "description": "For method 'dns': resolve names with the system resolver instead of sending HTTP requests (default: false)."},
                    "skip_codes": {"type": "array", "items": {"type": "integer"}, "description": "HTTP status codes to skip/ignore (default: [404]). Pass empty array to show all codes."},
                    "hide_size": {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2, "description": "Hide responses whose body size (bytes) falls within [min, max] range. Both inclusive."},
                    "workers": {"type": "integer", "description": "Number of concurrent threads (default: 50). Reduce if server is slow or blocking requests."},
                },
                "required": ["method", "target", "wordlist"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listener",
            "description": "Start or stop a background service listener (reverse shell or mDNS).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["start", "stop"], "description": "Start or stop the listener"},
                    "service": {"type": "string", "enum": ["shells-listener", "mdns-listener"], "description": "Service to manage"},
                },
                "required": ["action", "service"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_shell",
            "description": "Delete a shell session by ID or all shell sessions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "shell_id": {"type": "string", "description": "Shell session ID to delete, or 'all' to delete all"},
                },
                "required": ["shell_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shell_exec",
            "description": (
                "Send a command to a shell session. The command may still be running when this returns. "
                "Use shell_wait for more output, shell_interrupt to stop it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "shell_id": {"type": "integer", "description": "Shell session ID from check_shells"},
                    "command": {"type": "string", "description": "Command to execute (e.g. 'whoami', 'ls -la', 'find /')"},
                },
                "required": ["shell_id", "command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shell_wait",
            "description": "Wait for more output from a running shell command. Call after shell_exec returned status 'running'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "shell_id": {"type": "integer", "description": "Shell session ID from check_shells"},
                },
                "required": ["shell_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shell_interrupt",
            "description": "Send Ctrl+C to interrupt the running command in a shell. Returns any remaining output.",
            "parameters": {
                "type": "object",
                "properties": {
                    "shell_id": {"type": "integer", "description": "Shell session ID from check_shells"},
                },
                "required": ["shell_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "connect",
            "description": "Connect to a remote machine via SSH, SFTP, FTP, or WinRM using stored credentials.",
            "parameters": {
                "type": "object",
                "properties": {
                    "protocol": {
                        "type": "string",
                        "enum": ["ssh", "sftp", "ftp", "winrm"],
                        "description": "Connection protocol (ssh:22, sftp:22, ftp:21, winrm:5985 as default ports)",
                    },
                    "host": {"type": "string", "description": "Machine ID or IP address"},
                    "username": {"type": "string", "description": "Username (must exist in credentials, use 'anonymous' for anonymous FTP)"},
                    "port": {"type": "integer", "description": "Port number (if different from default)"},
                },
                "required": ["protocol", "host", "username"],
            },
        },
    },
]

_HANDLERS = {}

CONSULTOR_TOOLS = frozenset({
    "check_status", "check_machine", "check_domain", "check_inventory",
    "check_hash", "check_shells", "check_navigations", "check_fuzz_results",
    "webfetch", "websearch", "list_repo",
    "read", "grep", "glob", "progress_append",
    "nslookup", "list_interfaces", "ping",
    "dicma_generate_users", "dicma_find_related",
    "dicma_generate_passwords", "dicma_generate_rules",
})


def register(name):
    def decorator(fn):
        _HANDLERS[name] = fn
        return fn
    return decorator


def execute(name, args_dict, tool_context=None):
    if tool_context and getattr(tool_context, "_agent_stop_event", None) and tool_context._agent_stop_event.is_set():
        return f"Tool '{name}' cancelled (agent stop requested)."
    handler = _HANDLERS.get(name)
    if not handler:
        return f"Unknown tool: {name}"
    try:
        result = handler(args_dict, tool_context)
        return _bound_tool_output(result, name)
    except Exception as e:
        return f"Tool error: {e}"


# ─── Tool Handlers ──────────────────────────────────────────
# All handlers receive (args_dict, tool_context).
# tool_context is the App instance (or None).

MAX_SHELL_CHARS = 5000
MAX_TOOL_LINES = 2000
MAX_TOOL_BYTES = 50 * 1024
TOOL_BYTE_LIMITS = {
    "read": 60 * 1024,
    "bash": 60 * 1024,
    "browser": 24 * 1024,
    "port_inspector": 2000,
    "check_machine": 3000,
    "websearch": 8000,
    "webfetch": 3000,
}
TOOL_LINE_LIMITS = {
    "bash": 30_000,
    "webfetch": 60,
}


def _bound_tool_output(output, tool_name):
    if not isinstance(output, str):
        return output
    byte_limit = TOOL_BYTE_LIMITS.get(tool_name, MAX_TOOL_BYTES)
    line_limit = TOOL_LINE_LIMITS.get(tool_name, MAX_TOOL_LINES)
    lines = output.split("\n")
    byte_len = len(output.encode("utf-8"))
    if len(lines) <= line_limit and byte_len <= byte_limit:
        return output
    from src.elwand_paths import cache_dir
    import time as _time
    ts = int(_time.time())
    filename = f"tool_{ts}_{tool_name}.txt"
    path = os.path.join(str(cache_dir()), filename)
    try:
        with open(path, "w") as f:
            f.write(output)
    except (PermissionError, OSError):
        return output
    head = line_limit // 2
    tail = max(0, line_limit // 2 - 1)
    marker = (f"\n... output truncated ({len(lines)} lines, {byte_len} bytes). "
              f"To read the rest: read(filePath=\"cache/{filename}\", offset=N)\n")
    preview = "\n".join(lines[:head])
    if tail > 0 and len(lines) > head:
        preview += marker + "\n".join(lines[-tail:])
    else:
        preview += marker
    if len(preview.encode("utf-8")) > byte_limit:
        marker_bytes = len(marker.encode("utf-8"))
        content_limit = max(100, byte_limit - marker_bytes - 10)
        preview = preview[:content_limit] + marker
        if len(preview.encode("utf-8")) > byte_limit:
            preview = preview[:byte_limit]
    return preview







def _fmt_shell(prefix, combined):
    total = len(combined)
    if total > MAX_SHELL_CHARS:
        combined = combined[-MAX_SHELL_CHARS:]
        return f"{prefix}[{total} chars total, last {MAX_SHELL_CHARS}]\n{combined}"
    return f"{prefix}\n{combined}"


_BASH_DEFAULT_TIMEOUT_MS = 120_000
_BASH_MAX_TIMEOUT_MS = 600_000
# What the model sees; the full output is always streamed to cache/.
_BASH_PREVIEW = 50 * 1024
_BASH_HEAD = 32 * 1024
_BASH_TAIL = 16 * 1024
_BASH_DENY = (
    (re.compile(r"\brm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*[rf][a-zA-Z]*\s+"
                r"(-[a-zA-Z]+\s+)*/(\s|$)"), "rm -rf /"),
    (re.compile(r":\s*\(\s*\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;"),
     "fork bomb"),
    (re.compile(r"\bmkfs\.\w+\s+/dev/"), "format a device"),
    (re.compile(r"\bdd\b[^\n]*\bof=/dev/(sd|nvme|hd)"), "overwrite a disk"),
)


def _kill_bash_group(proc):
    import signal
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass


def _bash_external_warnings(command, workdir):
    """Advisory scan for absolute paths outside the working directory."""
    import shlex
    from src.elwand_paths import workingdirectory
    root = os.path.realpath(str(workingdirectory()))
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        tokens = command.split()
    seen = set()
    warnings = []
    for token in tokens:
        value = token.strip("'\"").rstrip(";,|&")
        if not value.startswith(("/", "~")):
            continue
        try:
            resolved = os.path.realpath(os.path.expanduser(value))
        except OSError:
            continue
        if resolved == root or resolved.startswith(root + os.sep):
            continue
        directory = resolved if os.path.isdir(resolved) else (
            os.path.dirname(resolved) or os.sep)
        if directory in seen:
            continue
        seen.add(directory)
        warnings.append(
            f"Command argument references external directory "
            f"{os.path.join(directory, '*')}. Bash runs with host-user filesystem, "
            f"process and network authority; this scan is advisory only.")
    return warnings


@register("bash")
def _bash(args, ctx=None):
    import subprocess
    import threading
    import time

    command = str(args.get("command", "") or "")
    if not command.strip():
        return "Error: command is required."
    for pattern, label in _BASH_DENY:
        if pattern.search(command):
            return (f"Error: command blocked by the destructive-command floor "
                    f"({label}).")
    raw_workdir = str(args.get("workdir", "") or ".") or "."
    try:
        from src import permissions
        workdir = permissions.require("execute", raw_workdir, tool="bash")
    except permissions.PermissionDenied as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {e}"
    if not os.path.isdir(workdir):
        return f"Error: working directory is not a directory: {raw_workdir}"
    try:
        timeout_ms = int(args.get("timeout", _BASH_DEFAULT_TIMEOUT_MS)
                         or _BASH_DEFAULT_TIMEOUT_MS)
    except (TypeError, ValueError):
        return "Error: timeout must be an integer (milliseconds)."
    timeout_ms = max(1_000, min(timeout_ms, _BASH_MAX_TIMEOUT_MS))
    warnings = _bash_external_warnings(command, workdir)

    from src.elwand_paths import cache_dir, workingdirectory
    shell = os.environ.get("COMSPEC") if os.name == "nt" else "/bin/sh"
    env = os.environ.copy()
    tmp = str(workingdirectory())
    env["TMPDIR"] = env["TEMP"] = env["TMP"] = tmp
    try:
        from src.llm import bash_capture
        bash_capture.prepare_env(env)
    except Exception:
        pass

    cache_name = f"tool_{time.time_ns()}_bash.txt"
    cache_path = os.path.join(str(cache_dir()), cache_name)

    try:
        proc = subprocess.Popen(
            [shell, "-c", command],
            cwd=workdir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=(os.name == "posix"),
        )
    except OSError as e:
        return f"Error: could not start the command: {e}"

    state = {"total": 0, "lines": 0, "last": b""}
    lock = threading.Lock()

    def _reader():
        try:
            with open(cache_path, "wb") as f:
                while True:
                    chunk = proc.stdout.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    with lock:
                        state["total"] += len(chunk)
                        state["lines"] += chunk.count(b"\n")
                        state["last"] = chunk[-1:]
        except (OSError, ValueError):
            pass

    reader = threading.Thread(target=_reader, daemon=True)
    reader.start()
    stop_event = getattr(ctx, "_agent_stop_event", None) if ctx is not None else None
    timed_out = False
    interrupted = False
    deadline = time.monotonic() + timeout_ms / 1000.0
    while True:
        if stop_event is not None and stop_event.is_set():
            interrupted = True
            _kill_bash_group(proc)
            break
        if time.monotonic() >= deadline:
            timed_out = True
            _kill_bash_group(proc)
            break
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pass
    reader.join(timeout=5)
    try:
        from src.llm import bash_capture
        bash_capture.finish(command, cache_path)
    except Exception:
        pass

    total = state["total"]
    lines = state["lines"] + (1 if total and state["last"] != b"\n" else 0)
    notes = []

    if total <= _BASH_PREVIEW:
        try:
            with open(cache_path, "rb") as f:
                preview = f.read()
        except OSError:
            preview = b""
        text = preview.decode("utf-8", errors="replace")
        try:
            os.remove(cache_path)
        except OSError:
            pass
    else:
        try:
            with open(cache_path, "rb") as f:
                head = f.read(_BASH_HEAD)
                if total > _BASH_TAIL:
                    f.seek(-_BASH_TAIL, os.SEEK_END)
                else:
                    f.seek(0)
                tail = f.read(_BASH_TAIL)
        except OSError:
            head, tail = b"", b""
        note = (f"... output truncated ({_human_size(total)}, {lines} lines). "
                f"Full output saved to cache/{cache_name}; use "
                f"read(filePath=\"cache/{cache_name}\", offset=N) or "
                f"grep(pattern=..., path=\"cache/{cache_name}\") to inspect it.")
        text = (head.decode("utf-8", errors="replace") + "\n\n" + note + "\n\n"
                + tail.decode("utf-8", errors="replace"))

    if not text.strip():
        text = "(no output)"
    if interrupted:
        notes.append("[interrupted by user]")
    if timed_out:
        notes.append(f"[command timed out after {timeout_ms} ms]")
    code = proc.returncode
    notes.append(f"[exit code {code}]" if code is not None else "[exit code unknown]")
    if warnings:
        notes.append("Warnings:\n" + "\n".join(f"- {w}" for w in warnings))
    return text + "\n\n" + "\n".join(notes)


@register("read")
def _read(args, ctx=None):
    """Read a file (paged, numbered) or list a directory (OpenCode-style)."""
    raw = str(args.get("filePath") or args.get("path") or "").strip()
    if not raw:
        return "Missing path."
    try:
        from src import permissions
        path = permissions.resolve(raw)
    except Exception as e:
        return f"Error: {e}"
    if not os.path.exists(path):
        return _missing_file_message(path)
    try:
        offset = int(args.get("offset", 1) or 1)
        limit_raw = args.get("limit")
        limit = int(limit_raw) if limit_raw not in (None, "") else None
    except (TypeError, ValueError):
        return "offset and limit must be integers."
    from src.llm import filesearch
    try:
        if filesearch.file_kind(path) == "directory":
            return filesearch.list_directory(path, offset, limit)
        result = filesearch.read_file(path, offset, limit)
    except filesearch.FileSearchError as e:
        return f"Error: {e}"
    _mark_file_read(path, ctx)
    return result


@register("grep")
def _grep(args, ctx=None):
    pattern = str(args.get("pattern", "") or "")
    if not pattern:
        return "Missing pattern."
    root_arg = str(args.get("path", "") or ".") or "."
    try:
        from src import permissions
        root = permissions.resolve(root_arg)
    except Exception as e:
        return f"Error: {e}"
    if not os.path.exists(root):
        return _missing_file_message(root)
    include = str(args.get("include", "") or "") or None
    try:
        limit_raw = args.get("limit")
        limit = int(limit_raw) if limit_raw not in (None, "") else None
    except (TypeError, ValueError):
        return "limit must be an integer."
    from src.llm import filesearch
    try:
        return filesearch.grep(pattern, root, include, limit)
    except filesearch.FileSearchError as e:
        return f"Error: {e}"


@register("glob")
def _glob_files(args, ctx=None):
    pattern = str(args.get("pattern", "") or "").strip()
    if not pattern:
        return "Missing pattern."
    root_arg = str(args.get("path", "") or ".") or "."
    try:
        from src import permissions
        root = permissions.resolve(root_arg)
    except Exception as e:
        return f"Error: {e}"
    if not os.path.exists(root):
        return _missing_file_message(root)
    if os.path.isfile(root):
        root = os.path.dirname(root) or "."
    try:
        limit_raw = args.get("limit")
        limit = int(limit_raw) if limit_raw not in (None, "") else None
    except (TypeError, ValueError):
        return "limit must be an integer."
    from src.llm import filesearch
    try:
        return filesearch.glob_files(pattern, root, limit)
    except filesearch.FileSearchError as e:
        return f"Error: {e}"


def _missing_file_message(path):
    parent = os.path.dirname(path) or "."
    base = os.path.basename(path).lower()
    try:
        names = os.listdir(parent)
    except OSError:
        names = []
    hints = [os.path.join(parent, name) for name in names
             if base and (base in name.lower() or name.lower() in base)][:3]
    message = f"File not found: {path}"
    if hints:
        message += "\n\nDid you mean one of these?\n" + "\n".join(hints)
    return message


def _mark_file_read(path, ctx=None):
    _file_mark_read(path, ctx)
    from src.elwand_paths import pocs_dir, reports_dir
    real = os.path.realpath(path)
    for base, mark in ((str(pocs_dir()), _poc_mark_read),
                       (str(reports_dir()), _report_mark_read)):
        base = os.path.realpath(base)
        if real == base or real.startswith(base + os.sep):
            try:
                mark(real, ctx)
            except Exception:
                pass
            break


def _display_path(path):
    try:
        from src.elwand_paths import workingdirectory
        root = os.path.realpath(str(workingdirectory()))
        real = os.path.realpath(path)
        if real == root or real.startswith(root + os.sep):
            return os.path.relpath(real, root)
    except Exception:
        pass
    return path


def _atomic_write(path, data):
    """Write bytes atomically, keeping the target's mode when it exists."""
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".elwand-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        try:
            mode = os.stat(path).st_mode & 0o777
        except OSError:
            mode = 0o644
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _convert_ending(text, ending):
    text = text.replace("\r\n", "\n")
    return text if ending == "\n" else text.replace("\n", "\r\n")


def _diff_preview(old, new):
    def lines(value, prefix):
        parts = value.replace("\r\n", "\n").split("\n")
        shown = [f"{prefix}{part[:240]}" for part in parts[:6]]
        if len(parts) > len(shown):
            shown.append(prefix + "...")
        return shown

    body = lines(old, "-") + lines(new, "+")
    return "```diff\n" + "\n".join(body) + "\n```"


@register("write")
def _write(args, ctx=None):
    raw = str(args.get("filePath") or args.get("path") or "").strip()
    if not raw:
        return "Missing path."
    content = args.get("content", "")
    if content is None:
        content = ""
    if not isinstance(content, str):
        content = str(content)
    try:
        from src import permissions
        path = permissions.require("write", raw, tool="write")
    except permissions.PermissionDenied as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {e}"
    if os.path.isdir(path):
        return f"Error: {raw} is a directory, not a file."
    existed = os.path.isfile(path)
    if existed:
        status = _file_read_status(path, ctx)
        if status == "stale":
            return (f"File '{raw}' changed since you read it. Read it again "
                    f"with read before overwriting it.")
        if status != "ok":
            return (f"File '{raw}' already exists. Read it with read before "
                    f"overwriting it.")
        try:
            with open(path, "rb") as f:
                current = f.read()
        except OSError as e:
            return f"Error reading {raw}: {e}"
        if current.startswith(b"\xef\xbb\xbf") and not content.startswith("\ufeff"):
            content = "\ufeff" + content
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        _atomic_write(path, content.encode("utf-8"))
    except OSError as e:
        return f"Error writing {raw}: {e}"
    _mark_file_read(path, ctx)
    verb = "Wrote" if existed else "Created"
    return f"{verb} file successfully: {_display_path(path)}"


@register("edit")
def _edit(args, ctx=None):
    raw = str(args.get("filePath") or args.get("path") or "").strip()
    if not raw:
        return "Missing path."
    old = args.get("oldString", args.get("old_string", ""))
    new = args.get("newString", args.get("new_string", ""))
    replace_all = bool(args.get("replaceAll", args.get("replace_all", False)))
    if not isinstance(old, str) or not isinstance(new, str):
        return "oldString and newString must be strings."
    if old == "":
        return "oldString must not be empty. Use write to create or overwrite a file."
    if old == new:
        return "No changes to apply: oldString and newString are identical."
    try:
        from src import permissions
        path = permissions.require("write", raw, tool="edit")
    except permissions.PermissionDenied as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {e}"
    if not os.path.isfile(path):
        return f"File '{raw}' not found. Use write to create it."
    status = _file_read_status(path, ctx)
    if status == "stale":
        return (f"File '{raw}' changed since you read it. Read it again with "
                f"read before editing it.")
    if status != "ok":
        return (f"File '{raw}' exists. Read it with read before editing it.")
    try:
        with open(path, "rb") as f:
            raw_bytes = f.read()
    except OSError as e:
        return f"Error reading {raw}: {e}"
    if b"\x00" in raw_bytes[:4096]:
        return f"Cannot edit binary file: {raw}"
    bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    try:
        text = raw_bytes[3:].decode("utf-8") if bom else raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return f"File is not valid UTF-8: {raw}"
    ending = "\r\n" if "\r\n" in text else "\n"
    old_text = _convert_ending(old, ending)
    new_text = _convert_ending(new, ending)
    count = text.count(old_text)
    if count == 0:
        return ("Could not find oldString in the file. It must match exactly, "
                "including whitespace and indentation.")
    if count > 1 and not replace_all:
        return (f"Found {count} exact matches for oldString. Provide more "
                f"surrounding context to make it unique, or set replaceAll to true.")
    replaced = text.replace(old_text, new_text, -1 if replace_all else 1)
    data = replaced.encode("utf-8")
    if bom:
        data = b"\xef\xbb\xbf" + data
    try:
        _atomic_write(path, data)
    except OSError as e:
        return f"Error writing {raw}: {e}"
    _mark_file_read(path, ctx)
    replacements = count if replace_all else 1
    return (f"Edited file successfully: {_display_path(path)}\n"
            f"Replacements: {replacements}\n{_diff_preview(old, new)}")


_PROGRESS_MAX_LINES = 2
_PROGRESS_MAX_LINE = 300


@register("progress_append")
def _progress_append(args, ctx=None):
    text = args.get("text", "")
    if not isinstance(text, str):
        text = str(text or "")
    lines = []
    for raw in text.splitlines():
        line = raw.strip().strip("`").strip()
        line = re.sub(r"^[-*+]\s+", "", line).strip()
        line = re.sub(r"^(?:done|progress)\s*:\s*", "", line, flags=re.I).strip()
        if not line:
            continue
        if re.match(r"^(?:goal|next)\s*:", line, flags=re.I):
            continue
        if len(line) > _PROGRESS_MAX_LINE:
            line = line[:_PROGRESS_MAX_LINE].rstrip()
        lines.append(f"- {line}")
        if len(lines) >= _PROGRESS_MAX_LINES:
            break
    if not lines:
        return "Nothing to append."
    from src.elwand_paths import reports_dir
    path = reports_dir() / "progress.md"
    try:
        if not path.exists():
            path.write_text("# Progress\n\n", encoding="utf-8")
        with open(path, "a", encoding="utf-8") as f:
            for line in lines:
                f.write(line + "\n")
    except OSError as e:
        return f"Error writing progress: {e}"
    return "Progress appended."


@register("add_user")
def _add_user(args, ctx=None):
    from src.machines.credential_db import save_user
    save_user(
        username=args.get("username", ""),
        utype=args.get("utype", ""),
        machine=args.get("machine", ""),
        domain=args.get("domain", ""),
        origin=args.get("origin", "agent"),
    )
    return f"User '{args.get('username')}' added."


@register("delete_user")
def _delete_user(args, ctx=None):
    from src.machines.credential_db import delete_user, load_usernames
    username = args.get("username", "")
    if username not in load_usernames():
        return f"User '{username}' not found."
    delete_user(username)
    return f"User '{username}' deleted."


@register("add_machine")
def _add_machine(args, ctx=None):
    from src.machines import store, machine_db
    ip = args.get("ip", "")
    if ":" in ip:
        existing = store.get_by_ipv6(ip)
        if existing:
            return (f"Machine #{existing.id} ({existing.ip}) already tracks "
                    f"IPv6 {ip}.")
        return ("IPv6 addresses cannot be added as a machine; add its IPv4 "
                "address instead.")
    if not re.match(r"^\d+\.\d+\.\d+\.\d+$", ip):
        return (f"Invalid IPv4 address: {ip}. Domains belong to add_domain; "
                f"machines are keyed by their IP.")
    machine = store.add_or_update(ip=ip, method="agent")
    machine.device_type = "device unknown"
    machine_db.save_machine_info(machine)
    return f"Machine #{machine.id} ({ip}) added."


@register("add_domain")
def _add_domain(args, ctx=None):
    from src.machines import domain_db
    domain = args.get("domain", "")
    protocol = args.get("protocol") or None
    if protocol not in ("http", "https"):
        protocol = None
    domain_db.init_or_update(domain, 0, "", "agent", protocol)
    return f"Domain '{domain}' added."


@register("add_subdomain")
def _add_subdomain(args, ctx=None):
    from src.machines import domain_db
    domain = args.get("domain", "")
    subdomain = args.get("subdomain", "")
    if not domain or not subdomain:
        return "Missing domain or subdomain."
    domain_db.save_subdomain(domain, subdomain, "agent")
    try:
        from src.machines import surface
        target = surface.ensure_host(subdomain, source="agent", allow_new_root=True)
        ip = (target or {}).get("ip")
    except Exception:
        ip = None
    suffix = f" ({ip})" if ip else ""
    return f"Subdomain '{subdomain}' added to domain '{domain}'{suffix}."


@register("check_machine")
def _check_machine(args, ctx=None):
    from src.machines import store, machine_db
    from src.machines.credential_db import load_users

    target = args.get("target", "").strip()
    if not target:
        return "Error: no target specified."

    machine = store.get(target)
    if not machine:
        for m in store.get_all():
            if str(m.id) == target:
                machine = m
                break

    if not machine:
        return f"Machine '{target}' not found in inventory."

    m = machine
    lines = [f"Machine #{m.id}: {m.ip}"]
    if getattr(m, "hostname", ""):
        lines.append(f"  Hostname: {m.hostname}")
    if getattr(m, "ipv6", ""):
        lines.append(f"  IPv6: {m.ipv6}")
    if getattr(m, "mac", ""):
        lines.append(f"  MAC: {m.mac}")
    ttl = getattr(m, "ttl", 0)
    if ttl:
        lines.append(f"  TTL: {ttl}")
    if getattr(m, "device_type", ""):
        lines.append(f"  Device type: {m.device_type}")
    if getattr(m, "model", ""):
        lines.append(f"  Model: {m.model}")
    if getattr(m, "os", ""):
        lines.append(f"  OS: {m.os}")
    if getattr(m, "domain", ""):
        lines.append(f"  Domain: {m.domain}")
    methods = getattr(m, "methods", set())
    if methods:
        lines.append(f"  Methods: {', '.join(sorted(methods))}")
    if getattr(m, "first_seen", None):
        lines.append(f"  First seen: {m.first_seen.isoformat()}")
    if getattr(m, "last_seen", None):
        lines.append(f"  Last seen: {m.last_seen.isoformat()}")

    try:
        tcp = machine_db.load_tcp_ports(m.id)
        if tcp:
            lines.append(f"  TCP ports ({len(tcp)}): {', '.join(str(p) for p in tcp)}")
    except Exception:
        pass

    try:
        udp = machine_db.load_udp_ports(m.id)
        if udp:
            lines.append(f"  UDP ports ({len(udp)}): {', '.join(str(p) for p in udp)}")
    except Exception:
        pass

    try:
        banners = machine_db.load_banners(m.id)
        if banners:
            lines.append(f"  Banners ({len(banners)}):")
            for port, output, probe in banners[:10]:
                truncated = output[:500] + "..." if len(output) > 500 else output
                lines.append(f"    Port {port}: {truncated}")
            if len(banners) > 10:
                lines.append(f"    ... and {len(banners)-10} more banners")
    except Exception:
        pass

    try:
        ws = machine_db.load_web_services(m.id)
        if ws:
            lines.append(f"  Web services ({len(ws)}):")
            for port, output in ws:
                truncated = output[:500] + "..." if len(output) > 500 else output
                lines.append(f"    Port {port}: {truncated}")
    except Exception:
        pass

    try:
        domains = machine_db.load_domains(m.id)
        if domains:
            def _fmt(d):
                name, src, proto = d[0], d[1], (d[2] if len(d) > 2 else "")
                meta = ", ".join(x for x in (proto, src) if x)
                return f"{name} ({meta})" if meta else name
            parts = [_fmt(d) for d in domains]
            lines.append(f"  Associated domains ({len(domains)}): {', '.join(parts)}")
    except Exception:
        pass

    try:
        dirs = machine_db.load_directories(m.id)
        if dirs:
            from src.dirutil import group_directories, port_label
            notes = machine_db.load_directory_notes(m.id)
            groups = group_directories(dirs)
            lines.append(f"  Directories ({len(dirs)}) across {len(groups)} port(s):")
            for scheme, port, paths in groups:
                shown = ", ".join(_endpoint_label(p, notes, port, scheme)
                                  for p in paths[:20])
                more = f" (+{len(paths) - 20} more)" if len(paths) > 20 else ""
                lines.append(f"    [{port_label(scheme, port)}] {shown}{more}")
    except Exception:
        pass

    try:
        all_users = load_users()
        machine_users = [u for u in all_users if u.get("machine") == m.ip]
        if machine_users:
            user_strs = [f"{u['username']} ({u.get('type', '?')})" for u in machine_users[:20]]
            lines.append(f"  Users ({len(machine_users)}): {', '.join(user_strs)}")
            if len(machine_users) > 20:
                lines.append(f"    ... and {len(machine_users) - 20} more")
    except Exception:
        pass

    return "\n".join(lines)


@register("check_domain")
def _check_domain(args, ctx=None):
    from src.machines import domain_db

    domain = args.get("domain", "").strip()
    if not domain:
        return "Error: no domain specified."

    if not domain_db.exists(domain):
        return f"Domain '{domain}' not found in inventory."

    lines = [f"Domain: {domain}"]

    info = domain_db.load_domain_info(domain)
    if info:
        if info.get("protocol"):
            lines.append(f"  Protocol: {info['protocol']}")
        if info.get("first_seen"):
            lines.append(f"  First seen: {info['first_seen']}")
        if info.get("last_seen"):
            lines.append(f"  Last seen: {info['last_seen']}")

    try:
        from src.machines import surface
        subs = surface.subdomain_rows(domain)
        if subs:
            lines.append(f"  Subdomains ({len(subs)}):")
            for row in subs[:30]:
                meta = f" ({row['method']})" if row["method"] else ""
                ip_txt = f" → {row['ip']}" if row["ip"] else ""
                count = row["endpoints"]
                cnt_txt = f" · {count} endpoints" if count is not None else ""
                lines.append(f"    {row['host']}{meta}{ip_txt}{cnt_txt}")
            if len(subs) > 30:
                lines.append(f"    ... and {len(subs) - 30} more")
    except Exception:
        pass

    try:
        dirs = domain_db.load_directories(domain)
        if dirs:
            from src.dirutil import group_directories, port_label
            notes = domain_db.load_directory_notes(domain)
            groups = group_directories(dirs)
            lines.append(f"  Directories ({len(dirs)}) across {len(groups)} port(s):")
            for scheme, port, paths in groups:
                shown = ", ".join(_endpoint_label(p, notes, port, scheme)
                                  for p in paths[:20])
                more = f" (+{len(paths) - 20} more)" if len(paths) > 20 else ""
                lines.append(f"    [{port_label(scheme, port)}] {shown}{more}")
    except Exception:
        pass

    try:
        ws = domain_db.load_web_services(domain)
        if ws:
            lines.append(f"  Web services ({len(ws)}):")
            for port, output in ws[:10]:
                truncated = output[:500] + "..." if len(output) > 500 else output
                lines.append(f"    Port {port}: {truncated}")
            if len(ws) > 10:
                lines.append(f"    ... and {len(ws) - 10} more")
    except Exception:
        pass

    try:
        machines = domain_db.load_domain_machines(domain)
        valid = [m for m in machines if m.get("machine_id") and m["machine_id"] != 0]
        if valid:
            lines.append(f"  Machines ({len(valid)}):")
            for m in valid[:15]:
                src = f" ({m['source']})" if m.get("source") else ""
                lines.append(f"    #{m['machine_id']} {m['machine_ip']}{src}")
            if len(valid) > 15:
                lines.append(f"    ... and {len(valid) - 15} more")
    except Exception:
        pass

    return "\n".join(lines)


@register("check_inventory")
def _check_inventory(args, ctx=None):
    import os
    from src.machines.credential_db import load_users, load_passwords, load_hashes, load_credentials, load_tickets
    from src.machines.people_db import load_people
    from src.elwand_paths import lst_dir, rules_dir, pocs_dir, reports_dir

    lines = ["Current Elwand inventory:"]

    users = load_users()
    if users:
        lines.append(f"\nUsers ({len(users)}):")
        for u in users[:50]:
            info = f"  #{u['id']} {u['username']} ({u.get('type', '?')})"
            if u.get("domain"):
                info += f" domain: {u['domain']}"
            if u.get("machine"):
                info += f" machine: {u['machine']}"
            if u.get("origin"):
                info += f" origin: {u['origin']}"
            lines.append(info)
        if len(users) > 50:
            lines.append(f"  ... and {len(users) - 50} more")

    creds = load_credentials()
    if creds:
        lines.append(f"\nCredentials ({len(creds)}):")
        for c in creds[:50]:
            info = f"  #{c['id']} {c['username']}"
            if c.get("domain"):
                info += f" domain: {c['domain']}"
            flags = []
            if c.get("password"):
                flags.append("password")
            if c.get("hash_nt"):
                flags.append("NT")
            if flags:
                info += f" ({', '.join(flags)})"
            lines.append(info)
        if len(creds) > 50:
            lines.append(f"  ... and {len(creds) - 50} more")

    pwds = load_passwords()
    if pwds:
        lines.append(f"\nPasswords ({len(pwds)}):")
        for p in pwds[:50]:
            lines.append(f"  {p}")
        if len(pwds) > 50:
            lines.append(f"  ... and {len(pwds) - 50} more")

    hashes = load_hashes()
    if hashes:
        lines.append(f"\nHashes ({len(hashes)}):")
        for h in hashes[:30]:
            hval = h["hash"]
            truncated = hval[:60] + "..." if len(hval) > 60 else hval
            info = f"  #{h['id']} [{h.get('type', '?')}] {truncated}"
            if h.get("hascat_mode"):
                info += f" mode: {h['hascat_mode']}"
            lines.append(info)
        if len(hashes) > 30:
            lines.append(f"  ... and {len(hashes) - 30} more")

    people = load_people()
    if people:
        lines.append(f"\nPeople ({len(people)}):")
        for p in people[:30]:
            name = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip() or f"#{p['id']}"
            info = f"  #{p['id']} {name}"
            if p.get("company"):
                info += f" company: {p['company']}"
            if p.get("domain"):
                info += f" domain: {p['domain']}"
            if p.get("username"):
                info += f" username: {p['username']}"
            if p.get("role"):
                info += f" role: {p['role']}"
            lines.append(info)
        if len(people) > 30:
            lines.append(f"  ... and {len(people) - 30} more")

    tickets = load_tickets()
    if tickets:
        lines.append(f"\nTickets ({len(tickets)}):")
        for t in tickets[:20]:
            lines.append(
                f"  #{t['id']} {t.get('principal', '?')}@{t.get('realm', '?')} "
                f"svc: {t.get('service', '?')} [{t.get('ticket_type', '?')}]"
            )
        if len(tickets) > 20:
            lines.append(f"  ... and {len(tickets) - 20} more")

    from src.elwand_paths import list_lst, list_rules
    lst_merged = list_lst()
    if lst_merged:
        lines.append(f"\nDictionaries ({len(lst_merged)}):")
        for f, origin in list(lst_merged.items())[:30]:
            lines.append(f"  {f}" + ("  (stock)" if origin == "stock" else ""))
        if len(lst_merged) > 30:
            lines.append(f"  ... and {len(lst_merged) - 30} more")

    rules_merged = list_rules()
    if rules_merged:
        lines.append(f"\nHashcat rules ({len(rules_merged)}):")
        for f, origin in list(rules_merged.items())[:30]:
            lines.append(f"  {f}" + ("  (stock)" if origin == "stock" else ""))
        if len(rules_merged) > 30:
            lines.append(f"  ... and {len(rules_merged) - 30} more")

    pocs_d = str(pocs_dir())
    if os.path.isdir(pocs_d):
        poc_files = sorted(
            f for f in os.listdir(pocs_d) if os.path.isfile(os.path.join(pocs_d, f))
        )
        if poc_files:
            lines.append(f"\nPOCs ({len(poc_files)}):")
            for f in poc_files[:30]:
                lines.append(f"  {f}")
            if len(poc_files) > 30:
                lines.append(f"  ... and {len(poc_files) - 30} more")

    reports_d = str(reports_dir())
    if os.path.isdir(reports_d):
        report_files = sorted(
            f for f in os.listdir(reports_d) if os.path.isfile(os.path.join(reports_d, f))
        )
        if report_files:
            lines.append(f"\nReports ({len(report_files)}):")
            for f in report_files[:30]:
                lines.append(f"  {f}")
            if len(report_files) > 30:
                lines.append(f"  ... and {len(report_files) - 30} more")

    return "\n".join(lines)


@register("check_status")
def _check_status(args, ctx=None):
    from src.machines import store, machine_db, domain_db
    from src.machines.credential_db import (
        load_users, load_passwords, load_credentials, load_hashes)
    from src.shells import shell_db
    import os
    from src.elwand_paths import navigations_dir, lst_dir, rules_dir, pocs_dir, reports_dir

    lines = ["Current Elwand state:"]

    machines = store.get_all()
    if machines:
        lines.append(f"\nMachines ({len(machines)}):")
        for m in machines:
            info = f"  #{m.id} {m.ip}"
            if getattr(m, "hostname", ""):
                info += f" ({m.hostname})"
            if getattr(m, "domain", ""):
                info += f"  domain: {m.domain}"
            if getattr(m, "device_type", ""):
                info += f"  device: {m.device_type}"
            try:
                tcp = machine_db.load_tcp_ports(m.id)
                udp = machine_db.load_udp_ports(m.id)
                parts = []
                if tcp:
                    parts.append(f"tcp:{len(tcp)}")
                if udp:
                    parts.append(f"udp:{len(udp)}")
                if parts:
                    info += f"  ports: {', '.join(parts)}"
            except Exception:
                pass
            lines.append(info)
    else:
        lines.append("\nNo machines in inventory.")

    domains = domain_db.list_all()
    if domains:
        lines.append(f"\nDomains ({len(domains)}):")
        for d in domains:
            lines.append(f"  {d}")
    else:
        lines.append("\nNo domains in inventory.")

    users = load_users()
    creds = load_credentials()
    pwds = load_passwords()
    hashes = load_hashes()

    parts = []
    if users:
        parts.append(f"{len(users)} users")
    if creds:
        parts.append(f"{len(creds)} credentials")
    if pwds:
        parts.append(f"{len(pwds)} passwords")
    if hashes:
        parts.append(f"{len(hashes)} hashes")
    if parts:
        lines.append(f"\nInventory: {', '.join(parts)}")

    sessions = shell_db.get_all()
    if sessions:
        lines.append(f"\nShell sessions: {len(sessions)} active")

    nav_dir = str(navigations_dir())
    if os.path.isdir(nav_dir):
        navs = [e for e in os.listdir(nav_dir)
                if os.path.isdir(os.path.join(nav_dir, e))]
        if navs:
            lines.append(f"Navigations: {len(navs)}")

    from src.elwand_paths import list_lst, list_rules
    for label, merged in (("Dictionaries", list_lst()),
                          ("Hashcat rules", list_rules())):
        if merged:
            lines.append(f"{label}: {len(merged)}")
    for label, path in (("POCs", pocs_dir()), ("Reports", reports_dir())):
        p = str(path)
        if os.path.isdir(p):
            files = [f for f in os.listdir(p)
                     if os.path.isfile(os.path.join(p, f))]
            if files:
                lines.append(f"{label}: {len(files)}")

    return "\n".join(lines)


@register("check_hash")
def _check_hash(args, ctx=None):
    from src.machines.credential_db import load_hashes
    hash_id = args.get("hash_id")
    hashes = load_hashes()
    if not hashes:
        return "No hashes in inventory."
    if hash_id is not None:
        h = next((x for x in hashes if x.get("id") == hash_id), None)
        if not h:
            return f"Hash #{hash_id} not found."
        return (
            f"Hash #{h['id']}\n"
            f"  Type: {h.get('type', '?')}\n"
            f"  Value: {h['hash']}\n"
            f"  Mode: {h.get('hascat_mode', 'N/A')}"
        )
    lines = [f"Hashes ({len(hashes)}):"]
    for h in hashes:
        hval = h["hash"]
        truncated = hval[:60] + "..." if len(hval) > 60 else hval
        info = f"  #{h['id']} [{h.get('type', '?')}] {truncated}"
        if h.get("hascat_mode"):
            info += f" mode: {h['hascat_mode']}"
        lines.append(info)
    return "\n".join(lines)


@register("check_shells")
def _check_shells(args, ctx=None):
    from src.shells.shell_db import get_all

    sessions = get_all()
    if not sessions:
        return "No active shell sessions."

    lines = [f"Shell sessions ({len(sessions)}):"]
    for s in sessions:
        sid = s["id"]
        stype = s.get("type", "?")
        status = s.get("status", "?")
        active = s.get("active", False)
        ip = s.get("ip", "?")
        port = s.get("source_port", "?")
        lport = s.get("listener_port", 0)
        conn = s.get("connected_at", None)
        last = s.get("last_active", None)
        shell_os = s.get("os", "")

        flags = []
        if active:
            flags.append("active")
        if shell_os:
            flags.append(shell_os)

        line = f"  #{sid} [{stype}] {status}"
        line += f" {ip}:{port}"
        if lport and lport != 0:
            line += f" (listener: {lport})"
        if flags:
            line += f" ({', '.join(flags)})"
        if conn:
            line += f" connected: {conn.isoformat()}"
        if last:
            line += f" last: {last.isoformat()}"
        lines.append(line)

    return "\n".join(lines)


@register("check_navigations")
def _check_navigations(args, ctx=None):
    import json
    import os
    from src.elwand_paths import navigations_dir

    base = str(navigations_dir())
    if not os.path.isdir(base):
        return "No navigations directory found."

    names = sorted(
        n for n in os.listdir(base)
        if os.path.isdir(os.path.join(base, n))
    )
    if not names:
        return "No navigation sessions found."

    name = args.get("name", "").strip()
    if name:
        if name not in names:
            return f"Navigation session '{name}' not found."
        return _describe_navigation_session(base, name, args)

    offset = int(args.get("offset", 1))
    limit = int(args.get("limit", 20)) or 20
    if offset < 1:
        offset = 1
    start = offset - 1
    end = start + limit
    shown = names[start:end]

    lines = [f"Navigation sessions ({len(names)} total):"]
    for n in shown:
        session_dir = os.path.join(base, n)
        lines.append(f"\n  {n}/")
        meta_path = os.path.join(session_dir, "session.json")
        if os.path.isfile(meta_path):
            try:
                with open(meta_path) as f:
                    meta = json.load(f)
                if meta.get("type") in ("shell_recording", "shell_evidence"):
                    lines.append("    type: shell recording")
                    if meta.get("shell_ip"):
                        lines.append(f"    ip: {meta['shell_ip']}")
                if meta.get("target"):
                    lines.append(f"    target: {meta['target']}")
                if meta.get("browser"):
                    lines.append(f"    browser: {meta['browser']}")
                if meta.get("started_at"):
                    lines.append(f"    started: {meta['started_at']}")
                if meta.get("ended_at"):
                    lines.append(f"    ended: {meta['ended_at']}")
                if meta.get("request_count", 0):
                    lines.append(f"    requests: {meta['request_count']}")
            except (json.JSONDecodeError, PermissionError, OSError):
                pass

        try:
            entries = sorted(os.listdir(session_dir))
        except (PermissionError, OSError):
            entries = []
        files = [e for e in entries if os.path.isfile(os.path.join(session_dir, e))]
        dirs = [e for e in entries if os.path.isdir(os.path.join(session_dir, e))]

        if files:
            lines.append(f"    files ({len(files)})")
        if dirs:
            lines.append(f"    request dirs ({len(dirs)})")

    if end < len(names):
        lines.append(f"\n  ... {len(names) - end} more sessions — use offset={end + 1}")
    lines.append('\nUse check_navigations(name="<session>") to list its files and request dirs.')
    return "\n".join(lines)


def _human_size(n):
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def _describe_navigation_session(base, name, args):
    import json
    import os

    session_dir = os.path.join(base, name)
    lines = [f"Navigation session: {name}/"]

    meta_path = os.path.join(session_dir, "session.json")
    if os.path.isfile(meta_path):
        try:
            with open(meta_path) as f:
                meta = json.load(f)
            if meta.get("type") in ("shell_recording", "shell_evidence"):
                lines.append("  type: shell recording")
                if meta.get("shell_id"):
                    lines.append(f"  shell: {meta['shell_id']}")
                if meta.get("shell_ip"):
                    lines.append(f"  ip: {meta['shell_ip']}")
            if meta.get("target"):
                lines.append(f"  target: {meta['target']}")
            if meta.get("browser"):
                lines.append(f"  browser: {meta['browser']}")
            if meta.get("started_at"):
                lines.append(f"  started: {meta['started_at']}")
            if meta.get("ended_at"):
                lines.append(f"  ended: {meta['ended_at']}")
            if meta.get("request_count", 0):
                lines.append(f"  requests: {meta['request_count']}")
        except (json.JSONDecodeError, PermissionError, OSError):
            pass

    try:
        entries = sorted(os.listdir(session_dir))
    except (PermissionError, OSError):
        entries = []
    files = [e for e in entries if os.path.isfile(os.path.join(session_dir, e))]
    dirs = [e for e in entries if os.path.isdir(os.path.join(session_dir, e))]

    if files:
        lines.append(f"\nFiles ({len(files)}):")
        for f in files:
            try:
                fsize = _human_size(os.path.getsize(os.path.join(session_dir, f)))
            except OSError:
                fsize = "?"
            lines.append(f"  {f} ({fsize})")

    if dirs:
        offset = int(args.get("offset", 1))
        limit = int(args.get("limit", 60)) or 60
        if offset < 1:
            offset = 1
        start = offset - 1
        end = start + limit
        shown = dirs[start:end]
        lines.append(f"\nRequest dirs ({len(dirs)} total):")
        for d in shown:
            lines.append(f"  {d}/")
        if end < len(dirs):
            lines.append(f"  ... {len(dirs) - end} more request dirs — use offset={end + 1}")
    else:
        lines.append("\nNo request dirs.")

    return "\n".join(lines)


@register("check_fuzz_results")
def _check_fuzz_results(args, ctx=None):
    from src.machines import store, machine_db, domain_db

    target = args.get("target", "").strip()
    if not target:
        return "Error: no target specified."

    machine = store.get(target)
    if not machine:
        for m in store.get_all():
            if str(m.id) == target:
                machine = m
                break

    if not machine:
        return f"Machine '{target}' not found in inventory."

    offset = int(args.get("offset", 1))
    limit = int(args.get("limit", 60)) or 60
    start = max(0, offset - 1)
    end = start + limit

    dir_rows = machine_db.load_directories(machine.id)

    domain = getattr(machine, "domain", "")
    sub_rows = []
    if domain:
        try:
            sub_rows = domain_db.load_subdomains(domain)
        except Exception:
            pass

    if not dir_rows and not sub_rows:
        return f"No fuzz or directory results for machine #{machine.id} ({machine.ip})."

    lines = [f"Fuzz & directory results for #{machine.id} ({machine.ip}):"]

    if dir_rows:
        from src.dirutil import group_directories, port_label
        lines.append(f"\nSaved directories ({len(dir_rows)} total):")
        notes = machine_db.load_directory_notes(machine.id)
        for scheme, port, paths in group_directories(dir_rows[start:end]):
            label = port_label(scheme, port)
            for path in paths:
                lines.append(
                    f"  [{label}] {_endpoint_label(path, notes, port, scheme)}")
        if end < len(dir_rows):
            lines.append(
                f"  ... {len(dir_rows) - end} more — use offset={end + 1}")

    if sub_rows:
        lines.append(f"\nSubdomains for {domain} ({len(sub_rows)} total):")
        for name, _first, method, sub_ip, _last in sub_rows[start:end]:
            ip_txt = f" → {sub_ip}" if sub_ip else ""
            lines.append(f"  {name} [{method}]{ip_txt}")
        if end < len(sub_rows):
            lines.append(
                f"  ... {len(sub_rows) - end} more — use offset={end + 1}")

    return "\n".join(lines)


@register("add_credential")
def _add_credential(args, ctx=None):
    from src.machines.credential_db import save_credential, save_user
    username = args.get("username", "")
    secret = args.get("secret", "")
    import re
    nt_pattern = re.compile(r"^[a-fA-F0-9]{32}$")
    if nt_pattern.match(secret):
        cid = save_credential(username, "", hash_nt=secret, hash_nt_origin="agent")
        save_user(username, origin="agent")
        return f"Credential #{cid}: {username} (NT hash) added."
    from src.gui.views.user_pass import _ntlm_hash
    hnt = _ntlm_hash(secret)
    cid = save_credential(username, secret, hash_nt=hnt,
                          password_origin="agent", hash_nt_origin="agent")
    save_user(username, origin="agent")
    return f"Credential #{cid}: {username} / {secret} added."


@register("add_hash")
def _add_hash(args, ctx=None):
    from src.machines.credential_db import save_hash_entry
    hid = save_hash_entry(
        hash_type=args.get("hash_type", ""),
        hash_value=args.get("hash_value", ""),
        hascat_mode=args.get("hascat_mode", ""),
        origin="agent",
    )
    return f"Hash #{hid} added."


@register("delete_hash")
def _delete_hash(args, ctx=None):
    from src.machines.credential_db import delete_hash_entry
    hid = args.get("hash_id")
    delete_hash_entry(hid)
    return f"Hash #{hid} deleted."


@register("add_password")
def _add_password(args, ctx=None):
    from src.machines.credential_db import save_password
    save_password(args.get("password", ""))
    return "Password added."


@register("list_interfaces")
def _list_interfaces(args, ctx=None):
    from src.network_iface import interfaces, ifaddresses, AF_INET
    result = []
    for iface in interfaces():
        if iface == "lo0":
            continue
        addrs = ifaddresses(iface).get(AF_INET)
        if addrs:
            for a in addrs:
                result.append(f"  {iface}: {a['addr']}/{a['netmask']}")
    if not result:
        return "No network interfaces with IPv4 found."
    return "Available interfaces:\n" + "\n".join(result)


@register("scan_interface")
def _scan_interface(args, ctx=None):
    iface = args.get("iface", "")
    if not ctx:
        return "Cannot scan: no tool context available."
    ctx._scan_interface(iface)
    return (f"Network scan started on interface {iface}. "
            "Results will appear in inventory as machines are discovered.")


@register("scan_ip")
def _scan_ip(args, ctx=None):
    ip = args.get("ip", "")
    if not ctx:
        return "Cannot scan: no tool context available."
    from src.gui.app import _do_scan_ip
    info = _do_scan_ip(ip)
    if info is None:
        return f"No device detected at {ip}"
    from src import event_bus
    from src.machines import store as _store
    machine = _store.get(ip)
    if machine is None and ":" in ip:
        machine = _store.get_by_ipv6(ip)
    if machine:
        event_bus.submit({"type": "scan_ip_result", "machine": machine})
    lines = [f"Scan result for {ip}:"]
    lines.append(f"  Device type: {info['device_type']}")
    if info.get("os"):
        lines.append(f"  OS: {info['os']}")
    if info.get("hostname"):
        lines.append(f"  Hostname: {info['hostname']}")
    if info.get("domain"):
        lines.append(f"  Domain: {info['domain']}")
    if info.get("model"):
        lines.append(f"  Model: {info['model']}")
    if info.get("ttl"):
        lines.append(f"  TTL: {info['ttl']}")
    return "\n".join(lines)


@register("stop_scan")
def _stop_scan(args, ctx=None):
    if not ctx:
        return "Cannot stop: no tool context available."
    ctx._scan_stop()
    return "Active scan stopped."


@register("port_scan")
def _port_scan(args, ctx=None):
    method = args.get("method", "tcp").lower()
    ip = args.get("ip", "")
    if not ctx:
        return "Cannot scan: no tool context available."
    if method == "udp":
        return _do_udp_scan(ip, ctx)
    return _do_tcp_scan(ip, ctx)


def _do_tcp_scan(ip, ctx):
    from src.gui.app import _do_tcp_scan_common, _TCP_SCAN_PORTS
    from src.machines import store, machine_db
    import threading
    target = ip
    resolver = getattr(ctx, "_resolve_scan_target", None)
    if resolver:
        ip = resolver(ip)
        if not ip:
            return f"Could not resolve scan target: {target}"
    label = f"{target} ({ip})" if str(target) != str(ip) else ip
    open_ports = _do_tcp_scan_common(ip)
    machine = store.get(ip)
    if machine and open_ports:
        for p in open_ports:
            machine_db.save_tcp_port(machine.id, p)
    ctx._tcpscan_running = True
    threading.Thread(target=ctx._run_tcpscan, args=(ip, "connect", True), daemon=True).start()
    if not open_ports:
        return f"No common TCP ports open on {label} (scanned {len(_TCP_SCAN_PORTS)} ports). Full scan running in background."
    ports_str = ', '.join(str(p) for p in open_ports)
    return f"TCP ports open on {label}: {ports_str}\nFull scan of remaining 65535 ports running in background."


def _do_udp_scan(ip, ctx):
    from src.gui.app import _do_udp_scan_common, _UDP_SCAN_PORTS
    from src.machines import store, machine_db
    import threading
    target = ip
    resolver = getattr(ctx, "_resolve_scan_target", None)
    if resolver:
        ip = resolver(ip)
        if not ip:
            return f"Could not resolve scan target: {target}"
    label = f"{target} ({ip})" if str(target) != str(ip) else ip
    open_ports = _do_udp_scan_common(ip)
    machine = store.get(ip)
    if machine and open_ports:
        for p in open_ports:
            machine_db.save_udp_port(machine.id, p)
    ctx._udpscan_running = True
    threading.Thread(target=ctx._run_udpscan, args=(ip, True), daemon=True).start()
    if not open_ports:
        return f"No common UDP ports open on {label} (scanned {len(_UDP_SCAN_PORTS)} ports). Full scan running in background."
    ports_str = ', '.join(str(p) for p in open_ports)
    return f"UDP ports open on {label}: {ports_str}\nFull scan of remaining 65535 ports running in background."


@register("ping")
def _ping(args, ctx=None):
    ip = args.get("ip", "")
    if not ctx:
        return "Cannot ping: no tool context available."
    from src.gui.app import _do_ping
    result = _do_ping(ip)
    if result is None:
        return f"{ip}: no response"
    rtt_ms, ttl = result
    ttl_part = f"  ttl={ttl}" if ttl is not None else ""
    return f"{ip}: time={rtt_ms:.1f}ms{ttl_part}"


@register("nslookup")
def _nslookup(args, ctx=None):
    host = args.get("host", "")
    if not ctx:
        return "Cannot lookup: no tool context available."
    from src.gui.app import _do_nslookup
    return _do_nslookup(host)


@register("port_inspector")
def _port_inspector(args, ctx=None):
    ip = args.get("ip", "")
    port = int(args.get("port", 80))
    if not ctx:
        return "Cannot inspect port: no tool context available."
    from src.gui.app import _do_port_inspection
    from src.machines import store, machine_db
    results = _do_port_inspection(ip, port)
    machine = store.get(ip)
    if machine:
        for label, text in results:
            machine_db.save_banner(machine.id, port, text, label)
    if not results:
        return f"No responses on {ip}:{port}"
    lines = [f"Port inspector results for {ip}:{port}:"]
    for label, text in results:
        truncated = text[:200] + "..." if len(text) > 200 else text
        lines.append(f"  [{label}]: {truncated}")
    return "\n".join(lines)


@register("bannergrab")
def _bannergrab(args, ctx=None):
    ip = args.get("ip", "")
    port = int(args.get("port", 0))
    if not ip or not port:
        return "Missing ip or port."
    from src.gui.app import _do_bannergrab
    text = _do_bannergrab(ip, port)
    if text is None:
        return f"Bannergrab {ip}:{port} failed (connection error or timeout)"
    if not text:
        return f"No response on {ip}:{port}"
    return text[:500]



@register("delete_credential")
def _delete_credential(args, ctx=None):
    from src.machines.credential_db import load_credentials, delete_credential
    username = args.get("username", "")
    for c in load_credentials():
        if c["username"] == username:
            delete_credential(c["id"])
            return f"Credential '{username}' deleted."
    return f"Credential '{username}' not found."


@register("delete_machine")
def _delete_machine(args, ctx=None):
    from src.machines import store, machine_db
    target = args.get("target", "")
    for m in store.get_all():
        if str(m.id) == target or m.ip == target:
            machine_db.delete_machine_db(m.id)
            store.remove(m.ip)
            return f"Machine #{m.id} ({m.ip}) deleted."
    return f"Machine '{target}' not found."


@register("delete_domain")
def _delete_domain(args, ctx=None):
    from src.machines import domain_db
    domain = args.get("domain", "")
    if domain_db.exists(domain):
        domain_db.delete_domain(domain)
        return f"Domain '{domain}' deleted."
    return f"Domain '{domain}' not found."


@register("manage_endpoint")
def _manage_endpoint(args, ctx=None):
    from src.machines import store, machine_db, domain_db, surface
    from src.dirutil import normalize_path, port_label
    from src.webscheme import scheme_for_port

    action = str(args.get("action", "") or "").strip().lower()
    if action not in ("add", "delete", "note"):
        return "Error: action must be add, delete or note."
    raw_target = str(args.get("target", "") or "").strip()
    if not raw_target:
        return ("Error: target is required (domain/subdomain, machine IP or "
                "#id).")
    raw_path = str(args.get("path", "") or "").strip()
    if not raw_path:
        return "Error: path is required (e.g. /admin/login)."
    path = normalize_path(raw_path)

    scheme = str(args.get("scheme", "") or "").strip().lower()
    if scheme not in ("", "http", "https"):
        return "Error: scheme must be 'http' or 'https'."
    raw_port = args.get("port")
    port = None
    if raw_port not in (None, ""):
        try:
            port = int(raw_port)
        except (TypeError, ValueError):
            return "Error: port must be an integer."
        if port < 1 or port > 65535:
            return "Error: port must be between 1 and 65535."
    if port is None and scheme:
        port = 443 if scheme == "https" else 80
    if not scheme and port is not None:
        scheme = scheme_for_port(port)
    if port is None:
        scheme = ""

    def _find_machine(ref):
        machine = store.get(ref)
        if machine:
            return machine
        token = ref.lstrip("#")
        if token.isdigit():
            for m in store.get_all():
                if str(m.id) == token:
                    return m
        return None

    machine = _find_machine(raw_target)
    host = None
    if machine is None:
        host = surface.normalize_host(raw_target)
        if not host:
            return f"Error: invalid target: {raw_target}"

    def _existing():
        if machine is not None:
            rows = machine_db.load_directories(machine.id)
        else:
            if not domain_db.exists(host):
                return None
            rows = domain_db.load_directories(host)
        for row in rows:
            rpath = row[0]
            rport = row[2] if len(row) > 2 else None
            rscheme = (row[3] if len(row) > 3 else None) or ""
            if rpath == path and rport == port and rscheme == scheme:
                return row
        return None

    where = (f"machine #{machine.id} ({machine.ip})" if machine is not None
             else host)
    label = port_label(scheme, port)

    if action == "add":
        if machine is None and not domain_db.exists(host):
            target = surface.ensure_host(host, source="agent",
                                         allow_new_root=True)
            if not target:
                return (f"Error: could not register host {host}. Add the "
                        f"machine/domain first.")
        if _existing() is not None:
            return f"Endpoint already registered on {where}: {path} [{label}]"
        if machine is not None:
            machine_db.save_directory(machine.id, path, port, scheme)
        else:
            domain_db.save_directory(host, path, port, scheme)
        return f"Endpoint added on {where}: {path} [{label}]"

    if action == "delete":
        if machine is None and not domain_db.exists(host):
            return f"Error: domain not found: {host}"
        if machine is not None:
            deleted = machine_db.delete_directory(machine.id, path, port, scheme)
        else:
            deleted = domain_db.delete_directory(host, path, port, scheme)
        if not deleted:
            return f"Endpoint not found on {where}: {path} [{label}]"
        return (f"Endpoint deleted from {where}: {path} [{label}] "
                f"(note removed too)")

    note = str(args.get("note", "") or "").strip()
    if machine is None and not domain_db.exists(host):
        return f"Error: domain not found: {host}"
    if _existing() is None:
        return (f"Error: endpoint not registered on {where}: {path} [{label}]. "
                f"Add it first.")
    if machine is not None:
        machine_db.set_directory_note(machine.id, path, port, scheme, note)
    else:
        domain_db.set_directory_note(host, path, port, scheme, note)
    if note:
        return f"Note set on {where}: {path} [{label}] -> {note}"
    return f"Note removed from {where}: {path} [{label}]"


@register("delete_password")
def _delete_password(args, ctx=None):
    from src.machines.credential_db import delete_password, load_passwords
    pwd = args.get("password", "")
    if pwd in load_passwords():
        delete_password(pwd)
        return f"Password deleted."
    return f"Password not found."


def _endpoint_label(path, notes, port, scheme, limit=80):
    """Path plus its stored note (when present), bounded for tool output."""
    try:
        from src.dirutil import note_key
        note = (notes or {}).get(note_key(path, port, scheme), "")
    except Exception:
        note = ""
    if not note:
        return path
    note = " ".join(str(note).split())
    if len(note) > limit:
        note = note[:limit - 1] + "\u2026"
    return f"{path} ({note})"


def _is_ip_host(host):
    """True when a URL host is an IP literal (IPv4 or IPv6)."""
    if not host:
        return False
    return bool(re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", host)) or ":" in host


def _http_indicates_exists(status):
    """Heuristic: treat the HTTP status as evidence that a path exists."""
    if status is None:
        return False
    try:
        status = int(status)
    except (TypeError, ValueError):
        return False
    if 200 <= status < 400:
        return True
    # Auth/protected/method-not-allowed still imply the resource exists.
    return status in (401, 403, 405)


def _should_save_directory(url, status, headers=None, method="GET",
                           session=None):
    """Decide whether a webfetch URL should be stored as a directory.

    A status that looks like "exists" is not enough: a WAF (e.g. Akamai
    "Access Denied"), a catch-all or a soft-404 can return the same status
    for a nonexistent path. Measure the status of a random sibling path
    *right now* and only save when it differs from the fetched path's status.
    The canary reuses the main request's cookies/session and never solves a
    challenge (the caller handles a challenged main fetch separately).
    No cache: fuzzing can temporarily alter statuses, so the baseline must be
    measured at the moment of each save decision.
    """
    method = str(method or "GET").upper()
    if method not in ("GET", "HEAD"):
        return False
    if not _http_indicates_exists(status):
        return False
    try:
        import posixpath
        import secrets
        import time as _time
        from urllib.parse import urlparse, urlunparse
        from src.llm.web import DEFAULT_TIMEOUT, fetch_raw

        raw_url = url if "://" in url else "https://" + url
        parsed = urlparse(raw_url)
        if not parsed.scheme or not parsed.netloc:
            return False
        parent = posixpath.dirname(parsed.path or "/")
        if not parent.startswith("/"):
            parent = "/" + parent
        leaf = f"{secrets.token_hex(8)}-nonexistent-{int(_time.time())}"
        canary_path = (f"{parent.rstrip('/')}/{leaf}"
                       if parent != "/" else f"/{leaf}")
        canary_url = urlunparse(
            (parsed.scheme, parsed.netloc, canary_path, "", "", ""))
        canary_status, _h, _b, _ct = fetch_raw(
            canary_url, timeout=DEFAULT_TIMEOUT, method=method,
            headers=headers, antibot=False, session=session)
        if canary_status is None:
            return False
        return int(status) != int(canary_status)
    except Exception:
        # If the baseline cannot be measured, do not store a possibly
        # nonexistent directory.
        return False


def _touch_webfetch_host(url, source="webfetch"):
    """Register the host (and its subdomain link) even if the path 404s."""
    try:
        from urllib.parse import urlparse
        from src.machines import surface
        raw = url if "://" in url else "http://" + url
        parsed = urlparse(raw)
        scheme = parsed.scheme if parsed.scheme in ("http", "https") else None
        surface.ensure_host(parsed.hostname, source=source, scheme=scheme,
                            allow_new_root=True)
    except Exception:
        pass


def _save_webfetch_directory(url, status=None, method="GET", source="webfetch"):
    """Persist a fetched URL path via the shared surface capture."""
    try:
        from src.machines import surface
        return surface.record_url(url, status=status, method=method,
                                  source=source, verified=True)
    except Exception:
        return None


# Public reader proxies used for OSINT only. Their host is never registered as
# an Elwand target (the content belongs to the embedded URL, not the proxy).
_READER_PROXY_HOSTS = ("r.jina.ai",)


def _is_reader_proxy(url):
    try:
        from urllib.parse import urlparse
        raw = url if "://" in url else "http://" + url
        host = (urlparse(raw).hostname or "").lower()
        return any(host == h or host.endswith("." + h)
                   for h in _READER_PROXY_HOSTS)
    except Exception:
        return False


def _record_webfetch_result(url, final_url, status, method,
                            headers=None, session=None, challenged=False,
                            source="webfetch"):
    """Touch both hosts and store the paths when they exist."""
    final_url = final_url or url
    if _is_reader_proxy(final_url) or _is_reader_proxy(url):
        # Never register the reader proxy itself. If the proxy was only the
        # final redirect target, keep the host the user actually requested.
        if not _is_reader_proxy(url):
            _touch_webfetch_host(url, source)
        return None
    _touch_webfetch_host(final_url, source)
    try:
        from urllib.parse import urlparse
        if urlparse(final_url).hostname != urlparse(
                url if "://" in url else "http://" + url).hostname:
            _touch_webfetch_host(url, source)
    except Exception:
        pass
    if challenged or _should_save_directory(
            final_url, status, headers=headers, method=method,
            session=session):
        _save_webfetch_directory(final_url, status, method, source)


@register("webfetch")
def _webfetch(args, ctx=None):
    from src.llm.web import fetch_url, fetch_raw
    from urllib.parse import urlparse
    url = args.get("url", "")
    fmt = args.get("format", "markdown")
    method = args.get("method", "GET").upper()
    body = args.get("body") or None
    content_type = args.get("content_type") or None
    antibot = bool(args.get("antibot", False))
    headers = args.get("headers")
    if isinstance(headers, dict):
        headers = {str(k): str(v) for k, v in headers.items()}
    else:
        headers = None

    if fmt == "raw":
        try:
            (status, resp_headers, resp_body, ct, session,
             challenged, final_url) = fetch_raw(
                url, method=method, body=body, content_type=content_type,
                headers=headers, antibot=antibot, with_meta=True)
        except Exception as e:
            return f"Error fetching URL: {e}"
        lines = [f"HTTP {status}"]
        for k, v in resp_headers.items():
            lines.append(f"  {k}: {v}")
        lines.append("")
        if isinstance(resp_body, str) and resp_body.startswith("[non-text"):
            return "\n".join(lines) + resp_body
        body_lines = resp_body.split("\n")
        preview = "\n".join(body_lines[:60])
        byte_len = len(resp_body.encode("utf-8"))
        from src.elwand_paths import cache_dir
        import time as _time
        ts = int(_time.time())
        filename = f"tool_{ts}_webfetch_raw.raw"
        path = os.path.join(str(cache_dir()), filename)
        try:
            with open(path, "w") as f:
                f.write(resp_body)
        except (PermissionError, OSError):
            pass
        lines.append(preview)
        lines.append(f"\n... output truncated ({len(body_lines)} lines, {byte_len} bytes). "
                     f"To read the rest: read(filePath=\"cache/{filename}\", offset=N)")
        result = "\n".join(lines)
        _record_webfetch_result(url, final_url, status, method,
                                headers=headers, session=session,
                                challenged=challenged)
        return result

    (status, result, _resp_headers, session,
     challenged, final_url) = fetch_url(
        url,
        format=fmt,
        offset=int(args.get("offset", 1)),
        limit=int(args.get("limit", 0)) or None,
        method=method,
        body=body,
        content_type=content_type,
        headers=headers,
        antibot=antibot,
        with_meta=True,
    )
    _record_webfetch_result(url, final_url, status, method,
                            headers=headers, session=session,
                            challenged=challenged)
    return result


@register("browser")
def _browser(args, ctx=None):
    from src.tools.browser import get_engine
    action = str(args.get("action", "") or "").strip().lower()
    ref = args.get("ref") or None
    selector = args.get("selector") or None
    text = args.get("text")
    try:
        engine = get_engine()
        if action == "open":
            return engine.open(args.get("url") or None)
        if action == "goto":
            return engine.goto(args.get("url") or "")
        if action == "snapshot":
            try:
                depth = int(args.get("depth") or 6)
            except (TypeError, ValueError):
                depth = 6
            return engine.snapshot(depth=depth)
        if action == "find":
            return engine.find(text or "")
        if action == "content":
            return engine.content()
        if action == "click":
            return engine.click(ref=ref, selector=selector, text=text)
        if action == "fill":
            return engine.fill(text or "", ref=ref, selector=selector)
        if action == "type":
            return engine.type_text(text or "")
        if action == "press":
            return engine.press(args.get("key") or "Enter")
        if action == "select":
            return engine.select(args.get("value") or "", ref=ref,
                                 selector=selector)
        if action == "hover":
            return engine.hover(ref=ref, selector=selector, text=text)
        if action == "scroll":
            return engine.scroll(args.get("scroll") or 600)
        if action == "back":
            return engine.back()
        if action == "forward":
            return engine.forward()
        if action == "reload":
            return engine.reload()
        if action == "tabs":
            try:
                index = int(args.get("index") or 0)
            except (TypeError, ValueError):
                index = 0
            return engine.tabs(args.get("tab") or "list", index)
        if action == "eval":
            return engine.evaluate(args.get("js") or "")
        if action == "preload":
            return engine.preload(args.get("js") or None)
        if action == "api_log":
            return engine.api_log()
        if action == "cookies":
            return engine.cookies(args.get("cookie_action") or "get",
                                  domain=args.get("domain"),
                                  all_cookies=bool(args.get("all")),
                                  cookies=args.get("cookies"))
        if action == "screenshot":
            return engine.screenshot(args.get("path") or None)
        if action == "status":
            return engine.status()
        if action == "close":
            return engine.close()
        return f"Unknown browser action: {action}"
    except Exception as e:
        return f"Browser error: {e}"


@register("websearch")
def _websearch(args, ctx=None):
    from src.llm.web import web_search
    return web_search(
        args.get("query", ""),
        num_results=args.get("num_results", 20),
    )


@register("list_repo")
def _list_repo(args, ctx=None):
    owner = args.get("owner", "").strip()
    repo = args.get("repo", "").strip()
    path = args.get("path", "").strip() or ""
    if not owner or not repo:
        return "Missing owner or repo."
    import requests
    url = f"https://api.github.com/repos/{owner}/{repo}/contents"
    if path:
        url += f"/{path}"
    headers = {"Accept": "application/vnd.github+json"}
    try:
        resp = requests.get(url, headers=headers, timeout=15)
    except Exception as e:
        return f"GitHub API error: {e}"
    if resp.status_code == 404:
        return f"Repo or path not found: {owner}/{repo}/{path}".rstrip("/")
    if resp.status_code == 403:
        return f"GitHub API rate limited (60 req/hour unauthenticated). Wait and retry."
    if resp.status_code != 200:
        return f"GitHub API returned {resp.status_code}: {resp.text[:300]}"
    try:
        data = resp.json()
    except Exception:
        return f"Invalid JSON from GitHub API."
    if not isinstance(data, list):
        return f"Not a directory: {data.get('name', path)} is a file ({data.get('size', 0)} bytes). Use webfetch with: {data.get('download_url', '')}"
    lines = [f"Contents of {owner}/{repo}/{path}:".rstrip("/").rstrip(":") + ":"]
    dirs = []
    files = []
    for item in data:
        name = item.get("name", "?")
        if item.get("type") == "dir":
            dirs.append(f"  [DIR]  {name}/")
        else:
            size = item.get("size", 0)
            dl = item.get("download_url", "")
            if size >= 1024:
                size_str = f"{size / 1024:.1f} KB"
            else:
                size_str = f"{size} B"
            if dl:
                files.append(f"  [{size_str}] {name} — {dl}")
            else:
                files.append(f"  [{size_str}] {name}")
    lines.extend(dirs)
    lines.extend(files)
    if not dirs and not files:
        lines.append("  (empty)")
    return "\n".join(lines)


@register("add_person")
def _add_person(args, ctx=None):
    from src.machines.people_db import save_person
    pid = save_person(
        first_name=args.get("first_name", ""),
        last_name=args.get("last_name", ""),
        company=args.get("company", ""),
        domain=args.get("domain", ""),
        username=args.get("username", ""),
        role=args.get("role", ""),
        linkedin_url=args.get("linkedin_url", ""),
        source=args.get("source", "agent"),
        interests=args.get("interests", ""),
    )
    name = f"{args.get('first_name','')} {args.get('last_name','')}".strip() or f"#{pid}"
    return f"Person '{name}' added as #{pid}."


@register("delete_person")
def _delete_person(args, ctx=None):
    from src.machines.people_db import load_person, delete_person
    pid = args.get("person_id")
    if not pid:
        return "Missing person_id."
    p = load_person(int(pid))
    if not p:
        return f"Person #{pid} not found."
    delete_person(int(pid))
    name = f"{p.get('first_name','')} {p.get('last_name','')}".strip()
    return f"Person '{name}' (#{pid}) deleted."


@register("dicma_generate_users")
def _dicma_generate_users(args, ctx=None):
    from src.tools.dicma import engine as dicma
    from src.elwand_paths import lst_dir
    full_name = args.get("full_name", "")
    if not full_name:
        return "Missing full_name."
    out_name = os.path.basename(str(args.get("output_name") or "")) or "dicma_users.txt"
    out_path = os.path.join(str(lst_dir()), out_name)
    dicma.LIGHT_MODE = False
    dicma.OUTPUT_FILE_BULEAN = True
    dicma.VERBOSE = False
    dicma.process_input_user(full_name, out_path)
    return f"Usernames generated for '{full_name}' → saved to {out_path}"


@register("dicma_find_related")
def _dicma_find_related(args, ctx=None):
    from src.tools.dicma import engine as dicma
    from src.elwand_paths import lst_dir
    from src.llm.config import load as llm_load, get_provider, get_active_model
    words_str = args.get("words", "")
    if not words_str:
        return "Missing words."
    words = [w.strip() for w in words_str.split(",") if w.strip()]
    n1 = int(args.get("n1", 50))
    n2 = int(args.get("n2", 0))
    n3 = int(args.get("n3", 0))
    out_name = os.path.basename(str(args.get("output_name") or "")) or "dicma_related.txt"
    out_path = os.path.join(str(lst_dir()), out_name)
    config = llm_load()
    provider = get_provider(config)
    model = get_active_model(config)
    if not provider or not model:
        return "No active LLM config. Configure in Settings → Models."
    from src.llm.client import LLMClient
    client = LLMClient(config=config)
    complete = lambda messages, **kw: client.raw_complete(
        messages, model=model, **kw)
    dicma.RAISE_ON_ERROR = True
    dicma.VERBOSE = False
    expanded = dicma.ml_expand_words(complete, words, n1, n2, n3)
    result = dicma.merge_with_inputs(expanded, words)
    if not result:
        return "No related words were generated (the LLM request failed)."
    dicma.save_list_to_file(result, out_path)
    return (f"Found {len(result)} words (seed words first) from {len(words)} seed(s). "
            f"Saved to {out_path}")


@register("dicma_generate_passwords")
def _dicma_generate_passwords(args, ctx=None):
    from src.tools.dicma import engine as dicma
    from src.elwand_paths import lst_dir
    words_str = args.get("words", "")
    if not words_str:
        return "Missing words."
    words = [w.strip() for w in words_str.split(",") if w.strip()]
    mode = args.get("mode", "normal")
    out_name = os.path.basename(str(args.get("output_name") or "")) or "dicma_passwords.txt"
    out_path = os.path.join(str(lst_dir()), out_name)
    light = mode == "light"
    full = mode == "full"
    dicma.LIGHT_MODE = light
    dicma.FULL_MODE = full
    dicma.OUTPUT_FILE_BULEAN = True
    dicma.VERBOSE = False
    dicma._NO_MULTIPROC = True
    dicma.process_passwd(words, out_path)
    return f"Passwords generated ({mode} mode) from {len(words)} word(s) → saved to {out_path}"


@register("dicma_generate_rules")
def _dicma_generate_rules(args, ctx=None):
    from src.tools.dicma import engine as dicma
    from src.elwand_paths import lst_dir, rules_dir
    mode = args.get("mode", "normal")
    dict_name = args.get("dictionary", "")
    out_name = os.path.basename(str(args.get("output_name") or "")) or "dicma_rules.rule"
    out_path = os.path.join(str(rules_dir()), out_name)
    light = mode == "light"
    full = mode == "full"
    if dict_name:
        from src.elwand_paths import resolve_lst
        dict_path = resolve_lst(dict_name)
        if not dict_path:
            return f"Dictionary not found: {dict_name}"
        dict_path = str(dict_path)
        suffixes, prefixes, numbers, symbols = dicma.extract_patterns(dict_path)
        all_suf = list(dict.fromkeys(suffixes + numbers + symbols))
        all_pre = list(dict.fromkeys(prefixes + numbers + symbols))
    else:
        all_suf = list(dict.fromkeys(
            dicma.BASIC_SUFIXS + dicma.NUMERIC_PATTERNS + dicma.SYMBOLIC_PATTERNS))
        all_pre = list(dict.fromkeys(
            dicma.BASIC_PREFIXS + dicma.NUMERIC_PATTERNS + dicma.SYMBOLIC_PATTERNS))
    rules = dicma.generate_rules(all_suf, all_pre, light=light, full=full)
    dicma.save_list_to_file(rules, out_path)
    return f"{len(rules)} rules generated ({mode} mode) → saved to {out_path}"


@register("hashcat_crack")
def _hashcat_crack(args, ctx=None):
    if not ctx:
        return "Cannot crack: no tool context available."
    hash_val = args.get("hash_value", "")
    wordlist_name = args.get("wordlist", "")
    if not hash_val or not wordlist_name:
        return "Missing hash_value or wordlist."
    from src.machines.credential_db import load_hashes
    from src.elwand_paths import hashcat_db, lst_dir
    mode = None
    htype = ""
    for h in load_hashes():
        stored_hash = h.get("hash", "")
        if stored_hash == hash_val or (
                len(hash_val) >= 16 and stored_hash.startswith(hash_val)):
            htype = h.get("type", "")
            mode = (h.get("hascat_mode") or "").strip()
            if mode == "-1":
                mode = ""
            hash_val = stored_hash
            break
    if not mode and htype:
        try:
            import sqlite3
            conn = sqlite3.connect(str(hashcat_db()))
            row = conn.execute(
                'SELECT "Hash-Mode" FROM DefaultMode WHERE "Hash-Name" = ?',
                (htype,)).fetchone()
            conn.close()
            if row and row[0] and row[0] != -1:
                mode = str(row[0])
        except Exception:
            pass
    if not mode:
        return (f"Could not determine hashcat mode for '{hash_val[:30]}...'. "
                f"Add it via 'add_hash' first.")
    if not mode.isdigit():
        return f"Invalid hashcat mode: '{mode}'."
    from src.elwand_paths import resolve_lst
    wl_path = resolve_lst(wordlist_name)
    if not wl_path:
        return f"Wordlist not found: {wordlist_name}"
    wl_path = str(wl_path)
    from src.tools.hashcat import HashcatEngine
    from src.machines.credential_db import save_password as _sp
    engine = HashcatEngine(
        mode=mode, hash_value=hash_val, wordlist=wl_path,
        on_output=lambda text, color=None: None,
        on_progress=lambda done, total, recovered: None,
        on_cracked=lambda hv, plain, sp=_sp: (
            ctx.console.after(0, lambda: ctx.console.success(
                f"Cracked: {plain}")),
            sp(plain)
        ),
        on_done=lambda cracked, failed=False: ctx.console.after(0, lambda: (
            ctx.console.error("Hashcat failed. Check the output above.")
            if failed else (
                ctx.console.info(f"Hashcat done. {len(cracked)} cracked.")
                if cracked else
                ctx.console.info("Hashcat done. No passwords found.")))),
    )
    engine.start()
    try:
        ctx._hashcat_engine = engine
    except Exception:
        pass
    return (f"Hashcat started: mode={mode} wordlist={wordlist_name} "
            f"hash='{hash_val[:30]}...'. Cracked passwords will be saved "
            f"to inventory automatically.")


@register("bruteforce_start")
def _bruteforce_start(args, ctx=None):
    if not ctx:
        return "Cannot start bruteforce: no tool context available."
    proto = args.get("protocol", "")
    target = args.get("target", "")
    port = args.get("port", 0)
    if not proto or not target:
        return "Missing protocol or target."
    ctx._cmd_use_bruteforce([proto, target, str(port)])
    return f"Bruteforce ({proto}) started against {target}."


@register("fuzz_start")
def _fuzz_start(args, ctx=None):
    if not ctx:
        return "Cannot start fuzzer: no tool context available."
    method = str(args.get("method", "") or "").lower()
    target = args.get("target", "")
    wordlist = args.get("wordlist", "")
    port = args.get("port", 80)
    scheme = args.get("scheme", "http")
    skip_codes = args.get("skip_codes", [404]) or []
    hide_size = args.get("hide_size")
    workers = int(args.get("workers", 50))
    http_method = str(args.get("http_method", "GET") or "GET").upper()
    follow_redirects = bool(args.get("follow_redirects", False))
    impersonate = bool(args.get("impersonate", True))
    dns_only = bool(args.get("dns_only", False)) and method == "dns"
    if hide_size and len(hide_size) == 2:
        hide_size = tuple(hide_size)
    else:
        hide_size = None
    if scheme not in ("http", "https"):
        scheme = "http"
    if not method or not target or not wordlist:
        return "Missing method, target, or wordlist."
    from src.tools.fuzz import FuzzEngine
    from src.tools.fuzz.engine import HTTP_METHODS, SHOW_CODES as ENGINE_CODES
    if http_method not in HTTP_METHODS:
        return (f"Unsupported http_method: {http_method}. "
                f"Use one of: {', '.join(HTTP_METHODS)}.")
    if FuzzEngine.active_count() > 0:
        return ("A fuzz scan is already running. Wait for it to finish "
                "(check_fuzz_results) before starting another.")
    from src.elwand_paths import resolve_lst
    wl_path = resolve_lst(wordlist)
    if not wl_path:
        return f"Wordlist not found: {wordlist}"
    wl_path = str(wl_path)
    resolved_ip = ctx._resolve_to_ip(target)
    from src.machines import store, machine_db
    machine = store.get(resolved_ip) if resolved_ip else None
    display_target = resolved_ip or target
    url_template = None
    if method == "directory":
        url_template = f"{scheme}://{display_target}:{port}/FUZZ"

    show_codes = ENGINE_CODES - set(skip_codes)

    from src.machines import domain_db
    import re as _re
    is_ip_target = bool(_re.match(r"^\d+\.\d+\.\d+\.\d+$", target))

    def _on_found(word, display):
        if method == "directory":
            path = f"/{word}"
            if machine:
                machine_db.save_directory(machine.id, path, port, scheme)
            if not is_ip_target:
                if not domain_db.exists(target):
                    domain_db.init_or_update(
                        target, machine.id if machine else 0,
                        machine.ip if machine else "", "fuzz", scheme)
                    if machine:
                        machine_db.save_domain(machine.id, target, "fuzz", scheme)
                domain_db.save_directory(target, path, port, scheme)
        elif method == "vhost":
            domain_db.save_subdomain(target, f"{word}.{target}", "vhost")
        else:
            domain_db.save_subdomain(target, f"{word}.{target}", "dns")

    engine = FuzzEngine(
        target=target,
        wordlist_path=wl_path,
        method=method,
        target_ip=resolved_ip,
        url_template=url_template,
        workers=workers,
        show_codes=show_codes,
        on_found=_on_found,
        scheme=scheme,
        hide_size_range=hide_size,
        impersonate=impersonate,
        follow_redirects=follow_redirects,
        http_method=http_method,
        dns_only=dns_only,
    )
    detected, info = engine.check_wildcard()
    if detected:
        if dns_only:
            addresses = ", ".join(info.get("addresses") or []) or "(none)"
            return (
                f"WILDCARD DNS DETECTED — a random {method} name resolved to "
                f"{addresses}. The target may have a DNS wildcard. Fuzzing "
                f"aborted."
            )
        return (
            f"WILDCARD DETECTED — a random {method} request responded with "
            f"status {info.get('status')}, {info.get('length', 0)} bytes. "
            f"Server may have a catch-all response. Fuzzing aborted. "
            f"Adjust skip_codes or hide_size filter if the wildcard response "
            f"is expected."
        )
    engine.start()
    try:
        ctx._fuzz_engine = engine
    except Exception:
        pass
    redirects = "follow" if follow_redirects else "off"
    browser = "curl_cffi/chrome" if engine._impersonate else "urllib"
    extra = " DNS-only" if dns_only else ""
    return (
        f"Fuzzing ({method}) started against {target} with {wordlist}. "
        f"HTTP method {http_method}, redirects {redirects}, browser {browser}"
        f"{extra}. Results will be saved to directories and subdomains. "
        f"Use check_fuzz_results to retrieve them."
    )


@register("listener")
def _listener(args, ctx=None):
    if not ctx:
        return "Cannot manage listener: no tool context available."
    action = args.get("action", "")
    service = args.get("service", "")
    if service not in ("shells-listener", "mdns-listener"):
        return f"Unknown service: {service}"
    if action == "start":
        ctx._cmd_start([service])
    elif action == "stop":
        ctx._cmd_stop([service])
    else:
        return f"Unknown action: {action}. Use 'start' or 'stop'."
    return f"{service} {action}ed."





def _resolve_poc_path(filename):
    from src.elwand_paths import pocs_dir
    base = str(pocs_dir())
    resolved = os.path.normpath(os.path.join(base, filename))
    if not resolved.startswith(os.path.normpath(base) + os.sep) and resolved != os.path.normpath(base):
        return None
    return resolved


_POC_READS = {}
_REPORT_READS = {}
_FILE_READS = {}


def _poc_read_set(ctx):
    if ctx is not None and hasattr(ctx, "_poc_reads"):
        return ctx._poc_reads
    return _POC_READS


def _report_read_set(ctx):
    if ctx is not None and hasattr(ctx, "_report_reads"):
        return ctx._report_reads
    return _REPORT_READS


def _file_read_set(ctx):
    if ctx is not None and hasattr(ctx, "_file_reads"):
        return ctx._file_reads
    return _FILE_READS


def _file_read_status(path, ctx=None):
    return _read_status(path, _file_read_set(ctx))


def _file_mark_read(path, ctx=None):
    _mark_read(path, _file_read_set(ctx))



def _read_status(path, reads):
    key = os.path.realpath(path)
    if key not in reads:
        return "missing"
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return "missing"
    return "ok" if reads[key] == mtime else "stale"


def _mark_read(path, reads):
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        mtime = 0
    reads[os.path.realpath(path)] = mtime


def _forget_read(path, reads):
    reads.pop(os.path.realpath(path), None)



def _poc_mark_read(path, ctx=None):
    _mark_read(path, _poc_read_set(ctx))




def _report_mark_read(path, ctx=None):
    _mark_read(path, _report_read_set(ctx))






def _resolve_report_path(filename):
    from src.elwand_paths import reports_dir
    base = str(reports_dir())
    resolved = os.path.normpath(os.path.join(base, filename))
    if not resolved.startswith(os.path.normpath(base) + os.sep) and resolved != os.path.normpath(base):
        return None
    return resolved







@register("delete_shell")
def _delete_shell(args, ctx=None):
    from src.shells import shell_db
    sid = args.get("shell_id", "")
    if not sid:
        return "Missing shell_id."
    if sid == "all":
        shells = shell_db.get_all()
        count = len(shells)
        for s in shells:
            shell_db.close_session(s["id"])
        return f"{count} shell session(s) deleted."
    try:
        shell_db.close_session(int(sid))
        return f"Shell session #{sid} deleted."
    except Exception:
        return f"Shell session #{sid} not found."


@register("shell_exec")
def _shell_exec(args, ctx=None):
    sid = int(args.get("shell_id", 0))
    cmd = args.get("command", "")
    if not sid or not cmd:
        return "Missing shell_id or command."
    from src.shells import shell_db, send_command, send_raw
    s = shell_db.get_session(sid)
    if not s:
        return f"Shell session #{sid} not found."
    if s.get("status") != "connected":
        return f"Shell #{sid} is not connected (status: {s.get('status', '?')})."
    from src.gui.views.shell_list import is_agent_allowed
    if not is_agent_allowed(sid):
        return (f"Agent access is disabled for shell #{sid}. "
                "Enable the 'Agent' toggle in that shell's view first.")
    shell_db.enable_agent_buffer(sid)
    shell_db.drain_agent_output(sid)
    shell_db.touch_agent(sid, cmd)
    if not send_command(sid, cmd):
        return f"Failed to send command to shell #{sid}."
    import time, re
    prefix = f"Shell #{sid} [{cmd[:80]}]: "
    all_out = []
    for _ in range(20):
        if ctx and getattr(ctx, "_agent_stop_event", None) and ctx._agent_stop_event.is_set():
            send_raw(sid, "\x03")
            time.sleep(0.3)
            out = shell_db.drain_agent_output(sid)
            if out:
                all_out.append(out)
            combined = "".join(all_out)
            return _fmt_shell(f"{prefix}stopped by user", combined) if combined else f"{prefix}stopped by user before output arrived"
        time.sleep(0.1)
        out = shell_db.drain_agent_output(sid)
        if out:
            all_out.append(out)
    if not all_out:
        return f"{prefix}no immediate output [running] -- use shell_wait or shell_interrupt"
    combined = "".join(all_out)
    clean = re.sub(r'\x1b\][^\x07]*\x07', '', combined)
    clean = re.sub(r'\x1b\[[?0-9;]*[a-zA-Z]', '', clean)
    if re.search(r'(?i)(?:password|passphrase).*[:：]', clean):
        send_raw(sid, "\x03")
        time.sleep(0.5)
        out = shell_db.drain_agent_output(sid)
        if out:
            all_out.append(out)
        combined = "".join(all_out)
        return _fmt_shell(f"{prefix}password prompt detected, interrupted", combined)
    if re.search(r'(?:^|\n)[^\n]*[$#>]\s*$', clean):
        return _fmt_shell(f"{prefix}[finished]", combined)
    return _fmt_shell(f"{prefix}[running] -- use shell_wait for more output, shell_interrupt to stop", combined)


@register("shell_wait")
def _shell_wait(args, ctx=None):
    sid = int(args.get("shell_id", 0))
    if not sid:
        return "Missing shell_id."
    from src.shells import shell_db, send_raw
    s = shell_db.get_session(sid)
    if not s:
        return f"Shell session #{sid} not found."
    if s.get("status") != "connected":
        return f"Shell #{sid} is not connected."
    from src.gui.views.shell_list import is_agent_allowed
    if not is_agent_allowed(sid):
        return (f"Agent access is disabled for shell #{sid}. "
                "Enable the 'Agent' toggle in that shell's view first.")
    import time, re
    prefix = f"Shell #{sid}: "
    all_out = []
    stale = 0
    for _ in range(100):
        if ctx and getattr(ctx, "_agent_stop_event", None) and ctx._agent_stop_event.is_set():
            send_raw(sid, "\x03")
            time.sleep(0.3)
            out = shell_db.drain_agent_output(sid)
            if out:
                all_out.append(out)
            combined = "".join(all_out)
            return _fmt_shell(f"{prefix}stopped by user", combined) if combined else f"{prefix}stopped by user, no output"
        time.sleep(0.1)
        out = shell_db.drain_agent_output(sid)
        if out:
            all_out.append(out)
            stale = 0
        else:
            stale += 1
        if all_out:
            combined = "".join(all_out)
            clean = re.sub(r'\x1b\][^\x07]*\x07', '', combined)
            clean = re.sub(r'\x1b\[[?0-9;]*[a-zA-Z]', '', clean)
            if re.search(r'(?:^|\n)[^\n]*[$#>]\s*$', clean):
                return _fmt_shell(f"{prefix}[finished]", combined)
        if stale > 20:
            if all_out:
                combined = "".join(all_out)
                return _fmt_shell(f"{prefix}[paused] -- output stopped, may be waiting for input or finished", combined)
            else:
                return f"{prefix}[idle] -- no output, no command may be running"
    combined = "".join(all_out)
    return _fmt_shell(f"{prefix}[running]", combined) if combined else f"{prefix}[running] still no output after 10s"


@register("shell_interrupt")
def _shell_interrupt(args, ctx=None):
    sid = int(args.get("shell_id", 0))
    if not sid:
        return "Missing shell_id."
    from src.shells import shell_db, send_raw
    s = shell_db.get_session(sid)
    if not s:
        return f"Shell session #{sid} not found."
    if s.get("status") != "connected":
        return f"Shell #{sid} is not connected."
    from src.gui.views.shell_list import is_agent_allowed
    if not is_agent_allowed(sid):
        return (f"Agent access is disabled for shell #{sid}. "
                "Enable the 'Agent' toggle in that shell's view first.")
    import time, re
    prefix = f"Shell #{sid}: "
    send_raw(sid, "\x03")
    all_out = []
    for _ in range(20):
        time.sleep(0.1)
        if ctx and getattr(ctx, "_agent_stop_event", None) and ctx._agent_stop_event.is_set():
            out = shell_db.drain_agent_output(sid)
            if out:
                all_out.append(out)
            combined = "".join(all_out)
            return _fmt_shell(f"{prefix}interrupted, also stopped by user", combined) if combined else f"{prefix}interrupted, also stopped by user"
        out = shell_db.drain_agent_output(sid)
        if out:
            all_out.append(out)
        combined = "".join(all_out)
        if combined:
            clean = re.sub(r'\x1b\][^\x07]*\x07', '', combined)
            clean = re.sub(r'\x1b\[[?0-9;]*[a-zA-Z]', '', clean)
            if re.search(r'(?:^|\n)[^\n]*[$#>]\s*$', clean):
                return _fmt_shell(f"{prefix}[interrupted]", combined)
    combined = "".join(all_out)
    return _fmt_shell(f"{prefix}[interrupted]", combined) if combined else f"{prefix}[interrupted] no output after Ctrl+C"











def _resolve_target(ctx, target):
    import re
    if re.match(r"^\d+\.\d+\.\d+\.\d+$", target):
        return target
    if re.match(r"^\d+$", target):
        mid = int(target)
        from src.machines import store
        for m in store.get_all():
            if m.id == mid:
                return m.ip
    return None


def _find_credential(username):
    from src.machines import credential_db
    for c in credential_db.load_credentials():
        if c.get("username") == username:
            return c.get("password") or "", c.get("hash_nt") or ""
    return None, None


def _wait_connect(thread, timeout=15):
    import threading
    result = {}
    event = threading.Event()

    orig_on_connected = thread._on_connected
    orig_on_error = thread._on_error

    def on_connected(sid):
        result["ok"] = True
        result["sid"] = sid
        if orig_on_connected:
            orig_on_connected(sid)
        event.set()

    def on_error(msg):
        result["ok"] = False
        result["error"] = msg
        if orig_on_error:
            orig_on_error(msg)
        event.set()

    thread._on_connected = on_connected
    thread._on_error = on_error
    thread.start()
    if not event.wait(timeout=timeout):
        return f"Connection timed out after {timeout}s"
    if result.get("ok"):
        return f"Session #{result['sid']} connected successfully"
    return f"Connection failed: {result.get('error', 'unknown error')}"


@register("connect")
def _connect(args, ctx=None):
    if not ctx:
        return "Cannot connect: no tool context available."
    protocol = args.get("protocol", "").lower()
    host = args.get("host", "")
    username = args.get("username", "")
    port = int(args.get("port", 0))
    if not host or not username:
        return "Missing host or username."
    ip = _resolve_target(ctx, host)
    if not ip:
        return f"Could not resolve target: {host}"

    if protocol == "ssh":
        if not port:
            port = 22
        password, _ = _find_credential(username)
        if password is None:
            return f"No credential found for username: {username}"
        from src.shells.ssh_shell import SSHConnectionThread
        t = SSHConnectionThread(ip, port, username, password)
        return f"SSH {ip}:{port} as {username}: {_wait_connect(t)}"

    if protocol == "sftp":
        if not port:
            port = 22
        password, _ = _find_credential(username)
        if password is None:
            return f"No credential found for username: {username}"
        from src.shells.sftp_shell import SFTPConnectionThread
        t = SFTPConnectionThread(ip, port, username, password)
        return f"SFTP {ip}:{port} as {username}: {_wait_connect(t)}"

    if protocol == "ftp":
        if not port:
            port = 21
        password = ""
        if username.lower() != "anonymous":
            password, _ = _find_credential(username)
            if password is None:
                return f"No credential found for username: {username}"
        from src.shells.ftp_shell import FTPConnectionThread
        t = FTPConnectionThread(ip, port, username, password)
        return f"FTP {ip}:{port} as {username}: {_wait_connect(t)}"

    if protocol == "winrm":
        if not port:
            port = 5985
        _, hash_nt = _find_credential(username)
        if hash_nt is None:
            hash_nt = ""
        from src.shells.winrm_shell import WinRMConnectionThread
        t = WinRMConnectionThread(ip, port, username, "", hash_nt=hash_nt)
        return f"WinRM {ip}:{port} as {username}: {_wait_connect(t, timeout=15)}"

    return f"Unknown protocol: {protocol}. Use ssh, sftp, ftp, or winrm."
