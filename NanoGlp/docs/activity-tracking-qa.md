# Oturum kullanım takibi ve bağımsız QA görevi

Başlangıç sürümü: `cdd5bb75e3df761a27467f5ce6896223048c1ead`.
Geliştirme dalı: `codex/activity-session-presence`.
Test edilen dalın tam HEAD SHA'sını rapora yazın; hareketli dal adını tek başına kanıt saymayın.

## Bu değişikliğin davranışı

- LOGIN yalnız başarılı kimlik doğrulamadır; mevcut oturumla yeniden açılış LOGIN sayılmaz.
- APP_OPEN, doğrulanmış oturumla belge/sayfa açılışını, yenilemeyi ve back/forward cache dönüşünü gösterir.
- Aynı açılış isteğinin tekrarı kalıcı açılış kimliğiyle tek olay olarak kaydedilir.
- Tarayıcı içindeki sekmeler bir bağlantı kimliğini paylaşır. Ayrı tarayıcı/cihazlar ayrı kimlikler kullanır.
- Her açık sekme 60 saniyede bir sinyal yollar. Sinyaller yeni geçmiş satırı oluşturmaz.
- Üç dakika sinyal alınmadığında yalnız bağlantı durumu NO_SIGNAL olur.
  Son görülme saati korunur; tahmini LOGOUT veya çıkış saati yazılmaz.
- Açık çıkış, yalnız ilgili tarayıcı bağlantısını kapatır; başka cihazdaki bağlantıyı kapatmaz.
  Kapanmış bağlantıya gecikmiş açılış/sinyal istekleri bağlantıyı yeniden etkinleştiremez.
- Açık çıkış sonrası diğer sekmeler yerel oturum değişikliğini izler.
- JWT geçerlilik süresi ve mevcut logout/token iptali davranışı değiştirilmez.
- İki yeni tablo (`user_activity_sessions`, `user_activity_opens`) başlangıçtaki mevcut
  `Base.metadata.create_all` yolunda oluşturulur. Mevcut olay kayıtları yeniden yazılmaz.
- Güncel bağlantı ve olay geçmişi yalnız SYSADMIN / eski ADMIN rolüne açıktır.
  Tarih filtresi olay geçmişine, kullanıcı filtresi her iki bölüme uygulanır.
- Saatler API'de açık UTC ofsetiyle taşınır, ekranda Europe/Istanbul gösterilir.
- İki bölüm de açık yönetici ekranında 30 saniyede bir yenilenir.

Bu bilgi gerçek çalışma süresi/puantaj ölçümü değildir. Arka plana alınan veya uyuyan
tarayıcıda sinyaller gecikebilir; NO_SIGNAL yalnız yeni bağlantı bilgisi alınmadığını belirtir.
Çevrimdışı açık çıkış sunucuya ulaşmayabilir; sahte çıkış kaydı üretilmez.

## Hazırlama ortamında gerçekten yapılan kontroller

Yerel komut çalıştırıcısı sandbox başlangıç hatası verdiği için Python, Node, React,
Chrome ve derleme komutları bu hazırlama oturumunda çalıştırılamadı.
Bunların hiçbiri geçmiş sayılmamaktadır.

`src/services/activity.js` üretim kaynağı ve `tests/activity.test.mjs` içindeki
10 senaryonun gövdeleri, V8 üzerinde küçük assertion/event/timer fixture'larıyla çalıştırıldı:
10 geçti, 0 başarısız. Bu kontrol Node test koşusu, React entegrasyonu veya tarayıcı E2E değildir.

Çalıştırılmayı bekleyenler:

- Backend yeni activity testleri ve mevcut unittest paketi.
- Node frontend testleri ve React AuthContext/AccessLogs entegrasyonu.
- `verify_engine.py` ve izole `deploy_check.py`.
- Frontend production build.
- Gerçek tarayıcıda açılış, sekme, yenileme, bağlantı kesintisi ve açık çıkış.

## Antigravity'ye verilecek görev

CarlossDignity/nanoglp deposunda bağımsız QA yap. Önce yukarıdaki başlangıç sürümündeki
mevcut sistemi, sonra bu dalın tam HEAD commit'indeki oturum takibini test et.

Ayrı çalışma klasörü/worktree ve ayrı QA dalı kullan. Diğer ajanın geliştirme dosyalarına
dokunma. Sunucuya SSH erişimin yok; sunucuda işlem yapmaya çalışma. Gerçek
nanolab_glp.db, mevcut uploads ve gerçek kullanıcı kayıtlarını değiştirme. Testleri
geçici SQLite, geçici uploads, test kullanıcıları ve çakışmayan yerel portlarla çalıştır.
Tarayıcı testlerinin de bu geçici API ve yeni derlenmiş frontend'e bağlandığını doğrula.

