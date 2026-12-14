import atexit
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_draft_intake_")
DB_PATH = Path(TMP.name) / "draft_intake_test.db"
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
from app.models.user import User  # noqa: E402
from app.seed import DEFAULT_PASSWORD, reset_schema, seed_personnel  # noqa: E402
from app.services.document_parser import DocumentParsingError  # noqa: E402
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

VALID_PDF_2 = VALID_PDF + b"\n% CoA copy\n"


def _fake_parse_document(content: bytes, filename: str):
    if "broken" in filename.lower():
        raise DocumentParsingError("Mock OCR error: scan unreadable")
    if "coa" in filename.lower():
        return {
            "doc_category": "COA",
            "doc_category_label": "Analiz Sertifikası (CoA)",
            "extraction_method": "mock_vision",
            "ai_model": "mock-gpt",
            "lot_batch_no": "LOT-COA-77",
            "expiry_date": "31.12.2028",
            "manufacture_date": "01.06.2026",
            "storage_conditions": "15-25 °C oda sıcaklığı",
            "populated_fields": ["lot_batch_no", "expiry_date", "manufacture_date", "storage_conditions"],
            "needs_review": False,
        }
    return {
        "doc_category": "TIIS_FORM",
        "doc_category_label": "Numune Bilgi Formu (TIIS)",
        "extraction_method": "mock_vision",
        "ai_model": "mock-gpt",
        "sponsor_name": "Acme Biyomedikal",
        "sponsor_contact": "Ayşe Demir <ayse@acme.com>",
        "test_item_name": "Steril Hidrojel Yara Örtüsü",
        "test_type": "İntrakütanöz Reaktivite Testi",
        "guideline": "ISO 10993-23",
        "extraction_polar": True,
        "extraction_polar_solvent": "0.9% NaCl",
        "extraction_non_polar": True,
        "extraction_non_polar_solvent": "Cottonseed Oil",
        "requested_tests": [
            {
                "name": "Intracutaneous Reactivity",
                "standard": "ISO 10993-23",
                "display_label": "İntrakütanöz Reaktivite Testi — ISO 10993-23",
                "catalog_template_code": "ISO_10993_23_IC",
                "mark_status": "CHECKED",
                "source_page": 3,
            }
        ],
        "populated_fields": ["sponsor_name", "test_item_name", "sponsor_contact", "test_type", "guideline"],
        "needs_review": False,
    }


class DraftIntakeDocumentsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch(
                "app.utils.facility_time.facility_now",
                return_value=datetime(2026, 12, 14, 10, 30),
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
        self.db.add(umut)
        self.db.commit()

        self.client = TestClient(app)
        self.addCleanup(self.client.close)

        self.headers = {}
        for uname in ("ilknur.toklu", "admin", "ezgi", "umut"):
            r = self.client.post("/api/v1/auth/login", json={"username": uname, "password": DEFAULT_PASSWORD})
            self.assertEqual(r.status_code, 200, r.text)
            self.headers[uname] = {"Authorization": f"Bearer {r.json()['access_token']}"}

    def test_01_presave_draft_ocr_prefills_without_db_writes_and_attaches_on_create_without_reparse(self):
        with patch("app.services.document_parser.parse_document", side_effect=_fake_parse_document) as mock_parse:
            # Unauthorized users cannot upload draft intake documents
            for uname in ("ezgi", "umut"):
                r_unauth = self.client.post(
                    "/api/v1/samples/draft-documents",
                    headers=self.headers[uname],
                    files=[("files", ("TIIS_Acme.pdf", VALID_PDF, "application/pdf"))],
                )
                self.assertEqual(r_unauth.status_code, 403, f"Expected 403 for {uname}: {r_unauth.text}")

            # 1) Admin uploads TIIS PDF before saving the record
            r1 = self.client.post(
                "/api/v1/samples/draft-documents",
                headers=self.headers["admin"],
                files=[("files", ("TIIS_Acme.pdf", VALID_PDF, "application/pdf"))],
            )
            self.assertEqual(r1.status_code, 200, r1.text)
            d1 = r1.json()
            token = d1["draft_token"]
            self.assertRegex(token, r"^[0-9a-f]{32}$")
            self.assertEqual(d1["ok_count"], 1)
            self.assertEqual(d1["failed_count"], 0)
            self.assertEqual(d1["suggested_fields"]["sponsor_name"], "Acme Biyomedikal")
            self.assertEqual(d1["suggested_fields"]["test_item_name"], "Steril Hidrojel Yara Örtüsü")
            self.assertIn("ISO 10993-23", d1["suggested_fields"]["requested_analysis"])
            self.assertEqual(
                d1["suggested_fields"]["contacts"],
                [{"name": "Ayşe Demir", "email": "ayse@acme.com"}],
            )
            self.assertEqual(len(d1["requested_tests"]), 1)

            # Still ZERO SampleRecord and ZERO Document rows in DB before Kaydet
            self.assertEqual(self.db.query(SampleRecord).count(), 0)
            self.assertEqual(self.db.query(Document).count(), 0)

            # 2) Admin appends CoA PDF to the same draft token
            r2 = self.client.post(
                "/api/v1/samples/draft-documents",
                headers=self.headers["admin"],
                data={"draft_token": token},
                files=[("files", ("CoA_Acme.pdf", VALID_PDF_2, "application/pdf"))],
            )
            self.assertEqual(r2.status_code, 200, r2.text)
            d2 = r2.json()
            self.assertEqual(d2["draft_token"], token)
            self.assertEqual(len(d2["documents"]), 2)
            extracted_by_field = {item["field"]: item["value"] for item in d2["extracted_fields"]}
            self.assertEqual(extracted_by_field["lot_no"], "LOT-COA-77")
            self.assertEqual(extracted_by_field["expiry_date"], "31.12.2028")
            self.assertEqual(extracted_by_field["sponsor_name"], "Acme Biyomedikal")

            # Another user cannot hijack or attach admin's draft_token
            r_hijack = self.client.post(
                "/api/v1/samples",
                headers=self.headers["ilknur.toklu"],
                json={"glp_type": "GLP", "draft_token": token},
            )
            self.assertEqual(r_hijack.status_code, 403, r_hijack.text)

            parse_calls_before_create = mock_parse.call_count
            self.assertEqual(parse_calls_before_create, 2)

            # 3) Admin edits Sponsor manually and clicks Kaydet -> creates sample + attaches both docs WITHOUT re-running OCR
            r_create = self.client.post(
                "/api/v1/samples",
                headers=self.headers["admin"],
                json={
                    "glp_type": "GLP",
                    "requested_analysis": d2["suggested_fields"]["requested_analysis"],
                    "test_item_name": d2["suggested_fields"]["test_item_name"],
                    "sponsor_name": "Acme Biyomedikal A.Ş. (Düzenlendi)",
                    "quote_no": "TEK-2026-500",
                    "contacts": d2["suggested_fields"]["contacts"],
                    "draft_token": token,
                },
            )
            self.assertEqual(r_create.status_code, 201, r_create.text)
            created = r_create.json()

            # Zero duplicate Vision OCR calls on create
            self.assertEqual(mock_parse.call_count, parse_calls_before_create)

            # User's edited sponsor_name is preserved (never overwritten by OCR)
            self.assertEqual(created["request_code"], "TLP2026-001")
            self.assertEqual(created["sponsor_name"], "Acme Biyomedikal A.Ş. (Düzenlendi)")
            self.assertEqual(created["test_item_name"], "Steril Hidrojel Yara Örtüsü")
            self.assertEqual(created["quote_no"], "TEK-2026-500")
            # TRM fields from CoA + TIIS autofilled automatically for SYSADMIN
            self.assertEqual(created["lot_no"], "LOT-COA-77")
            self.assertEqual(created["expiry_date"], "31.12.2028")
            self.assertEqual(created["storage_condition"], "15-25 °C oda sıcaklığı")
            self.assertEqual(created["extraction_polar_solvent"], "0.9% NaCl")
            self.assertEqual(created["template_code"], "ISO_10993_23_IC")
            self.assertEqual(len(created["document_requested_tests"]), 1)

            attach_res = created.get("draft_documents_result") or {}
            self.assertEqual(attach_res.get("ok_count"), 2)
            self.assertEqual(len(attach_res.get("documents") or []), 2)

            # Real Document rows exist under sample's dossier_key and are downloadable
            docs_resp = self.client.get(
                f"/api/v1/samples/{created['id']}/documents",
                headers=self.headers["admin"],
            )
            self.assertEqual(docs_resp.status_code, 200, docs_resp.text)
            docs_list = docs_resp.json()["documents"]
            self.assertEqual(len(docs_list), 2)
            doc_id = docs_list[0]["id"]
            dl = self.client.get(
                f"/api/v1/samples/{created['id']}/shipment/customer-documents/{doc_id}",
                headers=self.headers["admin"],
            )
            self.assertEqual(dl.status_code, 200, dl.text)
            self.assertTrue(dl.content.startswith(b"%PDF-1.4"))

            # Audit logs recorded for attached documents
            doc_audits = self.db.query(AuditLog).filter_by(action="DOCUMENT_UPLOAD_AI_PARSE").all()
            self.assertEqual(len(doc_audits), 2)

            # Draft temp directory cleaned up after commit
            self.assertFalse((UPLOAD_PATH / "_draft_intake" / token).exists())

    def test_02_failed_ocr_remove_file_and_discard_leave_zero_db_records(self):
        with patch("app.services.document_parser.parse_document", side_effect=_fake_parse_document):
            r = self.client.post(
                "/api/v1/samples/draft-documents",
                headers=self.headers["ilknur.toklu"],
                files=[
                    ("files", ("TIIS_Ok.pdf", VALID_PDF, "application/pdf")),
                    ("files", ("Broken_Scan.pdf", VALID_PDF_2, "application/pdf")),
                ],
            )
            self.assertEqual(r.status_code, 200, r.text)
            data = r.json()
            token = data["draft_token"]
            self.assertEqual(data["ok_count"], 1)
            self.assertEqual(data["failed_count"], 1)
            broken = next(d for d in data["documents"] if not d["ok"])
            self.assertIn("Mock OCR error", broken["error"])

            # Remove the broken file from the draft
            r_del = self.client.delete(
                f"/api/v1/samples/draft-documents/{token}/{broken['file_id']}",
                headers=self.headers["ilknur.toklu"],
            )
            self.assertEqual(r_del.status_code, 200, r_del.text)
            after_del = r_del.json()
            self.assertEqual(len(after_del["documents"]), 1)
            self.assertEqual(after_del["failed_count"], 0)
            self.assertEqual(after_del["suggested_fields"]["sponsor_name"], "Acme Biyomedikal")

            # Discard the entire draft (simulates closing drawer without Kaydet)
            r_discard = self.client.delete(
                f"/api/v1/samples/draft-documents/{token}",
                headers=self.headers["ilknur.toklu"],
            )
            self.assertEqual(r_discard.status_code, 200, r_discard.text)
            self.assertFalse((UPLOAD_PATH / "_draft_intake" / token).exists())
            self.assertEqual(self.db.query(SampleRecord).count(), 0)
            self.assertEqual(self.db.query(Document).count(), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
