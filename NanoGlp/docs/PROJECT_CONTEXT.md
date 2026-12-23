# Proje bağlamı ve kabul planı

Son güncelleme: 17.11.2026 (Europe/Istanbul).
İncelenen uygulama tabanı: PR #18 `3313b6092e1348836acab249a3f473975c166f57`; bu dalın ek değişiklikleri Bölüm 12 altında. GitHub main `46c2dff9211f287c6b1cb19fb80614a9b54afabc`.
Bu belge ürün kararlarını, açık soruları ve doğrulama planını tutar. Planlanan bir özellik mevcut özellik olarak raporlanmaz. Uygulama ilerledikçe bu kayıt güncellenir; doğrulama kanıtı için tam commit ve test çıktısı belirtilir.

## 14 Aralık 2026 · Ham veri ekranı

Akut ve sensitizasyon dijital girişleri ile tarama karşılaştırması GLP Çalışmaları → Ham Veriler ekranına taşındı. Çalışmanın değişmeyen iç kodu ilgili numune kaydını belirler. Akut çalışma dosyaları Çalışma Belgeleri sekmesinde açılır. Numune Takip çekmecesi bağlı çalışma kartına yönlendirir. Akut için çalışma açılmadan da destek belgesi yüklenebilir.

İzole ortamda 116 arayüz testi, üç akut ve beş FM.092 API testi geçti. Vite derlendi. Dört sentetik çalışma içeren önizlemede her iki çalışma için numune bağlantısı HTTP üzerinden doğrulandı. Gerçek el yazısı OCR kabulü, doğrulayan kişi ve rapora aktarım, plan ve rapor çıktılarının kaynakla karşılaştırılması açık. Önceki bölümdeki Numune Takip ekran tarifleri ilk uygulama sürümüne aittir.

## 14 Aralık 2026 protokol iş sırası

- Sensitizasyon (GPMT) ilk sırada. Belge incelemesi geçerli etik kurul nüshası, faz takvimi, Word şablonları ve onay akışı için teyit maddelerini belirledi. Referans çalışmanın FM.092 eşlemesi altı kaynak sayfası ve Final Report üzerinden doğrulandı. PDF sayfaları 1–3 apolar (Tablo 10), 4–6 polar (Tablo 9). Grup ve hayvan kimliği her sayfadan alınır. Takvim ve belge üretimi mevcut hazırlık durumuna bağlı.
- FM.092 için personel ilk challenge skorlarını bağımsız dijital formda kaydeder. PDF yükleme ve sayfa bazlı el yazısı OCR ayrı işlemlerdir. Sistem dijital değeri ve özgün OCR değerini çalışma, grup, hayvan, 24/48 saat ve sol/sağ alanına göre karşılaştırır. Sonuç eşleşme, fark, eksik kayıt, okunamayan alan veya kimlik uyuşmazlığı olarak gösterilir. Eşleşme otomatik ikinci kişi onayı sayılmaz. Kaynak değiştirilse bile dijital giriş ve gerekçeli değişiklik geçmişi korunur.
- Numune Takip → Çalışma Bilgileri → FM.092 bölümünde tek kaynak PDF yüklenir. Yetkili kullanıcı sayfayı görüntüler, isteğe bağlı OCR önerisini inceler ve FM.092 ile EX.001 üzerinden grup ve hayvan kimliğini kontrol eder. İlk challenge için 24 ve 48 saatlik sol/sağ skorlar kaynak sayfaya bağlı taslak Tablo 9 veya 10'a aktarılır. Resmî çalışma kodu eşleşmesi gerekir. Eksik skorlar boş kalır. Sayfa düzeltmeleri ve kaynak değişimleri kullanıcı, gerekçe ve önceki değerlerle kaydedilir.
- İzole yerel kabul denemesinde referans PDF'nin altı sayfası açıldı. Kaynaktan elle kontrol edilen 30 satır, Tablo 9 ve 10'a on beşer satır olarak aktarıldı. Gerçek OCR sağlayıcısıyla el yazısı doğruluk denemesi bekliyor. İlk aşamada altı protokol testi geçti. Bağımsız dijital giriş eklendikten sonra beş FM.092 API testi ve 115 arayüz testi geçti. Üretim derlemesi tamamlandı. Takvim ve resmî rapor üretimi hazırlık aşamasında.
- Akut Sistemik Toksisite (ISO 10993-11) Numune Takip ekranına eklendi. GLP2026-050 referans paketindeki 13 dosyanın FM.091 ve FM.083 kopyaları içerik olarak aynı. Bölüm 22.1 için FM.090, 22.2–22.4 için FM.091, 22.5 için FM.084 kullanılır. Personelin dijital değerleri, çalışma kodu okunan PDF sayfasının özgün OCR değerleriyle karşılaştırılır. Plan, takvim, rapor, EX.001, FM.083, FM.024, FM.225 ve etik kurul belgesi aynı çalışmanın ayrı belge alanlarında tutulur.
- GLP2026-050 taslak raporunun özet tablolarında 21–40, bireysel tablolarda 1–20 numaraları kullanılır. EX.001 üzerinde çalışma içi numara ve hayvan kimliği ayrı sütunlardır. FM.091 üzerinde yalnızca gün belirtilen bir gözlemden iki ayrı zaman noktasına sonuç üretilmez. Referans takvimindeki deney başlangıcı 01.10.2026, uygulama 06.10.2026 ve deney bitişi 09.10.2026. Referans tarihler ve uygulama yolu başka çalışmalara varsayılan olarak aktarılmaz. Otomatik operasyonel plan ve Word raporu kapsamı ayrıca doğrulanacak. Kullanıcı, protokollerin ekran kabul denemelerini geliştirmeler bittikten sonra birlikte yapmak istiyor.
- Akut kapsamı için üç API testi, altı protokol testi, beş sensitizasyon API testi ve 116 arayüz testi geçti. İzole dosya kontrolünde 13 kaynak dosya 11 ayrı belge alanında kabul edildi ve indirilen içerikler orijinalleriyle birebir eşleşti. Gerçek OCR doğruluğu ve kullanıcı kabul testi bekliyor.
- İn Vitro Sitotoksisite (MTT) için laboratuvar dönüşü bekleniyor.
- Yerel kaynak tabanı `6a21286c1b4be081c9d6d9cf6117789372b939cd`, GitHub yayın tabanı `daedf2889267a28e46717daa9d90a2e7bc51e0c8`. Bu iki taban aynı dosya ağacına sahip. Odaklı protokol kontrolü Sensitizasyon teyit alanlarını ve Akut, MTT ve İntrakütanöz durumlarını ayrı doğruladı. İzole SQLite ortamında `test_protocol_registry_and_routing.py` dosyasındaki altı test geçti.

## 1. Kullanıcının doğruladığı ana akış

1. Sponsor agreement, sample request form ve atama yazısı çalışmaya yüklenir.
2. Study starting date Anoop tarafından girilir. Sistem başlangıcı kendisi seçmez.
3. Sistem bu başlangıç ve doğrulanmış test/protokol kurallarıyla Study Schedule ve Study Plan üretir.
4. Deney yürütülürken ölçüm ve gözlemler kağıda kaydedilir; taranmış raw data dosyaları ilgili çalışmada birikir.
5. AI bu taramaları okuyarak rapor alanları için veri çıkarır. Okunamayan alanlar tahminle tamamlanmaz; doğrulama gerektirir.
6. Doğrulanmış verilerden Draft Report hazırlanır.
7. Müşteri ilgili taslağı onayladığında Final Report hazırlanır.

Kağıt/tarama akışı esastır. Her ölçümü personelin ayrıca çevrimiçi girmesi veya bir LIMS kurulması bu kararın parçası değildir.
Planlama motoru protokol ofsetlerini ve bitişi hesaplamaya devam eder; elle bitiş tarihi girişi yeni planın ön şartı değildir.
17.11.2026 kullanıcı kararı: elle girilecek tarih **deney başlangıcıdır**. Resmi Study Initiation, deney/aklimatizasyon başlangıcı ve uygulama günü ayrı alanlardır; eşit varsayılmaz. İç motor Gün 0 etiketi ile belge Gün 0 gösterimi ayrı tutulmalıdır.
Kısıtlar/çakışmalar başlangıcı otomatik değiştirme gerekçesi değildir; sorun ve alternatif kullanıcıya sunulur.

## 2. Mevcut uygulama: doğrulanmış durum ve eksikler

| Parça | İncelenen tabandaki durum |
| --- | --- |
| Belge saklama ve Vision çıkarımı | Mevcut; dosya hash'i, çalışma/dossier ilişkisi ve sponsor/ürün/lot gibi hazırlık alanları bulunuyor. Gerçek sample request form eşlemesi ayrıca doğrulanmalı. |
| Tarih girişi | Planlama formunda Gün 0 girişi var. Ancak numune planlama, toplu takvimleme ve bazı Word indirme yollarında otomatik başlangıç seçimi; kısıtlama halinde otomatik öteleme bulunuyor. Yeni kuralla uyumlu hale getirilecek. |
| Başlangıç yetkisi | EXECUTIVE planlama yazımında engelleniyor. Anoop'un gerçek hesabı/rolü bu incelemede kontrol edilmedi. Gerekirse yalnız ilgili işlem için uygun yetki tasarlanacak; bütün rolün yetkileri topluca açılmayacak. |
| Study Schedule | Tekil çalışma takvimi/API'si ve Study Plan içi schedule tablosu var. Günlük/haftalık operasyon XLSX'i ayrı çıktıdır; kurumsal tam çalışma Study Schedule çıktısı ayrıca doğrulanacak/tamamlanacak. |
| Study Plan | DOCX üretimi var. Ana Word şablonu ve protokol uyarlamaları mevcut; Anoop'un belge/alan bazında kabulü henüz bu yeni akış için alınmadı. |
| Raw data | Genel dosya yükleme var; hayvan/ölçüm/zaman/birim bazlı çıkarım, kontrol ve rapor besleme akışı yok. |
| Draft/Final Report | Gönderim işaretleri ve iç rol onayları var; gerçek deney sonuçlarından Draft/Final rapor üreten servis/çıktı akışı bulunmuyor. |
| Müşteri onayı | İlgili Draft Report sürümüne bağlı müşteri onayı/final serbest bırakma mekanizması henüz yok. İç CY/KG/TBY imzaları bunun yerine sayılmaz. |

Somut inceleme noktaları:
- `backend/app/services/sample_service.py`: `plan_sample`.
- `backend/app/api/v1/endpoints/samples.py`: isteğe bağlı `PlanIn.start_date` ve Study yokken planlama başlatabilen DOCX yolu.
- `backend/app/services/scheduling_engine.py`: `schedule_new_study` içindeki `apply_restriction_shift`.
- `backend/app/services/study_plan_docx.py`: `Study Initiation Date` ve `Experiment Start Date` aynı Gün 0'a bağlanıyor. Tarih anlamları netleşince birlikte düzeltilecek.
- `backend/app/services/document_parser.py`: örnek çalışma kodları/dosya adları ve belirli ürün/lot öncelikleri genel belge girişinden ayrılmalı. Mevcut JSON şeması ham ölçümleri içermiyor.
- PDF Vision ilk altı sayfayı görsel işler; kalan sayfalarda yalnız gömülü metin kullanılır. Çok sayfalı taranmış raw data bu yolla eksiksiz işlenmiş sayılamaz.
- `frontend/src/pages/Upload.jsx`: örneğe özel kişi adı dönüşümü var; gerçek atama kararının yerine kullanılmamalı.

Bu liste bütün uygulamayı yeniden yazma veya ilgisiz modülleri genişletme görevi değildir.

## 3. Numune ve çalışma takip ekranı

Öneri: Mevcut ekran korunsun; çalışma listesi, çalışma dosyası, belgeler ve çıktılar için giriş noktası olarak kullanılsın.
Ekranın kaldırılması veya yeniden tasarlanması bu belgeyle yapılmış değildir.
Ana kullanıcı yolunun belgeler -> başlangıç -> Schedule/Plan -> raw data -> Draft -> müşteri onayı -> Final olması hedeflenir.
Numune & Çalışma Takip ekranının Excel/CSV içe ve dışa aktarma işlemleri kaldırıldı. Mevcut numune kayıtlarının görünürlüğü korunur.
Hayvan siparişi/kabulü, ödeme ve benzeri mevcut alanlar gerekli oldukları yerlerde korunabilir; rapor üretiminin önüne ilgisiz yeni zorunlu girişler eklenmez.

## 4. Cevap bekleyen sorular

| Kimden | Soru | Etkisi |
| --- | --- | --- |
| Kullanıcı / 17.11.2026 | Yanıtlandı: girilen tarih deney başlangıcıdır. Resmi çalışma başlangıcı ve uygulama günü ayrı kalır. | Deney başlangıcı zorunlu; protokol ofsetleri ayrıca doğrulanır. |
| Anoop | İlk pilot hangi tek test türü/versiyonu olacak? Aynı çalışmanın mevcut Schedule, Plan, ham veri ve raporları referans olarak kullanılabilir mi? | İlk uçtan uca testin kapsamı ve doğru sonuçları. |
| Anoop / raporu hazırlayan kişi | Raw data formundaki hangi alan hangi rapor alanına taşınır; hangi hesaplama/skorlama kuralları kullanılır; okunamayan/eksik kayıt kime gider? | Ölçüm şeması, hesaplamalar ve insan kontrolü. |
| Anoop / QA | Draft müşteriye gitmeden kim kontrol eder? Müşteri onayı nasıl belgelenir; değişen taslak yeniden onaylanır mı; Final'i kim serbest bırakır? | Taslak sürümü, müşteri onayı ve iç onay ayrımı. |
| Kullanıcı / Anoop | Anoop'un sistemde kullanacağı hesap ve rol hangisi? | Başlangıç belirleme yetkisinin doğru yere verilmesi. |

Yanıtlar kişi, tarih ve dayanakla aşağıdaki karar günlüğüne eklenir; cevaplanmamış soru için geliştirici kendi protokol kuralını icat etmez.

## 5. Tek çalışmaya ait referans belge paketi

Yeni bir müşteri çalışması gerekmez. Önceden tamamlanmış bir çalışma kullanılabilir.
Elimizdeki dosyalar önce listelenir; aynı dosyaları yeniden hazırlama/yükleme istenmez. Dosya konumu ve erişilebilirliği doğrulanmayan belge var sayılmaz.

Gerekli set:
- Sponsor agreement, gerçek sample request form ve atama yazısı.
- Anoop'un bu çalışma için belirlediği başlangıç tarihi ve tarihin anlamı.
- İnsan tarafından hazırlanmış referans Study Schedule ve Study Plan.
- Aynı çalışmanın raw data taramaları; ilk küçük pilot için tek ölçüm/gözlem formu yeterlidir, bütün süreç kabulü için ilgili tam set gerekir.
- Aynı çalışmanın referans Draft Report'u ve varsa Final Report'u.
- Kullanılan boş/ana Schedule, Plan ve rapor şablonları; referans dosyalardan şablon yeterince çıkarılabiliyorsa yeniden belge üretimi istenmez.
- Müşteri onayının nasıl kaydedildiğine ilişkin örnek veya süreç açıklaması; yeni gerçek müşteri onayı oluşturulmaz.

Envanterde belge rolü, çalışma kodu, yerel/izinli dosya konumu, SHA-256 ve varsa sürüm/form kodu tutulur.
Hassas taramalar, müşteri belgeleri, API anahtarları, gerçek DB ve uploads bu dokümantasyon görevi için Git'e eklenmez.
Mevcut repoda bulunan dosyalar bu kararla silinmez veya topluca yeniden yüklenmez.

## 6. Uygulama ve kabul sırası

### A. Belgeler + manuel başlangıç -> Schedule / Plan

- Başlangıç boşken yeni operasyonel plan üretilememesi.
- Anoop'un belirlediği başlangıcın sistem tarafından değiştirilmemesi; engellerin kullanıcıya gösterilmesi.
- Doğru sözleşme/form/atama bilgilerinin doğru çalışmaya taşınması; başka çalışma/örnek veri sızıntısı olmaması.
- Protokol sürümü ve adım ofsetleriyle tarihler/saatlerin beklenen referansa uyması.
- Başlangıç, deney başlangıcı ve bitişin Schedule ile Plan'da tutarlı olması.
- Study Schedule'ın istenen bağımsız dosya biçiminde; Study Plan'ın mevcut kurumsal biçimde üretimi.
- Mevcut yürütülmüş/onaylanmış çalışmanın planı veya gerçekleşmesinin bu testle değişmemesi.
- Bitişin motor tarafından hesaplanması; örnek Excel bitiş tarihinin planı belirlememesi.

### B. Raw data -> doğrulanmış veriler -> Draft Report

Önce tek test türü ve tek form, ardından aynı çalışmanın tam raw data paketi:
- Her ölçümde çalışma/hayvan veya numune kimliği, zaman, ölçüm türü, değer ve birim doğru olmalı.
- Çıkarılan bilgi kaynak dosya ve sayfaya geri izlenebilmeli; belirsiz değer kontrol beklemeli.
- Çok sayfalı taramada hiçbir sayfa sessizce atlanmamalı.
- Tekrar yükleme/yeniden işleme aynı ölçümü ikinci kez toplamamalı.
- Düzeltme ve ek dosya önceki doğrulanmış sonucu sessizce ezmemeli.
- Önce alan çıkarımı ve hesaplama sayısal olarak, ardından gerçek üretilen rapor tabloları ve metni referansla karşılaştırılmalı.
- Protokol hesapları/skorları doğrulanmış kurallarla yapılmalı; LLM'in serbest hesaplaması doğru sonuç kanıtı sayılmamalı.
- Raw data yükleme onaylı Study Plan'ı veya planlanan saatleri değiştirmemeli.

### C. Müşteri onayı -> Final Report

- Taslak rapor sürümü ve o sürüme ait onay kaydı belli olmalı.
- Eksik müşteri onayıyla Final üretimi/serbest bırakma kurala uygun şekilde engellenmeli.
- Final onaylanan taslağın verilerine dayanmalı; içerik değişikliğinde onay geçerliliği açık olmalı.
- Mevcut iç kontrol/imza adımları müşteri onayıyla karıştırılmamalı.
- Ayrı müşteri portalı, otomatik e-posta veya otomatik imza bu ilk kabulün şartı değildir.

Her aşamanın kabulünde gerçek üretilmiş çıktı Anoop/ilgili sorumlu tarafından incelenir.
Python/Node testlerinin geçmesi bilimsel içerik ve el yazısı doğruluğunun tek başına onayı değildir.
Kritik sayısal/tarih/kimlik farkları düzeltilmeden aşama kabul edildi denmez.

## 7. Test ortamı ve kanıt kuralları

- Geçici SQLite, geçici uploads ve test kullanıcıları kullanılır. Mevcut `nanolab_glp.db`, uploads ve gerçek kullanıcılar üzerinde test yapılmaz.
- Gerçek AI belge denemeleri onaylı örnek dosya/kopyalarla yapılır; izinli API anahtarı sadece uygun ortam yapılandırmasında tutulur, loga veya Git'e yazılmaz.
- AI'ı taklit eden regresyon testi ile gerçek OCR/alan çıkarımı ayrı raporlanır.
- İncelenen 137 backend, 72 frontend, 262 motor ve 68 güvenlik kontrolüne ilişkin önceki QA kanıtı `220e34dbbdbbac3ad68479c4c6eeb186eef2c252` commit'indeki `NanoGlp/qa_verification/outputs/` altındadır. Bu, yeni raw data/raporlama akışının kabul edildiği anlamına gelmez.
- 11.11.2026 incelemesinde uygulama testleri yeniden çalıştırılmadı; yerel komut ortamı sandbox kilidi nedeniyle açılamadı. GitHub kaynak kodu ve önceki ham QA çıktıları incelendi.
- Son görülen sunucu sürümü `cdd5bb75e3df761a27467f5ce6896223048c1ead`; güncel sunucu durumu bu incelemede doğrulanmadı.
- Son doğrulanan sunucu çıktısında OpenAI API anahtarı tanımlı değildi. Sonradan eklenip eklenmediği bilinmiyor; AI pilotundan önce anahtarın değeri paylaşılmadan uygunluğu kontrol edilmeli.
- Her koşuda tam kod SHA, test komutu, fixture sürümü/hash'i, geçen/başarısız/atlanan/çalıştırılmayan durum, çıktı konumu ve kalan sapmalar kaydedilir.
- Test yapılmadıysa geçmiş gibi yazılmaz. Merge, sunucu güncelleme ve deploy birbirinden ayrı işlemlerdir.

## 8. Korunacak önceki kararlar

