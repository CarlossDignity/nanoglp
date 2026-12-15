# Multi-Protocol E2E Design: Acute Systemic Toxicity, Sensitization (GPMT), and Cytotoxicity Reference Forms

**Date:** 2026-12-15  
**Branch:** `feat/acute-sensitization-cyto-e2e` (base: `c166dd3` / `feat/sensitization-document-review`)  
**Worktree:** `C:\Users\Lenovo\Documents\GitHub\nanoglp_protocols_wt`

## 1. Verified Reference Grounding (Isolated per Study)
Every protocol's design was verified exclusively against its assigned reference folder and cover study code:
- **Acute Systemic Toxicity (`ISO_10993_11_ACUTE`):** Cover code verified as `GLP2026-050` across Study Plan (`GLP2026-050 ... Draft plan.doc`), Draft Report (`GLP2026-050 ... Draft_Report 1 of 2.docx`), Excel Schedule (`GLP2026-050-Schedule ...xlsx`), and raw PDFs (`EX.001`, `FM.083`, `FM.024`, `FM.225`, `FM.090`, `FM.091`, `FM.084`, `Etik kurul Kararı`).
- **Sensitization GPMT (`ISO_10993_10_SENS`):** Cover code verified as `GLP2026-023` across Study Plan (`GLP2026-023 ... Draft Plan (2 of 2).doc`), Final Report (`GLP2026-023 ... Final Report (1 of 2).doc`), and raw PDFs (`15`, `16/FM.225`, `19/FM.090`, `20/FM.091`, `23`, `29/FM.092`, `31/FM.024`, `37/FM.084`, `07`, `09`, `10`).
- **Cytotoxicity MTT (`ISO_10993_5_CYTO`):** Cover code verified as `GLP2026-035` across `01.FİHRİST.PDF`, `02.ÇALIŞMA TAKVİMİ.PDF`, `06.ÇALIŞMA RAPORU.PDF`, and all 8 pending forms (`FM.235`, `FM.237`, `FM.240`, `FM.241`, `FM.242`, `FM.243`, `FM.088`, `FM.027`).
- **Zero Reference Leakage Rule:** No animal counts, dates, animal IDs, lot numbers, or conclusions from `GLP2026-050`, `GLP2026-023`, or `GLP2026-035` are carried as defaults into new studies. Missing study-specific values stay blank / `TBD` and are surfaced transparently.

## 2. Shared Architecture & Cross-Protocol Rules
1. **Protocol Registry (`protocol_registry.py`):**
   - Register `("ISO_10993_11_ACUTE", "acute-v1")` and `("ISO_10993_10_SENS", "sens-gpmt-v1")` in `_REGISTERED_SPECS` with `lifecycle_status="PRODUCTION"`, `readiness_status="READY"`, `schedule_mode="FIXED_STANDARD"`.
   - Enable `planning_preview`, `draft_schedule`, `operational_plan_approval`, `study_plan_docx`, `draft_report_docx`, `raw_data_verification`, `uses_water_bath_72h`, `uses_animals`, `uses_study_approval_workflow`, `sample_workflow_plan_sign`, `sample_workflow_final_sign`, `customer_draft_approval`, `final_report_release`. Keep `fm084_legacy_routes=False` and `sd_ic_workspace=False` so Acute and Sensitization never route into Irritation's FM.084/FM.180 builders.
   - Add per-action `action_availability` (`planning`, `raw_data`, `study_plan_docx`, `draft_report_docx`, `approval`, `final_report`) to `build_readiness_payload()` so UI replaces ambiguous `"Hazır Değil"` labels with explicit available vs blocked actions and concrete blocker reasons next to each disabled button.
2. **Study Code Gate & Document Conflict Detection:**
   - Official study code (`not sample.study_code_pending`) remains mandatory before planning preview, draft schedule save, Study Plan DOCX, and Draft Report DOCX across all protocols.
   - `sample_document_state.py` / `sample_service.py` computes `document_conflicts` when uploaded study documents (TIIS, Sponsor Agreement, CoA, FM.083, HADYEK, etc.) report conflicting values for the same field, surfacing both values, document names, and source pages for user review/editing.
3. **True Second-Person Verification Guard:**
   - Across Irritation, Acute, Sensitization, and Cytotoxicity: OCR `MATCH` alone is NEVER counted as verified.
   - Verification records store `(verified_by_id, verified_by_name, verified_at, decision, reason, digital_revision, digital_value, ocr_value, source_page)`.
   - Self-verification (`reviewer.id == entered_by_id`) is rejected with `HTTP 403`.
   - Editing a digital record or replacing a source scan invalidates affected verifications, requires a correction reason, and logs `AuditLog`.
   - Blank cell (`None`/empty), numeric zero (`0` / `"0"`), and unreadable OCR (`None` with unreadable status) remain strictly distinct.
   - Card header `"Doğrulandı"` counts reflect strictly verified rows.

