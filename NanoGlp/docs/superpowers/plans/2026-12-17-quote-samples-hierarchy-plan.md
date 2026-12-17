# Implementation Plan — Quote → Samples → Independent Studies + Withdraw Test + Date & Sponsor Filters

1. **Data Model & Live SQLite Migration**
   - Add `NanoGlp/backend/app/models/quote.py` (`Quote` ORM model) and export in `app/models/__init__.py`.
   - Add nullable `quote_id` (FK `quotes.id`) and `quote_sample_index` columns + `quote` relationship to `SampleRecord` in `app/models/sample.py`.
   - Add index `ix_sample_records_quote_id` in `app/main.py` `_initialize_database()`.
   - Update `app/services/document_parser.py` to also parse optional `quote_valid_until` (`Validity` / `Geçerlilik Tarihi` / `Valid Until`) from EN/TR quotation PDFs.
   - Update `app/services/document_ingest.py` to surface `quote_valid_until` in draft preview.

2. **Backend Services & Endpoints**
   - Add `NanoGlp/backend/app/services/quote_service.py`:
     - `create_quote_from_sample_payload`, `attach_sample_to_new_quote`, `create_sample_under_quote`, `build_quote_summary`, `build_quote_summaries_bulk` (N+1-free bulk fetch for `GET /api/v1/samples`!), `collect_quote_protected_filenames`.
   - Update `app/services/sample_service.py` & `app/services/sample_access.py`:
     - Expose `quote_summary` on serialized samples (single & list with bulk map so zero N+1!).
     - Add `can_withdraw_test` and `can_add_quote_sample` to `sample_permissions` + helper `check_withdraw_test_eligibility(db, sample)`.
     - Update `_delete_sample_record` in `app/api/v1/endpoints/samples.py` so shared `Quote.attachments` files are NEVER unlinked if still referenced by `Quote` (and clean empty orphan `Quote` only when its last sample is deleted!).
   - Add API routes in `app/api/v1/endpoints/samples.py`:
     - Extend `SampleIn` with `quote_valid_until: Optional[date] = None`.
     - `POST /api/v1/samples/quotes/{quote_id}/samples` (create sibling sample `#2`, `#3` inheriting Step 01 & shared quote fields, with custom `selected_analyses`, `test_item_name`, `expected_arrival_date` / `istanbul_arrival_date`).
     - `PUT /api/v1/samples/quotes/{quote_id}` (edit quote validity date / number / pool analyses).
     - `POST /api/v1/samples/{sample_id}/withdraw-test` (Sales or SYSADMIN removes an unstarted child test with mandatory `reason`, GLP guard, parent `requested_analysis` sync, and `WITHDRAW_REQUESTED_TEST` AuditLog).
     - `POST /api/v1/samples/{sample_id}/add-test` (Sales or SYSADMIN adds a new test sub-study to an existing sample).
   - Add Turkish audit labels in `app/services/audit_presenter.py` for `WITHDRAW_REQUESTED_TEST`, `CREATE_QUOTE`, `ADD_QUOTE_SAMPLE`, `quote_valid_until`, `quote_sample_index`.

3. **Backend TDD Suite**
   - Add `NanoGlp/backend/tests/test_quote_samples_hierarchy.py` (with `PRAGMA foreign_keys=ON`):
     - Creating Quote + Sample #1 -> adding Sample #2 & #3 on different dates with different tests -> verifying independent Step 02–10 (FM.060 + payment) and Step 01 auto-inherited -> deleting Sample #1 preserves Quote + Sample #2 attachments!
     - Sales withdrawing an unstarted child test (3 quote tests -> 2 TIIS tests) with mandatory reason -> parent `requested_analysis` syncs + `WITHDRAW_REQUESTED_TEST` audit entry -> attempting withdraw on approved/raw-data study returns 409; unrelated role (e.g. TECHNICIAN/QA) returns 403!
     - Live SQLite startup migration test adding `quotes` table + `quote_id`/`quote_sample_index` without mutating existing rows!

4. **Frontend UI & Filters**
   - `NanoGlp/frontend/src/services/api.js`: add `createSampleUnderQuote`, `updateQuote`, `withdrawSampleTest`, `addSampleTest`.
   - `NanoGlp/frontend/src/utils/salesManagerFilter.js` (or new `sampleTrackingFilters.js`): add pure, unit-tested helpers for Sponsor/Company filter options (`buildSponsorOptions`), 3-mode Date Range filtering (`opened`, `arrival`, `experiment_start`), Quote filtering, and `Teklife Göre Grupla` sorting!
   - `NanoGlp/frontend/src/pages/SampleTracking.jsx`:
     - `+ Yeni Kayıt`: add optional `Geçerlilik Tarihi` (`quote_valid_until`) field next to `Teklif tarihi`.
     - Filter bar: add **Firma (Sponsor)** `FilterDropdown` + compact **3-mode Tarih Aralığı** popover/control (`Açılış Tarihi`, `Numune Geliş Tarihi`, `Deney Başlangıcı` + Başlangıç/Bitiş) + `Teklife Göre Grupla` sort option — all counters (`summary`, `Bekleyen Aksiyonlar`, status & GLP pills) stay 100% in parity!
     - Main table first cell: `TLP2026-xxx` on top, clickable `T26019599IT` (or `T26019599IT · Numune 1/2` when multi-sample) directly underneath. Clicking filters to that quote and opens the slim quote banner with `+ Bu Teklife Numune Ekle` & `Tümünü Göster`.
     - Drawer top strip: **Aynı Teklifteki Numuneler** strip showing sibling samples + `+ Yeni Numune Ekle` button -> clean modal to pick analyses from quote pool (or add custom) + sample name + arrival date.
     - Drawer *Talep Edilen Testler* & child drawer header: **`Testi Çıkar`** action (when `can_withdraw_test`) opening clean reason modal (plus `+ Test Ekle` button when `can_edit_sales`).
   - Add frontend unit tests (`NanoGlp/frontend/tests/quote-samples-hierarchy.test.mjs`) + run full `134+` suite + `vite build`.

5. **Full Verification & Independent Code Review**
   - Run full backend regression suites (`test_quote_samples_hierarchy` + `test_quote_ocr_and_multitest_delete` + `test_system_audit_trail` + `test_sales_ops_workflow_rev01` + `test_clean_pilot_startup` + `test_user_access_logs`).
   - Restart `http://127.0.0.1:8797` on scratch DB (verifying live additive SQLite migration on existing 145 records!), test full flow E2E in browser (multi-sample quote creation, clicking quote pill, sibling strip switching, Sales withdrawing 1 dropped test with reason, Date 3-mode + Sponsor filters, zero horizontal overflow on 1366/1440px).
   - Dispatch independent `pro` code reviewer on `7a64031..HEAD` and fix any Critical/Important findings before presenting preview to user.
