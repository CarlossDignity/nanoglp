import hashlib
import json
import logging
import secrets
import time
from urllib.parse import quote

import werkzeug.utils

from odoo import Command, SUPERUSER_ID, api, http
from odoo.addons.web.controllers.session import Session
from odoo.http import Response, request
from odoo.modules.registry import Registry
import odoo.service.db as db_service

_logger = logging.getLogger(__name__)
ACCESS_GROUP_XMLID = "nanoglp_connector.group_nanoglp_user"
SSO_BINDING_COOKIE = "nanoglp_sso_bind"


def _sha256_hex(value):
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def _is_https_request():
    if request.httprequest.scheme == "https":
        return True
    proto = (request.httprequest.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
    return proto == "https"


def _json_response(payload, status=200, extra_headers=None):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Cache-Control": "no-store, no-cache, must-revalidate",
        "Pragma": "no-cache",
    }
    if extra_headers:
        headers.update(extra_headers)
    return Response(body, status=status, headers=headers)


def _signed_json_response(launcher, payload, *, method="POST", path="", request_nonce="", status=200):
    resp_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    resp_ts = str(int(time.time()))
    resp_nonce = secrets.token_hex(16)
    resp_sig = launcher.sign_payload(
        resp_ts,
        resp_nonce,
        resp_bytes,
        method=method,
        path=path,
        request_nonce=request_nonce,
    )
    return Response(
        resp_bytes,
        status=status,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "X-Odoo-Timestamp": resp_ts,
            "X-SSO-Nonce": resp_nonce,
            "X-SSO-Request-Nonce": request_nonce,
            "X-Odoo-Signature": resp_sig,
        },
    )


def _resolve_verified_db():
    header_db = (request.httprequest.headers.get("X-Odoo-Db") or "").strip()
    requested_db = header_db or (request.db or "").strip()
    available_dbs = db_service.list_dbs(force=True)
    if not requested_db and len(available_dbs) == 1:
        requested_db = available_dbs[0]
    if not requested_db or requested_db not in available_dbs or (request.db and header_db and header_db != request.db):
        return None
    return requested_db


