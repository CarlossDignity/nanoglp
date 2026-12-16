# NanoGLP Sistem Geneli Denetim İzi (Audit Trail) Tasarım Belgesi

**Tarih:** 2026-12-16  
**Kapsam:** Yalnızca Sistem Yöneticisine (`SYSADMIN`) açık, sistem genelindeki tüm veri değişikliklerini (`Eski → Yeni`), silme/iptal, iş akışı, belge/OCR, onay, yetki/ayar değişikliklerini ve dışa aktarma işlemlerini yakalayan ve kişi/çalışma bazlı okunabilir biçimde sunan Denetim İzi altyapısı ve arayüzü.

---

## 1. Amaç ve Gerekçe

Sistem yöneticisi, GLP operasyonunda herhangi bir anda şu sorulara net, karmaşık olmayan ve eksiksiz yanıt alabilmelidir:
- **Çalışma bazlı:** *"X çalışmasında başından sonuna kim, ne zaman, hangi alanı eski değerden yeni değere değiştirdi; hangi belgeyi yükledi/indirdi; kim onayladı, iptal etti veya sildi?"*
- **Kişi bazlı:** *"X kullanıcısı belirli bir tarih aralığında sistemde hangi kayıtları açtı, güncelledi, sildi, iptal etti veya dışa aktardı?"*
- **Tam kapsam:** Yalnızca birkaç ana ekrandaki işlemler değil; sistemdeki tüm veri değiştiren işlemler ve dışa aktarmalar (Excel, Study Plan `.docx`, Taslak/Final Rapor `.docx`, FM.060 Sözleşme `.docx`, dosya indirmeleri) kayıt altında olmalıdır.
- **Katı erişim sınırları:** Bu ekran, menü öğesi, çekmece kısayolu ve arka uç uçları **yalnızca `SYSADMIN`** rolüne açık olmalıdır (`ADMIN`, `SALES`, `QA`, `STUDY_DIRECTOR`, `TFM`, `EXECUTIVE` dahil diğer tüm rollerde gizli ve HTTP `403`).

### Kapsam Dışı (Non-Goals)
- Mevcut `Giriş / Çıkış Kayıtları` (`/access-logs`) ekranının işlevsel akışının veya `user_access_logs` / `user_activity_sessions` mekanizmasının kaldırılması (yalnızca erişim yetkisi kullanıcı talebi doğrultusunda `Denetim İzi` ile birlikte katı `SYSADMIN` rolüne çekilir).
- Denetim kayıtlarının kullanıcı arayüzünden veya API üzerinden düzenlenmesi ya da silinmesi (`audit_logs` yalnızca eklenebilir / append-only kalır).
- Canlı `nanolab_glp.db` üzerinde yıkıcı şema değişikliği veya mevcut tarihsel `audit_logs` satırlarının silinmesi.

### Anti-Goals (Başarısızlık Kriterleri)
- Ham, okunaksız JSON dökümlerinin veya teknik sütun adlarının (`stored_status`, `sales_manager`, `rev01.steps.01`) kullanıcıya doğrudan gösterilmesi.
- Şifre, şifre özeti (`hashed_password`), JWT token veya gizli anahtarların denetim kaydına yazılması.
- Bir kayıt silindikten sonra o kaydın çalışma koduyla denetim geçmişinde bulunamaması.
- Aynı işlem için hem iş katmanı hem ORM kancası tarafından mükerrer iki kayıt üretilmesi veya önizleme küçük resimlerinin (page image) logu boğması.

---

## 2. Değerlendirilen Yaklaşımlar ve Seçim

