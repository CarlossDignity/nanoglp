from datetime import datetime, timedelta, timezone
import hashlib
import secrets

from odoo import api, fields, models


class NanoGlpSsoCode(models.Model):
    _name = "nanoglp.sso.code"
    _description = "NanoGLP Single-Use SSO Authorization Code"
    _order = "id desc"

    code_hash = fields.Char(required=True, index=True, readonly=True)
    state_hash = fields.Char(required=True, index=True, readonly=True)
    binding_hash = fields.Char(required=True, readonly=True)
    odoo_session_hash = fields.Char(required=True, index=True, readonly=True)
    user_id = fields.Many2one(
        "res.users",
        required=True,
        ondelete="cascade",
        index=True,
        readonly=True,
    )
    odoo_instance_uuid = fields.Char(required=True, readonly=True)
    odoo_db = fields.Char(required=True, readonly=True)
    expires_at = fields.Datetime(required=True, index=True, readonly=True)
    consumed_at = fields.Datetime(readonly=True)
    consumed_by_ip = fields.Char(readonly=True)

    @staticmethod
    def sha256_hex(value):
        return hashlib.sha256((value or "").encode("utf-8")).hexdigest()

    @api.model
    def purge_expired_codes(self):
        cutoff = fields.Datetime.now() - timedelta(minutes=10)
        self.env.cr.execute(
            "DELETE FROM nanoglp_sso_code WHERE expires_at < %s",
            (cutoff,),
        )

    @api.model
    def purge_user_codes(self, user_ids):
        if not user_ids:
            return
        self.env.cr.execute(
            "DELETE FROM nanoglp_sso_code WHERE user_id = ANY(%s) AND consumed_at IS NULL",
            (list(user_ids),),
        )

    @api.model
    def purge_session_codes(self, odoo_session_hash):
        if not odoo_session_hash:
            return
        self.env.cr.execute(
            "DELETE FROM nanoglp_sso_code WHERE odoo_session_hash = %s AND consumed_at IS NULL",
            (odoo_session_hash,),
        )

    @api.model
    def issue_code_for_user(self, user, odoo_session_hash, ttl_seconds=None):
        """Issue a single-use authorization code bound to state, browser cookie nonce, and Odoo session."""
        self.purge_expired_codes()
        launcher = self.env["nanoglp.launcher"].sudo()
        ttl = ttl_seconds if ttl_seconds is not None else launcher.get_sso_code_ttl()
        instance_uuid = launcher.get_odoo_instance_uuid()
        db_name = self.env.cr.dbname

        raw_code = secrets.token_urlsafe(32)
        raw_state = secrets.token_urlsafe(24)
        raw_binding = secrets.token_urlsafe(32)
        expires_at = fields.Datetime.now() + timedelta(seconds=int(ttl))

        self.sudo().create({
            "code_hash": self.sha256_hex(raw_code),
            "state_hash": self.sha256_hex(raw_state),
            "binding_hash": self.sha256_hex(raw_binding),
            "odoo_session_hash": odoo_session_hash,
            "user_id": user.id,
            "odoo_instance_uuid": instance_uuid,
            "odoo_db": db_name,
            "expires_at": expires_at,
        })
        return raw_code, raw_state, raw_binding, expires_at

    @api.model
    def consume_code(self, raw_code, raw_state, binding_hash, client_ip=""):
        """Atomically consume a valid code only when state and browser binding hash match."""
        if (
            not raw_code
            or not isinstance(raw_code, str)
            or len(raw_code) < 16
            or len(raw_code) > 256
            or not raw_state
            or not isinstance(raw_state, str)
            or len(raw_state) < 16
            or len(raw_state) > 256
            or not binding_hash
            or not isinstance(binding_hash, str)
            or len(binding_hash) != 64
        ):
            return None

        code_hash = self.sha256_hex(raw_code.strip())
        state_hash = self.sha256_hex(raw_state.strip())
        clean_binding = binding_hash.strip().lower()
        now_utc = fields.Datetime.now()

        # Atomically claim the code by code_hash first so a mismatched state/binding
        # burns the code (prevents brute-force/oracle retries on an intercepted code).
        self.env.cr.execute(
            """
            UPDATE nanoglp_sso_code
               SET consumed_at = %s,
                   consumed_by_ip = %s
             WHERE code_hash = %s
               AND consumed_at IS NULL
               AND expires_at > %s
            RETURNING id, user_id, odoo_instance_uuid, odoo_db, state_hash, binding_hash, odoo_session_hash
            """,
            (now_utc, (client_ip or "")[:64], code_hash, now_utc),
        )
        row = self.env.cr.fetchone()
        if not row:
            return None

        import hmac
        if not hmac.compare_digest(row[4] or "", state_hash):
            return None
        if not hmac.compare_digest(row[5] or "", clean_binding):
            return None

        return {
            "id": row[0],
            "user_id": row[1],
            "odoo_instance_uuid": row[2],
            "odoo_db": row[3],
            "odoo_session_hash": row[6],
        }


