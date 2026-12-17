# NanoGLP — 3 Katmanlı Teklif → Numune → Bağımsız Çalışma Mimarisi, Vazgeçilen Test Kaldırma ve Tarih/Firma Filtreleri

**Tarih:** 2026-12-17  
**Dal:** `feat/quote-samples-hierarchy`  
**Onaylanan Yaklaşım:** Yaklaşım 1 — Ayrı `quotes` tablosu + `sample_records.quote_id` / `quote_sample_index` bağları + B Görünümü (tıklanabilir teklif etiketi, çekmece içi kardeş numuneler şeridi, `Teklife Göre Grupla` sıralaması).

## 1. Amaç ve İş İhtiyacı
Tek bir teklif (`T1`, örn. `17.10.2026 – 18.12.2026`) kapsamında müşteriden farklı tarihlerde birden fazla numune (`Numune 1/3`, `Numune 2/3`, `Numune 3/3`) gelebiliyor. Her numunenin geliş tarihi, TIIS/CoA belgeleri, FM.060 Sponsor Sözleşmesi, ödemesi/faturası ve yapılacak test listesi kendine özel; her numune altındaki her test (`Akut`, `Sensitizasyon`, `İrritasyon`, `Sitotoksisite`) ise kendi bağımsız `GLP2026-xxx` çalışma kodu, ham veri alanı, taslak/final planı ve taslak/final raporuyla ilerliyor. Ayrıca teklifte 3 test varken TIIS geldiğinde müşteri 1 testten vazgeçmiş olabiliyor — henüz başlamamış o alt testin gerekçesiyle çıkarılabilmesi gerekiyor.

## 2. Veri Modeli ve Canlı SQLite Uyumluluğu (Yaklaşım 1)
- **Yeni Tablo: `quotes` (`app/models/quote.py`)**
  - `id` (PK), `quote_no` (String(100), indexed, nullable — teklif nosu sonradan girilebilirse), `quote_date` (Date, nullable), `valid_until` (Date, nullable — teklif geçerlilik/dönem sonu, örn. `18.12.2026`), `glp_type` (`GLP`/`NON-GLP`), `sponsor_name`, `sponsor_address`, `billing_company`, `contacts` (JSON), `sales_manager`, `quote_analyses` (JSON list of `{analysis, method}`), `attachments` (JSON: `quote_pdf`, `customer_approval` dosya metadata), `created_by_id`, `created_at`, `updated_at`.
- **Mevcut `sample_records` Tablosuna 2 Nullable Ek Sütun:**
  - `quote_id = Column(Integer, ForeignKey("quotes.id"), nullable=True, index=True)`
  - `quote_sample_index = Column(Integer, nullable=True)` (aynı teklifteki sıra: `1, 2, 3...`)
- **Canlı DB Güvenliği:**
  - `_ensure_sqlite_columns` + `Base.metadata.create_all` canlı SQLite `nanolab_glp.db` açılışında mevcut 140+ kayda hiç dokunmadan `quotes` tablosunu ve 2 nullable sütunu ekler.
  - Eski kayıtlar (`quote_id = NULL`) bugünkü gibi eksiksiz çalışır; hiçbir veri silinmez veya tohumlanmaz.
  - `quotes.attachments` dosyaları birden fazla numunede paylaşıldığı için bir numune silinirken `quotes.attachments` içinde hâlâ kullanılan dosya diskten silinmez.

## 3. Yaşam Döngüsü ve API Sözleşmesi
1. **Yeni Teklif + 1. Numune (`POST /api/v1/samples`):**
   - `quote_id` verilmemişse ve teklif bilgileri (`quote_no`, `quote_date`, `valid_until`, `quote_analyses` veya `quote_pdf` taslak dosyası) varsa otomatik bir `Quote` satırı açılır ve yeni `SampleRecord` buna `quote_sample_index = 1` ile bağlanır.
   - `quote_valid_until` alanı teklif PDF OCR'ında (`Validity` / `Geçerlilik Tarihi` / `Teklif Geçerlilik`) varsa otomatik okunur ve `+ Yeni Kayıt` ekranında düzenlenebilir.
