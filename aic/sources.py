"""Data Source Management: the three primary sources (PO, DO, master asset register).

* Each source has its own upload slot; the role is fixed by the slot, never guessed.
* Reference template per source: the layout (header signatures) of the first accepted file.
  Later files with the same layout reuse the confirmed mapping automatically; a different
  layout is reported before analysis.
* Versions: a new upload becomes the current data. Earlier uploads are kept as older versions
  (status 'superseded', restorable) and a frozen version snapshot is stored for comparison.
  - PO / DO: the new file replaces earlier ones (registers are cumulative exports).
  - Master asset: an earlier-dated file stays as a dated history snapshot; a file for the same
    or an earlier report date replaces the version it overlaps.
* Version snapshots feed the Total Assets comparison and the month-wise view.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict

from . import db
from .domain.text import compact
from .ingestion import importer
from .reconciliation import assetlink

ROLES = {
    "po": {"label": "Purchase Order file", "short": "PO", "question": "What has been ordered, and what remains outstanding?"},
    "do": {"label": "Delivery Order file", "short": "DO", "question": "What has progressed towards dispatch, delivery and deployment?"},
    "asset": {"label": "Master Asset file", "short": "Master asset", "question": "What equipment do we have, where is it, and what is its status?"},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS source_version (
  batch_id INTEGER PRIMARY KEY, role TEXT NOT NULL, file_name TEXT, as_of TEXT, imported_at TEXT,
  captured_at TEXT NOT NULL, totals_json TEXT NOT NULL, items_json TEXT NOT NULL
);
"""


def ensure(con):
    con.executescript(SCHEMA)


# ------------------------------------------------------------------ staging (before analysis)
def stage_summary(prof: dict, role: str, con) -> dict:
    """Compact, explainable summary of an uploaded file for one fixed role."""
    sheets = []
    for s in prof["sheets"]:
        if s.get("empty") or s.get("error"):
            sheets.append({"sheet": s["sheet"], "usable": False, "reason": s.get("error") or "empty"})
            continue
        fit = (s.get("role_fit") or {}).get(role) or 0
        recognised = sorted({m["target"] for m in (s.get("mapping") or {}).values() if m.get("target")})
        sheets.append({"sheet": s["sheet"], "usable": True, "state": s.get("state"), "data_rows": s.get("data_rows") or 0,
                       "fit": fit, "suggested_role": s.get("suggested_role"), "recognised": recognised,
                       "signature": s.get("signature"), "schema_drift": s.get("schema_drift")})
    usable = [x for x in sheets if x["usable"]]
    tpl = template(con, role)
    if tpl:
        default = [x["sheet"] for x in usable if x["signature"] in tpl["signatures"]]
    else:
        default = []
    if not default:
        default = [x["sheet"] for x in usable if x["suggested_role"] == role and x["fit"] >= 8]
    if not default and usable:
        default = [max(usable, key=lambda x: x["fit"])["sheet"]] if max(x["fit"] for x in usable) > 0 else []
    for x in usable:
        x["selected"] = x["sheet"] in default
    sel = [x for x in usable if x["selected"]]
    tmatch = None
    if tpl:
        sigs = {x["signature"] for x in sel}
        tmatch = {"template_file": tpl["file_name"], "matches": bool(sigs) and sigs <= set(tpl["signatures"]),
                  "unknown_layouts": sum(1 for x in sel if x["signature"] not in tpl["signatures"])}
    issues = []
    if not sel:
        issues.append("No worksheet looks like this source - check you dropped the right file, or select sheets manually.")
    fits = {x["sheet"]: (next((s.get("role_fit") or {} for s in prof["sheets"] if s["sheet"] == x["sheet"]), {})) for x in sel}
    better = Counter()
    for x in sel:
        f = fits[x["sheet"]]
        alt = max(((r, v or 0) for r, v in f.items() if r != role and r in ROLES), key=lambda t: t[1], default=(None, 0))
        if alt[0] and alt[1] >= (f.get(role) or 0) + 2:
            better[alt[0]] += 1
    if sel and better and sum(better.values()) == len(sel):
        issues.append(f"This file looks more like the {ROLES[better.most_common(1)[0][0]]['label']} - check it was dropped in the right place.")
    key_fields = {"po": ("po_no",), "do": ("do_no", "po_no"), "asset": ("asset_id", "serial_no", "site")}[role]
    missing_keys = [f for f in key_fields if not any(f in x["recognised"] for x in sel)]
    return {
        "file_name": prof.get("file_name"), "size_bytes": prof.get("size_bytes"), "sha256": prof.get("sha256"),
        "sheets": sheets, "records": sum(x["data_rows"] for x in sel), "reporting_date": prof.get("detected_as_of"),
        "reporting_source": prof.get("as_of_source"), "warnings": prof.get("warnings") or [], "issues": issues,
        "missing_key_fields": missing_keys, "template": tmatch,
        "validation": "error" if not sel else ("review" if issues or missing_keys or (tmatch and not tmatch["matches"]) else "ok"),
    }