class NanoGlpSsoNonce(models.Model):
    _name = "nanoglp.sso.nonce"
    _description = "NanoGLP HMAC Anti-Replay Nonce Registry"

    nonce_hash = fields.Char(required=True, index=True, readonly=True)
    expires_at = fields.Datetime(required=True, index=True, readonly=True)

    @api.model
    def claim_nonce(self, raw_nonce, ttl_seconds=180):
        """Atomically record a request nonce; returns False if replayed."""
        if not raw_nonce or not isinstance(raw_nonce, str) or len(raw_nonce) < 16 or len(raw_nonce) > 128:
            return False
        nonce_hash = hashlib.sha256(raw_nonce.strip().encode("utf-8")).hexdigest()
        now_utc = fields.Datetime.now()
        expires_at = now_utc + timedelta(seconds=int(ttl_seconds))

        # Ensure unique index exists for atomic ON CONFLICT replay protection
        self.env.cr.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS nanoglp_sso_nonce_hash_uniq ON nanoglp_sso_nonce (nonce_hash)"
        )
        self.env.cr.execute("DELETE FROM nanoglp_sso_nonce WHERE expires_at < %s", (now_utc,))
        self.env.cr.execute(
            """
            INSERT INTO nanoglp_sso_nonce (nonce_hash, expires_at, create_uid, create_date, write_uid, write_date)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (nonce_hash) DO NOTHING
            RETURNING id
            """,
            (nonce_hash, expires_at, self.env.uid, now_utc, self.env.uid, now_utc),
        )
        return bool(self.env.cr.fetchone())


class NanoGlpSsoRevokedSession(models.Model):
    _name = "nanoglp.sso.revoked.session"
    _description = "NanoGLP Logged-Out Odoo Session Hash Registry"

    session_hash = fields.Char(required=True, index=True, readonly=True)
    user_id = fields.Many2one("res.users", ondelete="cascade", index=True, readonly=True)
    expires_at = fields.Datetime(required=True, index=True, readonly=True)

    @api.model
    def record_logout(self, session_hash, user_id=None, ttl_hours=24):
        if not session_hash or not isinstance(session_hash, str):
            return False
        clean_hash = session_hash.strip().lower()[:128]
        if len(clean_hash) < 32:
            return False
        now_utc = fields.Datetime.now()
        expires_at = now_utc + timedelta(hours=int(ttl_hours))
        self.env.cr.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS nanoglp_sso_revoked_sess_hash_uniq "
            "ON nanoglp_sso_revoked_session (session_hash)"
        )
        self.env.cr.execute("DELETE FROM nanoglp_sso_revoked_session WHERE expires_at < %s", (now_utc,))
        self.env.cr.execute(
            """
            INSERT INTO nanoglp_sso_revoked_session (session_hash, user_id, expires_at, create_uid, create_date, write_uid, write_date)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (session_hash) DO NOTHING
            """,
            (clean_hash, int(user_id) if user_id else None, expires_at, self.env.uid, now_utc, self.env.uid, now_utc),
        )
        return True

    @api.model
    def is_session_revoked(self, session_hash):
        if not session_hash or not isinstance(session_hash, str):
            return False
        clean_hash = session_hash.strip().lower()[:128]
        now_utc = fields.Datetime.now()
        self.env.cr.execute(
            "SELECT 1 FROM nanoglp_sso_revoked_session WHERE session_hash = %s AND expires_at >= %s LIMIT 1",
            (clean_hash, now_utc),
        )
        return bool(self.env.cr.fetchone())


