from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
import json
import os
import logging
import re
import secrets
import time
import uuid
from datetime import datetime
from sqlalchemy import text, inspect
from sqlalchemy.exc import SQLAlchemyError
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    GC_COLLECTOR,
    Gauge,
    Histogram,
    PROCESS_COLLECTOR,
    PLATFORM_COLLECTOR,
    generate_latest,
)

from app.database import engine, SessionLocal, check_database_health, get_database_stats
from app.models import Base, User
from app.auth import (
    get_optional_current_user,
    get_password_hash,
    require_admin,
    user_role_value,
    validate_production_config,
    verify_password,
)
from app.routes import auth, users, projects, ai, ai_assistant, structure_inspections, templates, ndt_sync, jobs

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# OPS-002 HTTP metrics live in their own registry and are merged into /metrics
# alongside the per-scrape database gauges. Route labels use the FastAPI route
# template (not raw paths) to keep cardinality bounded.
HTTP_METRICS_REGISTRY = CollectorRegistry()
HTTP_REQUESTS_TOTAL = Counter(
    "mpdms_http_requests_total",
    "HTTP requests processed, by method, route template and status",
    ["method", "route", "status"],
    registry=HTTP_METRICS_REGISTRY,
)
HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "mpdms_http_request_duration_seconds",
    "HTTP request latency in seconds, by method and route template",
    ["method", "route"],
    registry=HTTP_METRICS_REGISTRY,
)

_ERROR_TRACKING_INITIALIZED = False


def init_error_tracking():
    """Optional Sentry-style error tracking hook; no-op without SENTRY_DSN/sdk."""
    global _ERROR_TRACKING_INITIALIZED
    if _ERROR_TRACKING_INITIALIZED:
        return None
    _ERROR_TRACKING_INITIALIZED = True
    dsn = (os.getenv("SENTRY_DSN") or "").strip()
    if not dsn:
        return None
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=dsn,
            environment=os.getenv("ENVIRONMENT", "development"),
            traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0")),
            send_default_pii=False,
        )
        logger.info("Error tracking initialized")
        return sentry_sdk
    except Exception as exc:
        logger.warning("SENTRY_DSN is set but error tracking is unavailable: %s", exc)
        return None


def _capture_exception(exc: Exception) -> None:
    try:
        import sentry_sdk

        if getattr(sentry_sdk, "initialized", False) or os.getenv("SENTRY_DSN"):
            sentry_sdk.capture_exception(exc)
    except Exception:
        pass

# Initialize FastAPI app
app = FastAPI(
    title="Multi-Project Data Management System",
    description="A comprehensive system for managing inspection records across multiple projects",
    version="3.0.0",
    docs_url="/docs" if os.getenv("ENVIRONMENT") != "production" else None,
    redoc_url="/redoc" if os.getenv("ENVIRONMENT") != "production" else None,
)

# Database initialization and schema validation
def initialize_database():
    """Initialize database and validate schema"""
    try:
        # Create all tables
        Base.metadata.create_all(bind=engine)
        logger.info("Database tables initialized successfully")
        
        # Validate critical tables exist
        inspector = inspect(engine)
        required_tables = ['users']  # Only need users table for login
        
        existing_tables = inspector.get_table_names()
        missing_tables = [table for table in required_tables if table not in existing_tables]
        
        if missing_tables:
            logger.warning(f"Missing tables: {missing_tables}")
            # Try to create missing tables
            Base.metadata.create_all(bind=engine)
            logger.info(f"Created missing tables: {missing_tables}")
        
        _ensure_all_table_columns()
        _migrate_welder_register_unique_key()
        _ensure_default_users()
        _ensure_unique_joint_indexes()
        _backfill_timestamps()
        
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")
        raise

