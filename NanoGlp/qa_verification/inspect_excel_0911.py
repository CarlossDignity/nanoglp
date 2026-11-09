import hashlib
import os
import sys
import tempfile
import traceback
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

OLD_PATH = Path(r"C:\Users\Lenovo\Desktop\NanoGlp_QA_Combined_Worktree\NanoGlp\Study Status last version (2).xlsx")
NEW_PATH = Path(r"C:\Users\Lenovo\Desktop\NanoGlp\Study Status last version09.11.xlsx")

BACKEND_DIR = Path(r"C:\Users\Lenovo\Desktop\NanoGlp_QA_Combined_Worktree\NanoGlp\backend")
sys.path.insert(0, str(BACKEND_DIR))
sys.stdout.reconfigure(encoding="utf-8")

TMP_DIR = tempfile.mkdtemp(prefix="nanoglp_inspect_0911_")
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(TMP_DIR, 'test.db')}"

from app.services.sample_service import norm_key, _clean_code, import_study_status_workbook  # noqa: E402
from app.database import SessionLocal, engine  # noqa: E402
from app.seed import reset_schema, seed_personnel  # noqa: E402

print("=== 1. DOSYA BİLGİLERİ VE SHA-256 ===")
for label, p in [("ESKİ (Repo)", OLD_PATH), ("GÜNCEL (09.11)", NEW_PATH)]:
    data = p.read_bytes()
    print(f"{label}: {p} | Boyut: {len(data)} byte | SHA256: {hashlib.sha256(data).hexdigest()}")

wb_old_f = load_workbook(OLD_PATH, data_only=False)
wb_old_v = load_workbook(OLD_PATH, data_only=True)
wb_new_f = load_workbook(NEW_PATH, data_only=False)
wb_new_v = load_workbook(NEW_PATH, data_only=True)

print("\n=== 2. SEKME LİSTESİ VE BOYUTLAR ===")
print("Eski sekmeler:", [(s, wb_old_f[s].max_row, wb_old_f[s].max_column) for s in wb_old_f.sheetnames])
print("Yeni sekmeler:", [(s, wb_new_f[s].max_row, wb_new_f[s].max_column) for s in wb_new_f.sheetnames])

print("\n=== 3. BAŞLIK / SÜTUN DEĞİŞİKLİKLERİ (TÜM SEKMELER, TÜM BAŞLIK SATIRLARI 1..8) ===")
for sname in wb_old_f.sheetnames:
    s_old = wb_old_f[sname]
    s_new = wb_new_f[sname]
    print(f"\n--- Sekme: {sname!r} ---")
    max_c = max(s_old.max_column, s_new.max_column)
    for r in range(1, 8):
        for c in range(1, max_c + 1):
            vo = s_old.cell(r, c).value
            vn = s_new.cell(r, c).value
            if vo != vn:
                print(f"  [BAŞLIK/ÜST SATIR FARKI] Satır {r}, Col {c} ({get_column_letter(c)}{r}): ESKİ={vo!r} -> YENİ={vn!r}")

    # Ayrıca ana başlık satırındaki tüm dolu sütunları listele
    hrow = 7 if "glp medikal" in norm_key(sname) else (6 if "non glp" in norm_key(sname) else (4 if "is akisi" in norm_key(sname) else 3))
    print(f"  Ana Başlık Satırı ({hrow}) Dolu Sütunlar:")
    for c in range(1, max_c + 1):
        vo = s_old.cell(hrow, c).value
        vn = s_new.cell(hrow, c).value
        if vo is not None or vn is not None:
            col_let = get_column_letter(c)
            mark = " [FARKLI!]" if vo != vn else ""
            print(f"    Col {c:2d} ({col_let:>2s}): ESKİ={vo!r} | YENİ={vn!r}{mark}")

ws_glp_old_f = wb_old_f["GLP Medikal "]
ws_glp_old_v = wb_old_v["GLP Medikal "]
ws_glp_new_f = wb_new_f["GLP Medikal "]
ws_glp_new_v = wb_new_v["GLP Medikal "]

