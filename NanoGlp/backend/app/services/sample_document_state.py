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
