"""Defense-in-depth server-side data redaction driven by visibility.* capabilities."""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.models.user import User
from app.utils.security import has_capability

COMMERCIAL_DOC_CATEGORIES = frozenset({
    "PRICE_OFFER",
    "QUOTE_PDF",
    "CUSTOMER_APPROVAL",
    "SPONSOR_AGREEMENT",
    "SIGNED_AGREEMENT",
})
FINANCIAL_DOC_CATEGORIES = frozenset({
    "INVOICE",
    "INVOICE_FILE",
})
COMMERCIAL_FILE_KINDS = frozenset({
    "quote_pdf",
    "customer_approval",
    "signed_agreement",
    "generated_agreement",
    "sponsor_agreement",
})
FINANCIAL_FILE_KINDS = frozenset({
    "invoice_file",
})
ANIMAL_FILE_KINDS = frozenset({
    "animal_delivery_doc",
    "animal_suitability_doc",
    "animal_disinfection_doc",
    "animal_issue_report_doc",
})
ANIMAL_KEYS = frozenset({
    "animal",
    "animal_consumable_status",
    "animal_procurement_date",
    "animal_status_code",
    "animal_status_badge",
    "animal_order_date",
    "animal_received_date",
    "animal_issue_status",
    "issue_note",
    "animal_order_rev02",
    "animal_delivery_doc",
    "animal_suitability_doc",
    "animal_disinfection_doc",
    "animal_issue_report_doc",
    "estimated_delivery_days",
    "expected_delivery_date",
    "order_date",
    "received_date",
    "requires_quarantine",
    "quarantine_days",
})
ANIMAL_AUDIT_ACTIONS = frozenset({
    "LAB_OPS_STEP_13_ANIMAL_ORDER",
    "LAB_OPS_STEP_13_ANIMAL_DELIVERY",
    "LAB_OPS_STEP_13_ANIMAL_FILE",
    "LAB_OPS_STEP_13_ANIMAL_RECEIVE",
    "LAB_OPS_STEP_13_UNDO",
    "LAB_OPS_STEP_13",
    "LAB_OPS_UPLOAD_ANIMAL_DELIVERY_DOC",
    "LAB_OPS_UPLOAD_ANIMAL_SUITABILITY_DOC",
    "LAB_OPS_UPLOAD_ANIMAL_DISINFECTION_DOC",
    "LAB_OPS_UPLOAD_ANIMAL_ISSUE_REPORT_DOC",
})

FINANCIAL_KEYS = frozenset({
    "payment_status",
    "payment_amount",
    "payment_currency",
    "payment_note",
    "payment_completed",
    "payment_completed_stamp",
    "invoice_no",
    "invoice_reminder_due",
    "final_payment_amount",
    "invoice_file",
    "final_payment_hold",
    "final_payment_hold_note",
    "final_payment_hold_source",
})
CONTACT_KEYS = frozenset({
    "sponsor_address",
    "sponsor_contact",
    "customer_authorized",
    "customer_phone",
    "customer_email",
    "billing_company",
    "contacts",
    "customer_address",
    "sponsor_email",
    "sponsor_phone",
    "sponsor_representative",
})
FM060_CONTACT_KEYS = frozenset({
    "authorized_person",
    "phone",
    "email",
    "tax_office_no",
    "agreement_note",
})
SALES_NOTE_KEYS = frozenset({
    "study_note",
    "sales_note",
    "supporting_note",
    "cargo_note",
})
COMMERCIAL_AUDIT_ACTIONS = frozenset({
    "SALES_OPS_GENERATE_FM060",
})
PAYMENT_KEYWORDS = ("ödeme", "odeme", "fatura", "payment", "invoice", "eur", "usd", "tl", "try")


def visibility_flags(user: Optional[User]) -> Dict[str, bool]:
    return {
        "financials": has_capability(user, "visibility.financials", require_screen=False),
        "customer_contact": has_capability(user, "visibility.customer_contact", require_screen=False),
        "commercial_docs": has_capability(user, "visibility.commercial_docs", require_screen=False),
        "sales_notes": has_capability(user, "visibility.sales_notes", require_screen=False),
        "audit_logs": has_capability(user, "visibility.audit_logs", require_screen=False),
        "animal_order": has_capability(user, "lab.animal_order_manage", require_screen=False),
    }


