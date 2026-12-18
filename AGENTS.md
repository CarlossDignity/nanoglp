# NanoGlp üzerinde çalışırken

Başlamadan önce [proje bağlamını ve kabul planını](NanoGlp/docs/PROJECT_CONTEXT.md) okuyun. Mevcut kullanıcı talimatları bu dosya ve eski kararların önündedir; yeni kararları kayıt altına alın.

## Ürün yönü

- Sponsor agreement + sample request form + atama yazısı + Anoop'un açıkça girdiği başlangıç -> Study Schedule ve Study Plan.
- Kağıda yazılıp taranan raw data -> doğrulanmış veriler -> Draft Report -> ilgili taslağa müşteri onayı -> Final Report.
- Kullanıcı 17.11.2026 tarihinde giriş tarihini deney başlangıcı olarak netleştirdi. Bunu resmi Study Initiation veya uygulama günüyle eşitlemeyin; iç motor Gün 0 etiketi belge Gün 0 anlamını belirlemez.
- Numune & Çalışma Takip kayıtları doğrudan ekrandan girilir ve güncellenir. Bu ekranın Excel/CSV toplu aktarımı kaldırıldı. Önceden aktarılmış numuneler, geçmiş durumlar ve kaynak izleri korunur. Çalışma planında deney başlangıcı seçilir ve bitişi sistem hesaplar.
- Numune ve çalışma takip ekranını kaldırma kararı alınmadı. Ölçümlerin ayrıca personelce çevrimiçi girilmesini şart koşmayın.
- Yeni özellik veya eski bir kararın uygulandığını, mevcut koddan doğrulamadan raporlamayın.

## Değişiklik ve doğrulama

- Kullanıcı aksini istemedikçe yeni geliştirmeyi ayrı dal/PR'da yapın. İlgisiz refactor veya yeni modülle kapsamı büyütmeyin.
- Canlı Docker güncellemesinde mevcut SQLite dosyası ve uploads disk bağları kullanılır. Canlı açılış, eksik veritabanında yeni dosya oluşturmaz ve mevcut kayıtları, hesapları, parolaları, rol ayarlarını veya kalibrasyonları tohumlamaz. Eski Excel dosyası derleme ve açılış için gerekli değildir.
- Gerçek `nanolab_glp.db`, mevcut uploads ve kullanıcılar üzerinde test, reset, seed, veri temizliği veya geçiş çalıştırmayın. Geçici DB/uploads ve test kullanıcıları kullanın.
- 03.11.2026 tarihsel sınırını, gerçek kayıtları, onayları ve gerçekleşmeleri koruyun. Bilinmeyen değerleri tahminle doldurmayın.
- Aynı çalışmaya ait referans belgelerle alan/tarih/sayı karşılaştırması ve gerçek çıktı kontrolü yapın. Taklit AI testini gerçek OCR doğruluğu diye sunmayın.
- Tam commit, çalıştırılan kontroller, başarısız/atlanan/çalıştırılmayan durum ve sonraki somut adımı PROJECT_CONTEXT.md'ye veya oradan bağlantılı kanıta kaydedin.
- Müşteri taramaları, gizli anahtarlar veya gerçek DB'yi dokümantasyon için Git'e eklemeyin.
- Repo erişimi sunucu erişimi değildir. Kullanıcı yalnız kendisinin SSH erişimi olduğunu belirtti; sunucuda işlem yaptığınızı veya deploy yapıldığını doğrulamadan söylemeyin.
- Yeni bir ekran, kritik aksiyon/buton, iş akışı adımı veya gizlenebilir hassas alan eklendiğinde `NanoGlp/backend/app/services/permission_catalog.py` tek kaynak kataloğuna da kaydedilmelidir; böylece `Yetki Ağacı` ekranı (grup ve kişi bazlı özel yetki/gizleme kontrolleri) kullanıcı ayrıca istemeden otomatik güncellenir.

## Adaptif Superpowers Çalışma Metodolojisi

Bu bölümdeki proje kuralları, Antigravity çalışma alanı önceliği ve Superpowers `User Instructions` kuralı gereği eklentinin varsayılan zorunlu skill tetikleme kurallarının üzerindedir. Superpowers her görevde tam kapsamlı çalıştırılmaz; görev kapsamına ve riskine göre aşağıdaki üç moddan biri uygulanır.

