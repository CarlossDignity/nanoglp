"""Small, independent activity tracker. Callers own commit/rollback."""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_

from app.models.user import User
from app.models.user_activity import UserActivityOpen, UserActivitySession
from app.services.access_log import record_access

HEARTBEAT_SECONDS = 60
SIGNAL_TIMEOUT_SECONDS = 180


def activity_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(value):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


def _owned_session(db, session_id, user):
    row = db.get(UserActivitySession, session_id)
    if row is not None and row.user_id != user.id:
        raise HTTPException(403, "Bu bağlantı kaydı başka bir kullanıcıya aittir.")
    return row


def _touch_active(db, row, now):
    # Check at the write as well: an explicit logout may have won a concurrent race.
    seen = UserActivitySession.last_seen_at
    updated = db.query(UserActivitySession).filter(
        UserActivitySession.id == row.id,
        UserActivitySession.user_id == row.user_id,
        UserActivitySession.logged_out_at.is_(None),
    ).update({
        seen: case((or_(seen.is_(None), seen < now), now), else_=seen),
    }, synchronize_session=False)
    if updated != 1:
        raise HTTPException(409, "Bu bağlantı için açık çıkış kaydı var.")
    db.refresh(row)


def _response(row):
    return {
        "session_id": row.id,
        "last_seen_at": _iso(row.last_seen_at),
        "heartbeat_seconds": HEARTBEAT_SECONDS,
        "signal_timeout_seconds": SIGNAL_TIMEOUT_SECONDS,
    }


def open_activity(db, request, user, session_id, opening_id):
    now = activity_now()
    row = _owned_session(db, session_id, user)
    if row is None:
        row = UserActivitySession(
            id=session_id, user_id=user.id, opened_at=now,
            last_opened_at=now, last_seen_at=now,
        )
        db.add(row)
        db.flush()
    if row.logged_out_at is not None:
        raise HTTPException(409, "Bu bağlantı için açık çıkış kaydı var.")
    _touch_active(db, row, now)
    opening = db.get(UserActivityOpen, opening_id)
    if opening is not None and opening.session_id != session_id:
        raise HTTPException(409, "Açılış kimliği başka bir bağlantıda kullanılmış.")
    if opening is None:
        db.add(UserActivityOpen(id=opening_id, session_id=session_id, created_at=now))
        record_access(db, request, "APP_OPEN", user, occurred_at=now)
        if row.last_opened_at is None or now > row.last_opened_at:
            row.last_opened_at = now
    return _response(row)


def heartbeat_activity(db, user, session_id):
    row = _owned_session(db, session_id, user)
    if row is None:
        raise HTTPException(404, "Bağlantı kaydı bulunamadı.")
    if row.logged_out_at is not None:
        raise HTTPException(409, "Bu bağlantı için açık çıkış kaydı var.")
    _touch_active(db, row, activity_now())
    return _response(row)


def close_activity(db, user, session_id):
    row = _owned_session(db, session_id, user)
    if row is None:
        # A delayed open/heartbeat cannot recreate a session after explicit logout.
        row = UserActivitySession(id=session_id, user_id=user.id)
        db.add(row)
        row.logged_out_at = activity_now()
    else:
        db.query(UserActivitySession).filter(
            UserActivitySession.id == session_id,
            UserActivitySession.user_id == user.id,
            UserActivitySession.logged_out_at.is_(None),
        ).update({UserActivitySession.logged_out_at: activity_now()}, synchronize_session=False)


def activity_presence(db, user_search=None, page=1, page_size=50):
    now = activity_now()
    cutoff = now - timedelta(seconds=SIGNAL_TIMEOUT_SECONDS)
    recent = func.max(case(
        (and_(
            UserActivitySession.logged_out_at.is_(None),
            UserActivitySession.last_seen_at > cutoff,
        ), 1), else_=0
    )).label("recent")
    q = db.query(
        User,
        func.max(UserActivitySession.last_opened_at).label("last_opened"),
        func.max(UserActivitySession.last_seen_at).label("last_seen"),
        func.max(UserActivitySession.logged_out_at).label("last_logout"),
        recent,
    ).join(UserActivitySession, UserActivitySession.user_id == User.id)
    if user_search:
        pattern = "%" + user_search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        q = q.filter(or_(*(
            column.ilike(pattern, escape="\\")
            for column in (User.username, User.full_name, User.email)
        )))
    q = q.group_by(User.id)
    total = q.count()
    rows = q.order_by(
        func.max(UserActivitySession.last_seen_at).desc(), User.id
    ).offset((page - 1) * page_size).limit(page_size).all()
    items = []
    for user, last_opened, last_seen, last_logout, is_recent in rows:
        if is_recent:
            state = "RECENT"
        elif last_logout is not None and (last_seen is None or last_logout >= last_seen):
            state = "LOGGED_OUT"
        else:
            state = "NO_SIGNAL"
        role = user.role.value if hasattr(user.role, "value") else str(user.role)
        items.append({
            "user_id": user.id, "username": user.username,
            "full_name": user.full_name, "role": role,
            "connection_status": state,
            "last_opened_at": _iso(last_opened),
            "last_seen_at": _iso(last_seen),
            "last_logout_at": _iso(last_logout),
        })
    return {
        "items": items, "total": total, "page": page, "page_size": page_size,
        "server_time": _iso(now), "timezone": "Europe/Istanbul",
        "signal_timeout_seconds": SIGNAL_TIMEOUT_SECONDS,
    }
