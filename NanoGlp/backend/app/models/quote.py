from datetime import datetime
from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, JSON, String, Text
from app.database import Base


class Quote(Base):
    __tablename__ = "quotes"

    id = Column(Integer, primary_key=True, index=True)
    quote_no = Column(String(100), nullable=True, index=True)
    quote_date = Column(Date, nullable=True)
    valid_until = Column(Date, nullable=True)
    glp_type = Column(String(20), nullable=True, default="GLP")
    sponsor_name = Column(String(255), nullable=True)
    sponsor_address = Column(Text, nullable=True)
    billing_company = Column(String(255), nullable=True)
    contacts = Column(JSON, nullable=True)
    sales_manager = Column(String(255), nullable=True)
    quote_analyses = Column(JSON, nullable=True)
    attachments = Column(JSON, nullable=True)
    created_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
