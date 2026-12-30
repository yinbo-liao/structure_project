# List pagination, sorting and filtering contract

Wave C (PERF-002) keeps every list endpoint's **JSON body as an array** for backward
compatibility and adds metadata via response headers:

| Header | Meaning |
|---|---|
| `X-Total-Count` | Total matching rows before `skip`/`limit` (respects filters) |
| `X-Page-Skip` | Applied offset |
| `X-Page-Limit` | Applied page size |
| `X-Page-Sort` | Effective sort expression (default `id`) |

## Query parameters

- `skip` (default `0`) and `limit` (default `1000`, max `5000`; NDT tests cap page size at
  `500` as before).
- `sort` — comma-separated allowlisted fields; prefix a field with `-` for descending.
  An `id` tiebreaker is appended automatically for deterministic pages. Invalid sort fields
  return `400` with the allowed field list.
- Existing project-scope and filter parameters remain; filters apply to both rows and
  `X-Total-Count`.

## Endpoints

| Endpoint | Sortable fields | Server filters |
|---|---|---|
| `GET /api/v1/structure/master-joint-list` | `id, draw_no, joint_no, structure_category, page_no, block_no` | project/access + existing contains filters, `exclude_with_fitup` |
| `GET /api/v1/structure/material-register` | `id, piece_mark_no, material_type, grade, heat_no, inspection_status, created_at, updated_at` | `project_id, piece_mark_no, material_type, heat_no, inspection_status` |
| `GET /api/v1/structure/fitup-inspection` | `id, draw_no, joint_no, fit_up_report_no, fit_up_result, fit_up_date, created_at, updated_at` | `project_id, draw_no, joint_no, piece_mark, fit_up_report_no, fit_up_result` |
| `GET /api/v1/structure/final-inspection` | `id, joint_no, draw_no, final_report_no, final_result, created_at, updated_at` | `project_id, structure_category, draw_no, joint_no, final_report_no, final_result` |
| `GET /api/v1/structure/ndt-requests` | `id, joint_no, draw_no, ndt_type, status, request_time, created_at, updated_at` | `project_id, status, ndt_type` |
| `GET /api/v1/structure/ndt-tests` | `id, final_id, method, result, test_date, created_at` | `project_id, final_id` |
| `GET /api/v1/structure/ndt-status-records` | `id, final_id, ndt_type, ndt_result, joint_no, created_at` | `project_id` (required) |
| `GET /api/v1/wps-register` | `id, wps_no, job_trade, status, created_at, updated_at` | `project_id, job_trade` |
| `GET /api/v1/welder-register` | `id, welder_no, qualification, status, created_at, updated_at` | `project_id, qualification, status` |

Example:

```http
GET /api/v1/structure/material-register?project_id=1&skip=50&limit=50&sort=-updated_at,id
X-Total-Count: 2001
X-Page-Skip: 50
X-Page-Limit: 50
X-Page-Sort: -updated_at,id
```

## Frontend usage

`ApiService.getPaginated(url, params)` reads `X-Total-Count`; page helpers exist for fit-up and
final inspections. Material Register, Master Joint List, WPS, Welder, Fit-up and Final screens
use server pagination/filtering with debounced filters resetting to page 1. Fit-up, Final and
Material initialize their filters from URL query parameters (`fit_up_result`, `final_result`,
`inspection_status`, etc.) so Dashboard KPI cards can deep-link to filtered lists (UX-006).
NDT Requests and NDT Status currently merge several endpoints client-side; the
pagination/filter contract is available for a future merge-endpoint migration (tracked under
UX-001).

## Verification

- `backend/tests/test_pagination_metadata.py`
- `backend/tests/test_openapi_contract.py`
- `backend/tests/test_query_counts.py`
