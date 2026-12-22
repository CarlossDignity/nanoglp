# Tasarım Dokümanı: Edirne Laboratuvar Sağ Çekmecesi, İki Sekmeli İş Akışı ve Çok Aşamalı Onay Zinciri (Rev.02)

**Tarih:** 22.12.2026  
**Dal:** `feat/tree-authorization` (mevcut Yetki Ağacı + Yönetici Hiyerarşisi + `EXTRACTION_TECHNICIAN` üzerine)  
**Seçilen Yaklaşım:** **Yaklaşım B** — Tek Sağ Çekmece İçinde Rol-Duyarlı 2 Sekme (`[Satış & Sevkiyat]` | `[Laboratuvar & Raporlama]`)

---

## 1. Amaç ve Neden

Mevcut Numune & Çalışma Takip sağ çekmecesi (`SalesOpsWorkflow` 01–10 + altındaki eski 11–13 kartları) satış ekibinin ihtiyacını karşılarken Edirne laboratuvar ekibinin (Emine / Lab Müdürü, Koray / TRM & Rapor Gönderim, Çalışma Yöneticileri, TBY, QA) gerçek sahadaki iş akışını, belge zincirini ve onay kapılarını tam olarak ayırmıyor:

1. **Satış vs Laboratuvar görünürlük karmaşası:** Satış personeli Adım 05'i (Analiz Tarihleri) düzenlenebilir zincir adımı olarak görüyor; Edirne tarafında ise kimin ödeme bilgisini görüp göremeyeceği (`Emine + Koray` yalnız) ve hayvan siparişi/kabul belgelerinin yalnız Emine'ye özel olması henüz uygulanmamış.
2. **Ay bazlı sözleşme/taslak plan tarihi ile gerçek operasyonel takvim ayrımı:** Adım 05 şu an tam takvim tarihi (`GG.AA.YYYY`) alıp doğrudan `SampleRecord.planned_start` / `experiment_start_date` alanlarına yazıyor; bu da planlama motorunun gün hesabını ve `ONGOING` statüsünü karıştırıyor. Yeni karara göre müşteri sözleşmesi (`FM.060`) ve `Draft Study Plan (.docx)` için **ay bazlı (`AA.YYYY – AA.YYYY`)** tahmini dönem **ÇY tarafından girilip Emine tarafından onaylanacak**, gerçek gün/ay/yıl takvim ise **Çalışma Planlama** motorunda tamamen izole kalacak (Final/Taslak Raporlar tam tarih kullanacak).
3. **Eksik Edirne laboratuvar belgeleri ve onay kapıları:**
   - Kargo fotoğrafı tek slot yerine **Kargo İç Görsel** + **Kargo Dış Görsel** olmalı.
   - Edirne numune teslimi sonrası **Çalışma Adı + Islak İmzalı Etik Kurul Onay Belgesi** yükleme adımı hiç yok.
   - **Hayvan Siparişi ve Kabulü** yalnızca Emine'ye özel olmalı ve teslimde 3 ayrı zorunlu belge (**Hayvan Teslim Belgesi**, **Hayvan Uygunluk Belgesi**, **Dezenfeksiyon Belgesi**) + `Sorun yok / Sorun var` seçimi (`Sorun var` seçilirse 4. zorunlu belge **Sorun / Hasar Tutanağı**) içermeli.
   - **Gerçek Çalışma Planlama:** ÇY gerçek analiz başlangıç tarihini girip `DRAFT` takvim oluşturacak; **Emine** kontrol edip kendi onay butonuna bastığında `APPROVED` olacak (Resmî Study Plan belge imzaları ÇY + QA olarak ayrı kalacak).
   - **Ödeme → Taslak Rapor → Müşteri Onayı → Final Rapor Gönderimi:** Bazı müşterilerin taslak raporla yetinip ödeme yapmaması nedeniyle, **Satış "Ödeme Tamamlandı"** demeden **Koray** Taslak Rapor gönderemeyecek; Koray gönderince **`Taslak Rapor Gönderildi`** tıklayacak; müşteri onaylayınca Koray **`Taslak Rapor Onaylandı`** + **onay beyanı / mail görseli** yükleyecek; ardından **SD + TBY + QA** kendi ekranlarından onaylayınca Final Rapor gönderilebilir duruma düşecek ve **Koray** gönderip **`Final Rapor Gönderildi`** tıklayınca çalışma tamamlanacak.

---

## 2. Hedefler, Kapsam Dışı (Non-Goals) ve Anti-Goals

### Hedefler
- **İki sekmeli rol-duyarlı sağ çekmece:** `[Satış & Sevkiyat]` ve `[Laboratuvar & Raporlama]` sekmeleri; Satış rolleri 1. sekmede, Edirne/Lab rolleri 2. sekmede otomatik açılır; her sekmede bekleyen aksiyon sayacı rozeti bulunur.
- **Sıralı kapı koruması:** Bir önceki zorunlu adım tamamlanmadan sonraki adım hem UI'da hem backend API'de (`HTTP 409`) kilitlenir.
- **Ay bazlı dönem izolasyonu:** `AA.YYYY – AA.YYYY` (`01.2027 – 03.2027`) yalnız FM.060 Sponsor Sözleşmesi, Draft Study Plan (`.docx`) ve üst salt okunur bilgi şeridinde kullanılır; gerçek `planned_start` / `experiment_start_date` / `StudyStep` / Final Report tarihlerine **asla** yazılmaz.
- **Rol & gizlilik güvenliği (defense-in-depth):**
  - Edirne'de ödeme/fatura görünürlüğü (`visibility.financials`) yalnızca **Emine** (`GLP_LAB_MANAGER`) ve **Koray** (`TRM_KABUL`) için açık; ÇY, QA ve Teknisyenler için hem API hem dosya indirme hem UI'da kapalı.
  - **Hayvan Siparişi & Kabul Belgeleri** yalnızca **Emine** (`GLP_LAB_MANAGER`) ve `SYSADMIN` tarafından görülebilir, düzenlenebilir ve indirilebilir; diğer tüm rollerin API yanıtlarından tamamen gizlenir (`403` dosya indirme koruması).
