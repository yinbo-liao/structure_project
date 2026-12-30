# Release checklist — MPDMS / structure_project

Use this checklist for every production release. Mark each item with the
commit/tag, environment, operator, timestamp and evidence link. Wave D
(`OPS-001/002`, `REL-001/005`) defines the operational readiness gate.

## 0. Release metadata

- [ ] Version/tag: `__________`; commit: `__________`; target environment: `__________`
- [ ] Release owner / rollback owner: `__________` / `__________`
- [ ] Maintenance window (if any) and stakeholder notification: `__________`
- [ ] Linked Team Relay task(s) and accepted evidence: `__________`

## 1. Pre-merge / CI gates (all green)

- [ ] `build-and-test`: backend tests + coverage floor (now **65%**, current
      coverage 71.64% after Wave E, 282 tests), frontend build/typecheck/bundle budget/Jest
      (host Jest 22 suites / 84 tests).
- [ ] `qa-plugin-tests`: QA suite self-tests, Cordis plugin tests, deterministic
      plugin/zip drift check.
- [ ] `e2e`: seeded Playwright suite **8/8** (login, permissions, pagination,
      inspection flow, AI assistant).
- [ ] `perf`: `perf_smoke.py` PASS; bundle budget PASS.
- [ ] `postgres-perf`: `load_test.py --workers 4 --requests 100` 0 errors and
      `postgres_explain.py` PASS (fresh reports for this commit).
- [ ] `migrations`: fresh PostgreSQL reaches Alembic head with all model tables; `alembic check` clean.
- [ ] `security`: pip-audit strict, npm audit high, CodeQL, gitleaks secret scan
      (gitleaks added in OPS-001) — no unresolved high findings.
- [ ] Dependency lockfiles (`backend/requirements.lock` with hashes, `frontend/package-lock.json`)
      updated and reviewed; Docker base images pinned.
- [ ] No secrets/tokens/private data in commits, logs, reports or build artifacts.

## 2. Database & backup (disposable drill before production)

- [ ] Migrations reviewed; downgrade/rollback path understood (`alembic downgrade <rev>`).
- [ ] Fresh backup of production database taken immediately before deploy;
      backup file location, size and SHA-256 recorded.
- [ ] Backup/restore drill passed on a disposable PostgreSQL database for this
      commit: `python backend/scripts/backup_restore_drill.py --source-url <test-src> --target-url <fresh-test-dst>`
      → report `passed: true`, all table row counts match.
- [ ] Retention policy confirmed: audit logs (`AUDIT_RETENTION_DAYS`, default 365),
      database backups, uploaded files/exports.
- [ ] For destructive drills, verify URLs contain `test/e2e/perf/ci` and host is
      local/test; never run against production.

## 3. Configuration & environment

- [ ] `ENVIRONMENT=production`, `DEBUG=false`, `RUN_STARTUP_BOOTSTRAP=false`.
- [ ] `SECRET_KEY`, `DEFAULT_ADMIN_PASSWORD` (first-login rotation), `DATABASE_URL`
      with strong DB password are set and not defaults; startup fail-fast passes.
- [ ] `ALLOWED_HOSTS`, `ALLOW_ORIGINS`, `TRUSTED_PROXIES`, `SESSION_COOKIE_SECURE=true`,
      `SESSION_COOKIE_SAMESITE=lax|strict` verified.
- [ ] `METRICS_TOKEN` set (long random) for Prometheus scraper, or admin-only JWT
      access understood; `/metrics` is not anonymous.
- [ ] `REDIS_URL` configured for shared cache/rate limits/quotas (or graceful
      in-memory fallback accepted for single worker).
- [ ] `AI_USER_DAILY_QUOTA`, `AI_PROJECT_DAILY_QUOTA`, `AI_MAX_*` reviewed; provider
      key configured (`AI_ALLOW_MOCK=false` in production).
- [ ] `SENTRY_DSN` optional error-tracking hook set and tested if used; no PII sent.
- [ ] Nginx sends `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto`; Uvicorn runs
      with `--proxy-headers --forwarded-allow-ips=<proxy IP/CIDR>` matching
      `TRUSTED_PROXIES`.

## 4. Deploy

- [ ] Tag image/build with release version; keep previous image for rollback.
- [ ] Run migrations (`alembic upgrade head`) before starting new API workers; verify
      `alembic current` equals head.
- [ ] Start/restart API + frontend containers; confirm health probes `/health/live`
      and `/health/ready` return 200 and database healthy.
- [ ] Smoke URLs over HTTPS:
  - `GET /health/live`, `GET /health/ready`
  - `GET /login` (frontend loads, CSP/headers present)
  - login → projects → dashboard → material/fit-up/final/NDT screens
  - authenticated `/metrics` or scraper token works; unauthenticated `/metrics` returns 401.
- [ ] Security headers verified (CSP without `unsafe-eval`, `X-Content-Type-Options`,
      `X-Frame-Options`/frame-ancestors, `Referrer-Policy`, `Permissions-Policy`,
      HSTS, index `Cache-Control: no-cache`).
- [ ] TLS certificate valid/renewing; HTTP→HTTPS redirect works; `nginx -t` clean.
- [ ] Cookie session smoke: login sets HttpOnly `mpdms_session` + `mpdms_csrf`;
      logout clears both; cookie mutation without `X-CSRF-Token` returns 403.

## 5. Post-deploy monitoring (first 30–60 minutes)

- [ ] Error rate, 5xx, latency p95/p99, DB pool and Redis health watched.
- [ ] `/metrics` sample recorded; Prometheus scraping works (`mpdms_http_requests_total`,
      `mpdms_http_request_duration_seconds`, DB gauges).
- [ ] Request logs are JSON with `request_id`/`user_id` and contain no tokens/bodies.
- [ ] No background job backlog/failures (if `ASYNC_JOBS=true`): check `/api/v1/jobs`;
      failed jobs have error summaries and no partial writes.
- [ ] Audit log writes/reads working (admin `/api/v1/audit-logs`), no secrets in details.
- [ ] AI quotas/rate limits behave (429 + `Retry-After`), no upstream 5xx storm.
- [ ] Backups scheduled/verified; certificate renewal job active.

## 6. Rollback procedure

1. Stop traffic / pause writes if data integrity is at risk.
2. Redeploy the previous known-good image/tag (frontend static build + API image).
3. If the new schema is incompatible, run `alembic downgrade <previous-head>` only
   after confirming the backup/restore path; otherwise restore the pre-deploy DB
   backup into a new database and repoint `DATABASE_URL`.
4. Verify `/health/ready`, login/cookie/CSRF smoke, read-only screens, `/metrics`.
5. Record incident/release notes and open a follow-up task with evidence.

## 7. Evidence to attach

- CI run URL and job results; fresh `artifacts/qa/{perf,load-test,postgres-explain}-report.json`;
  backup/restore drill report; `/metrics` sample; release command log; rollback test
  (if performed). Link the release checklist copy to the Team Relay task/evidence.
