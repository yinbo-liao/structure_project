# structure_project — staged web-development upgrade plan (v0.7 flow)

Status: **Waves A–E implemented (2026-12-30); remaining UX-001 follow-ups documented.**
Original plan was produced before product action; execution evidence now lives in
[`wave-a-reconciliation-report.md`](wave-a-reconciliation-report.md),
[`wave-b-security-report.md`](wave-b-security-report.md),
[`wave-c-performance-report.md`](wave-c-performance-report.md),
[`wave-d-operations-report.md`](wave-d-operations-report.md) and
[`wave-e-ux-report.md`](wave-e-ux-report.md).  
Prerequisite: plugin v0.7 (`qa_task_verify.py`, `assemble_evidence.py`, Cordis `qa_task_review`,
check templates) is implemented and validated.  
Source backlog: `docs/relay-task-breakdown.md` (27 tasks) and the current workspace objective
(harden/improve MPDMS security, performance, UX and reliability through Team Relay).

## 0. Current state snapshot (before action)

- Repository baseline: 205 backend tests, 68.28% coverage, 63/63 offline AI/RAG eval, 8/8 seeded
  Playwright E2E, full `qa_gate --profile full --run` PASS, PostgreSQL EXPLAIN/load reports PASS.
- Already implemented or substantially present in the repo: BL-001 (`docs/baseline-report.md`),
  SEC-001, SEC-002, PERF-001, PERF-003, AUTHZ-001, REL-002 (idempotency/upload/NDT sync),
  REL-003 (test uplift), REL-004 (seed/load/EXPLAIN), parts of PERF-002/PERF-004/PERF-005/
  SEC-007/OPS-001/OPS-002/UX-006.
- **Team Relay ledger needs reconciliation first:** `T-001` is `blocked` (review escalated after
  retry-limit wrapper behavior), `T-002`/`T-003` are `pending` even though deployment/edge
  hardening is present in the repository; no new task assignment should happen until the
  coordinator accepts/closes or reissues these tasks. Do not hand-edit
  `.teamrelay/state.json`.
- Remaining high-priority roadmap work: SEC-003, SEC-004, SEC-005, SEC-006, SEC-007 quotas/audit,
  OPS-001, OPS-002, REL-001, REL-005, PERF-002 completion (total/sort + merged screens),
  PERF-004/PERF-005 evidence, UX-001..UX-006.

## 1. Operating rules for every task (apply before editing)

1. Read `.teamrelay/DEVELOPER.md` / `COORDINATOR.md`; work only on the active task inside its
   write scope; developer implements, coordinator accepts.
2. Profile: keep `.qa-suite.yml` as source of truth; add task-specific checks only in the task
   or via approved profile updates (never weaken existing gates).
3. Per-task loop:
   - dry-run task verification and inspect scope/checks:
     `python dsh-plugins/qa-engineering-suite/scripts/qa_task_verify.py --root . --task <ID>`
   - implement within scope (backend tests for behavior, frontend test/manual evidence for UI);
   - run targeted checks, then:
     `python dsh-plugins/qa-engineering-suite/scripts/qa_task_verify.py --root . --task <ID> --run --report-file .teamrelay/reports/<ID>-candidate.json --json`
   - gate + merged evidence:
     `python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --profile full --run --task-id <ID>`
     `python dsh-plugins/qa-engineering-suite/scripts/assemble_evidence.py --root .`
     `python dsh-plugins/qa-engineering-suite/scripts/render_report.py --root .`
   - submit via `node .teamrelay/bin/relay.mjs submit --report-file <path>`; coordinator
     independently verifies diff/evidence.
4. Environment rules: Node 18 or 20 (plus npm 11 lockfile compatibility) for frontend/Jest;
   backend via `backend/venv`; Python/Node deviations documented. Never run destructive DB
   commands or backup/restore outside disposable test databases; never commit secrets; network
   checks use `--include-network`, E2E `--include-e2e`.