class NanoGlpSsoOutbox(models.Model):
    _name = "nanoglp.sso.outbox"
    _description = "NanoGLP Persistent Backchannel Revoke Retry Outbox"
    _order = "id asc"

    event = fields.Char(required=True, readonly=True)
    odoo_user_id = fields.Integer(required=True, index=True, readonly=True)
    odoo_session_hash = fields.Char(readonly=True)
    odoo_instance_uuid = fields.Char(required=True, readonly=True)
    odoo_db = fields.Char(required=True, readonly=True)
    occurred_at = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)
    status = fields.Selection(
        [("pending", "Pending"), ("sent", "Sent"), ("dead", "Dead")],
        default="pending",
        required=True,
        index=True,
    )
    attempts = fields.Integer(default=0, required=True)
    next_retry_at = fields.Datetime(required=True, index=True)
    last_error = fields.Char()

    @api.model
    def enqueue_revoke(
        self,
        event,
        odoo_user_id,
        odoo_instance_uuid,
        odoo_db,
        odoo_session_hash="",
        error_text="",
        occurred_at=None,
    ):
        now_utc = fields.Datetime.now()
        return self.sudo().create({
            "event": (event or "odoo_logout")[:64],
            "odoo_user_id": int(odoo_user_id),
            "odoo_session_hash": (odoo_session_hash or "")[:128] or False,
            "odoo_instance_uuid": odoo_instance_uuid,
            "odoo_db": odoo_db,
            "occurred_at": occurred_at or now_utc,
            "status": "pending",
            "attempts": 1,
            "next_retry_at": now_utc + timedelta(seconds=30),
            "last_error": (error_text or "")[:255],
        })

    @api.model
    def process_pending_outbox(self, limit=50):
        now_utc = fields.Datetime.now()
        launcher = self.env["nanoglp.launcher"].sudo()
        pending = self.sudo().search(
            [("status", "=", "pending"), ("next_retry_at", "<=", now_utc)],
            limit=limit,
            order="id asc",
        )
        processed = 0
        for row in pending:
            occ_dt = row.occurred_at or row.create_date or now_utc
            occ_ts = int(occ_dt.replace(tzinfo=timezone.utc).timestamp()) if isinstance(occ_dt, datetime) else int(now_utc.replace(tzinfo=timezone.utc).timestamp())
            dispatch_event = row.event
            # Kullanıcı gecikmiş mesaj gönderilmeden önce Odoo'da yeniden aktifleştirildiyse,
            # NanoGLP'deki sso_enabled bayrağını kapatmadan yalnızca olay öncesi eski oturumları temizle.
            if row.event in ("odoo_user_deactivated", "odoo_access_removed"):
                user = self.env["res.users"].sudo().with_context(active_test=False).browse(row.odoo_user_id)
                if user.exists() and launcher.user_has_nanoglp_access(user):
                    dispatch_event = "odoo_stale_session_cleanup"

            ok, err = launcher._dispatch_revoke_once(
                row.odoo_user_id,
                event=dispatch_event,
                instance_uuid=row.odoo_instance_uuid,
                db_name=row.odoo_db,
                odoo_session_hash=row.odoo_session_hash or "",
                occurred_at=occ_ts,
            )
            if ok:
                row.write({"status": "sent", "last_error": False})
                processed += 1
            else:
                next_attempts = row.attempts + 1
                if next_attempts >= 20:
                    row.write({"status": "dead", "attempts": next_attempts, "last_error": (err or "")[:255]})
                else:
                    backoff = min(3600, 30 * (2 ** min(next_attempts - 1, 7)))
                    row.write({
                        "attempts": next_attempts,
                        "next_retry_at": now_utc + timedelta(seconds=backoff),
                        "last_error": (err or "")[:255],
                    })
        return processed
