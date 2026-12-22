from datetime import datetime
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, JSON, String, Text
from sqlalchemy.orm import relationship
from app.database import Base

WORKFLOW_STEPS = [
    {"no": 1, "title": "Sponsor sözleşmesinin imzalanması", "owner": "Satış", "kind": "manual", "roles": ["SALES"]},
    {"no": 2, "title": "Etik kurul başvurusu", "owner": "Çalışma yöneticisi", "kind": "manual", "roles": ["STUDY_DIRECTOR"]},
    {"no": 3, "title": "Hayvan siparişi ve kabulü", "owner": "GLP Laboratuvar Müdürü", "kind": "manual", "roles": ["GLP_LAB_MANAGER"]},
    {"no": 4, "title": "Test maddesinin kabulü ve arşiv", "owner": "TRM kabul", "kind": "auto_or_manual", "roles": ["TRM_KABUL", "TRM_ACCEPTANCE"]},
    {"no": 5, "title": "Taslak çalışma planı", "owner": "Plan Hazırlayan", "kind": "auto", "roles": ["PLAN_PREPARER"]},
    {"no": 6, "title": "Resmî Study Plan Belge İmzaları (SD · QA)", "owner": "ÇY · KG", "kind": "approval", "roles": []},
    {"no": 7, "title": "Çalışmanın başlaması", "owner": "Test başlangıç tarihi", "kind": "auto", "roles": []},
    {"no": 8, "title": "Çalışmanın bitişi", "owner": "Test bitiş tarihi", "kind": "auto", "roles": []},
    {"no": 9, "title": "Taslak rapor gönderimi", "owner": "Çalışma yöneticisi", "kind": "manual", "roles": ["STUDY_DIRECTOR"]},
    {"no": 10, "title": "Ödemenin tamamlanması", "owner": "Satış", "kind": "manual", "roles": ["SALES"]},
    {"no": 11, "title": "Final rapor gönderimi", "owner": "ÇY · KG · TBY", "kind": "approval", "roles": []},
]

PLAN_SIGNERS = ("CY", "KG")

APPROVAL_ROLES = {
    "CY": {"label": "ÇY (SD)", "full": "Çalışma Yöneticisi (SD)", "roles": ["STUDY_DIRECTOR"]},
    "KG": {"label": "KG (QA)", "full": "Kalite Güvence (QA)", "roles": ["QA"]},
    "TBY": {"label": "TBY / TY", "full": "Test Birim / Tesis Yöneticisi", "roles": ["PLANNING_COORDINATOR", "TFM"]},
}


