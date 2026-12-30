"""SQLite file databases must support concurrent request sessions."""
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import text

from app.database import SessionLocal


def _query_worker(_):
    for _ in range(10):
        session = SessionLocal()
        try:
            assert session.execute(text("SELECT 1")).scalar() == 1
        finally:
            session.close()
    return True


def test_file_sqlite_supports_concurrent_sessions():
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(_query_worker, range(8)))
    assert all(results)
