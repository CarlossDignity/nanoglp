"""Frontend build-id detection for live stale-bundle cache busting."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Dict, Tuple

# Cache keyed by resolved dist_dir string -> (source_kind, mtime_ns, build_id)
_BUILD_CACHE: Dict[str, Tuple[str, int, str]] = {}


def get_frontend_build_id(dist_dir: Path) -> str:
    """Return the active frontend build_id from dist/version.json (cached by source kind & mtime_ns).

    Falls back to a 12-char SHA-256 prefix of dist/index.html if version.json is absent,
    or 'dev' if no built frontend dist directory exists.
    """
    try:
        root = Path(dist_dir).resolve()
    except OSError:
        return "dev"

    key = str(root)
    version_file = root / "version.json"
    if version_file.is_file():
        try:
            mtime_ns = version_file.stat().st_mtime_ns
            cached = _BUILD_CACHE.get(key)
            if cached and cached[0] == "version" and cached[1] == mtime_ns:
                return cached[2]
            data = json.loads(version_file.read_text(encoding="utf-8"))
            build_id = str((data or {}).get("build_id") or "").strip()
            if build_id:
                _BUILD_CACHE[key] = ("version", mtime_ns, build_id)
                return build_id
        except Exception:
            pass

    index_file = root / "index.html"
    if index_file.is_file():
        try:
            mtime_ns = index_file.stat().st_mtime_ns
            cached = _BUILD_CACHE.get(key)
            if cached and cached[0] == "index" and cached[1] == mtime_ns:
                return cached[2]
            digest = hashlib.sha256(index_file.read_bytes()).hexdigest()[:12]
            build_id = f"html-{digest}"
            _BUILD_CACHE[key] = ("index", mtime_ns, build_id)
            return build_id
        except Exception:
            pass

    return "dev"
