from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.database import get_db
from app.models.audit_log import AuditLog
from app.models.role_permission import (
    ALL_MENU_KEYS,
    VALID_ACCESS_LEVELS,
    RolePermission,
    build_screen_permissions,
    derive_menus_from_screen_permissions,
    ensure_default_role_permissions,
    get_role_permission_map,
)
from app.models.study import Study
from app.models.user import User, has_role, role_code
from app.schemas.user import (
    RolePermissionCreate,
    RolePermissionOut,
    RolePermissionUpdate,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.seed import DEFAULT_PASSWORD
from app.services.permission_catalog import (
    get_permission_catalog_payload,
    normalize_custom_capabilities,
    normalize_role_capabilities,
)
from app.utils.security import (
    USER_ADMIN_ROLES,
    attach_manager_hierarchy,
    enrich_user_with_permissions,
    get_current_user,
    get_password_hash,
    require_strict_sysadmin,
    require_user_admin,
    require_user_admin_write,
)

router = APIRouter(prefix="/users", tags=["Kullanıcı ve Rol Yönetimi (SYSADMIN & TFM)"])

VALID_MENU_KEYS = {m["key"] for m in ALL_MENU_KEYS}


def _check_role_selection(
    codes: list[str], available: set[str], actor: User, previous: list[str] | None = None,
) -> None:
    old_codes = set(previous or [])
    unknown_codes = set(codes) - available - old_codes - USER_ADMIN_ROLES
    if unknown_codes:
        raise HTTPException(422, f"Tanımsız roller: {', '.join(sorted(unknown_codes))}")
    changed = set(codes) ^ old_codes
    if changed and not has_role(actor, "SYSADMIN"):
        raise HTTPException(
            403,
            "Kullanıcı grup / rol atamaları yalnızca Sistem Proje Yöneticisi (SYSADMIN) tarafından değiştirilebilir.",
        )


def _protect_admin_account(target: User, actor: User) -> None:
    if has_role(target, "SYSADMIN") and not has_role(actor, "SYSADMIN"):
        raise HTTPException(403, "SYSADMIN hesabını yalnızca Sistem Proje Yöneticisi değiştirebilir.")
    if has_role(target, *USER_ADMIN_ROLES) and not has_role(actor, *USER_ADMIN_ROLES):
        raise HTTPException(403, "Yönetici hesaplarını yalnızca yetkili sistem yöneticisi değiştirebilir.")


def _validate_parent_no_cycle(
    code: str,
    parent_code: Optional[str],
    role_map: Dict[str, RolePermission],
) -> None:
    if not parent_code:
        return
    if parent_code not in role_map:
        raise HTTPException(400, f"Üst dal / grup ('{parent_code}') bulunamadı.")
    if parent_code == code:
        raise HTTPException(400, "Bir grup veya departman kendi altına bağlanamaz (döngüsel bağlantı).")
    visited = {code}
    cursor: Optional[str] = parent_code
    while cursor:
        if cursor in visited:
            raise HTTPException(400, "Döngüsel ağaç bağlantısı oluşturulamaz; seçilen üst dal bu düğümün altındadır.")
        visited.add(cursor)
        parent_row = role_map.get(cursor)
        cursor = parent_row.parent_role_code if parent_row is not None else None


def _validate_manager_no_cycle(
    db: Session,
    target_user_id: Optional[int],
    manager_id: Optional[int],
) -> Optional[User]:
    if manager_id is None:
        return None
    if target_user_id is not None and int(manager_id) == int(target_user_id):
        raise HTTPException(400, "Bir kullanıcı kendi kendisine bağlı olamaz.")
    manager = db.query(User).filter(User.id == manager_id).first()
    if manager is None:
        raise HTTPException(400, "Seçilen üst yönetici bulunamadı.")
    if not manager.is_active:
        raise HTTPException(400, "Pasif durumdaki bir kullanıcı üst yönetici olarak seçilemez.")
    if target_user_id is not None:
        visited = {int(target_user_id)}
        cursor: Optional[int] = manager.id
        while cursor is not None:
            if cursor in visited:
                raise HTTPException(400, "Döngüsel yönetici bağlantısı oluşturulamaz; seçilen kişi bu kullanıcıya bağlı.")
            visited.add(cursor)
            row = db.query(User.manager_id).filter(User.id == cursor).first()
            cursor = row[0] if row else None
    return manager


@router.get("/permission-catalog", summary="Merkezi Yetki ve Ekran Kataloğu")
def get_permission_catalog(current_user: User = Depends(get_current_user)):
    return get_permission_catalog_payload()


@router.get("/auth-tree", summary="Organizasyon Yetki Ağacı (Departman → Grup → Kişiler)")
def get_auth_tree(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user_admin),
):
    role_map_snap = get_role_permission_map(db)
    rows = sorted(
        role_map_snap.values(),
        key=lambda r: (r.sort_order if r.sort_order is not None else 100, (r.role_label or r.role_code).lower()),
    )
    users = db.query(User).order_by(User.full_name.asc(), User.id.asc()).all()
    attach_manager_hierarchy(users, db, role_map=role_map_snap)
    user_outs: List[Dict[str, Any]] = []
    members_by_role: Dict[str, List[Dict[str, Any]]] = {}

    for u in users:
        enrich_user_with_permissions(u, db)
        u_dict = UserOut.model_validate(u).model_dump(mode="json")
        user_outs.append(u_dict)
        custom_caps = normalize_custom_capabilities(u.custom_capability_permissions)
        custom_sp = u.custom_screen_permissions if isinstance(u.custom_screen_permissions, dict) else {}
        member_summary = {
            "id": u.id,
            "username": u.username,
            "full_name": u.full_name,
            "email": u.email,
            "is_active": bool(u.is_active),
            "roles": list(u.roles),
            "manager_id": u.manager_id,
            "manager_name": getattr(u, "manager_name", None),
            "group_count": len(u.roles),
            "allow_override_count": sum(1 for v in custom_caps.values() if v == "ALLOW"),
            "deny_override_count": sum(1 for v in custom_caps.values() if v == "DENY"),
            "screen_override_count": len(custom_sp),
        }
        for rc in u.roles:
            members_by_role.setdefault(rc, []).append(member_summary)

    by_code: Dict[str, Dict[str, Any]] = {}
    children_map: Dict[Optional[str], List[str]] = {}
    for r in rows:
        caps = normalize_role_capabilities(r.capability_permissions, r.role_code)
        node = {
            "id": r.id,
            "role_code": r.role_code,
            "role_label": r.role_label,
            "parent_role_code": r.parent_role_code,
            "node_type": (r.node_type or "GROUP").upper(),
            "sort_order": r.sort_order if r.sort_order is not None else 100,
            "is_system": bool(r.is_system),
            "is_read_only": bool(r.is_read_only),
            "allowed_menus": list(r.allowed_menus or []),
            "screen_permissions": build_screen_permissions(r.screen_permissions, r.allowed_menus, bool(r.is_read_only)),
            "capability_permissions": caps,
            "members": members_by_role.get(r.role_code, []),
            "children": [],
        }
        by_code[r.role_code] = node

    for code, node in by_code.items():
        parent_key = node["parent_role_code"] if node["parent_role_code"] in by_code else None
        children_map.setdefault(parent_key, []).append(code)

    def _build_branch(code: str, seen: set[str]) -> Dict[str, Any]:
        node = dict(by_code[code])
        child_codes = sorted(
            [c for c in children_map.get(code, []) if c not in seen],
            key=lambda c: (by_code[c]["sort_order"], by_code[c]["role_label"].lower()),
        )
        children = [_build_branch(c, seen | {code}) for c in child_codes]
        node["children"] = children
        unique_member_ids = {m["id"] for m in node["members"]}
        for ch in children:
            unique_member_ids.update(ch.get("_member_ids", set()))
        node["direct_member_count"] = len(node["members"])
        node["total_member_count"] = len(unique_member_ids)
        node["_member_ids"] = unique_member_ids
        return node

    def _strip_internal(node: Dict[str, Any]) -> Dict[str, Any]:
        clean = {k: v for k, v in node.items() if k != "_member_ids"}
        clean["children"] = [_strip_internal(ch) for ch in node["children"]]
        return clean

    root_codes = sorted(
        children_map.get(None, []),
        key=lambda c: (by_code[c]["sort_order"], by_code[c]["role_label"].lower()),
    )
    tree: List[Dict[str, Any]] = []
    for rc in root_codes:
        branch = _build_branch(rc, set())
        if rc == "DEPT_LEGACY":
            has_non_system_child = any(not ch["is_system"] for ch in branch["children"])
            if branch["total_member_count"] == 0 and not has_non_system_child:
                continue
        tree.append(_strip_internal(branch))

    return {
        "tree": tree,
        "catalog": get_permission_catalog_payload(),
        "users": user_outs,
        "can_edit_tree": has_role(current_user, "SYSADMIN"),
    }