class SampleRecord(Base):

    __tablename__ = "sample_records"
    __table_args__ = (
        Index("ux_sample_requested_test", "parent_sample_id", "requested_test_key", unique=True),
        Index("ux_sample_official_study_code", "official_study_code", unique=True),
        Index("ux_sample_intake_request_code", "intake_request_code", unique=True),
    )

    id = Column(Integer, primary_key=True, index=True)
    study_code = Column(String(100), unique=True, index=True, nullable=False)
    intake_request_code = Column(String(100), nullable=True)
    official_study_code = Column(String(100), nullable=True)
    needs_official_code = Column(Boolean, nullable=True)
    parent_sample_id = Column(Integer, ForeignKey("sample_records.id"), nullable=True)
    quote_id = Column(Integer, ForeignKey("quotes.id", ondelete="SET NULL"), nullable=True, index=True)
    quote_sample_index = Column(Integer, nullable=True)
    requested_test_key = Column(String(255), nullable=True)
    confirmed_test = Column(JSON, nullable=True)
    parent_sample = relationship("SampleRecord", remote_side=[id], foreign_keys=[parent_sample_id])
    quote = relationship("Quote", foreign_keys=[quote_id])

    @property
    def request_code(self):
        source = self.parent_sample if self.parent_sample_id else self
        return source.intake_request_code or source.study_code

    @property
    def display_study_code(self):
        if self.official_study_code:
            return self.official_study_code
        if self.needs_official_code:
            return self.request_code
        return self.parent_sample.study_code if self.parent_sample_id else self.study_code

    @property
    def study_code_pending(self):
        return bool(self.needs_official_code and not self.official_study_code)

    template_code = Column(String(60), nullable=True)
    template_version = Column(String(64), nullable=True)

    requested_analysis = Column(String(255), nullable=True)
    test_item_name = Column(String(255), nullable=True)
    billing_company = Column(String(255), nullable=True)
    sponsor_name = Column(String(255), nullable=True)
    sponsor_address = Column(Text, nullable=True)
    contacts = Column(JSON, nullable=True)
    quote_no = Column(String(100), nullable=True)
    sales_manager = Column(String(255), nullable=True)
    study_note = Column(Text, nullable=True)
    expected_arrival_date = Column(Date, nullable=True)

    sample_status = Column(String(30), nullable=True)
    test_item_code = Column(String(60), index=True, nullable=True)
    istanbul_arrival_date = Column(Date, nullable=True)
    lab_arrival_date = Column(Date, nullable=True)
    received_quantity = Column(String(100), nullable=True)
    lot_no = Column(String(100), nullable=True)
    expiry_date = Column(String(50), nullable=True)
    storage_condition = Column(String(150), nullable=True)
    sample_note = Column(Text, nullable=True)
    manufacture_date = Column(String(50), nullable=True)
    extraction_polar_solvent = Column(String(255), nullable=True)
    extraction_non_polar_solvent = Column(String(255), nullable=True)
    extraction_polar = Column(Boolean, nullable=True)
    extraction_non_polar = Column(Boolean, nullable=True)
    document_autofill = Column(JSON, nullable=True)

    study_director_name = Column(String(255), nullable=True)
    stored_status = Column(String(20), nullable=True)
    planned_start = Column(Date, nullable=True)
    planned_end = Column(Date, nullable=True)
    auto_schedule_notice = Column(Text, nullable=True)

    serial_no = Column(Integer, index=True, nullable=True)
    glp_type = Column(String(20), nullable=True, default="GLP")
    test_laboratory = Column(String(120), nullable=True)
    animal_consumable_status = Column(String(255), nullable=True)
    animal_procurement_date = Column(Date, nullable=True)
    experiment_start_date = Column(Date, nullable=True)
    experiment_end_date = Column(Date, nullable=True)
    draft_report_date = Column(Date, nullable=True)
    payment_status = Column(String(120), nullable=True)
    final_report_date = Column(Date, nullable=True)
    raw_status_text = Column(String(120), nullable=True)
    study_agreement_date = Column(Date, nullable=True)

    workflow = Column(JSON, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class AcuteStudyForm(Base):
    __tablename__ = "sample_acute_study_forms"

    sample_id = Column(Integer, ForeignKey("sample_records.id", ondelete="CASCADE"), primary_key=True)
    form = Column(String(20), primary_key=True)
    revision = Column(Integer, nullable=False, default=1)
    source = Column(JSON, nullable=True)
    digital = Column(JSON, nullable=True)
    readings = Column(JSON, nullable=True)
    verifications = Column(JSON, nullable=True)
    __mapper_args__ = {"version_id_col": revision}


class SensitizationStudyForm(Base):
    __tablename__ = "sample_sensitization_study_forms"

    sample_id = Column(Integer, ForeignKey("sample_records.id", ondelete="CASCADE"), primary_key=True)
    form = Column(String(20), primary_key=True)
    revision = Column(Integer, nullable=False, default=1)
    source = Column(JSON, nullable=True)
    digital = Column(JSON, nullable=True)
    readings = Column(JSON, nullable=True)
    verifications = Column(JSON, nullable=True)
    __mapper_args__ = {"version_id_col": revision}


class SampleFM092Digital(Base):
    __tablename__ = "sample_fm092_digital"

    sample_id = Column(Integer, ForeignKey("sample_records.id", ondelete="CASCADE"), primary_key=True)
    revision = Column(Integer, nullable=False, default=1)
    study_code = Column(String(100), nullable=False)
    rows = Column(JSON, nullable=False, default=list)
    verifications = Column(JSON, nullable=True)
    __mapper_args__ = {"version_id_col": revision}


class SampleFM092(Base):
    __tablename__ = "sample_fm092"

    sample_id = Column(Integer, ForeignKey("sample_records.id", ondelete="CASCADE"), primary_key=True)
    revision = Column(Integer, nullable=False, default=1)
    digest = Column(String(64), nullable=False)
    filename = Column(String(255), nullable=False)
    storage_name = Column(String(64), nullable=False)
    page_count = Column(Integer, nullable=False)
    pages = Column(JSON, nullable=False, default=list)
    ocr_pages = Column(JSON, nullable=True)

    __mapper_args__ = {"version_id_col": revision}


class SampleShipment(Base):
    __tablename__ = "sample_shipments"

    sample_id = Column(Integer, ForeignKey("sample_records.id", ondelete="CASCADE"), primary_key=True)
    revision = Column(Integer, nullable=False, default=1)
    data = Column(JSON, nullable=False, default=dict)

    __mapper_args__ = {"version_id_col": revision}
