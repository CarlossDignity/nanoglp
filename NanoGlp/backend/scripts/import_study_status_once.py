#!/usr/bin/env python3
"""One-time safe CLI importer for Study Status Excel -> existing NanoGLP SQLite DB.

Usage (inside Docker container or local venv):
  # 1. Mandatory read-only preview (default mode — SQLite query_only=ON, ZERO writes):
  python scripts/import_study_status_once.py \
      --db /app/backend/data/nanolab_glp.db \
      --xlsx /tmp/Study_Status_last_version_GLP.xlsx \
      --snapshot-date 2026-12-15

  # 2. After verifying preview AND taking a WAL-consistent DB backup:
  python scripts/import_study_status_once.py \
      --db /app/backend/data/nanolab_glp.db \
      --xlsx /tmp/Study_Status_last_version_GLP.xlsx \
      --snapshot-date 2026-12-15 \
      --actor-username yigit \
      --apply --confirm-backup
"""

from __future__ import annotations

import argparse
from datetime import date, datetime
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Optional

import openpyxl

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.models.audit_log import AuditLog
from app.models.sample import SampleRecord
from app.models.study import Study
from app.models.user import User
from app.services.study_status_once_importer import (
    apply_study_status_import,
    load_study_status_rows,
    plan_study_status_import,
)
from app.utils.facility_time import FACILITY_TZ


REQUIRED_UNIQUE_INDEXES = {
    "ux_sample_official_study_code",
    "ux_sample_intake_request_code",
}


def _sqlite_ro_uri(db_path: Path) -> str:
    return f"{db_path.resolve().as_uri()}?mode=ro"


def _check_sqlite_ready(db_path: Path) -> None:
    if not db_path.is_file():
        raise SystemExit(
            f"HATA: Hedef SQLite dosyası bulunamadı: {db_path}\n"
            "Bu betik boş veritabanı oluşturmaz; mevcut canlı/test .db yolunu verin."
        )
    if db_path.stat().st_size == 0:
        raise SystemExit(f"HATA: Hedef SQLite dosyası boş (0 bayt): {db_path}")

    con = sqlite3.connect(_sqlite_ro_uri(db_path), uri=True, timeout=15)
    try:
        con.execute("PRAGMA busy_timeout=15000")
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise SystemExit(f"HATA: SQLite bütünlük kontrolü başarısız: {integrity}")

        for model in (SampleRecord, Study, AuditLog, User):
            tname = model.__tablename__
            cols = {row[1] for row in con.execute(f"PRAGMA table_info({tname})").fetchall()}
            if not cols:
                raise SystemExit(
                    f"HATA: '{tname}' tablosu veritabanında bulunamadı.\n"
                    "Önce güncel NanoGLP sürümünü başlatıp şema geçişinin tamamlandığından emin olun."
                )
            expected = {col.name for col in model.__table__.columns}
            missing = sorted(expected - cols)
            if missing:
                raise SystemExit(
                    f"HATA: '{tname}' tablosunda gerekli sütunlar eksik: {missing}\n"
                    "Önce güncel NanoGLP sürümünü başlatıp şema geçişinin tamamlandığından emin olun."
                )

        existing_indexes = {
            row[0]
            for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='sample_records'"
            ).fetchall()
        }
        missing_idx = sorted(REQUIRED_UNIQUE_INDEXES - existing_indexes)
        if missing_idx:
            raise SystemExit(
                f"HATA: sample_records üzerinde gerekli benzersiz indeksler eksik: {missing_idx}\n"
                "Önce güncel NanoGLP sürümünü başlatıp şema geçişinin tamamlandığından emin olun."
            )
    finally:
        con.close()


def _verify_sqlite_integrity(db_path: Path) -> None:
    con = sqlite3.connect(_sqlite_ro_uri(db_path), uri=True, timeout=15)
    try:
        con.execute("PRAGMA busy_timeout=15000")
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise SystemExit(f"HATA: Uygulama sonrası SQLite bütünlük kontrolü başarısız: {integrity}")
    finally:
        con.close()


