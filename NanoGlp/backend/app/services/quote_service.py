"""Quote -> Sample -> Independent Study service helpers & GLP withdraw guards."""
from __future__ import annotations

import copy
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.cytotoxicity import CytotoxicityPlateRecord, CytotoxicityReferenceFormRecord
from app.models.document import Document
from app.models.quote import Quote
from app.models.raw_data_verification import (
    RawDraftApproval,
    RawFieldVerification,
    RawManualEntry,
    RawReportApproval,
    RawScanBatch,
    RawSharedSourceLink,
)
from app.models.sample import (
    AcuteStudyForm,
    SampleFM092,
    SampleFM092Digital,
    SampleRecord,
    SampleShipment,
    SensitizationStudyForm,
)
from app.models.study import Study, StudyStatus
from app.models.study_approval import StudyApprovalStep
from app.models.study_step import StepStatus, StudyStep
from app.models.user import User
from app.services import sample_service as ss
from app.services import test_catalog_matcher as tcm


def clean_quote_analyses(raw_list: Optional[Iterable[Any]]) -> List[Dict[str, str]]:
    """Normalize editable quote analysis/method items without duplicates."""
    out: List[Dict[str, str]] = []
    seen: Set[Tuple[str, str]] = set()
    for item in raw_list or []:
        if not isinstance(item, dict):
            continue
        analysis = str(item.get("analysis") or "").strip()
        method = str(item.get("method") or "").strip()
        if not analysis:
            continue
        key = (analysis.lower(), method.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append({"analysis": analysis, "method": method})
    return out


def format_analyses_summary(analyses: List[Dict[str, str]]) -> Optional[str]:
    if not analyses:
        return None
    joined = "; ".join(
        f"{a['analysis']} · {a['method']}" if a.get("method") else a["analysis"]
        for a in analyses
        if a.get("analysis")
    )
    return joined[:255] if joined else None


def build_test_rows_from_analyses(analyses: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """Convert cleaned {analysis, method} rows into enriched requested_test payloads."""
    rows: List[Dict[str, Any]] = []
    for qa in analyses:
        aname = str(qa.get("analysis") or "").strip()
        amethod = str(qa.get("method") or "").strip()
        if not aname:
            continue
        label = f"{aname} · {amethod}" if amethod else aname
        enriched = tcm.enrich_requested_test(
            {
                "name": aname,
                "standard": amethod or None,
                "raw_label": label,
                "mark_status": "CHECKED",
                "source_page": 1,
            }
        )
        if enriched:
            enriched["display_label"] = label
            enriched["raw_label"] = label
            rows.append(enriched)
    return rows


def _extract_step01_attachments(raw_attachments: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if not isinstance(raw_attachments, dict):
        return out
    for kind in ("quote_pdf", "customer_approval"):
        entry = raw_attachments.get(kind)
        if isinstance(entry, dict) and entry.get("stored_name"):
            out[kind] = copy.deepcopy(entry)
    return out


def create_quote_for_sample(
    db: Session,
    sample: SampleRecord,
    user: User,
    *,
    quote_date: Optional[date] = None,
    valid_until: Optional[date] = None,
    quote_analyses: Optional[List[Dict[str, str]]] = None,
    attachments: Optional[Dict[str, Any]] = None,
) -> Quote:
    """Create a Quote parent container for a newly created root SampleRecord."""
    cleaned_analyses = clean_quote_analyses(quote_analyses)
    if not cleaned_analyses and sample.requested_analysis:
        cleaned_analyses = infer_analyses_from_text(sample.requested_analysis)
    quote = Quote(
        quote_no=(sample.quote_no or "").strip() or None,
        quote_date=quote_date,
        valid_until=valid_until,
        glp_type=(sample.glp_type or "GLP").strip().upper(),
        sponsor_name=(sample.sponsor_name or "").strip() or None,
        sponsor_address=(sample.sponsor_address or "").strip() or None,
        billing_company=(sample.billing_company or "").strip() or None,
        contacts=copy.deepcopy(sample.contacts) if isinstance(sample.contacts, list) else None,
        sales_manager=(sample.sales_manager or "").strip() or None,
        quote_analyses=cleaned_analyses or None,
        attachments=_extract_step01_attachments(attachments) or None,
        created_by_id=user.id if user else None,
    )
    db.add(quote)
    db.flush()
    sample.quote_id = quote.id
    sample.quote_sample_index = 1
    db.flush()
    return quote


def infer_analyses_from_text(requested_analysis: Optional[str]) -> List[Dict[str, str]]:
    """Split a semicolon-joined requested_analysis string into editable {analysis, method} items."""
    raw = str(requested_analysis or "").strip()
    if not raw:
        return []
    items: List[Dict[str, str]] = []
    for part in raw.split(";"):
        piece = part.strip()
        if not piece:
            continue
        if " · " in piece:
            name, method = piece.split(" · ", 1)
            items.append({"analysis": name.strip(), "method": method.strip()})
        elif " — " in piece:
            name, method = piece.split(" — ", 1)
            items.append({"analysis": name.strip(), "method": method.strip()})
        else:
            items.append({"analysis": piece, "method": ""})
    return clean_quote_analyses(items)


def ensure_quote_for_sample(db: Session, sample: SampleRecord, user: User) -> Quote:
    """Return existing Quote for sample, or promote a legacy standalone sample into Quote #1."""
    root = db.get(SampleRecord, sample.parent_sample_id) if sample.parent_sample_id else sample
    if root is None:
        root = sample
    if root.quote_id:
        existing = db.get(Quote, root.quote_id)
        if existing is not None:
            return existing

    # Harvest Step 01 quote_date and attachments from SampleShipment if present
    shipment_row = db.get(SampleShipment, root.id)
    rev = (shipment_row.data or {}).get("rev01") if (shipment_row and isinstance(shipment_row.data, dict)) else {}
    s01 = (rev.get("steps") or {}).get("01") if isinstance(rev, dict) else {}
    files = rev.get("files") if isinstance(rev, dict) else {}
    q_date = ss.parse_date_any((s01 or {}).get("quote_date"))

    # Infer pool analyses from child tests (if multi-test) or root requested_analysis
    children = db.query(SampleRecord).filter_by(parent_sample_id=root.id).order_by(SampleRecord.id).all()
    if children:
        pool = []
        for ch in children:
            pool.extend(infer_analyses_from_text(ch.requested_analysis))
        pool = clean_quote_analyses(pool)
    else:
        pool = infer_analyses_from_text(root.requested_analysis)

    return create_quote_for_sample(
        db,
        root,
        user,
        quote_date=q_date,
        valid_until=None,
        quote_analyses=pool,
        attachments=_extract_step01_attachments(files),
    )


def sync_quote_from_step01(
    db: Session,
    sample: SampleRecord,
    *,
    quote_no: Optional[str] = None,
    quote_date: Optional[date] = None,
    valid_until: Optional[date] = None,
    glp_type: Optional[str] = None,
    sales_manager: Optional[str] = None,
    sponsor_name: Optional[str] = None,
    sponsor_address: Optional[str] = None,
    billing_company: Optional[str] = None,
    contacts: Optional[List[Dict[str, Any]]] = None,
    attachments: Optional[Dict[str, Any]] = None,
    overwrite_metadata: bool = False,
    sync_quote_no_to_siblings: bool = True,
) -> Optional[Quote]:
    """Mirror Step 01 / Sales edits or uploaded quote/approval files onto the parent Quote (and sync quote_no to siblings)."""
    if sample.parent_sample_id or not sample.quote_id:
        return None
    quote = db.get(Quote, sample.quote_id)
    if quote is None:
        return None
    quote_no_changed = False
    if quote_no is not None:
        clean_qno = quote_no.strip() or None
        if clean_qno and quote.quote_no != clean_qno:
            quote.quote_no = clean_qno
            quote_no_changed = True
    if quote_date is not None:
        quote.quote_date = quote_date
    if valid_until is not None:
        quote.valid_until = valid_until
    if glp_type and glp_type.strip():
        quote.glp_type = glp_type.strip().upper()
    if sales_manager and sales_manager.strip():
        quote.sales_manager = sales_manager.strip()
    if sponsor_name and sponsor_name.strip() and (overwrite_metadata or not quote.sponsor_name):
        quote.sponsor_name = sponsor_name.strip()
    if sponsor_address and sponsor_address.strip() and (overwrite_metadata or not quote.sponsor_address):
        quote.sponsor_address = sponsor_address.strip()
    if billing_company and billing_company.strip() and (overwrite_metadata or not quote.billing_company):
        quote.billing_company = billing_company.strip()
    if contacts and (overwrite_metadata or not quote.contacts):
        quote.contacts = copy.deepcopy(contacts)
    if attachments:
        cur = copy.deepcopy(quote.attachments or {})
        cur.update(_extract_step01_attachments(attachments))
        quote.attachments = cur or None
    if quote_no_changed and sync_quote_no_to_siblings:
        siblings = (
            db.query(SampleRecord)
            .filter(SampleRecord.quote_id == quote.id, SampleRecord.parent_sample_id.is_(None), SampleRecord.id != sample.id)
            .all()
        )
        for sib in siblings:
            sib.quote_no = quote.quote_no
            ss.sync_requested_test_shared_fields(db, sib, {"quote_no"})
    db.flush()
    return quote


def next_quote_sample_index(db: Session, quote_id: int) -> int:
    rows = (
        db.query(SampleRecord.quote_sample_index)
        .filter(SampleRecord.quote_id == quote_id, SampleRecord.parent_sample_id.is_(None))
        .all()
    )
    if not rows:
        return 1
    max_idx = max((int(r[0]) for r in rows if r[0] is not None), default=0)
    return max(max_idx, len(rows)) + 1


def build_quote_summaries_bulk(
    db: Session,
    quote_ids: Iterable[Optional[int]],
    *,
    root_samples: Optional[List[SampleRecord]] = None,
) -> Dict[int, Dict[str, Any]]:
    """Fetch quote summaries for a set of quote_ids in at most 1-2 queries (zero N+1)."""
    qids = sorted({int(qid) for qid in quote_ids if qid is not None})
    if not qids:
        return {}
    quotes = db.query(Quote).filter(Quote.id.in_(qids)).all()
    if not quotes:
        return {}
    quotes_by_id = {q.id: q for q in quotes}

    if root_samples is not None:
        siblings_by_quote: Dict[int, List[SampleRecord]] = {}
        for s in root_samples:
            if s.quote_id in quotes_by_id and not s.parent_sample_id:
                siblings_by_quote.setdefault(s.quote_id, []).append(s)
    else:
        sib_rows = (
            db.query(SampleRecord)
            .filter(SampleRecord.quote_id.in_(qids), SampleRecord.parent_sample_id.is_(None))
            .all()
        )
        siblings_by_quote = {}
        for s in sib_rows:
            siblings_by_quote.setdefault(s.quote_id, []).append(s)

    out: Dict[int, Dict[str, Any]] = {}
    for qid, q in quotes_by_id.items():
        sibs = sorted(
            siblings_by_quote.get(qid, []),
            key=lambda s: (s.quote_sample_index if s.quote_sample_index is not None else 999999, s.id),
        )
        att = q.attachments if isinstance(q.attachments, dict) else {}
        sib_list = [
            {
                "id": s.id,
                "request_code": s.request_code,
                "display_study_code": s.display_study_code,
                "sample_index": s.quote_sample_index or (idx + 1),
                "position": idx + 1,
                "test_item_name": s.test_item_name,
                "requested_analysis": s.requested_analysis,
                "expected_arrival_date": s.expected_arrival_date.isoformat() if s.expected_arrival_date else None,
                "istanbul_arrival_date": s.istanbul_arrival_date.isoformat() if s.istanbul_arrival_date else None,
                "lab_arrival_date": s.lab_arrival_date.isoformat() if s.lab_arrival_date else None,
                "stored_status": s.stored_status,
            }
            for idx, s in enumerate(sibs)
        ]
        out[qid] = {
            "id": q.id,
            "quote_no": q.quote_no,
            "quote_date": q.quote_date.isoformat() if q.quote_date else None,
            "valid_until": q.valid_until.isoformat() if q.valid_until else None,
            "glp_type": q.glp_type or "GLP",
            "sponsor_name": q.sponsor_name,
            "sponsor_address": q.sponsor_address,
            "billing_company": q.billing_company,
            "sales_manager": q.sales_manager,
            "quote_analyses": list(q.quote_analyses or []),
            "has_quote_pdf": bool(att.get("quote_pdf")),
            "has_customer_approval": bool(att.get("customer_approval")),
            "sample_count": len(sib_list),
            "siblings": sib_list,
        }
    return out


def build_quote_summary_for_sample(
    db: Session,
    sample: SampleRecord,
    *,
    bulk_map: Optional[Dict[int, Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    """Build per-sample quote_summary including its 1-based position among siblings."""
    root = sample.parent_sample if (sample.parent_sample_id and sample.parent_sample is not None) else (
        db.get(SampleRecord, sample.parent_sample_id) if sample.parent_sample_id else sample
    )
    if root is None or not root.quote_id:
        return None
    if bulk_map is not None:
        base = bulk_map.get(root.quote_id)
    else:
        base = build_quote_summaries_bulk(db, [root.quote_id]).get(root.quote_id)
    if base is None:
        return None
    pos = next((s["position"] for s in base["siblings"] if s["id"] == root.id), 1)
    return {
        **base,
        "sample_index": root.quote_sample_index or pos,
        "sample_position": pos,
    }


def check_withdraw_test_eligibility(db: Session, sample: SampleRecord) -> Tuple[bool, Optional[str]]:
    """
    GLP integrity guard for Sales/SYSADMIN withdrawing a dropped requested test (child SampleRecord).
    Returns (eligible, block_reason).
    """
    if not sample.parent_sample_id:
        return False, "Yalnızca bir numune talebine bağlı alt test kaydı çıkarılabilir; ana numune için 'Çalışmayı İptal Et' işlemini kullanın."

    parent = db.get(SampleRecord, sample.parent_sample_id)
    if parent is not None:
        if (parent.stored_status or "").upper() == "CANCELLED":
            return False, "İptal edilmiş numune talebinden test çıkarılamaz."
        p_ship = db.get(SampleShipment, parent.id)
        p_rev = (p_ship.data or {}).get("rev01") if (p_ship and isinstance(p_ship.data, dict)) else None
        if isinstance(p_rev, dict) and p_rev.get("cancelled"):
            return False, "İptal edilmiş numune talebinden test çıkarılamaz."

    if sample.official_study_code:
        return False, "Resmî çalışma kodu atanmış test buradan çıkarılamaz; iptal veya sistem yöneticisi işlemi gerekir."

    if (sample.stored_status or "").upper() in ("ONGOING", "IN_PROGRESS", "COMPLETED"):
        return False, "Devam eden veya tamamlanmış test çıkarılamaz."

    if any((sample.planned_start, sample.planned_end)):
        return False, "Planlama takvimi veya tarihleri oluşturulmuş test çıkarılamaz."

    if any((sample.experiment_start_date, sample.experiment_end_date, sample.draft_report_date, sample.final_report_date)):
        return False, "Deney veya rapor tarihi kaydedilmiş test çıkarılamaz."

    wf = sample.workflow if isinstance(sample.workflow, dict) else {}
    for wf_key, st in wf.items():
        if not (str(wf_key).isdigit() and int(wf_key) not in ss.REQUEST_SHARED_STEPS):
            continue
        if not isinstance(st, dict):
            continue
        approvals = st.get("approvals") or {}
        has_signed = isinstance(approvals, dict) and any(bool(v) for v in approvals.values())
        has_progress = any(
            bool(st.get(k))
            for k in ("done", "done_at", "order_date", "received_date", "delivered_date")
        )
        if has_signed or has_progress:
            if str(wf_key) in ("6", "11"):
                return False, "Plan veya final raporu imzalanmış test çıkarılamaz."
            return False, "İş akışı adımı ilerlemiş (etik kurul, hayvan siparişi veya rapor adımı girilmiş) test çıkarılamaz."

    lab_r2 = wf.get("lab_rev02")
    if isinstance(lab_r2, dict):
        for sec_key in ("trm_acceptance", "ethics", "animal", "draft_report", "final_report"):
            sec = lab_r2.get(sec_key)
            if not isinstance(sec, dict):
                continue
            sigs = sec.get("signatures") or {}
            if (
                any(bool(sec.get(k)) for k in ("done", "order_date", "received_date", "sent_date", "approved", "sent_at"))
                or (isinstance(sigs, dict) and any(bool(v) for v in sigs.values()))
            ):
                return False, "Laboratuvar iş akışı ilerlemiş (TRM kabul, etik kurul, hayvan siparişi veya rapor adımı girilmiş) test çıkarılamaz."

    # Check sample-scoped raw data tables
    for raw_model in (AcuteStudyForm, SensitizationStudyForm, SampleFM092, SampleFM092Digital):
        if db.query(raw_model.sample_id).filter(raw_model.sample_id == sample.id).first() is not None:
            return False, "Ham veri kaydı bulunan test çıkarılamaz."

    # Check linked Study (status + active schedule steps + study-scoped raw data / official approvals)
    linked_study = ss.find_study(db, sample.study_code)
    if linked_study is not None:
        if linked_study.status in (StudyStatus.APPROVED, StudyStatus.IN_PROGRESS, StudyStatus.REPORTING, StudyStatus.COMPLETED):
            return False, "Onaylanmış, devam eden, rapor aşamasındaki veya tamamlanmış GLP çalışması çıkarılamaz."
        active_step = (
            db.query(StudyStep.id)
            .filter(
                StudyStep.study_id == linked_study.id,
                (
                    StudyStep.status.in_((StepStatus.IN_PROGRESS, StepStatus.COMPLETED))
                    | StudyStep.actual_start.is_not(None)
                    | StudyStep.actual_end.is_not(None)
                ),
            )
            .first()
        )
        if active_step is not None:
            return False, "Başlatılmış veya tamamlanmış çalışma adımı bulunan test çıkarılamaz."
        for study_guard_model, msg in (
            (RawManualEntry, "Dijital ham veri kaydı bulunan çalışma çıkarılamaz."),
            (RawScanBatch, "Ham veri taraması yüklenmiş çalışma çıkarılamaz."),
            (RawFieldVerification, "Ham veri doğrulama kaydı bulunan çalışma çıkarılamaz."),
            (RawSharedSourceLink, "Ortak ham veri kaynağı bağlı çalışma çıkarılamaz."),
            (RawDraftApproval, "Müşteri taslak onayı kaydedilmiş çalışma çıkarılamaz."),
            (RawReportApproval, "Final rapor onayı kaydedilmiş çalışma çıkarılamaz."),
            (CytotoxicityPlateRecord, "Sitotoksisite plaka kaydı bulunan çalışma çıkarılamaz."),
            (CytotoxicityReferenceFormRecord, "Sitotoksisite referans formu kaydedilmiş çalışma çıkarılamaz."),
        ):
            if db.query(study_guard_model.id).filter(study_guard_model.study_id == linked_study.id).first() is not None:
                return False, msg
        if (
            db.query(StudyApprovalStep.id)
            .filter(StudyApprovalStep.study_id == linked_study.id, StudyApprovalStep.status == "APPROVED")
            .first()
            is not None
        ):
            return False, "Onay adımı tamamlanmış çalışma çıkarılamaz."

    return True, None


def _collect_filenames_from_files_dict(files_dict: Any) -> Set[str]:
    names: Set[str] = set()
    if not isinstance(files_dict, dict):
        return names
    for val in files_dict.values():
        if isinstance(val, dict) and val.get("stored_name"):
            names.add(str(val["stored_name"]))
        elif isinstance(val, list):
            for entry in val:
                if isinstance(entry, dict) and entry.get("stored_name"):
                    names.add(str(entry["stored_name"]))
    return names


def collect_protected_filenames(
    db: Session,
    *,
    exclude_sample_ids: Optional[Iterable[int]] = None,
    exclude_quote_ids: Optional[Iterable[int]] = None,
) -> Set[str]:
    """Collect all stored filenames still referenced by surviving Quotes or SampleShipments."""
    ex_samples = {int(x) for x in (exclude_sample_ids or [])}
    ex_quotes = {int(x) for x in (exclude_quote_ids or [])}
    protected: Set[str] = set()

    q_query = db.query(Quote.id, Quote.attachments)
    for qid, att in q_query.all():
        if qid in ex_quotes:
            continue
        protected.update(_collect_filenames_from_files_dict(att))

    sh_query = db.query(SampleShipment.sample_id, SampleShipment.data)
    for sid, data in sh_query.all():
        if sid in ex_samples or not isinstance(data, dict):
            continue
        rev = data.get("rev01")
        if isinstance(rev, dict):
            protected.update(_collect_filenames_from_files_dict(rev.get("files")))
        protected.update(_collect_filenames_from_files_dict(data.get("attachments")))
    return protected


def cleanup_orphan_quotes(db: Session, candidate_quote_ids: Iterable[Optional[int]]) -> List[str]:
    """Delete any Quote that no longer has any linked SampleRecord; return newly unreferenced stored_names."""
    qids = sorted({int(qid) for qid in candidate_quote_ids if qid is not None})
    if not qids:
        return []
    candidates: List[str] = []
    deleted_qids: Set[int] = set()
    for qid in qids:
        remaining = db.query(SampleRecord.id).filter(SampleRecord.quote_id == qid).first()
        if remaining is not None:
            continue
        quote = db.get(Quote, qid)
        if quote is None:
            continue
        candidates.extend(_collect_filenames_from_files_dict(quote.attachments))
        db.delete(quote)
        deleted_qids.add(qid)
    if not deleted_qids:
        return []
    db.flush()
    if not candidates:
        return []
    protected = collect_protected_filenames(db)
    orphan_files: List[str] = []
    for sf in sorted(set(candidates)):
        if sf in protected:
            continue
        still_doc = db.query(Document.id).filter(Document.stored_filename == sf).first()
        if still_doc is None:
            orphan_files.append(sf)
    return orphan_files
