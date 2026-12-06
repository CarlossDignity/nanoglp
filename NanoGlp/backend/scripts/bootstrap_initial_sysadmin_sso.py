"""One-time server-side bootstrap to bind the initial NanoGLP SYSADMIN account to an Odoo user.

Security properties:
- Runs strictly via server CLI (no public HTTP endpoint).
- One-time lock: refuses to execute if ANY active GLP SYSADMIN already has an active SSO mapping.
- Never promotes a non-SYSADMIN user and never grants SYSADMIN based on Odoo admin roles.
- Verifies target Odoo user via HMAC-SHA256 backchannel and syncs group_nanoglp_user in Odoo.
- Writes an AuditLog record for traceability.
"""
import argparse
import sys

from sqlalchemy import func

from app.config import settings
from app.database import SessionLocal
from app.main import _initialize_database
from app.models.audit_log import AuditLog
from app.models.user import User, has_role
from app.services.odoo_sso import (
    OdooSsoError,
    fetch_odoo_users_directory,
    is_odoo_sso_configured,
    sync_odoo_user_access,
)


def bootstrap_initial_sysadmin(glp_username: str, odoo_user_id: int, db=None) -> dict:
    if not is_odoo_sso_configured():
        raise RuntimeError(
            "Odoo SSO sunucu yapılandırması eksik (ODOO_SSO_ENABLED, ODOO_SSO_VERIFY_URL, "
            "ODOO_SSO_EXPECTED_INSTANCE_UUID, ODOO_SSO_EXPECTED_DB, ODOO_SSO_SHARED_SECRET gerekli)."
        )
    if not isinstance(odoo_user_id, int) or odoo_user_id <= 0:
        raise ValueError("Geçerli bir pozitif Odoo kullanıcı kimliği (--odoo-user-id) gereklidir.")

    clean_uname = (glp_username or "").strip().lower()
    if not clean_uname:
        raise ValueError("Geçerli bir NanoGLP kullanıcı adı (--glp-username) gereklidir.")

    owns_session = db is None
    session = SessionLocal() if owns_session else db
    try:
        # One-time lock: refuse if ANY active GLP SYSADMIN is already linked with SSO enabled
        all_active_users = session.query(User).filter(User.is_active.is_(True)).all()
        existing_sso_sysadmins = [
            u
            for u in all_active_users
            if has_role(u, "SYSADMIN") and u.odoo_user_id is not None and bool(u.sso_enabled)
        ]
        if existing_sso_sysadmins:
            raise RuntimeError(
                "Tek seferlik ilk SYSADMIN SSO kurulumu zaten tamamlanmış; güvenlik nedeniyle tekrar çalıştırılamaz."
            )

        target = session.query(User).filter(func.lower(User.username) == clean_uname).first()
        if target is None:
            raise LookupError(f"'{clean_uname}' kullanıcı adlı NanoGLP hesabı bulunamadı.")
        if not target.is_active:
            raise PermissionError(f"'{target.username}' NanoGLP hesabı pasif durumda.")
        if not has_role(target, "SYSADMIN"):
            raise PermissionError(
                f"'{target.username}' hesabı GLP SYSADMIN rolüne sahip değil; kurulum betiği rol yükseltmez."
            )

        expected_uuid = (settings.ODOO_SSO_EXPECTED_INSTANCE_UUID or "").strip()
        expected_db = (settings.ODOO_SSO_EXPECTED_DB or "").strip()

        conflict = (
            session.query(User)
            .filter(
                User.odoo_instance_uuid == expected_uuid,
                User.odoo_db == expected_db,
                User.odoo_user_id == odoo_user_id,
                User.id != target.id,
            )
            .first()
        )
        if conflict is not None:
            raise RuntimeError(f"Odoo #{odoo_user_id} zaten '{conflict.username}' hesabı ile eşleştirilmiş.")

        # Verify target Odoo user exists and is an active internal user via HMAC backchannel
        matches = fetch_odoo_users_directory(odoo_user_id=odoo_user_id, limit=1)
        if not matches:
            raise LookupError(f"Odoo #{odoo_user_id} aktif bir dahili Odoo kullanıcısı olarak doğrulanamadı.")
        odoo_user = matches[0]

        target.odoo_instance_uuid = expected_uuid
        target.odoo_db = expected_db
        target.odoo_user_id = odoo_user_id
        target.odoo_login_hint = odoo_user.get("odoo_login") or odoo_user.get("odoo_email")
        target.sso_enabled = True

        sync_odoo_user_access(odoo_user_id, grant_access=True)

        session.add(
            AuditLog(
                user_id=target.id,
                entity_name="User",
                entity_id=target.id,
                action="BOOTSTRAP_INITIAL_SYSADMIN_SSO",
                new_values={
                    "username": target.username,
                    "odoo_instance_uuid": expected_uuid,
                    "odoo_db": expected_db,
                    "odoo_user_id": odoo_user_id,
                    "sso_enabled": True,
                },
                reason=(
                    f"Sunucu taraflı tek seferlik kurulum ile ilk GLP SYSADMIN ('{target.username}') "
                    f"Odoo #{odoo_user_id} hesabıyla eşleştirildi ve Odoo erişim grubu senkronize edildi."
                ),
            )
        )
        session.commit()
        return {
            "status": "bootstrapped",
            "glp_user_id": target.id,
            "glp_username": target.username,
            "odoo_user_id": odoo_user_id,
            "odoo_db": expected_db,
        }
    except (OdooSsoError, Exception):
        session.rollback()
        raise
    finally:
        if owns_session:
            session.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="İlk NanoGLP SYSADMIN hesabını kalıcı bir Odoo kullanıcısıyla tek seferlik eşleştirir."
    )
    parser.add_argument("--glp-username", required=True, help="Mevcut aktif GLP SYSADMIN kullanıcı adı")
    parser.add_argument("--odoo-user-id", required=True, type=int, help="Kalıcı Odoo kullanıcı ID (res.users.id)")
    args = parser.parse_args(argv)

    _initialize_database()
    try:
        result = bootstrap_initial_sysadmin(args.glp_username, args.odoo_user_id)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(
        f"OK: Initial SYSADMIN '{result['glp_username']}' linked to Odoo #{result['odoo_user_id']} "
        f"(db={result['odoo_db']})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