| Yaklaşım | Özet | Artı / Eksi | Durum |
|---|---|---|---|
| **Yaklaşım A (Seçilen)** | **Hibrit Yakalama + Bağımsız `Denetim İzi` Ekranı + Çekmece Kısayolu:** İş katmanı `AuditLog` yazımları gerçek `Eski → Yeni` değerler + `study_code` + dışa aktarma loglarıyla zenginleştirilir; ayrıca SQLAlchemy `before_flush` ORM güvenlik ağı tüm tablo ekleme/güncelleme/silmelerini kaçırmadan yakalar. | Hem iş anlamı yüksek (ör. *"Adım 08 Sevkiyat Onayı verildi"*) hem de hiçbir veri değişikliği kaçmaz; ayrı ekran ve çekmece kısayolu hızlı inceleme sağlar. | **Onaylandı (Kullanıcı seçimi)** |
| **Yaklaşım B** | Yalnızca mevcut endpoint loglarını iyileştirip ekran eklemek (ORM kancası yok). | İleride eklenen yeni bir uç veya unutulan bir servis değişikliği kayıtsız kalabilir. | Elendi |
| **Yaklaşım C** | `Giriş / Çıkış Kayıtları` sayfasına ikinci sekme olarak eklemek. | Oturum bağlantı telemetrisi ile alan bazlı veri denetiminin filtreleri farklıdır (çalışma kodu, modül, alan farkı). | Elendi |

---

## 3. Mimari ve Teknik Tasarım

### 3.1 Veri Modeli ve Geriye Dönük Uyumlu Şema (`app/models/audit_log.py`)

Mevcut `audit_logs` tablosu ve tüm tarihsel satırları korunur. Aşağıdaki ek sütunlar nullable olarak eklenir ve mevcut `main.py` içindeki `_ensure_sqlite_columns` tarafından canlı SQLite açılışında otomatik eklenir:

| Sütun | Tip | Amaç |
|---|---|---|
| `actor_username` | `String(120)` | İşlemi yapan kullanıcı adı (kullanıcı silinse bile korunur) |
| `actor_name` | `String(255)` | İşlemi yapan ad-soyad (görüntüleme ve arama için) |
| `study_code` | `String(100)` | İlişkili resmî çalışma kodu veya birincil kod (kayıt silinse bile kalır) |
| `request_code` | `String(100)` | İlişkili talep kodu (`TLP...`); kod değişiminden önceki ve sonraki tüm geçmişin tek aramada bulunmasını sağlar |
| `category` | `String(40)` | Normalleştirilmiş işlem kategorisi (`CREATE`, `UPDATE`, `DELETE`, `CANCEL`, `WORKFLOW`, `DOCUMENT`, `APPROVAL`, `EXPORT`, `AUTH`, `SYSTEM`) |
| `module` | `String(40)` | Normalleştirilmiş modül (`SAMPLES`, `SALES_OPS`, `STUDIES`, `PLANNING`, `RAW_DATA`, `DOCUMENTS`, `USERS_ROLES`, `SETTINGS`, `AUTH`) |

`main.py` içinde idempotent indeksler oluşturulur:
- `ix_audit_logs_timestamp (timestamp)`
- `ix_audit_logs_study_code (study_code)`
- `ix_audit_logs_request_code (request_code)`
- `ix_audit_logs_user_id (user_id)`
- `ix_audit_logs_category (category)`
- `ix_audit_logs_module (module)`

**Tek Seferlik İdempotent Tarihsel Meta Veri Tamamlaması (Tasarım Kararı):**
- Mevcut `audit_logs` satırlarındaki ham kayıtlar (`old_values`, `new_values`, `reason`, `timestamp`) ve tüm operasyonel tablolar (`sample_records`, `studies`, `users` vb.) kesinlikle değiştirilmez.
- Yalnızca `RolePolicyUpdate("audit-logs-metadata-backfill-v1")` koruması altında, yeni eklenen 6 `NULL` meta veri sütunu (`actor_username`, `actor_name`, `study_code`, `request_code`, `category`, `module`) mevcut `users` / `sample_records` / `studies` / `documents` / `action` bilgisinden tek seferlik doldurulur.
- Böylece hem deploy öncesi tarihsel kayıtlar 1. günden itibaren kişi, çalışma kodu, kategori ve modül filtrelerinde anında görünür hem de `DELETE /api/v1/users/{id}` çalışmadan önce geçmiş aktör adları kalıcı olarak korunur (`users.py` kullanıcı silme ucu da silmeden önce ilgili satırlardaki boş `actor_username`/`actor_name` değerlerini garantiye alır).

### 3.2 İstek Aktör Bağlamı (`ContextVar`) ve Hibrit Yakalama Motoru (`app/services/audit_trail.py`)

