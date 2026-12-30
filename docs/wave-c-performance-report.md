# Wave C performance & database evidence report (2026-12-30)

Scope: Wave C from `docs/structure-project-upgrade-plan.md` / `docs/relay-task-breakdown.md`
(PERF-002 completion, PERF-004/PERF-005 aggregation/cache/query counts, PostgreSQL evidence).
No Wave D/E work was started.

## 1. Delivered items

### PERF-002 — additive pagination contract + large-screen migration
- New `backend/app/utils/pagination.py`: `paginate_query` applies allowlisted stable
  sorting (`sort=field,-other`, automatic `id` tiebreaker), offset/limit and adds
  `X-Total-Count`, `X-Page-Skip`, `X-Page-Limit`, `X-Page-Sort` while returning the same JSON
  list body.
- Wired into master-joint-list, material-register, fit-up, final, NDT requests, NDT tests,
  NDT status records, WPS and Welder endpoints. Added server filters for fit-up
  (`draw_no`, `joint_no`, `piece_mark`, `fit_up_report_no`, `fit_up_result`), final
  (`structure_category`, `draw_no`, `joint_no`, `final_report_no`, `final_result`) and NDT
  requests (`ndt_type`).
- Updated `test_openapi_contract.py` to pin `sort` and `skip`; added
  `test_pagination_metadata.py` (headers, filter-scoped totals, multi-key sort, invalid sort
  `400`, all endpoints, filters).
- Frontend: `ApiService.getPaginated`/page helpers; `StructureFitUpInspection` and
  `StructureFinalInspection` now use server pagination + debounced server filters +
  `TablePagination` with `X-Total-Count`; existing Material/Master/WPS/Welder server paging
  retained.
- Documented in `docs/api-pagination.md`.

### PERF-004 / PERF-005 — summary aggregation, cache, N+1 tests
- `build_project_summary` rewritten from ~25 SQL statements to **4**:
  1. project lookup; 2. one aggregate SELECT with scalar subqueries for counts; 3. one
  NDT-test row query (joined to final welder); 4. one NDT-status row query (joined to final
  result). Per-method length/joint success rates, fallback to NDT status records, rejected
  length caps and welder performance are computed in Python with identical outputs.
- Per-project cache `summary:project:<id>` controlled by `SUMMARY_CACHE_TTL_SECONDS`
  (default 15s, 0 disables; Redis when available, in-memory fallback). API write requests
  invalidate cached summaries via request middleware; project isolation is preserved.
- `test_summary_aggregation.py` verifies ≤4 statements, cache hit = 0 statements, write
  invalidation + cross-project isolation, empty project defaults, and full RT/UT/PMI/fallback/
  welder numbers. `test_query_counts.py` verifies constant statement counts for list
  endpoints, project detail and dashboard as rows grow; final inspection uses `joinedload(fitup)`
  with no duplicate rows.
- `docs/performance-baseline.md` documents the new waveform/evidence; `docs/environments.md`
  documents `SUMMARY_CACHE_TTL_SECONDS`.

### PERF-003 / PostgreSQL evidence refresh
Temporary PostgreSQL 18 cluster (`127.0.0.1:55432`, `mpdms_perf_test`), `alembic upgrade head`,
`seed_e2e.py --allow-postgres-test --bulk 2000` (2001 master joints/materials), production build:

- `perf_smoke.py --iterations 10`: **PASS** (health p95 5.0 ms, projects 16.5 ms,
  master-joint 19.0 ms, material 12.3 ms, data-quality 11.3 ms, assistant 256.6 ms).
- `load_test.py --workers 4 --requests 100`: **PASS** (43.27 req/s, 86/86, 0 errors; p95:
  master-joint 198.4 ms, material 141.6 ms, data-quality 147.2 ms, assistant 245.7 ms).
  (AI per-minute limits raised for this smoke run; production quotas remain at their defaults.)
- `postgres_explain.py`: **PASS**, all required indexes present, no seq scans on indexed list
  paths: master-joint page 0.084 ms, material page 0.176 ms, unique lookup 0.024 ms, final
  accepted count 0.035 ms.
- Report hashes: `perf-report.json` `E3E16B408B3842423859765378F3E1F76D161821BBAA549EAFAB2D589E25BC58`;
  `load-test-report.json` `F36C8E6D8B829992F75CC9B8D85DFA33AB73835ABC220DD05F9BBF3A305DEB6C`;
  `postgres-explain-report.json` `FD0CF82A155880B96F608E6C1C7BCA5FC757405C6EC50910EAB664C0BDCC7198`.

## 2. Verification summary

| Check | Result |
|---|---|
| Backend full suite (`cd backend; python -m pytest tests -q`) | **PASS**, 267 tests |
| Wave C tests (`test_pagination_metadata`, `test_summary_aggregation`, `test_query_counts`, updated `test_openapi_contract`) | **PASS** |
| `alembic upgrade head` on PostgreSQL 18 + seed bulk 2000 | **PASS** |
| PostgreSQL perf smoke / load test / EXPLAIN gate | **PASS** (reports refreshed) |
| Frontend `npx tsc --noEmit` + `npm run build` | **PASS** |
| Playwright seeded E2E (production build, `--bulk 60`) | **PASS 8/8** |
| Full QA gate (`qa_gate --profile full --run`) | **PASS**, evidence `20261230T140739Z`; coverage **70.59%** |

## 3. Residual risks / follow-ups

1. **NDT Requests / NDT Status frontend screens** are still multi-endpoint merged views and
   use client-side aggregation/filtering; backend pagination/filter contract and headers are
   ready. Full merge-endpoint migration is tracked with UX-001.
2. Fit-up/Final export currently exports the current page; an all-pages export loop is a
   small follow-up if needed.
3. Summary cache invalidation is intentionally broad (all summary keys on every API write) to
   guarantee freshness; a per-project invalidation could be added if write volume grows.
4. Load smoke requires raised AI per-minute limits when perf and load runs hit the same server
   within a minute; this is a test-harness configuration detail, not an application error.
5. Wave D (OPS-001/002, REL-001/005) and Wave E (UX-001..006) remain pending.
