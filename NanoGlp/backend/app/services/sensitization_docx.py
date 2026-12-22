"""Study Plan and verified Draft Report Word (.docx) builders for Skin Sensitization — GPMT (ISO 10993-10).

All study metadata, 31-day GPMT schedule dates, 3 extraction phases, animal identities,
and Report Tables 1-10 (+ optional conditional Table 10B when 2nd Challenge is enabled)
come strictly from this study's own database records and verified raw forms.
Zero reference study values (such as GLP2026-023 or Merken HPMC-VISC) are ever copied.
Scientific sensitization verdict is explicitly left to Study Director review.
"""

from __future__ import annotations

from datetime import date, datetime
import hashlib
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.sample import SampleRecord, SensitizationStudyForm
from app.models.study import Study
from app.models.study_step import StepStatus, StudyStep
from app.services import fm092, sensitization_study
from app.services.sample_service import approval_facility_date

FACILITY_NAME = "NANOLAB LABORATUVAR HİZMETLERİ KİMYA GIDA DANIŞMANLIK ÇEVRE EĞİTİM SAN. ve TİC. LTD.ŞTİ"
FACILITY_ADDRESS = "Tayakadın Köyü, Köy Sokağı, Trak Depo B Blok No:1-16, Merkez/EDİRNE"


def _fmt_date(val: Any) -> str:
    if val is None or val == "":
        return "TBD"
    if isinstance(val, datetime):
        return val.strftime("%d.%m.%Y")
    if isinstance(val, date):
        return val.strftime("%d.%m.%Y")
    text = str(val).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        try:
            return date.fromisoformat(text[:10]).strftime("%d.%m.%Y")
        except ValueError:
            pass
    return text or "TBD"


def _find_sample(db: Session, study: Study) -> Optional[SampleRecord]:
    return (
        db.query(SampleRecord)
        .filter(or_(SampleRecord.study_code == study.study_code, SampleRecord.official_study_code == study.study_code))
        .first()
    )


def _study_initiation_date(sample: Optional[SampleRecord]) -> str:
    if not sample:
        return "TBD"
    wf = sample.workflow if isinstance(sample.workflow, dict) else {}
    step6 = wf.get("6") or {}
    approvals = step6.get("approvals") if isinstance(step6, dict) else {}
    cy = approvals.get("CY") if isinstance(approvals, dict) else None
    if isinstance(cy, dict) and cy.get("at"):
        dt = approval_facility_date(cy.get("at"))
        if dt:
            return dt.strftime("%d.%m.%Y")
    return "TBD"


def _schedule_dates(db: Session, study: Study) -> Dict[str, str]:
    steps = (
        db.query(StudyStep)
        .filter(StudyStep.study_id == study.id, StudyStep.status != StepStatus.CANCELLED)
        .order_by(StudyStep.step_order.asc())
        .all()
    )
    by_order = {s.step_order: s for s in steps}
    exp_start = study.acclimatization_start_date or study.target_start_date or (steps[0].planned_start.date() if steps else None)
    exp_end = study.target_end_date or (steps[-1].planned_end.date() if steps else None)
    return {
        "experiment_start": _fmt_date(exp_start),
        "ext1_start": _fmt_date(by_order[2].planned_start.date() if 2 in by_order else None),
        "intradermal_day0": _fmt_date(by_order[3].planned_start.date() if 3 in by_order else None),
        "ext2_start": _fmt_date(by_order[6].planned_start.date() if 6 in by_order else None),
        "topical_day7": _fmt_date(by_order[7].planned_start.date() if 7 in by_order else None),
        "ext3_start": _fmt_date(by_order[10].planned_start.date() if 10 in by_order else None),
        "challenge_day21": _fmt_date(by_order[11].planned_start.date() if 11 in by_order else None),
        "experiment_completion": _fmt_date(exp_end),
    }


def _load_sens_forms(db: Session, sample: Optional[SampleRecord]) -> Dict[str, SensitizationStudyForm]:
    if not sample:
        return {}
    rows = db.query(SensitizationStudyForm).filter(SensitizationStudyForm.sample_id == sample.id).all()
    return {r.form: r for r in rows}


def _meta(forms: Dict[str, SensitizationStudyForm], code: str) -> Dict[str, Any]:
    rec = forms.get(code)
    if rec and isinstance(rec.digital, dict) and isinstance(rec.digital.get("metadata"), dict):
        return rec.digital["metadata"]
    return {}


