"""Confirmed TIIS tests and their independent execution records."""

import hashlib
import json
from uuid import uuid4

from app.models.document import Document
from app.models.sample import SampleRecord
from app.services import sample_service as ss
from app.services import test_catalog_matcher as tcm
from app.services.sample_document_state import assign_sample_template


def test_identity(row):
    key = row.get("test_key") or "UNKNOWN"
    label = row.get("raw_label") if key == "UNKNOWN" else ""
    raw_std = row.get("standard") or ""
    canonical_stds = tcm.extract_standards(raw_std)
    norm_std = canonical_stds[0] if len(canonical_stds) == 1 else raw_std
    identity = json.dumps(
        [key, tcm.fold_tr(label or ""), tcm.fold_tr(norm_std),
         tcm.fold_tr(row.get("sub_method") or "")],
        ensure_ascii=False,
    )
    return hashlib.sha256(identity.encode()).hexdigest()


def confirmation_token(db, sample, tests):
    source_ids = {row.get("source_doc_id") for row in tests}
    if len(source_ids) != 1 or None in source_ids or any(row.get("mark_status") != "CHECKED" for row in tests):
        return None
    source = db.get(Document, next(iter(source_ids)))
    if source is None or source.status == "FAILED" or source.dossier_key != sample.study_code:
        return None
    data = source.extracted_data if isinstance(source.extracted_data, dict) else {}
    if (data.get("doc_category") or source.doc_category) != "TIIS_FORM":
        return None
    explicit_codes = [row.get("study_code") for row in tests]
    explicit_codes += [row.get("study_code") for row in data.get("study_code_mappings") or [] if isinstance(row, dict)]
    known_codes = {
        ss.norm_key(code).replace(" ", "")
        for code in [sample.study_code, sample.official_study_code, *(child.official_study_code for child in children_for(db, sample))]
        if code
    }
    if any(ss.norm_key(code).replace(" ", "") not in known_codes for code in explicit_codes if code):
        return None
    raw = json.dumps(tests, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def children_for(db, sample):
    return db.query(SampleRecord).filter_by(parent_sample_id=sample.id).order_by(SampleRecord.id).all()


def is_container_only(db, sample):
    return not sample.parent_sample_id and not sample.confirmed_test and (
        db.query(SampleRecord.id).filter_by(parent_sample_id=sample.id).first() is not None
    )


def confirm_requested_tests(db, parent, tests, actor_id):
    existing = {child.requested_test_key: child for child in children_for(db, parent)}
    if parent.confirmed_test:
        existing[test_identity(parent.confirmed_test)] = parent
    study = ss.find_study(db, parent.study_code)
    legacy_work = study is not None or bool(parent.official_study_code) or any(
        value for key, value in (parent.workflow or {}).items() if key.isdigit() and int(key) not in ss.REQUEST_SHARED_STEPS
    ) or any((parent.experiment_start_date, parent.experiment_end_date, parent.draft_report_date, parent.final_report_date))

    if not existing and legacy_work:
        legacy_code = study.template_code if study else parent.template_code
        legacy_key = tcm.match_test_to_catalog(name=parent.requested_analysis or "", strict_standard=False)["test_key"]
        matches = [
            row for row in tests
            if (legacy_code and row.get("catalog_template_code") == legacy_code)
            or (not legacy_code and legacy_key != "UNKNOWN" and row.get("test_key") == legacy_key)
        ]
        if len(matches) != 1:
            raise ValueError("Mevcut çalışma geçmişi tek bir taleple eşleştirilemedi. Kayıt sahibiyle teyit edin.")
        row = matches[0]
        parent.confirmed_test = {**row, "confirmed_by_id": actor_id}
        existing[test_identity(row)] = parent

    created = []
    parent_lab_rev02 = (parent.workflow or {}).get("lab_rev02") if isinstance(parent.workflow, dict) else None
    parent_enforced = isinstance(parent_lab_rev02, dict) and parent_lab_rev02.get("enforced") is True
    for row in tests:
        key = test_identity(row)
        if key in existing:
            continue
        child = SampleRecord(
            parent_sample=parent,
            study_code=f"TEST-{uuid4().hex.upper()}",
            needs_official_code=True,
            requested_test_key=key,
            confirmed_test={**row, "confirmed_by_id": actor_id},
            requested_analysis=(row.get("display_label") or row.get("raw_label") or "")[:255],
            stored_status="PLANNED" if parent.lab_arrival_date else "EXPECTED",
            workflow={"lab_rev02": {"version": 2, "enforced": True, "revision": 0}} if parent_enforced else None,
            **{field: getattr(parent, field) for field in ss.REQUEST_SHARED_FIELDS},
        )
        assign_sample_template(child, row.get("catalog_template_code"))
        db.add(child)
        existing[key] = child
        created.append(child)
    db.flush()
    return created
