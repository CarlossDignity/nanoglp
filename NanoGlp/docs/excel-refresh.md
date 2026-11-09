# Örnek ve tarihsel Excel aktarımı

## Ürünün çalışma akışı

Yeni çalışmada belgelerden (TIIS, CoA ve ilgili formlar) çalışma bilgileri çıkarılır; planlama motoru protokol şablonu, başlangıç koşulları ve kaynak kısıtlarından takvimi üretir. Study Plan DOCX ve günlük/haftalık XLSX çıktıları sistemdeki planı kullanır. Kullanıcının Excel'e bir bitiş tarihi yazması yeni plan oluşturmanın ön koşulu değildir.

Study Status Excel dosyası ilk kurulum, örnek doğrulama ve tarihsel kayıt aktarımı içindir. Dosyadaki eski kullanıcı planları canlı takvimin otoritesi değildir. Örnek Excel tarihi ile sistemin hesapladığı bitişin eşit olması aranmaz; bu fark tek başına bir çakışma veya yeni onay şartı oluşturmaz.

## Kimlik ve kayıt bütünlüğü

- Gerçek çalışma kodu normalize edilerek eşleştirilir; TI veya teklif numarası tek başına kimlik değildir.
- Kodu eksik yurt dışı satırları mevcut yurt dışı kayıtlarıyla dört tam alanın (TI kodu, teklif, test maddesi, analiz) tekil eşleşmesiyle bulunur. Belirsiz eşleşme dosyayı yazmadan reddeder; eşleşmeyen satır açık gerekçeyle aktarılmaz.
- İlk eski dosyanın açık `yurt dışı` kodu için dar kurulum uyumluluğu korunur; var olan yurt dışı kayıtlarına sonraki aktarımda sıra numarasından kimlik atanmaz.
- `GLP2026-XXX` gibi kodu belirlenmemiş satırlar çalışma/görev oluşturmaz; `skipped_rows` içinde sekme, satır ve gerekçeyle gösterilir.
- Yinelenen gerçek çalışma kodları dosyanın tamamını reddeder. Dosyada olmayan kayıtlar silinmez; arşivleme/gizleme tercihi bu aktarımın kararı değildir.

## Alan sahipliği

- Firma, numune, lot, SKT, üretim ve saklama bilgileri SampleRecord'a ve bağlı Study ortak alanlarına aktarılır. Excel deney tarihleri tarihsel kaynak verisidir; StudyStep gerçekleşme saatleri oluşturmaz.
- Adımları üretilmiş bir çalışmanın `planned_start`, `planned_end` ve `template_code` alanları sonraki Excel aktarımıyla değiştirilmez. Bu kural yürütülmemiş taslaklar için de geçerlidir. Kaynak değerler `workflow._excel_source` içinde tutulur; kaynak değişikliği sonuç tablosunda “Excel kaynak verisi” olarak işaretlenir.
- Mevcut takvim Excel tarihleri değişti diye yeniden planlanmaz. Yeni veya henüz takvimi bulunmayan uygun taslak için motor bir başlangıç/şablon girdisinden takvim üretebilir; yalnız kaynak bitiş tarihi değişmesi plan oluşturma gerekçesi değildir.
- Yeniden planlama uygulamanın açık planlama aksiyonundan yapılır; gerçekleşmesi bulunan çalışmalarda tam yeniden planlama engeli ve SD biyolojik revizyon korumaları sürer.
- Onaylı/başlamış çalışmanın yönetici ataması, uygulamadaki durum, kullanıcı işlemleri ve imzalar korunur. Excel işaretleri gerçek imza veya gerçekleşme saati yerine geçmez.
- Kaynak tarihleriyle motor tarihlerini eşitleyen yeni bir uyarı/iş akışı eklenmez. Önceden var olan operasyonel çakışma, eksik bilgi ve yetki kontrolleri korunur.

## Dosya okuma ve işlem sınırı

Bilinen başlıklar adlarıyla eşlenir; sütun silinmesi sonraki alanları kaydırmaz. `NOTLAR/NOTES` ve eski başlıksız not sütunları, `Lot No` ve `Termin` ek alanları desteklenir. Sayısal Excel tarihleri çalışma kitabının tarih sistemine göre okunur. Boş kaynak değer dolu operasyonel bilgiyi silmez.

Aktarılmayacak kimliksiz satırlar yazmadan önce ayrılır ve kısmi sonuç açıkça gösterilir. İşlenecek kayıtların tüm yazmaları tek transaction içindedir. Eski yardımcıların `commit()` çağrıları iç oturumda `flush()` olur; hata halinde kayıtlar, yardımcı işlemler ve AuditLog birlikte geri alınır.

Aynı dosyanın tekrar yüklenmesi sıfır kaynak değişikliği ve sıfır yeniden planlama üretir. Hesaplanan tarihin örnek Excel'den farklı olması bu no-op davranışını bozmaz. 03.11.2026 tarihsel sınırı değişmez.

## Doğrulama

`backend/tests/test_excel_updates.py` geçici SQLite kullanır: mevcut taslağın görev kimlikleri, saatleri ve atamaları korunur; örnek kaynak tarihleri ayrı saklanır; Excel veya girilmiş bitiş tarihi olmadan motor yeni plan üretir; aktarım sonunda hata tüm yazmaları geri alır. Gerçek 09.11 dosyası QA çalıştırıcısına açık yol verilerek ayrıca sınanır; birim test kişisel dosya yoluna bağlı değildir.

Önce `frontend/` altında `npm ci` ve `npm run build` ile varsayılan `dist` oluşturulur. Ardından geçici DB kullanan backend testleri, `tests/verify_engine.py` ve frontend testleri çalıştırılır. Çalıştırılmayan kontroller geçmiş sayılmaz; eski ham test çıktıları yalnız başlıklarında yazan commit için kanıttır.
