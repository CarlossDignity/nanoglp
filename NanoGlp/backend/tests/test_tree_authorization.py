"""TDD tests for Tree-Based Authorization & Per-User Capability Overrides."""
from __future__ import annotations

import atexit
import os
import sys
import tempfile
import unittest
from pathlib import Path

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_tree_auth_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(TMP.name).as_posix()}/test_tree_auth.db"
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
from app.models.role_permission import RolePermission, ensure_default_role_permissions  # noqa: E402
from app.models.user import User  # noqa: E402
from app.utils.security import create_access_token, get_password_hash  # noqa: E402


def _auth_header(user: User) -> dict[str, str]:
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": role_val})
    return {"Authorization": f"Bearer {token}"}


class TreeAuthorizationCatalogTests(unittest.TestCase):
    def test_01_catalog_integrity_and_backwards_compatible_defaults(self):
        from app.models.role_permission import ALL_MENU_KEYS, DEFAULT_ROLE_PERMISSIONS
        from app.services.permission_catalog import (
            CAPABILITY_BY_KEY,
            CAPABILITY_CATEGORIES,
            CAPABILITY_DEFINITIONS,
            DEFAULT_DEPARTMENT_NODES,
            DEFAULT_ROLE_TREE_META,
            VALID_CAPABILITY_KEYS,
            default_capabilities_for_role,
            get_permission_catalog_payload,
            normalize_custom_capabilities,
            normalize_role_capabilities,
        )

        # 3 categories, 36 unique capabilities
        self.assertEqual([c["key"] for c in CAPABILITY_CATEGORIES], ["sales_workflow", "planning_lab", "data_visibility"])
        self.assertEqual(len(CAPABILITY_DEFINITIONS), 36)
        self.assertEqual(len(VALID_CAPABILITY_KEYS), 36)
        self.assertEqual(len(CAPABILITY_BY_KEY), 36)

        valid_screens = {m["key"] for m in ALL_MENU_KEYS}
        for cap in CAPABILITY_DEFINITIONS:
            self.assertIn(cap["parent_screen"], valid_screens, f"Invalid parent_screen on {cap['key']}")
            self.assertIn(cap["access_mode"], ("WRITE", "READ", "ANY_NON_NONE"))
            self.assertIn(cap["kind"], ("workflow", "action", "visibility"))

        # 7 default department nodes including separate Management & Sales
        dept_codes = [d["role_code"] for d in DEFAULT_DEPARTMENT_NODES]
        self.assertIn("DEPT_MANAGEMENT", dept_codes)
        self.assertIn("DEPT_SALES", dept_codes)
        self.assertIn("DEPT_PLANNING_INTAKE", dept_codes)
        self.assertIn("DEPT_LAB", dept_codes)
        self.assertIn("DEPT_REPORTING", dept_codes)
        self.assertIn("DEPT_SYSTEM", dept_codes)
        self.assertIn("DEPT_LEGACY", dept_codes)

        # SALES_MANAGER exists in defaults and lives under DEPT_SALES
        default_codes = {r["role_code"] for r in DEFAULT_ROLE_PERMISSIONS}
        self.assertIn("SALES_MANAGER", default_codes)
        self.assertEqual(DEFAULT_ROLE_TREE_META["SALES_MANAGER"]["parent_role_code"], "DEPT_SALES")
        self.assertEqual(DEFAULT_ROLE_TREE_META["EXECUTIVE"]["parent_role_code"], "DEPT_MANAGEMENT")

        # GLP & security default invariants
        lab_mgr_caps = default_capabilities_for_role("GLP_LAB_MANAGER")
        self.assertFalse(lab_mgr_caps["studies.raw_data_entry"])
        self.assertFalse(lab_mgr_caps["studies.raw_data_verify"])
        self.assertTrue(lab_mgr_caps["workflow.step_05"])
        self.assertTrue(lab_mgr_caps["planning.prepare_schedule"])

        sysadmin_caps = default_capabilities_for_role("SYSADMIN")
        self.assertTrue(sysadmin_caps["visibility.audit_logs"])
        self.assertTrue(sysadmin_caps["sample.delete"])
        self.assertFalse(sysadmin_caps["glp.sd_sign"])
        self.assertFalse(sysadmin_caps["glp.qa_sign"])

        admin_caps = default_capabilities_for_role("ADMIN")
        self.assertFalse(admin_caps["visibility.audit_logs"])
        self.assertFalse(admin_caps["glp.sd_sign"])
        self.assertFalse(admin_caps["glp.qa_sign"])

        # Backwards compatibility for legacy roles & partial/None dicts
        glptotlp_caps = normalize_role_capabilities(None, "GLPTOTLP")
        self.assertTrue(glptotlp_caps["sample.assign_study_code"])
        self.assertFalse(glptotlp_caps["sample.delete"])

        # Partial dict merges missing keys from catalog defaults
        partial = normalize_role_capabilities({"sample.cancel": False}, "SALES")
        self.assertFalse(partial["sample.cancel"])
        self.assertTrue(partial["workflow.step_01"])

        # Custom override normalizer rejects invalid keys/values
        custom = normalize_custom_capabilities({
            "sample.assign_study_code": "allow",
            "visibility.financials": "DENY",
            "unknown.key": "ALLOW",
            "sample.cancel": "INVALID",
        })
        self.assertEqual(custom, {"sample.assign_study_code": "ALLOW", "visibility.financials": "DENY"})

        payload = get_permission_catalog_payload()
        self.assertEqual(len(payload["screens"]), 9)
        self.assertEqual(len(payload["categories"]), 3)
        self.assertEqual(sum(len(c["capabilities"]) for c in payload["categories"]), 36)

    def test_02_legacy_null_columns_upgrade_and_non_seeding_prod_map(self):
        from app.database import Base
        from app.models.role_permission import RolePermission, get_role_permission_map
        from app.models.user import User

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy_upgrade.db"
            eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
            try:
                Base.metadata.create_all(bind=eng)
                Session = sessionmaker(bind=eng)
                with Session() as db:
                    # Insert legacy row with NULL tree & capability columns
                    legacy = RolePermission(
                        role_code="SALES",
                        role_label="Satış Sorumlusu",
                        allowed_menus=["samples"],
                        screen_permissions={"samples": "WRITE"},
                        is_read_only=False,
                        is_system=True,
                        parent_role_code=None,
                        node_type=None,
                        sort_order=None,
                        capability_permissions=None,
                    )
                    db.add(legacy)
                    db.commit()

                    # Reading map must NOT insert new DB rows (live startup safety)
                    before_count = db.query(RolePermission).count()
                    perm_map = get_role_permission_map(db)
                    after_count = db.query(RolePermission).count()
                    self.assertEqual(before_count, 1)
                    self.assertEqual(after_count, 1)

                    # Merged map has DEPT_SALES, SALES_MANAGER, and normalized legacy SALES capabilities
                    self.assertIn("DEPT_SALES", perm_map)
                    self.assertIn("SALES_MANAGER", perm_map)
                    sales_row = perm_map["SALES"]
                    self.assertEqual(sales_row.parent_role_code, "DEPT_SALES")
                    self.assertEqual(sales_row.node_type, "GROUP")
                    self.assertTrue(sales_row.capability_permissions["workflow.step_01"])
                    self.assertTrue(sales_row.capability_permissions["visibility.financials"])

                    # User column exists and accepts custom_capability_permissions
                    u = User(
                        username="test.legacy",
                        full_name="Test Legacy",
                        role="SALES",
                        custom_capability_permissions={"visibility.financials": "DENY"},
                    )
                    db.add(u)
                    db.commit()
                    db.refresh(u)
                    self.assertEqual(u.custom_capability_permissions, {"visibility.financials": "DENY"})
            finally:
                eng.dispose()


class TreeAuthorizationEngineAndApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db_url = f"sqlite:///{Path(TMP.name).as_posix()}/test_tree_api.db"
        cls.engine = create_engine(db_url, connect_args={"check_same_thread": False})
        cls.Session = sessionmaker(bind=cls.engine, autoflush=False, autocommit=False)
        Base.metadata.create_all(bind=cls.engine)
        atexit.register(cls.engine.dispose)

        def _override_db():
            db = cls.Session()
            try:
                yield db
            finally:
                db.close()

        cls._prev_override = fastapi_app.dependency_overrides.get(get_db)
        fastapi_app.dependency_overrides[get_db] = _override_db
        cls.client = TestClient(fastapi_app)

    @classmethod
    def tearDownClass(cls):
        if cls._prev_override is None:
            fastapi_app.dependency_overrides.pop(get_db, None)
        else:
            fastapi_app.dependency_overrides[get_db] = cls._prev_override
        cls.engine.dispose()

    def setUp(self):
        Base.metadata.drop_all(bind=self.engine)
        Base.metadata.create_all(bind=self.engine)
        with self.Session() as db:
            ensure_default_role_permissions(db)
            pw = get_password_hash("Test1234!")
            self.sysadmin = User(username="yigit", full_name="Yiğit Kadir", role="SYSADMIN", hashed_password=pw, is_active=True)
            self.legacy_admin = User(username="legacy.admin", full_name="Legacy Admin", role="ADMIN", hashed_password=pw, is_active=True)
            self.delegated_hr = User(
                username="hr.writer",
                full_name="HR Writer",
                role="SALES",
                custom_screen_permissions={"users": "WRITE"},
                hashed_password=pw,
                is_active=True,
            )
            self.umut = User(
                username="umut.tby",
                full_name="Umut TBY",
                role="PLANNING_COORDINATOR",
                custom_capability_permissions={"sample.assign_study_code": "ALLOW"},
                hashed_password=pw,
                is_active=True,
            )
            self.anoop = User(
                username="anoop.tby",
                full_name="Anoop TBY",
                role="PLANNING_COORDINATOR",
                custom_screen_permissions={"planning": "WRITE"},
                custom_capability_permissions={"planning.prepare_schedule": "ALLOW", "sample.assign_study_code": "DENY"},
                hashed_password=pw,
                is_active=True,
            )
            self.selin = User(
                username="selin.balcan",
                full_name="Selin Balcan",
                role="STUDY_DIRECTOR",
                custom_capability_permissions={"sample.export_excel": "DENY"},
                hashed_password=pw,
                is_active=True,
            )
            self.selin.replace_roles(["STUDY_DIRECTOR", "QA"])
            self.closed_samples = User(
                username="closed.samples",
                full_name="Closed Samples User",
                role="TECHNICIAN",
                custom_screen_permissions={"samples": "NONE"},
                hashed_password=pw,
                is_active=True,
            )
            db.add_all([self.sysadmin, self.legacy_admin, self.delegated_hr, self.umut, self.anoop, self.selin, self.closed_samples])
            db.commit()
            for u in (self.sysadmin, self.legacy_admin, self.delegated_hr, self.umut, self.anoop, self.selin, self.closed_samples):
                db.refresh(u)

    def test_03_multi_group_union_allow_and_deny_precedence(self):
        from app.utils.security import enrich_user_with_permissions, has_capability

        with self.Session() as db:
            selin = enrich_user_with_permissions(db.get(User, self.selin.id), db)
            # Selin inherits union of STUDY_DIRECTOR + QA
            self.assertTrue(selin.inherited_capabilities["glp.sd_sign"])
            self.assertTrue(selin.inherited_capabilities["glp.qa_sign"])
            self.assertTrue(selin.inherited_capabilities["sample.export_excel"])
            # Personal DENY beats both groups
            self.assertFalse(selin.effective_capabilities["sample.export_excel"])
            self.assertFalse(has_capability(selin, "sample.export_excel"))

            # Umut vs Anoop in same PLANNING_COORDINATOR group
            umut = enrich_user_with_permissions(db.get(User, self.umut.id), db)
            anoop = enrich_user_with_permissions(db.get(User, self.anoop.id), db)
            self.assertTrue(has_capability(umut, "sample.assign_study_code"))
            self.assertFalse(has_capability(umut, "planning.prepare_schedule"))
            self.assertFalse(has_capability(anoop, "sample.assign_study_code"))
            self.assertTrue(has_capability(anoop, "planning.prepare_schedule"))

            # SYSADMIN keeps users:WRITE & visibility.audit_logs without forcing glp.sd_sign/qa_sign
            sa = enrich_user_with_permissions(db.get(User, self.sysadmin.id), db)
            self.assertEqual(sa.screen_permissions["users"], "WRITE")
            self.assertTrue(has_capability(sa, "visibility.audit_logs"))
            self.assertFalse(sa.effective_capabilities["glp.sd_sign"])
            self.assertFalse(sa.effective_capabilities["glp.qa_sign"])

    def test_04_samples_none_override_not_clobbered_by_session_user(self):
        res_me = self.client.get("/api/v1/auth/me", headers=_auth_header(self.closed_samples))
        self.assertEqual(res_me.status_code, 200, res_me.text)
        body = res_me.json()
        self.assertEqual(body["screen_permissions"]["samples"], "NONE")
        self.assertNotIn("samples", body["allowed_menus"])

    def test_05_auth_tree_crud_cycle_guard_and_strict_sysadmin_boundary(self):
        sa_h = _auth_header(self.sysadmin)
        admin_h = _auth_header(self.legacy_admin)
        hr_h = _auth_header(self.delegated_hr)

        # Catalog endpoint open to authenticated users
        cat_res = self.client.get("/api/v1/users/permission-catalog", headers=_auth_header(self.umut))
        self.assertEqual(cat_res.status_code, 200, cat_res.text)
        self.assertEqual(len(cat_res.json()["screens"]), 9)
        self.assertEqual(sum(len(c["capabilities"]) for c in cat_res.json()["categories"]), 36)

        # Auth tree endpoint returns departments -> groups -> users with Selin in two branches
        tree_res = self.client.get("/api/v1/users/auth-tree", headers=sa_h)
        self.assertEqual(tree_res.status_code, 200, tree_res.text)
        tree_data = tree_res.json()
        root_codes = [n["role_code"] for n in tree_data["tree"]]
        self.assertIn("DEPT_MANAGEMENT", root_codes)
        self.assertIn("DEPT_SALES", root_codes)
        self.assertIn("DEPT_PLANNING_INTAKE", root_codes)
        self.assertIn("DEPT_LAB", root_codes)
        self.assertIn("DEPT_REPORTING", root_codes)

        # Strict SYSADMIN boundary: legacy ADMIN and non-SYSADMIN users:WRITE blocked on role CRUD
        for forbidden_h in (admin_h, hr_h):
            r = self.client.post(
                "/api/v1/users/roles",
                headers=forbidden_h,
                json={"role_code": "CUSTOM_SUB", "role_label": "Özel Alt Grup", "parent_role_code": "DEPT_SALES"},
            )
            self.assertEqual(r.status_code, 403, r.text)

        # Non-SYSADMIN users:WRITE can update profile when custom_capability_permissions is omitted or unchanged
        ok_profile = self.client.put(
            f"/api/v1/users/{self.umut.id}",
            headers=hr_h,
            json={"full_name": "Umut TBY Güncel", "custom_capability_permissions": {"sample.assign_study_code": "ALLOW"}},
        )
        self.assertEqual(ok_profile.status_code, 200, ok_profile.text)
        # ...but changing custom_capability_permissions is 403 for non-SYSADMIN!
        deny_cap_edit = self.client.put(
            f"/api/v1/users/{self.umut.id}",
            headers=hr_h,
            json={"custom_capability_permissions": {"sample.delete": "ALLOW"}},
        )
        self.assertEqual(deny_cap_edit.status_code, 403, deny_cap_edit.text)

        # SYSADMIN creates nested custom groups and tests cycle & delete guards
        c1 = self.client.post(
            "/api/v1/users/roles",
            headers=sa_h,
            json={
                "role_code": "CUSTOM_PARENT",
                "role_label": "Özel Dal",
                "parent_role_code": "DEPT_SALES",
                "node_type": "GROUP",
                "capability_permissions": {"workflow.step_01": True, "visibility.financials": False},
            },
        )
        self.assertEqual(c1.status_code, 201, c1.text)
        c2 = self.client.post(
            "/api/v1/users/roles",
            headers=sa_h,
            json={"role_code": "CUSTOM_CHILD", "role_label": "Özel Alt", "parent_role_code": "CUSTOM_PARENT"},
        )
        self.assertEqual(c2.status_code, 201, c2.text)

        # Self-parenting & descendant cycle both return 400
        self.assertEqual(
            self.client.put("/api/v1/users/roles/CUSTOM_PARENT", headers=sa_h, json={"parent_role_code": "CUSTOM_PARENT"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.put("/api/v1/users/roles/CUSTOM_PARENT", headers=sa_h, json={"parent_role_code": "CUSTOM_CHILD"}).status_code,
            400,
        )
        # Deleting parent with children returns 400
        self.assertEqual(self.client.delete("/api/v1/users/roles/CUSTOM_PARENT", headers=sa_h).status_code, 400)
        # Deleting leaf then parent succeeds
        self.assertEqual(self.client.delete("/api/v1/users/roles/CUSTOM_CHILD", headers=sa_h).status_code, 200)
        self.assertEqual(self.client.delete("/api/v1/users/roles/CUSTOM_PARENT", headers=sa_h).status_code, 200)

        # SYSADMIN updates user custom_capability_permissions and AuditLog captures old -> new diff
        upd = self.client.put(
            f"/api/v1/users/{self.umut.id}",
            headers=sa_h,
            json={"custom_capability_permissions": {"sample.assign_study_code": "ALLOW", "visibility.financials": "DENY"}},
        )
        self.assertEqual(upd.status_code, 200, upd.text)
        self.assertEqual(upd.json()["custom_capability_permissions"], {"sample.assign_study_code": "ALLOW", "visibility.financials": "DENY"})
        with self.Session() as db:
            logs = db.query(AuditLog).filter(AuditLog.entity_name == "User", AuditLog.entity_id == self.umut.id, AuditLog.action == "UPDATE_USER").all()
            self.assertTrue(any("custom_capability_permissions" in (log.new_values or {}) for log in logs))

    def test_06_per_user_capability_allow_and_deny_enforced_end_to_end(self):
        from app.models.sample import SampleRecord

        with self.Session() as db:
            pw = get_password_hash("Test1234!")
            esra = User(
                username="esra.sales",
                full_name="Esra Satış",
                role="SALES",
                custom_capability_permissions={
                    "sample.cancel": "DENY",
                    "sample.export_excel": "DENY",
                    "sample.edit_notes": "DENY",
                },
                hashed_password=pw,
                is_active=True,
            )
            ilknur = User(username="ilknur.sales", full_name="İlknur Satış", role="SALES", hashed_password=pw, is_active=True)
            support = User(username="busra.support", full_name="Büşra Destek", role="SALES_SUPPORT", hashed_password=pw, is_active=True)
            other_sa = User(username="other.sysadmin", full_name="Other Sysadmin", role="SYSADMIN", hashed_password=pw, is_active=True)
            qa_audit = User(
                username="selin.qa.audit",
                full_name="Selin QA Audit",
                role="QA",
                custom_capability_permissions={"visibility.audit_logs": "ALLOW"},
                hashed_password=pw,
                is_active=True,
            )
            sample1 = SampleRecord(
                study_code="TLP2026-901",
                intake_request_code="TLP2026-901",
                needs_official_code=True,
                glp_type="GLP",
                sponsor_name="Acme Med",
                requested_analysis="Intracutaneous Reactivity Test",
                template_code="ISO_10993_23_IC",
                stored_status="EXPECTED",
                workflow={},
            )
            sample2 = SampleRecord(
                study_code="TLP2026-902",
                intake_request_code="TLP2026-902",
                needs_official_code=True,
                glp_type="GLP",
                sponsor_name="Beta Med",
                requested_analysis="Intracutaneous Reactivity Test",
                template_code="ISO_10993_23_IC",
                stored_status="EXPECTED",
                workflow={},
            )
            db.add_all([esra, ilknur, support, other_sa, qa_audit, sample1, sample2])
            db.commit()
            for obj in (esra, ilknur, support, other_sa, qa_audit, sample1, sample2):
                db.refresh(obj)

        # 1. Umut (ALLOW sample.assign_study_code) can assign code; sibling Anoop in same PLANNING_COORDINATOR gets 403
        r_anoop_code = self.client.put(
            f"/api/v1/samples/{sample1.id}/study-code",
            headers=_auth_header(self.anoop),
            json={"study_code": "GLP2026-901"},
        )
        self.assertEqual(r_anoop_code.status_code, 403, r_anoop_code.text)
        r_umut_code = self.client.put(
            f"/api/v1/samples/{sample1.id}/study-code",
            headers=_auth_header(self.umut),
            json={"study_code": "GLP2026-901"},
        )
        self.assertEqual(r_umut_code.status_code, 200, r_umut_code.text)

        # 2. Anoop (ALLOW planning.prepare_schedule + planning:WRITE) can preview schedule; sibling Umut gets 403
        preview_body = {"study_code": "GLP2026-901", "acclimatization_start_date": "2026-12-21", "template_code": "ISO_10993_23_IC"}
        r_umut_prev = self.client.post("/api/v1/planning/preview-schedule", headers=_auth_header(self.umut), json=preview_body)
        self.assertEqual(r_umut_prev.status_code, 403, r_umut_prev.text)
        r_anoop_prev = self.client.post("/api/v1/planning/preview-schedule", headers=_auth_header(self.anoop), json=preview_body)
        self.assertEqual(r_anoop_prev.status_code, 200, r_anoop_prev.text)

        # 3. Esra (SALES + DENY sample.cancel) blocked; Ilknur (SALES) succeeds
        r_esra_cancel = self.client.post(
            f"/api/v1/samples/{sample2.id}/sales-ops/cancel",
            headers=_auth_header(esra),
            json={"revision": 0, "cancel_reason": "Müşteri talebi ile iptal"},
        )
        self.assertEqual(r_esra_cancel.status_code, 403, r_esra_cancel.text)
        r_ilknur_cancel = self.client.post(
            f"/api/v1/samples/{sample2.id}/sales-ops/cancel",
            headers=_auth_header(ilknur),
            json={"revision": 0, "cancel_reason": "Müşteri talebi ile iptal"},
        )
        self.assertEqual(r_ilknur_cancel.status_code, 200, r_ilknur_cancel.text)

        # 4. study_note split from SALES_FIELDS: SALES_SUPPORT can edit; Esra (DENY sample.edit_notes) blocked
        r_esra_note = self.client.put(
            f"/api/v1/samples/{sample1.id}",
            headers=_auth_header(esra),
            json={"study_note": "Deneme not"},
        )
        self.assertEqual(r_esra_note.status_code, 403, r_esra_note.text)
        r_sup_note = self.client.put(
            f"/api/v1/samples/{sample1.id}",
            headers=_auth_header(support),
            json={"study_note": "Destek notu eklendi"},
        )
        self.assertEqual(r_sup_note.status_code, 200, r_sup_note.text)
        self.assertEqual(r_sup_note.json()["study_note"], "Destek notu eklendi")

        # 5. Excel export gated by sample.export_excel
        self.assertEqual(self.client.get("/api/v1/samples/export-study-status", headers=_auth_header(esra)).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/samples/export-study-status", headers=_auth_header(ilknur)).status_code, 200)

        # 6. Delegated visibility.audit_logs opens /audit-logs & /access-logs, while require_yigit_kadir stays intact
        self.assertEqual(self.client.get("/api/v1/audit-logs", headers=_auth_header(ilknur)).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/audit-logs", headers=_auth_header(qa_audit)).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/access-logs", headers=_auth_header(qa_audit)).status_code, 200)
        self.assertEqual(
            self.client.post("/api/v1/studies/reset-all-data", headers=_auth_header(other_sa)).status_code,
            403,
        )


if __name__ == "__main__":
    unittest.main()