def has_any_content_redaction(user: Optional[User]) -> bool:
    flags = visibility_flags(user)
    return not (
        flags["financials"]
        and flags["customer_contact"]
        and flags["commercial_docs"]
        and flags["sales_notes"]
        and flags["animal_order"]
    )


def _flags_from(user_or_perms: Any) -> Dict[str, bool]:
    if isinstance(user_or_perms, dict):
        vis = user_or_perms.get("visibility")
        if isinstance(vis, dict):
            return {
                "financials": bool(vis.get("financials", True)),
                "customer_contact": bool(vis.get("customer_contact", True)),
                "commercial_docs": bool(vis.get("commercial_docs", True)),
                "sales_notes": bool(vis.get("sales_notes", True)),
                "audit_logs": bool(vis.get("audit_logs", False)),
                "animal_order": bool(vis.get("animal_order", False)),
            }
        return {
            "financials": True,
            "customer_contact": True,
            "commercial_docs": True,
            "sales_notes": True,
            "audit_logs": False,
            "animal_order": False,
        }
    return visibility_flags(user_or_perms)


def _strip_keys(obj: Any, keys: frozenset[str]) -> None:
    if not isinstance(obj, dict):
        return
    for k in list(obj.keys()):
        if k in keys:
            obj[k] = [] if k == "contacts" else None


def is_doc_blocked(category: Optional[str], user_or_flags: Any) -> bool:
    flags = user_or_flags if isinstance(user_or_flags, dict) and "commercial_docs" in user_or_flags else _flags_from(user_or_flags)
    cat = str(category or "").strip().upper()
    if not flags["commercial_docs"] and cat in COMMERCIAL_DOC_CATEGORIES:
        return True
    if not flags["financials"] and cat in FINANCIAL_DOC_CATEGORIES:
        return True
    return False


def assert_file_download_allowed(
    user: Optional[User],
    *,
    kind: Optional[str] = None,
    category: Optional[str] = None,
) -> None:
    flags = visibility_flags(user)
    k = str(kind or "").strip().lower()
    cat = str(category or "").strip().upper()
    if (k in FINANCIAL_FILE_KINDS or cat in FINANCIAL_DOC_CATEGORIES) and not flags["financials"]:
        raise HTTPException(403, "Ödeme ve fatura belgelerini görüntüleme/indirme yetkiniz kapalıdır.")
    if (k in COMMERCIAL_FILE_KINDS or cat in COMMERCIAL_DOC_CATEGORIES) and not flags["commercial_docs"]:
        raise HTTPException(403, "Teklif, onay beyanı ve sözleşme belgelerini görüntüleme/indirme yetkiniz kapalıdır.")
    if k in ANIMAL_FILE_KINDS and not flags["animal_order"]:
        raise HTTPException(403, "Hayvan siparişi ve kabul belgelerini yalnızca GLP Laboratuvar Müdürü ve Sistem Yöneticisi görüntüleyebilir.")


