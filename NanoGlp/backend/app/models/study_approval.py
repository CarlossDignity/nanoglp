"""Persistent, document-version-bound traceable approval workflow steps."""

from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint

from app.database import Base


class StudyApprovalStep(Base):
    """Real traceable workflow approval step bound to study, stage, document version, role, approver, and date."""

    __tablename__ = "study_approval_steps"
    __table_args__ = (
        UniqueConstraint(
            "study_id",
            "workflow_stage",
            "document_type",
            "document_version",
            "role_code",
            name="uq_study_approval_stage_doc_ver_role",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    study_id = Column(Integer, ForeignKey("studies.id", ondelete="CASCADE"), nullable=False, index=True)

    # Strictly separate events: PLAN_APPROVAL | REPORT_APPROVAL | CUSTOMER_DISPATCH
    workflow_stage = Column(String(40), nullable=False, index=True)
    document_type = Column(String(40), nullable=False)  # STUDY_PLAN | DRAFT_REPORT | FINAL_REPORT | CUSTOMER_DISPATCH
    document_version = Column(String(32), nullable=False, default="v1")

    role_code = Column(String(40), nullable=False)  # STUDY_DIRECTOR | QA | MANAGEMENT | SPONSOR | CUSTOMER_DISPATCH
    role_label = Column(String(120), nullable=False)
    step_order = Column(Integer, nullable=False, default=1)

    status = Column(String(30), nullable=False, default="PENDING")  # PENDING | APPROVED | REJECTED | REVOKED

    approver_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    approver_name = Column(String(255), nullable=True)
    approver_role_snapshot = Column(String(64), nullable=True)

    recorded_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    recorded_by_name = Column(String(255), nullable=True)
    is_external_recorded = Column(Boolean, nullable=False, default=False)

    approved_at = Column(DateTime, nullable=True)
    decision_note = Column(Text, nullable=True)
    external_reference = Column(String(255), nullable=True)
    metadata_json = Column(JSON, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
