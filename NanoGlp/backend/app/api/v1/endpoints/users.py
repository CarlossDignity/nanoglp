from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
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
from app.utils.security import (
    USER_ADMIN_ROLES,
    enrich_user_with_permissions,
    get_current_user,
    get_password_hash,
    require_sysadmin,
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
    if (set(codes) ^ old_codes) & USER_ADMIN_ROLES and not has_role(actor, *USER_ADMIN_ROLES):
        raise HTTPException(403, "Yönetici rolleri yalnızca yetkili sistem yöneticisi tarafından atanabilir veya kaldırılabilir.")


def _protect_admin_account(target: User, actor: User) -> None:
    if has_role(target, *USER_ADMIN_ROLES) and not has_role(actor, *USER_ADMIN_ROLES):
        raise HTTPException(403, "Yönetici hesaplarını yalnızca yetkili sistem yöneticisi değiştirebilir.")


@router.get("/roles", response_model=List[RolePermissionOut], summary="Tüm Rolleri ve Ekran Yetki Matrisini Listele")
def list_roles(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return ensure_default_role_permissions(db)


@router.post(
    "/roles",
    response_model=RolePermissionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Yeni Rol ve Ekran Yetkisi Oluştur (Sadece SYSADMIN)",
)
def create_role(
    role_in: RolePermissionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_sysadmin),
):
    ensure_default_role_permissions(db)
    code = role_in.role_code.strip().upper()
    if db.query(RolePermission).filter(func.upper(RolePermission.role_code) == code).first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{code}' rol kodu zaten tanımlı.",
        )
    clean_label = (role_in.role_label or "").strip()
    if not clean_label:
        raise HTTPException(status_code=400, detail="Rol görünen adı (Türkçe etiket) zorunludur.")

    clean_menus = [m for m in (role_in.allowed_menus or []) if m in VALID_MENU_KEYS]
    if not clean_menus and not role_in.screen_permissions:
        clean_menus = ["samples"]

    sp = build_screen_permissions(role_in.screen_permissions, clean_menus, bool(role_in.is_read_only))
    derived_menus, _, _, derived_ro = derive_menus_from_screen_permissions(sp)
    if not derived_menus:
        sp["samples"] = "READ" if role_in.is_read_only else "WRITE"
        derived_menus, _, _, derived_ro = derive_menus_from_screen_permissions(sp)

    row = RolePermission(
        role_code=code,
        role_label=clean_label,
        allowed_menus=derived_menus,
        screen_permissions=sp,
        is_read_only=derived_ro,
        is_system=False,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="RolePermission",
            entity_id=row.id,
            action="CREATE_ROLE_PERMISSION",
            new_values={
                "role_code": row.role_code,
                "role_label": row.role_label,
                "allowed_menus": row.allowed_menus,
                "screen_permissions": row.screen_permissions,
                "is_read_only": row.is_read_only,
            },
            reason=f"SYSADMIN ({current_user.username}) tarafından '{row.role_code}' ({row.role_label}) rolü oluşturuldu.",
        )
    )
    db.commit()
    return row


@router.put(
    "/roles/{role_code}",
    response_model=RolePermissionOut,
    summary="Rolün Ekran Yetkilerini ve Salt Okunur Durumunu Güncelle (Sadece SYSADMIN)",
)
def update_role(
    role_code: str,
    role_in: RolePermissionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_sysadmin),
):
    ensure_default_role_permissions(db)
    code = role_code.strip().upper()
    row = db.query(RolePermission).filter(func.upper(RolePermission.role_code) == code).first()
    if not row:
        raise HTTPException(status_code=404, detail=f"'{code}' rolü bulunamadı.")

    old_vals = {
        "role_label": row.role_label,
        "allowed_menus": list(row.allowed_menus or []),
        "screen_permissions": dict(row.screen_permissions or {}),
        "is_read_only": bool(row.is_read_only),
    }

    if role_in.role_label is not None and role_in.role_label.strip():
        row.role_label = role_in.role_label.strip()

    if role_in.screen_permissions is not None:
        sp = build_screen_permissions(role_in.screen_permissions, row.allowed_menus, bool(row.is_read_only))
        if code == "SYSADMIN":
            sp["users"] = "WRITE"
        derived_menus, _, _, derived_ro = derive_menus_from_screen_permissions(sp)
        row.screen_permissions = sp
        row.allowed_menus = derived_menus
        row.is_read_only = False if code == "SYSADMIN" else derived_ro
    else:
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

    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="RolePermission",
            entity_id=row.id,
            action="UPDATE_ROLE_PERMISSION",
            old_values=old_vals,
            new_values={
                "role_label": row.role_label,
                "allowed_menus": row.allowed_menus,
                "screen_permissions": row.screen_permissions,
                "is_read_only": row.is_read_only,
            },
            reason=f"SYSADMIN ({current_user.username}) tarafından '{row.role_code}' ekran yetkileri güncellendi.",
        )
    )
    db.commit()
    db.refresh(row)
    return row


