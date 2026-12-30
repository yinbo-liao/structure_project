# Environments and configuration

## Runtime prerequisites

| Tool | Version | Notes |
|---|---|---|
| Python | 3.11+ | CI uses 3.11; system 3.13 works locally |
| Node | 18–20 | CRA 5 / Jest 27; CI pins 18. Node 24 stalls `npm test` |
| Docker + Compose | current | Optional for local backend/frontend dev |

## How the database is selected

`backend/app/database.py` reads **`DB_TYPE`** (default `sqlite`). It is the only switch:

- `DB_TYPE=sqlite` (default) → `sqlite:///$SQLITE_PATH`, ignores `DATABASE_URL`.
- `DB_TYPE=postgres` (or any non-`sqlite` value) → uses `DATABASE_URL`.

`USE_SQLITE` is **not read** by the application. Setting it has no effect.

## Local development

```powershell
# Backend — SQLite (default), database file in backend/
cd backend
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Backend — PostgreSQL
$env:DB_TYPE = "postgres"
$env:DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/project_management"
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Frontend (port 5000 from frontend/.env)
cd frontend
npm start
```

The frontend build reads `REACT_APP_API_URL` at **build time** (CRA). For local dev, `frontend/.env` sets `http://127.0.0.1:8000/api/v1`.

## End-to-end tests (Playwright)

The E2E specs drive a **running** stack, not a mocked API.

```powershell
cd frontend
npm run e2e:install        # one-time Chromium download
npm start                  # frontend on :5000
# in another shell: start the backend on :8000
npm run e2e                # login specs run; authenticated flow is skipped
$env:E2E_EMAIL = "admin@mpdms.com"; $env:E2E_PASSWORD = "<seeded password>"
npm run e2e                # adds the login → project → inspection screens flow
```

| Variable | Default | Purpose |
|---|---|---|
| `E2E_BASE_URL` | `http://localhost:5000` | Origin the specs drive |
| `E2E_EMAIL` / `E2E_PASSWORD` | unset | Admin credentials for the authenticated flows; unset ⇒ those specs are skipped |
| `E2E_VISITOR_EMAIL` / `E2E_VISITOR_PASSWORD` | unset | Visitor credentials for `permissions.spec.ts`; unset ⇒ that spec is skipped |

The account needs at least one **structure** project. Screens are asserted by
their `h1` heading and by the absence of the shared error alert, so a failing
API call fails the run.

### Seeded production-build stack (CI/local)

```powershell
# backend (one shell)
$env:DB_TYPE="sqlite"; $env:SQLITE_PATH="$env:TEMP\mpdms-e2e.db"
$env:ALLOWED_HOSTS="127.0.0.1,localhost,testserver"
$env:ALLOW_ORIGINS="http://127.0.0.1:5000,http://localhost:5000"
$env:DEFAULT_ADMIN_PASSWORD="E2E-Admin-Seed-Pass-42!"
$env:RUN_STARTUP_BOOTSTRAP="true"; $env:DEEPSEEK_API_KEY=""
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# seed after the backend is ready (same SQLite path; --bulk 60 enables paging E2E):
python scripts/seed_e2e.py --sqlite "$env:SQLITE_PATH" --bulk 60

# frontend (production build served with SPA fallback):
cd frontend
$env:REACT_APP_API_URL="http://127.0.0.1:8000/api/v1"; npm run build
python scripts/serve_build.py --dir build --host 127.0.0.1 --port 5000
$env:E2E_EMAIL="e2e@example.test"; $env:E2E_PASSWORD="E2E-Pass-2026!"
$env:E2E_BASE_URL="http://127.0.0.1:5000"; npx playwright test
```

