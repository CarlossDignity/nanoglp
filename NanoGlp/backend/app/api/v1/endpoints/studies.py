import re
from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.audit_log import AuditLog
from app.models.conflict import Conflict
from app.models.cytotoxicity import CytotoxicityPlateRecord, CytotoxicityPlateVersion, CytotoxicityReferenceFormRecord
from app.models.document import Document
from app.models.raw_data_verification import (
    RawDraftApproval,
    RawFieldVerification,
    RawManualEntry,
    RawManualEntryVersion,
    RawReportApproval,
    RawScanBatch,
    RawScanFieldReading,
    RawScanPage,
    RawSharedSourceLink,
)
from app.models.sample import SampleRecord
from app.models.notifications import RawDataComplianceAlert
from app.models.study import Study, StudyStatus
from app.models.study_approval import StudyApprovalStep
from app.models.study_step import StudyStep
from app.models.user import User, UserRole, has_role
from app.schemas.study import StudyOut, StudyCreate
from app.services.protocol_registry import (
    ProtocolReadinessError,
    UnknownProtocolError,
    build_study_plan_for_study,
    require_protocol_capability,
    resolve_protocol,
)
from app.utils.security import has_capability, require_management_read, require_management_write, require_yigit_kadir
from app.services import permission_redaction as redaction

router = APIRouter(prefix="/studies", tags=["GLP Çalışmaları (Studies)"])


@router.get("", response_model=List[StudyOut])
@router.get("/", response_model=List[StudyOut], include_in_schema=False)
def get_all_studies(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    return [redaction.redact_study_out(StudyOut.model_validate(s), current_user) for s in db.query(Study).all()]


@router.post("", response_model=StudyOut, status_code=status.HTTP_201_CREATED)
@router.post("/", response_model=StudyOut, status_code=status.HTTP_201_CREATED, include_in_schema=False)
def create_study(
    study_in: StudyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_write),
):
    if not has_capability(current_user, "studies.manage_direct"):
        raise HTTPException(403, "Doğrudan çalışma açma yetkiniz bulunmamaktadır; taslak planı Numune & Çalışma Takip üzerinden oluşturabilirsiniz.")
    from app.services.sample_requested_tests import children_for
    from app.services import sales_ops_workflow as _sales_ops

    sample = db.query(SampleRecord).filter_by(study_code=study_in.study_code.strip().upper()).first()
    if sample is None:
        raise HTTPException(409, "Önce Numune ve Çalışma Takip üzerinden talep açın.")
    cancel_err = _sales_ops.is_sample_cancelled_for_planning(db, sample)
    if cancel_err:
        raise HTTPException(409, cancel_err)
    if sample.needs_official_code or sample.parent_sample_id or children_for(db, sample):
        raise HTTPException(409, "Taslak planı Numune Takip üzerinden ilgili test için hazırlayın.")
    existing = db.query(Study).filter(Study.study_code == study_in.study_code).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{study_in.study_code}' kodlu GLP çalışması zaten mevcut.",
        )

    if study_in.study_director_id is not None:
        sd_user = db.query(User).filter(User.id == study_in.study_director_id).first()
        if sd_user is None or not sd_user.is_active or has_role(sd_user, UserRole.TFM) or not has_role(sd_user, UserRole.STUDY_DIRECTOR):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Çalışma Yöneticisi ataması için aktif ve Çalışma Yöneticisi rolü olan bir kullanıcı seçin.",
            )

    payload_data = study_in.model_dump()
    raw_tpl = payload_data.get("template_code")
    raw_ver = payload_data.get("template_version")
    try:
        proto = resolve_protocol(raw_tpl, template_version=raw_ver)
    except UnknownProtocolError as ue:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(ue))
    payload_data["template_code"] = proto.template_code
    payload_data["template_version"] = proto.template_version
    if not payload_data.get("guideline"):
        payload_data["guideline"] = proto.standard
    if not payload_data.get("test_type"):
        payload_data["test_type"] = proto.title

    study = Study(**payload_data)
    study.dossier_metadata = {**(study.dossier_metadata or {}), "raw_data_mode": "DUAL_ENTRY"}
    db.add(study)
    db.commit()
    db.refresh(study)
    return redaction.redact_study_out(StudyOut.model_validate(study), current_user)


