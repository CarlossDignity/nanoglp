from datetime import date, datetime, time, timedelta, timezone
import re
from typing import List, Optional, Literal
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models.conflict import Conflict, ConflictSeverity
from app.models.sample import SampleRecord
from app.models.study import Study, StudyStatus
from app.models.study_step import StudyStep, StepStatus
from app.models.user import User, UserRole, has_role, user_role_codes
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.equipment import Equipment
from app.models.calibration import SystemCalibration
from app.schemas.conflict import ConflictOut
from app.seed import seed_default_equipment
from app.services.capacity_service import require_available_manual_start
from app.services.scheduling_engine import (
    COMPARED_STUDY_STATUSES,
    EXCLUDED_WORKLOAD_ROLES,
    REFERENCE_DATE,
    _safe_capacity_report,
    apply_conflict_resolution,
    approve_biological_revision,
    build_conflict_resolutions,
    check_personnel_workload,
    check_step_revision_eligibility,
    calculate_personnel_workload,
    compute_biological_dependency_info,
    enrich_conflicts_with_category,
    get_all_studies_calendar_details,
    get_study_extraction_usage,
    get_study_schedule_detail,
    is_eligible_lab_personnel,
    is_historical_unverified_step,
    preview_biological_revision,
    preview_study_schedule,
    recompute_all_conflicts,
    revalidate_study_conflicts,
    schedule_new_study,
    ensure_no_execution_for_full_replan,
    sync_historical_completion_and_conflicts,
    MAX_DAILY_WORKLOAD_MINUTES,
)
from app.services.protocol_registry import (
    ProtocolReadinessError,
    UnknownProtocolError,
    list_catalog_protocols,
    require_protocol_capability,
    resolve_protocol,
)
from app.services.templates import (
    TEMPLATES,
    DEFAULT_TEMPLATE_CODE,
    ensure_default_calibrations,
    PILOT_TEMPLATE_UNAVAILABLE,
    get_template,
    resolve_template_code,
)
from app.utils.security import get_current_user, has_capability, require_management_read, require_management_write
from app.utils.facility_time import FACILITY_TZ, facility_now, facility_today

router = APIRouter(prefix="/planning", tags=["Operasyonel Planlama ve Çakışma Yönetimi"])


class ScheduleStudyRequest(BaseModel):
    """Seçilen takip kaydından yeni bir taslak üretir veya mevcut taslağı günceller."""
    study_id: Optional[int] = None
    sample_id: Optional[int] = None
    study_code: Optional[str] = None
    acclimatization_start_date: date
    study_director_id: Optional[int] = None
    former_study_director_name: Optional[str] = None
    template_code: str = DEFAULT_TEMPLATE_CODE
    extraction_start_offset_days: Optional[int] = None
    align_extraction_to_friday: bool = False
    auto_approve: bool = False

    title: Optional[str] = None
    test_type: Optional[str] = None
    guideline: Optional[str] = None
    sponsor_name: Optional[str] = None
    sponsor_contact: Optional[str] = None
    test_item_name: Optional[str] = None
    test_item_batch: Optional[str] = None
    manufacture_date: Optional[str] = None
    expiry_date: Optional[str] = None
    test_item_storage_condition: Optional[str] = None
    physical_state: Optional[str] = None
    sterility: Optional[str] = None
    extraction_polar: Optional[bool] = None
    extraction_polar_solvent: Optional[str] = None
    extraction_non_polar: Optional[bool] = None
    extraction_non_polar_solvent: Optional[str] = None
    extraction_ratio: Optional[str] = None
    extraction_conditions: Optional[str] = None
    animal_species_strain: Optional[str] = None
    animal_count: Optional[int] = None
    animal_birth_date: Optional[str] = None
    requested_start_period: Optional[str] = None
    dossier_metadata: Optional[dict] = None
    source_document_id: Optional[int] = None
    source_document_ids: Optional[List[int]] = None

    @model_validator(mode="after")
    def _require_identifier(self):
        if self.sample_id is None and self.study_id is None and not (self.study_code and self.study_code.strip()):
            raise ValueError("Numune & Çalışma Takip kaydı seçilmelidir.")
        return self


class PreviewScheduleRequest(BaseModel):
    study_id: Optional[int] = None
    sample_id: Optional[int] = None
    study_code: Optional[str] = None
    acclimatization_start_date: date
    study_director_id: Optional[int] = None
    template_code: str = DEFAULT_TEMPLATE_CODE
    extraction_start_offset_days: Optional[int] = 0
    align_extraction_to_friday: bool = False
    extraction_polar: Optional[bool] = None
    extraction_polar_solvent: Optional[str] = None
    extraction_non_polar: Optional[bool] = None
    extraction_non_polar_solvent: Optional[str] = None
    find_clean_suggestion: bool = True


class CheckWorkloadRequest(BaseModel):
    personnel_id: int
    target_date: date
    study_id: Optional[int] = None


class ResolveConflictRequest(BaseModel):
    resolution_notes: str
    resolved_by_id: Optional[int] = None


class ApplyResolutionRequest(BaseModel):
    action: str
    target_user_id: Optional[int] = None


def _facility_now() -> datetime:
    """Tesis yerel saatini (Europe/Istanbul, UTC+03:00 naive datetime) döner."""
    return facility_now()


class UpdateStepStatusRequest(BaseModel):
    status: Optional[StepStatus] = None
    notes: Optional[str] = None
    actual_start: Optional[str] = None
    actual_end: Optional[str] = None
    actual_reference_time: Optional[str] = None
    biological_reference_time: Optional[str] = None
    reference_time: Optional[str] = None
    deviation_notes: Optional[str] = None
    preserve_missing_actuals: bool = False
    actual_start_unknown: bool = False
    actual_end_unknown: bool = False


def _parse_step_dt(
    val: Optional[str | datetime],
    fallback_date: date,
    field_name: str = "tarih/saat",
) -> Optional[datetime]:
    """
    Gelen zaman damgasını tesis yerel saatine (Europe/Istanbul, UTC+03:00 naive datetime) normalize eder.
    - '2026-11-11T07:00:00Z' ve '2026-11-11T07:00:00+00:00' -> 2026-11-11 10:00:00 (yerel)
    - '2026-11-11T10:00:00+03:00' -> 2026-11-11 10:00:00 (yerel)
    - '2026-11-11T10:00:00' (naive) -> 2026-11-11 10:00:00 (yerel)
    Bozuk formatlarda HTTP 422 fırlatır.
    """
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is not None and val.tzinfo.utcoffset(val) is not None:
            return val.astimezone(FACILITY_TZ).replace(tzinfo=None)
        return val
    raw = str(val).strip()
    if not raw:
        return None
    if ":" in raw and "T" not in raw and "t" not in raw and "-" not in raw and " " not in raw:
        try:
            parts = [int(x) for x in raw.split(":")]
            if len(parts) not in (2, 3):
                raise ValueError("Geçersiz saat parçası")
            return datetime.combine(
                fallback_date,
                time(parts[0], parts[1], parts[2] if len(parts) > 2 else 0),
            )
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Geçersiz {field_name} formatı: '{val}'.",
            ) from exc

    iso_str = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    try:
        dt = datetime.fromisoformat(iso_str)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Geçersiz {field_name} formatı: '{val}'. ISO-8601 (YYYY-AA-GGTHH:DD:SS) formatı bekleniyor.",
        ) from exc

    if dt.tzinfo is not None and dt.tzinfo.utcoffset(dt) is not None:
        dt = dt.astimezone(FACILITY_TZ).replace(tzinfo=None)
    return dt


def _serialize_step(s: StudyStep, study_steps: Optional[List[StudyStep]] = None) -> dict:
    bio_item: dict = {}
    dep_steps: list = []
    rev_proposals: list = []
    inelig_steps: list = []
    source_devs: list = []
    bio_revs: list = []
    if s.study is not None:
        steps_list = study_steps if study_steps is not None else list(getattr(s.study, "steps", None) or [s])
        bio_info = compute_biological_dependency_info(s.study, steps_list)
        bio_item = bio_info["by_step_id"].get(s.id) or {}
        dep_steps = bio_info["dependent_by_ref_order"].get(s.step_order, [])
        rev_proposals = bio_info["revision_proposals"]
        inelig_steps = bio_info["ineligible_revision_steps"]
        source_devs = bio_info["source_deviations"]
        bio_revs = bio_info["biological_revisions"]

    dev_min = bio_item.get("deviation_minutes", 0)
    return {
        "id": s.id,
        "study_id": s.study_id,
        "study_code": s.study.study_code,
        "display_study_code": s.study.display_study_code,
        "study_title": s.study.title,
        "study_status": s.study.status.value,
        "study_day": s.study_day,
        "step_order": s.step_order,
        "step_name": s.step_name,
        "step_type": s.step_type,
        "planned_start": s.planned_start.isoformat(),
        "planned_end": s.planned_end.isoformat(),
        "actual_start": s.actual_start.isoformat() if s.actual_start else None,
        "actual_end": s.actual_end.isoformat() if s.actual_end else None,
        "actual_reference_time": (
            s.actual_reference_time.isoformat() if getattr(s, "actual_reference_time", None) else None
        ),
        "planned_reference_time": bio_item.get("planned_reference_time"),
        "requires_reference_time": bio_item.get("requires_reference_time", False),
        "reference_time_role": bio_item.get("reference_time_role"),
        "reference_time_label": bio_item.get("reference_time_label"),
        "expected_start": bio_item.get("expected_start", s.planned_start.isoformat()),
        "expected_end": bio_item.get("expected_end", s.planned_end.isoformat()),
        "expected_reference_time": bio_item.get("expected_reference_time"),
        "deviation_minutes": dev_min,
        "reference_deviation_minutes": dev_min,
        "schedule_deviation_minutes": bio_item.get("schedule_deviation_minutes", 0),
        "actual_observation_deviation_minutes": bio_item.get("actual_observation_deviation_minutes"),
        "tolerance_minutes": bio_item.get("tolerance_minutes", s.biological_tolerance_minutes or 0),
        "exceeds_biological_tolerance": bio_item.get("exceeds_tolerance", False),
        "requires_plan_revision": bio_item.get("requires_revision", False),
        "revision_suggestion": bio_item.get("revision_suggestion"),
        "eligible_for_revision": bio_item.get("eligible_for_revision", False),
        "ineligible_reason": bio_item.get("ineligible_reason"),
        "proposed_study_day": bio_item.get("proposed_study_day", s.study_day),
        "expected_study_day": bio_item.get("expected_study_day", s.study_day),
        "day_changed": bio_item.get("day_changed", False),
        "expected_day_changed": bio_item.get("expected_day_changed", False),
        "sd_revision_approved": bio_item.get("sd_revision_approved", False),
        "sd_revision_decision": bio_item.get("sd_revision_decision"),
        "deviation_notes": s.deviation_notes,
        "dependent_steps": dep_steps,
        "revision_proposals": rev_proposals,
        "ineligible_revision_steps": inelig_steps,
        "source_deviations": source_devs,
        "biological_revisions": bio_revs,
        "duration_minutes": s.duration_minutes,
        "is_biological_fixed_time": s.is_biological_fixed_time,
        "biological_tolerance_minutes": s.biological_tolerance_minutes,
        "assignee_ids": s.assignee_ids,
        "assignee_names": [u.full_name for u in s.assignees],
        "status": s.status.value,
    }


