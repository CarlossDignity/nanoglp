# NanoGlp üzerinde çalışırken

Başlamadan önce [proje bağlamını ve kabul planını](NanoGlp/docs/PROJECT_CONTEXT.md) okuyun. Mevcut kullanıcı talimatları bu dosya ve eski kararların önündedir; yeni kararları kayıt altına alın.

## Ürün yönü

- Sponsor agreement + sample request form + atama yazısı + Anoop'un açıkça girdiği başlangıç -> Study Schedule ve Study Plan.
- Kağıda yazılıp taranan raw data -> doğrulanmış veriler -> Draft Report -> ilgili taslağa müşteri onayı -> Final Report.
- Kullanıcı 17.11.2026 tarihinde giriş tarihini deney başlangıcı olarak netleştirdi. Bunu resmi Study Initiation veya uygulama günüyle eşitlemeyin; iç motor Gün 0 etiketi belge Gün 0 anlamını belirlemez.
- Excel örnek/tarihsel kaynaktır. Yeni çalışma planı için Excel veya elle bitiş tarihi gerekmemelidir.
- Numune ve çalışma takip ekranını kaldırma kararı alınmadı. Ölçümlerin ayrıca personelce çevrimiçi girilmesini şart koşmayın.
- Yeni özellik veya eski bir kararın uygulandığını, mevcut koddan doğrulamadan raporlamayın.

## Değişiklik ve doğrulama

- Kullanıcı aksini istemedikçe yeni geliştirmeyi ayrı dal/PR'da yapın. İlgisiz refactor veya yeni modülle kapsamı büyütmeyin.
- Gerçek `nanolab_glp.db`, mevcut uploads ve kullanıcılar üzerinde test, reset, seed, veri temizliği veya geçiş çalıştırmayın. Geçici DB/uploads ve test kullanıcıları kullanın.
- 03.11.2026 tarihsel sınırını, gerçek kayıtları, onayları ve gerçekleşmeleri koruyun. Bilinmeyen değerleri tahminle doldurmayın.
- Aynı çalışmaya ait referans belgelerle alan/tarih/sayı karşılaştırması ve gerçek çıktı kontrolü yapın. Taklit AI testini gerçek OCR doğruluğu diye sunmayın.
- Tam commit, çalıştırılan kontroller, başarısız/atlanan/çalıştırılmayan durum ve sonraki somut adımı PROJECT_CONTEXT.md'ye veya oradan bağlantılı kanıta kaydedin.
- Müşteri taramaları, gizli anahtarlar veya gerçek DB'yi dokümantasyon için Git'e eklemeyin.
- Repo erişimi sunucu erişimi değildir. Kullanıcı yalnız kendisinin SSH erişimi olduğunu belirtti; sunucuda işlem yaptığınızı veya deploy yapıldığını doğrulamadan söylemeyin.
