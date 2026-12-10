"""Human review decisions. Persisted, scoped, reversible (undo = deactivate, audited)
and reapplied deterministically on every refresh. Nothing is self-trained or auto-promoted."""
from __future__ import annotations

import json

from .. import db
from ..domain.text import norm
from ..reconciliation import build

VALUE_FIELDS = ("make", "type", "status", "site", "department", "vendor")


def _bump(con):
    db.set_state(con, "decision_version", int(db.get_state(con, "decision_version", 0)) + 1)


def value_decision(con, field: str, raw: str, decision: str, canonical: str | None = None,
                   semantic_role: str | None = None, scope: dict | None = None, note: str = "") -> int:
    if field not in VALUE_FIELDS:
        raise ValueError("unsupported field")
    if decision not in ("map", "reject", "not_a_make", "null_token"):
        raise ValueError("unsupported decision")
    if decision == "map" and not canonical:
        raise ValueError("canonical value required")
    if field == "status" and decision == "map":
        dims = json.loads(canonical) if isinstance(canonical, str) else canonical
        allowed = {"op_condition", "availability", "usage", "in_transit", "lifecycle"}
        if not isinstance(dims, dict) or not set(dims) <= allowed:
            raise ValueError(f"status mapping must be a JSON object with keys from {sorted(allowed)}")
        canonical = json.dumps(dims)
    with db.transaction(con):
        cur = con.execute("INSERT INTO value_decision(field,raw_norm,decision,canonical_value,semantic_role,scope_json,note,decided_at) VALUES (?,?,?,?,?,?,?,?)",
                          (field, norm(raw), decision, canonical, semantic_role, json.dumps(scope) if scope else None, note, db.now()))
        _bump(con)
        db.audit(con, "value_decision", id=cur.lastrowid, field=field, raw=raw, decision=decision, canonical=canonical, scope=scope)
    build.rebuild(con)
    return cur.lastrowid


def undo_value_decision(con, decision_id: int) -> None:
    with db.transaction(con):
        con.execute("UPDATE value_decision SET active=0 WHERE id=?", (decision_id,))
        _bump(con)
        db.audit(con, "value_decision_undone", id=decision_id)
    build.rebuild(con)


def match_decision(con, kind: str, key_a: str, key_b: str, note: str = "") -> int:
    if kind not in ("asset_same", "asset_different", "po_do_link", "po_do_reject"):
        raise ValueError("unsupported kind")
    with db.transaction(con):
        if kind == "po_do_link":
            con.execute("UPDATE match_decision SET active=0 WHERE kind='po_do_link' AND key_a=? AND active=1", (key_a,))
        cur = con.execute("INSERT INTO match_decision(kind,key_a,key_b,note,decided_at) VALUES (?,?,?,?,?)", (kind, key_a, key_b, note, db.now()))
        _bump(con)
        db.audit(con, "match_decision", id=cur.lastrowid, kind=kind, key_a=key_a, key_b=key_b)
    if kind.startswith("po_do"):
        build.rebuild(con)
    return cur.lastrowid


def undo_match_decision(con, decision_id: int) -> None:
    row = con.execute("SELECT kind FROM match_decision WHERE id=?", (decision_id,)).fetchone()
    with db.transaction(con):
        con.execute("UPDATE match_decision SET active=0 WHERE id=?", (decision_id,))
        _bump(con)
        db.audit(con, "match_decision_undone", id=decision_id)
    if row and row[0].startswith("po_do"):
        build.rebuild(con)


def list_decisions(con) -> dict:
    return {"values": db.rows(con, "SELECT * FROM value_decision ORDER BY id DESC"),
            "matches": db.rows(con, "SELECT * FROM match_decision ORDER BY id DESC")}


def vocab_queue(con, field: str | None = None) -> list[dict]:
    q = ("SELECT field, raw, MAX(normalised) normalised, MAX(canonical) canonical, MAX(semantic_role) semantic_role, MAX(match_class) match_class, "
         "MAX(method) method, MAX(suggestion) suggestion, MAX(suggestion_score) score, SUM(row_count) rows, GROUP_CONCAT(source_role) roles "
         "FROM vocab_obs WHERE field IN ('make','type','status') {} GROUP BY field, raw ORDER BY "
         "CASE match_class WHEN 'review' THEN 0 WHEN 'ambiguous' THEN 1 WHEN 'unknown' THEN 2 ELSE 3 END, rows DESC")
    if field:
        return db.rows(con, q.format("AND field=?"), (field,))
    return db.rows(con, q.format(""))


def coverage(con) -> list[dict]:
    """Reference coverage: distinct raw terms and row-weighted terms per class, by field."""
    return db.rows(con, "SELECT field, match_class, COUNT(DISTINCT raw) distinct_terms, SUM(row_count) rows FROM vocab_obs GROUP BY field, match_class ORDER BY field, rows DESC")
