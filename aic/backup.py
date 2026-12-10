"""Local backup / restore of the private database (never synced anywhere)."""
from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

from . import db, paths


def backup(con, label: str = "manual") -> Path:
    paths.ensure_private_dirs()
    dest = paths.BACKUP_DIR / f"asset_intel_{time.strftime('%Y%m%d_%H%M%S')}_{label}.sqlite"
    out = sqlite3.connect(str(dest))
    with out:
        con.backup(out)
    out.close()
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    db.audit(con, "backup_created", file=dest.name)
    return dest


def list_backups() -> list[dict]:
    if not paths.BACKUP_DIR.exists():
        return []
    return [{"file": p.name, "bytes": p.stat().st_size, "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p.stat().st_mtime))}
            for p in sorted(paths.BACKUP_DIR.glob("*.sqlite"), reverse=True)]


def restore(con, file_name: str) -> Path:
    src = (paths.BACKUP_DIR / file_name).resolve()
    if src.parent != paths.BACKUP_DIR.resolve() or not src.exists():
        raise ValueError("Unknown backup file")
    test = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    ok = test.execute("PRAGMA integrity_check").fetchone()[0]
    tables = {r[0] for r in test.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if ok != "ok" or "import_batch" not in tables:
        test.close()
        raise ValueError(f"Backup failed validation ({ok})")
    pre = backup(con, "pre_restore")
    with con:
        test.backup(con)
    test.close()
    db.audit(con, "backup_restored", file=file_name, safety_copy=pre.name)
    return pre
