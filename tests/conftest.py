import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_tmp = tempfile.mkdtemp(prefix="aic_test_")
os.environ["AIC_PRIVATE_DB"] = _tmp
os.environ["AIC_PRIVATE_DATA"] = _tmp


@pytest.fixture()
def con(tmp_path, monkeypatch):
    from aic import db, paths
    monkeypatch.setattr(paths, "PRIVATE_DB_DIR", tmp_path)
    monkeypatch.setattr(paths, "PRIVATE_DATA", tmp_path)
    monkeypatch.setattr(paths, "ORIGINALS_DIR", tmp_path / "originals")
    monkeypatch.setattr(paths, "INBOX_DIR", tmp_path / "inbox")
    monkeypatch.setattr(paths, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(paths, "EXPORT_DIR", tmp_path / "exports")
    monkeypatch.setattr(paths, "LOG_DIR", tmp_path / "logs")
    c = db.connect(tmp_path / "t.sqlite")
    from aic.analytics import engine
    engine._CACHE.clear()
    yield c
    c.close()


def write_xlsx(path: Path, rows: list[list], title_rows: list[list] | None = None, sheet="Sheet1", merges=None, hidden_cols=None):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for r in (title_rows or []):
        ws.append(r)
    for r in rows:
        ws.append(r)
    for m in merges or []:
        ws.merge_cells(m)
    for c in hidden_cols or []:
        ws.column_dimensions[c].hidden = True
    wb.save(path)
    return path
