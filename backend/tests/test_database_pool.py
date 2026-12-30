"""SQLite connections must not be shared across request threads.

StaticPool hands every request the same SQLite connection, which made
concurrent browser requests fail with "sqlite3.InterfaceError" and return
spurious 404/500 responses. File-backed SQLite uses NullPool instead.
"""
from sqlalchemy.pool import NullPool

from app.database import engine


def test_file_sqlite_uses_null_pool():
    assert engine.url.get_backend_name() == "sqlite"
    assert ":memory:" not in str(engine.url)
    assert isinstance(engine.pool, NullPool)
