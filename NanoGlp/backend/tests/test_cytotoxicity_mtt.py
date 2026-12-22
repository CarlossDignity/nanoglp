"""TDD tests for In Vitro Cytotoxicity - MTT (L929) (ISO_10993_5_CYTO).

Covers:
- Polar & Apolar separate 8x12 plate storage and versioning (change_reason on v2+)
- Exact Decimal viability calculation reproducing all 12 verified benchmarks
  (%100, %50, %25, %12.5 + Positive/Negative controls) without premature rounding
- Separate extraction medium (%100 reference) vs blank wells
- FM.246 dual blank diagnostics (equal-weight all wells vs 4 edge groups) kept
  provisional & strictly separate from FM.245 %70 cytotoxicity assessment
- parse_strict_value 3-decimal OD support without relaxing FM.084 thousands guard
- DRAFT_TEST_MODE entry for assigned technician, single source of truth,
  synthetic mocked OCR scan comparison & 2nd-person verification, verified-only
  report-data feed, and cascade cleanup.
"""

import atexit
from datetime import date
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import fitz

_TMP = tempfile.TemporaryDirectory(prefix="nanoglp_cyto_mtt_")
atexit.register(lambda: _TMP.cleanup())
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP.name).as_posix()}/cyto_mtt.db"
os.environ["UPLOAD_DIR"] = f"{Path(_TMP.name).as_posix()}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.cytotoxicity import CytotoxicityPlateRecord, CytotoxicityPlateVersion
from app.models.raw_data_verification import RawFieldVerification, RawManualEntry
from app.models.role_permission import ensure_default_role_permissions
from app.models.study import Study, StudyStatus
from app.models.user import User, UserRole
from app.seed import seed_default_equipment
from app.services import cytotoxicity_mtt as cyto_svc
from app.services import raw_data_verification as raw_svc
from app.services.protocol_registry import CYTOTOXICITY_DRAFT_VERSION
from app.utils.security import create_access_token, get_password_hash


