"""One-time additive CLI import engine for Study Status Excel workbooks.

Strictly read-only planning (`plan_study_status_import`) and strictly additive
transactional insertion (`apply_study_status_import`):
- NEVER updates or deletes existing SampleRecord, Study, User, or RolePermission rows.
- NEVER re-enables `/api/v1/samples/import-excel`.
- Assigns sequential `TLP{YEAR}-{NNN}` request codes (`needs_official_code=True`)
  while keeping any valid Excel study code editable in `official_study_code`.
- Prevents duplicates via multi-layer matching:
  1. Normalized study codes (Turkish folding, Unicode dash normalization, slash-compound expansion)
     against SampleRecord.(study_code, official_study_code, intake_request_code) and
     Study.(study_code, official_study_code, request_study_code).
  2. Source-row provenance `(source_file, sheet, row_no)` / `(sheet, row_no, content_hash)` from
     previously imported `workflow["_excel_source"]`.
  3. Content fingerprints (sponsor/billing + item + analysis with distinct test_item_code guard,
     test_item_code + analysis, sponsorless item + analysis + sales, and partial fallback fingerprints).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
import hashlib
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import unicodedata

import openpyxl
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.sample import SampleRecord
from app.models.study import Study
from app.services.protocol_registry import UnknownProtocolError
from app.services.sample_document_state import assign_sample_template, infer_sample_template_code
from app.services.sample_service import parse_date_any
from app.utils.facility_time import facility_today


_TURKISH_MONTHS: Dict[str, int] = {
    "ocak": 1,
    "subat": 2,
    "mart": 3,
    "nisan": 4,
    "mayis": 5,
    "haziran": 6,
    "temmuz": 7,
    "agustos": 8,
    "eylul": 9,
    "ekim": 10,
    "kasim": 11,
    "aralik": 12,
}

_ENGLISH_MONTHS: Dict[str, int] = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}

_DATE_SENTINELS = {
    "",
    "-",
    "—",
    "mevcut",
    "mevcut available",
    "available",
    "baslanmadi",
    "baslandi",
    "planning",
    "planlanan",
    "beklemede",
    "yok",
    "n a",
    "none",
}

_EXCEL_ERRORS = {
    "#REF!",
    "#N/A",
    "#VALUE!",
    "#NAME?",
    "#DIV/0!",
    "#NUM!",
    "#NULL!",
    "#GETTING_DATA",
    "#SPILL!",
    "#CALC!",
}

_CODE_SENTINELS = {
    "-",
    "—",
    "–",
    "NONE",
    "N/A",
    "NA",
    "YOK",
    "BEKLENIYOR",
    "IPTAL",
    "CANCELLED",
    "PLANNING",
    "BASLANMADI",
    "MEVCUT",
}

_VALID_STUDY_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9._/-]{0,99}$")
_UNICODE_DASHES_RE = re.compile(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

# Column / Pydantic safe length limits (aligned with SampleRecord and Rev.01 StepActionPayload)
_FIELD_MAX_LENGTHS: Dict[str, int] = {
    "test_item_code": 60,
    "quote_no": 100,
    "received_quantity": 100,
    "payment_status": 120,
    "test_laboratory": 120,
    "raw_status_text": 120,
    "requested_analysis": 255,
    "test_item_name": 255,
    "sponsor_name": 255,
    "billing_company": 255,
    "sales_manager": 255,
    "study_director_name": 255,
    "animal_consumable_status": 255,
}


def _ascii(value: Any) -> str:
    text = str(value or "").replace("ı", "i").replace("İ", "I")
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def normalize_text_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _ascii(value).lower()).strip()


def _is_excel_error(value: Any) -> bool:
    return isinstance(value, str) and value.strip().upper() in _EXCEL_ERRORS


def _coerce_scalar_str(value: Any) -> Optional[str]:
    """Convert scalar Excel cell to clean string; reject bools, NaN/Inf, and Excel error tokens."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        if value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    s = str(value)
    if s.strip().upper() in _EXCEL_ERRORS:
        return None
    return s


def normalize_study_code(value: Any) -> Optional[str]:
    """Normalize study/item code: fold Turkish chars, normalize Unicode dashes, strip whitespace."""
    raw = _coerce_scalar_str(value)
    if raw is None:
        return None
    folded = _UNICODE_DASHES_RE.sub("-", _ascii(raw))
    cleaned = re.sub(r"\s+", "", folded.strip().upper())
    if not cleaned or cleaned in _CODE_SENTINELS:
        return None
    return cleaned


def normalize_validated_study_code(value: Any) -> Tuple[Optional[str], Optional[str]]:
    """Return (valid_code, warning_message) for official_study_code column."""
    if _is_excel_error(value):
        return None, f"Excel formül hatası ({str(value).strip()}) çalışma kodu olarak okunmadı."
    raw = _coerce_scalar_str(value)
    if raw is None:
        return None, None
    stripped = raw.strip()
    if not stripped or _UNICODE_DASHES_RE.sub("-", stripped) in ("-", "--"):
        return None, None
    cleaned = normalize_study_code(raw)
    if cleaned is None:
        return None, None
    if not _VALID_STUDY_CODE_RE.fullmatch(cleaned):
        return None, f"Geçersiz çalışma kodu biçimi ({stripped!r}) — kod boş bırakıldı, manuel kontrol gerekli."
    return cleaned, None


def expand_study_code_variants(code: Optional[str]) -> Set[str]:
    """Expand compound slash codes like 'NGLP-2026-009/010/011' or 'GLP2025-033/034' into atomic keys."""
    norm = normalize_study_code(code)
    if not norm:
        return set()
    variants: Set[str] = {norm}
    if "/" in norm:
        parts = [p for p in norm.split("/") if p]
        if len(parts) >= 2:
            head = parts[0]
            variants.add(head)
            m = re.match(r"^(.+?[-_])(\d+)$", head)
            if m:
                prefix = m.group(1)
                for tail in parts[1:]:
                    if tail.isdigit():
                        variants.add(f"{prefix}{tail}")
                    else:
                        variants.add(tail)
            else:
                for tail in parts[1:]:
                    variants.add(tail)
    return variants


