"""FM.060 Sponsor Agreement (.docx) generator using Nanolab's official FM.060 Rev 02 template."""

from __future__ import annotations

from datetime import date
import io
from pathlib import Path
from typing import Any, Dict, Literal, Optional

from docx import Document as DocxDocument
from pydantic import BaseModel, Field

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "templates" / "fm060_sponsor_agreement_template.docx"

LANGUAGE_NOTES = {
    "English": ("☑ English       ☐ Turkish     ☐ Both Language", "Only English Study Plan and Report is required and generated."),
    "Turkish": ("☐ English       ☑ Turkish     ☐ Both Language", "Only Turkish Study Plan and Report is required and generated."),
    "Both Language": ("☐ English       ☐ Turkish     ☑ Both Language", "Both English and Turkish Study Plan and Report are required and generated."),
}

REQUIRED_FM060_FIELDS = (
    ("sponsor_name", "Sponsor Adı"),
    ("sponsor_address", "Sponsor Adresi"),
    ("authorized_person", "Yetkili Kişi"),
    ("tax_office_no", "Vergi Dairesi / No"),
    ("studies_included", "Sözleşmeye Dahil Çalışmalar"),
    ("tentative_start", "Tahmini Başlangıç Tarihi"),
    ("tentative_end", "Tahmini Bitiş Tarihi"),
    ("tests_to_perform", "Gerçekleştirilecek Testler"),
    ("product_name", "Ürün / Cihaz Adı"),
    ("required_quantity", "Gereken Test Maddesi Miktarı"),
    ("quote_no", "Teklif No"),
    ("quote_date", "Teklif Tarihi"),
)


class FM060AgreementInput(BaseModel):
    sponsor_name: str = Field(default="", max_length=255)
    sponsor_address: str = Field(default="", max_length=500)
    authorized_person: str = Field(default="", max_length=255)
    phone: str = Field(default="", max_length=120)
    email: str = Field(default="", max_length=255)
    tax_office_no: str = Field(default="", max_length=255)
    agreement_note: str = Field(default="", max_length=255)
    studies_included: str = Field(default="", max_length=500)
    tentative_start: str = Field(default="", max_length=120)
    tentative_end: str = Field(default="", max_length=120)
    tests_to_perform: str = Field(default="", max_length=1000)
    report_language: Literal["English", "Turkish", "Both Language"] = "English"
    product_name: str = Field(default="", max_length=255)
    lot_no: str = Field(default="", max_length=120)
    required_quantity: str = Field(default="", max_length=255)
    planned_send_date: str = Field(default="", max_length=120)
    manufacture_date: str = Field(default="", max_length=120)
    expiry_date: str = Field(default="", max_length=120)
    storage_condition: str = Field(default="", max_length=255)
    quote_no: str = Field(default="", max_length=120)
    quote_date: str = Field(default="", max_length=120)


def _fmt_date_tr(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, date):
        return val.strftime("%d.%m.%Y")
    s = str(val).strip()
    if len(s) == 7 and s[4:5] == "-" and s[:4].isdigit() and s[5:7].isdigit():
        return f"{s[5:7]}.{s[:4]}"
    if len(s) >= 10 and s[4:5] == "-" and s[7:8] == "-":
        y, m, d = s[:10].split("-")
        return f"{d}.{m}.{y}"
    return s


