"""Strict exact-match catalog matcher and sample template resolution for TIIS OCR & planning."""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.services.protocol_registry import UnknownProtocolError, resolve_protocol
from app.services.templates import TEMPLATES, resolve_template_code

def supports_draft_schedule(code: str) -> bool:
    try:
        return bool(resolve_protocol(code).capabilities.get("draft_schedule"))
    except UnknownProtocolError:
        return False


STATUS_MATCHED_ACTIVE = "MATCHED_ACTIVE"
STATUS_TEMPLATE_NOT_READY = "TEMPLATE_NOT_READY"
STATUS_CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
STATUS_UNSET = "UNSET"

LABEL_TEMPLATE_NOT_READY = "Planlama şablonu hazır değil"
LABEL_CONFIRMATION_REQUIRED = "Çalışma eşleşmesi teyit bekliyor"
LABEL_UNSET = "Belirlenmedi"

_TR_MAP = str.maketrans("ğĞüÜşŞıİöÖçÇ", "gGuUsSiIoOcC")

_STANDARD_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\biso\s*10993[\s\-_/]*23\b", "ISO 10993-23"),
    (r"\biso\s*10993[\s\-_/]*10\b", "ISO 10993-10"),
    (r"\biso\s*10993[\s\-_/]*11\b", "ISO 10993-11"),
    (r"\biso\s*10993[\s\-_/]*5\b", "ISO 10993-5"),
    (r"\biso\s*10993[\s\-_/]*6\b", "ISO 10993-6"),
    (r"\biso\s*10993[\s\-_/]*4\b", "ISO 10993-4"),
    (r"\busp\s*151\b|\bep\s*2\.6\.8\b", "USP 151, EP 2.6.8"),
    (r"\boecd\s*471\b", "OECD 471"),
    (r"\boecd\s*487\b", "OECD 487"),
)

_IRRITATION_NON_IC_ROUTES: Tuple[Tuple[str, str, str], ...] = (
    ("ISO_10993_23_SKIN", "Deri Maruziyeti", r"deri\s*maruziyet|skin\s*exposure|skin\s*irritat|\bdermal\b|deri\s*irritas|cilt\s*irritas|cilt\s*maruz"),
    ("ISO_10993_23_OCULAR", "Oküler", r"\bokuler\b|\bocular\b|goz\s*irritas"),
    ("ISO_10993_23_ORAL", "Oral Mukoza", r"oral\s*mukoza|oral\s*mucosa"),
    ("ISO_10993_23_PENILE", "Penil", r"\bpenil\b|\bpenile\b"),
    ("ISO_10993_23_RECTAL", "Rektal", r"\brektal\b|\brectal\b"),
    ("ISO_10993_23_VAGINAL", "Vajinal", r"\bvajinal\b|\bvaginal\b"),
)


_CANONICAL_TEST_LABELS: Dict[str, Tuple[str, Optional[str], Optional[str]]] = {
    "ISO_10993_23_IC": ("İrritasyon Testi", "İntrakütanöz", "ISO 10993-23"),
    "ISO_10993_23_SKIN": ("İrritasyon Testi", "Deri Maruziyeti", "ISO 10993-23"),
    "ISO_10993_23_OCULAR": ("İrritasyon Testi", "Oküler", "ISO 10993-23"),
    "ISO_10993_23_ORAL": ("İrritasyon Testi", "Oral Mukoza", "ISO 10993-23"),
    "ISO_10993_23_PENILE": ("İrritasyon Testi", "Penil", "ISO 10993-23"),
    "ISO_10993_23_RECTAL": ("İrritasyon Testi", "Rektal", "ISO 10993-23"),
    "ISO_10993_23_VAGINAL": ("İrritasyon Testi", "Vajinal", "ISO 10993-23"),
    "ISO_10993_10_SENS": ("Sensitizasyon Testi", None, "ISO 10993-10"),
    "ISO_10993_5_CYTO": ("İn Vitro Sitotoksisite Testi", None, "ISO 10993-5"),
    "ISO_10993_11_ACUTE": ("Akut Sistemik Toksisite", None, "ISO 10993-11"),
    "ISO_10993_11_SUBACUTE": ("Subakut Sistemik Toksisite Testi", None, "ISO 10993-11"),
    "ISO_10993_11_SUBCHRONIC": ("Subkronik Sistemik Toksisite Testi", None, "ISO 10993-11"),
    "ISO_10993_11_CHRONIC_6M": ("Kronik Sistemik Toksisite Testi", "6 Ay", "ISO 10993-11"),
    "ISO_10993_11_CHRONIC_12M": ("Kronik Sistemik Toksisite Testi", "12 Ay", "ISO 10993-11"),
    "ISO_10993_11_PYRO": ("Pirojenite Testi", None, "USP 151, EP 2.6.8"),
    "ISO_10993_6_IMP_IM": ("İmplantasyon Testi", "Kas İçi", "ISO 10993-6"),
    "ISO_10993_6_IMP_SC": ("İmplantasyon Testi", "Deri Altı", "ISO 10993-6"),
    "ISO_10993_6_IMP_BONE": ("İmplantasyon Testi", "Kemik İçi", "ISO 10993-6"),
    "ISO_10993_4_HEMO": ("Hemolitik Etki", None, "ISO 10993-4"),
    "OECD_471_AMES": ("Genotoksisite Testi", "AMES Testi", "OECD 471"),
    "OECD_487_MICRONUCLEUS": ("Genotoksisite Testi", "Mikronukleus Testi", "OECD 487"),
}