CI's `e2e` job runs this sequence on a temp SQLite DB with `--bulk 60` (the default
visitor is `e2e-visitor@example.test` / `E2E-Visitor-Pass-2026!`, admin is
`e2e@example.test` / `E2E-Pass-2026!`) and uploads Playwright artifacts; `npm run perf:budget`
checks bundle gzip budgets; the `perf` job runs `python backend/scripts/perf_smoke.py
--iterations 10` against seeded bulk data (see [`performance-baseline.md`](performance-baseline.md)).

PostgreSQL performance gates (local disposable test DB or CI `postgres-perf`):

```powershell
# after alembic upgrade head and seed_e2e.py --allow-postgres-test --bulk 2000
python backend/scripts/load_test.py --base-url http://127.0.0.1:8000 --workers 4 --requests 100
python backend/scripts/postgres_explain.py --database-url $env:DATABASE_URL
```

`seed_e2e.py --allow-postgres-test` refuses production-like URLs, non-local hosts, and
database names without `test/e2e/perf/ci`; the EXPLAIN script is read-only and applies the
same guard.

## Backend environment variables

### Required in production

| Variable | Purpose |
|---|---|
| `ENVIRONMENT=production` | Disables `/docs` and `/redoc`; enables startup fail-fast checks |
| `SECRET_KEY` | JWT signing key (HS256); 32+ random characters, not a known default. Startup fails in production if weak/missing. |
| `DEBUG` | Must be `false` in production (startup fails otherwise) |
| `DEFAULT_ADMIN_PASSWORD` | Initial admin seed password; 12+ characters, not a known weak default. Startup fails in production if weak/missing. |
| `DB_TYPE=postgres` | Select PostgreSQL |
| `DATABASE_URL` | PostgreSQL connection string |
| `ALLOWED_HOSTS` | Comma-separated `TrustedHostMiddleware` allowlist |
| `ALLOW_ORIGINS` | Comma-separated CORS origins |

### Database and server

| Variable | Default | Purpose |
|---|---|---|
| `SQLITE_PATH` | `./project_management.db` | SQLite file when `DB_TYPE=sqlite` |
| `DB_POOL_SIZE` | `20` | PostgreSQL pool size |
| `DB_MAX_OVERFLOW` | `30` | PostgreSQL pool overflow |
| `DB_POOL_RECYCLE` | `3600` | Connection recycle seconds |
| `DB_POOL_TIMEOUT` | `30` | Pool checkout timeout |
| `SQL_ECHO` | `false` | Log SQL statements |
| `HOST` / `PORT` | `0.0.0.0` / `8000` | Used by the start scripts |
| `REDIS_URL` | unset | Redis cache + shared sliding-window rate limits/quotas; falls back lazily to in-memory when unreachable (retry every 30 s) |
| `TRUSTED_PROXIES` | `127.0.0.1,::1` | Comma-separated IPs/CIDRs trusted to set `X-Forwarded-For`; untrusted peers cannot spoof client IPs |
| `ENABLE_HSTS` | `false` | Force HSTS header off-TLS |

### Bootstrap and auth

