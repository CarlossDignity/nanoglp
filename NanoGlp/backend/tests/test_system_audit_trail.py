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
        legacy = AuditLog(
            user_id=self.sales.id,
            user_email=None,
            entity_name="SampleRecord",
            entity_id=rec.id,
            action="UPDATE_SAMPLE",
            old_values={"sponsor_name": "Eski Sponsor"},
            new_values={"changed": ["sponsor_name"], "sponsor_name": "Legacy Sponsor"},
            reason="ilknur.sales: 'TLP2026-077' numune kaydı güncellendi.",
            timestamp=fixed_ts,
        )
        self.db.add(legacy)
        self.db.commit()
        legacy_id = legacy.id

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


if __name__ == "__main__":
    unittest.main()
