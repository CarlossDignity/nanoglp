from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse
from uuid import uuid4

from fastapi import status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.sso_security import SsoHmacNonce, SsoSession, SsoSyncOutbox
from app.models.user import User
from app.models.user_activity import UserActivitySession
from app.services.access_log import record_access

SSO_BINDING_COOKIE = "nanoglp_sso_bind"


class OdooSsoError(Exception):
    def __init__(self, status_code: int, error_code: str, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.error_code = error_code
        self.detail = detail


def sha256_hex(value: str | None) -> str:
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def is_valid_http_url(raw_url: str | None) -> bool:
    url = (raw_url or "").strip()
    if not url:
        return False
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def is_odoo_sso_configured() -> bool:
    return bool(
        settings.ODOO_SSO_ENABLED
        and is_valid_http_url(settings.ODOO_SSO_VERIFY_URL)
        and (settings.ODOO_SSO_EXPECTED_INSTANCE_UUID or "").strip()
        and (settings.ODOO_SSO_EXPECTED_DB or "").strip()
        and len((settings.ODOO_SSO_SHARED_SECRET or "").strip()) >= 32
    )


def _derive_odoo_backchannel_url(explicit_url: str | None, target_path: str) -> str:
    if is_valid_http_url(explicit_url):
        return (explicit_url or "").strip()
    verify_url = (settings.ODOO_SSO_VERIFY_URL or "").strip()
    if not is_valid_http_url(verify_url):
        return ""
    if verify_url.endswith("/nanoglp/sso/verify"):
        return verify_url[: -len("/nanoglp/sso/verify")] + target_path
    parsed = urlparse(verify_url)
    return f"{parsed.scheme}://{parsed.netloc}{target_path}"


def get_verification_secrets() -> list[str]:
    """Return active HMAC verification secrets (primary + optional previous for zero-downtime key rotation)."""
    out: list[str] = []
    for raw in (settings.ODOO_SSO_SHARED_SECRET, settings.ODOO_SSO_SHARED_SECRET_PREVIOUS):
        val = (raw or "").strip()
        if len(val) >= 32 and val not in out:
            out.append(val)
    return out


def sign_hmac(
    secret: str,
    timestamp_str: str,
    nonce_str: str,
    body_bytes: bytes,
    *,
    method: str = "POST",
    path: str = "",
    request_nonce: str = "",
) -> str:
    clean_method = (method or "POST").strip().upper()
    clean_path = (path or "").strip()
    if request_nonce:
        prefix = f"{timestamp_str}.{nonce_str}.{request_nonce}.{clean_method}.{clean_path}."
    else:
        prefix = f"{timestamp_str}.{nonce_str}.{clean_method}.{clean_path}."
    msg = prefix.encode("utf-8") + body_bytes
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_hmac(
    secrets_or_secret: str | list[str] | tuple[str, ...],
    timestamp_str: str | None,
    nonce_str: str | None,
    body_bytes: bytes,
    provided_signature: str | None,
    *,
    method: str = "POST",
    path: str = "",
    request_nonce: str = "",
    max_clock_skew: int | None = None,
) -> bool:
    if isinstance(secrets_or_secret, str):
        candidates = [secrets_or_secret.strip()] if len(secrets_or_secret.strip()) >= 32 else []
    else:
        candidates = [str(s).strip() for s in (secrets_or_secret or []) if len(str(s or "").strip()) >= 32]
    if not candidates or not timestamp_str or not nonce_str or not provided_signature:
        return False
    clean_nonce = str(nonce_str).strip()
    if len(clean_nonce) < 16 or len(clean_nonce) > 128:
        return False
    try:
        ts = int(str(timestamp_str).strip())
    except (TypeError, ValueError):
        return False
    skew = max(10, int(max_clock_skew or settings.ODOO_SSO_MAX_CLOCK_SKEW_SECONDS or 60))
    if abs(int(time.time()) - ts) > skew:
        return False
    provided = str(provided_signature).strip().lower()
    matched = False
    for candidate in candidates:
        expected = sign_hmac(
            candidate,
            str(ts),
            clean_nonce,
            body_bytes,
            method=method,
            path=path,
            request_nonce=request_nonce,
        )
        if hmac.compare_digest(expected, provided):
            matched = True
    return matched


def claim_hmac_nonce(db: Session, raw_nonce: str | None, ttl_seconds: int = 180) -> bool:
    """Atomically record an inbound HMAC nonce in DB; returns False on replay."""
    if not raw_nonce or len(raw_nonce.strip()) < 16 or len(raw_nonce.strip()) > 128:
        return False
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    nonce_hash = sha256_hex(raw_nonce.strip())
    db.query(SsoHmacNonce).filter(SsoHmacNonce.expires_at < now).delete(synchronize_session=False)
    try:
        with db.begin_nested():
            db.add(SsoHmacNonce(nonce_hash=nonce_hash, expires_at=now + timedelta(seconds=int(ttl_seconds))))
            db.flush()
        return True
    except IntegrityError:
        return False


def _signed_odoo_post(
    endpoint_url: str,
    payload: dict,
    *,
    canonical_path: str,
    timeout_override: float | None = None,
) -> dict:
    """Send an HMAC-SHA256 + nonce + method/path signed POST to Odoo and verify correlated response."""
    if not is_odoo_sso_configured():
        raise OdooSsoError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "sso_not_configured",
            "Odoo SSO sunucu yapılandırması aktif değil.",
        )
    if not is_valid_http_url(endpoint_url):
        raise OdooSsoError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "invalid_odoo_endpoint",
            "Odoo sunucu uç noktası yapılandırılmamış.",
        )

    secret = (settings.ODOO_SSO_SHARED_SECRET or "").strip()
    verify_secrets = get_verification_secrets()
    expected_uuid = (settings.ODOO_SSO_EXPECTED_INSTANCE_UUID or "").strip()
    expected_db = (settings.ODOO_SSO_EXPECTED_DB or "").strip()

    req_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    req_ts = str(int(time.time()))
    req_nonce = secrets.token_hex(16)
    req_sig = sign_hmac(secret, req_ts, req_nonce, req_body, method="POST", path=canonical_path)

    req = urllib.request.Request(
        endpoint_url,
        data=req_body,
        headers={
            "Content-Type": "application/json",
            "X-NanoGLP-Timestamp": req_ts,
            "X-SSO-Nonce": req_nonce,
            "X-NanoGLP-Signature": req_sig,
            "X-Odoo-Db": expected_db,
        },
        method="POST",
    )

    timeout_val = float(timeout_override if timeout_override is not None else (settings.ODOO_SSO_TIMEOUT_SECONDS or 5.0))
    try:
        with urllib.request.urlopen(req, timeout=timeout_val) as resp:
            resp_status = resp.status
            resp_bytes = resp.read()
            resp_ts = resp.headers.get("X-Odoo-Timestamp")
            resp_nonce = resp.headers.get("X-SSO-Nonce")
            resp_req_nonce = (resp.headers.get("X-SSO-Request-Nonce") or "").strip()
            resp_sig = resp.headers.get("X-Odoo-Signature")
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise OdooSsoError(
                status.HTTP_401_UNAUTHORIZED,
                "odoo_rejected_auth",
                "SSO doğrulaması geçersiz, kullanılmış veya süresi dolmuş.",
            )
        if exc.code == 403:
            raise OdooSsoError(
                status.HTTP_403_FORBIDDEN,
                "odoo_access_denied",
                "Odoo kullanıcısı aktif değil veya NanoGLP uygulama erişim yetkisine sahip değil.",
            )
        if exc.code == 404:
            raise OdooSsoError(
                status.HTTP_404_NOT_FOUND,
                "odoo_user_not_found",
                "Belirtilen Odoo kullanıcısı bulunamadı.",
            )
        raise OdooSsoError(
            status.HTTP_502_BAD_GATEWAY,
            "odoo_verify_http_error",
            "Odoo kimlik doğrulama sunucusu geçerli bir yanıt döndürmedi.",
        )
    except (urllib.error.URLError, TimeoutError, OSError):
        raise OdooSsoError(
            status.HTTP_502_BAD_GATEWAY,
            "odoo_unreachable",
            "Odoo kimlik doğrulama sunucusuna ulaşılamadı.",
        )

    if resp_status != 200:
        raise OdooSsoError(
            status.HTTP_401_UNAUTHORIZED,
            "odoo_verify_failed",
            "Odoo kimlik doğrulaması başarısız oldu.",
        )

    if not resp_req_nonce or not hmac.compare_digest(resp_req_nonce, req_nonce) or resp_nonce == req_nonce:
        raise OdooSsoError(
            status.HTTP_401_UNAUTHORIZED,
            "response_correlation_mismatch",
            "Odoo yanıtı gönderilen istek nonce değeri ile eşleşmiyor.",
        )

    if not verify_hmac(
        verify_secrets,
        resp_ts,
        resp_nonce,
        resp_bytes,
        resp_sig,
        method="POST",
        path=canonical_path,
        request_nonce=req_nonce,
    ):
        raise OdooSsoError(
            status.HTTP_401_UNAUTHORIZED,
            "invalid_odoo_signature",
            "Odoo sunucu imzası veya nonce doğrulanamadı.",
        )

    try:
        data = json.loads(resp_bytes.decode("utf-8"))
    except Exception:
        raise OdooSsoError(
            status.HTTP_502_BAD_GATEWAY,
            "invalid_odoo_json",
            "Odoo sunucusundan geçersiz JSON yanıtı alındı.",
        )

    if not isinstance(data, dict):
        raise OdooSsoError(
            status.HTTP_502_BAD_GATEWAY,
            "invalid_odoo_payload",
            "Odoo sunucusundan beklenmeyen yanıt alındı.",
        )

    got_uuid = str(data.get("odoo_instance_uuid") or "").strip()
    got_db = str(data.get("odoo_db") or "").strip()
    if got_uuid != expected_uuid:
        raise OdooSsoError(
            status.HTTP_403_FORBIDDEN,
            "instance_uuid_mismatch",
            "Odoo kurulum kimliği (UUID) güvenilir sunucu yapılandırmasıyla eşleşmiyor.",
        )
    if got_db != expected_db:
        raise OdooSsoError(
            status.HTTP_403_FORBIDDEN,
            "database_mismatch",
            "Odoo veritabanı kimliği güvenilir sunucu yapılandırmasıyla eşleşmiyor.",
        )

    return data


