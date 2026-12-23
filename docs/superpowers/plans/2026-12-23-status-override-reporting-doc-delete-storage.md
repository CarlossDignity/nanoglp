# Status Override, Reporting Tab, Document Delete & Storage Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add top-level `Rapor aşamasında` (`REPORTING`) status, rename `Biten` -> `Tamamlandı`, add `SYSADMIN`-only single and bulk manual status override, add `Sil` buttons to every SalesOps/LabOps/Dossier upload slot with GLP RBAC and audit logging, and harden upload disk storage (physical unlink, SHA-256 deduplication, PyMuPDF image compression).

**Architecture:** All file-security, image compression, and path-safe unlinking helpers live in `backend/app/utils/file_security.py` and are consumed by `document_ingest.py`, `documents.py`, `sales_ops_workflow.py`, and `lab_ops_workflow.py`. Status derivation (`effective_status`) and `SYSADMIN` manual override live in `sample_service.py` with explicit endpoints in `endpoints/samples.py`. Frontend exposes the unified status tabs, bulk/single `SYSADMIN` status selectors in `SampleTracking.jsx`, and delete buttons in `SalesOpsWorkflow.jsx` and `LabOpsWorkflow.jsx`.

**Tech Stack:** FastAPI, SQLAlchemy (SQLite), PyMuPDF (`pymupdf`), React 18, Vite, Tailwind CSS, Node `node:test`, Python `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-23-status-override-reporting-doc-delete-storage-design.md`

## Global Constraints
- Zero new Python dependencies: use existing `pymupdf>=1.24.0` for image resize/compression.
- Never modify real `nanolab_glp.db` or live uploads; all tests use isolated temp SQLite DBs and temp upload dirs.
- Preserve 03.11.2026 historical boundary and raw Excel notes/dates; manual status override must never erase historical dates.
- Strict RBAC: manual status override (single/bulk) and deleting files from completed steps are strictly `SYSADMIN` (`has_role(user, "SYSADMIN")`); every mutation writes `AuditLog`.
- Shared-file safety: never unlink a physical file from disk if another `Document`, `Quote`, or `SampleShipment` still references that `stored_name`.

## Review Focus
1. **Shared Quote Attachment Unlink:** Deleting `quote_pdf` or `customer_approval` on Sample #1 of a 2-sample Quote must NOT delete the physical file on disk while Sample #2 or `Quote.attachments` still references it.
2. **Manual Override Stickiness vs Forward Completion:** A `SYSADMIN` override to `COMPLETED` or `PLANNED` on a legacy Excel row with past `planned_start` or missing raw data must NOT revert on reload, yet a subsequent Step 16 final dispatch or cancellation must still advance the status cleanly.
3. **Completed-Step Delete Guard & Re-Open:** Non-SYSADMIN attempting to delete a file from a completed SalesOps/LabOps step must receive HTTP 403/409; `SYSADMIN` deleting a required file (e.g. `signed_agreement`, `ethics_approval_doc`, `payment_invoice`) must mark that step `done=False` so downstream locks remain honest.
4. **Stub/Small Image & PDF Passthrough:** Small PNGs or minimal synthetic test byte payloads (`b"\x89PNG\r\n\x1a\n..."`) must safely fall back without inflating file size or raising decode errors, and PDFs must never be re-encoded.
5. **SHA-256 Re-Upload Deduplication:** Re-uploading the exact same PDF 3 times to Step 02 (`ingest_document`) or draft intake (`stage_draft_documents`) must keep exactly 1 DB row and 1 physical file on disk while still refreshing OCR results.

---

### Task 1: Storage Hardening — Image Compression, Safe Unlink & SHA-256 Deduplication

**Files:**
- Modify: `NanoGlp/backend/app/utils/file_security.py`
- Modify: `NanoGlp/backend/app/services/document_ingest.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/documents.py`
- Create: `NanoGlp/backend/tests/test_status_doc_delete_storage.py`

