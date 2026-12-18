from datetime import datetime, timezone
import hashlib
import re
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings
from app.database import get_db
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.study import Study
from app.models.user import User, UserRole, has_role
from app.services import fm084
from app.services import raw_forms, raw_data_verification
from app.services.document_parser import DocumentParsingError
from app.services.study_schedule import INTRACUTANEOUS_CODE
from app.services.templates import PILOT_TEMPLATE_UNAVAILABLE, is_pilot_template
from app.utils.file_security import validate_and_sanitize_upload
from app.utils.security import has_capability, require_management_read, require_management_write


router = APIRouter(prefix="/studies/{study_id}/fm084", tags=["FM.084 & Ham Veri Formları"])


class RowDecision(BaseModel):
    id: int = Field(gt=0)
    include: bool
    day: int | str | None = Field(None)
    date: str | None = Field(None, max_length=32)
    weight_g: str | None = Field(None, max_length=16)
    note: str = Field("", max_length=500)


class ReviewInput(BaseModel):
    rows: list[RowDecision] = Field(min_length=1, max_length=300)


class SdFieldEntryInput(BaseModel):
    field_key: str = Field(min_length=1, max_length=120)
    value: str = Field("", max_length=4000)
    basis: str = Field("", max_length=1000)
    status: str = Field("APPROVED", max_length=32)


class SdWorkspaceInput(BaseModel):
    entries: list[SdFieldEntryInput] = Field(min_length=1, max_length=50)


_ALLOWED_SD_FIELD_KEYS = {
    "sponsor_name",
    "sponsor_address",
    "intended_use_en",
    "test_item_storage_condition",
    "study_completion_date",
    "sd_signature_date",
    "sd_phone",
    "sd_email",
    "study_personnel_names",
    "positive_control_study_code",
    "positive_control_completion_date",
    "positive_control_mean_score",
    "positive_control_statement",
    "extract_usage_window",
    "dosing_clock_time",
    "prep_hours_before_dosing",
    "study_plan_amendment",
    "no_study_plan_amendments_confirmed",
    "study_deviations",
    "no_study_deviations_confirmed",
    "monitoring_scientist_name",
    "monitoring_scientist_email",
    "monitoring_scientist_phone",
    "water_analysis_applicable",
    "feed_analysis_applicable",
    "sd_mortality_clinical_interpretation",
    "sd_body_weight_interpretation",
    "sd_dermal_toxicological_interpretation",
    "sd_conclusion_verification",
}

_QA_ONLY_FIELD_KEYS = {"qa_inspections", "qa_signature_date", "qa_auditor_name"}
_TFM_ONLY_FIELD_KEYS = {"management_name", "tfm_name", "tfm_signature_date"}


def get_study(db: Session, study_id: int) -> Study:
    from app.services.protocol_registry import ProtocolReadinessError, require_protocol_capability

    study = db.get(Study, study_id)
    if not study:
        raise HTTPException(404, "Çalışma bulunamadı.")
    try:
        require_protocol_capability(
            study,
            "fm084_legacy_routes",
            action_label="FM.084 / İntrakütanöz ham veri akışı",
            status_code=422,
        )
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    return study


def require_form_writer(
    study_id: int, db: Session = Depends(get_db), user: User = Depends(require_management_write)
) -> User:
    study = get_study(db, study_id)
    try:
        raw_data_verification.authorize_study_access(db, study, user, action="MANUAL_ENTRY")
    except raw_data_verification.VerificationServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return user


def source_query(db: Session, study_id: int):
    return db.query(Document).filter(
        Document.dossier_key == f"RAW-FM084:{study_id}", Document.doc_category == fm084.CATEGORY,
    )


def preview(doc: Document, db: Session | None = None, study: Study | None = None) -> dict:
    data = doc.extracted_data or {}
    res = {
        "id": doc.id,
        "filename": doc.original_filename,
        "status": doc.status,
        "rows": data.get("rows") or [],
        "saved_decisions": data.get("saved_decisions") or [],
        "reviewed_rows": data.get("reviewed_rows") or [],
        "saved_at": data.get("saved_at"),
    }
    if db is not None and study is not None:
        res["report_sources"] = raw_forms.build_report_sources_status(db, study)
    return res


@router.get("/forms")
def get_study_raw_forms_status(
    study_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_management_read),
):
    study = get_study(db, study_id)
    return raw_forms.build_report_sources_status(db, study)


