# Ağaç Yapılı Grup/Rol Yetkilendirmesi ve Kişi Bazlı Alan/İşlem İstisnaları — Tasarım Belgesi

- **Tarih:** 2026-12-18
- **Dal:** `feat/tree-authorization` (taban: `origin/main` `6a8a302`)
- **Mod:** `FULL MODE` (Yetkilendirme, güvenlik, veri gizliliği, GLP onay ayrımı ve denetim izi)
- **Durum:** Bağımsız teknik inceleme (Builder Check) tamamlandı; kullanıcı onayı bekliyor.

---

## 1. Amaç ve Neden

NanoGLP'de şu an 17 adet düz rol (`SALES`, `SALES_SUPPORT`, `PLANNING_COORDINATOR`, `GLP_LAB_MANAGER`, `GLPTOTLP`, `PLAN_PREPARER`, `TRM_KABUL`, `STUDY_DIRECTOR`, `QA` vb.) bulunuyor. Kullanıcı bazlı istisna (`custom_screen_permissions`) yalnızca 9 sol menü ekranı için (`NONE / READ / WRITE`) çalışıyor; ekran içi işlemler (GLP/TLP kod atama, plan hazırlama, çalışma iptali, iş akışı adımları, hassas finansal/iletişim verilerinin gizlenmesi vb.) kodda sabit rol adlarına bağlı.

Bu durum iki somut soruna yol açıyor:
1. Aynı ekipteki iki kişiye farklı alan/yetki vermek için her seferinde yapay yan roller (`GLPTOTLP`, `PLAN_PREPARER` gibi) üretmek gerekiyor (örn. `Test Birim Yöneticisi` grubunda hem Umut hem Anoop var; Umut kod atayacak, Anoop plan/takvim hazırlayacak).
2. Organizasyon hiyerarşisi düz listede kayboluyor; hangi rolün hangi birime bağlı olduğu ve aynı gruptaki kişilerin hangi alanları görebildiği/göremediği tek bakışta anlaşılmıyor.

**Hedef:** Yetkilendirmeyi departman → alt grup/rol → kişi **ağaç yapısına** taşımak, grup bazlı varsayılan yetkileri korurken her kişi için hem ekranları hem ekran içi işlem/iş akışı adımlarını hem de hassas veri görünürlüğünü **`Gruptan Miras / Özel Aç / Özel Kapat`** şeklinde ince ayarlayabilmek ve gelecekte eklenecek yeni ekran/buton/alanların tek bir merkezi katalog üzerinden otomatik olarak bu sisteme bağlanmasını sağlamak.

---

## 2. Hedefler, Kapsam Dışı Öğeler ve Anti-Hedefler

