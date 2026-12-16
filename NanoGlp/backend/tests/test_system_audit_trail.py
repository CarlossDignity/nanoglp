"""TDD suite for NanoGLP System-Wide Audit Trail (Denetim İzi)."""
import atexit
from datetime import datetime
import os
from pathlib import Path
import sys
import tempfile
import unittest

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_audit_trail_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(TMP.name).as_posix()}/test_audit_trail.db"
os.environ["UPLOAD_DIR"] = f"{Path(TMP.name).as_posix()}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base, get_db  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
import app.models  # noqa: E402, F401
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.role_permission import ensure_default_role_permissions  # noqa: E402
from app.models.sample import SampleRecord  # noqa: E402
from app.models.user import User  # noqa: E402
from app.utils.security import create_access_token, get_password_hash  # noqa: E402


def _auth(user: User) -> dict[str, str]:
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": role_val})
    return {"Authorization": f"Bearer {token}"}


class SystemAuditTrailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            os.environ["DATABASE_URL"],
            connect_args={"check_same_thread": False},
        )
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
        self.support = self._make_user("emine.support", "Emine Destek", "SALES_SUPPORT")
        self.sd = self._make_user("ezgi.sd", "Ezgi Nur AKIN", "STUDY_DIRECTOR")
        self.qa = self._make_user("qa.officer", "QA Uzmanı", "QA")
        self.trm = self._make_user("koray.trm", "Koray Kabul", "TRM_KABUL")
        self.tfm = self._make_user("anoop.tfm", "Shivadasan Anoop", "TFM")
        self.umut = self._make_user("umut.code", "Umut Kod", "GLPTOTLP")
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

    def test_01_metadata_backfill_and_user_deletion_preserves_actor(self):
        from app.services.audit_trail import backfill_audit_log_metadata

        rec = SampleRecord(
            study_code="TLP2026-077",
            intake_request_code="TLP2026-077",
            official_study_code="GLP2026-077",
            needs_official_code=True,
            glp_type="GLP",
            sponsor_name="Legacy Sponsor",
            workflow={},
        )
        self.db.add(rec)
        self.db.flush()

        fixed_ts = datetime(2026, 11, 10, 9, 15, 0)
        # Insert pre-deploy legacy row via raw SQL so ORM before_flush enrichment does not pre-fill it
        import json
        from sqlalchemy import text as sa_text

        self.db.execute(
            sa_text(
                "INSERT INTO audit_logs (user_id, user_email, entity_name, entity_id, action, old_values, new_values, reason, timestamp) "
                "VALUES (:uid, NULL, :ent, :eid, :act, :oldv, :newv, :reason, :ts)"
            ),
            {
                "uid": self.sales.id,
                "ent": "SampleRecord",
                "eid": rec.id,
                "act": "UPDATE_SAMPLE",
                "oldv": json.dumps({"sponsor_name": "Eski Sponsor"}),
                "newv": json.dumps({"changed": ["sponsor_name"], "sponsor_name": "Legacy Sponsor"}),
                "reason": "ilknur.sales: 'TLP2026-077' numune kaydı güncellendi.",
                "ts": fixed_ts.isoformat(sep=" "),
            },
        )
        self.db.commit()
        legacy_id = self.db.query(AuditLog.id).order_by(AuditLog.id.desc()).first()[0]

        updated_first = backfill_audit_log_metadata(self.db)
        self.db.commit()
        self.assertGreaterEqual(updated_first, 1)

        # Idempotent second run must perform 0 updates
        updated_second = backfill_audit_log_metadata(self.db)
        self.db.commit()
        self.assertEqual(updated_second, 0)

        self.db.expire_all()
        reloaded = self.db.get(AuditLog, legacy_id)
        self.assertEqual(reloaded.actor_username, "ilknur.sales")
        self.assertEqual(reloaded.actor_name, "İlknur Toklu")
        self.assertEqual(reloaded.user_email, "ilknur.sales@nanolab.test")
        self.assertEqual(reloaded.study_code, "GLP2026-077")
        self.assertEqual(reloaded.request_code, "TLP2026-077")
        self.assertEqual(reloaded.category, "UPDATE")
        self.assertEqual(reloaded.module, "SAMPLES")
        # Original forensic fields untouched
        self.assertEqual(reloaded.old_values, {"sponsor_name": "Eski Sponsor"})
        self.assertEqual(reloaded.new_values, {"changed": ["sponsor_name"], "sponsor_name": "Legacy Sponsor"})
        self.assertEqual(reloaded.reason, "ilknur.sales: 'TLP2026-077' numune kaydı güncellendi.")
        self.assertEqual(reloaded.timestamp, fixed_ts)

        # Deleting a user with a fresh un-backfilled audit row must still preserve actor_username & actor_name
        temp_user = self._make_user("temp.deleted", "Geçici Personel", "SALES")
        self.db.commit()
        fresh_log = AuditLog(
            user_id=temp_user.id,
            entity_name="SampleRecord",
            entity_id=rec.id,
            action="CREATE_SAMPLE",
            reason="temp log",
        )
        self.db.add(fresh_log)
        self.db.commit()
        fresh_id = fresh_log.id

        del_res = self.client.delete(f"/api/v1/users/{temp_user.id}", headers=_auth(self.sysadmin))
        self.assertEqual(del_res.status_code, 200, del_res.text)

        self.db.expire_all()
        preserved = self.db.get(AuditLog, fresh_id)
        self.assertIsNone(preserved.user_id)
        self.assertEqual(preserved.actor_username, "temp.deleted")
        self.assertEqual(preserved.actor_name, "Geçici Personel")

    def test_02_hybrid_orm_capture_dedup_and_secret_redaction(self):
        from app.models.equipment import Equipment
        from app.models.notifications import RawDataNotificationConfig
        from app.models.user_access_log import UserAccessLog
        from app.services.audit_trail import (
            clear_audit_actor,
            register_audit_listeners,
            set_audit_actor,
        )

        register_audit_listeners()
        set_audit_actor(self.sysadmin)
        try:
            # 1. ORM INSERT / UPDATE / DELETE on Equipment without explicit AuditLog
            eq = Equipment(name="Audit Autoclave", code="EQ-AUD-01", category="OTOKLAV")
            self.db.add(eq)
            self.db.commit()
            eq_id = eq.id

            eq.name = "Audit Autoclave v2"
            self.db.commit()

            self.db.delete(eq)
            self.db.commit()

            eq_logs = (
                self.db.query(AuditLog)
                .filter(AuditLog.entity_name == "Equipment", AuditLog.entity_id == eq_id)
                .order_by(AuditLog.id.asc())
                .all()
            )
            self.assertEqual([l.action for l in eq_logs], ["ORM_CREATE", "ORM_UPDATE", "ORM_DELETE"])
            self.assertEqual(eq_logs[0].actor_username, "yigit")
            self.assertEqual(eq_logs[0].category, "CREATE")
            self.assertEqual(eq_logs[0].module, "SETTINGS")
            self.assertEqual(eq_logs[1].old_values.get("name"), "Audit Autoclave")
            self.assertEqual(eq_logs[1].new_values.get("name"), "Audit Autoclave v2")
            self.assertEqual(eq_logs[2].old_values.get("name"), "Audit Autoclave v2")

            # 2. Secret redaction on User.hashed_password & RawDataNotificationConfig.smtp_password
            self.sales.hashed_password = get_password_hash("SuperSecretNewPass123!")
            self.db.commit()
            user_logs = (
                self.db.query(AuditLog)
                .filter(AuditLog.entity_name == "User", AuditLog.entity_id == self.sales.id)
                .order_by(AuditLog.id.desc())
                .all()
            )
            self.assertGreaterEqual(len(user_logs), 1)
            latest_u = user_logs[0]
            self.assertNotIn("hashed_password", latest_u.old_values or {})
            self.assertNotIn("hashed_password", latest_u.new_values or {})
            self.assertTrue((latest_u.new_values or {}).get("password_changed"))
            self.assertNotIn("SuperSecretNewPass123!", str(latest_u.new_values))

            ns = RawDataNotificationConfig(smtp_host="smtp.test", smtp_password="TopSecretSmtpValue")
            self.db.add(ns)
            self.db.commit()
            ns_log = (
                self.db.query(AuditLog)
                .filter(AuditLog.entity_name == "RawDataNotificationConfig", AuditLog.entity_id == ns.id)
                .first()
            )
            self.assertIsNotNone(ns_log)
            self.assertNotIn("TopSecretSmtpValue", str(ns_log.new_values))

            # 3. Noisy tables & auth-heartbeat User columns must NOT emit ORM audit rows
            before_noise = self.db.query(AuditLog).count()
            self.db.add(
                UserAccessLog(
                    user_id=self.sales.id,
                    username=self.sales.username,
                    full_name=self.sales.full_name,
                    event_type="LOGIN",
                )
            )
            self.sales.failed_login_attempts = 1
            self.db.commit()
            self.assertEqual(self.db.query(AuditLog).count(), before_noise)

            # 4. Explicit AuditLog alongside SampleRecord change in same transaction -> enriched & NO duplicate ORM_UPDATE
            rec = SampleRecord(
                study_code="TLP2026-088",
                intake_request_code="TLP2026-088",
                official_study_code="GLP2026-088",
                needs_official_code=True,
                glp_type="GLP",
                sponsor_name="İlk Sponsor",
                workflow={},
            )
            self.db.add(rec)
            self.db.commit()
            before_update = (
                self.db.query(AuditLog)
                .filter(AuditLog.entity_name == "SampleRecord", AuditLog.entity_id == rec.id)
                .count()
            )

            rec.sponsor_name = "Yeni Sponsor"
            self.db.add(
                AuditLog(
                    user_id=self.sales.id,
                    entity_name="SampleRecord",
                    entity_id=rec.id,
                    action="UPDATE_SAMPLE",
                    old_values={"sponsor_name": "İlk Sponsor"},
                    new_values={"changed": ["sponsor_name"], "sponsor_name": "Yeni Sponsor"},
                    reason="Explicit update",
                )
            )
            self.db.commit()
            after_logs = (
                self.db.query(AuditLog)
                .filter(AuditLog.entity_name == "SampleRecord", AuditLog.entity_id == rec.id)
                .order_by(AuditLog.id.asc())
                .all()
            )
            self.assertEqual(len(after_logs), before_update + 1)
            self.assertEqual(after_logs[-1].action, "UPDATE_SAMPLE")
            self.assertEqual(after_logs[-1].actor_username, "ilknur.sales")
            self.assertEqual(after_logs[-1].study_code, "GLP2026-088")
            self.assertEqual(after_logs[-1].request_code, "TLP2026-088")
        finally:
            clear_audit_actor()

    def test_03_business_diffs_and_export_logging(self):
        import pymupdf

        def _pdf_bytes(text: str) -> bytes:
            with pymupdf.open() as doc:
                p = doc.new_page()
                p.insert_text((50, 72), text)
                return doc.tobytes()

        # 1. Create sample -> CREATE_SAMPLE captures initial fields + request_code
        cr = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={"glp_type": "GLP", "quote_no": "TEK-AUD-01", "sales_manager": "İlknur Toklu"},
        )
        self.assertEqual(cr.status_code, 201, cr.text)
        sid = cr.json()["id"]
        req_code = cr.json()["request_code"]

        create_log = (
            self.db.query(AuditLog)
            .filter(AuditLog.entity_name == "SampleRecord", AuditLog.entity_id == sid, AuditLog.action == "CREATE_SAMPLE")
            .first()
        )
        self.assertIsNotNone(create_log)
        self.assertEqual(create_log.request_code, req_code)
        self.assertEqual((create_log.new_values or {}).get("quote_no"), "TEK-AUD-01")
        self.assertEqual((create_log.new_values or {}).get("sales_manager"), "İlknur Toklu")

        # 2. Update study_note & sales_manager -> real old_values & new_values, NO duplicate ORM_UPDATE
        up = self.client.put(
            f"/api/v1/samples/{sid}",
            headers=_auth(self.sales),
            json={"study_note": "İlk not", "sales_manager": "Büşra Nur Aksan"},
        )
        self.assertEqual(up.status_code, 200, up.text)

        up2 = self.client.put(
            f"/api/v1/samples/{sid}",
            headers=_auth(self.sales),
            json={"study_note": "Güncellenmiş satış notu"},
        )
        self.assertEqual(up2.status_code, 200, up2.text)

        upd_logs = (
            self.db.query(AuditLog)
            .filter(AuditLog.entity_name == "SampleRecord", AuditLog.entity_id == sid)
            .order_by(AuditLog.id.asc())
            .all()
        )
        self.assertFalse(any(l.action == "ORM_UPDATE" for l in upd_logs))
        last_upd = [l for l in upd_logs if l.action == "UPDATE_SAMPLE"][-1]
        self.assertEqual((last_upd.old_values or {}).get("study_note"), "İlk not")
        self.assertEqual((last_upd.new_values or {}).get("study_note"), "Güncellenmiş satış notu")
        self.assertIn("study_note", (last_upd.new_values or {}).get("changed") or [])

        # 3. Assign official study code -> GLP2026-AUD1 + upload quote_pdf + download it
        assign = self.client.put(
            f"/api/v1/samples/{sid}/study-code",
            headers=_auth(self.umut),
            json={"study_code": "GLP2026-AUD1"},
        )
        self.assertEqual(assign.status_code, 200, assign.text)

        pdf = _pdf_bytes("Teklif AUD1")
        st0 = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=_auth(self.sales)).json()
        up_file = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/01/files/quote_pdf",
            headers=_auth(self.sales),
            data={"revision": str(st0["revision"])},
            files={"file": ("teklif_aud1.pdf", pdf, "application/pdf")},
        )
        self.assertEqual(up_file.status_code, 200, up_file.text)

        # Rev.01 log must store compact diff (NOT giant raw 'steps' tree dump!)
        rev_log = (
            self.db.query(AuditLog)
            .filter(AuditLog.entity_name == "sample_sales_ops_rev01", AuditLog.entity_id == sid)
            .order_by(AuditLog.id.desc())
            .first()
        )
        self.assertIsNotNone(rev_log)
        self.assertEqual(rev_log.study_code, "GLP2026-AUD1")
        self.assertEqual(rev_log.request_code, req_code)
        self.assertNotIn("steps", rev_log.new_values or {})

        # Download uploaded quote_pdf -> logs EXPORT_DOCUMENT_DOWNLOAD
        dl = self.client.get(f"/api/v1/samples/{sid}/sales-ops/files/quote_pdf", headers=_auth(self.sales))
        self.assertEqual(dl.status_code, 200)
        dl_log = (
            self.db.query(AuditLog)
            .filter(AuditLog.action == "EXPORT_DOCUMENT_DOWNLOAD", AuditLog.entity_id == sid)
            .order_by(AuditLog.id.desc())
            .first()
        )
        self.assertIsNotNone(dl_log)
        self.assertEqual(dl_log.category, "EXPORT")
        self.assertEqual(dl_log.study_code, "GLP2026-AUD1")

        # 4. Excel export -> logs EXPORT_SAMPLES_EXCEL
        xlsx = self.client.get("/api/v1/samples/export-study-status", headers=_auth(self.sales))
        self.assertEqual(xlsx.status_code, 200)
        xlsx_log = (
            self.db.query(AuditLog)
            .filter(AuditLog.action == "EXPORT_SAMPLES_EXCEL")
            .order_by(AuditLog.id.desc())
            .first()
        )
        self.assertIsNotNone(xlsx_log)
        self.assertEqual(xlsx_log.category, "EXPORT")
        self.assertGreaterEqual((xlsx_log.new_values or {}).get("row_count", 0), 1)

        # 5. Bulk delete -> records study_code & request_code & old snapshot
        bd = self.client.post(
            "/api/v1/samples/bulk-delete",
            headers=_auth(self.sysadmin),
            json={"sample_ids": [sid]},
        )
        self.assertEqual(bd.status_code, 200, bd.text)
        bd_log = (
            self.db.query(AuditLog)
            .filter(AuditLog.action == "BULK_DELETE_SAMPLES", AuditLog.study_code == "GLP2026-AUD1")
            .first()
        )
        self.assertIsNotNone(bd_log)
        self.assertEqual(bd_log.request_code, req_code)

        # 6. Equipment & room creation log explicitly
        rm_res = self.client.post(
            "/api/v1/rooms",
            headers=_auth(self.sysadmin),
            json={"name": "Denetim Odası", "code": "RM-AUD-1", "room_type": "LAB"},
        )
        self.assertEqual(rm_res.status_code, 201, rm_res.text)
        self.assertIsNotNone(
            self.db.query(AuditLog).filter(AuditLog.action == "CREATE_ROOM", AuditLog.entity_id == rm_res.json()["id"]).first()
        )

    def test_04_audit_logs_api_strict_rbac_filters_and_turkish_presenter(self):
        # 1. Unauthenticated -> 401; non-SYSADMIN (including ADMIN!) -> 403 on both endpoints
        self.assertEqual(self.client.get("/api/v1/audit-logs").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/audit-logs/filters").status_code, 401)
        for non_sys in (self.admin_role, self.sales, self.support, self.sd, self.qa, self.trm, self.tfm, self.umut):
            self.assertEqual(
                self.client.get("/api/v1/audit-logs", headers=_auth(non_sys)).status_code,
                403,
                f"/audit-logs must deny {non_sys.role}",
            )
            self.assertEqual(
                self.client.get("/api/v1/audit-logs/filters", headers=_auth(non_sys)).status_code,
                403,
                f"/audit-logs/filters must deny {non_sys.role}",
            )

        # 2. Generate rich real lifecycle: create (TLP) -> edit -> rename to GLP -> export -> delete
        cr = self.client.post(
            "/api/v1/samples",
            headers=_auth(self.sales),
            json={"glp_type": "GLP", "quote_no": "TEK-API-1", "sales_manager": "İlknur Toklu"},
        )
        self.assertEqual(cr.status_code, 201, cr.text)
        sid = cr.json()["id"]
        req_code = cr.json()["request_code"]

        self.assertEqual(
            self.client.put(
                f"/api/v1/samples/{sid}",
                headers=_auth(self.sales),
                json={"study_note": "Özel müşteri notu", "expected_arrival_date": "2026-12-20"},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.put(
                f"/api/v1/samples/{sid}/study-code",
                headers=_auth(self.umut),
                json={"study_code": "GLP2026-TRL1"},
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/v1/samples/export-study-status", headers=_auth(self.sales)).status_code, 200)

        # Seed a legacy full-JSON sample_sales_ops_rev01 row + a LOGIN auth row
        self.db.add(
            AuditLog(
                user_id=self.sales.id,
                entity_name="sample_sales_ops_rev01",
                entity_id=sid,
                action="SALES_OPS_STEP_01",
                study_code="GLP2026-TRL1",
                request_code=req_code,
                old_values={"steps": {"01": {"done": False, "quote_no": "OLD-Q"}}},
                new_values={"steps": {"01": {"done": True, "quote_no": "NEW-Q"}}},
                reason="Legacy full blob step 01",
            )
        )
        self.db.add(
            AuditLog(
                user_id=self.sales.id,
                entity_name="Auth",
                entity_id=self.sales.id,
                action="LOGIN",
                reason="Oturum açıldı",
            )
        )
        self.db.commit()

        # Delete record so we verify study_code filter survives deletion
        self.assertEqual(self.client.delete(f"/api/v1/samples/{sid}", headers=_auth(self.sysadmin)).status_code, 200)

        # 3. SYSADMIN queries by official code GLP2026-TRL1 -> gets TLP create + edit + rename + legacy rev01 + delete!
        res = self.client.get("/api/v1/audit-logs", params={"study_code": "GLP2026-TRL1"}, headers=_auth(self.sysadmin))
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["timezone"], "Europe/Istanbul")
        actions = [item["action"] for item in body["items"]]
        self.assertIn("CREATE_SAMPLE", actions)
        self.assertIn("UPDATE_SAMPLE", actions)
        self.assertIn("ASSIGN_STUDY_CODE", actions)
        self.assertIn("SALES_OPS_STEP_01", actions)
        self.assertIn("DELETE_SAMPLE", actions)
        self.assertNotIn("LOGIN", actions)

        # Check Turkish presenter output on UPDATE_SAMPLE & legacy rev01 blob
        upd_item = next(it for it in body["items"] if it["action"] == "UPDATE_SAMPLE")
        changes_by_field = {c["field"]: c for c in upd_item["changes"]}
        self.assertIn("study_note", changes_by_field)
        self.assertEqual(changes_by_field["study_note"]["label"], "Çalışma Notu")
        self.assertEqual(changes_by_field["study_note"]["old"], "Boş")
        self.assertEqual(changes_by_field["study_note"]["new"], "Özel müşteri notu")
        self.assertEqual(changes_by_field["expected_arrival_date"]["new"], "20.12.2026")

        leg_item = next(it for it in body["items"] if it["action"] == "SALES_OPS_STEP_01")
        self.assertTrue(any(c["old"] == "OLD-Q" and c["new"] == "NEW-Q" for c in leg_item["changes"]))

        # 4. Filter by user_id, category=EXPORT, include_auth=true, and /filters endpoint
        res_exp = self.client.get("/api/v1/audit-logs", params={"category": "EXPORT"}, headers=_auth(self.sysadmin))
        self.assertEqual(res_exp.status_code, 200)
        self.assertTrue(any(it["action"] == "EXPORT_SAMPLES_EXCEL" for it in res_exp.json()["items"]))

        res_no_auth = self.client.get("/api/v1/audit-logs", params={"user_id": self.sales.id}, headers=_auth(self.sysadmin))
        self.assertFalse(any(it["category"] == "AUTH" for it in res_no_auth.json()["items"]))

        res_with_auth = self.client.get(
            "/api/v1/audit-logs",
            params={"user_id": self.sales.id, "include_auth": "true"},
            headers=_auth(self.sysadmin),
        )
        self.assertTrue(any(it["action"] == "LOGIN" for it in res_with_auth.json()["items"]))

        flt = self.client.get("/api/v1/audit-logs/filters", headers=_auth(self.sysadmin))
        self.assertEqual(flt.status_code, 200, flt.text)
        fbody = flt.json()
        self.assertTrue(any(u["username"] == "ilknur.sales" for u in fbody["users"]))
        self.assertTrue(any(s["code"] == "GLP2026-TRL1" for s in fbody["studies"]))

    def test_05_review_findings_regressions(self):
        import json
        import pymupdf
        from datetime import date as dt_date
        from sqlalchemy import text as sa_text
        from app.models.document import Document
        from app.models.raw_data_verification import RawManualEntry, RawScanBatch
        from app.models.study import Study
        from app.services.audit_presenter import present_audit_logs
        from app.services.audit_trail import backfill_audit_log_metadata, classify_audit_action

        # 1. Critical 1: Cross-entity entity_id collision must NOT stamp SampleRecord's study_code onto User/Equipment
        col_sample = SampleRecord(
            study_code="GLP2026-COL1",
            official_study_code="GLP2026-COL1",
            glp_type="GLP",
            sponsor_name="Collision Sponsor",
            workflow={},
        )
        self.db.add(col_sample)
        self.db.flush()
        same_id = col_sample.id

        self.db.execute(
            sa_text(
                "INSERT INTO audit_logs (user_id, entity_name, entity_id, action, timestamp) "
                "VALUES (:uid, 'SampleRecord', :eid, 'UPDATE_SAMPLE', '2026-12-16 10:00:00'), "
                "(:uid, 'User', :eid, 'CREATE_USER', '2026-12-16 10:01:00')"
            ),
            {"uid": self.sysadmin.id, "eid": same_id},
        )
        self.db.commit()
        col_rows = (
            self.db.query(AuditLog)
            .filter(AuditLog.entity_id == same_id, AuditLog.study_code.is_(None))
            .order_by(AuditLog.id.asc())
            .all()
        )
        presented = present_audit_logs(self.db, col_rows)
        by_ent = {p["entity_name"]: p for p in presented}
        self.assertEqual(by_ent["SampleRecord"]["study_code"], "GLP2026-COL1")
        self.assertIsNone(by_ent["User"]["study_code"])

        # 2. Critical 2 + Important 4: RAW-FM084:<study_id>, RawManualEntry & APPROVAL categories + Turkish labels
        study = Study(
            study_code="GLP2026-RAW1",
            official_study_code="GLP2026-RAW1",
            title="İrritasyon Testi",
            test_item_name="Test Cihazı",
            sponsor_name="Raw Sponsor",
            study_director_id=self.sd.id,
        )
        self.db.add(study)
        self.db.flush()

        upload_root = Path(os.environ["UPLOAD_DIR"])
        upload_root.mkdir(parents=True, exist_ok=True)
        with pymupdf.open() as pdf_doc:
            p = pdf_doc.new_page()
            p.insert_text((50, 72), "FM084 test")
            pdf_bytes = pdf_doc.tobytes()

        fm_file = upload_root / "fm084_test.pdf"
        fm_file.write_bytes(pdf_bytes)
        fm_doc = Document(
            original_filename="fm084_test.pdf",
            stored_filename="fm084_test.pdf",
            content_type="application/pdf",
            size_bytes=len(pdf_bytes),
            sha256="a" * 64,
            dossier_key=f"RAW-FM084:{study.id}",
            primary_study_code=None,
            status="PARSED",
        )
        self.db.add(fm_doc)
        self.db.flush()

        raw_entry = RawManualEntry(
            study_id=study.id,
            form_code="FM.084",
            page_key="p1",
            row_key="animal-1",
            field_key="weight",
            current_value="250",
            facility_recorded_date=dt_date(2026, 12, 16),
            entered_by_id=self.sd.id,
            entered_by_name=self.sd.full_name,
            entered_by_role="STUDY_DIRECTOR",
        )
        self.db.add(raw_entry)
        self.db.flush()

        batch_file = upload_root / "scan_batch_test.pdf"
        batch_file.write_bytes(pdf_bytes)
        scan_batch = RawScanBatch(
            study_id=study.id,
            form_code="FM.084",
            filename="scan_batch_test.pdf",
            file_path=str(batch_file),
            sha256="b" * 64,
            page_count=1,
            uploaded_by_id=self.sd.id,
            uploaded_by_name=self.sd.full_name,
        )
        self.db.add(scan_batch)
        self.db.flush()

        # Explicit raw/fm084 logs without study_code must auto-resolve to GLP2026-RAW1
        raw_log = AuditLog(
            user_id=self.sd.id,
            entity_name="RawManualEntry",
            entity_id=raw_entry.id,
            action="CREATE_RAW_MANUAL_ENTRY",
            new_values={"study_id": study.id, "form_code": "FM.084"},
        )
        fm_log = AuditLog(
            user_id=self.sd.id,
            entity_name="Document",
            entity_id=fm_doc.id,
            action="FM084_UPLOAD",
            new_values={"filename": "fm084_test.pdf"},
        )
        rel_log = AuditLog(
            user_id=self.sd.id,
            entity_name="RawReportApproval",
            entity_id=1,
            action="RELEASE_FINAL_REPORT",
            new_values={"study_id": study.id},
        )
        self.db.add_all([raw_log, fm_log, rel_log])
        # Simulate pre-v2 corrupted RAW-FM084:<id> row and misclassified SYSTEM row via raw SQL
        self.db.execute(
            sa_text(
                "INSERT INTO audit_logs (user_id, entity_name, entity_id, action, study_code, category, module, new_values, timestamp) "
                "VALUES (:uid, 'Document', :doc_id, 'FM084_UPLOAD', :bad_code, 'DOCUMENT', 'RAW_DATA', :nv, '2026-12-16 10:02:00'), "
                "(:uid, 'RawReportApproval', 99, 'RELEASE_FINAL_REPORT', NULL, 'SYSTEM', 'RAW_DATA', :nv2, '2026-12-16 10:03:00')"
            ),
            {
                "uid": self.sd.id,
                "doc_id": fm_doc.id,
                "bad_code": f"RAW-FM084:{study.id}",
                "nv": json.dumps({"filename": "fm084_test.pdf"}),
                "nv2": json.dumps({"study_id": study.id}),
            },
        )
        self.db.commit()

        self.assertEqual(raw_log.study_code, "GLP2026-RAW1")
        self.assertEqual(fm_log.study_code, "GLP2026-RAW1")
        self.assertEqual(rel_log.study_code, "GLP2026-RAW1")
        self.assertEqual(rel_log.category, "APPROVAL")
        for act in ("RELEASE_FINAL_REPORT", "ACUTE_VERIFIED", "ACUTE_RETURNED", "RAW_DATA_REVIEW_RETURN_TO_OPERATOR"):
            self.assertEqual(classify_audit_action(act, "RawReportApproval")[0], "APPROVAL")

        # Backfill v2 repairs legacy RAW-FM084:* and SYSTEM->APPROVAL
        backfill_audit_log_metadata(self.db)
        self.db.commit()
        self.db.expire_all()
        bad_left = self.db.query(AuditLog).filter(AuditLog.study_code.like("RAW-%")).count()
        self.assertEqual(bad_left, 0)
        repaired_rel = (
            self.db.query(AuditLog)
            .filter(AuditLog.action == "RELEASE_FINAL_REPORT", AuditLog.entity_id == 99)
            .first()
        )
        self.assertEqual(repaired_rel.study_code, "GLP2026-RAW1")
        self.assertEqual(repaired_rel.category, "APPROVAL")

        # Turkish action labels (no raw English fallback)
        pres_rel = present_audit_logs(self.db, [rel_log])[0]
        self.assertNotEqual(pres_rel["action_label"], "Release final report")

        # 3. Important 1: Single-commit dedup for RolePermission create & UserRoleMembership delete
        rc = self.client.post(
            "/api/v1/users/roles",
            headers=_auth(self.sysadmin),
            json={"role_code": "AUDIT_TEST_ROLE", "role_label": "Audit Test Rolü", "allowed_menus": ["samples"]},
        )
        self.assertEqual(rc.status_code, 201, rc.text)
        role_logs = self.db.query(AuditLog).filter(AuditLog.entity_name == "RolePermission").all()
        self.assertEqual(len([r for r in role_logs if r.action == "ORM_CREATE"]), 0)
        self.assertTrue(any(r.action == "CREATE_ROLE_PERMISSION" for r in role_logs))
        pres_role = present_audit_logs(self.db, [r for r in role_logs if r.action == "CREATE_ROLE_PERMISSION"])[0]
        self.assertNotEqual(pres_role["action_label"], "Create role permission")

        # 4. Important 2: Previously unaudited export/PDF endpoints now log EXPORT
        exp_plan = self.client.get(
            "/api/v1/planning/export-excel",
            params={"target_date": dt_date(2026, 12, 16).isoformat(), "view": "daily"},
            headers=_auth(self.sysadmin),
        )
        self.assertEqual(exp_plan.status_code, 200, exp_plan.text)
        self.assertTrue(
            self.db.query(AuditLog)
            .filter(AuditLog.action == "EXPORT_OPERATION_PLAN_EXCEL", AuditLog.category == "EXPORT")
            .count()
            >= 1
        )

        from unittest.mock import patch
        from app.api.v1.endpoints import fm084 as fm084_ep

        with patch.object(fm084_ep.settings, "UPLOAD_DIR", str(upload_root)):
            fm_pdf = self.client.get(f"/api/v1/studies/{study.id}/fm084/{fm_doc.id}/pdf", headers=_auth(self.sysadmin))
        self.assertEqual(fm_pdf.status_code, 200, fm_pdf.text)
        self.assertTrue(
            self.db.query(AuditLog)
            .filter(
                AuditLog.action == "EXPORT_DOCUMENT_DOWNLOAD",
                AuditLog.category == "EXPORT",
                AuditLog.study_code == "GLP2026-RAW1",
            )
            .count()
            >= 1
        )

        scan_pdf = self.client.get(
            f"/api/v1/studies/{study.id}/raw-verification/scan-batches/{scan_batch.id}/pdf",
            headers=_auth(self.sysadmin),
        )
        self.assertEqual(scan_pdf.status_code, 200, scan_pdf.text)
        self.assertTrue(
            self.db.query(AuditLog)
            .filter(
                AuditLog.action == "EXPORT_DOCUMENT_DOWNLOAD",
                AuditLog.entity_name == "RawScanBatch",
                AuditLog.study_code == "GLP2026-RAW1",
            )
            .count()
            >= 1
        )

        # 5. Important 3: Strict study_code / actor matching (no GLP2026-1 -> GLP2026-10 leak, no ali -> halil leak)
        #    and confirmed child SampleRecord appears in /filters
        self.db.add_all(
            [
                AuditLog(
                    user_id=None,
                    actor_username="ali",
                    actor_name="Ali Yılmaz",
                    entity_name="SampleRecord",
                    entity_id=1001,
                    action="UPDATE_SAMPLE",
                    study_code="GLP2026-1",
                    category="UPDATE",
                    module="SAMPLES",
                ),
                AuditLog(
                    user_id=None,
                    actor_username="halil",
                    actor_name="Halil Kaya",
                    entity_name="SampleRecord",
                    entity_id=1002,
                    action="UPDATE_SAMPLE",
                    study_code="GLP2026-10",
                    category="UPDATE",
                    module="SAMPLES",
                ),
            ]
        )
        parent_s = SampleRecord(
            study_code="TLP2026-P1",
            intake_request_code="TLP2026-P1",
            glp_type="GLP",
            sponsor_name="Multi Sponsor",
            workflow={},
        )
        self.db.add(parent_s)
        self.db.flush()
        child_s = SampleRecord(
            parent_sample_id=parent_s.id,
            study_code="GLP2026-CHILD1",
            official_study_code="GLP2026-CHILD1",
            intake_request_code=None,
            glp_type="GLP",
            sponsor_name="Multi Sponsor",
            workflow={},
        )
        self.db.add(child_s)
        self.db.commit()

        res_sc1 = self.client.get("/api/v1/audit-logs", params={"study_code": "GLP2026-1"}, headers=_auth(self.sysadmin))
        self.assertEqual(res_sc1.status_code, 200)
        codes_1 = {it["study_code"] for it in res_sc1.json()["items"]}
        self.assertEqual(codes_1, {"GLP2026-1"})

        res_ali = self.client.get("/api/v1/audit-logs", params={"actor": "ali"}, headers=_auth(self.sysadmin))
        self.assertEqual(res_ali.status_code, 200)
        actors_ali = {it["actor"]["username"] for it in res_ali.json()["items"]}
        self.assertEqual(actors_ali, {"ali"})

        flt2 = self.client.get("/api/v1/audit-logs/filters", headers=_auth(self.sysadmin)).json()
        self.assertTrue(any(s["code"] == "GLP2026-CHILD1" for s in flt2["studies"]))


if __name__ == "__main__":
    unittest.main()
