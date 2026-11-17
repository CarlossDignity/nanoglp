# Draft Report alan eşlemesi ve uygulama sınırı

17.11.2026 — Anoop'un açıklamalı intrakütanöz reaktivite Draft Report dosyasındaki **114 Word yorumu**, bağlı oldukları alanlarla birlikte okundu. Aşağıdaki yorum numaraları kaynak Word yorum kimlikleridir; rapor sayfa numarası değildir. Müşteri belgesi, isimler, iletişim bilgileri ve ham ölçümler Git'e alınmadı.

## Kesinleşen akış

- Sponsor agreement + TIIS/sample request + atama yazısı + elle seçilen **deney başlangıcı** → Schedule ve Study Plan.
- Atama yazısı doğru directorün kaynağıdır; listedeki ilk kişi veya örnek belgedeki kişi otomatik atanmaz. Directorün kimliği gözden geçirilerek kayıtla eşleştirilir. Onaylı plan ve geçerli değişiklikleri Draft Report'un hazırlık bilgilerinin kaynağıdır.
- Kağıda yazılan raw data taranır → kaynak dosya/sayfa/hücreye bağlı çıkarım ve kontrol → Draft Report.
- QA'nın dolduracağı alanlar ile SD'nin yazacağı/onaylayacağı bilimsel alanlar otomatik gerçekleşmiş sayılmaz. AI destekli öneri, onayın yerine geçmez.
- Mevcut rapordaki örnek sayılar ve isimler varsayılan değildir. Boş/okunamayan/çizilmiş alan ile gerçek sıfır ayrıdır. Eksik sapma belgesi, tek başına sapma olmadığının kanıtı sayılmaz; kaynak notu SD kontrolüyle uygulanır.
- Müşteri onayından sonra Final Report ayrı aşamadır. İmza üretimi veya yeni müşteri portalı bu ilk pilotun şartı değildir.

## Kaynak koda göre durum

| Bölüm | Durum / bu tur |
| --- | --- |
| Belge yükleme ve hazırlık alanlarını çıkarma | Mevcut. Genel şema ham hayvan ölçümü/reaksiyon matrisi içermiyor; gerçek OCR doğruluğu bu turda sınanmadı. |
| Başlangıç ve director seçimi | Bu turda operasyonel yolda açık başlangıç ve tanımlanmış director zorunlu; indirme/toplu işlem gizlice plan oluşturmaz; kısıtlı başlangıçta alternatif sunulur, tarih değiştirilmez. |
| Motor / cihaz / personel / biyolojik revizyon | Mevcut. Hesaplama kuralları ve tarihsel Excel yolu korunur. |
| Study Plan Word | Mevcut; deney başlangıcı ile resmi Study Initiation artık eşit varsayılmaz. Ayrı resmi tarih kaydı yoksa TBD. Protokol içeriğinin alan bazında kabulü henüz tamamlanmadı. |
| Bağımsız kurumsal Study Schedule | Genel günlük/haftalık operasyon XLSX'i aynı çıktı değildir. Referans çalışma Schedule'ına uygun bağımsız çıktı henüz tamamlanmadı. |
| Raw data → ölçüm çıkarımı / kontrol → Draft Report | Henüz uygulama servisi/API/çıktısı yok. Bu harita uygulandığı anlamına gelmez. |
| Müşteri onaylı Final Report | Henüz rapor sürümüne bağlı üretim/onay akışı yok. |

## Sıradaki dar iş

Bu başlangıç düzeltmesinden sonra ilk raw-data dilimi **FM.084 → 22.4 ağırlık tablosu** olmalı. Ardından **FM.180 → 22.6**, açık hesaplama kodu ve **FM.177 → 22.7** karşılaştırması; daha sonra FM.225. Her dilimde gerçek çıkarım ile taklit regresyon ayrı raporlanır. Hazır Draft SR, AI'ın veri kaynağı olarak verilmez; karşılaştırma için tutulur. Tekrar yükleme aynı ölçümü ikinci kez saymamalı.

