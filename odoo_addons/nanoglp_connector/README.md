# NanoGLP Odoo 19 Connector (`nanoglp_connector`)

Odoo 19 Community için taşınabilir, sürüm kontrollü NanoGLP SSO ve erişim yönetimi eklentisidir.

- **Sürüm:** `19.0.5.0.0`
- **Gereksinimler:** Odoo 19 Community (`base`, `web`, `base_setup`)
- **Varsayılan güvenlik:** Hardcoded `localhost`, şifre veya paylaşım anahtarı içermez; tüm adresler ve sırlar çevre değişkenlerinden veya Odoo Sistem Parametrelerinden okunur.

## Sağladığı Yetenekler

1. **Aynı Sekme Tam Ekran Başlatma (Iframe'siz):** Odoo uygulama menüsünden `/nanoglp/sso/start` uç noktasına yönlendirir (`X-Frame-Options: DENY` korunur).
2. **Güvenli SSO Authorization Code Akışı:**
   - Tek kullanımlık, kısa ömürlü (varsayılan 60 sn), atomik tüketilen kod (`nanoglp.sso.code`).
   - `state` parametresi ve daraltılmış yol kapsamlı (`<glp_prefix>/api/v1/auth/sso/odoo/exchange`) `HttpOnly; SameSite=Lax` (HTTPS'te `Secure`) `nanoglp_sso_bind` tarayıcı oturum bağlama çerezi.
3. **Uç Nokta Bağlı HMAC-SHA256 + Nonce + İstek-Yanıt İlişkilendirmeli Backchannel API'leri:**
   - İmza kapsamı: `timestamp.nonce.METHOD.PATH.body` (yanıtlarda `timestamp.resp_nonce.req_nonce.METHOD.PATH.body` + `X-SSO-Request-Nonce`).
   - Sıfır kesintili anahtar rotasyonu: `NANOGLP_SSO_SHARED_SECRET` (birincil imzalama ve doğrulama) + opsiyonel `NANOGLP_SSO_SHARED_SECRET_PREVIOUS` (ikincil doğrulama).
   - `POST /nanoglp/sso/verify`: Authorization code + state + tarayıcı binding hash doğrulaması.
   - `POST /nanoglp/sso/session-check`: Gerçek Odoo 19 oturum doğrulaması — `odoo_session_hash` zorunludur (eksik veya doğrulanamazsa `active: False`); `nanoglp.sso.session` (Fernet ile şifrelenmiş dahili `sid`, NanoGLP'ye asla gönderilmez) üzerinden `http.root.session_store` (`FilesystemSessionStore`) dosya varlığı, `http.SESSION_LIFETIME` süre aşımı, `res.device.log` cihaz iptali, `odoo.service.security.check_session` (parola değişikliği / güvenlik geçersizleştirmesi), kullanıcı aktifliği, `group_nanoglp_user` ve `nanoglp.sso.revoked.session` denetimi yapar.
   - `POST /nanoglp/sso/users`: NanoGLP yöneticileri için aktif dahili Odoo kullanıcı dizini.
   - `POST /nanoglp/sso/access-sync`: NanoGLP'den gelen yetki değişikliklerine göre `nanoglp_connector.group_nanoglp_user` grup senkronizasyonu.
   - `nanoglp.sso.nonce` tablosu ile PostgreSQL `ON CONFLICT DO NOTHING` atomik replay koruması.
4. **Oturum Bazlı Çıkış ve Sıralama Korumalı Kalıcı Outbox:**
   - Odoo çıkışında (`/web/session/logout`) ilgili `odoo_session_hash` `nanoglp.sso.revoked.session` tablosuna kaydedilir ve yalnızca ilgili cihazın NanoGLP oturumu iptal edilir (çoklu cihaz oturumları korunur).
   - Odoo kullanıcısı pasife alındığında veya `group_nanoglp_user` yetkisi kaldırıldığında tüm cihazlardaki GLP oturumları iptal edilir.
   - Geçici ağ kesintilerinde başarısız iptal bildirimleri orijinal `occurred_at` zaman damgasıyla `nanoglp.sso.outbox` tablosunda saklanır ve 1 dakikalık `ir.cron` göreviyle yeniden denenir; kullanıcı yeniden aktifleştirildiyse gecikmiş eski mesaj güncel yetkileri ezmez (`odoo_stale_session_cleanup`).

## Taşınabilir Kurulum (Herhangi Bir Odoo 19 Sunucusu)

1. `odoo_addons/nanoglp_connector` klasörünü hedef Odoo sunucusunun `custom_addons` dizinine kopyalayın (veya `addons_path` içine bağlayın).
2. Odoo ortam değişkenlerini tanımlayın (gerçek sırları yalnızca sunucu ortamında/secret yöneticisinde tutun):

```bash
NANOGLP_SSO_SHARED_SECRET="<en-az-32-byte-rastgele-hex>"
# Sıfır kesintili anahtar rotasyonu sırasında opsiyonel eski anahtar:
# NANOGLP_SSO_SHARED_SECRET_PREVIOUS=""
NANOGLP_BACKCHANNEL_URL="https://<nanoglp-internal-host-veya-vpn-ip>"
NANOGLP_SSO_CODE_TTL_SECONDS="60"
NANOGLP_SSO_MAX_CLOCK_SKEW_SECONDS="60"
```

3. Modülü yükleyin / güncelleyin:

```bash
odoo -d <odoo_db_adi> -u nanoglp_connector --stop-after-init
```

4. Odoo → **Ayarlar → NanoGLP** ekranından `NanoGLP URL` değerini reverse proxy alt dizin yoluna ayarlayın:
   - Production: `https://odoo.nano-lab.com.tr/glp`

5. Ayrıntılı iki sunuculu kurulum, aşamalı `AUTH_MODE` geçişi, anahtar rotasyonu, Nginx yapılandırması, yedekleme ve rollback adımları için bkz: `NanoGlp/docs/ODOO_SSO_PRODUCTION_RUNBOOK.md`.
