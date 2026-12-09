# NanoGLP — In Vitro Sitotoksisite – MTT (L929) (`ISO_10993_5_CYTO`) Tasarım ve Kapsam Spesifikasyonu (Rev. 2 — İnceleme #1 Sonrası Onaylı)

**Tarih:** 09.12.2026  
**Geliştirme Dalı:** `feat/in-vitro-cytotoxicity-mtt` (taban commit: `main` @ `e0487fd`)  
**Çalışma Modu:** Superpowers `FULL MODE`  
**İnceleme #1 Durumu:** Bağımsız tasarım ve kapsam incelemesindeki **6 Kritik (C1–C6)** ve **6 Önemli (I1–I6)** bulgunun tamamı bu revizyona işlenmiştir.

---

## 1. Amaç ve Kapsam

NanoGLP’ye ikinci test altyapısı olarak **In Vitro Sitotoksisite – MTT (L929)** (`ISO_10993_5_CYTO`) eklenir ve tek-pilot (`ISO_10993_23_IC`) varsayımları çalışma kaydı bazlı, sürümlü ve genişletilebilir **`TestProtocolRegistry`** mimarisine taşınır.

### Kapsam Dahilindeki 5 Ana Hedef
1. **Çalışma Kaydı Bazlı Test İzolasyonu:** Her çalışmanın planı, takvimi, FM form listesi, hesapları, onayları ve Word çıktısı yalnızca o çalışmanın kaydedilmiş `(template_code, template_version)` bilgisinden çözülür. Aynı anda açık veya ardışık seçilen iki çalışma birbirinin şablonundan etkilenmez. Üçüncü test eklendiğinde mevcut test kurallarına tek tek dokunulmaz.
2. **Rapor / Plan / Ham Veri / İş Akışı Yönlendirme Düzeltmesi ve Açık Hazırlık Sözleşmesi:** `/raw-verification/draft-report`, `/raw-verification/final-report-approve`, `/raw-verification/draft-approvals`, `/raw-verification/shared-sources`, `/studies/{id}/export-study-plan`, `/samples/{id}/study-plan-docx`, `/samples/{id}/workflow/{step}`, `/studies/{id}/fm084/*`, `/studies/{id}/complete`, `/planning/*` ve doğrudan servis çağrıları (`fm084.build_draft_report`, `study_plan_docx.generate_study_plan_docx`) yalnızca destekledikleri çalışmalara uygulanır. Hazır olmayan veya taslak modundaki yetenekler için API ve UI aynı yapılandırılmış hazırlık durumunu (`HTTP 409` + yapısal JSON) döner.
3. **Test Ortamında Taslak Sitotoksisite Altyapısı (`ISO_10993_5_CYTO` / `cyto-mtt-l929-draft-v0`):** `GLP2026-035_In_Vitro_Belge_Incelemesi.md` doğrulanmış eşlemesiyle Polar ve Apolar ayrı tutulur; `FM.244` absorbans, `FM.245` canlılık (**`%100, %50, %25, %12,5`** seri seyreltmeleri + pozitif/negatif kontroller, `%100` ekstraksiyon ortamına göre), `FM.246` geçerlilik olarak modellenir. Rapor yalnızca onaylı elektronik kayıtlardan beslenir; OCR, FM taramasıyla elektronik kaydı karşılaştırır. Teyit bekleyen kurallar varsayılan kural yapılmaz; resmî plan/rapor Word üretimi ve operasyonel plan onayı kilitli kalır.
4. **Gerçek İzlenebilir Onay İş Akışı:** Sitotoksisite çalışma planındaki `ÇY (STUDY_DIRECTOR)`, `QA`, `Yönetim (MANAGEMENT)` ve `Sponsor (SPONSOR)` adımları çalışma, belge tipi, belge sürümü, rol, onaylayan ve tarihle veritabanında izlenir. Plan onayı, rapor onayı ve müşteriye gönderim ayrı olaylardır. Sponsor yetki modeli ve adım sırası teyit bekleyen politika olarak açıkça işaretlenir. İrritasyonun mevcut onay akışı regresyonla korunur.
5. **İki Turlu Kanıt:** Tur 1 (ön-değişiklik taban + tam giriş noktası envanteri) kaydedildi; Tur 2 temiz geçici DB + geçici uploads dizininde hem API hem gerçek tarayıcı arayüzü ile `İrritasyon → Sitotoksisite → İrritasyon`, eski `template_version=NULL` irritasyon kaydı dışa aktarımı ve hazır olmayan 3. katalog testi (`ISO_10993_10_SENS`) korumasıyla doğrulanır.

