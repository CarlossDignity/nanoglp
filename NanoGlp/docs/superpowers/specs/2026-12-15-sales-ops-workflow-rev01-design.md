# GLP Satış ve Operasyon İş Akışı (Rev.01) — Sağ Çekmece, Sıralı Kapılar, Rol Matrisi ve FM.060 Sözleşme Tasarımı

**Tarih:** 15.12.2026  
**Dal:** `feat/sales-ops-workflow-rev01` (taban: `73cc0d5`)  
**Kaynak Belgeler:** `C:\Users\Lenovo\Desktop\satis\GLP_Is_Akis_Semasi_Rev01 (1).docx`, `C:\Users\Lenovo\Desktop\satis\sponsor sözleşmesi.docx` (`FM.060 Rev 02`)  
**Onay Durumu:** Kullanıcı tarafından onaylandı (`15.12.2026`).

---

## 1. Amaç ve Kapsam

Numune & Çalışma Takip ekranındaki sağ çekmeceyi `GLP_Is_Akis_Semasi_Rev01` belgesindeki **11 sıralı adıma (`01–10` + `08A`)** göre baştan düzenlemek; hem backend (HTTP 409) hem arayüzde **bir önceki adım tamamlanmadan sonraki adıma geçişi engellemek**; eksik rolleri oluşturup yetkileri ayrıştırmak; gerçek **`FM.060` Sponsor Sözleşmesi (`.docx`)** üretimini bağlamak; ve **TLP Talep Kodu / GLP Çalışma Kodu** alanlarını çekmecenin en altına taşıyarak yalnız **`GLPtoTLP` (`GLPTOTLP`) + `SYSADMIN`** yetkisine bağlamak.