def create_performance_indexes():
    """Create performance indexes for both SQLite and PostgreSQL"""
    try:
        with engine.connect() as conn:
            is_pg = engine.dialect.name == 'postgresql'
            if_not_exists = "IF NOT EXISTS" if is_pg else "IF NOT EXISTS"
            indexes = [
                f"CREATE INDEX {if_not_exists} idx_master_joint_project ON structure_master_joint_list(project_id)",
                f"CREATE INDEX {if_not_exists} idx_master_joint_draw ON structure_master_joint_list(draw_no)",
                f"CREATE INDEX {if_not_exists} idx_master_joint_category ON structure_master_joint_list(inspection_category)",
                f"CREATE INDEX {if_not_exists} idx_final_project ON structure_final_inspection(project_id)",
                f"CREATE INDEX {if_not_exists} idx_final_date ON structure_final_inspection(final_date)",
                f"CREATE INDEX {if_not_exists} idx_fitup_project ON structure_fitup_inspection(project_id)",
                f"CREATE INDEX {if_not_exists} idx_material_project ON structure_material_register(project_id)",
                f"CREATE INDEX {if_not_exists} idx_ndt_status_project ON structure_ndt_status_records(project_id)",
                f"CREATE INDEX {if_not_exists} idx_ndt_requests_project ON structure_ndt_requests(project_id)",
            ]
            if is_pg:
                indexes.extend([
                    "CREATE INDEX IF NOT EXISTS idx_structure_master_joint_project_draw ON structure_master_joint_list(project_id, draw_no)",
                    "CREATE INDEX IF NOT EXISTS idx_structure_final_project_date ON structure_final_inspection(project_id, final_date)",
                    "CREATE INDEX IF NOT EXISTS idx_structure_final_result ON structure_final_inspection(final_result)",
                    "CREATE INDEX IF NOT EXISTS idx_structure_ndt_status_project_method ON structure_ndt_status_records(project_id, ndt_type)",
                ])
            for index_sql in indexes:
                try:
                    conn.execute(text(index_sql))
                    conn.commit()
                except Exception as e:
                    logger.warning(f"Could not create index: {e}")
                    if is_pg:
                        conn.rollback()
    except Exception as e:
        logger.error(f"Failed to create performance indexes: {e}")



# Column migration registry: table_name -> [(column_name, column_type), ...]
COLUMN_MIGRATIONS = {
    "projects": [
        ("builder_name", "VARCHAR(255)"),
        ("builder_logo", "TEXT"),
        ("client_name", "VARCHAR(255)"),
        ("client_logo", "TEXT"),
        ("project_class", "VARCHAR(100)"),
    ],
    "users": [
        ("last_login", "DATETIME"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("failed_login_attempts", "INTEGER DEFAULT 0"),
        ("locked_until", "DATETIME"),
        ("token_version", "INTEGER DEFAULT 0"),
    ],
    "structure_master_joint_list": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("fit_up_report_no", "VARCHAR(50)"),
        ("final_report_no", "VARCHAR(50)"),
        ("thickness", "VARCHAR(20)"),
    ],
    "structure_material_register": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("project_id", "INTEGER"),
        ("block_no", "VARCHAR(50)"),
        ("structure_spec", "VARCHAR(50)"),
        ("structure_category", "VARCHAR(50)"),
        ("drawing_no", "VARCHAR(50)"),
        ("drawing_rev", "VARCHAR(20)"),
        ("width", "VARCHAR(20)"),
        ("length", "VARCHAR(20)"),
    ],
    "structure_fitup_inspection": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("project_id", "INTEGER"),
        ("updated_by", "VARCHAR(100)"),
    ],
    "pipe_final_inspection": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("project_id", "INTEGER"),
    ],
    "structure_final_inspection": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("project_id", "INTEGER"),
    ],
    "wps_register": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ],
    "welder_register": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("project_id", "INTEGER"),
    ],
    "pipe_material_register": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("project_id", "INTEGER"),
    ],
    "pipe_ndt_requests": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("project_id", "INTEGER"),
    ],
    "structure_ndt_requests": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("project_id", "INTEGER"),
    ],
    "pipe_ndt_status_records": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("project_id", "INTEGER"),
        ("joint_no", "VARCHAR(50)"),
    ],
    "structure_ndt_status_records": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("project_id", "INTEGER"),
        ("joint_no", "VARCHAR(50)"),
    ],
    "ndt_requirements": [
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("project_id", "INTEGER"),
    ],
}

