"""Reconcile imported evidence (asset register, PO, DO) with the operational asset list.

Principles
  * one operational record per imported asset identity (register) or per PO line (planned
    procurement; quantity kept on the record - never expanded into invented units)
  * imported records get their state from evidence (register -> pre-existing & located;
    PO -> PO Done; PI evidence -> PI Received; linked DO issued -> DO Done) - never restarted
  * links to manually added assets: strong identifiers (ERP asset code) link automatically;
    PO-number matches become review candidates; make/model similarity alone never links
  * a field a person set (manual_fields) is never overwritten silently: a differing import
    value opens an op_conflict for review
  * evidence can advance a stage, never reverse a manual milestone
"""
from __future__ import annotations

import json
from collections import defaultdict

from .. import db
from ..domain.text import clean, compact, norm
from ..reconciliation.podo import COUNTED
from . import knowledge
from .parse import parse_credit, parse_foc, value_state
from .service import proc_label, LOG_LABEL, OP_LABEL, PROC_FINAL, PROC_HISTORICAL, PROC_STAGES, _mark_manual, _update, ensure_site, event, next_id

HEADLINE_TO_OP = {"confirmed_working": "active", "confirmed_idle": "idle", "maintenance": "maintenance",
                  "breakdown": "maintenance", "retired": "inactive"}
FIELD_COLS = {
    "type": ("type_raw", "type_std"), "make": ("make_raw", "make_std"), "model": ("model_raw", "model_std"),
    "vendor": ("vendor_raw", "vendor_std"),
}


def _manual(a) -> set:
    return set(json.loads(a["manual_fields"] or "[]"))


def _display(a, field):
    if field in FIELD_COLS:
        return a[FIELD_COLS[field][1]] or a[FIELD_COLS[field][0]]
    col = {"credit": "credit_raw", "foc": "foc_raw"}.get(field, field)
    return a.get(col)


def _value_display(field, v):
    if isinstance(v, dict):
        return v.get("std") or v.get("raw")
    return v


def apply_field(con, a: dict, field: str, value, source_ref=None, force=False, effective_at=None) -> bool:
    """Apply one imported value. Returns True if applied. Opens a conflict instead when a person set the field."""
    if value is None or value == "" or (isinstance(value, dict) and not (value.get("raw") or value.get("std"))):
        return False
    cur = _display(a, field)
    new = _value_display(field, value)
    if cur is not None and norm(cur) == norm(new):
        return False
    if not force and field in _manual(a):
        enc = json.dumps(value, default=str, ensure_ascii=False)
        seen = con.execute("SELECT 1 FROM op_conflict WHERE asset_id=? AND field=? AND import_value=?", (a["asset_id"], field, enc)).fetchone()
        if not seen:
            con.execute("INSERT INTO op_conflict(asset_id, field, manual_value, import_value, source_ref, created_at) VALUES (?,?,?,?,?,?)",
                        (a["asset_id"], field, None if cur is None else str(cur), enc, source_ref, db.now()))
        return False
    ch = {}
    if field in FIELD_COLS:
        rc, sc = FIELD_COLS[field]
        ch = {rc: value.get("raw") or value.get("std"), sc: value.get("std") or value.get("raw"), field + "_choice": "standardised"}
    elif field == "credit":
        days, st = parse_credit(value)
        ch = {"credit_raw": clean(value), "credit_days": days, "credit_state": st}
    elif field == "foc":
        ch = {"foc_raw": clean(value), "foc_class": parse_foc(value)}
    elif field in ("po_no", "grn_no"):
        v, st = value_state(value)
        ch = {field: v, field.replace("_no", "_state"): st}
    elif field == "confirmed_site":
        disp = ensure_site(con, value, source="import")
        ch = {"confirmed_site": disp, "previous_site": a["confirmed_site"] if a["confirmed_site"] and a["confirmed_site"] != disp else a["previous_site"],
              "site_state": "confirmed", "site_confirmed_at": effective_at or db.now()}
        if a["confirmed_site"] != disp:
            ch["site_arrived_at"] = effective_at or db.now()
    elif field == "intended_site":
        disp = ensure_site(con, value, source="import")
        ch = {"intended_site": disp, "site_allocated_at": effective_at or db.now()}
        if a["site_state"] == "none":
            ch["site_state"] = "intended"
    elif field == "op_status":
        ch = {"op_status": value, "op_status_since": effective_at or db.now(), "op_status_source": "import"}
    elif field == "proc_stage":
        value = int(value)
        ch = {"proc_stage": value, "proc_basis": "evidence", "proc_stage_at": effective_at or db.now()}
    else:
        ch = {field: value}
    if force:
        ch["manual_fields"] = json.dumps(sorted(_manual(a) - {field}))
    _update(con, a, ch)
    if field == "proc_stage":
        event(con, a["asset_id"], "procurement", "stage", proc_label(int(cur)) if cur is not None else None, PROC_STAGES[value],
              source="import", ref=source_ref, effective_at=effective_at, note="Accepted from import evidence")
        return True
    cat = {"confirmed_site": "site", "intended_site": "site", "op_status": "status", "proc_stage": "procurement"}.get(field, "edit")
    event(con, a["asset_id"], cat, "import_" + field, cur if field != "op_status" else OP_LABEL.get(cur, cur),
          new if field != "op_status" else OP_LABEL.get(new, new), source="import", ref=source_ref, effective_at=effective_at)
    return True


