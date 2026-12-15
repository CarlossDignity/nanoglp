from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import Column, Integer, String, Boolean, DateTime, JSON
from sqlalchemy.orm import Session
from app.database import Base

ALL_MENU_KEYS: List[Dict[str, str]] = [
    {"key": "dashboard", "label": "Yönetici Paneli"},
    {"key": "samples", "label": "Numune & Çalışma Takip"},
    {"key": "upload", "label": "Çalışma & Belge Kaydı"},
    {"key": "planning", "label": "Çoklu Çalışma Planlama"},
    {"key": "personnel", "label": "Personel İş Yükü"},
    {"key": "studies", "label": "GLP Çalışmaları"},
    {"key": "conflicts", "label": "Açık Çakışmalar"},
    {"key": "my_tasks", "label": "Bugünkü Görevlerim"},
    {"key": "users", "label": "Kullanıcı Yönetimi"},
    {"key": "settings", "label": "Sistem Ayarları"},
]

VALID_ACCESS_LEVELS = ("NONE", "READ", "WRITE")


def build_screen_permissions(
    screen_perms: Optional[Dict[str, Any]],
    allowed_menus: Optional[List[str]],
    is_read_only: bool = False,
) -> Dict[str, str]:
    """Ekran bazlı yetki sözlüğünü (NONE | READ | WRITE) normalize eder; eksik anahtarları allowed_menus + is_read_only'den türetir."""
    allowed_set = set(allowed_menus or [])
    raw_map = screen_perms if isinstance(screen_perms, dict) else {}
    result: Dict[str, str] = {}
    for item in ALL_MENU_KEYS:
        k = item["key"]
        val = str(raw_map.get(k, "")).strip().upper()
        if val in VALID_ACCESS_LEVELS:
            result[k] = val
        elif k in allowed_set:
            result[k] = "READ" if is_read_only else "WRITE"
        else:
            result[k] = "NONE"
    return result


def derive_menus_from_screen_permissions(
    screen_perms: Dict[str, str],
) -> Tuple[List[str], List[str], List[str], bool]:
    """screen_permissions sözlüğünden (allowed_menus, read_only_menus, write_menus, is_read_only) hesaplar."""
    allowed_menus: List[str] = []
    read_only_menus: List[str] = []
    write_menus: List[str] = []
    for item in ALL_MENU_KEYS:
        k = item["key"]
        lvl = str(screen_perms.get(k, "NONE")).strip().upper()
        if lvl in ("READ", "WRITE"):
            allowed_menus.append(k)
            if lvl == "READ":
                read_only_menus.append(k)
            else:
                write_menus.append(k)
    is_ro = len(allowed_menus) > 0 and len(write_menus) == 0
    return allowed_menus, read_only_menus, write_menus, is_ro

