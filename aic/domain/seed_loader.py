"""Load the embedded reference tables from the master brief.

Fenced ```csv blocks that follow a '**Table:** `name`' marker are parsed with
the csv module (never split on commas manually); whitespace and Unicode are
preserved exactly.

Appendix A tables (internal, Types.xlsx-derived) go ONLY into the private DB.
Appendix B tables (public seed) go into reference/seed/*.csv and the public
reference DB.

Usage:  python -m aic.domain.seed_loader --master /path/to/Asset_Intelligence_Master_Prompt.md
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import re
import shutil
from pathlib import Path

from .. import db, paths

PRIVATE_TABLES = {
    "observed_type_department_make": ("observed_combo", ["raw_asset_type", "raw_department", "raw_make", "row_count"]),
    "equipment_terms": ("internal_type_term", None),
    "observed_make_terms": ("internal_make_term", None),
}
PUBLIC_TABLES = ["model_reference", "model_candidates", "company_relationships", "vendor_discovery", "source_directory"]


def extract_tables(md_text: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    pattern = re.compile(r"\*\*Table:\*\*\s*`([^`]+)`[^\n]*\n+```csv\n(.*?)\n```", re.S)
    for name, body in pattern.findall(md_text):
        reader = csv.DictReader(io.StringIO(body))
        out[name] = [dict(r) for r in reader]
    return out


def load_private(con, tables: dict[str, list[dict]]) -> dict:
    counts = {}
    with db.transaction(con):
        for src, (target, cols) in PRIVATE_TABLES.items():
            data = tables.get(src, [])
            con.execute(f"DELETE FROM {target}")
            for r in data:
                keys = cols or list(r.keys())
                con.execute(f"INSERT OR REPLACE INTO {target} ({','.join(keys)}) VALUES ({','.join('?' * len(keys))})",
                            [r.get(k) for k in keys])
            counts[target] = len(data)
        db.audit(con, "seed_private_loaded", counts=counts)
    return counts


def write_public_seed(tables: dict[str, list[dict]], seed_dir: Path) -> dict:
    seed_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name in PUBLIC_TABLES:
        data = tables.get(name, [])
        if not data:
            continue
        with open(seed_dir / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(data[0].keys()))
            w.writeheader()
            w.writerows(data)
        counts[name] = len(data)
    return counts


def install_master(master: Path) -> Path:
    """Copy the brief into private_data (it contains internal appendices)."""
    paths.ensure_private_dirs()
    dest = paths.PRIVATE_DATA / "master_prompt.md"
    shutil.copyfile(master, dest)
    try:
        dest.chmod(0o600)
    except OSError:
        pass
    return dest


def load_from_master(master: Path, con=None) -> dict:
    text = Path(master).read_text(encoding="utf-8")
    tables = extract_tables(text)
    con = con or db.connect()
    res = {"private": load_private(con, tables),
           "sha256": hashlib.sha256(text.encode()).hexdigest()}
    db.set_state(con, "master_prompt_sha256", res["sha256"])
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--master", required=True)
    ap.add_argument("--write-public-seed", action="store_true", help="(maintainer) regenerate reference/seed CSVs")
    a = ap.parse_args()
    master = Path(a.master)
    tables = extract_tables(master.read_text(encoding="utf-8"))
    print({k: len(v) for k, v in tables.items()})
    if a.write_public_seed:
        print("public seed:", write_public_seed(tables, paths.REFERENCE_DIR / "seed"))
    dest = install_master(master)
    print("private:", load_from_master(dest))


if __name__ == "__main__":
    main()
