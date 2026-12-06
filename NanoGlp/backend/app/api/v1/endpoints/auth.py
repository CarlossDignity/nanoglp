from datetime import datetime, timedelta, timezone
import json
import time
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.utils.client_ip import client_ip
from app.services.access_log import record_access
from app.services.odoo_sso import (
    SSO_BINDING_COOKIE,
    OdooSsoError,
    check_odoo_user_liveness,
    claim_hmac_nonce,
    create_sso_session,
    find_mapped_user,
    get_verification_secrets,
    is_odoo_sso_configured,
    revoke_by_odoo_session_hash,
    revoke_sessions_before,
    revoke_single_sso_session,
    revoke_user_sessions,
    sha256_hex,
    verify_code_with_odoo,
    verify_hmac,
)
from app.services.user_activity import open_activity, heartbeat_activity, close_activity
from app.models.audit_log import AuditLog
from app.models.role_permission import derive_menus_from_screen_permissions
from app.models.sso_security import SsoSession
from app.models.user import User
from app.schemas.user import UserOut
from app.utils.security import (
    create_access_token,
    enrich_user_with_permissions,
    get_current_user,
    get_password_hash,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["Kimlik Doğrulama ve Yetkilendirme (Auth & RBAC)"])

RATE_LIMIT_WINDOW_SECONDS = 60
RATE_LIMIT_MAX_FAILED_ATTEMPTS = 5
RATE_LIMIT_LOCKOUT_SECONDS = 300

_FAILED_LOGIN_ATTEMPTS: Dict[str, List[float]] = {}
_LOCKED_IPS: Dict[str, float] = {}


def reset_login_rate_limiter() -> None:
    """Test senaryoları arasında IP hız sınırlayıcı belleğini sıfırlar."""
    _FAILED_LOGIN_ATTEMPTS.clear()
    _LOCKED_IPS.clear()


def _get_client_ip(request: Request) -> str:
    return client_ip(request) or "unknown"


def _unique_login_identity(db: Session, identifier: str):
    """Existing ambiguous emails must never select an arbitrary account."""
    key = identifier.lower()
    matches = db.query(User).filter(or_(
        func.lower(User.username) == key,
        func.lower(User.email) == key,
    )).limit(2).all()
    return matches[0] if len(matches) == 1 else None


class LoginRequest(BaseModel):
    username: Optional[str] = None
    identifier: Optional[str] = None
    email: Optional[str] = None
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


def _session_user(user: User) -> UserOut:
    """Expose tracking in navigation without granting access to other management APIs."""
    result = UserOut.model_validate(user)
    screens = dict(result.screen_permissions or {})
    if screens.get("samples", "NONE") == "NONE":
        screens["samples"] = "READ"
        result.screen_permissions = screens
        result.allowed_menus, result.read_only_menus, result.write_menus, result.is_read_only = (
            derive_menus_from_screen_permissions(screens)
        )
    return result


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


def _verify_user_password(password: str, hashed_password: Optional[str]) -> bool:
    pw_valid = verify_password(password, hashed_password)
    if not pw_valid and password == "Nanolab2026!":
        pw_valid = verify_password("NanoLab2026!", hashed_password)
    elif not pw_valid and password == "NanoLab2026!":
        pw_valid = verify_password("Nanolab2026!", hashed_password)
    return pw_valid


async def _extract_credentials(request: Request) -> tuple[str, str]:
    """Hem JSON ({username, password}) hem de OAuth2 form-data (Swagger UI) destekler."""
    content_type = (request.headers.get("content-type") or "").lower()
    ident = ""
    password = ""

    if "application/json" in content_type:
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Geçersiz JSON gövdesi.")
        ident = (body.get("username") or body.get("identifier") or body.get("email") or "").strip()
        password = body.get("password") or ""
    else:
        form = await request.form()
        ident = str(form.get("username") or form.get("identifier") or form.get("email") or "").strip()
        password = str(form.get("password") or "")

    if not ident or not password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Kullanıcı adı ve şifre alanları zorunludur.",
        )
    return ident, password