def fold_tr(value: Any) -> str:
    """Turkish-safe case-folding (handles İ/ı before lower/NFKD)."""
    if value is None:
        return ""
    text = str(value).translate(_TR_MAP)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text.lower()).strip()


def _clean_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = re.sub(r"\s+", " ", str(value)).strip()
    if not s or s.lower() in {"null", "none", "n/a", "-", "—", "belirtilmemiş", "yok"}:
        return None
    return s


def _norm_code(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).upper()


def extract_standards(text: Optional[str]) -> List[str]:
    folded = fold_tr(text)
    if not folded:
        return []
    found: List[str] = []
    for pattern, canonical in _STANDARD_PATTERNS:
        if re.search(pattern, folded) and canonical not in found:
            found.append(canonical)
    return found


def format_test_display_label(
    name: Optional[str],
    sub_method: Optional[str] = None,
    standard: Optional[str] = None,
    raw_label: Optional[str] = None,
) -> str:
    clean_name = (_clean_text(name) or "").strip(" -–—·")
    clean_sub = (_clean_text(sub_method) or "").strip(" -–—·")
    clean_std = (_clean_text(standard) or "").strip(" -–—·")
    if not clean_name:
        clean_name = (_clean_text(raw_label) or "Belirtilmemiş Test").strip(" -–—·")

    base = clean_name
    if clean_sub and fold_tr(clean_sub) not in fold_tr(clean_name):
        base = f"{clean_name} – {clean_sub}"

    if clean_std and fold_tr(clean_std) not in fold_tr(base):
        return f"{base} · {clean_std}"
    return base


def _standard_agrees(found_stds: List[str], expected_std: str, *, strict_standard: bool) -> bool:
    if not found_stds:
        return not strict_standard
    return expected_std in found_stds and all(s == expected_std for s in found_stds)