def _resolve_snapshot_date(raw: Optional[str], xlsx_path: Path, *, applying: bool) -> date:
    if raw:
        try:
            return date.fromisoformat(raw.strip())
        except ValueError as exc:
            raise SystemExit(f"HATA: Geçersiz --snapshot-date (YYYY-MM-DD bekleniyor): {raw}") from exc

    if applying:
        raise SystemExit(
            "HATA: --apply modunda dosya kopyalama tarihinden kaynaklı yanlış teslimat hesaplarını önlemek için "
            "--snapshot-date YYYY-MM-DD parametresi zorunludur (ör. --snapshot-date 2026-12-15)."
        )

    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        wb_mod = wb.properties.modified
    finally:
        wb.close()

    mtime_dt = datetime.fromtimestamp(xlsx_path.stat().st_mtime, tz=FACILITY_TZ).date()
    if isinstance(wb_mod, datetime):
        prop_date = wb_mod.date()
        if prop_date != mtime_dt:
            print(
                f"[UYARI] --snapshot-date verilmedi; workbook özellik tarihi ({prop_date.isoformat()}) "
                f"dosya mtime tarihinden ({mtime_dt.isoformat()}) farklı — workbook tarihi kullanılıyor."
            )
        return prop_date
    print(f"[UYARI] --snapshot-date verilmedi; dosya mtime tarihi ({mtime_dt.isoformat()}) kullanılıyor.")
    return mtime_dt


def _build_engine(db_path: Path, *, read_only: bool):
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        try:
            cur.execute("PRAGMA busy_timeout=15000")
            cur.execute("PRAGMA foreign_keys=ON")
            if read_only:
                cur.execute("PRAGMA query_only=ON")
        finally:
            cur.close()

    return engine