5. Evidence: `qa-task-evidence-v1` + `merged-evidence.json`; acceptance criteria remain
   coordinator sign-off items; skipped required checks => CONDITIONAL; write-scope violation or
   failed check => FAIL.

## 2. Wave A — reconcile ledger and verify existing work (no product change unless gap found)

1. **Coordinator:** resolve `T-001` escalation (accept revision 3 or reissue); promote/close
   T-002/T-003 after independent verification; update task ledger through `relay.mjs`.
2. **Verify BL-001 / SEC-001 / SEC-002 evidence** with `qa_task_verify.py` and current commits:
   - T-001: confirm `docs/baseline-report.md` still records current baseline/timings (or attach
     a follow-up evidence note; do not silently overwrite historical failures).
   - SEC-001: `pytest` startup tests + `docker compose config` + secret grep; no fallback
     defaults. Use task-inputs/SEC-001 files with `qa_task_verify`.
   - SEC-002: `npm run build`, `docker compose --profile tls config`, and run the template
     `templates/scripts/check_http_headers.py --url http://127.0.0.1:5000/` against a local
     stack; add a static/nginx test if the header verification is still manual.
3. Record any gaps as new tasks; do not reopen completed work without coordinator approval.

## 3. Wave B — security, authorization and data integrity (P0/P1)

### SEC-003 — session credential out of localStorage (P0, L)
- Steps: write `docs/adr/000X-cookie-session.md` decision (HttpOnly + Secure in prod +
  SameSite/CSRF strategy); backend login/logout/refresh cookies + CSRF token + compatibility
  Bearer path; `get_current_user` cookie acceptance; `AuthContext`/`api.ts` stop reading/writing
  `localStorage` token (keep selected project); update token revocation tests, CSRF negative
  tests, authz tests, login Playwright spec; document migration.
- Checks: backend auth/token/authorization tests; `tsc`; targeted Login Jest under Node 18/20;
  E2E login. Expected evidence: CSRF failure test, cookie flags, revocation, reload persistence.

### SEC-004 — upload hardening (P1, M)
- Steps: central upload helper: env-configurable max bytes (default 15 MB), max rows, extension
  allowlist `.csv/.xlsx/.xls` rejecting `.xlsm`/macro-enabled, magic-byte/signature validation,
  filename sanitisation, bounded read, 413/400 clear errors; tests for oversized/wrong magic/
  xlsm/malformed/row overflow.
- Checks: backend upload/security tests. Template: `templates/checks/structure-project-checks.md`
  (`upload-hardening`). Ensure idempotency file-hash path still works (streaming/large file
  reservation skip).

### AUTHZ-001 / reliability hardening (verify + close gaps)
- Add `backend/tests/test_authorization_matrix.py` covering role × assignment × endpoint classes
  and route inventory; keep using `ensure_project_access` everywhere. Map template `authz-matrix`.
- REL-002 follow-up: add transaction rollback/concurrency tests (`test_idempotency_concurrency.py`)
  for idempotent uploads/NDT sync; map `idempotency-race` template.

### SEC-005 — proxy-aware rate limiting + shared Redis (P1, M)
- Steps: trusted-proxy configuration for client IP; do not trust arbitrary `X-Forwarded-For`;
  Redis (`REDIS_URL`) sliding-window limiter/cache with safe in-memory fallback; configure
  uvicorn proxy headers; preserve 5/min login + Retry-After; tests with fake/mock Redis;
  docs (`docs/environments.md`, production deployment).

### SEC-006 — audit log database + integrity (P2, M)
- Steps: Alembic migration `audit_logs` (timestamp, actor, action, entity, project_id, details
  JSON, prev_hash/hash chain optional, indexes); replace file JSONL write path with DB write
  (or dual-write migration script); admin audit endpoints pagination; retention/rotation policy;
  tests for write/read admin-only/pagination/tamper evidence; no secrets/PII in details.