# ------------------------------------------------------------------ templates
def template(con, role) -> dict | None:
    v = db.get_state(con, f"template_{role}", None)
    return json.loads(v) if v else None


def set_template(con, role, batch_id: int | None = None) -> dict:
    if batch_id is None:
        r = con.execute("SELECT batch_id FROM import_batch WHERE role=? AND status='committed' ORDER BY batch_id DESC LIMIT 1", (role,)).fetchone()
        if not r:
            raise ValueError("No current file for this source")
        batch_id = r[0]
    b = con.execute("SELECT file_name FROM import_batch WHERE batch_id=?", (batch_id,)).fetchone()
    prof = json.loads(con.execute("SELECT profile_json FROM import_batch WHERE batch_id=?", (batch_id,)).fetchone()[0] or "{}")
    sigs = sorted({s.get("signature") for s in prof.get("sheets", []) if s.get("signature")})
    tpl = {"batch_id": batch_id, "file_name": b[0], "signatures": sigs, "set_at": db.now()}
    with db.transaction(con):
        db.set_state(con, f"template_{role}", json.dumps(tpl))
        db.audit(con, "source_template_set", role=role, batch_id=batch_id)
    return tpl


# ------------------------------------------------------------------ analyse / versions
def commit_staged(con, item: dict, uploads: dict) -> dict:
    """Commit one staged file and apply the version rule for its source. No rebuild here."""
    role = item["role"]
    if role not in ROLES:
        raise ValueError("Unknown source")
    u = uploads.get(item["token"])
    if not u:
        raise ValueError(f"{ROLES[role]['label']}: upload expired - select the file again")
    prev = db.rows(con, "SELECT batch_id, as_of_date FROM import_batch WHERE role=? AND status='committed'", (role,))
    res = importer.commit_import(con, u["path"], role, item.get("sheets") or None, item.get("mapping") or None,
                                 item.get("as_of") or None, "full_snapshot", original_name=u["name"])
    res["role"] = role
    if res["status"] != "committed":
        return res
    new_as_of = res["as_of"]
    replaced = [p["batch_id"] for p in prev if role in ("po", "do") or (p["as_of_date"] or "") >= (new_as_of or "")]
    with db.transaction(con):
        for bid in replaced:
            con.execute("UPDATE import_batch SET status='superseded', notes=COALESCE(notes,'')||? WHERE batch_id=?",
                        (f" superseded by batch {res['batch_id']} on {db.now()}", bid))
        db.audit(con, "source_version_replaced", role=role, new_batch=res["batch_id"], superseded=replaced)
    res["superseded"] = replaced
    res["kept_as_history"] = [p["batch_id"] for p in prev if p["batch_id"] not in replaced]
    if not template(con, role):
        res["template"] = set_template(con, role, res["batch_id"])
    return res


def remove(con, role: str, reason: str) -> list[int]:
    ids = [r[0] for r in con.execute("SELECT batch_id FROM import_batch WHERE role=? AND status='committed'", (role,))]
    for bid in ids:
        importer.rollback_batch(con, bid, reason or "removed from Data Sources")
    return ids


