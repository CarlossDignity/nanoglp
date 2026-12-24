"""System-wide GLP Audit Trail: actor context, hybrid ORM capture, secret redaction & backfill."""
from __future__ import annotations

from contextvars import ContextVar, Token
from datetime import date, datetime
import enum
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import event, inspect as sa_inspect
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.role_permission import RolePolicyUpdate
from app.models.sample import SampleRecord
from app.models.study import Study
from app.models.user import User

CODE_PATTERN = re.compile(r"\b((?:GLP|NGLP|TLP)\d{4}-[A-Za-z0-9_-]+)\b")

SENSITIVE_FIELDS: frozenset[str] = frozenset(
    {
        "hashed_password",
        "password",
        "password_hash",
        "smtp_password",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "api_key",
        "reset_token",
    }
)

EXCLUDED_TABLES: frozenset[str] = frozenset(
    {
        "audit_logs",
        "auth_sessions",
        "user_access_logs",
        "user_activity_sessions",
        "user_activity_opens",
        "notifications",
        "raw_data_compliance_alerts",
        "role_policy_updates",
    }
)

USER_NOISE_COLUMNS: frozenset[str] = frozenset(
    {
        "last_login_at",
        "failed_login_attempts",
        "locked_until",
        "updated_at",
    }
)

TECHNICAL_SKIP_COLUMNS: frozenset[str] = frozenset({"updated_at", "created_at", "revision"})

# Mutable per-request box inside ContextVar so async middleware + sync threadpool
# dependencies/handlers in FastAPI share the exact same per-request actor container.
_audit_box_var: ContextVar[Optional[Dict[str, Any]]] = ContextVar("nanoglp_audit_box", default=None)
_listeners_registered = False


def init_request_audit_context() -> Token:
    return _audit_box_var.set({"actor": None})


def reset_request_audit_context(token: Token) -> None:
    _audit_box_var.reset(token)


def _snapshot_actor(user: Optional[User]) -> Optional[Dict[str, Any]]:
    if user is None:
        return None
    return {
        "user_id": getattr(user, "id", None),
        "username": getattr(user, "username", None),
        "full_name": getattr(user, "full_name", None),
        "email": getattr(user, "email", None),
    }


def set_audit_actor(user: Optional[User]) -> None:
    snap = _snapshot_actor(user)
    box = _audit_box_var.get()
    if box is not None:
        box["actor"] = snap
    else:
        _audit_box_var.set({"actor": snap})


def clear_audit_actor() -> None:
    box = _audit_box_var.get()
    if box is not None:
        box["actor"] = None
    _audit_box_var.set(None)


def get_audit_actor() -> Optional[Dict[str, Any]]:
    box = _audit_box_var.get()
    return box.get("actor") if isinstance(box, dict) else None


def _is_sensitive_key(key: Any) -> bool:
    k = str(key or "").strip().lower()
    if k in SENSITIVE_FIELDS:
        return True
    return any(
        tok in k
        for tok in ("password", "secret", "api_key", "access_token", "refresh_token", "reset_token", "_token", "jwt", "private_key")
    )


def _json_safe(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    if isinstance(val, enum.Enum):
        return val.value
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, dict):
        return {str(k): _json_safe(v) for k, v in val.items()}
    if isinstance(val, (list, tuple, set)):
        return [_json_safe(v) for v in val]
    return str(val)


def sanitize_audit_payload(value: Any) -> Any:
    """Recursively redact sensitive keys and coerce values to JSON-safe primitives."""
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                if v not in (None, ""):
                    out["password_changed" if "password" in key_str.lower() else f"{key_str}_redacted"] = True
                continue
            out[key_str] = sanitize_audit_payload(v)
        return out
    if isinstance(value, (list, tuple)):
        return [sanitize_audit_payload(v) for v in value]
    return _json_safe(value)