def _ensure_all_table_columns():
    """Ensure required columns exist on all tables for SQLite"""
    if engine.dialect.name != 'sqlite':
        return
    for table_name, columns in COLUMN_MIGRATIONS.items():
        try:
            with engine.connect() as conn:
                existing = {r[1] for r in conn.exec_driver_sql(f"PRAGMA table_info({table_name})").fetchall()}
                for col_name, col_type in columns:
                    if col_name not in existing:
                        try:
                            conn.exec_driver_sql(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}")
                            logger.info(f"Added column {col_name} to {table_name}")
                        except Exception as e:
                            logger.warning(f"Could not add {col_name} to {table_name}: {e}")
        except Exception as e:
            logger.error(f"Column migration failed for {table_name}: {e}")

def _migrate_welder_register_unique_key():
    """Rebuild welder_register with a composite unique key.

    Older databases were created with UNIQUE(project_id, welder_no), which blocks a
    welder from having rows for different processes/positions. The register is now
    keyed on (welder_no, weld_process, qualified_position) per project. SQLite cannot
    drop an inline table constraint, so the table is rebuilt in place.
    """
    if engine.dialect.name != 'sqlite':
        return
    try:
        with engine.connect() as conn:
            has_old_key = False
            for row in conn.exec_driver_sql("PRAGMA index_list('welder_register')").fetchall():
                if not row[2]:  # not a unique index
                    continue
                cols = [r[2] for r in conn.exec_driver_sql(f"PRAGMA index_info('{row[1]}')").fetchall()]
                if cols == ['project_id', 'welder_no']:
                    has_old_key = True
                    break
        if not has_old_key:
            return

        with engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE welder_register RENAME TO welder_register_old")
            conn.exec_driver_sql("""
                CREATE TABLE welder_register (
                    id INTEGER NOT NULL,
                    welder_no VARCHAR(50) NOT NULL,
                    welder_name VARCHAR(100),
                    qualification VARCHAR(100),
                    qualified_material VARCHAR(50),
                    thickness_range VARCHAR(50),
                    weld_process VARCHAR(50) NOT NULL DEFAULT '',
                    qualified_position VARCHAR(20) NOT NULL DEFAULT '',
                    validity VARCHAR(100),
                    status VARCHAR(20),
                    created_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL,
                    updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
                    project_id INTEGER NOT NULL,
                    PRIMARY KEY (id),
                    CONSTRAINT uq_welder_register_project_welder_no_weld_process_qualified_position
                        UNIQUE (project_id, welder_no, weld_process, qualified_position),
                    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE
                )
            """)
            conn.exec_driver_sql("""
                INSERT OR IGNORE INTO welder_register
                    (id, welder_no, welder_name, qualification, qualified_material,
                     thickness_range, weld_process, qualified_position, validity, status,
                     created_at, updated_at, project_id)
                SELECT id, welder_no, welder_name, qualification, qualified_material,
                       thickness_range, COALESCE(weld_process, ''), COALESCE(qualified_position, ''),
                       validity, status, created_at, updated_at, project_id
                FROM welder_register_old
            """)
            conn.exec_driver_sql("DROP TABLE welder_register_old")
            for stmt in (
                "CREATE INDEX ix_welder_register_id ON welder_register(id)",
                "CREATE INDEX ix_welder_register_project_id ON welder_register(project_id)",
                "CREATE INDEX idx_welder_register_welder_no ON welder_register(welder_no)",
                "CREATE INDEX idx_welder_register_status ON welder_register(status)",
                "CREATE INDEX idx_welder_register_validity ON welder_register(validity)",
            ):
                conn.exec_driver_sql(stmt)
        logger.info(
            "Migrated welder_register unique key to "
            "(project_id, welder_no, weld_process, qualified_position)"
        )
    except Exception as e:
        logger.error(f"welder_register unique-key migration failed: {e}")
        raise


