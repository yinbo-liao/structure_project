# Wave D operations & reliability report (2026-12-30)

Scope: Wave D from `docs/structure-project-upgrade-plan.md` / `docs/relay-task-breakdown.md`
(OPS-001 supply chain, OPS-002 observability, REL-001 background jobs, REL-005 backup/restore +
release checklist, REL-003/004 evidence refresh). No Wave E work was started.

## 1. Delivered items

### OPS-001 — dependency locking, image pins and supply-chain CI
- Added `backend/requirements.in` (intent) and generated **`backend/requirements.lock`**
  with `uv 0.11.9` (`uv pip compile backend/requirements.in --generate-hashes --python-version 3.11
  --no-header`): fully resolved transitive versions + SHA-256 hashes. Docker/CI install with
  `pip install --require-hashes -r backend/requirements.lock`.
- Pinned base images: backend `python:3.11-slim-bookworm`; frontend build `node:18.20-alpine`;
  nginx `nginx:1.27-alpine`; certbot `certbot/certbot:v3.2.0`; compose DB remains `postgres:16`
  matching CI.
- CI (`.github/workflows/deploy.yml`): lockfile installs/cache keys, coverage floor raised from
  55% to **65%**, added **gitleaks** secret scan, pip-audit against the lockfile, production
  npm audit via `frontend/scripts/audit_gate.js`, CodeQL retained.
- Dependency cleanup: moved build/test-only packages (`react-scripts`, TypeScript, types,
  Testing Library, ESLint/Jest) to `devDependencies`; applied compatible `npm audit fix`
  updates (production audit reduced from 66 findings to 2: 1 moderate + 1 high
  `react-router-dom` chain). Documented time-boxed exceptions/mitigations in
  `docs/security-exceptions.md` and `docs/supply-chain.md`:
  - Python: `PYSEC-2026-1325` (`ecdsa`), `PYSEC-2026-4298` (`python-jose`) — HS256-only explicit
    algorithm; no ECDSA/asymmetric input. `pip-audit ... --ignore-vuln ...` → **PASS**.
  - Frontend: `react-router` 6.x advisories allowlisted in `audit_gate.js`; v7 fix is a
    breaking Node 20 migration. `node scripts/audit_gate.js` → **PASS**.

### OPS-002 — observability
- Request logs are now **JSON lines** (`event=request`, timestamp, request_id, method, path,
  route template, status, duration_ms, user_id when authenticated); no tokens, headers,
  query secrets or request bodies are logged. `get_current_user` records `request.state.user_id`.
- Prometheus HTTP metrics (`mpdms_http_requests_total` counter and
  `mpdms_http_request_duration_seconds` histogram, labelled by method/route-template/status)
  are merged into `/metrics` alongside existing DB/process gauges; cardinality is bounded by
  route templates (`/api/v1/<route>`), unmatched paths use `unmatched`.
- Error handlers log structured JSON (`event=database_error` / `unhandled_error`,
  `request_id`, `path`, `error_type`), never leak raw exception text in API responses, and
  return `request_id` in the error body. Optional `SENTRY_DSN` hook initialises `sentry_sdk`
  when installed (send_default_pii=false); otherwise no-op.
- Tests: `backend/tests/test_observability.py` (JSON request log, token/body absence, metrics
  HTTP counters/histogram, optional error-tracking hook, safe error response/request id).
  `/metrics` sample saved at `.teamrelay/logs/wave-d/metrics-sample.txt`.

### REL-001 — background jobs
- New `BackgroundJob` model + Alembic migration `b7c8d9e0f1a2` (`background_jobs` with project/
  user FKs, kind, status, progress, payload/result JSON, error_message, timestamps + indexes).
- New `app/services/job_service.py`: durable queue row, bounded `ThreadPoolExecutor`
  (`JOB_MAX_WORKERS`, default 2), independent session per job, success/error result recording,
  `ASYNC_JOBS` opt-in flag, handlers for `ai_assistant_chat` and `ndt_sync_project`.
- New routes: `POST /api/v1/jobs` (202 submit), `GET /api/v1/jobs` (paginated, headers),
  `GET /api/v1/jobs/{job_id}` (poll result/error; project + owner/admin authz).
- Opt-in integration: `ASYNC_JOBS=true` makes `POST /api/v1/ai/assistant/chat` and
  `POST /api/v1/ndt-sync/sync/project/{id}` return `202` with a job payload; default remains
  synchronous, preserving existing tests/contracts. Upload endpoints stay synchronous through
  the hardened upload/idempotency pipeline (documented follow-up).
