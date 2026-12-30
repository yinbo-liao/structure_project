# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

**MPDMS (Multi-Project Data Management System)** is an inspection/QA record system for fabrication projects. The active domain is **structure** projects (pipe tables exist as abstract bases but the concrete pipe models are not registered); data flows Material Register → Fit-up → Final Inspection → NDT Request/Status, with WPS and Welder registers and a project dashboard.

## Stack and entry points

- **Backend**: FastAPI + synchronous SQLAlchemy 2.x + Pydantic v2, Python 3.11+ (`backend/app/main.py` is the app).
- **Frontend**: React 18 + TypeScript + Create React App (`react-scripts`) + MUI 5, entry `frontend/src/App.tsx`.
- **DB**: SQLite by default (despite the README); PostgreSQL when `DB_TYPE` is not `sqlite`.
- **Auth**: JWT (HS256, 30 min) via `Authorization: Bearer`; roles `admin`, `inspector`, `visitor`.
- **AI**: DeepSeek-compatible chat API, optional; mock output when no key.
- **Deploy**: Docker Compose (`db`/`backend`/`frontend`/`nginx`) and a GitHub Actions workflow that syncs a build to a server.

## Commands

### Backend (run from `backend/`)

```powershell
# Local dev (system Python works: 3.13 is installed; the checked-in venv311 is often broken)
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# or the wrapper (supports dev flags)
..\scripts\start-backend.ps1 -Reload -UseSqlite -BypassLogin
```

Required/important env: `SECRET_KEY` (required when `ENVIRONMENT=production`), `ENVIRONMENT`, `DATABASE_URL`, `DB_TYPE=postgres` to leave SQLite, `ALLOW_ORIGINS`, `ALLOWED_HOSTS`, `DEFAULT_ADMIN_PASSWORD`, `DEEPSEEK_API_KEY`, `REDIS_URL`.

`DB_TYPE` defaults to `sqlite`, so the app ignores `DATABASE_URL` unless you set `DB_TYPE=postgres` (or another non-`sqlite` value).

```powershell
# Tests (pytest suite lives in backend/tests; uses a temp SQLite DB)
cd backend
python -m pytest tests -q          # 245 tests, all passing as of 2026-12-30 (Wave B)
python -m pytest tests -q --cov=app --cov-report=term-missing --cov-fail-under=55  # CI gate
python -m pytest tests/test_authorization.py::test_name -q

# Migrations (Alembic owns the schema)
alembic upgrade head
alembic current
alembic check                      # fails when models and migrations drift
alembic revision --autogenerate -m "describe change"
alembic downgrade -1
```

### Frontend (run from `frontend/`)

```powershell
npm start                 # CRA dev server, port 5000 via .env
npm run build             # production bundle in frontend/build
npx tsc --noEmit          # typecheck
CI=true npm test -- --watchAll=false                 # all tests
CI=true npm test -- --watchAll=false -t "dashboard"  # single test by name
```

Tests are slow (~4 min) because CRA runs the full jest transform; run targeted tests while iterating. Tests are colocated as `src/components/**/*.test.tsx` (there is no `src/__tests__` dir). There is no lint script — `npm run build` runs the CRA ESLint pass.

