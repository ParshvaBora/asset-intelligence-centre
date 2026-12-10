"""Asset-level reconciliation: DO lines -> physical assets and physical assets -> PO lines.

Grain matters: a DO line or PO line may cover several units, an asset row is one machine.
Only strong identifiers establish physical identity (ERP asset code, serial, chassis, engine);
GRN references are strong but not unique per unit; make + model alone is never proof.

Classes (deterministic, not probabilities):
  verified         explicit identifier, single asset, no contradiction
  high_confidence  explicit transaction reference (GRN / PO number) + consistent equipment, single candidate
  probable         equipment and destination agree, single candidate, no reference -> human review
  ambiguous        several candidates satisfy the evidence
  contradictory    reference matches but equipment disagrees
  unmatched        no candidate
  no_reference     asset carries no procurement reference (not an error; historical assets)
"""
from __future__ import annotations

import json
from collections import defaultdict

from .. import db
from ..domain.text import compact, norm

LINK_CLASSES = ("verified", "high_confidence", "probable", "ambiguous", "contradictory", "unmatched", "no_reference")


def _ex(r) -> dict:
    try:
        return json.loads(r.get("extra_json") or "{}")
    except (TypeError, ValueError):
        return {}


def _same_equipment(a: dict, model, make, typ) -> bool | None:
    """True = consistent, False = contradicts, None = not enough information."""
    am, amk, at = a.get("model"), a.get("make_canonical"), a.get("type_canonical")
    if model and am:
        if compact(model) != compact(am):
            return False
        if make and amk and norm(make) != norm(amk):
            return False
        return True
    if make and amk and norm(make) != norm(amk):
        return False
    if typ and at:
        return norm(typ) == norm(at) or None
    return None


