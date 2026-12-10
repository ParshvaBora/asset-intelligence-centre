"""Private analytics server. Binds to 127.0.0.1 only. Standard library HTTP server.

Hardening
  * network egress guard installed before anything else (aic.security.netguard)
  * bind address forced to 127.0.0.1; Host header must be 127.0.0.1/localhost (DNS-rebinding defence)
  * state-changing requests need POST + header X-AIC: 1 + same-origin Origin (CSRF defence)
  * Content-Security-Policy: default-src 'self' -> the browser cannot fetch any external
    script, font, image, map tile or analytics endpoint from this UI
  * no telemetry, no CDN, all assets served locally; logs redact query strings
"""
from __future__ import annotations

import json
import mimetypes
import os
import secrets
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..security import netguard

netguard.install()

from .. import backup, db, exports, paths, sources  # noqa: E402
from ..actions import engine as actions  # noqa: E402
from ..analytics import engine as analytics  # noqa: E402
from ..ingestion import importer, mapping  # noqa: E402
from ..matching import review  # noqa: E402
from ..reconciliation import build  # noqa: E402
from ..security import sandbox  # noqa: E402
from ..ops import knowledge as ops_kb, service as ops, sync as ops_sync, views as ops_views  # noqa: E402

_tls = threading.local()
_LOCK = threading.RLock()
UPLOADS: dict[str, dict] = {}
STARTED = time.strftime("%Y-%m-%d %H:%M:%S")
SELFTEST: dict = {}
SERVER = None


def con():
    c = getattr(_tls, "con", None)
    if c is None:
        c = _tls.con = db.connect()
    return c


def _f(q) -> dict:
    try:
        return json.loads(q.get("f", ["{}"])[0] or "{}")
    except ValueError:
        return {}


def _asof(q):
    v = q.get("as_of", [""])[0]
    return v or None


def A(q):
    with _LOCK:
        return analytics.get(con(), _asof(q))


def lean(a: dict) -> dict:
    return {k: v for k, v in a.items() if k not in ("history", "row_ids")}


def log(line: str):
    try:
        paths.LOG_DIR.mkdir(parents=True, exist_ok=True)
        with open(paths.LOG_DIR / f"access_{time.strftime('%Y%m%d')}.log", "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {line}\n")
    except OSError:
        pass


def prune_logs():
    keep = int(paths.settings().get("log_retention_days", 30)) * 86400
    if paths.LOG_DIR.exists():
        for p in paths.LOG_DIR.glob("*.log"):
            if time.time() - p.stat().st_mtime > keep:
                p.unlink(missing_ok=True)


# ------------------------------------------------------------------ GET handlers
def g_status(q):
    c = con()
    counts = {r[0]: r[1] for r in c.execute("SELECT role, COUNT(*) FROM import_batch WHERE status='committed' GROUP BY role")}
    warn = [w for w in (paths.synced_folder_warning(paths.PRIVATE_DATA), paths.synced_folder_warning(paths.PRIVATE_DB_DIR)) if w]
    return {"started": STARTED, "mode": os.environ.get("AIC_MODE", "production"), "batches": counts,
            "build_version": db.get_state(c, "build_version", "0"), "last_build": db.get_state(c, "last_build"),
            "seed_loaded": c.execute("SELECT COUNT(*) FROM internal_type_term").fetchone()[0] > 0,
            "privacy": {"in_process_guard": netguard.installed(), "os_isolation": sandbox.current_isolation(),
                        "selftest": SELFTEST, "blocked_attempts": len(netguard.BLOCKED),
                        "bind": "127.0.0.1", "csp": "default-src 'self'"},
            "warnings": warn, "parser_version": paths.PARSER_VERSION, "ruleset_version": paths.RULESET_VERSION,
            "private_db": str(paths.PRIVATE_DB), "platform": sys.platform}


def g_filters(q):
    return A(q).filter_options(_f(q))


def g_overview(q):
    return A(q).overview(_f(q))


def g_drill(q):
    a = A(q)
    rows = a.drill(q.get("key", [""])[0], _f(q))
    return {"rows": [lean(x) for x in rows[:5000]], "total": len(rows)}


def g_assets(q):
    rows = A(q).filtered(_f(q))
    return {"rows": [lean(x) for x in rows[:5000]], "total": len(rows)}


