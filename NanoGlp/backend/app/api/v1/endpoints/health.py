from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.database import get_db
from app.utils.build_version import get_frontend_build_id

router = APIRouter()


@router.get("/health", tags=["Sistem"])
def health_check(db: Session = Depends(get_db)):
    from app import main as main_mod

    db_status = "connected"
    try:
        db.execute(text("SELECT 1"))
    except Exception as e:
        db_status = f"unhealthy: {str(e)}"

    return {
        "status": "online",
        "system": "Nanolab Edirne GLP AI Operasyonel Planlama",
        "phase": "Faz 1 - Altyapı ve Veritabanı",
        "database": db_status,
        "build_id": get_frontend_build_id(main_mod.FRONTEND_DIST_DIR),
    }
