"""DO line -> PO line linkage with transparent evidence classes, and line-level
quantity reconciliation.

Link classes
  verified_exact   explicit PO no + line, or PO no with a single line, or PO no + same item code
  user_approved    human decision
  probable_review  PO no matches but line resolved only by make+model -> NOT counted until approved
  ambiguous        PO no matches several lines; no evidence to choose -> NOT allocated
  contradictory    explicit key match but type/make conflict -> counted, flagged
  unmatched        PO reference absent or not found in PO data coverage
  transfer         internal transfer DO; not purchase fulfilment
A DO is never allocated to a PO by model/type similarity alone.
"""
from __future__ import annotations

from collections import defaultdict

from .. import db
from ..domain.text import compact, norm

COUNTED = ("verified_exact", "user_approved", "contradictory")


def link(con, builder=None) -> int:
    po_by_no: dict[str, list[dict]] = defaultdict(list)
    for p in db.rows(con, "SELECT * FROM po_line WHERE po_no IS NOT NULL"):
        po_by_no[norm(p["po_no"])].append(p)
    approved = {(r["key_a"]): r["key_b"] for r in con.execute("SELECT key_a, key_b FROM match_decision WHERE kind='po_do_link' AND active=1")}
    rejected = {(r["key_a"], r["key_b"]) for r in con.execute("SELECT key_a, key_b FROM match_decision WHERE kind='po_do_reject' AND active=1")}
    n = 0
    for d in db.rows(con, "SELECT * FROM do_line"):
        k = d["do_line_key"]
        po_key, cls, method, ev, cc = None, "unmatched", "", "", 0
        if k in approved:
            po_key, cls, method, ev = approved[k], "user_approved", "user_decision", "Approved in review queue"
        elif d["is_transfer"] and not d["po_no"]:
            cls, method, ev = "transfer", "do_type", "Internal transfer DO - not purchase fulfilment"
        elif not d["po_no"]:
            cls, method, ev = "unmatched", "no_po_reference", "DO has no PO reference; not allocated by similarity"
        else:
            cands = [p for p in po_by_no.get(norm(d["po_no"]), []) if (k, p["po_line_key"]) not in rejected]
            cc = len(cands)
            if not cands:
                cls, method, ev = "unmatched", "po_not_found", f"PO {d['po_no']} not present in imported PO data (outside coverage or missing)"
            elif d["po_line_no"]:
                hit = [p for p in cands if norm(p["po_line_no"]) == norm(d["po_line_no"])]
                if hit:
                    po_key, cls, method, ev = hit[0]["po_line_key"], "verified_exact", "po_no+line_no", f"PO {d['po_no']} line {d['po_line_no']}"
                else:
                    cls, method, ev = "unmatched", "po_line_not_found", f"PO {d['po_no']} exists but line {d['po_line_no']} not found"
            elif len(cands) == 1:
                po_key, cls, method, ev = cands[0]["po_line_key"], "verified_exact", "po_no_single_line", f"PO {d['po_no']} has exactly one line"
            else:
                by_item = [p for p in cands if d["item_code"] and p["item_code"] and norm(p["item_code"]) == norm(d["item_code"])]
                if len(by_item) == 1:
                    po_key, cls, method, ev = by_item[0]["po_line_key"], "verified_exact", "po_no+item_code", f"PO {d['po_no']} item {d['item_code']}"
                else:
                    by_model = [p for p in cands if d["model"] and p["model"] and compact(p["model"]) == compact(d["model"])
                                and (not d["make_canonical"] or not p["make_canonical"] or norm(p["make_canonical"]) == norm(d["make_canonical"]))]
                    if len(by_model) == 1:
                        po_key, cls, method, ev = by_model[0]["po_line_key"], "probable_review", "po_no+model", f"PO {d['po_no']}: only line with model {d['model']} - needs review"
                    else:
                        cls, method, ev = "ambiguous", "po_no_multi_line", f"PO {d['po_no']} has {len(cands)} lines and the DO gives no line/item evidence"
        uom_ok = None
        if po_key:
            p = next((x for x in po_by_no.get(norm(d["po_no"] or ""), []) if x["po_line_key"] == po_key), None)
            if p is None:
                p = db.rows(con, "SELECT * FROM po_line WHERE po_line_key=?", (po_key,))
                p = p[0] if p else None
            if p:
                uom_ok = int((p["uom"] or "") == (d["uom"] or "") or not p["uom"] or not d["uom"])
                if cls == "verified_exact" and p["type_canonical"] and d["type_canonical"] and p["type_canonical"] != d["type_canonical"]:
                    cls, ev = "contradictory", ev + f"; type conflict PO={p['type_canonical']} DO={d['type_canonical']}"
        con.execute("INSERT OR REPLACE INTO po_do_link VALUES (?,?,?,?,?,?,?)", (k, po_key, cls, method, ev, cc, uom_ok))
        n += 1
    return n


