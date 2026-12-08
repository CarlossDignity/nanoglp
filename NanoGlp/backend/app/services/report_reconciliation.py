"""Strictly read-only reconciliation preview comparing existing SampleRecord rows
against a reference Study Status Excel workbook by study_code.

Does NOT modify any database row and does NOT re-enable Excel import.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import openpyxl
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.sample import SampleRecord
from app.services.sample_service import (
    _legacy_sponsor_category,
    classify_animal_consumable_status,
    norm_key,
    parse_date_any,
    resolve_report_delivery_state,
)


def _norm_code(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = re.sub(r"\s+", "", str(raw).strip().upper())
    if not s or s in ("-", "—", "NONE", "N/A"):
        return None
    return s


def _parse_excel_status(raw: Any) -> str:
    txt = str(raw or "").strip().lower()
    if any(k in txt for k in ("iptal", "cancel")):
        return "CANCELLED"
    if any(k in txt for k in ("biten", "finished", "bitten", "tamamland")):
        return "COMPLETED"
    if any(k in txt for k in ("devam", "devem", "on going", "ongoing")):
        return "ONGOING"
    if any(k in txt for k in ("plan",)):
        return "PLANNED"
    if any(k in txt for k in ("beklen", "expected")):
        return "EXPECTED"
    return "UNKNOWN"


def load_excel_report_reference(xlsx_path: Path) -> Dict[str, Dict[str, Any]]:
    """Read study_code -> report date facts from Study Status workbook (read-only)."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    records: Dict[str, Dict[str, Any]] = {}
    try:
        # 1. GLP Medikal sheet (handle trailing spaces in sheet title)
        glp_sheet_name = next((n for n in wb.sheetnames if n.strip().lower() == "glp medikal"), None)
        if glp_sheet_name:
            ws = wb[glp_sheet_name]
            for r_idx, row in enumerate(ws.iter_rows(min_row=8, max_col=26, values_only=True), start=8):
                code = _norm_code(row[7] if len(row) > 7 else None)  # Col H
                if not code:
                    continue
                exp_end = parse_date_any(row[19] if len(row) > 19 else None)  # Col T
                draft_dt = parse_date_any(row[20] if len(row) > 20 else None)  # Col U
                payment = str(row[21]).strip() if len(row) > 21 and row[21] not in (None, "-", "") else None  # Col V
                final_dt = parse_date_any(row[22] if len(row) > 22 else None)  # Col W
                status_raw = str(row[24]).strip() if len(row) > 24 and row[24] is not None else ""  # Col Y
                records[code] = {
                    "study_code": code,
                    "sheet": glp_sheet_name.strip(),
                    "row_no": r_idx,
                    "excel_status": _parse_excel_status(status_raw),
                    "excel_status_raw": status_raw.replace("\n", " ").strip(),
                    "experiment_end_date": exp_end,
                    "draft_delivery_date": draft_dt,
                    "payment_status": payment,
                    "final_sent_date": final_dt,
                }

        # 2. Fiziksel Kimyasal non-GLP sheet
        non_glp_name = next((n for n in wb.sheetnames if "fiziksel" in n.strip().lower()), None)
        if non_glp_name:
            ws = wb[non_glp_name]
            for r_idx, row in enumerate(ws.iter_rows(min_row=7, max_col=20, values_only=True), start=7):
                code = _norm_code(row[13] if len(row) > 13 else None)  # Col N
                if not code or code in records:
                    continue
                exp_end = parse_date_any(row[15] if len(row) > 15 else None)  # Col P
                study_end = parse_date_any(row[17] if len(row) > 17 else None)  # Col R
                report_dt = parse_date_any(row[18] if len(row) > 18 else None)  # Col S
                records[code] = {
                    "study_code": code,
                    "sheet": non_glp_name.strip(),
                    "row_no": r_idx,
                    "excel_status": "COMPLETED" if report_dt else "UNKNOWN",
                    "excel_status_raw": "",
                    "experiment_end_date": exp_end or study_end,
                    "draft_delivery_date": None,
                    "payment_status": None,
                    "final_sent_date": report_dt,
                }
    finally:
        wb.close()
    return records


