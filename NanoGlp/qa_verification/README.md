# Birleşik QA Aday Doğrulaması (`qa/combined-candidate-pr13-pr12-pr14`)

Bu dizin, `cdd5bb75e3df761a27467f5ce6896223048c1ead` tabanı üzerine sırasıyla birleştirilen üç PR'ın (**PR #13 → PR #12 → PR #14**) izole QA doğrulama scriptlerini, önceki tekrar üretici (reproducer) scriptleri ve hassas/yerel veri içermeyen gerçek test çıktılarını içerir.

## 1. Birleştirilen Sürümler ve Sıra
- **Taban (Baseline):** `cdd5bb75e3df761a27467f5ce6896223048c1ead`
- **1. Birleştirme — PR #13:** `b0b46871eefc0d1019623ece2e435c98890aec04` (`fix(qa): protect email identity and wait for browser origin`)
- **2. Birleştirme — PR #12:** `2b3107052cde6b915003c3092fb1668a4efa6d6d` (`feat(activity): distinguish app openings, last seen and explicit logout`)
- **3. Birleştirme — PR #14:** `ad21cd493f235719ebac0d9417d116980bc621e6` (`fix(ui): move personnel contacts to user management`)

> **Not:** Üretim koduna hiçbir yeni değişiklik/düzeltme yapılmamıştır. Canlı `nanolab_glp.db`, `uploads` ve uzak sunucuya dokunulmamıştır.

## 2. İçerik Yapısı

### `scripts/` (Tekrar Üretici ve Doğrulama Scriptleri)
- [`qa_combined_candidate_verification.py`](scripts/qa_combined_candidate_verification.py): Birleşik aday (`#13 + #12 + #14`) üzerinde 6 öncelikli doğrulama maddesini izole geçici SQLite + gerçek Headless Chrome (CDP) + FastAPI `frontend/dist` sunumuyla uçtan uca doğrulayan ana script.
- [`diag_test20_origin_race.py`](scripts/diag_test20_origin_race.py): Başlangıç sürümünde (`cdd5bb7`) tespit edilen `test_20` / `test_17` Chrome CDP `about:blank` origin yarış durumunu (race condition) tekrar üreten tanı scripti.
- [`qa_baseline_independent_verification.py`](scripts/qa_baseline_independent_verification.py): Başlangıç sürümünde (`cdd5bb7`) 6 ana iş akışını ve Bulgu #1'i (farklı harf büyüklüğüyle yinelenen e-posta kaydı/girişi) doğrulayan ve tekrar üreten script.
- [`qa_baseline_browser_e2e.py`](scripts/qa_baseline_browser_e2e.py): Başlangıç sürümü (`cdd5bb7`) gerçek Headless Chrome E2E doğrulama scripti.
- [`qa_pr12_browser_e2e.py`](scripts/qa_pr12_browser_e2e.py): PR #12 (`2b31070`) oturum ve aktivite takibi gerçek Headless Chrome E2E doğrulama scripti.

### `outputs/` (Hassas Veri İçermeyen Gerçek Test Çıktıları)
- [`01_frontend_build.txt`](outputs/01_frontend_build.txt): `frontend` dizininde `npm ci` ve `npm run build` çıktısı (`frontend/dist/index.html` üretimi).
- [`02_frontend_node_tests.txt`](outputs/02_frontend_node_tests.txt): Frontend Node test paketi çıktısı (**71 / 71** geçti).
- [`03_backend_unittest_discover.txt`](outputs/03_backend_unittest_discover.txt): Backend `unittest discover -s tests -p "test_*.py" -v` çıktısı (`test_17` ve `test_20` Chrome testleri dahil **125 / 125** geçti).
- [`04_verify_engine.txt`](outputs/04_verify_engine.txt): `tests/verify_engine.py` çıktısı (**262 / 262** kontrol geçti).
- [`05_deploy_check.txt`](outputs/05_deploy_check.txt): İzole `deploy_check.py` çıktısı (**68 / 68** kontrol geçti).
- [`06_qa_combined_candidate_browser_e2e.txt`](outputs/06_qa_combined_candidate_browser_e2e.txt): `qa_combined_candidate_verification.py` gerçek tarayıcı ve API doğrulama çıktısı (**3 / 3** kapsamlı senaryo grubu geçti).

## 3. Özet Sonuç Tablosu

| Kontrol Paketi | Geçen (Passed) | Başarısız (Failed) | Atlanan (Skipped) | Çalıştırılmayan (Not Run) |
| :--- | :---: | :---: | :---: | :---: |
| Frontend Prod Build (`npm ci && npm run build` -> `frontend/dist`) | 1 | 0 | 0 | 0 |
| Frontend Node Testleri (`node --test tests/*.test.mjs`) | 71 | 0 | 0 | 0 |
| Backend Unittest Paketi (`unittest discover -s tests -p "test_*.py" -v`) | 125 | 0 | 0 | 0 |
| Planlama ve Güvenlik Motoru (`python tests/verify_engine.py`) | 262 | 0 | 0 | 0 |
| İzole Canlı Ortam ve Güvenlik Denetimi (`python deploy_check.py`) | 68 | 0 | 0 | 0 |
| Birleşik Aday Özel QA + Chrome E2E (`qa_combined_candidate_verification.py`) | 3 (6/6 madde) | 0 | 0 | 0 |
| Uzak Canlı Sunucu / SSH / Canlı DB (`nanolab_glp.db`) | 0 | 0 | 0 | Kapsam dışı (Kısıt gereği çalıştırılmadı) |
