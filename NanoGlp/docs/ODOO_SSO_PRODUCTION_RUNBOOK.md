# NanoGLP — Odoo 19 SSO & `/glp/` Production Geçiş (Cutover) ve Rollback Kılavuzu

Bu doküman, NanoGLP'nin **iki ayrı fiziksel sunuculu** production mimarisinde önce mevcut canlı sistemi bozmadan (`AUTH_MODE=standalone`), ardından planlı geçişle **yalnızca Odoo 19 Community üzerinden** (`AUTH_MODE=odoo_only`, `https://odoo.nano-lab.com.tr/glp/`) güvenli devreye alınması, anahtar rotasyonu, yedeklenmesi ve gerektiğinde geri alınması (rollback) için standart operasyon prosedürüdür.

---

## 1. Hedef Mimari (İki Fiziksel Sunucu)

| Bileşen | Sunucu | Ağ Erişimi |
| --- | --- | --- |
| **Nginx Reverse Proxy (TLS 1.2/1.3)** | **Sunucu A (Odoo Sunucusu)** | Dış dünyaya yalnızca `443/tcp` (ve `80->443` yönlendirme) açık |
| **Odoo 19 Community + `nanoglp_connector` (`19.0.5.0.0`)** | **Sunucu A (Odoo Sunucusu)** | Yalnızca `127.0.0.1:8069` (Nginx + iç backchannel üzerinden) |
| **PostgreSQL 16 (Odoo DB)** | **Sunucu A** | Yalnızca lokal / dahili Docker ağı |
| **NanoGLP Backend (FastAPI + built `/glp/` static)** | **Sunucu B (NanoGLP Sunucusu)** | **Dış internete tamamen kapalı.** Yalnızca Sunucu A IP'sinden özel LAN / WireGuard / IPSec / mTLS ağı üzerinden erişilir (`<SERVER_B_PRIVATE_IP>:8000` veya iç TLS `8443`) |
| **NanoGLP SQLite DB + `uploads/`** | **Sunucu B** | Yalnızca Sunucu B diskinde kalıcı volume |

### Kritik Güvenlik İlkeleri & Güven Sınırları
- **Açık `AUTH_MODE` Politikası (Mevcut Canlı Sistemi Koruma):**
  - `AUTH_MODE=standalone` (**varsayılan**): Mevcut canlı NanoGLP Odoo geçişine kadar kesintisiz çalışmaya devam eder (`ENV=production` olsa dahi yerel giriş ve parola yönetimi açık kalır).
  - `AUTH_MODE=odoo_only`: Bağımsız `/api/v1/auth/login`, `/api/v1/auth/change-password`, kullanıcı oluşturma/güncellemede parola tanımlama (`403`) ve yerel (`auth_source != "odoo_sso"`) JWT'ler (`401`) kesinlikle kapatılır. Odoo SSO yapılandırması eksik veya `AUTH_MODE` değeri hatalıysa sistem **fail-closed** (`503`/`403`) davranır; asla standalone moda düşmez.
- **Sıfır Iframe:** NanoGLP aynı sekmede tam ekran açılır, `X-Frame-Options: DENY` korunur; kullanıcı üst menüdeki **Odoo'ya Dön** düğmesi ile `/odoo` ekranına döner.
- **Aynı Origin Güven Sınırı ve Reverse Proxy Çerez İzolasyonu (Odoo `/` ve NanoGLP `/glp/`):**
  - Her iki uygulama `https://odoo.nano-lab.com.tr` origin'ini paylaştığından tarayıcı tarafında aynı origin sınırındadır (Odoo'daki olası bir XSS `localStorage`'ı, NanoGLP'deki olası bir XSS ise aynı origin Odoo uçlarını etkileyebilir).
  - Önlemler: NanoGLP React kod tabanında sıfır `dangerouslySetInnerHTML`/`innerHTML`/`eval` kullanımı; Nginx `/glp/` üzerinde sıkı `Content-Security-Policy` (`script-src 'self'; object-src 'none'; frame-ancestors 'none'`); `nanoglp_sso_bind` HttpOnly çerezinin `Path=/glp/api/v1/auth/sso/odoo/exchange` olarak tek uç noktaya daraltılması; Nginx katmanında `/glp/` ve `/glp/sso/odoo/callback` isteklerinde `proxy_set_header Cookie "";` ile **tüm çerezlerin soyulması** ve yalnızca `/glp/api/v1/auth/sso/odoo/exchange` ucunda `map $cookie_nanoglp_sso_bind` üzerinden sadece `nanoglp_sso_bind` çerezinin iletilmesi (Odoo `session_id` çerezi NanoGLP sunucusuna ASLA aktarılmaz); GLP API'lerinin çerez yerine `Authorization: Bearer` kullanması.