- Tests: `backend/tests/test_background_jobs.py` (lifecycle, failed job/rollback, project/owner
  authz, invalid kind, async opt-in for AI + NDT sync) + migration tests. Docs:
  `docs/background-jobs.md`.

### REL-005 — backup/restore drill + release checklist
- New `backend/scripts/backup_restore_drill.py`: refuses production-looking URLs, requires
  local test DB names, runs `pg_dump --format=plain`, restores into a fresh target DB, compares
  row counts for every public table (excluding `alembic_version`) and writes a JSON report with
  dump SHA-256. Ran on disposable PostgreSQL 18 with seeded data (2001 joints/materials):
  **PASS — 18 tables, dump 707,989 bytes, dump SHA-256
  `8c21449995074c18e66b86161d3a6da17c58490c11823459024a4f02c3acb81b`**; report SHA-256
  `B98CDCF7CC43A2D1B46F58ECA34040458F0ECA7097CA163DC7F09F91E3E44C43`.
- New `docs/release-checklist.md` covering metadata, CI gates, DB backup/migrations/rollback,
  config/cookies/proxy, deploy smoke URLs/headers, post-deploy monitoring, rollback procedure
  and evidence attachments.

### REL-003 / REL-004 follow-up — evidence refresh
- Node 18/20 requirement documented (CRA 5/Jest 27); coverage floor raised to 65% (current
  **71.14%**); fresh Wave D PostgreSQL 18 reports regenerated (see baseline hashes in
  `docs/performance-baseline.md`):
  - perf smoke **PASS** (health p95 3.2 ms, projects 7.8 ms, master-joint 14.4 ms, material
    14.4 ms, data-quality 9.0 ms, assistant 160.1 ms).
  - load test **PASS** — 86/86, 0 errors, 41.52 req/s; p95 master-joint 172.3 ms, material
    149.7 ms, data-quality 147.3 ms, assistant 254.3 ms.
  - PostgreSQL EXPLAIN **PASS** — required indexes present, no seq scan; master-joint page
    0.119 ms, material page 0.293 ms, unique lookup 0.043 ms, final accepted count 0.052 ms.
  - report SHA-256: perf `535369BD6860739AC5B6E4CFEE2D38CD5E5E1067D2E6FD9A16B8020ECBF54144`,
    load `442281F99155D6C7362052EC90032FB278449DA7241E26074A23882F35EC68FA`,
    explain `885299C1DD266E4E4A455B89B0C1A41F43B9934A111BC4267817A48A0C85D1E9`.

## 2. Verification summary

| Check | Result |
|---|---|
| Backend full suite (`python -m pytest tests -q`) | **PASS**, 277 tests, coverage **71.14%** |
| Wave D tests (`test_observability`, `test_background_jobs`, migrations, job lifecycle/authz/failure) | **PASS** |
| Frontend `tsc --noEmit`, `npm run build`, `Login.test.tsx` | **PASS** (3/3 Jest) |
| `node scripts/audit_gate.js` (production npm audit with documented exceptions) | **PASS** |
| `uvx pip-audit -r backend/requirements.lock --strict --ignore-vuln ...` | **PASS** (3 ignored, 0 unknown) |
| PostgreSQL 18 migration (`alembic upgrade head`, `alembic check`) | **PASS** |
| Backup/restore drill (`backup_restore_drill.py`) | **PASS** (18 tables matched) |
| PostgreSQL perf smoke / load test / EXPLAIN gate | **PASS** (reports refreshed) |
| Full QA gate (`qa_gate --profile full --run`) | **PASS**, evidence `20261230T142347Z` |
| Playwright seeded E2E (production build, `--bulk 60`) | **PASS 8/8** |

## 3. Residual risks / follow-ups

1. **Docker daemon unavailable** in this environment: Dockerfiles/compose pins and lockfile
   install were updated and lock generation/audits were validated, but a full `docker build`/
   `docker compose up` smoke was not run; run in CI/release staging.
2. **Audit exceptions** (see `docs/security-exceptions.md`): `python-jose`/`ecdsa` and
   `react-router` 6.x remain time-boxed exceptions with mitigations; plan PyJWT or a
   react-router v7 + Node 20 migration when feasible.
3. **Background jobs:** uploads and some other long-running endpoints remain synchronous;
   job worker threads have no hard cancellation (upstream timeouts bound calls); stale
   `running` jobs after a crash need operator requeue/remediation; no job cleanup/TTL yet.
4. **Sentry hook** is optional and no-op without `SENTRY_DSN` + `sentry_sdk`.
5. **NDT Requests/NDT Status frontend server-pagination migration** remains the Wave C
   documented UX-001 follow-up.
6. **Wave E** (UX-001..006) remains pending.
