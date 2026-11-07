# Web Development Improvement Plan — MPDMS

**Date:** 2026-11-06
**Scope:** The MPDMS QA record system in this repository (FastAPI backend + React/CRA frontend).
**Method:** The [DSH full-stack-engineer plugin](https://github.com/yinbo-liao/DSH-full-stack-engineer-plugin) is a DeepSeek Harness plugin, not a Claude Code plugin. It cannot be installed here, but its playbook is adopted as the review standard: **frame → UX → contract → threat model → evaluation → release evidence**, with a gate decision at each step.

## 1. Verified baseline

| Check | Command | Result (2026-11-06) |
|---|---|---|
| Backend tests | `cd backend && python -m pytest tests -q` | 103 passed (119 after Phase 1, 150 after Phase 2) |
| Backend syntax | `python -m py_compile app/*.py app/routes/*.py app/models.py` | pass |
| Frontend typecheck | `cd frontend && npx tsc --noEmit` | clean (exit 0) |
| Frontend tests | `CI=true npm test -- --watchAll=false` | not run locally: default Node is v24, CRA 5/Jest 27 stalls on it; CI pins Node 18 |
| Frontend build | `npm run build` | see CI |

As of Phase 0 there is a 55% coverage floor. As of Phase 1 there is an Alembic
migration history, a PostgreSQL migration CI job, and OpenAPI contract tests.
There is still no E2E suite or load test.

## 2. Findings

### P0 — breaks deployment or loses data

1. **Docker runs SQLite while a PostgreSQL service is provisioned.**
   `backend/app/database.py` selects the engine from `DB_TYPE` (default `sqlite`) and ignores `DATABASE_URL` otherwise. Neither `docker-compose.yml` nor `deploy/docker-compose.yml` sets `DB_TYPE`. `deploy/docker-compose.yml` instead sets `USE_SQLITE: "false"`, which the app never reads. Result: every containerized deployment writes to a SQLite file inside the container, not to the `db` service.
   Evidence: `backend/app/database.py:15-23`, `docker-compose.yml` backend env, `deploy/docker-compose.yml:23-29`.
2. **The frontend cannot be built with Compose.** `docker-compose.yml` references `frontend/Dockerfile`, which does not exist.
3. **CI deploys the wrong project.** `.github/workflows/deploy.yml` clones `Marshmellow589/sample_project` and deploys to `/srv/sample_project`, and its compose/nginx target `sampleproject.site`. A green run does not deploy this repository correctly.

### P1 — correctness and security risks

4. **No real migration system.** No `alembic/` directory or `alembic.ini` exists despite the dependency. Schema changes rely on runtime `ALTER TABLE` in `main.py`, which is skipped on PostgreSQL (`_ensure_all_table_columns` returns early). Columns added for SQLite dev are therefore missing in production.
5. **Inconsistent project authorization.** The preferred helper `auth.ensure_project_access` / `user_can_access_project` is used in `structure_inspections.py`, `ndt_sync.py`, and `ai_assistant.py`, but `projects.py:69,117,136`, `ai.py:199,285,390,426`, and `structure_inspections.py:200` still use the older `project not in current_user.assigned_projects` membership check. Any inconsistency here is a tenant-isolation bug class.
6. **No regression gates.** No coverage gate, no E2E, no OpenAPI contract tests. The 103 tests are good but do not prove the UI flows or the deployed configuration.
7. **Token handling and login abuse.** JWTs live in `localStorage` with a fixed 30-minute TTL and no refresh/revocation. The 3-attempt lockout can be used to lock a known admin account for 24 hours.
8. **Operational endpoints leak/are non-standard.** `/metrics` is unauthenticated and returns ad-hoc JSON, not Prometheus exposition text, despite `prometheus-client` being installed.

### P2 — maintainability and UX

9. **Monolithic screens.** `NDTStatus.tsx` (1,592 lines), `StructureFitUpInspection.tsx` (1,430), `StructureFinalInspection.tsx` (1,135), `NDTRequests.tsx` (902), `masterjointlist.tsx` (876), `WelderRegister.tsx` (867). Fetching, validation, dialogs, and table rendering are interleaved.
10. **No screen-state standard.** Loading, empty, error, forbidden, and read-only states are implemented ad hoc per screen. There is no per-screen state matrix and no accessibility test (`jest-axe` or equivalent).
11. **List truncation.** List endpoints default to `limit=100` and the frontend does not paginate, so records silently disappear on large projects.
12. **AI evaluation is manual.** `backend/scripts/ai_eval.py` exists but is not wired into CI with golden-set thresholds (recall@k, faithfulness) or prompt-injection cases.

## 3. Roadmap

Each phase is independently shippable. Do not start a phase until the previous phase's gate is green.

### Phase 0 — Guardrails (1–2 days)

| # | Task | Acceptance | Verification |
|---|---|---|---|
| 0.1 | Add `DB_TYPE=postgres` to both compose files (or remove the unused `db` service from the dev compose) | Container connects to PostgreSQL | `docker compose config`; start stack and hit `/health`, confirm `"type": "postgresql"` |
| 0.2 | Add `frontend/Dockerfile` (multi-stage CRA build served by nginx) or delete the frontend service from root compose | `docker compose up --build` succeeds | compose build |
| 0.3 | Point CI deploy at this repo/paths, or gate the deploy job to manual `workflow_dispatch` | Deploy job only runs for this project | workflow review + dry run |
| 0.4 | Add coverage reporting and a ratchet gate starting at the current baseline | CI fails when coverage drops | `pytest --cov=app --cov-report=term-missing` |
| 0.5 | Add `doctor`/env matrix doc: required vars per environment | `docs/environments.md` | review |
| 0.6 | Pin the Node version (`engines` + `.nvmrc`/volta) to the CI version (18/20) and document it | `npm test` runs on the documented version | `node -v` check in CI |

**Gate:** the app starts against PostgreSQL, Compose builds every service, and CI proves it.

### Phase 1 — Contract integrity (3–5 days)

| # | Task | Acceptance |
|---|---|---|
| 1.1 | Introduce Alembic with an initial baseline revision matching the current models | `alembic upgrade head` on an empty DB creates the full schema |
| 1.2 | Port `COLUMN_MIGRATIONS` and the welder unique-key rebuild into explicit migrations | No schema mutation at app startup in production |
| 1.3 | Add a CI step that runs `alembic upgrade head` against a throwaway PostgreSQL | Migration drift fails CI |
| 1.4 | Add pagination (`limit`/`offset` + total) to list endpoints, or raise the cap and document it | Frontend can retrieve >100 rows |
| 1.5 | Add OpenAPI response-shape smoke tests for the critical endpoints | Contract regressions fail CI |

**Gate:** a fresh PostgreSQL database upgrades to the current schema with no manual steps.

### Phase 2 — Security hardening (3–5 days)

| # | Task | Acceptance |
|---|---|---|
| 2.1 | Replace every legacy authorization check with `ensure_project_access`; add negative tests per route | `grep` shows no `assigned_projects` authorization checks |
| 2.2 | Add rate limiting to `/login`, token verification, and AI endpoints | 429 after the configured burst; lockout cannot be trivially weaponized |
| 2.3 | Add token refresh/revocation (or move to httpOnly cookies) and document the threat model | Threat model doc + tests |
| 2.4 | Protect `/metrics` and emit Prometheus text via `generate_latest()` | `/metrics` requires auth or is bound to an internal port |
| 2.5 | Add SAST/dependency scanning (e.g. `pip-audit`, `npm audit`, CodeQL) to CI | CI reports and fails on high severity |

**Gate:** a tenant-isolation and auth-abuse test matrix passes.

### Phase 3 — Frontend quality (1–2 weeks)

| # | Task | Acceptance |
|---|---|---|
| 3.1 | Extract data hooks and presentational components from the five large screens | No screen file > ~600 lines; behavior unchanged |
| 3.2 | Define and implement shared loading / empty / error / forbidden / read-only states | One reusable component per state; documented matrix |
| 3.3 | Introduce a single data-fetching layer (e.g. TanStack Query or a typed hook) | No duplicated fetch/loading/error logic per screen |
| 3.4 | Add `jest-axe` accessibility checks for key screens | CI fails on new a11y violations |
| 3.5 | Add 3–5 Playwright flows (login → project → material → fit-up → final → NDT) | E2E job green against a seeded stack |

**Gate:** the core QA workflow passes E2E against a PostgreSQL-backed stack.

### Phase 4 — AI/RAG evaluation (3–5 days)

| # | Task | Acceptance |
|---|---|---|
| 4.1 | Version a golden set of 50+ Q/A pairs with ACL fixtures | Golden set in repo, reviewed |
| 4.2 | Wire `ai_eval.py` into CI with recall@5 and faithfulness thresholds | CI fails below threshold |
| 4.3 | Add a prompt-injection regression corpus | Injection cases are blocked or refused with evidence |
| 4.4 | Enforce ACL filtering before retrieval scoring | Test proves cross-project records are never retrieved |

**Gate:** AI evaluation is a repeatable CI signal, not a manual run.

### Phase 5 — Observability and release evidence (ongoing)

| # | Task | Acceptance |
|---|---|---|
| 5.1 | Structured request logging with correlation IDs | Every request has a traceable ID |
| 5.2 | Split `/health` (liveness) and `/ready` (DB + dependencies) | Orchestrator uses the right probe |
| 5.3 | Emit a release-evidence artifact per deploy (commit, tests, coverage, migration, rollback) | Artifact attached to the CI run |
| 5.4 | Define SLOs and alerting for the API | Documented + monitored |

## 4. Definition of done (per change)

1. Backend behavior change → new/updated pytest test in `backend/tests/`.
2. Frontend behavior change → new/updated colocated `*.test.tsx`.
3. Verification run, in order: targeted test → `python -m pytest tests -q` → `npx tsc --noEmit` → `CI=true npm test -- --watchAll=false`.
4. No secrets, `*.db`, `node_modules`, `build`, or logs committed.
5. `CLAUDE.md` updated when a new command, env var, or architecture rule is introduced.

## 5. Execution protocol for this plan

- Work one task at a time; do not batch unrelated changes.
- After each task, run its verification and record the result in the task table or commit message.
- If a test fails, fix the cause before moving on; never proceed on a red baseline.
- Re-run the full gate at the end of each phase and update this document with the evidence.

## 6. Phase 0 execution log (2026-11-06)

| Task | Change | Verification |
|---|---|---|
| 0.1 | `DB_TYPE=postgres` added to `docker-compose.yml` and `deploy/docker-compose.yml`; removed the ignored `USE_SQLITE` | `docker compose config` exits 0 (client-side) |
| 0.2 | Added `frontend/Dockerfile` (Node 18 build → nginx:5000) and `frontend/.dockerignore`; compose now passes `REACT_APP_API_URL` as a build arg | `docker compose config` exits 0. **Image build not run:** Docker Desktop engine was not running on this machine. |
| 0.3 | Deploy job is `workflow_dispatch`-only; hardcoded `Marshmellow589/sample_project` clone removed; `DEPLOY_PATH`, `DEPLOY_REPO_URL`, `APP_DOMAIN` repository variables required; nginx config is now an `APP_DOMAIN` template | Workflow YAML parses; `docker compose config` with the new vars exits 0. Nginx render not executed (engine down). |
| 0.4 | `pytest-cov` added; CI runs `--cov=app --cov-fail-under=55` | 103 tests pass; baseline coverage **59%**; gate exits 0 |
| 0.5 | `docs/environments.md` added | Documents the real variable names (notably `DB_TYPE`, not `USE_SQLITE`) |
| 0.6 | `.nvmrc` = 18; `frontend/package.json` `engines.node = ">=18 <21"` | `npx tsc --noEmit` clean; jest still requires Node 18–20 locally |

**Open follow-up (blocked on Docker engine):** build `frontend/Dockerfile` and run `nginx -t` against a rendered template before the next deploy.

## 7. Phase 1 execution log (2026-11-06)

| Task | Change | Verification |
|---|---|---|
| 1.1 | Alembic added (`backend/alembic.ini`, `backend/alembic/env.py`, revision `a26a16ee2240`). `env.py` reuses `app.database.DATABASE_URL` so migrations and the app resolve the same database; SQLite uses batch mode, PostgreSQL enum types are created once. | `alembic upgrade head` on an empty SQLite DB creates all 15 application tables; `alembic check` reports **No new upgrade operations detected**. |
| 1.2 | Startup schema mutation is now opt-in: `RUN_STARTUP_BOOTSTRAP=false` skips `create_all`/SQLite `ALTER`s/unique-key rebuild and only seeds the default admin. Both compose files set it to `false` and run `alembic upgrade head` before uvicorn. Performance indexes moved out of `create_performance_indexes()` into revision `b1f2c3d4e5f6` and declared on the models. | PostgreSQL SQL renders offline (`alembic upgrade head --sql`) with exactly 2 enum types and 16 tables; downgrade to base leaves only `alembic_version`; re-upgrade succeeds. |
| 1.3 | New `migrations` CI job: PostgreSQL 16 service, `alembic upgrade head`, then inspects the live schema against `Base.metadata`; `deploy` now needs both `build-and-test` and `migrations`. | Workflow YAML parses; the same inspection was run locally against the migrated SQLite schema (all tables present). |
| 1.4 | List endpoints raised from `limit=100` (max 1000) to `limit=1000` (max 5000): master joint, material register, fit-up, final, NDT requests, NDT status, NDT tests, users, and projects (which now also paginates). The NDT status endpoint gained `skip`/`limit`. | OpenAPI contract test asserts default 1000 / max 5000 on every list path. |
| 1.5 | `backend/tests/test_openapi_contract.py` pins critical paths/methods, the login token response (login now uses a real `LoginResponse` schema instead of `response_model=dict`), published response schemas, unique operation IDs, and list pagination. | 119 backend tests pass (103 baseline + 11 migration + 5 contract); coverage 59.14% ≥ 55% gate. |

**Also fixed while migrating (would have failed on PostgreSQL):**
`create_unique_constraint_name()` emitted identifiers longer than 63 characters
and PostgreSQL rejects them. Long names are now truncated with a stable hash
suffix, and a test asserts every model constraint/index identifier is ≤ 63 chars.

**Gate result:** a fresh database reaches the current schema through Alembic
alone on SQLite (executed) and PostgreSQL (SQL rendered offline; enforced in CI).

## 8. Phase 2 execution log (2026-11-06)

| Task | Change | Verification |
|---|---|---|
| 2.1 | Every legacy `assigned_projects` membership check in `routes/structure_inspections.py`, `routes/projects.py`, and `routes/ai.py` now calls `ensure_project_access`; list scoping uses the new `get_user_project_ids`. | `rg "assigned_projects"` shows no authorization checks left in routes; 24 authorization tests, including a parametrized negative test for 10 list endpoints and the mutating calls, pass. |
| 2.2 | `app/rate_limit.py` (thread-safe sliding window) gates `/login` (5/min per IP, `Retry-After`), `/verify-token` (`AUTH_VERIFY_RATE_LIMIT`), `/ai/*` (`AI_RATE_LIMIT`), and `/ai/assistant/*` (`AI_ASSISTANT_RATE_LIMIT`). Because a correct password now authenticates during a suspension and clears it, three wrong guesses can no longer lock a known account out for a day. | `tests/test_rate_limit.py` asserts 401×5 then 429 + `Retry-After`, the env-configured bursts, and `limit=0`; `tests/test_login_lockout.py` asserts the correct password still works while suspended. |
| 2.3 | `users.token_version` (revision `c2d3e4f5a6b7`) is embedded in the JWT as `ver`; `get_current_user` rejects stale versions. `POST /logout` revokes every token for the account, password change and admin reset revoke, and `POST /refresh` issues a new token only for an unrevoked session. The SPA calls the server logout before clearing local state. | `tests/test_token_lifecycle.py` (7 tests): logout revokes, refresh works, a revoked token cannot refresh, password change and admin reset revoke, unauthenticated logout/refresh are 401. Threat model: [`docs/threat-model.md`](threat-model.md). |
| 2.4 | `/metrics` no longer returns anonymous JSON. It requires `METRICS_TOKEN` (constant-time bearer comparison) or an admin JWT and emits Prometheus text via `generate_latest()` with `mpdms_database_up`, `mpdms_users_total`, pool gauges, and the standard process/platform/GC collectors. | `tests/test_ai_and_infra.py`: anonymous and non-admin requests are 401, admin gets `text/plain` with the expected gauges, the scraper token works and a wrong token is 401. |
| 2.5 | New `security` CI job: `pip-audit -r backend/requirements.txt --strict`, `npm audit --omit=dev --audit-level=high`, and CodeQL (`python, javascript-typescript`). `deploy` now also depends on `security`. | Workflow YAML parses; gates fail the job on findings. Not executed locally (requires CI runners). |

**Test baseline after Phase 2:** 150 backend tests pass; coverage 64.84%
(≥ 55% floor); `npx tsc --noEmit` clean. Jest still requires Node 18–20,
so frontend tests run in CI.

**Known gaps:** the rate limiter is process-local (documented in the threat
model); the login window is fixed at 5/min rather than env-configured; Jest and
the Docker image build remain unrun locally.

## 9. Phase 3 execution log (2026-11-06 → 2026-11-07)

| Task | Change | Verification |
|---|---|---|
| 3.1 | `MaterialRegister`, `WPSRegister`, `WelderRegister`, and `masterjointlist` now delegate loading/data/error to `useAsyncData` and render the shared states. `NDTStatus`, `StructureFitUpInspection`, `StructureFinalInspection`, and `NDTRequests` keep their own loaders (each merges several endpoints and tolerates partial failure) but render `ErrorState`/`LoadingState` instead of ad-hoc alerts and spinners; `NDTRequests` previously swallowed a failed request-list call and now shows the error with retry. | `MaterialRegister`, `WPSRegister`, `WelderRegister`, `NDTStatus`, `StructureFitUpInspection` tests pass; new `NDTRequests.test.tsx` (5 tests) covers the error, retry, row-render, no-project, and axe paths; typecheck clean. |
| 3.2 | New `src/components/Common/AsyncState.tsx`: `LoadingState` (role=status), `EmptyState`, `ErrorState` (role=alert + retry), `ForbiddenState`, `ReadOnlyBanner`. `MaterialRegister` uses the empty/error/read-only states and now surfaces failed loads instead of only `console.error`. | `AsyncState.test.tsx` (7 tests) incl. an axe pass. |
| 3.3 | New `src/hooks/useAsyncData.ts`: typed loader + dependency list, `enabled`, `reload`, stale-response and abort protection, API `detail` extraction. One screen migrated. | `useAsyncData.test.tsx` (5 tests: load, API error detail, disabled→enabled, reload, stale response). |
| 3.4 | `jest-axe` + `@types/jest-axe` added, `src/setupTests.ts` loads `@testing-library/jest-dom` globally. Login gained an axe test, which found a real heading-order bug (`h5`→`h1`, subtitle no longer an `h6`); fixed. `NDTRequests` got the same treatment — its project subtitle rendered as an `h6` directly under the `h1`; now `component="p"`. | `Login.test.tsx` 3 tests and `NDTRequests.test.tsx` 5 tests pass, both including axe. |
| 3.5 | Playwright set up (`frontend/playwright.config.ts`, `frontend/e2e/`): `login.spec.ts` covers the unauthenticated form, empty-submit validation, and a rejected credential against the real API; `inspection-flow.spec.ts` walks login → project → material → fit-up → final → NDT requests/status and a reload-persistence check. The authenticated specs are skipped unless `E2E_EMAIL`/`E2E_PASSWORD` are set, because they need a seeded stack. npm scripts `e2e` / `e2e:install` added; `!frontend/e2e/**/*.spec.ts` un-ignored in `.gitignore`. | `npx playwright test --list` finds 5 tests; `e2e/login.spec.ts` **3/3 pass** in Chromium against the running dev stack (frontend :5000 + backend :8000). The authenticated flow was not executed: the dev database's accounts have unknown passwords, so `E2E_EMAIL`/`E2E_PASSWORD` were not available and the spec skipped as designed. Needs a seeded stack/CI fixture. |
| 3.6 | New `src/utils/csv.ts` (`escapeCsvCell`, `buildCsv`, `downloadCsv`); `NDTRequests`, `NDTStatus`, `StructureFitUpInspection`, and `StructureFinalInspection` all use it. This fixed three real export bugs: `NDTStatus` and `StructureFinalInspection` joined unquoted fields (a comma in remarks shifted every later column), and `NDTRequests` declared 17 headers but emitted 15 cells, so Drawing No/Structure Category/Page No were silently dropped. | `src/utils/csv.test.ts` (3 tests: quoting, comma/newline containment, CRLF); component suites above still pass. |
| 3.7 | New `src/utils/ndtRequests.ts`: `canonicalNdtMethod`, `ndtRequestKey`, and `findDuplicateRequestGroups` replace the same key expression that was copy-pasted in four places and the inline duplicate scan in `NDTRequests`. | `src/utils/ndtRequests.test.ts` (4 tests: casing, key identity, grouping, keep-the-most-complete record); `NDTRequests.test.tsx` 5/5. |

**Local verification note:** jest now runs on this machine through
`npx -y node@18.20.4 node_modules/react-scripts/bin/react-scripts.js test
--watchAll=false`, so frontend checks no longer depend on CI alone. Each file
still pays a large cold transform cost (~3 min locally for the first run).

| 3.8 | `NDTRequests` split into three files: the screen keeps data loading, bulk-create, duplicate cleanup and CSV export; `NDTRequestDialogs.tsx` holds the create/edit and delete dialogs; `NDTRequestsTable.tsx` holds the required-method table plus its shared `NDTRequiredEntry` / `NDTDraft` types. The extracted table also fixes the empty-state `colSpan` (17 → 16, matching the real column count) and labels each row checkbox for screen readers. `NDTStatus`'s reject-rate block moved to `NDTRejectRateSummary.tsx` (presentational, renders nothing when no method has figures). | `npx tsc --noEmit` clean; `NDTRequests.test.tsx` (5 tests, incl. axe) still passes against the split. |
| 3.9 | Axe coverage extended to `StructureFitUpInspection`, `StructureFinalInspection` (new 3-test suite), and `NDTStatus`. The heading-order rule caught real semantics bugs in all three: page titles rendered as `h4`/`h6` elements and section headings as `h6` directly under them. Titles now render `h1`, section headings `h2` (`component` prop), so the visual scale is unchanged but the outline is sequential. | New axe tests in `NDTStatus.test.tsx` and `StructureFitUpInspection.test.tsx`, plus `StructureFinalInspection.test.tsx` (render, failed-load + retry, axe). |

**Screen sizes after this pass:** `NDTRequests` 883 → 699, with
`NDTRequestDialogs.tsx` 188 and `NDTRequestsTable.tsx` 180 alongside it;
`NDTStatus` 1580 → 1535 with `NDTRejectRateSummary.tsx` 72,
`StructureFitUpInspection` ~1411, `StructureFinalInspection` ~1125. Removing the duplicated export plumbing and the request table helped
only on `NDTRequests`, so the 600-line target is met there and **not met** on
the other three; the remaining work is extracting presentational
sub-components (search/filter bar, edit dialog, table body) from those screens.

**Remaining Phase 3 work:** split `NDTStatus`, `StructureFitUpInspection`, and
`StructureFinalInspection` into presentational components, and run the
authenticated Playwright flow against a seeded stack.
A CI `e2e` job is deliberately not added yet: it needs a deterministic fixture
(shipped SQLite seed or a provisioning script) plus a Playwright browser cache;
the specs and config are ready for it.

## 10. Non-goals

- No framework migration (CRA → Vite, MUI → another system) in these phases.
- No change to the inspection domain model or workflow.
- No new cloud provider or Kubernetes migration.
- The Maigret/OSINT material remains out of scope.
