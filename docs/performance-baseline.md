# Performance & E2E Baseline — MPDMS

**Measured:** 2026-12-29 (local Windows host; PostgreSQL/CI numbers may differ)
**Updated by:** Phase 2+ hardening (seeded E2E/perf stack, bundle budget, idempotency).

## Reproduce

```powershell
# Backend + seeded SQLite stack (from backend/)
$env:DB_TYPE="sqlite"; $env:SQLITE_PATH="$env:TEMP\mpdms-perf.db"
$env:ALLOWED_HOSTS="127.0.0.1,localhost,testserver"; $env:DEEPSEEK_API_KEY=""
$env:AI_ASSISTANT_RATE_LIMIT="200"; $env:AI_RATE_LIMIT="200"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# In another shell:
python backend/scripts/seed_e2e.py --sqlite "$env:TEMP\mpdms-perf.db" --bulk 200
python backend/scripts/perf_smoke.py --base-url http://127.0.0.1:8000 --iterations 10

# Frontend bundle budget (after npm run build)
cd frontend
npm run perf:budget   # writes ../artifacts/qa/bundle-report.json
```

## API smoke baseline (SQLite, 201 master joints + 201 materials, n=10, warm-up excluded)

| Endpoint | p50 ms | p95 ms | p99 ms | p95 budget | Result |
|---|---:|---:|---:|---:|---|
| `GET /health/live` | 4.3 | 5.9 | 5.9 | 150 ms | pass |
| `GET /api/v1/projects` | 10.9 | 13.4 | 13.4 | 500 ms | pass |
| `GET /api/v1/structure/master-joint-list?limit=100` | 19.9 | 22.4 | 22.4 | 700 ms | pass |
| `GET /api/v1/structure/material-register?limit=100` | 16.7 | 18.3 | 18.3 | 700 ms | pass |
| `GET /api/v1/ai/data-quality/{project_id}` | 10.3 | 11.6 | 11.6 | 1500 ms | pass |
| `POST /api/v1/ai/assistant/chat` (deterministic, no key) | 101.3 | 110.6 | 110.6 | 2500 ms | pass |

Report: `artifacts/qa/perf-report.json`. CI job `perf` runs the same command against a
fresh SQLite database seeded with `--bulk 200`; the assistant is deterministic
(`DEEPSEEK_API_KEY` empty) and per-user AI rate limits are raised for the run.
These budgets are smoke gates, not a load test: they catch accidental N+1/queries,
blocking calls, and regressions in local latency. A true k6/Locust load test against
PostgreSQL plus production-like data remains a follow-up (record p50/p95/p99, error
rate, concurrency, warm-up, commit, dataset size).

## Frontend bundle baseline (CRA production build)

| Metric | Actual | Budget | Result |
|---|---:|---:|---|
| Main entry JS gzip | 161.7 KB | 200 KB | pass |
| Initial entrypoints (main JS + CSS) gzip | 162.2 KB | 250 KB | pass |
| All JS chunks gzip total | 274.9 KB | 350 KB | pass |

Report: `artifacts/qa/bundle-report.json`. `npm run perf:budget` (also in
`qa_gate --profile full` and CI `build-and-test`) fails on a breach. CRA is used, not
Vite; release E2E/perf must run against the production `build/` output, not the dev
server (`serve_build.py` provides SPA fallback).

## E2E baseline (Playwright, production build + seeded SQLite)

- `frontend/e2e/login.spec.ts`: 3/3 pass (form, empty-submit validation, bad-credential server error).
- `frontend/e2e/inspection-flow.spec.ts`: 2/2 pass (authenticated material → fit-up → final
  → NDT screens; selected-project persistence across a full reload).
- `frontend/e2e/ai-assistant.spec.ts`: 1/1 pass (open assistant panel, deterministic fallback
  notice, typo-scan answer + findings chip over real HTTP/CORS).
