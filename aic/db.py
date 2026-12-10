"""Private SQLite database: staging (raw lineage), canonical model, review state, audit.

Layers
  raw/staging   import_batch, source_sheet, source_row          (immutable after commit)
  mapping       field_mapping                                    (versioned by header signature)
  canonical     asset_obs, po_line, do_line, po_do_link, vocab_obs, data_quality_issue(phase=build)
                -> rebuilt deterministically from staging + decisions on every refresh
  decisions     value_decision, match_decision, action_state/history, assumption
                -> human state; persists across refreshes and is reapplied
  audit         audit_event
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import paths

SCHEMA_VERSION = 1

SCHEMA = r"""
CREATE TABLE IF NOT EXISTS app_state (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS import_batch (
  batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
  role TEXT NOT NULL CHECK (role IN ('asset','po','do','site_master')),
  file_name TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  size_bytes INTEGER,
  stored_path TEXT,
  imported_at TEXT NOT NULL,
  parser_version TEXT NOT NULL,
  status TEXT NOT NULL,            -- committed | rolled_back
  as_of_date TEXT,                 -- snapshot/report date for this file
  as_of_source TEXT,               -- user | filename | sheet_title | import_time
  snapshot_kind TEXT DEFAULT 'full_snapshot',
  sheets_used TEXT,                -- JSON list
  profile_json TEXT,
  notes TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_batch_sha ON import_batch(role, sha256) WHERE status='committed';

CREATE TABLE IF NOT EXISTS source_sheet (
  batch_id INTEGER NOT NULL REFERENCES import_batch(batch_id),
  sheet_name TEXT NOT NULL,
  header_row INTEGER, header_depth INTEGER, first_data_row INTEGER, last_row INTEGER,
  total_rows INTEGER, data_rows INTEGER, excluded_rows INTEGER,
  hidden_rows INTEGER, hidden_cols TEXT, merged_ranges INTEGER,
  formula_cells INTEGER, formula_errors INTEGER, missing_cached INTEGER,
  columns_json TEXT, title_text TEXT,
  PRIMARY KEY (batch_id, sheet_name)
);

CREATE TABLE IF NOT EXISTS source_row (
  row_id INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_id INTEGER NOT NULL REFERENCES import_batch(batch_id),
  sheet_name TEXT NOT NULL,
  row_num INTEGER NOT NULL,
  kind TEXT NOT NULL,              -- data | blank | repeated_header | subtotal | note
  reason TEXT,
  hidden INTEGER DEFAULT 0,
  raw_json TEXT NOT NULL,          -- {column_label: raw_text}
  meta_json TEXT                   -- {column_label: [flags]} merged/formula/error/sci
);
CREATE INDEX IF NOT EXISTS ix_row_batch ON source_row(batch_id, kind);

CREATE TABLE IF NOT EXISTS field_mapping (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  role TEXT NOT NULL,
  signature TEXT NOT NULL,
  source_column TEXT NOT NULL,
  target_field TEXT,               -- NULL = deliberately unmapped (kept as raw)
  options_json TEXT,               -- e.g. {"fill_down_merged":true,"multiplier":100000}
  status TEXT NOT NULL,            -- suggested | confirmed
  method TEXT,
  updated_at TEXT,
  UNIQUE(role, signature, source_column)
);

CREATE TABLE IF NOT EXISTS data_quality_issue (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  phase TEXT NOT NULL,             -- import | build
  batch_id INTEGER, row_id INTEGER, sheet_name TEXT, row_num INTEGER, column_name TEXT,
  severity TEXT NOT NULL,          -- info | warning | error
  code TEXT NOT NULL,
  message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_dq_phase ON data_quality_issue(phase, code);

-- ---------------- canonical (rebuilt) ----------------
CREATE TABLE IF NOT EXISTS asset_obs (
  obs_id INTEGER PRIMARY KEY AUTOINCREMENT,
  row_id INTEGER NOT NULL, batch_id INTEGER NOT NULL,
  snapshot_date TEXT, observed_date TEXT,
  identity_key TEXT, identity_class TEXT NOT NULL,
  asset_id TEXT, serial_no TEXT, chassis_no TEXT, engine_no TEXT, registration_no TEXT,
  description TEXT,
  type_raw TEXT, type_canonical TEXT, family TEXT, entity_role TEXT, type_method TEXT,
  make_raw TEXT, make_canonical TEXT, make_role TEXT, make_method TEXT,
  model_raw TEXT, model TEXT, capacity TEXT, capacity_value REAL, capacity_unit TEXT,
  department_raw TEXT, department TEXT, using_department TEXT, sbu TEXT,
  site_raw TEXT, site_key TEXT, site_status TEXT, project TEXT, location TEXT,
  allocation_date TEXT,
  status_raw TEXT, op_condition TEXT, availability TEXT, usage TEXT, in_transit INTEGER,
  lifecycle TEXT, status_method TEXT,
  ownership TEXT, vendor TEXT,
  acquisition_date TEXT, acquisition_value REAL, currency TEXT,
  qty REAL,
  extra_json TEXT
);
CREATE INDEX IF NOT EXISTS ix_obs_key ON asset_obs(identity_key);

CREATE TABLE IF NOT EXISTS site (
  site_key TEXT PRIMARY KEY, display_name TEXT, raw_variants TEXT,
  status TEXT, status_source TEXT, status_date TEXT, project TEXT
);

CREATE TABLE IF NOT EXISTS po_line (
  po_line_key TEXT PRIMARY KEY,
  row_id INTEGER, batch_id INTEGER, sheet_name TEXT, row_num INTEGER,
  po_no TEXT, po_line_no TEXT, revision TEXT, po_date TEXT, status_raw TEXT, is_cancelled INTEGER,
  vendor TEXT, item_code TEXT, description TEXT,
  type_canonical TEXT, family TEXT, make_canonical TEXT, model TEXT, capacity TEXT,
  capacity_value REAL, capacity_unit TEXT,
  qty REAL, cancelled_qty REAL, uom TEXT, rate REAL, amount REAL, currency TEXT,
  due_date TEXT, site_key TEXT, site_raw TEXT, department TEXT,
  superseded_rows INTEGER DEFAULT 0, extra_json TEXT
);

CREATE TABLE IF NOT EXISTS do_line (
  do_line_key TEXT PRIMARY KEY,
  row_id INTEGER, batch_id INTEGER, sheet_name TEXT, row_num INTEGER,
  do_no TEXT, do_line_no TEXT, do_date TEXT, do_type TEXT, status_raw TEXT,
  po_no TEXT, po_line_no TEXT, item_code TEXT, description TEXT,
  type_canonical TEXT, make_canonical TEXT, model TEXT,
  qty_issued REAL, qty_dispatched REAL, qty_received REAL, uom TEXT,
  dispatch_date TEXT, receipt_date TEXT,
  from_site TEXT, to_site_key TEXT, to_site_raw TEXT, vendor TEXT,
  asset_id TEXT, serial_no TEXT, is_transfer INTEGER DEFAULT 0, is_reversal INTEGER DEFAULT 0,
  superseded_rows INTEGER DEFAULT 0, extra_json TEXT
);

CREATE TABLE IF NOT EXISTS po_do_link (
  do_line_key TEXT NOT NULL, po_line_key TEXT,
  link_class TEXT NOT NULL,        -- verified_exact | probable_review | ambiguous | unmatched | contradictory
  method TEXT, evidence TEXT, candidate_count INTEGER,
  uom_compatible INTEGER,
  PRIMARY KEY (do_line_key)
);

CREATE TABLE IF NOT EXISTS txn_asset_link (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,              -- do (DO line -> asset) | po (asset -> PO line)
  src_key TEXT NOT NULL,           -- do_line_key, or identity_key of the asset for kind=po
  identity_key TEXT, po_line_key TEXT,
  link_class TEXT NOT NULL,        -- verified | high_confidence | probable | ambiguous | unmatched | contradictory | no_reference
  method TEXT, evidence TEXT, candidate_count INTEGER
);
CREATE INDEX IF NOT EXISTS ix_tal ON txn_asset_link(kind, src_key);

CREATE TABLE IF NOT EXISTS vocab_obs (
  field TEXT NOT NULL, raw TEXT NOT NULL, normalised TEXT, canonical TEXT,
  semantic_role TEXT, match_class TEXT, method TEXT, row_count INTEGER, source_role TEXT,
  suggestion TEXT, suggestion_score REAL,
  PRIMARY KEY (field, raw, source_role)
);

-- ---------------- human decisions (persist) ----------------
CREATE TABLE IF NOT EXISTS value_decision (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  field TEXT NOT NULL, raw_norm TEXT NOT NULL,
  decision TEXT NOT NULL,          -- map | reject | not_a_make | null_token
  canonical_value TEXT, semantic_role TEXT,
  scope_json TEXT,                 -- {"type":"WHEEL LOADER"} etc. NULL = global for field
  note TEXT, decided_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS match_decision (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,              -- asset_same | asset_different | po_do_link | po_do_reject
  key_a TEXT NOT NULL, key_b TEXT NOT NULL,
  note TEXT, decided_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS action_state (
  action_key TEXT PRIMARY KEY, status TEXT NOT NULL, notes TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS action_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT, action_key TEXT, status TEXT, note TEXT, at TEXT
);

CREATE TABLE IF NOT EXISTS assumption (
  id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT, assumption TEXT, impact TEXT,
  status TEXT DEFAULT 'open', created_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_event (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, event TEXT NOT NULL, detail_json TEXT
);

-- ---------------- internal vocabulary (Appendix A; private) ----------------
CREATE TABLE IF NOT EXISTS internal_type_term (
  raw_term TEXT PRIMARY KEY, normalised_term TEXT, family TEXT, canonical_candidate TEXT,
  entity_role TEXT, meaning TEXT, compatibility_fields TEXT, status TEXT, source TEXT
);
CREATE TABLE IF NOT EXISTS internal_make_term (
  raw_term TEXT PRIMARY KEY, normalised_term TEXT, canonical_candidate TEXT, entity_role TEXT,
  status TEXT, note TEXT, source TEXT
);
CREATE TABLE IF NOT EXISTS observed_combo (
  raw_asset_type TEXT, raw_department TEXT, raw_make TEXT, row_count INTEGER
);

-- ---------------- operational asset management (human-maintained; never rebuilt) ----------------
CREATE TABLE IF NOT EXISTS op_asset (
  asset_id TEXT PRIMARY KEY,                 -- AIC-000001, stable, never derived from PO
  seq INTEGER UNIQUE NOT NULL,
  origin TEXT NOT NULL,                      -- manual | register | po
  source_key TEXT UNIQUE,                    -- REG:<identity> | PO:<po_line_key>
  linked_keys TEXT NOT NULL DEFAULT '[]',
  client_token TEXT UNIQUE,                  -- idempotency key from the Add form
  erp_asset_code TEXT,
  status TEXT NOT NULL DEFAULT 'active',     -- active | archived | merged
  merged_into TEXT, archive_reason TEXT,
  po_no TEXT, po_state TEXT, grn_no TEXT, grn_state TEXT,
  type_raw TEXT, type_std TEXT, type_choice TEXT,
  model_raw TEXT, model_std TEXT, model_choice TEXT,
  make_raw TEXT, make_std TEXT, make_choice TEXT,
  vendor_raw TEXT, vendor_std TEXT, vendor_choice TEXT,
  review_flags TEXT NOT NULL DEFAULT '[]',
  credit_raw TEXT, credit_days INTEGER, credit_state TEXT,
  foc_raw TEXT, foc_class TEXT,
  remarks TEXT, department TEXT, qty REAL,
  proc_stage INTEGER NOT NULL DEFAULT 0,     -- -1 historical (not tracked) | 0 PO Initiated | 1 PO Done | 2 PI Received | 3 DO Done (final, shown as DO Received)
  proc_basis TEXT,                           -- manual | evidence | historical
  proc_stage_at TEXT,
  log_stage TEXT NOT NULL DEFAULT 'none',    -- none | dispatched | in_transit | located
  log_cycle INTEGER NOT NULL DEFAULT 0,
  log_stage_at TEXT, log_origin TEXT, log_destination TEXT, log_transporter TEXT, log_vehicle TEXT, log_eta TEXT,
  op_status TEXT NOT NULL DEFAULT 'not_assessed',   -- not_assessed | active | inactive | idle | maintenance
  op_status_since TEXT, op_status_source TEXT,
  intended_site TEXT, confirmed_site TEXT, previous_site TEXT,
  site_state TEXT NOT NULL DEFAULT 'none',   -- none | intended | awaiting_verification | confirmed
  site_allocated_at TEXT, site_arrived_at TEXT, site_confirmed_at TEXT,
  manual_fields TEXT NOT NULL DEFAULT '[]',  -- fields a person set: imports never overwrite these silently
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS op_event (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  asset_id TEXT NOT NULL, category TEXT NOT NULL,   -- create | procurement | logistics | status | site | edit | correction | link | archive
  event_type TEXT NOT NULL, prev TEXT, new TEXT,
  at TEXT NOT NULL,                 -- when recorded (local time)
  effective_at TEXT NOT NULL,       -- when it happened (evidence date for imports)
  source TEXT NOT NULL,             -- manual | import | correction | system
  ref TEXT, note TEXT, details_json TEXT, cycle INTEGER, reverted INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_op_event_asset ON op_event(asset_id, id);
CREATE INDEX IF NOT EXISTS ix_op_event_eff ON op_event(effective_at);
CREATE TABLE IF NOT EXISTS op_conflict (
  id INTEGER PRIMARY KEY AUTOINCREMENT, asset_id TEXT NOT NULL, field TEXT NOT NULL,
  manual_value TEXT, import_value TEXT, source_ref TEXT,
  status TEXT NOT NULL DEFAULT 'open',      -- open | kept_manual | accepted_import
  created_at TEXT NOT NULL, resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS op_link_candidate (
  id INTEGER PRIMARY KEY AUTOINCREMENT, asset_id TEXT NOT NULL, source_key TEXT NOT NULL,
  reason TEXT, score REAL, status TEXT NOT NULL DEFAULT 'open',   -- open | linked | rejected
  created_at TEXT NOT NULL, decided_at TEXT,
  UNIQUE(asset_id, source_key)
);
CREATE TABLE IF NOT EXISTS op_site (
  site_key TEXT PRIMARY KEY, display_name TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
  source TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS op_snapshot (
  day TEXT PRIMARY KEY, metrics_json TEXT NOT NULL, taken_at TEXT NOT NULL
);
"""

_local = threading.local()


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or paths.PRIVATE_DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    con = sqlite3.connect(str(path), timeout=30, isolation_level=None, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    if new:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        con.execute("INSERT OR REPLACE INTO app_state VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
    return con


@contextmanager
def transaction(con: sqlite3.Connection):
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def audit(con: sqlite3.Connection, event: str, **detail) -> None:
    con.execute("INSERT INTO audit_event(at, event, detail_json) VALUES (?,?,?)",
                (now(), event, json.dumps(detail, default=str, ensure_ascii=False)))


def get_state(con, key, default=None):
    r = con.execute("SELECT value FROM app_state WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def set_state(con, key, value) -> None:
    con.execute("INSERT OR REPLACE INTO app_state VALUES (?,?)", (key, str(value)))


def rows(con, sql, params=()) -> list[dict]:
    return [dict(r) for r in con.execute(sql, params).fetchall()]
