"""Edirne Laboratuvar İş Akışı Motoru (Rev.02 — Adım 11–16).

State lives inside SampleRecord.workflow["lab_rev02"] with optimistic revision locking.
Files are stored with UUID names under {UPLOAD_DIR}/lab_ops/{sample_id}/.
"""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.models.sample import SampleRecord, SampleShipment
from app.models.study import Study, StudyStatus
from app.models.user import User, has_role
from app.services import permission_redaction as redaction
from app.services import sales_ops_workflow as sales_ops
from app.services import sample_access
from app.services import sample_requested_tests as requested_tests
from app.services import sample_service as ss
from app.services.audit_trail import record_audit_event
from app.services.protocol_registry import resolve_protocol
from app.utils.facility_time import facility_today
from app.utils.file_security import (
    is_stored_file_referenced,
    optimize_uploaded_image,
    safe_unlink_upload,
    validate_and_sanitize_upload,
)
from app.utils.security import has_capability

LAB_STEP_KEYS: Tuple[str, ...] = ("11", "12", "13", "14", "15", "16")

ANIMAL_FILE_KINDS: Tuple[str, ...] = (
    "animal_delivery_doc",
    "animal_suitability_doc",
    "animal_disinfection_doc",
    "animal_issue_report_doc",
)

LAB_FILE_SPECS: Dict[str, Tuple[str, str]] = {
    "ethics_approval_doc": ("12", "lab.ethics_approval"),
    "animal_delivery_doc": ("13", "lab.animal_order_manage"),
    "animal_suitability_doc": ("13", "lab.animal_order_manage"),
    "animal_disinfection_doc": ("13", "lab.animal_order_manage"),
    "animal_issue_report_doc": ("13", "lab.animal_order_manage"),
    "draft_customer_approval_doc": ("15", "report.koray_draft_customer_approval"),
}

ALLOWED_LAB_FILE_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "webp"}

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

LAB_STEP_META: Dict[str, Dict[str, str]] = {
    "11": {
        "no": "11",
        "role_label": "GLP Numune Kabul Sorumlusu (Koray)",
        "title": "TRM Teknik Kabul ve Arşivleme",
        "desc": "Edirne'ye ulaşan numunenin fiziksel kabulü yapılır, TIIS verileri teyit edilir ve test madde kodu atanır.",
    },
    "12": {
        "no": "12",
        "role_label": "Çalışma Yöneticisi (SD)",
        "title": "Çalışma Adı ve Etik Kurul Onay Belgesi",
        "desc": "Çalışma Yöneticisi resmî çalışma adını girer ve ıslak imzalı Etik Kurul onay belgesinin taramasını yükler.",
    },
    "13": {
        "no": "13",
        "role_label": "GLP Laboratuvar Müdürü (Emine)",
        "title": "Hayvan Siparişi ve Teslim Belgeleri (3+1)",
        "desc": "Hayvan siparişi verilir; teslim alındığında Teslim, Uygunluk ve Dezenfeksiyon belgeleri ile sorun varsa Hasar Tutanağı yüklenir.",
    },
    "14": {
        "no": "14",
        "role_label": "Çalışma Yöneticisi → GLP Lab Müdürü · ÇY + QA",
        "title": "Gerçek Çalışma Planlama ve Resmî Study Plan İmzaları",
        "desc": "ÇY taslak takvimi oluşturur, GLP Laboratuvar Müdürü (Emine) onaylar veya revizyon ister; resmî Study Plan ÇY + QA tarafından imzalanır.",
    },
    "15": {
        "no": "15",
        "role_label": "GLP Numune Kabul Sorumlusu (Koray)",
        "title": "Taslak Rapor Gönderimi ve Müşteri Onayı",
        "desc": "Adım 10'da faturalı tam ödeme tamamlandıktan sonra Koray taslak raporu gönderir ve müşteri onay maili/beyanını yükler.",
    },
    "16": {
        "no": "16",
        "role_label": "SD + TBY + QA → Koray",
        "title": "Final Rapor Onayları ve Müşteriye Gönderim",
        "desc": "SD, TBY ve QA ayrı kişiler olarak onay verdikten sonra Koray final raporu gönderir ve çalışma 'Tamamlandı' olarak kapanır.",
    },
}


