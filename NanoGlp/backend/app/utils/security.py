from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.role_permission import (
    VALID_ACCESS_LEVELS,
    build_screen_permissions,
    derive_menus_from_screen_permissions,
    get_role_permission_map,
)
from app.models.user import User, UserRole, has_role, user_role_codes

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/login",
    auto_error=False,
)

MANAGEMENT_WRITE_ROLES = {
    UserRole.SYSADMIN,
    UserRole.TFM,
    UserRole.STUDY_DIRECTOR,
    UserRole.PLANNING_COORDINATOR,
    UserRole.ADMIN,
    "SYSADMIN",
    "TFM",
    "STUDY_DIRECTOR",
    "PLANNING_COORDINATOR",
    "ADMIN",
}

MANAGEMENT_READ_ROLES = MANAGEMENT_WRITE_ROLES | {
    UserRole.QA,
    UserRole.EXECUTIVE,
    "QA",
    "EXECUTIVE",
    "SALES",
    "TRM_KABUL",
    "TRM_ACCEPTANCE",
}

USER_ADMIN_ROLES = {
    UserRole.SYSADMIN,
    UserRole.ADMIN,
    "SYSADMIN",
    "ADMIN",
}

YIGIT_USERNAMES = {"yigit", "yigit.kadir"}


def is_yigit_kadir(user: Optional[User]) -> bool:
    """Yalnızca Sistem Proje Yöneticisi Yiğit Kadir (yigit / yigit.kadir + SYSADMIN) kontrolü."""
    if user is None:
        return False
    uname = (getattr(user, "username", "") or "").strip().lower()
    return uname in YIGIT_USERNAMES and has_role(user, "SYSADMIN")

MANAGEMENT_MENU_KEYS = {"dashboard", "samples", "upload", "planning", "personnel", "studies", "conflicts", "settings"}


def _infer_target_menu_keys(path: str) -> set[str]:
    p = (path or "").lower()
    if "/samples" in p:
        return {"samples"}
    if "/documents" in p:
        return {"upload", "samples"}
    if "/personnel" in p:
        return {"personnel"}
    if "/planning/conflicts" in p or "/conflicts" in p:
        return {"conflicts", "planning"}
    if "/planning/calibration" in p or "/restrictions" in p or "/room-capacities" in p or "/long-equipment" in p or "/equipment" in p:
        return {"settings"}
    if "/planning/steps/" in p and "/status" in p:
        return {"my_tasks", "planning", "studies"}
    if "/planning" in p:
        return {"planning", "studies", "samples"}
    if "/studies" in p:
        return {"studies", "planning", "samples"}
    if "/users" in p:
        return {"users"}
    return set()


def verify_password(plain_password: str, hashed_password: Optional[str]) -> bool:
    if not plain_password or not hashed_password:
        return False
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta if expires_delta is not None else timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def enrich_user_with_permissions(user: User, db: Session) -> User:
    """Birden fazla rolün ekran erişimini birleştirir ve kullanıcıya özel ayarı uygular."""
    levels = {"NONE": 0, "READ": 1, "WRITE": 2}
    codes = user_role_codes(user)
    perm_map = get_role_permission_map(db)
    effective_sp = build_screen_permissions(None, [], False)
    labels = []
    for code in codes:
        role = perm_map.get(code)
        if role is not None:
            labels.append(role.role_label)
            role_permissions = build_screen_permissions(role.screen_permissions, role.allowed_menus, bool(role.is_read_only))
        else:
            labels.append(code)
            default_menus = (
                ["my_tasks"]
                if code in ("TECHNICIAN", "ANALYST")
                else ["dashboard", "samples", "planning", "personnel", "studies", "conflicts"]
            )
            role_permissions = build_screen_permissions(None, default_menus, code in ("QA", "EXECUTIVE"))
        for menu, access in role_permissions.items():
            effective_sp[menu] = max(effective_sp[menu], access, key=levels.__getitem__)

    custom_sp = getattr(user, "custom_screen_permissions", None)
    if isinstance(custom_sp, dict):
        for menu, value in custom_sp.items():
            access = str(value or "").strip().upper()
            if menu in effective_sp and access in VALID_ACCESS_LEVELS:
                effective_sp[menu] = access

    if "SYSADMIN" in codes:
        effective_sp["users"] = "WRITE"

    allowed_menus, read_only_menus, write_menus, is_read_only = derive_menus_from_screen_permissions(effective_sp)
    user.role_label = " · ".join(labels)
    user.screen_permissions = effective_sp
    user.allowed_menus = allowed_menus
    user.read_only_menus = read_only_menus
    user.write_menus = write_menus
    user.is_read_only = is_read_only
    return user