def restore_version(con, batch_id: int) -> dict:
    row = con.execute("SELECT role FROM import_batch WHERE batch_id=?", (batch_id,)).fetchone()
    if not row:
        raise ValueError("Unknown version")
    role = row[0]
    with db.transaction(con):
        cur = [r[0] for r in con.execute("SELECT batch_id FROM import_batch WHERE role=? AND status='committed'", (role,))]
        if role in ("po", "do"):
            for bid in cur:
                con.execute("UPDATE import_batch SET status='superseded', notes=COALESCE(notes,'')||? WHERE batch_id=?",
                            (f" superseded by restore of batch {batch_id} on {db.now()}", bid))
    importer.restore_batch(con, batch_id)
    return {"role": role, "restored": batch_id}


def capture_versions(con, analytics) -> int:
    """Freeze a snapshot of every committed batch (once rebuilt). Superseded batches keep their last snapshot.
    Also sets the reference template for a source that has data but no template yet."""
    ensure(con)
    for role in ROLES:
        if not template(con, role) and con.execute("SELECT 1 FROM import_batch WHERE role=? AND status='committed'", (role,)).fetchone():
            set_template(con, role)
    uf = analytics.uf
    site_name = {r[0]: r[1] for r in con.execute("SELECT site_key, display_name FROM site")}
    n = 0
    with db.transaction(con):
        for b in db.rows(con, "SELECT batch_id, role, file_name, as_of_date, imported_at FROM import_batch WHERE status='committed'"):
            if b["role"] == "asset":
                items = {}
                seen_fp = Counter()
                for o in db.rows(con, "SELECT * FROM asset_obs WHERE batch_id=? ORDER BY row_id", (b["batch_id"],)):
                    weak = o["identity_class"] in ("unresolved", "group_quantity") or not o["identity_key"]
                    if weak:
                        # rows without an identifier: equipment + site fingerprint, numbered per occurrence,
                        # so the same row in a later file compares as the same record
                        fp = "|".join(compact(x or "") for x in (o["type_canonical"] or o["type_raw"], o["make_canonical"] or o["make_raw"], o["model"] or o["model_raw"], o["site_key"], o["department"]))
                        seen_fp[fp] += 1
                        k = f"FP:{fp}#{seen_fp[fp]}"
                    else:
                        k = uf.find(o["identity_key"])
                    items[k] = {"k": k, "id": o["asset_id"] or o["serial_no"] or o["chassis_no"] or "", "type": o["type_canonical"] or o["type_raw"] or "",
                                "make": o["make_canonical"] or o["make_raw"] or "", "model": o["model"] or o["model_raw"] or "",
                                "dept": o["department"] or "Unknown department", "site": site_name.get(o["site_key"], o["site_key"]) or "", "status": o["status_raw"] or "",
                                "verified": not weak}
                items = list(items.values())
                totals = {"assets": len(items), "with_site": sum(1 for i in items if i["site"])}
            elif b["role"] == "po":
                items = [{"k": p["po_line_key"], "po": p["po_no"] or "", "line": p["po_line_no"] or "", "type": p["type_canonical"] or "", "make": p["make_canonical"] or "",
                          "model": p["model"] or "", "qty": p["qty"], "vendor": p["vendor"] or "", "date": p["po_date"] or "", "dept": p["department"] or ""}
                         for p in db.rows(con, "SELECT * FROM po_line WHERE batch_id=? AND COALESCE(is_cancelled,0)=0", (b["batch_id"],))]
                totals = {"lines": len(items), "pos": len({i["po"] for i in items if i["po"]}), "qty": sum(i["qty"] or 0 for i in items)}
            elif b["role"] == "do":
                items = [{"k": d["do_line_key"], "do": d["do_no"] or "", "po": d["po_no"] or "", "type": d["type_canonical"] or "", "make": d["make_canonical"] or "",
                          "model": d["model"] or "", "qty": d["qty_issued"], "dispatched": d["qty_dispatched"], "received": d["qty_received"],
                          "date": d["do_date"] or "", "site": site_name.get(d["to_site_key"], d["to_site_key"]) or ""}
                         for d in db.rows(con, "SELECT * FROM do_line WHERE batch_id=?", (b["batch_id"],))]
                totals = {"lines": len(items), "dos": len({i["do"] for i in items if i["do"]}), "qty": sum(i["qty"] or 0 for i in items)}
            else:
                continue
            con.execute("INSERT OR REPLACE INTO source_version VALUES (?,?,?,?,?,?,?,?)",
                        (b["batch_id"], b["role"], b["file_name"], b["as_of_date"], b["imported_at"], db.now(), json.dumps(totals), json.dumps(items)))
            n += 1
    return n


