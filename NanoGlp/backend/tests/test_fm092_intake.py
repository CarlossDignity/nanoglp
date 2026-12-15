"""Isolated HTTP coverage for FM.092 source tracing and per-page draft tables."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf as fitz
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints import samples
from app.config import settings
from app.database import Base, get_db
from app.models.sample import SampleRecord
from app.models.user import User
from app.utils.security import get_current_user


class IntakeTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(settings, "UPLOAD_DIR", directory))
        engine = create_engine(f"sqlite:///{Path(directory) / 'test.db'}")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine)
        self.role = "SYSADMIN"
        with sessions.begin() as db:
            for name in ("SYSADMIN", "SALES", "STUDY_DIRECTOR"):
                db.add(User(username=name, full_name=name, role=name))
            for code, template in [("GLP-A", "ISO_10993_10_SENS"), ("GLP-B", "ISO_10993_10_SENS"),
                                    ("GLP-C", "ISO_10993_23_IC")]:
                db.add(SampleRecord(study_code=code, template_code=template))
        def session():
            with sessions() as db:
                yield db
        def actor():
            with sessions() as db:
                user = db.query(User).filter_by(username=self.role).one()
                list(user.role_memberships)
                user.allowed_menus = ["samples"]
                user.screen_permissions = {"samples": "WRITE"}
                return user
        app = FastAPI()
        app.include_router(samples.router)
        app.dependency_overrides.update({get_db: session, get_current_user: actor})
        self.client = self.enterContext(TestClient(app))
        self.url = "/samples/1/fm092"
        with fitz.open() as pdf:
            pdf.new_page()
            pdf.new_page()
            self.pdf = pdf.tobytes()

    def upload(self, revision=0, url=None, content=None):
        return self.client.post((url or self.url) + "/source", data={"revision": revision},
                                files={"file": ("FM.092.pdf", io.BytesIO(content or self.pdf), "application/pdf")})

    def save(self, page, revision, group, animal, **changes):
        data = {"revision": revision, "source_digest": self.digest, "study_code": "GLP-A", "group": group,
                "checked_against_source": True, "rows": [{"animal": animal, "lf24": 0, "rf24": 1,
                "lf48": None, "rf48": 2}], **changes}
        return self.client.put(f"{self.url}/pages/{page}", json=data)

    def test_source_and_page_records(self):
        response = self.upload()
        self.assertEqual(response.status_code, 200, response.text)
        self.digest = response.json()["source_digest"]
        self.assertEqual(self.upload().json()["revision"], 1)
        self.assertEqual(self.save(1, 1, "G4", 12).status_code, 200)
        self.assertEqual(self.save(2, 1, "G1", 5).status_code, 409)
        self.assertEqual(self.save(2, 2, "G1", 12).status_code, 422)
        self.assertEqual(self.save(2, 2, "G1", 5, study_code="GLP-B").status_code, 422)
        self.assertEqual(self.save(2, 2, "G1", 5, checked_against_source=False).status_code, 422)
        self.assertEqual(self.save(1, 2, "G3", 12).status_code, 422)
        self.assertEqual(self.save(3, 2, "G1", 5).status_code, 404)
        self.assertEqual(self.save(2, 2, "G1", 5).status_code, 200)
        state = self.client.get(self.url).json()
        self.assertEqual([(p["page"], p["table"]) for p in state["pages"]], [(1, 10), (2, 9)])
        self.assertIsNone(state["pages"][0]["rows"][0]["lf48"])
        self.assertEqual(state["pages"][1]["rows"][0]["lf24"], 0)
        self.assertEqual(self.save(1, 3, "G3", 12, reason="Grup formdan düzeltildi.").status_code, 200)
        self.assertTrue(self.client.get(self.url + "/pages/1/image").content.startswith(b"\x89PNG"))
        self.assertIsNone(self.client.get("/samples/2/fm092").json()["source_digest"])
        self.assertEqual(self.upload(url="/samples/3/fm092").status_code, 422)
        self.assertEqual(self.upload(url="/samples/2/fm092", content=b"%PDF-broken").status_code, 422)

    def test_linked_study_draft_access_and_aggregate_scope(self):
        from app.models.study import Study
        from app.services.raw_data_verification import authorize_study_access, VerificationServiceError

        dep = self.client.app.dependency_overrides[get_db]()
        with next(dep) as db:
            director = db.query(User).filter_by(username="STUDY_DIRECTOR").one()
            study = Study(title="Source review", study_code="GLP-A", test_item_name="Fixture",
                          template_code="ISO_10993_10_SENS", study_director_id=director.id)
            unready_study = Study(title="Unready review", study_code="GLP-IMP", test_item_name="Fixture",
                                  template_code="ISO_10993_6_IMP", study_director_id=director.id)
            db.add(study)
            db.add(unready_study)
            db.add(SampleRecord(parent_sample_id=2, study_code="GLP-child", template_code="ISO_10993_10_SENS"))
            db.commit()
            authorize_study_access(db, study, director, action="SCAN_UPLOAD")
            with self.assertRaises(VerificationServiceError):
                authorize_study_access(db, unready_study, director, action="SCAN_UPLOAD")
        dep.close()
        self.assertEqual(self.upload(url="/samples/2/fm092").status_code, 422)
        self.role = "STUDY_DIRECTOR"
        self.assertEqual(self.client.get(self.url).json()["can_edit"], True)
        self.assertEqual(self.upload().status_code, 200)
        self.role = "SALES"
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_replacing_source_keeps_prior_file_and_history(self):
        from app.models.audit_log import AuditLog

        initial = self.upload().json()
        self.digest = initial["source_digest"]
        self.assertEqual(self.save(1, 1, "G1", 55).status_code, 200)
        with fitz.open() as replacement:
            replacement.new_page()
            pdf = replacement.tobytes()
        self.assertEqual(self.upload(2, content=pdf).status_code, 422)
        response = self.client.post(self.url + "/source", data={"revision": 2, "reason": "Yeni tarama"},
                                    files={"file": ("FM.092.pdf", pdf, "application/pdf")})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["pages"], [])
        self.assertEqual(self.save(1, 3, "G1", 55).status_code, 409)
        self.assertEqual(self.client.get(self.url + "/pages/1/image", params={"digest": self.digest}).status_code, 409)
        dep = self.client.app.dependency_overrides[get_db]()
        with next(dep) as db:
            audit = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
            self.assertEqual(audit.reason, "Yeni tarama")
            self.assertEqual(audit.old_values["pages"][0]["rows"][0]["animal"], 55)
            old_file = Path(settings.UPLOAD_DIR) / "fm092" / audit.old_values["source_file"]
            self.assertEqual(old_file.read_bytes(), self.pdf)
        dep.close()

    def test_independent_digital_and_unmodified_ocr(self):
        digital = {"animal": 6, "group": "G1", "lf24": 0, "rf24": 1, "lf48": 0, "rf48": None}
        def enter(revision, reason="", row=None):
            return self.client.put(self.url + "/digital", json={"revision": revision, "rows": [row or digital],
                                                                "reason": reason})
        first = enter(0)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["comparison"][0]["fields"]["lf24"]["status"], "SCAN_MISSING")
        self.digest = self.upload().json()["source_digest"]
        scan = {"form": "FM.092", "study_code": "GLP-A", "group": "G1",
                "rows": [{"animal": 6, "lf24": 0, "rf24": 2, "lf48": None, "rf48": 3}]}
        def read(page, output):
            with patch("app.services.fm092.parser._call_openai", return_value=output):
                return self.client.post(f"{self.url}/pages/{page}/read", params={"digest": self.digest})
        self.assertEqual(read(1, scan).status_code, 200)
        state = self.client.get(self.url).json()
        fields = state["comparison"][0]["fields"]
        self.assertEqual([fields[k]["status"] for k in ("lf24","rf24","lf48","rf48")],
                         ["MATCH", "MISMATCH", "UNREADABLE", "DIGITAL_MISSING"])
        self.assertEqual((fields["rf24"]["digital"], fields["rf24"]["ocr"]), (1, 2))
        self.assertEqual(self.save(1, state["revision"], "G1", 6, rows=[{k:v for k,v in digital.items() if k != "group"}]).status_code, 200)
        self.assertEqual(self.client.get(self.url).json()["comparison"][0]["fields"]["rf24"]["status"], "MISMATCH")
        self.assertEqual(enter(0).status_code, 409)
        self.assertEqual(enter(1, row={**digital, "rf24": 2}).status_code, 422)
        self.assertEqual(enter(1, "Dijital kayıt düzeltildi", {**digital, "rf24": 2}).json()["comparison"][0]["fields"]["rf24"]["status"], "MATCH")
        self.assertEqual(read(2, {**scan, "group": "G4"}).status_code, 200)
        self.assertEqual(self.client.get(self.url).json()["comparison"][0]["fields"]["rf24"]["status"], "IDENTITY_CONFLICT")
        wrong = read(2, {**scan, "study_code": "GLP-B"}).json()["workspace"]
        self.assertEqual(wrong["source_issues"], [{"page": 2, "issue": "STUDY_CODE"}])
        self.assertEqual(wrong["comparison"][0]["pages"], [1])
        with fitz.open() as replacement:
            replacement.new_page()
            pdf = replacement.tobytes()
        new_source = self.client.post(self.url + "/source", data={"revision": wrong["revision"], "reason": "Yeni tarama"},
                                      files={"file": ("FM.092.pdf", pdf, "application/pdf")}).json()
        self.assertEqual(new_source["digital"], wrong["digital"])
        self.assertEqual(new_source["ocr_pages"], [])
        self.assertEqual(new_source["comparison"][0]["fields"]["rf24"]["status"], "SCAN_MISSING")
        self.role = "SALES"
        self.assertEqual(enter(2).status_code, 403)

    def test_access_and_ocr_proposals(self):
        state = self.upload().json()
        self.digest = state["source_digest"]
        answer = {"form": "FM.092", "study_code": "GLP-A", "group": "G2",
                  "rows": [{"animal": 41, "lf24": 1, "rf24": None, "lf48": 2, "rf48": 3}]}
        with patch("app.services.fm092.parser._call_openai", return_value=answer):
            proposal = self.client.post(self.url + "/pages/2/read", params={"digest": self.digest})
        self.assertEqual(proposal.status_code, 200, proposal.text)
        self.assertEqual(proposal.json()["rows"][0]["animal"], 41)
        self.assertEqual(self.client.get(self.url).json()["pages"], [])
        for self.role in ["SALES", "STUDY_DIRECTOR"]:
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.upload().status_code, 403)
            self.assertEqual(self.client.get(self.url + "/pages/1/image").status_code, 403)
