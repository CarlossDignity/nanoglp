"""GLP Satış ve Operasyon İş Akışı (Rev.01) — Strict 11-step sequential workflow (01–10 + 08A).

Persists state inside SampleShipment.data["rev01"] with optimistic locking (revision)
and AuditLog entries while syncing canonical columns on SampleRecord cleanly.
"""

from __future__ import annotations

import copy
import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.orm.exc import StaleDataError

from app.config import settings
from app.models.audit_log import AuditLog
from app.services.audit_trail import record_audit_event
from app.models.document import Document
from app.models.sample import SampleRecord, SampleShipment
from app.models.user import User, has_role
from app.utils.security import has_capability
from app.services import document_ingest as di
from app.services import fm060_sponsor_agreement as fm060
from app.services import sample_service as ss
from app.services import permission_redaction as redaction
from app.services.document_parser import SUPPORTED_EXTENSIONS
from app.services.templates import TEMPLATES, get_template, resolve_template_code
from app.utils.facility_time import facility_today
from app.utils.file_security import (
    is_stored_file_referenced,
    optimize_uploaded_image,
    safe_unlink_upload,
    validate_and_sanitize_upload,
)

STEP_ORDER: Tuple[str, ...] = ("01", "02", "03", "04", "05", "06", "07", "08", "09", "10")
STEP_SCHEMA_VERSION = "rev01_v2"
MONTH_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def format_ym_tr(ym: Optional[str]) -> Optional[str]:
    if not ym:
        return None
    m = MONTH_RE.match(str(ym).strip())
    if not m:
        return str(ym).strip() or None
    return f"{m.group(2)}.{m.group(1)}"


def is_rev02_enforced(sample: SampleRecord, row: Optional[SampleShipment] = None) -> bool:
    wf = sample.workflow if isinstance(sample.workflow, dict) else {}
    lab = wf.get("lab_rev02")
    if isinstance(lab, dict) and lab.get("enforced") is True:
        return True
    if row is not None and isinstance(row.data, dict):
        rev = row.data.get("rev01")
        if isinstance(rev, dict) and rev.get("rev02_enforced") is True:
            return True
    return False

STEP_META: Dict[str, Dict[str, str]] = {
    "01": {
        "no": "01",
        "role_label": "Satış Sorumlusu",
        "title": "Teklif ve Müşteri Onay Beyanı",
        "desc": "GLP/Non-GLP türü, teklif bilgileri, satış sorumlusu, teklif PDF'i ve müşteri onay beyanı kaydedilir.",
    },
    "02": {
        "no": "02",
        "role_label": "Satış Sorumlusu",
        "title": "TIIS, CoA, MSDS/SDS ve Destekleyici Belgeler",
        "desc": "TIIS, CoA, MSDS/SDS belgeleri yüklenir; test maddesi, sponsor, analizler ve ilgili kişiler kontrol edilip kaydedilir.",
    },
    "03": {
        "no": "03",
        "role_label": "GLP Test Birim Yöneticisi",
        "title": "Belge İnceleme, Onay, Alan Hesabı ve Numune Miktarı",
        "desc": "Belgeler incelenir; onaylanmazsa gerekçeyle 02. adıma geri döner. Onayda alan hesabı ve gerekli numune miktarı girilir.",
    },
    "04": {
        "no": "04",
        "role_label": "Satış Destek Personeli",
        "title": "Ödeme Durumu, İstanbul Numune Gelişi ve Numune Fotoğrafları",
        "desc": "Ödeme durumu ve tutarı girilir. 'Numune İstanbul'a geldi mi?' Evet olmadan 05. adıma geçilemez; numune İstanbul'a ulaştıktan sonra numune fotoğrafları burada eklenir.",
    },
    "05": {
        "no": "05",
        "role_label": "GLP Laboratuvar Müdürü · Çalışma Yöneticisi",
        "title": "Tahmini Analiz Dönemi (Ay Bazlı) & ÇY Ataması",
        "desc": "Lab Müdürü her test için Çalışma Yöneticisini atar; ÇY ay bazlı (AA.YYYY) tahmini analiz dönemini girer, Lab Müdürü onaylayınca FM.060 sözleşmesine ve Draft Study Plan'a aktarılır.",
    },
    "06": {
        "no": "06",
        "role_label": "Sistem / Satış Destek Personeli",
        "title": "Sponsor Sözleşmesi (FM.060) Oluşturma",
        "desc": "Sponsor sözleşmesindeki tüm alanlar kontrol edilip tamamlanır ve FM.060 Word sözleşmesi otomatik oluşturulur.",
    },
    "07": {
        "no": "07",
        "role_label": "Satış Destek Personeli",
        "title": "İmzalı Sponsor Sözleşmesi Yükleme",
        "desc": "Islak imzalı sponsor sözleşmesi portala yüklenir.",
    },
    "08": {
        "no": "08",
        "role_label": "GLP Numune Kabul Sorumlusu + GLP Test Birim Yöneticisi",
        "title": "Çift Sevkiyat Onayı",
        "desc": "Kargolama öncesinde GLP Numune Kabul Sorumlusu ve GLP Test Birim Yöneticisi ayrı kişiler olarak sevkiyat onayı verir.",
    },
    "09": {
        "no": "09",
        "role_label": "Satış Destek Personeli · Numune Kabul",
        "title": "Kargo İç / Dış Fotoğrafları ve Edirne Teslim Kaydı",
        "desc": "Sevkiyat onayı sonrası kargo iç ve dış görselleri ayrı yüklenir; ardından Numune Kabul tek tıkla Edirne teslimini (otomatik tarihle) kaydeder.",
    },
    "10": {
        "no": "10",
        "role_label": "Satış Destek Personeli",
        "title": "Fatura Yükleme ve Ödeme Tamamlandı",
        "desc": "04. adım sonrası her an fatura yüklenir ve ödeme güncellenir. Fatura yüklü olarak 'Ödeme Tamamlandı' işaretlendiğinde Taslak Rapor gönderimi açılır.",
    },
}

FILE_STEP_AND_ROLES: Dict[str, Tuple[str, str]] = {
    "quote_pdf": ("01", "step_01"),
    "customer_approval": ("01", "step_01"),
    "sample_photos": ("04", "step_04"),
    "signed_agreement": ("07", "step_07"),
    "shipment_photo": ("09", "step_09_cargo"),
    "shipment_photo_inside": ("09", "step_09_cargo"),
    "shipment_photo_outside": ("09", "step_09_cargo"),
    "invoice_file": ("10", "step_10"),
}

ALLOWED_UPLOAD_EXTENSIONS = set(SUPPORTED_EXTENSIONS) | {"jpg", "jpeg", "png", "pdf", "docx", "doc", "xlsx", "xls"}
PHOTO_UPLOAD_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "pdf"}

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
}


class StepActionPayload(BaseModel):
    revision: int = Field(ge=0)
    # Step 01
    glp_type: Optional[str] = Field(default=None, max_length=20)
    sponsor_name: Optional[str] = Field(default=None, max_length=255)
    sponsor_address: Optional[str] = Field(default=None, max_length=1000)
    billing_company: Optional[str] = Field(default=None, max_length=255)
    requested_analysis: Optional[str] = Field(default=None, max_length=500)
    test_item_name: Optional[str] = Field(default=None, max_length=255)
    quote_no: Optional[str] = Field(default=None, max_length=100)
    quote_date: Optional[date] = None
    sales_manager: Optional[str] = Field(default=None, max_length=255)
    contacts: Optional[List[Dict[str, str]]] = None
    complete: Optional[bool] = None
    # Step 02
    supporting_note: Optional[str] = Field(default=None, max_length=500)
    # Step 03
    decision: Optional[Literal["APPROVE", "REJECT", "RETURN"]] = None
    area_calculation: Optional[str] = Field(default=None, max_length=500)
    required_quantity: Optional[str] = Field(default=None, max_length=255)
    reason: Optional[str] = Field(default=None, max_length=500)
    # Step 04
    payment_status: Optional[str] = Field(default=None, max_length=120)
    payment_amount: Optional[str] = Field(default=None, max_length=80)
    payment_currency: Optional[str] = Field(default=None, max_length=16)
    arrived_istanbul: Optional[bool] = None
    istanbul_arrival_date: Optional[date] = None
    # Step 05 (Rev.02 per-test monthly tentative period + legacy exact date fallback)
    step05_action: Optional[Literal["assign_sd", "submit_months", "approve", "return"]] = None
    target_sample_id: Optional[int] = None
    assigned_sd_id: Optional[int] = None
    tentative_start_month: Optional[str] = Field(default=None, max_length=16)
    tentative_end_month: Optional[str] = Field(default=None, max_length=16)
    analysis_start_date: Optional[date] = None
    analysis_end_date: Optional[date] = None
    auto_calculate_end: Optional[bool] = False
    template_code: Optional[str] = Field(default=None, max_length=64)
    # Step 08
    cargo_note: Optional[str] = Field(default=None, max_length=500)
    # Step 08A / Cancel
    cancelled: Optional[bool] = None
    cancel_reason: Optional[str] = Field(default=None, max_length=500)
    # Step 09
    approval_slot: Optional[Literal["receiving", "tby", "edirne_receipt"]] = None
    edirne_receipt_date: Optional[date] = None
    # Step 10
    invoice_no: Optional[str] = Field(default=None, max_length=120)
    final_payment_amount: Optional[str] = Field(default=None, max_length=80)
    payment_completed: Optional[bool] = None


class GenerateAgreementPayload(BaseModel):
    revision: int = Field(ge=0)
    fields: fm060.FM060AgreementInput


class EarlyCancelPayload(BaseModel):
    revision: int = Field(ge=0)
    cancel_reason: str = Field(min_length=3, max_length=500)


def _stamp(user: User, **extra: Any) -> Dict[str, Any]:
    return {
        **extra,
        "actor_id": user.id,
        "actor_name": user.full_name,
        "actor_username": user.username,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "facility_date": facility_today().isoformat(),
    }


def role_flags(user: User, sample_permissions: Dict[str, Any]) -> Dict[str, bool]:
    admin = has_role(user, *ss.SUPER_ROLES)
    s01 = has_capability(user, "workflow.step_01")
    s02 = has_capability(user, "workflow.step_02")
    s03 = has_capability(user, "workflow.step_03")
    s04 = has_capability(user, "workflow.step_04")
    s05 = has_capability(user, "workflow.step_05")
    s05_assign_sd = has_capability(user, "workflow.step_05_assign_sd")
    s05_sd_dates = has_capability(user, "workflow.step_05_sd_dates")
    s06 = has_capability(user, "workflow.step_06")
    s07 = has_capability(user, "workflow.step_07")
    s08_tby = has_capability(user, "workflow.step_08_tby")
    s08_rec = has_capability(user, "workflow.step_08_receiving")
    s09_cargo = has_capability(user, "workflow.step_09_cargo")
    s10 = has_capability(user, "workflow.step_10")
    return {
        "admin": admin,
        "sales": bool(s01 or s02),
        "sales_support": bool(s04 or s06 or s07 or s09_cargo or s10),
        "tby": bool(s03 or s08_tby),
        "lab_manager": bool(s05 or s05_assign_sd),
        "receiving": bool(s08_rec),
        "glptotlp": bool(has_capability(user, "sample.assign_study_code")),
        "cancel": bool(has_capability(user, "sample.cancel")),
        "step_01": bool(s01),
        "step_02": bool(s02),
        "step_03": bool(s03),
        "step_04": bool(s04),
        "step_05": bool(s05),
        "step_05_assign_sd": bool(s05_assign_sd),
        "step_05_sd_dates": bool(s05_sd_dates),
        "step_06": bool(s06),
        "step_07": bool(s07),
        "step_08_tby": bool(s08_tby),
        "step_08_receiving": bool(s08_rec),
        "step_09_cargo": bool(s09_cargo),
        "step_10": bool(s10),
    }


def _assert_role(flags: Dict[str, bool], key: str, role_label: str) -> None:
    if not flags.get(key):
        raise HTTPException(403, f"Bu işlem için '{role_label}' veya Sistem Yöneticisi yetkisi gereklidir.")


def _default_rev01(sample: SampleRecord) -> Dict[str, Any]:
    return {
        "version": "rev01",
        "step_schema": STEP_SCHEMA_VERSION,
        "initialized": True,
        "steps": {
            "01": {
                "glp_type": sample.glp_type or "GLP",
                "billing_company": sample.billing_company or "",
                "quote_no": sample.quote_no or "",
                "quote_date": None,
                "sales_manager": sample.sales_manager or "",
                "done": False,
            },
            "02": {
                "done": False,
                "ocr_document_ids": [],
                "sponsor_name": sample.sponsor_name or "",
                "requested_analysis": sample.requested_analysis or "",
                "test_item_name": sample.test_item_name or "",
            },
            "03": {"done": False, "history": []},
            "04": {
                "done": False,
                "payment_status": sample.payment_status or "",
                "payment_amount": "",
                "payment_currency": "EUR",
                "arrived_istanbul": True if sample.istanbul_arrival_date else None,
                "istanbul_arrival_date": sample.istanbul_arrival_date.isoformat() if sample.istanbul_arrival_date else None,
            },
            "05": {
                "done": False,
                "analysis_start_date": sample.planned_start.isoformat() if sample.planned_start else None,
                "analysis_end_date": sample.planned_end.isoformat() if sample.planned_end else None,
            },
            "06": {"done": False},
            "07": {"done": False},
            "08": {"done": False, "approvals": {}, "history": []},
            "09": {"done": False},
            "10": {"done": False},
        },
        "files": {},
        "cancelled": None,
    }