**Interfaces:**
- Produces in `app.utils.file_security`:
  - `optimize_uploaded_image(content: bytes, filename: str, ext: str, max_dim: int = 1920, jpeg_quality: int = 82) -> Tuple[bytes, str, str]`
  - `safe_unlink_upload(base_dir: Path, stored_name: Optional[str]) -> bool`
  - `is_stored_file_referenced(db: Session, stored_name: str, *, exclude_document_id: Optional[int] = None, exclude_shipment_sample_id: Optional[int] = None) -> bool`

- [ ] **Step 1: Write failing backend tests (`test_01_image_compression_and_passthrough`, `test_02_sha256_dedup_and_physical_unlink_on_delete`) in `NanoGlp/backend/tests/test_status_doc_delete_storage.py`**
  - Verify a 2800x2000 raster PNG compresses to a smaller JPEG (`<= 1920px` max side), a PDF passes through unchanged, and a 20-byte stub PNG falls back cleanly.
  - Verify uploading the identical PDF twice via `POST /api/v1/samples/{id}/documents` and via `POST /api/v1/samples/draft-documents` keeps `len(docs) == 1` and 1 physical file on disk.
  - Verify `DELETE /api/v1/documents/{doc_id}` deletes the DB row AND unlinks the physical file from `UPLOAD_DIR`.
- [ ] **Step 2: Run test to verify FAIL**
  - Run: `python -m unittest tests.test_status_doc_delete_storage -v`
- [ ] **Step 3: Implement `optimize_uploaded_image`, `safe_unlink_upload`, `is_stored_file_referenced`, SHA-256 dedup in `document_ingest.py`, and physical unlink in `endpoints/documents.py`**
- [ ] **Step 4: Run tests to verify PASS & commit**

---

### Task 2: `REPORTING` Top-Level Status, `Tamamlandı` Label & SYSADMIN Single/Bulk Manual Status Override

**Files:**
- Modify: `NanoGlp/backend/app/services/sample_service.py`
- Modify: `NanoGlp/backend/app/services/sample_access.py`
- Modify: `NanoGlp/backend/app/services/lab_ops_workflow.py`
- Modify: `NanoGlp/backend/app/services/sales_ops_workflow.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/samples.py`
- Modify: `NanoGlp/backend/tests/test_status_doc_delete_storage.py`

**Interfaces:**
- Produces in `app.services.sample_service`:
  - `STATUS_LABELS` with `"REPORTING": "Rapor aşamasında"` and `"COMPLETED": "Tamamlandı"`
  - `MANUAL_STATUS_CHOICES = ("EXPECTED", "PLANNED", "ONGOING", "REPORTING", "COMPLETED", "CANCELLED")`
  - `apply_manual_status_override(sample: SampleRecord, new_status: str, actor: User, reason: Optional[str] = None) -> Tuple[str, str]`
  - `clear_manual_status_override(sample: SampleRecord) -> None`
- Produces HTTP endpoints:
  - `POST /api/v1/samples/{sample_id}/manual-status` (`SYSADMIN` only; body `{"status": "...", "reason": "...", "include_children": true}`)
  - `POST /api/v1/samples/bulk-status` (`SYSADMIN` only; body `{"sample_ids": [...], "status": "...", "reason": "...", "include_children": true}`)
- Produces permission flag: `permissions["can_override_status"] = has_role(user, "SYSADMIN")`.

- [ ] **Step 1: Add failing tests (`test_03_reporting_status_and_tamamlandi_label`, `test_04_sysadmin_single_and_bulk_status_override_with_audit_and_rbac`)**
- [ ] **Step 2: Run tests to verify FAIL**
- [ ] **Step 3: Implement `REPORTING` derivation, `Tamamlandı` label, `apply_manual_status_override`, single/bulk endpoints, and override-clearing on Step 16 dispatch / early cancel**
- [ ] **Step 4: Run `test_status_doc_delete_storage` + existing backend status/workflow suites to verify PASS & commit**

---

### Task 3: Backend Document Delete Endpoints & Replacement Unlink for SalesOps, LabOps & Step 02 Docs

