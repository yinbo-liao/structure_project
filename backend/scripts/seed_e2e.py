"""Seed a disposable local/CI database for Playwright, performance and EXPLAIN runs.

Safety: SQLite by default. PostgreSQL is accepted only with the explicit
``--allow-postgres-test`` flag, a local/service host and a test/e2e/perf/ci
database name. Refuses ENVIRONMENT=production and production-like paths/URLs.
Intended for CI and local test stacks, never for real data. Re-running is
idempotent for accounts/project/bulk rows; base records are only added when the
project has no master joints yet.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

DANGEROUS_PATH = re.compile(r"(^|[\\/_.-])(prod|production|live)([\\/_.-]|$)", re.I)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed disposable E2E/perf SQLite data")
    parser.add_argument("--sqlite", type=Path, help="SQLite file path (sets SQLITE_PATH before app import)")
    parser.add_argument("--email", default="e2e@example.test")
    parser.add_argument("--password", default="E2E-Pass-2026!")
    parser.add_argument("--visitor-email", default="e2e-visitor@example.test")
    parser.add_argument("--visitor-password", default="E2E-Visitor-Pass-2026!")
    parser.add_argument("--project-name", default="E2E Structure Project")
    parser.add_argument("--project-code", default="E2E-STRUCT")
    parser.add_argument("--bulk", type=int, default=0, help="extra materials/joints for perf smoke")
    parser.add_argument(
        "--allow-postgres-test",
        action="store_true",
        help="allow seeding a local/test PostgreSQL DATABASE_URL (never production)",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    environment = os.getenv("ENVIRONMENT", "development").strip().lower()
    if environment == "production":
        print("REFUSED: seed_e2e must not run with ENVIRONMENT=production", file=sys.stderr)
        return 2

    db_path: Path | None = None
    db_label = "sqlite"
    if args.sqlite is not None:
        db_path = args.sqlite.expanduser().resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        os.environ["SQLITE_PATH"] = str(db_path)
        os.environ["DB_TYPE"] = "sqlite"
    else:
        requested_db = os.getenv("DB_TYPE", "sqlite").strip().lower() or "sqlite"
        if requested_db == "sqlite":
            db_path = Path(os.getenv("SQLITE_PATH", str(BACKEND_ROOT / "e2e-data" / "e2e.db"))).resolve()
            db_path.parent.mkdir(parents=True, exist_ok=True)
            os.environ.setdefault("SQLITE_PATH", str(db_path))
            os.environ["DB_TYPE"] = "sqlite"
        else:
            database_url = os.getenv("DATABASE_URL", "")
            if not args.allow_postgres_test:
                print(
                    "REFUSED: PostgreSQL seeding requires --allow-postgres-test "
                    "(use a disposable local/test database)",
                    file=sys.stderr,
                )
                return 2
            if (
                not database_url
                or DANGEROUS_PATH.search(database_url)
                or not re.search(r"(test|e2e|perf|ci)", database_url, re.I)
                or not re.search(r"@(localhost|127\.0\.0\.1|db|postgres)[:/]", database_url, re.I)
            ):
                print(
                    "REFUSED: DATABASE_URL must point to a local/test database whose "
                    "name contains test/e2e/perf/ci",
                    file=sys.stderr,
                )
                return 2
            db_label = "postgresql"

    if db_path is not None and DANGEROUS_PATH.search(str(db_path)):
        print(f"REFUSED: database path looks production-like: {db_path}", file=sys.stderr)
        return 2
    os.environ.setdefault("SECRET_KEY", "e2e-seed-not-a-secret")
    os.environ.setdefault("DEFAULT_ADMIN_PASSWORD", "E2E-Admin-Seed-Pass-42!")
    os.environ.setdefault("DEEPSEEK_API_KEY", "")
    os.environ.setdefault("AI_API_KEY", "")

    from app.auth import get_password_hash
    from app.database import Base, SessionLocal, engine
    from app.models import (
        NDTTypes,
        Project,
        StructureFinalInspection,
        StructureFitUpInspection,
        StructureMasterJointList,
        StructureMaterialRegister,
        StructureNDTRequest,
        StructureNDTStatusRecord,
        User,
        UserRole,
        WelderRegister,
        WPSRegister,
        user_projects,
    )

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        def ensure_user(email: str, password: str, full_name: str, role: UserRole) -> User:
            existing = db.query(User).filter(User.email == email).first()
            if existing is None:
                existing = User(
                    email=email,
                    hashed_password=get_password_hash(password),
                    full_name=full_name,
                    role=role,
                    is_active=True,
                    password_change_required=False,
                )
                db.add(existing)
                db.flush()
            else:
                existing.hashed_password = get_password_hash(password)
                existing.full_name = full_name
                existing.role = role
                existing.is_active = True
                existing.password_change_required = False
                db.add(existing)
            return existing

        def ensure_membership(target_user: User, target_project: Project) -> None:
            link = db.execute(
                user_projects.select().where(
                    user_projects.c.user_id == target_user.id,
                    user_projects.c.project_id == target_project.id,
                )
            ).first()
            if link is None:
                db.execute(
                    user_projects.insert().values(
                        user_id=target_user.id, project_id=target_project.id
                    )
                )

        user = ensure_user(args.email, args.password, "E2E User", UserRole.ADMIN)
        visitor = ensure_user(
            args.visitor_email, args.visitor_password, "E2E Visitor", UserRole.VISITOR
        )

        project = db.query(Project).filter(Project.code == args.project_code).first()
        if project is None:
            project = Project(
                name=args.project_name,
                code=args.project_code,
                description="Disposable E2E/performance project",
                project_type="structure",
                owner_id=user.id,
            )
            db.add(project)
            db.flush()
        else:
            project.name = args.project_name
            project.project_type = "structure"
            project.owner_id = user.id
            db.add(project)

        ensure_membership(user, project)
        ensure_membership(visitor, project)

        existing_joints = db.query(StructureMasterJointList).filter(
            StructureMasterJointList.project_id == project.id
        ).count()
        if existing_joints == 0:
            db.add_all([
                WPSRegister(project_id=project.id, wps_no="WPS-100", process="GTAW", status="active"),
                WelderRegister(project_id=project.id, welder_no="W-100", weld_process="GTAW", status="active"),
            ])
            material = StructureMaterialRegister(
                project_id=project.id,
                piece_mark_no="PM-001",
                material_type="Plate",
                grade="S355",
                thickness="12",
                heat_no="H-001",
                material_report_no="MR-001",
                inspection_status="accepted",
            )
            master = StructureMasterJointList(
                project_id=project.id,
                joint_no="J-101",
                draw_no="D-001",
                structure_category="COL",
                page_no="1",
                drawing_rev="A",
                block_no="B-1",
            )
            db.add_all([material, master])
            db.flush()
            fitup = StructureFitUpInspection(
                project_id=project.id,
                master_joint_id=master.id,
                joint_no="J-101",
                draw_no="D-001",
                structure_category="COL",
                page_no="1",
                drawing_rev="A",
                block_no="B-1",
                part1_piece_mark_no="PM-001",
                fit_up_report_no="FIT-001",
                fit_up_result="accepted",
            )
            db.add(fitup)
            db.flush()
            final = StructureFinalInspection(
                project_id=project.id,
                fitup_id=fitup.id,
                joint_no="J-101",
                draw_no="D-001",
                structure_category="COL",
                page_no="1",
                block_no="B-1",
                final_report_no="FIN-001",
                final_result="accepted",
                wps_no="WPS-1O0",
                welder_no="W-999",
            )
            db.add(final)
            db.flush()
            db.add_all([
                StructureNDTRequest(
                    project_id=project.id,
                    final_id=final.id,
                    joint_no="J-101",
                    draw_no="D-001",
                    structure_category="COL",
                    page_no="1",
                    drawing_rev="A",
                    block_no="B-1",
                    ndt_type=NDTTypes.RT,
                    ndt_report_no="RT-REPORT-0001",
                    status="pending",
                    welder_no="W-100",
                ),
                StructureNDTStatusRecord(
                    project_id=project.id,
                    final_id=final.id,
                    joint_no="J-101",
                    draw_no="D-001",
                    structure_category="COL",
                    page_no="1",
                    drawing_rev="A",
                    block_no="B-1",
                    ndt_type="RT",
                    ndt_report_no="RT-REPORT-0001",
                    ndt_result="accepted",
                    welder_no="W-100",
                ),
            ])

        bulk = max(0, args.bulk)
        if bulk:
            existing_marks = {
                row[0]
                for row in db.query(StructureMaterialRegister.piece_mark_no).filter(
                    StructureMaterialRegister.project_id == project.id,
                    StructureMaterialRegister.piece_mark_no.like("BULK-PM-%"),
                )
            }
            missing_materials = [
                StructureMaterialRegister(
                    project_id=project.id,
                    piece_mark_no=f"BULK-PM-{i:04d}",
                    material_type="Plate",
                    grade="S355",
                    thickness="12",
                    heat_no=f"H-{i:04d}",
                    inspection_status="accepted",
                )
                for i in range(1, bulk + 1)
                if f"BULK-PM-{i:04d}" not in existing_marks
            ]
            if missing_materials:
                db.add_all(missing_materials)
            existing_joints_bulk = {
                row[0]
                for row in db.query(StructureMasterJointList.joint_no).filter(
                    StructureMasterJointList.project_id == project.id,
                    StructureMasterJointList.joint_no.like("BULK-J-%"),
                )
            }
            missing_joints = [
                StructureMasterJointList(
                    project_id=project.id,
                    joint_no=f"BULK-J-{i:04d}",
                    draw_no=f"BULK-D-{i:04d}",
                    structure_category="COL",
                    page_no="1",
                    drawing_rev="A",
                    block_no=f"B-{i:04d}",
                )
                for i in range(1, bulk + 1)
                if f"BULK-J-{i:04d}" not in existing_joints_bulk
            ]
            if missing_joints:
                db.add_all(missing_joints)

        db.commit()
        project_id = project.id
        project_code = project.code
        project_name = project.name
        counts = {
            "users": db.query(User).count(),
            "projects": db.query(Project).count(),
            "master_joints": db.query(StructureMasterJointList).filter(StructureMasterJointList.project_id == project_id).count(),
            "materials": db.query(StructureMaterialRegister).filter(StructureMaterialRegister.project_id == project_id).count(),
        }
    finally:
        db.close()

    print(json.dumps({
        "seeded": True,
        "dbType": db_label,
        "sqlite": str(db_path) if db_path is not None else None,
        "email": args.email,
        "visitorEmail": args.visitor_email,
        "project_id": project_id,
        "project_code": project_code,
        "project_name": project_name,
        "counts": counts,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
