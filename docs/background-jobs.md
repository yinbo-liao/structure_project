# Background jobs (REL-001)

Long-running work can run through a durable `background_jobs` table and a
bounded in-process worker pool. The default remains **synchronous** so existing
clients and tests do not change; set `ASYNC_JOBS=true` to opt in.

## Data model

Alembic revision `b7c8d9e0f1a2` adds `background_jobs`:

`id`, `project_id` (FK, CASCADE), `user_id` (FK, CASCADE), `kind`, `status`
(`queued|running|succeeded|failed|partial`), `progress` (0–100), `payload`
(JSON), `result` (JSON), `error_message`, `started_at`, `finished_at`,
`created_at`, `updated_at`; indexes on project/status/kind/user.

## API (authenticated; scoped to project access)

- `POST /api/v1/jobs` — body `{project_id, kind, payload}` → `202` with
  `{id, status, progress, links.self}`. Allowed kinds:
  - `ndt_sync_project` — runs `NDTSyncService.sync_project_ndt_data(project_id)`;
  - `ai_assistant_chat` — runs the project assistant with
    `payload.message` / optional `payload.conversation_id`.
- `GET /api/v1/jobs?project_id=&status=&skip=&limit=&sort=` — paginated
  (`X-Total-Count` headers). Admins see all jobs; non-admins see their own
  jobs, and a supplied `project_id` requires project access.
- `GET /api/v1/jobs/{job_id}` — poll status, `progress`, `result` or `error`
  summary. Requires project access; non-admin callers must be the job owner
  (admins can view any project job).
- Rejected/unknown kinds return `422`; unavailable/unauthorized projects return
  `403/404` consistently.

### Polling example

```http
POST /api/v1/jobs
{"project_id": 1, "kind": "ai_assistant_chat", "payload": {"message": "Check welder typos"}}
→ 202 {"id": 42, "status": "queued", "links": {"self": "/api/v1/jobs/42"}}

GET /api/v1/jobs/42
→ 200 {"status": "succeeded", "progress": 100, "result": {...}, "error": null}
```

Frontend/import flows can poll `links.self` with backoff (e.g. 1s → 5s) and
render `status`, `progress`, `result` or `error`; no UI polling is wired by
default in this wave.

## Opt-in integration (`ASYNC_JOBS=true`)

- `POST /api/v1/ai/assistant/chat` submits an `ai_assistant_chat` job and
  returns `202` with the job payload (sync `200` when disabled; idempotency-key
  requests keep the synchronous idempotent path).
- `POST /api/v1/ndt-sync/sync/project/{project_id}` submits an
  `ndt_sync_project` job and returns `202` (sync when disabled; idempotency-key
  requests keep the synchronous idempotent path).
- Excel/CSV upload routes remain synchronous: they stream multipart files
  through the hardened upload/idempotency pipeline and return row-level
  validation results in the existing contract; wrapping them in the job table is
  a documented follow-up if upload sizes/volumes require it.

## Execution guarantees and limits

- `JOB_MAX_WORKERS` (default `2`) bounds concurrent worker threads.
- Each job uses its own SQLAlchemy session; handler exceptions/HTTP errors roll
  back the job session, set `status=failed` with a truncated `error_message`,
  and never expose a traceback or secrets. Success stores a JSON `result` and
  sets `progress=100`.
- Handlers inherit upstream/request timeouts (`AI_TIMEOUT_SECONDS`, retry
  budgets, DB timeouts). There is no hard remote cancellation (a timed-out
  thread finishes its current call); configure provider timeouts appropriately.
- Job rows are durable across API restarts; a job left `running` by a crash can
  be requeued/marked failed by an operator (no automatic lease reclaim yet).

## Tests

```powershell
cd backend
python -m pytest tests/test_background_jobs.py tests/test_migrations.py -q
```

Covers submit → poll lifecycle, failed job error/rollback, project/owner
authorization, invalid kinds, `ASYNC_JOBS` opt-in for assistant chat and NDT
sync, and Alembic upgrade/check.
