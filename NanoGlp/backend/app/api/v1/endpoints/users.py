from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.database import get_db
from app.models.audit_log import AuditLog
from app.services.odoo_sso import (
    OdooSsoError,
    enqueue_access_sync_retry,
    fetch_odoo_users_directory,
    is_odoo_sso_configured,
    revoke_user_sessions,
    supersede_pending_access_syncs,
    sync_odoo_user_access,
)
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


def _apply_odoo_mapping(
    db: Session,
    user: User,
    payload,
    actor: User,
    *,
    is_create: bool = False,
) -> dict:
    fields_set = payload.model_fields_set
    odoo_fields = {"odoo_user_id", "odoo_instance_uuid", "odoo_db", "odoo_login_hint", "sso_enabled"}
    if not is_create and not (fields_set & odoo_fields):
        return {"changed": False, "revocation_reason": None, "audit_action": None, "old": None, "new": None}

    before = {
        "odoo_instance_uuid": user.odoo_instance_uuid,
        "odoo_db": user.odoo_db,
        "odoo_user_id": user.odoo_user_id,
        "odoo_login_hint": user.odoo_login_hint,
        "sso_enabled": bool(getattr(user, "sso_enabled", False)),
    }

    target_uid = payload.odoo_user_id if ("odoo_user_id" in fields_set or is_create) else before["odoo_user_id"]
    target_uuid = payload.odoo_instance_uuid if ("odoo_instance_uuid" in fields_set or is_create) else before["odoo_instance_uuid"]
    target_db = payload.odoo_db if ("odoo_db" in fields_set or is_create) else before["odoo_db"]
    target_hint = payload.odoo_login_hint if ("odoo_login_hint" in fields_set or is_create) else before["odoo_login_hint"]
    target_sso = (
        bool(payload.sso_enabled)
        if ("sso_enabled" in fields_set and payload.sso_enabled is not None)
        else (False if is_create else before["sso_enabled"])
    )

    if target_uid is None:
        if target_sso and ("sso_enabled" in fields_set and payload.sso_enabled is True):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Odoo SSO etkinleştirilebilmesi için kalıcı Odoo kullanıcı kimliği (ID) gereklidir.",
            )
        target_uuid = None
        target_db = None
        target_hint = None
        target_sso = False
    else:
        target_uuid = target_uuid or (settings.ODOO_SSO_EXPECTED_INSTANCE_UUID or "").strip() or None
        target_db = target_db or (settings.ODOO_SSO_EXPECTED_DB or "").strip() or None
        if not target_uuid or not target_db:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Odoo eşleştirmesi için Odoo kurulum kimliği (UUID) ve veritabanı adı gereklidir.",
            )
        conflict_q = db.query(User).filter(
            User.odoo_instance_uuid == target_uuid,
            User.odoo_db == target_db,
            User.odoo_user_id == target_uid,
        )
        if not is_create and user.id is not None:
            conflict_q = conflict_q.filter(User.id != user.id)
        conflict = conflict_q.first()
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Odoo kullanıcı kimliği (#{target_uid}) zaten '{conflict.username}' hesabı ile eşleştirilmiş.",
            )

    user.odoo_instance_uuid = target_uuid
    user.odoo_db = target_db
    user.odoo_user_id = target_uid
    user.odoo_login_hint = target_hint
    user.sso_enabled = target_sso

    after = {
        "odoo_instance_uuid": user.odoo_instance_uuid,
        "odoo_db": user.odoo_db,
        "odoo_user_id": user.odoo_user_id,
        "odoo_login_hint": user.odoo_login_hint,
        "sso_enabled": bool(user.sso_enabled),
    }

    revocation_reason = None
    audit_action = None
    if not is_create:
        before_tuple = (before["odoo_instance_uuid"], before["odoo_db"], before["odoo_user_id"])
        after_tuple = (after["odoo_instance_uuid"], after["odoo_db"], after["odoo_user_id"])
        if before["odoo_user_id"] is not None and after["odoo_user_id"] is None:
            revocation_reason = f"{actor.username} tarafından '{user.username}' kullanıcısının Odoo eşleştirmesi kaldırıldığı için aktif oturumlar iptal edildi."
            audit_action = "ODOO_MAPPING_REMOVED"
        elif before["odoo_user_id"] is not None and before_tuple != after_tuple:
            revocation_reason = f"{actor.username} tarafından '{user.username}' kullanıcısının Odoo kimlik eşleştirmesi değiştirildiği için aktif oturumlar iptal edildi."
            audit_action = "ODOO_MAPPING_UPDATED"
        elif before["sso_enabled"] and not after["sso_enabled"]:
            revocation_reason = f"{actor.username} tarafından '{user.username}' kullanıcısının Odoo SSO erişimi devre dışı bırakıldığı için aktif oturumlar iptal edildi."
            audit_action = "ODOO_SSO_DISABLED"

    return {
        "changed": before != after,
        "revocation_reason": revocation_reason,
        "audit_action": audit_action,
        "old": before,
        "new": after,
    }