2. **Mevcut Teklife Yeni Numune Ekleme (`POST /api/v1/samples/quotes/{quote_id}/samples`):**
   - Yetki: `SALES` / `SALES_SUPPORT` / `SYSADMIN` (`can_edit_sales`).
   - Aynı teklifin ortak bilgilerini (`glp_type`, `quote_no`, `quote_date`, `sponsor_name`, `sponsor_address`, `billing_company`, `contacts`, `sales_manager`) ve Adım 01 belgelerini (`quote_pdf`, `customer_approval`) otomatik devralarak `quote_sample_index = max + 1` ile yeni bir `TLP2026-xxx` ana numune kaydı açar.
   - Kullanıcı bu numuneye özel testleri teklifteki analiz havuzundan işaretleyip (veya elle ekleyip) seçebilir (`selected_analyses`), varsa `test_item_name` ve `expected_arrival_date` / `istanbul_arrival_date` girebilir.
   - 2+ test seçilmişse alt çalışma satırları anında oluşur; 1 test seçilmişse tek çalışma kaydı olarak açılır.
   - Adım 01 belgeleri tekliften devralındığı için `Adım 01` otomatik tamamlanır ve `Adım 02 (TIIS / CoA / MSDS)` doğrudan açılır.
   - Teklifin `valid_until` / `quote_no` / `quote_date` bilgileri güncellenebilir (`PUT /api/v1/samples/quotes/{quote_id}`).
3. **Vazgeçilen Alt Testin Kaldırılması (`POST /api/v1/samples/{child_id}/withdraw-test`):**
   - Yetki: `can_edit_sales` (`SALES`, `SALES_SUPPORT`) veya `SYSADMIN`.
   - Gerekçe (`reason`, en az 3 karakter) zorunludur.
   - **GLP Veri Bütünlüğü Koruması (409 Conflict):**
     - Alt çalışmaya bağlı `Study` varsa ve durumu `APPROVED` / `IN_PROGRESS` / `COMPLETED` ise **engellenir**.
     - Alt çalışmaya ait herhangi bir ham veri kaydı (`RawManualEntry`, `RawScanBatch`, `AcuteStudyForm`, `SensitizationStudyForm`, `SampleFM092Digital`, `CytotoxicityPlateRecord`) veya resmi imza (`workflow["6"].done` / `workflow["11"].done`) varsa **engellenir**.
     - Çalışma henüz taslak (`Study` yok veya yalnız `DRAFT` ve sıfır ham veri) ise alt test (ve varsa boş `DRAFT` Study) güvenle kaldırılır, ana numunenin `requested_analysis` alanı kalan testlere göre güncellenir ve Denetim İzi'ne (`WITHDRAW_REQUESTED_TEST`, kategori `DELETE`, modül `SAMPLES`, gerekçe + silinen test özeti) yazılır.
   - **Alt Test Ekleme (Opsiyonel tamamlayıcı):** Bir numune çekmecesinde teklif havuzundan veya elle eksik kalmış yeni bir test eklenebilmesi için `POST /api/v1/samples/{sample_id}/add-test` (aynı `confirm_requested_tests` altyapısını kullanarak).
4. **Serileştirme (`serialize_sample` / `serialize_for_user`):**
   - Her numunede `quote_summary`: `{id, quote_no, quote_date, valid_until, sponsor_name, sample_count, sample_index, quote_analyses, siblings: [{id, request_code, sample_index, test_item_name, created_on, istanbul_arrival_date, lab_arrival_date, status, test_count}]}` döner.
   - `sample_permissions` içinde `can_withdraw_test` (alt çalışma olup henüz kilitli değilse ve kullanıcı `can_edit_sales` veya `can_delete` ise `true`) ve `can_add_quote_sample` (`can_edit_sales` ve `quote_id` varsa `true`) döner.

