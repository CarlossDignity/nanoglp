import atexit
import io
import os
import sys
import tempfile
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_tlp_req_")
DB_PATH = Path(TMP.name) / "tlp_test.db"
UPLOAD_PATH = Path(TMP.name) / "uploads"
UPLOAD_PATH.mkdir(parents=True, exist_ok=True)

os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
os.environ["UPLOAD_DIR"] = str(UPLOAD_PATH)
os.environ["SEED_DEMO_SAMPLES"] = "False"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.database import SessionLocal, engine  # noqa: E402
from app.main import _initialize_database, app  # noqa: E402
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.document import Document  # noqa: E402
from app.models.sample import SampleRecord  # noqa: E402
from app.models.study import Study  # noqa: E402
from app.models.user import User  # noqa: E402
from app.seed import DEFAULT_PASSWORD, reset_schema, seed_personnel  # noqa: E402
from app.services.protocol_registry import build_draft_report_for_study  # noqa: E402
from app.services.sample_service import seed_sample_tracking_users  # noqa: E402
from app.utils.security import get_password_hash  # noqa: E402

atexit.register(engine.dispose)

VALID_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
    b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
    b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >> endobj\n"
    b"xref\n0 4\n0000000000 65535 f \n"
    b"trailer << /Size 4 /Root 1 0 R >>\nstartxref\n180\n%%EOF\n"
)


