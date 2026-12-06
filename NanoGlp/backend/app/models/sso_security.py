from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String

from app.database import Base


class SsoSession(Base):
    """Per-browser/device Odoo SSO session record enabling single-device logout and bounded outage fail-closed checks."""

    __tablename__ = "sso_sessions"

    id = Column(String(36), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    odoo_instance_uuid = Column(String(128), nullable=False)
    odoo_db = Column(String(128), nullable=False)
    odoo_user_id = Column(Integer, nullable=False, index=True)
    odoo_session_hash = Column(String(128), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    last_verified_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    revoked_at = Column(DateTime, nullable=True, index=True)
    revoked_reason = Column(String(128), nullable=True)


class SsoHmacNonce(Base):
    """Persistent anti-replay registry for HMAC-signed server-to-server SSO requests."""

    __tablename__ = "sso_hmac_nonces"

    id = Column(Integer, primary_key=True, index=True)
    nonce_hash = Column(String(64), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False, index=True)


class SsoSyncOutbox(Base):
    """Durable retry outbox for Odoo access-group revocations when Odoo is temporarily unreachable."""

    __tablename__ = "sso_sync_outbox"

    id = Column(Integer, primary_key=True, index=True)
    odoo_user_id = Column(Integer, nullable=False, index=True)
    grant_access = Column(Boolean, nullable=False)
    glp_user_id = Column(Integer, nullable=True)
    status = Column(String(24), default="pending", nullable=False, index=True)
    attempts = Column(Integer, default=0, nullable=False)
    next_retry_at = Column(DateTime, nullable=False, index=True)
    last_error = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
