from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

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
    UserRole.ADMIN,
    "SYSADMIN",
    "TFM",
    "STUDY_DIRECTOR",
    "PLAN_PREPARER",
    "GLP_LAB_MANAGER",
    "ADMIN",
}

MANAGEMENT_READ_ROLES = MANAGEMENT_WRITE_ROLES | {
    UserRole.PLANNING_COORDINATOR,
    UserRole.QA,
    UserRole.EXECUTIVE,
    "QA",
    "EXECUTIVE",
    "SALES_MANAGER",
    "SALES",
    "SALES_SUPPORT",
    "GLPTOTLP",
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
    """Birden fazla rolün ekran erişimini ve yetki anahtarlarını birleştirir; kişi özel istisnalarını uygular."""
    from app.services.permission_catalog import (
        CAPABILITY_DEFINITIONS,
        default_capabilities_for_role,
        normalize_custom_capabilities,
        normalize_role_capabilities,
    )

    levels = {"NONE": 0, "READ": 1, "WRITE": 2}
    codes = user_role_codes(user)
    perm_map = get_role_permission_map(db)
    inherited_sp = build_screen_permissions(None, [], False)
    inherited_caps = {c["key"]: False for c in CAPABILITY_DEFINITIONS}
    labels = []
    facility_tasks_access = None
    for code in codes:
        role = perm_map.get(code)
        if role is not None:
            labels.append(role.role_label)
            role_permissions = build_screen_permissions(role.screen_permissions, role.allowed_menus, bool(role.is_read_only))
            role_caps = normalize_role_capabilities(getattr(role, "capability_permissions", None), code)
        else:
            labels.append(code)
            default_menus = (
                ["my_tasks"]
                if code in ("TECHNICIAN", "EXTRACTION_TECHNICIAN", "ANALYST")
                else ["dashboard", "samples", "planning", "personnel", "studies", "conflicts"]
            )
            role_permissions = build_screen_permissions(None, default_menus, code in ("QA", "EXECUTIVE"))
            role_caps = default_capabilities_for_role(code)
        if code == "TFM":
            facility_tasks_access = role_permissions["my_tasks"]
        for menu, access in role_permissions.items():
            inherited_sp[menu] = max(inherited_sp[menu], access, key=levels.__getitem__)
        for cap_key, allowed in role_caps.items():
            if allowed:
                inherited_caps[cap_key] = True

    if facility_tasks_access is not None:
        inherited_sp["my_tasks"] = facility_tasks_access

    effective_sp = dict(inherited_sp)
    custom_sp = getattr(user, "custom_screen_permissions", None)
    if isinstance(custom_sp, dict):
        for menu, value in custom_sp.items():
            access = str(value or "").strip().upper()
            if menu in effective_sp and access in VALID_ACCESS_LEVELS:
                effective_sp[menu] = access

    effective_caps = dict(inherited_caps)
    custom_caps = normalize_custom_capabilities(getattr(user, "custom_capability_permissions", None))
    for cap_key, override_val in custom_caps.items():
        effective_caps[cap_key] = override_val == "ALLOW"

    if "SYSADMIN" in codes:
        effective_sp["users"] = "WRITE"
        effective_caps["visibility.audit_logs"] = True
        effective_caps["sample.delete"] = True

    allowed_menus, read_only_menus, write_menus, is_read_only = derive_menus_from_screen_permissions(effective_sp)
    user.role_label = " · ".join(labels)
    user.inherited_screen_permissions = inherited_sp
    user.screen_permissions = effective_sp
    user.inherited_capabilities = inherited_caps
    user.effective_capabilities = effective_caps
    user.allowed_menus = allowed_menus
    user.read_only_menus = read_only_menus
    user.write_menus = write_menus
    user.is_read_only = is_read_only
    return user


def attach_manager_hierarchy(
    users: list[User],
    db: Session,
    *,
    role_map: Optional[Dict[str, Any]] = None,
) -> None:
    """Attach manager_name and full cycle-safe escalation_chain (ending in SYSADMIN fallback) in 1 query."""
    if not users:
        return
    all_users = db.query(User).order_by(User.id.asc()).all()
    by_id = {u.id: u for u in all_users}
    if role_map is None:
        from app.models.role_permission import get_role_permission_map
        role_map = get_role_permission_map(db)
    sysadmins = [u for u in all_users if u.is_active and has_role(u, "SYSADMIN")]
    primary_sysadmin = next(
        (u for u in sysadmins if (u.username or "").strip().lower() in YIGIT_USERNAMES),
        sysadmins[0] if sysadmins else None,
    )
    for target in users:
        mgr_id = getattr(target, "manager_id", None)
        mgr = by_id.get(mgr_id) if mgr_id else None
        target.manager_name = mgr.full_name if mgr else None
        chain: list[dict[str, Any]] = []
        visited = {target.id}
        cursor_id = mgr_id
        while cursor_id and cursor_id not in visited and len(chain) < 20:
            visited.add(cursor_id)
            m = by_id.get(cursor_id)
            if m is None:
                break
            m_codes = user_role_codes(m)
            m_labels = [role_map[c].role_label if c in role_map else c for c in m_codes]
            chain.append({
                "id": m.id,
                "username": m.username,
                "full_name": m.full_name,
                "is_active": bool(m.is_active),
                "role_label": " · ".join(m_labels),
                "is_sysadmin": "SYSADMIN" in m_codes,
                "is_auto_fallback": False,
            })
            cursor_id = getattr(m, "manager_id", None)
        if (
            primary_sysadmin is not None
            and primary_sysadmin.id != target.id
            and not has_role(target, "SYSADMIN")
            and not any(step["is_sysadmin"] and step.get("is_active", True) for step in chain)
        ):
            sa_codes = user_role_codes(primary_sysadmin)
            sa_labels = [role_map[c].role_label if c in role_map else c for c in sa_codes]
            chain.append({
                "id": primary_sysadmin.id,
                "username": primary_sysadmin.username,
                "full_name": primary_sysadmin.full_name,
                "is_active": True,
                "role_label": " · ".join(sa_labels) or "Sistem Proje Yöneticisi",
                "is_sysadmin": True,
                "is_auto_fallback": True,
            })
        target.escalation_chain = chain


def has_capability(user: Optional[User], cap_key: str, *, require_screen: bool = True) -> bool:
    """Merkezi yetki anahtarı ve üst ekran seviyesi kontrolü."""
    from app.services.permission_catalog import (
        CAPABILITY_BY_KEY,
        default_capabilities_for_role,
        normalize_custom_capabilities,
    )

    if user is None:
        return False
    cap_def = CAPABILITY_BY_KEY.get(cap_key)
    if cap_def is None:
        return False

    eff = getattr(user, "effective_capabilities", None)
    if isinstance(eff, dict) and cap_key in eff:
        allowed = bool(eff[cap_key])
    else:
        # Lightweight SimpleNamespace / unenriched fallback for unit tests
        codes = user_role_codes(user)
        allowed = any(default_capabilities_for_role(code).get(cap_key, False) for code in codes)
        custom_caps = normalize_custom_capabilities(getattr(user, "custom_capability_permissions", None))
        if cap_key in custom_caps:
            allowed = custom_caps[cap_key] == "ALLOW"
        if "SYSADMIN" in codes and cap_key in ("visibility.audit_logs", "sample.delete"):
            allowed = True

    if not allowed:
        return False

    if not require_screen:
        return True

    screens = getattr(user, "screen_permissions", None)
    if not isinstance(screens, dict) or not screens:
        return True

    parent_screens = cap_def.get("parent_screens") or (cap_def["parent_screen"],)
    mode = cap_def["access_mode"]
    is_sysadmin = has_role(user, "SYSADMIN")
    if mode == "WRITE":
        if is_sysadmin and any(screens.get(s) in ("WRITE", "READ") for s in parent_screens):
            return True
        return any(screens.get(s) == "WRITE" for s in parent_screens)
    # READ or ANY_NON_NONE
    if cap_key == "visibility.audit_logs" and is_sysadmin:
        return True
    return any(screens.get(s, "NONE") != "NONE" for s in parent_screens)


def require_capability(cap_key: str, detail: Optional[str] = None):
    """FastAPI dependency enforcing a capability from permission_catalog."""
    from app.services.permission_catalog import CAPABILITY_BY_KEY

    def _dep(current_user: User = Depends(get_current_user)) -> User:
        if not has_capability(current_user, cap_key):
            label = (CAPABILITY_BY_KEY.get(cap_key) or {}).get("label", cap_key)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=detail or f"Bu işlem için '{label}' yetkisi gereklidir.",
            )
        return current_user

    return _dep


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
    enriched = enrich_user_with_permissions(user, db)
    from app.services.audit_trail import set_audit_actor

    set_audit_actor(enriched)
    return enriched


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


def require_strict_sysadmin(current_user: User = Depends(get_current_user)) -> User:
    """Yalnızca katı SYSADMIN (Sistem Proje Yöneticisi) erişebilir; ADMIN dahil diğer tüm roller reddedilir."""
    if not has_role(current_user, "SYSADMIN"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu ekrana ve kayıtlara yalnızca Sistem Yöneticisi (SYSADMIN) erişebilir.",
        )
    return current_user
