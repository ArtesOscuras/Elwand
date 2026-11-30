# API Recon — reference

Deeper recipes for `SKILL.md`. Read this only when the short version is not
enough; it is not injected with the skill.

## 1. Static harvesting details

### webpack

- The entry HTML usually references one runtime/main bundle. Chunk names live
  in the runtime, e.g. `__webpack_require__.u = id => "static/js/" + id + "." +
  hash + ".js"`.
- Download the runtime first, then every chunk it references. The harvester
  follows quoted `*.js` strings; if the target builds URLs dynamically
  (`publicPath + name`), adapt the copy to resolve the prefix.
- Micro-frontends: each remote has its own `publicPath`; treat every absolute
  `*.js` URL found in a bundle as a new seed (same origin normally, but remotes
  may live on another host — check scope).
- `sourceMappingURL=*.map` comments: fetch the map only for the bundles that
  contain the endpoints you care about; maps may expose the original source
  with parameter names and comments.

### Vite / Rollup

- `index-<hash>.js` + `import("./chunk-<hash>.js")`; the harvester follows
  dynamic imports via quoted `.js` strings.
- CSS/asset URLs are noise; ignore them.
- `__vite__mapDeps` arrays expose lazy routes; useful for finding feature
  chunks the entry does not load.

### Next.js / Nuxt / CRA / Angular

| Framework | Signal | Where endpoints hide |
|---|---|---|
| Next.js | `/_next/static/`, `__NEXT_DATA__` | page chunks, server actions, `/api/*` routes |
| Nuxt | `/_nuxt/`, `__NUXT__` | route chunks, `server/api` paths |
| CRA | `/static/js/main.<hash>.js` | one big bundle; split lazily |
| Angular | `main.<hash>.js`, `polyfills.*` | `environment`-like constants, route guards |

### Filters

- Keep endpoints matching `/api`, `/rest`, `/graphql`, `/gql`, `/rpc`,
  `/ajax`, `/service`, `/v1..n`, `/internal`, `/backend`.