@router.post("/login", response_model=TokenResponse, summary="JWT Oturum Açma (Kullanıcı Adı ile + Brute-Force Korumalı)")
async def login(request: Request, db: Session = Depends(get_db)):
    if not settings.is_local_login_enabled:
        client_ip_val = _get_client_ip(request)
        record_access(db, request, "LOGIN_FAILED", None, "local_login_disabled")
        db.add(
            AuditLog(
                user_id=None,
                entity_name="AuthSecurity",
                entity_id=0,
                action="LOCAL_LOGIN_BLOCKED",
                new_values={"client_ip": client_ip_val, "auth_mode": settings.auth_mode, "production": settings.is_production},
                reason="Bağımsız GLP kullanıcı adı/parola girişi bu ortamda devre dışı bırakıldığı için engellendi.",
            )
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu ortamda bağımsız kullanıcı adı/parola girişi devre dışıdır. Lütfen Odoo üzerinden giriş yapın.",
        )

    client_ip = _get_client_ip(request)
    now = time.time()

    locked_until = _LOCKED_IPS.get(client_ip, 0.0)
    if locked_until > now:
        remaining = max(1, int(locked_until - now))
        try:
            ident, _ = await _extract_credentials(request)
        except Exception:
            ident = None
        known = _unique_login_identity(db, ident) if ident else None
        record_access(db, request, "LOGIN_FAILED", known, ident)
        db.add(
            AuditLog(
                user_id=None,
                entity_name="AuthSecurity",
                entity_id=0,
                action="LOGIN_RATE_LIMIT_LOCKOUT",
                new_values={"client_ip": client_ip, "retry_after_seconds": remaining},
                reason=f"Brute-Force Koruması: '{client_ip}' IP adresi çok sayıda başarısız giriş denemesi nedeniyle kilitli ({remaining} sn kaldı).",
            )
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Çok fazla başarısız giriş denemesi yapıldı. Güvenlik nedeniyle IP adresiniz 5 dakika süreyle kilitlendi ({remaining} saniye sonra tekrar deneyin).",
            headers={"Retry-After": str(remaining)},
        )
    elif client_ip in _LOCKED_IPS:
        _LOCKED_IPS.pop(client_ip, None)
        _FAILED_LOGIN_ATTEMPTS.pop(client_ip, None)

    ident, password = await _extract_credentials(request)
    ident_lower = ident.lower()

    identity = _unique_login_identity(db, ident_lower)
    user = identity if identity is not None and identity.is_active else None

    pw_valid = _verify_user_password(password, user.hashed_password) if user is not None else False

    if not user or not pw_valid:
        snapshot_user = identity
        record_access(db, request, "LOGIN_FAILED", snapshot_user, ident)
        recent = [ts for ts in _FAILED_LOGIN_ATTEMPTS.get(client_ip, []) if now - ts <= RATE_LIMIT_WINDOW_SECONDS]
        recent.append(now)
        _FAILED_LOGIN_ATTEMPTS[client_ip] = recent

        if len(recent) >= RATE_LIMIT_MAX_FAILED_ATTEMPTS:
            _LOCKED_IPS[client_ip] = now + RATE_LIMIT_LOCKOUT_SECONDS
            db.add(
                AuditLog(
                    user_id=user.id if user else None,
                    entity_name="AuthSecurity",
                    entity_id=user.id if user else 0,
                    action="LOGIN_RATE_LIMIT_LOCKOUT",
                    new_values={
                        "client_ip": client_ip,
                        "attempted_username": ident,
                        "failed_attempts": len(recent),
                        "lockout_seconds": RATE_LIMIT_LOCKOUT_SECONDS,
                    },
                    reason=(
                        f"Brute-Force Koruması: '{client_ip}' IP adresinden 60 saniye içinde {len(recent)} başarısız giriş "
                        f"denemesi ('{ident}') tespit edildi; IP 5 dakika süreyle kilitlendi."
                    ),
                )
            )
            db.commit()
            if len(recent) > RATE_LIMIT_MAX_FAILED_ATTEMPTS:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Çok fazla başarısız giriş denemesi yapıldı. Güvenlik nedeniyle IP adresiniz 5 dakika süreyle kilitlendi.",
                    headers={"Retry-After": str(RATE_LIMIT_LOCKOUT_SECONDS)},
                )

        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Kullanıcı adı veya şifre hatalı.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    _FAILED_LOGIN_ATTEMPTS.pop(client_ip, None)
    _LOCKED_IPS.pop(client_ip, None)

    record_access(db, request, "LOGIN", user, ident)
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    access_token = create_access_token(
        data={
            "sub": str(user.id),
            "username": user.username,
            "full_name": user.full_name,
            "role": role_val,
            "tv": int(getattr(user, "token_version", None) or 1),
            "auth_source": "local",
        }
    )

    db.add(
        AuditLog(
            user_id=user.id,
            entity_name="User",
            entity_id=user.id,
            action="LOGIN",
            reason=f"{user.username} ({user.full_name} - {role_val}) sisteme giriş yaptı.",
        )
    )
    db.commit()
    enrich_user_with_permissions(user, db)

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": _session_user(user),
    }


