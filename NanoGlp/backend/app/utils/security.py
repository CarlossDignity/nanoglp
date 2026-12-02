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
from app.models.user import User, UserRole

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
    role = user.role.value if hasattr(user.role, "value") else str(user.role or "")
    return uname in YIGIT_USERNAMES and role.strip().upper() == "SYSADMIN"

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
    """User nesnesine veritabanındaki aktif RolePermission ve kullanıcıya özel ekran yetkilerini (NONE | READ | WRITE) ekler."""
    try:
        role_code = user.role.value if hasattr(user.role, "value") else str(user.role)
        perm_map = get_role_permission_map(db)
        rp = perm_map.get(role_code)
        if rp is not None:
            user.role_label = rp.role_label
            base_sp = build_screen_permissions(rp.screen_permissions, rp.allowed_menus, bool(rp.is_read_only))
        else:
            user.role_label = role_code
            default_menus = (
                ["my_tasks"]
                if role_code in ("TECHNICIAN", "ANALYST")
                else ["dashboard", "samples", "planning", "personnel", "studies", "conflicts"]
            )
            default_ro = role_code in ("QA", "EXECUTIVE")
            base_sp = build_screen_permissions(None, default_menus, default_ro)

        effective_sp = dict(base_sp)
        custom_sp = getattr(user, "custom_screen_permissions", None)
        if isinstance(custom_sp, dict):
            for k, v in custom_sp.items():
                lvl = str(v or "").strip().upper()
                if k in effective_sp and lvl in VALID_ACCESS_LEVELS:
                    effective_sp[k] = lvl

        if role_code == "SYSADMIN" or (getattr(user, "username", "") or "").strip().lower() == "yigit":
            effective_sp["users"] = "WRITE"

        allowed_menus, read_only_menus, write_menus, is_ro = derive_menus_from_screen_permissions(effective_sp)
        user.screen_permissions = effective_sp
        user.allowed_menus = allowed_menus
        user.read_only_menus = read_only_menus
        user.write_menus = write_menus
        user.is_read_only = is_ro
    except Exception:
        role_code = user.role.value if hasattr(user.role, "value") else str(user.role)
        user.role_label = role_code
        default_menus = (
            ["my_tasks"]
            if role_code in ("TECHNICIAN", "ANALYST")
            else ["dashboard", "samples", "planning", "personnel", "studies", "conflicts"]
        )
        default_ro = role_code in ("QA", "EXECUTIVE")
        effective_sp = build_screen_permissions(None, default_menus, default_ro)
        allowed_menus, read_only_menus, write_menus, is_ro = derive_menus_from_screen_permissions(effective_sp)
        user.screen_permissions = effective_sp
        user.allowed_menus = allowed_menus
        user.read_only_menus = read_only_menus
        user.write_menus = write_menus
        user.is_read_only = is_ro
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
    return enrich_user_with_permissions(user, db)


def require_management_read(current_user: User = Depends(get_current_user)) -> User:
    """SYSADMIN, EXECUTIVE (GM/GMY), TFM, SD, PLANNING_COORDINATOR, ADMIN ve QA (salt okunur) erişebilir; TECHNICIAN erişemez."""
    role_code = current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role)
    allowed_menus = set(getattr(current_user, "allowed_menus", None) or [])
    has_dynamic_mgmt_menu = bool(allowed_menus & MANAGEMENT_MENU_KEYS)

    if role_code not in MANAGEMENT_READ_ROLES and not has_dynamic_mgmt_menu:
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
    role_code = current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role)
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

    if role_code in ("QA", "EXECUTIVE") or is_ro:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Salt Okunur (İzleme Modu — QA / Üst Yönetim) rolü yalnızca izleme ve rapor indirme yetkisine sahiptir. Form gönderemez ve kayıt değiştiremez.",
        )
    allowed_menus = set(getattr(current_user, "allowed_menus", None) or [])
    has_dynamic_write = bool(allowed_menus & MANAGEMENT_MENU_KEYS) and not is_ro
    if role_code not in MANAGEMENT_WRITE_ROLES and not has_dynamic_write:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu işlem için yönetim yazma yetkisi (SYSADMIN, TFM, Çalışma Yöneticisi veya Planlama Koordinatörü) gereklidir.",
        )
    return current_user


def require_user_admin(current_user: User = Depends(get_current_user)) -> User:
    """Yalnızca SYSADMIN (veya users menüsü açık yönetici) kullanıcı yönetimi (/api/v1/users) işlemlerini yapabilir."""
    role_code = current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role)
    allowed_menus = set(getattr(current_user, "allowed_menus", None) or [])
    if role_code not in ("SYSADMIN", "ADMIN") and "users" not in allowed_menus:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Kullanıcı yönetimi işlemlerine yalnızca Sistem Proje Yöneticisi (SYSADMIN) erişebilir.",
        )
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
    role_code = current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role)
    if role_code not in ("SYSADMIN", "ADMIN"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Rol ve ekran yetki matrisi yönetimi yalnızca Sistem Yöneticisi (SYSADMIN) yetkisindedir.",
        )
    return current_user
