"""Strict SYSADMIN-only System Audit Trail API (/api/v1/audit-logs)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional, Set

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import String, and_, cast, func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.audit_log import AuditLog
from app.models.sample import SampleRecord
from app.models.study import Study
from app.models.user import User
from app.services.audit_presenter import CATEGORY_LABELS, MODULE_LABELS, present_audit_logs
from app.services import permission_redaction as redaction
from app.utils.facility_time import FACILITY_TZ
from app.utils.security import require_capability

router = APIRouter(prefix="/audit-logs", tags=["Sistem Yöneticisi Denetim İzi"])


def _escape_like(val: str) -> str:
    return val.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _utc_midnight(d: date) -> datetime:
    return (
        datetime.combine(d, time.min, tzinfo=FACILITY_TZ)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )


def _expand_study_codes(db: Session, code: str) -> Set[str]:
    """Resolve companion TLP <-> GLP codes for one study (including deleted records!).

    Avoids expanding into unrelated sibling child studies of a multi-test parent.
    """
    target = code.strip()
    if not target:
        return set()
    codes: Set[str] = {target}
    low = target.lower()

    # 1. Active SampleRecord lookup (only exact record's own official/request codes)
    matches = (
        db.query(SampleRecord)
        .filter(
            or_(
                func.lower(SampleRecord.study_code) == low,
                func.lower(SampleRecord.official_study_code) == low,
                func.lower(SampleRecord.intake_request_code) == low,
            )
        )
        .all()
    )
    for s in matches:
        for c in (s.study_code, s.official_study_code, s.intake_request_code):
            if c and c.strip():
                codes.add(c.strip())

    # 2. Active Study lookup
    st_matches = (
        db.query(Study)
        .filter(
            or_(
                func.lower(Study.study_code) == low,
                func.lower(Study.official_study_code) == low,
            )
        )
        .all()
    )
    for st in st_matches:
        for c in (st.study_code, getattr(st, "official_study_code", None)):
            if c and c.strip():
                codes.add(c.strip())

    # 3. Historical AuditLog companion codes (survives deletion!)
    hist_pairs = (
        db.query(AuditLog.study_code, AuditLog.request_code)
        .filter(
            or_(
                func.lower(AuditLog.study_code) == low,
                func.lower(AuditLog.request_code) == low,
            )
        )
        .distinct()
        .all()
    )
    for sc, rc in hist_pairs:
        if sc and sc.strip():
            codes.add(sc.strip())
        if rc and rc.strip():
            codes.add(rc.strip())

    return codes


@router.get("", summary="Sistem geneli denetim izi kayıtlarını listele (Yalnızca SYSADMIN)")
def list_audit_logs(
    user_id: Optional[int] = None,
    actor: Optional[str] = Query(None, max_length=255),
    study_code: Optional[str] = Query(None, max_length=120),
    category: Optional[str] = Query(None, max_length=40),
    module: Optional[str] = Query(None, max_length=40),
    include_auth: bool = Query(False),
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    q: Optional[str] = Query(None, max_length=255),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_capability("visibility.audit_logs")),
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Başlangıç tarihi bitiş tarihinden sonra olamaz.")

    query = db.query(AuditLog)

    if user_id is not None:
        query = query.filter(AuditLog.user_id == user_id)

    if actor and actor.strip():
        low_actor = actor.strip().lower()
        query = query.filter(
            or_(
                func.lower(AuditLog.actor_username) == low_actor,
                func.lower(AuditLog.actor_name) == low_actor,
                func.lower(AuditLog.user_email) == low_actor,
            )
        )

    if study_code and study_code.strip():
        expanded = _expand_study_codes(db, study_code)
        lowered = [c.lower() for c in expanded]
        query = query.filter(
            or_(
                func.lower(AuditLog.study_code).in_(lowered),
                func.lower(AuditLog.request_code).in_(lowered),
            )
        )

    cat_clean = (category or "").strip().upper()
    if cat_clean and cat_clean != "ALL":
        query = query.filter(AuditLog.category == cat_clean)
    elif not include_auth:
        query = query.filter(or_(AuditLog.category.is_(None), AuditLog.category != "AUTH"))

    mod_clean = (module or "").strip().upper()
    if mod_clean and mod_clean != "ALL":
        query = query.filter(AuditLog.module == mod_clean)

    try:
        if date_from:
            query = query.filter(AuditLog.timestamp >= _utc_midnight(date_from))
        if date_to:
            query = query.filter(AuditLog.timestamp < _utc_midnight(date_to + timedelta(days=1)))
    except OverflowError as exc:
        raise HTTPException(422, "Tarih aralığı hesaplanamıyor.") from exc

    vis_flags = redaction.visibility_flags(current_user)
    if not vis_flags["animal_order"]:
        # Strict SQL-level exclusion of Step 13 / animal-order rows before ?q= probing, total count, and pagination
        query = query.filter(
            or_(
                AuditLog.action.is_(None),
                ~AuditLog.action.in_(tuple(redaction.ANIMAL_AUDIT_ACTIONS)),
            )
        )
        for akind in redaction.ANIMAL_FILE_KINDS:
            query = query.filter(
                or_(
                    AuditLog.new_values.is_(None),
                    ~cast(AuditLog.new_values, String).ilike(f"%{akind}%"),
                )
            )
            query = query.filter(
                or_(
                    AuditLog.old_values.is_(None),
                    ~cast(AuditLog.old_values, String).ilike(f"%{akind}%"),
                )
            )
        query = query.filter(
            or_(
                AuditLog.action != "SAMPLE_WORKFLOW_STEP",
                AuditLog.new_values.is_(None),
                and_(
                    ~cast(AuditLog.new_values, String).ilike('%"step": 3%'),
                    ~cast(AuditLog.new_values, String).ilike('%"step":3%'),
                ),
            )
        )

    if q and q.strip():
        pat = f"%{_escape_like(q.strip())}%"
        if redaction.has_any_content_redaction(current_user):
            # C5: Prevent SQL ?q= side-channel probing of redacted financials/contact/docs/notes
            query = query.filter(
                or_(
                    AuditLog.study_code.ilike(pat, escape="\\"),
                    AuditLog.request_code.ilike(pat, escape="\\"),
                    AuditLog.actor_name.ilike(pat, escape="\\"),
                    AuditLog.actor_username.ilike(pat, escape="\\"),
                    AuditLog.action.ilike(pat, escape="\\"),
                )
            )
        else:
            query = query.filter(
                or_(
                    AuditLog.study_code.ilike(pat, escape="\\"),
                    AuditLog.request_code.ilike(pat, escape="\\"),
                    AuditLog.actor_name.ilike(pat, escape="\\"),
                    AuditLog.actor_username.ilike(pat, escape="\\"),
                    AuditLog.action.ilike(pat, escape="\\"),
                    AuditLog.reason.ilike(pat, escape="\\"),
                    cast(AuditLog.old_values, String).ilike(pat, escape="\\"),
                    cast(AuditLog.new_values, String).ilike(pat, escape="\\"),
                )
            )

    total = query.count()
    rows = (
        query.order_by(AuditLog.timestamp.desc(), AuditLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "timezone": "Europe/Istanbul",
        "items": redaction.redact_audit_items(present_audit_logs(db, rows), current_user),
    }


@router.get("/filters", summary="Denetim izi filtre seçenekleri (Kişiler, Çalışmalar, Kategoriler, Modüller)")
def get_audit_log_filters(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_capability("visibility.audit_logs")),
):
    # Users: all existing users + any deleted historical actors from audit_logs
    from app.models.user import has_role as _has_role
    can_see_user_emails = _has_role(current_user, "SYSADMIN") or (
        (getattr(current_user, "screen_permissions", {}) or {}).get("users", "NONE") != "NONE"
    )
    users_out: List[Dict[str, Optional[object]]] = []
    seen_usernames: Set[str] = set()
    for u in db.query(User).order_by(User.full_name.asc()).all():
        uname = (u.username or "").strip()
        if uname:
            seen_usernames.add(uname.lower())
        users_out.append(
            {
                "id": u.id,
                "username": u.username,
                "full_name": u.full_name or u.username,
                "email": u.email if can_see_user_emails else None,
                "is_active": bool(u.is_active),
            }
        )
    for uname, full_name, email in (
        db.query(AuditLog.actor_username, AuditLog.actor_name, AuditLog.user_email)
        .filter(AuditLog.actor_username.is_not(None))
        .distinct()
        .all()
    ):
        if uname and uname.lower() not in seen_usernames:
            seen_usernames.add(uname.lower())
            users_out.append(
                {
                    "id": None,
                    "username": uname,
                    "full_name": full_name or uname,
                    "email": email if can_see_user_emails else None,
                    "is_active": False,
                }
            )

    # Studies: active (parents + confirmed child studies) + historical (including deleted!)
    studies_by_code: Dict[str, Dict[str, Optional[str]]] = {}
    for s in db.query(SampleRecord).all():
        code = s.official_study_code or s.study_code
        if not code or code in studies_by_code:
            continue
        req = s.intake_request_code if s.intake_request_code != code else None
        label = f"{code} ({req})" if req else code
        if s.sponsor_name:
            label = f"{label} · {s.sponsor_name}"
        studies_by_code[code] = {"code": code, "request_code": req, "label": label}

    for sc, rc in (
        db.query(AuditLog.study_code, AuditLog.request_code)
        .filter(or_(AuditLog.study_code.is_not(None), AuditLog.request_code.is_not(None)))
        .distinct()
        .all()
    ):
        primary = (sc or rc or "").strip()
        if not primary or primary.upper().startswith("RAW-") or primary in studies_by_code:
            continue
        # Skip pure TLP code if an active study already maps that request_code
        if any(v.get("request_code") == primary for v in studies_by_code.values()):
            continue
        req = rc if rc and rc != primary else None
        studies_by_code[primary] = {
            "code": primary,
            "request_code": req,
            "label": f"{primary} ({req})" if req else primary,
        }

    studies_out = sorted(studies_by_code.values(), key=lambda x: x["code"] or "", reverse=True)

    return {
        "users": users_out,
        "studies": studies_out,
        "categories": [{"key": k, "label": v} for k, v in CATEGORY_LABELS.items()],
        "modules": [{"key": k, "label": v} for k, v in MODULE_LABELS.items()],
    }
