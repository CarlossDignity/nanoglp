import os, sys, tempfile, socket, subprocess, threading, time, json, base64, urllib.request
from urllib.parse import urlparse
from datetime import date

_TMP = tempfile.mkdtemp(prefix='nanoglp_diag_')
os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.join(_TMP, 'diag.db')
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'backend'))

from fastapi.testclient import TestClient
from app.database import SessionLocal, engine
from app.main import app
from app.models.study import Study, StudyStatus
from app.models.study_step import StudyStep
from app.seed import DEFAULT_PASSWORD, reset_schema, seed_personnel
from app.services.scheduling_engine import schedule_new_study
import uvicorn

reset_schema()
db = SessionLocal()
people = {u.username: u for u in seed_personnel(db)}
client = TestClient(app, raise_server_exceptions=False)
sd = people['ezgi']
h_tech = {'Authorization': 'Bearer ' + client.post('/api/v1/auth/login', json={'username':'invivo_1','password':DEFAULT_PASSWORD}).json()['access_token']}
s_rev = Study(study_code='FIX20-BROWSER-REV', title='Browser E2E', test_item_name='Gel', study_director_id=sd.id, status=StudyStatus.DRAFT, animal_species_strain='Tavsan', animal_count=3, extraction_polar=True, extraction_non_polar=False)
db.add(s_rev); db.commit()
schedule_new_study(db, s_rev.id, date(2027, 2, 1))
s_rev.status = StudyStatus.IN_PROGRESS; db.commit()
steps = db.query(StudyStep).filter(StudyStep.study_id == s_rev.id).order_by(StudyStep.step_order.asc()).all()
day7 = next(s for s in steps if s.study_day == 7)
client.patch(f'/api/v1/planning/steps/{day7.id}/status', headers=h_tech, json={'status':'COMPLETED','actual_start':'2027-02-08T12:00:00','actual_reference_time':'2027-02-08T13:00:00','actual_end':'2027-02-08T14:00:00'})
sd_token = client.post('/api/v1/auth/login', json={'username':'ezgi','password':DEFAULT_PASSWORD}).json()['access_token']
sd_user_info = client.get('/api/v1/auth/me', headers={'Authorization':f'Bearer {sd_token}'}).json()

with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]

server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error'))
t = threading.Thread(target=server.run, daemon=True)
t.start()
for _ in range(50):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=0.2):
            break
    except OSError:
        time.sleep(0.1)

with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s2:
    s2.bind(('127.0.0.1', 0))
    cdp_port = s2.getsockname()[1]

chrome_bin = r'C:\Program Files\Google\Chrome\Application\chrome.exe'
proc = subprocess.Popen(
    [
        chrome_bin,
        '--headless=new',
        '--disable-gpu',
        '--no-first-run',
        '--no-default-browser-check',
        f'--user-data-dir={_TMP}/cp',
        f'--remote-debugging-port={cdp_port}',
        f'http://127.0.0.1:{port}/login',
    ],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)

ws_url = None
for _ in range(50):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{cdp_port}/json/list', timeout=0.5) as resp:
            tabs = json.loads(resp.read().decode('utf-8'))
            print("TABS:", tabs)
            pt = next((x for x in tabs if x.get('type') == 'page'), None)
            if pt and pt.get('webSocketDebuggerUrl'):
                ws_url = pt['webSocketDebuggerUrl']
                break
    except Exception:
        time.sleep(0.1)

p = urlparse(ws_url)
sock = socket.create_connection((p.hostname, p.port), timeout=10)
key = base64.b64encode(os.urandom(16)).decode('ascii')
sock.sendall(
    f'GET {p.path} HTTP/1.1\r\nHost: {p.hostname}:{p.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n'.encode('ascii')
)
buf = b''
while b'\r\n\r\n' not in buf:
    buf += sock.recv(1024)

mid = 0
def ev(expr):
    global mid
    mid += 1
    pb = json.dumps({'id': mid, 'method': 'Runtime.evaluate', 'params': {'expression': expr, 'awaitPromise': True, 'returnByValue': True}}).encode('utf-8')
    mk = os.urandom(4)
    h = bytearray([0x81])
    l = len(pb)
    if l < 126:
        h.append(0x80 | l)
    elif l < 65536:
        h.append(0x80 | 126)
        h.extend(l.to_bytes(2, 'big'))
    else:
        h.append(0x80 | 127)
        h.extend(l.to_bytes(8, 'big'))
    h.extend(mk)
    sock.sendall(bytes(h) + bytes(b ^ mk[i % 4] for i, b in enumerate(pb)))
    while True:
        f2 = sock.recv(2)
        pl = f2[1] & 0x7F
        if pl == 126:
            pl = int.from_bytes(sock.recv(2), 'big')
        elif pl == 127:
            pl = int.from_bytes(sock.recv(8), 'big')
        d = bytearray()
        while len(d) < pl:
            d.extend(sock.recv(pl - len(d)))
        m = json.loads(d.decode('utf-8'))
        if m.get('id') == mid:
            return m

for _ in range(30):
    u = ev('window.location.href').get('result', {}).get('result', {}).get('value', '')
    if u.startswith('http://127.0.0.1'):
        break
    time.sleep(0.1)
print('READY URL:', ev('window.location.href'))
r1 = ev(f"localStorage.setItem('nanolab_glp_jwt', {json.dumps(sd_token)}); localStorage.setItem('nanolab_glp_user', {json.dumps(json.dumps(sd_user_info))}); window.location.href = 'http://127.0.0.1:{port}/planning?study_id={s_rev.id}'; true;")
print('R1:', r1)
for _ in range(60):
    has_sec = ev('Boolean(document.querySelector(\'[data-testid=\"bio-revision-section\"]\'))').get('result', {}).get('result', {}).get('value')
    if has_sec:
        print('BIO REVISION SECTION LOADED: True')
        break
    time.sleep(0.2)
sock.close()
proc.terminate()
server.should_exit = True
engine.dispose()