@router.get("/{study_id}", response_model=StudyOut)
def get_study_by_id(
    study_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    study = db.query(Study).filter(Study.id == study_id).first()
    if not study:
        raise HTTPException(status_code=404, detail="GLP Çalışması bulunamadı.")
    return redaction.redact_study_out(StudyOut.model_validate(study), current_user)


@router.get(
    "/{study_id}/export-study-plan",
    summary="Resmi GLP Study Plan Taslağı (.docx) Word Belgesi Üret ve İndir (FAZ 6.2)",
)
def export_study_plan_docx(
    study_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_read),
):
    if not has_capability(current_user, "studies.report_export", require_screen=False):
        raise HTTPException(status_code=403, detail="Çalışma planı / rapor Word belgesi indirme yetkiniz bulunmamaktadır.")
    study = db.query(Study).filter(Study.id == study_id).first()
    if not study:
        raise HTTPException(status_code=404, detail="GLP Çalışması bulunamadı.")

    try:
        docx_bytes = build_study_plan_for_study(db, study)
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre
    except UnknownProtocolError as ue:
        raise HTTPException(status_code=422, detail=str(ue)) from ue
    except ValueError as ve:
        raise HTTPException(status_code=409, detail=str(ve)) from ve
    safe_code = re.sub(r"[^A-Za-z0-9_.-]+", "_", study.export_study_code or f"Study_{study.id}")
    filename = f"GLP_Study_Plan_Draft_{safe_code}.docx"

    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="Study",
            entity_id=study.id,
            action="EXPORT_STUDY_PLAN_DOCX",
            new_values={"study_code": study.study_code, "filename": filename},
            reason=f"{current_user.username} '{study.study_code}' için GLP Study Plan Taslağı (.docx) belgesini üretti.",
        )
    )
    db.commit()

    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def purge_study_cascade(db: Session, study: Study, *, delete_linked_sample: bool = False) -> dict:
    """Bir GLP çalışmasını tüm bağlı adımlar, çakışmalar, ham veriler, taramalar ve belgeleriyle temizler."""
    sid = study.id
    scode = study.study_code

    db.query(StudyApprovalStep).filter(StudyApprovalStep.study_id == sid).delete(synchronize_session=False)
    db.query(CytotoxicityReferenceFormRecord).filter(CytotoxicityReferenceFormRecord.study_id == sid).delete(synchronize_session=False)
    plate_ids = [p[0] for p in db.query(CytotoxicityPlateRecord.id).filter(CytotoxicityPlateRecord.study_id == sid).all()]
    if plate_ids:
        db.query(CytotoxicityPlateVersion).filter(CytotoxicityPlateVersion.plate_record_id.in_(plate_ids)).delete(synchronize_session=False)
        db.query(CytotoxicityPlateRecord).filter(CytotoxicityPlateRecord.id.in_(plate_ids)).delete(synchronize_session=False)

    db.query(RawReportApproval).filter(RawReportApproval.study_id == sid).delete(synchronize_session=False)
    db.query(RawDraftApproval).filter(RawDraftApproval.study_id == sid).delete(synchronize_session=False)
    db.query(RawDataComplianceAlert).filter(RawDataComplianceAlert.study_id == sid).delete(synchronize_session=False)
    db.query(RawSharedSourceLink).filter(
        or_(RawSharedSourceLink.study_id == sid, RawSharedSourceLink.source_study_id == sid)
    ).delete(synchronize_session=False)
    db.query(RawFieldVerification).filter(RawFieldVerification.study_id == sid).delete(synchronize_session=False)

    batch_ids = [b[0] for b in db.query(RawScanBatch.id).filter(RawScanBatch.study_id == sid).all()]
    if batch_ids:
        db.query(RawScanFieldReading).filter(RawScanFieldReading.batch_id.in_(batch_ids)).delete(synchronize_session=False)
        db.query(RawScanPage).filter(RawScanPage.batch_id.in_(batch_ids)).delete(synchronize_session=False)
        db.query(RawScanBatch).filter(RawScanBatch.id.in_(batch_ids)).delete(synchronize_session=False)

    entry_ids = [e[0] for e in db.query(RawManualEntry.id).filter(RawManualEntry.study_id == sid).all()]
    if entry_ids:
        db.query(RawManualEntryVersion).filter(RawManualEntryVersion.entry_id.in_(entry_ids)).delete(synchronize_session=False)
        db.query(RawManualEntry).filter(RawManualEntry.id.in_(entry_ids)).delete(synchronize_session=False)

    db.query(Conflict).filter(
        or_(Conflict.study_id == sid, Conflict.related_study_id == sid)
    ).delete(synchronize_session=False)

    for st in db.query(StudyStep).filter(StudyStep.study_id == sid).all():
        st.assignees = []
        db.delete(st)

    db.query(Document).filter(
        or_(
            Document.dossier_key == scode,
            Document.dossier_key.like(f"%:{sid}"),
            Document.primary_study_code == scode,
        )
    ).delete(synchronize_session=False)

    deleted_sample = False
    if delete_linked_sample and scode:
        cnt = db.query(SampleRecord).filter(SampleRecord.study_code == scode).delete(synchronize_session=False)
        deleted_sample = cnt > 0

    db.delete(study)
    return {"study_id": sid, "study_code": scode, "deleted_linked_sample": deleted_sample}