# ------------------------------------------------------------------ status for the panel
def _n(con, q, args=()):
    r = con.execute(q, args).fetchone()
    return r[0] if r else None


def measures(con, ops_kpis: dict | None = None) -> dict:
    """Separate measures - never one flattened total."""
    def qsum(col, table, where="1=1"):
        cnt = _n(con, f"SELECT COUNT({col}) FROM {table} WHERE {where}")
        return _n(con, f"SELECT SUM({col}) FROM {table} WHERE {where}") if cnt else None
    k = ops_kpis or {}
    return {
        "purchase_orders": _n(con, "SELECT COUNT(DISTINCT po_no) FROM po_line WHERE po_no IS NOT NULL"),
        "po_lines": _n(con, "SELECT COUNT(*) FROM po_line"),
        "po_lines_unnumbered": _n(con, "SELECT COUNT(*) FROM po_line WHERE po_no IS NULL"),
        "ordered_qty": qsum("qty", "po_line", "COALESCE(is_cancelled,0)=0"),
        "delivery_orders": _n(con, "SELECT COUNT(DISTINCT do_no) FROM do_line WHERE do_no IS NOT NULL"),
        "do_lines": _n(con, "SELECT COUNT(*) FROM do_line"),
        "issued_qty": qsum("qty_issued", "do_line"),
        "dispatched_qty": qsum("qty_dispatched", "do_line"),
        "received_qty": qsum("qty_received", "do_line"),
        "register_assets": len({r[0] for r in con.execute("SELECT identity_key FROM asset_obs")}),
        "planned_records": k.get("planned"),
        "verified_physical": k.get("physical"),
        "old_records": k.get("old"),
    }


def status(con, ops_kpis: dict | None = None) -> dict:
    ensure(con)
    out = {}
    for role, info in ROLES.items():
        cur = db.rows(con, "SELECT * FROM import_batch WHERE role=? AND status='committed' ORDER BY as_of_date DESC, batch_id DESC", (role,))
        history = []
        if role == "asset" and cur:
            top = cur[0]["as_of_date"]
            history = [b for b in cur if b["as_of_date"] != top]
            cur = [b for b in cur if b["as_of_date"] == top]
        versions = db.rows(con, "SELECT batch_id, file_name, size_bytes, as_of_date, imported_at, status FROM import_batch WHERE role=? AND status IN ('committed','superseded') ORDER BY imported_at DESC, batch_id DESC", (role,))
        ids = [b["batch_id"] for b in cur]
        dq = {}
        sheets = []
        if ids:
            ph = ",".join("?" * len(ids))
            dq = {r[0]: r[1] for r in con.execute(f"SELECT severity, COUNT(*) FROM data_quality_issue WHERE batch_id IN ({ph}) GROUP BY severity", ids)}
            sheets = db.rows(con, f"SELECT batch_id, sheet_name, data_rows, excluded_rows FROM source_sheet WHERE batch_id IN ({ph})", ids)
            top = db.rows(con, f"SELECT code, COUNT(*) n FROM data_quality_issue WHERE batch_id IN ({ph}) AND severity!='info' GROUP BY code ORDER BY n DESC LIMIT 4", ids)
        else:
            top = []
        if role == "po":
            period = con.execute("SELECT MIN(po_date), MAX(po_date) FROM po_line").fetchone()
        elif role == "do":
            period = con.execute("SELECT MIN(do_date), MAX(do_date) FROM do_line").fetchone()
        else:
            period = (cur[-1]["as_of_date"], cur[0]["as_of_date"]) if cur else (None, None)
        tpl = template(con, role)
        out[role] = {
            **info, "current": [{"batch_id": b["batch_id"], "file_name": b["file_name"], "size_bytes": b["size_bytes"], "as_of": b["as_of_date"],
                                  "as_of_source": b["as_of_source"], "imported_at": b["imported_at"]} for b in cur],
            "versions": versions, "sheets": sheets, "records": sum(s["data_rows"] or 0 for s in sheets),
            "excluded_rows": sum(s["excluded_rows"] or 0 for s in sheets),
            "period": {"from": period[0], "to": period[1]} if period and period[0] else None,
            "dq": {"errors": dq.get("error", 0), "warnings": dq.get("warning", 0), "info": dq.get("info", 0), "top": top},
            "template": tpl and {"file_name": tpl["file_name"], "set_at": tpl["set_at"], "batch_id": tpl["batch_id"]},
            "last_import": cur[0]["imported_at"] if cur else None,
            "history_snapshots": len(history),
        }
    podo = {r[0]: r[1] for r in con.execute("SELECT link_class, COUNT(*) FROM po_do_link GROUP BY link_class")}
    al = assetlink.summary(con)
    open_links = _n(con, "SELECT COUNT(*) FROM op_link_candidate WHERE status='open'")
    return {"sources": out, "measures": measures(con, ops_kpis),
            "reconciliation": {"po_do": podo, "do_asset": al["do"], "asset_po": al["po"], "open_link_reviews": open_links},
            "last_analysis": db.get_state(con, "sources_last_analysis", None)}


