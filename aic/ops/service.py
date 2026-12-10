"""Operational asset management: transactional state changes with full history.

Every change
  * runs inside one SQLite IMMEDIATE transaction (atomic; no partial updates)
  * checks the caller's expected version (optimistic concurrency: double clicks and
    stale browser tabs cannot apply the same step twice)
  * writes an op_event row (prev, new, time, source, reference, note) and an audit_event
  * never deletes history; corrections are new events that mark earlier ones reverted
"""
from __future__ import annotations

import json

from .. import db
from ..domain.text import clean, compact, norm
from . import knowledge
from .parse import PLACEHOLDER_LABEL, parse_credit, parse_foc, value_state

PROC_STAGES = ["PO Initiated", "PO Done", "PI Received", "DO Done"]
PROC_FINAL = 3
PROC_FINAL_LABEL = "DO Received"
PROC_HISTORICAL = -1
LOG_STAGES = ["none", "dispatched", "in_transit", "located"]
LOG_LABEL = {"none": "Not dispatched", "dispatched": "Dispatched", "in_transit": "In Transit", "located": "Located"}
OP_STATUSES = ["active", "inactive", "idle", "maintenance"]
OP_LABEL = {"not_assessed": "Not assessed", "active": "Active", "inactive": "Inactive", "idle": "Idle", "maintenance": "Under Maintenance"}
FORM_FIELDS = ["po_no", "grn_no", "type", "model", "make", "vendor", "credit_period", "foc", "remarks", "site"]
MANDATORY = ["po_no", "grn_no", "type", "model", "make", "vendor", "credit_period", "foc", "remarks"]
FIELD_LABEL = {"po_no": "PO Number", "grn_no": "GRN Number", "type": "Type", "model": "Model", "make": "Make",
               "vendor": "Vendor", "credit_period": "Credit Period", "foc": "FOC", "remarks": "Remarks", "site": "Site to be placed",
               "department": "Department", "erp_asset_code": "ERP asset code", "qty": "Quantity"}


class OpError(ValueError):
    pass


class Conflict(OpError):
    """The asset changed since the caller loaded it (double click / another tab)."""


def proc_label(stage: int) -> str:
    if stage == PROC_HISTORICAL:
        return "Pre-existing (procurement not tracked)"
    return PROC_FINAL_LABEL if stage >= PROC_FINAL else PROC_STAGES[stage]


def _bump(con):
    db.set_state(con, "ops_version", int(db.get_state(con, "ops_version", 0)) + 1)


def event(con, asset_id, category, event_type, prev=None, new=None, source="manual", ref=None, note=None,
          details=None, cycle=None, effective_at=None):
    t = db.now()
    cur = con.execute(
        "INSERT INTO op_event(asset_id,category,event_type,prev,new,at,effective_at,source,ref,note,details_json,cycle) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (asset_id, category, event_type, None if prev is None else str(prev), None if new is None else str(new), t,
         effective_at or t, source, ref, note, json.dumps(details, default=str, ensure_ascii=False) if details else None, cycle))
    return cur.lastrowid


def get(con, asset_id) -> dict:
    r = con.execute("SELECT * FROM op_asset WHERE asset_id=?", (asset_id,)).fetchone()
    if not r:
        raise OpError(f"Asset {asset_id} not found")
    return dict(r)


def _check_version(a, expected):
    if expected is not None and int(expected) != int(a["version"]):
        raise Conflict(f"{a['asset_id']} was changed elsewhere (version {a['version']}, you had {expected}). Reloaded - please check and retry.")


def _update(con, a, changes: dict):
    changes = {**changes, "updated_at": db.now(), "version": a["version"] + 1}
    sets = ",".join(f"{k}=?" for k in changes)
    n = con.execute(f"UPDATE op_asset SET {sets} WHERE asset_id=? AND version=?", [*changes.values(), a["asset_id"], a["version"]]).rowcount
    if n != 1:
        raise Conflict(f"{a['asset_id']} changed concurrently - retry")
    a.update(changes)
    return a