## 4. Kullanıcı Arayüzü (B Görünümü + 3'lü Gruplama Çözümü + Tarih & Firma Filtreleri)
1. **Tablo Hücresi (`Talep / Çalışma`):**
   - Üstte: `TLP2026-051` (her zamanki gibi).
   - Hemen altında: Tıklanabilir teklif rozeti — tek numuneyse `T26019599IT`, çoklu numuneyse **`T26019599IT · Numune 1/2`** (tıklanınca tabloyu o teklife süzer).
2. **Aktif Teklif Filtre Şeridi:**
   - Herhangi bir teklif rozetine tıklanınca tablo üstünde kompakt şerit görünür: `Teklif: T26019599IT · Sponsor · 17.10.2026–18.12.2026 · 2 Numune` + **`+ Bu Teklife Numune Ekle`** + **`Tümünü Göster`**.
3. **Çekmece Üstünde Kardeş Numuneler Şeridi:**
   - `detail.quote_summary` varsa çekmecenin en üstünde aynı teklifteki numuneler hap butonlar hâlinde görünür (`1. Numune · TLP2026-051`, `2. Numune · TLP2026-052`, **`+ Yeni Numune Ekle`**).
   - `+ Yeni Numune Ekle` modalı açılır: teklif bilgileri salt-okunur özetlenir, kullanıcı bu numune için teklif havuzundan analiz kutucuklarını seçer (isterse ek analiz satırı ekler), numune adını / geliş tarihini girip tek tıkla 2. numuneyi oluşturur.
4. **Sıralama Menüsünde `Teklife Göre Grupla`:**
   - Mevcut sıralama seçeneklerine `Teklife Göre Grupla` eklenir; seçildiğinde aynı teklife bağlı numuneler (`Numune 1/3`, `Numune 2/3`, `Numune 3/3`) alt alta sıralanır.
5. **Vazgeçilen Testi Çıkarma UI'ı:**
   - Çekmecede *Talep Edilen Testler* satırlarında ve alt çalışma çekmecesinin üstünde (yalnız `can_withdraw_test === true` iken) **`Testi Çıkar`** butonu; tıklanınca küçük gerekçe penceresi açılır (ör. *"Müşteri vazgeçti / TIIS formunda yok"*), onaylanınca alt test kaldırılır ve ana talep güncellenir.
6. **3 Modlu Tarih Aralığı + Firma (Sponsor) Filtresi:**
   - Filtre satırına `Firma: Tümü` (`FilterDropdown`, tüm benzersiz sponsor/firma adları ve sayılarıyla) eklenir.
   - Yanına kompakt **Tarih Filtresi** eklenir: tarih türü seçici (**Açılış Tarihi** | **Numune Geliş Tarihi** | **Deney Başlangıcı**) + Başlangıç/Bitiş tarih aralığı (`from` – `to`) + tek tıkla temizleme.
   - Tüm üst özet kartları, Bekleyen Aksiyonlar, GLP/Non-GLP ve durum sayaçları Firma + Tarih + Teklif filtreleriyle %100 senkron çalışır.

## 5. Kabul Kriterleri
- Mevcut canlı SQLite kopyasında sıfır veri kaybı ve otomatik additive migration.
- Tek bir tekliften (`T26019599IT`) 2+ farklı tarihte, farklı test kombinasyonlarıyla numune (`Numune 1/2`, `Numune 2/2`) açılabilmesi; her numunenin kendi Adım 02–10 (TIIS, FM.060, ödeme/fatura) sürecini bağımsız yürütmesi ve Adım 01'in otomatik devralınması.
- Teklifte 3 test → TIIS'te 2 test senaryosunda Satış rolünün başlamamış 1 testi gerekçesiyle çıkarabilmesi (Denetim İzi'ne yazılması), ancak planı onaylı veya ham verisi girilmiş çalışmanın çıkarılmasının 409 ile engellenmesi.
- Tarih (3 mod) ve Firma (Sponsor) filtrelerinin sayaçlarla birebir uyuşması.
- Tablonun masaüstünde (`1366×768` ve `1440×900`) sıfır yatay taşmayla tek ekrana sığmaya devam etmesi.