@router.post("/forms/{form_code}")
def upload_study_raw_form(
    study_id: int,
    form_code: str,
    file: UploadFile = File(...),
    force: bool = Query(False),
    db: Session = Depends(get_db),
    user: User = Depends(require_form_writer),
):
    study = get_study(db, study_id)
    limit = settings.MAX_UPLOAD_MB
    content = file.file.read(limit * 1024 * 1024 + 1)
    resolved_code = form_code.upper()
    allowed_exts = {"pdf", "doc", "docx"} if resolved_code in {"STUDY_PLAN", "AUTO"} else {"pdf"}
    filename, ext = validate_and_sanitize_upload(file.filename or "", content, allowed_exts, limit)

    if resolved_code == "AUTO":
        detected = raw_forms.detect_form_code_from_filename(filename)
        if not detected:
            raise HTTPException(422, "Dosya adından FM form türü belirlenemedi; listeden ilgili bölümü/formu seçin.")
        resolved_code = detected
    else:
        try:
            raw_forms.validate_raw_form_selection(resolved_code, filename, content)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    if resolved_code != "STUDY_PLAN" and ext != "pdf":
        raise HTTPException(415, "Ham veri (FM) sekmelerine yalnızca PDF dosyası yüklenebilir.")

    if resolved_code == "FM084":
        return upload_fm084(study_id=study_id, file_content=content, raw_filename=filename, db=db, user=user)

    spec = raw_forms.SPEC_BY_CODE.get(resolved_code)
    if not spec:
        raise HTTPException(422, f"Bilinmeyen form kodu: {form_code}")

    digest = hashlib.sha256(content).hexdigest()
    dossier_key = f"{spec['dossier_prefix']}:{study_id}"
    existing = (
        db.query(Document)
        .filter(Document.dossier_key == dossier_key, Document.doc_category == spec["category"], Document.sha256 == digest)
        .order_by(Document.id.desc())
        .first()
    )
    if existing and not force:
        return {
            "form_code": resolved_code,
            "document_id": existing.id,
            "filename": existing.original_filename,
            "extracted": existing.extracted_data,
            "report_sources": raw_forms.build_report_sources_status(db, study),
        }

    try:
        parsed = raw_forms.extract_raw_form(resolved_code, content, filename, study)
    except DocumentParsingError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    root = Path(settings.UPLOAD_DIR)
    root.mkdir(parents=True, exist_ok=True)
    stored = root / f"raw-{resolved_code.lower()}-{uuid4().hex}.{ext}"
    doc = Document(
        original_filename=filename[:255],
        stored_filename=stored.name,
        content_type="application/pdf" if ext == "pdf" else "application/msword",
        size_bytes=len(content),
        sha256=digest,
        dossier_key=dossier_key,
        dossier_label=f"{spec['label']} — {study.study_code}",
        doc_category=spec["category"],
        doc_category_label=spec["label"],
        status="PARSED",
        extraction_method="PDF_VISION",
        ai_model=settings.OPENAI_MODEL,
        extracted_data=parsed,
        uploaded_by_id=user.id,
    )
    try:
        stored.write_bytes(content)
        db.add(doc)
        db.flush()
        db.add(
            AuditLog(
                user_id=user.id,
                entity_name="Document",
                entity_id=doc.id,
                action=f"{resolved_code}_UPLOAD",
                new_values={
                    "study_id": study_id,
                    "form_code": resolved_code,
                    "sha256": digest,
                    "filename": doc.original_filename,
                    "summary": parsed.get("summary"),
                },
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        stored.unlink(missing_ok=True)
        raise

    return {
        "form_code": resolved_code,
        "document_id": doc.id,
        "filename": doc.original_filename,
        "extracted": doc.extracted_data,
        "report_sources": raw_forms.build_report_sources_status(db, study),
    }


@router.get("/sd-workspace")
def get_study_sd_workspace(
    study_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_management_read),
):
    study = get_study(db, study_id)
    return raw_forms.build_report_sources_status(db, study)


@router.post("/sd-workspace")
@router.put("/sd-workspace")
def save_study_sd_workspace(
    study_id: int,
    payload: SdWorkspaceInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_management_read),
):
    study = get_study(db, study_id)
    is_assigned_sd = has_role(user, UserRole.STUDY_DIRECTOR) and study.study_director_id == user.id
    is_test_sysadmin = has_role(user, UserRole.SYSADMIN)
    if not (is_assigned_sd or is_test_sysadmin):
        raise HTTPException(
            403,
            "Yetkisiz işlem: Çalışma Direktörü (SD) alanları ve bilimsel onayları yalnızca bu çalışmanın yetkili Çalışma Direktörü tarafından kaydedilebilir.",
        )

    docs_map = raw_forms.get_study_raw_forms_map(db, study.id)
    fingerprints = raw_forms.compute_study_data_fingerprints(docs_map)
    fp_map = {
        "sd_mortality_clinical_interpretation": fingerprints["mortality_clinical"],
        "sd_body_weight_interpretation": fingerprints["body_weight"],
        "sd_dermal_toxicological_interpretation": fingerprints["dermal_scores"],
        "sd_conclusion_verification": fingerprints["dermal_scores"],
    }

    dmeta = dict(study.dossier_metadata or {})
    ws = dict(dmeta.get("sd_workspace") or {})
    fields = dict(ws.get("fields") or {})
    now_iso = datetime.now(timezone.utc).isoformat()
    role_str = UserRole.STUDY_DIRECTOR.value if is_assigned_sd else UserRole.SYSADMIN.value
    saved_keys: list[str] = []

    for item in payload.entries:
        fkey = item.field_key.strip()
        if fkey in _QA_ONLY_FIELD_KEYS:
            raise HTTPException(403, "QA beyanı ve denetim tarihleri yalnızca Kalite Güvence (QA) sorumlusu tarafından doldurulabilir.")
        if fkey in _TFM_ONLY_FIELD_KEYS:
            raise HTTPException(403, "Yönetim (TFM) beyanı ve imzası yalnızca Test Tesisi Yönetimi sorumlusu tarafından doldurulabilir.")
        if fkey == "study_initiation_date":
            raise HTTPException(422, "Çalışma başlangıç tarihi 6. adımdaki Çalışma Yöneticisi onayından otomatik alınır.")
        if fkey not in _ALLOWED_SD_FIELD_KEYS:
            raise HTTPException(422, f"Bilinmeyen SD alanı: {fkey}")
        if is_test_sysadmin and not is_assigned_sd and fkey in {"sd_signature_date", "study_completion_date"} and item.value.strip():
            raise HTTPException(
                422,
                "Test rolüyle yapılan örnek işlem resmî Çalışma Direktörü imzası veya çalışma kapanış tarihi yerine geçemez.",
            )

        val_clean = item.value.strip()
        basis_clean = item.basis.strip()
        if val_clean and val_clean.upper() != "TBD" and not basis_clean:
            raise HTTPException(422, f"'{fkey}' alanı için dayanak / kaynak açıklaması zorunludur.")

        prev_rec = fields.get(fkey) if isinstance(fields.get(fkey), dict) else None
        history = list(prev_rec.get("history") or []) if prev_rec else []
        if prev_rec and prev_rec.get("value") and prev_rec.get("value") != val_clean:
            history = [
                {
                    "value": prev_rec.get("value"),
                    "basis": prev_rec.get("basis"),
                    "saved_by_name": prev_rec.get("saved_by_name"),
                    "saved_by_role": prev_rec.get("saved_by_role"),
                    "saved_at": prev_rec.get("saved_at"),
                    "approved_fingerprint": prev_rec.get("approved_fingerprint"),
                },
                *history,
            ]

        fields[fkey] = {
            "study_id": study.id,
            "study_code": study.study_code,
            "field_key": fkey,
            "value": val_clean,
            "basis": basis_clean,
            "status": "APPROVED" if (val_clean and val_clean.upper() != "TBD") else "PENDING",
            "saved_by_id": user.id,
            "saved_by_username": user.username,
            "saved_by_name": user.full_name,
            "saved_by_role": role_str,
            "is_test_role_entry": not is_assigned_sd,
            "saved_at": now_iso,
            "approved_fingerprint": fp_map.get(fkey),
            "history": history,
        }
        saved_keys.append(fkey)

    ws["fields"] = fields
    ws["updated_at"] = now_iso
    ws["updated_by"] = user.full_name
    dmeta["sd_workspace"] = ws
    study.dossier_metadata = dmeta
    flag_modified(study, "dossier_metadata")

    db.add(
        AuditLog(
            user_id=user.id,
            entity_name="Study",
            entity_id=study.id,
            action="SD_WORKSPACE_SAVE",
            new_values={
                "study_id": study.id,
                "study_code": study.study_code,
                "saved_keys": saved_keys,
                "saved_by": user.full_name,
                "saved_by_role": role_str,
                "is_test_role_entry": not is_assigned_sd,
            },
        )
    )
    db.commit()
    db.refresh(study)
    return raw_forms.build_report_sources_status(db, study)


