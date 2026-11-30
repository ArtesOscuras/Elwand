---
name: browser
description: Browse JS-heavy sites, log in and walk multi-step flows with the browser tool.
---

# Browser tool

Use the `browser` tool when the target needs JavaScript, a real login/session,
or a multi-step flow. For plain HTTP reads prefer `webfetch` (cheaper).

## Loop

1. `browser open <url>` (or `goto`).
2. `snapshot` → compact map with refs `e1`, `e2`… like:
   ```
   e1 heading "Sign in"
   e2 textbox "Email" [empty]
   e3 textbox "Password" [empty]
   e4 button "Sign in"
   ```
3. Act by ref: `click e4`, `fill e2` + `text`, `press Enter`, `select e7` + `value`.
4. `snapshot` again after every navigation or DOM change (refs are stale then).

## Rules

- `snapshot` before interacting; `content` to read text without refs.
- On large pages use `find "text"` or `snapshot` with a small `depth`.
- Refs expire on navigation; fall back to `selector` or the visible `text`.
- `eval` is an escape hatch (e.g. `document.cookie`, `location.href`).
- The profile is persistent: if a login/2FA/captcha is needed, tell the user to
  complete it in the visible browser window, then continue.
- Screenshots go to `cache/browser_*.png`; the model is text-only, so use them
  as artifacts, not as the main input.
- Every request is recorded in the inventory (hosts/endpoints); use
  `check_domain` to review the surface afterwards.