def _advance_from_evidence(con, a, target: int, evidence: list[tuple[int, str | None, str]]):
    """Advance procurement to `target` using dated evidence [(stage, date, ref)]. Never reverses."""
    cur = a["proc_stage"]
    if cur == PROC_HISTORICAL or target <= cur:
        return
    if "proc_stage" in _manual(a):
        # a person set this milestone: evidence that is further along is raised for review, not applied
        apply_field(con, a, "proc_stage", target, source_ref=evidence[-1][2] if evidence else None)
        return
    ev = {s: (d, r) for s, d, r in evidence}
    for s in range(cur + 1, target + 1):
        d, r = ev.get(s, (None, None))
        bound = next((ev[x][0] for x in range(s + 1, target + 1) if x in ev and ev[x][0]), None)
        event(con, a["asset_id"], "procurement", "stage", PROC_STAGES[s - 1] if s > 0 else None, PROC_STAGES[s], source="import",
              ref=r, effective_at=d or bound, details=None if d else {"date_inferred": True},
              note=None if d else ("Date not present in source; happened no later than the next milestone" if bound else "Date not present in source; recorded at import time"))
    last_d = ev.get(target, (None, None))[0]
    _update(con, a, {"proc_stage": target, "proc_basis": "evidence", "proc_stage_at": last_d or db.now()})


def _log_from_evidence(con, a, stage: str, site=None, date=None, ref=None):
    order = ["none", "dispatched", "in_transit", "located"]
    if "log_stage" in _manual(a) or order.index(stage) <= order.index(a["log_stage"]) or a["log_cycle"] > 0:
        return
    prev = a["log_stage"]
    _update(con, a, {"log_stage": stage, "log_stage_at": date or db.now()})
    event(con, a["asset_id"], "logistics", stage, LOG_LABEL[prev], LOG_LABEL[stage], source="import", ref=ref, effective_at=date, cycle=0)
    if stage == "located" and site:
        apply_field(con, a, "confirmed_site", site, source_ref=ref, effective_at=date)