def _sponsor_group_key(sponsor_name: Any, billing_company: Any = None) -> str:
    for raw in (billing_company, sponsor_name):
        cat = _legacy_sponsor_category(raw)
        if cat:
            return cat
    return ""


def load_excel_workflow_rows(xlsx_path: Path) -> List[Dict[str, Any]]:
    """Read NUMUNE İŞ AKIŞI rows strictly read-only without guessing."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    rows: List[Dict[str, Any]] = []
    try:
        wf_name = next((n for n in wb.sheetnames if "akis" in norm_key(n)), None)
        if wf_name:
            ws = wb[wf_name]
            for r_idx, row in enumerate(ws.iter_rows(min_row=5, max_col=17, values_only=True), start=5):
                sponsor = str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
                item_or_analysis = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
                if not sponsor and not item_or_analysis:
                    continue
                rows.append({
                    "row_no": r_idx,
                    "study_code": None,
                    "sponsor_name": sponsor,
                    "sample_name": item_or_analysis,
                    "step3_marker": str(row[4]).strip() if len(row) > 4 and row[4] is not None else None,
                })
    finally:
        wb.close()
    return rows


def match_excel_workflow_row(
    wf_rows: List[Dict[str, Any]],
    sample: SampleRecord,
    all_samples: List[SampleRecord],
) -> Optional[Dict[str, Any]]:
    """Match an Excel workflow row to a sample ONLY when unambiguous.
    Code-less rows are NEVER guessed when a sponsor has multiple studies."""
    sample_code = _norm_code(sample.study_code)
    if sample_code:
        for row in wf_rows:
            if _norm_code(row.get("study_code")) == sample_code:
                return row

    sample_sp = _sponsor_group_key(sample.sponsor_name, sample.billing_company)
    if not sample_sp:
        return None

    # Refuse to guess when the sponsor has multiple studies in the system
    sponsor_studies = [
        s for s in all_samples
        if _sponsor_group_key(s.sponsor_name, s.billing_company) == sample_sp
    ]
    if len(sponsor_studies) != 1:
        return None

    codeless_candidates = [
        row for row in wf_rows
        if not _norm_code(row.get("study_code"))
        and _sponsor_group_key(row.get("sponsor_name")) == sample_sp
    ]
    if len(codeless_candidates) != 1:
        return None

    candidate = codeless_candidates[0]
    row_item = norm_key(candidate.get("sample_name"))
    sample_item = norm_key(sample.test_item_name)
    sample_ana = norm_key(sample.requested_analysis)
    if row_item and sample_item and sample_ana:
        if row_item not in sample_item and row_item not in sample_ana and sample_item not in row_item:
            return None
    return candidate


def _looks_like_system_calculated_final(sample: SampleRecord) -> bool:
    if sample.final_report_date is None:
        return False
    end_ref = sample.planned_end or sample.experiment_end_date
    anim = classify_animal_consumable_status(sample.animal_consumable_status)
    q_days = anim["quarantine_days"]
    candidates = set()
    if end_ref is not None:
        candidates.add(end_ref + timedelta(days=7 + q_days))
        candidates.add(end_ref + timedelta(days=7))
    if sample.draft_report_date is not None:
        candidates.add(sample.draft_report_date + timedelta(days=4))
    return sample.final_report_date in candidates


def _looks_like_system_calculated_draft(sample: SampleRecord) -> bool:
    if sample.draft_report_date is None:
        return False
    end_ref = sample.planned_end or sample.experiment_end_date
    if end_ref is None:
        return False
    anim = classify_animal_consumable_status(sample.animal_consumable_status)
    q_days = anim["quarantine_days"]
    return sample.draft_report_date in {end_ref + timedelta(days=3 + q_days), end_ref + timedelta(days=3)}


def build_report_reconciliation_preview(
    db: Session,
    xlsx_path: Path,
    *,
    reference_date: date,
) -> Dict[str, Any]:
    """Build a strictly read-only preview classifying every existing SampleRecord against Excel."""
    excel_map = load_excel_report_reference(xlsx_path)
    samples = (
        db.query(SampleRecord)
        .order_by(SampleRecord.serial_no.asc().nullslast(), SampleRecord.study_code.asc())
        .all()
    )

    manual_audit_sample_ids = {
        row[0]
        for row in db.query(AuditLog.entity_id)
        .filter(
            AuditLog.entity_name == "SampleRecord",
            AuditLog.action.in_(("UPDATE_SAMPLE", "SAMPLE_WORKFLOW_STEP")),
        )
        .all()
        if row[0] is not None
    }

    entries: List[Dict[str, Any]] = []
    seen_codes: set[str] = set()

    for s in samples:
        code = _norm_code(s.study_code) or s.study_code
        seen_codes.add(code)
        wf = dict(s.workflow or {})
        wf9 = wf.get("9") or {}
        wf11 = wf.get("11") or {}
        ex_src = wf.get("_excel_source") or {}
        excel_row = excel_map.get(code)
        report_state = resolve_report_delivery_state(db, s, None, today=reference_date)

        has_manual_edit = (
            s.id in manual_audit_sample_ids
            or (wf9.get("source") != "excel" and wf9.get("done") is True)
            or wf9.get("undone") is True
            or wf11.get("undone") is True
            or (
                bool(ex_src)
                and s.draft_report_date != parse_date_any(ex_src.get("draft_report_date"))
            )
            or (
                bool(ex_src)
                and s.final_report_date != parse_date_any(ex_src.get("final_report_date"))
            )
        )

        stored_status = (s.stored_status or "").upper()
        before = {
            "stored_status": stored_status,
            "draft_report_date": s.draft_report_date.isoformat() if s.draft_report_date else None,
            "final_report_date": s.final_report_date.isoformat() if s.final_report_date else None,
            "step9_done_stored": bool(wf9.get("done") or wf9.get("marker") == "+"),
            "step11_done_stored": bool(wf11.get("done") or wf11.get("marker") == "+"),
        }

        if excel_row is None:
            if s.final_report_date is not None and _looks_like_system_calculated_final(s) and not before["step11_done_stored"]:
                action = "MANUAL_REVIEW"
                reason = "Excel kaynak dosyasında yok; DB final tarihi sistem hesaplı (bitiş+7/taslak+4) görünüyor, elle doğrulama gerekir."
            elif s.draft_report_date is not None and _looks_like_system_calculated_draft(s) and not before["step9_done_stored"]:
                action = "KEEP_TARGET_ONLY"
                reason = "Excel kaynağında yok; sistemin hesapladığı taslak tarihi gerçekleşmiş teslim sayılmaz, hedef/son tarih olarak kalır."
            else:
                action = "MANUAL_REVIEW"
                reason = "Kayıt veritabanında var ancak referans Excel dosyasında çalışma kodu eşleşmedi."
            entries.append({
                "study_code": code,
                "action": action,
                "reason": reason,
                "has_manual_edit": has_manual_edit,
                "excel": None,
                "before": before,
                "proposed_after": None,
            })
            continue

        ex_draft: Optional[date] = excel_row["draft_delivery_date"]
        ex_final: Optional[date] = excel_row["final_sent_date"]
        ex_status: str = excel_row["excel_status"]

        excel_brief = {
            "sheet": excel_row["sheet"],
            "row_no": excel_row["row_no"],
            "status": ex_status,
            "experiment_end": excel_row["experiment_end_date"].isoformat() if excel_row["experiment_end_date"] else None,
            "draft_delivery_col_u": ex_draft.isoformat() if ex_draft else None,
            "final_sent_col_w": ex_final.isoformat() if ex_final else None,
        }

        review_reasons: List[str] = []
        if has_manual_edit:
            review_reasons.append("Kayıt aktarım sonrasında elle güncellenmiş veya adım 9/11 üzerinde manuel işlem yapılmış.")
        if ex_draft is not None and s.draft_report_date is not None and s.draft_report_date != ex_draft:
            review_reasons.append(f"Taslak tarihi çelişiyor (DB={s.draft_report_date.isoformat()} vs Excel U={ex_draft.isoformat()}).")
        if ex_final is not None and s.final_report_date is not None and s.final_report_date != ex_final:
            review_reasons.append(f"Final tarihi çelişiyor (DB={s.final_report_date.isoformat()} vs Excel W={ex_final.isoformat()}).")
        if ex_draft is not None and ex_status in ("EXPECTED", "PLANNED"):
            review_reasons.append(f"Excel durumu '{ex_status}' olmasına rağmen U sütununda tarih var ({ex_draft.isoformat()}); kaynak satır kontrol edilmeli.")
        if ex_draft is not None and ex_final is not None and ex_final < ex_draft:
            review_reasons.append(f"Excel'de final tarihi ({ex_final.isoformat()}) taslak tarihinden ({ex_draft.isoformat()}) önce görünüyor.")
        if s.final_report_date is not None and ex_final is None and not _looks_like_system_calculated_final(s):
            review_reasons.append(f"DB'de final tarihi var ({s.final_report_date.isoformat()}) ancak Excel W boş; elle girilmiş olabilir.")

        if review_reasons:
            entries.append({
                "study_code": code,
                "action": "MANUAL_REVIEW",
                "reason": " ".join(review_reasons),
                "has_manual_edit": has_manual_edit,
                "excel": excel_brief,
                "before": before,
                "proposed_after": None,
            })
            continue

        # Clean, non-conflicting cases
        if ex_draft is not None and ex_draft > reference_date:
            entries.append({
                "study_code": code,
                "action": "KEEP_TARGET_ONLY",
                "reason": f"Excel U sütunu gelecek tarih ({ex_draft.isoformat()} > {reference_date.isoformat()}); gerçekleşmiş teslim sayılmaz, hedef/son tarih olarak izlenir.",
                "has_manual_edit": False,
                "excel": excel_brief,
                "before": before,
                "proposed_after": {
                    "draft_delivered": False,
                    "draft_due_date": ex_draft.isoformat(),
                    "final_sent": False,
                    "final_sent_date": None,
                },
            })
            continue

        if ex_draft is None and ex_final is None:
            if s.final_report_date is not None and _looks_like_system_calculated_final(s):
                entries.append({
                    "study_code": code,
                    "action": "CLEAR_FABRICATED_FINAL",
                    "reason": "Excel W boş; DB'deki sistem hesaplı final tarihi (bitiş+7/taslak+4) temizlenmeli.",
                    "has_manual_edit": False,
                    "excel": excel_brief,
                    "before": before,
                    "proposed_after": {"draft_delivered": False, "final_sent": False, "final_sent_date": None},
                })
            elif s.draft_report_date is not None and _looks_like_system_calculated_draft(s):
                entries.append({
                    "study_code": code,
                    "action": "KEEP_TARGET_ONLY",
                    "reason": "Excel U boş; DB'deki sistem hesaplı taslak tarihi teslim edildi sayılmaz, hedef tarih kalır.",
                    "has_manual_edit": False,
                    "excel": excel_brief,
                    "before": before,
                    "proposed_after": {"draft_delivered": False, "draft_due_date": s.draft_report_date.isoformat(), "final_sent": False},
                })
            else:
                entries.append({
                    "study_code": code,
                    "action": "NO_CHANGE",
                    "reason": "Excel ve DB rapor tarihleri boş; değişiklik gerekmiyor.",
                    "has_manual_edit": False,
                    "excel": excel_brief,
                    "before": before,
                    "proposed_after": None,
                })
            continue

        # Excel has confirmed past/today draft delivery (ex_draft <= reference_date)
        is_closed_archive = stored_status in ("COMPLETED", "CANCELLED") and (
            ex_final is None or s.final_report_date == ex_final
        )
        needs_draft_confirm = (
            not is_closed_archive
            and ex_draft is not None
            and ex_draft <= reference_date
            and not before["step9_done_stored"]
        )
        needs_clear_final = ex_final is None and s.final_report_date is not None and _looks_like_system_calculated_final(s)
        needs_final_confirm = (
            ex_final is not None
            and ex_final <= reference_date
            and not before["step11_done_stored"]
            and stored_status != "COMPLETED"
        )

        if needs_draft_confirm or needs_clear_final or needs_final_confirm:
            parts = []
            if needs_draft_confirm:
                parts.append(f"Excel U ({ex_draft.isoformat()}) doğrulandığı için Adım 9 teslim edildi sayılır; gecikmiş taslak sayacından çıkar ve '{'Müşteri incelemesinde' if ex_final is None else 'Tamamlandı'}' olur.")
            if needs_clear_final:
                parts.append(f"Excel W boş olduğu için sistemin hesapladığı final tarihi ({s.final_report_date.isoformat()}) temizlenir.")
            if needs_final_confirm:
                parts.append(f"Excel W ({ex_final.isoformat()}) doğrulandığı için final gönderimi işaretlenir.")
            entries.append({
                "study_code": code,
                "action": "UPDATE_CONFIRMED_EXCEL_DELIVERY",
                "reason": " ".join(parts),
                "has_manual_edit": False,
                "excel": excel_brief,
                "before": before,
                "proposed_after": {
                    "draft_delivered": bool(ex_draft is not None and ex_draft <= reference_date),
                    "draft_delivered_date": ex_draft.isoformat() if ex_draft and ex_draft <= reference_date else None,
                    "final_sent": bool(ex_final is not None and ex_final <= reference_date),
                    "final_sent_date": ex_final.isoformat() if ex_final and ex_final <= reference_date else None,
                    "resolved_runtime_draft_delivered": report_state["draft_delivered"],
                    "resolved_runtime_draft_overdue": report_state["draft_overdue"],
                },
            })
        else:
            entries.append({
                "study_code": code,
                "action": "NO_CHANGE",
                "reason": "DB ve Excel teslim durumları uyumlu.",
                "has_manual_edit": False,
                "excel": excel_brief,
                "before": before,
                "proposed_after": None,
            })

    # Excel rows missing in DB
    for code, ex_row in sorted(excel_map.items()):
        if code not in seen_codes:
            entries.append({
                "study_code": code,
                "action": "MANUAL_REVIEW",
                "reason": f"Excel ({ex_row['sheet']} satır {ex_row['row_no']}) içinde var ancak DB'de eşleşen kayıt yok.",
                "has_manual_edit": False,
                "excel": {
                    "sheet": ex_row["sheet"],
                    "row_no": ex_row["row_no"],
                    "status": ex_row["excel_status"],
                    "draft_delivery_col_u": ex_row["draft_delivery_date"].isoformat() if ex_row["draft_delivery_date"] else None,
                    "final_sent_col_w": ex_row["final_sent_date"].isoformat() if ex_row["final_sent_date"] else None,
                },
                "before": None,
                "proposed_after": None,
            })

    counts: Dict[str, int] = {}
    for e in entries:
        counts[e["action"]] = counts.get(e["action"], 0) + 1

    return {
        "reference_date": reference_date.isoformat(),
        "excel_path": str(xlsx_path),
        "total_db_records": len(samples),
        "total_excel_coded_records": len(excel_map),
        "counts": counts,
        "entries": entries,
    }
