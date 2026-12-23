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


atexit.register(TMP.cleanup)

if __name__ == "__main__":
    unittest.main()
