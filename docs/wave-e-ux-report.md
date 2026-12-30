# Wave E UX & frontend quality report (2026-12-30)

Scope: Wave E from `docs/structure-project-upgrade-plan.md` (UX-001..UX-006). Wave A–D
completed previously; no backend schema migration was needed for Wave E.

## 1. Delivered items

### UX-001 — component extraction, server pagination status and screen tests
- Extracted focused components/hooks from the large screens:
  - `WPSEditDialog.tsx` (WPS Register now **591 lines**, under the 600-line target);
  - `WelderEditDialog.tsx` (Welder Register 785 lines);
  - `UploadPreviewDialog.tsx` (shared preview/commit UX-004 component);
  - `useUnsavedChangesGuard.ts`; `AsyncState`, `useAsyncData`, `useDebouncedValue`,
    `normalizeApiError` remain shared foundations.
- Existing Jest/RTL tests cover WPS, Welder, NDT Requests, NDT Status, Fit-up, Final,
  Material and Dashboard; added **`masterjointlist.test.tsx`** (render + upload preview/commit),
  `ProjectSelection.test.tsx`, `EditableTable.test.tsx`, `UploadPreviewDialog.test.tsx`,
  `apiErrors.test.ts` and `Login` inline-validation coverage.
- Server pagination remains active for Material, Master, WPS, Welder, Fit-up and Final.
  Fit-up/Final test mocks were updated to assert the server page helpers added in Wave C.
- **Documented exceptions:** NDT Requests and NDT Status still aggregate multiple endpoints
  client-side (dedicated merged paginated backend endpoint is the UX-001 follow-up); the
  remaining large files exceed the 600-line target after behavior-preserving extraction
  (StructureFitUpInspection ~1449, NDTStatus ~1539, StructureFinalInspection ~1180,
  masterjointlist ~1000, WelderRegister 785) and are tracked for the next refactor pass.
  WPS/Welder upload previews keep validate-on-commit dialogs in this wave.

### UX-002 — optimistic edit, rollback/toast, 409 conflict and unsaved guard
- Backend `app/utils/optimistic.py` + update routes for Master Joint List and Material
  Register: clients may send last-known `expected_updated_at` (or `updated_at`); a mismatch
  returns **409** with `detail = {message, code: "version_conflict", current_record}` and no
  partial mutation. Requests without a version remain backward compatible. Updates explicitly
  write microsecond `updated_at` so conflict detection works on SQLite too.
- `EditableTable`: per-row saving state (spinner + disabled Save/Cancel/Delete), last-known
  version automatically included in `onUpdate` payload, success toast, safe error toast with
  optimistic draft rollback to the last-known row, 409 conflict toast + `onConflict` parent
  callback + keeps the current server record, accessible row action labels, table label, and
  unsaved-changes guard (`beforeunload` + anchor navigation confirmation).
- Tests: `backend/tests/test_optimistic_conflict.py` (stale 409/current record/no mutation,
  matching version succeeds, legacy no-version update) and
  `frontend/src/components/Common/EditableTable.test.tsx` (saving state/version payload,
  rollback on 500 without stack leak, conflict callback/current record, beforeunload guard).
- E2E conflict scenario was not added; conflict behavior is covered at API and component
  levels (documented as a follow-up).

### UX-003 — validation/error normalization and inline errors
- `api.ts` exports `normalizeApiError`/`getApiErrorMessage`: FastAPI 422 `detail` arrays map
  to `fieldErrors`; 409 exposes `currentRecord`; 403/404/409/5xx/network errors get stable safe
  wording and never return raw exception/stack strings.
- `useAsyncData`, `EditableTable`, upload preview and `Login` use the normalizer; Login maps
  server field errors to inline `TextField` helper/error state (preserving existing lockout
  messages) and keeps raw internals hidden.
- Existing `AsyncState` loading/empty/error/forbidden/read-only states remain the shared UI.
- Tests: `frontend/src/services/apiErrors.test.ts` (422/403/404/409/500/network) and
  `Login.test.tsx` inline 422 test; existing `AsyncState.test.tsx` covers states.

### UX-004 — upload preview dry-run, error CSV and commit policy
- New backend preview endpoints (editor/project scoped, read-only, same upload guards):
  - `POST /api/v1/structure/material-register/upload/preview`
  - `POST /api/v1/structure/master-joint-list/upload/preview`
  Returning total/valid/invalid counts, create/update/invalid summary, row-level errors,
  `error_csv` and bounded `rows_preview`.
- New `backend/app/utils/upload_preview.py` validates supported formats, required fields,
  category values and natural-key upsert decisions; no database writes.
- Frontend `UploadPreviewDialog` shows summary chips, row error table, downloads error CSV,
  disables commit when no valid rows remain, and displays commit errors. Material Register
  previews on file selection; Master Joint upload dialog adds Preview → Commit.
- Policy documented in `docs/upload-preview.md`: preview is read-only; commit endpoint
  re-validates authoritatively and skips/reports invalid rows; duplicate/natural-key upserts
  documented.
- Tests: `backend/tests/test_upload_preview.py` (read-only assertion, row reasons, error CSV,
  commit valid rows, access/format) and `UploadPreviewDialog.test.tsx` +
  `masterjointlist.test.tsx` preview/commit flow.