print("\n=== 4. GLP MEDİKAL SIRA NO 27 İNCELEMESİ (HER İKİ DOSYA) ===")
for label, wsf, wsv, path in [
    ("ESKİ (Study Status last version (2).xlsx)", ws_glp_old_f, ws_glp_old_v, OLD_PATH),
    ("YENİ (Study Status last version09.11.xlsx)", ws_glp_new_f, ws_glp_new_v, NEW_PATH),
]:
    print(f"\n>>> {label}:")
    for r in range(8, wsf.max_row + 1):
        sira_f = wsf.cell(r, 1).value
        sira_v = wsv.cell(r, 1).value
        if str(sira_v).strip() == "27" or str(sira_f).strip() == "27" or r == 34:
            print(f"  Satır (Row): {r} | Sıra No (A{r}): formula_mode={sira_f!r}, data_only={sira_v!r}")
            for c in range(1, 30):
                addr = f"{get_column_letter(c)}{r}"
                cf = wsf.cell(r, c)
                cv = wsv.cell(r, c)
                if cf.value is not None or cv.value is not None or c in (1, 2, 3, 4, 5, 6, 8, 13, 18, 25):
                    print(
                        f"    Col {c:2d} ({addr:>4s}) [{wsf.cell(7, c).value!r}]: "
                        f"data_only=False -> {cf.value!r} (data_type={cf.data_type!r}) | "
                        f"data_only=True -> {cv.value!r} (data_type={cv.data_type!r})"
                    )
            with zipfile.ZipFile(path, "r") as zf:
                xml_bytes = zf.read("xl/worksheets/sheet1.xml")
                root = ET.fromstring(xml_bytes)
                ns = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                for cell_el in root.findall(f".//main:row[@r='{r}']/main:c", ns):
                    ref = cell_el.attrib.get("r")
                    if ref in (f"A{r}", f"B{r}", f"C{r}", f"H{r}", f"M{r}"):
                        print(f"    RAW XML for {ref}: {ET.tostring(cell_el, encoding='unicode')}")

print("\n=== 5. TÜM FORMÜLLÜ HÜCRELER, BOŞ VEYA '-' KODLAR VE YİNELENEN KODLAR ===")
for label, wbf, wbv in [
    ("ESKİ (Study Status last version (2).xlsx)", wb_old_f, wb_old_v),
    ("YENİ (Study Status last version09.11.xlsx)", wb_new_f, wb_new_v),
]:
    print(f"\n========================================\n{label}\n========================================")
    for sname in wbf.sheetnames:
        wsf = wbf[sname]
        wsv = wbv[sname]
        formulas = []
        for r in range(1, wsf.max_row + 1):
            for c in range(1, wsf.max_column + 1):
                vf = wsf.cell(r, c).value
                vv = wsv.cell(r, c).value
                if isinstance(vf, str) and vf.startswith("="):
                    formulas.append((f"{get_column_letter(c)}{r}", r, c, vf, vv))
        print(f"  Sekme '{sname}': Toplam formüllü hücre = {len(formulas)}")
        for addr, r, c, vf, vv in formulas:
            print(f"    Formül {addr} (Row {r}, Col {c}): formula={vf!r} | cached(data_only=True)={vv!r}")

    wsf = wbf["GLP Medikal "]
    wsv = wbv["GLP Medikal "]
    code_col = None
    for c in range(1, wsf.max_column + 1):
        if "calisma kodu" in norm_key(wsf.cell(7, c).value):
            code_col = c
            break
    print(f"  GLP Medikal Çalışma Kodu Sütunu: Col {code_col} ({get_column_letter(code_col)})")
    seen_clean_v = {}
    seen_clean_f = {}
    blank_or_dash = []
    for r in range(8, wsf.max_row + 1):
        sira_v = wsv.cell(r, 1).value
        sira_f = wsf.cell(r, 1).value
        code_f = wsf.cell(r, code_col).value
        code_v = wsv.cell(r, code_col).value
        row_has_any = any(wsv.cell(r, c).value not in (None, "") or wsf.cell(r, c).value not in (None, "") for c in range(1, 30))
        if not row_has_any:
            continue
        sira_no = int(float(str(sira_v).strip())) if sira_v is not None and str(sira_v).strip() != "" else (r - 7)
        cleaned_v = _clean_code(code_v, sira_no)
        cleaned_f = _clean_code(code_f, sira_no)
        if (
            code_v is None
            or str(code_v).strip() in ("", "-")
            or code_f is None
            or str(code_f).strip() in ("", "-")
            or norm_key(code_v) == "yurt disi"
            or norm_key(code_f) == "yurt disi"
        ):
            blank_or_dash.append((r, sira_v, f"{get_column_letter(code_col)}{r}", code_f, code_v, cleaned_v))
        seen_clean_v.setdefault(cleaned_v, []).append((r, sira_v, f"{get_column_letter(code_col)}{r}", code_f, code_v))
        seen_clean_f.setdefault(cleaned_f, []).append((r, sira_v, f"{get_column_letter(code_col)}{r}", code_f, code_v))

    print("  GLP Medikal Boş / '-' / 'yurt dışı' / Cached-None Kodlar:")
    for item in blank_or_dash:
        print(f"    Row {item[0]} (Sıra {item[1]}, Hücre {item[2]}): data_only=False -> {item[3]!r} | data_only=True -> {item[4]!r} | _clean_code(data_only=True) -> {item[5]!r}")

    print("  GLP Medikal Yinelenen Kodlar (data_only=True üzerinden _clean_code):")
    for k, occ in seen_clean_v.items():
        if len(occ) > 1:
            print(f"    Kod {k!r}: {occ}")

    print("  GLP Medikal Yinelenen Kodlar (data_only=False üzerinden _clean_code):")
    for k, occ in seen_clean_f.items():
        if len(occ) > 1:
            print(f"    Kod {k!r}: {occ}")

    # Non-GLP sekmesi çalışma kodları analizi
    ws_ng_f = wb_old_f["Fiziksel Kimyasal non-GLP"] if "ESKİ" in label else wb_new_f["Fiziksel Kimyasal non-GLP"]
    ws_ng_v = wb_old_v["Fiziksel Kimyasal non-GLP"] if "ESKİ" in label else wb_new_v["Fiziksel Kimyasal non-GLP"]
    ng_code_col = None
    for c in range(1, ws_ng_f.max_column + 1):
        if "calisma kodu" in norm_key(ws_ng_f.cell(6, c).value):
            ng_code_col = c
            break
    print(f"  Non-GLP Çalışma Kodu Sütunu: Col {ng_code_col} ({get_column_letter(ng_code_col)})")
    ng_seen = {}
    for r in range(7, ws_ng_f.max_row + 1):
        row_any = any(ws_ng_v.cell(r, c).value not in (None, "") or ws_ng_f.cell(r, c).value not in (None, "") for c in range(1, ws_ng_f.max_column + 1))
        if not row_any:
            continue
        sira_v = ws_ng_v.cell(r, 1).value
        cf = ws_ng_f.cell(r, ng_code_col).value
        cv = ws_ng_v.cell(r, ng_code_col).value
        print(f"    Non-GLP Row {r} (Sıra {sira_v}, {get_column_letter(ng_code_col)}{r}): data_only=False -> {cf!r} | data_only=True -> {cv!r}")
        ng_seen.setdefault(str(cv).strip().upper(), []).append((r, sira_v, cf, cv))
    for k, occ in ng_seen.items():
        if len(occ) > 1:
            print(f"    Non-GLP Yinelenen Kod {k!r}: {occ}")