def _ensure_default_users():
    """Ensure default users exist for development login"""
    try:
        default_password = os.getenv("DEFAULT_ADMIN_PASSWORD", "")
        if not default_password:
            logger.warning("DEFAULT_ADMIN_PASSWORD not set, skipping default user creation")
            return
        with SessionLocal() as db:
            users = {
                "admin@mpdms.com": {"role": "admin", "password": default_password},
            }
            for email, info in users.items():
                u = db.query(User).filter(User.email == email).first()
                if not u:
                    u = User(
                        email=email,
                        full_name=email.split("@")[0].title(),
                        role=info["role"],
                        hashed_password=get_password_hash(info["password"]),
                        is_active=True,
                        password_change_required=True,
                    )
                    db.add(u)
                elif verify_password(info["password"], u.hashed_password):
                    # Still using the seed password: force a change on next login.
                    if not u.password_change_required:
                        u.password_change_required = True
            db.commit()
    except Exception as e:
        logger.warning(f"Could not ensure default users: {e}")

def _ensure_unique_joint_indexes():
    """Ensure unique joint composite indexes exist for SQLite"""
    try:
        if engine.dialect.name != 'sqlite':
            return
        with engine.connect() as conn:
            stmts = [
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_pipe_fitup_joint ON pipe_fitup_inspection(project_id, system_no, line_no, spool_no, joint_no)",
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_pipe_final_joint ON pipe_final_inspection(project_id, system_no, line_no, spool_no, joint_no)"
            ]
            for sql in stmts:
                try:
                    conn.exec_driver_sql(sql)
                    conn.commit()
                except Exception as e:
                    logger.warning(f"Could not create unique index: {e}")
    except Exception as e:
        logger.error(f"Unique joint index creation failed: {e}")

def _backfill_timestamps():
    """Backfill missing created_at timestamps where NULL"""
    try:
        if engine.dialect.name != 'sqlite':
            return
        tables = [
            'structure_master_joint_list',
             'structure_material_register',
             'structure_fitup_inspection',
             'structure_final_inspection',
            'structure_ndt_requests',
            'structure_ndt_status_records',
            'wps_register', 'ndt_tests'
        ]
        with engine.connect() as conn:
            for table in tables:
                try:
                    conn.exec_driver_sql(f"UPDATE {table} SET created_at = CURRENT_TIMESTAMP WHERE created_at IS NULL")
                    conn.commit()
                except Exception as e:
                    logger.warning(f"Could not backfill timestamps for {table}: {e}")
    except Exception as e:
        logger.error(f"Timestamp backfill failed: {e}")
def _startup_bootstrap_enabled() -> bool:
    """Whether startup may mutate the schema.

    Local dev keeps the historical behaviour (create_all + SQLite ALTERs). In
    production set RUN_STARTUP_BOOTSTRAP=false and run `alembic upgrade head`
    before starting the app; then startup only seeds data.
    """
    value = os.getenv("RUN_STARTUP_BOOTSTRAP")
    if value is None:
        return True
    return value.strip().lower() in {"1", "true", "yes", "on"}


# Initialize database on startup
@app.on_event("startup")
async def startup_event():
    """Initialize application on startup"""
    logger.info("Starting Multi-Project Data Management System...")
    init_error_tracking()
    validate_production_config()
    if _startup_bootstrap_enabled():
        initialize_database()
        create_performance_indexes()
    else:
        logger.info("Schema bootstrap disabled (RUN_STARTUP_BOOTSTRAP=false); using Alembic migrations")
        _ensure_default_users()
    logger.info("Application startup completed successfully")


@app.on_event("shutdown")
async def shutdown_event():
    """Release pooled database connections cleanly on process shutdown."""
    logger.info("Shutting down; disposing database engine")
    try:
        engine.dispose()
    except Exception as exc:  # pragma: no cover - defensive shutdown path
        logger.warning("Database engine dispose failed during shutdown: %s", exc)

