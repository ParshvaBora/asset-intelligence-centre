"""Filesystem layout and non-sensitive configuration.

Private locations (private_data, private_db) can be relocated with the
AIC_PRIVATE_DATA / AIC_PRIVATE_DB environment variables so production data
can live outside the source tree and outside any cloud-synced folder.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))   # running as the packaged Windows/Mac app


def _user_dir() -> Path:
    """Writable per-user folder for the packaged app (never inside the read-only bundle).
    Windows: %LOCALAPPDATA% is machine-local (not roamed, not OneDrive-synced)."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "AssetIntelligence"


ROOT = Path(getattr(sys, "_MEIPASS", "")) if FROZEN else Path(__file__).resolve().parent.parent   # program files (read-only when packaged)
DATA_HOME = Path(os.environ["AIC_DATA_HOME"]) if os.environ.get("AIC_DATA_HOME") else (_user_dir() if FROZEN else ROOT)  # where private data lives
PRIVATE_DATA = Path(os.environ.get("AIC_PRIVATE_DATA", DATA_HOME / "private_data")).resolve()
PRIVATE_DB_DIR = Path(os.environ.get("AIC_PRIVATE_DB", DATA_HOME / "private_db")).resolve()
REFERENCE_DIR = ROOT / "reference"
CONFIG_DIR = ROOT / "config"
STATIC_DIR = ROOT / "aic" / "server" / "static"

ORIGINALS_DIR = PRIVATE_DATA / "originals"
INBOX_DIR = PRIVATE_DATA / "inbox"
EXPORT_DIR = PRIVATE_DB_DIR / "exports"
BACKUP_DIR = PRIVATE_DB_DIR / "backups"
LOG_DIR = PRIVATE_DB_DIR / "logs"
PRIVATE_DB = PRIVATE_DB_DIR / "asset_intel.sqlite"
REFERENCE_DB = (DATA_HOME / "reference" if FROZEN else REFERENCE_DIR) / "public_reference.sqlite"
QUARANTINE_DIR = (DATA_HOME / "reference" if FROZEN else REFERENCE_DIR) / "quarantine"

PARSER_VERSION = "1.0.0"
RULESET_VERSION = "1.0.0"

DEFAULT_SETTINGS = {
    "port": 8501,
    "stale_allocation_days": 45,
    "ageing_bands": [7, 30, 90],
    "max_upload_mb": 50,
    "log_retention_days": 30,
    "date_order": "DMY",  # Indian convention for ambiguous text dates
    "currency": "INR",
}


def ensure_private_dirs() -> None:
    for d in (PRIVATE_DATA, ORIGINALS_DIR, INBOX_DIR, PRIVATE_DB_DIR, EXPORT_DIR, BACKUP_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass


def settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    for f in (CONFIG_DIR / "settings.json", DATA_HOME / "settings.json"):
        if f.exists():
            s.update(json.loads(f.read_text(encoding="utf-8")))
    return s


def synced_folder_warning(path: Path) -> str | None:
    """Heuristic check: is a private path inside a known cloud-sync folder?"""
    p = str(path).lower()
    for marker in ("onedrive", "dropbox", "google drive", "googledrive", "icloud", "mobile documents", "box sync", "/library/cloudstorage"):
        if marker in p:
            return f"Private path appears to be inside a cloud-synced folder ({marker}). Move it with AIC_PRIVATE_DATA/AIC_PRIVATE_DB."
    return None
