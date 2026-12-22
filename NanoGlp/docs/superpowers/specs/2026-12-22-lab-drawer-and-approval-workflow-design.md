# Tasarım Dokümanı: Edirne Laboratuvar Sağ Çekmecesi, İki Sekmeli İş Akışı ve Çok Aşamalı Onay Zinciri (Rev.02)

**Tarih:** 22.12.2026  
**Durum:** ONAYLANDI (Kullanıcı Onaylı · 22.12.2026 — Seçenek 1 + `REPORTING` statüsü + Otomatik Edirne Teslim Tarihi)  
**Dal:** `feat/tree-authorization` (mevcut Yetki Ağacı + Yönetici Hiyerarşisi + `EXTRACTION_TECHNICIAN` üzerine)  
**Seçilen Yaklaşım:** **Yaklaşım B** — Tek Sağ Çekmece İçinde Rol-Duyarlı 2 Sekme (`[Satış & Sevkiyat]` | `[Laboratuvar & Raporlama]`)

---

## 1. Amaç ve Neden

Mevcut Numune & Çalışma Takip sağ çekmecesi (`SalesOpsWorkflow` 01–10 + altındaki eski 11–13 kartları) satış ekibinin ihtiyacını karşılarken Edirne laboratuvar ekibinin (Emine / Lab Müdürü, Koray / TRM & Rapor Gönderim, Çalışma Yöneticileri, TBY, QA) gerçek sahadaki iş akışını, belge zincirini ve onay kapılarını tam olarak ayırmıyor:

1. **Satış vs Laboratuvar görünürlük karmaşası:** Satış personeli Adım 05'i (Analiz Tarihleri) düzenlenebilir zincir adımı olarak görüyor; Edirne tarafında ise kimin ödeme bilgisini görüp göremeyeceği (`Emine + Koray` yalnız) ve hayvan siparişi/kabul belgelerinin yalnız Emine'ye özel olması henüz uygulanmamış.
2. **Ay bazlı sözleşme/taslak plan tarihi ile gerçek operasyonel takvim ayrımı:** Adım 05 şu an tam takvim tarihi (`GG.AA.YYYY`) alıp doğrudan `SampleRecord.planned_start` / `experiment_start_date` alanlarına yazıyor; bu da planlama motorunun gün hesabını ve `ONGOING` statüsünü karıştırıyor. Yeni karara göre:
   - Her çalışma/test için **ay bazlı (`AA.YYYY – AA.YYYY`)** tahmini dönem **ÇY tarafından girilip Emine tarafından onaylanacak**.
   - Çok testli bir numunede (ör. İrritasyon `02.2027 – 03.2027`, Sensitizasyon `02.2027 – 05.2027`) her testin kendi **Draft Study Plan (`.docx`)** belgesi kendi onaylı ay aralığını (`02.2027 – 03.2027` vb.), **FM.060 Sponsor Sözleşmesi** ise numuneye bağlı tüm testlerin kapsayıcı aralığını (`min(başlangıç) → max(bitiş)`, yani `02.2027 – 05.2027`) gösterecek.
   - Gerçek gün/ay/yıl analiz başlangıç tarihi ise **Çalışma Planlama** motorunda tamamen izole kalacak; Operasyonel Takvim, Taslak Rapor ve Final Rapor her zaman tam tarih (`GG.AA.YYYY`) kullanacak.
3. **Eksik Edirne laboratuvar belgeleri ve onay kapıları:**
   - Kargo fotoğrafı tek slot yerine **Kargo İç Görsel** + **Kargo Dış Görsel** olmalı.
   - Edirne numune teslimi sonrası **Çalışma Adı + Islak İmzalı Etik Kurul Onay Belgesi** yükleme adımı eklenmeli.
   - **Hayvan Siparişi ve Kabulü** yalnızca Emine'ye (+ SYSADMIN) özel olmalı ve teslimde 3 ayrı zorunlu belge (**Hayvan Teslim Belgesi**, **Hayvan Uygunluk Belgesi**, **Dezenfeksiyon Belgesi**) + `Sorun yok / Sorun var` seçimi (`Sorun var` seçilirse 4. zorunlu belge **Sorun / Hasar Tutanağı**) içermeli.
   - **Gerçek Çalışma Planlama:** ÇY gerçek analiz başlangıç tarihini girip `DRAFT` takvim oluşturacak; **Emine** kontrol edip kendi onay butonuna bastığında `APPROVED` olacak (Resmî Study Plan belge imzaları ÇY + QA olarak ayrı kalacak).
   - **Ödeme → Taslak Rapor → Müşteri Onayı → Final Rapor Gönderimi:** Bazı müşterilerin taslak raporla yetinip ödeme yapmaması nedeniyle, **Satış fatura yükleyip "Ödeme Tamamlandı"** demeden **Koray** Taslak Rapor gönderemeyecek; Koray gönderince **`Taslak Rapor Gönderildi`** tıklayacak; müşteri onaylayınca Koray **`Taslak Rapor Onaylandı`** + **onay beyanı / mail görseli** yükleyecek; ardından **SD + TBY + QA** kendi ekranlarından onaylayınca Final Rapor gönderilebilir duruma düşecek ve **Koray** gönderip **`Final Rapor Gönderildi`** tıklayınca numune/çalışma tamamlanacak.

---

## 2. Hedefler, Kapsam Dışı (Non-Goals) ve Anti-Goals