def classify_audit_action(action: str, entity_name: str) -> Tuple[str, str]:
    """Return normalized (category, module) for any AuditLog action + entity_name."""
    act = (action or "").strip().upper()
    ent = (entity_name or "").strip()
    ent_low = ent.lower()

    if any(tok in act for tok in ("LOGIN", "LOGOUT", "PASSWORD", "AUTH", "SSO")):
        category = "AUTH"
    elif "EXPORT" in act or "DOWNLOAD" in act:
        category = "EXPORT"
    elif "CANCEL" in act:
        category = "CANCEL"
    elif "DELETE" in act or "PURGE" in act or "RESET" in act or "REMOVE" in act:
        category = "DELETE"
    elif any(
        tok in act
        for tok in ("APPROV", "SIGN", "VERIFY", "VERIFIED", "REJECT", "CONFIRM", "RETURNED", "RETURN_TO_OPERATOR", "RELEASE_FINAL_REPORT")
    ):
        category = "APPROVAL"
    elif any(tok in act for tok in ("UPLOAD", "DOCUMENT", "REPARSE", "OCR", "SOURCE", "SCAN")):
        category = "DOCUMENT"
    elif any(tok in act for tok in ("STEP", "WORKFLOW", "SCHEDULE", "PLAN", "RESCHEDULE", "SHIFT", "REASSIGN", "COMPLETE")):
        category = "WORKFLOW"
    elif "CREATE" in act or act == "ORM_CREATE":
        category = "CREATE"
    elif any(tok in act for tok in ("UPDATE", "EDIT", "ASSIGN", "RESOLVE", "SAVE", "SYNC", "MIGRATE")) or act == "ORM_UPDATE":
        category = "UPDATE"
    else:
        category = "SYSTEM"

    if category == "AUTH" or ent_low in ("auth",):
        module = "AUTH"
    elif "sales_ops" in ent_low or "shipment" in ent_low or act.startswith("SALES_OPS"):
        module = "SALES_OPS"
    elif ent_low in ("samplerecord", "sample_records") or "SAMPLE" in act or "REQUEST_CODE" in act or "STUDY_CODE" in act:
        module = "SAMPLES"
    elif ent_low in ("document", "documents") or "DOCUMENT" in act or "TIIS" in act:
        module = "DOCUMENTS"
    elif any(
        tok in ent_low
        for tok in ("fm092", "fm084", "acute", "sensitization", "cytotoxicity", "raw", "plate")
    ) or any(tok in act for tok in ("RAW_", "FM084", "FM092", "CYTO", "ACUTE", "SENS", "DRAFT_REPORT")):
        module = "RAW_DATA"
    elif ent_low in ("studystep", "conflict", "studyconflict") or any(
        tok in act for tok in ("SCHEDULE", "PLAN", "CONFLICT", "STEP_STATUS", "SHIFT", "REASSIGN")
    ):
        module = "PLANNING"
    elif ent_low in ("study", "studyapprovalstep", "studyapprovalversion") or "STUDY" in act:
        module = "STUDIES"
    elif ent_low in ("user", "userrolemembership", "rolepermission", "role_permissions") or any(
        tok in act for tok in ("USER", "ROLE", "PERMISSION")
    ):
        module = "USERS_ROLES"
    elif ent_low in (
        "equipment",
        "room",
        "animalroomcapacity",
        "longequipmentcapacity",
        "systemcalibration",
        "testrestriction",
        "rawdatanotificationconfig",
        "notificationsettings",
    ) or any(tok in act for tok in ("EQUIPMENT", "ROOM", "CALIBRATION", "RESTRICTION", "CAPACITY", "SETTING")):
        module = "SETTINGS"
    else:
        module = "SYSTEM"

    return category, module


RAW_DOSSIER_RE = re.compile(r"^RAW-[A-Z0-9_-]+:(\d+)$", re.IGNORECASE)


def _study_scoped_entity_models() -> Dict[str, Any]:
    from app.models.conflict import Conflict
    from app.models.cytotoxicity import CytotoxicityPlateRecord, CytotoxicityReferenceFormRecord
    from app.models.raw_data_verification import (
        RawDraftApproval,
        RawFieldVerification,
        RawManualEntry,
        RawReportApproval,
        RawScanBatch,
        RawSharedSourceLink,
    )
    from app.models.study_approval import StudyApprovalStep
    from app.models.study_step import StudyStep

    return {
        "rawmanualentry": RawManualEntry,
        "raw_manual_entries": RawManualEntry,
        "rawscanbatch": RawScanBatch,
        "raw_scan_batches": RawScanBatch,
        "rawfieldverification": RawFieldVerification,
        "raw_field_verifications": RawFieldVerification,
        "rawsharedsourcelink": RawSharedSourceLink,
        "raw_shared_source_links": RawSharedSourceLink,
        "rawdraftapproval": RawDraftApproval,
        "raw_draft_approvals": RawDraftApproval,
        "rawreportapproval": RawReportApproval,
        "raw_report_approvals": RawReportApproval,
        "studystep": StudyStep,
        "study_steps": StudyStep,
        "conflict": Conflict,
        "conflicts": Conflict,
        "studyapprovalstep": StudyApprovalStep,
        "study_approval_steps": StudyApprovalStep,
        "cytotoxicityplaterecord": CytotoxicityPlateRecord,
        "cytotoxicity_plate_records": CytotoxicityPlateRecord,
        "cytotoxicityreferenceformrecord": CytotoxicityReferenceFormRecord,
        "cytotoxicity_reference_form_records": CytotoxicityReferenceFormRecord,
    }


