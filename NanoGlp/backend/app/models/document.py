from datetime import datetime
from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import relationship
from app.database import Base


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, index=True)
    original_filename = Column(String(255), nullable=False)
    stored_filename = Column(String(255), nullable=False)
    content_type = Column(String(100), nullable=True)
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False, index=True)

    dossier_key = Column(String(100), nullable=True, index=True, default="DOSSIER-DEFAULT")
    dossier_label = Column(String(255), nullable=True, default="Varsayılan Çalışma Klasörü")

    doc_category = Column(String(60), nullable=True, index=True)
    doc_category_label = Column(String(120), nullable=True)
    primary_study_code = Column(String(100), nullable=True, index=True)
    study_codes = Column(JSON, nullable=True)

    status = Column(String(30), nullable=False, default="PARSED")
    extraction_method = Column(String(30), nullable=True)
    ai_model = Column(String(100), nullable=True)
    extracted_data = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)

    uploaded_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    uploaded_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    uploaded_by = relationship("User")