def _mark_manual(a, *fields) -> str:
    mf = set(json.loads(a["manual_fields"] or "[]"))
    mf.update(fields)
    return json.dumps(sorted(mf))


def next_id(con) -> tuple[str, int]:
    seq = (con.execute("SELECT COALESCE(MAX(seq),0) FROM op_asset").fetchone()[0] or 0) + 1
    return f"AIC-{seq:06d}", seq


# ------------------------------------------------------------------ sites
def ensure_site(con, name: str, source="manual") -> str:
    """Return the display name of the site, creating it in op_site if new."""
    name = clean(name)
    key = compact(name)
    r = con.execute("SELECT display_name FROM op_site WHERE site_key=?", (key,)).fetchone()
    if r:
        return r[0]
    s = con.execute("SELECT display_name, status FROM site").fetchall()
    for row in s:
        if compact(row[0]) == key:
            return row[0]
    con.execute("INSERT INTO op_site(site_key, display_name, status, source, created_at) VALUES (?,?,?,?,?)",
                (key, name, "active", source, db.now()))
    db.audit(con, "op_site_created", site=name, source=source)
    return name


def site_status(con, name: str | None) -> str:
    if not name:
        return "n/a"
    key = compact(name)
    r = con.execute("SELECT status FROM op_site WHERE site_key=?", (key,)).fetchone()
    if r and r[0]:
        return r[0]
    for row in con.execute("SELECT display_name, status FROM site"):
        if compact(row[0]) == key:
            return row[1] or "unknown"
    return "unknown"


def set_site_status(con, name: str, status: str, note=""):
    if status not in ("active", "inactive"):
        raise OpError("Site status must be active or inactive")
    with db.transaction(con):
        disp = ensure_site(con, name)
        key = compact(disp)
        prev = con.execute("SELECT status FROM op_site WHERE site_key=?", (key,)).fetchone()
        if prev:
            con.execute("UPDATE op_site SET status=? WHERE site_key=?", (status, key))
        else:
            con.execute("INSERT INTO op_site(site_key, display_name, status, source, created_at) VALUES (?,?,?,?,?)",
                        (key, disp, status, "manual", db.now()))
        db.audit(con, "op_site_status", site=disp, prev=prev[0] if prev else None, new=status, note=note)
        _bump(con)
    return {"site": disp, "status": status}


