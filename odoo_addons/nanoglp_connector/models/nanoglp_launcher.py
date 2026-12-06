import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from odoo import _, api, models
from odoo.exceptions import AccessError, ValidationError

_logger = logging.getLogger(__name__)

PARAM_BASE_URL = "nanoglp_connector.base_url"
URL_ACTION_XMLID = "nanoglp_connector.action_nanoglp_url"
SSO_START_PATH = "/nanoglp/sso/start"
ACCESS_GROUP_XMLID = "nanoglp_connector.group_nanoglp_user"


class NanoGlpLauncher(models.AbstractModel):
    _name = "nanoglp.launcher"
    _description = "NanoGLP Launcher & SSO Helper"

    @api.model
    def normalize_base_url(self, raw_url, raise_on_invalid=False):
        url = (raw_url or "").strip()
        if not url:
            return ""
        if url.startswith("/"):
            if url.startswith("//") or ".." in url or any(ch.isspace() for ch in url):
                if raise_on_invalid:
                    raise ValidationError(_("Geçersiz alt dizin yolu. Örnek: /glp"))
                return ""
            cleaned = "/" + url.strip("/")
            return "" if cleaned == "/" else cleaned

        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            if raise_on_invalid:
                raise ValidationError(
                    _(
                        "Geçerli bir NanoGLP adresi girin. Adres 'https://...', 'http://...' "
                        "veya aynı alan adı alt dizini ('/glp') biçiminde olmalıdır."
                    )
                )
            return ""
        return url.rstrip("/")

    @api.model
    def get_configured_base_url(self):
        icp = self.env["ir.config_parameter"].sudo()
        configured = icp.get_param(PARAM_BASE_URL, default="")
        if not configured:
            configured = os.environ.get("NANOGLP_BASE_URL", "")
        return self.normalize_base_url(configured, raise_on_invalid=False)

    @api.model
    def get_backchannel_url(self):
        raw = os.environ.get("NANOGLP_BACKCHANNEL_URL", "").strip()
        if raw:
            parsed = urlparse(raw)
            if parsed.scheme in ("http", "https") and parsed.netloc:
                return raw.rstrip("/")
        base = self.get_configured_base_url()
        if base.startswith(("http://", "https://")):
            return base
        return ""

    @api.model
    def get_sso_shared_secret(self):
        return (os.environ.get("NANOGLP_SSO_SHARED_SECRET") or "").strip()

    @api.model
    def get_sso_verification_secrets(self):
        """Return active verification secrets (primary + optional previous for zero-downtime key rotation)."""
        secrets_list = []
        for env_key in ("NANOGLP_SSO_SHARED_SECRET", "NANOGLP_SSO_SHARED_SECRET_PREVIOUS"):
            val = (os.environ.get(env_key) or "").strip()
            if len(val) >= 32 and val not in secrets_list:
                secrets_list.append(val)
        return secrets_list

    @api.model
    def get_sso_binding_cookie_path(self):
        base = self.get_configured_base_url()
        if not base:
            return "/api/v1/auth/sso/odoo/exchange"
        if base.startswith("/"):
            prefix = base.rstrip("/")
        else:
            prefix = (urlparse(base).path or "").rstrip("/")
        return f"{prefix}/api/v1/auth/sso/odoo/exchange" if prefix else "/api/v1/auth/sso/odoo/exchange"

    @api.model
    def get_sso_code_ttl(self):
        raw = os.environ.get("NANOGLP_SSO_CODE_TTL_SECONDS", "60")
        try:
            ttl = int(raw)
        except (TypeError, ValueError):
            ttl = 60
        return max(15, min(ttl, 120))

    @api.model
    def get_sso_max_clock_skew(self):
        raw = os.environ.get("NANOGLP_SSO_MAX_CLOCK_SKEW_SECONDS", "60")
        try:
            skew = int(raw)
        except (TypeError, ValueError):
            skew = 60
        return max(10, min(skew, 300))

    @api.model
    def is_sso_configured(self):
        secret = self.get_sso_shared_secret()
        return bool(self.get_configured_base_url() and len(secret) >= 32)

    @api.model
    def get_odoo_instance_uuid(self):
        return (
            self.env["ir.config_parameter"].sudo().get_param("database.uuid", default="") or ""
        ).strip()

    @api.model
    def user_has_nanoglp_access(self, user):
        if not user or not user.exists() or not user.active or user._is_public() or user.share:
            return False
        return user.has_group(ACCESS_GROUP_XMLID)

    @api.model
    def sign_payload(self, timestamp_str, nonce_str, body_bytes, method="POST", path="", request_nonce="", secret_override=None):
        secret = (secret_override if secret_override is not None else self.get_sso_shared_secret()).strip()
        if len(secret) < 32:
            raise ValueError("SSO shared secret is not configured.")
        if isinstance(body_bytes, str):
            body_bytes = body_bytes.encode("utf-8")
        clean_method = (method or "POST").strip().upper()
        clean_path = (path or "").strip()
        if request_nonce:
            prefix = f"{timestamp_str}.{nonce_str}.{request_nonce}.{clean_method}.{clean_path}."
        else:
            prefix = f"{timestamp_str}.{nonce_str}.{clean_method}.{clean_path}."
        message = prefix.encode("utf-8") + body_bytes
        return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()

    @api.model
    def verify_signed_request(self, timestamp_str, nonce_str, body_bytes, provided_signature, method="POST", path=""):
        """Verify timestamp freshness, method+path-bound HMAC-SHA256 (with rotation support), and single-use nonce."""
        candidates = self.get_sso_verification_secrets()
        if not candidates or not timestamp_str or not nonce_str or not provided_signature:
            return False
        try:
            ts = int(str(timestamp_str).strip())
        except (TypeError, ValueError):
            return False
        skew = self.get_sso_max_clock_skew()
        if abs(int(time.time()) - ts) > skew:
            return False
        clean_nonce = str(nonce_str).strip()
        if len(clean_nonce) < 16 or len(clean_nonce) > 128:
            return False
        provided = str(provided_signature).strip().lower()
        matched = False
        for candidate in candidates:
            expected = self.sign_payload(
                str(ts),
                clean_nonce,
                body_bytes,
                method=method,
                path=path,
                secret_override=candidate,
            )
            if hmac.compare_digest(expected, provided):
                matched = True
        if not matched:
            return False
        return self.env["nanoglp.sso.nonce"].sudo().claim_nonce(clean_nonce, ttl_seconds=max(120, skew * 2 + 30))

    @api.model
    def _dispatch_revoke_once(
        self,
        odoo_user_id,
        event="odoo_logout",
        instance_uuid=None,
        db_name=None,
        odoo_session_hash="",
        occurred_at=None,
    ):
        if not self.is_sso_configured():
            return False, "sso_not_configured"
        backchannel_base = self.get_backchannel_url()
        if not backchannel_base:
            return False, "backchannel_url_missing"

        revoke_path = "/api/v1/auth/sso/odoo/revoke"
        if backchannel_base.endswith(revoke_path):
            revoke_url = backchannel_base
        else:
            revoke_url = f"{backchannel_base}{revoke_path}"

        now_ts = int(time.time())
        payload = {
            "event": event,
            "odoo_instance_uuid": instance_uuid or self.get_odoo_instance_uuid(),
            "odoo_db": db_name or self.env.cr.dbname,
            "odoo_user_id": int(odoo_user_id),
            "odoo_session_hash": odoo_session_hash or None,
            "occurred_at": int(occurred_at) if occurred_at else now_ts,
            "revoked_at": now_ts,
        }
        body_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        ts = str(now_ts)
        nonce = secrets.token_hex(16)
        sig = self.sign_payload(ts, nonce, body_bytes, method="POST", path=revoke_path)

        req = urllib.request.Request(
            revoke_url,
            data=body_bytes,
            headers={
                "Content-Type": "application/json",
                "X-Odoo-Timestamp": ts,
                "X-SSO-Nonce": nonce,
                "X-Odoo-Signature": sig,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                if 200 <= resp.status < 300:
                    return True, ""
                return False, f"http_{resp.status}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return False, type(exc).__name__

    @api.model
    def notify_nanoglp_revoke(
        self,
        odoo_user_id,
        event="odoo_logout",
        instance_uuid=None,
        db_name=None,
        odoo_session_hash="",
    ):
        """Send an HMAC+nonce signed backchannel revoke; persist to retry outbox on failure."""
        resolved_uuid = instance_uuid or self.get_odoo_instance_uuid()
        resolved_db = db_name or self.env.cr.dbname
        occ_ts = int(time.time())
        ok, err = self._dispatch_revoke_once(
            odoo_user_id,
            event=event,
            instance_uuid=resolved_uuid,
            db_name=resolved_db,
            odoo_session_hash=odoo_session_hash,
            occurred_at=occ_ts,
        )
        if not ok and self.is_sso_configured():
            _logger.warning(
                "NanoGLP SSO backchannel revoke queued for retry (event=%s, odoo_user_id=%s, err=%s)",
                event,
                odoo_user_id,
                err,
            )
            self.env["nanoglp.sso.outbox"].sudo().enqueue_revoke(
                event=event,
                odoo_user_id=odoo_user_id,
                odoo_instance_uuid=resolved_uuid,
                odoo_db=resolved_db,
                odoo_session_hash=odoo_session_hash,
                error_text=err,
            )
        return ok

    @api.model
    def sync_url_action(self, base_url=None):
        action = self.env.ref(URL_ACTION_XMLID, raise_if_not_found=False)
        if not action:
            return False
        resolved_url = (
            self.normalize_base_url(base_url, raise_on_invalid=False)
            if base_url is not None
            else self.get_configured_base_url()
        )
        sso_ready = bool(resolved_url and len(self.get_sso_shared_secret()) >= 32)
        target_url = SSO_START_PATH if sso_ready else (resolved_url or "/odoo")
        action.sudo().write({
            "url": target_url,
            "target": "self",
        })
        return True

    @api.model
    def get_launch_config(self):
        if not self.user_has_nanoglp_access(self.env.user):
            raise AccessError(_("NanoGLP uygulama erişim yetkiniz bulunmamaktadır."))
        base_url = self.get_configured_base_url()
        sso_configured = bool(base_url and len(self.get_sso_shared_secret()) >= 32)
        can_configure = self.env.user.has_group("base.group_system")
        result = {
            "base_url": base_url,
            "launch_url": SSO_START_PATH if sso_configured else base_url,
            "sso_configured": sso_configured,
            "is_configured": bool(base_url),
            "can_configure": can_configure,
        }
        if can_configure:
            result["odoo_instance_uuid"] = self.get_odoo_instance_uuid()
            result["odoo_db"] = self.env.cr.dbname
        return result