### Kapsam Dışı (Anti-Goals)
- Canlı `nanolab_glp.db` veritabanına, mevcut kullanıcılara, parolalara veya özel rol atamalarına dokunulmaz (yeni roller yalnızca `role_permissions` kataloğuna eklenir; kullanıcı atamalarını sistem yöneticisi Kullanıcı Yönetimi'nden yapar).
- Eski/tarihsel kayıtlar (`< 03.11.2026`, Excel arşiv veya önceden planlı kayıtlar) sıralı kilit yüzünden bozulmaz.
- Örnek müşteri PDF'i (`MEASUR LABS`) veya örnek teklif numarası (`T26004641IT` / `04.03.2026`) Git'e eklenmez.

---

## 2. Rol Matrisi ve Yetki Kuralları

| Rol Kodu | Rol Etiketi | Durum | Ekran Yetkisi | İş Akışı Yetkisi |
| --- | --- | --- | --- | --- |
| `SALES` | Satış Sorumlusu | Mevcut (etiket güncellenir) | `samples: WRITE` | Yeni Kayıt, Adım `01`, Adım `02` |
| `SALES_SUPPORT` | Satış Destek Personeli | **Yeni** | `samples: WRITE` | Adım `04`, `06`, `07`, `08`, `08A`, `10` (+ erken iptal) |
| `PLANNING_COORDINATOR` | GLP Test Birim Yöneticisi (TBY) | Mevcut (`samples: WRITE` açılır; diğer ekranlar `READ` kalır) | `samples: WRITE`, `personnel/studies/conflicts: READ` | Adım `03` (onay/iade + alan/miktar), Adım `09` (TBY sevkiyat onayı/iade). **Kod atama yetkisi buradan ayrılır.** |
| `GLP_LAB_MANAGER` | GLP Laboratuvar Müdürü | **Yeni** | `samples: WRITE`, `planning: WRITE`, `studies/conflicts: READ` | Adım `05` (analiz başlangıç/bitiş — manuel veya protokolden hesap) |
| `TRM_KABUL` / `TRM_ACCEPTANCE` | GLP Numune Kabul Sorumlusu | Mevcut | `samples: WRITE` | Adım `09` (Numune Kabul sevkiyat onayı/iade) + Edirne teslimi + TRM teknik kabul |
| `GLPTOTLP` | GLP / TLP Kod Yetkisi (GLPtoTLP) | **Yeni** | `samples: WRITE` | Çekmecenin en altındaki **TLP Talep Kodu** ve **GLP Çalışma Kodu** düzenleme/atama |
| `SYSADMIN` / `ADMIN` | Sistem Proje Yöneticisi | Mevcut | Tüm ekranlar `WRITE` | Tüm adımlar + TLP/GLP kod yetkisi dahil tam erişim |

---

## 3. Sıralı 11 Adımlı Akış (`01`–`10` + `08A`) ve Kapılar

Veri saklama: `SampleShipment.data["rev01"]` (mevcut `sample_shipments` tablosunda optimistic locking `revision` + `AuditLog` ile, sıfır yıkıcı şema değişikliği).

| Adım | Sorumlu Rol | İşlem / Zorunlu Alanlar | Geçiş Kapısı & Geri Dönüş |
| --- | --- | --- | --- |
| **01** | `SALES` | `+ Yeni Kayıt` veya Adım 01: `glp_type` (`GLP`/`NON-GLP`), `sponsor_name`, `billing_company`, `requested_analysis`, `test_item_name`, `quote_no`, `quote_date` + **OCR ÇALIŞTIRILMADAN** `quote_pdf` ve `customer_approval` (sözleşme/mail görüntüsü). *(Kullanıcı 15.12.2026 kararı: Teklif aşamasında numune İstanbul'a henüz ulaşmadığından numune fotoğrafı Adım 01'den çıkarılıp Adım 04'e taşındı.)* | Tüm zorunlu alanlar + 2 belge türü (teklif + müşteri onay beyanı) yüklendiğinde `01` tamamlanır → `02` açılır. |
| **02** | `SALES` | TIIS, CoA, MSDS/SDS ve destekleyici belgeler yüklenir (**OCR burada çalışır**, boş kutucukları doldurur, fark/çelişkileri gösterir). | `01` tamamlanmadan kilitli (409). En az 1 destekleyici/TIIS belgesi yüklendiğinde `02` tamamlanır → `03` açılır. |
| **03** | `PLANNING_COORDINATOR` | Belgeler incelenir. `area_calculation` (alan hesabı) ve `required_quantity` (gerekli numune miktarı) girilir. | `02` tamamlanmadan kilitli (409). **Hayır / İade (gerekçe zorunlu)** → `02`'ye geri döner (`returned_from_03`), `04+` kilitli kalır. **Evet / Onay** → `04` açılır. |
| **04** | `SALES_SUPPORT` | `payment_status`, `payment_amount`, `payment_currency`, `arrived_istanbul` (`Evet`/`Hayır`), `istanbul_arrival_date` (Evet ise zorunlu) ve İstanbul'a ulaştıktan sonra `sample_photos` (numune fotoğrafları). | `03` onaylanmadan kilitli (409). **`arrived_istanbul = Hayır` ise `05` KİLİTLİ KALIR (409) ve numune fotoğrafı yüklenemez (409)!** `Evet` + ödeme bilgileri tamamlanınca `05` açılır ve numune fotoğrafı eklenebilir. |
| **05** | `GLP_LAB_MANAGER` | `analysis_start_date` ve `analysis_end_date` (manuel giriş VEYA protokolden otomatik bitiş hesabı). Ayrıca ÇY `POST /studies/{id}/complete` tıkladığında gerçek bitiş tarihi (`facility_today()`) otomatik `SampleRecord.experiment_end_date` alanına yazılır. | `04` tamamlanmadan kilitli (409). `end >= start` doğrulamasıyla `05` tamamlanır → `06` açılır. |
| **06** | `SALES_SUPPORT` | `FM.060` Sponsor Sözleşmesi tüm alanları (01–05 ve OCR verilerinden otomatik ön-dolumlu) kontrol/tamamlama + **"Sponsor Sözleşmesi Oluştur (.docx)"** ile gerçek `FM.060` Word dosyası üretme ve indirme. | `05` tamamlanmadan kilitli (409). Sözleşme `.docx` oluşturulduğunda `06` tamamlanır → `07` açılır. |
| **07** | `SALES_SUPPORT` | Islak imzalı Sponsor Sözleşmesi (`signed_agreement`) yüklenir. | `06` tamamlanmadan kilitli (409). Dosya yüklendiğinde `07` tamamlanır → `08` açılır. |
| **08** | `SALES_SUPPORT` | Kargo fotoğrafı (`shipment_photo`) yüklenir. | `07` tamamlanmadan kilitli (409). Fotoğraf yüklendiğinde `08` tamamlanır → `08A` açılır. |
| **08A** | `SALES_SUPPORT` | Çalışma İptal durumu (`Evet` / `Hayır`). `Evet` ise iptal sebebi zorunlu; tarih ve personel otomatik kaydedilir, `stored_status = CANCELLED`, süreç sonlanır (09, 10 ve planlama kilitlenir). *(Ek: `SALES_SUPPORT`/`SYSADMIN` Adım 01–08 arasında da gerekçeli erken iptal yapabilir.)* | `08` tamamlanmadan kilitli (409). `Hayır` seçilince `09` açılır; `Evet` seçilince süreç biter. |
| **09** | `TRM_KABUL`/`TRM_ACCEPTANCE` + `PLANNING_COORDINATOR` | İki sorumlu **ayrı ayrı** (farklı kullanıcı kimliğiyle) sevkiyat onayı verir; gerekçeli iade `08`'e döndürür. İki onay sonrası TRM Edirne teslim tarihini de kaydedebilir. | `08A = Hayır` olmadan kilitli (409). Her iki onay tamamlanınca `10` açılır. |
| **10** | `SALES_SUPPORT` | Fatura (`invoice_file`) yüklenir ve ödeme durumu güncellenir. Erken yükleme serbesttir; `analysis_end_date` tarihine ≤ 7 gün kaldığında uyarı rozeti gösterilir. | `09` çift onayı bitmeden kilitli (409). Fatura + ödeme kaydıyla süreç tamamlanır. |

---

## 4. Sağ Çekmece Yerleşimi (`SampleTracking.jsx`)

1. **Çekmece Üstü:** Talep/Çalışma Kodu özeti, durum rozetleri, `Çalışma Bilgileri (Belgeden Okunan Testler & Belge Çelişkileri)` ve çoklu test bağlantıları.
2. **Tek Birleşik İş Akışı (`01` → `13`):**
   - `01` → `10` (+ `08A`) — Satış, Sözleşme ve Sevkiyat sıralı kapıları (`İlgili kişiler` Adım `01`'de, OCR fark uygulama Adım `02`'de, `Müşteri taahhüt tarihi` Adım `06`'da). Eski `▶ Satış ve sevkiyat işlemleri`, `a)` özeti ve katlanabilir eski çekmece tamamen kaldırılmıştır.
   - `11` — Laboratuvar Teknik Kabul, Ekstraksiyon ve Hayvan / Sarf (TRM'ye özgü tekrar etmeyen alanlar).
   - `12` — Planlama, Takvim, ÇY Atama, `Study Plan (.docx)` ve Resmî Çalışma Planı İmzası (`ÇY / KG` → `Study Initiation Date`).
   - `13` — Taslak & Final Raporlama (Planlanan/Gerçekleşen Taslak Rapor, Müşteri Onayı, Final Ödeme/Çelişki Teyidi, Final Rapor Onayları).
3. **Çekmecenin En Altı:** **`TLP Talep Kodu & GLP Çalışma Kodu Yönetimi`** — düzenleme/atama yalnız `GLPTOTLP` ve `SYSADMIN` kullanıcılarına açık.

---

## 5. `FM.060` Sponsor Sözleşmesi Şablonu

- Temiz kurumsal şablon: `NanoGlp/backend/app/templates/fm060_sponsor_agreement_template.docx` (orijinal `FM.060 Rev 02` yapısı, üstbilgi, 15 İdari Şart maddesi, 8 Ödeme İlkesi TR/EN, Garanti Bankası IBAN ve imza blokları korunur; örnek `T26004641IT` / `04.03.2026` metinleri `{{QUOTE_NO}}` / `{{QUOTE_DATE}}` yer tutucularına çevrilir).
- Servis: `NanoGlp/backend/app/services/fm060_sponsor_agreement.py` — tüm birleştirilmiş hücreleri (Tablo 0, Tablo 1, Tablo 2) hatasız doldurur ve `.docx` baytları üretir.