### Hedefler
1. **Esnek Yetki Ağacı:** Sınırsız derinlikte departman/ana dal → alt grup/rol → kişi hiyerarşisi. Hem alt gruba hem de istenirse doğrudan ana dala kişi bağlanabilmeli. Bir kişi birden fazla dalda/rolde bulunabilmeli (örn. *Selin Balcan* hem `Laboratuvar → Study Director` hem `Raporlama → Kalite Kontrol Sorumlusu`).
2. **Varsayılan Başlangıç Ağacı (Kullanıcı Kararı):**
   - **Yönetim** (`DEPT_MANAGEMENT` — *ayrı kök dal; ileride yönetime özel ekran ve işlemler eklenecek*)
     - `Üst Yönetim (GM / GMY)` (`EXECUTIVE`)
     - `Tesis Yöneticisi (TY)` (`TFM`)
   - **Satış** (`DEPT_SALES`)
     - `Satış Müdürü` (`SALES_MANAGER` — yeni sistem rolü)
     - `Satış Sorumluları` (`SALES`)
     - `Satış Destek Personeli` (`SALES_SUPPORT`)
   - **Planlama ve Numune Kabul** (`DEPT_PLANNING_INTAKE`)
     - `Lab Müdürü` (`GLP_LAB_MANAGER`)
     - `Test Birim Yöneticisi` (`PLANNING_COORDINATOR`)
     - `Numune Kabul (TRM)` (`TRM_KABUL`)
   - **Laboratuvar** (`DEPT_LAB`)
     - `Study Director` (`STUDY_DIRECTOR`)
     - `Teknisyen` (`TECHNICIAN`)
     - `Veteriner Hekim (VET)` (`VET`)
     - `Analist` (`ANALYST`)
   - **Raporlama** (`DEPT_REPORTING`)
     - `Kalite Kontrol Sorumlusu (QA / QC)` (`QA`)
   - **Sistem Yönetimi** (`DEPT_SYSTEM`)
     - `Sistem Proje Yöneticisi (SYSADMIN)` (`SYSADMIN`)
   - **Eski / Geçiş Rolleri** (`DEPT_LEGACY` — *yalnızca DB'de mevcut olup kullanan aktif hesap varsa görünür: `GLPTOTLP`, `PLAN_PREPARER`, `TRM_ACCEPTANCE`, `TECH`, `ADMIN`*)
3. **İki Seviyeli Yetki + 3 Durumlu Kişi İstisnası (`Miras / Özel Aç / Özel Kapat`):**
   - **Seviye 1 — Ekranlar (9 menü):** `Miras` | `Gizli (NONE)` | `Salt Okunur (READ)` | `Tam Yetki (WRITE)`.
   - **Seviye 2 — Ekran İçi İşlemler, İş Akışı Adımları ve Hassas Veri Gizleme (36 yetki anahtarı):** `Miras` | `Özel Aç (ALLOW)` | `Özel Kapat (DENY)`.
   - `Özel Kapat (DENY)` her zaman grup mirasından üstündür (kişi birden fazla grupta olsa ve bir grup o yetkiyi verse dahi kişisel `DENY` kapatır).
4. **Gerçek Backend Veri Gizleme (Redaction):** `visibility.*` yetkilerinden biri kapatıldığında veri yalnızca CSS ile gizlenmez; tüm ilgili backend API yanıtlarında maskelenir/kaldırılır, Excel dışa aktarmada gizlenir ve korumalı dosya indirme uç noktaları `403 Forbidden` döner.
5. **Tek Merkezi Genişletilebilir Katalog (Single Source of Truth):** Tüm yetki anahtarları backend'de tek dosyada (`permission_catalog.py`) tanımlanır ve `/api/v1/users/permission-catalog` üzerinden frontend'e dinamik sunulur. Yeni ekran/buton/alan geliştirildiğinde tek katalog kaydıyla hem backend hem `Kullanıcı Yönetimi` ağacı otomatik güncellenir (`AGENTS.md`'ye kalıcı kural olarak işlenir).
6. **Tam Denetim İzi (`AuditLog`):** Ağaçta grup oluşturma/taşıma/yeniden adlandırma/silme, grup yetki değişikliği ve kişi bazlı özel aç/kapat değişikliklerinin tamamı `old_values` → `new_values` farkıyla `AuditLog`'a kaydedilir.

### Kapsam Dışı (Non-Goals)
- Canlı veritabanındaki mevcut kullanıcı hesaplarının rollerini, parolalarını veya kişisel ekran ayarlarını otomatik değiştirmek/taşımak.
- Her formdaki tekil metin kutusunu ayrı ACL anahtarına bölmek (60–80 alanlık mikro-ACL).
- Harici kimlik sağlayıcı / Odoo SSO (`feat/odoo-sso-user-mapping` PR #25) değişikliği.

### Anti-Hedefler (Başarısızlık Sayılacak Durumlar)
- Canlı SQLite veritabanına geçildiğinde mevcut kullanıcıların mevcut yetkilerinin habersiz kaybolması veya kilitlenmesi.
- `SYSADMIN` kullanıcısının yanlışlıkla kendi `users` / yetki yönetim erişimini kapatabilmesi.
- GLP uyumluluk kurallarının zayıflaması: aynı kişinin hem ÇY (`CY`) hem QA (`KG`) imzası atabilmesi, operatörün kendi ham verisini ikinci kişi olarak doğrulayabilmesi, `GLP_LAB_MANAGER` ham veri kısıtının bozulması, TFM çakışma kuralının bozulması veya atanmamış bir SD'nin başka SD'nin çalışmasını imzalayabilmesi.
- Yıkıcı sistem uç noktalarının (`POST /studies/reset-all-data`, `DELETE /studies/{study_id}`) üzerindeki `require_yigit_kadir` korumasının gevşetilmesi.
- `visibility.*` kapalı olan bir kullanıcının Network sekmesinden, ikincil uç noktalardan (`/documents`, `/studies`, `/shipment`, `/audit-logs`) veya Excel dışa aktarmadan gizli veriye ulaşabilmesi.

---

## 3. Değerlendirilen Yaklaşımlar ve Seçilen Mimari

- **Yaklaşım A (Seçildi) — Mevcut `RolePermission` ve `User` Üzerine Ağaç + Merkezi Yetki Kataloğu Katmanı:**
  - `role_permissions` tablosuna ek (nullable) ağaç ve yetki kolonları (`parent_role_code`, `node_type`, `sort_order`, `capability_permissions`), `users` tablosuna `custom_capability_permissions` JSON kolonu eklenir.
  - Mevcut `user_role_memberships` çoklu üyelik mekanizması aynen ağaç üyeliği olarak çalışır (çift kaynak / split-brain oluşmaz).
  - *Neden seçildi:* Canlı DB ile %100 geriye uyumlu, sıfır veri kaybı, yapay yan rollerin (`GLPTOTLP`, `PLAN_PREPARER`) yerini doğal kişi istisnalarıyla doldurur, tek katalogdan dinamik büyür.
- **Yaklaşım B (Elendi) — Sadece Görsel Ağaç + 9 Ekran Seviyesi Override:** Aynı gruptaki iki kişiye farklı işlem/adım/gizleme yetkisi verilemiyor.
- **Yaklaşım C (Elendi) — Ayrı `auth_groups` Tablosu + 80+ Alan ACL'i:** Mevcut rollerle split-brain ve aşırı yönetim yükü oluşturuyor.

---

## 4. Veri Modeli, Ağaç Kuralları ve Canlı Veritabanı Uyumluluğu

### 4.1. Additive Şema Değişiklikleri (`_ensure_sqlite_columns` ile otomatik eklenir)
1. **`role_permissions` tablosuna ek kolonlar (tümü nullable):**
   - `parent_role_code: String(64), nullable=True, index=True` — Üst düğümün `role_code` değeri (`NULL` ise kök departman/dal).
   - `node_type: String(20), nullable=True` — `"DEPARTMENT"` veya `"GROUP"`. `NULL` mevcut kayıtlar `"GROUP"` kabul edilir.
   - `sort_order: Integer, nullable=True` — Ağaç sıralama düzeni.
   - `capability_permissions: JSON, nullable=True` — `{ "<cap_key>": true | false }`. `NULL` mevcut kayıtlar `permission_catalog.py`'deki o `role_code`'a ait geriye uyumlu varsayılanları miras alır; kısmi JSON sözlüğünde eksik anahtarlar da katalog varsayılanından tamamlanır (böylece ileride kataloga yeni yetki eklendiğinde eski DB satırları otomatik doğru varsayılanı alır).
2. **`users` tablosuna ek kolon:**
   - `custom_capability_permissions: JSON, nullable=True` — `{ "<cap_key>": "ALLOW" | "DENY" }`. Key yoksa `INHERIT`.

### 4.2. Departman Düğümü ve Miras Kuralı *(Mimari Karar)*
- **`parent_role_code` organizasyonel ağaç hiyerarşisidir; üst `DEPARTMENT` düğümünün yetkileri alt `GROUP` düğümlerine otomatik akmaz (non-cascading).**
  - *Gerekçe:* Bir departmana sonradan salt-okunur bir alt grup (örn. `Satış Stajyeri`) eklendiğinde üst departmandan yanlışlıkla yazma yetkisi miras alıp yetki yükselmesi (privilege escalation) oluşturmasını kesin olarak engeller; ayrıca tüm kullanıcıların etkin yetki hesabı `user.roles` üzerinde öngörülebilir ve şeffaf kalır.
- Her `DEPT_*` departman düğümünün kendi minimal varsayılanı (`samples: READ`, tüm diğer ekranlar `NONE`, tüm yazma/gizli yetkiler `False`) bulunur ve bu yetkiler **yalnızca doğrudan o departmana atanmış kullanıcılar** için geçerlidir. UI'da bir `DEPARTMENT` seçildiğinde bilgi notu gösterilir: *"Alt gruplar kendi yetkilerini bağımsız taşır; bu ayarlar yalnızca doğrudan bu departmana bağlı kişiler içindir."*

### 4.3. Canlı Açılış Kuralı (`AGENTS.md` Uyumlu)
- Canlı (`is_production=True`) açılışta `_initialize_database()` hiçbir kullanıcı hesabını, parolasını, mevcut rol atamasını veya mevcut `role_permissions.screen_permissions` değerini değiştirmez / tohumlamaz.
- Eksik yeni varsayılan düğümler (`DEPT_*`, `SALES_MANAGER`) okuma anında `get_role_permission_map(db)` ile bellekten birleştirilir; yalnızca `SYSADMIN` ağaç/rol yönetimi endpoint'lerini çağırdığında `ensure_default_role_permissions(db)` ile DB'ye yazılır.

### 4.4. Döngü ve Silme Korumaları
- `parent_role_code` güncellenirken kendisine veya kendi alt ağacındaki bir düğüme bağlama girişimi reddedilir (`400 Bad Request`).
- Alt grubu bulunan veya bağlı kullanıcısı bulunan düğüm silinemez (`400 Bad Request`). `is_system=True` düğümler silinemez; ancak etiketi, üst dalı, sırası ve yetkileri düzenlenebilir.

---

## 5. Merkezi Yetki Kataloğu (`backend/app/services/permission_catalog.py`)

Frontend bu listeyi **hiçbir yerde elle kopyalamaz**; `GET /api/v1/users/permission-catalog` uç noktasından dinamik okur.

### 5.1. Ekran Yetkileri (9 Menü — `NONE | READ | WRITE`)
`dashboard`, `samples`, `planning`, `personnel`, `studies`, `conflicts`, `my_tasks`, `users`, `settings`.
- **`auth.py` `_session_user` düzeltmesi:** Artık `samples == "NONE"` olduğunda zorla `"READ"` yapılmaz; kişisel `custom_screen_permissions["samples"] == "NONE"` veya rolde açıkça `NONE` verilmişse `samples` gerçekten gizlenir. Geriye uyumluluk için `TECHNICIAN`, `TECH`, `VET`, `ANALYST` varsayılan rol şemalarına `samples: "READ"` açıkça eklenir (mevcut teknisyenlerin ekranı habersiz kaybolmaz, ama SYSADMIN tek tıkla kapatabilir).

### 5.2. Ekran Seviyesi ile Yetki Anahtarı Öncelik Kuralı *(Mimari Karar)*
Her yetki anahtarı katalogda `parent_screen` ve `access_mode` (`"WRITE"` | `"READ"` | `"ANY_NON_NONE"`) alanlarıyla tanımlanır:
1. **`access_mode = "WRITE"` olan yetkiler** (iş akışı adımları, planlama oluşturma, iptal, silme, ham veri girişi, çakışma çözme vb.): Hem `has_capability(user, key) == True` **hem de** ilgili `parent_screen` için `WRITE` erişimi gerektirir (`studies.raw_data_entry` için `studies == "WRITE"` veya `my_tasks == "WRITE"`).
2. **`access_mode = "READ"` olan okuma/indirme yetkileri** (`sample.export_excel`, `planning.preview_plan`, `studies.report_export`, `studies.raw_data_verify`, `glp.qa_sign`, `visibility.*`): İlgili `parent_screen` **`READ` veya `WRITE`** (`!= "NONE"`) olduğunda çalışır; `is_read_only=True` roller (`QA`, `EXECUTIVE`) için de geçerlidir. *(Bu kapsamda `fm084.py` taslak rapor indirme uç noktası `require_management_read` + `studies.report_export` kontrolüne hizalanır.)*
3. **`access_mode = "ANY_NON_NONE"` olan özel yetki** (`sample.assign_study_code`): `samples != "NONE"` olduğunda çalışır (mevcut `sample_access.py:31` davranışı korunur).
4. **UI Kolaylığı (`UserManagement.jsx`):** SYSADMIN bir kişide `access_mode = "WRITE"` olan bir yetkiyi `Özel Aç` yaptığında (örn. `Test Birim Yöneticisi` grubundaki Anoop'ta `planning.prepare_schedule = Özel Aç`), ilgili üst ekran (`planning`) o kişide `NONE` veya `READ` ise satırın yanında anında bilgi şeridi ve tek tık düğme çıkar: *"Bu yetki için 'Çalışma Planlama & Takvim' ekranı Tam Yetki olmalıdır → [Ekranı Tam Yetki Yap]"*. Gizli yan etki olmadan sıfır kafa karışıklığı sağlar.

### 5.3. Yetki Kataloğu — 36 Yetki Anahtarı (3 Kategori)

#### A. Satış, Teklif & Numune İş Akışı (`sales_workflow` — 20 anahtar)
| Anahtar | Türkçe Etiket | Üst Ekran / Mod | Varsayılan Açık Roller |
| --- | --- | --- | --- |
| `workflow.step_01` | Adım 01: Yeni Talep, Teklif & Müşteri Onay Beyanı | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES` |
| `workflow.step_02` | Adım 02: TIIS / CoA / SDS Yükleme & OCR Düzenleme | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES` |
| `workflow.step_03` | Adım 03: TBY Belge İnceleme, Onay & Alan/Miktar Hesabı | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `PLANNING_COORDINATOR` |
| `workflow.step_04` | Adım 04: Ödeme Durumu, İstanbul Geliş & Numune Fotoğrafları | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES_SUPPORT` |
| `workflow.step_05` | Adım 05: Analiz Başlangıç & Bitiş Tarihleri (Lab Müdürü) | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `GLP_LAB_MANAGER` |
| `workflow.step_06` | Adım 06: Sponsor Sözleşmesi (FM.060) Oluşturma | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES_SUPPORT` |
| `workflow.step_07` | Adım 07: İmzalı Sponsor Sözleşmesi Yükleme | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES_SUPPORT` |
| `workflow.step_08_tby` | Adım 08: Çift Sevkiyat Onayı — Test Birim Yöneticisi | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `PLANNING_COORDINATOR` |
| `workflow.step_08_receiving` | Adım 08 & 09: Sevkiyat Onayı (Numune Kabul) & Edirne Teslim | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `TRM_KABUL`, `TRM_ACCEPTANCE` |
| `workflow.step_09_cargo` | Adım 09: Kargo Fotoğrafı & Sevkiyat Notu Yükleme | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES_SUPPORT` |
| `workflow.step_10` | Adım 10: Fatura Yükleme & Final Ödeme Güncelleme | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES_SUPPORT` |
| `sample.trm_edit` | Numune Kabul (TRM) Teknik Alanları & Belge Yükleme | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `TRM_KABUL`, `TRM_ACCEPTANCE`, `TFM` |
| `sample.assign_study_code` | GLP Çalışma Kodu & Talep No (TLP) Atama/Düzenleme | `samples` / `ANY_NON_NONE` | `SYSADMIN`, `ADMIN`, `GLPTOTLP` |
| `sample.manage_tests` | Numuneye Test Ekleme & Düşen Testi Çıkarma | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES`, `SALES_SUPPORT` |
| `sample.add_quote_sample` | Teklife Yeni Numune Ekleme & Teklif Bilgisi Düzenleme | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES`, `SALES_SUPPORT` |
| `sample.edit_notes` | Çalışma / Satış Notu (`study_note`) Ekleme & Düzenleme | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES`, `SALES_SUPPORT` |
| `sample.confirm_sales_delivery` | Satış Taslak / Final Rapor Teslimat Teyidi | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES`, `SALES_SUPPORT` |
| `sample.cancel` | Çalışmayı İptal Etme | `samples` / `WRITE` | `SYSADMIN`, `ADMIN`, `SALES_MANAGER`, `SALES`, `SALES_SUPPORT`, `PLANNING_COORDINATOR`, `GLP_LAB_MANAGER` |
| `sample.delete` | Çalışma / Talebi Kalıcı Silme | `samples` / `WRITE` | `SYSADMIN` |
| `sample.export_excel` | Tüm Çalışmaları Excel Olarak Dışa Aktarma | `samples` / `READ` | `SYSADMIN`, `ADMIN`, `EXECUTIVE`, `TFM`, `SALES_MANAGER`, `SALES`, `SALES_SUPPORT`, `PLANNING_COORDINATOR`, `GLP_LAB_MANAGER`, `STUDY_DIRECTOR`, `QA` |

#### B. Planlama, Laboratuvar & GLP Onay (`planning_lab` — 11 anahtar)
| Anahtar | Türkçe Etiket | Üst Ekran / Mod | Varsayılan Açık Roller |
| --- | --- | --- | --- |
| `planning.prepare_schedule` | Çoklu Planlama, Takvim Oluşturma & Taslak Rapor Tarihleri | `planning` / `WRITE` | `SYSADMIN`, `ADMIN`, `PLAN_PREPARER`, `GLP_LAB_MANAGER` |
| `planning.preview_plan` | Çalışma Planı Önizleme & Word Plan (.docx) İndirme | `planning` / `READ` | `SYSADMIN`, `ADMIN`, `PLAN_PREPARER`, `GLP_LAB_MANAGER`, `TFM`, `STUDY_DIRECTOR`, `EXECUTIVE`, `QA`, `PLANNING_COORDINATOR` |
| `planning.auto_approve` | Planlama Sırasında Otomatik Onay | `planning` / `WRITE` | `SYSADMIN`, `ADMIN` |
| `conflicts.resolve` | Açık Çakışmaları Yeniden Hesaplama & Çözümleme | `conflicts` / `WRITE` | `SYSADMIN`, `ADMIN`, `TFM` |
| `settings.facility_manage` | Cihaz, Oda Kapasitesi, Kalibrasyon & Kısıt Yönetimi | `settings` / `WRITE` | `SYSADMIN`, `ADMIN`, `TFM` |
| `studies.manage_direct` | Doğrudan Çalışma Kaydı Oluşturma (`POST /studies`) | `studies` / `WRITE` | `SYSADMIN`, `ADMIN` |
| `studies.raw_data_entry` | Ham Veri Dijital Girişi & Tarama Yükleme *(Operatör)* | `studies` veya `my_tasks` / `WRITE` | `SYSADMIN`, `ADMIN`, `TFM`, `STUDY_DIRECTOR`, `VET`, `TECHNICIAN`, `TECH`, `ANALYST` *(GLP: `GLP_LAB_MANAGER` ve `QA` varsayılan kapalı)* |
| `studies.raw_data_verify` | Ham Veri / OCR İkinci Kişi Doğrulama & İnceleme *(GLP Review)* | `studies` / `READ` | `SYSADMIN`, `ADMIN`, `TFM`, `STUDY_DIRECTOR`, `QA` *(GLP: teknisyen/operatör ve `GLP_LAB_MANAGER` varsayılan kapalı; aynı kişi kendi girişini onaylayamaz kuralı korunur)* |
| `studies.report_export` | Taslak / Final Word Raporu Üretme & İndirme | `studies` / `READ` | `SYSADMIN`, `ADMIN`, `TFM`, `STUDY_DIRECTOR`, `GLP_LAB_MANAGER`, `QA`, `EXECUTIVE`, `PLANNING_COORDINATOR` |
| `glp.sd_sign` | Çalışma Yöneticisi (ÇY/SD) Plan & Rapor İmzası | `samples` / `WRITE` | `STUDY_DIRECTOR` *(GLP: `SYSADMIN`/`ADMIN` varsayılan kapalı; TFM çıkar çatışması ve atanan çalışma kapsamı korunur)* |
| `glp.qa_sign` | Kalite Kontrol / Güvence (QA/QC) Plan & Rapor İmzası | `samples` / `READ` | `QA` *(GLP: `SYSADMIN`/`ADMIN` varsayılan kapalı; `CY ≠ KG` çift kişi kuralı korunur)* |

#### C. Hassas Veri & Alan Görünürlüğü — Gizleme Yetkileri (`data_visibility` — 5 anahtar)
| Anahtar | Türkçe Etiket | Üst Ekran / Mod | Varsayılan Açık Roller |
| --- | --- | --- | --- |
| `visibility.financials` | Ödeme Tutarı, Ödeme Durumu, Fatura No & Fatura Dosyası | `samples` / `READ` | `SYSADMIN`, `ADMIN`, `EXECUTIVE`, `TFM`, `SALES_MANAGER`, `SALES`, `SALES_SUPPORT`, `GLP_LAB_MANAGER` |
| `visibility.customer_contact` | Müşteri Yetkili Adı, Telefon, E-posta, Firma Adresi & Fatura Firması | `samples` / `READ` | `SYSADMIN`, `ADMIN`, `EXECUTIVE`, `TFM`, `SALES_MANAGER`, `SALES`, `SALES_SUPPORT`, `GLP_LAB_MANAGER`, `PLANNING_COORDINATOR` |
| `visibility.commercial_docs` | Teklif PDF'i, Müşteri Onay Beyanı & Sponsor Sözleşmesi Dosyaları | `samples` / `READ` | `SYSADMIN`, `ADMIN`, `EXECUTIVE`, `TFM`, `SALES_MANAGER`, `SALES`, `SALES_SUPPORT`, `GLP_LAB_MANAGER`, `PLANNING_COORDINATOR`, `QA` |
| `visibility.sales_notes` | Satış / Çalışma Notu (`study_note`), Destek Notu & Kargo Notu | `samples` / `READ` | `SYSADMIN`, `ADMIN`, `EXECUTIVE`, `TFM`, `SALES_MANAGER`, `SALES`, `SALES_SUPPORT`, `GLP_LAB_MANAGER`, `PLANNING_COORDINATOR`, `STUDY_DIRECTOR`, `QA` |
| `visibility.audit_logs` | Sistem Denetim İzi (Audit Log) & Kullanıcı Giriş/Çıkış Kayıtları | `users` veya `samples` / `READ` | `SYSADMIN` *(yalnızca `SYSADMIN`; `ADMIN` dahil diğer tüm rollerde kapalı)* |

> **Yeni `SALES_MANAGER` Varsayılan Ekranları:** `dashboard: READ`, `samples: WRITE`, `planning: READ`, `studies: READ`, `conflicts: READ`, diğerleri `NONE`.

---

## 6. Yetki Hesaplama Motoru ve Güvenlik Sınırları

### 6.1. `enrich_user_with_permissions(user, db)`
Her istekte ve `/users` listesinde kullanıcı nesnesine şunlar hesaplanır:
1. **`inherited_screen_permissions` → `screen_permissions`:** Atanmış tüm `user.roles` gruplarının maksimumu (`WRITE > READ > NONE`, `TFM` → `my_tasks` özel kuralı korunur), ardından `user.custom_screen_permissions` override'ı uygulanır. `SYSADMIN` için `users = "WRITE"` daima kilitli korunur.
2. **`inherited_capabilities` → `effective_capabilities`:**
   - Katalogdaki her anahtar için atanmış `user.roles` gruplarının mantıksal VEYA (`any`) birleşimi `inherited[key]` olur.
   - `user.custom_capability_permissions.get(key)`: `"ALLOW"` → `True`, `"DENY"` → `False` *(grup mirasından daima üstün)*, yoksa `inherited[key]`.
   - `SYSADMIN` için `visibility.audit_logs = True` ve `sample.delete = True` korunur (ancak `glp.sd_sign` / `glp.qa_sign` GLP kuralları gereği `SYSADMIN`'e zorla açılmaz).
3. **Merkezi Yardımcı:** `has_capability(user, cap_key)` (`app/utils/security.py`), ekran seviyesi + `effective_capabilities[cap_key]` kuralını tek noktadan doğrular.

### 6.2. Katı Yönetim ve GLP Sınırları *(Mimari Kararlar)*
- **Ağaç ve Özel Yetki Yönetimi Yalnızca `SYSADMIN`:**
  - `POST/PUT/DELETE /users/roles`, ağaç düzenleme ve herhangi bir kullanıcının `custom_capability_permissions` alanını değiştirme yetkisi **yalnızca strict `SYSADMIN`** (`has_role(actor, "SYSADMIN")`) hesabına aittir (eski `ADMIN` rolü ve `users: WRITE` verilen diğer kullanıcılar ağaç/özel yetki değiştiremez → `403`).
  - `users: WRITE` yetkili non-`SYSADMIN` bir kullanıcı profil güncellerken (`PUT /users/{id}`), `custom_capability_permissions` alanı gövdede yoksa veya mevcut değerle birebir aynıysa profil güncellemesine izin verilir; farklı bir değer gönderirse `403 Forbidden` döner.
- **Yıkıcı Sistem Uç Noktaları Dokunulmaz:**
  - `POST /studies/reset-all-data` ve `DELETE /studies/{study_id}` üzerindeki `require_yigit_kadir` (`yigit` / `yigit.kadir` + `SYSADMIN`) koruması **aynen kalır**, `visibility.audit_logs` ile değiştirilmez.
- **Delegasyon Halinde AuditLog Redaksiyonu:**
  - `SYSADMIN` başka bir kullanıcıya `visibility.audit_logs = ALLOW` verirse `/api/v1/audit-logs` ve `/api/v1/access-logs` o kullanıcıya açılır; ancak `AuditLog` serileştirilirken o kullanıcının kapalı olan `visibility.*` alanları (`payment_*`, `invoice_*`, `sponsor_address`, `customer_*`, `study_note` vb.) `old_values`/`new_values` ve özet metinlerinden otomatik maskelenir.
- **GLP Kuralları Değişmez:**
  - `User.with_role(STUDY_DIRECTOR)` / `User.with_role(TECHNICIAN)` personel atama havuzu sorguları, `CY ≠ KG` çift imza kuralı, `_owns_director_assignment`, `TFM` çıkar çatışması, Adım 08 çift kişi sevkiyat onayı ve Cytotoxicity `MANAGEMENT` (`TFM`/`PLANNING_COORDINATOR`) + Eski Adım 11 `TBY` onay adımları bozulmadan korunur.
  - `sample_service.py`: `study_note` alanı `SALES_FIELDS`'tan ayrılıp doğrudan `sample.edit_notes` + `visibility.sales_notes` ile kontrol edilir; böylece `SALES_SUPPORT` (veya `sample.edit_notes = ALLOW` verilen herhangi bir kullanıcı) tam `workflow.step_01` yetkisi olmadan da çalışma notu yazabilir.

---

## 7. Backend Veri Gizleme (Server-Side Redaction) Kuralları

Gizleme hem tüm API serileştiricilerinde hem dosya indirme uç noktalarında hem de Excel dışa aktarmada zorunlu uygulanır:

1. **`visibility.financials == False`:**
   - `SampleRecord` yanıtı (`serialize_for_user`), `sales_ops_workflow`, `sample_shipment`, `document_autofill`: `payment_status`, `payment_amount`, `payment_currency`, `invoice_no`, `final_payment_amount`, `payment_note`, `report_delivery.payment_status` ve `rev01.steps["04"]` / `steps["10"]` ödeme/fatura alanları ile `invoice_file` listesi temizlenir; `redacted_groups` listesine `"financials"` eklenir.
   - `invoice_file` / `INVOICE` dosya indirme ve önizleme → `403`.
   - **Adım 04 kilitlenmeme kuralı:** Kullanıcının `workflow.step_04 == True` ama `visibility.financials == False` ise, Adım 04 kaydında İstanbul numune gelişi ve numune fotoğrafları kaydedilebilir; backend ödeme zorunluluk kontrolünü (`payment_status`/`payment_amount`) atlar ve veritabanındaki mevcut ödeme bilgilerini **değiştirmeden korur**.
   - **Adım 10 kuralı:** Fatura ve final ödeme adımı olduğundan `workflow.step_10` kaydı `visibility.financials == True` gerektirir (kapalıysa `403`).
   - **Excel (`sample_tracking_xlsx.py`):** Ödeme sütunu ve ödeme tabanlı not metinleri `"—"` olarak maskelenir.

2. **`visibility.customer_contact == False`:**
   - `SampleRecord`, `quote_summary`, `document_autofill`, `rev01.steps["01"/"02"]`, `fm060_defaults` ve `StudyOut`: `sponsor_address`, `sponsor_contact`, `customer_authorized`, `customer_phone`, `customer_email`, `billing_company`, `contacts` alanları temizlenir (`redacted_groups` += `"customer_contact"`).
   - `DocumentOut.extracted_data` (`GET /documents`): iletişim/adres anahtarları maskelenir.

3. **`visibility.commercial_docs == False`:**
   - `rev01.files` içindeki `quote_pdf`, `customer_approval`, `signed_agreement`, `generated_agreement` listeleri boşaltılır; `GET /documents` ve `SampleRecord.documents` içinde `PRICE_OFFER`, `QUOTE_PDF`, `CUSTOMER_APPROVAL`, `SPONSOR_AGREEMENT`, `SIGNED_AGREEMENT` kategorili dosyalar filtrelenir (`redacted_groups` += `"commercial_docs"`).
   - Bu dosyaların indirme/önizleme uç noktaları ve FM.060 sözleşme üretme/indirme (`Adım 06/07`) → `403`.

4. **`visibility.sales_notes == False`:**
   - `study_note` (UI "Çalışma / Satış Notu"), `supporting_note` (Adım 02) ve `cargo_note` (Adım 09) temizlenir (`redacted_groups` += `"sales_notes"`), ve `study_note` yazma girişimi `403` döner.
   - **Önemli ayrım:** TRM teknik teslimat notu (`sample_note`) GLP rapor teslimat motoru (`resolve_report_delivery_state`) tarafından okunduğu için `visibility.sales_notes` ile gizlenmez (yalnızca `visibility.financials == False` iken ödeme içerikli ifadeler Excel/teslimat özetinde maskelenir).

5. **`visibility.audit_logs == False`:**
   - `/api/v1/audit-logs*` ve `/api/v1/access-logs*` → `403`.

---

## 8. API Sözleşmesi

Mevcut `/api/v1/users` ve `/api/v1/users/roles` geriye tam uyumlu korunur; eklenen / genişletilen uç noktalar ve şemalar:
- **`GET /api/v1/users/permission-catalog`** *(authenticated)*: `{ screens, categories }` — Frontend yetki ekranının tek veri kaynağı.
- **`GET /api/v1/users/auth-tree`** *(require_user_admin)*: `{ tree, catalog, users }` — Departman → Grup → Üyeler hiyerarşisi + istisna sayıları.
- **`POST /api/v1/users/roles`** & **`PUT /api/v1/users/roles/{role_code}`** & **`DELETE /api/v1/users/roles/{role_code}`** *(require_strict_sysadmin)*:
  - Yeni alanlar: `parent_role_code`, `node_type` (`"DEPARTMENT" | "GROUP"`), `sort_order`, `capability_permissions: Dict[str, bool]`.
- **`POST /api/v1/users`** & **`PUT /api/v1/users/{user_id}`** *(require_user_admin_write + strict SYSADMIN guard for `custom_capability_permissions`)*:
  - Yeni alan: `custom_capability_permissions: Dict[str, Literal["ALLOW", "DENY"]]`.
- **`UserOut` (`/auth/me`, `/auth/login`, `/users`)**:
  - Eklenen alanlar: `custom_capability_permissions`, `inherited_screen_permissions`, `inherited_capabilities`, `effective_capabilities`.

---

## 9. Frontend — `Kullanıcı Yönetimi` Ağaç Arayüzü ve Uygulama Geneli Gating

`UserManagement.jsx` 3 sekmeden oluşur:
1. **`Yetki Ağacı` (Varsayılan ana sekme — 2 sütunlu tasarım):**
   - **Sol Panel (Ağaç):** Genişlet/daralt (`▸/▾`) Departman → Alt Grup → Kişiler, üye sayacı, kişi üzerinde özel istisna rozetleri (`+1 açık`, `-2 kapalı`) ve çoklu grup rozeti (`2 grup`), üstte arama kutusu + `+ Yeni Dal / Grup` + `+ Yeni Kullanıcı`.
   - **Sağ Panel (Seçili Düğüm / Kişi Editörü):**
     - *Departman/Grup seçiliyken:* Etiket, üst dal seçimi (taşıma), üye ekleme/çıkarma, 9 Ekran Erişimi, dinamik katalogdan 36 İşlem/Adım/Gizleme anahtarı + arama, `Grubu Kaydet` / `Sil`.
     - *Kişi seçiliyken:* Profil özeti, bağlı gruplar (çoklu rozet ekle/çıkar), `Tümü | Sadece Özel Ayarlar (N)` filtresi + arama + `Tüm Özel Ayarları Sıfırla`, 9 ekran için `Miras / Gizli / Salt Okunur / Tam Yetki`, 36 yetki için `Miras / Özel Aç / Özel Kapat` + üst ekran uyuşmazlığında tek tık `[Ekranı Tam Yetki Yap]` önerisi, `Kişi Yetkilerini Kaydet`.
2. **`Kullanıcı Listesi`:** Mevcut tablo korunur + her satırda `"Ağaçta Aç"` kısayolu.
3. **`Bildirimler`:** Mevcut bildirim ayarları sekmesi korunur.

**Uygulama Geneli (`AuthContext.jsx`, `Layout.jsx`, `SampleTracking.jsx`, `SalesOpsWorkflowDrawer.jsx`, `StudyDetail.jsx`, `Planning.jsx`):**
- `AuthContext` `hasCapability(key)` yardımcısını sağlar.
- Tüm gizli alanlar, iş akışı adım butonları, kod atama, iptal, silme, Excel indirme, Denetim İzi ve Giriş Kayıtları doğrudan `effective_capabilities` üzerinden yönetilir.

---

## 10. Gelecek Geliştirmeler İçin Kalıcı Standart (`AGENTS.md`)

`AGENTS.md` dosyasına kalıcı kural eklenir: Yeni bir ekran, kritik buton veya hassas veri alanı geliştirildiğinde `backend/app/services/permission_catalog.py` içine tek anahtar eklenir ve backend/frontend kontrolü bu anahtardan yapılır; `Kullanıcı Yönetimi → Yetki Ağacı` kataloğu dinamik okuduğu için ek UI kodu yazmadan otomatik görünür.

---

## 11. Uygulayıcıya (Builder) Bırakılan Ayrıntılar

- Ağaç arayüzünün modüler React bileşenlerine (`AuthTreeSidebar.jsx`, `AuthNodeEditor.jsx`, `AuthUserOverrideEditor.jsx`) bölünmesi ve Tailwind stil detayları.
- Redakte edilen alanların ilgili çekmece/tablolarda "yetkiniz yok" gürültüsü yerine temizce gizlenmesi.
- Yerel önizleme ortamında çizimdeki örnek ekibin (`Eda Aydın`, `Esra`, `İlknur`, `Büşra`, `Ceyhun`, `Özkan`, `Emine`, `Umut`, `Anoop`, `Ezgi Nur`, `Selin Balcan`) yalnızca izole scratch DB'de oluşturulması.

---

## 12. Doğrulama ve Kabul Ölçütleri

1. **Backend TDD & Regresyon (`test_tree_authorization.py` + mevcut tüm testler):**
   - Ağaç CRUD, döngü (cycle) engelleme, çoklu grup üyeliği (Selin Balcan senaryosu).
   - Grup mirası + `ALLOW` (Umut kod atama, Anoop planlama) + `DENY` üstünlüğü.
   - `samples: NONE` kişisel kapatmanın `auth.py` `_session_user` tarafından ezilmemesi.
   - Server-side veri gizleme (`financials`, `customer_contact`, `commercial_docs`, `sales_notes`, `audit_logs`) — ana ve ikincil tüm uç noktalar (`/samples`, `/documents`, `/studies`, `/shipment`, `/audit-logs`, `/export.xlsx`) + Adım 04 ödeme koruma davranışı.
   - Güvenlik sınırları: strict `SYSADMIN` ağaç/özel yetki koruması, `require_yigit_kadir` korunması, GLP `raw_data_entry` vs `raw_data_verify` ayrımı ve `CY ≠ KG` / `TFM` kuralları.
   - Canlı SQLite yükseltme simülasyonu (sıfır veri/yetki kaybı).
2. **Frontend Testleri & Production Build:** Node testleri + `npm run build`.
3. **İzole Canlı Tarayıcı Doğrulaması:** Çizimdeki ekip şemasıyla izole yerel önizlemede ağaç görünümü, kişi bazlı aç/kapat, veri gizleme ve `AuditLog` kanıtı.