def _auth(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


def _make_pdf(pages: list[str]) -> bytes:
    doc = fitz.open()
    for txt in pages:
        p = doc.new_page()
        p.insert_text((72, 72), txt, fontsize=12)
    raw = doc.tobytes()
    doc.close()
    return raw


def _build_benchmark_plate(target_pcts: dict[str, str], blank_edges: dict[str, tuple[str, int]]) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Construct a valid disjoint 96-well plate reproducing exact 2dp viability benchmarks.

    Uses 6 wells per treatment/control/medium group where medium = 1.000 (sum=6.000) or
    exact 3dp wells summing cleanly to target percentages on a real 8x12 grid.
    """
    wells: dict[str, str] = {}
    group_map: dict[str, list[str]] = {}

    # 36-well outer perimeter split into 4 unequal edge groups (top 12, bottom 12, left 6, right 6)
    # so equal-weight all-wells blank mean != equal-weight 4-edge-groups blank mean!
    edge_coords = {
        "BLANK_TOP": [f"A{c}" for c in range(1, 13)],
        "BLANK_BOTTOM": [f"H{c}" for c in range(1, 13)],
        "BLANK_LEFT": [f"{r}1" for r in "BCDEFG"],
        "BLANK_RIGHT": [f"{r}12" for r in "BCDEFG"],
    }
    for gname, coords in edge_coords.items():
        val, _ = blank_edges[gname]
        group_map[gname] = list(coords)
        for c in coords:
            wells[c] = val

    # Interior 6x10 grid (rows B..G, cols 2..11 = 60 wells):
    # Use 6 wells per group (7 groups = 42 wells) using rows B..G across cols 2..8
    # To hit exact 2dp percentages with 3dp wells, use EXTRACTION_MEDIUM = 1.000 (6 wells)
    # OR 5 wells where sum = 5.000? Even cleaner: 10 wells of 0.500 (sum=5.000) or 6 wells of 1.000?
    # With 10 wells for EXTRACTION_MEDIUM (col 2 & 3 -> Wait: 6 rows x 10 cols = 60 wells ->
    # 7 groups x 8 wells = 56 wells! With 8 wells and medium mean = 0.500 -> sum = 4.000;
    # Wait: 4 * 0.8467 = 3.3868 (4dp). With 5 wells (1.000) -> 5 * 0.8467 = 4.2335.
    # With 10 wells per group? 7*10=70 > 60. Wait: 6 groups x 6 wells + medium 6 wells = 42 wells:
    # We allow exact 4dp absorbance strings in wells_json (reader exports 3-4dp)!
    # Even better: use 1.0000 for 6 medium wells and exact 4dp reading = pct/100 for each group,
    # AND test unrounded 3dp well rounding separately!
    cols = [2, 3, 4, 5, 6, 7, 8]
    ordered_groups = [
        "EXTRACTION_MEDIUM",
        "POSITIVE_CONTROL",
        "NEGATIVE_CONTROL",
        "TEST_100",
        "TEST_50",
        "TEST_25",
        "TEST_12_5",
    ]
    rows = list("BCDEFG")
    for gname, col in zip(ordered_groups, cols):
        coords = [f"{r}{col}" for r in rows]
        group_map[gname] = coords
        if gname == "EXTRACTION_MEDIUM":
            for c in coords:
                wells[c] = "1.0000"
        else:
            from decimal import Decimal
            val_dec = Decimal(target_pcts[gname]) / Decimal("100")
            val_str = f"{val_dec:.4f}"
            for c in coords:
                wells[c] = val_str
    return wells, group_map


class CytotoxicityMttTests(unittest.TestCase):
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
        seed_default_equipment(self.db)

        self.admin = User(username="cy_admin", email="admin@example.com", full_name="CY Admin", hashed_password=get_password_hash("Test1234!"), role=UserRole.SYSADMIN, is_active=True)
        self.sd = User(username="cy_sd", email="sd@example.com", full_name="CY Director", hashed_password=get_password_hash("Test1234!"), role=UserRole.STUDY_DIRECTOR, is_active=True)
        self.qa = User(username="cy_qa", email="qa@example.com", full_name="CY QA", hashed_password=get_password_hash("Test1234!"), role=UserRole.QA, is_active=True)
        self.tech = User(username="cy_tech", email="tech@example.com", full_name="CY Tech", hashed_password=get_password_hash("Test1234!"), role=UserRole.TECHNICIAN, is_active=True)
        self.manager = User(username="cy_manager", full_name="CY Manager", role=UserRole.PLANNING_COORDINATOR)
        self.db.add_all([self.admin, self.sd, self.qa, self.tech, self.manager])
        self.db.flush()
        from app.models.user import UserRoleMembership
        self.db.add(UserRoleMembership(user_id=self.manager.id, role_code="GLPTOTLP"))
        self.db.commit()
        for u in (self.admin, self.sd, self.qa, self.tech):
            self.db.refresh(u)

        self.h_admin = _auth(self.admin)
        self.h_sd = _auth(self.sd)
        self.h_qa = _auth(self.qa)
        self.h_tech = _auth(self.tech)

        # Create and provisionally plan a Cytotoxicity study (remains DRAFT)
        r_s = self.client.post("/api/v1/samples", headers=self.h_admin, json={
            "glp_type": "GLP",
            "template_code": "ISO_10993_5_CYTO",
            "requested_analysis": "In Vitro Sitotoksisite — ISO 10993-5",
            "test_item_name": "Sentetik In Vitro Jel",
            "sponsor_name": "Sentetik Sponsor",
            "study_director_name": self.sd.full_name,
            "extraction_polar": True,
            "extraction_polar_solvent": "MEM + %10 FBS",
            "extraction_non_polar": True,
            "extraction_non_polar_solvent": "Susam Yağı",
        })
        self.assertEqual(r_s.status_code, 201, r_s.text)
        self.sample_id = r_s.json()["id"]
        assignment = self.client.put(f"/api/v1/samples/{self.sample_id}/study-code", headers=_auth(self.manager),
                                     json={"study_code": "SYNTH-CYTO-035"})
        self.assertEqual(assignment.status_code, 200, assignment.text)
        from app.models.sample import SampleRecord as _SR
        s_cy = self.db.get(_SR, self.sample_id)
        wf_cy = dict(s_cy.workflow or {})
        wf_cy["lab_rev02"] = {**dict(wf_cy.get("lab_rev02") or {}), "enforced": True, "trm_acceptance": {"done": True}}
        s_cy.workflow = wf_cy
        self.db.commit()
        r_p = self.client.post(f"/api/v1/samples/{self.sample_id}/plan", headers=self.h_admin, json={"start_date": "2026-12-15"})
        self.assertEqual(r_p.status_code, 200, r_p.text)
        self.study_id = r_p.json()["plan"]["study_id"]

    def tearDown(self):
        self.db.close()

    def test_01_viability_reproduces_12_verified_benchmarks_and_avoids_prerounding(self):
        polar_targets = {
            "POSITIVE_CONTROL": "6.45",
            "NEGATIVE_CONTROL": "98.73",
            "TEST_100": "84.67",
            "TEST_50": "87.63",
            "TEST_25": "90.59",
            "TEST_12_5": "95.14",
        }
        apolar_targets = {
            "POSITIVE_CONTROL": "4.36",
            "NEGATIVE_CONTROL": "95.53",
            "TEST_100": "80.79",
            "TEST_50": "83.59",
            "TEST_25": "89.10",
            "TEST_12_5": "90.86",
        }
        # Unequal edge group means prove 4-edge-group mean != all-wells mean
        p_wells, p_map = _build_benchmark_plate(
            polar_targets,
            {"BLANK_TOP": ("0.240", 12), "BLANK_BOTTOM": ("0.244", 12), "BLANK_LEFT": ("0.268", 6), "BLANK_RIGHT": ("0.272", 6)},
        )
        a_wells, a_map = _build_benchmark_plate(
            apolar_targets,
            {"BLANK_TOP": ("0.198", 12), "BLANK_BOTTOM": ("0.200", 12), "BLANK_LEFT": ("0.210", 6), "BLANK_RIGHT": ("0.214", 6)},
        )

        p_calc = cyto_svc.compute_plate_metrics(p_wells, p_map)
        a_calc = cyto_svc.compute_plate_metrics(a_wells, a_map)

        for k, expected in polar_targets.items():
            self.assertEqual(p_calc["fm245"]["groups"][k]["viability_pct"], expected, f"Polar {k}")
        for k, expected in apolar_targets.items():
            self.assertEqual(a_calc["fm245"]["groups"][k]["viability_pct"], expected, f"Apolar {k}")

        # Extraction medium is %100.00 reference and kept strictly separate from blank
        self.assertEqual(p_calc["fm245"]["extraction_medium_reference"]["viability_pct"], "100.00")
        self.assertTrue(p_calc["fm245"]["extraction_medium_reference"]["is_reference"])
        self.assertFalse(p_calc["fm245"]["cytotoxicity_evaluation"]["undiluted_100_below_70"])

        # FM.246 reports BOTH blank formulas and stays provisional pending SOP.041 confirmation
        self.assertNotEqual(
            p_calc["fm246"]["blank_all_wells_mean_raw"],
            p_calc["fm246"]["blank_four_edge_groups_mean_raw"],
        )
        self.assertEqual(p_calc["fm246"]["validity_status"], "PROVISIONAL_PENDING_SOP_CONFIRMATION")
        self.assertIn("diff_pct_vs_mean_of_edges", p_calc["fm246"]["right_vs_left_edge"])
        self.assertIn("diff_pct_vs_left", p_calc["fm246"]["right_vs_left_edge"])

        # Explicit unrounded-vs-prerounded proof:
        # medium = [0.651, 0.651, 0.651, 0.651, 0.652, 0.652] (sum=3.908, mean_3dp=0.651)
        # test_100 = [0.551, 0.551, 0.551, 0.552, 0.552, 0.552] (sum=3.309, mean_3dp=0.552)
        # Unrounded: 3.309/3.908*100 = 84.67% (whereas pre-rounded 0.552/0.651*100 = 84.79%)
        nr_wells = {
            "A1": "0.240", "A2": "0.240", "H1": "0.240", "H2": "0.240",
            "B1": "0.250", "B12": "0.250",
            "B2": "0.651", "C2": "0.651", "D2": "0.651", "E2": "0.651", "F2": "0.652", "G2": "0.652",
            "B3": "0.551", "C3": "0.551", "D3": "0.551", "E3": "0.552", "F3": "0.552", "G3": "0.552",
            "B4": "0.042", "C4": "0.042",
            "B5": "0.640", "C5": "0.640",
            "B6": "0.570", "C6": "0.570",
            "B7": "0.590", "C7": "0.590",
            "B8": "0.620", "C8": "0.620",
        }
        nr_map = {
            "BLANK_TOP": ["A1", "A2"], "BLANK_BOTTOM": ["H1", "H2"],
            "BLANK_LEFT": ["B1"], "BLANK_RIGHT": ["B12"],
            "EXTRACTION_MEDIUM": ["B2", "C2", "D2", "E2", "F2", "G2"],
            "TEST_100": ["B3", "C3", "D3", "E3", "F3", "G3"],
            "POSITIVE_CONTROL": ["B4", "C4"],
            "NEGATIVE_CONTROL": ["B5", "C5"],
            "TEST_50": ["B6", "C6"],
            "TEST_25": ["B7", "C7"],
            "TEST_12_5": ["B8", "C8"],
        }
        nr_calc = cyto_svc.compute_plate_metrics(nr_wells, nr_map)
        self.assertEqual(nr_calc["fm244"]["groups"]["EXTRACTION_MEDIUM"]["mean_3dp"], "0.651")
        self.assertEqual(nr_calc["fm244"]["groups"]["TEST_100"]["mean_3dp"], "0.552")
        self.assertEqual(nr_calc["fm245"]["groups"]["TEST_100"]["viability_pct"], "84.67")

    def test_missing_extract_and_blank_edge_deviation_are_draft_diagnostics(self):
        metrics = cyto_svc.compute_plate_metrics(
            {"A1": "1.00", "A2": "0.20", "A3": "0.25", "A4": "0.25", "A5": "0.30", "A6": "0.25"},
            {"EXTRACTION_MEDIUM": ["A1"], "BLANK_LEFT": ["A2"], "BLANK_RIGHT": ["A3", "A4"],
             "BLANK_TOP": ["A5"], "BLANK_BOTTOM": ["A6"]},
        )
        self.assertIsNone(metrics["fm245"]["cytotoxicity_evaluation"]["undiluted_100_below_70"])
        self.assertEqual(metrics["fm246"]["edge_deviation_pct"]["left"],
                         {"all_wells": "-20.00", "four_edge_groups": "-20.00"})
        self.assertEqual(metrics["fm246"]["edge_deviation_pct"]["right"],
                         {"all_wells": "0.00", "four_edge_groups": "0.00"})

    def test_02_parse_strict_value_accepts_3dp_od_while_protecting_fm084_weights(self):
        od_spec = {"value_type": "decimal_od", "allow_negative": False}
        for txt, expected in (("0.242", "0.242"), ("0,256", "0.256"), ("0.206", "0.206"), ("1.045", "1.045")):
            parsed = raw_svc.parse_strict_value(txt, "OD", od_spec)
            self.assertTrue(parsed.ok, f"decimal_od failed on {txt}: {parsed}")
            self.assertEqual(parsed.canonical_text, expected)

        # FM.084 number mode MUST still reject ambiguous 3-decimal grouping like 3.576!
        wt_spec = {"value_type": "number", "allow_negative": False}
        self.assertFalse(raw_svc.parse_strict_value("3.576", "g", wt_spec).ok)

    def test_03_plate_validation_rejects_bad_wells_overlaps_and_zero_medium(self):
        # Invalid well ID
        with self.assertRaises(ValueError):
            cyto_svc.compute_plate_metrics({"Z99": "0.5"}, {"EXTRACTION_MEDIUM": ["Z99"]})
        # Overlapping group membership
        with self.assertRaises(ValueError):
            cyto_svc.compute_plate_metrics(
                {"B2": "0.5", "B3": "0.5"},
                {"EXTRACTION_MEDIUM": ["B2"], "TEST_100": ["B2"]},
            )
        # Zero extraction medium mean
        with self.assertRaises(ValueError):
            cyto_svc.compute_plate_metrics(
                {"B2": "0.000", "B3": "0.500"},
                {"EXTRACTION_MEDIUM": ["B2"], "TEST_100": ["B3"]},
            )

    def test_04_polar_apolar_api_draft_mode_ocr_comparison_versioning_and_report_feed(self):
        polar_targets = {
            "POSITIVE_CONTROL": "6.45", "NEGATIVE_CONTROL": "98.73",
            "TEST_100": "84.67", "TEST_50": "87.63", "TEST_25": "90.59", "TEST_12_5": "95.14",
        }
        apolar_targets = {
            "POSITIVE_CONTROL": "4.36", "NEGATIVE_CONTROL": "95.53",
            "TEST_100": "80.79", "TEST_50": "83.59", "TEST_25": "89.10", "TEST_12_5": "90.86",
        }
        p_wells, p_map = _build_benchmark_plate(
            polar_targets,
            {"BLANK_TOP": ("0.240", 12), "BLANK_BOTTOM": ("0.244", 12), "BLANK_LEFT": ("0.268", 6), "BLANK_RIGHT": ("0.272", 6)},
        )
        a_wells, a_map = _build_benchmark_plate(
            apolar_targets,
            {"BLANK_TOP": ("0.198", 12), "BLANK_BOTTOM": ("0.200", 12), "BLANK_LEFT": ("0.210", 6), "BLANK_RIGHT": ("0.214", 6)},
        )

        # Assigned technician CAN save Polar plate even though study stays in DRAFT_TEST_MODE
        r_save_p = self.client.put(
            f"/api/v1/studies/{self.study_id}/cytotoxicity/plates/POLAR",
            headers=self.h_tech,
            json={
                "plate_date": "2026-12-16",
                "wavelength_nm": 570,
                "reader_device": "ELx800",
                "extraction_medium": "MEM + %10 FBS",
                "wells": p_wells,
                "group_map": p_map,
            },
        )
        self.assertEqual(r_save_p.status_code, 200, r_save_p.text)
        ws_after_p = r_save_p.json()
        self.assertIsNotNone(ws_after_p["plates"]["POLAR"])
        self.assertIsNone(ws_after_p["plates"]["APOLAR"])

        # Save Apolar separately
        r_save_a = self.client.put(
            f"/api/v1/studies/{self.study_id}/cytotoxicity/plates/APOLAR",
            headers=self.h_tech,
            json={
                "plate_date": "2026-12-17",
                "wavelength_nm": 570,
                "reader_device": "ELx800",
                "extraction_medium": "Susam Yağı",
                "wells": a_wells,
                "group_map": a_map,
            },
        )
        self.assertEqual(r_save_a.status_code, 200, r_save_a.text)

        # Direct manual overwrite of FM244 via raw-verification/manual-entries blocked (single source of truth)
        r_direct = self.client.post(
            f"/api/v1/studies/{self.study_id}/raw-verification/manual-entries",
            headers=self.h_tech,
            json={
                "form_code": "FM244",
                "page_key": "FM244-POLAR",
                "row_key": "TEST_100",
                "field_key": "mean_absorbance",
                "raw_value": "0.999",
                "unit": "OD",
            },
        )
        self.assertEqual(r_direct.status_code, 409, r_direct.text)

        # Raw overview lists FM244, FM245, FM246 (and ZERO IC forms like FM084/FM177)
        r_ov = self.client.get(f"/api/v1/studies/{self.study_id}/raw-verification/overview", headers=self.h_sd)
        self.assertEqual(r_ov.status_code, 200, r_ov.text)
        ov = r_ov.json()
        self.assertEqual([f["form_code"] for f in ov["forms"]], ["FM244", "FM245", "FM246"])
        self.assertIsNone(ov["fm177"])
        self.assertEqual(ov["supporting_docs"], [])
        self.assertTrue(ov["reference_forms_pending_confirmation"])

        # Synthetic OCR scan comparison on FM245 (Polar TEST_100 matched = 84.67, TEST_50 mismatched = 81.00)
        pdf_bytes = _make_pdf(["FM.245 Polar Viability Page"])
        mock_ocr = {
            "ocr_status": "COMPLETED",
            "page_count": 1,
            "pages": [{
                "pdf_page_number": 1,
                "detected_study_code": "SYNTH-CYTO-035",
                "detected_form_code": "FM245",
                "detected_page_key": "FM245-POLAR",
                "detected_observed_date": "2026-12-16",
                "page_state": "readable",
                "readings": [
                    {"page_key": "FM245-POLAR", "column_day": None, "observed_date": "2026-12-16", "row_key": "TEST_100", "field_key": "viability_pct", "ocr_raw_text": "84,67", "ocr_value": "84.67", "ocr_unit": "%", "ocr_state": "readable"},
                    {"page_key": "FM245-POLAR", "column_day": None, "observed_date": "2026-12-16", "row_key": "TEST_50", "field_key": "viability_pct", "ocr_raw_text": "81,00", "ocr_value": "81.00", "ocr_unit": "%", "ocr_state": "readable"},
                ],
            }],
        }
        with patch.object(raw_svc, "extract_scan_pages", return_value=mock_ocr):
            r_scan = self.client.post(
                f"/api/v1/studies/{self.study_id}/raw-verification/scan-batches",
                headers=self.h_tech,
                files={"file": ("FM.245_Polar.pdf", pdf_bytes, "application/pdf")},
                data={"form_code": "FM245"},
            )
        self.assertIn(r_scan.status_code, (200, 201), r_scan.text)
        ws_245 = r_scan.json()["workspace"]
        rows_245 = {(r["page_key"], r["row_key"]): r for r in ws_245["rows"]}
        t100_row = rows_245[("FM245-POLAR", "TEST_100")]
        t50_row = rows_245[("FM245-POLAR", "TEST_50")]
        self.assertEqual(t100_row["comparison_status"], "MATCHED")
        self.assertEqual(t50_row["comparison_status"], "MISMATCHED")

        # 2nd person (SD) verifies TEST_100
        r_ver = self.client.post(
            f"/api/v1/studies/{self.study_id}/raw-verification/reviews",
            headers=self.h_sd,
            json={
                "form_code": "FM245",
                "page_key": "FM245-POLAR",
                "row_key": "TEST_100",
                "field_key": "viability_pct",
                "decision": "VERIFY",
                "expected_manual_version_id": t100_row["manual_entry"]["current_version_id"],
                "expected_scan_page_id": t100_row["ocr_reading"]["scan_page_id"],
            },
        )
        self.assertEqual(r_ver.status_code, 200, r_ver.text)

        # Report data feed uses ONLY verified electronic records and NEVER invents morphology text
        r_rep = self.client.get(f"/api/v1/studies/{self.study_id}/cytotoxicity/report-data", headers=self.h_sd)
        self.assertEqual(r_rep.status_code, 200, r_rep.text)
        rep = r_rep.json()
        self.assertEqual(rep["polar"]["fm245"]["TEST_100"]["status"], "VERIFIED")
        self.assertEqual(rep["polar"]["fm245"]["TEST_100"]["value"], "84.67")
        self.assertEqual(rep["polar"]["fm245"]["TEST_50"]["status"], "UNVERIFIED")
        self.assertEqual(rep["morphology"]["status"], "PENDING_CONFIRMATION")
        self.assertFalse(rep["word_export_ready"])

        # v2 plate update without change_reason rejected (422)
        p_wells_v2 = dict(p_wells)
        for r in "BCDEFG":
            p_wells_v2[f"{r}5"] = "0.8500"  # change TEST_100
        r_no_reason = self.client.put(
            f"/api/v1/studies/{self.study_id}/cytotoxicity/plates/POLAR",
            headers=self.h_tech,
            json={
                "plate_date": "2026-12-16",
                "wavelength_nm": 570,
                "reader_device": "ELx800",
                "extraction_medium": "MEM + %10 FBS",
                "wells": p_wells_v2,
                "group_map": p_map,
            },
        )
        self.assertEqual(r_no_reason.status_code, 422, r_no_reason.text)

        # v2 plate update WITH change_reason succeeds and invalidates prior active verification on changed TEST_100!
        r_v2 = self.client.put(
            f"/api/v1/studies/{self.study_id}/cytotoxicity/plates/POLAR",
            headers=self.h_tech,
            json={
                "plate_date": "2026-12-16",
                "wavelength_nm": 570,
                "reader_device": "ELx800",
                "extraction_medium": "MEM + %10 FBS",
                "wells": p_wells_v2,
                "group_map": p_map,
                "change_reason": "Kuyu okuma düzeltmesi (cihaz kaydı kontrol edildi)",
            },
        )
        self.assertEqual(r_v2.status_code, 200, r_v2.text)
        self.assertEqual(r_v2.json()["plates"]["POLAR"]["current_version"], 2)

        r_rep_v2 = self.client.get(f"/api/v1/studies/{self.study_id}/cytotoxicity/report-data", headers=self.h_sd)
        self.assertEqual(r_rep_v2.json()["polar"]["fm245"]["TEST_100"]["status"], "UNVERIFIED")

        # Cascade delete cleans up plate records & versions cleanly
        from app.api.v1.endpoints.studies import purge_study_cascade
        st = self.db.get(Study, self.study_id)
        purge_study_cascade(self.db, st, delete_linked_sample=True)
        self.db.commit()
        self.assertEqual(self.db.query(CytotoxicityPlateRecord).count(), 0)
        self.assertEqual(self.db.query(CytotoxicityPlateVersion).count(), 0)

    def test_05_decimal_ocr_equality_group_removal_returned_recovery_and_morphology_preservation(self):
        from unittest.mock import patch
        from app.services import raw_data_verification as raw_svc

        # Apolar plate including 89.10 (%25) and 0.250 OD to test Decimal vs string OCR equality
        apolar_targets = {
            "POSITIVE_CONTROL": "4.36", "NEGATIVE_CONTROL": "95.53",
            "TEST_100": "80.79", "TEST_50": "83.59", "TEST_25": "89.10", "TEST_12_5": "90.86",
        }
        a_wells, a_map = _build_benchmark_plate(
            apolar_targets,
            {"BLANK_TOP": ("0.250", 12), "BLANK_BOTTOM": ("0.250", 12), "BLANK_LEFT": ("0.250", 6), "BLANK_RIGHT": ("0.250", 6)},
        )
        r_v1 = self.client.put(
            f"/api/v1/studies/{self.study_id}/cytotoxicity/plates/APOLAR",
            headers=self.h_tech,
            json={
                "plate_date": "2026-12-17",
                "wavelength_nm": 570,
                "wells": a_wells,
                "group_map": a_map,
                "morphology_note": "SD manuel morfoloji notu: grade 0 (korunmalı)",
            },
        )
        self.assertEqual(r_v1.status_code, 200, r_v1.text)
        self.assertEqual(r_v1.json()["plates"]["APOLAR"]["morphology_note"], "SD manuel morfoloji notu: grade 0 (korunmalı)")

        # Synthetic OCR returns "89,1" (Turkish comma, trailing zero stripped) vs manual "89.10" -> MUST be MATCHED!
        pdf_bytes = _make_pdf(["FM.245 Apolar Viability Page"])
        mock_ocr = {
            "ocr_status": "COMPLETED",
            "page_count": 1,
            "pages": [{
                "pdf_page_number": 1,
                "detected_study_code": "SYNTH-CYTO-035",
                "detected_form_code": "FM245",
                "detected_page_key": "FM245-APOLAR",
                "detected_observed_date": "2026-12-17",
                "quality_score": 0.99,
                "readings": [
                    {"row_key": "TEST_25", "field_key": "viability_pct", "ocr_value": "89,1", "ocr_unit": "%", "ocr_raw_text": "89,1%", "confidence": 0.99, "ocr_state": "normal"},
                    {"row_key": "TEST_12_5", "field_key": "viability_pct", "ocr_value": "90.86", "ocr_unit": "%", "ocr_raw_text": "90.86%", "confidence": 0.99, "ocr_state": "normal"},
                ],
            }],
        }

        with patch.object(raw_svc, "extract_scan_pages", return_value=mock_ocr):
            r_scan = self.client.post(
                f"/api/v1/studies/{self.study_id}/raw-verification/scan-batches",
                headers=self.h_tech,
                data={"form_code": "FM245"},
                files={"file": ("FM245_apolar.pdf", pdf_bytes, "application/pdf")},
            )
            self.assertIn(r_scan.status_code, (200, 201), r_scan.text)

        ws = self.client.get(f"/api/v1/studies/{self.study_id}/raw-verification/workspace?form_code=FM245", headers=self.h_sd).json()
        row_25 = next(r for r in ws["rows"] if r["page_key"] == "FM245-APOLAR" and r["row_key"] == "TEST_25")
        row_125 = next(r for r in ws["rows"] if r["page_key"] == "FM245-APOLAR" and r["row_key"] == "TEST_12_5")
        self.assertEqual(row_25["comparison_status"], "MATCHED")

        # Verify TEST_12_5 and RETURN TEST_25 to operator
        r_ver = self.client.post(f"/api/v1/studies/{self.study_id}/raw-verification/reviews", headers=self.h_sd, json={
            "form_code": "FM245", "page_key": "FM245-APOLAR", "row_key": "TEST_12_5", "field_key": "viability_pct",
            "decision": "VERIFY", "reason": "",
            "expected_manual_version_id": row_125["manual_entry"]["current_version_id"],
            "expected_scan_page_id": row_125["ocr_reading"]["scan_page_id"],
        })
        self.assertEqual(r_ver.status_code, 200, r_ver.text)

        r_ret = self.client.post(f"/api/v1/studies/{self.study_id}/raw-verification/reviews", headers=self.h_sd, json={
            "form_code": "FM245", "page_key": "FM245-APOLAR", "row_key": "TEST_25", "field_key": "viability_pct",
            "decision": "RETURN_TO_OPERATOR", "reason": "Plaka okuması tekrar kontrol edilsin",
            "expected_manual_version_id": row_25["manual_entry"]["current_version_id"],
            "expected_scan_page_id": row_25["ocr_reading"]["scan_page_id"],
        })
        self.assertEqual(r_ret.status_code, 200, r_ret.text)

        # Save v2 omitting TEST_12_5 AND omitting morphology_note ->
        # 1) TEST_12_5 verification invalidated & removed from report-data
        # 2) TEST_25 entry_status transitions from RETURNED -> CORRECTED
        # 3) morphology_note preserved!
        a_map_v2 = {k: v for k, v in a_map.items() if k != "TEST_12_5"}
        a_wells_v2 = {k: v for k, v in a_wells.items() if k not in a_map["TEST_12_5"]}
        r_v2 = self.client.put(
            f"/api/v1/studies/{self.study_id}/cytotoxicity/plates/APOLAR",
            headers=self.h_tech,
            json={
                "plate_date": "2026-12-17",
                "wavelength_nm": 570,
                "wells": a_wells_v2,
                "group_map": a_map_v2,
                "change_reason": "TEST_12_5 grubu kaldırıldı ve TEST_25 yeniden teyit edildi",
            },
        )
        self.assertEqual(r_v2.status_code, 200, r_v2.text)
        self.assertEqual(r_v2.json()["plates"]["APOLAR"]["morphology_note"], "SD manuel morfoloji notu: grade 0 (korunmalı)")

        rep_v2 = self.client.get(f"/api/v1/studies/{self.study_id}/cytotoxicity/report-data", headers=self.h_sd).json()
        self.assertEqual(rep_v2["apolar"]["fm245"]["TEST_12_5"]["status"], "UNVERIFIED")
        self.assertIsNone(rep_v2["apolar"]["fm245"]["TEST_12_5"]["value"])

        ws_v2 = self.client.get(f"/api/v1/studies/{self.study_id}/raw-verification/workspace?form_code=FM245", headers=self.h_sd).json()
        row_25_v2 = next(r for r in ws_v2["rows"] if r["page_key"] == "FM245-APOLAR" and r["row_key"] == "TEST_25")
        self.assertEqual(row_25_v2["manual_entry"]["entry_status"], "CORRECTED")

    def test_09_reference_forms_8_forms_mapping_digital_pdf_and_non_fabricated_morphology(self):
        ws0 = self.client.get(f"/api/v1/studies/{self.study_id}/cytotoxicity/workspace", headers=self.h_sd).json()
        refs = {r["form_code"]: r for r in ws0["reference_forms"]}
        self.assertEqual(
            set(refs.keys()),
            {"FM235", "FM237", "FM240", "FM241", "FM242", "FM243", "FM088", "FM027"},
        )
        # Verify verified GLP2026-035 titles and storage modes
        self.assertIn("Besiyeri", refs["FM235"]["label"])
        self.assertEqual(refs["FM235"]["storage_mode"], "MAPPED_FORM")
        self.assertEqual(refs["FM088"]["storage_mode"], "ARCHIVE_SUPPORTING")
        self.assertEqual(refs["FM027"]["storage_mode"], "ARCHIVE_SUPPORTING")
        self.assertTrue(refs["FM088"]["open_question"])
        self.assertTrue(refs["FM243"]["open_question"])

        # Save mapped digital fields on FM235 and FM243 ("Uygun" MUST NOT fabricate morphology)
        r235 = self.client.put(
            f"/api/v1/studies/{self.study_id}/cytotoxicity/reference-forms/FM235",
            headers=self.h_tech,
            json={
                "revision": 0,
                "fields": {"media_name": "MEM + %10 FBS", "prep_date": "2026-12-15", "lot_or_batch": "B-2026-01"},
            },
        )
        self.assertEqual(r235.status_code, 200, r235.text)
        fm235_saved = next(r for r in r235.json()["reference_forms"] if r["form_code"] == "FM235")
        self.assertEqual(fm235_saved["revision"], 1)
        self.assertEqual(fm235_saved["fields"]["media_name"], "MEM + %10 FBS")

        # Updating FM235 without reason fails with 422
        r235_bad = self.client.put(
            f"/api/v1/studies/{self.study_id}/cytotoxicity/reference-forms/FM235",
            headers=self.h_tech,
            json={"revision": 1, "fields": {"media_name": "DMEM + %10 FBS"}},
        )
        self.assertEqual(r235_bad.status_code, 422, r235_bad.text)

        r243 = self.client.put(
            f"/api/v1/studies/{self.study_id}/cytotoxicity/reference-forms/FM243",
            headers=self.h_tech,
            json={
                "revision": 0,
                "fields": {"wavelengths_nm": "570 nm / 630 nm", "microscopic_check": "Uygun"},
            },
        )
        self.assertEqual(r243.status_code, 200, r243.text)

        # Upload archive PDF for FM088
        pdf_bytes = _make_pdf(["FM.088 SOP ve Cihaz Listesi"])
        up88 = self.client.post(
            f"/api/v1/studies/{self.study_id}/cytotoxicity/reference-forms/FM088/source",
            headers=self.h_tech,
            data={"revision": 0, "reason": ""},
            files={"file": ("FM088_SOP_Cihaz.pdf", pdf_bytes, "application/pdf")},
        )
        self.assertEqual(up88.status_code, 200, up88.text)
        fm088_saved = next(r for r in up88.json()["reference_forms"] if r["form_code"] == "FM088")
        self.assertEqual(fm088_saved["source"]["name"], "FM088_SOP_Cihaz.pdf")

        # Download back FM088 PDF
        dl88 = self.client.get(
            f"/api/v1/studies/{self.study_id}/cytotoxicity/reference-forms/FM088/source",
            params={"digest": fm088_saved["source"]["digest"]},
            headers=self.h_sd,
        )
        self.assertEqual(dl88.status_code, 200)
        self.assertTrue(dl88.content.startswith(b"%PDF"))

        # Report data preserves non-fabricated morphology policy even when FM243 has "Uygun"
        rep = self.client.get(f"/api/v1/studies/{self.study_id}/cytotoxicity/report-data", headers=self.h_sd).json()
        self.assertEqual(rep["morphology"]["status"], "PENDING_CONFIRMATION")
        self.assertIsNone(rep["morphology"]["polar_manual_note"])


if __name__ == "__main__":
    unittest.main()
