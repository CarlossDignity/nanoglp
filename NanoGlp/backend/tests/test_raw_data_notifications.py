# Developer & Designer: Vioniqa
from datetime import date, datetime, timedelta
import os
import tempfile
import unittest
from unittest.mock import patch

import fitz
from fastapi.testclient import TestClient

_TMP_NOTIF = tempfile.TemporaryDirectory(prefix="nanoglp_notif_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_NOTIF.name}/test_notif.db"
os.environ["UPLOAD_DIR"] = f"{_TMP_NOTIF.name}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.audit_log import AuditLog
from app.models.study import Study, StudyStatus
from app.models.study_step import StepStatus, StudyStep
from app.models.user import User, UserRole
from app.services import raw_data_notifications as notif_svc
from app.services import raw_data_verification as raw_svc
from app.utils.security import create_access_token, get_password_hash


def _auth_header(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


def _make_pdf(text: str) -> bytes:
    doc = fitz.open()
    pg = doc.new_page()
    pg.insert_text((72, 72), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


class RawDataNotificationsAndGatesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        cls.client = TestClient(app)

        db = SessionLocal()
        try:
            cls.sysadmin = User(
                username="yigit.admin",
                email="yigit@nanolab.test",
                full_name="Yiğit Kadir",
                hashed_password=get_password_hash("Test1234!"),
                role=UserRole.SYSADMIN,
                is_active=True,
            )
            cls.emine = User(
                username="emine.qa",
                email="emine@nanolab.test",
                full_name="Emine Hanım",
                hashed_password=get_password_hash("Test1234!"),
                role=UserRole.TFM,
                is_active=True,
            )
            cls.ozkan = User(
                username="ozkan.exec",
                email="ozkan@nanolab.test",
                full_name="Özkan Bey",
                hashed_password=get_password_hash("Test1234!"),
                role=UserRole.EXECUTIVE,
                is_active=True,
            )
            cls.ezgi = User(
                username="ezgi.tech",
                email="ezgi@nanolab.test",
                full_name="Ezgi Yılmaz",
                hashed_password=get_password_hash("Test1234!"),
                role=UserRole.TECHNICIAN,
                is_active=True,
            )
            cls.sd = User(
                username="sd.lead",
                email="sd@nanolab.test",
                full_name="Çalışma Direktörü",
                hashed_password=get_password_hash("Test1234!"),
                role=UserRole.STUDY_DIRECTOR,
                is_active=True,
            )
            db.add_all([cls.sysadmin, cls.emine, cls.ozkan, cls.ezgi, cls.sd])
            db.commit()
            for u in (cls.sysadmin, cls.emine, cls.ozkan, cls.ezgi, cls.sd):
                db.refresh(u)

            cls.admin_h = _auth_header(cls.sysadmin)
            cls.emine_h = _auth_header(cls.emine)
            cls.ozkan_h = _auth_header(cls.ozkan)
            cls.ezgi_h = _auth_header(cls.ezgi)
            cls.sd_h = _auth_header(cls.sd)
        finally:
            db.close()

    @classmethod
    def tearDownClass(cls):
        engine.dispose()

    def _create_single_form_study(self, code: str, planned_day: date) -> tuple[int, int]:
        db = SessionLocal()
        try:
            study = Study(
                study_code=code,
                title=f"Notification Test Study {code}",
                template_code="ISO_10993_23_IC",
                test_item_name="Test Item",
                study_director_id=self.sd.id,
                status=StudyStatus.IN_PROGRESS,
                animal_count=2,
                acclimatization_start_date=planned_day,
                target_start_date=planned_day,
                target_end_date=planned_day + timedelta(days=3),
                dossier_metadata={
                    "raw_form_templates": {
                        "FM084": [
                            {
                                "page_key": "FM084-P1",
                                "day": -5,
                                "row_key": "ANIMAL-01",
                                "field_key": "weight_g",
                                "unit": "g",
                                "step_order": 1,
                                "expected_date": planned_day.isoformat(),
                            }
                        ]
                    }
                },
            )
            db.add(study)
            db.flush()
            step = StudyStep(
                study_id=study.id,
                step_order=1,
                step_name="Aklimatizasyon Tartımı",
                planned_start=datetime.combine(planned_day, datetime.min.time().replace(hour=9)),
                planned_end=datetime.combine(planned_day, datetime.min.time().replace(hour=10)),
                status=StepStatus.IN_PROGRESS,
            )
            step.assignees = [db.get(User, self.ezgi.id)]
            db.add(step)
            db.commit()
            return study.id, step.id
        finally:
            db.close()

    def test_01_dynamic_recipients_missing_raw_data_missing_scan_24h_email_and_gates(self):
        planned = date(2026, 11, 20)
        study_id, step_id = self._create_single_form_study("SYNTH-NOTIF-001", planned)

        # 1) SYSADMIN: Emine'yi uygulama içi bildirim alıcısı, Özkan Bey'i +24s e-posta alıcısı olarak ayarlar
        cfg_res = self.client.put(
            "/api/v1/notifications/settings",
            headers=self.admin_h,
            json={
                "in_app_recipient_user_ids": [self.emine.id],
                "email_recipient_user_ids": [self.ozkan.id],
                "email_escalation_hours": 24,
                "smtp_host": "smtp.test.local",
                "smtp_port": 587,
                "smtp_from_email": "glp@nanolab.test",
                "smtp_use_tls": True,
            },
        )
        self.assertEqual(cfg_res.status_code, 200, cfg_res.text)

        sent_emails: list[dict] = []

        def fake_smtp(smtp_cfg, recipients, subject, body, cc_recipients=None):
            sent_emails.append({
                "recipients": list(recipients),
                "cc_recipients": list(cc_recipients or []),
                "subject": subject,
                "body": body,
            })

        # 2) Ertesi gün 08:00 (+8 saat, henüz 24 saat dolmadı): Emine ekranda Ezgi uyarısını görür, mail henüz gitmez!
        t_plus_8h_local = datetime(2026, 11, 21, 8, 0)
        t_plus_8h_utc = datetime(2026, 11, 21, 5, 0)
        with patch.object(raw_svc, "_server_facility_now", return_value=t_plus_8h_local), \
             patch.object(raw_svc, "_server_utc_now", return_value=t_plus_8h_utc), \
             patch.object(notif_svc, "_send_email_smtp", side_effect=fake_smtp):
            emine_n = self.client.get("/api/v1/notifications/my", headers=self.emine_h).json()
            self.assertTrue(emine_n["is_recipient"])
            self.assertEqual(emine_n["unread_count"], 1)
            self.assertEqual(emine_n["items"][0]["alert_type"], "MISSING_RAW_DATA")
            self.assertIn("Ezgi Yılmaz", emine_n["items"][0]["message"])
            self.assertIn("SYNTH-NOTIF-001", emine_n["items"][0]["message"])
            self.assertIn("girmedi", emine_n["items"][0]["message"])
            self.assertEqual(len(sent_emails), 0)

            # Özkan Bey uygulama içi alıcı değil -> ekranında görmez
            ozkan_n = self.client.get("/api/v1/notifications/my", headers=self.ozkan_h).json()
            self.assertFalse(ozkan_n["is_recipient"])
            self.assertEqual(ozkan_n["items"], [])

            # Eksik ham veri varken Draft Report ve Çalışmayı Sonlandırma 409 ile engellenir!
            self.assertEqual(
                self.client.get(f"/api/v1/studies/{study_id}/raw-verification/draft-report", headers=self.sd_h).status_code,
                409,
            )
            self.assertEqual(
                self.client.post(f"/api/v1/studies/{study_id}/complete", headers=self.sd_h).status_code,
                409,
            )

        # 3) +25 saat sonra (2026-11-22 01:00 yerel): Özkan Bey'e otomatik e-posta gönderilir (tekrar denemede spam atmaz)
        t_plus_25h_local = datetime(2026, 11, 22, 1, 0)
        t_plus_25h_utc = datetime(2026, 11, 21, 22, 0)
        with patch.object(raw_svc, "_server_facility_now", return_value=t_plus_25h_local), \
             patch.object(raw_svc, "_server_utc_now", return_value=t_plus_25h_utc), \
             patch.object(notif_svc, "_send_email_smtp", side_effect=fake_smtp):
            chk1 = self.client.post("/api/v1/notifications/check-now", headers=self.admin_h).json()
            self.assertEqual(chk1["summary"]["emails_sent"], 1)
            self.assertEqual(len(sent_emails), 1)
            self.assertEqual(sent_emails[0]["recipients"], ["ozkan@nanolab.test"])
            self.assertIn("Çalışan : Ezgi Yılmaz", sent_emails[0]["body"])
            self.assertIn("Bildirilen Çalışma : SYNTH-NOTIF-001", sent_emails[0]["body"])
            self.assertIn("FM.084", sent_emails[0]["body"])
            self.assertIn("ham verisi girilmedi.", sent_emails[0]["body"])
            self.assertNotIn("tarama dosyası yüklenmedi.", sent_emails[0]["body"])

            # İkinci kontrol aynı uyarı için tekrar mail göndermez
            chk2 = self.client.post("/api/v1/notifications/check-now", headers=self.admin_h).json()
            self.assertEqual(chk2["summary"]["emails_sent"], 0)
            self.assertEqual(len(sent_emails), 1)

        # 4) Ezgi ham veriyi girer AMA taramasını yüklemez -> MISSING_RAW_DATA kapanır, MISSING_SCAN bildirimi açılır!
        with patch.object(raw_svc, "_server_facility_now", return_value=t_plus_25h_local), \
             patch.object(raw_svc, "_server_utc_now", return_value=t_plus_25h_utc), \
             patch.object(notif_svc, "_send_email_smtp", side_effect=fake_smtp):
            entry_res = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries",
                headers=self.ezgi_h,
                json={
                    "form_code": "FM084",
                    "page_key": "FM084-P1",
                    "row_key": "ANIMAL-01",
                    "field_key": "weight_g",
                    "raw_value": "3500",
                    "unit": "g",
                    "step_id": step_id,
                },
            )
            self.assertEqual(entry_res.status_code, 201, entry_res.text)

            emine_n2 = self.client.get("/api/v1/notifications/my", headers=self.emine_h).json()
            self.assertEqual(emine_n2["active_count"], 1)
            self.assertEqual(emine_n2["items"][0]["alert_type"], "MISSING_SCAN")
            self.assertIn("taramasını yüklemedi", emine_n2["items"][0]["message"])

            # Ham veri girildi ama tarama eksik -> Draft Report & Study Complete HÂLÂ 409 engelli!
            self.assertEqual(
                self.client.get(f"/api/v1/studies/{study_id}/raw-verification/draft-report", headers=self.sd_h).status_code,
                409,
            )
            self.assertEqual(
                self.client.get(f"/api/v1/studies/{study_id}/fm084/draft", headers=self.sd_h).status_code,
                409,
            )
            self.assertEqual(
                self.client.post(f"/api/v1/studies/{study_id}/complete", headers=self.sd_h).status_code,
                409,
            )

        # 5) SYSADMIN alıcıları anlık değiştirir: Emine'yi çıkarır, Özkan Bey'i uygulama içine alır; Özkan'ı mailden çıkarır
        swap_res = self.client.put(
            "/api/v1/notifications/settings",
            headers=self.admin_h,
            json={
                "in_app_recipient_user_ids": [self.ozkan.id],
                "email_recipient_user_ids": [],
            },
        )
        self.assertEqual(swap_res.status_code, 200)

        with patch.object(raw_svc, "_server_facility_now", return_value=t_plus_25h_local), \
             patch.object(raw_svc, "_server_utc_now", return_value=t_plus_25h_utc), \
             patch.object(notif_svc, "_send_email_smtp", side_effect=fake_smtp):
            self.assertFalse(self.client.get("/api/v1/notifications/my", headers=self.emine_h).json()["is_recipient"])
            ozkan_now = self.client.get("/api/v1/notifications/my", headers=self.ozkan_h).json()
            self.assertTrue(ozkan_now["is_recipient"])
            self.assertEqual(ozkan_now["active_count"], 1)

        # 6) Tarama PDF'si yüklendiğinde MISSING_SCAN otomatik kapanır, Draft Report ve Çalışmayı Sonlandırma açılır!
        pdf_bytes = _make_pdf("SYNTH-NOTIF-001 FM084-P1 3500g")
        ok_ocr = {
            "page_count": 1,
            "ocr_status": "COMPLETED",
            "pages": [
                {
                    "pdf_page_number": 1,
                    "detected_study_code": "SYNTH-NOTIF-001",
                    "detected_page_key": "FM084-P1",
                    "page_state": "readable",
                    "readings": [
                        {"row_key": "ANIMAL-01", "field_key": "weight_g", "ocr_raw_text": "3500", "ocr_value": "3500", "ocr_unit": "g", "ocr_state": "readable"}
                    ],
                }
            ],
        }
        with patch.object(raw_svc, "extract_scan_pages", return_value=ok_ocr), \
             patch.object(raw_svc, "_server_facility_now", return_value=t_plus_25h_local), \
             patch.object(raw_svc, "_server_utc_now", return_value=t_plus_25h_utc):
            up = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/scan-batches",
                headers=self.sd_h,
                files={"file": ("FM084_P1.pdf", pdf_bytes, "application/pdf")},
                data={"form_code": "FM084"},
            )
            self.assertEqual(up.status_code, 200, up.text)

            ozkan_after = self.client.get("/api/v1/notifications/my", headers=self.ozkan_h).json()
            self.assertEqual(ozkan_after["active_count"], 0)

            draft_ok = self.client.get(f"/api/v1/studies/{study_id}/raw-verification/draft-report", headers=self.sd_h)
            self.assertEqual(draft_ok.status_code, 200)

            comp_ok = self.client.post(f"/api/v1/studies/{study_id}/complete", headers=self.sd_h)
            self.assertEqual(comp_ok.status_code, 200)
            self.assertEqual(comp_ok.json()["status"], "COMPLETED")

    def test_02_test_email_saves_inline_smtp_and_falls_back_to_actor_email(self):
        # Clear SMTP & recipients first
        self.client.put(
            "/api/v1/notifications/settings",
            headers=self.admin_h,
            json={
                "email_recipient_user_ids": [],
                "extra_email_addresses": [],
                "smtp_host": "",
            },
        )
        captured: list[dict] = []

        def fake_smtp(smtp_cfg, recipients, subject, body, cc_recipients=None):
            captured.append({
                "smtp_cfg": smtp_cfg,
                "recipients": recipients,
                "cc_recipients": list(cc_recipients or []),
                "subject": subject,
                "body": body,
            })

        # Save CC recipients once, then send test email with custom subject & body using saved settings
        save_cc = self.client.put(
            "/api/v1/notifications/settings",
            headers=self.admin_h,
            json={
                "cc_email_addresses": ["cc1@nanolab.test", "cc2@nanolab.test", "yigit@nanolab.test"],
            },
        )
        self.assertEqual(save_cc.status_code, 200)

        with patch.object(notif_svc, "_send_email_smtp", side_effect=fake_smtp):
            res = self.client.post(
                "/api/v1/notifications/test-email",
                headers=self.admin_h,
                json={
                    "subject": "Özel Test Konusu",
                    "body": "Özel test mesajı içeriği.",
                    "smtp_host": "smtp.kurum.test",
                    "smtp_port": 465,
                    "smtp_username": "glp@kurum.test",
                    "smtp_password": "secret",
                    "smtp_from_email": "glp@kurum.test",
                    "smtp_use_tls": True,
                },
            )
            self.assertEqual(res.status_code, 200, res.text)
            data = res.json()
            self.assertEqual(data["recipients"], ["yigit@nanolab.test"])
            # yigit@nanolab.test is already in To -> deduplicated out of CC
            self.assertEqual(data["cc_recipients"], ["cc1@nanolab.test", "cc2@nanolab.test"])
            self.assertEqual(len(captured), 1)
            self.assertEqual(captured[0]["smtp_cfg"]["host"], "smtp.kurum.test")
            self.assertEqual(captured[0]["smtp_cfg"]["port"], 465)
            self.assertEqual(captured[0]["subject"], "Özel Test Konusu")
            self.assertEqual(captured[0]["body"], "Özel test mesajı içeriği.")
            self.assertEqual(captured[0]["cc_recipients"], ["cc1@nanolab.test", "cc2@nanolab.test"])

        # Verify persisted in settings
        cfg = self.client.get("/api/v1/notifications/settings", headers=self.admin_h).json()
        self.assertTrue(cfg["smtp"]["configured"])
        self.assertEqual(cfg["smtp"]["host"], "smtp.kurum.test")
        self.assertEqual(cfg["smtp"]["port"], 465)
        self.assertEqual(cfg["cc_email_addresses"], ["cc1@nanolab.test", "cc2@nanolab.test", "yigit@nanolab.test"])

    def test_03_custom_email_template_and_scan_specific_wording(self):
        planned = date(2026, 11, 15)
        study_id, step_id = self._create_single_form_study("SYNTH-NOTIF-TPL", planned)

        # Save a custom template with dynamic variables
        custom_body = "ÖZEL ŞABLON | {calisan} | {calisma_kodu} | {form_kodu} {sayfa_adi} {eksik_detay}"
        res = self.client.put(
            "/api/v1/notifications/settings",
            headers=self.admin_h,
            json={
                "email_recipient_user_ids": [self.ozkan.id],
                "cc_email_addresses": ["cc-tpl@nanolab.test"],
                "email_escalation_hours": 24,
                "email_subject_template": "[ÖZEL] {eksik_tur} - {calisma_kodu}",
                "email_body_template": custom_body,
                "smtp_host": "smtp.test.local",
                "smtp_port": 587,
                "smtp_from_email": "glp@nanolab.test",
            },
        )
        self.assertEqual(res.status_code, 200, res.text)

        # Ezgi enters raw data on planned day, does NOT upload scan
        t_enter_local = datetime(2026, 11, 15, 10, 0)
        t_enter_utc = datetime(2026, 11, 15, 7, 0)
        with patch.object(raw_svc, "_server_facility_now", return_value=t_enter_local), \
             patch.object(raw_svc, "_server_utc_now", return_value=t_enter_utc):
            er = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries",
                headers=self.ezgi_h,
                json={
                    "form_code": "FM084",
                    "page_key": "FM084-P1",
                    "row_key": "ANIMAL-01",
                    "field_key": "weight_g",
                    "raw_value": "3400",
                    "unit": "g",
                    "step_id": step_id,
                },
            )
            self.assertEqual(er.status_code, 201, er.text)

        # +26 hours later: only MISSING_SCAN triggers, renders custom template with "tarama dosyası yüklenmedi."
        sent: list[dict] = []

        def fake_smtp(smtp_cfg, recipients, subject, body, cc_recipients=None):
            sent.append({"recipients": recipients, "cc": cc_recipients, "subject": subject, "body": body})

        t_late_local = datetime(2026, 11, 16, 12, 0)
        t_late_utc = datetime(2026, 11, 16, 9, 0)
        with patch.object(raw_svc, "_server_facility_now", return_value=t_late_local), \
             patch.object(raw_svc, "_server_utc_now", return_value=t_late_utc), \
             patch.object(notif_svc, "_send_email_smtp", side_effect=fake_smtp):
            chk = self.client.post("/api/v1/notifications/check-now", headers=self.admin_h).json()
            self.assertEqual(chk["summary"]["emails_sent"], 1)
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0]["subject"], "[ÖZEL] Tarama Dosyası Eksik - SYNTH-NOTIF-TPL")
            self.assertIn("ÖZEL ŞABLON | Ezgi Yılmaz | SYNTH-NOTIF-TPL | FM.084", sent[0]["body"])
            self.assertIn("tarama dosyası yüklenmedi.", sent[0]["body"])
            self.assertNotIn("ham verisi girilmedi.", sent[0]["body"])
            self.assertEqual(sent[0]["cc"], ["cc-tpl@nanolab.test"])


if __name__ == "__main__":
    unittest.main()
