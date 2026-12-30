# Wave B security & reliability implementation report (2026-12-30)

Scope: Wave B items from `docs/structure-project-upgrade-plan.md` /
`docs/relay-task-breakdown.md`. No Wave C/D/E work was started. All changes are
in the web application (`backend/`, `frontend/`, `docs/`); Team Relay task
assignments/evidence are tracked separately in `.teamrelay/`.

## 1. Delivered items

### SEC-001 follow-up — test isolation
`backend/tests/test_security_startup.py::test_ensure_default_users_flags_seed_password`
now depends on the session `admin_token` fixture so it initializes the app/DB
and rotates the seed password itself; it passes when run alone and with the
full suite.

### SEC-003 — HttpOnly session cookie + double-submit CSRF (P0)
- `backend/app/auth.py`: cookie/CSRF helpers; `get_current_user` and
  `get_optional_current_user` accept the HttpOnly `mpdms_session` cookie with
  explicit `Authorization: Bearer` compatibility; cookie-authenticated
  unsafe methods require `X-CSRF-Token` matching the readable `mpdms_csrf`
  cookie; `Secure` in production/HTTPS; `SameSite=Lax` configurable to
  `strict`; logout clears cookies; token_version revocation applies to cookies.
- `backend/app/routes/auth.py`: login/token/refresh set cookies, logout clears
  them, verify-token recovers a missing CSRF cookie for legacy sessions.
- `backend/app/main.py`: CORS allows `X-CSRF-Token` (credentials already on).
- `frontend/src/services/api.ts`: `withCredentials`, CSRF header from cookie on
  mutations, no `localStorage` token reads/writes/Authorization interceptor.
- `frontend/src/contexts/AuthContext.tsx`: always hydrates via `/verify-token`
  (cookie), never stores a token; skips the probe on `/login` to avoid a stale
  401 racing a successful login; selected-project behavior preserved.
- `docs/adr/0001-session-cookie-csrf.md`: decision/configuration/trade-offs.
- Tests: new `backend/tests/test_cookie_auth.py` covers cookie attributes
  (dev/prod/secure/samesite), cookie auth, CSRF required/wrong/missing,
  refresh, logout cookie clearing, old-cookie revocation replay, and Bearer
  compatibility.
- E2E: Playwright login + authenticated flows pass with the cookie session
  (8/8) and frontend `Login.test.tsx` passes.

### SEC-004 — Upload hardening (P1)
- New shared helper `backend/app/utils/uploads.py`:
  - allowed extensions `.csv`, `.xlsx`, `.xls`; `.xlsm` and macro-enabled
    `.xlsx` (VBA project / macroEnabled content types) rejected;
  - content-type allowlist, bounded read (`UPLOAD_MAX_BYTES`, default 15 MB,
    alias `MAX_UPLOAD_BYTES`) returning `413`; row cap (`UPLOAD_MAX_ROWS`,
    default 10,000, alias `MAX_UPLOAD_ROWS`) returning `400`;
  - magic/signature validation (CSV text/no binary signatures, XLSX ZIP +
    workbook part, XLS OLE signature), filename sanitization;
  - `.xlsx` parsing via openpyxl, `.xls` via xlrd.
- All four upload endpoints (master joints, materials, WPS, welders) use the
  helper; malformed workbooks return `400` (no unhandled `500`); existing
  row-level `errors` response behavior preserved.
- Tests: new `backend/tests/test_upload_hardening.py` (oversize 413, `.xlsm`,
  renamed macro workbook, wrong magic/malformed files, bad content type, row
  overflow, empty file, filename sanitization) + existing upload suites pass.

### SEC-005 — Proxy-aware rate limiting + shared Redis limiter/cache (P1)
- `backend/app/rate_limit.py`: `resolve_client_ip` trusts `X-Forwarded-For`
  only from `TRUSTED_PROXIES` IPs/CIDRs (default loopback) and walks the chain
  from the nearest hop; `SharedSlidingWindowLimiter` uses an atomic Redis
  sorted-set Lua script when available and falls back to the thread-safe
  in-memory limiter on any Redis error.
- `backend/app/routes/auth.py`: login limiter uses the shared limiter and
  resolves client IP through the trusted-proxy helper (spoofed XFF ignored);
  5/min default and `Retry-After` preserved.
- `backend/app/cache.py`: lazy Redis connection with 30s reconnect backoff and
  in-memory fallback; cache/pattern delete/rate limits all degrade safely.
- Tests: `test_rate_limit.py` adds spoofed XFF, trusted-proxy chain, cross
  instance shared limiter (mock Redis), Redis-error fallback, and login
  spoofing integration tests.
- Docs: `docs/environments.md` and `docs/production-deployment.md` document
  nginx proxy headers, `--proxy-headers` / `--forwarded-allow-ips`,
  `TRUSTED_PROXIES`, Redis behavior and `Retry-After`.

### SEC-006 — Durable hash-chained audit logs (P2)
- New `AuditLog` model + Alembic migration `a6b7c8d9e0f1` (`audit_logs`):
  timestamp/actor/action/entity/record_id/project_id/details JSON/prev_hash/
  entry_hash with date/project/entity indexes; FK `project_id` SET NULL.
- `structure_inspections.py`: `_audit` writes sanitized, SHA-256 chained rows
  (previous hash + canonical fields) to the DB; sensitive keys and oversized
  strings/lists/nesting are redacted/capped; no secrets or PII snapshots leak.
- Admin endpoints now read the DB: `/audit-logs/dates`,
  `/audit-logs` (JSON pagination + date/project filters), `/audit-logs/{date}`
  (text compatibility with `skip`/`limit` and `X-Total-Count`).