class NanoGlpSsoController(http.Controller):
    @http.route("/nanoglp/sso/start", type="http", auth="user", methods=["GET"], csrf=False)
    def sso_start(self, **kwargs):
        uid = request.session.uid
        user = request.env.user
        if not uid or not user or not user.exists() or not user.active or user._is_public() or user.share:
            return Response(
                "Oturum doğrulanamadı.",
                status=401,
                headers={"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"},
            )

        launcher = request.env["nanoglp.launcher"].sudo()
        if not launcher.user_has_nanoglp_access(user):
            return Response(
                "NanoGLP uygulama erişim yetkiniz bulunmamaktadır. Lütfen GLP yöneticisi ile iletişime geçin.",
                status=403,
                headers={"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"},
            )

        base_url = launcher.get_configured_base_url()
        if not base_url:
            return Response(
                "NanoGLP adresi Odoo ayarlarında henüz yapılandırılmadı.",
                status=503,
                headers={"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"},
            )

        if not launcher.is_sso_configured():
            return Response(
                "Odoo SSO sunucu yapılandırması eksik.",
                status=503,
                headers={"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"},
            )

        odoo_session_hash = (
            request.env["nanoglp.sso.session"]
            .sudo()
            .register_session(user, request.session.sid, request.session.db)
        )
        if not odoo_session_hash:
            return Response(
                "Odoo oturumu doğrulanamadı.",
                status=401,
                headers={"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"},
            )
        raw_code, raw_state, raw_binding, _ = (
            request.env["nanoglp.sso.code"]
            .sudo()
            .issue_code_for_user(user, odoo_session_hash=odoo_session_hash)
        )
        callback_url = (
            f"{base_url}/sso/odoo/callback"
            f"?code={quote(raw_code, safe='')}&state={quote(raw_state, safe='')}"
        )
        resp = werkzeug.utils.redirect(callback_url, code=303)
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.set_cookie(
            SSO_BINDING_COOKIE,
            raw_binding,
            max_age=max(60, launcher.get_sso_code_ttl() + 30),
            path=launcher.get_sso_binding_cookie_path(),
            httponly=True,
            samesite="Lax",
            secure=_is_https_request(),
        )
        return resp

    @http.route("/nanoglp/sso/verify", type="http", auth="none", methods=["POST"], csrf=False)
    def sso_verify(self, **kwargs):
        raw_body = request.httprequest.get_data(cache=True) or b""
        ts_header = (request.httprequest.headers.get("X-NanoGLP-Timestamp") or "").strip()
        nonce_header = (request.httprequest.headers.get("X-SSO-Nonce") or "").strip()
        sig_header = (request.httprequest.headers.get("X-NanoGLP-Signature") or "").strip()
        requested_db = _resolve_verified_db()
        if not requested_db:
            return _json_response({"verified": False, "error": "invalid_database"}, status=400)

        registry = Registry(requested_db)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            launcher = env["nanoglp.launcher"].sudo()

            if not launcher.verify_signed_request(
                ts_header, nonce_header, raw_body, sig_header, method="POST", path="/nanoglp/sso/verify"
            ):
                cr.commit()
                return _json_response({"verified": False, "error": "unauthorized"}, status=401)

            try:
                body_json = json.loads(raw_body.decode("utf-8"))
            except Exception:
                cr.commit()
                return _json_response({"verified": False, "error": "invalid_payload"}, status=400)

            raw_code = body_json.get("code") if isinstance(body_json, dict) else None
            raw_state = body_json.get("state") if isinstance(body_json, dict) else None
            binding_hash = body_json.get("binding_hash") if isinstance(body_json, dict) else None
            client_ip = request.httprequest.remote_addr or ""
            consumed = (
                env["nanoglp.sso.code"]
                .sudo()
                .consume_code(raw_code, raw_state, binding_hash, client_ip=client_ip)
            )
            cr.commit()

            if not consumed:
                return _json_response({"verified": False, "error": "invalid_or_expired_code"}, status=401)

            user = env["res.users"].sudo().browse(consumed["user_id"])
            if not user.exists() or not user.active or user._is_public() or user.share:
                return _json_response({"verified": False, "error": "user_inactive"}, status=403)

            if not launcher.user_has_nanoglp_access(user):
                return _json_response({"verified": False, "error": "access_denied"}, status=403)

            response_payload = {
                "verified": True,
                "odoo_instance_uuid": consumed["odoo_instance_uuid"],
                "odoo_db": consumed["odoo_db"],
                "odoo_user_id": user.id,
                "odoo_session_hash": consumed["odoo_session_hash"],
                "odoo_login": user.login,
                "odoo_name": user.name,
                "odoo_active": bool(user.active),
                "issued_at": int(time.time()),
            }
            return _signed_json_response(
                launcher,
                response_payload,
                method="POST",
                path="/nanoglp/sso/verify",
                request_nonce=nonce_header,
                status=200,
            )

    @http.route("/nanoglp/sso/session-check", type="http", auth="none", methods=["POST"], csrf=False)
    def sso_session_check(self, **kwargs):
        """Server-to-server HMAC+nonce liveness check for existing GLP SSO sessions."""
        raw_body = request.httprequest.get_data(cache=True) or b""
        ts_header = (request.httprequest.headers.get("X-NanoGLP-Timestamp") or "").strip()
        nonce_header = (request.httprequest.headers.get("X-SSO-Nonce") or "").strip()
        sig_header = (request.httprequest.headers.get("X-NanoGLP-Signature") or "").strip()
        requested_db = _resolve_verified_db()
        if not requested_db:
            return _json_response({"error": "invalid_database"}, status=400)

        registry = Registry(requested_db)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            launcher = env["nanoglp.launcher"].sudo()

            if not launcher.verify_signed_request(
                ts_header, nonce_header, raw_body, sig_header, method="POST", path="/nanoglp/sso/session-check"
            ):
                cr.commit()
                return _json_response({"error": "unauthorized"}, status=401)

            cr.commit()
            try:
                body_json = json.loads(raw_body.decode("utf-8"))
            except Exception:
                return _json_response({"error": "invalid_payload"}, status=400)

            odoo_uid = body_json.get("odoo_user_id") if isinstance(body_json, dict) else None
            if not isinstance(odoo_uid, int) or isinstance(odoo_uid, bool) or odoo_uid <= 0:
                return _json_response({"error": "invalid_odoo_user_id"}, status=422)

            odoo_session_hash = (body_json.get("odoo_session_hash") or "").strip() if isinstance(body_json, dict) else ""
            is_active, _reason = (
                env["nanoglp.sso.session"]
                .sudo()
                .validate_live_odoo_session(odoo_uid, odoo_session_hash, requested_db)
            )
            cr.commit()
            return _signed_json_response(
                launcher,
                {
                    "odoo_instance_uuid": launcher.get_odoo_instance_uuid(),
                    "odoo_db": requested_db,
                    "odoo_user_id": odoo_uid,
                    "active": bool(is_active),
                    "checked_at": int(time.time()),
                },
                method="POST",
                path="/nanoglp/sso/session-check",
                request_nonce=nonce_header,
                status=200,
            )

    @http.route("/nanoglp/sso/users", type="http", auth="none", methods=["POST"], csrf=False)
    def sso_users_directory(self, **kwargs):
        raw_body = request.httprequest.get_data(cache=True) or b""
        ts_header = (request.httprequest.headers.get("X-NanoGLP-Timestamp") or "").strip()
        nonce_header = (request.httprequest.headers.get("X-SSO-Nonce") or "").strip()
        sig_header = (request.httprequest.headers.get("X-NanoGLP-Signature") or "").strip()
        requested_db = _resolve_verified_db()
        if not requested_db:
            return _json_response({"error": "invalid_database"}, status=400)

        registry = Registry(requested_db)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            launcher = env["nanoglp.launcher"].sudo()

            if not launcher.verify_signed_request(
                ts_header, nonce_header, raw_body, sig_header, method="POST", path="/nanoglp/sso/users"
            ):
                cr.commit()
                return _json_response({"error": "unauthorized"}, status=401)
            cr.commit()

            try:
                body_json = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            except Exception:
                return _json_response({"error": "invalid_payload"}, status=400)

            query = str((body_json or {}).get("query") or "").strip()[:120]
            try:
                limit = max(1, min(int((body_json or {}).get("limit") or 50), 200))
            except (TypeError, ValueError):
                limit = 50
            filter_uid = (body_json or {}).get("odoo_user_id")

            domain = [
                ("active", "=", True),
                ("share", "=", False),
                ("id", "!=", SUPERUSER_ID),
            ]
            if isinstance(filter_uid, int) and not isinstance(filter_uid, bool) and filter_uid > 0:
                domain.append(("id", "=", filter_uid))
            elif query:
                domain.extend(["|", "|", ("name", "ilike", query), ("login", "ilike", query), ("email", "ilike", query)])

            users = env["res.users"].sudo().search(domain, order="name asc, id asc", limit=limit)
            group = env.ref(ACCESS_GROUP_XMLID, raise_if_not_found=False)
            group_user_ids = set(group.sudo().user_ids.ids) if group else set()

            items = [
                {
                    "odoo_user_id": u.id,
                    "odoo_name": u.name or "",
                    "odoo_login": u.login or "",
                    "odoo_email": (u.email or "").strip() or None,
                    "has_nanoglp_access": u.id in group_user_ids,
                }
                for u in users
            ]

            payload = {
                "odoo_instance_uuid": launcher.get_odoo_instance_uuid(),
                "odoo_db": requested_db,
                "users": items,
            }
            return _signed_json_response(
                launcher,
                payload,
                method="POST",
                path="/nanoglp/sso/users",
                request_nonce=nonce_header,
                status=200,
            )

    @http.route("/nanoglp/sso/access-sync", type="http", auth="none", methods=["POST"], csrf=False)
    def sso_access_sync(self, **kwargs):
        raw_body = request.httprequest.get_data(cache=True) or b""
        ts_header = (request.httprequest.headers.get("X-NanoGLP-Timestamp") or "").strip()
        nonce_header = (request.httprequest.headers.get("X-SSO-Nonce") or "").strip()
        sig_header = (request.httprequest.headers.get("X-NanoGLP-Signature") or "").strip()
        requested_db = _resolve_verified_db()
        if not requested_db:
            return _json_response({"error": "invalid_database"}, status=400)

        registry = Registry(requested_db)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            launcher = env["nanoglp.launcher"].sudo()

            if not launcher.verify_signed_request(
                ts_header, nonce_header, raw_body, sig_header, method="POST", path="/nanoglp/sso/access-sync"
            ):
                cr.commit()
                return _json_response({"error": "unauthorized"}, status=401)

            try:
                body_json = json.loads(raw_body.decode("utf-8"))
            except Exception:
                cr.commit()
                return _json_response({"error": "invalid_payload"}, status=400)

            if not isinstance(body_json, dict):
                cr.commit()
                return _json_response({"error": "invalid_payload"}, status=400)

            odoo_uid = body_json.get("odoo_user_id")
            grant_access = bool(body_json.get("grant_access"))
            if not isinstance(odoo_uid, int) or isinstance(odoo_uid, bool) or odoo_uid <= 0:
                cr.commit()
                return _json_response({"error": "invalid_odoo_user_id"}, status=422)

            group = env.ref(ACCESS_GROUP_XMLID, raise_if_not_found=False)
            if not group:
                cr.commit()
                return _json_response({"error": "access_group_missing"}, status=500)

            user = env["res.users"].sudo().with_context(active_test=False).browse(odoo_uid)
            if not user.exists():
                cr.commit()
                return _json_response({"error": "user_not_found"}, status=404)

            if grant_access:
                if not user.active or user._is_public() or user.share:
                    cr.commit()
                    return _json_response({"error": "user_not_eligible"}, status=403)
                group.sudo().write({"user_ids": [Command.link(user.id)]})
            else:
                group.sudo().write({"user_ids": [Command.unlink(user.id)]})
                env["nanoglp.sso.code"].sudo().purge_user_codes([user.id])

            cr.commit()
            has_access = user.id in set(group.sudo().user_ids.ids)
            return _signed_json_response(
                launcher,
                {
                    "synced": True,
                    "odoo_instance_uuid": launcher.get_odoo_instance_uuid(),
                    "odoo_db": requested_db,
                    "odoo_user_id": user.id,
                    "has_nanoglp_access": has_access,
                },
                method="POST",
                path="/nanoglp/sso/access-sync",
                request_nonce=nonce_header,
                status=200,
            )