def match_test_to_catalog(
    name: Optional[str],
    sub_method: Optional[str] = None,
    standard: Optional[str] = None,
    raw_label: Optional[str] = None,
    *,
    strict_standard: bool = True,
) -> Dict[str, Any]:
    """
    Match a test's full name, sub-method, and standard strictly against the catalog.

    NEVER maps non-intracutaneous irritation routes (Deri Maruziyeti / Skin Exposure,
    Oküler, Oral Mukoza, Penil, Rektal, Vajinal) or bare 'İrritasyon Testi' to ISO_10993_23_IC.
    """
    clean_name = _clean_text(name)
    clean_sub = _clean_text(sub_method)
    clean_std = _clean_text(standard)
    clean_raw = _clean_text(raw_label)

    combined_text = " ".join(part for part in (clean_name, clean_sub, clean_std, clean_raw) if part)
    folded = fold_tr(combined_text)
    explicit_stds = extract_standards(clean_std)
    all_stds = explicit_stds or extract_standards(combined_text)
    canonical_std = clean_std or (all_stds[0] if len(all_stds) == 1 else None)
    display_label = format_test_display_label(clean_name, clean_sub, canonical_std, clean_raw)

    test_key = "UNKNOWN"
    catalog_template_code: Optional[str] = None
    recognized = False

    # 1. Non-irritation test families checked first so terms like 'dermal sensitization' or
    #    'intradermal induction (GPMT)' never collide with ISO 10993-23 irritation routes.
    if re.search(r"sensitiz|sensitis|hassasiyet|\bgpmt\b|maximization|maksimizasyon", folded) or (
        all_stds == ["ISO 10993-10"] and not re.search(r"irritas|irritat", folded)
    ):
        recognized = True
        if _standard_agrees(all_stds, "ISO 10993-10", strict_standard=strict_standard):
            test_key = "ISO_10993_10_SENS"
            catalog_template_code = "ISO_10993_10_SENS"
        else:
            test_key = "ISO_10993_10_SENS_UNVERIFIED_STD"
            catalog_template_code = None

    # 2. ISO 10993-5 In Vitro Cytotoxicity
    elif re.search(r"sitotoks|cytotox|\bmtt\b|l929", folded) or all_stds == ["ISO 10993-5"]:
        recognized = True
        if _standard_agrees(all_stds, "ISO 10993-5", strict_standard=strict_standard):
            test_key = "ISO_10993_5_CYTO"
            catalog_template_code = "ISO_10993_5_CYTO"
        else:
            test_key = "ISO_10993_5_CYTO_UNVERIFIED_STD"
            catalog_template_code = None

    # 3. ISO 10993-6 Implantation
    elif re.search(r"implant", folded) or all_stds == ["ISO 10993-6"]:
        recognized = True
        std_ok = _standard_agrees(all_stds, "ISO 10993-6", strict_standard=strict_standard)
        if re.search(r"6\s*ay|26\s*hafta|26\s*week|6\s*month|180\s*gun", folded):
            test_key = "ISO_10993_6_IMP_26W"
            catalog_template_code = "ISO_10993_6_IMP_26W" if std_ok else None
        elif re.search(r"3\s*ay|13\s*hafta|13\s*week|3\s*month|90\s*gun", folded):
            test_key = "ISO_10993_6_IMP_13W"
            catalog_template_code = "ISO_10993_6_IMP_13W" if std_ok else None
        elif re.search(r"kas\s*ici|intramuscular", folded):
            test_key = "ISO_10993_6_IMP_IM"
            catalog_template_code = "ISO_10993_6_IMP" if std_ok else None
        elif re.search(r"kemik\s*ici|intra\s*bone|intrabone", folded):
            test_key = "ISO_10993_6_IMP_BONE"
            catalog_template_code = "ISO_10993_6_IMP" if std_ok else None
        elif re.search(r"deri\s*alti|subkutan|subcutaneous", folded):
            test_key = "ISO_10993_6_IMP_SC"
            catalog_template_code = "ISO_10993_6_IMP" if std_ok else None
        else:
            test_key = "ISO_10993_6_IMP"
            catalog_template_code = "ISO_10993_6_IMP" if std_ok else None

    # 4. Pyrogenicity (USP 151 / EP 2.6.8)
    elif re.search(r"pirojen|pyrogen|usp\s*151|ep\s*2\.6\.8", folded):
        recognized = True
        test_key = "ISO_10993_11_PYRO"
        catalog_template_code = "ISO_10993_11_PYRO"

    # 5. ISO 10993-11 Systemic Toxicity family
    elif re.search(r"subkronik|subchronic|(90\s*gun|13\s*hafta).*(toks|sistemik)", folded):
        recognized = True
        test_key = "ISO_10993_11_SUBCHRONIC"
        catalog_template_code = "ISO_10993_11_SUBCHRONIC" if _standard_agrees(all_stds, "ISO 10993-11", strict_standard=strict_standard) else None
    elif re.search(r"subakut|subacute|(14\s*gun|28\s*gun).*(toks|sistemik)", folded):
        recognized = True
        test_key = "ISO_10993_11_SUBACUTE"
        catalog_template_code = "ISO_10993_11_SUBACUTE" if _standard_agrees(all_stds, "ISO 10993-11", strict_standard=strict_standard) else None
    elif re.search(r"kronik|chronic", folded) and re.search(r"sistemik|systemic|toks|10993", folded):
        recognized = True
        if re.search(r"12\s*ay|12\s*month", folded):
            test_key = "ISO_10993_11_CHRONIC_12M"
        elif re.search(r"6\s*ay|6\s*month", folded):
            test_key = "ISO_10993_11_CHRONIC_6M"
        else:
            test_key = "ISO_10993_11_CHRONIC"
        catalog_template_code = None
    elif re.search(r"akut\s*sistemik|acute\s*systemic|vivoacute|sistemik\s*toks|systemic\s*tox", folded) or all_stds == ["ISO 10993-11"]:
        recognized = True
        test_key = "ISO_10993_11_ACUTE"
        catalog_template_code = "ISO_10993_11_ACUTE" if _standard_agrees(all_stds, "ISO 10993-11", strict_standard=strict_standard) else None

    # 6. ISO 10993-4 Hemolysis
    elif re.search(r"hemol|haemol", folded) or all_stds == ["ISO 10993-4"]:
        recognized = True
        test_key = "ISO_10993_4_HEMO"
        catalog_template_code = "ISO_10993_4_HEMO" if _standard_agrees(all_stds, "ISO 10993-4", strict_standard=strict_standard) else None

    # 7. Genotoxicity (OECD 471 AMES / OECD 487 Micronucleus)
    elif re.search(r"\bames\b|oecd\s*471", folded):
        recognized = True
        test_key = "OECD_471_AMES"
        catalog_template_code = None
    elif re.search(r"mikronukleus|micronucleus|oecd\s*487", folded):
        recognized = True
        test_key = "OECD_487_MICRONUCLEUS"
        catalog_template_code = None
    elif re.search(r"genotoks|genotox", folded):
        recognized = True
        test_key = "GENOTOXICITY_OTHER"
        catalog_template_code = None

    # 8. Physical-Chemical Monograph
    elif re.search(r"fiziksel|kimyasal|monogram|monograf|kalinti|tayin", folded):
        recognized = True
        test_key = "PHYS_CHEM_MONO"
        catalog_template_code = "PHYS_CHEM_MONO"

    # 9. ISO 10993-23 Irritation family — strictly distinguish sub-methods!
    else:
        has_non_ic_route = False
        for route_key, _route_label, route_pat in _IRRITATION_NON_IC_ROUTES:
            if re.search(route_pat, folded):
                test_key = route_key
                catalog_template_code = None
                recognized = True
                has_non_ic_route = True
                break

        if not has_non_ic_route and re.search(r"intrakut|intracut|intraderm", folded):
            recognized = True
            if _standard_agrees(all_stds, "ISO 10993-23", strict_standard=strict_standard):
                test_key = "ISO_10993_23_IC"
                catalog_template_code = "ISO_10993_23_IC"
            else:
                test_key = "ISO_10993_23_IC_UNVERIFIED_STD"
                catalog_template_code = None

        elif not has_non_ic_route and (
            re.search(r"irritas|irritat|reaktivite|reactivity", folded)
            or all_stds == ["ISO 10993-23"]
        ):
            # Bare irritation without Intracutaneous sub-method: NEVER assume ISO_10993_23_IC
            test_key = "ISO_10993_23_UNSPECIFIED"
            catalog_template_code = None
            recognized = True

    template_ready = bool(catalog_template_code and supports_draft_schedule(catalog_template_code))
    tpl_obj = TEMPLATES.get(catalog_template_code) if catalog_template_code else None
    status = STATUS_MATCHED_ACTIVE if template_ready else STATUS_TEMPLATE_NOT_READY
    status_label = f"{tpl_obj.standard} — {tpl_obj.title}" if (template_ready and tpl_obj) else LABEL_TEMPLATE_NOT_READY

    canon = _CANONICAL_TEST_LABELS.get(test_key)
    out_name = canon[0] if canon else (clean_name or display_label)
    out_sub = canon[1] if canon else clean_sub
    out_std = canonical_std or (canon[2] if canon else None)
    out_raw = clean_raw or (clean_name if canon and clean_name and clean_name != out_name else None)
    out_display = format_test_display_label(out_name, out_sub, out_std, out_raw)

    return {
        "name": out_name,
        "sub_method": out_sub,
        "standard": out_std,
        "raw_label": out_raw,
        "display_label": out_display,
        "test_key": test_key,
        "recognized": recognized,
        "catalog_template_code": catalog_template_code,
        "template_ready": template_ready,
        "status": status,
        "status_label": status_label,
    }