def _apply_dossier_fields_to_study(study: Study, payload: ScheduleStudyRequest) -> None:
    """Birleştirilmiş çalışma dosyasından (Dossier) gelen alanları Study modeline yazar."""
    study.acclimatization_start_date = payload.acclimatization_start_date
    if payload.template_code:
        study.template_code = payload.template_code
    if payload.study_director_id is not None:
        study.study_director_id = payload.study_director_id
    for attr in (
        "title",
        "test_type",
        "guideline",
        "sponsor_name",
        "sponsor_contact",
        "test_item_name",
        "test_item_batch",
        "manufacture_date",
        "expiry_date",
        "test_item_storage_condition",
        "physical_state",
        "sterility",
        "extraction_polar",
        "extraction_polar_solvent",
        "extraction_non_polar",
        "extraction_non_polar_solvent",
        "extraction_ratio",
        "extraction_conditions",
        "animal_species_strain",
        "animal_count",
        "animal_birth_date",
        "requested_start_period",
    ):
        val = getattr(payload, attr, None)
        if val is not None and val != "":
            setattr(study, attr, val)

    if payload.dossier_metadata is not None:
        existing_meta = study.dossier_metadata if isinstance(study.dossier_metadata, dict) else {}
        mode = existing_meta.get("raw_data_mode")
        schedule_review = existing_meta.get("schedule_review")
        metadata = dict(payload.dossier_metadata)
        metadata.pop("raw_data_mode", None)
        metadata.pop("schedule_review", None)
        if mode:
            metadata["raw_data_mode"] = mode
        if schedule_review is not None:
            metadata["schedule_review"] = schedule_review
        study.dossier_metadata = metadata


def _require_tracking_sample(
    db: Session, sample_id: Optional[int] = None, study_id: Optional[int] = None, study_code: Optional[str] = None,
) -> SampleRecord:
    code = (study_code or "").strip()
    if study_id is not None:
        study = db.get(Study, study_id)
        if study is None:
            raise HTTPException(status_code=404, detail="Seçili çalışma bulunamadı.")
        if code and code != study.study_code:
            raise HTTPException(status_code=409, detail="Seçili çalışma ile gönderilen çalışma kodu uyuşmuyor.")
        code = study.study_code

    if sample_id is not None:
        sample = db.get(SampleRecord, sample_id)
    else:
        sample = db.query(SampleRecord).filter_by(study_code=code).first()
    if sample is None:
        raise HTTPException(status_code=404, detail="Numune & Çalışma Takip kaydı bulunamadı. Satışın açtığı kaydı seçin.")
    if code and code != sample.study_code:
        raise HTTPException(status_code=409, detail="Seçili numune ile çalışma kodu uyuşmuyor.")
    return sample


def _validate_sample_template_for_planning(
    db: Session,
    sample: Optional[SampleRecord],
    study: Optional[Study],
    requested_template_code: Optional[str],
) -> str:
    """Enforce strict sample template resolution before preview or schedule creation."""
    from app.services.sample_document_state import resolve_sample_document_state
    from app.services import test_catalog_matcher as tcm
    from app.services.sample_requested_tests import confirmation_token, is_container_only
    from app.services.templates import resolve_template_code

    req_norm = resolve_template_code(requested_template_code) if requested_template_code else None
    if sample is not None:
        from app.services import sales_ops_workflow as _sales_ops

        cancel_err = _sales_ops.is_sample_cancelled_for_planning(db, sample)
        if cancel_err:
            raise HTTPException(409, cancel_err)
        if sample.study_code_pending:
            raise HTTPException(409, "Önce Test Birim Yöneticisi çalışma kodunu atamalıdır.")
        if is_container_only(db, sample):
            raise HTTPException(409, "Takvim için ana numune kaydından ilgili testi seçin.")
        doc_tests, res = resolve_sample_document_state(db, sample, study=study)
        if res["status"] == tcm.STATUS_CONFIRMATION_REQUIRED:
            raise HTTPException(status_code=422, detail=res.get("reason") or tcm.LABEL_CONFIRMATION_REQUIRED)
        if res["status"] == tcm.STATUS_TEMPLATE_NOT_READY:
            if res.get("catalog_template_code") in TEMPLATES:
                try:
                    require_protocol_capability(res["catalog_template_code"], "draft_schedule", action_label="Taslak takvim", status_code=409)
                except ProtocolReadinessError as exc:
                    raise exc.to_http_exception() from exc
            raise HTTPException(status_code=422, detail=res.get("reason") or PILOT_TEMPLATE_UNAVAILABLE)
        if res["status"] == tcm.STATUS_MATCHED_ACTIVE:
            if study is None and not sample.confirmed_test and len(doc_tests) > 1 and confirmation_token(db, sample, doc_tests):
                raise HTTPException(409, "Önce talep edilen testleri onaylayın ve planlanacak test kaydını seçin.")
            matched = res["matched_template_code"]
            if req_norm and req_norm != matched:
                raise HTTPException(
                    status_code=422,
                    detail=f"Seçili şablon ({req_norm}) çalışma kaydının eşleşen şablonu ({matched}) ile uyuşmuyor.",
                )
            req_norm = matched

    recorded = resolve_template_code(study.template_code) if study is not None else None
    if req_norm and recorded and req_norm != recorded:
        raise HTTPException(422, f"Çalışma şablonu ({recorded}) değiştirilemez.")
    return req_norm or recorded or DEFAULT_TEMPLATE_CODE


def _resolve_or_create_draft_study(
    db: Session, sample: SampleRecord, payload: ScheduleStudyRequest, actor_id: int,
) -> Study:
    code = sample.study_code
    study = db.query(Study).filter_by(study_code=code).first()
    try:
        req_proto = resolve_protocol(payload.template_code)
    except UnknownProtocolError as ue:
        raise HTTPException(status_code=422, detail=str(ue))

    if study is not None and study.template_code:
        existing_proto = resolve_protocol(study)
        if existing_proto.template_code != req_proto.template_code:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"'{code}' çalışması '{existing_proto.template_code}' şablonuna bağlıdır; "
                    f"farklı bir şablon ('{req_proto.template_code}') ile ezilemez."
                ),
            )
    elif sample.template_code:
        sample_proto = resolve_protocol(sample.template_code)
        if sample_proto.template_code != req_proto.template_code:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"'{code}' numune kaydı '{sample_proto.template_code}' şablonuna bağlıdır; "
                    f"farklı bir şablon ('{req_proto.template_code}') ile planlanamaz."
                ),
            )

    try:
        proto_spec = require_protocol_capability(
            req_proto.template_code,
            "draft_schedule",
            action_label="Taslak takvim oluşturma",
            status_code=409,
        )
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre

    payload.template_code = proto_spec.template_code

    try:
        template = get_template(payload.template_code, db=db)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    require_available_manual_start(db, template.code, payload.acclimatization_start_date)

    if payload.study_director_id is not None:
        sd_check = db.query(User).filter(User.id == payload.study_director_id).first()
        if (
            not sd_check or not sd_check.is_active
            or not has_role(sd_check, UserRole.STUDY_DIRECTOR) or not is_eligible_lab_personnel(sd_check)
        ):
            raise HTTPException(
                status_code=400,
                detail="Çalışma Yöneticisi ataması için aktif ve Çalışma Yöneticisi rolü olan bir kullanıcı seçin.",
            )

    if study:
        ensure_no_execution_for_full_replan(db, study)
        if study.status == StudyStatus.DRAFT:
            if payload.study_id is None and not payload.title:
                study.title = f"{template.standard} {template.title} ({sample.display_study_code})"
            study.template_code = proto_spec.template_code
            study.template_version = proto_spec.template_version
            _apply_dossier_fields_to_study(study, payload)
            db.flush()
        return study

    director_id = payload.study_director_id
    if director_id is None:
        raise HTTPException(status_code=422, detail="Atama yazısındaki Çalışma Yöneticisini seçin; otomatik kişi atanmaz.")

    study = Study(
        study_code=code,
        request_study_code=sample.request_code if sample.parent_sample_id or sample.needs_official_code else None,
        official_study_code=sample.official_study_code,
        template_code=proto_spec.template_code,
        template_version=proto_spec.template_version,
        title=payload.title or f"{template.standard} {template.title} ({sample.display_study_code})",
        test_item_name=payload.test_item_name or "BELİRTİLMEDİ — SD tarafından girilecek",
        study_director_id=director_id,
        status=StudyStatus.DRAFT,
    )
    _apply_dossier_fields_to_study(study, payload)
    study.dossier_metadata = {**(study.dossier_metadata or {}), "raw_data_mode": "DUAL_ENTRY"}
    db.add(study)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        if db.query(Study).filter_by(study_code=code).first() is None:
            raise
        raise HTTPException(status_code=409, detail="Bu kayıt için bir plan oluşturuldu. Planı yeniden açın.")

    db.add(AuditLog(
        user_id=actor_id,
        entity_name="Study",
        entity_id=study.id,
        action="CREATE",
        reason=f"Numune & Çalışma Takip kaydı '{code}' için taslak plan oluşturuldu.",
    ))
    db.flush()
    return study