def verify_code_with_odoo(raw_code: str, raw_state: str, binding_hash: str) -> dict:
    """Exchange a browser-bound one-time authorization code + state with the trusted Odoo server."""
    if not is_odoo_sso_configured():
        raise OdooSsoError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "sso_not_configured",
            "Odoo SSO sunucu yapılandırması aktif değil.",
        )

    code = (raw_code or "").strip()
    state = (raw_state or "").strip()
    clean_binding = (binding_hash or "").strip().lower()
    if len(code) < 16 or len(code) > 256 or len(state) < 16 or len(state) > 256 or len(clean_binding) != 64:
        raise OdooSsoError(
            status.HTTP_401_UNAUTHORIZED,
            "invalid_code_or_binding",
            "Geçersiz veya eksik SSO doğrulama kodu / tarayıcı oturum bağlamı.",
        )

    verify_url = (settings.ODOO_SSO_VERIFY_URL or "").strip()
    data = _signed_odoo_post(
        verify_url,
        {"code": code, "state": state, "binding_hash": clean_binding},
        canonical_path="/nanoglp/sso/verify",
    )

    if data.get("verified") is not True:
        raise OdooSsoError(
            status.HTTP_401_UNAUTHORIZED,
            "odoo_not_verified",
            "Odoo kimlik doğrulaması onaylanmadı.",
        )

    if data.get("odoo_active") is not True:
        raise OdooSsoError(
            status.HTTP_403_FORBIDDEN,
            "odoo_user_inactive",
            "Odoo kullanıcı hesabı aktif değil.",
        )

    got_uid = data.get("odoo_user_id")
    if not isinstance(got_uid, int) or isinstance(got_uid, bool) or got_uid <= 0:
        raise OdooSsoError(
            status.HTTP_401_UNAUTHORIZED,
            "invalid_odoo_user_id",
            "Geçersiz Odoo kullanıcı kimliği.",
        )

    return {
        "odoo_instance_uuid": data["odoo_instance_uuid"],
        "odoo_db": data["odoo_db"],
        "odoo_user_id": got_uid,
        "odoo_session_hash": str(data.get("odoo_session_hash") or "")[:128] or None,
        "odoo_login": str(data.get("odoo_login") or "")[:255],
        "odoo_name": str(data.get("odoo_name") or "")[:255],
    }