- **Kısa Ömürlü SSO Token + Güvenli Yenileme + FM.084 Taslak Koruması:**
  - Her SSO JWT en fazla `ODOO_SSO_TOKEN_MAX_MINUTES=60` dk geçerlidir.
  - Aktif kullanıcıda süre dolmadan ~10 dk önce ve FM.084/SD kayıt tuşundan önce `POST /api/v1/auth/sso/odoo/refresh` çağrılır; bu uç nokta canlı Odoo `/nanoglp/sso/session-check` (`active`, `group_nanoglp_user` ve `nanoglp.sso.revoked.session`) doğrulaması yapar (Odoo kapalıysa fail-closed, asla çevrimdışı uzatmaz) ve toplam oturumu `ODOO_SSO_SESSION_MAX_HOURS=12` saatlik vardiya üst sınırıyla kısıtlar.
  - Uzun süreli FM.084 / SD Workspace veri girişinde değişiklikler `sessionStorage` taslağına yedeklenir; oturum süresi dolarsa form kapatılmaz, sayfa içi yeniden giriş uyarısıyla yeni sekmede Odoo girişi sonrası tek tıkla kayıt tamamlanır.
- **Uç Nokta Bağlı HMAC-SHA256, İlişkilendirme ve Outbox Sıralaması:**
  - Tüm sunucular arası istekler `timestamp.nonce.METHOD.PATH.body`, yanıtlar `timestamp.resp_nonce.req_nonce.METHOD.PATH.body` + `X-SSO-Request-Nonce` ile imzalanır ve kalıcı nonce tablolarıyla replay korumasına alınır.
  - Gecikmiş outbox mesajları güncel yetki/oturum durumunu bozamaz (`SsoSyncOutbox` güncel DB durumunu doğrular; Odoo→NanoGLP iptalleri `occurred_at` zaman damgasına göre kapsamlanır).
- **Log Sızıntı Koruması:** `/glp/sso/odoo/callback` endpoint'inde query string (`?code=...&state=...`) Nginx access log'una yazılmaz (`nanoglp_no_query`).

---

## 2. Yapılandırma Değişkenleri (Sıfır Hardcoded Sır)

> **Uyarı:** Aşağıdaki değerler şablondur. Tüm gizli anahtarları (`SECRET_KEY`, `NANOGLP_SSO_SHARED_SECRET`, `ODOO_SSO_SHARED_SECRET`) yalnızca hedef sunucuda `openssl rand -hex 32` ile üretin ve `chmod 600` izinli `.env` veya secret manager üzerinde saklayın.

### 2.1 Sunucu A — Odoo 19 (`nanoglp_connector` `19.0.5.0.0`)

| Değişken / Sistem Parametresi | Örnek Production Değeri | Açıklama |
| --- | --- | --- |
| `NANOGLP_SSO_SHARED_SECRET` | `<64-char-hex-secret>` | Sunucu B'deki `ODOO_SSO_SHARED_SECRET` ile birebir aynı olmalıdır |
| `NANOGLP_SSO_SHARED_SECRET_PREVIOUS` | *(boş — yalnızca rotasyon sırasında)* | Sıfır kesintili anahtar rotasyonu için önceki paylaşım anahtarı |
| `NANOGLP_BACKCHANNEL_URL` | `https://<SERVER_B_PRIVATE_HOST>` | NanoGLP özel ağ temel adresi (Odoo `/api/v1/auth/sso/odoo/revoke` yolunu ekler) |
| `NANOGLP_SSO_CODE_TTL_SECONDS` | `60` | Tek kullanımlık authorization code ömrü |
| `NANOGLP_SSO_MAX_CLOCK_SKEW_SECONDS` | `60` | HMAC zaman damgası sapma penceresi |
| Odoo Param: `nanoglp_connector.base_url` | `https://odoo.nano-lab.com.tr/glp` | Ayarlar → NanoGLP → NanoGLP URL |

