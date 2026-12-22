"""Study Plan and verified Draft Report Word (.docx) builders for Acute Systemic Toxicity (ISO 10993-11).

All study metadata, animal numbers/IDs, schedule dates, and Section 22 tables are
derived strictly from the target study's own database records and verified raw forms
(FM.090 -> 22.1, FM.091 -> 22.2–22.4, FM.084 -> 22.5, EX.001 -> 7.2/22.6).
Zero reference study values (such as GLP2026-050) are ever copied as defaults.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import hashlib
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.sample import AcuteStudyForm, SampleRecord
from app.models.study import Study
from app.models.study_step import StepStatus, StudyStep
from app.services import acute_study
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


def _find_sample_for_study(db: Session, study: Study) -> Optional[SampleRecord]:
    return (
        db.query(SampleRecord)
        .filter(
            or_(
                SampleRecord.study_code == study.study_code,
                SampleRecord.official_study_code == study.study_code,
            )
        )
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
    dosing = by_order[3].planned_start.date() if 3 in by_order else None
    exp_end = study.target_end_date or (steps[-1].planned_end.date() if steps else None)
    ext_start = by_order[2].planned_start.date() if 2 in by_order else None
    return {
        "experiment_start": _fmt_date(exp_start),
        "acclimatization_start": _fmt_date(exp_start),
        "extraction_start": _fmt_date(ext_start),
        "administration_date": _fmt_date(dosing),
        "experiment_completion": _fmt_date(exp_end),
    }


def _load_forms(db: Session, sample: Optional[SampleRecord]) -> Dict[str, AcuteStudyForm]:
    if not sample:
        return {}
    rows = db.query(AcuteStudyForm).filter(AcuteStudyForm.sample_id == sample.id).all()
    return {r.form: r for r in rows}


def _form_meta(forms_meta: Dict[str, AcuteStudyForm], code: str) -> Dict[str, Any]:
    rec = forms_meta.get(code)
    if rec and isinstance(rec.digital, dict) and isinstance(rec.digital.get("metadata"), dict):
        return rec.digital["metadata"]
    return {}


def _merged_acute_meta(forms_meta: Dict[str, AcuteStudyForm]) -> Dict[str, Any]:
    ex = _form_meta(forms_meta, "EX001")
    eth = _form_meta(forms_meta, "ETHICS")
    f24 = _form_meta(forms_meta, "FM024")
    f225 = _form_meta(forms_meta, "FM225")
    return {
        **ex,
        "hadyek_no": eth.get("hadyek_no") or ex.get("hadyek_no"),
        "hadyek_date": eth.get("hadyek_date") or ex.get("hadyek_date"),
        "room_temp": f24.get("temp_range") or f24.get("room_temp") or ex.get("room_temp"),
        "room_humidity": f24.get("humidity_range") or f24.get("room_humidity") or ex.get("room_humidity"),
        "extraction_condition": f225.get("extraction_condition") or ex.get("extraction_condition"),
        "dose_volume": f225.get("dose_volume") or ex.get("dose_volume"),
    }


def _verified_rows(db: Session, sample: Optional[SampleRecord], form: str) -> List[Dict[str, Any]]:
    if not sample:
        return []
    ws = acute_study.workspace(db, sample, form)
    return [r for r in ws["comparison"] if r.get("verified") and r.get("digital") is not None]


def build_acute_report_readiness(db: Session, study: Study) -> Dict[str, Any]:
    """Summarize verified Acute raw data readiness, missing fields, and traceability."""
    sample = _find_sample_for_study(db, study)
    blocking: List[str] = []
    missing_fields: List[str] = []
    if not sample:
        blocking.append("Çalışmaya bağlı Numune & Çalışma Takip kaydı bulunamadı.")
        return {
            "can_generate_draft_report": False,
            "blocking_reasons": blocking,
            "missing_fields": missing_fields,
            "verified_counts": {},
            "forms": [],
            "draft_fingerprint": "missing-sample",
            "traceability": [],
        }

    if sample.study_code_pending:
        blocking.append("Resmî çalışma kodu atanmadan taslak rapor üretilemez.")

    forms_meta = _load_forms(db, sample)
    ex001_meta = _merged_acute_meta(forms_meta)
    animals = ex001_meta.get("animals") or []
    if not animals:
        missing_fields.append("EX.001 hayvan listesi / grup eşlemesi girilmemiş (çalışma içi hayvan no & kimlik).")
    if not ex001_meta.get("hadyek_no"):
        missing_fields.append("HADYEK etik kurul protokol no / tarih bilgisi eksik (Bölüm 9).")
    if not ex001_meta.get("room_temp") or not ex001_meta.get("room_humidity"):
        missing_fields.append("FM.024 oda sıcaklık / nem aralığı eksik (Bölüm 7.3).")

    verified_counts: Dict[str, int] = {}
    form_summaries: List[Dict[str, Any]] = []
    traceability: List[Dict[str, Any]] = []
    fp_parts: List[str] = [study.export_study_code]

    for form_code, report_sec in (("FM090", "22.1"), ("FM091", "22.2–22.4"), ("FM084", "22.5")):
        ws = acute_study.workspace(db, sample, form_code)
        ver_rows = [r for r in ws["comparison"] if r.get("verified")]
        unver_mismatches = [r for r in ws["comparison"] if r.get("status") == "MISMATCH" and not r.get("verified")]
        id_conflicts = [r for r in ws["comparison"] if r.get("status") == "IDENTITY_CONFLICT"]
        digital_missing = [r for r in ws["comparison"] if r.get("status") == "DIGITAL_MISSING"]
        returned_rows = [r for r in ws["comparison"] if (r.get("verification") or {}).get("decision") in ("RETURNED", "RESCAN_REQUESTED")]
        verified_counts[form_code] = len(ver_rows)
        form_summaries.append({
            "form_code": form_code,
            "label": ws["label"],
            "report_section": report_sec,
            "digital_count": ws["total_digital_count"],
            "verified_count": len(ver_rows),
            "mismatch_count": len(unver_mismatches),
            "has_source": bool(ws["source"]),
        })
        if not ws["source"]:
            blocking.append(f"{ws['label']} (Bölüm {report_sec}): Taranmış kaynak PDF yüklenmemiş.")
        if ws["issues"]:
            blocking.append(f"{ws['label']}: Kaynak taramada çözülmemiş sayfa / çalışma kodu sorunu var.")
        if ws["total_digital_count"] == 0:
            blocking.append(f"{ws['label']} (Bölüm {report_sec}): Dijital gözlem kaydı girilmemiş.")
        elif len(ver_rows) < ws["total_digital_count"]:
            blocking.append(
                f"{ws['label']} (Bölüm {report_sec}): Tüm dijital kayıtlar ikinci kişi tarafından doğrulanmamış "
                f"({len(ver_rows)}/{ws['total_digital_count']})."
            )
        if unver_mismatches:
            blocking.append(f"{ws['label']}: {len(unver_mismatches)} adet çözülmemiş OCR/dijital uyuşmazlığı var.")
        if id_conflicts:
            blocking.append(f"{ws['label']}: {len(id_conflicts)} adet kimlik/grup çelişkisi var.")
        if digital_missing:
            blocking.append(f"{ws['label']}: Taramada okunan ancak dijital kaydı eksik {len(digital_missing)} gözlem var.")
        if returned_rows:
            blocking.append(f"{ws['label']}: Düzeltmeye veya yeniden taramaya iade edilmiş {len(returned_rows)} satır var.")
        for r in ver_rows:
            ver = r.get("verification") or {}
            fp_parts.append(f"{form_code}:{r['key']}:{r['digital']}:{ver.get('verified_by_id')}:{ver.get('verified_at')}")
            traceability.append({
                "form_code": form_code,
                "report_section": report_sec,
                "key": r["key"],
                "group": r["group"],
                "animal": r["animal"],
                "period": r["period"],
                "field": r["field"],
                "value": r["digital"],
                "source_pages": r["pages"],
                "verified_by": ver.get("verified_by_name"),
                "verified_at": ver.get("verified_at"),
                "reason": ver.get("reason"),
            })

    fingerprint = hashlib.sha256("|".join(fp_parts).encode("utf-8")).hexdigest()[:16]
    return {
        "can_generate_draft_report": len(blocking) == 0,
        "blocking_reasons": blocking,
        "missing_fields": missing_fields,
        "verified_counts": verified_counts,
        "forms": form_summaries,
        "draft_fingerprint": fingerprint,
        "traceability": traceability,
    }


def _add_kv_table(doc: DocxDocument, rows: List[Tuple[str, str]]) -> None:
    tbl = doc.add_table(rows=len(rows), cols=3)
    tbl.style = "Table Grid"
    for i, (k, v) in enumerate(rows):
        tbl.rows[i].cells[0].text = k
        tbl.rows[i].cells[1].text = ":"
        tbl.rows[i].cells[2].text = str(v if v not in (None, "") else "TBD")


def _add_grid_table(doc: DocxDocument, headers: List[str], body: List[List[str]]) -> None:
    tbl = doc.add_table(rows=1 + len(body), cols=len(headers))
    tbl.style = "Table Grid"
    for c, h in enumerate(headers):
        tbl.rows[0].cells[c].text = h
    for r_idx, row in enumerate(body, 1):
        for c, val in enumerate(row):
            tbl.rows[r_idx].cells[c].text = str(val if val not in (None, "") else "—")


def _extract_solvents(sample: Optional[SampleRecord], study: Study) -> Tuple[str, str]:
    polar = (
        (getattr(sample, "extraction_polar_solvent", None) if sample else None)
        or getattr(study, "extraction_polar_solvent", None)
        or ("TBD" if getattr(study, "extraction_polar", None) is True else "Uygulanmaz")
    )
    non_polar = (
        (getattr(sample, "extraction_non_polar_solvent", None) if sample else None)
        or getattr(study, "extraction_non_polar_solvent", None)
        or ("TBD" if getattr(study, "extraction_non_polar", None) is True else "Uygulanmaz")
    )
    return polar, non_polar


def build_acute_study_plan_docx(db: Session, study: Study) -> bytes:
    """Build Acute Systemic Toxicity Draft Study Plan (.docx) from live study & schedule data."""
    sample = _find_sample_for_study(db, study)
    if sample and sample.study_code_pending:
        raise ValueError("Resmî çalışma kodu atanmadan Çalışma Planı üretilemez.")
    code = study.export_study_code
    dates = _schedule_dates(db, study)
    init_date = _study_initiation_date(sample)
    forms_meta = _load_forms(db, sample)
    ex001 = _merged_acute_meta(forms_meta)
    animals = ex001.get("animals") or []
    polar_s, non_polar_s = _extract_solvents(sample, study)

    item_name = (sample.test_item_name if sample and sample.test_item_name else study.test_item_name) or "TBD"
    sponsor = (sample.sponsor_name if sample and sample.sponsor_name else study.sponsor_name) or "TBD"
    sd_name = (sample.study_director_name if sample and sample.study_director_name else None) or (
        study.study_director.full_name if getattr(study, "study_director", None) else "TBD"
    )
    species = ex001.get("species") or "TBD"
    strain = ex001.get("strain") or "TBD"
    route = ex001.get("route") or "TBD"
    dose_volume = ex001.get("dose_volume") or "TBD"
    sex_label = ex001.get("sex") or "TBD"

    doc = DocxDocument()
    p = doc.add_paragraph("STUDY PLAN (DRAFT)")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.runs[0].bold = True
    p.runs[0].font.size = Pt(14)

    _add_kv_table(doc, [
        ("STUDY NUMBER", code),
        ("STUDY TITLE", f"Acute Systemic Toxicity of {item_name} Extract"),
        ("TEST GUIDELINE", "ISO 10993-11:2017"),
        ("SPONSOR", sponsor),
        ("TEST FACILITY", f"{FACILITY_NAME}, {FACILITY_ADDRESS}"),
        ("STUDY DIRECTOR", sd_name),
    ])

    doc.add_heading("1. STUDY OBJECTIVE", level=1)
    doc.add_paragraph(
        f"The aim of this single-dose acute systemic toxicity study ({code}) is to evaluate the acute systemic toxicity "
        f"potential of extracts of {item_name} in accordance with ISO 10993-11 and OECD Principles of GLP."
    )

    from app.services.sales_ops_workflow import resolve_tentative_study_plan_months
    tentative_months = resolve_tentative_study_plan_months(db, study)
    summary_exp_start = tentative_months[0] if tentative_months else dates["experiment_start"]
    summary_exp_end = tentative_months[1] if tentative_months else dates["experiment_completion"]

    doc.add_heading("4. STUDY SCHEDULE (TENTATIVE)", level=1)
    _add_kv_table(doc, [
        ("Study Initiation Date", init_date),
        ("Experiment Start Date (Day -5)", summary_exp_start),
        ("Extraction Setup (Day -3, 72h / 37°C)", dates["extraction_start"]),
        ("Administration of Test Item (Day 0)", dates["administration_date"]),
        ("Experiment Completion Date (Day 3)", summary_exp_end),
        ("Study Completion Date", "TBD"),
    ])

    doc.add_heading("5. MATERIALS AND METHODS — Test Item Details", level=1)
    _add_kv_table(doc, [
        ("Name of the test item", item_name),
        ("LOT No.", (sample.lot_no if sample else None) or "TBD"),
        ("Manufactured date", (sample.manufacture_date if sample else None) or "TBD"),
        ("Date of Expiry", (sample.expiry_date if sample else None) or "TBD"),
        ("Storage condition", (sample.storage_condition if sample else None) or "TBD"),
        ("Polar Solvent", polar_s),
        ("Non-Polar Solvent", non_polar_s),
    ])

    doc.add_heading("6. TEST SYSTEM & GROUPING", level=1)
    _add_kv_table(doc, [
        ("Species", species),
        ("Strain / Breed", strain),
        ("Sex", sex_label),
        ("Route of Administration", route),
        ("Dose Volume", dose_volume),
        ("Registered Animals (EX.001)", str(len(animals)) if animals else "TBD"),
        ("HADYEK Protocol No. / Date", f"{ex001.get('hadyek_no') or 'TBD'} / {ex001.get('hadyek_date') or 'TBD'}"),
    ])

    if animals:
        group_counts: Dict[str, int] = {}
        for a in animals:
            g = a.get("group") or "TBD"
            group_counts[g] = group_counts.get(g, 0) + 1
        _add_grid_table(
            doc,
            ["Group", "Role / Extract", "Dose Volume", "Sex", "Number of Animals"],
            [
                [
                    g,
                    {"G1": f"Polar Extract ({polar_s})", "G2": f"Polar Control ({polar_s})",
                     "G3": f"Non-Polar Extract ({non_polar_s})", "G4": f"Non-Polar Control ({non_polar_s})"}.get(g, g),
                    dose_volume,
                    sex_label,
                    str(cnt),
                ]
                for g, cnt in sorted(group_counts.items())
            ],
        )

    doc.add_heading("9. EXPERIMENTAL DESIGN & OBSERVATIONS", level=1)
    doc.add_paragraph(
        "Observations include twice-daily mortality/morbidity (FM.090), daily cage-side and post-dose clinical signs "
        "(FM.091: Immediate, 4h, 24h, 48h, 72h as recorded), and body weights (FM.084: Acclimatization, Day 0, Day 1, Day 2, Day 3)."
    )

    doc.add_heading("25. STUDY PLAN AGREEMENT (APPROVALS)", level=1)
    _add_kv_table(doc, [
        ("Study Director", f"{sd_name} — Signature & Date: ___________________"),
        ("Quality Assurance", "Signature & Date: ___________________"),
        ("Test Facility Management", "Signature & Date: ___________________"),
        ("Sponsor Representative", "Signature & Date: ___________________"),
    ])

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_acute_draft_report_docx(db: Session, study: Study) -> bytes:
    """Build verified Acute Systemic Toxicity Draft Report (.docx) mirroring GLP2026-050 sections & Tables 22.1–22.6."""
    readiness = build_acute_report_readiness(db, study)
    if not readiness["can_generate_draft_report"]:
        raise ValueError("; ".join(readiness["blocking_reasons"]))

    sample = _find_sample_for_study(db, study)
    code = study.export_study_code
    dates = _schedule_dates(db, study)
    init_date = _study_initiation_date(sample)
    forms_meta = _load_forms(db, sample)
    ex001 = _merged_acute_meta(forms_meta)
    animals = ex001.get("animals") or []
    animal_id_by_no = {str(a.get("study_animal_no")): (a.get("animal_id") or "—") for a in animals}
    sex_by_no = {str(a.get("study_animal_no")): (a.get("sex") or ex001.get("sex") or "TBD") for a in animals}
    polar_s, non_polar_s = _extract_solvents(sample, study)

    item_name = (sample.test_item_name if sample and sample.test_item_name else study.test_item_name) or "TBD"
    sponsor = (sample.sponsor_name if sample and sample.sponsor_name else study.sponsor_name) or "TBD"
    sd_name = (sample.study_director_name if sample and sample.study_director_name else None) or (
        study.study_director.full_name if getattr(study, "study_director", None) else "TBD"
    )

    v_fm090 = _verified_rows(db, sample, "FM090")
    v_fm091 = _verified_rows(db, sample, "FM091")
    v_fm084 = _verified_rows(db, sample, "FM084")

    # Determine actual animal roster from EX.001 or verified rows (never hardcoded 20!)
    roster_nos: List[str] = [str(a["study_animal_no"]) for a in animals] if animals else sorted(
        {str(r["animal"]) for r in (v_fm091 + v_fm084) if r.get("animal")},
        key=lambda x: (int(x) if x.isdigit() else 999999, x),
    )
    total_animals = len(roster_nos) or 0

    # --- Compute Section 22.1 Mortality Summary strictly from verified FM.090 rows ---
    def _count_dead(rows: List[Dict[str, Any]], periods: set[str]) -> int:
        dead_animals: set[str] = set()
        yes_hits = 0
        for r in rows:
            if r["period"] not in periods:
                continue
            if r["field"].endswith("_mortality"):
                if acute_study.comparable("FM090", r["field"], r["digital"]) == "yes":
                    yes_hits += 1
            elif r["field"].endswith("_affected"):
                val = (r["digital"] or "").strip()
                if val and val not in ("-", "—", "0", "None", "Yok", "Hayır"):
                    for token in val.replace(";", ",").split(","):
                        if token.strip():
                            dead_animals.add(token.strip())
        return len(dead_animals) if dead_animals else yes_hits

    acclim_periods = {"D-5", "D-4", "D-3", "D-2", "D-1"}
    treat_periods = {"D0", "D1", "D2", "D3"}
    acclim_dead = _count_dead(v_fm090, acclim_periods)
    treat_dead = _count_dead(v_fm090, treat_periods)

    # --- Compute Section 22.2–22.4 Clinical Signs strictly from verified FM.091 rows ---
    def _clinical_normal_count(rows: List[Dict[str, Any]], periods: set[str]) -> Tuple[int, int]:
        by_animal: Dict[str, List[str]] = {}
        for r in rows:
            if r["period"] in periods and r.get("animal"):
                by_animal.setdefault(str(r["animal"]), []).append(str(r["digital"]).strip())
        if not by_animal:
            return 0, total_animals
        normal = sum(1 for vals in by_animal.values() if all(v in ("1", "normal", "Normal") for v in vals))
        return normal, max(total_animals, len(by_animal))

    acclim_norm, acclim_den = _clinical_normal_count(v_fm091, acclim_periods)
    treat_clin_periods = {"D0", "D1", "D2", "D3", "IMMEDIATE", "4H", "24H", "48H", "72H"}
    treat_norm, treat_den = _clinical_normal_count(v_fm091, treat_clin_periods)

    # --- Build DOCX ---
    doc = DocxDocument()
    p = doc.add_paragraph("DRAFT STUDY REPORT")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.runs[0].bold = True
    p.runs[0].font.size = Pt(14)

    _add_kv_table(doc, [
        ("STUDY NUMBER", code),
        ("STUDY TITLE", f"Acute Systemic Toxicity of {item_name} Extract"),
        ("TEST GUIDELINE", "ISO 10993-11:2017"),
        ("SPONSOR", sponsor),
        ("TEST FACILITY", f"{FACILITY_NAME}, {FACILITY_ADDRESS}"),
        ("STUDY DIRECTOR", sd_name),
        ("STUDY INITIATION DATE", init_date),
        ("STUDY COMPLETION DATE", "TBD (Draft Report)"),
    ])

    doc.add_heading("SUMMARY & CONCLUSION (PENDING STUDY DIRECTOR REVIEW)", level=1)
    doc.add_paragraph(
        f"Verified observations for study {code} ({item_name}): "
        f"Mortality — Acclimatization: {acclim_dead}/{total_animals}, Treatment: {treat_dead}/{total_animals}; "
        f"Clinical signs normal — Acclimatization: {acclim_norm}/{acclim_den}, Treatment: {treat_norm}/{treat_den}. "
        "Scientific interpretation and final toxicological conclusion remain pending Study Director review."
    )

    if readiness["missing_fields"]:
        doc.add_heading("MISSING / PENDING STUDY FIELDS", level=2)
        for mf in readiness["missing_fields"]:
            doc.add_paragraph(f"• {mf}")

    doc.add_heading("4. STUDY SCHEDULE", level=1)
    _add_kv_table(doc, [
        ("Study Initiation Date", init_date),
        ("Experiment Start Date", dates["experiment_start"]),
        ("Acclimatization Start Date", dates["acclimatization_start"]),
        ("Administration of Test Item", dates["administration_date"]),
        ("Experiment Completion Date", dates["experiment_completion"]),
        ("Study Completion Date", "TBD"),
    ])

    doc.add_heading("6.1 Test Item Details", level=1)
    _add_kv_table(doc, [
        ("Name of the test item", item_name),
        ("LOT No.", (sample.lot_no if sample else None) or "TBD"),
        ("Manufactured date", (sample.manufacture_date if sample else None) or "TBD"),
        ("Expiry date", (sample.expiry_date if sample else None) or "TBD"),
        ("Storage condition", (sample.storage_condition if sample else None) or "TBD"),
    ])

    doc.add_heading("7.2 Test System, 7.3 Housing & 9. HADYEK", level=1)
    _add_kv_table(doc, [
        ("Species / Strain", f"{ex001.get('species') or 'TBD'} / {ex001.get('strain') or 'TBD'}"),
        ("Sex / Number of animals", f"{ex001.get('sex') or 'TBD'} / {total_animals or 'TBD'}"),
        ("Housing Temperature / Humidity (FM.024)", f"{ex001.get('room_temp') or 'TBD'} / {ex001.get('room_humidity') or 'TBD'}"),
        ("HADYEK Protocol No. / Date", f"{ex001.get('hadyek_no') or 'TBD'} / {ex001.get('hadyek_date') or 'TBD'}"),
    ])
    if animals:
        doc.add_heading("EX.001 Animal Roster (Study Animal No. vs Animal ID)", level=2)
        _add_grid_table(
            doc,
            ["Study Animal No.", "Animal ID (EX.001)", "Group", "Sex"],
            [[str(a["study_animal_no"]), str(a.get("animal_id") or "—"), str(a.get("group") or "—"), str(a.get("sex") or "—")] for a in animals],
        )

    doc.add_heading("10.3 Preparation of Test and Control Extracts (FM.225)", level=1)
    extract_rows = []
    if getattr(study, "extraction_polar", True) is not False:
        extract_rows.append(["Polar Solvent Extract / Control", polar_s, dates["extraction_start"], dates["administration_date"]])
    if getattr(study, "extraction_non_polar", True) is not False:
        extract_rows.append(["Non-Polar Solvent Extract / Control", non_polar_s, dates["extraction_start"], dates["administration_date"]])
    _add_grid_table(
        doc,
        ["Solvent Extract", "Extraction Vehicle", "Start Date", "End Date"],
        extract_rows or [["Solvent Extract", "TBD", dates["extraction_start"], dates["administration_date"]]],
    )

    doc.add_heading("22. TABLES", level=1)

    # Table 22.1 Mortality (FM.090)
    doc.add_heading("Table 22.1: Mortality (Source: FM.090)", level=2)
    _add_grid_table(
        doc,
        ["Day of Observations", "Mortality", "Incidences"],
        [
            ["Acclimatization Period (Day -5 to -1)", "Mortality", f"{acclim_dead}/{total_animals}"],
            ["Treatment Phase (Day 0 to 3)", "Mortality", f"{treat_dead}/{total_animals}"],
        ],
    )

    # Table 22.2 Clinical Signs Summary (FM.091)
    doc.add_heading("Table 22.2: Clinical Signs Summary (Source: FM.091)", level=2)
    _add_grid_table(
        doc,
        ["Day of Observations", "Clinical Signs", "Frequency"],
        [
            ["Acclimatization Period (Day -5 to -1)", "Normal", f"{acclim_norm}/{acclim_den}"],
            ["Treatment Phase (Day 0 to 3)", "Normal", f"{treat_norm}/{treat_den}"],
        ],
    )

    # Table 22.3 Clinical Signs of Treatment Phase - Individual (FM.091) — STRICT DAY-ONLY GUARD!
    doc.add_heading("Table 22.3: Clinical Signs of Treatment Phase - Individual (Source: FM.091)", level=2)
    hourly_cols = ["IMMEDIATE", "4H", "24H", "48H", "72H"]
    daily_cols = ["D0", "D1", "D2", "D3"]
    recorded_treat_periods = {r["period"] for r in v_fm091 if r["period"] in treat_clin_periods}
    has_hourly = any(p in recorded_treat_periods for p in hourly_cols)
    has_daily_treat = any(p in recorded_treat_periods for p in daily_cols)
    # Never fabricate IMMEDIATE / 4H from D0! Show only the recorded observation granularity.
    t22_3_cols: List[Tuple[str, str]] = []
    if has_hourly:
        t22_3_cols.extend([("IMMEDIATE", "Immediate"), ("4H", "4 hours"), ("24H", "24 hours"), ("48H", "48 hours"), ("72H", "72 hours")])
    if has_daily_treat:
        t22_3_cols.extend([("D0", "Day 0 (Recorded)"), ("D1", "Day 1"), ("D2", "Day 2"), ("D3", "Day 3")])
    if not t22_3_cols:
        t22_3_cols = [("IMMEDIATE", "Immediate"), ("4H", "4 hours"), ("24H", "24 hours"), ("48H", "48 hours"), ("72H", "72 hours")]

    clin_lookup: Dict[Tuple[str, str, str], str] = {}
    group_by_animal: Dict[str, str] = {str(a["study_animal_no"]): str(a.get("group") or "—") for a in animals}
    for r in v_fm091:
        if r.get("animal"):
            clin_lookup[(str(r["animal"]), r["period"], r["field"])] = str(r["digital"])
            if r.get("group") and str(r["animal"]) not in group_by_animal:
                group_by_animal[str(r["animal"])] = str(r["group"])

    t22_3_body = []
    for ano in roster_nos:
        row_cells = [group_by_animal.get(ano, "—"), ano, animal_id_by_no.get(ano, "—")]
        for p_key, _ in t22_3_cols:
            row_cells.append(clin_lookup.get((ano, p_key, "clinical_sign"), "—"))
        t22_3_body.append(row_cells)
    _add_grid_table(doc, ["Group", "Study Animal No.", "Animal ID"] + [lbl for _, lbl in t22_3_cols], t22_3_body)
    if has_daily_treat and not has_hourly:
        doc.add_paragraph("Note: Only daily clinical observations (D0–D3) were recorded in FM.091; hourly columns (Immediate/4h/24h/48h/72h) were not fabricated.")

    # Table 22.4 Clinical Signs of Acclimatization Phase - Individual (FM.091)
    doc.add_heading("Table 22.4: Clinical Signs of Acclimatization Phase - Individual (Source: FM.091)", level=2)
    acclim_cols = ["D-5", "D-4", "D-3", "D-2", "D-1"]
    t22_4_body = [
        [ano, animal_id_by_no.get(ano, "—")] + [clin_lookup.get((ano, p_key, "clinical_sign"), "—") for p_key in acclim_cols]
        for ano in roster_nos
    ]
    _add_grid_table(doc, ["Study Animal No.", "Animal ID", "-5", "-4", "-3", "-2", "-1"], t22_4_body)

    # Table 22.5 Body Weight (g) (FM.084)
    doc.add_heading("Table 22.5: Body Weight (g) (Source: FM.084)", level=2)
    bw_lookup: Dict[Tuple[str, str], str] = {}
    for r in v_fm084:
        if r.get("animal"):
            bw_lookup[(str(r["animal"]), r["period"])] = str(r["digital"])
    t22_5_body = []
    for ano in roster_nos:
        acclim_w = bw_lookup.get((ano, "ACCLIM")) or bw_lookup.get((ano, "D-5")) or "—"
        d0_w = bw_lookup.get((ano, "D0"), "—")
        d1_w = bw_lookup.get((ano, "D1"), "—")
        d2_w = bw_lookup.get((ano, "D2"), "—")
        d3_w = bw_lookup.get((ano, "D3"), "—")
        pct_change = "—"
        try:
            v0 = Decimal(d0_w.replace(",", "."))
            v3 = Decimal(d3_w.replace(",", "."))
            if v0 > 0:
                pct_change = f"{((v3 - v0) / v0 * Decimal(100)):+.2f}%"
        except Exception:
            pass
        t22_5_body.append([ano, animal_id_by_no.get(ano, "—"), sex_by_no.get(ano, "TBD"), acclim_w, d0_w, d1_w, d2_w, d3_w, pct_change])
    _add_grid_table(
        doc,
        ["A.No.", "Animal ID", "Sex", "Acclimatization", "Pre Treatment (Day 0)", "Day 1", "Day 2", "End (Day 3)", "% Change (D0→D3)"],
        t22_5_body,
    )

    # Table 22.6 Administration Details
    doc.add_heading("Table 22.6: Administration Details", level=2)
    group_counts: Dict[str, int] = {}
    for ano in roster_nos:
        g = group_by_animal.get(ano, "—")
        group_counts[g] = group_counts.get(g, 0) + 1
    _add_grid_table(
        doc,
        ["Group", "Route", "Sex", "Sample / Vehicle", "Dose", "Animals per Group"],
        [
            [
                g,
                ex001.get("route") or "TBD",
                ex001.get("sex") or "TBD",
                {"G1": f"Test extract in {polar_s}", "G2": f"Control ({polar_s})",
                 "G3": f"Test extract in {non_polar_s}", "G4": f"Control ({non_polar_s})"}.get(g, g),
                ex001.get("dose_volume") or "TBD",
                str(cnt),
            ]
            for g, cnt in sorted(group_counts.items())
        ],
    )

    # Source Traceability Appendix
    doc.add_heading("APPENDIX: SOURCE TRACEABILITY (KAYNAK İZLENEBİLİRLİK)", level=1)
    _add_grid_table(
        doc,
        ["Form", "Report Section", "Group / Animal / Period", "Field", "Verified Value", "Scan Page(s)", "Verified By"],
        [
            [
                t["form_code"],
                t["report_section"],
                f"{t['group'] or '—'} / {t['animal'] or '—'} / {t['period']}",
                t["field"],
                str(t["value"]),
                ", ".join(str(p) for p in t["source_pages"]) or "Dijital",
                str(t["verified_by"] or "—"),
            ]
            for t in readiness["traceability"]
        ],
    )

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
