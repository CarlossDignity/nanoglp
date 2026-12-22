from datetime import date, datetime
from pathlib import Path
import re
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.audit_log import AuditLog
from app.models.raw_data_verification import RawScanBatch
from app.models.sample import SampleRecord
from app.models.study import Study
from app.models.user import User
from app.services.protocol_registry import (
    ProtocolReadinessError,
    build_draft_report_for_study,
    require_protocol_capability,
)
from app.services import raw_data_verification as svc
from app.utils.security import get_current_user

router = APIRouter(
    prefix="/studies/{study_id}/raw-verification",
    tags=["Manuel Ham Veri & Tarama Doğrulama"],
)


class ManualEntryCreateInput(BaseModel):
    """Normal operatör girişi — istemciden kayıt/ölçüm tarihi veya cihaz saati kabul etmez."""

    form_code: str = Field("FM084", max_length=40)
    page_key: str = Field(..., min_length=1, max_length=80)
    row_key: str = Field(..., min_length=1, max_length=80)
    field_key: str = Field(..., min_length=1, max_length=80)
    raw_value: str = Field(..., min_length=1, max_length=255)
    unit: Optional[str] = Field(None, max_length=32)
    step_id: Optional[int] = None


class BatchManualEntryRowInput(BaseModel):
    page_key: Optional[str] = Field(None, max_length=80)
    row_key: str = Field(..., min_length=1, max_length=80)
    field_key: str = Field(..., min_length=1, max_length=80)
    raw_value: Optional[str] = Field("", max_length=255)
    unit: Optional[str] = Field(None, max_length=32)
    expected_version: Optional[int] = Field(None, ge=1)
    reason: Optional[str] = Field(None, max_length=1000)


class BatchManualEntriesInput(BaseModel):
    form_code: str = Field("FM084", max_length=40)
    page_key: Optional[str] = Field(None, max_length=80)
    step_id: Optional[int] = None
    items: list[BatchManualEntryRowInput] = Field(..., min_length=1, max_length=200)


class ManualEntryCorrectionInput(BaseModel):
    expected_version: int = Field(..., ge=1)
    new_value: str = Field(..., min_length=1, max_length=255)
    new_unit: Optional[str] = Field(None, max_length=32)
    reason: str = Field(..., min_length=3, max_length=1000)
    source_scan_batch_id: Optional[int] = None
    source_pdf_page: Optional[int] = None


class DateEvidenceAmendInput(BaseModel):
    observed_date: date
    observed_at: Optional[datetime] = None
    reason: str = Field(..., min_length=3, max_length=1000)


class ReviewDecisionInput(BaseModel):
    form_code: str = Field("FM084", max_length=40)
    page_key: str = Field(..., min_length=1, max_length=80)
    row_key: str = Field(..., min_length=1, max_length=80)
    field_key: str = Field(..., min_length=1, max_length=80)
    decision: str = Field(..., min_length=3, max_length=40)
    reason: str = Field("", max_length=1000)
    expected_manual_version_id: Optional[int] = None
    expected_manual_version: Optional[int] = Field(None, ge=1)
    expected_scan_page_id: Optional[int] = None
    expected_scan_batch_id: Optional[int] = None


class SharedSourceLinkInput(BaseModel):
    form_code: str = Field(..., max_length=40)
    source_scope: str = Field(..., max_length=40)
    source_reference: str = Field(..., min_length=2, max_length=160)
    source_study_id: Optional[int] = None
    source_document_id: Optional[int] = None
    verified_summary: Optional[dict[str, Any]] = None


class CustomerDraftApprovalInput(BaseModel):
    customer_approver_name: str = Field(..., min_length=2, max_length=150)
    customer_approval_ref: str = Field(..., min_length=2, max_length=255)
    notes: str = Field("", max_length=1000)


class FinalReportApproveInput(BaseModel):
    reason: str = Field("Tüm uygulanabilir formlar, destek belgeleri ve müşteri taslak onayı doğrulandı.", max_length=1000)
    require_customer_approval: bool = True
    include_supporting_check: bool = True


def _get_study_or_404(db: Session, study_id: int) -> Study:
    study = db.get(Study, study_id)
    if not study:
        raise HTTPException(status_code=404, detail="Çalışma bulunamadı.")
    return study


def _raise_service_error(exc: svc.VerificationServiceError) -> None:
    detail: Any = exc.detail_payload if exc.detail_payload is not None else exc.message
    raise HTTPException(status_code=exc.status_code, detail=detail)


