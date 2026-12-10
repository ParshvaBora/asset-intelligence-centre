"""Data Source Management, asset-level reconciliation, versions, Total Assets and month-wise (synthetic data only)."""
from __future__ import annotations

import pytest

from aic import db, sources
from aic.server import app
from tests.conftest import write_xlsx

ASSET_HDR = ["Asset Code", "Equipment Type", "Make", "Model", "Serial No", "PO No", "GRN No", "Department", "Site", "Status"]
PO_HDR = ["PO No", "PO Line", "PO Date", "Vendor", "Description", "Make", "Model", "Qty", "Site"]
DO_HDR = ["DO No", "DO Date", "PO No", "PO Line", "Description", "Make", "Model", "Qty Issued", "Asset Code", "Serial No", "GRN No", "To Site", "Dispatch Date"]


@pytest.fixture
def srv(tmp_path, monkeypatch):
    c = db.connect(tmp_path / "src.sqlite")
    monkeypatch.setattr(app, "con", lambda: c)
    app.UPLOADS.clear()
    return c


def stage(path, role):
    r = app.p_sources_stage(path.read_bytes(), {"X-Filename": path.name, "X-Role": role})
    return {"token": r["token"], "role": role, "sheets": [s["sheet"] for s in r["summary"]["sheets"] if s.get("selected")]}, r["summary"]


def files(tmp_path, tag="a", asset_rows=None, po_rows=None, do_rows=None, as_of="31-10-2026"):
    a = write_xlsx(tmp_path / f"SYN_Asset_Allocation_as_on_{as_of}_{tag}.xlsx", [ASSET_HDR] + (asset_rows if asset_rows is not None else [
        ["EQ-1001", "Cold milling machine", "Wirtgen", "W 200 XP", "WMX0001", "4501001", "GRN-77", "Milling", "Nagpur Yard", "Working"],
        ["EQ-1002", "Cold milling machine", "Wirtgen", "W 200 XP", "WMX0002", "", "", "Milling", "Satara Highway", "Idle"],
        ["EQ-1003", "Tandem roller", "Hamm", "HD99i", "HAM0003", "4501002", "", "Roller", "Nagpur Yard", "Working"],
        ["EQ-1004", "Excavator", "Caterpillar", "320D", "CAT0004", "4509999", "", "Excavator", "Pune Ring Road", "Breakdown"]]))
    p = write_xlsx(tmp_path / f"SYN_PO_{tag}.xlsx", [PO_HDR] + (po_rows if po_rows is not None else [
        [4501001, 10, "2026-06-05", "Synthetic Dealer Ltd", "Cold milling machine", "Wirtgen", "W 200 XP", 1, "Nagpur Yard"],
        [4501002, 10, "2026-07-11", "Synthetic Dealer Ltd", "Tandem roller", "Hamm", "HD 99", 1, "Nagpur Yard"],
        [4501003, 10, "2026-09-20", "Synthetic Dealer Ltd", "Soil compactor", "Hamm", "3410", 2, "Satara Highway"]]))
    d = write_xlsx(tmp_path / f"SYN_DO_{tag}.xlsx", [DO_HDR] + (do_rows if do_rows is not None else [
        ["DO-1", "2026-06-20", 4501001, 10, "Cold milling machine", "Wirtgen", "W 200 XP", 1, "EQ-1001", "", "GRN-77", "Nagpur Yard", "2026-06-22"],
        ["DO-2", "2026-09-25", 4501003, 10, "Soil compactor", "Hamm", "3410", 1, "", "", "", "Satara Highway", ""],
        ["DO-3", "2026-10-01", "", "", "Excavator", "Caterpillar", "320D", 1, "", "CAT0004", "", "Pune Ring Road", "2026-10-02"],
        ["DO-4", "2026-10-03", "", "", "Tandem roller", "Hamm", "HD99i", 1, "", "WMX0002", "", "Nagpur Yard", ""]]))
    return a, p, d


def analyse(items):
    return app.p_sources_analyse({"items": items}, {})


