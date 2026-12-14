import atexit
import hashlib
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_shipment_")
DB_PATH = Path(TMP.name) / "shipment_test.db"
UPLOAD_PATH = Path(TMP.name) / "uploads"
UPLOAD_PATH.mkdir(parents=True, exist_ok=True)

os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
os.environ["UPLOAD_DIR"] = str(UPLOAD_PATH)
os.environ["SEED_DEMO_SAMPLES"] = "False"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import inspect as sa_inspect  # noqa: E402

from app.api.v1.endpoints.samples import ShipmentActionIn  # noqa: E402
from app.database import SessionLocal, engine  # noqa: E402
from app.main import _initialize_database, app  # noqa: E402
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.document import Document  # noqa: E402
from app.models.sample import SampleRecord, SampleShipment  # noqa: E402
from app.models.user import User  # noqa: E402
from app.seed import DEFAULT_PASSWORD, reset_schema, seed_personnel  # noqa: E402
from app.services.sample_service import seed_sample_tracking_users  # noqa: E402
from app.utils.security import get_password_hash  # noqa: E402

atexit.register(engine.dispose)

VALID_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)
VALID_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
    b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
    b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >> endobj\n"
    b"xref\n0 4\n0000000000 65535 f \n"
    b"trailer << /Size 4 /Root 1 0 R >>\nstartxref\n180\n%%EOF\n"
)


