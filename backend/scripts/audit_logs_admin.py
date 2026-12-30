"""Audit-log maintenance: import legacy JSONL/text logs and prune old rows.

Usage (from the repository root or backend directory):

    python backend/scripts/audit_logs_admin.py import --log-dir backend/logs
    python backend/scripts/audit_logs_admin.py prune --days 365 [--dry-run]

The app's durable audit trail is the ``audit_logs`` table (hash-chained). This
script is the documented bridge for legacy ``backend/logs/YYYY-MM-DD.log`` files
and retention/rotation (``AUDIT_RETENTION_DAYS`` default 365).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.database import SessionLocal  # noqa: E402
from app.models import AuditLog  # noqa: E402
from app.routes.structure_inspections import (  # noqa: E402
    _audit_redact,
    _audit_write_db,
)

LEGACY_LINE_RE = re.compile(
    r"^(?P<ts>\S+) \[(?P<entity>[^\]]+)\] (?P<action>.+?) "
    r"id=(?P<id>\S+) project_id=(?P<project_id>\S+) user=(?P<user>\S+) "
    r"before=(?P<before>.*?) after=(?P<after>.*)$"
)


def _none_if_null(value: str):
    return None if value in ("", "None", "null") else value


def _int_or_none(value: str):
    value = _none_if_null(value)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _parse_legacy_line(line: str, date_hint: str):
    match = LEGACY_LINE_RE.match(line)
    if not match:
        ts = datetime.fromisoformat(date_hint)
        return {
            "timestamp": ts,
            "entity": "legacy_log",
            "action": "import",
            "actor": "legacy",
            "record_id": None,
            "project_id": None,
            "details": {"raw": _audit_redact(line[:500])},
        }
    before = match.group("before")
    after = match.group("after")
    return {
        "timestamp": match.group("ts"),
        "entity": match.group("entity"),
        "action": match.group("action"),
        "actor": match.group("user"),
        "record_id": _int_or_none(match.group("id")),
        "project_id": _int_or_none(match.group("project_id")),
        "details": {
            "before": _audit_redact(json.loads(before) if before.strip().startswith("{") else before),
            "after": _audit_redact(json.loads(after) if after.strip().startswith("{") else after),
        },
    }


def import_legacy_logs(db, log_dir: Path, dry_run: bool = False) -> int:
    files = sorted(log_dir.glob("*.log")) if log_dir.exists() else []
    imported = 0
    for path in files:
        date_hint = path.stem
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            parsed = _parse_legacy_line(line, date_hint)
            if not dry_run:
                _audit_write_db(
                    db,
                    entity=parsed["entity"],
                    action=parsed["action"],
                    actor=parsed["actor"],
                    details=parsed["details"],
                    record_id=parsed["record_id"],
                    project_id=parsed["project_id"],
                    timestamp=parsed["timestamp"],
                )
            imported += 1
    return imported


def prune_old_logs(db, days: int, dry_run: bool = False) -> int:
    cutoff = datetime.utcnow() - timedelta(days=days)
    query = db.query(AuditLog).filter(AuditLog.timestamp < cutoff)
    count = query.count()
    if not dry_run and count:
        query.delete(synchronize_session=False)
        db.commit()
    return count


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    import_parser = sub.add_parser("import", help="Import legacy backend/logs/*.log files")
    import_parser.add_argument("--log-dir", default=str(BACKEND_ROOT / "logs"))
    import_parser.add_argument("--dry-run", action="store_true")
    prune_parser = sub.add_parser("prune", help="Delete audit rows older than N days")
    prune_parser.add_argument(
        "--days",
        type=int,
        default=int(os.getenv("AUDIT_RETENTION_DAYS", "365")),
    )
    prune_parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    db = SessionLocal()
    try:
        if args.command == "import":
            count = import_legacy_logs(db, Path(args.log_dir), args.dry_run)
            print(f"{'Would import' if args.dry_run else 'Imported'} {count} legacy audit line(s).")
        else:
            count = prune_old_logs(db, max(1, args.days), args.dry_run)
            print(f"{'Would prune' if args.dry_run else 'Pruned'} {count} audit row(s) older than {args.days} days.")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
