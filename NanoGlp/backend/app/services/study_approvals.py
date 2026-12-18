"""Traceable approval workflow service separating Plan Approval, Report Approval, and Customer Dispatch.

Key domain guarantees:
- Every approval step is bound to (study_id, workflow_stage, document_type, document_version, role_code, approver, approved_at).
- Cytotoxicity Study Plan approvals expose ÇY (STUDY_DIRECTOR), QA, Yönetim (MANAGEMENT), and Sponsor (SPONSOR).
- Step ordering is explicitly NOT rigidly enforced until confirmed (`sequence_enforced=False`, `sequence_confirmation_pending=True`).
- Sponsor approval does NOT fabricate an unauthorized external Sponsor RBAC role; internal authorized staff record external
  Sponsor evidence with mandatory `approver_name` + `external_reference` (`is_external_recorded=True`, `sponsor_rbac_confirmation_pending=True`).
- `QA` and `PLANNING_COORDINATOR` (which have `is_read_only=True` in RolePermission) can act on their own steps cleanly;
  API computes per-step `can_act` + `can_act_reason` so frontend never relies on global `!isReadOnly`.
- Plan Approval, Report Approval, and Customer Dispatch remain strictly separate events.
- Irritation (`ISO_10993_23_IC`) keeps its existing Sample Tracking Step 6/11 + operational approval + RawDraftApproval flow untouched,
  and this service exposes a clean read-only mirror for IC studies.
"""

from __future__ import annotations

from datetime import datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.raw_data_verification import RawDraftApproval, RawReportApproval
from app.models.sample import SampleRecord
from app.models.study import Study, StudyStatus
from app.models.study_approval import StudyApprovalStep
from app.models.user import User, user_role_codes
from app.services.protocol_registry import (
    INTRACUTANEOUS_CODE,
    build_readiness_payload,
    resolve_protocol,
)

STAGE_PLAN = "PLAN_APPROVAL"
STAGE_REPORT = "REPORT_APPROVAL"
STAGE_DISPATCH = "CUSTOMER_DISPATCH"

VALID_STAGES = (STAGE_PLAN, STAGE_REPORT, STAGE_DISPATCH)
VALID_ACTIONS = ("APPROVE", "REJECT", "REVOKE")

CYTO_STAGE_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    STAGE_PLAN: {
        "title": "Çalışma Planı Onayları (Study Plan)",
        "default_document_type": "STUDY_PLAN",
        "roles": (
            ("STUDY_DIRECTOR", "Çalışma Yöneticisi (ÇY / SD)", 1),
            ("QA", "Kalite Güvence (QA)", 2),
            ("MANAGEMENT", "Yönetim (TFM / TBY)", 3),
            ("SPONSOR", "Sponsor (Harici Teyit — Yetki Modeli Teyit Bekliyor)", 4),
        ),
    },
    STAGE_REPORT: {
        "title": "Taslak Rapor İç Onayları",
        "default_document_type": "DRAFT_REPORT",
        "roles": (
            ("STUDY_DIRECTOR", "Çalışma Yöneticisi (ÇY / SD)", 1),
            ("QA", "Kalite Güvence (QA)", 2),
            ("MANAGEMENT", "Yönetim (TFM / TBY)", 3),
        ),
    },
    STAGE_DISPATCH: {
        "title": "Müşteriye Gönderim Kayıtları",
        "default_document_type": "DRAFT_REPORT",
        "roles": (
            ("CUSTOMER_DISPATCH", "Müşteriye Gönderim Kaydı", 1),
        ),
    },
}

APPROVAL_POLICIES: Dict[str, Any] = {
    "sequence_enforced": False,
    "sequence_confirmation_pending": True,
    "sequence_policy_note": (
        "ÇY, QA, Yönetim ve Sponsor onay adımlarının kesin sırası teyit bekliyor; "
        "sistem adımları izler ancak teyitsiz katı sıra kilidi dayatmaz."
    ),
    "sponsor_rbac_confirmation_pending": True,
    "sponsor_policy_note": (
        "Mevcut yetki modelinde harici Sponsor kullanıcı rolü bulunmamaktadır. "
        "Sponsor adımı şimdilik yalnızca yetkili dahili personel tarafından zorunlu onaylayan adı ve dış referansla "
        "(e-posta / imzalı belge) harici teyit kaydı olarak izlenir; yetki modeli teyit sonrası netleşecektir."
    ),
    "separate_events_note": (
        "Plan onayı, rapor onayı ve müşteriye gönderim birbirinden tamamen ayrı olaylardır; "
        "birinin tamamlanması diğerini kendiliğinden onaylamaz."
    ),
}


