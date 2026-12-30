"""Read-only PostgreSQL EXPLAIN (ANALYZE) gate for hot list/summary queries.

Refuses production-looking or non-local database URLs. Seeds data is expected
from ``scripts/seed_e2e.py --allow-postgres-test`` on a disposable test database.
Checks required pagination indexes, per-query execution-time budgets, and (for
ordered page/unique lookups) that the target table is not sequentially scanned.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
DEFAULT_OUT = REPO_ROOT / "artifacts" / "qa" / "postgres-explain-report.json"
DANGEROUS = re.compile(r"(^|[\\/_.:-])(prod|production|live)([\\/_.:-]|$)", re.I)

REQUIRED_INDEXES = [
    "idx_structure_master_joint_project_id_id",
    "idx_structure_material_project_id_id",
    "idx_structure_fitup_project_id_id",
    "idx_structure_final_project_id_id",
    "idx_structure_ndt_request_project_id_id",
    "idx_structure_ndt_status_project_id_id",
    "idx_ndt_tests_project_id_id",
    "idx_wps_register_project_id_id",
    "idx_welder_register_project_id_id",
]


def _validate_url(url: str) -> None:
    if os.getenv("ENVIRONMENT", "development").strip().lower() == "production":
        raise SystemExit("REFUSED: EXPLAIN gate must not run with ENVIRONMENT=production")
    if not url or not re.match(r"^postgres(?:ql)?://", url, re.I):
        raise SystemExit("REFUSED: DATABASE_URL must be a PostgreSQL URL")
    if DANGEROUS.search(url) or not re.search(r"(test|e2e|perf|ci)", url, re.I):
        raise SystemExit("REFUSED: DATABASE_URL must target a test/e2e/perf/ci database")
    if not re.search(r"@(localhost|127\.0\.0\.1|\[::1\]|db|postgres)[:/]", url, re.I):
        raise SystemExit("REFUSED: DATABASE_URL must target a local/service PostgreSQL host")


def _plan_summary(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, str):
        data = json.loads(raw)
    else:
        data = raw
    entry = data[0]
    plan = entry["Plan"]
    nodes: List[Dict[str, Any]] = []
    seq_scans: List[str] = []
    index_names: List[str] = []

    def walk(node: Dict[str, Any]) -> None:
        node_type = node.get("Node Type")
        relation = node.get("Relation Name")
        index_name = node.get("Index Name")
        nodes.append({
            "node": node_type,
            "relation": relation,
            "index": index_name,
            "actualRows": node.get("Actual Rows"),
            "actualLoops": node.get("Actual Loops"),
        })
        if node_type == "Seq Scan" and relation:
            seq_scans.append(relation)
        if index_name:
            index_names.append(index_name)
        for child in node.get("Plans") or []:
            walk(child)

    walk(plan)
    return {
        "planningMs": round(float(entry.get("Planning Time", 0.0)), 3),
        "executionMs": round(float(entry.get("Execution Time", 0.0)), 3),
        "nodes": nodes,
        "seqScans": sorted(set(seq_scans)),
        "indexesUsed": sorted(set(index_names)),
    }


def _sql_literal(value: Any) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def main() -> int:
    parser = argparse.ArgumentParser(description="PostgreSQL EXPLAIN gate")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--project-id", type=int)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    url = args.database_url.strip()
    _validate_url(url)

    parsed_url = make_url(url)
    if parsed_url.drivername in ("postgresql", "postgres"):
        parsed_url = parsed_url.set(drivername="postgresql+psycopg2")
    engine = create_engine(parsed_url)
    failures: List[str] = []
    query_results: List[Dict[str, Any]] = []

    with engine.connect() as conn:
        conn.execute(text("SET statement_timeout = '15000ms'"))

        if args.project_id is not None:
            project_id = args.project_id
        else:
            row = conn.execute(text(
                "SELECT p.id FROM projects p "
                "WHERE EXISTS (SELECT 1 FROM structure_master_joint_list m "
                "WHERE m.project_id = p.id) "
                "ORDER BY p.id LIMIT 1"
            )).first()
            if row is None:
                print(
                    "No project with master joints found; seed the database first.",
                    file=sys.stderr,
                )
                return 2
            project_id = int(row[0])

        sample = conn.execute(text(
            "SELECT draw_no, structure_category, page_no, drawing_rev, joint_no "
            "FROM structure_master_joint_list WHERE project_id = :pid "
            "ORDER BY id LIMIT 1"
        ), {"pid": project_id}).first()
        if sample is None:
            print("No master joint sample row found for project.", file=sys.stderr)
            return 2

        index_rows = conn.execute(text(
            "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()"
        )).all()
        existing_indexes = {row[0] for row in index_rows}
        missing_indexes = [name for name in REQUIRED_INDEXES if name not in existing_indexes]
        if missing_indexes:
            failures.append(f"missing required indexes: {', '.join(missing_indexes)}")

        queries = [
            {
                "id": "master_joint_page",
                "sql": (
                    "SELECT id, project_id, joint_no, draw_no, block_no "
                    "FROM structure_master_joint_list "
                    f"WHERE project_id = {int(project_id)} "
                    "ORDER BY id LIMIT 100 OFFSET 0"
                ),
                "budgetMs": 200.0,
                "requireNoSeqScanOn": ["structure_master_joint_list"],
            },
            {
                "id": "material_page",
                "sql": (
                    "SELECT id, project_id, piece_mark_no, grade "
                    "FROM structure_material_register "
                    f"WHERE project_id = {int(project_id)} "
                    "ORDER BY id LIMIT 100 OFFSET 500"
                ),
                "budgetMs": 200.0,
                "requireNoSeqScanOn": ["structure_material_register"],
            },
            {
                "id": "master_joint_unique_lookup",
                "sql": (
                    "SELECT id FROM structure_master_joint_list "
                    f"WHERE project_id = {int(project_id)} "
                    f"AND draw_no = {_sql_literal(sample[0])} "
                    f"AND structure_category = {_sql_literal(sample[1])} "
                    f"AND page_no = {_sql_literal(sample[2])} "
                    f"AND drawing_rev = {_sql_literal(sample[3])} "
                    f"AND joint_no = {_sql_literal(sample[4])} LIMIT 1"
                ),
                "budgetMs": 100.0,
                "requireNoSeqScanOn": ["structure_master_joint_list"],
            },
            {
                "id": "final_accepted_count",
                "sql": (
                    "SELECT COUNT(*) FROM structure_final_inspection "
                    f"WHERE project_id = {int(project_id)} "
                    "AND final_result ILIKE 'accepted'"
                ),
                "budgetMs": 250.0,
                "requireNoSeqScanOn": [],
            },
        ]

        for spec in queries:
            raw = conn.execute(text(
                f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {spec['sql']}"
            )).scalar()
            summary = _plan_summary(raw)
            q_failures: List[str] = []
            if summary["executionMs"] > spec["budgetMs"]:
                q_failures.append(
                    f"execution {summary['executionMs']} ms > budget {spec['budgetMs']} ms"
                )
            for table in spec["requireNoSeqScanOn"]:
                if table in summary["seqScans"]:
                    q_failures.append(f"sequential scan on {table}")
            if spec["requireNoSeqScanOn"] and not summary["indexesUsed"]:
                q_failures.append("query plan did not use any index")
            for failure in q_failures:
                failures.append(f"{spec['id']}: {failure}")
            query_results.append({
                "id": spec["id"],
                "sql": spec["sql"],
                "budgetMs": spec["budgetMs"],
                "passed": not q_failures,
                "failures": q_failures,
                **summary,
            })

    report = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "database": engine.url.render_as_string(hide_password=True),
        "projectId": project_id,
        "requiredIndexes": {
            "present": sorted(set(REQUIRED_INDEXES) & existing_indexes),
            "missing": missing_indexes,
        },
        "queries": query_results,
        "passed": not failures,
        "failures": failures,
    }
    out_path = args.out.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"PostgreSQL EXPLAIN gate: {'PASS' if report['passed'] else 'FAIL'} "
          f"(project {project_id}, {len(query_results)} queries)")
    for q in query_results:
        print(
            f"  {q['id']}: {q['executionMs']} ms / {q['budgetMs']} ms "
            f"indexes={q['indexesUsed'] or 'none'} seqScans={q['seqScans'] or 'none'}"
        )
    print(f"Report: {out_path}")
    for failure in failures:
        print(f"EXPLAIN FAIL: {failure}", file=sys.stderr)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
