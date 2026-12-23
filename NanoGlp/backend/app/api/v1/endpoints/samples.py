import copy
import datetime as dt
import os
import re
import shutil
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.audit_log import AuditLog
from app.models.quote import Quote
from app.models.sample import (
    APPROVAL_ROLES,
    PLAN_SIGNERS,
    WORKFLOW_STEPS,
    AcuteStudyForm,
    SampleFM092,
    SampleFM092Digital,
    SampleRecord,
    SampleShipment,
    SensitizationStudyForm,
)
from app.models.study import Study, StudyStatus
from app.models.user import User, UserRole, has_role
from app.config import settings
from app.models.document import Document
from app.services import document_ingest as di
from app.services import acute_study, fm092, sample_service as ss, sensitization_study
from app.services.sample_tracking_xlsx import build_study_status_workbook
from app.services import test_catalog_matcher as tcm
from app.services.sample_document_state import assign_sample_template, infer_sample_template_code, resolve_sample_document_state
from app.services import sample_access
from app.services import permission_redaction as redaction, sample_requested_tests as requested_tests
from app.services import sample_shipment as shipment
from app.services import sales_ops_workflow as sales_ops
from app.services import lab_ops_workflow as lab_ops
from app.services import quote_service
from app.services.audit_trail import record_audit_event, _json_safe as _audit_json_safe
from app.services.document_parser import SUPPORTED_EXTENSIONS
from app.services.protocol_registry import (
    ProtocolReadinessError,
    UnknownProtocolError,
    build_readiness_payload,
    build_study_plan_for_study,
    list_catalog_protocols,
    require_protocol_capability,
    resolve_protocol,
)
from app.utils.file_security import validate_and_sanitize_upload
from app.utils.security import get_current_user, has_capability

router = APIRouter(prefix="/samples", tags=["Numune ve Çalışma Takip (FAZ 8.1)"])

DOCX_MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
SHIPMENT_PREVIEW_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".pdf": "application/pdf"}


def require_samples_access(current_user: User = Depends(get_current_user)) -> User:
    menus = set(getattr(current_user, "allowed_menus", None) or [])
    if "samples" not in menus:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu işlem için Numune & Çalışma Takip yetkiniz bulunmamaktadır.",
        )
    return current_user


class ContactIn(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None


class QuoteAnalysisIn(BaseModel):
    analysis: str = Field(min_length=1, max_length=255)
    method: Optional[str] = Field(default=None, max_length=120)


class SampleIn(BaseModel):
    study_code: Optional[str] = None
    glp_type: Optional[str] = None
    template_code: Optional[str] = None
    requested_analysis: Optional[str] = None
    test_item_name: Optional[str] = None
    billing_company: Optional[str] = None
    sponsor_name: Optional[str] = None
    sponsor_address: Optional[str] = None
    contacts: Optional[List[ContactIn]] = None
    quote_analyses: Optional[List[QuoteAnalysisIn]] = None
    quote_no: Optional[str] = None
    quote_date: Optional[date] = None
    quote_valid_until: Optional[date] = None
    sales_manager: Optional[str] = None
    study_note: Optional[str] = Field(default=None, max_length=4000)
    expected_arrival_date: Optional[date] = None
    study_agreement_date: Optional[date] = None
    payment_status: Optional[str] = None
    sample_status: Optional[str] = None
    test_item_code: Optional[str] = None
    istanbul_arrival_date: Optional[date] = None
    lab_arrival_date: Optional[date] = None
    received_quantity: Optional[str] = None
    animal_consumable_status: Optional[str] = None
    animal_procurement_date: Optional[date] = None
    lot_no: Optional[str] = None
    expiry_date: Optional[str] = None
    storage_condition: Optional[str] = None
    sample_note: Optional[str] = None
    manufacture_date: Optional[str] = None
    extraction_polar: Optional[bool] = None
    extraction_polar_solvent: Optional[str] = None
    extraction_non_polar: Optional[bool] = None
    extraction_non_polar_solvent: Optional[str] = None
    study_director_name: Optional[str] = None
    draft_report_entry_date: Optional[date] = None
    draft_report_entry_type: Optional[str] = None
    sales_delivery_confirmation: Optional[str] = None
    final_payment_hold: Optional[bool] = None
    final_payment_hold_note: Optional[str] = None
    apply_to_related: bool = False
    draft_token: Optional[str] = None


class TiisTestReviewIn(BaseModel):
    review_id: str = Field(min_length=1, max_length=64)
    mark_status: Literal["CHECKED", "UNCHECKED"]
    reason: str = Field(min_length=1, max_length=500)


class PlanIn(BaseModel):
    start_date: Optional[date] = None


class WorkflowActionIn(BaseModel):
    action: str
    approver: Optional[str] = None
    order_date: Optional[date] = None
    estimated_delivery_days: Optional[int] = Field(None, ge=0)
    received_date: Optional[date] = None
    delivered_date: Optional[date] = None


def _get_or_404(db: Session, sample_id: int) -> SampleRecord:
    s = db.query(SampleRecord).filter(SampleRecord.id == sample_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Numune / çalışma kaydı bulunamadı.")
    return s


from fastapi import Body


class DigestBody(BaseModel):
    digest: str


def _can_verify_sample_raw_data(db: Session, sample: SampleRecord, user: User) -> bool:
    if not has_capability(user, "studies.raw_data_verify", require_screen=False):
        return False
    study = ss.find_study(db, sample.study_code) or (
        ss.find_study(db, sample.official_study_code) if sample.official_study_code else None
    )
    if study is not None:
        from app.services.raw_data_verification import VerificationServiceError, authorize_study_access
        try:
            authorize_study_access(db, study, user, action="REVIEW")
        except VerificationServiceError:
            return False
        return True
    if has_role(user, *ss.SUPER_ROLES, "TFM", "QA"):
        return True
    if has_role(user, "STUDY_DIRECTOR"):
        return sample_access._owns_director_assignment(db, sample, None, user.id)
    return True


def _scoped_sample_for_verify(db: Session, sample_id: int, user: User, *, protocol_code: str):
    """Allow authorized second-person verifiers (QA, assigned SD, TFM, Admin) even when QA is operational read-only."""
    sample = fm092.scoped_sample(db, sample_id, user, write=False, protocol_code=protocol_code)
    if not _can_verify_sample_raw_data(db, sample, user):
        raise HTTPException(403, "Ham veri doğrulaması için atanmış QA, ÇY, TBY veya sistem yöneticisi yetkisi gerekir.")
    return sample


@router.get("/{sample_id}/acute/{form}")
def acute_workspace(sample_id: int, form: str, db: Session = Depends(get_db), user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, protocol_code=acute_study.CODE)
    try:
        fm092.scoped_sample(db, sample_id, user, write=True, protocol_code=acute_study.CODE)
        writable = True
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        writable = False
    can_verify = _can_verify_sample_raw_data(db, sample, user)
    return {**acute_study.workspace(db, sample, form), "can_edit": writable, "can_verify": can_verify,
            "current_user_id": user.id,
            "forms": [acute_study.spec(code) for code in acute_study.FORMS]}


@router.put("/{sample_id}/acute/{form}/digital")
def acute_digital(sample_id: int, form: str, payload: acute_study.DigitalInput, db: Session = Depends(get_db),
                  user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, write=True, protocol_code=acute_study.CODE)
    return acute_study.save_digital(db, sample, user, form, payload)


@router.put("/{sample_id}/acute/{form}/metadata")
def acute_metadata(sample_id: int, form: str, payload: acute_study.MetadataInput, db: Session = Depends(get_db),
                   user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, write=True, protocol_code=acute_study.CODE)
    return acute_study.save_metadata(db, sample, user, form, payload)


@router.post("/{sample_id}/acute/{form}/verify")
def acute_verify(sample_id: int, form: str, payload: acute_study.VerifyInput, db: Session = Depends(get_db),
                 user: User = Depends(require_samples_access)):
    sample = _scoped_sample_for_verify(db, sample_id, user, protocol_code=acute_study.CODE)
    return acute_study.verify_observations(db, sample, user, form, payload)


@router.post("/{sample_id}/acute/{form}/source")
def acute_upload(sample_id: int, form: str, file: UploadFile = File(...), revision: int = Form(...),
                 reason: str = Form("", max_length=500), db: Session = Depends(get_db), user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, write=True, protocol_code=acute_study.CODE)
    content = file.file.read(settings.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    return acute_study.store_file(db, sample, user, form, file.filename, content, revision, reason)


@router.get("/{sample_id}/acute/{form}/source")
def acute_download(sample_id: int, form: str, digest: str, db: Session = Depends(get_db),
                   user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, protocol_code=acute_study.CODE)
    record, path = acute_study.source_file(db, sample, form, digest)
    record_audit_event(
        db,
        user=user,
        entity_name="SampleRecord",
        entity_id=sample.id,
        action="EXPORT_DOCUMENT_DOWNLOAD",
        study_code=sample.official_study_code or sample.study_code,
        request_code=sample.intake_request_code,
        category="EXPORT",
        module="RAW_DATA",
        new_values={"filename": record.source["name"], "form": form, "source": "acute_raw_pdf"},
        reason=f"{user.full_name}: '{sample.display_study_code}' Akut {form} kaynak PDF indirildi ({record.source['name']}).",
    )
    db.commit()
    return FileResponse(path, filename=record.source["name"], headers={"Cache-Control": "no-store"})


@router.get("/{sample_id}/acute/{form}/pages/{page}/image")
def acute_image(sample_id: int, form: str, page: int, digest: str, db: Session = Depends(get_db),
                user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, protocol_code=acute_study.CODE)
    record, path = acute_study.source_file(db, sample, form, digest)
    return Response(acute_study.page_image(record, path, page), media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/{sample_id}/acute/{form}/pages/{page}/read")
def acute_ocr(sample_id: int, form: str, page: int, digest: Optional[str] = None,
              body: Optional[DigestBody] = Body(default=None), db: Session = Depends(get_db),
              user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, write=True, protocol_code=acute_study.CODE)
    eff_digest = digest or (body.digest if body else "")
    if not eff_digest:
        raise HTTPException(422, "Kaynak özeti (digest) gereklidir.")
    return acute_study.read_page(db, sample, user, form, page, eff_digest)


@router.get("/{sample_id}/fm092")
def fm092_state(sample_id: int, db: Session = Depends(get_db), user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user)
    try:
        fm092.scoped_sample(db, sample_id, user, write=True)
        writable = True
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        writable = False
    can_verify = _can_verify_sample_raw_data(db, sample, user)
    return {
        **fm092.workspace(db, sample),
        "can_edit": writable,
        "can_verify": can_verify,
        "current_user_id": user.id,
        "conditional_flags": sensitization_study.get_conditional_flags(db, sample),
    }


@router.post("/{sample_id}/fm092/verify")
def fm092_verify(
    sample_id: int,
    payload: fm092.VerifyChallengeInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_samples_access),
):
    sample = _scoped_sample_for_verify(db, sample_id, user, protocol_code=sensitization_study.CODE)
    return fm092.verify_challenge(db, sample, user, payload)


@router.get("/{sample_id}/sensitization/{form}")
def sens_workspace(sample_id: int, form: str, db: Session = Depends(get_db), user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, protocol_code=sensitization_study.CODE)
    try:
        fm092.scoped_sample(db, sample_id, user, write=True, protocol_code=sensitization_study.CODE)
        writable = True
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        writable = False
    can_verify = _can_verify_sample_raw_data(db, sample, user)
    return {
        **sensitization_study.workspace(db, sample, form),
        "can_edit": writable,
        "can_verify": can_verify,
        "current_user_id": user.id,
        "forms": [sensitization_study.spec(code) for code in sensitization_study.FORMS],
    }


@router.put("/{sample_id}/sensitization/{form}/digital")
def sens_digital(
    sample_id: int,
    form: str,
    payload: sensitization_study.DigitalInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_samples_access),
):
    sample = fm092.scoped_sample(db, sample_id, user, write=True, protocol_code=sensitization_study.CODE)
    return sensitization_study.save_digital(db, sample, user, form, payload)


@router.put("/{sample_id}/sensitization/{form}/metadata")
def sens_metadata(
    sample_id: int,
    form: str,
    payload: sensitization_study.MetadataInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_samples_access),
):
    sample = fm092.scoped_sample(db, sample_id, user, write=True, protocol_code=sensitization_study.CODE)
    return sensitization_study.save_metadata(db, sample, user, form, payload)


@router.post("/{sample_id}/sensitization/{form}/verify")
def sens_verify(
    sample_id: int,
    form: str,
    payload: sensitization_study.VerifyInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_samples_access),
):
    sample = _scoped_sample_for_verify(db, sample_id, user, protocol_code=sensitization_study.CODE)
    return sensitization_study.verify_observations(db, sample, user, form, payload)


@router.post("/{sample_id}/sensitization/{form}/source")
def sens_upload(
    sample_id: int,
    form: str,
    file: UploadFile = File(...),
    revision: int = Form(...),
    reason: str = Form("", max_length=500),
    db: Session = Depends(get_db),
    user: User = Depends(require_samples_access),
):
    sample = fm092.scoped_sample(db, sample_id, user, write=True, protocol_code=sensitization_study.CODE)
    content = file.file.read(settings.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    return sensitization_study.store_file(db, sample, user, form, file.filename, content, revision, reason)


@router.get("/{sample_id}/sensitization/{form}/source")
def sens_download(
    sample_id: int,
    form: str,
    digest: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_samples_access),
):
    sample = fm092.scoped_sample(db, sample_id, user, protocol_code=sensitization_study.CODE)
    record, path = sensitization_study.source_file(db, sample, form, digest)
    record_audit_event(
        db,
        user=user,
        entity_name="SampleRecord",
        entity_id=sample.id,
        action="EXPORT_DOCUMENT_DOWNLOAD",
        study_code=sample.official_study_code or sample.study_code,
        request_code=sample.intake_request_code,
        category="EXPORT",
        module="RAW_DATA",
        new_values={"filename": record.source["name"], "form": form, "source": "sensitization_raw_pdf"},
        reason=f"{user.full_name}: '{sample.display_study_code}' Sensitizasyon {form} kaynak PDF indirildi ({record.source['name']}).",
    )
    db.commit()
    return FileResponse(path, filename=record.source["name"], headers={"Cache-Control": "no-store"})


