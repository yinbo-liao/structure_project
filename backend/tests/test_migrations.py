"""Contract tests for the Alembic migration history.

These run alembic in a subprocess so the migration resolves its own SQLite file
instead of the suite's shared in-memory database.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.main import _startup_bootstrap_enabled
from app.models import Base, create_unique_constraint_name

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _run_alembic(*args: str, sqlite_path: Path) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.pop("TESTING", None)
    env["DB_TYPE"] = "sqlite"
    env["SQLITE_PATH"] = str(sqlite_path)
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


@pytest.fixture()
def migration_db(tmp_path):
    return tmp_path / "migration.db"


def test_upgrade_head_creates_the_current_schema_and_has_no_drift(migration_db):
    upgrade = _run_alembic("upgrade", "head", sqlite_path=migration_db)
    assert upgrade.returncode == 0, upgrade.stderr

    import sqlite3

    with sqlite3.connect(migration_db) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert set(Base.metadata.tables).issubset(tables)
    assert "alembic_version" in tables

    check = _run_alembic("check", sqlite_path=migration_db)
    assert check.returncode == 0, check.stdout + check.stderr


def test_downgrade_base_removes_application_tables(migration_db):
    assert _run_alembic("upgrade", "head", sqlite_path=migration_db).returncode == 0
    downgrade = _run_alembic("downgrade", "base", sqlite_path=migration_db)
    assert downgrade.returncode == 0, downgrade.stderr

    import sqlite3

    with sqlite3.connect(migration_db) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert tables.isdisjoint(Base.metadata.tables)
    assert "alembic_version" in tables


def test_all_generated_identifiers_fit_the_postgres_limit():
    names = set()
    for table in Base.metadata.tables.values():
        names.update(c.name for c in table.constraints if c.name)
        names.update(i.name for i in table.indexes if i.name)
    too_long = sorted(n for n in names if len(n) > 63)
    assert too_long == [], f"identifiers exceed PostgreSQL's 63-char limit: {too_long}"


def test_long_constraint_names_are_truncated_deterministically():
    name = create_unique_constraint_name(
        "structure_master_joint_list",
        "project",
        "draw",
        "category",
        "page",
        "rev",
        "joint",
    )
    assert len(name) == 63
    assert name == create_unique_constraint_name(
        "structure_master_joint_list",
        "project",
        "draw",
        "category",
        "page",
        "rev",
        "joint",
    )


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, True),
        ("true", True),
        ("1", True),
        ("yes", True),
        ("false", False),
        ("0", False),
        ("off", False),
    ],
)
def test_startup_bootstrap_flag(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("RUN_STARTUP_BOOTSTRAP", raising=False)
    else:
        monkeypatch.setenv("RUN_STARTUP_BOOTSTRAP", value)
    assert _startup_bootstrap_enabled() is expected