**Files:**
- Modify: `NanoGlp/backend/app/services/sales_ops_workflow.py`
- Modify: `NanoGlp/backend/app/services/lab_ops_workflow.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/samples.py`
- Modify: `NanoGlp/backend/tests/test_status_doc_delete_storage.py`

**Interfaces:**
- Produces in `sales_ops_workflow.py`:
  - `delete_file(db, sample, step_key, kind, user, sample_permissions, *, revision: int, index: int = 0) -> Dict[str, Any]`
- Produces in `lab_ops_workflow.py`:
  - `delete_lab_file(db, sample, step_key, kind, user, perms, *, revision: int) -> Dict[str, Any]`
- Produces HTTP endpoints:
  - `DELETE /api/v1/samples/{sample_id}/sales-ops/files/{kind}?step_key=..&revision=..&index=0`
  - `DELETE /api/v1/samples/{sample_id}/lab-ops/files/{kind}?step_key=..&revision=..`
  - `DELETE /api/v1/samples/{sample_id}/documents/{document_id}`

- [ ] **Step 1: Add failing tests (`test_05_sales_ops_file_delete_rbac_replace_unlink_and_quote_sibling_protection`, `test_06_lab_ops_and_step02_document_delete_rbac_and_disk_cleanup`)**
- [ ] **Step 2: Run tests to verify FAIL**
- [ ] **Step 3: Implement SalesOps/LabOps/Step02 delete + replacement unlink + image optimization + `sample_photos` SHA-256 dedup**
- [ ] **Step 4: Run backend test suites to verify PASS & commit**

---

### Task 4: Frontend UI — `Rapor aşamasında` Tab, `Tamamlandı` Label, SYSADMIN Single/Bulk Status Controls & Document `Sil` Buttons

**Files:**
- Modify: `NanoGlp/frontend/src/services/api.js`
- Modify: `NanoGlp/frontend/src/pages/SampleTracking.jsx`
- Modify: `NanoGlp/frontend/src/components/SalesOpsWorkflow.jsx`
- Modify: `NanoGlp/frontend/src/components/LabOpsWorkflow.jsx`
- Create: `NanoGlp/frontend/tests/status-override-and-doc-delete.test.mjs`
- Align affected existing frontend tests if asserting old `'Biten'` label or `REPORTING` under `ONGOING`.

- [ ] **Step 1: Write failing frontend tests in `NanoGlp/frontend/tests/status-override-and-doc-delete.test.mjs`**
- [ ] **Step 2: Run test to verify FAIL**
- [ ] **Step 3: Implement API client helpers, `STATUS_META`/`STATUS_ORDER` (`Rapor aşamasında`, `Tamamlandı`), SYSADMIN bulk status toolbar + drawer status selector, and `Sil` buttons across `SalesOpsWorkflow` (Steps 01–10 + Step 02 OCR docs + `sample_photos`) and `LabOpsWorkflow` (Steps 12–15)**
- [ ] **Step 4: Run ALL frontend tests (`node --test tests/*.test.mjs`) + `npm.cmd run build` to verify 100% PASS & commit**

---

### Task 5: Independent Whole-Branch Code Review (`pro`), Regression Sweep, `PROJECT_CONTEXT.md` & `8796` Preview Restart

- [ ] **Step 1:** Run full affected backend suites (`test_status_doc_delete_storage`, `test_quote_samples_hierarchy`, `test_lab_rev02_workflow`, `test_sales_ops_workflow_rev01`, `test_tree_authorization`, `test_draft_intake_documents`, `test_report_delivery_and_overdue`, `test_sample_shipment` standalone) and full frontend test suite + `npm.cmd run build`.
- [ ] **Step 2:** Dispatch fresh `research` subagent (`Model: "pro"`) for whole-branch adversarial review; fix any Critical/Important findings with regression tests.
- [ ] **Step 3:** Update `NanoGlp/docs/PROJECT_CONTEXT.md` with exact commit hash and verification log.
- [ ] **Step 4:** Restart isolated `http://127.0.0.1:8796` preview server (`preview_tree_auth_8796.db`) and report concisely in Turkish.
