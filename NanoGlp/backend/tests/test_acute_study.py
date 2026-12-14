"""Local HTTP regression tests for the acute sample workspace."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints.samples import router
from app.config import settings
from app.database import Base, get_db
from app.models.sample import SampleRecord
from app.models.user import User
from app.utils.security import get_current_user


class AcuteTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(settings, "UPLOAD_DIR", directory))
        engine = create_engine(f"sqlite:///{Path(directory) / 'test.db'}")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine)
        with sessions.begin() as db:
            db.add(User(username="reviewer", role="SYSADMIN", full_name="Reviewer"))
            db.add(SampleRecord(study_code="GLP-A", template_code="ISO_10993_11_ACUTE"))
            db.add(SampleRecord(study_code="GLP-B", template_code="ISO_10993_11_SUBACUTE"))
        def session():
            with sessions() as db:
                yield db
        def actor():
            with sessions() as db:
                u = db.query(User).one()
                list(u.role_memberships)
                u.allowed_menus = ["samples"]
                u.screen_permissions = {"samples": self.access}
                return u
        self.access = "WRITE"
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides.update({get_db: session, get_current_user: actor})
        self.client = self.enterContext(TestClient(app))
        self.url = "/samples/1/acute/"
        with pymupdf.open() as doc:
            doc.new_page()
            doc.new_page()
            self.pdf = doc.tobytes()

    def upload(self, form, revision=0, filename=None):
        return self.client.post(self.url + form + "/source", data={"revision": revision},
                                files={"file": (filename or form + ".pdf", self.pdf, "application/pdf")})

    def test_source_index_and_access(self):
        metadata = self.client.get(self.url + "FM090").json()
        mapping = {f["form"]: f["section"] for f in metadata["forms"]}
        self.assertEqual((mapping["FM090"],mapping["FM091"],mapping["FM084"]), ("22.1","22.2–22.4","22.5"))
        self.assertEqual(self.client.get("/samples/2/acute/FM084").status_code, 422)
        self.assertEqual(self.upload("FM084", filename="FM.091.pdf").status_code, 422)
        for form in ("EX001", "FM024", "FM225", "ETHICS", "PLAN", "SCHEDULE", "REPORT", "FM083"):
            saved = self.upload(form)
            self.assertEqual(saved.status_code, 200, saved.text)
            digest = saved.json()["source"]["digest"]
            self.assertEqual(self.client.get(self.url + form + "/source", params={"digest":digest}).content, self.pdf)
        self.access = "READ"
        self.assertFalse(self.client.get(self.url + "FM091").json()["can_edit"])
        self.assertEqual(self.upload("FM091").status_code, 403)

    def test_independent_weight_records_and_revision(self):
        url = self.url + "FM084"
        row = {"group":"G1", "animal":"7", "period":"D1", "field":"weight_g", "value":"20,30"}
        first = self.client.put(url + "/digital", json={"revision":0,"rows":[row]})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["comparison"][0]["status"], "SCAN_MISSING")
        self.assertEqual(self.upload("FM084", 0).status_code, 409)
        uploaded = self.upload("FM084", 1).json()
        digest = uploaded["source"]["digest"]
        preview = self.client.get(url + "/pages/1/image", params={"digest":digest})
        self.assertTrue(preview.content.startswith(b"\x89PNG"))
        self.assertEqual(self.client.get(url + "/pages/3/image", params={"digest":digest}).status_code, 422)
        def read(page, code, value):
            with patch("app.services.acute_study.parser._call_openai", return_value={
                "form":"FM.084", "study_code":code, "rows":[{**row,"value":value}]}):
                response = self.client.post(url + f"/pages/{page}/read", params={"digest":digest})
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()
        self.assertEqual(read(1, "GLP-A", "20.3")["comparison"][0]["status"], "MATCH")
        bad = read(1, "GLP-A", "20,9")
        self.assertEqual(bad["comparison"][0]["status"], "MISMATCH")
        self.assertEqual(bad["digital"]["rows"][0]["value"], "20,30")
        self.assertEqual(read(1, "GLP-A", None)["comparison"][0]["status"], "UNREADABLE")
        self.assertEqual(read(2, "GLP-A", "20,3")["comparison"][0]["status"], "IDENTITY_CONFLICT")
        wrong = read(1, "GLP-B", "1")
        self.assertEqual(wrong["issues"], [{"page":1,"issue":"STUDY_CODE"}])
        self.assertEqual(wrong["comparison"][0]["pages"], [2])
        self.assertEqual(self.client.put(url+"/digital",json={"rows":[],"revision":wrong["revision"]}).status_code,422)
        self.assertEqual(self.client.get(self.url+"FM091").json()["comparison"], [])

    def test_distinct_clinical_periods_and_study_wide_mortality(self):
        clinical = {"group":"G1","animal":"2","field":"clinical_sign","value":"1"}
        rows = [{**clinical, "period":p} for p in ["D0","IMMEDIATE","4H"]]
        response = self.client.put(self.url+"FM091/digital",json={"rows":rows,"revision":0})
        self.assertEqual(len(response.json()["comparison"]),3)
        response = self.client.put(self.url+"FM091/digital",json={"rows":[rows[0],rows[0]],"revision":1})
        self.assertEqual(response.status_code,422)
        mortality = dict(group=None,animal=None,period="D0",field="morning_mortality",value="Hayır")
        response = self.client.put(self.url+"FM090/digital",json={"rows":[mortality],"revision":0})
        self.assertEqual(response.status_code,200,response.text)
