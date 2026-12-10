"""Acceptance tests for the operational Asset Management addendum (section 20). Synthetic data only."""
from __future__ import annotations

import json

import pytest

from tests.test_acceptance_master import FILES, MASTER, SAMPLE


@pytest.fixture()
def ocon(tmp_path):
    from aic import db
    from aic.analytics import engine
    from aic.domain import seed_loader
    from aic.ingestion import importer
    from aic.ops import knowledge, sync, views
    from aic.reconciliation import build
    con = db.connect(tmp_path / "ops.sqlite")
    if MASTER.exists():
        seed_loader.load_from_master(MASTER, con)
    for f, role in FILES:
        importer.commit_import(con, SAMPLE / f, role, sheet_names=["Asset Register"] if role == "asset" else None)
    build.rebuild(con)
    engine._CACHE.clear()
    knowledge.invalidate()
    views._CACHE.clear()
    sync.sync(con)
    yield con
    con.close()


FORM = dict(po_no="4599999", grn_no="Pending", type="Milling machine", model="w200xp", make="wirtgen", vendor="ACE",
            credit_period="45 days", foc="No", remarks="line one\nline two", site="")


def create(con, **kw):
    from aic.ops import service as S
    return S.create(con, {**FORM, **kw})


def row(con, aid):
    from aic.ops import views
    return views.Ops(con).detail(aid)


# ---- Add form ----------------------------------------------------------------------------
def test_mandatory_fields_and_placeholders(ocon):
    from aic.ops import service as S
    with pytest.raises(S.OpError, match="PO Number is required"):
        S.create(ocon, {**FORM, "po_no": ""})
    r = row(ocon, create(ocon)["asset_id"])
    assert r["grn_state"] == "pending" and r["grn_no"] is None and r["grn_display"] == "Pending"
    assert r["site"] == "Unallocated"  # site is optional


def test_standardisation_keeps_original(ocon):
    d = row(ocon, create(ocon)["asset_id"])
    assert d["model"] == "W 200 XP" and d["model_raw"] == "w200xp"
    assert d["make"] == "Wirtgen" and d["make_raw"] == "wirtgen"
    assert d["vendor"] == "Action Construction Equipment Limited" and d["vendor_raw"] == "ACE"
    d2 = row(ocon, create(ocon, client_token="t2", model="w200xp", model_choice="original", confirm_duplicate=True)["asset_id"])
    assert d2["model"] == "w200xp"


def test_credit_foc_remarks(ocon):
    from aic.ops.parse import parse_credit, parse_foc
    assert parse_credit("45 days") == (45, "days") and parse_credit("Net 30") == (30, "days")
    assert parse_credit("Advance")[1] == "advance" and parse_credit("Pending")[1] == "pending"
    assert parse_foc("FOC") == "foc" and parse_foc("No") == "paid" and parse_foc("weird") == "unclassified"
    d = row(ocon, create(ocon)["asset_id"])
    assert d["credit_days"] == 45 and d["remarks"] == "line one\nline two"


def test_double_submit_and_unique_ids(ocon):
    a = create(ocon, client_token="same")
    b = create(ocon, client_token="same")
    assert a["asset_id"] == b["asset_id"] and b.get("duplicate_submit")
    c = create(ocon, client_token="other", confirm_duplicate=True)
    assert c["asset_id"] != a["asset_id"] and c["asset_id"].startswith("AIC-")


def test_duplicate_warning_requires_confirmation(ocon):
    from aic.ops import service as S
    create(ocon, client_token="d1")
    with pytest.raises(S.OpError, match="DUPLICATE_WARNING"):
        create(ocon, client_token="d2")


def test_similar_new_site_needs_confirmation(ocon):
    from aic.ops import service as S
    with pytest.raises(S.OpError, match="similar"):
        create(ocon, client_token="s1", site="Ahmednagar Sites")
    aid = create(ocon, client_token="s2", site="Ahmednagar Site")["asset_id"]
    assert row(ocon, aid)["intended_site"] == "Ahmednagar Site"


def test_new_asset_appears_first_in_list(ocon):
    from aic.ops import views
    aid = create(ocon)["asset_id"]
    views._CACHE.clear()
    lst = views.get(ocon).list({}, "recent", 1, 10)
    assert lst["rows"][0]["asset_id"] == aid