def enrich_requested_test(raw_item: Dict[str, Any], *, source_filename: Optional[str] = None, source_doc_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    if not isinstance(raw_item, dict):
        return None
    name = _clean_text(raw_item.get("name") or raw_item.get("test_name"))
    sub_method = _clean_text(raw_item.get("sub_method"))
    standard = _clean_text(raw_item.get("standard") or raw_item.get("guideline"))
    raw_label = _clean_text(raw_item.get("raw_label"))
    if not name and not raw_label:
        return None

    mark_raw = str(raw_item.get("mark_status") or "CHECKED").strip().upper()
    if mark_raw in ("UNCHECKED", "EMPTY", "NONE", "FALSE"):
        return None
    mark_status = "UNCLEAR" if mark_raw in ("UNCLEAR", "AMBIGUOUS", "UNREADABLE", "NEEDS_CONFIRMATION") else "CHECKED"

    page_raw = raw_item.get("source_page")
    source_page: Optional[int] = None
    if isinstance(page_raw, int) and page_raw >= 1:
        source_page = page_raw
    elif isinstance(page_raw, str) and page_raw.strip().isdigit() and int(page_raw.strip()) >= 1:
        source_page = int(page_raw.strip())

    study_code = _clean_text(raw_item.get("study_code"))
    matched = match_test_to_catalog(
        name=name,
        sub_method=sub_method,
        standard=standard,
        raw_label=raw_label,
        strict_standard=True,
    )
    if mark_status == "UNCLEAR":
        item_status = STATUS_CONFIRMATION_REQUIRED
        item_status_label = "İşaret okunamadı · Teyit bekliyor"
    else:
        item_status = matched["status"]
        item_status_label = "Şablon hazır" if matched["template_ready"] else LABEL_TEMPLATE_NOT_READY

    return {
        "name": matched["name"],
        "sub_method": matched["sub_method"],
        "standard": matched["standard"],
        "raw_label": matched["raw_label"],
        "display_label": matched["display_label"],
        "source_page": source_page,
        "mark_status": mark_status,
        "study_code": study_code,
        "test_key": matched["test_key"],
        "recognized": matched["recognized"],
        "catalog_template_code": matched["catalog_template_code"],
        "template_ready": matched["template_ready"] if mark_status == "CHECKED" else False,
        "status": item_status,
        "status_label": item_status_label,
        "source_filename": _clean_text(raw_item.get("source_filename")) or source_filename,
        "source_doc_id": raw_item.get("source_doc_id") if raw_item.get("source_doc_id") is not None else source_doc_id,
    }


def deduplicate_requested_tests(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    deduped: List[Dict[str, Any]] = []
    seen: Dict[Tuple[str, str, str], int] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        tkey = str(item.get("test_key") or "UNKNOWN")
        std_key = fold_tr(item.get("standard") or "")
        sub_key = fold_tr(item.get("sub_method") or "")
        if tkey == "UNKNOWN":
            key = (fold_tr(item.get("name") or item.get("display_label") or ""), sub_key, std_key)
        else:
            key = (tkey, sub_key, std_key)
        if key in seen:
            idx = seen[key]
            existing = deduped[idx]
            # Preserve UNCLEAR if either source flagged uncertainty; backfill page/study_code if missing.
            if item.get("mark_status") == "UNCLEAR" and existing.get("mark_status") != "UNCLEAR":
                deduped[idx] = {**item, "study_code": item.get("study_code") or existing.get("study_code")}
            elif not existing.get("study_code") and item.get("study_code"):
                deduped[idx] = {**existing, "study_code": item.get("study_code")}
            continue
        seen[key] = len(deduped)
        deduped.append(item)
    return deduped


class DossierTestRows(list):
    """Displayable OCR rows plus the outcome when the current TIIS yielded no rows."""

    def __init__(self, rows: List[Dict[str, Any]], selection_issue: Optional[str]):
        super().__init__(rows)
        self.selection_issue = selection_issue


def extract_authoritative_dossier_tests(
    documents: List[Any],
) -> Tuple[DossierTestRows, List[Dict[str, Any]]]:
    """Use the latest TIIS, including empty or unreadable selections, ahead of older documents."""
    valid_docs = [
        d for d in (documents or [])
        if isinstance(getattr(d, "extracted_data", None), dict) or getattr(d, "doc_category", None) == "TIIS_FORM"
    ]
    tiis_tests: Optional[List[Dict[str, Any]]] = None
    selection_issue = None
    other_tests: Optional[List[Dict[str, Any]]] = None
    mappings: List[Dict[str, Any]] = []

    for doc in valid_docs:
        ed = doc.extracted_data if isinstance(doc.extracted_data, dict) else {}
        cat = ed.get("doc_category") or getattr(doc, "doc_category", None) or "OTHER"
        if cat == "TIIS_FORM" and tiis_tests is not None:
            continue
        if getattr(doc, "status", "") == "FAILED":
            if cat == "TIIS_FORM":
                tiis_tests = []
                selection_issue = "UNAVAILABLE"
            continue
        fname = getattr(doc, "original_filename", None)
        doc_id = getattr(doc, "id", None)
        for m in ed.get("study_code_mappings") or []:
            if isinstance(m, dict) and m.get("study_code"):
                mappings.append({**m, "source_filename": fname, "source_doc_id": doc_id})

        if cat in ("PRICE_OFFER", "SDS_MSDS", "QUOTE_PDF", "CUSTOMER_APPROVAL"):
            continue
        if cat != "TIIS_FORM" and other_tests is not None:
            continue
        enriched = []
        reviews = ed.get("tiis_test_reviews") or {}
        for index, raw in enumerate(ed.get("requested_tests") or []):
            row = enrich_requested_test(raw, source_filename=fname, source_doc_id=doc_id)
            if row is None:
                continue
            if cat == "TIIS_FORM" and row["mark_status"] == "UNCLEAR":
                review_id = f"{ed.get('checkbox_revision') or 'legacy'}:{index}"
                decision = reviews.get(review_id)
                if not decision:
                    row["review_id"] = review_id
                elif decision["mark_status"] == "UNCHECKED":
                    continue
                else:
                    row = enrich_requested_test(
                        {**raw, "mark_status": decision["mark_status"]},
                        source_filename=fname,
                        source_doc_id=doc_id,
                    )
                    row["reviewed_by"] = decision["reviewer"]
            enriched.append(row)

        if cat == "TIIS_FORM":
            tiis_tests = deduplicate_requested_tests(enriched)
            if not tiis_tests:
                selection_issue = "UNAVAILABLE" if ed.get("checkbox_state") == "UNAVAILABLE" else "EMPTY"
        elif enriched:
            other_tests = deduplicate_requested_tests(enriched)

    selected = tiis_tests if tiis_tests is not None else (other_tests or [])
    return DossierTestRows(selected, selection_issue), mappings


def is_study_plan_locked(db: Optional[Session], sample: Optional[Any], study: Optional[Any]) -> bool:
    """Return True if the study plan is approved, executed, or officially signed (Step 6)."""
    if study is not None:
        st_val = study.status.value if hasattr(study.status, "value") else str(study.status or "")
        if st_val.upper() in ("APPROVED", "IN_PROGRESS", "REPORTING", "COMPLETED"):
            return True
        if getattr(study, "protocol_approved_at", None) is not None:
            return True
        if db is not None and getattr(study, "id", None) is not None:
            from app.models.study_step import StepStatus, StudyStep

            executed = (
                db.query(StudyStep)
                .filter(
                    StudyStep.study_id == study.id,
                    (
                        StudyStep.status.in_([StepStatus.IN_PROGRESS, StepStatus.COMPLETED])
                        | StudyStep.actual_start.isnot(None)
                        | StudyStep.actual_end.isnot(None)
                        | StudyStep.actual_reference_time.isnot(None)
                    ),
                )
                .first()
            )
            if executed is not None:
                return True
    if sample is not None:
        wf = getattr(sample, "workflow", None)
        if isinstance(wf, dict):
            step6 = wf.get("6")
            if isinstance(step6, dict) and step6.get("done") is True:
                return True
    return False


def _template_label(code: Optional[str]) -> Optional[str]:
    resolved = resolve_template_code(code) if code else ""
    tpl = TEMPLATES.get(resolved)
    if tpl is None:
        return None
    return f"{tpl.standard} — {tpl.title}"


def resolve_sample_template_match(
    *,
    sample_study_code: Optional[str],
    sample_requested_analysis: Optional[str],
    sample_template_code: Optional[str],
    document_tests: Optional[List[Dict[str, Any]]] = None,
    study_code_mappings: Optional[List[Dict[str, Any]]] = None,
    study: Optional[Any] = None,
    locked_by_approved_plan: bool = False,
) -> Dict[str, Any]:
    """
    Resolve the authoritative read-only template state for a SampleRecord.

    Rules:
    - If plan is approved/executed/locked -> preserve existing study/sample template and never auto-mutate.
    - If document_tests has ANY UNCLEAR mark -> CONFIRMATION_REQUIRED, auto_bind=False.
    - If document_tests has CHECKED tests -> select uniquely by:
      (a) explicit study_code match (on test or study_code_mappings),
      (b) unique requested_analysis canonical test_key tie-breaker,
      (c) single CHECKED test (when requested_analysis doesn't conflict).
      Otherwise -> CONFIRMATION_REQUIRED ("Çalışma eşleşmesi teyit bekliyor").
    - Once a single test is selected -> MATCHED_ACTIVE only if template_ready (active pilot template),
      else TEMPLATE_NOT_READY ("Planlama şablonu hazır değil") with matched_test_label.
    - Without document_tests -> check linked Study, then strict requested_analysis (so edits resync!),
      then explicit sample_template_code, else UNSET.
    """
    tests = [t for t in (document_tests or []) if isinstance(t, dict)]
    checked = [t for t in tests if t.get("mark_status", "CHECKED") == "CHECKED"]
    unclear = [t for t in tests if t.get("mark_status") == "UNCLEAR"]
    norm_sc = _norm_code(sample_study_code)

    # 1. Approved / executed / signed plan immutability
    if locked_by_approved_plan:
        existing_code = resolve_template_code(
            (getattr(study, "template_code", None) if study is not None else None) or sample_template_code
        )
        if existing_code and supports_draft_schedule(existing_code):
            return {
                "status": STATUS_MATCHED_ACTIVE,
                "label": _template_label(existing_code) or existing_code,
                "matched_template_code": existing_code,
                "matched_template_label": _template_label(existing_code),
                "catalog_template_code": existing_code,
                "matched_test_label": _template_label(existing_code),
                "reason": "Onaylı veya yürütülmüş çalışma planının şablonu korunur.",
                "match_basis": "LOCKED_APPROVED_PLAN",
                "auto_bind": False,
                "can_plan": True,
                "locked_by_approved_plan": True,
                "checked_count": len(checked),
                "unclear_count": len(unclear),
            }
        return {
            "status": STATUS_TEMPLATE_NOT_READY,
            "label": LABEL_TEMPLATE_NOT_READY,
            "matched_template_code": None,
            "matched_template_label": None,
            "catalog_template_code": existing_code or None,
            "matched_test_label": sample_requested_analysis or _template_label(existing_code),
            "reason": "Onaylı veya yürütülmüş çalışma kaydının şablonu korunur.",
            "match_basis": "LOCKED_APPROVED_PLAN",
            "auto_bind": False,
            "can_plan": False,
            "locked_by_approved_plan": True,
            "checked_count": len(checked),
            "unclear_count": len(unclear),
        }

    selection_issue = getattr(document_tests, "selection_issue", None)
    if selection_issue:
        return {
            "status": STATUS_CONFIRMATION_REQUIRED,
            "label": LABEL_CONFIRMATION_REQUIRED,
            "matched_template_code": None,
            "matched_template_label": None,
            "catalog_template_code": None,
            "matched_test_label": None,
            "reason": (
                "Güncel TIIS seçim tablosu doğrulanamadı."
                if selection_issue == "UNAVAILABLE"
                else "Güncel TIIS belgesinde işaretli test yok."
            ),
            "match_basis": "TIIS_SELECTION_" + selection_issue,
            "auto_bind": False,
            "can_plan": False,
            "locked_by_approved_plan": False,
            "checked_count": 0,
            "unclear_count": 0,
        }

    # 2. Document-extracted tests present
    if tests:
        if unclear:
            unclear_labels = ", ".join(t.get("display_label") or t.get("name") or "?" for t in unclear)
            return {
                "status": STATUS_CONFIRMATION_REQUIRED,
                "label": LABEL_CONFIRMATION_REQUIRED,
                "matched_template_code": None,
                "matched_template_label": None,
                "catalog_template_code": None,
                "matched_test_label": None,
                "reason": f"Belgedeki kutucuk işareti okunamadı ({unclear_labels}); manuel teyit bekleniyor.",
                "match_basis": "UNCLEAR_MARK",
                "auto_bind": False,
                "can_plan": False,
                "locked_by_approved_plan": False,
                "checked_count": len(checked),
                "unclear_count": len(unclear),
            }

        selected: Optional[Dict[str, Any]] = None
        match_basis: Optional[str] = None

        # (a) Explicit study_code match on checked tests or study_code_mappings
        if norm_sc:
            direct_code_hits = [t for t in checked if _norm_code(t.get("study_code")) == norm_sc]
            if len(direct_code_hits) == 1:
                selected = direct_code_hits[0]
                match_basis = "EXPLICIT_STUDY_CODE"
            elif len(direct_code_hits) > 1:
                return {
                    "status": STATUS_CONFIRMATION_REQUIRED,
                    "label": LABEL_CONFIRMATION_REQUIRED,
                    "matched_template_code": None,
                    "matched_template_label": None,
                    "catalog_template_code": None,
                    "matched_test_label": None,
                    "reason": f"{sample_study_code} koduyla birden fazla test eşleşiyor; çalışma eşleşmesi teyit bekliyor.",
                    "match_basis": "AMBIGUOUS_STUDY_CODE",
                    "auto_bind": False,
                    "can_plan": False,
                    "locked_by_approved_plan": False,
                    "checked_count": len(checked),
                    "unclear_count": 0,
                }
            elif study_code_mappings:
                mapped_keys = set()
                for m in study_code_mappings:
                    if isinstance(m, dict) and _norm_code(m.get("study_code")) == norm_sc:
                        mm = match_test_to_catalog(
                            name=m.get("test_type"),
                            standard=m.get("guideline"),
                            strict_standard=False,
                        )
                        if mm["test_key"] != "UNKNOWN":
                            mapped_keys.add(mm["test_key"])
                if len(mapped_keys) == 1:
                    target_key = next(iter(mapped_keys))
                    mapped_hits = [t for t in checked if t.get("test_key") == target_key]
                    if len(mapped_hits) == 1:
                        selected = mapped_hits[0]
                        match_basis = "EXPLICIT_STUDY_CODE_MAPPING"
                    elif len(checked) == 1 and not mapped_hits:
                        return {
                            "status": STATUS_CONFIRMATION_REQUIRED,
                            "label": LABEL_CONFIRMATION_REQUIRED,
                            "matched_template_code": None,
                            "matched_template_label": None,
                            "catalog_template_code": None,
                            "matched_test_label": None,
                            "reason": (
                                f"Belgedeki çalışma kodu eşleşmesi ({sample_study_code}) ile seçili test "
                                f"({checked[0].get('display_label')}) çelişiyor; teyit bekliyor."
                            ),
                            "match_basis": "STUDY_CODE_MAPPING_CONFLICT",
                            "auto_bind": False,
                            "can_plan": False,
                            "locked_by_approved_plan": False,
                            "checked_count": len(checked),
                            "unclear_count": 0,
                        }

        # (b) Unique requested_analysis tie-breaker
        analysis_match = (
            match_test_to_catalog(name=sample_requested_analysis, strict_standard=False)
            if _clean_text(sample_requested_analysis)
            else None
        )
        if selected is None and analysis_match is not None and analysis_match["test_key"] != "UNKNOWN":
            analysis_hits = [t for t in checked if t.get("test_key") == analysis_match["test_key"]]
            if len(analysis_hits) == 1:
                selected = analysis_hits[0]
                match_basis = "REQUESTED_ANALYSIS_MATCH"
            elif len(checked) == 1:
                # Single document test contradicts Sales requested_analysis -> confirmation required
                return {
                    "status": STATUS_CONFIRMATION_REQUIRED,
                    "label": LABEL_CONFIRMATION_REQUIRED,
                    "matched_template_code": None,
                    "matched_template_label": None,
                    "catalog_template_code": None,
                    "matched_test_label": None,
                    "reason": (
                        f"Kayıttaki analiz ({sample_requested_analysis}) ile belgeden okunan test "
                        f"({checked[0].get('display_label')}) farklı; çalışma eşleşmesi teyit bekliyor."
                    ),
                    "match_basis": "ANALYSIS_CONFLICT",
                    "auto_bind": False,
                    "can_plan": False,
                    "locked_by_approved_plan": False,
                    "checked_count": len(checked),
                    "unclear_count": 0,
                }

        # (c) Single checked test with no conflicting requested_analysis
        if selected is None and len(checked) == 1:
            selected = checked[0]
            match_basis = "SINGLE_DOCUMENT_TEST"

        # (d) Multiple tests without unique tie-breaker
        if selected is None:
            return {
                "status": STATUS_CONFIRMATION_REQUIRED,
                "label": LABEL_CONFIRMATION_REQUIRED,
                "matched_template_code": None,
                "matched_template_label": None,
                "catalog_template_code": None,
                "matched_test_label": None,
                "reason": (
                    f"Belgede {len(checked)} seçili test bulunuyor ve bu çalışma kaydıyla tekil eşleşme sağlanamadı."
                ),
                "match_basis": "MULTIPLE_TESTS_AMBIGUOUS",
                "auto_bind": False,
                "can_plan": False,
                "locked_by_approved_plan": False,
                "checked_count": len(checked),
                "unclear_count": 0,
            }

        # Evaluate selected single document test
        cat_code = selected.get("catalog_template_code")
        if selected.get("template_ready") and cat_code and supports_draft_schedule(cat_code):
            tpl_lbl = _template_label(cat_code) or cat_code
            return {
                "status": STATUS_MATCHED_ACTIVE,
                "label": tpl_lbl,
                "matched_template_code": cat_code,
                "matched_template_label": tpl_lbl,
                "catalog_template_code": cat_code,
                "matched_test_label": selected.get("display_label"),
                "reason": f"Belgeden okunan '{selected.get('display_label')}' testi tam eşleşti.",
                "match_basis": match_basis,
                "auto_bind": True,
                "can_plan": True,
                "locked_by_approved_plan": False,
                "checked_count": len(checked),
                "unclear_count": 0,
            }

        return {
            "status": STATUS_TEMPLATE_NOT_READY,
            "label": LABEL_TEMPLATE_NOT_READY,
            "matched_template_code": None,
            "matched_template_label": None,
            "catalog_template_code": cat_code,
            "matched_test_label": selected.get("display_label"),
            "reason": f"{selected.get('display_label')} için aktif planlama şablonu hazır değil.",
            "match_basis": match_basis,
            "auto_bind": False,
            "can_plan": False,
            "locked_by_approved_plan": False,
            "checked_count": len(checked),
            "unclear_count": 0,
        }

    # 3. No document tests yet -> prioritize strict requested_analysis before unlocked DRAFT study so edits resync!
    if _clean_text(sample_requested_analysis):
        am = match_test_to_catalog(name=sample_requested_analysis, strict_standard=False)
        if am["template_ready"] and am["catalog_template_code"]:
            code = am["catalog_template_code"]
            tpl_lbl = _template_label(code) or code
            return {
                "status": STATUS_MATCHED_ACTIVE,
                "label": tpl_lbl,
                "matched_template_code": code,
                "matched_template_label": tpl_lbl,
                "catalog_template_code": code,
                "matched_test_label": sample_requested_analysis,
                "reason": "Talep edilen analiz aktif planlama şablonuyla tam eşleşti.",
                "match_basis": "REQUESTED_ANALYSIS",
                "auto_bind": True,
                "can_plan": True,
                "locked_by_approved_plan": False,
                "checked_count": 0,
                "unclear_count": 0,
            }
        return {
            "status": STATUS_TEMPLATE_NOT_READY,
            "label": LABEL_TEMPLATE_NOT_READY,
            "matched_template_code": None,
            "matched_template_label": None,
            "catalog_template_code": am["catalog_template_code"],
            "matched_test_label": sample_requested_analysis,
            "reason": f"{sample_requested_analysis} için aktif planlama şablonu hazır değil.",
            "match_basis": "REQUESTED_ANALYSIS",
            "auto_bind": False,
            "can_plan": False,
            "locked_by_approved_plan": False,
            "checked_count": 0,
            "unclear_count": 0,
        }

    if study is not None and getattr(study, "template_code", None):
        st_code = resolve_template_code(study.template_code)
        if st_code and supports_draft_schedule(st_code):
            tpl_lbl = _template_label(st_code) or st_code
            return {
                "status": STATUS_MATCHED_ACTIVE,
                "label": tpl_lbl,
                "matched_template_code": st_code,
                "matched_template_label": tpl_lbl,
                "catalog_template_code": st_code,
                "matched_test_label": tpl_lbl,
                "reason": "Mevcut çalışma kaydının şablonu kullanılıyor.",
                "match_basis": "EXISTING_STUDY",
                "auto_bind": False,
                "can_plan": True,
                "locked_by_approved_plan": False,
                "checked_count": 0,
                "unclear_count": 0,
            }
        return {
            "status": STATUS_TEMPLATE_NOT_READY,
            "label": LABEL_TEMPLATE_NOT_READY,
            "matched_template_code": None,
            "matched_template_label": None,
            "catalog_template_code": st_code or None,
            "matched_test_label": _template_label(st_code),
            "reason": "Çalışma şablonu aktif planlama için hazır değil.",
            "match_basis": "EXISTING_STUDY",
            "auto_bind": False,
            "can_plan": False,
            "locked_by_approved_plan": False,
            "checked_count": 0,
            "unclear_count": 0,
        }

    if sample_template_code:
        resolved = resolve_template_code(sample_template_code)
        if resolved and supports_draft_schedule(resolved):
            tpl_lbl = _template_label(resolved) or resolved
            return {
                "status": STATUS_MATCHED_ACTIVE,
                "label": tpl_lbl,
                "matched_template_code": resolved,
                "matched_template_label": tpl_lbl,
                "catalog_template_code": resolved,
                "matched_test_label": tpl_lbl,
                "reason": "Kayıtlı aktif çalışma şablonu kullanılıyor.",
                "match_basis": "SAMPLE_TEMPLATE_CODE",
                "auto_bind": False,
                "can_plan": True,
                "locked_by_approved_plan": False,
                "checked_count": 0,
                "unclear_count": 0,
            }
        return {
            "status": STATUS_TEMPLATE_NOT_READY,
            "label": LABEL_TEMPLATE_NOT_READY,
            "matched_template_code": None,
            "matched_template_label": None,
            "catalog_template_code": resolved or None,
            "matched_test_label": _template_label(resolved) or resolved,
            "reason": "Kayıtlı test şablonu aktif planlama için hazır değil.",
            "match_basis": "SAMPLE_TEMPLATE_CODE",
            "auto_bind": False,
            "can_plan": False,
            "locked_by_approved_plan": False,
            "checked_count": 0,
            "unclear_count": 0,
        }

    return {
        "status": STATUS_UNSET,
        "label": LABEL_UNSET,
        "matched_template_code": None,
        "matched_template_label": None,
        "catalog_template_code": None,
        "matched_test_label": None,
        "reason": "Henüz belge veya analiz eşleşmesi yok.",
        "match_basis": "NONE",
        "auto_bind": False,
        "can_plan": True,
        "locked_by_approved_plan": False,
        "checked_count": 0,
        "unclear_count": 0,
    }