def g_asset(q):
    d = A(q).asset_detail(q.get("key", [""])[0])
    return d or {"error": "not found"}


def g_tree(q):
    return A(q).tree(q.get("kind", ["dept"])[0], _f(q))


def g_sites(q):
    a = A(q)
    return {**a.site_table(_f(q)), "heatmap": a.heatmap(q.get("rows", ["site"])[0], q.get("cols", ["type"])[0], _f(q))}


def g_procurement(q):
    a = A(q)
    return {"summary": a.procurement_summary(), "lines": a.recon(), "lead_times": a.lead_times(), "commitment": a.commitment(),
            "vendors": a.vendor_table(), "dos": a.do_table()}


def g_idle(q):
    a = A(q)
    f = _f(q)
    bands = paths.settings()["ageing_bands"]
    keys = ["confirmed_idle", "site_inactive", "confirmed_available", "maintenance", "in_transit", "usage_unknown", "stale", "alloc_unknown", "unallocated"]
    buckets = {k: [lean(x) for x in a.drill(k, f)] for k in keys}

    def band(d):
        if d is None:
            return "start unknown"
        lo = 0
        for b in bands:
            if d <= b:
                return f"{lo}–{b} d"
            lo = b + 1
        return f">{bands[-1]} d"
    ageing = {}
    for x in buckets["confirmed_idle"]:
        k = band(x["idle_days_lower_bound"])
        ageing[k] = ageing.get(k, 0) + 1
    return {"buckets": buckets, "idle_ageing": ageing, "bands": bands,
            "note": "Idle age is a lower bound from consecutive snapshots showing idle; 'time since last observation' is shown separately. Utilisation unavailable without hours."}


def g_redeploy(q):
    return A(q).redeployment()


def g_readiness(q):
    return {"modules": A(q).readiness()}


def g_actions(q):
    with _LOCK:
        return {"actions": actions.generate(A(q))}


def g_action_history(q):
    return {"history": actions.history(con(), q.get("key", [""])[0])}


def g_review_vocab(q):
    return {"queue": review.vocab_queue(con(), q.get("field", [None])[0]), "coverage": review.coverage(con())}


def g_review_dups(q):
    return {"candidates": A(q).duplicate_candidates()}


def g_review_links(q):
    c = con()
    rows = db.rows(c, "SELECT d.do_line_key, d.do_no, d.do_line_no, d.po_no, d.description, d.qty_issued, d.uom, l.link_class, l.po_line_key, l.evidence, l.candidate_count FROM do_line d JOIN po_do_link l USING(do_line_key) WHERE l.link_class IN ('ambiguous','probable_review','contradictory') ORDER BY d.do_no")
    for r in rows:
        r["candidates"] = db.rows(c, "SELECT po_line_key, po_line_no, description, model, qty, uom FROM po_line WHERE po_no=?", (r["po_no"],)) if r["po_no"] else []
    return {"links": rows}


def g_decisions(q):
    return review.list_decisions(con())


def g_quality(q):
    c = con()
    return {"batches": db.rows(c, "SELECT batch_id, role, file_name, sha256, size_bytes, imported_at, parser_version, status, as_of_date, as_of_source, snapshot_kind, sheets_used, notes FROM import_batch ORDER BY batch_id DESC"),
            "sheets": db.rows(c, "SELECT batch_id, sheet_name, header_row, header_depth, total_rows, data_rows, excluded_rows, hidden_rows, hidden_cols, merged_ranges, formula_cells, formula_errors, missing_cached, title_text FROM source_sheet ORDER BY batch_id DESC"),
            "row_kinds": db.rows(c, "SELECT batch_id, kind, reason, COUNT(*) n FROM source_row GROUP BY batch_id, kind, reason ORDER BY batch_id DESC"),
            "issue_summary": db.rows(c, "SELECT phase, severity, code, COUNT(*) n FROM data_quality_issue GROUP BY phase, severity, code ORDER BY n DESC"),
            "issues": db.rows(c, "SELECT * FROM data_quality_issue ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id LIMIT 3000"),
            "coverage": review.coverage(c),
            "field_fill": db.rows(c, "SELECT COUNT(*) n, COUNT(asset_id) asset_id, COUNT(serial_no) serial_no, COUNT(type_canonical) type_mapped, COUNT(make_canonical) make_mapped, COUNT(model) model, COUNT(site_key) site, COUNT(department) department, COUNT(status_raw) status, COUNT(allocation_date) allocation_date FROM asset_obs"),
            "mappings": db.rows(c, "SELECT role, signature, source_column, target_field, options_json, status, method, updated_at FROM field_mapping ORDER BY role, signature, id"),
            "assumptions": db.rows(c, "SELECT * FROM assumption ORDER BY id")}