# CORS middleware - restrict origins in production
origins_env = os.getenv("ALLOW_ORIGINS")
_environment = os.getenv("ENVIRONMENT", "development")
allow_origins = [
    "http://localhost:3000",
    "http://localhost:3001",
    "http://localhost:5000",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:3001",
    "http://127.0.0.1:5000",
]
if origins_env:
    try:
        allow_origins = [o.strip() for o in origins_env.split(",") if o.strip()]
    except Exception:
        pass

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-CSRF-Token"],
    expose_headers=["X-Request-ID"],
)

# Trusted host middleware for security
hosts_env = os.getenv("ALLOWED_HOSTS")
allowed_hosts = hosts_env.split(",") if hosts_env else ["localhost", "127.0.0.1"]
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=allowed_hosts
)


_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    """Propagate a safe request id and log one structured request line."""
    supplied = request.headers.get("X-Request-ID", "")
    request_id = supplied if _REQUEST_ID_RE.match(supplied) else uuid.uuid4().hex[:16]
    request.state.request_id = request_id
    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.url.path.startswith("/api/v1"):
        # Project summary caching is invalidated on every write so read-heavy
        # dashboards stay fast without serving stale totals.
        try:
            from app.services.project_summary_service import invalidate_summary_cache

            invalidate_summary_cache()
        except Exception:
            pass
    duration_seconds = time.perf_counter() - started
    route = request.scope.get("route")
    route_template = getattr(route, "path", None) or "unmatched"
    if (
        request.url.path.startswith("/api/v1")
        and route_template != "unmatched"
        and not route_template.startswith("/api/v1")
    ):
        route_template = "/api/v1" + route_template
    try:
        HTTP_REQUESTS_TOTAL.labels(
            method=request.method,
            route=route_template,
            status=str(response.status_code),
        ).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(
            method=request.method,
            route=route_template,
        ).observe(duration_seconds)
    except Exception:
        pass
    if request.url.path not in {"/health", "/health/live", "/health/ready"}:
        log_payload = {
            "event": "request",
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "route": route_template,
            "status": response.status_code,
            "duration_ms": round(duration_seconds * 1000, 2),
        }
        user_id = getattr(request.state, "user_id", None)
        if user_id is not None:
            log_payload["user_id"] = user_id
        logger.info(json.dumps(log_payload, separators=(",", ":"), default=str))
    return response


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Apply baseline browser security headers to every response."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
    )
    if request.url.scheme == "https" or os.getenv("ENABLE_HSTS", "false").lower() == "true":
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response

# Include routers
app.include_router(auth.router, prefix="/api/v1", tags=["Authentication"])
app.include_router(users.router, prefix="/api/v1", tags=["Users"])
app.include_router(projects.router, prefix="/api/v1", tags=["Projects"])
app.include_router(structure_inspections.router, prefix="/api/v1", tags=["Structure Inspections"])
app.include_router(templates.router, prefix="/api/v1/templates", tags=["Templates"])
app.include_router(ai.router, prefix="/api/v1", tags=["AI Services"])
app.include_router(ai_assistant.router, prefix="/api/v1", tags=["AI Assistant"])
app.include_router(ndt_sync.router, prefix="/api/v1", tags=["NDT Sync"])
app.include_router(jobs.router, prefix="/api/v1", tags=["Background Jobs"])

# Health check and monitoring endpoints
@app.get("/")
async def root():
    return {
        "message": "Multi-Project Data Management System API",
        "version": "3.0.0",
        "docs": "/docs",
        "database": engine.dialect.name,
        "timestamp": datetime.utcnow().isoformat()
    }

