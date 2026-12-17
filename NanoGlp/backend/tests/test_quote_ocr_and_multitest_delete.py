"""TDD suite for:
1. SYSADMIN multi-test parent cascade delete & single-child delete (+ Audit Trail)
2. Quotation Form OCR (English + Turkish, zero prices) & auto-creating child sub-rows without confirmation
3. SDS/MSDS recognition & smart TIIS <-> CoA conflict detection (eliminating false SDS date & short/long name alerts)
"""
import atexit
from datetime import date
import os
from pathlib import Path
import sys
import tempfile
import unittest

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_quote_delete_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(TMP.name).as_posix()}/test_quote_delete.db"
os.environ["UPLOAD_DIR"] = f"{Path(TMP.name).as_posix()}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base, get_db  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
import app.models  # noqa: E402, F401
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.document import Document  # noqa: E402
from app.models.role_permission import ensure_default_role_permissions  # noqa: E402
from app.models.sample import SampleRecord  # noqa: E402
from app.models.study import Study  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.sample_document_state import detect_document_conflicts  # noqa: E402
from app.services.sample_requested_tests import assign_sample_template  # noqa: E402
from app.utils.security import create_access_token, get_password_hash  # noqa: E402

REAL_QUOTE_PDF = Path(r"C:\Users\Lenovo\Desktop\T26019599IT - THEO MANUFACTURING BV.pdf")
REAL_SDS_PDF = Path(r"C:\Users\Lenovo\Desktop\Aseptoderm CHG Coloured SDS_TR_072026 (1).pdf")


def _auth(user: User) -> dict[str, str]:
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": role_val})
    return {"Authorization": f"Bearer {token}"}


def _build_turkish_quote_pdf() -> bytes:
    import pymupdf

    with pymupdf.open() as doc:
        page = doc.new_page()
        lines = [
            "FİYAT TEKLİF FORMU",
            "Teklif No / Tarih / Rev. : T26020001TR / 17.12.2026 / 0",
            "Teklifi Veren : Büşra Nur Aksan",
            "MÜŞTERİ BİLGİLERİ",
            "Müşteri Adı : Anadolu Medikal A.Ş.",
            "Müşteri Adresi : İkitelli OSB Mah. No:12 Başakşehir, İstanbul",
            "Yetkili : Ahmet Yılmaz",
            "Telefon : +90 212 555 00 11",
            "E-Posta : ahmet@anadolu.com",
            "ANALİZ VE FİYAT BİLGİLERİ",
            "Numune Adı",
            "Talep Edilen Analiz",
            "Analiz Metodu",
            "Adet",
            "İndirimli Toplam Fiyat",
            "*Sitotoksisite Testi",
            "EN ISO 10993-5",
            "2",
            "1200,00 EUR",
            "*Akut Sistemik Toksisite",
            "EN ISO 10993-11",
            "2",
            "3400,00 EUR",
            "Toplam: 4.600,00 EUR",
            "İndirimli Genel Toplam: 4.600,00 EUR",
        ]
        y = 50
        arial_path = Path(r"C:\Windows\Fonts\arial.ttf")
        font_kwargs = {"fontname": "tr_arial", "fontfile": str(arial_path)} if arial_path.is_file() else {}
        for line in lines:
            page.insert_text((45, y), line, fontsize=10, **font_kwargs)
            y += 18
        return doc.tobytes()


class QuoteOcrAndMultiTestDeleteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            os.environ["DATABASE_URL"],
            connect_args={"check_same_thread": False},
        )

        @event.listens_for(cls.engine, "connect")
        def _enable_sqlite_fk(dbapi_conn, _connection_record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        cls.Session = sessionmaker(autocommit=False, autoflush=False, bind=cls.engine)
        atexit.register(cls.engine.dispose)

    def setUp(self):
        Base.metadata.drop_all(bind=self.engine)
        Base.metadata.create_all(bind=self.engine)
        self.db = self.Session()
        ensure_default_role_permissions(self.db)

        def override_get_db():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()

        fastapi_app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(fastapi_app)

        self.sysadmin = self._make_user("yigit", "Yiğit Kadir", "SYSADMIN")
        self.admin_role = self._make_user("admin.only", "Sadece Admin", "ADMIN")
        self.sales = self._make_user("ilknur.sales", "İlknur Toklu", "SALES")
        self.sd = self._make_user("ezgi.sd", "Ezgi Nur AKIN", "STUDY_DIRECTOR")
        self.db.commit()

    def tearDown(self):
        fastapi_app.dependency_overrides.clear()
        self.db.close()

    def _make_user(self, username: str, full_name: str, role: str) -> User:
        u = User(
            username=username,
            full_name=full_name,
            email=f"{username}@nanolab.test",
            role=role,
            hashed_password=get_password_hash("NanoLab2026!"),
            is_active=True,
        )
        self.db.add(u)
        self.db.flush()
        return u

    def _seed_multitest_request(self, req_code: str, child_specs: list[tuple[str, str | None]]):
        parent = SampleRecord(
            study_code=req_code,
            intake_request_code=req_code,
            needs_official_code=True,
            glp_type="GLP",
            sponsor_name="Detro Healthcare",
            test_item_name="Detro Hydranid",
            sales_manager="İlknur Toklu",
            stored_status="EXPECTED",
            workflow={},
        )
        self.db.add(parent)
        self.db.flush()
        children = []
        for idx, (label, official) in enumerate(child_specs):
            ch = SampleRecord(
                parent_sample_id=parent.id,
                study_code=f"TEST-{req_code}-{idx+1}",
                official_study_code=official,
                needs_official_code=official is None,
                requested_test_key=f"key-{idx+1}",
                confirmed_test={"display_label": label, "raw_label": label},
                requested_analysis=label,
                glp_type="GLP",
                sponsor_name=parent.sponsor_name,
                test_item_name=parent.test_item_name,
                sales_manager=parent.sales_manager,
                stored_status="EXPECTED",
                workflow={},
            )
            assign_sample_template(ch, None)
            self.db.add(ch)
            self.db.flush()
            children.append(ch)
        self.db.commit()
        return parent, children

    def test_01_sysadmin_parent_cascade_delete_and_single_child_delete(self):
        parent, children = self._seed_multitest_request(
            "TLP2026-DEL1",
            [
                ("İrritasyon Testi · ISO 10993-23", None),
                ("Sensitizasyon Testi · ISO 10993-10", "GLP2026-DEL-S1"),
                ("Akut Sistemik Toksisite · ISO 10993-11", "GLP2026-DEL-A1"),
            ],
        )
        # Attach a linked Study to child 2 so we verify cascade_study works on children too
        linked_study = Study(
            study_code=children[1].study_code,
            official_study_code="GLP2026-DEL-S1",
            request_study_code="TLP2026-DEL1",
            title="Sensitizasyon",
            test_item_name="Detro Hydranid",
            sponsor_name="Detro Healthcare",
            study_director_id=self.sd.id,
        )
        self.db.add(linked_study)
        self.db.commit()
        p_id = parent.id
        c_ids = [c.id for c in children]
        st_id = linked_study.id

        # Non-SYSADMIN cannot delete child or parent
        for user in (self.sales, self.admin_role):
            self.assertEqual(
                self.client.delete(f"/api/v1/samples/{c_ids[0]}", headers=_auth(user)).status_code, 403
            )
            self.assertEqual(
                self.client.delete(f"/api/v1/samples/{p_id}", headers=_auth(user)).status_code, 403
            )

        # 1. SYSADMIN deletes a single child test (c_ids[0])
        r_child = self.client.delete(f"/api/v1/samples/{c_ids[0]}", headers=_auth(self.sysadmin))
        self.assertEqual(r_child.status_code, 200, r_child.text)
        self.db.expire_all()
        self.assertIsNone(self.db.get(SampleRecord, c_ids[0]))
        self.assertIsNotNone(self.db.get(SampleRecord, p_id))
        self.assertIsNotNone(self.db.get(SampleRecord, c_ids[1]))
        self.assertIsNotNone(self.db.get(SampleRecord, c_ids[2]))

        child_audit = (
            self.db.query(AuditLog)
            .filter(AuditLog.action == "DELETE_SAMPLE", AuditLog.entity_id == c_ids[0])
            .first()
        )
        self.assertIsNotNone(child_audit)
        self.assertEqual(child_audit.request_code, "TLP2026-DEL1")

        # 2. SYSADMIN deletes parent -> cascades remaining 2 children + linked Study, with AuditLogs and 0 ORM_DELETE
        r_parent = self.client.delete(f"/api/v1/samples/{p_id}", headers=_auth(self.sysadmin))
        self.assertEqual(r_parent.status_code, 200, r_parent.text)
        body = r_parent.json()
        self.assertEqual(body["deleted_children_count"], 2)
        self.assertGreaterEqual(body["deleted_studies_count"], 1)

        self.db.expire_all()
        self.assertIsNone(self.db.get(SampleRecord, p_id))
        self.assertIsNone(self.db.get(SampleRecord, c_ids[1]))
        self.assertIsNone(self.db.get(SampleRecord, c_ids[2]))
        self.assertIsNone(self.db.get(Study, st_id))

        parent_audit = (
            self.db.query(AuditLog)
            .filter(AuditLog.action == "DELETE_SAMPLE", AuditLog.entity_id == p_id)
            .first()
        )
        self.assertIsNotNone(parent_audit)
        self.assertEqual((parent_audit.old_values or {}).get("deleted_children_count"), 2)
        self.assertEqual(
            self.db.query(AuditLog)
            .filter(AuditLog.action == "ORM_DELETE", AuditLog.entity_name == "SampleRecord")
            .count(),
            0,
        )

        # 3. SYSADMIN bulk-delete also cascades multi-test parents cleanly
        p2, c2 = self._seed_multitest_request(
            "TLP2026-DEL2",
            [("Test 1", None), ("Test 2", "GLP2026-DEL-B2")],
        )
        p2_id = p2.id
        c2_ids = [c.id for c in c2]
        r_bulk = self.client.post(
            "/api/v1/samples/bulk-delete",
            headers=_auth(self.sysadmin),
            json={"sample_ids": [p2_id]},
        )
        self.assertEqual(r_bulk.status_code, 200, r_bulk.text)
        self.assertEqual(r_bulk.json()["deleted_count"], 1)
        self.assertEqual(r_bulk.json()["deleted_children_count"], 2)
        self.db.expire_all()
        self.assertIsNone(self.db.get(SampleRecord, p2_id))
        self.assertIsNone(self.db.get(SampleRecord, c2_ids[0]))
        self.assertIsNone(self.db.get(SampleRecord, c2_ids[1]))

    def test_02_quotation_ocr_en_and_tr_and_auto_child_subrows(self):
        # 1. Real English Price Offer PDF (if present on Desktop)
        if REAL_QUOTE_PDF.is_file():
            pdf_bytes = REAL_QUOTE_PDF.read_bytes()
            res = self.client.post(
                "/api/v1/samples/draft-documents",
                headers=_auth(self.sales),
                data={"run_ocr": "true", "doc_role": "quote_pdf"},
                files=[("files", (REAL_QUOTE_PDF.name, pdf_bytes, "application/pdf"))],
            )
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            sf = body["suggested_fields"]
            self.assertEqual(sf["quote_no"], "T26019599IT")
            self.assertEqual(sf["quote_date"], "2026-12-14")
            self.assertEqual(sf["sales_manager"], "İlknur TOKLU")
            self.assertEqual(sf["sponsor_name"], "THEO MANUFACTURING BV")
            self.assertIn("SLEPERWEG 44", sf["sponsor_address"])
            self.assertEqual(sf["contacts"][0]["name"], "GRACE QUINLIVAN")
            self.assertEqual(sf["contacts"][0]["email"], "grace@mesitran.com")
            analyses = sf["quote_analyses"]
            self.assertEqual(len(analyses), 3)
            self.assertEqual(analyses[0], {"analysis": "Cytotoxicity Study", "method": "EN ISO 10993-5"})
            self.assertEqual(analyses[1], {"analysis": "Sensitization Test", "method": "EN ISO 10993-10"})
            self.assertEqual(analyses[2], {"analysis": "Skin Irritation Test", "method": "EN ISO 10993-23"})
            # Prices must NEVER appear in suggested fields
            serialized_sf = str(sf)
            for forbidden in ("1650", "7500", "3900", "13050", "13.050", "EUR"):
                self.assertNotIn(forbidden, serialized_sf)

            # Create sample with draft_token + editable quote_analyses -> auto-creates 3 child sub-rows (NO confirm gate)
            cr = self.client.post(
                "/api/v1/samples",
                headers=_auth(self.sales),
                json={
                    "glp_type": "GLP",
                    "quote_no": sf["quote_no"],
                    "quote_date": sf["quote_date"],
                    "sales_manager": sf["sales_manager"],
                    "sponsor_name": sf["sponsor_name"],
                    "sponsor_address": sf["sponsor_address"],
                    "contacts": sf["contacts"],
                    "quote_analyses": analyses,
                    "draft_token": body["draft_token"],
                },
            )
            self.assertEqual(cr.status_code, 201, cr.text)
            created = cr.json()
            self.assertEqual(created["sponsor_name"], "THEO MANUFACTURING BV")
            self.assertIn("SLEPERWEG 44", created["sponsor_address"])
            self.assertEqual(created["contacts"][0]["email"], "grace@mesitran.com")
            self.assertEqual(len(created["test_records"]), 3)
            self.assertTrue(created["request_only"])
            self.assertIsNone(created.get("requested_tests_confirmation_token"))

            # Step 02 OCR docs list must NOT show the Step 01 quotation PDF
            sops = self.client.get(f"/api/v1/samples/{created['id']}/sales-ops", headers=_auth(self.sales))
            self.assertEqual(sops.status_code, 200)
            self.assertEqual(sops.json()["ocr_documents"], [])

        # 2. Turkish Price Offer PDF
        tr_bytes = _build_turkish_quote_pdf()
        res_tr = self.client.post(
            "/api/v1/samples/draft-documents",
            headers=_auth(self.sales),
            data={"run_ocr": "true", "doc_role": "quote_pdf"},
            files=[("files", ("T26020001TR - Anadolu Medikal.pdf", tr_bytes, "application/pdf"))],
        )
        self.assertEqual(res_tr.status_code, 200, res_tr.text)
        sf_tr = res_tr.json()["suggested_fields"]
        self.assertEqual(sf_tr["quote_no"], "T26020001TR")
        self.assertEqual(sf_tr["quote_date"], "2026-12-17")
        self.assertEqual(sf_tr["sales_manager"], "Büşra Nur Aksan")
        self.assertEqual(sf_tr["sponsor_name"], "Anadolu Medikal A.Ş.")
        self.assertIn("İkitelli OSB", sf_tr["sponsor_address"])
        self.assertEqual(sf_tr["contacts"][0]["name"], "Ahmet Yılmaz")
        self.assertEqual(sf_tr["contacts"][0]["phone"], "+90 212 555 00 11")
        self.assertEqual(sf_tr["contacts"][0]["email"], "ahmet@anadolu.com")
        self.assertEqual(len(sf_tr["quote_analyses"]), 2)
        self.assertEqual(sf_tr["quote_analyses"][0], {"analysis": "Sitotoksisite Testi", "method": "EN ISO 10993-5"})
        self.assertEqual(sf_tr["quote_analyses"][1], {"analysis": "Akut Sistemik Toksisite", "method": "EN ISO 10993-11"})
        for forbidden in ("1200", "3400", "4.600", "EUR"):
            self.assertNotIn(forbidden, str(sf_tr))

    def test_03_sds_exclusion_and_smart_tiis_coa_conflict_detection(self):
        from app.services import document_parser as dp

        sample = SampleRecord(
            study_code="TLP2026-CONF1",
            intake_request_code="TLP2026-CONF1",
            glp_type="GLP",
            workflow={},
        )
        self.db.add(sample)
        self.db.flush()

        # 1. SDS doc (even legacy ones previously saved as OTHER) must NOT trigger batch-date or short/long name conflicts
        sds_doc = Document(
            original_filename="Aseptoderm CHG Coloured SDS_TR_072026 (1).pdf",
            stored_filename="sds1.pdf",
            content_type="application/pdf",
            size_bytes=100,
            sha256="1" * 64,
            dossier_key="TLP2026-CONF1",
            doc_category="OTHER",
            status="PARSED",
            extracted_data={
                "doc_category": "OTHER",
                "test_item_name": "Aseptoderm %2 CHG Coloured",
                "manufacture_date": "2021-08-02",
            },
        )
        tiis_doc = Document(
            original_filename="FM.076 Test Maddesi Bilgi Sayfası (TIIS) _ Dr. Schumacher (5).pdf",
            stored_filename="tiis1.pdf",
            content_type="application/pdf",
            size_bytes=100,
            sha256="2" * 64,
            dossier_key="TLP2026-CONF1",
            doc_category="TIIS_FORM",
            status="PARSED",
            extracted_data={
                "doc_category": "TIIS_FORM",
                "test_item_name": "Aseptoderm %2 CHG Coloured Alkol Bazlı Renkli Hijyenik El Ovalama ve Cilt Dezenfektanı",
                "manufacture_date": "2026-12",
                "lot_no": "1231898",
            },
        )
        conflicts_sds = detect_document_conflicts(self.db, sample, dossier_docs=[tiis_doc, sds_doc])
        self.assertEqual(conflicts_sds, [])

        # 2. Short vs long test_item_name even between TIIS and CoA is compatible (no false conflict),
        #    while REAL lot_no & manufacture_date mismatch between TIIS and CoA MUST be detected!
        coa_doc = Document(
            original_filename="CoA_Aseptoderm_1230050.pdf",
            stored_filename="coa1.pdf",
            content_type="application/pdf",
            size_bytes=100,
            sha256="3" * 64,
            dossier_key="TLP2026-CONF1",
            doc_category="COA_CERTIFICATE",
            status="PARSED",
            extracted_data={
                "doc_category": "COA_CERTIFICATE",
                "test_item_name": "Aseptoderm %2 CHG Coloured",
                "manufacture_date": "2025-05",
                "lot_no": "1230050",
            },
        )
        conflicts_coa = detect_document_conflicts(self.db, sample, dossier_docs=[tiis_doc, coa_doc])
        conflict_fields = {c["field"] for c in conflicts_coa}
        self.assertNotIn("test_item_name", conflict_fields)
        self.assertIn("lot_no", conflict_fields)
        self.assertIn("manufacture_date", conflict_fields)

        # 3. Real SDS PDF detector recognizes SDS_MSDS and scrubs preparation date from manufacture_date
        if REAL_SDS_PDF.is_file():
            extracted = dp.extract_content(REAL_SDS_PDF.read_bytes(), REAL_SDS_PDF.name)
            self.assertTrue(dp._is_sds_msds_document(REAL_SDS_PDF.name, extracted.text))

        # 4. Critical #4: TIIS form mentioning "Güvenlik Bilgi Formu" / "Safety Data Sheet" in checklist
        #    must NEVER be misclassified as SDS_MSDS!
        tiis_with_checklist = (
            "FM.076 Test Maddesi Bilgi Sayfası\n"
            "Ekli Belgeler: [x] Analiz Sertifikası [x] Güvenlik Bilgi Formu (SDS / Safety Data Sheet)\n"
            "Lot No: BATCH-99\n"
        )
        self.assertFalse(dp._is_sds_msds_document("FM.076_TIIS_Checklist.pdf", tiis_with_checklist))
        self.assertFalse(dp._is_sds_msds_document("TIIS_with_MSDS.pdf", "Test Maddesi Bilgi Formu\nLot: 1"))

        # 5. Important #4: Real OCR field names (lot_batch_no, storage_conditions) detect TIIS <-> CoA conflicts,
        #    negation flips ("Alcohol 70% Gel" vs "Non-Alcohol 70% Gel") ARE flagged as conflicts,
        #    and aggregate_dossier skips legacy OTHER SDS documents for manufacture_date!
        tiis_ocr_keys = Document(
            original_filename="FM.076_TIIS_Batch.pdf",
            stored_filename="tiis_b.pdf",
            content_type="application/pdf",
            size_bytes=100,
            sha256="4" * 64,
            dossier_key="TLP2026-CONF1",
            doc_category="TIIS_FORM",
            status="PARSED",
            extracted_data={
                "doc_category": "TIIS_FORM",
                "test_item_name": "Alcohol 70% Gel",
                "lot_batch_no": "LOT-AAA",
                "storage_conditions": "2-8 C",
            },
        )
        coa_ocr_keys = Document(
            original_filename="CoA_Batch.pdf",
            stored_filename="coa_b.pdf",
            content_type="application/pdf",
            size_bytes=100,
            sha256="5" * 64,
            dossier_key="TLP2026-CONF1",
            doc_category="COA_CERTIFICATE",
            status="PARSED",
            extracted_data={
                "doc_category": "COA_CERTIFICATE",
                "test_item_name": "Non-Alcohol 70% Gel",
                "lot_batch_no": "LOT-BBB",
                "storage_conditions": "Oda Sıcaklığı",
            },
        )
        conflicts_ocr = detect_document_conflicts(self.db, sample, dossier_docs=[tiis_ocr_keys, coa_ocr_keys])
        ocr_fields = {c["field"] for c in conflicts_ocr}
        self.assertIn("lot_no", ocr_fields)
        self.assertIn("storage_condition", ocr_fields)
        self.assertIn("test_item_name", ocr_fields)

        agg = dp.aggregate_dossier([sds_doc, tiis_ocr_keys])
        self.assertIsNone(agg["merged_fields"].get("manufacture_date"))

    def test_04_orphan_document_cleanup_bulk_child_before_parent_and_parent_sync(self):
        """Review Critical #1, Critical #2 & Important #3 regressions under PRAGMA foreign_keys=ON."""
        from app.config import settings as app_settings

        Path(app_settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
        r_create = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sysadmin),
            json={
                "glp_type": "GLP",
                "sponsor_name": "Orphan Check Ltd",
                "quote_analyses": [
                    {"analysis": "Cytotoxicity Study", "method": "EN ISO 10993-5"},
                    {"analysis": "Sensitization Test", "method": "EN ISO 10993-10"},
                ],
            },
        )
        self.assertEqual(r_create.status_code, 201, r_create.text)
        parent = r_create.json()
        p_id = parent["id"]
        p_code = parent["study_code"]
        c_ids = [t["id"] for t in parent["test_records"]]
        self.assertEqual(len(c_ids), 2)

        # Attach a Document directly to parent's TLP dossier (unplanned sample -> no Study)
        orphan_file = Path(app_settings.UPLOAD_DIR) / "orphan_quote_check.pdf"
        orphan_file.write_bytes(b"%PDF-1.4 dummy")
        doc = Document(
            original_filename="OrphanQuote.pdf",
            stored_filename="orphan_quote_check.pdf",
            content_type="application/pdf",
            size_bytes=14,
            sha256="9" * 64,
            dossier_key=p_code,
            primary_study_code=p_code,
            doc_category="PRICE_OFFER",
            status="PARSED",
            extracted_data={"doc_category": "PRICE_OFFER", "quote_no": "Q-ORPHAN"},
        )
        self.db.add(doc)
        self.db.commit()

        # Single child delete syncs parent.requested_analysis cleanly
        r_del_c0 = self.client.delete(
            f"/api/v1/samples/{c_ids[0]}?cascade_study=true",
            headers=_auth(self.sysadmin),
        )
        self.assertEqual(r_del_c0.status_code, 200, r_del_c0.text)
        self.db.expire_all()
        parent_after = self.db.get(SampleRecord, p_id)
        self.assertNotIn("Cytotoxicity", parent_after.requested_analysis or "")
        self.assertIn("Sensitization", parent_after.requested_analysis or "")

        # Bulk delete with [remaining_child.id, parent.id] (child BEFORE parent!) under PRAGMA foreign_keys=ON
        r_bulk = self.client.post(
            "/api/v1/samples/bulk-delete",
            headers=_auth(self.sysadmin),
            json={"sample_ids": [c_ids[1], p_id], "cascade_study": True},
        )
        self.assertEqual(r_bulk.status_code, 200, r_bulk.text)
        bbody = r_bulk.json()
        self.assertEqual(bbody["deleted_ids"], [c_ids[1], p_id])
        self.assertEqual(bbody["deleted_child_ids"], [])
        # Zero orphaned Document rows or files remain for the deleted TLP code!
        self.db.expire_all()
        self.assertEqual(self.db.query(Document).filter(Document.dossier_key == p_code).count(), 0)
        self.assertFalse(orphan_file.exists())

        # Audit logs contain exactly ONE BULK_DELETE_SAMPLES row per deleted SampleRecord (no double-audit!)
        bulk_logs = (
            self.db.query(AuditLog)
            .filter(AuditLog.action == "BULK_DELETE_SAMPLES", AuditLog.entity_id.in_([c_ids[1], p_id]))
            .all()
        )
        self.assertEqual(len(bulk_logs), 2)

        # Next created request reuses p_code with ZERO inherited documents
        r_next = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sysadmin),
            json={"glp_type": "GLP", "sponsor_name": "Fresh Next Co"},
        )
        self.assertEqual(r_next.status_code, 201, r_next.text)
        self.assertEqual(r_next.json()["study_code"], p_code)
        self.assertEqual(self.db.query(Document).filter(Document.dossier_key == p_code).count(), 0)

    def test_05_quote_parser_hardening_and_en_iso_tiis_reconciliation(self):
        """Review Critical #3, Important #1 & Important #2 regressions."""
        from app.services import document_parser as dp
        from app.services import sample_requested_tests as srt
        from app.services import test_catalog_matcher as tcm

        # 1. Grouped prices (1.200,00 / 3,400.00), colon-less Total/KDV, populated Sample Name,
        #    standalone ":" on Customer Address, empty Yetkili before Telefon, and standalone Tel
        tricky_quote = "\n".join([
            "PRICE OFFER FORM",
            "Offer No / Date / Rev. : T26099001EN / 16.12.2026 / 0",
            "Bidder : İlknur TOKLU",
            "CUSTOMER INFORMATION",
            "Customer Name : ACME MEDTECH BV",
            "Customer",
            "Address",
            ":",
            "MAIN STREET 10",
            "AMSTERDAM NL",
            "Yetkili :",
            "Tel",
            ": +31 20 555 0101",
            "E-Mail : qa@acmemedtech.eu",
            "ANALYSIS AND PRICE INFORMATION",
            "Sample Name",
            "Requested Analysis",
            "Analysis Method",
            "Quantity",
            "Discounted Total Price",
            "Hydrogel X",
            "Cytotoxicity Study",
            "EN ISO 10993-5",
            "1",
            "1.200,00",
            "3,400.00",
            "Total",
            "4.600,00",
            "KDV",
            "20%",
        ])
        parsed = dp._parse_price_offer_text(tricky_quote)
        self.assertEqual(parsed["quote_no"], "T26099001EN")
        self.assertEqual(parsed["sponsor_address"], "MAIN STREET 10 AMSTERDAM NL")
        self.assertIsNone(parsed["customer_authorized"])
        self.assertEqual(parsed["customer_phone"], "+31 20 555 0101")
        self.assertEqual(parsed["customer_email"], "qa@acmemedtech.eu")
        # ONLY the real analysis row — zero "Hydrogel X", zero "1.200,00", zero "Total", zero "KDV"!
        self.assertEqual(
            parsed["quote_analyses"],
            [{"analysis": "Cytotoxicity Study", "method": "EN ISO 10993-5"}],
        )

        # 2. Important #1: Quote "EN ISO 10993-5" and TIIS "ISO 10993-5" share identical test_identity,
        #    preventing duplicate child sub-rows when TIIS is uploaded after Quote creation!
        q_row = tcm.enrich_requested_test({"name": "Cytotoxicity Study", "standard": "EN ISO 10993-5", "mark_status": "CHECKED"})
        t_row = tcm.enrich_requested_test({"name": "In Vitro Sitotoksisite", "standard": "ISO 10993-5", "mark_status": "CHECKED"})
        self.assertEqual(srt.test_identity(q_row), srt.test_identity(t_row))

        # Verify end-to-end: Quote auto-creates 2 children ("EN ISO 10993-5", "EN ISO 10993-10"),
        # then TIIS uploads the same 2 tests ("ISO 10993-5", "ISO 10993-10") -> NO confirmation needed / NO duplicates!
        r_q = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={
                "glp_type": "GLP",
                "sponsor_name": "Reconcile Med",
                "quote_analyses": [
                    {"analysis": "Cytotoxicity Study", "method": "EN ISO 10993-5"},
                    {"analysis": "Sensitization Test", "method": "EN ISO 10993-10"},
                ],
            },
        )
        self.assertEqual(r_q.status_code, 201, r_q.text)
        p_data = r_q.json()
        self.assertEqual(len(p_data["test_records"]), 2)
        self.db.add(
            Document(
                original_filename="FM.075_TIIS_Reconcile.pdf",
                stored_filename="tiis_rec.pdf",
                content_type="application/pdf",
                size_bytes=50,
                sha256="8" * 64,
                dossier_key=p_data["study_code"],
                doc_category="TIIS_FORM",
                status="PARSED",
                extracted_data={
                    "doc_category": "TIIS_FORM",
                    "requested_tests": [
                        {"name": "İn Vitro Sitotoksisite", "standard": "ISO 10993-5", "mark_status": "CHECKED"},
                        {"name": "Sensitizasyon Testi", "standard": "ISO 10993-10", "mark_status": "CHECKED"},
                    ],
                },
            )
        )
        self.db.commit()
        r_get = self.client.get(f"/api/v1/samples/{p_data['id']}", headers=_auth(self.sales))
        self.assertEqual(r_get.status_code, 200, r_get.text)
        body_get = r_get.json()
        self.assertFalse(body_get.get("requested_tests_needs_confirmation"))
        self.assertEqual(len(body_get["test_records"]), 2)

    def test_06_turkish_wrapped_price_header_does_not_leak_or_truncate_analyses(self):
        """Regression for Turkish İLU.SÇP.16.F.04 quote layout where wrapped header
        ('İstenen Analizler' + 'İndirimli' + 'Toplam Fiyat') and 'Firma Adresi' caused
        header tokens to leak into quote_analyses and truncated actual test rows."""
        from app.services import document_parser as dp

        sample_tr_text = """--- Sayfa 1 ---
FİYAT TEKLİF FORMU
  Firma Adı
: ÖRNEK KİMYA SANAYİ VE TİC A.Ş.
  Firma Adresi
: ORGANİZE SANAYİ BÖLGESİ 5. YOL NO:42, İZMİR
  Yetkili
: Deniz Kaya
 Telefon
: 0232 000 00 00
 E-Posta : deniz@ornek.com
  Teklif No / Tarih / Rev.
: T26018999ED / 17.11.2026 / 0
 Sayfa
:
1/2
  Teklif Veren
:Esra DOĞAN
FİRMA BİLGİLERİ
ANALİZ ve FİYAT BİLGİLERİ
Numune Adı
İstenen Analizler
Analiz Metodu
Adet
İndirimli
Toplam Fiyat
*Deri İrritasyon Testi - In Vivo OECD 404
EN ISO 10993-23
1
65.000,00 TL
Analiz Süresi:
0
İş günü
Numune Miktarı:
65.000,00TL
İndirimli Genel Toplam:
65.000,00 TL
Dokuman No: İLU.SÇP.16.F.04 Yayın Tarihi: 09.12.2022

--- Sayfa 2 ---
TEKLİF / SÖZLEŞME ŞARTLARI
1. Fiyatlarımıza %20 KDV dahil değildir.
2. Bu sözleşme/teklif teklif tarihindeki Euro kurunun %15 artmaması koşuluyla 17.12.2026 tarihine kadar geçerlidir.
"""
        parsed = dp._parse_price_offer_text(sample_tr_text)
        self.assertEqual(parsed["quote_no"], "T26018999ED")
        self.assertEqual(parsed["quote_date"], "2026-11-17")
        self.assertEqual(parsed["quote_valid_until"], "2026-12-17")
        self.assertEqual(parsed["sales_manager"], "Esra DOĞAN")
        self.assertEqual(parsed["sponsor_name"], "ÖRNEK KİMYA SANAYİ VE TİC A.Ş.")
        self.assertEqual(parsed["sponsor_address"], "ORGANİZE SANAYİ BÖLGESİ 5. YOL NO:42, İZMİR")
        self.assertEqual(
            parsed["quote_analyses"],
            [{"analysis": "Deri İrritasyon Testi - In Vivo OECD 404", "method": "EN ISO 10993-23"}],
        )
        # Ensure wrapped headers or prices NEVER leak
        for item in parsed["quote_analyses"]:
            low = item["analysis"].lower()
            self.assertNotIn("istenen analiz", low)
            self.assertNotIn("indirimli", low)
            self.assertNotIn("toplam fiyat", low)
            self.assertNotIn("65.000", low)

        # Also verify 3-line wrapped "İndirimli / Toplam / Fiyat" header + post-row "Toplam" footer stop
        sample_tr_3line = """ANALİZ ve FİYAT BİLGİLERİ
Numune Adı
İstenen Analizler
Analiz Metodu
Adet
İndirimli
Toplam
Fiyat
*Akut Sistemik Toksisite Testi
EN ISO 10993-11
1
45.000,00 TL
Toplam
45.000,00 TL
Sonradan Gelen Metin
"""
        parsed_3 = dp._parse_price_offer_text(sample_tr_3line)
        self.assertEqual(
            parsed_3["quote_analyses"],
            [{"analysis": "Akut Sistemik Toksisite Testi", "method": "EN ISO 10993-11"}],
        )


if __name__ == "__main__":
    unittest.main()
