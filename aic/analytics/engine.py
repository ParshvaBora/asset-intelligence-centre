"""Semantic / calculation layer. Every number shown in the UI comes from here.

Current state is reconstructed *as of* a reporting date from dated snapshots
(never from row order). Each metric carries its definition, population,
coverage and a drill predicate so every KPI reconciles to exact records.
"""
from __future__ import annotations

import datetime as dt
import json
import statistics
from collections import Counter, defaultdict

from .. import db, paths
from ..domain.text import compact, norm
from ..reconciliation import podo

HEADLINE_PRIORITY = ["retired", "in_transit", "breakdown", "maintenance", "confirmed_idle", "confirmed_working",
                     "confirmed_available", "committed", "ambiguous", "unknown"]
HEADLINE_DOC = ("Mutually exclusive headline status, first match wins: retired > in transit > breakdown > maintenance > "
                "confirmed idle > confirmed working > confirmed available > committed (on hire) > ambiguous label > unknown. "
                "Underlying dimensions remain independent.")
VERIFIED_ID_CLASSES = ("asset_id", "serial_make", "registration", "chassis")


def _days(a: str | None, b: str | None) -> int | None:
    if not a or not b:
        return None
    try:
        return (dt.date.fromisoformat(b[:10]) - dt.date.fromisoformat(a[:10])).days
    except ValueError:
        return None


class UnionFind:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


_CACHE: dict = {}


def get(con, as_of: str | None = None) -> "Analytics":
    ver = (db.get_state(con, "build_version", "0"), db.get_state(con, "decision_version", "0"), as_of)
    a = _CACHE.get(ver)
    if a is None:
        _CACHE.clear()
        a = _CACHE[ver] = Analytics(con, as_of)
    return a