- Study Status Excel tarihsel bir referanstır. Uygulama bu dosyayı yükleyerek çalışma, kullanıcı veya takvim güncellemez.
- 03.11.2026 tarihsel Excel sınırı korunur. Geçmiş çalışmaların görünürlüğü/arşivi hakkında yeni karar verilmemiştir.
- Gerçekleşme saatleri, ölçümler, imzalar ve onaylar uydurulmaz.
- Mevcut belge izolasyonu, atomik geri alma ve yürütülmüş çalışma yeniden planlama korumaları korunur.
- Yeni raw data/report işi SD biyolojik revizyon akışını yeniden tasarlama görevi değildir.
- Pilot bitmeden ilave operasyon özellikleri veya geniş ekran tasarımı kapsamı açılmaz.

## 9. Devam ederken güncelleme düzeni

Bu belgeye her anlamlı değişiklikte kısa bir kayıt eklenir:
- Karar: ne değişti, neden, kim/tarih, yerine geçtiği eski karar.
- Uygulama: PR ve tam commit, değişen ana davranış.
- Doğrulama: gerçek komut, sonuç, kaynak/çıktı konumu, inceleyen kişi.
- Açık iş: yalnız sonraki somut adım ve gerekli karar/belge.
Ayrıntılı ham loglar yerine buradan ilgili kanıta bağlantı verilir. Sırf aynı bilgiyi tekrarlamak için yeni rapor dosyaları açılmaz.

| Tarih | Kayıt | Durum |
| --- | --- | --- |
| 11.11.2026 | Kullanıcı yeni akışı açıkladı: üç giriş belgesi + Anoop başlangıcı -> Schedule/Plan -> taranmış raw data -> Draft -> müşteri onayı -> Final. | Ürün akışı doğrulandı; tarih anlamı ve pilot referansları açık. |
| 11.11.2026 | Uygulama tabanı ve eksikler kaynak koddan incelendi. Kullanıcı kalıcı kayıt ve gerçek çıktı kabul testleriyle ilerlemeyi istedi. | Dokümantasyon oluşturuldu; uygulama kodu, canlı DB ve sunucu değiştirilmedi. |
| 16.11.2026 | Kullanıcı izniyle yerel pilot ortamı (`C:\Users\Lenovo\Desktop\NanoGlp`) tutarlı SQLite + `uploads` yedeği alınarak eski çalışma/belge verilerinden temizlendi; normal açılışta demo numune tohumlaması kapatıldı (`SEED_DEMO_SAMPLES=False`). | Yerel pilot ortamı boş çalışma verisiyle hazır; sunucuya dokunulmadı. |
| 17.11.2026 | Normal pilot klasörü (`DOSSIER-DEFAULT` — `Varsayılan Çalışma Klasörü`) eski `DOSSIER-ELISA-2026` demo kurallarından ayrıldı (`002e69a6e477ca939ea8df98610cb83549add27c`): belgede olmayan `GLP2026-024/026/031/034` kodlarının eklenmesi, `IMG_20261027_` dosya adı filtresi ve örnek ürün/lot öncelik kaydırması kaldırıldı. | PR #18 (`fix/clean-pilot-startup`) güncellendi; yerel DB/kullanıcılar/ayarlar ve sunucu değiştirilmedi. |

## 10. Referans rapor incelemesi — 16.11.2026

Kullanıcının Anoop'tan aldığı, sonuçları doldurulmuş 36 sayfalık intrakütanöz reaktivite Draft Study Report örneği metin olarak incelendi. Özgün müşteri belgesi, kişisel iletişim bilgileri ve taramalar Git'e eklenmedi. Bu inceleme uygulama veya gerçek AI çıkarımı testi değildir.

- Belge, raw data giriş formu veya Study Plan değil; hazırlık belgeleri, onaylı plan, gerçekleşen deney kayıtları, hesaplamalar, QA/kurum kayıtları ve eklerin birleştiği hedef rapor örneğidir.
- Kaynak eşlemesi: sponsor/ürün/lot/atama -> başlangıç belgeleri ve doğrulanmış çalışma bilgileri; yöntem -> ilgili onaylı protokol/SOP; gerçekleşen tarihler, hayvan kimlikleri/ağırlıkları, gözlemler, ekstraksiyon/uygulama kayıtları ve reaksiyon skorları -> ilgili raw data; özet tablolar -> doğrulanmış veriler ve hesaplar; QA denetim/imza tarihleri ve amendment/deviation -> gerçek onay/denetim/değişiklik kayıtları; su/yem analizleri ve sertifikalar -> ilgili geçerli ek belgeler.
- Rapor Bölüm 22.1–22.7 (s.22–27) ilk raw data alan eşlemesi ve çıktı kabulü için somut referans veriyor. Hesap yöntemi Bölüm 11.5 ve 15'te anlatılıyor; uygulamaya alınmadan Anoop/ilgili sorumlu tarafından doğrulanacak.
- Bölüm 4 (s.11) resmi çalışma başlangıcı, deney/aklimatizasyon başlangıcı, uygulama, deney bitişi ve çalışma tamamlanmasını ayrı gösteriyor. 17.11.2026'da kullanıcı girdinin deney başlangıcı olduğunu netleştirdi; tüm tarihler tek Gün 0'a bağlanmaz. Raporun gerçekleşen tarihleri planlanan tarihlerden otomatik kopyalanmaz.
- Kaynak belgedeki kontrol noktaları: aklimatizasyon süresiyle tarih/gün tablosu arasındaki fark; ağırlık aralığındaki birim/sayı yazımı; dosya adı/üst-altbilgideki taslak ve nüsha açıklamaları. Bunlar bilimsel hata veya geçerli protokol değişikliği olarak varsayılmadan kaynak raw data ve sorumlu kişiyle doğrulanacak.
- Örnekteki sonuçlar başka çalışmalara varsayılan olarak taşınmaz. Yalnız sıfır skorlu örneği geçmek hesap doğruluğuna yetmez; ayrı sentetik testlerle sıfır olmayan ve eksik/okunaksız değerler de sınanır.
- Sonuç/yorum metni veriyle tutarlı oluşturulmalı; yokluk/boşluk sıfır, normal, sapma yok veya kabul edildi diye doldurulmaz. İmzalar, QA denetimi veya müşteri onayı belge metninden gerçekleşmiş sayılmaz.
- Metin 36 sayfanın tamamı için okundu. Görsel okuma isteğinde bazı sayfalar yalnız metin döndü; eklerde gömülü görseller bulunduğu görüldü, ancak özgün Word yerleşimi ve bu eklerin görsel içeriği tam doğrulanmadı.
- Sıradaki somut ihtiyaç: aynı çalışmanın onaylı Study Plan/Schedule'ı ve ilgili raw data taramalarını bu raporla eşleştirmek; belgenin hedef şablon/referans olarak kullanılmasını ve tarih/süre farklarını Anoop'a teyit ettirmek. Bu tek belgenin gelişi tüm kaynak paketin tamamlandığı veya rapor üreticisinin uygulandığı anlamına gelmez.

## 11. Temiz yerel pilot başlangıcı ve yedek/geri dönüş kaydı — 16.11.2026

