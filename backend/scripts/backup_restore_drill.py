#!/usr/bin/env python3
"""Disposable PostgreSQL backup/restore drill (REL-005).

Usage (only local/test/e2e/perf/ci database names are accepted):

    python backend/scripts/backup_restore_drill.py \
      --source-url postgresql://postgres@127.0.0.1:55432/mpdms_perf_test \
      --target-url postgresql://postgres@127.0.0.1:55432/mpdms_restore_test \
      [--out artifacts/qa/backup-restore-report.json]

The script runs ``pg_dump --format=plain`` on the source, restores it into a
fresh target database, and compares row counts for every public table except
``alembic_version``. It refuses production-looking URLs and writes an evidence
report with the dump SHA-256 and per-table counts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO_ROOT / "artifacts" / "qa" / "backup-restore-report.json"
DANGEROUS_PATH = re.compile(r"(prod|production|live|master|primary)", re.I)


def _validate_url(label: str, url: str) -> None:
    if not url.startswith("postgresql://") and not url.startswith("postgres://"):
        raise SystemExit(f"REFUSED: {label} must be a PostgreSQL URL")
    if DANGEROUS_PATH.search(url):
        raise SystemExit(f"REFUSED: {label} looks production-like; use a disposable test DB")
    if not re.search(r"(test|e2e|perf|ci)", url, re.I):
        raise SystemExit(f"REFUSED: {label} name must contain test/e2e/perf/ci")
    if not re.search(r"@(localhost|127\.0\.0\.1|db|postgres)[:/]", url, re.I):
        raise SystemExit(f"REFUSED: {label} must point to a local/test host")


def _psql(url: str, sql: str) -> str:
    result = subprocess.run(
        ["psql", url, "-v", "ON_ERROR_STOP=1", "-t", "-A", "-c", sql],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"psql failed: {result.stderr.strip()[:400]}")
    return result.stdout.strip()


def _tables(url: str) -> list[str]:
    output = _psql(
        url,
        "SELECT tablename FROM pg_tables WHERE schemaname='public' "
        "AND tablename <> 'alembic_version' ORDER BY tablename",
    )
    return [line.strip() for line in output.splitlines() if line.strip()]


def _counts(url: str, tables: list[str]) -> dict[str, int]:
    counts = {}
    for table in tables:
        value = _psql(url, f'SELECT COUNT(*) FROM "{table}"')
        counts[table] = int(value)
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-url", default=os.getenv("SOURCE_DATABASE_URL", ""))
    parser.add_argument("--target-url", default=os.getenv("TARGET_DATABASE_URL", ""))
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    source = args.source_url.strip()
    target = args.target_url.strip()
    _validate_url("source", source)
    _validate_url("target", target)
    if source == target:
        raise SystemExit("REFUSED: source and target must be different databases")
    if os.getenv("ENVIRONMENT", "").strip().lower() == "production":
        raise SystemExit("REFUSED: backup drill must not run with ENVIRONMENT=production")

    out_path = args.out.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dump_path = out_path.parent / "backup-restore-drill.sql"
    started = datetime.now(timezone.utc).isoformat()

    # Target must start empty (fresh restore database).
    existing_target_tables = _tables(target)
    if existing_target_tables:
        raise SystemExit(
            "REFUSED: target database is not empty; drop/recreate a fresh target DB first"
        )

    dump = subprocess.run(
        [
            "pg_dump", source, "--format=plain", "--no-owner", "--no-privileges",
            "--file", str(dump_path),
        ],
        capture_output=True, text=True,
    )
    if dump.returncode != 0:
        print(f"pg_dump failed: {dump.stderr.strip()[:400]}", file=sys.stderr)
        return 1
    dump_bytes = dump_path.read_bytes()
    dump_sha = hashlib.sha256(dump_bytes).hexdigest()

    restore = subprocess.run(
        ["psql", target, "-v", "ON_ERROR_STOP=1", "-f", str(dump_path)],
        capture_output=True, text=True,
    )
    if restore.returncode != 0:
        print(f"restore failed: {restore.stderr.strip()[:400]}", file=sys.stderr)
        return 1

    source_tables = _tables(source)
    target_tables = _tables(target)
    source_counts = _counts(source, source_tables)
    target_counts = _counts(target, target_tables)
    differences = {
        table: {"source": source_counts.get(table), "target": target_counts.get(table)}
        for table in sorted(set(source_counts) | set(target_counts))
        if source_counts.get(table) != target_counts.get(table)
    }
    passed = not differences and sorted(source_counts) == sorted(target_counts)
    report = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "startedAt": started,
        "sourceUrl": source,
        "targetUrl": target,
        "dumpPath": str(dump_path),
        "dumpBytes": len(dump_bytes),
        "dumpSha256": dump_sha,
        "tableCount": len(source_counts),
        "sourceCounts": source_counts,
        "targetCounts": target_counts,
        "differences": differences,
        "passed": passed,
    }
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        f"Backup/restore drill: {'PASS' if passed else 'FAIL'} "
        f"({len(source_counts)} tables, dump {len(dump_bytes)} bytes, sha256={dump_sha})"
    )
    if differences:
        print(f"Count mismatches: {differences}", file=sys.stderr)
    print(f"Report: {out_path}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