def g_imports(q):
    inbox = []
    if paths.INBOX_DIR.exists():
        inbox = [{"name": p.name, "bytes": p.stat().st_size} for p in sorted(paths.INBOX_DIR.iterdir())
                 if p.suffix.lower() in (".xlsx", ".csv", ".xls", ".xlsm") and not p.name.startswith("upload_")]
    return {"batches": g_quality(q)["batches"], "roles": mapping.ROLE_LABELS, "inbox": inbox,
            "dictionary": {r: {k: {"type": v[0], "description": v[1]} for k, v in f.items()} for r, f in mapping.DICTIONARY.items()}}


def g_knowledge(q):
    import csv
    seed = paths.REFERENCE_DIR / "seed"
    tables = {}
    for p in sorted(seed.glob("*.csv")):
        with open(p, encoding="utf-8") as fh:
            tables[p.stem] = list(csv.DictReader(fh))
    pub = {}
    if paths.REFERENCE_DB.exists():
        import sqlite3
        pc = sqlite3.connect(f"file:{paths.REFERENCE_DB}?mode=ro", uri=True)
        pc.row_factory = sqlite3.Row
        try:
            pub = {"runs": [dict(r) for r in pc.execute("SELECT * FROM research_run ORDER BY id DESC LIMIT 20")],
                   "evidence": [dict(r) for r in pc.execute("SELECT id, source_name, url, retrieved_at, sha256, mime, bytes, status, extracted_terms FROM evidence ORDER BY id DESC LIMIT 200")]}
        except Exception as e:  # table missing before first run
            pub = {"error": str(e)}
        pc.close()
    c = con()
    internal = {"internal_type_terms": c.execute("SELECT COUNT(*) FROM internal_type_term").fetchone()[0],
                "internal_make_terms": c.execute("SELECT COUNT(*) FROM internal_make_term").fetchone()[0],
                "observed_combinations": c.execute("SELECT COUNT(*) FROM observed_combo").fetchone()[0]}
    return {"tables": tables, "public_research": pub, "internal": internal}


def g_backups(q):
    return {"backups": backup.list_backups()}


def g_audit(q):
    return {"events": db.rows(con(), "SELECT * FROM audit_event ORDER BY id DESC LIMIT 500"), "blocked_network": netguard.BLOCKED[-200:]}


def g_metrics(q):
    a = A(q)
    o = a.overview({})
    return {"kpis": o["kpis"], "headline_doc": analytics.HEADLINE_DOC, "drills": sorted(a.DRILLS)}


EXPORTS = {
    "assets": lambda a, f: [lean(x) for x in a.filtered(f)],
    "po_lines": lambda a, f: a.recon(),
    "do_lines": lambda a, f: a.do_table(),
    "actions": lambda a, f: actions.generate(a),
    "sites": lambda a, f: a.site_table(f)["rows"],
    "redeployment": lambda a, f: a.redeployment()["candidates"],
    "dq_issues": lambda a, f: db.rows(a.con, "SELECT * FROM data_quality_issue"),
    "vocab": lambda a, f: review.vocab_queue(a.con),
    "duplicates": lambda a, f: a.duplicate_candidates(),
}


def g_export(q):
    view = q.get("view", ["assets"])[0]
    fmt = q.get("fmt", ["xlsx"])[0]
    a = A(q)
    f = _f(q)
    key = q.get("key", [""])[0]
    rows = [lean(x) for x in a.drill(key, f)] if view == "drill" else EXPORTS[view](a, f)
    return exports.export(con(), view if view != "drill" else f"drill_{key}", rows, fmt,
                          {"as_of": a.as_of, "filters": json.dumps(f), "definition": "See Metric dictionary in the app"})