@router.post("/preview-schedule", summary="Veritabanına Kaydetmeden Plan & Çakışma Önizlemesi (Salt-Okunur)")
def api_preview_schedule(
    payload: PreviewScheduleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    if not (
        has_capability(current_user, "planning.preview_plan")
        or has_capability(current_user, "planning.prepare_schedule")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Çalışma planı önizleme yetkiniz bulunmuyor.",
        )

    study_code = (payload.study_code or "").strip() or None
    study_id = payload.study_id
    template_code = payload.template_code if "template_code" in payload.model_fields_set else None
    extraction_polar = payload.extraction_polar
    extraction_polar_solvent = payload.extraction_polar_solvent
    extraction_non_polar = payload.extraction_non_polar
    extraction_non_polar_solvent = payload.extraction_non_polar_solvent

    srec: Optional[SampleRecord] = None
    if payload.sample_id is not None:
        srec = _require_tracking_sample(db, payload.sample_id, study_id, study_code)
        study_code = srec.study_code
        if study_id is None:
            matched_st = db.query(Study).filter(Study.study_code == study_code).first()
            if matched_st is not None:
                study_id = matched_st.id
    else:
        if study_id is not None:
            matched_st = db.get(Study, study_id)
            if matched_st is not None and not study_code:
                study_code = matched_st.study_code
        if study_code:
            norm_sc = re.sub(r"\s+", "", study_code).upper()
            srec = db.query(SampleRecord).filter(SampleRecord.study_code == norm_sc).first()
            if srec is None:
                srec = next(
                    (
                        cand for cand in db.query(SampleRecord).all()
                        if re.sub(r"\s+", "", cand.study_code or "").upper() == norm_sc
                    ),
                    None,
                )
            if srec is not None:
                study_code = srec.study_code

    if srec is not None:
        if extraction_polar is None:
            extraction_polar = srec.extraction_polar
        if not extraction_polar_solvent:
            extraction_polar_solvent = srec.extraction_polar_solvent
        if extraction_polar is None and extraction_polar_solvent:
            extraction_polar = True
        if extraction_non_polar is None:
            extraction_non_polar = srec.extraction_non_polar
        if not extraction_non_polar_solvent:
            extraction_non_polar_solvent = srec.extraction_non_polar_solvent
        if extraction_non_polar is None and extraction_non_polar_solvent:
            extraction_non_polar = True

    existing = db.get(Study, study_id) if study_id is not None else (
        db.query(Study).filter(Study.study_code == study_code).first() if study_code else None
    )
    template_code = _validate_sample_template_for_planning(db, srec, existing, template_code)
    try:
        proto_spec = require_protocol_capability(
            template_code,
            "planning_preview",
            template_version=existing.template_version if existing is not None else None,
            action_label="Takvim önizleme",
            status_code=409,
        )
    except UnknownProtocolError as ue:
        raise HTTPException(422, str(ue)) from ue
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    template_code = proto_spec.template_code

    display_code = srec.display_study_code if srec is not None else None
    try:
        result = preview_study_schedule(
            db=db,
            acclimatization_start_date=payload.acclimatization_start_date,
            template_code=template_code,
            study_code=study_code,
            study_id=study_id,
            study_director_id=payload.study_director_id,
            extraction_start_offset_days=payload.extraction_start_offset_days or 0,
            align_extraction_to_friday=payload.align_extraction_to_friday,
            extraction_polar=extraction_polar,
            extraction_polar_solvent=extraction_polar_solvent,
            extraction_non_polar=extraction_non_polar,
            extraction_non_polar_solvent=extraction_non_polar_solvent,
            find_clean_suggestion=payload.find_clean_suggestion,
        )
        if display_code:
            result["display_study_code"] = display_code
        return result
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve))


@router.post("/schedule-study", summary="Numune Takip kaydının operasyonel planını kaydet")
def api_schedule_new_study(
    payload: ScheduleStudyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_write),
):
    """
    Onaylanmış mevcut çalışmaların saatlerine DOKUNMADAN (Non-destructive)
    yeni çalışmanın adımlarını ve çakışmalarını (9 saat iş yükü, biyolojik kilitler, kaynak çakışmaları)
    tespit eder ve Conflict tablosuna kaydeder.
    """
    if not has_capability(current_user, "planning.prepare_schedule"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Taslak kaydetmek için Planlama / Takvim Hazırlama yetkisi ve planlama ekranı yazma yetkisi gerekir.",
        )
    if payload.auto_approve and not has_capability(current_user, "planning.auto_approve"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Otomatik onay yetkiniz bulunmamaktadır; çalışmayı taslak olarak kaydedebilirsiniz.",
        )

    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    linked_sample = _require_tracking_sample(db, payload.sample_id, payload.study_id, payload.study_code)
    if linked_sample.parent_sample_id and (payload.source_document_ids or payload.source_document_id is not None):
        raise HTTPException(422, "Ortak TIIS belgesi numunede kalır. Planlamayı ilgili test kaydından başlatın.")
    existing_study = db.query(Study).filter_by(study_code=linked_sample.study_code).first()

    is_sd_only_planner = (
        has_role(current_user, "STUDY_DIRECTOR")
        and not has_role(
            current_user,
            "SYSADMIN",
            "ADMIN",
            "GLP_LAB_MANAGER",
            "PLANNING_COORDINATOR",
            "TFM",
            "PLAN_PREPARER",
        )
    )
    if is_sd_only_planner:
        from app.services.sample_service import match_study_director, norm_key

        if existing_study is not None and existing_study.study_director_id and existing_study.study_director_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Çalışma Yöneticisi yalnızca kendisine atanmış çalışmalar için taslak plan oluşturabilir veya güncelleyebilir.",
            )
        if not (linked_sample.study_director_name or "").strip():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bu numuneye henüz Çalışma Yöneticisi atanmamıştır; önce GLP Laboratuvar Müdürü atama yapmalıdır.",
            )
        matched_sd = match_study_director(db, linked_sample.study_director_name, include_inactive=True)
        if (matched_sd is not None and matched_sd.id != current_user.id) or (
            matched_sd is None and norm_key(linked_sample.study_director_name) != norm_key(current_user.full_name)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bu numune başka bir Çalışma Yöneticisine atanmıştır; yalnızca atanan Çalışma Yöneticisi taslak plan hazırlayabilir.",
            )
        if payload.study_director_id is not None and payload.study_director_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Çalışma Yöneticisi başka bir Çalışma Yöneticisi adına planlama yapamaz veya atamayı değiştiremez.",
            )
        if payload.study_director_id is None:
            payload.study_director_id = current_user.id
    payload.template_code = _validate_sample_template_for_planning(
        db, linked_sample, existing_study,
        payload.template_code if "template_code" in payload.model_fields_set else None,
    )
    from app.services import lab_ops_workflow as _lab_ops

    _lab_ops.ensure_lab_ops_prerequisites_for_planning(db, linked_sample)
    if not payload.title:
        step12_title = _lab_ops.get_step12_study_title(linked_sample)
        if step12_title:
            payload.title = step12_title
    if payload.auto_approve:
        try:
            require_protocol_capability(
                payload.template_code,
                "operational_plan_approval",
                action_label="Operasyonel plan onayı",
                status_code=409,
            )
        except UnknownProtocolError as ue:
            raise HTTPException(status_code=422, detail=str(ue))
        except ProtocolReadinessError as pre:
            raise pre.to_http_exception() from pre
    if not payload.sponsor_name and (linked_sample.sponsor_name or linked_sample.billing_company):
        payload.sponsor_name = linked_sample.sponsor_name or linked_sample.billing_company
    if not payload.test_item_name and linked_sample.test_item_name:
        payload.test_item_name = linked_sample.test_item_name
    if not payload.test_item_batch and linked_sample.lot_no:
        payload.test_item_batch = linked_sample.lot_no
    if not payload.expiry_date and linked_sample.expiry_date:
        payload.expiry_date = linked_sample.expiry_date
    if not payload.manufacture_date and linked_sample.manufacture_date:
        payload.manufacture_date = linked_sample.manufacture_date
    if not payload.test_item_storage_condition and linked_sample.storage_condition:
        payload.test_item_storage_condition = linked_sample.storage_condition
    if payload.extraction_polar is None:
        payload.extraction_polar = linked_sample.extraction_polar
    if not payload.extraction_polar_solvent and linked_sample.extraction_polar_solvent:
        payload.extraction_polar_solvent = linked_sample.extraction_polar_solvent
    if payload.extraction_polar is None and payload.extraction_polar_solvent:
        payload.extraction_polar = True
    if payload.extraction_non_polar is None:
        payload.extraction_non_polar = linked_sample.extraction_non_polar
    if not payload.extraction_non_polar_solvent and linked_sample.extraction_non_polar_solvent:
        payload.extraction_non_polar_solvent = linked_sample.extraction_non_polar_solvent
    if payload.extraction_non_polar is None and payload.extraction_non_polar_solvent:
        payload.extraction_non_polar = True

    try:
        study = _resolve_or_create_draft_study(db, linked_sample, payload, current_user.id)
        result = schedule_new_study(
            db=db,
            study_id=study.id,
            acclimatization_start_date=payload.acclimatization_start_date,
            template_code=payload.template_code,
            extraction_start_offset_days=payload.extraction_start_offset_days,
            align_extraction_to_friday=payload.align_extraction_to_friday,
            apply_restrictions=False,
        )
    except PermissionError as pe:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(pe))
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(ve))

    from app.services.sample_service import sync_replan_report_dates

    assigned_sd = db.query(User).filter(User.id == study.study_director_id).first() if study.study_director_id else None
    linked_sample.template_code = study.template_code
    linked_sample.template_version = study.template_version
    if assigned_sd and linked_sample.study_director_name != assigned_sd.full_name:
        linked_sample.study_director_name = assigned_sd.full_name
    if study.acclimatization_start_date:
        linked_sample.planned_start = study.acclimatization_start_date
    if study.target_end_date:
        linked_sample.planned_end = study.target_end_date
        if resolve_protocol(study).schedule_mode != "DRAFT_PROVISIONAL":
            sync_replan_report_dates(db, linked_sample, study.target_end_date, study=study)
    if (linked_sample.stored_status or "").upper() in ("", "EXPECTED"):
        linked_sample.stored_status = "PLANNED"
    if study.status == StudyStatus.DRAFT and isinstance(study.dossier_metadata, dict):
        cur_review = study.dossier_metadata.get("schedule_review")
        if isinstance(cur_review, dict) and cur_review.get("status") == "REVISION_REQUESTED":
            updated_meta = dict(study.dossier_metadata)
            updated_review = dict(cur_review)
            updated_review.update({
                "status": "RESUBMITTED",
                "resubmitted_by": current_user.full_name,
                "resubmitted_by_id": current_user.id,
                "resubmitted_at": datetime.utcnow().isoformat(timespec="seconds"),
            })
            updated_meta["schedule_review"] = updated_review
            study.dossier_metadata = updated_meta
            result["schedule_review"] = updated_review
    db.commit()

    if payload.former_study_director_name:
        assigned_sd = db.query(User).filter(User.id == study.study_director_id).first()
        db.add(
            AuditLog(
                user_id=current_user.id,
                entity_name="Study",
                entity_id=study.id,
                action="SD_HANDOVER_ASSIGNMENT",
                old_values={"document_study_director": payload.former_study_director_name},
                new_values={
                    "assigned_study_director_id": study.study_director_id,
                    "assigned_study_director_name": assigned_sd.full_name if assigned_sd else None,
                },
                reason=(
                    f"Belgede yer alan eski Çalışma Direktörü '{payload.former_study_director_name}' yerine "
                    f"aktif Çalışma Direktörü '{assigned_sd.full_name if assigned_sd else study.study_director_id}' "
                    f"{current_user.username} onayıyla atandı."
                ),
            )
        )
        db.commit()

    src_ids = set(payload.source_document_ids or [])
    if payload.source_document_id is not None:
        src_ids.add(payload.source_document_id)
    if study.study_code:
        matched_code_docs = (
            db.query(Document)
            .filter(Document.primary_study_code == study.study_code)
            .all()
        )
        for md in matched_code_docs:
            src_ids.add(md.id)
    if src_ids and study.study_code:
        src_docs = db.query(Document).filter(Document.id.in_(src_ids)).all()
        dossier_keys = {
            d.dossier_key
            for d in src_docs
            if d.dossier_key and not str(d.dossier_key).startswith("RAW-")
        }
        if dossier_keys:
            sibling_docs = db.query(Document).filter(Document.dossier_key.in_(dossier_keys)).all()
            src_docs = list({d.id: d for d in (src_docs + sibling_docs)}.values())
        for d in src_docs:
            if not d.dossier_key or d.dossier_key == "DOSSIER-DEFAULT":
                d.dossier_key = study.study_code
                d.dossier_label = study.study_code
            if not d.primary_study_code:
                d.primary_study_code = study.study_code
        db.commit()

    if payload.source_document_id is not None:
        source = db.query(Document).filter(Document.id == payload.source_document_id).first()
        extracted = (source.extracted_data or {}) if source else {}
        db.add(AuditLog(
            user_id=current_user.id,
            entity_name="Study",
            entity_id=study.id,
            action="PLAN_FROM_AI_DOCUMENT",
            old_values={
                "ai_study_code": extracted.get("study_code"),
                "ai_requested_start_date": extracted.get("requested_start_date"),
            },
            new_values={
                "study_code": study.study_code,
                "acclimatization_start_date": payload.acclimatization_start_date.isoformat(),
                "source_document_id": payload.source_document_id,
                "source_sha256": source.sha256 if source else None,
            },
            reason=(f"{current_user.username}, AI tarafından '{source.original_filename if source else '?'}' "
                    f"belgesinden çıkarılan verileri doğrulayarak planlamayı başlattı."),
        ))
        db.commit()
        result["source_document_id"] = payload.source_document_id

    if payload.auto_approve and study.status == StudyStatus.DRAFT:
        unresolved_critical = (
            db.query(Conflict)
            .filter(
                Conflict.study_id == study.id,
                Conflict.is_resolved == False,  # noqa: E712
                Conflict.severity == ConflictSeverity.CRITICAL,
            )
            .count()
        )
        if unresolved_critical == 0:
            return api_approve_study_plan(study_id=study.id, db=db, current_user=current_user)

    result["display_study_code"] = study.display_study_code
    result["export_study_code"] = study.export_study_code
    return result


