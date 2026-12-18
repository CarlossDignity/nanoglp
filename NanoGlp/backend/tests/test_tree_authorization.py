"""TDD tests for Tree-Based Authorization & Per-User Capability Overrides."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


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


if __name__ == "__main__":
    unittest.main()