- Drop assets (`*.js`, `*.css`, images, fonts, maps, wasm).
- Deduplicate; prefer paths with concrete segments over template strings.
- Keep full external API hosts found in bundles (they are assets too, but
  check they belong to the target's scope).

## 2. Endpoint and route classification

- **API path**: starts with a known API prefix or has a verb-ish segment
  (`list`, `get`, `save`, `update`, `delete`, `export`, `upload`, `search`,
  `login`, `logout`, `token`, `refresh`).
- **Route**: starts with `/`, no file extension, short, no API prefix.
- Mark interesting: `auth`, `admin`, `user`, `role`, `permission`, `menu`,
  `token`, `upload`, `download`, `export`, `import`, `report`, `config`,
  `graphql`, `ws`, `stream`, `debug`, `test`.
- A path is a **candidate** until verified with `webfetch`: 2xx/3xx/401/403
  means “exists”; 404/410 means “not found”; a 200 identical to the app shell
  is a soft-404 (compare body size/hash with a random path).

## 3. Parameter analysis

Static candidates come from the code that builds requests. Look at an anchor
window around the endpoint string (80–200 chars each side):

- object literals: `params: {`, `data: {`, `body: {`, `payload: {`
- serializers: `qs.stringify`, `JSON.stringify`, `FormData`, `URLSearchParams`
- field names near `required`, `rules`, `validator`, `placeholder`, `label`
- UI binding: `v-model`, `formControlName`, `name="..."`, table column keys

Then confirm at runtime:

1. Send the request with the fields you know.
2. Remove one field at a time; a validation error means it is required.
3. Add a field with a wrong type; the error message may name it.
4. Compare responses across samples (types, nullability, optional branches).
5. Record in `params_merged.json`: path, method, field, sample, required?,
   evidence (error text / diff).

## 4. Authentication gates — keyword lists

- **Render gate**: `isLogin`, `isAuthenticated`, `getToken`, `access_token`,
  `refresh_token`, `Authorization`, `localStorage`, `sessionStorage`,
  `document.cookie`.
- **Interceptor gate**: `401`, `403`, `errno`, `response_code`, `code ===`,
  `axios.interceptors`, `fetch(` wrapper, `location.href = '/login'`,
  `router.push('/login')`.
- **Content gate**: `menu`, `menus`, `permission`, `permissions`, `role`,
  `roles`, `acl`, `authList`, `userRouteAuth`, `routeMap`, `getResultTree`,
  `resources`, `buttons`.

Write `config.json`:

```json
{
  "base": "https://target",
  "token": {"where": "localStorage", "key": "token", "header": "Authorization"},
  "login_route": "/login",
  "menus_endpoint": "/api/user/menus",
  "permissions_endpoint": "/api/user/permissions"
}
```

## 5. Mounting the SPA shell without credentials

The goal is to make the frontend render its authenticated routes and keep
calling APIs. Never fake a real login or use guessed credentials.

Install a stub before the app code with `browser preload js="<script>"`. A
minimal stub (adapt the URLs to the target):

```js
(() => {
  const ok = (data) => new Response(JSON.stringify({
    code: 0, msg: "ok", data
  }), {status: 200, headers: {"Content-Type": "application/json"}});
  const rules = [
    [/\/api\/user\/(info|profile)/, () => ok({id: 1, name: "recon", roles: ["admin"]})],
    [/\/api\/user\/(menus|routes)/, () => ok([])],
    [/\/api\/user\/permissions/, () => ok({permissions: ["*"]})],
  ];
  const orig = window.fetch;
  window.fetch = function(input, init) {
    const url = typeof input === "string" ? input : input && input.url || "";
    for (const [re, make] of rules) if (re.test(url)) return Promise.resolve(make());
    return orig.apply(this, arguments);
  };
  // Seed the client-side session so guards let the router mount.
  try { localStorage.setItem("token", "recon"); } catch (e) {}
})()
```

Then `browser reload`, `snapshot` and walk the UI. Empty tables/modals are
expected; what matters is which requests the frontend keeps making.

## 6. Coverage checklist

Sidebar and tabs; modals and drawers; table row actions; bulk actions; export
and download; upload; search and filters; settings/profile; notifications;
pagination; feature flags; GraphQL/WS/SSE; error states (403/500 pages often
reveal extra endpoints).

Use `snapshot` + `find` (not raw HTML) to locate controls, and re-run
`api_log` after each interaction.

## 7. GraphQL, WebSocket, SSE

- GraphQL: look for `/graphql`, `query {`, `mutation {`, `__schema`,
  `introspection`. If introspection is enabled, dump the schema with a single
  POST via `webfetch` (authorized only).
- WebSocket: the collector records the connection URL; frames are not parsed.
  Use `browser eval` with a temporary listener if frames matter.
- SSE: `EventSource` URLs in bundles; open with `webfetch` (streaming stops at
  timeout, note the endpoint and content type).

## 8. Permission tree (generic)

Only when menus stay empty and you cannot proceed:

1. Grep the JS for auth modules: `userRouteAuth`, `routeMap`, `getResultTree`,
   `menuList`, `permission`.
2. Reconstruct the shape from the code (codes, parent/children, URLs).
3. Stub the permission/menu endpoints with a permissive tree (all nodes).
4. Reload and rerun the runtime phase; module APIs should appear.
5. Document what was stubbed in `summary.md`; never present stubbed data as
   real findings.

## 9. Pitfalls

- **Soft-404 / SPA catch-all**: any path returns 200 with the index HTML.
  Compare size/hash with a random path before believing a hit.
- **Wildcard API**: `/api/<random>` returning a generic success body means the
  backend answers everything; verify with a known endpoint and check content.
- **Minified names**: `a.b(c)` looks like nothing; search for string literals
  and anchor windows, not identifiers.
- **Duplicate endpoints**: same path with/without trailing slash, query strings,
  or base prefixes; normalize before counting.
- **Service workers / cache**: a cached old bundle hides new endpoints; use
  `browser reload` with cache disabled or a fresh profile.
- **CSP**: injected stubs may be blocked; check the console via
  `browser eval` / `screenshot` if `preload` seems ignored.
- **Token leakage**: never copy real tokens into reports; redact.

## 10. Output template

`summary.md`:

```markdown
# API surface — <host>

- App: SPA (React/Next.js/…) · Auth: bearer token in localStorage
- Static harvest: 132 endpoints, 41 routes (js bundles: 23)
- Runtime: 58 calls captured; shell mounted with stubbed permissions
- Interesting:
  - POST /api/admin/users/export — params: format, filters[]
  - POST /api/graphql — introspection enabled
  - WS /ws/notifications
- Gaps: login page not reachable; menu endpoint unknown
```

Files: `api_static.txt`, `routes.txt`, `param_candidates.json`,
`params_merged.json`, `config.json`, `summary.md`, `js/`.