def build_fm060_defaults(sample: Any, rev01: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Assemble pre-populated FM.060 contract values from SampleRecord + Steps 01–05 + Step 02 OCR."""
    steps = (rev01 or {}).get("steps") or {}
    s01 = steps.get("01") or {}
    s03 = steps.get("03") or {}
    s05 = steps.get("05") or {}
    s06 = steps.get("06") or {}
    saved = s06.get("fields") if isinstance(s06.get("fields"), dict) else {}

    contacts = getattr(sample, "contacts", None) or []
    first_contact = contacts[0] if contacts and isinstance(contacts[0], dict) else {}
    contact_name = str(first_contact.get("name") or "").strip()
    contact_email = str(first_contact.get("email") or "").strip()
    contact_phone = str(first_contact.get("phone") or "").strip()

    study_label = getattr(sample, "official_study_code", None) or getattr(sample, "request_code", None) or getattr(sample, "study_code", "")
    glp_tag = getattr(sample, "glp_type", None) or "GLP"
    analyses = str(getattr(sample, "requested_analysis", None) or s01.get("requested_analysis") or "").strip()
    default_studies = f"{study_label} ({glp_tag})" if study_label else ""

    tentative_start = _fmt_date_tr(
        s05.get("tentative_start_month")
        or s05.get("analysis_start_date")
        or getattr(sample, "planned_start", None)
        or getattr(sample, "experiment_start_date", None)
    )
    tentative_end = _fmt_date_tr(
        s05.get("tentative_end_month")
        or s05.get("analysis_end_date")
        or getattr(sample, "planned_end", None)
        or getattr(sample, "experiment_end_date", None)
    )

    defaults: Dict[str, Any] = {
        "sponsor_name": str(getattr(sample, "sponsor_name", None) or s01.get("sponsor_name") or "").strip(),
        "sponsor_address": str(getattr(sample, "sponsor_address", None) or "").strip(),
        "authorized_person": contact_name,
        "phone": contact_phone,
        "email": contact_email,
        "tax_office_no": "",
        "agreement_note": str(getattr(sample, "billing_company", None) or s01.get("billing_company") or "").strip(),
        "studies_included": default_studies,
        "tentative_start": tentative_start,
        "tentative_end": tentative_end,
        "tests_to_perform": analyses,
        "report_language": "English",
        "product_name": str(getattr(sample, "test_item_name", None) or s01.get("test_item_name") or "").strip(),
        "lot_no": str(getattr(sample, "lot_no", None) or "").strip(),
        "required_quantity": str(s03.get("required_quantity") or getattr(sample, "received_quantity", None) or "").strip(),
        "planned_send_date": _fmt_date_tr(getattr(sample, "expected_arrival_date", None)),
        "manufacture_date": str(getattr(sample, "manufacture_date", None) or "").strip(),
        "expiry_date": str(getattr(sample, "expiry_date", None) or "").strip(),
        "storage_condition": str(getattr(sample, "storage_condition", None) or "").strip(),
        "quote_no": str(getattr(sample, "quote_no", None) or s01.get("quote_no") or "").strip(),
        "quote_date": _fmt_date_tr(s01.get("quote_date")),
    }
    has_step05_monthly = bool(s05.get("tentative_start_month") or s05.get("tentative_end_month"))
    for k, v in saved.items():
        if k in ("tentative_start", "tentative_end") and has_step05_monthly:
            continue
        if k in defaults and v is not None and str(v).strip() != "":
            defaults[k] = str(v).strip()
    if defaults["report_language"] not in LANGUAGE_NOTES:
        defaults["report_language"] = "English"
    return defaults


def validate_fm060_fields(fields: Dict[str, Any]) -> list[str]:
    missing = []
    for key, label in REQUIRED_FM060_FIELDS:
        if not str(fields.get(key) or "").strip():
            missing.append(label)
    if not str(fields.get("phone") or "").strip() and not str(fields.get("email") or "").strip():
        missing.append("İletişim (Telefon veya E-posta)")
    return missing


def _set_cell_text(cell, value: str) -> None:
    text = str(value or "").strip() or "-"
    lines = text.splitlines() or ["-"]
    if cell.paragraphs:
        p0 = cell.paragraphs[0]
        if p0.runs:
            p0.runs[0].text = lines[0]
            for r in p0.runs[1:]:
                r.text = ""
        else:
            p0.text = lines[0]
        for extra_p in cell.paragraphs[1:]:
            extra_p._element.getparent().remove(extra_p._element)
        for ln in lines[1:]:
            cell.add_paragraph(ln)
    else:
        cell.text = text


def build_fm060_docx(fields: Dict[str, Any]) -> bytes:
    """Populate the clean FM.060 Sponsor Agreement template and return DOCX bytes."""
    if not TEMPLATE_PATH.is_file():
        raise FileNotFoundError(f"FM.060 şablonu bulunamadı: {TEMPLATE_PATH}")

    doc = DocxDocument(str(TEMPLATE_PATH))
    t0 = doc.tables[0]
    t1 = doc.tables[1]
    t2 = doc.tables[2]

    # Table 0 — Sponsor Information
    _set_cell_text(t0.rows[1].cells[1], fields.get("sponsor_name", ""))
    _set_cell_text(t0.rows[1].cells[4], fields.get("sponsor_address", ""))
    _set_cell_text(t0.rows[2].cells[1], fields.get("authorized_person", ""))
    phone = str(fields.get("phone") or "").strip() or "-"
    email = str(fields.get("email") or "").strip() or "-"
    _set_cell_text(t0.rows[2].cells[4], f"Phone: {phone}\nEmail: {email}")
    _set_cell_text(t0.rows[3].cells[1], fields.get("tax_office_no", ""))
    _set_cell_text(t0.rows[3].cells[4], fields.get("agreement_note", ""))

    # Table 1 — Technical Conditions & Test Item Information
    _set_cell_text(t1.rows[2].cells[1], fields.get("studies_included", ""))
    _set_cell_text(t1.rows[3].cells[1], _fmt_date_tr(fields.get("tentative_start", "")))
    _set_cell_text(t1.rows[3].cells[3], _fmt_date_tr(fields.get("tentative_end", "")))
    _set_cell_text(t1.rows[4].cells[1], fields.get("tests_to_perform", ""))

    lang = str(fields.get("report_language") or "English").strip()
    lang_choices, lang_note = LANGUAGE_NOTES.get(lang, LANGUAGE_NOTES["English"])
    _set_cell_text(t1.rows[5].cells[1], lang_choices)
    _set_cell_text(t1.rows[6].cells[1], lang_note)

    _set_cell_text(t1.rows[8].cells[1], fields.get("product_name", ""))
    _set_cell_text(t1.rows[9].cells[1], fields.get("lot_no", ""))
    _set_cell_text(t1.rows[10].cells[1], fields.get("required_quantity", ""))
    _set_cell_text(t1.rows[11].cells[1], _fmt_date_tr(fields.get("planned_send_date", "")))
    _set_cell_text(t1.rows[12].cells[1], fields.get("manufacture_date", ""))
    _set_cell_text(t1.rows[13].cells[1], fields.get("expiry_date", ""))
    _set_cell_text(t1.rows[14].cells[1], fields.get("storage_condition", ""))

    # Table 2 — Quotation reference (TR + EN)
    q_no = str(fields.get("quote_no") or "").strip() or "-"
    q_date = _fmt_date_tr(fields.get("quote_date", "")) or "-"
    q_cell = t2.rows[1].cells[0]
    for p in q_cell.paragraphs:
        if "{{QUOTE_NO}}" in p.text or "{{QUOTE_DATE}}" in p.text:
            updated = p.text.replace("{{QUOTE_NO}}", q_no).replace("{{QUOTE_DATE}}", q_date)
            if p.runs:
                p.runs[0].text = updated
                for r in p.runs[1:]:
                    r.text = ""
            else:
                p.text = updated

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