### SEC-007 — AI quotas/audit hardening (P2, M)
- Steps: per-user/per-project quota env + 429 with Redis when available; timeout/max tokens/tool
  rounds already present — verify and test failure/timeout clean 502; ensure context/tool output
  caps; no-secret prompt test; audit record per AI request; extend offline AI eval if new paths;
  map template checks.

## 4. Wave C — performance and database evidence (P1)

### PERF-002 completion — server pagination contract + merged screens
- Steps: decide additive response contract (`X-Total-Count` or `{items,total,limit,skip}`) with
  backward-compatible list; add `total`/`sort` query support and deterministic order on all large
  endpoints; update `test_openapi_contract.py` intentionally; migrate remaining large screens
  (fit-up, final, NDT requests/status) to server pagination/filtering; preserve WPS/Welder tab
  counts/full-page duplicate validation; UI tests/E2E for page/filter/empty; docs API notes.
- Checks: backend tests + pagination boundary tests + tsc/build + targeted frontend tests +
  E2E pagination. Keep `artifacts/qa/test-matrix.json` updated from task specs.

### PERF-004 / PERF-005 — summary aggregation, cache and N+1
- Steps: replace count sequence with conditional aggregation; add `SUMMARY_CACHE_TTL_SECONDS`
  per-project cache with write invalidation (test isolation across projects); SQLAlchemy
  statement-count tests for summary/list/detail; add eager loading where serialization triggers
  lazy loads; add `test_query_counts.py` and map `query-count` template.
- Checks: backend tests + recorded query-count evidence + load/EXPLAIN (`postgres_explain.py`,
  `load_test.py`) before/after; update `docs/performance-baseline.md`.

### PERF-003 / OPS/REL performance verification
- Re-run PostgreSQL temporary/disposable cluster: `alembic upgrade head`, `seed_e2e.py
  --allow-postgres-test --bulk 2000`, `load_test.py --workers 4 --requests 100`,
  `postgres_explain.py`; update baseline report with commit/dataset/hashes.

## 5. Wave D — operations, reliability and release readiness

### OPS-001 — supply chain (P1, M)
- Steps: compile `requirements.in` → hashed `requirements.lock` (pip-tools/uv) used by Docker
  and CI with `--require-hashes`; pin base images (Python 3.11-slim, Node 18/20, nginx) and
  upgrade compose DB to `postgres:16`; CI: gitleaks/secret scanning, pip-audit/npm audit/CodeQL
  thresholds; document update command and exceptions.

### OPS-002 — observability (P2, M)
- Steps: structured JSON request logs (method/path/status/duration/request_id/user id if
  authenticated, no tokens/bodies); Prometheus HTTP counter + latency histogram per route
  template (bounded cardinality); error handler logs request id; optional Sentry-style hook env
  no-op; preserve `/metrics` admin/token access control; tests for request-id propagation and
  metrics gate; record `/metrics` sample.

### REL-001 — background jobs (P2, L)
- Steps: choose queue (Redis/RQ or job table + worker/BackgroundTasks with bounded concurrency);
  job model + Alembic migration; endpoints submit/poll/result scoped by project; route uploads
  and AI through jobs behind `ASYNC_JOBS` with sync fallback for tests; atomic failure handling;
  tests for lifecycle/authz/failure; document UI polling/import flow.

### REL-005 — backup/restore drill + release checklist
- Steps: disposable PostgreSQL container drill (pg_dump → restored DB row counts for key
  tables); write `docs/release-checklist.md` (CI green, migration/rollback, backup, smoke URLs,
  headers/security, version/tag, post-deploy monitoring); helper scripts under `scripts/`;
  evidence logs.

### REL-003/REL-004 follow-ups
- Keep Node 18/20 frontend unit runnable/documented; raise coverage floor toward ≥65% when
  justified; keep `seed_e2e`/load/EXPLAIN reports fresh per commit; update
  `docs/performance-baseline.md` rather than stale separate report paths.

