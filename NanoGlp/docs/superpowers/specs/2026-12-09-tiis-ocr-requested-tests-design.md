# TIIS OCR Requested Tests → Sample Tracking Drawer & Strict Template Matching Design

Date: 2026-12-09
Branch: `feat/tiis-ocr-test-matching` (off `main` @ `e0487fd`)
Mode: `FULL MODE`

## 1. Problem Statement & Observed Root Causes

Visual inspection of the real TIIS sample PDF (`DB MEDİKAL DRAPE FORM güncel (2).pdf`, 4 scanned pages) and code audit of `document_parser.py`, `document_ingest.py`, `sample_service.py`, `endpoints/samples.py`, `api/v1/planning.py`, `SampleTracking.jsx`, and `Planning.jsx` revealed five concrete defects:

1. **Rotated scanned pages lose checkbox-to-row alignment:** Pages 1–2 carry PDF `/Rotate = 270` (`842×597` upright landscape), while Pages 3–4 have `/Rotate = 0` (`597×842` portrait) with pixels physically rotated 90° clockwise. `_extract_pdf_vision` sends Page 3 sideways without page numbering labels (`--- Sayfa N ---`), degrading checkbox alignment and page attribution.
2. **OCR schema lacks structured `requested_tests`:** `RESPONSE_SCHEMA` in `document_parser.py` only captures scalar `test_type` and `guideline`, has no array for multiple checked tests, does not separate `sub_method` or `source_page`, does not handle unreadable checkbox marks (`UNCLEAR`), and `SYSTEM_PROMPT` biases selection toward `ISO 10993-23` Intracutaneous Reactivity.
3. **Aggressive false-positive template mapping & blind `ISO_10993_23_IC` fallbacks:**
   - `document_parser.suggest_template` maps ANY `"1099323"` or `"irrit"` string to `"ISO_10993_23_IC"` — wrongly mapping `İrritasyon Testi – Deri Maruziyeti (ISO 10993-23)` to Intracutaneous Reactivity.
   - `document_parser.py` lines 859, 1134, 1150, 1310 fall back with `or "ISO_10993_23_IC"`.
   - `sample_service._TEMPLATE_PATTERNS` maps any `"irritasyon|irritation|reaktivite|oral mukoza|okuler"` to `"ISO_10993_23_IC"`.
   - `sample_service.serialize_sample` (L1384) and `plan_sample` (L1791) silently fall back to `DEFAULT_TEMPLATE_CODE` (`ISO_10993_23_IC`).
   - `Planning.jsx` (L350–353, L382–384, L1445–1456) silently defaults/retains `ISO_10993_23_IC` when a selected sample has `template_code = null` or an unready/ambiguous match, and `planning.py` (`ScheduleStudyRequest` / `PreviewScheduleRequest`) defaults `template_code` to `DEFAULT_TEMPLATE_CODE` without checking `sample`'s resolved document/analysis match state.
4. **TIIS requested tests are never transferred to `SampleRecord` or shown in the drawer:** `document_ingest.apply_document_autofill` ignores requested tests, does not persist them into `sample.document_autofill`, and never runs strict catalog matching.
5. **Section C exposes a manual `Test şablonu` dropdown instead of read-only automatic matching:** `SampleTracking.jsx` Section C renders `<select>` for `Test şablonu` under `"Şablon / ÇY ata"` and has no `Çalışma Bilgileri → Belgeden Okunan Testler` display.

## 2. Target Data Flow (`OCR → kayıt → çekmece → planlama`)