DEFAULT_ROLE_PERMISSIONS: List[Dict[str, Any]] = [
    {
        "role_code": "EXECUTIVE",
        "role_label": "Üst Yönetim (GM / GMY)",
        "allowed_menus": ["dashboard", "samples", "planning", "personnel", "studies", "conflicts"],
        "screen_permissions": {
            "dashboard": "READ",
            "samples": "READ",
            "planning": "READ",
            "personnel": "READ",
            "studies": "READ",
            "conflicts": "READ",
        },
        "is_read_only": True,
        "is_system": True,
    },
    {
        "role_code": "SYSADMIN",
        "role_label": "Sistem Proje Yöneticisi (SYSADMIN)",
        "allowed_menus": [
            "dashboard",
            "samples",
            "planning",
            "personnel",
            "studies",
            "conflicts",
            "my_tasks",
            "users",
            "settings",
        ],
        "screen_permissions": {
            "dashboard": "WRITE",
            "samples": "WRITE",
            "planning": "WRITE",
            "personnel": "WRITE",
            "studies": "WRITE",
            "conflicts": "WRITE",
            "my_tasks": "WRITE",
            "users": "WRITE",
            "settings": "WRITE",
        },
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "TFM",
        "role_label": "Tesis Yöneticisi (TY)",
        "allowed_menus": [
            "dashboard",
            "samples",
            "planning",
            "personnel",
            "studies",
            "conflicts",
        ],
        "screen_permissions": {
            "dashboard": "READ",
            "samples": "WRITE",
            "planning": "READ",
            "personnel": "WRITE",
            "studies": "WRITE",
            "conflicts": "WRITE",
            "my_tasks": "NONE",
            "users": "NONE",
            "settings": "NONE",
        },
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "STUDY_DIRECTOR",
        "role_label": "Çalışma Yöneticisi (SD)",
        "allowed_menus": [
            "samples",
            "planning",
            "studies",
            "conflicts",
            "my_tasks",
        ],
        "screen_permissions": {
            "dashboard": "NONE",
            "samples": "WRITE",
            "planning": "WRITE",
            "personnel": "NONE",
            "studies": "WRITE",
            "conflicts": "READ",
            "my_tasks": "WRITE",
            "users": "NONE",
            "settings": "NONE",
        },
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "PLANNING_COORDINATOR",
        "role_label": "GLP Test Birim Yöneticisi (TBY)",
        "allowed_menus": ["samples", "personnel", "studies", "conflicts"],
        "screen_permissions": {
            "samples": "WRITE",
            "personnel": "READ",
            "studies": "READ",
            "conflicts": "READ",
        },
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "GLP_LAB_MANAGER",
        "role_label": "GLP Laboratuvar Müdürü",
        "allowed_menus": ["samples", "planning", "studies", "conflicts"],
        "screen_permissions": {
            "samples": "WRITE",
            "planning": "WRITE",
            "studies": "READ",
            "conflicts": "READ",
        },
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "PLAN_PREPARER",
        "role_label": "Plan Hazırlayan",
        "allowed_menus": ["samples", "planning"],
        "screen_permissions": {"samples": "WRITE", "planning": "WRITE"},
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "QA",
        "role_label": "Kalite Güvence (QA)",
        "allowed_menus": [
            "samples",
            "planning",
            "studies",
            "conflicts",
        ],
        "screen_permissions": {
            "dashboard": "NONE",
            "samples": "READ",
            "planning": "READ",
            "personnel": "NONE",
            "studies": "READ",
            "conflicts": "READ",
            "my_tasks": "NONE",
            "users": "NONE",
            "settings": "NONE",
        },
        "is_read_only": True,
        "is_system": True,
    },
    {
        "role_code": "TECHNICIAN",
        "role_label": "Teknisyen",
        "allowed_menus": ["my_tasks"],
        "screen_permissions": {"my_tasks": "WRITE"},
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "TECH",
        "role_label": "In Vivo Teknisyeni (TECH)",
        "allowed_menus": ["my_tasks"],
        "screen_permissions": {"my_tasks": "WRITE"},
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "VET",
        "role_label": "Veteriner Hekim (VET)",
        "allowed_menus": ["my_tasks", "studies"],
        "screen_permissions": {"my_tasks": "WRITE", "studies": "WRITE"},
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "ANALYST",
        "role_label": "Analist",
        "allowed_menus": ["my_tasks"],
        "screen_permissions": {"my_tasks": "WRITE"},
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "SALES",
        "role_label": "Satış Sorumlusu",
        "allowed_menus": ["samples"],
        "screen_permissions": {"samples": "WRITE"},
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "SALES_SUPPORT",
        "role_label": "Satış Destek Personeli",
        "allowed_menus": ["samples"],
        "screen_permissions": {"samples": "WRITE"},
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "GLPTOTLP",
        "role_label": "GLP / TLP Kod Yetkisi (GLPtoTLP)",
        "allowed_menus": ["samples"],
        "screen_permissions": {"samples": "WRITE"},
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "TRM_KABUL",
        "role_label": "Numune Kabul (TRM)",
        "allowed_menus": ["samples"],
        "screen_permissions": {"samples": "WRITE"},
        "is_read_only": False,
        "is_system": True,
    },
    {
        "role_code": "TRM_ACCEPTANCE",
        "role_label": "Numune Kabul (TRM)",
        "allowed_menus": ["samples"],
        "screen_permissions": {"samples": "WRITE"},
        "is_read_only": False,
        "is_system": True,
    },
]


