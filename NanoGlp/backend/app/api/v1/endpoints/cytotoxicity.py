"""In Vitro Cytotoxicity - MTT (L929) REST API endpoints."""

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.study import Study
from app.models.user import User
from app.services import cytotoxicity_mtt as cyto_svc
from app.services import raw_data_verification as raw_svc
from app.services.protocol_registry import ProtocolReadinessError
from app.utils.security import get_current_user

router = APIRouter(prefix="/studies/{study_id}/cytotoxicity", tags=["In Vitro Sitotoksisite — MTT (L929)"])


class CytoPlateSaveInput(BaseModel):
    plate_date: Optional[date] = None
    wavelength_nm: int = Field(570, ge=300, le=900)
    reader_device: Optional[str] = Field(None, max_length=120)
    extraction_medium: Optional[str] = Field(None, max_length=255)
    wells: Dict[str, Any]
    group_map: Dict[str, List[str]]
    morphology_note: Optional[str] = None
    change_reason: Optional[str] = None


def _get_study_or_404(db: Session, study_id: int) -> Study:
    study = db.query(Study).filter(Study.id == study_id).first()
    if not study:
        raise HTTPException(status_code=404, detail="GLP çalışması bulunamadı.")
    return study


@router.get("/workspace", summary="Sitotoksisite Polar/Apolar FM.244–246 Çalışma Alanı")
def api_get_cytotoxicity_workspace(
    study_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        raw_svc.authorize_study_access(db, study, current_user, action="READ")
        return cyto_svc.build_cytotoxicity_workspace(db, study)
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    except raw_svc.VerificationServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail_payload or exc.message) from exc


@router.put("/plates/{solvent_phase}", summary="Polar veya Apolar 8×12 MTT Plaka Kaydını Kaydet / Güncelle")
def api_save_cytotoxicity_plate(
    study_id: int,
    solvent_phase: str,
    payload: CytoPlateSaveInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        raw_svc.authorize_study_access(db, study, current_user, action="MANUAL_ENTRY")
        return cyto_svc.save_plate_record(
            db,
            study,
            current_user,
            solvent_phase=solvent_phase,
            wells=payload.wells,
            group_map=payload.group_map,
            plate_date=payload.plate_date,
            wavelength_nm=payload.wavelength_nm,
            reader_device=payload.reader_device,
            extraction_medium=payload.extraction_medium,
            morphology_note=payload.morphology_note,
            morphology_note_provided="morphology_note" in payload.model_fields_set,
            change_reason=payload.change_reason,
        )
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    except raw_svc.VerificationServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail_payload or exc.message) from exc
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve)) from ve


@router.get("/report-data", summary="Yalnız Doğrulanmış Elektronik Kayıtlardan Rapor Veri Önizlemesi")
def api_get_cytotoxicity_report_data(
    study_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        raw_svc.authorize_study_access(db, study, current_user, action="READ")
        return cyto_svc.build_cytotoxicity_report_data(db, study)
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    except raw_svc.VerificationServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail_payload or exc.message) from exc