```
TIIS PDF / Image upload
  └─ POST /api/v1/samples/{sample_id}/documents
       ├─ 1. document_parser.parse_document(content, filename)
       │    ├─ _extract_pdf_vision / _extract_image_vision (PyMuPDF @ 200 DPI; embedded text dir check)
       │    ├─ _normalize_scanned_page_orientations (single low-detail Vision orientation pass for scanned pages -> rotate upright via PyMuPDF prerotate(cw_deg))
       │    ├─ _build_messages (explicit "--- Sayfa N ---" markers before every upright image)
       │    ├─ _llm_call (strict JSON schema including requested_tests[])
       │    └─ _normalize_llm_output + catalog enrichment (strict exact matching, NO blind ISO_10993_23_IC fallback)
       ├─ 2. document_ingest.apply_document_autofill(...)
       │    ├─ Merges existing fields (preserving existing role-section permissions & overwrite semantics)
       │    ├─ Collects requested_tests[] across dossier documents (deduplicated, preserving source_filename & source_page)
       │    ├─ Evaluates resolve_sample_template_match(sample, study, requested_tests, study_code_mappings)
       │    ├─ Persists requested_tests + template_resolution inside sample.document_autofill (no destructive DB migration)
       │    ├─ Auto-binds sample.template_code ONLY on unique exact active match (e.g., ISO_10993_23_IC) AND when no approved/locked study plan exists
       │    └─ NEVER creates a Study or StudyStep; NEVER modifies an approved/locked Study's template
       ├─ 3. sample_service.serialize_sample(...)
       │    ├─ Exposes `document_requested_tests` (list) and `template_resolution` (dict) on every serialized sample (list + detail)
       │    ├─ Falls back to reading persisted `sample.document_autofill` (or dossier `Document` rows if autofill pre-dates this feature)
       │    └─ Never fabricates `ISO_10993_23_IC` for unmatched / unready / ambiguous tests
       ├─ 4. SampleTracking.jsx right drawer
       │    ├─ Dedicated read-only `Çalışma Bilgileri` section directly under DocUpload containing `Belgeden Okunan Testler` (one row per test; displays name, sub_method, standard, source page, and per-test readiness / unclear-mark confirmation badge). Updates immediately on upload and persists across page reload.
       │    └─ Section C (`c) Otomatik Takvim & Rapor Tarihleri`): `Test şablonu` is read-only showing the automatic resolution result; `"ÇY ata"` edits ONLY `Çalışma Yöneticisi`.
       └─ 5. Planning (`Planning.jsx`, `planning.py`, `sample_service.plan_sample`)
            ├─ When a sample resolves to `TEMPLATE_NOT_READY` or `CONFIRMATION_REQUIRED`, `Planning.jsx` clears `templateCode`, displays the exact status reason, and disables preview/save/approve (never preselecting `ISO_10993_23_IC`).
            ├─ `POST /planning/preview-schedule`, `POST /planning/schedule-study`, and `POST /samples/{id}/plan` validate `template_resolution` and return HTTP 422 with a clear message if the sample is `TEMPLATE_NOT_READY` or `CONFIRMATION_REQUIRED` (or mismatched template), while preserving full planning behavior for exact-matched `ISO_10993_23_IC` and blank legacy intake records.
```

## 3. Detailed Component Contracts (Updated with Review #1 Resolutions C1–C4 & I1–I5)

### 3.1 Orientation Normalization (`document_parser.py`)
- Dependency-free using existing `pymupdf` (`fitz`):
  - `rotate_image_bytes_cw(image_bytes: bytes, cw_degrees: int, filetype: str = "png") -> bytes`: normalizes `filetype` (`jpg`→`jpeg`, etc.) and rotates by `cw_degrees % 360` using `fitz.Matrix(1, 1).prerotate(deg)` emitting PNG bytes (verified empirically on Page 3 of the sample PDF: `prerotate(270)` turns 90° CW scanned Page 3 upright). Single-image `.jpg`/`.jpeg` uploads are also converted to PNG bytes via `fitz` so `data:image/png;base64,...` is always valid PNG.
  - Embedded-text PDF pages: inspect line `dir` vectors from `page.get_text("dict")` to detect rotated vector text without any API call.
  - Scanned pages (`len(page_text) < 40`) & image uploads: invoke `_orientation_call(pages)` which in live mode (`_llm_call is _call_openai`) runs a single batched low-detail Vision call (`ORIENTATION_SCHEMA`) returning `{ "pages": [{ "page": int, "rotate_cw_to_upright": 0|90|180|270 }] }`. Auth/quota/connection `DocumentParsingError`s propagate cleanly; invalid angle values default safely to `0`. When `_llm_call` is mocked in tests (and `_orientation_call` is not explicitly overridden), live network orientation calls are skipped.
  - Record `page_rotations_applied: Dict[str, int]` on parse result for auditability.
  - Label every page image in `_build_messages` with `--- Sayfa {page_no} ---` before the `image_url` block.