## 6. Wave E — UX and frontend quality (P1/P2)

- **UX-001:** split `NDTStatus`/`StructureFitUpInspection`/`StructureFinalInspection`/
  `masterjointlist`/`WPSRegister`/`WelderRegister` into focused subcomponents/hooks (target
  ≤600 lines, documented exceptions); wire remaining server pagination; preserve behavior; add
  one Jest/RTL test per refactored screen.
- **UX-002:** optimistic edit with per-row saving/rollback/toast; `updated_at` or version
  conflict → 409 current record; client sends last-known version; unsaved navigation guard;
  backend conflict tests + frontend optimistic/rollback tests; E2E edit conflict where feasible.
- **UX-003:** shared validation/error normalizer in `api.ts` (FastAPI 422 detail → field map);
  consistent Loading/Empty/Error/Forbidden via `AsyncState`; inline form errors; tests mocked
  422/500/403; no raw stack traces.
- **UX-004:** upload preview dry-run endpoint returning valid/invalid row summary, row-level
  reasons and error CSV; commit validated rows (policy documented); frontend preview dialog +
  error download; tests parse errors/commit.
- **UX-005:** add Jest + `jest-axe` tests for Login, Layout/nav, ProjectSelection, Dashboard,
  one inspection table/dialog; fix labels/focus/dialog focus trap/table names/aria-live;
  optionally add Playwright axe spec; manual keyboard walkthrough in report.
- **UX-006:** dashboard last-updated timestamp + manual refresh (uses PERF-004 cache semantics),
  optional auto-refresh off by default; KPI cards navigate to filtered list routes understood by
  backend/UI; tests for refresh/navigation.

## 7. Per-task definition of done (enforced by plugin v0.7)

- [ ] Only write-scope files changed (verified by `qa_task_verify.py`).
- [ ] Required task checks executed with exact commands/exit codes; logs hashed; failed check
      never reported as pass; skipped required check => CONDITIONAL/escalation.
- [ ] Acceptance criteria explicitly reviewed/signed by coordinator (verifier marks unverified).
- [ ] Backend behavior covered by pytest; frontend behavior by Jest/RTL or documented manual
      verification; E2E updated when flow changes.
- [ ] Authorization strengthened/unchanged; no secrets in code/logs/evidence; no insecure
      defaults or weakened tests.
- [ ] `qa_gate --profile full --run --task-id <ID>` + `assemble_evidence.py` +
      `render_report.py` produce evidence; `merged-evidence.json` verdict matches plugin
      `qa_evidence_read`; report attached to relay submission.
- [ ] Docs updated (`CLAUDE.md`, `docs/environments.md`, `docs/performance-baseline.md`,
      relevant ADR/release docs).
- [ ] Rollback/risk note included in relay report; destructive DB/backup drill only on
      disposable test databases.

## 8. Suggested execution order and approval gates

1. **Gate 0:** coordinator reconciles Team Relay ledger and verifies/accepts BL-001/SEC-001/
   SEC-002; approve Wave B start.
2. **Wave B** (SEC-003/004 first, then AUTHZ/REL-002 verification, SEC-005/006/007): security
   sign-off gate before Wave C.
3. **Wave C** (PERF-002 completion + PERF-004/005 + PostgreSQL evidence): performance gate
   before Wave D.
4. **Wave D** (OPS-001/002, REL-001/005): operational readiness gate before Wave E.
5. **Wave E** (UX-001..006): final full gate + coordinator acceptance + release checklist.

**Action pause:** no product code, migrations, frontend components, dependency locks, Docker,
or relay state should be modified until the coordinator/user approves the next wave and a
specific task is active in `.teamrelay/tasks/`. Plugin/reporting artifacts may be generated
read-only for evidence.