@router.get("/draft")
@router.post("/draft")
def export_study_draft_report(
    study_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_management_read),
):
    if not has_capability(user, "studies.report_export"):
        raise HTTPException(403, "Taslak rapor üretme veya indirme yetkiniz bulunmamaktadır.")
    study = get_study(db, study_id)
    from app.services.protocol_registry import ProtocolReadinessError, require_protocol_capability

    try:
        require_protocol_capability(study, "draft_report_docx", action_label="Taslak rapor (Draft Report) alma", status_code=409)
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    from app.services import raw_data_verification as raw_verif

    if raw_verif.is_dual_entry_study(db, study):
        try:
            raw_verif.enforce_raw_data_and_scan_complete(db, study, action_label="Taslak rapor (Draft Report) alma")
        except raw_verif.VerificationServiceError as exc:
            raise HTTPException(exc.status_code, exc.detail_payload or exc.message) from exc
        rows = None
        fname = ""
    else:
        fm084_doc = source_query(db, study_id).order_by(Document.id.desc()).first()
        rows = (fm084_doc.extracted_data or {}).get("reviewed_rows") if fm084_doc else None
        fname = fm084_doc.original_filename if fm084_doc else ""
    blob = fm084.build_draft_report(db, study, fname, rows)
    db.add(
        AuditLog(
            user_id=user.id,
            entity_name="Study",
            entity_id=study.id,
            action="STUDY_DRAFT_REPORT_EXPORT",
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


@router.get("")
def get_latest_fm084(
    study_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_management_read),
):
    study = get_study(db, study_id)
    existing = source_query(db, study_id).order_by(Document.id.desc()).first()
    report_sources = raw_forms.build_report_sources_status(db, study)
    if not existing:
        return {
            "id": None,
            "filename": None,
            "status": None,
            "rows": [],
            "saved_decisions": [],
            "reviewed_rows": [],
            "saved_at": None,
            "report_sources": report_sources,
        }
    return preview(existing, db=db, study=study)


@router.get("/{document_id}/pdf")
def get_fm084_pdf(
    study_id: int,
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_management_read),
):
    study = get_study(db, study_id)
    source = db.query(Document).filter(Document.id == document_id).first()
    if not source or not str(source.dossier_key or "").endswith(f":{study_id}"):
        raise HTTPException(404, "Bu çalışmaya ait PDF kaynağı bulunamadı.")
    file_path = Path(settings.UPLOAD_DIR) / source.stored_filename
    if not file_path.exists():
        raise HTTPException(404, "PDF dosyası diskte bulunamadı.")
    from app.services.audit_trail import record_audit_event

    sc = getattr(study, "official_study_code", None) or study.study_code
    record_audit_event(
        db,
        user=user,
        entity_name="Document",
        entity_id=source.id,
        action="EXPORT_DOCUMENT_DOWNLOAD",
        study_code=sc,
        category="EXPORT",
        module="RAW_DATA",
        new_values={"filename": source.original_filename, "kind": "fm084_pdf", "study_id": study.id},
        reason=f"{user.full_name} ({user.username}): '{sc}' FM.084 PDF kaynağı indirildi ({source.original_filename}).",
    )
    db.commit()
    return Response(
        file_path.read_bytes(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{source.original_filename}"'},
    )


@router.post("")
def upload_fm084_endpoint(
    study_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_form_writer),
):
    limit = settings.MAX_UPLOAD_MB
    content = file.file.read(limit * 1024 * 1024 + 1)
    filename, _ = validate_and_sanitize_upload(file.filename or "", content, {"pdf"}, limit)
    return upload_fm084(study_id=study_id, file_content=content, raw_filename=filename, db=db, user=user)