1. **Aktör Bağlamı:**
   - `audit_trail.py` içinde `ContextVar` tabanlı aktör bilgisi (`user_id`, `username`, `full_name`, `email`) tutulur.
   - `app/main.py` HTTP middleware'i her istek başında bağlamı temizler, `finally` bloğunda sıfırlar.
   - `app/utils/security.py` içindeki `get_current_user` doğrulanan kullanıcıyı aktif bağlama yazar.
2. **Merkezi SQLAlchemy `before_flush` Dinleyicisi:**
   - Uygulama başlangıcında `SessionLocal` / `Session` üzerine tek kez bağlanır (idempotent kayıt).
   - **Aşama 1 — Açık `AuditLog` satırlarını otomatik zenginleştirme:** Aynı `flush` içinde iş katmanınca eklenmiş `AuditLog` satırlarında eksik olan `actor_username`, `actor_name`, `user_email`, `study_code`, `request_code`, `category`, `module` alanlarını aktif bağlamdan ve oturumdaki ilişkili `SampleRecord`/`Study`/`Document` nesnelerinden otomatik doldurur.
   - **Aşama 2 — Mükerrerlik koruması:** Aynı `flush` içinde açık bir `AuditLog` zaten kaydedilmiş `(entity_name, entity_id)` çiftlerini (ve `sample_sales_ops_rev01` / `SampleShipment` için ilgili `SampleRecord` güncellemelerini) işaretler.
   - **Aşama 3 — Kaçırılan ORM değişikliklerini otomatik yakalama:** İzleme dışı tablolar (`audit_logs`, `user_access_logs`, `user_activity_sessions`, `user_activity_opens`, `notifications`, `raw_data_compliance_alerts`, `role_policy_updates`) dışındaki tüm tablolarda açık log üretilmemiş `INSERT` (`ORM_CREATE`), `UPDATE` (`ORM_UPDATE`) ve `DELETE` (`ORM_DELETE`) olayları için sütun bazlı gerçek `old_values` ve `new_values` sözlükleriyle otomatik `AuditLog` oluşturur (bileşik anahtarlı tablolar için birincil `sample_id` / `study_id` veya `0` entity_id ile güvenli kayıt; aynı oturumda çoklu `flush` durumunda oturum bazlı mükerrerlik koruması).
   - **Gürültü ve Güvenlik Filtreleri:**
     - `User` tablosunda yalnızca `last_login_at`, `failed_login_attempts`, `locked_until` değiştiyse (oturum logları zaten ayrı yazıldığı için) ekstra `ORM_UPDATE` yazılmaz.
     - Hassas alan listesi (`hashed_password`, `password`, `password_hash`, `smtp_password`, `token`, `access_token`, `refresh_token`, `secret`, `api_key`, `reset_token`) asla ham değer olarak kaydedilmez; şifre alanı değiştiyse `old_values/new_values` içine yalnızca `"password_changed": True` yazılır.
     - `updated_at` gibi salt teknik zaman damgası sütunları tek başına değişiklik sayılmaz.
     - SQLite / test ortamlarında `bulk_delete` veya toplu update kullanılan yerlerde iş katmanı açık `AuditLog` yazar.

### 3.3 İş Katmanı Denetim Kayıtlarının Zenginleştirilmesi

1. **Numune & Çalışma Takip (`app/api/v1/endpoints/samples.py`):**
   - `POST /samples` (`CREATE_SAMPLE`): Yeni girilen tüm dolu alanları (`glp_type`, `quote_no`, `sales_manager`, `sponsor_name`, `study_note`, vb.) `new_values` içine yazar.
   - `PUT /samples/{id}` (`UPDATE_SAMPLE`): Değişiklik öncesi tüm düzenlenebilir `SampleRecord` alanlarının anlık görüntüsünü alır; değişiklik sonrasında yalnızca gerçekten değişen alanlar için `old_values={field: old_val}` ve `new_values={field: new_val, "changed": [...], "study_changed": [...], "propagated_to": [...]}` kaydeder (mevcut `report_reconciliation.py` uyumluluğu korunur). İlişkili diğer kayıtlara yayılan (`propagated`) TRM değişiklikleri için her hedef kayıt adına da gerçek `old_values → new_values` denetim kaydı düşülür.
   - `DELETE /samples/{id}` (`DELETE_SAMPLE`) ve `POST /samples/bulk-delete` (`BULK_DELETE_SAMPLES`): Silinen kaydın özet alanları (`study_code`, `request_code`, `sponsor_name`, `test_item_name`, `status`) `old_values` içinde saklanır; toplu silmede her silinen kayıt için `study_code` + `request_code` bağlantılı iz bırakılır ki silinen çalışmanın koduyla arandığında doğrudan bulunsun.
   - `PUT /samples/{id}/study-code` ve `PUT /samples/{id}/request-code`: Hem eski hem yeni kodlar + `study_code` / `request_code` sütunları yazılır.