class RolePermission(Base):
    __tablename__ = "role_permissions"

    id = Column(Integer, primary_key=True, index=True)
    role_code = Column(String(64), unique=True, index=True, nullable=False)
    role_label = Column(String(255), nullable=False)
    allowed_menus = Column(JSON, default=list, nullable=False)
    screen_permissions = Column(JSON, default=dict, nullable=True)
    is_read_only = Column(Boolean, default=False, nullable=False)
    is_system = Column(Boolean, default=False, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class RolePolicyUpdate(Base):
    __tablename__ = "role_policy_updates"

    name = Column(String(100), primary_key=True)


def apply_planning_role_update(db: Session) -> None:
    """Apply the agreed planning defaults once; subsequent UI edits stay authoritative."""
    from app.models.user import User

    revision = "planning-role-responsibilities-v1"
    if db.get(RolePolicyUpdate, revision):
        return
    defaults = {item["role_code"]: item for item in DEFAULT_ROLE_PERMISSIONS}
    for code in ("TFM", "PLANNING_COORDINATOR"):
        row = db.query(RolePermission).filter_by(role_code=code).first()
        if row is None:
            continue  # Missing rows inherit the current defaults through get_role_permission_map.
        if code == "TFM":
            screens = build_screen_permissions(row.screen_permissions, row.allowed_menus, row.is_read_only)
            screens.update(planning="READ", my_tasks="NONE")
        else:
            screens = build_screen_permissions(defaults[code]["screen_permissions"], [], True)
        row.screen_permissions = screens
        menus, _, _, read_only = derive_menus_from_screen_permissions(screens)
        row.allowed_menus, row.is_read_only = menus, read_only

    # Hide the facility task screen on upgrade; later explicit screen choices are retained.
    for manager in db.query(User).filter(User.with_role("TFM")).all():
        overrides = dict(manager.custom_screen_permissions or {})
        if overrides.get("my_tasks") in {"READ", "WRITE"}:
            del overrides["my_tasks"]
            manager.custom_screen_permissions = overrides

    # Grant the existing account one additional role. No account is created or reactivated.
    anoop = db.query(User).filter_by(username="shivadasan.anoop", is_active=True).one_or_none()
    if anoop is not None:
        if "PLAN_PREPARER" not in anoop.roles:
            anoop.replace_roles([*anoop.roles, "PLAN_PREPARER"])
        overrides = dict(anoop.custom_screen_permissions or {})
        if overrides.get("planning") in {"READ", "NONE"}:
            del overrides["planning"]
            anoop.custom_screen_permissions = overrides
    db.add(RolePolicyUpdate(name=revision))
    db.flush()


def apply_sales_ops_role_update(db: Session) -> None:
    """Create missing Rev.01 workflow roles (SALES_SUPPORT, GLP_LAB_MANAGER, GLPTOTLP) and grant PLANNING_COORDINATOR samples:WRITE once."""
    revision = "sales-ops-workflow-roles-v1"
    if db.get(RolePolicyUpdate, revision):
        return
    defaults = {item["role_code"]: item for item in DEFAULT_ROLE_PERMISSIONS}
    existing = {r.role_code: r for r in db.query(RolePermission).all()}
    for code in ("SALES_SUPPORT", "GLP_LAB_MANAGER", "GLPTOTLP"):
        if code not in existing and code in defaults:
            item = defaults[code]
            sp = build_screen_permissions(item.get("screen_permissions"), item["allowed_menus"], bool(item["is_read_only"]))
            menus, _, _, ro = derive_menus_from_screen_permissions(sp)
            db.add(RolePermission(
                role_code=code, role_label=item["role_label"],
                allowed_menus=menus, screen_permissions=sp, is_read_only=ro, is_system=True,
            ))
    tby = existing.get("PLANNING_COORDINATOR")
    if tby is not None:
        screens = build_screen_permissions(tby.screen_permissions, tby.allowed_menus, tby.is_read_only)
        screens["samples"] = "WRITE"
        tby.screen_permissions = screens
        menus, _, _, ro = derive_menus_from_screen_permissions(screens)
        tby.allowed_menus, tby.is_read_only = menus, ro
        tby.role_label = defaults["PLANNING_COORDINATOR"]["role_label"]
    sales_row = existing.get("SALES")
    if sales_row is not None and sales_row.role_label == "Satış":
        sales_row.role_label = "Satış Sorumlusu"
    db.add(RolePolicyUpdate(name=revision))
    db.flush()


def clear_temporary_emine_eda_overrides(db: Session) -> None:
    """Clear temporary single-screen overrides on Emine and Eda once so their role defaults apply."""
    from app.models.user import User

    revision = "clear-temp-emine-eda-overrides-v1"
    if db.get(RolePolicyUpdate, revision):
        return
    for username in ("emine.armutoglu", "eda.aydin"):
        account = db.query(User).filter(User.username == username).one_or_none()
        if account is not None and account.custom_screen_permissions:
            account.custom_screen_permissions = {}
    db.add(RolePolicyUpdate(name=revision))
    db.flush()


def ensure_default_role_permissions(db: Session) -> List[RolePermission]:
    """Eksik varsayılan rolleri ekler. Mevcut yetki matrisi ve kullanıcılar olduğu gibi kalır."""
    existing = {r.role_code: r for r in db.query(RolePermission).all()}
    added = False
    for item in DEFAULT_ROLE_PERMISSIONS:
        if item["role_code"] not in existing:
            sp = build_screen_permissions(
                item.get("screen_permissions"),
                item["allowed_menus"],
                bool(item["is_read_only"]),
            )
            derived_menus, _, _, derived_ro = derive_menus_from_screen_permissions(sp)
            row = RolePermission(
                role_code=item["role_code"],
                role_label=item["role_label"],
                allowed_menus=derived_menus,
                screen_permissions=sp,
                is_read_only=derived_ro,
                is_system=bool(item.get("is_system", False)),
            )
            db.add(row)
            added = True
    if added:
        db.commit()
    return db.query(RolePermission).order_by(RolePermission.id.asc()).all()


def get_role_permission_map(db: Session) -> Dict[str, RolePermission]:
    permissions = {row.role_code: row for row in db.query(RolePermission).all()}
    for default in DEFAULT_ROLE_PERMISSIONS:
        role_code = default["role_code"]
        if role_code not in permissions:
            permissions[role_code] = RolePermission(**default)
    return permissions