def upload_fm084(
    study_id: int,
    file_content: bytes,
    raw_filename: str,
    db: Session,
    user: User,
):
    study = get_study(db, study_id)
    try:
        raw_forms.validate_raw_form_selection("FM084", raw_filename, file_content)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    digest = hashlib.sha256(file_content).hexdigest()
    documents = source_query(db, study_id)
    existing = documents.filter(Document.sha256 == digest).order_by(Document.id).first()
    if existing:
        return preview(existing, db=db, study=study)
    try:
        rows = fm084.extract_fm084(file_content, raw_filename, study.display_study_code)
    except DocumentParsingError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    root = Path(settings.UPLOAD_DIR)
    root.mkdir(parents=True, exist_ok=True)
    stored = root / f"fm084-{uuid4().hex}.pdf"
    doc = Document(
        original_filename=raw_filename[:255], stored_filename=stored.name, content_type="application/pdf",
        size_bytes=len(file_content), sha256=digest, dossier_key=f"RAW-FM084:{study_id}",
        dossier_label=f"FM.084 ham kayıt — {study.study_code}",
        doc_category=fm084.CATEGORY, doc_category_label="FM.084 Vücut Ağırlığı Kaydı",
        status="NEEDS_REVIEW", extraction_method="PDF_VISION", ai_model=settings.OPENAI_MODEL,
        extracted_data={"rows": rows}, uploaded_by_id=user.id,
    )
    try:
        stored.write_bytes(file_content)
        db.add(doc)
        db.flush()
        db.add(AuditLog(
            user_id=user.id, entity_name="Document", entity_id=doc.id, action="FM084_UPLOAD",
            new_values={"study_id": study_id, "sha256": digest, "filename": doc.original_filename},
        ))
        db.commit()
    except Exception:
        db.rollback()
        stored.unlink(missing_ok=True)
        raise
    return preview(doc, db=db, study=study)