- `frontend/e2e/permissions.spec.ts`: 1/1 pass (visitor has no admin nav, read-only material
  register + no Add button, direct `/user-management` redirects to `/projects`).
- `frontend/e2e/pagination.spec.ts`: 1/1 pass with `--bulk 60` (server page 2 shows 11 rows;
  debounced server-side piece-mark search resets to page 1 and excludes out-of-page rows).
- Total: **8/8 Playwright tests pass** against the seeded production build.
- Local run found and fixed a real bug: `AuthContext.initializeAuth` did not hydrate the
  persisted `selectedProject` before clearing `loading`, and `verify-token` omitted
  `assigned_projects`, so a full page reload bounced authenticated users to `/projects`.
  Both are fixed; `/login` and `/verify-token` now return compact `assigned_projects`.
  Management routes are now wrapped with the previously-unused `AdminRoute` guard.
- Seeded accounts: `e2e@example.test` (admin, project member) and
  `e2e-visitor@example.test` (visitor, project member). Test credentials are test-only and
  documented in `docs/environments.md`.
- CI job `e2e` builds with `REACT_APP_API_URL=http://127.0.0.1:8000/api/v1`, starts the
  backend on a temp SQLite DB with `LOGIN_RATE_LIMIT=1000` (the specs sign in separately),
  seeds `scripts/seed_e2e.py --bulk 60` (base seed includes one WPS/welder typo for the
  assistant scan), serves `build/` with `frontend/scripts/serve_build.py`, and runs
  Playwright (Chromium). Artifacts are uploaded. `deploy` depends on `e2e` and `perf`.

## PostgreSQL EXPLAIN + concurrent load baseline

Validated locally against a temporary PostgreSQL 18 cluster (migration head, 2,001 master
joints + 2,001 materials from `seed_e2e.py --allow-postgres-test --bulk 2000`):

- `scripts/postgres_explain.py` — `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` on four hot
  queries; verifies all nine `(project_id, id)` pagination indexes exist (migration
  `f5a6b7c8d9e0`), enforces per-query execution budgets, and rejects sequential scans on the
  ordered master/material page and unique-lookup queries:
  master page 0.13 ms, material page 0.51 ms, unique lookup 0.07 ms, accepted-final count
  0.11 ms (indexes used, no seq scans). Report: `artifacts/qa/postgres-explain-report.json`.
- `scripts/load_test.py` — concurrent mixed read workload (health/projects/master/material/
  data-quality/deterministic assistant), 4 workers × 100 requests, zero-error requirement and
  concurrent-load p95 budgets (500/1000/1000/1000/2000/3000 ms): **PASS**, 32.56 req/s,
  p95 104 / 154 / 291 / 314 / 149 / 439 ms respectively. Report:
  `artifacts/qa/load-test-report.json`.
- CI job `postgres-perf` runs PostgreSQL 16, `alembic upgrade head`, Postgres seeding, the
  load smoke and the EXPLAIN gate, and uploads both reports. `deploy` depends on it.
- Compatibility fix: SQLAlchemy 2.1 maps bare `postgresql://` to psycopg v3, while the repo
  installs `psycopg2-binary`; `app/database.py::normalize_database_url` now binds bare
  PostgreSQL URLs to `postgresql+psycopg2://` (scripts normalize their own URL too).
- Full `pg_stat_statements`/production-size dataset load testing remains a follow-up; this
  gate proves indexed plans, migration indexes, and zero-error behavior under concurrency.

## Server pagination / database notes

- Backend list endpoints support `skip`/`limit` (default `limit=1000`, max 5000; pinned in
  `tests/test_openapi_contract.py`), deterministic `ORDER BY id`, and `(project_id, id)`
  indexes (migration `f5a6b7c8d9e0`).
- UI server pagination is implemented on:
  - `MaterialRegister` and `masterjointlist` via `EditableTable.serverPagination` with
    debounced server-side filters (`piece_mark_no`, `material_type`, `heat_no`,
    `inspection_status`; master-joint `*_contains` filters) and export-all paging.
  - `WPSRegister` and `WelderRegister` via the shared `ServerPager`; their tabs now filter
    server-side (`job_trade`, `qualification`, `status`) with rows-per-page selection.