class NanoGlpSessionLogout(Session):
    @http.route("/web/session/logout", type="http", auth="none", readonly=False)
    def logout(self, redirect="/odoo"):
        uid = request.session.uid
        dbname = request.session.db
        odoo_session_hash = _sha256_hex(request.session.sid) if request.session.sid else ""
        response = super().logout(redirect=redirect)
        response.delete_cookie(SSO_BINDING_COOKIE, path="/")

        if uid and dbname:
            try:
                registry = Registry(dbname)
                with registry.cursor() as cr:
                    env = api.Environment(cr, SUPERUSER_ID, {})
                    launcher = env["nanoglp.launcher"].sudo()
                    response.delete_cookie(SSO_BINDING_COOKIE, path=launcher.get_sso_binding_cookie_path())
                    if odoo_session_hash:
                        env["nanoglp.sso.session"].sudo().revoke_session(odoo_session_hash)
                        env["nanoglp.sso.revoked.session"].sudo().record_logout(odoo_session_hash, user_id=uid)
                        env["nanoglp.sso.code"].sudo().purge_session_codes(odoo_session_hash)
                    launcher.notify_nanoglp_revoke(
                        uid,
                        event="odoo_logout",
                        db_name=dbname,
                        odoo_session_hash=odoo_session_hash,
                    )
                    cr.commit()
            except Exception:
                _logger.warning("NanoGLP SSO logout hook encountered an error for uid=%s", uid)

        return response
