"""
Bağımsız Birleşik Aday (PR #13 + PR #12 + PR #14) Doğrulama ve Gerçek Tarayıcı (Headless Chrome) E2E Paketi
Taban: cdd5bb75e3df761a27467f5ce6896223048c1ead
Birleştirilen PR'lar (sırasıyla):
  1. PR #13: b0b46871eefc0d1019623ece2e435c98890aec04
  2. PR #12: 2b3107052cde6b915003c3092fb1668a4efa6d6d
  3. PR #14: ad21cd493f235719ebac0d9417d116980bc621e6

Bu betik canlı nanolab_glp.db veya mevcut uploads klasörüne dokunmadan,
tamamen izole geçici SQLite veritabanı ve gerçek Headless Chrome (CDP) ile
varsayılan frontend/dist paketini sunan FastAPI üzerinde 6 öncelikli maddeyi doğrular.
"""

import atexit
import base64
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

TMP_DIR = tempfile.mkdtemp(prefix="nanoglp_qa_combined_")
DB_PATH = os.path.join(TMP_DIR, "qa_combined.db")
UPLOAD_DIR = os.path.join(TMP_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if not (BACKEND_DIR / "app").exists():
    REPO_ROOT = Path(__file__).resolve().parents[1]
    BACKEND_DIR = REPO_ROOT / "backend"

sys.path.insert(0, str(BACKEND_DIR))
sys.stdout.reconfigure(encoding="utf-8")

from docx import Document  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import uvicorn  # noqa: E402

from app.api.v1.endpoints.auth import reset_login_rate_limiter  # noqa: E402
from app.database import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.study import Study, StudyStatus  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.models.user_access_log import UserAccessLog  # noqa: E402
from app.models.user_activity import UserActivityOpen, UserActivitySession  # noqa: E402
from app.seed import DEFAULT_PASSWORD, reset_schema, seed_personnel  # noqa: E402
from app.services.scheduling_engine import schedule_new_study  # noqa: E402
from app.services.study_plan_docx import generate_study_plan_docx  # noqa: E402
from app.services.user_activity import activity_now  # noqa: E402
from app.utils.security import get_password_hash  # noqa: E402


def _cleanup():
    try:
        engine.dispose()
    except Exception:
        pass
    shutil.rmtree(TMP_DIR, ignore_errors=True)


atexit.register(_cleanup)


def find_browser_binary() -> str:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    raise RuntimeError("Headless Chrome/Edge binary not found")


def get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class CDPPage:
    """Minimal raw-socket WebSocket client for Chrome DevTools Protocol."""

    def __init__(self, ws_url: str):
        without_scheme = ws_url.replace("ws://", "")
        host_port, path = without_scheme.split("/", 1)
        host, port_str = host_port.split(":")
        self.sock = socket.create_connection((host, int(port_str)), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        handshake = (
            f"GET /{path} HTTP/1.1\r\n"
            f"Host: {host_port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(handshake.encode("ascii"))
        resp = b""
        while b"\r\n\r\n" not in resp:
            resp += self.sock.recv(1024)
        self.msg_id = 0

    def _recv_exact(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("CDP socket closed")
            buf += chunk
        return buf

    def _send_frame(self, opcode: int, payload: bytes):
        mask = os.urandom(4)
        header = bytearray([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(n.to_bytes(2, "big"))
        else:
            header.append(0x80 | 127)
            header.extend(n.to_bytes(8, "big"))
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def call(self, method: str, params: dict | None = None) -> dict:
        self.msg_id += 1
        call_id = self.msg_id
        payload = json.dumps({"id": call_id, "method": method, "params": params or {}}).encode("utf-8")
        self._send_frame(0x1, payload)

        while True:
            first2 = self._recv_exact(2)
            opcode = first2[0] & 0x0F
            plen = first2[1] & 0x7F
            if plen == 126:
                plen = int.from_bytes(self._recv_exact(2), "big")
            elif plen == 127:
                plen = int.from_bytes(self._recv_exact(8), "big")
            data = self._recv_exact(plen)
            if opcode == 0x9:
                self._send_frame(0xA, data)
                continue
            if opcode == 0x8:
                raise ConnectionError("CDP WebSocket closed")
            msg = json.loads(data.decode("utf-8"))
            if msg.get("id") == call_id:
                if "error" in msg:
                    raise AssertionError(f"CDP error in {method}: {msg['error']}")
                return msg.get("result", {})

    def eval(self, expression: str, await_promise: bool = True):
        res = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
        )
        if "exceptionDetails" in res:
            raise AssertionError(f"JS exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    def wait_for(self, js_predicate: str, timeout: float = 15.0, poll: float = 0.15):
        deadline = time.time() + timeout
        last_val = None
        while time.time() < deadline:
            try:
                last_val = self.eval(js_predicate)
                if last_val:
                    return last_val
            except Exception:
                pass
            time.sleep(poll)
        raise AssertionError(f"Timeout waiting for JS predicate: {js_predicate} (last={last_val!r})")

    def wait_origin(self, expected_origin: str, timeout: float = 15.0) -> bool:
        return bool(
            self.wait_for(
                f"window.location.origin === {json.dumps(expected_origin)} && document.readyState !== 'loading'",
                timeout=timeout,
            )
        )

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


class CombinedCandidateQAVerification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dist_index = REPO_ROOT / "frontend" / "dist" / "index.html"
        if not dist_index.is_file():
            raise RuntimeError(f"Default frontend/dist/index.html missing at {dist_index}")

        reset_schema()
        reset_login_rate_limiter()
        db = SessionLocal()
        try:
            seed_personnel(db)
        finally:
            db.close()

        cls.port = get_free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        config = uvicorn.Config(app, host="127.0.0.1", port=cls.port, log_level="warning")
        cls.server = uvicorn.Server(config)
        cls.server_thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.server_thread.start()

        for _ in range(50):
            try:
                with urllib.request.urlopen(f"{cls.base_url}/api/v1/health", timeout=1) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.1)

        cls.debug_port = get_free_port()
        cls.profile_dir = tempfile.mkdtemp(prefix="nanoglp_chrome_combined_")
        browser_bin = find_browser_binary()
        cls.browser_proc = subprocess.Popen(
            [
                browser_bin,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={cls.profile_dir}",
                f"--remote-debugging-port={cls.debug_port}",
                f"{cls.base_url}/login",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        for _ in range(50):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{cls.debug_port}/json/list", timeout=2) as r:
                    targets = json.loads(r.read().decode("utf-8"))
                    if [t for t in targets if t.get("type") == "page"]:
                        break
            except Exception:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "browser_proc") and cls.browser_proc:
            cls.browser_proc.terminate()
            try:
                cls.browser_proc.wait(timeout=5)
            except Exception:
                cls.browser_proc.kill()
        if hasattr(cls, "profile_dir") and cls.profile_dir:
            shutil.rmtree(cls.profile_dir, ignore_errors=True)
        if hasattr(cls, "server") and cls.server:
            cls.server.should_exit = True
            cls.server_thread.join(timeout=5)

    def _list_page_targets(self) -> list[dict]:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.debug_port}/json/list", timeout=5) as r:
            return [t for t in json.loads(r.read().decode("utf-8")) if t.get("type") == "page"]

    def _new_tab(self, url: str) -> tuple[str, CDPPage]:
        req = urllib.request.Request(f"http://127.0.0.1:{self.debug_port}/json/new?{url}", method="PUT")
        with urllib.request.urlopen(req, timeout=5) as r:
            target = json.loads(r.read().decode("utf-8"))
        page = CDPPage(target["webSocketDebuggerUrl"])
        page.wait_origin(self.base_url)
        return target["id"], page

    def _close_tab(self, target_id: str):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.debug_port}/json/close/{target_id}", timeout=5) as r:
            r.read()

    def _api_request(self, method: str, path: str, token: str | None = None, payload: dict | None = None) -> tuple[int, dict]:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_01_email_case_insensitive_uniqueness_and_legacy_duplicate_protection(self):
        """
        Madde 1 & 2:
        - Farklı harf büyüklüğüyle yinelenen e-posta oluşturma/güncelleme tüm uçlarda reddediliyor.
        - Eski yinelenen e-postalarda yanlış hesaba giriş olmuyor; kullanıcı adıyla giriş korunuyor.
        - Başarısız giriş kaydı (LOGIN_FAILED) yanlış kişiye bağlanmıyor.
        """
        reset_login_rate_limiter()
        client = TestClient(app)
        r_login = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": DEFAULT_PASSWORD},
            headers={"X-Forwarded-For": "10.10.1.1"},
        )
        self.assertEqual(r_login.status_code, 200)
        h_admin = {"Authorization": f"Bearer {r_login.json()['access_token']}"}

        db = SessionLocal()
        try:
            ezgi = db.query(User).filter(User.username == "ezgi").one()
            invivo1 = db.query(User).filter(User.username == "invivo_1").one()

            # İlk olarak Ezgi'ye büyük/küçük harf karışık bir e-posta ata -> küçük harfe kanonikleşmeli
            r_init = client.put(
                f"/api/v1/users/{ezgi.id}",
                headers=h_admin,
                json={"email": "  Ezgi.Akin@NanoLab.com  "},
            )
            self.assertEqual(r_init.status_code, 200, r_init.text)
            self.assertEqual(r_init.json()["email"], "ezgi.akin@nanolab.com")

            # 1a) POST /api/v1/personnel/ ile büyük/küçük harf türevi e-posta reddi
            r_p = client.post(
                "/api/v1/personnel/",
                headers=h_admin,
                json={"full_name": "Kopya Personel", "email": "  Ezgi.Akin@NANOLAB.com  ", "role": "TECHNICIAN"},
            )
            self.assertEqual(r_p.status_code, 400, r_p.text)

            # 1b) POST /api/v1/users ile büyük/küçük harf türevi e-posta reddi
            r_u = client.post(
                "/api/v1/users",
                headers=h_admin,
                json={
                    "username": "kopya_user",
                    "full_name": "Kopya User",
                    "email": "EZGI.AKIN@nanolab.com",
                    "role": "TECHNICIAN",
                    "password": DEFAULT_PASSWORD,
                },
            )
            self.assertEqual(r_u.status_code, 400, r_u.text)

            # 1c) PUT /api/v1/users/{id} ile başka kullanıcının e-postasını büyük harfle alma reddi
            r_put = client.put(
                f"/api/v1/users/{invivo1.id}",
                headers=h_admin,
                json={"email": "Ezgi.Akin@NanoLab.com"},
            )
            self.assertEqual(r_put.status_code, 400, r_put.text)

            # 1d) PATCH /api/v1/personnel/{id}/contact ile başka kullanıcının e-postasını alma reddi
            r_patch = client.patch(
                f"/api/v1/personnel/{invivo1.id}/contact",
                headers=h_admin,
                json={"email": "EZGI.AKIN@NANOLAB.COM", "phone": "+90 555 000 00 00"},
            )
            self.assertEqual(r_patch.status_code, 400, r_patch.text)

            # 2) Eski veritabanında büyük/küçük harf farklı yinelenen e-posta simülasyonu
            u_alpha = User(
                username="legacy.alpha",
                full_name="Legacy Alpha",
                email="duplicate.legacy@example.com",
                role=UserRole.TECHNICIAN,
                hashed_password=get_password_hash(DEFAULT_PASSWORD),
                is_active=True,
            )
            u_beta = User(
                username="legacy.beta",
                full_name="Legacy Beta",
                email="Duplicate.Legacy@Example.com",
                role=UserRole.TECHNICIAN,
                hashed_password=get_password_hash("BetaSecret2026!"),
                is_active=True,
            )
            db.add_all([u_alpha, u_beta])
            db.commit()
            db.refresh(u_alpha)
            db.refresh(u_beta)

            # Yinelenen e-posta ile giriş (her iki şifre ve harf biçimiyle) 401 dönmeli
            for email_attempt, pw_attempt, ip_addr in [
                ("duplicate.legacy@example.com", DEFAULT_PASSWORD, "10.10.2.1"),
                ("Duplicate.Legacy@Example.com", "BetaSecret2026!", "10.10.2.2"),
            ]:
                r_amb = client.post(
                    "/api/v1/auth/login",
                    json={"username": email_attempt, "password": pw_attempt},
                    headers={"X-Forwarded-For": ip_addr},
                )
                self.assertEqual(r_amb.status_code, 401, f"Belirsiz e-posta ile giriş reddedilmeli: {email_attempt}")

            # Başarısız kayıt (LOGIN_FAILED) ne u_alpha ne de u_beta kullanıcısına bağlanmamalı!
            db.expire_all()
            wrongly_bound_access = (
                db.query(UserAccessLog)
                .filter(
                    UserAccessLog.event_type == "LOGIN_FAILED",
                    UserAccessLog.user_id.in_([u_alpha.id, u_beta.id]),
                )
                .count()
            )
            self.assertEqual(wrongly_bound_access, 0, "LOGIN_FAILED UserAccessLog yanlış kişiye bağlanmamalı")

            wrongly_bound_audit = (
                db.query(AuditLog)
                .filter(
                    AuditLog.action == "LOGIN_FAILED",
                    AuditLog.user_id.in_([u_alpha.id, u_beta.id]),
                )
                .count()
            )
            self.assertEqual(wrongly_bound_audit, 0, "LOGIN_FAILED AuditLog yanlış kişiye bağlanmamalı")

            # Kullanıcı adıyla giriş her iki hesap için de sorunsuz çalışmalı
            r_alpha = client.post(
                "/api/v1/auth/login",
                json={"username": "legacy.alpha", "password": DEFAULT_PASSWORD},
                headers={"X-Forwarded-For": "10.10.2.3"},
            )
            self.assertEqual(r_alpha.status_code, 200)
            self.assertEqual(r_alpha.json()["user"]["username"], "legacy.alpha")

            r_beta = client.post(
                "/api/v1/auth/login",
                json={"username": "legacy.beta", "password": "BetaSecret2026!"},
                headers={"X-Forwarded-For": "10.10.2.4"},
            )
            self.assertEqual(r_beta.status_code, 200)
            self.assertEqual(r_beta.json()["user"]["username"], "legacy.beta")
        finally:
            db.close()

    def test_02_chrome_user_management_contacts_docx_section22_and_workload_clean(self):
        """
        Madde 4 & 5 (Gerçek Headless Chrome + FastAPI frontend/dist):
        - Kullanıcı Yönetimi (/users) ekranında kullanıcı adına tıklanınca telefon/e-posta açılıyor;
          kaydetme, yeniden açma ve boşaltma çalışıyor.
        - Telefon DOCX Bölüm 22'ye (LIST OF STUDY PERSONNEL) yansıyor, boşaltınca TBD oluyor.
        - İş Yükü (/personnel) günlük ve haftalık görünümde (ve Personel Ekle modalında)
          iletişim bölümü veya girişi yok.
        """
        reset_login_rate_limiter()
        db = SessionLocal()
        try:
            ezgi = db.query(User).filter(User.username == "ezgi").one()
            ezgi.email = "ezgi.akin@nanolab.com"
            ezgi.phone = None
            study = Study(
                study_code="GLP2026-QA14",
                title="Combined Candidate Contact & DOCX Verification Study",
                test_item_name="Contact Lens Solution",
                study_director_id=ezgi.id,
                status=StudyStatus.DRAFT,
            )
            db.add(study)
            db.commit()
            schedule_new_study(db, study.id, date(2026, 12, 7))
            study_id = study.id
            ezgi_id = ezgi.id
        finally:
            db.close()

        targets = self._list_page_targets()
        cdp = CDPPage(targets[0]["webSocketDebuggerUrl"])
        try:
            self.assertTrue(cdp.wait_origin(self.base_url), "Chrome başlangıç origin adresine ulaşamadı")
            cdp.eval("localStorage.clear(); sessionStorage.clear(); window.location.href = '/login'; 'ok';")
            cdp.wait_for("window.location.pathname === '/login' && document.querySelectorAll('input').length >= 2")

            cdp.eval(
                f"""
                (() => {{
                  const inputs = document.querySelectorAll('input');
                  const setVal = (el, val) => {{
                    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    setter.call(el, val);
                    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    el.dispatchEvent(new Event('change', {{ bubbles: true }}));
                  }};
                  setVal(inputs[0], 'admin');
                  setVal(inputs[1], {json.dumps(DEFAULT_PASSWORD)});
                  const btn = document.querySelector('button[type="submit"]') || document.querySelector('button');
                  btn.click();
                  return true;
                }})()
                """
            )
            cdp.wait_for("Boolean(localStorage.getItem('nanolab_glp_jwt')) && !window.location.pathname.includes('/login')")

            # 1) /users (Kullanıcı Yönetimi) ekranına git ve 'Ezgi Nur AKIN' kullanıcı adına tıkla
            cdp.eval("window.history.pushState({}, '', '/users'); window.dispatchEvent(new PopStateEvent('popstate')); 'ok';")
            cdp.wait_for("Boolean(document.querySelector('button[aria-label=\"Ezgi Nur AKIN kullanıcısını düzenle\"]'))")

            cdp.eval("document.querySelector('button[aria-label=\"Ezgi Nur AKIN kullanıcısını düzenle\"]').click(); true;")
            cdp.wait_for("Boolean(document.querySelector('input#user-phone') && document.querySelector('input[aria-label=\"Kurumsal e-posta\"]'))")

            modal_fields = cdp.eval(
                """
                (() => ({
                  email: document.querySelector('input[aria-label="Kurumsal e-posta"]').value,
                  phone: document.querySelector('input#user-phone').value
                }))()
                """
            )
            self.assertEqual(modal_fields["email"], "ezgi.akin@nanolab.com")
            self.assertEqual(modal_fields["phone"], "")

            # Telefon numarasını '+90 555 444 33 22' olarak gir ve Değişiklikleri Kaydet'e tıkla
            cdp.eval(
                """
                (() => {
                  const phoneInp = document.querySelector('input#user-phone');
                  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                  setter.call(phoneInp, '+90 555 444 33 22');
                  phoneInp.dispatchEvent(new Event('input', { bubbles: true }));
                  phoneInp.dispatchEvent(new Event('change', { bubbles: true }));
                  const saveBtn = document.querySelector('button[type="submit"]') || Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('Kaydet'));
                  saveBtn.click();
                  return true;
                })()
                """
            )
            cdp.wait_for("!document.querySelector('input#user-phone') && !document.querySelector('.animate-spin')")
            time.sleep(0.15)

            # Kullanıcı adına tekrar tıklayarak yeniden aç ve telefonun korunduğunu doğrula
            cdp.eval("document.querySelector('button[aria-label=\"Ezgi Nur AKIN kullanıcısını düzenle\"]').click(); true;")
            cdp.wait_for("Boolean(document.querySelector('input#user-phone'))")
            reopened_phone = cdp.eval("document.querySelector('input#user-phone').value")
            self.assertEqual(reopened_phone, "+90 555 444 33 22", "Yeniden açıldığında kaydedilen telefon görünmeli")

            # DOCX Bölüm 22'de (Personnel tablosunda) telefonun '+90 555 444 33 22' olduğunu doğrula
            db = SessionLocal()
            try:
                db.expire_all()
                study_obj = db.get(Study, study_id)
                doc_1 = Document(io.BytesIO(generate_study_plan_docx(db, study_obj)))
                personnel_table_1 = next(t for t in doc_1.tables if t.cell(0, 0).text.strip() == "Personnel")
                director_cell_1 = personnel_table_1.rows[1].cells[1].text
                self.assertIn("Telephone: +90 555 444 33 22", director_cell_1)
                self.assertIn("ezgi.akin@nanolab.com", director_cell_1)
            finally:
                db.close()

            # Şimdi açık olan modalda telefonu boşalt ('') ve Değişiklikleri Kaydet'e tıkla
            cdp.eval(
                """
                (() => {
                  const phoneInp = document.querySelector('input#user-phone');
                  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                  setter.call(phoneInp, '');
                  phoneInp.dispatchEvent(new Event('input', { bubbles: true }));
                  phoneInp.dispatchEvent(new Event('change', { bubbles: true }));
                  const saveBtn = document.querySelector('button[type="submit"]') || Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('Kaydet'));
                  saveBtn.click();
                  return true;
                })()
                """
            )
            cdp.wait_for("!document.querySelector('input#user-phone') && !document.querySelector('.animate-spin')")
            time.sleep(0.15)

            # Tekrar açıp telefonun boş ('') ve e-postanın korunduğunu doğrula
            cdp.eval("document.querySelector('button[aria-label=\"Ezgi Nur AKIN kullanıcısını düzenle\"]').click(); true;")
            cdp.wait_for("Boolean(document.querySelector('input#user-phone'))")
            cleared_fields = cdp.eval(
                """
                (() => ({
                  email: document.querySelector('input[aria-label="Kurumsal e-posta"]').value,
                  phone: document.querySelector('input#user-phone').value
                }))()
                """
            )
            self.assertEqual(cleared_fields["phone"], "")
            self.assertEqual(cleared_fields["email"], "ezgi.akin@nanolab.com")

            # DOCX Bölüm 22'de telefonun tekrar 'TBD' olduğunu doğrula
            db = SessionLocal()
            try:
                db.expire_all()
                ezgi_after = db.get(User, ezgi_id)
                self.assertIsNone(ezgi_after.phone, "Boşaltılan telefon DB'de None olmalı")
                self.assertEqual(ezgi_after.email, "ezgi.akin@nanolab.com", "Telefon boşaltılırken e-posta korunmalı")

                study_obj = db.get(Study, study_id)
                doc_2 = Document(io.BytesIO(generate_study_plan_docx(db, study_obj)))
                personnel_table_2 = next(t for t in doc_2.tables if t.cell(0, 0).text.strip() == "Personnel")
                director_cell_2 = personnel_table_2.rows[1].cells[1].text
                self.assertIn("Telephone: TBD", director_cell_2)
                self.assertNotIn("+90 555 444 33 22", director_cell_2)
                self.assertIn("ezgi.akin@nanolab.com", director_cell_2)
            finally:
                db.close()

            # 2) Madde 5: İş Yükü (/personnel) günlük ve haftalık görünümde iletişim bölümü/girişi olmamalı
            cdp.eval("window.history.pushState({}, '', '/personnel'); window.dispatchEvent(new PopStateEvent('popstate')); 'ok';")
            cdp.wait_for("document.body.innerText.includes('Ezgi Nur AKIN') && document.body.innerText.includes('Günlük İş Yükü')")

            daily_check = cdp.eval(
                """
                (() => {
                  const bodyText = document.body.innerText || '';
                  return {
                    hasPerson: bodyText.includes('Ezgi Nur AKIN'),
                    hasContactHeading: bodyText.includes('İletişim Bilgileri') || bodyText.includes('Kurumsal e-posta'),
                    hasEmailText: bodyText.includes('ezgi.akin@nanolab.com'),
                    telInputs: document.querySelectorAll('input[type="tel"], input#user-phone').length,
                    emailInputs: document.querySelectorAll('input[type="email"]').length
                  };
                })()
                """
            )
            self.assertTrue(daily_check["hasPerson"])
            self.assertFalse(daily_check["hasContactHeading"], "Günlük İş Yükü görünümünde iletişim bölümü olmamalı")
            self.assertFalse(daily_check["hasEmailText"], "Günlük İş Yükü kartlarında e-posta gösterilmemeli")
            self.assertEqual(daily_check["telInputs"], 0)
            self.assertEqual(daily_check["emailInputs"], 0)

            # Haftalık İş Yükü Matrisi görünümüne geç ve kontrol et
            cdp.eval(
                """
                (() => {
                  const btn = Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('Haftalık İş Yükü Matrisi'));
                  if (btn) btn.click();
                  return Boolean(btn);
                })()
                """
            )
            cdp.wait_for("Boolean(document.querySelector('table'))")
            weekly_check = cdp.eval(
                """
                (() => {
                  const bodyText = document.body.innerText || '';
                  return {
                    hasTable: Boolean(document.querySelector('table')),
                    hasContactHeading: bodyText.includes('İletişim Bilgileri') || bodyText.includes('Kurumsal e-posta'),
                    hasEmailText: bodyText.includes('ezgi.akin@nanolab.com'),
                    telInputs: document.querySelectorAll('input[type="tel"], input#user-phone').length,
                    emailInputs: document.querySelectorAll('input[type="email"]').length
                  };
                })()
                """
            )
            self.assertTrue(weekly_check["hasTable"])
            self.assertFalse(weekly_check["hasContactHeading"], "Haftalık İş Yükü görünümünde iletişim bölümü olmamalı")
            self.assertFalse(weekly_check["hasEmailText"], "Haftalık İş Yükü görünümünde e-posta gösterilmemeli")
            self.assertEqual(weekly_check["telInputs"], 0)
            self.assertEqual(weekly_check["emailInputs"], 0)
        finally:
            cdp.close()

    def test_03_chrome_pr12_session_activity_tracking_scenarios_preserved(self):
        """
        Madde 6 (Gerçek Headless Chrome):
        PR #12'deki oturum/aktivite senaryoları (yeniden açılış, son görülme, 179s/180s bağlantı kesintisi,
        çoklu sekme, sayfa yenileme, açık çıkış ve çoklu cihaz izolasyonu) birleşik adayda bozulmadan çalışıyor.
        """
        reset_login_rate_limiter()
        db = SessionLocal()
        try:
            db.query(UserActivityOpen).delete()
            db.query(UserActivitySession).delete()
            db.query(UserAccessLog).delete()
            db.commit()
        finally:
            db.close()

        targets = self._list_page_targets()
        tab1 = CDPPage(targets[0]["webSocketDebuggerUrl"])
        tab1_id = targets[0]["id"]
        try:
            self.assertTrue(tab1.wait_origin(self.base_url))
            tab1.eval("localStorage.clear(); sessionStorage.clear(); window.location.href = '/login'; 'ok';")
            tab1.wait_for("window.location.pathname === '/login' && document.querySelectorAll('input').length >= 2")

            # 1) Gerçek tarayıcıdan giriş -> 1 LOGIN + 1 APP_OPEN
            tab1.eval(
                f"""
                (() => {{
                  const inputs = document.querySelectorAll('input');
                  const setVal = (el, val) => {{
                    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    setter.call(el, val);
                    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    el.dispatchEvent(new Event('change', {{ bubbles: true }}));
                  }};
                  setVal(inputs[0], 'ezgi');
                  setVal(inputs[1], {json.dumps(DEFAULT_PASSWORD)});
                  const btn = document.querySelector('button[type="submit"]') || document.querySelector('button');
                  btn.click();
                  return true;
                }})()
                """
            )
            tab1.wait_for("Boolean(localStorage.getItem('nanolab_glp_jwt') && localStorage.getItem('nanolab_glp_activity_session'))")
            ezgi_token = tab1.eval("localStorage.getItem('nanolab_glp_jwt')")
            session_obj = json.loads(tab1.eval("localStorage.getItem('nanolab_glp_activity_session')"))
            browser_session_id = session_obj["id"]

            deadline = time.time() + 10
            while time.time() < deadline:
                with SessionLocal() as db:
                    if db.get(UserActivitySession, browser_session_id) is not None:
                        break
                time.sleep(0.1)

            with SessionLocal() as db:
                ezgi = db.query(User).filter_by(username="ezgi").one()
                logs = db.query(UserAccessLog).filter_by(user_id=ezgi.id).order_by(UserAccessLog.id).all()
                self.assertEqual([l.event_type for l in logs], ["LOGIN", "APP_OPEN"])
                self.assertEqual(db.query(UserActivityOpen).filter_by(session_id=browser_session_id).count(), 1)

            # 2) Sayfa yenileme (reload) -> yeni LOGIN üretmeden APP_OPEN (toplam 2 APP_OPEN)
            tab1.eval("window.location.reload()")
            tab1.wait_for("document.readyState === 'complete' && Boolean(localStorage.getItem('nanolab_glp_activity_session'))")
            deadline = time.time() + 10
            while time.time() < deadline:
                with SessionLocal() as db:
                    if db.query(UserActivityOpen).filter_by(session_id=browser_session_id).count() >= 2:
                        break
                time.sleep(0.1)

            session_after_reload = json.loads(tab1.eval("localStorage.getItem('nanolab_glp_activity_session')"))
            self.assertEqual(session_after_reload["id"], browser_session_id)

            # 3) Çoklu sekme açılışı ve tek sekme kapatma -> aynı session_id paylaşılır, LOGOUT üretilmez
            tab2_id, tab2 = self._new_tab(f"{self.base_url}/samples")
            try:
                tab2.wait_for("Boolean(localStorage.getItem('nanolab_glp_activity_session'))")
                tab2_session = json.loads(tab2.eval("localStorage.getItem('nanolab_glp_activity_session')"))
                self.assertEqual(tab2_session["id"], browser_session_id)

                deadline = time.time() + 10
                while time.time() < deadline:
                    with SessionLocal() as db:
                        if db.query(UserActivityOpen).filter_by(session_id=browser_session_id).count() >= 3:
                            break
                    time.sleep(0.1)

                # Sekme 1'i kapat, Sekme 2 açık kalsın
                tab1.close()
                self._close_tab(tab1_id)
                tab1 = None

                with SessionLocal() as db:
                    self.assertEqual(db.query(UserAccessLog).filter_by(event_type="LOGOUT").count(), 0)
                    s_row = db.get(UserActivitySession, browser_session_id)
                    self.assertIsNone(s_row.logged_out_at)

                # 4) 179sn (RECENT) vs 180sn (NO_SIGNAL) ve online/focus ile tekrar RECENT
                _, admin_login = self._api_request("POST", "/api/v1/auth/login", payload={"username": "admin", "password": DEFAULT_PASSWORD})
                admin_token = admin_login["access_token"]

                now_utc = activity_now()
                with SessionLocal() as db:
                    s_row = db.get(UserActivitySession, browser_session_id)
                    s_row.last_seen_at = now_utc - timedelta(seconds=179)
                    db.commit()

                code, pres_179 = self._api_request("GET", "/api/v1/access-logs/presence?user=ezgi", token=admin_token)
                self.assertEqual(code, 200)
                self.assertEqual(pres_179["items"][0]["connection_status"], "RECENT")

                with SessionLocal() as db:
                    s_row = db.get(UserActivitySession, browser_session_id)
                    stale_ts = now_utc - timedelta(seconds=181)
                    s_row.last_seen_at = stale_ts
                    db.commit()

                code, pres_181 = self._api_request("GET", "/api/v1/access-logs/presence?user=ezgi", token=admin_token)
                self.assertEqual(code, 200)
                self.assertEqual(pres_181["items"][0]["connection_status"], "NO_SIGNAL")
                self.assertIsNone(pres_181["items"][0]["last_logout_at"])

                tab2.eval("window.dispatchEvent(new Event('online')); window.dispatchEvent(new Event('focus')); true")
                deadline = time.time() + 10
                while time.time() < deadline:
                    with SessionLocal() as db:
                        s_row = db.get(UserActivitySession, browser_session_id)
                        if s_row.last_seen_at > stale_ts:
                            break
                    time.sleep(0.1)

                code, pres_recovered = self._api_request("GET", "/api/v1/access-logs/presence?user=ezgi", token=admin_token)
                self.assertEqual(pres_recovered["items"][0]["connection_status"], "RECENT")

                # 5) İkinci cihaz oturumu + Çoklu sekmede açık çıkış (LOGOUT)
                device2_session_id = str(uuid4())
                code, _ = self._api_request(
                    "POST",
                    "/api/v1/auth/activity/open",
                    token=ezgi_token,
                    payload={"session_id": device2_session_id, "opening_id": str(uuid4())},
                )
                self.assertEqual(code, 200)

                tab3_id, tab3 = self._new_tab(f"{self.base_url}/tasks")
                try:
                    tab3.wait_for("Boolean(localStorage.getItem('nanolab_glp_jwt'))")

                    tab2.eval(
                        """
                        (() => {
                          const btns = Array.from(document.querySelectorAll('button'));
                          const logoutBtn = btns.find(b => b.textContent && b.textContent.includes('Çıkış'));
                          if (!logoutBtn) throw new Error('Logout button not found');
                          logoutBtn.click();
                          return true;
                        })()
                        """
                    )
                    tab2.wait_for("localStorage.getItem('nanolab_glp_jwt') === null && window.location.pathname === '/login'")
                    tab3.wait_for("localStorage.getItem('nanolab_glp_jwt') === null && window.location.pathname === '/login'")

                    with SessionLocal() as db:
                        ezgi = db.query(User).filter_by(username="ezgi").one()
                        logouts = db.query(UserAccessLog).filter_by(user_id=ezgi.id, event_type="LOGOUT").all()
                        self.assertEqual(len(logouts), 1, "Açık çıkış yalnız 1 adet LOGOUT kaydı üretmeli")
                        s_row = db.get(UserActivitySession, browser_session_id)
                        self.assertIsNotNone(s_row.logged_out_at)

                    # 2. cihaz hala açık olduğu için genel durum RECENT kalmalı
                    code, pres_dev2 = self._api_request("GET", "/api/v1/access-logs/presence?user=ezgi", token=admin_token)
                    self.assertEqual(pres_dev2["items"][0]["connection_status"], "RECENT")

                    # 2. cihaz da çıkış yaptığında genel durum LOGGED_OUT olmalı
                    code_out2, _ = self._api_request(
                        "POST",
                        "/api/v1/auth/logout",
                        token=ezgi_token,
                        payload={"session_id": device2_session_id},
                    )
                    self.assertEqual(code_out2, 200)
                    code, pres_all_out = self._api_request("GET", "/api/v1/access-logs/presence?user=ezgi", token=admin_token)
                    self.assertEqual(pres_all_out["items"][0]["connection_status"], "LOGGED_OUT")
                finally:
                    tab3.close()
                    self._close_tab(tab3_id)
            finally:
                tab2.close()
        finally:
            if tab1 is not None:
                tab1.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