# ------------------------------------------------------------------ Total Assets (version comparison)
def _versions(con, role):
    ensure(con)
    return db.rows(con, """SELECT v.*, b.status FROM source_version v JOIN import_batch b USING(batch_id)
                           WHERE v.role=? AND b.status IN ('committed','superseded') ORDER BY v.as_of, v.imported_at, v.batch_id""", (role,))


def _merge(vs):
    items = {}
    for v in vs:
        for i in json.loads(v["items_json"]):
            items[i["k"]] = i
    return items


def _current_and_previous(con, role):
    vs = _versions(con, role)
    cur = [v for v in vs if v["status"] == "committed"]
    if role == "asset" and cur:
        top = max(v["as_of"] or "" for v in cur)
        cur = [v for v in cur if (v["as_of"] or "") == top]
    cur_ids = {v["batch_id"] for v in cur}
    older = [v for v in vs if v["batch_id"] not in cur_ids and ((v["as_of"] or "", v["imported_at"] or "") <= max(((c["as_of"] or "", c["imported_at"] or "") for c in cur), default=("~", "~")))]
    prev = []
    if older:
        last = older[-1]
        prev = [v for v in older if (v["as_of"], v["imported_at"][:16] if v["imported_at"] else "") == (last["as_of"], last["imported_at"][:16] if last["imported_at"] else "")] if role == "asset" else [last]
    return cur, prev, vs


def _bd(items, key):
    c = Counter((i.get(key) or "—") for i in items)
    return c


def total_assets(con) -> dict:
    cur, prev, vs = _current_and_previous(con, "asset")
    ci, pi = _merge(cur), _merge(prev)
    new = [ci[k] for k in ci if k not in pi] if prev else []
    gone = [pi[k] for k in pi if k not in ci]
    moved = [{**ci[k], "from_site": pi[k]["site"]} for k in ci if k in pi and (ci[k]["site"] or "") != (pi[k]["site"] or "")]
    restat = [{**ci[k], "from_status": pi[k]["status"]} for k in ci if k in pi and (ci[k]["status"] or "") != (pi[k]["status"] or "")]
    ever = _merge(vs)
    old_only = [ever[k] for k in ever if k not in ci]

    def table(key):
        a, b = _bd(ci.values(), key), _bd(pi.values(), key)
        rows = [{"label": k, "current": a.get(k, 0), "previous": b.get(k, 0) if prev else None, "change": (a.get(k, 0) - b.get(k, 0)) if prev else None}
                for k in sorted(set(a) | set(b), key=lambda x: -(a.get(x, 0)))]
        return rows
    vers = []
    for v in vs:
        t = json.loads(v["totals_json"])
        vers.append({"batch_id": v["batch_id"], "file_name": v["file_name"], "as_of": v["as_of"], "imported_at": v["imported_at"],
                     "status": "current" if v in cur else ("previous" if v in prev else ("history" if v["status"] == "committed" else "old version")), "assets": t.get("assets")})

    def side(role):
        c, p, _ = _current_and_previous(con, role)
        ct = [json.loads(v["totals_json"]) for v in c]
        pt = [json.loads(v["totals_json"]) for v in p]
        agg = lambda ts: {k: sum((t.get(k) or 0) for t in ts) for k in (ts[0] if ts else {})} if ts else None
        return {"current": agg(ct), "previous": agg(pt), "current_file": ", ".join(v["file_name"] for v in c), "previous_file": ", ".join(v["file_name"] for v in p)}
    return {
        "current": {"files": [v["file_name"] for v in cur], "as_of": cur[0]["as_of"] if cur else None, "total": len(ci),
                    "verified": sum(1 for i in ci.values() if i.get("verified")), "with_site": sum(1 for i in ci.values() if i["site"])},
        "previous": {"files": [v["file_name"] for v in prev], "as_of": prev[0]["as_of"] if prev else None, "total": len(pi)} if prev else None,
        "new": new, "no_longer_listed": gone, "site_changed": moved, "status_changed": restat, "old_records": old_only,
        "by_department": table("dept"), "by_type": table("type"), "by_site": table("site"),
        "versions": vers, "po": side("po"), "do": side("do"),
    }