### 3.2 Structured `requested_tests` OCR Schema (`document_parser.py`)
Each item in `requested_tests`:
```json
{
  "name": "İrritasyon Testi",
  "sub_method": "Deri Maruziyeti",
  "standard": "ISO 10993-23",
  "source_page": 3,
  "mark_status": "CHECKED",
  "raw_label": "İrritasyon Testi- Deri Maruziyeti (Irritation Test-Skin Exposure)- ISO 10993-23",
  "study_code": null
}
```
Normalization rules:
- Drop empty/invalid items; preserve `mark_status` strictly as `"CHECKED"` or `"UNCLEAR"`.
- Exclude printed-but-unchecked items (prompt explicitly instructs: NEVER include empty `☐` rows; if a mark is smudged/ambiguous/unreadable, emit `mark_status: "UNCLEAR"` instead of guessing).
- Canonical display format (`format_test_display_label`):
  - With `sub_method`: `"{name} – {sub_method} · {standard}"` (e.g. `İrritasyon Testi – Deri Maruziyeti · ISO 10993-23`)
  - Without `sub_method`: `"{name} · {standard}"` (e.g. `Sensitizasyon Testi · ISO 10993-10`)
- When any item has `mark_status == "UNCLEAR"`, automatically set `needs_review = True` and append a Turkish review warning citing the test and page.
- Check `if not normalized["populated_fields"] and not normalized["requested_tests"]` in `parse_document` so tests-only pages are not falsely flagged empty.
- Remove blind `or "ISO_10993_23_IC"` fallbacks in `parse_document`, `aggregate_dossier`, and remove `CANONICAL_STUDY_CODE_MAPPINGS` silent override in `suggest_template` and `planning.py`. Narrow `default_study_code` selection in `aggregate_dossier` to exact `ISO_10993_23_IC` match.
- Parse standards from `standard`/`guideline` OR embedded inside `name`/`test_type`/`raw_label` (preserving `verify_engine.py:289` where `"ISO 10993-23 Intrakutanöz Reaktivite"` carries the standard in `test_type`).

### 3.3 Strict Exact-Match Catalog Matcher (`backend/app/services/test_catalog_matcher.py`)
Uses Turkish-safe folding (`İ→i`, `ı→i`, `ğ→g`, `ü→u`, `ş→s`, `ö→o`, `ç→c` **before** `.casefold()`) and matches `(name, sub_method, standard, raw_label)` strictly against all 21+ TIIS toxicological & catalog tests:

| Test (name + sub_method + standard) | `test_key` | `catalog_template_code` | Active (`is_pilot_template`)? | Status |
|---|---|---|---|---|
| İrritasyon Testi + **İntrakütanöz** + **ISO 10993-23** | `ISO_10993_23_IC` | `ISO_10993_23_IC` | **Yes** | `MATCHED_ACTIVE` |
| İrritasyon Testi + **Deri Maruziyeti** + ISO 10993-23 | `ISO_10993_23_SKIN` | `None` | **No** | `TEMPLATE_NOT_READY` (`Planlama şablonu hazır değil`) |
| İrritasyon Testi + Oküler / Oral Mukoza / Penil / Rektal / Vajinal + ISO 10993-23 | `ISO_10993_23_{ROUTE}` | `None` | **No** | `TEMPLATE_NOT_READY` (`Planlama şablonu hazır değil`) |
| Generic İrritasyon Testi + ISO 10993-23 (no sub_method) | `ISO_10993_23_UNSPECIFIED` | `None` | **No** | `TEMPLATE_NOT_READY` (never assumes IC) |
| Sensitizasyon Testi + ISO 10993-10 | `ISO_10993_10_SENS` | `ISO_10993_10_SENS` | **No** | `TEMPLATE_NOT_READY` (`Planlama şablonu hazır değil`) |
| İn Vitro Sitotoksisite Testi + ISO 10993-5 | `ISO_10993_5_CYTO` | `ISO_10993_5_CYTO` | **No** | `TEMPLATE_NOT_READY` (`Planlama şablonu hazır değil`) |
| Akut / Subakut / Subkronik / Kronik Sistemik Toksisite + ISO 10993-11 | `ISO_10993_11_*` | catalog code or `None` | **No** | `TEMPLATE_NOT_READY` |
| Pirojenite Testi + USP 151 / EP 2.6.8 | `ISO_10993_11_PYRO` | `ISO_10993_11_PYRO` | **No** | `TEMPLATE_NOT_READY` |
| İmplantasyon (Kas İçi / Deri Altı / Kemik İçi) + ISO 10993-6 | `ISO_10993_6_IMP_*` | `ISO_10993_6_IMP` (or 13W/26W) | **No** | `TEMPLATE_NOT_READY` |
| Hemolitik Etki + ISO 10993-4 | `ISO_10993_4_HEMO` | `ISO_10993_4_HEMO` | **No** | `TEMPLATE_NOT_READY` |
| Genotoksisite AMES (OECD 471) / Mikronukleus (OECD 487) | `OECD_471_AMES` / `OECD_487_MICRO` | `None` | **No** | `TEMPLATE_NOT_READY` |
| Other / Unknown | `UNKNOWN` | `None` | **No** | `TEMPLATE_NOT_READY` |

