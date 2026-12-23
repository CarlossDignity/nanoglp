# Developer & Designer: Vioniqa
import copy
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.sample import APPROVAL_ROLES, WORKFLOW_STEPS, SampleRecord
from app.models.study import Study, StudyStatus
from app.models.study_step import StepStatus, StudyStep
from app.models.user import User, UserRole, user_role_codes
from app.utils.security import has_capability, is_yigit_kadir
from app.utils.facility_time import FACILITY_TZ, facility_today
from app.services.capacity_service import get_auto_schedule_notice, require_available_manual_start
from app.services.templates import (
    DEFAULT_TEMPLATE_CODE,
    PILOT_TEMPLATE_UNAVAILABLE,
    TEMPLATES,
    get_template,
    is_pilot_template,
    resolve_template_code,
)

SUPER_ROLES = {"SYSADMIN", "ADMIN"}
PLAN_ROLES = {"SYSADMIN", "ADMIN", "TFM", "STUDY_DIRECTOR", "PLANNING_COORDINATOR", "GLP_LAB_MANAGER"}
TRM_ROLES = {"TRM_KABUL", "TRM_ACCEPTANCE"}
SAMPLE_ACCESS_ROLES = SUPER_ROLES | {
    "SALES_MANAGER",
    "SALES",
    "SALES_SUPPORT",
    "GLP_LAB_MANAGER",
    "GLPTOTLP",
    "TRM_KABUL",
    "TRM_ACCEPTANCE",
    "STUDY_DIRECTOR",
    "PLANNING_COORDINATOR",
    "PLAN_PREPARER",
    "TFM",
    "QA",
    "EXECUTIVE",
}

STATUS_LABELS = {
    "EXPECTED": "Beklenen",
    "PLANNED": "Planlanan",
    "ONGOING": "Devam eden",
    "REPORTING": "Rapor aşamasında",
    "COMPLETED": "Tamamlandı",
    "CANCELLED": "İptal",
}

MANUAL_STATUS_CHOICES = ("EXPECTED", "PLANNED", "ONGOING", "REPORTING", "COMPLETED", "CANCELLED")

SALES_CORE_FIELDS = (
    "requested_analysis", "test_item_name", "billing_company", "sponsor_name", "sponsor_address", "contacts",
    "quote_no", "sales_manager", "expected_arrival_date", "payment_status", "study_agreement_date",
)
NOTE_FIELDS = ("study_note",)
SALES_FIELDS = SALES_CORE_FIELDS + NOTE_FIELDS
TRM_FIELDS = (
    "sample_status", "test_item_code", "istanbul_arrival_date", "lab_arrival_date", "received_quantity",
    "lot_no", "expiry_date", "storage_condition", "sample_note",
    "manufacture_date", "extraction_polar", "extraction_polar_solvent",
    "extraction_non_polar", "extraction_non_polar_solvent",
    "animal_consumable_status", "animal_procurement_date",
)
PLANNING_FIELDS = ("template_code", "study_director_name", "glp_type", "test_laboratory")
REQUEST_SHARED_FIELDS = tuple(
    field for field in SALES_FIELDS + TRM_FIELDS if field not in {
        "requested_analysis", "study_note", "extraction_polar", "extraction_polar_solvent",
        "extraction_non_polar", "extraction_non_polar_solvent",
        "animal_consumable_status", "animal_procurement_date",
    }
) + ("glp_type",)
REQUEST_SHARED_STEPS = (1, 4, 10)
DATE_FIELDS = {
    "expected_arrival_date", "istanbul_arrival_date", "lab_arrival_date", "planned_start", "planned_end",
    "animal_procurement_date", "experiment_start_date", "experiment_end_date", "draft_report_date",
    "final_report_date", "study_agreement_date",
}


def role_of(user: User) -> str:
    return user.role.value if hasattr(user.role, "value") else str(user.role)


def sample_permissions(user: User) -> Dict[str, Any]:
    """Compute tracking permissions from the single-source capability engine + screen access."""
    roles = set(user_role_codes(user))
    is_super = bool(roles & SUPER_ROLES)
    screens = getattr(user, "screen_permissions", None) or {}
    access = screens.get("samples", "WRITE")
    can_write = access == "WRITE" or (is_super and access == "READ")
    can_edit_sales = can_write and (
        has_capability(user, "workflow.step_01") or has_capability(user, "workflow.step_02")
    )
    can_edit_trm = can_write and (
        has_capability(user, "sample.trm_edit") or has_capability(user, "workflow.step_08_receiving")
    )
    can_edit_planning = can_write and (
        has_capability(user, "planning.prepare_schedule", require_screen=False)
        or has_capability(user, "workflow.step_03")
    )
    can_edit_notes = can_write and (
        has_capability(user, "sample.edit_notes") and has_capability(user, "visibility.sales_notes")
    )
    can_cancel = can_write and has_capability(user, "sample.cancel")
    can_export_excel = has_capability(user, "sample.export_excel")
    steps = [
        step["no"] for step in WORKFLOW_STEPS
        if can_write and step["kind"] in ("manual", "auto_or_manual")
        and (
            has_capability(user, "lab.animal_order_manage")
            if step["no"] == 3
            else (is_super or roles.intersection(step["roles"]))
        )
    ]
    approvals = [
        key for key, approval in APPROVAL_ROLES.items()
        if (
            (key == "CY" and has_capability(user, "glp.sd_sign"))
            or (key == "KG" and has_capability(user, "glp.qa_sign"))
            or (key not in ("CY", "KG") and can_write and (is_super or roles.intersection(approval["roles"])))
        )
    ]
    return {
        "role": role_of(user).upper(),
        "is_read_only": not can_write,
        "can_view_sales": True,
        "can_edit_sales": can_edit_sales,
        "can_view_trm": True,
        "can_edit_trm": can_edit_trm,
        "can_view_planning": True,
        "can_assign_planning": can_edit_planning,
        "can_edit_draft_report_dates": can_edit_planning or (9 in steps),
        "can_plan": can_edit_planning,
        "can_create": can_write and has_capability(user, "workflow.step_01"),
        "can_delete": can_write and has_capability(user, "sample.delete"),
        "can_edit_notes": can_edit_notes,
        "can_cancel": can_cancel,
        "can_export_excel": can_export_excel,
        "can_upload_documents": can_write and (
            has_capability(user, "workflow.step_01")
            or has_capability(user, "workflow.step_02")
            or has_capability(user, "sample.trm_edit")
            or has_capability(user, "workflow.step_08_receiving")
        ),
        "can_export_study_plan": access != "NONE",
        "workflow_steps": steps,
        "approval_roles": approvals,
    }


def _ascii(s: Any) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.replace("ı", "i").replace("İ", "I")


def norm_key(s: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _ascii(s).lower()).strip()


def parse_date_any(v: Any) -> Optional[date]:
    if v is None or v == "" or isinstance(v, bool):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = re.sub(r"\s+", " ", str(v)).strip()
    if not s or s == "-" or norm_key(s) in ("baslandi", "baslanmadi", "planning", "beklemede"):
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%y", "%d %B %Y", "%d %B%Y", "%d %b %Y"):
        try:
            return datetime.strptime(s[:10] if fmt.startswith("%Y-") else s, fmt).date()
        except ValueError:
            continue
    return None


_TEMPLATE_PATTERNS = (
    (r"(6\s*ay|26\s*hafta|26\s*week|6\s*month|180\s*gun).*implant|implant.*(6\s*ay|26\s*hafta|26\s*week|6\s*month|180\s*gun)", "ISO_10993_6_IMP_26W"),
    (r"(3\s*ay|13\s*hafta|13\s*week|3\s*month|90\s*gun).*implant|implant.*(3\s*ay|13\s*hafta|13\s*week|3\s*month|90\s*gun)", "ISO_10993_6_IMP_13W"),
    (r"implant", "ISO_10993_6_IMP"),
    (r"pirojen|pyrogen|usp\s*151", "ISO_10993_11_PYRO"),
    (r"hemol", "ISO_10993_4_HEMO"),
    (r"subkronik|subchronic|(90\s*gun|13\s*hafta).*(toks|sistemik)|(toks|sistemik).*(90\s*gun|13\s*hafta)", "ISO_10993_11_SUBCHRONIC"),
    (r"subakut|subacute|(14\s*gun|28\s*gun).*(toks|sistemik)|(toks|sistemik).*(14\s*gun|28\s*gun)", "ISO_10993_11_SUBACUTE"),
    (r"intrakut|intracut|intradermal|irritasyon|irritation|reaktivite|reactivity|oral\s*mukoza|okuler|ocular", "ISO_10993_23_IC"),
    (r"sitotoks|cytotox|in\s*vitro", "ISO_10993_5_CYTO"),
    (r"sensiti|hassas|gpmt|maximi", "ISO_10993_10_SENS"),
    (r"sistemik|systemic|\b(akut|acute)\b|vivoacute", "ISO_10993_11_ACUTE"),
    (r"fiziksel|kimyasal|monogram|monograf|kalinti|tayin", "PHYS_CHEM_MONO"),
)


def infer_template_code(text: Optional[str]) -> Optional[str]:
    t = norm_key(text)
    for pattern, code in _TEMPLATE_PATTERNS:
        if re.search(pattern, t):
            return code
    return None


def find_study(db: Session, code: str) -> Optional[Study]:
    return db.query(Study).filter(Study.study_code == code).first()


def match_study_director(db: Session, name: Optional[str], include_inactive: bool = False) -> Optional[User]:
    q = db.query(User).filter(User.with_role(UserRole.STUDY_DIRECTOR), User.username != "yigit")
    if not include_inactive:
        q = q.filter(User.is_active == True)  # noqa: E712
    sds = [
        u for u in q.order_by(User.id).all()
        if (u.username or "").strip().lower() != "yigit"
    ]
    if name:
        key = norm_key(name)
        for u in sds:
            if norm_key(u.full_name) == key:
                return u
        for u in sds:
            uk = norm_key(u.full_name)
            if key and (key in uk or uk in key):
                return u
        if "burcu" in key:
            for u in sds:
                if "burcu" in norm_key(u.full_name):
                    return u
    return None


def _wf(sample: SampleRecord) -> Dict[str, Any]:
    return dict(sample.workflow or {})


def _study_has_steps(db: Session, study: Optional[Study]) -> bool:
    if study is None:
        return False
    return (
        db.query(StudyStep).filter(StudyStep.study_id == study.id, StudyStep.status != StepStatus.CANCELLED).count() > 0
    )


def sync_dates_from_study(db: Session, sample: SampleRecord, study: Optional[Study]) -> None:
    """Çalışma takvimi oluşmuşsa numune satırındaki başlangıç/bitiş tarihlerini çalışma kaydından eşitler."""
    if study is not None and _study_has_steps(db, study):
        if study.acclimatization_start_date:
            sample.planned_start = study.acclimatization_start_date
        if study.target_end_date:
            sample.planned_end = study.target_end_date
        notice = get_auto_schedule_notice(study)
        sample.auto_schedule_notice = notice.get("text") if notice else None


def approval_facility_date(approval: dict | None) -> date | None:
    if not isinstance(approval, dict) or not (approval.get("by") or approval.get("by_username")):
        return None
    stamp = approval.get("at")
    if not isinstance(stamp, str):
        return None
    try:
        signed_at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if signed_at.tzinfo is None:
            # workflow_action stores datetime.utcnow() without an offset.
            signed_at = signed_at.replace(tzinfo=timezone.utc)
        return signed_at.astimezone(FACILITY_TZ).date()
    except (ValueError, OverflowError):
        return None


def _approvals_done(state: Dict[str, Any]) -> bool:
    ap = state.get("approvals") or {}
    return all(k in ap for k in APPROVAL_ROLES)


def _latest_approval_date(state: Dict[str, Any]) -> Optional[date]:
    ap = state.get("approvals") or {}
    dates = [d for d in (approval_facility_date(v) for v in ap.values()) if d is not None]
    return max(dates) if dates else None


def _latest_customer_draft_approval(
    db: Optional[Session],
    sample: SampleRecord,
    study: Optional[Study],
) -> Dict[str, Any]:
    """Read customer draft approval separately from internal verification and final report dispatch."""
    wf = _wf(sample)
    wf_cust = wf.get("_customer_approval") or {}
    if db is not None and study is not None:
        from app.models.raw_data_verification import RawDraftApproval

        rec = (
            db.query(RawDraftApproval)
            .filter(RawDraftApproval.study_id == study.id)
            .order_by(RawDraftApproval.draft_version.desc(), RawDraftApproval.id.desc())
            .first()
        )
        if rec is not None and bool(rec.customer_approved):
            approved_dt = (
                rec.customer_approved_at.astimezone(FACILITY_TZ).date()
                if rec.customer_approved_at and rec.customer_approved_at.tzinfo is not None
                else (
                    rec.customer_approved_at.replace(tzinfo=timezone.utc).astimezone(FACILITY_TZ).date()
                    if rec.customer_approved_at
                    else None
                )
            )
            return {
                "approved": True,
                "approved_at": approved_dt,
                "approver_name": rec.customer_approver_name,
                "approval_ref": rec.customer_approval_ref,
                "source": "raw_draft_approval",
            }
    if wf_cust.get("approved") is True:
        return {
            "approved": True,
            "approved_at": parse_date_any(wf_cust.get("approved_at")),
            "approver_name": wf_cust.get("approver_name"),
            "approval_ref": wf_cust.get("approval_ref"),
            "source": wf_cust.get("source") or "workflow",
        }
    return {
        "approved": False,
        "approved_at": None,
        "approver_name": None,
        "approval_ref": None,
        "source": None,
    }