def _sync_odoo_access_changes(
    db: Session,
    actor: User,
    target_user: User,
    before_state: dict,
    after_state: dict,
) -> None:
    if not is_odoo_sso_configured():
        return

    old_uid = before_state.get("odoo_user_id")
    new_uid = after_state.get("odoo_user_id")
    had_access = bool(before_state.get("is_active") and before_state.get("sso_enabled") and old_uid)
    has_access = bool(after_state.get("is_active") and after_state.get("sso_enabled") and new_uid)

    # Önce fail-closed olan yeni erişim tanımlamasını uygula; bu adım başarısız olursa
    # DB rollback olur ve önceki Odoo kullanıcısının mevcut erişim grubu bozulmamış olur.
    if new_uid and has_access and (not had_access or old_uid != new_uid):
        try:
            sync_odoo_user_access(new_uid, grant_access=True)
            supersede_pending_access_syncs(db, new_uid, reason="superseded_by_live_grant")
            db.add(
                AuditLog(
                    user_id=actor.id,
                    entity_name="User",
                    entity_id=target_user.id,
                    action="ODOO_ACCESS_GRANTED",
                    new_values={"username": target_user.username, "odoo_user_id": new_uid, "grant_access": True},
                    reason=f"{actor.username} işlemi sonrası Odoo #{new_uid} için NanoGLP uygulama erişim grubu tanımlandı.",
                )
            )
        except OdooSsoError as exc:
            db.rollback()
            raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    if old_uid and had_access and (old_uid != new_uid or not has_access):
        try:
            sync_odoo_user_access(old_uid, grant_access=False)
            supersede_pending_access_syncs(db, old_uid, reason="superseded_by_live_revoke")
            db.add(
                AuditLog(
                    user_id=actor.id,
                    entity_name="User",
                    entity_id=target_user.id,
                    action="ODOO_ACCESS_REVOKED",
                    new_values={"username": target_user.username, "odoo_user_id": old_uid, "grant_access": False},
                    reason=f"{actor.username} işlemi sonrası Odoo #{old_uid} için NanoGLP uygulama erişim grubu kaldırıldı.",
                )
            )
        except OdooSsoError as exc:
            # Yerel GLP iptali asla geri alınmaz; Odoo geçici erişilemezse kalıcı outbox kuyruğuna yazılır.
            enqueue_access_sync_retry(
                db,
                old_uid,
                grant_access=False,
                glp_user_id=target_user.id,
                error_text=exc.error_code,
            )
            db.add(
                AuditLog(
                    user_id=actor.id,
                    entity_name="User",
                    entity_id=target_user.id,
                    action="ODOO_ACCESS_REVOKE_QUEUED",
                    new_values={"username": target_user.username, "odoo_user_id": old_uid, "error": exc.error_code},
                    reason=f"Odoo geçici erişilemediği için Odoo #{old_uid} erişim iptali kalıcı yeniden deneme kuyruğuna alındı.",
                )
            )


@router.get("/sso-config", summary="Odoo SSO Sunucu Kimlik Yapılandırmasını Al (Yönetici)")
def get_users_sso_config(current_user: User = Depends(require_user_admin)):
    return {
        "auth_mode": settings.auth_mode,
        "enabled": is_odoo_sso_configured(),
        "local_login_enabled": settings.is_local_login_enabled,
        "password_management_enabled": settings.is_password_management_enabled,
        "expected_instance_uuid": (settings.ODOO_SSO_EXPECTED_INSTANCE_UUID or "").strip(),
        "expected_db": (settings.ODOO_SSO_EXPECTED_DB or "").strip(),
        "odoo_home_url": (settings.ODOO_HOME_URL or "/odoo").strip(),
    }


