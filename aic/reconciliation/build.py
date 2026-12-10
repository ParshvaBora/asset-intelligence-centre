"""Deterministic canonical rebuild: staging rows + confirmed mappings + human decisions
-> asset_obs, site, po_line, do_line, po_do_link, vocab_obs, build-phase DQ issues.

Running it twice on the same inputs gives identical output (idempotent refresh).
Nothing here deletes or edits staged raw rows.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from .. import db, paths
from ..domain import vocab as V
from ..domain.text import clean, compact, ident, is_null, norm, parse_date, parse_number
from . import assetlink, podo

UNALLOCATED_WORDS = re.compile(r"^(UNALLOCATED|NOT ALLOCATED|UN-ALLOCATED|NOT ASSIGNED|UNASSIGNED)$")
TRANSFER_RE = re.compile(r"\b(TRANSFER|STN|STOCK TRANSFER|INTER ?SITE|INTER ?BRANCH|BRANCH TRANSFER|SHIFTING)\b")
RETURN_RE = re.compile(r"\b(RETURN|REVERSAL|REVERSE|CREDIT|REJECT(ED)?)\b")
CANCEL_RE = re.compile(r"\b(CANCEL+ED|CANCEL|SHORT ?CLOSED?|CLOSED SHORT|WITHDRAWN)\b")
DISPATCHED_RE = re.compile(r"\b(DISPATCHED|DESPATCHED|SHIPPED|IN TRANSIT|DELIVERED|RECEIVED|COMPLETED)\b")
RECEIVED_RE = re.compile(r"\b(RECEIVED|DELIVERED|GRN DONE|ACCEPTED)\b")


class Builder:
    def __init__(self, con):
        self.con = con
        self.vocab = V.Vocabulary(con)
        self.dq: list[tuple] = []
        self.vocab_counter: dict[tuple, dict] = {}
        self.date_order = paths.settings().get("date_order", "DMY")

    # ------------------------------------------------------------ helpers
    def issue(self, sev, code, msg, batch_id=None, row_id=None, sheet=None, row_num=None, col=None):
        self.dq.append(("build", batch_id, row_id, sheet, row_num, col, sev, code, msg))

    def note_vocab(self, fld, raw, role, c: V.Classified | None = None, canonical=None, mclass=None):
        r = clean(raw)
        if not r:
            return
        key = (fld, r, role)
        e = self.vocab_counter.get(key)
        if e is None:
            e = self.vocab_counter[key] = {"n": 0, "canonical": canonical if c is None else c.canonical,
                                           "role": None if c is None else c.role,
                                           "class": mclass if c is None else c.match_class,
                                           "method": None if c is None else c.method,
                                           "suggestion": None if c is None else c.suggestion,
                                           "score": None if c is None else c.score}
        e["n"] += 1

    def batches(self, role):
        return db.rows(self.con, "SELECT * FROM import_batch WHERE role=? AND status='committed' ORDER BY as_of_date, batch_id", (role,))

    def mapped_rows(self, batch):
        """Yield (row, fields{target: raw}, extra{label: raw}) using confirmed mappings."""
        sheets = db.rows(self.con, "SELECT sheet_name, columns_json FROM source_sheet WHERE batch_id=?", (batch["batch_id"],))
        from ..ingestion.mapping import signature
        for sh in sheets:
            labels = json.loads(sh["columns_json"])
            sig = signature(labels)
            mp = {r["source_column"]: (r["target_field"], json.loads(r["options_json"] or "{}"))
                  for r in self.con.execute("SELECT * FROM field_mapping WHERE role=? AND signature=?", (batch["role"], sig))}
            fill_cols = {lab for lab, (_, opt) in mp.items() if opt.get("fill_down_merged")}
            last_val: dict[str, object] = {}
            for r in self.con.execute("SELECT * FROM source_row WHERE batch_id=? AND sheet_name=? ORDER BY row_num",
                                      (batch["batch_id"], sh["sheet_name"])):
                raw = json.loads(r["raw_json"])
                meta = json.loads(r["meta_json"]) if r["meta_json"] else {}
                if r["kind"] != "data":
                    continue
                fields, extra, filled = {}, {}, []
                for lab in labels:
                    v = raw.get(lab)
                    if v is None and lab in fill_cols and any(x.startswith("merged_from") for x in meta.get(lab, [])):
                        v = last_val.get(lab)
                        if v is not None:
                            filled.append(lab)
                    if v is not None:
                        last_val[lab] = v
                    tgt = mp.get(lab, (None, {}))[0]
                    mult = mp.get(lab, (None, {}))[1].get("multiplier")
                    if v is not None and mult:
                        n, _ = parse_number(v)
                        v = n * float(mult) if n is not None else v
                    if tgt:
                        if tgt in fields and v is not None and fields[tgt] is not None:
                            extra[lab] = v
                        elif v is not None or tgt not in fields:
                            fields[tgt] = v
                    elif v is not None:
                        extra[lab] = v
                if filled:
                    extra["_filled_down"] = filled
                yield dict(r), fields, extra

    def date(self, v, batch, r, col):
        iso, prob = parse_date(v, self.date_order)
        if v not in (None, "") and not iso and not is_null(v):
            self.issue("warning", "unparsed_date", f"Could not parse date '{clean(v)[:30]}' in {col}", batch["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], col)
        elif prob == "ambiguous_day_month":
            pass  # DMY assumed per settings; recorded once in assumptions register
        return iso

    def num(self, v, batch, r, col):
        n, prob = parse_number(v)
        if prob == "not_numeric":
            self.issue("warning", "not_numeric", f"Non-numeric value '{clean(v)[:30]}' in {col}", batch["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], col)
        return n

    # ------------------------------------------------------------ classification
    def classify_item(self, f: dict, role: str, batch, r) -> dict:
        """Shared make/type/model/capacity interpretation for asset, PO and DO lines."""
        out = {}
        desc = clean(f.get("description"))
        parsed = self.vocab.parse_description(desc) if desc else {}
        if not parsed and f.get("asset_type"):
            parsed = {}
        ctx = {"type": f.get("asset_type") or ""}
        # ---- type
        tc = self.vocab.classify_type(f.get("asset_type"))
        if tc.match_class in ("not_applicable", "unknown") and desc:
            alt = self.vocab.classify_type(parsed.get("type_phrase") or "")
            if alt.canonical:
                tc = alt
                tc.match_class, tc.method = "derived_from_description", "description:" + (parsed.get("type_phrase") or "")
        if f.get("asset_type") is not None:
            self.note_vocab("type", f.get("asset_type"), role, tc)
        out.update(type_raw=clean(f.get("asset_type")) or None,
                   type_canonical=tc.canonical, family=tc.extra.get("family"), entity_role=tc.extra.get("role"),
                   type_method=f"{tc.match_class}:{tc.method}")
        if tc.role == "status":
            self.issue("info", "status_in_type_field", f"Type field holds a status word '{clean(f.get('asset_type'))}'", batch["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], "asset_type")
        # ---- make
        mc = self.vocab.classify_make(f.get("make"), ctx)
        if f.get("make") is not None:
            self.note_vocab("make", f.get("make"), role, mc)
        make_canon, make_class, make_role = None, mc.match_class, mc.role
        if mc.match_class in ("user_approved", "verified_exact", "verified_alias", "observed_unverified") and mc.canonical:
            make_canon = mc.canonical
        elif mc.role not in ("placeholder", "status", "capacity", "missing") and clean(f.get("make")):
            make_canon = None  # unresolved: raw label shown, no canonical claim
        capacity = clean(f.get("capacity")) or None
        if mc.role == "capacity":
            capacity = capacity or clean(f.get("make"))
            self.issue("info", "capacity_in_make_field", f"Make field holds a capacity '{clean(f.get('make'))}' - treated as capacity candidate, not OEM",
                       batch["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], "make")
        if make_canon is None and parsed.get("make") and mc.role in ("missing", "placeholder", "capacity", "brand_plus_text", "unknown"):
            if mc.role == "brand_plus_text" or mc.role in ("missing", "placeholder", "capacity"):
                make_canon, make_class = parsed["make"], "derived_from_description"
                make_role = "brand"
        if make_canon and parsed.get("make") and parsed["make"] != make_canon and mc.match_class in ("verified_exact", "verified_alias", "user_approved"):
            self.issue("warning", "make_contradiction", f"Make field '{clean(f.get('make'))}' contradicts description brand '{parsed['make']}' - field kept",
                       batch["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], "make")
        out.update(make_raw=clean(f.get("make")) or None, make_canonical=make_canon, make_role=make_role,
                   make_method=f"{make_class}:{mc.method}", make_suggestion=mc.suggestion)
        # ---- model
        model_raw = clean(f.get("model")) or None
        model = model_raw
        if model_raw is None and parsed.get("model"):
            model = parsed["model"]
        if model_raw is not None:
            self.note_vocab("model", model_raw, role, canonical=model_raw, mclass="observed")
        out.update(model_raw=model_raw, model=model)
        cap = V.parse_capacity(capacity or "") or (parsed.get("capacity") if parsed else None)
        out.update(capacity=capacity or (cap["text"] if cap else None),
                   capacity_value=cap["value"] if cap else None, capacity_unit=cap["unit"] if cap else None,
                   description=desc or None)
        return out

    # ------------------------------------------------------------ asset
    def build_assets(self):
        obs = []
        for b in self.batches("asset"):
            for r, f, extra in self.mapped_rows(b):
                ids = {}
                for k in ("asset_id", "serial_no", "chassis_no", "engine_no", "registration_no"):
                    v, flags = ident(f.get(k))
                    ids[k] = v if v and not is_null(v) else None
                    for fl in flags:
                        self.issue("warning", fl, f"{k} '{v}' may have lost precision in Excel", b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], k)
                item = self.classify_item(f, "asset", b, r)
                qty = self.num(f.get("qty"), b, r, "qty")
                if ids["asset_id"]:
                    key, cls = "ID:" + norm(ids["asset_id"]), "asset_id"
                elif ids["serial_no"] and item["make_canonical"]:
                    key, cls = f"SN:{norm(item['make_canonical'])}|{compact(ids['serial_no'])}", "serial_make"
                elif ids["registration_no"]:
                    key, cls = "REG:" + compact(ids["registration_no"]), "registration"
                elif ids["chassis_no"]:
                    key, cls = "CH:" + compact(ids["chassis_no"]), "chassis"
                else:
                    key, cls = f"ROW:{r['row_id']}", ("group_quantity" if (qty or 1) > 1 else "unresolved")
                    self.issue("info", "identity_unresolved", "No asset ID / serial / registration: record kept as unresolved identity (not a verified physical asset)",
                               b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"])
                snap = self.date(f.get("snapshot_date"), b, r, "snapshot_date") or b["as_of_date"]
                site_raw = clean(f.get("site")) or None
                site_key = None
                if site_raw and not is_null(site_raw) and not UNALLOCATED_WORDS.match(norm(site_raw)):
                    site_key = norm(site_raw)
                    self.note_vocab("site", site_raw, "asset", canonical=site_key, mclass="observed")
                dims, smethod = V.classify_status(f.get("status"), self.vocab)
                if f.get("status") is not None:
                    self.note_vocab("status", f.get("status"), "asset", canonical=json.dumps(dims) if dims else None,
                                    mclass="ambiguous" if dims.get("ambiguous") else ("rule" if dims else "unknown"))
                dept_raw = clean(f.get("department")) or None
                dept = norm(dept_raw) if dept_raw and not is_null(dept_raw) else None
                if dept_raw:
                    self.note_vocab("department", dept_raw, "asset", canonical=dept, mclass="observed")
                own = V.classify_ownership(f.get("ownership")) if f.get("ownership") is not None else "unknown"
                acq_val = self.num(f.get("acquisition_value"), b, r, "acquisition_value")
                obs.append(dict(
                    row_id=r["row_id"], batch_id=b["batch_id"], snapshot_date=snap, observed_date=snap,
                    identity_key=key, identity_class=cls, **ids, **{k: v for k, v in item.items() if k != "make_suggestion"},
                    department_raw=dept_raw, department=dept, using_department=norm(f.get("using_department")) or None,
                    sbu=clean(f.get("sbu")) or None, site_raw=site_raw, site_key=site_key,
                    site_status=V.classify_site_status(f.get("site_status")) if f.get("site_status") is not None else None,
                    project=clean(f.get("project")) or None, location=None,
                    allocation_date=self.date(f.get("allocation_date"), b, r, "allocation_date"),
                    status_raw=clean(f.get("status")) or None, op_condition=dims.get("op_condition"),
                    availability=dims.get("availability"), usage=dims.get("usage"), in_transit=dims.get("in_transit"),
                    lifecycle=dims.get("lifecycle"), status_method=smethod,
                    ownership=own, vendor=clean(f.get("vendor")) or None,
                    acquisition_date=self.date(f.get("acquisition_date"), b, r, "acquisition_date"),
                    acquisition_value=acq_val, currency=paths.settings()["currency"] if acq_val is not None else None,
                    qty=qty, extra_json=json.dumps({**extra, "unallocated_label": bool(site_raw and UNALLOCATED_WORDS.match(norm(site_raw))),
                                                    "remarks": clean(f.get("remarks")) or None,
                                                    "po_no": clean(f.get("po_no")) or None, **self._ops_extra(f, b, r)},
                                                   default=str, ensure_ascii=False)))
                if dims.get("ambiguous"):
                    self.issue("info", "ambiguous_status", f"Status '{clean(f.get('status'))}' is ambiguous; map it in Review > Vocabulary",
                               b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], "status")
        cols = list(obs[0].keys()) if obs else []
        for o in obs:
            self.con.execute(f"INSERT INTO asset_obs ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [o[c] for c in cols])
        return len(obs)

    # ------------------------------------------------------------ sites
    def build_sites(self):
        sites: dict[str, dict] = {}
        for r in self.con.execute("SELECT site_key, site_raw, site_status, snapshot_date, project FROM asset_obs WHERE site_key IS NOT NULL ORDER BY snapshot_date"):
            s = sites.setdefault(r["site_key"], {"variants": set(), "status": "unknown", "src": None, "date": None, "project": None})
            s["variants"].add(r["site_raw"])
            if r["site_status"] and r["site_status"] != "unknown":
                s["status"], s["src"], s["date"] = r["site_status"], "asset_register", r["snapshot_date"]
            s["project"] = s["project"] or r["project"]
        for b in self.batches("site_master"):
            for r, f, _ in self.mapped_rows(b):
                raw = clean(f.get("site"))
                if not raw:
                    continue
                k = norm(raw)
                s = sites.setdefault(k, {"variants": set(), "status": "unknown", "src": None, "date": None, "project": None})
                s["variants"].add(raw)
                st = V.classify_site_status(f.get("site_status"))
                if s["src"] == "asset_register" and st != s["status"] and st != "unknown":
                    self.issue("warning", "site_status_conflict", f"Site '{raw}': master says {st}, asset register says {s['status']} - master used",
                               b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], "site_status")
                if st != "unknown":
                    s["status"], s["src"] = st, "site_master"
                    s["date"] = self.date(f.get("status_date"), b, r, "status_date") or b["as_of_date"]
                s["project"] = clean(f.get("project")) or s["project"]
        for k, s in sites.items():
            self.con.execute("INSERT INTO site VALUES (?,?,?,?,?,?,?)",
                             (k, sorted(s["variants"])[0], json.dumps(sorted(s["variants"]), ensure_ascii=False), s["status"], s["src"], s["date"], s["project"]))
        # similar site labels -> review suggestions only (never merged)
        keys = sorted(sites)
        for i, a in enumerate(keys):
            for bkey in keys[i + 1:i + 40]:
                if compact(a) == compact(bkey):
                    self.issue("info", "site_alias_candidate", f"Site labels '{a}' and '{bkey}' differ only by punctuation/spacing - review (not merged)")

    # ------------------------------------------------------------ PO / DO
    def _line_keys(self, rows, doc_field, line_field):
        """Assign line keys. Missing line number -> per-document sequence (method flagged)."""
        seq: Counter = Counter()
        seen: dict[str, int] = {}
        for r, f, _ in rows:
            doc = ident(f.get(doc_field))[0]
            line = ident(f.get(line_field))[0] if f.get(line_field) is not None else ""
            if not line:
                fp = json.dumps(sorted((k, str(v)) for k, v in f.items() if v is not None))
                if fp in seen:  # exact duplicate export row without a line number -> same line
                    yield r, f, doc, f"#{seen[fp]}", "row_sequence_duplicate"
                    continue
                seq[doc] += 1
                seen[fp] = seq[doc]
            yield r, f, doc, (line or f"#{seq[doc]}"), ("line_no" if line else "row_sequence")

    @staticmethod
    def _unnumbered_key(kind, r, f, counter: dict) -> str:
        """Stable key for a row without a document number: content fingerprint + occurrence.
        The same row in a re-exported file gets the same key; nothing is merged across different content."""
        import hashlib
        fp = json.dumps([r["sheet_name"]] + sorted((k, str(v)) for k, v in f.items() if v is not None and k not in ("po_line_no", "do_line_no")), ensure_ascii=False)
        h = hashlib.sha1(fp.encode("utf-8")).hexdigest()[:12]
        counter[h] = counter.get(h, 0) + 1
        return f"UNNUMBERED-{kind}|{h}|{counter[h]}"  # occurrence > 1 = identical rows kept as separate units (flagged)

    def _ops_extra(self, f, b, r) -> dict:
        """Operational attributes carried for the Asset Management layer (raw kept; parsing done in aic.ops)."""
        out = {}
        for k in ("pi_no", "grn_no", "credit_period", "foc", "remarks"):
            v = clean(f.get(k))
            if v:
                out[k] = v
        if f.get("pi_date") not in (None, ""):
            out["pi_date"] = self.date(f.get("pi_date"), b, r, "pi_date")
        return out

    def build_po(self):
        current: dict[str, dict] = {}
        for b in self.batches("po"):
            rows = list(self.mapped_rows(b))
            unnumbered: dict[str, int] = {}
            seen_in_batch: dict[str, dict] = {}
            for r, f, doc, line, lmethod in self._line_keys(rows, "po_no", "po_line_no"):
                if not doc or is_null(doc):
                    # planning rows (PO not yet raised): kept as planned lines for Asset Management,
                    # excluded from PO quantity reconciliation
                    key = self._unnumbered_key("PO", r, f, unnumbered)
                    if not key.endswith("|1"):
                        self.issue("info", "identical_unnumbered_rows", "Row identical to an earlier row without a PO number - kept as a separate unit; check it is not a duplicate",
                                   b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"])
                    doc = None
                    self.issue("warning", "po_number_missing", "Row without PO number - kept as a planned line (PO number pending); excluded from PO quantity reconciliation",
                               b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], "po_no")
                else:
                    key = f"{norm(doc)}|{norm(line)}"
                rev = clean(f.get("revision")) or ""
                item = self.classify_item(f, "po", b, r)
                status = clean(f.get("po_status"))
                qty = self.num(f.get("qty"), b, r, "qty")
                canc = self.num(f.get("cancelled_qty"), b, r, "cancelled_qty")
                rec = dict(po_line_key=key, row_id=r["row_id"], batch_id=b["batch_id"], sheet_name=r["sheet_name"], row_num=r["row_num"],
                           po_no=doc, po_line_no=line, revision=rev or None, po_date=self.date(f.get("po_date"), b, r, "po_date"),
                           status_raw=status or None, is_cancelled=int(bool(CANCEL_RE.search(norm(status))) and not canc),
                           vendor=clean(f.get("vendor")) or None, item_code=ident(f.get("item_code"))[0] or None,
                           description=item["description"], type_canonical=item["type_canonical"], family=item["family"],
                           make_canonical=item["make_canonical"] or (item["make_raw"] if item["make_role"] not in ("placeholder", "status", "capacity", "missing") else None),
                           model=item["model"], capacity=item["capacity"], capacity_value=item["capacity_value"], capacity_unit=item["capacity_unit"],
                           qty=qty, cancelled_qty=canc, uom=norm(f.get("uom")) or None, rate=self.num(f.get("rate"), b, r, "rate"),
                           amount=self.num(f.get("amount"), b, r, "amount"), currency=norm(f.get("currency")) or None,
                           due_date=self.date(f.get("due_date"), b, r, "due_date"),
                           site_raw=clean(f.get("site")) or None, site_key=norm(f.get("site")) or None,
                           department=norm(f.get("department")) or None, superseded_rows=0,
                           extra_json=json.dumps({"line_key_method": lmethod, **self._ops_extra(f, b, r)}, default=str))
                if f.get("vendor"):
                    self.note_vocab("vendor", f.get("vendor"), "po", canonical=norm(f.get("vendor")), mclass="observed")
                if qty is None:
                    self.issue("warning", "po_qty_missing", "PO line without quantity", b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], "qty")
                elif qty < 0:
                    self.issue("warning", "po_negative_qty", "Negative PO quantity (correction?) kept signed", b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], "qty")
                if key in seen_in_batch:
                    prev = seen_in_batch[key]
                    if rev and (prev["revision"] or "") < rev:
                        rec["superseded_rows"] = prev["superseded_rows"] + 1
                        seen_in_batch[key] = rec
                    elif prev["qty"] == rec["qty"] and prev["description"] == rec["description"]:
                        prev["superseded_rows"] += 1
                        self.issue("warning", "duplicate_po_line", f"Duplicate PO line {doc}/{line} in same file - counted once", b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"])
                    else:
                        self.issue("error", "conflicting_po_line", f"PO line {doc}/{line} appears twice with different values and no revision - first kept; review",
                                   b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"])
                    continue
                seen_in_batch[key] = rec
            for key, rec in seen_in_batch.items():
                if key in current:  # later file supersedes (amendment / refreshed export)
                    old = current[key]
                    rec["superseded_rows"] += old["superseded_rows"] + 1
                    if old["qty"] != rec["qty"]:
                        self.issue("info", "po_line_amended", f"PO line {rec['po_no']}/{rec['po_line_no']} quantity changed {old['qty']} -> {rec['qty']} in later file (later file used)",
                                   rec["batch_id"], rec["row_id"], rec["sheet_name"], rec["row_num"], "qty")
                current[key] = rec
        for rec in current.values():
            cols = list(rec.keys())
            self.con.execute(f"INSERT INTO po_line ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [rec[c] for c in cols])
        return len(current)

    def build_do(self):
        current: dict[str, dict] = {}
        for b in self.batches("do"):
            rows = list(self.mapped_rows(b))
            unnumbered: dict[str, int] = {}
            for r, f, doc, line, lmethod in self._line_keys(rows, "do_no", "do_line_no"):
                if not doc or is_null(doc):
                    key = self._unnumbered_key("DO", r, f, unnumbered)
                    if not key.endswith("|1"):
                        self.issue("info", "identical_unnumbered_rows", "Row identical to an earlier row without a DO number - kept as a separate unit; check it is not a duplicate",
                                   b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"])
                    doc = None
                    self.issue("warning", "do_number_missing", "Row without DO number - kept as a DO-evidence line; links to a PO only through an explicit PO reference",
                               b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"], "do_no")
                else:
                    key = f"{norm(doc)}|{norm(line)}"
                item = self.classify_item(f, "do", b, r)
                status = norm(f.get("do_status"))
                dtype = norm(f.get("do_type"))
                q_iss = self.num(f.get("qty_issued"), b, r, "qty_issued")
                q_dis = self.num(f.get("qty_dispatched"), b, r, "qty_dispatched")
                q_rec = self.num(f.get("qty_received"), b, r, "qty_received")
                d_dis = self.date(f.get("dispatch_date"), b, r, "dispatch_date")
                d_rec = self.date(f.get("receipt_date"), b, r, "receipt_date")
                ev = []
                if q_dis is None and q_iss is not None and (d_dis or DISPATCHED_RE.search(status)):
                    q_dis = q_iss
                    ev.append("dispatched_qty_from_" + ("dispatch_date" if d_dis else "status"))
                if q_rec is None and (d_rec or RECEIVED_RE.search(status)) and (q_dis is not None or q_iss is not None):
                    q_rec = q_dis if q_dis is not None else q_iss
                    ev.append("received_qty_from_" + ("receipt_date" if d_rec else "status"))
                is_rev = int(bool(RETURN_RE.search(dtype + " " + status)) or (q_iss is not None and q_iss < 0))
                po_no = ident(f.get("po_no"))[0] or None
                is_tr = int(bool(TRANSFER_RE.search(dtype)) or (not po_no and bool(clean(f.get("from_site"))) and bool(clean(f.get("to_site")))))
                rec = dict(do_line_key=key, row_id=r["row_id"], batch_id=b["batch_id"], sheet_name=r["sheet_name"], row_num=r["row_num"],
                           do_no=doc, do_line_no=line, do_date=self.date(f.get("do_date"), b, r, "do_date"),
                           do_type=clean(f.get("do_type")) or None, status_raw=clean(f.get("do_status")) or None,
                           po_no=po_no, po_line_no=ident(f.get("po_line_no"))[0] or None,
                           item_code=ident(f.get("item_code"))[0] or None, description=item["description"],
                           type_canonical=item["type_canonical"],
                           make_canonical=item["make_canonical"] or (item["make_raw"] if item["make_role"] not in ("placeholder", "status", "capacity", "missing") else None),
                           model=item["model"], qty_issued=q_iss, qty_dispatched=q_dis, qty_received=q_rec,
                           uom=norm(f.get("uom")) or None, dispatch_date=d_dis, receipt_date=d_rec,
                           from_site=clean(f.get("from_site")) or None, to_site_raw=clean(f.get("to_site")) or None,
                           to_site_key=norm(f.get("to_site")) or None, vendor=clean(f.get("vendor")) or None,
                           asset_id=ident(f.get("asset_id"))[0] or None, serial_no=ident(f.get("serial_no"))[0] or None,
                           is_transfer=is_tr, is_reversal=is_rev, superseded_rows=0,
                           extra_json=json.dumps({"line_key_method": lmethod, "evidence": ev, **self._ops_extra(f, b, r)}, default=str))
                if key in current:
                    old = current[key]
                    if old["batch_id"] == b["batch_id"]:
                        if (old["qty_issued"], old["po_no"]) == (q_iss, po_no):
                            old["superseded_rows"] += 1
                            self.issue("warning", "duplicate_do_line", f"Duplicate DO line {doc}/{line} in same file - counted once", b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"])
                        else:
                            self.issue("error", "conflicting_do_line", f"DO line {doc}/{line} repeated with different values - first kept; review", b["batch_id"], r["row_id"], r["sheet_name"], r["row_num"])
                        continue
                    rec["superseded_rows"] = old["superseded_rows"] + 1
                current[key] = rec
        for rec in current.values():
            cols = list(rec.keys())
            self.con.execute(f"INSERT INTO do_line ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [rec[c] for c in cols])
        return len(current)

    # ------------------------------------------------------------ run
    def run(self) -> dict:
        t0 = __import__("time").time()
        with db.transaction(self.con):
            for t in ("asset_obs", "site", "po_line", "do_line", "po_do_link", "txn_asset_link", "vocab_obs"):
                self.con.execute(f"DELETE FROM {t}")
            self.con.execute("DELETE FROM data_quality_issue WHERE phase='build'")
            n_obs = self.build_assets()
            self.build_sites()
            n_po = self.build_po()
            n_do = self.build_do()
            n_link = podo.link(self.con, self)
            n_alink = assetlink.link(self.con)
            for (fld, raw, role), e in self.vocab_counter.items():
                self.con.execute("INSERT OR REPLACE INTO vocab_obs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                 (fld, raw, norm(raw), e["canonical"], e["role"], e["class"], e["method"], e["n"], role, e["suggestion"], e["score"]))
            self.con.executemany("INSERT INTO data_quality_issue(phase,batch_id,row_id,sheet_name,row_num,column_name,severity,code,message) VALUES (?,?,?,?,?,?,?,?,?)", self.dq)
            ver = int(db.get_state(self.con, "build_version", 0)) + 1
            db.set_state(self.con, "build_version", ver)
            db.set_state(self.con, "last_build", db.now())
            res = {"asset_observations": n_obs, "po_lines": n_po, "do_lines": n_do, "links": n_link, "asset_links": n_alink, "dq_issues": len(self.dq),
                   "build_version": ver, "seconds": round(__import__("time").time() - t0, 3)}
            db.audit(self.con, "canonical_rebuild", **res)
        return res


def rebuild(con) -> dict:
    return Builder(con).run()
