# MPDMS Security & Performance Review — 2026-12-28

Scope: live verification of the FastAPI backend (SQLite, local dev) and the React
frontend, plus a manual review of authentication, authorization, input handling and
query patterns. Method: `scripts/verify_api.py` (live endpoint + authorization checks),
static frontend/OpenAPI contract check, Playwright endpoint audit over every routed
screen, and source review.

## 1. Issues found during verification and fixed in this pass

| # | Severity | Finding | Fix |
|---|----------|---------|-----|
| 1 | High (correctness / availability) | `backend/app/database.py` used `StaticPool` for file-backed SQLite. FastAPI runs sync handlers in a thread pool, so concurrent browser requests shared one SQLite connection. Live audit reproduced `sqlite3.InterfaceError: bad parameter or other API misuse`, `IndexError: tuple index out of range`, and spurious 404/500 responses (`/projects/{id}/summary`, `/structure/final-inspection`). A shared connection can also return another request's rows. | File SQLite now uses `NullPool` (one connection per session) with `PRAGMA busy_timeout=30000`, `journal_mode=WAL`, `synchronous=NORMAL`; `StaticPool` only for `:memory:`. Test: `backend/tests/test_database_pool.py`. |
| 2 | Medium (functional) | `POST /api/v1/ndt-sync/sync/all` was declared after `POST /ndt-sync/sync/{project_id}`, so "all" was captured as an int and always returned 422. | Declared `/sync/all` before `/sync/{project_id}` (`backend/app/routes/ndt_sync.py`). Tests in `backend/tests/test_contract_gaps.py`. |
| 3 | Medium (functional) | Frontend `ApiService` called endpoints that did not exist: `POST /structure/ndt-status-records/cleanup-orphaned` (invoked from the NDT Status UI), `POST /structure/ndt-status-records/backfill`, `DELETE /structure/ndt-requirements/{id}`, `GET /structure/material-register/{piece_mark_no}/lookup`, plus legacy `/material-inspection`. `GET/POST /structure/ndt-requirements` omitted `id`, so delete could not work from the UI. | Implemented the four structure endpoints (project-scoped, `require_editor`, `ensure_project_access`); NDT requirement responses now include `id`/`project_id`; removed the dead `/material-inspection` client methods and type. Tests in `backend/tests/test_contract_gaps.py` + `test_openapi_contract.py`. |
| 4 | Medium (functional / UX) | On page reload the selected project was silently dropped and users were bounced to `/projects`. `AuthContext` restored `selectedProject` in an effect that ran after `loading` flipped to `false`, so `ProjectRequiredRoute` redirected first; it also assumed `assigned_projects` was present on `/verify-token`'s slim user (it is not). | `initializeAuth` now loads the full user via `/users/me` and restores the selected project before `loading` becomes `false` (`frontend/src/contexts/AuthContext.tsx`). |
| 5 | Low (defense in depth) | `/user-management`, `/project-management`, `/audit-logs` were only wrapped in `ProtectedRoute` even though the backend restricts them to admins; the unused `AdminRoute` was dead code. Non-admins saw the pages and only got 403s after loading. | Wrapped the three screens in `AdminRoute` (`frontend/src/App.tsx`); the backend remains the authority. |
| 6 | Low (config hardening) | CORS fell back to the localhost origins in production when `ALLOW_ORIGINS` was unset, and `ALLOW_ORIGINS=*` would have been combined with `allow_credentials=True`. | `resolve_allow_origins()` in `backend/app/main.py`: explicit list only when set, `*` dropped with a warning, no origins in production unless configured (the nginx edge serves SPA + API same-origin). Tests: `backend/tests/test_cors_config.py`. |
| 7 | Low (accessibility) | Hidden file inputs in WPS/Welder registers had no accessible name (the `aria-label` sat on the wrapping button). | Moved `aria-label` onto the `<input type="file">` elements. |

## 2. Existing controls confirmed working

- **Authentication**: JWT HS256, 30-minute expiry, `token_version` revocation on logout,
  password change/reset; logout invalidates the token (`/verify-token` → 401 verified live).