@router.get("/roles", response_model=List[RolePermissionOut], summary="Tüm Rolleri ve Ekran Yetki Matrisini Listele")
def list_roles(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return sorted(
        get_role_permission_map(db).values(),
        key=lambda r: (r.sort_order if r.sort_order is not None else 100, (r.role_label or r.role_code).lower()),
    )


@router.post(
    "/roles",
    response_model=RolePermissionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Yeni Departman / Grup / Rol ve Yetki Oluştur (Yalnızca SYSADMIN)",
)
def create_role(
    role_in: RolePermissionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_strict_sysadmin),
):
    existing_rows = ensure_default_role_permissions(db)
    role_map = {r.role_code: r for r in existing_rows}
    code = role_in.role_code.strip().upper()
    if code in role_map or db.query(RolePermission).filter(func.upper(RolePermission.role_code) == code).first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{code}' rol/grup kodu zaten tanımlı.",
        )
    clean_label = (role_in.role_label or "").strip()
    if not clean_label:
        raise HTTPException(status_code=400, detail="Grup / departman görünen adı zorunludur.")

    parent_code = role_in.parent_role_code
    _validate_parent_no_cycle(code, parent_code, role_map)
    node_type = (role_in.node_type or "GROUP").upper()

    clean_menus = [m for m in (role_in.allowed_menus or []) if m in VALID_MENU_KEYS]
    if not clean_menus and not role_in.screen_permissions:
        clean_menus = ["samples"]

    sp = build_screen_permissions(role_in.screen_permissions, clean_menus, bool(role_in.is_read_only))
    derived_menus, _, _, derived_ro = derive_menus_from_screen_permissions(sp)
    caps = normalize_role_capabilities(role_in.capability_permissions, code)

    row = RolePermission(
        role_code=code,
        role_label=clean_label,
        parent_role_code=parent_code,
        node_type=node_type,
        sort_order=role_in.sort_order if role_in.sort_order is not None else 100,
        allowed_menus=derived_menus,
        screen_permissions=sp,
        capability_permissions=caps,
        is_read_only=derived_ro,
        is_system=False,
    )
    db.add(row)
    db.flush()

    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="RolePermission",
            entity_id=row.id,
            action="CREATE_ROLE_PERMISSION",
            new_values={
                "role_code": row.role_code,
                "role_label": row.role_label,
                "parent_role_code": row.parent_role_code,
                "node_type": row.node_type,
                "sort_order": row.sort_order,
                "allowed_menus": row.allowed_menus,
                "screen_permissions": row.screen_permissions,
                "capability_permissions": row.capability_permissions,
                "is_read_only": row.is_read_only,
            },
            reason=f"SYSADMIN ({current_user.username}) tarafından '{row.role_code}' ({row.role_label}) düğümü oluşturuldu.",
        )
    )
    db.commit()
    db.refresh(row)
    return row