Key invariants (Review #1 tightened):
- **Standard agreement rule (strict):** For OCR `requested_tests`, `ISO_10993_23_IC` requires BOTH an explicit Intracutaneous/Intradermal sub-method/name AND standard `ISO 10993-23` (never matches Skin Exposure or wrong/missing standard).
- **For free-text `requested_analysis` (Sales / legacy records):** `infer_template_code` delegates to the strict matcher. It NEVER maps `Deri Maruziyeti`, `Oküler`, `Oral Mukoza`, `Penil`, `Rektal`, `Vajinal`, or bare `İrritasyon Testi` to `ISO_10993_23_IC`. Explicit `İntrakütanöz` / `Intracutaneous` / `Intradermal` (with `ISO 10993-23` or no conflicting standard) continues to map to `ISO_10993_23_IC`.
- **Cross-document aggregation & re-upload semantics (C3 + I2):**
  - Guard every `doc.extracted_data` access with `isinstance(ed, dict)` (protects `test_sample_study_sync.py:591`).
  - Within `aggregate_dossier` (ordered newest-first), if one or more `TIIS_FORM` docs provide `requested_tests`, take the **newest** `TIIS_FORM` doc that carries `requested_tests` as the authoritative TIIS test list (so re-uploading a corrected TIIS supersedes the stale TIIS cleanly, while uploading a later CoA or FM.083 preserves the existing TIIS tests!). Non-TIIS docs (e.g., `CONTRACT_ORDER`) still contribute `study_code_mappings` for explicit study-code disambiguation.
  - Deduplicate items by `(test_key, norm_standard, norm_sub_method)` for recognized tests (or `(norm_name, norm_sub_method, norm_standard)` for `UNKNOWN`).
- **Multi-test & confirmation rules (`resolve_sample_template_match`):**
  1. **Approved / locked / executed plan guard (C3):** A sample's template is locked if linked `study` has `status in (APPROVED, IN_PROGRESS, REPORTING, COMPLETED)`, OR `study.protocol_approved_at is not None`, OR any `StudyStep` has execution evidence (`status in (IN_PROGRESS, COMPLETED)` or non-null `actual_start`/`actual_end`/`actual_reference_time`), OR Step 6 official plan approval `done == True`. When locked: preserve existing `study.template_code` / `sample.template_code`, set `locked_by_approved_plan = True`, and never mutate template on OCR upload or `PUT`.
  2. **All document tests returned:** All `CHECKED` and `UNCLEAR` tests are always preserved and returned for drawer display.
  3. **Strict `UNCLEAR` rule (I1):** If ANY item in `document_tests` has `mark_status == "UNCLEAR"` (`unclear_count > 0`), NEVER auto-bind a template: return `status = "CONFIRMATION_REQUIRED"`, `label = "Çalışma eşleşmesi teyit bekliyor"`, `matched_template_code = None`, `auto_bind = False` with explicit reason stating unreadable checkbox mark requires confirmation.
  4. **Selection precedence when `checked_tests` exist and `unclear_count == 0`:**
     - (a) Explicit `study_code` match: match `sample.study_code` against checked tests' `study_code` OR against `study_code_mappings` (matching the mapped test's `test_key` to a checked test). If uniquely 1 test matches → select it.
     - (b) Unique `sample.requested_analysis` tie-breaker: match `sample.requested_analysis` to a canonical `test_key`; if it uniquely matches 1 test in `checked_tests` → select it.
     - (c) Single checked test (`len(checked_tests) == 1`): select it provided `sample.requested_analysis` does not match a *different* canonical `test_key` (if it conflicts → `CONFIRMATION_REQUIRED`).
     - (d) Otherwise (multiple tests without unique study-code or analysis tie-breaker) → `status = "CONFIRMATION_REQUIRED"`, `label = "Çalışma eşleşmesi teyit bekliyor"`, `matched_template_code = None`, `auto_bind = False`.
  5. **Once a single `selected_test` is chosen:**
     - If `selected_test.template_ready` (`is_pilot_template(catalog_template_code)`):
       → `status = "MATCHED_ACTIVE"`, `matched_template_code = catalog_template_code`, `label = f"{tpl.standard} — {tpl.title}"`, `auto_bind = True`.
     - Else:
       → `status = "TEMPLATE_NOT_READY"`, `matched_template_code = None`, `matched_test_label = selected_test.display_label`, `label = "Planlama şablonu hazır değil"`, `auto_bind = False`.
  6. **Fallback when no document tests exist (C4):**
     - If `study` exists and has `study.template_code` → evaluate `study.template_code` (`MATCHED_ACTIVE` vs `TEMPLATE_NOT_READY`).
     - Else if `sample.requested_analysis` is non-empty → evaluate `sample.requested_analysis` strictly FIRST (so editing `requested_analysis` from `İntrakütanöz` to `Deri Maruziyeti` never stays stuck on stale `sample.template_code`!):
       - If `MATCHED_ACTIVE` → `auto_bind = True`, `matched_template_code = "ISO_10993_23_IC"`.
       - Else → `TEMPLATE_NOT_READY`, `matched_template_code = None`, `display_test_name = sample.requested_analysis`.
     - Else if `sample.template_code` is set → evaluate `sample.template_code` (`MATCHED_ACTIVE` vs `TEMPLATE_NOT_READY`).
     - Else → `UNSET` (`"Belirlenmedi"`).

