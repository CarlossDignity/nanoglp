import os
import sys
import tempfile
from pathlib import Path
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

OLD_PATH = Path(r"C:\Users\Lenovo\Desktop\NanoGlp_QA_Combined_Worktree\NanoGlp\Study Status last version (2).xlsx")
NEW_PATH = Path(r"C:\Users\Lenovo\Desktop\NanoGlp\Study Status last version09.11.xlsx")

BACKEND_DIR = Path(r"C:\Users\Lenovo\Desktop\NanoGlp_QA_Combined_Worktree\NanoGlp\backend")
sys.path.insert(0, str(BACKEND_DIR))
sys.stdout.reconfigure(encoding="utf-8")

TMP_DIR = tempfile.mkdtemp(prefix="nanoglp_deep_")
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(TMP_DIR, 'test.db')}"

from app.services.sample_service import norm_key, _clean_code  # noqa: E402
from app.services.excel_refresh import SheetColumns  # noqa: E402

wb_old = load_workbook(OLD_PATH, data_only=True)
wb_new = load_workbook(NEW_PATH, data_only=True)

ws_old = wb_old["GLP Medikal "]
ws_new = wb_new["GLP Medikal "]

sc_old = SheetColumns(ws_old, 7, "glp")
sc_new = SheetColumns(ws_new, 7, "glp")

print("=== 1. SHEETCOLUMNS MAPPING KARŞILAŞTIRMASI (GLP Medikal) ===")
for c in range(1, 29):
    m_old = sc_old.mapping.get(c) if sc_old.mapping else c
    m_new = sc_new.mapping.get(c) if sc_new.mapping else c
    h_old = ws_old.cell(7, c).value
    h_new = ws_new.cell(7, c).value
    print(f"  Logical Col {c:2d} ({get_column_letter(c):>2s}): ESKİ mapping={m_old} (header={h_old!r}) | YENİ mapping={m_new} (header={h_new!r})")

print("\n=== 2. GLP MEDİKAL SATIR VE KOD KARŞILAŞTIRMASI ===")
def extract_glp_rows(ws):
    rows = []
    for r in range(8, ws.max_row + 1):
        sira = ws.cell(r, 1).value
        code = ws.cell(r, 8).value
        if sira is None and code is None:
            continue
        rows.append({
            "excel_row": r,
            "sira_no": sira,
            "raw_code": code,
            "clean_code": _clean_code(code, int(sira)) if sira is not None else _clean_code(code, r - 7),
            "analysis": ws.cell(r, 2).value,
            "test_item": ws.cell(r, 3).value,
            "sd": ws.cell(r, 4).value,
            "company": ws.cell(r, 5).value,
            "sponsor": ws.cell(r, 6).value,
            "quote_no": ws.cell(r, 10).value,
            "ti_code": ws.cell(r, 13).value,
            "lab": ws.cell(r, 14).value,
            "glp_type": ws.cell(r, 24).value,
            "status": ws.cell(r, 25).value,
            "col_z_note": ws.cell(r, 26).value,
            "col_aa_note": ws.cell(r, 27).value,
        })
    return rows

old_rows = extract_glp_rows(ws_old)
new_rows = extract_glp_rows(ws_new)
print(f"Eski GLP dolu satır sayısı: {len(old_rows)} | Yeni GLP dolu satır sayısı: {len(new_rows)}")

old_by_code = {}
for x in old_rows:
    old_by_code.setdefault(x["clean_code"], []).append(x)

new_by_code = {}
for x in new_rows:
    new_by_code.setdefault(x["clean_code"], []).append(x)

print("\n--- Eski dosyada olup yeni dosyada clean_code olarak bulunmayanlar ---")
for k, v in old_by_code.items():
    if k not in new_by_code:
        for x in v:
            print(f"  ESKİ Row {x['excel_row']} (Sıra {x['sira_no']}): raw_code={x['raw_code']!r}, clean={x['clean_code']!r}, ti_code={x['ti_code']!r}, quote={x['quote_no']!r}, item={x['test_item']!r}, company={x['company']!r}, lab={x['lab']!r}, col_z={x['col_z_note']!r}")

