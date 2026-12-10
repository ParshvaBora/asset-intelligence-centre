"""Domain vocabulary: classify raw tokens (make/type/model/status/site) into candidate
semantic roles and canonical values, with transparent evidence classes.

Match classes (ordered by trust):
  user_approved      a persisted human decision applies
  verified_exact     exact dictionary entry
  verified_alias     curated alias with verified relationship (spelling/orthography)
  review             candidate only (review alias or fuzzy suggestion) - NOT applied
  unknown            nothing known; raw label kept
  not_applicable     placeholder / missing
Fuzzy similarity only ever produces *suggestions* (review queue); it never
changes a canonical value. Model suffixes are compared exactly after spacing
normalisation (W100H != W100HR, HD99 != HD99i).
"""
from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field

from .. import paths
from .text import clean, compact, is_null, jaro_winkler, norm

CAPACITY_RE = re.compile(
    r"(?<![A-Z0-9])(\d+(?:\.\d+)?)\s*(LTRS?|LITRES?|LITERS?|KL|KVA|KW|HP|TONS?|TONNES?|MT|T|CUM|M3|CU\.?M|CFM|TPH|MM|FT|KG|CC)(?![A-Z])")
SPEC_ONLY_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*(LTRS?|LITRES?|KL|KVA|KW|HP|TONS?|MT|T|CUM|M3|CFM|TPH|MM|M|FT|KG|CC|X)\s*$")
COMPANY_RE = re.compile(r"\b(PVT|PRIVATE|LTD|LIMITED|LLP|ENTERPRISES?|INDUSTRIES|ENGINEERS?|ENGINEERING|TRADERS?|CORPORATION|CORP|CO\.|AGENCIES|SOLUTIONS|INFRA)\b")
STATUS_WORDS = {"NOT PURCHASED": "status", "CANCELLED": "status", "CANCELED": "status", "SCRAP": "status", "SOLD": "status"}
PLACEHOLDER_WORDS = {"LOCAL": "placeholder", "UNKNOWN": "placeholder", "OTHERS": "placeholder", "OTHER": "placeholder", "MISC": "placeholder"}
MODEL_TOKEN_RE = re.compile(r"^(?=.*\d)[A-Z]{0,6}[\- ]?\d{1,5}[A-Z0-9\-\.\/]{0,8}$")

UNIT_CANON = {"LTR": "L", "LTRS": "L", "LITRE": "L", "LITRES": "L", "LITER": "L", "LITERS": "L", "KL": "KL", "TONS": "T", "TON": "T",
              "TONNE": "T", "TONNES": "T", "MT": "T", "CUM": "M3", "CU.M": "M3", "CUM.": "M3", "CU M": "M3"}

# ---------------------------------------------------------------- status rules
# Each rule: (pattern, {dimension: value}). Evaluated in order; all matches merge.
STATUS_RULES = [
    (r"\b(SCRAP(PED)?|SOLD|DISPOSED|WRITTEN OFF|WRITE OFF|RETIRED|CONDEMNED)\b", {"lifecycle": "retired", "availability": "unavailable"}),
    (r"\b(BREAK ?DOWN|B/D|BD|UNDER REPAIR|REPAIR|DAMAGED)\b", {"op_condition": "breakdown", "availability": "unavailable"}),
    (r"\b(MAINTENANCE|SERVICING|UNDER SERVICE|WORKSHOP|PM)\b", {"op_condition": "maintenance", "availability": "unavailable"}),
    (r"\b(IN ?TRANSIT|ON THE WAY|MOBILI[SZ](ING|ATION)|DISPATCHED)\b", {"in_transit": 1}),
    (r"\b(IDLE|STAND ?-?BY)\b", {"usage": "confirmed_idle"}),
    (r"^(WORKING|RUNNING|OPERATIONAL|IN OPERATION|IN USE|DEPLOYED)$", {"usage": "confirmed_working", "op_condition": "operational"}),
    (r"\bON ?-?HIRE\b", {"availability": "committed"}),
    (r"\bOFF ?-?HIRE\b", {"availability": "unknown_offhire"}),
    (r"^(AVAILABLE|FREE|READY|READY TO DEPLOY)$", {"availability": "confirmed_available"}),
]
AMBIGUOUS_STATUS = re.compile(r"\b(NOT WORKING|NON WORKING|INACTIVE|NOT IN USE|PARKED)\b")