def _workflow_step_date(state: Dict[str, Any]) -> Optional[date]:
    stamp = state.get("done_at")
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    try:
        dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(FACILITY_TZ).date()
    except (ValueError, OverflowError):
        return parse_date_any(stamp)


# Cutoff date of the legacy Study Status GLP1.12.xlsx snapshot.
# Excel column U dates on/before this cutoff (e.g. 075/076 on 04.12.2026) represent confirmed
# historical deliveries; dates after this cutoff (e.g. 081 on 15.12.2026) are planned targets
# and MUST NEVER auto-convert into actual deliveries as the calendar advances.
EXCEL_REFERENCE_SNAPSHOT_DATE = date(2026, 12, 8)


def _is_payment_completed(raw_payment: Optional[str]) -> bool:
    nk = norm_key(raw_payment)
    if not nk:
        return False
    return "yapildi" in nk and "yapilmadi" not in nk


def _is_implantation_study(sample: SampleRecord) -> bool:
    ana = norm_key(sample.requested_analysis)
    tpl = str(sample.template_code or "").upper()
    return ("implant" in ana) or ("10993 6" in ana) or tpl.startswith("ISO_10993_6_IMP")


def _is_not_started_in_source(sample: SampleRecord, ex_src: Dict[str, Any]) -> bool:
    for val in (
        ex_src.get("experiment_start_date"),
        ex_src.get("raw_start"),
        ex_src.get("raw_status_text"),
        sample.raw_status_text,
    ):
        nk = norm_key(val)
        if not nk:
            continue
        if "baslanmadi" in nk or "not started" in nk:
            return True
    return False


def _detect_date_inconsistencies(sample: SampleRecord) -> Dict[str, Any]:
    start_ref = sample.planned_start or sample.experiment_start_date
    end_ref = sample.planned_end or sample.experiment_end_date
    end_before_start = bool(start_ref is not None and end_ref is not None and end_ref < start_ref)
    draft_before_start = bool(start_ref is not None and sample.draft_report_date is not None and sample.draft_report_date < start_ref)
    warnings: List[str] = []
    if end_before_start:
        warnings.append(
            f"Tarih tutarsızlığı: Test bitiş tarihi ({end_ref:%d.%m.%Y}), başlangıç tarihinden ({start_ref:%d.%m.%Y}) önce — ham tarihler korundu, bu tarihten taslak gecikmesi hesaplanmadı."
        )
    if draft_before_start:
        warnings.append(
            f"Tarih tutarsızlığı: Taslak tarihi ({sample.draft_report_date:%d.%m.%Y}), başlangıç tarihinden ({start_ref:%d.%m.%Y}) önce."
        )
    return {
        "end_before_start": end_before_start,
        "draft_before_start": draft_before_start,
        "has_inconsistency": end_before_start or draft_before_start,
        "warnings": warnings,
    }


def _analyze_report_source_note(sample_note: Optional[str], excel_note: Optional[str]) -> Dict[str, Any]:
    """Read raw Excel/sample notes without modifying them.
    NEVER uses payment_status debt text alone to deduce delivery or payment hold.
    """
    raw = (sample_note or "").strip() or (excel_note or "").strip()
    nk = norm_key(raw)
    if not nk:
        return {
            "raw_note": None,
            "draft_held_by_note": False,
            "draft_confirmed_by_note": False,
            "final_held_for_payment_by_note": False,
        }
    draft_held_by_note = bool(
        ("once taslak rapor" in nk and ("paylasilacaktir" in nk or "gonderilecektir" in nk))
        or "draft report will be shared" in nk
    )
    draft_confirmed_by_note = bool(
        "taslak rapor musteriye gonderildi" in nk
        or "draft report has been sent" in nk
    )
    final_held_for_payment_by_note = bool(
        not draft_held_by_note
        and ("odeme" in nk or "payment" in nk)
        and ("final rapor" in nk or "final report" in nk)
        and (
            "paylasilacaktir" in nk
            or "bekleniyor" in nk
            or "pending" in nk
            or "will be shared" in nk
            or "netlestiginde" in nk
        )
    )
    return {
        "raw_note": raw,
        "draft_held_by_note": draft_held_by_note,
        "draft_confirmed_by_note": draft_confirmed_by_note,
        "final_held_for_payment_by_note": final_held_for_payment_by_note,
    }


def format_draft_delivery_variance(variance_days: Optional[int]) -> Optional[str]:
    if variance_days is None:
        return None
    if variance_days > 0:
        return f"{variance_days} gün geç"
    if variance_days < 0:
        return f"{abs(variance_days)} gün erken"
    return "Zamanında"