def _normalize_rev01_v2(rev: Dict[str, Any]) -> Dict[str, Any]:
    """Migrate pre-v2 Rev.01 records (08=cargo, 08A=cancel, 09=dual approval) safely in-place."""
    steps = rev.setdefault("steps", {})
    if rev.get("step_schema") != STEP_SCHEMA_VERSION:
        old_08 = dict(steps.get("08") or {})
        old_09 = dict(steps.get("09") or {})
        old_08_looks_cargo = ("approvals" not in old_08) and (
            "cargo_note" in old_08 or "returned_from_09" in old_08 or "approvals" in old_09 or "08A" in steps
        )
        if old_08_looks_cargo:
            new_08: Dict[str, Any] = {
                "done": bool(old_09.get("done")),
                "approvals": dict(old_09.get("approvals") or {}),
                "history": list(old_09.get("history") or []),
            }
            if old_09.get("completed"):
                new_08["completed"] = old_09["completed"]
            if old_09.get("last_return"):
                new_08["last_return"] = old_09["last_return"]

            new_09: Dict[str, Any] = {"done": bool(old_08.get("done"))}
            if old_08.get("cargo_note") is not None:
                new_09["cargo_note"] = old_08["cargo_note"]
            if old_08.get("completed"):
                new_09["completed"] = old_08["completed"]
            if old_09.get("edirne_receipt"):
                new_09["edirne_receipt"] = old_09["edirne_receipt"]

            steps["08"] = new_08
            steps["09"] = new_09
            if old_08.get("returned_from_09") and not new_08["done"]:
                steps.setdefault("07", {})["returned_from_08"] = old_08["returned_from_09"]
        steps.pop("08A", None)
        rev["step_schema"] = STEP_SCHEMA_VERSION

    for k in STEP_ORDER:
        steps.setdefault(k, {})
    steps["08"].setdefault("approvals", {})
    steps["08"].setdefault("history", [])
    rev.setdefault("files", {})
    return rev


def is_legacy_record(sample: SampleRecord, row: Optional[SampleShipment]) -> bool:
    """Detect pre-Rev.01 historical/existing records that should not be hard-locked retroactively."""
    if row and isinstance(row.data, dict) and isinstance(row.data.get("rev01"), dict):
        return bool(row.data["rev01"].get("legacy_origin"))
    wf = sample.workflow if isinstance(sample.workflow, dict) else {}
    if wf.get("_legacy_archive") or wf.get("_legacy_ongoing"):
        return True
    if row and isinstance(row.data, dict) and any(row.data.get(k) for k in ("submission", "dispatch", "receipt", "approvals")):
        return True
    if sample.planned_start or sample.experiment_start_date or sample.draft_report_date or sample.final_report_date:
        return True
    if any(isinstance(v, dict) and (v.get("done") or v.get("approvals")) for k, v in wf.items() if not str(k).startswith("_")):
        return True
    return False


def _get_or_init_rev01(sample: SampleRecord, data: Dict[str, Any], *, legacy: bool = False) -> Dict[str, Any]:
    rev = data.get("rev01")
    if not isinstance(rev, dict):
        rev = _default_rev01(sample)
        if legacy:
            rev["legacy_origin"] = True
        data["rev01"] = rev
    return _normalize_rev01_v2(rev)


def _active_study_directors(db: Session) -> List[Dict[str, Any]]:
    from app.models.user import UserRole
    rows = (
        db.query(User)
        .filter(User.is_active.is_(True), User.with_role(UserRole.STUDY_DIRECTOR))
        .order_by(User.full_name.asc(), User.id.asc())
        .all()
    )
    return [
        {"id": u.id, "username": u.username, "full_name": u.full_name}
        for u in rows
        if (u.username or "").strip().lower() != "yigit"
    ]


def _sync_step05_test_periods(db: Session, sample: SampleRecord, s05: Dict[str, Any], *, rev02_enforced: bool) -> List[Dict[str, Any]]:
    """Sync Step 05 per-test monthly period entries with current active child tests (or root sample)."""
    from app.services import sample_requested_tests as srt

    children = srt.children_for(db, sample)
    targets = children if children else [sample]
    existing_raw = s05.get("test_periods")
    existing_map: Dict[int, Dict[str, Any]] = {}
    if isinstance(existing_raw, list):
        for entry in existing_raw:
            if isinstance(entry, dict) and entry.get("sample_id") is not None:
                try:
                    existing_map[int(entry["sample_id"])] = dict(entry)
                except (TypeError, ValueError):
                    pass
    elif isinstance(existing_raw, dict):
        for k, entry in existing_raw.items():
            if isinstance(entry, dict):
                try:
                    existing_map[int(k)] = dict(entry)
                except (TypeError, ValueError):
                    pass

    synced: List[Dict[str, Any]] = []
    for rec in targets:
        cur = existing_map.get(rec.id)
        label = (
            (rec.confirmed_test or {}).get("display_label")
            or (rec.confirmed_test or {}).get("raw_label")
            or rec.requested_analysis
            or rec.display_study_code
            or f"Test #{rec.id}"
        )
        if cur is None:
            sd_user = ss.match_study_director(db, rec.study_director_name) if rec.study_director_name else None
            cur = {
                "sample_id": rec.id,
                "test_label": label,
                "official_study_code": rec.official_study_code,
                "assigned_sd_id": sd_user.id if sd_user else None,
                "assigned_sd_name": sd_user.full_name if sd_user else (rec.study_director_name or None),
                "tentative_start_month": None,
                "tentative_end_month": None,
                "status": "AWAITING_SD_DATES" if sd_user else "AWAITING_SD_ASSIGNMENT",
                "sd_submitted": None,
                "lab_manager_review": None,
                "history": [],
            }
        else:
            cur["test_label"] = label
            cur["official_study_code"] = rec.official_study_code
            if not cur.get("assigned_sd_id") and rec.study_director_name:
                sd_user = ss.match_study_director(db, rec.study_director_name)
                if sd_user:
                    cur["assigned_sd_id"] = sd_user.id
                    cur["assigned_sd_name"] = sd_user.full_name
                    if cur.get("status") == "AWAITING_SD_ASSIGNMENT":
                        cur["status"] = "AWAITING_SD_DATES"
        cur["start_label"] = format_ym_tr(cur.get("tentative_start_month"))
        cur["end_label"] = format_ym_tr(cur.get("tentative_end_month"))
        synced.append(cur)

    s05["test_periods"] = synced

    approved_starts = [e["tentative_start_month"] for e in synced if e.get("status") == "APPROVED" and e.get("tentative_start_month")]
    approved_ends = [e["tentative_end_month"] for e in synced if e.get("status") == "APPROVED" and e.get("tentative_end_month")]
    all_starts = [e["tentative_start_month"] for e in synced if e.get("tentative_start_month")]
    all_ends = [e["tentative_end_month"] for e in synced if e.get("tentative_end_month")]

    if synced and all(e.get("status") == "APPROVED" and e.get("tentative_start_month") and e.get("tentative_end_month") for e in synced):
        s05["tentative_start_month"] = min(approved_starts)
        s05["tentative_end_month"] = max(approved_ends)
        s05["done"] = True
    else:
        if rev02_enforced or any(e.get("tentative_start_month") or e.get("assigned_sd_id") for e in synced):
            # Re-open Step 05 only if not already legacy exact-date completed without rev02_enforced
            if rev02_enforced or not s05.get("analysis_start_date"):
                s05["done"] = False
        s05["tentative_start_month"] = min(all_starts) if all_starts else None
        s05["tentative_end_month"] = max(all_ends) if all_ends else None
    return synced


def _any_trm_accepted(db: Session, root: SampleRecord) -> bool:
    from app.services import sample_requested_tests as srt

    for rec in [root] + list(srt.children_for(db, root)):
        if (((rec.workflow or {}).get("lab_rev02") or {}).get("trm_acceptance") or {}).get("done"):
            return True
    return False


def _any_draft_report_sent(db: Session, root: SampleRecord) -> bool:
    from app.services import sample_requested_tests as srt

    for rec in [root] + list(srt.children_for(db, root)):
        if (((rec.workflow or {}).get("lab_rev02") or {}).get("draft_report") or {}).get("sent"):
            return True
    return False


def is_step05_locked_for_test_mutation(db: Session, root: SampleRecord) -> Optional[str]:
    row = db.get(SampleShipment, root.id)
    if row is None or not isinstance(row.data, dict):
        return None
    rev = row.data.get("rev01")
    if not isinstance(rev, dict):
        return None
    return _step_post_lock_error(rev, "05")


def sync_and_persist_step05_for_root(db: Session, root: SampleRecord) -> None:
    """Persist Step 05 test_periods & done status inside multi-test add/withdraw/confirm transactions."""
    row = db.get(SampleShipment, root.id)
    if row is None or not isinstance(row.data, dict):
        return
    if not isinstance(row.data.get("rev01"), dict):
        return
    data = copy.deepcopy(row.data)
    rev = data["rev01"]
    steps = rev.setdefault("steps", {})
    s05 = steps.setdefault("05", {})
    enforced = is_rev02_enforced(root, row)
    prev_done = bool(s05.get("done"))
    _sync_step05_test_periods(db, root, s05, rev02_enforced=enforced)
    if prev_done and not s05.get("done"):
        s05["completed"] = None
    row.data = data
    row.revision = int(row.revision or 0) + 1
    flag_modified(row, "data")


def _build_tentative_period_summary(s05: Dict[str, Any]) -> Dict[str, Any]:
    periods = s05.get("test_periods") if isinstance(s05.get("test_periods"), list) else []
    start_m = s05.get("tentative_start_month")
    end_m = s05.get("tentative_end_month")
    if periods:
        if all(p.get("status") == "APPROVED" for p in periods) and start_m and end_m:
            status_val = "APPROVED"
        elif any(p.get("status") == "RETURNED" for p in periods):
            status_val = "RETURNED"
        elif any(p.get("status") == "PENDING_APPROVAL" for p in periods):
            status_val = "PENDING_APPROVAL"
        else:
            status_val = "PENDING"
    elif s05.get("done") and (start_m or s05.get("analysis_start_date")):
        status_val = "APPROVED"
    else:
        status_val = "PENDING"

    completed_meta = s05.get("completed") if isinstance(s05.get("completed"), dict) else {}
    return {
        "status": status_val,
        "start_month": start_m,
        "end_month": end_m,
        "start_label": format_ym_tr(start_m) or (s05.get("analysis_start_date") or None),
        "end_label": format_ym_tr(end_m) or (s05.get("analysis_end_date") or None),
        "approved_by": completed_meta.get("actor_name"),
        "approved_at": completed_meta.get("facility_date") or completed_meta.get("at"),
        "per_test": [
            {
                "sample_id": p.get("sample_id"),
                "test_label": p.get("test_label"),
                "assigned_sd_id": p.get("assigned_sd_id"),
                "assigned_sd_name": p.get("assigned_sd_name"),
                "start_month": p.get("tentative_start_month"),
                "end_month": p.get("tentative_end_month"),
                "start_label": format_ym_tr(p.get("tentative_start_month")),
                "end_label": format_ym_tr(p.get("tentative_end_month")),
                "status": p.get("status"),
            }
            for p in periods
        ],
    }


def resolve_tentative_study_plan_months(db: Session, study: Any) -> Optional[Tuple[str, str]]:
    """Return (start_mm_yyyy, end_mm_yyyy) for this specific Study if approved in Step 05, else None.

    Used ONLY by FM.060 and Draft Study Plan (.docx) Section 4 summary cells.
    NEVER used by scheduling_engine, Draft Report, or Final Report.
    """
    if study is None:
        return None
    sample = (
        db.query(SampleRecord)
        .filter(
            (SampleRecord.study_code == study.study_code)
            | (SampleRecord.official_study_code == study.study_code)
        )
        .first()
    )
    if sample is None and getattr(study, "official_study_code", None):
        sample = (
            db.query(SampleRecord)
            .filter(SampleRecord.official_study_code == study.official_study_code)
            .first()
        )
    if sample is None:
        return None
    root = db.get(SampleRecord, sample.parent_sample_id) if sample.parent_sample_id else sample
    if root is None:
        root = sample
    row = db.get(SampleShipment, root.id)
    rev = (row.data or {}).get("rev01") if (row and isinstance(row.data, dict)) else None
    if not isinstance(rev, dict):
        return None
    s05 = (rev.get("steps") or {}).get("05") or {}
    periods = s05.get("test_periods")
    if isinstance(periods, list) and periods:
        match = next((p for p in periods if isinstance(p, dict) and p.get("sample_id") == sample.id), None)
        if match is None and len(periods) == 1 and not sample.parent_sample_id:
            match = periods[0]
        if match and match.get("status") == "APPROVED" and match.get("tentative_start_month") and match.get("tentative_end_month"):
            s_lbl = format_ym_tr(match["tentative_start_month"])
            e_lbl = format_ym_tr(match["tentative_end_month"])
            if s_lbl and e_lbl:
                return s_lbl, e_lbl
        return None
    if s05.get("done") and s05.get("tentative_start_month") and s05.get("tentative_end_month"):
        s_lbl = format_ym_tr(s05["tentative_start_month"])
        e_lbl = format_ym_tr(s05["tentative_end_month"])
        if s_lbl and e_lbl:
            return s_lbl, e_lbl
    return None