def link(con) -> int:
    latest: dict[str, dict] = {}
    for o in db.rows(con, "SELECT * FROM asset_obs WHERE identity_key IS NOT NULL ORDER BY snapshot_date, obs_id"):
        latest[o["identity_key"]] = o
    by_id: dict[str, set] = defaultdict(set)      # strong identifiers
    by_grn: dict[str, set] = defaultdict(set)
    by_site_model: dict[tuple, set] = defaultdict(set)
    for k, o in latest.items():
        for f in ("asset_id", "serial_no", "chassis_no", "engine_no"):
            if o.get(f) and len(compact(o[f])) >= 3:
                by_id[compact(o[f])].add(k)
        ex = _ex(o)
        if ex.get("grn_no") and len(compact(ex["grn_no"])) >= 3:
            by_grn[compact(ex["grn_no"])].add(k)
        if o.get("model") and o.get("site_key"):
            by_site_model[(o["site_key"], compact(o["model"]))].add(k)
    rows = []

    # ---------------- DO line -> asset
    for d in db.rows(con, "SELECT * FROM do_line"):
        ex = _ex(d)
        ids = [x for x in (d.get("asset_id"), d.get("serial_no"), ex.get("chassis_no"), ex.get("engine_no")) if x and len(compact(x)) >= 3]
        cls, method, ev, cands, ident = "unmatched", "", "No identifier, GRN or unique equipment-at-destination match", 0, None
        hit = set().union(*(by_id.get(compact(x), set()) for x in ids)) if ids else set()
        if hit:
            cands = len(hit)
            if len(hit) > 1:
                cls, method, ev = "ambiguous", "identifier", f"Identifier on the DO matches {len(hit)} different assets"
            else:
                ident = next(iter(hit))
                same = _same_equipment(latest[ident], d.get("model"), d.get("make_canonical"), d.get("type_canonical"))
                if same is False:
                    cls, method, ev = "contradictory", "identifier", "Identifier matches an asset but make/model differ - check the DO"
                else:
                    cls, method, ev = "verified", "identifier", "ERP asset code / serial / chassis / engine number matches exactly"
        elif ex.get("grn_no") and compact(ex["grn_no"]) in by_grn:
            hit = by_grn[compact(ex["grn_no"])]
            cands = len(hit)
            ok = [k for k in hit if _same_equipment(latest[k], d.get("model"), d.get("make_canonical"), d.get("type_canonical")) is not False]
            if not ok:
                cls, method, ev = "contradictory", "grn", "Same GRN but different equipment"
            elif len(ok) == 1:
                ident = ok[0]
                cls, method, ev = "high_confidence", "grn", "Same GRN number and consistent equipment"
            else:
                cls, method, ev = "ambiguous", "grn", f"GRN shared by {len(ok)} assets of this equipment - identify the unit"
        elif d.get("model") and d.get("to_site_key"):
            hit = by_site_model.get((d["to_site_key"], compact(d["model"])), set())
            hit = {k for k in hit if _same_equipment(latest[k], d.get("model"), d.get("make_canonical"), None) is not False}
            cands = len(hit)
            if len(hit) == 1 and (d.get("qty_issued") in (None, 1, 1.0)):
                ident = next(iter(hit))
                cls, method, ev = "probable", "model_at_destination", "Only asset of this model at the DO destination - confirm before linking"
            elif hit:
                cls, method, ev = "ambiguous", "model_at_destination", f"{len(hit)} assets of this model at the destination"
        rows.append(("do", d["do_line_key"], ident, None, cls, method, ev, cands))

    # ---------------- asset -> PO line (procurement history)
    po_by_no: dict[str, list] = defaultdict(list)
    for p in db.rows(con, "SELECT * FROM po_line WHERE po_no IS NOT NULL"):
        po_by_no[norm(p["po_no"])].append(p)
    for k, o in latest.items():
        ref = _ex(o).get("po_no")
        if not ref or norm(ref) in ("", "na", "n a", "pending", "not assigned", "not applicable"):
            rows.append(("po", k, k, None, "no_reference", "", "Asset carries no PO reference (historical / not recorded)", 0))
            continue
        lines = po_by_no.get(norm(ref), [])
        if not lines:
            rows.append(("po", k, k, None, "unmatched", "po_number", "Referenced PO is not in the PO file (may pre-date it)", 0))
            continue
        judged = [(p, _same_equipment(o, p.get("model"), p.get("make_canonical"), p.get("type_canonical"))) for p in lines]
        consistent = [p for p, s in judged if s is True]
        unknown = [p for p, s in judged if s is None]
        if len(consistent) == 1:
            cls = "verified" if len(lines) == 1 else "high_confidence"
            rows.append(("po", k, k, consistent[0]["po_line_key"], cls, "po_number+equipment",
                         "Asset cites this PO and the line's equipment matches" + ("" if len(lines) == 1 else f" (1 of {len(lines)} lines)"), len(lines)))
        elif len(consistent) > 1:
            rows.append(("po", k, k, None, "ambiguous", "po_number+equipment", f"{len(consistent)} lines of the PO match this equipment", len(consistent)))
        elif len(unknown) == 1 and len(lines) == 1:
            rows.append(("po", k, k, unknown[0]["po_line_key"], "probable", "po_number", "Asset cites this PO; equipment cannot be compared", 1))
        elif unknown:
            rows.append(("po", k, k, None, "ambiguous", "po_number", f"PO has {len(lines)} lines; equipment cannot be compared", len(lines)))
        else:
            rows.append(("po", k, k, None, "contradictory", "po_number", "Asset cites this PO but no line has the same equipment", len(lines)))
    con.executemany("INSERT INTO txn_asset_link(kind, src_key, identity_key, po_line_key, link_class, method, evidence, candidate_count) VALUES (?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def summary(con) -> dict:
    out = {}
    for kind in ("do", "po"):
        out[kind] = {r[0]: r[1] for r in con.execute("SELECT link_class, COUNT(*) FROM txn_asset_link WHERE kind=? GROUP BY link_class", (kind,))}
    return out