@router.post(
    "/reset-all-data",
    summary="Tüm Operasyonel Çalışma, Numune, Plan, Ham Veri ve Belge Kayıtlarını Sıfırla (Sadece Yiğit Kadir)",
)
def reset_all_operational_data(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_yigit_kadir),
):
    """Test başlangıcı için tüm çalışma, numune, adım, çakışma, ham veri ve belgeleri siler;
    kullanıcıları, rolleri, cihazları, odaları ve kalibrasyonları KORUR."""
    studies_count = db.query(Study).count()
    samples_count = db.query(SampleRecord).count()
    docs_count = db.query(Document).count()

    db.query(StudyApprovalStep).delete(synchronize_session=False)
    db.query(CytotoxicityReferenceFormRecord).delete(synchronize_session=False)
    db.query(CytotoxicityPlateVersion).delete(synchronize_session=False)
    db.query(CytotoxicityPlateRecord).delete(synchronize_session=False)
    db.query(RawReportApproval).delete(synchronize_session=False)
    db.query(RawDraftApproval).delete(synchronize_session=False)
    db.query(RawDataComplianceAlert).delete(synchronize_session=False)
    db.query(RawSharedSourceLink).delete(synchronize_session=False)
    db.query(RawFieldVerification).delete(synchronize_session=False)
    db.query(RawScanFieldReading).delete(synchronize_session=False)
    db.query(RawScanPage).delete(synchronize_session=False)
    db.query(RawScanBatch).delete(synchronize_session=False)
    db.query(RawManualEntryVersion).delete(synchronize_session=False)
    db.query(RawManualEntry).delete(synchronize_session=False)
    db.query(Conflict).delete(synchronize_session=False)

    for st in db.query(StudyStep).all():
        st.assignees = []
        db.delete(st)
    db.flush()

    from app.models.quote import Quote
    from app.models.sample import (
        AcuteStudyForm,
        SampleFM092,
        SampleFM092Digital,
        SampleShipment,
        SensitizationStudyForm,
    )

    db.query(Study).delete(synchronize_session=False)
    for aux_model in (SampleShipment, AcuteStudyForm, SensitizationStudyForm, SampleFM092, SampleFM092Digital):
        db.query(aux_model).delete(synchronize_session=False)
    db.query(SampleRecord).delete(synchronize_session=False)
    db.query(Quote).delete(synchronize_session=False)
    db.query(Document).delete(synchronize_session=False)

    db.add(
        AuditLog(
            user_id=current_user.id,
            user_email=current_user.email,
            entity_name="System",
            entity_id=0,
            action="RESET_ALL_OPERATIONAL_DATA",
            old_values={
                "studies_deleted": studies_count,
                "samples_deleted": samples_count,
                "documents_deleted": docs_count,
            },
            reason=f"{current_user.username}: Tüm operasyonel çalışma, numune, ham veri ve belge kayıtları test amaçlı sıfırlandı.",
        )
    )
    db.commit()
    return {
        "status": "success",
        "studies_deleted": studies_count,
        "samples_deleted": samples_count,
        "documents_deleted": docs_count,
    }


@router.delete(
    "/{study_id}",
    summary="GLP Çalışmasını ve Bağlı Tüm Verilerini Sil (Sadece Yiğit Kadir)",
)
def delete_study_by_id(
    study_id: int,
    delete_linked_sample: bool = Query(True, description="True ise aynı çalışma kodundaki Numune Takip kaydını da siler"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_yigit_kadir),
):
    study = db.query(Study).filter(Study.id == study_id).first()
    if not study:
        raise HTTPException(status_code=404, detail="GLP Çalışması bulunamadı.")
    from app.services.sample_requested_tests import children_for

    sample = db.query(SampleRecord).filter_by(study_code=study.study_code).first()
    if sample is not None and (sample.parent_sample_id or children_for(db, sample)):
        raise HTTPException(409, "Birden fazla test içeren çalışmalar tekil kayıt silme işlemiyle silinemez.")

    summary = purge_study_cascade(db, study, delete_linked_sample=delete_linked_sample)
    db.add(
        AuditLog(
            user_id=current_user.id,
            user_email=current_user.email,
            entity_name="Study",
            entity_id=study_id,
            action="DELETE_STUDY_ADMIN",
            old_values=summary,
            reason=f"{current_user.username}: '{summary['study_code']}' GLP çalışması ve bağlı tüm kayıtları silindi.",
        )
    )
    db.commit()
    return {"status": "success", **summary}


