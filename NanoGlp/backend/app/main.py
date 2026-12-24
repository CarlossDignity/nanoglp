# Developer & Designer: Vioniqa
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect

from app.config import settings
from app.database import engine, Base, SessionLocal
import app.models
from app.seed import seed_personnel
from app.services.templates import ensure_default_calibrations
from app.api.v1.api import api_router
from app.api.v1.planning import router as planning_router
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import health as health_endpoints
from app.api.v1.endpoints import samples as samples_endpoints
from app.api.v1.endpoints import users as users_endpoints
from app.services.sample_service import seed_sample_tracking

FRONTEND_DIST_DIR = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"


def _ensure_sqlite_columns(connection, inspector) -> None:
    preparer = connection.dialect.identifier_preparer
    for table in Base.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            continue
        existing_columns = {column["name"] for column in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing_columns:
                continue
            table_name = preparer.quote(table.name)
            column_name = preparer.quote(column.name)
            column_type = column.type.compile(dialect=connection.dialect)
            connection.exec_driver_sql(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}")


def _initialize_database() -> None:
    sqlite = engine.dialect.name == "sqlite"
    production = settings.is_production
    if sqlite and production:
        database = engine.url.database
        if not database or not Path(database).is_file() or not Path(database).stat().st_size:
            raise RuntimeError(
                "Canlı SQLite veritabanı bulunamadı veya boş. Mevcut DATABASE_URL ve Docker disk bağını kontrol edin."
            )

    with engine.begin() as connection:
        if sqlite:
            # SQLite'ın varsayılan sürücüsü DDL için kendiliğinden transaction başlatmayabilir.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        inspector = inspect(connection)
        existing_tables = set(inspector.get_table_names())
        if production and not {"users", "sample_records"}.issubset(existing_tables):
            raise RuntimeError(
                "Veritabanında mevcut NanoGLP kullanıcı ve numune tabloları bulunamadı."
            )
        migrate_request_codes = sqlite and "sample_records" in existing_tables and not any(
            column["name"] == "needs_official_code" for column in inspector.get_columns("sample_records")
        )
        if sqlite:
            _ensure_sqlite_columns(connection, inspector)
        Base.metadata.create_all(bind=connection)
        if sqlite:
            connection.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_sample_requested_test "
                "ON sample_records (parent_sample_id, requested_test_key)"
            )
            connection.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_sample_official_study_code "
                "ON sample_records (official_study_code)"
            )
            connection.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_sample_intake_request_code "
                "ON sample_records (intake_request_code)"
            )
            for idx_sql in (
                "CREATE INDEX IF NOT EXISTS ix_audit_logs_timestamp ON audit_logs (timestamp)",
                "CREATE INDEX IF NOT EXISTS ix_audit_logs_study_code ON audit_logs (study_code)",
                "CREATE INDEX IF NOT EXISTS ix_audit_logs_request_code ON audit_logs (request_code)",
                "CREATE INDEX IF NOT EXISTS ix_audit_logs_user_id ON audit_logs (user_id)",
                "CREATE INDEX IF NOT EXISTS ix_audit_logs_category ON audit_logs (category)",
                "CREATE INDEX IF NOT EXISTS ix_audit_logs_module ON audit_logs (module)",
                "CREATE INDEX IF NOT EXISTS ix_sample_records_quote_id ON sample_records (quote_id)",
                "CREATE INDEX IF NOT EXISTS ix_quotes_quote_no ON quotes (quote_no)",
                "CREATE INDEX IF NOT EXISTS ix_users_manager_id ON users (manager_id)",
            ):
                connection.exec_driver_sql(idx_sql)
            if migrate_request_codes:
                connection.exec_driver_sql(
                    "UPDATE sample_records SET needs_official_code = 1 "
                    "WHERE needs_official_code IS NULL "
                    "AND COALESCE(UPPER(stored_status), 'EXPECTED') IN ('EXPECTED', 'PLANNED') "
                    "AND planned_start IS NULL AND planned_end IS NULL "
                    "AND experiment_start_date IS NULL AND experiment_end_date IS NULL "
                    "AND draft_report_date IS NULL AND final_report_date IS NULL "
                    "AND CASE WHEN json_valid(workflow) THEN "
                    "NOT (COALESCE(json_extract(workflow, '$._legacy_archive'), 0) "
                    "OR COALESCE(json_extract(workflow, '$._legacy_ongoing'), 0)) ELSE workflow IS NULL END "
                    "AND NOT EXISTS (SELECT 1 FROM studies WHERE studies.study_code = sample_records.study_code)"
                )
        from sqlalchemy.orm import Session
        from app.models.role_permission import (
            apply_lab_rev02_role_update,
            apply_planning_role_update,
            apply_sales_ops_role_update,
            clear_temporary_emine_eda_overrides,
        )
        from app.services.sample_access import upgrade_plan_signature_progress
        from app.services.audit_trail import backfill_audit_log_metadata

        with Session(bind=connection) as db:
            apply_planning_role_update(db)
            apply_sales_ops_role_update(db)
            apply_lab_rev02_role_update(db)
            clear_temporary_emine_eda_overrides(db)
            upgrade_plan_signature_progress(db)
            backfill_audit_log_metadata(db)
            db.commit()

    if not production and not existing_tables:
        with SessionLocal() as db:
            seed_personnel(db)
            ensure_default_calibrations(db)
            seed_sample_tracking(db, include_samples=settings.SEED_DEMO_SAMPLES)


def _run_notification_escalation_once() -> None:
    from app.services.raw_data_notifications import sync_raw_data_compliance_alerts

    db = SessionLocal()
    try:
        sync_raw_data_compliance_alerts(db, dispatch_emails=True)
    finally:
        db.close()


