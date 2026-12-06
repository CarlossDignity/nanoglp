from odoo import api, fields, models

from .nanoglp_launcher import PARAM_BASE_URL


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    nanoglp_base_url = fields.Char(
        string="NanoGLP Adresi (URL veya Alt Dizin)",
        config_parameter=PARAM_BASE_URL,
        help=(
            "NanoGLP arayüzünün erişileceği kök adres (production reverse proxy altında '/glp' "
            "veya tam URL 'https://erp.example.com/glp'). Kaynak koda sabitlenmez."
        ),
    )
    nanoglp_sso_status = fields.Char(
        string="SSO Durumu",
        compute="_compute_nanoglp_sso_info",
    )
    nanoglp_odoo_instance_uuid = fields.Char(
        string="Odoo Kurulum Kimliği (UUID)",
        compute="_compute_nanoglp_sso_info",
    )
    nanoglp_odoo_db = fields.Char(
        string="Odoo Veritabanı Adı",
        compute="_compute_nanoglp_sso_info",
    )

    @api.depends("nanoglp_base_url")
    def _compute_nanoglp_sso_info(self):
        launcher = self.env["nanoglp.launcher"].sudo()
        sso_ready = len(launcher.get_sso_shared_secret()) >= 32
        uuid_val = launcher.get_odoo_instance_uuid()
        db_val = self.env.cr.dbname
        for record in self:
            record.nanoglp_sso_status = (
                "Aktif (Aynı sekmede tam ekran SSO; iframe kullanılmaz)"
                if sso_ready
                else "Pasif (NANOGLP_SSO_SHARED_SECRET ortam değişkeni gerekli)"
            )
            record.nanoglp_odoo_instance_uuid = uuid_val
            record.nanoglp_odoo_db = db_val

    @api.constrains("nanoglp_base_url")
    def _check_nanoglp_base_url(self):
        launcher = self.env["nanoglp.launcher"]
        for record in self:
            if record.nanoglp_base_url:
                launcher.normalize_base_url(record.nanoglp_base_url, raise_on_invalid=True)

    def set_values(self):
        launcher = self.env["nanoglp.launcher"]
        normalized_url = ""
        for record in self:
            if record.nanoglp_base_url:
                normalized_url = launcher.normalize_base_url(
                    record.nanoglp_base_url,
                    raise_on_invalid=True,
                )
                record.nanoglp_base_url = normalized_url
        res = super().set_values()
        launcher.sync_url_action(base_url=normalized_url)
        return res
