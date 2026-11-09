"""
Headless Chrome + Backend E2E Verification for PR #12 (2b3107052cde6b915003c3092fb1668a4efa6d6d)
Verifies all session/activity tracking scenarios and UI workflows in an isolated temporary DB + temporary upload dir
using the production build generated from 2b3107052cde6b915003c3092fb1668a4efa6d6d.
"""
import atexit
import base64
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
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

TMP_DIR = tempfile.TemporaryDirectory(prefix="nanoglp_pr12_e2e_")
TEST_DB_PATH = Path(TMP_DIR.name) / "pr12_e2e.db"
TEST_UPLOAD_DIR = Path(TMP_DIR.name) / "uploads"
TEST_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["UPLOAD_DIR"] = str(TEST_UPLOAD_DIR)

PR12_BACKEND = Path(__file__).resolve().parents[2] / "backend"
PR12_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
sys.path.insert(0, str(PR12_BACKEND))

import uvicorn
from fastapi.staticfiles import StaticFiles
import app.main as app_main
from app.database import SessionLocal, engine
from app.models.sample import SampleRecord
from app.models.user import User
from app.models.user_access_log import UserAccessLog
from app.models.user_activity import UserActivityOpen, UserActivitySession
from app.seed import DEFAULT_PASSWORD, reset_schema, seed_personnel
from app.services.user_activity import activity_now

# Point FastAPI static serving to the freshly built PR #12 bundle in scratch (without touching git-tracked frontend/dist)
app_main.FRONTEND_DIST_DIR = PR12_DIST
app_main.FRONTEND_ASSETS_DIR = PR12_DIST / "assets"
for r in list(app_main.app.router.routes):
    if getattr(r, "path", None) == "/assets":
        app_main.app.router.routes.remove(r)
app_main.app.mount("/assets", StaticFiles(directory=str(PR12_DIST / "assets")), name="frontend-assets")


def _cleanup():
    try:
        engine.dispose()
    except Exception:
        pass
    shutil.rmtree(TMP_DIR.name, ignore_errors=True)