@router.get("/{sample_id}/sensitization/{form}/pages/{page}/image")
def sens_image(
    sample_id: int,
    form: str,
    page: int,
    digest: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_samples_access),
):
    sample = fm092.scoped_sample(db, sample_id, user, protocol_code=sensitization_study.CODE)
    record, path = sensitization_study.source_file(db, sample, form, digest)
    return Response(sensitization_study.page_image(record, path, page), media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/{sample_id}/sensitization/{form}/pages/{page}/read")
def sens_ocr(
    sample_id: int,
    form: str,
    page: int,
    digest: Optional[str] = None,
    body: Optional[DigestBody] = Body(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_samples_access),
):
    sample = fm092.scoped_sample(db, sample_id, user, write=True, protocol_code=sensitization_study.CODE)
    eff_digest = digest or (body.digest if body else "")
    if not eff_digest:
        raise HTTPException(422, "Kaynak özeti (digest) gereklidir.")
    return sensitization_study.read_page(db, sample, user, form, page, eff_digest)


@router.post("/{sample_id}/fm092/source")
def fm092_upload(sample_id: int, revision: int = Form(...), reason: str = Form("", max_length=500),
                 file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, write=True)
    content = file.file.read(settings.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    fm092.store_source(db, sample, user, file.filename, content, revision, reason)
    return fm092.workspace(db, sample)


@router.get("/{sample_id}/fm092/pages/{page}/image")
def fm092_image(sample_id: int, page: int, digest: str | None = None,
                db: Session = Depends(get_db), user: User = Depends(require_samples_access)):
    fm092.scoped_sample(db, sample_id, user)
    source = fm092.source_page(db, sample_id, page)
    if digest is not None and digest != source.digest:
        raise HTTPException(409, "Kaynak değişti. Kaydı yeniden açın.")
    return Response(fm092.image_bytes(source, page), media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/{sample_id}/fm092/pages/{page}/read")
def fm092_read(sample_id: int, page: int, digest: str, db: Session = Depends(get_db), user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, write=True)
    return fm092.read_page(db, sample, user, page, digest)


@router.put("/{sample_id}/fm092/digital")
def fm092_digital(sample_id: int, payload: fm092.DigitalInput, db: Session = Depends(get_db),
                  user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, write=True)
    return fm092.save_digital(db, sample, user, payload)


@router.put("/{sample_id}/fm092/pages/{page}")
def fm092_review(sample_id: int, page: int, review: fm092.PageReview, db: Session = Depends(get_db),
                 user: User = Depends(require_samples_access)):
    sample = fm092.scoped_sample(db, sample_id, user, write=True)
    fm092.save_page(db, sample, user, page, review)
    return fm092.workspace(db, sample)


def _payload_dict(payload: SampleIn) -> Dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    data.pop("apply_to_related", None)
    data.pop("draft_token", None)
    data.pop("quote_date", None)
    data.pop("quote_valid_until", None)
    return data


def _check_edit_perms(data: Dict[str, Any], perms: Dict[str, Any]) -> None:
    if any(f in data for f in ss.SALES_CORE_FIELDS) and not perms["can_edit_sales"]:
        raise HTTPException(status_code=403, detail="Bölüm A (Satış Bilgileri) alanlarını yalnızca yetkili Satış rolü (veya SYSADMIN) düzenleyebilir.")
    if any(f in data for f in ss.NOTE_FIELDS) and not perms.get("can_edit_notes"):
        raise HTTPException(status_code=403, detail="Çalışma / Satış Notu alanını düzenleme yetkiniz yok.")
    if any(f in data for f in ss.TRM_FIELDS) and not perms["can_edit_trm"]:
        raise HTTPException(status_code=403, detail="Bölüm B (Numune Kabul) alanlarını yalnızca Numune Kabul rolü (veya SYSADMIN) düzenleyebilir.")
    if any(f in data for f in ss.PLANNING_FIELDS) and not perms["can_assign_planning"]:
        raise HTTPException(status_code=403, detail="Bölüm C alanlarını Plan Hazırlayan veya sistem yöneticisi düzenleyebilir.")


def _tracking_items(db: Session, perms: Dict[str, Any], today: date, *, for_export: bool = False):
    samples = (
        db.query(SampleRecord)
        .filter(SampleRecord.parent_sample_id.is_(None))
        .order_by(SampleRecord.serial_no.asc().nullslast(), SampleRecord.study_code.desc())
        .all()
    )
    tests_by_parent = {}
    for test in db.query(SampleRecord).filter(SampleRecord.parent_sample_id.is_not(None)).order_by(SampleRecord.id):
        tests_by_parent.setdefault(test.parent_sample_id, []).append(test)
    codes = [s.study_code for s in samples if s.study_code]
    docs_by_code: Dict[str, List[Document]] = {}
    if codes:
        all_docs = (
            db.query(Document)
            .filter(Document.dossier_key.in_(codes))
            .order_by(Document.uploaded_at.desc(), Document.id.desc())
            .all()
        )
        for d in all_docs:
            docs_by_code.setdefault(d.dossier_key, []).append(d)
    sample_ids = [s.id for s in samples]
    shipments_by_sample = (
        {
            row.sample_id: row
            for row in db.query(SampleShipment).filter(SampleShipment.sample_id.in_(sample_ids)).all()
        }
        if sample_ids
        else {}
    )
    quote_summaries = quote_service.build_quote_summaries_bulk(
        db,
        [s.quote_id for s in samples if s.quote_id],
        root_samples=samples,
    )
    return [
        sample_access.serialize_for_user(
            db,
            s,
            perms,
            all_samples=samples,
            detailed=for_export,
            sync_schedule_dates=not for_export,
            today=today,
            dossier_docs=docs_by_code.get(s.study_code, []),
            test_children=tests_by_parent.get(s.id, []),
            shipment_row=shipments_by_sample.get(s.id),
            quote_summaries=quote_summaries,
            include_withdraw_checks=not for_export,
        )
        for s in samples
    ]


def _list_payload(db: Session, perms: Dict[str, Any]) -> Dict[str, Any]:
    today = ss.facility_today()
    items = _tracking_items(db, perms, today)
    sds = (
        db.query(User).filter(User.with_role(UserRole.STUDY_DIRECTOR), ~User.with_role(UserRole.TFM), User.is_active == True)  # noqa: E712
        .order_by(User.full_name).all()
    )
    sales_users = (
        db.query(User).filter(or_(User.with_role("SALES"), User.with_role("SALES_MANAGER")), User.is_active == True)  # noqa: E712
        .order_by(User.full_name).all()
    )
    all_catalog = list_catalog_protocols(db=db, include_unready=True)
    analysis_catalog = [
        {
            "code": item["code"],
            "analysis": item["title"],
            "method": item["standard"],
            "label": f"{item['title']} · {item['standard']}" if item.get("standard") else item["title"],
            "lifecycle_status": item["lifecycle_status"],
            "readiness_status": item["readiness_status"],
        }
        for item in all_catalog
    ]
    seen_catalog_codes = {item["code"] for item in all_catalog}
    for extra_code, (extra_name, extra_sub, extra_std) in tcm._CANONICAL_TEST_LABELS.items():
        if extra_code in seen_catalog_codes:
            continue
        title = f"{extra_name} – {extra_sub}" if extra_sub else extra_name
        analysis_catalog.append(
            {
                "code": extra_code,
                "analysis": title,
                "method": extra_std or "",
                "label": f"{title} · {extra_std}" if extra_std else title,
                "lifecycle_status": "NOT_READY",
                "readiness_status": "PROTOCOL_NOT_READY",
            }
        )
    summary_data = ss.build_summary(items)
    if not (perms.get("visibility") or {}).get("financials", True):
        summary_data["contract_passed_awaiting_payment"] = 0
    return {
        "items": items,
        "summary": summary_data,
        "reference_today": today.isoformat(),
        "permissions": perms,
        "study_directors": [u.full_name for u in sds],
        "sales_managers": [u.full_name for u in sales_users],
        "templates": [
            {
                "code": item["code"],
                "template_version": item["template_version"],
                "title": item["title"],
                "standard": item["standard"],
                "label": f"{item['standard']} — {item['title']}",
                "cage_count": item["cage_count"],
                "species": item["species_label"],
                "animal_count": item["animal_count"],
                "tat_without_quarantine_days": item["tat_without_quarantine_days"],
                "tat_with_quarantine_days": item["tat_with_quarantine_days"],
                "animal_fate_tr": item["animal_fate_tr"],
                "category": item["category"],
                "lifecycle_status": item["lifecycle_status"],
                "readiness_status": item["readiness_status"],
                "schedule_mode": item["schedule_mode"],
                "capabilities": item["capabilities"],
                "pending_confirmations": item["pending_confirmations"],
            }
            for item in list_catalog_protocols(db=db, include_unready=False)
        ],
        "catalog_templates": [
            {
                "code": item["code"],
                "template_version": item["template_version"],
                "title": item["title"],
                "standard": item["standard"],
                "label": f"{item['standard']} — {item['title']}",
                "cage_count": item["cage_count"],
                "species": item["species_label"],
                "category": item["category"],
                "lifecycle_status": item["lifecycle_status"],
                "readiness_status": item["readiness_status"],
                "capabilities": item["capabilities"],
            }
            for item in all_catalog
        ],
        "analysis_catalog": analysis_catalog,
    }


def _assert_samples_view_allowed(user: User) -> None:
    screens = getattr(user, "screen_permissions", None) or {}
    custom_sp = getattr(user, "custom_screen_permissions", None) or {}
    explicit_none = isinstance(custom_sp, dict) and str(custom_sp.get("samples", "")).strip().upper() == "NONE"
    if explicit_none:
        raise HTTPException(status_code=403, detail="Numune & Çalışma Takip ekranına erişiminiz kapatılmıştır.")
    if screens.get("samples", "NONE") == "NONE" and not has_role(user, "TECHNICIAN", "EXTRACTION_TECHNICIAN", "TECH", "ANALYST", "VET"):
        raise HTTPException(status_code=403, detail="Numune & Çalışma Takip ekranına erişiminiz kapatılmıştır.")


@router.get("", summary="Numune ve Çalışma Takip Listesi (özet şeridi dahil)")
@router.get("/", include_in_schema=False)
def list_samples(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _assert_samples_view_allowed(current_user)
    return _list_payload(db, sample_access.tracking_permissions(current_user))


@router.post("", status_code=status.HTTP_201_CREATED, summary="Yeni Numune / Çalışma Kaydı")
@router.post("/", status_code=status.HTTP_201_CREATED, include_in_schema=False)
def create_sample(payload: SampleIn, db: Session = Depends(get_db), current_user: User = Depends(require_samples_access)):
    perms = sample_access.tracking_permissions(current_user)
    if not perms["can_create"]:
        raise HTTPException(status_code=403, detail="Yeni numune kaydı oluşturma yetkiniz yok.")
    data = _payload_dict(payload)
    data.pop("study_code", None)
    raw_quote_analyses = data.pop("quote_analyses", None)
    clean_quote_analyses = quote_service.clean_quote_analyses(raw_quote_analyses)
    if clean_quote_analyses and not data.get("requested_analysis"):
        data["requested_analysis"] = quote_service.format_analyses_summary(clean_quote_analyses)
    draft_token = (payload.draft_token or "").strip() or None
    if draft_token:
        if not perms["can_upload_documents"]:
            raise HTTPException(status_code=403, detail="Bu çalışmaya belge yükleme yetkiniz yok.")
        di.validate_draft_token_for_user(draft_token, current_user)
    _check_edit_perms({key: value for key, value in data.items() if key != "glp_type"}, perms)
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    glp_type = str(data.get("glp_type") or "GLP").strip().upper()
    if glp_type not in {"GLP", "NON-GLP"}:
        raise HTTPException(422, "Geçerli çalışma türünü seçin.")
    data["glp_type"] = glp_type
    code = ss.compute_next_request_code(db)
    if db.query(SampleRecord).filter(
        or_(SampleRecord.study_code == code, SampleRecord.intake_request_code == code)
    ).first():
        raise HTTPException(409, f"'{code}' talep kodu zaten mevcut. Kayıt açmayı tekrar deneyin.")
    sample = SampleRecord(
        study_code=code, intake_request_code=code, needs_official_code=True, workflow={}, stored_status="EXPECTED"
    )
    db.add(sample)
    ss.apply_field_updates(sample, data, ss.SALES_FIELDS + ss.TRM_FIELDS + ss.PLANNING_FIELDS)
    inferred = infer_sample_template_code(sample.requested_analysis)
    requested_code = data.get("template_code")
    if requested_code and sample.requested_analysis and inferred != ss.resolve_template_code(requested_code):
        raise HTTPException(422, f"{sample.requested_analysis}: seçilen şablon analizle uyuşmuyor.")
    try:
        assign_sample_template(sample, requested_code or inferred)
    except UnknownProtocolError as exc:
        raise HTTPException(422, str(exc)) from exc
    if sample.lab_arrival_date:
        sample.stored_status = "PLANNED"
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Talep kaydı aynı anda açıldı. İşlemi yeniden deneyin.") from exc

    auto_created_children: List[SampleRecord] = []
    if len(clean_quote_analyses) >= 2:
        quote_test_rows = quote_service.build_test_rows_from_analyses(clean_quote_analyses)
        if len(quote_test_rows) >= 2:
            auto_created_children = requested_tests.confirm_requested_tests(db, sample, quote_test_rows, current_user.id)

    initial_vals = {"request_code": code, "glp_type": sample.glp_type, "stored_status": sample.stored_status}
    for f_name in ss.SALES_FIELDS + ss.TRM_FIELDS + ss.PLANNING_FIELDS:
        val = getattr(sample, f_name, None)
        if val not in (None, "", []):
            initial_vals[f_name] = _audit_json_safe(val)
    if auto_created_children:
        initial_vals["created_sample_ids"] = [ch.id for ch in auto_created_children]
        initial_vals["quote_analyses"] = clean_quote_analyses
    record_audit_event(
        db,
        user=current_user,
        entity_name="SampleRecord",
        entity_id=sample.id,
        action="CREATE_SAMPLE",
        study_code=code,
        request_code=code,
        category="CREATE",
        module="SAMPLES",
        new_values=initial_vals,
        reason=f"{current_user.full_name} ({current_user.username}): '{code}' numune kaydı oluşturuldu.",
    )
    draft_result = None
    draft_dir = None
    created_files: List[Path] = []
    try:
        if draft_token:
            draft_result, draft_dir, created_files = di.attach_draft_documents(db, draft_token, sample, current_user)
        staged_atts = (draft_result or {}).get("sales_ops_attachments")
        quote_service.create_quote_for_sample(
            db,
            sample,
            current_user,
            quote_date=payload.quote_date,
            valid_until=payload.quote_valid_until,
            quote_analyses=clean_quote_analyses,
            attachments=staged_atts,
        )
        sales_ops.initialize_for_new_sample(
            db,
            sample,
            current_user,
            quote_date=payload.quote_date,
            staged_attachments=staged_atts,
        )
        db.commit()
    except Exception:
        db.rollback()
        for path in created_files:
            path.unlink(missing_ok=True)
        raise
    if draft_dir is not None:
        shutil.rmtree(draft_dir, ignore_errors=True)
    out = sample_access.serialize_for_user(db, sample, perms)
    if draft_result is not None:
        out["draft_documents_result"] = draft_result
    return out


@router.post("/auto-schedule-all", summary="Planlanan (takvimi çıkmamış) Tüm Numuneleri Otomatik Takvimle")
def auto_schedule_all(db: Session = Depends(get_db), current_user: User = Depends(require_samples_access)):
    perms = sample_access.tracking_permissions(current_user)
    if not perms["can_plan"]:
        raise HTTPException(status_code=403, detail="Otomatik takvim oluşturma yetkiniz yok (Plan Hazırlayan veya sistem yöneticisi gerekir).")
    raise HTTPException(status_code=409, detail="Her çalışma için deney başlangıcı ayrı seçilmelidir. Toplu otomatik başlangıç belirleme kapalıdır.")


@router.get("/next-code", summary="Sıradaki GLP ve Non-GLP Talep Kodu")
def get_next_study_code(db: Session = Depends(get_db), current_user: User = Depends(require_samples_access)):
    return ss.compute_next_study_codes(db)


@router.get("/export-study-status", summary="Tüm numune ve çalışma kayıtlarını Excel olarak indir")
def export_sample_tracking(db: Session = Depends(get_db), current_user: User = Depends(require_samples_access)):
    if not has_capability(current_user, "sample.export_excel"):
        raise HTTPException(status_code=403, detail="Tüm çalışmaları Excel olarak dışa aktarma yetkiniz bulunmamaktadır.")
    today = ss.facility_today()
    items = _tracking_items(db, sample_access.tracking_permissions(current_user), today, for_export=True)
    filename = f"study-status-{today.isoformat()}.xlsx"
    workbook_bytes = build_study_status_workbook(items)
    record_audit_event(
        db,
        user=current_user,
        entity_name="SampleRecord",
        entity_id=0,
        action="EXPORT_SAMPLES_EXCEL",
        category="EXPORT",
        module="SAMPLES",
        new_values={"filename": filename, "row_count": len(items)},
        reason=f"{current_user.full_name} ({current_user.username}): Tüm çalışmalar Excel olarak indirildi ({filename}, {len(items)} kayıt).",
    )
    db.commit()
    return Response(
        workbook_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/draft-documents", summary="Yeni Kayıt Öncesi Belgeleri Yükle (run_ocr=False ise OCR çalıştırmadan saklar)")
def upload_draft_sample_documents(
    files: List[UploadFile] = File(..., description="Bir veya birden fazla PDF / görüntü / Excel belgesi"),
    draft_token: Optional[str] = Form(None),
    run_ocr: bool = Form(True),
    doc_role: Optional[str] = Form(None),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not ((perms["can_create"] or perms.get("can_add_quote_sample")) and perms["can_upload_documents"]):
        raise HTTPException(status_code=403, detail="Yeni kayıt belgesi yükleme yetkiniz yok.")
    if not files:
        raise HTTPException(status_code=400, detail="En az bir dosya seçin.")
    limit = settings.MAX_UPLOAD_MB * 1024 * 1024
    payload_files = []
    for f in files:
        raw_name = f.filename or ""
        data = f.file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Dosya boyutu {settings.MAX_UPLOAD_MB} MB sınırını aşıyor.",
            )
        payload_files.append((raw_name, f.content_type, data))
    token = (draft_token or "").strip() or None
    return di.stage_draft_documents(payload_files, current_user, draft_token=token, run_ocr=run_ocr, doc_role=doc_role)


@router.delete("/draft-documents/{draft_token}/{file_id}", summary="Yeni Kayıt Taslağından Tek Belgeyi Kaldır")
def delete_draft_sample_document(
    draft_token: str,
    file_id: str,
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not ((perms["can_create"] or perms.get("can_add_quote_sample")) and perms["can_upload_documents"]):
        raise HTTPException(status_code=403, detail="Yeni kayıt belgesi kaldırma yetkiniz yok.")
    return di.remove_draft_document(draft_token, file_id, current_user)


@router.delete("/draft-documents/{draft_token}", summary="Kaydedilmemiş Yeni Kayıt Taslak Belgelerini Temizle")
def discard_draft_sample_documents(
    draft_token: str,
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not ((perms["can_create"] or perms.get("can_add_quote_sample")) and perms["can_upload_documents"]):
        raise HTTPException(status_code=403, detail="Yeni kayıt belgesi temizleme yetkiniz yok.")
    di.discard_draft(draft_token, current_user)
    return {"status": "discarded"}


class QuoteSampleCreateIn(BaseModel):
    glp_type: Optional[str] = None
    test_item_name: Optional[str] = Field(default=None, max_length=255)
    expected_arrival_date: Optional[date] = None
    istanbul_arrival_date: Optional[date] = None
    sales_manager: Optional[str] = Field(default=None, max_length=255)
    study_note: Optional[str] = Field(default=None, max_length=4000)
    lot_no: Optional[str] = Field(default=None, max_length=120)
    manufacture_date: Optional[str] = Field(default=None, max_length=120)
    expiry_date: Optional[str] = Field(default=None, max_length=120)
    storage_condition: Optional[str] = Field(default=None, max_length=255)
    draft_token: Optional[str] = None
    selected_analyses: List[QuoteAnalysisIn] = Field(default_factory=list)
    requested_analysis: Optional[str] = Field(default=None, max_length=255)


class QuoteUpdateIn(BaseModel):
    quote_no: Optional[str] = Field(default=None, max_length=100)
    quote_date: Optional[date] = None
    valid_until: Optional[date] = None
    quote_analyses: Optional[List[QuoteAnalysisIn]] = None


class WithdrawTestIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class AddRequestedTestIn(BaseModel):
    analysis: str = Field(min_length=1, max_length=255)
    method: Optional[str] = Field(default=None, max_length=120)


def _create_sample_under_quote_impl(
    db: Session,
    quote: Quote,
    payload: QuoteSampleCreateIn,
    current_user: User,
    perms: Dict[str, Any],
) -> Dict[str, Any]:
    glp_type = str(payload.glp_type or quote.glp_type or "GLP").strip().upper()
    if glp_type not in {"GLP", "NON-GLP"}:
        raise HTTPException(422, "Geçerli çalışma türünü seçin.")

    draft_token = (payload.draft_token or "").strip() or None
    if draft_token:
        if not perms.get("can_upload_documents"):
            raise HTTPException(status_code=403, detail="Bu numuneye belge yükleme yetkiniz yok.")
        di.validate_draft_token_for_user(draft_token, current_user)

    clean_selected = quote_service.clean_quote_analyses([a.model_dump() for a in (payload.selected_analyses or [])])
    req_analysis_text = (
        quote_service.format_analyses_summary(clean_selected)
        or (payload.requested_analysis.strip()[:255] if payload.requested_analysis and payload.requested_analysis.strip() else None)
    )

    code = ss.compute_next_request_code(db)
    if db.query(SampleRecord).filter(
        or_(SampleRecord.study_code == code, SampleRecord.intake_request_code == code)
    ).first():
        raise HTTPException(409, f"'{code}' talep kodu zaten mevcut. İşlemi tekrar deneyin.")

    next_idx = quote_service.next_quote_sample_index(db, quote.id)
    new_sample = SampleRecord(
        study_code=code,
        intake_request_code=code,
        needs_official_code=True,
        quote_id=quote.id,
        quote_sample_index=next_idx,
        glp_type=glp_type,
        quote_no=quote.quote_no,
        sponsor_name=quote.sponsor_name,
        sponsor_address=quote.sponsor_address,
        billing_company=quote.billing_company,
        contacts=copy.deepcopy(quote.contacts) if isinstance(quote.contacts, list) else None,
        sales_manager=(payload.sales_manager.strip() if payload.sales_manager and payload.sales_manager.strip() else quote.sales_manager) or current_user.full_name,
        test_item_name=(payload.test_item_name.strip() if payload.test_item_name and payload.test_item_name.strip() else None),
        lot_no=(payload.lot_no.strip() if payload.lot_no and payload.lot_no.strip() else None),
        manufacture_date=(payload.manufacture_date.strip() if payload.manufacture_date and payload.manufacture_date.strip() else None),
        expiry_date=(payload.expiry_date.strip() if payload.expiry_date and payload.expiry_date.strip() else None),
        storage_condition=(payload.storage_condition.strip() if payload.storage_condition and payload.storage_condition.strip() else None),
        expected_arrival_date=payload.expected_arrival_date,
        istanbul_arrival_date=payload.istanbul_arrival_date,
        study_note=(payload.study_note.strip() if payload.study_note and payload.study_note.strip() else None),
        requested_analysis=req_analysis_text,
        workflow={},
        stored_status="EXPECTED",
    )
    db.add(new_sample)

    if len(clean_selected) < 2 and new_sample.requested_analysis:
        inferred = infer_sample_template_code(new_sample.requested_analysis)
        if inferred:
            assign_sample_template(new_sample, inferred)

    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Talep kaydı aynı anda açıldı. İşlemi yeniden deneyin.") from exc

    draft_result = None
    draft_dir = None
    created_files: List[Path] = []
    try:
        if draft_token:
            draft_result, draft_dir, created_files = di.attach_draft_documents(db, draft_token, new_sample, current_user)

        created_children: List[SampleRecord] = []
        if len(clean_selected) >= 2:
            test_rows = quote_service.build_test_rows_from_analyses(clean_selected)
            if len(test_rows) >= 2:
                created_children = requested_tests.confirm_requested_tests(db, new_sample, test_rows, current_user.id)
                ss.sync_requested_test_shared_fields(db, new_sample, set(ss.REQUEST_SHARED_FIELDS))

        # Merge any newly entered analyses into Quote pool
        if clean_selected:
            merged_pool = quote_service.clean_quote_analyses(list(quote.quote_analyses or []) + clean_selected)
            quote.quote_analyses = merged_pool or None

        inherited_atts = copy.deepcopy(quote.attachments) if isinstance(quote.attachments, dict) else None
        sales_ops.initialize_for_new_sample(
            db,
            new_sample,
            current_user,
            quote_date=quote.quote_date,
            staged_attachments=inherited_atts,
        )

        audit_vals: Dict[str, Any] = {
            "request_code": code,
            "quote_id": quote.id,
            "quote_no": quote.quote_no,
            "quote_sample_index": next_idx,
            "glp_type": new_sample.glp_type,
            "sponsor_name": new_sample.sponsor_name,
            "test_item_name": new_sample.test_item_name,
            "lot_no": new_sample.lot_no,
            "requested_analysis": new_sample.requested_analysis,
            "expected_arrival_date": new_sample.expected_arrival_date.isoformat() if new_sample.expected_arrival_date else None,
            "istanbul_arrival_date": new_sample.istanbul_arrival_date.isoformat() if new_sample.istanbul_arrival_date else None,
        }
        if created_children:
            audit_vals["created_sample_ids"] = [ch.id for ch in created_children]
        if draft_result is not None:
            audit_vals["attached_documents_count"] = int(draft_result.get("ok_count") or 0)
        record_audit_event(
            db,
            user=current_user,
            entity_name="SampleRecord",
            entity_id=new_sample.id,
            action="ADD_QUOTE_SAMPLE",
            study_code=code,
            request_code=code,
            category="CREATE",
            module="SAMPLES",
            new_values={k: v for k, v in audit_vals.items() if v not in (None, "", [])},
            reason=(
                f"{current_user.full_name} ({current_user.username}): "
                f"'{quote.quote_no or f'Teklif #{quote.id}'}' teklifine Numune #{next_idx} ({code}) eklendi."
            ),
        )
        db.commit()
    except Exception:
        db.rollback()
        for path in created_files:
            path.unlink(missing_ok=True)
        raise
    if draft_dir is not None:
        shutil.rmtree(draft_dir, ignore_errors=True)
    out = sample_access.serialize_for_user(db, new_sample, perms)
    if draft_result is not None:
        out["draft_documents_result"] = draft_result
    return out


@router.post("/quotes/{quote_id}/samples", status_code=status.HTTP_201_CREATED, summary="Mevcut Teklife Yeni Numune Kaydı Ekle")
def create_sample_under_quote(
    quote_id: int,
    payload: QuoteSampleCreateIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms.get("can_add_quote_sample"):
        raise HTTPException(403, "Teklife yeni numune ekleme yetkiniz yok.")
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    quote = db.get(Quote, quote_id)
    if quote is None:
        raise HTTPException(404, "Teklif kaydı bulunamadı.")
    return _create_sample_under_quote_impl(db, quote, payload, current_user, perms)


@router.put("/quotes/{quote_id}", summary="Teklif Bilgilerini (No, Tarih, Geçerlilik, Analiz Havuzu) Güncelle")
def update_quote(
    quote_id: int,
    payload: QuoteUpdateIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not (perms["can_edit_sales"] or perms.get("can_add_quote_sample") or perms["can_delete"]):
        raise HTTPException(403, "Teklif bilgilerini yalnızca yetkili Satış veya Sistem Yöneticisi düzenleyebilir.")
    quote = db.get(Quote, quote_id)
    if quote is None:
        raise HTTPException(404, "Teklif kaydı bulunamadı.")

    old_snap: Dict[str, Any] = {}
    new_snap: Dict[str, Any] = {}
    fields_set = payload.model_fields_set

    if "quote_no" in fields_set:
        new_no = (payload.quote_no or "").strip() or None
        if quote.quote_no != new_no:
            old_snap["quote_no"] = quote.quote_no
            new_snap["quote_no"] = new_no
            quote.quote_no = new_no
            # Sync quote_no to linked samples and their children
            roots = db.query(SampleRecord).filter(SampleRecord.quote_id == quote.id, SampleRecord.parent_sample_id.is_(None)).all()
            for r in roots:
                r.quote_no = new_no
                ss.sync_requested_test_shared_fields(db, r, {"quote_no"})
    if "quote_date" in fields_set and quote.quote_date != payload.quote_date:
        old_snap["quote_date"] = quote.quote_date.isoformat() if quote.quote_date else None
        new_snap["quote_date"] = payload.quote_date.isoformat() if payload.quote_date else None
        quote.quote_date = payload.quote_date
    if "valid_until" in fields_set and quote.valid_until != payload.valid_until:
        old_snap["valid_until"] = quote.valid_until.isoformat() if quote.valid_until else None
        new_snap["valid_until"] = payload.valid_until.isoformat() if payload.valid_until else None
        quote.valid_until = payload.valid_until
    if "quote_analyses" in fields_set:
        cleaned = quote_service.clean_quote_analyses([a.model_dump() for a in (payload.quote_analyses or [])]) or None
        if (quote.quote_analyses or None) != cleaned:
            old_snap["quote_analyses"] = quote.quote_analyses
            new_snap["quote_analyses"] = cleaned
            quote.quote_analyses = cleaned

    if new_snap:
        record_audit_event(
            db,
            user=current_user,
            entity_name="Quote",
            entity_id=quote.id,
            action="UPDATE_QUOTE",
            study_code=quote.quote_no,
            category="UPDATE",
            module="SAMPLES",
            old_values=old_snap,
            new_values=new_snap,
            reason=f"{current_user.full_name} ({current_user.username}): '{quote.quote_no or f'Teklif #{quote.id}'}' teklif bilgileri güncellendi.",
        )
    db.commit()
    return redaction.redact_quote_summary(
        quote_service.build_quote_summaries_bulk(db, [quote.id]).get(quote.id),
        current_user,
    )


@router.post("/{sample_id}/quote-samples", status_code=status.HTTP_201_CREATED, summary="Kaydın Teklifine Yeni Numune Ekle (Eski Kayıtları Otomatik Bağlar)")
def create_sibling_sample_from_sample(
    sample_id: int,
    payload: QuoteSampleCreateIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms.get("can_add_quote_sample"):
        raise HTTPException(403, "Teklife yeni numune ekleme yetkiniz yok.")
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    sample = _get_or_404(db, sample_id)
    if sample.parent_sample_id:
        sample = _get_or_404(db, sample.parent_sample_id)
    quote = quote_service.ensure_quote_for_sample(db, sample, current_user)
    return _create_sample_under_quote_impl(db, quote, payload, current_user, perms)


@router.post("/{sample_id}/withdraw-test", summary="Başlanmamış Alt Testi Gerekçeyle Talepten Çıkar (Satış / SYSADMIN)")
def withdraw_requested_test(
    sample_id: int,
    payload: WithdrawTestIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms.get("can_withdraw_test"):
        raise HTTPException(403, "Talep edilen testi çıkarma yetkisi Satış, Satış Destek veya Sistem Yöneticisine tanımlıdır.")
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(422, "Test çıkarma gerekçesi en az 3 karakter olmalıdır.")
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    sample = _get_or_404(db, sample_id)
    eligible, block_reason = quote_service.check_withdraw_test_eligibility(db, sample)
    if not eligible:
        raise HTTPException(409, block_reason or "Bu test kaydı çıkarılamaz.")

    parent = _get_or_404(db, sample.parent_sample_id)
    req_c = parent.request_code
    child_code = sample.official_study_code or sample.study_code
    child_label = sample.requested_analysis or (sample.confirmed_test or {}).get("display_label") or child_code
    snap = {
        "study_code": child_code,
        "request_code": req_c,
        "parent_sample_id": parent.id,
        "requested_analysis": child_label,
        "sponsor_name": sample.sponsor_name,
        "test_item_name": sample.test_item_name,
        "withdraw_reason": reason,
    }
    deleted_study, orphan_files = _delete_sample_record(db, sample, cascade_study=True)
    snap["deleted_linked_study"] = deleted_study
    db.flush()
    _sync_parent_after_child_delete(db, parent)
    sales_ops.sync_and_persist_step05_for_root(db, parent)

    record_audit_event(
        db,
        user=current_user,
        entity_name="SampleRecord",
        entity_id=sample_id,
        action="WITHDRAW_REQUESTED_TEST",
        study_code=child_code,
        request_code=req_c,
        category="DELETE",
        module="SAMPLES",
        old_values=snap,
        reason=f"{current_user.full_name} ({current_user.username}): '{req_c}' numunesinden '{child_label}' testi çıkarıldı. Gerekçe: {reason}",
    )
    db.commit()
    _unlink_orphan_uploads(orphan_files)
    return sample_access.serialize_for_user(db, parent, perms, sync_schedule_dates=False)


@router.post("/{sample_id}/add-test", summary="Mevcut Numune Talebine Yeni Test Ekle (Satış / SYSADMIN)")
def add_requested_test(
    sample_id: int,
    payload: AddRequestedTestIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms.get("can_withdraw_test"):
        raise HTTPException(403, "Numuneye yeni test ekleme yetkisi Satış, Satış Destek veya Sistem Yöneticisine tanımlıdır.")
    sample = _get_or_404(db, sample_id)
    if sample.parent_sample_id:
        raise HTTPException(409, "Yeni test ana numune kaydı üzerinden eklenir.")
    if (sample.stored_status or "").upper() in ("CANCELLED", "COMPLETED"):
        raise HTTPException(409, "İptal edilmiş veya tamamlanmış numuneye yeni test eklenemez.")
    s05_lock_err = sales_ops.is_step05_locked_for_test_mutation(db, sample)
    if s05_lock_err:
        raise HTTPException(409, f"Sevkiyat onayı sonrası bu numuneye yeni test eklenemez ({s05_lock_err})")

    aname = payload.analysis.strip()
    amethod = (payload.method or "").strip()
    if not aname:
        raise HTTPException(422, "Analiz adı boş olamaz.")
    new_item = {"analysis": aname, "method": amethod}
    new_label = f"{aname} · {amethod}" if amethod else aname
    new_rows = quote_service.build_test_rows_from_analyses([new_item])
    if not new_rows:
        raise HTTPException(422, "Geçerli test bilgisi girin.")

    existing_children = requested_tests.children_for(db, sample)
    new_identity = requested_tests.test_identity(new_rows[0])
    existing_identities = {ch.requested_test_key for ch in existing_children if ch.requested_test_key}
    if sample.confirmed_test:
        existing_identities.add(requested_tests.test_identity(sample.confirmed_test))
    if not existing_children and (sample.requested_analysis or "").strip():
        inferred_existing_rows = quote_service.build_test_rows_from_analyses(
            quote_service.infer_analyses_from_text(sample.requested_analysis)
        )
        for erow in inferred_existing_rows:
            existing_identities.add(requested_tests.test_identity(erow))
    if new_identity in existing_identities:
        raise HTTPException(409, "Bu test bu numunede zaten ekli.")

    if existing_children:
        try:
            created = requested_tests.confirm_requested_tests(db, sample, new_rows, current_user.id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if not created:
            raise HTTPException(409, "Bu test bu numunede zaten ekli.")
        all_children = requested_tests.children_for(db, sample)
        parts = []
        if sample.confirmed_test and sample.confirmed_test.get("display_label"):
            parts.append(sample.confirmed_test["display_label"])
        parts.extend(ch.requested_analysis for ch in all_children if ch.requested_analysis)
        sample.requested_analysis = "; ".join(parts)[:255] or None
    elif not (sample.requested_analysis or "").strip():
        sample.requested_analysis = new_label[:255]
        inferred = infer_sample_template_code(sample.requested_analysis)
        if inferred:
            assign_sample_template(sample, inferred)
        created = []
    else:
        existing_analyses = quote_service.infer_analyses_from_text(sample.requested_analysis)
        combined = quote_service.clean_quote_analyses(existing_analyses + [new_item])
        legacy_work = (
            ss.find_study(db, sample.study_code) is not None
            or bool(sample.official_study_code)
            or any(
                value
                for key, value in (sample.workflow or {}).items()
                if str(key).isdigit() and int(key) not in ss.REQUEST_SHARED_STEPS
            )
            or any((
                sample.planned_start,
                sample.planned_end,
                sample.experiment_start_date,
                sample.experiment_end_date,
                sample.draft_report_date,
                sample.final_report_date,
            ))
        )
        try:
            if legacy_work and not sample.confirmed_test:
                first_rows = quote_service.build_test_rows_from_analyses(existing_analyses[:1])
                if first_rows:
                    sample.confirmed_test = {**first_rows[0], "confirmed_by_id": current_user.id}
                created = requested_tests.confirm_requested_tests(db, sample, new_rows, current_user.id)
            else:
                all_rows = quote_service.build_test_rows_from_analyses(combined)
                created = requested_tests.confirm_requested_tests(db, sample, all_rows, current_user.id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        all_children = requested_tests.children_for(db, sample)
        if all_children:
            parts = []
            if sample.confirmed_test and sample.confirmed_test.get("display_label"):
                parts.append(sample.confirmed_test["display_label"])
            parts.extend(ch.requested_analysis for ch in all_children if ch.requested_analysis)
            sample.requested_analysis = "; ".join(parts)[:255] or sample.requested_analysis

    if sample.quote_id:
        quote = db.get(Quote, sample.quote_id)
        if quote is not None:
            quote.quote_analyses = quote_service.clean_quote_analyses(list(quote.quote_analyses or []) + [new_item]) or None

    db.flush()
    sales_ops.sync_and_persist_step05_for_root(db, sample)

    record_audit_event(
        db,
        user=current_user,
        entity_name="SampleRecord",
        entity_id=sample.id,
        action="ADD_REQUESTED_TEST",
        study_code=sample.official_study_code or sample.study_code,
        request_code=sample.request_code,
        category="CREATE",
        module="SAMPLES",
        new_values={
            "added_test": new_label,
            "created_sample_ids": [ch.id for ch in created],
            "requested_analysis": sample.requested_analysis,
        },
        reason=f"{current_user.full_name} ({current_user.username}): '{sample.request_code}' numunesine '{new_label}' testi eklendi.",
    )
    db.commit()
    return sample_access.serialize_for_user(db, sample, perms, sync_schedule_dates=False)


@router.get("/{sample_id}", summary="Numune / Çalışma Detayı (11 adımlı iş akışı dahil)")
def get_sample(sample_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _assert_samples_view_allowed(current_user)
    sample = _get_or_404(db, sample_id)
    perms = sample_access.tracking_permissions(current_user)
    return sample_access.serialize_for_user(db, sample, perms)


class RequestCodeUpdateIn(BaseModel):
    request_code: str = Field(min_length=1, max_length=100)


@router.put("/{sample_id}/request-code")
def update_request_code(
    sample_id: int, payload: RequestCodeUpdateIn, db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms["can_edit_request_code"]:
        raise HTTPException(403, "Talep kodunu yalnızca GLPtoTLP yetkili kullanıcı veya sistem yöneticisi düzenleyebilir.")
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    sample = _get_or_404(db, sample_id)
    if sample.parent_sample_id:
        raise HTTPException(409, "Talep kodu ana numune kaydı üzerinden düzenlenir.")
    code = payload.request_code.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._/-]{0,99}", code):
        raise HTTPException(422, "Talep kodunda harf, rakam, nokta, eğik çizgi, tire ve alt çizgi kullanın.")
    if code == sample.request_code:
        return sample_access.serialize_for_user(db, sample, perms)
    conflict = db.query(SampleRecord.id).filter(
        SampleRecord.id != sample.id,
        SampleRecord.parent_sample_id.is_(None),
        or_(
            SampleRecord.intake_request_code == code,
            SampleRecord.intake_request_code.is_(None) & (SampleRecord.study_code == code),
        ),
    ).first()
    if conflict:
        raise HTTPException(409, "Bu talep kodu başka bir kayıtta kullanılıyor.")
    previous_code = sample.request_code
    sample.intake_request_code = code
    related_codes = [sample.study_code, *(child.study_code for child in requested_tests.children_for(db, sample))]
    for st in db.query(Study).filter(Study.study_code.in_(related_codes), Study.official_study_code.is_not(None)).all():
        st.request_study_code = code
    db.add(AuditLog(
        user_id=current_user.id, entity_name="SampleRecord", entity_id=sample.id, action="UPDATE_REQUEST_CODE",
        old_values={"request_code": previous_code}, new_values={"request_code": code},
        reason=f"{current_user.full_name} ({current_user.username}) talep kodunu '{previous_code}' -> '{code}' olarak güncelledi.",
    ))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Bu talep kodu başka bir kayıtta kullanılıyor.") from exc
    return sample_access.serialize_for_user(db, sample, perms)


class StudyCodeAssignmentIn(BaseModel):
    study_code: str = Field(min_length=1, max_length=100)


@router.put("/{sample_id}/study-code")
def assign_official_study_code(
    sample_id: int, payload: StudyCodeAssignmentIn, db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms["can_assign_study_code"]:
        raise HTTPException(403, "Çalışma kodunu yalnızca GLPtoTLP yetkili kullanıcı veya sistem yöneticisi atayabilir.")
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    sample = _get_or_404(db, sample_id)
    if not sample.needs_official_code or ss.find_study(db, sample.study_code):
        raise HTTPException(409, "Bu kaydın çalışma kodu mevcut çalışma geçmişine bağlıdır.")
    if requested_tests.is_container_only(db, sample):
        raise HTTPException(409, "Çalışma kodunu atamak için ilgili test kaydını açın.")
    code = payload.study_code.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._/-]{0,99}", code):
        raise HTTPException(422, "Çalışma kodunda harf, rakam, nokta, eğik çizgi, tire ve alt çizgi kullanın.")
    if code == sample.official_study_code:
        return sample_access.serialize_for_user(db, sample, perms)
    sample_conflict = db.query(SampleRecord.id).filter(
        SampleRecord.id != sample.id,
        or_(
            SampleRecord.official_study_code == code,
            (SampleRecord.needs_official_code.is_not(True)) & (SampleRecord.study_code == code),
        ),
    ).first()
    study_conflict = db.query(Study.id).filter(
        or_(
            Study.official_study_code == code,
            Study.official_study_code.is_(None) & or_(Study.study_code == code, Study.request_study_code == code),
        )
    ).first()
    if sample_conflict or study_conflict:
        raise HTTPException(409, "Bu kod başka bir kayıtta kullanılıyor.")
    previous_code = sample.official_study_code
    sample.official_study_code = code
    db.add(AuditLog(
        user_id=current_user.id, entity_name="SampleRecord", entity_id=sample.id, action="ASSIGN_STUDY_CODE",
        old_values={"official_study_code": previous_code}, new_values={"official_study_code": code},
        reason=f"'{sample.request_code}' talebine {current_user.full_name} ({current_user.username}) çalışma kodu atadı.",
    ))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Bu kod başka bir kayıtta kullanılıyor.") from exc
    return sample_access.serialize_for_user(db, sample, perms)


class ShipmentActionIn(BaseModel):
    revision: int = Field(ge=0)
    action: Literal[
        "quote", "sample_info", "quantity", "document_review", "submit",
        "approve_preparer", "approve_receiving", "reject_preparer", "reject_receiving",
        "reopen", "dispatch", "receipt",
    ]
    note: Optional[str] = Field(default=None, max_length=500)
    surface_area: Optional[str] = Field(default=None, max_length=100)
    weight: Optional[str] = Field(default=None, max_length=100)
    date: Optional[dt.date] = None


def _shipment_sample(db, sample_id, *, writable=False):
    sample = _get_or_404(db, sample_id)
    if sample.parent_sample_id:
        if writable:
            raise HTTPException(409, "Sevkiyat kayıtları ana numune üzerinden güncellenir.")
        return _get_or_404(db, sample.parent_sample_id)
    return sample


@router.get("/{sample_id}/shipment")
def get_sample_shipment(
    sample_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_samples_access),
):
    sample = _shipment_sample(db, sample_id)
    permissions = sample_access.tracking_permissions(current_user)
    state = shipment.public_state(sample, db.get(SampleShipment, sample.id), current_user, permissions)
    vis_flags = redaction.visibility_flags(current_user)
    state["customer_documents"] = [
        _doc_row(doc) for doc in _dossier_docs(db, sample)
        if not redaction.is_doc_blocked(doc.doc_category, vis_flags)
    ]
    if sample.id != sample_id:
        state["permissions"] = dict.fromkeys(state["permissions"], False)
    return state


@router.post("/{sample_id}/shipment")
def update_sample_shipment(
    sample_id: int, payload: ShipmentActionIn,
    db: Session = Depends(get_db), current_user: User = Depends(require_samples_access),
):
    sample = _shipment_sample(db, sample_id, writable=True)
    cancel_err = sales_ops.is_sample_cancelled_for_planning(db, sample)
    if cancel_err:
        raise HTTPException(409, cancel_err)
    row = db.get(SampleShipment, sample.id)
    shipment.assert_revision(row, payload.revision)
    old_data = row.data if row else {}
    data = copy.deepcopy(old_data)
    permissions = sample_access.tracking_permissions(current_user)
    shipment.record_action(sample, data, payload.action, payload, current_user,
                           shipment.permissions_for(current_user, permissions))
    row = shipment.save(db, sample, row, data, old_data, current_user, payload.action)
    return shipment.public_state(sample, row, current_user, permissions)


@router.post("/{sample_id}/shipment/files/{kind}")
def upload_shipment_file(
    sample_id: int, kind: str, revision: int = Form(ge=0), file: UploadFile = File(...),
    db: Session = Depends(get_db), current_user: User = Depends(require_samples_access),
):
    sample = _shipment_sample(db, sample_id, writable=True)
    cancel_err = sales_ops.is_sample_cancelled_for_planning(db, sample)
    if cancel_err:
        raise HTTPException(409, cancel_err)
    role = shipment.ATTACHMENT_ROLES.get(kind)
    if not role:
        raise HTTPException(404, "Sevkiyat belgesi türü bulunamadı.")
    permissions = sample_access.tracking_permissions(current_user)
    shipment.assert_can_change(role, shipment.permissions_for(current_user, permissions))
    row = db.get(SampleShipment, sample.id)
    shipment.assert_revision(row, revision)
    old_data = row.data if row else {}
    shipment.assert_preparation(old_data)
    content = file.file.read(settings.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    allowed = shipment.PHOTO_EXTENSIONS if kind.endswith("_photo") else shipment.DOCUMENT_EXTENSIONS
    filename, extension = validate_and_sanitize_upload(
        file.filename, content, allowed_extensions=allowed, max_mb=settings.MAX_UPLOAD_MB,
    )
    directory = Path(settings.UPLOAD_DIR) / "shipment"
    directory.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4().hex}.{extension}"
    path = directory / stored_name
    data = copy.deepcopy(old_data)
    data.setdefault("attachments", {})[kind] = shipment.stamp(
        current_user, filename=filename, stored_name=stored_name,
    )
    if kind in {"sds", "composition", "declarations", "sponsor_agreement"}:
        data.pop("document_review", None)
    try:
        path.write_bytes(content)
        row = shipment.save(db, sample, row, data, old_data, current_user, f"upload_{kind}")
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return shipment.public_state(sample, row, current_user, permissions)


@router.get("/{sample_id}/shipment/files/{kind}")
def get_shipment_file(
    sample_id: int, kind: str, db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    redaction.assert_file_download_allowed(current_user, kind=kind)
    sample = _shipment_sample(db, sample_id)
    row = db.get(SampleShipment, sample.id)
    attachment = (row.data.get("attachments", {}) if row else {}).get(kind)
    if not attachment:
        raise HTTPException(404, "Sevkiyat dosyası bulunamadı.")
    base_dir = (Path(settings.UPLOAD_DIR) / "shipment").resolve()
    path = (base_dir / attachment["stored_name"]).resolve()
    if not path.is_relative_to(base_dir) or not path.is_file():
        raise HTTPException(404, "Sevkiyat dosyası bulunamadı.")
    record_audit_event(
        db,
        user=current_user,
        entity_name="SampleRecord",
        entity_id=sample.id,
        action="EXPORT_DOCUMENT_DOWNLOAD",
        study_code=sample.official_study_code or sample.study_code,
        request_code=sample.intake_request_code,
        category="EXPORT",
        module="SALES_OPS",
        new_values={"filename": attachment["filename"], "kind": kind, "source": "shipment_file"},
        reason=f"{current_user.full_name}: '{sample.display_study_code}' sevkiyat dosyası görüntülendi/indirildi ({attachment['filename']}).",
    )
    db.commit()
    return FileResponse(path, filename=attachment["filename"], media_type=SHIPMENT_PREVIEW_TYPES[path.suffix],
                        headers={"Cache-Control": "private, no-store"})


@router.get("/{sample_id}/shipment/customer-documents/{document_id}")
def get_shipment_customer_document(
    sample_id: int, document_id: int, db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    sample = _shipment_sample(db, sample_id)
    doc = db.query(Document).filter_by(id=document_id, dossier_key=sample.study_code).one_or_none()
    if doc is None:
        raise HTTPException(404, "Müşteri belgesi bulunamadı.")
    redaction.assert_file_download_allowed(current_user, category=doc.doc_category)
    root = Path(settings.UPLOAD_DIR).resolve()
    path = (root / doc.stored_filename).resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(404, "Müşteri belgesi bulunamadı.")
    media_type = SHIPMENT_PREVIEW_TYPES.get(path.suffix.lower(), "application/octet-stream")
    record_audit_event(
        db,
        user=current_user,
        entity_name="Document",
        entity_id=doc.id,
        action="EXPORT_DOCUMENT_DOWNLOAD",
        study_code=sample.official_study_code or sample.study_code,
        request_code=sample.intake_request_code,
        category="EXPORT",
        module="DOCUMENTS",
        new_values={"filename": doc.original_filename, "document_id": doc.id, "source": "customer_document"},
        reason=f"{current_user.full_name}: '{sample.display_study_code}' müşteri belgesi görüntülendi/indirildi ({doc.original_filename}).",
    )
    db.commit()
    return FileResponse(path, filename=doc.original_filename, media_type=media_type,
                        headers={"Cache-Control": "private, no-store"})


# ==================== GLP SATIŞ VE OPERASYON İŞ AKIŞI (REV.01) ====================


@router.get("/{sample_id}/sales-ops", summary="GLP Satış ve Operasyon 11 Adımlı Sıralı İş Akışı Durumu (Rev.01)")
def get_sample_sales_ops(
    sample_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_samples_access),
):
    sample = _shipment_sample(db, sample_id)
    perms = sample_access.tracking_permissions(current_user)
    state = sales_ops.public_state(db, sample, db.get(SampleShipment, sample.id), current_user, perms, dossier_docs=_dossier_docs(db, sample))
    if sample.id != sample_id:
        state["permissions"] = dict.fromkeys(state["permissions"], False)
        state["can_early_cancel"] = False
        for st in state["steps"]:
            st["can_act"] = False
            for sub in ("can_sign_receiving", "can_sign_tby", "can_return", "can_record_edirne_receipt", "can_upload_sample_photos"):
                if sub in st:
                    st[sub] = False
    return state


@router.post("/{sample_id}/sales-ops/step/{step_key}", summary="Rev.01 İş Akışı Adımını Kaydet / Onayla / İade Et")
def post_sample_sales_ops_step(
    sample_id: int,
    step_key: str,
    payload: sales_ops.StepActionPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    sample = _shipment_sample(db, sample_id, writable=True)
    perms = sample_access.tracking_permissions(current_user)
    return sales_ops.execute_step(db, sample, current_user, perms, step_key.upper(), payload)


@router.post("/{sample_id}/sales-ops/step/{step_key}/files/{kind}", summary="Rev.01 Adım Belgesi / Fotoğrafı Yükle (OCR Çalıştırmadan)")
def post_sample_sales_ops_file(
    sample_id: int,
    step_key: str,
    kind: str,
    revision: int = Form(ge=0),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    sample = _shipment_sample(db, sample_id, writable=True)
    perms = sample_access.tracking_permissions(current_user)
    content = file.file.read(settings.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    return sales_ops.upload_step_file(
        db, sample, current_user, perms, step_key.upper(), kind, revision, file.filename or "", content,
    )


@router.delete("/{sample_id}/sales-ops/step/{step_key}/files/{kind}", summary="Rev.01 Adım Belgesini / Fotoğrafını Sil")
def delete_sample_sales_ops_file(
    sample_id: int,
    step_key: str,
    kind: str,
    revision: int = Query(..., ge=0),
    index: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    sample = _shipment_sample(db, sample_id, writable=True)
    perms = sample_access.tracking_permissions(current_user)
    return sales_ops.delete_step_file(
        db, sample, current_user, perms, step_key.upper(), kind, revision, index=index,
    )


@router.get("/{sample_id}/sales-ops/files/{kind}", summary="Rev.01 İş Akışı Belgesini Önizle / İndir")
def get_sample_sales_ops_file(
    sample_id: int,
    kind: str,
    index: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    redaction.assert_file_download_allowed(current_user, kind=kind)
    sample = _shipment_sample(db, sample_id)
    path, filename, media = sales_ops.get_stored_file(db, sample, kind, index=index)
    record_audit_event(
        db,
        user=current_user,
        entity_name="SampleRecord",
        entity_id=sample.id,
        action="EXPORT_DOCUMENT_DOWNLOAD",
        study_code=sample.official_study_code or sample.study_code,
        request_code=sample.intake_request_code,
        category="EXPORT",
        module="SALES_OPS",
        new_values={"filename": filename, "kind": kind, "index": index, "source": "sales_ops_file"},
        reason=f"{current_user.full_name}: '{sample.display_study_code}' iş akışı belgesi görüntülendi/indirildi ({filename}).",
    )
    db.commit()
    return FileResponse(path, filename=filename, media_type=media, headers={"Cache-Control": "private, no-store"})


@router.post("/{sample_id}/sales-ops/step/06/generate-agreement", summary="Adım 06: FM.060 Sponsor Sözleşmesi (.docx) Otomatik Oluştur")
def generate_sample_sales_ops_agreement(
    sample_id: int,
    payload: sales_ops.GenerateAgreementPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    sample = _shipment_sample(db, sample_id, writable=True)
    perms = sample_access.tracking_permissions(current_user)
    return sales_ops.generate_step_06_agreement(db, sample, current_user, perms, payload)


@router.post("/{sample_id}/sales-ops/cancel", summary="Sevkiyat Öncesi Gerekçeli Çalışma İptali")
def cancel_sample_sales_ops(
    sample_id: int,
    payload: sales_ops.EarlyCancelPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    sample = _shipment_sample(db, sample_id, writable=True)
    perms = sample_access.tracking_permissions(current_user)
    return sales_ops.early_cancel(db, sample, current_user, perms, payload)


# ==================== EDİRNE LABORATUVAR İŞ AKIŞI (REV.02 — ADIM 11–16) ====================


@router.get("/{sample_id}/lab-ops", summary="Edirne Laboratuvar İş Akışı Durumu (Rev.02 — Adım 11–16)")
def get_sample_lab_ops(
    sample_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    sample = _get_or_404(db, sample_id)
    perms = sample_access.permissions_for_sample(db, sample, sample_access.tracking_permissions(current_user))
    return lab_ops.get_lab_ops_state(db, sample, current_user, perms)


@router.post("/{sample_id}/lab-ops/step/{step_key}", summary="Rev.02 Laboratuvar Adımını Kaydet / Onayla / Gönder")
def post_sample_lab_ops_step(
    sample_id: int,
    step_key: str,
    payload: lab_ops.LabStepActionPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    sample = _get_or_404(db, sample_id)
    perms = sample_access.permissions_for_sample(db, sample, sample_access.tracking_permissions(current_user))
    return lab_ops.execute_lab_step(db, sample_id, current_user, perms, step_key, payload)


@router.post("/{sample_id}/lab-ops/step/{step_key}/files/{kind}", summary="Rev.02 Laboratuvar Adım Belgesi Yükle")
def post_sample_lab_ops_file(
    sample_id: int,
    step_key: str,
    kind: str,
    revision: int = Form(ge=0),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    sample = _get_or_404(db, sample_id)
    perms = sample_access.permissions_for_sample(db, sample, sample_access.tracking_permissions(current_user))
    content = file.file.read(settings.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    return lab_ops.upload_lab_file(
        db, sample_id, current_user, perms, step_key, kind, revision, file.filename or "", content
    )


@router.delete("/{sample_id}/lab-ops/step/{step_key}/files/{kind}", summary="Rev.02 Laboratuvar Adım Belgesini Sil")
def delete_sample_lab_ops_file(
    sample_id: int,
    step_key: str,
    kind: str,
    revision: int = Query(..., ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    sample = _get_or_404(db, sample_id)
    perms = sample_access.permissions_for_sample(db, sample, sample_access.tracking_permissions(current_user))
    return lab_ops.delete_lab_file(
        db, sample_id, current_user, perms, step_key, kind, revision
    )


@router.delete("/{sample_id}/documents/{document_id}", summary="Numune Belgesini (TIIS/CoA/MSDS/SDS) Sil")
def delete_sample_dossier_document(
    sample_id: int,
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    from app.utils.file_security import (
        document_reference_conflict,
        is_stored_file_referenced,
        safe_unlink_upload,
    )

    sample = _get_or_404(db, sample_id)
    root = db.get(SampleRecord, sample.parent_sample_id) if sample.parent_sample_id else sample
    target_sample = root or sample
    perms = sample_access.tracking_permissions(current_user)
    is_sysadmin = has_role(current_user, "SYSADMIN")

    if sales_ops.is_sample_cancelled_for_planning(db, target_sample) and not is_sysadmin:
        raise HTTPException(
            403,
            "İptal edilmiş çalışmadan belgeyi yalnızca Sistem Yöneticisi (SYSADMIN) silebilir.",
        )

    ship_row = db.get(SampleShipment, target_sample.id)
    rev01 = (ship_row.data or {}).get("rev01") if (ship_row and isinstance(ship_row.data, dict)) else None
    step02_done = bool(((rev01 or {}).get("steps") or {}).get("02", {}).get("done"))

    if step02_done:
        if not is_sysadmin:
            raise HTTPException(
                403,
                "Tamamlanmış 02. adımdaki belgeyi yalnızca Sistem Yöneticisi (SYSADMIN) silebilir.",
            )
    else:
        if not is_sysadmin:
            flags = sales_ops.role_flags(current_user, perms)
            if not (perms.get("can_upload_documents") and flags.get("step_02")):
                raise HTTPException(403, "Bu numunenin belgesini silme yetkiniz bulunmamaktadır.")

    doc = db.get(Document, document_id)
    allowed_keys = {k for k in (sample.study_code, target_sample.study_code) if k}
    if doc is None or doc.dossier_key not in allowed_keys:
        raise HTTPException(404, "Bu çalışmaya ait belge bulunamadı.")
    conflict_msg = document_reference_conflict(db, document_id)
    if conflict_msg:
        raise HTTPException(409, conflict_msg)

    filename = doc.original_filename
    stored_filename = doc.stored_filename
    dossier_key = doc.dossier_key
    db.delete(doc)
    record_audit_event(
        db,
        user=current_user,
        entity_name="Document",
        entity_id=document_id,
        action="DELETE_SAMPLE_DOCUMENT",
        study_code=target_sample.official_study_code or target_sample.study_code,
        request_code=target_sample.intake_request_code,
        category="DELETE",
        module="SAMPLES",
        old_values={"filename": filename, "stored_filename": stored_filename, "dossier_key": dossier_key},
        reason=f"{current_user.full_name} ({current_user.username}): '{filename}' belgesi silindi.",
    )
    db.flush()
    remaining_docs = (
        db.query(Document)
        .filter(Document.dossier_key == dossier_key)
        .order_by(Document.uploaded_at.desc(), Document.id.desc())
        .all()
    )
    remaining_step02_docs = [
        d for d in remaining_docs
        if (d.extraction_method or "") != "STORED_NO_OCR"
    ]
    if step02_done and not remaining_step02_docs and ship_row is not None and isinstance(ship_row.data, dict):
        import copy as _copy
        from sqlalchemy.orm.attributes import flag_modified as _flag_modified

        new_ship_data = _copy.deepcopy(ship_row.data)
        s02 = (((new_ship_data.get("rev01") or {}).get("steps") or {}).get("02"))
        if isinstance(s02, dict):
            s02["done"] = False
            s02.pop("completed", None)
            ship_row.data = new_ship_data
            ship_row.revision = int(ship_row.revision or 0) + 1
            _flag_modified(ship_row, "data")
    existing_study = ss.find_study(db, target_sample.study_code)
    _rows, resolution = resolve_sample_document_state(db, target_sample, study=existing_study, dossier_docs=remaining_docs)
    if existing_study is None:
        next_tpl = resolution["matched_template_code"] if resolution["status"] == tcm.STATUS_MATCHED_ACTIVE else None
        assign_sample_template(target_sample, next_tpl)
    should_unlink = bool(
        stored_filename
        and not is_stored_file_referenced(db, stored_filename, exclude_document_id=document_id)
    )
    db.commit()
    if should_unlink:
        safe_unlink_upload(Path(settings.UPLOAD_DIR), stored_filename)
    db.refresh(sample)
    return {
        "status": "success",
        "deleted_id": document_id,
        "sample": sample_access.serialize_for_user(db, sample, perms),
    }


@router.get("/{sample_id}/lab-ops/files/{kind}", summary="Rev.02 Laboratuvar Belgesini Önizle / İndir")
def get_sample_lab_ops_file(
    sample_id: int,
    kind: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    sample = _get_or_404(db, sample_id)
    path, filename, media = lab_ops.get_lab_file(db, sample, current_user, kind)
    record_audit_event(
        db,
        user=current_user,
        entity_name="SampleRecord",
        entity_id=sample.id,
        action="EXPORT_DOCUMENT_DOWNLOAD",
        study_code=sample.official_study_code or sample.study_code,
        request_code=sample.intake_request_code,
        category="EXPORT",
        module="LAB_OPS",
        new_values={"filename": filename, "kind": kind, "source": "lab_ops_file"},
        reason=f"{current_user.full_name}: '{sample.display_study_code}' laboratuvar belgesi görüntülendi/indirildi ({filename}).",
    )
    db.commit()
    return FileResponse(path, filename=filename, media_type=media, headers={"Cache-Control": "private, no-store"})


class RequestedTestsConfirmationIn(BaseModel):
    confirmation_token: str = Field(min_length=64, max_length=64)


@router.post("/{sample_id}/confirm-requested-tests", summary="TIIS testlerini aynı numuneye bağlı ayrı kayıtlar olarak onayla")
def confirm_sample_requested_tests(
    sample_id: int,
    payload: RequestedTestsConfirmationIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not (perms["can_edit_sales"] or perms["can_assign_planning"]):
        raise HTTPException(403, "Talep edilen testleri Satış veya planlama yetkilisi onaylayabilir.")
    query = db.query(SampleRecord).filter_by(id=sample_id)
    if db.get_bind().dialect.name == "sqlite":
        query.update({SampleRecord.updated_at: SampleRecord.updated_at}, synchronize_session=False)
    sample = query.with_for_update().populate_existing().one_or_none()
    if sample is None or sample.parent_sample_id:
        raise HTTPException(404, "Ana numune kaydı bulunamadı.")
    if (sample.stored_status or "").upper() in ("CANCELLED", "COMPLETED"):
        raise HTTPException(409, "Kapalı numune kaydına yeni test eklenemez.")
    s05_lock_err = sales_ops.is_step05_locked_for_test_mutation(db, sample)
    if s05_lock_err:
        raise HTTPException(409, f"Sevkiyat onayı sonrası yeni test onayı yapılamaz ({s05_lock_err})")
    tests, _ = resolve_sample_document_state(db, sample)
    token = requested_tests.confirmation_token(db, sample, tests)
    if not token or token != payload.confirmation_token:
        raise HTTPException(409, "Belgedeki işaretleri teyit edin ve güncel test listesini yeniden açın.")
    if len(tests) < 2 and not requested_tests.children_for(db, sample):
        raise HTTPException(409, "Ayrı test kayıtları açmak için birden fazla talep gerekir.")
    had_confirmed_test = bool(sample.confirmed_test)
    try:
        created = requested_tests.confirm_requested_tests(db, sample, tests, current_user.id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if created or bool(sample.confirmed_test) != had_confirmed_test:
        db.flush()
        sales_ops.sync_and_persist_step05_for_root(db, sample)
        db.add(AuditLog(
            user_id=current_user.id, entity_name="SampleRecord", entity_id=sample.id,
            action="CONFIRM_REQUESTED_TESTS",
            new_values={
                "study_code": sample.study_code,
                "tests": [{"test_key": row["test_key"], "source_doc_id": row["source_doc_id"]} for row in tests],
                "created_sample_ids": [child.id for child in created],
            },
        ))
    db.commit()
    return sample_access.serialize_for_user(db, sample, perms, sync_schedule_dates=False)


@router.put("/{sample_id}", summary="Numune / Çalışma Bilgilerini Güncelle (Rol Bazlı)")
def update_sample(
    sample_id: int, payload: SampleIn, db: Session = Depends(get_db), current_user: User = Depends(require_samples_access)
):
    sample = _get_or_404(db, sample_id)
    perms = sample_access.permissions_for_sample(db, sample, sample_access.tracking_permissions(current_user))
    has_draft_entry = "draft_report_entry_date" in payload.model_fields_set or "draft_report_entry_type" in payload.model_fields_set
    has_sales_confirm = (
        "sales_delivery_confirmation" in payload.model_fields_set
        or "final_payment_hold" in payload.model_fields_set
        or "final_payment_hold_note" in payload.model_fields_set
    )
    can_confirm_conflict = False
    is_sd_qa_confirm = False
    if has_sales_confirm:
        cur_report = ss.resolve_report_delivery_state(db, sample, ss.find_study(db, sample.study_code))
        is_sd_qa_confirm = bool(
            cur_report.get("delivery_note_conflict_owner") == "SD_QA"
            and payload.sales_delivery_confirmation in ("draft_sent_no_payment_hold", "draft_not_sent")
            and payload.final_payment_hold is None
            and payload.final_payment_hold_note is None
        )
        can_confirm_conflict = bool(
            (is_sd_qa_confirm and perms.get("can_confirm_sd_qa_delivery"))
            or (not is_sd_qa_confirm and perms.get("can_confirm_sales_delivery"))
        )
    if not (
        perms["can_edit_sales"]
        or perms["can_edit_trm"]
        or perms["can_assign_planning"]
        or perms.get("can_edit_notes")
        or (has_draft_entry and perms.get("can_edit_draft_report_dates"))
        or (has_sales_confirm and can_confirm_conflict)
    ):
        raise HTTPException(status_code=403, detail="Numune kaydı düzenleme yetkiniz bulunmamaktadır.")
    data = _payload_dict(payload)
    data.pop("study_code", None)
    # C2: Prevent silent DB wipe when saving from a form hydrated with redacted fields
    vis_flags = redaction.visibility_flags(current_user)
    if not vis_flags["financials"]:
        for k in list(data.keys()):
            if k in redaction.FINANCIAL_KEYS:
                data.pop(k, None)
    if not vis_flags["customer_contact"]:
        for k in list(data.keys()):
            if k in redaction.CONTACT_KEYS:
                data.pop(k, None)
    if not vis_flags["sales_notes"]:
        had_note_keys = any(k in redaction.SALES_NOTE_KEYS for k in data.keys())
        for k in list(data.keys()):
            if k in redaction.SALES_NOTE_KEYS:
                data.pop(k, None)
        if had_note_keys and not data and not has_draft_entry and not has_sales_confirm:
            raise HTTPException(status_code=403, detail="Satış / çalışma notlarını görüntüleme ve düzenleme yetkiniz kapalıdır.")
    raw_quote_analyses = data.pop("quote_analyses", None)
    clean_quote_analyses = quote_service.clean_quote_analyses(raw_quote_analyses)
    if clean_quote_analyses and not data.get("requested_analysis"):
        data["requested_analysis"] = quote_service.format_analyses_summary(clean_quote_analyses)
    draft_entry_date = data.pop("draft_report_entry_date", None)
    draft_entry_type = data.pop("draft_report_entry_type", None)
    sales_confirmation = data.pop("sales_delivery_confirmation", None)
    final_payment_hold = data.pop("final_payment_hold", None)
    final_payment_hold_note = data.pop("final_payment_hold_note", None)
    if not vis_flags["financials"] and (final_payment_hold is not None or final_payment_hold_note is not None):
        raise HTTPException(status_code=403, detail="Ödeme / fatura bilgileri görünürlüğünüz kapalı olduğu için ödeme bekleme durumu değiştirilemez.")
    # Rev.02 bypass guards on PUT /samples/{id}: protected fields must use Sales Ops / Lab Ops gates!
    root_ship_for_put = db.get(SampleShipment, sample.parent_sample_id or sample.id)
    if sales_ops.is_rev02_enforced(sample, root_ship_for_put):
        if sales_confirmation is not None:
            raise HTTPException(
                status_code=409,
                detail="Rev.02 kayıtlarında taslak rapor teslim teyidi ödeme kontrolü ile Laboratuvar İş Akışı Adım 15 üzerinden kaydedilir.",
            )
        if has_draft_entry and str(draft_entry_type or "").strip().lower() == "actual":
            raise HTTPException(
                status_code=409,
                detail="Rev.02 kayıtlarında gerçekleşen taslak rapor gönderimi ödeme kontrolü ile Laboratuvar İş Akışı Adım 15 üzerinden kaydedilir.",
            )
        if "lab_arrival_date" in data and data.get("lab_arrival_date") != sample.lab_arrival_date:
            raise HTTPException(
                status_code=409,
                detail="Rev.02 kayıtlarında Edirne teslim tarihi Satış & Sevkiyat Adım 09 üzerinden sistemce otomatik kaydedilir.",
            )
        if "payment_status" in data and data.get("payment_status") != sample.payment_status:
            raise HTTPException(
                status_code=409,
                detail="Rev.02 kayıtlarında ödeme durumu Satış & Sevkiyat Adım 04 ve Adım 10 üzerinden güncellenir.",
            )
        if any(k in data for k in ("animal_consumable_status", "animal_procurement_date")):
            if not vis_flags["animal_order"]:
                raise HTTPException(status_code=403, detail="Hayvan siparişi alanlarını yalnızca GLP Laboratuvar Müdürü (Emine) ve SYSADMIN düzenleyebilir.")
            raise HTTPException(
                status_code=409,
                detail="Rev.02 kayıtlarında hayvan siparişi ve teslimatı Laboratuvar İş Akışı Adım 13 üzerinden yönetilir.",
            )
        if "sample_status" in data:
            new_st_low = str(data.get("sample_status") or "").strip().lower()
            cur_st_low = str(sample.sample_status or "").strip().lower()
            if new_st_low != cur_st_low and any(tok in new_st_low for tok in ("kabul", "edirne", "teslim")):
                if "kabul" in new_st_low:
                    trm_done_flag = bool(((sample.workflow or {}).get("lab_rev02") or {}).get("trm_acceptance", {}).get("done"))
                    if not trm_done_flag:
                        raise HTTPException(
                            status_code=409,
                            detail="Rev.02 kayıtlarında teknik kabul Laboratuvar İş Akışı Adım 11 (TRM Teknik Kabul) üzerinden tamamlanır.",
                        )
                else:
                    raise HTTPException(
                        status_code=409,
                        detail="Rev.02 kayıtlarında Edirne teslim durumu Satış & Sevkiyat Adım 09 üzerinden kaydedilir.",
                    )
    if not vis_flags["animal_order"]:
        for k in list(data.keys()):
            if k in redaction.ANIMAL_KEYS:
                data.pop(k, None)
    if sample.parent_sample_id and (set(data) & (set(ss.REQUEST_SHARED_FIELDS) | {"requested_analysis", "template_code"})):
        raise HTTPException(409, "Ortak numune bilgilerini ana kayıttan düzenleyin. Onaylanan test değiştirilemez.")
    if sample.confirmed_test and "template_code" in data:
        raise HTTPException(409, "Onaylanan testin şablonu belgedeki test türüyle belirlenir.")
    if requested_tests.is_container_only(db, sample) and (
        has_draft_entry or has_sales_confirm
        or set(data) & (set(ss.TRM_FIELDS) - set(ss.REQUEST_SHARED_FIELDS))
        or set(data) & {"template_code", "study_director_name", "test_laboratory"}
    ):
        raise HTTPException(409, "Plan ve rapor işlemlerinden önce ilgili testi açın.")
    if has_draft_entry and not has_sales_confirm and not perms.get("can_edit_draft_report_dates"):
        raise HTTPException(
            status_code=403,
            detail="Taslak rapor tarihlerini Plan Hazırlayan, atanmış Çalışma Yöneticisi veya sistem yöneticisi güncelleyebilir.",
        )
    if has_sales_confirm and not can_confirm_conflict:
        raise HTTPException(
            status_code=403,
            detail=(
                "Teknik revizyon ve taslak teslim teyidini yalnızca Çalışma Yöneticisi, Kalite Güvence (QA) veya sistem yöneticisi yapabilir."
                if is_sd_qa_confirm
                else "Teslimat ve ödeme bekleme teyidini yalnızca Satış veya yetkili sistem yöneticisi yapabilir."
            ),
        )
    _check_edit_perms(data, perms)
    existing_study = ss.find_study(db, sample.study_code)
    plan_locked = tcm.is_study_plan_locked(db, sample, existing_study)
    explicit_template_submitted = "template_code" in data
    if explicit_template_submitted:
        req_tpl = ss.resolve_template_code(data.get("template_code")) if data.get("template_code") else None
        cur_tpl = ss.resolve_template_code(sample.template_code) if sample.template_code else None
        if req_tpl != cur_tpl:
            if plan_locked:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Onaylı veya yürütülmüş çalışmanın şablonu değiştirilemez.",
                )
            _cur_docs, cur_res = resolve_sample_document_state(db, sample, study=existing_study)
            if cur_res["status"] in (tcm.STATUS_TEMPLATE_NOT_READY, tcm.STATUS_CONFIRMATION_REQUIRED) and req_tpl:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=cur_res.get("reason") or cur_res["label"],
                )
            if cur_res["status"] == tcm.STATUS_MATCHED_ACTIVE and req_tpl and req_tpl != cur_res["matched_template_code"]:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Test şablonu otomatik eşleşme ({cur_res['matched_template_code']}) ile çelişemez.",
                )
    tracked_fields = (
        ss.SALES_FIELDS
        + ss.TRM_FIELDS
        + ss.PLANNING_FIELDS
        + ("stored_status", "draft_report_date", "final_report_date")
    )
    before_snapshot = {f: _audit_json_safe(getattr(sample, f, None)) for f in tracked_fields}
    try:
        changed = ss.apply_field_updates(sample, data, ss.SALES_FIELDS + ss.TRM_FIELDS + ss.PLANNING_FIELDS)
        if "template_code" in changed:
            assign_sample_template(sample, sample.template_code or None)
        if "requested_analysis" in changed and not plan_locked:
            _res_docs, refreshed_res = resolve_sample_document_state(db, sample, study=existing_study)
            if explicit_template_submitted and data.get("template_code"):
                req_tpl = ss.resolve_template_code(data.get("template_code"))
                if refreshed_res["status"] != tcm.STATUS_MATCHED_ACTIVE or refreshed_res["matched_template_code"] != req_tpl:
                    raise ValueError(refreshed_res.get("reason") or refreshed_res["label"])
            next_tpl = (
                refreshed_res["matched_template_code"]
                if refreshed_res.get("status") == tcm.STATUS_MATCHED_ACTIVE
                else None
            )
            if sample.template_code != next_tpl:
                assign_sample_template(sample, next_tpl)
                if "template_code" not in changed:
                    changed.append("template_code")
        if has_sales_confirm:
            changed.extend(
                ss.apply_sales_delivery_confirmation(
                    db,
                    sample,
                    current_user,
                    confirmation=sales_confirmation,
                    entry_date=draft_entry_date,
                    final_payment_hold=final_payment_hold,
                    note=final_payment_hold_note,
                )
            )
        elif has_draft_entry:
            if draft_entry_date is None:
                raise ValueError("Taslak rapor tarihi seçilmelidir.")
            changed.extend(
                ss.apply_draft_report_date_update(
                    db,
                    sample,
                    current_user,
                    entry_date=draft_entry_date,
                    entry_type=draft_entry_type,
                )
            )
        sync_keys = set(data.keys()) | set(changed)
        study_changed = ss.sync_sample_shared_fields(db, sample, sync_keys)
        ss.sync_requested_test_shared_fields(db, sample, sync_keys)
        propagated: List[str] = []
        trm_changes = {k: v for k, v in data.items() if k in ss.TRM_FIELDS}
        if payload.apply_to_related and trm_changes and sample.test_item_code and not sample.parent_sample_id:
            related = (
                db.query(SampleRecord)
                .filter(SampleRecord.test_item_code == sample.test_item_code, SampleRecord.id != sample.id,
                        SampleRecord.parent_sample_id.is_(None))
                .all()
            )
            for other in related:
                other_fields = trm_changes
                if sample.confirmed_test or other.confirmed_test or requested_tests.is_container_only(db, other):
                    other_fields = {key: value for key, value in trm_changes.items() if key in ss.REQUEST_SHARED_FIELDS}
                other_before = {f: _audit_json_safe(getattr(other, f, None)) for f in other_fields}
                related_changed = ss.apply_field_updates(other, other_fields, ss.TRM_FIELDS)
                related_study_changed = ss.sync_sample_shared_fields(db, other, set(other_fields) | set(related_changed))
                ss.sync_requested_test_shared_fields(db, other, set(other_fields) | set(related_changed))
                if related_changed or related_study_changed:
                    propagated.append(other.study_code)
                    rel_old = {f: other_before.get(f) for f in related_changed}
                    rel_new = {f: _audit_json_safe(getattr(other, f, None)) for f in related_changed}
                    rel_new["changed"] = related_changed
                    record_audit_event(
                        db,
                        user=current_user,
                        entity_name="SampleRecord",
                        entity_id=other.id,
                        action="UPDATE_SAMPLE",
                        study_code=other.official_study_code or other.study_code,
                        request_code=other.intake_request_code,
                        category="UPDATE",
                        module="SAMPLES",
                        old_values=rel_old or None,
                        new_values=rel_new,
                        reason=f"{current_user.full_name}: '{sample.display_study_code}' kaydından ortak numune güncellemesi uygulandı.",
                    )
        if "lab_arrival_date" in changed and sample.lab_arrival_date and (sample.stored_status or "").upper() in ("", "EXPECTED"):
            sample.stored_status = "PLANNED"
        if not sample.parent_sample_id and sample.quote_id and perms["can_edit_sales"]:
            quote_sync_fields = {"quote_no", "glp_type", "sales_manager", "sponsor_name", "sponsor_address", "billing_company", "contacts"}
            if (set(changed) & quote_sync_fields) or ("quote_valid_until" in payload.model_fields_set) or ("quote_date" in payload.model_fields_set):
                quote_service.sync_quote_from_step01(
                    db,
                    sample,
                    quote_no=sample.quote_no if "quote_no" in changed else None,
                    quote_date=payload.quote_date if "quote_date" in payload.model_fields_set else None,
                    valid_until=payload.quote_valid_until if "quote_valid_until" in payload.model_fields_set else None,
                    glp_type=sample.glp_type if "glp_type" in changed else None,
                    sales_manager=sample.sales_manager if "sales_manager" in changed else None,
                    sponsor_name=sample.sponsor_name if "sponsor_name" in changed else None,
                    sponsor_address=sample.sponsor_address if "sponsor_address" in changed else None,
                    billing_company=sample.billing_company if "billing_company" in changed else None,
                    contacts=sample.contacts if "contacts" in changed else None,
                    overwrite_metadata=True,
                    sync_quote_no_to_siblings=True,
                )
        if changed or study_changed or propagated:
            after_snapshot = {f: _audit_json_safe(getattr(sample, f, None)) for f in tracked_fields}
            diff_old: Dict[str, Any] = {}
            diff_new: Dict[str, Any] = {}
            for f in tracked_fields:
                if before_snapshot[f] != after_snapshot[f]:
                    diff_old[f] = before_snapshot[f]
                    diff_new[f] = after_snapshot[f]
            if has_sales_confirm:
                if sales_confirmation:
                    diff_new["sales_delivery_confirmation"] = sales_confirmation
                if final_payment_hold is not None:
                    diff_new["final_payment_hold"] = final_payment_hold
                if final_payment_hold_note:
                    diff_new["final_payment_hold_note"] = final_payment_hold_note
            if has_draft_entry and draft_entry_date is not None:
                diff_new["draft_report_entry_date"] = draft_entry_date.isoformat()
                if draft_entry_type:
                    diff_new["draft_report_entry_type"] = draft_entry_type
            diff_new["changed"] = changed
            if study_changed:
                diff_new["study_changed"] = study_changed
            if propagated:
                diff_new["propagated_to"] = propagated
            record_audit_event(
                db,
                user=current_user,
                entity_name="SampleRecord",
                entity_id=sample.id,
                action="UPDATE_SAMPLE",
                study_code=sample.official_study_code or sample.study_code,
                request_code=sample.intake_request_code,
                category="UPDATE",
                module="SAMPLES",
                old_values=diff_old or None,
                new_values=diff_new,
                reason=(
                    f"{current_user.full_name} ({current_user.username}): '{sample.display_study_code}' numune kaydı güncellendi"
                    + (f" (ortak güncelleme: {', '.join(propagated)})." if propagated else ".")
                ),
            )
        db.flush()
        out = sample_access.serialize_for_user(db, sample, perms, sync_schedule_dates=False)
        out["propagated_to"] = propagated
        db.commit()
        return out
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        raise


class BulkDeleteIn(BaseModel):
    sample_ids: List[int] = Field(..., min_length=1, max_length=500)
    cascade_study: bool = True


def _unlink_orphan_uploads(stored_filenames: List[str]) -> None:
    if not stored_filenames:
        return
    from pathlib import Path
    from app.config import settings

    upload_root = Path(settings.UPLOAD_DIR).resolve()
    sales_ops_root = (upload_root / "sales_ops").resolve()
    for fn in stored_filenames:
        if not fn:
            continue
        safe_name = Path(fn).name
        for base in (upload_root, sales_ops_root):
            try:
                target = (base / safe_name).resolve()
                if base in target.parents and target.is_file():
                    target.unlink(missing_ok=True)
            except OSError:
                pass


def _sync_parent_after_child_delete(db: Session, parent: Optional[SampleRecord]) -> None:
    if parent is None:
        return
    remaining = requested_tests.children_for(db, parent)
    parts: List[str] = []
    if parent.confirmed_test:
        parent_label = parent.confirmed_test.get("display_label") or parent.confirmed_test.get("raw_label")
        if parent_label:
            parts.append(str(parent_label))
    parts.extend(ch.requested_analysis for ch in remaining if ch.requested_analysis)
    if parts:
        parent.requested_analysis = "; ".join(parts)[:255]
    else:
        parent.requested_analysis = None
        if not parent.confirmed_test:
            parent.template_code = None


def _delete_sample_record(db: Session, sample: SampleRecord, cascade_study: bool) -> tuple[bool, List[str]]:
    from app.api.v1.endpoints.studies import purge_study_cascade
    from app.models.document import Document
    from app.models.raw_data_verification import RawSharedSourceLink

    deleted_study = False
    orphan_files: List[str] = []
    code = sample.study_code
    if cascade_study and code:
        linked_study = ss.find_study(db, code)
        if linked_study is not None:
            purge_study_cascade(db, linked_study, delete_linked_sample=False)
            deleted_study = True
            db.flush()

    # Delete sample-owned dossier Document rows even when no Study exists yet (prevents
    # orphaned documents from leaking onto a newly created request if TLP code is reused).
    if code:
        code_filters = [Document.dossier_key == code, Document.primary_study_code == code]
        if sample.official_study_code and sample.official_study_code != code:
            code_filters.append(Document.dossier_key == sample.official_study_code)
            code_filters.append(Document.primary_study_code == sample.official_study_code)
        owned_docs = db.query(Document).filter(or_(*code_filters)).all()
        if owned_docs:
            owned_ids = [d.id for d in owned_docs]
            shared_ids = {
                row[0]
                for row in db.query(RawSharedSourceLink.source_document_id)
                .filter(RawSharedSourceLink.source_document_id.in_(owned_ids))
                .all()
                if row[0] is not None
            }
            deletable_docs = [d for d in owned_docs if d.id not in shared_ids]
            if deletable_docs:
                del_ids = [d.id for d in deletable_docs]
                stored_candidates = [d.stored_filename for d in deletable_docs if d.stored_filename]
                db.query(Document).filter(Document.id.in_(del_ids)).delete(synchronize_session=False)
                db.flush()
                protected_files = quote_service.collect_protected_filenames(db, exclude_sample_ids={sample.id})
                for sf in stored_candidates:
                    if sf in protected_files:
                        continue
                    still_ref = db.query(Document.id).filter(Document.stored_filename == sf).first()
                    if still_ref is None:
                        orphan_files.append(sf)

    for child_model in (SampleShipment, AcuteStudyForm, SensitizationStudyForm, SampleFM092, SampleFM092Digital):
        db.query(child_model).filter(child_model.sample_id == sample.id).delete(synchronize_session=False)
    db.delete(sample)
    return deleted_study, orphan_files


@router.post("/bulk-delete", summary="Seçili Numune / Çalışma Kayıtlarını Toplu Sil (SYSADMIN)")
def bulk_delete_samples(
    payload: BulkDeleteIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms["can_delete"]:
        raise HTTPException(
            status_code=403,
            detail="Numune ve çalışma kaydı silme yetkisi yalnızca Sistem Yöneticisi (SYSADMIN) hesabına tanımlıdır.",
        )
    unique_ids: List[int] = []
    seen = set()
    for raw_id in payload.sample_ids:
        sid = int(raw_id)
        if sid not in seen:
            seen.add(sid)
            unique_ids.append(sid)

    deleted_ids: List[int] = []
    deleted_child_ids: List[int] = []
    deleted_codes: List[str] = []
    deleted_meta: List[Dict[str, Any]] = []
    deleted_studies_count = 0
    skipped: List[Dict[str, Any]] = []
    already_deleted: set[int] = set()
    touched_parent_ids: set[int] = set()
    touched_quote_ids: set[int] = set()
    orphan_files_to_unlink: List[str] = []

    for sid in unique_ids:
        if sid in already_deleted:
            continue
        sample = db.query(SampleRecord).filter(SampleRecord.id == sid).first()
        if not sample:
            skipped.append({"id": sid, "study_code": None, "reason": "Kayıt bulunamadı."})
            continue
        code = sample.official_study_code or sample.study_code
        parent_ref = db.get(SampleRecord, sample.parent_sample_id) if sample.parent_sample_id else None
        req_c = (
            (parent_ref.intake_request_code or parent_ref.study_code)
            if parent_ref is not None
            else (sample.intake_request_code or (sample.study_code if (sample.study_code or "").upper().startswith("TLP") else None))
        )

        # Cascade child tests when deleting a multi-test parent request
        children = requested_tests.children_for(db, sample) if not sample.parent_sample_id else []
        this_child_ids: List[int] = []
        this_child_codes: List[str] = []
        for child in children:
            if child.id in already_deleted:
                continue
            c_code = child.official_study_code or child.study_code
            c_snap = {
                "study_code": c_code,
                "request_code": req_c,
                "parent_sample_id": sample.id,
                "requested_analysis": child.requested_analysis,
                "sponsor_name": child.sponsor_name,
                "test_item_name": child.test_item_name,
                "sales_manager": child.sales_manager,
                "stored_status": child.stored_status,
            }
            c_del_study, c_orphans = _delete_sample_record(db, child, payload.cascade_study)
            orphan_files_to_unlink.extend(c_orphans)
            if c_del_study:
                deleted_studies_count += 1
            c_snap["deleted_linked_study"] = c_del_study
            this_child_ids.append(child.id)
            this_child_codes.append(c_code)
            deleted_child_ids.append(child.id)
            already_deleted.add(child.id)
            deleted_meta.append({"id": child.id, "study_code": c_code, "request_code": req_c, "snap": c_snap, "is_child": True})
        if this_child_ids:
            # Flush child deletions BEFORE deleting the parent so SQLite PRAGMA foreign_keys=ON is satisfied
            db.flush()

        snap = {
            "study_code": code,
            "request_code": req_c,
            "parent_sample_id": sample.parent_sample_id,
            "requested_analysis": sample.requested_analysis,
            "sponsor_name": sample.sponsor_name,
            "test_item_name": sample.test_item_name,
            "sales_manager": sample.sales_manager,
            "stored_status": sample.stored_status,
        }
        if this_child_ids:
            snap["deleted_children_count"] = len(this_child_ids)
            snap["deleted_child_ids"] = this_child_ids
            snap["deleted_child_codes"] = this_child_codes
        parent_id_before = sample.parent_sample_id
        quote_id_before = sample.quote_id
        del_study, p_orphans = _delete_sample_record(db, sample, payload.cascade_study)
        orphan_files_to_unlink.extend(p_orphans)
        if del_study:
            deleted_studies_count += 1
        snap["deleted_linked_study"] = del_study
        deleted_ids.append(sid)
        already_deleted.add(sid)
        if parent_id_before:
            touched_parent_ids.add(parent_id_before)
        if quote_id_before:
            touched_quote_ids.add(quote_id_before)
        # Flush after each record so subsequent children_for() queries see prior deletions
        db.flush()
        deleted_codes.append(code)
        deleted_meta.append({"id": sid, "study_code": code, "request_code": req_c, "snap": snap, "is_child": bool(parent_id_before)})

    # Keep any surviving parent requests' requested_analysis in sync after partial child deletions
    for pid in touched_parent_ids:
        if pid not in already_deleted:
            surviving_parent = db.get(SampleRecord, pid)
            _sync_parent_after_child_delete(db, surviving_parent)

    if touched_quote_ids:
        orphan_files_to_unlink.extend(quote_service.cleanup_orphan_quotes(db, touched_quote_ids))

    if deleted_ids:
        all_suppressed_ids = deleted_ids + deleted_child_ids
        for item in deleted_meta:
            record_audit_event(
                db,
                user=current_user,
                entity_name="SampleRecord",
                entity_id=item["id"],
                action="BULK_DELETE_SAMPLES",
                study_code=item["study_code"],
                request_code=item["request_code"],
                category="DELETE",
                module="SAMPLES",
                old_values={
                    **item["snap"],
                    "deleted_ids": all_suppressed_ids,
                    "deleted_codes": deleted_codes,
                    "deleted_studies_count": deleted_studies_count,
                    "skipped_count": len(skipped),
                },
                reason=f"{current_user.full_name} ({current_user.username}): '{item['study_code']}' kaydı toplu silme ile silindi ({len(deleted_ids)} kayıt, {len(deleted_child_ids)} alt çalışma).",
            )
        db.commit()
        _unlink_orphan_uploads(orphan_files_to_unlink)
    return {
        "status": "success",
        "deleted_ids": deleted_ids,
        "deleted_child_ids": deleted_child_ids,
        "deleted_children_count": len(deleted_child_ids),
        "deleted_codes": deleted_codes,
        "deleted_count": len(deleted_ids),
        "deleted_studies_count": deleted_studies_count,
        "skipped": skipped,
    }


class ManualStatusOverrideIn(BaseModel):
    status: str = Field(..., description="EXPECTED | PLANNED | ONGOING | REPORTING | COMPLETED | CANCELLED")
    reason: Optional[str] = Field(None, max_length=500)
    include_children: bool = Field(True, description="True ise ana talebin alt test kayıtlarının durumu da eşitlenir")


class BulkStatusOverrideIn(BaseModel):
    sample_ids: List[int] = Field(..., min_length=1, max_length=500)
    status: str = Field(..., description="EXPECTED | PLANNED | ONGOING | REPORTING | COMPLETED | CANCELLED")
    reason: Optional[str] = Field(None, max_length=500)
    include_children: bool = Field(True, description="True ise seçili taleplerin alt test kayıtları da güncellenir")


class ManualSampleStatusOverrideIn(BaseModel):
    sample_status: str = Field(..., description="Bekleniyor | Edirne'de teslim alındı | Kabul edildi | Reddedildi")
    reason: Optional[str] = Field(None, max_length=500)
    include_children: bool = Field(True, description="True ise ana talebin alt test kayıtlarının numune durumu da eşitlenir")


class BulkSampleStatusOverrideIn(BaseModel):
    sample_ids: List[int] = Field(..., min_length=1, max_length=500)
    sample_status: str = Field(..., description="Bekleniyor | Edirne'de teslim alındı | Kabul edildi | Reddedildi")
    reason: Optional[str] = Field(None, max_length=500)
    include_children: bool = Field(True, description="True ise seçili taleplerin alt test kayıtlarının numune durumu da eşitlenir")


@router.post("/bulk-status", summary="Seçili Kayıtların Durumunu Toplu Değiştir (Yalnız SYSADMIN)")
def bulk_override_sample_status(
    payload: BulkStatusOverrideIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms.get("can_override_status"):
        raise HTTPException(
            status_code=403,
            detail="Toplu durum değiştirme yetkisi yalnızca Sistem Yöneticisi (SYSADMIN) hesabına tanımlıdır.",
        )
    target = (payload.status or "").strip().upper()
    if target not in ss.MANUAL_STATUS_CHOICES:
        raise HTTPException(
            status_code=422,
            detail=f"Geçersiz durum '{payload.status}'. Geçerli değerler: {', '.join(ss.MANUAL_STATUS_CHOICES)}",
        )
    updated_ids: List[int] = []
    updated_child_ids: List[int] = []
    missing_ids: List[int] = []
    seen: set[int] = set()
    target_label = ss.STATUS_LABELS[target]
    ro_perms = {"workflow_steps": [], "approval_roles": []}
    for raw_sid in payload.sample_ids:
        sid = int(raw_sid)
        if sid in seen:
            continue
        sample = db.get(SampleRecord, sid)
        if sample is None:
            missing_ids.append(sid)
            continue
        seen.add(sid)
        prev_eff = ss.serialize_sample(db, sample, ro_perms, detailed=False, sync_schedule_dates=False)["status"]
        old_st, new_st = ss.apply_manual_status_override(
            sample, target, current_user, reason=payload.reason, prev_effective_status=prev_eff
        )
        updated_ids.append(sid)
        code = sample.official_study_code or sample.study_code
        record_audit_event(
            db,
            user=current_user,
            entity_name="SampleRecord",
            entity_id=sample.id,
            action="BULK_STATUS_OVERRIDE",
            study_code=code,
            request_code=sample.intake_request_code,
            category="UPDATE",
            module="SAMPLES",
            old_values={"status": old_st, "status_label": ss.STATUS_LABELS.get(old_st, old_st)},
            new_values={"status": new_st, "status_label": target_label, "reason": payload.reason},
            reason=(
                f"{current_user.full_name} ({current_user.username}): '{code}' durumu toplu işlemle "
                f"{ss.STATUS_LABELS.get(old_st, old_st)} → {target_label} olarak değiştirildi."
                + (f" Gerekçe: {payload.reason}" if payload.reason else "")
            ),
        )
        if payload.include_children and not sample.parent_sample_id:
            for child in requested_tests.children_for(db, sample):
                if child.id in seen:
                    continue
                seen.add(child.id)
                c_prev_eff = ss.serialize_sample(db, child, ro_perms, detailed=False, sync_schedule_dates=False)["status"]
                c_old, c_new = ss.apply_manual_status_override(
                    child, target, current_user, reason=payload.reason, prev_effective_status=c_prev_eff
                )
                updated_child_ids.append(child.id)
                c_code = child.official_study_code or child.study_code
                record_audit_event(
                    db,
                    user=current_user,
                    entity_name="SampleRecord",
                    entity_id=child.id,
                    action="BULK_STATUS_OVERRIDE",
                    study_code=c_code,
                    request_code=sample.intake_request_code,
                    category="UPDATE",
                    module="SAMPLES",
                    old_values={"status": c_old, "status_label": ss.STATUS_LABELS.get(c_old, c_old)},
                    new_values={"status": c_new, "status_label": target_label, "reason": payload.reason},
                    reason=(
                        f"{current_user.full_name}: Alt çalışma '{c_code}' toplu durum değişikliğiyle "
                        f"{ss.STATUS_LABELS.get(c_old, c_old)} → {target_label} yapıldı."
                    ),
                )
    db.commit()
    return {
        "status": "success",
        "target_status": target,
        "target_label": target_label,
        "updated_ids": updated_ids,
        "updated_child_ids": updated_child_ids,
        "missing_ids": missing_ids,
        "updated_count": len(updated_ids),
    }


@router.post("/{sample_id}/manual-status", summary="Tekil Kayıt Durumunu Elle Değiştir (Yalnız SYSADMIN)")
def override_single_sample_status(
    sample_id: int,
    payload: ManualStatusOverrideIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms.get("can_override_status"):
        raise HTTPException(
            status_code=403,
            detail="Elle durum değiştirme yetkisi yalnızca Sistem Yöneticisi (SYSADMIN) hesabına tanımlıdır.",
        )
    sample = _get_or_404(db, sample_id)
    ro_perms = {"workflow_steps": [], "approval_roles": []}
    prev_eff = ss.serialize_sample(db, sample, ro_perms, detailed=False, sync_schedule_dates=False)["status"]
    try:
        old_st, new_st = ss.apply_manual_status_override(
            sample, payload.status, current_user, reason=payload.reason, prev_effective_status=prev_eff
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    code = sample.official_study_code or sample.study_code
    target_label = ss.STATUS_LABELS[new_st]
    record_audit_event(
        db,
        user=current_user,
        entity_name="SampleRecord",
        entity_id=sample.id,
        action="MANUAL_STATUS_OVERRIDE",
        study_code=code,
        request_code=sample.intake_request_code,
        category="UPDATE",
        module="SAMPLES",
        old_values={"status": old_st, "status_label": ss.STATUS_LABELS.get(old_st, old_st)},
        new_values={"status": new_st, "status_label": target_label, "reason": payload.reason},
        reason=(
            f"{current_user.full_name} ({current_user.username}): '{code}' durumu elle "
            f"{ss.STATUS_LABELS.get(old_st, old_st)} → {target_label} olarak değiştirildi."
            + (f" Gerekçe: {payload.reason}" if payload.reason else "")
        ),
    )
    if payload.include_children and not sample.parent_sample_id:
        for child in requested_tests.children_for(db, sample):
            c_prev_eff = ss.serialize_sample(db, child, ro_perms, detailed=False, sync_schedule_dates=False)["status"]
            c_old, c_new = ss.apply_manual_status_override(
                child, new_st, current_user, reason=payload.reason, prev_effective_status=c_prev_eff
            )
            c_code = child.official_study_code or child.study_code
            record_audit_event(
                db,
                user=current_user,
                entity_name="SampleRecord",
                entity_id=child.id,
                action="MANUAL_STATUS_OVERRIDE",
                study_code=c_code,
                request_code=sample.intake_request_code,
                category="UPDATE",
                module="SAMPLES",
                old_values={"status": c_old, "status_label": ss.STATUS_LABELS.get(c_old, c_old)},
                new_values={"status": c_new, "status_label": target_label, "reason": payload.reason},
                reason=f"{current_user.full_name}: Alt çalışma '{c_code}' ana taleple birlikte {target_label} yapıldı.",
            )
    elif sample.parent_sample_id and new_st not in ("COMPLETED", "CANCELLED"):
        parent_row = db.get(SampleRecord, sample.parent_sample_id)
        if parent_row is not None:
            p_wf = parent_row.workflow if isinstance(parent_row.workflow, dict) else {}
            p_ov = p_wf.get("_manual_status_override")
            if isinstance(p_ov, dict) and str(p_ov.get("status") or "").upper() == "COMPLETED":
                ss.clear_manual_status_override(parent_row)
                parent_row.stored_status = new_st
    db.commit()
    db.refresh(sample)
    return sample_access.serialize_for_user(db, sample, perms)


@router.post("/bulk-sample-status", summary="Seçili Kayıtların Numune Durumunu Toplu Değiştir (Yalnız SYSADMIN)")
def bulk_override_sample_receipt_status(
    payload: BulkSampleStatusOverrideIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms.get("can_override_status"):
        raise HTTPException(
            status_code=403,
            detail="Toplu numune durumu değiştirme yetkisi yalnızca Sistem Yöneticisi (SYSADMIN) hesabına tanımlıdır.",
        )
    # Validate canonical sample_status upfront before touching DB
    probe = SampleRecord()
    try:
        _, target_status = ss.apply_manual_sample_status_override(probe, payload.sample_status)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    updated_ids: List[int] = []
    updated_child_ids: List[int] = []
    missing_ids: List[int] = []
    seen: set[int] = set()
    for raw_sid in payload.sample_ids:
        sid = int(raw_sid)
        if sid in seen:
            continue
        sample = db.get(SampleRecord, sid)
        if sample is None:
            missing_ids.append(sid)
            continue
        seen.add(sid)
        old_val, new_val = ss.apply_manual_sample_status_override(sample, target_status)
        updated_ids.append(sid)
        code = sample.official_study_code or sample.study_code
        record_audit_event(
            db,
            user=current_user,
            entity_name="SampleRecord",
            entity_id=sample.id,
            action="BULK_SAMPLE_STATUS_OVERRIDE",
            study_code=code,
            request_code=sample.intake_request_code,
            category="UPDATE",
            module="SAMPLES",
            old_values={"sample_status": old_val},
            new_values={"sample_status": new_val, "reason": payload.reason},
            reason=(
                f"{current_user.full_name} ({current_user.username}): '{code}' numune durumu toplu işlemle "
                f"{old_val} → {new_val} olarak değiştirildi."
                + (f" Gerekçe: {payload.reason}" if payload.reason else "")
            ),
        )
        if payload.include_children and not sample.parent_sample_id:
            for child in requested_tests.children_for(db, sample):
                if child.id in seen:
                    continue
                seen.add(child.id)
                c_old, c_new = ss.apply_manual_sample_status_override(child, target_status)
                updated_child_ids.append(child.id)
                c_code = child.official_study_code or child.study_code
                record_audit_event(
                    db,
                    user=current_user,
                    entity_name="SampleRecord",
                    entity_id=child.id,
                    action="BULK_SAMPLE_STATUS_OVERRIDE",
                    study_code=c_code,
                    request_code=sample.intake_request_code,
                    category="UPDATE",
                    module="SAMPLES",
                    old_values={"sample_status": c_old},
                    new_values={"sample_status": c_new, "reason": payload.reason},
                    reason=f"{current_user.full_name}: Alt çalışma '{c_code}' numune durumu toplu işlemle {c_old} → {c_new} yapıldı.",
                )
    db.commit()
    return {
        "status": "success",
        "target_sample_status": target_status,
        "updated_ids": updated_ids,
        "updated_child_ids": updated_child_ids,
        "missing_ids": missing_ids,
        "updated_count": len(updated_ids),
    }


@router.post("/{sample_id}/manual-sample-status", summary="Tekil Kayıt Numune Durumunu Elle Değiştir (Yalnız SYSADMIN)")
def override_single_sample_receipt_status(
    sample_id: int,
    payload: ManualSampleStatusOverrideIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms.get("can_override_status"):
        raise HTTPException(
            status_code=403,
            detail="Elle numune durumu değiştirme yetkisi yalnızca Sistem Yöneticisi (SYSADMIN) hesabına tanımlıdır.",
        )
    sample = _get_or_404(db, sample_id)
    try:
        old_val, new_val = ss.apply_manual_sample_status_override(sample, payload.sample_status)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    code = sample.official_study_code or sample.study_code
    record_audit_event(
        db,
        user=current_user,
        entity_name="SampleRecord",
        entity_id=sample.id,
        action="MANUAL_SAMPLE_STATUS_OVERRIDE",
        study_code=code,
        request_code=sample.intake_request_code,
        category="UPDATE",
        module="SAMPLES",
        old_values={"sample_status": old_val},
        new_values={"sample_status": new_val, "reason": payload.reason},
        reason=(
            f"{current_user.full_name} ({current_user.username}): '{code}' numune durumu elle "
            f"{old_val} → {new_val} olarak değiştirildi."
            + (f" Gerekçe: {payload.reason}" if payload.reason else "")
        ),
    )
    if payload.include_children and not sample.parent_sample_id:
        for child in requested_tests.children_for(db, sample):
            c_old, c_new = ss.apply_manual_sample_status_override(child, new_val)
            c_code = child.official_study_code or child.study_code
            record_audit_event(
                db,
                user=current_user,
                entity_name="SampleRecord",
                entity_id=child.id,
                action="MANUAL_SAMPLE_STATUS_OVERRIDE",
                study_code=c_code,
                request_code=sample.intake_request_code,
                category="UPDATE",
                module="SAMPLES",
                old_values={"sample_status": c_old},
                new_values={"sample_status": c_new, "reason": payload.reason},
                reason=f"{current_user.full_name}: Alt çalışma '{c_code}' numune durumu ana taleple birlikte {new_val} yapıldı.",
            )
    db.commit()
    db.refresh(sample)
    return sample_access.serialize_for_user(db, sample, perms)


@router.delete("/{sample_id}", summary="Numune / Çalışma Kaydını Sil (SYSADMIN — Ana Talep + Alt Testler veya Tekil Alt Test)")
def delete_sample(
    sample_id: int,
    cascade_study: bool = Query(True, description="True ise bağlı GLP çalışmasını, planını, ham verilerini ve belgelerini de siler"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms["can_delete"]:
        raise HTTPException(
            status_code=403,
            detail="Numune ve çalışma kaydı silme yetkisi yalnızca Sistem Yöneticisi (SYSADMIN) hesabına tanımlıdır.",
        )
    sample = _get_or_404(db, sample_id)
    code = sample.official_study_code or sample.study_code
    parent_id_before = sample.parent_sample_id
    parent_ref = db.get(SampleRecord, parent_id_before) if parent_id_before else None
    req_c = (
        (parent_ref.intake_request_code or parent_ref.study_code)
        if parent_ref is not None
        else (sample.intake_request_code or (sample.study_code if (sample.study_code or "").upper().startswith("TLP") else None))
    )

    children = requested_tests.children_for(db, sample) if not parent_id_before else []
    deleted_child_ids: List[int] = []
    deleted_child_codes: List[str] = []
    deleted_studies_count = 0
    orphan_files_to_unlink: List[str] = []

    for child in children:
        c_code = child.official_study_code or child.study_code
        c_snap = {
            "study_code": c_code,
            "request_code": req_c,
            "parent_sample_id": sample.id,
            "requested_analysis": child.requested_analysis,
            "sponsor_name": child.sponsor_name,
            "test_item_name": child.test_item_name,
            "sales_manager": child.sales_manager,
            "stored_status": child.stored_status,
        }
        c_del_study, c_orphans = _delete_sample_record(db, child, cascade_study)
        orphan_files_to_unlink.extend(c_orphans)
        if c_del_study:
            deleted_studies_count += 1
        c_snap["deleted_linked_study"] = c_del_study
        deleted_child_ids.append(child.id)
        deleted_child_codes.append(c_code)
        record_audit_event(
            db,
            user=current_user,
            entity_name="SampleRecord",
            entity_id=child.id,
            action="DELETE_SAMPLE",
            study_code=c_code,
            request_code=req_c,
            category="DELETE",
            module="SAMPLES",
            old_values={**c_snap, "deleted_ids": [sample.id, *deleted_child_ids]},
            reason=f"{current_user.full_name} ({current_user.username}): '{req_c}' ana talebiyle birlikte '{child.requested_analysis or c_code}' alt çalışması silindi.",
        )

    if deleted_child_ids:
        # Flush child rows BEFORE deleting the parent to satisfy SQLite PRAGMA foreign_keys=ON
        db.flush()

    snap = {
        "study_code": code,
        "request_code": req_c,
        "parent_sample_id": parent_id_before,
        "requested_analysis": sample.requested_analysis,
        "sponsor_name": sample.sponsor_name,
        "test_item_name": sample.test_item_name,
        "sales_manager": sample.sales_manager,
        "stored_status": sample.stored_status,
    }
    if deleted_child_ids:
        snap["deleted_children_count"] = len(deleted_child_ids)
        snap["deleted_child_ids"] = deleted_child_ids
        snap["deleted_child_codes"] = deleted_child_codes
        snap["deleted_ids"] = [sample.id, *deleted_child_ids]

    quote_id_before = sample.quote_id
    deleted_study, p_orphans = _delete_sample_record(db, sample, cascade_study)
    orphan_files_to_unlink.extend(p_orphans)
    if deleted_study:
        deleted_studies_count += 1
    snap["deleted_linked_study"] = deleted_study
    snap["deleted_studies_count"] = deleted_studies_count

    if parent_id_before and parent_ref is not None:
        db.flush()
        _sync_parent_after_child_delete(db, parent_ref)
    elif quote_id_before:
        db.flush()
        orphan_files_to_unlink.extend(quote_service.cleanup_orphan_quotes(db, [quote_id_before]))

    if parent_id_before:
        reason = f"{current_user.full_name} ({current_user.username}): '{req_c}' talebine bağlı '{sample.requested_analysis or code}' alt çalışması silindi."
    elif deleted_child_ids:
        reason = f"{current_user.full_name} ({current_user.username}): '{code}' talebi ve bağlı {len(deleted_child_ids)} alt çalışma silindi."
    else:
        reason = f"{current_user.full_name} ({current_user.username}): '{code}' numune kaydı silindi."

    record_audit_event(
        db,
        user=current_user,
        entity_name="SampleRecord",
        entity_id=sample_id,
        action="DELETE_SAMPLE",
        study_code=code,
        request_code=req_c,
        category="DELETE",
        module="SAMPLES",
        old_values=snap,
        reason=reason,
    )
    db.commit()
    _unlink_orphan_uploads(orphan_files_to_unlink)
    return {
        "status": "success",
        "deleted_id": sample_id,
        "parent_sample_id": parent_id_before,
        "deleted_linked_study": deleted_study,
        "deleted_children_count": len(deleted_child_ids),
        "deleted_child_ids": deleted_child_ids,
        "deleted_studies_count": deleted_studies_count,
    }


@router.post("/{sample_id}/plan", summary="Numuneden Otomatik Taslak Takvim Oluştur / Yeniden Planla")
def plan_one(
    sample_id: int, payload: PlanIn, db: Session = Depends(get_db), current_user: User = Depends(require_samples_access)
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms["can_plan"]:
        raise HTTPException(status_code=403, detail="Takvim oluşturma yetkiniz yok (Plan Hazırlayan veya sistem yöneticisi gerekir).")
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    sample = _get_or_404(db, sample_id)
    if payload.start_date is None:
        raise HTTPException(status_code=422, detail="Deney başlangıç tarihi seçilmelidir.")
    candidate = ss.match_study_director(db, sample.study_director_name)
    if candidate is not None and has_role(candidate, UserRole.TFM):
        raise HTTPException(422, "Tesis Yöneticisi çalışmanın sorumlusu olarak atanamaz.")
    existing_study = ss.find_study(db, sample.study_code)
    is_sd_only_planner = (
        has_role(current_user, "STUDY_DIRECTOR")
        and not has_role(
            current_user,
            "SYSADMIN",
            "ADMIN",
            "GLP_LAB_MANAGER",
            "PLANNING_COORDINATOR",
            "TFM",
            "PLAN_PREPARER",
        )
    )
    if is_sd_only_planner:
        if existing_study is not None and existing_study.study_director_id and existing_study.study_director_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Çalışma Yöneticisi yalnızca kendisine atanmış çalışmalar için taslak plan oluşturabilir veya güncelleyebilir.",
            )
        if not (sample.study_director_name or "").strip():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bu numuneye henüz Çalışma Yöneticisi atanmamıştır; önce GLP Laboratuvar Müdürü atama yapmalıdır.",
            )
        matched_sd = ss.match_study_director(db, sample.study_director_name, include_inactive=True)
        if (matched_sd is not None and matched_sd.id != current_user.id) or (
            matched_sd is None and ss.norm_key(sample.study_director_name) != ss.norm_key(current_user.full_name)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bu numune başka bir Çalışma Yöneticisine atanmıştır; yalnızca atanan Çalışma Yöneticisi taslak plan hazırlayabilir.",
            )
    from app.api.v1.planning import _validate_sample_template_for_planning

    code = _validate_sample_template_for_planning(db, sample, existing_study, None)
    lab_ops.ensure_lab_ops_prerequisites_for_planning(db, sample)
    if existing_study is None:
        assign_sample_template(sample, code)
    try:
        plan = ss.plan_sample(db, sample, current_user, start_date=payload.start_date)
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    except UnknownProtocolError as ue:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(ue)) from ue
    except PermissionError as pe:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(pe))
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve))
    if payload.start_date is not None and sample.planned_start is not None:
        sample.experiment_start_date = sample.planned_start
        st_obj = ss.find_study(db, sample.study_code)
        if st_obj is not None:
            meta = dict(st_obj.dossier_metadata or {})
            meta["start_date_confirmed"] = True
            st_obj.dossier_metadata = meta
    out = sample_access.serialize_for_user(db, sample, perms)
    db.commit()
    return {"plan": plan, "sample": out}


@router.post("/{sample_id}/workflow/{step_no}", summary="İş Akışı Adımını Tamamla / Geri Al veya Onay İmzası At")
def workflow_action(
    sample_id: int,
    step_no: int,
    payload: WorkflowActionIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    rows = db.query(SampleRecord).filter_by(id=sample_id)
    # All steps share one JSON column. Serialize read/modify/write to retain simultaneous signatures.
    if db.get_bind().dialect.name == "sqlite":
        rows.update({SampleRecord.workflow: SampleRecord.workflow, SampleRecord.updated_at: SampleRecord.updated_at},
                    synchronize_session=False)
    sample = rows.with_for_update().populate_existing().one_or_none()
    if sample is None:
        raise HTTPException(404, "Numune / çalışma kaydı bulunamadı.")
    if (sample.parent_sample_id and step_no in ss.REQUEST_SHARED_STEPS) or (
        step_no not in ss.REQUEST_SHARED_STEPS and requested_tests.is_container_only(db, sample)
    ):
        raise HTTPException(409, "Bu adımı ait olduğu numune veya test kaydında açın.")
    if sample.confirmed_test and step_no not in ss.REQUEST_SHARED_STEPS:
        _, resolution = resolve_sample_document_state(db, sample)
        if not resolution["can_plan"]:
            raise HTTPException(409, resolution["reason"])
    perms = sample_access.tracking_permissions(current_user)
    step_perms = sample_access.permissions_for_step(
        sample_access.permissions_for_sample(db, sample, perms), step_no
    )
    step_def = next((s for s in WORKFLOW_STEPS if s["no"] == step_no), None)
    if step_def is None:
        raise HTTPException(status_code=404, detail="Geçersiz iş akışı adımı.")

    linked_study = ss.find_study(db, sample.study_code)
    proto_code = (
        (linked_study.template_code if linked_study and linked_study.template_code else None)
        or sample.template_code
        or infer_sample_template_code(sample.requested_analysis)
    )
    proto_ver = (linked_study.template_version if linked_study else None) or sample.template_version
    sample_proto = resolve_protocol(proto_code, template_version=proto_ver) if proto_code else resolve_protocol(None)

    if step_no in (2, 3) and not sample_proto.capabilities.get("uses_animals", True):
        raise ProtocolReadinessError(
            code="PROTOCOL_WORKFLOW_STEP_NOT_APPLICABLE",
            message=f"{sample_proto.standard} in vitro bir testtir; '{step_def['title']}' adımı hayvanlı testler içindir ve bu çalışma için uygulanmaz.",
            capability="uses_animals",
            readiness=build_readiness_payload(sample_proto.template_code, template_version=sample_proto.template_version, capability="uses_animals"),
            status_code=409,
        ).to_http_exception()
    if step_no == 6 and not sample_proto.capabilities.get("sample_workflow_plan_sign", False):
        try:
            require_protocol_capability(
                sample_proto.template_code,
                "sample_workflow_plan_sign",
                template_version=sample_proto.template_version,
                action_label="Resmî Study Plan imzası",
                status_code=409,
            )
        except ProtocolReadinessError as pre:
            raise pre.to_http_exception() from pre
    if step_no == 11 and not sample_proto.capabilities.get("sample_workflow_final_sign", False):
        try:
            require_protocol_capability(
                sample_proto.template_code,
                "sample_workflow_final_sign",
                template_version=sample_proto.template_version,
                action_label="Final rapor imzası ve gönderimi",
                status_code=409,
            )
        except ProtocolReadinessError as pre:
            raise pre.to_http_exception() from pre

    # Rev.02 bypass guards on legacy workflow steps 3, 9, 11 (Emine-only animal RBAC enforced universally on step 3!)
    root_ship_wf = db.get(SampleShipment, sample.parent_sample_id or sample.id)
    rev02_enforced_wf = sales_ops.is_rev02_enforced(sample, root_ship_wf)
    if step_no == 3:
        if not has_capability(current_user, "lab.animal_order_manage"):
            raise HTTPException(
                status_code=403,
                detail="Hayvan siparişi ve teslimatı yalnızca GLP Laboratuvar Müdürü (Emine) ve SYSADMIN yetkisindedir.",
            )
        if rev02_enforced_wf:
            raise HTTPException(
                status_code=409,
                detail="Rev.02 kayıtlarında hayvan siparişi ve teslim belgeleri (3+1) Laboratuvar İş Akışı Adım 13 üzerinden yönetilir.",
            )
    if step_no == 9 and rev02_enforced_wf:
        raise HTTPException(
            status_code=409,
            detail="Rev.02 kayıtlarında taslak rapor gönderimi ödeme kontrolü ile Laboratuvar İş Akışı Adım 15 üzerinden yürütülür.",
        )
    if step_no == 11 and rev02_enforced_wf:
        raise HTTPException(
            status_code=409,
            detail="Rev.02 kayıtlarında final rapor onayları (SD+TBY+QA) ve gönderimi Laboratuvar İş Akışı Adım 16 üzerinden yürütülür.",
        )

    wf = copy.deepcopy(sample.workflow or {})
    state = wf.get(str(step_no), {})
    now = datetime.utcnow().isoformat(timespec="seconds")
    action = (payload.action or "").lower()

    if step_def["kind"] == "approval":
        key = (payload.approver or "").upper()
        if key not in APPROVAL_ROLES:
            raise HTTPException(status_code=422, detail="Onaylayan rol belirtilmeli: CY, KG veya TBY.")
        if key not in step_perms["approval_roles"]:
            raise HTTPException(
                status_code=403,
                detail=f"{APPROVAL_ROLES[key]['full']} onayını yalnızca ilgili rol ({APPROVAL_ROLES[key]['label']}) verebilir.",
            )
        approvals = dict(state.get("approvals") or {})
        if action == "sign":
            if step_no == 6:
                existing = approvals.get(key) or {}
                if existing.get("by_username") == current_user.username:
                    return sample_access.serialize_for_user(db, sample, perms, sync_schedule_dates=False)
                if existing:
                    raise HTTPException(409, "Bu imza zaten kayıtlı.")
                if any((approvals.get(k) or {}).get("by_username") == current_user.username for k in PLAN_SIGNERS if k != key):
                    raise HTTPException(409, "Çalışma Yöneticisi ve Kalite Güvence iki ayrı kişi olarak imzalamalıdır.")
            approvals[key] = {"by": current_user.full_name, "by_username": current_user.username, "at": now}
        elif action == "revoke":
            prev = approvals.get(key)
            if step_no == 6 and not prev:
                return sample_access.serialize_for_user(db, sample, perms, sync_schedule_dates=False)
            if prev and prev.get("by_username") not in (None, current_user.username) and not has_role(current_user, "SYSADMIN", "ADMIN"):
                raise HTTPException(status_code=403, detail="Onayı yalnızca onaylayan kişi veya SYSADMIN geri alabilir.")
            approvals.pop(key, None)
        else:
            raise HTTPException(status_code=422, detail="Onay adımları için action 'sign' veya 'revoke' olmalıdır.")
        wf[str(step_no)] = {"approvals": approvals}
        if step_no == 6:
            wf["6"]["done"] = all(approvals.get(k) for k in PLAN_SIGNERS)
        elif step_no == 11:
            all_final_signed = all(approvals.get(k) for k in APPROVAL_ROLES)
            wf["11"]["done"] = all_final_signed
            rd = dict(wf.get("_report_delivery") or {})
            if all_final_signed:
                sent_day = ss.facility_today()
                rd["final_sent_date"] = sent_day.isoformat()
                rd["final_delivery_source"] = "workflow"
                sample.final_report_date = sent_day
                wf["11"].pop("undone", None)
                wf.pop("_manual_status_override", None)
                sample.stored_status = "COMPLETED"
            elif action == "revoke":
                rd.pop("final_sent_date", None)
                rd.pop("final_delivery_source", None)
                sample.final_report_date = None
                wf["11"]["undone"] = True
            if rd:
                wf["_report_delivery"] = rd
            else:
                wf.pop("_report_delivery", None)
    else:
        if step_no not in step_perms["workflow_steps"]:
            raise HTTPException(status_code=403, detail=f"'{step_def['title']}' adımını yalnızca {step_def['owner']} güncelleyebilir.")
        if step_no == 4 and sample.lab_arrival_date:
            raise HTTPException(status_code=409, detail="Laboratuvara geliş tarihi girildiği için bu adım otomatik tamamlandı.")
        if step_no == 3:
            from app.services.animal_order import transition_animal_order
            updated = transition_animal_order(state, payload, current_user)
            if updated == state:
                return sample_access.serialize_for_user(db, sample, perms, sync_schedule_dates=False)
            wf["3"] = updated
        elif action == "complete":
            if step_no == 9:
                today = ss.facility_today()
                delivered_day = payload.delivered_date or today
                if delivered_day > today:
                    raise HTTPException(
                        status_code=422,
                        detail="İleri bir tarih gerçekleşen gönderim olarak kaydedilemez; lütfen 'Planlanan gönderim' alanını kullanın.",
                    )
                study_obj = ss.find_study(db, sample.study_code)
                cur_report = ss.resolve_report_delivery_state(db, sample, study_obj, today=today)
                rd = dict(wf.get("_report_delivery") or {})
                if cur_report["draft_due_date"] is not None and not rd.get("draft_due_date"):
                    rd["draft_due_date"] = cur_report["draft_due_date"].isoformat()
                    rd["draft_due_source"] = cur_report.get("draft_due_source") or "system"
                rd["draft_delivered_date"] = delivered_day.isoformat()
                rd["draft_delivery_source"] = "workflow"
                wf["_report_delivery"] = rd
                sample.draft_report_date = delivered_day
            wf[str(step_no)] = {"done": True, "done_by": current_user.full_name, "done_at": now}
        elif action == "undo":
            wf[str(step_no)] = {"done": False, "undone": True} if step_no == 9 else {"done": False}
            if step_no == 9:
                rd = dict(wf.get("_report_delivery") or {})
                rd.pop("draft_delivered_date", None)
                rd.pop("draft_delivery_source", None)
                preserved_due = ss.parse_date_any(rd.get("draft_due_date"))
                if rd:
                    wf["_report_delivery"] = rd
                else:
                    wf.pop("_report_delivery", None)
                if preserved_due is not None:
                    sample.draft_report_date = preserved_due
                elif sample.draft_report_date and (wf.get("_excel_source") or {}).get("draft_report_date") is None:
                    sample.draft_report_date = None
        else:
            raise HTTPException(status_code=422, detail="action 'complete' veya 'undo' olmalıdır.")

    sample.workflow = wf
    db.add(
        AuditLog(
            user_id=current_user.id, entity_name="SampleRecord", entity_id=sample.id, action="SAMPLE_WORKFLOW_STEP",
            new_values={"step": step_no, "action": action, "approver": payload.approver},
            reason=f"{current_user.full_name} ({perms['role']}): '{sample.study_code}' — adım {step_no} '{step_def['title']}' → {action}.",
        )
    )
    db.flush()
    out = sample_access.serialize_for_user(db, sample, perms, sync_schedule_dates=(step_no != 3))
    db.commit()
    return out


def _dossier_docs(db: Session, sample: SampleRecord) -> List[Document]:
    return (
        db.query(Document)
        .filter(Document.dossier_key == sample.study_code)
        .order_by(Document.uploaded_at.desc(), Document.id.desc())
        .all()
    )


def _doc_row(d: Document) -> Dict[str, Any]:
    return {
        "id": d.id,
        "filename": d.original_filename,
        "status": d.status,
        "category": d.doc_category,
        "category_label": d.doc_category_label,
        "extraction_method": d.extraction_method,
        "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
        "error": d.error_message,
    }


@router.get("/{sample_id}/documents", summary="Çalışma Klasöründeki (TIIS / CoA / FM.083) Belgeleri Listele")
def list_sample_documents(
    sample_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_samples_access)
):
    sample = _get_or_404(db, sample_id)
    vis_flags = redaction.visibility_flags(current_user)
    return {
        "dossier_key": sample.study_code,
        "documents": [
            _doc_row(d) for d in _dossier_docs(db, sample)
            if not redaction.is_doc_blocked(d.doc_category, vis_flags)
        ],
    }


@router.get("/{sample_id}/documents/{document_id}/source", summary="Test teyidi için kaynak belgeyi indir")
def download_tiis_test_source(
    sample_id: int,
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    if not sample_access.tracking_permissions(current_user)["can_upload_documents"]:
        raise HTTPException(403, "Kaynak belgeyi inceleme yetkiniz yok.")
    sample = _get_or_404(db, sample_id)
    doc = db.query(Document).filter_by(id=document_id, dossier_key=sample.study_code).one_or_none()
    if doc is None or (doc.extracted_data or {}).get("doc_category") != "TIIS_FORM":
        raise HTTPException(404, "TIIS kaynak belgesi bulunamadı.")
    root = Path(settings.UPLOAD_DIR).resolve()
    source = (root / doc.stored_filename).resolve()
    if source.parent != root or not source.is_file():
        raise HTTPException(404, "TIIS kaynak dosyası bulunamadı.")
    record_audit_event(
        db,
        user=current_user,
        entity_name="Document",
        entity_id=doc.id,
        action="EXPORT_DOCUMENT_DOWNLOAD",
        study_code=sample.official_study_code or sample.study_code,
        request_code=sample.intake_request_code,
        category="EXPORT",
        module="DOCUMENTS",
        new_values={"filename": doc.original_filename, "document_id": doc.id, "source": "tiis_source"},
        reason=f"{current_user.full_name}: '{sample.display_study_code}' TIIS kaynak belgesi indirildi ({doc.original_filename}).",
    )
    db.commit()
    return FileResponse(source, filename=doc.original_filename, media_type="application/octet-stream")


@router.post("/{sample_id}/documents/{document_id}/test-review", summary="Okunaksız TIIS kutucuğunu teyit et")
def review_tiis_test_mark(
    sample_id: int,
    document_id: int,
    payload: TiisTestReviewIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms["can_upload_documents"]:
        raise HTTPException(403, "TIIS kutucuklarını teyit etme yetkiniz yok.")
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(422, "Teyit gerekçesi girin.")

    sample = _get_or_404(db, sample_id)
    row = db.query(Document).filter_by(id=document_id, dossier_key=sample.study_code)
    # SQLite uses a write lock for the read/modify/write of the review JSON.
    if db.get_bind().dialect.name == "sqlite":
        row.update({Document.status: Document.status}, synchronize_session=False)
    doc = row.with_for_update().populate_existing().one_or_none()
    if doc is None:
        raise HTTPException(404, "TIIS kaynak belgesi bulunamadı.")

    docs = _dossier_docs(db, sample)
    tests, _ = tcm.extract_authoritative_dossier_tests(docs)
    match = next((test for test in tests if test["source_doc_id"] == doc.id
                  and test.get("review_id") == payload.review_id and test.get("mark_status") == "UNCLEAR"), None)
    if match is None:
        raise HTTPException(409, "Bu kutucuk güncel belgede teyit beklemiyor. Kaydı yenileyin.")

    extracted = dict(doc.extracted_data)
    reviews = dict(extracted.get("tiis_test_reviews") or {})
    reviews[payload.review_id] = {
        "mark_status": payload.mark_status,
        "reviewer": current_user.full_name,
        "reason": reason,
        "reviewed_at": datetime.utcnow().isoformat(timespec="seconds"),
    }
    doc.extracted_data = {**extracted, "tiis_test_reviews": reviews}
    db.add(AuditLog(
        user_id=current_user.id,
        entity_name="Document",
        entity_id=doc.id,
        action="TIIS_TEST_MARK_REVIEW",
        old_values={"mark_status": "UNCLEAR"},
        new_values={"review_id": payload.review_id, "mark_status": payload.mark_status,
                    "label": match["display_label"], "page": match["source_page"]},
        reason=reason,
    ))
    from app.api.v1.endpoints.documents import _resync_sample_after_document_change

    _resync_sample_after_document_change(db, sample.study_code)
    db.commit()
    return sample_access.serialize_for_user(db, sample, perms, sync_schedule_dates=False)


@router.post("/{sample_id}/documents", summary="Çekmeceden PDF Yükle (TIIS / CoA / MSDS / FM.083) ve OCR ile Boş Alanları Otomatik Doldur")
def upload_sample_documents(
    sample_id: int,
    files: List[UploadFile] = File(..., description="Bir veya birden fazla PDF / görüntü / Excel belgesi"),
    overwrite: bool = False,
    step_key: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_samples_access),
):
    perms = sample_access.tracking_permissions(current_user)
    if not perms["can_upload_documents"]:
        raise HTTPException(status_code=403, detail="Bu çalışmaya belge yükleme yetkiniz yok.")
    sample = _get_or_404(db, sample_id)
    if sample.parent_sample_id:
        raise HTTPException(409, "Ortak talep belgelerini ana numune kaydına yükleyin.")
    normalized_step = step_key.strip().upper() if step_key and step_key.strip() else None
    if normalized_step is not None and normalized_step != "02":
        raise HTTPException(422, f"Geçersiz belge yükleme adımı: {normalized_step}")
    is_step_02_upload = normalized_step == "02"
    if is_step_02_upload and not sales_ops.role_flags(current_user, perms)["sales"]:
        raise HTTPException(403, "Adım 02 teknik belge yükleme yetkisi yalnızca Satış Sorumlusu veya Sistem Yöneticisindedir.")
    ship_row = db.get(SampleShipment, sample.id)
    rev01 = (ship_row.data or {}).get("rev01") if (ship_row and isinstance(ship_row.data, dict)) else None
    if isinstance(rev01, dict):
        rev01 = sales_ops._normalize_rev01_v2(copy.deepcopy(rev01))
        if rev01.get("cancelled"):
            raise HTTPException(409, "İptal edilmiş çalışmaya belge yüklenemez.")
        prereq = sales_ops._step_prerequisite_error(rev01, "02")
        if prereq:
            raise HTTPException(409, prereq)
        if is_step_02_upload:
            post_err = sales_ops._step_post_lock_error(rev01, "02")
            if post_err:
                raise HTTPException(409, post_err)
    if not files:
        raise HTTPException(status_code=400, detail="En az bir dosya seçin.")

    label = f"{sample.study_code} — {sample.test_item_name or sample.requested_analysis or 'Numune Belgeleri'}"
    limit = settings.MAX_UPLOAD_MB * 1024 * 1024
    results: List[Dict[str, Any]] = []
    for f in files:
        raw_name = f.filename or ""
        name = os.path.basename(raw_name.replace("\\", "/")).strip()
        row: Dict[str, Any] = {"filename": name or raw_name, "ok": False}
        try:
            if not raw_name.strip():
                raise ValueError("Dosya adı eksik.")
            data = f.file.read(limit + 1)
            if not data:
                raise ValueError("Dosya boş.")
            if len(data) > limit:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"Dosya boyutu {settings.MAX_UPLOAD_MB} MB sınırını aşıyor.",
                )
            doc, err = di.ingest_document(db, data, raw_name, f.content_type, sample.study_code, label, current_user)
            row.update(_doc_row(doc))
            row["ok"] = err is None
            if err is not None:
                row["error"] = err.message
        except HTTPException:
            raise
        except ValueError as ve:
            row["error"] = str(ve)
        except Exception as exc:
            db.rollback()
            row["error"] = f"Beklenmeyen hata: {exc}"
        results.append(row)

    study = ss.find_study(db, sample.study_code)
    related = (
        db.query(SampleRecord)
        .filter(SampleRecord.test_item_code == sample.test_item_code, SampleRecord.id != sample.id,
                SampleRecord.parent_sample_id.is_(None))
        .all()
        if sample.test_item_code
        else []
    )
    autofill = di.apply_document_autofill(
        db,
        sample,
        _dossier_docs(db, sample),
        current_user,
        study,
        related,
        overwrite=overwrite,
        allow_empty_technical_fill=is_step_02_upload,
    )
    for shared_sample in (sample, *related):
        ss.sync_requested_test_shared_fields(db, shared_sample, ss.REQUEST_SHARED_FIELDS)
    db.commit()
    out = sample_access.serialize_for_user(db, sample, perms)
    db.commit()
    return {
        "documents": results,
        "ok_count": sum(1 for r in results if r["ok"]),
        "failed_count": sum(1 for r in results if not r["ok"]),
        "applied": autofill["applied"],
        "differences": autofill["differences"],
        "propagated_to": autofill["propagated_to"],
        "requested_tests": autofill.get("requested_tests", []),
        "template_resolution": autofill.get("template_resolution"),
        "sample": out,
    }


@router.get("/{sample_id}/study-plan-docx", summary="Satırın Verileriyle Doldurulmuş Resmi Study Plan (.docx) İndir")
def download_study_plan(
    sample_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_samples_access)
):
    if not has_capability(current_user, "studies.report_export", require_screen=False):
        raise HTTPException(status_code=403, detail="Çalışma planı / rapor Word belgesi indirme yetkiniz bulunmamaktadır.")
    sample = _get_or_404(db, sample_id)
    if sample.study_code_pending:
        raise HTTPException(409, "Önce Test Birim Yöneticisi çalışma kodunu atamalıdır.")
    perms = sample_access.tracking_permissions(current_user)
    study = ss.find_study(db, sample.study_code)
    has_ready_study = study is not None
    if not has_ready_study:
        raise HTTPException(
            status_code=409,
            detail="Önce deney başlangıcını ve Çalışma Yöneticisini seçerek plan oluşturun; belge indirmek planlama başlatmaz.",
        )
    try:
        docx_bytes = build_study_plan_for_study(db, study)
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    except UnknownProtocolError as ue:
        raise HTTPException(status_code=422, detail=str(ue)) from ue
    except ValueError as ve:
        raise HTTPException(status_code=409, detail=str(ve)) from ve
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", study.export_study_code)
    filename = f"GLP_Study_Plan_Draft_{safe}.docx"
    db.add(
        AuditLog(
            user_id=current_user.id, entity_name="Study", entity_id=study.id, action="EXPORT_STUDY_PLAN_DOCX",
            new_values={"study_code": study.study_code, "filename": filename, "source": "samples"},
            reason=f"{current_user.username}: Numune & Çalışma Takip ekranından '{study.study_code}' Study Plan (.docx) indirildi.",
        )
    )
    db.commit()
    return Response(
        content=docx_bytes,
        media_type=DOCX_MEDIA,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