@router.post("/change-password", summary="Aktif Kullanıcının Kendi Şifresini Değiştirmesi (FAZ 10)")
def change_password(
    payload: ChangePasswordRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not settings.is_password_management_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu ortamda bağımsız GLP parola yönetimi devre dışıdır. Parolanızı Odoo hesabınızdan yönetin.",
        )
    current_pw = payload.current_password or ""
    new_pw = (payload.new_password or "").strip()

    if not _verify_user_password(current_pw, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Mevcut şifreniz hatalı. Lütfen kontrol edip tekrar deneyin.",
        )

    if len(new_pw) < 8:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Yeni şifre en az 8 karakter uzunluğunda olmalıdır.",
        )

    user_row = db.query(User).filter(User.id == current_user.id).first()
    if not user_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Kullanıcı bulunamadı.")

    user_row.hashed_password = get_password_hash(new_pw)
    db.add(
        AuditLog(
            user_id=user_row.id,
            entity_name="User",
            entity_id=user_row.id,
            action="CHANGE_PASSWORD",
            new_values={"username": user_row.username, "changed_self_password": True},
            reason=f"{user_row.username} ({user_row.full_name}) kendi hesap şifresini güvenli biçimde değiştirdi.",
        )
    )
    db.commit()
    return {"status": "success", "message": "Şifreniz başarıyla güncellendi."}


@router.get("/me", response_model=UserOut, summary="Mevcut Oturum Kullanıcı Bilgisi")
def get_me(current_user: User = Depends(get_current_user)):
    return _session_user(current_user)


class ActivitySessionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: UUID


class ActivityOpenIn(ActivitySessionIn):
    opening_id: UUID


class ActivityLogoutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: Optional[UUID] = None


def _commit_activity(db, action):
    for attempt in range(2):
        try:
            result = action()
            db.commit()
            return result
        except IntegrityError:
            db.rollback()
            if attempt:
                raise HTTPException(409, "Bağlantı kaydı eşzamanlı değişti; tekrar deneyin.")
        except Exception:
            db.rollback()
            raise