def get_current_user(
    db: Session = Depends(get_db),
    token: Optional[str] = Depends(oauth2_scheme),
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Oturum açmanız gerekiyor veya kimlik doğrulama anahtarı (JWT) geçersiz.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token:
        raise credentials_exception
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        sub = payload.get("sub")
        if sub is None:
            raise credentials_exception
        user_id = int(sub)
    except (JWTError, ValueError):
        raise credentials_exception

    user = db.query(User).filter(User.id == user_id).first()
    if user is None or not user.is_active:
        raise credentials_exception

    current_tv = int(getattr(user, "token_version", None) or 1)
    token_tv = payload.get("tv")
    if token_tv is not None:
        try:
            if int(token_tv) != current_tv:
                raise credentials_exception
        except (TypeError, ValueError):
            raise credentials_exception
    elif current_tv > 1:
        raise credentials_exception

    if not settings.is_auth_mode_valid:
        raise credentials_exception

    if settings.is_odoo_only_mode and payload.get("auth_source") != "odoo_sso":
        raise credentials_exception

    if payload.get("auth_source") == "odoo_sso":
        from app.models.sso_security import SsoSession
        from app.services.odoo_sso import OdooSsoError, check_odoo_user_liveness, is_odoo_sso_configured

        if settings.is_odoo_only_mode and not is_odoo_sso_configured():
            raise credentials_exception

        if not bool(getattr(user, "sso_enabled", False)) or getattr(user, "odoo_user_id", None) is None:
            raise credentials_exception

        sso_sid = payload.get("sid")
        if not sso_sid:
            raise credentials_exception

        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        sso_row = (
            db.query(SsoSession)
            .filter(SsoSession.id == str(sso_sid), SsoSession.user_id == user.id)
            .first()
        )
        if sso_row is None or sso_row.revoked_at is not None or sso_row.expires_at <= now_utc:
            raise credentials_exception

        clean_odoo_session_hash = (sso_row.odoo_session_hash or "").strip()
        if len(clean_odoo_session_hash) < 32:
            raise credentials_exception

        if is_odoo_sso_configured():
            elapsed = (now_utc - (sso_row.last_verified_at or sso_row.created_at)).total_seconds()
            recheck_interval = max(10, int(settings.ODOO_SSO_SESSION_RECHECK_SECONDS or 300))
            outage_grace = max(recheck_interval, int(settings.ODOO_SSO_OUTAGE_GRACE_SECONDS or 900))
            if elapsed >= recheck_interval:
                try:
                    still_active = check_odoo_user_liveness(
                        user.odoo_user_id,
                        odoo_session_hash=clean_odoo_session_hash,
                    )
                except OdooSsoError:
                    if elapsed > outage_grace:
                        raise credentials_exception
                else:
                    if not still_active:
                        sso_row.revoked_at = now_utc
                        sso_row.revoked_reason = "odoo_liveness_denied"
                        db.commit()
                        raise credentials_exception
                    sso_row.last_verified_at = now_utc
                    db.commit()

        user._sso_session_id = sso_row.id

    user._auth_source = payload.get("auth_source") or "local"
    return enrich_user_with_permissions(user, db)


def require_management_read(current_user: User = Depends(get_current_user)) -> User:
    """SYSADMIN, EXECUTIVE (GM/GMY), TFM, SD, PLANNING_COORDINATOR, ADMIN ve QA (salt okunur) erişebilir; TECHNICIAN erişemez."""
    allowed_menus = set(getattr(current_user, "allowed_menus", None) or [])
    has_dynamic_mgmt_menu = bool(allowed_menus & MANAGEMENT_MENU_KEYS)

    if not has_role(current_user, *MANAGEMENT_READ_ROLES) and not has_dynamic_mgmt_menu:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu ekrana/veriye erişim yetkiniz bulunmamaktadır. Teknisyen rolü yalnızca kendi görevlerini görüntüleyebilir.",
        )
    return current_user