@router.put("/{document_id}/review")
@router.post("/{document_id}/review")
def save_fm084_review(
    study_id: int,
    document_id: int,
    review: ReviewInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_form_writer),
):
    study = get_study(db, study_id)
    source = source_query(db, study_id).filter(Document.id == document_id).first()
    if not source:
        raise HTTPException(404, "Bu çalışmaya ait FM.084 kaynağı bulunamadı.")
    raw_decisions = [row.model_dump() for row in review.rows]
    try:
        reviewed_rows = fm084.review_rows(source.extracted_data["rows"], raw_decisions)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    dec_by_id = {d["id"]: d for d in raw_decisions}
    saved_decisions = [
        {
            "id": r["id"],
            "include": r["include"],
            "choice": "include" if r["include"] else "exclude",
            "day": r["day"],
            "date": r["date"],
            "weight_g": r["reviewed_weight_g"] if r["include"] else (dec_by_id[r["id"]].get("weight_g") or ""),
            "note": r["review_note"],
        }
        for r in reviewed_rows
    ]
    source.extracted_data = {
        **(source.extracted_data or {}),
        "rows": source.extracted_data["rows"],
        "saved_decisions": saved_decisions,
        "reviewed_rows": reviewed_rows,
        "saved_at": datetime.now(timezone.utc).isoformat(),
    }
    flag_modified(source, "extracted_data")
    source.status = "PARSED"
    db.add(AuditLog(
        user_id=user.id,
        entity_name="Document",
        entity_id=source.id,
        action="FM084_REVIEW_SAVE",
        new_values={"study_id": study_id, "sha256": source.sha256, "rows": reviewed_rows},
    ))
    db.commit()
    db.refresh(source)
    return preview(source, db=db, study=study)


@router.post("/{document_id}/draft")
@router.get("/{document_id}/draft")
def export_fm084(
    study_id: int,
    document_id: int,
    review: ReviewInput | None = Body(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_management_read),
):
    if not has_capability(user, "studies.report_export"):
        raise HTTPException(403, "Taslak rapor üretme veya indirme yetkiniz bulunmamaktadır.")
    study = get_study(db, study_id)
    from app.services.protocol_registry import ProtocolReadinessError, require_protocol_capability

    try:
        require_protocol_capability(study, "draft_report_docx", action_label="Taslak rapor (Draft Report) alma", status_code=409)
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    from app.services import raw_data_verification as raw_verif

    source = source_query(db, study_id).filter(Document.id == document_id).first()
    if not source:
        raise HTTPException(404, "Bu çalışmaya ait FM.084 kaynağı bulunamadı.")
    if raw_verif.is_dual_entry_study(db, study):
        try:
            raw_verif.enforce_raw_data_and_scan_complete(db, study, action_label="Taslak rapor (Draft Report) alma")
        except raw_verif.VerificationServiceError as exc:
            raise HTTPException(exc.status_code, exc.detail_payload or exc.message) from exc
        rows = None
    elif review is not None:
        try:
            rows = fm084.review_rows(source.extracted_data["rows"], [row.model_dump() for row in review.rows])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    else:
        rows = (source.extracted_data or {}).get("reviewed_rows")
        if not rows:
            raise HTTPException(422, "Word taslağını indirmeden önce inceleme kararlarını kaydedin.")
    blob = fm084.build_draft_report(db, study, source.original_filename, rows)
    db.add(AuditLog(
        user_id=user.id, entity_name="Document", entity_id=source.id, action="FM084_DRAFT_EXPORT",
        new_values={"study_id": study_id, "sha256": source.sha256, "rows": rows},
    ))
    db.commit()
    code = re.sub(r"[^A-Za-z0-9_.-]+", "_", study.export_study_code)
    return Response(
        blob, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{code}_Draft_Report.docx"'},
    )
