# Design: Top-Level `Rapor aşamasında` Status, SYSADMIN Manual/Bulk Status Override, Per-Slot Document Deletion & Upload Storage Hardening

**Date:** 2026-12-23
**Branch:** `feat/tree-authorization`
**Status:** Approved by user

## Intent & Why

Historical Excel records (especially Non-GLP records and older GLP studies lacking digital raw data) remain stuck in `Beklenen`, `Planlanan`, or `Devam eden` because legacy rows do not carry full Rev.02 workflow completion chains. At the same time, staff occasionally upload wrong documents or upload the exact same PDF 2–5 times hoping for a better OCR read, and the current backend leaves orphaned/replaced files and uncompressed phone photos on disk.

## Approved Scope

1. **Top-Level Status Tabs & Naming (`SampleTracking` + `sample_service.py`):**
   - Top status filter bar order: `Tüm Durumlar · Devam eden · Rapor aşamasında · Planlanan · Beklenen · Tamamlandı · İptal`.
   - Rename `COMPLETED` label from `Biten` to **`Tamamlandı`** everywhere in Sample Tracking.
   - Promote `REPORTING` (**`Rapor aşamasında`**) to a first-class top-level status: both digital studies in `StudyStatus.REPORTING` AND legacy/active studies whose experiment phase has ended or whose draft report is delivered / in customer review / awaiting final dispatch automatically classify as `REPORTING`, while `ONGOING` (`Devam eden`) represents actively running in-experiment studies.
2. **SYSADMIN Single + Bulk Manual Status Override:**
   - Strictly `SYSADMIN`-only (`can_override_status`).
   - **Bulk action:** In the table selection bar (e.g., filter `Non-GLP` -> select all -> choose `Tamamlandı` -> apply), `POST /api/v1/samples/bulk-status` updates all selected samples (and optionally their child test records) in one atomic transaction.
   - **Single action:** Compact status selector in the right drawer header (`POST /api/v1/samples/{sample_id}/manual-status`).
   - Persists an explicit `workflow["_manual_status_override"]` so legacy Excel dates or missing raw data never revert the manual status back; cleared automatically if a genuine future workflow milestone occurs (e.g. Step 16 final dispatch or cancellation). Every change writes old -> new status to `AuditLog`.
3. **Document Delete (`Sil`) Button Across Every Upload Slot:**
   - **SalesOps (Steps 01–10):** `quote_pdf`, `customer_approval`, Step 02 `Document` (TIIS/CoA/MSDS/SDS) + `sample_photos[i]`, Step 06 `generated_agreement`, Step 07 `signed_agreement`, Step 09 `shipment_photo_inside` / `shipment_photo_outside` / `shipment_photo`, Step 10 `payment_invoice`.
   - **LabOps (Steps 12–15):** `ethics_approval_doc`, `animal_delivery_doc`, `animal_suitability_doc`, `animal_disinfection_doc`, `animal_issue_report_doc`, `draft_customer_approval_doc`.
   - **RBAC rule:**
     - While the step is **open / not done**: the step's authorized uploader (or `SYSADMIN`) may delete.
     - Once the step is **completed / done**: ONLY `SYSADMIN` may delete (re-opening the step's `done` flag when a required document is removed).
   - Every deletion records an `AuditLog` event with filename, slot/document ID, and actor.
   - Multi-sample Quote protection: physical file on disk is NEVER unlinked while any sibling `SampleShipment`, `Quote`, or `Document` still references the same `stored_name`.
4. **Disk Storage Hardening & SHA-256 Deduplication:**
   - Physically unlink replaced/deleted files from `./backend/uploads` (fixing existing leaks in `DELETE /documents/{id}`, `sales_ops_workflow.py`, and `lab_ops_workflow.py`) whenever unreferenced.
   - **SHA-256 deduplication:** Re-uploading the byte-identical file (`sha256` match) to the same dossier or draft intake updates/re-parses the existing record in-place instead of writing 2nd–5th duplicate files and DB rows. Duplicate `sample_photos` with identical `sha256` are skipped cleanly.
   - **Automatic image compression:** Uploaded raster images (`jpg`, `jpeg`, `png`, `webp`) are resized via existing `pymupdf` (max longest edge `1920px`, JPEG quality `82`) ONLY when oversized or smaller than original; PDFs, DOCX, XLSX, CSV, TXT remain byte-for-byte untouched; non-raster/stub test bytes safely fall back without failing.

## Non-Goals
- No production deploy, push, or merge to `main` without explicit user approval.
- Do not touch real `nanolab_glp.db`, live uploads, or Draft PR `#25` (`feat/odoo-sso-user-mapping`).
- Do not add new Python dependencies (use already-installed `pymupdf`).
