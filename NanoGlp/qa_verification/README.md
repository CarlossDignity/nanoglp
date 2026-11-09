# Birleşik QA adayı

## Güncel kapsam ve doğrulama durumu

Ürün akışı: belgelerden çalışma bilgileri → protokol ve kaynak kurallarıyla sistemin ürettiği plan → DOCX / günlük-haftalık XLSX çıktıları. Study Status Excel ilk kurulum, örnek ve tarihsel veri aktarımıdır; Excel'in eski planına göre canlı takvim düzeltilmez.

PR #15 kapsam düzeltmesi: `ad22d2b765e7e3d9a9c93b7e6ef32e7ebf883d9b`.
Bu değişiklik mevcut adımları üretilmiş planları Excel tekrar aktarımından korur; örnek dosyadaki başlangıç/bitiş/şablon değişikliği tam yeniden planlama yapmaz. Tarih kıyas uyarısı ekleme görevi iptal edilmiştir. Motorun protokol süreleri değiştirilmemiştir.

**Doğrulama tamamlandı:** `ad22d2b765e7e3d9a9c93b7e6ef32e7ebf883d9b` (PR #15) ve `77916ef5b76f4da51ad3026785cffcb564e20a1f` (birleşik QA adayı) sürümleri üzerinde tüm test paketleri (`01`–`08`) çalıştırılmış ve tamamı sıfır hatayla (`0 fail`, `0 skipped`, `0 not-run`) geçmiştir.

## Test edilen aday ve güncel kanıtlar (`outputs/01`–`08`)

QA dalı #13 + #12 + #14 + güncel #15'i (`ad22d2b765e7e3d9a9c93b7e6ef32e7ebf883d9b`) bir araya getirir (`77916ef5b76f4da51ad3026785cffcb564e20a1f`). `scripts/verify_pr15_real_0911_and_suites.py` güncel kurala göre:
- Eski örnek → güncel örnek aktarımında mevcut takvimlerin, görev kimliklerinin ve atamalarının korunmasını (`existing_generated_calendars_unchanged: true`, `generated_calendar_count: 19`);
- Gerçek 09.11 geçişinde mevcut planlar için `auto_scheduled=0` olmasını;
- Tekrar aktarımda sıfır değişiklik ve sıfır yeniden planlamayı (`created=0, updated=0, skipped=1, auto_scheduled=0`);
- Aktarım sonunda hata halinde tüm tablo durumunun geri alınmasını sınar.

Birim test (`test_new_plan_is_generated_without_excel_or_an_entered_finish_date` ve `test_example_dates_do_not_rewrite_or_replan_a_generated_draft` dahil 30 test) örnek Excel veya elle girilmiş bitiş olmadan yeni plan üretimini ve mevcut üretilmiş takvimlerin korunmasını da kapsar.

`outputs/` altındaki `01`–`08` dosyaları PR `ad22d2b765e7e3d9a9c93b7e6ef32e7ebf883d9b` ve birleşik aday `77916ef5b76f4da51ad3026785cffcb564e20a1f` için kaydedilmiştir:
- `01_frontend_build.txt`: `npm.cmd run build` (`frontend/dist`, exit=0)
- `02_frontend_node_tests.txt`: 72/72 frontend birim testi PASS
- `03_backend_unittest_discover.txt`: 137/137 backend birim testi PASS (`test_17` ve `test_20` headless Chrome testleri dahil)
- `04_verify_engine.txt`: 262/262 motor kontrolü PASS
- `05_deploy_check.txt`: 68/68 güvenlik ve canlı ortam hazırlık kontrolü PASS
- `06_qa_combined_candidate_browser_e2e.txt`: 3/3 birleşik aday tarayıcı E2E kontrolü PASS
- `07_targeted_test_excel_updates.txt`: 30/30 hedefli Excel güncelleme testi PASS
- `08_real_0911_explicit_verification.txt`: Açık dosya yoluyla gerçek `09.11` Excel geçiş doğrulaması PASS (`auto_scheduled=0`, `existing_generated_calendars_unchanged=true`)

## Sınırlar

Canlı veritabanı, uploads, kullanıcılar ve 03.11.2026 tarihsel sınırı değiştirilmez. Merge/deploy yapılmaz. Geçmiş çalışmaları gizleme/arşivleme konusunda kullanıcı henüz karar vermemiştir; bu değişiklik kayıt silmez veya arşiv politikası uygulamaz.