class LabStepActionPayload(BaseModel):
    revision: int = Field(ge=0)
    # Step 11 (TRM Technical Acceptance)
    test_item_code: Optional[str] = Field(default=None, max_length=120)
    received_quantity: Optional[str] = Field(default=None, max_length=120)
    lot_no: Optional[str] = Field(default=None, max_length=120)
    manufacture_date: Optional[str] = Field(default=None, max_length=120)
    expiry_date: Optional[str] = Field(default=None, max_length=120)
    storage_condition: Optional[str] = Field(default=None, max_length=255)
    extraction_polar: Optional[bool] = None
    extraction_polar_solvent: Optional[str] = Field(default=None, max_length=255)
    extraction_non_polar: Optional[bool] = None
    extraction_non_polar_solvent: Optional[str] = Field(default=None, max_length=255)
    sample_note: Optional[str] = Field(default=None, max_length=1000)
    complete: Optional[bool] = None
    # Step 12 (Ethics)
    study_title: Optional[str] = Field(default=None, max_length=500)
    committee_ref: Optional[str] = Field(default=None, max_length=120)
    # Step 13 (Animal Order & Delivery — Emine only)
    phase: Optional[Literal["order", "delivery", "send", "customer_approve", "sign", "revoke", "dispatch"]] = None
    order_date: Optional[date] = None
    estimated_delivery_days: Optional[int] = Field(default=None, ge=0, le=365)
    expected_delivery_date: Optional[date] = None
    received_date: Optional[date] = None
    issue_status: Optional[Literal["NO_ISSUE", "HAS_ISSUE"]] = None
    issue_note: Optional[str] = Field(default=None, max_length=1000)
    # Step 15 & 16 (Report Dispatch & Approvals)
    sent_date: Optional[date] = None
    approved_date: Optional[date] = None
    customer_approver_name: Optional[str] = Field(default=None, max_length=255)
    customer_approval_ref: Optional[str] = Field(default=None, max_length=255)
    approver: Optional[Literal["CY", "TBY", "KG"]] = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _public_file_meta(meta: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(meta, dict):
        return None
    return {
        k: v
        for k, v in meta.items()
        if k != "stored_name"
    }


def _root_sample_and_shipment(db: Session, sample: SampleRecord) -> Tuple[SampleRecord, Optional[SampleShipment]]:
    root = db.get(SampleRecord, sample.parent_sample_id) if sample.parent_sample_id else sample
    if root is None:
        root = sample
    return root, db.get(SampleShipment, root.id)


def _default_lab_state(enforced: bool) -> Dict[str, Any]:
    return {
        "version": 2,
        "enforced": bool(enforced),
        "revision": 0,
        "trm_acceptance": {"done": False},
        "ethics": {"done": False},
        "animal": {
            "order_done": False,
            "delivery_done": False,
            "files": {k: None for k in ANIMAL_FILE_KINDS},
        },
        "draft_report": {"sent": False, "customer_approved": False, "file": None},
        "final_report": {
            "signatures": {"CY": None, "TBY": None, "KG": None},
            "ready_for_dispatch": False,
            "sent": False,
        },
    }


def _read_lab_state(sample: SampleRecord, root_ship: Optional[SampleShipment]) -> Dict[str, Any]:
    enforced = sales_ops.is_rev02_enforced(sample, root_ship)
    wf = sample.workflow if isinstance(sample.workflow, dict) else {}
    raw = wf.get("lab_rev02")
    base = _default_lab_state(enforced)
    if not isinstance(raw, dict):
        return base
    merged = copy.deepcopy(base)
    merged["version"] = raw.get("version", 2)
    merged["enforced"] = bool(raw.get("enforced", enforced))
    merged["revision"] = int(raw.get("revision", 0) or 0)
    for sec in ("trm_acceptance", "ethics", "animal", "draft_report", "final_report"):
        if isinstance(raw.get(sec), dict):
            merged[sec].update(copy.deepcopy(raw[sec]))
    if not isinstance(merged["animal"].get("files"), dict):
        merged["animal"]["files"] = {k: None for k in ANIMAL_FILE_KINDS}
    else:
        for k in ANIMAL_FILE_KINDS:
            merged["animal"]["files"].setdefault(k, None)
    if not isinstance(merged["final_report"].get("signatures"), dict):
        merged["final_report"]["signatures"] = {"CY": None, "TBY": None, "KG": None}
    else:
        for k in ("CY", "TBY", "KG"):
            merged["final_report"]["signatures"].setdefault(k, None)
    return merged


def _write_lab_state(sample: SampleRecord, lab: Dict[str, Any]) -> None:
    wf = copy.deepcopy(sample.workflow or {})
    wf["lab_rev02"] = copy.deepcopy(lab)
    sample.workflow = wf


def _check_revision(lab: Dict[str, Any], expected: int) -> None:
    cur = int(lab.get("revision", 0) or 0)
    if cur != int(expected):
        raise HTTPException(
            status_code=409,
            detail="Laboratuvar iş akışı başka bir kullanıcı tarafından güncellendi; lütfen sayfayı yenileyin.",
        )


def _upload_dir(sample_id: int) -> Path:
    root = Path(settings.UPLOAD_DIR).resolve() / "lab_ops" / str(sample_id)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _is_edirne_received(root: SampleRecord, root_ship: Optional[SampleShipment]) -> Tuple[bool, Optional[str]]:
    if root_ship is not None and isinstance(root_ship.data, dict):
        rev = root_ship.data.get("rev01")
        if isinstance(rev, dict):
            s09 = (rev.get("steps") or {}).get("09") or {}
            ed = s09.get("edirne_receipt") or {}
            if isinstance(ed, dict) and ed.get("done"):
                return True, ed.get("date")
    if root.lab_arrival_date is not None:
        return True, root.lab_arrival_date.isoformat()
    return False, None


def _is_trm_accepted(db: Session, sample: SampleRecord, root: SampleRecord, root_ship: Optional[SampleShipment]) -> Tuple[bool, Dict[str, Any]]:
    lab = _read_lab_state(sample, root_ship)
    trm = dict(lab.get("trm_acceptance") or {})
    if trm.get("done"):
        return True, trm
    if sample.parent_sample_id:
        root_lab = _read_lab_state(root, root_ship)
        root_trm = dict(root_lab.get("trm_acceptance") or {})
        if root_trm.get("done"):
            return True, root_trm
    # Pre-Rev.02 fallback
    if not sales_ops.is_rev02_enforced(sample, root_ship):
        if (sample.sample_status or "").strip().lower().startswith("kabul") or (sample.workflow or {}).get("4", {}).get("done"):
            return True, trm
    return False, trm


def is_animal_applicable(sample: SampleRecord, study: Optional[Study] = None) -> Tuple[bool, Optional[str]]:
    if (sample.glp_type or "GLP").strip().upper() == "NON-GLP":
        return False, "Non-GLP çalışmalarında Etik Kurul ve Hayvan Siparişi adımları uygulanmaz."
    proto_code = (
        (study.template_code if study is not None and study.template_code else None)
        or sample.template_code
        or ss.infer_template_code(sample.requested_analysis)
    )
    if proto_code:
        try:
            proto = resolve_protocol(proto_code, template_version=study.template_version if study else sample.template_version)
            if not proto.capabilities.get("uses_animals", True):
                return False, f"{proto.standard} in vitro / hayvansız bir testtir; bu adım uygulanmaz."
        except Exception:
            pass
    return True, None


def get_step12_study_title(sample: SampleRecord) -> Optional[str]:
    wf = sample.workflow if isinstance(sample.workflow, dict) else {}
    lab = wf.get("lab_rev02")
    if isinstance(lab, dict):
        eth = lab.get("ethics")
        if isinstance(eth, dict):
            t = str(eth.get("study_title") or "").strip()
            if t:
                return t
    return None


def ensure_lab_ops_prerequisites_for_planning(db: Session, sample: SampleRecord) -> None:
    """Enforce Step 11 (TRM Acceptance) and Step 12 (Ethics when applicable) before planning on Rev.02 records."""
    root, root_ship = _root_sample_and_shipment(db, sample)
    if not sales_ops.is_rev02_enforced(sample, root_ship):
        return
    trm_done, _ = _is_trm_accepted(db, sample, root, root_ship)
    if not trm_done:
        raise HTTPException(
            status_code=409,
            detail="Planlama başlatmadan önce Adım 11 (TRM Teknik Kabul) tamamlanmalıdır.",
        )
    study = ss.find_study(db, sample.study_code)
    animal_ok, _ = is_animal_applicable(sample, study)
    if animal_ok:
        lab = _read_lab_state(sample, root_ship)
        if not (lab.get("ethics") or {}).get("done"):
            raise HTTPException(
                status_code=409,
                detail="In Vivo GLP çalışmalarında planlama başlatmadan önce Adım 12 (Çalışma Adı ve Etik Kurul Onay Belgesi) tamamlanmalıdır.",
            )


def _is_assigned_sd_or_admin(db: Session, sample: SampleRecord, study: Optional[Study], user: User) -> bool:
    if has_role(user, *ss.SUPER_ROLES):
        return True
    if has_role(user, "TFM"):
        return False
    return sample_access._owns_director_assignment(db, sample, study, user.id)


def _resolve_plan_gate_for_step15(sample: SampleRecord, study: Optional[Study]) -> Tuple[bool, Optional[str]]:
    if (sample.glp_type or "GLP").strip().upper() == "NON-GLP":
        return True, None
    proto_code = (
        (study.template_code if study is not None and study.template_code else None)
        or sample.template_code
        or ss.infer_template_code(sample.requested_analysis)
    )
    requires_op_approval = True
    if proto_code:
        try:
            proto = resolve_protocol(proto_code, template_version=study.template_version if study else sample.template_version)
            requires_op_approval = bool(proto.capabilities.get("operational_plan_approval", False))
        except Exception:
            requires_op_approval = False
    if not requires_op_approval:
        return True, None
    if study is not None and study.status in (
        StudyStatus.APPROVED,
        StudyStatus.IN_PROGRESS,
        StudyStatus.REPORTING,
        StudyStatus.COMPLETED,
    ):
        return True, None
    return False, "Taslak rapor göndermeden önce Adım 14'te çalışma planı GLP Laboratuvar Müdürü (Emine) tarafından onaylanmalıdır."


def get_lab_ops_state(
    db: Session,
    sample: SampleRecord,
    user: User,
    perms: Dict[str, Any],
) -> Dict[str, Any]:
    root, root_ship = _root_sample_and_shipment(db, sample)
    enforced = sales_ops.is_rev02_enforced(sample, root_ship)
    cancelled = bool(sales_ops.is_sample_cancelled_for_planning(db, sample))
    container_only = requested_tests.is_container_only(db, sample)
    study = ss.find_study(db, sample.study_code)
    lab = _read_lab_state(sample, root_ship)

    edirne_done, edirne_date = _is_edirne_received(root, root_ship)
    trm_done, trm_data = _is_trm_accepted(db, sample, root, root_ship)
    animal_applicable, animal_skip_reason = is_animal_applicable(sample, study)

    can_trm = bool(
        has_capability(user, "sample.trm_edit")
        or has_capability(user, "workflow.step_08_receiving")
        or has_role(user, *ss.SUPER_ROLES)
    )
    can_ethics = bool(
        has_capability(user, "lab.ethics_approval")
        and _is_assigned_sd_or_admin(db, sample, study, user)
    )
    can_animal = bool(has_capability(user, "lab.animal_order_manage"))
    can_plan_draft = bool(
        has_capability(user, "planning.prepare_schedule")
        and (
            not has_role(user, "STUDY_DIRECTOR")
            or has_role(user, "SYSADMIN", "ADMIN", "GLP_LAB_MANAGER", "PLANNING_COORDINATOR", "TFM", "PLAN_PREPARER")
            or _is_assigned_sd_or_admin(db, sample, study, user)
        )
    )
    can_lab_mgr_approve = bool(has_capability(user, "planning.lab_manager_approve"))
    can_draft_send = bool(has_capability(user, "report.koray_draft_dispatch"))
    can_draft_cust_approve = bool(has_capability(user, "report.koray_draft_customer_approval"))
    can_sign_cy = bool(
        has_capability(user, "glp.sd_sign")
        and _is_assigned_sd_or_admin(db, sample, study, user)
    )
    can_sign_tby = bool(has_capability(user, "report.tby_final_sign"))
    can_sign_kg = bool(
        has_capability(user, "glp.qa_sign")
        and (
            has_role(user, *ss.SUPER_ROLES)
            or study is None
            or study.qa_officer_id in (None, user.id)
        )
    )
    can_final_dispatch = bool(has_capability(user, "report.koray_final_dispatch"))

    pay_ok, pay_reason = sales_ops.is_root_payment_completed(db, sample)
    plan_ok, plan_reason = _resolve_plan_gate_for_step15(sample, study)

    # Step 11 — TRM Technical Acceptance
    s11_locked = bool(cancelled or (enforced and not edirne_done))
    s11_lock_reason = (
        "Çalışma iptal edildi."
        if cancelled
        else ("Önce Adım 09'da Edirne teslim kaydı tamamlanmalıdır." if s11_locked else None)
    )
    s11_data = {
        "edirne_received": edirne_done,
        "edirne_receipt_date": edirne_date,
        "sample_status": sample.sample_status,
        "test_item_code": trm_data.get("test_item_code") or sample.test_item_code,
        "received_quantity": trm_data.get("received_quantity") or sample.received_quantity,
        "lot_no": trm_data.get("lot_no") or sample.lot_no,
        "manufacture_date": trm_data.get("manufacture_date") or sample.manufacture_date,
        "expiry_date": trm_data.get("expiry_date") or sample.expiry_date,
        "storage_condition": trm_data.get("storage_condition") or sample.storage_condition,
        "extraction_polar": sample.extraction_polar if trm_data.get("extraction_polar") is None else trm_data.get("extraction_polar"),
        "extraction_polar_solvent": trm_data.get("extraction_polar_solvent") or sample.extraction_polar_solvent,
        "extraction_non_polar": sample.extraction_non_polar if trm_data.get("extraction_non_polar") is None else trm_data.get("extraction_non_polar"),
        "extraction_non_polar_solvent": trm_data.get("extraction_non_polar_solvent") or sample.extraction_non_polar_solvent,
        "sample_note": trm_data.get("sample_note") or sample.sample_note,
        "accepted_at": trm_data.get("accepted_at"),
        "accepted_by": trm_data.get("accepted_by"),
    }

    # Step 12 — Ethics Committee & Study Title
    eth = dict(lab.get("ethics") or {})
    s12_done = True if (not animal_applicable and not container_only) else bool(eth.get("done"))
    s12_locked = bool(
        cancelled
        or container_only
        or not animal_applicable
        or (enforced and not trm_done)
    )
    s12_lock_reason = (
        "Çalışma iptal edildi."
        if cancelled
        else (
            "Bu adım test bazında yürütülür; ilgili alt testi seçin."
            if container_only
            else (
                animal_skip_reason
                if not animal_applicable
                else ("Önce Adım 11 (TRM Teknik Kabul) tamamlanmalıdır." if s12_locked else None)
            )
        )
    )

    # Step 13 — Animal Order & 3+1 Docs (ONLY Emine + SYSADMIN)
    anim = copy.deepcopy(lab.get("animal") or {})
    s13_order_done = bool(anim.get("order_done"))
    s13_delivery_done = bool(anim.get("delivery_done"))
    s13_done = True if (not animal_applicable and not container_only) else s13_delivery_done
    s13_locked = bool(
        cancelled
        or container_only
        or not animal_applicable
        or (enforced and (not trm_done or not s12_done))
    )
    s13_lock_reason = (
        "Çalışma iptal edildi."
        if cancelled
        else (
            "Bu adım test bazında yürütülür; ilgili alt testi seçin."
            if container_only
            else (
                animal_skip_reason
                if not animal_applicable
                else ("Önce Adım 12 (Etik Kurul Onayı) tamamlanmalıdır." if s13_locked else None)
            )
        )
    )

    # Step 14 — Operational Planning (SD Draft -> Emine Approve) + Official Study Plan Signatures (CY + KG)
    schedule_review = (
        study.dossier_metadata.get("schedule_review")
        if (study is not None and isinstance(study.dossier_metadata, dict))
        else None
    )
    wf6 = (sample.workflow or {}).get("6") or {}
    wf6_ap = wf6.get("approvals") if isinstance(wf6.get("approvals"), dict) else {}
    s14_done = bool(
        study is not None
        and study.status in (StudyStatus.APPROVED, StudyStatus.IN_PROGRESS, StudyStatus.REPORTING, StudyStatus.COMPLETED)
    )
    s14_locked = bool(
        cancelled
        or container_only
        or (enforced and (not trm_done or (animal_applicable and not s12_done)))
    )
    s14_lock_reason = (
        "Çalışma iptal edildi."
        if cancelled
        else (
            "Bu adım test bazında yürütülür; ilgili alt testi seçin."
            if container_only
            else (
                "Önce Adım 11 (TRM Kabul) tamamlanmalıdır."
                if (enforced and not trm_done)
                else ("Önce Adım 12 (Etik Kurul Onayı) tamamlanmalıdır." if s14_locked else None)
            )
        )
    )
    can_sign_official_cy = bool(
        not cancelled
        and not container_only
        and not wf6_ap.get("CY")
        and _is_assigned_sd_or_admin(db, sample, study, user)
        and (has_role(user, "STUDY_DIRECTOR", "SYSADMIN") or has_capability(user, "report.sign_sd"))
    )
    can_sign_official_kg = bool(
        not cancelled
        and not container_only
        and not wf6_ap.get("KG")
        and (has_role(user, "QA", "SYSADMIN") or has_capability(user, "report.sign_qa"))
    )
    s14_data = {
        "study_id": study.id if study is not None else None,
        "study_code": study.display_study_code if study is not None else sample.display_study_code,
        "study_status": study.status.value if study is not None else None,
        "study_title": study.title if study is not None else eth.get("study_title"),
        "study_director_name": (
            study.study_director.full_name
            if (study is not None and getattr(study, "study_director", None))
            else sample.study_director_name
        ),
        "planned_start": sample.planned_start.isoformat() if sample.planned_start else None,
        "planned_end": sample.planned_end.isoformat() if sample.planned_end else None,
        "schedule_review": schedule_review,
        "official_plan_signatures": {
            "CY": wf6_ap.get("CY"),
            "KG": wf6_ap.get("KG"),
            "done": bool(wf6.get("done")),
        },
        "can_sign_official_cy": can_sign_official_cy,
        "can_sign_official_kg": can_sign_official_kg,
        "can_plan_draft": bool(not s14_locked and can_plan_draft and not sample.study_code_pending),
        "can_approve_schedule": bool(
            not s14_locked
            and can_lab_mgr_approve
            and study is not None
            and study.status == StudyStatus.DRAFT
        ),
    }

    # Step 15 — Draft Report Dispatch & Customer Approval (Koray)
    dr = dict(lab.get("draft_report") or {})
    if not enforced and not dr.get("sent"):
        wf9_leg = (sample.workflow or {}).get("9") or {}
        if sample.draft_report_date is not None:
            dr["sent"] = True
            dr["sent_date"] = sample.draft_report_date.isoformat()
            dr["sent_by"] = dr.get("sent_by") or wf9_leg.get("done_by") or "Mevcut Kayıt"
        elif wf9_leg.get("done"):
            dr["sent"] = True
            dr["sent_date"] = str(wf9_leg.get("done_at") or "")[:10] or None
            dr["sent_by"] = wf9_leg.get("done_by") or "Mevcut Kayıt"
    s15_sent = bool(dr.get("sent"))
    s15_cust_approved = bool(dr.get("customer_approved"))
    s15_done = s15_sent and s15_cust_approved
    s15_locked = bool(
        cancelled
        or container_only
        or (enforced and (not trm_done or not plan_ok or not pay_ok))
    )
    s15_lock_reason = (
        "Çalışma iptal edildi."
        if cancelled
        else (
            "Bu adım test bazında yürütülür; ilgili alt testi seçin."
            if container_only
            else (
                "Önce Adım 11 (TRM Teknik Kabul) tamamlanmalıdır."
                if (enforced and not trm_done)
                else (
                    plan_reason
                    if (enforced and not plan_ok)
                    else (pay_reason if (enforced and not pay_ok) else None)
                )
            )
        )
    )

    # Step 16 — Final Report Signatures (SD + TBY + QA) & Dispatch (Koray -> COMPLETED)
    fr = copy.deepcopy(lab.get("final_report") or {})
    sigs = dict(fr.get("signatures") or {"CY": None, "TBY": None, "KG": None})
    if not enforced:
        wf11_leg = (sample.workflow or {}).get("11") or {}
        wf11_ap = wf11_leg.get("approvals") if isinstance(wf11_leg.get("approvals"), dict) else {}
        for k in ("CY", "TBY", "KG"):
            if not sigs.get(k) and isinstance(wf11_ap.get(k), dict):
                sigs[k] = {
                    "by": wf11_ap[k].get("by"),
                    "by_username": wf11_ap[k].get("by_username"),
                    "at": wf11_ap[k].get("at"),
                }
        if not fr.get("sent") and (sample.final_report_date is not None or wf11_leg.get("done")):
            fr["sent"] = True
            fr["sent_date"] = (
                sample.final_report_date.isoformat()
                if sample.final_report_date is not None
                else (str(wf11_leg.get("done_at") or "")[:10] or None)
            )
            fr["sent_by"] = wf11_leg.get("done_by") or "Mevcut Kayıt"
    all_signed = all(bool(sigs.get(k)) for k in ("CY", "TBY", "KG"))
    s16_ready = bool(all_signed)
    s16_sent = bool(fr.get("sent"))
    s16_done = s16_sent
    s16_locked = bool(
        cancelled
        or container_only
        or (enforced and not s15_done)
    )
    s16_lock_reason = (
        "Çalışma iptal edildi."
        if cancelled
        else (
            "Bu adım test bazında yürütülür; ilgili alt testi seçin."
            if container_only
            else ("Önce Adım 15'te Taslak Rapor müşteri onayı (beyan belgesiyle) tamamlanmalıdır." if s16_locked else None)
        )
    )

    def _state_label(done: bool, locked: bool, not_app: bool = False) -> str:
        if not_app:
            return "not_applicable"
        if done:
            return "done"
        if locked:
            return "locked"
        return "active"

    steps: List[Dict[str, Any]] = [
        {
            "key": "11",
            **LAB_STEP_META["11"],
            "applicable": True,
            "not_applicable": False,
            "done": trm_done,
            "locked": s11_locked,
            "lock_reason": s11_lock_reason,
            "state": _state_label(trm_done, s11_locked),
            "can_act": bool(not s11_locked and can_trm),
            "data": s11_data,
        },
        {
            "key": "12",
            **LAB_STEP_META["12"],
            "applicable": animal_applicable,
            "not_applicable": not animal_applicable and not container_only,
            "not_applicable_reason": animal_skip_reason if not animal_applicable else None,
            "requires_test_selection": container_only,
            "done": s12_done,
            "locked": s12_locked,
            "lock_reason": s12_lock_reason,
            "state": _state_label(s12_done, s12_locked, not_app=(not animal_applicable and not container_only)),
            "can_act": bool(not s12_locked and animal_applicable and can_ethics),
            "data": {
                "study_title": eth.get("study_title") or (study.title if study is not None else None),
                "committee_ref": eth.get("committee_ref"),
                "file": _public_file_meta(eth.get("file")),
                "completed_at": eth.get("completed_at"),
                "completed_by": eth.get("completed_by"),
            },
        },
    ]

    if can_animal:
        anim_public = dict(anim)
        anim_files = anim.get("files") if isinstance(anim.get("files"), dict) else {}
        anim_public["files"] = {k: _public_file_meta(v) for k, v in anim_files.items()}
        anim_public["order_locked"] = bool(anim.get("delivery_done"))
        anim_public["delivery_locked"] = bool(anim.get("delivery_done"))
        steps.append(
            {
                "key": "13",
                **LAB_STEP_META["13"],
                "applicable": animal_applicable,
                "not_applicable": not animal_applicable and not container_only,
                "not_applicable_reason": animal_skip_reason if not animal_applicable else None,
                "requires_test_selection": container_only,
                "done": s13_done,
                "locked": s13_locked,
                "lock_reason": s13_lock_reason,
                "state": _state_label(s13_done, s13_locked, not_app=(not animal_applicable and not container_only)),
                "can_act": bool(not s13_locked and not s13_done and animal_applicable and can_animal),
                "data": anim_public,
            }
        )

    dr_public = dict(dr)
    dr_public["file"] = _public_file_meta(dr.get("file"))

    steps.extend(
        [
            {
                "key": "14",
                **LAB_STEP_META["14"],
                "applicable": True,
                "not_applicable": False,
                "requires_test_selection": container_only,
                "done": s14_done,
                "locked": s14_locked,
                "lock_reason": s14_lock_reason,
                "state": _state_label(s14_done, s14_locked),
                "can_act": bool(s14_data["can_plan_draft"] or s14_data["can_approve_schedule"]),
                "data": s14_data,
            },
            {
                "key": "15",
                **LAB_STEP_META["15"],
                "applicable": True,
                "not_applicable": False,
                "requires_test_selection": container_only,
                "done": s15_done,
                "locked": s15_locked,
                "lock_reason": s15_lock_reason,
                "state": _state_label(s15_done, s15_locked),
                "can_act": bool(not s15_locked and (can_draft_send or can_draft_cust_approve)),
                "can_send_draft": bool(not s15_locked and can_draft_send),
                "can_approve_customer": bool(not s15_locked and s15_sent and can_draft_cust_approve),
                "payment_completed": pay_ok,
                "payment_block_reason": None if pay_ok else pay_reason,
                "data": dr_public,
            },
            {
                "key": "16",
                **LAB_STEP_META["16"],
                "applicable": True,
                "not_applicable": False,
                "requires_test_selection": container_only,
                "done": s16_done,
                "locked": s16_locked,
                "lock_reason": s16_lock_reason,
                "state": _state_label(s16_done, s16_locked),
                "can_act": bool(
                    not s16_locked
                    and (can_sign_cy or can_sign_tby or can_sign_kg or (s16_ready and can_final_dispatch))
                ),
                "can_sign_cy": bool(not s16_locked and not s16_sent and can_sign_cy),
                "can_sign_tby": bool(not s16_locked and not s16_sent and can_sign_tby),
                "can_sign_kg": bool(not s16_locked and not s16_sent and can_sign_kg),
                "can_dispatch_final": bool(not s16_locked and s16_ready and can_final_dispatch),
                "data": {
                    "signatures": sigs,
                    "ready_for_dispatch": s16_ready,
                    "status": (
                        "DISPATCHED"
                        if s16_sent
                        else ("READY_FOR_DISPATCH" if s16_ready else "AWAITING_SIGNATURES")
                    ),
                    "sent": s16_sent,
                    "sent_date": fr.get("sent_date"),
                    "sent_by": fr.get("sent_by"),
                    "sent_at": fr.get("sent_at"),
                },
            },
        ]
    )

    pending_action_count = 0
    for st in steps:
        if st.get("not_applicable") or st.get("done") or st.get("locked"):
            continue
        k = st["key"]
        if k == "16":
            # Count if actor still has an unsigned slot they can sign, OR if ready_for_dispatch and Koray can send
            s_sigs = (st.get("data") or {}).get("signatures") or {}
            can_still_act = (
                (st.get("can_sign_cy") and not s_sigs.get("CY"))
                or (st.get("can_sign_tby") and not s_sigs.get("TBY"))
                or (st.get("can_sign_kg") and not s_sigs.get("KG"))
                or (st.get("can_dispatch_final") and not (st.get("data") or {}).get("sent"))
            )
            if can_still_act:
                pending_action_count += 1
        elif st.get("can_act"):
            pending_action_count += 1

    child_tests: List[Dict[str, Any]] = []
    if container_only:
        for ch in requested_tests.children_for(db, sample):
            ch_study = ss.find_study(db, ch.study_code)
            child_tests.append(
                {
                    "id": ch.id,
                    "display_study_code": ch.display_study_code,
                    "requested_test_label": (ch.confirmed_test or {}).get("display_label") or ch.requested_analysis,
                    "study_director_name": ch.study_director_name,
                    "stored_status": ch.stored_status,
                    "study_status": ch_study.status.value if ch_study else None,
                }
            )

    root_s05 = {}
    if root_ship is not None and isinstance(root_ship.data, dict):
        root_s05 = ((root_ship.data.get("rev01") or {}).get("steps") or {}).get("05") or {}
    tentative_summary = sales_ops._build_tentative_period_summary(root_s05)

    out: Dict[str, Any] = {
        "sample_id": sample.id,
        "root_sample_id": root.id,
        "is_container_only": container_only,
        "child_tests": child_tests,
        "rev02_enforced": enforced,
        "facility_today": facility_today().isoformat(),
        "cancelled": cancelled,
        "revision": int(lab.get("revision", 0) or 0),
        "completed_steps": sum(1 for s in steps if s["done"] or s.get("not_applicable")),
        "total_steps": len(steps),
        "pending_action_count": pending_action_count,
        "tentative_period_summary": tentative_summary,
        "payment_gate": {
            "completed": pay_ok,
            "reason": None if pay_ok else pay_reason,
        },
        "permissions": {
            "can_trm_accept": can_trm,
            "can_ethics_approval": can_ethics,
            "can_manage_animal_order": can_animal,
            "can_plan_draft": can_plan_draft,
            "can_lab_manager_approve": can_lab_mgr_approve,
            "can_draft_dispatch": can_draft_send,
            "can_draft_customer_approval": can_draft_cust_approve,
            "can_sign_final_cy": can_sign_cy,
            "can_sign_final_tby": can_sign_tby,
            "can_sign_final_kg": can_sign_kg,
            "can_final_dispatch": can_final_dispatch,
            "is_sysadmin": has_role(user, "SYSADMIN"),
        },
        "steps": steps,
    }
    if can_animal:
        out["animal"] = anim
    return out


def _lock_sample_row(db: Session, sample_id: int) -> SampleRecord:
    rows = db.query(SampleRecord).filter_by(id=sample_id)
    if db.get_bind().dialect.name == "sqlite":
        rows.update({SampleRecord.updated_at: SampleRecord.updated_at}, synchronize_session=False)
    sample = rows.with_for_update().populate_existing().one_or_none()
    if sample is None:
        raise HTTPException(404, "Numune / çalışma kaydı bulunamadı.")
    return sample


def execute_lab_step(
    db: Session,
    sample_id: int,
    user: User,
    perms: Dict[str, Any],
    step_key: str,
    payload: LabStepActionPayload,
) -> Dict[str, Any]:
    key = str(step_key).strip()
    if key not in ("11", "12", "13", "15", "16"):
        raise HTTPException(404, f"Geçersiz laboratuvar adımı: {step_key}")

    sample = _lock_sample_row(db, sample_id)
    root, root_ship = _root_sample_and_shipment(db, sample)
    enforced = sales_ops.is_rev02_enforced(sample, root_ship)

    if sales_ops.is_sample_cancelled_for_planning(db, sample):
        raise HTTPException(409, "İptal edilmiş çalışmada laboratuvar işlemi yapılamaz.")
    if key != "11" and requested_tests.is_container_only(db, sample):
        raise HTTPException(409, "Bu adım test bazında yürütülür; lütfen ilgili alt testi açın.")

    study = ss.find_study(db, sample.study_code)
    lab = _read_lab_state(sample, root_ship)
    _check_revision(lab, payload.revision)

    today = facility_today()
    now_iso = _now_iso()
    audit_action = f"LAB_OPS_STEP_{key}"
    old_vals: Dict[str, Any] = {}
    new_vals: Dict[str, Any] = {}
    audit_reason = ""

    if key == "11":
        if not (
            has_capability(user, "sample.trm_edit")
            or has_capability(user, "workflow.step_08_receiving")
            or has_role(user, *ss.SUPER_ROLES)
        ):
            raise HTTPException(403, "TRM Teknik Kabul işlemini yalnızca GLP Numune Kabul Sorumlusu (Koray) veya SYSADMIN yapabilir.")
        edirne_done, _ = _is_edirne_received(root, root_ship)
        if enforced and not edirne_done:
            raise HTTPException(409, "Önce Adım 09'da Edirne teslim kaydı tamamlanmalıdır.")

        trm = dict(lab.get("trm_acceptance") or {})
        old_vals = {
            "sample_status": sample.sample_status,
            "test_item_code": sample.test_item_code,
            "trm_done": bool(trm.get("done")),
        }
        str_fields = (
            "test_item_code",
            "received_quantity",
            "lot_no",
            "manufacture_date",
            "expiry_date",
            "storage_condition",
            "extraction_polar_solvent",
            "extraction_non_polar_solvent",
            "sample_note",
        )
        for fname in str_fields:
            val = getattr(payload, fname, None)
            if val is not None:
                clean = val.strip() or None
                trm[fname] = clean
                setattr(sample, fname, clean)
        for bname in ("extraction_polar", "extraction_non_polar"):
            bval = getattr(payload, bname, None)
            if bval is not None:
                trm[bname] = bool(bval)
                setattr(sample, bname, bool(bval))

        eff_tic = (trm.get("test_item_code") or sample.test_item_code or "").strip()
        if payload.complete:
            if not eff_tic:
                raise HTTPException(422, "TRM Teknik Kabul tamamlamak için Test Madde Kodu girilmelidir.")
            trm["test_item_code"] = eff_tic
            trm["done"] = True
            trm["accepted_at"] = now_iso
            trm["accepted_by"] = user.full_name
            trm["accepted_by_id"] = user.id
            sample.test_item_code = eff_tic
            sample.sample_status = "Kabul edildi"
            if (sample.stored_status or "").upper() in ("", "EXPECTED"):
                sample.stored_status = "PLANNED"
            wf_cur = copy.deepcopy(sample.workflow or {})
            wf_cur["4"] = {"done": True, "done_by": user.full_name, "done_at": now_iso, "source": "lab_rev02"}
            sample.workflow = wf_cur

        lab["trm_acceptance"] = trm
        lab["revision"] = int(lab.get("revision", 0)) + 1
        _write_lab_state(sample, lab)

        # Sync shared TRM acceptance across root & sibling children so physical acceptance applies cleanly to all tests of the same sample!
        targets = [root] + list(requested_tests.children_for(db, root))
        for tgt in targets:
            if tgt.id == sample.id:
                continue
            for shared_f in (
                "test_item_code",
                "received_quantity",
                "lot_no",
                "manufacture_date",
                "expiry_date",
                "storage_condition",
                "extraction_polar",
                "extraction_polar_solvent",
                "extraction_non_polar",
                "extraction_non_polar_solvent",
                "sample_note",
            ):
                if getattr(payload, shared_f, None) is not None or (payload.complete and shared_f == "test_item_code"):
                    setattr(tgt, shared_f, getattr(sample, shared_f))
            if payload.complete:
                tgt.sample_status = "Kabul edildi"
                if (tgt.stored_status or "").upper() in ("", "EXPECTED"):
                    tgt.stored_status = "PLANNED"
                t_lab = _read_lab_state(tgt, root_ship)
                t_lab["trm_acceptance"] = copy.deepcopy(trm)
                t_lab["revision"] = int(t_lab.get("revision", 0)) + 1
                t_wf = copy.deepcopy(tgt.workflow or {})
                t_wf["4"] = {"done": True, "done_by": user.full_name, "done_at": now_iso, "source": "lab_rev02"}
                t_wf["lab_rev02"] = t_lab
                tgt.workflow = t_wf

        audit_action = "LAB_OPS_STEP_11_TRM_ACCEPTANCE"
        new_vals = {"sample_status": sample.sample_status, "test_item_code": sample.test_item_code, "trm_done": bool(trm.get("done"))}
        audit_reason = f"{user.full_name}: Adım 11 TRM Teknik Kabul {'tamamlandı' if payload.complete else 'taslak kaydedildi'} (Kod: {sample.test_item_code or '—'})."

    elif key == "12":
        if not has_capability(user, "lab.ethics_approval") or not _is_assigned_sd_or_admin(db, sample, study, user):
            raise HTTPException(403, "Etik Kurul Onay adımını yalnızca bu çalışmaya atanmış Çalışma Yöneticisi (SD) veya SYSADMIN doldurabilir.")
        animal_ok, skip_reason = is_animal_applicable(sample, study)
        if not animal_ok:
            raise HTTPException(409, skip_reason or "Bu çalışma için Etik Kurul adımı uygulanmaz.")
        trm_done, _ = _is_trm_accepted(db, sample, root, root_ship)
        if enforced and not trm_done:
            raise HTTPException(409, "Önce Adım 11 (TRM Teknik Kabul) tamamlanmalıdır.")

        eth = dict(lab.get("ethics") or {})
        old_vals = {"study_title": eth.get("study_title"), "committee_ref": eth.get("committee_ref"), "done": bool(eth.get("done"))}
        if payload.study_title is not None:
            eth["study_title"] = payload.study_title.strip() or None
        if payload.committee_ref is not None:
            eth["committee_ref"] = payload.committee_ref.strip() or None
        if payload.complete:
            title_val = (eth.get("study_title") or "").strip()
            if len(title_val) < 5:
                raise HTTPException(422, "Çalışma adı en az 5 karakter olmalıdır.")
            if not eth.get("file"):
                raise HTTPException(422, "Etik Kurul adımını tamamlamak için ıslak imzalı Etik Kurul onay belgesi yüklenmelidir.")
            eth["done"] = True
            eth["completed_at"] = now_iso
            eth["completed_by"] = user.full_name
            eth["completed_by_id"] = user.id
            if study is not None:
                study.title = title_val
            wf_cur = copy.deepcopy(sample.workflow or {})
            wf_cur["2"] = {"done": True, "done_by": user.full_name, "done_at": now_iso, "source": "lab_rev02"}
            sample.workflow = wf_cur

        lab["ethics"] = eth
        lab["revision"] = int(lab.get("revision", 0)) + 1
        _write_lab_state(sample, lab)

        audit_action = "LAB_OPS_STEP_12_ETHICS"
        new_vals = {"study_title": eth.get("study_title"), "done": bool(eth.get("done"))}
        audit_reason = f"{user.full_name}: Adım 12 Çalışma Adı & Etik Kurul Onayı {'tamamlandı' if payload.complete else 'güncellendi'}."

    elif key == "13":
        if not has_capability(user, "lab.animal_order_manage"):
            raise HTTPException(403, "Hayvan siparişi ve teslim belgeleri yalnızca GLP Laboratuvar Müdürü (Emine) ve SYSADMIN yetkisindedir.")
        animal_ok, skip_reason = is_animal_applicable(sample, study)
        if not animal_ok:
            raise HTTPException(409, skip_reason or "Bu çalışma için Hayvan Siparişi adımı uygulanmaz.")
        trm_done, _ = _is_trm_accepted(db, sample, root, root_ship)
        if enforced and not trm_done:
            raise HTTPException(409, "Önce Adım 11 (TRM Teknik Kabul) tamamlanmalıdır.")
        if enforced and not (lab.get("ethics") or {}).get("done"):
            raise HTTPException(409, "Önce Adım 12 (Etik Kurul Onayı) tamamlanmalıdır.")

        anim = copy.deepcopy(lab.get("animal") or {})
        files_map = dict(anim.get("files") or {k: None for k in ANIMAL_FILE_KINDS})
        phase = payload.phase or "order"

        if phase == "order":
            if anim.get("delivery_done"):
                raise HTTPException(409, "Hayvan teslimatı tamamlandıktan sonra sipariş bilgileri değiştirilemez.")
            if payload.order_date is None:
                raise HTTPException(422, "Hayvan sipariş tarihi girilmelidir.")
            if payload.order_date > today:
                raise HTTPException(422, "Hayvan sipariş tarihi bugünden ileri olamaz.")
            est_days = payload.estimated_delivery_days
            exp_date = payload.expected_delivery_date
            if exp_date is None and est_days is not None:
                exp_date = payload.order_date + timedelta(days=int(est_days))
            elif exp_date is not None and est_days is None:
                est_days = max(0, (exp_date - payload.order_date).days)
            if exp_date is not None and exp_date < payload.order_date:
                raise HTTPException(422, "Tahmini teslim tarihi sipariş tarihinden önce olamaz.")

            old_vals = {"order_date": anim.get("order_date"), "expected_delivery_date": anim.get("expected_delivery_date")}
            anim.update(
                {
                    "order_done": True,
                    "order_date": payload.order_date.isoformat(),
                    "estimated_delivery_days": est_days,
                    "expected_delivery_date": exp_date.isoformat() if exp_date else None,
                    "order_by": user.full_name,
                    "order_by_id": user.id,
                    "order_at": now_iso,
                    "files": files_map,
                }
            )
            sample.animal_procurement_date = exp_date or payload.order_date
            sample.animal_consumable_status = "Hayvan siparişi verildi"
            wf_cur = copy.deepcopy(sample.workflow or {})
            wf_cur["3"] = {
                "animal_tracking": True,
                "status": "ORDERED",
                "order_date": anim["order_date"],
                "expected_delivery_date": anim["expected_delivery_date"],
                "done": False,
            }
            sample.workflow = wf_cur
            audit_action = "LAB_OPS_STEP_13_ANIMAL_ORDER"
            new_vals = {"animal_order_date": anim["order_date"], "expected_delivery_date": anim["expected_delivery_date"]}
            audit_reason = f"{user.full_name}: Adım 13A Hayvan siparişi kaydedildi ({anim['order_date']})."

        elif phase == "delivery":
            if anim.get("delivery_done"):
                raise HTTPException(409, "Hayvan teslimatı ve belgeleri zaten tamamlanmıştır.")
            if not anim.get("order_done"):
                raise HTTPException(409, "Teslimat kaydı öncesinde Adım 13A'da hayvan siparişi kaydedilmelidir.")
            if payload.received_date is None:
                raise HTTPException(422, "Hayvan teslim alınma tarihi girilmelidir.")
            if payload.received_date > today:
                raise HTTPException(422, "Hayvan teslim alınma tarihi bugünden ileri olamaz.")
            order_dt = ss.parse_date_any(anim.get("order_date"))
            if order_dt and payload.received_date < order_dt:
                raise HTTPException(422, "Teslim alınma tarihi sipariş tarihinden önce olamaz.")
            if payload.issue_status not in ("NO_ISSUE", "HAS_ISSUE"):
                raise HTTPException(422, "Hayvan teslim durumu seçilmelidir ('Hayvanlarda sorun yok' veya 'Hayvanlarda sorun var').")

            required_docs = ("animal_delivery_doc", "animal_suitability_doc", "animal_disinfection_doc")
            missing_docs = [k for k in required_docs if not files_map.get(k)]
            if missing_docs:
                raise HTTPException(
                    422,
                    "Teslimatı tamamlamak için 3 zorunlu belge yüklenmelidir: Hayvan Teslim Belgesi, Hayvan Uygunluk Belgesi ve Dezenfeksiyon Belgesi.",
                )
            if payload.issue_status == "HAS_ISSUE" and not files_map.get("animal_issue_report_doc"):
                raise HTTPException(
                    422,
                    "'Hayvanlarda sorun var' seçildiğinde 4. belge olarak Sorun / Hasar Tutanağı yüklenmesi zorunludur.",
                )

            old_vals = {"delivery_done": bool(anim.get("delivery_done")), "issue_status": anim.get("issue_status")}
            anim.update(
                {
                    "delivery_done": True,
                    "received_date": payload.received_date.isoformat(),
                    "issue_status": payload.issue_status,
                    "issue_note": (payload.issue_note or "").strip() or None,
                    "delivery_by": user.full_name,
                    "delivery_by_id": user.id,
                    "delivery_at": now_iso,
                    "files": files_map,
                }
            )
            sample.animal_procurement_date = payload.received_date
            sample.animal_consumable_status = (
                "Hayvanlar teslim alındı (Sorunlu — Tutanaklı)"
                if payload.issue_status == "HAS_ISSUE"
                else "Hayvanlar teslim alındı (Sorunsuz)"
            )
            wf_cur = copy.deepcopy(sample.workflow or {})
            wf3 = dict(wf_cur.get("3") or {})
            wf3.update(
                {
                    "animal_tracking": True,
                    "status": "RECEIVED",
                    "received_date": anim["received_date"],
                    "issue_status": payload.issue_status,
                    "done": True,
                    "done_by": user.full_name,
                    "done_at": now_iso,
                }
            )
            wf_cur["3"] = wf3
            sample.workflow = wf_cur
            audit_action = "LAB_OPS_STEP_13_ANIMAL_DELIVERY"
            new_vals = {
                "received_date": anim["received_date"],
                "issue_status": payload.issue_status,
                "issue_note": anim["issue_note"],
            }
            audit_reason = f"{user.full_name}: Adım 13B Hayvan teslimatı ve belgeleri tamamlandı ({payload.issue_status})."
        else:
            raise HTTPException(422, "Adım 13 için phase 'order' veya 'delivery' olmalıdır.")

        lab["animal"] = anim
        lab["revision"] = int(lab.get("revision", 0)) + 1
        _write_lab_state(sample, lab)

    elif key == "15":
        trm_done, _ = _is_trm_accepted(db, sample, root, root_ship)
        if enforced and not trm_done:
            raise HTTPException(409, "Önce Adım 11 (TRM Teknik Kabul) tamamlanmalıdır.")
        plan_ok, plan_reason = _resolve_plan_gate_for_step15(sample, study)
        if enforced and not plan_ok:
            raise HTTPException(409, plan_reason)
        pay_ok, pay_reason = sales_ops.is_root_payment_completed(db, sample)
        if enforced and not pay_ok:
            raise HTTPException(409, pay_reason)

        dr = dict(lab.get("draft_report") or {})
        phase = payload.phase or "send"

        if phase == "send":
            if not has_capability(user, "report.koray_draft_dispatch"):
                raise HTTPException(403, "Taslak Rapor gönderim kaydını yalnızca GLP Numune Kabul Sorumlusu (Koray) veya SYSADMIN yapabilir.")
            sent_dt = payload.sent_date or today
            if sent_dt > today:
                raise HTTPException(422, "Taslak rapor gönderim tarihi bugünden ileri olamaz.")
            old_vals = {"draft_sent": bool(dr.get("sent")), "sent_date": dr.get("sent_date")}
            dr.update(
                {
                    "sent": True,
                    "sent_date": sent_dt.isoformat(),
                    "sent_by": user.full_name,
                    "sent_by_id": user.id,
                    "sent_at": now_iso,
                }
            )
            sample.draft_report_date = sent_dt
            wf_cur = copy.deepcopy(sample.workflow or {})
            rd = dict(wf_cur.get("_report_delivery") or {})
            rd["draft_delivered_date"] = sent_dt.isoformat()
            rd["draft_delivery_source"] = "lab_ops_koray"
            wf_cur["_report_delivery"] = rd
            wf_cur["9"] = {"done": True, "done_by": user.full_name, "done_at": now_iso, "source": "lab_ops_koray"}
            sample.workflow = wf_cur
            audit_action = "LAB_OPS_STEP_15_DRAFT_SENT"
            new_vals = {"draft_sent": True, "sent_date": sent_dt.isoformat()}
            audit_reason = f"{user.full_name}: Adım 15A Taslak Rapor gönderildi olarak işaretlendi ({sent_dt.isoformat()})."

        elif phase == "customer_approve":
            if not has_capability(user, "report.koray_draft_customer_approval"):
                raise HTTPException(403, "Taslak Rapor müşteri onayını yalnızca GLP Numune Kabul Sorumlusu (Koray) veya SYSADMIN kaydedebilir.")
            if not dr.get("sent"):
                raise HTTPException(409, "Müşteri onayı kaydetmeden önce Adım 15A'da Taslak Rapor gönderildi işaretlenmelidir.")
            if not dr.get("file"):
                raise HTTPException(422, "Taslak Rapor müşteri onayını kaydetmek için onay maili / beyan görseli yüklenmesi zorunludur.")
            app_dt = payload.approved_date or today
            if app_dt > today:
                raise HTTPException(422, "Müşteri onay tarihi bugünden ileri olamaz.")
            sent_dt = ss.parse_date_any(dr.get("sent_date"))
            if sent_dt and app_dt < sent_dt:
                raise HTTPException(422, "Müşteri onay tarihi taslak rapor gönderim tarihinden önce olamaz.")

            old_vals = {"customer_approved": bool(dr.get("customer_approved"))}
            approver_name = (payload.customer_approver_name or "").strip() or (sample.sponsor_name or "Müşteri Onayı")
            approval_ref = (payload.customer_approval_ref or "").strip() or ((dr.get("file") or {}).get("filename"))

            # Optional background sync to RawDraftApproval when digital raw verification is ready (NEVER blocks!)
            synced_raw = False
            if study is not None:
                try:
                    from app.models.raw_data_verification import RawDraftApproval
                    from app.services import raw_data_verification as raw_svc

                    with db.begin_nested():
                        existing_raw = (
                            db.query(RawDraftApproval)
                            .filter(RawDraftApproval.study_id == study.id, RawDraftApproval.customer_approved == True)  # noqa: E712
                            .first()
                        )
                        if existing_raw is None:
                            summary = raw_svc.get_verification_summary(db, study)
                            if summary.get("internal_verification_ready"):
                                max_ver = (
                                    db.query(func.max(RawDraftApproval.draft_version))
                                    .filter(RawDraftApproval.study_id == study.id)
                                    .scalar()
                                    or 0
                                )
                                db.add(
                                    RawDraftApproval(
                                        study_id=study.id,
                                        draft_version=int(max_ver) + 1,
                                        customer_approved=True,
                                        customer_approver_name=approver_name,
                                        customer_approval_ref=approval_ref,
                                        customer_approved_at=datetime.now(timezone.utc),
                                        recorded_by_id=user.id,
                                    )
                                )
                                db.flush()
                                synced_raw = True
                except Exception:
                    synced_raw = False

            dr.update(
                {
                    "customer_approved": True,
                    "customer_approved_date": app_dt.isoformat(),
                    "customer_approver_name": approver_name,
                    "customer_approval_ref": approval_ref,
                    "customer_approved_by": user.full_name,
                    "customer_approved_by_id": user.id,
                    "customer_approved_at": now_iso,
                    "synced_raw_draft_approval": synced_raw,
                }
            )
            wf_cur = copy.deepcopy(sample.workflow or {})
            wf_cur["_customer_approval"] = {
                "approved": True,
                "approved_at": app_dt.isoformat(),
                "approver_name": approver_name,
                "approval_ref": approval_ref,
                "source": "lab_ops_koray",
                "recorded_by": user.full_name,
                "recorded_at": now_iso,
            }
            sample.workflow = wf_cur
            audit_action = "LAB_OPS_STEP_15_DRAFT_APPROVED"
            new_vals = {
                "customer_approved": True,
                "customer_approved_date": app_dt.isoformat(),
                "customer_approver_name": approver_name,
                "synced_raw_draft_approval": synced_raw,
            }
            audit_reason = f"{user.full_name}: Adım 15B Taslak Rapor müşteri onayı beyan belgesiyle kaydedildi."
        else:
            raise HTTPException(422, "Adım 15 için phase 'send' veya 'customer_approve' olmalıdır.")

        lab["draft_report"] = dr
        lab["revision"] = int(lab.get("revision", 0)) + 1
        _write_lab_state(sample, lab)

    elif key == "16":
        if enforced and not (
            (lab.get("draft_report") or {}).get("sent")
            and (lab.get("draft_report") or {}).get("customer_approved")
        ):
            raise HTTPException(409, "Final rapor onayı ve gönderimi için önce Adım 15'te Taslak Rapor müşteri onayı tamamlanmalıdır.")

        fr = copy.deepcopy(lab.get("final_report") or {})
        sigs = dict(fr.get("signatures") or {"CY": None, "TBY": None, "KG": None})
        phase = payload.phase or "sign"

        if phase in ("sign", "revoke"):
            if fr.get("sent"):
                raise HTTPException(409, "Final rapor gönderildikten sonra onay imzaları değiştirilemez.")
            slot = (payload.approver or "").upper()
            if slot not in ("CY", "TBY", "KG"):
                raise HTTPException(422, "Onay rolü belirtilmelidir: CY (SD), TBY veya KG (QA).")
            if slot == "CY":
                if not (has_capability(user, "glp.sd_sign") and _is_assigned_sd_or_admin(db, sample, study, user)):
                    raise HTTPException(403, "SD (ÇY) final rapor onayını yalnızca çalışmaya atanmış Çalışma Yöneticisi veya SYSADMIN verebilir.")
            elif slot == "TBY":
                if not has_capability(user, "report.tby_final_sign"):
                    raise HTTPException(403, "TBY final rapor onayını yalnızca Test Birim Yöneticisi veya SYSADMIN verebilir.")
            elif slot == "KG":
                if not has_capability(user, "glp.qa_sign") or (
                    not has_role(user, *ss.SUPER_ROLES) and study is not None and study.qa_officer_id not in (None, user.id)
                ):
                    raise HTTPException(403, "QA (KG) final rapor onayını yalnızca Kalite Güvence veya SYSADMIN verebilir.")

            old_vals = {"slot": slot, "prev": sigs.get(slot)}
            if phase == "sign":
                # Distinct actor check across CY, TBY, KG
                for other_slot, other_sig in sigs.items():
                    if other_slot != slot and isinstance(other_sig, dict) and other_sig.get("actor_id") == user.id:
                        raise HTTPException(
                            409,
                            "GLP görevler ayrılığı gereği SD, TBY ve QA final rapor onayları ayrı yetkili kişiler tarafından verilmelidir.",
                        )
                sigs[slot] = {
                    "actor_id": user.id,
                    "by": user.full_name,
                    "by_username": user.username,
                    "at": now_iso,
                    "date": today.isoformat(),
                }
                audit_action = "LAB_OPS_STEP_16_FINAL_SIGN"
                audit_reason = f"{user.full_name}: Adım 16A Final Rapor '{slot}' onayını verdi."
            else:
                prev = sigs.get(slot)
                if prev and prev.get("actor_id") not in (None, user.id) and not has_role(user, *ss.SUPER_ROLES):
                    raise HTTPException(403, "Onayı yalnızca imzalayan kişi veya SYSADMIN geri alabilir.")
                sigs[slot] = None
                audit_action = "LAB_OPS_STEP_16_FINAL_REVOKE"
                audit_reason = f"{user.full_name}: Adım 16A Final Rapor '{slot}' onayını geri aldı."

            fr["signatures"] = sigs
            fr["ready_for_dispatch"] = all(bool(sigs.get(k)) for k in ("CY", "TBY", "KG"))
            # Mirror signatures into legacy workflow["11"] WITHOUT setting done=True until Koray dispatches in 16B!
            wf_cur = copy.deepcopy(sample.workflow or {})
            wf_cur["11"] = {
                "approvals": {
                    k: {"by": v["by"], "by_username": v["by_username"], "at": v["at"]}
                    for k, v in sigs.items()
                    if isinstance(v, dict)
                },
                "done": False,
                "ready_for_dispatch": fr["ready_for_dispatch"],
            }
            sample.workflow = wf_cur
            new_vals = {"slot": slot, "signed": sigs.get(slot) is not None, "ready_for_dispatch": fr["ready_for_dispatch"]}

        elif phase == "dispatch":
            if not has_capability(user, "report.koray_final_dispatch"):
                raise HTTPException(403, "Final Rapor gönderimini yalnızca GLP Numune Kabul Sorumlusu (Koray) veya SYSADMIN tamamlayabilir.")
            if not all(bool(sigs.get(k)) for k in ("CY", "TBY", "KG")):
                raise HTTPException(409, "Final raporu göndermek için SD, TBY ve QA onaylarının tamamı verilmelidir.")
            sent_dt = payload.sent_date or today
            if sent_dt > today:
                raise HTTPException(422, "Final rapor gönderim tarihi bugünden ileri olamaz.")

            old_vals = {
                "stored_status": sample.stored_status,
                "study_status": study.status.value if study is not None else None,
            }
            fr["ready_for_dispatch"] = True
            fr["sent"] = True
            fr["sent_date"] = sent_dt.isoformat()
            fr["sent_by"] = user.full_name
            fr["sent_by_id"] = user.id
            fr["sent_at"] = now_iso

            sample.final_report_date = sent_dt
            sample.stored_status = "COMPLETED"
            wf_cur = copy.deepcopy(sample.workflow or {})
            wf_cur.pop("_manual_status_override", None)
            rd = dict(wf_cur.get("_report_delivery") or {})
            rd["final_sent_date"] = sent_dt.isoformat()
            rd["final_delivery_source"] = "lab_ops_koray"
            wf_cur["_report_delivery"] = rd
            wf11 = dict(wf_cur.get("11") or {})
            wf11["done"] = True
            wf11["done_by"] = user.full_name
            wf11["done_at"] = now_iso
            wf_cur["11"] = wf11
            sample.workflow = wf_cur

            if study is not None:
                study.status = StudyStatus.COMPLETED

            audit_action = "LAB_OPS_STEP_16_FINAL_SENT"
            new_vals = {
                "sent_date": sent_dt.isoformat(),
                "stored_status": "COMPLETED",
                "study_status": StudyStatus.COMPLETED.value if study is not None else None,
            }
            audit_reason = f"{user.full_name}: Adım 16B Final Rapor gönderildi ve çalışma 'Tamamlandı' (COMPLETED) olarak kapatıldı."
        else:
            raise HTTPException(422, "Adım 16 için phase 'sign', 'revoke' veya 'dispatch' olmalıdır.")

        lab["final_report"] = fr
        lab["revision"] = int(lab.get("revision", 0)) + 1
        _write_lab_state(sample, lab)

    record_audit_event(
        db,
        user=user,
        entity_name="sample_lab_ops_rev02",
        entity_id=sample.id,
        action=audit_action,
        study_code=sample.official_study_code or sample.study_code,
        request_code=sample.intake_request_code,
        category="WORKFLOW",
        module="LAB_OPS",
        old_values=old_vals or None,
        new_values=new_vals or None,
        reason=audit_reason,
    )
    db.commit()
    db.refresh(sample)
    return get_lab_ops_state(db, sample, user, perms)


def upload_lab_file(
    db: Session,
    sample_id: int,
    user: User,
    perms: Dict[str, Any],
    step_key: str,
    kind: str,
    revision: int,
    filename: str,
    content: bytes,
) -> Dict[str, Any]:
    spec = LAB_FILE_SPECS.get(kind)
    if spec is None or spec[0] != str(step_key).strip():
        raise HTTPException(400, f"Geçersiz belge türü veya adım eşleşmesi: {step_key}/{kind}")
    expected_step, req_cap = spec
    if not has_capability(user, req_cap):
        raise HTTPException(403, "Bu belgeyi yükleme yetkiniz bulunmamaktadır.")

    sample = _lock_sample_row(db, sample_id)
    root, root_ship = _root_sample_and_shipment(db, sample)
    enforced = sales_ops.is_rev02_enforced(sample, root_ship)
    if sales_ops.is_sample_cancelled_for_planning(db, sample):
        raise HTTPException(409, "İptal edilmiş çalışmaya belge yüklenemez.")
    if requested_tests.is_container_only(db, sample):
        raise HTTPException(409, "Bu belge test bazında yüklenir; lütfen ilgili alt testi açın.")

    study = ss.find_study(db, sample.study_code)
    lab = _read_lab_state(sample, root_ship)
    _check_revision(lab, revision)

    if expected_step == "12":
        if not _is_assigned_sd_or_admin(db, sample, study, user):
            raise HTTPException(403, "Etik Kurul belgesini yalnızca atanmış Çalışma Yöneticisi veya SYSADMIN yükleyebilir.")
        animal_ok, skip_reason = is_animal_applicable(sample, study)
        if not animal_ok:
            raise HTTPException(409, skip_reason or "Bu çalışma için Etik Kurul belgesi uygulanmaz.")
        if (lab.get("ethics") or {}).get("done"):
            raise HTTPException(409, "Adım 12 (Etik Kurul Onayı) tamamlandıktan sonra belge değiştirilemez.")
        trm_done, _ = _is_trm_accepted(db, sample, root, root_ship)
        if enforced and not trm_done:
            raise HTTPException(409, "Önce Adım 11 (TRM Teknik Kabul) tamamlanmalıdır.")
    elif expected_step == "13":
        animal_ok, skip_reason = is_animal_applicable(sample, study)
        if not animal_ok:
            raise HTTPException(409, skip_reason or "Bu çalışma için Hayvan belgeleri uygulanmaz.")
        if (lab.get("animal") or {}).get("delivery_done"):
            raise HTTPException(409, "Adım 13B (Hayvan Teslimatı) tamamlandıktan sonra hayvan belgeleri değiştirilemez.")
        if not (lab.get("animal") or {}).get("order_done"):
            raise HTTPException(409, "Belge yüklemeden önce Adım 13A'da hayvan siparişi kaydedilmelidir.")
    elif expected_step == "15":
        if (lab.get("draft_report") or {}).get("customer_approved"):
            raise HTTPException(409, "Müşteri taslak rapor onayı tamamlandıktan sonra onay belgesi değiştirilemez.")
        if not (lab.get("draft_report") or {}).get("sent"):
            raise HTTPException(409, "Müşteri onay beyanını yüklemeden önce Adım 15A'da Taslak Rapor gönderildi işaretlenmelidir.")

    safe_name, safe_ext = validate_and_sanitize_upload(
        raw_filename=filename or "belge.pdf",
        content=content,
        allowed_extensions=ALLOWED_LAB_FILE_EXTENSIONS,
        max_mb=settings.MAX_UPLOAD_MB,
    )
    content, safe_name, safe_ext = optimize_uploaded_image(content, safe_name, safe_ext)
    stored_name = f"{kind}_{uuid4().hex}.{safe_ext}"
    dest = _upload_dir(sample.id) / stored_name
    dest.write_bytes(content)

    prev_stored_name: Optional[str] = None
    try:
        meta = {
            "kind": kind,
            "filename": safe_name,
            "stored_name": stored_name,
            "size_bytes": len(content),
            "uploaded_at": _now_iso(),
            "uploaded_by": user.full_name,
            "uploaded_by_id": user.id,
        }
        if expected_step == "12":
            prev_stored_name = str(((lab.get("ethics") or {}).get("file") or {}).get("stored_name") or "").strip() or None
            lab.setdefault("ethics", {})["file"] = meta
            action_name = "LAB_OPS_STEP_12_ETHICS_FILE"
        elif expected_step == "13":
            prev_stored_name = str((((lab.get("animal") or {}).get("files") or {}).get(kind) or {}).get("stored_name") or "").strip() or None
            lab.setdefault("animal", {}).setdefault("files", {})[kind] = meta
            action_name = "LAB_OPS_STEP_13_ANIMAL_FILE"
        else:
            prev_stored_name = str(((lab.get("draft_report") or {}).get("file") or {}).get("stored_name") or "").strip() or None
            lab.setdefault("draft_report", {})["file"] = meta
            action_name = "LAB_OPS_STEP_15_DRAFT_APPROVAL_FILE"

        lab["revision"] = int(lab.get("revision", 0)) + 1
        _write_lab_state(sample, lab)

        record_audit_event(
            db,
            user=user,
            entity_name="sample_lab_ops_rev02",
            entity_id=sample.id,
            action=action_name,
            study_code=sample.official_study_code or sample.study_code,
            request_code=sample.intake_request_code,
            category="WORKFLOW",
            module="LAB_OPS",
            new_values={"kind": kind, "filename": safe_name},
            reason=f"{user.full_name}: Adım {expected_step} belgesi yüklendi ({safe_name}).",
        )
        db.commit()
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    if prev_stored_name and prev_stored_name != stored_name and not is_stored_file_referenced(db, prev_stored_name):
        safe_unlink_upload(_upload_dir(sample.id), prev_stored_name)
    db.refresh(sample)
    return get_lab_ops_state(db, sample, user, perms)


def delete_lab_file(
    db: Session,
    sample_id: int,
    user: User,
    perms: Dict[str, Any],
    step_key: str,
    kind: str,
    revision: int,
) -> Dict[str, Any]:
    spec = LAB_FILE_SPECS.get(kind)
    if spec is None or spec[0] != str(step_key).strip():
        raise HTTPException(400, f"Geçersiz belge türü veya adım eşleşmesi: {step_key}/{kind}")
    expected_step, req_cap = spec
    is_sysadmin = has_role(user, "SYSADMIN")

    sample = _lock_sample_row(db, sample_id)
    root, root_ship = _root_sample_and_shipment(db, sample)
    if sales_ops.is_sample_cancelled_for_planning(db, sample) and not is_sysadmin:
        raise HTTPException(403, "İptal edilmiş çalışmadan belgeyi yalnızca Sistem Yöneticisi (SYSADMIN) silebilir.")
    if requested_tests.is_container_only(db, sample):
        raise HTTPException(409, "Bu belge test bazında yönetilir; lütfen ilgili alt testi açın.")

    study = ss.find_study(db, sample.study_code)
    lab = _read_lab_state(sample, root_ship)
    _check_revision(lab, revision)

    if expected_step == "12":
        step_done = bool((lab.get("ethics") or {}).get("done"))
    elif expected_step == "13":
        step_done = bool((lab.get("animal") or {}).get("delivery_done"))
    else:
        step_done = bool((lab.get("draft_report") or {}).get("customer_approved"))

    if step_done:
        if not is_sysadmin:
            raise HTTPException(
                403,
                "Tamamlanmış adımdaki belgeyi yalnızca Sistem Yöneticisi (SYSADMIN) silebilir.",
            )
    else:
        if not is_sysadmin:
            if not has_capability(user, req_cap):
                raise HTTPException(403, "Bu belgeyi silme yetkiniz bulunmamaktadır.")
            if expected_step == "12" and not _is_assigned_sd_or_admin(db, sample, study, user):
                raise HTTPException(403, "Etik Kurul belgesini yalnızca atanmış Çalışma Yöneticisi veya SYSADMIN silebilir.")

    removed_meta: Optional[Dict[str, Any]] = None
    wf_cur = copy.deepcopy(sample.workflow or {})
    wf_changed = False
    if expected_step == "12":
        eth = lab.setdefault("ethics", {})
        removed_meta = eth.pop("file", None)
        if not isinstance(removed_meta, dict) or not removed_meta.get("stored_name"):
            raise HTTPException(404, "Silinecek Etik Kurul belgesi bulunamadı.")
        if step_done:
            eth["done"] = False
            eth.pop("completed_at", None)
            eth.pop("completed_by", None)
            eth.pop("completed_by_id", None)
            if isinstance(wf_cur.get("2"), dict):
                wf_cur["2"] = {**wf_cur["2"], "done": False}
                wf_changed = True
        action_name = "LAB_OPS_DELETE_STEP_12_ETHICS_FILE"
    elif expected_step == "13":
        anim = lab.setdefault("animal", {})
        anim_files = anim.setdefault("files", {})
        removed_meta = anim_files.pop(kind, None)
        if not isinstance(removed_meta, dict) or not removed_meta.get("stored_name"):
            raise HTTPException(404, "Silinecek hayvan belgesi bulunamadı.")
        required_for_delivery = (kind != "animal_issue_report_doc") or (anim.get("issue_status") == "HAS_ISSUE")
        if step_done and required_for_delivery:
            anim["delivery_done"] = False
            anim.pop("delivery_completed_at", None)
            anim.pop("delivery_completed_by", None)
            anim.pop("delivery_at", None)
            anim.pop("delivery_by", None)
            anim.pop("delivery_by_id", None)
            sample.animal_procurement_date = ss.parse_date_any(
                anim.get("expected_delivery_date") or anim.get("order_date")
            )
            sample.animal_consumable_status = "Hayvan siparişi verildi"
            if isinstance(wf_cur.get("3"), dict):
                wf3 = dict(wf_cur["3"])
                wf3["status"] = "ORDERED"
                wf3["done"] = False
                wf3.pop("received_date", None)
                wf3.pop("done_by", None)
                wf3.pop("done_at", None)
                wf_cur["3"] = wf3
                wf_changed = True
        action_name = f"LAB_OPS_DELETE_STEP_13_{kind.upper()}"
    else:
        if (lab.get("final_report") or {}).get("sent"):
            raise HTTPException(
                409,
                "Final rapor gönderilmiş bir çalışmada Taslak Rapor Müşteri Onayı belgesi silinemez.",
            )
        dr = lab.setdefault("draft_report", {})
        removed_meta = dr.pop("file", None)
        if not isinstance(removed_meta, dict) or not removed_meta.get("stored_name"):
            raise HTTPException(404, "Silinecek müşteri taslak onay belgesi bulunamadı.")
        if step_done:
            was_synced_raw = bool(dr.get("synced_raw_draft_approval"))
            dr["customer_approved"] = False
            for k_pop in (
                "customer_approved_at",
                "customer_approved_by",
                "customer_approved_by_id",
                "customer_approved_date",
                "customer_approver_name",
                "customer_approval_ref",
                "synced_raw_draft_approval",
            ):
                dr.pop(k_pop, None)
            if "_customer_approval" in wf_cur:
                wf_cur.pop("_customer_approval", None)
                wf_changed = True
            if study is not None and was_synced_raw:
                from app.models.raw_data_verification import RawDraftApproval

                for raw_app in (
                    db.query(RawDraftApproval)
                    .filter(RawDraftApproval.study_id == study.id, RawDraftApproval.customer_approved == True)  # noqa: E712
                    .all()
                ):
                    raw_app.customer_approved = False
                    raw_app.customer_approved_at = None
        action_name = "LAB_OPS_DELETE_STEP_15_DRAFT_APPROVAL_FILE"

    removed_filename = str(removed_meta.get("filename") or kind)
    removed_stored = str(removed_meta.get("stored_name") or "").strip() or None
    if wf_changed:
        sample.workflow = wf_cur
    lab["revision"] = int(lab.get("revision", 0)) + 1
    _write_lab_state(sample, lab)

    record_audit_event(
        db,
        user=user,
        entity_name="sample_lab_ops_rev02",
        entity_id=sample.id,
        action=action_name,
        study_code=sample.official_study_code or sample.study_code,
        request_code=sample.intake_request_code,
        category="DELETE",
        module="LAB_OPS",
        old_values={"kind": kind, "filename": removed_filename},
        reason=f"{user.full_name}: Adım {expected_step} belgesi silindi ({removed_filename}).",
    )
    db.commit()
    if removed_stored and not is_stored_file_referenced(db, removed_stored):
        safe_unlink_upload(_upload_dir(sample.id), removed_stored)
    db.refresh(sample)
    return get_lab_ops_state(db, sample, user, perms)


def get_lab_file(
    db: Session,
    sample: SampleRecord,
    user: User,
    kind: str,
) -> Tuple[Path, str, str]:
    if kind not in LAB_FILE_SPECS:
        raise HTTPException(404, "Geçersiz laboratuvar belge türü.")
    # Strict defense-in-depth RBAC check (blocks animal_* for non-Emine/non-SYSADMIN with 403!)
    redaction.assert_file_download_allowed(user, kind=kind)
    if kind in ANIMAL_FILE_KINDS and not has_capability(user, "lab.animal_order_manage"):
        raise HTTPException(403, "Hayvan teslim belgelerini yalnızca GLP Laboratuvar Müdürü (Emine) ve SYSADMIN görüntüleyebilir.")

    _, root_ship = _root_sample_and_shipment(db, sample)
    lab = _read_lab_state(sample, root_ship)
    if kind == "ethics_approval_doc":
        meta = (lab.get("ethics") or {}).get("file")
    elif kind in ANIMAL_FILE_KINDS:
        meta = ((lab.get("animal") or {}).get("files") or {}).get(kind)
    else:
        meta = (lab.get("draft_report") or {}).get("file")

    if not isinstance(meta, dict) or not meta.get("stored_name"):
        raise HTTPException(404, "İstenen laboratuvar belgesi bulunamadı.")

    base_dir = _upload_dir(sample.id).resolve()
    path = (base_dir / str(meta["stored_name"])).resolve()
    if path.parent != base_dir or not path.is_file():
        raise HTTPException(404, "Belge dosyası diskte bulunamadı.")
    media = MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return path, str(meta.get("filename") or path.name), media