### Kapsam Dışı / Kesin Sınırlar
- `main` merge, GitHub push, canlı sunucu deploy ve taslak Odoo SSO PR (`origin/feat/odoo-sso-user-mapping`) **yapılmaz**.
- Gerçek `nanolab_glp.db`, `runtime_8766/nanolab_glp_8766.db`, gerçek `uploads/` dizinine **dokunulmaz**; canlı açılış mevcut kayıt/kalibrasyonları değiştirmez.
- Müşteri taramaları veya gerçek müşteri kayıtları Git’e **eklenmez**.

---

## 2. Tur 1 Taban Bulguları ve Giriş Noktası Envanteri (`e0487fd`)

- **İrritasyon Tabanı (`SYNTH-R1-IC-001`):** Plan (`200`, 6 adım, `2026-12-10`–`2026-12-18`), operasyonel onay (`200`), Step 6 `CY`/`KG` (`200`), raw overview (`200`, 8 IC form), Study Plan DOCX (`200`, 89.172 byte, Intracutaneous/Rabbit/ISO 10993-23). Baseline testler: Backend 179/182 pass + 2 skipped + 1 pre-existing `test_live_facility_date:175`; Frontend 100/100 pass; Vite build yeşil.
- **Doğrulanan Ön-Değişiklik Hataları:**
  1. `/studies/{id}/export-study-plan` ve `/samples/{id}/study-plan-docx` hem `ISO_10993_5_CYTO` hem `ISO_10993_10_SENS` için `HTTP 200` ile Intracutaneous/Rabbit melez Word belgesi üretti.
  2. `/raw-verification/draft-report` koşulsuz `fm084_service.build_draft_report(db, study)` çağırıyor.
  3. `POST /planning/studies/{id}/approve` ve `scheduling_engine.py` `can_approve` bayrakları protokol hazırlığını denetlemiyor.
  4. `Planning.jsx:299-302, 349-353, 765-768` çalışmadan çalışmaya geçerken önceki çalışmanın `templateCode` değerini sızdırıyor; `Planning.jsx:671` ve `Studies.jsx:357-364, 875-882` blob hatalarını `extractBlobError` ile göstermiyor.
  5. `StudyRawDataModal.jsx` IC `FM177`, `SdReportWorkspace`, hardcoded 8 IC form listesi ve destek belgesi için legacy `/fm084/forms/{formCode}` çağırıyor.
  6. `raw_data_verification.py:753` (`parse_strict_value`) 3 ondalıklı absorbans değerlerini (`0.242`, `0.256`, `0.206`) binlik ayırıcı sanıp reddediyor (C2); `_get_entry_block_info` (`:1018`) `DRAFT` çalışmada veri girişini kilitliyor (C3).
  7. `templates.py:997-1014` (`get_template`) mevcut canlı DB'lerdeki 4 satırlı eski `ISO_10993_5_CYTO` `system_calibrations` satırlarını taslak şablonun üstüne yazıyor (C4).

---

## 3. Mimari Tasarım

### 3.1 `TestProtocolRegistry` ve Yapılandırılmış HTTP/UI Hazırlık Sözleşmesi
Yeni servis: `NanoGlp/backend/app/services/protocol_registry.py` (mevcut `templates.py` kataloğunu temel alır).

#### HTTP Durum Kodu Sözleşmesi
- **`409 Conflict`:** Bilinen bir katalog protokolünde henüz hazır olmayan / teyit bekleyen bir yeteneğin çağrılması (`PROTOCOL_NOT_READY`, `DRAFT_PENDING_CONFIRMATION`, `OPERATIONAL_APPROVAL_NOT_READY`, `STUDY_PLAN_TEMPLATE_NOT_READY`, `REPORT_GENERATOR_NOT_READY`, `FINAL_REPORT_NOT_READY`, `PROTOCOL_WORKFLOW_STEP_NOT_APPLICABLE`, `SHARED_SOURCE_NOT_SUPPORTED`).
- **`422 Unprocessable Entity`:** Geçersiz girdi, bilinmeyen `template_code`, çelişen şablon değişimi, hatalı 8×12 kuyu/grup girdisi veya legacy `/fm084/*` uyumsuzluğu (geriye dönük uyumluluk için `/fm084/*` 422 veya yapısal detail taşır).