2. **Satış & Operasyon Rev.01 (`app/services/sales_ops_workflow.py`):**
   - `_commit` içinde adım değişikliği sırasında değişen adım alanları (ör. `step_01.quote_no`, `step_02.sponsor_name`, `step_04.arrived_istanbul`, `step_08.approvals.receiving`, `step_09.cargo_note`, `step_10.invoice_no`, `cancelled.reason`), yüklenen dosya adları ve senkronlanan `SampleRecord` alanları için temiz `old_values` ve `new_values` fark sözlüğü kaydedilir (dev tam `rev01` JSON kopyası yerine kompakt fark; eski geçmiş kayıtlardaki tam `rev01` JSON'ları ise presenter tarafından geriye dönük çözülür).
3. **Eksik Kalan Yazma Uçları:**
   - `equipment.py` (`POST /equipment`, `POST /rooms`) ve `personnel.py` (`POST /personnel`): Yeni kayıt değerleriyle açık `AuditLog` üretir.
4. **Dışa Aktarma İşlemleri (`category="EXPORT"`):**
   - `GET /api/v1/samples/export.xlsx` → `EXPORT_SAMPLES_EXCEL` (dosya adı + dışa aktarılan satır sayısı).
   - `GET /api/v1/samples/{id}/study-plan-docx` ve `GET /api/v1/studies/{id}/export-study-plan` → `EXPORT_STUDY_PLAN_DOCX` (`study_code` + dosya adı).
   - `POST /api/v1/studies/{id}/fm084/draft`, `POST /api/v1/studies/{id}/fm084/{doc_id}/draft`, `GET /api/v1/studies/{id}/raw-data/draft-report` → `category="EXPORT"`, `study_code`, dosya adı.
   - `POST /api/v1/samples/{id}/sales-ops/step/06/generate-agreement` → `EXPORT_SPONSOR_AGREEMENT` (`study_code`, dosya adı).
   - Belge/ek dosya erişim ve indirme uçları (`sales-ops/files/{kind}`, `shipment/files/{kind}`, `shipment/customer-documents/{document_id}`, `samples/{id}/documents/{doc_id}/source`, `raw-verification/scan-batches/{batch_id}/pdf`, `fm084/{doc_id}/pdf`, akut/sensitizasyon/sitotoksisite kaynak PDF uçları) → `EXPORT_DOCUMENT_DOWNLOAD` (`category="EXPORT"`, `"Belge görüntülendi / indirildi"`, `study_code`, dosya adı, kaynak türü). **Tasarım Kararı:** Ön yüz önizleme modalı tam dosyayı sunucudan tek seferde çekip tarayıcı içinde kaydetmeye izin verdiği için tam dosya indirme/görüntüleme isteklerinin tamamı kaydedilir; buna karşılık satır içi sayfa küçük resimleri (`/pages/{page}/image`) log gürültüsü yaratmamak için hariç tutulur.

### 3.4 Okunabilir Türkçe Diff ve Sunum Motoru (`app/services/audit_presenter.py`)

Sunucu her `AuditLog` satırını doğrudan arayüzün tüketebileceği temiz yapıya dönüştürür:
```json
{
  "id": 142,
  "timestamp": "2026-12-16T12:04:18+00:00",
  "actor": { "id": 5, "username": "ilknur.toklu", "full_name": "İlknur Toklu", "email": "..." },
  "study_code": "GLP2026-059",
  "request_code": "TLP2026-014",
  "module": "SAMPLES",
  "module_label": "Numune Takip",
  "category": "UPDATE",
  "category_label": "Güncelleme",
  "action": "UPDATE_SAMPLE",
  "action_label": "Numune kaydı güncellendi",
  "summary": "İlknur Toklu, GLP2026-059 kaydında Çalışma Notu ve Satış Sorumlusu alanlarını güncelledi.",
  "reason": "...",
  "changes": [
    { "field": "study_note", "label": "Çalışma Notu", "old": "Boş", "new": "Müşteri haftaya ek numune gönderecek." },
    { "field": "sales_manager", "label": "Satış Sorumlusu", "old": "Büşra Nur Aksan", "new": "İlknur Toklu" }
  ],
  "entity_name": "SampleRecord",
  "entity_id": 59,
  "raw_old_values": { ... },
  "raw_new_values": { ... }
}
```
- **Türkçe Sözlükler:** Tüm bilinen aksiyon kodları (~60+ aksiyon), modüller, kategoriler, durum enumları (`EXPECTED → Beklenen`, `CANCELLED → İptal`, vb.) ve 100+ alan adı Türkçe etiketlere çevrilir. Bilinmeyen bir alan adı gelirse `snake_case` başlık biçimine çevrilir (asla ham hata üretmez).
- **Değer Biçimlendirme:** `None`/boş string → `"Boş"`, boolean → `"Evet"` / `"Hayır"`, ISO tarih → `"GG.AA.YYYY"`, liste/kişi nesneleri → okunabilir metin.
- **Geriye Dönük Çözümleme:** Yeni sütunları `NULL` olan eski `audit_logs` kayıtları için sayfa bazlı toplu sorguyla (`User`, `SampleRecord`, `Study`, `Document` — N+1 yok) `actor`, `study_code`, `category`, `module` ve (eski `sample_sales_ops_rev01` JSON'ları için) `changes` listesi otomatik çıkarılır.

### 3.5 Yalnız `SYSADMIN` API Uçları (`app/api/v1/endpoints/audit_logs.py` ve `access_logs.py`)

**Katı `SYSADMIN` Sınırı (Kullanıcı Onaylı Karar):** Hem `Denetim İzi` (`/audit-logs`) hem de `Giriş / Çıkış Kayıtları` (`/access-logs`) **yalnızca `SYSADMIN`** rolüne (Sistem Proje Yöneticisi) açık olacak, `ADMIN` dahil diğer tüm rollerde gizli ve HTTP `403` olacaktır:
- Backend: `app/utils/security.py` içinde `require_strict_sysadmin` (`has_role(user, "SYSADMIN")` — `ADMIN` dahil diğer tüm rollerde `403`). Hem `/api/v1/audit-logs*` hem `/api/v1/access-logs*` bu koruma ile çalışır (`/restrictions` ve `/users/roles` mevcut `require_sysadmin` davranışını korur).
- Frontend: `AuthContext` üzerinde `isStrictSysAdmin` (`hasRole('SYSADMIN')`), `Sidebar.jsx` / `UntitledShell.jsx` içinde `strictSysadminOnly: true` (hem `/audit-logs` hem `/access-logs`), `ProtectedRoute.jsx` içinde `strictSysadminOnly` prop'u ve `AccessLogs.jsx` içinde `isStrictSysAdmin` kontrolü. Mevcut `test_user_access_logs.py` ve `access-logs.test.mjs` testleri bu karara göre güncellenir.

Tüm `/api/v1/audit-logs` uçları `Depends(require_strict_sysadmin)` ile korunur (`SYSADMIN` dışı her rol — `ADMIN` dahil — `403`).

1. **`GET /api/v1/audit-logs`**
   - Sorgu parametreleri:
     - `user_id` (int) veya `actor` (str — ad-soyad, kullanıcı adı veya e-posta)
     - `study_code` (str — hem `study_code` hem `request_code` üzerinden eşleştirir; mevcut `SampleRecord`/`Study` kayıtlarından aynı çalışmanın diğer kodu da otomatik eklenir, böylece `GLP2026-059` arandığında kayıt henüz `TLP2026-014` iken yapılan işlemler de listelenir; çoklu testli ana taleplerde kardeş alt testlerin olayları karışmaz!)
     - `category` (`CREATE | UPDATE | DELETE | CANCEL | WORKFLOW | DOCUMENT | APPROVAL | EXPORT | AUTH | SYSTEM`)
     - `module` (`SAMPLES | SALES_OPS | STUDIES | PLANNING | RAW_DATA | DOCUMENTS | USERS_ROLES | SETTINGS | AUTH`)
     - `include_auth` (bool, default `false` — `category=AUTH` seçilmedikçe sıradan giriş/çıkış kayıtları veri denetim akışını boğmaz; istenirse tek tıkla açılır)
     - `date_from`, `date_to` (`Europe/Istanbul` yerel gün sınırları, `access_logs.py` ile aynı UTC dönüşüm mantığı)
     - `q` (serbest arama — özet, gerekçe, çalışma kodu, kullanıcı, eski/yeni metin)
     - `page` (≥1, default 1), `page_size` (1..100, default 50)
   - Yanıt: `{ total, page, page_size, timezone: "Europe/Istanbul", items: [...] }`.
2. **`GET /api/v1/audit-logs/filters`**
   - Arayüzdeki **Kişi** ve **Çalışma** açılır filtreleri için tek seferde tüm kullanıcıları (`users`) ve denetim kaydı/aktif kaydı bulunan çalışma kodlarını (`studies`, silinmiş çalışmalar dahil!) döner.

### 3.6 Ön Yüz Tasarımı (`Denetim İzi` Ekranı ve Güvenlik)

1. **Katı `SYSADMIN` Menü ve Rota Koruması:**
   - `Sidebar.jsx` içindeki `Yönetim` grubunda hem `Giriş / Çıkış Kayıtları` (`/access-logs`) hem yeni `Denetim İzi` (`/audit-logs`, `History` ikonu, `bg-[#7F56D9]`) öğeleri `strictSysadminOnly: true` ile işaretlenir.
   - `Sidebar.jsx` ve `UntitledShell.jsx` içinde `item.strictSysadminOnly` kontrolü `isStrictSysAdmin` (yalnız `SYSADMIN`) kontrol eder.
   - `App.jsx` içinde hem `/access-logs` hem `/audit-logs` rotaları `<ProtectedRoute strictSysadminOnly>` ile korunur; `AccessLogs.jsx` ve `AuditLogs.jsx` `isStrictSysAdmin` kontrolünü kullanır.
2. **`AuditLogs.jsx` Ekran Düzeni:**
   - **Üst Başlık:** `Denetim İzi` + açıklama + `"Yenile"` + `"Oturum olaylarını göster"` geçiş anahtarı.
   - **Filtre Çubuğu (mevcut modern `FilterDropdown` bileşenini yeniden kullanır):**
     - Serbest arama kutusu (`Çalışma kodu, kişi, alan veya açıklama ara…`)
     - **Kişi** aranabilir `FilterDropdown` (seçilince yalnız o kişinin yaptığı tüm işlemler listelenir)
     - **Çalışma** aranabilir `FilterDropdown` (aktif + silinmiş tüm çalışma/talep kodları; URL `?study_code=...` ile ön-seçilebilir)
     - **İşlem Türü** `FilterDropdown` (`Tümü`, `Oluşturma`, `Güncelleme`, `Silme`, `İptal`, `İş Akışı`, `Belge / OCR`, `Onay`, `Dışa Aktarma`)
     - **Modül** `FilterDropdown` (`Tümü`, `Numune Takip`, `Satış & Operasyon`, `GLP Çalışmaları`, `Planlama`, `Ham Veri`, `Belgeler`, `Kullanıcı & Roller`, `Sistem Ayarları`)
     - **Tarih aralığı** (`Başlangıç – Bitiş` + hızlı kısayollar: `Bugün`, `Son 7 Gün`, `Son 30 Gün`, `Tümü` — varsayılan: `Son 30 Gün`)
   - **Anlaşılır Olay Akışı (Timeline Kartları):**
     - Her kayıt okunabilir tek kartta gösterilir:
       - Sol/üst satır: **Zaman (`GG.AA.YYYY SS:DD:ss`, Europe/Istanbul)** · **İşlem Rozeti** (renkli) · **Modül etiketi** · **Çalışma Kodu rozeti** (tıklanınca o çalışmaya filtreler) · **Kişi adı** (tıklanınca o kişiye filtreler).
       - Orta satır: Açık Türkçe özet cümlesi + varsa gerekçe (`reason`).
       - Değişiklik kutusu (`changes.length > 0`): Temiz 3 sütunlu mini tablo (**Alan** | **Eski Değer** (kırmızı/üstü çizili yumuşak rozet) | `→` | **Yeni Değer** (yeşil/kalın rozet)). 4'ten fazla alan değiştiyse ilk 4'ü açık, kalanı `"Tüm X değişikliği göster"` ile açılır.
       - Sağ alt: İsteğe bağlı `"Teknik detay"` düğmesi (tıklanınca `entity_name #id` ve ham `old_values` / `new_values` JSON görünür).
     - Altta sayfalama (`Önceki / Sonraki · Sayfa X / Y · Toplam N kayıt`).
3. **Numune Takip Çekmece Kısayolu (`SampleTracking.jsx`):**
   - Çekmece başlığında yalnızca `isStrictSysAdmin` için **`Denetim İzi`** düğmesi (`data-testid="drawer-audit-trail-btn"`) gösterilir; tıklandığında `/audit-logs?study_code=<çalışma_kodu>` ekranını o çalışmaya filtrelenmiş olarak açar.

---

## 4. Test ve Doğrulama Stratejisi

- **Backend (TDD, geçici SQLite DB):**
  - `SYSADMIN` dışı tüm rollerde (`ADMIN`, `SALES`, `SALES_SUPPORT`, `STUDY_DIRECTOR`, `QA`, `TFM`, `EXECUTIVE`) `/api/v1/audit-logs` ve `/api/v1/audit-logs/filters` uçlarının `403` döndüğü.
  - Kayıt açma (`CREATE_SAMPLE`), alan düzenleme (`UPDATE_SAMPLE` gerçek `Eski → Yeni` farkı), iptal (`SALES_OPS_CANCEL`), tekli ve toplu silme (`DELETE_SAMPLE`, `BULK_DELETE_SAMPLES`), dışa aktarma (`EXPORT_SAMPLES_EXCEL`, `EXPORT_STUDY_PLAN_DOCX`), ekipman/personel ekleme (ORM kancası dahil) işlemlerinin eksiksiz kaydedildiği ve `old → new` Türkçe presenter çıktısının doğru üretildiği.
  - Mükerrer kayıt oluşmadığı (`UPDATE_SAMPLE` sonrası ek `ORM_UPDATE` çıkmadığı).
  - Hassas alanların (`hashed_password`, token) asla düz metin loglanmadığı.
  - Bir kayda `TLP2026-001` iken yapılan işlem + `GLP2026-099` kodu atanınca yapılan işlem + silindikten sonraki işlemin hem `TLP2026-001` hem `GLP2026-099` filtresinde eksiksiz geldiği.
  - Kişi, çalışma, kategori, modül, tarih aralığı ve serbest arama filtrelerinin doğru çalıştığı.
- **Frontend (Node `react-test-renderer` + canlı tarayıcı doğrulaması):**
  - `SYSADMIN` menüde `Denetim İzi` görür, `/audit-logs` ekranı açılır; `ADMIN`, `SALES`, `QA`, `STUDY_DIRECTOR` menüde görmez ve rota yönlendirilir/engellenir.
  - Kişi / Çalışma / İşlem Türü filtreleri ve `Eski → Yeni` fark tablosu doğru render edilir; `SampleTracking` çekmecesindeki `Denetim İzi` kısayolu yalnız `SYSADMIN`'de görünür ve `?study_code=...` ile geçiş yapar.
  - Yerel `http://127.0.0.1:8797` üzerinde uçtan uca tarayıcı testi (sıfır konsol/HTTP hatası).

---

## 5. Uygulayıcıya Bırakılan Ayrıntılar
- Tam aksiyon/alan Türkçe çeviri sözlüğünün kapsamlı doldurulması (`audit_presenter.py`).
- `AuditLogs.jsx` içindeki koyu tema (`dark:`) renk uyumu ve responsive düzen detayları.
- Uzun metin farklarının satır içi kırpılma eşiği ve genişletme etkileşimi.