# ---- procurement --------------------------------------------------------------------------
def test_procurement_sequence_history_and_final_state(ocon):
    from aic.ops import service as S
    aid = create(ocon)["asset_id"]
    for st in range(3):
        S.advance_procurement(ocon, aid, st)
    d = row(ocon, aid)
    assert d["proc_label"] == "DO Received" and d["proc_final"]
    assert list(d["proc_times"]) == ["PO Initiated", "PO Done", "PI Received", "DO Done"]
    with pytest.raises(S.OpError):
        S.advance_procurement(ocon, aid, 3)
    with pytest.raises(S.Conflict):  # stale click from another tab
        S.advance_procurement(ocon, create(ocon, client_token="x", confirm_duplicate=True)["asset_id"], 1)


def test_procurement_correction_keeps_history(ocon):
    from aic.ops import service as S
    aid = create(ocon)["asset_id"]
    S.advance_procurement(ocon, aid, 0)
    S.advance_procurement(ocon, aid, 1)
    with pytest.raises(S.OpError):
        S.correct_procurement(ocon, aid, 1, "")
    S.correct_procurement(ocon, aid, 1, "PI recorded by mistake")
    evs = ocon.execute("SELECT category, event_type, reverted FROM op_event WHERE asset_id=? ORDER BY id", (aid,)).fetchall()
    assert any(e["reverted"] for e in evs) and evs[-1]["event_type"] == "procurement_correction"
    assert row(ocon, aid)["proc_label"] == "PO Done"


def test_imported_assets_take_state_from_evidence(ocon):
    by = dict(ocon.execute("SELECT origin, COUNT(*) FROM op_asset GROUP BY origin").fetchall())
    assert by.get("register", 0) > 0 and by.get("po", 0) > 0
    assert ocon.execute("SELECT COUNT(*) FROM op_asset WHERE origin='register' AND proc_stage!=-1").fetchone()[0] == 0
    stages = {r[0] for r in ocon.execute("SELECT proc_stage FROM op_asset WHERE origin='po'")}
    assert stages >= {1, 3}  # PO Done from the PO file; DO Done where a verified DO exists


def test_resync_is_idempotent(ocon):
    from aic.ops import sync
    n_assets = ocon.execute("SELECT COUNT(*) FROM op_asset").fetchone()[0]
    n_events = ocon.execute("SELECT COUNT(*) FROM op_event").fetchone()[0]
    sync.sync(ocon)
    assert ocon.execute("SELECT COUNT(*) FROM op_asset").fetchone()[0] == n_assets
    assert ocon.execute("SELECT COUNT(*) FROM op_event").fetchone()[0] == n_events


# ---- logistics / status / site -------------------------------------------------------------
def test_logistics_gated_cycles_and_site_required(ocon):
    from aic.ops import service as S
    aid = create(ocon)["asset_id"]
    with pytest.raises(S.OpError, match="DO Received"):
        S.logistics(ocon, aid, "dispatched")
    for st in range(3):
        S.advance_procurement(ocon, aid, st)
    S.logistics(ocon, aid, "dispatched", transporter="T1", eta="2026-12-20")
    S.logistics(ocon, aid, "in_transit")
    with pytest.raises(S.Conflict):
        S.logistics(ocon, aid, "in_transit")
    with pytest.raises(S.OpError, match="actual site"):
        S.logistics(ocon, aid, "located")
    S.logistics(ocon, aid, "located", site="Nagpur Yard")
    d = row(ocon, aid)
    assert d["confirmed_site"] == "Nagpur Yard" and d["site_state"] == "confirmed"
    S.logistics(ocon, aid, "dispatched")  # second movement
    d = row(ocon, aid)
    assert d["log_cycle"] == 1 and d["confirmed_site"] == "Nagpur Yard"
    assert ocon.execute("SELECT COUNT(*) FROM op_event WHERE asset_id=? AND category='logistics'", (aid,)).fetchone()[0] == 4


def test_located_awaiting_verification(ocon):
    from aic.ops import service as S
    aid = create(ocon)["asset_id"]
    for st in range(3):
        S.advance_procurement(ocon, aid, st)
    S.logistics(ocon, aid, "located", awaiting_verification=True)
    assert row(ocon, aid)["site_state"] == "awaiting_verification"