### Hedefler
- **İki sekmeli rol-duyarlı sağ çekmece:** `[Satış & Sevkiyat]` ve `[Laboratuvar & Raporlama]` sekmeleri; rolüne göre doğru varsayılan sekme açılır ve her sekmede bekleyen aksiyon sayacı rozeti bulunur.
- **Rev.02 sınırı (mevcut kayıt koruması):** Tüm yeni sert zorunlu kilitler **yalnızca Rev.02 yayını sonrasında açılacak yeni kayıtlarda** (`workflow_schema == "rev02"`) zorunlu uygulanır. Canlı veritabanında hâlihazırda mevcut / devam eden (`EXPECTED` / `PLANNED` / `ONGOING` / `COMPLETED`) kayıtlar geriye dönük kilitlenmez; mevcut akışları bozulmadan ilerler (yeni belgeler isteğe bağlı görüntülenip eklenebilir).
- **Ay bazlı dönem izolasyonu:** `AA.YYYY – AA.YYYY` yalnızca üst bilgi şeridi, FM.060 Sponsor Sözleşmesi ve Draft Study Plan (`.docx`) Bölüm 4 özet `Experiment Start / Completion Date` satırlarında kullanılır; gerçek `planned_start` / `experiment_start_date` / `StudyStep` / Final Report tarihlerine **asla** yazılmaz.
- **Rol & gizlilik güvenliği (defense-in-depth):**
  - Edirne'de ödeme/fatura görünürlüğü (`visibility.financials`) yalnızca **Emine** (`GLP_LAB_MANAGER`) ve **Koray** (`TRM_KABUL` / `TRM_ACCEPTANCE`) için açık; ÇY, QA ve Teknisyenler için API + dosya + UI'da kapalı.
  - **Hayvan Siparişi & Kabul Belgeleri** (`lab.animal_order_manage`) yalnızca **Emine** ve **SYSADMIN** için görünür/erişilebilir; diğer rollerin tüm API yanıtlarından, Excel dışa aktarımından ve Denetim İzi kayıtlarından maskelenir (`403` dosya indirme koruması).
- **Yetki Ağacı tek kaynak uyumu:** Tüm yeni yetkiler `permission_catalog.py`'ye tanımlanır ve Yetki Ağacı'ndan dinamik yönetilir.

### Kapsam Dışı (Non-Goals)
- **Teklif bazlı ortak Sponsor Sözleşmesi:** Mevcut numune bazlı sözleşme yapısı bu turda değiştirilmez.
- **In Vitro ve Non-GLP özel laboratuvar adımları:** In Vitro / Non-GLP çalışmalarda Etik Kurul ve Hayvan Siparişi otomatik `Uygulanmaz` olarak atlanır; özel akışları sonraki fazda tasarlanır.
- **24 saatlik otomatik bildirim / e-posta eskalasyonu:** Sonraki fazda `users.manager_id` üzerine kurulacak.
- **Draft Study Plan iç adım tablolarının maskelenmesi:** Şimdilik yalnızca Bölüm 4 özet `Experiment Start / Completion Date` satırları ay bazlı (`AA.YYYY`) olur; iç adım tablosu mevcut hâliyle kalır.
- **Canlı DB/sunucu müdahalesi veya `main`'e push/merge:** Yerel geliştirme + `8796` izole önizleme + test doğrulaması yapılır.

### Anti-Goals (Asla Olmaması Gerekenler)
- Ay bazlı `02.2027` tarihinin yanlışlıkla `2027-02-01` olarak `SampleRecord.planned_start` veya `Study.acclimatization_start_date` alanına yazılıp planlama motorunu veya `ONGOING` statüsünü tetiklemesi.
- Satış kullanıcısının Adım 05'i düzenlenebilir/açılır zincir adımı olarak görmesi veya Hayvan Siparişi verilerine/belgelerine erişmesi.
- ÇY'nin kendi `DRAFT` takvimini Emine onayı olmadan `APPROVED` yapabilmesi (SYSADMIN hariç).
- Rev.02 yeni kayıtlarında fatura + "Ödeme Tamamlandı" olmadan Koray'ın Taslak Raporu "Gönderildi" olarak işaretleyebilmesi veya eski `/workflow/9`, `/workflow/11`, `PUT /samples/{id}` uçlarından kilitlerin atlanabilmesi.
- SD + TBY + QA onaylarının Koray'ın "Final Rapor Gönderildi" aksiyonunu atlayarak Rev.02 kaydını erken `COMPLETED` yapması.
- `Study.status` nedeniyle müşteri/ödeme bekleyen çalışmaların laboratuvar oda/cihaz kapasitesini haksız yere bloke etmesi.
- Canlı açılışta mevcut kullanıcı hesaplarının parolalarına, rollerine veya özel yetki istisnalarına dokunulması.

---

## 3. Değerlendirilen Yaklaşımlar ve Seçim