#### Veritabanı Sürümleme ve Live-Docker Güvenliği
- `Study.template_version = Column(String(64), nullable=True)` ve `SampleRecord.template_version = Column(String(64), nullable=True)`.
- `_ensure_sqlite_columns()` (`main.py:28-40`) mevcut canlı SQLite veritabanına kolonları veri bozmadan ekler; yeni tablolar (`cytotoxicity_plate_records`, `cytotoxicity_plate_versions`, `study_approval_steps`) `app/models/__init__.py` üzerinden `Base.metadata.create_all()` ile eklenir.
- **Legacy okuma çözümü (yazma yok):** `template_code` `NULL` veya `"ISO_10993_23_IC"` ve `template_version` `NULL` olan mevcut kayıtlar çalışma anında `("ISO_10993_23_IC", "ic-v1")` olarak çözülür; canlı DB satırı değiştirilmez.
- `POST /api/v1/studies/`: opsiyonel `template_code` kabul eder, takma adları (`ISO_10993_5_CYT` → `ISO_10993_5_CYTO`) kanonikleştirir, bilinmeyen kodu `422` ile reddeder, `template_version` değerini registry'den atar (yalnızca `template_code` tamamen verilmemişse eski istemci uyumluluğu için `ISO_10993_23_IC` / `ic-v1` olur).

#### Kayıtlı Protokol Sürümleri ve Yetenek Matrisi
| Yetenek | `("ISO_10993_23_IC", "ic-v1")` | `("ISO_10993_5_CYTO", "cyto-mtt-l929-draft-v0")` | Diğer Katalog (`catalog-unready-v0`, örn. `ISO_10993_10_SENS`) |
|---|---|---|---|
| `lifecycle_status` | `PRODUCTION` | `DRAFT_TEST_MODE` | `NOT_READY` |
| `readiness_status` | `READY` | `DRAFT_PENDING_CONFIRMATION` | `PROTOCOL_NOT_READY` |
| `schedule_mode` | `FIXED_STANDARD` | `DRAFT_PROVISIONAL` | `UNAVAILABLE` |
| `planning_preview` | `True` | `True` | `False` |
| `draft_schedule` | `True` | `True` | `False` |
| `operational_plan_approval` | `True` | **`False` (409)** | **`False` (409)** |
| `study_plan_docx` | `True` (`generate_study_plan_docx`) | **`False` (409)** | **`False` (409)** |
| `raw_data_verification` | `True` | `True` | **`False` (409)** |
| `raw_data_in_draft_test_mode` | `False` (IC sıkı APPROVED kuralı korunur!) | **`True`** (C3 çözümü) | `False` |
| `cytotoxicity_mtt_workspace` | `False` | `True` | `False` |
| `draft_report_docx` | `True` (`fm084.build_draft_report`) | **`False` (409)** | **`False` (409)** |
| `final_report_release` | `True` | **`False` (409)** | **`False` (409)** |
| `customer_draft_approval` | `True` | **`False` (409)** | **`False` (409)** |
| `shared_sources` | `True` (`FM024/FM083`) | `False` | `False` |
| `fm084_legacy_routes` | `True` | `False` | `False` |
| `sd_ic_workspace` | `True` | `False` | `False` |
| `uses_water_bath_72h` | `True` | `False` | `False` |
| `uses_animals` | `True` | `False` | `True` / protokol meta |
| `uses_study_approval_workflow` | `True` (IC özet görünümü) | `True` (4 adım + 3 olay) | `False` |
| `uses_system_calibration` | `True` | **`False` (C4 çözümü)** | **`False` (C4 çözümü)** |