class Analytics:
    def __init__(self, con, as_of: str | None = None):
        self.con = con
        self.settings = paths.settings()
        snaps = [r[0] for r in con.execute("SELECT DISTINCT snapshot_date FROM asset_obs WHERE snapshot_date IS NOT NULL ORDER BY 1")]
        self.snapshot_dates = snaps
        self.as_of = as_of or (snaps[-1] if snaps else dt.date.today().isoformat())
        self.sites = {r["site_key"]: dict(r) for r in con.execute("SELECT * FROM site")}
        uf = UnionFind()
        for r in con.execute("SELECT key_a, key_b FROM match_decision WHERE kind='asset_same' AND active=1"):
            uf.union(r["key_a"], r["key_b"])
        self.uf = uf
        self.obs = db.rows(con, "SELECT * FROM asset_obs WHERE snapshot_date <= ? ORDER BY snapshot_date, obs_id", (self.as_of,))
        self.future_obs = con.execute("SELECT COUNT(*) FROM asset_obs WHERE snapshot_date > ?", (self.as_of,)).fetchone()[0]
        self.assets = self._current_assets()
        self._recon = None

    # ------------------------------------------------------------ reconstruction
    def _current_assets(self) -> list[dict]:
        by_key: dict[str, list[dict]] = defaultdict(list)
        for o in self.obs:
            by_key[self.uf.find(o["identity_key"])].append(o)
        latest_snapshot = max((o["snapshot_date"] for o in self.obs), default=None)
        # "latest" is the latest master FILE (batch) on/before as-of, not the latest row date:
        # a register with a per-row date column must not make most of its own rows look missing
        latest_batches = {r[0] for r in self.con.execute(
            "SELECT batch_id FROM import_batch WHERE role='asset' AND status='committed' AND as_of_date=("
            "SELECT MAX(as_of_date) FROM import_batch WHERE role='asset' AND status='committed' AND as_of_date<=?)", (self.as_of,))}
        stale_days = int(self.settings["stale_allocation_days"])
        out = []
        for key, os_ in by_key.items():
            last_date = max(o["snapshot_date"] for o in os_)
            latest = [o for o in os_ if o["snapshot_date"] == last_date]
            first = latest[0]
            sites_now = sorted({o["site_key"] for o in latest if o["site_key"]})
            conflicts = []
            if len(sites_now) > 1:
                alloc, site_key = "conflicting", None
                conflicts.append(f"Assigned to {len(sites_now)} sites in the same snapshot ({last_date}): " + "; ".join(sites_now))
            elif sites_now:
                alloc, site_key = "allocated", sites_now[0]
            else:
                unalloc = any(json.loads(o["extra_json"] or "{}").get("unallocated_label") for o in latest)
                alloc, site_key = ("unallocated" if unalloc else "unknown"), None
            makes = {o["make_canonical"] or o["make_raw"] for o in latest if (o["make_canonical"] or o["make_raw"])}
            if len(makes) > 1:
                conflicts.append("Conflicting make in same snapshot: " + ", ".join(sorted(makes)))
            serials = {compact(o["serial_no"]) for o in latest if o["serial_no"]}
            if len(serials) > 1:
                conflicts.append("Conflicting serial numbers in same snapshot")
            # history & transfers
            hist = []
            for d in sorted({o["snapshot_date"] for o in os_}):
                s = sorted({o["site_key"] for o in os_ if o["snapshot_date"] == d and o["site_key"]})
                hist.append({"date": d, "sites": s, "status": next((o["status_raw"] for o in os_ if o["snapshot_date"] == d), None)})
            transfers = sum(1 for a, b in zip(hist, hist[1:]) if a["sites"] and b["sites"] and a["sites"] != b["sites"])
            # idle interval (lower bound from consecutive idle snapshots)
            idle_since = None
            if first["usage"] == "confirmed_idle":
                idle_since = last_date
                for h_date in sorted({o["snapshot_date"] for o in os_}, reverse=True):
                    if all(o["usage"] == "confirmed_idle" for o in os_ if o["snapshot_date"] == h_date):
                        idle_since = h_date
                    else:
                        break
            headline = "unknown"
            if first["lifecycle"] == "retired":
                headline = "retired"
            elif first["in_transit"]:
                headline = "in_transit"
            elif first["op_condition"] in ("breakdown", "maintenance"):
                headline = first["op_condition"]
            elif first["usage"] in ("confirmed_idle", "confirmed_working"):
                headline = first["usage"]
            elif first["availability"] in ("confirmed_available", "committed"):
                headline = first["availability"]
            elif first["status_method"] == "ambiguous_status_needs_mapping":
                headline = "ambiguous"
            site = self.sites.get(site_key) if site_key else None
            role = first["entity_role"] or ""
            deployable = True if (role in ("equipment", "vehicle", "vehicle_or_equipment") or role.startswith("converted_")) else \
                (False if role in ("component", "attachment") else None)
            verified = first["identity_class"] in VERIFIED_ID_CLASSES
            a = {
                "asset_key": key, "display_id": first["asset_id"] or first["serial_no"] or first["registration_no"] or first["chassis_no"] or f"(row {first['row_id']})",
                "identity_class": first["identity_class"], "verified_identity": verified,
                "merged_keys": sorted({o["identity_key"] for o in os_}) if len({o["identity_key"] for o in os_}) > 1 else [],
                "asset_id": first["asset_id"], "serial_no": first["serial_no"], "registration_no": first["registration_no"],
                "chassis_no": first["chassis_no"], "description": first["description"],
                "type_raw": first["type_raw"], "type": first["type_canonical"] or (f"Unmapped: {first['type_raw']}" if first["type_raw"] else "Unknown type"),
                "type_canonical": first["type_canonical"], "family": first["family"] or "Unknown family", "entity_role": role or "unknown",
                "deployable": deployable,
                "make_raw": first["make_raw"], "make": first["make_canonical"] or (f"{first['make_raw']} (unverified)" if first["make_raw"] and first["make_role"] not in ("placeholder", "status", "capacity", "missing") else "Unknown make"),
                "make_class": (first["make_method"] or "").split(":")[0],
                "model": first["model"] or "Unknown model", "capacity": first["capacity"],
                "capacity_value": first["capacity_value"], "capacity_unit": first["capacity_unit"],
                "department": first["department"] or "Unknown department", "sbu": first["sbu"],
                "site_key": site_key, "site": (site["display_name"] if site else ({"conflicting": "Conflicting sites", "unallocated": "Unallocated (per source)"}.get(alloc, "Unknown site"))),
                "site_status": (site["status"] if site else "unknown") if site_key else "n/a",
                "allocation_status": alloc, "allocation_date": first["allocation_date"],
                "status_raw": first["status_raw"], "op_condition": first["op_condition"] or "unknown",
                "availability": first["availability"] or "unknown", "usage": first["usage"] or "unknown",
                "in_transit": bool(first["in_transit"]), "lifecycle": first["lifecycle"] or "unknown",
                "headline": headline, "ownership": first["ownership"] or "unknown",
                "acquisition_value": first["acquisition_value"], "acquisition_date": first["acquisition_date"],
                "last_observed": last_date, "first_observed": min(o["snapshot_date"] for o in os_),
                "observations": len(os_), "latest_rows": len(latest),
                "days_since_observed": _days(last_date, self.as_of),
                "allocation_age_days": _days(first["allocation_date"], self.as_of),
                "missing_from_latest": bool(latest_batches) and not any(o["batch_id"] in latest_batches for o in os_),
                "stale": (_days(last_date, self.as_of) or 0) > stale_days,
                "idle_since": idle_since, "idle_days_lower_bound": _days(idle_since, self.as_of) if idle_since else None,
                "transfers": transfers, "history": hist, "conflicts": conflicts,
                "row_ids": [o["row_id"] for o in os_],
            }
            out.append(a)
        out.sort(key=lambda x: (x["site"], x["type"], x["display_id"]))
        return out

    # ------------------------------------------------------------ filters
    FILTER_FIELDS = ["site", "site_status", "department", "family", "type", "make", "model", "allocation_status",
                     "headline", "op_condition", "availability", "usage", "ownership", "identity_class", "make_class"]

    def filtered(self, f: dict | None) -> list[dict]:
        if not f:
            return self.assets
        res = self.assets
        for k, vals in f.items():
            if k not in self.FILTER_FIELDS or not vals:
                continue
            vs = set(vals if isinstance(vals, list) else [vals])
            res = [a for a in res if str(a.get(k)) in vs]
        q = (f.get("q") or "").strip() if isinstance(f.get("q"), str) else ""
        if q:
            qn = norm(q)
            res = [a for a in res if qn in norm(" ".join(str(a.get(x) or "") for x in
                   ("display_id", "asset_id", "serial_no", "registration_no", "chassis_no", "description", "type", "make", "model", "site", "department", "type_raw", "make_raw")))]
        return res

    def filter_options(self, f: dict | None = None) -> dict:
        """Cascading options: each field's options computed with all *other* filters applied."""
        opts = {}
        for fld in self.FILTER_FIELDS:
            other = {k: v for k, v in (f or {}).items() if k != fld}
            c = Counter(str(a.get(fld)) for a in self.filtered(other))
            opts[fld] = sorted(c.items(), key=lambda x: (-x[1], x[0]))
        return opts

    # ------------------------------------------------------------ KPI layer
    def metric(self, mid, label, value, unit, definition, population, status="ok", coverage=None, drill=None, numerator=None, denominator=None):
        return {"id": mid, "label": label, "value": value, "unit": unit, "definition": definition, "population": population,
                "status": status, "coverage": coverage, "drill": drill, "numerator": numerator, "denominator": denominator,
                "as_of": self.as_of}

    @staticmethod
    def unavailable(mid, label, missing, definition=""):
        return {"id": mid, "label": label, "value": None, "status": "unavailable", "unit": None,
                "definition": definition, "missing": missing, "display": f"Unavailable — missing {missing}"}

    DRILLS = {
        "verified_assets": lambda a: a["verified_identity"],
        "unresolved_identity": lambda a: not a["verified_identity"],
        "deployable": lambda a: a["verified_identity"] and a["deployable"] is True,
        "allocated": lambda a: a["verified_identity"] and a["allocation_status"] == "allocated",
        "alloc_unknown": lambda a: a["verified_identity"] and a["allocation_status"] == "unknown",
        "unallocated": lambda a: a["verified_identity"] and a["allocation_status"] == "unallocated",
        "conflicting": lambda a: a["allocation_status"] == "conflicting",
        "site_active": lambda a: a["verified_identity"] and a["allocation_status"] == "allocated" and a["site_status"] == "active",
        "site_inactive": lambda a: a["verified_identity"] and a["allocation_status"] == "allocated" and a["site_status"] in ("inactive", "closed"),
        "site_status_unknown": lambda a: a["verified_identity"] and a["allocation_status"] == "allocated" and a["site_status"] not in ("active", "inactive", "closed"),
        "confirmed_idle": lambda a: a["verified_identity"] and a["usage"] == "confirmed_idle",
        "confirmed_working": lambda a: a["verified_identity"] and a["usage"] == "confirmed_working",
        "confirmed_available": lambda a: a["verified_identity"] and a["availability"] == "confirmed_available",
        "maintenance": lambda a: a["verified_identity"] and a["op_condition"] in ("maintenance", "breakdown"),
        "in_transit": lambda a: a["verified_identity"] and a["in_transit"],
        "usage_unknown": lambda a: a["verified_identity"] and a["usage"] == "unknown" and a["headline"] not in ("retired",),
        "stale": lambda a: a["verified_identity"] and a["stale"],
        "missing_from_latest": lambda a: a["verified_identity"] and a["missing_from_latest"],
        "retired": lambda a: a["lifecycle"] == "retired",
    }

    def drill(self, key: str, f: dict | None = None) -> list[dict]:
        pred = self.DRILLS.get(key)
        rows = self.filtered(f)
        return [a for a in rows if pred(a)] if pred else rows

    def overview(self, f: dict | None = None) -> dict:
        A = self.filtered(f)
        V = [a for a in A if a["verified_identity"]]
        n = len(V)
        cnt = lambda k: sum(1 for a in A if self.DRILLS[k](a))
        latest_batches = db.rows(self.con, "SELECT batch_id FROM import_batch WHERE role='asset' AND status='committed' AND as_of_date=(SELECT MAX(as_of_date) FROM import_batch WHERE role='asset' AND status='committed' AND as_of_date<=?)", (self.as_of,))
        reg_rows = 0
        if latest_batches:
            reg_rows = self.con.execute(f"SELECT COUNT(*) FROM source_row WHERE kind='data' AND batch_id IN ({','.join(str(b['batch_id']) for b in latest_batches)})").fetchone()[0]
        status_known = sum(1 for a in V if a["headline"] not in ("unknown", "ambiguous"))
        deploy_known = sum(1 for a in V if a["deployable"] is not None)
        alloc_known = sum(1 for a in V if a["allocation_status"] in ("allocated", "unallocated"))
        k = []
        if not self.obs:
            k.append(self.unavailable("verified_assets", "Verified physical assets", "asset management / site allocation import"))
        else:
            k += [
                self.metric("register_rows", "Register rows (latest snapshot)", reg_rows, "rows", "Valid data rows in the latest asset snapshot on/before as-of, excluding headers, subtotals, blanks and notes. NOT an asset count.", "Latest asset snapshot file(s)", drill=None),
                self.metric("verified_assets", "Verified physical assets", n, "assets", "Distinct canonical identities established by asset ID, make-scoped serial, registration or chassis, observed on/before as-of. User-approved merges applied.", "All asset observations ≤ as-of (filters applied)", drill="verified_assets"),
                self.metric("unresolved_identity", "Unresolved identity records", len(A) - n, "records", "Register rows with no reliable identifier. Shown separately; never counted as physical assets.", "Same", drill="unresolved_identity"),
                self.metric("identity_coverage", "Identity coverage", round(100 * n / len(A), 1) if A else None, "%", "Verified identities / (verified + unresolved records).", "Same", numerator=n, denominator=len(A), drill="unresolved_identity"),
                self.metric("deployable", "Standalone deployable equipment", sum(1 for a in V if a["deployable"] is True), "assets",
                            "Verified assets whose type is a standalone machine/vehicle (not component, attachment or accessory).", "Verified assets",
                            status="ok" if deploy_known else "unavailable", coverage=f"{deploy_known}/{n} have a known equipment role", drill="deployable"),
                self.metric("allocated", "Allocated (current site known)", cnt("allocated"), "assets", "Verified assets with exactly one site in their latest observation ≤ as-of.", "Verified assets", drill="allocated", coverage=f"Allocation coverage {round(100 * alloc_known / n, 1) if n else 0}% ({alloc_known}/{n})"),
                self.metric("alloc_unknown", "Allocation unknown", cnt("alloc_unknown"), "assets", "Site blank or placeholder. Not treated as verified unallocated.", "Verified assets", drill="alloc_unknown"),
                self.metric("unallocated", "Unallocated (per source label)", cnt("unallocated"), "assets", "Site field explicitly says unallocated.", "Verified assets", drill="unallocated"),
                self.metric("conflicting", "Conflicting current site", cnt("conflicting"), "assets", "Same identity at 2+ sites in one snapshot. Counted once, in this bucket.", "All identities", drill="conflicting"),
                self.metric("site_active", "At active sites", cnt("site_active"), "assets", "Allocated verified assets whose site status is active. Not utilisation.", "Allocated verified assets", drill="site_active"),
                self.metric("site_inactive", "At inactive / closed sites", cnt("site_inactive"), "assets", "Allocated verified assets at sites recorded inactive or closed. Potential review, not proof of idleness.", "Allocated verified assets", drill="site_inactive"),
                self.metric("site_status_unknown", "At sites with unknown status", cnt("site_status_unknown"), "assets", "Site status not recorded.", "Allocated verified assets", drill="site_status_unknown"),
                self.metric("confirmed_working", "Confirmed working", cnt("confirmed_working"), "assets", "Explicit working/operational status in latest observation.", "Verified assets", drill="confirmed_working", coverage=f"Status coverage {round(100 * status_known / n, 1) if n else 0}%"),
                self.metric("confirmed_idle", "Confirmed idle", cnt("confirmed_idle"), "assets", "Explicit idle/standby status only. Unknown usage is NOT idle.", "Verified assets", drill="confirmed_idle"),
                self.metric("confirmed_available", "Confirmed available", cnt("confirmed_available"), "assets", "Explicit available/free status.", "Verified assets", drill="confirmed_available"),
                self.metric("maintenance", "Maintenance / breakdown", cnt("maintenance"), "assets", "Explicit maintenance or breakdown status.", "Verified assets", drill="maintenance"),
                self.metric("in_transit", "In transit", cnt("in_transit"), "assets", "Explicit in-transit / mobilising status.", "Verified assets", drill="in_transit"),
                self.metric("usage_unknown", "Usage unknown", cnt("usage_unknown"), "assets", "No explicit working/idle evidence.", "Verified assets", drill="usage_unknown"),
                self.metric("stale", "Stale observations", cnt("stale"), "assets", f"Last observation older than {self.settings['stale_allocation_days']} days before as-of.", "Verified assets", drill="stale"),
                self.metric("missing_from_latest", "Missing from latest snapshot", cnt("missing_from_latest"), "assets", "Seen in an earlier snapshot but absent from the latest one (possible disposal, transfer out, or export gap).", "Verified assets", drill="missing_from_latest"),
            ]
        k.append(self.unavailable("utilisation", "Actual utilisation", "running / productive hours and scheduled hours (telematics or log sheets)",
                                  "Productive hours / scheduled or available hours for the same scope and period."))
        k.append(self.unavailable("nbv", "Net book value / idle capital", "fixed-asset register with capitalised cost, depreciation and NBV"))
        sites_by_status = Counter(s["status"] for s in self.sites.values())
        dept = Counter(a["department"] for a in V)
        site_c = Counter(a["site"] for a in V if a["allocation_status"] == "allocated")
        alloc_total = sum(site_c.values())
        top_sites = [{"site": s, "assets": c, "share_of_allocated": round(100 * c / alloc_total, 1) if alloc_total else None,
                      "status": self.sites.get(norm(s), {}).get("status", "unknown")} for s, c in site_c.most_common()]
        headline = Counter(a["headline"] for a in V)
        return {"as_of": self.as_of, "snapshot_dates": self.snapshot_dates, "future_observations_excluded": self.future_obs,
                "kpis": k, "sites_by_status": dict(sites_by_status), "department": dept.most_common(),
                "top_sites": top_sites, "headline": [(h, headline.get(h, 0)) for h in HEADLINE_PRIORITY if headline.get(h)],
                "headline_doc": HEADLINE_DOC, "procurement": self.procurement_summary(), "freshness": self.freshness(),
                "exceptions": self.exception_counts()}

    # ------------------------------------------------------------ trees
    TREES = {
        "dept": ("Organisation → Department → Type → Make → Model → Asset", ["department", "type", "make", "model"]),
        "site": ("Organisation → Site → Department → Type → Asset", ["site", "department", "type"]),
        "family": ("Family → Type → Brand → Model → Asset", ["family", "type", "make", "model"]),
        "status": ("Site → Allocation status → Headline status → Asset", ["site", "allocation_status", "headline"]),
    }

    def tree(self, kind: str, f: dict | None = None) -> dict:
        title, levels = self.TREES.get(kind, self.TREES["dept"])
        A = self.filtered(f)
        root = {"label": "Organisation" if kind != "family" else "All equipment", "count": len(A), "children": {}}
        for a in A:
            node = root
            for lv in levels:
                lab = str(a.get(lv))
                node = node["children"].setdefault(lab, {"label": lab, "level": lv, "count": 0, "children": {}})
                node["count"] += 1
            node.setdefault("assets", []).append({"k": a["asset_key"], "id": a["display_id"], "v": a["verified_identity"],
                                                   "raw": f"{a['type_raw'] or ''} / {a['make_raw'] or ''} / {a['model']}"})

        def finish(n):
            ch = sorted(n["children"].values(), key=lambda x: (-x["count"], x["label"]))
            n["children"] = [finish(c) for c in ch]
            return n
        unverified = sum(1 for a in A if not a["verified_identity"])
        return {"title": title, "root": finish(root), "note": f"Counts are current observations as of {self.as_of}; each identity appears once (conflicting-site assets sit under 'Conflicting sites'). "
                f"{unverified} unresolved-identity records are included and flagged."}

    # ------------------------------------------------------------ sites
    def site_table(self, f: dict | None = None) -> dict:
        A = [a for a in self.filtered(f) if a["verified_identity"]]
        by = defaultdict(list)
        for a in A:
            by[a["site"]].append(a)
        recon = self.recon()
        pend_by_site = defaultdict(list)
        for r in recon:
            if r.get("pending_issue") and r["stage"] not in ("cancelled",):
                pend_by_site[r["site_key"]].append(r)
        allocated_total = sum(len(v) for k, v in by.items() if v and v[0]["allocation_status"] == "allocated")
        rows = []
        for site, L in by.items():
            sk = L[0]["site_key"]
            t = Counter(a["type"] for a in L)
            m = Counter(a["make"] for a in L)
            rows.append({"site": site, "site_key": sk, "status": L[0]["site_status"], "assets": len(L),
                         "share_of_allocated_pct": round(100 * len(L) / allocated_total, 1) if allocated_total and L[0]["allocation_status"] == "allocated" else None,
                         "types": len(t), "top_types": ", ".join(f"{k} ({v})" for k, v in t.most_common(3)),
                         "makes": len(m), "confirmed_working": sum(a["usage"] == "confirmed_working" for a in L),
                         "confirmed_idle": sum(a["usage"] == "confirmed_idle" for a in L),
                         "available": sum(a["availability"] == "confirmed_available" for a in L),
                         "maintenance": sum(a["op_condition"] in ("maintenance", "breakdown") for a in L),
                         "usage_unknown": sum(a["usage"] == "unknown" for a in L),
                         "stale": sum(a["stale"] for a in L), "transferred_in_history": sum(a["transfers"] > 0 for a in L),
                         "median_allocation_age_days": statistics.median([a["allocation_age_days"] for a in L if a["allocation_age_days"] is not None]) if any(a["allocation_age_days"] is not None for a in L) else None,
                         "pending_po_lines": len(pend_by_site.get(sk, [])) if sk else None,
                         "last_observed": max(a["last_observed"] for a in L)})
        rows.sort(key=lambda r: -r["assets"])
        return {"rows": rows, "denominator_note": "Share = site assets / all allocated verified assets in scope (conflicting and unknown excluded from denominator)."}

    def heatmap(self, rows_field="site", cols_field="type", f: dict | None = None, top=25):
        A = [a for a in self.filtered(f) if a["verified_identity"]]
        rc = Counter(a[rows_field] for a in A)
        cc = Counter(a[cols_field] for a in A)
        rlab = [k for k, _ in rc.most_common(top)]
        clab = [k for k, _ in cc.most_common(top)]
        m = defaultdict(int)
        for a in A:
            m[(a[rows_field], a[cols_field])] += 1
        other_r = len(rc) - len(rlab)
        return {"rows": rlab, "cols": clab, "cells": [[m[(r, c)] for c in clab] for r in rlab],
                "row_totals": [rc[r] for r in rlab], "col_totals": [cc[c] for c in clab],
                "omitted": {"rows": other_r, "cols": len(cc) - len(clab)}}

    # ------------------------------------------------------------ procurement
    def recon(self):
        if self._recon is None:
            self._recon = podo.reconcile_lines(self.con, self.as_of)
        return self._recon

    def procurement_summary(self) -> dict:
        R = self.recon()
        if not R:
            return {"available": False, "missing": "PO released import"}
        dos = db.rows(self.con, "SELECT l.link_class, COUNT(*) n FROM po_do_link l GROUP BY 1")
        by_uom = defaultdict(lambda: defaultdict(float))
        for r in R:
            u = r["uom"] or "(no UOM)"
            for fld in ("net_ordered", "issued", "dispatched", "received", "pending_issue", "excess_issue"):
                if r.get(fld) is not None:
                    by_uom[u][fld] += r[fld]
        n_do = self.con.execute("SELECT COUNT(DISTINCT do_no), COUNT(*) FROM do_line").fetchone()
        return {"available": True,
                "po_documents": len({r["po_no"] for r in R}), "po_lines": len(R),
                "do_documents": n_do[0], "do_lines": n_do[1],
                "stages": Counter(r["stage"] for r in R).most_common(),
                "link_classes": {d["link_class"]: d["n"] for d in dos},
                "quantities_by_uom": {u: dict(v) for u, v in by_uom.items()},
                "do_available": n_do[1] > 0}

    def lead_times(self) -> list[dict]:
        R = self.recon()
        pairs = [("PO date → first DO", "po_date", "first_do_date"), ("DO → first dispatch", "first_do_date", "first_dispatch_date"),
                 ("Dispatch → receipt", "first_dispatch_date", "first_receipt_date")]
        out = []
        for lab, a, b in pairs:
            vals, invalid, missing = [], 0, 0
            for r in R:
                d = _days(r.get(a), r.get(b))
                if d is None:
                    missing += 1
                elif d < 0:
                    invalid += 1
                else:
                    vals.append(d)
            q = None
            if len(vals) >= 2:
                qs = statistics.quantiles(vals, n=20, method="inclusive")
                q = {"p25": qs[4], "median": statistics.median(vals), "p75": qs[14], "p90": qs[17]}
            elif vals:
                q = {"median": vals[0]}
            out.append({"stage": lab, "n": len(vals), "missing": missing, "invalid_negative": invalid, "stats": q,
                        "grain": "PO line (first linked event)", "values": sorted(vals)})
        return out

    def commitment(self) -> dict:
        R = self.recon()
        by_cur = defaultdict(float)
        cov = {"eligible": 0, "with_rate": 0}
        for r in R:
            if r["stage"] == "cancelled" or not r.get("pending_issue"):
                continue
            cov["eligible"] += 1
            if r["commitment"] is not None:
                cov["with_rate"] += 1
                by_cur[r["currency"] or self.settings["currency"] + " (assumed)"] += r["commitment"]
        return {"by_currency": dict(by_cur), "coverage": cov,
                "definition": "Outstanding (not yet DO-issued) net quantity × PO line rate, per currency. Taxes as recorded in rate; not fleet value; not converted across currencies."}

    def vendor_table(self):
        R = self.recon()
        by = defaultdict(list)
        for r in R:
            by[r["vendor"] or "(blank)"].append(r)
        out = []
        for v, L in by.items():
            lt = [_days(r["po_date"], r["first_do_date"]) for r in L]
            lt = [x for x in lt if x is not None and x >= 0]
            out.append({"vendor": v, "po_documents": len({r["po_no"] for r in L}), "po_lines": len(L),
                        "lines_pending_issue": sum(1 for r in L if (r.get("pending_issue") or 0) > 0 and r["stage"] != "cancelled"),
                        "lines_excess": sum(1 for r in L if (r.get("excess_issue") or 0) > 0),
                        "median_po_to_do_days": statistics.median(lt) if len(lt) >= 5 else None,
                        "lead_time_note": None if len(lt) >= 5 else f"insufficient data (n={len(lt)}<5)"})
        return sorted(out, key=lambda x: -x["po_lines"])

    def do_table(self):
        return db.rows(self.con, "SELECT d.*, l.po_line_key, l.link_class, l.method, l.evidence, l.uom_compatible FROM do_line d LEFT JOIN po_do_link l USING(do_line_key) ORDER BY d.do_no, d.do_line_no")

    # ------------------------------------------------------------ redeployment
    def redeployment(self) -> dict:
        pool = [a for a in self.assets if a["verified_identity"] and a["headline"] not in ("retired", "breakdown", "maintenance")
                and a["deployable"] is not False
                and (a["usage"] == "confirmed_idle" or a["availability"] == "confirmed_available" or a["site_status"] in ("inactive", "closed"))]
        for a in pool:
            a_basis = []
            if a["usage"] == "confirmed_idle":
                a_basis.append("confirmed idle")
            if a["availability"] == "confirmed_available":
                a_basis.append("confirmed available")
            if a["site_status"] in ("inactive", "closed"):
                a_basis.append(f"site {a['site_status']}")
            a["pool_basis"] = ", ".join(a_basis)
        open_lines = [r for r in self.recon() if r["stage"] not in ("cancelled", "received_complete") and (r.get("pending_issue") or 0) > 0 and r["type_canonical"]]
        cands = []
        use = Counter()
        for r in open_lines:
            for a in pool:
                if a["type_canonical"] != r["type_canonical"]:
                    continue
                if r["make_canonical"] and a["make"] and norm(r["make_canonical"]) == norm(a["make"]) and r["model"] and compact(r["model"]) == compact(a["model"]):
                    comp = "plausible — same make & exact model; verify condition, commitments, transport"
                    rank = 1
                elif r["capacity_value"] is not None and a["capacity_value"] is not None and r["capacity_unit"] == a["capacity_unit"]:
                    if a["capacity_value"] >= r["capacity_value"]:
                        comp, rank = "plausible — same type, capacity ≥ required; review", 2
                    else:
                        comp, rank = "incompatible — capacity below requirement", 9
                else:
                    comp, rank = "insufficient specifications to compare (same type only)", 5
                use[a["asset_key"]] += 1 if rank < 9 else 0
                gross = r["rate"] if (r["rate"] is not None and rank < 5) else None
                cands.append({"po_line_key": r["po_line_key"], "po_no": r["po_no"], "line": r["po_line_no"], "po_site": r["site_raw"],
                              "required": f"{r['type_canonical']} / {r['make_canonical'] or '?'} / {r['model'] or '?'}",
                              "pending_qty": r["pending_issue"], "asset_key": a["asset_key"], "asset": a["display_id"],
                              "asset_desc": f"{a['type']} / {a['make']} / {a['model']}", "asset_site": a["site"],
                              "pool_basis": a["pool_basis"], "compatibility": comp, "rank": rank,
                              "gross_potential_per_unit": gross, "currency": r["currency"]})
        for c in cands:
            c["asset_also_candidate_for"] = max(use[c["asset_key"]] - 1, 0)
        cands.sort(key=lambda c: (c["rank"], c["po_no"]))
        return {"pool": [{k: a[k] for k in ("asset_key", "display_id", "type", "make", "model", "capacity", "site", "site_status", "headline", "pool_basis", "last_observed", "idle_days_lower_bound")} for a in pool],
                "candidates": cands,
                "note": "Candidate pool only — no verified demand/target data, so no surplus or shortage is claimed. Gross potential is the PO unit rate before transfer, repair, logistics and contractual costs; it is NOT a saving. Released POs may carry contractual commitments. Human verification required; nothing is cancelled automatically.",
                "demand_data": False}

    # ------------------------------------------------------------ freshness / quality
    def freshness(self) -> list[dict]:
        out = []
        for r in db.rows(self.con, "SELECT role, MAX(as_of_date) as_of, MAX(imported_at) imported, COUNT(*) n FROM import_batch WHERE status='committed' GROUP BY role"):
            r["age_days"] = _days(r["as_of"], self.as_of)
            out.append(r)
        return out

    def exception_counts(self) -> dict:
        dq = dict(self.con.execute("SELECT severity, COUNT(*) FROM data_quality_issue GROUP BY severity").fetchall())
        return {"dq": dq, "conflicting_assets": sum(1 for a in self.assets if a["conflicts"]),
                "review_vocab": self.con.execute("SELECT COUNT(*) FROM vocab_obs WHERE match_class IN ('review','unknown','ambiguous') AND field IN ('make','type','status')").fetchone()[0]}

    def duplicate_candidates(self) -> list[dict]:
        """Possible duplicate identities: review only, never auto-merged."""
        rejected = {(r["key_a"], r["key_b"]) for r in self.con.execute("SELECT key_a,key_b FROM match_decision WHERE kind='asset_different' AND active=1")}
        idx = defaultdict(set)
        for a in self.assets:
            if not a["verified_identity"]:
                continue
            if a["serial_no"]:
                idx[("serial", compact(a["serial_no"]))].add(a["asset_key"])
            if a["registration_no"]:
                idx[("registration", compact(a["registration_no"]))].add(a["asset_key"])
            if a["asset_id"]:
                idx[("asset_id_compact", compact(a["asset_id"]).lstrip("0"))].add(a["asset_key"])
        byk = {a["asset_key"]: a for a in self.assets}
        out = []
        for (kind, val), keys in idx.items():
            if len(keys) < 2 or len(val) < 3:
                continue
            ks = sorted(keys)
            for i in range(len(ks)):
                for j in range(i + 1, len(ks)):
                    if (ks[i], ks[j]) in rejected or (ks[j], ks[i]) in rejected:
                        continue
                    a, b = byk[ks[i]], byk[ks[j]]
                    contra = []
                    if a["make"] != b["make"] and "Unknown" not in a["make"] + b["make"]:
                        contra.append("different make")
                    if a["type_canonical"] and b["type_canonical"] and a["type_canonical"] != b["type_canonical"]:
                        contra.append("different type")
                    out.append({"key_a": ks[i], "key_b": ks[j], "evidence": f"same {kind} ({val})", "contradictions": contra,
                                "a": f"{a['display_id']} · {a['type']} · {a['make']} {a['model']} · {a['site']}",
                                "b": f"{b['display_id']} · {b['type']} · {b['make']} {b['model']} · {b['site']}"})
        return out

    def asset_detail(self, key: str) -> dict | None:
        a = next((x for x in self.assets if x["asset_key"] == key), None)
        if not a:
            return None
        rows = db.rows(self.con, f"SELECT r.row_id, r.batch_id, r.sheet_name, r.row_num, r.raw_json, r.meta_json, b.file_name, b.as_of_date "
                                 f"FROM source_row r JOIN import_batch b USING(batch_id) WHERE r.row_id IN ({','.join(map(str, a['row_ids']))}) ORDER BY b.as_of_date, r.row_num")
        for r in rows:
            r["raw"] = json.loads(r.pop("raw_json"))
            r["meta"] = json.loads(r.pop("meta_json") or "{}")
        obs = db.rows(self.con, f"SELECT * FROM asset_obs WHERE row_id IN ({','.join(map(str, a['row_ids']))}) ORDER BY snapshot_date")
        links = []
        if a["asset_id"] or a["serial_no"]:
            links = db.rows(self.con, "SELECT d.*, l.link_class, l.po_line_key FROM do_line d LEFT JOIN po_do_link l USING(do_line_key) WHERE (d.asset_id IS NOT NULL AND d.asset_id=?) OR (d.serial_no IS NOT NULL AND d.serial_no=?)",
                            (a["asset_id"] or "\x00", a["serial_no"] or "\x00"))
        from ..domain.vocab import Vocabulary
        ev = None
        try:
            ev = Vocabulary().model_evidence(a["make"], a["model"])
        except Exception:
            ev = None
        return {"asset": a, "source_rows": rows, "observations": obs, "do_links": links, "model_reference": ev,
                "identity_evidence": {"class": a["identity_class"], "key": a["asset_key"], "merged_keys": a["merged_keys"]},
                "transaction_links_note": None if links else "No DO line references this asset's ID/serial. PO/DO links for individual assets need an asset code or serial on the DO export."}

    def readiness(self) -> list[dict]:
        from ..ingestion.mapping import signature
        mapped = defaultdict(set)
        for s in self.con.execute("SELECT b.role, s.columns_json FROM source_sheet s JOIN import_batch b USING(batch_id) WHERE b.status='committed'"):
            sig = signature(json.loads(s["columns_json"]))
            for r in self.con.execute("SELECT target_field FROM field_mapping WHERE role=? AND signature=? AND target_field IS NOT NULL", (s["role"], sig)):
                mapped[s["role"]].add(r[0])
        def has(role, *fields):
            return all(f in mapped[role] for f in fields)
        mods = [
            ("Fleet register & allocation", has("asset", "asset_id") and has("asset", "site"), "asset: asset_id + site", "Where assets are; site concentration"),
            ("Site active/inactive analysis", has("asset", "site_status") or bool(mapped["site_master"]), "asset.site_status or site master", "Stranded-equipment review"),
            ("Operational / idle status", has("asset", "status"), "asset: status", "Confirmed idle / available / maintenance"),
            ("PO pipeline", has("po", "po_no", "qty"), "PO: po_no, qty", "Order counts and quantities"),
            ("PO→DO reconciliation", has("do", "do_no", "po_no") and has("po", "po_no"), "DO: do_no + po_no (+ po_line_no ideally)", "Pending / partial / excess issue"),
            ("Confirmed dispatch", has("do", "qty_dispatched") or has("do", "dispatch_date"), "DO: dispatched qty or dispatch date", "Pending dispatch"),
            ("Verified receipt (GRN/MRN)", has("do", "qty_received") or has("do", "receipt_date"), "GRN/MRN export or DO receipt qty/date", "Pending receipt; dispatch→receipt lead time"),
            ("Overdue deliveries", has("po", "due_date"), "PO: agreed due/delivery date", "Verified overdue"),
            ("PO commitment value", has("po", "rate") or has("po", "amount"), "PO: rate, currency", "Outstanding commitment"),
            ("Actual utilisation", False, "running hours, scheduled hours / telematics", "True utilisation and downtime"),
            ("Stock / inventory valuation", False, "item master, stock opening, receipts/issues/transfers, valuation export", "Stock by SBU+location+item, FIFO reconciliation, ageing"),
            ("Fixed-asset values / NBV", False, "fixed-asset register (cost, depreciation, NBV)", "Idle capital exposure"),
            ("Maintenance & breakdown history", False, "maintenance / breakdown / service cost export", "Reliability, downtime, maintenance cost"),
            ("Rental contracts", False, "on/off-hire dates, billing", "Rental commitment and profitability"),
            ("Verified demand / requirements", False, "project equipment demand schedule", "Shortage/surplus and optimised redeployment"),
            ("Transport cost & distance", False, "transport quotes / distance matrix", "Redeployment economics (net potential)"),
        ]
        return [{"module": m, "available": ok, "requires": req, "unlocks": unl} for m, ok, req, unl in mods]