SITE_STATUS_RULES = [
    (r"\b(INACTIVE|IN-ACTIVE|NON[- ]?ACTIVE|NOT ACTIVE)\b", "inactive"),
    (r"\b(CLOSED|COMPLETED|DEMOBILI[SZ]ED|SHUT)\b", "closed"),
    (r"\b(SUSPENDED|ON HOLD|HOLD)\b", "inactive"),
    (r"\b(PLANNED|UPCOMING|PROPOSED|NEW SITE)\b", "planned"),
    (r"\b(ACTIVE|RUNNING|ONGOING|ON-GOING|OPERATIONAL|WIP)\b", "active"),
]
OWNERSHIP_RULES = [
    (r"\b(OWNED|OWN|COMPANY OWNED|SELF)\b", "owned"),
    (r"\b(HIRED|HIRE|RENTED|RENTAL[ -]IN|THIRD PARTY)\b", "hired"),
    (r"\b(LEASED|LEASE)\b", "leased"),
]


@dataclass
class Classified:
    raw: str
    canonical: str | None = None
    role: str | None = None
    match_class: str = "unknown"
    method: str = ""
    suggestion: str | None = None
    score: float | None = None
    extra: dict = field(default_factory=dict)


class Vocabulary:
    def __init__(self, con=None):
        self.brand_alias: dict[str, tuple[str, str, str]] = {}  # norm alias -> (canonical, status, group)
        self.brand_review: dict[str, str] = {}
        self.brand_groups: dict[str, str] = {}
        self.type_terms: dict[str, dict] = {}  # norm term -> info
        self.model_ref: dict[tuple[str, str], dict] = {}
        self.decisions: dict[tuple[str, str], list[dict]] = {}
        self._load_public()
        if con is not None:
            self._load_private(con)
        self._phrases = sorted(self.type_terms, key=len, reverse=True)
        self._brand_phrases = sorted(self.brand_alias, key=len, reverse=True)

    # ------------------------------------------------------------ loading
    def _load_public(self):
        seed = paths.REFERENCE_DIR / "seed"
        with open(seed / "brand_dictionary.csv", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                a = norm(r["alias"])
                if r["alias_status"] in ("exact", "verified_alias"):
                    self.brand_alias[a] = (r["canonical_brand"], r["alias_status"], r["group_or_parent"])
                else:
                    self.brand_review[a] = r["canonical_brand"]
                if r["group_or_parent"]:
                    self.brand_groups[r["canonical_brand"]] = r["group_or_parent"]
        with open(seed / "equipment_taxonomy.csv", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                self.type_terms[norm(r["term"])] = {"canonical": r["canonical_type"], "family": r["family"],
                                                    "role": r["entity_role"], "deployable": r["deployable"],
                                                    "features": r["comparison_features"], "source": "public_taxonomy"}
        mr = seed / "model_reference.csv"
        if mr.exists():
            with open(mr, encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    self.model_ref[(norm(r["brand"]), compact(r["model"]))] = r

    def _load_private(self, con):
        for r in con.execute("SELECT * FROM internal_type_term"):
            key = norm(r["raw_term"])
            if key in self.type_terms:
                continue  # public taxonomy wins for canonical naming; internal term still recognised
            self.type_terms[key] = {"canonical": r["canonical_candidate"], "family": r["family"], "role": r["entity_role"],
                                    "deployable": "context", "features": r["compatibility_fields"], "source": "internal_A4"}
        for r in con.execute("SELECT * FROM internal_make_term"):
            key = norm(r["raw_term"])
            if key in self.brand_alias or key in self.brand_review:
                continue
            role = r["entity_role"]
            if role == "brand_or_make_candidate" and r["status"] == "observed_brand_candidate":
                self.brand_alias[key] = (clean(r["canonical_candidate"]) or key, "observed_unverified", "")
            elif r["status"] == "review_alias" and r["canonical_candidate"]:
                self.brand_review[key] = r["canonical_candidate"]
        for r in con.execute("SELECT * FROM value_decision WHERE active=1 ORDER BY id"):
            self.decisions.setdefault((r["field"], r["raw_norm"]), []).append(dict(r))

    def decision(self, fld: str, raw: str, ctx: dict | None = None) -> dict | None:
        cands = self.decisions.get((fld, norm(raw)), [])
        best = None
        for d in cands:  # scoped decisions beat global ones; later beats earlier
            scope = json.loads(d["scope_json"]) if d["scope_json"] else {}
            if scope and not all(norm((ctx or {}).get(k, "")) == norm(v) for k, v in scope.items()):
                continue
            if best is None or (bool(scope) >= bool(json.loads(best["scope_json"] or "{}"))):
                best = d
        return best

    # ------------------------------------------------------------ make
    def classify_make(self, raw, ctx: dict | None = None) -> Classified:
        c = Classified(raw=raw if raw is not None else "")
        k = norm(raw)
        if not k:
            c.match_class, c.role = "not_applicable", "missing"
            return c
        d = self.decision("make", k, ctx)
        if d:
            c.method = f"user_decision#{d['id']}"
            if d["decision"] == "map":
                c.canonical, c.role, c.match_class = d["canonical_value"], d["semantic_role"] or "brand", "user_approved"
                return c
            if d["decision"] in ("not_a_make", "null_token"):
                c.role, c.match_class = d["semantic_role"] or "not_a_make", "user_approved"
                return c
            # reject -> fall through but suppress suggestion
        if k in STATUS_WORDS:
            c.role, c.match_class, c.method = "status", "not_applicable", "status_word"
            return c
        if k in PLACEHOLDER_WORDS or is_null(k):
            c.role, c.match_class, c.method = "placeholder", "not_applicable", "placeholder_word"
            return c
        if SPEC_ONLY_RE.match(k):
            c.role, c.match_class, c.method = "capacity", "not_applicable", "capacity_pattern"
            c.extra["capacity"] = k
            return c
        if k in self.brand_alias:
            canon, status, group = self.brand_alias[k]
            c.canonical, c.role = canon, "brand"
            c.match_class = {"exact": "verified_exact", "verified_alias": "verified_alias"}.get(status, "observed_unverified")
            c.method = f"brand_dictionary:{status}"
            c.extra["group"] = group
            return c
        # brand inside a longer label e.g. 'TATA HITACHI EX200'
        for phrase in self._brand_phrases:
            if len(phrase) >= 3 and re.search(rf"(?<![A-Z0-9]){re.escape(phrase)}(?![A-Z0-9])", k):
                canon, status, _ = self.brand_alias[phrase]
                c.canonical, c.role, c.match_class = None, "brand_plus_text", "review"
                c.suggestion, c.score, c.method = canon, 0.9, f"contains_brand:{phrase}"
                break
        if COMPANY_RE.search(k):
            c.role = "vendor_or_company_candidate"
            c.method = c.method or "company_suffix"
        if k in self.brand_review and d is None:
            c.role, c.match_class = c.role or "brand_candidate", "review"
            c.suggestion, c.score, c.method = self.brand_review[k], 0.95, "review_alias"
            return c
        if c.suggestion is None and d is None:
            s, score = self.fuzzy_brand(k)
            if s:
                c.suggestion, c.score, c.match_class = s, round(score, 3), "review"
                c.method = c.method or "fuzzy_jaro_winkler"
        c.role = c.role or "unknown"
        return c

    def fuzzy_brand(self, k: str) -> tuple[str | None, float]:
        kc = compact(k)
        if len(kc) < 4:
            return None, 0.0
        best, bs = None, 0.0
        for alias, (canon, _, _) in self.brand_alias.items():
            ac = compact(alias)
            if abs(len(ac) - len(kc)) > 3 or ac[:1] != kc[:1]:
                continue  # blocking: same first char, similar length
            s = jaro_winkler(kc, ac)
            if s > bs:
                best, bs = canon, s
        return (best, bs) if bs >= 0.9 else (None, bs)

    # ------------------------------------------------------------ type
    def classify_type(self, raw, ctx: dict | None = None) -> Classified:
        c = Classified(raw=raw if raw is not None else "")
        k = norm(raw)
        if not k or is_null(k):
            c.match_class, c.role = "not_applicable", "missing"
            return c
        if k in STATUS_WORDS:
            c.match_class, c.role, c.method = "not_applicable", "status", "status_word"
            return c
        d = self.decision("type", k, ctx)
        if d and d["decision"] == "map":
            info = self._type_info(d["canonical_value"])
            c.canonical, c.match_class, c.method = d["canonical_value"], "user_approved", f"user_decision#{d['id']}"
            c.extra = {"family": info.get("family") if info else None, "role": info.get("role") if info else d["semantic_role"],
                       "deployable": info.get("deployable") if info else "context"}
            return c
        m = re.match(r"^(.+?)\s+TO\s+(.+)$", k)
        if m and m.group(2) in self.type_terms:
            info = self.type_terms[m.group(2)]
            c.canonical, c.match_class, c.method = info["canonical"], "verified_exact", "conversion_label"
            c.extra = {"family": info["family"], "role": "converted_" + info["role"], "deployable": info["deployable"],
                       "converted_from": m.group(1)}
            return c
        if k in self.type_terms:
            info = self.type_terms[k]
            c.canonical, c.match_class, c.method = info["canonical"], "verified_exact", info["source"]
            c.extra = {"family": info["family"], "role": info["role"], "deployable": info["deployable"]}
            return c
        hit = self.find_type_phrase(k)
        if hit:
            info = self.type_terms[hit]
            c.canonical, c.match_class, c.method = info["canonical"], "high_confidence", f"phrase:{hit}"
            c.extra = {"family": info["family"], "role": info["role"], "deployable": info["deployable"]}
            return c
        c.role = "unknown"
        return c

    def _type_info(self, canonical: str) -> dict | None:
        for v in self.type_terms.values():
            if v["canonical"] == canonical:
                return v
        return None

    def find_type_phrase(self, text: str) -> str | None:
        k = norm(text)
        for p in self._phrases:
            if len(p) >= 3 and re.search(rf"(?<![A-Z0-9]){re.escape(p)}(?![A-Z0-9])", k):
                return p
        return None

    def find_brand_phrase(self, text: str) -> tuple[str, str] | None:
        k = norm(text)
        for p in self._brand_phrases:
            if len(p) >= 2 and re.search(rf"(?<![A-Z0-9&]){re.escape(p)}(?![A-Z0-9&])", k):
                return p, self.brand_alias[p][0]
        return None

    # ------------------------------------------------------------ description parsing
    def parse_description(self, text) -> dict:
        """Detect make/model/type/capacity candidates in free text. Candidates only."""
        out: dict = {}
        k = norm(text)
        if not k:
            return out
        b = self.find_brand_phrase(k)
        if b:
            phrase, canon = b
            out["make"] = canon
            after = re.split(rf"(?<![A-Z0-9]){re.escape(phrase)}(?![A-Z0-9])", k, maxsplit=1)[1].strip().split()
            if after:
                tok = after[0]
                if len(after) > 1 and re.fullmatch(r"[A-Z]{1,3}", after[1]) and re.fullmatch(r"[A-Z]*\d+", tok) and not self.find_type_phrase(after[1]):
                    tok = tok + " " + after[1]  # e.g. 'W 100 H' style split suffix
                if len(after) > 1 and re.fullmatch(r"[A-Z]{1,3}", tok) and re.fullmatch(r"\d+[A-Z0-9]*", after[1]):
                    tok = tok + " " + after[1]
                    if len(after) > 2 and re.fullmatch(r"[A-Z]{1,3}", after[2]) and not self.find_type_phrase(after[2]):
                        tok += " " + after[2]
                if MODEL_TOKEN_RE.match(tok.replace(" ", "")):
                    out["model"] = tok
        t = self.find_type_phrase(k)
        if t:
            out["type"] = self.type_terms[t]["canonical"]
            out["type_phrase"] = t
        cap = parse_capacity(k)
        if cap:
            out["capacity"] = cap
        return out

    def model_evidence(self, brand: str | None, model: str | None) -> dict | None:
        if not brand or not model:
            return None
        return self.model_ref.get((norm(brand), compact(model)))


def parse_capacity(text) -> dict | None:
    m = CAPACITY_RE.search(norm(text))
    if not m:
        return None
    unit = m.group(2).replace(" ", "")
    unit = UNIT_CANON.get(unit, unit)
    return {"value": float(m.group(1)), "unit": unit, "text": m.group(0)}


def classify_status(raw, decisions: Vocabulary | None = None) -> tuple[dict, str]:
    """Map a raw operational status to independent dimensions. Unknown stays unknown."""
    k = norm(raw)
    dims: dict = {}
    if not k or is_null(k):
        return dims, "missing"
    if decisions:
        d = decisions.decision("status", k)
        if d and d["decision"] == "map" and d["canonical_value"]:
            try:
                return json.loads(d["canonical_value"]), f"user_decision#{d['id']}"
            except ValueError:
                pass
    if AMBIGUOUS_STATUS.search(k):
        return {"ambiguous": 1}, "ambiguous_status_needs_mapping"
    for pat, vals in STATUS_RULES:
        if re.search(pat, k):
            for dk, dv in vals.items():
                dims.setdefault(dk, dv)
    return dims, ("rule" if dims else "unrecognised")


def classify_site_status(raw) -> str:
    k = norm(raw)
    if not k or is_null(k):
        return "unknown"
    for pat, v in SITE_STATUS_RULES:
        if re.search(pat, k):
            return v
    return "unknown"


def classify_ownership(raw) -> str:
    k = norm(raw)
    if not k or is_null(k):
        return "unknown"
    for pat, v in OWNERSHIP_RULES:
        if re.search(pat, k):
            return v
    return "other"
