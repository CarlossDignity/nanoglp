import enum
from datetime import datetime, date
from sqlalchemy import Boolean, Column, Integer, JSON, String, Text, DateTime, Date, Enum, ForeignKey
from sqlalchemy.orm import relationship
from app.database import Base


class StudyStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    IN_PROGRESS = "IN_PROGRESS"
    REPORTING = "REPORTING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class Study(Base):
    __tablename__ = "studies"

    id = Column(Integer, primary_key=True, index=True)
    study_code = Column(String(100), unique=True, index=True, nullable=False)
    request_study_code = Column(String(100), nullable=True)
    official_study_code = Column(String(100), nullable=True)

    @property
    def display_study_code(self):
        return self.official_study_code or self.request_study_code or self.study_code

    @property
    def export_study_code(self):
        if self.official_study_code:
            return self.official_study_code
        if self.request_study_code:
            return f"{self.request_study_code}_{self.template_code}_{self.id}"
        return self.study_code

    title = Column(String(255), nullable=False)
    template_code = Column(String(60), nullable=True, default="ISO_10993_23_IC")
    template_version = Column(String(64), nullable=True)
    test_type = Column(String(255), nullable=True)
    guideline = Column(String(255), nullable=True)

    sponsor_name = Column(String(255), nullable=True)
    sponsor_contact = Column(Text, nullable=True)

    test_item_name = Column(String(255), nullable=False)
    test_item_batch = Column(String(100), nullable=True)
    manufacture_date = Column(String(100), nullable=True)
    expiry_date = Column(String(100), nullable=True)
    test_item_storage_condition = Column(String(100), nullable=True)
    physical_state = Column(String(255), nullable=True)
    sterility = Column(String(255), nullable=True)

    extraction_polar = Column(Boolean, nullable=True)
    extraction_polar_solvent = Column(String(255), nullable=True)
    extraction_non_polar = Column(Boolean, nullable=True)
    extraction_non_polar_solvent = Column(String(255), nullable=True)
    extraction_ratio = Column(String(255), nullable=True)
    extraction_conditions = Column(String(255), nullable=True)

    animal_species_strain = Column(String(255), nullable=True)
    animal_count = Column(Integer, nullable=True)
    animal_birth_date = Column(String(255), nullable=True)
    acclimatization_start_date = Column(Date, nullable=True)
    extraction_start_offset_days = Column(Integer, default=0, nullable=True)
    requested_start_period = Column(String(255), nullable=True)

    study_director_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    qa_officer_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    status = Column(Enum(StudyStatus), default=StudyStatus.DRAFT, nullable=False)
    protocol_approved_at = Column(DateTime, nullable=True)

    target_start_date = Column(Date, nullable=True)
    target_end_date = Column(Date, nullable=True)

    description = Column(Text, nullable=True)
    dossier_metadata = Column(JSON, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    study_director = relationship("User", foreign_keys=[study_director_id], back_populates="directed_studies")
    qa_officer = relationship("User", foreign_keys=[qa_officer_id], back_populates="qa_studies")
    steps = relationship("StudyStep", back_populates="study", cascade="all, delete-orphan", order_by="StudyStep.step_order")
    conflicts = relationship("Conflict", foreign_keys="[Conflict.study_id]", back_populates="study", cascade="all, delete-orphan")