GET = {"/api/status": g_status, "/api/filters": g_filters, "/api/overview": g_overview, "/api/drill": g_drill,
       "/api/assets": g_assets, "/api/asset": g_asset, "/api/tree": g_tree, "/api/sites": g_sites,
       "/api/procurement": g_procurement, "/api/idle": g_idle, "/api/redeploy": g_redeploy, "/api/readiness": g_readiness,
       "/api/actions": g_actions, "/api/action_history": g_action_history, "/api/review/vocab": g_review_vocab,
       "/api/review/duplicates": g_review_dups, "/api/review/links": g_review_links, "/api/review/decisions": g_decisions,
       "/api/quality": g_quality, "/api/imports": g_imports, "/api/knowledge": g_knowledge, "/api/backups": g_backups,
       "/api/audit": g_audit, "/api/metrics": g_metrics}


# ------------------------------------------------------------------ POST handlers
def p_upload(body, headers):
    name = headers.get("X-Filename", "upload.xlsx")
    if headers.get("X-Filename-Enc") == "1":
        from urllib.parse import unquote
        name = unquote(name)
    name = os.path.basename(name)
    ext = Path(name).suffix.lower()
    limit = int(paths.settings()["max_upload_mb"]) * 1024 * 1024
    if len(body) > limit:
        raise ValueError("File too large")
    paths.ensure_private_dirs()
    token = secrets.token_hex(8)
    tmp = paths.INBOX_DIR / f"upload_{token}{ext}"
    tmp.write_bytes(body)
    os.chmod(tmp, 0o600)
    UPLOADS[token] = {"path": tmp, "name": name}
    return _profile(token)


def p_inbox(data, _h):
    name = os.path.basename(data["name"])
    p = (paths.INBOX_DIR / name).resolve()
    if p.parent != paths.INBOX_DIR.resolve() or not p.exists():
        raise ValueError("Unknown inbox file")
    token = secrets.token_hex(8)
    UPLOADS[token] = {"path": p, "name": name, "inbox": True}
    return _profile(token)


def _profile(token, role=None):
    u = UPLOADS[token]
    prof = importer.profile_file(u["path"], con(), role_hint=role, original_name=u["name"])
    prof["file_name"] = u["name"]
    return {"token": token, "profile": prof}


def p_reprofile(data, _h):
    return _profile(data["token"], data.get("role"))


def p_commit(data, _h):
    u = UPLOADS.get(data["token"])
    if not u:
        raise ValueError("Upload expired - select the file again")
    with _LOCK:
        res = importer.commit_import(con(), u["path"], data["role"], data.get("sheets"), data.get("mapping"),
                                     data.get("as_of") or None, data.get("snapshot_kind", "full_snapshot"), original_name=u["name"])
        if res["status"] == "committed":
            res["build"] = rebuild_all(con())
    if not u.get("inbox"):
        u["path"].unlink(missing_ok=True)
        UPLOADS.pop(data["token"], None)
    return res


def p_rollback(data, _h):
    with _LOCK:
        importer.rollback_batch(con(), int(data["batch_id"]), data.get("reason", ""))
        return {"build": rebuild_all(con())}


def p_restore_batch(data, _h):
    with _LOCK:
        importer.restore_batch(con(), int(data["batch_id"]))
        return {"build": rebuild_all(con())}


def p_batch_asof(data, _h):
    with _LOCK:
        importer.set_batch_as_of(con(), int(data["batch_id"]), data["as_of"])
        return {"build": rebuild_all(con())}


def p_rebuild(data, _h):
    with _LOCK:
        return rebuild_all(con())


def p_action(data, _h):
    actions.set_status(con(), data["action_key"], data["status"], data.get("note", ""))
    return {"ok": True}


def p_value(data, _h):
    with _LOCK:
        return {"id": review.value_decision(con(), data["field"], data["raw"], data["decision"], data.get("canonical"),
                                            data.get("semantic_role"), data.get("scope"), data.get("note", ""))}


def p_match(data, _h):
    with _LOCK:
        return {"id": review.match_decision(con(), data["kind"], data["key_a"], data["key_b"], data.get("note", "")), "ops_sync": ops_sync.sync(con())}


def p_undo(data, _h):
    with _LOCK:
        if data["type"] == "value":
            review.undo_value_decision(con(), int(data["id"]))
        else:
            review.undo_match_decision(con(), int(data["id"]))
        return {"ok": True}


def p_backup(data, _h):
    return {"file": backup.backup(con(), "manual").name}


