import hashlib
import json
import os
import re
import shutil
import time
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.sample import SampleRecord
from app.models.study import Study
from app.models.user import User
from app.services import document_parser, sample_service
from app.services import test_catalog_matcher as tcm
from app.services.sample_document_state import assign_sample_template
from app.services.document_parser import SUPPORTED_EXTENSIONS, DocumentParsingError, aggregate_dossier
from app.utils.file_security import (
    optimize_uploaded_image,
    safe_unlink_upload,
    validate_and_sanitize_upload,
)

AUTOFILL_FIELDS: List[Tuple[str, str, str, str]] = [
    ("lot_batch_no", "lot_no", "test_item_batch", "Lot / Seri No"),
    ("expiry_date", "expiry_date", "expiry_date", "Son Kullanma Tarihi"),
    ("manufacture_date", "manufacture_date", "manufacture_date", "Üretim Tarihi"),
    ("storage_conditions", "storage_condition", "test_item_storage_condition", "Saklama Koşulu"),
    ("sponsor_name", "sponsor_name", "sponsor_name", "Sponsor"),
    ("test_item_name", "test_item_name", "test_item_name", "Test Maddesi Adı"),
    ("extraction_polar_solvent", "extraction_polar_solvent", "extraction_polar_solvent", "Polar Ekstraksiyon Çözücüsü"),
    ("extraction_non_polar_solvent", "extraction_non_polar_solvent", "extraction_non_polar_solvent", "Apolar Ekstraksiyon Çözücüsü"),
    ("extraction_polar", "extraction_polar", "extraction_polar", "Polar Ekstraksiyon"),
    ("extraction_non_polar", "extraction_non_polar", "extraction_non_polar", "Apolar Ekstraksiyon"),
]
SHARED_ITEM_ATTRS = ("lot_no", "expiry_date", "manufacture_date", "storage_condition")

_PLACEHOLDER_PREFIXES = ("(numune bekleniyor", "belirtilmedi", "n/a", "-", "—")


def is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        v = value.strip().lower()
        return v == "" or any(v.startswith(p) for p in _PLACEHOLDER_PREFIXES)
    return False


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    return " ".join(str(a).lower().split()) == " ".join(str(b).lower().split())


def ingest_document(
    db: Session,
    content: bytes,
    filename: str,
    content_type: Optional[str],
    dossier_key: str,
    dossier_label: str,
    user: User,
) -> Tuple[Document, Optional[DocumentParsingError]]:
    """Dosyayı SHA-256 ile saklar, mevcut Vision OCR / PDF ayrıştırıcıyla okur ve Document kaydı oluşturur."""
    from fastapi import HTTPException
    try:
        filename, ext = validate_and_sanitize_upload(
            raw_filename=filename,
            content=content,
            allowed_extensions=SUPPORTED_EXTENSIONS,
            max_mb=settings.MAX_UPLOAD_MB,
        )
    except HTTPException as he:
        if he.status_code == 413:
            raise
        raise ValueError(str(he.detail))
    content, filename, ext = optimize_uploaded_image(content, filename, ext)
    sha256 = hashlib.sha256(content).hexdigest()
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)

    # SHA-256 deduplication: re-uploading the exact same file to the same dossier refreshes
    # the existing OCR Document row in-place without writing duplicate files on disk
    # (never collides with Step 01 STORED_NO_OCR attachments).
    existing_doc = (
        db.query(Document)
        .filter(
            Document.dossier_key == dossier_key,
            Document.sha256 == sha256,
            (Document.extraction_method.is_(None)) | (Document.extraction_method != "STORED_NO_OCR"),
        )
        .order_by(Document.id.desc())
        .first()
    )
    is_dedup = existing_doc is not None
    prev_valid_status = existing_doc.status if (existing_doc is not None and existing_doc.status in ("PARSED", "NEEDS_REVIEW")) else None
    new_stored_name: Optional[str] = None
    if existing_doc is not None:
        doc = existing_doc
        existing_path = os.path.join(settings.UPLOAD_DIR, doc.stored_filename)
        if not os.path.isfile(existing_path):
            with open(existing_path, "wb") as fh:
                fh.write(content)
        doc.original_filename = filename
        doc.content_type = content_type
        doc.size_bytes = len(content)
        doc.uploaded_by_id = user.id
        doc.uploaded_at = datetime.utcnow()
        if not prev_valid_status:
            doc.error_message = None
    else:
        new_stored_name = f"{datetime.utcnow():%Y%m%d%H%M%S}_{uuid.uuid4().hex[:8]}.{ext}"
        with open(os.path.join(settings.UPLOAD_DIR, new_stored_name), "wb") as fh:
            fh.write(content)
        doc = Document(
            original_filename=filename,
            stored_filename=new_stored_name,
            content_type=content_type,
            size_bytes=len(content),
            sha256=sha256,
            dossier_key=dossier_key,
            dossier_label=dossier_label,
            uploaded_by_id=user.id,
            ai_model=settings.OPENAI_MODEL,
        )
        db.add(doc)

    error: Optional[DocumentParsingError] = None
    preserved_prior = False
    try:
        result = document_parser.parse_document(content, filename)
        doc.extracted_data = result
        doc.extraction_method = result.get("extraction_method")
        doc.doc_category = result.get("doc_category")
        doc.doc_category_label = result.get("doc_category_label")
        doc.primary_study_code = result.get("primary_study_code")
        doc.study_codes = result.get("study_codes") or []
        doc.ai_model = result.get("ai_model") or settings.OPENAI_MODEL
        doc.status = "NEEDS_REVIEW" if result.get("needs_review") else "PARSED"
        doc.error_message = None
    except DocumentParsingError as exc:
        error = exc
        if prev_valid_status is not None:
            # Preserve prior valid PARSED/NEEDS_REVIEW OCR state on transient re-parse error
            preserved_prior = True
            doc.status = prev_valid_status
        else:
            doc.status = "FAILED"
            doc.error_message = exc.message

    try:
        db.flush()
        audit_action = (
            "DOCUMENT_REPARSE_DEDUP_FAILED"
            if (is_dedup and error is not None)
            else ("DOCUMENT_REPARSE_DEDUP" if is_dedup else "DOCUMENT_UPLOAD_AI_PARSE")
        )
        db.add(
            AuditLog(
                user_id=user.id,
                entity_name="Document",
                entity_id=doc.id,
                action=audit_action,
                new_values={
                    "filename": filename,
                    "sha256": sha256,
                    "status": doc.status,
                    "dossier_key": dossier_key,
                    "doc_category": doc.doc_category,
                    "source": "samples",
                    "deduplicated": is_dedup,
                    "preserved_prior_parse": preserved_prior,
                },
                reason=(
                    f"{user.username}: '{filename}' aynı dosya parmak iziyle (SHA-256) tekrar yüklendi — "
                    + (
                        f"geçici OCR hatası nedeniyle önceki geçerli sonuç ({doc.status}) korundu"
                        if preserved_prior
                        else "mevcut kayıt tek kopya olarak güncellendi"
                    )
                    + f" ({dossier_key}); kategori: {doc.doc_category_label or '-'}, durum: {doc.status}."
                    if is_dedup
                    else f"{user.username}: Numune & Çalışma Takip çekmecesinden '{filename}' yüklendi "
                    f"({dossier_key}); kategori: {doc.doc_category_label or '-'}, durum: {doc.status}."
                ) + (f" Hata: {error.message}" if error is not None else ""),
            )
        )
        db.commit()
    except Exception:
        if new_stored_name:
            from app.utils.file_security import safe_unlink_upload
            safe_unlink_upload(Path(settings.UPLOAD_DIR), new_stored_name)
        raise
    db.refresh(doc)
    return doc, error


