"""Stage -> validate -> commit imports. Atomic, idempotent (SHA-256), reversible (rollback flag).

The original bytes are copied read-only to private_data/originals/<sha256>.<ext>.
Source exports are never modified.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

from .. import db, paths
from ..domain.text import clean, date_from_text, parse_date
from . import mapping as mp
from .reader import UnsafeFile, classify_rows, detect_header, read_workbook


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _json_default(o):
    return str(o)


def profile_file(path: Path, con=None, role_hint: str | None = None, original_name: str | None = None) -> dict:
    """Read + profile a workbook without writing anything. Output stays local (UI only)."""
    path = Path(path)
    syn = mp.all_synonym_tokens()
    grids, warnings = read_workbook(path)
    sheets = []
    for g in grids:
        if not g.values or not any(any(v is not None for v in r) for r in g.values):
            sheets.append({"sheet": g.name, "empty": True})
            continue
        hdr = detect_header(g, syn)
        if hdr["header_row"] is None:
            sheets.append({"sheet": g.name, "empty": False, "error": "No header row detected"})
            continue
        rows = classify_rows(g, hdr)
        data = [r for r in rows if r["kind"] == "data"]
        fit = mp.role_fit(hdr["labels"])
        role = role_hint or max(fit, key=fit.get)
        sig = mp.signature(hdr["labels"])
        sugg = mp.suggest_mapping(role, hdr["labels"], [r["raw"] for r in data[:200]])
        saved, drift = {}, None
        if con is not None:
            for r in con.execute("SELECT source_column, target_field, options_json, status FROM field_mapping WHERE role=? AND signature=?", (role, sig)):
                saved[r["source_column"]] = {"target": r["target_field"], "options": json.loads(r["options_json"] or "{}"),
                                             "status": r["status"], "method": "saved_mapping"}
            if not saved:
                prev = con.execute("SELECT DISTINCT signature FROM field_mapping WHERE role=?", (role,)).fetchall()
                if prev:
                    drift = "Column layout differs from previously confirmed mapping(s) for this role: review mapping (schema drift)."
        col_stats = []
        for lab in hdr["labels"]:
            vals = [r["raw"].get(lab) for r in data]
            filled = [v for v in vals if v is not None and clean(v) != ""]
            col_stats.append({"column": lab, "filled": len(filled), "missing": len(vals) - len(filled),
                              "distinct": len({clean(v) for v in filled}),
                              "examples": [clean(v)[:40] for v in list(dict.fromkeys(filled))[:3]],
                              "hidden": any("hidden_column" in r["meta"].get(lab, []) for r in data[:1]),
                              "merged_cells": sum(1 for r in rows if any(x.startswith("merged_from") for x in r["meta"].get(lab, [])))})
        kinds = {}
        for r in rows:
            kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
        sheets.append({
            "sheet": g.name, "state": g.state, "empty": False, "header_row": hdr["header_row"] + 1,
            "header_depth": hdr["depth"], "labels": hdr["labels"], "title_text": hdr["title_text"],
            "row_kinds": kinds, "data_rows": len(data), "hidden_rows": len(g.hidden_rows),
            "hidden_cols": sorted(g.hidden_cols), "merged_ranges": len(g.merged),
            "formula_cells": g.formula_cells, "formula_errors": g.formula_errors, "missing_cached": g.missing_cached,
            "role_fit": fit, "suggested_role": role, "signature": sig,
            "mapping": {lab: (saved.get(lab) or sugg[lab]) for lab in hdr["labels"]},
            "schema_drift": drift, "columns": col_stats,
            "excluded_examples": [{"row": r["row_num"], "kind": r["kind"], "reason": r["reason"]} for r in rows if r["kind"] != "data"][:50],
            "preview": [{"row": r["row_num"], **{k: (str(v) if v is not None else "") for k, v in r["raw"].items()}} for r in data[:15]],
        })
    as_of = date_from_text(Path(original_name).stem if original_name else path.stem)
    as_of_src = "filename" if as_of else None
    if not as_of:
        for s in sheets:
            if s.get("title_text"):
                d = date_from_text(s["title_text"])
                if d:
                    as_of, as_of_src = d, "sheet_title"
                    break
    return {"file_name": path.name, "size_bytes": path.stat().st_size, "sha256": sha256_file(path),
            "warnings": warnings, "sheets": sheets, "detected_as_of": as_of, "as_of_source": as_of_src}


def commit_import(con, path: Path, role: str, sheet_names: list[str] | None = None,
                  mapping_overrides: dict | None = None, as_of: str | None = None,
                  snapshot_kind: str = "full_snapshot", original_name: str | None = None) -> dict:
    """mapping_overrides: {sheet: {label: {"target": field|None, "options": {...}}}}"""
    path = Path(path)
    if role not in mp.DICTIONARY:
        raise ValueError(f"Unknown role {role}")
    paths.ensure_private_dirs()
    sha = sha256_file(path)
    existing = con.execute("SELECT batch_id FROM import_batch WHERE role=? AND sha256=? AND status='committed'", (role, sha)).fetchone()
    if existing:
        return {"status": "duplicate", "batch_id": existing[0],
                "message": "This exact file is already imported for this role; nothing changed (idempotent)."}
    prof = profile_file(path, con, role_hint=role, original_name=original_name)
    usable = [s for s in prof["sheets"] if not s.get("empty") and not s.get("error")]
    if sheet_names:
        usable = [s for s in usable if s["sheet"] in sheet_names]
    if not usable:
        raise UnsafeFile("No usable sheet with a detectable header was found.")
    as_of_src = "user" if as_of else prof["detected_as_of"] and prof["as_of_source"]
    if as_of:
        iso, _ = parse_date(as_of)
        as_of = iso
    as_of = as_of or prof["detected_as_of"]
    if not as_of:
        as_of, as_of_src = db.now()[:10], "import_time"
    ext = path.suffix.lower()
    stored = paths.ORIGINALS_DIR / f"{sha}{ext}"
    if not stored.exists():
        shutil.copyfile(path, stored)
        try:
            os.chmod(stored, 0o400)
        except OSError:
            pass
    grids = {g.name: g for g in read_workbook(path)[0]}
    syn = mp.all_synonym_tokens()
    counts = {}
    with db.transaction(con):
        cur = con.execute(
            "INSERT INTO import_batch(role,file_name,sha256,size_bytes,stored_path,imported_at,parser_version,status,as_of_date,as_of_source,snapshot_kind,sheets_used,profile_json)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (role, original_name or path.name, sha, path.stat().st_size, str(stored), db.now(), paths.PARSER_VERSION, "committed",
             as_of, as_of_src, snapshot_kind, json.dumps([s["sheet"] for s in usable]),
             json.dumps({"warnings": prof["warnings"], "sheets": [{k: v for k, v in s.items() if k not in ("preview", "columns")} for s in usable]}, default=_json_default)))
        bid = cur.lastrowid
        for s in usable:
            g = grids[s["sheet"]]
            hdr = detect_header(g, syn)
            rows = classify_rows(g, hdr)
            over = (mapping_overrides or {}).get(s["sheet"], {})
            for lab in hdr["labels"]:
                m = over.get(lab) or s["mapping"].get(lab) or {}
                con.execute(
                    "INSERT INTO field_mapping(role,signature,source_column,target_field,options_json,status,method,updated_at) VALUES (?,?,?,?,?,?,?,?)"
                    " ON CONFLICT(role,signature,source_column) DO UPDATE SET target_field=excluded.target_field, options_json=excluded.options_json, status=excluded.status, method=excluded.method, updated_at=excluded.updated_at",
                    (role, s["signature"], lab, m.get("target"), json.dumps(m.get("options") or {}), "confirmed",
                     m.get("method", "user"), db.now()))
            kinds = {}
            for r in rows:
                kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
                con.execute("INSERT INTO source_row(batch_id,sheet_name,row_num,kind,reason,hidden,raw_json,meta_json) VALUES (?,?,?,?,?,?,?,?)",
                            (bid, s["sheet"], r["row_num"], r["kind"], r["reason"], r["hidden"],
                             json.dumps(r["raw"], default=_json_default, ensure_ascii=False),
                             json.dumps(r["meta"], ensure_ascii=False) if r["meta"] else None))
                for col, flags in r["meta"].items():
                    for fl in flags:
                        if fl in ("formula_error", "missing_cached_value", "scientific_text") and r["kind"] == "data":
                            con.execute("INSERT INTO data_quality_issue(phase,batch_id,sheet_name,row_num,column_name,severity,code,message) VALUES ('import',?,?,?,?,?,?,?)",
                                        (bid, s["sheet"], r["row_num"], col, "warning", fl, f"{fl.replace('_', ' ')} in source cell"))
            con.execute("INSERT INTO source_sheet VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (bid, s["sheet"], hdr["header_row"] + 1, hdr["depth"], hdr["header_row"] + 2, len(g.values),
                         len(g.values), kinds.get("data", 0), sum(v for k, v in kinds.items() if k != "data"),
                         len(g.hidden_rows), json.dumps(sorted(g.hidden_cols)), len(g.merged), g.formula_cells,
                         g.formula_errors, g.missing_cached, json.dumps(hdr["labels"], ensure_ascii=False), hdr["title_text"]))
            counts[s["sheet"]] = kinds
        if as_of_src == "import_time":
            con.execute("INSERT INTO data_quality_issue(phase,batch_id,severity,code,message) VALUES ('import',?,?,?,?)",
                        (bid, "warning", "as_of_unknown", "No report date found in filename or sheet title; import date used as snapshot date. Set it in Import history if different."))
        db.audit(con, "import_committed", batch_id=bid, role=role, sha256=sha, rows=counts, as_of=as_of)
    return {"status": "committed", "batch_id": bid, "rows": counts, "as_of": as_of, "as_of_source": as_of_src}


def rollback_batch(con, batch_id: int, reason: str = "") -> None:
    with db.transaction(con):
        con.execute("UPDATE import_batch SET status='rolled_back', notes=COALESCE(notes,'')||? WHERE batch_id=?",
                    (f" rolled back {db.now()}: {reason}", batch_id))
        db.audit(con, "import_rolled_back", batch_id=batch_id, reason=reason)


def restore_batch(con, batch_id: int) -> None:
    row = con.execute("SELECT role, sha256 FROM import_batch WHERE batch_id=?", (batch_id,)).fetchone()
    clash = con.execute("SELECT 1 FROM import_batch WHERE role=? AND sha256=? AND status='committed'", (row[0], row[1])).fetchone()
    if clash:
        raise ValueError("Another committed batch already holds this file.")
    with db.transaction(con):
        con.execute("UPDATE import_batch SET status='committed' WHERE batch_id=?", (batch_id,))
        db.audit(con, "import_restored", batch_id=batch_id)


def set_batch_as_of(con, batch_id: int, as_of: str) -> None:
    iso, prob = parse_date(as_of)
    if not iso:
        raise ValueError(f"Invalid date: {as_of}")
    with db.transaction(con):
        con.execute("UPDATE import_batch SET as_of_date=?, as_of_source='user' WHERE batch_id=?", (iso, batch_id))
        db.audit(con, "batch_as_of_changed", batch_id=batch_id, as_of=iso)
