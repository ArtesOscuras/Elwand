---
name: api-recon
description: Enumerate a web app's API surface (endpoints, methods, parameters, routes) from its frontend during authorized assessments.
---

# API Recon (frontend API surface)

Map the API and route surface of a web application from its frontend. This is
**surface enumeration**, not exploitation: no injection testing, no auth bypass,
no brute force.

## When to use

- The target is a SPA/MPA with an API behind it and you need the endpoint list,
  methods, parameters and frontend routes.
- You want to know which features the UI exposes before manual testing.

Do **not** use it for: static sites (a `webfetch` is enough), vulnerability
testing, or when the engagement scope forbids API enumeration.

## Tool map

| Need | Elwand tool |
|---|---|
| Read HTML/JS, quick probes | `webfetch` |
| JS bundles, chunk download | `bash` + the script below |
| Real browser, login, SPA shell, clicks | `browser` (`open`, `snapshot`, `click`, `preload`, `api_log`, `eval`) |
| Health check of a discovered path | `webfetch` (2xx/3xx/401/403 = exists) |
| Register what you find | automatic: the surface capture records hosts/paths |

Work directory: `reports/api-recon/<host>/`. The skill's scripts are read-only
install files; copy one to `<workdir>/tools/` if you need to adapt its regexes.

## Phase 0 — Classify the app

`webfetch <url>` with `format=raw` and inspect the entry HTML:

- **SPA**: `<div id="app|root">`, `<script type="module" src="/assets/index-...js">`,
  few real links.
- **MPA**: server-rendered HTML, `<form>` and links, static `<script src>`.

Write the outputs under `reports/api-recon/<host>/`.

## Phase 1 — Static harvest

SPA:

```bash
python3 <skill_dir>/scripts/harvest_static.py <url> reports/api-recon/<host>
```

It downloads the bundles (following webpack/Vite chunk references to a bounded
limit), writes `api_static.txt`, `routes.txt`, `js/index.json` and `summary.json`,
and prints only counts. **Never read a bundle >100 KB into context**; use
`grep`/`read` on the generated lists and on `js/index.json`.

MPA:

```bash
python3 <skill_dir>/scripts/spider_mpa.py <url> reports/api-recon/<host>
```

Writes `urls.txt`, `forms.txt`, `api_from_html.txt`.

**Gates:**
- Do not grep/curl the main `index-*.js` by hand before running the script.
- If the first run misses endpoints, adapt a **copy** of the script (regex) and
  rerun; do not write a new harvester from scratch.
- Never repeat the same failed command twice: change the approach or stop.

## Phase 1b — Parameter candidates

For the most interesting endpoints, search the JS around the path:

```bash
grep -rhoaE '.{0,120}("/api/[^"]+").{0,200}' reports/api-recon/<host>/js | head -20
grep -rhoaE '(params|data|body|payload)[[:space:]]*:[[:space:]]*\{' reports/api-recon/<host>/js | head -20
```

Record candidates (field names, types, where they are built) in
`param_candidates.json`. Do not assume a field is optional from one sample.

## Phase 2 — Authentication gates

Before the runtime phase, answer three questions from the JS:

| Gate | Question | Typical keywords |
|---|---|---|
| Render | How does the UI know the user is logged in? | `isLogin`, `getToken`, cookie/localStorage/sessionStorage |
| Interceptor | What redirects to `/login`? | `response_code`, `errno`, axios/fetch interceptor, 401 handling |
| Content | Where do menus/permissions come from? | `menu`, `permission`, `role`, `acl`, `routes`, `authList` |

Write the answers to `config.json` (token location, header names, login route,
menu/permission endpoints). This is what makes the runtime phase useful.

## Phase 3 — Runtime (browser)

1. `browser open <url>` (persistent profile: if a real login/2FA/captcha is
   needed, ask the user to complete it in the visible browser window).
2. `browser preload` → installs an API collector (fetch/XHR/WebSocket) before
   the page code runs and reloads.
3. Walk the app: `snapshot` → `click` tabs/menus/dialogs → `find` for buttons.
4. `browser api_log` → methods, URLs, status and request bodies captured.
5. `browser eval` for tokens/storage/feature flags when needed.
6. Repeat after each navigation (`preload` again if the page fully reloaded).

Without credentials, you can still mount the SPA shell by stubbing the login
and permission bootstrap (see `reference.md`): `browser preload` accepts a
custom script via its `js` parameter. Return **mock** bodies with the expected
shape and a successful status; the goal is to make the frontend render and
keep calling its APIs — never to fake a real login.

Coverage checklist: sidebar/tabs, modals, tables with row actions, exports,
uploads, settings, notifications, search, GraphQL/WS/SSE streams.

## Phase 4 — Permission tree (optional)

If authenticated pages stay blank because menus/permissions are missing, see
`reference.md` for the reconstruction heuristics (frontend auth modules →
stub permission tree). Keep it minimal; this is the most target-specific part.

## Phase 5 — Merge and report

- Deduplicate endpoints; classify: auth, admin, upload/export, GraphQL, WS/SSE,
  file/download, search, settings.
- Verify existence with `webfetch` (2xx/3xx/401/403) before listing as real.
- Write `summary.md`: host, app type, auth gates, endpoint count, interesting
  endpoints with parameters, routes, gaps/blockers.
- The surface view already has the hosts/paths; do not invent entries.

## Definition of done

- [ ] App classified (SPA/MPA) and workdir created.
- [ ] Static harvest ran and `api_static.txt`/`routes.txt` exist.
- [ ] Auth gates answered in `config.json` (or documented as unknown).
- [ ] Runtime phase run or explicitly skipped with a reason.
- [ ] Parameter candidates written down (or “none found”).
- [ ] `summary.md` with verified endpoints and next steps.
- [ ] No duplicate/copied entries; no giant bundles in context.

## Rules

- Authorized targets only; this skill does not test vulnerabilities.
- Never submit a real login form with guessed credentials.
- Treat 200-only as weak evidence: check content, not just status.
- Prefer `grep`/`read`/`webfetch` over dumping JS into the conversation.
