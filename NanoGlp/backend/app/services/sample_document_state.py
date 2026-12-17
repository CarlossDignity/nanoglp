"""Document selection and protocol assignment for sample tracking."""
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.sample import SampleRecord
from app.models.study import Study
from app.services import test_catalog_matcher as tcm
from app.services.protocol_registry import resolve_protocol


def resolve_sample_document_state(
    db: Session,
    sample: SampleRecord,
    study: Optional[Study] = None,
    dossier_docs: Optional[List[Any]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Derive fresh document-extracted tests and strict template resolution for a SampleRecord.
    Reads live dossier Documents when available (preventing stale drawer data after document delete/reparse),
    falling back to sample.document_autofill only when no Document rows exist for synthetic fixtures.
    """
    docs_loaded = dossier_docs
    if docs_loaded is None:
        if sample.study_code:
            docs_loaded = (
                db.query(Document)
                .filter(Document.dossier_key == sample.study_code)
                .order_by(Document.uploaded_at.desc(), Document.id.desc())
                .all()
            )
        else:
            docs_loaded = []

    doc_tests, doc_mappings = tcm.extract_authoritative_dossier_tests(docs_loaded)
    if not doc_tests and not docs_loaded and isinstance(sample.document_autofill, dict):
        # Preserve synthetic/fixture autofill tests only if not tied to deleted Document IDs.
        source_docs = sample.document_autofill.get("source_documents") or []
        saved_tests = sample.document_autofill.get("requested_tests") or []
        if saved_tests and not source_docs:
            doc_tests = tcm.deduplicate_requested_tests(
                [e for e in (tcm.enrich_requested_test(rt) for rt in saved_tests) if e is not None]
            )

    tests_for_match = doc_tests
    if sample.confirmed_test:
        confirmed = sample.confirmed_test
        test = tcm.enrich_requested_test({**confirmed, "study_code": None})
        if test is not None:
            tests_for_match = [test]
        doc_mappings = []
    locked = tcm.is_study_plan_locked(db, sample, study)
    resolution = tcm.resolve_sample_template_match(
        sample_study_code=sample.study_code,
        sample_requested_analysis=sample.requested_analysis,
        sample_template_code=sample.template_code,
        document_tests=tests_for_match,
        study_code_mappings=doc_mappings,
        study=study,
        locked_by_approved_plan=locked,
    )
    return tests_for_match if sample.parent_sample_id else doc_tests, resolution


def assign_sample_template(sample: SampleRecord, code: Optional[str]) -> None:
    if code is None:
        sample.template_code = None
        sample.template_version = None
        return
    protocol = resolve_protocol(code)
    sample.template_code = protocol.template_code
    sample.template_version = protocol.template_version


def infer_sample_template_code(requested_analysis: Optional[str]) -> Optional[str]:
    if not requested_analysis:
        return None
    return tcm.match_test_to_catalog(name=requested_analysis, strict_standard=False)["catalog_template_code"]


_CONFLICT_FIELDS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("test_item_name", "Test maddesinin adı", ("test_item_name",)),
    ("lot_no", "Lot / Seri no", ("lot_batch_no", "lot_no")),
    ("sponsor_name", "Sponsor", ("sponsor_name",)),
    ("billing_company", "Fatura firması", ("billing_company",)),
    ("manufacture_date", "Üretim tarihi", ("manufacture_date",)),
    ("expiry_date", "Son kullanma tarihi", ("expiry_date",)),
    ("storage_condition", "Saklama koşulu", ("storage_conditions", "storage_condition")),
    ("extraction_polar_solvent", "Polar çözücü", ("extraction_polar_solvent",)),
    ("extraction_non_polar_solvent", "Apolar çözücü", ("extraction_non_polar_solvent",)),
    ("animal_species", "Hayvan türü", ("animal_species_strain", "animal_species")),
    ("animal_count", "Hayvan sayısı", ("animal_count",)),
    ("hadyek_no", "HADYEK protokol no", ("hadyek_no",)),
)


_AUTHORITATIVE_BATCH_CATEGORIES = {"TIIS_FORM", "COA_CERTIFICATE"}
_SDS_FILENAME_HINTS = ("sds", "msds", "gbf", "safety data", "guvenlik bilgi")
_TIIS_COA_FILENAME_HINTS = ("tiis", "fm.075", "fm075", "fm.076", "fm076", "coa", "analiz sertifik", "certificate of analysis")
_NAME_COMPAT_FIELDS = {"test_item_name", "sponsor_name", "billing_company"}
_NEGATION_TOKENS = frozenset({"non", "no", "not", "without", "free", "olmayan", "icermeyen", "siz", "suz", "haric"})


def _norm_conflict_value(val: Any) -> str:
    if val is None:
        return ""
    text = " ".join(str(val).split()).strip()
    return text


def _has_word_hint(folded_name: str, hints: Tuple[str, ...]) -> bool:
    import re
    return any(re.search(rf"(?:^|[^a-z0-9]){re.escape(h)}(?:$|[^a-z0-9])", folded_name) for h in hints)


def _is_sds_or_non_batch_doc(doc: Any, data: Dict[str, Any]) -> bool:
    cat = (data.get("doc_category") or getattr(doc, "doc_category", None) or "").strip().upper()
    if cat not in _AUTHORITATIVE_BATCH_CATEGORIES:
        return True
    fname = tcm.fold_tr(getattr(doc, "original_filename", None) or getattr(doc, "filename", None) or "")
    # Never override an explicitly titled TIIS/CoA file (e.g. "TIIS_with_MSDS.pdf")
    if _has_word_hint(fname, _TIIS_COA_FILENAME_HINTS):
        return False
    if _has_word_hint(fname, _SDS_FILENAME_HINTS):
        return True
    return False


def _norm_name_for_compat(val: str) -> str:
    folded = tcm.fold_tr(val)
    cleaned = "".join(ch if (ch.isalnum() or ch in "% ") else " " for ch in folded)
    return " ".join(cleaned.split()).strip()


def _are_compatible_names(a: str, b: str) -> bool:
    na = _norm_name_for_compat(a)
    nb = _norm_name_for_compat(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    short, long_s = (na, nb) if len(na) <= len(nb) else (nb, na)
    # Guard against polarity/negation flips like "Alcohol 70% Gel" vs "Non-Alcohol 70% Gel"
    short_tokens = set(short.split())
    long_tokens = set(long_s.split())
    extra_tokens = long_tokens - short_tokens
    if extra_tokens & _NEGATION_TOKENS:
        return False
    # Short brand/product name that is a prefix/containment of the full descriptive title
    if len(short) >= 8 and (long_s.startswith(short + " ") or f" {short} " in f" {long_s} "):
        return True
    return False


def detect_document_conflicts(
    db: Session,
    sample: SampleRecord,
    dossier_docs: Optional[List[Any]] = None,
) -> List[Dict[str, Any]]:
    """Detect real conflicting OCR-extracted field values across authoritative batch documents (TIIS <-> CoA).

    Excludes SDS/MSDS, quotation/approval, and generic reference sheets (whose preparation/revision
    dates are not sample batch production/expiry dates), and treats short/long compatible product
    or sponsor titles as matching rather than contradictory.
    """
    docs = dossier_docs
    if docs is None:
        if sample.study_code:
            docs = (
                db.query(Document)
                .filter(Document.dossier_key == sample.study_code)
                .order_by(Document.uploaded_at.desc(), Document.id.desc())
                .all()
            )
        else:
            docs = []
    conflicts: List[Dict[str, Any]] = []
    for field_key, field_label, alias_keys in _CONFLICT_FIELDS:
        entries: List[Tuple[str, Dict[str, Any]]] = []
        for doc in docs:
            if getattr(doc, "status", None) == "FAILED":
                continue
            data = getattr(doc, "extracted_data", None)
            if not isinstance(data, dict):
                continue
            if _is_sds_or_non_batch_doc(doc, data):
                continue
            raw_val = None
            matched_alias = field_key
            for ak in alias_keys:
                cand = data.get(ak)
                if _norm_conflict_value(cand):
                    raw_val = cand
                    matched_alias = ak
                    break
            cleaned = _norm_conflict_value(raw_val)
            if not cleaned or cleaned in ("-", "—", "N/A", "TBD"):
                continue
            norm = tcm.fold_tr(cleaned)
            source_pages = data.get("source_pages") if isinstance(data.get("source_pages"), dict) else {}
            field_pages = data.get("field_pages") if isinstance(data.get("field_pages"), dict) else {}
            page_no = source_pages.get(matched_alias) or field_pages.get(matched_alias) or source_pages.get(field_key) or data.get("source_page")
            item = {
                "value": cleaned,
                "source_doc": getattr(doc, "original_filename", None) or getattr(doc, "filename", None) or f"Belge #{getattr(doc, 'id', '')}",
                "doc_category": data.get("doc_category") or getattr(doc, "doc_category", None),
                "source_page": page_no,
            }
            matched_existing = False
            for idx, (existing_norm, existing_item) in enumerate(entries):
                if norm == existing_norm:
                    matched_existing = True
                    break
                if field_key in _NAME_COMPAT_FIELDS and _are_compatible_names(cleaned, existing_item["value"]):
                    # Keep the more descriptive (longer) label as representative
                    if len(cleaned) > len(existing_item["value"]):
                        entries[idx] = (norm, item)
                    matched_existing = True
                    break
            if not matched_existing:
                entries.append((norm, item))
        if len(entries) > 1:
            conflicts.append({
                "field": field_key,
                "label": field_label,
                "values": [item for _, item in entries],
            })
    return conflicts
