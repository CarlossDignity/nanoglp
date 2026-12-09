# NanoGLP — In Vitro Sitotoksisite – MTT (L929) Uygulama Planı (TDD)

**Temel Spesifikasyon:** `NanoGlp/docs/superpowers/specs/2026-12-09-in-vitro-cytotoxicity-mtt-design.md` (Rev. 2 — İnceleme #1 tüm C1–C6 & I1–I6 bulguları işlendi)  
**Dal / Worktree:** `feat/in-vitro-cytotoxicity-mtt` (`C:\Users\Lenovo\Documents\GitHub\nanoglp_cyto_wt`)  
**Taban Commit:** `e0487fd`

---

## Görev 1: `TestProtocolRegistry`, Sürümlü Modeller ve Rapor/Plan/Planlama Yönlendirme Koruması

### Oluşturulacak / Güncellenecek Dosyalar
- **Yeni:** `NanoGlp/backend/app/services/protocol_registry.py`
  - `ProtocolSpec` dataclass: `template_code`, `template_version`, `standard`, `title`, `category`, `lifecycle_status`, `readiness_status`, `schedule_mode`, `capabilities`, `pending_confirmations`, `blocking_reasons_by_capability`, `study_plan_builder_key`, `draft_report_builder_key`.
  - `resolve_protocol(study_or_code, template_version=None) -> ProtocolSpec`:
    - `None` / `""` -> `("ISO_10993_23_IC", "ic-v1")` (legacy DB ve `test_fm084.py` `SimpleNamespace` uyumluluğu).
    - `"ISO_10993_23_IC"` + `None|"ic-v1"` -> `("ISO_10993_23_IC", "ic-v1")`.
    - `"ISO_10993_5_CYTO"` (alias `"ISO_10993_5_CYT"`) -> `("ISO_10993_5_CYTO", "cyto-mtt-l929-draft-v0")`.
    - Diğer bilinen katalog kodları (örn. `"ISO_10993_10_SENS"`) -> `(code, "catalog-unready-v0")` (`NOT_READY`).
    - Bilinmeyen kod -> `UnknownProtocolError` (`422`).
  - `build_readiness_payload(study_or_code, template_version=None, capability=None) -> dict`.
  - `require_protocol_capability(study_or_code, capability, *, template_version=None, action_label="", status_code=409) -> ProtocolSpec` (yapısal `ProtocolReadinessError` fırlatır).
  - `build_study_plan_for_study(db, study) -> bytes` & `build_draft_report_for_study(db, study) -> bytes`: merkezi builder dispatch.
- **Güncelle:** `NanoGlp/backend/app/models/study.py` & `NanoGlp/backend/app/models/sample.py`
  - Nullable `template_version = Column(String(64), nullable=True)` ekle.
- **Güncelle:** `NanoGlp/backend/app/schemas/study.py`
  - `StudyBase` / `StudyCreate` / `StudyUpdate` / `StudyOut` içine `template_code`, `template_version` ve `StudyOut` içine `protocol_readiness: Optional[Dict[str, Any]] = None` (computed veya endpoint serializer).
- **Güncelle:** `NanoGlp/backend/app/services/templates.py`
  - `ISO_10993_5_CYTO` içindeki 4 adımlı teyitsiz örneği kaldırıp tek geçici Day 0 başlangıç çapa adımı yap; `equipment_codes=()`, `equipment_windows=()`, `is_biological_fixed_time=False`, `is_biological_reference=False`.
  - `get_template(code, db=db)` yalnız `protocol.capabilities["uses_system_calibration"] == True` ise `SystemCalibration` satırlarını uygular (C4 çözümü).
- **Güncelle:** `NanoGlp/backend/app/services/study_plan_docx.py` & `NanoGlp/backend/app/services/fm084.py`
  - Servis girişinde `require_protocol_capability(study, "study_plan_docx")` / `require_protocol_capability(study, "draft_report_docx")` savunması ekle.
- **Güncelle:** `NanoGlp/backend/app/services/scheduling_engine.py`, `NanoGlp/backend/app/services/operation_plan_xlsx.py`, `NanoGlp/backend/app/api/v1/planning.py`, `NanoGlp/backend/app/api/v1/endpoints/studies.py`, `NanoGlp/backend/app/api/v1/endpoints/samples.py`, `NanoGlp/backend/app/services/sample_service.py`, `NanoGlp/backend/app/api/v1/endpoints/fm084.py`
  - `get_study_extraction_usage`: `uses_water_bath_72h` kontrolü.
  - `schedule_new_study`: `study.template_version = spec.template_version` yazar; `DRAFT_PROVISIONAL` ise `sync_replan_report_dates` otomatik `+3 gün` üretmez (I3).
  - `can_approve` / `can_approve_immediately` (`scheduling_engine.py:2246, 2440, 4563`): `operational_plan_approval` kontrolü (C5/5).
  - `GET /planning/templates` & `GET /samples`: `ISO_10993_23_IC` (`PRODUCTION`), `ISO_10993_5_CYTO` (`DRAFT_TEST_MODE`) ve katalog hazırlık metası (`catalog_templates`) döner.
  - `GET/PUT /planning/calibration`: yalnız kalibrasyonu aktif (`PRODUCTION`) protokoller (C4).
  - `POST /planning/preview-schedule`, `POST /planning/schedule-study`, `POST /samples/{id}/plan`: mevcut kayıtla çelişen şablonu sessizce ezmez (I5); `ISO_10993_5_CYTO` taslak planlamasına izin verir; `NOT_READY` için yapısal `409` döner.
  - `POST /planning/studies/{id}/approve` & `auto_approve`: `operational_plan_approval` denetler (`409` yapısal).
  - `GET /studies/{id}/export-study-plan` & `GET /samples/{id}/study-plan-docx`: merkezi `build_study_plan_for_study` kullanır (`409` yapısal).
  - `POST /studies/`: opsiyonel `template_code` kanonikleştirir, bilinmeyeni `422` reddeder, `template_version` yazar (I5).
  - `POST /studies/{id}/complete`: `final_report_release` kontrolü (`409`).
  - `POST /samples/{id}/workflow/{step}` & `build_stepper`: IC Steps 1–11 korunur; `uses_animals=False` için Step 2/3 N/A + `409`; `ISO_10993_5_CYTO` / `NOT_READY` için Step 6/11 resmi bypass `409` (C5/3).
  - `operation_plan_xlsx.py:145`: protokol-duyarlı dipnot (I6).
- **TDD Test Dosyası:** `NanoGlp/backend/tests/test_protocol_registry_and_routing.py` (önce yaz, çalıştır → kırmızı; uygula → yeşil).

---

## Görev 2: Sitotoksisite – MTT (L929) Veri Modeli, Hesaplama Motoru, Raw Verification & OCR Karşılaştırması

### Oluşturulacak / Güncellenecek Dosyalar
- **Yeni:** `NanoGlp/backend/app/models/cytotoxicity.py` (`CytotoxicityPlateRecord`, `CytotoxicityPlateVersion`); `app/models/__init__.py` ve `endpoints/studies.py` (`purge_study_cascade`, `reset_all_operational_data`) güncellenir (C5/4).
- **Yeni:** `NanoGlp/backend/app/services/cytotoxicity_mtt.py`
  - Kanonik 11 grup (`BLANK_LEFT/RIGHT/TOP/BOTTOM`, `EXTRACTION_MEDIUM`, `POSITIVE_CONTROL`, `NEGATIVE_CONTROL`, `TEST_100`, `TEST_50`, `TEST_25`, `TEST_12_5` — C1!).
  - 8×12 kuyu validasyonu (`A1`–`H12`, ayrık grup üyeliği, `EXTRACTION_MEDIUM` boş olamaz ve `mean_raw > 0`).
  - Kesin `Decimal` hesaplama: `FM.244` (3dp basılı ortalama + tam ortalama + SD), `FM.245` (yuvarlanmamış ham ortalamalardan 2dp `%` canlılık; `GLP2026-035` 12 değerini birebir üretir; `EXTRACTION_MEDIUM` `%100.00` referans ayrı; `TEST_100 < 70%` vurgulu ama sınır ifadesi teyit bekliyor), `FM.246` (iki blank adayı `blank_all_wells_mean` ve `blank_four_edge_groups_mean` + iki paydalı sağ/sol fark + `PROVISIONAL_PENDING_SOP_CONFIRMATION`).
  - `save_plate_record(db, study, user, solvent_phase, payload)` → v2+ için zorunlu `change_reason`, `CytotoxicityPlateVersion` kaydı, ve `FM244`/`FM245`/`FM246` `RawManualEntry` özet slot senkronizasyonu (3dp OD / 2dp %; değişen slotlarda yeni `RawManualEntryVersion` + eski aktif `RawFieldVerification` iptali — I2!).
  - `build_cytotoxicity_workspace(db, study)` ve `build_cytotoxicity_report_data(db, study)` (yalnız `is_verified=True` alanlardan beslenir; morfoloji `PENDING_CONFIRMATION`; destek/referans formları `reference_forms_pending_confirmation`).
- **Güncelle:** `NanoGlp/backend/app/services/raw_data_verification.py`, `NanoGlp/backend/app/api/v1/endpoints/raw_data_verification.py`, `NanoGlp/backend/app/services/raw_forms.py`
  - `parse_strict_value`: `decimal_od` ve `decimal_pct` eklenir (`0.242`/`0,256` kabul edilir; `FM.084` binlik ayırıcı koruması bozulmaz — C2!).
  - `FORM_TEMPLATES`: `FM244`, `FM245`, `FM246` tanımları (Polar & Apolar ayrı `page_key`, `unconfirmed_schedule_date=True`, `expected_date=None`) + OCR kuralları.
  - `PROTOCOL_FORM_PROFILES["ISO_10993_5_CYTO"]`: `manual_forms=["FM244", "FM245", "FM246"]`, `shared_or_manual_forms=[]`, `derived_forms=[]`, `supporting_docs=[]` (I1!).
  - `authorize_study_access` & `_get_entry_block_info`: `raw_data_verification` & `raw_data_in_draft_test_mode` yetenekleriyle yönlenir (C3!).
  - Doğrudan manuel girişin `FM244/245/246` üzerine yazmasını engelle (`409`, plaka editörünü tek kaynak tut — I2!).
  - `GET /raw-verification/draft-report`: `build_draft_report_for_study` üzerinden yönlenir (hazır değilse `409`).
  - `POST /raw-verification/draft-approvals`, `POST /raw-verification/final-report-approve`, `POST /raw-verification/shared-sources`: protokol yeteneği kapısı (`409` — C5/1, C5/2!).
  - `build_study_report_readiness`: `protocol_readiness`, `template_version`, `reference_forms_pending_confirmation` ekler.
  - `raw_forms.py`: `detect_form_code_from_filename` / PDF tespitine `244, 245, 246` eklenir.
- **Yeni:** `NanoGlp/backend/app/api/v1/endpoints/cytotoxicity.py` (mounted in `api.py`)
  - `GET /studies/{study_id}/cytotoxicity/workspace`
  - `PUT /studies/{study_id}/cytotoxicity/plates/{solvent_phase}` (`Depends(get_current_user)` + `authorize_study_access(action="MANUAL_ENTRY")` — C6!)
  - `GET /studies/{study_id}/cytotoxicity/report-data`
- **TDD Test Dosyası:** `NanoGlp/backend/tests/test_cytotoxicity_mtt.py` + `test_raw_data_verification.py:1269` güncellemesi (I4).

---

## Görev 3: Gerçek İzlenebilir Onay İş Akışı (`StudyApprovalStep`)

### Oluşturulacak / Güncellenecek Dosyalar
- **Yeni:** `NanoGlp/backend/app/models/study_approval.py` (`StudyApprovalStep`); `app/models/__init__.py` & `endpoints/studies.py` cascade temizliğine eklenir (C5/4).
- **Yeni:** `NanoGlp/backend/app/services/study_approvals.py`
  - Sitotoksisite için `PLAN_APPROVAL` (`STUDY_DIRECTOR`, `QA`, `MANAGEMENT`, `SPONSOR`), `REPORT_APPROVAL` (`STUDY_DIRECTOR`, `QA`, `MANAGEMENT`), `CUSTOMER_DISPATCH` (`CUSTOMER_DISPATCH`) ayrı olaylar.
  - Politika metası: `sequence_enforced=False`, `sequence_confirmation_pending=True`, `sponsor_rbac_confirmation_pending=True`.
  - Per-step RBAC (`STUDY_DIRECTOR`, `QA` [qa_officer_id kapsamlı], `MANAGEMENT` [`TFM`/`PLANNING_COORDINATOR`], `SPONSOR` [zorunlu `approver_name` + `external_reference`, `is_external_recorded=True`], `CUSTOMER_DISPATCH`) + her adım için `can_act` / `can_act_reason` hesaplaması (C6!).
  - Belge sürümü (`v1` → `v2`) açma (`create_approval_version`), geçmiş sürümleri değiştirmeden saklama, `AuditLog` kaydı.
  - İrritasyon (`ISO_10993_23_IC`) için mevcut Step 6 / operational approve / `RawDraftApproval` / `RawReportApproval` / Step 11 özetini salt-okunur birleşik görünüm olarak yansıtma (sıfır regresyon!).
- **Yeni:** `NanoGlp/backend/app/api/v1/endpoints/study_approvals.py` (`Depends(get_current_user)` — C6!, mounted in `api.py`)
  - `GET /studies/{study_id}/approvals`
  - `POST /studies/{study_id}/approvals/steps/{step_id}/act` (`action`: `APPROVE` | `REJECT` | `REVOKE`)
  - `POST /studies/{study_id}/approvals/versions`
- **TDD Test Dosyası:** `NanoGlp/backend/tests/test_study_approvals.py`.

---

## Görev 4: Frontend Entegrasyonu ve İzolasyon

### Oluşturulacak / Güncellenecek Dosyalar
- **Güncelle:** `NanoGlp/frontend/src/services/api.js`
  - Cytotoxicity (`getCytotoxicityWorkspace`, `saveCytotoxicityPlate`, `getCytotoxicityReportData`) ve Study Approvals (`getStudyApprovals`, `actOnStudyApprovalStep`, `createStudyApprovalVersion`) istemci fonksiyonları; `extractBlobError` structured detail desteği.
- **Yeni:** `NanoGlp/frontend/src/components/CytotoxicityWorkspace.jsx`
  - Polar / Apolar ayrı sekmeler, 8×12 / grup bazlı `FM.244` absorbans girişi + sürüm/düzeltme gerekçesi, canlı `FM.245` (%100/%50/%25/%12,5 + kontroller) tablosu, ayrı `FM.246` geçerlilik/blank tanı kartı, OCR tarama yükleme, rapor veri önizleme ve teyit bekleyen kural uyarıları.
- **Yeni:** `NanoGlp/frontend/src/components/StudyApprovalsPanel.jsx`
  - `PLAN_APPROVAL` (`ÇY`, `QA`, `Yönetim`, `Sponsor`), `REPORT_APPROVAL` ve `CUSTOMER_DISPATCH` ayrı kartlar; belge sürümü geçişi (`v1`/`v2`); sunucu `can_act` bayrağına bağlı butonlar (C6!); Sponsor harici kayıt formu & teyit bekleyen politika uyarıları.
- **Güncelle:** `NanoGlp/frontend/src/pages/Planning.jsx`
  - Sıfır şablon sızıntısı (`selectSampleForPlanning`, `syncFormWithStudy`, `loadCalendar`); katalog hazırlık rozetleri; taslak/hazır-değil kilitleri ve `extractBlobError` düzeltmesi (I5).
- **Güncelle:** `NanoGlp/frontend/src/pages/Studies.jsx`
  - Protokol rozeti (`template_code`, `template_version`, hazırlık durumu), Yeni Çalışma modalında `template_code` seçimi, `Study Plan İndir` `extractBlobError` + hazırlık kilidi, non-IC `Study Report İndir` ortak `/raw-verification/draft-report` yolu + hazırlık kilidi (IC legacy `/fm084/draft` korunur), `"Onaylar"` sekmesi, hardcoded `'Salin'/'Yağ'/'EQ-WB-001'` temizliği.
- **Güncelle:** `NanoGlp/frontend/src/components/StudyRawDataModal.jsx`
  - Protokol hazırlık bandı, `ISO_10993_5_CYTO` için `CytotoxicityWorkspace` + `StudyApprovalsPanel` + `İnceleme` + `Rapor` sekmeleri; `NOT_READY` 3. test için açık `PROTOCOL_NOT_READY` durumu; IC için mevcut 4 sekme + `Onaylar` özeti; `FM177` / `SdReportWorkspace` / `/fm084/forms` yalnızca destekleyen protokolde gösterilir.
- **Güncelle:** `NanoGlp/frontend/src/pages/SampleTracking.jsx`
  - Şablon seçeneklerinde hazırlık rozeti & In Vitro `"Hayvan yok"`, Study Plan DOCX hazırlık hatası gösterimi, In Vitro Step 2/3 N/A görünümü.
- **Testler:** `NanoGlp/frontend/tests/cytotoxicity-and-routing.test.mjs` + `report-download.test.mjs` & `raw-review.test.mjs` esbuild stub güncellemeleri (I4).

---

## Görev 5: İnceleme #2 (Kod & Regresyon) + Tur 2 Kanıtları + Kapanış
1. Bağımsız **İnceleme #2** subagent'ı (`e0487fd..HEAD`) + kritik/önemli bulguların kapatılması.
2. Tüm backend + frontend test süitleri ve `npm.cmd run build` doğrulaması.
3. Temiz geçici DB + geçici uploads üzerinde `http://127.0.0.1:8796` başlatılarak:
   - Tur 2 API kanıt betiği (`İrritasyon → Sitotoksisite → İrritasyon`, eşzamanlı iki çalışma, legacy `template_version=NULL` irritasyon yeniden dışa aktarımı, `ISO_10993_10_SENS` 3. test koruması, 12 canlılık kıstası, onaylar, OCR karşılaştırması).
   - Tur 2 gerçek tarayıcı (`browser` subagent, `Model: "flash"`) doğrulaması (`BROWSER_HOST_FACTS` ile çapraz doğrulamalı).
4. `PROJECT_CONTEXT.md` güncellemesi, temiz yerel commit (yalnız `feat/in-vitro-cytotoxicity-mtt` dalında; merge/push/deploy YOK) ve teslim raporu.
