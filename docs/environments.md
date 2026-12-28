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
| `E2E_EMAIL` / `E2E_PASSWORD` | unset | Credentials for the authenticated flow; unset ⇒ that spec is skipped |

The account needs at least one **structure** project. Screens are asserted by
their `h1` heading and by the absence of the shared error alert, so a failing
API call fails the run.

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
| `REDIS_URL` | unset | Redis cache; falls back to in-memory |
| `ENABLE_HSTS` | `false` | Force HSTS header off-TLS |

### Bootstrap and auth

| Variable | Default | Purpose |
|---|---|---|
| `RUN_STARTUP_BOOTSTRAP` | `true` | When true, startup runs `create_all`, SQLite `ALTER TABLE` patches and performance indexes (local dev). Set `false` in production: schema is then owned by Alembic and startup only seeds the default admin. |
| `DEFAULT_ADMIN_PASSWORD` | required in production | Creates/seeds `admin@mpdms.com` on startup when set (both bootstrap modes). Seeded accounts have `password_change_required=true` and must change the password on first login before other API calls succeed. |
| `TEST_LOGIN_BYPASS` | unset | Non-production only; auto-creates/returns an admin bypass user |
| `METRICS_TOKEN` | unset | When set, `/metrics` requires `Authorization: Bearer <token>` instead of an admin JWT. Use a long random value for Prometheus scrapers. |
| `AUTH_VERIFY_RATE_LIMIT` | `60` | Per-IP `/verify-token` requests per 60 s |
| `AI_RATE_LIMIT` | `30` | Per-user `/ai/*` requests per 60 s |
| `AI_ASSISTANT_RATE_LIMIT` | `30` | Per-user `/ai/assistant/*` requests per 60 s |

Access tokens carry a `ver` claim tied to `users.token_version`; `POST
/api/v1/logout`, password change, and admin password reset revoke every token
for the account. See [`threat-model.md`](threat-model.md).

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
| `AI_ALLOW_MOCK` | `true` | Legacy `/ai/*` mock output; set `false` in production |

The remaining `AI_*` knobs (RAG, memory, tool rounds, timeouts, fuzzy threshold) are listed in `CLAUDE.md`.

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