### 1. FAST MODE
Basit, düşük riskli ve kapsamı net işlemler için:
- Metin, CSS, renk, ikon ve görsel düzenlemeler.
- Yazım hataları ve küçük arayüz değişiklikleri.
- `brainstorming`, kapsamlı planlama (`writing-plans`), `using-git-worktrees` ve subagent süreçlerini çalıştırma; `using-superpowers` skill'ini zorunlu tetikleme.
- Yalnızca ilgili dosyaları incele; `PROJECT_CONTEXT.md` veya ilgisiz belgeleri gereksiz yere yeniden yükleme/güncelleme.
- Minimum gerekli kod değişikliğini ve doğrulamayı yap.

### 2. STANDARD MODE
Orta kapsamlı geliştirmeler için:
- Mevcut modüllere yeni özellik ekleme ve sınırlı kapsamlı hata düzeltmeleri.
- Kısa bir analiz ve uygulama planı oluştur.
- Yalnızca ihtiyaç duyulan Superpowers skill'lerini seçici olarak kullan (örn. hata ayıklamada `systematic-debugging`, doğrulamada `verification-before-completion`).
- Gereksiz subagent çağrılarından kaçın.
- İlgili testleri ve değişiklik kontrollerini gerçekleştir.

### 3. FULL MODE
Karmaşık, kritik veya yüksek riskli geliştirmeler için:
- Yeni modüller ve mimari değişiklikler.
- In Vivo / In Vitro çalışma süreçleri.
- Planlama ve hesaplama motorları.
- Veritabanı ve veri bütünlüğü.
- OCR ve AI entegrasyonları.
- Yetkilendirme, güvenlik, onay ve denetim mekanizmaları.
- Bu görevlerde Superpowers metodolojisini kapsamlı şekilde uygula: tasarım (`brainstorming`), planlama (`writing-plans`), TDD (`test-driven-development`), sistematik debugging (`systematic-debugging`), code review (`requesting-code-review`) ve regresyon testlerini görevin gereksinimlerine göre kullan.

### 4. Genel çalışma kuralları
- Her görevin başında kapsam ve riske göre çalışma modunu otomatik seç.
- İşleme başlamadan önce seçilen modu ve gerekçesini tek cümleyle belirt (örn. `Mod: FAST MODE — yalnızca buton metni ve stil düzeltmesi.`).
- Kullanıcı manuel olarak çalışma modunu değiştirebilir (`FAST`, `STANDARD`, `FULL` komutu veya talebiyle); manuel seçim otomatik seçimi geçersiz kılar.
- Küçük görünen ancak GLP veri bütünlüğünü, hesaplamaları veya güvenliği etkileyen değişiklikleri asla `FAST MODE` olarak sınıflandırma (en az `STANDARD`, riskine göre `FULL MODE` seç).
- Uygulama sırasında görev kapsamı veya riski büyürse çalışma modunu yükselt ve bunu belirt.
- Gereksiz dosya taraması, token tüketimi, dokümantasyon ve tekrarlardan kaçın; aynı bağlamı gereksiz yere tekrar yükleme.
- İstenmeyen özellikler geliştirme ve kapsam dışı refactoring yapma; mevcut çalışan fonksiyonları koru.
- Başarı kriterlerini belirle ve doğrulamadan hiçbir işi tamamlanmış olarak raporlama.
- Kullanıcının açık onayı olmadan production deployment, merge, push veya geri döndürülemez işlemler gerçekleştirme.

### 5. Superpowers eklentisi kurulum kontrolü (yeni cihaz / macOS)
- Bu repo üzerinde yeni bir cihazda (ör. macOS'ta `git pull` sonrası) çalışmaya başlandığında `.agents/plugins/superpowers/.antigravity-plugin/plugin.json` mevcut değilse:
  1. Repo kökünde `bash scripts/setup-superpowers.sh` betiğini çalıştırarak (veya doğrudan `git clone --depth 1 --branch v7.0.2 https://github.com/obra/superpowers.git .agents/plugins/superpowers`) Superpowers `v7.0.2` eklentisini otomatik kur.
  2. `.agents/plugins/superpowers/skills/*/SKILL.md` altındaki 15 skill'in erişilebilir olduğunu doğrula.
- Superpowers eklentisinin orijinal kaynak dosyalarını asla değiştirme; adaptif çalışma kuralları yalnızca bu `AGENTS.md` dosyasından yönetilir.