def apply_document_autofill(
    db: Session,
    sample: SampleRecord,
    dossier_docs: List[Document],
    user: User,
    study: Optional[Study],
    related_samples: List[SampleRecord],
    overwrite: bool = False,
    allow_empty_technical_fill: bool = False,
) -> Dict[str, Any]:
    """
    Klasördeki tüm belgelerden birleştirilmiş (aggregate_dossier) alanları SampleRecord'a ve bağlı Study'ye yazar.
    * Boş alanlar doldurulur; dolu ve farklı alanlar `differences` olarak bildirilir (overwrite=True ise üzerine yazılır).
    * Lot / SKT / Üretim / Saklama alanları aynı TI kodunu paylaşan diğer çalışmalara YALNIZCA boşsa yayılır.
    """
    usable = [d for d in dossier_docs if d.extracted_data and d.status != "FAILED"]
    if not usable:
        return {
            "applied": [],
            "differences": [],
            "fields": {},
            "propagated_to": [],
            "requested_tests": [],
            "template_resolution": None,
        }

    dossier_agg = aggregate_dossier(usable, dossier_key=sample.study_code) or {}
    merged = dossier_agg.get("fields", {})
    auth_tests, doc_mappings = tcm.extract_authoritative_dossier_tests(dossier_docs)

    applied: List[Dict[str, Any]] = []
    differences: List[Dict[str, Any]] = []
    changed_attrs: List[str] = []
    found: Dict[str, Any] = {}

    permissions = sample_service.sample_permissions(user)
    writable_fields = set()
    if permissions["can_edit_sales"]:
        writable_fields.update(sample_service.SALES_FIELDS)
    if permissions["can_edit_trm"]:
        writable_fields.update(sample_service.TRM_FIELDS)
        writable_fields.update(("extraction_polar", "extraction_non_polar"))
    # Rev.01 Adım 02 (TIIS/CoA/MSDS OCR): Satış Sorumlusu boş teknik alanları yalnızca boşken doldurabilir (üzerine yazamaz).
    empty_only_fields = set()
    if allow_empty_technical_fill and permissions["can_edit_sales"]:
        empty_only_fields.update(sample_service.TRM_FIELDS)
        empty_only_fields.update(("extraction_polar", "extraction_non_polar"))

    for doc_key, s_attr, _study_attr, label in AUTOFILL_FIELDS:
        entry = merged.get(doc_key)
        value = entry.get("value") if isinstance(entry, dict) else None
        if is_empty(value):
            continue
        source = entry.get("source_filename")
        found[s_attr] = {"value": value, "label": label, "source_filename": source}
        current = getattr(sample, s_attr)
        if (s_attr in writable_fields or s_attr in empty_only_fields) and is_empty(current):
            setattr(sample, s_attr, value)
            changed_attrs.append(s_attr)
            applied.append({"field": s_attr, "label": label, "value": value, "source_filename": source})
        elif not _same(current, value):
            if overwrite and s_attr in writable_fields:
                setattr(sample, s_attr, value)
                changed_attrs.append(s_attr)
                applied.append({"field": s_attr, "label": label, "value": value, "source_filename": source, "overwritten": current})
            else:
                differences.append({"field": s_attr, "label": label, "current": current, "document_value": value, "source_filename": source})

    # Autofill requested_analysis from TIIS checked tests (or test_type/guideline fallback) when empty
    # Track OCR-autofilled value so superseding/deleting TIIS never leaves stale OCR text masquerading as a manual entry.
    prev_af = sample.document_autofill if isinstance(sample.document_autofill, dict) else {}
    prev_autofilled_req = prev_af.get("autofilled_requested_analysis")
    was_ocr_req = bool(
        prev_autofilled_req
        and not is_empty(sample.requested_analysis)
        and _same(sample.requested_analysis, prev_autofilled_req)
    )
    pre_autofill_requested_analysis = None if was_ocr_req else sample.requested_analysis
    new_autofilled_req: Optional[str] = prev_autofilled_req if was_ocr_req else None
    checked_labels = [
        row.get("display_label") or row.get("name")
        for row in auth_tests
        if row.get("mark_status") != "UNCLEAR" and (row.get("display_label") or row.get("name"))
    ]
    req_analysis_source = None
    if checked_labels:
        req_analysis = "; ".join(checked_labels)
        req_analysis_source = next((row.get("source_filename") for row in auth_tests if row.get("source_filename")), None)
    else:
        tt_entry = merged.get("test_type") if isinstance(merged.get("test_type"), dict) else {}
        gl_entry = merged.get("guideline") if isinstance(merged.get("guideline"), dict) else {}
        tt_val = tt_entry.get("value") if not is_empty(tt_entry.get("value")) else None
        gl_val = gl_entry.get("value") if not is_empty(gl_entry.get("value")) else None
        if tt_val and gl_val and str(gl_val).lower() not in str(tt_val).lower():
            req_analysis = f"{tt_val} — {gl_val}"
        else:
            req_analysis = tt_val or gl_val
        req_analysis_source = tt_entry.get("source_filename") or gl_entry.get("source_filename")
    if not is_empty(req_analysis):
        req_clean = str(req_analysis).strip()
        found["requested_analysis"] = {
            "value": req_clean,
            "label": "Talep Edilen Analizler",
            "source_filename": req_analysis_source,
        }
        cur_req = sample.requested_analysis
        if "requested_analysis" in writable_fields and (is_empty(cur_req) or was_ocr_req):
            if not _same(cur_req, req_clean):
                sample.requested_analysis = req_clean
                changed_attrs.append("requested_analysis")
                applied.append({
                    "field": "requested_analysis",
                    "label": "Talep Edilen Analizler",
                    "value": req_clean,
                    "source_filename": req_analysis_source,
                })
            new_autofilled_req = req_clean
        elif not is_empty(cur_req) and not _same(cur_req, req_clean):
            if overwrite and "requested_analysis" in writable_fields:
                sample.requested_analysis = req_clean
                changed_attrs.append("requested_analysis")
                applied.append({
                    "field": "requested_analysis",
                    "label": "Talep Edilen Analizler",
                    "value": req_clean,
                    "source_filename": req_analysis_source,
                    "overwritten": cur_req,
                })
                new_autofilled_req = req_clean

    # Autofill contacts from TIIS sponsor_contact when sample.contacts has no entries yet
    contact_entry = merged.get("sponsor_contact") if isinstance(merged.get("sponsor_contact"), dict) else {}
    parsed_contacts = _parse_contact_entry(contact_entry.get("value"))
    if parsed_contacts:
        contact_source = contact_entry.get("source_filename")
        contact_label = ", ".join(
            " / ".join(p for p in (c.get("name"), c.get("email")) if p) for c in parsed_contacts
        )
        found["contacts"] = {
            "value": contact_label,
            "label": "İlgili Kişiler",
            "source_filename": contact_source,
        }
        has_existing_contact = isinstance(sample.contacts, list) and any(
            isinstance(c, dict) and ((c.get("name") or "").strip() or (c.get("email") or "").strip())
            for c in sample.contacts
        )
        if "contacts" in writable_fields and not has_existing_contact:
            sample.contacts = parsed_contacts
            changed_attrs.append("contacts")
            applied.append({
                "field": "contacts",
                "label": "İlgili Kişiler",
                "value": contact_label,
                "source_filename": contact_source,
            })

    plan_locked = tcm.is_study_plan_locked(db, sample, study)
    template_resolution = tcm.resolve_sample_template_match(
        sample_study_code=sample.study_code,
        sample_requested_analysis=pre_autofill_requested_analysis,
        sample_template_code=sample.template_code,
        document_tests=auth_tests,
        study_code_mappings=doc_mappings,
        study=study,
        locked_by_approved_plan=plan_locked,
    )
    if not plan_locked and not sample.confirmed_test and (auth_tests or auth_tests.selection_issue):
        if template_resolution.get("auto_bind") and template_resolution.get("matched_template_code"):
            assign_sample_template(sample, template_resolution["matched_template_code"])
        elif template_resolution.get("status") in (
            tcm.STATUS_TEMPLATE_NOT_READY,
            tcm.STATUS_CONFIRMATION_REQUIRED,
        ):
            assign_sample_template(sample, None)

    sample.document_autofill = {
        "at": datetime.utcnow().isoformat(timespec="seconds"),
        "by": user.full_name,
        "source_documents": [
            {"id": d.id, "filename": d.original_filename, "category": d.doc_category_label or d.doc_category, "status": d.status}
            for d in usable
        ],
        "fields": found,
        "requested_tests": auth_tests,
        "template_resolution": template_resolution,
        "autofilled_requested_analysis": new_autofilled_req,
    }

    if study is not None:
        _sync_study(study, sample, changed_attrs, sample.document_autofill)

    propagated: List[str] = []
    shared = [a for a in changed_attrs if a in SHARED_ITEM_ATTRS]
    if shared and sample.test_item_code:
        for other in related_samples:
            touched = False
            for attr in shared:
                if is_empty(getattr(other, attr)):
                    setattr(other, attr, getattr(sample, attr))
                    touched = True
            if touched:
                propagated.append(other.study_code)
                other_study = db.query(Study).filter(Study.study_code == other.study_code).first()
                if other_study is not None:
                    _sync_study(other_study, other, shared, None)

    db.add(
        AuditLog(
            user_id=user.id, entity_name="SampleRecord", entity_id=sample.id, action="SAMPLE_DOCUMENT_AUTOFILL",
            new_values={
                "applied": [a["field"] for a in applied],
                "differences": [d["field"] for d in differences],
                "propagated_to": propagated,
                "requested_tests_count": len(auth_tests),
                "template_resolution_status": template_resolution.get("status"),
                "template_code": sample.template_code,
            },
            reason=(
                f"{user.username}: '{sample.study_code}' için belgelerden {len(applied)} alan otomatik dolduruldu, "
                f"{len(auth_tests)} test okundu, {len(differences)} alanda belge ile kayıt farklı."
            ),
        )
    )
    return {
        "applied": applied,
        "differences": differences,
        "fields": found,
        "propagated_to": propagated,
        "requested_tests": auth_tests,
        "template_resolution": template_resolution,
    }


