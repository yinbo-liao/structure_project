# Audit log storage, integrity and retention (SEC-006)

## Storage model

Audit events are written to the durable `audit_logs` table (Alembic revision
`a6b7c8d9e0f1`) instead of unbounded local JSONL files.

Columns: `id`, `timestamp` (UTC, indexed), `actor` (email or `system`),
`action`, `entity`, `record_id`, `project_id` (indexed, FK with
`ON DELETE SET NULL`), `details` (JSON), `prev_hash`, `entry_hash` (indexed).

- **Hash chain:** `entry_hash = SHA-256(prev_hash + "\n" + timestamp +
  actor + action + entity + record_id + project_id + canonical details)`.
  `prev_hash` is the previous row's `entry_hash` (genesis: 64 zeros). The
  canonical JSON uses sorted keys and compact separators; `compute_audit_hash`
  in `app/routes/structure_inspections.py` is the reference implementation.
  Editing/deleting a row breaks all later recomputed hashes.
- **Privacy:** `_audit_redact` drops keys matching password/secret/token/
  authorization/cookie/CSRF/session/credential/hash/API-key markers and caps
  strings at 500 chars, lists at 200 items and nesting at depth 6. AI request
  audit rows contain only metadata (user id, project id, endpoint, model,
  token count, duration, fallback, status), never prompt/response text.
- **Write path:** `_audit` opens a short-lived session if the caller does not
  supply one, writes the chained row and commits; failures are logged without
  breaking the business request. `_audit_write_db` is available for scripts.
- **Admin read endpoints:** `GET /api/v1/audit-logs/dates` (distinct dates),
  `GET /api/v1/audit-logs` (JSON `{items,total,skip,limit}` with `date` and
  `project_id` filters), and `GET /api/v1/audit-logs/{date}` (text lines with
  `skip`/`limit` and `X-Total-Count`). All require the admin role.

## Legacy import (one-time)

Old `backend/logs/YYYY-MM-DD.log` files can be imported without dropping
history:

```powershell
# from repository root or backend/
python backend/scripts/audit_logs_admin.py import --log-dir backend/logs --dry-run
python backend/scripts/audit_logs_admin.py import --log-dir backend/logs
```

The script parses the legacy line format, redacts its before/after snapshots,
and appends rows through `_audit_write_db` so the hash chain remains valid.
Unparseable lines are imported as `legacy_log` records with the raw line capped
at 500 chars.

## Retention / rotation

Default retention is `AUDIT_RETENTION_DAYS=365`. Run pruning on a schedule
(cron/Task Scheduler) or before archiving:

```powershell
python backend/scripts/audit_logs_admin.py prune --dry-run   # count rows older than 365 days
python backend/scripts/audit_logs_admin.py prune --days 365
```

Recommended operational practice: export/archive rows older than the
retention window before pruning, run pruning during a maintenance window, and
retain the database backup that covers the archived period. Pruning removes
oldest rows from the chain; it does not rewrite remaining rows (the newest
remaining rows still chain among themselves, while the link to pruned history
is broken by design — archive the pruned rows if full-chain verification across
the boundary is required).

## Verification

```powershell
cd backend
alembic upgrade head
alembic check
python -m pytest tests/test_audit_logs.py tests/test_migrations.py -q
```
