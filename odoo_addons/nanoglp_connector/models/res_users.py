import logging

from odoo import Command, models

_logger = logging.getLogger(__name__)


class ResUsers(models.Model):
    _inherit = "res.users"

    def write(self, vals):
        deactivating_ids = []
        if "active" in vals and not vals["active"]:
            deactivating_ids = self.filtered(lambda u: u.active and not u._is_public()).ids

        result = super().write(vals)

        if deactivating_ids:
            group = self.env.ref("nanoglp_connector.group_nanoglp_user", raise_if_not_found=False)
            if group:
                group.sudo().write({"user_ids": [Command.unlink(uid) for uid in deactivating_ids]})
            self.env["nanoglp.sso.code"].sudo().purge_user_codes(deactivating_ids)
            launcher = self.env["nanoglp.launcher"].sudo()
            for uid in deactivating_ids:
                try:
                    launcher.notify_nanoglp_revoke(uid, event="odoo_user_deactivated")
                except Exception:
                    _logger.warning("NanoGLP backchannel revoke failed for deactivated Odoo user id=%s", uid)

        return result
