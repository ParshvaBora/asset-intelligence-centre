"""Local knowledge base for the Add/Edit forms: suggestions and standardisation.

Everything is computed locally from (a) the public reference seed shipped with the
app, (b) Appendix A internal vocabulary already in the private DB and (c) values
observed in the user's own imports and manual entries. Nothing leaves the machine.

Rules
  * suggestions are suggestions - the user's typed text is always kept as raw
  * models are only standardised on exact alphanumeric equality *within the make*
    (W100H != W100HR, HD99 != HD99i); no fuzzy model matching
  * fuzzy matches (Jaro-Winkler) are offered as "did you mean" only
"""
from __future__ import annotations

import csv
from collections import Counter, defaultdict

from .. import db, paths
from ..domain import vocab as V
from ..domain.text import clean, compact, jaro_winkler, norm

_CACHE: dict = {}


def kb(con) -> "Knowledge":
    ver = (db.get_state(con, "build_version", "0"), db.get_state(con, "decision_version", "0"), db.get_state(con, "ops_version", "0"))
    k = _CACHE.get(ver)
    if k is None:
        _CACHE.clear()
        k = _CACHE[ver] = Knowledge(con)
    return k


def invalidate():
    _CACHE.clear()


class Knowledge:
    def __init__(self, con):
        self.con = con
        self.voc = V.Vocabulary(con)
        seed = paths.REFERENCE_DIR / "seed"
        # (value, source, note) candidates per field
        self.cands: dict[str, dict[str, dict]] = defaultdict(dict)
        self.model_make: dict[str, Counter] = defaultdict(Counter)     # compact model -> makes
        self.model_type: dict[str, Counter] = defaultdict(Counter)     # compact model -> types
        self.make_models: dict[str, dict[str, str]] = defaultdict(dict)  # norm make -> compact model -> display
        self.make_types: dict[str, Counter] = defaultdict(Counter)
        self.vendor_alias: dict[str, str] = {}
        self.ref_models: dict[tuple[str, str], str] = {}               # (norm make, compact model) -> reference spelling

        def add(fld, val, source, note="", weight=1):
            v = clean(val)
            if not v:
                return
            key = norm(v)
            e = self.cands[fld].get(key)
            if e is None:
                self.cands[fld][key] = {"value": v, "source": source, "note": note, "weight": weight}
            else:
                e["weight"] += weight

        # public brand dictionary
        for alias, (canon, status, group) in self.voc.brand_alias.items():
            add("make", canon, "reference", group, 3)
        for r in self._csv(seed / "brand_dictionary.csv"):
            if r["alias_status"] in ("exact", "verified_alias") and norm(r["alias"]) != norm(r["canonical_brand"]):
                self.cands["make_alias"][norm(r["alias"])] = {"value": r["canonical_brand"], "source": "reference", "note": f"alias of {r['canonical_brand']}", "weight": 1}
        for r in self._csv(seed / "equipment_taxonomy.csv"):
            add("type", r["canonical_type"], "reference", r["family"], 3)
        for r in self._csv(seed / "model_reference.csv"):
            mk, mo, ty = r["brand"], r["model"], r["equipment_type"]
            add("model", mo, "reference", f"{mk} - {ty}", 3)
            cm = compact(mo)
            self.model_make[cm][mk] += 5
            if ty:
                self.model_type[cm][ty] += 5
                self.make_types[norm(mk)][ty] += 1
            self.make_models[norm(mk)][cm] = mo
            self.ref_models[(norm(mk), cm)] = mo
        for r in self._csv(seed / "company_relationships.csv"):
            if r["status"].startswith("verified"):
                self.vendor_alias[norm(r["alias_or_entity"])] = r["target_entity"]
            add("vendor", r["target_entity"], "reference", r["relationship"], 2)
        for r in self._csv(seed / "vendor_discovery.csv"):
            add("vendor", r["name"], "reference", r["role"], 2)
            if r.get("short_name"):
                self.vendor_alias[norm(r["short_name"])] = r["name"]
        # internal Appendix A vocabulary (private, local)
        for r in con.execute("SELECT DISTINCT canonical_candidate, family FROM internal_type_term WHERE canonical_candidate IS NOT NULL"):
            add("type", r[0], "internal", r[1] or "", 2)
        for r in con.execute("SELECT DISTINCT canonical_candidate FROM internal_make_term WHERE entity_role='brand_or_make_candidate' AND canonical_candidate IS NOT NULL"):
            add("make", r[0], "internal", "", 1)
        # observed in this company's data
        for r in con.execute("SELECT type_canonical, make_canonical, model, vendor FROM asset_obs"):
            self._observe(add, r["type_canonical"], r["make_canonical"], r["model"], r["vendor"], "imported")
        for r in con.execute("SELECT type_canonical, make_canonical, model, vendor FROM po_line"):
            self._observe(add, r["type_canonical"], r["make_canonical"], r["model"], r["vendor"], "imported")
        for r in con.execute("SELECT type_std, make_std, model_std, vendor_std FROM op_asset WHERE status!='merged'"):
            self._observe(add, r[0], r[1], r[2], r[3], "entered")
        for r in con.execute("SELECT display_name FROM site"):
            add("site", r[0], "imported", "", 2)
        for r in con.execute("SELECT display_name, status FROM op_site"):
            add("site", r[0], "entered", r[1], 2)
        for r in con.execute("SELECT department FROM asset_obs WHERE department IS NOT NULL UNION SELECT department FROM op_asset WHERE department IS NOT NULL"):
            add("department", r[0], "observed", "", 1)

    @staticmethod
    def _csv(p):
        if not p.exists():
            return []
        with open(p, encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def _observe(self, add, ty, mk, mo, ve, src):
        if ty and not str(ty).startswith("Unmapped"):
            add("type", ty, src, "", 1)
        if mk:
            add("make", mk, src, "", 1)
        if mo and norm(mo) not in ("UNKNOWN MODEL",):
            add("model", mo, src, mk or "", 1)
            cm = compact(mo)
            if mk:
                self.model_make[cm][mk] += 1
                self.make_models[norm(mk)].setdefault(cm, clean(mo))
            if ty:
                self.model_type[cm][ty] += 1
        if mk and ty:
            self.make_types[norm(mk)][ty] += 1
        if ve:
            add("vendor", ve, src, "", 1)

    # ------------------------------------------------------------------ suggestions
    def suggest(self, fld: str, q: str, ctx: dict | None = None, limit: int = 12) -> list[dict]:
        ctx = ctx or {}
        qn, qc = norm(q), compact(q)
        pool: dict[str, dict] = dict(self.cands.get(fld, {}))
        boost: dict[str, float] = {}
        if fld == "model" and ctx.get("make"):
            mk = self.standardise("make", ctx["make"])["standard"] or ctx["make"]
            for cm, disp in self.make_models.get(norm(mk), {}).items():
                pool.setdefault(norm(disp), {"value": disp, "source": "reference", "note": mk, "weight": 1})
                boost[norm(disp)] = 3
        if fld == "make" and ctx.get("model"):
            for mk, n in self.model_make.get(compact(ctx["model"]), {}).items():
                boost[norm(mk)] = 4 + n
        if fld == "type":
            if ctx.get("model"):
                for ty, n in self.model_type.get(compact(ctx["model"]), {}).items():
                    boost[norm(ty)] = 4 + n
            if ctx.get("make"):
                mk = self.standardise("make", ctx["make"])["standard"] or ctx["make"]
                for ty, n in self.make_types.get(norm(mk), {}).items():
                    boost[norm(ty)] = boost.get(norm(ty), 0) + 1 + min(n, 3) / 3
        if fld == "make" and qn in self.cands.get("make_alias", {}):
            a = self.cands["make_alias"][qn]
            boost[norm(a["value"])] = 10
        if fld == "vendor" and qn in self.vendor_alias:
            tgt = self.vendor_alias[qn]
            pool.setdefault(norm(tgt), {"value": tgt, "source": "reference", "note": f"{clean(q)} =", "weight": 1})
            boost[norm(tgt)] = 10
        out = []
        for key, e in pool.items():
            vc = compact(e["value"])
            if not qn:
                score = 0.2
            elif key.startswith(qn) or vc.startswith(qc):
                score = 1.0
            elif qn in key or (qc and qc in vc):
                score = 0.8
            elif len(qc) >= 3:
                jw = jaro_winkler(qc, vc[:len(qc) + 2])
                score = jw * 0.7 if jw >= 0.88 else 0
            else:
                score = 0
            if boost.get(key):
                score += 0.5 + boost[key] / 10 if (score > 0 or not qn) else 0
            if score <= 0:
                continue
            out.append({**e, "score": round(score + min(e["weight"], 20) / 200, 3)})
        out.sort(key=lambda x: (-x["score"], x["value"]))
        return [{"value": x["value"], "source": x["source"], "note": x["note"]} for x in out[:limit]]

    # ------------------------------------------------------------------ standardisation
    def standardise(self, fld: str, raw, ctx: dict | None = None) -> dict:
        """-> {raw, standard, method, needs_review, did_you_mean}"""
        ctx = ctx or {}
        r = clean(raw)
        res = {"raw": r, "standard": None, "method": "none", "needs_review": False, "did_you_mean": None}
        if not r:
            return res
        if fld == "make":
            c = self.voc.classify_make(r, ctx)
            if c.canonical and c.match_class in ("verified_exact", "verified_alias", "user_approved"):
                res.update(standard=c.canonical, method=c.match_class)
            elif c.canonical:
                res.update(standard=c.canonical, method=c.match_class, needs_review=True)
            else:
                res.update(standard=r.upper() if len(r) <= 4 else r, method="as_entered", needs_review=c.role not in ("brand",),
                           did_you_mean=c.suggestion)
        elif fld == "type":
            c = self.voc.classify_type(r, ctx)
            if c.canonical:
                res.update(standard=c.canonical, method=c.match_class, needs_review=c.match_class not in ("verified_exact", "user_approved"))
            else:
                best = self._best_fuzzy("type", r)
                res.update(standard=r, method="as_entered", needs_review=True, did_you_mean=best)
        elif fld == "model":
            mk = ctx.get("make")
            mk_std = self.standardise("make", mk)["standard"] if mk else None
            cm = compact(r)
            ref = self.ref_models.get((norm(mk_std), cm)) if mk_std else None
            if ref:
                res.update(standard=ref, method="model_reference_exact")
            else:
                known = self.make_models.get(norm(mk_std or ""), {}).get(cm)
                res.update(standard=known or norm(r), method="observed_exact" if known else "as_entered")
        elif fld == "vendor":
            n = norm(r)
            if n in self.vendor_alias:
                res.update(standard=self.vendor_alias[n], method="reference_alias")
            else:
                for key, e in self.cands.get("vendor", {}).items():
                    if compact(key) == compact(n):
                        res.update(standard=e["value"], method="observed_exact")
                        break
                else:
                    res.update(standard=r, method="as_entered", did_you_mean=self._best_fuzzy("vendor", r))
        elif fld == "site":
            hit = self.site_match(r)
            res.update(standard=hit["existing"] or r, method="existing_site" if hit["existing"] else "new_site",
                       did_you_mean=hit["similar"][0] if hit["similar"] else None)
        else:
            res.update(standard=r, method="as_entered")
        return res

    def _best_fuzzy(self, fld, raw, thr=0.9) -> str | None:
        rc = compact(raw)
        if len(rc) < 4:
            return None
        best, bs = None, 0.0
        for e in self.cands.get(fld, {}).values():
            s = jaro_winkler(rc, compact(e["value"]))
            if s > bs:
                best, bs = e["value"], s
        return best if bs >= thr and compact(best) != rc else None

    def site_match(self, raw) -> dict:
        """Existing site by exact key, else similar spellings (possible duplicates)."""
        rc = compact(raw)
        existing, similar = None, []
        for key, e in self.cands.get("site", {}).items():
            vc = compact(e["value"])
            if vc == rc:
                existing = e["value"]
            elif rc and (jaro_winkler(rc, vc) >= 0.9 or (len(rc) >= 5 and (rc in vc or vc in rc))):
                similar.append(e["value"])
        return {"existing": existing, "similar": sorted(similar)[:5]}

    def infer(self, ctx: dict) -> dict:
        """Given partial input (e.g. model only) propose make/type. Suggestions only."""
        out = {}
        if ctx.get("model"):
            cm = compact(ctx["model"])
            if not ctx.get("make") and self.model_make.get(cm):
                mk, n = self.model_make[cm].most_common(1)[0]
                if len(self.model_make[cm]) == 1:
                    out["make"] = mk
            if not ctx.get("type") and self.model_type.get(cm):
                ty, _ = self.model_type[cm].most_common(1)[0]
                if len(self.model_type[cm]) == 1:
                    out["type"] = ty
        return out