def test_status_independent_of_site_status(ocon):
    from aic.ops import service as S
    aid = create(ocon, site="Nashik Plant")["asset_id"]
    S.set_site_status(ocon, "Nashik Plant", "inactive")
    S.set_status(ocon, aid, "active")
    d = row(ocon, aid)
    assert d["op_status"] == "active" and d["site_status"] == "inactive"
    with pytest.raises(S.Conflict):
        S.set_status(ocon, aid, "active")


def test_site_actions_and_transfer_history(ocon):
    from aic.ops import service as S
    aid = create(ocon)["asset_id"]
    S.site_action(ocon, aid, "assign", "Nagpur Yard")
    S.site_action(ocon, aid, "confirm")
    S.site_action(ocon, aid, "transfer", "Nashik Plant")
    with pytest.raises(S.OpError, match="reason"):
        S.site_action(ocon, aid, "remove")
    S.site_action(ocon, aid, "remove", note="returned to vendor")
    d = row(ocon, aid)
    assert d["confirmed_site"] is None and d["previous_site"] == "Nagpur Yard"
    assert [e["event_type"] for e in d["transfers"]] == ["assign", "confirmed", "transfer", "removed"]


# ---- editing, precedence, archive -----------------------------------------------------------
def test_import_never_silently_overwrites_manual_edit(ocon):
    from aic.ops import service as S, sync
    aid = ocon.execute("SELECT asset_id FROM op_asset WHERE origin='register' AND confirmed_site IS NOT NULL LIMIT 1").fetchone()[0]
    S.site_action(ocon, aid, "confirm", "Manual Test Yard", confirm_new_site=True)
    sync.sync(ocon)
    d = row(ocon, aid)
    assert d["confirmed_site"] == "Manual Test Yard"
    assert any(c["field"] == "confirmed_site" and c["status"] == "open" for c in d["conflicts_list"])


def test_edit_is_audited(ocon):
    from aic.ops import service as S
    aid = create(ocon)["asset_id"]
    S.edit(ocon, aid, {"grn_no": "GRN-1", "remarks": "changed"}, reason="received")
    evs = ocon.execute("SELECT event_type, prev, new, note FROM op_event WHERE asset_id=? AND category='edit'", (aid,)).fetchall()
    assert {e["event_type"] for e in evs} == {"grn_no", "remarks"} and all(e["note"] == "received" for e in evs)


def test_archive_not_delete(ocon):
    from aic.ops import service as S, views
    aid = create(ocon)["asset_id"]
    S.archive(ocon, aid, "entered twice")
    assert ocon.execute("SELECT status FROM op_asset WHERE asset_id=?", (aid,)).fetchone()[0] == "archived"
    views._CACHE.clear()
    assert all(r["asset_id"] != aid for r in views.get(ocon).list({}, "recent", 1, 500)["rows"])
    S.archive(ocon, aid, "restored", restore=True)


# ---- reconciliation with imports ------------------------------------------------------------
def test_manual_po_match_needs_review_then_merges(ocon):
    from aic.ops import service as S, sync
    aid = S.create(ocon, {**FORM, "po_no": "4500001", "model": "", "make": "Pending", "model_choice": "", "type": "Pending", "client_token": "m"} | {"model": "Pending"})["asset_id"]
    sync.sync(ocon)
    cands = ocon.execute("SELECT * FROM op_link_candidate WHERE asset_id=? AND status='open'", (aid,)).fetchall()
    assert cands, "same PO number must create a review candidate, never an automatic merge"
    assert ocon.execute("SELECT COUNT(*) FROM op_asset WHERE merged_into=?", (aid,)).fetchone()[0] == 0
    sync.decide_link(ocon, cands[0]["id"], True)
    assert ocon.execute("SELECT COUNT(*) FROM op_asset WHERE merged_into=?", (aid,)).fetchone()[0] == 1


def test_make_model_similarity_alone_never_links(ocon):
    from aic.ops import service as S, sync
    aid = create(ocon, po_no="Not Assigned", client_token="nolink")["asset_id"]
    sync.sync(ocon)
    assert ocon.execute("SELECT COUNT(*) FROM op_link_candidate WHERE asset_id=?", (aid,)).fetchone()[0] == 0


