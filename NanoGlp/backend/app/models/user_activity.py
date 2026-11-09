"""Connection observations; a missing signal is never recorded as a logout."""
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from app.database import Base


class UserActivitySession(Base):
    __tablename__ = "user_activity_sessions"

    id = Column(String(36), primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Nullable for a logout arriving before the first open request.
    opened_at = Column(DateTime, nullable=True)
    last_opened_at = Column(DateTime, nullable=True)
    last_seen_at = Column(DateTime, nullable=True, index=True)
    logged_out_at = Column(DateTime, nullable=True)


class UserActivityOpen(Base):
    """Persistent idempotency key for one document opening, including retries."""
    __tablename__ = "user_activity_opens"

    id = Column(String(36), primary_key=True)
    session_id = Column(
        String(36), ForeignKey("user_activity_sessions.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