## 3. Acute Systemic Toxicity (`ISO_10993_11_ACUTE@acute-v1`)
1. **Schedule (`templates.py`, `scheduling_engine.py`, `operation_plan_xlsx.py`):**
   - Experiment Start = `Day -5` (offset 0) → Dosing = `Day 0` (offset 5, fixed ref time `10:00`) → Experiment Completion = `Day 3` (offset 8).
   - 6 operational `StudyStep` rows: `Day -5` Acclimatization/Vet/Randomization/Weight, `Day -3` 72h Polar & Non-Polar Extraction (`EQ-WB-001` lock Day -3..Day 0), `Day 0` Pre-dose Weight/Volume Calc/Subcutaneous Dosing/Immediate+4h Obs, `Day 1` 24h Obs+Weight, `Day 2` 48h Obs+Vet Exam+Weight, `Day 3` 72h Obs+Final Weight+Euthanasia.
   - Room: `MOUSE_ROOM` (`Fare Odası`), default 2 cages; personnel workload (9h), biological fixed-time, room cage, and 72h water-bath capacity conflicts checked natively by `scheduling_engine.py`.
   - `operation_plan_xlsx.py`: renders full 9-day (`Day -5..Day 3`, including intermediate daily monitoring `Day -4, -2, -1`) Acute Excel schedule dynamically from the study's actual dates.
2. **Raw Data & Study Dossier (`acute_study.py`, `AcuteStudyForms.jsx`):**
   - Preserve `c166dd3`'s 3 cards in `Ham Veriler`: `FM.084` (Body Weight → §22.5), `FM.090` (Mortality → §22.1), `FM.091` (Clinical Signs → §22.2–22.4).
   - Add structured `study_config` & `EX.001` animal roster (kept inside `AcuteStudyForm` `EX001` digital payload) separating `study_animal_no` (çalışma içi hayvan no, e.g. `1..20`) from `animal_id` (hayvan kimliği, e.g. `M101..M120`), plus group, sex, species, strain, route, dose volume, HADYEK protocol/date, extraction details (`FM.225`), and room temp/humidity (`FM.024`).
   - Day-only guard on `FM.091`: if only `D0..D3` are recorded, never fabricate `IMMEDIATE`/`4H` from `D0`.
   - Add per-observation second-person verification (`POST /samples/{id}/acute/{form}/verify`) + discrepancy review UI directly in each card (and summary counts in `RawFormCardHeader`), showing source scan page image alongside Digital vs OCR values and mandatory justification.
   - Keep `Çalışma Belgeleri` tab for uploaded/external Plan, Schedule, Report, and supporting PDFs (`EX.001`, `FM.083`, `FM.024`, `ETHICS`, `FM.225`).
3. **DOCX Outputs (`services/acute_docx.py`):**
   - `build_acute_study_plan_docx(db, study)` → Sections 1–25 mirroring `GLP2026-050` Study Plan using live study metadata and scheduled dates (`TBD` where missing).
   - `build_acute_draft_report_docx(db, study)` → Full Acute Draft Report mirroring `GLP2026-050` Report with verified Tables `22.1` (Mortality summary), `22.2` (Clinical signs summary), `22.3` (Treatment individual), `22.4` (Acclimatization individual), `22.5` (Body weights + group means & % change), `22.6` (Administration details), plus Section 10.3 extract table and a `Source Traceability Appendix` mapping every table to its verified form, scan page, and verifier. Reports missing/unverified fields explicitly in readiness metadata and next to the download button.

## 4. Sensitization GPMT (`ISO_10993_10_SENS@sens-gpmt-v1`)
1. **Schedule (`templates.py`, `scheduling_engine.py`, `operation_plan_xlsx.py`):**
   - Experiment Start = `Day -7` (offset 0) → Intradermal Induction = `Day 0` (offset 7) → Topical Induction = `Day 7` (offset 14) → Challenge = `Day 21` (offset 28) → Final Observation & Euthanasia = `Day 24` (offset 31).
   - 3 distinct 72-hour extraction windows (`Day -3..0`, `Day 4..7`, `Day 18..21`) checked against `EQ-WB-001` capacity! Room: `GUINEA_PIG_ROOM` (`Kobay Odası`), default 3 cages.
   - Conditional Day 6 SDS 10% pre-treatment and conditional Re-challenge phase only activate when enabled for the specific study.
   - `operation_plan_xlsx.py`: renders the complete GPMT phase calendar from the study's actual dates.