# ---- search / filters / analytics -----------------------------------------------------------
def test_search_filters_sort(ocon):
    from aic.ops import views
    aid = create(ocon)["asset_id"]
    views._CACHE.clear()
    V = views.get(ocon)
    assert any(r["asset_id"] == aid for r in V.filter({"q": "ACE w200xp"}))      # alias / raw text search
    assert any(r["asset_id"] == aid for r in V.filter({"q": "Action Construction"}))
    assert all(r["proc_stage"] == 0 for r in V.filter({"proc": ["0"]}))
    assert all(r["foc_class"] == "paid" for r in V.filter({"foc": ["paid"]}))
    for s in V.SORTS:
        assert V.list({}, s, 1, 10)["rows"]


def test_visualize_kpis_drill_to_same_records(ocon):
    from aic.ops import views
    V = views.Ops(ocon)
    for k in V.kpis():
        if k["id"].startswith("sites_"):
            continue
        assert len(V.filter(k["f"])) == k["value"], k["id"]
    viz = V.visualize()
    for key in ("status", "sites", "departments", "procurement", "logistics", "monthly", "mmv", "commercial", "actions"):
        assert key in viz
    for item in viz["status"]["doughnut"]:
        assert len(V.filter(item["f"])) == item["value"]


def test_monthly_unavailable_before_history(ocon):
    from aic.ops import views
    m = views.Ops(ocon).monthly(months=24)
    first = m["first_event"][:7]
    assert all(not s["available"] for s in m["series"] if s["month"] < first)
    assert m["current"]["available"]


def test_no_external_ai_or_network_in_ops_modules():
    import pathlib
    import re
    for p in pathlib.Path(__file__).resolve().parent.parent.joinpath("aic", "ops").glob("*.py"):
        txt = p.read_text()
        assert not re.search(r"\b(requests|urllib|http\.client|socket|openai|anthropic)\b", txt), p.name


def test_planning_rows_without_numbers_kept_as_planned(tmp_path):
    """PO/DO planning sheets without document numbers: rows become planned records, never dropped,
    never counted in PO quantity reconciliation, and never auto-merged by make/model."""
    from aic import db
    from aic.analytics import engine
    from aic.ingestion import importer
    from aic.ops import sync
    from aic.reconciliation import build
    from tests.conftest import write_xlsx
    con = db.connect(tmp_path / "plan.sqlite")
    po = write_xlsx(tmp_path / "plan_po.xlsx", [["Type", "Make", "Model", "Qty", "Site", "Remarks"],
                                                 ["Milling machine", "Wirtgen", "W 200 XP", 1, "Nagpur Yard", "urgent"],
                                                 ["Tandem roller", "Hamm", "HD99i", 2, "Nagpur Yard", ""]])
    do = write_xlsx(tmp_path / "plan_do.xlsx", [["DO Date", "Make", "Model", "Qty", "Credit Period", "Remarks"],
                                                 ["2026-10-12", "Wirtgen", "W 200 XP", 1, "45 days", "ok"]])
    assert importer.commit_import(con, po, "po")["status"] == "committed"
    assert importer.commit_import(con, do, "do")["status"] == "committed"
    build.rebuild(con)
    engine._CACHE.clear()
    assert con.execute("SELECT COUNT(*) FROM po_line WHERE po_no IS NULL").fetchone()[0] == 2
    assert engine.get(con).recon() == []  # no released PO lines -> nothing in PO quantity reconciliation
    sync.sync(con)
    recs = {r["origin"]: r for r in con.execute("SELECT * FROM op_asset")}
    stages = sorted((r["origin"], r["proc_stage"], r["po_state"]) for r in con.execute("SELECT * FROM op_asset"))
    assert stages == [("do", 3, "pending"), ("po", 0, "pending"), ("po", 0, "pending")]
    cands = con.execute("SELECT * FROM op_link_candidate WHERE status='open'").fetchall()
    assert len(cands) == 1  # W 200 XP PO record vs DO record -> review, not merged
    assert con.execute("SELECT COUNT(*) FROM op_asset WHERE status='merged'").fetchone()[0] == 0
    # re-import of the same file is a no-op; resync is idempotent
    assert importer.commit_import(con, po, "po")["status"] == "duplicate"
    n = con.execute("SELECT COUNT(*) FROM op_event").fetchone()[0]
    sync.sync(con)
    assert con.execute("SELECT COUNT(*) FROM op_event").fetchone()[0] == n