def get_plan_approval_tracking(db: Optional[Session], study: Optional[Study]) -> List[Dict[str, Any]]:
    rows = (
        db.query(StudyApprovalStep)
        .filter_by(study_id=study.id, workflow_stage=STAGE_PLAN)
        .all()
        if db is not None and study is not None else []
    )
    active = max((row.document_version for row in rows), key=_version_sort_key, default=None)
    by_role = {row.role_code: row for row in rows if row.document_version == active}
    approvals = []
    for role, label, _ in CYTO_STAGE_DEFINITIONS[STAGE_PLAN]["roles"]:
        row = by_role.get(role)
        approvals.append({
            "key": role,
            "label": label,
            "full": label,
            "signed": row is not None and row.status == "APPROVED",
            "status": row.status if row is not None else "PENDING",
            "by": row.approver_name if row is not None else None,
            "at": row.approved_at.isoformat() if row is not None and row.approved_at else None,
            "can_sign": False,
        })
    return approvals


def _version_sort_key(ver: str) -> Tuple[int, str]:
    m = re.search(r"(\d+)", ver or "")
    return (int(m.group(1)) if m else 0, ver or "")


def _can_user_create_version(study: Study, user: User) -> bool:
    roles = set(user_role_codes(user))
    if roles & {"SYSADMIN", "ADMIN", "TFM"}:
        return True
    if "STUDY_DIRECTOR" in roles and study.study_director_id is not None and int(study.study_director_id) == int(user.id):
        return True
    if "QA" in roles and (study.qa_officer_id is None or int(study.qa_officer_id) == int(user.id)):
        return True
    return False


def authorize_approval_view(db: Session, study: Study, user: User) -> None:
    """Allow viewing study approvals to all study members, management, planners, QA, and Sales (who record CUSTOMER_DISPATCH)."""
    from app.services import raw_data_verification as raw_svc

    roles = set(user_role_codes(user))
    if roles & {"SYSADMIN", "ADMIN", "TFM", "PLANNING_COORDINATOR", "PLAN_PREPARER", "SALES", "SALES_MANAGER", "EXECUTIVE"}:
        return
    if "STUDY_DIRECTOR" in roles and study.study_director_id is not None and int(study.study_director_id) == int(user.id):
        return
    if "QA" in roles and (study.qa_officer_id is None or int(study.qa_officer_id) == int(user.id)):
        return
    raw_svc.authorize_study_access(db, study, user, action="READ")


def _can_user_act_on_step(study: Study, user: User, role_code: str) -> Tuple[bool, Optional[str]]:
    roles = set(user_role_codes(user))
    is_super = bool(roles & {"SYSADMIN", "ADMIN"})
    is_assigned_sd = (
        "STUDY_DIRECTOR" in roles
        and "TFM" not in roles
        and study.study_director_id is not None
        and int(study.study_director_id) == int(user.id)
    )
    is_assigned_qa = (
        "QA" in roles
        and (study.qa_officer_id is None or int(study.qa_officer_id) == int(user.id))
    )
    is_management = bool(roles & {"TFM", "PLANNING_COORDINATOR"})

    if role_code == "STUDY_DIRECTOR":
        if is_super or is_assigned_sd:
            return True, None
        return False, "Yalnızca çalışmaya atanmış Çalışma Yöneticisi (ÇY) veya SYSADMIN onaylayabilir."

    if role_code == "QA":
        if is_super or is_assigned_qa:
            return True, None
        return False, "Yalnızca çalışmaya atanmış Kalite Güvence (QA) veya SYSADMIN onaylayabilir."

    if role_code == "MANAGEMENT":
        if is_super or is_management:
            return True, None
        return False, "Yalnızca Yönetim (TFM / TBY) veya SYSADMIN onaylayabilir."

    if role_code == "SPONSOR":
        if is_super or is_assigned_sd or is_assigned_qa or is_management:
            return True, None
        return False, "Harici Sponsor teyit kaydını yalnızca yetkili dahili çalışma rolleri (ÇY, QA, Yönetim, SYSADMIN) işleyebilir."

    if role_code == "CUSTOMER_DISPATCH":
        if is_super or is_assigned_sd or "TFM" in roles or "SALES" in roles or "SALES_MANAGER" in roles:
            return True, None
        return False, "Müşteriye gönderim kaydını ÇY, TFM, Satış veya SYSADMIN girebilir."

    return False, "Bu onay rolü için yetki tanımı bulunmuyor."


