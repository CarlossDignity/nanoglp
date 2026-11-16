"""Clean pilot startup verification: normal startup never seeds demo studies/samples/documents."""
import atexit
import os
from pathlib import Path
import sys
import tempfile
import unittest

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_clean_startup_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(TMP.name).as_posix()}/test_clean_startup.db"
os.environ["UPLOAD_DIR"] = f"{Path(TMP.name).as_posix()}/uploads"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from app.config import settings  # noqa: E402
from app import database as db_mod  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import _ensure_sqlite_columns, app  # noqa: E402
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
from app.utils.security import create_access_token  # noqa: E402


class CleanPilotStartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_db_url = settings.DATABASE_URL
        cls._orig_engine = db_mod.engine
        cls._orig_session_local = db_mod.SessionLocal
        from sqlalchemy import create_engine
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
        _ensure_sqlite_columns()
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
        _ensure_sqlite_columns()
        users = seed_personnel(self.db)
        tfm = next(u for u in users if u.username == "emine")
        sd = next(u for u in users if u.username == "ezgi")
        sd.email = "ezgi.pilot@nanolab.test"
        sd.phone = "+90 555 000 11 22"
        self.db.commit()
        pw_hash = sd.hashed_password

        # Repeat startup migration/initialization to simulate server restart on clean pilot DB.
        _ensure_sqlite_columns()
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
            pkg_list = dossiers.json()["dossiers"]
            self.assertEqual(len(pkg_list), 1)
            self.assertEqual(pkg_list[0]["document_count"], 0)
            self.assertEqual(pkg_list[0]["study_codes"], [])
            self.assertNotIn("ELISA TIBBI", pkg_list[0]["dossier_label"])


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        TMP.cleanup()