@router.get("/odoo-directory", summary="Odoo Aktif Dahili Kullanıcı Listesini Ara (Yönetici)")
def list_odoo_directory(
    q: Optional[str] = Query(default="", max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_user_admin),
):
    try:
        odoo_users = fetch_odoo_users_directory(query=q or "", limit=limit)
    except OdooSsoError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    expected_uuid = (settings.ODOO_SSO_EXPECTED_INSTANCE_UUID or "").strip()
    expected_db = (settings.ODOO_SSO_EXPECTED_DB or "").strip()
    mapped_rows = (
        db.query(User)
        .filter(
            User.odoo_instance_uuid == expected_uuid,
            User.odoo_db == expected_db,
            User.odoo_user_id.isnot(None),
        )
        .all()
    )
    mapped_by_uid = {row.odoo_user_id: row for row in mapped_rows}

    items = []
    for item in odoo_users:
        linked = mapped_by_uid.get(item["odoo_user_id"])
        items.append({
            **item,
            "mapped_glp_user_id": linked.id if linked else None,
            "mapped_glp_username": linked.username if linked else None,
            "mapped_glp_full_name": linked.full_name if linked else None,
            "mapped_glp_is_active": bool(linked.is_active) if linked else None,
            "mapped_glp_sso_enabled": bool(linked.sso_enabled) if linked else None,
        })
    return {"items": items, "total": len(items)}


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

    provided_password = (user_in.password or "").strip()
    if not settings.is_password_management_enabled:
        if provided_password:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="AUTH_MODE=odoo_only modunda GLP parolası tanımlanamaz; kimlik doğrulama yalnızca Odoo üzerinden yapılır.",
            )
        if user_in.odoo_user_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="AUTH_MODE=odoo_only modunda yeni GLP kullanıcısı bir Odoo hesabıyla eşleştirilmelidir.",
            )
        hashed_pw = None
    elif user_in.odoo_user_id is not None and not provided_password:
        hashed_pw = None
    else:
        raw_password = provided_password or DEFAULT_PASSWORD
        hashed_pw = get_password_hash(raw_password)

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
        hashed_password=hashed_pw,
        token_version=1,
    )
    user.replace_roles(roles)
    _apply_odoo_mapping(db, user, user_in, current_user, is_create=True)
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
                    "odoo_user_id": user.odoo_user_id,
                    "sso_enabled": bool(user.sso_enabled),
                    "passwordless_sso": hashed_pw is None,
                },
                reason=f"{current_user.username} tarafından '{user.username}' kullanıcısı oluşturuldu.",
            )
        )
        _sync_odoo_access_changes(
            db,
            current_user,
            user,
            before_state={"is_active": False, "sso_enabled": False, "odoo_user_id": None},
            after_state={"is_active": bool(user.is_active), "sso_enabled": bool(user.sso_enabled), "odoo_user_id": user.odoo_user_id},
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
    was_active = bool(user.is_active)
    before_access_state = {
        "is_active": was_active,
        "sso_enabled": bool(getattr(user, "sso_enabled", False)),
        "odoo_user_id": user.odoo_user_id,
    }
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
        if not settings.is_password_management_enabled:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="AUTH_MODE=odoo_only modunda GLP kullanıcı parolası değiştirilemez.",
            )
        user.hashed_password = get_password_hash(user_in.password.strip())

    mapping_result = _apply_odoo_mapping(db, user, user_in, current_user, is_create=False)

    if was_active and not user.is_active:
        revoke_user_sessions(
            db,
            user,
            reason=f"{current_user.username} tarafından '{user.username}' hesabı pasife alındığı için aktif oturumlar iptal edildi.",
            audit_action="USER_DEACTIVATED_REVOKE",
            actor_user_id=current_user.id,
        )
    elif mapping_result["revocation_reason"]:
        revoke_user_sessions(
            db,
            user,
            reason=mapping_result["revocation_reason"],
            audit_action=mapping_result["audit_action"] or "SSO_SESSION_REVOKED",
            actor_user_id=current_user.id,
            details={"old_mapping": mapping_result["old"], "new_mapping": mapping_result["new"]},
        )

    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="User",
            entity_id=user.id,
            action="UPDATE_USER",
            old_values={
                **({"roles": previous_roles} if user.roles != previous_roles else {}),
                **{key: value for key, value in contact_before.items() if getattr(user, key) != value},
                **({"odoo_mapping": mapping_result["old"]} if mapping_result["changed"] else {}),
            } or None,
            new_values={
                "username": user.username, "full_name": user.full_name,
                "role": role_code(user.role), "roles": user.roles, "is_active": user.is_active,
                "odoo_user_id": user.odoo_user_id,
                "sso_enabled": bool(user.sso_enabled),
                **{
                    key: getattr(user, key) for key, value in contact_before.items()
                    if getattr(user, key) != value
                },
            },
            reason=f"{current_user.username} tarafından '{user.username}' kullanıcısı güncellendi.",
        )
    )
    try:
        db.flush()
        _sync_odoo_access_changes(
            db,
            current_user,
            user,
            before_state=before_access_state,
            after_state={
                "is_active": bool(user.is_active),
                "sso_enabled": bool(getattr(user, "sso_enabled", False)),
                "odoo_user_id": user.odoo_user_id,
            },
        )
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
    deleted_odoo_uid = user.odoo_user_id
    had_odoo_access = bool(user.is_active and getattr(user, "sso_enabled", False) and deleted_odoo_uid)
    db.query(AuditLog).filter(AuditLog.user_id == user_id).update({AuditLog.user_id: None}, synchronize_session=False)
    user.assigned_steps = []
    db.delete(user)
    db.add(
        AuditLog(
            user_id=current_user.id,
            entity_name="User",
            entity_id=user_id,
            action="DELETE_USER",
            old_values={"username": deleted_username, "full_name": deleted_fullname, "odoo_user_id": deleted_odoo_uid},
            reason=f"{current_user.username} tarafından '{deleted_username}' kullanıcısı silindi.",
        )
    )
    if had_odoo_access and is_odoo_sso_configured():
        try:
            sync_odoo_user_access(deleted_odoo_uid, grant_access=False)
        except OdooSsoError as exc:
            enqueue_access_sync_retry(
                db,
                deleted_odoo_uid,
                grant_access=False,
                glp_user_id=user_id,
                error_text=exc.error_code,
            )
    db.commit()
    return {"status": "success", "message": f"'{deleted_username}' kullanıcısı silindi.", "deleted_id": user_id}