def ensure_default_approval_steps(db: Session, study: Study) -> None:
    """Create initial v1 approval steps for each workflow stage if absent (for protocols using StudyApprovalStep)."""
    proto = resolve_protocol(study)
    if proto.template_code == INTRACUTANEOUS_CODE or not proto.capabilities.get("uses_study_approval_workflow", False):
        return

    existing = (
        db.query(StudyApprovalStep.workflow_stage)
        .filter(StudyApprovalStep.study_id == study.id)
        .distinct()
        .all()
    )
    existing_stages = {row[0] for row in existing}
    created = False
    for stage, cfg in CYTO_STAGE_DEFINITIONS.items():
        if stage in existing_stages:
            continue
        doc_type = cfg["default_document_type"]
        for role_code, role_label, step_order in cfg["roles"]:
            db.add(
                StudyApprovalStep(
                    study_id=study.id,
                    workflow_stage=stage,
                    document_type=doc_type,
                    document_version="v1",
                    role_code=role_code,
                    role_label=role_label,
                    step_order=step_order,
                    status="PENDING",
                )
            )
            created = True
    if created:
        db.commit()


def _serialize_step(step: StudyApprovalStep, study: Study, user: User) -> Dict[str, Any]:
    can_act, reason = _can_user_act_on_step(study, user, step.role_code)
    can_approve_document = step.workflow_stage == STAGE_PLAN or step.document_type == "DRAFT_REPORT"
    return {
        "id": step.id,
        "study_id": step.study_id,
        "workflow_stage": step.workflow_stage,
        "document_type": step.document_type,
        "document_version": step.document_version,
        "role_code": step.role_code,
        "role_label": step.role_label,
        "step_order": step.step_order,
        "status": step.status,
        "approver_user_id": step.approver_user_id,
        "approver_name": step.approver_name,
        "approver_role_snapshot": step.approver_role_snapshot,
        "recorded_by_user_id": step.recorded_by_user_id,
        "recorded_by_name": step.recorded_by_name,
        "is_external_recorded": bool(step.is_external_recorded),
        "approved_at": step.approved_at.isoformat() if step.approved_at else None,
        "decision_note": step.decision_note,
        "external_reference": step.external_reference,
        "metadata": step.metadata_json or {},
        "can_act": can_act,
        "can_act_reason": reason,
        "can_approve": can_act and can_approve_document,
        "requires_external_evidence": step.role_code in ("SPONSOR", "CUSTOMER_DISPATCH"),
    }


