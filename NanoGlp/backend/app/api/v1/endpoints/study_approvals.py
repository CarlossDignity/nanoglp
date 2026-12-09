"""Traceable Study Approval Workflow REST API endpoints."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.study import Study
from app.models.user import User
from app.services import raw_data_verification as raw_svc
from app.services import study_approvals as app_svc
from app.utils.security import get_current_user

router = APIRouter(prefix="/studies/{study_id}/approvals", tags=["Çalışma Onay İş Akışı"])


class ApprovalActionInput(BaseModel):
    action: str = Field(..., description="APPROVE | REJECT | REVOKE")
    decision_note: Optional[str] = Field(None, max_length=1000)
    approver_name: Optional[str] = Field(None, max_length=255)
    external_reference: Optional[str] = Field(None, max_length=255)
    metadata: Optional[Dict[str, Any]] = None


class ApprovalVersionCreateInput(BaseModel):
    workflow_stage: str = Field(..., description="PLAN_APPROVAL | REPORT_APPROVAL | CUSTOMER_DISPATCH")
    document_type: Optional[str] = Field(None, max_length=40)
    document_version: str = Field(..., min_length=1, max_length=32)


def _get_study_or_404(db: Session, study_id: int) -> Study:
    study = db.query(Study).filter(Study.id == study_id).first()
    if not study:
        raise HTTPException(status_code=404, detail="GLP çalışması bulunamadı.")
    return study


def _authorize_approval_view(db: Session, study: Study, user: User) -> None:
    try:
        app_svc.authorize_approval_view(db, study, user)
    except raw_svc.VerificationServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail_payload or exc.message) from exc


@router.get("", summary="Çalışmanın Plan, Rapor ve Müşteri Gönderim Onay Adımlarını Getir")
def api_get_study_approvals(
    study_id: int,
    plan_version: Optional[str] = Query(None),
    report_version: Optional[str] = Query(None),
    dispatch_version: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    _authorize_approval_view(db, study, current_user)
    return app_svc.get_study_approvals(
        db,
        study,
        current_user,
        plan_version=plan_version,
        report_version=report_version,
        dispatch_version=dispatch_version,
    )


@router.post("/steps/{step_id}/act", summary="Onay Adımında İşlem Yap (Onayla / Reddet / Geri Al)")
def api_act_on_approval_step(
    study_id: int,
    step_id: int,
    payload: ApprovalActionInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        return app_svc.act_on_approval_step(
            db,
            study,
            current_user,
            step_id=step_id,
            action=payload.action,
            decision_note=payload.decision_note,
            approver_name=payload.approver_name,
            external_reference=payload.external_reference,
            metadata=payload.metadata,
        )
    except LookupError as le:
        raise HTTPException(status_code=404, detail=str(le)) from le
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe)) from pe
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve)) from ve


@router.post("/versions", status_code=status.HTTP_201_CREATED, summary="Onay Aşaması İçin Yeni Belge Sürümü Aç")
def api_create_approval_version(
    study_id: int,
    payload: ApprovalVersionCreateInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        return app_svc.create_approval_version(
            db,
            study,
            current_user,
            workflow_stage=payload.workflow_stage,
            document_type=payload.document_type,
            document_version=payload.document_version,
        )
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe)) from pe
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve)) from ve