- **Servis Katmanı Savunması:** `fm084.build_draft_report(db, study)` ve `study_plan_docx.generate_study_plan_docx(db, study)` girişte `resolve_protocol(study)` denetimi yapar; yeteneği olmayan bir çalışma için doğrudan servis çağrısında dahi `PermissionError`/`ValueError` fırlatır (ancak `test_fm084.py`'deki `template_code` özniteliği olmayan sentetik `SimpleNamespace` nesneleri `None → ic-v1` geriye dönük uyumluluğuyla korunur).

### 3.2 Sitotoksisite Taslak Takvimi ve Canlı `SystemCalibration` Koruması (C4, I3, I6)
- `templates.py` içindeki `ISO_10993_5_CYTO` tanımındaki teyitsiz 4 adımlı örnek (Gün 0/4/7/8, `is_biological_fixed_time=True`, `equipment_windows`) kaldırılır; yerine **tek geçici başlangıç çapa adımı** (`order=1, day=0, is_biological_fixed_time=False, is_biological_reference=False, equipment_codes=(), equipment_windows=()`, `roles=(STUDY_DIRECTOR, TECHNICIAN)`) konur:
  - `"Taslak Deney Başlangıcı — In Vitro Sitotoksisite (MTT / L929) [Görev Takvimi Teyit Bekliyor]"`
- **C4 Çözümü (`SystemCalibration` Gölgelemesi):**
  - `get_template(code, db=db)` yalnızca `protocol.capabilities["uses_system_calibration"] == True` (`PRODUCTION`) olduğunda `SystemCalibration` satırlarını şablonun üzerine uygular; `DRAFT_PROVISIONAL` (`ISO_10993_5_CYTO`) ve `NOT_READY` protokollerde canlı DB'de önceden kalmış 4 satırlık kalibrasyon kayıtları **asla okunmaz ve silinmez/değiştirilmez**.
  - `GET /planning/calibration` ve `PUT /planning/calibration` yalnızca kalibrasyonu aktif (`PRODUCTION`) protokolleri listeler/günceller.
- **I3 Çözümü:** `protocol.schedule_mode == "DRAFT_PROVISIONAL"` iken `sync_replan_report_dates()` otomatik `target_end_date + 3 gün` `draft_due_date` üretmez (uydurma teslim hedefi engellenir); `ISO_10993_5_CYTO` meta TAT/süre alanları geçici/teyit bekliyor olarak işaretlenir (`test_report_delivery_and_overdue.py` açık tarihli kayıtları korunur).
- **C5/5 Çözümü:** `scheduling_engine.py` içindeki `can_approve` ve `can_approve_immediately` bayrakları (`:2246, :2440, :4563`) `protocol.capabilities["operational_plan_approval"]` gerektirir.
- **I6 Çözümü:** `operation_plan_xlsx.py:145` dipnotu yalnızca kapsamda `ISO_10993_23_IC` çalışması varsa `"İntrakütanöz Gün 0, uygulama tarihidir."` yazar; Sitotoksisite dışa aktarımında geçici taslak takvim notunu ekler.
- **I5 Çözümü:** `POST /planning/schedule-study` ve `POST /planning/preview-schedule`, mevcut `Study` veya `SampleRecord` üzerinde kayıtlı `template_code` ile çelişen başka bir şablon gönderimini sessizce ezmez (422 döner veya kayıttan okur); `CANONICAL_STUDY_CODE_MAPPINGS` kayıtlı şablonu olan çalışmayı ezmez.

### 3.3 Sitotoksisite Veri Modeli, Kesin Hesaplama Motoru ve OCR Karşılaştırması (C1, C2, C3, I1, I2)

#### A. Kanonik Grup Anahtarları (C1 Düzeltmesi — `GLP2026-035` Doğrulanmış Seri Seyreltmeler)
- **Blank Kenar Grupları:** `BLANK_LEFT`, `BLANK_RIGHT`, `BLANK_TOP`, `BLANK_BOTTOM`
- **%100 Canlılık Referansı (Blank'tan Kesin Ayrı):** `EXTRACTION_MEDIUM`
- **Kontrol Grupları:** `POSITIVE_CONTROL`, `NEGATIVE_CONTROL`
- **Test Özütü Seri Seyreltmeleri (1:2):** **`TEST_100` (`%100`), `TEST_50` (`%50`), `TEST_25` (`%25`), `TEST_12_5` (`%12,5`)**
  - Not: Hesaplama motoru bu kanonik 11 grubu doğrular ve ileride özel seyreltme etiketi gerekirse `extra_dilution_groups` ile genişletilebilir.

#### B. Veritabanı Tabloları (`backend/app/models/cytotoxicity.py`)
1. **`cytotoxicity_plate_records`:**
   - `id`, `study_id` (FK `studies.id`), `solvent_phase` (`"POLAR"` | `"APOLAR"`, unique `(study_id, solvent_phase)`),
   - `plate_date` (Date, nullable), `wavelength_nm` (Integer, default `570`), `reader_device` (String(120)), `extraction_medium` (String(255)),
   - `wells_json` (JSON: `{"A1": "0.242", ...}` — kesin yuvarlanmamış ondalık metinler),
   - `group_map_json` (JSON: grup anahtarı → kuyu kimlikleri listesi),
   - `morphology_note` (Text, nullable — yalnız SD/yetkili açıkça girerse; `FM.243` `"Uygun"` metninden uydurulmaz),
   - `current_version` (Integer, default `1`), `updated_by_id` (FK `users.id`), `updated_at`, `created_at`.
2. **`cytotoxicity_plate_versions`:**
   - `id`, `plate_record_id` (FK `cytotoxicity_plate_records.id`), `version` (Integer), `wells_json`, `group_map_json`, `plate_date`, `extraction_medium`, `change_reason` (v2+ için zorunlu), `entered_by_id` (FK `users.id`), `entered_at`.

#### C. Doğrulama ve Kesin Hesaplama Kuralları (C1, I2)
- **Girdi doğrulama (`422`):**
  - Kuyu anahtarları `^[A-H](?:[1-9]|1[0-2])$` (`A1`–`H12`) olmalı.
  - Kuyu değerleri geçerli pozitif/sıfır-üstü sonlu `Decimal` metinleri olmalı (virgül/nokta normalize, bilimsel/NaN/negatif reddedilir).
  - Grup üyelikleri **ayrık (disjoint)** olmalı (aynı kuyu iki grupta olamaz) ve tüm grup kuyuları `wells_json` içinde bulunmalı.
  - `EXTRACTION_MEDIUM` grubu boş olamaz ve ham ortalaması `> 0` olmalıdır (`ZeroDivisionError` engellenir).
  - Polar ve Apolar plakalar bağımsız kaydedilir ve bağımsız hesaplanır.
- **FM.244 (Absorbans):** Her grup için ham kuyucuklar, yuvarlanmamış tam ortalama (`mean_raw`), basılı form hassasiyetinde 3 ondalık ortalama (`mean_3dp = ROUND_HALF_UP(0.001)`), standart sapma (`sd_3dp`), kuyu sayısı (`n`).
- **FM.245 (Canlılık — `viability_pct`):**
  - `EXTRACTION_MEDIUM`: rapor tablosunda `%100.00` referans (`is_reference=True`, `<70%` kontrolüne dahil edilmez).
  - Diğer her grup `g` (`POSITIVE_CONTROL`, `NEGATIVE_CONTROL`, `TEST_100`, `TEST_50`, `TEST_25`, `TEST_12_5`) için **yuvarlanmamış ham ortalamalardan**:
    $$\text{viability\_pct}(g) = \text{ROUND\_HALF\_UP}\!\left(\frac{\text{mean\_raw}(g)}{\text{mean\_raw}(\text{EXTRACTION\_MEDIUM})} \times 100,\ 2\right)$$
  - `GLP2026-035` 12 doğrulanmış kıstas (2 ondalık birebir):
    - Polar: Pozitif `6.45`, Negatif `98.73`, `%100` `84.67`, `%50` `87.63`, `%25` `90.59`, `%12.5` `95.14`.
    - Apolar: Pozitif `4.36`, Negatif `95.53`, `%100` `80.79`, `%50` `83.59`, `%25` `89.10`, `%12.5` `90.86`.
  - `%100` seyreltilmemiş test özütü (`TEST_100`) için `< 70%` sitotoksisite sinyali açıkça vurgulanır; `>` vs `>=` sınır ifadesi `PENDING_CONFIRMATION` notuyla gösterilir ve `FM.246` geçerlilik sonucundan kesin olarak ayrı tutulur.
- **FM.246 (Geçerlilik ve Blank Tanısı):**
  - İki aday blank ortalaması şeffaf şekilde **birlikte** hesaplanır (hiçbiri resmî SOP.041 kuralı olarak kilitlenmez):
    1. `blank_all_wells_mean`: tüm blank kuyularının eşit ağırlıklı ortalaması + SD (3 ondalık + tam değer).
    2. `blank_four_edge_groups_mean`: `BLANK_LEFT`, `BLANK_RIGHT`, `BLANK_TOP`, `BLANK_BOTTOM` grup ortalamalarının eşit ağırlıklı ortalaması (3 ondalık + tam değer).
  - Sağ ve sol kenar blank farkı iki payda ile şeffaf biçimde sunulur (`diff_pct_vs_mean_of_edges`, `diff_pct_vs_left`, `diff_pct_vs_right`), çünkü ±15% yönü teyit bekliyor.
  - `validity_status = "PROVISIONAL_PENDING_SOP_CONFIRMATION"`.

#### D. `raw_data_verification` Entegrasyonu, `parse_strict_value` Düzeltmesi ve OCR Karşılaştırması (C2, C3, I1, I2)
- **C2 Çözümü (`parse_strict_value`):** Yeni `value_type = "decimal_od"` (ve `"decimal_pct"`):
  - `decimal_od`: `0.242`, `0,256`, `1.045`, `0.248500` gibi ondalık absorbansları `_AMBIGUOUS_GROUPING_RE` binlik-ayırıcı filtresine takılmadan kesin `Decimal` olarak ayrıştırır (`FM.084` `number` tipi için binlik-ayırıcı koruması aynen kalır!).
- **C3 Çözümü (`DRAFT_TEST_MODE`):**
  - `authorize_study_access`: `protocol.capabilities["raw_data_verification"]` kontrolü yapar.
  - `_get_entry_block_info`: `protocol.capabilities["raw_data_in_draft_test_mode"] == True` ise `StudyStatus.DRAFT` çalışmada veri girişine izin verir (`ISO_10993_23_IC` için `APPROVED`/`IN_PROGRESS` + `FUTURE_TASK_DATE` kilidi sıfır değişiklikle korunur).
  - `FM244`/`FM245`/`FM246` sayfaları `unconfirmed_schedule_date=True` (`step_order=None`, `day=None`, `day_offset=None`) olduğundan `expected_date=None` olur; sahte gecikme veya gelecek tarih kilidi oluşmaz.
- **Tek Doğruluk Kaynağı & Senkronizasyon (I2):**
  - `FM244` / `FM245` / `FM246` `RawManualEntry` özet slotları **yalnızca `CytotoxicityPlateRecord` kaydedildiğinde** senkronize edilir (doğrudan `POST /raw-verification/manual-entries` ile `FM244/245/246` üzerine yazılarak plaka↔özet kayması oluşması engellenir; `409` ile plaka editörüne yönlendirilir).
  - Slot şeması (Polar ve Apolar ayrı `page_key`):
    - `FM244`: sayfalar `FM244-POLAR`, `FM244-APOLAR`; satırlar `EXTRACTION_MEDIUM`, `POSITIVE_CONTROL`, `NEGATIVE_CONTROL`, `TEST_100`, `TEST_50`, `TEST_25`, `TEST_12_5`; alan `mean_absorbance` (`unit="OD"`, `value_type="decimal_od"`, **3 ondalık** basılı form hassasiyeti).
    - `FM245`: sayfalar `FM245-POLAR`, `FM245-APOLAR`; satırlar `POSITIVE_CONTROL`, `NEGATIVE_CONTROL`, `TEST_100`, `TEST_50`, `TEST_25`, `TEST_12_5`; alan `viability_pct` (`unit="%"`, `value_type="decimal_pct"`, **2 ondalık**).
    - `FM246`: sayfalar `FM246-POLAR`, `FM246-APOLAR`; satırlar `BLANK_ALL_WELLS`, `BLANK_EDGE_4GROUPS`, `BLANK_LEFT`, `BLANK_RIGHT`; alan `blank_absorbance` (`unit="OD"`, `value_type="decimal_od"`, **3 ondalık**).
  - Plaka v2+ güncellendiğinde değişen slotlarda yeni `RawManualEntryVersion` (`change_reason` + düzenleyen `user.id`) oluşturulur ve önceki aktif `RawFieldVerification` kayıtları geçersiz kılınır (2. kişi yeniden doğrulama gerekir).
  - **OCR Karşılaştırması:** Ortak `POST /studies/{id}/raw-verification/scan-batches` ile yüklenen `FM.244`/`FM.245`/`FM.246` PDF taramaları, elektronik özet slotlarıyla alan bazında karşılaştırılır (`MATCHED` / `MISMATCHED` / `UNREADABLE` / `SOURCE_UNMATCHED`) ve 2. kişi insan doğrulamasına sunulur.
- **I1 Çözümü (`supporting_docs`):**
  - `PROTOCOL_FORM_PROFILES["ISO_10993_5_CYTO"]["supporting_docs"] = []` (IC-only `raw_forms.build_report_sources_status` çağrılmaz ve `FM.027` vb. kapanış kapısı teyit beklemeden bloklayıcı yapılmaz).
  - Sitotoksisitenin referans destek formları (`FM235–FM243`, `FM088`, `FM027`, `FM048`, `FM051`) `reference_forms_pending_confirmation` bilgi alanı olarak sunulur; `FM.243` için `"Morfoloji rapor metni kaynağı teyit bekliyor"` notu taşınır.
- **Rapor Veri Önizleme (`GET /api/v1/studies/{id}/cytotoxicity/report-data`):** Yalnızca `is_verified=True` doğrulanmış elektronik alanlardan beslenir; doğrulanmamış alanlar `UNVERIFIED`, morfoloji `PENDING_CONFIRMATION`, Word çıktısı `409` kilitli kalır.

### 3.4 Gerçek Onay İş Akışı (`StudyApprovalStep`) ve RBAC (C5, C6)
- Yeni model: `NanoGlp/backend/app/models/study_approval.py` (`study_approval_steps`).
- Kolonlar: `id`, `study_id` (FK), `workflow_stage` (`PLAN_APPROVAL` | `REPORT_APPROVAL` | `CUSTOMER_DISPATCH`), `document_type` (`STUDY_PLAN` | `DRAFT_REPORT` | `FINAL_REPORT` | `CUSTOMER_DISPATCH`), `document_version` (örn. `"v1"`), `role_code`, `role_label`, `step_order`, `status` (`PENDING` | `APPROVED` | `REJECTED` | `REVOKED`), `approver_user_id` (nullable FK), `approver_name`, `approver_role_snapshot`, `recorded_by_user_id` (nullable FK), `recorded_by_name`, `is_external_recorded` (Boolean), `approved_at`, `decision_note`, `external_reference`, `metadata_json` (JSON — alıcı/denetim tarihi/dahili bildirim tarihi için), `created_at`, `updated_at`.
- **C6 Çözümü (RBAC):**
  - `endpoints/study_approvals.py` `Depends(get_current_user)` kullanır (`require_management_write` DEĞİL!), böylece `is_read_only=True` olan `QA` ve `PLANNING_COORDINATOR` kendi adımlarını imzalayabilir:
    - `STUDY_DIRECTOR`: atanmış `STUDY_DIRECTOR` (`TFM` hariç) veya `SYSADMIN`/`ADMIN`
    - `QA`: `QA` (çalışmada `qa_officer_id` atanmışsa yalnız o kullanıcı) veya `SYSADMIN`/`ADMIN`
    - `MANAGEMENT`: `TFM`, `PLANNING_COORDINATOR` veya `SYSADMIN`/`ADMIN`
    - `SPONSOR`: mevcut yetki modelinde harici Sponsor rolü yoktur (uydurulmaz); yetkili dahili personel (`STUDY_DIRECTOR`/`QA`/`TFM`/`SYSADMIN`/`ADMIN`) yalnızca zorunlu `approver_name` + `external_reference` ile harici teyit kaydı girebilir (`is_external_recorded=True`, `"Sponsor yetki modeli teyit bekliyor"` uyarısı).
    - `CUSTOMER_DISPATCH`: `STUDY_DIRECTOR` (atanmış), `TFM`, `SALES`, `SYSADMIN`/`ADMIN` tarafından ayrı gönderim olayı olarak kaydedilir (plan onayı veya rapor onayıyla asla birleştirilmez).
  - Her onay adımında API `can_act: bool` ve `can_act_reason: str | None` döner; frontend butonları global `!isReadOnly` yerine sunucunun `can_act` bayrağından beslenir.
  - `endpoints/cytotoxicity.py` `Depends(get_current_user)` + `raw_data_verification.authorize_study_access(...)` kullanır (atanmış `TECHNICIAN`/`ANALYST` erişebilir).
- **C5/3 Çözümü (`SampleTracking` İş Akışı Koruması):**
  - `ISO_10993_23_IC`: Mevcut 11 adımlı iş akışı (Step 2, 3, 6 `CY`/`KG`, 11 `CY`/`KG`/`TBY`) **birebir korunur**.
  - `ISO_10993_5_CYTO` (`uses_animals=False`, `final_report_release=False`): Step 2 (Etik Kurul/HADYEK) ve Step 3 (Hayvan Siparişi) `not_applicable=True` olarak işaretlenir ve API `409` ile engeller; Step 6 ve Step 11 resmi onay/final-gönderim bypass'ı kapatılır (`409` + Sitotoksisite Onaylar paneline / hazırlık durumuna yönlendirir).
  - Hazır olmayan 3. test (`NOT_READY`): Step 6 / Step 11 resmi plan/rapor serbest bırakma bypass'ı `409` ile kapatılır (mevcut tarihsel Excel/Satış/Numune Kabul verileri okunmaya ve düzenlenmeye devam eder).
- **C5/4 Çözümü (Cascade Temizlik):** `purge_study_cascade` ve `reset_all_operational_data` (`endpoints/studies.py`) yeni `cytotoxicity_plate_versions`, `cytotoxicity_plate_records` ve `study_approval_steps` tablolarını da temizler.

### 3.5 Frontend Tasarım Özeti (I4, I5)
1. **`Planning.jsx`:** `templates` listesi hazırlık metasıyla döner (`ISO_10993_23_IC`, `ISO_10993_5_CYTO`, ve katalog durumu); `selectSampleForPlanning`, `syncFormWithStudy`, `loadCalendar` her geçişte `templateCode` değerini hedef kayıttan sıfırlayıp kurar (sıfır sızıntı); `downloadStudyPlanDocx` `extractBlobError` kullanır; taslak/hazır-değil protokollerde operasyonel onay ve Word indirme kilitli + açık hazırlık banner'ı görünür.
2. **`Studies.jsx`:** Protokol rozeti (`template_code`, `template_version`, `lifecycle_status`); Yeni Çalışma modalında `template_code` seçimi; `Study Plan İndir` için `extractBlobError` + hazırlık kilidi; `Study Report İndir` IC için mevcut `/fm084/draft` yolunu (legacy uyumluluk + `report-download.test.mjs`), non-IC için `/raw-verification/draft-report` + hazırlık kilidini kullanır; `"Onaylar"` butonu ile `StudyApprovalsPanel` erişimi; hardcoded `'Salin'/'Yağ'/'EQ-WB-001'` temizlenir.
3. **`StudyRawDataModal.jsx` + `CytotoxicityWorkspace.jsx` + `StudyApprovalsPanel.jsx`:**
   - `overview.protocol_readiness` üzerinden tamamen protokol-sürümlü çalışır.
   - `ISO_10993_23_IC`: mevcut 4 sekme + yeni `Onaylar` özeti (regresyonsuz).
   - `ISO_10993_5_CYTO`: Polar/Apolar ayrı `FM.244` 8×12 plaka + canlı `FM.245` (%100/%50/%25/%12,5) + ayrı `FM.246` (iki blank adayı + teyit uyarısı) + OCR karşılaştırma/inceleme + `Onaylar` (ÇY/QA/Yönetim/Sponsor + Plan/Rapor/Gönderim ayrımı) + `Rapor` veri önizleme ve kilitli Word bandı.
   - Hazır olmayan 3. test: açık `PROTOCOL_NOT_READY` durumu, boş form listesi, sıfır IC bileşeni.
4. **`SampleTracking.jsx`:** Şablon listesi hazırlık etiketi ve In Vitro için `"In Vitro — Hayvan yok"` gösterimi; Study Plan DOCX için hazırlık koruması; In Vitro örnekte Step 2/3 "Uygulanmaz (In Vitro)" gösterimi.
5. **Mevcut Test Uyumluluğu (I4):** `test_raw_data_verification.py:1269`, `frontend/tests/report-download.test.mjs` ve `frontend/tests/raw-review.test.mjs` yeni bileşen/protokol sözleşmesine uygun güncellenir.

---

## 4. Teyit Bekleyen Maddeler (Açıkça Kilitli Tutulanlar)
1. **Blank ortalama formülü (SOP.041):** 48 kuyucuk eşit ağırlık vs 4 kenar grubu eşit ağırlık.
2. **Kontrol geçerlilik eşikleri ve sınır ifadeleri:** Pozitif/negatif kontrol eşikleri, ±15% fark yönü ve `>` / `>=` sınır ifadesi.
3. **Morfoloji değerlendirme kaynağı:** Rapor metninin hangi kaynak yapıdan üretileceği (`FM.243` `"Uygun"` kaydından otomatik metin üretilmez).
4. **Sabit görev tarihleri ve cihaz pencereleri:** L929 ekim, ekstraksiyon, dozlama ve 24s MTT okuma ofsetleri ve CO2 inkübatör / etüv kuralları (katalogdaki 4 adımlı örnek ve `GLP2026-035` tarihleri kural yapılmadı).
5. **Temiz düzenlenebilir Word şablonları:** Sitotoksisite Study Plan ve Draft/Final Report `.docx` şablonları.
6. **Sponsor onay yetki modeli ve onay adımları sırası:** Harici sponsor hesabı açılıp açılmayacağı ve ÇY / QA / Yönetim / Sponsor adımlarında katı sıra kuralı.
7. **Saklama / çevresel kayıt kapanış kuralları:** In Vitro cihaz/ortam günlüklerinin (`FM.027` vb.) zorunluluk kapısı.