def _build_legacy_ic_approvals_mirror(db: Session, study: Study) -> Dict[str, Any]:
    """Read-only unified mirror of Irritation's existing Step 6 / Operational / RawDraft / RawReport / Step 11 approvals."""
    sample = db.query(SampleRecord).filter(SampleRecord.study_code == study.study_code).first()
    wf = (sample.workflow or {}) if sample else {}
    step6 = (wf.get("6") or {}).get("approvals") or {}
    step11 = (wf.get("11") or {}).get("approvals") or {}

    draft_app = (
        db.query(RawDraftApproval)
        .filter(RawDraftApproval.study_id == study.id)
        .order_by(RawDraftApproval.draft_version.desc(), RawDraftApproval.id.desc())
        .first()
    )
    final_app = (
        db.query(RawReportApproval)
        .filter(RawReportApproval.study_id == study.id)
        .order_by(RawReportApproval.approved_at.desc(), RawReportApproval.id.desc())
        .first()
    )

    plan_steps = [
        {
            "id": None,
            "study_id": study.id,
            "workflow_stage": STAGE_PLAN,
            "document_type": "STUDY_PLAN",
            "document_version": "legacy",
            "role_code": "STUDY_DIRECTOR",
            "role_label": "Çalışma Yöneticisi (ÇY — Adım 6)",
            "step_order": 1,
            "status": "APPROVED" if "CY" in step6 else "PENDING",
            "approver_name": (step6.get("CY") or {}).get("by"),
            "approved_at": (step6.get("CY") or {}).get("at"),
            "can_act": False,
            "can_act_reason": "İrritasyon plan imzaları Numune & Çalışma Takip (Adım 6) üzerinden yönetilir.",
            "is_external_recorded": False,
        },
        {
            "id": None,
            "study_id": study.id,
            "workflow_stage": STAGE_PLAN,
            "document_type": "STUDY_PLAN",
            "document_version": "legacy",
            "role_code": "QA",
            "role_label": "Kalite Güvence (KG — Adım 6)",
            "step_order": 2,
            "status": "APPROVED" if "KG" in step6 else "PENDING",
            "approver_name": (step6.get("KG") or {}).get("by"),
            "approved_at": (step6.get("KG") or {}).get("at"),
            "can_act": False,
            "can_act_reason": "İrritasyon plan imzaları Numune & Çalışma Takip (Adım 6) üzerinden yönetilir.",
            "is_external_recorded": False,
        },
        {
            "id": None,
            "study_id": study.id,
            "workflow_stage": STAGE_PLAN,
            "document_type": "OPERATIONAL_SCHEDULE",
            "document_version": "legacy",
            "role_code": "OPERATIONAL_PLAN",
            "role_label": "Operasyonel Takvim Onayı (Planlama)",
            "step_order": 3,
            "status": "APPROVED" if study.status in (StudyStatus.APPROVED, StudyStatus.IN_PROGRESS, StudyStatus.REPORTING, StudyStatus.COMPLETED) else "PENDING",
            "approver_name": study.study_director.full_name if study.study_director else None,
            "approved_at": study.protocol_approved_at.isoformat() if study.protocol_approved_at else None,
            "can_act": False,
            "can_act_reason": "Planlama ekranından yönetilir.",
            "is_external_recorded": False,
        },
    ]

    report_steps = [
        {
            "id": None,
            "study_id": study.id,
            "workflow_stage": STAGE_REPORT,
            "document_type": "DRAFT_REPORT",
            "document_version": f"v{draft_app.draft_version}" if draft_app else "v1",
            "role_code": "CUSTOMER_DRAFT_APPROVAL",
            "role_label": "Müşteri Taslak Rapor Onayı",
            "step_order": 1,
            "status": "APPROVED" if (draft_app and draft_app.customer_approved) else "PENDING",
            "approver_name": draft_app.customer_approver_name if draft_app else None,
            "approved_at": draft_app.customer_approved_at.isoformat() if (draft_app and draft_app.customer_approved_at) else None,
            "external_reference": draft_app.customer_approval_ref if draft_app else None,
            "can_act": False,
            "can_act_reason": "Ham Veri & Rapor ekranından yönetilir.",
            "is_external_recorded": True,
        },
        {
            "id": None,
            "study_id": study.id,
            "workflow_stage": STAGE_REPORT,
            "document_type": "FINAL_REPORT",
            "document_version": f"v{final_app.draft_version}" if final_app else "v1",
            "role_code": "FINAL_REPORT_RELEASE",
            "role_label": "Nihai Rapor Serbest Bırakma",
            "step_order": 2,
            "status": "APPROVED" if final_app is not None else "PENDING",
            "approver_name": final_app.approved_by_name if final_app else None,
            "approved_at": final_app.approved_at.isoformat() if (final_app and final_app.approved_at) else None,
            "can_act": False,
            "can_act_reason": "Ham Veri & Rapor ekranından yönetilir.",
            "is_external_recorded": False,
        },
    ]

    final_sent_done = bool(sample and sample.final_report_date) or all(k in step11 for k in ("CY", "KG", "TBY"))
    dispatch_steps = [
        {
            "id": None,
            "study_id": study.id,
            "workflow_stage": STAGE_DISPATCH,
            "document_type": "CUSTOMER_DISPATCH",
            "document_version": "legacy",
            "role_code": "CUSTOMER_DISPATCH",
            "role_label": "Final Rapor Müşteri Gönderimi (Adım 11)",
            "step_order": 1,
            "status": "APPROVED" if final_sent_done else "PENDING",
            "approver_name": ", ".join(v.get("by", "") for v in step11.values() if v.get("by")) or None,
            "approved_at": sample.final_report_date.isoformat() if (sample and sample.final_report_date) else None,
            "can_act": False,
            "can_act_reason": "Numune & Çalışma Takip (Adım 11) üzerinden yönetilir.",
            "is_external_recorded": False,
        }
    ]

    return {
        "study_id": study.id,
        "study_code": study.study_code,
        "template_code": study.template_code,
        "template_version": resolve_protocol(study).template_version,
        "mode": "LEGACY_IC_MIRROR",
        "can_create_version": False,
        "protocol_readiness": build_readiness_payload(study),
        "policies": dict(APPROVAL_POLICIES),
        "stages": {
            STAGE_PLAN: {
                "title": "Çalışma Planı Onayları (İrritasyon Mevcut Akış)",
                "active_version": "legacy",
                "versions": ["legacy"],
                "all_approved": all(s["status"] == "APPROVED" for s in plan_steps),
                "steps": plan_steps,
            },
            STAGE_REPORT: {
                "title": "Rapor Onayları (İrritasyon Mevcut Akış)",
                "active_version": f"v{final_app.draft_version}" if final_app else "v1",
                "versions": [f"v{final_app.draft_version}" if final_app else "v1"],
                "all_approved": all(s["status"] == "APPROVED" for s in report_steps),
                "steps": report_steps,
            },
            STAGE_DISPATCH: {
                "title": "Müşteriye Gönderim (Ayrı Olay)",
                "active_version": "legacy",
                "versions": ["legacy"],
                "all_approved": final_sent_done,
                "steps": dispatch_steps,
            },
        },
    }