| Yaklaşım | Özet | Ödünleşim | Karar |
|---|---|---|---|
| **A — Tek Uzun Çekmece** | `01–10` üstte, `11–16` altta tek uzun liste; role göre kartlar gizlenir. | Edirne ekibi her açışta 9–10 satış adımını aşağı kaydırır. | Elendi |
| **B — Çekmecede 2 Sekme (`Satış & Sevkiyat` \| `Laboratuvar & Raporlama`)** | Rolüne göre varsayılan sekme açılır (Satış → Sekme 1, Edirne → Sekme 2); üstte ortak salt okunur `Tahmini Analiz Dönemi` şeridi ve sekme başlarında bekleyen aksiyon rozeti bulunur. | Çift şapkalı Koray/Emine bazı adımlarda 1 tıkla sekme değiştirir (rozetle görünür). | **Seçildi (Kullanıcı Onaylı)** |
| **C — Lab Adımlarını `/studies`'e Taşıma** | Numune Takip yalnız `01–10`; Lab akışı `/studies` ekranında. | Etik Kurul, Hayvan Siparişi ve TRM Kabul henüz `Study` oluşmadan başlar; akış iki ekrana parçalanır. | Elendi |

---

## 4. Çekmece Mimarisi (Yaklaşım B) ve Kapsam Sınırları

### 4.1 Üst Ortak Şerit (Her İki Sekmede Sabit)
- Çalışma / Talep kodu (`TLP2026-xxx` / `GLP2026-xxx`), durum rozeti, teklif şeridi (`Quote`), alt test seçici.
- **Tahmini Analiz Dönemi Bilgi Şeridi (Salt Okunur):**
  - Ana numune kaydında: Tüm testlerin kapsayıcı dönemi (`min(başlangıç) – max(bitiş)`, ör. `02.2027 – 05.2027`) + onay durumu (`Onaylandı · Emine`, `Lab Müdürü Onayı Bekleniyor`, `ÇY Dönem Girişi Bekleniyor` veya `Henüz belirlenmedi`).
  - Alt test kaydında: O testin kendi onaylı ay aralığı (ör. `02.2027 – 03.2027`).
  - **Satış ve Satış Destek** rolleri bu bilgiyi **yalnız bu üst şeritten salt okunur görür**; Adım 05 akordeon zincirinde kendilerine gösterilmez.

### 4.2 Sekme Geçiş ve Varsayılan Sekme Kuralı
- **Sekme 1: `Satış & Sevkiyat`** (Ana numune kaydı üzerinden `01–10`; alt test kaydı açıkken ana numunenin salt okunur/yönlendirmeli özeti + ana numune satış sekmesine 1 tık geçiş).
- **Sekme 2: `Laboratuvar & Raporlama`** (`11–16` sıralı laboratuvar ve raporlama zinciri; tek testli numunede doğrudan bu kayıtta, çok testli numunede her alt test kaydında ayrı yürür. Çok testli ana talep satırında 2. sekmeye geçildiğinde tüm alt testlerin adım özet kartları ve her alt testin 2. sekmesine doğrudan geçiş butonları gösterilir).
- **Bekleyen Aksiyon Rozeti:** Her sekme başlığında kullanıcının şu an işlem yapabileceği açık adımların sayısı gösterilir (`● N`).
- **Varsayılan Sekme Seçimi:**
  - `SALES`, `SALES_MANAGER`, `SALES_SUPPORT` → her zaman **Sekme 1**.
  - Alt test kaydı (`parent_sample_id != null`) açıldıysa → tüm Edirne/Lab/SYSADMIN rollerinde **Sekme 2**.
  - Ana numune kaydında Edirne rolleri (`GLP_LAB_MANAGER`, `TRM_KABUL`, `STUDY_DIRECTOR`, `QA`, `PLANNING_COORDINATOR`, `TFM`, `TECHNICIAN`, `EXTRACTION_TECHNICIAN`, `VET`): kullanıcının yalnızca Sekme 1'de aktif bekleyen görevi varsa (örn. Adım 03 TBY onayı, Adım 05 Emine/ÇY dönemi, Adım 08 Koray/TBY sevkiyat onayı) **Sekme 1**, aksi hâlde **Sekme 2**.
  - `SYSADMIN` / `ADMIN` / `EXECUTIVE` → ana numunede Sekme 1, alt testte Sekme 2; her iki sekmeye tam erişim.