@router.put(
    "/roles/{role_code}",
    response_model=RolePermissionOut,
    summary="Departman / Grup / Rol Yetkilerini ve Ağaç Konumunu Güncelle (Yalnızca SYSADMIN)",
)
def update_role(
    role_code: str,
    role_in: RolePermissionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_strict_sysadmin),
):
    existing_rows = ensure_default_role_permissions(db)
    role_map = {r.role_code: r for r in existing_rows}
    code = role_code.strip().upper()
    row = role_map.get(code)
    if not row:
        raise HTTPException(status_code=404, detail=f"'{code}' rol/grup bulunamadı.")

    old_vals = {
        "role_label": row.role_label,
        "parent_role_code": row.parent_role_code,
        "node_type": row.node_type,
        "sort_order": row.sort_order,
        "allowed_menus": list(row.allowed_menus or []),
        "screen_permissions": dict(row.screen_permissions or {}),
        "capability_permissions": normalize_role_capabilities(row.capability_permissions, code),
        "is_read_only": bool(row.is_read_only),
    }

    if role_in.role_label is not None and role_in.role_label.strip():
        row.role_label = role_in.role_label.strip()

    if role_in.clear_parent:
        row.parent_role_code = None
    elif "parent_role_code" in role_in.model_fields_set:
        _validate_parent_no_cycle(code, role_in.parent_role_code, role_map)
        row.parent_role_code = role_in.parent_role_code

    if role_in.node_type is not None:
        row.node_type = role_in.node_type.upper()
    if role_in.sort_order is not None:
        row.sort_order = role_in.sort_order

    if role_in.screen_permissions is not None:
        sp = build_screen_permissions(role_in.screen_permissions, row.allowed_menus, bool(row.is_read_only))
        if code == "SYSADMIN":
            sp["users"] = "WRITE"
        derived_menus, _, _, derived_ro = derive_menus_from_screen_permissions(sp)
        row.screen_permissions = sp
        row.allowed_menus = derived_menus
        row.is_read_only = False if code == "SYSADMIN" else derived_ro
    elif role_in.allowed_menus is not None or role_in.is_read_only is not None:
        if role_in.allowed_menus is not None:
            clean_menus = [m for m in role_in.allowed_menus if m in VALID_MENU_KEYS]
            if code == "SYSADMIN" and "users" not in clean_menus:
                clean_menus.append("users")
            row.allowed_menus = clean_menus

        if role_in.is_read_only is not None:
            row.is_read_only = False if code == "SYSADMIN" else bool(role_in.is_read_only)

        sp = build_screen_permissions(None, row.allowed_menus, bool(row.is_read_only))
        if code == "SYSADMIN":
            sp["users"] = "WRITE"
        row.screen_permissions = sp

    if role_in.capability_permissions is not None:
        caps = normalize_role_capabilities(role_in.capability_permissions, code)
        if code == "SYSADMIN":
            caps["visibility.audit_logs"] = True
            caps["sample.delete"] = True
        row.capability_permissions = caps

    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="RolePermission",
            entity_id=row.id,
            action="UPDATE_ROLE_PERMISSION",
            old_values=old_vals,
            new_values={
                "role_label": row.role_label,
                "parent_role_code": row.parent_role_code,
                "node_type": row.node_type,
                "sort_order": row.sort_order,
                "allowed_menus": row.allowed_menus,
                "screen_permissions": row.screen_permissions,
                "capability_permissions": normalize_role_capabilities(row.capability_permissions, code),
                "is_read_only": row.is_read_only,
            },
            reason=f"SYSADMIN ({current_user.username}) tarafından '{row.role_code}' yetkileri güncellendi.",
        )
    )
    db.commit()
    db.refresh(row)
    return row