### UX-005 — accessibility tests and fixes
- Added jest-axe coverage for **Layout/nav**, **ProjectSelection**, and **Dashboard**;
  existing axe tests cover Login, AsyncState, NDT Requests, NDT Status, Fit-up and Final
  inspection tables/dialogs.
- Fixes found by axe/tests: ProjectSelection summary icon button and project actions now
  have accessible names, subtitle is no longer a skipped heading; Dashboard progress bars
  have `aria-label`, heading hierarchy is valid (section `h2`, data typography non-heading),
  KPI cards are keyboard-operable buttons; Login labels/error helper text validated.
- `jest-axe` tests pass on host Node 24 (full Jest: 22 suites / 84 tests).
- **Manual keyboard walkthrough (recorded):**
  1. Login page: Tab reaches email → password → Sign In; error alert announced; axe clean.
  2. Layout: Tab reaches drawer toggle, navigation buttons (Dashboard, AI Assistant, etc.),
     user menu; Enter opens AI Assistant panel; `Escape` closes MUI dialog/menu; drawer
     nav labels have accessible names.
  3. Project Selection: Tab reaches header menu, Create/Refresh actions, per-card Enter and
     Summary buttons (aria-labels include project name), Assign; Enter selects project;
     loading/empty language is visible.
  4. Dashboard: Tab reaches Auto-refresh switch → Refresh → five KPI card buttons; Enter/Space
     activates navigation; progress bars expose labels; Last updated has `aria-live="polite"`;
     error alert appears safely on failure.
  5. Inspection table: checkbox labels (“Select all rows” / “Select row N”), Edit row
     button opens inputs, Save/Cancel labelled; dialogs trap focus and close with Escape.
  Limitations: automated axe + jsdom only; no screen-reader/browser matrix run in this
  environment (documented follow-up for release staging).

### UX-006 — dashboard freshness, refresh and KPI navigation
- Dashboard shows `Last updated` timestamp (`aria-live="polite"`), manual Refresh button
  (`aria-label="Refresh dashboard"`), and **Auto-refresh off by default** with a 30s
  toggle; no background polling occurs unless enabled.
- Safe error alert on summary failure with normalized message; summary cache semantics
  (PERF-004) are preserved (manual refresh calls the existing summary endpoint).
- Five KPI cards are clickable/keyboard-accessible and navigate to:
  - Total Joints → `/structureproject/master-joint-list`
  - Fit-up Done → `/structureproject/fitup-inspection?fit_up_result=accepted`
  - Final Done → `/structureproject/final-inspection?final_result=accepted`
  - Material Used → `/structureproject/material-register?inspection_status=inspected`
  - NDT Requests → `/structureproject/ndt-requests`
- Fit-up, Final and Material screens initialize filters from URL query parameters so the
  deep links are understood by backend/UI.
- Tests: Dashboard suite (9 tests: render, error, refresh, AI, auto-refresh default/toggle,
  KPI navigation, safety, axe); existing screen tests pass.

## 2. Verification summary

| Check | Result |
|---|---|
| Backend full suite (`cd backend; python -m pytest tests -q`) | **PASS**, 282 tests; coverage **71.64%** |
| Frontend `npx tsc --noEmit` + `npm run build` | **PASS**; bundle 169.6 KB main / 170.1 KB initial / 292.9 KB total gzip (all budgets pass) |
| Frontend Jest suite (host Node 24, `CI=true npm test -- --watchAll=false`) | **PASS**, 22 suites / 84 tests |
| Playwright seeded E2E (production build, `--bulk 60`) | **PASS 8/8** (preserved Enter button accessible name; fixed an E2E regression found during this run) |
| Full QA gate (`qa_gate --profile full --run`) | **PASS**, evidence **`20261230T220048Z`** |
| PostgreSQL perf/load/EXPLAIN refresh | **PASS** — perf p95 health 5.0 ms / projects 9.8 ms / master 18.1 ms / material 16.2 ms / assistant 169.2 ms; load 86/86, 0 errors, 40.93 req/s; EXPLAIN required indexes/no seq scans; report SHA-256 recorded in `docs/performance-baseline.md` |

## 3. Residual risks / follow-ups

1. **UX-001 large-file exceptions:** NDT Requests/NDT Status merged multi-endpoint server
   pagination and full ≤600-line splitting of the remaining inspection screens are follow-ups;
   behavior is covered by RTL/axe tests.
2. **Upload previews** are implemented for Material Register and Master Joint List; WPS/Welder
   keep validate-on-commit dialogs.
3. **Optimistic concurrency** covers the two EditableTable-backed resources (Master Joint List,
   Material Register); inline NDT/final/fit-up edit flows already refresh from server and do
   not send version tokens yet.
4. **BrowserRouter navigation guard** covers browser unload and anchor clicks; programmatic
   in-app navigation during dirty edits is best-effort (no data-router blocker).
5. **E2E edit-conflict** scenario not automated; API + component tests cover 409 rollback.
6. Manual accessibility walkthrough was performed via code/DOM review and Jest axe; run a
   real screen-reader/browser matrix in release staging.
7. Wave E completes the planned wave sequence; carry the remaining UX-001 follow-ups into a
   future hardening cycle.