def check_odoo_user_liveness(odoo_user_id: int, *, odoo_session_hash: str | None = None) -> bool:
    """Verify with Odoo that the mapped user is still active, has NanoGLP access, and session is not logged out."""
    url = _derive_odoo_backchannel_url(settings.ODOO_SSO_SESSION_CHECK_URL, "/nanoglp/sso/session-check")
    payload = {"odoo_user_id": int(odoo_user_id)}
    if odoo_session_hash:
        payload["odoo_session_hash"] = str(odoo_session_hash).strip()[:128]
    data = _signed_odoo_post(url, payload, canonical_path="/nanoglp/sso/session-check", timeout_override=2.5)
    return data.get("active") is True


def fetch_odoo_users_directory(query: str = "", limit: int = 50, odoo_user_id: int | None = None) -> list[dict]:
    directory_url = _derive_odoo_backchannel_url(settings.ODOO_SSO_DIRECTORY_URL, "/nanoglp/sso/users")
    payload = {
        "query": (query or "").strip()[:120],
        "limit": max(1, min(int(limit or 50), 200)),
    }
    if odoo_user_id is not None:
        payload["odoo_user_id"] = int(odoo_user_id)

    data = _signed_odoo_post(directory_url, payload, canonical_path="/nanoglp/sso/users")
    raw_users = data.get("users")
    if not isinstance(raw_users, list):
        return []

    cleaned: list[dict] = []
    for item in raw_users:
        if not isinstance(item, dict):
            continue
        uid = item.get("odoo_user_id")
        if not isinstance(uid, int) or isinstance(uid, bool) or uid <= 0:
            continue
        cleaned.append({
            "odoo_user_id": uid,
            "odoo_name": str(item.get("odoo_name") or "")[:255],
            "odoo_login": str(item.get("odoo_login") or "")[:255],
            "odoo_email": (str(item.get("odoo_email") or "").strip() or None),
            "has_nanoglp_access": bool(item.get("has_nanoglp_access")),
            "odoo_instance_uuid": data["odoo_instance_uuid"],
            "odoo_db": data["odoo_db"],
        })
    return cleaned


