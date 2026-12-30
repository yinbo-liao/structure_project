# Baseline Report — structure_project (T-001 / BL-001)

Date: 2026-12-28
Purpose: reproducible local baseline captured before product changes.

## Environment

| Item | Value |
| --- | --- |
| OS | Microsoft Windows 11 Home, Version 10.0.26300 (Build 26300), x64 |
| Machine | Acer Nitro ANV15-51, 32,472 MB RAM |
| Python | 3.13.7 (system interpreter used to create the venv) |
| pip | 26.3.1 |
| Backend venv | `backend/venv` (fresh, gitignored via `venv/` rule) |
| Node (frontend) | v20.19.5 |
| npm (frontend) | 11.12.1 |
| Node (host default) | v24.15.0 (not used for frontend checks; npm 11.12.1 CLI run under Node 20.19.5) |

Notes on Node provisioning: no nvm/volta/fnm was installed, so Node 20.19.5 was downloaded from the
official distribution (`node-v20.19.5-win-x64.zip`) into a local temp directory and used via its
`node.exe`. The lockfile is npm 11 format/lockfileVersion 3 with an optional peer dependency on
`yaml@^2.4.2`; `npm ci` with the npm 10.7.0 bundled in Node 18.20.4 and npm 10.8.2 bundled in
Node 20.19.5 both fail with `EUSAGE ... Missing: yaml@2.9.1 from lock file`. Running `npm ci`
under Node 20.19.5 with npm 11.12.1 succeeds. Node 20.19.5 satisfies npm 11's
`node >= 20.17.0` engine requirement.

## Install commands and results

### Backend

```powershell
python -m venv backend/venv
backend/venv/Scripts/python.exe -m pip install --upgrade pip
backend/venv/Scripts/python.exe -m pip install -r backend/requirements.txt
```

Result: **PASS** (exit code 0). 83 packages installed. Key resolved versions:
FastAPI 0.169.1, SQLAlchemy 2.1.10, Pydantic 2.14.4, Alembic 1.20.1, pytest 9.2.0,
pytest-cov 7.1.0, LangGraph 1.3.6. Full `pip freeze` evidence:
`.teamrelay/logs/backend-pip-freeze.txt`.

### Frontend

```powershell
# with Node 20.19.5 on PATH
npm ci
```

Result: **PASS** under Node 20.19.5 + npm 11.12.1 (exit code 0), ~1–2 min. 26 deprecation
warnings; 65 audit vulnerabilities reported (10 low, 15 moderate, 36 high, 4 critical).
Evidence: `.teamrelay/logs/frontend-npm-ci.txt`.

## Check results

| Suite / check | Command | Result | Timing | Evidence |
| --- | --- | --- | --- | --- |
| Backend pytest | `cd backend; python -m pytest tests -q` (fresh `backend/venv`) | **FAIL** — exit code 1: 153 passed, 1 failed | 17.19 s (pytest) / ~20 s wall | `.teamrelay/logs/backend-pytest.txt`, `.teamrelay/logs/backend-pytest-summary.txt` |
| Frontend typecheck | `cd frontend; npx tsc --noEmit` (via `node_modules/typescript/bin/tsc` under Node 20.19.5) | **PASS** — exit code 0, no output | ~10 s | `.teamrelay/logs/frontend-tsc.txt` |
| Frontend production build | `cd frontend; npm run build` under Node 20.19.5 | **PASS** with warnings — exit code 0 | ~42 s | `.teamrelay/logs/frontend-build.txt` |

### Baseline-capture wrapper (T-001 revision 2 scope decision)

The coordinator accepted the FastAPI 0.169.1 failure as pre-existing BL-001 evidence and requested
an evidence-only wrapper so the relay verification gate can see a validated result while the raw
pytest failure is preserved verbatim.

Wrapper: `.teamrelay/logs/t001-baseline-capture.mjs`

```powershell
node .teamrelay/logs/t001-baseline-capture.mjs
```

Behaviour: runs the required backend pytest command in `backend/` with
`backend/venv/Scripts/python.exe -m pytest tests -q -o addopts=`, writes raw stdout/stderr to
`.teamrelay/logs/backend-pytest-raw.txt`, then exits **0** only if all of the following hold:

- raw pytest exit code is 1;
- summary parses as `1 failed, 153 passed`;
- the only `FAILED` test is `tests/test_authorization.py::test_duplicate_bulk_update_route_is_removed`;
- no `errors` count is present in the output.

Any unexpected pass, different failure, different count, or extra error makes the wrapper exit 1.

Observed result: **wrapper exit 0**, raw pytest exit code **1**,
`1 failed, 153 passed` (`tests/test_authorization.py::test_duplicate_bulk_update_route_is_removed`).
Gate evidence: `.teamrelay/logs/backend-pytest-baseline-gate.txt`; raw log:
`.teamrelay/logs/backend-pytest-raw.txt`.

### Backend failure detail

`tests/test_authorization.py::test_duplicate_bulk_update_route_is_removed` fails:

```
assert len(matches) == 1
E   assert 0 == 1
```

The test expects exactly one `PUT /api/v1/structure/final-inspection/bulk-update` route on
`app.routes`. The route exists on `structure_inspections.router` (`backend/app/routes/structure_inspections.py:1524`),
but the fresh venv resolved FastAPI 0.169.1 (requirements.txt is unpinned, `fastapi>=0.104.0`).
In that version `app.include_router` stores a lazy `_IncludedRouter` entry in `app.routes` instead
of flattening `APIRoute` objects, so the test's `app.routes` scan finds 0 matches. This is a
pre-existing dependency-drift failure (not caused by this task); fixing it would require pinning
FastAPI or updating the test, both outside this task's write scope. No product code was changed.

Note: `backend/pytest.ini` sets `addopts = -q`; passing a second `-q` on the CLI results in
`-qq`, which suppresses the final summary line. `-o addopts=` was used for the summary capture.

### Frontend build detail

`Compiled with warnings.` (ESLint, non-fatal; CRA build succeeded). Warnings include unused
variables (`AdminRoute` in `src/App.tsx`, `Warning` in components) and
`react-hooks/exhaustive-deps` warnings in `Dashboard.tsx`, `MaterialRegister.tsx`,
`NDTRequests.tsx`, and other components. Also: `DEP0176` deprecation for `fs.F_OK` and
Browserslist data is 8 months old (`caniuse-lite`).

Bundle sizes after gzip (top entries):

```
165.3 kB  build/static/js/main.ea28d1e0.js
11.96 kB  build/static/js/65.5fb57bcc.chunk.js
8.9 kB    build/static/js/3.29ea1bc9.chunk.js
7.74 kB   build/static/js/971.ef4ae6bb.chunk.js
7.41 kB   build/static/js/345.360cf0eb.chunk.js
7.3 kB    build/static/js/86.800e6df2.chunk.js
...
481 B     build/static/css/main.ce0c77bb.css
```

## Flakiness / warnings

- No flaky tests observed; the single pytest failure reproduced consistently on three runs
  (exit code 1 each time).
- Backend test count is 154 (153 passed + 1 failed), vs. "150 tests, all passing" recorded in
  `CLAUDE.md` as of 2026-11-06 — the suite has grown and one test now fails on baseline.
- Frontend tests (`jest`) were not part of this task's required checks and were not run.

## Reproducibility notes

- Backend venv path `backend/venv` is covered by `.gitignore` (`venv/`), so it does not dirty
  the tree.
- Frontend `node_modules/` and `build/` are gitignored.
- Only `docs/baseline-report.md` was added; no product source files were modified.
