# Developer & Designer: Vioniqa
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, text

from app.config import settings
from app.database import engine, Base, SessionLocal
import app.models
from app.seed import seed_default_equipment
from app.services.templates import ensure_default_calibrations
from app.models.role_permission import ensure_default_role_permissions
from app.api.v1.api import api_router
from app.api.v1.planning import router as planning_router
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import health as health_endpoints
from app.api.v1.endpoints import samples as samples_endpoints
from app.api.v1.endpoints import users as users_endpoints
from app.services.sample_service import seed_sample_tracking

FRONTEND_DIST_DIR = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"


def _migrate_faz84_yigit_and_cleanups(db) -> None:
    from app.models.user import User, UserRole
    from app.models.study import Study
    from app.models.study_step import StudyStep
    from app.models.conflict import Conflict
    from app.models.sample import SampleRecord

    from app.utils.security import get_password_hash
    from app.services.sample_service import ensure_excel_personnel_users

    yigit = db.query(User).filter(User.username == "yigit").first()
    if yigit is None and db.query(User).filter(User.role == UserRole.SYSADMIN).first() is None:
        yigit = User(
            username="yigit",
            full_name="Yiğit Kadir",
            role=UserRole.SYSADMIN,
            department="Sistem Yönetimi",
            is_active=True,
            max_daily_hours=9,
            qualifications=[],
            hashed_password=get_password_hash("Nanolab2026!"),
        )
        db.add(yigit)
        db.commit()
        ensure_excel_personnel_users(db, commit=True)
    elif yigit is not None:
        yigit.role = UserRole.SYSADMIN
        yigit.department = "Sistem Yönetimi"
        yigit.is_active = True
        db.commit()

    sample_codes = {s.study_code for s in db.query(SampleRecord).all() if s.study_code}
    if len(sample_codes) >= 88:
        bogus_studies = [
            st for st in db.query(Study).all()
            if st.study_code not in sample_codes
            and isinstance(getattr(st, "dossier_metadata", None), dict)
            and st.dossier_metadata.get("is_historical_demo") is True
        ]
        if bogus_studies:
            for bst in bogus_studies:
                db.query(Conflict).filter(
                    (Conflict.study_id == bst.id) | (Conflict.related_study_id == bst.id)
                ).delete(synchronize_session=False)
                for st_step in db.query(StudyStep).filter(StudyStep.study_id == bst.id).all():
                    st_step.assignees = []
                    db.delete(st_step)
                db.delete(bst)
            db.commit()


def _ensure_sqlite_columns() -> None:
    try:
        insp = inspect(engine)
        with engine.begin() as conn:
            for table in Base.metadata.sorted_tables:
                if not insp.has_table(table.name):
                    continue
                existing_cols = {c["name"] for c in insp.get_columns(table.name)}
                for col in table.columns:
                    if col.name not in existing_cols:
                        col_type = col.type.compile(dialect=engine.dialect)
                        conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {col.name} {col_type}"))
        db = SessionLocal()
        try:
            seed_default_equipment(db)
            ensure_default_calibrations(db)
            ensure_default_role_permissions(db)
            seed_sample_tracking(db, include_samples=settings.SEED_DEMO_SAMPLES)
            _migrate_faz84_yigit_and_cleanups(db)
        finally:
            db.close()
    except Exception:
        pass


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
    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns()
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
    )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-Developed-By"] = "Vioniqa"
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