@router.delete("/roles/{role_code}", summary="Özel Grup / Dalı Sil (Yalnızca SYSADMIN)")
def delete_role(
    role_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_strict_sysadmin),
):
    ensure_default_role_permissions(db)
    code = role_code.strip().upper()
    row = db.query(RolePermission).filter(func.upper(RolePermission.role_code) == code).first()
    if not row:
        raise HTTPException(status_code=404, detail=f"'{code}' rol/grup bulunamadı.")
    if row.is_system:
        raise HTTPException(status_code=400, detail="Varsayılan sistem düğümleri silinemez; adını, konumunu ve yetkilerini düzenleyebilirsiniz.")

    child_count = db.query(RolePermission).filter(func.upper(RolePermission.parent_role_code) == code).count()
    if child_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"'{code}' altında {child_count} alt grup bulunduğu için silinemez. Önce alt grupları taşıyın veya silin.",
        )

    used_count = db.query(User).filter(User.with_role(code)).count()
    if used_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"'{code}' grubuna atanmış {used_count} kullanıcı bulunduğu için silinemez.",
        )

    rid = row.id
    old_parent = row.parent_role_code
    db.delete(row)
    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="RolePermission",
            entity_id=rid,
            action="DELETE_ROLE_PERMISSION",
            old_values={"role_code": code, "role_label": row.role_label, "parent_role_code": old_parent},
            reason=f"SYSADMIN ({current_user.username}) tarafından '{code}' düğümü silindi.",
        )
    )
    db.commit()
    return {"status": "success", "deleted_role_code": code}