@router.delete("/roles/{role_code}", summary="Özel Rolü Sil (Sadece SYSADMIN)")
def delete_role(
    role_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_sysadmin),
):
    ensure_default_role_permissions(db)
    code = role_code.strip().upper()
    row = db.query(RolePermission).filter(func.upper(RolePermission.role_code) == code).first()
    if not row:
        raise HTTPException(status_code=404, detail=f"'{code}' rolü bulunamadı.")
    if row.is_system:
        raise HTTPException(status_code=400, detail="Varsayılan sistem rolleri silinemez; ekran yetkilerini düzenleyebilirsiniz.")

    used_count = db.query(User).filter(User.with_role(code)).count()
    if used_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"'{code}' rolüne atanmış {used_count} kullanıcı bulunduğu için silinemez.",
        )

    rid = row.id
    db.delete(row)
    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="RolePermission",
            entity_id=rid,
            action="DELETE_ROLE_PERMISSION",
            old_values={"role_code": code, "role_label": row.role_label},
            reason=f"SYSADMIN ({current_user.username}) tarafından '{code}' rolü silindi.",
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

    raw_password = (user_in.password or "").strip() or DEFAULT_PASSWORD
    user = User(
        username=user_in.username,
        email=email,
        phone=user_in.phone,
        full_name=user_in.full_name.strip(),
        department=user_in.department,
        is_active=user_in.is_active,
        qualifications=user_in.qualifications or [],
        custom_screen_permissions=clean_custom_sp,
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
    return user


@router.put("/{user_id}", response_model=UserOut, summary="Kullanıcı Bilgilerini ve Şifresini Güncelle")
def update_user(
    user_id: int,
    user_in: UserUpdate,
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
    if "custom_screen_permissions" in user_in.model_fields_set:
        clean_custom_sp = {}
        if isinstance(user_in.custom_screen_permissions, dict):
            for k, v in user_in.custom_screen_permissions.items():
                lvl = str(v or "").strip().upper()
                if k in VALID_MENU_KEYS and lvl in VALID_ACCESS_LEVELS:
                    clean_custom_sp[k] = lvl
        user.custom_screen_permissions = clean_custom_sp
    if user_in.max_daily_hours is not None:
        user.max_daily_hours = user_in.max_daily_hours
    if user_in.password and user_in.password.strip():
        user.hashed_password = get_password_hash(user_in.password.strip())

    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="User",
            entity_id=user.id,
            action="UPDATE_USER",
            old_values={
                **({"roles": previous_roles} if user.roles != previous_roles else {}),
                **{key: value for key, value in contact_before.items() if getattr(user, key) != value},
            } or None,
            new_values={
                "username": user.username, "full_name": user.full_name,
                "role": role_code(user.role), "roles": user.roles, "is_active": user.is_active,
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
    for arow in db.query(AuditLog).filter(AuditLog.user_id == user_id).all():
        if not arow.actor_username:
            arow.actor_username = deleted_username
        if not arow.actor_name:
            arow.actor_name = deleted_fullname
        if not arow.user_email and deleted_email:
            arow.user_email = deleted_email
        arow.user_id = None
    db.flush()
    user.assigned_steps = []
    db.delete(user)
    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="User",
            entity_id=user_id,
            action="DELETE_USER",
            old_values={"username": deleted_username, "full_name": deleted_fullname},
            reason=f"{current_user.username} tarafından '{deleted_username}' kullanıcısı silindi.",
        )
    )
    db.commit()
    return {"status": "success", "message": f"'{deleted_username}' kullanıcısı silindi.", "deleted_id": user_id}