| Variable | Default | Purpose |
|---|---|---|
| `RUN_STARTUP_BOOTSTRAP` | `true` | When true, startup runs `create_all`, SQLite `ALTER TABLE` patches and performance indexes (local dev). Set `false` in production: schema is then owned by Alembic and startup only seeds the default admin. |
| `DEFAULT_ADMIN_PASSWORD` | required in production | Creates/seeds `admin@mpdms.com` on startup when set (both bootstrap modes). Seeded accounts have `password_change_required=true` and must change the password on first login before other API calls succeed. |
| `TEST_LOGIN_BYPASS` | unset | Non-production only; auto-creates/returns an admin bypass user |
| `METRICS_TOKEN` | unset | When set, `/metrics` requires `Authorization: Bearer <token>` instead of an admin JWT. Use a long random value for Prometheus scrapers. |
| `AUTH_VERIFY_RATE_LIMIT` | `60` | Per-IP `/verify-token` requests per 60 s |
| `LOGIN_RATE_LIMIT` / `LOGIN_RATE_WINDOW_SECONDS` | `5` / `60` | Per-IP `/login` + `/token` attempt window (E2E job raises this to 1000 because specs sign in separately) |
| `AI_RATE_LIMIT` | `30` | Per-user `/ai/*` requests per 60 s |
| `AI_ASSISTANT_RATE_LIMIT` | `30` | Per-user `/ai/assistant/*` requests per 60 s |
| `IDEMPOTENCY_TTL_HOURS` | `24` | Replay window for durable `Idempotency-Key` records (`idempotency_records`) |
| `SESSION_COOKIE_NAME` | `mpdms_session` | HttpOnly browser session cookie name (JWT) |
| `CSRF_COOKIE_NAME` | `mpdms_csrf` | Readable double-submit CSRF cookie name (send `X-CSRF-Token` on cookie-authenticated mutations) |
| `SESSION_COOKIE_SECURE` | auto (production/HTTPS) | Force `Secure` on session/CSRF cookies |
| `SESSION_COOKIE_SAMESITE` | `lax` | `lax` or `strict` cookie SameSite policy |
| `UPLOAD_MAX_BYTES` | `15728640` (15 MB) | Maximum upload size; larger files return `413` (alias `MAX_UPLOAD_BYTES`) |
| `UPLOAD_MAX_ROWS` | `10000` | Maximum parsed rows per upload; larger files return `400` (alias `MAX_UPLOAD_ROWS`) |
| `AUDIT_RETENTION_DAYS` | `365` | Retention window used by `backend/scripts/audit_logs_admin.py prune`; see [`audit-log-retention.md`](audit-log-retention.md) |
| `SUMMARY_CACHE_TTL_SECONDS` | `15` | Per-project dashboard summary cache TTL (0 disables; invalidated on API writes; uses Redis when available) |
| `ASYNC_JOBS` | `false` | Opt-in durable background jobs for AI assistant chat and NDT project sync (`POST /api/v1/jobs` also available); sync fallback remains default |
| `JOB_MAX_WORKERS` | `2` | Bounded background job worker pool size |
| `SENTRY_DSN` | unset | Optional error-tracking hook; no-op unless DSN is set and `sentry_sdk` is installed |
| `SENTRY_TRACES_SAMPLE_RATE` | `0` | Optional error-tracking trace sampling rate |

Production dependencies are installed from `backend/requirements.lock` with
`--require-hashes` (see [`supply-chain.md`](supply-chain.md)); request logs are
JSON lines with `request_id`/`user_id` and no tokens/bodies; `/metrics` includes
`mpdms_http_requests_total` and `mpdms_http_request_duration_seconds` route-template
histograms. Background job behavior is documented in [`background-jobs.md`](background-jobs.md).

Access tokens carry a `ver` claim tied to `users.token_version`; `POST
/api/v1/logout`, password change, and admin password reset revoke every token
for the account. Browser sessions use the HttpOnly `mpdms_session` cookie plus
double-submit CSRF; explicit `Authorization: Bearer` remains supported for API
clients/tests (see [`adr/0001-session-cookie-csrf.md`](adr/0001-session-cookie-csrf.md)).
See [`threat-model.md`](threat-model.md).

Behind nginx, forward client metadata and run Uvicorn with proxy headers
explicitly, trusting only the proxy address/network:

```powershell
# nginx already sends X-Real-IP, X-Forwarded-For, X-Forwarded-Proto
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 `
  --proxy-headers --forwarded-allow-ips "127.0.0.1"