@router.get("", response_model=List[UserOut], summary="Tüm Kullanıcıları Listele")
@router.get("/", response_model=List[UserOut], include_in_schema=False)
def list_users(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user_admin),
):
    users = db.query(User).order_by(User.id).all()
    attach_manager_hierarchy(users, db)
    for u in users:
        enrich_user_with_permissions(u, db)
    return users


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED, summary="Yeni Kullanıcı Oluştur")
@router.post("/", response_model=UserOut, status_code=status.HTTP_201_CREATED, include_in_schema=False)
def create_user(
    user_in: UserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user_admin_write),
):
    available_roles = {row.role_code for row in ensure_default_role_permissions(db)}
    roles = user_in.roles or [role_code(user_in.role)]
    _check_role_selection(roles, available_roles, current_user)
    if db.query(User).filter(func.lower(User.username) == user_in.username.lower()).first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{user_in.username}' kullanıcı adı zaten kullanımda.",
        )
    email = user_in.email.lower() if user_in.email else None
    if email and db.query(User).filter(func.lower(User.email) == email).first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bu e-posta adresi ile kayıtlı bir kullanıcı zaten mevcut.",
        )

    clean_custom_sp = {}
    if isinstance(user_in.custom_screen_permissions, dict):
        for k, v in user_in.custom_screen_permissions.items():
            lvl = str(v or "").strip().upper()
            if k in VALID_MENU_KEYS and lvl in VALID_ACCESS_LEVELS:
                clean_custom_sp[k] = lvl
    if clean_custom_sp and not has_role(current_user, "SYSADMIN"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Kişi bazlı özel ekran yetkileri yalnızca Sistem Proje Yöneticisi (SYSADMIN) tarafından tanımlanabilir.",
        )

    clean_custom_caps = normalize_custom_capabilities(user_in.custom_capability_permissions)
    if clean_custom_caps and not has_role(current_user, "SYSADMIN"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Kişi bazlı özel alan/işlem yetkileri yalnızca Sistem Proje Yöneticisi (SYSADMIN) tarafından tanımlanabilir.",
        )

    manager_obj = None
    if user_in.manager_id is not None:
        if not has_role(current_user, "SYSADMIN"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Bağlı yönetici ataması yalnızca Sistem Proje Yöneticisi (SYSADMIN) tarafından yapılabilir.",
            )
        manager_obj = _validate_manager_no_cycle(db, None, user_in.manager_id)

    raw_password = (user_in.password or "").strip() or DEFAULT_PASSWORD
    user = User(
        username=user_in.username,
        email=email,
        phone=user_in.phone,
        full_name=user_in.full_name.strip(),
        department=user_in.department,
        manager_id=manager_obj.id if manager_obj else None,
        is_active=user_in.is_active,
        qualifications=user_in.qualifications or [],
        custom_screen_permissions=clean_custom_sp,
        custom_capability_permissions=clean_custom_caps,
        max_daily_hours=user_in.max_daily_hours,
        hashed_password=get_password_hash(raw_password),
    )
    user.replace_roles(roles)
    db.add(user)
    try:
        db.flush()
        db.add(
            AuditLog(
                user_id=current_user.id,
                entity_name="User",
                entity_id=user.id,
                action="CREATE_USER",
                new_values={
                    "username": user.username, "full_name": user.full_name,
                    "role": roles[0], "roles": roles,
                    **({"manager_id": manager_obj.id, "manager_name": manager_obj.full_name} if manager_obj else {}),
                    **({"custom_screen_permissions": clean_custom_sp} if clean_custom_sp else {}),
                    **({"custom_capability_permissions": clean_custom_caps} if clean_custom_caps else {}),
                },
                reason=f"{current_user.username} tarafından '{user.username}' kullanıcısı oluşturuldu.",
            )
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "Kullanıcı adı veya e-posta başka bir kullanıcıda kayıtlı.")
    db.refresh(user)
    enrich_user_with_permissions(user, db)
    attach_manager_hierarchy([user], db)
    return user