def resolve_report_delivery_state(
    db: Optional[Session],
    sample: SampleRecord,
    study: Optional[Study],
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Single source of truth separating:
    1. Actual draft delivery (never assumed from system-calculated targets, advancing calendar, or unconfirmed conflicted notes),
    2. Planned / committed draft due date (preserved even after actual delivery for variance; never computed from inverted/unstarted dates),
    3. Customer draft approval (never implies final report was sent),
    4. Actual final report dispatch (never fabricated via end+7 or draft+4).
    """
    today = today or facility_today()
    wf = _wf(sample)
    rd = wf.get("_report_delivery") or {}
    ex_src = wf.get("_excel_source") or {}
    wf9 = wf.get("9") or {}
    wf11 = wf.get("11") or {}
    stored = (sample.stored_status or "").upper()
    anim_info = classify_animal_consumable_status(sample.animal_consumable_status)
    q_days = anim_info["quarantine_days"]
    start_ref = sample.planned_start or sample.experiment_start_date
    end_ref = sample.planned_end or sample.experiment_end_date
    date_check = _detect_date_inconsistencies(sample)
    not_started_src = _is_not_started_in_source(sample, ex_src)
    payment_completed = _is_payment_completed(sample.payment_status)

    step9_abroad = bool(wf9.get("abroad") or wf9.get("marker") == "yurt dışı")
    step11_abroad = bool(wf11.get("abroad") or wf11.get("marker") == "yurt dışı")
    step9_undone = bool(wf9.get("undone") is True)
    step11_undone = bool(wf11.get("undone") is True)

    note_info = _analyze_report_source_note(
        sample.sample_note if not sample.parent_sample_id else None, ex_src.get("sample_note"),
    )
    note_conflict_resolved = bool(rd.get("note_conflict_resolved") is True)
    note_conflict_confirmed_by = rd.get("note_conflict_confirmed_by")
    note_conflict_confirmed_at = rd.get("note_conflict_confirmed_at")

    # 1. Actual draft report delivery candidate
    draft_delivered = False
    draft_delivered_date: Optional[date] = None
    draft_delivery_source: Optional[str] = None

    explicit_rd_draft = parse_date_any(rd.get("draft_delivered_date"))
    explicit_draft_due = parse_date_any(rd.get("draft_due_date"))
    ex_draft = parse_date_any(ex_src.get("draft_report_date"))
    excel_cutoff = parse_date_any(ex_src.get("snapshot_date")) or EXCEL_REFERENCE_SNAPSHOT_DATE

    if not step9_undone and (wf9.get("done") is True or wf9.get("marker") == "+"):
        draft_delivered = True
        draft_delivered_date = explicit_rd_draft or _workflow_step_date(wf9) or sample.draft_report_date or ex_draft
        draft_delivery_source = rd.get("draft_delivery_source") or wf9.get("source") or "workflow"
    elif not step9_undone and explicit_rd_draft is not None:
        draft_delivered = True
        draft_delivered_date = explicit_rd_draft
        draft_delivery_source = rd.get("draft_delivery_source") or "manual"
    elif (
        not step9_undone
        and explicit_draft_due is None
        and ex_draft is not None
        and stored not in ("EXPECTED", "PLANNED")
        and ex_draft <= excel_cutoff
        and ex_draft <= today
        and (start_ref is None or ex_draft >= start_ref)
        and (sample.draft_report_date is None or sample.draft_report_date <= excel_cutoff)
    ):
        # Confirmed/historical Excel column U ("Taslak Rapor Teslim Tarihi")
        # anchored to the Excel snapshot cutoff so future planned targets (e.g. 081 -> 15.12.2026)
        # NEVER auto-convert into actual delivery when the calendar moves past them.
        draft_delivered = True
        draft_delivered_date = sample.draft_report_date or ex_draft
        draft_delivery_source = "excel"

    # 3. Customer draft approval (strictly independent of final report sent)
    cust = _latest_customer_draft_approval(db, sample, study)

    # 4. Actual final report dispatch (NEVER fabricated via end+7 or draft+4)
    final_sent = False
    final_sent_date: Optional[date] = None
    final_delivery_source: Optional[str] = None

    explicit_rd_final = parse_date_any(rd.get("final_sent_date"))
    ex_final = parse_date_any(ex_src.get("final_report_date"))

    if not step11_undone and (_approvals_done(wf11) or wf11.get("done") is True or wf11.get("marker") == "+"):
        final_sent = True
        final_sent_date = (
            explicit_rd_final
            or sample.final_report_date
            or _latest_approval_date(wf11)
            or _workflow_step_date(wf11)
            or ex_final
        )
        final_delivery_source = rd.get("final_delivery_source") or wf11.get("source") or "workflow"
    elif not step11_undone and explicit_rd_final is not None:
        final_sent = True
        final_sent_date = explicit_rd_final
        final_delivery_source = rd.get("final_delivery_source") or "workflow"
    elif (
        not step11_undone
        and ex_final is not None
        and stored not in ("EXPECTED", "PLANNED")
        and ex_final <= excel_cutoff
        and ex_final <= today
        and (sample.final_report_date is None or sample.final_report_date == ex_final)
    ):
        final_sent = True
        final_sent_date = ex_final
        final_delivery_source = "excel"
    elif stored == "COMPLETED" and sample.final_report_date is not None and not step11_undone:
        final_sent = True
        final_sent_date = sample.final_report_date
        final_delivery_source = "excel" if ex_src else "stored"

    # Only an explicitly committed final deadline can make Step 11 overdue (never end+7 / draft+4).
    final_due_date = parse_date_any(rd.get("final_due_date"))

    is_closed = stored in ("COMPLETED", "CANCELLED") or final_sent

    # 5. Source-note analysis: separate final payment hold & date-vs-note conflict
    # (NEVER infer delivery or payment hold from payment_status debt text alone).
    if is_closed or final_sent:
        final_payment_hold = False
        final_payment_hold_source = None
    elif rd.get("final_payment_hold") is True:
        final_payment_hold = True
        final_payment_hold_source = rd.get("final_payment_hold_source") or "user_confirmed"
    elif rd.get("final_payment_hold") is False:
        final_payment_hold = False
        final_payment_hold_source = None
    elif note_info["final_held_for_payment_by_note"]:
        final_payment_hold = True
        final_payment_hold_source = "source_note"
    else:
        final_payment_hold = False
        final_payment_hold_source = None

    has_any_draft_date = bool(draft_delivered or ex_draft is not None or sample.draft_report_date is not None)
    delivery_note_conflict = bool(
        not is_closed
        and not final_sent
        and note_info["draft_held_by_note"]
        and has_any_draft_date
        and not note_conflict_resolved
    )

    delivery_note_conflict_owner: Optional[str] = None
    delivery_note_conflict_reason: Optional[str] = None
    excel_unconfirmed_draft_date: Optional[date] = None

    if delivery_note_conflict:
        excel_unconfirmed_draft_date = draft_delivered_date or ex_draft or sample.draft_report_date
        # Zero self-contradiction rule: never display delivered/verified while waiting for conflict confirmation
        draft_delivered = False
        draft_delivered_date = None
        draft_delivery_source = None

        raw_nk = norm_key(note_info["raw_note"])
        date_suffix = f" ({excel_unconfirmed_draft_date:%d.%m.%Y})" if excel_unconfirmed_draft_date else ""
        if payment_completed or (
            any(k in raw_nk for k in ("son duzenlemeler", "revizyon", "revision"))
            and "odeme" not in raw_nk
            and "payment" not in raw_nk
        ):
            delivery_note_conflict_owner = "SD_QA"
            delivery_note_conflict_reason = (
                f"Ödeme yapılmış; açık konu teknik revizyon ve taslak teslimi. "
                f"Excel U tarihi{date_suffix} ile kaynak notu çelişiyor — Çalışma Yöneticisi / QA teyidi bekleniyor."
            )
        else:
            delivery_note_conflict_owner = "SALES"
            delivery_note_conflict_reason = (
                f"Excel U taslak tarihi{date_suffix} ile kaynak notu çelişiyor — Satış teyidi bekleniyor."
            )

    # 2. Planned / committed draft due date (preserved alongside actual delivery for variance)
    draft_due_source: Optional[str] = rd.get("draft_due_source")
    if explicit_draft_due is not None:
        draft_due_date = explicit_draft_due
        draft_due_source = draft_due_source or "manual"
    elif delivery_note_conflict:
        draft_due_date = None
        draft_due_source = None
    elif not draft_delivered and ex_draft is not None and ex_draft > excel_cutoff and not date_check["has_inconsistency"]:
        draft_due_date = sample.draft_report_date or ex_draft
        draft_due_source = "excel"
    elif not draft_delivered and sample.draft_report_date is not None and not date_check["has_inconsistency"]:
        # Unconfirmed/planned target date saved on sample_record (never treated as delivered)
        draft_due_date = sample.draft_report_date
        draft_due_source = "excel" if ex_src else "system"
    elif (
        not draft_delivered
        and end_ref is not None
        and stored == "ONGOING"
        and (sample.glp_type or "GLP").upper() != "NON-GLP"
        and not date_check["end_before_start"]
        and not not_started_src
    ):
        draft_due_date = end_ref + timedelta(days=3 + q_days)
        draft_due_source = "system"
    else:
        draft_due_date = None
        draft_due_source = None

    draft_delivery_variance_days: Optional[int] = (
        (draft_delivered_date - draft_due_date).days
        if (draft_delivered and draft_delivered_date is not None and draft_due_date is not None)
        else None
    )
    draft_delivery_variance_label = format_draft_delivery_variance(draft_delivery_variance_days)

    draft_delivery_source_label: Optional[str] = None
    if draft_delivered:
        if draft_delivery_source == "user_confirmed":
            draft_delivery_source_label = "Kullanıcı teyidi"
        elif draft_delivery_source == "manual":
            draft_delivery_source_label = "Elle kaydedildi"
        elif draft_delivery_source == "excel" and note_info["draft_confirmed_by_note"]:
            draft_delivery_source_label = "Excel U + kaynak notu"
        elif draft_delivery_source == "excel":
            draft_delivery_source_label = "Excel U kaydı"
        else:
            draft_delivery_source_label = "İş akışı kaydı"

    source_note_excerpt = (
        note_info["raw_note"]
        if (
            note_info["raw_note"]
            and (
                final_payment_hold
                or delivery_note_conflict
                or note_info["draft_confirmed_by_note"]
                or note_conflict_resolved
            )
        )
        else None
    )

    draft_overdue = bool(
        not is_closed
        and not draft_delivered
        and not delivery_note_conflict
        and not step9_abroad
        and not date_check["has_inconsistency"]
        and draft_due_date is not None
        and draft_due_date < today
    )
    final_overdue = bool(
        not is_closed
        and not final_sent
        and not step11_abroad
        and final_due_date is not None
        and final_due_date < today
    )

    return {
        "draft_delivered": draft_delivered,
        "draft_delivered_date": draft_delivered_date,
        "draft_delivery_source": draft_delivery_source,
        "draft_delivery_source_label": draft_delivery_source_label,
        "draft_due_date": draft_due_date,
        "draft_due_source": draft_due_source,
        "draft_delivery_variance_days": draft_delivery_variance_days,
        "draft_delivery_variance_label": draft_delivery_variance_label,
        "draft_overdue": draft_overdue,
        "customer_approved": bool(cust["approved"]),
        "customer_approved_at": cust["approved_at"],
        "customer_approver_name": cust["approver_name"],
        "customer_approval_ref": cust["approval_ref"],
        "customer_approval_source": cust["source"],
        "final_payment_hold": final_payment_hold,
        "final_payment_hold_source": final_payment_hold_source,
        "final_payment_hold_note": rd.get("final_payment_hold_note"),
        "delivery_note_conflict": delivery_note_conflict,
        "delivery_note_conflict_owner": delivery_note_conflict_owner,
        "delivery_note_conflict_reason": delivery_note_conflict_reason,
        "excel_unconfirmed_draft_date": excel_unconfirmed_draft_date,
        "note_conflict_resolved": note_conflict_resolved,
        "note_conflict_confirmed_by": note_conflict_confirmed_by,
        "note_conflict_confirmed_at": note_conflict_confirmed_at,
        "source_note_excerpt": source_note_excerpt,
        "draft_confirmed_by_note": note_info["draft_confirmed_by_note"],
        "payment_completed": payment_completed,
        "has_date_inconsistency": date_check["has_inconsistency"],
        "date_inconsistency_warnings": date_check["warnings"],
        "final_sent": final_sent,
        "final_sent_date": final_sent_date,
        "final_delivery_source": final_delivery_source,
        "final_due_date": final_due_date,
        "final_overdue": final_overdue,
    }


def apply_sales_delivery_confirmation(
    db: Optional[Session],
    sample: SampleRecord,
    current_user: User,
    confirmation: Optional[str] = None,
    entry_date: Optional[date] = None,
    final_payment_hold: Optional[bool] = None,
    note: Optional[str] = None,
    today: Optional[date] = None,
) -> List[str]:
    """Record explicit Sales/user confirmation for draft delivery vs source-note conflict
    and/or final payment hold while preserving raw Excel text and existing delivery records."""
    today = today or facility_today()
    study = find_study(db, sample.study_code) if db is not None else None
    current_report = resolve_report_delivery_state(db, sample, study, today=today)
    wf = copy.deepcopy(sample.workflow or {})
    rd = dict(wf.get("_report_delivery") or {})
    now_iso = datetime.utcnow().isoformat(timespec="seconds")
    changed: List[str] = []

    mode = (confirmation or "").strip().lower()
    if mode:
        if mode not in ("draft_sent_final_payment_hold", "draft_sent_no_payment_hold", "draft_not_sent"):
            raise ValueError("Geçersiz teyit seçeneği.")
        if current_report.get("delivery_note_conflict_owner") == "SD_QA" and mode == "draft_sent_final_payment_hold":
            raise ValueError("Bu çalışmada ödeme tamamlanmış görünüyor; ödeme bekleme seçeneği uygulanamaz.")
        if mode in ("draft_sent_final_payment_hold", "draft_sent_no_payment_hold"):
            delivered_day = (
                entry_date
                or current_report["draft_delivered_date"]
                or current_report.get("excel_unconfirmed_draft_date")
                or sample.draft_report_date
                or today
            )
            if delivered_day > today:
                raise ValueError("İleri bir tarih gerçekleşen taslak teslimi olarak teyit edilemez.")
            existing_due = parse_date_any(rd.get("draft_due_date")) or (
                current_report["draft_due_date"] if not current_report["draft_delivered"] else None
            )
            if existing_due is not None and not rd.get("draft_due_date"):
                rd["draft_due_date"] = existing_due.isoformat()
                rd["draft_due_source"] = current_report.get("draft_due_source") or "system"
            rd["draft_delivered_date"] = delivered_day.isoformat()
            rd["draft_delivery_source"] = "user_confirmed"
            rd["final_payment_hold"] = mode == "draft_sent_final_payment_hold"
            rd["final_payment_hold_source"] = "user_confirmed"
            if note:
                rd["final_payment_hold_note"] = note.strip()
            rd["note_conflict_resolved"] = True
            rd["note_conflict_confirmed_by"] = current_user.full_name
            rd["note_conflict_confirmed_at"] = now_iso
            sample.draft_report_date = delivered_day
            wf9 = dict(wf.get("9") or {})
            wf9.pop("undone", None)
            wf9.update({"done": True, "done_by": current_user.full_name, "done_at": now_iso, "source": "user_confirmed"})
            wf["9"] = wf9
            changed.extend(["draft_delivered_date", "final_payment_hold", "note_conflict_resolved"])
        else:
            # draft_not_sent: keep any planned target, remove delivered flag, mark conflict resolved
            existing_due = entry_date or parse_date_any(rd.get("draft_due_date")) or current_report["draft_due_date"]
            rd.pop("draft_delivered_date", None)
            rd.pop("draft_delivery_source", None)
            if existing_due is not None:
                rd["draft_due_date"] = existing_due.isoformat()
                rd["draft_due_source"] = rd.get("draft_due_source") or "manual"
            if final_payment_hold is not None:
                rd["final_payment_hold"] = bool(final_payment_hold)
                rd["final_payment_hold_source"] = "user_confirmed"
            rd["note_conflict_resolved"] = True
            rd["note_conflict_confirmed_by"] = current_user.full_name
            rd["note_conflict_confirmed_at"] = now_iso
            wf["9"] = {"done": False, "undone": True, "confirmed_by": current_user.full_name, "confirmed_at": now_iso}
            sample.draft_report_date = existing_due
            changed.extend(["draft_delivered_date", "note_conflict_resolved"])
    elif final_payment_hold is not None:
        rd["final_payment_hold"] = bool(final_payment_hold)
        rd["final_payment_hold_source"] = "user_confirmed"
        if note:
            rd["final_payment_hold_note"] = note.strip()
        changed.append("final_payment_hold")

    wf["_report_delivery"] = rd
    sample.workflow = wf
    return changed


def apply_draft_report_date_update(
    db: Optional[Session],
    sample: SampleRecord,
    current_user: User,
    entry_date: date,
    entry_type: Optional[str],
    today: Optional[date] = None,
) -> List[str]:
    """Record either a Planned ('planned') or Actual ('actual') draft report submission date.
    - Preserves any existing planned target when recording actual delivery (so variance is visible).
    - Never auto-converts a saved planned target into actual delivery.
    - Requires explicit selection for today's date (and rejects missing/invalid type).
    - Allows saving a past date as 'planned' (target) as well as 'actual' (delivered).
    - Disallows future dates as 'actual'.
    """
    today = today or facility_today()
    kind = (entry_type or "").strip().lower()
    if kind not in ("planned", "actual"):
        if entry_date == today:
            raise ValueError("Bugünün tarihi için 'Planlanan gönderim' veya 'Gerçekleşen gönderim' seçimi zorunludur.")
        raise ValueError("Taslak rapor tarihi için 'Planlanan gönderim' veya 'Gerçekleşen gönderim' seçimi yapılmalıdır.")
    if kind == "actual" and entry_date > today:
        raise ValueError("İleri bir tarih gerçekleşen gönderim olarak kaydedilemez; lütfen 'Planlanan gönderim' seçin.")

    study = find_study(db, sample.study_code) if db is not None else None
    current_report = resolve_report_delivery_state(db, sample, study, today=today)
    wf = copy.deepcopy(sample.workflow or {})
    rd = dict(wf.get("_report_delivery") or {})
    now_iso = datetime.utcnow().isoformat(timespec="seconds")
    changed: List[str] = []

    if kind == "planned":
        # Preserve confirmed actual delivery if the record was already delivered (e.g. Excel 075/076)
        if current_report["draft_delivered"] and current_report["draft_delivered_date"] and not rd.get("draft_delivered_date"):
            rd["draft_delivered_date"] = current_report["draft_delivered_date"].isoformat()
            if current_report["draft_delivery_source"]:
                rd["draft_delivery_source"] = current_report["draft_delivery_source"]
        if rd.get("draft_due_date") != entry_date.isoformat() or rd.get("draft_due_source") != "manual":
            rd["draft_due_date"] = entry_date.isoformat()
            rd["draft_due_source"] = "manual"
            changed.append("draft_due_date")
        if not current_report["draft_delivered"]:
            sample.draft_report_date = entry_date
    else:
        # Preserve existing planned target date BEFORE storing actual delivery so late/early variance stays visible
        existing_due = parse_date_any(rd.get("draft_due_date")) or current_report["draft_due_date"]
        if existing_due is not None and not rd.get("draft_due_date"):
            rd["draft_due_date"] = existing_due.isoformat()
            rd["draft_due_source"] = current_report.get("draft_due_source") or "system"
        if rd.get("draft_delivered_date") != entry_date.isoformat() or rd.get("draft_delivery_source") != "manual":
            rd["draft_delivered_date"] = entry_date.isoformat()
            rd["draft_delivery_source"] = "manual"
            changed.append("draft_delivered_date")
        sample.draft_report_date = entry_date
        wf9 = dict(wf.get("9") or {})
        wf9.pop("undone", None)
        wf9.update({"done": True, "done_by": current_user.full_name, "done_at": now_iso, "source": "manual"})
        wf["9"] = wf9

    wf["_report_delivery"] = rd
    sample.workflow = wf
    return changed


def sync_replan_report_dates(
    db: Optional[Session],
    sample: SampleRecord,
    target_end_date: Optional[date],
    study: Optional[Study] = None,
) -> None:
    """Update draft target deadline on replanning without overwriting actual delivered/sent dates
    and without fabricating final report dispatch dates."""
    if target_end_date is None:
        return
    report = resolve_report_delivery_state(db, sample, study)
    wf = copy.deepcopy(sample.workflow or {})
    rd = dict(wf.get("_report_delivery") or {})
    anim_meta = classify_animal_consumable_status(sample.animal_consumable_status)
    q_days = 7 if anim_meta.get("requires_quarantine") else 0

    if not report["draft_delivered"]:
        if rd.get("draft_due_source") != "manual":
            rd["draft_due_date"] = (target_end_date + timedelta(days=3 + q_days)).isoformat()
            rd["draft_due_source"] = "replan"
    else:
        if report["draft_delivered_date"] and sample.draft_report_date != report["draft_delivered_date"]:
            sample.draft_report_date = report["draft_delivered_date"]
        if report["draft_delivered_date"] and not rd.get("draft_delivered_date"):
            rd["draft_delivered_date"] = report["draft_delivered_date"].isoformat()
            if report["draft_delivery_source"]:
                rd["draft_delivery_source"] = report["draft_delivery_source"]

    if report["final_sent"] and report["final_sent_date"]:
        sample.final_report_date = report["final_sent_date"]
        if not rd.get("final_sent_date"):
            rd["final_sent_date"] = report["final_sent_date"].isoformat()

    if rd:
        wf["_report_delivery"] = rd
        sample.workflow = wf


SPONSOR_AGREEMENT_CATALOG: Dict[str, Dict[str, Any]] = {
    "toxlab": {
        "agreement_date": date(2026, 7, 16),
        "person": "Pınar Erkekoğlu",
        "email": "pinartox@gmail.com",
        "items": (
            (("prp kit",), date(2026, 11, 10), None),
            (("prp syrnge", "prp syringe"), date(2026, 11, 10), None),
            (("fat processor",), date(2026, 11, 15), None),
            (("hydrogel",), date(2026, 11, 15), None),
        ),
    },
    "inovabella": {
        "agreement_date": date(2026, 7, 22),
        "person": "Fatma Sezer ŞENOL DENİZ",
        "email": "feseaser@gmail.com",
        "items": (
            (("inovaped",), date(2027, 1, 10), None),
        ),
    },
    "plastimed": {
        "agreement_date": date(2026, 6, 19),
        "person": "Cemre Nur EKİNLİ",
        "email": "cemre.ekinli@plasti-med.com.tr",
        "items": (
            (("bakteri viral", "hme filtre"), date(2026, 10, 28), None),
        ),
    },
    "elisa": {
        "agreement_date": date(2026, 6, 15),
        "person": "Nadir Akar",
        "email": "elisatibbi@gmail.com",
        "items": (
            (("caha",), date(2026, 12, 26), "İmplantasyon Hariç: 26.12.2026"),
            (("plla",), date(2026, 12, 26), "İmplantasyon Hariç: 26.12.2026"),
            (("ultra", "advanced"), date(2026, 10, 15), "İmplantasyon Hariç: 15.10.2026"),
            (("aqua",), date(2026, 10, 15), "İmplantasyon Hariç: 15.10.2026"),
            (("hpmc", "ophtalmic"), date(2026, 10, 30), "İmplantasyon Hariç: 30.10.2026"),
        ),
    },
    "merken": {
        "agreement_date": date(2026, 6, 15),
        "person": "Nadir Akar",
        "email": "elisatibbi@gmail.com",
        "items": (
            (("caha",), date(2026, 12, 26), "İmplantasyon Hariç: 26.12.2026"),
            (("plla",), date(2026, 12, 26), "İmplantasyon Hariç: 26.12.2026"),
            (("ultra", "advanced"), date(2026, 10, 15), "İmplantasyon Hariç: 15.10.2026"),
            (("aqua",), date(2026, 10, 15), "İmplantasyon Hariç: 15.10.2026"),
            (("hpmc", "ophtalmic"), date(2026, 10, 30), "İmplantasyon Hariç: 30.10.2026"),
        ),
    },
    "meditera": {
        "agreement_date": date(2026, 10, 2),
        "person": "Bora MALTEPE / Sinem KİRAZ",
        "email": "bora.maltepe@meditera.com.tr, sinem.kiraz@meditera.com.tr",
        "items": (
            (("povidon",), date(2026, 11, 10), None),
            (("chlorhexidal",), date(2026, 11, 10), None),
        ),
    },
    "medfors": {
        "agreement_date": date(2026, 8, 5),
        "person": "Barış ARSLAN",
        "email": "barisarslan@medforsfarma.com.tr",
        "items": (
            (("tetagil",), date(2026, 12, 13), None),
        ),
    },
    "alkan": {
        "agreement_date": date(2026, 5, 8),
        "person": "Tuna EROĞLU",
        "email": "tunaeroglu@forelli.com.tr",
        "items": (
            (("ayak giysisi",), date(2026, 12, 10), None),
        ),
    },
    "saniter": {
        "agreement_date": date(2026, 3, 17),
        "person": "Özge KOÇAK",
        "email": "ozge@incelermedikal.com",
        "items": (
            (("manson",), date(2026, 12, 10), None),
        ),
    },
    "forenscope": {
        "agreement_date": date(2026, 3, 17),
        "person": "Pelin Sayıtoğlu",
        "email": "pelinelifs.oglu@forenscope.com",
        "items": (
            (("forenscope", "fingerprint"), date(2026, 9, 30), None),
        ),
    },
    "disera": {
        "agreement_date": date(2026, 9, 15),
        "person": "Dilek BOSTANCIOĞLU",
        "email": "d.uzumcu@disera.com.tr",
        "items": (
            (("appearance", "citrate", "sodyum"), None, "Sarf malzeme bekleniyor"),
        ),
    },
}


def classify_animal_consumable_status(raw_status: Optional[str]) -> Dict[str, Any]:
    k = norm_key(raw_status)
    if not k or k == "-":
        return {
            "code": None,
            "badge": None,
            "requires_quarantine": False,
            "quarantine_days": 0,
        }
    if "sarf" in k and "bekleniyor" in k:
        return {
            "code": "CONSUMABLES_PENDING",
            "badge": "⚠️ Sarf Malzeme Bekleniyor",
            "requires_quarantine": False,
            "quarantine_days": 0,
        }
    if "karantina" in k:
        return {
            "code": "QUARANTINE",
            "badge": "Karantina (+7g)",
            "requires_quarantine": True,
            "quarantine_days": 7,
        }
    if "tekrar" in k:
        return {
            "code": "ANIMAL_REUSE",
            "badge": "Tekrar Kullanım (Vet/HADYEK)",
            "requires_quarantine": False,
            "quarantine_days": 0,
        }
    return {
        "code": "AVAILABLE",
        "badge": None,
        "requires_quarantine": False,
        "quarantine_days": 0,
    }


def _legacy_sponsor_category(f: Any) -> str:
    k = norm_key(f)
    for token, cat in (
        ("db medikal", "db"),
        ("disera", "disera"),
        ("saniter", "saniter"),
        ("inceler", "saniter"),
        ("alkan", "alkan"),
        ("medfors", "medfors"),
        ("inovabella", "inovabella"),
        ("elisa", "elisa"),
        ("toxlab", "toxlab"),
        ("t lab", "toxlab"),
        ("plasti", "plastimed"),
        ("meditera", "meditera"),
        ("forenscope", "forenscope"),
        ("acto", "acto"),
        ("merken", "merken"),
        ("turkuaz", "turkuaz"),
        ("burak", "burak"),
        ("global", "global"),
        ("biomeks", "biomeks"),
        ("inter", "inter"),
        ("tria", "tria"),
        ("sonomed", "sonomed"),
        ("aksu", "aksu"),
        ("ortosem", "ortosem"),
    ):
        if token in k:
            return cat
    return k.split()[0] if k else ""


def resolve_sponsor_agreement_info(sample: SampleRecord) -> Dict[str, Any]:
    """Read saved contracts and retain historical deadlines on previously imported records
    strictly within contract scope (no Manşon->Membrane leak, exclude 'İmplantasyon Hariç' on implantations)."""
    wf = dict(sample.workflow or {})
    stored_contract = wf.get("_contract") or {}
    ag_date = sample.study_agreement_date or parse_date_any(stored_contract.get("agreement_date"))
    commit_date = parse_date_any(stored_contract.get("commitment_date"))
    commit_note = stored_contract.get("commitment_note")
    person = stored_contract.get("person")
    email = stored_contract.get("email")

    fk = None
    excel_source = wf.get("_excel_source")
    if isinstance(excel_source, dict) and excel_source and excel_source.get("import_tool") != "import_study_status_once":
        for cand in (sample.billing_company, sample.sponsor_name):
            c_fk = _legacy_sponsor_category(cand)
            if c_fk in SPONSOR_AGREEMENT_CATALOG:
                fk = c_fk
                break
        if fk is None:
            item_k = norm_key(sample.test_item_name)
            if "merken" in item_k:
                fk = "elisa"
            elif "forenscope" in item_k:
                fk = "forenscope"

    matched_item = False
    if fk and fk in SPONSOR_AGREEMENT_CATALOG:
        cat = SPONSOR_AGREEMENT_CATALOG[fk]
        item_k = norm_key(sample.test_item_name)
        for tokens, dt, note in cat.get("items", ()):
            if any(tok in item_k for tok in tokens):
                matched_item = True
                if commit_date is None and dt is not None:
                    commit_date = dt
                if not commit_note and note:
                    commit_note = note
                break

        # Guard against mislinked legacy Excel agreement date on Inceler Medikal / Membrane
        # (Saniter Manşon contract 17.03.2026 applies only to Manşon, never Membrane).
        if fk == "saniter" and not matched_item and not stored_contract.get("agreement_date"):
            if ag_date == cat.get("agreement_date"):
                ag_date = None
        else:
            if ag_date is None:
                ag_date = cat.get("agreement_date")
            if not person:
                person = cat.get("person")
            if not email:
                email = cat.get("email")

    contract_commitment_excluded = False
    if _is_implantation_study(sample) and commit_note:
        cnk = norm_key(commit_note)
        if "implantasyon haric" in cnk or "excluding implantation" in cnk:
            commit_date = None
            contract_commitment_excluded = True

    return {
        "agreement_date": ag_date,
        "commitment_date": commit_date,
        "commitment_note": commit_note,
        "contract_commitment_excluded": contract_commitment_excluded,
        "person": person,
        "email": email,
    }


def compute_next_request_code(db: Session) -> str:
    """Allocate the next sequential TLP{YEAR}-{NNN} request code for the facility year."""
    year = str(facility_today().year)
    prefix = f"TLP{year}-"
    tlp_max = 0
    all_codes: List[str] = [
        code for row in db.query(SampleRecord.study_code, SampleRecord.intake_request_code).all()
        for code in row if code
    ]
    all_codes.extend(
        code for row in db.query(Study.study_code, Study.request_study_code).all()
        for code in row if code
    )
    for raw in all_codes:
        c = str(raw).strip().upper()
        if c.startswith(prefix) and c[len(prefix):].isdigit():
            tlp_max = max(tlp_max, int(c[len(prefix):]))
    return f"{prefix}{tlp_max + 1:03d}"


def compute_next_study_codes(db: Session) -> Dict[str, str]:
    """Allocate within the existing GLP and non-GLP request series for the facility year."""
    year = str(facility_today().year)
    glp_prefix = f"GLP{year}-"
    glp_max = 0
    nglp_max = 0
    all_codes: List[str] = [
        code
        for row in db.query(SampleRecord.study_code, SampleRecord.official_study_code).all()
        for code in row
        if code
    ]
    all_codes.extend(
        code
        for row in db.query(Study.study_code, Study.official_study_code).all()
        for code in row
        if code
    )
    for raw in all_codes:
        c = str(raw).strip().upper()
        if c.startswith(glp_prefix) and c[len(glp_prefix):].isdigit():
            glp_max = max(glp_max, int(c[len(glp_prefix):]))
        elif "NGLP" in c and year in c:
            for suffix in re.findall(r"\d+", c.split(year, 1)[1]):
                nglp_max = max(nglp_max, int(suffix))
    return {
        "next_glp_code": f"{glp_prefix}{glp_max + 1:03d}",
        "next_non_glp_code": f"NGLP-{year}-{nglp_max + 1:03d}",
    }


def require_official_study_code(sample: SampleRecord) -> None:
    if sample.study_code_pending:
        raise PermissionError("Önce Test Birim Yöneticisi çalışma kodunu atamalıdır.")


def _sample_created_on(sample: SampleRecord) -> Optional[str]:
    created_at = sample.created_at
    if created_at is None:
        return None
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return created_at.astimezone(FACILITY_TZ).date().isoformat()


def build_stepper(
    sample: SampleRecord, study: Optional[Study], has_schedule: bool, perms: Dict[str, Any],
    today: Optional[date] = None,
    report_state: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    today = today or facility_today()
    wf = _wf(sample)
    if sample.parent_sample is not None:
        wf = {**wf, **{str(no): _wf(sample.parent_sample).get(str(no), {}) for no in REQUEST_SHARED_STEPS}}
    report = report_state or resolve_report_delivery_state(None, sample, study, today=today)
    start, end = sample.planned_start, sample.planned_end
    from app.services.protocol_registry import resolve_protocol

    stepper_proto_code = (
        (study.template_code if study is not None and study.template_code else None)
        or sample.template_code
        or infer_template_code(sample.requested_analysis)
    )
    try:
        stepper_proto = resolve_protocol(stepper_proto_code) if stepper_proto_code else resolve_protocol(None)
    except Exception:
        stepper_proto = resolve_protocol(None)
    is_in_vitro_no_animals = not bool(stepper_proto.capabilities.get("uses_animals", True))

    out: List[Dict[str, Any]] = []
    for sd in WORKFLOW_STEPS:
        no, st = sd["no"], wf.get(str(sd["no"]), {})
        done, done_at, done_by, due = False, st.get("done_at"), st.get("done_by"), None
        marker = st.get("marker")
        abroad = bool(st.get("abroad") or marker == "yurt dışı")
        extra: Dict[str, Any] = {}
        if marker:
            extra["marker"] = marker
        if abroad:
            extra["abroad"] = True
        if no in (2, 3) and (is_in_vitro_no_animals or (sample.glp_type or "").upper() == "NON-GLP"):
            extra["not_applicable"] = True
            extra["status_note"] = (
                "Non-GLP çalışma — hayvan/etik kurul adımı uygulanmaz"
                if (sample.glp_type or "").upper() == "NON-GLP"
                else "In Vitro çalışma — hayvan/etik kurul adımı uygulanmaz"
            )
        if no == 3:
            is_bogus_excel_expected = bool(
                st.get("source") == "excel"
                and marker == "+"
                and not st.get("animal_tracking")
                and (sample.stored_status or "").upper() == "EXPECTED"
                and sample.animal_procurement_date is None
                and (not sample.animal_consumable_status or sample.animal_consumable_status.strip() in ("", "-"))
            )
            if is_bogus_excel_expected:
                done = False
                extra.pop("marker", None)
                extra.pop("source", None)
            else:
                done = bool(st.get("done") or marker == "+")
            extra["order_defaults"] = {"order_date": today.isoformat(), "estimated_delivery_days": 15}
            extra["animal_order"] = st if st.get("animal_tracking") is True else None
            if st.get("animal_tracking"):
                done = bool(st.get("received_date"))
                extra["animal_status"] = ("Kabul Edildi" if done else "Sipariş Verildi — Teslim Bekleniyor" if st.get("order_date") else "Sipariş Bekleniyor")
        elif no == 4:
            if sample.lab_arrival_date:
                done, done_at, done_by = True, sample.lab_arrival_date.isoformat(), "TRM Kabul"
                due = sample.lab_arrival_date
            else:
                done = bool(st.get("done") or marker == "+")
                due = sample.expected_arrival_date
        elif no == 5:
            done = bool(has_schedule or st.get("done") or marker == "+")
            due = start
            done_by = done_by or ("Sistem (otomatik takvim)" if has_schedule else None)
        elif no == 6 or no == 11:
            ap = st.get("approvals") or {}
            if no == 11:
                done = bool(report["final_sent"])
                done_at = report["final_sent_date"].isoformat() if report["final_sent_date"] else done_at
                if done and report["final_delivery_source"] == "excel":
                    done_by = done_by or "Excel kaydı (doğrulandı)"
                    if extra.get("marker") == "-":
                        extra.pop("marker", None)
                due = report["final_due_date"]
            else:
                done = bool(_approvals_done(st) or st.get("done") or marker == "+")
                due = start
            step_sign_allowed = (
                bool(stepper_proto.capabilities.get("sample_workflow_final_sign", True))
                if no == 11
                else bool(stepper_proto.capabilities.get("sample_workflow_plan_sign", True))
            )
            if not step_sign_allowed and not done:
                extra["status_note"] = (
                    "Bu protokol için onay adımları GLP Çalışmaları → Onaylar sekmesinden izlenir (teyit bekleyen taslak/hazır değil durumu)."
                    if no == 6
                    else "Bu protokol için final rapor serbest bırakma ve gönderim onayı henüz açılmamıştır."
                )
            extra["approvals"] = [
                {
                    "key": k,
                    "label": v["label"],
                    "full": v["full"],
                    "signed": k in ap,
                    "by": (ap.get(k) or {}).get("by"),
                    "at": (ap.get(k) or {}).get("at"),
                    "signed_on": approval_facility_date(ap.get(k)),
                    "can_sign": step_sign_allowed and (k in perms["approval_roles"]),
                }
                for k, v in APPROVAL_ROLES.items()
            ]
        elif no == 7:
            due = start
            if marker == "+":
                done = True
            elif marker == "-" and (sample.stored_status or "").upper() in ("EXPECTED", "PLANNED"):
                done = False
            else:
                done = bool((start and start <= today and (sample.stored_status or "").upper() not in ("EXPECTED", "PLANNED")) or st.get("done"))
            done_at = done_at or (start.isoformat() if done and start else None)
        elif no == 8:
            due = end
            if marker == "+":
                done = True
            elif marker == "-" and (sample.stored_status or "").upper() in ("EXPECTED", "PLANNED"):
                done = False
            else:
                done = bool((end and end <= today and (sample.stored_status or "").upper() not in ("EXPECTED", "PLANNED")) or st.get("done"))
            done_at = done_at or (end.isoformat() if done and end else None)
        elif no == 9:
            done = bool(report["draft_delivered"])
            due = report["draft_due_date"]
            if report["delivery_note_conflict"]:
                done = False
                due = None
                done_at = None
                done_by = None
                extra.pop("marker", None)
                unconf_dt = report.get("excel_unconfirmed_draft_date")
                owner_lbl = "ÇY / QA" if report.get("delivery_note_conflict_owner") == "SD_QA" else "Satış"
                extra["status_note"] = (
                    f"Teyit bekliyor{f' · Excel U: {unconf_dt:%d.%m.%Y}' if unconf_dt else ''} ({owner_lbl} teyidi gerekli)"
                )
            elif done:
                done_at = report["draft_delivered_date"].isoformat() if report["draft_delivered_date"] else done_at
                done_by = done_by or report.get("draft_delivery_source_label") or "Excel U kaydı"
                if report["draft_delivery_source"]:
                    extra["source"] = report["draft_delivery_source"]
                if extra.get("marker") == "-":
                    extra.pop("marker", None)
        elif no == 10:
            step10_undone = bool(st.get("undone") is True)
            done = bool(not step10_undone and (st.get("done") or marker == "+" or report.get("payment_completed")))
            if done and report.get("payment_completed") and not done_by:
                done_by = "Ödeme durumu (Ödeme yapıldı.)"
            if sample.payment_status:
                extra["payment_status"] = sample.payment_status
        else:
            done = bool(st.get("done") or marker == "+")
        if done and extra.get("marker") == "-":
            extra.pop("marker", None)
        if st.get("source") == "excel" and no not in (3, 7, 8, 9, 10, 11):
            done_at, done_by = st.get("done_at"), st.get("done_by")
            extra["source"] = "excel"
        step_overdue = (
            report["draft_overdue"] if no == 9 else (report["final_overdue"] if no == 11 else False)
        )
        can_edit_step = (
            no in perms["workflow_steps"]
            and sd["kind"] in ("manual", "auto_or_manual")
            and not (no == 4 and bool(sample.lab_arrival_date))
            and not (no == 9 and report["delivery_note_conflict"])
            and not (no == 9 and done and report["draft_delivery_source"] == "excel")
        )
        out.append(
            {
                "no": no,
                "title": sd["title"],
                "owner": sd["owner"],
                "kind": sd["kind"],
                "done": done,
                "done_at": done_at,
                "done_by": done_by,
                "due_date": due.isoformat() if due else None,
                "overdue": bool(step_overdue),
                "can_edit": can_edit_step,
                **extra,
            }
        )
    current_set = False
    for s in out:
        if s.get("abroad"):
            s["state"] = "abroad"
        elif s["done"]:
            s["state"] = "done"
        elif not current_set:
            s["state"] = "current"
            current_set = True
        else:
            s["state"] = "pending"
    return out


def clear_manual_status_override(sample: SampleRecord) -> None:
    wf = copy.deepcopy(sample.workflow or {})
    if "_manual_status_override" in wf:
        wf.pop("_manual_status_override", None)
        sample.workflow = wf


MANUAL_SAMPLE_STATUS_CHOICES: Tuple[str, ...] = (
    "Bekleniyor",
    "Edirne'de teslim alındı",
    "Kabul edildi",
    "Reddedildi",
)

_MANUAL_SAMPLE_STATUS_LOOKUP: Dict[str, str] = {
    v.lower(): v for v in MANUAL_SAMPLE_STATUS_CHOICES
}


def apply_manual_sample_status_override(
    sample: SampleRecord,
    new_sample_status: str,
) -> Tuple[str, str]:
    """Explicit SYSADMIN override of SampleRecord.sample_status (Numune sütunu).
    Never alters historical arrival dates or raw Excel notes.
    Returns (old_sample_status_label, canonical_new_sample_status).
    """
    raw = (new_sample_status or "").strip()
    canonical = _MANUAL_SAMPLE_STATUS_LOOKUP.get(raw.lower())
    if not canonical:
        raise ValueError(
            f"Geçersiz numune durumu: '{new_sample_status}'. "
            f"Geçerli değerler: {', '.join(MANUAL_SAMPLE_STATUS_CHOICES)}"
        )
    old_val = (sample.sample_status or "").strip() or "Bekleniyor"
    sample.sample_status = canonical
    return old_val, canonical


def apply_manual_status_override(
    sample: SampleRecord,
    new_status: str,
    actor: User,
    reason: Optional[str] = None,
    *,
    prev_effective_status: Optional[str] = None,
) -> Tuple[str, str]:
    """Explicit SYSADMIN manual status override persisted in workflow['_manual_status_override'].
    Never alters historical dates or raw Excel notes.
    Returns (old_effective_or_stored_status, normalized_new_status).
    """
    target = (new_status or "").strip().upper()
    if target not in MANUAL_STATUS_CHOICES:
        raise ValueError(f"Geçersiz durum: {new_status}. Geçerli değerler: {', '.join(MANUAL_STATUS_CHOICES)}")
    old_status = (prev_effective_status or sample.stored_status or "").strip().upper() or "EXPECTED"
    wf = copy.deepcopy(sample.workflow or {})
    wf["_manual_status_override"] = {
        "status": target,
        "by": actor.full_name,
        "by_username": actor.username,
        "at": datetime.utcnow().isoformat(timespec="seconds"),
        "reason": (reason or "").strip() or None,
    }
    sample.workflow = wf
    sample.stored_status = target
    return old_status, target


def effective_status(
    sample: SampleRecord,
    stepper: List[Dict[str, Any]],
    today: Optional[date] = None,
    study: Optional[Study] = None,
    report_state: Optional[Dict[str, Any]] = None,
) -> str:
    today = today or facility_today()
    wf = sample.workflow or {}
    manual_ov = wf.get("_manual_status_override") if isinstance(wf, dict) else None
    if isinstance(manual_ov, dict):
        ov_status = str(manual_ov.get("status") or "").strip().upper()
        if ov_status in MANUAL_STATUS_CHOICES:
            return ov_status

    stored = (sample.stored_status or "").upper()
    if stored == "CANCELLED":
        return "CANCELLED"
    final_done = next((s["done"] for s in stepper if s["no"] == 11), False)
    if final_done or stored == "COMPLETED":
        return "COMPLETED"
    if stored == "REPORTING" or (study is not None and study.status == StudyStatus.REPORTING):
        return "REPORTING"

    if sample.raw_status_text and stored in ("EXPECTED", "PLANNED", "ONGOING", "REPORTING", "COMPLETED"):
        base = stored
    elif stored == "EXPECTED" and not sample.lab_arrival_date and not (sample.sample_status or "").lower().startswith("kabul"):
        base = "EXPECTED"
    elif stored == "ONGOING" or (sample.planned_start and sample.planned_start <= today):
        base = "ONGOING"
    elif sample.planned_start or stored == "PLANNED" or sample.lab_arrival_date or (sample.sample_status or "").lower().startswith("kabul"):
        base = "PLANNED"
    else:
        base = "EXPECTED"

    if isinstance(report_state, dict):
        explicit_reporting = bool(
            report_state.get("delivery_note_conflict")
            or (report_state.get("draft_delivered") and not report_state.get("final_sent"))
        )
        if explicit_reporting:
            return "REPORTING"
        if base == "ONGOING":
            end_ref = sample.experiment_end_date or sample.planned_end
            if end_ref and end_ref < today and not report_state.get("has_date_inconsistency"):
                return "REPORTING"

    return base


def overdue_reasons(sample: SampleRecord, status: str, stepper: List[Dict[str, Any]], today: Optional[date] = None) -> List[str]:
    today = today or facility_today()
    reasons: List[str] = []
    if status in ("COMPLETED", "CANCELLED"):
        return reasons
    if status == "EXPECTED" and sample.expected_arrival_date and sample.expected_arrival_date < today:
        reasons.append(f"Beklenen numune geliş tarihi geçti ({sample.expected_arrival_date:%d.%m.%Y})")
    for s in stepper:
        if s["no"] == 9 and s["overdue"]:
            reasons.append(f"Taslak rapor gecikti (son tarih {date.fromisoformat(s['due_date']):%d.%m.%Y})")
        if s["no"] == 11 and s["overdue"]:
            reasons.append(f"Final rapor gecikti (son tarih {date.fromisoformat(s['due_date']):%d.%m.%Y})")
    return reasons


def serialize_sample(
    db: Session,
    s: SampleRecord,
    perms: Dict[str, Any],
    all_samples: Optional[List[SampleRecord]] = None,
    detailed: bool = True,
    sync_schedule_dates: bool = True,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    today = today or facility_today()
    study = find_study(db, s.study_code)
    has_schedule = _study_has_steps(db, study)
    if has_schedule and sync_schedule_dates:
        sync_dates_from_study(db, s, study)
    report = resolve_report_delivery_state(db, s, study, today=today)
    stepper = build_stepper(s, study, has_schedule, perms, today=today, report_state=report)
    status = effective_status(s, stepper, today=today, study=study, report_state=report)
    reasons = overdue_reasons(s, status, stepper, today=today)
    end = s.planned_end

    anim_info = classify_animal_consumable_status(s.animal_consumable_status)
    q_days = anim_info["quarantine_days"]
    tpl_code = resolve_template_code(s.template_code) or infer_template_code(s.requested_analysis) or DEFAULT_TEMPLATE_CODE
    tpl = TEMPLATES.get(tpl_code) or TEMPLATES[DEFAULT_TEMPLATE_CODE]
    effective_tat_days = tpl.tat_with_quarantine_days if anim_info["requires_quarantine"] else tpl.tat_without_quarantine_days

    draft_dt = report["draft_delivered_date"]
    draft_due_dt = report["draft_due_date"]
    final_dt = report["final_sent_date"]
    final_due_dt = report["final_due_date"]

    ongoing_phase = None
    ongoing_phase_label = None
    if status in ("ONGOING", "REPORTING"):
        if report["delivery_note_conflict"]:
            ongoing_phase = "CONFIRMATION_PENDING"
            ongoing_phase_label = (
                "ÇY / QA teyidi bekleniyor"
                if report.get("delivery_note_conflict_owner") == "SD_QA"
                else "Satış teyidi bekleniyor"
            )
        elif report["draft_delivered"] and not report["final_sent"]:
            if report["customer_approved"]:
                ongoing_phase = "CUSTOMER_APPROVED"
                ongoing_phase_label = "Müşteri onayladı · Final bekleniyor"
            else:
                ongoing_phase = "CUSTOMER_REVIEW"
                ongoing_phase_label = "Müşteri incelemesinde"
        elif status == "REPORTING" or (study is not None and study.status == StudyStatus.REPORTING):
            ongoing_phase = "IN_REPORTING_QA"
            ongoing_phase_label = "Rapor Aşamasında"
        else:
            end_ref = s.experiment_end_date or s.planned_end
            if end_ref and end_ref < today and not report["has_date_inconsistency"]:
                ongoing_phase = "IN_REPORTING_QA"
                ongoing_phase_label = "Rapor / QA Bekliyor"
            else:
                ongoing_phase = "IN_EXPERIMENT"
                ongoing_phase_label = "Deney Sürüyor"

    is_draft_report_overdue = bool(
        status not in ("COMPLETED", "CANCELLED") and report["draft_overdue"]
    )

    sp_info = resolve_sponsor_agreement_info(s)
    ag_dt = sp_info["agreement_date"]
    commit_dt = sp_info["commitment_date"]
    commit_note = sp_info["commitment_note"]
    contract_commitment_excluded = bool(sp_info.get("contract_commitment_excluded"))

    contract_deadline_status: Optional[str] = None
    is_contract_deadline_exceeded = False
    contract_deadline_passed_while_payment_hold = False
    if status not in ("COMPLETED", "CANCELLED") and commit_dt is not None:
        draft_breached_commit = bool(
            (draft_dt is not None and draft_dt > commit_dt)
            or (draft_due_dt is not None and not report["draft_delivered"] and draft_due_dt > commit_dt)
            or (final_dt is not None and final_dt > commit_dt)
        )
        date_passed = bool(today > commit_dt)
        if draft_breached_commit:
            contract_deadline_status = "EXCEEDED"
            is_contract_deadline_exceeded = True
        elif date_passed:
            if report["final_payment_hold"] and report["draft_delivered"]:
                contract_deadline_status = "PASSED_WHILE_AWAITING_PAYMENT"
                contract_deadline_passed_while_payment_hold = True
            else:
                contract_deadline_status = "EXCEEDED"
                is_contract_deadline_exceeded = True
        else:
            contract_deadline_status = "ON_TRACK"

    if is_contract_deadline_exceeded:
        msg = f"Sözleşme termini aşılıyor (Taahhüt: {commit_dt:%d.%m.%Y})"
        if msg not in reasons:
            reasons.append(msg)

    related: List[Dict[str, Any]] = []
    if s.test_item_code:
        pool = all_samples if all_samples is not None else db.query(SampleRecord).filter(
            SampleRecord.test_item_code == s.test_item_code, SampleRecord.parent_sample_id.is_(None)
        ).all()
        for o in pool:
            if o.id not in (s.id, s.parent_sample_id) and (o.test_item_code or "").strip().lower() == s.test_item_code.strip().lower():
                related.append({"id": o.id, "study_code": o.study_code, "requested_analysis": o.requested_analysis})
    sd_user = match_study_director(db, s.study_director_name, include_inactive=True)

    contacts_out = list(s.contacts or [])
    if not contacts_out and (sp_info["person"] or sp_info["email"]):
        contacts_out = [{"name": sp_info["person"] or "", "email": sp_info["email"] or ""}]

    from app.services.protocol_registry import build_readiness_payload, resolve_protocol

    resolved_proto_code = (
        (study.template_code if study is not None and study.template_code else None)
        or s.template_code
        or infer_template_code(s.requested_analysis)
    )
    resolved_proto_ver = (study.template_version if study is not None else None) or s.template_version
    try:
        proto_readiness = (
            build_readiness_payload(resolved_proto_code, template_version=resolved_proto_ver)
            if resolved_proto_code
            else None
        )
    except Exception:
        proto_readiness = None

    data = {
        "id": s.id,
        "serial_no": s.serial_no,
        "glp_type": s.glp_type or "GLP",
        "test_laboratory": s.test_laboratory,
        "study_code": s.study_code,
        "display_study_code": s.display_study_code,
        "request_code": s.request_code,
        "official_study_code": s.official_study_code or (None if s.needs_official_code else s.display_study_code),
        "study_code_pending": s.study_code_pending,
        "created_on": _sample_created_on(s),
        "parent_sample_id": s.parent_sample_id,
        "template_code": s.template_code,
        "template_version": resolved_proto_ver or (proto_readiness["template_version"] if proto_readiness else None),
        "protocol_readiness": proto_readiness,
        "requested_analysis": s.requested_analysis,
        "test_item_name": s.test_item_name,
        "billing_company": s.billing_company,
        "sponsor_name": s.sponsor_name,
        "sponsor_address": s.sponsor_address,
        "contacts": contacts_out,
        "quote_no": s.quote_no,
        "quote_id": s.quote_id,
        "quote_sample_index": s.quote_sample_index,
        "sales_manager": s.sales_manager,
        "study_note": s.study_note,
        "study_agreement_date": ag_dt.isoformat() if ag_dt else None,
        "contract_commitment_date": commit_dt.isoformat() if commit_dt else None,
        "contract_commitment_note": commit_note,
        "contract_commitment_excluded": contract_commitment_excluded,
        "contract_deadline_status": contract_deadline_status,
        "contract_deadline_passed_while_payment_hold": contract_deadline_passed_while_payment_hold,
        "is_contract_deadline_exceeded": is_contract_deadline_exceeded,
        "date_inconsistency_warnings": report["date_inconsistency_warnings"],
        "expected_arrival_date": s.expected_arrival_date.isoformat() if s.expected_arrival_date else None,
        "sample_status": s.sample_status,
        "test_item_code": s.test_item_code,
        "istanbul_arrival_date": s.istanbul_arrival_date.isoformat() if s.istanbul_arrival_date else None,
        "lab_arrival_date": s.lab_arrival_date.isoformat() if s.lab_arrival_date else None,
        "received_quantity": s.received_quantity,
        "animal_consumable_status": s.animal_consumable_status,
        "animal_status_code": anim_info["code"],
        "animal_status_badge": anim_info["badge"],
        "requires_quarantine": anim_info["requires_quarantine"],
        "quarantine_days": q_days,
        "effective_tat_days": effective_tat_days,
        "animal_procurement_date": s.animal_procurement_date.isoformat() if s.animal_procurement_date else None,
        "lot_no": s.lot_no,
        "expiry_date": s.expiry_date,
        "storage_condition": s.storage_condition,
        "sample_note": s.sample_note,
        "manufacture_date": s.manufacture_date,
        "extraction_polar_solvent": s.extraction_polar_solvent,
        "extraction_non_polar_solvent": s.extraction_non_polar_solvent,
        "extraction_polar": s.extraction_polar,
        "extraction_non_polar": s.extraction_non_polar,
        "document_autofill": s.document_autofill,
        "study_director_name": s.study_director_name,
        "study_director_id": sd_user.id if sd_user else None,
        "payment_status": s.payment_status,
        "raw_status_text": s.raw_status_text,
        "status": status,
        "status_label": STATUS_LABELS[status],
        "manual_status_override": (s.workflow or {}).get("_manual_status_override") if isinstance(s.workflow, dict) else None,
        "ongoing_phase": ongoing_phase,
        "ongoing_phase_label": ongoing_phase_label,
        "is_draft_report_overdue": is_draft_report_overdue,
        "scheduled": has_schedule,
        "legacy_archive": bool((s.workflow or {}).get("_legacy_archive")),
        "legacy_ongoing": bool((s.workflow or {}).get("_legacy_ongoing")),
        "lab_rev02_enforced": bool(((s.workflow or {}).get("lab_rev02") or {}).get("enforced")),
        "study": (
            {
                "id": study.id,
                "status": study.status.value,
                "has_schedule": has_schedule,
                "export_study_code": study.export_study_code,
                "template_code": study.template_code,
                "template_version": study.template_version,
                "schedule_review": (
                    study.dossier_metadata.get("schedule_review")
                    if isinstance(study.dossier_metadata, dict)
                    else None
                ),
            }
            if study is not None
            else None
        ),
        "dates": {
            "start": s.planned_start.isoformat() if s.planned_start else None,
            "end": end.isoformat() if end else None,
            "experiment_start": s.experiment_start_date.isoformat() if s.experiment_start_date else None,
            "experiment_end": s.experiment_end_date.isoformat() if s.experiment_end_date else None,
            "draft_report": draft_dt.isoformat() if draft_dt else None,
            "draft_due": draft_due_dt.isoformat() if draft_due_dt else None,
            "final_report": final_dt.isoformat() if final_dt else None,
            "final_due": final_due_dt.isoformat() if final_due_dt else None,
        },
        "report_status": {
            "draft_delivered": report["draft_delivered"],
            "draft_delivered_date": draft_dt.isoformat() if draft_dt else None,
            "draft_delivery_source": report["draft_delivery_source"],
            "draft_delivery_source_label": report["draft_delivery_source_label"],
            "draft_due_date": draft_due_dt.isoformat() if draft_due_dt else None,
            "draft_due_source": report.get("draft_due_source"),
            "draft_delivery_variance_days": report.get("draft_delivery_variance_days"),
            "draft_delivery_variance_label": report.get("draft_delivery_variance_label"),
            "is_draft_overdue": is_draft_report_overdue,
            "customer_approved": report["customer_approved"],
            "customer_approved_at": report["customer_approved_at"].isoformat() if report["customer_approved_at"] else None,
            "customer_approver_name": report["customer_approver_name"],
            "customer_approval_ref": report["customer_approval_ref"],
            "final_payment_hold": report["final_payment_hold"],
            "final_payment_hold_source": report["final_payment_hold_source"],
            "final_payment_hold_note": report["final_payment_hold_note"],
            "delivery_note_conflict": report["delivery_note_conflict"],
            "delivery_note_conflict_owner": report["delivery_note_conflict_owner"],
            "delivery_note_conflict_reason": report["delivery_note_conflict_reason"],
            "excel_unconfirmed_draft_date": (
                report["excel_unconfirmed_draft_date"].isoformat()
                if report.get("excel_unconfirmed_draft_date")
                else None
            ),
            "note_conflict_resolved": report["note_conflict_resolved"],
            "note_conflict_confirmed_by": report["note_conflict_confirmed_by"],
            "note_conflict_confirmed_at": report["note_conflict_confirmed_at"],
            "source_note_excerpt": report["source_note_excerpt"],
            "draft_confirmed_by_note": report["draft_confirmed_by_note"],
            "date_inconsistency_warnings": report["date_inconsistency_warnings"],
            "final_sent": report["final_sent"],
            "final_sent_date": final_dt.isoformat() if final_dt else None,
            "final_delivery_source": report["final_delivery_source"],
            "final_due_date": final_due_dt.isoformat() if final_due_dt else None,
            "is_final_overdue": report["final_overdue"],
        },
        "reference_today": today.isoformat(),
        "auto_schedule_notice": s.auto_schedule_notice,
        "overdue_reasons": reasons,
        "is_overdue": bool(reasons),
        "related": related,
        "progress": sum(1 for st in stepper if st["done"]),
        "abroad_steps": sum(1 for st in stepper if st.get("abroad")),
    }
    if detailed:
        data["workflow"] = stepper
    else:
        data["workflow_progress"] = {
            "done": data["progress"],
            "total": len(stepper),
            "abroad": data["abroad_steps"],
        }
    return data


def apply_request_summary(parent, children):
    if parent["status"] == "CANCELLED":
        return
    tests = children if parent["request_only"] else [dict(parent), *children]
    if parent.get("manual_status_override"):
        if parent["status"] == "COMPLETED":
            return
        if parent["request_only"]:
            parent["scheduled"] = all(test["scheduled"] or test["status"] in ("COMPLETED", "CANCELLED") for test in tests)
        parent["report_status"]["is_draft_overdue"] = any(test["report_status"]["is_draft_overdue"] for test in tests)
        parent["is_draft_report_overdue"] = parent["report_status"]["is_draft_overdue"]
        parent["overdue_reasons"] = list(dict.fromkeys(reason for test in tests for reason in test.get("overdue_reasons", [])))
        parent["is_overdue"] = any(test.get("is_overdue") for test in tests)
        return
    statuses = {test["status"] for test in tests}
    status = next(state for state in ("ONGOING", "REPORTING", "PLANNED", "EXPECTED", "COMPLETED", "CANCELLED") if state in statuses)
    parent["status"] = status
    parent["status_label"] = STATUS_LABELS[status]
    if parent["request_only"]:
        parent["scheduled"] = all(test["scheduled"] or test["status"] in ("COMPLETED", "CANCELLED") for test in tests)
    phases = {test.get("ongoing_phase"): test for test in tests if test["status"] in ("ONGOING", "REPORTING")}
    phase = next(
        (phases[key] for key in ("IN_EXPERIMENT", "IN_REPORTING_QA", "CONFIRMATION_PENDING", "CUSTOMER_REVIEW", "CUSTOMER_APPROVED")
         if key in phases), {},
    )
    parent["ongoing_phase"] = phase.get("ongoing_phase")
    parent["ongoing_phase_label"] = phase.get("ongoing_phase_label")
    parent["report_status"]["is_draft_overdue"] = any(test["report_status"]["is_draft_overdue"] for test in tests)
    parent["is_draft_report_overdue"] = parent["report_status"]["is_draft_overdue"]
    parent["overdue_reasons"] = list(dict.fromkeys(reason for test in tests for reason in test.get("overdue_reasons", [])))
    parent["is_overdue"] = any(test.get("is_overdue") for test in tests)


def build_summary(items: List[Dict[str, Any]], db: Optional[Session] = None) -> Dict[str, Any]:
    open_items = [i for i in items if i["status"] not in ("COMPLETED", "CANCELLED")]
    sd_counts: Dict[str, int] = {}
    for i in open_items:
        name = (i.get("study_director_name") or "").strip() or "Atanmamış"
        sd_counts[name] = sd_counts.get(name, 0) + 1
    burcu_lbl = "Burcu DİGER KULAKSIZ" if "Burcu DİGER KULAKSIZ" in sd_counts and "Burcu DİGER KULAK" not in sd_counts else "Burcu DİGER KULAK"
    preferred = ["Ezgi Nur AKIN", "Ayşe Özgür", burcu_lbl, "Atanmamış"]
    ordered = [{"name": n, "open_count": sd_counts.get(n, 0)} for n in preferred]
    ordered += [{"name": n, "open_count": c} for n, c in sd_counts.items() if n not in preferred]

    year = str(facility_today().year)
    tlp_prefix = f"TLP{year}-"
    tlp_max = 0
    glp_max = 0
    nglp_max = 0
    for i in items:
        req = str(i.get("request_code") or i.get("study_code") or "").strip().upper()
        if req.startswith(tlp_prefix) and req[len(tlp_prefix):].isdigit():
            tlp_max = max(tlp_max, int(req[len(tlp_prefix):]))
        for raw_code in (i.get("study_code"), i.get("official_study_code")):
            c = str(raw_code or "").strip().upper()
            if c.startswith("GLP2026-"):
                tail = c.split("GLP2026-", 1)[1]
                if re.match(r"^\d{1,3}$", tail):
                    n = int(tail)
                    if 1 <= n <= 150 and n > glp_max:
                        glp_max = n
            elif "NGLP" in c and "2026" in c:
                after_yr = c.split("2026", 1)[1]
                for m_num in re.findall(r"\d{1,3}", after_yr):
                    n = int(m_num)
                    if 1 <= n <= 150 and n > nglp_max:
                        nglp_max = n

    return {
        "expected": sum(1 for i in items if i["status"] == "EXPECTED"),
        "planned": sum(1 for i in items if i["status"] == "PLANNED"),
        "planned_unscheduled": sum(1 for i in items if i["status"] == "PLANNED" and not i["scheduled"]),
        "ongoing": sum(1 for i in items if i["status"] == "ONGOING"),
        "reporting": sum(1 for i in items if i["status"] == "REPORTING"),
        "ongoing_in_experiment": sum(1 for i in items if i["status"] == "ONGOING" and i.get("ongoing_phase") == "IN_EXPERIMENT"),
        "ongoing_in_reporting": sum(1 for i in items if i["status"] in ("ONGOING", "REPORTING") and i.get("ongoing_phase") == "IN_REPORTING_QA"),
        "ongoing_in_customer_review": sum(
            1 for i in items
            if i["status"] in ("ONGOING", "REPORTING") and i.get("ongoing_phase") in ("CUSTOMER_REVIEW", "CUSTOMER_APPROVED")
        ),
        "ongoing_confirmation_pending": sum(
            1 for i in items if i["status"] in ("ONGOING", "REPORTING") and i.get("ongoing_phase") == "CONFIRMATION_PENDING"
        ),
        "ongoing_overdue_draft": sum(1 for i in items if i.get("is_draft_report_overdue")),
        "consumables_pending": sum(1 for i in items if i.get("animal_status_code") == "CONSUMABLES_PENDING"),
        "quarantine_count": sum(1 for i in items if i.get("animal_status_code") == "QUARANTINE"),
        "animal_reuse_count": sum(1 for i in items if i.get("animal_status_code") == "ANIMAL_REUSE"),
        "contract_deadline_exceeded": sum(1 for i in items if i.get("is_contract_deadline_exceeded")),
        "contract_passed_awaiting_payment": sum(1 for i in items if i.get("contract_deadline_passed_while_payment_hold")),
        "completed": sum(1 for i in items if i["status"] == "COMPLETED"),
        "cancelled": sum(1 for i in items if i["status"] == "CANCELLED"),
        "overdue": sum(1 for i in items if i["is_overdue"]),
        "glp_count": sum(1 for i in items if (i.get("glp_type") or "GLP") == "GLP"),
        "non_glp_count": sum(1 for i in items if (i.get("glp_type") or "GLP") == "NON-GLP"),
        "total": len(items),
        "next_request_code": f"{tlp_prefix}{tlp_max + 1:03d}",
        "next_glp_code": f"GLP2026-{glp_max + 1:03d}",
        "next_non_glp_code": f"NGLP-2026-{nglp_max + 1:03d}",
        "by_study_director": ordered,
    }


def summarize_sample_report_metrics(db: Session, today: Optional[date] = None) -> Dict[str, int]:
    """Shared dashboard + SampleTracking summary metrics using identical report/overdue rules."""
    today = today or facility_today()
    samples = db.query(SampleRecord).filter(SampleRecord.parent_sample_id.is_(None)).all()
    ro_perms = {"workflow_steps": [], "approval_roles": []}
    test_summaries = {}
    for child in db.query(SampleRecord).filter(SampleRecord.parent_sample_id.is_not(None)):
        test_summaries.setdefault(child.parent_sample_id, []).append(
            serialize_sample(db, child, ro_perms, all_samples=samples, detailed=False,
                             sync_schedule_dates=False, today=today)
        )
    items = [
        serialize_sample(db, s, ro_perms, all_samples=samples, detailed=False, sync_schedule_dates=False, today=today)
        for s in samples
    ]
    for sample, item in zip(samples, items):
        children = test_summaries.get(sample.id)
        if children:
            item["request_only"] = not bool(sample.confirmed_test)
            apply_request_summary(item, children)
    summary = build_summary(items)
    return {
        "ongoing_studies": summary["ongoing"],
        "reporting_studies": summary["reporting"],
        "ongoing_in_experiment": summary["ongoing_in_experiment"],
        "ongoing_in_reporting": summary["ongoing_in_reporting"],
        "ongoing_in_customer_review": summary["ongoing_in_customer_review"],
        "ongoing_overdue_draft": summary["ongoing_overdue_draft"],
        "overdue_samples": summary["overdue"],
    }


def apply_field_updates(sample: SampleRecord, payload: Dict[str, Any], fields: Tuple[str, ...]) -> List[str]:
    changed: List[str] = []
    for f in fields:
        if f not in payload:
            continue
        val = payload[f]
        if f in DATE_FIELDS:
            val = parse_date_any(val)
        elif f == "contacts":
            cleaned_contacts = []
            for c in (val or []):
                if not isinstance(c, dict):
                    continue
                nm = str(c.get("name") or "").strip()
                em = str(c.get("email") or "").strip()
                ph = str(c.get("phone") or "").strip()
                if not (nm or em or ph):
                    continue
                entry = {"name": nm, "email": em}
                if ph:
                    entry["phone"] = ph
                cleaned_contacts.append(entry)
            val = cleaned_contacts
        elif f == "template_code":
            val = resolve_template_code(val) if val else None
        elif isinstance(val, str):
            val = val.strip() or None
        if getattr(sample, f) != val:
            setattr(sample, f, val)
            changed.append(f)

    # Keep polar / non-polar boolean flags consistent with recorded solvent names.
    for flag_field, solvent_field in (
        ("extraction_polar", "extraction_polar_solvent"),
        ("extraction_non_polar", "extraction_non_polar_solvent"),
    ):
        if flag_field not in fields and solvent_field not in fields:
            continue
        flag_submitted = flag_field in payload
        solvent_submitted = solvent_field in payload
        cur_flag = getattr(sample, flag_field)
        cur_solvent = getattr(sample, solvent_field)
        if solvent_submitted and cur_solvent and (not flag_submitted or payload.get(flag_field) is not False):
            if cur_flag is not True:
                setattr(sample, flag_field, True)
                if flag_field not in changed:
                    changed.append(flag_field)
        elif flag_submitted and cur_flag is False and cur_solvent is not None:
            setattr(sample, solvent_field, None)
            if solvent_field not in changed:
                changed.append(solvent_field)
    return changed


_SAMPLE_TO_STUDY_FIELDS = {
    "sponsor_name": "sponsor_name",
    "test_item_name": "test_item_name",
    "lot_no": "test_item_batch",
    "expiry_date": "expiry_date",
    "manufacture_date": "manufacture_date",
    "storage_condition": "test_item_storage_condition",
    "extraction_polar": "extraction_polar",
    "extraction_polar_solvent": "extraction_polar_solvent",
    "extraction_non_polar": "extraction_non_polar",
    "extraction_non_polar_solvent": "extraction_non_polar_solvent",
    "requested_analysis": "test_type",
}


def sync_sample_shared_fields(db: Session, sample: SampleRecord, submitted_fields) -> List[str]:
    """Sync only submitted shared facts; never create a Study or touch its plan.

    Manual empty values can clear nullable fields. A linked Study's product name
    remains required. The caller owns the transaction for all affected records.
    """
    fields = set(submitted_fields) & (set(_SAMPLE_TO_STUDY_FIELDS) | {"contacts"})
    if sample.confirmed_test:
        fields.discard("requested_analysis")
    if not fields:
        return []
    code = re.sub(r"\s+", "", sample.study_code or "").upper()
    matches = []
    if code:
        matches = [
            study for study in db.query(Study).all()
            if re.sub(r"\s+", "", study.study_code or "").upper() == code
        ]
    if len(matches) > 1:
        raise ValueError(f"{code}: birden fazla Study kaydı eşleşiyor; ortak alanlar güncellenemedi.")
    if not matches:
        return []
    study = matches[0]
    changed = []
    for source in sorted(fields):
        if source == "contacts":
            value = "; ".join(
                f"{c.get('name', '')} <{c.get('email', '')}>".replace(" <>", "")
                for c in (sample.contacts or [])
            ) or None
            target = "sponsor_contact"
        else:
            value = getattr(sample, source)
            target = _SAMPLE_TO_STUDY_FIELDS[source]
        if target == "test_item_name" and not value:
            raise ValueError(f"{code}: bağlı çalışmanın zorunlu test maddesi / ürün adı boşaltılamaz.")
        if getattr(study, target) != value:
            setattr(study, target, value)
            changed.append(target)
    return changed


def sync_requested_test_shared_fields(db: Session, parent: SampleRecord, submitted_fields) -> None:
    fields = set(submitted_fields) & set(REQUEST_SHARED_FIELDS)
    if parent.parent_sample_id or not fields:
        return
    for child in db.query(SampleRecord).filter_by(parent_sample_id=parent.id):
        for name in fields:
            setattr(child, name, getattr(parent, name))
        sync_sample_shared_fields(db, child, fields)


def plan_sample(
    db: Session,
    sample: SampleRecord,
    user: User,
    start_date: Optional[date] = None,
) -> Dict[str, Any]:
    from app.services.scheduling_engine import ensure_no_execution_for_full_replan, schedule_new_study

    require_official_study_code(sample)
    study = find_study(db, sample.study_code)
    if study is not None:
        ensure_no_execution_for_full_replan(db, study)

    if start_date is None:
        raise ValueError("Deney başlangıç tarihi seçilmelidir.")

    from app.services.protocol_registry import require_protocol_capability, resolve_protocol

    proto_code = (
        (study.template_code if study is not None and study.template_code else None)
        or sample.template_code
        or infer_template_code(sample.requested_analysis)
        or DEFAULT_TEMPLATE_CODE
    )
    proto_ver = (study.template_version if study is not None else None) or sample.template_version
    proto_spec = require_protocol_capability(
        proto_code,
        "draft_schedule",
        template_version=proto_ver,
        action_label="Taslak takvim oluşturma",
        status_code=409,
    )
    tpl_code = proto_spec.template_code
    tpl = get_template(tpl_code, db=db)

    require_available_manual_start(db, tpl.code, start_date)

    if study is not None and study.status != StudyStatus.DRAFT:
        raise PermissionError(
            f"'{sample.study_code}' çalışması {study.status.value} durumundadır; onaylı çalışmaların takvimi "
            f"otomatik değiştirilmez. Takvimi Planlama ekranından görüntüleyebilirsiniz."
        )

    sd = match_study_director(db, sample.study_director_name)
    if sd is None and (study is None or sample.study_director_name):
        raise ValueError("Atama yazısındaki Çalışma Yöneticisi aktif bir SD hesabıyla eşleştirilmelidir; otomatik kişi atanmaz.")

    contact_txt = "; ".join(
        f"{c.get('name', '')} <{c.get('email', '')}>".replace(" <>", "") for c in (sample.contacts or [])
    ) or None
    item_name = sample.test_item_name or "BELİRTİLMEDİ — SD tarafından girilecek"
    fields = dict(
        template_code=tpl.code,
        template_version=proto_spec.template_version,
        title=f"{tpl.standard} {tpl.title} - {item_name} ({sample.display_study_code})",
        test_type=sample.requested_analysis or tpl.title,
        guideline=tpl.standard,
        sponsor_name=sample.sponsor_name or sample.billing_company,
        sponsor_contact=contact_txt,
        test_item_name=item_name,
        test_item_batch=sample.lot_no,
        expiry_date=sample.expiry_date,
        manufacture_date=sample.manufacture_date,
        test_item_storage_condition=sample.storage_condition,
        extraction_polar=sample.extraction_polar if sample.extraction_polar is not None else (True if sample.extraction_polar_solvent else None),
        extraction_polar_solvent=sample.extraction_polar_solvent,
        extraction_non_polar=sample.extraction_non_polar if sample.extraction_non_polar is not None else (True if sample.extraction_non_polar_solvent else None),
        extraction_non_polar_solvent=sample.extraction_non_polar_solvent,
    )
    if study is None:
        study = Study(
            study_code=sample.study_code,
            request_study_code=sample.request_code if sample.parent_sample_id or sample.needs_official_code else None,
            official_study_code=sample.official_study_code,
            study_director_id=sd.id, status=StudyStatus.DRAFT, **fields,
        )
        study.dossier_metadata = {"raw_data_mode": "DUAL_ENTRY"}
        db.add(study)
        db.flush()
        db.add(
            AuditLog(
                user_id=user.id, entity_name="Study", entity_id=study.id, action="CREATE",
                reason=f"{user.username}: Numune & Çalışma Takip ekranından '{sample.study_code}' DRAFT çalışması oluşturuldu.",
            )
        )
    else:
        for k, v in fields.items():
            if v not in (None, ""):
                setattr(study, k, v)
        if sd is not None and sample.study_director_name:
            study.study_director_id = sd.id
    db.commit()

    result = schedule_new_study(db, study.id, start_date, template_code=tpl.code, apply_restrictions=False)

    db.refresh(study)
    sample.template_code = tpl.code
    sample.template_version = proto_spec.template_version
    sample.planned_start = study.acclimatization_start_date
    sample.planned_end = study.target_end_date
    if proto_spec.schedule_mode != "DRAFT_PROVISIONAL":
        sync_replan_report_dates(db, sample, sample.planned_end, study=study)
    if not sample.study_director_name and study.study_director:
        sample.study_director_name = study.study_director.full_name
    if not sample.raw_status_text and (sample.stored_status or "").upper() in ("", "EXPECTED"):
        sample.stored_status = "PLANNED"
    notice = result.get("auto_schedule_notice") or {}
    sample.auto_schedule_notice = notice.get("text") if notice else None
    db.add(
        AuditLog(
            user_id=user.id, entity_name="SampleRecord", entity_id=sample.id, action="SAMPLE_AUTO_SCHEDULE",
            new_values={
                "study_code": sample.study_code, "template": tpl.code,
                "day0": sample.planned_start.isoformat() if sample.planned_start else None,
                "end": sample.planned_end.isoformat() if sample.planned_end else None,
                "auto_shifted": bool(notice),
            },
            reason=f"{user.username}: '{sample.study_code}' numunesi için otomatik taslak takvim oluşturuldu.",
        )
    )
    db.commit()
    return {
        "study_id": study.id,
        "study_code": study.study_code,
        "start": sample.planned_start.isoformat() if sample.planned_start else None,
        "end": sample.planned_end.isoformat() if sample.planned_end else None,
        "status": result.get("status"),
        "total_conflicts": result.get("total_conflicts"),
        "critical_conflicts": result.get("critical_conflicts"),
        "warning_conflicts": result.get("warning_conflicts"),
        "auto_schedule_notice": result.get("auto_schedule_notice"),
        "capacity_info": result.get("capacity_info"),
    }


SEED_USERS = (
    ("ayse.ozgur", "Ayşe Özgür", "STUDY_DIRECTOR"),
    ("burcu.diger", "Burcu DİGER KULAK", "STUDY_DIRECTOR"),
    ("ilknur.toklu", "İlknur Toklu", "SALES"),
    ("trm_kabul", "TRM Kabul", "TRM_KABUL"),
)

_MERKEN_COMMON = dict(
    test_item_name="MERKEN PLLA+HA",
    sponsor_name="MERKEN",
    billing_company="MERKEN",
    sales_manager="İlknur Toklu",
    test_item_code="TI-2026-0016",
    sample_status="Kabul edildi",
    istanbul_arrival_date=date(2026, 10, 26),
    lab_arrival_date=date(2026, 10, 28),
    received_quantity="30 adet / 30 pieces",
    stored_status="PLANNED",
)

SEED_SAMPLES: Tuple[Dict[str, Any], ...] = (
    dict(
        study_code="GLP2026-072", template_code="ISO_10993_6_IMP", requested_analysis="İmplantasyon Testi (Deri Altı) — ISO 10993-6",
        study_director_name="Ezgi Nur AKIN", workflow={"1": {"done": True, "done_by": "İlknur Toklu", "done_at": "2026-10-20"}},
        **_MERKEN_COMMON,
    ),
    dict(
        study_code="GLP2026-076", template_code="ISO_10993_5_CYTO", requested_analysis="In Vitro Sitotoksisite — ISO 10993-5",
        study_director_name="Ayşe Özgür", workflow={"1": {"done": True, "done_by": "İlknur Toklu", "done_at": "2026-10-20"}},
        **_MERKEN_COMMON,
    ),
    dict(
        study_code="GLP2026-073", template_code="ISO_10993_10_SENS", requested_analysis="Sensitizasyon Testi — ISO 10993-10",
        study_director_name="Burcu DİGER KULAK", workflow={"1": {"done": True, "done_by": "İlknur Toklu", "done_at": "2026-10-20"}},
        **_MERKEN_COMMON,
    ),
    dict(
        study_code="GLP2026-031", template_code="ISO_10993_10_SENS", requested_analysis="Sensitizasyon Testi — ISO 10993-10",
        test_item_name="Merken Aqua HA 90mg/3mL", sponsor_name="MERKEN", billing_company="MERKEN", sales_manager="İlknur Toklu",
        test_item_code="TI-2026-0009", sample_status="Kabul edildi", istanbul_arrival_date=date(2026, 10, 14),
        lab_arrival_date=date(2026, 10, 16), received_quantity="20 adet / 20 pieces", stored_status="ONGOING",
        planned_start=date(2026, 10, 26), planned_end=date(2026, 11, 4), study_director_name="Ezgi Nur AKIN",
        workflow={
            "1": {"done": True, "done_by": "İlknur Toklu", "done_at": "2026-10-05"},
            "2": {"done": True, "done_by": "Ezgi Nur AKIN", "done_at": "2026-10-12"},
            "3": {"done": True, "done_by": "Ezgi Nur AKIN", "done_at": "2026-10-19"},
            "6": {"approvals": {
                "CY": {"by": "Ezgi Nur AKIN", "at": "2026-10-22T10:00:00"},
                "KG": {"by": "Kalite Güvence Birimi", "at": "2026-10-22T14:00:00"},
                "TBY": {"by": "Emine ARMUTOĞLU", "at": "2026-10-23T09:30:00"},
            }},
        },
    ),
    dict(
        study_code="GLP2026-026", template_code="ISO_10993_23_IC", requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
        test_item_name="Hyaluronik Asit HA 30 mg/ml", sponsor_name="ELISA TIBBI GEREÇLER SAN A.Ş.",
        billing_company="ELISA TIBBI GEREÇLER SAN A.Ş.", sales_manager="İlknur Toklu", sample_status="Kabul edildi",
        lab_arrival_date=date(2026, 7, 24), stored_status="ONGOING", planned_start=date(2026, 7, 30), planned_end=date(2026, 8, 12),
        study_director_name="Ezgi Nur AKIN",
        workflow={
            "1": {"done": True, "done_by": "İlknur Toklu", "done_at": "2026-07-10"},
            "2": {"done": True, "done_by": "Ezgi Nur AKIN", "done_at": "2026-07-15"},
            "3": {"done": True, "done_by": "Ezgi Nur AKIN", "done_at": "2026-07-22"},
            "6": {"approvals": {
                "CY": {"by": "Ezgi Nur AKIN", "at": "2026-07-27T10:00:00"},
                "KG": {"by": "Kalite Güvence Birimi", "at": "2026-07-27T15:00:00"},
                "TBY": {"by": "Emine ARMUTOĞLU", "at": "2026-07-28T09:00:00"},
            }},
            "9": {"done": True, "done_by": "Ezgi Nur AKIN", "done_at": "2026-08-15"},
        },
    ),
    dict(
        study_code="GLP2026-078", template_code="ISO_10993_11_ACUTE", requested_analysis="Akut Sistemik Toksisite — ISO 10993-11",
        test_item_name="(Numune bekleniyor)", sales_manager="İlknur Toklu", sample_status="Bekleniyor",
        expected_arrival_date=date(2026, 11, 9), stored_status="EXPECTED", study_director_name=None, workflow={},
    ),
)


def seed_sample_tracking_users(db: Session, commit: bool = True) -> int:
    """Numune takip rol izinlerini ve varsayılan personel kullanıcılarını (yoksa) ekler; örnek çalışma eklemez."""
    from app.models.role_permission import ensure_default_role_permissions
    from app.seed import DEFAULT_PASSWORD  # noqa: F401
    from app.utils.security import get_password_hash

    ensure_default_role_permissions(db)
    new_users = 0
    hashed = None
    for username, full_name, role in SEED_USERS:
        if db.query(User).filter(User.username == username).first():
            continue
        hashed = hashed or get_password_hash("NanoLab2026!")
        db.add(
            User(
                username=username, full_name=full_name, role=role, is_active=True,
                max_daily_hours=9, qualifications=[], hashed_password=hashed,
            )
        )
        new_users += 1
    if commit:
        db.commit()
    else:
        db.flush()
    return new_users


def seed_demo_samples(db: Session, commit: bool = True) -> int:
    """Açıkça çağrıldığında demo numune/çalışma kayıtlarını (yoksa) ekler. Normal başlangıçta çağrılmaz."""
    new_samples = 0
    for rec in SEED_SAMPLES:
        if db.query(SampleRecord).filter(SampleRecord.study_code == rec["study_code"]).first():
            continue
        db.add(SampleRecord(contacts=[], **copy.deepcopy(rec)))
        new_samples += 1
    if commit:
        db.commit()
    else:
        db.flush()
    return new_samples


def seed_sample_tracking(db: Session, include_samples: bool = True) -> Dict[str, int]:
    """Numune takip örnek kullanıcılarını ve (include_samples=True ise) demo kayıtlarını ekler."""
    new_users = seed_sample_tracking_users(db, commit=False)
    new_samples = seed_demo_samples(db, commit=False) if include_samples else 0
    db.commit()
    return {"users": new_users, "samples": new_samples}
