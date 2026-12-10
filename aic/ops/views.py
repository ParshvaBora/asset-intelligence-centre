"""Read side of the operational layer: list/search/filter/sort, asset profile,
Visualize analytics (sections A-J) and operational action items.

Every chart value carries a `f` filter object that reproduces the exact records
behind it in the Asset Management list (drill-down).
"""
from __future__ import annotations

import datetime as dt
import json
import statistics
from collections import Counter, defaultdict

from .. import db
from ..domain.text import compact, norm
from .parse import FOC_LABEL, PLACEHOLDER_LABEL, credit_band
from .service import LOG_LABEL, OP_LABEL, PROC_FINAL, PROC_HISTORICAL, PROC_STAGES, proc_label, site_status

STAGE_INDEX = {s: i for i, s in enumerate(PROC_STAGES)}


def _d(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(str(s)[:19]) if len(str(s)) > 10 else dt.datetime.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def _days_between(a, b) -> float | None:
    da, dbb = _d(a), _d(b)
    if not da or not dbb:
        return None
    return round((dbb - da).total_seconds() / 86400, 1)


def _now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _disp(v, state):
    if v:
        return v
    return PLACEHOLDER_LABEL.get(state) or ("Missing" if state in (None, "missing") else state)


class Ops:
    def __init__(self, con):
        self.con = con
        self.now = _now()
        self.events: dict[str, list[dict]] = defaultdict(list)
        for e in db.rows(con, "SELECT * FROM op_event ORDER BY id"):
            self.events[e["asset_id"]].append(e)
        self.conflicts = Counter(r[0] for r in con.execute("SELECT asset_id FROM op_conflict WHERE status='open'"))
        self.link_cands = Counter(r[0] for r in con.execute("SELECT asset_id FROM op_link_candidate WHERE status='open'"))
        self._site_status: dict[str, str] = {}
        # which import keys are present in the CURRENT version of each source file
        self.current_keys = {"PO:" + r[0] for r in con.execute("SELECT po_line_key FROM po_line")}
        self.current_keys |= {"DO:" + r[0] for r in con.execute("SELECT do_line_key FROM do_line")}
        try:
            from ..analytics import engine as _an
            self.current_keys |= {"REG:" + a["asset_key"] for a in _an.get(con).assets if not a.get("missing_from_latest")}
        except Exception:
            pass
        self.rows = [self._row(dict(r)) for r in con.execute("SELECT * FROM op_asset WHERE status!='merged' ORDER BY seq")]

    def _ss(self, name):
        if name not in self._site_status:
            self._site_status[name] = site_status(self.con, name)
        return self._site_status[name]

    def _row(self, a: dict) -> dict:
        ev = self.events.get(a["asset_id"], [])
        stage_at = {}
        for e in ev:
            if e["category"] == "procurement" and e["event_type"] == "stage" and not e["reverted"] and e["new"] in STAGE_INDEX \
                    and "date_inferred" not in (e["details_json"] or ""):
                stage_at[STAGE_INDEX[e["new"]]] = e["effective_at"]
        log_at = {}
        for e in ev:
            if e["category"] == "logistics" and (e["cycle"] or 0) == a["log_cycle"]:
                log_at[e["event_type"]] = e["effective_at"]
        stage = a["proc_stage"]
        created_ev = next((e for e in ev if e["category"] == "create"), None)
        added_at = (created_ev["effective_at"] if created_ev and created_ev["effective_at"] else a["created_at"])
        flags = json.loads(a["review_flags"] or "[]")
        dq = []
        hist = a["proc_stage"] == PROC_HISTORICAL
        if a["po_state"] != "value" and not (hist and a["po_state"] in (None, "missing")):
            dq.append(f"PO number {_disp(None, a['po_state']).lower()}")
        if a["grn_state"] != "value" and not (hist and a["grn_state"] in (None, "missing")):
            dq.append(f"GRN {_disp(None, a['grn_state']).lower()}")
        for f in ("type", "make", "model", "vendor"):
            if not (a[f + "_std"] or a[f + "_raw"]):
                dq.append(f"{f.title()} missing")
            elif a[f + "_choice"] in ("pending", "not_assigned", "not_applicable"):
                dq.append(f"{f.title()} {PLACEHOLDER_LABEL[a[f + '_choice']].lower()}")
        if flags:
            dq.append("Flagged for review: " + ", ".join(flags))
        if self.conflicts.get(a["asset_id"]):
            dq.append(f"{self.conflicts[a['asset_id']]} import conflict(s)")
        if self.link_cands.get(a["asset_id"]):
            dq.append(f"{self.link_cands[a['asset_id']]} possible link(s) to imported records")
        if a["site_state"] == "awaiting_verification":
            dq.append("Located - site awaiting verification")
        if a["credit_state"] in ("unclassified", "multiple"):
            dq.append("Credit period needs review")
        import_keys = [k for k in [a["source_key"], *json.loads(a["linked_keys"] or "[]")] if k and k[:3] in ("PO:", "DO:", "REG")]
        if not import_keys:
            currency = "manual"
        elif any(k in self.current_keys for k in import_keys):
            currency = "current"
        else:
            currency = "old"
            src = {"PO": "PO", "DO": "DO", "RE": "master asset"}[import_keys[0][:2]]
            dq.append(f"Not in the latest {src} file - kept as an old record")
        since = a["op_status_since"]
        cur_site = a["confirmed_site"]
        return {
            "asset_id": a["asset_id"], "version": a["version"], "origin": a["origin"], "status": a["status"], "currency": currency,
            "archive_reason": a["archive_reason"], "source_key": a["source_key"], "erp_asset_code": a["erp_asset_code"],
            "type": a["type_std"] or a["type_raw"] or "—", "type_raw": a["type_raw"],
            "make": a["make_std"] or a["make_raw"] or "—", "make_raw": a["make_raw"],
            "model": a["model_std"] or a["model_raw"] or "—", "model_raw": a["model_raw"],
            "vendor": a["vendor_std"] or a["vendor_raw"] or "—", "vendor_raw": a["vendor_raw"],
            "po_no": a["po_no"], "po_display": _disp(a["po_no"], a["po_state"]), "po_state": a["po_state"],
            "grn_no": a["grn_no"], "grn_display": _disp(a["grn_no"], a["grn_state"]), "grn_state": a["grn_state"],
            "credit_raw": a["credit_raw"], "credit_days": a["credit_days"], "credit_state": a["credit_state"],
            "credit_band": credit_band(a["credit_days"], a["credit_state"]),
            "foc_raw": a["foc_raw"], "foc_class": a["foc_class"], "foc_label": FOC_LABEL.get(a["foc_class"] or "missing", a["foc_class"]),
            "remarks": a["remarks"], "department": a["department"] or "—", "qty": a["qty"],
            "proc_stage": stage, "proc_label": proc_label(stage), "proc_basis": a["proc_basis"],
            "proc_final": stage >= PROC_FINAL, "proc_historical": stage == PROC_HISTORICAL,
            "proc_next": PROC_STAGES[stage + 1] if 0 <= stage < PROC_FINAL else None,
            "proc_times": {PROC_STAGES[k]: v for k, v in sorted(stage_at.items())},
            "proc_stage_at": a["proc_stage_at"], "days_in_proc_stage": _days_between(a["proc_stage_at"], self.now) if 0 <= stage < PROC_FINAL else None,
            "log_enabled": stage in (PROC_FINAL, PROC_HISTORICAL), "log_stage": a["log_stage"], "log_label": LOG_LABEL[a["log_stage"]],
            "log_cycle": a["log_cycle"], "log_times": log_at, "log_stage_at": a["log_stage_at"],
            "log_origin": a["log_origin"], "log_destination": a["log_destination"], "log_transporter": a["log_transporter"],
            "log_vehicle": a["log_vehicle"], "log_eta": a["log_eta"],
            "days_in_transit": _days_between(a["log_stage_at"], self.now) if a["log_stage"] in ("dispatched", "in_transit") else None,
            "eta_passed": bool(a["log_eta"] and a["log_stage"] in ("dispatched", "in_transit") and a["log_eta"][:10] < self.now[:10]),
            "op_status": a["op_status"], "op_label": OP_LABEL.get(a["op_status"], a["op_status"]), "op_since": since,
            "op_source": a["op_status_source"], "days_in_status": _days_between(since, self.now) if since else None,
            "intended_site": a["intended_site"], "confirmed_site": cur_site, "previous_site": a["previous_site"],
            "site_state": a["site_state"], "site_status": self._ss(cur_site or a["intended_site"]) if (cur_site or a["intended_site"]) else "n/a",
            "site": cur_site or a["intended_site"] or "Unallocated",
            "site_allocated_at": a["site_allocated_at"], "site_arrived_at": a["site_arrived_at"], "site_confirmed_at": a["site_confirmed_at"],
            "review_flags": flags, "dq": dq, "dq_count": len(dq), "conflicts": self.conflicts.get(a["asset_id"], 0),
            "link_candidates": self.link_cands.get(a["asset_id"], 0),
            "physical_verified": bool(cur_site and a["site_state"] == "confirmed" and a["log_stage"] == "located"),
            "created_at": a["created_at"], "added_at": added_at, "updated_at": a["updated_at"],
            "manual_fields": json.loads(a["manual_fields"] or "[]"),
        }

    # ------------------------------------------------------------------ list
    FILTERS = {"proc": "proc_stage", "log": "log_stage", "op": "op_status", "site": "site", "site_state": "site_state",
               "site_status": "site_status", "dept": "department", "type": "type", "make": "make", "model": "model",
               "vendor": "vendor", "foc": "foc_class", "credit": "credit_band", "origin": "origin", "status": "status", "currency": "currency",
               "po_state": "po_state", "grn_state": "grn_state"}
    SEARCH = ("asset_id", "erp_asset_code", "po_no", "grn_no", "type", "type_raw", "make", "make_raw", "model", "model_raw",
              "vendor", "vendor_raw", "remarks", "department", "intended_site", "confirmed_site", "previous_site", "credit_raw", "foc_raw")
    SORTS = {
        "recent": (lambda r: (r["created_at"], r["asset_id"]), True), "oldest": (lambda r: (r["created_at"], r["asset_id"]), False),
        "updated": (lambda r: r["updated_at"], True), "proc": (lambda r: (r["proc_stage"], r["created_at"]), False),
        "site": (lambda r: (r["site"] or "~").upper(), False), "dept": (lambda r: (r["department"] or "~").upper(), False),
        "proc_pending": (lambda r: r["days_in_proc_stage"] if r["days_in_proc_stage"] is not None else -1, True),
        "idle": (lambda r: (r["days_in_status"] or -1) if r["op_status"] == "idle" else -2, True),
        "type": (lambda r: r["type"].upper(), False), "make": (lambda r: r["make"].upper(), False), "model": (lambda r: r["model"].upper(), False),
        "asset_id": (lambda r: r["asset_id"], False),
    }

    DQ_PRED = {"any": lambda r: r["dq_count"] > 0, "review": lambda r: bool(r["review_flags"]),
               "placeholder": lambda r: r["po_state"] in ("pending", "not_assigned") or r["grn_state"] in ("pending", "not_assigned"),
               "conflict": lambda r: r["conflicts"] > 0, "link": lambda r: r["link_candidates"] > 0,
               "no_site": lambda r: not (r["confirmed_site"] or r["intended_site"]),
               "awaiting_verification": lambda r: r["site_state"] == "awaiting_verification",
               "eta_passed": lambda r: r["eta_passed"], "not_assessed": lambda r: r["op_status"] == "not_assessed",
               "physical": lambda r: r["physical_verified"], "allocated": lambda r: bool(r["confirmed_site"] or r["intended_site"]),
               "inactive_site": lambda r: r["site_status"] == "inactive"}

    def filter(self, f: dict) -> list[dict]:
        res = self.rows
        status = f.get("status") or ["active"]
        res = [r for r in res if r["status"] in status]
        if not f.get("currency"):  # old records (no longer in the latest files) live in Total assets unless asked for
            res = [r for r in res if r["currency"] != "old"]
        for k, col in self.FILTERS.items():
            if k == "status":
                continue
            vals = f.get(k)
            if vals:
                vs = {str(v) for v in (vals if isinstance(vals, list) else [vals])}
                res = [r for r in res if str(r[col]) in vs]
        dqf = f.get("dq") or []
        for d in dqf:
            pred = self.DQ_PRED.get(d)
            if pred:
                res = [r for r in res if pred(r)]
        for k, col, cmp in (("created_from", "added_at", "ge"), ("created_to", "added_at", "le"),
                            ("updated_from", "updated_at", "ge"), ("updated_to", "updated_at", "le")):
            v = f.get(k)
            if v:
                res = [r for r in res if r[col] and ((r[col][:10] >= v) if cmp == "ge" else (r[col][:10] <= v))]
        if f.get("min_days_stage"):
            n = float(f["min_days_stage"])
            res = [r for r in res if (r["days_in_proc_stage"] or -1) >= n]
        if f.get("min_days_status"):
            n = float(f["min_days_status"])
            res = [r for r in res if (r["days_in_status"] or -1) >= n]
        if f.get("min_days_transit"):
            n = float(f["min_days_transit"])
            res = [r for r in res if (r["days_in_transit"] or -1) >= n]
        q = (f.get("q") or "").strip()
        if q:
            terms = [norm(t) for t in q.split() if t.strip()]
            cterms = [compact(t) for t in q.split() if t.strip()]

            def hit(r):
                blob = norm(" ".join(str(r.get(x) or "") for x in self.SEARCH))
                cblob = compact(blob)
                return all(t in blob or (c and c in cblob) for t, c in zip(terms, cterms))
            res = [r for r in res if hit(r)]
        return res

    def list(self, f: dict, sort="recent", page=1, size=50) -> dict:
        res = self.filter(f)
        key, rev = self.SORTS.get(sort, self.SORTS["recent"])
        res = sorted(res, key=key, reverse=rev)
        size = max(10, min(int(size or 50), 500))
        pages = max(1, -(-len(res) // size))
        page = max(1, min(int(page or 1), pages))
        return {"rows": res[(page - 1) * size: page * size], "total": len(res), "page": page, "pages": pages, "size": size,
                "all_total": sum(1 for r in self.rows if r["status"] == "active" and r["currency"] != "old"),
                "old_hidden": 0 if f.get("currency") else self.old_count()}

    def options(self) -> dict:
        allact = [r for r in self.rows if r["status"] == "active"]
        cur = [r for r in allact if r["currency"] != "old"]
        o = {}
        for k, col in self.FILTERS.items():
            c = Counter(str(r[col]) for r in (allact if k == "currency" else cur))
            o[k] = [{"value": v, "count": n, "label": self._label(k, v)} for v, n in sorted(c.items(), key=lambda x: (self._order(k, x[0]), x[0]))]
        o["status"] = [{"value": "active", "label": "Active records"}, {"value": "archived", "label": "Archived"}]
        o["dq_counts"] = {k: sum(1 for r in cur if p(r)) for k, p in self.DQ_PRED.items()}
        # department x working-status counts for the dashboard heat map (top departments by size)
        depts = [d for d, _ in Counter(str(r["department"]) for r in cur).most_common(6)]
        sts = ["active", "idle", "maintenance", "inactive", "not_assessed"]
        cell = Counter((str(r["department"]), r["op_status"]) for r in cur)
        o["dept_status"] = {"departments": depts, "statuses": sts, "cells": [[cell[(d, s)] for s in sts] for d in depts]}
        o["total_current"] = len(cur)
        return o

    @staticmethod
    def _label(k, v):
        if k == "proc":
            return proc_label(int(v))
        if k == "log":
            return LOG_LABEL.get(v, v)
        if k == "op":
            return OP_LABEL.get(v, v)
        if k == "foc":
            return FOC_LABEL.get(v, v)
        if k in ("po_state", "grn_state"):
            what = "PO" if k == "po_state" else "GRN"
            return {"value": f"{what} recorded", "pending": f"{what} pending", "not_assigned": f"{what} not assigned",
                    "not_applicable": f"{what} not applicable", "missing": f"{what} missing", "None": f"{what} missing"}.get(v, v)
        if k == "currency":
            return {"current": "In latest files", "manual": "Added manually", "old": "Old (not in latest files)"}.get(v, v)
        if k == "site_state":
            return {"none": "No site", "intended": "Intended only", "awaiting_verification": "Awaiting verification", "confirmed": "Confirmed"}.get(v, v)
        return v

    @staticmethod
    def _order(k, v):
        if k == "proc":
            return int(v)
        if k == "log":
            return ["none", "dispatched", "in_transit", "located"].index(v) if v in ("none", "dispatched", "in_transit", "located") else 9
        return 0

    # ------------------------------------------------------------------ detail
    def detail(self, asset_id) -> dict | None:
        r = next((x for x in self.rows if x["asset_id"] == asset_id), None)
        if r is None:
            row = self.con.execute("SELECT * FROM op_asset WHERE asset_id=?", (asset_id,)).fetchone()
            if not row:
                return None
            r = self._row(dict(row))
        evs = list(self.events.get(asset_id, []))
        merged = [x[0] for x in self.con.execute("SELECT asset_id FROM op_asset WHERE merged_into=?", (asset_id,))]
        for m in merged:
            evs += [{**e, "from_merged": m} for e in self.events.get(m, [])]
        evs.sort(key=lambda e: (e["at"], e["id"]))
        raw = dict(self.con.execute("SELECT * FROM op_asset WHERE asset_id=?", (asset_id,)).fetchone())
        sources = []
        for sk in ([raw["source_key"]] if raw["source_key"] else []) + json.loads(raw["linked_keys"] or "[]"):
            sources.append(self._source_ref(sk))
        # time in each status (from status events)
        st_ev = [e for e in evs if e["category"] == "status"]
        durations = []
        for a_, b_ in zip(st_ev, st_ev[1:] + [None]):
            durations.append({"status": a_["new"], "from": a_["effective_at"], "to": b_["effective_at"] if b_ else None,
                              "days": _days_between(a_["effective_at"], b_["effective_at"] if b_ else self.now)})
        return {**r, "events": evs, "sources": sources, "merged_records": merged, "status_durations": durations,
                "conflicts_list": db.rows(self.con, "SELECT * FROM op_conflict WHERE asset_id=? ORDER BY id DESC", (asset_id,)),
                "link_candidates_list": db.rows(self.con, "SELECT * FROM op_link_candidate WHERE asset_id=? ORDER BY id DESC", (asset_id,)),
                "transfers": [e for e in evs if e["category"] == "site"],
                "raw_record": {k: raw[k] for k in ("type_raw", "type_std", "make_raw", "make_std", "model_raw", "model_std", "vendor_raw", "vendor_std",
                                                   "type_choice", "make_choice", "model_choice", "vendor_choice")}}

    def _source_ref(self, sk: str) -> dict:
        kind, key = sk.split(":", 1)
        if kind == "PO":
            p = self.con.execute("SELECT p.po_no, p.po_line_no, p.sheet_name, p.row_num, b.file_name AS original_name, b.as_of_date FROM po_line p JOIN import_batch b ON b.batch_id=p.batch_id WHERE p.po_line_key=?", (key,)).fetchone()
            return {"key": sk, "kind": "PO line", **(dict(p) if p else {"missing": "No longer present in current PO imports"})}
        o = self.con.execute("""SELECT o.asset_id, o.snapshot_date, s.sheet_name, s.row_num, b.file_name AS original_name FROM asset_obs o
                                JOIN source_row s ON s.row_id=o.row_id JOIN import_batch b ON b.batch_id=o.batch_id
                                WHERE o.identity_key=? ORDER BY o.snapshot_date DESC LIMIT 1""", (key,)).fetchone()
        return {"key": sk, "kind": "Asset register", **(dict(o) if o else {"missing": "Not present in current register imports"})}

    # ------------------------------------------------------------------ Visualize
    def _act(self):
        return [r for r in self.rows if r["status"] == "active" and r["currency"] != "old"]

    def old_count(self) -> int:
        return sum(1 for r in self.rows if r["status"] == "active" and r["currency"] == "old")

    def kpis(self) -> list[dict]:
        rows = self._act()
        now = dt.date.today()
        this_m = now.strftime("%Y-%m")
        prev_m = (now.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
        sites_active = {r["site"] for r in rows if r["site"] != "Unallocated" and r["site_status"] == "active"}
        sites_inactive = {r["site"] for r in rows if r["site"] != "Unallocated" and r["site_status"] == "inactive"}

        def k(id_, label, val, f, note=""):
            return {"id": id_, "label": label, "value": val, "f": f, "note": note}
        c = Counter(r["op_status"] for r in rows)
        return [
            k("total", "Total asset records", len(rows), {}, "Planned (procurement) + physical records; PO lines count once regardless of qty"),
            k("physical", "Verified physical assets", sum(r["physical_verified"] for r in rows), {"dq": ["physical"]}, "Located at a confirmed site"),
            k("planned", "Planned / in procurement", sum(0 <= r["proc_stage"] < PROC_FINAL for r in rows), {"proc": ["0", "1", "2"]}),
            k("active", "Active", c["active"], {"op": ["active"]}), k("inactive", "Inactive", c["inactive"], {"op": ["inactive"]}),
            k("idle", "Idle", c["idle"], {"op": ["idle"]}), k("maintenance", "Under maintenance", c["maintenance"], {"op": ["maintenance"]}),
            k("not_assessed", "Awaiting status assessment", c["not_assessed"], {"op": ["not_assessed"]}),
            k("awaiting_proc", "Awaiting procurement completion", sum(0 <= r["proc_stage"] < PROC_FINAL for r in rows), {"proc": ["0", "1", "2"]}),
            k("awaiting_dispatch", "Awaiting dispatch", sum(r["proc_stage"] == PROC_FINAL and r["log_stage"] == "none" for r in rows), {"proc": ["3"], "log": ["none"]}),
            k("in_transit", "Dispatched / in transit", sum(r["log_stage"] in ("dispatched", "in_transit") for r in rows), {"log": ["dispatched", "in_transit"]}),
            k("located", "Located", sum(r["log_stage"] == "located" for r in rows), {"log": ["located"]}),
            k("allocated", "Allocated to a site", sum(bool(r["confirmed_site"] or r["intended_site"]) for r in rows), {"dq": ["allocated"]}),
            k("unallocated", "Unallocated", sum(not (r["confirmed_site"] or r["intended_site"]) for r in rows), {"dq": ["no_site"]}),
            k("sites_active", "Active sites (with assets)", len(sites_active), {"site_status": ["active"]}),
            k("sites_inactive", "Inactive sites (with assets)", len(sites_inactive), {"site_status": ["inactive"]}),
            k("old", "Old records (not in latest files)", self.old_count(), {"currency": ["old"]}, "Imported records whose source line is no longer in the current PO, DO or master asset file. Kept, never deleted."),
            k("added_this", f"Added this month ({this_m})", sum(r["added_at"][:7] == this_m for r in rows), {"created_from": this_m + "-01"}),
            k("added_prev", f"Added previous month ({prev_m})", sum(r["added_at"][:7] == prev_m for r in rows),
              {"created_from": prev_m + "-01", "created_to": prev_m + "-31"}, "By first evidence date: entry date for manual records, document/snapshot date for imported ones"),
        ]

    @staticmethod
    def _group(rows, key, f_key, label=None, extra_f=None):
        c = Counter(r[key] for r in rows)
        return [{"label": (label(v) if label else str(v)), "value": n, "f": {**(extra_f or {}), f_key: [str(v)]}}
                for v, n in c.most_common()]

    def _stack(self, rows, row_key, row_f, col_key, col_f, col_label=None, top=15):
        top_rows = [v for v, _ in Counter(r[row_key] for r in rows).most_common(top)]
        cols = [v for v, _ in Counter(r[col_key] for r in rows).most_common()]
        data = []
        for rv in top_rows:
            sub = [r for r in rows if r[row_key] == rv]
            cc = Counter(r[col_key] for r in sub)
            data.append({"label": str(rv), "total": len(sub), "f": {row_f: [str(rv)]},
                         "parts": [{"key": str(cv), "label": col_label(cv) if col_label else str(cv), "value": cc.get(cv, 0),
                                    "f": {row_f: [str(rv)], col_f: [str(cv)]}} for cv in cols]})
        return {"series": [{"key": str(cv), "label": col_label(cv) if col_label else str(cv)} for cv in cols], "rows": data}

    def visualize(self) -> dict:
        rows = self._act()
        opl = lambda v: OP_LABEL.get(v, v)  # noqa: E731
        out = {"generated_at": self.now, "kpis": self.kpis()}
        # B status analysis
        out["status"] = {
            "doughnut": self._group(rows, "op_status", "op", opl),
            "by_dept": self._stack(rows, "department", "dept", "op_status", "op", opl),
            "by_site": self._stack(rows, "site", "site", "op_status", "op", opl),
            "by_type": self._stack(rows, "type", "type", "op_status", "op", opl, 12),
            "by_make": self._stack(rows, "make", "make", "op_status", "op", opl, 12),
            "durations": self._durations(rows),
        }
        # C site allocation
        site_tbl = []
        for s, grp in sorted(_groupby(rows, "site").items(), key=lambda x: -len(x[1])):
            c = Counter(r["op_status"] for r in grp)
            site_tbl.append({"site": s, "status": grp[0]["site_status"], "total": len(grp),
                             "confirmed": sum(r["site_state"] == "confirmed" for r in grp),
                             "intended_only": sum(r["site_state"] == "intended" for r in grp),
                             "awaiting_verification": sum(r["site_state"] == "awaiting_verification" for r in grp),
                             "in_transit_to": sum(r["log_stage"] in ("dispatched", "in_transit") and r["intended_site"] == s for r in grp),
                             **{k: c.get(k, 0) for k in OP_LABEL}, "f": {"site": [s]}})
        out["sites"] = {"table": site_tbl,
                        "inactive_site_assets": sum(r["site_status"] == "inactive" for r in rows),
                        "awaiting_verification": sum(r["site_state"] == "awaiting_verification" for r in rows)}
        # D department analysis
        out["departments"] = {"stack": self._stack(rows, "department", "dept", "type", "type", None, 20),
                              "tree": self._tree(rows)}
        # E procurement pipeline
        out["procurement"] = self._procurement(rows)
        # F logistics
        out["logistics"] = self._logistics(rows)
        # G monthly comparison
        out["monthly"] = self.monthly()
        # H make / model / vendor intelligence
        out["mmv"] = {
            "makes": self._group(rows, "make", "make")[:20],
            "models": [{"label": f"{m} ({mk})", "value": n, "f": {"model": [m], "make": [mk]}}
                       for (m, mk), n in Counter((r["model"], r["make"]) for r in rows).most_common(20)],
            "vendors": self._stack([r for r in rows if r["vendor"] != "—"], "vendor", "vendor", "proc_stage", "proc", lambda v: proc_label(int(v)), 15),
        }
        # I commercial
        bands = ["Immediate / 0 days", "1-30 days", "31-45 days", "46-60 days", "61-90 days", ">90 days", "Advance",
                 "Pending", "Not Assigned", "Not Applicable", "Multiple values (review)", "Unclassified (review)", "Missing"]
        cb = Counter(r["credit_band"] for r in rows)
        days = [r["credit_days"] for r in rows if r["credit_days"] is not None]
        out["commercial"] = {
            "credit_bands": [{"label": b, "value": cb[b], "f": {"credit": [b]}} for b in bands if cb.get(b)],
            "credit_median_days": statistics.median(days) if days else None, "credit_coverage": f"{len(days)} of {len(rows)} records have a numeric credit period",
            "foc": self._group(rows, "foc_class", "foc", lambda v: FOC_LABEL.get(v, v)),
            "note": "Credit periods are shown as recorded. Payment due dates are not inferred (invoice dates are not captured). FOC meaning is pending business confirmation.",
        }
        # J action centre
        out["actions"] = self.actions()
        return out

    def _durations(self, rows):
        out = []
        for s in ("active", "inactive", "idle", "maintenance"):
            vals = [r["days_in_status"] for r in rows if r["op_status"] == s and r["days_in_status"] is not None]
            out.append({"status": OP_LABEL[s], "n": len(vals), "median_days": statistics.median(vals) if vals else None,
                        "max_days": max(vals) if vals else None, "f": {"op": [s]}})
        return out

    def _tree(self, rows):
        tree = {}
        for r in rows:
            n = tree
            for lvl in (r["department"], r["type"], r["make"], r["model"]):
                n = n.setdefault(lvl, {"_n": 0})
                n["_n"] += 1

        def conv(d, path):
            keys = ("dept", "type", "make", "model")
            out = []
            for k_, v in sorted(d.items(), key=lambda x: -x[1]["_n"] if x[0] != "_n" else 0):
                if k_ == "_n":
                    continue
                p = path + [k_]
                out.append({"label": k_, "value": v["_n"], "f": {keys[i]: [x] for i, x in enumerate(p)}, "children": conv(v, p)})
            return out
        return conv(tree, [])

    def _procurement(self, rows):
        tracked = [r for r in rows if r["proc_stage"] != PROC_HISTORICAL]
        stage_counts = [{"label": proc_label(i), "value": sum(r["proc_stage"] == i for r in tracked), "f": {"proc": [str(i)]}} for i in range(4)]
        stage_counts.append({"label": "Pre-existing (not tracked)", "value": sum(r["proc_stage"] == PROC_HISTORICAL for r in rows), "f": {"proc": ["-1"]}})
        bands = [(0, 7, "0-7 d"), (7, 30, "8-30 d"), (30, 90, "31-90 d"), (90, 10 ** 6, ">90 d")]
        ageing = []
        for i in range(3):
            sub = [r for r in tracked if r["proc_stage"] == i and r["days_in_proc_stage"] is not None]
            ageing.append({"stage": PROC_STAGES[i], "bands": [{"label": lab, "value": sum(lo <= r["days_in_proc_stage"] < hi or (lo == 0 and r["days_in_proc_stage"] < 7 and hi == 7) for r in sub),
                                                             "f": {"proc": [str(i)], "min_days_stage": lo}} for lo, hi, lab in bands]})

        def span(a, b):
            vals = []
            for r in tracked:
                ta, tb = r["proc_times"].get(a), r["proc_times"].get(b)
                d = _days_between(ta, tb)
                if d is not None and d >= 0:
                    vals.append(d)
            return {"from": a, "to": b, "n": len(vals), "median_days": statistics.median(vals) if vals else None,
                    "p90_days": sorted(vals)[int(0.9 * (len(vals) - 1))] if vals else None}
        spans = [span("PO Initiated", "PO Done"), span("PO Done", "PI Received"), span("PI Received", "DO Done"), span("PO Done", "DO Done")]
        return {"stages": stage_counts, "ageing": ageing, "spans": spans,
                "by_vendor": self._stack([r for r in tracked if r["vendor"] != "—"], "vendor", "vendor", "proc_stage", "proc", lambda v: proc_label(int(v)), 15),
                "by_dept": self._stack(tracked, "department", "dept", "proc_stage", "proc", lambda v: proc_label(int(v)), 15),
                "note": "Durations use milestone timestamps. Imported milestones use source document dates where present; otherwise they are excluded from durations."}

    def _logistics(self, rows):
        en = [r for r in rows if r["log_enabled"]]
        stages = [{"label": LOG_LABEL[s], "value": sum(r["log_stage"] == s for r in en), "f": {"log": [s], "proc": ["3", "-1"]}}
                  for s in ("none", "dispatched", "in_transit", "located")]
        transit = [r for r in en if r["log_stage"] in ("dispatched", "in_transit")]
        dl = []
        for r in en:
            a, b = r["log_times"].get("dispatched"), r["log_times"].get("located")
            d = _days_between(a, b)
            if d is not None and d >= 0:
                dl.append(d)
        return {"stages": stages, "in_transit": len(transit), "eta_passed": sum(r["eta_passed"] for r in transit),
                "transit_ageing": [{"label": lab, "value": sum(lo <= (r["days_in_transit"] or 0) < hi for r in transit),
                                    "f": {"log": ["dispatched", "in_transit"], "min_days_transit": lo}}
                                   for lo, hi, lab in ((0, 3, "0-2 d"), (3, 7, "3-6 d"), (7, 15, "7-14 d"), (15, 10 ** 6, "15+ d"))],
                "transporters": [{"label": t or "Not recorded", "value": n} for t, n in Counter(r["log_transporter"] for r in transit).most_common(10)],
                "dispatch_to_located": {"n": len(dl), "median_days": statistics.median(dl) if dl else None},
                "movements": sum(r["log_cycle"] for r in en)}

    # ------------------------------------------------------------------ monthly comparison (event replay)
    def state_at(self, when: str) -> dict:
        """Reconstruct counts at `when` (YYYY-MM-DD end of day) by replaying dated events. Only recorded history is used."""
        end = when + " 23:59:59"
        counts = Counter()
        n = 0
        for aid, evs in self.events.items():
            evs_ = [e for e in evs if e["effective_at"] <= end]
            if not evs_ or not any(e["category"] == "create" for e in evs_):
                continue
            if any(e["category"] == "archive" and e["event_type"] == "archived" for e in evs_) and not \
                    any(e["category"] == "archive" and e["event_type"] == "restored" and e["id"] > max(x["id"] for x in evs_ if x["event_type"] == "archived") for e in evs_):
                continue
            n += 1
            stage, log, st = None, "none", "not_assessed"
            hist = any(e["category"] == "create" and e["new"] == "register" for e in evs_)
            for e in sorted(evs_, key=lambda e: (e["effective_at"], e["id"])):
                if e["category"] == "procurement" and e["event_type"] == "stage" and not e["reverted"] and e["new"] in STAGE_INDEX:
                    stage = max(stage if stage is not None else -1, STAGE_INDEX[e["new"]])
                elif e["category"] == "correction" and e["event_type"] == "procurement_correction":
                    stage = STAGE_INDEX.get(e["new"], 3 if e["new"] == "DO Received" else -1)
                elif e["category"] == "logistics":
                    log = e["event_type"]
                elif e["category"] == "status":
                    st = {v: k for k, v in OP_LABEL.items()}.get(e["new"], st)
            counts["records"] += 1
            counts["op_" + st] += 1
            counts["log_" + log] += 1
            if hist and stage is None:
                counts["proc_historical"] += 1
            elif stage is not None:
                counts["proc_" + str(stage)] += 1
        return dict(counts)

    def monthly(self, months: int = 12, start: str | None = None, end: str | None = None) -> dict:
        first = self.con.execute("SELECT MIN(effective_at) FROM op_event").fetchone()[0]
        if not first:
            return {"available": False, "reason": "No history recorded yet"}
        today = dt.date.today()
        ends = []
        m = today.replace(day=1)
        for i in range(months):
            nxt = (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
            ends.append((m.strftime("%Y-%m"), min(nxt - dt.timedelta(days=1), today).isoformat()))
            m = (m - dt.timedelta(days=1)).replace(day=1)
        ends.reverse()
        series = []
        for ym, e in ends:
            if e < first[:10]:
                series.append({"month": ym, "available": False})
                continue
            s = self.state_at(e)
            ev_in = [x for evs in self.events.values() for x in evs if x["effective_at"][:7] == ym]
            s.update({"month": ym, "available": True, "as_of": e,
                      "added": sum(1 for x in ev_in if x["category"] == "create"),
                      "proc_completed": sum(1 for x in ev_in if x["category"] == "procurement" and x["new"] == "DO Done" and not x["reverted"]),
                      "located_events": sum(1 for x in ev_in if x["category"] == "logistics" and x["event_type"] == "located"),
                      "dispatched_events": sum(1 for x in ev_in if x["category"] == "logistics" and x["event_type"] == "dispatched"),
                      "status_changes": sum(1 for x in ev_in if x["category"] == "status")})
            series.append(s)
        cur, prev = series[-1], series[-2] if len(series) > 1 else {"available": False}
        custom = None
        if start and end:
            a_, b_ = self.state_at(start), self.state_at(end)
            custom = {"start": start, "end": end, "start_state": a_, "end_state": b_,
                      "available": start >= first[:10]}
        return {"available": True, "first_event": first, "series": series, "current": cur, "previous": prev, "custom": custom,
                "method": "Month-end states are replayed from dated, recorded events (manual changes and import evidence dates). "
                          "Months before the first recorded event are shown as unavailable - they are not back-filled from the current list.",
                "snapshots": db.rows(self.con, "SELECT day, taken_at FROM op_snapshot ORDER BY day DESC LIMIT 60")}

    # ------------------------------------------------------------------ action items
    def actions(self) -> list[dict]:
        rows = self._act()
        out = []

        def add(pri, key, title, n, f, why):
            if n:
                out.append({"priority": pri, "key": key, "title": title, "count": n, "f": f, "why": why})
        add("P1", "eta_passed", "In transit past ETA", sum(r["eta_passed"] for r in rows), {"dq": ["eta_passed"]}, "Expected arrival date has passed")
        add("P1", "inactive_site", "Assets at inactive sites", sum(r["site_status"] == "inactive" and r["log_stage"] == "located" for r in rows),
            {"dq": ["inactive_site"], "log": ["located"]}, "Candidates for redeployment or return")
        add("P2", "transit_long", "Dispatched / in transit for 7+ days", sum((r["days_in_transit"] or 0) >= 7 for r in rows),
            {"log": ["dispatched", "in_transit"], "min_days_transit": 7}, "Confirm arrival or update the movement")
        add("P2", "proc_stuck", "Procurement stage unchanged for 30+ days", sum((r["days_in_proc_stage"] or 0) >= 30 for r in rows),
            {"proc": ["0", "1", "2"], "min_days_stage": 30}, "Follow up with purchase / vendor")
        add("P2", "awaiting_verification", "Located - site awaiting verification", sum(r["site_state"] == "awaiting_verification" for r in rows),
            {"dq": ["awaiting_verification"]}, "Confirm the actual site")
        add("P2", "awaiting_dispatch", "DO received but not dispatched", sum(r["proc_stage"] == PROC_FINAL and r["log_stage"] == "none" for r in rows),
            {"proc": ["3"], "log": ["none"]}, "Arrange dispatch")
        add("P2", "idle_30", "Idle for 30+ days", sum(r["op_status"] == "idle" and (r["days_in_status"] or 0) >= 30 for r in rows),
            {"op": ["idle"], "min_days_status": 30}, "Redeploy, off-hire or dispose")
        add("P3", "conflicts", "Import values conflicting with manual edits", sum(r["conflicts"] > 0 for r in rows), {"dq": ["conflict"]}, "Choose which value is right")
        add("P3", "links", "Possible links between manual and imported records", sum(r["link_candidates"] > 0 for r in rows), {"dq": ["link"]}, "Approve or reject to avoid double counting")
        add("P3", "not_assessed", "Located but status not assessed", sum(r["op_status"] == "not_assessed" and r["log_stage"] == "located" for r in rows),
            {"op": ["not_assessed"], "log": ["located"]}, "Record Active / Inactive / Idle / Maintenance")
        add("P4", "placeholders", "PO or GRN pending / not assigned", sum(r["po_state"] in ("pending", "not_assigned") or r["grn_state"] in ("pending", "not_assigned") for r in rows),
            {"dq": ["placeholder"]}, "Fill in when available")
        add("P4", "review", "Values flagged for review", sum(bool(r["review_flags"]) for r in rows), {"dq": ["review"]}, "Confirm standardised names")
        return out

    def snapshot(self):
        """Record today's KPIs (prospective history for month-on-month comparison)."""
        day = dt.date.today().isoformat()
        m = {k["id"]: k["value"] for k in self.kpis()}
        self.con.execute("INSERT OR REPLACE INTO op_snapshot(day, metrics_json, taken_at) VALUES (?,?,?)", (day, json.dumps(m), _now()))


def _groupby(rows, key):
    d = defaultdict(list)
    for r in rows:
        d[r[key]].append(r)
    return d


_CACHE: dict = {}


def get(con) -> Ops:
    ver = (db.get_state(con, "ops_version", "0"), db.get_state(con, "build_version", "0"), dt.datetime.now().strftime("%Y-%m-%d %H:%M")[:15])  # refresh ages every 10 min
    o = _CACHE.get(ver)
    if o is None:
        _CACHE.clear()
        o = _CACHE[ver] = Ops(con)
    return o