class SampleShipmentTests(unittest.TestCase):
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
        sales_user = self.db.query(User).filter_by(username="ilknur.toklu").first()
        sales_user.hashed_password = pw_hash
        sales_user.email = "ilknur.toklu@nanolab-glp.com"

        anoop = User(
            username="shivadasan.anoop",
            full_name="Dr. Anoop Shivadasan",
            role="PLAN_PREPARER",
            email="anoop@nanolab-glp.com",
            hashed_password=pw_hash,
            is_active=True,
        )
        koray = self.db.query(User).filter_by(username="koray").first()
        koray.replace_roles(["TRM_KABUL", "PLANNING_COORDINATOR"])
        koray.email = "koray@nanolab-glp.com"

        dual = User(
            username="dual.signer",
            full_name="Dual Role Reviewer",
            role="PLAN_PREPARER",
            email="dual@nanolab-glp.com",
            hashed_password=pw_hash,
            is_active=True,
        )
        dual.replace_roles(["PLAN_PREPARER", "TRM_KABUL"])

        self.db.add_all([anoop, dual])
        self.db.commit()

        self.client = TestClient(app)
        self.addCleanup(self.client.close)

        self.headers = {}
        for uname in ("ilknur.toklu", "shivadasan.anoop", "koray", "admin", "ezgi", "qa_user", "invivo_1", "dual.signer"):
            resp = self.client.post("/api/v1/auth/login", json={"username": uname, "password": DEFAULT_PASSWORD})
            self.assertEqual(resp.status_code, 200, f"Login failed for {uname}: {resp.text}")
            self.headers[uname] = {"Authorization": f"Bearer {resp.json()['access_token']}"}

        self.parent = SampleRecord(
            study_code="GLP2026-950",
            glp_type="GLP",
            requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
            template_code="ISO_10993_23_IC",
            test_item_name="Demo Hydrogel Patch",
            sponsor_name="Acme Medikal A.Ş.",
            billing_company="Acme Medikal A.Ş.",
            sales_manager="İlknur Toklu",
            quote_no="TEK-2026-950",
            expected_arrival_date=date(2026, 12, 10),
            istanbul_arrival_date=date(2026, 12, 11),
            payment_status="Ödeme yapılmadı.",
            sample_status="Bekleniyor",
            stored_status="EXPECTED",
            workflow={},
            contacts=[],
        )
        self.db.add(self.parent)
        self.db.flush()

        self.child = SampleRecord(
            study_code="GLP2026-950__T2",
            parent_sample_id=self.parent.id,
            requested_test_key="iso_10993_5_cyto",
            confirmed_test={"display_label": "In Vitro Sitotoksisite — ISO 10993-5", "template_code": "ISO_10993_5_CYTO"},
            glp_type="GLP",
            requested_analysis="In Vitro Sitotoksisite — ISO 10993-5",
            template_code="ISO_10993_5_CYTO",
            test_item_name="Demo Hydrogel Patch",
            sponsor_name="Acme Medikal A.Ş.",
            stored_status="EXPECTED",
            workflow={},
            contacts=[],
        )
        self.db.add(self.child)

        cust_stored = "cust_tiis_950.pdf"
        (UPLOAD_PATH / cust_stored).write_bytes(VALID_PDF)
        self.cust_doc = Document(
            dossier_key=self.parent.study_code,
            dossier_label="GLP2026-950",
            original_filename="TIIS_Acme_950.pdf",
            stored_filename=cust_stored,
            content_type="application/pdf",
            size_bytes=len(VALID_PDF),
            sha256=hashlib.sha256(VALID_PDF).hexdigest(),
            doc_category="TIIS_FORM",
            doc_category_label="Numune Bilgi Formu (TIIS)",
            status="PARSED",
        )
        self.db.add(self.cust_doc)
        self.db.commit()

    def get_ship(self, sample_id, user, expected=200):
        r = self.client.get(f"/api/v1/samples/{sample_id}/shipment", headers=self.headers[user])
        self.assertEqual(r.status_code, expected, r.text)
        return r.json()

    def post_ship(self, sample_id, user, payload, expected=200):
        r = self.client.post(f"/api/v1/samples/{sample_id}/shipment", headers=self.headers[user], json=payload)
        self.assertEqual(r.status_code, expected, r.text)
        return r.json()

    def upload_ship(self, sample_id, kind, user, revision, filename, content, mime, expected=200):
        r = self.client.post(
            f"/api/v1/samples/{sample_id}/shipment/files/{kind}",
            headers=self.headers[user],
            data={"revision": str(revision)},
            files={"file": (filename, io.BytesIO(content), mime)},
        )
        self.assertEqual(r.status_code, expected, r.text)
        return r.json()

    def test_shipment_action_date_field_accepts_iso_date(self):
        parsed = ShipmentActionIn(revision=1, action="dispatch", date="2026-12-12")
        self.assertEqual(parsed.date, date(2026, 12, 12))

    def test_sqlite_table_and_permissions_matrix(self):
        tables = set(sa_inspect(engine).get_table_names())
        self.assertIn("sample_shipments", tables)

        sales_state = self.get_ship(self.parent.id, "ilknur.toklu")
        self.assertEqual(sales_state["status"], "preparation")
        self.assertEqual(sales_state["revision"], 0)
        self.assertEqual(sales_state["permissions"], {
            "sales": True, "preparer": False, "receiving": False,
            "preparer_sign": False, "receiving_sign": False,
        })
        self.assertEqual(sales_state["sample"]["expected_arrival_date"], "2026-12-10")
        self.assertEqual(sales_state["sample"]["istanbul_arrival_date"], "2026-12-11")
        self.assertIsNone(sales_state["sample"]["lab_arrival_date"])
        self.assertEqual(sales_state["sample"]["payment_status"], "Ödeme yapılmadı.")
        self.assertEqual(len(sales_state["customer_documents"]), 1)

        self.assertEqual(self.get_ship(self.parent.id, "shivadasan.anoop")["permissions"], {
            "sales": False, "preparer": True, "receiving": False,
            "preparer_sign": True, "receiving_sign": False,
        })
        self.assertEqual(self.get_ship(self.parent.id, "koray")["permissions"], {
            "sales": False, "preparer": False, "receiving": True,
            "preparer_sign": False, "receiving_sign": True,
        })
        self.assertEqual(self.get_ship(self.parent.id, "admin")["permissions"], {
            "sales": True, "preparer": True, "receiving": True,
            "preparer_sign": False, "receiving_sign": False,
        })

        for ro_user in ("ezgi", "qa_user"):
            ro_state = self.get_ship(self.parent.id, ro_user)
            self.assertTrue(all(v is False for v in ro_state["permissions"].values()))
            self.post_ship(self.parent.id, ro_user, {"revision": 0, "action": "quote"}, expected=403)

        self.get_ship(self.parent.id, "invivo_1", expected=403)

    def test_fixed_route_rejects_collection_plan_and_hides_legacy(self):
        self.post_ship(
            self.parent.id, "ilknur.toklu",
            {"revision": 0, "action": "collection_plan", "note": "legacy"},
            expected=422,
        )
        self.db.add(SampleShipment(
            sample_id=self.parent.id,
            data={"collection_plan": {"shipment_route": "istanbul", "note": "eski not"}},
        ))
        self.db.commit()

        state = self.get_ship(self.parent.id, "ilknur.toklu")
        self.assertNotIn("collection_plan", state)
        state = self.post_ship(self.parent.id, "ilknur.toklu", {"revision": state["revision"], "action": "quote"})
        self.assertNotIn("collection_plan", state)

        self.db.expire_all()
        raw_row = self.db.get(SampleShipment, self.parent.id)
        self.assertEqual(raw_row.data["collection_plan"]["note"], "eski not")

    def test_full_workflow_uploads_previews_two_approvals_dispatch_receipt_and_independence(self):
        s = self.post_ship(self.parent.id, "ilknur.toklu", {"revision": 0, "action": "quote"})
        self.post_ship(self.parent.id, "ilknur.toklu", {"revision": 0, "action": "sample_info", "weight": "10 g"}, expected=409)
        s = self.post_ship(
            self.parent.id, "ilknur.toklu",
            {"revision": s["revision"], "action": "sample_info", "surface_area": "24 cm2", "weight": "12.5 g"},
        )
        self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "quantity", "note": "10 adet"}, expected=403)
        self.post_ship(self.parent.id, "shivadasan.anoop", {"revision": s["revision"], "action": "quantity", "note": "   "}, expected=422)
        s = self.post_ship(self.parent.id, "shivadasan.anoop", {"revision": s["revision"], "action": "quantity", "note": "18 adet"})

        self.upload_ship(self.parent.id, "unknown_kind", "ilknur.toklu", s["revision"], "a.png", VALID_PNG, "image/png", expected=404)
        self.upload_ship(self.parent.id, "sponsor_agreement", "ilknur.toklu", s["revision"], "agr.pdf", VALID_PDF, "application/pdf", expected=403)
        self.upload_ship(self.parent.id, "sample_photo", "shivadasan.anoop", s["revision"], "p.png", VALID_PNG, "image/png", expected=403)
        self.upload_ship(self.parent.id, "sample_photo", "ilknur.toklu", s["revision"], "p.pdf", VALID_PDF, "application/pdf", expected=415)
        self.upload_ship(self.parent.id, "sample_photo", "ilknur.toklu", s["revision"], "bad.png", b"NOTAPNG", "image/png", expected=415)

        s = self.upload_ship(self.parent.id, "sample_photo", "ilknur.toklu", s["revision"], "numune.png", VALID_PNG, "image/png")
        self.assertNotIn("stored_name", s["attachments"]["sample_photo"])
        s = self.upload_ship(self.parent.id, "sds", "ilknur.toklu", s["revision"], "sds.pdf", VALID_PDF, "application/pdf")
        s = self.upload_ship(self.parent.id, "sponsor_agreement", "shivadasan.anoop", s["revision"], "sponsor_draft.pdf", VALID_PDF, "application/pdf")
        s = self.post_ship(self.parent.id, "shivadasan.anoop", {"revision": s["revision"], "action": "document_review"})
        s = self.upload_ship(self.parent.id, "sds", "ilknur.toklu", s["revision"], "sds_v2.pdf", VALID_PDF, "application/pdf")
        self.assertNotIn("document_review", s)

        self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "submit"}, expected=422)
        s = self.post_ship(self.parent.id, "shivadasan.anoop", {"revision": s["revision"], "action": "document_review"})
        s = self.upload_ship(self.parent.id, "signed_agreement", "ilknur.toklu", s["revision"], "signed.pdf", VALID_PDF, "application/pdf")
        s = self.upload_ship(self.parent.id, "shipment_photo", "ilknur.toklu", s["revision"], "kargo.png", VALID_PNG, "image/png")

        photo_resp = self.client.get(f"/api/v1/samples/{self.parent.id}/shipment/files/sample_photo", headers=self.headers["ezgi"])
        self.assertEqual(photo_resp.status_code, 200)
        self.assertEqual(photo_resp.headers["content-type"], "image/png")
        self.assertEqual(photo_resp.headers["cache-control"], "private, no-store")
        self.assertEqual(photo_resp.content, VALID_PNG)

        cust_resp = self.client.get(
            f"/api/v1/samples/{self.parent.id}/shipment/customer-documents/{self.cust_doc.id}",
            headers=self.headers["shivadasan.anoop"],
        )
        self.assertEqual(cust_resp.status_code, 200)
        self.assertEqual(cust_resp.headers["content-type"], "application/pdf")
        self.assertEqual(cust_resp.content, VALID_PDF)

        s = self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "submit"})
        self.assertEqual(s["status"], "pending")
        self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "sample_info", "weight": "99 g"}, expected=409)

        self.post_ship(self.parent.id, "shivadasan.anoop", {"revision": s["revision"], "action": "reject_preparer", "note": ""}, expected=422)
        s = self.post_ship(self.parent.id, "shivadasan.anoop", {"revision": s["revision"], "action": "reject_preparer", "note": "Etiket net değil."})
        self.assertEqual(s["status"], "rejected")
        s = self.upload_ship(self.parent.id, "shipment_photo", "ilknur.toklu", s["revision"], "kargo_net.png", VALID_PNG, "image/png")
        s = self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "submit"})

        s = self.post_ship(self.parent.id, "dual.signer", {"revision": s["revision"], "action": "approve_preparer"})
        self.post_ship(self.parent.id, "dual.signer", {"revision": s["revision"], "action": "approve_receiving"}, expected=409)
        s = self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "reopen", "note": "Yeniden açıldı."})
        s = self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "submit"})

        self.post_ship(self.parent.id, "admin", {"revision": s["revision"], "action": "approve_preparer"}, expected=403)
        self.post_ship(self.parent.id, "admin", {"revision": s["revision"], "action": "approve_receiving"}, expected=403)

        s = self.post_ship(self.parent.id, "shivadasan.anoop", {"revision": s["revision"], "action": "approve_preparer"})
        self.assertEqual(s["status"], "pending")
        self.post_ship(self.parent.id, "shivadasan.anoop", {"revision": s["revision"], "action": "approve_preparer"}, expected=409)
        self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "dispatch", "date": "2026-12-12"}, expected=409)

        s = self.post_ship(self.parent.id, "koray", {"revision": s["revision"], "action": "approve_receiving"})
        self.assertEqual(s["status"], "approved")

        self.post_ship(self.parent.id, "koray", {"revision": s["revision"], "action": "dispatch", "date": "2026-12-12"}, expected=403)
        self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "dispatch", "date": "2026-12-15"}, expected=422)
        s = self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "dispatch", "date": "2026-12-12"})
        self.assertEqual(s["status"], "dispatched")
        self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "reopen", "note": "geç"}, expected=409)

        self.post_ship(self.parent.id, "ilknur.toklu", {"revision": s["revision"], "action": "receipt", "date": "2026-12-13"}, expected=403)
        self.post_ship(self.parent.id, "koray", {"revision": s["revision"], "action": "receipt", "date": "2026-12-11"}, expected=422)
        self.post_ship(self.parent.id, "koray", {"revision": s["revision"], "action": "receipt", "date": "2026-12-15"}, expected=422)
        s = self.post_ship(self.parent.id, "koray", {"revision": s["revision"], "action": "receipt", "date": "2026-12-13"})
        self.assertEqual(s["status"], "received")

        child_state = self.get_ship(self.child.id, "ilknur.toklu")
        self.assertEqual(child_state["status"], "received")
        self.assertTrue(all(v is False for v in child_state["permissions"].values()))
        self.post_ship(self.child.id, "ilknur.toklu", {"revision": child_state["revision"], "action": "quote"}, expected=409)

        self.db.expire_all()
        refreshed = self.db.get(SampleRecord, self.parent.id)
        self.assertIsNone(refreshed.lab_arrival_date)
        self.assertEqual(refreshed.sample_status, "Bekleniyor")
        self.assertEqual(refreshed.workflow, {})

        put_resp = self.client.put(
            f"/api/v1/samples/{self.parent.id}",
            headers=self.headers["koray"],
            json={"sample_status": "Kabul edildi", "lab_arrival_date": "2026-12-14"},
        )
        self.assertEqual(put_resp.status_code, 200, put_resp.text)
        step4 = next(st for st in put_resp.json()["workflow"] if st["no"] == 4)
        self.assertTrue(step4["done"])
        after_trm = self.get_ship(self.parent.id, "koray")
        self.assertEqual(after_trm["sample"]["lab_arrival_date"], "2026-12-14")
        self.assertEqual(after_trm["receipt"]["date"], "2026-12-13")

        audit_actions = [
            row.action for row in self.db.query(AuditLog)
            .filter_by(entity_name="sample_shipment", entity_id=self.parent.id)
            .all()
        ]
        for expected_action in ("quote", "sample_info", "quantity", "upload_sample_photo", "document_review", "submit", "approve_preparer", "approve_receiving", "dispatch", "receipt"):
            self.assertIn(expected_action, audit_actions)

    def test_sqlite_foreign_key_cascade_on_sample_delete(self):
        self.post_ship(self.parent.id, "ilknur.toklu", {"revision": 0, "action": "quote"})
        self.assertIsNotNone(self.db.get(SampleShipment, self.parent.id))

        self.db.delete(self.child)
        self.db.flush()
        self.db.delete(self.parent)
        self.db.commit()

        con = sqlite3.connect(DB_PATH)
        try:
            count = con.execute("SELECT COUNT(*) FROM sample_shipments WHERE sample_id = ?", (self.parent.id,)).fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
