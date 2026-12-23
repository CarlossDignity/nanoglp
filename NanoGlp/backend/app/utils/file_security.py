import os
from pathlib import Path
import re
from typing import Any, Iterable, Optional, Tuple

from fastapi import HTTPException, status

ALLOWED_UPLOAD_EXTENSIONS = {"pdf", "xlsx", "xls", "csv", "png", "jpg", "jpeg", "txt"}

FORBIDDEN_EXECUTABLE_EXTENSIONS = {
    "exe", "sh", "bat", "cmd", "php", "js", "jsp", "asp", "aspx",
    "dll", "so", "msi", "ps1", "vbs", "scr", "com", "pif", "jar",
    "py", "rb", "pl", "cgi", "hta", "wsf",
}

EXECUTABLE_MAGIC_SIGNATURES = (
    (b"MZ", "Windows PE (.exe/.dll) çalıştırılabilir ikili dosya"),
    (b"\x7fELF", "Linux ELF çalıştırılabilir ikili dosya"),
    (b"#!", "Kabuk betiği (Shell Script)"),
    (b"<?php", "PHP betik dosyası"),
)


def sanitize_filename(raw_filename: str) -> str:
    """
    Dosya adındaki Path Traversal ('..', '/', '\\', null byte) karakterlerini denetler,
    os.path.basename ve güvenli karakter filtresiyle temizler.
    """
    if not raw_filename or not raw_filename.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Dosya adı eksik.")

    if "\x00" in raw_filename or ".." in raw_filename.replace("\\", "/").split("/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Güvenlik İhlali: Dosya adında geçersiz yol geçişi (Path Traversal '..') tespit edildi.",
        )

    base = os.path.basename(raw_filename.replace("\\", "/")).strip()
    if not base or base in (".", "..") or ".." in base:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Güvenlik İhlali: Geçersiz dosya adı.",
        )

    cleaned = re.sub(r"[^A-Za-z0-9_.\-\sğüşıöçĞÜŞİÖÇ()]", "_", base).strip(" .")
    if not cleaned or "." not in cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Geçersiz dosya adı veya uzantısı eksik.",
        )
    return cleaned


def validate_and_sanitize_upload(
    raw_filename: str,
    content: bytes,
    allowed_extensions: Iterable[str] = ALLOWED_UPLOAD_EXTENSIONS,
    max_mb: int = 25,
) -> Tuple[str, str]:
    """
    Dosya adını, boyutunu (<= 25 MB), uzantısını ve dosya başlığını (magic bytes) doğrular.
    Geçerliyse (temiz_dosya_adi, uzanti) döner; aksi halde uygun HTTPException (400 / 413 / 415) fırlatır.
    """
    max_bytes = max_mb * 1024 * 1024
    if content is None or len(content) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Dosya boş.")
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Dosya boyutu {max_mb} MB sınırını aşıyor.",
        )

    clean_name = sanitize_filename(raw_filename)
    ext = clean_name.rsplit(".", 1)[-1].lower()
    allowed_set = {e.lower().lstrip(".") for e in allowed_extensions}

    if ext in FORBIDDEN_EXECUTABLE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Güvenlik İhlali: Çalıştırılabilir veya betik dosyası ('.{ext}') yüklenemez.",
        )

    if ext not in allowed_set:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Desteklenmeyen dosya türü '.{ext}'. İzin verilenler: {', '.join(sorted(allowed_set)).upper()}.",
        )

    head = content[:512]
    for sig, desc in EXECUTABLE_MAGIC_SIGNATURES:
        if head.startswith(sig):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"Güvenlik İhlali: Dosya içeriği '{desc}' imzası taşıyor; sahte uzantılı dosya reddedildi.",
            )
    head_lower = head.lower()
    if b"<script" in head_lower or b"<?php" in head_lower:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Güvenlik İhlali: Dosya içeriğinde çalıştırılabilir betik (script/php) tespit edildi.",
        )

    if ext == "pdf":
        if not content[:1024].startswith(b"%PDF-") and b"%PDF-" not in content[:1024]:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Güvenlik İhlali: Geçersiz PDF dosya başlığı ('%PDF-' magic bytes bulunamadı).",
            )
    elif ext == "xlsx":
        if not content.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Güvenlik İhlali: Geçersiz Excel (.xlsx) dosya başlığı ('PK' ZIP/OOXML imzası bulunamadı).",
            )
    elif ext == "xls":
        if not (content.startswith(b"\xd0\xcf\x11\xe0") or content.startswith(b"PK\x03\x04")):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Güvenlik İhlali: Geçersiz Excel (.xls) dosya başlığı.",
            )
    elif ext == "docx":
        if not content.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Güvenlik İhlali: Geçersiz Word (.docx) dosya başlığı ('PK' ZIP/OOXML imzası bulunamadı).",
            )
    elif ext == "doc":
        if not (content.startswith(b"\xd0\xcf\x11\xe0") or content.startswith(b"PK\x03\x04")):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Güvenlik İhlali: Geçersiz Word (.doc) dosya başlığı.",
            )
    elif ext == "png":
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Güvenlik İhlali: Geçersiz PNG görüntü başlığı.",
            )
    elif ext in ("jpg", "jpeg"):
        if not content.startswith(b"\xff\xd8\xff"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Güvenlik İhlali: Geçersiz JPEG görüntü başlığı.",
            )
    elif ext in ("txt", "csv"):
        if b"\x00" in content[:4096]:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Güvenlik İhlali: Metin/CSV dosyası ikili (binary) veri içeremez.",
            )

    return clean_name, ext


