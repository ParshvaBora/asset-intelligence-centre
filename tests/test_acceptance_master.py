"""Acceptance tests for master specification section 14 (synthetic data only)."""
from __future__ import annotations

import io
import json
import socket
from pathlib import Path

import pytest

from tests.conftest import ROOT, write_xlsx

SAMPLE = ROOT / "sample_data"
MASTER = ROOT / "private_data" / "master_prompt.md"
FILES = [("SYNTHETIC_Asset_Allocation_as_on_31-10-2026.xlsx", "asset"), ("SYNTHETIC_Asset_Allocation_as_on_30-11-2026.xlsx", "asset"),
         ("SYNTHETIC_PO_Released.xlsx", "po"), ("SYNTHETIC_DO_Issued.xlsx", "do")]


@pytest.fixture(scope="module")
def loaded(tmp_path_factory):
    from aic import db
    from aic.analytics import engine
    from aic.domain import seed_loader
    from aic.ingestion import importer
    from aic.reconciliation import build
    if not (SAMPLE / FILES[0][0]).exists():
        from tests import make_synthetic
        make_synthetic.main([str(SAMPLE)])
    con = db.connect(tmp_path_factory.mktemp("db") / "acc.sqlite")
    if MASTER.exists():
        seed_loader.load_from_master(MASTER, con)
    for f, role in FILES:
        res = importer.commit_import(con, SAMPLE / f, role, sheet_names=["Asset Register"] if role == "asset" else None)
        assert res["status"] == "committed"
    build.rebuild(con)
    engine._CACHE.clear()
    yield con
    con.close()


def A(con):
    from aic.analytics import engine
    return engine.get(con)


def recon_line(con, po, line):
    return next(r for r in A(con).recon() if r["po_no"] == po and str(r["po_line_no"]) == line)


# ---- workbook structure -------------------------------------------------------------
def test_structure_rows_preserved_and_explained(loaded):
    kinds = dict(loaded.execute("SELECT kind, COUNT(*) FROM source_row r JOIN import_batch b ON b.batch_id=r.batch_id WHERE b.role='asset' GROUP BY kind").fetchall())
    assert kinds.get("repeated_header", 0) >= 1 and kinds.get("subtotal", 0) >= 1 and kinds.get("blank", 0) >= 1
    # non-data rows are stored (lineage) but never become observations
    n_obs_rows = loaded.execute("SELECT COUNT(*) FROM asset_obs o JOIN source_row r ON r.row_id=o.row_id WHERE r.kind!='data'").fetchone()[0]
    assert n_obs_rows == 0


def test_two_row_merged_header_detected(loaded):
    from aic.ingestion import importer
    p = importer.profile_file(SAMPLE / FILES[0][0], loaded)
    sh = next(s for s in p["sheets"] if s["sheet"] == "Asset Register")
    assert sh["header_depth"] == 2


# ---- idempotency / amendments --------------------------------------------------------
def test_duplicate_import_is_idempotent(loaded):
    from aic.ingestion import importer
    from aic.reconciliation import build
    before = loaded.execute("SELECT COUNT(*) FROM po_line").fetchone()[0]
    val_before = loaded.execute("SELECT SUM(COALESCE(amount,0)) FROM po_line").fetchone()[0]
    res = importer.commit_import(loaded, SAMPLE / "SYNTHETIC_PO_Released.xlsx", "po")
    assert res["status"] == "duplicate"
    build.rebuild(loaded)
    assert loaded.execute("SELECT COUNT(*) FROM po_line").fetchone()[0] == before
    assert loaded.execute("SELECT SUM(COALESCE(amount,0)) FROM po_line").fetchone()[0] == val_before


def test_amended_po_uses_latest_revision_without_double_count(loaded):
    rows = loaded.execute("SELECT po_line_key, COUNT(*) FROM po_line GROUP BY po_line_key HAVING COUNT(*)>1").fetchall()
    assert rows == []
    r = loaded.execute("SELECT qty, revision, superseded_rows FROM po_line WHERE po_no='4500005' AND po_line_no='10'").fetchone()
    assert r["qty"] == 2 and r["superseded_rows"] >= 1  # revision 1 replaces revision 0, counted once


# ---- PO / DO quantities ---------------------------------------------------------------
def test_po_10_two_dos_4_plus_3(loaded):
    r = recon_line(loaded, "4500001", "10")
    assert r["net_ordered"] == 10 and r["issued"] == 7 and r["pending_issue"] == 3


def test_cancelled_line_not_pending(loaded):
    lines = [r for r in A(loaded).recon() if r.get("net_ordered") == 0]
    assert lines and all((r.get("pending_issue") or 0) == 0 for r in lines)