2. **Raw Data & Study Dossier (`sensitization_study.py`, `fm092.py`, `SensitizationSourceCheck.jsx`):**
   - Extend `FM.092` to cover ALL Magnusson-Kligman phases while keeping existing Challenge (`Table 9–10`) fields & APIs backward-compatible:
     - **Intradermal Induction (`Table 6`):** 24h & 48h, Sites 1–3, LSR/RSR × Erythema/Oedema.
     - **Topical Induction (`Table 7` Polar G1/G2 & `Table 8` Non-Polar G3/G4):** 1h & 24h post-patch removal, Erythema/Oedema + volume.
     - **Challenge (`Table 9` Polar G1/G2 & `Table 10` Non-Polar G3/G4):** 24h (Day 23) & 48h (Day 24), Left Flank / Right Flank.
     - **Conditional Phases:** `sds_pretreatment_used` and `rechallenge_enabled` (2nd challenge LF/RF 24h/48h only shown/exported when enabled on that study!).
   - Add actionable raw data cards in `Ham Veriler` matching `c166dd3`'s card layout:
     - `FM.092` (GPMT Skorlama — Tables 6–10)
     - `FM.091` (Klinik Gözlem — Tables 1, 3, 4: Polar G1/G2 vs Non-Polar G3/G4, Acclimatization + Days 0–24)
     - `FM.090` (Mortalite / Morbidite — Table 2)
     - `FM.084` (Vücut Ağırlığı — Table 5: Day 0 & Day 24)
   - Add `Çalışma Belgeleri` tab for Sensitization supporting documents (`EX.001` animal roster + randomization, `FM.225` 3-phase extraction prep, `FM.083`, `FM.024`, `ETHICS`, `PLAN`, `SCHEDULE`, `REPORT`).
   - Add second-person verification (`POST /samples/{id}/sensitization/{form}/verify` & `POST /samples/{id}/fm092/verify`) with strict segregation (`verifier != operator`, `HTTP 403`), mandatory reason, and `AuditLog`.
   - Update `raw_forms.py` so `"092"` is detected positively in filename & PDF text checks.
3. **DOCX Outputs (`services/sensitization_docx.py`):**
   - `build_sensitization_study_plan_docx(db, study)` → Sections 1–26 mirroring `GLP2026-023` Study Plan from live study data.
   - `build_sensitization_draft_report_docx(db, study)` → Full GPMT Draft Report mirroring `GLP2026-023` with verified Tables `1–10` (plus Re-challenge table if enabled), Polar/Non-Polar, Test/Control, Left/Right, 24h/48h separations preserved, scientific conclusion explicitly held for Study Director review, plus `Source Traceability Appendix`.

## 5. Cytotoxicity (`ISO_10993_5_CYTO@cyto-mtt-l929-draft-v0`) — 8 Reference Forms
- Preserve existing `FM.244` / `FM.245` / `FM.246` plate entry, exact Decimal viability math, dual blank diagnostics, OCR comparison, and verification untouched.
- Add `CytotoxicityReferenceFormRecord` (stored cleanly per `(study_id, form_code)`) for the 8 forms audited from `GLP2026-035_EĞİTİM`:
  - **Mapped digital + scan cards (`FM.235`, `FM.237`, `FM.240`, `FM.241`, `FM.242`, `FM.243`):** structured digital entry fields + PDF scan upload + explicit report section badge (`§7.2`, `§8.1`, `§6.3`, `§8.2`, `§8.3`, `§8.4`, `§8.5`) + impact explanation; `FM.243` explicitly keeps microscopic check as raw `"Uygun"/note` and NEVER fabricates §11.1 narrative morphology prose.
  - **Document-archive / range-summary cards (`FM.088` SOP & Device Lists, `FM.027` Temp/Humidity Logs):** marked explicitly as archive/supporting forms with PDF upload + optional summary metadata, while surfacing the two open QA/Anoop policy questions (whether `FM.088` blocks draft report vs study closure, and which `FM.027` device subset is mandatory at closure).
- Expose verified/entered fields from `FM.235..FM.243` in `GET /studies/{id}/cytotoxicity/report-data` and upgrade `CytotoxicityWorkspace.jsx` so all 8 forms are actionable cards instead of static info boxes.
