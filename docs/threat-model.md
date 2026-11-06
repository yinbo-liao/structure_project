# MPDMS Threat Model

Scope: the MPDMS web application — FastAPI backend, React SPA, and the
PostgreSQL/SQLite database behind them. This document is the reference for the
Phase 2 security tasks in
[`web-development-improvement-plan.md`](web-development-improvement-plan.md).

Last reviewed: 2026-11-06.

## Assets

| Asset | Why it matters |
|---|---|
| QA records (material, fit-up, final, NDT, WPS, welders) | Legal/contractual evidence for fabrication; tampering is fraud |
| User accounts and roles (`admin`, `inspector`, `visitor`) | Control who can write QA data |
| Project assignments (`user_projects`) | Tenant boundary between contractors/projects |
| Access tokens (JWT HS256, 30 min) | Bearer credentials for the API |
| `SECRET_KEY`, `DEEPSEEK_API_KEY`, DB credentials | Compromise allows token forgery, paid-AI abuse, data access |
| AI conversation history | May contain project data |

## Trust boundaries

1. **Browser → API**: all external traffic. TLS is terminated by nginx in
   production; the SPA treats the backend as untrusted output only.
2. **API → database**: the API is the only writer; the DB is not exposed.
3. **API → LLM provider**: retrieved project snippets and tool results are the
   only data that may leave the server.
4. **CI/CD → production host**: deployment runs over SSH with repository
   secrets; no application secret is stored in the repo.

## Actors

- Anonymous internet client (no token).
- Authenticated `visitor` (read-only).
- Authenticated `inspector` (writes QA data for assigned projects).
- `admin` (all projects, user management, audit logs, metrics).
- Operator/scraper (Prometheus), using a service token.

## Threats and mitigations

| # | Threat | Mitigation | Residual risk |
|---|---|---|---|
| T1 | Stolen access token replayed for its 30-minute lifetime | Tokens are short-lived; `POST /logout` and password change/reset bump `users.token_version`, invalidating every token for the account (`get_current_user` compares the `ver` claim). `POST /refresh` re-reads the version. | A stolen token is usable until revoked or expired; revocation is per-account, not per-device. |
| T2 | Cross-tenant data access by guessing `project_id` | `ensure_project_access` runs on every project-scoped read and write; list endpoints scope by `user_projects`; negative tests per route in `backend/tests/test_authorization.py`. | A missed check on a *new* endpoint; CI tests cover the known matrix. |
| T3 | Password brute force | Per-IP sliding window on `/login` (5/min, 429 + `Retry-After`) plus per-account suspension after 3 failures for 24 h. | Distributed IPs still reach the per-account lock. |
| T4 | Attacker locks a known account out of the product (DoS via lockout) | A correct password always authenticates, even while suspended, and clears the suspension; three wrong guesses only deny *wrong* passwords. | The attacker still generates login noise; monitoring is manual. |
| T5 | Credential stuffing against `/login` | See T3/T4; failed attempts are uniform ("Incorrect email or password"), so account existence is not confirmed by the 401 path. | No CAPTCHA/MFA yet. |
| T6 | Token verification / AI endpoints used as a resource-exhaustion amplifier | `/verify-token` and every AI endpoint are rate limited per client/user (`AUTH_VERIFY_RATE_LIMIT`, `AI_RATE_LIMIT`, `AI_ASSISTANT_RATE_LIMIT`); the limiter is in-process and configurable. | The limiter is per process: with `--workers 4` each worker has its own window. Move to Redis before relying on it as a hard quota. |
| T7 | Metrics leak account/database information | `/metrics` requires either `METRICS_TOKEN` (constant-time comparison) or an admin JWT; it emits Prometheus text with aggregate gauges only (`mpdms_users_total`, DB health, pool stats). | An admin JWT is a powerful credential; prefer the service token for scrapers. |
| T8 | Prompt injection through QA data | The assistant treats records as untrusted data in the system prompt, tools are read-only, and only retrieved snippets leave the server. | Model output is advisory; operators must not treat it as an authorization decision. Upstream LLM failure returns 502, never raw data. |
| T9 | Unauthenticated access to the API docs in production | `/docs` and `/redoc` are disabled when `ENVIRONMENT=production`. | OpenAPI JSON remains available; it describes shape only. |
| T10 | Secrets committed to the repository | Secrets come from environment variables; `SECRET_KEY` is mandatory in production; `METRICS_TOKEN`, `DEEPSEEK_API_KEY`, DB credentials are never defaulted in production. CI runs `pip-audit`, `npm audit --omit=dev --audit-level=high`, and CodeQL. | Developers can still commit a `.env`; `.gitignore` covers the known files. |
| T11 | Vulnerable dependency shipped | CI security job fails on known Python advisories and high-severity runtime npm advisories; Dependabot/CodeQL findings are reviewed. | `pip-audit` fails closed (`--strict`), so CI can block on an unrelated transitive advisory. |
| T12 | SQL injection | All queries go through SQLAlchemy; identifiers interpolated into DDL come from fixed constants; `text()` is used only with literal SQL. | Raw SQL in health/metrics uses constant table names. |
| T13 | Session fixation / token in `localStorage` read by XSS | API tokens are bearer headers, not cookies, so CSRF does not apply. CRA escapes rendered data by default and the API sets no `dangerouslySetInnerHTML`. | `localStorage` is readable by any successful XSS; a strict CSP is not yet configured. |
| T14 | Deployment with the dev `SECRET_KEY` | `app.auth` raises at import when `ENVIRONMENT=production` and `SECRET_KEY` is unset; the insecure default is only used in development. | Operators can set a weak value; rotate on a schedule. |

## Token lifecycle (T1)

1. `POST /api/v1/login` (or `/token`) issues a JWT containing `sub` (email),
   `ver` (`users.token_version`), and `exp` (+30 min).
2. Every authenticated request decodes the token and rejects it with `401` when
   `ver` differs from the stored version.
3. `POST /api/v1/logout` increments `token_version` — all sessions for that
   account are revoked. The frontend calls it before clearing local state.
4. `POST /api/v1/users/{id}/change-password` and `.../reset-password` increment
   the version after writing the new hash, so old passwords cannot keep a
   session alive.
5. `POST /api/v1/refresh` returns a new token only while the presented token is
   still valid and unrevoked.

Account suspension (T3/T4) is orthogonal: while `locked_until` is in the
future, every request with an otherwise-valid token returns `403` until the
window expires or a correct login clears it.

## Rate-limit map

| Surface | Key | Default | Env var |
|---|---|---|---|
| `/api/v1/login`, `/api/v1/token` | client IP | 5 / 60 s | fixed (`_MAX_LOGIN_ATTEMPTS`) |
| `/api/v1/verify-token` | client IP | 60 / 60 s | `AUTH_VERIFY_RATE_LIMIT` |
| `/api/v1/ai/*` | user id | 30 / 60 s | `AI_RATE_LIMIT` |
| `/api/v1/ai/assistant/*` | user id | 30 / 60 s | `AI_ASSISTANT_RATE_LIMIT` |
| `/metrics` | token or admin JWT | — | `METRICS_TOKEN` |

429 responses carry `Retry-After`; a limit of `0` disables the check.

## Out of scope / future work

- MFA and per-device session management.
- A Redis-backed limiter for multi-worker deployments (the current limiter is
  process-local, which matches the single-worker default).
- A strict Content-Security-Policy and `Trusted Types` on the SPA.
- Automated rotation of `SECRET_KEY` and DB credentials.