- `NDTStatus` keeps its existing client-side pager over merged records; `StructureFitUpInspection`,
  `StructureFinalInspection`, and `NDTRequests` still merge several endpoints client-side and
  remain Phase 3 UX follow-ups.
- Backend regression tests cover filters, stable ordering, tab filters, and legacy
  `inspected` material status (`tests/test_list_filters.py`).
- `EXPLAIN (ANALYZE)`/`pg_stat_statements` on production-size PostgreSQL data remains a
  follow-up beyond the seeded gate above.

## Idempotent retries on uploads and NDT sync

- `app/idempotency.py` now exposes `@idempotent_route` (hashes project + filename +
  content-type + SHA-256 of file bytes; rewinds the upload for the route) and
  `begin/finish/abort_idempotent` primitives for inline handlers.
- Covered write flows: master-joint upload, material upload, WPS upload, welder upload, NDT
  sync joint/project/all endpoints (including `/sync/{project_id}` and `/auto-sync` aliases,
  which share the project-sync idempotency path). Replays return `Idempotent-Replayed: true`;
  different payload same key → 409; invalid key → 422; failed handlers release reservation.
- Found and fixed route ordering bug: `/ndt-sync/sync/all` was shadowed by
  `/ndt-sync/sync/{project_id}` and returned 422; the static `/sync/all` route is declared
  before the dynamic alias now.
- Tests: `tests/test_idempotency_flows.py` (replay/conflict/retry/permission order/all).

## QA suite v0.6 pluginization baseline (2026-12-30)

- **Skill bundle v0.6.0**: profile/adapter engine (`scripts/qa_profile.py`,
  `schemas/qa-suite-profile.schema.json`, `schemas/qa-evidence.schema.json`), `qa_gate.py --init`
  / `--doctor`, project `.qa-suite.yml`, schema-versioned `qa-evidence-v1` reports with git
  metadata + SHA-256 evidence logs, minimal environment allowlist, command/output redaction and
  200k-char log cap. `render_report.py` enforces required dimensions (missing/not_run →
  `CONDITIONAL`, failing required → `FAIL`). Deterministic zip + `.sha256`; `.gitattributes`
  pins LF for bundle files.
- **Cordis plugin v0.6.0**: `dsh-plugins/dsh-qa-engineering-suite/` (package.json +
  `cordis.patch.yml`, built `lib/`, synced `skill/`, `templates/`, `checksums.json` 54 files). Registers the
  embedded `qa-engineering-suite` skill via `ctx.skills.register`, prompt section, and five
  side-effect-free tools: `qa_stack_snapshot`, `qa_gate_plan`, `qa_profile_review`,
  `qa_evidence_read`, `qa_report_render`.
- **Verification**: 12 Python self-tests (redaction, env allowlist, adapters/init/doctor,
  dry-run, gate evidence, required-dimension policy, custom input) pass; 15 Cordis plugin stub
  tests pass; real Cordis + dsh-tools + dsh-system-prompt + dsh-skill integration test passes
  locally (skill listed/loaded, prompt section, tool execution). Zip sha256:
  `7255dd88f904b3702dab6f59391137fcd53666c6a288e41a9a37a43710c1c1e0` (deterministic rebuild
  hash match; LF-pinned files, test caches excluded).
- **CI**: new `qa-plugin-tests` job (Python self-tests, Node 24 stub tests, deterministic
  rebuild + `git diff --exit-code` drift check); `deploy` depends on it.
- **Current scope limits**: tools are planning/analysis only and do not execute or verify
  logs; expected adapters are FastAPI/React, FastAPI, Django, Express, Next, Vue and generic
  with editable profile commands; production-size PostgreSQL/load, DAST/SBOM, and live RAG
  evaluation remain v0.7+ follow-ups.