def sync_odoo_user_access(odoo_user_id: int, grant_access: bool) -> dict:
    sync_url = _derive_odoo_backchannel_url(settings.ODOO_SSO_ACCESS_SYNC_URL, "/nanoglp/sso/access-sync")
    data = _signed_odoo_post(
        sync_url,
        {
            "odoo_user_id": int(odoo_user_id),
            "grant_access": bool(grant_access),
        },
        canonical_path="/nanoglp/sso/access-sync",
    )
    return {
        "synced": bool(data.get("synced")),
        "odoo_user_id": int(data.get("odoo_user_id") or odoo_user_id),
        "has_nanoglp_access": bool(data.get("has_nanoglp_access")),
    }


def supersede_pending_access_syncs(db: Session, odoo_user_id: int, *, reason: str = "superseded_by_newer_change") -> int:
    """Cancel older pending outbox sync entries for an Odoo user when newer authoritative state exists."""
    return (
        db.query(SsoSyncOutbox)
        .filter(
            SsoSyncOutbox.odoo_user_id == int(odoo_user_id),
            SsoSyncOutbox.status == "pending",
        )
        .update(
            {SsoSyncOutbox.status: "superseded", SsoSyncOutbox.last_error: reason[:255]},
            synchronize_session=False,
        )
    )


def enqueue_access_sync_retry(
    db: Session,
    odoo_user_id: int,
    grant_access: bool,
    *,
    glp_user_id: int | None = None,
    error_text: str = "",
) -> SsoSyncOutbox:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    supersede_pending_access_syncs(db, odoo_user_id, reason="superseded_by_newer_enqueue")
    row = SsoSyncOutbox(
        odoo_user_id=int(odoo_user_id),
        grant_access=bool(grant_access),
        glp_user_id=glp_user_id,
        status="pending",
        attempts=1,
        next_retry_at=now + timedelta(seconds=30),
        last_error=(error_text or "")[:255],
    )
    db.add(row)
    return row