def get_study_approvals(
    db: Session,
    study: Study,
    user: User,
    *,
    plan_version: Optional[str] = None,
    report_version: Optional[str] = None,
    dispatch_version: Optional[str] = None,
) -> Dict[str, Any]:
    proto = resolve_protocol(study)
    readiness = build_readiness_payload(study)

    if proto.template_code == INTRACUTANEOUS_CODE:
        return _build_legacy_ic_approvals_mirror(db, study)

    if not proto.capabilities.get("uses_study_approval_workflow", False):
        return {
            "study_id": study.id,
            "study_code": study.study_code,
            "template_code": proto.template_code,
            "template_version": proto.template_version,
            "mode": "PROTOCOL_NOT_READY",
            "can_create_version": False,
            "protocol_readiness": readiness,
            "policies": dict(APPROVAL_POLICIES),
            "stages": {},
        }

    ensure_default_approval_steps(db, study)
    all_rows = (
        db.query(StudyApprovalStep)
        .filter(StudyApprovalStep.study_id == study.id)
        .order_by(StudyApprovalStep.workflow_stage.asc(), StudyApprovalStep.step_order.asc(), StudyApprovalStep.id.asc())
        .all()
    )

    requested_versions = {
        STAGE_PLAN: plan_version,
        STAGE_REPORT: report_version,
        STAGE_DISPATCH: dispatch_version,
    }
    stages_out: Dict[str, Any] = {}
    for stage, cfg in CYTO_STAGE_DEFINITIONS.items():
        stage_rows = [r for r in all_rows if r.workflow_stage == stage]
        versions = sorted({r.document_version for r in stage_rows}, key=_version_sort_key)
        active_ver = requested_versions.get(stage) or (versions[-1] if versions else "v1")
        if active_ver not in versions and versions:
            active_ver = versions[-1]
        active_steps = [
            _serialize_step(r, study, user)
            for r in sorted(
                [r for r in stage_rows if r.document_version == active_ver],
                key=lambda x: (x.step_order, x.id),
            )
        ]
        stages_out[stage] = {
            "title": cfg["title"],
            "active_version": active_ver,
            "versions": versions,
            "all_approved": bool(active_steps) and all(s["status"] == "APPROVED" for s in active_steps),
            "approved_count": sum(1 for s in active_steps if s["status"] == "APPROVED"),
            "total_count": len(active_steps),
            "steps": active_steps,
        }

    return {
        "study_id": study.id,
        "study_code": study.study_code,
        "template_code": proto.template_code,
        "template_version": proto.template_version,
        "mode": "TRACEABLE_WORKFLOW",
        "can_create_version": _can_user_create_version(study, user),
        "protocol_readiness": readiness,
        "policies": dict(APPROVAL_POLICIES),
        "stages": stages_out,
    }