@app.get("/health")
async def health_check():
    """Comprehensive health check endpoint"""
    health_status = {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
        "services": {}
    }
    
    # Database health check
    try:
        db_healthy = check_database_health()
        health_status["services"]["database"] = {
            "status": "healthy" if db_healthy else "unhealthy",
            "type": engine.dialect.name
        }
        
        if db_healthy:
            # Get database statistics
            db_stats = get_database_stats()
            health_status["services"]["database"]["stats"] = db_stats
    except Exception as e:
        health_status["services"]["database"] = {
            "status": "error",
            "error": str(e)
        }
        health_status["status"] = "degraded"
    
    # Check if all critical services are healthy
    unhealthy_services = [
        service for service, status in health_status["services"].items() 
        if status.get("status") not in ["healthy", "ok"]
    ]
    
    if unhealthy_services:
        health_status["status"] = "degraded"
        health_status["unhealthy_services"] = unhealthy_services
    
    return health_status


@app.get("/health/live")
async def health_live():
    """Liveness probe: the process is up and serving requests (no dependency I/O)."""
    return {
        "status": "alive",
        "timestamp": datetime.utcnow().isoformat(),
    }


@app.get("/health/ready")
async def health_ready():
    """Readiness probe: critical dependencies (database) are usable."""
    try:
        db_healthy = bool(check_database_health())
    except Exception:
        db_healthy = False
    payload = {
        "status": "ready" if db_healthy else "not_ready",
        "timestamp": datetime.utcnow().isoformat(),
        "services": {
            "database": {
                "status": "healthy" if db_healthy else "unhealthy",
                "type": engine.dialect.name,
            },
            "ai_configured": bool(
                os.getenv("DEEPSEEK_API_KEY") or os.getenv("AI_API_KEY")
            ),
        },
    }
    return JSONResponse(status_code=200 if db_healthy else 503, content=payload)

def build_prometheus_metrics() -> bytes:
    """Render the application metrics in Prometheus text exposition format.

    A fresh registry per scrape keeps the endpoint independent of any global
    collector state (and of the legacy JSON payload it replaces).
    """
    registry = CollectorRegistry()
    for collector in (PROCESS_COLLECTOR, PLATFORM_COLLECTOR, GC_COLLECTOR):
        try:
            registry.register(collector)
        except ValueError:
            pass

    database_up = Gauge(
        "mpdms_database_up",
        "1 when the database responds to a health probe, else 0",
        registry=registry,
    )
    users_total = Gauge(
        "mpdms_users_total",
        "Number of user accounts",
        registry=registry,
    )
    pool_gauges = {
        name: Gauge(
            f"mpdms_database_pool_{name}",
            f"SQLAlchemy connection pool {name.replace('_', ' ')}",
            registry=registry,
        )
        for name in ("checked_out", "checked_in", "overflow", "size")
    }

    healthy = check_database_health()
    database_up.set(1 if healthy else 0)

    counts: dict[str, int | None] = {"users": None}
    if healthy:
        with engine.connect() as conn:
            for table in counts:
                try:
                    counts[table] = conn.execute(
                        text(f"SELECT COUNT(*) FROM {table}")
                    ).scalar()
                except Exception:
                    counts[table] = None
    if counts["users"] is not None:
        users_total.set(counts["users"])

    stats = get_database_stats()
    for name, gauge in pool_gauges.items():
        if name in stats:
            gauge.set(stats[name])

    try:
        app_metrics = generate_latest(registry)
        http_metrics = generate_latest(HTTP_METRICS_REGISTRY)
        return app_metrics + http_metrics
    except Exception:  # platform collectors are best-effort
        return generate_latest(HTTP_METRICS_REGISTRY)


@app.get("/metrics", response_class=Response, include_in_schema=False)
def metrics(
    request: Request,
    current_user: User = Depends(get_optional_current_user),
):
    """Prometheus metrics.

    Access is either a dedicated scraper token (``METRICS_TOKEN``) or an
    authenticated admin JWT — metrics are never anonymous. The token form keeps
    Prometheus from needing a user account.
    """
    service_token = os.getenv("METRICS_TOKEN")
    if service_token:
        supplied = request.headers.get("authorization", "")
        if not secrets.compare_digest(supplied, f"Bearer {service_token}"):
            raise HTTPException(
                status_code=401,
                detail="A valid metrics token is required",
                headers={"WWW-Authenticate": "Bearer"},
            )
    elif current_user is None or user_role_value(current_user) != "admin":
        raise HTTPException(
            status_code=401,
            detail="Authentication required to read metrics",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = build_prometheus_metrics()
    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Metrics collection failed: {str(e)}"
        )
    return Response(content=payload, media_type=CONTENT_TYPE_LATEST)

