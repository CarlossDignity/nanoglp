"""NanoGLP Faz 1 Kapanış — Çok formlu manuel ham veri girişi, sayfa bazlı biriken PDF taramaları,
ortak tesis kayıtları, bağımsız ikinci kişi doğrulama, müşteri taslak onayı ve nihai rapor serbest bırakma modelleri."""

from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


class RawManualEntry(Base):
    """Göreve ve form/sayfa/satır/alan anahtarına bağlı manuel ham veri aktarım kaydı (rapor kaynağı)."""

    __tablename__ = "raw_manual_entries"
    __table_args__ = (
        UniqueConstraint(
            "study_id",
            "form_code",
            "page_key",
            "row_key",
            "field_key",
            name="uq_raw_manual_entry_slot",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    study_id = Column(Integer, ForeignKey("studies.id"), nullable=False, index=True)
    step_id = Column(Integer, ForeignKey("study_steps.id"), nullable=True, index=True)

    form_code = Column(String(40), nullable=False, index=True)
    page_key = Column(String(80), nullable=False, index=True)
    row_key = Column(String(80), nullable=False)
    field_key = Column(String(80), nullable=False)

    expected_date = Column(Date, nullable=True)  # Planlanan tarih (laboratuvar yerel takvimi)

    current_version = Column(Integer, nullable=False, default=1)
    current_value = Column(String(255), nullable=False)
    current_unit = Column(String(32), nullable=True)

    # Planlanan gün, gerçek olay/ölçüm tarihi ve dijital kayıt zamanı kesin olarak ayrıdır
    observed_at = Column(DateTime, nullable=True)          # Yalnızca doğrulanmış olay / kâğıt kanıtı varsa dolar
    observed_date = Column(Date, nullable=True)            # Yalnızca doğrulanmış olay / kâğıt kanıtı varsa dolar
    observed_date_source = Column(String(40), nullable=False, default="NONE")  # NONE | TASK_EXECUTION | VERIFIED_SCAN | AUTHORIZED_AMENDMENT
    observed_date_reason = Column(Text, nullable=True)

    first_recorded_at = Column(DateTime, nullable=False, default=datetime.utcnow)  # İlk dijital kayıt (UTC)
    recorded_at = Column(DateTime, nullable=False, default=datetime.utcnow)        # Son sürüm kayıt (UTC)
    facility_recorded_date = Column(Date, nullable=False)  # İlk dijital kaydın tesis yerel takvim günü
    facility_recorded_at_local = Column(DateTime, nullable=True)  # İlk dijital kaydın tesis yerel saati

    is_late = Column(Boolean, nullable=False, default=False)
    delay_days = Column(Integer, nullable=False, default=0)

    entered_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    entered_by_name = Column(String(150), nullable=False)
    entered_by_role = Column(String(60), nullable=False)

    entry_status = Column(String(40), nullable=False, default="SUBMITTED")  # SUBMITTED | RETURNED | CORRECTED

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    versions = relationship(
        "RawManualEntryVersion",
        back_populates="entry",
        cascade="all, delete-orphan",
        order_by="RawManualEntryVersion.version",
    )


class RawManualEntryVersion(Base):
    """Değiştirilemez manuel veri sürüm geçmişi (gerekçeli düzeltme ve ilk kayıt izi)."""

    __tablename__ = "raw_manual_entry_versions"
    __table_args__ = (
        UniqueConstraint("entry_id", "version", name="uq_raw_manual_entry_version"),
    )

    id = Column(Integer, primary_key=True, index=True)
    entry_id = Column(Integer, ForeignKey("raw_manual_entries.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False)

    value = Column(String(255), nullable=False)
    unit = Column(String(32), nullable=True)
    previous_value = Column(String(255), nullable=True)
    previous_unit = Column(String(32), nullable=True)

    observed_at = Column(DateTime, nullable=True)
    observed_date = Column(Date, nullable=True)
    observed_date_source = Column(String(40), nullable=True)
    recorded_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    facility_recorded_date = Column(Date, nullable=False)
    is_late = Column(Boolean, nullable=False, default=False)
    delay_days = Column(Integer, nullable=False, default=0)

    reason = Column(Text, nullable=True)
    entered_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    entered_by_name = Column(String(150), nullable=False)
    entered_by_role = Column(String(60), nullable=False)

    source_scan_batch_id = Column(Integer, nullable=True)
    source_pdf_page = Column(Integer, nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    entry = relationship("RawManualEntry", back_populates="versions")


class RawScanBatch(Base):
    """Tek veya çok sayfalı taranmış PDF sürümü (SHA-256 idempotent; sayfalar çalışma/form/sayfa bazında birikir)."""

    __tablename__ = "raw_scan_batches"
    __table_args__ = (
        UniqueConstraint("study_id", "form_code", "sha256", name="uq_raw_scan_batch_sha256"),
    )

    id = Column(Integer, primary_key=True, index=True)
    study_id = Column(Integer, ForeignKey("studies.id"), nullable=False, index=True)
    form_code = Column(String(40), nullable=False, index=True)
    document_id = Column(Integer, ForeignKey("documents.id"), nullable=True)

    filename = Column(String(255), nullable=False)
    file_path = Column(String(512), nullable=False)
    sha256 = Column(String(64), nullable=False, index=True)
    scan_version = Column(Integer, nullable=False, default=1)
    page_count = Column(Integer, nullable=False, default=1)

    ocr_status = Column(String(40), nullable=False, default="COMPLETED")  # COMPLETED | OCR_ERROR | UNREADABLE
    ocr_error_message = Column(Text, nullable=True)

    uploaded_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    uploaded_by_name = Column(String(150), nullable=False)
    uploaded_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    pages = relationship(
        "RawScanPage",
        back_populates="batch",
        cascade="all, delete-orphan",
        order_by="RawScanPage.pdf_page_number",
    )
    readings = relationship(
        "RawScanFieldReading",
        back_populates="batch",
        cascade="all, delete-orphan",
    )


class RawScanPage(Base):
    """Yüklenen PDF'deki her sayfanın kimlik, çalışma ve benzersiz eşleşme durumu."""

    __tablename__ = "raw_scan_pages"

    id = Column(Integer, primary_key=True, index=True)
    batch_id = Column(Integer, ForeignKey("raw_scan_batches.id"), nullable=False, index=True)
    pdf_page_number = Column(Integer, nullable=False)

    detected_study_code = Column(String(100), nullable=True)
    detected_form_code = Column(String(40), nullable=True)
    detected_page_key = Column(String(80), nullable=True, index=True)
    candidate_page_keys = Column(JSON, nullable=True)
    detected_observed_date = Column(Date, nullable=True)  # Kâğıt kaynakta okunan ölçüm tarihi

    # MATCHED_UNIQUE | WRONG_STUDY | MISSING_ID | DUPLICATE_PAGE | AMBIGUOUS_CANDIDATE | UNREADABLE | OCR_ERROR | BLANK_PAGE
    match_status = Column(String(40), nullable=False, default="MISSING_ID")
    match_detail = Column(Text, nullable=True)
    quality_score = Column(Float, nullable=True)

    batch = relationship("RawScanBatch", back_populates="pages")
    readings = relationship(
        "RawScanFieldReading",
        back_populates="page",
        cascade="all, delete-orphan",
    )


class RawScanFieldReading(Base):
    """OCR tarafından okunan alan değeri (yalnızca karşılaştırma girdisidir; güven skoru bilinmiyorsa None kalır)."""

    __tablename__ = "raw_scan_field_readings"

    id = Column(Integer, primary_key=True, index=True)
    batch_id = Column(Integer, ForeignKey("raw_scan_batches.id"), nullable=False, index=True)
    page_id = Column(Integer, ForeignKey("raw_scan_pages.id"), nullable=False, index=True)
    pdf_page_number = Column(Integer, nullable=False)

    page_key = Column(String(80), nullable=True, index=True)
    row_key = Column(String(80), nullable=True)
    field_key = Column(String(80), nullable=True)

    ocr_raw_text = Column(String(255), nullable=True)
    ocr_value = Column(String(255), nullable=True)
    ocr_unit = Column(String(32), nullable=True)
    confidence = Column(Float, nullable=True)  # Sağlayıcı dönmüyorsa None (bilinmiyor)
    # readable | low_confidence | unreadable | ambiguous | blank | ocr_error | corrected | crossed_out
    ocr_state = Column(String(40), nullable=False, default="readable")
    bbox = Column(JSON, nullable=True)

    batch = relationship("RawScanBatch", back_populates="readings")
    page = relationship("RawScanPage", back_populates="readings")


class RawFieldVerification(Base):
    """Yetkili ikinci kişinin doğrulama / iade / yeniden tarama kararları (ekranda görülen sürüme kilitli)."""

    __tablename__ = "raw_field_verifications"

    id = Column(Integer, primary_key=True, index=True)
    study_id = Column(Integer, ForeignKey("studies.id"), nullable=False, index=True)
    form_code = Column(String(40), nullable=False, index=True)
    page_key = Column(String(80), nullable=False, index=True)
    row_key = Column(String(80), nullable=False)
    field_key = Column(String(80), nullable=False)

    manual_entry_id = Column(Integer, ForeignKey("raw_manual_entries.id"), nullable=True)
    manual_entry_version_id = Column(Integer, ForeignKey("raw_manual_entry_versions.id"), nullable=True)
    manual_version_number = Column(Integer, nullable=True)

    scan_batch_id = Column(Integer, ForeignKey("raw_scan_batches.id"), nullable=True)
    scan_version_number = Column(Integer, nullable=True)
    scan_page_id = Column(Integer, ForeignKey("raw_scan_pages.id"), nullable=True)
    pdf_page_number = Column(Integer, nullable=True)
    scan_reading_id = Column(Integer, ForeignKey("raw_scan_field_readings.id"), nullable=True)

    comparison_status_at_decision = Column(String(40), nullable=False)
    manual_value_at_decision = Column(String(255), nullable=True)
    ocr_value_at_decision = Column(String(255), nullable=True)

    # VERIFY | RETURN_TO_OPERATOR | REQUEST_RESCAN | PAPER_CORRECTION_REQUIRED
    decision = Column(String(40), nullable=False)
    reason = Column(Text, nullable=False)

    reviewer_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    reviewer_name = Column(String(150), nullable=False)
    reviewer_role = Column(String(60), nullable=False)
    decided_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    is_active = Column(Boolean, nullable=False, default=True, index=True)
    invalidated_reason = Column(String(255), nullable=True)
    invalidated_at = Column(DateTime, nullable=True)


class RawSharedSourceLink(Base):
    """FM.024 (oda) veya FM.083 (kabul/teslim) gibi doğrulanmış ortak kaynakların çalışmaya bağlanması."""

    __tablename__ = "raw_shared_source_links"
    __table_args__ = (
        UniqueConstraint("study_id", "form_code", name="uq_raw_shared_source_study_form"),
    )

    id = Column(Integer, primary_key=True, index=True)
    study_id = Column(Integer, ForeignKey("studies.id"), nullable=False, index=True)
    form_code = Column(String(40), nullable=False, index=True)  # FM024 | FM083
    source_scope = Column(String(40), nullable=False)           # ROOM | EQUIPMENT | ACCEPTANCE
    source_reference = Column(String(160), nullable=False)      # örn. "RABBIT_ROOM / 2026-11" veya "ACC-2026-014"
    source_study_id = Column(Integer, ForeignKey("studies.id"), nullable=True)
    source_document_id = Column(Integer, ForeignKey("documents.id"), nullable=True)
    verified_summary = Column(JSON, nullable=True)
    linked_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    linked_by_name = Column(String(150), nullable=False)
    linked_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class RawDraftApproval(Base):
    """Rapor taslağı sürümü ve müşteri/sponsor taslak onayı (iç veri doğrulamasından ayrı)."""

    __tablename__ = "raw_draft_approvals"

    id = Column(Integer, primary_key=True, index=True)
    study_id = Column(Integer, ForeignKey("studies.id"), nullable=False, index=True)
    draft_version = Column(Integer, nullable=False, default=1)
    draft_fingerprint = Column(String(64), nullable=False)

    internal_verification_ready = Column(Boolean, nullable=False, default=False)
    customer_approved = Column(Boolean, nullable=False, default=False)
    customer_approver_name = Column(String(150), nullable=True)
    customer_approval_ref = Column(String(255), nullable=True)
    customer_approved_at = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)

    recorded_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    recorded_by_name = Column(String(150), nullable=False)
    recorded_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class RawReportApproval(Base):
    """Nihai rapor serbest bırakma kaydı — çalışmanın tüm zorunlu formları, destek belgeleri, SD alanları ve onaylı taslak sürümüne bağlı."""

    __tablename__ = "raw_report_approvals"

    id = Column(Integer, primary_key=True, index=True)
    study_id = Column(Integer, ForeignKey("studies.id"), nullable=False, index=True)
    form_code = Column(String(40), nullable=False, default="ALL")
    draft_approval_id = Column(Integer, ForeignKey("raw_draft_approvals.id"), nullable=True)
    draft_version = Column(Integer, nullable=True)
    draft_fingerprint = Column(String(64), nullable=True)

    approved_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    approved_by_name = Column(String(150), nullable=False)
    approved_by_role = Column(String(60), nullable=False)
    reason = Column(Text, nullable=True)
    traceability_snapshot = Column(JSON, nullable=False)
    approved_at = Column(DateTime, nullable=False, default=datetime.utcnow)