COMPRESSIBLE_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}


def optimize_uploaded_image(
    content: bytes,
    filename: str,
    ext: str,
    *,
    max_dim: int = 1920,
    jpeg_quality: int = 82,
) -> Tuple[bytes, str, str]:
    """Resize/re-encode large raster photos (JPG/PNG/WEBP) via PyMuPDF to avoid disk bloat.
    - PDFs, Office docs, CSV/TXT are returned byte-for-byte untouched.
    - Only replaces bytes when image exceeds max_dim OR JPEG output is smaller than original.
    - Any decode failure (e.g., synthetic stub test bytes) falls back cleanly to original bytes.
    """
    norm_ext = (ext or "").lower().lstrip(".")
    if not content or norm_ext not in COMPRESSIBLE_IMAGE_EXTENSIONS:
        return content, filename, norm_ext
    try:
        import pymupdf

        src_pix = pymupdf.Pixmap(content)
        px_w = int(src_pix.width or 0)
        px_h = int(src_pix.height or 0)
        if px_w <= 0 or px_h <= 0:
            return content, filename, norm_ext
        longest = max(px_w, px_h)
        oversized = longest > int(max_dim)
        if oversized:
            ft = "jpeg" if norm_ext in ("jpg", "jpeg") else norm_ext
            with pymupdf.open(stream=content, filetype=ft) as doc:
                page = doc[0]
                scale = float(max_dim) / float(longest)
                target_w = max(1.0, px_w * scale)
                target_h = max(1.0, px_h * scale)
                mat = pymupdf.Matrix(target_w / float(page.rect.width), target_h / float(page.rect.height))
                out_pix = page.get_pixmap(matrix=mat, alpha=False)
        else:
            if src_pix.alpha or src_pix.n > 3:
                out_pix = pymupdf.Pixmap(pymupdf.csRGB, src_pix)
            else:
                out_pix = src_pix
        jpg_bytes = out_pix.tobytes("jpeg", jpg_quality=jpeg_quality)
    except Exception:
        return content, filename, norm_ext

    if not jpg_bytes:
        return content, filename, norm_ext
    if not oversized and len(jpg_bytes) >= len(content):
        return content, filename, norm_ext
    if oversized and norm_ext in ("jpg", "jpeg") and len(jpg_bytes) >= len(content):
        return content, filename, norm_ext

    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    new_ext = "jpg"
    new_name = f"{stem}.jpg" if norm_ext != "jpg" else filename
    return jpg_bytes, new_name, new_ext