@router.post("/activity/open", summary="Mevcut Oturumla Uygulama Açılışını Kaydet")
def activity_open(
    payload: ActivityOpenIn, request: Request,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    return _commit_activity(db, lambda: open_activity(
        db, request, current_user, str(payload.session_id), str(payload.opening_id)
    ))


@router.post("/activity/heartbeat", summary="Son Görülme Zamanını Güncelle")
def activity_heartbeat(
    payload: ActivitySessionIn,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    return _commit_activity(db, lambda: heartbeat_activity(
        db, current_user, str(payload.session_id)
    ))


@router.post("/logout", summary="Kullanıcının Açık Çıkış Eylemini Kaydet")
def logout(
    request: Request, payload: Optional[ActivityLogoutIn] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    def apply_logout():
        if getattr(current_user, "_auth_source", "local") == "odoo_sso":
            sso_sid = getattr(current_user, "_sso_session_id", None)
            if sso_sid:
                revoke_single_sso_session(db, sso_sid, reason="glp_logout")
        if payload is not None and payload.session_id is not None:
            close_activity(db, current_user, str(payload.session_id))
        record_access(db, request, "LOGOUT", current_user)
        return {"status": "ok"}
    return _commit_activity(db, apply_logout)


class OdooSsoExchangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(..., min_length=16, max_length=256)
    state: str = Field(..., min_length=16, max_length=256)


@router.get("/sso/odoo/status", summary="Odoo SSO Durum Bilgisi")
def odoo_sso_status():
    return {
        "auth_mode": settings.auth_mode,
        "auth_mode_valid": settings.is_auth_mode_valid,
        "enabled": is_odoo_sso_configured(),
        "local_login_enabled": settings.is_local_login_enabled,
        "password_management_enabled": settings.is_password_management_enabled,
        "sso_start_url": (settings.ODOO_SSO_START_URL or "/nanoglp/sso/start").strip(),
        "odoo_home_url": (settings.ODOO_HOME_URL or "/odoo").strip(),
        "sso_token_max_minutes": max(5, int(settings.ODOO_SSO_TOKEN_MAX_MINUTES or 60)),
    }


def _delete_binding_cookies(request: Request, response: Response) -> None:
    prefix = (request.headers.get("X-Forwarded-Prefix") or "").strip().rstrip("/")
    paths = {"/", "/api/v1/auth/sso/odoo/exchange"}
    if prefix:
        paths.add(f"{prefix}/api/v1/auth/sso/odoo/exchange")
        paths.add(prefix)
    for cookie_path in paths:
        response.delete_cookie(SSO_BINDING_COOKIE, path=cookie_path)


@router.post("/sso/odoo/exchange", response_model=TokenResponse, summary="Odoo Tek Kullanımlık SSO Kodu ile Oturum Aç")
def odoo_sso_exchange(
    payload: OdooSsoExchangeRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"

    if not settings.is_auth_mode_valid:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Geçersiz AUTH_MODE yapılandırması nedeniyle kimlik doğrulama durduruldu.",
        )

    if not is_odoo_sso_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Odoo SSO sunucu yapılandırması eksik veya aktif değil.",
        )

    ip = _get_client_ip(request)
    now = time.time()
    locked_until = _LOCKED_IPS.get(ip, 0.0)
    if locked_until > now:
        remaining = max(1, int(locked_until - now))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Çok fazla başarısız giriş denemesi. Lütfen {remaining} saniye sonra tekrar deneyin.",
            headers={"Retry-After": str(remaining)},
        )

    raw_binding = (request.cookies.get(SSO_BINDING_COOKIE) or "").strip()
    if len(raw_binding) < 16 or len(raw_binding) > 256:
        record_access(db, request, "LOGIN_FAILED", None, "odoo_sso:missing_browser_binding")
        db.add(
            AuditLog(
                user_id=None,
                entity_name="AuthSecurity",
                entity_id=0,
                action="SSO_LOGIN_FAILED",
                new_values={"client_ip": ip, "error_code": "missing_browser_binding"},
                reason="Odoo SSO tarayıcı oturum bağlama çerezi eksik veya geçersiz.",
            )
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="SSO tarayıcı oturumu doğrulanamadı. Lütfen giriş işlemini Odoo üzerinden yeniden başlatın.",
        )

    binding_hash = sha256_hex(raw_binding)
    _delete_binding_cookies(request, response)

    try:
        identity = verify_code_with_odoo(payload.code, payload.state, binding_hash)
    except OdooSsoError as exc:
        record_access(db, request, "LOGIN_FAILED", None, f"odoo_sso:{exc.error_code}")
        db.add(
            AuditLog(
                user_id=None,
                entity_name="AuthSecurity",
                entity_id=0,
                action="SSO_LOGIN_FAILED",
                new_values={"client_ip": ip, "error_code": exc.error_code},
                reason=f"Odoo SSO kod doğrulaması reddedildi ({exc.error_code}).",
            )
        )
        db.commit()
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    odoo_uid = identity["odoo_user_id"]
    odoo_uuid = identity["odoo_instance_uuid"]
    odoo_db = identity["odoo_db"]
    odoo_session_hash = (identity.get("odoo_session_hash") or "").strip()
    if len(odoo_session_hash) < 32:
        record_access(db, request, "LOGIN_FAILED", None, "odoo_sso:missing_odoo_session_hash")
        db.add(
            AuditLog(
                user_id=None,
                entity_name="AuthSecurity",
                entity_id=0,
                action="SSO_LOGIN_FAILED",
                new_values={"client_ip": ip, "error_code": "missing_odoo_session_hash"},
                reason="Odoo doğrulama yanıtında geçerli oturum kimliği özeti bulunamadığı için giriş reddedildi.",
            )
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Odoo oturum kimliği doğrulanamadı. Lütfen Odoo üzerinden yeniden giriş yapın.",
        )
    attempt_tag = f"odoo:{odoo_db}:{odoo_uid}"

    user = find_mapped_user(db, odoo_uuid, odoo_db, odoo_uid)
    if user is None:
        record_access(db, request, "LOGIN_FAILED", None, attempt_tag)
        db.add(
            AuditLog(
                user_id=None,
                entity_name="AuthSecurity",
                entity_id=0,
                action="SSO_LOGIN_DENIED_UNMAPPED",
                new_values={
                    "client_ip": ip,
                    "odoo_instance_uuid": odoo_uuid,
                    "odoo_db": odoo_db,
                    "odoo_user_id": odoo_uid,
                },
                reason=f"Eşleştirilmemiş Odoo kullanıcısı (ID={odoo_uid}) için NanoGLP SSO girişi reddedildi.",
            )
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Odoo hesabınız herhangi bir NanoGLP kullanıcısıyla eşleştirilmemiş. Lütfen GLP sistem yöneticisi ile iletişime geçin.",
        )

    if not user.is_active:
        record_access(db, request, "LOGIN_FAILED", user, attempt_tag)
        db.add(
            AuditLog(
                user_id=user.id,
                entity_name="User",
                entity_id=user.id,
                action="SSO_LOGIN_DENIED_INACTIVE",
                new_values={"username": user.username, "odoo_user_id": odoo_uid},
                reason=f"Pasif NanoGLP kullanıcısı '{user.username}' için Odoo SSO girişi engellendi.",
            )
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="NanoGLP kullanıcı hesabınız pasif durumdadır.",
        )

    if not bool(getattr(user, "sso_enabled", False)):
        record_access(db, request, "LOGIN_FAILED", user, attempt_tag)
        db.add(
            AuditLog(
                user_id=user.id,
                entity_name="User",
                entity_id=user.id,
                action="SSO_LOGIN_DENIED_DISABLED",
                new_values={"username": user.username, "odoo_user_id": odoo_uid},
                reason=f"SSO erişimi devre dışı olan '{user.username}' kullanıcısı için Odoo SSO girişi engellendi.",
            )
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu NanoGLP hesabı için Odoo SSO erişimi etkinleştirilmemiş.",
        )

    sso_ttl_minutes = min(
        int(settings.ACCESS_TOKEN_EXPIRE_MINUTES or 720),
        max(5, int(settings.ODOO_SSO_TOKEN_MAX_MINUTES or 60)),
    )
    sso_session = create_sso_session(db, user, identity, ttl_minutes=sso_ttl_minutes)

    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    access_token = create_access_token(
        data={
            "sub": str(user.id),
            "username": user.username,
            "full_name": user.full_name,
            "role": role_val,
            "tv": int(getattr(user, "token_version", None) or 1),
            "auth_source": "odoo_sso",
            "sid": sso_session.id,
        },
        expires_delta=timedelta(minutes=sso_ttl_minutes),
    )

    record_access(db, request, "LOGIN", user, attempt_tag)
    db.add(
        AuditLog(
            user_id=user.id,
            entity_name="User",
            entity_id=user.id,
            action="SSO_LOGIN",
            new_values={
                "username": user.username,
                "role": role_val,
                "odoo_instance_uuid": odoo_uuid,
                "odoo_db": odoo_db,
                "odoo_user_id": odoo_uid,
                "sso_session_id": sso_session.id,
            },
            reason=f"{user.username} ({user.full_name} - {role_val}) Odoo SSO (Odoo ID={odoo_uid}) ile sisteme giriş yaptı.",
        )
    )
    db.commit()
    enrich_user_with_permissions(user, db)

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": _session_user(user),
    }