@router.put("/{user_id}", response_model=UserOut, summary="Kullanıcı Bilgilerini ve Şifresini Güncelle")
def update_user(
    user_id: int,
    user_in: UserUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user_admin_write),
):
    available_roles = {row.role_code for row in ensure_default_role_permissions(db)}
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Kullanıcı bulunamadı.")

    _protect_admin_account(user, current_user)
    contact_before = {"email": user.email, "phone": user.phone}
    previous_roles = user.roles

    is_protected_yigit = (user.username or "").strip().lower() in ("yigit", "yigit.kadir")
    is_self_sysadmin = user.id == current_user.id and has_role(current_user, "SYSADMIN")
    roles = user_in.roles
    if roles is None and user_in.role is not None:
        roles = list(dict.fromkeys([role_code(user_in.role), *previous_roles[1:]]))
    if roles is not None:
        _check_role_selection(roles, available_roles, current_user, previous_roles)
        if (is_protected_yigit or is_self_sysadmin) and "SYSADMIN" not in roles:
            raise HTTPException(400, "Ana sistem yöneticisinin veya kendi hesabınızın SYSADMIN rolü kaldırılamaz.")
        user.replace_roles(roles)

    if user_in.username is not None and user_in.username.lower() != user.username.lower():
        if is_protected_yigit:
            raise HTTPException(status_code=400, detail="Ana sistem yöneticisi ('yigit') kullanıcı adı değiştirilemez.")
        conflict = db.query(User).filter(func.lower(User.username) == user_in.username.lower(), User.id != user_id).first()
        if conflict:
            raise HTTPException(status_code=400, detail=f"'{user_in.username}' kullanıcı adı zaten kullanımda.")
        user.username = user_in.username

    if "email" in user_in.model_fields_set:
        clean_email = user_in.email.lower() if user_in.email else None
        if clean_email:
            conflict = db.query(User).filter(func.lower(User.email) == clean_email.lower(), User.id != user_id).first()
            if conflict:
                raise HTTPException(status_code=400, detail="Bu e-posta adresi başka bir kullanıcıda kayıtlı.")
        user.email = clean_email

    if "phone" in user_in.model_fields_set:
        user.phone = user_in.phone

    if user_in.full_name is not None:
        user.full_name = user_in.full_name.strip()
    if user_in.department is not None:
        user.department = user_in.department.strip() if user_in.department else None
    if user_in.is_active is not None:
        if (is_protected_yigit or user.id == current_user.id) and not user_in.is_active:
            raise HTTPException(
                status_code=400,
                detail="Ana sistem yöneticisi ('yigit') veya kendi aktif oturum hesabınızı pasife alamazsınız.",
            )
        user.is_active = user_in.is_active
    if user_in.qualifications is not None:
        user.qualifications = user_in.qualifications
    previous_custom_sp = dict(user.custom_screen_permissions or {})
    previous_custom_caps = normalize_custom_capabilities(user.custom_capability_permissions)
    previous_manager_id = user.manager_id
    previous_manager_obj = db.get(User, previous_manager_id) if previous_manager_id else None
    previous_manager_name = previous_manager_obj.full_name if previous_manager_obj else None

    if "manager_id" in user_in.model_fields_set:
        new_mgr_id = user_in.manager_id
        if new_mgr_id != previous_manager_id:
            if not has_role(current_user, "SYSADMIN"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Bağlı yönetici bilgisini yalnızca Sistem Proje Yöneticisi (SYSADMIN) değiştirebilir.",
                )
            _validate_manager_no_cycle(db, user.id, new_mgr_id)
            user.manager_id = new_mgr_id

    if "custom_screen_permissions" in user_in.model_fields_set:
        clean_custom_sp = {}
        if isinstance(user_in.custom_screen_permissions, dict):
            for k, v in user_in.custom_screen_permissions.items():
                lvl = str(v or "").strip().upper()
                if k in VALID_MENU_KEYS and lvl in VALID_ACCESS_LEVELS:
                    clean_custom_sp[k] = lvl
        if clean_custom_sp != previous_custom_sp and not has_role(current_user, "SYSADMIN"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Kişi bazlı özel ekran yetkilerini yalnızca Sistem Proje Yöneticisi (SYSADMIN) değiştirebilir.",
            )
        user.custom_screen_permissions = clean_custom_sp
    if "custom_capability_permissions" in user_in.model_fields_set:
        clean_custom_caps = normalize_custom_capabilities(user_in.custom_capability_permissions)
        if clean_custom_caps != previous_custom_caps and not has_role(current_user, "SYSADMIN"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Kişi bazlı özel alan/işlem yetkilerini yalnızca Sistem Proje Yöneticisi (SYSADMIN) değiştirebilir.",
            )
        user.custom_capability_permissions = clean_custom_caps
    if user_in.max_daily_hours is not None:
        user.max_daily_hours = user_in.max_daily_hours
    if user_in.password and user_in.password.strip():
        user.hashed_password = get_password_hash(user_in.password.strip())
        from app.utils.security import revoke_user_sessions

        exclude_sid = getattr(request.state, "auth_session_id", None) if user.id == current_user.id else None
        revoke_user_sessions(db, user.id, reason="PASSWORD_CHANGED", exclude_sid=exclude_sid)
    if user_in.is_active is False:
        from app.utils.security import revoke_user_sessions

        revoke_user_sessions(db, user.id, reason="USER_DEACTIVATED")

    current_custom_sp = dict(user.custom_screen_permissions or {})
    current_custom_caps = normalize_custom_capabilities(user.custom_capability_permissions)
    current_manager_obj = db.get(User, user.manager_id) if user.manager_id else None
    current_manager_name = current_manager_obj.full_name if current_manager_obj else None
    manager_changed = user.manager_id != previous_manager_id
    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="User",
            entity_id=user.id,
            action="UPDATE_USER",
            old_values={
                **({"roles": previous_roles} if user.roles != previous_roles else {}),
                **({"manager_id": previous_manager_id, "manager_name": previous_manager_name} if manager_changed else {}),
                **({"custom_screen_permissions": previous_custom_sp} if current_custom_sp != previous_custom_sp else {}),
                **({"custom_capability_permissions": previous_custom_caps} if current_custom_caps != previous_custom_caps else {}),
                **{key: value for key, value in contact_before.items() if getattr(user, key) != value},
            } or None,
            new_values={
                "username": user.username, "full_name": user.full_name,
                "role": role_code(user.role), "roles": user.roles, "is_active": user.is_active,
                **({"manager_id": user.manager_id, "manager_name": current_manager_name} if manager_changed else {}),
                **({"custom_screen_permissions": current_custom_sp} if current_custom_sp != previous_custom_sp else {}),
                **({"custom_capability_permissions": current_custom_caps} if current_custom_caps != previous_custom_caps else {}),
                **{
                    key: getattr(user, key) for key, value in contact_before.items()
                    if getattr(user, key) != value
                },
            },
            reason=f"{current_user.username} tarafından '{user.username}' kullanıcısı güncellendi.",
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "Kullanıcı adı veya e-posta başka bir kullanıcıda kayıtlı.")
    db.refresh(user)
    enrich_user_with_permissions(user, db)
    attach_manager_hierarchy([user], db)
    return user