# Set TRUSTED_PROXIES to the same proxy IP/CIDR (e.g. Docker bridge subnet),
# never "*", so client-supplied X-Forwarded-For values are ignored.
```

### Database migrations

Alembic owns the schema. Both compose files run `alembic upgrade head` before
starting uvicorn and set `RUN_STARTUP_BOOTSTRAP=false`.

```powershell
cd backend
alembic upgrade head          # apply migrations
alembic current               # show the applied revision
alembic check                 # fail if models and migrations drift
alembic revision --autogenerate -m "describe change"   # create a migration
alembic downgrade -1          # roll back one revision
```

For a database created **before** Alembic was introduced (tables exist, no
`alembic_version` table), compare its schema with `alembic check` and, only if it
already matches the models, baseline it once with `alembic stamp head`. Otherwise
migrate the data manually first — do not stamp a divergent schema.

### AI assistant

| Variable | Default | Purpose |
|---|---|---|
| `DEEPSEEK_API_KEY` | unset | Enables the LLM; without it the assistant uses the deterministic fallback |
| `DEEPSEEK_API_URL` | provider default | Chat completions endpoint |
| `DEEPSEEK_MODEL` | `deepseek-flash` | Model name |
| `AI_ASSISTANT_ENABLED` | `true` | Feature switch |
| `AI_ASSISTANT_RATE_LIMIT` | built-in | Requests per window per user |
| `AI_TIMEOUT_SECONDS` | `30` | Per-attempt timeout for LLM HTTP calls (assistant + legacy `/ai/*`) |
| `AI_MAX_RETRIES` | `3` | Bounded attempts for transient timeouts/429/5xx |
| `AI_RETRY_BASE_SECONDS` / `AI_RETRY_MAX_SECONDS` | `1` / `4` | Exponential backoff base/cap with equal jitter (legacy routes cap at 8) |
| `AI_ALLOW_MOCK` | `true` (dev only) | Legacy `/ai/*` mock output. Production startup fails unless explicitly `false`; both compose files set `false` |
| `AI_USER_DAILY_QUOTA` | `200` | Daily per-user AI request quota (UTC day, Redis-backed when available, `0` disables; alias `AI_USER_QUOTA`); exceeded returns `429` with `Retry-After` |
| `AI_PROJECT_DAILY_QUOTA` | `1000` | Daily per-project AI request quota (`0` disables; alias `AI_PROJECT_QUOTA`) |
| `AI_MAX_RESPONSE_TOKENS` | `2000` | Cap on per-call legacy `/ai/*` `max_tokens` |
| `AI_MAX_TOOL_RESULT_CHARS` | `4000` | Cap on tool-result text sent back to the assistant model |
| `AI_MAX_RECORD_SNIPPET_CHARS` | `700` | Cap on each retrieved record snippet included in assistant context |
| `AI_MAX_CONTEXT_VALUE_CHARS` | `400` | Cap on legacy context values; secret/env-like keys are omitted |
| `AI_MAX_TOKENS_PER_REQUEST` | `8000` | Total assistant token budget; once exceeded, further tool rounds are skipped |
| `AI_MAX_TOOL_ROUNDS` | `3` | Maximum assistant tool-call rounds per request |

Each AI request writes a metadata-only `ai_request` row to the durable
`audit_logs` table (user/project/endpoint/model/tokens/duration/fallback/status;
no prompt or response content).

The remaining `AI_*` knobs (RAG, memory, tool rounds, fuzzy threshold) are listed in `CLAUDE.md`.

### Health and observability

- `GET /health/live` — dependency-free liveness probe.
- `GET /health/ready` — checks the database; returns `503` when not ready.
- `GET /health` — legacy summary (kept for compatibility).
- `GET /metrics` — Prometheus text; requires `METRICS_TOKEN` bearer or an admin JWT.
- Responses include a sanitized/generated `X-Request-ID`; paths (excluding health probes) are logged with method, status, duration, and request id.

## Frontend environment variables

| Variable | Default | Purpose |
|---|---|---|
| `REACT_APP_API_URL` | `http://127.0.0.1:8000/api/v1` | API base URL; baked in at build time |
| `PORT` | `5000` | CRA dev server port |

## Compose profiles

### Root `docker-compose.yml` (local/staging)

- `db`: PostgreSQL 16 (host port bound to `127.0.0.1:5432`).
- `backend`: `DB_TYPE=postgres` + `DATABASE_URL`, `ENVIRONMENT=production`, `DEBUG=false`; host port bound to `127.0.0.1:8000`. Requires `SECRET_KEY`, `DB_PASSWORD`, and `DEFAULT_ADMIN_PASSWORD` in `.env`.
- `frontend`: multi-stage `frontend/Dockerfile` (Node 18 build → nginx on `127.0.0.1:5000`).
- `nginx`: opt-in via `docker compose --profile tls up`; renders `nginx/nginx.conf` as a template and needs certificates at `/etc/letsencrypt`. Set `APP_DOMAIN` (default `localhost`).

### `deploy/docker-compose.yml` (production)

Requires `${POSTGRES_DB}`, `${POSTGRES_USER}`, `${POSTGRES_PASSWORD}`, `${SECRET_KEY}`, `${DEFAULT_ADMIN_PASSWORD}`, `${CERTBOT_EMAIL}`, `${APP_DOMAIN}`.
The `api` service runs with `DB_TYPE=postgres`, `ENVIRONMENT=production`, `DEBUG=false`; only `nginx` publishes ports (80/443) — `db` and `api` are not published. `nginx` renders the same template.
Startup fails fast in production when `SECRET_KEY` is missing/weak/default, `DEFAULT_ADMIN_PASSWORD` is weak/default, `DEBUG=true`, or the Postgres URL uses an insecure default password.

### GitHub Actions deploy

The `deploy` job is **manual-only** (`workflow_dispatch` on `main`) and requires repository variables:

| Variable | Example |
|---|---|
| `DEPLOY_PATH` | `/srv/mpdms` |
| `DEPLOY_REPO_URL` | `git@github.com:<org>/<repo>.git` |
| `APP_DOMAIN` | `example.com` |

Secrets: `PROD_SSH_HOST`, `PROD_SSH_USER`, `PROD_SSH_KEY`, `CERTBOT_EMAIL`.

## Verification

```powershell
# Backend gate (coverage floor 55%)
cd backend
python -m pytest tests -q --cov=app --cov-report=term-missing --cov-fail-under=55

# Frontend gate (Node 18/20)
cd frontend
npx tsc --noEmit
CI=true npm test -- --watchAll=false

# Compose syntax
docker compose -f docker-compose.yml config --quiet
docker compose -f deploy/docker-compose.yml config --quiet
```

## QA suite profile and Cordis plugin (v0.6)

```powershell
# project profile (JSON-compatible YAML; PyYAML optional)
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --init
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --doctor
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --profile quick --run

# install the real DSH Cordis plugin locally (package lives in a repo subdirectory)
dsh plugin --profile web add file:C:/path/to/structure_project/dsh-plugins/dsh-qa-engineering-suite

# v0.7: task/Team Relay verification (dry-run first; write scope enforced after checks)
python dsh-plugins/qa-engineering-suite/scripts/qa_task_verify.py --root . --task T-002
python dsh-plugins/qa-engineering-suite/scripts/qa_task_verify.py --root . --task T-002 --run \
  --report-file .teamrelay/reports/T-002-candidate.json --json

# v0.7: self-contained evidence for Cordis qa_evidence_read / render_report parity
python dsh-plugins/qa-engineering-suite/scripts/assemble_evidence.py --root .
python dsh-plugins/qa-engineering-suite/scripts/render_report.py --root .
# merged output: artifacts/qa/merged-evidence.json
```

`qa_gate` no longer inherits the full operator environment: only a cross-platform allowlist,
`runtime.env.passThrough`, `runtime.env.set` and check-level `env` values reach checks. E2E
variables (`E2E_EMAIL`, `E2E_PASSWORD`, `E2E_VISITOR_EMAIL`, `E2E_VISITOR_PASSWORD`,
`E2E_BASE_URL`) are in the default pass-through list. Evidence reports are
`qa-evidence-v1` and required dimensions are enforced by `render_report.py`.