@router.get("/templates", summary="Çalışmaya Uygulanabilir Ham Veri Form Şablonları")
def api_list_templates(
    study_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        svc.authorize_study_access(db, study, current_user, action="READ")
        return {
            "profile": svc.get_study_form_profile(study),
            "templates": svc.list_form_templates(study),
        }
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.get("/overview", summary="Çalışma Ham Veriler ve Rapor Hazırlık Özeti")
def api_get_overview(
    study_id: int,
    include_supporting_check: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        svc.authorize_study_access(db, study, current_user, action="READ")
        overview = svc.build_study_report_readiness(db, study, include_supporting_check=include_supporting_check)
        if study.template_code in {"ISO_10993_11_ACUTE", "ISO_10993_10_SENS"}:
            from sqlalchemy import or_

            overview["linked_sample_id"] = (
                db.query(SampleRecord.id)
                .filter(
                    or_(
                        SampleRecord.study_code == study.study_code,
                        SampleRecord.official_study_code == study.study_code,
                    )
                )
                .scalar()
            )
        return overview
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.get("/review-queue", summary="İnceleme Bekleyenler (Uyuşmazlıklar Öncelikli, Form/Sayfa Gruplu)")
def api_get_review_queue(
    study_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        svc.authorize_study_access(db, study, current_user, action="REVIEW")
        return svc.build_reviewer_queue(db, study)
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.get("/workspace", summary="Form Bazlı Manuel Veri & Tarama Çalışma Alanı")
def api_get_workspace(
    study_id: int,
    form_code: str = Query("FM084"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        svc.authorize_study_access(db, study, current_user, action="READ")
        return svc.build_verification_workspace(db, study, form_code=form_code)
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.post("/manual-entries", status_code=201, summary="Tek Alan Manuel Ham Veri Girişi Oluştur")
def api_create_manual_entry(
    study_id: int,
    payload: ManualEntryCreateInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        entry = svc.create_manual_entry(
            db,
            study,
            current_user,
            form_code=payload.form_code,
            page_key=payload.page_key,
            row_key=payload.row_key,
            field_key=payload.field_key,
            raw_value=payload.raw_value,
            unit=payload.unit,
            step_id=payload.step_id,
        )
        from app.services.raw_data_notifications import invalidate_compliance_sync_cache
        invalidate_compliance_sync_cache()
        ws = svc.build_verification_workspace(db, study, form_code=payload.form_code)
        return {
            "entry_id": entry.id,
            "current_version": entry.current_version,
            "value": entry.current_value,
            "unit": entry.current_unit,
            "planned_date": entry.expected_date.isoformat() if entry.expected_date else None,
            "observed_date": entry.observed_date.isoformat() if entry.observed_date else None,
            "recorded_at": entry.recorded_at.isoformat() if entry.recorded_at else None,
            "facility_recorded_date": entry.facility_recorded_date.isoformat() if entry.facility_recorded_date else None,
            "is_late": entry.is_late,
            "delay_days": entry.delay_days,
            "workspace": ws,
        }
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.post("/manual-entries/batch", summary="Çok Satırlı Manuel Form Kaydetme (Kısmi Kayıt Destekli)")
def api_batch_save_manual_entries(
    study_id: int,
    payload: BatchManualEntriesInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        result = svc.batch_save_manual_entries(
            db,
            study,
            current_user,
            form_code=payload.form_code,
            page_key=payload.page_key,
            step_id=payload.step_id,
            items=[it.model_dump() for it in payload.items],
        )
        from app.services.raw_data_notifications import invalidate_compliance_sync_cache
        invalidate_compliance_sync_cache()
        result["workspace"] = svc.build_verification_workspace(db, study, form_code=payload.form_code)
        return result
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.post("/manual-entries/{entry_id}/corrections", summary="Gerekçeli Sürümlü Manuel Veri Düzeltmesi")
def api_correct_manual_entry(
    study_id: int,
    entry_id: int,
    payload: ManualEntryCorrectionInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        entry = svc.correct_manual_entry(
            db,
            study,
            entry_id,
            current_user,
            expected_version=payload.expected_version,
            new_value=payload.new_value,
            new_unit=payload.new_unit,
            reason=payload.reason,
            source_scan_batch_id=payload.source_scan_batch_id,
            source_pdf_page=payload.source_pdf_page,
        )
        ws = svc.build_verification_workspace(db, study, form_code=entry.form_code)
        return {
            "entry_id": entry.id,
            "current_version": entry.current_version,
            "value": entry.current_value,
            "unit": entry.current_unit,
            "workspace": ws,
        }
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.post("/manual-entries/{entry_id}/date-evidence", summary="Yetkili Gerekçeli Tarih Kanıtı Güncellemesi")
def api_amend_date_evidence(
    study_id: int,
    entry_id: int,
    payload: DateEvidenceAmendInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        entry = svc.amend_entry_date_evidence(
            db,
            study,
            entry_id,
            current_user,
            observed_date=payload.observed_date,
            observed_at=payload.observed_at,
            reason=payload.reason,
        )
        return {
            "entry_id": entry.id,
            "observed_date": entry.observed_date.isoformat() if entry.observed_date else None,
            "observed_date_source": entry.observed_date_source,
            "first_recorded_at": entry.first_recorded_at.isoformat() if entry.first_recorded_at else None,
            "is_late": entry.is_late,
            "delay_days": entry.delay_days,
        }
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.post("/scan-batches", summary="Tek veya Çok Sayfalı PDF Tarama Yükle (Sayfa Bazlı Birikim & SHA-256 İdempotent)")
async def api_upload_scan_batch(
    study_id: int,
    file: UploadFile = File(...),
    form_code: str = Form("FM084"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=422, detail="Yüklenen PDF dosyası boş.")

    filename = file.filename or "scan.pdf"
    if not filename.lower().endswith(".pdf") and not pdf_bytes.startswith(b"%PDF"):
        raise HTTPException(status_code=422, detail="Yalnızca PDF dosyaları kabul edilir.")

    try:
        batch, idempotent_replay = svc.ingest_scan_batch(
            db,
            study,
            current_user,
            form_code=form_code,
            filename=filename,
            pdf_bytes=pdf_bytes,
        )
        from app.services.raw_data_notifications import invalidate_compliance_sync_cache
        invalidate_compliance_sync_cache()
        ws = svc.build_verification_workspace(db, study, form_code=form_code)
        return {
            "batch_id": batch.id,
            "scan_version": batch.scan_version,
            "filename": batch.filename,
            "sha256": batch.sha256,
            "page_count": batch.page_count,
            "ocr_status": batch.ocr_status,
            "ocr_error_message": batch.ocr_error_message,
            "idempotent_replay": idempotent_replay,
            "workspace": ws,
        }
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.post("/scan-batches/{batch_id}/retry-ocr", summary="Kayıtlı Tarama PDF'sini Aynı Dosya ve Sürüm Üzerinden OCR ile Yeniden İşle")
def api_retry_scan_batch_ocr(
    study_id: int,
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        batch = svc.retry_scan_batch_ocr(
            db,
            study,
            batch_id,
            current_user,
        )
        from app.services.raw_data_notifications import invalidate_compliance_sync_cache
        invalidate_compliance_sync_cache()
        ws = svc.build_verification_workspace(db, study, form_code=batch.form_code)
        overview = svc.build_study_report_readiness(db, study, include_supporting_check=True)
        return {
            "batch_id": batch.id,
            "form_code": batch.form_code,
            "scan_version": batch.scan_version,
            "filename": batch.filename,
            "sha256": batch.sha256,
            "page_count": batch.page_count,
            "ocr_status": batch.ocr_status,
            "ocr_error_message": batch.ocr_error_message,
            "workspace": ws,
            "overview": overview,
        }
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.get("/scan-batches/{batch_id}/pdf", summary="Yüklenen Tarama PDF Sürümünü Görüntüle")
def api_get_scan_batch_pdf(
    study_id: int,
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        svc.authorize_study_access(db, study, current_user, action="READ")
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)

    batch = (
        db.query(RawScanBatch)
        .filter(RawScanBatch.id == batch_id, RawScanBatch.study_id == study_id)
        .first()
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Tarama sürümü bulunamadı.")
    path = Path(batch.file_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="PDF dosyası diskte bulunamadı.")
    from app.services.audit_trail import record_audit_event

    sc = getattr(study, "official_study_code", None) or study.study_code
    record_audit_event(
        db,
        user=current_user,
        entity_name="RawScanBatch",
        entity_id=batch.id,
        action="EXPORT_DOCUMENT_DOWNLOAD",
        study_code=sc,
        category="EXPORT",
        module="RAW_DATA",
        new_values={"filename": batch.filename, "form_code": batch.form_code, "kind": "raw_scan_batch_pdf", "study_id": study.id},
        reason=f"{current_user.full_name} ({current_user.username}): '{sc}' ham veri tarama PDF'i indirildi ({batch.filename}).",
    )
    db.commit()
    return Response(
        content=path.read_bytes(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{batch.filename}"'},
    )


@router.get("/scan-batches/{batch_id}/pages/{page_no}/image", summary="PDF Sayfasını PNG Önizleme Olarak Döner")
def api_get_scan_page_image(
    study_id: int,
    batch_id: int,
    page_no: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        svc.authorize_study_access(db, study, current_user, action="READ")
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)

    batch = (
        db.query(RawScanBatch)
        .filter(RawScanBatch.id == batch_id, RawScanBatch.study_id == study_id)
        .first()
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Tarama sürümü bulunamadı.")
    path = Path(batch.file_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="PDF dosyası diskte bulunamadı.")
    try:
        import fitz

        with fitz.open(str(path)) as doc:
            if page_no < 1 or page_no > len(doc):
                raise HTTPException(status_code=404, detail=f"Sayfa bulunamadı: {page_no}")
            page = doc[page_no - 1]
            pix = page.get_pixmap(dpi=150)
            return Response(content=pix.tobytes("png"), media_type="image/png")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"PDF sayfası görüntüye dönüştürülemedi: {exc}") from exc


@router.post("/reviews", summary="Yetkili İkinci Kişi Doğrulama / İade / Yeniden Tarama Kararı (Sürüm Kilitli)")
def api_submit_review(
    study_id: int,
    payload: ReviewDecisionInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        verif = svc.submit_verification_decision(
            db,
            study,
            current_user,
            form_code=payload.form_code,
            page_key=payload.page_key,
            row_key=payload.row_key,
            field_key=payload.field_key,
            decision=payload.decision,
            reason=payload.reason,
            expected_manual_version_id=payload.expected_manual_version_id,
            expected_manual_version=payload.expected_manual_version,
            expected_scan_page_id=payload.expected_scan_page_id,
            expected_scan_batch_id=payload.expected_scan_batch_id,
        )
        ws = svc.build_verification_workspace(db, study, form_code=payload.form_code)
        return {
            "verification_id": verif.id,
            "decision": verif.decision,
            "is_active": verif.is_active,
            "workspace": ws,
        }
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.post("/shared-sources", summary="Doğrulanmış Ortak Kaynak Bağla (FM.024 Oda / FM.083 Kabul)")
def api_link_shared_source(
    study_id: int,
    payload: SharedSourceLinkInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        svc.authorize_study_access(db, study, current_user, action="LINK_SHARED")
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)
    try:
        require_protocol_capability(study, "shared_sources", action_label="Ortak kaynak bağlama", status_code=409)
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    try:
        link = svc.link_shared_source(
            db,
            study,
            current_user,
            form_code=payload.form_code,
            source_scope=payload.source_scope,
            source_reference=payload.source_reference,
            verified_summary=payload.verified_summary,
            source_study_id=payload.source_study_id,
            source_document_id=payload.source_document_id,
        )
        return {
            "link_id": link.id,
            "form_code": link.form_code,
            "source_scope": link.source_scope,
            "source_reference": link.source_reference,
            "overview": svc.build_study_report_readiness(db, study),
        }
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.get("/report-traceability", summary="Rapor Alanı → Doğrulanan Manuel Sürüm → PDF Sayfası İzlenebilirliği")
def api_get_report_traceability(
    study_id: int,
    form_code: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        svc.authorize_study_access(db, study, current_user, action="READ")
        return svc.build_report_traceability(db, study, form_code=form_code)
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.get("/draft-report", summary="Birleşik Taslak Rapor (.docx) İndir")
def api_download_unified_draft_report(
    study_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.utils.security import has_capability
    if not has_capability(current_user, "studies.report_export", require_screen=False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Taslak / Final Word raporu indirme yetkiniz bulunmamaktadır.",
        )
    study = _get_study_or_404(db, study_id)
    try:
        svc.authorize_study_access(db, study, current_user, action="READ")
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)

    try:
        require_protocol_capability(
            study,
            "draft_report_docx",
            action_label="Taslak rapor (Draft Report) alma",
            status_code=409,
        )
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre

    try:
        svc.enforce_raw_data_and_scan_complete(db, study, action_label="Taslak rapor (Draft Report) alma")
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)

    try:
        blob = build_draft_report_for_study(db, study)
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    db.add(
        AuditLog(
            user_id=current_user.id,
            user_email=current_user.email,
            entity_name="Study",
            entity_id=study.id,
            action="UNIFIED_DRAFT_REPORT_EXPORT",
            new_values={"study_id": study_id, "study_code": study.study_code},
        )
    )
    db.commit()
    code = re.sub(r"[^A-Za-z0-9_.-]+", "_", study.export_study_code)
    return Response(
        blob,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{code}_Draft_Report.docx"'},
    )


@router.post("/draft-approvals", summary="Müşteri / Sponsor Taslak Onayı Kaydet (İç Doğrulamadan Ayrı)")
def api_record_customer_draft_approval(
    study_id: int,
    payload: CustomerDraftApprovalInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        svc.authorize_study_access(db, study, current_user, action="REPORT_RELEASE")
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)
    try:
        require_protocol_capability(study, "customer_draft_approval", action_label="Müşteri taslak onayı", status_code=409)
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    from app.models.sample import SampleRecord, SampleShipment
    from app.services import sales_ops_workflow as _sales_ops

    linked_sample = db.query(SampleRecord).filter(SampleRecord.study_code == study.study_code).first()
    if linked_sample is not None:
        root_ship = db.get(SampleShipment, linked_sample.parent_sample_id or linked_sample.id)
        if _sales_ops.is_rev02_enforced(linked_sample, root_ship):
            pay_ok, pay_reason = _sales_ops.is_root_payment_completed(db, linked_sample)
            if not pay_ok:
                raise HTTPException(status_code=409, detail=pay_reason)
            dr = (((linked_sample.workflow or {}).get("lab_rev02") or {}).get("draft_report") or {})
            if not dr.get("sent") or not dr.get("file"):
                raise HTTPException(
                    status_code=409,
                    detail="Rev.02 kayıtlarında müşteri taslak onayı, Adım 15A taslak gönderimi ve Adım 15B onay belgesi yüklemesi tamamlanmadan kaydedilemez.",
                )
    try:
        rec = svc.record_customer_draft_approval(
            db,
            study,
            current_user,
            customer_approver_name=payload.customer_approver_name,
            customer_approval_ref=payload.customer_approval_ref,
            notes=payload.notes,
        )
        return {
            "draft_approval_id": rec.id,
            "draft_version": rec.draft_version,
            "draft_fingerprint": rec.draft_fingerprint,
            "customer_approver_name": rec.customer_approver_name,
            "customer_approval_ref": rec.customer_approval_ref,
            "customer_approved_at": rec.customer_approved_at.isoformat() if rec.customer_approved_at else None,
            "overview": svc.build_study_report_readiness(db, study, include_supporting_check=True),
        }
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)


@router.post("/final-report-approve", summary="Nihai Rapor Serbest Bırakma Kapısı (Tüm Formlar + Müşteri Taslak Onayı)")
def api_approve_final_report(
    study_id: int,
    payload: FinalReportApproveInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    study = _get_study_or_404(db, study_id)
    try:
        svc.authorize_study_access(db, study, current_user, action="REPORT_RELEASE")
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)
    try:
        require_protocol_capability(study, "final_report_release", action_label="Nihai rapor serbest bırakma", status_code=409)
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    from app.models.sample import SampleRecord, SampleShipment
    from app.services import sales_ops_workflow as _sales_ops

    linked_sample = db.query(SampleRecord).filter(SampleRecord.study_code == study.study_code).first()
    if linked_sample is not None:
        root_ship = db.get(SampleShipment, linked_sample.parent_sample_id or linked_sample.id)
        if _sales_ops.is_rev02_enforced(linked_sample, root_ship):
            lab_r = (linked_sample.workflow or {}).get("lab_rev02") or {}
            dr = lab_r.get("draft_report") or {}
            if not (dr.get("sent") and dr.get("customer_approved")):
                raise HTTPException(
                    status_code=409,
                    detail="Rev.02 kayıtlarında nihai rapor onayı öncesinde Adım 15 (Taslak Rapor Gönderimi & Müşteri Onayı) tamamlanmalıdır.",
                )
            fr_sigs = (lab_r.get("final_report") or {}).get("signatures") or {}
            if not all(bool(fr_sigs.get(k)) for k in ("CY", "TBY", "KG")):
                raise HTTPException(
                    status_code=409,
                    detail="Rev.02 kayıtlarında nihai rapor serbest bırakılmadan önce Adım 16A'da SD, TBY ve QA onaylarının tamamı tamamlanmalıdır.",
                )
    try:
        approval = svc.approve_final_report(
            db,
            study,
            current_user,
            reason=payload.reason,
            require_customer_approval=payload.require_customer_approval,
            include_supporting_check=payload.include_supporting_check,
        )
        return {
            "approval_id": approval.id,
            "study_id": study.id,
            "draft_approval_id": approval.draft_approval_id,
            "draft_version": approval.draft_version,
            "draft_fingerprint": approval.draft_fingerprint,
            "approved_by_name": approval.approved_by_name,
            "approved_by_role": approval.approved_by_role,
            "approved_at": approval.approved_at.isoformat() if approval.approved_at else None,
            "reason": approval.reason,
            "traceability": approval.traceability_snapshot,
        }
    except svc.VerificationServiceError as exc:
        _raise_service_error(exc)