Pilot referansı uygulama gününü Gün 0 ve önceki aklimatizasyonu negatif günlerle gösteriyor. Mevcut motor aklimatizasyon başlangıcını iç Gün 0 olarak kullanıyor; IC şablonunun varsayılan uygulaması başlangıç +7 gün. Referans Schedule +5 gün gösteriyor. Bu turda protokol süreleri veya sistemdeki kalibrasyonlar örneğe uydurulmadı. Pilot için geçerli protokol ofsetleri doğrulanarak seçilmeli; iç gün etiketiyle belgede gösterilen gün aynı kabul edilmemeli.

## 114 kaynak açıklaması

| Yorum ID | Hedef alan | Anoop'un kaynak / sorumlu açıklaması |
| --- | --- | --- |
| 4 | Kapak / çalışma kodu | Nihai Çalışma planından alınacaktır |
| 6 | Kapak / çalışma başlığı | Nihai Çalışma planından alınacak |
| 7 | Kapak / test standardı | Nihai Çalışma planından |
| 8 | Kapak / sponsor | Nihai Çalışma planından |
| 9 | Kapak / test tesisi | Nihai Çalışma planından |
| 14 | Kapak / Study Director | Nihai Çalışma planından ve çalışma yöneticisi tarafından doğrulanacaktır |
| 18 | Kapak / çalışma tamamlanma tarihi | Çalışma yöneticisi tarafından doğrulanacaktır |
| 21 | SD beyanı / çalışma kodu | Nihai Çalışma planından |
| 22 | SD beyanı / başlık | Nihai Çalışma planından |
| 23 | SD beyanı / director | Nihai Çalışma planından, çalışma yöneticisi onaylamalı |
| 24 | SD beyanı / onay tarihi | Çalışma yöneticisi onaylamalı |
| 25 | SD beyanı / tesis | Nihai Çalışma planından |
| 29 | QA beyanı / kod | Nihai Çalışma planından |
| 30 | QA beyanı / başlık | Nihai Çalışma planından |
| 31 | QA denetim tablosu | Bu tablo Kalite tarafından doldurulacak |
| 156 | QA sorumlusu | Kalite dolduracak |
| 157 | QA beyanı / tesis | Nihai Çalışma planından |
| 161 | Yönetim beyanı / kod | Nihai Çalışma planından |
| 162 | Yönetim beyanı / başlık | Nihai Çalışma planından |
| 163 | Yönetim beyanı / sorumlu | Çalıışma Yöneticisi Dolduracak |
| 164 | Yönetim beyanı / tarih | Çalışma yöneticisi onaylamalı |
| 165 | Yönetim beyanı / tesis | Nihai Çalışma planından |
| 178 | İçindekiler ve sayfa numaraları | AI otomatik olarak sayfa sayılarını ve başlıkları atamalıdır |
| 180 | Kısaltmalar | Kısaltmaların tam olarak açıklanmadığı durumlarda AI notunu almalı ve kısaltmayı yaratmalıdır |
| 181 | Özet / başlık | Nihai Çalışma planından |
| 184 | Summary and Conclusion | Bu bölüm çalışma yöneticisi tarafından yazılmalıdır |
| 192 | Özet / test maddesi | Nihai Çalışma planından |
| 237 | Özet / ağırlık sonuçları | Bu sonuçlar Tablo 22.4’ ten alınacak |
| 258 | Özet / skor | Çalışma yöneticisi dolduracak |
| 262 | Özet / bilimsel sonuç | Çalışma yöneticisi dolduracak |
| 271 | 1 / Study Objective test maddesi | Nihai çalışma planından |
| 274 | 2 / Study Compliance | Nihai çalışma planından |
| 278 | 3 / Test Guidelines | Nihai çalışma planından |
| 282 | 4 / Study Schedule | Çalışma yöneticisi dolduracak |
| 299 | 5 / Study Personnel | Çalışma yöneticisi tarafından doldurulacak |
| 308 | 6.1 / Test Item Details | Nihai çalışma planından |
| 310 | 6.1 / Intended Use | Nihai çalışma planından |
| 312 | 6.2 / Selection of Vehicle | Nihai çalışma planından |
| 321 | 6.3 / pozitif kontrol çalışma referansı | Çalışma yöneticisi tarafından doldurulacak |
| 330 | 7.1 / test sistemi gerekçesi | Nihai çalışma planından |
| 334 | 7.2 / Species | Nihai çalışma planından |
| 335 | 7.2 / Strain | Nihai çalışma planından |
| 336 | 7.2 / Source | Nihai çalışma planından |
| 337 | 7.2 / uygulama günü ağırlık aralığı | Tablo 22.4 ten alınacak, Day 0 |
| 338 | 7.2 / yaş | FM.083 ve hayvan orijinden alınacak, Çalışma yöneticisi tarafından doğrulanacak |
| 349 | 7.2 / cinsiyet | Nihai çalışma planından |
| 350 | 7.2 / hayvan adedi | Nihai çalışma planından |
| 351 | 7.2 / aklimatizasyon süresi | Çalışma takviminden  ten alınacak |
| 358 | 7.3 / sıcaklık | FM.024 fotokopisinden alınmalı ve Çalışma yöneticisi tarafından doğrulanmalı |
| 363 | 7.3 / nem | FM.024 fotokopisinden alınmalı ve Çalışma yöneticisi tarafından doğrulanmalı |
| 369 | 7.3 / fotoperiyot | Nihai çalışma planından |
| 370 | 7.3 / hava değişimi | Nihai çalışma planından |
| 371 | 7.3 / kafes | Nihai çalışma planından |
| 372 | 7.3 / hayvan tanımlama | Nihai çalışma planından |
| 373 | 7.3 / yem ve su | Nihai çalışma planından |
| 386 | 8 / Animal Welfare | Nihai çalışma planından |
| 393 | 9 / etik kurul karar no | Etik Kurul Kararından çekecek, Çalışma yöneticisi doğrulayacak |
| 396 | 9 / proje başlığı | Nihai çalışma planından |
| 397 | 9 / etik kurul tarihi | Etik Kurul Kararından çekecek, Çalışma yöneticisi doğrulayacak |
| 416 | 10.1 / uygulama yolu | Nihai çalışma planından |
| 421 | 10.2 / doz seçimi | Nihai çalışma planından |
| 424 | 10.3 / test maddesi | Nihai çalışma planından |
| 426 | 10.3 / planlanan ekstraksiyon koşulları | Nihai çalışma planından |
| 427 | 10.3 / gerçekleşen ekstraksiyon süresi | FM.225’ ten alınacak, çalışma yöneticisi doğrulamalı |
| 439 | 10.3 / ekstraksiyon hazırlık tablosu | Aşağıdaki tablonun bilgileri FM.225’ ten alınacak |
| 445 | 10.3 / hesaplama kriteri ve birim | Hesaplama için hangi kriter kullanıldıysa (yüzey alanı, ağırlık vb) o yazılacak |
| 531 | 10.3 / elde edilen ekstrakt hacmi | Yukarıdaki tabloda elde edilmiş ekstraksiyon miktarlarından sadece 1 tanesi otomatik olarak gelecek |
| 538 | 10.5 / hazırlık yöntemi | Nihai Çalışma planından |
| 539 | 10.5 / hazırlık–uygulama süre farkı | Çalışma yöneticisi dolduracak |
| 548 | 10.6 / uygulama yöntemi | Nihai Çalışma planından |
| 561 | 11.1 / mortalite gözlem yöntemi | Nihai Çalışma planından |
| 568 | 11.2 / klinik gözlem yöntemi | Nihai Çalışma planından |
| 574 | 11.3 / ağırlık yöntemi | Nihai Çalışma planından |
| 578 | 11.4 / reaksiyon derecelendirme yöntemi | Nihai Çalışma planından |
| 582 | 11.5 / hesaplama yöntemi | Nihai Çalışma planından |
| 588 | 12.1 / ötenazi | Nihai Çalışma planından |
| 603 | 12.2 / nekropsi | Nihai Çalışma planından |
| 608 | 13.1 / mortalite sonuçları | Tablo 22.1 den |
| 611 | 13.2 / klinik sonuçlar | Tablo 22.2 ve 22.3 ten |
| 614 | 13.3 / ağırlık sonuçları | Tablo 22.4’ ten |
| 618 | 13.4 / reaksiyon yorumu | Çalışma yöneticisi tarafından yazılacak |
| 627 | 14 / Conclusion | Çalışma yöneticisi doğrulayacak |
| 633 | 15 / istatistik ve yorum | Çalışma yöneticisi yorumlayacak |
| 638 | 16 / arşiv | Nihai Çalışma planından |
| 642 | 17 / plan değişiklikleri | Eğer varsa amendmenttan çekmeli yoksa olmadığını belirtmeli |
| 645 | 18 / sapmalar | Eğer varsa yüklenen formdan çekmeli yüklenen bir sapma yoksa aşağıdaki cümle kalmalı |
| 649 | 19 / referanslar | Nihai Çalışma planından, çalışma yöneticisi doğrulayacak |
| 660 | 20 / Monitoring Scientist | Nihai Çalışma planından |
| 662 | 21 / gizlilik | Nihai Çalışma planından |
| 677 | 22.1 / mortalite tablosu | FM.090 |
| 678 | 22.1 / aklimatizasyon gün aralığı | Çalışma takviminden |
| 679 | 22.1 / uygulama gün aralığı | Çalışma takviminden |
| 683 | 22.2 / klinik özet | FM.091’ den yorumlamalı |
| 684 | 22.2 / aklimatizasyon gün aralığı | Çalışma takviminden |
| 685 | 22.2 / uygulama gün aralığı | Çalışma takviminden |
| 688 | 22.3 / hayvan bazında klinik tablo | FM.091 |
| 698 | 22.4 / ağırlık tablosu | FM.084 |
| 702 | 22.5 / uygulama tablosu | FM.219 |
| 705 | 22.6 / hayvan 1 polar | FM.180 |
| 706 | 22.6 / hayvan 1 apolar | FM.180 |
| 707 | 22.6 / hayvan 2 polar | FM.180 |
| 708 | 22.6 / hayvan 2 apolar | FM.180 |
| 709 | 22.6 / hayvan 3 polar | FM.180 |
| 710 | 22.6 / hayvan 3 apolar | FM.180 |
| 713 | 22.7 / toplam ve ortalama skor | FM.177 |
| 716 | Ek 1 / derecelendirme ölçeği | Nihai Çalışma planından |
| 720 | Ek 2 / su analizi | Yüklenmiş analiz raporundan gelecek |
| 722 | Ek 3 / yem analizi | Yüklenmiş analiz raporundan gelecek |
| 724 | Ek 3 / yem analizi devam | Yüklenmiş analiz raporundan çekecek |
| 726 | Ek 3 / yem analizi devam | Yüklenmiş analiz raporundan gelecek |
| 728 | Ek 3 / yem analizi devam | Yüklenmiş analiz raporundan gelecek |
| 730 | Ek 3 / yem analizi devam | Yüklenmiş analiz raporundan gelecek |
| 732 | Ek 4 / GLP sertifikası | Yüklenmiş olan sertifikadan gelecek |
| 734 | Ek 4 / GLP sertifikası devam | Yüklenmiş olan sertifikadan gelecek |
