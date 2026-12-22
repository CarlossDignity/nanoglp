"""End-to-end TDD suite for GLP Satış ve Operasyon İş Akışı (Rev.01).

Covers:
1. New roles (SALES_SUPPORT, GLP_LAB_MANAGER, GLPTOTLP) & PLANNING_COORDINATOR samples:WRITE migration.
2. Strict TLP / GLP code RBAC isolation: ONLY GLPTOTLP + SYSADMIN (PLANNING_COORDINATOR without GLPTOTLP -> 403).
3. Step 01 non-OCR Quote PDF / Customer Approval / Sample Photo upload vs Step 02 OCR autofill.
4. Strict sequential gates (01 -> 02 -> 03(⇄02) -> 04(Istanbul gate) -> 05 -> 06(FM.060 DOCX) -> 07 -> 08 -> 08A -> 09(2 distinct users) -> 10).
5. Step 08A & early cancellation locking Steps 09, 10, and /planning (HTTP 409).
6. Real FM.060 Sponsor Agreement DOCX verification (merged cells, quote_no/quote_date, zero T26004641IT/04.03.2026 leakage).
7. complete_study automatically recording completion date onto SampleRecord.experiment_end_date.
8. Legacy record non-breakage.
"""

import atexit
from datetime import date, timedelta
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

_TMP = tempfile.TemporaryDirectory(prefix="nanoglp_sales_ops_rev01_", ignore_cleanup_errors=True)
atexit.register(lambda: _TMP.cleanup())
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP.name).as_posix()}/rev01.db"
os.environ["UPLOAD_DIR"] = f"{Path(_TMP.name).as_posix()}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
import pymupdf

from app.database import Base, SessionLocal, engine
from app.main import _initialize_database, app
from app.models.role_permission import RolePermission, ensure_default_role_permissions, apply_sales_ops_role_update
from app.models.sample import SampleRecord
from app.models.study import Study, StudyStatus
from app.models.user import User, UserRole, UserRoleMembership
from app.seed import seed_default_equipment
from app.services import acute_study as ac_svc
from app.services import document_parser
from app.services.scheduling_engine import schedule_new_study
from app.utils.facility_time import facility_today
from app.utils.security import create_access_token, get_password_hash


def _auth(user: User) -> dict[str, str]:
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": role_val})
    return {"Authorization": f"Bearer {token}"}


def _make_pdf(text: str) -> bytes:
    with pymupdf.open() as doc:
        p = doc.new_page()
        p.insert_text((50, 72), text)
        return doc.tobytes()


# Minimal valid 1x1 PNG
VALID_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