@router.delete("/{user_id}", summary="Kullanıcıyı Sil")
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user_admin_write),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Kullanıcı bulunamadı.")
    _protect_admin_account(user, current_user)
    if (user.username or "").strip().lower() in ("yigit", "yigit.kadir"):
        raise HTTPException(status_code=400, detail="Ana sistem yöneticisi ('yigit') silinemez.")
    if user.id == current_user.id:
        raise HTTPException(status_code=400, detail="Kendi aktif oturum hesabınızı silemezsiniz.")

    directed_count = db.query(Study).filter(Study.study_director_id == user.id).count()
    if directed_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"'{user.full_name}' {directed_count} GLP çalışmasında Çalışma Yöneticisi (SD) olarak kayıtlıdır. Denetim izi bütünlüğü için silinemez; pasife alabilirsiniz.",
        )

    deleted_username = user.username
    deleted_fullname = user.full_name
    deleted_email = user.email
    from datetime import datetime as _dt
    sub_rows = db.query(User).filter(User.manager_id == user.id).all()
    cleared_subordinate_ids = [s.id for s in sub_rows]
    if cleared_subordinate_ids:
        now_utc = _dt.utcnow()
        for sub in sub_rows:
            sub.manager_id = None
            sub.updated_at = now_utc
    for arow in db.query(AuditLog).filter(AuditLog.user_id == user_id).all():
        if not arow.actor_username:
            arow.actor_username = deleted_username
        if not arow.actor_name:
            arow.actor_name = deleted_fullname
        if not arow.user_email and deleted_email:
            arow.user_email = deleted_email
        arow.user_id = None
    db.flush()
    from app.models.auth_session import AuthSession

    db.query(AuthSession).filter(AuthSession.user_id == user_id).delete(synchronize_session=False)
    user.assigned_steps = []
    db.delete(user)
    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="User",
            entity_id=user_id,
            action="DELETE_USER",
            old_values={
                "username": deleted_username,
                "full_name": deleted_fullname,
                **({"cleared_subordinate_ids": cleared_subordinate_ids} if cleared_subordinate_ids else {}),
            },
            reason=f"{current_user.username} tarafından '{deleted_username}' kullanıcısı silindi.",
        )
    )
    db.commit()
    return {"status": "success", "message": f"'{deleted_username}' kullanıcısı silindi.", "deleted_id": user_id}