def p_restore(data, _h):
    with _LOCK:
        pre = backup.restore(con(), data["file"])
        analytics._CACHE.clear()
        return {"restored": data["file"], "safety_copy": pre.name}


def p_assumption(data, _h):
    with db.transaction(con()):
        con().execute("INSERT INTO assumption(topic,assumption,impact,status,created_at) VALUES (?,?,?,?,?)",
                      (data["topic"], data["assumption"], data.get("impact", ""), data.get("status", "open"), db.now()))
        db.audit(con(), "assumption_added", topic=data["topic"])
    return {"ok": True}


def p_shutdown(data, _h):
    threading.Thread(target=lambda: (time.sleep(0.3), SERVER.shutdown()), daemon=True).start()
    return {"ok": True, "message": "Shutting down"}


POST = {"/api/import/upload": p_upload, "/api/import/inbox": p_inbox, "/api/import/reprofile": p_reprofile,
        "/api/import/commit": p_commit, "/api/import/rollback": p_rollback, "/api/import/restore": p_restore_batch,
        "/api/import/as_of": p_batch_asof, "/api/rebuild": p_rebuild, "/api/actions/status": p_action,
        "/api/review/value": p_value, "/api/review/match": p_match, "/api/review/undo": p_undo,
        "/api/backup": p_backup, "/api/restore": p_restore, "/api/assumption": p_assumption, "/api/shutdown": p_shutdown}


# ------------------------------------------------------------------ operational asset management
def rebuild_all(c) -> dict:
    res = build.rebuild(c)
    res["ops_sync"] = ops_sync.sync(c)
    _snapshot(c)
    try:
        res["versions_captured"] = sources.capture_versions(c, analytics.get(c))
    except Exception:  # version snapshots never block an import
        log("WARN versions " + traceback.format_exc().splitlines()[-1])
    return res


# ------------------------------------------------------------------ data sources (three primary files)
def _kpis():
    try:
        return {k["id"]: k["value"] for k in OV().kpis()}
    except Exception:
        return {}


def g_sources(q):
    with _LOCK:
        return sources.status(con(), _kpis())


def p_sources_stage(body, headers):
    role = headers.get("X-Role", "")
    if role not in sources.ROLES:
        raise ValueError("Unknown source")
    r = p_upload(body, headers)
    r = _profile(r["token"], role)
    r["summary"] = sources.stage_summary(r["profile"], role, con())
    r["role"] = role
    return r


def p_sources_analyse(data, _h):
    items = data.get("items") or []
    order = {"asset": 0, "po": 1, "do": 2}
    results = []
    with _LOCK:
        c = con()
        for it in sorted(items, key=lambda x: order.get(x.get("role"), 9)):
            try:
                results.append(sources.commit_staged(c, it, UPLOADS))
            except Exception as e:  # one bad file never blocks the others; nothing partial is committed for it
                results.append({"role": it.get("role"), "status": "error", "error": f"{type(e).__name__}: {e}"})
            u = UPLOADS.pop(it.get("token"), None)
            if u and not u.get("inbox"):
                u["path"].unlink(missing_ok=True)
        build_res = rebuild_all(c)
        with db.transaction(c):
            db.set_state(c, "sources_last_analysis", db.now())
    return {"results": results, "build": build_res, "status": g_sources({})}


def p_sources_remove(data, _h):
    with _LOCK:
        ids = sources.remove(con(), data["role"], data.get("reason", ""))
        rebuild_all(con())
    return {"removed": ids, "status": g_sources({})}


def p_sources_restore(data, _h):
    with _LOCK:
        r = sources.restore_version(con(), int(data["batch_id"]))
        rebuild_all(con())
    return {**r, "status": g_sources({})}


def p_sources_template(data, _h):
    with _LOCK:
        return sources.set_template(con(), data["role"], data.get("batch_id"))


def g_total_assets(q):
    with _LOCK:
        return sources.total_assets(con())


def g_monthwise(q):
    with _LOCK:
        return sources.monthwise(con())


GET.update({"/api/sources": g_sources, "/api/sources/total": g_total_assets, "/api/sources/monthly": g_monthwise})
POST.update({"/api/sources/stage": p_sources_stage, "/api/sources/analyse": p_sources_analyse, "/api/sources/remove": p_sources_remove,
             "/api/sources/restore": p_sources_restore, "/api/sources/template": p_sources_template})