def _resolve_raw_dossier_study_id(dossier_key: Optional[str]) -> Optional[int]:
    if not dossier_key:
        return None
    m = RAW_DOSSIER_RE.match(dossier_key.strip())
    return int(m.group(1)) if m else None


def _codes_for_study_with_session(
    session: Session,
    study: Optional[Study],
    samples_by_code: Optional[Dict[str, SampleRecord]] = None,
) -> Tuple[Optional[str], Optional[str]]:
    sc, rc = _codes_for_study(study)
    if sc and not rc:
        sample = None
        if samples_by_code is not None:
            sample = samples_by_code.get(sc)
        else:
            sample = (
                session.query(SampleRecord)
                .filter((SampleRecord.official_study_code == sc) | (SampleRecord.study_code == sc))
                .first()
            )
        if sample is not None:
            s_sc, s_rc = _codes_for_sample(sample)
            sc = s_sc or sc
            rc = rc or s_rc
    return sc, rc


def _resolve_document_study_codes(
    session: Session,
    doc: Optional[Document],
    studies_by_id: Optional[Dict[int, Study]] = None,
    samples_by_code: Optional[Dict[str, SampleRecord]] = None,
) -> Tuple[Optional[str], Optional[str]]:
    if doc is None:
        return None, None
    sc: Optional[str] = None
    rc: Optional[str] = None
    if doc.primary_study_code and not _resolve_raw_dossier_study_id(doc.primary_study_code):
        sc = doc.primary_study_code.strip()
    if not sc and doc.dossier_key and doc.dossier_key != "DOSSIER-DEFAULT":
        raw_sid = _resolve_raw_dossier_study_id(doc.dossier_key)
        if raw_sid is not None:
            st = studies_by_id.get(raw_sid) if studies_by_id is not None else session.get(Study, raw_sid)
            sc, rc = _codes_for_study_with_session(session, st, samples_by_code=samples_by_code)
        else:
            sc = doc.dossier_key.strip()
    if sc and samples_by_code is not None and sc in samples_by_code:
        s_sc, s_rc = _codes_for_sample(samples_by_code[sc])
        sc = s_sc or sc
        rc = rc or s_rc
    return sc, rc