@router.post("/check-workload", summary="Personel Günlük 9 Saat (540 dk) İş Yükü Denetimi")
def api_check_personnel_workload(
    payload: CheckWorkloadRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_write),
):
    """
    Toplam 540 dakikayı (9 saati) aşarsa sistem CRITICAL PERSONNEL_OVERLAP üretir ve saati sessizce kaydırmaz.
    """
    conflict = check_personnel_workload(
        db=db,
        personnel_id=payload.personnel_id,
        target_date=payload.target_date,
        study_id=payload.study_id,
    )
    if conflict:
        return {
            "has_conflict": True,
            "conflict": {
                "id": conflict.id,
                "type": conflict.conflict_type.value,
                "severity": conflict.severity.value,
                "title": conflict.title,
                "description": conflict.description,
            },
        }
    return {
        "has_conflict": False,
        "message": "Personel iş yükü yasal ve GLP 9 saat (540 dk) sınırları içerisindedir.",
    }


def _collect_active_dates_and_weeks(db: Session) -> dict:
    """Veritabanındaki tüm iptal edilmemiş görevlerin düştüğü benzersiz tarih ve haftaları (Pazartesi) döner."""
    rows = (
        db.query(StudyStep.planned_start, StudyStep.planned_end)
        .join(StudyStep.study)
        .filter(
            StudyStep.status != StepStatus.CANCELLED,
            Study.status != StudyStatus.CANCELLED,
        )
        .order_by(StudyStep.planned_start.asc())
        .all()
    )
    active_dates_set = set()
    for ps, _pe in rows:
        if ps:
            active_dates_set.add(ps.date())
    sorted_dates = sorted(active_dates_set)
    active_dates = [d.isoformat() for d in sorted_dates]
    active_weeks = sorted({(d - timedelta(days=d.weekday())).isoformat() for d in sorted_dates})
    today = date.today()
    today_iso = today.isoformat()
    default_focus_date = today_iso if today_iso in active_dates else (active_dates[0] if active_dates else today_iso)
    focus_dt = date.fromisoformat(default_focus_date)
    default_focus_week = (focus_dt - timedelta(days=focus_dt.weekday())).isoformat()
    return {
        "active_dates": active_dates,
        "active_weeks": active_weeks,
        "default_focus_date": default_focus_date,
        "default_focus_week": default_focus_week,
    }


