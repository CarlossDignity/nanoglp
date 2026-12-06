{
    "name": "NanoGLP",
    "version": "19.0.5.0.0",
    "category": "Operations",
    "sequence": 10,
    "summary": "NanoGLP uygulamasını Odoo 19 SSO, erişim grubu senkronizasyonu ve aynı sekmede tam ekran açılış ile bağlar",
    "description": """
NanoGLP Connector for Odoo 19 Community (Hardened SSO, Access Sync & Outbox)
============================================================================

Odoo 19 Community içinde NanoGLP uygulamasını yalnızca yetkili kullanıcılar için
kendi ikonuyla sunar ve tek kullanımlık, state + tarayıcı çerez bağlı authorization code
tabanlı SSO ile aynı sekmede tam ekran olarak açar (iframe kullanılmaz).

Özellikler:
- Bağımsız Odoo uygulama erişim grubu (group_nanoglp_user); yetkisiz kullanıcılar menüyü göremez
- Kısa ömürlü, tek kullanımlık, SHA-256 hash'li authorization code + state + HttpOnly tarayıcı bağlama (/nanoglp/sso/start)
- HMAC-SHA256 + anti-replay nonce imzalı sunucular arası doğrulama (/nanoglp/sso/verify)
- Oturum canlılık kontrolü (/nanoglp/sso/session-check), dahili kullanıcı dizini (/nanoglp/sso/users) ve erişim grubu senkronizasyonu (/nanoglp/sso/access-sync)
- Oturum bazlı (sid) Odoo logout ve kullanıcı pasife alma anında kalıcı retry kuyruklu (outbox + ir.cron) NanoGLP backchannel oturum iptali
    """,
    "author": "NanoGLP Integration Team",
    "license": "LGPL-3",
    "depends": ["base", "base_setup", "web"],
    "data": [
        "security/nanoglp_security.xml",
        "security/ir.model.access.csv",
        "data/ir_cron.xml",
        "views/res_config_settings_views.xml",
        "views/nanoglp_menus.xml",
    ],
    "icon": "/nanoglp_connector/static/description/icon.png",
    "installable": True,
    "application": True,
    "auto_install": False,
}