- **Yetki Ağacı tek kaynak uyumu:** Yeni eklenen tüm adım ve görünürlük yetkileri `permission_catalog.py`'ye tanımlanır; `SYSADMIN` Yetki Ağacı'ndan kişi bazlı istisna (`ALLOW`/`DENY`) verebilir.
- **Tam denetim izi & eski kayıt uyumluluğu:** Tüm yeni eylemler ve dosya yüklemeleri `AuditLog` + Türkçe etiketlerle kaydedilir; canlı DB'deki 99+ mevcut kayıt, eski tek `shipment_photo` dosyaları ve tamamlanmış çalışmalar bozulmaz.

### Kapsam Dışı (Non-Goals)
- **Teklif bazlı ortak Sponsor Sözleşmesi:** Mevcut numune bazlı sözleşme yapısı (17.12.2026 kararı) bu turda değiştirilmez; ileride gerçek işleyişle kıyaslanıp istenirse ayrıca yapılır.
- **In Vitro ve Non-GLP özel laboratuvar akışları:** Bu turda In Vitro ve Non-GLP çalışmalarda Etik Kurul ve Hayvan Siparişi otomatik `Uygulanmaz` olarak atlanır; In Vitro/Non-GLP özel adımları sonraki fazda ele alınır.
- **24 saatlik otomatik bildirim / e-posta eskalasyonu:** Sonraki fazda `users.manager_id` üzerine kurulacak.
- **Canlı DB/sunucu müdahalesi veya `main`'e push/merge:** Yerel geliştirme + `8796` izole önizleme + test doğrulaması yapılır.

### Anti-Goals (Asla Olmaması Gerekenler)
- Ay bazlı `01.2027` tarihinin yanlışlıkla `2027-01-01` olarak `SampleRecord.planned_start` veya `Study.acclimatization_start_date` alanına yazılıp planlama motorunu veya `ONGOING` statüsünü tetiklemesi.
- Satış kullanıcısının Adım 05'i düzenlenebilir/açılır zincir adımı olarak görmesi veya Hayvan Siparişi kartını görmesi.
- ÇY'nin kendi taslak takvimini Emine onayı olmadan `APPROVED` yapabilmesi (SYSADMIN istisnası hariç).
- Tam ödeme tamamlanmadan Koray'ın Taslak Raporu "Gönderildi" olarak işaretleyebilmesi.
- SD + TBY + QA onaylarının Koray'ın "Final Rapor Gönderildi" aksiyonunu atlayarak çalışmayı erken `COMPLETED` yapması.
- Canlı açılışta mevcut kullanıcı hesaplarına/rollerine/izinlerine dokunulması.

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
- Çalışma / Talep kodu (`TLP2026-xxx` / `GLP2026-xxx`), durum rozeti, teklif şeridi (`Quote`), alt test seçici (ana kayıttaysa).
- **Tahmini Analiz Dönemi Bilgi Şeridi (Salt Okunur):**
  - Onaylıysa: `Tahmini Analiz Dönemi: 01.2027 – 03.2027 · Onaylandı (Emine)`
  - ÇY girmiş, Emine onayı bekliyorsa: `Tahmini Analiz Dönemi: 01.2027 – 03.2027 · Lab Müdürü Onayı Bekleniyor`
  - Henüz girilmediyse: `Tahmini Analiz Dönemi: Henüz belirlenmedi`
  - **Satış ve Satış Destek** rolleri bu bilgiyi **yalnız buradan salt okunur görür**; Adım 05 akordeon zincirinde kendilerine gösterilmez.

### 4.2 Sekme Geçiş ve Varsayılan Sekme Kuralı
- **Sekme 1: `Satış & Sevkiyat`** (Ana numune kaydı üzerinden `01–10`; alt test kaydı açıkken ana numunenin salt-okunur/yönlendirmeli özeti + "Ana numune satış akışına git" kısayolu veya doğrudan root sample'ın Rev.01 state'i).
  - **Bekleyen Aksiyon Rozeti:** Kullanıcının şu an işlem yapabileceği açık adım varsa (`can_act === true` ve `!done`) sekme başlığında sayı rozeti gösterilir.
- **Sekme 2: `Laboratuvar & Raporlama`** (`11–16` sıralı laboratuvar ve raporlama zinciri; tek testli numunede doğrudan bu kayıtta, çok testli numunede her alt test kaydında ayrı yürür. Çok testli bir **ana talep** satırında 2. sekmeye geçildiğinde, alt testlerin her birinin mevcut adım durumunu gösteren özet liste ve 1 tıkla ilgili alt testin 2. sekmesine geçiş butonları gösterilir).
  - **Varsayılan Sekme:**
    - `SALES`, `SALES_MANAGER`, `SALES_SUPPORT` → varsayılan **Sekme 1 (`Satış & Sevkiyat`)**.
    - `GLP_LAB_MANAGER`, `TRM_KABUL`, `TRM_ACCEPTANCE`, `STUDY_DIRECTOR`, `QA`, `PLANNING_COORDINATOR`, `PLAN_PREPARER`, `TFM`, `TECHNICIAN`, `EXTRACTION_TECHNICIAN`, `VET` → varsayılan **Sekme 2 (`Laboratuvar & Raporlama`)** (ancak root kayıtta henüz Edirne teslimi olmamışsa ve kullanıcının Sekme 1'de bekleyen aktif görevi varsa — örn. Adım 03 TBY incelemesi, Adım 05 Emine/ÇY onayı, Adım 08 Koray/TBY sevkiyat onayı — kullanıcıyı doğrudan o bekleyen görevin olduğu **Sekme 1**'de açmak çok daha ergonomiktir! **Tasarım kararı:** Bekleyen aktif görevi yalnızca Sekme 1'deyse Sekme 1, aksi hâlde Edirne rolleri Sekme 2'de açılır; kullanıcı her zaman sekmeler arası serbestçe geçiş yapabilir).
    - `SYSADMIN` / `ADMIN` / `EXECUTIVE` → her iki sekmeyi ve tüm adımları görür; varsayılan Sekme 1 (alt test kaydında açıldıysa doğrudan Sekme 2).

