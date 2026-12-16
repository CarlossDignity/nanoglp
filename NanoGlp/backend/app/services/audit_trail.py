"""System-wide GLP Audit Trail classification, metadata backfill, and capture helpers."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.role_permission import RolePolicyUpdate
from app.models.sample import SampleRecord
from app.models.study import Study
from app.models.user import User

CODE_PATTERN = re.compile(r"\b((?:GLP|NGLP|TLP)\d{4}-[A-Za-z0-9_-]+)\b")


def classify_audit_action(action: str, entity_name: str) -> Tuple[str, str]:
    """Return normalized (category, module) for any AuditLog action + entity_name."""
    act = (action or "").strip().upper()
    ent = (entity_name or "").strip()
    ent_low = ent.lower()

    # Category resolution
    if any(tok in act for tok in ("LOGIN", "LOGOUT", "PASSWORD", "AUTH", "SSO")):
        category = "AUTH"
    elif "EXPORT" in act or "DOWNLOAD" in act:
        category = "EXPORT"
    elif "CANCEL" in act:
        category = "CANCEL"
    elif "DELETE" in act or "PURGE" in act or "RESET" in act or "REMOVE" in act:
        category = "DELETE"
    elif any(tok in act for tok in ("APPROV", "SIGN", "VERIFY", "REJECT", "CONFIRM")):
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

    # Module resolution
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
    elif ent_low in ("user", "rolepermission", "role_permissions") or any(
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
        "notificationsettings",
    ) or any(tok in act for tok in ("EQUIPMENT", "ROOM", "CALIBRATION", "RESTRICTION", "CAPACITY", "SETTING")):
        module = "SETTINGS"
    else:
        module = "SYSTEM"

    return category, module


def _extract_codes_from_dict(payload: Any) -> Tuple[Optional[str], Optional[str]]:
    if not isinstance(payload, dict):
        return None, None
    study_code = None
    request_code = None
    for key in ("official_study_code", "study_code"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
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


def backfill_audit_log_metadata(db: Session) -> int:
    """One-time idempotent metadata backfill for the 6 new nullable AuditLog columns.

    Never mutates old_values, new_values, reason, timestamp, or any operational table.
    """
    revision = "audit-logs-metadata-backfill-v1"
    if db.get(RolePolicyUpdate, revision):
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
        if not row.category:
            row.category = cat
            changed = True
        if not row.module:
            row.module = mod
            changed = True

        if not row.study_code or not row.request_code:
            sc: Optional[str] = row.study_code
            rc: Optional[str] = row.request_code
            ent = (row.entity_name or "").lower()
            if ent in ("samplerecord", "sample_records", "sample_sales_ops_rev01", "sampleshipment", "samplefm092", "samplefm092digital", "acutestudyform", "sensitizationstudyform"):
                s_sc, s_rc = _codes_for_sample(samples_by_id.get(row.entity_id))
                sc = sc or s_sc
                rc = rc or s_rc
            elif ent in ("study", "studies"):
                st_sc, st_rc = _codes_for_study(studies_by_id.get(row.entity_id))
                sc = sc or st_sc
                rc = rc or st_rc
            elif ent in ("document", "documents"):
                doc = docs_by_id.get(row.entity_id)
                if doc is not None:
                    if doc.study_id and doc.study_id in studies_by_id:
                        st_sc, st_rc = _codes_for_study(studies_by_id[doc.study_id])
                        sc = sc or st_sc
                        rc = rc or st_rc
                    if doc.dossier_key and doc.dossier_key in samples_by_code:
                        s_sc, s_rc = _codes_for_sample(samples_by_code[doc.dossier_key])
                        sc = sc or s_sc
                        rc = rc or s_rc
                    elif doc.dossier_key:
                        sc = sc or doc.dossier_key

            for payload in (row.new_values, row.old_values):
                p_sc, p_rc = _extract_codes_from_dict(payload)
                sc = sc or p_sc
                rc = rc or p_rc
            if not sc:
                sc = _extract_code_from_reason(row.reason)
            if sc and sc in samples_by_code:
                s_sc, s_rc = _codes_for_sample(samples_by_code[sc])
                sc = s_sc or sc
                rc = rc or s_rc
            if sc and sc.upper().startswith("TLP") and not rc:
                rc = sc

            if sc and not row.study_code:
                row.study_code = sc
                changed = True
            if rc and not row.request_code:
                row.request_code = rc
                changed = True

        if changed:
            updated += 1

    db.add(RolePolicyUpdate(name=revision))
    return updated
