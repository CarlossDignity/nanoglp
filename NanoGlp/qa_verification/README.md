# Birleşik QA adayı

## Güncel kapsam ve doğrulama durumu

Ürün akışı: belgelerden çalışma bilgileri → protokol ve kaynak kurallarıyla sistemin ürettiği plan → DOCX / günlük-haftalık XLSX çıktıları. Study Status Excel ilk kurulum, örnek ve tarihsel veri aktarımıdır; Excel'in eski planına göre canlı takvim düzeltilmez.

PR #15 kapsam düzeltmesi: `ad22d2b765e7e3d9a9c93b7e6ef32e7ebf883d9b`.
Bu değişiklik mevcut adımları üretilmiş planları Excel tekrar aktarımından korur; örnek dosyadaki başlangıç/bitiş/şablon değişikliği tam yeniden planlama yapmaz. Tarih kıyas uyarısı ekleme görevi iptal edilmiştir. Motorun protokol süreleri değiştirilmemiştir.

**Bu kapsam düzeltmesinin testleri bu ortamda çalıştırılamadı.** Windows sandbox provisioning erişim engeli sürmektedir. Mevcut ham çıktılar yalnız kendi başlıklarında yazan eski commitler için kanıttır; güncel adaya başarılı test sonucu olarak aktarılmamalıdır.

## Test edilecek aday

QA dalı #13 + #12 + #14 + güncel #15'i bir araya getirir. `scripts/verify_pr15_real_0911_and_suites.py` güncel kurala göre:
- Eski örnek → güncel örnek aktarımında mevcut takvimlerin, görev kimliklerinin ve atamalarının korunmasını;
- Gerçek 09.11 geçişinde mevcut planlar için `auto_scheduled=0` olmasını;
- Tekrar aktarımda sıfır değişiklik ve sıfır yeniden planlamayı;
- Aktarım sonunda hata halinde tüm tablo durumunun geri alınmasını sınar.

Birim test artık örnek Excel veya elle girilmiş bitiş olmadan yeni plan üretimini de kapsar. Gerçek 09.11 XLSX'i `--real-0911-path` ile açıkça verilir. Yeni koşu için gerçek PR/QA commitlerini argümanlara geçir; önce varsayılan `frontend/dist` derlemesini oluştur. Başarısız/atlanan/çalıştırılmayan kontrolleri ayrı raporla. Gerçek DB/uploads veya sunucu kullanılmaz.

## Önceki doğrulama kanıtları

`outputs/` altındaki 01–04 ve 07–08 dosyaları PR `37d8ad4cde8e93506c979ba1c20a6368e44e129c` ve birleşik aday `5c71ce48bbd458f7a57a70d63e1e2cd6aa8c2e28` için kaydedilmiştir: 135 backend, 72 frontend, 28 hedefli Excel ve 262 motor kontrolü; build başarılı. Bu eski koşudaki beş yeniden planlama beklentisi yeni ürün kapsamı için geçerli değildir.

05–06 dosyaları daha önceki #13/#12/#14 adayına aittir. Eski inceleme scriptleri ve dosya karşılaştırma çıktıları tarihsel kanıttır; tarih uyuşmazlıklarını yeni ürün gereksinimi haline getirmez.

## Sınırlar

Canlı veritabanı, uploads, kullanıcılar ve 03.11.2026 tarihsel sınırı değiştirilmez. Merge/deploy yapılmaz. Geçmiş çalışmaları gizleme/arşivleme konusunda kullanıcı henüz karar vermemiştir; bu değişiklik kayıt silmez veya arşiv politikası uygulamaz.