**Node version**: the repo uses `react-scripts` 5 / Jest 27, which needs Node 18–20 (CI pins 18). On Node 24 (this machine's default) `npm test` stalls. Without nvm/volta, run jest through an on-demand Node 18:

```powershell
CI=true npx -y node@18.20.4 node_modules/react-scripts/bin/react-scripts.js test --watchAll=false --runTestsByPath src/components/Auth/Login.test.tsx
```

The first run in a session pays a large transform cost (~3 min per file). `src/setupTests.ts` globally loads `@testing-library/jest-dom`; `jest-axe` is available for accessibility checks (`expect.extend(toHaveNoViolations)` per suite).

**E2E**: `frontend/e2e/*.spec.ts` run with Playwright (`npm run e2e`, first time `npm run e2e:install`) against an already-running frontend + backend — they are not part of `npm test`. The authenticated flow is skipped unless `E2E_EMAIL`/`E2E_PASSWORD` are set; `E2E_BASE_URL` overrides the default `http://localhost:5000`. See `docs/environments.md`.

### Docker

```powershell
docker compose up --build -d
docker compose logs -f backend
docker compose exec db psql -U postgres -d project_management
```

## Backend architecture

```
backend/app/
  main.py          app factory, middleware, startup DB bootstrap, /health /health/live /health/ready /metrics
  database.py      engine + pooling + get_db dependency
  models.py        all ORM models (single file)
  schemas.py       all Pydantic DTOs (single file)
  auth.py          hashing, JWT, get_current_user + role dependencies
  idempotency.py   durable Idempotency-Key replay/reservation helper (POST assistant chat)
  cache.py         optional Redis with in-memory fallback
  routes/          auth, users, projects, structure_inspections, templates, ai (legacy), ai_assistant, ndt_sync
  services/        ndt_sync_service (master-joint ↔ NDT status sync), backend_strategy_service,
                   assistant_graph/assistant_service/llm_client (AI chat), rag_service (BM25),
                   data_quality_service, ai_memory_service, ai_eval_service, project_summary_service
  utils/           NDT report-number validation, weld-length math
backend/scripts/   ai_eval.py (offline golden eval), seed_e2e.py (SQLite/test-Postgres E2E/perf seed),
                   perf_smoke.py (single-request p95 budget), load_test.py (concurrent Postgres load smoke),
                   postgres_explain.py (EXPLAIN/index/budget gate), migrations/checks
frontend/scripts/  check_bundle.js (gzip bundle budget), serve_build.py (SPA static server)
```

**Models**: abstract bases `MasterJointList`, `MaterialRegister`, `FitUpInspection`, `FinalInspection`, `NDTRequest`, `NDTStatusRecord` are subclassed by the concrete `Structure*` models (`structure_*` tables). `ProjectRelationMixin` supplies `project_id`; `TimestampMixin` supplies `created_at`/`updated_at`. `User.assigned_projects` is a many-to-many through `user_projects` and is declared `lazy="dynamic"` (it returns a query, not a list).

**Tenant isolation**: every project-scoped read must filter `project_id`, and every write must verify the caller is admin or assigned to that project. Use `auth.ensure_project_access(db, user, project_id)` / `user_can_access_project` — a single `user_projects` query used across `projects.py`, `ai.py`, `ai_assistant.py`, `ndt_sync.py`, and `structure_inspections.py`. Cross-user/cross-project negative coverage lives in `tests/test_authorization.py`; RAG cache/retrieval isolation is pinned in `tests/test_rag_service.py`.

**Authorization dependencies**: `get_current_user` (any authenticated, active user), `require_editor` (admin/inspector), `require_admin`. Routes that mutate master-joint/NDT data use `require_editor`; user/project administration uses `require_admin`. `UserRole` is a `str` enum, so `current_user.role == 'admin'` comparisons work.

**Login lockout** (`auth.py`): 3 consecutive wrong passwords suspend the account for 24 hours (`MAX_FAILED_LOGIN_ATTEMPTS`, `ACCOUNT_SUSPENSION`); `get_current_user` returns 403 while suspended. A correct password still authenticates during a suspension and clears it (anti-DoS). `TEST_LOGIN_BYPASS=true` (non-production only) auto-creates and returns an admin bypass user.

**Token revocation** (`auth.py`): JWTs carry `ver` from `users.token_version`; `get_current_user` rejects a stale version with 401. `POST /api/v1/logout`, password change, and admin reset call `revoke_user_tokens`; `POST /api/v1/refresh` re-issues a token only for an unrevoked session. Threat model: `docs/threat-model.md`.

**Rate limiting** (`app/rate_limit.py`): thread-safe in-process sliding window. `/login` and `/token` default to 5 attempts/60 s per IP (`LOGIN_RATE_LIMIT` / `LOGIN_RATE_WINDOW_SECONDS`; `_login_attempts` in `routes/auth.py`, reset by conftest between tests); `/verify-token` and the AI routes use `enforce_rate_limit` + `limit_from_env` (`AUTH_VERIFY_RATE_LIMIT`, `AI_RATE_LIMIT`, `AI_ASSISTANT_RATE_LIMIT`). 429s carry `Retry-After`; `limit<=0` disables. It is per-process, so multiple uvicorn workers each get their own window.

**Migrations**: Alembic is the source of truth for schema (`backend/alembic/`, `backend/alembic.ini`; `env.py` reuses `app.database.DATABASE_URL`). Revision `a26a16ee2240` is the initial baseline, `b1f2c3d4e5f6` adds the performance indexes, `c2d3e4f5a6b7` adds `users.token_version`, `d3e4f5a6b7c8` adds project profile fields, `e4f5a6b7c8d9` adds `idempotency_records`, `f5a6b7c8d9e0` adds `(project_id, id)` indexes for stable server-side pagination. `backend/scripts/migrations/` are pre-Alembic one-off scripts. A DB created before Alembic must be baselined deliberately (`alembic stamp head`) only after `alembic check` shows no drift.

**Startup bootstrap** (`main.py`): when `RUN_STARTUP_BOOTSTRAP` is true (default, local dev) startup runs `Base.metadata.create_all`, the SQLite-only `ALTER TABLE` entries in `COLUMN_MIGRATIONS`, the welder unique-key rebuild, performance indexes, and the timestamp backfill. When `false` (both compose files set it) startup only seeds the default admin — run `alembic upgrade head` first, as the compose command does. `DEFAULT_ADMIN_PASSWORD` controls admin seeding in both modes.

**Audit**: `routes/structure_inspections.py::_audit` appends plain-text JSON-lines to `backend/logs/YYYY-MM-DD.log`; `/audit-logs/*` endpoints are admin-only.

**NDT sync**: `services/ndt_sync_service.py` copies completed NDT status/report data onto `structure_master_joint_list`. It is triggered on final/NDT-test writes via `_trigger_ndt_sync_by_final_id` and exposed under `/api/v1/ndt-sync/*`.

**AI assistant**: `/api/v1/ai/assistant/chat` runs a synchronous LangGraph graph (`services/assistant_graph.py`: retrieve → reason ⇄ tools → verify) scoped to the caller's project; tools are read-only (`search_records`, `scan_data_quality`, `get_project_summary`). Memory lives in `ai_conversations`/`ai_messages` (`services/ai_memory_service.py`), retrieval is lexical BM25 over project records (`services/rag_service.py`), and typo/mismatch checks are deterministic and advisory (`services/data_quality_service.py`, also exposed at `/ai/data-quality/{project_id}`). Without `DEEPSEEK_API_KEY` the assistant answers deterministically with `metrics.fallback=true`; upstream failures return 502. Retrieved project data is JSON-escaped (`<`/`>` → `\u003c`/`\u003e`) so records cannot close `<project_data>`; legacy `/ai/*` context escapes delimiters via `ai_context.escape_context_data`. Responses include `retrieval` (citation id/entity/score) for eval and observability. Key env knobs: `DEEPSEEK_API_KEY`, `DEEPSEEK_API_URL`, `DEEPSEEK_MODEL` (default `deepseek-flash`), `AI_ASSISTANT_ENABLED`, `AI_ASSISTANT_RATE_LIMIT`, `AI_MAX_TOOL_ROUNDS`, `AI_MAX_TOKENS_PER_REQUEST`, `AI_RAG_TOP_K`, `AI_RAG_CACHE_TTL`, `AI_SCAN_MAX_RECORDS`, `AI_FUZZY_THRESHOLD`, `AI_MEMORY_MAX_MESSAGES`, `AI_MEMORY_SUMMARY_THRESHOLD`, `AI_TIMEOUT_SECONDS`, `AI_MAX_RETRIES`, `AI_RETRY_BASE_SECONDS`, `AI_RETRY_MAX_SECONDS`. `AI_ALLOW_MOCK` defaults true for local legacy `/ai/*` routes but production startup fails unless it is explicitly `false` (both compose files set false). Offline eval: `python scripts/ai_eval.py --mode fake` runs 63 golden cases (retrieval, fallback, ACL/cross-tenant, prompt injection, multi-turn memory) with recall@k/citation/faithfulness thresholds and exits non-zero on failure; it runs in CI after the RAG/memory test subset. Durable `Idempotency-Key` support (`app/idempotency.py`, `idempotency_records`): `POST /api/v1/ai/assistant/chat` uses `execute_idempotent`; master-joint, material, WPS, and welder uploads use `@idempotent_route` (hashes project + filename + content-type + SHA-256 of file bytes); NDT sync joint/project/all endpoints (and `/sync/{project_id}` / `/auto-sync` aliases) use `execute_idempotent` with a shared project-sync path. Completed responses replay for `IDEMPOTENCY_TTL_HOURS` (default 24), same key + different payload or an in-flight reservation returns 409, invalid keys return 422, and failed handlers release the reservation. Note `/ndt-sync/sync/all` must stay declared before `/sync/{project_id}`.

## Frontend architecture

- `contexts/AuthContext.tsx` owns login/logout, token in `localStorage`, current user, and **selectedProject** (also persisted in `localStorage`). On full page reload it hydrates the stored project inside `initializeAuth` before clearing `loading` (otherwise `ProjectRequiredRoute` redirects to `/projects`); `/login` and `/verify-token` return `assigned_projects` for that access check. Route guards in `App.tsx` (`ProtectedRoute`, `ProjectRequiredRoute`, `AdminRoute`) are UX-only; the backend is the authority.
- `services/api.ts` is the single axios client (interceptors add the bearer token and redirect on 401) and exposes `ApiService` static methods. There is no `apiClient.ts`.
- `hooks/useAsyncData.ts` is the shared loader hook (deps, `enabled`, `reload`, stale-response guard). `components/Common/AsyncState.tsx` holds the shared `LoadingState` / `EmptyState` / `ErrorState` / `ForbiddenState` / `ReadOnlyBanner`. MaterialRegister, WPSRegister, WelderRegister, and masterjointlist use the hook; every Inspection screen renders the shared load/error states.
- `utils/csv.ts` (`escapeCsvCell` / `buildCsv` / `downloadCsv`) is the only CSV export path — never build CSV strings inline; unquoted values shift columns when a field contains a comma. `utils/ndtRequests.ts` holds the NDT request identity key and duplicate-group scan used by the NDT request screen.
- Large screens live in `components/Inspection/*` (1k+ lines each) and call `ApiService` with `selectedProject.id`.
- **Server pagination/filtering:** `EditableTable.serverPagination` drives Material Register and Master Joint List (debounced `useDebouncedValue` filters; master export pages through all matching rows); `ServerPager` drives WPS and Welder registers, whose tabs filter server-side (`job_trade`, `qualification`, `status`). Backend list endpoints order by `id` and expose filter params. Legacy `inspected` material status is accepted in the response schema as an alias of accepted.
- Management routes (`/user-management`, `/project-management`, `/audit-logs`) are wrapped in `AdminRoute`; visitors see read-only banners and no admin nav.
- All backend calls are under `/api/v1`; `REACT_APP_API_URL` overrides the base URL.

## Conventions and gotchas

- **SQLite vs Postgres**: SQLite is the default for local work and uses `StaticPool` + `check_same_thread=False`. PostgreSQL uses `QueuePool` and session-level timeouts. Some SQL (runtime `ALTER TABLE`, `PRAGMA`) is SQLite-only and silently skipped on Postgres. SQLAlchemy 2.1 maps bare `postgresql://` to psycopg v3; `app/database.py::normalize_database_url` rewrites it to `postgresql+psycopg2://` because requirements.txt installs `psycopg2-binary` (scripts normalize their own URL too).
- **SQLAlchemy 2.x**: use `conn.execute(text("SELECT 1"))` — passing a bare string to `execute()` raises. `check_database_health` had this bug; keep queries wrapped in `text()`.
- **List endpoint truncation**: list routes default to `limit=1000` (max 5000, `skip` supported). Material Register, Master Joint List, WPS Register and Welder Register use server pagination (`EditableTable.serverPagination` / `ServerPager`); merged screens (NDTStatus/fitup/final/requests) still load client-side. `tests/test_openapi_contract.py` pins the endpoint defaults.
- **QA suite / Cordis plugin (v0.7)**: skill bundle `dsh-plugins/qa-engineering-suite` (installed `.dsh/skills/...`, deterministic `qa-engineering-suite.zip` + `.sha256`), Cordis plugin `dsh-plugins/dsh-qa-engineering-suite` (embedded `skill/`, built `lib/`, `checksums.json`, templates, tests), and project profile `.qa-suite.yml` (JSON-compatible YAML; `qa_gate.py --init/--doctor`, adapter detection, required dimensions). v0.7 adds `scripts/qa_task_verify.py` (Team Relay/task-input acceptance/checks/write-scope verifier, dry-run default, emits `qa-task-evidence-v1` + relay-shaped report; task checks run without a shell and unsupported shell syntax becomes manual/CONDITIONAL), `scripts/assemble_evidence.py`/`qa_evidence.py` (merge perf/load/explain artifacts with source SHA-256 into `artifacts/qa/merged-evidence.json`; `render_report.py` also writes it), and Cordis tool `qa_task_review` + host-fact-aware `qa_gate_plan`. Feed merged evidence to plugin `qa_evidence_read`/`qa_report_render` for verdict parity. Run `python build_dsh_plugin.py --install .` after skill edits; run `node <tsc> -p tsconfig.json` in the plugin directory after TS edits, then rebuild/sync so `lib/`, `skill/`, templates and checksums stay in sync. Gate runs use a minimal env allowlist and redact secret-shaped commands/output; `qa_gate --task-id <ID>` records task metadata. Staged upgrade plan: `docs/structure-project-upgrade-plan.md` (no product action until task/coordinator approval).
- **`assigned_projects` is dynamic**: don't call `.some()`/length assumptions on it without materializing; prefer a direct `user_projects` query for authorization checks.
- **Reference documents** (`Enterprise_Full_Stack_Engineer_Agent_Blueprint.md`, `Agent_Security_Architecture_v2.md`, `Agent design with security v2.md`, `docs/*`, `.trae/documents/*`, `spec_kit_enterprise.zip`) are design/strategy inputs, not runtime code. The Maigret/OSINT blueprint is out of scope for this QA product.
- **README drift**: the README describes PostgreSQL as the primary DB, port 3000, and test locations that do not exist. Trust the code and this file first.
- **Docker**: `frontend/Dockerfile` is a multi-stage Node 18 build served by nginx on port 5000 (SPA config in `frontend/nginx.conf`). Both compose files set `DB_TYPE=postgres`, `RUN_STARTUP_BOOTSTRAP=false`, and run `alembic upgrade head` before uvicorn; `USE_SQLITE` is not read by the app. `nginx/nginx.conf` is an envsubst template — `APP_DOMAIN` must be set for the nginx container.
- **Metrics and probes**: `/metrics` requires either `METRICS_TOKEN` (bearer, constant-time compare) or an admin JWT, and returns Prometheus text via `generate_latest()`; it is excluded from the OpenAPI schema. `/health/live` is a dependency-free liveness probe; `/health/ready` checks the database and returns 503 when it is unavailable (the legacy `/health` summary remains). Requests carry/sanitize `X-Request-ID` and are logged with method/path/status/duration/request_id.
- **Windows**: prefer `scripts/*.ps1`; `backend/venv311` is gitignored and may point at a missing interpreter (`pyvenv.cfg`), so use system Python (3.13 works) or create a fresh venv.
- **Secrets**: `.env` files exist in the tree (`frontend/.env` contains a local API URL). Never add real keys; use environment variables in deployment.

## CI

`.github/workflows/deploy.yml` runs Python syntax checks, the pytest suite with a 55% coverage floor (`backend/tests`), an explicit RAG/memory/eval test subset plus offline `scripts/ai_eval.py --mode fake`, the frontend build/typecheck, `npm run perf:budget` (bundle gzip budgets), then jest. Separate jobs: `qa-plugin-tests` runs QA script Python self-tests (`dsh-plugins/qa-engineering-suite/tests`), Cordis plugin stub tests (Node 24), and a deterministic rebuild/drift check for the plugin skill sync, checksums and zip; `e2e` builds the production frontend with `REACT_APP_API_URL`, starts the backend on a temp SQLite DB, seeds via `scripts/seed_e2e.py --bulk 60`, serves `build/` with `frontend/scripts/serve_build.py`, runs Playwright Chromium, and uploads artifacts; `perf` seeds 200 bulk rows and runs `scripts/perf_smoke.py`; `postgres-perf` starts PostgreSQL 16, migrates, seeds 2,000 bulk rows, runs `scripts/load_test.py` and `scripts/postgres_explain.py`; `migrations` starts PostgreSQL 16, runs `alembic upgrade head`, and asserts every `Base.metadata` table exists; `security` runs `pip-audit --strict`, `npm audit --omit=dev --audit-level=high`, and CodeQL. A green CI run means the suites actually passed. The `deploy` job is **manual-only** (`workflow_dispatch` on `main`), needs `build-and-test`, `qa-plugin-tests`, `e2e`, `perf`, `postgres-perf`, `migrations`, and `security`, and requires repository variables `DEPLOY_PATH`, `DEPLOY_REPO_URL`, and `APP_DOMAIN`; it no longer clones a hardcoded project.

## Working style for changes in this repo

- Keep project-scoped authorization on every new read/write endpoint.
- Add/extend a pytest test under `backend/tests/` for backend behavior changes; add or update the nearest `*.test.tsx` for frontend behavior.
- Verify with `python -m pytest backend/tests -q`, `npx tsc --noEmit`, and `CI=true npm test -- --watchAll=false`.
- Don't commit secrets, generated `*.db`, `node_modules`, `build`, or logs.