def is_root_payment_completed(db: Session, sample: SampleRecord) -> Tuple[bool, str]:
    """Check whether root sample's full payment gate is satisfied for Koray Draft Report dispatch."""
    root = db.get(SampleRecord, sample.parent_sample_id) if sample.parent_sample_id else sample
    if root is None:
        root = sample
    row = db.get(SampleShipment, root.id)
    if not is_rev02_enforced(sample, row) and not is_rev02_enforced(root, row):
        return True, "pre_rev02_grandfathered"
    rev = (row.data or {}).get("rev01") if (row and isinstance(row.data, dict)) else None
    if not isinstance(rev, dict):
        return False, "Taslak rapor gönderimi için Satış tarafından Adım 10'da fatura yüklenip 'Ödeme Tamamlandı' onaylanmalıdır."
    s10 = (rev.get("steps") or {}).get("10") or {}
    files = rev.get("files") or {}
    if bool(s10.get("payment_completed")) and bool(files.get("invoice_file")):
        return True, "step_10_payment_completed"
    return False, "Taslak rapor gönderimi için Satış tarafından Adım 10'da fatura yüklenip 'Ödeme Tamamlandı' onaylanmalıdır."


def initialize_for_new_sample(
    db: Session,
    sample: SampleRecord,
    user: User,
    *,
    quote_date: Optional[date] = None,
    staged_attachments: Optional[Dict[str, Any]] = None,
) -> SampleShipment:
    """Create initial Rev.02 state on a newly created SampleRecord, optionally attaching Step 01 non-OCR files."""
    row = db.get(SampleShipment, sample.id)
    old_data = copy.deepcopy(row.data) if (row and isinstance(row.data, dict)) else {}
    data = copy.deepcopy(old_data)
    rev = _get_or_init_rev01(sample, data)
    rev["rev02_enforced"] = True
    wf_cur = dict(sample.workflow or {})
    if not isinstance(wf_cur.get("lab_rev02"), dict):
        wf_cur["lab_rev02"] = {"version": 2, "enforced": True, "revision": 0}
        sample.workflow = wf_cur
    from app.services import sample_requested_tests as srt
    for child in srt.children_for(db, sample):
        cwf = dict(child.workflow or {})
        if not isinstance(cwf.get("lab_rev02"), dict):
            cwf["lab_rev02"] = {"version": 2, "enforced": True, "revision": 0}
            child.workflow = cwf
    s01 = rev["steps"]["01"]
    s01.update(
        glp_type=sample.glp_type or "GLP",
        sponsor_name=sample.sponsor_name or "",
        billing_company=sample.billing_company or "",
        requested_analysis=sample.requested_analysis or "",
        test_item_name=sample.test_item_name or "",
        quote_no=sample.quote_no or "",
        quote_date=quote_date.isoformat() if quote_date else s01.get("quote_date"),
        sales_manager=sample.sales_manager or user.full_name,
        updated=_stamp(user),
    )
    if staged_attachments:
        files = rev.setdefault("files", {})
        for kind, entry in staged_attachments.items():
            if kind == "sample_photos":
                existing = list(files.get("sample_photos") or [])
                existing.extend(entry if isinstance(entry, list) else [entry])
                files["sample_photos"] = existing
            else:
                files[kind] = entry
    # Auto-complete Step 01 if all required fields & non-OCR files are already present on creation
    if not _missing_step_01(sample, rev):
        s01["done"] = True
        s01["completed"] = _stamp(user)

    if row is None:
        row = SampleShipment(sample_id=sample.id, data=data)
        db.add(row)
    else:
        row.data = data
    db.flush()
    return row


def _missing_step_01(sample: SampleRecord, rev: Dict[str, Any]) -> List[str]:
    s01 = rev["steps"].get("01") or {}
    files = rev.get("files") or {}
    missing = []
    if not (s01.get("glp_type") or sample.glp_type):
        missing.append("GLP / Non-GLP türü")
    if not files.get("quote_pdf"):
        missing.append("Teklif PDF'i")
    if not files.get("customer_approval"):
        missing.append("Müşteri onay beyanı (sözleşme / mail görüntüsü)")
    return missing


def _missing_step_02(sample: SampleRecord, ocr_docs: List[Dict[str, Any]]) -> List[str]:
    missing = []
    if not ocr_docs:
        missing.append("En az bir TIIS / CoA / MSDS belgesi")
    if not str(sample.sponsor_name or "").strip():
        missing.append("Sponsor adı")
    if not str(sample.requested_analysis or "").strip():
        missing.append("Talep edilen analiz(ler)")
    return missing


def _step_done(rev: Dict[str, Any], step_key: str) -> bool:
    st = (rev.get("steps") or {}).get(step_key) or {}
    return bool(st.get("done"))


def _step_post_lock_error(rev: Dict[str, Any], target_step: str) -> Optional[str]:
    """Enforce post-approval / downstream immutability so signed or progressed steps cannot be silently altered."""
    steps = rev.get("steps") or {}
    s08 = steps.get("08") or {}
    has_08_activity = bool(s08.get("done")) or bool(s08.get("approvals"))
    if has_08_activity and target_step in ("01", "02", "03", "04", "05", "06", "07"):
        return "08. adımda sevkiyat onayı verildikten sonra önceki adımlar değiştirilemez veya iptal edilemez."
    if target_step in ("01", "02", "03", "04", "05", "06", "07", "08", "09"):
        idx = STEP_ORDER.index(target_step)
        # Step 10 (Invoice & Payment Completed) is an independent financial track after Step 04;
        # completing Step 10 early (prepayment) MUST NOT retroactively lock operational Steps 05-09.
        for later in STEP_ORDER[idx + 1:]:
            if later == "10":
                continue
            if _step_done(rev, later):
                return f"{later}. adım tamamlandığı için {target_step}. adım artık kilitlidir ve geriye dönük değiştirilemez."
    return None


def _step_prerequisite_error(rev: Dict[str, Any], target_step: str, *, legacy: bool = False) -> Optional[str]:
    """Return exact prerequisite block reason if target_step is locked, else None."""
    if rev.get("cancelled"):
        return "Çalışma iptal edildi; sevkiyat, analiz ve sonraki adımlar kilitlidir."
    if target_step == "10":
        if legacy:
            return None
        if rev.get("rev02_enforced"):
            if not _step_done(rev, "04"):
                return "10. adımda fatura ve ödeme güncellemesi için önce 04. adım (Ödeme & İstanbul Geliş) tamamlanmalıdır."
            return None
    idx = STEP_ORDER.index(target_step)
    for prev in STEP_ORDER[:idx]:
        if not _step_done(rev, prev):
            prev_meta = STEP_META[prev]
            if prev == "04":
                s04 = (rev.get("steps") or {}).get("04") or {}
                if s04.get("arrived_istanbul") is False:
                    return "04. adımda 'Numune İstanbul'a geldi mi?' henüz 'Hayır' olarak işaretli; numune İstanbul'a gelmeden 05. adıma geçilemez."
            if prev == "03":
                s03 = (rev.get("steps") or {}).get("03") or {}
                if s03.get("decision") == "REJECT":
                    return "03. adımda GLP Test Birim Yöneticisi belgeleri 02. adıma iade etti; 02. adım güncellenip 03. adım onaylanmadan ilerlenemez."
            return f"Önce {prev}. adım ({prev_meta['role_label']} — {prev_meta['title']}) tamamlanmalıdır."
    return None


def _compute_auto_end_date(db: Session, sample: SampleRecord, start_dt: date, template_code_override: Optional[str] = None) -> Tuple[date, str]:
    raw_code = template_code_override or sample.template_code or ss.infer_template_code(sample.requested_analysis)
    norm_code = resolve_template_code(raw_code) if raw_code else None
    if norm_code and norm_code in TEMPLATES:
        tpl = get_template(norm_code, db=db)
        max_day = max((s.day for s in tpl.steps), default=0)
        return start_dt + timedelta(days=max_day), f"{tpl.code} (+{max_day} gün)"
    # Fallback using standard TAT if template is not in active engine catalog
    raise HTTPException(
        422,
        "Otomatik bitiş tarihi hesaplamak için bu çalışmaya eşleşmiş aktif bir test şablonu bulunamadı; bitiş tarihini elle girin.",
    )