### 4.3 Ana Numune vs Alt Test Sınırı
| Adım / Grup | Çalışma Düzeyi |
|---|---|
| `01` Teklif & Onay, `02` TIIS/CoA/SDS, `03` TBY İnceleme, `04` Ön Ödeme & İstanbul Geliş, `05` Test Bazlı Ay Dönemi & ÇY Atama *(kapsayıcı aralık FM.060'a akar)*, `06` FM.060 Sözleşme, `07` İmzalı Sözleşme, `08` Çift Sevkiyat Onayı, `09` Kargo İç/Dış Görsel & Edirne Teslim, `10` Fatura & Tam Ödeme Tamamlandı *(Adım 04 sonrası her an açık; tüm bağlı alt testlerin Taslak Raporunu açar)* | **Ana Numune Kaydı (`root SampleRecord`)** |
| `11` TRM Teknik Kabul, `12` Çalışma Adı & Etik Kurul Onayı, `13` Hayvan Siparişi & 3+1 Kabul Belgesi *(yalnız Emine + SYSADMIN)*, `14` Gerçek Çalışma Planlama (`ÇY → Emine`) & Resmî Study Plan İmzaları (`ÇY + QA`), `15` Taslak Rapor Gönderimi & Müşteri Onayı (Koray), `16` Final Rapor Onayları (`SD + TBY + QA`) & Final Gönderim (Koray) | **Bağımsız Çalışma / Alt Test Kaydı** (tek testli numunede `root` kaydın kendisi, çok testli numunede her `child SampleRecord` için ayrı ayrı) |

---

## 5. Rev.02 Sınırı ve Mevcut Kayıt Koruması (Kullanıcı Kararı #1)

- Yeni oluşturulan tüm numune kayıtları (`POST /api/v1/samples` ve `POST /api/v1/quotes/{id}/samples`) açılışta otomatik olarak `rev01.step_schema = "rev02"` ve `workflow["lab_rev02"] = {"version": 2, "enforced": True, "revision": 0}` bayrağıyla başlatılır.
- **Mevcut / eski canlı kayıtlar (`enforced != True`, yani yayından önce açılmış tüm `EXPECTED`/`PLANNED`/`ONGOING`/`COMPLETED` kayıtlar):**
  - Hiçbir yeni zorunlu kilit (çift kargo fotoğrafı, Etik Kurul taraması, Hayvan 3+1 belgesi, Emine plan onayı, yeni "Ödeme Tamamlandı" tıkı, Koray final gönderim kilidi) eski kaydı **bloke etmez**.
  - Eski kayıtlar yeni 2 sekmeli çekmecede temiz görünür; kullanıcı isterse yeni belgeleri (ör. Etik Kurul, Hayvan Belgeleri, Müşteri Taslak Onayı) isteğe bağlı ekleyebilir.
  - Eski tamamlanmış (`COMPLETED` veya legacy 3-imzalı Adım 11) kayıtlar `COMPLETED` kalır.

---

## 6. Detaylı Adım Spesifikasyonu ve Kilit Kuralları

### 6.1 Sekme 1 — `Satış & Sevkiyat` (`01–10`)

#### Adım 05 — Test Bazlı Ay Dönemi (`AA.YYYY`) & ÇY Ataması (Kullanıcı Kararı #2)
- **Görünürlük:** `SALES`, `SALES_MANAGER`, `SALES_SUPPORT` için akordeon adım listesinde **gizlenir** (`visible_in_stepper = false`); yalnızca üstteki salt okunur `Tahmini Analiz Dönemi` şeridi görünür.
- **Veri yapısı (`steps["05"]["test_periods"]`):**
  - Tek testli numunede `[root.id]` için 1 satır, çok testli numunede her aktif alt test `child.id` için 1 satır tutulur.
  - Her satır: `{ sample_id, test_label, assigned_sd_id, assigned_sd_name, tentative_start_month ("YYYY-MM"), tentative_end_month ("YYYY-MM"), status ("AWAITING_SD_ASSIGNMENT" | "AWAITING_SD_DATES" | "PENDING_APPROVAL" | "RETURNED" | "APPROVED"), sd_submitted, lab_manager_review, history }`.
- **3 Alt Aşama (Adım 04 tamamlandıktan sonra açılır):**
  1. **05A — Çalışma Yöneticisi (ÇY) Ataması (`Emine / GLP_LAB_MANAGER` veya `SYSADMIN`):** Her test satırı için aktif bir `STUDY_DIRECTOR` seçer (aynı zamanda o `SampleRecord.study_director_name` alanını günceller).
  2. **05B — Ay Bazlı Tahmini Dönem Girişi (`İlgili Testin Atanmış ÇY'si` veya `SYSADMIN`):** Yalnızca kendi atandığı test satırı için `AA.YYYY` başlangıç ve bitiş ayı girer (`end_month >= start_month`, biçim `^\d{4}-(0[1-9]|1[0-2])$`). Kaydettiğinde satır `PENDING_APPROVAL` olur.
  3. **05C — Lab Müdürü Kontrol & Onayı (`Emine / GLP_LAB_MANAGER` veya `SYSADMIN`):** Emine her satırı kontrol edip **`Onayla`** (`APPROVED`) veya gerekçeyle **`Düzeltmeye İade Et`** (`RETURNED`, ≥ 3 karakter gerekçe) yapar.
- **Kapsayıcı Dönem & Tamamlanma:**
  - Numunedeki **tüm** aktif test satırları `APPROVED` olduğunda:
    - `s05["tentative_start_month"] = min(satır.tentative_start_month)` (ör. `2027-02` → `02.2027`)
    - `s05["tentative_end_month"] = max(satır.tentative_end_month)` (ör. `2027-05` → `05.2027`)
    - `s05["done"] = True` olur ve Adım 06 (`FM.060`) açılır.
  - **Sonradan test eklenir/çıkarılırsa (`sample.manage_tests`):** Adım 06 henüz kilitlenmediyse `test_periods` dinamik güncellenir ve yeni eklenen test onaylanana kadar Adım 05 tekrar açık hâle gelir.
- **İzolasyon ve Belge Aktarımı (Kullanıcı Kararı #2 & #4):**
  - Adım 05 **ASLA** `sample.planned_start`, `sample.planned_end`, `sample.experiment_start_date`, `sample.experiment_end_date` veya `sample.stored_status` alanlarına dokunmaz.
  - **FM.060 Sponsor Sözleşmesi (`fm060_sponsor_agreement.py`):** Ana numunenin onaylı kapsayıcı dönemi (`min → max`, ör. `02.2027` / `05.2027`) otomatik `tentative_start` ve `tentative_end` hücrelerine yazılır.
  - **Draft Study Plan (`.docx`) (`study_plan_docx.py`, `acute_docx.py`, `sensitization_docx.py`):** Yalnızca Bölüm 4 özet tablosundaki **`Experiment Start Date`** ve **`Experiment Completion Date`** satırları, **o spesifik çalışmanın kendi onaylı ay aralığını** (`02.2027` / `03.2027` veya `02.2027` / `05.2027`) yazar; iç adım tablosu mevcut hâliyle kalır. Onaylı ay aralığı olmayan eski/mevcut çalışmalarda mevcut `DD.MM.YYYY` davranışı %100 korunur.
  - **Draft Report, Final Report, Operasyonel Takvim ve Excel Study Schedule:** Ay bazlı alanı **asla** okumaz; daima gerçek `DD.MM.YYYY` tarihlerini kullanır.

#### Adım 08 — Çift Sevkiyat Onayı
- Mevcut kural aynen devam: **Koray (`TRM_KABUL`)** + **TBY (`PLANNING_COORDINATOR`)** farklı `actor_id` ile ayrı ayrı onaylar.

#### Adım 09 — Kargo İç & Dış Fotoğrafları + Edirne Fiziksel Teslim
- 2 ayrı zorunlu fotoğraf alanı:
  - `shipment_photo_inside`: **Kargo İç Görsel**
  - `shipment_photo_outside`: **Kargo Dış Görsel**
- Rev.02 kayıtlarında kargo adımı (`s09["done"] = True`) ancak **her iki görsel de yüklendiğinde** tamamlanır (eski kayıtlardaki tek `shipment_photo` okuma/önizleme uyumluluğu korunur).
- **Edirne Teslimi (Otomatik Tarih) & Adım 11 Ayrımı (Kullanıcı Onaylı — Seçenek 1):** Koray Adım 09'da **`Edirne'de Teslim Aldım`** butonuna bastığında tarih giriş kutusu gösterilmez; sistem tesisin bugünkü tarihini (`facility_today()`) otomatik çeker, `sample.lab_arrival_date` olarak kaydeder ve `sample.sample_status = "Edirne'de teslim alındı"` yapar (otomatik `"Kabul edildi"` **yapılmaz**). Bunun üzerine Laboratuvar sekmesinde **Adım 11 (`TRM Teknik Kabul`)** açılır; TIIS/CoA'dan otomatik dolmuş Lot/SKT/Saklama/Çözücü alanları hazır görünür, Koray kontrol edip **Test Madde Kodunu (`TI-2026-xxx`)** girer ve **`TRM Kabulünü Onayla`** dediğinde `sample_status = "Kabul edildi"` olur ve Adım 12 açılır.

#### Adım 10 — Fatura Yükleme & "Ödeme Tamamlandı" (Kullanıcı Kararı #3)
- **Zamanlama:** Rev.02'de Adım 10 **Adım 04 tamamlandıktan sonra her an** erişilebilir olur (Adım 09 kargo beklenmez; müşteri peşin ödediyse fatura hemen yüklenebilir).
- **Kısmi vs Tam Ödeme:**
  - Satış/Satış Destek faturayı yükleyip ödeme durumunu (ör. `"Kısmi Ödeme"`) kaydedebilir (`payment_completed = False`, Taslak Rapor hâlâ kilitli).
  - **`Ödeme Tamamlandı`** butonuna basmak için **fatura dosyası (`invoice_file`) yüklenmiş olması zorunludur** (`HTTP 422`).
  - Onaylandığında `s10["payment_completed"] = True`, `s10["done"] = True`, `s10["payment_completed_stamp"] = _stamp(user)`, `sample.payment_status = "Ödeme Yapıldı"` işlenir ve bağlı **tüm alt testlerin** Adım 15 (Koray — Taslak Rapor Gönderimi) kilidi açılır.

---

### 6.2 Sekme 2 — `Laboratuvar & Raporlama` (`11–16`)

#### Adım 11 — TRM Teknik Kabul (Koray)
- **Yetkili:** `TRM_KABUL` (`sample.trm_edit`) + `SYSADMIN`.
- **Ön Koşul (Rev.02):** Ana numunede Adım 09 Edirne fiziksel teslim tarihi (`lab_arrival_date`) girilmiş olmalı.
- **Tamamlanma Kriteri:** Koray teknik kabul alanlarını (en azından `test_item_code` + `sample_status = "Kabul edildi"`, ayrıca lot/SKT/saklama/polar-apolar çözücüler) kaydeder (`lab_rev02.trm_accepted = True`).
- *(Hayvan/sarf alanları Adım 11 formundan çıkarılır; yalnız Emine'nin Adım 13 kartında yönetilir.)*

#### Adım 12 — Çalışma Adı & Islak İmzalı Etik Kurul Onay Belgesi (ÇY)
- **Yetkili:** Atanmış `STUDY_DIRECTOR` (`lab.ethics_approval`) + `SYSADMIN`.
- **Uygulanmaz Kuralı (Mühendislik Kararı — Tek Kaynak `uses_animals`):** `glp_type == "NON-GLP"` veya `protocol_registry.resolve_protocol(code).uses_animals == False` ise (örn. `ISO_10993_5_CYTO`, `PHYS_CHEM_MONO`) adım otomatik `not_applicable = True` (`Uygulanmaz — Hayvan Kullanılmayan Çalışma`) olarak atlanır (`ISO_10993_4_HEMO` mevcut `templates.py`'deki `uses_animals=True` ve `PROTOCOL_NOT_READY` tanımını korur).
- **Ön Koşul (In Vivo GLP, Rev.02):** Adım 11 tamamlanmış olmalı.
- **Alanlar:**
  1. `study_title` (**Çalışma Adı**, zorunlu, ≥ 5 karakter)
  2. `committee_ref` (**Etik Kurul Karar No / Tarihi**, opsiyonel)
  3. `ethics_approval_doc` (**Islak İmzalı Etik Kurul Onay Belgesi**, zorunlu tarama/fotoğraf: `PDF, PNG, JPG, JPEG, WEBP`)
- **Tamamlanma:** `Etik Kurul Onayını Tamamla` → `ethics.done = True`, `study_title` bağlı `Study.title` alanına yansıtılır, Adım 13 ve Adım 14 açılır.

#### Adım 13 — Hayvan Siparişi & 3 (+1) Kabul Belgesi *(Yalnızca Emine + SYSADMIN)*
- **Görünürlük & Maskeleme (Mühendislik Kararı — Tam Kapsam):**
  - Yetki: `lab.animal_order_manage` (varsayılan **yalnız `GLP_LAB_MANAGER` ve `SYSADMIN`**).
  - `permission_redaction.py` içine `"animal_order"` redaction grubu eklenir: bu yetkiye sahip olmayan tüm kullanıcılar için:
    - Çekmecede Adım 13 kartı render edilmez,
    - `GET /lab-ops`, `GET /samples`, `GET /samples/{id}` yanıtlarından `lab_rev02.animal`, legacy `workflow["3"]`, `animal_consumable_status`, `animal_procurement_date` alanları temizlenir,
    - Excel dışa aktarımda hayvan sütunları maskelenir,
    - Denetim İzi (`AuditLog`) sorgularında Adım 13 olayları gizlenir,
    - Doğrudan dosya indirme uçları `HTTP 403` döner.
- **Uygulanmaz Kuralı:** Adım 12 ile aynı (`NON-GLP` veya `uses_animals == False`).
- **Ön Koşul (In Vivo GLP, Rev.02):** Adım 12 (`Etik Kurul Onayı`) tamamlanmış olmalı.
- **13A — Sipariş:** `order_date` (≤ bugün), `estimated_delivery_days` (varsayılan 15), opsiyonel not → **`Hayvan Siparişi Verildi`**.
- **13B — Hayvan Kabulü & 3 (+1) Belge:**
  - `received_date` (`order_date <= received_date <= bugün`)
  - 3 ayrı zorunlu belge:
    1. `animal_delivery_doc` — **Hayvan Teslim Belgesi**
    2. `animal_suitability_doc` — **Hayvan Uygunluk Belgesi**
    3. `animal_disinfection_doc` — **Dezenfeksiyon Belgesi**
  - 2 seçenekli zorunlu durum seçimi:
    - `Hayvanlarda sorun yok` (`issue_status = "NO_ISSUE"`) → 3 belge ile kabul tamamlanabilir.
    - `Hayvanlarda sorun var` (`issue_status = "HAS_ISSUE"`) → altına **4. zorunlu belge kutusu** açılır:
      4. `animal_issue_report_doc` — **Sorun / Hasar Tutanağı** (+ opsiyonel `issue_note`). 4. belge yüklenmeden kabul tamamlanamaz (`HTTP 422`).
- *(Planlama kilit ilişkisi — Mühendislik Kararı: Hayvan siparişi yoldayken takvim planlanabilmesi için Adım 14 gerçek planlama Adım 12 + çalışma kodu ile açılır; Emine Adım 14 onay kartında hayvan sipariş/kabul özet rozetini kendi görerek tarih onayını verir.)*

#### Adım 14 — Gerçek Çalışma Planlama (`ÇY → Emine`) & Resmî Study Plan İmzaları (`ÇY + QA`)
- **Ön Koşul (Rev.02):** Resmî GLP çalışma kodu atanmış (`!study_code_pending`), Adım 11 tamamlanmış ve (In Vivo GLP ise) Adım 12 tamamlanmış olmalı. `protocol_registry.py`'deki `NOT_READY`/`DRAFT_TEST_MODE` korumaları aynen korunur.
- **14A — Operasyonel Takvim Planlama (`ÇY → Emine`):**
  - `POST /api/v1/planning/schedule-study` ve `POST /api/v1/samples/{id}/plan`:
    - `STUDY_DIRECTOR` (`planning.prepare_schedule`) **yalnız kendi atandığı çalışma için** gerçek tam `experiment_start_date` girip `DRAFT` takvim oluşturur (başkasının çalışmasını planlayamaz ve `study_director_id` değiştiremez; `auto_approve` kapalı). `PLAN_PREPARER`, `GLP_LAB_MANAGER` ve `SYSADMIN` taslak hazırlama yetkisini korur.
  - `POST /api/v1/planning/studies/{study_id}/approve`:
    - **`planning.lab_manager_approve`** (`GLP_LAB_MANAGER`, `SYSADMIN`, `ADMIN`) gerektirir; **`STUDY_DIRECTOR` tek başına `APPROVED` yapamaz (`403`)**.
    - Emine hem `/planning` ekranından hem çekmece Adım 14'ten **`Çalışma Planını Onayla (APPROVED)`** veya gerekçeyle **`Tarih Revizyonu İste`** (`POST /api/v1/planning/studies/{study_id}/request-revision`, ≥ 3 karakter gerekçe) tıklayabilir.
  - *(Mühendislik Kararı: Yürütme sırasındaki biyolojik sapma revizyonu `POST /planning/studies/{id}/approve-revision` bilimsel sorumluluk olduğu için `STUDY_DIRECTOR` (+ `SYSADMIN`/`ADMIN`) yetkisinde kalır.)*
- **14B — Resmî Study Plan Belge İmzaları (`ÇY + QA`):**
  - Mevcut GLP kuralı korunur: Yalnız `CY` ve `KG/QA` imzalar (Emine imzacı değil). `Study Plan İndir (.docx)` butonu burada kalır.

#### Adım 15 — Taslak Rapor Gönderimi & Müşteri Onayı (Koray)
- **Sert Ödeme Kilidi (Rev.02):** Ana numunede **Adım 10 `payment_completed == True`** (fatura yüklü + Satış "Ödeme Tamamlandı") olmadan Adım 15 kilitlidir (`HTTP 409`). Ayrıca bağlı operasyonel planın onaylanmış (`APPROVED` / `IN_PROGRESS` / `COMPLETED`) olması gerekir.
- **Mühendislik Kararı (Online Ham Veri Kuralı & `RawDraftApproval` Senkronizasyonu):** `AGENTS.md` gereği ölçümlerin ayrıca çevrimiçi girilmesi şart koşulmadığından Adım 15A/15B çevrimiçi ham veri doğrulamasına kilitlenmez. Adım 15B her zaman `lab_rev02.draft_customer_approval` ve `sample.workflow["_customer_approval"]` kaydını yazar; bağlı `Study` üzerinde `internal_verification_ready == True` ise yetkili iç servis çağrısıyla `RawDraftApproval` tablosu da otomatik senkronize edilir.
- **15A — Taslak Rapor Gönderildi (`report.koray_draft_dispatch`, varsayılan `TRM_KABUL`, `TRM_ACCEPTANCE`, `SYSADMIN`):**
  - Koray `sent_date` (≤ bugün) seçip **`Taslak Rapor Gönderildi`** tıklar → `sample.draft_report_date` ve `report_status.draft_delivered` güncellenir.
- **15B — Müşteri Taslak Rapor Onayı + Beyan (`report.koray_draft_customer_approval`, varsayılan `TRM_KABUL`, `TRM_ACCEPTANCE`, `SYSADMIN`):**
  - Ön koşul: 15A tamamlanmış olmalı.
  - Zorunlu dosya: **`draft_customer_approval_doc`** (onay maili ekran görüntüsü / PDF; dosya olmadan `HTTP 422`), opsiyonel onaylayan adı & not → **`Taslak Rapor Onaylandı`**.

#### Adım 16 — Final Rapor Onayları (`SD + TBY + QA`) & Final Rapor Gönderimi (Koray)
- **Ön Koşul (Rev.02):** Adım 15B (`Taslak Rapor Onaylandı`) tamamlanmış olmalı (`HTTP 409`).
- **16A — 3'lü İç Yayın Onayı:**
  - **ÇY (`CY`):** `glp.sd_sign` (yalnız o çalışmaya atanmış ÇY).
  - **TBY (`TBY`):** `report.tby_final_sign` (`PLANNING_COORDINATOR`, `TFM`, `SYSADMIN`).
  - **QA (`KG`):** `glp.qa_sign` (`QA`, ÇY ile farklı `actor_id` zorunlu).
  - 3 onay tamamlanınca durum **`Final Rapor Gönderime Hazır (Koray Bekleniyor)`** olur — kayıt **henüz `COMPLETED` olmaz!**
- **16B — Final Rapor Gönderildi (`report.koray_final_dispatch`, varsayılan `TRM_KABUL`, `TRM_ACCEPTANCE`, `SYSADMIN`):**
  - Ön koşul: 16A'da 3 onayın tamamı imzalanmış olmalı (`HTTP 409`).
  - Koray `sent_date` (≤ bugün) seçip **`Final Rapor Gönderildi`** tıklar → `sample.final_report_date = sent_date`, `sample.stored_status = "COMPLETED"`, bağlı `Study` varsa `Study.status = StudyStatus.COMPLETED`, `AuditLog` (`LAB_OPS_FINAL_REPORT_SENT`) kaydedilir ve çalışma **`Biten`** olarak kapanır.
- **Durum Yaşam Döngüsü (`Rapor Aşamasında` → `Biten`, Kullanıcı Onaylı) & Bypass Kilidi:**
  - Laboratuvar deney/ham veri aşamasını kapatan `POST /api/v1/studies/{study_id}/complete`, Rev.02 çalışmalarında `Study.status = StudyStatus.REPORTING` (**`Rapor Aşamasında`**) statüsüne geçirir (oda/cihaz/personel kapasitesi `scheduling_engine.py`'de serbest kalır; `quote_service.py` geri çekmeyi engeller; Numune Takip'te `Devam Eden · Rapor Aşamasında` görünür).
  - Hem `Study.status` hem `SampleRecord.stored_status` yalnızca Koray **Adım 16B ("Final Rapor Gönderildi")** butonuna bastığında **`COMPLETED` (`Biten`)** olur. (Eski/legacy non-Rev.02 çalışmalarda `complete_study` geriye dönük `COMPLETED` davranışını korur.)
  - Rev.02 yeni kayıtlarında eski `/samples/{id}/workflow/3`, `/workflow/9`, `/workflow/11` ve `PUT /samples/{id}` (korumalı `payment_status` / `draft_report_entry_type="actual"` / `animal_*`) yolları aynı Rev.02 kapılarını zorunlu tutar (atlatmaya izin vermez).

### 6.3 Sonradan Tekrar Değerlendirilecek Açık Konu (Kullanıcı Hatırlatma Notu)
- **Koray Taslak Rapor Onayı (`Adım 15`) ↔ Dijital Ham Veri Doğrulaması (`RawDraftApproval`) ilişkisi:** Şimdilik dijital ham veri girişi şart koşulmadan Koray tüm çalışmalarda Adım 15A/15B'yi yürütebilecek ve dijital ham veri hazırsa arka planda otomatik eşlenecek. Kullanıcı bu kuralı ileride detaylı düşünüp yeniden ele almak istediğini belirtti — teslimde ve `PROJECT_CONTEXT.md`'de mutlaka hatırlatılacak.

---

## 7. Yetki Kataloğu & Canlı DB Geçişi (`permission_catalog.py`)

Yeni ve güncellenen yetkiler:
- **Güncellenen mevcut yetkiler** *(tek seferlik idempotent `apply_lab_rev02_role_update` ile mevcut `role_permissions` satırlarına da işlenir; özel admin/kullanıcı istisnaları ezilmez)*:
  - `visibility.financials` → `TRM_KABUL`, `TRM_ACCEPTANCE` eklenir (`GLP_LAB_MANAGER` zaten var; `STUDY_DIRECTOR`, `QA`, `TECHNICIAN`, `EXTRACTION_TECHNICIAN` kapalı kalır).
  - `planning.prepare_schedule` → `STUDY_DIRECTOR` eklenir.
- **Yeni yetkiler (9 adet):**
  - `workflow.step_05_assign_sd` (`SYSADMIN`, `ADMIN`, `GLP_LAB_MANAGER`)
  - `workflow.step_05_sd_dates` (`SYSADMIN`, `ADMIN`, `STUDY_DIRECTOR`)
  - `lab.ethics_approval` (`SYSADMIN`, `ADMIN`, `STUDY_DIRECTOR`)
  - `lab.animal_order_manage` (`SYSADMIN`, `GLP_LAB_MANAGER` — yalnız Emine + SYSADMIN)
  - `planning.lab_manager_approve` (`SYSADMIN`, `ADMIN`, `GLP_LAB_MANAGER`)
  - `report.koray_draft_dispatch` (`SYSADMIN`, `ADMIN`, `TRM_KABUL`, `TRM_ACCEPTANCE`)
  - `report.koray_draft_customer_approval` (`SYSADMIN`, `ADMIN`, `TRM_KABUL`, `TRM_ACCEPTANCE`)
  - `report.tby_final_sign` (`SYSADMIN`, `ADMIN`, `PLANNING_COORDINATOR`, `TFM`)
  - `report.koray_final_dispatch` (`SYSADMIN`, `ADMIN`, `TRM_KABUL`, `TRM_ACCEPTANCE`)

---

## 8. Veri Depolama, API ve Yapıcıya Bırakılan Ayrıntılar

- **Sıfır yıkıcı DB geçişi:** Yeni tablo gerekmez. Satış/Sevkiyat Rev.02 verileri `SampleShipment.data["rev01"]` içinde, Laboratuvar Rev.02 verileri `SampleRecord.workflow["lab_rev02"]` içinde (`revision` optimistic lock ile), dosyalar `{UPLOAD_DIR}/sales_ops/` ve `{UPLOAD_DIR}/lab_ops/{sample_id}/` altında UUID adlarıyla saklanır.
- **Yeni backend modülü:** `backend/app/services/lab_ops_workflow.py` (durum makinesi, ön koşul/kilit denetimi, dosya yükleme/indirme, Türkçe audit farkı).
- **Yeni frontend bileşeni:** `frontend/src/components/LabOpsWorkflow.jsx` (Adım 11–16 kartları, belge önizleme modalı, Emine'nin Adım 13 kartı, Koray'ın Adım 15–16 gönderim/onay akışı).
- **API uçları:**
  - `POST /api/v1/samples/{id}/sales-ops/step/05` (`assign_sd` / `submit_months` / `approve` / `return`)
  - `POST /api/v1/samples/{id}/sales-ops/step/09/files` (`shipment_photo_inside` / `shipment_photo_outside`)
  - `POST /api/v1/samples/{id}/sales-ops/step/10` (`payment_completed: true`, fatura zorunlu)
  - `GET /api/v1/samples/{id}/lab-ops`, `POST /api/v1/samples/{id}/lab-ops/step/{11|12|13|15|16}`, `POST /api/v1/samples/{id}/lab-ops/step/{12|13|15}/files`, `GET /api/v1/samples/{id}/lab-ops/files/{kind}`
  - `POST /api/v1/planning/schedule-study` (SD kendi çalışması için `DRAFT`), `POST /api/v1/planning/studies/{id}/approve` (`GLP_LAB_MANAGER` onayı), `POST /api/v1/planning/studies/{id}/request-revision` (Emine tarih revizyon talebi).
- **Doğrulama:** Yeni backend birim/entegrasyon testleri, mevcut tüm regresyon testlerinin güncellenip yeşil geçmesi, frontend unit test + Vite build, bağımsız kod incelemesi ve `http://127.0.0.1:8796` üzerinde 6 rol (Satış, Emine, Koray, ÇY, TBY, QA) canlı tarayıcı E2E testi.