def _authoritative_odoo_access_state(db: Session, odoo_user_id: int) -> bool:
    expected_uuid = (settings.ODOO_SSO_EXPECTED_INSTANCE_UUID or "").strip()
    expected_db = (settings.ODOO_SSO_EXPECTED_DB or "").strip()
    return (
        db.query(User.id)
        .filter(
            User.odoo_instance_uuid == expected_uuid,
            User.odoo_db == expected_db,
            User.odoo_user_id == int(odoo_user_id),
            User.is_active.is_(True),
            User.sso_enabled.is_(True),
        )
        .first()
        is not None
    )


def process_sso_sync_outbox(db: Session, limit: int = 25) -> int:
    if not is_odoo_sso_configured():
        return 0
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    pending = (
        db.query(SsoSyncOutbox)
        .filter(SsoSyncOutbox.status == "pending", SsoSyncOutbox.next_retry_at <= now)
        .order_by(SsoSyncOutbox.id.asc())
        .limit(limit)
        .all()
    )
    sent_count = 0
    for row in pending:
        # Gecikmiş eski bir outbox mesajı güncel yetkili durumu asla geriye çeviremez.
        desired_access = _authoritative_odoo_access_state(db, row.odoo_user_id)
        if bool(row.grant_access) != desired_access:
            row.status = "superseded"
            row.last_error = "stale_superseded_by_authoritative_state"
            db.add(
                AuditLog(
                    user_id=row.glp_user_id,
                    entity_name="User",
                    entity_id=row.glp_user_id or 0,
                    action="ODOO_ACCESS_SYNC_SUPERSEDED",
                    new_values={
                        "odoo_user_id": row.odoo_user_id,
                        "stale_grant_access": bool(row.grant_access),
                        "authoritative_grant_access": desired_access,
                    },
                    reason=f"Gecikmiş Odoo erişim senkronizasyonu (Odoo #{row.odoo_user_id}) güncel yetki durumuyla çeliştiği için atlandı.",
                )
            )
            continue
        try:
            sync_odoo_user_access(row.odoo_user_id, grant_access=bool(row.grant_access))
            row.status = "sent"
            row.last_error = None
            db.add(
                AuditLog(
                    user_id=row.glp_user_id,
                    entity_name="User",
                    entity_id=row.glp_user_id or 0,
                    action="ODOO_ACCESS_SYNC_RETRIED_OK",
                    new_values={"odoo_user_id": row.odoo_user_id, "grant_access": bool(row.grant_access)},
                    reason=f"Bekleyen Odoo erişim senkronizasyonu (Odoo #{row.odoo_user_id}) başarıyla tamamlandı.",
                )
            )
            sent_count += 1
        except OdooSsoError as exc:
            row.attempts = int(row.attempts or 0) + 1
            row.last_error = exc.error_code[:255]
            if row.attempts >= 20:
                row.status = "dead"
            else:
                backoff = min(3600, 30 * (2 ** min(row.attempts - 1, 7)))
                row.next_retry_at = now + timedelta(seconds=backoff)
    if pending:
        db.commit()
    return sent_count


def find_mapped_user(
    db: Session,
    odoo_instance_uuid: str,
    odoo_db: str,
    odoo_user_id: int,
) -> User | None:
    matches = (
        db.query(User)
        .filter(
            User.odoo_instance_uuid == odoo_instance_uuid,
            User.odoo_db == odoo_db,
            User.odoo_user_id == odoo_user_id,
        )
        .limit(2)
        .all()
    )
    return matches[0] if len(matches) == 1 else None


def create_sso_session(db: Session, user: User, identity: dict, ttl_minutes: int) -> SsoSession:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    session_row = SsoSession(
        id=str(uuid4()),
        user_id=user.id,
        odoo_instance_uuid=identity["odoo_instance_uuid"],
        odoo_db=identity["odoo_db"],
        odoo_user_id=identity["odoo_user_id"],
        odoo_session_hash=identity.get("odoo_session_hash"),
        created_at=now,
        expires_at=now + timedelta(minutes=int(ttl_minutes)),
        last_verified_at=now,
    )
    db.add(session_row)
    return session_row


