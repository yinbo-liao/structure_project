# MPDMS — Workspace Team Relay Task Breakdown

Created: 2026-12-28
Source review: static code review of `structure_project` (backend FastAPI/SQLAlchemy, frontend React/CRA/MUI, Docker/CI)
Purpose: prioritize security, UX, performance and reliability work for execution by **Window 1 (developer)** under review of **Window 2 (security monitor / coordinator)** through the Workspace Team Relay plugin.

> This document is a task backlog only. It does not modify relay state.
> Initialize a **fresh** `.teamrelay` ledger in the `structure_project` workspace before using these tasks — do not reuse the Home workspace ledger.
> Assign each task through the Team Relay panel (title, brief, acceptance criteria, required checks, write scope). Do not hand-edit `.teamrelay/state.json`.

---

## 1. Operating rules for both windows

### Window 1 — Developer
- Read `.teamrelay/DEVELOPER.md`; implement only the active task inside its write scope.
- `node .teamrelay/bin/relay.mjs start` → `heartbeat` (≥ every 15 min) → `submit --report-file <report.json>`.
- Never approve own work; never print/log/commit secrets or `.env` values; never weaken tests/security checks to pass.
- Record exact commands, exit codes and evidence paths in the report; call `block` with the exact missing item when stuck.

### Window 2 — Security monitor / coordinator
- Read `.teamrelay/COORDINATOR.md`; do not edit product files while a developer task is active.
- Before approving: read task, report, diff; independently rerun any missing/contradictory check.
- For every task verify: no secrets added, authorization unchanged or strengthened, tests added/updated, no insecure default reintroduced.
- Approve only when every acceptance criterion passes; otherwise request changes with exact command, expected vs observed, and correction scope.

### Baseline environment (from `CLAUDE.md`)
- Backend: `cd backend; python -m pytest tests -q` (Python 3.11+; system Python 3.13 works), `alembic upgrade head`, `alembic check`.
- Frontend: Node 18–20 required (`react-scripts` 5 / Jest 27); `npm run build`, `npx tsc --noEmit`, `CI=true npm test -- --watchAll=false` (slow; targeted tests while iterating).
- Docker: `docker compose config` / `docker compose up --build -d`.
- Security CI locally where available: `pip-audit --strict`, `npm audit --omit=dev --audit-level=high`.

---

## 2. Priority order and milestones

| Order | Task ID | Title | Priority | Est. size | Depends on |
|---|---|---|---|---|---|
| 1 | BL-001 | Reproducible local baseline and evidence report | P0 | S | — |
| 2 | SEC-001 | Remove insecure deployment defaults and add production fail-fast | P0 | M | BL-001 |
| 3 | SEC-002 | Edge security headers, CSP and TLS hardening | P0 | S | BL-001 |
| 4 | SEC-003 | Move session credential out of `localStorage` (cookie + CSRF) | P0 | L | SEC-002 |
| 5 | SEC-004 | Upload hardening: size/row caps, type/magic validation, reject macros | P1 | M | BL-001 |
| 6 | PERF-001 | Replace `exclude_with_fitup` OR-list with `NOT EXISTS` anti-join | P1 | S | BL-001 |
| 7 | PERF-002 | Server-side pagination and filtering for large list endpoints | P1 | L | PERF-001 |
| 8 | PERF-003 | Index audit and Alembic migration for common filters | P1 | M | PERF-002 |
| 9 | PERF-004 | Dashboard summary aggregation and short-lived cache | P1 | M | BL-001 |
| 10 | AUTHZ-001 | Standardize project authorization checks | P1 | M | BL-001 |
| 11 | PERF-005 | Eager loading / N+1 removal on scoped queries | P1 | M | AUTHZ-001 |
| 12 | SEC-005 | Proxy-aware rate limiting and shared (Redis) limiter/cache | P1 | M | BL-001 |
| 13 | SEC-006 | Audit log integrity, rotation and structured storage | P2 | M | BL-001 |
| 14 | SEC-007 | AI assistant hardening and quota controls | P2 | M | BL-001 |
| 15 | OPS-001 | Dependency pinning, base image upgrades and supply-chain CI | P1 | M | BL-001 |
| 16 | OPS-002 | Observability: request IDs, latency metrics, error tracking | P2 | M | BL-001 |
| 17 | REL-001 | Background jobs for imports, exports and AI requests | P2 | L | SEC-004, SEC-007 |
| 18 | REL-002 | Transaction boundaries and idempotency for sync/bulk operations | P1 | M | BL-001 |
| 19 | REL-003 | Test uplift: authz matrix, coverage floor, seeded e2e | P1 | L | BL-001 |
| 20 | REL-004 | Load/performance benchmark with realistic seed data | P1 | M | PERF-002, PERF-003 |
| 21 | REL-005 | Backup/restore drill and staging release checklist | P2 | S | BL-001 |
| 22 | UX-001 | Split and optimize large inspection screens | P2 | L | PERF-002 |
| 23 | UX-002 | Inline editing: optimistic updates, unsaved guard, concurrency | P1 | M | BL-001 |
| 24 | UX-003 | Error/validation mapping and consistent async states | P2 | M | BL-001 |
| 25 | UX-004 | Import preview with row-level error report | P2 | M | SEC-004 |
| 26 | UX-005 | Accessibility pass with axe tests | P2 | M | UX-003 |
| 27 | UX-006 | Dashboard refresh, last-updated and KPI drill-down | P2 | S | PERF-004 |