- **Production fail-fast**: weak `SECRET_KEY`, `DEBUG=true`, weak `DEFAULT_ADMIN_PASSWORD`
  or weak DB credentials abort startup (`test_security_startup.py`).
- **Tenant isolation**: every id-based mutating structure route calls
  `ensure_project_access`; visitor writes, inspector admin actions and cross-project
  access verified live with dedicated users (`scripts/verify_api.py`, 121 checks).
- **Login lockout** (3 failures → 24 h), correct-password anti-DoS, rate limiting on
  login (5/min per IP, verified live returning 429), `/verify-token` and AI routes.
- **Edge headers**: nginx adds CSP, HSTS, X-Frame-Options DENY, nosniff, Referrer-Policy,
  Permissions-Policy; the app adds matching baseline headers and requires a token for
  `/metrics`.
- **Uploads**: size cap (20 MB) and extension/content-type checks on CSV/XLSX imports,
  logo data-URL validation.

## 3. Recommendations (not changed — need a design decision)

### Security
- **S-MED — Rate limiting is per-process.** Windows live in each uvicorn worker's memory,
  so N workers multiply the effective limit. Move to Redis (`app/cache.py` already
  supports it) when running with more than one worker, and make sure the proxy
  forwards the real client IP (`X-Forwarded-For`) before switching to per-IP limits.
- **S-MED — Login responses reveal account state.** The "2 attempt(s) left" and
  "Account suspended" messages are deliberate UX, but they confirm an email exists and
  its lock state. For internet-facing deployments consider uniform wording plus
  per-account throttling independent of IP (credential-stuffing defence).
- **S-LOW — JWT in `localStorage`.** Acceptable given strict CSP (`script-src 'self'`),
  but an `HttpOnly` refresh cookie with short-lived access tokens would remove the XSS
  token-theft path. This is a larger auth redesign.
- **S-LOW — No MFA** for admin accounts; consider TOTP for `admin` before exposing the
  app beyond the corporate network.

### Performance
- **P-MED — Project summary does ~25–40 aggregate queries per call** and the dashboard
  polls it every 10 s (`Dashboard.tsx`, `services/project_summary_service.py`). Options:
  cache the result briefly via `app/cache.py` (e.g. 15 s TTL keyed by `project_id`,
  invalidated on writes), or fold the counts into 2–3 grouped queries. A TTL cache would
  also slow writes-free polling but needs invalidation on the many write paths; the
  query consolidation is the lower-risk change.
- **P-MED — Unpaginated lists.** List routes default to `limit=1000` (max 5000) and the
  UI loads everything into DataGrid without server paging. Projects with tens of
  thousands of joints will hit the cap and "lose" rows. Add `total` + server-side
  pagination/sorting to master-joint-list / material / fitup / final / ndt-status.
- **P-LOW — Synchronous Excel parsing.** Uploads up to 20 MB are parsed with
  openpyxl/pandas inside the request thread, tying up a worker. Consider a lower size
  cap, streaming, or a background import job with progress status.
- **P-LOW — Startup log noise.** The startup bootstrap still runs `ALTER TABLE` for
  legacy `pipe_*` tables that no longer exist, logging ~15 warnings on every fresh DB.
  Drop the pipe entries from `COLUMN_MIGRATIONS` / unique-index bootstrap.
- **P-LOW — AI retrieval.** `rag_service` rebuilds BM25 per request from project rows;
  the cache in `app/cache.py` is only used by the legacy AI routes. Cache the index per
  `(project_id, data_version)` if the assistant sees regular use.

## 4. Verification evidence

- `scripts/verify_api.py`: 121 live API checks (all routes, negative cases, authz matrix)
  — all pass; `--contract` reports 0 unmatched frontend URLs.
- Playwright `frontend/e2e/endpoint-audit.spec.ts`: every routed screen, 136 API calls,
  no unexpected 4xx/5xx (repeat runs hit the 5/min login limit by design and pass once
  the window resets).
- ESLint (`npm run lint`, react-app config): 44 errors / 65 warnings → 0 / 0.
- `tsc --noEmit`: clean. Jest: 65 tests / 17 suites passing. Pytest: full suite passing.