def redact_quote_summary(qs: Optional[Dict[str, Any]], user_or_perms: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(qs, dict):
        return qs
    flags = _flags_from(user_or_perms)
    out = copy.deepcopy(qs)
    if not flags["customer_contact"]:
        _strip_keys(out, CONTACT_KEYS)
    if not flags["commercial_docs"]:
        out["has_quote_pdf"] = False
        out["has_customer_approval"] = False
    return out


def _looks_financial_text(text: Any) -> bool:
    low = str(text or "").strip().lower()
    if not low:
        return False
    return any(kw in low for kw in PAYMENT_KEYWORDS)


def redact_sample_payload(payload: Dict[str, Any], user_or_perms: Any) -> Dict[str, Any]:
    flags = _flags_from(user_or_perms)
    redacted: List[str] = []

    if not flags["financials"]:
        redacted.append("financials")
        _strip_keys(payload, FINANCIAL_KEYS)
        # Scrub both report_status (live key) and report_delivery (legacy key if present)
        for rep_key in ("report_status", "report_delivery"):
            rep = payload.get(rep_key)
            if isinstance(rep, dict):
                had_hold = bool(rep.get("final_payment_hold"))
                rep["payment_status"] = None
                rep["payment_hold"] = False
                rep["payment_note"] = None
                rep["final_payment_hold"] = False
                rep["final_payment_hold_source"] = None
                rep["final_payment_hold_note"] = None
                if had_hold or _looks_financial_text(rep.get("delivery_note_conflict_reason")):
                    rep["delivery_note_conflict_reason"] = None
                if had_hold or _looks_financial_text(rep.get("source_note_excerpt")):
                    rep["source_note_excerpt"] = None
        payload["contract_deadline_passed_while_payment_hold"] = False
        if payload.get("contract_deadline_status") == "PASSED_WHILE_AWAITING_PAYMENT":
            payload["contract_deadline_status"] = (
                "EXCEEDED" if payload.get("is_contract_deadline_exceeded") else None
            )
        so = payload.get("sales_ops_summary")
        if isinstance(so, dict):
            so["invoice_reminder_due"] = False
        af = payload.get("document_autofill")
        if isinstance(af, dict):
            _strip_keys(af, FINANCIAL_KEYS)
            if isinstance(af.get("fields"), dict):
                _strip_keys(af["fields"], FINANCIAL_KEYS)

    if not flags["customer_contact"]:
        redacted.append("customer_contact")
        _strip_keys(payload, CONTACT_KEYS)
        qs = payload.get("quote_summary")
        if isinstance(qs, dict):
            _strip_keys(qs, CONTACT_KEYS)
        af = payload.get("document_autofill")
        if isinstance(af, dict):
            _strip_keys(af, CONTACT_KEYS)
            if isinstance(af.get("fields"), dict):
                _strip_keys(af["fields"], CONTACT_KEYS)

    if not flags["commercial_docs"]:
        redacted.append("commercial_docs")
        docs = payload.get("documents")
        if isinstance(docs, list):
            payload["documents"] = [
                d for d in docs
                if not (isinstance(d, dict) and is_doc_blocked(d.get("doc_category") or d.get("category"), flags))
            ]
        qs = payload.get("quote_summary")
        if isinstance(qs, dict):
            qs["has_quote_pdf"] = False
            qs["has_customer_approval"] = False
        af = payload.get("document_autofill")
        if isinstance(af, dict) and isinstance(af.get("source_documents"), list):
            af["source_documents"] = [
                d for d in af["source_documents"]
                if not (isinstance(d, dict) and is_doc_blocked(d.get("doc_category") or d.get("category"), flags))
            ]

    if not flags["financials"]:
        docs = payload.get("documents")
        if isinstance(docs, list):
            payload["documents"] = [
                d for d in docs
                if not (isinstance(d, dict) and is_doc_blocked(d.get("doc_category") or d.get("category"), flags))
            ]

    if not flags["sales_notes"]:
        redacted.append("sales_notes")
        _strip_keys(payload, SALES_NOTE_KEYS)

    if not flags["animal_order"]:
        redacted.append("animal_order")
        _strip_keys(payload, ANIMAL_KEYS)
        wf_list = payload.get("workflow")
        if isinstance(wf_list, list):
            payload["workflow"] = [
                st for st in wf_list
                if not (isinstance(st, dict) and st.get("no") == 3)
            ]
        elif isinstance(wf_list, dict):
            wf_list.pop("3", None)
            if isinstance(wf_list.get("lab_rev02"), dict):
                wf_list["lab_rev02"].pop("animal", None)

    # Recursively redact child test records
    if isinstance(payload.get("test_records"), list):
        for child in payload["test_records"]:
            if isinstance(child, dict):
                redact_sample_payload(child, user_or_perms)

    # Also redact nested extracted_data on remaining documents if contact/financials/notes hidden
    if isinstance(payload.get("documents"), list) and (
        not flags["financials"] or not flags["customer_contact"] or not flags["sales_notes"]
    ):
        for d in payload["documents"]:
            if isinstance(d, dict) and isinstance(d.get("extracted_data"), dict):
                if not flags["financials"]:
                    _strip_keys(d["extracted_data"], FINANCIAL_KEYS)
                if not flags["customer_contact"]:
                    _strip_keys(d["extracted_data"], CONTACT_KEYS)
                if not flags["sales_notes"]:
                    _strip_keys(d["extracted_data"], SALES_NOTE_KEYS)

    payload["redacted_groups"] = redacted
    return payload


def redact_workflow_payload(payload: Dict[str, Any], user: Optional[User]) -> Dict[str, Any]:
    flags = visibility_flags(user)
    redacted: List[str] = []
    snap = payload.get("sample_snapshot")
    files = payload.get("files")
    steps = payload.get("steps")

    if not flags["financials"]:
        redacted.append("financials")
        if isinstance(snap, dict):
            _strip_keys(snap, FINANCIAL_KEYS)
        if isinstance(files, dict):
            for k in FINANCIAL_FILE_KINDS:
                if k in files:
                    files[k] = None
        if isinstance(steps, list):
            for st in steps:
                if not isinstance(st, dict):
                    continue
                sdata = st.get("data")
                if isinstance(sdata, dict):
                    _strip_keys(sdata, FINANCIAL_KEYS)
                    if st.get("key") == "10":
                        sdata["invoice_reminder_due"] = False
                if st.get("key") == "10":
                    st["can_act"] = False

    if not flags["customer_contact"]:
        redacted.append("customer_contact")
        if isinstance(snap, dict):
            _strip_keys(snap, CONTACT_KEYS)
        if isinstance(steps, list):
            for st in steps:
                if not isinstance(st, dict):
                    continue
                sdata = st.get("data")
                if isinstance(sdata, dict):
                    _strip_keys(sdata, CONTACT_KEYS)
                    if st.get("key") == "06":
                        _strip_keys(sdata, FM060_CONTACT_KEYS)
                    fm060_def = sdata.get("fm060_defaults")
                    if isinstance(fm060_def, dict):
                        _strip_keys(fm060_def, CONTACT_KEYS | FM060_CONTACT_KEYS)

    if not flags["commercial_docs"]:
        redacted.append("commercial_docs")
        if isinstance(files, dict):
            for k in COMMERCIAL_FILE_KINDS:
                if k in files:
                    files[k] = None
        if isinstance(payload.get("ocr_documents"), list):
            payload["ocr_documents"] = [
                d for d in payload["ocr_documents"]
                if not (isinstance(d, dict) and is_doc_blocked(d.get("doc_category"), flags))
            ]
        if isinstance(steps, list):
            for st in steps:
                if isinstance(st, dict) and st.get("key") in ("06", "07"):
                    st["can_act"] = False
                    if st.get("key") == "06" and isinstance(st.get("data"), dict):
                        st["data"]["fm060_defaults"] = {}

    if not flags["sales_notes"]:
        redacted.append("sales_notes")
        if isinstance(snap, dict):
            _strip_keys(snap, SALES_NOTE_KEYS)
        if isinstance(steps, list):
            for st in steps:
                if isinstance(st, dict) and isinstance(st.get("data"), dict):
                    _strip_keys(st["data"], SALES_NOTE_KEYS)

    payload["redacted_groups"] = redacted
    return payload


def redact_shipment_payload(payload: Dict[str, Any], user: Optional[User]) -> Dict[str, Any]:
    flags = visibility_flags(user)
    if not flags["financials"]:
        sample_block = payload.get("sample")
        if isinstance(sample_block, dict):
            _strip_keys(sample_block, FINANCIAL_KEYS)
    if not flags["commercial_docs"]:
        atts = payload.get("attachments")
        if isinstance(atts, dict):
            for k in list(atts.keys()):
                if k in COMMERCIAL_FILE_KINDS:
                    atts.pop(k, None)
    if isinstance(payload.get("customer_documents"), list):
        payload["customer_documents"] = [
            d for d in payload["customer_documents"]
            if not (isinstance(d, dict) and is_doc_blocked(d.get("category") or d.get("doc_category"), flags))
        ]
    return payload


def redact_document_out(doc_out: Any, user: Optional[User]) -> Any:
    """Return None if document itself is hidden by visibility.*, else return redacted copy."""
    flags = visibility_flags(user)
    if is_doc_blocked(getattr(doc_out, "doc_category", None), flags):
        return None
    ed = getattr(doc_out, "extracted_data", None)
    if isinstance(ed, dict) and (not flags["financials"] or not flags["customer_contact"] or not flags["sales_notes"]):
        ed_copy = copy.deepcopy(ed)
        if not flags["financials"]:
            _strip_keys(ed_copy, FINANCIAL_KEYS)
        if not flags["customer_contact"]:
            _strip_keys(ed_copy, CONTACT_KEYS | FM060_CONTACT_KEYS)
        if not flags["sales_notes"]:
            _strip_keys(ed_copy, SALES_NOTE_KEYS)
        doc_out.extracted_data = ed_copy
    return doc_out


def redact_dossier_payload(summary: Dict[str, Any], user: Optional[User]) -> Dict[str, Any]:
    flags = visibility_flags(user)
    if not has_any_content_redaction(user):
        return summary
    out = copy.deepcopy(summary)
    if not flags["financials"]:
        _strip_keys(out, FINANCIAL_KEYS)
    if not flags["customer_contact"]:
        _strip_keys(out, CONTACT_KEYS | FM060_CONTACT_KEYS)
    if not flags["sales_notes"]:
        _strip_keys(out, SALES_NOTE_KEYS)
    for nested_key in ("merged_profile", "profile", "fields", "extracted_data"):
        sub = out.get(nested_key)
        if isinstance(sub, dict):
            if not flags["financials"]:
                _strip_keys(sub, FINANCIAL_KEYS)
            if not flags["customer_contact"]:
                _strip_keys(sub, CONTACT_KEYS | FM060_CONTACT_KEYS)
            if not flags["sales_notes"]:
                _strip_keys(sub, SALES_NOTE_KEYS)
    if isinstance(out.get("documents"), list):
        filtered_docs = []
        for d in out["documents"]:
            if isinstance(d, dict) and is_doc_blocked(d.get("doc_category") or d.get("category"), flags):
                continue
            if isinstance(d, dict) and isinstance(d.get("extracted_data"), dict):
                if not flags["financials"]:
                    _strip_keys(d["extracted_data"], FINANCIAL_KEYS)
                if not flags["customer_contact"]:
                    _strip_keys(d["extracted_data"], CONTACT_KEYS | FM060_CONTACT_KEYS)
                if not flags["sales_notes"]:
                    _strip_keys(d["extracted_data"], SALES_NOTE_KEYS)
            filtered_docs.append(d)
        out["documents"] = filtered_docs
    return out


def redact_study_out(study_out: Any, user: Optional[User]) -> Any:
    flags = visibility_flags(user)
    if not flags["customer_contact"]:
        study_out.sponsor_contact = None
    return study_out


def _sensitive_key_set(flags: Dict[str, bool]) -> frozenset[str]:
    blocked: set[str] = set()
    if not flags["financials"]:
        blocked.update(FINANCIAL_KEYS)
        blocked.update(FINANCIAL_FILE_KINDS)
    if not flags["customer_contact"]:
        blocked.update(CONTACT_KEYS)
        blocked.update(FM060_CONTACT_KEYS)
    if not flags["sales_notes"]:
        blocked.update(SALES_NOTE_KEYS)
    if not flags["commercial_docs"]:
        blocked.update(COMMERCIAL_FILE_KINDS)
    if not flags["animal_order"]:
        blocked.update(ANIMAL_KEYS)
        blocked.update(ANIMAL_FILE_KINDS)
    return frozenset(blocked)


def _is_sensitive_key(key: str, blocked: frozenset[str]) -> bool:
    low = str(key or "").strip().lower()
    if low in blocked:
        return True
    tail = low.rsplit(".", 1)[-1]
    if tail in blocked:
        return True
    return any(b in low for b in blocked if len(b) >= 6)


def _mask_value(val: Any, blocked: frozenset[str]) -> tuple[Any, bool]:
    if isinstance(val, dict):
        return _mask_dict(val, blocked)
    if isinstance(val, list):
        masked_any = False
        out_list = []
        for el in val:
            new_el, el_masked = _mask_value(el, blocked)
            out_list.append(new_el)
            masked_any = masked_any or el_masked
        return out_list, masked_any
    return val, False


def _mask_dict(obj: Any, blocked: frozenset[str]) -> tuple[Any, bool]:
    if not isinstance(obj, dict):
        return obj, False
    out: Dict[str, Any] = {}
    masked_any = False
    for k, v in obj.items():
        if _is_sensitive_key(k, blocked):
            out[k] = "[Gizli]"
            masked_any = True
        else:
            sub, sub_masked = _mask_value(v, blocked)
            out[k] = sub
            masked_any = masked_any or sub_masked
    return out, masked_any


def is_animal_audit_entry(item: Dict[str, Any]) -> bool:
    action = str(item.get("action") or "").strip().upper()
    if action in ANIMAL_AUDIT_ACTIONS:
        return True
    raw_new = item.get("raw_new_values") if isinstance(item.get("raw_new_values"), dict) else {}
    raw_old = item.get("raw_old_values") if isinstance(item.get("raw_old_values"), dict) else {}
    for blob in (raw_new, raw_old):
        kind = str(blob.get("kind") or "").strip().lower()
        if kind in ANIMAL_FILE_KINDS:
            return True
        if action == "SAMPLE_WORKFLOW_STEP" and blob.get("step") == 3:
            return True
    if action == "UPDATE":
        touched_keys = set(raw_new.keys()) | set(raw_old.keys())
        meaningful_keys = {k for k in touched_keys if k not in ("updated_at", "workflow")}
        if meaningful_keys and meaningful_keys.issubset(ANIMAL_KEYS):
            return True
    return False


def _is_blocked_doc_audit_entry(item: Dict[str, Any], flags: Dict[str, bool]) -> bool:
    action = str(item.get("action") or "").strip().upper()
    if not flags["commercial_docs"] and action in COMMERCIAL_AUDIT_ACTIONS:
        return True
    if not flags["animal_order"] and is_animal_audit_entry(item):
        return True
    raw_new = item.get("raw_new_values") if isinstance(item.get("raw_new_values"), dict) else {}
    raw_old = item.get("raw_old_values") if isinstance(item.get("raw_old_values"), dict) else {}
    for blob in (raw_new, raw_old):
        kind = str(blob.get("kind") or "").strip().lower()
        cat = str(blob.get("doc_category") or blob.get("category") or "").strip().upper()
        if not flags["commercial_docs"] and (kind in COMMERCIAL_FILE_KINDS or cat in COMMERCIAL_DOC_CATEGORIES):
            return True
        if not flags["financials"] and (kind in FINANCIAL_FILE_KINDS or cat in FINANCIAL_DOC_CATEGORIES):
            return True
    return False


def redact_audit_items(items: List[Dict[str, Any]], user: Optional[User]) -> List[Dict[str, Any]]:
    flags = visibility_flags(user)
    blocked = _sensitive_key_set(flags)
    if not blocked and flags["commercial_docs"] and flags["financials"] and flags["animal_order"]:
        return items
    cleaned: List[Dict[str, Any]] = []
    for item in items:
        # Strict Emine/SYSADMIN isolation: completely omit Step 13 / animal-order audit rows
        if not flags["animal_order"] and is_animal_audit_entry(item):
            continue
        copy_item = copy.deepcopy(item)
        masked_any = False

        if _is_blocked_doc_audit_entry(copy_item, flags):
            masked_any = True
            for raw_key in ("raw_old_values", "raw_new_values"):
                blob = copy_item.get(raw_key)
                if isinstance(blob, dict):
                    for k in ("filename", "original_filename", "stored_name", "kind", "doc_category"):
                        if k in blob:
                            blob[k] = "[Gizli]"
            if isinstance(copy_item.get("changes"), list):
                copy_item["changes"] = [
                    {**ch, "old": "[Gizli]", "new": "[Gizli]"} if isinstance(ch, dict) else ch
                    for ch in copy_item["changes"]
                ]

        if blocked:
            if isinstance(copy_item.get("raw_old_values"), dict):
                copy_item["raw_old_values"], m1 = _mask_dict(copy_item["raw_old_values"], blocked)
                masked_any = masked_any or m1
            if isinstance(copy_item.get("raw_new_values"), dict):
                copy_item["raw_new_values"], m2 = _mask_dict(copy_item["raw_new_values"], blocked)
                masked_any = masked_any or m2
            if isinstance(copy_item.get("changes"), list):
                new_changes = []
                for ch in copy_item["changes"]:
                    if isinstance(ch, dict) and _is_sensitive_key(ch.get("field", ""), blocked):
                        new_changes.append({**ch, "old": "[Gizli]", "new": "[Gizli]"})
                        masked_any = True
                    else:
                        new_changes.append(ch)
                copy_item["changes"] = new_changes

        if masked_any:
            copy_item["reason"] = "Gizli alan/belge işlemi (yetki kapsamında maskelendi)"
            act = copy_item.get("action_label") or copy_item.get("action") or "Güncelleme"
            actor_name = (copy_item.get("actor") or {}).get("full_name") or "Kullanıcı"
            sc = copy_item.get("study_code") or copy_item.get("request_code") or ""
            prefix = f"{actor_name} · {sc}: " if sc else f"{actor_name}: "
            copy_item["summary"] = f"{prefix}{act} (gizli alanlar maskelendi)"
        cleaned.append(copy_item)
    return cleaned