Odoo `odoo.conf` içinde:
```ini
proxy_mode = True
```

### 2.2 Sunucu B — NanoGLP Backend & Frontend Build

**Frontend build (Sunucu B imajı / dağıtım derlemesi):**
```bash
VITE_BASE_PATH=/glp/ npm run build
```

**Backend `.env` (Sunucu B):**
```env
ENV=production
APP_ENV=production
DEBUG=false

# Aşamalı geçiş:
# - Odoo cutover tamamlanana kadar: AUTH_MODE=standalone
# - Odoo cutover anında:           AUTH_MODE=odoo_only
AUTH_MODE=odoo_only

# Mevcut GLP JWT sırrı (değiştirilirse mevcut oturumlar düşer)
SECRET_KEY=<mevcut-veya-yeni-64-char-hex>

# Yalnızca Odoo production origin'i
ALLOWED_ORIGINS=https://odoo.nano-lab.com.tr
ODOO_HOME_URL=https://odoo.nano-lab.com.tr/odoo
ODOO_SSO_START_URL=/nanoglp/sso/start
TRUSTED_PROXY_CIDRS=<SERVER_A_PRIVATE_IP>/32

# Odoo SSO & Backchannel (Sunucu A iç adresleri üzerinden)
ODOO_SSO_ENABLED=true
ODOO_SSO_SHARED_SECRET=<Sunucu-A-ile-ayni-64-char-hex>
ODOO_SSO_SHARED_SECRET_PREVIOUS=
ODOO_SSO_VERIFY_URL=https://<SERVER_A_PRIVATE_HOST>/nanoglp/sso/verify
ODOO_SSO_SESSION_CHECK_URL=https://<SERVER_A_PRIVATE_HOST>/nanoglp/sso/session-check
ODOO_SSO_DIRECTORY_URL=https://<SERVER_A_PRIVATE_HOST>/nanoglp/sso/users
ODOO_SSO_ACCESS_SYNC_URL=https://<SERVER_A_PRIVATE_HOST>/nanoglp/sso/access-sync
ODOO_SSO_EXPECTED_INSTANCE_UUID=<odoo-ir_config_parameter-database.uuid>
ODOO_SSO_EXPECTED_DB=<production-odoo-db-adi>
ODOO_SSO_TIMEOUT_SECONDS=5
ODOO_SSO_MAX_CLOCK_SKEW_SECONDS=60
ODOO_SSO_SESSION_RECHECK_SECONDS=300
ODOO_SSO_OUTAGE_GRACE_SECONDS=900
ODOO_SSO_TOKEN_MAX_MINUTES=60
ODOO_SSO_SESSION_MAX_HOURS=12

# Sunucu A iç TLS sertifikası özel CA ise:
# REQUESTS_CA_BUNDLE=/etc/ssl/certs/internal-ca.pem
```

> **Not — Odoo `database.uuid` değerini öğrenme (Sunucu A):**
> ```bash
> odoo shell -d <production-odoo-db-adi> --no-http <<'EOF'
> print(env['ir.config_parameter'].sudo().get_param('database.uuid'))
> EOF
> ```

---

## 3. Production Nginx Yapılandırması (Sunucu A — `odoo.nano-lab.com.tr`)