- **Karar:** Toplanacak 2–3 çalışmanın belgeleriyle yapılacak pilot öncesinde, yalnız aktif yerel çalışma ortamında (`C:\Users\Lenovo\Desktop\NanoGlp`) Excel'den aktarılmış eski çalışmaların ve önceki belge denemelerinin yedeklenerek sıfırlanmasına açık kullanıcı izni verildi (16.11.2026). Uzak sunucuya veya başka klasörlerdeki veritabanlarına dokunulmadı.
- **Yedek ve bütünlük doğrulaması (işlem öncesi):**
  - Yedek dizini (Git'e eklenmez): `C:\Users\Lenovo\Desktop\NanoGlp\backups\pre_pilot_clean_20261116_113600\`
  - SQLite yedeği (`sqlite3.Connection.backup()` online yedekleme API'si ile WAL dahil tutarlı alındı): `nanolab_glp_20261116_113600.db` (`6.234.112` bayt, SHA-256: `18c15ed3af2e8f1086c59e12db9097e3a244b2b8d89d3d2042848cee93438638`, `PRAGMA integrity_check: ok`, `PRAGMA foreign_key_check: 0`).
  - Uploads arşivi: `uploads_20261116_113600.zip` (`18` PDF dosyası, `14.787.374` bayt, SHA-256: `8b104c1035eeb7ab48a519fdbc98b47255280256b269a1884a9b3f44292bc40c`, `zipfile.testzip()` doğrulandı).
  - Manifest: `backup_manifest_20261116_113600.json`.
  - **Geri dönüş (rollback) adımları:** Uygulama durdurulur -> `C:\Users\Lenovo\Desktop\NanoGlp\backend\nanolab_glp.db` (`-wal` ve `-shm` varsa silinerek) yedekteki `nanolab_glp_20261116_113600.db` dosyasından `sqlite3.Connection.backup()` veya dosya kopyasıyla geri yüklenir -> `uploads_20261116_113600.zip` içeriği `C:\Users\Lenovo\Desktop\NanoGlp\backend\uploads\` dizinine açılır -> `PRAGMA integrity_check` ve tablo sayıları (`sample_records=93`, `studies=93`, `study_steps=272`, `study_step_assignees=328`, `conflicts=6542`, `documents=17`) doğrulanır.
- **Temizlenen ve korunan yerel veriler (`C:\Users\Lenovo\Desktop\NanoGlp\backend\nanolab_glp.db` & `uploads`):**
  - Sıfırlanan çalışma/belge verileri (önce -> sonra): `sample_records: 93 -> 0`, `studies: 93 -> 0`, `study_steps: 272 -> 0`, `study_step_assignees: 328 -> 0`, `conflicts: 6542 -> 0`, `documents: 17 -> 0`, çalışma/belge `audit_logs` kayıtları: `305 -> 0`, aktif `backend/uploads` dosyaları: `18 -> 0`.
  - Korunan sistem/kullanıcı verileri (önce -> sonra): `users: 22 -> 22` (tüm kullanıcı hesapları, bcrypt parola hash'leri, roller, aktiflik durumları ve iletişim bilgileri korundu), `role_permissions: 13 -> 13`, `system_calibrations: 66 -> 66`, `equipment: 3 -> 3` (`EQ-WB-001`, `EQ-INC-001`, `EQ-OVN-001`), `animal_room_capacities: 4 -> 4` (`RABBIT_ROOM`, `RAT_ROOM`, `GUINEA_PIG_ROOM`, `MOUSE_ROOM`), sistem/kullanıcı/rol `audit_logs` kayıtları: `68 -> 68`, `backend/.env` yapılandırması.
- **Uygulama değişiklikleri (`fix/clean-pilot-startup` dalı, PR #18, commitler: `7baa59a417bc8cb03e42731f96f00c3151a44186` ve `002e69a6e477ca939ea8df98610cb83549add27c`):**
  - `backend/app/config.py`: `SEED_DEMO_SAMPLES: bool = False` (varsayılan kapalı) eklendi.
  - `backend/app/services/sample_service.py`: Kullanıcı/yetki başlatma (`seed_sample_tracking_users`) ile örnek çalışma ekleme (`seed_demo_samples`) birbirinden ayrıldı; `compute_next_study_codes` ve `build_summary` boş veritabanında `82`/`11` yerine `0`'dan başlayarak `GLP2026-001` ve `NGLP-2026-001` döndürecek şekilde güncellendi.
  - `backend/app/main.py`: Başlangıçtaki `_ensure_sqlite_columns()` içinde `seed_sample_tracking(db, include_samples=settings.SEED_DEMO_SAMPLES)` çağrılarak normal açılışta örnek numune/çalışma eklenmesi engellendi; `documents` tablosundaki mevcut kayıtların `dossier_key`/`dossier_label` ilişkilerini başlangıçta değiştiren `UPDATE documents` sorgusu kaldırıldı.
  - `backend/app/api/v1/endpoints/documents.py`, `backend/app/models/document.py`, `frontend/src/pages/Upload.jsx` ve `backend/app/services/document_parser.py` (`aggregate_dossier`, `suggest_template`):
    - Varsayılan çalışma klasörü anahtarı `DOSSIER-ELISA-2026` yerine `DOSSIER-DEFAULT` (`Varsayılan Çalışma Klasörü`) yapıldı.
    - `aggregate_dossier` içinde belgede bulunmayan `GLP2026-024/026/031/034` kodlarını kendiliğinden ekleyen ve belge test türünü örnek verisiyle ezen `CANONICAL_STUDY_CODE_MAPPINGS` bloğu kaldırıldı; `suggest_template` içinde belgenin kendi `test_type`/`guideline` bilgisi önceliklendirildi ve `ISO 10993-6` (`implant`) eşlemesi eklendi.
    - `IMG_20261027_` ile başlamayan diğer kaynak belgeleri dışlayan dosya adı filtresi kaldırıldı.
    - Örneğe özel ürün/lot metinlerine (`hyaluronik asit`, `30 mg/ml`, `edc-no-230586`) verilen `-10` öncelik bonusu ve `merken aqua` dışlaması kaldırılarak alan seçiminin yalnız `FIELD_CATEGORY_PRIORITY` belge kategorisi önceliğine göre çalışması sağlandı.
  - `frontend/src/pages/Dashboard.jsx`, `SampleTracking.jsx`, `Upload.jsx`: Boş durumda eski Excel'den kalan sabit yedek sayılar (`11`, `22`, `17`, `93`, `GLP2026-083`, `NGLP-2026-012`, `15 PDF`) kaldırılarak gerçek boş durum (`0` ve `GLP2026-001` / `Varsayılan Çalışma Klasörü`) gösterilmesi sağlandı.
- **Doğrulama (17.11.2026, geçici DB/uploads üzerinde, kod commit: `002e69a6e477ca939ea8df98610cb83549add27c`):**
  - `python tests/test_clean_pilot_startup.py -v`: `6/6 PASS` (`6.31s` — boş başlangıç, yeniden başlatma, tek çalışmalı belgede yalnız kaynak kodun dönmesi ve mevcut klasör bağlarının korunması, `IMG_20261027_` + normal adlı TIIS birleşiminde lot korunumu, örnek ürün/lot metninin `TIIS_FORM` kaynak önceliğini ezememesi).
  - `python -m unittest tests/test_clean_pilot_startup.py tests/test_docx_isolation.py tests/test_personnel_contact.py -v`: `20/20 PASS`.
  - `python tests/verify_engine.py`: `262/262 PASS`.
  - `python ../deploy_check.py`: `68/68 PASS`.
  - `npm.cmd run build` ve `node --test tests/*.test.mjs`: `73/73 PASS` (`2.32s`), `frontend/dist` derlemesi başarılı (`6.30s`).
  - *Bu turda çalıştırılmayanlar:* Belge/klasör değişikliğinden etkilenmeyen diğer backend birim test modülleri (`test_excel_updates.py`, `test_scheduling_engine_fixes.py`, `test_user_activity.py`, `test_email_identity.py` vb. — önceki `7baa59a` koşusunda `140/140 PASS`) bu odaklı turda yeniden koşulmadı.
- **Sonraki somut adım:** Gelecek 2–3 pilot çalışmanın belgeleri (Sponsor Agreement, Sample Request Form / TIIS, SD atama yazısı) ve Anoop'un belirlediği başlangıç tarihiyle önce **Schedule / Study Plan**, ardından **Raw Data -> Draft Report** doğrulamasını yapmak.


## 12. Deney başlangıcı ve açıklamalı rapor eşlemesi — 17.11.2026

- Kullanıcı başlangıcın deney başlangıcı olduğunu netleştirdi. Eski referans belgelerindeki kişi isimleri yeni pilot ataması olarak kullanılmayacak; kaynak atama yazısı ve doğrulanmış çalışma kaydıdır.
- Anoop'un Word içindeki 114 alan yorumu gerçek `commentRange` hedefleriyle okundu; müşteri verileri çıkarılarak [REPORT_FIELD_MAPPING.md](REPORT_FIELD_MAPPING.md) içinde tek haritaya kaydedildi. QA ve SD sorumlulukları otomatik veri aktarımından ayrıldı. Bu harita raw-data çıkarımı veya rapor üreticisinin tamamlandığı anlamına gelmez.
- Uygulama tabanı PR #18 HEAD `3313b6092e1348836acab249a3f473975c166f57`; GitHub main halen `46c2dff9211f287c6b1cb19fb80614a9b54afabc`. Bu çalışma ayrı PR olarak PR #18 tabanına hazırlanır; main'e merge/deploy yapılmaz.
- Operasyonel planlamada tarih açık seçilir; Excel/today varsayımı ve ilk-SD seçimi kaldırılır. Kısıtlı başlangıçta yazım öncesi 409 ve alternatif tarih; kullanıcı tarihini kendisi değiştirir. Word indirme çalışma oluşturmaz. Toplu otomatik başlangıç endpoint'i açıklayıcı 409 döner. Tarihsel Excel aktarımı ayrı iç çağrı yolunda önceki davranışını korur.
- Study Plan resmi başlangıç tarihi kayıtlı değilse TBD bırakır; deney başlangıcından türetmez. Normal UI boş tarih ile açılır, kullanıcı seçimi ister. Motorun protokol ofsetleri bu turda değiştirilmedi.
- İlgili eski regresyon fixture'ları, yeni zorunlu giriş davranışına uygun açık tarih verir. Eski toplu-planlama beklentisi artık reddi ve ardından açık tarihli iki tekil planın korunmasını sınar; kaynak/personel ve tarihsel aktarım beklentileri gevşetilmez.
- Açık iş: bağımsız Study Schedule ve protokol ofsetlerinin referansa kabulü; ardından FM.084 için kaynak izli raw-data çıkarımı/kontrolü ve Draft 22.4 üretimi. Müşteri onaylı Final bu aşamaya dahil değildir. Gerçek OCR ve çıktı kabulü henüz yapılmadı.


### Bölüm 12 — doğrulama ve yayın sınırı

- Gerçek kullanıcı DB'si/uploads üzerinde test yapılmadı; kaynak repo ve Desktop uygulamasına değişiklik kopyalanmadı. İzole kaynak kopyası `work/nanoglp-flow-20261117/repo` kullanıldı. Python çalıştırıcısı Codex Primary Runtime 3.12; uygulama bağımlılıkları mevcut 3.12 ortamından salt okunur kullanıldı. Testler geçici SQLite/uploads seçti.
- Taban doğrulaması: `python -m unittest tests.test_clean_pilot_startup tests.test_docx_isolation tests.test_personnel_contact -q`: **22/22 PASS**, 27.130s. Bu PR #18 tabanının koşusudur; yeni değişikliklerin tam regresyonu diye sayılmaz.
- Yeni davranış: `python -m unittest tests.test_manual_experiment_start -q`: **10/10 PASS**, 3.789s. Missing date/SD, indirmede gizli planlama, kısıtlı tarih öncesi atomiklik, kullanıcı tarihi ve hesaplanan bitiş, toplu otomatik tarih engeli, resmi/deney başlangıcı ayrımı sınandı.
- `node --test tests/planning-identity.test.mjs`: **5/5 PASS**. Belge eşleşmesi olmayan, eski personel/handover önerilen, farklı öneri içeren veya hesap kimliği eksik director verisinde ilk kişi seçilmiyor.
- Değişen Python modülleri AST ile; üç React ekranı, kimlik yardımcısı ve iki frontend test dosyası Babel parser ile sözdizimi kontrolünden geçti. Bu, React kullanıcı akışı veya production build yerine sayılmaz.
- Tüm frontend testleri ve `npm run build` denendi; esbuild üst dizin okumasında `Access is denied` ile durdu. **Başarılı sayılmaz.** Yeni React tarih seçimi testi eklendi ama bu ortamda çalıştığı doğrulanamadı.
- Geniş backend hedef paketi başlatıldı; sonucu alınırken otomatik güvenlik incelemesi Visual Studio telemetri hedefine yetkisiz egress ihtimali nedeniyle işlemi reddetti. Bu engel aşılmadı. Son tamamlanma çıktısı olmadan paket PASS sayılmadı.
- `verify_engine.py` ilk koşularda yeni director/tarih zorunluluğunu vermeyen eski fixture'larda durdu. Fixture'lar açık seçim yapacak şekilde güncellendi; eski otomatik başlangıç/ilk SD beklentileri korunmadı. Kısıtlama testi artık 409 + kayıt oluşmaması + alternatif gösterimi + açık seçimin korunmasını sınar. Son koşunun tam sonucu ayrıca kaydedilecek; önceki 262 PASS bu dalın sonucu diye sunulmaz.
- Gerçek AI/OCR çağrısı, el yazısı doğruluk ölçümü, tarayıcı E2E, Docker, deploy_check ve gerçek pilot plan/rapor çıktısı bu turda çalıştırılmadı. Merge/deploy yapılmadı; değişiklikler doğrulama tamamlanana kadar taslak PR olarak tutulur.

- Teslim kaydı: [taslak PR #19](https://github.com/CarlossDignity/nanoglp/pull/19), dal `fix/manual-experiment-start-and-report-map`, uygulama commit'i `38f225b2285d9c16c6f32f2063e08151816059aa`. Taban PR #18 açık olduğundan hedef dal `fix/clean-pilot-startup`; main'e merge ve yerel/sunucu deploy yapılmadı. Eksik geniş regresyon ve frontend derleme kontrolleri tamamlanmadan hazır sayılmaz.

### Bölüm 12 - bağımsız QA sonrası test verisi düzeltmesi (17.11.2026)

- Kullanıcının ilettiği Antigravity QA raporu tam `23d8f5feba146ab9d73c9f1d2d75e3f9a7389c14` üzerinde frontend build, 79 frontend testi, 262 motor kontrolü ve gerçek Chrome'da 3 test / 5 senaryo başarısını bildiriyor. Tam backend koşusu ise 153 testte 151 başarılı, 2 ERROR, 0 atlanan; bu koşu başarılı sayılmaz. Bunlar bağımsız QA raporunun sonuçlarıdır, Codex ortamında yeniden çalıştırılmış gibi sunulmaz.
- İki hata Codex'in izole kaynak kopyasında da aynı iki unittest yöntemiyle tekrar üretildi: `Ran 2 tests in 1.277s; FAILED (errors=2)`. Her iki test SampleRecord üzerinde TFM operatörünü director diye yazıyordu; yeniden planlama testinin Study kaydı ise farklı, geçerli bir SD'ye atanmıştı.
- Yalnız `test_excel_updates.py` ve `test_replan_execution_guard.py` test verileri düzeltildi: işlemi yapan TFM hesabı korunur; atanmış director açıkça aktif SD hesabıdır ve SampleRecord/Study eşleşir. Sonucun aynı SD'yi koruduğu da doğrulanır. Üretim kodu, director doğrulama kuralı, tarih/kapasite/gerçekleşme beklentileri değiştirilmez.
- Düzeltme sonrası `python -B -m unittest tests.test_excel_updates.ExcelUpdates.test_new_plan_is_generated_without_excel_or_an_entered_finish_date tests.test_replan_execution_guard tests.test_manual_experiment_start -v`: **18/18 PASS**, 8.733s; başarısız/atlanan 0. Testler geçici SQLite ve geçici uploads kullanır.
- Ortak Excel test hazırlığı da değiştiğinden `python -B -m unittest tests.test_excel_updates -v` ayrıca başlatıldı. Tamamlanma sonucunu alma işlemi otomatik güvenlik incelemesinde Visual Studio telemetri hedefine olası yetkisiz metadata gönderimi gerekçesiyle reddedildi. İşlem dolaylı yoldan tekrar denenmedi; bu Excel modülü koşusu PASS sayılmaz ve bağımsız QA ortamında tamamlanmalıdır.
- Düzeltme sonrası tam 153 backend paketi, frontend, motor ve Chrome E2E yeniden çalıştırılmış sayılmaz. Bu dar test düzeltmesi otomatik merge/deploy onayı değildir; PR #19, PR #18'e bağımlı kalır. Gerçek DB/uploads ve Desktop uygulaması değiştirilmez. Gerçek pilot plan/rapor ile AI/OCR kabulü halen açık iştir.

### İntrakütanöz uygulama tarihi (18.11.2026)

- Kullanıcı, aynı şablonla planlanan tüm intrakütanöz çalışmalarda uygulamanın deney başlangıcından **5 takvim günü sonra** olduğunu teyit etti. Bu uygulama günü referans Schedule'da Gün 0. Operasyon motorunun ilk adımı ise deney başlangıcını referans alır.
- Yeni planın operasyon ofsetleri 0, 2, 5, 6, 7, 8. Ekstraksiyon ve uygulama arasındaki mevcut 72 saatlik pencere ve uygulama referansına bağlı 24/48/72 saatlik gözlemler korunur. Açıkça seçilen çakışma çözümü, gerekiyorsa ekstraksiyon ve onu izleyen adımları birlikte öteler.
- Değişiklik izole fix/intracutaneous-application-day-five kopyasında hazırlandı. Yerel taban 23d8f5feba146ab9d73c9f1d2d75e3f9a7389c14. GitHub'a doğrudan fetch yapılamadığı için PR #19'un 9f7edab5834914f3fb9e4c5f6b383381b6d3c86d değişiklikleri GitHub'dan alınan yama ile yerel dosyalara uygulandı.
- Kaynak şablonu ve motorun tarih hesabı doğrudan çalıştırıldı. İki başlangıç, 72 saatlik pencere, gözlem aralıkları, Cuma hizalaması ve implant şablonu kontrol edildi. GLP2026-041 için 17.09 başlangıç, 22.09 uygulama ve 25.09 deney bitişi hesaplandı. API regresyonu FastAPI bağımlılığı bu ortamda kurulamadığı için başlamadı. Tam backend paketi ve gerçek belge pilotu açık.
- Sonraki adım izole backend'de tarih/API testini ve geniş regresyonu koşmak, ardından sponsor sözleşmesi eksikliğinde katalog tarihleri doldurulmadan GLP2026-041 Plan/Schedule pilotunu doğrulamak.

### GLP2026-041 kısmi çıktı pilotu (18.11.2026)

- FastAPI/SQLAlchemy bu çalışma ortamında yok ve bağımlılık kurulamadı. PDF alanları doğrulanıp açıkça girildi. Dosya birleştiricisi, planlama motorunun ilk tarih penceresi hesabı ve Word/Excel üreticileri izole olarak çalıştırıldı. Bu koşu OCR, uygulama/API, veritabanı, personel planlaması veya gerçek çalışma onayı testi değildir.
- Yalnızca TIIS ve seçilen direktör atamasıyla doğru çalışma kodu, şablon, lot ve aktif direktör eşleşti. Plan 17.09 başlangıç ve 25.09 deney bitişini üretti. Hesaplanan altı operasyon tarihi referans çizelgeyle eşleşti.
- Çıktı kabulü açık: 22.09 uygulama Word'de G5 ve Excel'de 5 iken referans çizelgede Gün 0. Referanstaki 18, 20 ve 21 Eylül aklimatizasyon gözlemleri kısmi çıktıda yok. Word üreticisi TIIS'teki yüzey/hacim oranı yerine sabit kütle/hacim değeri yazıyor.
- Sponsor sözleşmesi yüklenmedi ve doğrudan Word çıktısında katalog tarihleri görülmedi. Buna rağmen numune takip servisinin sözleşme çözücüsü sözleşmesiz örnekte katalog tarihleri döndürüyor. Pilot kabulünde doğrulanmamış tarihlerin numune takipten taşınmaması ayrıca sınanacak.

### GLP2026-041 çıktı pilotunun tekrar koşusu (18.11.2026)

- Word ve Excel intrakütanöz çıktılarında Gün 0, planlanan uygulama adımından hesaplanıyor. Motorun içindeki gün ofsetleri ve +5 günlük varsayılan takvim aynı. Günlük aklimatizasyon gözlemleri çıktı çizelgesinde saati ve sorumlusu belirlenecek plan satırları olarak bulunuyor.
- Word ekstraksiyon oranını Study kaydından, o alan boşsa aynı çalışmanın belge alanından alıyor. Kaynak yoksa TBD. Yeni belge akışında sponsor bilgisi tek başına sözleşme veya taahhüt tarihi üretmiyor. Mevcut tarihsel Excel içe aktarımının davranışı korundu.
- İzole tekrar koşusunda üretilen Word ve Excel dosyaları yeniden okundu. Referans çizelgedeki dokuz tarihin ve gün etiketlerinin tümü eşleşti. 18, 20 ve 21 Eylül dahil gözlem günleri mevcut. 22 Eylül Gün 0. Word'deki oran bilgi formuyla aynı. Sözleşmesiz, açık sözleşmeli ve tarihsel Excel örnekleri doğrudan servis koduyla ayrıca sınandı.
- Uygulama regresyon modülleri FastAPI/SQLAlchemy eksikliği nedeniyle yüklenemedi. OCR ve gerçek SQLite/API akışı bekliyor. Draft Report için sonraki dar kapsam FM.084 ağırlık tablosu.

### FM.084 → Draft Report 22.4 pilotu (18.11.2026)

- Aynı izole dalda Çalışmalar ekranındaki intrakütanöz kartına FM.084 yüklenecek inceleme akışı eklendi. Uygulama her sayfada çalışma kodunu doğrular, orijinal PDF ve SHA-256 kaydını hazırlık dosyasından ayrı tutar ve aynı çalışmaya aynı dosya tekrar yüklendiğinde önceki okumayı kullanır.
- İnceleme satırı hayvan, ölçüm tarihi, gün, PDF sayfası, ham okuma ve gram değerini gösterir. Her hücre için karar gerekir. Değiştirilen, belirsiz veya hariç bırakılan hücrede gerekçe zorunlu. Dışarıda bırakılan hücre taslakta tire olarak kalır. Word çıktısı yalnızca 22.4 ağırlık tablosudur. Oluşturan kullanıcı, kaynak hash'i ve kararlar denetim izine kaydedilir.
- İki çekirdek test taklit OCR ile geçti. Yerel FM.084 gözle okunarak 9 hücreli veriyle Word üretimi karşılaştırıldı: sekiz hücre dahil edildi, hayvan 03 Gün 0 inceleme için dışarıda tutuldu ve Gün 3 düzeltme notu kaybolmadı. React bileşeni örnek API yanıtıyla yükle, incele ve indir akışında geçti. Canlı OCR çağrısı çalıştırılmadı ve dosya gönderilmedi.
- Kullanıcı kabulü için ayrı test ortamında mevcut Plan/Schedule akışı ve ardından Çalışmalar → FM.084 PDF yükleme → kaynak kontrolü → Word 22.4 indirme işlemleri yapılacak. Yanlış çalışmaya yükleme, aynı PDF'nin tekrarı ve belirsiz hücrenin dışarıda kalması kontrol edilecek. Bu ortamda FastAPI, SQLAlchemy, PyMuPDF ve OCR istemcisi eksik olduğu için tarayıcı/API/veritabanı ve canlı OCR kabulü açık. Başka rapor bölümleri, müşteri onayı ve Final Report bu pilotun kapsamı dışında.

### Mevcut uygulamaya entegrasyon ve API doğrulaması (18.11.2026)

- Hedef CarlossDignity/nanoglp içindeki mevcut Belge Yükleme, Planlama ve Çalışmalar ekranlarıdır. Entegrasyon tabanı PR #19 başı 9f7edab5834914f3fb9e4c5f6b383381b6d3c86d. PR #19'un PR #18 tabanına bağımlılığı sürüyor.
- Mevcut Python 3.12 bağımlılıkları kullanılarak geçici SQLite/uploads üzerinde test_fm084 (2), test_operation_plan_xlsx (9), test_docx_isolation (12), test_excel_updates (31), test_manual_experiment_start (10), test_replan_execution_guard (7), test_scheduling_engine_fixes (tarayıcı dışı 20) ve verify_engine (262) geçti. İki headless tarayıcı senaryosu tamamlanmadı. Frontend derlendi.
- GLP2026-041'in gerçek pilot PDF'leriyle belge yükleme, çalışma planlama, Word/Excel ve FM.084 yükleme/inceleme/Word akışı uygulamanın gerçek API'sinde tamamlandı. Test, doğrulanmış OCR cevaplarını kullandı. Canlı OCR bağlantısı kurulamadı. Otomatik tarayıcı erişimi için yerel adres izin incelemesi erişimi reddetti. Son kullanıcı arayüzü ve canlı OCR kabulü bekliyor.
- Standart kullanımda bir dosyada birden fazla geçerli aday veya ayrı atama belgelerinde birden fazla direktör varsa, mevcut tek değerli sd_resolution birleştirmesi tek adayı erken seçiyor. Kalan entegrasyon işi adayları kaynaklarıyla döndürmek, yalnız tek aktif hesap eşleşmesinde ön seçim yapmak, diğer durumlarda Planlama'da açık seçim istemek ve seçim sonrasında aynı hesabı ilgili kayıtlara uygulamaktır.
- Pilot, geçerli direktör ataması ve mevcut bilgi formuyla yürütülür. Eksik sponsor sözleşmesi bilgileri boş kalır. Kullanıcı kabulü mevcut NanoGLP ekranlarında gerçek belge yükleme ve çıktı alma üzerinden yürütülür. Bu koşu gerçek DB/uploads üzerinde çalışmadı, main'e birleştirme ve sunucuya kurulum yapılmadı.

### PR #19 ve entegrasyon yamasının tam iş akışı entegrasyonu (18.11.2026)

- `Belge Yükleme → Planlama → Çalışmalar` akışı uçtan uca birleştirildi:
  - `document_parser.py` ve `Upload.jsx`/`Planning.jsx`: Okunan her alan ve direktör adayı kaynak belge adı + sayfa numarası (`Sayfa N`) ile gösterilir. Tek geçerli aktif SD eşleşmesinde (`MATCHED`) ön seçim yapılır; iki veya daha fazla farklı direktör adayı bulunduğunda (`MULTIPLE_CANDIDATES`) tüm adaylar kaynak belgeleri ve sayfa numaralarıyla `Planlama` ekranında listelenir ve kullanıcı seçimi zorunlu tutulur.
  - `operation_plan_xlsx.py`, `planning.py`, `Planning.jsx` ve `Studies.jsx`: `view=study` modu ile çalışmanın tüm tarih aralığını ve uygulama gününü `Gün 0` olarak içeren tam **Study Schedule (`.xlsx`)** indirme akışı eklendi.
  - `fm084.py`, `endpoints/fm084.py` ve `nanolab_ic_draft_report_template.docx`: Onaylanan `FM.084` vücut ağırlığı tablosunu mevcut Nanolab Draft Report Word şablonunun **Bölüm 22.4 (`Body Weight (g)`)** tablosuna yerleştiren, çalışma/plan/numune bilgilerini dolduran ve ham verisi henüz yüklenmemiş bölümleri (`10.3`, `14`, `22.1`, `22.2`, `22.3`, `22.5`, `22.6`, `22.7`) açıkça işaretleyen tam taslak rapor üreticisi devreye alındı.
  - `config.py` ve `document_parser.py`: OCR/AI istemcisi `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_BASE_URL` ve `OPENAI_TIMEOUT_SECONDS` ortam değişkenlerine bağlandı.

## 05.12.2026 — Personel pilotu

- Yeni planlama, ham veri doğrulama ve taslak rapor kapsamı ISO 10993-23 İntrakütanöz Reaktivite Testi (in vivo). Diğer protokol tanımları ve tarihsel kayıtlar arşiv ve sonraki faz için saklanır. In vitro sitotoksisite ve indirilebilir Nihai Rapor sonraki fazdır.
- Pilotun ölçüm kaydı kâğıt form, sisteme manuel giriş, tarama ve bağımsız doğrulamadan oluşur. Bu karar yukarıdaki eski pilot notunun çevrimiçi giriş maddesini günceller.
- Word'deki test başlığı standardı ve test maddesini gösterir. New Zealand White Rabbit bilgisi çalışma/plan kaynağıyla doğrulanınca hayvan türü/ırkı alanında yer alır.
- FM.180 için eski tekil dijital puanlar kopyalanmaz. Her zaman/alan için beş bölge değeri kaynaktan ayrı girilir ve doğrulanır. FM.177 ve Word aynı doğrulanmış girdilerden hesaplanır. Diğer dijital form değerleri izlenebilirlik ekinde görünür. Word gövdesi eşleme ve aynı arşiv çalışmasıyla sayısal kabul testleri açıktır.
- Arşiv karşılaştırma tablosunda 3 hayvana ait 480 ayrı FM.180 gözlem hücresi, dört zaman noktası ve iki nihai sıfır skor kontrol edildi. İlk gözlem ayrı dijital kayıt ve rapor satırıdır. Mevcut nihai ortalama 24/48/72 saat kayıtlarından hesaplanır. Arşiv verileri test dalına veya çalıştırma kayıtlarına aktarılmadı.
- Doğrulama planı: sentetik sıfır olmayan, eksik ve farklı site örnekleri; onaylı aynı çalışma kâğıt FM.180/FM.177, Study Plan ve Draft Report karşılaştırması; eski kayıtların protokol ve onaylarının yerinde kalması. Yerel Windows yürütücüsü 1920 hatası verdiği için bu ortamda Python ve Word kabul testleri çalıştırılamadı.

## 05.12.2026 — Pilot Word taslağının doğrulanmış veri kaynakları

- Yeni planlama ve numune kayıtlarından oluşturulan çalışmalar çift kayıt modunda başlar. Sonradan gönderilen planlama metadatası bu çalışma modunu değiştirmez. Eski PDF arşivi korunur. Yeni pilotta oda ve hayvan kabulü de manuel giriş, eşlenmiş tarama ve ikinci kişi doğrulamasından geçer.
- FM.024, FM.083, FM.090, FM.091, FM.219 ve FM.225 için doğrulanan dijital alanlar mevcut Word tablolarına yazılır. Ölçülmeyen, formda bulunmayan veya doğrulanmayan ayrıntılar TBD kalır. FM.024 dijital formu min–maks özetidir. Günlük kaynak kayıtları dosyada tutulur.
- FM.090 ve FM.091, referans tablonun −5 ila +3 arası günlerini ayrı gösterir. Bir gün veya hayvan eksikse ilgili dönem normal/sıfır diye özetlenmez. FM.225'te solvent, kontrol ve test ekstraktı hacimleri ayrı tutulur. Birleşik tarih hücreleri yalnızca iki doğrulanmış tarih örtüşünce doldurulur.
- Sentetik doğrulama testleri Word hücrelerini denetler. Personel kullanımından önce gerçek tarama, düzeltme, bağımsız kontrol ve aynı kayda ait Word çıktısının karşılaştırıldığı uçtan uca prova yapılacaktır.

## Canlı Docker sürüm güncellemeleri (05.12.2026)

Canlı Numune & Çalışma Takip kayıtları, kullanıcı parolaları ve mevcut yetkiler yerinde korunur. Aynı SQLite ve uploads disk bağlarıyla yalnız uygulama sürümü ve eksik şema değişiklikleri güncellenir. Tarihsel Excel dosyası zorunlu build girdisi değildir. Güncelleme öncesi canlı disk bağlarının, yedeğin ve yayın sonrasındaki mevcut kayıtların kontrolü [Docker güncelleme yönergesinde](docker-data-migration.md) yer alır. Otomatik doğrulama [pilot taslak PR kontrollerinde](https://github.com/CarlossDignity/nanoglp/pull/21/checks) izlenir. Canlı sunucunun aktif yolları repo verisinden doğrulanamaz.

## Numune & Çalışma Takip Excel aktarımı (05.12.2026)

Excel/CSV ile toplu kayıt ekleme, güncelleme ve Numune & Çalışma Takip listesini Excel'e indirme kaldırıldı. Normal kayıt oluşturma ve düzenleme API'leri, çalışma koduna göre ortak alanları eşlemeye devam eder. Mevcut numune kayıtlarını taşıyan veya yeniden yazan bir geçiş yoktur. Önceki aktarımlardan kalan iş akışı, arşiv ve sözleşme bilgilerinin okunması sürer. Planlama çıktıları kendi uçlarından üretilir. [Otomatik doğrulama](https://github.com/CarlossDignity/nanoglp/pull/21/checks).

## Ham veri inceleme kararları

İkinci kişi kaynak PDF'yi kontrol ettikten sonra eşleşen bir kaydı tek adımda doğrulayabilir. Uygulama kullanılan manuel giriş ve PDF sürümleriyle birlikte standart eşleşme açıklamasını denetim izine ekler. Uyuşmazlık varken doğrulama, dijital kaydı düzeltmeye iade, yeni tarama isteme ve kâğıt kaydın düzeltilmesini isteme için açıklama zorunludur. [Pilot taslak PR kontrolleri](https://github.com/CarlossDignity/nanoglp/pull/21/checks).

## Taslak rapor indirme geri bildirimi

Çalışma kartında Word indirme engellenirse sunucunun yapılandırılmış hata mesajı düğmenin altında görünür. Zorunlu ham veri ve PDF koşulları üç rapor indirme yolunda uygulanır. Sentetik yerel kabul senaryosu, yeterli veri olduğunda Hayvan 01 aklimatizasyon ağırlığının (1232 g) Word tablosundaki doğru hücreye aktarıldığını denetler. [Pilot taslak PR kontrolleri](https://github.com/CarlossDignity/nanoglp/pull/21/checks).

## Kullanıcıya birden fazla rol atanması

Yetkili kullanıcı, Kullanıcı Yönetimi ekranında aynı hesaba birden çok rol ekleyebilir ve her rolü kaldırabilir. Ekran erişimi atanmış rollerin en yüksek erişim düzeyinden hesaplanır. Kullanıcıya özel ekran ayarları bu düzeyin üzerine uygulanır. Yeni planlarda atama, seçilen kullanıcının aktifliği ve görev için gereken rol üzerinden değerlendirilir. Bir kişi bir adımda iki rolü karşılarsa o adım kişiye bir kez atanır. Ham veriyi kaydeden kişinin kendi kaydını doğrulamasını engelleyen kullanıcı kimliği denetimi geçerlidir.

Eski hesapların mevcut rolleri korunur. İlave roller başlangıçta boş olan ayrı bir tabloda saklanır. Personelin rol dağılımı Kullanıcı Yönetimi ekranında yetkili kişi tarafından girilir. İlk yerel kabulde geçici bir hesapta Teknisyen ve Çalışma Yöneticisi rollerini birlikte seçin, önizleme ve taslak planı karşılaştırın, ardından Çalışma Yöneticisi rolünü kaldırıp aynı hesabın aday listesini ve ekran erişimini kontrol edin.

İlk izole doğrulama `32e1d211b32cf7ccafa79b157a008edac1816b8e` üzerinde backend ve Docker güncelleme testleri başarılı oldu. Arayüz derlemesi başarılıydı. Numune ekranı testindeki oturum taklidi güncellendi ve kullanıcı kartına rol ekleme ve kaldırma testi eklendi. Son sonuçlar [taslak PR #22 kontrollerinde](https://github.com/CarlossDignity/nanoglp/pull/22/checks) izlenir. Canlı sunucuda çalıştırma veya gerçek kullanıcı ataması yapılmadı.

## Planlamanın başlangıç kaydı

Satış, çalışma kodunu Numune & Çalışma Takip’te açar. Planlama ekranında kullanıcı bu kaydı seçer, salt okunur kodu görür ve yetkisine göre taslak kaydeder veya takvimi onaylar. İlk taslak satış kaydının koduyla oluşturulur. Yeniden planlamada aynı çalışma kullanılır. Takip kaydı bulunmayan eski çalışmalar görüntülenebilir. Planlama bu kayıtlar için taslak açmaz veya onay vermez.

## Numune takibinde görünürlük ve bölüm sorumluluğu

Oturum açan her aktif kullanıcı Numune & Çalışma Takip listesini ve kayıt çekmecesindeki A, B, C ve iş akışı bölümlerini okuyabilir. Satış yeni kaydı açar ve A bölümünü düzenler. Numune Kabul (TRM) B bölümünü düzenler. Test Birim Yöneticisi C bölümünde şablonu ve çalışma yöneticisini seçer. Sistem yöneticileri bu üç bölümü yönetebilir. Birden çok rolde bölüm yetkileri birleşir. Ekranı salt okunur olan bölüm sahipleri izleyicidir. İş akışı adımları ve imzalar kendi rol kurallarına tabidir.

Belge yüklemesinde otomatik doldurma, üzerine yazma ve ortak numuneye yayma da bölüm yetkilerine tabidir. Bölüm dışındaki belge değerleri karşılaştırmada gösterilir. İzole API ve çekmece testleri ile üretim derlemesinin sonuçları ve test edilen commit [GitHub Actions dal geçmişinde](https://github.com/CarlossDignity/nanoglp/actions?query=branch%3Acodex%2Fsample-tracking-section-access) izlenir.

## Taslak raporda Study Initiation Date (07.12.2026)

Raporun 4. bölümündeki Study Initiation Date ve SD Rapor Alanları, aynı çalışma kodunun Numune & Çalışma Takip kaydındaki 6. adımın aktif ÇY onayını okur. Rapor tesisin yerel takvim tarihini gösterir. SD onayı beklenirken veya geri çekildikten sonra alan TBD kalır. İzole kabul testi, gerçek onay ve geri alma isteklerinin ardından indirilen Word dosyasındaki tarih hücresini denetler. [Test edilen commit ve kontrol sonuçları](https://github.com/CarlossDignity/nanoglp/actions?query=branch%3Afix%2Freport-study-initiation-from-sd-approval).

İlk Word onay/geri alma testi ve arayüz paketi [7a184016ab9bfcc2a2790e1098fbe8a6c6054c1a kontrollerinde](https://github.com/CarlossDignity/nanoglp/actions/runs/47755490708) geçti. Takip çekmecesinde de tesis gününün gösterimi aynı kabul testinde kontrol edilir.

## Yerel kabul düzeltme turu (07.12.2026 — `fix/uat-round1-findings`, taban `d81d5abb`)

- `d81d5abb413a762c6fe8edeaa4872a5ac240ab59` tabanlı ayrı çalışma kopyası ve `fix/uat-round1-findings` dalında ilk kabul turu bulguları (`DEF-01`–`DEF-09`) ele alındı:
  - **DEF-04 & DEF-05:** Numune Kabul (B bölümü) ekranına Polar/Apolar ekstraksiyon seçimleri ve çözücü alanları eklendi; Study Plan ve Draft Report Word çıktıları çözücüleri seçili çalışmanın elektronik kaydından okur, eksik alanları şablondan kopyalamak yerine `TBD` bırakır. Şırınga/yüzey alanı (`67,25 cm²`, `Luer lock`) şablon kalıntıları ve Table 2 yinelenen `Storage condition` satırı giderildi.
  - **DEF-07:** Önizleme ile kaydetme aynı koşullarda aynı personeli atar (`exclude_study_id`); onay sonrasında `TASLAK / DRAFT` bandı ve Gantt filigranı sayfa yenilemeden anında temizlenir.
  - **DEF-03:** `PLANNING_COORDINATOR` (Koray) dört ekranda (`/samples`, `/personnel`, `/studies`, `/conflicts`), `Rapor` modalında, `Ham Veriler` giriş formunda ve `Takvimde Görüntüle` penceresinde tam salt okunur kalır.
  - **DEF-02:** `Study Schedule İndir (.xlsx)` indirmede `URL.revokeObjectURL` gecikmeli (5000 ms) çalışarak dosyanın diske kaydedilmesini sağlar.
  - **DEF-06 & DEF-09:** Girilmiş başlangıç tarihine sahte `Başlangıç Tarihi Eksik` etiketi basılmaz; çakışma kartı role uygun yönlendirme ve `Plan Hazırlayan` için `Temiz Tarihi Formda Dene` eylemi gösterir. `Personnel.jsx` rol dışlamaları ve `extraTranslations.js` metin/tekrarlı anahtarları temizlendi; Cumartesi çalışma kuralı açık tesis onayı olmadan değiştirilmedi.
  - **DEF-08:** `test_scheduling_engine_fixes.py` ve `test_personnel_contact.py` incelemesinde tüm başarısızlıkların `7529b9e` RBAC/VET ve `21a5a0a` Excel emekliliği sonrası eski test kurulumlarından kaynaklandığı doğrulandı; revizyon, çakışma ve kapasite iddiaları gevşetilmeden test kurulumları güncellendi, emekli Excel içe aktarım testleri (`test_14`, `test_16`) açıkça `skip` işaretlendi.
- **Çalıştırılan doğrulamalar (geçici izole SQLite/uploads; canlıya push/deploy yok):**
  - Backend: 20/20 test paketi **175 PASS, 0 FAIL, 2 SKIPPED** (`test_14`, `test_16`), `deploy_check.py` **66/66 PASS**, `py_compile` (`verify_engine.py`, `deploy_check.py`) **PASS**. (`verify_engine.py` çalıştırılmadı/emekli pre-`7529b9e` monoloğu olarak bırakıldı.)
  - Frontend: `npm run build` **0 duplicate-key uyarısı**, `node --test tests/*.test.mjs` **96/96 PASS**.

## Rapor teslim ve gecikme mantığı düzeltmesi (08.12.2026 — `fix/uat-round1-findings`)

- Numune & Çalışma Takip ekranı, sağ detay çekmecesi, kırmızı filtre sayacı ve Yönetici Paneli (`UntitledDashboard` / `Dashboard` / `/api/v1/planning/summary`) ortak `resolve_report_delivery_state` ve `summarize_sample_report_metrics` kuralına bağlandı:
  - Dört ayrı olgu ayrıştırıldı: gerçekleşen taslak teslimi (`dates.draft_report`), varsa taahhüt/hedef son tarihi (`dates.draft_due`), müşteri taslak onayı (`report_status.customer_approved`) ve gerçekleşen final gönderimi (`dates.final_report`).
  - Excel'den teslim edildiği doğrulanan taslaklar (ör. `GLP2026-075` ve `GLP2026-076`, U=`04.12.2026`, W=`-`) Adım 9 tamamlandı sayılır, yeniden butona basılması istenmez, gecikenlere girmez ve `Müşteri incelemesinde` (`CUSTOMER_REVIEW`) aşamasında izlenir.
  - Final gönderimi boşken `test bitişi + 7` veya `taslak + 4` üzerinden uydurma final tarihi yazılmaz; müşteri onayı tek başına final gönderildi veya `COMPLETED` sayılmaz (`Müşteri onayladı · Final bekleniyor`).
  - Yeniden planlama (`plan_sample`, `api_schedule_study`) gerçekleşmiş taslak/final teslim tarihlerini ezmez ve final tarihi üretmez.
- Salt okunur Excel-DB mutabakat önizlemesi (`backend/app/services/report_reconciliation.py` + `backend/scripts/preview_report_reconciliation.py`) yalnızca SQLite `mode=ro&uri=true` ile çalışır; eski Excel içe aktarım özelliği kapalı kalır. Referans `08.12.2026` koşusunda 99 DB kaydı: `61 NO_CHANGE`, `26 UPDATE_CONFIRMED_EXCEL_DELIVERY`, `8 KEEP_TARGET_ONLY` (gelecek tarihli hedefler), `4 MANUAL_REVIEW` (`GLP2026-080`, `GLP2026-013`, `E-NGLP2025-16`, `GLP2026-002`).
- **Çalıştırılan doğrulamalar (geçici izole SQLite/uploads; canlı DB/uploads dokunulmadı, push/merge/deploy yapılmadı):**
  - Backend: 7/7 test modülü **61 PASS, 0 FAIL** (`test_report_delivery_and_overdue` 3, `test_sample_study_sync` 16, `test_uat_round2_fixes` 2, `test_manual_experiment_start` 14, `test_multiple_user_roles` 10, `test_replan_execution_guard` 7, `test_clean_pilot_startup` 9).
  - Frontend: `node --test tests/*.test.mjs` **97/97 PASS** (`report-delivery-status.test.mjs` dahil), `npm run build` **PASS**.
  - İzole `08.12.2026` tarayıcı/API Önce-Sonra doğrulaması: `overdue` ve `ongoing_overdue_draft` **4 → 1** (yalnız gerçek geciken `GLP2026-091`), `ongoing_in_customer_review` **— → 3** (`GLP2026-075`, `076`, `092`), Yönetici Paneli ile birebir eşleşme doğrulandı.
- **Planlanan vs. Gerçekleşen taslak gönderim ayrımı (08.12.2026 devam):**
  - Taslak rapor tarihinde `Planlanan gönderim` (`draft_due_date`) ve `Gerçekleşen gönderim` (`draft_delivered_date`) açıkça ayrıldı; eski Excel anlık görüntüsü `EXCEL_REFERENCE_SNAPSHOT_DATE = 2026-12-08` sınırına sabitlenerek `GLP2026-075`/`076` (`04.12.2026`) gerçekleşen teslim, `GLP2026-081` (`15.12.2026`) planlanan gönderim olarak korundu.
  - Kaydedilen hedef tarih, takvim ilerlediğinde asla otomatik teslimata dönüşmez: izole `16.12.2026` testinde gönderim kaydı olmayan `GLP2026-081` gecikmiş (`is_draft_report_overdue=True`) sayılır.
  - Gerçekleşen gönderim girildiğinde (veya Adım 9 tamamlandığında) mevcut hedef tarih korunur ve gün farkı (`draft_delivery_variance_days`: geç / erken / zamanında) hesaplanıp arayüzde gösterilir.
  - Tarih giriş ekranında (`SampleTracking` Bölüm C → `Taslak tarihi gir`) ileri tarih otomatik `Planlanan gönderim` (gerçekleşen kapalı), geçmiş tarih otomatik `Gerçekleşen gönderim` (hedef olarak değiştirilebilir), bugünün tarihi ise kullanıcı seçimi zorunlu (`422` backend + UI uyarısı) olarak uygulanır.
  - Doğrulama: Backend **7/7 modül, 63/63 PASS**, Frontend **14/14 dosya, 98/98 PASS**, `npm run build` **PASS**.
- **Geciken taslak sayacı–liste eşitlemesi ve ödeme bekleme / kaynak notu çelişki ayrımı (08.12.2026):**
  - `SampleTracking.jsx` içinde `Taslak Raporu Geciken` sayacı ve tıklanan liste ortak `baseFilteredItems` + `matchesSubPhase` kümesinden türetildi; tıklama artık gizlice `status='ONGOING'` eklemiyor. Arama, GLP/Non-GLP veya durum filtresi seçildiğinde sayaç da anlık uyuyor (`GLP2026-080` ve `NGLP-2026-008` üzerinden doğrulandı).
  - Taslak teslimi, müşteri onayı ve finalin ödeme nedeniyle beklemesi (`final_payment_hold`) ayrıştırıldı; yalnızca açık kaynak notundan (`071`, `074`, `038–051`) veya kullanıcı/Satış teyidinden (`067`) okunur. Ödeme borcu metninden tek başına teslim/bekleme sonucu çıkarılmaz (`066`, `068`, `081`, `082`).
  - Tarih ile kaynak notunun çeliştiği kayıtlarda (`065`, `037`) ham Excel metni ve mevcut teslim kaydı korunarak `Tarih ile kaynak notu çelişiyor — Satış teyidi bekleniyor` uyarısı ve Satış teyit akışı eklendi.
  - Doğrulama: Backend **4/4 modül PASS** (`test_report_delivery_and_overdue` 6/6), Frontend **99/99 PASS** + `npm run build` **PASS**; 99 kayıtlık izole kopyada sayaç-liste eşleşmesi (`080`, `NGLP-2026-008`) ve `067` çekmecesi tarayıcıdan doğrulandı.
- **Gecikme dayanağı, sözleşme kapsamı, çelişki/onay ayrımı ve sayaç tutarlılığı düzeltmesi (08.12.2026):**
  - **Gecikme dayanağı:** `GLP2026-080` ters tarihleri (`start=10.12.2026`, `end=18.01.2026`, `draft=21.01.2026`) ham haliyle korunup `date_inconsistency_warnings` uyarısı üretilir ve bu tarihten taslak gecikmesi hesaplanmaz. `NGLP-2026-008` (`PLANNED` / `NON-GLP`, başlanmadı, taslak hedefi yok) için `bitiş + 3 gün` otomatik gecikmesi üretilmez; başka kayıtlardaki açık/geçerli taslak hedefleri (örn. `GLP2026-081 -> 15.12.2026` ve manuel hedefler) korunur.
  - **Sözleşme kapsamı:** `"İmplantasyon Hariç"` notlu taahhütler implantasyon çalışmalarından (`GLP2026-030`, `031`, `069`, `072`) çıkarıldı. `Inceler Medikal / Membrane` (`GLP2026-083..087`) üzerine `Saniter / Manşon` sözleşmesini sızdıran tek-ürün fallback eşleşmesi kaldırıldı (`Manşon` için `067/068` korundu). Ödeme beklerken sözleşme tarihi geçmiş kayıtlar (`GLP2026-038..051`) `PASSED_WHILE_AWAITING_PAYMENT` durumuyla ayrı gösterilir; `21` gecikme topluca sıfırlanmadan her kayıt kendi dayanağıyla yeniden değerlendirildi ve yalnızca `GLP2026-037` (`Sözleşme termini aşılıyor · Taahhüt: 28.10.2026`) gerçek gecikmede kaldı.
  - **Teslim, ödeme, müşteri onayı ve teyit ayrımı:** `038–051` için Excel taslak tarihi kaynağı (`Excel U kaydı`) ve yalnız finale ilişkin ödeme notu birlikte gösterilir; `067` (`10.11.2026` kullanıcı teyidi) ve `071/074` (`05.11.2026` Excel U + kaynak notu) korunur. `065` Satış teyidine, `037` (ödeme yapılmış `Ödeme yapıldı.` → Adım 10 tamam, açık konu teknik revizyon ve taslak teslimi) ÇY/QA teyidine yönlendirilir. Çelişki bekleyen kayıtlarda aynı anda `doğrulandı` ve `teyit bekliyor` çelişkisi tamamen kaldırıldı.
  - **Sayaç ve iş akışı tutarlılığı:** Yönetici adına (`openOnly`) veya üst KPI kartlarına tıklandığında tablo satırları aktif filtreler altında kart/yan panel sayacıyla birebir eşleşir. Adım etiketleri ile `x/11` sayısı aynı karardan üretilir (tamamlanan adımlarda `- Bekliyor` gösterilmez; `084/085` `EXPECTED` kayıtlarında tahmini `Adım 3 +` bastırıldı; `match_excel_workflow_row` birden çok çalışmalı sponsorlarda kodsuz tahmin eşleşmesini reddeder).
  - **Doğrulamalar (geçici izole kopya ve yerel `http://127.0.0.1:8766`; canlı sunucu / GitHub push yok):**
    - Backend **7/7 modül, 65/65 PASS** (`test_report_delivery_and_overdue`, `test_sample_study_sync`, `test_uat_round2_fixes`, `test_manual_experiment_start`, `test_multiple_user_roles`, `test_replan_execution_guard`, `test_clean_pilot_startup`).
    - Frontend **14/14 dosya, 100/100 PASS** + `npm.cmd run build` **PASS**.
    - 99 kayıtlık izole kopyada (`8795`) API + salt okunur tarayıcı doğrulaması geçti (tüm 99 kayıtlık detaylarda `done` + `-` tutarsızlığı `0`, yönetici ve KPI kart sayıları birebir eşit, kalan gecikme yalnız `GLP2026-037`).
    - İnsan kararına bırakılanlar: `GLP2026-002`, kodsuz 35 Excel satırı, şüpheli yıl yazımları (`080`, `E-NGLP2025-14/15`, `013`, `E-NGLP2025-16`), belirsiz ÇY devirleri (`GLP2024-021`); QA aşaması değişikliği beklemede.
- **Sonraki somut adım:** Salt okunur önizlemedeki `MANUAL_REVIEW` kayıtlarının, insan kararına bırakılan satırların ve `http://127.0.0.1:8766` üzerindeki güncel arayüzün kullanıcı incelemesi sonrasında onay ile GitHub push ve kontrollü canlı geçiş planlanması.
  - Gerçek tarayıcı E2E + gerçek OpenAI Vision PDF OCR (`e2e_round2`, `http://127.0.0.1:8810`): Hidrojel (`0.9% NaCl` + `Cottonseed Oil`) vs Kateter (`0.9% NaCl` + `Sesame Oil`) Word/Excel çıktı karşılaştırması geçti; `FM.084` eşleşme + tek haneli fark (`3250` vs `3255`), iade, düzeltme, ikinci kişi doğrulaması, `FM.219` öz-doğrulama engeli (`HTTP 403`) ve 8 formun tamamında (`FM.084`, `FM.090`, `FM.091`, `FM.219`, `FM.180`, `FM.225`, `FM.024`, `FM.083`) gerçek PDF OCR tamamlanarak arayüzden `Study Report İndir (.docx)` indirildi (`Table 17` hücresi `3255 g`, `Study Initiation Date` imzalı `07.12.2026` -> imza geri çekilince `TBD`).
- **Sonraki somut adım:** Temiz yerel kurulumda Anoop ile birlikte deneme ve çıktıların gözden geçirilmesi; onay sonrası PR/merge kararının verilmesi.

### 11.12.2026 · Satış ve Sevkiyat ilk inceleme sürümü

- Numune & Çalışma Takip içindeki A bölümü Satış ve Sevkiyat olarak genişletildi. Teklif onayı, numune bilgileri, gerekli miktar, kargo planı, fotoğraflar, müşteri belgeleri, sözleşme sürümleri, sevk ve Edirne teslimi ortak ana numuneye bağlıdır. Mevcut TIIS/CoA OCR yolu kullanılır.
- İlk inceleme kararları. Plan Hazırlayan ve Numune Kabul farklı kullanıcılar olarak ayrı onay verir. Satış ödeme durumunu kaydeder. Ödeme durumu değeri sevke izin verilip verilmediğini belirlemez. Edirne fiziksel teslimi, mevcut teknik kabul/arşiv ve resmî çalışma planı onayından bağımsızdır.
- Arayüzde 109 regresyon testi ve Vite üretim derlemesi geçti. Örnek verili tarayıcı koşusunda fotoğraf önizleme, iki kullanıcıyla onay, fiilî sevk, Edirne teslimi ve salt okunur görünüm doğrulandı. Windows çalışma ortamında backend bağımlılıkları kurulamadığı için Python dosyaları sözdizimiyle ve akış kuralları izole senaryoyla kontrol edildi. Yetkili kullanıcı, dosya yükleme ve SQLite entegrasyon kabulü ayrı yerel koşuda yapılacak. Gerçek numune ve canlı sunucu kullanılmadı.

### 14.12.2026 · İstanbul üzerinden sevkiyat

- Numuneler önce İstanbul’a gelir, daha sonra Edirne GLP Laboratuvarına sevk edilir. Beklenen ve fiilî İstanbul geliş tarihleri sabit rotanın altında gösterilir. Rota seçimi ve genel kargo notu kaldırıldı. Önceki inceleme sürümüyle kaydedilmiş kargo planı geçmişte yerinde tutulur.
- Backend ve SQLite entegrasyon kabulü tamamlandı (`feat/sales-shipping-workflow` izole çalışma kopyası, `origin/main` `85de6fdd` tabanı üzerine aktarılan `c68e30e` + `9beef41` ve ardından `ShipmentActionIn.date` düzeltmesi).
- Yakalanan ve giderilen gerçek çalışma zamanı hatası: `NanoGlp/backend/app/api/v1/endpoints/samples.py` içinde `ShipmentActionIn` şemasındaki `date: Optional[date] = None` alanı Pydantic v2 sınıf ad alanında `date` tipini gölgelediği için `NoneType` olarak çözümleniyordu ve tüm `dispatch`/`receipt` isteklerini HTTP 422 ile reddediyordu; `Optional[dt.date] = None` olarak düzeltildi.
- Doğrulamalar (geçici izole SQLite/uploads ve `http://127.0.0.1:8799`, gerçek DB/uploads ve canlı sunucu kullanılmadı):
  - Backend yeni izole SQLite entegrasyon testi (`tests/test_sample_shipment.py`): `5/5 PASS` (şema, RBAC matrisi, `collection_plan` 422 + geçmiş koruma, dosya yükleme/önizleme/sihirli bayt güvenliği, belge inceleme sıfırlaması, iade/geri çekme, çift rol öz-onay 409, iki ayrı yetkili onayı, sevk/teslim tarih kuralları, alt test salt okunur/409, teknik kabul bağımsızlığı, `AuditLog` ve SQLite `ON DELETE CASCADE`).
  - Backend mevcut regresyon modülleri (`test_animal_order`, `test_sample_study_sync`, `test_tiis_ocr_test_matching`, `test_multiple_user_roles`, `test_clean_pilot_startup`): `64/64 PASS`.
  - Frontend regresyon testleri (`node --test tests/*.test.mjs`): `109/109 PASS`; `npm run build` (`frontend/dist`) başarılı.
  - Canlı yerel kabul ortamı (`http://127.0.0.1:8799`, izole SQLite): Tarayıcı E2E (`8/8` adım, TR ve Dr. Anoop EN arayüzü, `GLP2026-901` dosya yükleme/PNG+PDF önizleme, Anoop + Koray ayrı onayları, sevk, Edirne teslimi, Ezgi salt okunur görünüm, `GLP2026-904` mevcut teknik iş akışı) ve canlı HTTP/SQLite API kabul betiği (`7/7 PASS`, `sample_shipments rev=14`, `14 audit_logs`) geçti.
- Çalıştırılmayanlar: Canlı sunucu dağıtımı, gerçek `nanolab_glp.db` geçişi, canlı OpenAI Vision OCR ve bu görev kapsamı dışındaki diğer backend test modülleri.
- Sonraki somut adım: `http://127.0.0.1:8799` üzerinde kullanıcı incelemesi sonrasında onay ile GitHub PR açılması ve kontrollü canlı geçiş planlanması.

## 14.12.2026 · Talep kodu, çalışma kodu ve açılış tarihi

- Yeni numunelerde GLP/Non-GLP talep kodunu kayıt sırasında sunucu verir. Numune ve dosya eşleşmeleri mevcut iç kimliği kullanır. Çalışma kodunu Numune Takip ekranında Test Birim Yöneticisi rolü atar. İlgili test için ayrı kod kaydedilir ve çalışma planlanana kadar düzeltilebilir. Atamalar denetim kaydına işlenir.
- Kod atanmadan önizleme, taslak plan, plan onayı veya belge üretimi başlatılamaz. Yeni çalışmaların program, Study Plan ve Draft Report dosyalarında atanan kod kullanılır. Talep kodu ve çalışma kodu aramada birlikte aranır.
- SQLite geçişi, planı ve gerçekleşme geçmişi olmayan açık kayıtları kod atamasına yönlendirir. Mevcut çalışma ve tarihsel arşivlerin kod ve belge bağlantıları korunur. Açılış tarihi İstanbul yerel gününe göre gösterilir. Başlangıç/bitiş filtreleri ve iki yönlü tarih sıralaması Numune & Çalışma Takip listesindedir.
- 110 arayüz testi ve üretim derlemesi geçti. İzole SQLite geçişi, kod tekilliği, açılış gününün İstanbul saatine çevrilmesi ve kod ataması öncesi plan engeli yerel olarak doğrulandı. FastAPI entegrasyon paketini bu çalışma ortamındaki Python bağımlılık erişimi nedeniyle çalıştırmak mümkün olmadı. Değişiklikler yerel daldadır.
- Yerel FastAPI/SQLite ve canlı `http://127.0.0.1:8799` kabulü tamamlandı (`feat/sales-shipping-workflow` izole çalışma kopyası, `35bc2b7` üzerine `ghostBtn` düzeltmesi).
- Yakalanan ve giderilen gerçek arayüz hatası: `SampleTracking.jsx` içinde modül kapsamındaki `StudyCodeAssignment` bileşeni, `SampleTracking` fonksiyonu içinde tanımlı `ghostBtn` değişkenine başvurduğu için Test Birim Yöneticisi (`can_assign_study_code=true`) çekmeceyi açtığında `ReferenceError: ghostBtn is not defined` hatasıyla ekran çöküyordu. `ghostBtn` modül kapsamına taşındı ve `tests/sample-tracking-status.test.mjs` içine TBY kod atama regresyon testi eklendi.
- Doğrulamalar (geçiş öncesi izole UAT SQLite yedeği `nanolab_glp_sales_uat_pre_f6d1e43_20261214.db`, `integrity=ok`, `fk_errors=0`; canlı sistem, ana DB ve GitHub’a dokunulmadı):
  - Backend hedefli FastAPI/SQLite testleri: `test_manual_experiment_start` + `test_cytotoxicity_mtt` (**20/20 PASS**), korunan `test_sample_shipment` (**5/5 PASS**).
  - Frontend hedefli test ve üretim derlemesi: `tests/sample-tracking-status.test.mjs` (**23/23 PASS**), `npm run build` (`dist/assets/index-DlxDHgem.js`) başarılı.
  - Canlı `http://127.0.0.1:8799` kabulü: `/api/v1/health` (`database: connected`), SQLite kolon/indeks geçişi ve mevcut `GLP2026-901..904` + sevkiyat/yükleme korunumu; Satış (`ilknur.toklu`) yeni kayıt `GLP2026-905` (`Açılış · 14.12.2026`, manuel kod alanı yok), kod yokken 403/409 planlama ve DOCX engelleri; TBY (`umut`) `GLP2026-TBY-01` ataması (`PUT /study-code` 200, `ASSIGN_STUDY_CODE` denetim kaydı, mükerrer/plan sonrası 409); Dr. Anoop `2026-12-21` planlaması sonrası takvim UI/API, indirilen Study Plan DOCX (`89230` bayt) ve Draft Report DOCX (`383213` bayt) içinde `GLP2026-TBY-01`; liste açılış tarihi, tarih filtresi, iki yönlü sıralama ve iki kodla (`GLP2026-905` / `GLP2026-TBY-01`) arama doğrulandı.
- Bekleyen / bu lokal incelemede koşturulmayanlar: Bağımsız tam regresyon paketi, canlı sunucu dağıtımı, ana DB geçişi ve GitHub push/PR.

### 14.12.2026 · TLP talep kodu serisi ve mevcut talep kodunu düzenleme

- Kullanıcı kararıyla yeni açılan tüm GLP ve Non-GLP talepler ortak `TLP{YIL}-{NNN}` serisinden (`compute_next_request_code`, örn. `TLP2026-001`, `TLP2026-002`) otomatik numaralanır; `GLP`/`NON-GLP` ayrımı kendi etiketiyle taşınır.
- Mevcut kayıtların (`GLP2026-095` vb.) talep kodunu Test Birim Yöneticisi (Umut / `PLANNING_COORDINATOR`) hem açık hem mevcut planlı/devam eden kayıtlarda çekmecedeki **Talep kodu** alanından (`PUT /api/v1/samples/{id}/request-code`) düzenleyebilir. İç anahtar (`SampleRecord.study_code`), yüklü belgeler (`Document.dossier_key`), sevkiyat ve resmî çalışma kodu (`official_study_code` / Study / DOCX / Takvim / Excel) bozulmaz; ayrı tekil `intake_request_code` sütununda tutulur ve `UPDATE_REQUEST_CODE` denetim kaydına yazılır.
- Canlı tarayıcı kabulünde yakalanan ve giderilen hata: `SampleTracking.jsx` içinde `saveEdit()` yeni kayıt açarken `glp_type` değerini `createSample` gövdesine eklemiyordu (`Non-GLP` seçimi `GLP` kaydoluyordu); `createSample({ ...payload, glp_type: form.glp_type || 'GLP' })` ile düzeltildi ve regresyon testi eklendi.
- Doğrulamalar (geçiş öncesi UAT SQLite yedeği `nanolab_glp_sales_uat_pre_tlp_20261214.db`, `integrity=ok`, `fk_errors=0`; canlı sistem, ana DB ve GitHub’a dokunulmadı):
  - Backend: `tests/test_request_code_tlp.py` (`2/2 PASS`) + `tests/test_manual_experiment_start.py` (`14/14 PASS`) + `tests/test_clean_pilot_startup.py` (`10/10 PASS`) -> toplam **26/26 PASS**.
  - Frontend: `tests/sample-tracking-status.test.mjs` (**24/24 PASS**) + `npm run build` (`dist/assets/index-C6WJTSyN.js`) başarılı.
  - Canlı `http://127.0.0.1:8799`: Satış yeni GLP (`TLP2026-001`) ve Non-GLP (`TLP2026-906`, `NON-GLP` rozeti ve `Non-GLP 1` sayacı) kayıtları; Umut `GLP2026-904 -> TLP2026-904` (`Çalışma · GLP2026-904`) ve `GLP2026-905 -> TLP2026-905` (`Çalışma · GLP2026-TBY-01`) düzenlemeleri; iki kodla arama; Study Plan DOCX, Draft Report DOCX ve Takvim API’de yalnızca `GLP2026-TBY-01` görünüp `TLP2026-905` sızıntısı olmaması doğrulandı.
- **Sistem Yöneticisi (`SYSADMIN`/`ADMIN`) kod yetkisi eklemesi (14.12.2026 devam):** Kullanıcı geri bildirimiyle `sample_access.tracking_permissions` içinde `can_edit_request_code` ve `can_assign_study_code` yetkileri `SUPER_ROLES` (`SYSADMIN`, `ADMIN`) için de açıldı; `PUT /request-code` ve `PUT /study-code` hata/denetim mesajları aktör adıyla güncellendi (iki kişilik sevkiyat/plan imza ayrımı kuralları korundu). Doğrulama: `test_request_code_tlp` (**3/3 PASS**), `test_manual_experiment_start` (**14/14 PASS**), `test_sample_shipment` (**5/5 PASS**, ayrı süreçte) + canlı `http://127.0.0.1:8799` üzerinde `admin` ile API ve salt okunur çekmece doğrulaması (`GLP2026-906` üzerinde hem **Talep kodu** hem **Çalışma kodu** düzenleyicileri aktif, `0` konsol/ağ hatası).
- **Yeni kayıt ekranında kaydetmeden önce belge yükleme ve otomatik doldurma (14.12.2026 devam):**
  - Kullanıcı kararıyla `+ Yeni Kayıt` çekmecesinin (`a) Satış ve Sevkiyat`) en üstüne `Çalışma Belgelerini (TIIS / CoA / FM.083 PDF) Yükle & Otomatik Doldur` alanı eklendi; kullanıcı boş kayıt açmak zorunda kalmadan PDF/görüntü seçip OCR çıktısını `Kaydet` öncesi ekranda görüp düzenleyebilir.
  - Backend taslak belge uçları eklendi: `POST /api/v1/samples/draft-documents`, `DELETE /api/v1/samples/draft-documents/{draft_token}/{file_id}`, `DELETE /api/v1/samples/draft-documents/{draft_token}` (`document_ingest.py` içinde kullanıcıya bağlı `UPLOAD_DIR/_draft_intake/{token}` deposu, 24 saatlik otomatik temizlik). `POST /api/v1/samples` isteği `draft_token` aldığında önceden okunmuş `extracted_data` bilgisini yeniden OCR çağırmadan `Document` kaydına taşır, kullanıcının manuel düzenlediği form alanlarını ezmeden boş/yetkili alanları (ve `requested_tests`/şablon çözümlemesini) uygular ve commit sonrası geçici klasörü siler.
  - Doğrulama (izole geçici DB/uploads; canlı sunucu/ana DB/GitHub dokunulmadı; birim testlerde OCR taklit edildi, gerçek OpenAI Vision OCR doğruluğu testi değildir):
    - Backend: `tests/test_draft_intake_documents.py` (**2/2 PASS**, taklit OCR ile önizleme, ikinci belge birleştirme, `0` mükerrer OCR çağrısı, manuel düzenleme korunumu, TRM otomatik dolumu, dosya kaldırma ve iptalde `0` artık DB kaydı) + `tests/test_request_code_tlp.py` (**3/3 PASS**) + `tests/test_manual_experiment_start.py` (**14/14 PASS**) -> toplam **19/19 PASS**.
    - Frontend: `node --test tests/*.test.mjs` (**113/113 PASS**, yeni `+ Yeni Kayıt` öncesi OCR form doldurma testi dahil) + `npm run build` (`dist/assets/index-J4Lx3sjw.js`) başarılı.
    - Canlı `http://127.0.0.1:8799` tarayıcı doğrulaması (`admin`): `+ Yeni Kayıt` içinde belge yükleme kutusunun manuel formun üstünde görünmesi, `POST /api/v1/samples/draft-documents` (`HTTP 200`; bu izole çalışma kopyasında `OPENAI_API_KEY` tanımlı olmadığı için beklenen açıklayıcı `FAILED` uyarısı + `Kaldır` düğmesi) ve çekmece `×` ile kapatılınca `DELETE /api/v1/samples/draft-documents/{token}` (`HTTP 200 discarded`) ile liste sayısının değişmeden (`Tümü 10`) korunması doğrulandı (`0` konsol/ağ hatası). Gerçek canlı OpenAI Vision OCR denemesi `OPENAI_API_KEY` tanımlı ortamda yapılacaktır.

### 15.12.2026 · Akut Sistemik Toksisite, Sensitizasyon (GPMT) uçtan uca akışları ve Sitotoksisite 8 referans formu

- **Dal ve taban:** Yerel geliştirme dalı `feat/acute-sensitization-cyto-e2e` (taban: `feat/sensitization-document-review` @ `c166dd3`). Tasarım ve plan dokümanları: `NanoGlp/docs/superpowers/specs/2026-12-15-acute-sensitization-cyto-e2e-design.md`, `NanoGlp/docs/superpowers/plans/2026-12-15-acute-sensitization-cyto-e2e.md`. GitHub'a push, merge veya canlı dağıtım yapılmadı.
- **Kapsam ve uygulanan değişiklikler:**
  - **Protokol kataloğu, şablonlar ve operasyonel takvim:** `ISO_10993_11_ACUTE` (`acute-v1`, 9 gün / Gün -5..3, 6 operasyonel adım) ve `ISO_10993_10_SENS` (`sens-gpmt-v1`, 31 gün / Gün -7..24, 13 adım ve 3 ayrı 72 saatlik ekstraksiyon) `PRODUCTION` seviyesinde kaydedildi. `protocol_registry.py` ve `protocolReadiness.js` işlem bazlı hazırlık (`action_availability`) döndürür; yalın "Hazır Değil" yerine hangi eylemin açık, hangisinin neden kapalı olduğu gösterilir. Hazır olmayan 3. katalog testi (`ISO_10993_6_IMP`) yanlış plan/rapor üreticisine düşmez. `operation_plan_xlsx.py` hem iç hem resmî çalışma koduyla (`official_study_code`) çalışır ve Akut/GPMT günlük/haftalık kapsamını üretir.
  - **Belge çelişkisi görünürlüğü:** `sample_document_state.py` ve `sample_access.py`, aynı çalışmaya yüklenen belgeler arasında çelişen alanları her iki değer ve kaynak dosya/sayfa bilgisiyle (`document_conflicts`) döndürür.
  - **Akut Sistemik Toksisite (`GLP2026-050` referansıyla doğrulandı, referans verisi yeni çalışmalara taşınmaz):** `acute_study.py`, `acute_docx.py`, `AcuteStudyForms.jsx` ile `EX.001` (`study_animal_no` vs `animal_id` ayrımı), `FM.225`, `FM.024`, `ETHICS` meta alanları; `FM.084` (Bölüm 22.5), `FM.090` (Bölüm 22.1) ve `FM.091` (Bölüm 22.2–22.4, yalnız gün girildiyse saat uydurmama koruması) dijital giriş, tarama yükleme, bağımsız OCR karşılaştırma, zorunlu tarama + ikinci kişi QA doğrulama (`MATCH` != doğrulama, öz-doğrulama 403, düzenleme/OCR/kod değişikliğinde doğrulama sıfırlaması), Taslak Çalışma Planı `.docx` ve doğrulanmış Taslak Rapor `.docx` (Bölüm 22.1–22.6 + tam izlenebilirlik eki) bağlandı.
  - **Sensitizasyon — GPMT (`GLP2026-023` referansıyla doğrulandı):** `fm092.py`, `sensitization_study.py`, `sensitization_docx.py`, `SensitizationSourceCheck.jsx` ile `FM.092` İlk Challenge (Tablo 9–10, grup/hayvan kimlik çelişkisi koruması), `FM.092_IND` İndüksiyon (Tablo 6–8), koşullu `FM.092_RECH` 2. Challenge (`rechallenge_enabled=True` açılmadıkça 409 kapalı), `FM.091` (Tablo 1, 3, 4), `FM.090` (Tablo 2), `FM.084` (Tablo 5), `EX.001`, 3 fazlı `FM.225`, `FM.083`, `FM.024`, `ETHICS` bağlandı; Taslak Çalışma Planı `.docx` ve doğrulanmış Taslak Rapor `.docx` (Tablo 1–10, koşullu Tablo 10B, SD bilimsel değerlendirme notu ve tam izlenebilirlik eki) eklendi.
  - **Ortak `/raw-verification` köprüsü:** `raw_data_verification.py` ve `StudyRawDataModal.jsx`, Akut ve Sensitizasyon çalışmalarını ortak `Ham Veriler` / `Çalışma Belgeleri` / `Rapor` akışına bağlar (`RawDraftApproval`/`RawReportApproval`, `draft_fingerprint`, tam modal sözleşmesi).
  - **Sitotoksisite 8 referans formu (`GLP2026-035_EĞİTİM` incelemesi):** Mevcut `FM.244`/`FM.245`/`FM.246` MTT hesabı korundu. `CytotoxicityReferenceFormRecord` (`cytotoxicity_reference_forms`), `cytotoxicity_mtt.py` ve `CytotoxicityWorkspace.jsx` ile `FM.235`, `FM.237`, `FM.240`, `FM.241`, `FM.242`, `FM.243` (rapor bölüm eşlemeli dijital + PDF kartları; `FM.243` `"Uygun"` kaydından §11.1 morfoloji metni üretilmez) ve `FM.088`, `FM.027` (destekleyici arşiv belgesi kartları) uygulanabilir kartlara dönüştürüldü; açık karar soruları her formun üzerinde toplandı.
- **Doğrulama (izole geçici SQLite/uploads; gerçek `nanolab_glp.db` ve canlı sunucu kullanılmadı):**
  - **Frontend:** `node --test tests\*.test.mjs` -> **116/116 PASS**; `npm.cmd run build` -> **PASS**.
  - **Backend izole test modülleri:** `test_acute_e2e` (`3/3`), `test_acute_study` (`3/3`), `test_sensitization_e2e` (`3/3`), `test_fm092_intake` (`5/5`), `test_cytotoxicity_mtt` (`7/7`), `test_protocol_registry_and_routing` (`6/6`), `test_operation_plan_xlsx` (`9/9`), `test_raw_data_verification` (`15/15`), `test_request_code_tlp` (`3/3`), `test_sample_shipment` (`5/5`), `test_study_approvals` (`5/5`), `test_manual_experiment_start` (`14/14`) -> **78/78 PASS**.
  - **Bu daldan kaynaklanmayan mevcut test notları:** `test_tiis_ocr_test_matching` (`24/25`, `line 488` `35bc2b7` sonrası alt testte resmî kod atanmadan planlama 409 beklemeyen eski test) ve `test_live_facility_date` (`4/6`, sistem tarihi duyarlılığı) taban `c166dd3`'te mevcuttur ve bu görevde değiştirilmedi.
  - **Gerçek el yazısı OCR sınırı (açık bildirim):** Yerel ortamda `OPENAI_API_KEY` tanımlı olmadığı için gerçek el yazısı OpenAI Vision OCR doğruluğu ölçülmedi; karşılaştırma, fark tespiti, düzeltme ve ikinci kişi QA doğrulama akışı sentetik OCR çıktılarıyla test edildi.
  - **Canlı yerel 4 çalışma kabulü (`http://127.0.0.1:8799/studies`, izole `scratch/protocols_8799/nanoglp_8799.db`):**
    - `ilknur` (Satış) -> `TLP2026-001` (`Demo Akut Kateter`) ve `TLP2026-002` (`Demo Sensitizasyon Hidrojel`) açıldı; resmî kod öncesi planlama/DOCX engeli doğrulandı.
    - `umut` (TBY) -> `GLP2026-ACUTE-DEMO` ve `GLP2026-SENS-DEMO` atandı; şablonlar otomatik eşleşti.
    - `anoop` (Planlama) -> `2026-12-21` önizlemesinde `GLP2026-IC-DEMO` ile gerçek çakışmalar (`6 kritik çakışma` Akut, `2 kritik çakışma` Sensitizasyon) görüldü; Akut `2027-01-04` (`04.01.2027–12.01.2027`), Sensitizasyon `2027-01-18` (`18.01.2027–18.02.2027`) tarihlerine kaydırılıp kaydedildi; `ezgi` (ÇY) planları onayladı.
    - Fark/düzeltme/QA doğrulaması: Akut `FM.084` (G1 A1 D0 `20.4` eşleşme + G2 A2 D0 `19.8` vs OCR `19.3` fark -> `ezgi` gerekçeli düzeltme -> `selin` QA `8/8` doğrulama) ve Sensitizasyon `FM.092` Challenge (G3 A16 `lf24=1` eşleşme + `lf48=1` vs OCR `0` fark -> `ezgi` gerekçeli düzeltme -> G1–G4 4 sayfalık tarama ile kimlik çelişkisi koruması ve `selin` QA `4/4` doğrulama) tarayıcıdan tamamlandı.
    - İndirilen ve içerik bazlı doğrulanan 6 dosya (sıfır referans sızıntısı: `GLP2026-050`/`023`/`035` yok): `GLP_Study_Plan_Draft_GLP2026-ACUTE-DEMO.docx`, `operasyon-plani-study-2027-01-04.xlsx` (`-5..3`), `GLP2026-ACUTE-DEMO_Draft_Report.docx` (Tablo 22.5 `19.3` doğrulanmış, eski `19.8` yok), `GLP_Study_Plan_Draft_GLP2026-SENS-DEMO.docx`, `operasyon-plani-study-2027-01-18.xlsx` (`-7..24`), `GLP2026-SENS-DEMO_Draft_Report.docx` (Tablo 1–10, G3 A16 `24h=1`/`48h=0`, `Selin Bolcan (QA)` izlenebilirliği).
    - Regresyon: `GLP2026-IC-DEMO` (İritasyon 9 ham veri bölümü) ve `GLP2026-CYTO-DEMO` (Polar MTT `92.00%` canlılık + 8 uygulanabilir referans form kartı) aynı `http://127.0.0.1:8799/studies` ekranında doğrulandı.
- **Kullanıcı tarafından netleştirilen kararlar (15.12.2026):**
  - **Akut Sistemik Toksisite — `FM.091` saatlik kırılım:** Mevcut davranış kesinleştirildi; kâğıt/rapor kaydında saat yoksa sistem saat uydurmaz, saat verilmişse saat bazlı kaydeder ve raporlar.
  - **Sensitizasyon — `FM.092_RECH` (Koşullu 2. Challenge) açma yetkisi:** Yalnızca Çalışma Yöneticisi (ÇY) açabilsin; QA onayı gerekmez (mevcut `EX.001` koşullu faz ayarı ve `PUT /sensitization/EX001/metadata` yetkisi bu kuralla uyumludur).
- **Anoop / QA'dan hâlâ beklenen somut kararlar:**
  1. **İn Vitro Sitotoksisite — `FM.088` (SOP/Cihaz) & `FM.027` (Sıcaklık/Nem):** Eksiklikleri taslak rapor üretimini mi engellemeli yoksa yalnızca çalışma kapanışı/final rapor yayınını mı? *(Sonradan teyit edilecek.)*
  2. **İn Vitro Sitotoksisite — `FM.243` / Bölüm 11.1 morfoloji metni:** Mikroskobik morfoloji rapor metni için ayrı dijital form/alan mı açılacak yoksa `FM.243` içine yapılandırılmış derece/not alanları mı eklenecek? *(Sonradan teyit edilecek.)*
  3. **İn Vitro Sitotoksisite — `FM.246` geçerlilik kuralları (`SOP.041`):** Blank ortalaması (48 kuyu vs 4 kenar grubu), ±%15 fark yönü ve kontrol eşikleri kesinleştiğinde `ISO_10993_5_CYTO` taslak plan/rapor üretimi açılacak. *(Sonradan teyit edilecek.)*
  4. **İn Vitro Sitotoksisite — `FM.235`/`FM.237`/`FM.240`/`FM.241`/`FM.242`:** Hangi alanların taslak rapor öncesinde zorunlu ikinci kişi QA doğrulama kapısı olacağı. *(Sonradan teyit edilecek.)*
  5. **Sensitizasyon — `FM.083` (6 aylık periyodik pozitif kontrol):** Pozitif kontrol referans tablosunun her çalışmada tek tek mi girileceği yoksa tesis genelindeki güncel periyodik pozitif kontrol kaydından mı rapora bağlanacağı. *(Kullanıcı laboratuvara soracak.)*
- **Sonraki somut adım:** Kullanıcının `http://127.0.0.1:8799/studies` üzerinde 4 demo çalışmayı ve indirilen çıktıları incelemesi, Anoop/QA açık kararlarının netleşmesi ve `OPENAI_API_KEY` tanımlı ortamda gerçek el yazısı taramalarla canlı OCR doğrulaması yapılması; push/merge/deploy kullanıcı onayına bağlıdır.

### 15.12.2026 · Numune & Çalışma Takip Sağ Çekmece Rev.01 11 Adımlı Sıralı İş Akışı, Yeni Roller, GLPtoTLP Ayrımı ve FM.060 Sözleşme Üretimi

- **Dal ve taban:** Yerel geliştirme dalı `feat/sales-ops-workflow-rev01` (taban: `feat/acute-sensitization-cyto-e2e` @ `73cc0d5`, ayrı worktree: `nanoglp_sales_ops_wt`). Tasarım ve plan dokümanları: `NanoGlp/docs/superpowers/specs/2026-12-15-sales-ops-workflow-rev01-design.md`, `NanoGlp/docs/superpowers/plans/2026-12-15-sales-ops-workflow-rev01.md`. GitHub'a push, merge veya canlı dağıtım yapılmadı.
- **Kullanıcı kararları (15.12.2026):**
  - `+ Yeni Kayıt` ve **Adım 01 (`Satış Sorumlusu`)**: Eski TIIS/CoA OCR kutusu kaldırıldı; yalnızca **Teklif PDF'i** ve **Müşteri Onay Beyanı (sözleşme/mail görüntüsü)** OCR çalıştırılmadan (`run_ocr=false`) eklenir. *(Canlı doğrulama sırasında kullanıcı kararı: Teklif aşamasında numune henüz İstanbul'a ulaşmadığı ve miktar belirlenmediği için **Numune Fotoğrafı** Adım 01'den çıkarılıp **Adım 04** İstanbul'a geliş (`Evet`) sonrasına taşındı.)*
  - **Adım 02 (`Satış Sorumlusu`)**: TIIS, CoA, MSDS/SDS ve destekleyici belgeler **OCR ile** yüklenir ve boş teknik kutucuklar otomatik doldurulur (mevcut dolu TRM değerlerinin üzerine yazılmaz).
  - **Adım 03 (`GLP Test Birim Yöneticisi` — `PLANNING_COORDINATOR`)**: Belge inceleme + alan hesabı ve gerekli numune miktarı girişi; gerekçeli ret Adım 02'ye döndürür ve Adım 04+'ı kilitli tutar.
  - **Adım 04 (`Satış Destek Personeli` — `SALES_SUPPORT`)**: Ödeme durumu/tutarı ve *"Numune İstanbul'a geldi mi?"* sert kilidi (`Hayır` iken Adım 05 `HTTP 409` kilitli kalır; `Evet` kaydedilince Adım 05 açılır ve Numune Fotoğrafları yüklenebilir).
  - **Adım 05 (`GLP Laboratuvar Müdürü` — `GLP_LAB_MANAGER`)**: Analiz başlangıç/bitiş tarihi hem manuel hem protokolden otomatik hesaplanabilir; ayrıca Çalışma Yöneticisi `POST /studies/{id}/complete` ("Çalışmayı Bitir") tıkladığında gerçek bitiş tarihi (`facility_today()`) otomatik `SampleRecord.experiment_end_date` ve `rev01.steps["05"]["actual_completed_date"]` alanlarına yazılır (rapor tesliminden önce `stored_status` erken `COMPLETED` yapılmaz).
  - **Adım 06 (`Satış Destek Personeli`)**: `FM.060` Sponsor Sözleşmesi ön-dolumlu formu ve temiz kurumsal şablondan (`app/templates/fm060_sponsor_agreement_template.docx`, sıfır `T26004641IT`/`04.03.2026`/`MEASUR LABS` kalıntısı) gerçek `.docx` üretimi ve indirimi.
  - **Adım 07–08A (`Satış Destek Personeli`)**: Islak imzalı sözleşme yükleme (07), kargo fotoğrafı yükleme (08), zorunlu gerekçeli iptal kapısı (08A + erken iptal; iptalde `stored_status=CANCELLED`, tarih+personel otomatik, Adım 09/10, sevkiyat ve planlama kilitli).
  - **Adım 09 (`TRM_KABUL`/`TRM_ACCEPTANCE` + `PLANNING_COORDINATOR`)**: İki farklı kullanıcı kimliğiyle (`actor_id` aynı kişi 409 engelli) çift sevkiyat onayı, Adım 08'e gerekçeli iade ve onay sonrası Edirne teslim kaydı. Onay başladıktan/tamamlandıktan sonra Adım 01–08A ve 09 iadesi `HTTP 409` ile değişmez kilitlenir.
  - **Adım 10 (`Satış Destek Personeli`)**: Fatura yükleme ve ödeme güncelleme serbest (bitiş tarihine ≤ 7 gün kala kırmızı hatırlatma rozeti; eski/legacy devam eden kayıtlarda da Adım 10 kilitli olmadan fatura yüklenebilir).
  - **Yeni roller ve `GLPtoTLP` ayrımı:** `SALES_SUPPORT`, `GLP_LAB_MANAGER`, `GLPTOTLP` rolleri `RolePermission` kataloğuna tek seferlik idempotent `apply_sales_ops_role_update` ile eklendi; `SALES` etiketi `Satış Sorumlusu` yapıldı; `PLANNING_COORDINATOR` için `samples: WRITE` açılıp kod atama yetkisi buradan alındı. Çekmecenin en altındaki **TLP Talep Kodu** ve **GLP Çalışma Kodu** alanları yalnız `GLPTOTLP` ve `SYSADMIN` yetkisine bağlandı. Mevcut canlı kullanıcı hesaplarına otomatik rol atanmadı; atamalar Kullanıcı Yönetimi'nden yönetici tarafından yapılacaktır.
  - **Sağ çekmece tek birleşik akış (kullanıcı 15.12.2026 kararı):** Eski `▶ Satış ve sevkiyat işlemleri` (`SampleShipment`), katlanabilir `<details data-testid="legacy-lab-sections">`, `a) Satış ve Sevkiyat Özeti` ve tekrarlı eski `d) 11 Adımlı` akış arayüzden tamamen kaldırıldı. Hem yeni hem geçmiş kayıtlar tek kart tasarımında açılır: `01–10` (Satış, Sözleşme & Sevkiyat — `İlgili kişiler` Adım `01`'de, `Müşteri taahhüt tarihi` Adım `06`'da, OCR farkları Adım `02`'de) → `11` (TRM Teknik Kabul, Ekstraksiyon & Hayvan/Sarf) → `12` (Planlama, ÇY atama, `Study Plan (.docx)`, Hayvan Siparişi ve ÇY/KG Resmî Çalışma Planı İmzası) → `13` (Planlanan/Gerçekleşen Taslak Rapor, Müşteri Onayı, Final Ödeme/Çelişki Teyidi ve Final Rapor Onayları) → **en altta** `TLP Talep Kodu & GLP Çalışma Kodu`. Mevcut 99 kaydın hiçbir tarihi veya imzası silinmez; eksik Rev.01 adımları geriye dönük tamamlanabilir.
  - **Canlı tek-akış tarayıcı doğrulaması (`http://127.0.0.1:8798/samples`):** Hem geçmiş kayıt (`GLP2026-009`) hem yeni kayıt (`TLP2026-001` / `GLP2026-LIVE-01`) için `0` eski bölüm kalıntısı, `0` konsol/ağ hatası, Adım `11` (`Düzenle`/`Vazgeç`), `12` (`ÇY ata`), `13` (`Taslak tarihi gir`) ve en altta kod alanı doğrulandı; `119/119` frontend testi, `5/5` Rev.01 backend testi ve `npm.cmd run build` (`dist/assets/index-Cp1ChS8x.js`) geçti.
- **Doğrulamalar (izole geçici SQLite/uploads; canlı `nanolab_glp.db`, uploads veya kullanıcılar dokunulmadı; push/merge/deploy yapılmadı):**
  - **Backend izole testleri:** `test_sales_ops_workflow_rev01` (**5/5 PASS** — rol kataloğu, `GLPTOTLP` izolasyonu, tam 01→10 akışı, Adım 01 OCR'sız / Adım 02 OCR, Adım 03 iade döngüsü, Adım 04 İstanbul kilidi + numune fotoğrafı kilidi, Adım 05 otomatik bitiş, Adım 06 `FM.060` `.docx` içerik & sızıntı kontrolü, Adım 09 çift farklı kişi onayı + 08 iade, iptal + `/planning` 409 + `complete_study` bitiş tarihi senkronizasyonu, legacy Adım 10, post-approval 409 immutability, bypass engeli ve yeni rollerin iş yükü/ham veri/doğrudan çalışma oluşturma izolasyonu), ayrıca `test_request_code_tlp`, `test_sample_shipment`, `test_draft_intake_documents`, `test_acute_e2e`, `test_sensitization_e2e`, `test_cytotoxicity_mtt`, `test_protocol_registry_and_routing`, `test_manual_experiment_start`, `test_study_approvals`, `test_raw_data_verification` (**11/11 paket PASS**). (`test_sample_study_sync` 16/17 PASS — `test_new_sample_is_still_created_manually` taban `73cc0d5`'teki TLP otomatik kod atamasından kalan mevcut uyumsuzluktur.)
  - **Frontend testleri & derleme:** `node --test tests\*.test.mjs` -> **119/119 PASS** (`sales-ops-workflow-rev01.test.mjs` dahil); `npm.cmd run build` -> **EXIT 0** (`dist/assets/index-zvI_NrN-.js`).
  - **Bağımsız kod incelemesi:** 3 Critical, 7 Important ve 6 Minor bulgunun tamamı düzeltildi ve regresyon testleriyle doğrulandı.
  - **Canlı tarayıcı doğrulaması (`http://127.0.0.1:8798/samples`, izole `scratch/sales_ops_8798/nanoglp_sales_ops_8798.db`, 7 rol):** `+ Yeni Kayıt` (numune fotoğrafı yok, OCR kapalı), `TLP2026-001` Adım `02→03(ret→02→onay)→04(Hayır kilitli→Evet açık + numune fotoğrafı alanı)→05(28.12.2026 otomatik hesap)→06(FM.060 oluşturma & gerçek tarayıcı indirimi)`, `TLP2026-002` Adım `08A→09(koray.kabul + tby.yonetici çift onay)→10 açık`, legacy `GLP2026-009` 4 gün fatura hatırlatması + Adım 10 açık, `umut.kod` (`GLPTOTLP`) ile `GLP2026-LIVE-01` resmî kod ataması, `tby.yonetici` kod düzenleme engeli, `admin` tam erişim ve `/users` ekranında 3 yeni rolün görünürlüğü doğrulandı. İndirilen `FM060_Sponsor_Sozlesmesi_TLP2026-001.docx` (`61,668` bayt) Python `python-docx` ile okunarak 11/11 alan doğrulandı (`0` eksik, `0` şablon sızıntısı).
  - **Gerçek OCR sınırı (açık bildirim):** Yerel ortamda `OPENAI_API_KEY` tanımlı olmadığı için Adım 02 canlı Vision OCR okuması test ortamında sentetik/seed OCR çıktısıyla doğrulandı; gerçek PDF OCR testi `OPENAI_API_KEY` tanımlı ortamda yapılacaktır.
- **Sonraki somut adım:** Kullanıcının `http://127.0.0.1:8798/samples` üzerinde 7 rol hesabıyla çekmece akışını ve yeni rol listesini kontrol etmesi; onayı sonrası dalın GitHub'a push / PR / canlı geçiş planına alınması (mevcut `http://127.0.0.1:8799` sunucusu da dokunulmadan açık bırakıldı). *(15.12.2026: Paket A + Paket B `origin/main` @ `c446070` olarak birleştirilip pushlandı; taslak PR #25 `feat/odoo-sso-user-mapping` dokunulmadan bırakıldı.)*

### 15.12.2026 · Tek Seferlik Study Status Excel CLI Aktarım Betiği (`import_study_status_once.py`)

- **Dal ve taban:** Yerel geliştirme dalı `feat/one-time-study-status-importer` (taban: `origin/main` @ `c446070`, ayrı worktree: `nanoglp_excel_import_wt`). Tasarım ve plan dokümanları: `NanoGlp/docs/superpowers/specs/2026-12-15-one-time-excel-importer-design.md`, `NanoGlp/docs/superpowers/plans/2026-12-15-one-time-excel-importer.md`. GitHub'a push, merge veya canlı sunucu işlemi yapılmadı; kaynak Excel ve gerçek DB Git'e eklenmedi.
- **Kullanıcı kararları (15.12.2026):**
  - Arayüzdeki toplu Excel aktarımı (`/api/v1/samples/import-excel`) **geri açılmadı**; yalnızca sunucu terminalinden tek seferlik çalıştırılacak salt-CLI aktarım betiği (`NanoGlp/backend/scripts/import_study_status_once.py` + `NanoGlp/backend/app/services/study_status_once_importer.py`) hazırlandı.
  - Mevcut canlı veritabanındaki kayıtlara **hiçbir güncelleme veya silme yapılmaz**; yalnız veritabanında olmayan yeni kayıtlar eklenir.
  - Eklenen her test satırı için (aynı numunenin birden çok testi dahil) sıradaki `TLP{YEAR}-{NNN}` talep numarası otomatik atanır (`study_code = intake_request_code = TLP...`, `needs_official_code = True`); Excel'de çalışma kodu varsa `official_study_code` olarak düzenlenebilir şekilde yazılır, yoksa boş kalır (`GLPTOTLP` ve `SYSADMIN` her iki kodu çekmece altından düzenleyebilir).
  - Hem `GLP Medikal` hem `Fiziksel Kimyasal non-GLP` sekmesindeki eksik kayıtlar (kodsuz Non-GLP satırları dahil; boş firma hücreleri tahminle doldurulmadan `None` bırakılarak) aktarılır.
- **Güvenlik, mükerrerlik ve bütünlük korumaları:**
  - İki katmanlı mükerrerlik koruması: (1) normalize çalışma kodu (Türkçe `İ`/`ı` ve Unicode tire normalizasyonu, `/` bileşik kod açılımı; `SampleRecord` + `Study` tüm kod sütunları) ve (2) kodsuz satırlarda `workflow._excel_source` kaynak izi + `(sponsor/fatura, ürün, analiz)` (farklı `test_item_code` ayrımıyla), `(test_item_code, analiz)`, firması boş `(ürün, analiz, satışçı)` ve kısmi parmak izleri. Böylece yeni Excel'de kodu `-` yapılmış `Inceler Medikal / Membrane (TI-2026-0032)` satırları (`GLP2026-083..087`) çift kayıt üretmeden atlanır.
  - `sample_service.py`: `import_study_status_once` kaynaklı yeni kayıtlara eski `SPONSOR_AGREEMENT_CATALOG` sözleşme tarih/gecikmesi geriye dönük bağlanmaz; `compute_next_study_codes` ve `build_summary` artık `official_study_code` alanını da tarar.
  - CLI korumaları: varsayılan `--dry-run` (`PRAGMA query_only=ON`, sıfır yazma); `--apply` için `--confirm-backup` ve `--snapshot-date YYYY-MM-DD` zorunlu; eksik/boş DB dosyasında yeni dosya oluşturmaz; tam tablo+sütun+benzersiz indeks ön kontrolü yapar; `BEGIN IMMEDIATE` tek atomik kilit içinde yeniden planlayıp yazar ve öncesi/sonrası `PRAGMA integrity_check = ok` doğrular.
- **Doğrulamalar (izole geçici SQLite; gerçek `nanolab_glp.db` ve canlı sunucu dokunulmadı):**
  - Bağımsız adversarial kod incelemesinde tespit edilen 4 Critical, 5 Important ve 5 Minor bulgunun tamamı düzeltildi ve regresyon testleriyle kapandı.
  - `tests/test_one_time_excel_importer.py` (**13/13 PASS**) + bağlı regresyonlar (`test_report_delivery_and_overdue` 7/7, `test_uat_round2_fixes` 2/2, `test_request_code_tlp` 3/3, `test_sales_ops_workflow_rev01` 5/5, `test_clean_pilot_startup` 10/10, `test_sample_shipment` 5/5) + gerçek `Study Status last version GLP.xlsx` izole simülasyonu (`140` satır: `93` kod eşleşmesi atlandı, `5` Inceler `GLP2026-083..087` parmak iziyle atlandı, `42` yeni kayıt `TLP2026-002..TLP2026-043` eklendi, `98` mevcut kayıt %100 dokunulmadı, `ForenScope` `is_overdue=False`/`commit=None`, 2. `--apply` çalıştırmasında `0` ekleme / %100 idempotent, `GLPTOTLP` kod düzenleme ve Excel dışa aktarma doğrulandı).
- **Sonraki somut adım:** Kullanıcının onayıyla dalı `main`'e birleştirip pushlamak, ardından kullanıcının SSH üzerinden canlı Docker sunucusunda WAL-tutarlı yedek alıp önce `--dry-run`, onay sonrası `--apply --confirm-backup --snapshot-date 2026-12-15` çalıştırıp geçici Excel dosyasını silmesi. *(15.12.2026: `origin/main` @ `fd52b36` olarak pushlandı.)*

### 16.12.2026 · Numune & Çalışma Takip — Satış Sorumlusu Sütunu ve Kişi Bazlı Filtre

- **Dal ve taban:** Yerel geliştirme dalı `feat/sales-manager-column-and-filter` (taban: `origin/main` @ `fd52b36`, ayrı worktree: `nanoglp_sales_filter_wt`). Veritabanı şema değişikliği yok; mevcut `SampleRecord.sales_manager` sütunu kullanıldı. Kullanıcı kararıyla Satış Destek sütunu eklenmedi, yalnız **Satış Sorumlusu** eklendi.
- **Uygulanan değişiklikler:**
  - `SampleTracking.jsx` + `frontend/src/utils/salesManagerFilter.js`: **Çalışma Yöneticisi** sütununun hemen yanına **Satış Sorumlusu** sütunu eklendi; filtre çubuğuna Türkçe büyük/küçük harf duyarsız gruplamalı (`İlknur Toklu` / `İlknur TOKLU` tek kişi) **Satış Sorumlusu** kişi filtresi (`sales-manager-filter`) eklendi. Filtre; tüm üst KPI kartları, ÇY açık çalışma dağılımı, GLP/Non-GLP sayacı, durum butonları ve `Taslak Raporu Geciken` dahil alt aşama sayaçlarıyla tam eşli çalışır.
  - `SalesOpsWorkflow.jsx` (Adım `01`) + `SampleTracking.jsx` (`+ Yeni Kayıt`) + `endpoints/samples.py` (`sales_managers`) + `sales_ops_workflow.py` (`sample_snapshot.sales_manager` + alt testlere ortak alan senkronizasyonu): mevcut ve yeni kayıtlarda Satış Sorumlusu çekmeceden de görüntülenip otomatik tamamlamalı (`datalist`) olarak düzenlenebilir.
- **Doğrulamalar:** Frontend `node --test tests\*.test.mjs` (**121/121 PASS**, yeni `sales-manager-column-and-filter.test.mjs` dahil) + `npm run build` (**EXIT 0**, `dist/assets/index-zDPlo-6d.js`) + Backend `test_sales_ops_workflow_rev01` (5/5 PASS). Push/merge/deploy yapılmadı.
- **Sonraki somut adım:** Kullanıcının onayıyla `main`'e pushlamak (taslak PR'lara dokunulmadan).

### 18.12.2026 · Ağaç Tabanlı Yetkilendirme (Yetki Ağacı), Kişi Bazlı Özel Yetkiler ve Veri Gizleme

- **Dal ve taban:** Yerel geliştirme dalı `feat/tree-authorization` (taban: `origin/main` @ `6a8a302`, ayrı worktree: `nanoglp_tree_auth_wt`; son kod commit'i `4975ce7`). Tasarım ve plan dokümanları: `NanoGlp/docs/superpowers/specs/2026-12-18-tree-authorization-design.md`, `NanoGlp/docs/superpowers/plans/2026-12-18-tree-authorization.md`. GitHub'a push, merge veya canlı sunucu işlemi yapılmadı; Draft PR `#25` (`feat/odoo-sso-user-mapping`) dokunulmadı.
- **Mimari ve kullanıcı kararları (18.12.2026):**
  - **Yaklaşım A (katkılı genişletme):** Mevcut `RolePermission` (`parent_role_code`, `node_type`, `sort_order`, `capability_permissions`), `User` (`custom_capability_permissions`) ve `user_role_memberships` korunarak ağaç hiyerarşisi eklendi. Canlı DB geçişi tamamen katkılı (`ALTER TABLE ADD COLUMN`); canlı açılışta mevcut hesap, parola, rol veya izinler sıfırlanmaz.
  - **Varsayılan Organizasyon Ağacı:** `Yönetim` (`DEPT_MANAGEMENT`: `EXECUTIVE`, `TFM`), `Satış` (`DEPT_SALES`: yeni `SALES_MANAGER` Satış Müdürü, `SALES`, `SALES_SUPPORT`), `Planlama ve Numune Kabul` (`DEPT_PLANNING_INTAKE`: `GLP_LAB_MANAGER`, `PLANNING_COORDINATOR`, `TRM_KABUL`), `Laboratuvar` (`DEPT_LAB`: `STUDY_DIRECTOR`, `TECHNICIAN`, `VET`, `ANALYST`), `Raporlama` (`DEPT_REPORTING`: `QA`), `Sistem Yönetimi` (`DEPT_SYSTEM`: `SYSADMIN`), gizli `Eski / Geçiş Rolleri` (`DEPT_LEGACY`). Departman düğümleri alt gruplara izin akıtmaz (kademesiz).
  - **Tek Kaynak Yetki Kataloğu (`permission_catalog.py`):** 9 ekran + 36 aksiyon/iş akışı/veri görünürlüğü yetkisi `GET /api/v1/users/permission-catalog` ve `GET /api/v1/users/auth-tree` üzerinden dinamik sunulur. `AGENTS.md`'ye yeni eklenen ekran/aksiyon/hassas alanların bu kataloğa otomatik kaydedilmesi kalıcı kural olarak işlendi.
  - **Kişi Bazlı 3 Durumlu İstisna (`INHERIT / ALLOW / DENY`):** `DENY` çoklu grup mirasından daima baskındır. Sunucu tarafında `permission_redaction.py` ile `visibility.financials`, `visibility.customer_contact`, `visibility.commercial_docs`, `visibility.sales_notes` ve `visibility.audit_logs` tüm API yanıtlarında, dosya indirmelerinde (`403`), Excel çıktısında ve delegeli Denetim İzi kayıtlarında (SQL `?q=` yan kanal koruması dahil) maskelenir; gizli alanlar varken kayıt/Adım 01–04 kaydedildiğinde DB verileri silinmez.
  - **Güvenlik ve GLP değişmezleri:** Ağaç/rol CRUD, kullanıcı rol ataması ve `custom_screen_permissions` / `custom_capability_permissions` düzenlemeleri sıkı `SYSADMIN` yetkisine kilitlendi; `GET /auth-tree` ve `GET /roles` salt-okunur çalışır; `require_yigit_kadir`, `GLP_LAB_MANAGER` dışlaması, `CY != KG`, `SALES_MANAGER` laboratuvar/iş yükü dışlaması ve sevkiyat çift imza kuralları korundu.
- **Doğrulamalar (geçici izole SQLite; gerçek `nanolab_glp.db` ve canlı sunucu dokunulmadı):**
  - Bağımsız `pro` bütün-dal kod incelemesinde tespit edilen 5 Critical, 6 Important ve 2 Minor bulgunun tamamı TDD ile kapatıldı (`4975ce7`).
  - Backend: `test_tree_authorization.py` (8/8), `test_sample_shipment.py` (5/5), `test_sales_ops_workflow_rev01.py` (10/10), `test_system_audit_trail.py` (tümü PASS), `test_quote_samples_hierarchy.py` (6/6), `test_raw_data_verification.py` (15/15), `test_user_access_logs.py` (6/6), `test_personnel_contact.py` (PASS), `test_email_identity.py` (10/10), `test_request_code_tlp.py` (3/3), `test_one_time_excel_importer.py` (13/13) — **tamamı PASS**.
  - Bilinen dal-öncesi/kapsam-dışı test notu: `test_sample_study_sync.py` `(["SALES"], "NONE")` alt testi yeni tasarım gereği `samples=NONE` ekranını gerçekten gizlediği için artık `samples` döndürmez; `test_fm084.py` (4 `display_study_code`), `test_multiple_user_roles.py:81` (`['samples'] != []`), `test_operation_plan_xlsx.py` (10 test — `main`'deki export audit log kaydı), `test_acute_e2e.py:200`, `test_live_facility_date.py` (2 test), `test_tiis_ocr_test_matching.py:494` dal öncesi mevcut durumlardır.
  - Frontend: `node --test tests/*.test.mjs` (**141/141 PASS**) + `npm.cmd run build` (**EXIT 0**, `dist/assets/index-DK0697m4.js`).
  - Canlı Tarayıcı E2E (`http://127.0.0.1:8796`, izole geçici DB, 14 kullanıcı + 2 demo numune): `yigit` ile 6 departmanlı Yetki Ağacı, çift dallı `Selin Balcan`, `Umut`/`Anoop` istisna rozetleri, `Esra` için `Ödeme Tutarı / Fatura -> Gizle` kaydı + sayfa yenileme kalıcılığı, `esra` oturumunda `GLP2026-099` üzerinde `95.000`/`INV-2026-0099` ve finansal rozetlerin hem UI hem API'den tamamen kalkması ve `yigit` oturumunda `Denetim İzi` `UPDATE_USER` (`Visibility.financials: DENY`) kaydı doğrulandı (`BROWSER_HOST_FACTS`: `visited_origins: http://127.0.0.1:8796`, sıfır konsol hatası, sıfır yetkili 4xx/5xx).
- **Sonraki somut adım:** Kullanıcının `http://127.0.0.1:8796` üzerinde Yetki Ağacını ve özel yetki/gizleme davranışını inceleyip onaylaması; ardından kullanıcı onayıyla `main`'e birleştirme/push ve 2. konuya geçiş.

### 22.12.2026 · Bağlı Yönetici Hiyerarşisi (`users.manager_id`) ve Teknisyen (Ekstraksiyon) Rolü (`EXTRACTION_TECHNICIAN`)

- **Dal ve commit zinciri:** Aynı geliştirme dalı `feat/tree-authorization` (`nanoglp_tree_auth_wt`; önceki taban `eb07056`). Tasarım & plan: `c3c7b35` (`NanoGlp/docs/superpowers/specs/2026-12-22-extraction-role-and-manager-hierarchy-design.md`, `NanoGlp/docs/superpowers/plans/2026-12-22-extraction-role-and-manager-hierarchy.md`). Uygulama commit'leri: `20d18ad` (yönetici hiyerarşisi & döngü koruması), `6855de4` (`EXTRACTION_TECHNICIAN` rolü & planlama yönlendirmesi), `cb343fd` (Yetki Ağacı & Kullanıcı Yönetimi arayüzü), `80daf32` (bağımsız `pro` kod incelemesi bulguları C1–C3, I1–I6, M1–M3). GitHub'a push, merge veya canlı sunucu işlemi yapılmadı; Draft PR `#25` (`feat/odoo-sso-user-mapping`) dokunulmadı.
- **Uygulanan kapsam ve kullanıcı kararları (22.12.2026):**
  - **Teknisyen rolü netliği:** Mevcut `TECHNICIAN` (`Teknisyen`) rolü `DEPT_LAB` altında doğrudan kullanılabilir durumdadır; canlı DB'deki mevcut demo hesaplara açılışta müdahale edilmez (yönetici canlıda yeni 2 teknisyene `Teknisyen` rolünü doğrudan atayıp eskileri pasife alacaktır).
  - **Bağlı Yönetici Hiyerarşisi & Eskalasyon Zinciri (`users.manager_id`):** `users` tablosuna katkılı nullable `manager_id` sütunu ve `ix_users_manager_id` indeksi eklendi (`_ensure_sqlite_columns` ile mevcut canlı DB'ye veri kayıpsız geçiş). `POST/PUT /api/v1/users` sıkı `SYSADMIN` kontrolü, kendini/döngüsel atama reddi (`400`), `AuditLog` Türkçe alan farkı (`Bağlı Yönetici`, `Bağlı Yönetici ID`, silmede `cleared_subordinate_ids`) ve `DELETE /users/{id}` sırasında alt çalışanların `manager_id` temizliği (`updated_at` güncellenerek) eklendi. Her kullanıcı yanıtında hesaplanan `escalation_chain` en sonda otomatik aktif `SYSADMIN` son basamağıyla (`Teknisyen → Ezgi Nur Akın → Emine → Yiğit Kadir (Otomatik Son Basamak)`) biter; Yetki Ağacı'nda ve Kullanıcı Oluştur/Düzenle penceresinde canlı önizlemeli olarak yönetilir.
  - **Yeni Sistem Rolü `EXTRACTION_TECHNICIAN` (`Teknisyen (Ekstraksiyon)`):** `DEPT_LAB` altında tanımlandı (`my_tasks: WRITE`, tezgâh erişimiyle `samples: READ`, `studies.raw_data_entry: True`, `studies.raw_data_verify` hariç). Çift rollü Koray (`TRM_KABUL` + `EXTRACTION_TECHNICIAN`) senaryosunda Numune Kabul yetkisi korunur, ekstraksiyon görevleri için `Personel İş Yükü` / `Bugünkü Görevlerim` havuzuna girer ve tüm GLP ekstraksiyon adımlarına (`ISO_10993_23_IC` #2, `ISO_10993_10_SENS` #2/#6/#10, `ISO_10993_11_ACUTE` #2, `ISO_10993_11_PYRO` #2, `ISO_10993_11_SUBACUTE` #2, `ISO_10993_11_SUBCHRONIC` #2 ve şimdilik `PROTOCOL_NOT_READY` durumunda kalan `ISO_10993_4_HEMO` #1) atanır; uygulama/gözlem/terminasyon gibi genel `TECHNICIAN` adımlarına ve ekstraksiyon-dışı yedek havuzuna kesinlikle atanmaz. Veritabanında aktif `EXTRACTION_TECHNICIAN` yoksa (canlıda atama yapılana dek) `TECHNICIAN` havuzuna güvenli geri dönüş yapılır ve mevcut devam eden çalışmalarda yanlış `CRITICAL` çakışma üretilmez. Adım bazlı ham veri girişi (`raw_data_verification.py`) ve adım durum güncellemesi (`planning.py`) çift rollü `TRM_KABUL` + `EXTRACTION_TECHNICIAN` için yalnız kendi atanmış adımına kilitlendi (`403` izolasyonu).
  - **Sonraki faz yol haritası notu (24 saatlik otomatik eskalasyon bildirimleri):** Bu turda yalnız kişi hiyerarşisi (`users.manager_id` / `escalation_chain`) kuruldu; 24 saatlik otomatik uygulama içi + e-posta bildirim tetikleri kullanıcının ileteceği olay listesine göre bir sonraki fazda mevcut `RawDataNotificationConfig` / `RawDataComplianceAlert` altyapısı üzerine kurulacaktır.
- **Doğrulamalar (geçici izole SQLite; gerçek `nanolab_glp.db` ve canlı sunucu dokunulmadı):**
  - Bağımsız `pro` kod incelemesi (`eb07056..cb343fd`): 3 Critical (C1–C3), 6 Important (I1–I6) ve 3 Minor (M1–M3) bulgunun tamamı kapatıldı (`80daf32`).
  - Backend: `test_tree_authorization.py` (**10/10 PASS** — hiyerarşi, döngü engeli, silme temizliği, `EXTRACTION_TECHNICIAN` yönlendirme/geri dönüş/adım izolasyonu), `test_raw_data_verification.py` (**15/15 PASS**), `test_sensitization_e2e.py` (**3/3 PASS**), ayrıca ön koşuda `test_sample_shipment.py`, `test_sales_ops_workflow_rev01.py`, `test_personnel_contact.py`, `test_email_identity.py` (**tamamı PASS**).
  - Frontend: `node --test tests/*.test.mjs` (**142/142 PASS**) + `npm.cmd run build` (**EXIT 0**, `dist/assets/index-DR31Anqv.js`).
  - Canlı Tarayıcı E2E (`http://127.0.0.1:8796`, izole geçici DB, 15 kullanıcı + `GLP2026-DEMO`, `BROWSER_HOST_FACTS`: `visited_origins: http://127.0.0.1:8796`, `blocked_origins: none`, sıfır konsol/sayfa hatası): `/users` Yetki Ağacı'nda `Laboratuvar → Teknisyen (Ekstraksiyon) → Koray` görünümü, `Teknisyen 1` canlı eskalasyon zinciri (`Teknisyen 1 → Ezgi Nur Akın → Emine → Yiğit Kadir (Otomatik Son Basamak)`), `Teknisyen 2` yöneticisinin `Ezgi Nur Akın` olarak kaydedilip yenileme sonrası kalıcı olması, `/audit-logs` Türkçe `Bağlı Yönetici (Boş → Ezgi Nur Akın)` kaydı ve `/planning` (`GLP2026-DEMO` / `ISO 10993-23`) önizlemesinde `G2 72 Saatlik Ekstraksiyon Kurulumu → Koray`, `G5–G8` uygulama/gözlem/ötenazi → `Teknisyen 1` (Koray atanmadan) ayrımı doğrulandı.
- **Sonraki somut adım:** Kullanıcının `http://127.0.0.1:8796` üzerinde Yetki Ağacı, yönetici hiyerarşisi ve planlama önizlemesini incelemesi; ardından sıradaki çalışma olarak Laboratuvar tarafı sağ çekmece tasarımına geçilmesi (canlıya çıkış/push kullanıcı onayıyla yapılacaktır).

### 22.12.2026 · Edirne Laboratuvar Sağ Çekmecesi, İki Sekmeli İş Akışı ve Çok Aşamalı Onay Zinciri (Rev.02)

- **Dal ve commit zinciri:** Geliştirme dalı `feat/tree-authorization` (`nanoglp_tree_auth_wt`; önceki taban `c04671a`). Tasarım & plan: `203cd59` (`NanoGlp/docs/superpowers/specs/2026-12-22-lab-drawer-and-approval-workflow-design.md`, `NanoGlp/docs/superpowers/plans/2026-12-22-lab-drawer-and-approval-workflow.md`). Uygulama commit'leri: `040e49d` (Rev.02 yetkileri, Koray finansal görünürlüğü, Emine-özel hayvan redaksiyonu), `7a445fc` (Adım 05 test bazlı ay onayı, çift kargo fotoğrafı, otomatik Edirne teslim tarihi, Adım 10 ödeme kapısı, FM.060 + 3 Draft Study Plan DOCX), `c1ac341` (ÇY taslak → Emine operasyonel plan onayı/revizyon talebi, `StudyStatus.REPORTING` + kapasite serbest bırakma), `0dcb632` (Adım 11–16 sıralı Lab Ops motoru, Emine 3+1 hayvan belgeleri, Koray taslak/final rapor gönderimi, legacy bypass korumaları), `4c49722` (iki sekmeli sağ çekmece, `LabOpsWorkflow.jsx`, `Planning.jsx` onay/revizyon arayüzü), `a72e175` (bağımsız `pro` bütün-dal kod incelemesi bulguları C1–C7, I1–I14 ve Minor düzeltmeler + TDD regresyonları). GitHub'a push, merge veya canlı sunucu işlemi yapılmadı; Draft PR `#25` (`feat/odoo-sso-user-mapping`) dokunulmadı.
- **Uygulanan kapsam ve kullanıcı kararları (22.12.2026):**
  - **İki Sekmeli Rol Odaklı Sağ Çekmece (Yaklaşım B):** `[Satış & Sevkiyat (01–10)]` ve `[Laboratuvar & Raporlama (11–16)]` sekmeleri, üstte her zaman görünür salt-okunur `Tahmini Analiz Dönemi` rozeti, rol ve bekleyen aksiyona göre akıllı varsayılan sekme ve sekme bazlı aksiyon sayacı eklendi. Alt kısımdaki `TLP / GLP` kod yönetim çubuğu (`GLPTOTLP` + `SYSADMIN`) korundu.
  - **Rev.02 Kesim Sınırı (Grandfathering):** Yeni sert kapılar yalnızca Rev.02 sonrası açılan kayıtlarda (`lab_rev02.enforced=True`) uygulanır; mevcut canlı kayıtlar (`enforced=False`) geriye dönük engellenmez. Canlı DB geçişi katkılıdır; açılışta mevcut hesap, parola, rol ayarı veya çalışma verisi sıfırlanmaz.
  - **Rol & Veri İzolasyonu:**
    - Edirne ekibinde finansal görünürlük (`visibility.financials`) yalnızca **Emine (`GLP_LAB_MANAGER`)** ve **Koray (`TRM_KABUL`/`TRM_ACCEPTANCE`)** için açıktır; `STUDY_DIRECTOR`, `QA`, `TECHNICIAN` ve `EXTRACTION_TECHNICIAN` rollerinden maskelenir.
    - **Satış** rolü Adım 05 kartını iş akışında görmez (`visible_in_stepper=False`, test detayları sızdırılmaz); yalnızca üstteki salt-okunur `Tahmini Analiz Dönemi` rozetini görür.
    - **Adım 13 Hayvan Siparişi & 3+1 Kabul Belgeleri (`lab.animal_order_manage`):** Yalnızca **Emine (`GLP_LAB_MANAGER`)** ve `SYSADMIN` görebilir, düzenleyebilir ve belge indirebilir; diğer tüm rollerde Lab Ops JSON'undan, numune detayından, Excel çıktısından, dosya indirmelerinden (`403`) ve Denetim İzi (`GET /audit-logs` SQL seviyesi dahil) kayıtlarından tamamen dışlanır.
  - **Satış & Sevkiyat (Adım 05, 09, 10) & DOCX İzolasyonu:**
    - Adım 05'te Emine her alt test için ÇY atar → ÇY `YYYY-AA` ay aralığını girer → Emine onaylar veya gerekçeyle iade eder. FM.060 Sponsor Sözleşmesi tüm testlerin ortak kapsayıcı dönemini (`min → max`), her alt testin Draft Study Plan Word çıktısı (Bölüm 4) ise **yalnız o testin** onaylı ay aralığını (`AA.YYYY`) yazar; operasyonel tarihler ile Draft/Final Raporlar kesinlikle etkilenmez.
    - Adım 09'da kargo fotoğrafı **Kargo İç Görsel** (`shipment_photo_inside`) ve **Kargo Dış Görsel** (`shipment_photo_outside`) olarak ikiye ayrıldı; Koray için tarih girişi olmayan tek tık **Edirne'de Teslim Aldım** butonu (`facility_today()` otomatik, tekrar tetiklemeye karşı kilitli) eklendi.
    - Adım 10, Adım 04 tamamlandıktan sonra erken/peşin ödemelerde de açılır; **Ödeme Tamamlandı** onayı için fatura yüklemesi zorunludur (`422`) ve tüm alt testlerde Adım 15'i açar.
  - **Laboratuvar & Raporlama (Adım 11–16) & `StudyStatus.REPORTING`:**
    - Adım 11 (`TRM Teknik Kabul`, Koray): Edirne teslimi ile açılır, TIIS ön-doldurmalı alanlar + `test_item_code` ile `Kabul edildi` statüsüne geçer ve kardeş testlere senkronize olur.
    - Adım 12 (`Çalışma Adı & Etik Kurul Onayı`, atanmış ÇY) ve Adım 13 (`Hayvan Siparişi & 3+1 Belge`, Emine + SYSADMIN): `NON-GLP` ve `uses_animals=False` (In Vitro) çalışmalarda otomatik `Uygulanmaz` olarak atlanır. Adım 13B'de 3 zorunlu belge (`Hayvan Teslim`, `Hayvan Uygunluk`, `Dezenfeksiyon`) + `Hayvanlarda sorun yok` / `Hayvanlarda sorun var` seçimi bulunur; sorun varsa 4. zorunlu belge (`Sorun / Hasar Tutanağı`) zorunlu hale gelir.
    - Adım 14 (`Gerçek Çalışma Planlama` & `Resmî Study Plan`): Atanmış ÇY yalnız `DRAFT` takvim oluşturur (`/approve` → `403`); **Emine (`planning.lab_manager_approve`)** onaylar veya `POST /planning/studies/{id}/request-revision` ile gerekçeli tarih revizyonu ister. Resmî Study Plan belge imzaları `ÇY + QA` olarak korunur.
    - `POST /studies/{id}/complete`, Rev.02 çalışmalarını `StudyStatus.REPORTING` ("Rapor Aşamasında") statüsüne alır; personel/cihaz/oda kapasitesi serbest bırakılır, çalışma henüz `Biten` olarak kapanmaz.
    - Adım 15 (Koray, Adım 10 ödeme kapılı): 15A `Taslak Rapor Gönderildi` → 15B zorunlu müşteri onay maili/beyanı yüklemesiyle `Taslak Rapor Onaylandı` (dijital ham veri doğrulaması hazırsa arka planda `RawDraftApproval` otomatik eşlenir, hazır değilse bloklamaz).
    - Adım 16: 16A'da `SD + TBY + QA` 3 ayrı yetkili onay verir (`READY_FOR_DISPATCH`) → 16B'de Koray `Final Rapor Gönderildi` dediğinde hem `SampleRecord.stored_status = "COMPLETED"` hem `Study.status = StudyStatus.COMPLETED` atomik olarak kapanır.
- **Açık Takip Notu / Kullanıcıya Hatırlatma (Teknik Karar #5):**
  - **Koray Adım 15B (`Taslak Rapor Müşteri Onayı`) ↔ Dijital Ham Veri Doğrulaması (`RawDraftApproval`) ilişkisi:** Mevcut Rev.02 uygulamasında Koray'ın Adım 15A/15B akışı ödeme tamamsa dijital ham veri girişine takılmadan çalışır (dijital ham veri doğrulaması tamamsa arka planda otomatik `RawDraftApproval` senkronize eder). Kullanıcı bu kuralı detaylı düşünüp ileride tekrar değerlendirmek istediğini özellikle not ettirdi; bir sonraki değerlendirmede pilot protokollerde (örn. ISO 10993-23 IC) dijital ham veri doğrulamasının zorunlu kapı olup olmayacağı netleştirilecektir.
- **Doğrulamalar (geçici izole SQLite; gerçek `nanolab_glp.db` ve canlı sunucu dokunulmadı):**
  - Bağımsız `pro` bütün-dal kod incelemesi (`c04671a..4c49722`): **7 Critical (C1–C7)**, **14 Important (I1–I14)** ve **Minor** bulguların tamamı kapatıldı (`a72e175`).
  - Backend (12 regresyon paketi, izole geçici SQLite, `test_sample_shipment` ayrı süreçte): `test_lab_rev02_workflow` (**8/8 PASS**), `test_sales_ops_workflow_rev01` (**8/8 PASS**), `test_tree_authorization` (**10/10 PASS**), `test_system_audit_trail` (**PASS**), `test_quote_samples_hierarchy` (**6/6 PASS**), `test_study_approvals` (**5/5 PASS**), `test_protocol_registry_and_routing` (**6/6 PASS**), `test_cytotoxicity_mtt` (**7/7 PASS**), `test_animal_order` (**2/2 PASS**), `test_manual_experiment_start` (**14/14 PASS**), `test_sample_shipment` (**5/5 PASS**), `test_docx_isolation` (**12/12 PASS**).
  - Frontend: `node --test tests/*.test.mjs` (**150/150 PASS**, 0 fail) + `npm.cmd run build` (**EXIT 0**, `dist/assets/index-DKHsHT5p.js`).
  - Canlı 6-Rol Tarayıcı E2E (`http://127.0.0.1:8796`, izole `preview_tree_auth_8796.db`, 16 kullanıcı + `TLP2026-R02` çok testli Rev.02 + `TLP2026-R02B` + `GLP2026-099`, 0 konsol/500 hatası, `BROWSER_HOST_FACTS`: `visited_origins: http://127.0.0.1:8796`, `blocked_origins: none`, görsel kanıt `final_step_41.png` incelendi): `esra` (Sekme 1 varsayılan, `02.2027 – 05.2027` üst rozet, Adım 05 gizli, Adım 13 gizli), `ezgi` (Adım 10 finansallar gizli, Adım 13 gizli, Adım 12 etik PDF önizleme, Planlama'da onay/revizyon butonu yok), `selin` (Adım 10 finansallar & Adım 13 gizli), `koray` (Adım 10 finansallar görünür, Adım 09 tek tık tarihsiz `Edirne'de Teslim Aldım` + iç/dış kargo slotları, Adım 13 gizli, Adım 11/15/16 görünür), `emine` (Adım 05 + Adım 10 finansallar, `GLP2026-R02-CYTO` In Vitro Adım 12/13 `Uygulanmaz`, `GLP2026-R02-IC` Adım 13B `Hayvanlarda sorun var` seçilince 4. zorunlu `Sorun / Hasar Tutanağı` alanının dinamik açılması, Adım 14 & `/planning` `Çalışma Planını Onayla` + `Tarih Revizyonu İste`), `yigit` (`Denetim İzi`, iki sekme, Adım 13 tam erişim) doğrulandı.
- **Sonraki somut adım:** Kullanıcının `http://127.0.0.1:8796` üzerinde 6 rol ile canlı inceleme yapması, Teknik Karar #5 (Koray Adım 15B ↔ dijital ham veri doğrulaması) hakkındaki kararını netleştirmesi ve onayıyla `feat/tree-authorization` dalının `main`'e birleştirilmesi / canlıya geçişi.

### 23.12.2026 · `Rapor aşamasında` Üst Statüsü, `Tamamlandı` Adlandırması, SYSADMIN Toplu/Tekil Durum Düzeltme, Tüm Belge Silme Butonları ve Yükleme Depolama Sıkılaştırması

- **Dal ve commit zinciri:** Geliştirme dalı `feat/tree-authorization` (`nanoglp_tree_auth_wt`; önceki taban `a72e175` → `29becb0` Seçenek A eski kayıtlar için birleşik LabOps sekmesi + `AddQuoteSampleModal` TIIS/MSDS OCR kutuları). Tasarım & plan: `b4a13d2` (`NanoGlp/docs/superpowers/specs/2026-12-23-status-override-reporting-doc-delete-storage-design.md`, `NanoGlp/docs/superpowers/plans/2026-12-23-status-override-reporting-doc-delete-storage.md`). Uygulama commit'leri: `b105e83` (PyMuPDF görsel küçültme, SHA-256 tekilleştirme, diskten fiziksel silme), `3593bec` (`REPORTING` üst statüsü, `Tamamlandı` etiketi, SYSADMIN tekil/toplu manuel durum API), `4ffe6a1` (SalesOps/LabOps/Step 02 belge silme uç noktaları & RBAC), `40cf9dc` (frontend arayüz & testler), `9d34e21` (bağımsız `pro` adversarial kod incelemesi bulguları C1–C4, I5–I14 ve Minor düzeltmeler + regresyonlar). GitHub'a push, merge veya canlı sunucu işlemi yapılmadı; Draft PR `#25` (`feat/odoo-sso-user-mapping`) dokunulmadı.
- **Uygulanan kapsam ve kullanıcı kararları (23.12.2026):**
  - **`Rapor aşamasında` (`REPORTING`) Üst Statüsü & `Biten` → `Tamamlandı`:** Durum çubuğu `Tüm Durumlar · Devam eden · Rapor aşamasında · Planlanan · Beklenen · Tamamlandı · İptal` sırasına güncellendi. Dijital `StudyStatus.REPORTING` ile deney bitiş tarihi geçmiş / taslak raporu gönderilmiş / müşteri incelemesinde veya onayında olup finali gönderilmemiş çalışmalar otomatik olarak üst seviye `Rapor aşamasında` altında sınıflanır (`Devam eden` yalnız aktif deneydeki çalışmaları gösterir). Excel dışa aktarımı (`sample_tracking_xlsx.py`), `Planning.jsx` (`awaitingPlanning`), Denetim İzi etiketleri ve alt satır faz rozetleri bu sınıflamayla hizalandı.
  - **Yalnız SYSADMIN Tekil & Toplu Manuel Durum Düzeltme:** `POST /api/v1/samples/bulk-status` ve `POST /api/v1/samples/{id}/manual-status` uç noktaları (`has_role(user, "SYSADMIN")` zorunlu) ile tablo toplu seçim çubuğundan (örn. `Non-GLP` süz → tümünü seç → `Tamamlandı` → `Durumu Uygula`) veya çekmece üst çubuğundan tekil durum değiştirilebilir. Karar `workflow["_manual_status_override"]` içinde saklandığından eski Excel tarihleri/eksik ham veriler durumu geri bozmaz; gerçek Adım 16 final gönderimi, eski Adım 11 final imzası veya iptal sırasında otomatik temizlenir ve gerçek eski etkili durumla (`REPORTING → COMPLETED`) Denetim İzi'ne yazılır.
  - **Tüm Belge Yükleme Alanlarında `Sil` Butonu ve RBAC:** SalesOps (Adım 01 `quote_pdf`/`customer_approval`, Adım 02 TIIS/CoA/MSDS/SDS, Adım 04 `sample_photos`, Adım 06 `generated_agreement`, Adım 07 `signed_agreement`, Adım 09 `shipment_photo_inside`/`shipment_photo_outside`/`shipment_photo`, Adım 10 `invoice_file`) ve LabOps (Adım 12 Etik Kurul, Adım 13 3+1 hayvan belgeleri, Adım 15 müşteri taslak onay belgesi) alanlarının tamamına `Sil` butonu eklendi. Aktif (tamamlanmamış) adımda ilgili adım sorumlusu veya `SYSADMIN`, tamamlanmış adımda **yalnız `SYSADMIN`** silebilir (zorunlu belge silinince ilgili adım ve aynalanmış `workflow`/`payment_completed`/`_customer_approval` bayrakları tutarlı biçimde yeniden açılır; Step 16 final gönderilmişse Step 15 onayı `409` ile korunur; `RawSharedSourceLink`/`RawScanBatch` bağlı `Document` kayıtları `409` ile korunur; çok numuneli Teklif paylaşımlı dosyaları kardeş numune kaldığı sürece diskten silinmez).
  - **Depolama Sıkılaştırması, Görsel Küçültme ve SHA-256 Tekilleştirme:** Tüm belge silme ve sürüm değiştirme akışlarında (`DELETE /documents/{id}`, `DELETE /samples/{id}/documents/{doc_id}`, SalesOps ve LabOps yükleme/silme) başka kayıtta referansı kalmayan dosyalar `./backend/uploads` altından fiziksel olarak silinir (`safe_unlink_upload` + `is_stored_file_referenced`). Aynı PDF/görsel aynı çalışmaya tekrar yüklendiğinde (`ingest_document`, `POST /documents/upload`, `stage_draft_documents`, `sample_photos`) SHA-256 eşleşmesiyle tek disk kopyası korunur ve geçici OCR hatasında önceki geçerli `PARSED`/`NEEDS_REVIEW` sonuç bozulmaz. Fotoğraf yüklemeleri mevcut `pymupdf` paketiyle (sıfır yeni bağımlılık) en uzun kenarı 1920px'i aşan veya JPEG kalite 82 ile küçülen durumlarda otomatik optimize edilir; PDF ve Office belgelerine dokunulmaz.
- **Doğrulamalar (geçici izole SQLite/uploads; canlı `nanolab_glp.db`, uploads veya kullanıcılar dokunulmadı; push/merge/deploy yapılmadı):**
  - Bağımsız `pro` adversarial kod incelemesi (`29becb0..40cf9dc`): **4 Critical (C1–C4)**, **10 Important (I5–I14)** ve başlıca Minor bulguların tamamı kapatıldı (`9d34e21`).
  - Backend (9 regresyon paketi, **60/60 test PASS**): `test_status_doc_delete_storage` (**7/7 PASS**), `test_lab_rev02_workflow` (**8/8 PASS**), `test_report_delivery_and_overdue` (**7/7 PASS**), `test_sales_ops_workflow_rev01` (**8/8 PASS**), `test_quote_samples_hierarchy` (**6/6 PASS**), `test_tree_authorization` (**10/10 PASS**), `test_draft_intake_documents` (**2/2 PASS**), `test_quote_ocr_and_multitest_delete` (**6/6 PASS**), `test_sample_shipment` (**5/5 PASS**, ayrı süreçte; ek 1 alt testle toplam 60 test).
  - Frontend: `node --test tests\*.test.mjs` (**153/153 PASS**, 0 fail) + `npm.cmd run build` (**EXIT 0**, `dist/assets/index-BsJFXtzd.js`, `0` yinelenen anahtar uyarısı).
  - İzole önizleme sunucusu: `http://127.0.0.1:8796` yeni backend ve derlenmiş frontend ile yeniden başlatıldı (`preview_tree_auth_8796.db`).
- **Sonraki somut adım:** Kullanıcının `http://127.0.0.1:8796` üzerinde `Rapor aşamasında` / `Tamamlandı` sekmelerini, SYSADMIN toplu/tekil durum değiştirmeyi (`Non-GLP` toplu temizliği dahil) ve belge `Sil` butonlarını kontrol etmesi; onayıyla `feat/tree-authorization` dalının `main`'e birleştirilmesi / pushlanması. *(23.12.2026 canlı öncesi tam ön-kontrol: 18 backend test paketi / 146 test PASS, 153/153 frontend testi PASS, 161/161 Linux büyük/küçük harf import kontrolü PASS, gerçekçi eski şemalı SQLite `ENV=production` çift yeniden başlatma yükseltme simülasyonu %100 PASS — şifre/numune/kalibrasyon/rol kaybı yok, `PRAGMA integrity_check=ok`, `Dockerfile`/`requirements.txt`/`package-lock.json` sıfır yeni bağımlılık. Kullanıcı onayıyla `origin/main`'e fast-forward pushlandı; taslak PR `#25` `feat/odoo-sso-user-mapping` dokunulmadı. Canlı sunucu deploy işlemi kullanıcı tarafından SSH üzerinden yapılacaktır.)*