@app.get("/database/info")
async def database_info(current_user: User = Depends(require_admin)):
    """Get database information and schema details (admin only)."""
    try:
        with engine.connect() as conn:
            # Get database version
            if engine.dialect.name == 'postgresql':
                version_result = conn.execute(text("SELECT version()"))
                version = version_result.scalar()
            else:
                version = f"{engine.dialect.name} (development)"
            
            # Get table information
            inspector = inspect(engine)
            tables = inspector.get_table_names()
            
            table_info = {}
            for table in tables[:10]:  # Limit to first 10 tables for performance
                try:
                    columns = inspector.get_columns(table)
                    table_info[table] = {
                        "columns": len(columns),
                        "sample_columns": [col['name'] for col in columns[:3]]
                    }
                except Exception:
                    table_info[table] = {"error": "Could not inspect table"}
            
            return {
                "database_type": engine.dialect.name,
                "version": version,
                "table_count": len(tables),
                "tables": table_info,
                "connection_pool": get_database_stats()
            }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database info failed: {str(e)}")

# Error handling middleware
@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_exception_handler(request, exc):
    """Handle SQLAlchemy database errors"""
    request_id = getattr(request.state, "request_id", None)
    logger.error(json.dumps({
        "event": "database_error",
        "request_id": request_id,
        "path": request.url.path,
        "error_type": type(exc).__name__,
    }, separators=(",", ":")))
    _capture_exception(exc)
    
    # Check for specific types of database errors
    error_detail = "Database error occurred"
    status_code = 500
    
    # Import SQLAlchemy error types
    from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError
    
    if isinstance(exc, IntegrityError):
        # Constraint violations (unique, foreign key, not null)
        error_detail = "Database constraint violation"
        status_code = 400  # Bad request - client sent invalid data
        
        # Try to extract more specific information
        error_str = str(exc).lower()
        if "unique" in error_str or "duplicate" in error_str:
            error_detail = "Duplicate record violation - a record with these values already exists"
        elif "foreign key" in error_str:
            error_detail = "Foreign key violation - referenced record does not exist"
        elif "not null" in error_str:
            error_detail = "Required field cannot be null"
            
    elif isinstance(exc, OperationalError):
        error_detail = "Database operational error - connection or query execution failed"
    elif isinstance(exc, ProgrammingError):
        error_detail = "Database programming error - SQL syntax or schema issue"
    
    return JSONResponse(
        status_code=status_code,
        content={
            "detail": error_detail,
            "error": "Database error",
            "request_id": getattr(request.state, "request_id", None),
            "timestamp": datetime.utcnow().isoformat()
        }
    )

@app.exception_handler(Exception)
async def general_exception_handler(request, exc):
    """Handle general exceptions"""
    request_id = getattr(request.state, "request_id", None)
    logger.error(json.dumps({
        "event": "unhandled_error",
        "request_id": request_id,
        "path": request.url.path,
        "error_type": type(exc).__name__,
    }, separators=(",", ":")))
    _capture_exception(exc)
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error",
            "error": "Internal error",
            "request_id": getattr(request.state, "request_id", None),
            "timestamp": datetime.utcnow().isoformat()
        }
    )

if __name__ == "__main__":
    import uvicorn
    
    # Production configuration
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    reload = os.getenv("ENVIRONMENT") == "development"
    
    uvicorn.run(
        app, 
        host=host, 
        port=port, 
        reload=reload,
        log_level="info",
        access_log=True
    )