```nginx
# /etc/nginx/conf.d/odoo-nanoglp-logformat.conf
log_format nanoglp_no_query '$remote_addr - $remote_user [$time_local] '
                            '"$request_method $uri $server_protocol" $status $body_bytes_sent '
                            '"$http_referer" "$http_user_agent"';

# Reverse proxy çerez izolasyonu: yalnızca SSO exchange için nanoglp_sso_bind iletilir;
# Odoo session_id ve diğer çerezler Sunucu B (NanoGLP) backend'ine ASLA aktarılmaz.
map $cookie_nanoglp_sso_bind $nanoglp_bind_cookie_header {
    ""      "";
    default "nanoglp_sso_bind=$cookie_nanoglp_sso_bind";
}
```

```nginx
# /etc/nginx/sites-available/odoo.nano-lab.com.tr.conf
upstream odoo_app {
    server 127.0.0.1:8069;
}

upstream nanoglp_app {
    # Sunucu B özel LAN / WireGuard adresi (dış internete kapalı)
    server <SERVER_B_PRIVATE_IP>:8000;
}

server {
    listen 80;
    server_name odoo.nano-lab.com.tr;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name odoo.nano-lab.com.tr;

    ssl_certificate     /etc/letsencrypt/live/odoo.nano-lab.com.tr/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/odoo.nano-lab.com.tr/privkey.pem;
    ssl_protocols       TLSv1.2 TLSv1.3;

    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Content-Type-Options "nosniff" always;

    client_max_body_size 32m;
    proxy_read_timeout 600s;
    proxy_connect_timeout 30s;
    proxy_send_timeout 600s;

    # 1) İç backchannel endpoint'leri dış internetten KESİNLİKLE engellenir
    location ~ ^/nanoglp/sso/(verify|session-check|users|access-sync)$ {
        return 403;
    }
    location = /glp/api/v1/auth/sso/odoo/revoke {
        return 403;
    }

    # 2) SSO Exchange: yalnızca nanoglp_sso_bind çerezi iletilir; Odoo session_id aktarılmaz
    location = /glp/api/v1/auth/sso/odoo/exchange {
        proxy_pass http://nanoglp_app/api/v1/auth/sso/odoo/exchange;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Prefix /glp;
        proxy_set_header Cookie $nanoglp_bind_cookie_header;
        add_header Cache-Control "no-store, no-cache, must-revalidate" always;
    }

    # 3) SSO Callback: query string (?code=&state=) loglara ASLA yazılmaz; çerez iletilmez
    location = /glp/sso/odoo/callback {
        access_log /var/log/nginx/nanoglp_sso_callback.log nanoglp_no_query;
        proxy_pass http://nanoglp_app/sso/odoo/callback;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Prefix /glp;
        proxy_set_header Cookie "";
        add_header Cache-Control "no-store, no-cache, must-revalidate" always;
        add_header Referrer-Policy "no-referrer" always;
        add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; img-src 'self' data: blob:; font-src 'self' data: https://fonts.gstatic.com; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'" always;
    }

    # 4) /glp -> /glp/ yönlendirmesi
    location = /glp {
        return 301 /glp/;
    }

    # 5) NanoGLP alt dizini (/glp/ -> Sunucu B, tüm çerezler soyulur)
    location /glp/ {
        proxy_pass http://nanoglp_app/;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Prefix /glp;
        proxy_set_header Cookie "";
        add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; img-src 'self' data: blob:; font-src 'self' data: https://fonts.gstatic.com; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'" always;
        proxy_redirect off;
        proxy_buffering off;
    }

    # 6) Odoo 19 (varsayılan)
    location / {
        proxy_pass http://odoo_app;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host $http_host;
        proxy_redirect off;
    }
}
```

> **İki Sunucu Arası Backchannel İletişimi:** Sunucu B'den Sunucu A'ya gelen `/nanoglp/sso/*` çağrıları için Sunucu A'da yalnızca özel ağ arayüzünde dinleyen (`listen <SERVER_A_PRIVATE_IP>:8443 ssl;`) dahili bir Nginx server bloğu açın ve sadece `<SERVER_B_PRIVATE_IP>` IP'sine `allow` verip geri kalanını `deny all;` ile kapatın. Aynı şekilde Sunucu B'deki GLP portu sadece `<SERVER_A_PRIVATE_IP>` için erişilebilir olmalıdır.

---

## 4. Sıfır Kesintili HMAC Anahtar Rotasyonu (Key Rotation)