def _print_plan(plan, *, mode: str) -> None:
    print("=" * 84)
    print(f"NanoGLP Tek Seferlik Study Status Excel Aktarımı [{mode.upper()}]")
    print(f"Referans snapshot tarihi : {plan.snapshot_date.isoformat()}")
    print(f"TLP başlangıç sırası     : TLP{plan.tlp_year}-{plan.next_tlp_start:03d}")
    print("-" * 84)
    for key, val in plan.counts.items():
        print(f"  {key:<28}: {val}")
    print("=" * 84)

    inserts = [a for a in plan.actions if a.decision == "INSERT_NEW"]
    skipped_fp = [a for a in plan.actions if a.decision == "SKIP_EXISTING_FINGERPRINT"]
    skipped_dup = [a for a in plan.actions if a.decision == "SKIP_DUPLICATE_IN_FILE"]

    if skipped_fp:
        print(f"\n[ATLANDI — PARMAK İZİ EŞLEŞMESİ ({len(skipped_fp)} satır — mevcut DB kaydına dokunulmadı)]")
        for a in skipped_fp:
            print(
                f"  - {a.row.sheet} R{a.row.row_no:03d} | {a.row.sponsor_name or '(boş)'} | "
                f"{a.row.test_item_name or '-'} -> {a.reason}"
            )

    if skipped_dup:
        print(f"\n[ATLANDI — EXCEL İÇİ MÜKERRER ({len(skipped_dup)} satır)]")
        for a in skipped_dup:
            print(f"  - {a.row.sheet} R{a.row.row_no:03d} -> {a.reason}")

    if inserts:
        print(f"\n[EKLENECEK YENİ KAYITLAR ({len(inserts)} satır)]")
        for a in inserts:
            code_part = f" | Kod: {a.row.official_study_code}" if a.row.official_study_code else " | Kod: (boş)"
            ana_short = (a.row.requested_analysis or "-").replace("\n", " ")[:48]
            sp_short = (a.row.sponsor_name or "(firma boş)")[:30]
            item_short = (a.row.test_item_name or "-")[:32]
            print(
                f"  + {a.assigned_request_code}{code_part} | {a.row.glp_type:<7} | "
                f"{a.row.sheet} R{a.row.row_no:03d} | {sp_short} | {item_short} | {ana_short}"
            )
            for warn in a.warnings:
                print(f"      [UYARI] {warn}")
    else:
        print("\nEklenecek yeni kayıt yok — veritabanı zaten Excel ile güncel.")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Study Status Excel'deki eksik kayıtları mevcut NanoGLP SQLite DB'ye tek seferlik ekler."
    )
    parser.add_argument("--db", required=True, help="Mevcut NanoGLP SQLite dosya yolu (örn. /app/backend/data/nanolab_glp.db)")
    parser.add_argument("--xlsx", required=True, help="Kaynak Excel dosya yolu")
    parser.add_argument(
        "--snapshot-date",
        default=None,
        help="Excel referans tarihi YYYY-MM-DD (--apply modunda zorunlu)",
    )
    parser.add_argument("--tlp-year", default=None, help="4 haneli TLP yıl öneki (varsayılan: tesis yılı)")
    parser.add_argument("--skip-codeless-nonglp", action="store_true", help="Non-GLP sekmesindeki kodsuz satırları atla")
    parser.add_argument("--actor-username", default=None, help="AuditLog kaydına bağlanacak kullanıcı adı (örn. yigit)")
    parser.add_argument("--json-out", default=None, help="Önizleme/sonuç JSON rapor çıktı yolu")
    parser.add_argument("--apply", action="store_true", help="Gerçekten DB'ye yaz (varsayılan: salt okunur --dry-run)")
    parser.add_argument(
        "--confirm-backup",
        action="store_true",
        help="--apply öncesi WAL-tutarlı DB yedeği alındığını onaylar",
    )
    args = parser.parse_args(argv)

    if args.tlp_year is not None and not re.fullmatch(r"\d{4}", args.tlp_year.strip()):
        raise SystemExit(f"HATA: Geçersiz --tlp-year (4 haneli YYYY bekleniyor): {args.tlp_year}")

    db_path = Path(args.db).resolve()
    xlsx_path = Path(args.xlsx).resolve()

    if not xlsx_path.is_file():
        raise SystemExit(f"HATA: Kaynak Excel dosyası bulunamadı: {xlsx_path}")

    if args.apply and not args.confirm_backup:
        raise SystemExit(
            "HATA: --apply modu güvenlik gereği --confirm-backup bayrağı olmadan çalışmaz.\n"
            "Önce SQLite yedeğinizi alın, ardından --apply --confirm-backup ile tekrar çalıştırın."
        )

    _check_sqlite_ready(db_path)
    snapshot_date = _resolve_snapshot_date(args.snapshot_date, xlsx_path, applying=args.apply)

    rows = load_study_status_rows(xlsx_path, include_codeless_nonglp=not args.skip_codeless_nonglp)

    engine = _build_engine(db_path, read_only=not args.apply)
    SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionFactory()
    try:
        if args.apply:
            # Acquire SQLite write lock BEFORE planning so plan + insert run in ONE atomic BEGIN IMMEDIATE txn
            db.rollback()
            db.connection().exec_driver_sql("BEGIN IMMEDIATE")
            try:
                actor_id = None
                actor_email = None
                if args.actor_username:
                    user = db.query(User).filter(User.username == args.actor_username.strip()).first()
                    if user is None:
                        raise SystemExit(f"HATA: --actor-username bulunamadı: {args.actor_username}")
                    actor_id = user.id
                    actor_email = user.email

                plan = plan_study_status_import(db, rows, snapshot_date=snapshot_date, tlp_year=args.tlp_year)
                _print_plan(plan, mode="apply")
                result = apply_study_status_import(
                    db,
                    plan,
                    actor_user_id=actor_id,
                    actor_user_email=actor_email,
                    manage_transaction=False,
                )
                db.commit()
            except BaseException:
                db.rollback()
                raise

            report = plan.to_report_dict(mode="apply")
            report["applied"] = result
            print(f"\n[TAMAMLANDI] Eklenen yeni kayıt sayısı: {result['inserted']}")
            if result["request_codes"]:
                print(
                    f"  Atanan TLP aralığı: {result['request_codes'][0]} .. {result['request_codes'][-1]}"
                )
        else:
            plan = plan_study_status_import(db, rows, snapshot_date=snapshot_date, tlp_year=args.tlp_year)
            _print_plan(plan, mode="dry-run")
            report = plan.to_report_dict(mode="dry-run")
            db.rollback()
            print("\n[DRY-RUN] Veritabanına HİÇBİR değişiklik yazılmadı (PRAGMA query_only=ON).")

        if args.json_out:
            out_path = Path(args.json_out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"JSON raporu yazıldı: {out_path}")
    finally:
        db.close()
        engine.dispose()

    if args.apply:
        _verify_sqlite_integrity(db_path)
        print("[DOĞRULANDI] SQLite PRAGMA integrity_check = ok")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