def _verified_sens_rows(db: Session, sample: SampleRecord, form: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    ws = sensitization_study.workspace(db, sample, form)
    verified = [r for r in ws["comparison"] if r.get("verified")]
    return verified, ws


def build_sensitization_report_readiness(db: Session, study: Study) -> Dict[str, Any]:
    sample = _find_sample(db, study)
    blocking_reasons: List[str] = []
    missing_fields: List[str] = []
    verified_counts: Dict[str, int] = {}
    source_summary: Dict[str, Any] = {}

    if sample is None:
        blocking_reasons.append("Bağlı Numune Takip kaydı bulunamadı.")
    elif sample.study_code_pending:
        blocking_reasons.append("Resmî çalışma kodu henüz atanmamış.")

    flags = sensitization_study.get_conditional_flags(db, sample) if sample else {
        "sds_pretreatment_enabled": False,
        "rechallenge_enabled": False,
    }

    forms_summary: List[Dict[str, Any]] = []
    traceability: List[Dict[str, Any]] = []
    fp_parts: List[str] = [study.export_study_code, f"sds={flags['sds_pretreatment_enabled']}", f"rech={flags['rechallenge_enabled']}"]

    # Check FM.092 Challenge (Tables 9-10)
    if sample is not None:
        ws92 = fm092.workspace(db, sample)
        ver92 = [r for r in ws92["comparison"] if r.get("verified")]
        unver_mism92 = sum(
            1 for r in ws92["comparison"]
            if not r.get("verified") and any(f["status"] == "MISMATCH" for f in r["fields"].values())
        )
        id_conf92 = sum(
            1 for r in ws92["comparison"]
            if any(f["status"] == "IDENTITY_CONFLICT" for f in r["fields"].values())
        )
        dig_miss92 = sum(
            1 for r in ws92["comparison"]
            if any(f["status"] == "DIGITAL_MISSING" for f in r["fields"].values())
        )
        ret92 = sum(
            1 for r in ws92["comparison"]
            if (r.get("verification") or {}).get("decision") in ("RETURNED", "RESCAN_REQUESTED")
        )
        total92 = len(ws92["digital"]["rows"])
        verified_counts["FM092"] = len(ver92)
        forms_summary.append({
            "form_code": "FM092",
            "label": "FM.092 — Challenge Skorları (Tablo 9–10)",
            "report_section": "Tablo 9–10",
            "digital_count": total92,
            "verified_count": len(ver92),
            "mismatch_count": unver_mism92,
            "has_source": bool(ws92.get("source_digest")),
        })
        source_summary["FM092"] = {
            "source_name": ws92.get("filename"),
            "verified_count": len(ver92),
            "mismatch_count": unver_mism92,
        }
        if not ws92.get("source_digest"):
            blocking_reasons.append("FM.092 (Challenge Skorları — Tablo 9–10): Taranmış kaynak PDF yüklenmemiş.")
        if ws92.get("source_issues"):
            blocking_reasons.append("FM.092 (Challenge): Kaynak taramada çözülmemiş çalışma kodu veya kimlik sorunu var.")
        if total92 == 0:
            blocking_reasons.append("FM.092 (Challenge Skorları — Tablo 9–10) dijital verisi henüz girilmemiş.")
        elif len(ver92) < total92:
            blocking_reasons.append(f"FM.092 (Challenge Skorları — Tablo 9–10): Tüm dijital satırlar doğrulanmamış ({len(ver92)}/{total92}).")
        if unver_mism92 > 0:
            blocking_reasons.append(f"FM.092 (Challenge) üzerinde çözülmemiş {unver_mism92} OCR uyuşmazlığı var.")
        if id_conf92 > 0:
            blocking_reasons.append(f"FM.092 (Challenge) üzerinde {id_conf92} adet grup/hayvan kimlik çelişkisi var.")
        if dig_miss92 > 0:
            blocking_reasons.append(f"FM.092 (Challenge): Taramada okunan ancak dijital kaydı eksik {dig_miss92} hayvan var.")
        if ret92 > 0:
            blocking_reasons.append(f"FM.092 (Challenge): İade edilmiş {ret92} hayvan kaydı var.")
        for r in ver92:
            ver = r.get("verification") or {}
            fp_parts.append(f"FM092:{r['animal']}:{r['digital_group']}:{r['fields']}:{ver.get('verified_by_id')}:{ver.get('verified_at')}")
            traceability.append({
                "form_code": "FM092",
                "report_section": "Tablo 9–10",
                "key": f"{r['digital_group']}|{r['animal']}",
                "source_pages": r.get("pages") or [],
                "verified_by": ver.get("verified_by_name"),
                "verified_at": ver.get("verified_at"),
                "reason": ver.get("reason"),
            })

        required_forms = [
            ("FM092_IND", "FM.092 İndüksiyon Skorları (Tablo 6–8)", "Tablo 6–8"),
            ("FM091", "FM.091 Klinik Gözlem (Tablo 1, 3, 4)", "Tablo 1, 3, 4"),
            ("FM090", "FM.090 Mortalite (Tablo 2)", "Tablo 2"),
            ("FM084", "FM.084 Vücut Ağırlığı (Tablo 5)", "Tablo 5"),
        ]
        if flags["rechallenge_enabled"]:
            required_forms.append(("FM092_RECH", "FM.092 Koşullu 2. Challenge (Tablo 10B)", "Tablo 10B"))

        for fcode, flabel, rsec in required_forms:
            ver_rows, ws = _verified_sens_rows(db, sample, fcode)
            unver_mism = [r for r in ws["comparison"] if r.get("status") == "MISMATCH" and not r.get("verified")]
            id_conf = [r for r in ws["comparison"] if r.get("status") == "IDENTITY_CONFLICT"]
            dig_miss = [r for r in ws["comparison"] if r.get("status") == "DIGITAL_MISSING"]
            ret_rows = [r for r in ws["comparison"] if (r.get("verification") or {}).get("decision") in ("RETURNED", "RESCAN_REQUESTED")]
            verified_counts[fcode] = len(ver_rows)
            forms_summary.append({
                "form_code": fcode,
                "label": flabel,
                "report_section": rsec,
                "digital_count": ws["total_digital_count"],
                "verified_count": len(ver_rows),
                "mismatch_count": len(unver_mism),
                "has_source": bool(ws.get("source")),
            })
            source_summary[fcode] = {
                "source_name": (ws.get("source") or {}).get("name"),
                "verified_count": len(ver_rows),
                "total_digital_count": ws["total_digital_count"],
                "mismatch_count": len(unver_mism),
            }
            if not ws.get("source"):
                blocking_reasons.append(f"{flabel}: Taranmış kaynak PDF yüklenmemiş.")
            if ws.get("issues"):
                blocking_reasons.append(f"{flabel}: Kaynak taramada çözülmemiş çalışma kodu veya kimlik sorunu var.")
            if ws["total_digital_count"] == 0:
                blocking_reasons.append(f"{flabel} için dijital kayıt girilmemiş.")
            elif len(ver_rows) < ws["total_digital_count"]:
                blocking_reasons.append(f"{flabel}: Tüm dijital kayıtlar doğrulanmamış ({len(ver_rows)}/{ws['total_digital_count']}).")
            if unver_mism:
                blocking_reasons.append(f"{flabel} üzerinde çözülmemiş {len(unver_mism)} OCR uyuşmazlığı var.")
            if id_conf:
                blocking_reasons.append(f"{flabel} üzerinde {len(id_conf)} kimlik çelişkisi var.")
            if dig_miss:
                blocking_reasons.append(f"{flabel}: Taramada okunan ancak dijital kaydı eksik {len(dig_miss)} gözlem var.")
            if ret_rows:
                blocking_reasons.append(f"{flabel}: İade edilmiş {len(ret_rows)} kayıt var.")
            for r in ver_rows:
                ver = r.get("verification") or {}
                fp_parts.append(f"{fcode}:{r['key']}:{r['digital']}:{ver.get('verified_by_id')}:{ver.get('verified_at')}")
                traceability.append({
                    "form_code": fcode,
                    "report_section": rsec,
                    "key": r["key"],
                    "source_pages": r.get("pages") or [],
                    "verified_by": ver.get("verified_by_name"),
                    "verified_at": ver.get("verified_at"),
                    "reason": ver.get("reason"),
                })

        forms = _load_sens_forms(db, sample)
        if not _meta(forms, "EX001").get("animals"):
            missing_fields.append("EX.001 hayvan kimlik ve grup listesi henüz kaydedilmemiş.")
        if not _meta(forms, "FM225"):
            missing_fields.append("FM.225 (3 faz ekstraksiyon hazırlama) kaydı henüz kaydedilmemiş.")
        if not (sample.lot_no or getattr(study, "test_item_batch", None)):
            missing_fields.append("Lot / Seri No bilgisi eksik.")

    fingerprint = hashlib.sha256("|".join(fp_parts).encode("utf-8")).hexdigest()[:16]
    return {
        "study_id": study.id,
        "study_code": study.display_study_code,
        "can_generate_draft_report": len(blocking_reasons) == 0,
        "blocking_reasons": blocking_reasons,
        "missing_fields": missing_fields,
        "verified_counts": verified_counts,
        "conditional_flags": flags,
        "source_summary": source_summary,
        "forms": forms_summary,
        "draft_fingerprint": fingerprint,
        "traceability": traceability,
    }


def _add_table(doc: DocxDocument, headers: List[str], rows: List[List[str]]) -> None:
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.style = "Table Grid"
    for c, h in enumerate(headers):
        cell = tbl.cell(0, c)
        cell.text = str(h)
        for p in cell.paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(8)
    for r_idx, row in enumerate(rows, start=1):
        for c, val in enumerate(row):
            cell = tbl.cell(r_idx, c)
            cell.text = "" if val is None else str(val)
            for p in cell.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(8)


def _animal_roster(forms: Dict[str, SensitizationStudyForm]) -> Dict[str, Dict[str, Any]]:
    roster: Dict[str, Dict[str, Any]] = {}
    for item in _meta(forms, "EX001").get("animals") or []:
        s_no = str(item.get("study_animal_no") or "").strip()
        if s_no:
            roster[s_no] = item
    return roster


def _sort_animal_key(val: Any) -> Tuple[int, str]:
    s = str(val or "").strip()
    return (0, f"{int(s):06d}") if s.isdigit() else (1, s)


def build_sensitization_study_plan_docx(db: Session, study: Study) -> bytes:
    """Generate Draft Study Plan (.docx) for Skin Sensitization GPMT strictly from this study's data."""
    sample = _find_sample(db, study)
    if sample and sample.study_code_pending:
        raise ValueError("Resmî çalışma kodu atanmadan Çalışma Planı üretilemez.")
    dates = _schedule_dates(db, study)
    forms = _load_sens_forms(db, sample)
    ex_meta = _meta(forms, "EX001")
    eth_meta = _meta(forms, "ETHICS")
    fm225_meta = _meta(forms, "FM225")
    fm024_meta = _meta(forms, "FM024")
    flags = sensitization_study.get_conditional_flags(db, sample) if sample else {
        "sds_pretreatment_enabled": False,
        "rechallenge_enabled": False,
    }

    study_code = study.display_study_code
    test_item = (sample.test_item_name if sample and sample.test_item_name else None) or study.test_item_name or "TBD"
    sponsor = (sample.sponsor_name if sample and sample.sponsor_name else None) or study.sponsor_name or "TBD"
    sd_name = study.study_director.full_name if study.study_director else ((sample.study_director_name if sample else None) or "TBD")
    polar_solv = (study.extraction_polar_solvent or (sample.extraction_polar_solvent if sample else None) or "TBD") if study.extraction_polar else "Uygulanmaz"
    nonpolar_solv = (study.extraction_non_polar_solvent or (sample.extraction_non_polar_solvent if sample else None) or "TBD") if study.extraction_non_polar else "Uygulanmaz"
    animals = ex_meta.get("animals") or []
    animal_count_txt = str(len(animals)) if animals else (str(study.animal_count) if study.animal_count else "TBD")

    doc = DocxDocument()
    h = doc.add_heading("GLP STUDY PLAN (DRAFT)", level=0)
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_sub = doc.add_paragraph(f"Skin Sensitization Potential of {test_item} in Guinea Pigs (Guinea Pig Maximization Test — GPMT)")
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER

    from app.services.sales_ops_workflow import resolve_tentative_study_plan_months
    tentative_months = resolve_tentative_study_plan_months(db, study)
    summary_exp_start = tentative_months[0] if tentative_months else dates["experiment_start"]
    summary_exp_end = tentative_months[1] if tentative_months else dates["experiment_completion"]

    _add_table(
        doc,
        ["Study Field", "Value"],
        [
            ["Study Number", study_code],
            ["Test Guideline", "ISO 10993-10:2021 (Guinea Pig Maximization Test)"],
            ["Test Item", test_item],
            ["Lot / Batch No.", (sample.lot_no if sample else None) or getattr(study, "test_item_batch", None) or "TBD"],
            ["Sponsor", sponsor],
            ["Test Facility", f"{FACILITY_NAME} — {FACILITY_ADDRESS}"],
            ["Study Director", sd_name],
            ["Study Initiation Date", _study_initiation_date(sample)],
            ["Experiment Start Date (Day -7 Acclimatization)", summary_exp_start],
            ["Intradermal Induction Date (Day 0)", dates["intradermal_day0"]],
            ["Topical Induction Date (Day 7)", dates["topical_day7"]],
            ["Challenge Application Date (Day 21)", dates["challenge_day21"]],
            ["Experiment Completion Date (Day 24)", summary_exp_end],
            ["Polar Vehicle", polar_solv],
            ["Non-Polar Vehicle", nonpolar_solv],
            ["Test System / Species", ex_meta.get("species") or getattr(study, "animal_species_strain", None) or "TBD"],
            ["Animal Count", animal_count_txt],
            ["Housing Temp / Humidity (FM.024)", f"{fm024_meta.get('temp_range') or 'TBD'} / {fm024_meta.get('humidity_range') or 'TBD'}"],
            ["HADYEK Protocol Approval", eth_meta.get("hadyek_no") or "TBD"],
            ["Conditional 10% SDS Pre-treatment (Day 6)", "Aktif (Bu çalışmada uygulanacak)" if flags["sds_pretreatment_enabled"] else "Kapalı (Koşullu — bu çalışmada etkinleştirilmedi)"],
            ["Conditional 2nd Challenge (Re-challenge)", "Aktif (Bu çalışmada uygulanacak)" if flags["rechallenge_enabled"] else "Kapalı (Koşullu — bu çalışmada etkinleştirilmedi)"],
        ],
    )

    doc.add_heading("4. STUDY SCHEDULE (31-DAY GPMT PHASE TIMELINE)", level=1)
    steps = (
        db.query(StudyStep)
        .filter(StudyStep.study_id == study.id, StudyStep.status != StepStatus.CANCELLED)
        .order_by(StudyStep.step_order.asc())
        .all()
    )
    app_date = next((s.planned_start.date() for s in steps if s.step_order == 3), None)
    sched_rows = []
    for st in steps:
        rel_day = f"Day {(st.planned_start.date() - app_date).days}" if app_date else f"Step {st.step_order}"
        sched_rows.append([
            str(st.step_order),
            rel_day,
            st.step_name,
            st.planned_start.strftime("%d.%m.%Y %H:%M"),
            st.planned_end.strftime("%d.%m.%Y %H:%M"),
        ])
    _add_table(doc, ["Order", "Relative Day", "Activity", "Planned Start", "Planned End"], sched_rows or [["-", "-", "Plan adımı yok", "-", "-"]])

    doc.add_heading("10. EXPERIMENTAL DESIGN & 3-PHASE EXTRACTION", level=1)
    _add_table(
        doc,
        ["Phase", "Planned Extraction Start", "Preparation Details (FM.225)"],
        [
            ["Phase 1 — Intradermal Induction (Day 0)", dates["ext1_start"], fm225_meta.get("intradermal_extraction") or "TBD"],
            ["Phase 2 — Topical Induction (Day 7)", dates["ext2_start"], fm225_meta.get("topical_extraction") or "TBD"],
            ["Phase 3 — Topical Challenge (Day 21)", dates["ext3_start"], fm225_meta.get("challenge_extraction") or "TBD"],
        ],
    )
    if flags["sds_pretreatment_enabled"]:
        doc.add_paragraph(f"Day 6 Conditional 10% SDS Pre-treatment: {ex_meta.get('sds_note') or 'Aktif — detaylar çalışma kaydından.'}")
    if flags["rechallenge_enabled"]:
        doc.add_paragraph(f"Conditional 2nd Challenge (Re-challenge): {ex_meta.get('rechallenge_reason') or 'Aktif — gerekçe çalışma kaydından.'}")

    doc.add_heading("APPROVAL SIGNATURES (DRAFT)", level=1)
    _add_table(
        doc,
        ["Role", "Name", "Signature", "Date"],
        [
            ["Study Director", sd_name, "", ""],
            ["Quality Assurance (QA)", study.qa_officer.full_name if getattr(study, "qa_officer", None) else "TBD", "", ""],
            ["Test Facility Management", "TBD", "", ""],
            ["Sponsor Representative", sponsor, "", ""],
        ],
    )

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_sensitization_draft_report_docx(db: Session, study: Study) -> bytes:
    """Generate Draft Report (.docx) for Skin Sensitization GPMT strictly from verified raw forms."""
    readiness = build_sensitization_report_readiness(db, study)
    if not readiness["can_generate_draft_report"]:
        raise ValueError(" ; ".join(readiness["blocking_reasons"]))

    sample = _find_sample(db, study)
    assert sample is not None
    dates = _schedule_dates(db, study)
    forms = _load_sens_forms(db, sample)
    roster = _animal_roster(forms)
    ex_meta = _meta(forms, "EX001")
    fm225_meta = _meta(forms, "FM225")
    flags = readiness["conditional_flags"]

    ws92 = fm092.workspace(db, sample)
    ver92 = [r for r in ws92["comparison"] if r.get("verified")]
    ver_ind, ws_ind = _verified_sens_rows(db, sample, "FM092_IND")
    ver_clin, ws_clin = _verified_sens_rows(db, sample, "FM091")
    ver_mort, ws_mort = _verified_sens_rows(db, sample, "FM090")
    ver_wt, ws_wt = _verified_sens_rows(db, sample, "FM084")
    ver_rech, ws_rech = (_verified_sens_rows(db, sample, "FM092_RECH") if flags["rechallenge_enabled"] else ([], None))

    study_code = study.display_study_code
    test_item = sample.test_item_name or study.test_item_name or "TBD"
    sponsor = sample.sponsor_name or study.sponsor_name or "TBD"
    sd_name = study.study_director.full_name if study.study_director else (sample.study_director_name or "TBD")

    doc = DocxDocument()
    h = doc.add_heading("DRAFT STUDY REPORT — SKIN SENSITIZATION (GPMT)", level=0)
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_sub = doc.add_paragraph(f"Study Number: {study_code} | Test Item: {test_item} | Guideline: ISO 10993-10")
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER

    _add_table(
        doc,
        ["Field", "Value"],
        [
            ["Study Number", study_code],
            ["Test Item", test_item],
            ["Lot / Batch No.", sample.lot_no or getattr(study, "test_item_batch", None) or "TBD"],
            ["Sponsor", sponsor],
            ["Test Facility", f"{FACILITY_NAME} — {FACILITY_ADDRESS}"],
            ["Study Director", sd_name],
            ["Study Initiation Date", _study_initiation_date(sample)],
            ["Experiment Start Date (Day -7)", dates["experiment_start"]],
            ["Intradermal Induction (Day 0)", dates["intradermal_day0"]],
            ["Topical Induction (Day 7)", dates["topical_day7"]],
            ["Challenge Application (Day 21)", dates["challenge_day21"]],
            ["Experiment Completion Date (Day 24)", dates["experiment_completion"]],
            ["Polar Vehicle", (sample.extraction_polar_solvent if sample else None) or study.extraction_polar_solvent or ("TBD" if study.extraction_polar else "Uygulanmaz")],
            ["Non-Polar Vehicle", (sample.extraction_non_polar_solvent if sample else None) or study.extraction_non_polar_solvent or ("TBD" if study.extraction_non_polar else "Uygulanmaz")],
            ["FM.225 Phase 1 (Intradermal)", fm225_meta.get("intradermal_extraction") or "TBD"],
            ["FM.225 Phase 2 (Topical)", fm225_meta.get("topical_extraction") or "TBD"],
            ["FM.225 Phase 3 (Challenge)", fm225_meta.get("challenge_extraction") or "TBD"],
            ["Housing Temp / Humidity (FM.024)", f"{_meta(forms, 'FM024').get('temp_range') or 'TBD'} / {_meta(forms, 'FM024').get('humidity_range') or 'TBD'}"],
        ],
    )

    if readiness["missing_fields"]:
        doc.add_heading("OPEN / MISSING SUPPORTING FIELDS (FOR SD & QA REVIEW)", level=2)
        for mf in readiness["missing_fields"]:
            doc.add_paragraph(f"• {mf}")

    # Section 14: Scientific Conclusion — strictly left to Study Director review!
    doc.add_heading("14. CONCLUSION (SCIENTIFIC EVALUATION — STUDY DIRECTOR REVIEW)", level=1)
    ch_pos_by_group: Dict[str, Tuple[int, int]] = {}
    for g in ("G1", "G2", "G3", "G4"):
        g_rows = [r for r in ver92 if r.get("digital_group") == g]
        pos = sum(
            1
            for r in g_rows
            if any(
                (r["fields"][fk]["digital"] is not None and int(r["fields"][fk]["digital"]) >= 1)
                for fk in ("lf24", "lf48")
            )
        )
        ch_pos_by_group[g] = (pos, len(g_rows))
    doc.add_paragraph(
        "Verified Challenge Left-Flank positive response counts (grade >= 1 at 24h or 48h): "
        + ", ".join(f"{g}: {pos}/{tot}" for g, (pos, tot) in ch_pos_by_group.items())
        + "."
    )
    doc.add_paragraph(
        "Bilimsel değerlendirme ve nihai sensitizasyon sonucu (sensitizer / non-sensitizer) "
        "Çalışma Yöneticisi (Study Director) incelemesine bırakılmıştır; taslak rapor otomatik bilimsel hüküm üretmez."
    )

    # Section 23: Tables 1 - 10
    doc.add_heading("23. TABLES (VERIFIED RAW DATA)", level=1)

    # Table 1: Clinical Signs Summary (from verified FM091)
    doc.add_heading("Table 1: CLINICAL SIGNS OF TOXICITY (SUMMARY — FM.091)", level=2)
    acclim_clin = [r for r in ver_clin if r["period"].startswith("D-")]
    main_clin = [r for r in ver_clin if not r["period"].startswith("D-")]
    def _clin_summary_row(label: str, subset: List[Dict[str, Any]]) -> List[str]:
        animals_seen = {r["animal"] for r in subset}
        normal_animals = {r["animal"] for r in subset if str(r["digital"]).strip().lower() in ("1", "normal", "n")}
        abn = sorted({str(r["digital"]) for r in subset if str(r["digital"]).strip().lower() not in ("1", "normal", "n")})
        signs = "Normal" if not abn else ", ".join(abn)
        return [label, signs, f"{len(normal_animals)}/{len(animals_seen)}" if animals_seen else "Veri yok"]

    _add_table(
        doc,
        ["Period", "Clinical Signs", "Normal / Observed Animals"],
        [
            _clin_summary_row("Acclimatization Period (Day -7 to -1)", acclim_clin),
            _clin_summary_row("Main Study (Day 0 to Day 24)", main_clin),
        ],
    )

    # Table 2: Mortality Summary (from verified FM090)
    doc.add_heading("Table 2: MORTALITY (SUMMARY — FM.090)", level=2)
    acclim_mort = [r for r in ver_mort if r["period"].startswith("D-")]
    main_mort = [r for r in ver_mort if not r["period"].startswith("D-")]
    def _mort_cnt(subset: List[Dict[str, Any]]) -> str:
        deaths = sum(1 for r in subset if r["field"].endswith("_mortality") and str(r["digital"]).strip().lower() in ("e", "evet", "yes", "1"))
        return f"{deaths} ölüm bildirimi ({len(subset)} doğrulanmış kontrol)"

    _add_table(
        doc,
        ["Period", "Mortality / Incidences"],
        [
            ["Acclimatization Period (Day -7 to -1)", _mort_cnt(acclim_mort)],
            ["Main Study (Day 0 to Day 24)", _mort_cnt(main_mort)],
        ],
    )

    # Tables 3 & 4: Individual Clinical Signs (Polar G1&G2, Non-Polar G3&G4)
    def _build_clin_table(title: str, groups: Tuple[str, str]) -> None:
        doc.add_heading(title, level=2)
        subset = [r for r in main_clin if r["group"] in groups]
        by_animal: Dict[Tuple[str, str], Dict[str, str]] = {}
        periods_used = sorted({r["period"] for r in subset}, key=lambda p: int(p[1:]) if p[1:].lstrip("-").isdigit() else 999)
        if not periods_used:
            periods_used = ["D0", "D24"]
        for r in subset:
            by_animal.setdefault((r["group"], r["animal"]), {})[r["period"]] = str(r["digital"])
        t_rows = []
        for (grp, a_no) in sorted(by_animal.keys(), key=lambda x: (x[0], _sort_animal_key(x[1]))):
            r_info = roster.get(a_no, {})
            t_rows.append([
                a_no,
                r_info.get("animal_id") or "-",
                grp,
                r_info.get("sex") or "-",
                *[by_animal[(grp, a_no)].get(p, "-") for p in periods_used],
            ])
        _add_table(doc, ["Study A.No.", "Animal ID (EX.001)", "Group", "Sex", *periods_used], t_rows or [["-", "-", "-", "-", *["-" for _ in periods_used]]])

    _build_clin_table("Table 3: CLINICAL SIGNS OF TOXICITY - INDIVIDUAL - POLAR GROUPS (G1 & G2) (FM.091)", ("G1", "G2"))
    _build_clin_table("Table 4: CLINICAL SIGNS OF TOXICITY - INDIVIDUAL - NON-POLAR GROUPS (G3 & G4) (FM.091)", ("G3", "G4"))

    # Table 5: Body Weight Individual (Day 0 & Day 24)
    doc.add_heading("Table 5: BODY WEIGHT - INDIVIDUAL - MAIN TEST (g) (FM.084)", level=2)
    wt_by_animal: Dict[Tuple[str, str], Dict[str, str]] = {}
    for r in ver_wt:
        wt_by_animal.setdefault((r["group"], r["animal"]), {})[r["period"]] = str(r["digital"])
    t5_rows = []
    for (grp, a_no) in sorted(wt_by_animal.keys(), key=lambda x: (x[0], _sort_animal_key(x[1]))):
        r_info = roster.get(a_no, {})
        t5_rows.append([
            a_no,
            r_info.get("animal_id") or "-",
            grp,
            r_info.get("sex") or "-",
            wt_by_animal[(grp, a_no)].get("ACCLIM", "-"),
            wt_by_animal[(grp, a_no)].get("D0", "-"),
            wt_by_animal[(grp, a_no)].get("D24", "-"),
        ])
    _add_table(doc, ["Study A.No.", "Animal ID (EX.001)", "Group", "Sex", "Acclim (g)", "Pre-treatment Day 0 (g)", "Pre-sacrifice Day 24 (g)"], t5_rows or [["-", "-", "-", "-", "-", "-", "-"]])

    # Table 6: Intradermal Injection (Sites 1-3 × 24h/48h × LSR/RSR × E/O)
    doc.add_heading("Table 6: INTRADERMAL INJECTION - MAIN STUDY - MAGNUSSON AND KLIGMAN GRADING SCALE (FM.092)", level=2)
    id_map: Dict[Tuple[str, str, str], Dict[str, str]] = {}
    for r in ver_ind:
        if r["period"] in sensitization_study.INTRADERMAL_PERIODS:
            # e.g. ID_24H_S1 -> hour=24H, site=1
            parts = r["period"].split("_")
            hr, site = parts[1], parts[2].removeprefix("S")
            id_map.setdefault((r["group"], r["animal"], site), {})[f"{hr}_{r['field']}"] = str(r["digital"])
    t6_rows = []
    for (grp, a_no, site) in sorted(id_map.keys(), key=lambda x: (x[0], _sort_animal_key(x[1]), x[2])):
        r_info = roster.get(a_no, {})
        vals = id_map[(grp, a_no, site)]
        t6_rows.append([
            a_no,
            grp,
            r_info.get("sex") or "-",
            site,
            vals.get("24H_lsr_e", "-"),
            vals.get("24H_lsr_o", "-"),
            vals.get("24H_rsr_e", "-"),
            vals.get("24H_rsr_o", "-"),
            vals.get("48H_lsr_e", "-"),
            vals.get("48H_lsr_o", "-"),
            vals.get("48H_rsr_e", "-"),
            vals.get("48H_rsr_o", "-"),
        ])
    _add_table(
        doc,
        ["A.No.", "Group", "Sex", "Site", "24h LSR E", "24h LSR O", "24h RSR E", "24h RSR O", "48h LSR E", "48h LSR O", "48h RSR E", "48h RSR O"],
        t6_rows or [["-", "-", "-", "-", "-", "-", "-", "-", "-", "-", "-", "-"]],
    )

    # Tables 7 & 8: Topical Induction (Polar G1&G2, Non-Polar G3&G4)
    def _build_topical_table(title: str, groups: Tuple[str, str]) -> None:
        doc.add_heading(title, level=2)
        top_map: Dict[Tuple[str, str], Dict[str, str]] = {}
        for r in ver_ind:
            if r["period"] in sensitization_study.TOPICAL_PERIODS and r["group"] in groups:
                top_map.setdefault((r["group"], r["animal"]), {})[f"{r['period']}_{r['field']}"] = str(r["digital"])
        rows_out = []
        for (grp, a_no) in sorted(top_map.keys(), key=lambda x: (x[0], _sort_animal_key(x[1]))):
            r_info = roster.get(a_no, {})
            v = top_map[(grp, a_no)]
            rows_out.append([
                a_no,
                grp,
                r_info.get("sex") or "-",
                v.get("TOP_1H_erythema", "-"),
                v.get("TOP_1H_oedema", "-"),
                v.get("TOP_24H_erythema", "-"),
                v.get("TOP_24H_oedema", "-"),
            ])
        _add_table(doc, ["A.No.", "Group", "Sex", "1h Erythema", "1h Oedema", "24h Erythema", "24h Oedema"], rows_out or [["-", "-", "-", "-", "-", "-", "-"]])

    _build_topical_table("Table 7: TOPICAL INDUCTION – POLAR GROUPS (G1 & G2) (FM.092)", ("G1", "G2"))
    _build_topical_table("Table 8: TOPICAL INDUCTION – NON-POLAR GROUPS (G3 & G4) (FM.092)", ("G3", "G4"))

    # Tables 9 & 10: First Challenge (Polar G1&G2, Non-Polar G3&G4) from verified FM092
    def _build_challenge_table(title: str, groups: Tuple[str, str]) -> None:
        doc.add_heading(title, level=2)
        g_rows = [r for r in ver92 if r.get("digital_group") in groups]
        rows_out = []
        for r in sorted(g_rows, key=lambda x: (x.get("digital_group") or "", _sort_animal_key(x["animal"]))):
            a_str = str(r["animal"])
            r_info = roster.get(a_str, {})
            f = r["fields"]
            rows_out.append([
                a_str,
                r_info.get("animal_id") or "-",
                r["digital_group"] or "-",
                r_info.get("sex") or "-",
                "-" if f["lf24"]["digital"] is None else str(f["lf24"]["digital"]),
                "-" if f["rf24"]["digital"] is None else str(f["rf24"]["digital"]),
                "-" if f["lf48"]["digital"] is None else str(f["lf48"]["digital"]),
                "-" if f["rf48"]["digital"] is None else str(f["rf48"]["digital"]),
            ])
        _add_table(
            doc,
            ["A.No.", "Animal ID (EX.001)", "Group", "Sex", "Day 23 (24h) Left Flank", "Day 23 (24h) Right Flank", "Day 24 (48h) Left Flank", "Day 24 (48h) Right Flank"],
            rows_out or [["-", "-", "-", "-", "-", "-", "-", "-"]],
        )

    _build_challenge_table("Table 9: TOPICAL APPLICATION - CHALLENGE – POLAR GROUP (G1 & G2) (FM.092)", ("G1", "G2"))
    _build_challenge_table("Table 10: TOPICAL APPLICATION - CHALLENGE – NON-POLAR GROUP (G3 & G4) (FM.092)", ("G3", "G4"))

    # Conditional Table 10B ONLY when rechallenge_enabled=True
    if flags["rechallenge_enabled"]:
        doc.add_heading("Table 10B: CONDITIONAL 2ND CHALLENGE (RE-CHALLENGE) (FM.092)", level=2)
        rmap: Dict[Tuple[str, str], Dict[str, str]] = {}
        for r in ver_rech:
            rmap.setdefault((r["group"], r["animal"]), {})[f"{r['period']}_{r['field']}"] = str(r["digital"])
        r_out = []
        for (grp, a_no) in sorted(rmap.keys(), key=lambda x: (x[0], _sort_animal_key(x[1]))):
            v = rmap[(grp, a_no)]
            r_out.append([
                a_no, grp,
                v.get("RECH_24H_lf_score", "-"), v.get("RECH_24H_rf_score", "-"),
                v.get("RECH_48H_lf_score", "-"), v.get("RECH_48H_rf_score", "-"),
            ])
        _add_table(doc, ["A.No.", "Group", "24h LF", "24h RF", "48h LF", "48h RF"], r_out or [["-", "-", "-", "-", "-", "-"]])

    # Source Traceability Appendix
    doc.add_heading("APPENDIX: SOURCE TRACEABILITY & SECOND-PERSON VERIFICATION LOG", level=1)
    trace_rows = []
    for r in ver92:
        ver = r.get("verification") or {}
        trace_rows.append([
            "FM.092 (Challenge)",
            ws92.get("filename") or "Dijital kayıt",
            ",".join(str(p) for p in (r.get("pages") or [])) or "-",
            f"{r.get('digital_group')}/A{r['animal']}",
            r.get("entered_by_name") or "-",
            ver.get("verified_by_name") or "-",
            ver.get("reason") or "-",
        ])
    trace_groups = [
        ("FM.092 (İndüksiyon)", ver_ind, ws_ind),
        ("FM.091", ver_clin, ws_clin),
        ("FM.090", ver_mort, ws_mort),
        ("FM.084", ver_wt, ws_wt),
    ]
    if flags["rechallenge_enabled"] and ws_rech is not None:
        trace_groups.append(("FM.092 (2. Challenge)", ver_rech, ws_rech))
    for fcode, vrows, ws in trace_groups:
        src_name = (ws.get("source") or {}).get("name") or "Dijital kayıt"
        for r in vrows:
            ver = r.get("verification") or {}
            trace_rows.append([
                fcode,
                src_name,
                ",".join(str(p) for p in (r.get("pages") or [])) or "-",
                f"{r.get('group') or '-'} / {r.get('animal') or 'Tümü'} / {r.get('period')} / {r.get('field')} = {r.get('digital')}",
                r.get("entered_by_name") or "-",
                ver.get("verified_by_name") or "-",
                ver.get("reason") or "-",
            ])
    _add_table(doc, ["Form", "Source File", "Page(s)", "Observation", "Entered By", "Verified By", "Verification Note"], trace_rows)

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