Paylaşılan HMAC sırrını (`NANOGLP_SSO_SHARED_SECRET` / `ODOO_SSO_SHARED_SECRET`) kesintisiz değiştirmek için:

1. Yeni 256-bit sır üretin (`openssl rand -hex 32` → `NEW_SECRET`).
2. **Adım 1 (Her iki sunucuda ikili kabul penceresi aç):**
   - Sunucu A (Odoo): `NANOGLP_SSO_SHARED_SECRET_PREVIOUS=<OLD_SECRET>`, `NANOGLP_SSO_SHARED_SECRET=<OLD_SECRET>` -> **önce** Sunucu B'de `ODOO_SSO_SHARED_SECRET_PREVIOUS=<OLD_SECRET>`, `ODOO_SSO_SHARED_SECRET=<NEW_SECRET>` yapın (veya önce her iki tarafta `PREVIOUS=<NEW_SECRET>` tanımlayıp yeniden başlatın).
   - En güvenli deterministik sıra:
     1. **Sunucu A ve Sunucu B'de:** `*_SHARED_SECRET=<OLD>`, `*_SHARED_SECRET_PREVIOUS=<NEW>` → her iki servisi sırayla reload edin (artık her iki sunucu da `NEW` imzalı istekleri doğrulayabilir).
     2. **Sunucu A ve Sunucu B'de:** `*_SHARED_SECRET=<NEW>`, `*_SHARED_SECRET_PREVIOUS=<OLD>` → her iki servisi sırayla reload edin (artık her iki sunucu `NEW` ile imzalar, geçiş anındaki `OLD` istekleri kabul eder).
     3. **5 dakika sonra (skew penceresi dolunca):** Her iki sunucudan `*_SHARED_SECRET_PREVIOUS` değerini temizleyip reload edin.

---

## 5. Geçiş Öncesi Yedekleme (Zorunlu)

### 5.1 Sunucu A (Odoo) Yedeği
```bash
TS=$(date +%Y%m%d_%H%M%S)
mkdir -p /var/backups/nanoglp_cutover_$TS
pg_dump -Fc -U odoo <production-odoo-db-adi> > /var/backups/nanoglp_cutover_$TS/odoo_db.dump
tar -czf /var/backups/nanoglp_cutover_$TS/odoo_filestore.tar.gz /var/lib/odoo/filestore/<production-odoo-db-adi>
```

### 5.2 Sunucu B (NanoGLP) Yedeği
```bash
TS=$(date +%Y%m%d_%H%M%S)
mkdir -p /var/backups/nanoglp_cutover_$TS
sqlite3 /app/data/nanolab_glp.db ".backup '/var/backups/nanoglp_cutover_$TS/nanolab_glp.db'"
tar -czf /var/backups/nanoglp_cutover_$TS/uploads.tar.gz /app/uploads
sha256sum /var/backups/nanoglp_cutover_$TS/* > /var/backups/nanoglp_cutover_$TS/SHA256SUMS
```

---

## 6. Adım Adım Aşamalı Production Geçiş (Cutover)

1. **Faz 0 (Mevcut Canlıyı Bozmadan Kod Dağıtımı):**
   - Yeni NanoGLP sürümü `AUTH_MODE=standalone` ile dağıtılabilir; mevcut canlı kullanıcılar kesintisiz çalışmaya devam eder, yeni SSO kolon ve tabloları mevcut verileri bozmadan eklenir.
2. **Faz 1 (Ağ ve Odoo Kurulumu — Sunucu A):**
   - Repo içindeki `odoo_addons/nanoglp_connector` (`19.0.5.0.0`) klasörünü Odoo `custom_addons` dizinine yerleştirin.
   - Odoo ortam değişkenlerini (`NANOGLP_SSO_SHARED_SECRET`, `NANOGLP_BACKCHANNEL_URL`) yükleyin ve modülü kurun/güncelleyin; Ayarlar → NanoGLP → `NanoGLP URL = https://odoo.nano-lab.com.tr/glp` kaydedin.