async def _notification_escalation_loop() -> None:
    interval = max(60, int(getattr(settings, "NOTIFICATION_POLL_SECONDS", 600) or 600))

    while True:
        try:
            await asyncio.sleep(interval)
            await asyncio.to_thread(_run_notification_escalation_once)
        except asyncio.CancelledError:
            break
        except Exception:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    _initialize_database()
    bg_task = asyncio.create_task(_notification_escalation_loop())
    try:
        yield
    finally:
        bg_task.cancel()
        try:
            await bg_task
        except asyncio.CancelledError:
            pass


def create_app(is_production: bool | None = None) -> FastAPI:
    prod = settings.is_production if is_production is None else bool(is_production)
    application = FastAPI(
        title=settings.APP_NAME,
        description="Nanolab Edirne GLP Operasyonel Planlama ve Çakışma Yönetim Sistemi API",
        version="1.0.0",
        contact={"name": "Vioniqa"},
        lifespan=lifespan,
        docs_url=None if prod else "/docs",
        redoc_url=None if prod else "/redoc",
        openapi_url=None if prod else "/openapi.json",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "X-App-Build-Id",
            "X-Session-Expires-At",
            "X-Session-Idle-Timeout",
            "X-Auth-Reason",
        ],
    )

    from app.services.audit_trail import (
        init_request_audit_context,
        register_audit_listeners,
        reset_request_audit_context,
    )

    register_audit_listeners()

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next):
        from app.utils.build_version import get_frontend_build_id
        from app.utils.security import clear_session_cookie, set_session_cookie

        audit_token = init_request_audit_context()
        try:
            response = await call_next(request)
        finally:
            reset_request_audit_context(audit_token)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-Developed-By"] = "Vioniqa"
        response.headers["X-App-Build-Id"] = get_frontend_build_id(FRONTEND_DIST_DIR)

        req_path = (str(getattr(request.url, "path", "") or "")).rstrip("/").lower()
        content_type = (response.headers.get("content-type") or "").lower()

        if req_path.startswith("/assets/") and response.status_code == 200 and not content_type.startswith("text/html"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif (
            content_type.startswith("text/html")
            or req_path == "/version.json"
            or req_path.endswith("/index.html")
        ):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        elif (
            req_path.endswith("/health")
            or "/auth/" in f"{req_path}/"
        ):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"

        should_clear = bool(getattr(request.state, "clear_session_cookie", False))
        used_cookie_for_auth = getattr(request.state, "used_session_cookie", None)
        if (
            not should_clear
            and response.status_code == 401
            and settings.SESSION_COOKIE_NAME in request.cookies
            and not req_path.endswith("/auth/login")
            and (used_cookie_for_auth is True or (used_cookie_for_auth is None and not request.headers.get("authorization")))
        ):
            should_clear = True

        if should_clear:
            # Ensure only one delete cookie header exists if logout() already cleared it
            if not any(
                k.lower() == "set-cookie" and settings.SESSION_COOKIE_NAME in v and "max-age=0" in v.lower()
                for k, v in response.headers.items()
            ):
                clear_session_cookie(response, request)
        else:
            refreshed = getattr(request.state, "refreshed_token", None)
            if refreshed:
                set_session_cookie(response, request, refreshed)
            sess_exp = getattr(request.state, "session_expires_at", None)
            if sess_exp is not None:
                response.headers["X-Session-Expires-At"] = sess_exp.isoformat()
            idle_sec = getattr(request.state, "auth_idle_seconds", None)
            if idle_sec is not None:
                response.headers["X-Session-Idle-Timeout"] = str(idle_sec)

        return response

    application.include_router(api_router, prefix=settings.API_V1_STR)
    application.include_router(planning_router, prefix=settings.API_V1_STR)
    application.include_router(auth_endpoints.router, prefix="/api", include_in_schema=False)
    application.include_router(health_endpoints.router, prefix="/api", include_in_schema=False)
    application.include_router(samples_endpoints.router, prefix="/api", include_in_schema=False)
    application.include_router(users_endpoints.router, prefix="/api", include_in_schema=False)

    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.is_dir():
        application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @application.get("/api/info", include_in_schema=False)
    def api_info():
        return {
            "message": "Nanolab Edirne GLP Test Tesisi API Servisi Aktif",
            "developer": "Vioniqa",
            "designer": "Vioniqa",
            "docs_url": None if prod else "/docs",
            "health_check": f"{settings.API_V1_STR}/health",
        }

    @application.get("/", include_in_schema=False)
    def root(request: Request):
        index_file = FRONTEND_DIST_DIR / "index.html"
        accept = (request.headers.get("accept") or "").lower()
        if index_file.is_file() and "application/json" not in accept:
            return FileResponse(str(index_file))
        return {
            "message": "Nanolab Edirne GLP Test Tesisi API Servisi Aktif",
            "docs_url": None if prod else "/docs",
            "health_check": f"{settings.API_V1_STR}/health",
        }

    @application.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        norm = full_path.strip("/")
        if norm.startswith("api/") or norm == "api" or norm in ("docs", "redoc", "openapi.json"):
            raise HTTPException(status_code=404, detail="Uç nokta bulunamadı.")
        if norm.startswith("assets/") or norm == "assets":
            raise HTTPException(status_code=404, detail="Statik varlık bulunamadı.")
        if FRONTEND_DIST_DIR.is_dir():
            candidate = (FRONTEND_DIST_DIR / norm).resolve()
            if str(candidate).startswith(str(FRONTEND_DIST_DIR.resolve())) and candidate.is_file():
                return FileResponse(str(candidate))
            index_file = FRONTEND_DIST_DIR / "index.html"
            if index_file.is_file():
                return FileResponse(str(index_file))
        raise HTTPException(status_code=404, detail="Sayfa bulunamadı.")

    return application


app = create_app()