def bump_user_token_version(user: User) -> int:
    next_version = int(getattr(user, "token_version", None) or 1) + 1
    user.token_version = next_version
    return next_version


def close_open_activity_sessions(db: Session, user_id: int) -> int:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return (
        db.query(UserActivitySession)
        .filter(
            UserActivitySession.user_id == user_id,
            UserActivitySession.logged_out_at.is_(None),
        )
        .update({UserActivitySession.logged_out_at: now}, synchronize_session=False)
    )


def revoke_single_sso_session(db: Session, session_id: str, reason: str = "glp_logout") -> int:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return (
        db.query(SsoSession)
        .filter(SsoSession.id == session_id, SsoSession.revoked_at.is_(None))
        .update(
            {SsoSession.revoked_at: now, SsoSession.revoked_reason: reason[:128]},
            synchronize_session=False,
        )
    )


def revoke_by_odoo_session_hash(
    db: Session,
    user: User,
    odoo_session_hash: str,
    *,
    reason: str,
    request=None,
) -> int:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    revoked_count = (
        db.query(SsoSession)
        .filter(
            SsoSession.user_id == user.id,
            SsoSession.odoo_session_hash == odoo_session_hash,
            SsoSession.revoked_at.is_(None),
        )
        .update(
            {SsoSession.revoked_at: now, SsoSession.revoked_reason: "odoo_logout"},
            synchronize_session=False,
        )
    )
    if request is not None:
        record_access(db, request, "LOGOUT", user)
    db.add(
        AuditLog(
            user_id=user.id,
            entity_name="User",
            entity_id=user.id,
            action="SSO_SESSION_REVOKED",
            new_values={
                "username": user.username,
                "scope": "single_odoo_session",
                "revoked_sso_sessions": revoked_count,
            },
            reason=reason,
        )
    )
    return revoked_count


def revoke_sessions_before(
    db: Session,
    user: User,
    occurred_dt: datetime,
    *,
    reason: str,
    audit_action: str = "SSO_STALE_REVOKE_SCOPED",
    request=None,
) -> int:
    """Revoke only SSO sessions created at or before occurred_dt (protects newer sessions from delayed outbox messages)."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    revoked_count = (
        db.query(SsoSession)
        .filter(
            SsoSession.user_id == user.id,
            SsoSession.revoked_at.is_(None),
            SsoSession.created_at <= occurred_dt,
        )
        .update(
            {SsoSession.revoked_at: now, SsoSession.revoked_reason: audit_action[:128]},
            synchronize_session=False,
        )
    )
    if request is not None and revoked_count > 0:
        record_access(db, request, "LOGOUT", user)
    db.add(
        AuditLog(
            user_id=user.id,
            entity_name="User",
            entity_id=user.id,
            action=audit_action,
            new_values={
                "username": user.username,
                "scope": "sessions_before_occurred_at",
                "occurred_at": occurred_dt.isoformat(),
                "revoked_sso_sessions": revoked_count,
            },
            reason=reason,
        )
    )
    return revoked_count


def revoke_user_sessions(
    db: Session,
    user: User,
    *,
    reason: str,
    audit_action: str = "SSO_SESSION_REVOKED",
    actor_user_id: int | None = None,
    request=None,
    details: dict | None = None,
) -> int:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    new_tv = bump_user_token_version(user)
    revoked_sso = (
        db.query(SsoSession)
        .filter(SsoSession.user_id == user.id, SsoSession.revoked_at.is_(None))
        .update(
            {SsoSession.revoked_at: now, SsoSession.revoked_reason: audit_action[:128]},
            synchronize_session=False,
        )
    )
    closed_count = close_open_activity_sessions(db, user.id)
    if request is not None:
        record_access(db, request, "LOGOUT", user)
    db.add(
        AuditLog(
            user_id=actor_user_id if actor_user_id is not None else user.id,
            entity_name="User",
            entity_id=user.id,
            action=audit_action,
            new_values={
                "username": user.username,
                "token_version": new_tv,
                "revoked_sso_sessions": revoked_sso,
                "closed_activity_sessions": closed_count,
                **(details or {}),
            },
            reason=reason,
        )
    )
    return new_tv