print("\n--- Yeni dosyada olup eski dosyada clean_code olarak bulunmayanlar ---")
for k, v in new_by_code.items():
    if k not in old_by_code:
        for x in v:
            print(f"  YENİ Row {x['excel_row']} (Sıra {x['sira_no']}): raw_code={x['raw_code']!r}, clean={x['clean_code']!r}, ti_code={x['ti_code']!r}, quote={x['quote_no']!r}, item={x['test_item']!r}, company={x['company']!r}, lab={x['lab']!r}, col_z={x['col_z_note']!r}")

print("\n--- Her iki dosyada Sıra 1..35 karşılaştırması ---")
for i in range(max(len(old_rows), len(new_rows))):
    o = old_rows[i] if i < len(old_rows) else None
    n = new_rows[i] if i < len(new_rows) else None
    if i < 35 or (o and n and (o["clean_code"] != n["clean_code"] or o["sira_no"] != n["sira_no"])):
        o_str = f"Row {o['excel_row']:2d} Sıra={o['sira_no']:>2} H={o['raw_code']!r} TI={o['ti_code']!r} Q={o['quote_no']!r} Z={o['col_z_note']!r}" if o else "YOK"
        n_str = f"Row {n['excel_row']:2d} Sıra={n['sira_no']:>2} H={n['raw_code']!r} TI={n['ti_code']!r} Q={n['quote_no']!r} Z={n['col_z_note']!r}" if n else "YOK"
        print(f"  [{i+1:2d}] ESKİ: {o_str}  <===>  YENİ: {n_str}")

print("\n--- Her iki dosyada tüm satırlarda raw_code standart dışı (GLP/NGLP/E-NGLP ile başlamayan veya XXX içeren) olanlar ---")
for label, rlist in [("ESKİ", old_rows), ("YENİ", new_rows)]:
    print(f"  {label}:")
    for x in rlist:
        rc = str(x["raw_code"] or "").strip()
        if not (rc.startswith("GLP202") or rc.startswith("E-NGLP")) or "X" in rc.upper():
            print(f"    Row {x['excel_row']} (Sıra {x['sira_no']}, H{x['excel_row']}): raw_code={x['raw_code']!r} | clean_code={x['clean_code']!r} | ti_code={x['ti_code']!r} | quote={x['quote_no']!r} | lab={x['lab']!r} | Z={x['col_z_note']!r} | AA={x['col_aa_note']!r}")

print("\n--- Her iki dosyada aynı clean_code altında gerçek içerik farkı olan çalışmalar ---")
for k in sorted(set(old_by_code.keys()) & set(new_by_code.keys())):
    o = old_by_code[k][0]
    n = new_by_code[k][0]
    diffs = []
    for f in ("sira_no", "raw_code", "analysis", "test_item", "sd", "company", "sponsor", "quote_no", "ti_code", "lab", "glp_type", "status", "col_z_note", "col_aa_note"):
        if o[f] != n[f]:
            diffs.append(f"{f}: {o[f]!r} -> {n[f]!r}")
    for c_idx in (11, 12, 15, 16, 17, 18, 19, 20, 21, 22, 23):
        vo = ws_old.cell(o["excel_row"], c_idx).value
        vn = ws_new.cell(n["excel_row"], c_idx).value
        if vo != vn:
            diffs.append(f"Col{c_idx}({get_column_letter(c_idx)}): {vo!r} -> {vn!r}")
    if diffs:
        print(f"  {k} (Eski Row {o['excel_row']}/Sıra {o['sira_no']} -> Yeni Row {n['excel_row']}/Sıra {n['sira_no']}):")
        for d in diffs:
            print(f"    - {d}")