3. **Faz 2 (Sunucu B `/glp/` Build & İlk SYSADMIN Bootstrap):**
   - Frontend'i `VITE_BASE_PATH=/glp/ npm run build` ile derleyin.
   - Backend `.env` içinde Odoo SSO ayarlarını doldurun, ilk SYSADMIN eşleştirmesini tek seferlik CLI betiğiyle yapın:
     ```bash
     python -m scripts.bootstrap_initial_sysadmin_sso \
       --glp-username <sysadmin_kullanici_adi> \
       --odoo-user-id <odoo_sysadmin_uid>
     ```
4. **Faz 3 (Cutover — `AUTH_MODE=odoo_only` + Nginx Aktifleştirme):**
   - Sunucu B `.env` dosyasında `AUTH_MODE=odoo_only` ayarlayıp servisi yeniden başlatın ve Sunucu B'nin dış internet portunu firewall'dan kapatın.
   - Sunucu A'da `nginx -t && systemctl reload nginx` çalıştırın.
5. **Faz 4 (Kullanıcı Eşleştirme):**
   - İlk SYSADMIN `https://odoo.nano-lab.com.tr` → NanoGLP ile giriş yapar → **Kullanıcı Yönetimi** ekranındaki Odoo personel seçiciyle mevcut GLP personelini eşleştirir (`group_nanoglp_user` otomatik senkronize edilir).

---

## 7. Geçiş Sonrası Doğrulama Kontrol Listesi

- [ ] `https://odoo.nano-lab.com.tr/glp/api/v1/auth/sso/odoo/status` → `auth_mode: "odoo_only"`, `enabled: true`, `local_login_enabled: false`, `password_management_enabled: false`.
- [ ] `POST /glp/api/v1/auth/login` → HTTP `403`; `POST /glp/api/v1/auth/change-password` → HTTP `403`.
- [ ] Dışarıdan `/nanoglp/sso/{verify,session-check,users,access-sync}` ve `/glp/api/v1/auth/sso/odoo/revoke` → HTTP `403`.
- [ ] Yetkisiz Odoo kullanıcısı menüde NanoGLP görmüyor ve `/nanoglp/sso/start` → `403`.
- [ ] Yetkili kullanıcı Odoo → NanoGLP ile aynı sekmede tam ekran `/glp` açıyor; `F5` yenileme, `/glp/samples`, dosya yükleme, PDF önizleme, DOCX/XLSX indirme ve **Odoo'ya Dön** sorunsuz çalışıyor.
- [ ] İki cihazdan giriş yapıp 1. cihazda Odoo çıkışı yapınca 1. cihaz GLP JWT'si `401`, 2. cihaz `200`.
- [ ] Uzun FM.084 oturumunda `POST /glp/api/v1/auth/sso/odoo/refresh` canlı Odoo doğrulamasıyla oturumu kesintisiz yeniliyor.
- [ ] Nginx access log'unda `code=` veya `state=` parametresi görünmüyor.

---

## 8. Geri Alma (Rollback) Prosedürü

1. **Acil Erişim Geri Alma (En Hızlı):** Sunucu B'de `AUTH_MODE=standalone` yapıp servisi yeniden başlatın (eski kullanıcı parola hash'leri, roller, ekran yetkileri ve audit log kayıtları aynen korunmuştur).
2. **Nginx'i Eski Konfigürasyona Döndür (Sunucu A):** `/glp/` ve `/nanoglp/sso/*` bloklarını kaldırın, `nginx -t && systemctl reload nginx` çalıştırın.
3. **Veritabanı / İmaj Geri Yükleme (Gerekirse):**
   - NanoGLP servisini durdurun, önceki sürüm Docker imajını geri yükleyin ve gerekirse Bölüm 5.2'deki tutarlı SQLite yedeğini geri koyun:
     ```bash
     cp /var/backups/nanoglp_cutover_<TS>/nanolab_glp.db /app/data/nanolab_glp.db
     ```
   - Odoo tarafında gerekirse `nanoglp_connector` modülünü devre dışı bırakın veya Bölüm 5.1'deki `pg_dump` yedeğini geri yükleyin.