## QA suite v0.7 task-verification baseline (2026-12-30)

- **Skill bundle v0.7.0**: task/Team Relay verifier `scripts/qa_task_verify.py` (acceptance,
  required checks, write scope after checks, `qa-task-evidence-v1`, relay report template);
  self-contained evidence `scripts/qa_evidence.py` + `assemble_evidence.py` with artifact source
  SHA-256/timestamps; `render_report.py` writes `merged-evidence.json`; `qa_gate.py --task-id`
  records task metadata; `check_stack.py` reports suite version 0.7.0. New schema
  `qa-task-evidence.schema.json`, reference `task-verification.md`; project check templates
  (`templates/checks/structure-project-checks.md`, `templates/scripts/check_http_headers.py`).
- **Cordis plugin v0.7.0**: adds `qa_task_review` (6th tool) and host-fact-aware `qa_gate_plan`;
  stub tests 17, real Cordis integration 1, Python self-tests 21.
- **Verdict alignment**: feeding `artifacts/qa/merged-evidence.json` (gate + perf/load/explain
  supplemental checks) to `qa_evidence_read` now returns PASS with all required dimensions,
  matching `render_report.py`; raw gate reports without supplemental checks correctly return
  CONDITIONAL. Supplemental artifacts captured before the gate run are flagged `stale` with
  `freshnessWarnings` (and `assemble_evidence.py --require-fresh` exits 1). Local validation of
  this change correctly flagged the pre-existing 2026-12-29 perf/load/explain artifacts as stale;
  rerun them for a release commit.
- **Task plan**: `docs/structure-project-upgrade-plan.md` documents staged remaining app work
  (Waves A–E) before any product-code action; Team Relay ledger (`T-001` blocked; `T-002`/`T-003`
  pending) still requires coordinator reconciliation.
- **Deterministic package**: `qa-engineering-suite.zip` sha256 is recorded in
  `qa-engineering-suite.zip.sha256`; `checksums.json` covers plugin `lib/`, `skill/`, `schemas/`,
  `docs/`, `templates/` and metadata. Test caches are excluded from the zip.

## RAG retrieval decision (pgvector / hybrid)

The 63-case offline golden set scores **recall@k = 1.0**, citation accuracy 1.0,
faithfulness 1.0, prompt-injection pass rate 1.0, and 0 cross-tenant leakage with the
existing project-scoped lexical BM25 + identifier boost (`services/rag_service.py`).
There is no measured recall gap to close, so adding `pgvector`/embeddings now would add an
extension, embedding provider, cost, latency and ACL-prefiltering surface without evidence
of benefit. Decision: **keep lexical BM25 as the baseline**; revisit hybrid retrieval only
after (a) a golden set built from real multi-project data shows recall@5 or faithfulness
below threshold, and (b) an experiment measures recall/faithfulness, latency, cost and
cross-project ACL isolation against this same 63-case harness (including embeddings that
must be filtered by project before scoring).

## Wave C — performance and database evidence (2026-12-30)

**Base:** `54e3e91` (Wave B) + Wave C changes; PostgreSQL 18 disposable cluster
(`127.0.0.1:55432`, database `mpdms_perf_test`), `alembic upgrade head`, then
`seed_e2e.py --allow-postgres-test --bulk 2000` (project 1: 2001 master joints / 2001
materials). AI per-minute limits were raised for the perf/load runs; production quotas remain
defaults (`AI_USER_DAILY_QUOTA=200`, `AI_PROJECT_DAILY_QUOTA=1000`).

### PERF-002 pagination contract
- List endpoints now return additive headers `X-Total-Count`, `X-Page-Skip`,
  `X-Page-Limit`, `X-Page-Sort` and accept `sort=field,-other` (allowlisted per endpoint) while
  keeping the JSON list body backward-compatible. Structure list endpoints expose server
  filters (fit-up: draw/joint/piece/report/result; final: category/draw/joint/report/result;
  NDT requests: status/type).