def _docx_xml(blob: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return "\n".join(
            zf.read(n).decode("utf-8", "ignore")
            for n in zf.namelist()
            if n.startswith("word/") and n.endswith(".xml")
        )


class TlpRequestCodeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch(
                "app.utils.facility_time.facility_now",
                return_value=datetime(2026, 12, 14, 10, 0),
            )
        )
        reset_schema()
        _initialize_database()
        self.db = SessionLocal()
        self.addCleanup(self.db.close)

        seed_personnel(self.db)
        seed_sample_tracking_users(self.db)

        pw_hash = get_password_hash(DEFAULT_PASSWORD)
        sales = self.db.query(User).filter_by(username="ilknur.toklu").first()
        sales.hashed_password = pw_hash
        sales.email = "ilknur.toklu@nanolab-glp.com"

        umut = User(
            username="umut",
            full_name="Umut (TBY)",
            role="PLANNING_COORDINATOR",
            email="umut@nanolab-glp.com",
            hashed_password=pw_hash,
            is_active=True,
        )
        anoop = User(
            username="shivadasan.anoop",
            full_name="Dr. Anoop Shivadasan",
            role="PLAN_PREPARER",
            email="anoop@nanolab-glp.com",
            hashed_password=pw_hash,
            is_active=True,
        )
        self.db.add_all([umut, anoop])
        self.db.flush()
        from app.models.user import UserRoleMembership
        self.db.add(UserRoleMembership(user_id=umut.id, role_code="GLPTOTLP"))
        self.db.commit()

        self.client = TestClient(app)
        self.addCleanup(self.client.close)

        self.headers = {}
        for uname in ("ilknur.toklu", "umut", "shivadasan.anoop", "ezgi", "admin"):
            r = self.client.post("/api/v1/auth/login", json={"username": uname, "password": DEFAULT_PASSWORD})
            self.assertEqual(r.status_code, 200, r.text)
            self.headers[uname] = {"Authorization": f"Bearer {r.json()['access_token']}"}

    def test_01_new_glp_and_non_glp_requests_share_tlp_year_sequence(self):
        # Existing legacy GLP record must not push TLP sequence
        legacy = SampleRecord(
            study_code="GLP2026-095",
            glp_type="GLP",
            stored_status="EXPECTED",
            needs_official_code=True,
            workflow={},
            contacts=[],
        )
        self.db.add(legacy)
        self.db.commit()

        r1 = self.client.post(
            "/api/v1/samples",
            headers=self.headers["ilknur.toklu"],
            json={"glp_type": "GLP", "test_item_name": "Ürün A"},
        )
        self.assertEqual(r1.status_code, 201, r1.text)
        b1 = r1.json()
        self.assertEqual(b1["request_code"], "TLP2026-001")
        self.assertIsNone(b1["official_study_code"])
        self.assertTrue(b1["study_code_pending"])

        r2 = self.client.post(
            "/api/v1/samples",
            headers=self.headers["ilknur.toklu"],
            json={"glp_type": "NON-GLP", "test_item_name": "Ürün B"},
        )
        self.assertEqual(r2.status_code, 201, r2.text)
        b2 = r2.json()
        self.assertEqual(b2["request_code"], "TLP2026-002")
        self.assertEqual(b2["glp_type"], "NON-GLP")
        self.assertIsNone(b2["official_study_code"])
        self.assertTrue(b2["study_code_pending"])

    def test_02_tby_edits_existing_open_and_planned_request_codes_preserving_docs_and_official_codes(self):
        # 1) Open legacy sample with attached TIIS customer document
        open_sample = SampleRecord(
            study_code="GLP2026-095",
            glp_type="GLP",
            requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
            template_code="ISO_10993_23_IC",
            test_item_name="Örnek 95",
            sponsor_name="Sponsor 95",
            stored_status="EXPECTED",
            needs_official_code=True,
            workflow={},
            contacts=[],
        )
        # 2) Existing planned/ongoing legacy sample
        planned_sample = SampleRecord(
            study_code="GLP2026-094",
            glp_type="GLP",
            requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
            template_code="ISO_10993_23_IC",
            test_item_name="Örnek 94",
            sponsor_name="Sponsor 94",
            stored_status="ONGOING",
            planned_start=date(2026, 12, 2),
            planned_end=date(2026, 12, 10),
            study_director_name="Ezgi Nur AKIN",
            workflow={},
            contacts=[],
        )
        self.db.add_all([open_sample, planned_sample])
        self.db.flush()

        # Child test under open_sample
        child_sample = SampleRecord(
            study_code="GLP2026-095__T2",
            parent_sample_id=open_sample.id,
            requested_test_key="iso_10993_5_cyto",
            confirmed_test={"display_label": "Cytotoxicity", "template_code": "ISO_10993_5_CYTO"},
            glp_type="GLP",
            stored_status="EXPECTED",
            needs_official_code=True,
            workflow={},
            contacts=[],
        )
        (UPLOAD_PATH / "tiis_95.pdf").write_bytes(VALID_PDF)
        doc95 = Document(
            dossier_key="GLP2026-095",
            dossier_label="GLP2026-095",
            original_filename="TIIS_95.pdf",
            stored_filename="tiis_95.pdf",
            content_type="application/pdf",
            size_bytes=len(VALID_PDF),
            sha256="a" * 64,
            doc_category="TIIS_FORM",
            doc_category_label="Numune Bilgi Formu (TIIS)",
            status="PARSED",
        )
        self.db.add_all([child_sample, doc95])
        self.db.commit()

        # Non-TBY / non-SYSADMIN roles cannot edit request code -> 403
        for uname in ("ilknur.toklu", "shivadasan.anoop", "ezgi"):
            r = self.client.put(
                f"/api/v1/samples/{open_sample.id}/request-code",
                headers=self.headers[uname],
                json={"request_code": "TLP2026-095"},
            )
            self.assertEqual(r.status_code, 403, f"Expected 403 for {uname}: {r.text}")

        # Child record cannot edit request code directly -> 409
        r_child = self.client.put(
            f"/api/v1/samples/{child_sample.id}/request-code",
            headers=self.headers["umut"],
            json={"request_code": "TLP2026-095"},
        )
        self.assertEqual(r_child.status_code, 409, r_child.text)

        # Umut (TBY) renames open GLP2026-095 -> TLP2026-095
        r_open = self.client.put(
            f"/api/v1/samples/{open_sample.id}/request-code",
            headers=self.headers["umut"],
            json={"request_code": "tlp2026-095"},
        )
        self.assertEqual(r_open.status_code, 200, r_open.text)
        b_open = r_open.json()
        self.assertEqual(b_open["request_code"], "TLP2026-095")
        self.assertIsNone(b_open["official_study_code"])
        self.assertTrue(b_open["study_code_pending"])
        self.assertTrue(b_open["sample_permissions"]["can_edit_request_code"])

        # Child inherits parent request_code automatically; existing dossier document preview stays intact
        child_get = self.client.get(f"/api/v1/samples/{child_sample.id}", headers=self.headers["umut"])
        self.assertEqual(child_get.status_code, 200)
        self.assertEqual(child_get.json()["request_code"], "TLP2026-095")
        doc_resp = self.client.get(
            f"/api/v1/samples/{open_sample.id}/shipment/customer-documents/{doc95.id}",
            headers=self.headers["umut"],
        )
        self.assertEqual(doc_resp.status_code, 200)
        self.assertEqual(doc_resp.content, VALID_PDF)

        # Umut (TBY) ALSO renames already-planned/ongoing GLP2026-094 -> TLP2026-094 without losing official study code GLP2026-094
        r_planned = self.client.put(
            f"/api/v1/samples/{planned_sample.id}/request-code",
            headers=self.headers["umut"],
            json={"request_code": "TLP2026-094"},
        )
        self.assertEqual(r_planned.status_code, 200, r_planned.text)
        b_planned = r_planned.json()
        self.assertEqual(b_planned["request_code"], "TLP2026-094")
        self.assertEqual(b_planned["official_study_code"], "GLP2026-094")
        self.assertEqual(b_planned["display_study_code"], "GLP2026-094")
        self.assertFalse(b_planned["study_code_pending"])

        # Duplicate request code rejected -> 409
        r_dup = self.client.put(
            f"/api/v1/samples/{planned_sample.id}/request-code",
            headers=self.headers["umut"],
            json={"request_code": "TLP2026-095"},
        )
        self.assertEqual(r_dup.status_code, 409, r_dup.text)

        # Next newly created sample advances past TLP2026-095 -> TLP2026-096 (zero collision)
        r_new = self.client.post(
            "/api/v1/samples",
            headers=self.headers["ilknur.toklu"],
            json={
                "glp_type": "GLP",
                "requested_analysis": "İntrakütanöz Reaktivite Testi — ISO 10993-23",
                "test_item_name": "Yeni Ürün 96",
                "sponsor_name": "Sponsor 96",
            },
        )
        self.assertEqual(r_new.status_code, 201, r_new.text)
        b_new = r_new.json()
        self.assertEqual(b_new["request_code"], "TLP2026-096")

        # Umut assigns separate official study code GLP2026-095 to the new TLP2026-096 sample (even reusing old retired request string)
        r_assign = self.client.put(
            f"/api/v1/samples/{b_new['id']}/study-code",
            headers=self.headers["umut"],
            json={"study_code": "GLP2026-095"},
        )
        self.assertEqual(r_assign.status_code, 200, r_assign.text)
        self.assertEqual(r_assign.json()["request_code"], "TLP2026-096")
        self.assertEqual(r_assign.json()["official_study_code"], "GLP2026-095")

        # Plan TLP2026-096 (official study code GLP2026-095) and verify Study Plan + Draft Report DOCX contain GLP2026-095, NOT TLP2026-096
        ezgi = self.db.query(User).filter_by(username="ezgi").first()
        r_plan = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self.headers["shivadasan.anoop"],
            json={
                "sample_id": b_new["id"],
                "acclimatization_start_date": "2026-12-21",
                "study_director_id": ezgi.id,
            },
        )
        self.assertEqual(r_plan.status_code, 200, r_plan.text)
        study_id = r_plan.json()["study_id"]

        plan_docx = self.client.get(
            f"/api/v1/samples/{b_new['id']}/study-plan-docx",
            headers=self.headers["shivadasan.anoop"],
        )
        self.assertEqual(plan_docx.status_code, 200, plan_docx.text)
        self.assertIn("GLP2026-095", plan_docx.headers.get("content-disposition", ""))
        plan_xml = _docx_xml(plan_docx.content)
        self.assertIn("GLP2026-095", plan_xml)
        self.assertNotIn("TLP2026-096", plan_xml)

        self.db.expire_all()
        study_obj = self.db.get(Study, study_id)
        draft_xml = _docx_xml(build_draft_report_for_study(self.db, study_obj))
        self.assertIn("GLP2026-095", draft_xml)
        self.assertNotIn("TLP2026-096", draft_xml)

        # AuditLog recorded UPDATE_REQUEST_CODE
        audits = self.db.query(AuditLog).filter_by(entity_name="SampleRecord", action="UPDATE_REQUEST_CODE").all()
        self.assertGreaterEqual(len(audits), 2)

    def test_03_sysadmin_can_edit_request_code_and_assign_official_study_code(self):
        open_sample = SampleRecord(
            study_code="GLP2026-098",
            glp_type="GLP",
            requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
            template_code="ISO_10993_23_IC",
            test_item_name="Admin Test Numune",
            sponsor_name="Sponsor Admin",
            stored_status="EXPECTED",
            needs_official_code=True,
            workflow={},
            contacts=[],
        )
        planned_sample = SampleRecord(
            study_code="GLP2026-097",
            glp_type="GLP",
            requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
            template_code="ISO_10993_23_IC",
            test_item_name="Admin Planlı Numune",
            sponsor_name="Sponsor Admin",
            stored_status="ONGOING",
            planned_start=date(2026, 12, 2),
            planned_end=date(2026, 12, 10),
            study_director_name="Ezgi Nur AKIN",
            workflow={},
            contacts=[],
        )
        self.db.add_all([open_sample, planned_sample])
        self.db.commit()

        admin_open = self.client.get(f"/api/v1/samples/{open_sample.id}", headers=self.headers["admin"])
        self.assertEqual(admin_open.status_code, 200, admin_open.text)
        self.assertTrue(admin_open.json()["sample_permissions"]["can_edit_request_code"])
        self.assertTrue(admin_open.json()["sample_permissions"]["can_assign_study_code"])

        r_req_open = self.client.put(
            f"/api/v1/samples/{open_sample.id}/request-code",
            headers=self.headers["admin"],
            json={"request_code": "TLP2026-098"},
        )
        self.assertEqual(r_req_open.status_code, 200, r_req_open.text)
        self.assertEqual(r_req_open.json()["request_code"], "TLP2026-098")

        r_assign = self.client.put(
            f"/api/v1/samples/{open_sample.id}/study-code",
            headers=self.headers["admin"],
            json={"study_code": "GLP2026-ADM-01"},
        )
        self.assertEqual(r_assign.status_code, 200, r_assign.text)
        self.assertEqual(r_assign.json()["request_code"], "TLP2026-098")
        self.assertEqual(r_assign.json()["official_study_code"], "GLP2026-ADM-01")

        r_req_planned = self.client.put(
            f"/api/v1/samples/{planned_sample.id}/request-code",
            headers=self.headers["admin"],
            json={"request_code": "TLP2026-097"},
        )
        self.assertEqual(r_req_planned.status_code, 200, r_req_planned.text)
        self.assertEqual(r_req_planned.json()["request_code"], "TLP2026-097")
        self.assertEqual(r_req_planned.json()["official_study_code"], "GLP2026-097")

        admin_user = self.db.query(User).filter_by(username="admin").first()
        req_audit = (
            self.db.query(AuditLog)
            .filter_by(entity_name="SampleRecord", entity_id=open_sample.id, action="UPDATE_REQUEST_CODE")
            .first()
        )
        code_audit = (
            self.db.query(AuditLog)
            .filter_by(entity_name="SampleRecord", entity_id=open_sample.id, action="ASSIGN_STUDY_CODE")
            .first()
        )
        self.assertIsNotNone(req_audit)
        self.assertIsNotNone(code_audit)
        self.assertEqual(req_audit.user_id, admin_user.id)
        self.assertEqual(code_audit.user_id, admin_user.id)


if __name__ == "__main__":
    unittest.main(verbosity=2)