def _sync_study(study: Study, sample: SampleRecord, attrs: List[str], autofill_meta: Optional[Dict[str, Any]]) -> None:
    """Değişen SampleRecord alanlarını bağlı Study kaydına ve dossier_metadata'ya yazar."""
    attr_map = {s: st for _d, s, st, _l in AUTOFILL_FIELDS}
    for a in attrs:
        st_attr = attr_map.get(a)
        if st_attr:
            setattr(study, st_attr, getattr(sample, a))
    if autofill_meta is not None:
        meta = dict(study.dossier_metadata or {})
        meta["document_autofill"] = autofill_meta
        study.dossier_metadata = meta


_DRAFT_TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")
_DRAFT_FILE_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _draft_root() -> Path:
    root = Path(settings.UPLOAD_DIR).resolve() / "_draft_intake"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _draft_dir(draft_token: str) -> Path:
    from fastapi import HTTPException

    token = (draft_token or "").strip().lower()
    if not _DRAFT_TOKEN_RE.fullmatch(token):
        raise HTTPException(422, "Geçersiz taslak belge anahtarı.")
    root = _draft_root()
    target = (root / token).resolve()
    if target.parent != root:
        raise HTTPException(422, "Geçersiz taslak belge anahtarı.")
    return target


def cleanup_expired_drafts(max_age_hours: int = 24) -> None:
    root = _draft_root()
    cutoff = time.time() - max_age_hours * 3600
    for child in root.iterdir():
        if not child.is_dir():
            continue
        try:
            manifest_path = child / "manifest.json"
            mtime = manifest_path.stat().st_mtime if manifest_path.is_file() else child.stat().st_mtime
            if mtime < cutoff:
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            continue