---

## 3. Detailed task breakdown

Each task uses the relay fields: **Title**, **Brief (spec)**, **Acceptance criteria**, **Required checks**, **Write scope**.

---

### BL-001 — Reproducible local baseline and evidence report (P0, S)

**Brief**
Establish a clean local environment (Python 3.11+ venv, Node 18/20 for frontend) and run the existing suites/build before any change. Write observed versions, timings, failures and flaky tests to `docs/baseline-report.md`. Do not fix product code in this task.

**Acceptance criteria**
- `docs/baseline-report.md` records: OS, Python/Node/npm versions, install commands, test counts/timings, pass/fail per suite, frontend build result and bundle sizes, any existing warnings.
- Fresh venv created outside tracked paths (e.g. `backend/.venv-local`, gitignored) and `requirements.txt` install succeeds; `npm ci` succeeds under Node 18/20.
- Backend `python -m pytest tests -q` result recorded; frontend `npx tsc --noEmit` and `npm run build` results recorded.
- No source files modified except the new report.

**Required checks**
- `python -m pytest tests -q` (record exit code and summary)
- `npx tsc --noEmit` (frontend)
- `npm run build` (frontend; record bundle size lines)

**Write scope**
- `docs/baseline-report.md`
- gitignored local env only (`.venv-local/`, `node_modules/`); no tracked source changes

---

### SEC-001 — Remove insecure deployment defaults and add production fail-fast (P0, M)

**Brief**
Eliminate usable insecure defaults in deployment configuration and documentation. Backend must refuse to start in production when required secrets/defaults are weak. Dev experience stays convenient via explicit development settings only.

**Acceptance criteria**
- `docker-compose.yml` and `deploy/docker-compose.yml`: no fallback `SECRET_KEY`, no default DB password `password123`, `DEBUG` defaults `false`, `ENVIRONMENT=production` set for backend service; database/backend ports not published publicly in production config (bind `127.0.0.1` for dev or remove in prod).
- Backend startup validation raises a clear error when `ENVIRONMENT=production` and (`SECRET_KEY` missing/weak/default, default admin password unchanged, or `DEBUG=true`).
- Default admin seeding uses `DEFAULT_ADMIN_PASSWORD` only; if seed password is used, `password_change_required=true` is enforced on first login.
- README quick-start updated: no default credentials advertised; documents required `.env` values and port changes.
- Tests added for production startup validation and default-admin behavior.

**Required checks**
- `python -m pytest tests -q` (targeted: `tests/test_health_and_auth.py`, new tests)
- `docker compose config` succeeds without warnings about unresolved defaults (document expected env file)
- `git grep -n "your-super-secret-key\\|password123\\|admin123"` shows only intentional docs/fixtures, not compose defaults

**Write scope**
- `docker-compose.yml`, `deploy/docker-compose.yml`
- `backend/app/main.py`, `backend/app/auth.py`, `backend/app/database.py` (startup validation only)
- `backend/tests/`
- `README.md`, `docs/environments.md`, `docs/production-deployment.md`, `deploy/production-deployment-guide.md`

---

### SEC-002 — Edge security headers, CSP and TLS hardening (P0, S)

**Brief**
Harden the frontend/edge nginx configuration with a strict Content-Security-Policy and baseline headers, prevent caching of `index.html`, and harden TLS protocols/ciphers in the TLS-terminating nginx template.