def _create(con, origin, source_key, vals: dict, eff) -> dict:
    aid, seq = next_id(con)
    t = db.now()
    row = dict(asset_id=aid, seq=seq, origin=origin, source_key=source_key, proc_stage=vals.pop("proc_stage"),
               proc_basis=vals.pop("proc_basis"), proc_stage_at=eff or t, created_at=t, updated_at=t, version=1, **vals)
    cols = list(row)
    con.execute(f"INSERT INTO op_asset ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [row[c] for c in cols])
    event(con, aid, "create", "imported", None, origin, source="import", ref=source_key, effective_at=eff)
    return dict(con.execute("SELECT * FROM op_asset WHERE asset_id=?", (aid,)).fetchone())


def _std(k, fld, raw, ctx=None):
    if not clean(raw):
        return None
    s = k.standardise(fld, raw, ctx)
    return {"raw": clean(raw), "std": s["standard"] or clean(raw)}


def sync(con) -> dict:
    from ..analytics.engine import Analytics
    k = knowledge.kb(con)
    stats = defaultdict(int)
    A = Analytics(con, None)
    latest_obs: dict[str, dict] = {}
    for o in db.rows(con, "SELECT * FROM asset_obs ORDER BY snapshot_date, obs_id"):
        latest_obs[o["identity_key"]] = o
    links = defaultdict(list)
    for r in db.rows(con, """SELECT l.po_line_key, l.link_class, d.* FROM po_do_link l JOIN do_line d ON d.do_line_key=l.do_line_key
                             WHERE l.po_line_key IS NOT NULL"""):
        if r["link_class"] in COUNTED:
            links[r["po_line_key"]].append(r)
    with db.transaction(con):
        by_source = {r["source_key"]: dict(r) for r in con.execute("SELECT * FROM op_asset WHERE source_key IS NOT NULL")}
        for r in con.execute("SELECT * FROM op_asset WHERE linked_keys != '[]' AND status='active'"):
            for sk in json.loads(r["linked_keys"]):
                by_source.setdefault(sk, dict(r))
        manual = [dict(r) for r in con.execute("SELECT * FROM op_asset WHERE origin='manual' AND status='active'")]
        manual_by_erp = {compact(m["erp_asset_code"]): m for m in manual if m["erp_asset_code"]}
        decided = {(r["asset_id"], r["source_key"]): r["status"] for r in con.execute("SELECT asset_id, source_key, status FROM op_link_candidate")}

        def candidates_for(source_key, po_no, typ, make, model):
            out = []
            if not po_no:
                return out
            for m in manual:
                if m["source_key"] or not m["po_no"] or norm(m["po_no"]) != norm(po_no):
                    continue
                st = decided.get((m["asset_id"], source_key))
                if st == "rejected":
                    continue
                score, why = 0.5, ["same PO number"]
                if make and m["make_std"] and norm(make) == norm(m["make_std"]):
                    score += 0.2
                    why.append("same make")
                if model and m["model_std"] and compact(model) == compact(m["model_std"]):
                    score += 0.2
                    why.append("same model")
                elif model and m["model_std"]:
                    score -= 0.3
                    why.append("different model")
                if typ and m["type_std"] and norm(typ) == norm(m["type_std"]):
                    score += 0.1
                    why.append("same type")
                out.append((m, round(score, 2), ", ".join(why), st))
            return out

        def propose(m, source_key, score, why):
            con.execute("INSERT OR IGNORE INTO op_link_candidate(asset_id, source_key, reason, score, created_at) VALUES (?,?,?,?,?)",
                        (m["asset_id"], source_key, why, score, db.now()))
            stats["link_candidates"] += 1

        # ---------------- asset register
        for a in A.assets:
            sk = "REG:" + a["asset_key"]
            keys = [a["asset_key"], *a["merged_keys"]]
            o = next((latest_obs[x] for x in keys if x in latest_obs and latest_obs[x]["snapshot_date"] == a["last_observed"]), None) or {}
            ex = json.loads(o.get("extra_json") or "{}")
            eff = a["last_observed"]
            vals = {
                "type": {"raw": a["type_raw"], "std": a["type_canonical"]} if (a["type_raw"] or a["type_canonical"]) else None,
                "make": {"raw": a["make_raw"], "std": o.get("make_canonical") or None} if a["make_raw"] else None,
                "model": {"raw": o.get("model_raw") or a["model"], "std": o.get("model")} if o.get("model") else None,
                "vendor": _std(k, "vendor", o.get("vendor")),
                "department": None if a["department"] == "Unknown department" else a["department"],
                "erp_asset_code": a["asset_id"],
                "po_no": ex.get("po_no"), "grn_no": ex.get("grn_no"), "credit": ex.get("credit_period"), "foc": ex.get("foc"),
                "remarks": ex.get("remarks"),
            }
            site = a["site"] if a["allocation_status"] == "allocated" else None
            op = HEADLINE_TO_OP.get(a["headline"])
            existing = by_source.get(sk)
            if existing is None and a["asset_id"] and compact(a["asset_id"]) in manual_by_erp:
                m = manual_by_erp[compact(a["asset_id"])]
                if not m["source_key"]:
                    _update(con, m, {"source_key": sk})
                else:
                    _update(con, m, {"linked_keys": json.dumps(sorted(set(json.loads(m["linked_keys"])) | {sk}))})
                event(con, m["asset_id"], "link", "linked_register", None, a["display_id"], source="system",
                      note="Linked automatically: identical ERP asset code")
                existing = by_source[sk] = m
                stats["auto_linked"] += 1
            if existing is None:
                cands = candidates_for(sk, vals["po_no"], a["type_canonical"], o.get("make_canonical"), o.get("model"))
                if any(c[3] != "rejected" for c in cands):
                    for m, sc, why, st in cands:
                        if st is None:
                            propose(m, sk, sc, why)
                    stats["held_for_link_review"] += 1
                    continue
                po, po_st = value_state(vals["po_no"]) if vals["po_no"] else (None, "missing")
                grn, grn_st = value_state(vals["grn_no"]) if vals["grn_no"] else (None, "missing")
                days, cst = parse_credit(vals["credit"])
                row = dict(erp_asset_code=a["asset_id"], po_no=po, po_state=po_st, grn_no=grn, grn_state=grn_st,
                           credit_raw=clean(vals["credit"]) or None, credit_days=days, credit_state=cst,
                           foc_raw=clean(vals["foc"]) or None, foc_class=parse_foc(vals["foc"]), remarks=vals["remarks"],
                           department=vals["department"], proc_stage=PROC_HISTORICAL, proc_basis="historical",
                           log_stage="in_transit" if a["in_transit"] else ("located" if site else "none"),
                           log_stage_at=eff, op_status=op or "not_assessed", op_status_since=eff if op else None,
                           op_status_source="import" if op else None,
                           confirmed_site=ensure_site(con, site, "import") if site else None,
                           site_state="confirmed" if site else "none", site_confirmed_at=eff if site else None,
                           site_arrived_at=a["allocation_date"] if site else None)
                for f, (rc, sc) in FIELD_COLS.items():
                    v = vals[f]
                    row[rc] = v["raw"] if v else None
                    row[sc] = (v["std"] or v["raw"]) if v else None
                    row[f + "_choice"] = "standardised" if v else None
                new = _create(con, "register", sk, row, a.get("first_observed") or eff)  # added = first master file it appears in
                if site:
                    event(con, new["asset_id"], "logistics", "located", None, "Located", source="import", ref=sk, effective_at=eff, cycle=0)
                    event(con, new["asset_id"], "site", "observed", None, row["confirmed_site"], source="import", ref=sk, effective_at=eff)
                if op:
                    event(con, new["asset_id"], "status", "status", None, OP_LABEL[op], source="import", ref=sk, effective_at=eff)
                stats["created_register"] += 1
                continue
            stats["updated_register"] += 1
            e = dict(con.execute("SELECT * FROM op_asset WHERE asset_id=?", (existing["asset_id"],)).fetchone())
            for f in ("type", "make", "model", "vendor", "department", "erp_asset_code", "po_no", "grn_no", "credit", "foc", "remarks"):
                if apply_field(con, e, f, vals[f], source_ref=sk, effective_at=eff):
                    stats["fields_updated"] += 1
            if site:
                apply_field(con, e, "confirmed_site", site, source_ref=sk, effective_at=eff)
            if a["in_transit"]:
                _log_from_evidence(con, e, "in_transit", None, eff, sk)
            elif site:
                _log_from_evidence(con, e, "located", None, eff, sk)
            if op and (e["op_status_since"] or "") <= eff:
                apply_field(con, e, "op_status", op, source_ref=sk, effective_at=eff)

        # ---------------- PO lines (planned procurement)
        for p in db.rows(con, "SELECT * FROM po_line"):
            if p["is_cancelled"]:
                continue
            net = None if p["qty"] is None else p["qty"] - (p["cancelled_qty"] or 0)
            if net is not None and net <= 0:
                continue
            sk = "PO:" + p["po_line_key"]
            ex = json.loads(p["extra_json"] or "{}")
            numbered = bool(p["po_no"])
            ref = (f"PO {p['po_no']}" + (f" line {p['po_line_no']}" if p["po_line_no"] else "")) if numbered else \
                f"Planning row {p['sheet_name']}!{p['row_num']}"
            evidence = [(1, p["po_date"], ref)] if numbered else []
            target = 1 if numbered else 0
            if ex.get("pi_no") or ex.get("pi_date"):
                evidence.append((2, ex.get("pi_date"), ref + " PI " + (ex.get("pi_no") or "")))
                target = 2
            dl = links.get(p["po_line_key"], [])
            issued = [d for d in dl if (d["qty_issued"] or 0) > 0 and not d["is_reversal"]]
            if issued:
                d0 = min(issued, key=lambda d: d["do_date"] or "9999")
                if target < 2:
                    evidence.append((2, None, "PI not recorded in source; implied by DO issue"))
                evidence.append((3, d0["do_date"], f"DO {d0['do_no']}"))
                target = 3
            dispatched = [d for d in dl if d["dispatch_date"] or (d["qty_dispatched"] or 0) > 0]
            received = [d for d in dl if d["receipt_date"] or (d["qty_received"] or 0) > 0]
            grn = ex.get("grn_no") or next((json.loads(d["extra_json"] or "{}").get("grn_no") for d in dl if json.loads(d["extra_json"] or "{}").get("grn_no")), None)
            existing = by_source.get(sk)
            if existing is None:
                cands = candidates_for(sk, p["po_no"], p["type_canonical"], p["make_canonical"], p["model"])
                if any(c[3] != "rejected" for c in cands):
                    for m, sc, why, st in cands:
                        if st is None:
                            propose(m, sk, sc, why)
                    stats["held_for_link_review"] += 1
                    continue
                days, cst = parse_credit(ex.get("credit_period"))
                g, gst = value_state(grn) if grn else (None, "missing")
                row = dict(po_no=p["po_no"], po_state="value" if numbered else "pending", grn_no=g, grn_state=gst, qty=net,
                           type_raw=p["description"] if not p["type_canonical"] else p["type_canonical"], type_std=p["type_canonical"],
                           type_choice="standardised", make_raw=p["make_canonical"], make_std=p["make_canonical"], make_choice="standardised",
                           model_raw=p["model"], model_std=p["model"], model_choice="standardised",
                           vendor_raw=p["vendor"], vendor_std=(_std(k, "vendor", p["vendor"]) or {}).get("std"), vendor_choice="standardised",
                           credit_raw=clean(ex.get("credit_period")) or None, credit_days=days, credit_state=cst,
                           foc_raw=clean(ex.get("foc")) or None, foc_class=parse_foc(ex.get("foc")), remarks=ex.get("remarks"),
                           department=p["department"], proc_stage=0, proc_basis="evidence",
                           intended_site=ensure_site(con, p["site_raw"], "import") if p["site_raw"] else None,
                           site_state="intended" if p["site_raw"] else "none", site_allocated_at=p["po_date"] if p["site_raw"] else None)
                existing = _create(con, "po", sk, row, p["po_date"])
                event(con, existing["asset_id"], "procurement", "stage", None, PROC_STAGES[0], source="import", ref=ref, effective_at=p["po_date"])
                by_source[sk] = existing
                stats["created_po"] += 1
            else:
                stats["updated_po"] += 1
            e = dict(con.execute("SELECT * FROM op_asset WHERE asset_id=?", (existing["asset_id"],)).fetchone())
            if e["status"] != "active" or e["origin"] == "register":
                continue  # a transaction linked to an existing register asset never rewrites its history
            _advance_from_evidence(con, e, target, evidence)
            if grn:
                apply_field(con, e, "grn_no", grn, source_ref=ref)
            for f, v in (("credit", ex.get("credit_period")), ("foc", ex.get("foc")), ("remarks", ex.get("remarks"))):
                apply_field(con, e, f, v, source_ref=ref)
            if e["proc_stage"] in (PROC_FINAL, PROC_HISTORICAL):
                if received:
                    r0 = max(received, key=lambda d: d["receipt_date"] or "")
                    _log_from_evidence(con, e, "dispatched", None, r0["dispatch_date"], f"DO {r0['do_no']}")
                    _log_from_evidence(con, e, "located", r0["to_site_raw"], r0["receipt_date"], f"DO {r0['do_no']} receipt")
                elif dispatched:
                    d0 = min(dispatched, key=lambda d: d["dispatch_date"] or "9999")
                    _log_from_evidence(con, e, "dispatched", None, d0["dispatch_date"], f"DO {d0['do_no']}")
                    if d0["to_site_raw"]:
                        apply_field(con, e, "intended_site", d0["to_site_raw"], source_ref=f"DO {d0['do_no']}")

        # ---------------- DO lines not tied to a PO line (e.g. DO planning sheets without PO reference)
        linked_do = {r[0] for r in con.execute("SELECT do_line_key FROM po_do_link WHERE link_class IN (%s)" % ",".join("?" * len(COUNTED)), COUNTED)}
        po_records = [dict(r) for r in con.execute("SELECT * FROM op_asset WHERE origin='po' AND status='active'")]
        for d in db.rows(con, "SELECT d.*, l.link_class FROM do_line d LEFT JOIN po_do_link l USING(do_line_key)"):
            if d["do_line_key"] in linked_do or d["is_transfer"] or d["is_reversal"] or d["link_class"] == "transfer":
                # a DO record created while this line had no PO link: once the PO link exists, the PO record carries it
                orphan = by_source.get("DO:" + d["do_line_key"])
                po_key = con.execute("SELECT po_line_key FROM po_do_link WHERE do_line_key=?", (d["do_line_key"],)).fetchone()
                po_rec = by_source.get("PO:" + po_key[0]) if po_key and po_key[0] else None
                if orphan and orphan["origin"] == "do" and po_rec and po_rec["asset_id"] != orphan["asset_id"]:
                    o = dict(con.execute("SELECT * FROM op_asset WHERE asset_id=?", (orphan["asset_id"],)).fetchone())
                    if o["status"] == "active" and json.loads(o["manual_fields"] or "[]") == []:
                        con.execute("UPDATE op_asset SET source_key=NULL, status='merged', merged_into=?, updated_at=?, version=version+1 WHERE asset_id=?",
                                    (po_rec["asset_id"], db.now(), o["asset_id"]))
                        event(con, o["asset_id"], "link", "merged_into", None, po_rec["asset_id"], source="system",
                              note="DO line is now linked to its PO line; the PO record carries it")
                        p = dict(con.execute("SELECT * FROM op_asset WHERE asset_id=?", (po_rec["asset_id"],)).fetchone())
                        _update(con, p, {"linked_keys": json.dumps(sorted(set(json.loads(p["linked_keys"])) | {"DO:" + d["do_line_key"]}))})
                        by_source["DO:" + d["do_line_key"]] = p
                        stats["do_records_merged"] += 1
                    elif o["status"] == "active" and decided.get((po_rec["asset_id"], "DO:" + d["do_line_key"])) is None:
                        propose(po_rec, "DO:" + d["do_line_key"], 0.9, "DO line now linked to this PO line; DO record has manual edits - confirm")
                continue
            sk = "DO:" + d["do_line_key"]
            ex = json.loads(d["extra_json"] or "{}")
            ref = f"DO {d['do_no']}" if d["do_no"] else f"DO row {d['sheet_name']}!{d['row_num']}"
            existing = by_source.get(sk)
            if existing is None:
                cands = []
                if d["model"] and d["make_canonical"]:
                    for pr in po_records:
                        if pr["model_std"] and pr["make_std"] and compact(pr["model_std"]) == compact(d["model"]) \
                                and norm(pr["make_std"]) == norm(d["make_canonical"]) and decided.get((pr["asset_id"], sk)) != "rejected":
                            cands.append(pr)
                days, cst = parse_credit(ex.get("credit_period"))
                g, gst = value_state(ex.get("grn_no")) if ex.get("grn_no") else (None, "missing")
                po, pst = (d["po_no"], "value") if d["po_no"] else (None, "pending")
                row = dict(po_no=po, po_state=pst, grn_no=g, grn_state=gst, qty=d["qty_issued"],
                           type_raw=d["description"] if not d["type_canonical"] else d["type_canonical"], type_std=d["type_canonical"], type_choice="standardised",
                           make_raw=d["make_canonical"], make_std=d["make_canonical"], make_choice="standardised",
                           model_raw=d["model"], model_std=d["model"], model_choice="standardised",
                           vendor_raw=d["vendor"], vendor_std=(_std(k, "vendor", d["vendor"]) or {}).get("std"), vendor_choice="standardised",
                           credit_raw=clean(ex.get("credit_period")) or None, credit_days=days, credit_state=cst,
                           foc_raw=clean(ex.get("foc")) or None, foc_class=parse_foc(ex.get("foc")), remarks=ex.get("remarks"),
                           proc_stage=0, proc_basis="evidence",
                           intended_site=ensure_site(con, d["to_site_raw"], "import") if d["to_site_raw"] else None,
                           site_state="intended" if d["to_site_raw"] else "none", site_allocated_at=d["do_date"] if d["to_site_raw"] else None)
                existing = _create(con, "do", sk, row, d["do_date"])
                event(con, existing["asset_id"], "procurement", "stage", None, PROC_STAGES[0], source="import", ref=ref,
                      effective_at=d["do_date"], details={"date_inferred": True}, note="Earlier milestones not in source; bounded by the DO date")
                by_source[sk] = existing
                for pr in cands:
                    con.execute("INSERT OR IGNORE INTO op_link_candidate(asset_id, source_key, reason, score, created_at) VALUES (?,?,?,?,?)",
                                (pr["asset_id"], sk, f"Same make and model as DO record {existing['asset_id']} (no PO reference on the DO) - confirm it is the same asset", 0.5, db.now()))
                    stats["link_candidates"] += 1
                stats["created_do"] += 1
            else:
                stats["updated_do"] += 1
            e = dict(con.execute("SELECT * FROM op_asset WHERE asset_id=?", (existing["asset_id"],)).fetchone())
            if e["status"] != "active" or e["origin"] == "register":
                continue  # a transaction linked to an existing register asset never rewrites its history
            _advance_from_evidence(con, e, PROC_FINAL, [(3, d["do_date"], ref)])
            if e["proc_stage"] in (PROC_FINAL, PROC_HISTORICAL) and "log_stage" not in _manual(e):
                if d["receipt_date"] or (d["qty_received"] or 0) > 0:
                    _log_from_evidence(con, e, "dispatched", None, d["dispatch_date"], ref)
                    _log_from_evidence(con, e, "located", d["to_site_raw"], d["receipt_date"], ref + " receipt")
                elif d["dispatch_date"] or (d["qty_dispatched"] or 0) > 0:
                    _log_from_evidence(con, e, "dispatched", None, d["dispatch_date"], ref)

        # ---------------- transaction <-> physical asset links (aic.reconciliation.assetlink)
        holder = {}
        for r in con.execute("SELECT asset_id, source_key, linked_keys FROM op_asset WHERE status='active'"):
            for key in [r["source_key"], *json.loads(r["linked_keys"] or "[]")]:
                if key:
                    holder[key] = r["asset_id"]
        reg_of = {}
        for a in A.assets:
            rid = holder.get("REG:" + a["asset_key"])
            if rid:
                for x in (a["asset_key"], *a["merged_keys"]):
                    reg_of[x] = rid
        do_to_po = {r[0]: r[1] for r in con.execute("SELECT do_line_key, po_line_key FROM po_do_link WHERE po_line_key IS NOT NULL AND link_class IN (%s)" % ",".join("?" * len(COUNTED)), COUNTED)}
        label = {"verified": "Verified", "high_confidence": "High confidence", "probable": "Probable"}
        for l in db.rows(con, "SELECT * FROM txn_asset_link WHERE identity_key IS NOT NULL AND link_class IN ('verified','high_confidence','probable')"):
            rid = reg_of.get(l["identity_key"])
            if not rid:
                continue
            if l["kind"] == "do":
                other_sk = "PO:" + do_to_po[l["src_key"]] if l["src_key"] in do_to_po else "DO:" + l["src_key"]
            else:
                if not l["po_line_key"]:
                    continue
                other_sk = "PO:" + l["po_line_key"]
            oid = holder.get(other_sk)
            if oid == rid or decided.get((rid, other_sk)):
                continue
            why = f"{label[l['link_class']]} ({'DO' if l['kind'] == 'do' else 'PO'} to asset): {l['evidence']}"
            other = con.execute("SELECT * FROM op_asset WHERE asset_id=?", (oid,)).fetchone() if oid else None
            auto = l["kind"] == "do" and l["link_class"] == "verified" and other_sk.startswith("DO:") and \
                (other is None or (other["origin"] == "do" and json.loads(other["manual_fields"] or "[]") == []))
            if auto:
                reg = dict(con.execute("SELECT * FROM op_asset WHERE asset_id=?", (rid,)).fetchone())
                if other is not None:
                    con.execute("UPDATE op_asset SET source_key=NULL, status='merged', merged_into=?, updated_at=?, version=version+1 WHERE asset_id=?",
                                (rid, db.now(), oid))
                    event(con, oid, "link", "merged_into", None, rid, source="system", note=why)
                _update(con, reg, {"linked_keys": json.dumps(sorted(set(json.loads(reg["linked_keys"])) | {other_sk}))})
                con.execute("INSERT OR IGNORE INTO op_link_candidate(asset_id, source_key, reason, score, status, created_at, decided_at) VALUES (?,?,?,?,?,?,?)",
                            (rid, other_sk, why, 1.0, "linked", db.now(), db.now()))
                event(con, rid, "link", "linked", None, other_sk, source="system", note="Linked automatically - " + why)
                holder[other_sk] = rid
                stats["auto_linked_do"] += 1
            elif oid:
                propose({"asset_id": rid}, other_sk, {"verified": 0.9, "high_confidence": 0.8, "probable": 0.6}[l["link_class"]], why)

        # ---------------- manual assets vs existing PO-origin records (added after import)
        for m in manual:
            if m["source_key"] or not m["po_no"]:
                continue
            for r in con.execute("SELECT * FROM op_asset WHERE origin IN ('po','register') AND status='active' AND po_no=?", (m["po_no"],)):
                r = dict(r)
                st = decided.get((m["asset_id"], r["source_key"]))
                if st or not r["source_key"]:
                    continue
                for mm, sc, why, _ in candidates_for(r["source_key"], r["po_no"], r["type_std"], r["make_std"], r["model_std"]):
                    if mm["asset_id"] == m["asset_id"]:
                        propose(m, r["source_key"], sc, why + f" (existing record {r['asset_id']})")
        db.set_state(con, "ops_last_sync", db.now())
        db.set_state(con, "ops_version", int(db.get_state(con, "ops_version", 0)) + 1)
        db.audit(con, "op_sync", **stats)
    knowledge.invalidate()
    return dict(stats)


def decide_link(con, candidate_id: int, approve: bool, note=None) -> dict:
    with db.transaction(con):
        c = con.execute("SELECT * FROM op_link_candidate WHERE id=?", (candidate_id,)).fetchone()
        if not c or c["status"] != "open":
            raise ValueError("Candidate not found or already decided")
        con.execute("UPDATE op_link_candidate SET status=?, decided_at=? WHERE id=?", ("linked" if approve else "rejected", db.now(), candidate_id))
        m = dict(con.execute("SELECT * FROM op_asset WHERE asset_id=?", (c["asset_id"],)).fetchone())
        if approve:
            other = con.execute("SELECT * FROM op_asset WHERE source_key=? AND asset_id!=?", (c["source_key"], m["asset_id"])).fetchone()
            if other:
                other = dict(other)
                con.execute("UPDATE op_asset SET source_key=NULL, status='merged', merged_into=?, updated_at=?, version=version+1 WHERE asset_id=?",
                            (m["asset_id"], db.now(), other["asset_id"]))
                event(con, other["asset_id"], "link", "merged_into", None, m["asset_id"], note=note)
            if not m["source_key"]:
                _update(con, m, {"source_key": c["source_key"]})
            else:
                _update(con, m, {"linked_keys": json.dumps(sorted(set(json.loads(m["linked_keys"])) | {c["source_key"]}))})
            event(con, m["asset_id"], "link", "linked", None, c["source_key"], note=note or c["reason"],
                  details={"merged_record": other["asset_id"] if other else None})
            # other open candidates for the same source are now moot
            con.execute("UPDATE op_link_candidate SET status='rejected', decided_at=? WHERE source_key=? AND status='open' AND id!=?",
                        (db.now(), c["source_key"], candidate_id))
        else:
            event(con, m["asset_id"], "link", "link_rejected", None, c["source_key"], note=note)
        db.audit(con, "op_link_decision", candidate=candidate_id, approve=approve)
    res = sync(con)
    return {"ok": True, "sync": res}