def test_created_vs_dispatched_vs_received_distinct(loaded):
    stages = {r["stage"] for r in A(loaded).recon()}
    assert len(stages) >= 3
    # no receipt is fabricated: lines without receipt evidence report received as unknown, not zero-filled completion
    assert any(r["received"] is None or r["received"] < (r["dispatched"] or 0) for r in A(loaded).recon() if r["dispatched"])


def test_no_arbitrary_allocation_without_key(loaded):
    classes = dict(loaded.execute("SELECT link_class, COUNT(*) FROM po_do_link GROUP BY link_class").fetchall())
    assert classes.get("probable_review", 0) + classes.get("ambiguous", 0) >= 1
    # review / ambiguous links are never counted in issued quantities
    from aic.reconciliation.podo import COUNTED
    assert "probable_review" not in COUNTED and "ambiguous" not in COUNTED


def test_excess_and_uom_flagged(loaded):
    rec = A(loaded).recon()
    assert any((r.get("excess_issue") or 0) > 0 or (r.get("excess_receipt") or 0) > 0 for r in rec)
    assert any(r["stage"] == "uom_conflict_unresolved" for r in rec)


def test_transfer_and_unmatched_dos_not_counted_as_fulfilment(loaded):
    classes = dict(loaded.execute("SELECT link_class, COUNT(*) FROM po_do_link GROUP BY link_class").fetchall())
    assert classes.get("transfer", 0) >= 1 and classes.get("unmatched", 0) >= 1


# ---- asset identity ---------------------------------------------------------------------
def test_same_model_different_serials_stay_distinct(loaded):
    from collections import Counter
    c = Counter((a["make"], a["model"]) for a in A(loaded).assets if a["verified_identity"])
    assert max(c.values()) >= 2  # several physical units of one model kept apart


def test_simultaneous_two_sites_is_conflict(loaded):
    conf = [a for a in A(loaded).assets if a["allocation_status"] == "conflicting"]
    assert len(conf) >= 1 and conf[0]["site"] == "Conflicting sites"


def test_history_across_snapshots_no_duplicate_unit(loaded):
    a = A(loaded)
    keys = [x["asset_key"] for x in a.assets]
    assert len(keys) == len(set(keys))
    assert any(x["observations"] >= 2 for x in a.assets)
    assert any(x["missing_from_latest"] for x in a.assets)


# ---- vocabulary -------------------------------------------------------------------------
def test_model_variants_never_merged():
    from aic.domain.text import compact
    assert compact("W 100 H") != compact("W100HR")
    assert compact("HD99") != compact("HD99i")


def test_wrong_column_values_classified(loaded):
    from aic.domain.vocab import Vocabulary
    v = Vocabulary(loaded)
    assert v.classify_make("5000 LTR").role == "capacity"
    assert v.classify_make("NOT PURCHASED").role in ("status", "placeholder")
    assert v.classify_make("LIUGOUNG").match_class == "review"  # suggestion only, not auto-mapped
    assert v.classify_make("VOGELE").canonical == "Vögele"


def test_ace_is_contextual_not_legal_identity(loaded):
    from aic.ops import knowledge
    k = knowledge.kb(loaded)
    s = k.standardise("vendor", "ACE")
    assert s["standard"] == "Action Construction Equipment Limited" and s["method"] == "reference_alias"


def test_conversion_label_keeps_role(loaded):
    from aic.domain.vocab import Vocabulary
    c = Vocabulary(loaded).classify_type("CAMPER TO DIESEL TANKER")
    assert c.extra.get("converted_from") == "CAMPER" and c.extra["role"].startswith("converted_")


def test_status_dimensions_separate(loaded):
    a = A(loaded).assets
    assert any(x["site_status"] == "active" and x["usage"] == "confirmed_idle" for x in a) or \
        any(x["site_status"] in ("inactive", "closed") and x["usage"] == "confirmed_working" for x in a)


# ---- unavailable not zero -----------------------------------------------------------------
def test_missing_inputs_are_unavailable_not_zero(loaded):
    o = A(loaded).overview()
    k = {x["id"]: x for x in o["kpis"]}
    unavailable = [x for x in k.values() if x.get("status") == "unavailable"]
    assert unavailable, "utilisation / NBV style KPIs must be unavailable without inputs"
    assert all(x.get("value") in (None, "") for x in unavailable)


def test_drill_reconciles_to_kpi(loaded):
    a = A(loaded)
    for k in a.overview()["kpis"]:
        if k.get("drill") and isinstance(k.get("value"), int):
            assert len(a.drill(k["drill"])) == k["value"], k["id"]