**Acceptance criteria**
- `frontend/nginx.conf`: adds `Content-Security-Policy` (no `unsafe-eval`; `unsafe-inline` minimized with documented reason for MUI/emotion styles if needed), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`/`frame-ancestors 'none'`, `Referrer-Policy`, `Permissions-Policy`; `index.html` served with `Cache-Control: no-cache`; hashed assets remain immutable.
- `nginx/nginx.conf`: explicit `ssl_protocols TLSv1.2 TLSv1.3`, modern cipher list, `ssl_prefer_server_ciphers off`, session cache; security headers on app and api servers where appropriate.
- App remains functional (login, project selection, dashboard load, MUI styles) with CSP applied — documented manual verification steps and screenshots/log notes.
- No inline script added to `frontend/public/index.html`.

**Required checks**
- `npm run build` (frontend)
- `docker compose --profile tls config` (renders valid nginx template)
- Manual curl/browser header check recorded in report (`curl -I` output showing CSP/headers)

**Write scope**
- `frontend/nginx.conf`, `nginx/nginx.conf`, `frontend/public/index.html` (only if strictly needed)
- `docs/` note if behavior documented

---

### SEC-003 — Move session credential out of `localStorage` (P0, L)

**Brief**
Stop storing the JWT in `localStorage`. Implement an HttpOnly, Secure, SameSite session cookie with CSRF protection (double-submit token or SameSite=Strict + origin check), keeping existing role/project behavior and token revocation. If a cookie flow is rejected by constraints, document the decision and implement the strongest alternative (short-lived in-memory token + refresh cookie) with rationale in `docs/adr/`.

**Acceptance criteria**
- Backend login sets HttpOnly cookie (`Secure` when HTTPS/prod, `SameSite=Strict` or `Lax`), logout clears it; `get_current_user` accepts cookie (and Bearer for API clients/tests with explicit compatibility policy).
- CSRF protection implemented and tested for cookie-authenticated mutations (token or strict origin/referrer + custom header check).
- Frontend `AuthContext`/`api.ts` no longer read/write `token` in `localStorage`; existing 401 redirect and selected-project behavior preserved.
- Token revocation (`token_version`) still works via cookie; tests for login/logout/refresh/revocation updated/added.
- E2E login flow updated and passing (or documented blocked only if Playwright browsers unavailable, with runnable steps).

**Required checks**
- `python -m pytest tests -q` (auth/token/authorization tests)
- `npx tsc --noEmit`
- `CI=true npm test -- --watchAll=false --runTestsByPath src/components/Auth/Login.test.tsx`
- e2e login spec (if browser installed)

**Write scope**
- `backend/app/auth.py`, `backend/app/routes/auth.py`, `backend/app/main.py` (CORS credentials/cookies)
- `backend/tests/`
- `frontend/src/contexts/AuthContext.tsx`, `frontend/src/services/api.ts`, auth-related tests/e2e
- `docs/adr/` (decision record)

---

### SEC-004 — Upload hardening: size/row caps, type/magic validation, reject macros (P1, M)

**Brief**
Harden all Excel/CSV upload endpoints (`structure_inspections.py` upload handlers) against memory/CPU exhaustion and dangerous files.

**Acceptance criteria**
- Central helper enforces max upload bytes (configurable env, default e.g. 15 MB), max rows (configurable), allowed extensions `.csv/.xlsx/.xls` only, **rejects `.xlsm`/macro-enabled** files, verifies content via magic bytes/signature in addition to extension/content type, sanitizes filename.
- Reads file in bounded way; oversized or malformed files return 413/400 with clear message; no unhandled exception/500.
- Tests cover oversized file, wrong magic, `.xlsm` rejection, malformed workbook, row-limit overflow.
- Response includes row-level error summary for invalid rows where practical (or existing behavior documented).

**Required checks**
- `python -m pytest tests -q` (upload tests + new security tests)
- Recorded evidence of max-size rejection and `.xlsm` rejection

**Write scope**
- `backend/app/routes/structure_inspections.py` (upload helpers/endpoints)
- shared helper under `backend/app/utils/`
- `backend/tests/test_*upload*.py`

---

### PERF-001 — Replace `exclude_with_fitup` OR-list with `NOT EXISTS` anti-join (P1, S)

**Brief**
The `exclude_with_fitup` filter in `GET /structure/master-joint-list` materializes every fit-up joint and builds one OR clause per tuple. Replace with a SQL anti-join (`NOT EXISTS` correlated subquery or `LEFT JOIN ... IS NULL`) keyed on the same tuple `(project_id, draw_no, structure_category, page_no, drawing_rev, joint_no)`.

**Acceptance criteria**
- Behavior identical for empty filter data, partial matches, and full matches (DB-level tests on SQLite + at least SQLite check for Postgres-compatible SQL).
- No OR-list construction; parameter count constant.
- Query plan / timing recorded for a seeded large dataset (≥ 2k joints) showing improvement or no regression.
- No N+1 or extra `all()` materialization of fit-up rows.

**Required checks**
- `python -m pytest tests -q`
- Seeded benchmark snippet output recorded in report

**Write scope**
- `backend/app/routes/structure_inspections.py` (master-joint-list endpoint only)
- `backend/tests/` (master joint tests)

---

### PERF-002 — Server-side pagination and filtering for large list endpoints (P1, L)

**Brief**
Add proper pagination metadata (`total`, `limit`, `skip`, optional `sort`) and server-side filtering to large list endpoints while keeping backward compatibility (existing default `limit=1000` behavior must not silently break callers). Update frontend tables to request pages instead of loading all rows.

**Acceptance criteria**
- Endpoints updated: `structure/master-joint-list`, `structure/material-register`, `structure/fitup-inspection`, `structure/final-inspection`, `structure/ndt-requests`, `structure/ndt-status-records` (and `wps-register`, `welder-register` if large).
- Response schema compatible (list + headers or additive wrapper agreed and documented); existing clients continue to work with legacy `skip/limit` params; `test_openapi_contract.py` updated intentionally.
- Frontend large screens use server pagination/filtering (MUI DataGrid `paginationMode="server"`/`filterMode="server"` or equivalent) with loading state per page.
- Tests: pagination boundaries, filters combined with project scope, unauthorized project returns 403/404 consistently.
- UI verification notes for each updated screen (page next/prev, filter, empty page).

**Required checks**
- `python -m pytest tests -q`
- `npx tsc --noEmit`
- `npm run build`
- targeted frontend tests for updated screens

**Write scope**
- `backend/app/routes/structure_inspections.py`, `backend/app/schemas.py`, `backend/tests/`
- `frontend/src/services/api.ts`, `frontend/src/types/index.ts`, relevant `frontend/src/components/Inspection/*`
- `docs/` API notes

---

### PERF-003 — Index audit and Alembic migration for common filters (P1, M)

**Brief**
Audit query patterns in list/dashboard endpoints and add missing composite indexes (project_id + filter/order columns) in a new Alembic revision; align with existing `b1f2c3d4e5f6_performance_indexes` pattern.

**Acceptance criteria**
- Index review documented in report for: `structure_master_joint_list` (project_id, draw_no, joint_no, block_no, structure_category, page_no), `structure_material_register`, `structure_fitup_inspection`, `structure_final_inspection`, `structure_ndt_requests`, `structure_ndt_status_records`, `welders/wps` tables as applicable.
- New Alembic migration adds missing indexes in both SQLite-compatible and Postgres-compatible form, with downgrade; `alembic upgrade head` + `alembic check` pass.
- No duplicate indexes; tests/migration tests updated.
- EXPLAIN/query plan evidence before/after for at least two representative queries.

**Required checks**
- `alembic upgrade head && alembic check` (backend)
- `python -m pytest tests -q` (migration tests)

**Write scope**
- `backend/alembic/versions/<new_revision>.py`
- `backend/app/models.py` (index declarations if used)
- `backend/tests/test_migrations.py`

---

### PERF-004 — Dashboard summary aggregation and short-lived cache (P1, M)

**Brief**
Reduce the sequence of individual `count()` queries in `project_summary_service.py` into fewer aggregated queries (conditional aggregation or grouped subqueries), and add a short-lived cache per project with explicit invalidation on writes where safe.

**Acceptance criteria**
- Summary endpoint executes ≤ ~4 SQL statements instead of ~15–20 (measure and record actual statement count via SQLAlchemy event listener in tests/benchmark).
- Numbers remain identical to previous implementation for a seeded dataset (regression test comparing counts).
- Cache (optional env `SUMMARY_CACHE_TTL_SECONDS`, default small or disabled) returns cached data, invalidates on relevant write endpoints, and never leaks across projects.
- Tests cover empty project, project with data, cache invalidation.

**Required checks**
- `python -m pytest tests -q` (summary/service tests)
- Query-count benchmark output recorded

**Write scope**
- `backend/app/services/project_summary_service.py`
- `backend/app/cache.py`
- write endpoints for cache invalidation if needed
- `backend/tests/test_project_summary_*.py`

---

### AUTHZ-001 — Standardize project authorization checks (P1, M)

**Brief**
Replace legacy `current_user.assigned_projects` membership checks in `projects.py`, `ai.py`, and `structure_inspections.py` list endpoints with the single `ensure_project_access` / `user_can_access_project` helper (direct `user_projects` query). Ensure every project-scoped read/write uses the helper.

**Acceptance criteria**
- All project-scoped endpoints use the helper; grep shows no remaining legacy membership patterns except documented compatibility.
- Authorization matrix tests pass: admin / assigned inspector / unassigned inspector / assigned visitor / unassigned visitor × list/read/create/update/delete/project-summary/AI endpoints.
- Cross-project access attempts return 403 (or 404 per policy) consistently; no data leakage in list endpoints when `project_id` omitted.
- Existing tests updated; no behavior regressions.

**Required checks**
- `python -m pytest tests -q` (authorization tests)

**Write scope**
- `backend/app/auth.py`, `backend/app/routes/projects.py`, `backend/app/routes/ai.py`, `backend/app/routes/structure_inspections.py`
- `backend/tests/test_authorization.py`

---

### PERF-005 — Eager loading / N+1 removal on scoped queries (P1, M)

**Brief**
Review ORM serialization paths for lazy-load N+1 patterns and add explicit eager loading (`selectinload` / `joinedload`) where relationships are serialized, while avoiding Cartesian blowups.

**Acceptance criteria**
- Query-count tests for representative endpoints (list + detail + dashboard) demonstrate no N+1 (≤ constant statements independent of row count).
- No duplicate rows introduced from joins; existing response schemas unchanged.
- Documented list of changed queries in report.

**Required checks**
- `python -m pytest tests -q`
- Query-count evidence (SQLAlchemy `before_cursor_execute` counter) recorded

**Write scope**
- `backend/app/routes/*.py`, `backend/app/services/*.py`
- `backend/tests/`

---

### SEC-005 — Proxy-aware rate limiting and shared (Redis) limiter/cache (P1, M)

**Brief**
Make rate limiting correct behind nginx and consistent across multiple workers: trust only the configured proxy for client IP, configure uvicorn proxy headers appropriately, and use Redis (when `REDIS_URL` set) for sliding-window limits/cache with safe in-memory fallback for single-process dev.

**Acceptance criteria**
- Client IP resolution ignores spoofed `X-Forwarded-For` unless request comes from trusted proxy; configurable trusted proxies.
- Redis-backed limiter works across processes (unit/integration test with mock or fakeredis if available; graceful fallback when Redis down documented).
- 429 responses include `Retry-After`; login limiter behavior preserved (5/min per IP) and tests pass.
- Deployment docs list required proxy header settings for uvicorn/nginx.

**Required checks**
- `python -m pytest tests -q` (rate limit/auth tests)

**Write scope**
- `backend/app/rate_limit.py`, `backend/app/cache.py`, `backend/app/main.py` (middleware/startup)
- `backend/app/routes/auth.py` (IP helper usage)
- `backend/tests/test_rate_limit.py`
- `docs/environments.md`, `docs/production-deployment.md`

---

### SEC-006 — Audit log integrity, rotation and structured storage (P2, M)

**Brief**
Move audit logging from unbounded local JSONL files to a durable, queryable, tamper-evident store with rotation/retention; preserve admin-only read endpoints.

**Acceptance criteria**
- New `audit_logs` table (Alembic migration) with timestamp, actor, action, entity, project_id, details JSON, optional hash chain/prev_hash; indexes for date/project.
- Existing admin audit endpoints read from DB with pagination; old file logs can be migrated/imported via script (documented).
- No secrets/PII leaked into audit details; retention/rotation policy documented (e.g. keep N days).
- Tests for write path, read authorization (admin only), pagination, tamper-evidence if implemented.

**Required checks**
- `alembic upgrade head && alembic check`
- `python -m pytest tests -q`

**Write scope**
- `backend/alembic/versions/<new_revision>.py`
- `backend/app/models.py`, `backend/app/routes/structure_inspections.py` (`_audit` and audit endpoints)
- `backend/tests/`
- `docs/`

---

### SEC-007 — AI assistant hardening and quota controls (P2, M)

**Brief**
Harden the AI assistant and legacy AI endpoints against abuse, prompt injection and data exfiltration: enforce per-user quotas, cap tool output/context sizes, sanitize prompt context, add request timeouts and audit logging, and verify project scoping for every tool.

**Acceptance criteria**
- Per-user and per-project quotas configurable (env) enforced with 429; Redis-backed when available.
- Request timeout + max tokens/tool rounds enforced; upstream failures clean 502 (existing behavior preserved).
- Prompt context excludes secrets/env and caps record snippets; tool outputs truncated with documented limits; project scoping tests for every tool.
- Audit record per AI request (user, project, model, tokens, duration, fallback flag) without sensitive content.
- Tests cover quota, timeout/failure, scoping, no-secret-in-prompt.

**Required checks**
- `python -m pytest tests -q` (ai tests)
- Offline eval: `python backend/scripts/ai_eval.py --mode fake` (or documented invocation from backend dir)

**Write scope**
- `backend/app/routes/ai.py`, `backend/app/routes/ai_assistant.py`
- `backend/app/services/assistant_graph.py`, `assistant_service.py`, `llm_client.py`, `rag_service.py`, `ai_memory_service.py`
- `backend/tests/test_ai_*.py`, `test_assistant_*.py`

---

### OPS-001 — Dependency pinning, base image upgrades and supply-chain CI (P1, M)

**Brief**
Pin Python dependencies with hashes (lockfile), pin Docker base images to supported versions, upgrade PostgreSQL compose image to match CI (16), and strengthen CI supply-chain checks.

**Acceptance criteria**
- `backend/requirements.txt` (or `requirements.in`) compiled to a hashed lockfile used by `Dockerfile`, CI, and docs; install with `--require-hashes` in CI; documented update command.
- `docker-compose.yml` db image upgraded to `postgres:16` (matching CI migration job) with backup/restore note; base images pinned to specific versions/digests (Python 3.11-slim, Node 18/20, nginx stable/alpine pinned).
- CI `.github/workflows/deploy.yml`: adds secret scanning (e.g. gitleaks) and keeps pip-audit/npm audit/CodeQL; workflow fails on high findings as configured.
- `pip-audit --strict` and `npm audit --omit=dev --audit-level=high` pass or exceptions documented.

**Required checks**
- `pip-audit -r <lockfile> --strict` (or documented equivalent)
- `npm audit --omit=dev --audit-level=high` (frontend)
- `python -m pytest tests -q`
- `docker compose config`

**Write scope**
- `backend/requirements*.txt`, `backend/Dockerfile`, `frontend/Dockerfile`
- `docker-compose.yml`, `deploy/docker-compose.yml`
- `.github/workflows/deploy.yml`
- `docs/`

---

### OPS-002 — Observability: request IDs, latency metrics, error tracking (P2, M)

**Brief**
Add production observability hooks: structured logs with request/correlation IDs, Prometheus HTTP metrics (request count, latency histogram, 5xx rate), and an error-tracking integration point (configurable DSN) without adding secrets to logs.

**Acceptance criteria**
- Middleware assigns/propagates `X-Request-ID`, logs structured JSON fields (method, path, status, duration, user id if authenticated) and never logs tokens/passwords/bodies.
- `/metrics` exposes HTTP request count and latency histogram per route template (bounded cardinality).
- Error handlers log with request ID; optional Sentry-style hook behind env flag (no-op if unset).
- Tests for request-ID propagation and metrics endpoint access control (existing admin/token gate preserved).

**Required checks**
- `python -m pytest tests -q`
- Manual `/metrics` sample output recorded

**Write scope**
- `backend/app/main.py`, new middleware module under `backend/app/`
- `backend/tests/test_health_and_auth.py` or new test
- `docs/production-deployment.md`

---

### REL-001 — Background jobs for imports, exports and AI requests (P2, L)

**Brief**
Move long-running work (Excel/CSV imports, large exports, AI assistant calls) off the request thread into a background job mechanism with status polling, progress and bounded concurrency. Redis/RQ or FastAPI BackgroundTasks + job table acceptable if reliability requirements met.

**Acceptance criteria**
- Job model/table + endpoints: submit → `job_id`, poll status (`queued|running|succeeded|failed|partial`), fetch result/error report; admin/user access scoped by project.
- Upload and AI paths use jobs (or documented opt-in via `ASYNC_JOBS=true` with sync fallback) with existing sync behavior preserved for tests if needed.
- Concurrency and timeouts bounded; failed jobs record error summary; no partial writes on failure (transaction boundary).
- Tests for job lifecycle, authorization, failure path; UI progress polling for import flow documented.

**Required checks**
- `alembic upgrade head && alembic check` (if table added)
- `python -m pytest tests -q`
- `npx tsc --noEmit` if frontend touched

**Write scope**
- new `backend/app/jobs/` (or service)
- `backend/app/routes/structure_inspections.py` (upload/export endpoints), `ai_assistant.py`
- `backend/app/models.py`, migration, tests, `frontend/src/services/api.ts` + import component

---

### REL-002 — Transaction boundaries and idempotency for sync/bulk operations (P1, M)

**Brief**
Ensure multi-write operations (NDT sync, bulk fit-up/final creation, sync-materials, bulk updates) are atomic and safe to retry (idempotency key or natural-key upsert), preventing partial data or duplicates under retries/concurrent requests.

**Acceptance criteria**
- All multi-write endpoints wrap writes in a single transaction; failure rolls back all changes.
- Natural-key uniqueness constraints exist for bulk-created records (e.g. master joint ↔ fit-up relation) or documented upsert behavior; duplicate submissions are idempotent or return clear 409.
- Concurrency test/simulation demonstrates no duplicate/partial records.
- Tests for rollback-on-failure and duplicate submission.

**Required checks**
- `python -m pytest tests -q` (ndt sync/master joint/upload tests)

**Write scope**
- `backend/app/routes/structure_inspections.py`, `backend/app/services/ndt_sync_service.py`
- `backend/app/models.py`, migration if constraints added
- `backend/tests/`

---

### REL-003 — Test uplift: authz matrix, coverage floor, seeded e2e (P1, L)

**Brief**
Raise quality gates: add a systematic authorization test matrix, increase backend coverage floor in CI, ensure seeded Playwright e2e covers login → project → material → fit-up → final → NDT request flow, and add frontend tests for critical screens.

**Acceptance criteria**
- `backend/tests/test_authorization_matrix.py` covers role × assignment × endpoint classes; all endpoints included in route inventory.
- Backend coverage measured; CI floor raised from 55% to ≥ 65% (or justified target documented); no test flakes.
- Playwright e2e flow runs against seeded test data with documented command; auth-required spec uses env credentials documented in `docs/environments.md`.
- Frontend critical screen tests pass under Node 18 per `CLAUDE.md` (documented command).

**Required checks**
- `python -m pytest tests -q --cov=app --cov-fail-under=<new floor>`
- `CI=true npm test -- --watchAll=false` (or documented Node 18 invocation)
- `npm run e2e` (against running stack, if available)

**Write scope**
- `backend/tests/`, `.github/workflows/deploy.yml` (coverage floor)
- `frontend/e2e/`, `frontend/src/components/**/*.test.tsx`
- `docs/environments.md`

---

### REL-004 — Load/performance benchmark with realistic seed data (P1, M)

**Brief**
Create a reproducible seed script (e.g. ≥ 2 projects, ≥ 2,000 joints, fit-up/final/NDT records) and a lightweight load test (k6/Locust/PowerShell/python script) measuring list endpoints, dashboard summary and login; record p95 latency and error rate; identify bottlenecks before/after PERF tasks.

**Acceptance criteria**
- `backend/scripts/seed_benchmark_data.py` (or similar) documented, works against SQLite dev and Postgres.
- Load script + `docs/performance-report.md` with p50/p95/p99, RPS, error rate, payload sizes for key endpoints; run before and after PERF-001/002/003 where applicable.
- Frontend initial bundle sizes recorded from `npm run build`.
- No production data touched.

**Required checks**
- Benchmark script runs locally; results appended to `docs/performance-report.md`
- `python -m pytest tests -q` unaffected

**Write scope**
- `backend/scripts/seed_benchmark_data.py` (new), load test script under `scripts/` or `docs/`
- `docs/performance-report.md`

---

### REL-005 — Backup/restore drill and staging release checklist (P2, S)

**Brief**
Verify backup/restore commands from README against PostgreSQL compose, and write a concise release checklist (pre-deploy checks, migration + rollback, smoke tests, backup verification, secret rotation).

**Acceptance criteria**
- Documented drill: dump DB, restore into fresh container, verify row counts for key tables; evidence recorded (commands/results).
- `docs/release-checklist.md` includes: CI green, `alembic upgrade head`, backup taken, rollback steps, smoke test URLs, header/security checks, version/tag, post-deploy monitoring window.
- Scripts under `scripts/` if helpful (PowerShell/bash) with usage docs.

**Required checks**
- Drill commands run locally (Docker available) with results recorded
- Documentation reviewed for accuracy

**Write scope**
- `docs/release-checklist.md`, `scripts/` backup helper scripts, `docs/production-deployment.md`

---

### UX-001 — Split and optimize large inspection screens (P2, L)

**Brief**
Refactor the largest screens (`NDTStatus.tsx`, `StructureFinalInspection.tsx`, `StructureFitUpInspection.tsx`, `masterjointlist.tsx`, `MaterialRegister.tsx`) into smaller components/hooks, add memoization and server pagination integration from PERF-002, and reduce re-renders.

**Acceptance criteria**
- Each screen has focused subcomponents/hooks; no single component file > ~600 lines (target, documented exceptions).
- Server pagination/filtering wired per PERF-002; row actions preserve behavior.
- `React.memo`/`useMemo`/`useCallback` used where profiling shows benefit; no unnecessary full-list re-renders on selection/edit.
- Existing tests pass + at least one new test per refactored screen covering key user flow.

**Required checks**
- `npx tsc --noEmit`
- `npm run build`
- targeted jest tests (Node 18 per CLAUDE.md)

**Write scope**
- `frontend/src/components/Inspection/*`, new subcomponents/hooks under `frontend/src/components/Inspection/`
- `frontend/src/components/Inspection/*.test.tsx`

---

### UX-002 — Inline editing: optimistic updates, unsaved guard, concurrency (P1, M)

**Brief**
Improve inline editing UX and data safety: optimistic UI with rollback on error, unsaved-changes navigation guard, and conflict detection (`updated_at`/version) so concurrent edits by two inspectors do not silently overwrite each other.

**Acceptance criteria**
- Backend update endpoints accept/validate last-known `updated_at` (or version) and return 409 with current record on conflict; existing clients without version still work during transition or documented breaking change.
- Frontend `EditableTable` and screens show per-row saving spinner, rollback + error toast on failure, and warn before leaving with unsaved edits.
- Tests for conflict response (backend) and optimistic/rollback behavior (frontend).

**Required checks**
- `python -m pytest tests -q`
- `npx tsc --noEmit`
- targeted frontend tests

**Write scope**
- `backend/app/routes/structure_inspections.py` (update handlers), `backend/app/schemas.py`, `backend/tests/`
- `frontend/src/components/Common/EditableTable.tsx`, inspection screens, tests

---

### UX-003 — Error/validation mapping and consistent async states (P2, M)

**Brief**
Map FastAPI 422 validation errors to user-friendly field messages; audit all screens for Loading/Empty/Error/Forbidden consistency using shared `AsyncState`; standardize network error toast (no raw stack traces).

**Acceptance criteria**
- Shared error normalizer in `services/api.ts` parses 422 detail arrays into field → message; login/upload/edit forms display them inline.
- All data screens use shared async states; no blank screen on error; retry button works.
- Tests with mocked 422/500/403 responses.

**Required checks**
- `npx tsc --noEmit`
- targeted frontend tests
- `python -m pytest tests -q` (if backend message format adjusted)

**Write scope**
- `frontend/src/services/api.ts`, `frontend/src/components/Common/*`, affected screens/tests

---

### UX-004 — Import preview with row-level error report (P2, M)

**Brief**
Before committing an Excel/CSV import, show a preview summary (valid rows, invalid rows with row number/reason) and allow download of error rows; after SEC-004 limits are enforced.

**Acceptance criteria**
- Backend dry-run/preview mode (or job) returns preview + row errors without writing; commit endpoint applies validated rows only (or all-or-nothing policy clearly documented).
- Frontend upload flow shows preview table/summary and error CSV download.
- Tests for preview parse errors and commit behavior.

**Required checks**
- `python -m pytest tests -q`
- `npx tsc --noEmit`, targeted frontend tests

**Write scope**
- upload endpoints/helpers, `frontend/src/components/Inspection/*` upload dialogs, tests

---

### UX-005 — Accessibility pass with axe tests (P2, M)

**Brief**
Audit key screens (Login, Layout/nav, ProjectSelection, Dashboard, one table screen, dialogs) with `jest-axe` and manual keyboard check; fix labels, focus management, contrast and aria-live status announcements.

**Acceptance criteria**
- jest-axe tests added for Login, Layout, ProjectSelection, Dashboard, and one inspection table/dialog; zero serious/critical violations (documented justified exceptions).
- All form inputs have labels; dialogs trap/restore focus; tables have accessible names; status changes announced (aria-live).
- Manual keyboard walkthrough recorded in report.

**Required checks**
- targeted jest/axe tests
- `npx tsc --noEmit`

**Write scope**
- `frontend/src/components/**/*.tsx` (a11y fixes) and colocated tests

---

### UX-006 — Dashboard refresh, last-updated and KPI drill-down (P2, S)

**Brief**
Add explicit "last updated" timestamp, manual refresh, optional auto-refresh (configurable), and make KPI cards clickable to navigate to the corresponding filtered list screen.

**Acceptance criteria**
- Dashboard shows last-updated time; refresh button reloads summary (uses PERF-004 cache semantics); optional polling off by default or configurable.
- KPI card click navigates to correct list with filter params understood by the list endpoint/UI.
- Tests for refresh state and navigation.

**Required checks**
- `npx tsc --noEmit`
- targeted frontend tests

**Write scope**
- `frontend/src/components/Dashboard/*`, `frontend/src/components/ProjectSelection/*` if needed, tests

---

## 4. Suggested relay assignment waves

| Wave | Tasks | Rationale |
|---|---|---|
| Wave 1 — Baseline & deploy safety | BL-001, SEC-001, SEC-002 | No dependencies; lowers immediate exposure before any feature work |
| Wave 2 — Data & auth hardening | SEC-003, SEC-004, AUTHZ-001, REL-002 | Security boundary + data integrity |
| Wave 3 — Performance core | PERF-001, PERF-002, PERF-003, PERF-004, PERF-005 | Needs baseline and pagination contract decisions |
| Wave 4 — Ops & supply chain | OPS-001, SEC-005, SEC-006, SEC-007, OPS-002, REL-005 | Operational readiness |
| Wave 5 — UX & testing | UX-001..UX-006, REL-003, REL-004, REL-001 | Builds on pagination/perf APIs and upload hardening |

## 5. Global definition of done (Window 2 approval gate)

- [ ] Only files inside the task's write scope changed (plus tests/docs as specified).
- [ ] All required checks ran with exact commands and exit codes recorded; failures not hidden.
- [ ] New/changed backend behavior has pytest coverage; changed frontend behavior has test or documented manual verification.
- [ ] Authorization unchanged or strengthened on every touched endpoint; no secrets/keys logged, printed, or committed.
- [ ] No insecure default, no test weakening, no skipped tests added without justification.
- [ ] Evidence paths exist under `.teamrelay/logs/` and report references them.
- [ ] For performance tasks: before/after numbers or query counts recorded.
- [ ] For security tasks: Window 2 independent verification command/output recorded in review note.