class SalesOpsWorkflowRev01Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        engine.dispose()

    def setUp(self):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        self.db = SessionLocal()
        ensure_default_role_permissions(self.db)
        apply_sales_ops_role_update(self.db)
        seed_default_equipment(self.db)

        def mk(username: str, full_name: str, roles: list[str]) -> User:
            u = User(
                username=username,
                full_name=full_name,
                email=f"{username}@nanolab.com.tr",
                hashed_password=get_password_hash("Test1234!"),
                role=roles[0],
                is_active=True,
            )
            self.db.add(u)
            self.db.flush()
            for extra in roles[1:]:
                self.db.add(UserRoleMembership(user_id=u.id, role_code=extra))
            self.db.flush()
            return u

        self.admin = mk("sysadmin_r1", "Sistem Yöneticisi", [UserRole.SYSADMIN.value])
        self.sales = mk("sales_r1", "İlknur Satış", ["SALES"])
        self.support = mk("support_r1", "Sude Satış Destek", ["SALES_SUPPORT"])
        self.tby = mk("tby_r1", "Test Birim Yöneticisi", [UserRole.PLANNING_COORDINATOR.value])
        self.lab_mgr = mk("labmgr_r1", "Emine Lab Müdürü", ["GLP_LAB_MANAGER"])
        self.trm = mk("trm_r1", "Koray Numune Kabul", ["TRM_KABUL"])
        self.umut_code = mk("umut_r1", "Umut Kod Yetkili", ["GLPTOTLP"])
        self.dual_09 = mk("dual_r1", "Çift Rol Yetkili", ["TRM_KABUL", UserRole.PLANNING_COORDINATOR.value])
        self.sd = mk("sd_r1", "Ezgi ÇY", [UserRole.STUDY_DIRECTOR.value])
        self.qa = mk("qa_r1", "Selin QA", [UserRole.QA.value])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_01_role_catalog_and_glptotlp_code_isolation(self):
        # Verify all 3 new roles exist and PLANNING_COORDINATOR has samples:WRITE
        roles = {r.role_code: r for r in self.db.query(RolePermission).all()}
        for code in ("SALES_SUPPORT", "GLP_LAB_MANAGER", "GLPTOTLP"):
            self.assertIn(code, roles)
            self.assertEqual(roles[code].screen_permissions["samples"], "WRITE")
        self.assertEqual(roles["PLANNING_COORDINATOR"].screen_permissions["samples"], "WRITE")
        self.assertEqual(roles["SALES"].role_label, "Satış Sorumlusu")

        # Create a sample as SALES
        s = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={
                "glp_type": "GLP",
                "sponsor_name": "Ege Biyo",
                "billing_company": "Ege Biyo A.Ş.",
                "requested_analysis": "Akut Sistemik Toksisite — ISO 10993-11",
                "test_item_name": "Kateter A",
            },
        )
        self.assertEqual(s.status_code, 201, s.text)
        sid = s.json()["id"]

        # PLANNING_COORDINATOR WITHOUT GLPTOTLP MUST get 403 on study-code and request-code!
        for actor in (self.tby, self.sales, self.support, self.lab_mgr, self.trm):
            r1 = self.client.put(f"/api/v1/samples/{sid}/study-code", headers=_auth(actor), json={"study_code": "GLP2026-X1"})
            self.assertEqual(r1.status_code, 403, f"{actor.username} should get 403 on study-code")
            r2 = self.client.put(f"/api/v1/samples/{sid}/request-code", headers=_auth(actor), json={"request_code": "TLP2026-999"})
            self.assertEqual(r2.status_code, 403, f"{actor.username} should get 403 on request-code")

        # User WITH GLPTOTLP (Umut) succeeds on both!
        ok_req = self.client.put(f"/api/v1/samples/{sid}/request-code", headers=_auth(self.umut_code), json={"request_code": "TLP2026-777"})
        self.assertEqual(ok_req.status_code, 200, ok_req.text)
        self.assertEqual(ok_req.json()["request_code"], "TLP2026-777")
        ok_study = self.client.put(f"/api/v1/samples/{sid}/study-code", headers=_auth(self.umut_code), json={"study_code": "GLP2026-UMUT-01"})
        self.assertEqual(ok_study.status_code, 200, ok_study.text)
        self.assertEqual(ok_study.json()["official_study_code"], "GLP2026-UMUT-01")

        # SYSADMIN ALSO succeeds on both!
        ok_adm = self.client.put(f"/api/v1/samples/{sid}/study-code", headers=_auth(self.admin), json={"study_code": "GLP2026-ADM-01"})
        self.assertEqual(ok_adm.status_code, 200, ok_adm.text)

    def test_02_full_sequential_01_to_10_flow_gates_ocr_fm060_and_dual_approval(self):
        # Step 01 intake: upload quote_pdf, customer_approval, sample_photos WITHOUT running OCR!
        with patch.object(document_parser, "parse_document", side_effect=AssertionError("OCR MUST NOT run in Step 01!")):
            d1 = self.client.post(
                "/api/v1/samples/draft-documents",
                headers=_auth(self.sales),
                data={"run_ocr": "false", "doc_role": "quote_pdf"},
                files={"files": ("Teklif_T26_DEMO_77.pdf", io.BytesIO(_make_pdf("Teklif T26-DEMO-77")), "application/pdf")},
            )
            self.assertEqual(d1.status_code, 200, d1.text)
            token = d1.json()["draft_token"]

            d2 = self.client.post(
                "/api/v1/samples/draft-documents",
                headers=_auth(self.sales),
                data={"draft_token": token, "run_ocr": "false", "doc_role": "customer_approval"},
                files={"files": ("Musteri_Onay_Mail.png", io.BytesIO(VALID_PNG), "image/png")},
            )
            self.assertEqual(d2.status_code, 200, d2.text)

            created = self.client.post(
                "/api/v1/samples",
                headers=_auth(self.sales),
                json={
                    "glp_type": "GLP",
                    "billing_company": "Kuzey Medikal Finans Ltd.",
                    "quote_no": "T26-DEMO-77",
                    "quote_date": "2026-12-10",
                    "draft_token": token,
                },
            )
            self.assertEqual(created.status_code, 201, created.text)
            sid = created.json()["id"]

        # Step 01 auto-completes with ONLY glp_type + quote_pdf + customer_approval (TIIS fields filled in Step 02!)
        st = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=_auth(self.sales)).json()
        by_key = {s["key"]: s for s in st["steps"]}
        self.assertEqual([s["key"] for s in st["steps"]], ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10"])
        self.assertTrue(by_key["01"]["done"])
        self.assertEqual(st["current_step"], "02")
        self.assertTrue(by_key["03"]["locked"])
        # 08A was removed -> 404
        gone_08a = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/08A",
            headers=_auth(self.support),
            json={"revision": st["revision"], "cancelled": False},
        )
        self.assertEqual(gone_08a.status_code, 404, gone_08a.text)
        # Uploading sample_photos on Step 01 is rejected (404) because sample photos belong to Step 04 post-Istanbul arrival
        bad_photo_01 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/01/files/sample_photos",
            headers=_auth(self.sales),
            data={"revision": str(st["revision"])},
            files={"file": ("premature.png", io.BytesIO(VALID_PNG), "image/png")},
        )
        self.assertEqual(bad_photo_01.status_code, 404, bad_photo_01.text)

        # Direct jump to Step 03 before Step 02 completes -> MUST fail 409!
        jump03 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/03",
            headers=_auth(self.tby),
            json={"revision": st["revision"], "decision": "APPROVE", "area_calculation": "100 cm2", "required_quantity": "20 adet"},
        )
        self.assertEqual(jump03.status_code, 409, jump03.text)

        # Step 02: Upload TIIS/CoA PDF WITH OCR -> fills Sponsor, Test Item, Requested Analysis, Contacts & TRM fields automatically!
        fake_tiis = {
            "extraction_method": "VISION_OCR_MOCK",
            "doc_category": "TIIS_FORM",
            "doc_category_label": "Numune Bilgi Formu (TIIS)",
            "sponsor_name": "Kuzey Medikal A.Ş.",
            "test_item_name": "Steril Kateter Pro",
            "sponsor_contact": "Dr. Deniz Kaya <deniz@kuzeymed.com.tr>",
            "lot_batch_no": "LOT-2026-PRO",
            "manufacture_date": "01.10.2026",
            "expiry_date": "01.10.2029",
            "storage_conditions": "Oda Sıcaklığı (15-25°C)",
            "requested_tests": [
                {"name": "Akut Sistemik Toksisite", "standard": "ISO 10993-11", "mark_status": "CHECKED", "source_page": 2}
            ],
        }
        with patch.object(document_parser, "parse_document", return_value=fake_tiis):
            up02 = self.client.post(
                f"/api/v1/samples/{sid}/documents?step_key=02",
                headers=_auth(self.sales),
                files={"files": ("TIIS_Kateter.pdf", io.BytesIO(_make_pdf("TIIS")), "application/pdf")},
            )
        self.assertEqual(up02.status_code, 200, up02.text)
        self.assertEqual(up02.json()["sample"]["lot_no"], "LOT-2026-PRO")
        self.assertEqual(up02.json()["sample"]["sponsor_name"], "Kuzey Medikal A.Ş.")
        self.assertEqual(up02.json()["sample"]["test_item_name"], "Steril Kateter Pro")
        self.assertIn("Akut Sistemik Toksisite", up02.json()["sample"]["requested_analysis"])
        self.assertEqual(up02.json()["sample"]["contacts"], [{"name": "Dr. Deniz Kaya", "email": "deniz@kuzeymed.com.tr"}])

        # Complete Step 02 (and verify Sales can refine TIIS fields in Step 02)
        st = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=_auth(self.sales)).json()
        s02 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/02",
            headers=_auth(self.sales),
            json={
                "revision": st["revision"],
                "requested_analysis": "Akut Sistemik Toksisite Testi — ISO 10993-11",
                "supporting_note": "TIIS + MSDS yüklendi",
                "complete": True,
            },
        )
        self.assertEqual(s02.status_code, 200, s02.text)
        rev = s02.json()["revision"]

        # Step 03: Reject back to Step 02 (requires reason), verify Step 02 reopens & Step 04 stays locked!
        rej_no_reason = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/03",
            headers=_auth(self.tby),
            json={"revision": rev, "decision": "REJECT", "reason": ""},
        )
        self.assertEqual(rej_no_reason.status_code, 422)
        rej = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/03",
            headers=_auth(self.tby),
            json={"revision": rev, "decision": "REJECT", "reason": "MSDS sayfası eksik, tekrar yükleyin"},
        )
        self.assertEqual(rej.status_code, 200, rej.text)
        by_key = {s["key"]: s for s in rej.json()["steps"]}
        self.assertEqual(by_key["02"]["status"], "returned")
        self.assertFalse(by_key["02"]["done"])
        self.assertTrue(by_key["04"]["locked"])
        rev = rej.json()["revision"]

        # Resubmit Step 02 -> Approve Step 03 with area_calculation + required_quantity
        resub = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/02",
            headers=_auth(self.sales),
            json={"revision": rev, "supporting_note": "Eksik MSDS eklendi", "complete": True},
        )
        self.assertEqual(resub.status_code, 200, resub.text)
        rev = resub.json()["revision"]

        app03 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/03",
            headers=_auth(self.tby),
            json={
                "revision": rev,
                "decision": "APPROVE",
                "area_calculation": "120 cm² (6 cm²/mL)",
                "required_quantity": "24 adet (yedek dahil)",
            },
        )
        self.assertEqual(app03.status_code, 200, app03.text)
        rev = app03.json()["revision"]

        # Step 04: arrived_istanbul = False MUST keep Step 05 LOCKED (409)!
        s04_no = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/04",
            headers=_auth(self.support),
            json={
                "revision": rev,
                "payment_status": "Ön ödeme alındı",
                "payment_amount": "5640",
                "payment_currency": "EUR",
                "arrived_istanbul": False,
            },
        )
        self.assertEqual(s04_no.status_code, 200, s04_no.text)
        by_key = {s["key"]: s for s in s04_no.json()["steps"]}
        self.assertEqual(by_key["04"]["status"], "waiting_istanbul")
        self.assertFalse(by_key["04"]["done"])
        self.assertTrue(by_key["05"]["locked"])
        rev = s04_no.json()["revision"]

        blocked05 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=_auth(self.lab_mgr),
            json={"revision": rev, "analysis_start_date": "2027-01-05", "analysis_end_date": "2027-01-13"},
        )
        self.assertEqual(blocked05.status_code, 409, blocked05.text)

        # Sample photo upload BEFORE Istanbul arrival MUST fail 409!
        photo_before = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/04/files/sample_photos",
            headers=_auth(self.support),
            data={"revision": str(rev)},
            files={"file": ("early.png", io.BytesIO(VALID_PNG), "image/png")},
        )
        self.assertEqual(photo_before.status_code, 409, photo_before.text)

        # Now mark arrived_istanbul = True -> unlocks Step 05 & enables sample photo upload in Step 04!
        s04_yes = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/04",
            headers=_auth(self.support),
            json={
                "revision": rev,
                "payment_status": "Ön ödeme alındı",
                "payment_amount": "5640",
                "payment_currency": "EUR",
                "arrived_istanbul": True,
                "istanbul_arrival_date": facility_today().isoformat(),
            },
        )
        self.assertEqual(s04_yes.status_code, 200, s04_yes.text)
        rev = s04_yes.json()["revision"]

        # Upload sample photo in Step 04 now that sample has arrived in Istanbul -> 200!
        photo_ok = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/04/files/sample_photos",
            headers=_auth(self.support),
            data={"revision": str(rev)},
            files={"file": ("Numune_Istanbul_1.png", io.BytesIO(VALID_PNG), "image/png")},
        )
        self.assertEqual(photo_ok.status_code, 200, photo_ok.text)
        self.assertEqual(len(photo_ok.json()["files"]["sample_photos"]), 1)
        rev = photo_ok.json()["revision"]

        # Step 05 (Rev.02): GLP_LAB_MANAGER assigns SD -> SD submits monthly period -> GLP_LAB_MANAGER approves!
        s05_a = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=_auth(self.lab_mgr),
            json={"revision": rev, "step05_action": "assign_sd", "target_sample_id": sid, "assigned_sd_id": self.sd.id},
        )
        self.assertEqual(s05_a.status_code, 200, s05_a.text)
        rev = s05_a.json()["revision"]
        s05_b = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=_auth(self.sd),
            json={"revision": rev, "step05_action": "submit_months", "target_sample_id": sid, "tentative_start_month": "2027-01", "tentative_end_month": "2027-02"},
        )
        self.assertEqual(s05_b.status_code, 200, s05_b.text)
        rev = s05_b.json()["revision"]
        s05 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=_auth(self.lab_mgr),
            json={"revision": rev, "step05_action": "approve", "target_sample_id": sid},
        )
        self.assertEqual(s05.status_code, 200, s05.text)
        d05 = next(s["data"] for s in s05.json()["steps"] if s["key"] == "05")
        self.assertEqual(d05["tentative_start_month"], "2027-01")
        self.assertEqual(d05["tentative_end_month"], "2027-02")
        rev = s05.json()["revision"]

        # Step 06: Generate real FM.060 Sponsor Agreement DOCX!
        defaults06 = next(s["data"]["fm060_defaults"] for s in s05.json()["steps"] if s["key"] == "06")
        self.assertEqual(defaults06["lot_no"], "LOT-2026-PRO")
        self.assertEqual(defaults06["required_quantity"], "24 adet (yedek dahil)")
        self.assertEqual(defaults06["quote_no"], "T26-DEMO-77")
        self.assertEqual(defaults06["quote_date"], "10.12.2026")
        defaults06.update({
            "sponsor_address": "Teknopark Cad. No:12, İzmir / Türkiye",
            "authorized_person": "Dr. Deniz Kaya",
            "phone": "+90 232 555 0101",
            "email": "deniz@kuzeymed.com.tr",
            "tax_office_no": "Bornova VD / 1234567890",
            "report_language": "Both Language",
            "planned_send_date": "20.12.2026",
        })
        gen06 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/06/generate-agreement",
            headers=_auth(self.support),
            json={"revision": rev, "fields": defaults06},
        )
        self.assertEqual(gen06.status_code, 200, gen06.text)
        rev = gen06.json()["revision"]

        dl06 = self.client.get(f"/api/v1/samples/{sid}/sales-ops/files/generated_agreement", headers=_auth(self.support))
        self.assertEqual(dl06.status_code, 200)
        doc = DocxDocument(io.BytesIO(dl06.content))
        full_txt = "\n".join(p.text for p in doc.paragraphs) + "\n" + "\n".join(
            c.text for t in doc.tables for r in t.rows for c in r.cells
        )
        for needle in (
            "Kuzey Medikal A.Ş.",
            "Teknopark Cad. No:12",
            "Dr. Deniz Kaya",
            "Bornova VD / 1234567890",
            "LOT-2026-PRO",
            "24 adet (yedek dahil)",
            "01.2027",
            "02.2027",
            "T26-DEMO-77",
            "10.12.2026",
            "Both English and Turkish",
            "TR38 0006 2001 1510 0006 2939 47",
        ):
            self.assertIn(needle, full_txt)
        for forbidden in ("T26004641IT", "04.03.2026", "{{QUOTE_NO}}", "{{QUOTE_DATE}}"):
            self.assertNotIn(forbidden, full_txt)

        # Step 07: Upload wet-signed Sponsor Agreement -> unlocks Step 08 (Dual Shipment Approval)!
        up07 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/07/files/signed_agreement",
            headers=_auth(self.support),
            data={"revision": str(rev)},
            files={"file": ("Imzali_FM060.pdf", io.BytesIO(_make_pdf("Signed FM060")), "application/pdf")},
        )
        self.assertEqual(up07.status_code, 200, up07.text)
        rev = up07.json()["revision"]

        # List API must now expose awaiting_shipment_approval=True for Step 08 bottleneck card
        listed_before_08 = self.client.get("/api/v1/samples", headers=_auth(self.support)).json()["items"]
        row_before_08 = next(x for x in listed_before_08 if x["id"] == sid)
        self.assertTrue(row_before_08["sales_ops_summary"]["awaiting_shipment_approval"])

        # Cargo photo BEFORE Step 08 Dual Shipment Approval MUST be rejected (409)!
        premature_cargo = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/09/files/shipment_photo",
            headers=_auth(self.support),
            data={"revision": str(rev)},
            files={"file": ("Kargo_Erken.png", io.BytesIO(VALID_PNG), "image/png")},
        )
        self.assertEqual(premature_cargo.status_code, 409, premature_cargo.text)

        # Step 08: Dual-role user approves `receiving` -> tries to also approve `tby` -> MUST fail 409!
        s08_1 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/08",
            headers=_auth(self.dual_09),
            json={"revision": rev, "approval_slot": "receiving"},
        )
        self.assertEqual(s08_1.status_code, 200, s08_1.text)
        rev = s08_1.json()["revision"]

        self_dual = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/08",
            headers=_auth(self.dual_09),
            json={"revision": rev, "approval_slot": "tby"},
        )
        self.assertEqual(self_dual.status_code, 409, self_dual.text)

        # Cargo photo (Step 09) still locked with only 1 of 2 approvals!
        premature09 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/09/files/shipment_photo_inside",
            headers=_auth(self.support),
            data={"revision": str(rev)},
            files={"file": ("Kargo_Yarim.png", io.BytesIO(VALID_PNG), "image/png")},
        )
        self.assertEqual(premature09.status_code, 409, premature09.text)

        # Distinct TBY user signs `tby` -> Step 08 completes -> unlocks Step 09 (Dual Cargo Photos + Edirne Receipt)!
        s08_2 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/08",
            headers=_auth(self.tby),
            json={"revision": rev, "approval_slot": "tby"},
        )
        self.assertEqual(s08_2.status_code, 200, s08_2.text)
        rev = s08_2.json()["revision"]

        # Step 09: Upload BOTH inside & outside cargo photos AFTER Dual Shipment Approval -> 200!
        up09_in = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/09/files/shipment_photo_inside",
            headers=_auth(self.support),
            data={"revision": str(rev)},
            files={"file": ("Kargo_Ic.png", io.BytesIO(VALID_PNG), "image/png")},
        )
        self.assertEqual(up09_in.status_code, 200, up09_in.text)
        rev = up09_in.json()["revision"]
        up09_out = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/09/files/shipment_photo_outside",
            headers=_auth(self.support),
            data={"revision": str(rev)},
            files={"file": ("Kargo_Dis.png", io.BytesIO(VALID_PNG), "image/png")},
        )
        self.assertEqual(up09_out.status_code, 200, up09_out.text)
        rev = up09_out.json()["revision"]

        # Edirne receipt by TRM in Step 09 (auto-dated to facility_today on Rev.02)
        ed = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/09",
            headers=_auth(self.trm),
            json={"revision": rev, "approval_slot": "edirne_receipt"},
        )
        self.assertEqual(ed.status_code, 200, ed.text)
        rev = ed.json()["revision"]

        # Step 10: Upload invoice + explicit payment_completed=True -> COMPLETED (10/10)!
        up10 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/10/files/invoice_file",
            headers=_auth(self.support),
            data={"revision": str(rev)},
            files={"file": ("Fatura_2026_77.pdf", io.BytesIO(_make_pdf("Invoice 77")), "application/pdf")},
        )
        self.assertEqual(up10.status_code, 200, up10.text)
        rev = up10.json()["revision"]

        done10 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/10",
            headers=_auth(self.support),
            json={"revision": rev, "payment_status": "Ödeme yapıldı.", "invoice_no": "FTR-2026-77", "final_payment_amount": "5640 EUR", "payment_completed": True},
        )
        self.assertEqual(done10.status_code, 200, done10.text)
        self.assertEqual(done10.json()["overall_status"], "COMPLETED")
        self.assertEqual(done10.json()["completed_steps"], 10)
        self.assertEqual(done10.json()["total_steps"], 10)

    def test_03_cancellation_blocks_downstream_and_planning_and_complete_study_syncs_end_date(self):
        # 1. Early cancel -> blocks Steps 09/10 and /planning/preview-schedule (409)
        s = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={
                "glp_type": "GLP",
                "sponsor_name": "İptal Firma",
                "billing_company": "İptal Firma",
                "requested_analysis": "Akut Sistemik Toksisite — ISO 10993-11",
                "test_item_name": "Test Ürün",
            },
        ).json()
        sid = s["id"]
        self.client.put(f"/api/v1/samples/{sid}/study-code", headers=_auth(self.umut_code), json={"study_code": "GLP2026-CANC-01"})
        st = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=_auth(self.support)).json()
        c_res = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/cancel",
            headers=_auth(self.support),
            json={"revision": st["revision"], "cancel_reason": "Sponsor çalışmadan vazgeçti"},
        )
        self.assertEqual(c_res.status_code, 200, c_res.text)
        self.assertEqual(c_res.json()["overall_status"], "CANCELLED")
        self.assertEqual(c_res.json()["sample_snapshot"]["stored_status"], "CANCELLED")

        # Planning MUST reject cancelled study with 409!
        prev = self.client.post(
            "/api/v1/planning/preview-schedule",
            headers=_auth(self.admin),
            json={"sample_id": sid, "acclimatization_start_date": "2027-02-01", "study_director_id": self.sd.id, "template_code": "ISO_10993_11_ACUTE"},
        )
        self.assertEqual(prev.status_code, 409, prev.text)
        self.assertIn("iptal", prev.text.lower())

        # 2. complete_study automatically writes facility_today() into SampleRecord.experiment_end_date!
        s2 = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={
                "glp_type": "GLP",
                "sponsor_name": "Bitiş Firma",
                "billing_company": "Bitiş Firma",
                "requested_analysis": "Akut Sistemik Toksisite — ISO 10993-11",
                "test_item_name": "Bitiş Kateter",
            },
        ).json()
        sid2 = s2["id"]
        self.client.put(f"/api/v1/samples/{sid2}/study-code", headers=_auth(self.umut_code), json={"study_code": "GLP2026-DONE-01"})
        sample2 = self.db.get(SampleRecord, sid2)
        study = Study(
            study_code=sample2.study_code,
            official_study_code="GLP2026-DONE-01",
            title="Acute Done Demo",
            test_item_name="Bitiş Kateter",
            sponsor_name="Bitiş Firma",
            template_code="ISO_10993_11_ACUTE",
            study_director_id=self.sd.id,
            qa_officer_id=self.qa.id,
            status=StudyStatus.DRAFT,
        )
        self.db.add(study)
        self.db.flush()
        schedule_new_study(self.db, study_id=study.id, acclimatization_start_date=date(2027, 3, 1), template_code="ISO_10993_11_ACUTE")
        study.status = StudyStatus.APPROVED
        self.db.commit()

        # Satisfy Acute verified raw forms so complete_study passes its GLP raw-data gate
        pdf_bytes = _make_pdf("GLP2026-DONE-01")
        for form, rows in (
            ("FM090", [{"group": "", "animal": "", "period": "D0", "field": "morning_mortality", "value": "Hayır"}]),
            ("FM091", [{"group": "G1", "animal": "1", "period": "D0", "field": "clinical_sign", "value": "1"}]),
            ("FM084", [{"group": "G1", "animal": "1", "period": "D0", "field": "weight_g", "value": "20.5"}]),
        ):
            r = ac_svc.save_digital(self.db, sample2, self.sd, form, ac_svc.DigitalInput(revision=0, reason="", rows=rows))
            u = ac_svc.store_file(self.db, sample2, self.sd, form, f"{form}.pdf", pdf_bytes, r["revision"], "")
            ac_svc.verify_observations(
                self.db, sample2, self.qa, form,
                ac_svc.VerifyInput(revision=u["revision"], decision="VERIFIED", reason="Doğrulandı", rows=[{k: x[k] for k in ("group", "animal", "period", "field")} for x in rows]),
            )

        comp = self.client.post(f"/api/v1/studies/{study.id}/complete", headers=_auth(self.sd))
        self.assertEqual(comp.status_code, 200, comp.text)
        self.db.expire_all()
        refreshed = self.db.get(SampleRecord, sid2)
        self.assertEqual(refreshed.experiment_end_date, facility_today())
        # Must NOT prematurely mark stored_status=COMPLETED before draft/final report delivery
        self.assertNotEqual(refreshed.stored_status, "COMPLETED")
        sales_ops_after = self.client.get(f"/api/v1/samples/{sid2}/sales-ops", headers=_auth(self.admin)).json()
        s05_after = next(x["data"] for x in sales_ops_after["steps"] if x["key"] == "05")
        self.assertEqual(s05_after["actual_completed_date"], facility_today().isoformat())

    def test_04_legacy_record_remains_compatible_and_invoice_reminder_triggers_within_7_days(self):
        legacy = SampleRecord(
            study_code="GLP2026-009",
            glp_type="GLP",
            sponsor_name="Eski Sponsor",
            requested_analysis="İntrakütanöz — ISO 10993-23",
            planned_start=date(2026, 9, 1),
            planned_end=facility_today() + timedelta(days=5),
            stored_status="ONGOING",
            workflow={"_legacy_ongoing": True, "1": {"done": True}},
        )
        self.db.add(legacy)
        self.db.commit()
        st = self.client.get(f"/api/v1/samples/{legacy.id}/sales-ops", headers=_auth(self.support))
        self.assertEqual(st.status_code, 200, st.text)
        body = st.json()
        self.assertEqual(body["workflow_mode"], "legacy_compatible")
        step10 = next(x for x in body["steps"] if x["key"] == "10")
        self.assertTrue(step10["data"]["invoice_reminder_due"])
        self.assertEqual(step10["data"]["days_until_analysis_end"], 5)
        # Step 10 MUST be unlocked & actionable on legacy ongoing records (I6)
        self.assertFalse(step10["locked"])
        self.assertTrue(step10["can_act"])
        up_inv = self.client.post(
            f"/api/v1/samples/{legacy.id}/sales-ops/step/10/files/invoice_file",
            headers=_auth(self.support),
            data={"revision": str(body["revision"])},
            files={"file": ("legacy_fatura.pdf", io.BytesIO(_make_pdf("INV")), "application/pdf")},
        )
        self.assertEqual(up_inv.status_code, 200, up_inv.text)
        fin10 = self.client.post(
            f"/api/v1/samples/{legacy.id}/sales-ops/step/10",
            headers=_auth(self.support),
            json={"revision": up_inv.json()["revision"], "payment_status": "Ödeme yapıldı"},
        )
        self.assertEqual(fin10.status_code, 200, fin10.text)

    def test_05_adversarial_immutability_bypass_and_rbac_hardening(self):
        from app.services.scheduling_engine import is_eligible_lab_personnel
        from app.services.raw_data_verification import NON_REVIEWER_ROLES

        # C3: New non-lab roles must NOT be eligible for lab workload or raw-data review or direct POST /studies
        for non_lab in (self.support, self.umut_code, self.lab_mgr):
            self.assertFalse(is_eligible_lab_personnel(non_lab), f"{non_lab.username} leaked into lab workload")
        for code in ("SALES_SUPPORT", "GLPTOTLP", "GLP_LAB_MANAGER"):
            self.assertIn(code, NON_REVIEWER_ROLES)

        r_direct_study = self.client.post(
            "/api/v1/studies",
            headers=_auth(self.support),
            json={
                "study_code": "GLP2026-FORBID",
                "title": "Hack",
                "test_item_name": "Item",
                "study_director_id": self.sd.id,
                "template_code": "ISO_10993_23_IC",
            },
        )
        self.assertEqual(r_direct_study.status_code, 403, r_direct_study.text)

        # C2: Unfinished Step 01 blocks POST /{id}/documents even WITHOUT step_key=02, and invalid step_key=99 -> 422
        r_inc = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={"glp_type": "GLP", "sponsor_name": "Eksik Firma", "requested_analysis": "Akut"},
        )
        self.assertEqual(r_inc.status_code, 201)
        inc_id = r_inc.json()["id"]
        # I4: arrived_istanbul starts as None (not False)
        st_inc = self.client.get(f"/api/v1/samples/{inc_id}/sales-ops", headers=_auth(self.sales)).json()
        s04_inc = next(x["data"] for x in st_inc["steps"] if x["key"] == "04")
        self.assertIsNone(s04_inc["arrived_istanbul"])

        bypass_doc = self.client.post(
            f"/api/v1/samples/{inc_id}/documents",
            headers=_auth(self.sales),
            files={"files": ("TIIS.pdf", io.BytesIO(_make_pdf("TIIS")), "application/pdf")},
        )
        self.assertEqual(bypass_doc.status_code, 409, bypass_doc.text)

        bad_step = self.client.post(
            f"/api/v1/samples/{inc_id}/documents?step_key=99",
            headers=_auth(self.sales),
            files={"files": ("TIIS.pdf", io.BytesIO(_make_pdf("TIIS")), "application/pdf")},
        )
        self.assertEqual(bad_step.status_code, 422, bad_step.text)

        # C1 + I5: Reach Step 09, test RETURN populates Step 08 returned_from_09, then complete Step 09 and prove immutability
        for kind, fname, content in (
            ("quote_pdf", "t.pdf", _make_pdf("Q")),
            ("customer_approval", "a.png", VALID_PNG),
        ):
            cur = self.client.get(f"/api/v1/samples/{inc_id}/sales-ops", headers=_auth(self.sales)).json()
            self.client.post(
                f"/api/v1/samples/{inc_id}/sales-ops/step/01/files/{kind}",
                headers=_auth(self.sales),
                data={"revision": str(cur["revision"])},
                files={"file": (fname, io.BytesIO(content), "application/octet-stream")},
            )
        cur = self.client.get(f"/api/v1/samples/{inc_id}/sales-ops", headers=_auth(self.sales)).json()
        r01 = self.client.post(
            f"/api/v1/samples/{inc_id}/sales-ops/step/01",
            headers=_auth(self.sales),
            json={"revision": cur["revision"], "billing_company": "Eksik Finans", "test_item_name": "Tüp", "quote_no": "Q-1", "quote_date": "2026-12-01", "complete": True},
        )
        self.assertEqual(r01.status_code, 200, r01.text)
        with patch.object(document_parser, "parse_document", return_value={"extraction_method": "MOCK", "doc_category": "TIIS_FORM", "lot_batch_no": "L1"}):
            u2 = self.client.post(
                f"/api/v1/samples/{inc_id}/documents?step_key=02",
                headers=_auth(self.sales),
                files={"files": ("tiis.pdf", io.BytesIO(_make_pdf("T")), "application/pdf")},
            )
            self.assertEqual(u2.status_code, 200, u2.text)
        cur = self.client.get(f"/api/v1/samples/{inc_id}/sales-ops", headers=_auth(self.sales)).json()
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/02", headers=_auth(self.sales), json={"revision": cur["revision"], "complete": True}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/03", headers=_auth(self.tby), json={"revision": rev, "decision": "APPROVE", "area_calculation": "50 cm2", "required_quantity": "10 adet"}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/04", headers=_auth(self.support), json={"revision": rev, "payment_status": "Ön ödeme alındı", "payment_amount": "1000", "arrived_istanbul": True}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/05", headers=_auth(self.lab_mgr), json={"revision": rev, "step05_action": "assign_sd", "target_sample_id": inc_id, "assigned_sd_id": self.sd.id}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/05", headers=_auth(self.sd), json={"revision": rev, "step05_action": "submit_months", "target_sample_id": inc_id, "tentative_start_month": "2026-12", "tentative_end_month": "2027-01"}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/05", headers=_auth(self.lab_mgr), json={"revision": rev, "step05_action": "approve", "target_sample_id": inc_id}).json()["revision"]
        st6 = self.client.get(f"/api/v1/samples/{inc_id}/sales-ops", headers=_auth(self.support)).json()
        defs = next(x["data"]["fm060_defaults"] for x in st6["steps"] if x["key"] == "06")
        defs.update(sponsor_address="İstanbul", authorized_person="Ali", phone="+90 212 555 0000", email="ali@eksik.com", tax_office_no="123", quote_no="Q-1", quote_date="01.12.2026", planned_send_date="18.12.2026")
        r06 = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/06/generate-agreement", headers=_auth(self.support), json={"revision": rev, "fields": defs})
        self.assertEqual(r06.status_code, 200, r06.text)
        rev = r06.json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/07/files/signed_agreement", headers=_auth(self.support), data={"revision": str(rev)}, files={"file": ("sig.pdf", io.BytesIO(_make_pdf("S")), "application/pdf")}).json()["revision"]

        # I5: Step 08 RETURN before completion marks Step 07 returned with reason
        ret08 = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/08", headers=_auth(self.trm), json={"revision": rev, "decision": "RETURN", "reason": "İmzalı sözleşme sayfası eksik"})
        self.assertEqual(ret08.status_code, 200, ret08.text)
        s07_ret = next(x for x in ret08.json()["steps"] if x["key"] == "07")
        self.assertEqual(s07_ret["status"], "returned")
        self.assertEqual(s07_ret["data"]["returned_from_08"]["reason"], "İmzalı sözleşme sayfası eksik")
        rev = ret08.json()["revision"]

        # Re-complete 07 -> both 08 approvals -> 09 cargo photo
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/07", headers=_auth(self.support), json={"revision": rev}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/08", headers=_auth(self.trm), json={"revision": rev, "approval_slot": "receiving"}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/08", headers=_auth(self.tby), json={"revision": rev, "approval_slot": "tby"}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/09/files/shipment_photo_inside", headers=_auth(self.support), data={"revision": str(rev)}, files={"file": ("kargo_ic.png", io.BytesIO(VALID_PNG), "image/png")}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/09/files/shipment_photo_outside", headers=_auth(self.support), data={"revision": str(rev)}, files={"file": ("kargo_dis.png", io.BytesIO(VALID_PNG), "image/png")}).json()["revision"]

        # C1: After Step 08 completes, cancel, 08 RETURN, 01 edit, 06 regenerate, and 07 re-upload MUST ALL FAIL 409!
        self.assertEqual(self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/cancel", headers=_auth(self.sales), json={"revision": rev, "cancel_reason": "Onay sonrası iptal"}).status_code, 409)
        self.assertFalse(self.client.get(f"/api/v1/samples/{inc_id}/sales-ops", headers=_auth(self.sales)).json()["can_early_cancel"])
        self.assertEqual(self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/08", headers=_auth(self.trm), json={"revision": rev, "decision": "RETURN", "reason": "Onay sonrası iade"}).status_code, 409)
        self.assertEqual(self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/01", headers=_auth(self.sales), json={"revision": rev, "sponsor_name": "Değişmiş"}).status_code, 409)
        self.assertEqual(self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/06/generate-agreement", headers=_auth(self.support), json={"revision": rev, "fields": defs}).status_code, 409)
        self.assertEqual(self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/07/files/signed_agreement", headers=_auth(self.support), data={"revision": str(rev)}, files={"file": ("hack.pdf", io.BytesIO(_make_pdf("H")), "application/pdf")}).status_code, 409)

        # Edirne physical receipt in Step 09 remains allowed even after Step 10 early invoice upload!
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/10/files/invoice_file", headers=_auth(self.support), data={"revision": str(rev)}, files={"file": ("fatura.pdf", io.BytesIO(_make_pdf("INV")), "application/pdf")}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/10", headers=_auth(self.support), json={"revision": rev, "payment_status": "Ödeme yapıldı.", "payment_completed": True}).json()["revision"]
        ed_late = self.client.post(f"/api/v1/samples/{inc_id}/sales-ops/step/09", headers=_auth(self.trm), json={"revision": rev, "approval_slot": "edirne_receipt", "edirne_receipt_date": facility_today().isoformat()})
        self.assertEqual(ed_late.status_code, 200, ed_late.text)

    def test_06_sales_role_can_early_cancel_while_unrelated_roles_remain_forbidden(self):
        created = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={
                "glp_type": "GLP",
                "sponsor_name": "Satış İptal Firma",
                "billing_company": "Satış İptal Firma",
                "requested_analysis": "Akut Sistemik Toksisite — ISO 10993-11",
                "test_item_name": "İptal Test Ürün",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        sid = created.json()["id"]

        # SALES, SALES_SUPPORT, SYSADMIN see can_early_cancel=True
        for allowed in (self.sales, self.support, self.admin):
            st = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=_auth(allowed)).json()
            self.assertTrue(st["can_early_cancel"], f"{allowed.username} should see can_early_cancel=True")

        # Unrelated roles see can_early_cancel=False and receive 403 on POST /sales-ops/cancel
        for forbidden in (self.tby, self.lab_mgr, self.trm, self.sd, self.qa):
            st = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=_auth(forbidden)).json()
            self.assertFalse(st["can_early_cancel"], f"{forbidden.username} must NOT see can_early_cancel=True")
            res = self.client.post(
                f"/api/v1/samples/{sid}/sales-ops/cancel",
                headers=_auth(forbidden),
                json={"revision": st["revision"], "cancel_reason": "Yetkisiz iptal denemesi"},
            )
            self.assertEqual(res.status_code, 403, f"{forbidden.username} must get 403 on cancel, got {res.status_code}: {res.text}")

        # SALES successfully cancels the study with reason
        st_sales = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=_auth(self.sales)).json()
        cancel_res = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/cancel",
            headers=_auth(self.sales),
            json={"revision": st_sales["revision"], "cancel_reason": "Müşteri teklifi iptal etti"},
        )
        self.assertEqual(cancel_res.status_code, 200, cancel_res.text)
        body = cancel_res.json()
        self.assertEqual(body["overall_status"], "CANCELLED")
        self.assertEqual(body["sample_snapshot"]["stored_status"], "CANCELLED")
        self.assertEqual(body["cancelled"]["actor_username"], self.sales.username)
        self.assertFalse(body["can_early_cancel"])

    def test_07_pre_v2_rev01_record_migrates_08_09_safely_without_data_loss(self):
        from app.models.sample import SampleShipment

        rec = SampleRecord(
            study_code="TLP2026-MIG1",
            intake_request_code="TLP2026-MIG1",
            glp_type="GLP",
            sponsor_name="Geçiş Firma",
            requested_analysis="Akut Sistemik Toksisite",
            stored_status="PLANNED",
            workflow={},
        )
        self.db.add(rec)
        self.db.flush()
        # Simulate pre-v2 stored rev01 JSON where 08=cargo, 08A=cancel gate, 09=dual approval + edirne_receipt
        ship = SampleShipment(
            sample_id=rec.id,
            data={
                "rev01": {
                    "version": "rev01",
                    "initialized": True,
                    "steps": {
                        "01": {"done": True},
                        "02": {"done": True},
                        "03": {"done": True},
                        "04": {"done": True, "arrived_istanbul": True},
                        "05": {"done": True},
                        "06": {"done": True},
                        "07": {"done": True},
                        "08": {"done": True, "cargo_note": "MNG-9988"},
                        "08A": {"done": True, "cancelled": False},
                        "09": {
                            "done": True,
                            "approvals": {"receiving": {"actor_id": self.trm.id}, "tby": {"actor_id": self.tby.id}},
                            "edirne_receipt": {"date": "2026-12-10", "actor_name": "Koray"},
                        },
                        "10": {"done": False},
                    },
                    "files": {},
                    "cancelled": None,
                }
            },
        )
        self.db.add(ship)
        self.db.commit()

        res = self.client.get(f"/api/v1/samples/{rec.id}/sales-ops", headers=_auth(self.support))
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        by_key = {s["key"]: s for s in body["steps"]}
        self.assertNotIn("08A", by_key)
        self.assertEqual(body["total_steps"], 10)
        self.assertTrue(by_key["08"]["done"])
        self.assertIn("receiving", by_key["08"]["data"]["approvals"])
        self.assertIn("tby", by_key["08"]["data"]["approvals"])
        self.assertTrue(by_key["09"]["done"])
        self.assertEqual(by_key["09"]["data"]["cargo_note"], "MNG-9988")
        self.assertEqual(by_key["09"]["data"]["edirne_receipt"]["date"], "2026-12-10")

    def test_08_study_note_rbac_and_sysadmin_bulk_delete(self):
        from app.models.audit_log import AuditLog
        from app.models.sample import SampleShipment

        # Create 3 samples as SALES
        created_ids = []
        for idx in range(3):
            res = self.client.post(
                "/api/v1/samples",
                headers=_auth(self.sales),
                json={
                    "glp_type": "GLP",
                    "quote_no": f"TEK-DEL-{idx}",
                    "sales_manager": self.sales.full_name,
                },
            )
            self.assertEqual(res.status_code, 201, res.text)
            created_ids.append(res.json()["id"])

        sid0, sid1, sid2 = created_ids

        # Seed a legacy sample_note on sid0 to prove study_note stays completely separate
        rec0 = self.db.get(SampleRecord, sid0)
        rec0.sample_note = "TRM legacy note — must stay untouched"
        self.db.commit()

        # SALES can write & update study_note
        upd = self.client.put(
            f"/api/v1/samples/{sid0}",
            headers=_auth(self.sales),
            json={"study_note": "Müşteri haftaya ek numune gönderecek.\nÖdeme onaylandı."},
        )
        self.assertEqual(upd.status_code, 200, upd.text)
        self.assertEqual(upd.json()["study_note"], "Müşteri haftaya ek numune gönderecek.\nÖdeme onaylandı.")
        self.assertEqual(upd.json()["sample_note"], "TRM legacy note — must stay untouched")

        # Non-sales (TRM) can read study_note via GET, but gets 403 trying to edit it
        trm_read = self.client.get(f"/api/v1/samples/{sid0}", headers=_auth(self.trm))
        self.assertEqual(trm_read.status_code, 200, trm_read.text)
        self.assertEqual(trm_read.json()["study_note"], "Müşteri haftaya ek numune gönderecek.\nÖdeme onaylandı.")
        trm_write = self.client.put(
            f"/api/v1/samples/{sid0}",
            headers=_auth(self.trm),
            json={"study_note": "Yetkisiz değişiklik"},
        )
        self.assertEqual(trm_write.status_code, 403, trm_write.text)

        # Permissions check: admin (SYSADMIN, not named yigit) has can_delete=True; sales & support have False
        admin_list = self.client.get("/api/v1/samples", headers=_auth(self.admin)).json()
        sales_list = self.client.get("/api/v1/samples", headers=_auth(self.sales)).json()
        self.assertTrue(admin_list["permissions"]["can_delete"])
        self.assertFalse(sales_list["permissions"]["can_delete"])

        # Non-SYSADMIN gets 403 on single delete and bulk-delete
        for actor in (self.sales, self.support, self.sd, self.trm):
            r_single = self.client.delete(f"/api/v1/samples/{sid0}", headers=_auth(actor))
            self.assertEqual(r_single.status_code, 403, f"Single delete allowed for {actor.username}")
            r_bulk = self.client.post("/api/v1/samples/bulk-delete", headers=_auth(actor), json={"sample_ids": [sid1, sid2]})
            self.assertEqual(r_bulk.status_code, 403, f"Bulk delete allowed for {actor.username}")

        # Touch sales-ops on sid1 so a SampleShipment row exists and gets cleaned up too
        self.client.get(f"/api/v1/samples/{sid1}/sales-ops", headers=_auth(self.admin))

        # SYSADMIN (admin) can single-delete sid0
        del0 = self.client.delete(f"/api/v1/samples/{sid0}", headers=_auth(self.admin))
        self.assertEqual(del0.status_code, 200, del0.text)
        self.assertIsNone(self.db.get(SampleRecord, sid0))

        # SYSADMIN (admin) can bulk-delete sid1 & sid2 (and cleanly reports a nonexistent id in skipped)
        bulk = self.client.post(
            "/api/v1/samples/bulk-delete",
            headers=_auth(self.admin),
            json={"sample_ids": [sid1, sid2, 999999]},
        )
        self.assertEqual(bulk.status_code, 200, bulk.text)
        body = bulk.json()
        self.assertEqual(body["deleted_count"], 2)
        self.assertEqual(set(body["deleted_ids"]), {sid1, sid2})
        self.assertEqual(len(body["skipped"]), 1)
        self.assertEqual(body["skipped"][0]["id"], 999999)
        self.db.expire_all()
        self.assertIsNone(self.db.get(SampleRecord, sid1))
        self.assertIsNone(self.db.get(SampleRecord, sid2))
        self.assertIsNone(self.db.get(SampleShipment, sid1))
        audit = self.db.query(AuditLog).filter(AuditLog.action == "BULK_DELETE_SAMPLES").first()
        self.assertIsNotNone(audit)


if __name__ == "__main__":
    unittest.main()