### 3.4 Persistence, Freshness & API Contracts (`document_ingest.py`, `sample_service.py`, `endpoints/samples.py`)
- `document_ingest.apply_document_autofill`:
  - Runs automatic template matching for ALL authorized document uploaders (`SALES`, `TRM_KABUL`, `TRM_ACCEPTANCE`, `TFM`, `SYSADMIN`, `ADMIN`) because `Test şablonu` is system-computed rather than a manual Section C edit.
  - Stores `"requested_tests"` and `"template_resolution"` inside `sample.document_autofill`.
  - When plan is NOT locked and document tests were extracted:
    - If `template_resolution["auto_bind"] is True`: sets `sample.template_code = template_resolution["matched_template_code"]`.
    - If `template_resolution["status"] in ("TEMPLATE_NOT_READY", "CONFIRMATION_REQUIRED")`: clears stale unlocked `sample.template_code = None` (so previously wrong/stale `ISO_10993_23_IC` does not linger).
  - Never creates a `Study` or `StudyStep`; never adds `template_code` to `result["applied"]` (preserves `test_sample_study_sync.py:605`). Returns `"requested_tests"` and `"template_resolution"` on the upload response.
- `sample_service.serialize_sample` (I4 freshness + no N+1):
  - Accepts optional prefetched `dossier_docs` (batch-fetched once by `dossier_key` in `_list_payload`, or queried directly in `detailed=True` / single-sample views).
  - Derives live `document_requested_tests` from live dossier `Document` rows when present (or falls back to `sample.document_autofill["requested_tests"]` only when `dossier_docs` wasn't passed / legacy fixture) so `DELETE /documents/{id}` or `/reparse` never leaves stale tests.
  - Exposes `document_requested_tests` and `template_resolution` on every serialized sample; sets `effective_tat_days = None` when no catalog/active template matches (never silently using `ISO_10993_23_IC` TAT for `Deri Maruziyeti`).
- `endpoints/samples.py` (C2 + C4):
  - `create_sample`: uses strict `infer_template_code`; never binds `ISO_10993_23_IC` for `Deri Maruziyeti`.
  - `update_sample` (`PUT /samples/{id}`): rejects manual `template_code` mutation if locked by an approved/executed plan (409) or conflicting with active read-only automatic matching; when `requested_analysis` changes and plan is unlocked, re-evaluates `resolve_sample_template_match` and syncs `sample.template_code = res["matched_template_code"] if res["auto_bind"] else None`.
  - `plan_one` (`POST /samples/{id}/plan`): validates `template_resolution` BEFORE planning and raises HTTP **422** for `TEMPLATE_NOT_READY` and `CONFIRMATION_REQUIRED` (not 400).

### 3.5 Drawer UI (`SampleTracking.jsx`)
- Right drawer directly under `DocUpload` (rendered whenever `drawerId !== 'new'`, visible to ALL roles including read-only `QA`/`EXECUTIVE`/`STUDY_DIRECTOR` — NOT gated by `perms.can_upload_documents`):
  - Read-only `<Section title="Çalışma Bilgileri" hint="Yüklenen TIIS ve talep belgelerinden okunan testler otomatik listelenir.">`
  - Field **`Belgeden Okunan Testler`** (`data-testid="document-requested-tests"`):
    - One clean row per test (`data-testid="document-requested-test-row"`): `display_label`, `Sayfa {source_page}`, and status pill (`Şablon hazır` vs `Planlama şablonu hazır değil` vs `İşaret okunamadı · Teyit bekliyor`).
    - Updates immediately on upload (`setDetail(res.data.sample)`) and persists across page reload (`GET /samples/{id}`).
  - `DocUpload` upload summary: shows `"Belgeden N test okundu"` when `result.requested_tests?.length > 0` even if `applied.length === 0`.
- Section C (`c) Otomatik Takvim & Rapor Tarihleri`):
  - `Test şablonu` (`data-testid="section-c-template-readonly"`) is **always read-only** showing automatic resolution outcome (`MATCHED_ACTIVE`, `TEMPLATE_NOT_READY`, `CONFIRMATION_REQUIRED`, or `UNSET`).
  - Section C edit action becomes **`ÇY ata`** (`editing === 'plan'`), rendering ONLY the `Çalışma Yöneticisi` `<select>` and submitting ONLY `{ study_director_name: form.study_director_name }`. Update `sample-tracking-status.test.mjs:214` and `translations.js` accordingly.

### 3.6 Planning Flow (`Planning.jsx`, `planning.py`, `sample_service.plan_sample`)
- Remove ALL 4 references to `STUDY_CODE_TEMPLATE_MAP` in `Planning.jsx` (L82, L301, L350, L767) and remove `CANONICAL_STUDY_CODE_MAPPINGS` silent override in `planning.py:356-363`.
- In `Planning.jsx` (C1):
  - Always render `<option value="">{placeholder}</option>` in `<select id="template">` (e.g. `Planlama şablonu hazır değil` / `Çalışma eşleşmesi teyit bekliyor` / `Şablon seçin`) so empty `templateCode === ''` NEVER visually falls back to `ISO 10993-23 — İntrakütanöz Reaktivite Testi`.
  - On mount (`useEffect` L382-384): NEVER blindly default to `tplRes.value.data.default` when an `incomingSample` is blocked or unready; if `incomingSample` is present, resolve from `incomingSample` directly.
  - In `selectSampleForPlanning(sample)`:
    - If `sample.template_resolution` is present:
      - `MATCHED_ACTIVE` → set `templateCode = sample.template_resolution.matched_template_code` (if in active `templates`).
      - `TEMPLATE_NOT_READY` or `CONFIRMATION_REQUIRED` → set `templateCode = ''` and display prominent status banner (`Planlama şablonu hazır değil` / `Çalışma eşleşmesi teyit bekliyor`), disabling `<select id="template">`, Preview, Save Draft, and Approve!
      - `UNSET` → set `templateCode = sample.template_code || ''`.
    - If `sample.template_resolution` is absent (minimal fixture like `planning-export.test.mjs:148`): set `templateCode = (sample.template_code && templates.some(...)) ? sample.template_code : ''`.
  - In `loadCalendar`: do NOT overwrite `templateCode` when `incomingSample` is already being selected or when `matched` has no active template.
- In `planning.py` (`api_preview_schedule`, `api_schedule_new_study`) & `sample_service.plan_sample` (C2):
  - `api_preview_schedule`: resolve `SampleRecord` from `sample_id`, `study_id`, OR `study_code` (if any matches a tracking sample) before checking `template_resolution`.
  - Both `api_preview_schedule` and `api_schedule_new_study`: evaluate `resolve_sample_template_match(db, linked_sample, study)`.
    - If `CONFIRMATION_REQUIRED` → `HTTPException(422, detail="Çalışma eşleşmesi teyit bekliyor...")`.
    - If `TEMPLATE_NOT_READY` → `HTTPException(422, detail=f"{matched_test_label}: Planlama şablonu hazır değil.")`.
    - If `MATCHED_ACTIVE` and `payload.template_code` mismatches `matched_template_code` → `HTTPException(422, ...)`.
    - If `UNSET` (blank legacy/intake sample with no analysis and no document tests) → allow explicit active `payload.template_code` (preserving `test_sales_intake_to_planner_draft_to_director_approval` and `test_multiple_user_roles.py`).

## 4. Verification Plan
1. **TDD Backend Unit & Integration Tests** (`backend/tests/test_tiis_ocr_test_matching.py`):
   - Orientation rotation helper (`rotate_image_bytes_cw` 0/90/180/270 + embedded text dir detection + `_orientation_call` integration + `--- Sayfa N ---` markers).
   - Strict catalog matching: `Deri Maruziyeti · ISO 10993-23` NEVER maps to `ISO_10993_23_IC`; `Sensitizasyon · ISO 10993-10` → `TEMPLATE_NOT_READY`; `İntrakütanöz · ISO 10993-23` → `MATCHED_ACTIVE` (`ISO_10993_23_IC`); wrong standard or missing sub-method rejected.
   - Multi-test PDF without unique tie-breaker → shows ALL tests, `CONFIRMATION_REQUIRED` (`Çalışma eşleşmesi teyit bekliyor`), `template_code=None`.
   - Multi-test PDF WITH unique `requested_analysis` or explicit `study_code` match → binds ONLY if matched test is active (`ISO_10993_23_IC`), else `TEMPLATE_NOT_READY`.
   - Single exact-match active test → auto-binds `ISO_10993_23_IC` without creating `Study` or `StudyStep`.
   - Unreadable checkbox mark (`UNCLEAR`) → preserved in `document_requested_tests` as pending confirmation, `needs_review=True`, never auto-binds template.
   - Approved/locked study plan → OCR upload preserves `study.template_code` and `sample.template_code` untouched.
   - Planning endpoints (`/planning/preview-schedule`, `/planning/schedule-study`, `/samples/{id}/plan`) reject `TEMPLATE_NOT_READY` and `CONFIRMATION_REQUIRED` with HTTP 422 while preserving full Irritation (`ISO_10993_23_IC`) planning.
2. **TDD Frontend Tests** (`frontend/tests/tiis-ocr-drawer-and-planning.test.mjs` + updated `sample-tracking-status.test.mjs`):
   - Drawer renders `Çalışma Bilgileri → Belgeden Okunan Testler` with exact rows on upload and reload, including `UNCLEAR` badge.
   - Section C `Test şablonu` is read-only; `"ÇY ata"` edits ONLY `study_director_name` and never sends `template_code`.
   - `Planning.jsx` never preselects `ISO_10993_23_IC` for `TEMPLATE_NOT_READY` / `CONFIRMATION_REQUIRED` samples and keeps existing Irritation planning working.
3. **Full Regression Suite:** All backend tests (`unittest` + `verify_engine.py`), all frontend tests (`node --test`), `npm.cmd run build`.
4. **REAL OpenAI Vision OCR + Temp DB + Real Browser Verification:**
   - Isolated temp SQLite DB + temp uploads dir + Uvicorn on free local port using real OpenAI credentials (never printed/logged/committed).
   - Upload real `C:\Users\Lenovo\Desktop\DB MEDİKAL DRAPE FORM güncel (2).pdf` via UI/API.
   - Verify real OCR returns **exact 2 rows** (`İrritasyon Testi – Deri Maruziyeti · ISO 10993-23`, `Sensitizasyon Testi · ISO 10993-10`, Page 3), zero unchecked rows, Page 3 rotated upright, drawer displays exact 2 rows immediately & after full page reload, Section C is read-only and NOT bound to `ISO_10993_23_IC`, and Planning does NOT default to `ISO_10993_23_IC`.