@router.post(
    "/{study_id}/complete",
    summary="GLP Çalışmasını Sonlandır / Bitir (Eksik Ham Veri veya Tarama Varsa Engellenir)",
)
def complete_study(
    study_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_management_write),
):
    from app.services import raw_data_verification as raw_svc

    study = db.query(Study).filter(Study.id == study_id).first()
    if not study:
        raise HTTPException(status_code=404, detail="GLP Çalışması bulunamadı.")

    try:
        raw_svc.authorize_study_access(db, study, current_user, action="REPORT_RELEASE")
    except raw_svc.VerificationServiceError as exc:
        raise HTTPException(exc.status_code, exc.detail_payload or exc.message) from exc

    try:
        require_protocol_capability(
            study,
            "final_report_release",
            action_label="Çalışmayı sonlandırma",
            status_code=409,
        )
    except ProtocolReadinessError as pre:
        raise pre.to_http_exception() from pre

    from app.models.sample import SampleShipment
    from app.services import sales_ops_workflow as _sales_ops
    from app.utils.facility_time import facility_today
    import copy

    linked_sample = db.query(SampleRecord).filter(SampleRecord.study_code == study.study_code).first()
    if linked_sample is None and getattr(study, "official_study_code", None):
        linked_sample = (
            db.query(SampleRecord)
            .filter(SampleRecord.official_study_code == study.official_study_code)
            .first()
        )
    root_shipment = (
        db.get(SampleShipment, linked_sample.parent_sample_id or linked_sample.id)
        if linked_sample is not None
        else None
    )
    rev02_enforced = linked_sample is not None and _sales_ops.is_rev02_enforced(linked_sample, root_shipment)

    if study.status == StudyStatus.COMPLETED:
        return {"status": "COMPLETED", "study_id": study.id, "study_code": study.study_code}
    if rev02_enforced and study.status == StudyStatus.REPORTING:
        return {"status": StudyStatus.REPORTING.value, "study_id": study.id, "study_code": study.study_code}

    try:
        raw_svc.enforce_raw_data_and_scan_complete(db, study, action_label="Çalışmayı sonlandırma")
    except raw_svc.VerificationServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail_payload or exc.message) from exc

    old_status = study.status.value if hasattr(study.status, "value") else str(study.status)
    completed_on = facility_today()
    target_status = StudyStatus.REPORTING if rev02_enforced else StudyStatus.COMPLETED
    study.status = target_status
    sample_sync_info = None
    if linked_sample is not None and not _sales_ops.is_sample_cancelled_for_planning(db, linked_sample):
        prev_end = linked_sample.experiment_end_date.isoformat() if linked_sample.experiment_end_date else None
        linked_sample.experiment_end_date = completed_on
        if rev02_enforced and (linked_sample.stored_status or "").upper() not in ("COMPLETED", "CANCELLED"):
            linked_sample.stored_status = "ONGOING"
        if linked_sample.parent_sample_id is None:
            ship_row = db.get(SampleShipment, linked_sample.id)
            if ship_row is not None and isinstance(ship_row.data, dict) and isinstance(ship_row.data.get("rev01"), dict):
                sdata = copy.deepcopy(ship_row.data)
                s05 = sdata["rev01"].setdefault("steps", {}).setdefault("05", {})
                s05["actual_completed_date"] = completed_on.isoformat()
                s05["actual_completed_by"] = current_user.full_name
                ship_row.data = sdata
        sample_sync_info = {"sample_id": linked_sample.id, "prev_experiment_end_date": prev_end, "experiment_end_date": completed_on.isoformat()}
    db.add(
        AuditLog(
            user_id=current_user.id,
            user_email=current_user.email,
            entity_name="Study",
            entity_id=study.id,
            action="COMPLETE_STUDY",
            old_values={"status": old_status, **(({"sample": sample_sync_info}) if sample_sync_info else {})},
            new_values={"status": target_status.value, "completed_date": completed_on.isoformat()},
            reason=(
                f"{current_user.full_name}: '{study.study_code}' çalışması ham veri ve taramalar tamamlanarak "
                f"{'Rapor Aşamasına (REPORTING) alındı' if target_status == StudyStatus.REPORTING else 'sonlandırıldı'} ({completed_on.isoformat()})."
            ),
        )
    )
    db.commit()
    return {
        "status": target_status.value,
        "study_id": study.id,
        "study_code": study.study_code,
        "completed_date": completed_on.isoformat(),
    }