def _extract_codes_from_dict(payload: Any) -> Tuple[Optional[str], Optional[str]]:
    if not isinstance(payload, dict):
        return None, None
    study_code = None
    request_code = None
    for key in ("official_study_code", "study_code"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip() and not _resolve_raw_dossier_study_id(val):
            study_code = val.strip()
            break
    val_req = payload.get("request_code") or payload.get("intake_request_code")
    if isinstance(val_req, str) and val_req.strip():
        request_code = val_req.strip()
    if not study_code and isinstance(payload.get("deleted_codes"), list) and len(payload["deleted_codes"]) == 1:
        single = payload["deleted_codes"][0]
        if isinstance(single, str) and single.strip():
            study_code = single.strip()
    return study_code, request_code


def _extract_code_from_reason(reason: Optional[str]) -> Optional[str]:
    if not reason:
        return None
    m = CODE_PATTERN.search(reason)
    return m.group(1) if m else None


def _codes_for_sample(sample: Optional[SampleRecord]) -> Tuple[Optional[str], Optional[str]]:
    if sample is None:
        return None, None
    req = sample.intake_request_code or (
        sample.study_code if (sample.study_code or "").upper().startswith("TLP") else None
    )
    primary = sample.official_study_code or sample.study_code or req
    return primary, req


def _codes_for_study(study: Optional[Study]) -> Tuple[Optional[str], Optional[str]]:
    if study is None:
        return None, None
    primary = getattr(study, "official_study_code", None) or study.study_code
    req = study.study_code if (study.study_code or "").upper().startswith("TLP") else None
    return primary, req


def _resolve_entity_id(obj: Any) -> int:
    for attr in ("id", "sample_id", "study_id", "user_id"):
        val = getattr(obj, attr, None)
        if isinstance(val, int):
            return val
    return 0


def extract_study_codes(
    session: Session,
    entity_name: str,
    entity_id: int,
    obj: Any = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Best-effort resolution of (study_code, request_code) for an entity or audit row."""
    sc: Optional[str] = None
    rc: Optional[str] = None
    ent = (entity_name or "").lower()

    if obj is not None:
        if isinstance(obj, SampleRecord):
            sc, rc = _codes_for_sample(obj)
        elif isinstance(obj, Study):
            sc, rc = _codes_for_study_with_session(session, obj)
        elif isinstance(obj, Document):
            sc, rc = _resolve_document_study_codes(session, obj)
        else:
            sid = getattr(obj, "sample_id", None)
            stid = getattr(obj, "study_id", None)
            if isinstance(sid, int):
                sc, rc = _codes_for_sample(session.get(SampleRecord, sid))
            elif isinstance(stid, int):
                sc, rc = _codes_for_study_with_session(session, session.get(Study, stid))
            elif isinstance(getattr(obj, "study_code", None), str):
                sc = obj.study_code

    if (not sc or not rc) and entity_id:
        if ent in (
            "samplerecord",
            "sample_records",
            "sample_sales_ops_rev01",
            "sampleshipment",
            "samplefm092",
            "samplefm092digital",
            "acutestudyform",
            "sensitizationstudyform",
        ):
            s_sc, s_rc = _codes_for_sample(session.get(SampleRecord, entity_id))
            sc = sc or s_sc
            rc = rc or s_rc
        elif ent in ("study", "studies"):
            st_sc, st_rc = _codes_for_study_with_session(session, session.get(Study, entity_id))
            sc = sc or st_sc
            rc = rc or st_rc
        elif ent in ("document", "documents"):
            d_sc, d_rc = _resolve_document_study_codes(session, session.get(Document, entity_id))
            sc = sc or d_sc
            rc = rc or d_rc
        else:
            model_cls = _study_scoped_entity_models().get(ent)
            if model_cls is not None:
                rec_obj = session.get(model_cls, entity_id)
                stid = getattr(rec_obj, "study_id", None) if rec_obj is not None else None
                if isinstance(stid, int):
                    st_sc, st_rc = _codes_for_study_with_session(session, session.get(Study, stid))
                    sc = sc or st_sc
                    rc = rc or st_rc

    if extra:
        p_sc, p_rc = _extract_codes_from_dict(extra)
        sc = sc or p_sc
        rc = rc or p_rc
        if (not sc or not rc) and isinstance(extra, dict):
            extra_stid = extra.get("study_id")
            if isinstance(extra_stid, int):
                st_sc, st_rc = _codes_for_study_with_session(session, session.get(Study, extra_stid))
                sc = sc or st_sc
                rc = rc or st_rc
            elif isinstance(extra.get("dossier_key"), str):
                raw_sid = _resolve_raw_dossier_study_id(extra.get("dossier_key"))
                if raw_sid is not None:
                    st_sc, st_rc = _codes_for_study_with_session(session, session.get(Study, raw_sid))
                    sc = sc or st_sc
                    rc = rc or st_rc

    if sc and sc.upper().startswith("TLP") and not rc:
        rc = sc
    return sc, rc


def record_audit_event(
    db: Session,
    *,
    user: Optional[User],
    entity_name: str,
    entity_id: int,
    action: str,
    old_values: Any = None,
    new_values: Any = None,
    reason: str = "",
    study_code: Optional[str] = None,
    request_code: Optional[str] = None,
    category: Optional[str] = None,
    module: Optional[str] = None,
) -> AuditLog:
    """Create and stage a sanitized, enriched AuditLog row on the active session."""
    cat_auto, mod_auto = classify_audit_action(action, entity_name)
    actor = _snapshot_actor(user) or get_audit_actor()
    row = AuditLog(
        user_id=actor["user_id"] if actor else None,
        user_email=actor["email"] if actor else None,
        actor_username=actor["username"] if actor else None,
        actor_name=actor["full_name"] if actor else None,
        entity_name=entity_name,
        entity_id=int(entity_id or 0),
        action=action,
        study_code=study_code,
        request_code=request_code,
        category=category or cat_auto,
        module=module or mod_auto,
        old_values=sanitize_audit_payload(old_values) if old_values is not None else None,
        new_values=sanitize_audit_payload(new_values) if new_values is not None else None,
        reason=reason or None,
    )
    db.add(row)
    return row


def _enrich_explicit_audit_row(session: Session, row: AuditLog, actor: Optional[Dict[str, Any]]) -> None:
    if row.user_id and (not row.actor_username or not row.actor_name or not row.user_email):
        if actor and actor.get("user_id") == row.user_id:
            row.actor_username = row.actor_username or actor.get("username")
            row.actor_name = row.actor_name or actor.get("full_name")
            row.user_email = row.user_email or actor.get("email")
        else:
            u = session.get(User, row.user_id)
            if u is not None:
                row.actor_username = row.actor_username or u.username
                row.actor_name = row.actor_name or u.full_name
                row.user_email = row.user_email or u.email
    elif not row.user_id and actor and (row.action or "").upper() not in ("LOGIN_FAILED",):
        row.user_id = actor.get("user_id")
        row.actor_username = row.actor_username or actor.get("username")
        row.actor_name = row.actor_name or actor.get("full_name")
        row.user_email = row.user_email or actor.get("email")

    cat, mod = classify_audit_action(row.action, row.entity_name)
    if not row.category:
        row.category = cat
    if not row.module:
        row.module = mod

    if row.old_values is not None:
        row.old_values = sanitize_audit_payload(row.old_values)
    if row.new_values is not None:
        row.new_values = sanitize_audit_payload(row.new_values)

    if not row.study_code or not row.request_code:
        sc, rc = extract_study_codes(
            session,
            row.entity_name,
            row.entity_id,
            extra=row.new_values if isinstance(row.new_values, dict) else None,
        )
        if not sc and isinstance(row.old_values, dict):
            sc, rc2 = _extract_codes_from_dict(row.old_values)
            rc = rc or rc2
            if not sc and isinstance(row.old_values.get("study_id"), int):
                st_sc, st_rc = _codes_for_study_with_session(session, session.get(Study, row.old_values["study_id"]))
                sc = sc or st_sc
                rc = rc or st_rc
        if not sc:
            sc = _extract_code_from_reason(row.reason)
        if sc and not row.study_code:
            row.study_code = sc
        if rc and not row.request_code:
            row.request_code = rc
        elif row.study_code and row.study_code.upper().startswith("TLP") and not row.request_code:
            row.request_code = row.study_code


def _snapshot_columns(obj: Any) -> Dict[str, Any]:
    mapper = sa_inspect(obj.__class__)
    out: Dict[str, Any] = {}
    for col in mapper.columns:
        key = col.key
        if key in TECHNICAL_SKIP_COLUMNS:
            continue
        val = getattr(obj, key, None)
        if val is None or val == "" or val == []:
            continue
        if _is_sensitive_key(key):
            out["password_changed" if "password" in key.lower() else f"{key}_set"] = True
        else:
            out[key] = _json_safe(val)
    return out


def _diff_dirty_object(obj: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    state = sa_inspect(obj)
    is_user = obj.__class__.__name__ == "User"
    old_map: Dict[str, Any] = {}
    new_map: Dict[str, Any] = {}
    for attr in state.mapper.column_attrs:
        key = attr.key
        if key in TECHNICAL_SKIP_COLUMNS:
            continue
        if is_user and key in USER_NOISE_COLUMNS:
            continue
        hist = state.attrs[key].history
        if not hist.has_changes():
            continue
        old_val = hist.deleted[0] if hist.deleted else None
        new_val = hist.added[0] if hist.added else getattr(obj, key, None)
        if _json_safe(old_val) == _json_safe(new_val):
            continue
        if _is_sensitive_key(key):
            flag_key = "password_changed" if "password" in key.lower() else f"{key}_changed"
            new_map[flag_key] = True
            continue
        old_map[key] = _json_safe(old_val)
        new_map[key] = _json_safe(new_val)
    return old_map, new_map


def _mark_explicit(session: Session, row: AuditLog) -> None:
    explicit = session.info.setdefault("_explicit_audited", set())
    ent_low = (row.entity_name or "").lower()
    act_up = (row.action or "").strip().upper()
    explicit.add((ent_low, row.entity_id))
    # Rev.01 / shipment mutations also sync SampleRecord columns in the same transaction
    if ent_low in ("sample_sales_ops_rev01", "sampleshipment"):
        explicit.add(("samplerecord", row.entity_id))
        explicit.add(("sampleshipment", row.entity_id))
    if ent_low == "samplerecord":
        explicit.add(("sampleshipment", row.entity_id))
        if isinstance(row.old_values, dict):
            for list_key in ("deleted_ids", "deleted_child_ids"):
                for sid in row.old_values.get(list_key) or []:
                    if isinstance(sid, int):
                        explicit.add(("samplerecord", sid))
                        explicit.add(("sampleshipment", sid))
        if isinstance(row.new_values, dict):
            for sid in row.new_values.get("created_sample_ids") or []:
                if isinstance(sid, int):
                    explicit.add(("samplerecord", sid))
                    explicit.add(("sampleshipment", sid))
    if act_up in ("DELETE_SAMPLE", "BULK_DELETE_SAMPLES", "DELETE_STUDY_ADMIN"):
        session.info["_suppress_cascade_study_deletes"] = True
    if act_up in ("CREATE_USER", "UPDATE_USER", "DELETE_USER"):
        session.info["_suppress_user_role_membership"] = True


def _before_flush(session: Session, flush_context: Any, instances: Any) -> None:
    if session.info.get("_emitting_audit"):
        return

    actor = get_audit_actor()
    buffered: List[Dict[str, Any]] = session.info.setdefault("_buffered_orm_events", [])

    # 1. Enrich every explicit AuditLog added in this flush & record for deduplication
    for obj in list(session.new):
        if isinstance(obj, AuditLog):
            _enrich_explicit_audit_row(session, obj, actor)
            _mark_explicit(session, obj)

    # Automatic ORM safety net runs only when an authenticated actor is active
    # (prevents polluting audit_logs during unauthenticated DB bootstrap/seeding).
    if actor is None:
        return

    for obj in list(session.new):
        if isinstance(obj, AuditLog):
            continue
        table_name = getattr(obj, "__tablename__", "")
        if not table_name or table_name in EXCLUDED_TABLES:
            continue
        snap = _snapshot_columns(obj)
        sc, rc = extract_study_codes(session, obj.__class__.__name__, _resolve_entity_id(obj), obj=obj, extra=snap)
        buffered.append(
            {
                "obj": obj,
                "entity_name": obj.__class__.__name__,
                "entity_id": _resolve_entity_id(obj),
                "action": "ORM_CREATE",
                "old_values": None,
                "new_values": snap or None,
                "study_code": sc,
                "request_code": rc,
                "actor": actor,
            }
        )

    for obj in list(session.dirty):
        if isinstance(obj, AuditLog) or obj in session.deleted:
            continue
        table_name = getattr(obj, "__tablename__", "")
        if not table_name or table_name in EXCLUDED_TABLES:
            continue
        old_map, new_map = _diff_dirty_object(obj)
        if not old_map and not new_map:
            continue
        eid = _resolve_entity_id(obj)
        sc, rc = extract_study_codes(session, obj.__class__.__name__, eid, obj=obj, extra=new_map)
        buffered.append(
            {
                "obj": obj,
                "entity_name": obj.__class__.__name__,
                "entity_id": eid,
                "action": "ORM_UPDATE",
                "old_values": old_map or None,
                "new_values": new_map or None,
                "study_code": sc,
                "request_code": rc,
                "actor": actor,
            }
        )

    for obj in list(session.deleted):
        if isinstance(obj, AuditLog):
            continue
        table_name = getattr(obj, "__tablename__", "")
        if not table_name or table_name in EXCLUDED_TABLES:
            continue
        eid = _resolve_entity_id(obj)
        snap = _snapshot_columns(obj)
        sc, rc = extract_study_codes(session, obj.__class__.__name__, eid, obj=obj, extra=snap)
        buffered.append(
            {
                "obj": None,
                "entity_name": obj.__class__.__name__,
                "entity_id": eid,
                "action": "ORM_DELETE",
                "old_values": snap or None,
                "new_values": None,
                "study_code": sc,
                "request_code": rc,
                "actor": actor,
            }
        )


def _after_flush(session: Session, flush_context: Any) -> None:
    if session.info.get("_emitting_audit"):
        return
    for ev in session.info.get("_buffered_orm_events") or []:
        if ev.get("entity_id") == 0 and ev.get("obj") is not None:
            ev["entity_id"] = _resolve_entity_id(ev["obj"])
        if not ev.get("study_code") and ev.get("obj") is not None:
            sc, rc = extract_study_codes(session, ev["entity_name"], ev["entity_id"], obj=ev["obj"])
            ev["study_code"] = ev.get("study_code") or sc
            ev["request_code"] = ev.get("request_code") or rc


def _before_commit(session: Session) -> None:
    if session.info.get("_emitting_audit") or session.info.get("_in_before_commit"):
        return
    session.info["_in_before_commit"] = True
    try:
        # Flush pending ORM changes first so before_flush/after_flush populate
        # autoincrement IDs and record any explicit AuditLog rows in this transaction.
        if session.new or session.dirty or session.deleted:
            session.flush()

        buffered: List[Dict[str, Any]] = session.info.pop("_buffered_orm_events", [])
        explicit: set = session.info.get("_explicit_audited", set())
        if not buffered:
            return

        suppress_cascade = bool(session.info.get("_suppress_cascade_study_deletes"))
        suppress_memberships = bool(session.info.get("_suppress_user_role_membership"))

        to_add: List[AuditLog] = []
        seen_orm: set = set()
        for ev in buffered:
            ent_name = ev["entity_name"]
            ent_low = ent_name.lower()
            eid = int(ev.get("entity_id") or 0)
            key_pair = (ent_low, eid)
            if key_pair in explicit:
                continue
            if suppress_cascade and ev["action"] == "ORM_DELETE" and ent_low in ("study", "studystep", "conflict"):
                continue
            if suppress_memberships and ent_low == "userrolemembership":
                continue
            dedup_key = (ent_low, eid, ev["action"])
            if dedup_key in seen_orm:
                continue
            seen_orm.add(dedup_key)

            actor = ev.get("actor") or get_audit_actor()
            cat, mod = classify_audit_action(ev["action"], ent_name)
            actor_label = (actor or {}).get("full_name") or (actor or {}).get("username") or "Sistem"
            verb = {"ORM_CREATE": "oluşturdu", "ORM_UPDATE": "güncelledi", "ORM_DELETE": "sildi"}.get(ev["action"], "değiştirdi")
            to_add.append(
                AuditLog(
                    user_id=(actor or {}).get("user_id"),
                    user_email=(actor or {}).get("email"),
                    actor_username=(actor or {}).get("username"),
                    actor_name=(actor or {}).get("full_name"),
                    entity_name=ent_name,
                    entity_id=eid,
                    action=ev["action"],
                    study_code=ev.get("study_code"),
                    request_code=ev.get("request_code"),
                    category=cat,
                    module=mod,
                    old_values=sanitize_audit_payload(ev["old_values"]) if ev.get("old_values") is not None else None,
                    new_values=sanitize_audit_payload(ev["new_values"]) if ev.get("new_values") is not None else None,
                    reason=f"{actor_label}: {ent_name} #{eid} kaydını {verb}.",
                )
            )

        if to_add:
            session.info["_emitting_audit"] = True
            try:
                session.add_all(to_add)
                session.flush()
            finally:
                session.info["_emitting_audit"] = False
    finally:
        session.info["_in_before_commit"] = False


def _clear_session_audit_buffers(session: Session) -> None:
    session.info.pop("_buffered_orm_events", None)
    session.info.pop("_explicit_audited", None)
    session.info.pop("_emitting_audit", None)
    session.info.pop("_in_before_commit", None)
    session.info.pop("_suppress_cascade_study_deletes", None)
    session.info.pop("_suppress_user_role_membership", None)


def register_audit_listeners() -> None:
    """Attach idempotent SQLAlchemy session listeners for hybrid audit capture."""
    global _listeners_registered
    if _listeners_registered:
        return
    event.listen(Session, "before_flush", _before_flush)
    event.listen(Session, "after_flush", _after_flush)
    event.listen(Session, "before_commit", _before_commit)
    event.listen(Session, "after_commit", _clear_session_audit_buffers)
    event.listen(Session, "after_rollback", _clear_session_audit_buffers)
    _listeners_registered = True


def backfill_audit_log_metadata(db: Session) -> int:
    """Idempotent metadata backfill (v1 + v2) for the 6 nullable AuditLog columns.

    v1: fills initial actor/study/category/module metadata on legacy rows.
    v2: resolves RAW-*:<study_id> dossier sentinels, raw-data/study-scoped entities,
        and SYSTEM -> APPROVAL category reclassifications.
    Never mutates old_values, new_values, reason, timestamp, or any operational table.
    """
    rev_v1 = "audit-logs-metadata-backfill-v1"
    rev_v2 = "audit-logs-metadata-backfill-v2"
    has_v1 = db.get(RolePolicyUpdate, rev_v1) is not None
    has_v2 = db.get(RolePolicyUpdate, rev_v2) is not None
    if has_v1 and has_v2:
        return 0

    users_by_id: Dict[int, User] = {u.id: u for u in db.query(User).all()}
    samples_by_id: Dict[int, SampleRecord] = {s.id: s for s in db.query(SampleRecord).all()}
    studies_by_id: Dict[int, Study] = {st.id: st for st in db.query(Study).all()}
    docs_by_id: Dict[int, Document] = {d.id: d for d in db.query(Document).all()}
    samples_by_code: Dict[str, SampleRecord] = {}
    for s in samples_by_id.values():
        for code in (s.study_code, s.official_study_code, s.intake_request_code):
            if code:
                samples_by_code[code] = s
    study_scoped_models = _study_scoped_entity_models()

    updated = 0
    for row in db.query(AuditLog).yield_per(200):
        changed = False
        if row.user_id and row.user_id in users_by_id:
            u = users_by_id[row.user_id]
            if not row.actor_username:
                row.actor_username = u.username
                changed = True
            if not row.actor_name:
                row.actor_name = u.full_name
                changed = True
            if not row.user_email and u.email:
                row.user_email = u.email
                changed = True

        cat, mod = classify_audit_action(row.action, row.entity_name)
        if not row.category or (row.category == "SYSTEM" and cat != "SYSTEM"):
            row.category = cat
            changed = True
        if not row.module:
            row.module = mod
            changed = True

        has_raw_sentinel = bool(row.study_code and _resolve_raw_dossier_study_id(row.study_code) is not None)
        if not row.study_code or not row.request_code or has_raw_sentinel:
            sc: Optional[str] = None if has_raw_sentinel else row.study_code
            rc: Optional[str] = row.request_code
            ent = (row.entity_name or "").lower()

            if has_raw_sentinel and row.study_code:
                raw_sid = _resolve_raw_dossier_study_id(row.study_code)
                if raw_sid is not None and raw_sid in studies_by_id:
                    st_sc, st_rc = _codes_for_study_with_session(
                        db, studies_by_id[raw_sid], samples_by_code=samples_by_code
                    )
                    sc = sc or st_sc
                    rc = rc or st_rc

            if ent in (
                "samplerecord",
                "sample_records",
                "sample_sales_ops_rev01",
                "sampleshipment",
                "samplefm092",
                "samplefm092digital",
                "acutestudyform",
                "sensitizationstudyform",
            ):
                s_sc, s_rc = _codes_for_sample(samples_by_id.get(row.entity_id))
                sc = sc or s_sc
                rc = rc or s_rc
            elif ent in ("study", "studies"):
                st_sc, st_rc = _codes_for_study_with_session(
                    db, studies_by_id.get(row.entity_id), samples_by_code=samples_by_code
                )
                sc = sc or st_sc
                rc = rc or st_rc
            elif ent in ("document", "documents"):
                d_sc, d_rc = _resolve_document_study_codes(
                    db,
                    docs_by_id.get(row.entity_id),
                    studies_by_id=studies_by_id,
                    samples_by_code=samples_by_code,
                )
                sc = sc or d_sc
                rc = rc or d_rc
            elif ent in study_scoped_models and row.entity_id:
                rec_obj = db.get(study_scoped_models[ent], row.entity_id)
                stid = getattr(rec_obj, "study_id", None) if rec_obj is not None else None
                if isinstance(stid, int) and stid in studies_by_id:
                    st_sc, st_rc = _codes_for_study_with_session(
                        db, studies_by_id[stid], samples_by_code=samples_by_code
                    )
                    sc = sc or st_sc
                    rc = rc or st_rc

            for payload in (row.new_values, row.old_values):
                p_sc, p_rc = _extract_codes_from_dict(payload)
                sc = sc or p_sc
                rc = rc or p_rc
                if isinstance(payload, dict) and (not sc or not rc):
                    extra_stid = payload.get("study_id")
                    if isinstance(extra_stid, int) and extra_stid in studies_by_id:
                        st_sc, st_rc = _codes_for_study_with_session(
                            db, studies_by_id[extra_stid], samples_by_code=samples_by_code
                        )
                        sc = sc or st_sc
                        rc = rc or st_rc
                    elif isinstance(payload.get("dossier_key"), str):
                        raw_sid = _resolve_raw_dossier_study_id(payload.get("dossier_key"))
                        if raw_sid is not None and raw_sid in studies_by_id:
                            st_sc, st_rc = _codes_for_study_with_session(
                                db, studies_by_id[raw_sid], samples_by_code=samples_by_code
                            )
                            sc = sc or st_sc
                            rc = rc or st_rc

            if not sc:
                sc = _extract_code_from_reason(row.reason)
            if sc and sc in samples_by_code:
                s_sc, s_rc = _codes_for_sample(samples_by_code[sc])
                sc = s_sc or sc
                rc = rc or s_rc
            if sc and sc.upper().startswith("TLP") and not rc:
                rc = sc

            if sc and (not row.study_code or has_raw_sentinel):
                if row.study_code != sc:
                    row.study_code = sc
                    changed = True
            elif has_raw_sentinel and not sc:
                row.study_code = None
                changed = True
            if rc and not row.request_code:
                row.request_code = rc
                changed = True

        if changed:
            updated += 1

    if not has_v1:
        db.add(RolePolicyUpdate(name=rev_v1))
    if not has_v2:
        db.add(RolePolicyUpdate(name=rev_v2))
    return updated