# ------------------------------------------------------------------ create
def validate_form(con, form: dict) -> tuple[dict, list[str], list[str]]:
    """-> (normalised values, errors, warnings). Never raises."""
    k = knowledge.kb(con)
    errors, warnings, out = [], [], {}
    for f in MANDATORY:
        v, st = value_state(form.get(f))
        if st == "missing":
            errors.append(f"{FIELD_LABEL[f]} is required (enter a value or Pending / Not Assigned / Not Applicable)")
    po, po_state = value_state(form.get("po_no"))
    grn, grn_state = value_state(form.get("grn_no"))
    out.update(po_no=po, po_state=po_state, grn_no=grn, grn_state=grn_state)
    ctx = {"make": clean(form.get("make")), "model": clean(form.get("model")), "type": clean(form.get("type"))}
    for f in ("type", "make", "model", "vendor"):
        raw = clean(form.get(f))
        v, st = value_state(raw)
        choice = form.get(f + "_choice") or "standardised"
        if v is None:
            out.update({f + "_raw": raw or None, f + "_std": None, f + "_choice": st})
            continue
        s = k.standardise(f, raw, ctx)
        if choice == "original":
            std = raw
        else:
            std = s["standard"] or raw
        out.update({f + "_raw": raw, f + "_std": std, f + "_choice": choice})
        if s.get("did_you_mean") and choice != "original":
            warnings.append(f"{FIELD_LABEL[f]} '{raw}': did you mean '{s['did_you_mean']}'?")
        if s.get("needs_review"):
            out.setdefault("_review", []).append(f)
    if form.get("flag_review"):
        out.setdefault("_review", []).extend([x for x in form.get("flag_review") if isinstance(x, str)] if isinstance(form.get("flag_review"), list) else ["manual_flag"])
    days, cstate = parse_credit(form.get("credit_period"))
    out.update(credit_raw=clean(form.get("credit_period")) or None, credit_days=days, credit_state=cstate)
    if cstate in ("unclassified", "multiple"):
        warnings.append("Credit period could not be read as a number of days - stored as entered and flagged for review")
        out.setdefault("_review", []).append("credit_period")
    out.update(foc_raw=clean(form.get("foc")) or None, foc_class=parse_foc(form.get("foc")))
    if out["foc_class"] in ("unclassified", "foc_mentioned"):
        out.setdefault("_review", []).append("foc")
    rem = form.get("remarks")
    out["remarks"] = str(rem).strip() if rem is not None else None  # multiline kept as entered
    site = clean(form.get("site"))
    out["site"] = site or None
    if site:
        m = k.site_match(site)
        if not m["existing"] and m["similar"] and not form.get("confirm_new_site"):
            errors.append(f"Site '{site}' is new but similar to: {', '.join(m['similar'])}. Pick the existing site or confirm it is a new site.")
        elif not m["existing"]:
            warnings.append(f"'{site}' will be added as a new site")
    out["department"] = clean(form.get("department")) or None
    # duplicate check (warning, not a merge)
    if po and out.get("model_std"):
        dup = con.execute("SELECT asset_id FROM op_asset WHERE status='active' AND po_no=? AND model_std=? AND COALESCE(make_std,'')=COALESCE(?, '')",
                          (po, out["model_std"], out.get("make_std"))).fetchall()
        if dup:
            warnings.append(f"Possible duplicate: {', '.join(d[0] for d in dup)} already has the same PO, make and model")
            out["_duplicates"] = [d[0] for d in dup]
    return out, errors, warnings


