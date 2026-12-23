"""TDD suite for:
1. Upload storage hardening (PyMuPDF image compression, safe unlink, SHA-256 deduplication)
2. Top-level REPORTING ('Rapor aşamasında') status, 'Tamamlandı' label, SYSADMIN single/bulk status override
3. Document deletion across SalesOps (01-10), LabOps (12-15), and Step 02 Dossier Documents + Quote shared-file safety
"""
import atexit
from datetime import date
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_status_doc_del_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(TMP.name).as_posix()}/test_status_doc_del.db"
os.environ["UPLOAD_DIR"] = f"{Path(TMP.name).as_posix()}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
import app.models  # noqa: E402, F401
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.document import Document  # noqa: E402
from app.models.quote import Quote  # noqa: E402
from app.models.role_permission import ensure_default_role_permissions  # noqa: E402
from app.models.sample import SampleRecord, SampleShipment  # noqa: E402
from app.models.study import Study, StudyStatus  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import document_parser  # noqa: E402
from app.utils import file_security  # noqa: E402
from app.utils.security import create_access_token, get_password_hash  # noqa: E402


def _auth(user: User) -> dict[str, str]:
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": role_val})
    return {"Authorization": f"Bearer {token}"}


def _make_noisy_large_png(width: int = 2400, height: int = 1600) -> bytes:
    """Create a real high-res multi-color PNG that reliably shrinks when resized + JPEG compressed."""
    import pymupdf

    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
    # Paint varied bands/blocks so PNG is large (> 60KB) and JPEG @ 1920px shrinks dramatically
    for x in range(0, width, 40):
        for y in range(0, height, 40):
            r = (x * 7 + y * 3) % 256
            g = (x * 11 + y * 5) % 256
            b = (x * 13 + y * 17) % 256
            pix.set_rect(pymupdf.IRect(x, y, min(x + 40, width), min(y + 40, height)), (r, g, b))
    return pix.tobytes("png")


def _make_minimal_pdf(tag: str = "sample") -> bytes:
    return f"%PDF-1.4\n% {tag}\n1 0 obj <<>> endobj\ntrailer <<>>\n%%EOF\n".encode("utf-8")


class StatusDocDeleteStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        settings.UPLOAD_DIR = f"{Path(TMP.name).as_posix()}/uploads"
        Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
        cls.engine = create_engine(
            os.environ["DATABASE_URL"],
            connect_args={"check_same_thread": False},
        )

        @event.listens_for(cls.engine, "connect")
        def _fk_on(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        Base.metadata.create_all(bind=cls.engine)
        cls.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=cls.engine)

        def override_get_db():
            db = cls.SessionLocal()
            try:
                yield db
            finally:
                db.close()

        fastapi_app.dependency_overrides[get_db] = override_get_db
        cls.client = TestClient(fastapi_app)

        db = cls.SessionLocal()
        try:
            ensure_default_role_permissions(db)
            cls.sysadmin = User(
                username="sysadmin_t",
                full_name="Sistem Yöneticisi",
                email="sysadmin_t@nanolab.local",
                role="SYSADMIN",
                hashed_password=get_password_hash("Pass1234!"),
                is_active=True,
            )
            cls.sales = User(
                username="ilknur_t",
                full_name="İlknur Toklu",
                email="ilknur_t@nanolab.local",
                role="SALES",
                hashed_password=get_password_hash("Pass1234!"),
                is_active=True,
            )
            cls.sd = User(
                username="ezgi_t",
                full_name="Ezgi Nur AKIN",
                email="ezgi_t@nanolab.local",
                role="STUDY_DIRECTOR",
                hashed_password=get_password_hash("Pass1234!"),
                is_active=True,
            )
            cls.emine = User(
                username="emine_t",
                full_name="Emine Kılıç",
                email="emine_t@nanolab.local",
                role="GLP_LAB_MANAGER",
                hashed_password=get_password_hash("Pass1234!"),
                is_active=True,
            )
            cls.koray = User(
                username="koray_t",
                full_name="Koray Yılmaz",
                email="koray_t@nanolab.local",
                role="SAMPLE_RECEIVING",
                hashed_password=get_password_hash("Pass1234!"),
                is_active=True,
            )
            db.add_all([cls.sysadmin, cls.sales, cls.sd, cls.emine, cls.koray])
            db.commit()
            for u in (cls.sysadmin, cls.sales, cls.sd, cls.emine, cls.koray):
                db.refresh(u)
        finally:
            db.close()

    @classmethod
    def tearDownClass(cls):
        fastapi_app.dependency_overrides.clear()
        cls.engine.dispose()

    def test_01_image_compression_and_passthrough(self):
        # 1. Oversized multi-color PNG shrinks into <= 1920px JPEG
        big_png = _make_noisy_large_png(2400, 1600)
        out_bytes, out_name, out_ext = file_security.optimize_uploaded_image(big_png, "kargo_foto.png", "png")
        self.assertEqual(out_ext, "jpg")
        self.assertTrue(out_name.endswith(".jpg"))
        self.assertTrue(out_bytes.startswith(b"\xff\xd8\xff"))
        import pymupdf
        out_pix = pymupdf.Pixmap(out_bytes)
        self.assertLessEqual(max(out_pix.width, out_pix.height), 1920)

        # 2. PDF passes through byte-for-byte untouched
        pdf_raw = _make_minimal_pdf("untouched")
        p_bytes, p_name, p_ext = file_security.optimize_uploaded_image(pdf_raw, "teklif.pdf", "pdf")
        self.assertEqual(p_bytes, pdf_raw)
        self.assertEqual(p_name, "teklif.pdf")
        self.assertEqual(p_ext, "pdf")

        # 3. Synthetic stub PNG bytes safely fall back without crashing
        stub_png = b"\x89PNG\r\n\x1a\nfake-test-bytes"
        s_bytes, s_name, s_ext = file_security.optimize_uploaded_image(stub_png, "stub.png", "png")
        self.assertEqual(s_bytes, stub_png)
        self.assertEqual(s_ext, "png")

    def _complete_step01(self, sid: int, user: User) -> dict:
        ops = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=_auth(user)).json()
        rev = ops["revision"]
        r1 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/01/files/quote_pdf",
            headers=_auth(user),
            data={"revision": str(rev)},
            files={"file": ("Teklif.pdf", _make_minimal_pdf("quote-01"), "application/pdf")},
        )
        self.assertEqual(r1.status_code, 200, r1.text)
        rev = r1.json()["revision"]
        r2 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/01/files/customer_approval",
            headers=_auth(user),
            data={"revision": str(rev)},
            files={"file": ("Onay.pdf", _make_minimal_pdf("approval-01"), "application/pdf")},
        )
        self.assertEqual(r2.status_code, 200, r2.text)
        rev = r2.json()["revision"]
        r3 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/01",
            headers=_auth(user),
            json={"revision": rev, "glp_type": "GLP", "quote_no": "T26099001IT", "complete": True},
        )
        self.assertEqual(r3.status_code, 200, r3.text)
        return r3.json()

    def test_02_sha256_dedup_and_physical_unlink_on_delete(self):
        # Create sample & complete Step 01 so Step 02 document upload is unlocked
        r = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={"glp_type": "GLP", "sponsor_name": "Dedup Labs", "test_item_name": "Dedup Item"},
        )
        self.assertEqual(r.status_code, 201, r.text)
        sample = r.json()
        sid = sample["id"]
        study_code = sample["study_code"]
        self._complete_step01(sid, self.sales)

        pdf_bytes = _make_minimal_pdf("same-tiis-v1")
        fake_tiis = {
            "doc_category": "TIIS",
            "doc_category_label": "Test Maddesi Bilgi Formu (TIIS)",
            "extraction_method": "mock_tiis",
            "test_item_name": "Dedup Item",
            "lot_batch_no": "LOT-DD-01",
            "requested_tests": [],
        }

        # Upload exact same PDF 3 times -> must stay 1 DB row & 1 file on disk!
        with patch.object(document_parser, "parse_document", return_value=fake_tiis):
            for _ in range(3):
                up = self.client.post(
                    f"/api/v1/samples/{sid}/documents",
                    headers=_auth(self.sales),
                    files=[("files", ("TIIS_Same.pdf", pdf_bytes, "application/pdf"))],
                )
                self.assertEqual(up.status_code, 200, up.text)

        db = self.SessionLocal()
        try:
            docs = db.query(Document).filter(Document.dossier_key == study_code).all()
            self.assertEqual(len(docs), 1, f"Expected 1 deduped Document row, got {len(docs)}")
            doc_id = docs[0].id
            stored_file = Path(settings.UPLOAD_DIR) / docs[0].stored_filename
            self.assertTrue(stored_file.exists())
        finally:
            db.close()

        # Draft staging: upload exact same PDF twice with same draft_token -> 1 staged item!
        with patch.object(document_parser, "parse_document", return_value=fake_tiis):
            d1 = self.client.post(
                "/api/v1/samples/draft-documents",
                headers=_auth(self.sales),
                data={"run_ocr": "true"},
                files=[("files", ("TIIS_Draft.pdf", pdf_bytes, "application/pdf"))],
            )
            self.assertEqual(d1.status_code, 200, d1.text)
            tok = d1.json()["draft_token"]
            d2 = self.client.post(
                "/api/v1/samples/draft-documents",
                headers=_auth(self.sales),
                data={"run_ocr": "true", "draft_token": tok},
                files=[("files", ("TIIS_Draft.pdf", pdf_bytes, "application/pdf"))],
            )
            self.assertEqual(d2.status_code, 200, d2.text)
            self.assertEqual(len(d2.json()["documents"]), 1, "Same SHA-256 draft file must deduplicate in-place")
            self.client.delete(f"/api/v1/samples/draft-documents/{tok}", headers=_auth(self.sales))

        # DELETE /api/v1/documents/{doc_id} -> MUST delete DB row AND physically unlink file on disk!
        del_resp = self.client.delete(f"/api/v1/documents/{doc_id}", headers=_auth(self.sysadmin))
        self.assertEqual(del_resp.status_code, 200, del_resp.text)
        self.assertFalse(stored_file.exists(), "Physical upload file must be unlinked on DELETE /documents/{id}")

        # Cleanup
        self.client.delete(f"/api/v1/samples/{sid}", headers=_auth(self.sysadmin))

    def test_03_reporting_status_and_tamamlandi_label(self):
        db = self.SessionLocal()
        try:
            # 1. Digital study in StudyStatus.REPORTING -> top-level status REPORTING ('Rapor aşamasında')
            s_dig = SampleRecord(
                glp_type="GLP",
                study_code="GLP2026-RPT1",
                official_study_code="GLP2026-RPT1",
                sponsor_name="Rep Sponsor",
                test_item_name="Rep Item Digital",
                stored_status="ONGOING",
                planned_start=date(2026, 11, 1),
                planned_end=date(2026, 11, 15),
                workflow={},
            )
            st_dig = Study(
                study_code="GLP2026-RPT1",
                title="Digital Reporting Study",
                test_type="Irritation",
                template_code="ISO_10993_23_IC",
                sponsor_name="Rep Sponsor",
                test_item_name="Rep Item Digital",
                study_director_id=self.sd.id,
                status=StudyStatus.REPORTING,
            )
            # 2. Legacy Excel row with delivered draft (no final) -> top-level REPORTING
            s_leg_draft = SampleRecord(
                glp_type="GLP",
                study_code="GLP2026-RPT2",
                official_study_code="GLP2026-RPT2",
                sponsor_name="Rep Sponsor",
                test_item_name="Rep Item Legacy Draft",
                stored_status="ONGOING",
                planned_start=date(2026, 10, 1),
                planned_end=date(2026, 10, 20),
                draft_report_date=date(2026, 11, 5),
                workflow={"9": {"done": True, "done_at": "2026-11-05", "done_by": "Excel"}},
            )
            # 3. Completed sample -> status COMPLETED & label 'Tamamlandı' (NOT 'Biten')
            s_done = SampleRecord(
                glp_type="NON-GLP",
                study_code="NGLP-2026-DONE1",
                official_study_code="NGLP-2026-DONE1",
                sponsor_name="Rep Sponsor",
                test_item_name="Done NonGLP",
                stored_status="COMPLETED",
                workflow={},
            )
            db.add_all([s_dig, st_dig, s_leg_draft, s_done])
            db.commit()
            ids = [s_dig.id, s_leg_draft.id, s_done.id]
            st_id = st_dig.id
        finally:
            db.close()

        res = self.client.get("/api/v1/samples", headers=_auth(self.sysadmin))
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        by_code = {it["study_code"]: it for it in body["items"]}
        self.assertEqual(by_code["GLP2026-RPT1"]["status"], "REPORTING")
        self.assertEqual(by_code["GLP2026-RPT1"]["status_label"], "Rapor aşamasında")
        self.assertEqual(by_code["GLP2026-RPT2"]["status"], "REPORTING")
        self.assertEqual(by_code["GLP2026-RPT2"]["status_label"], "Rapor aşamasında")
        self.assertEqual(by_code["GLP2026-RPT2"]["ongoing_phase"], "CUSTOMER_REVIEW")
        self.assertEqual(by_code["NGLP-2026-DONE1"]["status"], "COMPLETED")
        self.assertEqual(by_code["NGLP-2026-DONE1"]["status_label"], "Tamamlandı")
        self.assertGreaterEqual(body["summary"]["reporting"], 2)

        # Cleanup
        db = self.SessionLocal()
        try:
            st = db.get(Study, st_id)
            if st:
                db.delete(st)
            db.commit()
        finally:
            db.close()
        for sid in ids:
            self.client.delete(f"/api/v1/samples/{sid}", headers=_auth(self.sysadmin))

    def test_04_sysadmin_single_and_bulk_status_override_with_audit_and_rbac(self):
        # Create 2 Non-GLP (EXPECTED) + 1 GLP legacy with past dates (would auto-derive ONGOING/REPORTING)
        db = self.SessionLocal()
        try:
            ng1 = SampleRecord(
                glp_type="NON-GLP",
                study_code="NGLP-2026-OVR1",
                official_study_code="NGLP-2026-OVR1",
                sponsor_name="NG Sponsor",
                test_item_name="NG 1",
                stored_status="EXPECTED",
                workflow={},
            )
            ng2 = SampleRecord(
                glp_type="NON-GLP",
                study_code="NGLP-2026-OVR2",
                official_study_code="NGLP-2026-OVR2",
                sponsor_name="NG Sponsor",
                test_item_name="NG 2",
                stored_status="PLANNED",
                workflow={},
            )
            glp_old = SampleRecord(
                glp_type="GLP",
                study_code="GLP2026-OVR1",
                official_study_code="GLP2026-OVR1",
                sponsor_name="GLP Sponsor",
                test_item_name="Old GLP",
                stored_status="ONGOING",
                planned_start=date(2026, 10, 1),
                planned_end=date(2026, 10, 10),
                workflow={},
            )
            db.add_all([ng1, ng2, glp_old])
            db.commit()
            ng1_id, ng2_id, glp_id = ng1.id, ng2.id, glp_old.id
        finally:
            db.close()

        # 1. Non-SYSADMIN roles (SALES, SD, GLP_LAB_MANAGER) MUST get 403 on both single & bulk override
        for actor in (self.sales, self.sd, self.emine):
            r_single = self.client.post(
                f"/api/v1/samples/{ng1_id}/manual-status",
                headers=_auth(actor),
                json={"status": "COMPLETED"},
            )
            self.assertEqual(r_single.status_code, 403)
            r_bulk = self.client.post(
                "/api/v1/samples/bulk-status",
                headers=_auth(actor),
                json={"sample_ids": [ng1_id, ng2_id], "status": "COMPLETED"},
            )
            self.assertEqual(r_bulk.status_code, 403)

        # 2. SYSADMIN bulk-marks Non-GLP records as COMPLETED ('Tamamlandı')
        r_bulk_ok = self.client.post(
            "/api/v1/samples/bulk-status",
            headers=_auth(self.sysadmin),
            json={"sample_ids": [ng1_id, ng2_id], "status": "COMPLETED", "reason": "Eski Non-GLP temizliği"},
        )
        self.assertEqual(r_bulk_ok.status_code, 200, r_bulk_ok.text)
        self.assertEqual(r_bulk_ok.json()["updated_count"], 2)
        for sid in (ng1_id, ng2_id):
            got = self.client.get(f"/api/v1/samples/{sid}", headers=_auth(self.sysadmin)).json()
            self.assertEqual(got["status"], "COMPLETED")
            self.assertEqual(got["status_label"], "Tamamlandı")
            self.assertEqual((got.get("manual_status_override") or {}).get("status"), "COMPLETED")

        # 3. SYSADMIN manually moves old GLP record with past planned_start/end -> PLANNED, then REPORTING, then COMPLETED
        for target_status, expected_label in (
            ("PLANNED", "Planlanan"),
            ("REPORTING", "Rapor aşamasında"),
            ("EXPECTED", "Beklenen"),
            ("COMPLETED", "Tamamlandı"),
        ):
            r_one = self.client.post(
                f"/api/v1/samples/{glp_id}/manual-status",
                headers=_auth(self.sysadmin),
                json={"status": target_status, "reason": f"Test -> {target_status}"},
            )
            self.assertEqual(r_one.status_code, 200, r_one.text)
            self.assertEqual(r_one.json()["status"], target_status)
            self.assertEqual(r_one.json()["status_label"], expected_label)
            # Re-fetch to prove old Excel dates do NOT revert manual override!
            re_got = self.client.get(f"/api/v1/samples/{glp_id}", headers=_auth(self.sysadmin)).json()
            self.assertEqual(re_got["status"], target_status)
            # Historical dates preserved intact!
            self.assertEqual(re_got["dates"]["start"], "2026-10-01")

        # 4. AuditLog entries recorded with old -> new status
        db = self.SessionLocal()
        try:
            logs = (
                db.query(AuditLog)
                .filter(AuditLog.action.in_(["MANUAL_STATUS_OVERRIDE", "BULK_STATUS_OVERRIDE"]))
                .all()
            )
            self.assertGreaterEqual(len(logs), 5)
        finally:
            db.close()

        # Cleanup
        for sid in (ng1_id, ng2_id, glp_id):
            self.client.delete(f"/api/v1/samples/{sid}", headers=_auth(self.sysadmin))

    def test_05_sales_ops_file_delete_rbac_replace_unlink_and_quote_sibling_protection(self):
        # 1. Create Quote Sample #1 and upload quote_pdf v1 then replace with quote_pdf v2 -> v1 physical file MUST be unlinked!
        r1 = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={
                "glp_type": "GLP",
                "quote_no": "T26088001IT",
                "sponsor_name": "Delete Test Sponsor",
                "test_item_name": "Item A",
                "quote_analyses": [{"analysis": "Sensitization Test", "method": "EN ISO 10993-10"}],
            },
        )
        self.assertEqual(r1.status_code, 201, r1.text)
        s1 = r1.json()
        s1_id = s1["id"]
        quote_id = s1["quote_id"]

        ops0 = self.client.get(f"/api/v1/samples/{s1_id}/sales-ops", headers=_auth(self.sales)).json()
        up_v1 = self.client.post(
            f"/api/v1/samples/{s1_id}/sales-ops/step/01/files/quote_pdf",
            headers=_auth(self.sales),
            data={"revision": str(ops0["revision"])},
            files={"file": ("Teklif_v1.pdf", _make_minimal_pdf("quote-v1"), "application/pdf")},
        )
        self.assertEqual(up_v1.status_code, 200, up_v1.text)
        db = self.SessionLocal()
        try:
            sh1 = db.get(SampleShipment, s1_id)
            v1_stored = sh1.data["rev01"]["files"]["quote_pdf"]["stored_name"]
        finally:
            db.close()
        v1_path = Path(settings.UPLOAD_DIR) / "sales_ops" / v1_stored
        self.assertTrue(v1_path.exists())

        # Active step 01 -> SALES can delete quote_pdf directly!
        del_active = self.client.delete(
            f"/api/v1/samples/{s1_id}/sales-ops/step/01/files/quote_pdf",
            headers=_auth(self.sales),
            params={"revision": up_v1.json()["revision"]},
        )
        self.assertEqual(del_active.status_code, 200, del_active.text)
        self.assertIsNone(del_active.json()["files"].get("quote_pdf"))
        self.assertFalse(v1_path.exists(), "Unreferenced deleted SalesOps file must be unlinked from disk")

        # Re-upload quote_pdf v2 + customer_approval and COMPLETE Step 01
        ops_done = self._complete_step01(s1_id, self.sales)
        db = self.SessionLocal()
        try:
            sh1 = db.get(SampleShipment, s1_id)
            shared_quote_stored = sh1.data["rev01"]["files"]["quote_pdf"]["stored_name"]
        finally:
            db.close()
        shared_path = Path(settings.UPLOAD_DIR) / "sales_ops" / shared_quote_stored
        self.assertTrue(shared_path.exists())

        # Add sibling Sample #2 under same Quote (inherits quote_pdf!)
        r2 = self.client.post(
            f"/api/v1/samples/quotes/{quote_id}/samples",
            headers=_auth(self.sales),
            json={"test_item_name": "Item B", "selected_analyses": [{"analysis": "Sensitization Test", "method": "EN ISO 10993-10"}]},
        )
        self.assertEqual(r2.status_code, 201, r2.text)
        s2_id = r2.json()["id"]

        # Completed Step 01 -> SALES MUST get 403 when trying to delete; ONLY SYSADMIN can delete!
        del_sales_403 = self.client.delete(
            f"/api/v1/samples/{s1_id}/sales-ops/step/01/files/quote_pdf",
            headers=_auth(self.sales),
            params={"revision": ops_done["revision"]},
        )
        self.assertEqual(del_sales_403.status_code, 403, del_sales_403.text)

        # SYSADMIN deletes quote_pdf on Sample #1 -> Step 01 re-opens (done=False),
        # AND physical file MUST SURVIVE on disk because sibling Sample #2 still uses it!
        del_admin = self.client.delete(
            f"/api/v1/samples/{s1_id}/sales-ops/step/01/files/quote_pdf",
            headers=_auth(self.sysadmin),
            params={"revision": ops_done["revision"]},
        )
        self.assertEqual(del_admin.status_code, 200, del_admin.text)
        step01_after = next(s for s in del_admin.json()["steps"] if s["key"] == "01")
        self.assertFalse(step01_after["done"], "Deleting required file on completed step must re-open step")
        self.assertTrue(shared_path.exists(), "Shared Quote file must NOT be unlinked while sibling Sample #2 still references it")
        # Sibling #2 can still download its quote_pdf cleanly!
        dl_s2 = self.client.get(f"/api/v1/samples/{s2_id}/sales-ops/files/quote_pdf", headers=_auth(self.sales))
        self.assertEqual(dl_s2.status_code, 200)

        # Cleanup
        self.client.delete(f"/api/v1/samples/{s1_id}", headers=_auth(self.sysadmin))
        self.client.delete(f"/api/v1/samples/{s2_id}", headers=_auth(self.sysadmin))

    def test_06_lab_ops_and_step02_document_delete_rbac_and_disk_cleanup(self):
        # 1. Create sample, complete Step 01, upload Step 02 TIIS doc
        r = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={"glp_type": "GLP", "sponsor_name": "LabDel Labs", "test_item_name": "LabDel Item"},
        )
        self.assertEqual(r.status_code, 201, r.text)
        sid = r.json()["id"]
        study_code = r.json()["study_code"]
        self._complete_step01(sid, self.sales)

        fake_tiis = {
            "doc_category": "TIIS",
            "doc_category_label": "Test Maddesi Bilgi Formu (TIIS)",
            "extraction_method": "mock_tiis",
            "test_item_name": "LabDel Item",
            "requested_tests": [],
        }
        with patch.object(document_parser, "parse_document", return_value=fake_tiis):
            up = self.client.post(
                f"/api/v1/samples/{sid}/documents",
                headers=_auth(self.sales),
                files=[("files", ("Wrong_TIIS.pdf", _make_minimal_pdf("wrong-tiis"), "application/pdf"))],
            )
        self.assertEqual(up.status_code, 200, up.text)
        doc_id = up.json()["documents"][0]["id"]
        db = self.SessionLocal()
        try:
            doc_row = db.get(Document, doc_id)
            tiis_path = Path(settings.UPLOAD_DIR) / doc_row.stored_filename
        finally:
            db.close()
        self.assertTrue(tiis_path.exists())

        # Unrelated role (Koray) cannot delete Step 02 doc -> 403
        self.assertEqual(
            self.client.delete(f"/api/v1/samples/{sid}/documents/{doc_id}", headers=_auth(self.koray)).status_code,
            403,
        )
        # Active Step 02 -> SALES can delete the wrong TIIS doc and disk file is unlinked!
        del_doc = self.client.delete(f"/api/v1/samples/{sid}/documents/{doc_id}", headers=_auth(self.sales))
        self.assertEqual(del_doc.status_code, 200, del_doc.text)
        self.assertFalse(tiis_path.exists())

        # 2. LabOps Step 12 ethics doc: replace unlinks old file; active delete by assigned SD succeeds; completed delete is SYSADMIN-only!
        db = self.SessionLocal()
        try:
            s_row = db.get(SampleRecord, sid)
            s_row.study_director_name = self.sd.full_name
            s_row.requested_analysis = "Sensitization Test · ISO 10993-10"
            s_row.sample_status = "Kabul edildi"
            s_row.test_item_code = "TIC-DEL-1"
            wf = dict(s_row.workflow or {})
            wf["lab_rev02"] = {"enforced": True, "revision": 0, "trm_acceptance": {"done": True, "test_item_code": "TIC-DEL-1"}}
            s_row.workflow = wf
            db.commit()
        finally:
            db.close()

        lab0 = self.client.get(f"/api/v1/samples/{sid}/lab-ops", headers=_auth(self.sd)).json()
        up_e1 = self.client.post(
            f"/api/v1/samples/{sid}/lab-ops/step/12/files/ethics_approval_doc",
            headers=_auth(self.sd),
            data={"revision": str(lab0["revision"])},
            files={"file": ("Etik_v1.pdf", _make_minimal_pdf("etik-v1"), "application/pdf")},
        )
        self.assertEqual(up_e1.status_code, 200, up_e1.text)
        e1_files = list((Path(settings.UPLOAD_DIR) / "lab_ops" / str(sid)).glob("ethics_approval_doc_*.pdf"))
        self.assertEqual(len(e1_files), 1)
        e1_path = e1_files[0]

        # Replace with Etik_v2 -> Etik_v1 MUST be unlinked from disk!
        up_e2 = self.client.post(
            f"/api/v1/samples/{sid}/lab-ops/step/12/files/ethics_approval_doc",
            headers=_auth(self.sd),
            data={"revision": str(up_e1.json()["revision"])},
            files={"file": ("Etik_v2.pdf", _make_minimal_pdf("etik-v2"), "application/pdf")},
        )
        self.assertEqual(up_e2.status_code, 200, up_e2.text)
        self.assertFalse(e1_path.exists(), "Replaced LabOps file must be unlinked from disk")

        # Active Step 12 -> SD deletes ethics_approval_doc -> file unlinked!
        del_sd = self.client.delete(
            f"/api/v1/samples/{sid}/lab-ops/step/12/files/ethics_approval_doc",
            headers=_auth(self.sd),
            params={"revision": up_e2.json()["revision"]},
        )
        self.assertEqual(del_sd.status_code, 200, del_sd.text)
        s12_after = next(st for st in del_sd.json()["steps"] if st["key"] == "12")
        self.assertIsNone(s12_after["data"].get("file"))
        self.assertEqual(len(list((Path(settings.UPLOAD_DIR) / "lab_ops" / str(sid)).glob("ethics_approval_doc_*.pdf"))), 0)

        # Re-upload & complete Step 12 -> SD gets 403 on delete; SYSADMIN deletes & re-opens Step 12!
        up_e3 = self.client.post(
            f"/api/v1/samples/{sid}/lab-ops/step/12/files/ethics_approval_doc",
            headers=_auth(self.sd),
            data={"revision": str(del_sd.json()["revision"])},
            files={"file": ("Etik_v3.pdf", _make_minimal_pdf("etik-v3"), "application/pdf")},
        )
        self.assertEqual(up_e3.status_code, 200, up_e3.text)
        done_12 = self.client.post(
            f"/api/v1/samples/{sid}/lab-ops/step/12",
            headers=_auth(self.sd),
            json={"revision": up_e3.json()["revision"], "study_title": "Sensitization GLP Study Title", "complete": True},
        )
        self.assertEqual(done_12.status_code, 200, done_12.text)
        self.assertEqual(
            self.client.delete(
                f"/api/v1/samples/{sid}/lab-ops/step/12/files/ethics_approval_doc",
                headers=_auth(self.sd),
                params={"revision": done_12.json()["revision"]},
            ).status_code,
            403,
        )
        del_sys = self.client.delete(
            f"/api/v1/samples/{sid}/lab-ops/step/12/files/ethics_approval_doc",
            headers=_auth(self.sysadmin),
            params={"revision": done_12.json()["revision"]},
        )
        self.assertEqual(del_sys.status_code, 200, del_sys.text)
        s12_reopen = next(st for st in del_sys.json()["steps"] if st["key"] == "12")
        self.assertFalse(s12_reopen["done"])
        self.assertIsNone(s12_reopen["data"].get("file"))

        # Cleanup
        self.client.delete(f"/api/v1/samples/{sid}", headers=_auth(self.sysadmin))

    def test_07_review_regressions_fk_guards_dedup_error_split_brain_and_xlsx(self):
        from app.models.raw_data_verification import RawScanBatch, RawSharedSourceLink
        from app.models.study import Study, StudyStatus
        from app.services.document_parser import DocumentParsingError
        from app.services.sample_tracking_xlsx import build_study_status_workbook
        from openpyxl import load_workbook
        import io

        # 1. C3: SHA-256 dedup preserves prior valid PARSED doc on transient OCR failure & POST /documents/upload compresses + dedups
        r = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={"glp_type": "GLP", "sponsor_name": "ReviewReg Sponsor", "test_item_name": "Reg Item"},
        )
        self.assertEqual(r.status_code, 201, r.text)
        sid = r.json()["id"]
        study_code = r.json()["study_code"]
        self._complete_step01(sid, self.sales)

        good_pdf = _make_minimal_pdf("reg-dedup-tiis")
        fake_ok = {
            "doc_category": "TIIS",
            "doc_category_label": "Test Maddesi Bilgi Formu (TIIS)",
            "extraction_method": "mock_tiis",
            "test_item_name": "Reg Item",
            "requested_tests": [],
        }
        with patch.object(document_parser, "parse_document", return_value=fake_ok):
            up1 = self.client.post(
                f"/api/v1/samples/{sid}/documents",
                headers=_auth(self.sales),
                files=[("files", ("TIIS_Reg.pdf", good_pdf, "application/pdf"))],
            )
        self.assertEqual(up1.status_code, 200, up1.text)
        doc_id = up1.json()["documents"][0]["id"]

        # Re-upload identical bytes while OCR raises transient DocumentParsingError -> prior PARSED state MUST stay intact!
        with patch.object(document_parser, "parse_document", side_effect=DocumentParsingError("Rate limit 429", status_code=429)):
            self.client.post(
                f"/api/v1/samples/{sid}/documents",
                headers=_auth(self.sales),
                files=[("files", ("TIIS_Reg.pdf", good_pdf, "application/pdf"))],
            )
        db = self.SessionLocal()
        try:
            d_row = db.get(Document, doc_id)
            self.assertEqual(d_row.status, "PARSED", "Transient OCR error on dedup re-upload must NOT downgrade valid PARSED doc")
            self.assertEqual((d_row.extracted_data or {}).get("doc_category"), "TIIS")
        finally:
            db.close()

        # 2. C2: RawSharedSourceLink / RawScanBatch reference blocks DELETE /documents/{id} and DELETE /samples/{id}/documents/{doc_id} with 409!
        db = self.SessionLocal()
        try:
            st_row = Study(
                study_code=study_code,
                title="Reg Study",
                template_code="ISO_10993_10_SENS",
                sponsor_name="ReviewReg Sponsor",
                test_item_name="Reg Item",
                status=StudyStatus.IN_PROGRESS,
                study_director_id=self.sd.id,
            )
            db.add(st_row)
            db.flush()
            link = RawSharedSourceLink(
                study_id=st_row.id,
                form_code="FM.083",
                source_scope="SHARED",
                source_reference="REF-1",
                source_document_id=doc_id,
                linked_by_id=self.sysadmin.id,
                linked_by_name=self.sysadmin.full_name,
            )
            db.add(link)
            db.commit()
            st_id = st_row.id
            link_id = link.id
        finally:
            db.close()

        self.assertEqual(
            self.client.delete(f"/api/v1/documents/{doc_id}", headers=_auth(self.sysadmin)).status_code,
            409,
        )
        self.assertEqual(
            self.client.delete(f"/api/v1/samples/{sid}/documents/{doc_id}", headers=_auth(self.sysadmin)).status_code,
            409,
        )

        # Clean link, complete Step 02, then test C4 (re-opening Step 02 when last doc deleted) & I11 (cancelled guard)
        import copy as _copy
        from sqlalchemy.orm.attributes import flag_modified as _flag_modified

        db = self.SessionLocal()
        try:
            db.query(RawSharedSourceLink).filter(RawSharedSourceLink.id == link_id).delete()
            sh = db.get(SampleShipment, sid)
            sd_copy = _copy.deepcopy(sh.data or {})
            sd_copy.setdefault("rev01", {}).setdefault("steps", {}).setdefault("02", {})["done"] = True
            sh.data = sd_copy
            _flag_modified(sh, "data")
            db.commit()
        finally:
            db.close()

        ops_before_s02 = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=_auth(self.sysadmin)).json()
        self.assertTrue(next(st for st in ops_before_s02["steps"] if st["key"] == "02")["done"])

        del_s02_last = self.client.delete(f"/api/v1/samples/{sid}/documents/{doc_id}", headers=_auth(self.sysadmin))
        self.assertEqual(del_s02_last.status_code, 200, del_s02_last.text)
        ops_after_s02 = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=_auth(self.sysadmin)).json()
        s02_state = next(st for st in ops_after_s02["steps"] if st["key"] == "02")
        self.assertFalse(s02_state["done"], "Deleting last Step 02 doc on completed Step 02 must re-open Step 02")

        # 3. C4: Step 10 invoice delete resets payment_completed + sample.payment_status; Step 13 optional issue doc on NO_ISSUE keeps delivery_done=True; Step 15 delete blocked when Step 16 sent!
        db = self.SessionLocal()
        try:
            sh = db.get(SampleShipment, sid)
            sd_copy = _copy.deepcopy(sh.data or {})
            rev = sd_copy.setdefault("rev01", {})
            rev.setdefault("files", {})["invoice_file"] = {"filename": "Fatura.pdf", "stored_name": "fake_inv.pdf"}
            rev.setdefault("steps", {}).setdefault("10", {}).update({"done": True, "payment_completed": True, "payment_status": "Ödeme Yapıldı"})
            sh.data = sd_copy
            _flag_modified(sh, "data")
            s_row = db.get(SampleRecord, sid)
            s_row.payment_status = "Ödeme Yapıldı"
            s_row.study_director_name = self.sd.full_name
            s_row.requested_analysis = "Sensitization Test · ISO 10993-10"
            s_row.workflow = {
                "2": {"done": True},
                "3": {"done": True, "status": "RECEIVED"},
                "_customer_approval": {"approved": True},
                "lab_rev02": {
                    "enforced": True,
                    "revision": 3,
                    "trm_acceptance": {"done": True},
                    "animal": {
                        "order_done": True,
                        "order_date": "2026-12-01",
                        "delivery_done": True,
                        "issue_status": "NO_ISSUE",
                        "files": {
                            "animal_delivery_doc": {"filename": "teslim.pdf", "stored_name": "a1.pdf"},
                            "animal_suitability_doc": {"filename": "uygunluk.pdf", "stored_name": "a2.pdf"},
                            "animal_disinfection_doc": {"filename": "dez.pdf", "stored_name": "a3.pdf"},
                            "animal_issue_report_doc": {"filename": "opsiyonel.pdf", "stored_name": "a4.pdf"},
                        },
                    },
                    "draft_report": {
                        "sent": True,
                        "customer_approved": True,
                        "file": {"filename": "onay.pdf", "stored_name": "d1.pdf"},
                    },
                    "final_report": {"sent": True},
                },
            }
            db.commit()
            rev_s10 = sh.revision
        finally:
            db.close()

        del_inv = self.client.delete(
            f"/api/v1/samples/{sid}/sales-ops/step/10/files/invoice_file",
            headers=_auth(self.sysadmin),
            params={"revision": rev_s10},
        )
        self.assertEqual(del_inv.status_code, 200, del_inv.text)
        s10_after = next(st for st in del_inv.json()["steps"] if st["key"] == "10")
        self.assertFalse(s10_after["done"])
        self.assertFalse(s10_after["data"].get("payment_completed"))

        # Optional Step 13 issue doc on NO_ISSUE -> keeps delivery_done=True!
        del_opt13 = self.client.delete(
            f"/api/v1/samples/{sid}/lab-ops/step/13/files/animal_issue_report_doc",
            headers=_auth(self.sysadmin),
            params={"revision": 3},
        )
        self.assertEqual(del_opt13.status_code, 200, del_opt13.text)
        s13_after_opt = next(st for st in del_opt13.json()["steps"] if st["key"] == "13")
        self.assertTrue(s13_after_opt["done"], "Deleting optional animal_issue_report_doc on NO_ISSUE must keep Step 13 done")

        # Required Step 13 delivery doc -> re-opens Step 13 AND resets workflow['3']['done']=False!
        del_req13 = self.client.delete(
            f"/api/v1/samples/{sid}/lab-ops/step/13/files/animal_delivery_doc",
            headers=_auth(self.sysadmin),
            params={"revision": del_opt13.json()["revision"]},
        )
        self.assertEqual(del_req13.status_code, 200, del_req13.text)
        s13_after_req = next(st for st in del_req13.json()["steps"] if st["key"] == "13")
        self.assertFalse(s13_after_req["done"])

        # Step 15 delete when Step 16 final_report.sent=True -> 409!
        del_15_blocked = self.client.delete(
            f"/api/v1/samples/{sid}/lab-ops/step/15/files/draft_customer_approval_doc",
            headers=_auth(self.sysadmin),
            params={"revision": del_req13.json()["revision"]},
        )
        self.assertEqual(del_15_blocked.status_code, 409, del_15_blocked.text)

        # 4. I5: Excel export maps REPORTING -> "Rapor aşamasında" and COMPLETED -> "Tamamlandı"
        xlsx_bytes = build_study_status_workbook(
            [
                {"glp_type": "GLP", "display_study_code": "GLP2026-R", "status": "REPORTING", "dates": {}, "contacts": []},
                {"glp_type": "GLP", "display_study_code": "GLP2026-C", "status": "COMPLETED", "dates": {}, "contacts": []},
            ]
        )
        wb = load_workbook(io.BytesIO(xlsx_bytes))
        ws = wb.worksheets[0]
        all_vals = [cell.value for row in ws.iter_rows(min_row=8, max_row=12) for cell in row if cell.value]
        self.assertIn("Rapor aşamasında", all_vals)
        self.assertIn("Tamamlandı", all_vals)
        self.assertNotIn("Biten", all_vals)

        # Cleanup
        self.client.delete(f"/api/v1/samples/{sid}", headers=_auth(self.sysadmin))

    def test_08_sysadmin_bulk_and_single_sample_receipt_status_override(self):
        r1 = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={"glp_type": "NON-GLP", "sponsor_name": "BulkReceipt Sponsor", "test_item_name": "Soap 1"},
        )
        r2 = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={"glp_type": "NON-GLP", "sponsor_name": "BulkReceipt Sponsor", "test_item_name": "Soap 2"},
        )
        self.assertEqual(r1.status_code, 201, r1.text)
        self.assertEqual(r2.status_code, 201, r2.text)
        s1_id, s2_id = r1.json()["id"], r2.json()["id"]

        # Non-SYSADMIN MUST get 403 on both bulk and single sample_status override
        self.assertEqual(
            self.client.post(
                "/api/v1/samples/bulk-sample-status",
                headers=_auth(self.sales),
                json={"sample_ids": [s1_id, s2_id], "sample_status": "Kabul edildi"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{s1_id}/manual-sample-status",
                headers=_auth(self.koray),
                json={"sample_status": "Kabul edildi"},
            ).status_code,
            403,
        )

        # SYSADMIN bulk-sets both Non-GLP records to "Kabul edildi" (while keeping manual status COMPLETED intact!)
        self.client.post(
            "/api/v1/samples/bulk-status",
            headers=_auth(self.sysadmin),
            json={"sample_ids": [s1_id, s2_id], "status": "COMPLETED"},
        )
        res_bulk = self.client.post(
            "/api/v1/samples/bulk-sample-status",
            headers=_auth(self.sysadmin),
            json={"sample_ids": [s1_id, s2_id], "sample_status": "Kabul edildi", "reason": "Non-GLP toplu temizlik"},
        )
        self.assertEqual(res_bulk.status_code, 200, res_bulk.text)
        self.assertEqual(res_bulk.json()["updated_count"], 2)
        self.assertEqual(res_bulk.json()["target_sample_status"], "Kabul edildi")

        g1 = self.client.get(f"/api/v1/samples/{s1_id}", headers=_auth(self.sysadmin)).json()
        self.assertEqual(g1["status"], "COMPLETED")
        self.assertEqual(g1["sample_status"], "Kabul edildi")

        # SYSADMIN single override back to "Edirne'de teslim alındı"
        res_single = self.client.post(
            f"/api/v1/samples/{s2_id}/manual-sample-status",
            headers=_auth(self.sysadmin),
            json={"sample_status": "Edirne'de teslim alındı"},
        )
        self.assertEqual(res_single.status_code, 200, res_single.text)
        self.assertEqual(res_single.json()["sample_status"], "Edirne'de teslim alındı")

        # Invalid sample_status -> 422
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{s2_id}/manual-sample-status",
                headers=_auth(self.sysadmin),
                json={"sample_status": "Gecersiz Durum"},
            ).status_code,
            422,
        )

        # Verify AuditLog recorded BULK_SAMPLE_STATUS_OVERRIDE & MANUAL_SAMPLE_STATUS_OVERRIDE
        db = self.SessionLocal()
        try:
            actions = {
                row.action
                for row in db.query(AuditLog).filter(AuditLog.entity_id.in_([s1_id, s2_id])).all()
            }
            self.assertIn("BULK_SAMPLE_STATUS_OVERRIDE", actions)
            self.assertIn("MANUAL_SAMPLE_STATUS_OVERRIDE", actions)
        finally:
            db.close()

        # Cleanup
        self.client.delete(f"/api/v1/samples/{s1_id}", headers=_auth(self.sysadmin))
        self.client.delete(f"/api/v1/samples/{s2_id}", headers=_auth(self.sysadmin))


atexit.register(TMP.cleanup)

if __name__ == "__main__":
    unittest.main()