def _load_manifest(draft_token: str, user: User) -> Tuple[Path, Dict[str, Any]]:
    from fastapi import HTTPException

    target = _draft_dir(draft_token)
    manifest_path = target / "manifest.json"
    if not manifest_path.is_file():
        raise HTTPException(404, "Taslak belgeler bulunamadı veya süresi doldu. Lütfen belgeleri yeniden seçin.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HTTPException(404, "Taslak belge kaydı okunamadı.") from exc
    if int(manifest.get("owner_user_id") or -1) != int(user.id):
        raise HTTPException(403, "Bu taslak belgelere erişim yetkiniz yok.")
    return target, manifest


def validate_draft_token_for_user(draft_token: str, user: User) -> None:
    _load_manifest(draft_token, user)


def _save_manifest(draft_dir: Path, manifest: Dict[str, Any]) -> None:
    tmp_path = draft_dir / f"manifest.{uuid.uuid4().hex[:8]}.tmp"
    tmp_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(draft_dir / "manifest.json")


def _parse_contact_entry(raw: Optional[str]) -> List[Dict[str, str]]:
    if is_empty(raw):
        return []
    text = str(raw).strip()
    email_match = _EMAIL_RE.search(text)
    email = email_match.group(0).strip() if email_match else ""
    name = text
    if email:
        name = name.replace(email, "")
    name = re.sub(r"[<>()\[\],;/|]+", " ", name)
    name = re.sub(r"\s*[-–—:]\s*$", "", name).strip()
    name = re.sub(r"^\s*[-–—:]\s*", "", name).strip()
    name = re.sub(r"\s+", " ", name).strip()
    if not name and not email:
        return []
    return [{"name": name, "email": email}]


def _build_draft_preview(manifest: Dict[str, Any]) -> Dict[str, Any]:
    items = manifest.get("items") or []
    proxy_docs = [
        SimpleNamespace(
            id=-(idx + 1),
            original_filename=item["original_filename"],
            doc_category=item.get("doc_category"),
            doc_category_label=item.get("doc_category_label"),
            extracted_data=item.get("extracted_data"),
            status=item.get("status") or "PARSED",
            dossier_key="__DRAFT__",
            dossier_label="Yeni Taslak Kayıt",
        )
        for idx, item in enumerate(items)
    ]
    latest_first = list(reversed(proxy_docs))
    usable = [d for d in latest_first if isinstance(d.extracted_data, dict) and d.status != "FAILED"]
    dossier_agg = aggregate_dossier(usable, dossier_key="__DRAFT__") if usable else {}
    merged = dossier_agg.get("fields", {}) if isinstance(dossier_agg, dict) else {}
    auth_tests, _doc_mappings = tcm.extract_authoritative_dossier_tests(latest_first) if latest_first else (tcm.DossierTestRows(), [])

    suggested_fields: Dict[str, Any] = {}
    extracted_fields: List[Dict[str, Any]] = []

    checked_labels = [
        row.get("display_label") or row.get("name")
        for row in auth_tests
        if row.get("mark_status") != "UNCLEAR" and (row.get("display_label") or row.get("name"))
    ]
    req_analysis_source = None
    if checked_labels:
        req_analysis = "; ".join(checked_labels)
        req_analysis_source = next((row.get("source_filename") for row in auth_tests if row.get("source_filename")), None)
    else:
        tt_entry = merged.get("test_type") if isinstance(merged.get("test_type"), dict) else {}
        gl_entry = merged.get("guideline") if isinstance(merged.get("guideline"), dict) else {}
        tt_val = tt_entry.get("value") if not is_empty(tt_entry.get("value")) else None
        gl_val = gl_entry.get("value") if not is_empty(gl_entry.get("value")) else None
        if tt_val and gl_val and str(gl_val).lower() not in str(tt_val).lower():
            req_analysis = f"{tt_val} — {gl_val}"
        else:
            req_analysis = tt_val or gl_val
        req_analysis_source = tt_entry.get("source_filename") or gl_entry.get("source_filename")
    if not is_empty(req_analysis):
        suggested_fields["requested_analysis"] = str(req_analysis).strip()
        extracted_fields.append({
            "field": "requested_analysis",
            "label": "Talep edilen analiz",
            "value": suggested_fields["requested_analysis"],
            "source_filename": req_analysis_source,
            "section": "sales",
        })

    sales_field_set = set(sample_service.SALES_FIELDS)
    for doc_key, s_attr, _study_attr, label in AUTOFILL_FIELDS:
        entry = merged.get(doc_key)
        value = entry.get("value") if isinstance(entry, dict) else None
        if is_empty(value):
            continue
        section = "sales" if s_attr in sales_field_set else "trm"
        if s_attr in ("sponsor_name", "test_item_name", "lot_no", "manufacture_date", "expiry_date", "storage_condition"):
            suggested_fields[s_attr] = value
        extracted_fields.append({
            "field": s_attr,
            "label": label,
            "value": value,
            "source_filename": entry.get("source_filename"),
            "section": section,
        })

    contact_entry = merged.get("sponsor_contact") if isinstance(merged.get("sponsor_contact"), dict) else {}
    parsed_contacts = _parse_contact_entry(contact_entry.get("value"))
    if parsed_contacts:
        suggested_fields["contacts"] = parsed_contacts
        extracted_fields.append({
            "field": "contacts",
            "label": "İlgili kişi",
            "value": contact_entry.get("value"),
            "source_filename": contact_entry.get("source_filename"),
            "section": "sales",
        })

    # Pull quotation-specific fields (quote_no, quote_date, sales_manager, sponsor_name/address, contacts, analyses)
    quote_item = next(
        (
            it
            for it in reversed(items)
            if isinstance(it.get("extracted_data"), dict)
            and it.get("status") != "FAILED"
            and (it.get("doc_category") == "PRICE_OFFER" or it.get("doc_role") == "quote_pdf")
        ),
        None,
    )
    if quote_item is not None:
        qd = quote_item["extracted_data"]
        qsrc = quote_item["original_filename"]
        for qk, qlbl in (
            ("quote_no", "Teklif No"),
            ("quote_date", "Teklif Tarihi"),
            ("quote_valid_until", "Geçerlilik Tarihi"),
            ("sales_manager", "Satış Sorumlusu"),
            ("sponsor_name", "Müşteri / Sponsor Adı"),
            ("sponsor_address", "Müşteri Adresi"),
        ):
            qv = qd.get(qk)
            if not is_empty(qv) and is_empty(suggested_fields.get(qk)):
                suggested_fields[qk] = str(qv).strip()
                extracted_fields.append({
                    "field": qk,
                    "label": qlbl,
                    "value": suggested_fields[qk],
                    "source_filename": qsrc,
                    "section": "sales",
                })
        q_auth = str(qd.get("customer_authorized") or "").strip()
        q_phone = str(qd.get("customer_phone") or "").strip()
        q_email = str(qd.get("customer_email") or "").strip()
        contacts_from_non_quote = bool(suggested_fields.get("contacts")) and contact_entry.get("doc_category") != "PRICE_OFFER"
        if (q_auth or q_phone or q_email) and not contacts_from_non_quote:
            q_contact: Dict[str, str] = {"name": q_auth, "email": q_email}
            if q_phone:
                q_contact["phone"] = q_phone
            suggested_fields["contacts"] = [q_contact]
            extracted_fields.append({
                "field": "contacts",
                "label": "Yetkili / İletişim",
                "value": " · ".join(p for p in (q_auth, q_phone, q_email) if p),
                "source_filename": qsrc,
                "section": "sales",
            })
        q_analyses = qd.get("quote_analyses") or []
        if isinstance(q_analyses, list) and q_analyses:
            clean_qa = [
                {"analysis": str(a.get("analysis") or "").strip(), "method": str(a.get("method") or "").strip()}
                for a in q_analyses
                if isinstance(a, dict) and str(a.get("analysis") or "").strip()
            ]
            if clean_qa:
                suggested_fields["quote_analyses"] = clean_qa
                joined_qa = "; ".join(
                    f"{a['analysis']} · {a['method']}" if a["method"] else a["analysis"] for a in clean_qa
                )
                if is_empty(suggested_fields.get("requested_analysis")):
                    suggested_fields["requested_analysis"] = joined_qa
                extracted_fields.append({
                    "field": "quote_analyses",
                    "label": "Talep Edilen Analizler",
                    "value": joined_qa,
                    "source_filename": qsrc,
                    "section": "sales",
                })

    docs_out = [
        {
            "file_id": item["file_id"],
            "filename": item["original_filename"],
            "ok": item.get("status") != "FAILED",
            "status": item.get("status") or "PARSED",
            "category": item.get("doc_category"),
            "category_label": item.get("doc_category_label"),
            "doc_role": item.get("doc_role"),
            "error": item.get("error"),
        }
        for item in items
    ]
    return {
        "draft_token": manifest["token"],
        "documents": docs_out,
        "ok_count": sum(1 for d in docs_out if d["ok"]),
        "failed_count": sum(1 for d in docs_out if not d["ok"]),
        "suggested_fields": suggested_fields,
        "extracted_fields": extracted_fields,
        "requested_tests": list(auth_tests),
    }


DRAFT_NO_OCR_ROLE_LABELS = {
    "quote_pdf": ("QUOTE_PDF", "Teklif PDF"),
    "customer_approval": ("CUSTOMER_APPROVAL", "Müşteri Onay Beyanı"),
}


def stage_draft_documents(
    files_payload: List[Tuple[str, Optional[str], bytes]],
    user: User,
    draft_token: Optional[str] = None,
    *,
    run_ocr: bool = True,
    doc_role: Optional[str] = None,
) -> Dict[str, Any]:
    """Yeni kayıt kaydedilmeden önce belgeleri geçici olarak saklar; run_ocr=True ise OCR önizlemesi üretir."""
    from fastapi import HTTPException

    norm_role = (doc_role or "").strip().lower() or None
    if norm_role and norm_role not in DRAFT_NO_OCR_ROLE_LABELS:
        raise HTTPException(422, f"Geçersiz taslak belge rolü: {doc_role}")

    if draft_token:
        draft_dir, manifest = _load_manifest(draft_token, user)
    else:
        cleanup_expired_drafts()
        token = uuid.uuid4().hex
        draft_dir = _draft_dir(token)
        draft_dir.mkdir(parents=True, exist_ok=True)
        manifest = {
            "token": token,
            "owner_user_id": int(user.id),
            "created_at": datetime.utcnow().isoformat(timespec="seconds"),
            "items": [],
        }

    for raw_name, content_type, data in files_payload:
        name = os.path.basename((raw_name or "").replace("\\", "/")).strip()
        file_id = uuid.uuid4().hex[:16]
        try:
            if not (raw_name or "").strip():
                raise ValueError("Dosya adı eksik.")
            if not data:
                raise ValueError("Dosya boş.")
            draft_allowed = SUPPORTED_EXTENSIONS if run_ocr else (set(SUPPORTED_EXTENSIONS) | {"docx", "doc", "xls", "webp"})
            try:
                safe_name, ext = validate_and_sanitize_upload(
                    raw_filename=raw_name,
                    content=data,
                    allowed_extensions=draft_allowed,
                    max_mb=settings.MAX_UPLOAD_MB,
                )
            except HTTPException as he:
                if he.status_code == 413:
                    raise
                raise ValueError(str(he.detail)) from he

            data, safe_name, ext = optimize_uploaded_image(data, safe_name, ext)
            sha256 = hashlib.sha256(data).hexdigest()
            existing_staged = next(
                (
                    prev
                    for prev in manifest["items"]
                    if prev.get("sha256") == sha256
                    and (prev.get("doc_role") or None) == norm_role
                    and prev.get("stored_name")
                ),
                None,
            )
            if existing_staged is not None:
                file_id = existing_staged["file_id"]
                stored_name = existing_staged["stored_name"]
                if not (draft_dir / stored_name).is_file():
                    (draft_dir / stored_name).write_bytes(data)
            else:
                stored_name = f"{file_id}.{ext}"
                (draft_dir / stored_name).write_bytes(data)

            item: Dict[str, Any] = {
                "file_id": file_id,
                "original_filename": safe_name,
                "stored_name": stored_name,
                "content_type": content_type,
                "size_bytes": len(data),
                "sha256": sha256,
                "ai_model": settings.OPENAI_MODEL if run_ocr else None,
                "extracted_data": None,
                "extraction_method": None,
                "doc_category": None,
                "doc_category_label": None,
                "doc_role": norm_role,
                "primary_study_code": None,
                "study_codes": [],
                "status": "STORED" if not run_ocr else "PARSED",
                "error": None,
            }
            if not run_ocr:
                cat, lbl = DRAFT_NO_OCR_ROLE_LABELS.get(norm_role or "", ("QUOTE_APPROVAL", "Teklif / Onay Belgesi"))
                item["extraction_method"] = "STORED_NO_OCR"
                item["doc_category"] = cat
                item["doc_category_label"] = lbl
                item["status"] = "STORED"
            else:
                try:
                    if norm_role == "quote_pdf":
                        parsed = document_parser.parse_price_offer_document(data, safe_name)
                    else:
                        parsed = document_parser.parse_document(data, safe_name)
                    item["extracted_data"] = parsed
                    item["extraction_method"] = parsed.get("extraction_method")
                    item["doc_category"] = parsed.get("doc_category")
                    item["doc_category_label"] = parsed.get("doc_category_label")
                    item["primary_study_code"] = parsed.get("primary_study_code")
                    item["study_codes"] = parsed.get("study_codes") or []
                    item["ai_model"] = parsed.get("ai_model") or settings.OPENAI_MODEL
                    item["status"] = "NEEDS_REVIEW" if parsed.get("needs_review") else "PARSED"
                except DocumentParsingError as exc:
                    item["status"] = "FAILED"
                    item["error"] = exc.message
            if norm_role in ("quote_pdf", "customer_approval"):
                kept_items = []
                for prev in manifest["items"]:
                    if prev.get("doc_role") == norm_role:
                        prev_stored = prev.get("stored_name")
                        if prev_stored and prev_stored != stored_name:
                            safe_unlink_upload(draft_dir, prev_stored)
                    else:
                        kept_items.append(prev)
                manifest["items"] = kept_items
            elif existing_staged is not None:
                manifest["items"] = [prev for prev in manifest["items"] if prev.get("file_id") != existing_staged["file_id"]]
            manifest["items"].append(item)
        except HTTPException:
            raise
        except ValueError as ve:
            manifest["items"].append({
                "file_id": file_id,
                "original_filename": name or raw_name or "dosya",
                "stored_name": None,
                "content_type": content_type,
                "size_bytes": len(data),
                "sha256": None,
                "status": "FAILED",
                "error": str(ve),
            })

    _save_manifest(draft_dir, manifest)
    return _build_draft_preview(manifest)


def remove_draft_document(draft_token: str, file_id: str, user: User) -> Dict[str, Any]:
    from fastapi import HTTPException

    fid = (file_id or "").strip().lower()
    if not _DRAFT_FILE_ID_RE.fullmatch(fid):
        raise HTTPException(422, "Geçersiz taslak dosya kimliği.")
    draft_dir, manifest = _load_manifest(draft_token, user)
    remaining = []
    removed = None
    for item in manifest.get("items") or []:
        if item.get("file_id") == fid:
            removed = item
        else:
            remaining.append(item)
    if removed is None:
        raise HTTPException(404, "Taslak dosya bulunamadı.")
    if removed.get("stored_name"):
        (draft_dir / removed["stored_name"]).unlink(missing_ok=True)
    if not remaining:
        shutil.rmtree(draft_dir, ignore_errors=True)
        return {
            "draft_token": None,
            "documents": [],
            "ok_count": 0,
            "failed_count": 0,
            "suggested_fields": {},
            "extracted_fields": [],
            "requested_tests": [],
        }
    manifest["items"] = remaining
    _save_manifest(draft_dir, manifest)
    return _build_draft_preview(manifest)


def discard_draft(draft_token: str, user: User) -> None:
    from fastapi import HTTPException

    try:
        draft_dir, _manifest = _load_manifest(draft_token, user)
    except HTTPException as he:
        if he.status_code == 404:
            return
        raise
    shutil.rmtree(draft_dir, ignore_errors=True)


def attach_draft_documents(
    db: Session,
    draft_token: str,
    sample: SampleRecord,
    user: User,
) -> Tuple[Dict[str, Any], Path, List[Path]]:
    """Önceden okunmuş taslak belgeleri yeniden OCR yapmadan yeni SampleRecord'a bağlar."""
    draft_dir, manifest = _load_manifest(draft_token, user)
    items = [item for item in (manifest.get("items") or []) if item.get("stored_name")]
    upload_root = Path(settings.UPLOAD_DIR).resolve()
    upload_root.mkdir(parents=True, exist_ok=True)
    label = f"{sample.study_code} — {sample.test_item_name or sample.requested_analysis or 'Numune Belgeleri'}"

    created_files: List[Path] = []
    created_docs: List[Document] = []
    results: List[Dict[str, Any]] = []
    sales_ops_attachments: Dict[str, Any] = {}

    try:
        for item in items:
            src_path = (draft_dir / item["stored_name"]).resolve()
            if src_path.parent != draft_dir or not src_path.is_file():
                results.append({
                    "filename": item["original_filename"],
                    "ok": False,
                    "error": "Geçici dosya bulunamadı.",
                })
                continue
            ext = src_path.suffix.lstrip(".") or "pdf"
            final_name = f"{datetime.utcnow():%Y%m%d%H%M%S}_{uuid.uuid4().hex[:8]}.{ext}"
            dst_path = upload_root / final_name
            shutil.copy2(src_path, dst_path)
            created_files.append(dst_path)

            doc = Document(
                original_filename=item["original_filename"],
                stored_filename=final_name,
                content_type=item.get("content_type"),
                size_bytes=item.get("size_bytes") or dst_path.stat().st_size,
                sha256=item["sha256"],
                dossier_key=sample.study_code,
                dossier_label=label,
                uploaded_by_id=user.id,
                ai_model=item.get("ai_model"),
                extracted_data=item.get("extracted_data"),
                extraction_method=item.get("extraction_method"),
                doc_category=item.get("doc_category"),
                doc_category_label=item.get("doc_category_label"),
                primary_study_code=item.get("primary_study_code"),
                study_codes=item.get("study_codes") or [],
                status=item.get("status") or "PARSED",
                error_message=item.get("error"),
            )
            db.add(doc)
            db.flush()
            created_docs.append(doc)
            doc_role = item.get("doc_role")
            if doc_role in DRAFT_NO_OCR_ROLE_LABELS:
                entry = {
                    "filename": doc.original_filename,
                    "stored_name": final_name,
                    "size_bytes": doc.size_bytes,
                    "ext": f".{ext}",
                    "actor_id": user.id,
                    "actor_name": user.full_name,
                    "actor_username": user.username,
                    "at": datetime.utcnow().isoformat(timespec="seconds"),
                }
                sales_ops_attachments[doc_role] = entry
            db.add(
                AuditLog(
                    user_id=user.id,
                    entity_name="Document",
                    entity_id=doc.id,
                    action="DOCUMENT_UPLOAD_STORED" if doc.extraction_method == "STORED_NO_OCR" else "DOCUMENT_UPLOAD_AI_PARSE",
                    new_values={
                        "filename": doc.original_filename,
                        "sha256": doc.sha256,
                        "status": doc.status,
                        "dossier_key": sample.study_code,
                        "doc_category": doc.doc_category,
                        "doc_role": doc_role,
                        "source": "samples_new_draft",
                    },
                    reason=(
                        f"{user.username}: Yeni kayıt oluştururken '{doc.original_filename}' eklendi "
                        f"({sample.study_code}); kategori: {doc.doc_category_label or '-'}, durum: {doc.status}."
                        + (f" Hata: {doc.error_message}" if doc.error_message else "")
                    ),
                )
            )
            results.append({
                "id": doc.id,
                "filename": doc.original_filename,
                "status": doc.status,
                "category": doc.doc_category,
                "category_label": doc.doc_category_label,
                "doc_role": doc_role,
                "extraction_method": doc.extraction_method,
                "uploaded_at": doc.uploaded_at.isoformat() if doc.uploaded_at else None,
                "error": doc.error_message,
                "ok": doc.status != "FAILED",
            })

        ocr_docs = [
            d
            for d in reversed(created_docs)
            if d.extraction_method != "STORED_NO_OCR" and d.doc_category != "PRICE_OFFER"
        ]
        autofill = (
            apply_document_autofill(db, sample, ocr_docs, user, study=None, related_samples=[], overwrite=False)
            if ocr_docs
            else {"applied": [], "differences": [], "fields": {}, "propagated_to": [], "requested_tests": [], "template_resolution": None}
        )
        summary = {
            "documents": results,
            "ok_count": sum(1 for r in results if r["ok"]),
            "failed_count": sum(1 for r in results if not r["ok"]),
            "applied": autofill["applied"],
            "differences": autofill["differences"],
            "propagated_to": autofill["propagated_to"],
            "requested_tests": autofill.get("requested_tests", []),
            "template_resolution": autofill.get("template_resolution"),
            "sales_ops_attachments": sales_ops_attachments,
        }
        return summary, draft_dir, created_files
    except Exception:
        for path in created_files:
            path.unlink(missing_ok=True)
        raise