- `backend/app/utils/pagination.py` centralizes count/sort/offset/limit; new tests
  `test_pagination_metadata.py` cover headers, filter-scoped totals, sort ordering, invalid
  sort `400`, and all endpoints; `test_openapi_contract.py` pins the new `sort` parameter.
- Frontend server pagination/filtering wired for `MaterialRegister`, `masterjointlist`,
  `WPSRegister`, `WelderRegister` (already present), plus `StructureFitUpInspection` and
  `StructureFinalInspection` (TablePagination + debounced server filters). NDT Requests/NDT
  Status are multi-endpoint merged views; their server contract is ready but full screen
  migration is tracked as a UX-001 follow-up (documented exception).

### PERF-004 / PERF-005 summary aggregation + cache + query counts
- `build_project_summary` now executes **4 SQL statements** (project lookup, one aggregate
  SELECT with scalar subqueries, one NDT-test query, one NDT-status query) instead of ~25;
  result cached per project for `SUMMARY_CACHE_TTL_SECONDS` (default 15s, 0 disables; Redis
  when available) and invalidated on API writes by the request middleware. Tests verify
  `<=4` statements, cache hit = 0 statements, cross-project isolation, write invalidation, and
  preserved RT/UT/fallback/PMI/welder calculations.
- `test_query_counts.py` verifies constant SQL statement counts for list endpoints
  (master/material/fit-up/NDT requests + final joinedload), project detail and dashboard as
  row counts grow; final inspection eager-loads fit-up and returns no duplicate rows.

### PostgreSQL smoke/load/EXPLAIN evidence
- `perf_smoke.py --iterations 10`: **PASS** (health p95 5.0 ms, projects 16.5 ms,
  master-joint 19.0 ms, material 12.3 ms, data-quality 11.3 ms, assistant 256.6 ms).
- `load_test.py --workers 4 --requests 100`: **PASS**, 86/86 completed, 43.27 req/s, 0 errors;
  p95: master-joint 198.4 ms, material 141.6 ms, data-quality 147.2 ms, assistant 245.7 ms
  (budgets 1000/1000/2000/3000 ms).
- `postgres_explain.py`: **PASS**, all required indexes present; master-joint page 0.084 ms
  (`idx_structure_master_joint_project_id_id`), material page 0.176 ms
  (`idx_structure_material_project_id_id`), unique lookup 0.024 ms, final accepted count
  0.035 ms (`idx_structure_final_project_id_id`), no seq scan on indexed list paths.
- Reports refreshed and hashed:
  - `artifacts/qa/perf-report.json` — `E3E16B408B3842423859765378F3E1F76D161821BBAA549EAFAB2D589E25BC58`
  - `artifacts/qa/load-test-report.json` — `F36C8E6D8B829992F75CC9B8D85DFA33AB73835ABC220DD05F9BBF3A305DEB6C`
  - `artifacts/qa/postgres-explain-report.json` — `FD0CF82A155880B96F608E6C1C7BCA5FC757405C6EC50910EAB664C0BDCC7198`
- Full backend suite: **267 tests** pass; Playwright seeded E2E **8/8** pass after the
  Fit-up/Final server-pagination changes. Local evidence copies:
  `.teamrelay/logs/wave-c/{perf,load-test,postgres-explain}-report.json` (ignored).

## Wave D — operations refresh (2026-12-30)

**Base:** `7aedff2` (Wave C) + Wave D changes; PostgreSQL 18 disposable cluster, Alembic head
(including `background_jobs`), `seed_e2e.py --allow-postgres-test --bulk 2000` (2001 joints/
materials). AI per-minute limits raised for the smoke/load runs; production quotas remain defaults.

- Backup/restore drill: **PASS** — `backup_restore_drill.py` dumped and restored 18 tables
  (dump 707,989 bytes; dump SHA-256 `8c21449995074c18e66b86161d3a6da17c58490c11823459024a4f02c3acb81b`;
  report `artifacts/qa/backup-restore-report.json` SHA-256
  `B98CDCF7CC43A2D1B46F58ECA34040458F0ECA7097CA163DC7F09F91E3E44C43`).