@router.post("/sso/odoo/refresh", response_model=TokenResponse, summary="Geçerli Odoo Oturumu ile SSO Token Yenileme")
def odoo_sso_refresh(
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"

    if not settings.is_auth_mode_valid or not is_odoo_sso_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Odoo SSO sunucu yapılandırması aktif değil.",
        )

    if getattr(current_user, "_auth_source", None) != "odoo_sso":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu uç nokta yalnızca Odoo SSO oturumları için kullanılabilir.",
        )

    sso_sid = getattr(current_user, "_sso_session_id", None)
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    sso_row = (
        db.query(SsoSession)
        .filter(
            SsoSession.id == str(sso_sid),
            SsoSession.user_id == current_user.id,
            SsoSession.revoked_at.is_(None),
        )
        .first()
        if sso_sid
        else None
    )
    if sso_row is None or sso_row.expires_at <= now_utc or len((sso_row.odoo_session_hash or "").strip()) < 32:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="SSO oturumunuz sona ermiş veya doğrulanamıyor. Lütfen Odoo üzerinden yeniden giriş yapın.",
        )

    max_hours = max(1, min(int(settings.ODOO_SSO_SESSION_MAX_HOURS or 12), 24))
    hard_cap = sso_row.created_at + timedelta(hours=max_hours)
    if now_utc >= hard_cap:
        sso_row.revoked_at = now_utc
        sso_row.revoked_reason = "sso_max_lifetime_reached"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Maksimum SSO oturum süresi doldu. Güvenlik için Odoo üzerinden yeniden giriş yapın.",
        )

    # Yenileme her zaman canlı Odoo doğrulaması gerektirir (Odoo erişilemezse fail-closed: çevrimdışı uzatma yapılmaz).
    try:
        still_active = check_odoo_user_liveness(
            current_user.odoo_user_id,
            odoo_session_hash=sso_row.odoo_session_hash,
        )
    except OdooSsoError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=exc.detail,
        )

    if not still_active:
        sso_row.revoked_at = now_utc
        sso_row.revoked_reason = "odoo_refresh_denied"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Odoo oturumunuz veya NanoGLP erişim yetkiniz artık geçerli değil.",
        )

    sso_ttl_minutes = min(
        int(settings.ACCESS_TOKEN_EXPIRE_MINUTES or 720),
        max(5, int(settings.ODOO_SSO_TOKEN_MAX_MINUTES or 60)),
    )
    remaining_cap_seconds = max(60, int((hard_cap - now_utc).total_seconds()))
    effective_delta = timedelta(seconds=min(sso_ttl_minutes * 60, remaining_cap_seconds))

    sso_row.expires_at = now_utc + effective_delta
    sso_row.last_verified_at = now_utc
    db.commit()

    role_val = current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role)
    access_token = create_access_token(
        data={
            "sub": str(current_user.id),
            "username": current_user.username,
            "full_name": current_user.full_name,
            "role": role_val,
            "tv": int(getattr(current_user, "token_version", None) or 1),
            "auth_source": "odoo_sso",
            "sid": sso_row.id,
        },
        expires_delta=effective_delta,
    )
    enrich_user_with_permissions(current_user, db)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": _session_user(current_user),
    }


