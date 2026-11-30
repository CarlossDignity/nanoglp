# Developer & Designer: Vioniqa
from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)

from app.database import Base


class RawDataNotificationConfig(Base):
    __tablename__ = "raw_data_notification_configs"

    id = Column(Integer, primary_key=True, default=1)
    in_app_recipient_user_ids = Column(JSON, default=list, nullable=False)
    email_recipient_user_ids = Column(JSON, default=list, nullable=False)
    extra_email_addresses = Column(JSON, default=list, nullable=False)
    cc_email_addresses = Column(JSON, default=list, nullable=True)
    email_escalation_hours = Column(Integer, default=24, nullable=False)
    email_subject_template = Column(String(255), nullable=True)
    email_body_template = Column(Text, nullable=True)

    smtp_host = Column(String(255), nullable=True)
    smtp_port = Column(Integer, default=587, nullable=False)
    smtp_username = Column(String(255), nullable=True)
    smtp_password = Column(String(255), nullable=True)
    smtp_from_email = Column(String(255), nullable=True)
    smtp_use_tls = Column(Boolean, default=True, nullable=False)

    updated_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_by_name = Column(String(150), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class RawDataComplianceAlert(Base):
    __tablename__ = "raw_data_compliance_alerts"
    __table_args__ = (
        UniqueConstraint(
            "study_id",
            "form_code",
            "page_key",
            "alert_type",
            name="uq_raw_data_compliance_alert_slot",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    study_id = Column(Integer, ForeignKey("studies.id"), nullable=False, index=True)
    study_code = Column(String(100), nullable=False, index=True)
    form_code = Column(String(40), nullable=False)
    form_title = Column(String(200), nullable=False)
    page_key = Column(String(80), nullable=False)
    page_label = Column(String(200), nullable=False)
    step_id = Column(Integer, nullable=True)

    responsible_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    responsible_user_name = Column(String(150), nullable=False)

    alert_type = Column(String(40), nullable=False, index=True)
    planned_date = Column(Date, nullable=True)
    trigger_anchor_at = Column(DateTime, nullable=False)
    message = Column(Text, nullable=False)

    is_resolved = Column(Boolean, default=False, nullable=False, index=True)
    resolved_at = Column(DateTime, nullable=True)

    read_by_user_ids = Column(JSON, default=list, nullable=False)

    email_status = Column(String(40), default="PENDING", nullable=False)
    email_sent_at = Column(DateTime, nullable=True)
    email_recipients = Column(JSON, default=list, nullable=False)
    email_error = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