def act_on_approval_step(
    db: Session,
    study: Study,
    user: User,
    *,
    step_id: int,
    action: str,
    decision_note: Optional[str] = None,
    approver_name: Optional[str] = None,
    external_reference: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    step = (
        db.query(StudyApprovalStep)
        .filter(StudyApprovalStep.id == step_id, StudyApprovalStep.study_id == study.id)
        .first()
    )
    if step is None:
        raise LookupError("Onay adımı bulunamadı.")

    act = (action or "").strip().upper()
    if act not in VALID_ACTIONS:
        raise ValueError("Geçersiz onay aksiyonu. APPROVE, REJECT veya REVOKE olmalıdır.")

    can_act, reason = _can_user_act_on_step(study, user, step.role_code)
    if not can_act:
        raise PermissionError(reason or "Bu onay adımında işlem yetkiniz yok.")

    note_clean = (decision_note or "").strip() or None
    ext_ref_clean = (external_reference or "").strip() or None
    ext_name_clean = (approver_name or "").strip() or None
    now = datetime.utcnow()
    role_snapshot = ",".join(sorted(user_role_codes(user)))

    old_snapshot = {
        "status": step.status,
        "approver_name": step.approver_name,
        "approved_at": step.approved_at.isoformat() if step.approved_at else None,
        "external_reference": step.external_reference,
    }

    if act == "APPROVE":
        if step.workflow_stage in (STAGE_REPORT, STAGE_DISPATCH) and step.document_type != "DRAFT_REPORT":
            raise ValueError("Bu protokolde yalnızca taslak rapor onayı veya gönderimi kaydedilebilir.")
        if step.role_code == "SPONSOR":
            if not ext_name_clean or not ext_ref_clean:
                raise ValueError(
                    "Sponsor onay kaydı için harici onaylayan adı (approver_name) ve dış referans (external_reference) zorunludur."
                )
            step.approver_user_id = None
            step.approver_name = ext_name_clean
            step.approver_role_snapshot = "SPONSOR_EXTERNAL"
            step.recorded_by_user_id = user.id
            step.recorded_by_name = user.full_name
            step.is_external_recorded = True
        elif step.role_code == "CUSTOMER_DISPATCH":
            if not ext_ref_clean:
                raise ValueError("Müşteriye gönderim olayı için dış referans / mail kaydı (external_reference) zorunludur.")
            step.approver_user_id = user.id
            step.approver_name = ext_name_clean or user.full_name
            step.approver_role_snapshot = role_snapshot
            step.recorded_by_user_id = user.id
            step.recorded_by_name = user.full_name
            step.is_external_recorded = False
        else:
            step.approver_user_id = user.id
            step.approver_name = user.full_name
            step.approver_role_snapshot = role_snapshot
            step.recorded_by_user_id = user.id
            step.recorded_by_name = user.full_name
            step.is_external_recorded = False

        step.status = "APPROVED"
        step.approved_at = now
        step.decision_note = note_clean
        step.external_reference = ext_ref_clean
        if metadata is not None:
            step.metadata_json = dict(metadata)
    elif act == "REJECT":
        if not note_clean:
            raise ValueError("Ret (REJECT) kararı için gerekçe (decision_note) zorunludur.")
        step.status = "REJECTED"
        if step.role_code == "SPONSOR" and ext_name_clean:
            step.approver_user_id = None
            step.approver_name = ext_name_clean
            step.approver_role_snapshot = "SPONSOR_EXTERNAL"
            step.is_external_recorded = True
        else:
            step.approver_user_id = user.id
            step.approver_name = user.full_name
            step.approver_role_snapshot = role_snapshot
            step.is_external_recorded = False
        step.recorded_by_user_id = user.id
        step.recorded_by_name = user.full_name
        step.approved_at = now
        step.decision_note = note_clean
        step.external_reference = ext_ref_clean
    elif act == "REVOKE":
        step.status = "REVOKED"
        step.decision_note = note_clean or f"{user.full_name} tarafından geri alındı."
        step.approved_at = None
        step.approver_user_id = None
        step.approver_name = None
        step.approver_role_snapshot = None
        step.external_reference = None
        step.is_external_recorded = False
        step.metadata_json = None
        step.recorded_by_user_id = user.id
        step.recorded_by_name = user.full_name

    step.updated_at = now
    db.add(
        AuditLog(
            user_id=user.id,
            user_email=user.email,
            entity_name="StudyApprovalStep",
            entity_id=step.id,
            action=f"STUDY_APPROVAL_{act}",
            old_values=old_snapshot,
            new_values={
                "study_id": study.id,
                "study_code": study.study_code,
                "workflow_stage": step.workflow_stage,
                "document_type": step.document_type,
                "document_version": step.document_version,
                "role_code": step.role_code,
                "status": step.status,
                "approver_name": step.approver_name,
                "is_external_recorded": step.is_external_recorded,
                "external_reference": step.external_reference,
            },
            reason=f"{user.full_name}: {study.study_code} {step.workflow_stage}/{step.document_version}/{step.role_code} -> {step.status}",
        )
    )
    db.commit()
    return get_study_approvals(
        db,
        study,
        user,
        plan_version=step.document_version if step.workflow_stage == STAGE_PLAN else None,
        report_version=step.document_version if step.workflow_stage == STAGE_REPORT else None,
        dispatch_version=step.document_version if step.workflow_stage == STAGE_DISPATCH else None,
    )


def create_approval_version(
    db: Session,
    study: Study,
    user: User,
    *,
    workflow_stage: str,
    document_type: Optional[str] = None,
    document_version: str,
) -> Dict[str, Any]:
    proto = resolve_protocol(study)
    if proto.template_code == INTRACUTANEOUS_CODE or not proto.capabilities.get("uses_study_approval_workflow", False):
        raise PermissionError("Bu protokol için yeni onay belge sürümü oluşturulamaz.")

    if not _can_user_create_version(study, user):
        raise PermissionError("Yeni belge sürümü açmak için atanmış ÇY, atanmış QA, TFM veya SYSADMIN yetkisi gerekir.")

    stage = (workflow_stage or "").strip().upper()
    if stage not in CYTO_STAGE_DEFINITIONS:
        raise ValueError(f"Geçersiz iş akışı aşaması: '{workflow_stage}'.")

    ver = (document_version or "").strip()
    if not ver or len(ver) > 32:
        raise ValueError("Geçerli bir belge sürümü girin (örn. v2).")

    cfg = CYTO_STAGE_DEFINITIONS[stage]
    doc_type = (document_type or cfg["default_document_type"]).strip().upper()
    if stage in (STAGE_REPORT, STAGE_DISPATCH) and doc_type != "DRAFT_REPORT":
        raise ValueError("Bu protokolde yalnızca taslak rapor onay veya gönderim sürümü açılabilir.")
    ensure_default_approval_steps(db, study)

    exists = (
        db.query(StudyApprovalStep)
        .filter(
            StudyApprovalStep.study_id == study.id,
            StudyApprovalStep.workflow_stage == stage,
            StudyApprovalStep.document_version == ver,
        )
        .first()
    )
    if exists is not None:
        raise ValueError(f"{stage} için '{ver}' sürümü zaten mevcut.")

    for role_code, role_label, step_order in cfg["roles"]:
        db.add(
            StudyApprovalStep(
                study_id=study.id,
                workflow_stage=stage,
                document_type=doc_type,
                document_version=ver,
                role_code=role_code,
                role_label=role_label,
                step_order=step_order,
                status="PENDING",
            )
        )
    db.add(
        AuditLog(
            user_id=user.id,
            user_email=user.email,
            entity_name="Study",
            entity_id=study.id,
            action="CREATE_APPROVAL_VERSION",
            new_values={"study_code": study.study_code, "workflow_stage": stage, "document_type": doc_type, "document_version": ver},
            reason=f"{user.full_name}: {study.study_code} {stage} için yeni belge sürümü ({ver}) oluşturuldu.",
        )
    )
    db.commit()
    return get_study_approvals(
        db,
        study,
        user,
        plan_version=ver if stage == STAGE_PLAN else None,
        report_version=ver if stage == STAGE_REPORT else None,
        dispatch_version=ver if stage == STAGE_DISPATCH else None,
    )