def safe_unlink_upload(base_dir: Path, stored_name: Optional[str]) -> bool:
    """Safely remove a stored upload file strictly inside base_dir (blocks path traversal)."""
    if not stored_name or not str(stored_name).strip():
        return False
    try:
        root = Path(base_dir).resolve()
        candidate = (root / str(stored_name).strip()).resolve()
        if candidate != root and root in candidate.parents and candidate.is_file():
            candidate.unlink(missing_ok=True)
            return True
    except OSError:
        return False
    return False


def _json_contains_stored_name(obj: Any, target: str) -> bool:
    if isinstance(obj, dict):
        if obj.get("stored_name") == target:
            return True
        return any(_json_contains_stored_name(v, target) for v in obj.values())
    if isinstance(obj, list):
        return any(_json_contains_stored_name(v, target) for v in obj)
    return False


def document_reference_conflict(db: Any, document_id: int) -> Optional[str]:
    """Return a Turkish conflict message if Document is referenced by raw-data verification records."""
    from app.models.raw_data_verification import RawScanBatch, RawSharedSourceLink

    if (
        db.query(RawSharedSourceLink.id)
        .filter(RawSharedSourceLink.source_document_id == document_id)
        .first()
        is not None
    ):
        return "Bu belge ortak ham veri kaynağı (FM.024 / FM.083) olarak bağlı olduğu için silinemez."
    if (
        db.query(RawScanBatch.id)
        .filter(RawScanBatch.document_id == document_id)
        .first()
        is not None
    ):
        return "Bu belge ham veri tarama paketiyle ilişkili olduğu için silinemez."
    return None


def is_stored_file_referenced(
    db: Any,
    stored_name: Optional[str],
    *,
    exclude_document_id: Optional[int] = None,
    exclude_shipment_sample_id: Optional[int] = None,
    exclude_quote_id: Optional[int] = None,
    exclude_sample_id: Optional[int] = None,
) -> bool:
    """Return True if any remaining DB record still references stored_name."""
    target = (stored_name or "").strip()
    if not target:
        return False
    from sqlalchemy import String, cast, or_
    from app.models.document import Document
    from app.models.quote import Quote
    from app.models.raw_data_verification import RawScanBatch
    from app.models.sample import SampleRecord, SampleShipment

    doc_q = db.query(Document.id).filter(Document.stored_filename == target)
    if exclude_document_id is not None:
        doc_q = doc_q.filter(Document.id != exclude_document_id)
    if doc_q.first() is not None:
        return True

    if (
        db.query(RawScanBatch.id)
        .filter(
            or_(
                RawScanBatch.file_path == target,
                RawScanBatch.file_path.like(f"%/{target}"),
                RawScanBatch.file_path.like(f"%\\{target}"),
            )
        )
        .first()
        is not None
    ):
        return True

    like_pat = f"%{target}%"

    q_q = db.query(Quote).filter(cast(Quote.attachments, String).like(like_pat))
    if exclude_quote_id is not None:
        q_q = q_q.filter(Quote.id != exclude_quote_id)
    for q_row in q_q.all():
        if _json_contains_stored_name(q_row.attachments, target):
            return True

    sh_q = db.query(SampleShipment).filter(cast(SampleShipment.data, String).like(like_pat))
    if exclude_shipment_sample_id is not None:
        sh_q = sh_q.filter(SampleShipment.sample_id != exclude_shipment_sample_id)
    for sh_row in sh_q.all():
        if _json_contains_stored_name(sh_row.data, target):
            return True

    sr_q = db.query(SampleRecord).filter(cast(SampleRecord.workflow, String).like(like_pat))
    if exclude_sample_id is not None:
        sr_q = sr_q.filter(SampleRecord.id != exclude_sample_id)
    for sr_row in sr_q.all():
        if _json_contains_stored_name(sr_row.workflow, target):
            return True

    return False
