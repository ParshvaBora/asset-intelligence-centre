"""Local exports (CSV / XLSX) with definitions, as-of and source metadata.
Text cells that look like spreadsheet formulas are neutralised (formula injection)."""
from __future__ import annotations

import csv
import io
import json
import time

from . import db, paths
from .domain.text import safe_cell


def _flatten(rows: list[dict]) -> tuple[list[str], list[list]]:
    cols: list[str] = []
    for r in rows:
        for k in r:
            if k not in cols and not k.startswith("_"):
                cols.append(k)
    out = []
    for r in rows:
        line = []
        for c in cols:
            v = r.get(c)
            if isinstance(v, (list, dict)):
                v = json.dumps(v, ensure_ascii=False, default=str)
            line.append(safe_cell(v))
        out.append(line)
    return cols, out


def to_csv(rows: list[dict], meta: dict) -> bytes:
    cols, data = _flatten(rows)
    buf = io.StringIO()
    w = csv.writer(buf)
    for k, v in meta.items():
        w.writerow([safe_cell(f"# {k}: {v}")])
    w.writerow(cols)
    w.writerows(data)
    return buf.getvalue().encode("utf-8-sig")


def to_xlsx(rows: list[dict], meta: dict, sheet: str = "data") -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet[:31]
    cols, data = _flatten(rows)
    ws.append(cols)
    for line in data:
        ws.append([v if not isinstance(v, str) else v for v in line])
    # openpyxl turns any str starting with '=' into a formula: safe_cell already prefixed an apostrophe,
    # and we force data_type to string as a second guard.
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if isinstance(c.value, str):
                c.data_type = "s"
    m = wb.create_sheet("about")
    for k, v in meta.items():
        m.append([str(k), safe_cell(str(v))])
    for row in m.iter_rows():
        for c in row:
            c.data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export(con, name: str, rows: list[dict], fmt: str, meta: dict) -> tuple[bytes, str, str]:
    meta = {"export": name, "generated": time.strftime("%Y-%m-%d %H:%M:%S"), "rows": len(rows),
            "build_version": db.get_state(con, "build_version"), "ruleset_version": paths.RULESET_VERSION,
            "confidentiality": "INTERNAL - generated locally; do not upload to external services", **meta}
    db.audit(con, "export", name=name, rows=len(rows), fmt=fmt)
    if fmt == "xlsx":
        return to_xlsx(rows, meta, name), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"{name}.xlsx"
    return to_csv(rows, meta), "text/csv; charset=utf-8", f"{name}.csv"