# ---- robustness ----------------------------------------------------------------------------
def test_invalid_file_rejected_state_retained(loaded, tmp_path):
    from aic.ingestion import importer
    bad = tmp_path / "bad.xlsm"
    bad.write_bytes(b"PK\x03\x04 not really a workbook")
    before = loaded.execute("SELECT COUNT(*) FROM import_batch").fetchone()[0]
    with pytest.raises(Exception):
        importer.commit_import(loaded, bad, "po")
    assert loaded.execute("SELECT COUNT(*) FROM import_batch").fetchone()[0] == before


def test_value_decision_persist_reapply_undo(loaded):
    from aic.domain.vocab import Vocabulary
    from aic.matching import review
    from aic.reconciliation import build
    did = review.value_decision(loaded, "make", "LIUGOUNG", "map", "LiuGong", "brand", None, "test")
    build.rebuild(loaded)
    assert Vocabulary(loaded).classify_make("LIUGOUNG").canonical == "LiuGong"
    review.undo_value_decision(loaded, did)
    build.rebuild(loaded)
    assert Vocabulary(loaded).classify_make("LIUGOUNG").canonical is None
    assert loaded.execute("SELECT COUNT(*) FROM audit_event WHERE event LIKE '%decision%'").fetchone()[0] >= 2


def test_safe_export_formula_injection():
    import openpyxl
    from aic import exports
    data = exports.to_xlsx([{"a": "=HYPERLINK(\"http://x\")", "b": "+1+1", "c": "@SUM(A1)", "d": "plain"}], {"about": "t"})
    ws = openpyxl.load_workbook(io.BytesIO(data))["data"]
    vals = [c.value for c in ws[2]]
    assert all(not str(v).startswith(("=", "+", "@", "-")) for v in vals if v)
    csv = exports.to_csv([{"a": "=1+1"}], {}).decode("utf-8-sig")
    assert "'=1+1" in csv


def test_backup_and_restore(loaded, tmp_path, monkeypatch):
    from aic import backup, paths
    monkeypatch.setattr(paths, "BACKUP_DIR", tmp_path / "bk")
    f = backup.backup(loaded, "test")
    n = loaded.execute("SELECT COUNT(*) FROM audit_event").fetchone()[0]
    loaded.execute("INSERT INTO audit_event(at,event) VALUES ('x','after_backup')")
    backup.restore(loaded, f.name)
    assert loaded.execute("SELECT COUNT(*) FROM audit_event WHERE event='after_backup'").fetchone()[0] == 0
    assert loaded.execute("SELECT COUNT(*) FROM audit_event").fetchone()[0] >= n


# ---- privacy -----------------------------------------------------------------------------
def test_netguard_blocks_outbound_and_dns():
    from aic.security import netguard
    netguard.install()
    with pytest.raises(OSError):
        socket.create_connection(("192.0.2.1", 443), timeout=1)
    with pytest.raises(OSError):
        socket.getaddrinfo("example.invalid", 443)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))  # loopback still allowed
    s.close()


def test_static_ui_has_no_external_urls():
    import re
    static = ROOT / "aic" / "server" / "static"
    files = [p for p in static.rglob("*") if p.suffix in (".html", ".js", ".css")]
    assert len(files) >= 5
    for p in files:   # bundled fonts and their licence text are data, never fetched from anywhere
        txt = p.read_text(encoding="utf-8")
        urls = [u for u in re.findall(r"https?://[^\s'\"<>)]+", txt) if "www.w3.org" not in u and "127.0.0.1" not in u]
        assert urls == [], (p.name, urls)


@pytest.mark.skipif(__import__("sys").platform != "darwin", reason="Seatbelt profiles are macOS-only")
def test_research_sandbox_profile_denies_private_dirs():
    from aic import paths
    from aic.security import sandbox
    prof = sandbox.research_profile([str(paths.PRIVATE_DB_DIR), str(paths.PRIVATE_DATA)])
    assert "deny file-read" in prof and str(paths.PRIVATE_DB_DIR) in prof
    assert "network-outbound" not in sandbox.private_profile().split("(allow network-outbound")[0] or "deny network-outbound" in sandbox.private_profile()


def test_server_binds_loopback_and_checks_host_and_csrf(loaded, monkeypatch):
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from aic.server import app
    monkeypatch.setattr(app, "con", lambda: loaded)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    port = srv.server_address[1]
    assert srv.server_address[0] == "127.0.0.1"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        r = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status")
        assert r.status == 200
        assert "default-src 'self'" in r.headers["Content-Security-Policy"]
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/status", headers={"Host": "evil.example"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 421
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/rebuild", data=b"{}", method="POST")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 403
    finally:
        srv.shutdown()