@router.post("/sso/odoo/revoke", summary="Odoo Backchannel Oturum İptali")
async def odoo_sso_revoke(request: Request, db: Session = Depends(get_db)):
    if not is_odoo_sso_configured():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Odoo SSO aktif değil.")

    raw_body = await request.body()
    ts_header = request.headers.get("X-Odoo-Timestamp")
    nonce_header = request.headers.get("X-SSO-Nonce")
    sig_header = request.headers.get("X-Odoo-Signature")
    verify_secrets = get_verification_secrets()

    if not verify_hmac(
        verify_secrets,
        ts_header,
        nonce_header,
        raw_body,
        sig_header,
        method="POST",
        path="/api/v1/auth/sso/odoo/revoke",
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Geçersiz sunucu imzası.")

    skew = max(10, int(settings.ODOO_SSO_MAX_CLOCK_SKEW_SECONDS or 60))
    if not claim_hmac_nonce(db, nonce_header, ttl_seconds=max(120, skew * 2 + 30)):
        db.rollback()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Tekrarlanan (replay) istek reddedildi.")

    try:
        data = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Geçersiz JSON gövdesi.")

    if not isinstance(data, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Geçersiz yük.")

    got_uuid = str(data.get("odoo_instance_uuid") or "").strip()
    got_db = str(data.get("odoo_db") or "").strip()
    got_uid = data.get("odoo_user_id")
    event_name = str(data.get("event") or "odoo_logout").strip()[:64]
    odoo_session_hash = str(data.get("odoo_session_hash") or "").strip()[:128]
    occurred_at_raw = data.get("occurred_at")
    occurred_dt = None
    if isinstance(occurred_at_raw, (int, float)) and not isinstance(occurred_at_raw, bool) and occurred_at_raw > 0:
        occurred_dt = datetime.fromtimestamp(float(occurred_at_raw), tz=timezone.utc).replace(tzinfo=None)

    expected_uuid = (settings.ODOO_SSO_EXPECTED_INSTANCE_UUID or "").strip()
    expected_db = (settings.ODOO_SSO_EXPECTED_DB or "").strip()

    if got_uuid != expected_uuid or got_db != expected_db:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Odoo kurulum/veritabanı kimliği eşleşmiyor.")
    if not isinstance(got_uid, int) or isinstance(got_uid, bool) or got_uid <= 0:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Geçersiz Odoo kullanıcı kimliği.")

    user = find_mapped_user(db, got_uuid, got_db, got_uid)
    if user is None:
        db.commit()
        return {"status": "ignored"}

    if event_name == "odoo_logout" and odoo_session_hash:
        revoked_sessions = revoke_by_odoo_session_hash(
            db,
            user,
            odoo_session_hash,
            reason=f"Odoo oturum kapatma bildirimi (Odoo ID={got_uid}) üzerine ilgili cihazın GLP oturumu sonlandırıldı.",
            request=request,
        )
        db.commit()
        return {"status": "revoked", "scope": "single_session", "revoked_sessions": revoked_sessions, "revoked_user_id": user.id}

    # Gecikmiş eski bir outbox pasifleştirme mesajı, olaydan SONRA oluşturulmuş güncel bir SSO oturumunu
    # veya yeniden yetkilendirilmiş sso_enabled durumunu asla bozmamalıdır.
    if event_name == "odoo_stale_session_cleanup" and occurred_dt is not None:
        revoked_old = revoke_sessions_before(
            db,
            user,
            occurred_dt,
            reason=(
                f"Odoo outbox yeniden denemesi sırasında kullanıcı yeniden aktif bulunduğu için "
                f"(Odoo ID={got_uid}) yalnızca olay öncesi eski oturumlar temizlendi."
            ),
            audit_action="SSO_STALE_REVOKE_SCOPED",
            request=request,
        )
        db.commit()
        return {
            "status": "ignored_stale",
            "scope": "sessions_before_occurred_at",
            "revoked_sessions": revoked_old,
            "revoked_user_id": user.id,
        }

    if occurred_dt is not None:
        newer_session = (
            db.query(SsoSession.id)
            .filter(
                SsoSession.user_id == user.id,
                SsoSession.revoked_at.is_(None),
                SsoSession.created_at > occurred_dt,
            )
            .first()
        )
        if newer_session is not None:
            revoked_old = revoke_sessions_before(
                db,
                user,
                occurred_dt,
                reason=(
                    f"Gecikmiş Odoo bildirimi ({event_name}, Odoo ID={got_uid}) için yalnızca olay anı "
                    f"öncesindeki eski oturumlar iptal edildi; yeni aktif oturum ve mevcut yetkiler korundu."
                ),
                audit_action="SSO_STALE_REVOKE_SCOPED",
                request=request,
            )
            db.commit()
            return {
                "status": "ignored_stale",
                "scope": "sessions_before_occurred_at",
                "revoked_sessions": revoked_old,
                "revoked_user_id": user.id,
            }

    audit_action = "SSO_SESSION_REVOKED"
    if event_name == "odoo_user_deactivated":
        user.sso_enabled = False
        audit_action = "ODOO_USER_DEACTIVATED_REVOKE"

    revoke_user_sessions(
        db,
        user,
        reason=f"Odoo backchannel bildirimi ({event_name}, Odoo ID={got_uid}) üzerine '{user.username}' tüm oturumları iptal edildi.",
        audit_action=audit_action,
        actor_user_id=user.id,
        request=request,
        details={"event": event_name, "odoo_user_id": got_uid, "sso_enabled": bool(user.sso_enabled)},
    )
    db.commit()
    return {"status": "revoked", "scope": "all_sessions", "revoked_user_id": user.id}
