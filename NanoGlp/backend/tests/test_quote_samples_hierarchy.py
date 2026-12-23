"""TDD suite for 3-tier Quote -> Samples -> Independent Studies hierarchy,
Sales withdraw-test GLP guards, add-test flow, shared attachment protection, and live SQLite migration.
"""
import atexit
from datetime import date
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_quote_hierarchy_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(TMP.name).as_posix()}/test_quote_hierarchy.db"
os.environ["UPLOAD_DIR"] = f"{Path(TMP.name).as_posix()}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event, inspect  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import _ensure_sqlite_columns, app as fastapi_app  # noqa: E402
import app.models  # noqa: E402, F401
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.cytotoxicity import CytotoxicityReferenceFormRecord  # noqa: E402
from app.models.document import Document  # noqa: E402
from app.models.quote import Quote  # noqa: E402
from app.models.role_permission import ensure_default_role_permissions  # noqa: E402
from app.models.sample import AcuteStudyForm, SampleRecord  # noqa: E402
from app.models.study import Study, StudyStatus  # noqa: E402
from app.models.study_step import StepStatus, StudyStep  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import document_parser  # noqa: E402
from app.utils.security import create_access_token, get_password_hash  # noqa: E402


def _auth(user: User) -> dict[str, str]:
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": role_val})
    return {"Authorization": f"Bearer {token}"}


def _build_quote_pdf_with_validity() -> bytes:
    import pymupdf

    with pymupdf.open() as doc:
        page = doc.new_page()
        lines = [
            "PRICE OFFER FORM",
            "Offer No / Date / Rev. : T26030101IT / 17.10.2026 / 0",
            "Valid Until : 18.12.2026",
            "Bidder : İlknur Toklu",
            "CUSTOMER INFORMATION",
            "Customer Name : NovaMed Devices GmbH",
            "Customer Address : Industriestrasse 44, Munich",
            "Authorized : Clara Meyer",
            "Phone : +49 89 123456",
            "E-Mail : clara@novamed.de",
            "ANALYSIS AND PRICE INFORMATION",
            "Sample Name",
            "Requested Analysis",
            "Analysis Method",
            "Quantity",
            "Discounted Total Price",
            "*Sensitization Test",
            "EN ISO 10993-10",
            "1",
            "2500,00 EUR",
            "*Intracutaneous Reactivity Irritation Test",
            "EN ISO 10993-23",
            "1",
            "1800,00 EUR",
            "*Acute Systemic Toxicity",
            "EN ISO 10993-11",
            "1",
            "2100,00 EUR",
            "Total: 6.400,00 EUR",
        ]
        y = 50
        for line in lines:
            page.insert_text((45, y), line, fontsize=10)
            y += 18
        return doc.tobytes()


def _build_approval_pdf() -> bytes:
    import pymupdf

    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((45, 60), "Customer Approval Confirmation — Approved by NovaMed", fontsize=11)
        return doc.tobytes()


class QuoteSamplesHierarchyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_path = Path(TMP.name) / "test_quote_hierarchy.db"
        cls.engine = create_engine(
            f"sqlite:///{cls.db_path.as_posix()}",
            connect_args={"check_same_thread": False},
        )

        @event.listens_for(cls.engine, "connect")
        def _set_fk_pragma(dbapi_conn, _conn_record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        cls.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=cls.engine)
        Base.metadata.create_all(bind=cls.engine)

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
            cls.admin = User(
                username="q_admin",
                email="q_admin@nanolab.com.tr",
                full_name="Sistem Yöneticisi",
                hashed_password=get_password_hash("Admin1234!"),
                role="SYSADMIN",
                is_active=True,
            )
            cls.sales = User(
                username="q_sales",
                email="q_sales@nanolab.com.tr",
                full_name="İlknur Toklu",
                hashed_password=get_password_hash("Sales1234!"),
                role="SALES",
                is_active=True,
            )
            cls.qa = User(
                username="q_qa",
                email="q_qa@nanolab.com.tr",
                full_name="Kalite Güvence",
                hashed_password=get_password_hash("Qa123456!"),
                role="QA",
                is_active=True,
            )
            cls.sd = User(
                username="q_sd",
                email="q_sd@nanolab.com.tr",
                full_name="Ezgi Nur AKIN",
                hashed_password=get_password_hash("Sd123456!"),
                role="STUDY_DIRECTOR",
                is_active=True,
            )
            cls.umut = User(
                username="q_umut",
                email="q_umut@nanolab.com.tr",
                full_name="Umut Kod",
                hashed_password=get_password_hash("Umut1234!"),
                role="GLPTOTLP",
                is_active=True,
            )
            cls.sales_support = User(
                username="q_ssup",
                email="q_ssup@nanolab.com.tr",
                full_name="Satış Destek",
                hashed_password=get_password_hash("Ssup1234!"),
                role="SALES_SUPPORT",
                is_active=True,
            )
            db.add_all([cls.admin, cls.sales, cls.qa, cls.sd, cls.umut, cls.sales_support])
            db.commit()
            for u in (cls.admin, cls.sales, cls.qa, cls.sd, cls.umut, cls.sales_support):
                db.refresh(u)
        finally:
            db.close()

    @classmethod
    def tearDownClass(cls):
        fastapi_app.dependency_overrides.clear()
        cls.engine.dispose()

    def test_01_quote_ocr_extracts_valid_until_without_prices(self):
        pdf_bytes = _build_quote_pdf_with_validity()
        parsed = document_parser.parse_price_offer_document(pdf_bytes, "T26030101IT.pdf")
        self.assertEqual(parsed["quote_no"], "T26030101IT")
        self.assertEqual(parsed["quote_date"], "2026-10-17")
        self.assertEqual(parsed["quote_valid_until"], "2026-12-18")
        self.assertEqual(parsed["sponsor_name"], "NovaMed Devices GmbH")
        self.assertEqual(len(parsed["quote_analyses"]), 3)
        self.assertNotIn("2500", str(parsed))

    def test_02_multi_sample_quote_lifecycle_and_shared_file_protection(self):
        quote_pdf = _build_quote_pdf_with_validity()
        approval_pdf = _build_approval_pdf()

        # 1. Stage Quote PDF (OCR) + Customer Approval (no OCR)
        r1 = self.client.post(
            "/api/v1/samples/draft-documents",
            headers=_auth(self.sales),
            data={"run_ocr": "true", "doc_role": "quote_pdf"},
            files=[("files", ("T26030101IT.pdf", quote_pdf, "application/pdf"))],
        )
        self.assertEqual(r1.status_code, 200, r1.text)
        token = r1.json()["draft_token"]
        self.assertEqual(r1.json()["suggested_fields"].get("quote_valid_until"), "2026-12-18")

        r2 = self.client.post(
            "/api/v1/samples/draft-documents",
            headers=_auth(self.sales),
            data={"draft_token": token, "run_ocr": "false", "doc_role": "customer_approval"},
            files=[("files", ("onay.pdf", approval_pdf, "application/pdf"))],
        )
        self.assertEqual(r2.status_code, 200, r2.text)

        # 2. Create Sample #1 under Quote (3 tests: Sens + Irrit + Acute)
        create_resp = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={
                "glp_type": "GLP",
                "quote_no": "T26030101IT",
                "quote_date": "2026-10-17",
                "quote_valid_until": "2026-12-18",
                "sponsor_name": "NovaMed Devices GmbH",
                "test_item_name": "Kateter Batch A",
                "expected_arrival_date": "2026-10-19",
                "sales_manager": "İlknur Toklu",
                "quote_analyses": [
                    {"analysis": "Sensitization Test", "method": "EN ISO 10993-10"},
                    {"analysis": "Intracutaneous Reactivity Irritation Test", "method": "EN ISO 10993-23"},
                    {"analysis": "Acute Systemic Toxicity", "method": "EN ISO 10993-11"},
                ],
                "draft_token": token,
            },
        )
        self.assertEqual(create_resp.status_code, 201, create_resp.text)
        s1 = create_resp.json()
        quote_id = s1["quote_id"]
        self.assertIsNotNone(quote_id)
        self.assertEqual(s1["quote_sample_index"], 1)
        self.assertEqual(s1["quote_summary"]["valid_until"], "2026-12-18")
        self.assertEqual(s1["quote_summary"]["sample_count"], 1)
        self.assertEqual(s1["quote_summary"]["sample_position"], 1)
        self.assertEqual(len(s1["test_records"]), 3)

        # Verify Step 01 auto-completed on Sample #1
        ops1 = self.client.get(f"/api/v1/samples/{s1['id']}/sales-ops", headers=_auth(self.sales))
        self.assertEqual(ops1.status_code, 200)
        steps1 = {st["key"]: st for st in ops1.json()["steps"]}
        self.assertTrue(steps1["01"]["done"])
        self.assertFalse(steps1["02"]["locked"])

        # 3. Add Sample #2 under same Quote (different date & 2 tests: Sens + Irrit)
        s2_resp = self.client.post(
            f"/api/v1/samples/quotes/{quote_id}/samples",
            headers=_auth(self.sales),
            json={
                "test_item_name": "Kateter Batch B",
                "expected_arrival_date": "2026-12-10",
                "selected_analyses": [
                    {"analysis": "Sensitization Test", "method": "EN ISO 10993-10"},
                    {"analysis": "Intracutaneous Reactivity Irritation Test", "method": "EN ISO 10993-23"},
                ],
            },
        )
        self.assertEqual(s2_resp.status_code, 201, s2_resp.text)
        s2 = s2_resp.json()
        self.assertEqual(s2["quote_id"], quote_id)
        self.assertEqual(s2["quote_sample_index"], 2)
        self.assertEqual(s2["sponsor_name"], "NovaMed Devices GmbH")
        self.assertEqual(s2["quote_no"], "T26030101IT")
        self.assertEqual(len(s2["test_records"]), 2)
        self.assertEqual(s2["quote_summary"]["sample_count"], 2)
        self.assertEqual(s2["quote_summary"]["sample_position"], 2)

        # Step 01 MUST be auto-completed & Step 02 unlocked on Sample #2 via inherited Quote attachments!
        ops2 = self.client.get(f"/api/v1/samples/{s2['id']}/sales-ops", headers=_auth(self.sales))
        self.assertEqual(ops2.status_code, 200)
        steps2 = {st["key"]: st for st in ops2.json()["steps"]}
        self.assertTrue(steps2["01"]["done"])
        self.assertFalse(steps2["02"]["locked"])

        # 4. Add Sample #3 under same Quote (2 tests: Acute + Cytotoxicity)
        s3_resp = self.client.post(
            f"/api/v1/samples/quotes/{quote_id}/samples",
            headers=_auth(self.sales),
            json={
                "test_item_name": "Kateter Batch C",
                "expected_arrival_date": "2026-12-15",
                "selected_analyses": [
                    {"analysis": "Acute Systemic Toxicity", "method": "EN ISO 10993-11"},
                    {"analysis": "Cytotoxicity Study", "method": "EN ISO 10993-5"},
                ],
            },
        )
        self.assertEqual(s3_resp.status_code, 201, s3_resp.text)
        s3 = s3_resp.json()
        self.assertEqual(s3["quote_summary"]["sample_count"], 3)
        self.assertEqual(s3["quote_summary"]["sample_position"], 3)
        # Newly added Cytotoxicity should also be merged into Quote analysis pool!
        pool_names = [a["analysis"] for a in s3["quote_summary"]["quote_analyses"]]
        self.assertIn("Cytotoxicity Study", pool_names)

        # 5. Verify list endpoint includes quote_summary with 3 siblings on all 3 records + full analysis_catalog
        list_resp = self.client.get("/api/v1/samples", headers=_auth(self.sales))
        self.assertEqual(list_resp.status_code, 200)
        list_body = list_resp.json()
        catalog_codes = {item["code"] for item in (list_body.get("analysis_catalog") or [])}
        self.assertTrue({"ISO_10993_23_IC", "ISO_10993_10_SENS", "ISO_10993_23_SKIN", "OECD_471_AMES"}.issubset(catalog_codes))
        by_id = {it["id"]: it for it in list_body["items"]}
        self.assertEqual(by_id[s1["id"]]["quote_summary"]["sample_count"], 3)
        self.assertEqual(by_id[s1["id"]]["quote_summary"]["sample_position"], 1)
        self.assertEqual(by_id[s2["id"]]["quote_summary"]["sample_position"], 2)
        self.assertEqual(by_id[s3["id"]]["quote_summary"]["sample_position"], 3)

        # 6. Shared file protection: SYSADMIN deletes Sample #1 -> Quote survives & Sample #2 still serves quote_pdf + customer_approval!
        del1 = self.client.delete(f"/api/v1/samples/{s1['id']}", headers=_auth(self.admin))
        self.assertEqual(del1.status_code, 200, del1.text)
        dl_quote = self.client.get(f"/api/v1/samples/{s2['id']}/sales-ops/files/quote_pdf", headers=_auth(self.sales))
        self.assertEqual(dl_quote.status_code, 200)
        self.assertEqual(dl_quote.content, quote_pdf)
        dl_app = self.client.get(f"/api/v1/samples/{s2['id']}/sales-ops/files/customer_approval", headers=_auth(self.sales))
        self.assertEqual(dl_app.status_code, 200)
        self.assertEqual(dl_app.content, approval_pdf)

        # Sample #2 shifted cleanly to position 1/2
        s2_after = self.client.get(f"/api/v1/samples/{s2['id']}", headers=_auth(self.sales)).json()
        self.assertEqual(s2_after["quote_summary"]["sample_count"], 2)
        self.assertEqual(s2_after["quote_summary"]["sample_position"], 1)

        # 7. Delete remaining samples #2 and #3 -> Quote row is cleaned up and files unlinked!
        db = self.SessionLocal()
        try:
            q_row = db.get(Quote, quote_id)
            self.assertIsNotNone(q_row)
            stored_files = [v["stored_name"] for v in (q_row.attachments or {}).values() if isinstance(v, dict) and v.get("stored_name")]
            self.assertEqual(len(stored_files), 2)
        finally:
            db.close()

        self.assertEqual(self.client.delete(f"/api/v1/samples/{s2['id']}", headers=_auth(self.admin)).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/v1/samples/{s3['id']}", headers=_auth(self.admin)).status_code, 200)

        db = self.SessionLocal()
        try:
            self.assertIsNone(db.get(Quote, quote_id))
        finally:
            db.close()
        for sf in stored_files:
            self.assertFalse((Path(settings.UPLOAD_DIR) / sf).exists(), f"Orphan quote file {sf} should be unlinked")

    def test_03_withdraw_dropped_test_and_glp_guards(self):
        # Create 3-test sample
        resp = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={
                "glp_type": "GLP",
                "quote_no": "T26030202IT",
                "sponsor_name": "MedTech Labs",
                "test_item_name": "Hydrogel X",
                "quote_analyses": [
                    {"analysis": "Cytotoxicity Study", "method": "EN ISO 10993-5"},
                    {"analysis": "Sensitization Test", "method": "EN ISO 10993-10"},
                    {"analysis": "Acute Systemic Toxicity", "method": "EN ISO 10993-11"},
                ],
            },
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        parent = resp.json()
        children = parent["test_records"]
        self.assertEqual(len(children), 3)
        c_cyto, c_sens, c_acute = children[0], children[1], children[2]
        self.assertTrue(c_cyto["can_withdraw_test"])
        self.assertTrue(c_sens["can_withdraw_test"])
        self.assertTrue(c_acute["can_withdraw_test"])

        # 1. Non-sales/non-admin role (QA, SD) -> 403
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{c_cyto['id']}/withdraw-test",
                headers=_auth(self.qa),
                json={"reason": "Müşteri vazgeçti"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{c_cyto['id']}/withdraw-test",
                headers=_auth(self.sd),
                json={"reason": "Müşteri vazgeçti"},
            ).status_code,
            403,
        )

        # 2. Blank / too short reason -> 422
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{c_cyto['id']}/withdraw-test",
                headers=_auth(self.sales),
                json={"reason": "  "},
            ).status_code,
            422,
        )

        # 3. Calling on root sample -> 409
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{parent['id']}/withdraw-test",
                headers=_auth(self.sales),
                json={"reason": "Yanlış talep"},
            ).status_code,
            409,
        )

        # 4. Sales withdraws unstarted Cytotoxicity test with valid reason -> 200 OK
        w_resp = self.client.post(
            f"/api/v1/samples/{c_cyto['id']}/withdraw-test",
            headers=_auth(self.sales),
            json={"reason": "TIIS formunda müşteri sitotoksisiteden vazgeçti"},
        )
        self.assertEqual(w_resp.status_code, 200, w_resp.text)
        updated_parent = w_resp.json()
        self.assertEqual(len(updated_parent["test_records"]), 2)
        self.assertNotIn("Cytotoxicity", updated_parent["requested_analysis"] or "")
        self.assertIn("Sensitization", updated_parent["requested_analysis"] or "")

        # Verify WITHDRAW_REQUESTED_TEST audit log
        db = self.SessionLocal()
        try:
            audit = (
                db.query(AuditLog)
                .filter(AuditLog.action == "WITHDRAW_REQUESTED_TEST", AuditLog.entity_id == c_cyto["id"])
                .first()
            )
            self.assertIsNotNone(audit)
            self.assertIn("sitotoksisiteden vazgeçti", audit.reason or "")
            self.assertEqual((audit.old_values or {}).get("withdraw_reason"), "TIIS formunda müşteri sitotoksisiteden vazgeçti")
        finally:
            db.close()

        # 5. GLP Guard A: Assign official study code on Sensitization child -> withdraw MUST return 409!
        assign_r = self.client.put(
            f"/api/v1/samples/{c_sens['id']}/study-code",
            headers=_auth(self.umut),
            json={"study_code": "GLP2026-881"},
        )
        self.assertEqual(assign_r.status_code, 200, assign_r.text)
        w_official = self.client.post(
            f"/api/v1/samples/{c_sens['id']}/withdraw-test",
            headers=_auth(self.sales),
            json={"reason": "Kod verildikten sonra çıkarılmaya çalışıldı"},
        )
        self.assertEqual(w_official.status_code, 409, w_official.text)
        self.assertIn("Resmî çalışma kodu", w_official.json()["detail"])

        # 6. GLP Guard B: Raw data on Acute child -> withdraw MUST return 409!
        db = self.SessionLocal()
        try:
            db.add(AcuteStudyForm(sample_id=c_acute["id"], form="FM084", digital={"rows": [{"animal": 1}]}))
            db.commit()
        finally:
            db.close()
        w_raw = self.client.post(
            f"/api/v1/samples/{c_acute['id']}/withdraw-test",
            headers=_auth(self.sales),
            json={"reason": "Ham verili testi çıkarmaya çalışıldı"},
        )
        self.assertEqual(w_raw.status_code, 409, w_raw.text)
        self.assertIn("Ham veri", w_raw.json()["detail"])

        # Also check detail payload flags both remaining tests as non-withdrawable
        detail_after = self.client.get(f"/api/v1/samples/{parent['id']}", headers=_auth(self.sales)).json()
        for ch in detail_after["test_records"]:
            self.assertFalse(ch["can_withdraw_test"])
            self.assertTrue(ch["withdraw_test_blocked_reason"])

        # 7. GLP Guard C: Approved Study & signed workflow step 6 -> 409
        r_extra = self.client.post(
            f"/api/v1/samples/{parent['id']}/add-test",
            headers=_auth(self.sales),
            json={"analysis": "Hemolysis Test", "method": "ISO 10993-4"},
        )
        self.assertEqual(r_extra.status_code, 200, r_extra.text)
        added_child = next(ch for ch in r_extra.json()["test_records"] if "Hemolysis" in (ch["requested_analysis"] or ""))
        db = self.SessionLocal()
        try:
            db.add(
                Study(
                    study_code=added_child["study_code"],
                    title="Hemolysis Study",
                    test_type="Hemolysis",
                    template_code="ISO_10993_4",
                    sponsor_name="MedTech Labs",
                    test_item_name="Hydrogel X",
                    study_director_id=self.sd.id,
                    status=StudyStatus.APPROVED,
                )
            )
            db.commit()
        finally:
            db.close()
        w_approved = self.client.post(
            f"/api/v1/samples/{added_child['id']}/withdraw-test",
            headers=_auth(self.sales),
            json={"reason": "Onaylı çalışmayı çıkar"},
        )
        self.assertEqual(w_approved.status_code, 409, w_approved.text)

        # Cleanup
        self.assertEqual(self.client.delete(f"/api/v1/samples/{parent['id']}", headers=_auth(self.admin)).status_code, 200)

    def test_04_legacy_sample_promotion_add_test_and_quote_update(self):
        # Insert a legacy root sample directly with quote_id=None
        db = self.SessionLocal()
        try:
            legacy = SampleRecord(
                study_code="TLP2026-777",
                intake_request_code="TLP2026-777",
                needs_official_code=True,
                quote_id=None,
                quote_no="T-LEG-01",
                sponsor_name="Legacy Sponsor A.Ş.",
                test_item_name="Legacy Patch",
                requested_analysis="Sensitization Test · EN ISO 10993-10",
                sales_manager="İlknur Toklu",
                glp_type="GLP",
                stored_status="EXPECTED",
                workflow={},
            )
            db.add(legacy)
            db.commit()
            db.refresh(legacy)
            legacy_id = legacy.id
        finally:
            db.close()

        # Add a second test onto single-test legacy sample -> smoothly upgrades into 2 child sub-rows
        add_r = self.client.post(
            f"/api/v1/samples/{legacy_id}/add-test",
            headers=_auth(self.sales),
            json={"analysis": "Acute Systemic Toxicity", "method": "EN ISO 10993-11"},
        )
        self.assertEqual(add_r.status_code, 200, add_r.text)
        self.assertEqual(len(add_r.json()["test_records"]), 2)

        # Duplicate add-test -> 409
        dup_r = self.client.post(
            f"/api/v1/samples/{legacy_id}/add-test",
            headers=_auth(self.sales),
            json={"analysis": "Acute Systemic Toxicity", "method": "EN ISO 10993-11"},
        )
        self.assertEqual(dup_r.status_code, 409)

        # Promote legacy sample by adding a sibling sample via /{sample_id}/quote-samples
        sib_r = self.client.post(
            f"/api/v1/samples/{legacy_id}/quote-samples",
            headers=_auth(self.sales),
            json={
                "test_item_name": "Legacy Patch v2",
                "expected_arrival_date": "2026-12-20",
                "selected_analyses": [{"analysis": "Cytotoxicity Study", "method": "EN ISO 10993-5"}],
            },
        )
        self.assertEqual(sib_r.status_code, 201, sib_r.text)
        sib = sib_r.json()
        qid = sib["quote_id"]
        self.assertIsNotNone(qid)
        self.assertEqual(sib["quote_summary"]["sample_count"], 2)
        self.assertEqual(sib["quote_summary"]["sample_position"], 2)

        # Update Quote number & valid_until -> syncs across both samples!
        upd_q = self.client.put(
            f"/api/v1/samples/quotes/{qid}",
            headers=_auth(self.sales),
            json={"quote_no": "T-LEG-01-REV1", "valid_until": "2026-12-31"},
        )
        self.assertEqual(upd_q.status_code, 200, upd_q.text)
        self.assertEqual(upd_q.json()["quote_no"], "T-LEG-01-REV1")
        self.assertEqual(upd_q.json()["valid_until"], "2026-12-31")

        leg_after = self.client.get(f"/api/v1/samples/{legacy_id}", headers=_auth(self.sales)).json()
        self.assertEqual(leg_after["quote_no"], "T-LEG-01-REV1")
        self.assertEqual(leg_after["quote_summary"]["sample_position"], 1)

        # Cleanup
        self.assertEqual(self.client.delete(f"/api/v1/samples/{legacy_id}", headers=_auth(self.admin)).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/v1/samples/{sib['id']}", headers=_auth(self.admin)).status_code, 200)

    def test_05_live_sqlite_additive_migration_preserves_existing_records(self):
        mig_path = Path(TMP.name) / "legacy_live_upgrade.db"
        conn = sqlite3.connect(mig_path)
        try:
            conn.execute(
                "CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(50), email VARCHAR(120), "
                "full_name VARCHAR(120), hashed_password VARCHAR(255), role VARCHAR(40), is_active BOOLEAN)"
            )
            conn.execute(
                "CREATE TABLE sample_records (id INTEGER PRIMARY KEY, study_code VARCHAR(100) NOT NULL, "
                "sponsor_name VARCHAR(255), quote_no VARCHAR(100), stored_status VARCHAR(20), "
                "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
            )
            conn.execute(
                "INSERT INTO sample_records (id, study_code, sponsor_name, quote_no, stored_status, created_at, updated_at) "
                "VALUES (1, 'GLP2026-001', 'Mevcut Sponsor', 'T260001', 'ONGOING', '2026-01-05 10:00:00', '2026-01-05 10:00:00')"
            )
            conn.commit()
        finally:
            conn.close()

        mig_engine = create_engine(f"sqlite:///{mig_path.as_posix()}", connect_args={"check_same_thread": False})
        try:
            with mig_engine.begin() as c:
                insp = inspect(c)
                self.assertFalse(insp.has_table("quotes"))
                _ensure_sqlite_columns(c, insp)
                Base.metadata.create_all(bind=c)
                c.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_sample_records_quote_id ON sample_records (quote_id)")
                c.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_quotes_quote_no ON quotes (quote_no)")

            with mig_engine.connect() as c:
                insp2 = inspect(c)
                self.assertTrue(insp2.has_table("quotes"))
                col_names = {col["name"] for col in insp2.get_columns("sample_records")}
                self.assertIn("quote_id", col_names)
                self.assertIn("quote_sample_index", col_names)
                row = c.exec_driver_sql(
                    "SELECT study_code, sponsor_name, quote_id, quote_sample_index FROM sample_records WHERE id = 1"
                ).fetchone()
                self.assertEqual(tuple(row), ("GLP2026-001", "Mevcut Sponsor", None, None))
        finally:
            mig_engine.dispose()

    def test_06_review_findings_regressions(self):
        from datetime import datetime

        # 1. Legacy single-test sample with official_study_code + template_code:
        #    add 2nd test -> withdraw 2nd test -> parent confirmed_test & template_code MUST be preserved!
        db = self.SessionLocal()
        try:
            parent_leg = SampleRecord(
                study_code="GLP2026-901",
                intake_request_code="TLP2026-901",
                official_study_code="GLP2026-901",
                needs_official_code=False,
                template_code="ISO_10993_10_SENS",
                requested_analysis="Sensitization Test · EN ISO 10993-10",
                sponsor_name="Guardian Sponsor",
                test_item_name="Patch Alpha",
                quote_no="T-GUARD-01",
                sales_manager="İlknur Toklu",
                glp_type="GLP",
                stored_status="PLANNED",
                workflow={},
            )
            db.add(parent_leg)
            db.commit()
            db.refresh(parent_leg)
            pid = parent_leg.id
        finally:
            db.close()

        # ISO variant duplicate (ISO 10993-10 vs EN ISO 10993-10) -> 409!
        dup_iso = self.client.post(
            f"/api/v1/samples/{pid}/add-test",
            headers=_auth(self.sales),
            json={"analysis": "Sensitization Test", "method": "ISO 10993-10"},
        )
        self.assertEqual(dup_iso.status_code, 409, dup_iso.text)

        # Add 2nd distinct test -> creates 1 child while keeping parent's confirmed_test
        add2 = self.client.post(
            f"/api/v1/samples/{pid}/add-test",
            headers=_auth(self.sales),
            json={"analysis": "Acute Systemic Toxicity", "method": "EN ISO 10993-11"},
        )
        self.assertEqual(add2.status_code, 200, add2.text)
        child_id = add2.json()["test_records"][0]["id"]

        # Withdraw that 2nd child -> parent's template_code & requested_analysis MUST survive!
        w_back = self.client.post(
            f"/api/v1/samples/{child_id}/withdraw-test",
            headers=_auth(self.sales),
            json={"reason": "Müşteri ikinci testten vazgeçti"},
        )
        self.assertEqual(w_back.status_code, 200, w_back.text)
        restored = w_back.json()
        self.assertEqual(restored["template_code"], "ISO_10993_10_SENS")
        self.assertIn("Sensitization", restored["requested_analysis"] or "")

        # 2. GLP guards: planned_start, workflow step 3, CytotoxicityReferenceFormRecord, IN_PROGRESS StudyStep -> 409!
        r_multi = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={
                "glp_type": "GLP",
                "quote_no": "T-GUARD-02",
                "sponsor_name": "Guard Labs",
                "quote_analyses": [
                    {"analysis": "Cytotoxicity Study", "method": "EN ISO 10993-5"},
                    {"analysis": "Sensitization Test", "method": "EN ISO 10993-10"},
                    {"analysis": "Acute Systemic Toxicity", "method": "EN ISO 10993-11"},
                    {"analysis": "Intracutaneous Reactivity Irritation Test", "method": "EN ISO 10993-23"},
                ],
            },
        )
        self.assertEqual(r_multi.status_code, 201, r_multi.text)
        mp = r_multi.json()
        c_cyto, c_sens, c_acute, c_irr = mp["test_records"]

        db = self.SessionLocal()
        try:
            # Guard 1: planned_start on c_sens
            s_sens = db.get(SampleRecord, c_sens["id"])
            s_sens.planned_start = date(2026, 12, 20)

            # Guard 2: workflow step 3 (animal order) on c_acute
            s_acute = db.get(SampleRecord, c_acute["id"])
            s_acute.workflow = {"3": {"done": True, "order_date": "2026-12-10"}}

            # Guard 3: DRAFT Study with CytotoxicityReferenceFormRecord on c_cyto
            st_cyto = Study(
                study_code=c_cyto["study_code"],
                title="Cyto Draft",
                test_type="Cytotoxicity",
                template_code="ISO_10993_5_CYTO",
                sponsor_name="Guard Labs",
                test_item_name="Item",
                study_director_id=self.sd.id,
                status=StudyStatus.DRAFT,
            )
            db.add(st_cyto)
            db.flush()
            db.add(CytotoxicityReferenceFormRecord(study_id=st_cyto.id, form_code="FM235", fields_json={"lot": "L1"}))

            # Guard 4: DRAFT Study with IN_PROGRESS StudyStep on c_irr
            st_irr = Study(
                study_code=c_irr["study_code"],
                title="Irr Draft",
                test_type="Irritation",
                template_code="ISO_10993_23_IC",
                sponsor_name="Guard Labs",
                test_item_name="Item",
                study_director_id=self.sd.id,
                status=StudyStatus.DRAFT,
            )
            db.add(st_irr)
            db.flush()
            db.add(
                StudyStep(
                    study_id=st_irr.id,
                    step_order=1,
                    step_name="Extraction",
                    planned_start=datetime(2026, 12, 18, 9, 0),
                    planned_end=datetime(2026, 12, 19, 9, 0),
                    status=StepStatus.IN_PROGRESS,
                )
            )
            db.commit()
        finally:
            db.close()

        for cid in (c_cyto["id"], c_sens["id"], c_acute["id"], c_irr["id"]):
            res_block = self.client.post(
                f"/api/v1/samples/{cid}/withdraw-test",
                headers=_auth(self.sales),
                json={"reason": "GLP korumasını aşmaya çalış"},
            )
            self.assertEqual(res_block.status_code, 409, f"Expected 409 for child {cid}, got {res_block.status_code}: {res_block.text}")

        # 3. SALES_SUPPORT can add sibling sample under quote, and PUT /samples/{id} quote_no edit syncs Quote + sibling!
        sib_ss = self.client.post(
            f"/api/v1/samples/quotes/{mp['quote_id']}/samples",
            headers=_auth(self.sales_support),
            json={"test_item_name": "Destek Numune 2", "selected_analyses": [{"analysis": "Sensitization Test", "method": "EN ISO 10993-10"}]},
        )
        self.assertEqual(sib_ss.status_code, 201, sib_ss.text)
        sib_id = sib_ss.json()["id"]

        upd_s1 = self.client.put(
            f"/api/v1/samples/{mp['id']}",
            headers=_auth(self.sales),
            json={"quote_no": "T-GUARD-02-REV2"},
        )
        self.assertEqual(upd_s1.status_code, 200, upd_s1.text)
        self.assertEqual(upd_s1.json()["quote_summary"]["quote_no"], "T-GUARD-02-REV2")
        sib_after = self.client.get(f"/api/v1/samples/{sib_id}", headers=_auth(self.sales)).json()
        self.assertEqual(sib_after["quote_no"], "T-GUARD-02-REV2")

        # Cleanup
        for sid in (pid, mp["id"], sib_id):
            self.assertEqual(self.client.delete(f"/api/v1/samples/{sid}", headers=_auth(self.admin)).status_code, 200)

    def test_07_add_quote_sample_with_draft_tiis_ocr_and_legacy_lab_ops_hydration(self):
        from unittest.mock import patch

        # 1. Create parent Quote with Sample #1
        r1 = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={
                "glp_type": "GLP",
                "quote_no": "T26077777IT",
                "sponsor_name": "MedScan GmbH",
                "test_item_name": "Catheter Lot A",
                "quote_analyses": [{"analysis": "Sensitization Test", "method": "EN ISO 10993-10"}],
            },
        )
        self.assertEqual(r1.status_code, 201, r1.text)
        s1 = r1.json()
        quote_id = s1["quote_id"]

        # 2. Upload draft TIIS PDF with run_ocr=true (mocked OCR extraction) as SALES
        fake_tiis = {
            "doc_category": "TIIS",
            "doc_category_label": "Test Maddesi Bilgi Formu (TIIS)",
            "extraction_method": "mock_tiis",
            "test_item_name": "Catheter Lot B (OCR)",
            "lot_batch_no": "LOT-B-2026",
            "manufacture_date": "2026-10",
            "expiry_date": "2029-10",
            "storage_conditions": "15-25 C",
            "requested_tests": [
                {
                    "name": "İntrakütanöz Reaktivite Testi",
                    "standard": "ISO 10993-23",
                    "display_label": "İntrakütanöz Reaktivite Testi · ISO 10993-23",
                    "mark_status": "CHECKED",
                }
            ],
        }
        with patch.object(document_parser, "parse_document", return_value=fake_tiis):
            # Unauthorized role without upload capability must get 403
            denied_res = self.client.post(
                "/api/v1/samples/draft-documents",
                headers=_auth(self.qa),
                data={"run_ocr": "true"},
                files=[("files", ("TIIS_LotB.pdf", b"%PDF-1.4\n%fake-tiis\n", "application/pdf"))],
            )
            self.assertEqual(denied_res.status_code, 403)
            draft_res = self.client.post(
                "/api/v1/samples/draft-documents",
                headers=_auth(self.sales),
                data={"run_ocr": "true"},
                files=[("files", ("TIIS_LotB.pdf", b"%PDF-1.4\n%fake-tiis\n", "application/pdf"))],
            )
        self.assertEqual(draft_res.status_code, 200, draft_res.text)
        draft_body = draft_res.json()
        self.assertEqual(draft_body["ok_count"], 1)
        self.assertEqual(draft_body["suggested_fields"]["lot_no"], "LOT-B-2026")
        draft_token = draft_body["draft_token"]

        # 3. Create sibling Sample #2 under Quote with draft_token + 2 selected tests -> attaches doc & syncs TIIS fields to children
        r2 = self.client.post(
            f"/api/v1/samples/quotes/{quote_id}/samples",
            headers=_auth(self.sales),
            json={
                "test_item_name": "Catheter Lot B (Edited)",
                "lot_no": "LOT-B-2026",
                "manufacture_date": "2026-10",
                "expiry_date": "2029-10",
                "storage_condition": "15-25 C",
                "draft_token": draft_token,
                "selected_analyses": [
                    {"analysis": "Sensitization Test", "method": "EN ISO 10993-10"},
                    {"analysis": "Intracutaneous Reactivity Irritation Test", "method": "ISO 10993-23"},
                ],
            },
        )
        self.assertEqual(r2.status_code, 201, r2.text)
        s2 = r2.json()
        self.assertEqual(s2["test_item_name"], "Catheter Lot B (Edited)")
        self.assertEqual(s2["lot_no"], "LOT-B-2026")
        self.assertEqual(s2["storage_condition"], "15-25 C")
        self.assertEqual((s2.get("draft_documents_result") or {}).get("ok_count"), 1)
        self.assertEqual(len(s2["test_records"]), 2)

        db = self.SessionLocal()
        try:
            docs = db.query(Document).filter(Document.dossier_key == s2["study_code"]).all()
            self.assertEqual(len(docs), 1)
            self.assertEqual(docs[0].original_filename, "TIIS_LotB.pdf")
            for child in s2["test_records"]:
                c_row = db.get(SampleRecord, child["id"])
                self.assertEqual(c_row.lot_no, "LOT-B-2026")
                self.assertEqual(c_row.storage_condition, "15-25 C")

            # 4. Legacy pre-Rev.02 record Step 15 & Step 16 hydration in GET /samples/{id}/lab-ops (Option A)
            legacy_row = SampleRecord(
                glp_type="GLP",
                study_code="GLP2026-LEG1",
                official_study_code="GLP2026-LEG1",
                sponsor_name="Legacy Sponsor",
                test_item_name="Legacy Item",
                stored_status="COMPLETED",
                draft_report_date=date(2026, 11, 12),
                final_report_date=date(2026, 11, 20),
                workflow={
                    "9": {"done": True, "done_at": "2026-11-12", "done_by": "Excel U kaydı"},
                    "11": {
                        "done": True,
                        "done_at": "2026-11-20",
                        "done_by": "Legacy Koray",
                        "approvals": {
                            "CY": {"by": "Ezgi Nur AKIN", "at": "2026-11-18T10:00:00"},
                            "TBY": {"by": "Emine", "at": "2026-11-19T11:00:00"},
                            "KG": {"by": "QA Uzmanı", "at": "2026-11-19T15:00:00"},
                        },
                    },
                },
            )
            db.add(legacy_row)
            db.commit()
            db.refresh(legacy_row)
            legacy_id = legacy_row.id
        finally:
            db.close()

        lab_res = self.client.get(f"/api/v1/samples/{legacy_id}/lab-ops", headers=_auth(self.admin))
        self.assertEqual(lab_res.status_code, 200, lab_res.text)
        lab_body = lab_res.json()
        self.assertFalse(lab_body["rev02_enforced"])
        by_key = {st["key"]: st for st in lab_body["steps"]}
        self.assertTrue(by_key["15"]["data"]["sent"])
        self.assertEqual(by_key["15"]["data"]["sent_date"], "2026-11-12")
        self.assertEqual(by_key["15"]["data"]["sent_by"], "Excel U kaydı")
        self.assertTrue(by_key["16"]["done"])
        self.assertTrue(by_key["16"]["data"]["sent"])
        self.assertEqual(by_key["16"]["data"]["sent_date"], "2026-11-20")
        self.assertEqual(set(by_key["16"]["data"]["signatures"].keys()), {"CY", "TBY", "KG"})

        # Cleanup
        for sid in (s1["id"], s2["id"], legacy_id):
            self.assertEqual(self.client.delete(f"/api/v1/samples/{sid}", headers=_auth(self.admin)).status_code, 200)


atexit.register(TMP.cleanup)

if __name__ == "__main__":
    unittest.main()