@router.get("/workload", summary="Tüm Personelin Günlük İş Yükü (Salt-Okunur)")
@router.get("/personnel-workload", summary="Tüm Personelin Günlük İş Yükü (Alias)", include_in_schema=False)
def api_get_daily_workload(
    target_date: date = Query(default_factory=date.today, description="YYYY-MM-DD"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    """Her personelin hedef gündeki toplam dakikasını ve görev olan aktif tarihleri döner. Conflict tablosuna yazmaz."""
    users = [
        u for u in db.query(User).filter(User.is_active == True).order_by(User.full_name).all()  # noqa: E712
        if is_eligible_lab_personnel(u)
    ]
    result = []
    for u in users:
        wl = calculate_personnel_workload(db, u.id, target_date)
        wl.update({
            "full_name": u.full_name,
            "email": u.email,
            "phone": u.phone,
            "role": u.role.value if hasattr(u.role, "value") else str(u.role),
            "roles": u.roles,
            "qualifications": u.qualifications or [],
        })
        result.append(wl)
    cal_meta = _collect_active_dates_and_weeks(db)
    return {
        "date": target_date.isoformat(),
        "limit_minutes": MAX_DAILY_WORKLOAD_MINUTES,
        "personnel": result,
        **cal_meta,
    }


@router.get("/workload-weekly", summary="Tüm Personelin Haftalık (Pazartesi–Pazar) İş Yükü Matrisi (FAZ 6.3)")
def api_get_weekly_workload(
    target_date: date = Query(default_factory=date.today, description="Haftanın herhangi bir günü (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    """Seçilen haftanın 7 günü (Pzt–Paz) boyunca tüm aktif personelin günlük dakikalarını ve görevlerini döner."""
    monday = target_date - timedelta(days=target_date.weekday())
    days = [monday + timedelta(days=i) for i in range(7)]
    users = [
        u for u in db.query(User).filter(User.is_active == True).order_by(User.full_name).all()  # noqa: E712
        if is_eligible_lab_personnel(u)
    ]
    personnel_matrix = []
    for u in users:
        daily = []
        for d in days:
            wl = calculate_personnel_workload(db, u.id, d)
            daily.append({
                "date": d.isoformat(),
                "total_minutes": wl["total_minutes"],
                "exceeds_limit": wl["exceeds_limit"],
                "task_count": len(wl["tasks"]),
                "tasks": wl["tasks"],
            })
        personnel_matrix.append({
            "personnel_id": u.id,
            "full_name": u.full_name,
            "role": u.role.value if hasattr(u.role, "value") else str(u.role),
            "roles": u.roles,
            "qualifications": u.qualifications or [],
            "email": u.email,
            "phone": u.phone,
            "weekly_total_minutes": sum(item["total_minutes"] for item in daily),
            "weekly_task_count": sum(item["task_count"] for item in daily),
            "any_day_exceeds": any(item["exceeds_limit"] for item in daily),
            "daily": daily,
        })
    cal_meta = _collect_active_dates_and_weeks(db)
    return {
        "week_start": days[0].isoformat(),
        "week_end": days[-1].isoformat(),
        "days": [d.isoformat() for d in days],
        "limit_minutes": MAX_DAILY_WORKLOAD_MINUTES,
        "personnel": personnel_matrix,
        **cal_meta,
    }


@router.get("/export-excel", summary="Günlük / Haftalık / Çalışma Bazlı Operasyon Planı Excel (Salt-Okunur)")
def api_export_operation_plan(
    target_date: date = Query(..., description="Tesis yerel günü; haftalık görünümde haftanın herhangi bir günü"),
    view: Literal["daily", "weekly", "study"] = Query(...),
    study_code: Optional[str] = Query(None, max_length=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    from app.services.audit_trail import record_audit_event
    from app.services.operation_plan_xlsx import export_operation_plan

    try:
        stream, filename = export_operation_plan(db, target_date, view, study_code)
    except OverflowError:
        raise HTTPException(status_code=422, detail="Seçilen tarih için dönem sınırı hesaplanamıyor.")
    record_audit_event(
        db,
        user=current_user,
        entity_name="OperationPlanExport",
        entity_id=0,
        action="EXPORT_OPERATION_PLAN_EXCEL",
        study_code=study_code or None,
        category="EXPORT",
        module="PLANNING",
        new_values={"filename": filename, "view": view, "target_date": target_date.isoformat()},
        reason=f"{current_user.full_name} ({current_user.username}): Operasyon planı Excel olarak indirildi ({filename}).",
    )
    db.commit()
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/calendar", summary="Kalıcı Master Operasyon Takvimi — Tüm Çalışmalar, Adımlar ve Çakışmalar (FAZ 6.3)")
def api_get_master_calendar(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    """
    Sistemde kayıtlı tüm aktif ve taslak çalışmaları (DRAFT, APPROVED, IN_PROGRESS),
    adımlarını, açık çakışmalarını (tek tık çözüm butonlarıyla birlikte) ve görev olan aktif tarih/haftaları döner.
    """
    if (getattr(current_user, "screen_permissions", {}) or {}).get("planning") == "NONE":
        raise HTTPException(403, "Takvim ekranına erişim yetkiniz yok.")
    studies = (
        db.query(Study)
        .options(selectinload(Study.study_director))
        .filter(Study.status != StudyStatus.CANCELLED)
        .order_by(Study.id.asc())
        .all()
    )
    steps = (
        db.query(StudyStep)
        .join(StudyStep.study)
        .options(selectinload(StudyStep.assignees), selectinload(StudyStep.study))
        .filter(
            StudyStep.status != StepStatus.CANCELLED,
            Study.status != StudyStatus.CANCELLED,
        )
        .order_by(StudyStep.planned_start.asc())
        .all()
    )
    study_details = get_all_studies_calendar_details(db, studies, steps)
    tracking_ids = dict(db.query(SampleRecord.study_code, SampleRecord.id).join(
        Study, Study.study_code == SampleRecord.study_code
    ).filter(Study.status != StudyStatus.CANCELLED).all())
    for detail in study_details:
        detail["tracking_sample_id"] = tracking_ids.get(detail["study_code"])

    conflict_step_ids = {
        sid
        for sd in study_details
        for c in sd["conflicts"]
        for sid in (c.get("step_ids") or ([c["step_id"]] if c.get("step_id") else []))
    }

    all_steps = []
    for st in steps:
        serialized = _serialize_step(st)
        serialized["equipment_id"] = st.equipment_id
        serialized["assignees"] = [
            {"id": u.id, "full_name": u.full_name, "role": u.role.value if hasattr(u.role, "value") else str(u.role)}
            for u in st.assignees
        ]
        serialized["has_conflict"] = st.id in conflict_step_ids
        all_steps.append(serialized)

    cal_meta = _collect_active_dates_and_weeks(db)
    return {
        "studies": study_details,
        "all_steps": all_steps,
        **cal_meta,
    }


@router.get("/studies/{study_id}/schedule", summary="Tekil Çalışmanın Kayıtlı Takvim ve Çakışma Detayı (FAZ 6.3)")
def api_get_study_schedule(
    study_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    study = db.query(Study).options(selectinload(Study.study_director)).filter(Study.id == study_id).first()
    if not study:
        raise HTTPException(status_code=404, detail="GLP çalışması bulunamadı.")
    return get_study_schedule_detail(db, study)


class ApproveBiologicalRevisionRequest(BaseModel):
    reason: Optional[str] = None
    justification: Optional[str] = None
    preview_token: Optional[str] = None
    expected_source_reference_time: Optional[str] = None
    expected_steps: Optional[List[dict]] = None


@router.get(
    "/studies/{study_id}/revision-preview",
    summary="SD Onaylı Biyolojik Plan Revizyonu Önizlemesi (Salt-Okunur)",
)
@router.get(
    "/studies/{study_id}/biological-revision-preview",
    summary="SD Onaylı Biyolojik Plan Revizyonu Önizlemesi (Alias)",
    include_in_schema=False,
)
def api_preview_biological_revision(
    study_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    try:
        return preview_biological_revision(db=db, study_id=study_id)
    except LookupError as le:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(le))


@router.post(
    "/studies/{study_id}/approve-revision",
    summary="SD Onaylı Biyolojik Plan Revizyonunu Onayla ve Resmî Takvime İşle",
)
@router.post(
    "/studies/{study_id}/biological-revision/approve",
    summary="SD Onaylı Biyolojik Plan Revizyonunu Onayla (Alias)",
    include_in_schema=False,
)
@router.post(
    "/studies/{study_id}/approve-biological-revision",
    summary="SD Onaylı Biyolojik Plan Revizyonunu Onayla (Alias 2)",
    include_in_schema=False,
)
def api_approve_biological_revision(
    study_id: int,
    payload: ApproveBiologicalRevisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    effective_reason = payload.reason if payload.reason is not None else payload.justification
    try:
        return approve_biological_revision(
            db=db,
            study_id=study_id,
            user=current_user,
            reason=effective_reason,
            preview_token=payload.preview_token,
            expected_source_reference_time=payload.expected_source_reference_time,
            expected_steps=payload.expected_steps,
        )
    except LookupError as le:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(le))
    except PermissionError as pe:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(pe))
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(ve))
    except RuntimeError as re:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(re))


class RequestScheduleRevisionRequest(BaseModel):
    reason: str


@router.post(
    "/studies/{study_id}/request-revision",
    summary="GLP Laboratuvar Müdürü Tarih / Plan Revizyon Talebi (Rev.02)",
)
def api_request_schedule_revision(
    study_id: int,
    payload: RequestScheduleRevisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_write),
):
    if not has_capability(current_user, "planning.lab_manager_approve"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Taslak çalışma planında revizyon isteme yetkisi yalnızca GLP Laboratuvar Müdürü ve Sistem Proje Yöneticisi rollerindedir.",
        )
    reason = (payload.reason or "").strip()
    if len(reason) < 3:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Revizyon gerekçesi en az 3 karakter olmalıdır.",
        )
    study = db.query(Study).options(selectinload(Study.study_director)).filter(Study.id == study_id).first()
    if not study:
        raise HTTPException(status_code=404, detail="GLP çalışması bulunamadı.")
    if study.status != StudyStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"'{study.study_code}' çalışması '{study.status.value}' durumundadır; yalnızca DRAFT planlar için revizyon istenebilir.",
        )

    now_iso = datetime.utcnow().isoformat(timespec="seconds")
    review_obj = {
        "status": "REVISION_REQUESTED",
        "reason": reason,
        "requested_by": current_user.full_name,
        "requested_by_id": current_user.id,
        "requested_at": now_iso,
    }
    meta = dict(study.dossier_metadata) if isinstance(study.dossier_metadata, dict) else {}
    old_review = meta.get("schedule_review")
    meta["schedule_review"] = review_obj
    study.dossier_metadata = meta

    from app.services.audit_trail import record_audit_event

    record_audit_event(
        db,
        user=current_user,
        entity_name="Study",
        entity_id=study.id,
        action="REQUEST_SCHEDULE_REVISION",
        study_code=study.study_code,
        category="WORKFLOW",
        module="PLANNING",
        old_values={"schedule_review": old_review} if old_review else None,
        new_values={"schedule_review": review_obj},
        reason=f"{current_user.full_name}: '{study.study_code}' taslak planı için revizyon istedi — {reason}",
    )
    db.commit()
    db.refresh(study)
    return get_study_schedule_detail(db, study)


@router.post("/studies/{study_id}/approve", summary="Taslak Çalışma Planını Onayla ve Aktif Çalışmalara Al (FAZ 6.3)")
def api_approve_study_plan(
    study_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_write),
):
    """
    DRAFT durumundaki bir çalışmanın çözülmemiş CRITICAL çakışması yoksa statüsünü APPROVED yapar,
    protocol_approved_at zaman damgasını işler ve GLP AuditLog kaydı oluşturur.
    """
    if not has_capability(current_user, "planning.lab_manager_approve"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Taslak çalışma planını onaylama yetkisi yalnızca GLP Laboratuvar Müdürü ve Sistem Proje Yöneticisi rollerindedir.",
        )
    study = db.query(Study).options(selectinload(Study.study_director)).filter(Study.id == study_id).first()
    if not study:
        raise HTTPException(status_code=404, detail="GLP çalışması bulunamadı.")
    if (getattr(current_user, "screen_permissions", {}) or {}).get("planning", "WRITE") != "WRITE":
        raise HTTPException(403, "Planlama ekranında onay yetkiniz bulunmuyor.")
    if study.status != StudyStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"'{study.study_code}' çalışması zaten '{study.status.value}' durumundadır; yalnızca DRAFT çalışmalar onaylanabilir.",
        )

    try:
        require_protocol_capability(
            study,
            "operational_plan_approval",
            action_label="Operasyonel çalışma planı onayı",
            status_code=409,
        )
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre

    linked_sample = _require_tracking_sample(db, study_code=study.study_code)
    _validate_sample_template_for_planning(db, linked_sample, study, study.template_code)

    step_count = (
        db.query(StudyStep)
        .filter(StudyStep.study_id == study.id, StudyStep.status != StepStatus.CANCELLED)
        .count()
    )
    if step_count == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{study.study_code}' çalışması için henüz takvim adımları oluşturulmamış. Önce planlama yapın.",
        )

    revalidate_study_conflicts(db, study, preserve_weekend_approvals=True)
    db.commit()

    template = get_template(study.template_code or DEFAULT_TEMPLATE_CODE, db=db)
    cap_info = _safe_capacity_report(db, study, template)
    if not cap_info.get("verified", False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"'{study.study_code}' çalışması için oda ve cihaz kapasitesi doğrulanamadı "
                f"({cap_info.get('error', 'kapasite servisi hatası')}). Kapasite doğrulanmadan çalışma onaylanamaz."
            ),
        )

    unresolved_critical = (
        db.query(Conflict)
        .filter(
            Conflict.study_id == study.id,
            Conflict.is_resolved == False,  # noqa: E712
            Conflict.severity == ConflictSeverity.CRITICAL,
        )
        .count()
    )
    if unresolved_critical > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"'{study.study_code}' çalışmasında {unresolved_critical} adet çözülmemiş KRİTİK (CRITICAL) "
                f"çakışma bulunmaktadır. GLP kuralları gereği kritik çakışmalar çözülmeden çalışma onaylanamaz."
            ),
        )

    approval_role = next(
        (role for role in user_role_codes(current_user) if role in {"GLP_LAB_MANAGER", "SYSADMIN", "ADMIN"}),
        current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role),
    )
    now = datetime.utcnow()
    open_warnings = (
        db.query(Conflict)
        .filter(
            Conflict.study_id == study.id,
            Conflict.is_resolved == False,  # noqa: E712
        )
        .all()
    )
    for wc in open_warnings:
        wc.is_resolved = True
        wc.resolved_by_id = current_user.id
        wc.resolved_at = now
        wc.resolution_notes = (
            f"Plan Onayı ({current_user.full_name}): Çalışma planı onaylanarak aktif çalışmalara (APPROVED) alındı."
        )

    study.status = StudyStatus.APPROVED
    study.protocol_approved_at = now
    meta = dict(study.dossier_metadata) if isinstance(study.dossier_metadata, dict) else {}
    prev_review = dict(meta.get("schedule_review")) if isinstance(meta.get("schedule_review"), dict) else {}
    prev_review.update({
        "status": "APPROVED",
        "approved_by": current_user.full_name,
        "approved_by_id": current_user.id,
        "approved_at": now.isoformat(timespec="seconds"),
    })
    meta["schedule_review"] = prev_review
    study.dossier_metadata = meta
    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="Study",
            entity_id=study.id,
            action="APPROVE_STUDY_PLAN",
            old_values={"status": "DRAFT"},
            new_values={
                "status": "APPROVED",
                "study_code": study.study_code,
                "protocol_approved_at": now.isoformat(),
            },
            reason=(
                f"{current_user.full_name} ({approval_role}) '{study.study_code}' taslak çalışma "
                f"planını onaylayarak aktif çalışmalara (APPROVED) aldı."
            ),
        )
    )
    db.commit()
    db.refresh(study)

    res = get_study_schedule_detail(db, study)
    res["approval_message"] = (
        f"'{study.study_code}' çalışma planı GLP denetim iziyle onaylandı (APPROVED) ve Aktif Çalışmalara alındı."
    )
    return res


class CalibrationStepUpdateItem(BaseModel):
    id: Optional[int] = None
    template_code: Optional[str] = None
    step_order: Optional[int] = None
    step_name: Optional[str] = None
    start_time: Optional[str] = None
    duration_minutes: Optional[int] = None
    tolerance_minutes: Optional[int] = None


class CalibrationUpdateRequest(BaseModel):
    reason: str
    step_id: Optional[int] = None
    template_code: Optional[str] = None
    step_order: Optional[int] = None
    step_name: Optional[str] = None
    start_time: Optional[str] = None
    duration_minutes: Optional[int] = None
    tolerance_minutes: Optional[int] = None
    steps: Optional[List[CalibrationStepUpdateItem]] = None
    equipment_code: Optional[str] = None
    polar_capacity: Optional[int] = None
    non_polar_capacity: Optional[int] = None


def _build_calibration_response(db: Session) -> dict:
    ensure_default_calibrations(db)
    seed_default_equipment(db)

    cal_rows = [
        r for r in (
            db.query(SystemCalibration)
            .order_by(SystemCalibration.template_code.asc(), SystemCalibration.step_order.asc())
            .all()
        )
        if resolve_protocol(r.template_code).capabilities.get("uses_system_calibration", False)
    ]
    eq_rows = db.query(Equipment).order_by(Equipment.id.asc()).all()
    audit_rows = (
        db.query(AuditLog)
        .filter(AuditLog.entity_name.in_(["SystemCalibration", "Equipment"]))
        .order_by(AuditLog.timestamp.desc(), AuditLog.id.desc())
        .limit(50)
        .all()
    )
    user_ids = {a.user_id for a in audit_rows if a.user_id is not None}
    users_by_id = (
        {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()}
        if user_ids
        else {}
    )

    tpl_titles = {k: f"{v.standard} — {v.title}" for k, v in TEMPLATES.items()}
    tpl_days = {(code, step.order): step.day for code, template in TEMPLATES.items() for step in template.steps}

    return {
        "steps": [
            {
                "id": r.id,
                "template_code": r.template_code,
                "template_label": tpl_titles.get(r.template_code, r.template_code),
                "step_order": r.step_order,
                "study_day": tpl_days.get((r.template_code, r.step_order), r.study_day),
                "step_name": r.step_name,
                "step_type": r.category,
                "category": r.category,
                "start_time": r.start_time,
                "duration_minutes": r.duration_minutes,
                "is_biological_fixed_time": r.is_biological_fixed_time,
                "tolerance_minutes": r.tolerance_minutes,
            }
            for r in cal_rows
        ],
        "equipment": [
            {
                "id": eq.id,
                "code": eq.code,
                "name": eq.name,
                "category": eq.category,
                "polar_capacity": eq.polar_capacity,
                "non_polar_capacity": eq.non_polar_capacity,
                "status": eq.status.value if eq.status else "AVAILABLE",
            }
            for eq in eq_rows
        ],
        "audit_logs": [
            {
                "id": a.id,
                "timestamp": a.timestamp.isoformat() if a.timestamp else None,
                "user_id": a.user_id,
                "editor": users_by_id[a.user_id].full_name if a.user_id in users_by_id else "Sistem Yetkilisi",
                "editor_role": users_by_id[a.user_id].role.value if a.user_id in users_by_id else "SYSADMIN",
                "entity_name": a.entity_name,
                "entity_id": a.entity_id,
                "action": a.action,
                "old_values": a.old_values,
                "new_values": a.new_values,
                "reason": a.reason,
            }
            for a in audit_rows
        ],
    }


@router.get("/calibration", summary="Sistem Kalibrasyonu — Görev Süreleri, Toleranslar ve Su Banyosu Kapasiteleri (FAZ 6.4)")
def api_get_calibration(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    return _build_calibration_response(db)


@router.put("/calibration", summary="Sistem Kalibrasyonunu Güncelle ve GLP AuditLog Kaydı Üret (FAZ 6.4)")
def api_update_calibration(
    payload: CalibrationUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_write),
):
    reason = (payload.reason or "").strip()
    if len(reason) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="GLP denetim izi gereği değişiklik gerekçesi (en az 3 karakter) zorunludur.",
        )

    ensure_default_calibrations(db)
    water_bath = seed_default_equipment(db)

    step_items: List[CalibrationStepUpdateItem] = list(payload.steps or [])
    if payload.step_id is not None or (payload.template_code and payload.step_order is not None):
        step_items.append(
            CalibrationStepUpdateItem(
                id=payload.step_id,
                template_code=payload.template_code,
                step_order=payload.step_order,
                step_name=payload.step_name,
                start_time=payload.start_time,
                duration_minutes=payload.duration_minutes,
                tolerance_minutes=payload.tolerance_minutes,
            )
        )

    for item in step_items:
        row = None
        if item.id is not None:
            row = db.query(SystemCalibration).filter(SystemCalibration.id == item.id).first()
        elif item.template_code and item.step_order is not None:
            row = (
                db.query(SystemCalibration)
                .filter(
                    SystemCalibration.template_code == item.template_code,
                    SystemCalibration.step_order == item.step_order,
                )
                .first()
            )
        if not row:
            raise HTTPException(status_code=404, detail="Güncellenecek kalibrasyon adımı bulunamadı.")
        try:
            require_protocol_capability(
                row.template_code,
                "uses_system_calibration",
                action_label="Sistem kalibrasyonu güncelleme",
                status_code=409,
            )
        except ProtocolReadinessError as pre:
            raise pre.to_http_exception() from pre

        old_vals = {
            "template_code": row.template_code,
            "step_order": row.step_order,
            "step_name": row.step_name,
            "start_time": row.start_time,
            "duration_minutes": row.duration_minutes,
            "tolerance_minutes": row.tolerance_minutes,
        }
        if item.step_name is not None and item.step_name.strip():
            row.step_name = item.step_name.strip()
        if item.start_time is not None and item.start_time.strip():
            row.start_time = item.start_time.strip()
        if item.duration_minutes is not None:
            if item.duration_minutes < 1 or item.duration_minutes > 1440:
                raise HTTPException(status_code=400, detail="Görev süresi 1–1440 dakika arasında olmalıdır.")
            row.duration_minutes = int(item.duration_minutes)
        if item.tolerance_minutes is not None:
            if item.tolerance_minutes < 0 or item.tolerance_minutes > 720:
                raise HTTPException(status_code=400, detail="Biyolojik tolerans 0–720 dakika arasında olmalıdır.")
            row.tolerance_minutes = int(item.tolerance_minutes)
        row.updated_at = datetime.utcnow()

        new_vals = {
            "template_code": row.template_code,
            "step_order": row.step_order,
            "step_name": row.step_name,
            "start_time": row.start_time,
            "duration_minutes": row.duration_minutes,
            "tolerance_minutes": row.tolerance_minutes,
        }
        if old_vals != new_vals:
            db.add(
                AuditLog(
                    user_id=current_user.id,
                    entity_name="SystemCalibration",
                    entity_id=row.id,
                    action="UPDATE_SYSTEM_CALIBRATION",
                    old_values=old_vals,
                    new_values=new_vals,
                    reason=reason,
                )
            )

    if payload.polar_capacity is not None or payload.non_polar_capacity is not None:
        eq_code = (payload.equipment_code or "EQ-WB-001").strip()
        eq = db.query(Equipment).filter(Equipment.code == eq_code).first() or water_bath
        old_eq = {
            "code": eq.code,
            "name": eq.name,
            "polar_capacity": eq.polar_capacity,
            "non_polar_capacity": eq.non_polar_capacity,
        }
        if payload.polar_capacity is not None:
            if payload.polar_capacity < 1 or payload.polar_capacity > 99:
                raise HTTPException(status_code=400, detail="Polar kapasite 1–99 arasında olmalıdır.")
            eq.polar_capacity = int(payload.polar_capacity)
        if payload.non_polar_capacity is not None:
            if payload.non_polar_capacity < 1 or payload.non_polar_capacity > 99:
                raise HTTPException(status_code=400, detail="Apolar kapasite 1–99 arasında olmalıdır.")
            eq.non_polar_capacity = int(payload.non_polar_capacity)
        new_eq = {
            "code": eq.code,
            "name": eq.name,
            "polar_capacity": eq.polar_capacity,
            "non_polar_capacity": eq.non_polar_capacity,
        }
        if old_eq != new_eq:
            db.add(
                AuditLog(
                    user_id=current_user.id,
                    entity_name="Equipment",
                    entity_id=eq.id,
                    action="UPDATE_EQUIPMENT_CAPACITY",
                    old_values=old_eq,
                    new_values=new_eq,
                    reason=reason,
                )
            )

    db.commit()
    return _build_calibration_response(db)


@router.get("/templates", summary="Tanımlı GLP Çalışma Şablonları")
def api_get_templates(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    """Planlama formunda gösterilecek protokoller (üretim + test/taslak) ve tüm katalog hazırlık durumu."""
    return {
        "default": DEFAULT_TEMPLATE_CODE,
        "templates": list_catalog_protocols(db=db, include_unready=False),
        "catalog_templates": list_catalog_protocols(db=db, include_unready=True),
    }


@router.get("/steps", summary="Zaman Aralığındaki Görevler / Biyolojik Kilometre Taşları")
def api_get_steps(
    start: Optional[datetime] = Query(None, description="Başlangıç (varsayılan: şimdi)"),
    days: int = Query(14, ge=1, le=180),
    study_id: Optional[int] = Query(None, description="Belirli bir çalışmanın adımlarını filtreler"),
    biological_only: bool = Query(False),
    include_all: bool = Query(False, description="True ise tarih filtresi uygulamadan tüm planlı adımları döner"),
    active_only: bool = Query(False, description="True ise tamamlanmış (COMPLETED) ve geçmiş (< 2026-11-03) adımları gizler"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = (
        db.query(StudyStep)
        .join(StudyStep.study)
        .options(selectinload(StudyStep.assignees), selectinload(StudyStep.study))
        .filter(
            StudyStep.status != StepStatus.CANCELLED,
            Study.status != StudyStatus.CANCELLED,
        )
    )
    if study_id is not None:
        q = q.filter(StudyStep.study_id == study_id)
    if active_only:
        q = q.filter(
            StudyStep.status != StepStatus.COMPLETED,
            Study.status.notin_([StudyStatus.COMPLETED, StudyStatus.REPORTING, StudyStatus.CANCELLED]),
            StudyStep.planned_start >= datetime.combine(REFERENCE_DATE, time.min),
        )
    elif not include_all:
        start = start or datetime.now()
        end = start + timedelta(days=days)
        q = q.filter(
            StudyStep.planned_end >= start,
            StudyStep.planned_start <= end,
        )
    if set(user_role_codes(current_user)) <= {"TECHNICIAN", "EXTRACTION_TECHNICIAN", "ANALYST", "TECH", "VET"}:
        q = q.join(StudyStep.assignees).filter(User.id == current_user.id)
    if biological_only:
        q = q.filter(StudyStep.is_biological_fixed_time == True)  # noqa: E712
    steps = q.order_by(StudyStep.planned_start).all()

    return [_serialize_step(s) for s in steps]


@router.get("/my-tasks", summary="Giriş Yapan Personelin Bugünkü ve Yaklaşan Görevleri (Teknisyen Ekranı)")
def api_get_my_tasks(
    target_date: date = Query(default_factory=date.today, description="YYYY-MM-DD"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Oturum açmış personelin (özellikle TECHNICIAN) seçilen tarihteki (varsayılan: bugün)
    görevlerini, 9 saat iş yükü durumunu ve kendisine atanmış tüm aktif çalışma adımlarını döner.
    """
    if (getattr(current_user, "screen_permissions", {}) or {}).get("my_tasks") == "NONE":
        raise HTTPException(403, "Bugünkü Görevlerim ekranına erişiminiz yok.")
    day_start = datetime.combine(target_date, time.min)
    day_end = datetime.combine(target_date, time.max)

    all_steps = (
        db.query(StudyStep)
        .join(StudyStep.assignees)
        .join(StudyStep.study)
        .options(selectinload(StudyStep.assignees), selectinload(StudyStep.study))
        .filter(
            User.id == current_user.id,
            StudyStep.status != StepStatus.CANCELLED,
            Study.status != StudyStatus.CANCELLED,
        )
        .order_by(StudyStep.planned_start)
        .all()
    )

    todays_steps = [
        s for s in all_steps
        if s.planned_start <= day_end and s.planned_end >= day_start
    ]

    workload = calculate_personnel_workload(db, current_user.id, target_date)

    from app.services.raw_data_verification import build_task_raw_data_summary

    raw_summaries = build_task_raw_data_summary(db, all_steps)

    def _enrich_step(step_obj: StudyStep) -> dict:
        item = _serialize_step(step_obj)
        item["raw_data_summary"] = raw_summaries.get(step_obj.id)
        return item

    enriched_today = [_enrich_step(s) for s in todays_steps]
    enriched_all = [_enrich_step(s) for s in all_steps]

    today_expected_manual: list[dict] = []
    overdue_manual: list[dict] = []
    for t_item in enriched_all:
        rds = t_item.get("raw_data_summary") or {}
        for sl in rds.get("slots") or []:
            slot_card = {
                **sl,
                "study_id": t_item["study_id"],
                "study_code": t_item["study_code"],
                "display_study_code": t_item.get("display_study_code"),
                "step_id": t_item["id"],
                "step_name": t_item["step_name"],
                "step_status": t_item["status"],
            }
            if sl.get("expected_date") == target_date.isoformat():
                today_expected_manual.append(slot_card)
            if sl.get("overdue"):
                overdue_manual.append(slot_card)

    return {
        "user": {
            "id": current_user.id,
            "full_name": current_user.full_name,
            "role": current_user.role.value,
            "max_daily_hours": current_user.max_daily_hours,
        },
        "target_date": target_date.isoformat(),
        "today_workload": workload,
        "todays_tasks": enriched_today,
        "all_assigned_tasks": enriched_all,
        "today_expected_manual_entries": today_expected_manual,
        "overdue_manual_entries": overdue_manual,
    }


@router.patch("/steps/{step_id}/status", summary="Görev Durumunu Güncelle (GLP Denetim Kayıtlı)")
def api_update_step_status(
    step_id: int,
    payload: UpdateStepStatusRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if set(user_role_codes(current_user)) <= {"QA", "EXECUTIVE"} or getattr(current_user, "is_read_only", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Kalite Güvence (QA) ve Üst Yönetim (EXECUTIVE) rolleri SADECE OKUMA yetkisine sahiptir; görev durumu güncelleyemez.",
        )

    step = (
        db.query(StudyStep)
        .options(selectinload(StudyStep.assignees), selectinload(StudyStep.study))
        .filter(StudyStep.id == step_id)
        .first()
    )
    if not step:
        raise HTTPException(status_code=404, detail="Görev adımı bulunamadı.")

    if has_role(current_user, UserRole.STUDY_DIRECTOR) and not has_role(current_user, "SYSADMIN", "ADMIN") and step.study and step.study.study_director_id != current_user.id and current_user.id not in step.assignee_ids:
        raise HTTPException(403, "Başka çalışmanın görevini güncelleyemezsiniz.")
    role_set = set(user_role_codes(current_user))
    non_step_roles = {"PLAN_PREPARER", "PLANNING_COORDINATOR", "EXECUTIVE", "SALES", "SALES_MANAGER", "SALES_SUPPORT", "GLPTOTLP", "GLP_LAB_MANAGER", "TRM_KABUL", "TRM_ACCEPTANCE"}
    if role_set <= non_step_roles:
        raise HTTPException(403, "Bu rol görev durumunu güncelleyemez.")
    # Strip non-operator operational roles (e.g. TRM_KABUL on dual-role Koray) when enforcing
    # bench-operator assignee isolation so dual-role EXTRACTION_TECHNICIAN cannot mutate others' steps.
    eff_operator_roles = role_set - (non_step_roles - {"EXECUTIVE"})
    if eff_operator_roles <= {"TECHNICIAN", "EXTRACTION_TECHNICIAN", "ANALYST", "TECH", "VET", "QA", "EXECUTIVE"} and current_user.id not in step.assignee_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Yalnızca kendinize atanmış görevlerin durumunu güncelleyebilirsiniz.",
        )

    if step.study is None or step.study.status not in (StudyStatus.APPROVED, StudyStatus.IN_PROGRESS):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Görev yürütmek veya gerçekleşme kaydetmek için çalışma planı onaylanmış "
                "(APPROVED) veya çalışma devam ediyor (IN_PROGRESS) olmalıdır. "
                "Mevcut çalışma durumunda görev değiştirilemez."
            ),
        )

    old_status = step.status.value
    utc_now = datetime.utcnow()
    local_now = _facility_now()
    fallback_date = step.planned_start.date()
    parsed_start = _parse_step_dt(payload.actual_start, fallback_date, field_name="actual_start")
    parsed_end = _parse_step_dt(payload.actual_end, fallback_date, field_name="actual_end")
    raw_ref = (
        payload.actual_reference_time
        if payload.actual_reference_time is not None
        else (payload.biological_reference_time if payload.biological_reference_time is not None else payload.reference_time)
    )
    parsed_ref = _parse_step_dt(raw_ref, fallback_date, field_name="actual_reference_time")

    target_status = payload.status if payload.status is not None else step.status

    if payload.status == StepStatus.PENDING and (
        parsed_start is not None or parsed_end is not None or parsed_ref is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="PENDING (Bekliyor) durumuna alınan bir görev için gerçekleşen başlangıç, bitiş veya referans saati girilemez.",
        )
    if target_status == StepStatus.PENDING and (parsed_start is not None or parsed_end is not None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="PENDING (Bekliyor) durumundaki bir görev için gerçekleşen başlangıç veya bitiş saati girilemez.",
        )
    if target_status == StepStatus.IN_PROGRESS and parsed_end is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="IN_PROGRESS (Devam Ediyor) durumundaki bir görev için gerçekleşen bitiş saati (actual_end) girilemez.",
        )

    skip_auto_start = bool(payload.preserve_missing_actuals or payload.actual_start_unknown)
    skip_auto_end = bool(payload.preserve_missing_actuals or payload.actual_end_unknown)

    if payload.status == StepStatus.PENDING:
        check_start = None
        check_end = None
        check_ref = None
    else:
        check_start = parsed_start if parsed_start is not None else step.actual_start
        check_end = parsed_end if parsed_end is not None else step.actual_end
        check_ref = parsed_ref if parsed_ref is not None else getattr(step, "actual_reference_time", None)

        if payload.status == StepStatus.IN_PROGRESS:
            if check_start is None and not skip_auto_start:
                check_start = local_now
        elif payload.status == StepStatus.COMPLETED:
            if step.status == StepStatus.PENDING and check_start is None and not skip_auto_start:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        "Henüz başlatılmamış (PENDING) bir görevi doğrudan tamamlamak için "
                        "gerçekleşen başlangıç saatini (actual_start) girin veya başlangıç saati "
                        "bilinmiyorsa eksik bilgi olarak koruma seçeneğini (preserve_missing_actuals=true) kullanın."
                    ),
                )
            if check_end is None and not skip_auto_end:
                check_end = local_now

    if check_start is not None and check_end is not None and check_end < check_start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Gerçekleşen bitiş saati ({check_end.isoformat()}), "
                f"gerçekleşen başlangıç saatinden ({check_start.isoformat()}) önce olamaz."
            ),
        )

    if check_ref is not None:
        if check_start is not None and check_end is not None and (check_ref < check_start or check_ref > check_end):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Gerçekleşen biyolojik referans/gözlem saati ({check_ref.isoformat()}), "
                    f"görevin gerçekleşen başlangıç ({check_start.isoformat()}) ve bitiş ({check_end.isoformat()}) "
                    f"aralığı içinde olmalıdır."
                ),
            )
        if check_start is not None and check_ref < check_start:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Gerçekleşen biyolojik referans/gözlem saati ({check_ref.isoformat()}), "
                    f"gerçekleşen başlangıç saatinden ({check_start.isoformat()}) önce olamaz. "
                    f"Geç gerçekleşme kaydı için lütfen gerçek başlangıç saatini (actual_start) girin "
                    f"veya saat bilinmiyorsa eksik bilgi olarak koruyun (preserve_missing_actuals=true)."
                ),
            )
        if check_end is not None and check_ref > check_end:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Gerçekleşen biyolojik referans/gözlem saati ({check_ref.isoformat()}), "
                    f"gerçekleşen bitiş saatinden ({check_end.isoformat()}) sonra olamaz."
                ),
            )

    if payload.status is not None:
        step.status = payload.status
    step.actual_start = check_start
    step.actual_end = check_end
    step.actual_reference_time = check_ref
    if payload.deviation_notes is not None:
        step.deviation_notes = payload.deviation_notes
    elif payload.notes and not step.deviation_notes:
        step.deviation_notes = payload.notes

    db.flush()
    if step.study is not None:
        revalidate_study_conflicts(db, step.study, preserve_weekend_approvals=True)
        if parsed_ref is not None:
            other_studies = (
                db.query(Study)
                .filter(Study.id != step.study.id, Study.status.in_(COMPARED_STUDY_STATUSES))
                .all()
            )
            for other_st in other_studies:
                revalidate_study_conflicts(db, other_st, preserve_weekend_approvals=True)

    db.add(AuditLog(
        user_id=current_user.id,
        entity_name="StudyStep",
        entity_id=step.id,
        action="UPDATE_STEP_STATUS",
        old_values={"status": old_status},
        new_values={
            "status": step.status.value,
            "actual_start": step.actual_start.isoformat() if step.actual_start else None,
            "actual_end": step.actual_end.isoformat() if step.actual_end else None,
            "actual_reference_time": step.actual_reference_time.isoformat() if step.actual_reference_time else None,
        },
        reason=payload.notes or payload.deviation_notes or f"{current_user.full_name} görev durumunu {old_status} -> {step.status.value} olarak güncelledi.",
    ))
    db.commit()
    db.refresh(step)
    study_steps = (
        db.query(StudyStep)
        .options(selectinload(StudyStep.assignees), selectinload(StudyStep.study))
        .filter(StudyStep.study_id == step.study_id, StudyStep.status != StepStatus.CANCELLED)
        .order_by(StudyStep.step_order.asc())
        .all()
    )
    open_conflicts = (
        db.query(Conflict)
        .filter(Conflict.study_id == step.study_id, Conflict.is_resolved == False)  # noqa: E712
        .order_by(Conflict.id.asc())
        .all()
    )
    serialized = _serialize_step(step, study_steps=study_steps)
    serialized["conflicts"] = [
        {
            "id": c.id,
            "conflict_type": c.conflict_type.value,
            "severity": c.severity.value,
            "title": c.title,
            "description": c.description,
            "is_resolved": c.is_resolved,
        }
        for c in open_conflicts
    ]
    return serialized