print("\n=== 6. İKİ DOSYA ARASINDAKİ TÜM HÜCRE FARKLARI ===")
for sname in wb_old_f.sheetnames:
    s_of = wb_old_f[sname]
    s_ov = wb_old_v[sname]
    s_nf = wb_new_f[sname]
    s_nv = wb_new_v[sname]
    max_r = max(s_of.max_row, s_nf.max_row)
    max_c = min(max(s_of.max_column, s_nf.max_column), 40)
    print(f"\n--- Hücre Farkları: {sname!r} ---")
    for r in range(1, max_r + 1):
        for c in range(1, max_c + 1):
            v_of = s_of.cell(r, c).value
            v_ov = s_ov.cell(r, c).value
            v_nf = s_nf.cell(r, c).value
            v_nv = s_nv.cell(r, c).value
            if (v_of, v_ov) != (v_nf, v_nv):
                addr = f"{get_column_letter(c)}{r}"
                print(
                    f"  {addr:>4s} (Row {r:3d}, Col {c:2d}): "
                    f"ESKİ(f={v_of!r}, v={v_ov!r}) -> YENİ(f={v_nf!r}, v={v_nv!r})"
                )

print("\n=== 7. GEÇİCİ SQLITE ÜZERİNDE MEVCUT İÇE AKTARICI İLE HATA TEKRAR ÜRETİMİ ===")
reset_schema()
db = SessionLocal()
try:
    users = seed_personnel(db)
    admin = next(u for u in users if u.username == "admin")
    print("\n[A] Önce eski dosyayı (Study Status last version (2).xlsx) içe aktar:")
    res_old = import_study_status_workbook(db, OLD_PATH.read_bytes(), admin, auto_schedule=True)
    print("  Eski dosya sonucu:", {k: v for k, v in res_old.items() if k not in ("changes", "reviews", "scheduling")})

    print("\n[B] Şimdi güncel dosyayı (Study Status last version09.11.xlsx) mevcut DB üzerine içe aktar:")
    try:
        res_new = import_study_status_workbook(db, NEW_PATH.read_bytes(), admin, auto_schedule=True)
        print("  Güncel dosya sonucu (return):", res_new)
    except Exception as exc:
        print(f"  Güncel dosya İSTİSNA FIRLATTI: {type(exc).__name__}: {exc}")
        traceback.print_exc(file=sys.stdout)
finally:
    db.close()

reset_schema()
db2 = SessionLocal()
try:
    users = seed_personnel(db2)
    admin = next(u for u in users if u.username == "admin")
    print("\n[C] Boş geçici DB'ye doğrudan güncel dosyayı (Study Status last version09.11.xlsx) içe aktar:")
    try:
        res_new_fresh = import_study_status_workbook(db2, NEW_PATH.read_bytes(), admin, auto_schedule=True)
        print("  Doğrudan güncel dosya sonucu (return):", res_new_fresh)
    except Exception as exc:
        print(f"  Doğrudan güncel dosya İSTİSNA FIRLATTI: {type(exc).__name__}: {exc}")
        traceback.print_exc(file=sys.stdout)
finally:
    db2.close()
    engine.dispose()