def _snapshot(c):
    try:
        with db.transaction(c):
            ops_views.Ops(c).snapshot()
    except Exception:  # snapshots are best-effort, never block a user action
        log("WARN snapshot " + traceback.format_exc().splitlines()[-1])


def OV():
    with _LOCK:
        return ops_views.get(con())


def g_ops_assets(q):
    return OV().list(_f(q), q.get("sort", ["recent"])[0], int(q.get("page", ["1"])[0]), int(q.get("size", ["50"])[0]))


def g_ops_options(q):
    return OV().options()


def g_ops_asset(q):
    return OV().detail(q.get("id", [""])[0]) or {"error": "not found"}


def g_ops_suggest(q):
    ctx = _f(q)
    k = ops_kb.kb(con())
    fld = q.get("field", [""])[0]
    val = q.get("q", [""])[0]
    return {"items": k.suggest(fld, val, ctx), "standard": k.standardise(fld, val, ctx) if val else None,
            "infer": k.infer(ctx), "site": k.site_match(val) if fld == "site" and val else None}


def g_ops_visualize(q):
    return OV().visualize()


def g_ops_monthly(q):
    return OV().monthly(int(q.get("months", ["12"])[0]), q.get("start", [None])[0], q.get("end", [None])[0])


def g_ops_actions(q):
    return {"items": OV().actions()}


def g_ops_review(q):
    c = con()
    return {"conflicts": db.rows(c, "SELECT * FROM op_conflict WHERE status='open' ORDER BY id"),
            "links": db.rows(c, "SELECT l.*, a.po_no, a.type_std, a.make_std, a.model_std FROM op_link_candidate l JOIN op_asset a ON a.asset_id=l.asset_id WHERE l.status='open' ORDER BY l.id"),
            "sites": db.rows(c, "SELECT * FROM op_site ORDER BY display_name")}


def _ops_post(fn):
    def run(data, _h):
        with _LOCK:
            try:
                return fn(data)
            except ops.Conflict as e:
                return {"error": str(e), "conflict": True}
            except ops.OpError as e:
                return {"error": str(e)}
    return run


def _ev(d):
    return d.get("expected_version")


OPS_POST = {
    "/api/ops/validate": lambda d: dict(zip(("values", "errors", "warnings"), ops.validate_form(con(), d))),
    "/api/ops/create": lambda d: {**ops.create(con(), d), "sync": ops_sync.sync(con())},
    "/api/ops/procure": lambda d: ops.advance_procurement(con(), d["asset_id"], d["expected_stage"], _ev(d), d.get("note"), d.get("ref")),
    "/api/ops/correct_procurement": lambda d: ops.correct_procurement(con(), d["asset_id"], d["target_stage"], d.get("reason", ""), _ev(d)),
    "/api/ops/logistics": lambda d: ops.logistics(con(), d["asset_id"], d["action"], _ev(d), d.get("site"), bool(d.get("awaiting_verification")),
                                                  d.get("origin"), d.get("destination"), d.get("transporter"), d.get("vehicle"), d.get("eta"),
                                                  d.get("note"), None, bool(d.get("confirm_new_site"))),
    "/api/ops/status": lambda d: ops.set_status(con(), d["asset_id"], d["status"], _ev(d), d.get("note")),
    "/api/ops/site": lambda d: ops.site_action(con(), d["asset_id"], d["action"], d.get("site"), _ev(d), d.get("note"), bool(d.get("confirm_new_site"))),
    "/api/ops/edit": lambda d: ops.edit(con(), d["asset_id"], d.get("changes") or {}, _ev(d), d.get("reason")),
    "/api/ops/review_flags": lambda d: ops.set_review(con(), d["asset_id"], d.get("flags") or [], d.get("note")),
    "/api/ops/archive": lambda d: ops.archive(con(), d["asset_id"], d.get("reason", ""), _ev(d), bool(d.get("restore"))),
    "/api/ops/conflict": lambda d: ops.resolve_conflict(con(), int(d["id"]), d.get("keep", "manual"), d.get("note")),
    "/api/ops/link": lambda d: ops_sync.decide_link(con(), int(d["id"]), bool(d.get("approve")), d.get("note")),
    "/api/ops/site_status": lambda d: ops.set_site_status(con(), d["site"], d["status"], d.get("note", "")),
    "/api/ops/sync": lambda d: ops_sync.sync(con()),
}

