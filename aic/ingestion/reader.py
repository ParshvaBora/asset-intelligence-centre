"""Safe workbook reading and structural profiling.

* Never executes macros, formulas, external links or data connections:
  openpyxl reads cached values (data_only=True) and, separately, formula text
  (data_only=False) only to flag formula cells / missing cached results.
* .xlsm/.xlsb/.xls and archives containing vbaProject.bin or ActiveX are refused.
* Zip-bomb and size limits are enforced before parsing.
* Every value keeps its workbook/sheet/row/column coordinate.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from ..domain.text import clean, is_scientific, norm

MAX_UNCOMPRESSED = 300 * 1024 * 1024
MAX_RATIO = 200
HEADER_SCAN_ROWS = 40
TOTAL_RE = re.compile(r"\b(GRAND\s*TOTAL|SUB\s*-?\s*TOTAL|TOTAL)\b", re.I)


class UnsafeFile(Exception):
    pass


@dataclass
class SheetGrid:
    name: str
    values: list[list]                      # 0-based rows of cached values
    flags: dict[tuple[int, int], list[str]] = field(default_factory=dict)
    hidden_rows: set[int] = field(default_factory=set)
    hidden_cols: set[int] = field(default_factory=set)
    merged: list[tuple[int, int, int, int]] = field(default_factory=list)  # r1,c1,r2,c2 0-based inclusive
    formula_cells: int = 0
    formula_errors: int = 0
    missing_cached: int = 0
    state: str = "visible"


def check_container(path: Path) -> list[str]:
    ext = path.suffix.lower()
    warnings: list[str] = []
    if ext in (".xlsm", ".xlsb", ".xltm"):
        raise UnsafeFile(f"{ext} workbooks may contain macros and are refused. Save a copy as .xlsx (values only) and import that.")
    if ext == ".xls":
        raise UnsafeFile(".xls (legacy binary) is not supported safely in this build. Open in Excel and save as .xlsx, or export CSV.")
    if ext == ".csv":
        return warnings
    if ext not in (".xlsx", ".xltx"):
        raise UnsafeFile(f"Unsupported file type {ext}. Use .xlsx or .csv.")
    if not zipfile.is_zipfile(path):
        raise UnsafeFile("File is not a valid .xlsx container.")
    with zipfile.ZipFile(path) as z:
        total = 0
        for info in z.infolist():
            total += info.file_size
            n = info.filename.lower()
            if n.endswith("vbaproject.bin"):
                raise UnsafeFile("Workbook contains macro code and is refused. Save a copy as .xlsx (values only) and import that.")
            if "/activex/" in n:
                warnings.append("Workbook contains ActiveX form controls; they are ignored and never executed. Cell values only.")
            if info.compress_size and info.file_size / max(info.compress_size, 1) > MAX_RATIO and info.file_size > 10_000_000:
                raise UnsafeFile("Suspicious compression ratio (possible zip bomb).")
            if n.startswith("xl/externallinks/"):
                warnings.append("Workbook has external links; they are NOT followed. Cached values only.")
            if n.startswith("xl/connections") or n.startswith("xl/querytables"):
                warnings.append("Workbook declares data connections/queries; they are NOT refreshed or executed.")
        if total > MAX_UNCOMPRESSED:
            raise UnsafeFile("Workbook is too large when uncompressed.")
    return sorted(set(warnings))


def _cell_value(v):
    if isinstance(v, dt.datetime):
        return v.date().isoformat() if (v.hour, v.minute, v.second) == (0, 0, 0) else v.isoformat(sep=" ")
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, dt.time):
        return v.isoformat()
    return v


ERR_VALUES = ("#N/A", "#REF", "#VALUE", "#DIV", "#NAME", "#NUM", "#NULL", "#SPILL", "#CALC", "#GETTING_DATA")


def _sheet_layout(zf: zipfile.ZipFile, member: str) -> tuple[list, set, set]:
    """Merged ranges and hidden rows/columns read by streaming the sheet XML (no full DOM)."""
    import xml.etree.ElementTree as ET
    from openpyxl.utils.cell import range_boundaries
    merged, hrows, hcols = [], set(), set()
    with zf.open(member) as fh:
        for _, el in ET.iterparse(fh, events=("start",)):
            tag = el.tag.rsplit("}", 1)[-1]
            if tag == "row":
                if el.get("hidden") in ("1", "true") and el.get("r"):
                    hrows.add(int(el.get("r")) - 1)
            elif tag == "col":
                if el.get("hidden") in ("1", "true"):
                    lo, hi = int(el.get("min")), int(el.get("max"))
                    if hi - lo < 1000:  # a hidden range to column XFD is formatting, not data
                        hcols.update(range(lo - 1, hi))
            elif tag == "mergeCell" and el.get("ref"):
                c1, r1, c2, r2 = range_boundaries(el.get("ref"))
                merged.append((r1 - 1, c1 - 1, r2 - 1, c2 - 1))
            elif tag == "c":
                el.clear()
    return merged, hrows, hcols


_CACHE: dict = {}  # (path, size, mtime_ns) -> (grids, warnings); local memory only, 2 entries


def read_workbook(path: Path) -> tuple[list[SheetGrid], list[str]]:
    """Cached wrapper: profiling and committing the same upload parse it once."""
    path = Path(path)
    try:
        st = path.stat()
        key = (str(path.resolve()), st.st_size, st.st_mtime_ns)
    except OSError:
        key = None
    if key and key in _CACHE:
        return _CACHE[key]
    res = _read_workbook(path)
    if key:
        while len(_CACHE) >= 2:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = res
    return res


def _read_workbook(path: Path) -> tuple[list[SheetGrid], list[str]]:
    """Stream every sheet twice in read-only mode (cached values + formulas) and keep only the
    used extent. Formatting that stretches a sheet to 1M rows / 16k columns costs nothing."""
    path = Path(path)
    warnings = check_container(path)
    if path.suffix.lower() == ".csv":
        return [_read_csv(path)], warnings
    import openpyxl  # local import: only needed for xlsx

    wb_v = openpyxl.load_workbook(path, data_only=True, read_only=True, keep_links=False)
    wb_f = openpyxl.load_workbook(path, data_only=False, read_only=True, keep_links=False)
    zf = zipfile.ZipFile(path)
    grids = []
    try:
        for ws in wb_v.worksheets:
            if not hasattr(ws, "iter_rows"):
                continue  # chartsheets
            wf = wb_f[ws.title]
            g = SheetGrid(name=ws.title, values=[], state=getattr(ws, "sheet_state", "visible"))
            pending_empty = 0
            max_c = 0
            for ri, (rv, rf) in enumerate(zip(ws.iter_rows(), wf.iter_rows())):
                row, last = [], -1
                fmap = {}
                for cf in rf:
                    if getattr(cf, "column", None) is not None:
                        fmap[cf.column - 1] = cf
                for cell in rv:
                    col = getattr(cell, "column", None)
                    if col is None:
                        continue
                    ci = col - 1
                    while len(row) < ci:
                        row.append(None)
                    v = cell.value
                    fcell = fmap.get(ci)
                    if fcell is not None and (fcell.data_type == "f" or (isinstance(fcell.value, str) and fcell.value.startswith("="))):
                        g.formula_cells += 1
                        g.flags.setdefault((ri, ci), []).append("formula")
                        if v is None:
                            g.missing_cached += 1
                            g.flags[(ri, ci)].append("missing_cached_value")
                    if cell.data_type == "e" or (isinstance(v, str) and v.startswith("#") and v.rstrip("!?/0").upper() in ERR_VALUES):
                        g.formula_errors += 1
                        g.flags.setdefault((ri, ci), []).append("formula_error")
                    if isinstance(v, str) and is_scientific(v):
                        g.flags.setdefault((ri, ci), []).append("scientific_text")
                    v = _cell_value(v)
                    row.append(v)
                    if v is not None and v != "":
                        last = ci
                row = row[:last + 1]
                if not row:
                    pending_empty += 1  # only materialised if a later row has data
                    continue
                g.values.extend([] for _ in range(pending_empty))
                pending_empty = 0
                g.values.append(row)
                max_c = max(max_c, len(row))
            g.values = [r + [None] * (max_c - len(r)) for r in g.values]
            member = getattr(ws, "_worksheet_path", None)
            if member:
                try:
                    merged, hrows, hcols = _sheet_layout(zf, member.lstrip("/"))
                    n_rows = len(g.values)
                    g.merged = [m for m in merged if m[0] < n_rows]
                    g.hidden_rows = {r for r in hrows if r < n_rows}
                    g.hidden_cols = {c for c in hcols if c < max_c}
                except (KeyError, ValueError):
                    warnings.append(f"Layout (merged/hidden cells) of one sheet could not be read; values were read normally.")
            grids.append(g)
    finally:
        zf.close()
        wb_v.close()
        wb_f.close()
    return grids, warnings


def _read_csv(path: Path) -> SheetGrid:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [list(r) for r in csv.reader(io.StringIO(text), dialect)]
    w = max((len(r) for r in rows), default=0)
    g = SheetGrid(name="CSV data" if path.stem.startswith("upload_") else path.stem, values=[[(c if c != "" else None) for c in r] + [None] * (w - len(r)) for r in rows])
    for ri, r in enumerate(g.values):
        for ci, v in enumerate(r):
            if isinstance(v, str) and is_scientific(v):
                g.flags.setdefault((ri, ci), []).append("scientific_text")
    return g


# ---------------------------------------------------------------- profiling
def _nonempty(row) -> list[int]:
    return [i for i, v in enumerate(row) if v is not None and clean(v) != ""]


def _is_texty(v) -> bool:
    if not isinstance(v, str):
        return False
    t = clean(v)
    return bool(t) and not re.fullmatch(r"[\d,.\-/ ]+", t)


def detect_header(g: SheetGrid, synonym_tokens: set[str]) -> dict:
    """Score candidate header rows. Returns dict(header_row, depth, labels, score, title_text)."""
    best = None
    width = max((len(r) for r in g.values), default=0)
    for ri, row in enumerate(g.values[:HEADER_SCAN_ROWS]):
        ne = _nonempty(row)
        if len(ne) < 2:
            continue
        texty = sum(1 for i in ne if _is_texty(row[i]))
        hits = 0
        for i in ne:
            t = norm(row[i])
            if t in synonym_tokens or any(tok in synonym_tokens for tok in re.split(r"[ ./_\-()#:]+", t) if len(tok) > 1):
                hits += 1
        # data rows below should be denser than header's own text ratio
        below = g.values[ri + 1: ri + 6]
        below_density = sum(len(_nonempty(b)) for b in below) / max(len(below), 1)
        score = texty + 2.5 * hits + 0.3 * min(below_density, len(ne)) - (len(ne) - texty) * 1.5
        if texty / max(len(ne), 1) < 0.6:
            score -= 5
        if best is None or score > best[0]:
            best = (score, ri, hits)
    if best is None:
        return {"header_row": None, "depth": 0, "labels": [], "score": 0, "title_text": ""}
    _, hr, hits = best
    depth = 1
    labels = [clean(v) if v is not None else "" for v in (g.values[hr] + [None] * width)[:width]]
    # Two-row header: a parent row directly above with merged ranges spanning header columns
    if hr > 0:
        parents = [(r1, c1, r2, c2) for (r1, c1, r2, c2) in g.merged if r1 == hr - 1 and r2 == hr - 1 and c2 > c1]
        if parents:
            depth = 2
            prow = g.values[hr - 1]
            for (_, c1, _, c2) in parents:
                ptxt = clean(prow[c1]) if c1 < len(prow) and prow[c1] is not None else ""
                for c in range(c1, c2 + 1):
                    if c < len(labels) and ptxt:
                        labels[c] = f"{ptxt} | {labels[c]}" if labels[c] else ptxt
        # vertically merged header cells (r-1..r) keep their text in the parent row
        for (r1, c1, r2, c2) in g.merged:
            if r1 == hr - 1 and r2 == hr and c1 < len(labels) and not labels[c1]:
                labels[c1] = clean(g.values[hr - 1][c1])
    # unique, non-empty labels
    from openpyxl.utils import get_column_letter
    seen: dict[str, int] = {}
    out = []
    for i, lab in enumerate(labels):
        lab = lab or f"Column_{get_column_letter(i + 1)}"
        key = norm(lab)
        if key in seen:
            seen[key] += 1
            lab = f"{lab}__{seen[key]}"
        else:
            seen[key] = 1
        out.append(lab)
    title_rows = g.values[: hr - (depth - 1)]
    title_text = " | ".join(clean(v) for r in title_rows for v in r if v is not None and clean(v))
    return {"header_row": hr, "depth": depth, "labels": out, "score": round(best[0], 2), "synonym_hits": hits,
            "title_text": title_text[:500]}


def classify_rows(g: SheetGrid, header: dict) -> list[dict]:
    """Classify every row below the header. Nothing is dropped silently: each row gets a kind."""
    hr = header["header_row"]
    labels = header["labels"]
    hdr_norm = [norm(l.split(" | ")[-1].split("__")[0]) for l in labels]
    merged_lookup: dict[tuple[int, int], tuple[int, int]] = {}
    for (r1, c1, r2, c2) in g.merged:
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                if (r, c) != (r1, c1):
                    merged_lookup[(r, c)] = (r1, c1)
    out = []
    width = len(labels)
    data_rows_seen = 0
    for ri in range(hr + 1, len(g.values)):
        row = (g.values[ri] + [None] * width)[:width]
        ne = _nonempty(row)
        raw = {labels[i]: row[i] for i in ne}
        meta: dict[str, list[str]] = {}
        for i in range(width):
            f = list(g.flags.get((ri, i), []))
            if (ri, i) in merged_lookup:
                r0, c0 = merged_lookup[(ri, i)]
                f.append(f"merged_from:R{r0 + 1}C{c0 + 1}")
            if i in g.hidden_cols:
                f.append("hidden_column")
            if f:
                meta[labels[i]] = f
        kind, reason = "data", None
        if not ne:
            merged_only = any(k for k in meta if any(x.startswith("merged_from") for x in meta[k]))
            kind, reason = "blank", "merged continuation (all cells blank)" if merged_only else "empty row"
        else:
            cell_norm = [norm(row[i]) for i in ne]
            same = sum(1 for i in ne if norm(row[i]) == hdr_norm[i])
            if same >= max(2, 0.6 * len(ne)):
                kind, reason = "repeated_header", f"{same} cells equal header labels"
            elif any(TOTAL_RE.search(str(row[i])) for i in ne if isinstance(row[i], str)) and len(ne) <= max(3, 0.6 * width):
                kind, reason = "subtotal", "contains TOTAL label with sparse fields"
            elif len(ne) == 1 and isinstance(row[ne[0]], str) and data_rows_seen and len(clean(row[ne[0]])) > 25:
                kind, reason = "note", "single long text cell (note/footer)"
            elif len(ne) == 1 and ne[0] == 0 and isinstance(row[0], str) and not data_rows_seen:
                kind, reason = "note", "section label before data"
            del cell_norm
        if kind == "data":
            data_rows_seen += 1
        out.append({"row_num": ri + 1, "kind": kind, "reason": reason, "hidden": int(ri in g.hidden_rows),
                    "raw": raw, "meta": meta})
    # trailing notes (e.g. 'Prepared by') after the last data row
    return out
