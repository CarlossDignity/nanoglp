import enum
from datetime import datetime, date
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Date, Enum, ForeignKey
from sqlalchemy.orm import relationship
from app.database import Base


class EquipmentStatus(str, enum.Enum):
    AVAILABLE = "AVAILABLE"
    IN_USE = "IN_USE"
    MAINTENANCE = "MAINTENANCE"
    CALIBRATION_DUE = "CALIBRATION_DUE"
    OUT_OF_SERVICE = "OUT_OF_SERVICE"


class Equipment(Base):
    __tablename__ = "equipment"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    code = Column(String(50), unique=True, index=True, nullable=False)
    category = Column(String(100), nullable=False)
    room_id = Column(Integer, ForeignKey("rooms.id"), nullable=True)
    
    status = Column(Enum(EquipmentStatus), default=EquipmentStatus.AVAILABLE, nullable=False)
    calibration_due_date = Column(Date, nullable=True)
    polar_capacity = Column(Integer, default=3, nullable=True)
    non_polar_capacity = Column(Integer, default=1, nullable=True)
    max_concurrent_studies = Column(Integer, default=1, nullable=True)
    notes = Column(String(255), nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    room = relationship("Room", back_populates="equipment_list")
    study_steps = relationship("StudyStep", back_populates="equipment")