def test_three_slots_stage_and_reconcile(srv, tmp_path):
    a, p, d = files(tmp_path)
    items, sums = [], {}
    for path, role in ((p, "po"), (d, "do"), (a, "asset")):
        it, sm = stage(path, role)
        items.append(it)
        sums[role] = sm
    assert all(s["validation"] in ("ok", "review") for s in sums.values())
    assert sums["asset"]["reporting_date"] == "2026-10-31"
    assert sums["po"]["records"] == 3 and sums["do"]["records"] == 4
    out = analyse(items)
    assert [r["status"] for r in out["results"]] == ["committed"] * 3
    st = out["status"]
    m = st["measures"]
    # separate measures, never one flattened total
    assert m["purchase_orders"] == 3 and m["po_lines"] == 3 and m["ordered_qty"] == 4
    assert m["delivery_orders"] == 4 and m["register_assets"] == 4
    # every source has a reference template after its first accepted file
    assert all(st["sources"][r]["template"] for r in ("po", "do", "asset"))


def test_asset_level_link_classes(srv, tmp_path):
    a, p, d = files(tmp_path)
    analyse([stage(p, "po")[0], stage(d, "do")[0], stage(a, "asset")[0]])
    rows = {(r["kind"], r["src_key"]): r for r in db.rows(srv, "SELECT * FROM txn_asset_link")}
    do = {r["src_key"].split("|")[0].lower(): r for k, r in rows.items() if k[0] == "do"}
    assert do["do-1"]["link_class"] == "verified"            # ERP asset code on the DO
    assert do["do-3"]["link_class"] == "verified"            # serial number on the DO
    assert do["do-4"]["link_class"] == "contradictory"       # serial of a milling machine on a roller DO
    assert do["do-2"]["link_class"] == "unmatched"           # make/model alone never proves identity
    po = {r["identity_key"]: r["link_class"] for (k, _), r in rows.items() if k == "po"}
    cls = sorted(po.values())
    assert cls.count("verified") == 1                        # EQ-1001 cites PO 4501001, same equipment
    assert "contradictory" in cls                            # EQ-1003 cites a PO whose line is HD 99, not HD99i
    assert "unmatched" in cls                                # EQ-1004 cites a PO not in the file
    assert "no_reference" in cls                             # EQ-1002 has no PO reference


def test_replace_keeps_old_version_and_flags_old_records(srv, tmp_path):
    from aic.ops import views
    a, p, d = files(tmp_path)
    analyse([stage(p, "po")[0], stage(d, "do")[0], stage(a, "asset")[0]])
    old_po_batch = srv.execute("SELECT batch_id FROM import_batch WHERE role='po' AND status='committed'").fetchone()[0]
    p2 = write_xlsx(tmp_path / "SYN_PO_b.xlsx", [PO_HDR, [4501001, 10, "2026-06-05", "Synthetic Dealer Ltd", "Cold milling machine", "Wirtgen", "W 200 XP", 1, "Nagpur Yard"],
                                                 [4502000, 10, "2026-11-02", "Synthetic Dealer Ltd", "Excavator", "Caterpillar", "320D", 1, "Pune Ring Road"]])
    it, sm = stage(p2, "po")
    assert sm["template"]["matches"] is True                 # same layout as the reference file
    out = analyse([it])
    assert out["results"][0]["superseded"] == [old_po_batch]
    assert srv.execute("SELECT status FROM import_batch WHERE batch_id=?", (old_po_batch,)).fetchone()[0] == "superseded"
    o = views.Ops(srv)
    old = [r for r in o.rows if r["currency"] == "old"]
    assert {r["po_no"] for r in old} == {"4501002", "4501003"}  # lines that disappeared are kept as old, not deleted
    assert all(r["status"] == "active" for r in old)
    lst = o.list({})
    assert lst["old_hidden"] == 2 and all(r["currency"] != "old" for r in lst["rows"])
    assert {r["value"] for r in o.options()["currency"]} >= {"old", "current"}
    # restore the earlier version: everything current again, nothing duplicated
    app.p_sources_restore({"batch_id": old_po_batch}, {})
    o = views.Ops(srv)
    assert sum(r["currency"] == "old" for r in o.rows if r["origin"] == "po") == 1   # only the 4502000 line from the replaced file
    # no duplicate: a DO record created while its PO line was missing is merged back once the link returns
    assert srv.execute("""SELECT COUNT(*) FROM op_asset a JOIN po_do_link l ON a.source_key = 'DO:' || l.do_line_key
                          WHERE a.status='active' AND l.link_class IN ('verified_exact','user_approved')""").fetchone()[0] == 0
    assert srv.execute("SELECT COUNT(*) FROM op_asset WHERE origin='do' AND status='merged'").fetchone()[0] >= 2


