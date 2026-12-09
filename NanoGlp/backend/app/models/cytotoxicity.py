"""In Vitro Cytotoxicity - MTT (L929) electronic plate and version models."""

from datetime import datetime
from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from app.database import Base


class CytotoxicityPlateRecord(Base):
    """Per-study, per-solvent-phase (POLAR | APOLAR) 8x12 MTT absorbance plate record."""

    __tablename__ = "cytotoxicity_plate_records"
    __table_args__ = (
        UniqueConstraint("study_id", "solvent_phase", name="uq_cyto_plate_study_phase"),
    )

    id = Column(Integer, primary_key=True, index=True)
    study_id = Column(Integer, ForeignKey("studies.id", ondelete="CASCADE"), nullable=False, index=True)
    solvent_phase = Column(String(20), nullable=False)  # POLAR | APOLAR
    plate_date = Column(Date, nullable=True)
    wavelength_nm = Column(Integer, nullable=False, default=570)
    reader_device = Column(String(120), nullable=True)
    extraction_medium = Column(String(255), nullable=True)
    wells_json = Column(JSON, nullable=False, default=dict)
    group_map_json = Column(JSON, nullable=False, default=dict)
    morphology_note = Column(Text, nullable=True)
    current_version = Column(Integer, nullable=False, default=1)
    updated_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    versions = relationship(
        "CytotoxicityPlateVersion",
        back_populates="plate_record",
        cascade="all, delete-orphan",
        order_by="CytotoxicityPlateVersion.version.desc()",
    )


class CytotoxicityPlateVersion(Base):
    """Immutable audit trail snapshot for each version of a Cytotoxicity MTT plate."""

    __tablename__ = "cytotoxicity_plate_versions"

    id = Column(Integer, primary_key=True, index=True)
    plate_record_id = Column(
        Integer,
        ForeignKey("cytotoxicity_plate_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version = Column(Integer, nullable=False)
    plate_date = Column(Date, nullable=True)
    wavelength_nm = Column(Integer, nullable=False, default=570)
    reader_device = Column(String(120), nullable=True)
    extraction_medium = Column(String(255), nullable=True)
    wells_json = Column(JSON, nullable=False, default=dict)
    group_map_json = Column(JSON, nullable=False, default=dict)
    morphology_note = Column(Text, nullable=True)
    change_reason = Column(Text, nullable=True)
    entered_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    entered_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    plate_record = relationship("CytotoxicityPlateRecord", back_populates="versions")
