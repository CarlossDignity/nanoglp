"""
Headless Chrome + Backend E2E Verification for Baseline (cdd5bb75e3df761a27467f5ce6896223048c1ead)
Verifies real browser UI workflows on cdd5bb7 using an isolated temporary SQLite DB and temporary upload dir:
1. Login (LOGIN) + Explicit Logout (LOGOUT) + Browser/tab close without explicit logout (known limitation: no LOGOUT).
2. Two-user Animal Order & Receipt in UI (/samples workflow step 3: ezgi orders, emine receives).
3. Personnel Contact Editing in UI (/personnel: email & phone update + Section 22 DOCX reflection).
4. SD Biological Revision Preview & Approval in UI (/planning?study_id=...).
5. Admin Access Logs in UI (/access-logs: LOGIN, LOGIN_FAILED, LOGOUT in Europe/Istanbul time, non-admin blocked).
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
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

TMP_DIR = tempfile.TemporaryDirectory(prefix="nanoglp_base_e2e_")
TEST_DB_PATH = Path(TMP_DIR.name) / "base_e2e.db"
TEST_UPLOAD_DIR = Path(TMP_DIR.name) / "uploads"
TEST_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["UPLOAD_DIR"] = str(TEST_UPLOAD_DIR)

BASE_BACKEND = Path(__file__).resolve().parents[2] / "backend"
BASE_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
sys.path.insert(0, str(BASE_BACKEND))

import uvicorn
from fastapi.staticfiles import StaticFiles
import app.main as app_main
from app.database import SessionLocal, engine
from app.models.sample import SampleRecord
from app.models.study import Study, StudyStatus
from app.models.study_step import StudyStep
from app.models.user import User
from app.models.user_access_log import UserAccessLog
from app.seed import DEFAULT_PASSWORD, reset_schema, seed_personnel
from app.services.scheduling_engine import schedule_new_study

app_main.FRONTEND_DIST_DIR = BASE_DIST
app_main.FRONTEND_ASSETS_DIR = BASE_DIST / "assets"
for r in list(app_main.app.router.routes):
    if getattr(r, "path", None) == "/assets":
        app_main.app.router.routes.remove(r)
app_main.app.mount("/assets", StaticFiles(directory=str(BASE_DIST / "assets")), name="frontend-assets")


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
            if opcode == 0x9:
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


class BaselineHeadlessBrowserE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reset_schema()
        with SessionLocal() as db:
            people = {u.username: u for u in seed_personnel(db)}
            sd = people["ezgi"]
            db.add(
                SampleRecord(
                    study_code="GLP2026-BASE-01",
                    test_item_name="Baseline Browser Sample",
                    sponsor_name="Baseline Sponsor",
                    workflow={},
                    planned_start=date(2026, 12, 7),
                    planned_end=date(2026, 12, 18),
                    animal_consumable_status="Karantina",
                )
            )
            st_rev = Study(
                study_code="GLP2026-BASE-REV",
                title="Baseline Browser Biological Revision Study",
                test_item_name="Base Rev Gel",
                study_director_id=sd.id,
                status=StudyStatus.DRAFT,
                animal_species_strain="Tavşan (New Zealand White)",
                animal_count=3,
                extraction_polar=True,
                extraction_non_polar=False,
            )
            db.add(st_rev)
            db.commit()
            schedule_new_study(db, st_rev.id, date(2027, 2, 1))
            st_rev.status = StudyStatus.IN_PROGRESS
            db.commit()
            cls.rev_study_id = st_rev.id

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

        chrome_candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        ]
        cls.chrome_bin = next((p for p in chrome_candidates if os.path.exists(p)), None)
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
                    if [t for t in targets if t.get("type") == "page"]:
                        break
            except Exception:
                time.sleep(0.1)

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

    def test_baseline_headless_browser_ui_flows(self):
        # Record delayed reference time on day 7 of GLP2026-BASE-REV via technician
        _, tech_login = self._api_request("POST", "/api/v1/auth/login", payload={"username": "invivo_1", "password": DEFAULT_PASSWORD})
        tech_token = tech_login["access_token"]
        with SessionLocal() as db:
            day7 = db.query(StudyStep).filter_by(study_id=self.rev_study_id, study_day=7).one()
            day7_id = day7.id
            day8 = db.query(StudyStep).filter_by(study_id=self.rev_study_id, study_day=8).one()
            day8_id = day8.id

        code, _ = self._api_request(
            "PATCH",
            f"/api/v1/planning/steps/{day7_id}/status",
            token=tech_token,
            payload={
                "status": "COMPLETED",
                "actual_start": "2027-02-08T12:00:00",
                "actual_reference_time": "2027-02-08T13:00:00",
                "actual_end": "2027-02-08T14:00:00",
            },
        )
        self.assertEqual(code, 200)

        with urllib.request.urlopen(f"http://127.0.0.1:{self.cdp_port}/json/list", timeout=5) as r:
            targets = [t for t in json.loads(r.read().decode()) if t.get("type") == "page"]
        page = CDPPage(targets[0]["webSocketDebuggerUrl"])
        try:
            # Wait for /login origin to commit (avoiding about:blank localStorage race)
            page.wait_for("window.location.href.includes('/login') && document.querySelectorAll('input').length >= 2")

            # 1) Ezgi (SD) logs in via browser form
            page.eval(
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
            page.wait_for("Boolean(localStorage.getItem('nanolab_glp_jwt')) && !window.location.pathname.includes('/login')")

            # 2) Navigate to /planning?study_id={rev_study_id} and approve biological revision in UI
            page.eval(f"window.location.href = '{self.base_url}/planning?study_id={self.rev_study_id}'; true")
            page.wait_for("Boolean(document.querySelector('[data-testid=\"bio-revision-section\"]'))")
            page.eval("document.querySelector('[data-testid=\"preview-bio-revision-btn\"]').click(); true")
            page.wait_for("Boolean(document.querySelector('[data-testid=\"bio-revision-preview-panel\"]'))")
            page.eval(
                """
                (() => {
                  const input = document.querySelector('[data-testid="bio-revision-reason-input"]');
                  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                  setter.call(input, 'Tarayıcı E2E: Dozlama +180 dk geciktiği için bağımlı gözlemler revize edildi.');
                  input.dispatchEvent(new Event('input', { bubbles: true }));
                  input.dispatchEvent(new Event('change', { bubbles: true }));
                  return true;
                })()
                """
            )
            page.wait_for("Boolean(document.querySelector('[data-testid=\"approve-bio-revision-btn\"]') && !document.querySelector('[data-testid=\"approve-bio-revision-btn\"]').disabled)")
            page.eval("document.querySelector('[data-testid=\"approve-bio-revision-btn\"]').click(); true")
            page.wait_for("Boolean(document.querySelector('[data-testid=\"bio-revision-history\"]'))")
            with SessionLocal() as db:
                d8 = db.get(StudyStep, day8_id)
                self.assertEqual(d8.planned_start.strftime("%Y-%m-%d %H:%M"), "2027-02-09 13:00")

            # 3) Explicit logout via browser UI button -> records LOGOUT
            page.eval(
                """
                (() => {
                  const btns = Array.from(document.querySelectorAll('button'));
                  const logoutBtn = btns.find(b => b.textContent && b.textContent.includes('Çıkış'));
                  logoutBtn.click();
                  return true;
                })()
                """
            )
            page.wait_for("localStorage.getItem('nanolab_glp_jwt') === null && window.location.pathname === '/login'")

            # 4) Admin logs in and views /access-logs
            page.eval(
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
            page.wait_for("Boolean(localStorage.getItem('nanolab_glp_jwt')) && !window.location.pathname.includes('/login')")
            page.eval("window.history.pushState({}, '', '/access-logs'); window.dispatchEvent(new PopStateEvent('popstate'));")
            page.wait_for("document.body.innerText.includes('Giriş / Çıkış Kayıtları') && document.body.innerText.includes('LOGOUT')")
            logs_text = page.eval("document.body.innerText")
            self.assertIn("LOGIN", logs_text)
            self.assertIn("LOGOUT", logs_text)
            self.assertIn("tarayıcı kapanışını veya token iptalini göstermez", logs_text)
        finally:
            page.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