def create(con, form: dict) -> dict:
    token = clean(form.get("client_token")) or None
    if token:
        r = con.execute("SELECT asset_id FROM op_asset WHERE client_token=?", (token,)).fetchone()
        if r:
            return {"asset_id": r[0], "duplicate_submit": True, "warnings": []}
    vals, errors, warnings = validate_form(con, form)
    if errors:
        raise OpError("; ".join(errors))
    if vals.get("_duplicates") and not form.get("confirm_duplicate"):
        raise OpError("DUPLICATE_WARNING: " + "; ".join(w for w in warnings if w.startswith("Possible duplicate")))
    with db.transaction(con):
        if token:
            r = con.execute("SELECT asset_id FROM op_asset WHERE client_token=?", (token,)).fetchone()
            if r:
                return {"asset_id": r[0], "duplicate_submit": True, "warnings": []}
        aid, seq = next_id(con)
        t = db.now()
        site = ensure_site(con, vals["site"]) if vals.get("site") else None
        review = sorted(set(vals.get("_review", [])))
        row = dict(asset_id=aid, seq=seq, origin="manual", client_token=token, po_no=vals["po_no"], po_state=vals["po_state"],
                   grn_no=vals["grn_no"], grn_state=vals["grn_state"],
                   **{f"{f}_{s}": vals.get(f"{f}_{s}") for f in ("type", "model", "make", "vendor") for s in ("raw", "std", "choice")},
                   review_flags=json.dumps(review), credit_raw=vals["credit_raw"], credit_days=vals["credit_days"],
                   credit_state=vals["credit_state"], foc_raw=vals["foc_raw"], foc_class=vals["foc_class"], remarks=vals["remarks"],
                   department=vals["department"], proc_stage=0, proc_basis="manual", proc_stage_at=t,
                   intended_site=site, site_state="intended" if site else "none", site_allocated_at=t if site else None,
                   manual_fields=json.dumps(sorted(["po_no", "grn_no", "type", "model", "make", "vendor", "credit", "foc", "remarks"] + (["intended_site"] if site else []))),
                   created_at=t, updated_at=t, version=1)
        cols = list(row)
        con.execute(f"INSERT INTO op_asset ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [row[c] for c in cols])
        event(con, aid, "create", "created", None, "PO Initiated", details={k: v for k, v in vals.items() if not k.startswith("_")})
        event(con, aid, "procurement", "stage", None, PROC_STAGES[0], note="Initial state on creation")
        if site:
            event(con, aid, "site", "intended", None, site)
        db.audit(con, "op_asset_created", asset_id=aid, origin="manual")
        _bump(con)
    knowledge.invalidate()
    return {"asset_id": aid, "warnings": warnings}


# ------------------------------------------------------------------ procurement
def advance_procurement(con, asset_id, expected_stage: int, expected_version=None, note=None, ref=None, at=None) -> dict:
    with db.transaction(con):
        a = get(con, asset_id)
        _check_version(a, expected_version)
        cur = a["proc_stage"]
        if cur == PROC_HISTORICAL:
            raise OpError("Procurement is not tracked for this pre-existing asset. Use 'Correct procurement' to start tracking.")
        if cur >= PROC_FINAL:
            raise OpError("Procurement is complete (DO Received) - no further action")
        if int(expected_stage) != cur:
            raise Conflict(f"Procurement already moved to '{proc_label(cur)}' - not applied twice")
        new = cur + 1
        t = db.now()
        _update(con, a, {"proc_stage": new, "proc_basis": "manual", "proc_stage_at": at or t,
                         "manual_fields": _mark_manual(a, "proc_stage")})
        event(con, asset_id, "procurement", "stage", PROC_STAGES[cur], PROC_STAGES[new], ref=ref, note=note, effective_at=at)
        db.audit(con, "op_procurement", asset_id=asset_id, prev=cur, new=new)
        _bump(con)
    return {"asset_id": asset_id, "proc_stage": new, "label": proc_label(new), "final": new >= PROC_FINAL}


def correct_procurement(con, asset_id, target_stage: int, reason: str, expected_version=None) -> dict:
    """Set the procurement stage back (or forward) with a mandatory reason. Earlier events stay, marked reverted."""
    if not clean(reason):
        raise OpError("A reason is required for a correction")
    target_stage = int(target_stage)
    if target_stage < PROC_HISTORICAL or target_stage > PROC_FINAL:
        raise OpError("Invalid procurement stage")
    with db.transaction(con):
        a = get(con, asset_id)
        _check_version(a, expected_version)
        cur = a["proc_stage"]
        if cur == target_stage:
            raise OpError("Asset is already at that stage")
        if target_stage < cur:
            ids = [r[0] for r in con.execute(
                "SELECT id FROM op_event WHERE asset_id=? AND category='procurement' AND reverted=0 AND event_type='stage' ORDER BY id DESC", (asset_id,))]
            undone = 0
            for eid in ids:
                if undone >= cur - max(target_stage, 0):
                    break
                con.execute("UPDATE op_event SET reverted=1 WHERE id=?", (eid,))
                undone += 1
        _update(con, a, {"proc_stage": target_stage, "proc_basis": "manual", "proc_stage_at": db.now(),
                         "manual_fields": _mark_manual(a, "proc_stage")})
        event(con, asset_id, "correction", "procurement_correction", proc_label(cur), proc_label(target_stage), source="correction", note=reason)
        db.audit(con, "op_procurement_correction", asset_id=asset_id, prev=cur, new=target_stage, reason=reason)
        _bump(con)
    return {"asset_id": asset_id, "proc_stage": target_stage, "label": proc_label(target_stage)}


# ------------------------------------------------------------------ logistics
def logistics(con, asset_id, action: str, expected_version=None, site=None, awaiting_verification=False,
              origin=None, destination=None, transporter=None, vehicle=None, eta=None, note=None, at=None,
              confirm_new_site=False) -> dict:
    if action not in ("dispatched", "in_transit", "located"):
        raise OpError("Unknown logistics action")
    with db.transaction(con):
        a = get(con, asset_id)
        _check_version(a, expected_version)
        if a["proc_stage"] not in (PROC_FINAL, PROC_HISTORICAL):
            raise OpError("Logistics becomes available once procurement reaches DO Received")
        cur = a["log_stage"]
        cycle = a["log_cycle"]
        order = LOG_STAGES.index
        changes = {}
        if action == "dispatched" and cur == "located":
            cycle += 1  # a new movement; previous cycle's history is kept
            changes["log_cycle"] = cycle
        elif order(action) <= order(cur):
            raise Conflict(f"Already {LOG_LABEL[cur]} in this movement - not applied twice. For a new move use Dispatched after Located.")
        t = at or db.now()
        changes.update(log_stage=action, log_stage_at=t, manual_fields=_mark_manual(a, "log_stage"))
        details = {k: v for k, v in dict(origin=origin, destination=destination, transporter=transporter, vehicle=vehicle, eta=eta).items() if v}
        if action == "dispatched":
            changes.update(log_origin=clean(origin) or a["confirmed_site"], log_destination=clean(destination) or a["intended_site"],
                           log_transporter=clean(transporter) or None, log_vehicle=clean(vehicle) or None, log_eta=clean(eta) or None)
        elif action == "in_transit":
            for k_, v in (("log_transporter", transporter), ("log_vehicle", vehicle), ("log_eta", eta)):
                if clean(v):
                    changes[k_] = clean(v)
        site_events = []
        if action == "located":
            if site:
                k = knowledge.kb(con)
                m = k.site_match(site)
                if not m["existing"] and m["similar"] and not confirm_new_site:
                    raise OpError(f"Site '{site}' is new but similar to: {', '.join(m['similar'])}. Pick the existing site or confirm it is new.")
                disp = ensure_site(con, site)
                prev_site = a["confirmed_site"]
                changes.update(confirmed_site=disp, previous_site=prev_site if prev_site and prev_site != disp else a["previous_site"],
                               site_state="confirmed", site_arrived_at=t, site_confirmed_at=t,
                               manual_fields=_mark_manual(a, "log_stage", "confirmed_site"))
                site_events.append(("arrived", prev_site, disp))
            elif awaiting_verification:
                changes.update(site_state="awaiting_verification")
                site_events.append(("awaiting_verification", a["confirmed_site"], "Awaiting verification"))
            else:
                raise OpError("Located needs the actual site, or mark it as awaiting site verification")
        _update(con, a, changes)
        event(con, asset_id, "logistics", action, LOG_LABEL[cur], LOG_LABEL[action], note=note, details=details or None, cycle=cycle, effective_at=at)
        for et, p, n in site_events:
            event(con, asset_id, "site", et, p, n, note=note, cycle=cycle, effective_at=at)
        db.audit(con, "op_logistics", asset_id=asset_id, action=action, cycle=cycle)
        _bump(con)
    knowledge.invalidate()
    return {"asset_id": asset_id, "log_stage": action, "cycle": cycle}


# ------------------------------------------------------------------ operational status
def set_status(con, asset_id, status: str, expected_version=None, note=None, at=None) -> dict:
    if status not in OP_STATUSES:
        raise OpError("Status must be Active, Inactive, Idle or Under Maintenance")
    with db.transaction(con):
        a = get(con, asset_id)
        _check_version(a, expected_version)
        if a["op_status"] == status:
            raise Conflict(f"Already {OP_LABEL[status]}")
        t = at or db.now()
        prev = a["op_status"]
        _update(con, a, {"op_status": status, "op_status_since": t, "op_status_source": "manual",
                         "manual_fields": _mark_manual(a, "op_status")})
        event(con, asset_id, "status", "status", OP_LABEL.get(prev, prev), OP_LABEL[status], note=note, effective_at=at,
              details={"prev_since": a["op_status_since"]})
        db.audit(con, "op_status", asset_id=asset_id, prev=prev, new=status)
        _bump(con)
    return {"asset_id": asset_id, "op_status": status}


# ------------------------------------------------------------------ site actions
def site_action(con, asset_id, action: str, site=None, expected_version=None, note=None, confirm_new_site=False) -> dict:
    """assign (intended destination) | confirm (current confirmed site) | transfer (new intended destination
    for a later movement) | remove (clear allocation)."""
    if action not in ("assign", "confirm", "transfer", "remove"):
        raise OpError("Unknown site action")
    with db.transaction(con):
        a = get(con, asset_id)
        _check_version(a, expected_version)
        disp = None
        if action in ("assign", "transfer", "confirm"):
            target = site or (a["intended_site"] if action == "confirm" else None)
            if not clean(target):
                raise OpError("Choose a site")
            m = knowledge.kb(con).site_match(target)
            if not m["existing"] and m["similar"] and not confirm_new_site:
                raise OpError(f"Site '{target}' is new but similar to: {', '.join(m['similar'])}. Pick the existing site or confirm it is new.")
            disp = ensure_site(con, target)
        t = db.now()
        if action in ("assign", "transfer"):
            prev = a["intended_site"]
            ch = {"intended_site": disp, "site_allocated_at": t, "manual_fields": _mark_manual(a, "intended_site")}
            if a["site_state"] in ("none",):
                ch["site_state"] = "intended"
            _update(con, a, ch)
            event(con, asset_id, "site", action, prev, disp, note=note)
        elif action == "confirm":
            prev = a["confirmed_site"]
            _update(con, a, {"confirmed_site": disp, "previous_site": prev if prev and prev != disp else a["previous_site"],
                             "site_state": "confirmed", "site_confirmed_at": t,
                             "site_arrived_at": a["site_arrived_at"] if prev == disp else t,
                             "manual_fields": _mark_manual(a, "confirmed_site")})
            event(con, asset_id, "site", "confirmed", prev, disp, note=note)
        else:
            if not clean(note):
                raise OpError("A reason is required to remove a site allocation")
            prev = a["confirmed_site"] or a["intended_site"]
            _update(con, a, {"previous_site": prev or a["previous_site"], "confirmed_site": None, "intended_site": None,
                             "site_state": "none", "manual_fields": _mark_manual(a, "confirmed_site", "intended_site")})
            event(con, asset_id, "site", "removed", prev, None, note=note)
        db.audit(con, "op_site", asset_id=asset_id, action=action, site=disp)
        _bump(con)
    knowledge.invalidate()
    return {"asset_id": asset_id, "action": action, "site": disp}


# ------------------------------------------------------------------ edit / archive
EDITABLE = {"po_no", "grn_no", "type", "model", "make", "vendor", "credit_period", "foc", "remarks", "department", "erp_asset_code"}


def edit(con, asset_id, changes: dict, expected_version=None, reason=None) -> dict:
    bad = set(changes) - EDITABLE
    if bad:
        raise OpError(f"Not editable here: {', '.join(sorted(bad))}")
    k = knowledge.kb(con)
    with db.transaction(con):
        a = get(con, asset_id)
        _check_version(a, expected_version)
        upd, touched, evs = {}, [], []
        ctx = {"make": changes.get("make", a["make_raw"]), "model": changes.get("model", a["model_raw"])}
        for f, v in changes.items():
            if f in ("po_no", "grn_no"):
                val, st = value_state(v)
                if st == "missing":
                    raise OpError(f"{FIELD_LABEL[f]} is required")
                old = a[f] or PLACEHOLDER_LABEL.get(a[f.replace("_no", "_state")], "")
                upd.update({f: val, f.replace("_no", "_state"): st})
                evs.append((f, old, val or PLACEHOLDER_LABEL.get(st)))
                touched.append(f)
            elif f in ("type", "model", "make", "vendor"):
                val, st = value_state(v)
                if st == "missing":
                    raise OpError(f"{FIELD_LABEL[f]} is required")
                s = k.standardise(f, v, ctx) if val else {"standard": None}
                upd.update({f + "_raw": clean(v), f + "_std": s["standard"] or val, f + "_choice": "standardised" if val else st})
                evs.append((f, a[f + "_raw"], clean(v)))
                touched.append(f)
            elif f == "credit_period":
                days, st = parse_credit(v)
                upd.update(credit_raw=clean(v) or None, credit_days=days, credit_state=st)
                evs.append((f, a["credit_raw"], clean(v)))
                touched.append("credit")
            elif f == "foc":
                upd.update(foc_raw=clean(v) or None, foc_class=parse_foc(v))
                evs.append((f, a["foc_raw"], clean(v)))
                touched.append("foc")
            elif f == "remarks":
                upd["remarks"] = str(v).strip() if v is not None else None
                evs.append((f, a["remarks"], upd["remarks"]))
                touched.append(f)
            else:
                upd[f] = clean(v) or None
                evs.append((f, a[f], upd[f]))
                touched.append(f)
        evs = [e for e in evs if (e[1] or "") != (e[2] or "")]
        if not evs:
            return {"asset_id": asset_id, "changed": 0}
        upd["manual_fields"] = _mark_manual(a, *touched)
        _update(con, a, upd)
        for f, old, new in evs:
            event(con, asset_id, "edit", f, old, new, note=reason)
        db.audit(con, "op_edit", asset_id=asset_id, fields=[e[0] for e in evs], reason=reason)
        _bump(con)
    knowledge.invalidate()
    return {"asset_id": asset_id, "changed": len(evs)}


def set_review(con, asset_id, flags: list[str], note=None) -> dict:
    with db.transaction(con):
        a = get(con, asset_id)
        prev = a["review_flags"]
        _update(con, a, {"review_flags": json.dumps(sorted(set(flags)))})
        event(con, asset_id, "edit", "review_flags", prev, a["review_flags"], note=note)
        _bump(con)
    return {"asset_id": asset_id, "review_flags": flags}


def archive(con, asset_id, reason: str, expected_version=None, restore=False) -> dict:
    if not clean(reason):
        raise OpError("A reason is required")
    with db.transaction(con):
        a = get(con, asset_id)
        _check_version(a, expected_version)
        if restore:
            if a["status"] != "archived":
                raise OpError("Asset is not archived")
            _update(con, a, {"status": "active", "archive_reason": None})
            event(con, asset_id, "archive", "restored", "archived", "active", note=reason)
        else:
            if a["status"] != "active":
                raise OpError(f"Asset is {a['status']}")
            _update(con, a, {"status": "archived", "archive_reason": reason})
            event(con, asset_id, "archive", "archived", "active", "archived", note=reason)
        db.audit(con, "op_archive", asset_id=asset_id, restore=restore, reason=reason)
        _bump(con)
    return {"asset_id": asset_id, "status": "active" if restore else "archived"}


def resolve_conflict(con, conflict_id: int, keep: str, note=None) -> dict:
    """keep = 'manual' (default safe choice) or 'import' (apply the imported value)."""
    with db.transaction(con):
        c = con.execute("SELECT * FROM op_conflict WHERE id=?", (conflict_id,)).fetchone()
        if not c or c["status"] != "open":
            raise OpError("Conflict not found or already resolved")
        a = get(con, c["asset_id"])
        if keep == "import":
            from .sync import apply_field
            apply_field(con, a, c["field"], json.loads(c["import_value"]), source_ref=c["source_ref"], force=True)
            status = "accepted_import"
        else:
            status = "kept_manual"
        con.execute("UPDATE op_conflict SET status=?, resolved_at=? WHERE id=?", (status, db.now(), conflict_id))
        event(con, c["asset_id"], "correction", "conflict_" + status, c["manual_value"], c["import_value"], source="manual", note=note,
              details={"field": c["field"], "source_ref": c["source_ref"]})
        _bump(con)
    return {"id": conflict_id, "status": status}