def test_total_assets_and_monthwise(srv, tmp_path):
    a, p, d = files(tmp_path)
    analyse([stage(p, "po")[0], stage(d, "do")[0], stage(a, "asset")[0]])
    a2, _, _ = files(tmp_path, tag="b", as_of="30-11-2026", asset_rows=[
        ["EQ-1001", "Cold milling machine", "Wirtgen", "W 200 XP", "WMX0001", "4501001", "GRN-77", "Milling", "Satara Highway", "Working"],
        ["EQ-1002", "Cold milling machine", "Wirtgen", "W 200 XP", "WMX0002", "", "", "Milling", "Satara Highway", "Working"],
        ["EQ-1004", "Excavator", "Caterpillar", "320D", "CAT0004", "4509999", "", "Excavator", "Pune Ring Road", "Breakdown"],
        ["EQ-1005", "Wheel loader", "Caterpillar", "950", "CAT0005", "", "", "EX Loader", "Pune Ring Road", "Working"]])
    out = analyse([stage(a2, "asset")[0]])
    r = out["results"][0]
    assert r["superseded"] == [] and len(r["kept_as_history"]) == 1   # earlier-dated master file kept as history
    t = sources.total_assets(srv)
    assert t["current"]["total"] == 4 and t["previous"]["total"] == 4
    assert [i["id"] for i in t["new"]] == ["EQ-1005"]
    assert [i["id"] for i in t["no_longer_listed"]] == ["EQ-1003"]
    assert {i["id"] for i in t["site_changed"]} == {"EQ-1001"} and {i["id"] for i in t["status_changed"]} == {"EQ-1002"}
    assert [i["id"] for i in t["old_records"]] == ["EQ-1003"]
    m = sources.monthwise(srv)
    rows = {x["month"]: x for x in m["rows"]}
    assert rows["2026-10"]["assets"] == 4 and rows["2026-11"]["assets"] == 4
    assert rows["2026-11"]["new_vs_prev"] == 1 and rows["2026-11"]["gone_vs_prev"] == 1
    assert rows["2026-06"]["po_lines"] == 1 and rows["2026-09"]["po_qty"] == 2
    assert rows["2026-08"]["assets"] is None if "2026-08" in rows else True   # no master file that month -> not invented
    from aic.ops import views
    assert any(r["currency"] == "old" and r["erp_asset_code"] == "EQ-1003" for r in views.Ops(srv).rows)


def test_wrong_file_in_slot_is_flagged(srv, tmp_path):
    a, p, d = files(tmp_path)
    _, sm = stage(a, "po")        # master asset file dropped into the PO slot
    assert sm["validation"] != "ok"
    assert sm["issues"] or sm["missing_key_fields"]


def test_remove_source_withdraws_data_but_keeps_file(srv, tmp_path):
    a, p, d = files(tmp_path)
    analyse([stage(p, "po")[0], stage(a, "asset")[0]])
    out = app.p_sources_remove({"role": "po", "reason": "test"}, {})
    assert out["removed"] and out["status"]["measures"]["po_lines"] == 0
    assert srv.execute("SELECT COUNT(*) FROM import_batch WHERE role='po' AND status='rolled_back'").fetchone()[0] == 1


def test_row_level_dates_do_not_make_assets_old(srv, tmp_path):
    """A master file with a per-row 'Last updated' column: every asset in the current file is current."""
    from aic.ops import views
    rows = [ASSET_HDR + ["Last Updated"]] + [
        [f"EQ-20{i:02d}", "Excavator", "Caterpillar", "320D", f"CATX{i:03d}", "", "", "Excavator", "Pune Ring Road", "Working", f"2026-{(i % 9) + 1:02d}-15"]
        for i in range(12)]
    a = write_xlsx(tmp_path / "SYN_master_rowdates.xlsx", rows)
    analyse([stage(a, "asset")[0]])
    o = views.Ops(srv)
    assert sum(r["currency"] == "old" for r in o.rows) == 0
    assert sources.total_assets(srv)["current"]["total"] == 12