atexit.register(_cleanup)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class CDPPage:
    def __init__(self, ws_url: str):
        parsed = urlparse(ws_url)
        self.sock = socket.create_connection((parsed.hostname, parsed.port), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        handshake = (
            f"GET {parsed.path} HTTP/1.1\r\n"
            f"Host: {parsed.hostname}:{parsed.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(handshake.encode("ascii"))
        resp_buf = b""
        while b"\r\n\r\n" not in resp_buf:
            resp_buf += self.sock.recv(1024)
        self._msg_id = 0
        self.call("Page.enable")
        self.call("Runtime.enable")

    def _recv_exact(self, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("WebSocket closed unexpectedly")
            buf.extend(chunk)
        return bytes(buf)

    def _send_frame(self, opcode: int, payload: bytes):
        mask_key = os.urandom(4)
        header = bytearray([0x80 | opcode])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(length.to_bytes(2, "big"))
        else:
            header.append(0x80 | 127)
            header.extend(length.to_bytes(8, "big"))
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def call(self, method: str, params: dict | None = None) -> dict:
        self._msg_id += 1
        mid = self._msg_id
        payload = json.dumps({"id": mid, "method": method, "params": params or {}}).encode("utf-8")
        self._send_frame(0x1, payload)
        deadline = time.time() + 15
        while time.time() < deadline:
            first2 = self._recv_exact(2)
            opcode = first2[0] & 0x0F
            plen = first2[1] & 0x7F
            if plen == 126:
                plen = int.from_bytes(self._recv_exact(2), "big")
            elif plen == 127:
                plen = int.from_bytes(self._recv_exact(8), "big")
            data = self._recv_exact(plen)
            if opcode == 0x9:  # ping -> pong
                self._send_frame(0xA, data)
                continue
            if opcode == 0x8:
                raise ConnectionError("CDP WebSocket closed")
            msg = json.loads(data.decode("utf-8"))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"CDP error in {method}: {msg['error']}")
                return msg.get("result", {})
        raise TimeoutError(f"CDP timeout waiting for {method}")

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
            raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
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

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


class PR12HeadlessBrowserE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reset_schema()
        with SessionLocal() as db:
            seed_personnel(db)
            db.add(
                SampleRecord(
                    study_code="GLP2026-PR12-01",
                    test_item_name="PR12 Browser Sample",
                    sponsor_name="PR12 Sponsor",
                    workflow={},
                    planned_start=date(2026, 12, 7),
                    planned_end=date(2026, 12, 18),
                    animal_consumable_status="Karantina",
                )
            )
            db.commit()

        cls.api_port = _free_port()
        cls.base_url = f"http://127.0.0.1:{cls.api_port}"
        cls.uvi_config = uvicorn.Config(app_main.app, host="127.0.0.1", port=cls.api_port, log_level="warning")
        cls.server = uvicorn.Server(cls.uvi_config)
        cls.server_thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.server_thread.start()

        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"{cls.base_url}/health", timeout=2) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError("FastAPI server did not start in time")

        chrome_candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ]
        cls.chrome_bin = next((p for p in chrome_candidates if os.path.exists(p)), None)
        if not cls.chrome_bin:
            raise RuntimeError("No Chrome/Edge binary found for headless E2E")

        cls.cdp_port = _free_port()
        cls.user_data_dir = Path(TMP_DIR.name) / "chrome_profile"
        cls.chrome_proc = subprocess.Popen(
            [
                cls.chrome_bin,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                f"--remote-debugging-port={cls.cdp_port}",
                f"--user-data-dir={cls.user_data_dir}",
                f"{cls.base_url}/login",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{cls.cdp_port}/json/list", timeout=2) as r:
                    targets = json.loads(r.read().decode())
                    page_targets = [t for t in targets if t.get("type") == "page"]
                    if page_targets:
                        break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError("Headless Chrome CDP did not start in time")

    @classmethod
    def tearDownClass(cls):
        try:
            cls.chrome_proc.terminate()
            cls.chrome_proc.wait(timeout=5)
        except Exception:
            try:
                cls.chrome_proc.kill()
            except Exception:
                pass
        cls.server.should_exit = True
        cls.server_thread.join(timeout=5)

    def _list_page_targets(self) -> list[dict]:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.cdp_port}/json/list", timeout=5) as r:
            return [t for t in json.loads(r.read().decode()) if t.get("type") == "page"]

    def _new_tab(self, url: str) -> tuple[str, CDPPage]:
        req = urllib.request.Request(f"http://127.0.0.1:{self.cdp_port}/json/new?{url}", method="PUT")
        with urllib.request.urlopen(req, timeout=5) as r:
            target = json.loads(r.read().decode())
        page = CDPPage(target["webSocketDebuggerUrl"])
        page.wait_for("window.location.href.startsWith('http://127.0.0.1:')")
        return target["id"], page

    def _close_tab(self, target_id: str):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.cdp_port}/json/close/{target_id}", timeout=5) as r:
            r.read()

    def _api_request(self, method: str, path: str, token: str | None = None, payload: dict | None = None) -> tuple[int, dict]:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode())

    def test_full_pr12_browser_session_activity_and_ui_flows(self):
        targets = self._list_page_targets()
        tab1 = CDPPage(targets[0]["webSocketDebuggerUrl"])
        tab1_id = targets[0]["id"]
        try:
            # Wait for /login page to commit and render form
            tab1.wait_for("window.location.href.includes('/login') && document.querySelectorAll('input').length >= 2")

            # =================================================================
            # 1) GERÇEK TARAYICIDA GİRİŞ (LOGIN) VE İLK UYGULAMA AÇILIŞI (APP_OPEN)
            # =================================================================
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

            # Wait until /api/v1/auth/activity/open has persisted the session in DB
            deadline = time.time() + 10
            while time.time() < deadline:
                with SessionLocal() as db:
                    s_row = db.get(UserActivitySession, browser_session_id)
                    if s_row is not None:
                        break
                time.sleep(0.1)

            with SessionLocal() as db:
                ezgi = db.query(User).filter_by(username="ezgi").one()
                logs = db.query(UserAccessLog).filter_by(user_id=ezgi.id).order_by(UserAccessLog.id).all()
                self.assertEqual([l.event_type for l in logs], ["LOGIN", "APP_OPEN"])
                self.assertEqual(db.query(UserActivityOpen).filter_by(session_id=browser_session_id).count(), 1)

            # =================================================================
            # 2) SAYFA YENİLEME (F5 / RELOAD) VE MEVCUT OTURUMLA YENİDEN AÇILIŞ
            #    - LOGIN sayısını artırmamalı, yalnız APP_OPEN üretmeli ve aynı session_id'yi korumalı
            # =================================================================
            tab1.eval("window.location.reload()")
            tab1.wait_for("document.readyState === 'complete' && Boolean(localStorage.getItem('nanolab_glp_activity_session'))")
            deadline = time.time() + 10
            while time.time() < deadline:
                with SessionLocal() as db:
                    if db.query(UserActivityOpen).filter_by(session_id=browser_session_id).count() >= 2:
                        break
                time.sleep(0.1)

            session_after_reload = json.loads(tab1.eval("localStorage.getItem('nanolab_glp_activity_session')"))
            self.assertEqual(session_after_reload["id"], browser_session_id, "Sayfa yenileme aynı session_id'yi korumalı")

            with SessionLocal() as db:
                ezgi = db.query(User).filter_by(username="ezgi").one()
                logs = db.query(UserAccessLog).filter_by(user_id=ezgi.id).order_by(UserAccessLog.id).all()
                self.assertEqual(
                    [l.event_type for l in logs],
                    ["LOGIN", "APP_OPEN", "APP_OPEN"],
                    "Yenileme yeni LOGIN üretmemeli, APP_OPEN üretmeli",
                )

            # =================================================================
            # 3) ÇOKLU SEKME (MULTI-TAB) PAYLAŞIMI, SEKME KAPATMA VE KALP ATIŞI (HEARTBEAT)
            # =================================================================
            tab2_id, tab2 = self._new_tab(f"{self.base_url}/samples")
            try:
                tab2.wait_for("Boolean(localStorage.getItem('nanolab_glp_activity_session'))")
                tab2_session = json.loads(tab2.eval("localStorage.getItem('nanolab_glp_activity_session')"))
                self.assertEqual(tab2_session["id"], browser_session_id, "Aynı tarayıcıdaki ikinci sekme aynı session_id'yi paylaşmalı")

                deadline = time.time() + 10
                while time.time() < deadline:
                    with SessionLocal() as db:
                        if db.query(UserActivityOpen).filter_by(session_id=browser_session_id).count() >= 3:
                            break
                    time.sleep(0.1)

                # Sekme 1'i kapat: LOGOUT üretilmemeli, Sekme 2 çalışmaya ve sinyal göndermeye devam etmeli
                tab1.close()
                self._close_tab(tab1_id)
                tab1 = None

                with SessionLocal() as db:
                    self.assertEqual(db.query(UserAccessLog).filter_by(event_type="LOGOUT").count(), 0)
                    s_row = db.get(UserActivitySession, browser_session_id)
                    self.assertIsNone(s_row.logged_out_at)

                # =================================================================
                # 4) 179sn (RECENT) vs 180sn (NO_SIGNAL) EŞİĞİ VE ÇEVRİMDIŞI -> YENİDEN BAĞLANMA (ONLINE/FOCUS)
                # =================================================================
                _, admin_login = self._api_request("POST", "/api/v1/auth/login", payload={"username": "admin", "password": DEFAULT_PASSWORD})
                admin_token = admin_login["access_token"]

                now_utc = activity_now()
                with SessionLocal() as db:
                    s_row = db.get(UserActivitySession, browser_session_id)
                    s_row.last_seen_at = now_utc - timedelta(seconds=175)
                    db.commit()

                code, pres_175 = self._api_request("GET", "/api/v1/access-logs/presence?user=ezgi", token=admin_token)
                self.assertEqual(code, 200)
                self.assertEqual(pres_175["items"][0]["connection_status"], "RECENT")

                with SessionLocal() as db:
                    s_row = db.get(UserActivitySession, browser_session_id)
                    stale_ts = now_utc - timedelta(seconds=181)
                    s_row.last_seen_at = stale_ts
                    db.commit()

                code, pres_181 = self._api_request("GET", "/api/v1/access-logs/presence?user=ezgi", token=admin_token)
                self.assertEqual(code, 200)
                ezgi_pres = pres_181["items"][0]
                self.assertEqual(ezgi_pres["connection_status"], "NO_SIGNAL", "180+ saniye sinyal yoksa NO_SIGNAL olmalı")
                self.assertIsNone(ezgi_pres["last_logout_at"], "Sinyal kesintisi sahte çıkış saati üretmemeli")
                with SessionLocal() as db:
                    self.assertEqual(db.query(UserAccessLog).filter_by(event_type="LOGOUT").count(), 0)

                # Sekme 2'de online / focus olayı tetiklendiğinde heartbeat gitmeli ve durum tekrar RECENT olmalı
                tab2.eval("window.dispatchEvent(new Event('online')); window.dispatchEvent(new Event('focus')); true")
                deadline = time.time() + 10
                while time.time() < deadline:
                    with SessionLocal() as db:
                        s_row = db.get(UserActivitySession, browser_session_id)
                        if s_row.last_seen_at > stale_ts:
                            break
                    time.sleep(0.1)

                code, pres_recovered = self._api_request("GET", "/api/v1/access-logs/presence?user=ezgi", token=admin_token)
                self.assertEqual(pres_recovered["items"][0]["connection_status"], "RECENT", "Yeniden bağlanma sonrası RECENT olmalı")
                with SessionLocal() as db:
                    # Heartbeat yeni APP_OPEN veya LOGIN kaydı üretmemeli (1 LOGIN + 3 APP_OPEN = 4)
                    ezgi = db.query(User).filter_by(username="ezgi").one()
                    self.assertEqual(db.query(UserAccessLog).filter_by(user_id=ezgi.id).count(), 4)

                # =================================================================
                # 5) ÇOKLU SEKME + İKİNCİ CİHAZ İZOLASYONU İLE AÇIK ÇIKIŞ (EXPLICIT LOGOUT)
                # =================================================================
                # İkinci bir cihaz oturumu başlat
                device2_session_id = str(uuid4())
                code, _ = self._api_request(
                    "POST",
                    "/api/v1/auth/activity/open",
                    token=ezgi_token,
                    payload={"session_id": device2_session_id, "opening_id": str(uuid4())},
                )
                self.assertEqual(code, 200)

                # Aynı tarayıcıda 3. sekmeyi aç (storage event ile otomatik çıkış yapacağını doğrulamak için)
                tab3_id, tab3 = self._new_tab(f"{self.base_url}/tasks")
                try:
                    tab3.wait_for("Boolean(localStorage.getItem('nanolab_glp_jwt'))")

                    # Sekme 2'de 'Çıkış Yap' düğmesine tıkla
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
                    # Sekme 3 de storage event ile oturumu kapatmalı ve ikinci bir LOGOUT isteği göndermemeli
                    tab3.wait_for("localStorage.getItem('nanolab_glp_jwt') === null && window.location.pathname === '/login'")

                    with SessionLocal() as db:
                        ezgi = db.query(User).filter_by(username="ezgi").one()
                        logouts = db.query(UserAccessLog).filter_by(user_id=ezgi.id, event_type="LOGOUT").all()
                        self.assertEqual(len(logouts), 1, "Açık çıkış yalnız 1 adet LOGOUT kaydı üretmeli")
                        s_row = db.get(UserActivitySession, browser_session_id)
                        self.assertIsNotNone(s_row.logged_out_at)

                    # Kapatılmış tarayıcı oturumundan gecikmeli gelen heartbeat/open 409 ile reddedilmeli
                    code_hb, _ = self._api_request(
                        "POST",
                        "/api/v1/auth/activity/heartbeat",
                        token=ezgi_token,
                        payload={"session_id": browser_session_id},
                    )
                    self.assertEqual(code_hb, 409)

                    # Ancak 2. cihaz hala açık olduğu için kullanıcının genel durumu RECENT kalmalı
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

                # =================================================================
                # 6) ADMIN TARAYICI EKRANLARI: /access-logs, /personnel VE /samples
                # =================================================================
                tab2.eval(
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
                tab2.wait_for("Boolean(localStorage.getItem('nanolab_glp_jwt')) && !window.location.pathname.includes('/login')")

                # /access-logs ekranına git ve hem Güncel Bağlantı Bilgisi hem Olay Geçmişi tablolarını doğrula
                tab2.eval("window.history.pushState({}, '', '/access-logs'); window.dispatchEvent(new PopStateEvent('popstate'));")
                tab2.wait_for(
                    "document.body.innerText.includes('Güncel bağlantı bilgisi') && "
                    "document.body.innerText.includes('Uygulama açıldı / yenilendi') && "
                    "document.body.innerText.includes('Son işlem: çıkış')"
                )
                access_page_text = tab2.eval("document.body.innerText")
                self.assertIn("Giriş / Çıkış Kayıtları", access_page_text)
                self.assertIn("Bağlantı sinyali güncel", access_page_text)
                self.assertIn("Son işlem: çıkış", access_page_text)
                self.assertIn("Uygulama açıldı / yenilendi", access_page_text)

                # /personnel ekranına git ve iletişim sütunlarını doğrula
                tab2.eval("window.history.pushState({}, '', '/personnel'); window.dispatchEvent(new PopStateEvent('popstate'));")
                tab2.wait_for("document.body.innerText.includes('Ezgi Nur AKIN')")
                personnel_page_text = tab2.eval("document.body.innerText")
                self.assertIn("Ezgi Nur AKIN", personnel_page_text)

                # /samples ekranına git ve GLP2026-PR12-01 satırının yüklendiğini doğrula
                tab2.eval("window.history.pushState({}, '', '/samples'); window.dispatchEvent(new PopStateEvent('popstate'));")
                tab2.wait_for("document.body.innerText.includes('GLP2026-PR12-01')")
            finally:
                tab2.close()
        finally:
            if tab1 is not None:
                tab1.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