- `perf_smoke.py --iterations 10`: **PASS** — health p95 3.2 ms, projects 7.8 ms,
  master-joint 14.4 ms, material 14.4 ms, data-quality 9.0 ms, assistant 160.1 ms.
- `load_test.py --workers 4 --requests 100`: **PASS** — 86/86, 0 errors, 41.52 req/s;
  p95 master-joint 172.3 ms, material 149.7 ms, data-quality 147.3 ms, assistant 254.3 ms.
- `postgres_explain.py`: **PASS** — master-joint page 0.119 ms, material page 0.293 ms,
  unique lookup 0.043 ms, final accepted count 0.052 ms; required indexes present.
- Refreshed report hashes:
  - `perf-report.json` — `535369BD6860739AC5B6E4CFEE2D38CD5E5E1067D2E6FD9A16B8020ECBF54144`
  - `load-test-report.json` — `442281F99155D6C7362052EC90032FB278449DA7241E26074A23882F35EC68FA`
  - `postgres-explain-report.json` — `885299C1DD266E4E4A455B89B0C1A41F43B9934A111BC4267817A48A0C85D1E9`
- Operations evidence: request logs are JSON (no tokens/bodies), `/metrics` includes HTTP
  counters/histogram, durable jobs API + `ASYNC_JOBS` opt-in, hashed Python lockfile and audit
  gates; see `docs/wave-d-operations-report.md`, `docs/release-checklist.md`,
  `docs/supply-chain.md`, `docs/background-jobs.md`, `docs/security-exceptions.md` and local
  `.teamrelay/logs/wave-d/` (ignored).

## Wave E — UX/frontend refresh (2026-12-30)

**Base:** `d4b4354` (Wave D) + Wave E changes; PostgreSQL 18 disposable cluster, Alembic
head, `seed_e2e.py --allow-postgres-test --bulk 2000` (2001 joints/materials).

- `perf_smoke.py --iterations 10`: **PASS** — health p95 4.96 ms, projects 9.79 ms,
  master-joint 18.08 ms, material 16.22 ms, data-quality 12.98 ms, assistant 169.24 ms.
- `load_test.py --workers 4 --requests 100`: **PASS** — 86/86, 0 errors, 40.93 req/s;
  p95 health 120.5 ms, projects 172.7 ms, master-joint 167.9 ms, material 156.9 ms,
  data-quality 152.3 ms, assistant 216.7 ms.
- `postgres_explain.py`: **PASS** — master-joint page 0.096 ms, material page 0.281 ms,
  unique lookup 0.038 ms, final accepted count 0.526 ms; required indexes present, no seq scans.
- Refreshed report hashes:
  - `perf-report.json` — `A26DEE0E5485970AE5EAB7EE121D7DAC91472580E14CE7DAAAA84EDD100D02A0`
  - `load-test-report.json` — `B63AB780C66AB92BFC0C47331ADA25541BB9B4EE205FD16DB600770C3DCB0363`
  - `postgres-explain-report.json` — `51EC2A27B53B8084195632AF8C4284260405F8055204449954D873AEE7DD8B4F694`
- Frontend bundle (Wave E production build): main JS gzip **169.6 KB** (budget 200),
  initial entrypoints **170.1 KB** (budget 250), all JS chunks **292.9 KB** (budget 350) —
  pass; report `artifacts/qa/bundle-report.json`.
- Full QA gate **PASS** evidence `20261230T220048Z`; backend **282 tests**, coverage 71.64%;
  host Jest 22 suites / 84 tests; seeded Playwright E2E **8/8**. UX evidence:
  `docs/wave-e-ux-report.md`, `docs/upload-preview.md`; local `.teamrelay/logs/wave-e/` (ignored).