@router.get("/summary", summary="Yönetici Dashboard Özeti")
def api_get_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    today = facility_today()
    day_start = datetime.combine(today, time.min)
    day_end = datetime.combine(today, time.max)

    active_studies = db.query(Study).filter(
        Study.status.in_([StudyStatus.APPROVED, StudyStatus.IN_PROGRESS])
    ).count()
    draft_studies = db.query(Study).filter(Study.status == StudyStatus.DRAFT).count()
    open_conflict_rows = db.query(Conflict).filter(Conflict.is_resolved == False).all()  # noqa: E712
    enriched_open = enrich_conflicts_with_category(db, open_conflict_rows, include_resolutions=False)
    confirmed_conflicts = sum(1 for item in enriched_open if item["conflict_category"] == "CONFIRMED_CONFLICT")
    missing_info_conflicts = sum(1 for item in enriched_open if item["conflict_category"] == "MISSING_INFO")
    critical_conflicts = sum(1 for c in open_conflict_rows if c.severity == ConflictSeverity.CRITICAL)
    open_conflicts = len(open_conflict_rows)
    todays_tasks = (
        db.query(StudyStep)
        .join(StudyStep.study)
        .filter(
            StudyStep.status != StepStatus.CANCELLED,
            StudyStep.status != StepStatus.COMPLETED,
            Study.status.notin_([StudyStatus.COMPLETED, StudyStatus.REPORTING, StudyStatus.CANCELLED]),
            StudyStep.planned_start <= day_end,
            StudyStep.planned_end >= day_start,
        )
        .count()
    )


    samples_by_code = {
        (sr.study_code or "").strip().upper(): sr
        for sr in db.query(SampleRecord).all()
    }
    all_non_cancelled_steps = (
        db.query(StudyStep)
        .join(StudyStep.study)
        .options(selectinload(StudyStep.study))
        .filter(
            StudyStep.status != StepStatus.CANCELLED,
            Study.status != StudyStatus.CANCELLED,
        )
        .all()
    )
    total_planned_tasks = len(all_non_cancelled_steps)
    verified_completed_tasks = 0
    historical_completed_tasks = 0
    historical_excluded_tasks = 0
    active_pending_tasks = 0
    for st_step in all_non_cancelled_steps:
        st_parent = st_step.study
        sr_row = samples_by_code.get((st_parent.study_code or "").strip().upper()) if st_parent else None
        if st_step.status == StepStatus.COMPLETED:
            has_verified_actual = (
                st_step.actual_start is not None
                or st_step.actual_end is not None
                or getattr(st_step, "actual_reference_time", None) is not None
            )
            is_hist_marker = "[HISTORICAL_IMPORT_COMPLETED]" in (st_step.deviation_notes or "")
            if has_verified_actual and not is_hist_marker:
                verified_completed_tasks += 1
            else:
                historical_completed_tasks += 1
        else:
            if st_parent and st_parent.status not in (StudyStatus.COMPLETED, StudyStatus.REPORTING, StudyStatus.CANCELLED):
                if is_historical_unverified_step(st_step, st_parent, sr_row, REFERENCE_DATE):
                    historical_excluded_tasks += 1
                else:
                    active_pending_tasks += 1

    completed_tasks = verified_completed_tasks

    from app.services.sample_service import summarize_sample_report_metrics

    report_metrics = summarize_sample_report_metrics(db, today=today)

    return {
        "date": today.isoformat(),
        "active_studies": active_studies,
        "draft_studies": draft_studies,
        "ongoing_studies": report_metrics["ongoing_studies"],
        "reporting_studies": report_metrics["reporting_studies"],
        "ongoing_in_experiment": report_metrics["ongoing_in_experiment"],
        "ongoing_in_reporting": report_metrics["ongoing_in_reporting"],
        "ongoing_in_customer_review": report_metrics["ongoing_in_customer_review"],
        "ongoing_overdue_draft": report_metrics["ongoing_overdue_draft"],
        "overdue_samples": report_metrics["overdue_samples"],
        "critical_conflicts": critical_conflicts,
        "confirmed_conflicts": confirmed_conflicts,
        "missing_info_conflicts": missing_info_conflicts,
        "open_conflicts": open_conflicts,
        "todays_tasks": todays_tasks,
        "total_planned_tasks": total_planned_tasks,
        "active_pending_tasks": active_pending_tasks,
        "completed_tasks": completed_tasks,
        "historical_completed_tasks": historical_completed_tasks,
        "historical_excluded_tasks": historical_excluded_tasks,
    }