def require_management_write(
    current_user: User = Depends(get_current_user),
    request: Request = None,
) -> User:
    """Ekran bazlı WRITE yetkisi olan kullanıcıların kayıt oluşturmasına veya güncellemesine izin verir; READ veya NONE engellenir."""
    screen_perms = getattr(current_user, "screen_permissions", None)
    if isinstance(screen_perms, dict) and request is not None:
        target_keys = _infer_target_menu_keys(str(getattr(request.url, "path", "")))
        if target_keys:
            if any(screen_perms.get(k) == "WRITE" for k in target_keys):
                return current_user
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bu ekran için yalnızca Salt Okunur (Görüntüleme) yetkiniz bulunmaktadır veya erişiminiz kapalıdır. Kayıt değiştiremezsiniz.",
            )

    is_ro = getattr(current_user, "is_read_only", False)
    write_menus = set(getattr(current_user, "write_menus", None) or [])
    if write_menus & MANAGEMENT_MENU_KEYS:
        return current_user

    if is_ro or set(user_role_codes(current_user)) <= {"QA", "EXECUTIVE"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Salt Okunur (İzleme Modu — QA / Üst Yönetim) rolü yalnızca izleme ve rapor indirme yetkisine sahiptir. Form gönderemez ve kayıt değiştiremez.",
        )
    allowed_menus = set(getattr(current_user, "allowed_menus", None) or [])
    has_dynamic_write = bool(allowed_menus & MANAGEMENT_MENU_KEYS) and not is_ro
    if not has_role(current_user, *MANAGEMENT_WRITE_ROLES) and not has_dynamic_write:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu işlem için yönetim yazma yetkisi (SYSADMIN, TFM, Çalışma Yöneticisi veya Planlama Koordinatörü) gereklidir.",
        )
    return current_user


def require_user_admin(current_user: User = Depends(get_current_user)) -> User:
    """Yalnızca SYSADMIN (veya users menüsü açık yönetici) kullanıcı yönetimi (/api/v1/users) işlemlerini yapabilir."""
    allowed_menus = set(getattr(current_user, "allowed_menus", None) or [])
    if not has_role(current_user, *USER_ADMIN_ROLES) and "users" not in allowed_menus:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Kullanıcı yönetimi işlemlerine yalnızca Sistem Proje Yöneticisi (SYSADMIN) erişebilir.",
        )
    return current_user


def require_user_admin_write(current_user: User = Depends(require_user_admin)) -> User:
    screen_permissions = getattr(current_user, "screen_permissions", None) or {}
    if not has_role(current_user, *USER_ADMIN_ROLES) and screen_permissions.get("users") != "WRITE":
        raise HTTPException(403, "Kullanıcı Yönetimi ekranı için düzenleme yetkisi gereklidir.")
    return current_user


def require_yigit_kadir(current_user: User = Depends(get_current_user)) -> User:
    """Yalnızca Sistem Proje Yöneticisi Yiğit Kadir'e (yigit / yigit.kadir + SYSADMIN) veri silme/sıfırlama izni verir."""
    if not is_yigit_kadir(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Veri silme ve sıfırlama yetkisi yalnızca Sistem Proje Yöneticisi (Yiğit Kadir) hesabına tanımlıdır.",
        )
    return current_user


def require_sysadmin(current_user: User = Depends(get_current_user)) -> User:
    """Yalnızca SYSADMIN rol ve ekran yetki matrisini değiştirebilir."""
    if not has_role(current_user, *USER_ADMIN_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Rol ve ekran yetki matrisi yönetimi yalnızca Sistem Yöneticisi (SYSADMIN) yetkisindedir.",
        )
    return current_user
