"""Management action centre: evidence-backed, grouped by root cause, with local workflow state.

Priority tiers (documented, not an arbitrary score):
  P1  verified issue with a measurable quantity/value exposure
  P2  verified issue
  P3  hypothesis that needs physical / commercial verification
  P4  data-quality / master-data issue that limits other metrics
Action keys are stable hashes of (rule, references) so workflow status and notes
persist across refreshes. Nothing here writes to the ERP or cancels anything.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict

from .. import db

STATUSES = ("open", "reviewed", "resolved", "dismissed")


def _key(rule: str, refs) -> str:
    return rule + ":" + hashlib.sha1(("|".join(sorted(map(str, refs)))).encode()).hexdigest()[:12]


def generate(A) -> list[dict]:
    acts: list[dict] = []

    def add(rule, tier, kind, title, reason, refs, evidence, next_step, impact=None, dept=None, ref_type="asset"):
        acts.append({"action_key": _key(rule, refs), "rule": rule, "tier": tier, "kind": kind, "title": title,
                     "reason": reason, "refs": list(refs)[:500], "ref_type": ref_type, "ref_count": len(refs),
                     "evidence": evidence, "next_step": next_step, "impact": impact, "department": dept})

    V = [a for a in A.assets if a["verified_identity"]]
    # --- assets at inactive / closed sites (grouped by site)
    by_site = defaultdict(list)
    for a in V:
        if a["allocation_status"] == "allocated" and a["site_status"] in ("inactive", "closed"):
            by_site[a["site"]].append(a)
    for site, L in by_site.items():
        working = sum(a["usage"] == "confirmed_working" for a in L)
        add("inactive_site_assets", "P3", "hypothesis", f"{len(L)} assets allocated to {L[0]['site_status']} site '{site}'",
            "Site recorded inactive/closed while equipment is still allocated there. May be stranded, awaiting demobilisation, or the site status may be stale.",
            [a["asset_key"] for a in L], f"Site status source: {A.sites.get(L[0]['site_key'], {}).get('status_source')}; {working} of these report 'working' status (contradiction to check).",
            "Confirm physical presence and condition; decide demobilisation / redeployment; update site status in ERP if stale.",
            impact=f"{len(L)} assets", dept=", ".join(sorted({a['department'] for a in L}))[:80])
    # --- confirmed idle (grouped by site)
    idle = defaultdict(list)
    for a in V:
        if a["usage"] == "confirmed_idle":
            idle[a["site"]].append(a)
    for site, L in idle.items():
        lb = [a["idle_days_lower_bound"] for a in L if a["idle_days_lower_bound"] is not None]
        add("confirmed_idle", "P2", "verified_issue", f"{len(L)} confirmed-idle assets at '{site}'",
            "Status explicitly recorded as idle/standby in the latest snapshot.", [a["asset_key"] for a in L],
            f"Idle at least {max(lb)} days for the longest (from consecutive idle snapshots)" if lb else "Idle in latest snapshot only",
            "Check redeployment candidates (Redeployment page) or off-hire; verify condition.", impact=f"{len(L)} assets",
            dept=", ".join(sorted({a['department'] for a in L}))[:80])
    # --- conflicting current site
    for a in A.assets:
        if a["conflicts"]:
            add("conflicting_record", "P4", "data_quality", f"Conflicting records for {a['display_id']}", "; ".join(a["conflicts"]),
                [a["asset_key"]], f"{a['latest_rows']} rows in snapshot {a['last_observed']}", "Verify which site/make/serial is correct and fix the source register.",
                dept=a["department"])
    # --- duplicate candidates
    for d in A.duplicate_candidates():
        add("duplicate_candidate", "P4", "data_quality", f"Possible duplicate asset: {d['a'].split(' · ')[0]} / {d['b'].split(' · ')[0]}",
            d["evidence"] + ("; contradictions: " + ", ".join(d["contradictions"]) if d["contradictions"] else ""),
            [d["key_a"], d["key_b"]], f"{d['a']}  ⇄  {d['b']}", "Review in Review queue → Duplicates (merge or mark different). Not merged automatically.")
    # --- missing from latest snapshot / stale
    miss = [a for a in V if a["missing_from_latest"]]
    if miss:
        add("missing_from_latest", "P3", "hypothesis", f"{len(miss)} assets missing from the latest asset snapshot",
            "Present in an earlier snapshot, absent in the latest. Possible disposal, transfer to another register, or export filter.",
            [a["asset_key"] for a in miss], "Last observed dates: " + ", ".join(sorted({a['last_observed'] for a in miss})[:5]),
            "Confirm disposal/transfer status; if still owned, correct the export scope.")
    stale = [a for a in V if a["stale"] and not a["missing_from_latest"]]
    if stale:
        add("stale_observation", "P4", "data_quality", f"{len(stale)} assets with stale observations",
            f"Latest observation older than {A.settings['stale_allocation_days']} days before the reporting date.",
            [a["asset_key"] for a in stale], "", "Import a newer asset snapshot.")
    # --- PO / DO
    R = A.recon()
    for r in R:
        ref = [r["po_line_key"]]
        if (r.get("excess_issue") or 0) > 0:
            add("excess_issue", "P1", "verified_issue", f"PO {r['po_no']}/{r['po_line_no']}: issued exceeds ordered by {r['excess_issue']:g} {r['uom'] or ''}",
                "Linked DO quantity is greater than the net ordered quantity.", ref, f"Net ordered {r['net_ordered']:g}; linked issued {r['issued']:g} via {r['do_numbers']}",
                "Verify DO entries / returns; raise PO amendment or correct DO.", impact=f"{r['excess_issue']:g} {r['uom'] or ''}", dept=r["department"], ref_type="po_line")
        if (r.get("excess_receipt") or 0) > 0:
            add("excess_receipt", "P2", "verified_issue", f"PO {r['po_no']}/{r['po_line_no']}: received exceeds dispatched by {r['excess_receipt']:g}",
                "Receipt quantity greater than dispatched quantity for linked DOs (return not received or data error).", ref, f"Dispatched {r['dispatched']}; received {r['received']}",
                "Check GRN and return documents.", dept=r["department"], ref_type="po_line")
        if r.get("overdue"):
            add("overdue", "P1" if r.get("commitment") else "P2", "verified_issue", f"PO {r['po_no']}/{r['po_line_no']} overdue: {r['pending_issue']:g} {r['uom'] or ''} not issued",
                f"Agreed due date {r['due_date']} is before reporting date {A.as_of}.", ref, f"Stage: {r['stage']}; vendor: {r['vendor']}",
                "Follow up with vendor / site; confirm whether still required.", impact=(f"{r['commitment']:,.0f} outstanding" if r.get("commitment") else None), dept=r["department"], ref_type="po_line")
        if r["stage"] == "uom_conflict_unresolved":
            add("uom_conflict", "P4", "data_quality", f"PO {r['po_no']}/{r['po_line_no']}: DO unit differs from PO unit",
                "Quantities in different units are not summed without an approved conversion.", ref, f"PO UOM {r['uom']}", "Confirm conversion or correct UOM in source.", ref_type="po_line")
        if r["stage"] == "dispatched_receipt_unknown":
            add("receipt_unknown", "P3", "hypothesis", f"PO {r['po_no']}/{r['po_line_no']}: dispatched, no receipt evidence",
                "Dispatch recorded but no receipt quantity/date in data. Not assumed received.", ref, f"First dispatch {r['first_dispatch_date']}",
                "Confirm arrival at site; import GRN/MRN data to close automatically.", ref_type="po_line")
    for d in A.do_table():
        if d["link_class"] in ("ambiguous", "probable_review", "unmatched", "contradictory"):
            tier = "P4"
            add(f"do_link_{d['link_class']}", tier, "data_quality", f"DO {d['do_no']}/{d['do_line_no']}: link {d['link_class'].replace('_', ' ')}",
                d["evidence"] or "", [d["do_line_key"]], f"Method: {d['method']}", "Review in Review queue → PO/DO links." if d["link_class"] != "unmatched" else "Confirm PO reference; check PO export coverage.", ref_type="do_line")
    # --- redeployment hypotheses
    rd = A.redeployment()
    best = defaultdict(list)
    for c in rd["candidates"]:
        if c["rank"] <= 2:
            best[c["po_line_key"]].append(c)
    for k, L in best.items():
        c0 = L[0]
        add("procurement_substitute", "P3", "hypothesis", f"PO {c0['po_no']}/{c0['line']}: {len(L)} existing asset(s) may substitute ({c0['required']})",
            "Equivalent equipment is idle / available / at an inactive site. Requires verification of condition, availability dates, transport, contractual commitments.",
            [k] + [c["asset_key"] for c in L], "; ".join(f"{c['asset']} @ {c['asset_site']} ({c['pool_basis']})" for c in L[:5]),
            "Review before further issue against this PO. Do not cancel automatically.",
            impact=(f"gross {c0['gross_potential_per_unit']:,.0f}/unit before costs" if c0["gross_potential_per_unit"] else None), ref_type="po_line")
    # --- vocabulary / master data
    vocab = db.rows(A.con, "SELECT field, raw, match_class, suggestion, SUM(row_count) n FROM vocab_obs WHERE match_class IN ('review','unknown','ambiguous') AND field IN ('make','type','status') GROUP BY field, raw ORDER BY n DESC")
    groups = defaultdict(list)
    for v in vocab:
        groups[(v["field"], v["match_class"])].append(v)
    for (fld, mc), L in groups.items():
        add(f"vocab_{fld}_{mc}", "P4", "data_quality", f"{len(L)} {fld} labels {('need review' if mc != 'unknown' else 'unrecognised')} ({sum(x['n'] for x in L)} rows)",
            "Unresolved vocabulary reduces make/type/status coverage in every view.", [f"{fld}:{x['raw']}" for x in L],
            "Top: " + ", ".join(f"{x['raw']} ({x['n']}){' → ' + x['suggestion'] + '?' if x['suggestion'] else ''}" for x in L[:6]),
            "Approve / reject / map in Review queue → Vocabulary.", ref_type="vocab")
    unres = [a for a in A.assets if not a["verified_identity"]]
    if unres:
        add("identity_unresolved", "P4", "data_quality", f"{len(unres)} register rows without a reliable identifier",
            "Rows lack asset code / serial / registration / chassis, so they cannot be counted as verified physical assets.",
            [a["asset_key"] for a in unres], "", "Add asset codes in the source register.")
    # merge workflow state
    state = {r["action_key"]: dict(r) for r in A.con.execute("SELECT * FROM action_state")}
    order = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}
    for a in acts:
        s = state.get(a["action_key"])
        a["status"] = s["status"] if s else "open"
        a["notes"] = s["notes"] if s else ""
        a["updated_at"] = s["updated_at"] if s else None
    acts.sort(key=lambda a: (a["status"] in ("resolved", "dismissed"), order[a["tier"]], -a["ref_count"]))
    for i, a in enumerate(acts, 1):
        a["action_id"] = f"ACT-{i:04d}"
    return acts


def set_status(con, action_key: str, status: str, note: str = "") -> None:
    if status not in STATUSES:
        raise ValueError("invalid status")
    with db.transaction(con):
        con.execute("INSERT INTO action_state(action_key,status,notes,updated_at) VALUES (?,?,?,?) ON CONFLICT(action_key) DO UPDATE SET status=excluded.status, notes=excluded.notes, updated_at=excluded.updated_at",
                    (action_key, status, note, db.now()))
        con.execute("INSERT INTO action_history(action_key,status,note,at) VALUES (?,?,?,?)", (action_key, status, note, db.now()))
        db.audit(con, "action_status", action_key=action_key, status=status)


def history(con, action_key: str) -> list[dict]:
    return db.rows(con, "SELECT * FROM action_history WHERE action_key=? ORDER BY id", (action_key,))
