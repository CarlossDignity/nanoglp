"""Clean pilot startup verification: normal startup never seeds demo studies/samples/documents."""
import atexit
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_clean_startup_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(TMP.name).as_posix()}/test_clean_startup.db"
os.environ["UPLOAD_DIR"] = f"{Path(TMP.name).as_posix()}/uploads"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, inspect, text  # noqa: E402
from app.config import settings  # noqa: E402
from app import database as db_mod  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import _initialize_database, app  # noqa: E402
from app.models.calibration import SystemCalibration  # noqa: E402
from app.models.conflict import Conflict  # noqa: E402
from app.models.document import Document  # noqa: E402
from app.models.equipment import Equipment  # noqa: E402
from app.models.role_permission import RolePermission  # noqa: E402
from app.models.room_capacity import AnimalRoomCapacity  # noqa: E402
from app.models.sample import SampleRecord  # noqa: E402
from app.models.study import Study  # noqa: E402
from app.models.study_step import StudyStep  # noqa: E402
from app.models.user import User  # noqa: E402
from app.seed import seed_personnel  # noqa: E402
from app.services.sample_service import (  # noqa: E402
    seed_demo_samples,
    seed_sample_tracking,
    seed_sample_tracking_users,
)
from app.utils.security import create_access_token, get_password_hash  # noqa: E402


class CleanPilotStartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_db_url = settings.DATABASE_URL
        cls._orig_engine = db_mod.engine
        cls._orig_session_local = db_mod.SessionLocal
        from sqlalchemy.orm import sessionmaker

        cls._tmp_db_url = f"sqlite:///{Path(TMP.name).as_posix()}/test_clean_startup.db"
        settings.DATABASE_URL = cls._tmp_db_url
        cls.engine = create_engine(cls._tmp_db_url, connect_args={"check_same_thread": False})
        cls.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=cls.engine)
        db_mod.engine = cls.engine
        db_mod.SessionLocal = cls.SessionLocal

        import app.main as main_mod
        cls._orig_main_engine = main_mod.engine
        cls._orig_main_session_local = main_mod.SessionLocal
        main_mod.engine = cls.engine
        main_mod.SessionLocal = cls.SessionLocal
        atexit.register(cls.engine.dispose)

    @classmethod
    def tearDownClass(cls):
        import app.main as main_mod

        main_mod.engine = cls._orig_main_engine
        main_mod.SessionLocal = cls._orig_main_session_local
        db_mod.engine = cls._orig_engine
        db_mod.SessionLocal = cls._orig_session_local
        settings.DATABASE_URL = cls._orig_db_url
        cls.engine.dispose()

    def setUp(self):
        Base.metadata.drop_all(bind=self.engine)
        Base.metadata.create_all(bind=self.engine)
        self.db = self.SessionLocal()

    def tearDown(self):
        self.db.close()

    def test_default_startup_creates_zero_samples_studies_steps_conflicts_or_documents(self):
        self.assertFalse(settings.SEED_DEMO_SAMPLES)
        Base.metadata.drop_all(bind=self.engine)
        _initialize_database()
        self.db.expire_all()

        self.assertEqual(self.db.query(SampleRecord).count(), 0)
        self.assertEqual(self.db.query(Study).count(), 0)
        self.assertEqual(self.db.query(StudyStep).count(), 0)
        self.assertEqual(self.db.query(Conflict).count(), 0)
        self.assertEqual(self.db.query(Document).count(), 0)

        # Settings, equipment, room capacities, calibrations, role permissions, and users ARE initialized.
        self.assertGreaterEqual(self.db.query(Equipment).count(), 3)
        self.assertEqual(self.db.query(AnimalRoomCapacity).count(), 4)
        self.assertGreater(self.db.query(SystemCalibration).count(), 0)
        self.assertGreaterEqual(self.db.query(RolePermission).count(), 9)
        self.assertGreaterEqual(self.db.query(User).count(), 4)

    def test_production_restarts_upgrade_schema_and_keep_live_values(self):
        self.db.add_all([
            User(
                username="synthetic.tracking",
                full_name="Synthetic tracking user",
                role="SALES",
                is_active=True,
                hashed_password=get_password_hash("synthetic-tracking-password"),
                custom_screen_permissions={"samples": "READ", "planning": "NONE"},
            ),
            User(username="yigit", full_name="Inactive synthetic user", role="SALES", is_active=False),
            RolePermission(
                role_code="SALES",
                role_label="Custom sales role",
                allowed_menus=["samples"],
                screen_permissions={"samples": "READ", "planning": "NONE"},
                is_read_only=True,
            ),
            SampleRecord(study_code="GLP-KEEP-001", workflow={"1": {"done": True}}),
            SystemCalibration(
                template_code="ISO_10993_23_IC", step_order=1, step_name="Custom step",
                start_time="10:37", duration_minutes=91,
            ),
        ])
        payload = b"historical scan"
        with tempfile.TemporaryDirectory() as uploads:
            scan = Path(uploads) / "keep.pdf"
            scan.write_bytes(payload)
            self.db.add(Document(
                original_filename=scan.name,
                stored_filename=scan.name,
                size_bytes=len(payload),
                sha256="0" * 64,
                dossier_key="KEEP-DOSSIER",
            ))
            self.db.commit()

            with self.engine.begin() as conn:
                expected_rows = {}
                for table in ("sample_records", "documents", "role_permissions", "system_calibrations"):
                    expected_rows[table] = conn.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
                conn.exec_driver_sql("ALTER TABLE users DROP COLUMN phone")
                conn.exec_driver_sql("DROP TABLE raw_draft_approvals")
                users_before = conn.execute(text("SELECT * FROM users ORDER BY id")).all()

            def isolated_db():
                with self.SessionLocal() as session:
                    yield session

            app.dependency_overrides[get_db] = isolated_db
            self.addCleanup(lambda: app.dependency_overrides.pop(get_db, None))
            with patch.dict(os.environ, {"ENV": "production"}), patch.object(settings, "SEED_DEMO_SAMPLES", True):
                with TestClient(app) as client:
                    login = client.post("/api/v1/auth/login", json={
                        "username": "synthetic.tracking",
                        "password": "synthetic-tracking-password",
                    })
                    self.assertEqual(login.status_code, 200, login.text)
                    user = login.json()["user"]
                    self.assertEqual(user["role"], "SALES")
                    self.assertEqual(user["allowed_menus"], ["samples"])
                    self.assertEqual(user["screen_permissions"]["samples"], "READ")
                    tracking = client.get("/api/v1/samples", headers={
                        "Authorization": f"Bearer {login.json()['access_token']}",
                    })
                    self.assertEqual(tracking.status_code, 200, tracking.text)
                    self.assertIn("GLP-KEEP-001", tracking.text)
                _initialize_database()

            schema = inspect(self.engine)
            self.assertIn("phone", {col["name"] for col in schema.get_columns("users")})
            self.assertTrue(schema.has_table("raw_draft_approvals"))
            with self.engine.connect() as conn:
                columns = ", ".join(col["name"] for col in schema.get_columns("users") if col["name"] != "phone")
                self.assertEqual(
                    conn.execute(text(f"SELECT {columns} FROM users ORDER BY id")).all(),
                    users_before,
                )
                for table, rows in expected_rows.items():
                    self.assertEqual(conn.execute(text(f"SELECT * FROM {table} ORDER BY id")).all(), rows)
            self.assertEqual(scan.read_bytes(), payload)

    def test_production_missing_database_is_not_created(self):
        import app.main as main_mod

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "not-mounted.db"
            bind = create_engine(f"sqlite:///{path.as_posix()}")
            try:
                with patch.object(main_mod, "engine", bind), patch.dict(os.environ, {"ENV": "production"}):
                    with self.assertRaisesRegex(RuntimeError, "bulunamadı veya boş"):
                        _initialize_database()
                    self.assertFalse(path.exists())
                    with bind.begin() as conn:
                        conn.exec_driver_sql("CREATE TABLE unrelated (id INTEGER)")
                    with self.assertRaisesRegex(RuntimeError, "NanoGLP kullanıcı ve numune tabloları"):
                        _initialize_database()
                    self.assertEqual(inspect(bind).get_table_names(), ["unrelated"])
            finally:
                bind.dispose()

    def test_failed_production_schema_upgrade_rolls_back_added_columns(self):
        with self.engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE users DROP COLUMN phone")
        with patch.dict(os.environ, {"ENV": "production"}):
            with patch.object(Base.metadata, "create_all", side_effect=RuntimeError("test migration failure")):
                with self.assertRaisesRegex(RuntimeError, "test migration failure"):
                    _initialize_database()
        self.assertNotIn("phone", {col["name"] for col in inspect(self.engine).get_columns("users")})

    def test_user_seeding_and_demo_sample_seeding_are_separated(self):
        users_added = seed_sample_tracking_users(self.db)
        self.assertEqual(users_added, 4)
        self.assertEqual(self.db.query(SampleRecord).count(), 0)

        res_no_samples = seed_sample_tracking(self.db, include_samples=False)
        self.assertEqual(res_no_samples, {"users": 0, "samples": 0})
        self.assertEqual(self.db.query(SampleRecord).count(), 0)

        res_with_samples = seed_sample_tracking(self.db, include_samples=True)
        self.assertEqual(res_with_samples, {"users": 0, "samples": 6})
        self.assertEqual(self.db.query(SampleRecord).count(), 6)
        self.assertEqual(seed_demo_samples(self.db), 0)

    def test_empty_environment_endpoints_report_zero_and_preserve_user_contacts_across_restart(self):
        Base.metadata.drop_all(bind=self.engine)
        _initialize_database()
        users = seed_personnel(self.db)
        tfm = next(u for u in users if u.username == "emine")
        sd = next(u for u in users if u.username == "ezgi")
        sd.email = "ezgi.pilot@nanolab.test"
        sd.phone = "+90 555 000 11 22"
        self.db.commit()
        pw_hash = sd.hashed_password

        # Repeat startup migration/initialization to simulate server restart on clean pilot DB.
        _initialize_database()
        self.db.expire_all()

        sd_after = self.db.query(User).filter(User.username == "ezgi").one()
        self.assertEqual(sd_after.email, "ezgi.pilot@nanolab.test")
        self.assertEqual(sd_after.phone, "+90 555 000 11 22")
        self.assertEqual(sd_after.hashed_password, pw_hash)
        self.assertEqual(self.db.query(SampleRecord).count(), 0)
        self.assertEqual(self.db.query(Study).count(), 0)

        def isolated_db():
            with self.SessionLocal() as s:
                yield s

        app.dependency_overrides[get_db] = isolated_db
        self.addCleanup(lambda: app.dependency_overrides.pop(get_db, None))
        headers = {"Authorization": f"Bearer {create_access_token({'sub': str(tfm.id), 'role': tfm.role.value})}"}
        with TestClient(app) as client:
            summary = client.get("/api/v1/planning/summary", headers=headers)
            self.assertEqual(summary.status_code, 200)
            s_body = summary.json()
            for key in (
                "active_studies",
                "draft_studies",
                "ongoing_studies",
                "ongoing_in_experiment",
                "ongoing_in_reporting",
                "ongoing_overdue_draft",
                "critical_conflicts",
                "confirmed_conflicts",
                "missing_info_conflicts",
                "open_conflicts",
                "todays_tasks",
                "total_planned_tasks",
                "active_pending_tasks",
                "completed_tasks",
            ):
                self.assertEqual(s_body[key], 0, f"Expected {key}=0, got {s_body[key]}")

            cal = client.get("/api/v1/planning/calendar", headers=headers)
            self.assertEqual(cal.status_code, 200)
            self.assertEqual(cal.json()["studies"], [])
            self.assertEqual(cal.json()["all_steps"], [])

            samples = client.get("/api/v1/samples", headers=headers)
            self.assertEqual(samples.status_code, 200)
            samp_body = samples.json()
            self.assertEqual(samp_body["items"], [])
            self.assertEqual(samp_body["summary"]["total"], 0)
            self.assertEqual(samp_body["summary"]["ongoing_in_experiment"], 0)
            self.assertEqual(samp_body["summary"]["ongoing_in_reporting"], 0)
            self.assertEqual(samp_body["summary"]["ongoing_overdue_draft"], 0)
            self.assertEqual(samp_body["summary"]["next_glp_code"], "GLP2026-001")
            self.assertEqual(samp_body["summary"]["next_non_glp_code"], "NGLP-2026-001")

            nxt = client.get("/api/v1/samples/next-code", headers=headers)
            self.assertEqual(nxt.status_code, 200)
            self.assertEqual(
                nxt.json(),
                {"next_glp_code": "GLP2026-001", "next_non_glp_code": "NGLP-2026-001"},
            )

            docs = client.get("/api/v1/documents", headers=headers)
            self.assertEqual(docs.status_code, 200)
            self.assertEqual(docs.json(), [])

            dossiers = client.get("/api/v1/documents/dossiers", headers=headers)
            self.assertEqual(dossiers.status_code, 200)
            self.assertEqual(dossiers.json()["default_dossier_key"], "DOSSIER-DEFAULT")
            self.assertEqual(dossiers.json()["dossiers"], [])

    def _setup_client_with_tfm(self):
        Base.metadata.drop_all(bind=self.engine)
        _initialize_database()
        users = seed_personnel(self.db)
        tfm = next(u for u in users if u.username == "emine")

        def isolated_db():
            with self.SessionLocal() as s:
                yield s

        app.dependency_overrides[get_db] = isolated_db
        self.addCleanup(lambda: app.dependency_overrides.pop(get_db, None))
        headers = {"Authorization": f"Bearer {create_access_token({'sub': str(tfm.id), 'role': tfm.role.value})}"}
        return headers

    def test_single_study_document_returns_only_source_study_code_and_preserves_existing_dossier_links(self):
        from unittest.mock import patch
        from app.services import document_parser as dp

        headers = self._setup_client_with_tfm()

        # Even if a single-study document uses code GLP2026-026, unmentioned 024/031/034 codes must NOT be added.
        def fake_single_study_llm(_messages):
            return {
                "doc_category": "CONTRACT_ORDER",
                "doc_summary": "Tek çalışmalı pilot sözleşme",
                "study_codes": ["GLP2026-026"],
                "primary_study_code": "GLP2026-026",
                "study_code_mappings": [
                    {
                        "study_code": "GLP2026-026",
                        "test_type": "Subkutan İmplantasyon Testi",
                        "guideline": "ISO 10993-6",
                    }
                ],
                "test_type": "Subkutan İmplantasyon Testi",
                "guideline": "ISO 10993-6",
                "sponsor_name": "Pilot Medikal A.Ş.",
                "test_item_name": "Titanyum Vida",
                "warnings": [],
            }

        with patch.object(dp, "_llm_call", new=fake_single_study_llm), TestClient(app) as client:
            up = client.post(
                "/api/v1/documents/upload",
                headers=headers,
                files={"file": ("Pilot_Sozlesme.txt", b"GLP2026-026 ISO 10993-6 Titanyum Vida", "text/plain")},
            )
            self.assertEqual(up.status_code, 200, up.text)
            self.assertEqual(up.json()["dossier_key"], "DOSSIER-DEFAULT")

            dos = client.get("/api/v1/documents/dossier", headers=headers)
            self.assertEqual(dos.status_code, 200, dos.text)
            dos_json = dos.json()
            self.assertEqual(dos_json["dossier_key"], "DOSSIER-DEFAULT")
            self.assertEqual(dos_json["study_codes"], ["GLP2026-026"])
            for ghost_code in ("GLP2026-024", "GLP2026-031", "GLP2026-034"):
                self.assertNotIn(ghost_code, dos_json["study_codes"])
            self.assertEqual(len(dos_json["study_code_mappings"]), 1)
            self.assertEqual(dos_json["study_code_mappings"][0]["test_type"], "Subkutan İmplantasyon Testi")
            self.assertEqual(dos_json["study_code_mappings"][0]["guideline"], "ISO 10993-6")
            self.assertEqual(dos_json["study_code_mappings"][0]["suggested_template_code"], "ISO_10993_6_IMP")

            # Existing document folder associations must remain untouched across startup/restart.
            up_custom = client.post(
                "/api/v1/documents/upload?dossier_key=DOSSIER-PILOT-A&dossier_label=Pilot+Klasoru+A",
                headers=headers,
                files={"file": ("Atama.txt", b"GLP2026-026 SD Atama", "text/plain")},
            )
            self.assertEqual(up_custom.status_code, 200, up_custom.text)
            _initialize_database()
            self.db.expire_all()
            saved_custom = self.db.query(Document).filter(Document.id == up_custom.json()["id"]).one()
            self.assertEqual(saved_custom.dossier_key, "DOSSIER-PILOT-A")
            self.assertEqual(saved_custom.dossier_label, "Pilot Klasoru A")

    def test_contract_and_tiis_with_different_filenames_both_contribute_without_losing_lot(self):
        from unittest.mock import patch
        from app.services import document_parser as dp

        headers = self._setup_client_with_tfm()

        responses = iter(
            [
                {
                    "doc_category": "CONTRACT_ORDER",
                    "doc_summary": "Sözleşme (IMG_20261027_ adıyla taranmış)",
                    "study_codes": ["GLP2026-001"],
                    "primary_study_code": "GLP2026-001",
                    "sponsor_name": "Kuzey Biyomedikal A.Ş.",
                    "sponsor_contact": "iletisim@kuzeybio.test",
                    "test_type": "İntrakütanöz Reaktivite Testi",
                    "guideline": "ISO 10993-23",
                    "lot_batch_no": None,
                    "warnings": [],
                },
                {
                    "doc_category": "TIIS_FORM",
                    "doc_summary": "Normal dosya adlı TIIS formu",
                    "study_codes": ["GLP2026-001"],
                    "primary_study_code": "GLP2026-001",
                    "test_item_name": "Biyo-Emilebilir Hemostatik Sünger",
                    "lot_batch_no": "LOT-KUZEY-2026-01",
                    "manufacture_date": "2026-02-01",
                    "expiry_date": "2029-02-01",
                    "storage_conditions": "15-25 C kuru ortam",
                    "extraction_polar": True,
                    "extraction_polar_solvent": "%0.9 NaCl",
                    "warnings": [],
                },
            ]
        )

        with patch.object(dp, "_llm_call", side_effect=lambda _m: next(responses)), TestClient(app) as client:
            r1 = client.post(
                "/api/v1/documents/upload",
                headers=headers,
                files={"file": ("IMG_20261027_0007.txt", b"GLP2026-001 Kuzey Biyomedikal", "text/plain")},
            )
            self.assertEqual(r1.status_code, 200, r1.text)
            r2 = client.post(
                "/api/v1/documents/upload",
                headers=headers,
                files={"file": ("TIIS_Formu_Gercek.txt", b"GLP2026-001 LOT-KUZEY-2026-01", "text/plain")},
            )
            self.assertEqual(r2.status_code, 200, r2.text)

            dos = client.get("/api/v1/documents/dossier", headers=headers).json()
            self.assertEqual(dos["total_documents"], 2)
            self.assertEqual(dos["study_codes"], ["GLP2026-001"])
            mf = dos["merged_fields"]
            self.assertEqual(mf["sponsor_name"]["value"], "Kuzey Biyomedikal A.Ş.")
            self.assertEqual(mf["sponsor_name"]["source_filename"], "IMG_20261027_0007.txt")
            self.assertEqual(mf["lot_batch_no"]["value"], "LOT-KUZEY-2026-01")
            self.assertEqual(mf["lot_batch_no"]["source_filename"], "TIIS_Formu_Gercek.txt")
            self.assertEqual(mf["test_item_name"]["value"], "Biyo-Emilebilir Hemostatik Sünger")
            self.assertEqual(mf["test_item_name"]["source_filename"], "TIIS_Formu_Gercek.txt")

    def test_demo_product_or_lot_text_cannot_override_authoritative_source_priority(self):
        from unittest.mock import patch
        from app.services import document_parser as dp

        headers = self._setup_client_with_tfm()

        responses = iter(
            [
                {
                    "doc_category": "CONTRACT_ORDER",
                    "doc_summary": "Örnek ürün/lot metni içeren düşük öncelikli belge",
                    "study_codes": ["GLP2026-002"],
                    "primary_study_code": "GLP2026-002",
                    "sponsor_name": "Gerçek Sponsor Ltd.",
                    "test_item_name": "Hyaluronik Asit HA 30 mg/ml",
                    "lot_batch_no": "EDC-NO-230586",
                    "warnings": [],
                },
                {
                    "doc_category": "TIIS_FORM",
                    "doc_summary": "Birincil kaynak TIIS formu",
                    "study_codes": ["GLP2026-002"],
                    "primary_study_code": "GLP2026-002",
                    "test_item_name": "Merken Aqua Kardiyak Kateter",
                    "lot_batch_no": "LOT-TIIS-9988",
                    "warnings": [],
                },
            ]
        )

        with patch.object(dp, "_llm_call", side_effect=lambda _m: next(responses)), TestClient(app) as client:
            client.post(
                "/api/v1/documents/upload",
                headers=headers,
                files={"file": ("Sozlesme_Ek.txt", b"GLP2026-002 Hyaluronik Asit EDC-NO-230586", "text/plain")},
            )
            client.post(
                "/api/v1/documents/upload",
                headers=headers,
                files={"file": ("TIIS_Birincil.txt", b"GLP2026-002 Merken Aqua Kardiyak Kateter LOT-TIIS-9988", "text/plain")},
            )

            dos = client.get("/api/v1/documents/dossier", headers=headers).json()
            mf = dos["merged_fields"]
            # TIIS_FORM has higher priority than CONTRACT_ORDER for both test_item_name and lot_batch_no.
            self.assertEqual(mf["test_item_name"]["value"], "Merken Aqua Kardiyak Kateter")
            self.assertEqual(mf["test_item_name"]["doc_category"], "TIIS_FORM")
            self.assertEqual(mf["test_item_name"]["source_filename"], "TIIS_Birincil.txt")
            self.assertEqual(mf["lot_batch_no"]["value"], "LOT-TIIS-9988")
            self.assertEqual(mf["lot_batch_no"]["doc_category"], "TIIS_FORM")
            self.assertEqual(mf["lot_batch_no"]["source_filename"], "TIIS_Birincil.txt")

    def test_production_upgrade_adds_template_version_and_cyto_tables_without_mutating_legacy_rows(self):
        from app.models.calibration import SystemCalibration
        from app.models.study import StudyStatus
        from app.models.user import UserRole

        self.db.add(User(
            username="live_sd", email="live_sd@example.com", full_name="Live SD",
            hashed_password=get_password_hash("Live1234!"), role=UserRole.STUDY_DIRECTOR, is_active=True,
        ))
        self.db.commit()
        sd = self.db.query(User).filter_by(username="live_sd").one()

        self.db.add(SampleRecord(
            study_code="GLP2026-LIVE-IC", glp_type="GLP", template_code="ISO_10993_23_IC",
            test_item_name="Live Item", stored_status="PLANNED",
        ))
        self.db.add(Study(
            study_code="GLP2026-LIVE-IC", title="Live IC Study", test_item_name="Live Item",
            template_code="ISO_10993_23_IC", study_director_id=sd.id, status=StudyStatus.APPROVED,
        ))
        for idx in range(1, 5):
            self.db.add(SystemCalibration(
                template_code="ISO_10993_5_CYTO", step_order=idx, study_day=idx - 1,
                step_name=f"Legacy CYTO {idx}", category="LAB", start_time="09:00", duration_minutes=60,
            ))
        self.db.commit()

        with self.engine.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE studies DROP COLUMN template_version")
            conn.exec_driver_sql("ALTER TABLE sample_records DROP COLUMN template_version")
            conn.exec_driver_sql("DROP TABLE cytotoxicity_plate_versions")
            conn.exec_driver_sql("DROP TABLE cytotoxicity_plate_records")
            conn.exec_driver_sql("DROP TABLE study_approval_steps")
            cals_before = conn.execute(text("SELECT template_code, step_order, step_name FROM system_calibrations ORDER BY id")).all()

        with patch.dict(os.environ, {"ENV": "production"}):
            _initialize_database()

        schema = inspect(self.engine)
        self.assertIn("template_version", {c["name"] for c in schema.get_columns("studies")})
        self.assertIn("template_version", {c["name"] for c in schema.get_columns("sample_records")})
        self.assertTrue(schema.has_table("cytotoxicity_plate_records"))
        self.assertTrue(schema.has_table("cytotoxicity_plate_versions"))
        self.assertTrue(schema.has_table("study_approval_steps"))

        with self.engine.connect() as conn:
            cals_after = conn.execute(text("SELECT template_code, step_order, step_name FROM system_calibrations ORDER BY id")).all()
            self.assertEqual(cals_before, cals_after)
            st_row = conn.execute(text("SELECT study_code, template_code, template_version FROM studies WHERE study_code='GLP2026-LIVE-IC'")).one()
            self.assertEqual(st_row[1], "ISO_10993_23_IC")
            self.assertIsNone(st_row[2])


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        TMP.cleanup()
