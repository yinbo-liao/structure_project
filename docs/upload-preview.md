# Upload preview & commit policy (UX-004)

Large CSV/XLSX imports can be dry-run before writing to the database.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `POST /api/v1/structure/material-register/upload/preview?project_id=<id>` | Validate a Material Register file without writing |
| `POST /api/v1/structure/master-joint-list/upload/preview?project_id=<id>` | Validate a Master Joint List file without writing |
| `POST /api/v1/structure/material-register/upload?project_id=<id>` | Commit (existing idempotent upload endpoint) |
| `POST /api/v1/structure/master-joint-list/upload?project_id=<id>` | Commit (existing upload endpoint) |

Preview requests use multipart `file` form data, the same size/format guards as
upload (`prepare_upload`, row limits, editor project access) and return:

```json
{
  "upload_type": "material_register",
  "dry_run": true,
  "filename": "materials.csv",
  "total_rows": 100,
  "valid_rows": 97,
  "invalid_rows": 3,
  "summary": {"create": 80, "update": 17, "invalid": 3},
  "rows_preview": [{"row": 2, "action": "update", "piece_mark_no": "PM-1", "data": {}}],
  "errors": [{"row": 4, "field": "structure_category", "message": "structure_category must be one of: ..."}],
  "error_csv": "row,field,message\r\n4,structure_category,...\r\n",
  "policy": "Preview is read-only. Commit re-validates every row; ..."
}
```

`rows_preview` is capped at 100 rows; `errors` covers every invalid row.

## Commit policy

1. **Preview never mutates the database** — no rows, audit entries or counters are
   changed. Tests assert the table is unchanged after preview.
2. **Commit re-validates the file** via the existing upload endpoints (the single
   source of truth). Valid rows are inserted/upserted; invalid rows are skipped and
   returned in the commit response `errors` list (e.g. `Row 3: ...`).
3. **Material Register** upserts by `piece_mark_no`; duplicate piece marks in the
   same file update the earlier row. **Master Joint List** upserts by natural key
   `(draw_no, structure_category, page_no, drawing_rev, joint_no)`.
4. Clients should fix rows reported by preview/commit and re-upload the corrected
   file. There is no partial transactional rollback for individually valid rows in
   a file; review the preview summary before committing.
5. Preview/commit require editor access to the project and reject production-like
   destructive paths through the standard project/upload guards.

## Frontend

- `UploadPreviewDialog` displays summary chips, row-level error table, **Download
  error CSV**, and **Commit valid rows**.
- **Material Register:** selecting a file runs preview first; commit calls the
  existing upload endpoint and reloads the table.
- **Master Joint List:** the upload dialog has a **Preview** action; commit runs
  through the same dialog.
- WPS/Welder uploads keep their existing validate-on-commit dialogs in this wave
  (documented follow-up; the preview helper pattern can be extended there).

## Tests

- `backend/tests/test_upload_preview.py` — dry-run read-only, valid/invalid
  summary, error CSV contents, missing-field errors, commit valid rows + skip
  invalid, access/file validation.
- `frontend/src/components/Common/UploadPreviewDialog.test.tsx` — summary/errors,
  error CSV download, disabled commit when no valid rows, commit error display.
- `frontend/src/components/Inspection/masterjointlist.test.tsx` — preview → commit
  flow on the Master Joint screen.