### Öncelikli modüller

1. Excel güncelleme:
   - Aynı dosyanın ikinci aktarımında sıfır değişiklik ve sıfır yeniden planlama.
   - Değişen alanın doğru çalışma koduyla eşleşmesi; diğer kayıtların korunması.
   - Gerçekleşen saat, görev durumu, kullanıcı işlemi ve imzaların korunması.
   - Hatalı satırda atomik geri alma; boş alan ve yinelenen kod davranışı.
   - Devam eden/tamamlanan çalışma korumaları; 03.11.2026 tarihsel sınırı.

2. Planlama ve yürütme:
   - Eksik personel/onay engeli ve personel çakışması.
   - 72 saatlik rezervasyonun kurulum COMPLETED olduktan sonra da devamı.
   - Yarı-açık sınırlar ve eşzamanlı tepe kapasitesi.
   - Biyolojik referans gecikmesi, bağımlı gözlem pencereleri ve gerçekleşen ihlal.
   - SD revizyon önizlemesinin veri yazmaması; onay/reddin atomikliği.
   - Gerçekleşmesi bulunan çalışmada tam yeniden planlama engeli.

3. Kullanıcı ve numune akışları:
   - MyTasks normal/geç kayıt, bilinen/bilinmeyen saatler, geçersiz saatlerde değişikliksiz 422.
   - Yalnız uygun çalışma durumlarında yürütme.
   - Hayvan sipariş/kabulünü farklı kişilerle tamamlama; tekrar gönderim ve eski Excel uyumluluğu.

4. Çıktılar:
   - Personel iletişimi -> DOCX Bölüm 22; yalnız çalışmanın kendi kaynakları; eksikte TBD.
   - Gerçek metinlerin korunması; hayvan sipariş/kabul takibinin DOCX'i değiştirmemesi.
   - Günlük/haftalık XLSX tarih/çalışma filtreleri, gece yarısı ve hafta sınırında bölünme.
   - Dışa aktarımın operasyonel kayıtları değiştirmemesi.

5. Giriş/çıkış ve yeni kullanım takibi:
   - Eski LOGIN / LOGIN_FAILED / açık LOGOUT, Türkiye saati ve yalnız admin görüntüleme.
   - Mevcut token ile kapatıp yeniden açınca APP_OPEN kaydı.
   - Yenileme LOGIN üretmemeli; tekrar gönderim ve StrictMode aynı açılışı çoğaltmamalı.
   - Sinyaller son görülmeyi güncellemeli, olay geçmişini şişirmemeli.
   - Kontrollü saatle 179 saniye RECENT, 180 saniye NO_SIGNAL; çıkış tarihi uydurulmamalı.
   - Sekme değiştirme çıkış sayılmamalı; bir sekme kapanınca diğerinden sinyal devam etmeli.
   - Uyku, çevrimdışı kalma ve tekrar bağlantıda son görülme/durum güncellenmeli.
   - Açık çıkış ve diğer sekmelerin temizliği; başka cihazın oturumunun korunması.
   - Gecikmiş istek/açık çıkış yarışları; başka kullanıcıya ait kimliklerin reddi.
   - Eski veritabanında yeni tabloların güvenli oluşturulması ve tekrar başlangıç.
   - IP doğruluğu bu turun kapsamı değil; proxy ayarlarını değiştirme.

### Doğrulama ve rapor

Önce mevcut testleri çalıştır, sonra eksik kritik senaryolar için tekrar üretici test yaz.
Backend çalışma dizininde örnek komutlar:

```text
python -m unittest discover -s tests -p "test_*.py" -v
python tests/verify_engine.py
```

Frontend çalışma dizininde:

```text
node --test tests/*.test.mjs
npm run build
```

Windows kabuğunda joker karakter genişlemezse test dosyalarını kendi kabuğunun
dosya listesiyle Node'a ayrı argümanlar olarak ver. deploy_check.py dosyasını önce
incele; yalnız geçici veritabanına ve yerel test API'sine bağlı biçimde çalıştır.
Tarayıcı varsa kritik akışları gerçek tarayıcıda da test et. Test yoksa veya atlanırsa
geçmiş sayma. API/React/Node/build sonuçlarını V8 kontrolünden ayrı raporla.

Üretim kodunu düzeltme, eski test beklentilerini gevşetme, main'e push/merge veya
deploy yapma. Yalnız ayrı QA dalında test/rapor commit'i oluşturabilirsin.
Doğrulanmış sorunlar için minimal tekrar üretim, beklenen/gerçek davranış,
önce/sonra veri karşılaştırması, etkilenen commit ve önem sırası ver.
Aynı kök nedeni tek bulguda topla. Gerçek komutlar ve geçen/başarısız/atlanan
sayılarını yaz; yeni özellik önerileriyle kapsamı büyütme.