# ------------------------------------------------------------------ month-wise
def monthwise(con) -> dict:
    vs = _versions(con, "asset")
    by_month = defaultdict(list)
    for v in vs:
        if v["as_of"]:
            by_month[v["as_of"][:7]].append(v)
    months = set(by_month)
    po = {r[0]: (r[1], r[2], r[3]) for r in con.execute("SELECT substr(po_date,1,7), COUNT(*), COUNT(DISTINCT po_no), SUM(qty) FROM po_line WHERE po_date IS NOT NULL GROUP BY 1")}
    do = {r[0]: (r[1], r[2], r[3], r[4]) for r in con.execute("SELECT substr(do_date,1,7), COUNT(*), SUM(qty_issued), SUM(qty_dispatched), SUM(qty_received) FROM do_line WHERE do_date IS NOT NULL GROUP BY 1")}
    added = {r[0]: (r[1], r[2]) for r in con.execute("""SELECT substr(COALESCE(e.effective_at, e.at),1,7), COUNT(*), SUM(a.origin='manual')
                                                         FROM op_event e JOIN op_asset a USING(asset_id) WHERE e.category='create' GROUP BY 1""")}
    months |= set(po) | set(do) | set(added)
    months = sorted(m for m in months if m and len(m) == 7 and m[4] == "-")
    rows, prev_items = [], None
    pivot_d, pivot_t = defaultdict(dict), defaultdict(dict)
    for m in months:
        snap = None
        if by_month.get(m):
            latest = max(v["as_of"] for v in by_month[m])
            snap = [v for v in by_month[m] if v["as_of"] == latest and v["status"] == "committed"] or [v for v in by_month[m] if v["as_of"] == latest]
        items = _merge(snap) if snap else None
        r = {"month": m, "master_file": ", ".join(v["file_name"] for v in snap) if snap else None, "master_as_of": snap[0]["as_of"] if snap else None,
             "assets": len(items) if items is not None else None,
             "new_vs_prev": (sum(1 for k in items if k not in prev_items) if items is not None and prev_items is not None else None),
             "gone_vs_prev": (sum(1 for k in prev_items if k not in items) if items is not None and prev_items is not None else None),
             "po_lines": po.get(m, (None,))[0], "pos": po.get(m, (None, None))[1], "po_qty": po.get(m, (None, None, None))[2],
             "do_lines": do.get(m, (None,))[0], "do_qty": do.get(m, (None, None))[1], "dispatched_qty": do.get(m, (None, None, None))[2],
             "received_qty": do.get(m, (None, None, None, None))[3],
             "records_added": added.get(m, (None,))[0], "manual_added": added.get(m, (None, None))[1]}
        rows.append(r)
        if items is not None:
            for k, n in _bd(items.values(), "dept").items():
                pivot_d[k][m] = n
            for k, n in _bd(items.values(), "type").items():
                pivot_t[k][m] = n
            prev_items = items
    snap_months = [m for m in months if by_month.get(m)]
    return {"months": months, "rows": rows, "snapshot_months": snap_months,
            "by_department": [{"label": k, **v} for k, v in sorted(pivot_d.items(), key=lambda kv: -sum(kv[1].values()))],
            "by_type": [{"label": k, **v} for k, v in sorted(pivot_t.items(), key=lambda kv: -sum(kv[1].values()))][:40]}