def _public_files(files: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for kind, val in (files or {}).items():
        if kind == "sample_photos" and isinstance(val, list):
            out[kind] = [
                {k: v for k, v in item.items() if k != "stored_name"}
                for item in val
                if isinstance(item, dict)
            ]
        elif isinstance(val, dict):
            out[kind] = {k: v for k, v in val.items() if k != "stored_name"}
    return out


def _step_02_ocr_docs(dossier_docs: List[Document]) -> List[Dict[str, Any]]:
    rows = []
    for d in dossier_docs:
        if d.extraction_method == "STORED_NO_OCR" or d.doc_category in ("PRICE_OFFER", "QUOTE_PDF", "CUSTOMER_APPROVAL"):
            continue
        rows.append({
            "id": d.id,
            "filename": d.original_filename,
            "status": d.status,
            "category": d.doc_category,
            "category_label": d.doc_category_label,
            "extraction_method": d.extraction_method,
            "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
            "error": d.error_message,
        })
    return rows


def public_state(
    db: Session,
    sample: SampleRecord,
    row: Optional[SampleShipment],
    user: User,
    sample_permissions: Dict[str, Any],
    *,
    dossier_docs: Optional[List[Document]] = None,
) -> Dict[str, Any]:
    """Serialize full Rev.01 state, per-step lock/edit flags, FM.060 defaults, and invoice reminder."""
    flags = role_flags(user, sample_permissions)
    is_child = bool(sample.parent_sample_id)
    if is_child:
        flags = dict.fromkeys(flags, False)
    legacy = is_legacy_record(sample, row)
    data = copy.deepcopy(row.data) if (row and isinstance(row.data, dict)) else {}
    rev = _normalize_rev01_v2(data.get("rev01")) if isinstance(data.get("rev01"), dict) else _default_rev01(sample)
    docs = dossier_docs if dossier_docs is not None else (
        db.query(Document).filter(Document.dossier_key == sample.study_code).order_by(Document.uploaded_at.desc(), Document.id.desc()).all()
    )
    ocr_docs = _step_02_ocr_docs(docs)

    cancelled = rev.get("cancelled")
    steps_raw = rev.get("steps") or {}
    files_raw = rev.get("files") or {}
    rev02_enforced = is_rev02_enforced(sample, row)
    if rev02_enforced:
        rev["rev02_enforced"] = True

    s05_raw = steps_raw.setdefault("05", {})
    _sync_step05_test_periods(db, sample, s05_raw, rev02_enforced=rev02_enforced)
    tentative_summary = _build_tentative_period_summary(s05_raw)
    avail_sds = _active_study_directors(db)
    is_sales_only_viewer = (
        (flags["step_01"] or flags["step_02"] or flags["step_04"] or flags["step_06"] or flags["step_10"])
        and not (
            flags["admin"]
            or flags["step_05"]
            or flags["step_05_assign_sd"]
            or flags["step_05_sd_dates"]
            or flags["step_03"]
            or flags["step_08_receiving"]
        )
    )

    step_role_map = {
        "01": "step_01",
        "02": "step_02",
        "03": "step_03",
        "04": "step_04",
        "05": "step_05",
        "06": "step_06",
        "07": "step_07",
        "08": "dual_08",
        "09": "step_09_cargo",
        "10": "step_10",
    }

    steps_out: List[Dict[str, Any]] = []
    current_step: Optional[str] = None
    completed_count = 0
    for key in STEP_ORDER:
        meta = STEP_META[key]
        st = dict(steps_raw.get(key) or {})
        done = bool(st.get("done"))
        if done:
            completed_count += 1
        lock_reason = _step_prerequisite_error(rev, key, legacy=legacy)
        post_lock_reason = _step_post_lock_error(rev, key)
        locked = bool(lock_reason) and not done
        if cancelled:
            locked = True
        if done:
            status_code = "done"
        elif cancelled:
            status_code = "cancelled" if cancelled.get("at_step") == key else "locked"
        elif key == "02" and st.get("returned_from_03"):
            status_code = "returned"
        elif key == "07" and st.get("returned_from_08"):
            status_code = "returned"
        elif key == "04" and st.get("arrived_istanbul") is False and st.get("updated"):
            status_code = "waiting_istanbul"
        elif not locked:
            status_code = "active"
            if current_step is None:
                current_step = key
        else:
            status_code = "locked"

        if status_code in ("returned", "waiting_istanbul") and current_step is None:
            current_step = key

        role_key = step_role_map[key]
        if role_key == "dual_08":
            approvals = st.get("approvals") or {}
            already_signed = any(entry.get("actor_id") == user.id for entry in approvals.values() if isinstance(entry, dict))
            can_sign_receiving = (not locked) and (not done) and flags["step_08_receiving"] and ("receiving" not in approvals) and (not already_signed)
            can_sign_tby = (not locked) and (not done) and flags["step_08_tby"] and ("tby" not in approvals) and (not already_signed)
            can_act = can_sign_receiving or can_sign_tby
            extra_perms = {
                "can_sign_receiving": can_sign_receiving,
                "can_sign_tby": can_sign_tby,
                "can_return": (not locked) and (not done) and (flags["step_08_receiving"] or flags["step_08_tby"]),
            }
        elif key == "05":
            raw_periods = st.get("test_periods") or []
            can_assign_sd = (not locked) and (not post_lock_reason) and bool(flags["step_05_assign_sd"])
            can_approve_05 = (not locked) and (not post_lock_reason) and bool(flags["step_05"])
            can_sd_submit_any = (not locked) and (not post_lock_reason) and bool(flags["step_05_sd_dates"]) and (
                flags["admin"] or any(p.get("assigned_sd_id") == user.id for p in raw_periods)
            )
            can_act = can_assign_sd or can_approve_05 or can_sd_submit_any
            st["tentative_start_month_tr"] = format_ym_tr(st.get("tentative_start_month"))
            st["tentative_end_month_tr"] = format_ym_tr(st.get("tentative_end_month"))
            if is_sales_only_viewer:
                for hidden_k in ("available_study_directors", "test_periods", "assigned_sd_id", "history", "current_user_id", "is_admin"):
                    st.pop(hidden_k, None)
            else:
                enriched_periods = []
                for p in raw_periods:
                    ep = dict(p)
                    ep["tentative_start_month_tr"] = format_ym_tr(ep.get("tentative_start_month"))
                    ep["tentative_end_month_tr"] = format_ym_tr(ep.get("tentative_end_month"))
                    lmr = ep.get("lab_manager_review") if isinstance(ep.get("lab_manager_review"), dict) else {}
                    ep["return_reason"] = lmr.get("reason") if ep.get("status") == "RETURNED" else None
                    ep["can_submit_months"] = bool(
                        (not locked)
                        and (not post_lock_reason)
                        and flags["step_05_sd_dates"]
                        and (flags["admin"] or (ep.get("assigned_sd_id") == user.id))
                        and ep.get("status") != "APPROVED"
                    )
                    ep["can_approve"] = bool(
                        (not locked)
                        and (not post_lock_reason)
                        and flags["step_05"]
                        and ep.get("status") == "PENDING_APPROVAL"
                        and ep.get("tentative_start_month")
                        and ep.get("tentative_end_month")
                    )
                    enriched_periods.append(ep)
                st["test_periods"] = enriched_periods
                st["available_study_directors"] = avail_sds
                st["current_user_id"] = user.id
                st["is_admin"] = bool(flags["admin"])
            extra_perms = {
                "can_assign_sd": can_assign_sd,
                "can_sd_submit": can_sd_submit_any,
                "can_approve_months": can_approve_05,
                "visible_in_stepper": not is_sales_only_viewer,
            }
        else:
            can_act = (not locked) and (not post_lock_reason) and bool(flags.get(role_key))
            extra_perms = {"visible_in_stepper": True}
            if key == "04":
                has_08_act = _step_done(rev, "08") or bool(((rev.get("steps") or {}).get("08") or {}).get("approvals"))
                extra_perms["can_upload_sample_photos"] = (
                    (not cancelled)
                    and (not has_08_act)
                    and bool(st.get("arrived_istanbul"))
                    and bool(flags["step_04"])
                )
            elif key == "09":
                already_received = bool((st.get("edirne_receipt") or {}).get("date"))
                trm_done_any = _any_trm_accepted(db, sample)
                is_closed_sample = (sample.stored_status or "").upper() == "COMPLETED"
                extra_perms["can_record_edirne_receipt"] = (
                    _step_done(rev, "08")
                    and (not cancelled)
                    and (not already_received)
                    and (not trm_done_any)
                    and (not is_closed_sample)
                    and bool(flags["step_08_receiving"])
                )
                st["rev02_dual_cargo"] = rev02_enforced
                st["auto_edirne_date"] = rev02_enforced
            elif key == "10":
                st["rev02_payment_gate"] = rev02_enforced
                st["payment_completed"] = bool(st.get("payment_completed"))

        if key == "01":
            st["missing_items"] = _missing_step_01(sample, rev)
        if key == "02":
            st["ocr_document_count"] = len(ocr_docs)
            st["missing_items"] = _missing_step_02(sample, ocr_docs)
        if key == "06":
            st["fm060_defaults"] = fm060.build_fm060_defaults(sample, rev)
        if key == "10":
            s05 = steps_raw.get("05") or {}
            end_str = (
                s05.get("actual_completed_date")
                or (sample.experiment_end_date.isoformat() if sample.experiment_end_date else None)
                or s05.get("analysis_end_date")
                or (sample.planned_end.isoformat() if sample.planned_end else None)
            )
            end_dt = ss.parse_date_any(end_str)
            today = facility_today()
            days_left = (end_dt - today).days if end_dt else None
            st["analysis_end_date"] = end_dt.isoformat() if end_dt else None
            st["days_until_analysis_end"] = days_left
            st["invoice_reminder_due"] = bool((not done) and (not cancelled) and end_dt is not None and days_left is not None and days_left <= 7)

        steps_out.append({
            **meta,
            "key": key,
            "status": status_code,
            "done": done,
            "locked": locked,
            "post_locked": bool(post_lock_reason),
            "lock_reason": lock_reason if locked else post_lock_reason,
            "can_act": can_act,
            "visible_in_stepper": extra_perms.pop("visible_in_stepper", True),
            "data": st,
            **extra_perms,
        })

    if cancelled:
        overall_status = "CANCELLED"
    elif completed_count == len(STEP_ORDER):
        overall_status = "COMPLETED"
    elif legacy:
        overall_status = "LEGACY"
    else:
        overall_status = f"STEP_{current_step or '01'}"

    has_08_activity = _step_done(rev, "08") or bool(((rev.get("steps") or {}).get("08") or {}).get("approvals"))
    can_early_cancel = (
        (not cancelled)
        and (not has_08_activity)
        and (not is_child)
        and bool(flags["cancel"])
    )

    payload_out: Dict[str, Any] = {
        "workflow_mode": "legacy_compatible" if legacy else ("rev02" if rev02_enforced else "rev01"),
        "rev02_enforced": rev02_enforced,
        "overall_status": overall_status,
        "current_step": None if cancelled else current_step,
        "completed_steps": completed_count,
        "total_steps": len(STEP_ORDER),
        "pending_action_count": 0,
        "tentative_period_summary": tentative_summary,
        "revision": row.revision if row else 0,
        "cancelled": cancelled,
        "can_early_cancel": can_early_cancel,
        "permissions": {**flags, "is_sysadmin": has_role(user, "SYSADMIN")},
        "files": _public_files(files_raw),
        "ocr_documents": ocr_docs,
        "steps": steps_out,
        "sample_snapshot": {
            "id": sample.id,
            "request_code": sample.request_code,
            "official_study_code": sample.official_study_code,
            "glp_type": sample.glp_type or "GLP",
            "sponsor_name": sample.sponsor_name,
            "sponsor_address": sample.sponsor_address,
            "billing_company": sample.billing_company,
            "requested_analysis": sample.requested_analysis,
            "test_item_name": sample.test_item_name,
            "quote_no": sample.quote_no,
            "sales_manager": sample.sales_manager,
            "contacts": sample.contacts if isinstance(sample.contacts, list) else [],
            "payment_status": sample.payment_status,
            "istanbul_arrival_date": sample.istanbul_arrival_date.isoformat() if sample.istanbul_arrival_date else None,
            "lab_arrival_date": sample.lab_arrival_date.isoformat() if sample.lab_arrival_date else None,
            "planned_start": sample.planned_start.isoformat() if sample.planned_start else None,
            "planned_end": sample.planned_end.isoformat() if sample.planned_end else None,
            "experiment_start_date": sample.experiment_start_date.isoformat() if sample.experiment_start_date else None,
            "experiment_end_date": sample.experiment_end_date.isoformat() if sample.experiment_end_date else None,
            "stored_status": sample.stored_status,
            "template_code": sample.template_code,
        },
    }
    if not is_sales_only_viewer:
        payload_out["available_study_directors"] = avail_sds

    redacted = redaction.redact_workflow_payload(payload_out, user)
    vis_flags_out = redaction.visibility_flags(user)
    redacted["pending_action_count"] = sum(
        1 for st in (redacted.get("steps") or [])
        if st.get("visible_in_stepper", True)
        and not st.get("redacted")
        and not st.get("done")
        and (st.get("key") != "10" or vis_flags_out["financials"])
        and (st.get("can_act") or st.get("can_record_edirne_receipt"))
    )
    return redacted


def _assert_revision(row: Optional[SampleShipment], revision: int) -> None:
    if revision != (row.revision if row else 0):
        raise HTTPException(409, "Kayıt başka bir işlemde güncellendi. Sayfayı yenileyip tekrar deneyin.")


def _flatten_rev01_for_diff(rev: Any) -> Dict[str, Any]:
    """Flatten meaningful user-visible Rev.01 workflow fields for clean old -> new diffs."""
    if not isinstance(rev, dict):
        return {}
    out: Dict[str, Any] = {}
    steps = rev.get("steps") or {}
    if isinstance(steps, dict):
        for skey, sdata in steps.items():
            if not isinstance(sdata, dict):
                continue
            if "done" in sdata:
                out[f"step_{skey}.done"] = bool(sdata.get("done"))
            for field_k, field_v in sdata.items():
                if field_k in ("done", "completed", "history", "returned_from_08", "last_return"):
                    continue
                if field_k == "approvals" and isinstance(field_v, dict):
                    for slot, aval in field_v.items():
                        out[f"step_{skey}.approval_{slot}"] = (
                            aval.get("actor_name") or aval.get("actor_username") or True
                            if isinstance(aval, dict)
                            else aval
                        )
                elif field_k == "edirne_receipt" and isinstance(field_v, dict):
                    out[f"step_{skey}.edirne_receipt_date"] = field_v.get("date")
                elif field_k == "fields" and isinstance(field_v, dict):
                    for fk, fv in field_v.items():
                        if fv not in (None, ""):
                            out[f"step_{skey}.{fk}"] = fv
                elif field_v not in (None, "", []):
                    out[f"step_{skey}.{field_k}"] = field_v
    files = rev.get("files") or {}
    if isinstance(files, dict):
        for fkind, fmeta in files.items():
            if isinstance(fmeta, list):
                names = [m.get("filename") for m in fmeta if isinstance(m, dict) and m.get("filename")]
                if names:
                    out[f"file.{fkind}"] = ", ".join(names)
            elif isinstance(fmeta, dict) and fmeta.get("filename"):
                out[f"file.{fkind}"] = fmeta["filename"]
    cancelled = rev.get("cancelled")
    if isinstance(cancelled, dict):
        out["cancelled"] = True
        if cancelled.get("reason"):
            out["cancel_reason"] = cancelled["reason"]
    return out


def _diff_rev01_states(old_rev: Any, new_rev: Any) -> tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    old_flat = _flatten_rev01_for_diff(old_rev)
    new_flat = _flatten_rev01_for_diff(new_rev)
    diff_old: Dict[str, Any] = {}
    diff_new: Dict[str, Any] = {}
    for k in sorted(set(old_flat) | set(new_flat)):
        ov = old_flat.get(k)
        nv = new_flat.get(k)
        if ov != nv:
            if ov is not None:
                diff_old[k] = ov
            if nv is not None:
                diff_new[k] = nv
    return (diff_old or None), (diff_new or None)


def _commit(
    db: Session,
    sample: SampleRecord,
    row: Optional[SampleShipment],
    data: Dict[str, Any],
    old_data: Dict[str, Any],
    user: User,
    action: str,
    reason: str = "",
) -> SampleShipment:
    if row is None:
        row = SampleShipment(sample_id=sample.id, data=data)
        db.add(row)
    else:
        row.data = data
    diff_old, diff_new = _diff_rev01_states(
        old_data.get("rev01") if isinstance(old_data, dict) else None,
        data.get("rev01"),
    )
    sc = sample.official_study_code or sample.study_code
    rc = sample.intake_request_code or (sample.study_code if (sample.study_code or "").upper().startswith("TLP") else None)
    explicit_cat = "EXPORT" if action == "SALES_OPS_GENERATE_FM060" else ("CANCEL" if "CANCEL" in action else None)
    record_audit_event(
        db,
        user=user,
        entity_name="sample_sales_ops_rev01",
        entity_id=sample.id,
        action=action,
        study_code=sc,
        request_code=rc,
        category=explicit_cat,
        module="SALES_OPS",
        old_values=diff_old,
        new_values=diff_new,
        reason=reason or f"{user.full_name}: '{sample.display_study_code}' — {action}",
    )
    try:
        db.commit()
    except (StaleDataError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(409, "Kayıt eşzamanlı güncellendi. Yenileyip tekrar deneyin.") from exc
    db.refresh(row)
    return row


def _invalidate_downstream(rev: Dict[str, Any], from_step: str) -> None:
    """When an earlier step is returned/edited, clear downstream done flags cleanly."""
    idx = STEP_ORDER.index(from_step)
    for k in STEP_ORDER[idx:]:
        st = rev["steps"].get(k)
        if isinstance(st, dict):
            st["done"] = False
            if k == "08":
                st["approvals"] = {}


def execute_step(
    db: Session,
    sample: SampleRecord,
    user: User,
    sample_permissions: Dict[str, Any],
    step_key: str,
    payload: StepActionPayload,
) -> Dict[str, Any]:
    if step_key not in STEP_META:
        raise HTTPException(404, f"Geçersiz iş akışı adımı: {step_key}")
    if sample.parent_sample_id:
        raise HTTPException(409, "Satış ve operasyon iş akışı ana numune kaydı üzerinden yürütülür.")

    row = db.get(SampleShipment, sample.id)
    _assert_revision(row, payload.revision)
    old_data = copy.deepcopy(row.data) if (row and isinstance(row.data, dict)) else {}
    data = copy.deepcopy(old_data)
    legacy = is_legacy_record(sample, row)
    rev = _get_or_init_rev01(sample, data, legacy=legacy)
    flags = role_flags(user, sample_permissions)

    if rev.get("cancelled"):
        raise HTTPException(409, "Bu çalışma iptal edilmiştir; hiçbir adımda işlem yapılamaz.")

    if step_key == "10" and not redaction.visibility_flags(user)["financials"]:
        raise HTTPException(403, "Ödeme ve fatura görünürlüğü kapalı olduğundan 10. adım güncellenemez.")
    if step_key == "07" and not redaction.visibility_flags(user)["commercial_docs"]:
        raise HTTPException(403, "Ticari belgeler görünürlüğü kapalı olduğundan 07. adım güncellenemez.")

    prereq_err = _step_prerequisite_error(rev, step_key, legacy=legacy)
    if prereq_err:
        raise HTTPException(409, prereq_err)
    is_edirne_receipt = step_key == "09" and payload.approval_slot == "edirne_receipt"
    if not is_edirne_receipt:
        post_err = _step_post_lock_error(rev, step_key)
        if post_err:
            raise HTTPException(409, post_err)

    steps = rev["steps"]
    audit_reason = ""

    if step_key == "01":
        _assert_role(flags, "step_01", "Adım 01 (Satış)")
        vis_flags = redaction.visibility_flags(user)
        can_edit_contact = vis_flags["customer_contact"]
        s01 = steps["01"]
        s01_synced: set[str] = set()
        s01_fields = ("glp_type", "sponsor_name", "requested_analysis", "test_item_name", "quote_no", "sales_manager")
        if can_edit_contact:
            s01_fields = (*s01_fields, "sponsor_address", "billing_company")
        for f_name in s01_fields:
            val = getattr(payload, f_name)
            if val is not None:
                clean = val.strip().upper() if f_name == "glp_type" else val.strip()
                if f_name == "glp_type" and clean not in ("GLP", "NON-GLP"):
                    raise HTTPException(422, "Talep türü yalnızca 'GLP' veya 'NON-GLP' olabilir.")
                s01[f_name] = clean
                setattr(sample, f_name, clean or None)
                s01_synced.add(f_name)
        if payload.requested_analysis is not None and not sample.confirmed_test and ss.find_study(db, sample.study_code) is None:
            sample.template_code = ss.infer_template_code(sample.requested_analysis)
        if payload.quote_date is not None:
            s01["quote_date"] = payload.quote_date.isoformat()
        if payload.contacts is not None and can_edit_contact:
            cleaned_contacts = []
            for c in payload.contacts:
                if not isinstance(c, dict):
                    continue
                nm = str(c.get("name") or "").strip()
                em = str(c.get("email") or "").strip()
                ph = str(c.get("phone") or "").strip()
                if not (nm or em or ph):
                    continue
                ent = {"name": nm, "email": em}
                if ph:
                    ent["phone"] = ph
                cleaned_contacts.append(ent)
            s01["contacts"] = cleaned_contacts
            sample.contacts = cleaned_contacts
            s01_synced.add("contacts")
        if s01_synced:
            ss.sync_requested_test_shared_fields(db, sample, s01_synced)
        if sample.quote_id:
            from app.services import quote_service
            quote_service.sync_quote_from_step01(
                db,
                sample,
                quote_no=sample.quote_no,
                quote_date=payload.quote_date,
                glp_type=sample.glp_type,
                sales_manager=sample.sales_manager,
                sponsor_name=sample.sponsor_name,
                sponsor_address=sample.sponsor_address if can_edit_contact else None,
                billing_company=sample.billing_company if can_edit_contact else None,
                contacts=sample.contacts if can_edit_contact else None,
            )
        s01["updated"] = _stamp(user)
        if payload.complete or s01.get("done"):
            missing = _missing_step_01(sample, rev)
            if missing:
                raise HTTPException(422, f"01. adım için zorunlu alanlar eksik bırakılamaz: {', '.join(missing)}.")
            if payload.complete:
                s01["done"] = True
                s01["completed"] = _stamp(user)
                audit_reason = f"Adım 01 tamamlandı ({sample.sponsor_name})."
            else:
                audit_reason = f"Adım 01 bilgileri güncellendi ({sample.sponsor_name})."

    elif step_key == "02":
        _assert_role(flags, "step_02", "Adım 02 (Satış / Belge Yükleme)")
        vis_flags = redaction.visibility_flags(user)
        can_edit_contact = vis_flags["customer_contact"]
        s02 = steps["02"]
        s02_synced: set[str] = set()
        s02_fields = ("sponsor_name", "requested_analysis", "test_item_name")
        if can_edit_contact:
            s02_fields = (*s02_fields, "sponsor_address", "billing_company")
        for f_name in s02_fields:
            val = getattr(payload, f_name)
            if val is not None:
                clean = val.strip()
                s02[f_name] = clean
                setattr(sample, f_name, clean or None)
                s02_synced.add(f_name)
        if payload.requested_analysis is not None and not sample.confirmed_test and ss.find_study(db, sample.study_code) is None:
            sample.template_code = ss.infer_template_code(sample.requested_analysis)
        if payload.contacts is not None and can_edit_contact:
            cleaned_contacts = []
            for c in payload.contacts:
                if not isinstance(c, dict):
                    continue
                nm = str(c.get("name") or "").strip()
                em = str(c.get("email") or "").strip()
                ph = str(c.get("phone") or "").strip()
                if not (nm or em or ph):
                    continue
                ent = {"name": nm, "email": em}
                if ph:
                    ent["phone"] = ph
                cleaned_contacts.append(ent)
            s02["contacts"] = cleaned_contacts
            sample.contacts = cleaned_contacts
            s02_synced.add("contacts")
        if s02_synced:
            ss.sync_requested_test_shared_fields(db, sample, s02_synced)
            if sample.quote_id:
                from app.services import quote_service
                quote_service.sync_quote_from_step01(
                    db,
                    sample,
                    sponsor_name=sample.sponsor_name,
                    sponsor_address=sample.sponsor_address if can_edit_contact else None,
                    billing_company=sample.billing_company if can_edit_contact else None,
                    contacts=sample.contacts if can_edit_contact else None,
                )
        if payload.supporting_note is not None and redaction.visibility_flags(user)["sales_notes"]:
            s02["supporting_note"] = payload.supporting_note.strip()
        dossier_docs = db.query(Document).filter(Document.dossier_key == sample.study_code).all()
        ocr_docs = _step_02_ocr_docs(dossier_docs)
        s02["ocr_document_ids"] = [d["id"] for d in ocr_docs]
        s02["updated"] = _stamp(user)
        if payload.complete is not False:
            missing02 = _missing_step_02(sample, ocr_docs)
            if missing02:
                raise HTTPException(422, f"02. adımı tamamlamak için eksikler: {', '.join(missing02)}.")
            s02["done"] = True
            s02["returned_from_03"] = None
            s02["completed"] = _stamp(user)
            # Clear prior rejection on 03 so TBY reviews fresh submission
            if steps["03"].get("decision") == "REJECT":
                steps["03"]["decision"] = None
            audit_reason = f"Adım 02 tamamlandı ({len(ocr_docs)} belge TBY incelemesine gönderildi)."
        else:
            audit_reason = f"Adım 02 bilgileri güncellendi ({sample.sponsor_name or sample.display_study_code})."

    elif step_key == "03":
        _assert_role(flags, "step_03", "GLP Test Birim Yöneticisi")
        s03 = steps["03"]
        decision = payload.decision or "APPROVE"
        if payload.area_calculation is not None:
            s03["area_calculation"] = payload.area_calculation.strip()
        if payload.required_quantity is not None:
            s03["required_quantity"] = payload.required_quantity.strip()
        if decision == "REJECT":
            reason = (payload.reason or "").strip()
            if len(reason) < 3:
                raise HTTPException(422, "Belgeleri 02. adıma iade etmek için en az 3 karakterlik gerekçe girin.")
            entry = _stamp(user, decision="REJECT", reason=reason)
            s03["decision"] = "REJECT"
            s03["done"] = False
            s03["last_review"] = entry
            s03.setdefault("history", []).append(entry)
            steps["02"]["done"] = False
            steps["02"]["returned_from_03"] = entry
            _invalidate_downstream(rev, "03")
            audit_reason = f"Adım 03 TBY tarafından 02. adıma iade edildi: {reason}"
        elif decision == "APPROVE":
            area = str(s03.get("area_calculation") or "").strip()
            qty = str(s03.get("required_quantity") or "").strip()
            if not area or not qty:
                raise HTTPException(422, "03. adımı onaylamak için 'Alan hesabı' ve 'Gerekli numune miktarı' zorunludur.")
            entry = _stamp(user, decision="APPROVE", area_calculation=area, required_quantity=qty, reason=(payload.reason or "").strip())
            s03["decision"] = "APPROVE"
            s03["done"] = True
            s03["last_review"] = entry
            s03.setdefault("history", []).append(entry)
            if not (sample.received_quantity or "").strip():
                sample.received_quantity = qty
            audit_reason = f"Adım 03 TBY tarafından onaylandı (Alan: {area}, Miktar: {qty})."
        else:
            raise HTTPException(422, "03. adım için karar APPROVE veya REJECT olmalıdır.")

    elif step_key == "04":
        _assert_role(flags, "step_04", "Adım 04 (Ödeme & İstanbul Geliş)")
        s04 = steps["04"]
        can_see_fin = redaction.visibility_flags(user)["financials"]
        if can_see_fin:
            if payload.payment_status is not None:
                s04["payment_status"] = payload.payment_status.strip()
            if payload.payment_amount is not None:
                s04["payment_amount"] = payload.payment_amount.strip()
            if payload.payment_currency is not None:
                s04["payment_currency"] = payload.payment_currency.strip().upper() or "EUR"
        if payload.arrived_istanbul is not None:
            s04["arrived_istanbul"] = bool(payload.arrived_istanbul)
        if payload.istanbul_arrival_date is not None:
            s04["istanbul_arrival_date"] = payload.istanbul_arrival_date.isoformat()

        if can_see_fin:
            if not str(s04.get("payment_status") or "").strip():
                raise HTTPException(422, "Ödeme durumunu seçin.")
            if not str(s04.get("payment_amount") or "").strip():
                raise HTTPException(422, "Ödeme tutarını girin.")
            sample.payment_status = s04["payment_status"]
        if s04.get("arrived_istanbul") is None:
            raise HTTPException(422, "'Numune İstanbul'a geldi mi?' seçeneğini (Evet / Hayır) işaretleyin.")

        s04["updated"] = _stamp(user)
        if s04["arrived_istanbul"]:
            if not s04.get("istanbul_arrival_date"):
                s04["istanbul_arrival_date"] = facility_today().isoformat()
            parsed_ist = ss.parse_date_any(s04["istanbul_arrival_date"])
            if parsed_ist and parsed_ist > facility_today():
                raise HTTPException(422, "İstanbul'a geliş tarihi gelecekte olamaz.")
            sample.istanbul_arrival_date = parsed_ist
            s04["done"] = True
            s04["completed"] = _stamp(user)
            if can_see_fin:
                audit_reason = f"Adım 04 tamamlandı ({s04['payment_status']}, {s04['payment_amount']} {s04.get('payment_currency', 'EUR')}, İstanbul'a geldi: {s04['istanbul_arrival_date']})."
            else:
                audit_reason = f"Adım 04 tamamlandı (İstanbul'a geldi: {s04['istanbul_arrival_date']})."
        else:
            s04["done"] = False
            s04["istanbul_arrival_date"] = None
            sample.istanbul_arrival_date = None
            _invalidate_downstream(rev, "05")
            audit_reason = "Adım 04 kaydedildi; numune henüz İstanbul'a gelmediği için 05. adım kilitli."

    elif step_key == "05":
        s05 = steps["05"]
        rev02_enforced = is_rev02_enforced(sample, row)
        if rev02_enforced:
            rev["rev02_enforced"] = True

        if payload.step05_action is not None or rev02_enforced:
            action_05 = payload.step05_action
            if not action_05:
                raise HTTPException(
                    422,
                    "05. adımda ay bazlı işlem seçilmelidir ('assign_sd', 'submit_months', 'approve' veya 'return').",
                )
            periods = _sync_step05_test_periods(db, sample, s05, rev02_enforced=rev02_enforced)
            target_id = payload.target_sample_id or (periods[0]["sample_id"] if len(periods) == 1 else None)
            if target_id is None:
                raise HTTPException(422, "Çok testli numunede ilgili test kaydını (target_sample_id) seçin.")
            entry = next((p for p in periods if p.get("sample_id") == target_id), None)
            if entry is None:
                raise HTTPException(404, "Seçilen test kaydı bu numunede bulunamadı.")
            target_rec = db.get(SampleRecord, target_id)
            if target_rec is None:
                raise HTTPException(404, "Test kaydı bulunamadı.")

            if action_05 == "assign_sd":
                _assert_role(flags, "step_05_assign_sd", "GLP Laboratuvar Müdürü (ÇY Atama)")
                if not payload.assigned_sd_id:
                    raise HTTPException(422, "Atanacak Çalışma Yöneticisini seçin.")
                from app.models.user import UserRole
                sd_user = db.get(User, payload.assigned_sd_id)
                if sd_user is None or not sd_user.is_active or not has_role(sd_user, UserRole.STUDY_DIRECTOR):
                    raise HTTPException(422, "Seçilen kullanıcı aktif bir Çalışma Yöneticisi (SD) değil.")
                prev_sd_id = entry.get("assigned_sd_id")
                sd_changed = prev_sd_id is not None and prev_sd_id != sd_user.id
                entry["assigned_sd_id"] = sd_user.id
                entry["assigned_sd_name"] = sd_user.full_name
                target_rec.study_director_name = sd_user.full_name
                if sd_changed or entry.get("status") in (None, "AWAITING_SD_ASSIGNMENT", "RETURNED"):
                    entry["status"] = "AWAITING_SD_DATES"
                    if sd_changed:
                        entry["sd_submitted"] = None
                        entry["lab_manager_review"] = None
                entry.setdefault("history", []).append(_stamp(user, action="assign_sd", sd_id=sd_user.id, sd_name=sd_user.full_name))
                audit_reason = f"Adım 05A: '{entry['test_label']}' için ÇY atandı ({sd_user.full_name})."

            elif action_05 == "submit_months":
                _assert_role(flags, "step_05_sd_dates", "Çalışma Yöneticisi (Ay Bazlı Dönem)")
                if not flags["admin"] and entry.get("assigned_sd_id") != user.id:
                    raise HTTPException(
                        403,
                        "Bu test için ay bazlı tahmini analiz dönemi yalnızca atanmış Çalışma Yöneticisi tarafından girilebilir.",
                    )
                sm = str(payload.tentative_start_month or "").strip()
                em = str(payload.tentative_end_month or "").strip()
                if not MONTH_RE.match(sm) or not MONTH_RE.match(em):
                    raise HTTPException(422, "Tahmini başlangıç ve bitiş ayları YYYY-AA biçiminde (ör. 2027-02) girilmelidir.")
                if em < sm:
                    raise HTTPException(422, "Tahmini bitiş ayı başlangıç ayından önce olamaz.")
                entry["tentative_start_month"] = sm
                entry["tentative_end_month"] = em
                entry["start_label"] = format_ym_tr(sm)
                entry["end_label"] = format_ym_tr(em)
                entry["status"] = "PENDING_APPROVAL"
                entry["sd_submitted"] = _stamp(user, start_month=sm, end_month=em)
                entry.setdefault("history", []).append(entry["sd_submitted"])
                audit_reason = f"Adım 05B: '{entry['test_label']}' tahmini dönemi girildi ({format_ym_tr(sm)} – {format_ym_tr(em)}); Lab Müdürü onayı bekleniyor."

            elif action_05 == "approve":
                _assert_role(flags, "step_05", "GLP Laboratuvar Müdürü (Dönem Onayı)")
                if not entry.get("tentative_start_month") or not entry.get("tentative_end_month"):
                    raise HTTPException(422, "Onaylamadan önce Çalışma Yöneticisi ay bazlı tahmini dönemi girmelidir.")
                entry["status"] = "APPROVED"
                entry["lab_manager_review"] = _stamp(user, decision="APPROVE")
                entry.setdefault("history", []).append(entry["lab_manager_review"])
                audit_reason = (
                    f"Adım 05C: '{entry['test_label']}' tahmini dönemi onaylandı "
                    f"({format_ym_tr(entry['tentative_start_month'])} – {format_ym_tr(entry['tentative_end_month'])})."
                )

            elif action_05 == "return":
                _assert_role(flags, "step_05", "GLP Laboratuvar Müdürü (Dönem İade)")
                reason = (payload.reason or "").strip()
                if len(reason) < 3:
                    raise HTTPException(422, "Tahmini dönemi iade etmek için en az 3 karakterlik gerekçe girin.")
                entry["status"] = "RETURNED"
                entry["lab_manager_review"] = _stamp(user, decision="RETURN", reason=reason)
                entry.setdefault("history", []).append(entry["lab_manager_review"])
                audit_reason = f"Adım 05C: '{entry['test_label']}' tahmini dönemi düzeltmeye iade edildi: {reason}"

            _sync_step05_test_periods(db, sample, s05, rev02_enforced=rev02_enforced)
            if s05.get("done"):
                s05["completed"] = _stamp(user)
        else:
            _assert_role(flags, "step_05", "GLP Laboratuvar Müdürü")
            start_dt = payload.analysis_start_date or ss.parse_date_any(s05.get("analysis_start_date"))
            if start_dt is None:
                raise HTTPException(422, "Analiz başlangıç tarihini girin.")
            if payload.auto_calculate_end:
                end_dt, calc_note = _compute_auto_end_date(db, sample, start_dt, payload.template_code)
                s05["date_mode"] = "auto_from_template"
                s05["calc_note"] = calc_note
            else:
                end_dt = payload.analysis_end_date or ss.parse_date_any(s05.get("analysis_end_date"))
                if end_dt is None:
                    raise HTTPException(422, "Analiz bitiş tarihini girin veya protokolden otomatik hesaplatın.")
                s05["date_mode"] = "manual"
                s05["calc_note"] = None
            if end_dt < start_dt:
                raise HTTPException(422, "Analiz bitiş tarihi başlangıç tarihinden önce olamaz.")

            s05["analysis_start_date"] = start_dt.isoformat()
            s05["analysis_end_date"] = end_dt.isoformat()
            s05["done"] = True
            s05["completed"] = _stamp(user)
            sample.planned_start = start_dt
            sample.planned_end = end_dt
            if sample.experiment_start_date is None:
                sample.experiment_start_date = start_dt
            if not s05.get("actual_completed_date"):
                sample.experiment_end_date = end_dt
            if (sample.stored_status or "").upper() == "EXPECTED":
                sample.stored_status = "PLANNED"
            audit_reason = f"Adım 05 tamamlandı (Analiz: {start_dt.isoformat()} -> {end_dt.isoformat()})."

    elif step_key == "06":
        raise HTTPException(422, "06. adım için '/step/06/generate-agreement' üzerinden FM.060 Sponsor Sözleşmesini oluşturun.")

    elif step_key == "07":
        _assert_role(flags, "step_07", "Adım 07 (İmzalı Sözleşme)")
        if not redaction.visibility_flags(user)["commercial_docs"]:
            raise HTTPException(403, "Ticari belgeler görünürlüğü kapalı olduğundan 07. adım güncellenemez.")
        if not (rev.get("files") or {}).get("signed_agreement"):
            raise HTTPException(422, "07. adımı tamamlamak için imzalı sponsor sözleşmesini yükleyin.")
        steps["07"]["done"] = True
        steps["07"]["returned_from_08"] = None
        steps["07"]["completed"] = _stamp(user)
        audit_reason = "Adım 07 tamamlandı (İmzalı sponsor sözleşmesi onaylandı)."

    elif step_key == "08":
        s08 = steps["08"]
        slot = payload.approval_slot
        if payload.decision == "RETURN":
            if not (flags["step_08_receiving"] or flags["step_08_tby"]):
                raise HTTPException(403, "Sevkiyat dosyasını iade etmek için GLP Numune Kabul Sorumlusu veya GLP Test Birim Yöneticisi yetkisi gerekir.")
            if s08.get("done"):
                raise HTTPException(409, "08. adım her iki yetkili tarafından onaylanıp tamamlandığı için artık iade edilemez.")
            reason = (payload.reason or "").strip()
            if len(reason) < 3:
                raise HTTPException(422, "Düzeltmeye iade için en az 3 karakterlik gerekçe girin.")
            ret = _stamp(user, decision="RETURN", reason=reason)
            s08["approvals"] = {}
            s08["done"] = False
            s08["last_return"] = ret
            s08.setdefault("history", []).append(ret)
            steps["07"]["done"] = False
            steps["07"]["returned_from_08"] = ret
            audit_reason = f"Adım 08 düzeltmeye iade edildi (07. adıma döndü): {reason}"
        else:
            if slot not in ("receiving", "tby"):
                raise HTTPException(422, "Onay rolü 'receiving' (Numune Kabul) veya 'tby' (Test Birim Yöneticisi) olmalıdır.")
            if slot == "receiving":
                _assert_role(flags, "step_08_receiving", "GLP Numune Kabul Sorumlusu")
            else:
                _assert_role(flags, "step_08_tby", "GLP Test Birim Yöneticisi")
            approvals = s08.setdefault("approvals", {})
            if slot in approvals:
                raise HTTPException(409, "Bu sevkiyat onay alanı zaten onaylanmış.")
            if any(isinstance(entry, dict) and entry.get("actor_id") == user.id for entry in approvals.values()):
                raise HTTPException(409, "Her sevkiyat onayı ayrı bir yetkili tarafından verilmelidir (aynı kişi iki onayı birden veremez).")
            entry = _stamp(user, slot=slot, note=(payload.reason or "").strip())
            approvals[slot] = entry
            s08.setdefault("history", []).append(entry)
            if "receiving" in approvals and "tby" in approvals:
                s08["done"] = True
                s08["completed"] = _stamp(user)
                audit_reason = f"Adım 08 tamamlandı ({slot} onayıyla her iki sevkiyat onayı alındı; kargo adımına geçildi)."
            else:
                audit_reason = f"Adım 08 kısmi onay alındı ({slot}); diğer sorumlu bekleniyor."

    elif step_key == "09":
        s09 = steps["09"]
        rev02_enforced = is_rev02_enforced(sample, row)
        if payload.approval_slot == "edirne_receipt":
            _assert_role(flags, "step_08_receiving", "GLP Numune Kabul Sorumlusu")
            if not _step_done(rev, "08"):
                raise HTTPException(409, "Edirne teslim kaydı için önce 08. adımda her iki sevkiyat onayı tamamlanmalıdır.")
            if (sample.stored_status or "").upper() == "COMPLETED":
                raise HTTPException(409, "Tamamlanmış çalışmada Edirne teslim kaydı yeniden tetiklenemez.")
            if (s09.get("edirne_receipt") or {}).get("date") or _any_trm_accepted(db, sample):
                raise HTTPException(409, "Numune Edirne'de zaten teslim alınmış veya teknik kabulü tamamlanmıştır.")
            if rev02_enforced:
                r_date = facility_today()
            else:
                r_date = payload.edirne_receipt_date or facility_today()
                if r_date > facility_today():
                    raise HTTPException(422, "Edirne teslim tarihi gelecekte olamaz.")
            s09["edirne_receipt"] = _stamp(user, date=r_date.isoformat(), auto_dated=rev02_enforced, done=True)
            sample.lab_arrival_date = r_date
            sample.sample_status = "Edirne'de teslim alındı" if rev02_enforced else "Kabul edildi"
            if (sample.stored_status or "").upper() == "EXPECTED":
                sample.stored_status = "PLANNED"
            ss.sync_requested_test_shared_fields(db, sample, {"lab_arrival_date", "sample_status"})
            audit_reason = f"Adım 09: Numune Edirne'de teslim alındı ({r_date.isoformat()})."
        else:
            _assert_role(flags, "step_09_cargo", "Adım 09 (Kargo Fotoğrafı)")
            files_map = rev.get("files") or {}
            if rev02_enforced:
                missing_photos = []
                if not files_map.get("shipment_photo_inside"):
                    missing_photos.append("Kargo İç Görsel")
                if not files_map.get("shipment_photo_outside"):
                    missing_photos.append("Kargo Dış Görsel")
                if missing_photos:
                    raise HTTPException(422, f"09. adımı tamamlamak için eksik kargo görsellerini yükleyin: {', '.join(missing_photos)}.")
            elif not files_map.get("shipment_photo") and not (
                files_map.get("shipment_photo_inside") and files_map.get("shipment_photo_outside")
            ):
                raise HTTPException(422, "09. adımı tamamlamak için kargo fotoğrafını yükleyin.")
            if payload.cargo_note is not None and redaction.visibility_flags(user)["sales_notes"]:
                s09["cargo_note"] = payload.cargo_note.strip()
            s09["done"] = True
            s09["completed"] = _stamp(user)
            audit_reason = "Adım 09 tamamlandı (Kargo iç/dış görselleri ve notu kaydedildi)."

    elif step_key == "10":
        _assert_role(flags, "step_10", "Adım 10 (Fatura & Final Ödeme)")
        if not redaction.visibility_flags(user)["financials"]:
            raise HTTPException(403, "Ödeme ve fatura görünürlüğü kapalı olduğundan 10. adım güncellenemez.")
        s10 = steps["10"]
        rev02_enforced = is_rev02_enforced(sample, row)
        if payload.payment_status is not None:
            s10["payment_status"] = payload.payment_status.strip()
        if payload.invoice_no is not None:
            s10["invoice_no"] = payload.invoice_no.strip()
        if payload.final_payment_amount is not None:
            s10["final_payment_amount"] = payload.final_payment_amount.strip()

        mark_paid = payload.payment_completed if payload.payment_completed is not None else (not rev02_enforced)
        if mark_paid:
            if not (rev.get("files") or {}).get("invoice_file"):
                raise HTTPException(422, "Ödeme tamamlandı onayı için önce fatura dosyasını yükleyin.")
            if not str(s10.get("payment_status") or "").strip():
                s10["payment_status"] = "Ödeme Yapıldı"
            s10["payment_completed"] = True
            s10["payment_completed_stamp"] = _stamp(user)
            s10["done"] = True
            s10["completed"] = _stamp(user)
            sample.payment_status = s10["payment_status"]
            ss.sync_requested_test_shared_fields(db, sample, {"payment_status"})
            audit_reason = f"Adım 10 tamamlandı (Fatura yüklü, Ödeme Tamamlandı: {s10['payment_status']})."
        else:
            if s10.get("payment_completed") and _any_draft_report_sent(db, sample):
                raise HTTPException(409, "Taslak rapor gönderildikten sonra 'Ödeme Tamamlandı' durumu geri alınamaz.")
            s10["payment_completed"] = False
            s10["done"] = False
            s10["updated"] = _stamp(user)
            if s10.get("payment_status"):
                sample.payment_status = s10["payment_status"]
                ss.sync_requested_test_shared_fields(db, sample, {"payment_status"})
            audit_reason = f"Adım 10 kısmi/ara ödeme kaydedildi ({s10.get('payment_status') or 'Taslak'}; tam ödeme bekleniyor)."

    row = _commit(db, sample, row, data, old_data, user, f"SALES_OPS_STEP_{step_key}", audit_reason)
    return public_state(db, sample, row, user, sample_permissions)


def upload_step_file(
    db: Session,
    sample: SampleRecord,
    user: User,
    sample_permissions: Dict[str, Any],
    step_key: str,
    kind: str,
    revision: int,
    filename: str,
    content: bytes,
) -> Dict[str, Any]:
    if sample.parent_sample_id:
        raise HTTPException(409, "Satış ve operasyon dosyaları ana numune kaydı üzerinden yüklenir.")
    spec = FILE_STEP_AND_ROLES.get(kind)
    if not spec or spec[0] != step_key:
        raise HTTPException(404, f"'{step_key}' adımı için geçersiz belge türü: {kind}")

    flags = role_flags(user, sample_permissions)
    role_key = spec[1]
    role_labels = {
        "step_01": "Adım 01 (Teklif & Onay)",
        "step_04": "Adım 04 (Numune Fotoğrafları)",
        "step_07": "Adım 07 (İmzalı Sözleşme)",
        "step_09_cargo": "Adım 09 (Kargo Fotoğrafı)",
        "step_10": "Adım 10 (Fatura)",
    }
    _assert_role(flags, role_key, role_labels[role_key])
    redaction.assert_file_download_allowed(user, kind=kind)

    row = db.get(SampleShipment, sample.id)
    _assert_revision(row, revision)
    old_data = copy.deepcopy(row.data) if (row and isinstance(row.data, dict)) else {}
    data = copy.deepcopy(old_data)
    legacy = is_legacy_record(sample, row)
    rev = _get_or_init_rev01(sample, data, legacy=legacy)

    if rev.get("cancelled"):
        raise HTTPException(409, "İptal edilmiş çalışmaya dosya yüklenemez.")
    prereq_err = _step_prerequisite_error(rev, step_key, legacy=legacy)
    if prereq_err:
        raise HTTPException(409, prereq_err)
    if kind == "sample_photos":
        if not (rev["steps"].get("04") or {}).get("arrived_istanbul"):
            raise HTTPException(
                409,
                "Numune İstanbul'a ulaşmadan numune fotoğrafı yüklenemez; önce 04. adımda 'Numune İstanbul'a geldi mi?' seçeneğini 'Evet' olarak kaydedin.",
            )
        has_08_act = _step_done(rev, "08") or bool(((rev.get("steps") or {}).get("08") or {}).get("approvals"))
        if has_08_act:
            raise HTTPException(409, "08. adımda sevkiyat onayı verildikten sonra numune fotoğrafı eklenemez.")
    elif kind in ("shipment_photo", "shipment_photo_inside", "shipment_photo_outside"):
        if (
            _step_done(rev, "09")
            or bool(((rev.get("steps") or {}).get("09") or {}).get("edirne_receipt"))
            or (sample.stored_status or "").upper() == "COMPLETED"
        ):
            raise HTTPException(409, "09. adım tamamlandıktan veya numune Edirne'de teslim alındıktan sonra kargo fotoğrafı değiştirilemez.")
    else:
        post_err = _step_post_lock_error(rev, step_key)
        if post_err:
            raise HTTPException(409, post_err)

    allowed_exts = (
        PHOTO_UPLOAD_EXTENSIONS
        if kind in ("sample_photos", "shipment_photo", "shipment_photo_inside", "shipment_photo_outside")
        else ALLOWED_UPLOAD_EXTENSIONS
    )
    safe_name, ext = validate_and_sanitize_upload(
        raw_filename=filename,
        content=content,
        allowed_extensions=allowed_exts,
        max_mb=settings.MAX_UPLOAD_MB,
    )
    content, safe_name, ext = optimize_uploaded_image(content, safe_name, ext)
    file_sha = hashlib.sha256(content).hexdigest()
    dest_dir = Path(settings.UPLOAD_DIR) / "sales_ops"
    dest_dir.mkdir(parents=True, exist_ok=True)
    files = rev.setdefault("files", {})

    # SHA-256 deduplication for multi-photo slot (sample_photos)
    if kind == "sample_photos":
        existing_photos = list(files.get("sample_photos") or [])
        if any(isinstance(ph, dict) and ph.get("sha256") == file_sha for ph in existing_photos):
            return public_state(db, sample, row, user, sample_permissions)

    stored_name = f"{uuid4().hex}.{ext}"
    dest_path = dest_dir / stored_name
    entry = _stamp(
        user,
        filename=safe_name,
        stored_name=stored_name,
        size_bytes=len(content),
        ext=f".{ext}",
        sha256=file_sha,
    )
    prev_stored_name: Optional[str] = None
    if kind == "sample_photos":
        photos = list(files.get("sample_photos") or [])
        photos.append(entry)
        files["sample_photos"] = photos
    else:
        prev_entry = files.get(kind)
        if isinstance(prev_entry, dict) and prev_entry.get("stored_name"):
            prev_stored_name = str(prev_entry["stored_name"])
        files[kind] = entry
        if step_key == "01" and kind in ("quote_pdf", "customer_approval") and sample.quote_id:
            from app.services import quote_service
            quote_service.sync_quote_from_step01(db, sample, attachments={kind: entry})

    # Auto-complete single-file upload steps (07 signed_agreement; 09 dual cargo photos on Rev.02 or legacy single photo)
    rev02_enforced = is_rev02_enforced(sample, row)
    if step_key == "07" and kind == "signed_agreement":
        rev["steps"]["07"]["done"] = True
        rev["steps"]["07"]["returned_from_08"] = None
        rev["steps"]["07"]["completed"] = _stamp(user)
    elif step_key == "09" and kind in ("shipment_photo_inside", "shipment_photo_outside"):
        if files.get("shipment_photo_inside") and files.get("shipment_photo_outside"):
            rev["steps"]["09"]["done"] = True
            rev["steps"]["09"]["completed"] = _stamp(user)
    elif step_key == "09" and kind == "shipment_photo" and not rev02_enforced:
        rev["steps"]["09"]["done"] = True
        rev["steps"]["09"]["completed"] = _stamp(user)

    try:
        dest_path.write_bytes(content)
        row = _commit(db, sample, row, data, old_data, user, f"SALES_OPS_UPLOAD_{kind.upper()}", f"{step_key}. adım belgesi yüklendi: {safe_name}")
    except Exception:
        dest_path.unlink(missing_ok=True)
        raise
    if prev_stored_name and prev_stored_name != stored_name and not is_stored_file_referenced(db, prev_stored_name):
        if not safe_unlink_upload(dest_dir, prev_stored_name):
            safe_unlink_upload(Path(settings.UPLOAD_DIR), prev_stored_name)
    return public_state(db, sample, row, user, sample_permissions)


def delete_step_file(
    db: Session,
    sample: SampleRecord,
    user: User,
    sample_permissions: Dict[str, Any],
    step_key: str,
    kind: str,
    revision: int,
    index: int = 0,
) -> Dict[str, Any]:
    if sample.parent_sample_id:
        raise HTTPException(409, "Satış ve operasyon dosyaları ana numune kaydı üzerinden yönetilir.")
    is_fm060 = step_key == "06" and kind == "generated_agreement"
    spec = FILE_STEP_AND_ROLES.get(kind)
    if not is_fm060 and (not spec or spec[0] != step_key):
        raise HTTPException(404, f"'{step_key}' adımı için geçersiz belge türü: {kind}")

    is_sysadmin = has_role(user, "SYSADMIN")
    flags = role_flags(user, sample_permissions)
    role_key = "step_06" if is_fm060 else spec[1]
    role_labels = {
        "step_01": "Adım 01 (Teklif & Onay)",
        "step_04": "Adım 04 (Numune Fotoğrafları)",
        "step_06": "Adım 06 (FM.060 Sözleşme)",
        "step_07": "Adım 07 (İmzalı Sözleşme)",
        "step_09_cargo": "Adım 09 (Kargo Fotoğrafı)",
        "step_10": "Adım 10 (Fatura)",
    }

    row = db.get(SampleShipment, sample.id)
    _assert_revision(row, revision)
    old_data = copy.deepcopy(row.data) if (row and isinstance(row.data, dict)) else {}
    data = copy.deepcopy(old_data)
    legacy = is_legacy_record(sample, row)
    rev = _get_or_init_rev01(sample, data, legacy=legacy)

    if rev.get("cancelled") and not is_sysadmin:
        raise HTTPException(403, "İptal edilmiş çalışmadan belgeyi yalnızca Sistem Yöneticisi (SYSADMIN) silebilir.")

    if kind == "sample_photos":
        step_done = _step_done(rev, "08") or bool(((rev.get("steps") or {}).get("08") or {}).get("approvals"))
    else:
        step_done = _step_done(rev, step_key)

    if step_done:
        if not is_sysadmin:
            raise HTTPException(
                403,
                "Tamamlanmış adımdaki belgeyi yalnızca Sistem Yöneticisi (SYSADMIN) silebilir.",
            )
    else:
        if not is_sysadmin:
            _assert_role(flags, role_key, role_labels[role_key])
            redaction.assert_file_download_allowed(user, kind=kind)

    files = rev.setdefault("files", {})
    removed_entry: Optional[Dict[str, Any]] = None
    if kind == "sample_photos":
        photos = list(files.get("sample_photos") or [])
        if not (0 <= index < len(photos)):
            raise HTTPException(404, "Silinecek numune fotoğrafı bulunamadı.")
        removed_entry = photos.pop(index)
        files["sample_photos"] = photos
    else:
        cur = files.get(kind)
        if not isinstance(cur, dict) or not cur.get("stored_name"):
            raise HTTPException(404, "Silinecek belge bulunamadı.")
        removed_entry = files.pop(kind)
        # If Step 01 Quote attachment and NO sibling samples share the Quote, clear it on Quote too
        if step_key == "01" and kind in ("quote_pdf", "customer_approval") and sample.quote_id:
            from app.models.quote import Quote
            sibling_count = (
                db.query(SampleRecord.id)
                .filter(
                    SampleRecord.quote_id == sample.quote_id,
                    SampleRecord.parent_sample_id.is_(None),
                    SampleRecord.id != sample.id,
                )
                .count()
            )
            if sibling_count == 0:
                q_row = db.get(Quote, sample.quote_id)
                if q_row is not None and isinstance(q_row.attachments, dict) and kind in q_row.attachments:
                    atts = dict(q_row.attachments)
                    atts.pop(kind, None)
                    q_row.attachments = atts
                    flag_modified(q_row, "attachments")

    # Re-open completed step when a required file is removed by SYSADMIN
    required_reopen_kinds = {
        "01": {"quote_pdf", "customer_approval"},
        "06": {"generated_agreement"},
        "07": {"signed_agreement"},
        "09": {"shipment_photo", "shipment_photo_inside", "shipment_photo_outside"},
        "10": {"invoice_file"},
    }
    should_reopen = step_done and kind in required_reopen_kinds.get(step_key, set())
    if should_reopen and step_key == "09" and kind == "shipment_photo":
        # Legacy single cargo photo is optional once both split inside/outside photos exist
        if files.get("shipment_photo_inside") and files.get("shipment_photo_outside"):
            should_reopen = False
    if should_reopen:
        st_obj = rev.setdefault("steps", {}).setdefault(step_key, {})
        st_obj["done"] = False
        st_obj.pop("completed", None)
    if step_key == "10" and kind == "invoice_file":
        s10 = rev.setdefault("steps", {}).setdefault("10", {})
        if s10.get("payment_completed") or s10.get("done"):
            s10["payment_completed"] = False
            s10.pop("payment_completed_stamp", None)
            s10["done"] = False
            s10.pop("completed", None)
            if (s10.get("payment_status") or "").strip().lower() == "ödeme yapıldı":
                s10["payment_status"] = "Fatura Bekleniyor"
            if (sample.payment_status or "").strip().lower() == "ödeme yapıldı":
                sample.payment_status = "Fatura Bekleniyor"
                ss.sync_requested_test_shared_fields(db, sample, {"payment_status"})

    removed_filename = str((removed_entry or {}).get("filename") or kind)
    removed_stored = str((removed_entry or {}).get("stored_name") or "").strip() or None
    row = _commit(
        db,
        sample,
        row,
        data,
        old_data,
        user,
        f"SALES_OPS_DELETE_{kind.upper()}",
        f"{step_key}. adım belgesi silindi: {removed_filename}",
    )
    if removed_stored and not is_stored_file_referenced(db, removed_stored):
        dest_dir = Path(settings.UPLOAD_DIR) / "sales_ops"
        if not safe_unlink_upload(dest_dir, removed_stored):
            safe_unlink_upload(Path(settings.UPLOAD_DIR), removed_stored)
    return public_state(db, sample, row, user, sample_permissions)


def generate_step_06_agreement(
    db: Session,
    sample: SampleRecord,
    user: User,
    sample_permissions: Dict[str, Any],
    payload: GenerateAgreementPayload,
) -> Dict[str, Any]:
    if sample.parent_sample_id:
        raise HTTPException(409, "Sponsor sözleşmesi ana numune kaydı üzerinden oluşturulur.")
    flags = role_flags(user, sample_permissions)
    _assert_role(flags, "step_06", "Adım 06 (FM.060 Sözleşme)")
    if not redaction.visibility_flags(user)["commercial_docs"]:
        raise HTTPException(403, "Ticari belgeler görünürlüğü kapalı olduğundan FM.060 sözleşmesi oluşturulamaz.")

    row = db.get(SampleShipment, sample.id)
    _assert_revision(row, payload.revision)
    old_data = copy.deepcopy(row.data) if (row and isinstance(row.data, dict)) else {}
    data = copy.deepcopy(old_data)
    rev = _get_or_init_rev01(sample, data)

    if rev.get("cancelled"):
        raise HTTPException(409, "İptal edilmiş çalışma için sözleşme oluşturulamaz.")
    prereq_err = _step_prerequisite_error(rev, "06")
    if prereq_err:
        raise HTTPException(409, prereq_err)
    post_err = _step_post_lock_error(rev, "06")
    if post_err:
        raise HTTPException(409, post_err)

    fields = payload.fields.model_dump()
    missing = fm060.validate_fm060_fields(fields)
    if missing:
        raise HTTPException(422, f"FM.060 Sponsor Sözleşmesi için zorunlu alanlar eksik: {', '.join(missing)}.")

    docx_bytes = fm060.build_fm060_docx(fields)
    dest_dir = Path(settings.UPLOAD_DIR) / "sales_ops"
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_code = "".join(c if c.isalnum() or c in "._-" else "_" for c in (sample.display_study_code or f"sample_{sample.id}"))
    filename = f"FM060_Sponsor_Sozlesmesi_{safe_code}.docx"
    stored_name = f"{uuid4().hex}.docx"
    dest_path = dest_dir / stored_name

    prev_fm060_stored = str((((rev.get("files") or {}).get("generated_agreement") or {}).get("stored_name")) or "").strip() or None
    rev["steps"]["06"] = {
        "done": True,
        "fields": fields,
        "completed": _stamp(user),
    }
    rev.setdefault("files", {})["generated_agreement"] = _stamp(
        user, filename=filename, stored_name=stored_name, size_bytes=len(docx_bytes), ext=".docx",
    )
    if sample.study_agreement_date is None:
        sample.study_agreement_date = facility_today()
    # Keep Step 01 quote_no / sponsor_name synced if user refined them
    if fields.get("quote_no") and not (sample.quote_no or "").strip():
        sample.quote_no = fields["quote_no"].strip()

    try:
        dest_path.write_bytes(docx_bytes)
        row = _commit(db, sample, row, data, old_data, user, "SALES_OPS_GENERATE_FM060", f"FM.060 Sponsor Sözleşmesi oluşturuldu: {filename}")
    except Exception:
        dest_path.unlink(missing_ok=True)
        raise
    if prev_fm060_stored and prev_fm060_stored != stored_name and not is_stored_file_referenced(db, prev_fm060_stored):
        safe_unlink_upload(dest_dir, prev_fm060_stored)
    return public_state(db, sample, row, user, sample_permissions)


def early_cancel(
    db: Session,
    sample: SampleRecord,
    user: User,
    sample_permissions: Dict[str, Any],
    payload: EarlyCancelPayload,
) -> Dict[str, Any]:
    if sample.parent_sample_id:
        raise HTTPException(409, "İptal işlemi ana numune kaydı üzerinden yapılır.")
    flags = role_flags(user, sample_permissions)
    if not flags["cancel"]:
        raise HTTPException(
            403,
            "Bu işlem için 'Çalışmayı İptal Etme' yetkisi gereklidir.",
        )

    row = db.get(SampleShipment, sample.id)
    _assert_revision(row, payload.revision)
    old_data = copy.deepcopy(row.data) if (row and isinstance(row.data, dict)) else {}
    data = copy.deepcopy(old_data)
    rev = _get_or_init_rev01(sample, data)

    if rev.get("cancelled"):
        raise HTTPException(409, "Çalışma zaten iptal edilmiş.")
    if _step_done(rev, "08") or bool(((rev.get("steps") or {}).get("08") or {}).get("approvals")):
        raise HTTPException(409, "08. adımda sevkiyat onayı başlamış veya tamamlanmış çalışma iptal edilemez.")

    reason = payload.cancel_reason.strip()
    if len(reason) < 3:
        raise HTTPException(422, "İptal sebebi en az 3 karakter olmalıdır.")
    active_step = next((k for k in STEP_ORDER if not _step_done(rev, k)), "08")
    cancel_stamp = _stamp(user, reason=reason, at_step=active_step)
    rev["cancelled"] = cancel_stamp
    sample.stored_status = "CANCELLED"
    ss.clear_manual_status_override(sample)
    _invalidate_downstream(rev, "08")

    row = _commit(db, sample, row, data, old_data, user, "SALES_OPS_CANCEL", f"Çalışma iptal edildi (Adım {active_step}): {reason}")
    return public_state(db, sample, row, user, sample_permissions)


def get_stored_file(
    db: Session,
    sample: SampleRecord,
    kind: str,
    index: int = 0,
) -> Tuple[Path, str, str]:
    row = db.get(SampleShipment, sample.id)
    rev = (row.data or {}).get("rev01") if (row and isinstance(row.data, dict)) else None
    files = (rev or {}).get("files") or {}
    entry = files.get(kind)
    if kind == "sample_photos":
        if not isinstance(entry, list) or not (0 <= index < len(entry)):
            raise HTTPException(404, "Numune fotoğrafı bulunamadı.")
        entry = entry[index]
    if not isinstance(entry, dict) or not entry.get("stored_name"):
        raise HTTPException(404, "Dosya bulunamadı.")
    root = (Path(settings.UPLOAD_DIR) / "sales_ops").resolve()
    path = (root / entry["stored_name"]).resolve()
    if path.parent != root or not path.is_file():
        # Also allow files stored in UPLOAD_DIR root from draft intake copy
        alt_root = Path(settings.UPLOAD_DIR).resolve()
        alt_path = (alt_root / entry["stored_name"]).resolve()
        if alt_path.parent == alt_root and alt_path.is_file():
            path = alt_path
        else:
            raise HTTPException(404, "Dosya depolama alanında bulunamadı.")
    media = MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return path, entry.get("filename") or path.name, media


def list_summary_flags(
    sample: SampleRecord,
    row: Optional[SampleShipment],
    *,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Compute lightweight operational bottleneck flags for tracking list cards without extra DB queries."""
    ref_today = today or facility_today()
    data = copy.deepcopy(row.data) if (row and isinstance(row.data, dict)) else {}
    rev = _normalize_rev01_v2(data.get("rev01")) if isinstance(data.get("rev01"), dict) else None
    cancelled = bool(rev.get("cancelled")) if rev else ((sample.stored_status or "").upper() == "CANCELLED")
    is_closed = (sample.stored_status or "").upper() in ("COMPLETED", "CANCELLED")
    steps = (rev.get("steps") or {}) if rev else {}
    s05 = steps.get("05") or {}
    s07 = steps.get("07") or {}
    s08 = steps.get("08") or {}
    s10 = steps.get("10") or {}

    awaiting_shipment_approval = bool(
        (not cancelled)
        and (not is_closed)
        and rev is not None
        and bool(s07.get("done"))
        and (not bool(s08.get("done")))
    )

    legacy = is_legacy_record(sample, row)
    pay_norm = ss.norm_key(sample.payment_status)
    legacy_already_paid = legacy and pay_norm in ("odeme yapildi", "odendi", "paid")

    end_str = (
        s05.get("actual_completed_date")
        or (sample.experiment_end_date.isoformat() if sample.experiment_end_date else None)
        or s05.get("analysis_end_date")
        or (sample.planned_end.isoformat() if sample.planned_end else None)
    )
    end_dt = ss.parse_date_any(end_str)
    days_left = (end_dt - ref_today).days if end_dt else None
    invoice_reminder_due = bool(
        (not cancelled)
        and (not is_closed)
        and (not bool(s10.get("done")))
        and (not legacy_already_paid)
        and end_dt is not None
        and days_left is not None
        and days_left <= 7
    )

    return {
        "awaiting_shipment_approval": awaiting_shipment_approval,
        "invoice_reminder_due": invoice_reminder_due,
        "days_until_analysis_end": days_left,
    }


def is_sample_cancelled_for_planning(db: Session, sample: Optional[SampleRecord]) -> Optional[str]:
    if sample is None:
        return None
    root = db.get(SampleRecord, sample.parent_sample_id) if sample.parent_sample_id else sample
    if root is None:
        root = sample
    if (root.stored_status or "").upper() == "CANCELLED":
        return "Bu çalışma iptal edildiği için planlama ve analiz başlatılamaz."
    row = db.get(SampleShipment, root.id)
    rev = (row.data or {}).get("rev01") if (row and isinstance(row.data, dict)) else None
    if isinstance(rev, dict) and rev.get("cancelled"):
        reason = rev["cancelled"].get("reason") or ""
        return f"Çalışma iptal edildi ({reason}); sevkiyat ve analiz başlatılamaz."
    return None
