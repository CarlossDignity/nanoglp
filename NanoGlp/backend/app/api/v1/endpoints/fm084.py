"""Study-scoped FM.084 pilot routes."""

from datetime import datetime, timezone
import hashlib
import re
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings
from app.database import get_db
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.study import Study
from app.models.user import User
from app.services import fm084
from app.services.document_parser import DocumentParsingError
from app.services.study_schedule import INTRACUTANEOUS_CODE
from app.utils.file_security import validate_and_sanitize_upload
from app.utils.security import require_management_read, require_management_write


router = APIRouter(prefix="/studies/{study_id}/fm084", tags=["FM.084"])


class RowDecision(BaseModel):
    id: int = Field(gt=0)
    include: bool
    day: int | str | None = Field(None)
    date: str | None = Field(None, max_length=32)
    weight_g: str | None = Field(None, max_length=16)
    note: str = Field("", max_length=500)


class ReviewInput(BaseModel):
    rows: list[RowDecision] = Field(min_length=1, max_length=300)


def get_study(db: Session, study_id: int) -> Study:
    study = db.get(Study, study_id)
    if not study:
        raise HTTPException(404, "Çalışma bulunamadı.")
    if study.template_code != INTRACUTANEOUS_CODE:
        raise HTTPException(422, "FM.084 çıktı pilotu bu aşamada intrakütanöz çalışmalar için açık.")
    return study


def source_query(db: Session, study_id: int):
    return db.query(Document).filter(
        Document.dossier_key == f"RAW-FM084:{study_id}", Document.doc_category == fm084.CATEGORY,
    )


def preview(doc: Document) -> dict:
    data = doc.extracted_data or {}
    return {
        "id": doc.id,
        "filename": doc.original_filename,
        "status": doc.status,
        "rows": data.get("rows") or [],
        "saved_decisions": data.get("saved_decisions") or [],
        "reviewed_rows": data.get("reviewed_rows") or [],
        "saved_at": data.get("saved_at"),
    }


@router.get("")
def get_latest_fm084(
    study_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_management_read),
):
    get_study(db, study_id)
    existing = source_query(db, study_id).order_by(Document.id.desc()).first()
    if not existing:
        return {
            "id": None,
            "filename": None,
            "status": None,
            "rows": [],
            "saved_decisions": [],
            "reviewed_rows": [],
            "saved_at": None,
        }
    return preview(existing)


@router.get("/{document_id}/pdf")
def get_fm084_pdf(
    study_id: int,
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_management_read),
):
    get_study(db, study_id)
    source = source_query(db, study_id).filter(Document.id == document_id).first()
    if not source:
        raise HTTPException(404, "Bu çalışmaya ait FM.084 kaynağı bulunamadı.")
    file_path = Path(settings.UPLOAD_DIR) / source.stored_filename
    if not file_path.exists():
        raise HTTPException(404, "FM.084 PDF dosyası diskte bulunamadı.")
    return Response(
        file_path.read_bytes(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{source.original_filename}"'},
    )


@router.post("")
def upload_fm084(
    study_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_management_write),
):
    study = get_study(db, study_id)
    limit = settings.MAX_UPLOAD_MB
    content = file.file.read(limit * 1024 * 1024 + 1)
    filename, _ = validate_and_sanitize_upload(file.filename or "", content, {"pdf"}, limit)
    digest = hashlib.sha256(content).hexdigest()
    documents = source_query(db, study_id)
    existing = documents.filter(Document.sha256 == digest).order_by(Document.id).first()
    if existing:
        return preview(existing)
    try:
        rows = fm084.extract_fm084(content, filename, study.study_code)
    except DocumentParsingError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    # The raw source is stored outside the dossier used to generate Study Plan.
    root = Path(settings.UPLOAD_DIR)
    root.mkdir(parents=True, exist_ok=True)
    stored = root / f"fm084-{uuid4().hex}.pdf"
    doc = Document(
        original_filename=filename[:255], stored_filename=stored.name, content_type="application/pdf",
        size_bytes=len(content), sha256=digest, dossier_key=f"RAW-FM084:{study_id}",
        dossier_label=f"FM.084 ham kayıt — {study.study_code}",
        doc_category=fm084.CATEGORY, doc_category_label="FM.084 Vücut Ağırlığı Kaydı",
        status="NEEDS_REVIEW", extraction_method="PDF_VISION", ai_model=settings.OPENAI_MODEL,
        extracted_data={"rows": rows}, uploaded_by_id=user.id,
    )
    try:
        stored.write_bytes(content)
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
    return preview(doc)


@router.put("/{document_id}/review")
@router.post("/{document_id}/review")
def save_fm084_review(
    study_id: int,
    document_id: int,
    review: ReviewInput,
    db: Session = Depends(get_db),
    user: User = Depends(require_management_write),
):
    get_study(db, study_id)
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
    return preview(source)


@router.post("/{document_id}/draft")
@router.get("/{document_id}/draft")
def export_fm084(
    study_id: int,
    document_id: int,
    review: ReviewInput | None = Body(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_management_write),
):
    study = get_study(db, study_id)
    source = source_query(db, study_id).filter(Document.id == document_id).first()
    if not source:
        raise HTTPException(404, "Bu çalışmaya ait FM.084 kaynağı bulunamadı.")
    if review is not None:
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
    code = re.sub(r"[^A-Za-z0-9_.-]+", "_", study.study_code)
    return Response(
        blob, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{code}_Draft_Report.docx"'},
    )