### 4.3 Ana Numune vs Alt Test Sınırı
| Adım / Grup | Çalışma Düzeyi |
|---|---|
| `01` Teklif & Onay, `02` TIIS/CoA/SDS, `03` TBY İnceleme, `04` Ön Ödeme & İstanbul Geliş, `05` Ay Bazlı Tahmini Dönem & ÇY Atama, `06` FM.060 Sözleşme, `07` İmzalı Sözleşme, `08` Çift Sevkiyat Onayı, `09` Kargo İç/Dış Görsel & Edirne Teslim, `10` Fatura & Tam Ödeme Tamamlandı | **Ana Numune Kaydı (`root SampleRecord`)** — 1 numune için tek kez |
| `11` TRM Teknik Kabul, `12` Çalışma Adı & Etik Kurul Onayı, `13` Hayvan Siparişi & Kabul Belgeleri (Emine'ye özel), `14` Gerçek Çalışma Planlama (`ÇY → Emine`) & Study Plan İmzaları (`ÇY + QA`), `15` Taslak Rapor Gönderimi & Müşteri Onayı (Koray), `16` Final Rapor Onayları (`SD + TBY + QA`) & Final Gönderim (Koray) | **Bağımsız Çalışma / Alt Test Kaydı** (tek testli numunede `root` kaydın kendisi, çok testli numunede her `child SampleRecord` için ayrı ayrı) |

---

## 5. Detaylı Adım Spesifikasyonu ve Kilit Kuralları

### 5.1 Sekme 1 — `Satış & Sevkiyat` (`01–10`) Değişiklikleri

#### Adım 05 — Tahmini Analiz Dönemi (Ay Bazlı) & ÇY Ataması
- **Görünürlük:**
  - `SALES`, `SALES_MANAGER`, `SALES_SUPPORT` için `steps` listesindeki Adım 05 kartı arayüzde **gizlenir** (`visible_in_stepper = false`, yalnız üstteki salt okunur `Tahmini Analiz Dönemi` şeridi görünür). Backend yine de `tentative_period_summary` objesini (tarih + onay durumu) üst şerit için döner.
  - `GLP_LAB_MANAGER` (Emine), `STUDY_DIRECTOR` (ÇY), `PLANNING_COORDINATOR`, `TFM`, `SYSADMIN`, `ADMIN` Adım 05 kartını görür.
- **3 Alt Aşamalı Akış (Adım 04 tamamlandıktan sonra açılır):**
  1. **05A — Çalışma Yöneticisi (ÇY) Ataması (`Emine / GLP_LAB_MANAGER` veya `SYSADMIN`):**
     - Tek testli numunede numunenin `study_director_name` alanını seçer; çok testli numunede her alt test için ÇY seçilebilir (veya tümüne aynı ÇY uygulanabilir) ve ana numune üzerinde Adım 05'ten sorumlu ÇY (`assigned_sd_user_id` / `assigned_sd_name`) belirlenir.
  2. **05B — Ay Bazlı Tahmini Dönem Girişi (`Atanmış ÇY / STUDY_DIRECTOR` veya `SYSADMIN`):**
     - Yalnızca **Ay / Yıl (`YYYY-MM`)** seçici (arayüzde `AA.YYYY` formatında gösterilir, ör. `01.2027` – `03.2027`).
     - Doğrulama: `tentative_start_month` ve `tentative_end_month` `^\d{4}-(0[1-9]|1[0-2])$` biçiminde olmalı ve `tentative_end_month >= tentative_start_month` olmalı.
     - ÇY kaydettiğinde durum `PENDING_LAB_MANAGER_APPROVAL` olur; Adım 05 **henüz `done = True` olmaz** (Adım 06 kilitli kalır!).
  3. **05C — Lab Müdürü Kontrol & Onayı (`Emine / GLP_LAB_MANAGER` veya `SYSADMIN`):**
     - Emine ÇY'nin girdiği ay aralığını kontrol eder:
       - **`Tahmini Dönemi Onayla`** (`decision = "APPROVE"`): `s05["done"] = True`, onaylayan + tarih kaydedilir, Adım 06 (`FM.060`) açılır.
       - **`Düzeltmeye İade Et`** (`decision = "RETURN"`, en az 3 karakter gerekçe zorunlu): durum `RETURNED_TO_SD` olur, gerekçe ÇY'ye gösterilir, ÇY yeni ay aralığı girip tekrar gönderir.
- **İzolasyon Kuralı (KRİTİK):**
  - Adım 05 **ASLA** `sample.planned_start`, `sample.planned_end`, `sample.experiment_start_date`, `sample.experiment_end_date` alanlarını yazmaz ve `sample.stored_status` alanını `PLANNED`/`ONGOING` yapmaz!
  - Onaylanan `tentative_start_month` / `tentative_end_month` (format `MM.YYYY`, ör. `01.2027` / `03.2027`):
    1. **FM.060 Sponsor Sözleşmesi** (`fm060_sponsor_agreement.py`): `tentative_start` ve `tentative_end` alanlarına otomatik `01.2027` / `03.2027` olarak gider (`_fmt_date_tr` `YYYY-MM` girdisini `MM.YYYY` çevirir).
    2. **Draft Study Plan (`.docx`)** (`study_plan_docx.py`, `acute_docx.py`, `sensitization_docx.py`): Bölüm 4 (`STUDY SCHEDULE - TENTATIVE`) içindeki `Experiment Start Date` / `Experiment Completion Date` (veya Tentative Period) hücreleri, onaylı ay bazlı dönem varsa `01.2027` / `03.2027` olarak doldurulur; ay bazlı dönem yoksa (eski kayıtlar / mevcut testler) mevcut `DD.MM.YYYY` davranışı %100 korunur.
    3. **Draft Report, Final Report, Operasyonel Takvim (`StudyStep`) ve Excel Study Schedule:** Ay bazlı alanı **asla** okumaz; her zaman `Çalışma Planlama`daki gerçek tam tarihleri (`DD.MM.YYYY`) kullanır.

#### Adım 08 — Çift Sevkiyat Onayı
- Mevcut kural aynen korunur: **Koray (`TRM_KABUL`)** + **TBY (`PLANNING_COORDINATOR`)** ayrı kişiler (`actor_id` farklı) olarak onaylar.

#### Adım 09 — Kargo İç & Dış Fotoğrafları + Edirne Fiziksel Teslim
- Mevcut tek `shipment_photo` alanı **2 ayrı zorunlu yükleme slotuna** ayrılır:
  - `shipment_photo_inside`: **Kargo İç Görsel**
  - `shipment_photo_outside`: **Kargo Dış Görsel**
- Satış Destek (`workflow.step_09_cargo`) her iki görseli ayrı ayrı yükler. Kargo alt-adımı **ancak her iki fotoğraf da yüklendiğinde** tamamlanır (`s09["done"] = True`); tek fotoğraf yüklüyken kargo adımı açık kalır ve eksik fotoğraf uyarısı gösterilir.
- **Geriye dönük uyumluluk:** Eski kayıtlarda tek `shipment_photo` varsa okunmaya/önizlenmeye devam eder ve eski tamamlanmış Adım 09'lar bozulmaz.
- Ardından **Koray (`TRM_KABUL`)** Edirne fiziksel teslim tarihini (`edirne_receipt_date` → `sample.lab_arrival_date`) girer; bu tarih girildiğinde Laboratuvar zincirinin ilk adımı (Adım 11) açılır.

#### Adım 10 — Fatura Yükleme & "Ödeme Tamamlandı" Kilidi
- Mevcut serbest yükleme kuralı korunur (analiz bitişinden önce fatura yüklenebilir, bitişe ≤ 7 gün kala hatırlatma gösterilir).
- Satış / Satış Destek (`workflow.step_10`, `visibility.financials` açık olmalı) fatura dosyasını yükler, ödeme bilgilerini günceller ve açıkça **`Ödeme Tamamlandı`** butonuna tıklar (`s10["payment_completed"] = True`, `s10["payment_completed_stamp"] = _stamp(user)`, `sample.payment_status = "Ödeme Yapıldı"`).
- Bu onay **Adım 15 (Koray — Taslak Rapor Gönderimi)** için **zorunlu sunucu kapısıdır** (`HTTP 409` ile engellenir).

---

### 5.2 Sekme 2 — `Laboratuvar & Raporlama` (`11–16`) Sıralı İş Akışı

Tüm yeni kayıtlar için veriler `SampleRecord.workflow["lab_rev02"]` altında versiyonlu olarak saklanır; dosyalar `{UPLOAD_DIR}/lab_ops/{sample_id}/{uuid}.{ext}` altında `validate_and_sanitize_upload` ile güvenli biçimde saklanır.

> **Ön Koşul Zinciri Özeti (Yeni Kayıtlar):**  
> `Adım 09 Edirne Teslimi` → **`11` TRM Teknik Kabul** → **`12` Çalışma Adı & Etik Kurul Onayı** *(In Vitro / Non-GLP: Uygulanmaz)* → **`13` Hayvan Siparişi & 3+1 Kabul Belgesi** *(Yalnız Emine; In Vitro / Non-GLP: Uygulanmaz)* + **`14` Gerçek Çalışma Planlama (`ÇY → Emine`) & Study Plan İmzaları (`ÇY + QA`)** → (`Adım 10 Ödeme Tamamlandı` + `14` Onaylı) → **`15` Taslak Rapor Gönderimi & Müşteri Onayı (Koray)** → **`16` Final Rapor Onayları (`SD + TBY + QA`) & Final Gönderim (Koray) → `COMPLETED`**

#### Adım 11 — TRM Teknik Kabul, Ekstraksiyon Çözücüleri ve Test Madde Kodu (Koray)
- **Yetkili:** `TRM_KABUL` (`sample.trm_edit`) + `SYSADMIN`.
- **Ön Koşul:** Ana numunede Adım 09 Edirne fiziksel teslimi (`lab_arrival_date`) yapılmış olmalı (eski kayıtlarda geriye dönük uyumlu).
- **Tamamlanma Kriteri:** `sample_status == "Kabul edildi"` (mevcut Bölüm B alanları: test madde kodu, lot, üretim/SKT, saklama koşulu, polar/apolar çözücüler).
- *(Not: Hayvan/sarf durumu alanı artık Adım 13 Emine panelinde yönetileceğinden, Adım 11'den hayvan siparişi kalabalığı temizlenir; eski kayıtlardaki `animal_consumable_status` verisi DB'de korunur.)*

#### Adım 12 — Çalışma Adı & Islak İmzalı Etik Kurul Onay Belgesi (ÇY)
- **Yetkili:** Atanmış `STUDY_DIRECTOR` (`lab.ethics_approval`) + `SYSADMIN`.
- **In Vitro / Non-GLP Atlaması:** Çalışma `glp_type == "NON-GLP"` ise VEYA protokol In Vitro / hayvansız ise (`ISO_10993_5_CYTO`, `ISO_10993_4_HEMO`, `PHYS_CHEM_MONO` veya şablonda `animal_count == 0` ve `species_label == ""`) adım otomatik `not_applicable = True` (`Uygulanmaz — Hayvan Kullanılmayan Çalışma`) olarak işaretlenir ve sonraki adımı bloklamaz.
- **Ön Koşul (In Vivo GLP):** Adım 11 (`TRM Teknik Kabul`) tamamlanmış olmalı.
- **Alanlar ve İşlem:**
  1. **Çalışma Adı (`study_title`):** Zorunlu metin (en az 5 karakter, örn. *"Intracutaneous Reactivity Test of Aseptoderm %2 CHG Coloured in New Zealand White Rabbits"*).
  2. **Etik Kurul Karar No / Tarihi (opsiyonel yardımcı alan):** İstenirse girilebilir.
  3. **Islak İmzalı Etik Kurul Onay Belgesi (`ethics_approval_doc`):** Zorunlu tarama/fotoğraf yükleme (`PDF, PNG, JPG, JPEG, WEBP`), önizleme + indirme.
  4. **`Etik Kurul Adımını Onayla ve İlerle`:** Hem `study_title` hem `ethics_approval_doc` doluysa adım `done = True` olur (`AuditLog` kaydıyla). Linked `Study` varsa veya sonradan oluşturulduğunda bu `study_title` çalışmanın başlığına senkronize edilir.

#### Adım 13 — Hayvan Siparişi & Kabul Belgeleri *(Yalnızca Emine + SYSADMIN)*
- **Görünürlük & Güvenlik (KRİTİK):**
  - Yeni yetki: `lab.animal_order_manage` (varsayılan roller: **yalnızca `GLP_LAB_MANAGER` ve `SYSADMIN`**).
  - Bu yetkiye sahip olmayan kullanıcılar (Satış, Satış Destek, Koray, ÇY, TBY, QA, Teknisyenler):
    - Çekmecede **Adım 13 kartını hiç görmezler**.
    - Backend API yanıtında `animal_order_rev02` bloğu ve dosya meta verileri **tamamen çıkarılır (`None`)**.
    - Doğrudan dosya indirme URL'sine istek atsalar dahi **`HTTP 403`** döner.
- **In Vitro / Non-GLP Atlaması:** Adım 12 ile aynı kural (`not_applicable = True`).
- **Ön Koşul (In Vivo GLP):** Adım 12 (`Etik Kurul Onayı`) tamamlanmış olmalı.
- **İki Alt Aşama:**
  - **13A — Hayvan Siparişi:** Emine sipariş tarihini (`order_date`), tahmini teslim süresini (`estimated_delivery_days`, varsayılan 15 gün) ve opsiyonel notu girip **`Hayvan Siparişi Verildi`** kaydeder (mevcut `animal_order.py` mantığıyla uyumlu).
  - **13B — Hayvan Teslim & Kabul Belgeleri:** Hayvanlar geldikten sonra Emine teslim tarihini (`received_date`, `order_date <= received_date <= today`) girer ve şu belgeleri **ayrı ayrı** yükler (her biri önizlenebilir & indirilebilir):
    1. **`animal_delivery_doc`** — **Hayvan Teslim Belgesi** *(Zorunlu)*
    2. **`animal_suitability_doc`** — **Hayvan Uygunluk Belgesi** *(Zorunlu)*
    3. **`animal_disinfection_doc`** — **Dezenfeksiyon Belgesi** *(Zorunlu)*
    - **Hayvan Sağlık / Hasar Durumu (2 seçenekli zorunlu seçim):**
      - `○ Hayvanlarda sorun yok` (`issue_status = "NO_ISSUE"`) → Yukarıdaki 3 belge tamamsa **`Hayvan Kabulünü Tamamla`** aktif olur.
      - `● Hayvanlarda sorun var` (`issue_status = "HAS_ISSUE"`) → Altında otomatik olarak **4. zorunlu yükleme alanı** açılır:
        4. **`animal_issue_report_doc`** — **Sorun / Hasar Tutanağı** *(Zorunlu — yolda zarar görme vb. durumda tutulan tutanak)* + opsiyonel açıklama (`issue_note`). 4. belge yüklenmeden kabul tamamlanamaz (`HTTP 422`).
  - *(Tasarım kararı — planlama kilidi: Laboratuvarda hayvan siparişi verilirken/teslim beklenirken hedef deney tarihini planlamak gerekebileceğinden, Adım 14 gerçek planlama Adım 12 Etik Kurul + resmî çalışma kodu tamamlanınca açılır; Adım 13 teslimi paralel takip edilir ve Emine'nin Adım 14 onay kartında "Hayvan Durumu: Sipariş Verildi / Kabul Edildi / Sorunlu (Tutanaklı)" özet rozeti yalnız Emine'ye gösterilir. Böylece tavuk-yumurta kilitlenmesi yaşanmaz.)*

#### Adım 14 — Gerçek Çalışma Planlama (`ÇY → Emine`) & Resmî Study Plan İmzaları (`ÇY + QA`)
- **Ön Koşul:** Resmî GLP çalışma kodu atanmış (`!study_code_pending`), Adım 11 (`TRM Kabul`) tamamlanmış ve (In Vivo GLP ise) Adım 12 (`Etik Kurul Onayı`) tamamlanmış olmalı.
- **Bölüm 14A — Operasyonel Takvim Planlama (`ÇY → Emine` İki Aşamalı Onay):**
  1. **ÇY Plan Hazırlama (`planning.prepare_schedule`):**
     - `STUDY_DIRECTOR` rolüne `planning.prepare_schedule` yetkisi verilir (atanmış kendi çalışması için).
     - ÇY, `/planning` ekranında (çekmecedeki `Takvimde Önizle & Taslak Planla →` butonuyla) gerçek tam `experiment_start_date` tarihini girip **`Taslak Olarak Kaydet (DRAFT)`** tıklar (`auto_approve` kapalı!).
     - Kaydedilen takvim **`Emine (Lab Müdürü) Onayı Bekliyor`** durumuna geçer.
  2. **Emine Kontrol & Onayı (`planning.lab_manager_approve` — varsayılan `GLP_LAB_MANAGER` + `SYSADMIN`):**
     - Emine hem `/planning` ekranında hem çekmece Adım 14 içinde ÇY'nin önerdiği başlangıç/bitiş tarihlerini, çakışma durumunu ve adım listesini görür:
       - **`Çalışma Planını Onayla (APPROVED)`** (`POST /api/v1/planning/studies/{id}/approve`): Kritik çakışma yoksa çalışmayı `APPROVED` yapar, `protocol_approved_at` ve `AuditLog` (`APPROVE_STUDY_PLAN`) kaydeder.
       - **`Tarih Revizyonu İste`** (`POST /api/v1/planning/studies/{id}/request-revision`, en az 3 karakter gerekçe zorunlu): Çalışmayı `DRAFT` durumda tutar, gerekçeyi `study.dossier_metadata["schedule_review"]` + `AuditLog` üzerine yazar; ÇY yeni tarihle tekrar taslak oluşturur.
     - **Sıkı yetki kuralı:** `STUDY_DIRECTOR` artık kendi `DRAFT` takvimini doğrudan `APPROVED` yapamaz (`403`, yalnız `GLP_LAB_MANAGER` ve `SYSADMIN` onaylar).
- **Bölüm 14B — Resmî Study Plan Belge İmzaları (`ÇY + QA`):**
  - Mevcut GLP kuralı aynen korunur: Çalışma Yöneticisi (`CY`) ve Kalite Güvence (`KG/QA`) ayrı kişiler olarak imzalar; **Emine burada imzacı değildir**.
  - `Study Plan İndir (.docx)` butonu burada kalır; Draft Study Plan Bölüm 4 tarihleri onaylı ay bazlı dönem varsa `01.2027 – 03.2027` gösterir.

#### Adım 15 — Taslak Rapor Gönderimi & Müşteri Onayı (Koray)
- **Sert Ödeme Kilidi (Sunucu + Arayüz):**
  - Ana numunede **Adım 10 (`Ödeme Tamamlandı`)** tamamlanmamışsa (ve eski arşiv kaydında doğrulanmış `"Ödeme Yapıldı"` yoksa) Adım 15 tamamen kilitlidir: UI'da kilitli uyarı (`"Taslak rapor gönderimi için Satış tarafından 'Ödeme Tamamlandı' onayı bekleniyor."`), API'de `HTTP 409`.
  - Ayrıca (yeni kayıtlarda) Adım 14 operasyonel planı onaylanmış (`APPROVED` / `IN_PROGRESS` / `COMPLETED`) olmalı.
- **15A — Taslak Rapor Gönderildi (`report.koray_draft_dispatch`, varsayılan `TRM_KABUL` + `SYSADMIN`):**
  - Koray taslak raporu müşteriye ilettikten sonra gönderim tarihini seçip (varsayılan bugün; ileri tarih engelli) **`Taslak Rapor Gönderildi`** butonuna tıklar.
  - Kayıt: `draft_dispatch = { done: True, sent_date, actor_id, actor_name, at }`; `sample.draft_report_date` ve `report_status.draft_delivered = True` senkronize edilir.
- **15B — Müşteri Taslak Rapor Onayı + Onay Beyanı (`report.koray_draft_customer_approval`, varsayılan `TRM_KABUL` + `SYSADMIN`):**
  - Ön koşul: 15A (`Taslak Rapor Gönderildi`) tamamlanmış olmalı.
  - Koray müşteriden gelen onay belgesini/mail ekran görüntüsünü yükler (**`draft_customer_approval_doc`**, zorunlu: `PDF, PNG, JPG, JPEG, WEBP`), opsiyonel onaylayan kişi/not girer ve **`Taslak Rapor Onaylandı`** butonuna tıklar.
  - Dosya yüklenmeden onay butonuna basılamaz (`HTTP 422`).
  - Kayıt: `draft_customer_approval = { done: True, approved_date, approver_name, note, file, actor_id, actor_name, at }`; mevcut `_customer_approval` ve `RawDraftApproval` (bağlı `Study` varsa) durumuyla tutarlı senkronize edilir.

#### Adım 16 — Final Rapor Onayları (`SD + TBY + QA`) & Final Rapor Gönderimi (Koray)
- **Ön Koşul:** Adım 15B (`Taslak Rapor Onaylandı`) tamamlanmış olmalı (`HTTP 409` kilitli).
- **16A — 3'lü İç Yayın Onayı (`SD + TBY + QA`):**
  - **ÇY (SD)** (`glp.sd_sign` — atanmış ÇY), **TBY** (`report.tby_final_sign`, varsayılan `PLANNING_COORDINATOR` + `TFM`), **QA** (`glp.qa_sign` — ÇY ile farklı `actor_id` zorunlu) her biri kendi ekranından kendi onay butonuna tıklar.
  - Her 3 onay da tamamlandığında durum **`Final Rapor Gönderime Hazır (Koray Bekleniyor)`** olur — çalışma **henüz `COMPLETED` olmaz!**
  - Final gönderilmeden önce yetkili kişi kendi imzasını gerekçeyle geri alabilir; Koray gönderdikten sonra imzalar kilitlenir.
- **16B — Final Rapor Gönderildi (`report.koray_final_dispatch`, varsayılan `TRM_KABUL` + `SYSADMIN`):**
  - Ön koşul: 16A'da **3 onayın tamamı (`CY`, `TBY`, `QA`)** verilmiş olmalı (`HTTP 409`).
  - Koray final raporu müşteriye gönderdikten sonra gönderim tarihini seçip (varsayılan bugün; ileri tarih engelli) **`Final Rapor Gönderildi`** butonuna tıklar.
  - Kayıt: `final_dispatch = { done: True, sent_date, actor_id, actor_name, at }`, `sample.final_report_date = sent_date`, `sample.stored_status = "COMPLETED"`, bağlı `Study` varsa `Study.status = StudyStatus.COMPLETED` ve `AuditLog` (`LAB_OPS_FINAL_REPORT_SENT`) işlenir.

---

## 6. Rol & Görünürlük Matrisi (Tek Kaynak `permission_catalog.py`)

`AGENTS.md` kalıcı kuralı gereği tüm yeni yetkiler `permission_catalog.py` içine eklenir ve Yetki Ağacında otomatik görünür:

| Yetki Kodu (`capability`) | Kategori | Varsayılan Roller | Açıklama |
|---|---|---|---|
| `visibility.financials` *(güncelleme)* | `data_visibility` | `SYSADMIN`, `ADMIN`, `EXECUTIVE`, `TFM`, `SALES_MANAGER`, `SALES`, `SALES_SUPPORT`, **`GLP_LAB_MANAGER`**, **`TRM_KABUL`**, **`TRM_ACCEPTANCE`** | Edirne tarafında **yalnız Emine & Koray** ödeme/fatura bilgisini görür; ÇY/QA/Teknisyen kapalı. |
| `workflow.step_05_assign_sd` *(yeni)* | `sales_workflow` | `SYSADMIN`, `ADMIN`, `GLP_LAB_MANAGER` | Adım 05'te Çalışma Yöneticisi (ÇY) atama. |
| `workflow.step_05_sd_dates` *(yeni)* | `sales_workflow` | `SYSADMIN`, `ADMIN`, `STUDY_DIRECTOR` | Adım 05'te ay bazlı tahmini analiz dönemi (`AA.YYYY`) girme. |
| `workflow.step_05` *(güncelleme)* | `sales_workflow` | `SYSADMIN`, `ADMIN`, `GLP_LAB_MANAGER` | Adım 05'te ÇY'nin girdiği ay bazlı tahmini dönemi onaylama / iade etme. |
| `lab.ethics_approval` *(yeni)* | `planning_lab` | `SYSADMIN`, `ADMIN`, `STUDY_DIRECTOR` | Adım 12 Çalışma Adı + Islak İmzalı Etik Kurul Onay Belgesi yükleme ve onaylama. |
| `lab.animal_order_manage` *(yeni)* | `planning_lab` | `SYSADMIN`, `GLP_LAB_MANAGER` *(yalnız Emine + SYSADMIN)* | Adım 13 Hayvan Siparişi, 3+1 kabul belgesi yükleme/görüntüleme/indirme (diğer rollerden tamamen gizli). |
| `planning.prepare_schedule` *(güncelleme)* | `planning_lab` | `SYSADMIN`, `ADMIN`, `PLAN_PREPARER`, `GLP_LAB_MANAGER`, **`STUDY_DIRECTOR`** | Gerçek analiz başlangıç tarihiyle `DRAFT` çalışma takvimi oluşturma. |
| `planning.lab_manager_approve` *(yeni)* | `planning_lab` | `SYSADMIN`, `ADMIN`, `GLP_LAB_MANAGER` | ÇY'nin hazırladığı `DRAFT` çalışma takvimini kontrol edip `APPROVED` yapma / revizyon isteme. |
| `report.koray_draft_dispatch` *(yeni)* | `planning_lab` | `SYSADMIN`, `ADMIN`, `TRM_KABUL`, `TRM_ACCEPTANCE` | Tam ödeme sonrası Taslak Raporu "Gönderildi" olarak işaretleme (Koray). |
| `report.koray_draft_customer_approval` *(yeni)* | `planning_lab` | `SYSADMIN`, `ADMIN`, `TRM_KABUL`, `TRM_ACCEPTANCE` | Müşteri taslak rapor onay beyanı yükleme ve "Taslak Rapor Onaylandı" işaretleme (Koray). |
| `report.tby_final_sign` *(yeni)* | `planning_lab` | `SYSADMIN`, `ADMIN`, `PLANNING_COORDINATOR`, `TFM` | Final Rapor yayın öncesi TBY onayı verme. |
| `report.koray_final_dispatch` *(yeni)* | `planning_lab` | `SYSADMIN`, `ADMIN`, `TRM_KABUL`, `TRM_ACCEPTANCE` | SD + TBY + QA onayı sonrası Final Raporu "Gönderildi" olarak işaretleme ve çalışmayı kapatma (Koray). |

*(Canlı DB uyumluluğu: `apply_lab_rev02_role_update` benzeri tek seferlik idempotent bir sürüm bayrağıyla yalnız yeni eklenen capability anahtarları ve `TRM_KABUL.visibility.financials` varsayılanı eklenir; yöneticinin mevcut özel ayarları veya kullanıcı `DENY/ALLOW` istisnaları asla ezilmez.)*

---

## 7. Veri Modeli, API Sözleşmesi ve Dosya Depolama

### 7.1 Veritabanı — %100 Katkılı, Sıfır Yıkıcı Değişiklik
Yeni DB tablosu veya mevcut sütun silme gerekmez:
- **`SampleShipment.data["rev01"]` (mevcut JSON):**
  - `steps["05"]`: `assigned_sd_id`, `assigned_sd_name`, `tentative_start_month` (`"2027-01"`), `tentative_end_month` (`"2027-03"`), `review_status` (`"AWAITING_SD_ASSIGNMENT" | "AWAITING_SD_DATES" | "PENDING_APPROVAL" | "RETURNED" | "APPROVED"`), `sd_submitted`, `lab_manager_review`, `history`.
  - `files`: `shipment_photo_inside`, `shipment_photo_outside` (eski `shipment_photo` okuma uyumluluğu korunur).
  - `steps["10"]`: `payment_completed: bool`, `payment_completed_stamp`.
- **`SampleRecord.workflow["lab_rev02"]` (mevcut JSON sütunu):**
  - `version: 2`, `revision: int` (optimistic locking için!)
  - `ethics`: `{ study_title, committee_ref, file: {...}, done, completed, history }`
  - `animal`: `{ order_date, estimated_delivery_days, expected_delivery_date, ordered_by, received_date, issue_status: "NO_ISSUE" | "HAS_ISSUE", issue_note, files: { delivery, suitability, disinfection, issue_report }, done, completed, history }`
  - `draft_dispatch`: `{ done, sent_date, completed, history }`
  - `draft_customer_approval`: `{ done, approved_date, approver_name, note, file: {...}, completed, history }`
  - `final_approvals`: `{ CY: {...}, TBY: {...}, QA: {...} }`
  - `final_dispatch`: `{ done, sent_date, completed, history }`

### 7.2 Yeni / Güncellenen API Uçları
- **Satış & Sevkiyat (`sales_ops_workflow.py` + `endpoints/samples.py`):**
  - `POST /api/v1/samples/{sample_id}/sales-ops/step/05` → `action`: `"assign_sd" | "submit_months" | "approve" | "return"`
  - `POST /api/v1/samples/{sample_id}/sales-ops/step/09/files` → `kind`: `"shipment_photo_inside" | "shipment_photo_outside"` (eski `shipment_photo` indirmesi geriye dönük çalışır)
  - `POST /api/v1/samples/{sample_id}/sales-ops/step/10` → `payment_completed: true` desteği
- **Laboratuvar & Raporlama (`lab_ops_workflow.py` + `endpoints/samples.py`):**
  - `GET /api/v1/samples/{sample_id}/lab-ops` → Rol filtreli `11–16` durumu (`lab.animal_order_manage` yoksa Adım 13 payload'ı tamamen gizlenir!), bekleyen aksiyon sayısı, ön koşul/kilit nedenleri.
  - `POST /api/v1/samples/{sample_id}/lab-ops/step/{step_key}` (`12`, `13`, `15`, `16`) → Sıkı rol, ön koşul ve `revision` kilidi.
  - `POST /api/v1/samples/{sample_id}/lab-ops/step/{step_key}/files` (`kind`: `ethics_approval_doc`, `animal_delivery_doc`, `animal_suitability_doc`, `animal_disinfection_doc`, `animal_issue_report_doc`, `draft_customer_approval_doc`).
  - `GET /api/v1/samples/{sample_id}/lab-ops/files/{kind}` → Sıkı yetki denetimi (özellikle `animal_*` belgeleri yalnız `lab.animal_order_manage` yetkisiyle indirilebilir, aksi hâlde `403`), `AuditLog` (`EXPORT_DOCUMENT_DOWNLOAD`) kaydı ve inline önizleme desteği.
- **Çalışma Planlama (`planning.py`):**
  - `POST /api/v1/planning/schedule` → `STUDY_DIRECTOR` kendi atanmış çalışması için `DRAFT` oluşturabilir (`auto_approve=True` yalnızca `planning.auto_approve` yetkisi varsa).
  - `POST /api/v1/planning/studies/{study_id}/approve` → `planning.lab_manager_approve` (`GLP_LAB_MANAGER`, `SYSADMIN`, `ADMIN`) gerektirir; `STUDY_DIRECTOR` tek başına onaylayamaz (`403`).
  - `POST /api/v1/planning/studies/{study_id}/request-revision` *(yeni)* → `GLP_LAB_MANAGER` / `SYSADMIN` gerekçeyle ÇY'ye tarih revizyon talebi gönderir.

### 7.3 Eski Kayıt & Regresyon Koruması
- Eski arşiv / tamamlanmış kayıtlarda (`COMPLETED` veya legacy Step 11 3 imzalı) durum **`COMPLETED`** kalır; geriye dönük Koray final gönderim kilidi uygulanmaz.
- Eski kayıtta tek `shipment_photo` varsa Adım 09 "Tamamlandı (Eski Tek Görsel)" olarak okunur ve önizlenir.
- Ay bazlı dönem girilmemiş eski/mevcut çalışmalarda FM.060 ve Draft Study Plan DOCX eski `DD.MM.YYYY` davranışına düşer — mevcut tüm DOCX/planlama testleri korunur.
- `audit_presenter.py` tüm yeni alan ve aksiyonlar için okunaklı Türkçe etiketlerle güncellenir.

---

## 8. Yapıcıya (Builder) Bırakılan Ayrıntılar
- Frontend bileşen ayrımı: `LabOpsWorkflow.jsx` ayrı modüler bileşen olarak yazılacak; `SalesOpsWorkflow.jsx` ve `SampleTracking.jsx` içinde 2 sekmeli kabuk ve dosya önizleme modalı ortak kullanılacak.
- Sekme başlığındaki bekleyen aksiyon sayacı (`pendingCount`) hesaplaması hem `sales_ops` hem `lab_ops` state'inden okunacak.
- `SampleTracking.jsx` içindeki eski Adım `11–13` inline bloğu `LabOpsWorkflow.jsx` (`11–16`) ile değiştirilerek tek tasarım dili korunacak (TRM teknik kabul düzenleme formu, ÇY/QA resmî Study Plan imzası ve Study Plan `.docx` indirimi kaybolmadan `LabOpsWorkflow.jsx` içinde yaşayacak).
- Mevcut `planning.py` onay testleri yeni `GLP_LAB_MANAGER` onay kuralına göre güncellenecek ve yeni kapsamlı backend + frontend + canlı `8796` tarayıcı E2E testleri yazılacak.