def reconcile_lines(con, as_of: str | None = None) -> list[dict]:
    """Per PO line quantity reconciliation. Only counted link classes contribute quantities.
    Pending values are clipped at zero; excess is reported separately (never hidden)."""
    links = defaultdict(list)
    for r in db.rows(con, "SELECT l.*, d.qty_issued, d.qty_dispatched, d.qty_received, d.do_date, d.dispatch_date, d.receipt_date, d.uom AS do_uom, d.is_reversal, d.do_no "
                          "FROM po_do_link l JOIN do_line d USING(do_line_key) WHERE l.po_line_key IS NOT NULL"):
        links[r["po_line_key"]].append(r)
    out = []
    for p in db.rows(con, "SELECT * FROM po_line WHERE po_no IS NOT NULL ORDER BY po_no, po_line_no"):
        ls = links.get(p["po_line_key"], [])
        counted = [l for l in ls if l["link_class"] in COUNTED and l["uom_compatible"] != 0]
        review = [l for l in ls if l["link_class"] == "probable_review"]
        uom_bad = [l for l in ls if l["uom_compatible"] == 0]
        qty = p["qty"]
        canc = p["cancelled_qty"] or 0
        net = None if qty is None else (0.0 if p["is_cancelled"] else qty - canc)

        def s(field):
            vals = [l[field] for l in counted if l[field] is not None]
            return sum(vals) if vals else (0.0 if counted else 0.0)

        has_disp_cov = any(l["qty_dispatched"] is not None for l in counted)
        has_rec_cov = any(l["qty_received"] is not None for l in counted)
        iss, dis, rec = s("qty_issued"), s("qty_dispatched"), s("qty_received")
        row = dict(p)
        row.update(net_ordered=net, linked_do_lines=len(counted), review_links=len(review), uom_conflicts=len(uom_bad),
                   issued=iss, dispatched=dis if has_disp_cov or not counted else None, received=rec if has_rec_cov else None,
                   do_numbers=", ".join(sorted({l["do_no"] for l in counted})),
                   first_do_date=min((l["do_date"] for l in counted if l["do_date"]), default=None),
                   first_dispatch_date=min((l["dispatch_date"] for l in counted if l["dispatch_date"]), default=None),
                   first_receipt_date=min((l["receipt_date"] for l in counted if l["receipt_date"]), default=None))
        if net is None:
            row.update(pending_issue=None, pending_dispatch=None, pending_receipt=None, excess_issue=None, excess_dispatch=None, excess_receipt=None, stage="quantity_unknown")
        else:
            row["pending_issue"] = max(net - iss, 0.0)
            row["excess_issue"] = max(iss - net, 0.0)
            row["pending_dispatch"] = max(net - dis, 0.0) if row["dispatched"] is not None else None
            row["excess_dispatch"] = max(dis - net, 0.0) if row["dispatched"] is not None else None
            row["pending_receipt"] = max(dis - rec, 0.0) if (row["received"] is not None and row["dispatched"] is not None) else None
            row["excess_receipt"] = max(rec - dis, 0.0) if (row["received"] is not None and row["dispatched"] is not None) else None
            if p["is_cancelled"]:
                stage = "cancelled"
            elif row["excess_issue"] and row["excess_issue"] > 0:
                stage = "excess_issued"
            elif not counted:
                stage = "uom_conflict_unresolved" if uom_bad else ("link_needs_review" if review else "no_linked_do")
            elif row["pending_issue"] > 0:
                stage = "partially_issued"
            elif row["dispatched"] is None:
                stage = "issued_dispatch_unknown"
            elif row["pending_dispatch"] and row["pending_dispatch"] > 0:
                stage = "issued_partially_dispatched"
            elif row["received"] is None:
                stage = "dispatched_receipt_unknown"
            elif row["pending_receipt"] and row["pending_receipt"] > 0:
                stage = "dispatched_partially_received"
            else:
                stage = "received_complete"
            row["stage"] = stage
        row["overdue"] = (None if not p["due_date"] else bool(as_of and p["due_date"] < as_of and (row.get("pending_issue") or 0) > 0))
        row["commitment"] = (row["pending_issue"] * p["rate"] if (p["rate"] is not None and row.get("pending_issue") is not None) else None)
        out.append(row)
    return out
