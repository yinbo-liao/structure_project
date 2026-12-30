from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool, QueuePool, StaticPool
import os
import logging
# Use the main models file
from app.models import Base

logger = logging.getLogger(__name__)

# Database URL configuration
database_url = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/project_management"
)

# Check environment for database selection
_db_type = os.getenv("DB_TYPE", "sqlite").lower()
use_sqlite = _db_type == "sqlite"
is_testing = os.getenv("TESTING", "false").lower() == "true"

if use_sqlite or is_testing:
    # SQLITE_PATH makes the location configurable for tests and deployments.
    sqlite_path = os.getenv("SQLITE_PATH", "./project_management.db").replace("\\", "/")
    DATABASE_URL = f"sqlite:///{sqlite_path}"
    logger.info("Using SQLite database for development/testing")
else:
    DATABASE_URL = database_url
    logger.info(f"Using PostgreSQL database: {DATABASE_URL.split('@')[-1] if '@' in DATABASE_URL else DATABASE_URL}")

# Create engine with proper connection pooling based on database type
if "sqlite" in DATABASE_URL:
    # StaticPool shares ONE connection between every request thread. Requests
    # run in FastAPI's threadpool, so concurrent browser calls interleaved on
    # that connection and produced "sqlite3.InterfaceError: bad parameter or
    # other API misuse", IndexError while reading rows, and spurious 404/500s.
    # A file database therefore gets NullPool (one connection per session);
    # only :memory: databases still need StaticPool.
    _sqlite_in_memory = ":memory:" in DATABASE_URL
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False, "timeout": 30},  # Needed for SQLite
        poolclass=StaticPool if _sqlite_in_memory else NullPool,
        echo=os.getenv("SQL_ECHO", "false").lower() == "true"
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        try:
            # Wait for concurrent writers instead of failing immediately.
            cursor.execute("PRAGMA busy_timeout=30000")
            if not _sqlite_in_memory:
                # WAL lets readers run while a write is in progress.
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
        except Exception as e:
            logger.warning(f"Could not set SQLite pragmas: {e}")
        finally:
            cursor.close()
else:
    # PostgreSQL connection pooling configuration
    pool_size = int(os.getenv("DB_POOL_SIZE", "20"))
    max_overflow = int(os.getenv("DB_MAX_OVERFLOW", "30"))
    pool_recycle = int(os.getenv("DB_POOL_RECYCLE", "3600"))
    pool_timeout = int(os.getenv("DB_POOL_TIMEOUT", "30"))
    
    engine = create_engine(
        DATABASE_URL,
        poolclass=QueuePool,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_recycle=pool_recycle,
        pool_timeout=pool_timeout,
        pool_pre_ping=True,
        echo=os.getenv("SQL_ECHO", "false").lower() == "true"
    )
    
    # Add PostgreSQL connection event listeners for better performance
    @event.listens_for(engine, "connect")
    def connect(dbapi_connection, connection_record):
        # Set PostgreSQL connection parameters
        cursor = dbapi_connection.cursor()
        try:
            # Optimize for read-heavy workload
            cursor.execute("SET statement_timeout = 30000")  # 30 second timeout
            cursor.execute("SET idle_in_transaction_session_timeout = 60000")  # 60 seconds
            cursor.execute("SET lock_timeout = 10000")  # 10 second lock timeout
        except Exception as e:
            logger.warning(f"Could not set PostgreSQL connection parameters: {e}")
        finally:
            cursor.close()

# Session local for dependency injection
SessionLocal = sessionmaker(
    autocommit=False, 
    autoflush=False, 
    bind=engine,
    expire_on_commit=False  # Better performance for read-heavy workloads
)

# Dependency to get database session
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Create all tables (for development/testing only - use migrations in production)
def create_tables():
    Base.metadata.create_all(bind=engine)
    logger.info("Database tables created successfully")

# Health check function
def check_database_health():
    """Check if database connection is healthy"""
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1"))
            return result.scalar() == 1
    except Exception as e:
        logger.error(f"Database health check failed: {e}")
        return False

# Get database statistics
def get_database_stats():
    """Get database connection pool statistics.

    StaticPool (used for SQLite) exposes none of the pool counters, and
    ``Pool.status`` exists on every pool even when the counters do not, so
    probe for the callables themselves instead of the ``status`` attribute.
    """
    pool = engine.pool
    required = ("checkedout", "checkedin", "size")
    if all(callable(getattr(pool, attr, None)) for attr in required):
        try:
            overflow = getattr(pool, "overflow", None)
            return {
                'checked_out': pool.checkedout(),
                'checked_in': pool.checkedin(),
                'overflow': overflow() if callable(overflow) else 0,
                'size': pool.size(),
            }
        except Exception:
            pass
    return {'status': 'pool_stats_not_available', 'pool': type(pool).__name__}