@router.get("/conflicts", response_model=List[ConflictOut], summary="Kayıtlı Çakışmaları Listele")
def api_get_conflicts(
    study_id: Optional[int] = Query(None),
    unresolved_only: bool = Query(True),
    category: Optional[str] = Query(None, description="CONFIRMED_CONFLICT veya MISSING_INFO"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    query = db.query(Conflict)
    if study_id is not None:
        query = query.filter(Conflict.study_id == study_id)
    if unresolved_only:
        query = query.filter(Conflict.is_resolved == False)  # noqa: E712
    rows = query.order_by(Conflict.detected_at.desc()).all()
    enriched = enrich_conflicts_with_category(db, rows, include_resolutions=unresolved_only)
    if category:
        cat_norm = category.strip().upper()
        enriched = [item for item in enriched if item.get("conflict_category") == cat_norm]
    return enriched


@router.post("/recompute-conflicts", summary="Tüm Çalışma Çakışmalarını Yeniden Hesapla (FAZ 9.2)")
def api_recompute_all_conflicts(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_write),
):
    if not has_capability(current_user, "conflicts.resolve"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Çakışma yeniden hesaplama yetkiniz bulunmamaktadır.",
        )
    return recompute_all_conflicts(db=db, user=current_user)


@router.post("/conflicts/{conflict_id}/resolve", summary="Çakışmayı Çözüldü Olarak İşaretle (GLP Gerekçeli)")
def api_resolve_conflict(
    conflict_id: int,
    payload: ResolveConflictRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_write),
):
    if not has_capability(current_user, "conflicts.resolve"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Çakışma çözme yetkiniz bulunmamaktadır.",
        )
    conflict = db.query(Conflict).filter(Conflict.id == conflict_id).first()
    if not conflict:
        raise HTTPException(status_code=404, detail="Çakışma kaydı bulunamadı.")
    if not payload.resolution_notes.strip():
        raise HTTPException(status_code=400, detail="GLP gereği çözüm gerekçesi zorunludur.")

    resolved_by_id = payload.resolved_by_id or current_user.id
    conflict.is_resolved = True
    conflict.resolved_by_id = resolved_by_id
    conflict.resolved_at = datetime.utcnow()
    conflict.resolution_notes = payload.resolution_notes

    db.add(AuditLog(
        user_id=resolved_by_id,
        entity_name="Conflict",
        entity_id=conflict_id,
        action="RESOLVE_CONFLICT",
        reason=payload.resolution_notes,
    ))
    db.commit()
    return {"status": "success", "message": "Çakışma GLP denetim kaydıyla çözüldü.", "conflict_id": conflict_id}


@router.post(
    "/conflicts/{conflict_id}/apply-resolution",
    summary="Çakışma / Uyarı için Tek Tık Çözüm Aksiyonunu Uygula (FAZ 6.2)",
)
def api_apply_conflict_resolution(
    conflict_id: int,
    payload: ApplyResolutionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_write),
):
    if not has_capability(current_user, "conflicts.resolve"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Çakışma çözme yetkiniz bulunmamaktadır.",
        )
    try:
        return apply_conflict_resolution(
            db=db,
            conflict_id=conflict_id,
            action=payload.action,
            user=current_user,
            target_user_id=payload.target_user_id,
        )
    except PermissionError as pe:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(pe))
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve))
