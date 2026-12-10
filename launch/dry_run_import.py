"""Redacted dry run of an import: checks that real workbooks parse, map and reconcile,
WITHOUT touching the production database and WITHOUT printing any business content.

    python3 launch/dry_run_import.py --po PATH --do PATH --asset PATH [--site PATH]

Output contains only: counts, detected structure, the *canonical* field names that were
recognised (never source column labels), data-quality codes and exception types.
No cell value, sheet name, column name, site, vendor, PO number or asset ID is printed.
Everything runs in a temporary private directory that is deleted at the end.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

IMPORTANT = {"asset": ["asset_id", "serial_no", "asset_type", "make", "model", "site", "status", "department"],
             "po": ["po_no", "po_line_no", "po_date", "vendor", "description", "asset_type", "make", "model", "qty", "site", "grn_no", "credit_period", "foc"],
             "do": ["do_no", "do_date", "po_no", "description", "make", "model", "qty_issued", "dispatch_date", "receipt_date", "to_site"]}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--po")
    ap.add_argument("--do")
    ap.add_argument("--asset")
    ap.add_argument("--site")
    a = ap.parse_args(argv)
    tmp = Path(tempfile.mkdtemp(prefix="aic_dryrun_"))
    os.chmod(tmp, 0o700)
    os.environ["AIC_PRIVATE_DB"] = str(tmp / "db")
    os.environ["AIC_PRIVATE_DATA"] = str(tmp / "data")
    from aic.security import netguard
    netguard.install()  # this process cannot reach the network either
    from aic import db, paths
    from aic.analytics import engine
    from aic.domain import seed_loader
    from aic.ingestion import importer
    from aic.ingestion.mapping import DICTIONARY
    from aic.ops import sync, views
    from aic.reconciliation import build
    paths.ensure_private_dirs()
    ok = True
    try:
        con = db.connect()
        master = ROOT / "private_data" / "master_prompt.md"
        if master.exists():
            seed_loader.load_from_master(master, con)
        jobs = [(r, getattr(a, r)) for r in ("asset", "po", "do", "site") if getattr(a, r)]
        for role_arg, p in jobs:
            role = "site_master" if role_arg == "site" else role_arg
            path = Path(p).expanduser()
            print(f"\n=== {role.upper()} file ===")
            if not path.exists():
                print("  FAIL: file not found")
                ok = False
                continue
            try:
                prof = importer.profile_file(path, con, role_hint=role)
            except Exception as e:  # noqa: BLE001
                print(f"  FAIL: cannot read workbook ({type(e).__name__})")
                ok = False
                continue
            use_sheets, cand = [], []
            for i, s in enumerate(prof["sheets"], 1):
                mp = s.get("mapping") or {}
                targets = sorted({m["target"] for m in mp.values() if m and m.get("target")})
                fit = s.get("role_fit") or {}
                if not isinstance(fit, dict):
                    fit = {s.get("suggested_role"): fit}
                print(f"  sheet #{i}: header_found={s.get('header_row') is not None} header_depth={s.get('header_depth')} "
                      f"row_kinds={dict(s.get('row_kinds') or {})} suggested_role={s.get('suggested_role')} fit[{role}]={fit.get(role)}")
                print(f"    recognised canonical fields ({len(targets)}/{len(DICTIONARY[role])}): {', '.join(targets) or '-'}")
                miss = [f for f in IMPORTANT.get(role, []) if f not in targets]
                if miss:
                    print(f"    not recognised (map manually if present): {', '.join(miss)}")
                unmapped = sum(1 for m in mp.values() if not (m and m.get("target")))
                print(f"    columns kept as extra (unmapped): {unmapped}")
                if s.get("suggested_role") == role and (fit.get(role) or 0) >= 8:
                    use_sheets.append(s["sheet"])
                cand.append(((fit.get(role) or 0), s["sheet"]))
            print(f"  report date detected: {'yes' if prof.get('detected_as_of') else 'no'}")
            from aic import sources
            sm = sources.stage_summary(prof, role, con)
            use_sheets = [x["sheet"] for x in sm["sheets"] if x.get("selected")]   # same selection as the Data Sources panel
            print(f"  Data Sources panel: validation={sm['validation']} sheets_selected={len(use_sheets)} records={sm['records']} "
                  f"missing_key_fields={sm['missing_key_fields'] or '-'} issues={len(sm['issues'])}")
            if not use_sheets:
                print("  FAIL: no sheet looks like this role")
                ok = False
                continue
            try:
                res = importer.commit_import(con, path, role, sheet_names=use_sheets, original_name=path.name)
                print(f"  dry-run import: {res['status']} (sheets used: {len(use_sheets)})")
            except Exception as e:  # noqa: BLE001
                print(f"  FAIL: import error {type(e).__name__}")
                ok = False
        print("\n=== reconciliation (temporary database) ===")
        b = build.rebuild(con)
        print(f"  asset observations={b['asset_observations']} po_lines={b['po_lines']} do_lines={b['do_lines']} dq_issues={b['dq_issues']} seconds={b['seconds']}")
        print("  DO->PO link classes:", dict(con.execute("SELECT link_class, COUNT(*) FROM po_do_link GROUP BY 1").fetchall()))
        print("  data-quality codes:", dict(Counter(r[0] for r in con.execute("SELECT code FROM data_quality_issue"))))
        an = engine.get(con)
        print(f"  current assets={len(an.assets)} verified_identity={sum(x['verified_identity'] for x in an.assets)} "
              f"allocation={dict(Counter(x['allocation_status'] for x in an.assets))}")
        n_rev = con.execute("SELECT COUNT(*) FROM vocab_obs WHERE match_class IN ('review','unknown')").fetchone()[0]
        print(f"  vocabulary needing review: {n_rev}")
        s = sync.sync(con)
        print("  operational sync:", s)
        o = views.Ops(con)
        print("  ops KPIs:", {k["id"]: k["value"] for k in o.kpis()})
        o.visualize()
        print("  visualize: OK")
        from aic import sources
        print("\n=== data sources, versions, total assets, month-wise ===")
        print("  versions captured:", sources.capture_versions(con, engine.get(con)))
        st = sources.status(con, {k["id"]: k["value"] for k in o.kpis()})
        print("  measures:", st["measures"])
        print("  reconciliation:", st["reconciliation"])
        print("  per source:", {r: {"records": v["records"], "errors": v["dq"]["errors"], "warnings": v["dq"]["warnings"], "template_set": bool(v["template"])}
                                for r, v in st["sources"].items()})
        t = sources.total_assets(con)
        print(f"  total assets: current={t['current']['total']} with_identifier={t['current']['verified']} with_site={t['current']['with_site']} "
              f"previous={'none' if not t['previous'] else t['previous']['total']} versions={len(t['versions'])}")
        m = sources.monthwise(con)
        print(f"  month-wise: months={len(m['months'])} months_with_master_file={len(m['snapshot_months'])} "
              f"departments={len(m['by_department'])} types={len(m['by_type'])}")
        print(f"  old records hidden from dashboard: {o.old_count()}")
    except Exception as e:  # noqa: BLE001
        ok = False
        tb = traceback.extract_tb(e.__traceback__)[-1]
        print(f"\nFAIL: {type(e).__name__} in {Path(tb.filename).name}:{tb.lineno}")
    finally:
        try:
            con.close()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(tmp, ignore_errors=True)
        print(f"\nTemporary dry-run data deleted. Production database untouched. Result: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