- New `backend/scripts/audit_logs_admin.py` (`import` legacy `backend/logs/*.log`
  with redaction + chain; `prune` by `AUDIT_RETENTION_DAYS` default 365) and
  `docs/audit-log-retention.md`.
- Tests: `backend/tests/test_audit_logs.py` (write/chain/tamper detection,
  redaction/caps, admin-only auth, pagination/filters/date format) plus
  migration contract tests pass; `alembic upgrade head` + `alembic check` clean.

### SEC-007 — AI assistant hardening and quotas (P2)
- New `backend/app/services/ai_quota.py`: configurable daily per-user and
  per-project quotas (`AI_USER_DAILY_QUOTA` default 200,
  `AI_PROJECT_DAILY_QUOTA` default 1000; Redis-backed via shared limiter;
  `429` with `Retry-After`; `0` disables) and metadata-only `ai_request`
  audit writer (user/project/endpoint/model/tokens/duration/fallback/status;
  never prompt/response text).
- `routes/ai.py` & `routes/ai_assistant.py`: quotas applied after project
  access checks; request audit on success/error; legacy response token cap
  (`AI_MAX_RESPONSE_TOKENS` default 2000); upstream failures map to clean
  `502`; assistant/legacy timeouts and retries retained.
- `services/ai_context.py`: context formatter drops password/secret/token/
  API-key/env-like keys, caps values/items/depth, and keeps delimiter escaping;
  secrets/env never enter prompts.
- `services/assistant_graph.py` / `assistant_service.py`: explicit caps for
  record snippets (`AI_MAX_RECORD_SNIPPET_CHARS` default 700) and tool results
  (`AI_MAX_TOOL_RESULT_CHARS` default 4000); existing tool-round/token budget
  enforcement retained; audit wrapper covers success and error paths.
- Tests: new `backend/tests/test_ai_hardening.py` (user/project quotas +
  assistant quota, secret/env prompt exclusion, metadata-only audit for legacy
  + assistant, all three tools project-scoped, snippet/tool caps, token budget
  stops tool loop, upstream failure 502 audit) + existing AI suites pass.
- Offline eval `python scripts/ai_eval.py --mode fake` (from `backend/`):
  **63 passed, 0 failed**; recall_at_k/faithfulness/citation_accuracy = 1.0,
  prompt_injection_pass_rate = 1.0, cross_tenant_leakage = 0.

### AUTHZ-001 / REL-002 — authorization matrix & concurrency/transaction
- Added `backend/tests/test_authz_rel002.py`:
  - role × endpoint matrix (admin / assigned inspector / unassigned
    inspector / assigned visitor / unassigned visitor × project summary,
    scoped list, create, AI project summary) and no-project-list leakage;
  - concurrent idempotency reservation simulation (two sessions) proving one
    record, in-progress 409, and completed replay;
  - simulated bulk-upload DB commit failure proving all rows roll back.
- Fixed SQLite connection pooling in `backend/app/database.py`: file-backed
  SQLite now uses `QueuePool` (+30s timeout) instead of a shared `StaticPool`
  connection, eliminating `sqlite3.InterfaceError: bad parameter or other API
  misuse` when a browser fires parallel API requests. Added
  `backend/tests/test_database_concurrency.py`.

## 2. Verification summary

| Check | Result |
|---|---|
| Backend full suite (`cd backend; python -m pytest tests -q`) | **PASS** (245 tests) |
| New Wave B tests (cookie, upload, rate limit, audit, AI, authz/rel002, db concurrency) | **PASS** |
| `alembic upgrade head && alembic check` (temp SQLite) | **PASS**, no drift |
| Frontend `npx tsc --noEmit` | **PASS** |
| Frontend build (`npm run build`) | **PASS** |
| `CI=true npm test -- --watchAll=false --runTestsByPath src/components/Auth/Login.test.tsx` | **PASS** (3/3) |
| Playwright E2E against seeded local stack (`--bulk 60`) | **PASS 8/8** (login, permissions, pagination, inspection flow, AI assistant) |
| Offline AI eval (`python scripts/ai_eval.py --mode fake`) | **PASS 63/63**, leakage 0 |

## 3. Residual risks / follow-ups

1. **Live nginx/TLS still to validate in staging** (Docker daemon unavailable
   here); cookie `Secure`/SameSite cross-site behavior must be checked with the
   real `app.`/`api.` subdomains before release.
2. **Bulk fit-up/final helper endpoints** intentionally retain per-row
   partial-success responses (`errors`/`skipped_count`) rather than
   all-or-nothing; uploads, idempotent write endpoints and material bulk
   rollback are covered. If strict atomic bulk semantics are required, make it
   an explicit follow-up decision (savepoints vs per-row error UX).
3. **Audit hash chain concurrency:** rows are chained by querying the previous
   hash then inserting; under concurrent writers on PostgreSQL a lock/advisory
   lock would be needed to prevent chain forks. SQLite serializes writes today.
   Consider serializing audit writes or storing per-topic chains in a later
   hardening pass.
4. **XLSX decompression bounds:** upload byte size is capped, but a malicious
   ZIP could still decompress to a large workbook; consider a decompressed-size
   or worksheet-dimension check if untrusted users can upload Excel files.
5. **Quota/limiter fallback:** when Redis is down each worker uses its own
   in-memory window; acceptable for single-process dev but in multi-worker
   production Redis availability should be monitored.
6. **AI quota accounting:** user quota is consumed before project quota check;
   a project-quota rejection consumes one user-quota slot; this is conservative
   and documented; adjust if exact per-project accounting is required.
7. **Wave C (performance/pagination evidence), OPS-001/002, REL-001/005, and
   UX-001..006 remain pending** per `docs/structure-project-upgrade-plan.md`.