GET.update({"/api/ops/assets": g_ops_assets, "/api/ops/options": g_ops_options, "/api/ops/asset": g_ops_asset,
            "/api/ops/suggest": g_ops_suggest, "/api/ops/visualize": g_ops_visualize, "/api/ops/monthly": g_ops_monthly,
            "/api/ops/actions": g_ops_actions, "/api/ops/review": g_ops_review})


SEC_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store", "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "geolocation=(), camera=(), microphone=(), payment=()",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "AIC"
    sys_version = ""

    def log_message(self, fmt, *args):
        log(f"{self.command} {urlparse(self.path).path} {args[1] if len(args) > 1 else ''}")

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        return host in ("127.0.0.1", "localhost", "::1")

    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in {**SEC_HEADERS, **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, default=str, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        if not self._host_ok():
            return self._send(421, b"Misdirected request", "text/plain")
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path == "/api/export":
                body, ctype, fname = g_export(q)
                return self._send(200, body, ctype, {"Content-Disposition": f'attachment; filename="{fname}"'})
            if u.path in GET:
                return self._json(200, GET[u.path](q))
            return self._static(u.path)
        except Exception as e:
            log("ERROR " + traceback.format_exc().splitlines()[-1])
            return self._json(500, {"error": f"{type(e).__name__}: {e}"})

    def do_POST(self):
        if not self._host_ok():
            return self._send(421, b"Misdirected request", "text/plain")
        origin = self.headers.get("Origin")
        if self.headers.get("X-AIC") != "1" or (origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost")):
            return self._json(403, {"error": "Forbidden (CSRF protection)"})
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        try:
            fn = POST.get(u.path) or (_ops_post(OPS_POST[u.path]) if u.path in OPS_POST else None)
            if not fn:
                return self._json(404, {"error": "not found"})
            data = body if u.path in ("/api/import/upload", "/api/sources/stage") else (json.loads(body or b"{}"))
            return self._json(200, fn(data, self.headers))
        except Exception as e:
            log("ERROR " + traceback.format_exc().splitlines()[-1])
            return self._json(400, {"error": f"{type(e).__name__}: {e}"})

    STATIC_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".ttf": "font/ttf", ".woff2": "font/woff2",
                    ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".txt": "text/plain", ".json": "application/json"}

    def _static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        p = (paths.STATIC_DIR / path.lstrip("/")).resolve()
        if paths.STATIC_DIR.resolve() not in p.parents or not p.is_file():
            return self._send(404, b"not found", "text/plain")
        # fixed types: never rely on the OS registry (Windows can map .js to text/plain, which nosniff then blocks)
        ctype = self.STATIC_TYPES.get(p.suffix.lower()) or mimetypes.guess_type(str(p))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        return self._send(200, p.read_bytes(), ctype)


def serve(port: int | None = None, open_browser: bool = False):
    global SERVER, SELFTEST
    paths.ensure_private_dirs()
    prune_logs()
    c = db.connect()
    if c.execute("SELECT COUNT(*) FROM internal_type_term").fetchone()[0] == 0:
        master = paths.PRIVATE_DATA / "master_prompt.md"
        if master.exists():
            from ..domain import seed_loader
            seed_loader.load_from_master(master, c)
    if db.get_state(c, "build_version") is None:
        build.rebuild(c)
    ops_sync.sync(c)
    _snapshot(c)
    try:
        sources.capture_versions(c, analytics.get(c))
    except Exception:
        log("WARN versions " + traceback.format_exc().splitlines()[-1])
    SELFTEST = netguard.self_test()
    port = int(port or paths.settings()["port"])
    SERVER = ThreadingHTTPServer(("127.0.0.1", port), Handler)  # loopback only; never 0.0.0.0
    SERVER.daemon_threads = True
    url = f"http://127.0.0.1:{port}/"
    print(f"Asset Intelligence Centre running at {url}  (Ctrl+C to stop)", flush=True)
    print(f"Privacy self-test: {SELFTEST}", flush=True)
    if open_browser:
        import webbrowser  # opening the *local* URL in the user's browser
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        SERVER.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        SERVER.server_close()
        print("Stopped.", flush=True)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int)
    ap.add_argument("--open", action="store_true")
    a = ap.parse_args()
    serve(a.port, a.open)