def _clean_text(value: Any) -> Optional[str]:
    raw = _coerce_scalar_str(value)
    if raw is None:
        return None
    text = re.sub(r"[ \t]+", " ", raw).strip()
    if not text or _UNICODE_DASHES_RE.sub("-", text) in ("-", "--"):
        return None
    return text


def _clean_multiline(value: Any) -> Optional[str]:
    raw = _coerce_scalar_str(value)
    if raw is None:
        return None
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
    joined = "\n".join(line for line in lines if line)
    if not joined or _UNICODE_DASHES_RE.sub("-", joined) in ("-", "--"):
        return None
    return joined


def parse_excel_date(value: Any) -> Optional[date]:
    """Parse Excel cell dates including Turkish/English month names; return None for sentinels."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if _is_excel_error(value):
        return None
    if isinstance(value, (int, float)):
        return None

    raw = re.sub(r"\s+", " ", str(value)).strip()
    if not raw:
        return None
    if normalize_text_key(raw) in _DATE_SENTINELS:
        return None

    # Strip trailing time part if string looks like "15.12.2026 00:00:00"
    date_part = re.sub(r"\s+\d{1,2}:\d{2}(?::\d{2})?$", "", raw).strip()
    direct = parse_date_any(date_part)
    if direct is not None:
        return direct

    # Turkish or English month-name dates like "5 Kasım 2026 Perşembe", "Perşembe, 5 Kasım 2026", "07 July 2026"
    ascii_norm = normalize_text_key(date_part)
    m = re.search(r"\b(\d{1,2})\s+([a-z]+)\s+(\d{4})\b", ascii_norm)
    if m:
        day_n = int(m.group(1))
        month_tok = m.group(2)
        year_n = int(m.group(3))
        month_n = _TURKISH_MONTHS.get(month_tok) or _ENGLISH_MONTHS.get(month_tok)
        if month_n:
            try:
                return date(year_n, month_n, day_n)
            except ValueError:
                return None
    return None


def _parse_date_with_warning(value: Any, col_label: str, warnings: List[str]) -> Optional[date]:
    if _is_excel_error(value):
        warnings.append(f"{col_label} hücresinde Excel formül hatası ({str(value).strip()}) — boş bırakıldı.")
        return None
    parsed = parse_excel_date(value)
    if parsed is None and value is not None and not isinstance(value, (bool, int, float)):
        raw = re.sub(r"\s+", " ", str(value)).strip()
        if raw and normalize_text_key(raw) not in _DATE_SENTINELS:
            warnings.append(f"{col_label} tarih olarak okunamadı ({raw!r}) — boş bırakıldı.")
    return parsed


def _looks_like_email_or_handle(token: str) -> bool:
    t = token.strip()
    if not t or " " in t:
        return False
    if "@" in t:
        return True
    # Preserve truncated domain-like handles (e.g. "stolzenburg.hygcen") that have dot + no spaces + lowercase
    return bool(re.fullmatch(r"[a-z0-9._%+\-]+\.[a-z0-9.\-]{2,}", t))


def parse_excel_contacts(value: Any) -> List[Dict[str, str]]:
    """Parse Excel contact cell into [{'name': ..., 'email': ...}] without inventing data."""
    raw = _clean_multiline(value)
    if not raw:
        return []

    # Collapse slash-newline ("Name /\nemail@domain") into single line before splitting entries
    collapsed = re.sub(r"\s*/\s*\n\s*", " / ", raw)
    raw_lines = [c.strip() for c in collapsed.splitlines() if c.strip()]

    entries: List[Dict[str, str]] = []
    for chunk in raw_lines:
        if _UNICODE_DASHES_RE.sub("-", chunk) in ("-", "--"):
            continue
        # If line is solely an email/handle and previous entry has no email, attach it to previous entry
        emails = _EMAIL_RE.findall(chunk)
        stripped_no_angles = chunk.strip("<>() ")
        if (
            entries
            and not entries[-1]["email"]
            and (
                (len(emails) == 1 and stripped_no_angles == emails[0])
                or _looks_like_email_or_handle(stripped_no_angles)
            )
        ):
            entries[-1]["email"] = emails[0] if emails else stripped_no_angles
            continue

        if "/" in chunk:
            left, right = chunk.split("/", 1)
            left_s = left.strip(" <>")
            right_s = right.strip(" <>")
            right_emails = _EMAIL_RE.findall(right_s)
            if right_emails:
                for idx, em in enumerate(right_emails):
                    entries.append({"name": left_s if idx == 0 else "", "email": em})
            elif _looks_like_email_or_handle(right_s):
                entries.append({"name": left_s, "email": right_s})
            else:
                # Two person names separated by "/" (e.g., "Bora MALTEPE / Sinem KİRAZ")
                if left_s:
                    entries.append({"name": left_s, "email": ""})
                if right_s:
                    entries.append({"name": right_s, "email": ""})
            continue

        if emails:
            cleaned_name = chunk
            for em in emails:
                cleaned_name = cleaned_name.replace(f"<{em}>", " ").replace(em, " ")
            cleaned_name = re.sub(r"\s+", " ", cleaned_name).strip(" -/,;<>()")
            for idx, em in enumerate(emails):
                entries.append({"name": cleaned_name if idx == 0 else "", "email": em})
        else:
            entries.append({"name": chunk.strip(" <>"), "email": ""})
    return entries


def _parse_glp_status(raw: Any, *, lab_arrival: Optional[date]) -> str:
    nk = normalize_text_key(raw)
    if any(k in nk for k in ("iptal", "cancel")):
        return "CANCELLED"
    if any(k in nk for k in ("biten", "finished", "bitten", "tamamland")):
        return "COMPLETED"
    if any(k in nk for k in ("devam", "devem", "on going", "ongoing")):
        return "ONGOING"
    if "plan" in nk:
        return "PLANNED"
    if any(k in nk for k in ("beklen", "expected")):
        return "EXPECTED"
    return "PLANNED" if lab_arrival else "EXPECTED"


def _parse_glp_type(raw: Any, *, default: str = "GLP") -> str:
    nk = normalize_text_key(raw)
    if not nk:
        return default
    if "non" in nk or "nonglp" in nk.replace(" ", ""):
        return "NON-GLP"
    if "glp" in nk:
        return "GLP"
    return default


def _parse_serial(value: Any) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        n = int(value)
        return n if n > 0 else None
    if isinstance(value, int):
        return value if value > 0 else None
    s = str(value).strip()
    return int(s) if s.isdigit() and int(s) > 0 else None


@dataclass
class ExcelRowCandidate:
    sheet: str
    row_no: int
    source_file: str
    serial_no: Optional[int]
    glp_type: str
    official_study_code: Optional[str]
    requested_analysis: Optional[str]
    test_item_name: Optional[str]
    study_director_name: Optional[str]
    billing_company: Optional[str]
    sponsor_name: Optional[str]
    contacts: List[Dict[str, str]]
    sales_manager: Optional[str]
    quote_no: Optional[str]
    istanbul_arrival_date: Optional[date]
    lab_arrival_date: Optional[date]
    test_item_code: Optional[str]
    test_laboratory: Optional[str]
    received_quantity: Optional[str]
    animal_consumable_status: Optional[str]
    animal_procurement_date: Optional[date]
    planned_start: Optional[date]
    planned_end: Optional[date]
    experiment_start_date: Optional[date]
    experiment_end_date: Optional[date]
    draft_report_date: Optional[date]
    final_report_date: Optional[date]
    payment_status: Optional[str]
    study_agreement_date: Optional[date]
    stored_status: str
    raw_status_text: Optional[str]
    raw_start_text: Optional[str]
    sample_status: Optional[str]
    sample_note: Optional[str]
    parse_warnings: List[str] = field(default_factory=list)


def _row_content_hash(row: ExcelRowCandidate) -> str:
    payload = "|".join(
        [
            row.glp_type,
            normalize_text_key(row.sponsor_name),
            normalize_text_key(row.billing_company),
            normalize_text_key(row.test_item_name),
            normalize_text_key(row.requested_analysis),
            normalize_study_code(row.test_item_code) or "",
            normalize_text_key(row.quote_no),
            normalize_text_key(row.sales_manager),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def load_study_status_rows(
    xlsx_path: Path,
    *,
    include_codeless_nonglp: bool = True,
) -> List[ExcelRowCandidate]:
    """Read GLP Medikal and Fiziksel Kimyasal non-GLP sheets without modifying or guessing data."""
    xlsx_path = Path(xlsx_path)
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    candidates: List[ExcelRowCandidate] = []
    try:
        glp_sheet_name = next(
            (n for n in wb.sheetnames if normalize_text_key(n) == "glp medikal"),
            None,
        )
        non_glp_name = next(
            (n for n in wb.sheetnames if "fiziksel" in normalize_text_key(n)),
            None,
        )
        if not glp_sheet_name and not non_glp_name:
            raise ValueError(
                f"Beklenen 'GLP Medikal' veya 'Fiziksel Kimyasal non-GLP' sayfası bulunamadı. "
                f"Mevcut sayfalar: {wb.sheetnames}"
            )

        # 1. GLP Medikal sheet
        if glp_sheet_name:
            ws = wb[glp_sheet_name]
            hdr_rows = list(ws.iter_rows(min_row=7, max_row=7, max_col=10, values_only=True))
            if hdr_rows:
                hdr_b = normalize_text_key(hdr_rows[0][1] if len(hdr_rows[0]) > 1 else "")
                hdr_h = normalize_text_key(hdr_rows[0][7] if len(hdr_rows[0]) > 7 else "")
                if ("analiz" not in hdr_b and "analysis" not in hdr_b) or (
                    "kod" not in hdr_h and "code" not in hdr_h
                ):
                    raise ValueError(
                        f"'{glp_sheet_name}' 7. satır başlıkları beklenen sütun düzeniyle uyuşmuyor "
                        f"(B7={hdr_rows[0][1]!r}, H7={hdr_rows[0][7]!r})."
                    )

            for r_idx, row in enumerate(ws.iter_rows(min_row=8, max_col=27, values_only=True), start=8):
                vals = list(row) + [None] * max(0, 27 - len(row))
                row_warns: List[str] = []

                analysis = _clean_multiline(vals[1])
                item_name = _clean_text(vals[2])
                sd_name = _clean_text(vals[3])
                billing = _clean_text(vals[4])
                sponsor = _clean_text(vals[5])
                code, code_warn = normalize_validated_study_code(vals[7])
                if code_warn:
                    row_warns.append(code_warn)

                if not any((analysis, item_name, sponsor, billing, code)):
                    continue

                # Guard against accidental footer/summary rows (e.g. "TOPLAM")
                if not code and not item_name and normalize_text_key(analysis) in ("toplam", "total"):
                    continue

                ist_arr = _parse_date_with_warning(vals[10], "İstanbul geliş (K)", row_warns)
                lab_arr = _parse_date_with_warning(vals[11], "Lab geliş (L)", row_warns)
                item_code = _clean_text(vals[12])
                lab_name = _clean_text(vals[13])
                qty = _clean_text(vals[14])
                anim_status = _clean_text(vals[15])
                anim_date = _parse_date_with_warning(vals[16], "Hayvan temin (Q)", row_warns)
                plan_start = _parse_date_with_warning(vals[17], "Planlanan başlangıç (R)", row_warns)
                exp_start = _parse_date_with_warning(vals[18], "Test başlangıç (S)", row_warns)
                exp_end = _parse_date_with_warning(vals[19], "Test bitiş (T)", row_warns)
                draft_dt = _parse_date_with_warning(vals[20], "Taslak rapor (U)", row_warns)
                payment = _clean_text(vals[21])
                final_dt = _parse_date_with_warning(vals[22], "Final rapor (W)", row_warns)
                glp_type = _parse_glp_type(vals[23], default="GLP")
                raw_status = _clean_text(vals[24])
                stored_status = _parse_glp_status(raw_status, lab_arrival=lab_arr)

                note_z = _clean_multiline(vals[25])
                note_aa = _clean_multiline(vals[26])
                note_parts = [p for p in (note_z, note_aa) if p]
                combined_note = "\n\n".join(note_parts) if note_parts else None

                raw_start_text = _clean_text(vals[18]) if exp_start is None else None
                sample_status = (
                    "Kabul edildi" if lab_arr else ("İstanbul'da" if ist_arr else "Bekleniyor")
                )

                candidates.append(
                    ExcelRowCandidate(
                        sheet=glp_sheet_name.strip(),
                        row_no=r_idx,
                        source_file=xlsx_path.name,
                        serial_no=_parse_serial(vals[0]),
                        glp_type=glp_type,
                        official_study_code=code,
                        requested_analysis=analysis,
                        test_item_name=item_name,
                        study_director_name=sd_name,
                        billing_company=billing,
                        sponsor_name=sponsor,
                        contacts=parse_excel_contacts(vals[6]),
                        sales_manager=_clean_text(vals[8]),
                        quote_no=_clean_text(vals[9]),
                        istanbul_arrival_date=ist_arr,
                        lab_arrival_date=lab_arr,
                        test_item_code=item_code,
                        test_laboratory=lab_name,
                        received_quantity=qty,
                        animal_consumable_status=anim_status,
                        animal_procurement_date=anim_date,
                        planned_start=plan_start or exp_start,
                        planned_end=exp_end,
                        experiment_start_date=exp_start,
                        experiment_end_date=exp_end,
                        draft_report_date=draft_dt,
                        final_report_date=final_dt,
                        payment_status=payment,
                        study_agreement_date=None,
                        stored_status=stored_status,
                        raw_status_text=raw_status,
                        raw_start_text=raw_start_text,
                        sample_status=sample_status,
                        sample_note=combined_note,
                        parse_warnings=row_warns,
                    )
                )

        # 2. Fiziksel Kimyasal non-GLP sheet
        if non_glp_name:
            ws2 = wb[non_glp_name]
            hdr2_rows = list(ws2.iter_rows(min_row=6, max_row=6, max_col=15, values_only=True))
            if hdr2_rows:
                hdr_b = normalize_text_key(hdr2_rows[0][1] if len(hdr2_rows[0]) > 1 else "")
                hdr_n = normalize_text_key(hdr2_rows[0][13] if len(hdr2_rows[0]) > 13 else "")
                if ("firma" not in hdr_b and "company" not in hdr_b) or (
                    "kod" not in hdr_n and "code" not in hdr_n
                ):
                    raise ValueError(
                        f"'{non_glp_name}' 6. satır başlıkları beklenen sütun düzeniyle uyuşmuyor "
                        f"(B6={hdr2_rows[0][1]!r}, N6={hdr2_rows[0][13]!r})."
                    )

            for r_idx, row in enumerate(ws2.iter_rows(min_row=7, max_col=20, values_only=True), start=7):
                vals = list(row) + [None] * max(0, 20 - len(row))
                row_warns: List[str] = []

                company = _clean_text(vals[1])  # NEVER guess when blank
                contacts = parse_excel_contacts(vals[2])
                quote_no = _clean_text(vals[3])
                sales_mgr = _clean_text(vals[4])
                proj_name = _clean_text(vals[5])
                content = _clean_text(vals[6])
                analysis = _clean_multiline(vals[7]) or proj_name or content
                lab_name = _clean_text(vals[8])
                sd_name = _clean_text(vals[9])
                agreement_dt = _parse_date_with_warning(vals[10], "Sözleşme tarihi (K)", row_warns)
                item_name = _clean_text(vals[11])
                qty = _clean_text(vals[12])
                code, code_warn = normalize_validated_study_code(vals[13])
                if code_warn:
                    row_warns.append(code_warn)

                if not any((company, analysis, item_name, code)):
                    continue
                if code is None and not include_codeless_nonglp:
                    continue

                exp_start = _parse_date_with_warning(vals[14], "Test başlangıç (O)", row_warns)
                exp_end = _parse_date_with_warning(vals[15], "Test bitiş (P)", row_warns)
                planned_end = _parse_date_with_warning(vals[16], "Planlanan bitiş (Q)", row_warns) or exp_end
                study_end = _parse_date_with_warning(vals[17], "Çalışma bitiş (R)", row_warns)
                report_dt = _parse_date_with_warning(vals[18], "Raporlama tarihi (S)", row_warns)
                note = _clean_multiline(vals[19])

                raw_start_text = _clean_text(vals[14]) if exp_start is None else None
                raw_status_text = _clean_text(vals[17]) if study_end is None else None

                note_nk = normalize_text_key(note)
                start_nk = normalize_text_key(raw_start_text)
                end_nk = normalize_text_key(raw_status_text)
                if any(k in end_nk or k in start_nk or k in note_nk for k in ("iptal", "cancel")):
                    stored_status = "CANCELLED"
                elif report_dt is not None or "sonuc raporlari musteriye iletildi" in note_nk:
                    stored_status = "COMPLETED"
                elif "baslanmadi" in start_nk or "planning" in end_nk:
                    stored_status = "PLANNED"
                elif exp_start is not None:
                    stored_status = "ONGOING"
                else:
                    stored_status = "EXPECTED"

                candidates.append(
                    ExcelRowCandidate(
                        sheet=non_glp_name.strip(),
                        row_no=r_idx,
                        source_file=xlsx_path.name,
                        serial_no=_parse_serial(vals[0]),
                        glp_type="NON-GLP",
                        official_study_code=code,
                        requested_analysis=analysis,
                        test_item_name=item_name,
                        study_director_name=sd_name,
                        billing_company=company,
                        sponsor_name=company,
                        contacts=contacts,
                        sales_manager=sales_mgr,
                        quote_no=quote_no,
                        istanbul_arrival_date=None,
                        lab_arrival_date=None,
                        test_item_code=None,
                        test_laboratory=lab_name,
                        received_quantity=qty,
                        animal_consumable_status=None,
                        animal_procurement_date=None,
                        planned_start=exp_start,
                        planned_end=planned_end or study_end,
                        experiment_start_date=exp_start,
                        experiment_end_date=exp_end or study_end,
                        draft_report_date=None,
                        final_report_date=report_dt,
                        payment_status=None,
                        study_agreement_date=agreement_dt,
                        stored_status=stored_status,
                        raw_status_text=raw_status_text,
                        raw_start_text=raw_start_text,
                        sample_status="Bekleniyor",
                        sample_note=note,
                        parse_warnings=row_warns,
                    )
                )
    finally:
        wb.close()
    return candidates


def _fp_full_keys(
    sponsor: Optional[str], billing: Optional[str], item: Optional[str], analysis: Optional[str]
) -> List[Tuple[str, str, str]]:
    it = normalize_text_key(item)
    an = normalize_text_key(analysis)
    if not (it and an):
        return []
    companies = []
    for raw in (sponsor, billing):
        k = normalize_text_key(raw)
        if k and k not in companies:
            companies.append(k)
    return [(comp, it, an) for comp in companies]


def _fp_item_code(item_code: Optional[str], analysis: Optional[str]) -> Optional[Tuple[str, str]]:
    ic = normalize_study_code(item_code)
    an = normalize_text_key(analysis)
    if ic and an:
        return (ic, an)
    return None


def _fp_sponsorless(
    sponsor: Optional[str], billing: Optional[str], item: Optional[str], analysis: Optional[str], sales: Optional[str]
) -> Optional[Tuple[str, str, str]]:
    if normalize_text_key(sponsor) or normalize_text_key(billing):
        return None
    it = normalize_text_key(item)
    an = normalize_text_key(analysis)
    sm = normalize_text_key(sales)
    if it and an:
        return (it, an, sm)
    return None


def _fp_partial(
    sponsor: Optional[str], billing: Optional[str], item: Optional[str], analysis: Optional[str], quote_no: Optional[str]
) -> Optional[Tuple[str, str, str, str]]:
    """Fallback fingerprint for codeless rows missing either test_item_name or requested_analysis."""
    sp = normalize_text_key(sponsor or billing)
    it = normalize_text_key(item)
    an = normalize_text_key(analysis)
    qn = normalize_text_key(quote_no)
    if it and an:
        return None
    if sp and an and not it:
        return ("NO_ITEM", sp, an, qn)
    if sp and it and not an:
        return ("NO_ANALYSIS", sp, it, qn)
    return None


def _max_tlp_number(db: Session, year: str) -> int:
    prefix = f"TLP{year}-"
    tlp_max = 0
    all_codes: List[str] = [
        code
        for row in db.query(SampleRecord.study_code, SampleRecord.intake_request_code).all()
        for code in row
        if code
    ]
    all_codes.extend(
        code
        for row in db.query(Study.study_code, Study.request_study_code).all()
        for code in row
        if code
    )
    for raw in all_codes:
        c = str(raw).strip().upper()
        if c.startswith(prefix) and c[len(prefix) :].isdigit():
            tlp_max = max(tlp_max, int(c[len(prefix) :]))
    return tlp_max


def _all_intra_fps(row: ExcelRowCandidate) -> List[Tuple[str, ...]]:
    fps: List[Tuple[str, ...]] = []
    for ff in _fp_full_keys(row.sponsor_name, row.billing_company, row.test_item_name, row.requested_analysis):
        ic = normalize_study_code(row.test_item_code) or ""
        fps.append(("FULL", *ff, ic))
    fic = _fp_item_code(row.test_item_code, row.requested_analysis)
    if fic:
        fps.append(("IC", *fic))
    fsl = _fp_sponsorless(
        row.sponsor_name, row.billing_company, row.test_item_name, row.requested_analysis, row.sales_manager
    )
    if fsl:
        fps.append(("SL", *fsl))
    fpart = _fp_partial(
        row.sponsor_name, row.billing_company, row.test_item_name, row.requested_analysis, row.quote_no
    )
    if fpart:
        fps.append(("PARTIAL", *fpart))
    return fps


def _truncate_field_values(row: ExcelRowCandidate) -> Tuple[Dict[str, Optional[str]], Dict[str, str], List[str]]:
    """Enforce SampleRecord / Rev.01 Pydantic max lengths safely without losing raw text."""
    values: Dict[str, Optional[str]] = {}
    truncated_raw: Dict[str, str] = {}
    warnings: List[str] = []
    for fname, limit in _FIELD_MAX_LENGTHS.items():
        val = getattr(row, fname)
        if isinstance(val, str) and len(val) > limit:
            truncated_raw[fname] = val
            values[fname] = val[:limit].rstrip()
            warnings.append(
                f"Alan uzunluk sınırı ({fname}: {len(val)} > {limit}) — güvenli kısaltma uygulandı, tam metin _excel_source içinde korundu."
            )
        else:
            values[fname] = val
    return values, truncated_raw, warnings


@dataclass
class ImportAction:
    decision: str  # INSERT_NEW | SKIP_EXISTING_CODE | SKIP_EXISTING_FINGERPRINT | SKIP_DUPLICATE_IN_FILE
    reason: str
    row: ExcelRowCandidate
    assigned_request_code: Optional[str] = None
    matched_sample_id: Optional[int] = None
    matched_study_code: Optional[str] = None
    effective_status: Optional[str] = None
    warnings: List[str] = field(default_factory=list)


@dataclass
class ImportPlan:
    snapshot_date: date
    tlp_year: str
    next_tlp_start: int
    actions: List[ImportAction]
    counts: Dict[str, int]

    def to_report_dict(self, *, mode: str) -> Dict[str, Any]:
        def _ser_date(v: Any) -> Any:
            if isinstance(v, date):
                return v.isoformat()
            return v

        items = []
        for a in self.actions:
            row_d = {k: _ser_date(v) for k, v in asdict(a.row).items()}
            items.append(
                {
                    "decision": a.decision,
                    "reason": a.reason,
                    "assigned_request_code": a.assigned_request_code,
                    "matched_sample_id": a.matched_sample_id,
                    "matched_study_code": a.matched_study_code,
                    "warnings": list(a.warnings),
                    "sheet": row_d["sheet"],
                    "row_no": row_d["row_no"],
                    "glp_type": row_d["glp_type"],
                    "official_study_code": row_d["official_study_code"],
                    "sponsor_name": row_d["sponsor_name"],
                    "test_item_name": row_d["test_item_name"],
                    "requested_analysis": row_d["requested_analysis"],
                    "stored_status": a.effective_status or row_d["stored_status"],
                }
            )
        return {
            "mode": mode,
            "snapshot_date": self.snapshot_date.isoformat(),
            "tlp_year": self.tlp_year,
            "next_tlp_start": self.next_tlp_start,
            "counts": dict(self.counts),
            "items": items,
        }


def plan_study_status_import(
    db: Session,
    rows: List[ExcelRowCandidate],
    *,
    snapshot_date: Optional[date] = None,
    tlp_year: Optional[str] = None,
) -> ImportPlan:
    """Strictly read-only planner comparing Excel rows against existing DB records."""
    snap = snapshot_date or facility_today()
    year = str(tlp_year or facility_today().year)
    if not re.fullmatch(r"\d{4}", year):
        raise ValueError(f"Geçersiz TLP yılı (4 haneli YYYY bekleniyor): {year!r}")

    existing_samples: List[SampleRecord] = db.query(SampleRecord).all()
    existing_studies: List[Study] = db.query(Study).all()

    code_to_sample: Dict[str, SampleRecord] = {}
    study_codes_only: Dict[str, Study] = {}
    fp_full_map: Dict[Tuple[str, str, str], List[SampleRecord]] = {}
    fp_item_code_map: Dict[Tuple[str, str], SampleRecord] = {}
    fp_sponsorless_map: Dict[Tuple[str, str, str], SampleRecord] = {}
    fp_partial_map: Dict[Tuple[str, str, str, str], SampleRecord] = {}
    provenance_map: Dict[Tuple[str, int, str], SampleRecord] = {}
    by_item_name: Dict[str, List[SampleRecord]] = {}

    for s in existing_samples:
        for raw_c in (s.study_code, s.official_study_code, s.intake_request_code):
            for variant in expand_study_code_variants(raw_c):
                if variant not in code_to_sample:
                    code_to_sample[variant] = s

        for ff in _fp_full_keys(s.sponsor_name, s.billing_company, s.test_item_name, s.requested_analysis):
            fp_full_map.setdefault(ff, []).append(s)

        fic = _fp_item_code(s.test_item_code, s.requested_analysis)
        if fic and fic not in fp_item_code_map:
            fp_item_code_map[fic] = s

        fsl = _fp_sponsorless(
            s.sponsor_name, s.billing_company, s.test_item_name, s.requested_analysis, s.sales_manager
        )
        if fsl and fsl not in fp_sponsorless_map:
            fp_sponsorless_map[fsl] = s

        fpart = _fp_partial(
            s.sponsor_name, s.billing_company, s.test_item_name, s.requested_analysis, s.quote_no
        )
        if fpart and fpart not in fp_partial_map:
            fp_partial_map[fpart] = s

        ex_src = (s.workflow or {}).get("_excel_source") if isinstance(s.workflow, dict) else None
        if isinstance(ex_src, dict) and ex_src.get("import_tool") == "import_study_status_once":
            sh = str(ex_src.get("sheet") or "").strip()
            rn = ex_src.get("row_no")
            ch = str(ex_src.get("content_hash") or "").strip()
            if sh and isinstance(rn, int) and ch:
                provenance_map.setdefault((sh, rn, ch), s)

        item_k = normalize_text_key(s.test_item_name)
        if item_k:
            by_item_name.setdefault(item_k, []).append(s)

    for st in existing_studies:
        for raw_c in (st.study_code, st.official_study_code, st.request_study_code):
            for variant in expand_study_code_variants(raw_c):
                if variant not in study_codes_only:
                    study_codes_only[variant] = st

    tlp_start = _max_tlp_number(db, year) + 1
    tlp_cursor = tlp_start

    seen_new_codes: Set[str] = set()
    seen_new_fps: Set[Tuple[str, ...]] = set()

    actions: List[ImportAction] = []
    counts: Dict[str, int] = {
        "TOTAL_EXCEL_ROWS": len(rows),
        "INSERT_NEW": 0,
        "SKIP_EXISTING_CODE": 0,
        "SKIP_EXISTING_FINGERPRINT": 0,
        "SKIP_DUPLICATE_IN_FILE": 0,
        "REVIEW_HINTS": 0,
    }

    for row in rows:
        warnings: List[str] = list(row.parse_warnings)

        # Normalize Non-GLP future reporting date so it never fabricates COMPLETED / final_sent=True
        effective_status = row.stored_status
        if (
            row.glp_type == "NON-GLP"
            and row.final_report_date is not None
            and row.final_report_date > snap
            and effective_status == "COMPLETED"
        ):
            effective_status = "ONGOING" if row.experiment_start_date else "PLANNED"
            warnings.append(
                f"Raporlama tarihi ({row.final_report_date:%d.%m.%Y}) referans tarihinden ({snap:%d.%m.%Y}) ileri — COMPLETED olarak işaretlenmedi."
            )

        # Length overflow warnings
        _, _, trunc_warns = _truncate_field_values(row)
        warnings.extend(trunc_warns)

        # Check inverted dates & year typos (aligned with sample_service._detect_date_inconsistencies)
        start_ref = row.planned_start or row.experiment_start_date
        end_ref = row.planned_end or row.experiment_end_date
        if start_ref and end_ref and end_ref < start_ref:
            warnings.append(
                f"Tarih tutarsızlığı: bitiş ({end_ref:%d.%m.%Y}) başlangıçtan ({start_ref:%d.%m.%Y}) önce — ham tarih korunur."
            )
        if start_ref and row.draft_report_date and row.draft_report_date < start_ref:
            warnings.append(
                f"Tarih tutarsızlığı: taslak ({row.draft_report_date:%d.%m.%Y}) başlangıçtan ({start_ref:%d.%m.%Y}) önce — hedef gecikmesi üretilmez."
            )
        elif (
            start_ref is None
            and row.draft_report_date is not None
            and effective_status in ("EXPECTED", "PLANNED")
            and row.draft_report_date < snap
        ):
            warnings.append(
                f"Olası yıl yazım hatası: {effective_status} kayıtta başlangıç tarihi boş ama taslak tarihi ({row.draft_report_date:%d.%m.%Y}) geçmiş — hedef gecikmesi üretilmez."
            )

        # 1. Exact provenance check (guarantees 100% idempotency even for minimal codeless rows)
        row_hash = _row_content_hash(row)
        prov_match = provenance_map.get((row.sheet, row.row_no, row_hash))
        if prov_match is not None:
            actions.append(
                ImportAction(
                    decision="SKIP_EXISTING_FINGERPRINT",
                    reason=f"Daha önce aynı kaynak satırdan aktarılmış ({prov_match.display_study_code})",
                    row=row,
                    matched_sample_id=prov_match.id,
                    matched_study_code=prov_match.display_study_code,
                    effective_status=effective_status,
                )
            )
            counts["SKIP_EXISTING_FINGERPRINT"] += 1
            continue

        code = row.official_study_code
        if code is not None:
            code_variants = expand_study_code_variants(code)
            matched_sample = next((code_to_sample[v] for v in code_variants if v in code_to_sample), None)
            if matched_sample is not None:
                actions.append(
                    ImportAction(
                        decision="SKIP_EXISTING_CODE",
                        reason=f"Çalışma kodu DB'de mevcut ({matched_sample.display_study_code})",
                        row=row,
                        matched_sample_id=matched_sample.id,
                        matched_study_code=matched_sample.display_study_code,
                        effective_status=effective_status,
                    )
                )
                counts["SKIP_EXISTING_CODE"] += 1
                continue
            matched_st = next((study_codes_only[v] for v in code_variants if v in study_codes_only), None)
            if matched_st is not None:
                actions.append(
                    ImportAction(
                        decision="SKIP_EXISTING_CODE",
                        reason=f"Çalışma kodu Study tablosunda mevcut ({matched_st.study_code})",
                        row=row,
                        matched_study_code=matched_st.study_code,
                        effective_status=effective_status,
                    )
                )
                counts["SKIP_EXISTING_CODE"] += 1
                continue
            if code_variants & seen_new_codes:
                actions.append(
                    ImportAction(
                        decision="SKIP_DUPLICATE_IN_FILE",
                        reason=f"Aynı çalışma kodu ({code}) Excel içinde mükerrer",
                        row=row,
                        effective_status=effective_status,
                    )
                )
                counts["SKIP_DUPLICATE_IN_FILE"] += 1
                continue
            seen_new_codes.update(code_variants)

            # Also warn if a coded Excel row matches an existing CODELESS UI record
            item_k = normalize_text_key(row.test_item_name)
            if item_k and item_k in by_item_name:
                codeless_cands = [s for s in by_item_name[item_k] if s.study_code_pending]
                if codeless_cands:
                    cand_codes = ", ".join(s.display_study_code for s in codeless_cands[:4])
                    warnings.append(
                        f"REVIEW_HINT: Aynı test maddesi adı kodsuz bir DB kaydında zaten geçiyor ({cand_codes}) — manuel kayda kod atanması gerekebilir."
                    )
                    counts["REVIEW_HINTS"] += 1
        else:
            # Codeless row: multi-layer fingerprint check against existing DB records
            row_ic = normalize_study_code(row.test_item_code)
            matched_sample = None
            match_reason = ""

            for ff in _fp_full_keys(row.sponsor_name, row.billing_company, row.test_item_name, row.requested_analysis):
                for cand in fp_full_map.get(ff, ()):
                    cand_ic = normalize_study_code(cand.test_item_code)
                    # Do NOT falsely match two distinct batches with different non-empty test_item_codes
                    if row_ic and cand_ic and row_ic != cand_ic:
                        continue
                    matched_sample = cand
                    match_reason = f"Sponsor+Numune+Analiz parmak izi DB kaydıyla eşleşti ({cand.display_study_code})"
                    break
                if matched_sample is not None:
                    break

            if matched_sample is None:
                fic = _fp_item_code(row.test_item_code, row.requested_analysis)
                if fic and fic in fp_item_code_map:
                    matched_sample = fp_item_code_map[fic]
                    match_reason = f"Test madde kodu+Analiz parmak izi DB kaydıyla eşleşti ({matched_sample.display_study_code})"

            if matched_sample is None:
                fsl = _fp_sponsorless(
                    row.sponsor_name, row.billing_company, row.test_item_name, row.requested_analysis, row.sales_manager
                )
                if fsl and fsl in fp_sponsorless_map:
                    matched_sample = fp_sponsorless_map[fsl]
                    match_reason = f"Numune+Analiz+Satışçı parmak izi DB kaydıyla eşleşti ({matched_sample.display_study_code})"

            if matched_sample is None:
                fpart = _fp_partial(
                    row.sponsor_name, row.billing_company, row.test_item_name, row.requested_analysis, row.quote_no
                )
                if fpart and fpart in fp_partial_map:
                    matched_sample = fp_partial_map[fpart]
                    match_reason = f"Kısmi parmak izi DB kaydıyla eşleşti ({matched_sample.display_study_code})"

            if matched_sample is not None:
                actions.append(
                    ImportAction(
                        decision="SKIP_EXISTING_FINGERPRINT",
                        reason=match_reason,
                        row=row,
                        matched_sample_id=matched_sample.id,
                        matched_study_code=matched_sample.display_study_code,
                        effective_status=effective_status,
                    )
                )
                counts["SKIP_EXISTING_FINGERPRINT"] += 1
                continue

            intra_fps = _all_intra_fps(row)
            if intra_fps and any(fp in seen_new_fps for fp in intra_fps):
                actions.append(
                    ImportAction(
                        decision="SKIP_DUPLICATE_IN_FILE",
                        reason="Aynı kodsuz kayıt Excel içinde mükerrer",
                        row=row,
                        effective_status=effective_status,
                    )
                )
                counts["SKIP_DUPLICATE_IN_FILE"] += 1
                continue
            seen_new_fps.update(intra_fps)

            item_k = normalize_text_key(row.test_item_name)
            if item_k and item_k in by_item_name:
                cand_codes = ", ".join(s.display_study_code for s in by_item_name[item_k][:4])
                warnings.append(
                    f"REVIEW_HINT: Aynı test maddesi adı DB'de zaten geçiyor ({cand_codes}) — manuel girilmiş çift kayıt olmadığından emin olun."
                )
                counts["REVIEW_HINTS"] += 1

        tlp_code = f"TLP{year}-{tlp_cursor:03d}"
        tlp_cursor += 1
        actions.append(
            ImportAction(
                decision="INSERT_NEW",
                reason="DB'de yok — yeni sıralı TLP kaydı olarak eklenecek",
                row=row,
                assigned_request_code=tlp_code,
                effective_status=effective_status,
                warnings=warnings,
            )
        )
        counts["INSERT_NEW"] += 1

    return ImportPlan(
        snapshot_date=snap,
        tlp_year=year,
        next_tlp_start=tlp_start,
        actions=actions,
        counts=counts,
    )


def _build_import_workflow(
    row: ExcelRowCandidate,
    snapshot_date: date,
    *,
    effective_status: str,
    truncated_raw: Dict[str, str],
) -> Dict[str, Any]:
    """Construct safe workflow metadata preserving Excel facts without fabricating deliveries."""
    excel_src: Dict[str, Any] = {
        "import_tool": "import_study_status_once",
        "source_file": row.source_file,
        "sheet": row.sheet,
        "row_no": row.row_no,
        "content_hash": _row_content_hash(row),
        "snapshot_date": snapshot_date.isoformat(),
        "raw_status_text": row.raw_status_text,
        "raw_start": row.raw_start_text,
        "draft_report_date": row.draft_report_date.isoformat() if row.draft_report_date else None,
        "final_report_date": row.final_report_date.isoformat() if row.final_report_date else None,
        "sample_note": row.sample_note,
    }
    if truncated_raw:
        excel_src["raw_truncated_fields"] = truncated_raw

    wf: Dict[str, Any] = {"_excel_source": excel_src}

    start_ref = row.planned_start or row.experiment_start_date
    end_ref = row.planned_end or row.experiment_end_date
    inverted = bool(
        (start_ref is not None and end_ref is not None and end_ref < start_ref)
        or (start_ref is not None and row.draft_report_date is not None and row.draft_report_date < start_ref)
    )
    suspicious_past_planned = bool(
        start_ref is None
        and row.draft_report_date is not None
        and effective_status in ("EXPECTED", "PLANNED")
        and row.draft_report_date < snapshot_date
    )

    # Record explicit draft_due_date ONLY for planned/future non-inverted, non-suspicious draft dates
    # so they NEVER auto-convert into delivered as the calendar advances.
    if (
        row.draft_report_date is not None
        and not inverted
        and not suspicious_past_planned
        and (effective_status in ("EXPECTED", "PLANNED") or row.draft_report_date > snapshot_date)
    ):
        wf["_report_delivery"] = {
            "draft_due_date": row.draft_report_date.isoformat(),
            "draft_due_source": "excel",
        }

    return wf


def apply_study_status_import(
    db: Session,
    plan: ImportPlan,
    *,
    actor_user_id: Optional[int] = None,
    actor_user_email: Optional[str] = None,
    manage_transaction: bool = True,
) -> Dict[str, Any]:
    """Atomically insert ONLY INSERT_NEW records from plan; zero updates/deletes on existing rows."""
    to_insert = [a for a in plan.actions if a.decision == "INSERT_NEW"]
    if not to_insert:
        return {"inserted": 0, "request_codes": [], "sample_ids": []}

    created_codes: List[str] = []
    created_ids: List[int] = []

    try:
        if manage_transaction and db.get_bind().dialect.name == "sqlite" and not db.in_transaction():
            db.connection().exec_driver_sql("BEGIN IMMEDIATE")

        for action in to_insert:
            row = action.row
            tlp = action.assigned_request_code
            assert tlp is not None
            effective_status = action.effective_status or row.stored_status
            safe_vals, truncated_raw, _ = _truncate_field_values(row)

            # Avoid letting future Non-GLP report dates fabricate final_sent
            final_dt = row.final_report_date
            if row.glp_type == "NON-GLP" and final_dt is not None and final_dt > plan.snapshot_date:
                final_dt = None

            sample = SampleRecord(
                study_code=tlp,
                intake_request_code=tlp,
                official_study_code=row.official_study_code,
                needs_official_code=True,
                serial_no=None,  # Keep newly appended rows out of legacy Excel serial interleaving
                glp_type=row.glp_type,
                requested_analysis=safe_vals["requested_analysis"],
                test_item_name=safe_vals["test_item_name"],
                study_director_name=safe_vals["study_director_name"],
                billing_company=safe_vals["billing_company"],
                sponsor_name=safe_vals["sponsor_name"],
                contacts=row.contacts,
                sales_manager=safe_vals["sales_manager"],
                quote_no=safe_vals["quote_no"],
                istanbul_arrival_date=row.istanbul_arrival_date,
                lab_arrival_date=row.lab_arrival_date,
                test_item_code=safe_vals["test_item_code"],
                test_laboratory=safe_vals["test_laboratory"],
                received_quantity=safe_vals["received_quantity"],
                animal_consumable_status=safe_vals["animal_consumable_status"],
                animal_procurement_date=row.animal_procurement_date,
                planned_start=row.planned_start,
                planned_end=row.planned_end,
                experiment_start_date=row.experiment_start_date,
                experiment_end_date=row.experiment_end_date,
                draft_report_date=row.draft_report_date,
                final_report_date=final_dt,
                payment_status=safe_vals["payment_status"],
                study_agreement_date=row.study_agreement_date,
                stored_status=effective_status,
                raw_status_text=safe_vals["raw_status_text"],
                sample_status=row.sample_status,
                sample_note=row.sample_note,
                workflow=_build_import_workflow(
                    row,
                    plan.snapshot_date,
                    effective_status=effective_status,
                    truncated_raw=truncated_raw,
                ),
            )

            inferred_tpl = infer_sample_template_code(row.requested_analysis)
            if inferred_tpl:
                try:
                    assign_sample_template(sample, inferred_tpl)
                except UnknownProtocolError:
                    sample.template_code = None
                    sample.template_version = None

            db.add(sample)
            db.flush()

            db.add(
                AuditLog(
                    user_id=actor_user_id,
                    user_email=actor_user_email,
                    entity_name="SampleRecord",
                    entity_id=sample.id,
                    action="ONE_TIME_EXCEL_IMPORT",
                    new_values={
                        "request_code": tlp,
                        "official_study_code": row.official_study_code,
                        "glp_type": row.glp_type,
                        "sheet": row.sheet,
                        "row_no": row.row_no,
                        "template_code": sample.template_code,
                    },
                    reason=(
                        f"Tek seferlik CLI Excel aktarımı ({row.sheet} satır {row.row_no}): "
                        f"{tlp}" + (f" / {row.official_study_code}" if row.official_study_code else "")
                    ),
                )
            )
            created_codes.append(tlp)
            created_ids.append(sample.id)

        if manage_transaction:
            db.commit()
    except Exception:
        if manage_transaction:
            db.rollback()
        raise

    return {
        "inserted": len(created_ids),
        "request_codes": created_codes,
        "sample_ids": created_ids,
    }
