"""Text normalisation, value parsing and string similarity (pure Python, no network).

Raw values are never modified in place: these helpers return *derived* values
that are stored next to the raw text.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata

NULL_TOKENS = {"", "-", "--", "---", "NA", "N/A", "N.A.", "N. A.", "NIL", "NULL", "NONE", "#N/A", "NAN", "?", "."}
# Tokens that are *not* simply missing: their meaning depends on the field.
CONTEXT_TOKENS = {"NOT PURCHASED", "LOCAL", "CANCELLED", "SCRAP", "SOLD", "TBD", "TBA"}

_WS = re.compile(r"\s+")
_PUNCT_SPACE = re.compile(r"\s*([/,&\-])\s*")


def clean(s) -> str:
    """Unicode NFKC, NBSP/zero-width removal, whitespace collapse. Case preserved."""
    if s is None:
        return ""
    s = str(s)
    s = s.replace(" ", " ").replace("​", "").replace("﻿", "").replace(" ", " ").replace(" ", " ")
    s = unicodedata.normalize("NFKC", s)
    return _WS.sub(" ", s).strip()


def norm(s) -> str:
    """Matching key: clean + casefold to upper + tidy punctuation spacing."""
    s = clean(s).upper()
    s = _PUNCT_SPACE.sub(r"\1", s)
    return s


def fold_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def compact(s) -> str:
    """Alphanumeric-only key (used for model/serial *comparison*, never for identity merges)."""
    return re.sub(r"[^0-9A-Z]", "", fold_accents(norm(s)))


def is_null(s) -> bool:
    return norm(s) in NULL_TOKENS


# ---------------------------------------------------------------- numbers
_NUM_CLEAN = re.compile(r"(?i)(rs\.?|inr|₹|\$|usd|eur|€)")
_SCI = re.compile(r"^[+-]?\d+(\.\d+)?[eE][+-]?\d+$")
_UNIT_MULT = {"LAKH": 1e5, "LAKHS": 1e5, "LAC": 1e5, "LACS": 1e5, "L": 1e5, "CR": 1e7, "CRORE": 1e7, "CRORES": 1e7,
              "K": 1e3, "THOUSAND": 1e3, "MN": 1e6, "MILLION": 1e6}


def parse_number(s, allow_unit_words: bool = True) -> tuple[float | None, str | None]:
    """Parse Indian/intl formatted numbers. Returns (value, problem).

    Handles 1,00,000.50 ; (1,234) negatives ; ₹/Rs prefixes ; '1.5 Cr' ; '2 lakh'.
    """
    if s is None:
        return None, None
    if isinstance(s, bool):
        return None, "boolean"
    if isinstance(s, (int, float)):
        return float(s), None
    t = clean(s)
    if not t or is_null(t):
        return None, None
    neg = False
    if t.startswith("(") and t.endswith(")"):
        neg, t = True, t[1:-1]
    t = _NUM_CLEAN.sub("", t).strip()
    mult = 1.0
    if allow_unit_words:
        m = re.match(r"^([+-]?[\d,]*\.?\d+)\s*([A-Za-z]+)\.?$", t)
        if m and m.group(2).upper() in _UNIT_MULT:
            t, mult = m.group(1), _UNIT_MULT[m.group(2).upper()]
    t = t.replace(",", "").replace(" ", "")
    if t.endswith("-"):
        neg, t = True, t[:-1]
    try:
        v = float(t) * mult
    except ValueError:
        return None, "not_numeric"
    return (-v if neg else v), None


def is_scientific(s) -> bool:
    return isinstance(s, str) and bool(_SCI.match(s.strip()))


def ident(value) -> tuple[str, list[str]]:
    """Identifier text that keeps leading zeros; flags precision-loss risks."""
    flags: list[str] = []
    if value is None:
        return "", flags
    if isinstance(value, float):
        if value.is_integer():
            if abs(value) >= 1e15:
                flags.append("numeric_id_precision_risk")
            return str(int(value)), flags
        return repr(value), flags + ["numeric_id_with_decimals"]
    if isinstance(value, int):
        return str(value), flags
    t = clean(value)
    if is_scientific(t):
        flags.append("scientific_notation_id")
    return t, flags


# ---------------------------------------------------------------- dates
_MONTHS = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}


def excel_serial_to_date(n: float) -> dt.date | None:
    if 20000 <= n <= 80000:  # 1954..2119: plausible business dates only
        return (dt.datetime(1899, 12, 30) + dt.timedelta(days=float(n))).date()
    return None


def parse_date(v, order: str = "DMY") -> tuple[str | None, str | None]:
    """Return (ISO date, problem). Ambiguous d/m numerals follow `order` and are flagged."""
    if v is None:
        return None, None
    if isinstance(v, dt.datetime):
        return v.date().isoformat(), None
    if isinstance(v, dt.date):
        return v.isoformat(), None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        d = excel_serial_to_date(float(v))
        return (d.isoformat(), "from_serial") if d else (None, "number_not_date")
    t = clean(v).upper()
    if not t or is_null(t):
        return None, None
    t = re.sub(r"(\d)(ST|ND|RD|TH)\b", r"\1", t)
    t = t.replace("'", " ").replace("’", " ")
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T].*)?$", t)
    if m:
        return _mk(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.match(r"^(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{2,4})(?: .*)?$", t)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), _year(m.group(3))
        if order == "MDY":
            a, b = b, a
        d, mo = a, b
        problem = None
        if mo > 12 and d <= 12:
            d, mo, problem = mo, d, "day_month_swapped"
        elif d <= 12 and mo <= 12 and d != mo:
            problem = "ambiguous_day_month"
        iso, p2 = _mk(y, mo, d)
        return iso, p2 or problem
    m = re.match(r"^(\d{1,2})[-/ ]?([A-Z]{3})[A-Z]*[-/ ,]*(\d{2,4})$", t)
    if m and m.group(2) in _MONTHS:
        return _mk(_year(m.group(3)), _MONTHS[m.group(2)], int(m.group(1)))
    m = re.match(r"^([A-Z]{3})[A-Z]*[-/ ]+(\d{1,2})[, ]+(\d{4})$", t)
    if m and m.group(1) in _MONTHS:
        return _mk(int(m.group(3)), _MONTHS[m.group(1)], int(m.group(2)))
    m = re.match(r"^(\d{5})(\.\d+)?$", t)
    if m:
        d = excel_serial_to_date(float(t))
        if d:
            return d.isoformat(), "from_serial_text"
    return None, "unparsed_date"


def _year(s: str) -> int:
    y = int(s)
    return y + 2000 if y < 100 else y


def _mk(y, m, d):
    try:
        return dt.date(y, m, d).isoformat(), None
    except ValueError:
        return None, "invalid_date"


def date_from_text(text: str) -> str | None:
    """Find a date inside a free text such as a filename 'your delivery-order workbook'."""
    t = clean(text).upper().replace("_", " ")
    t = re.sub(r"(\d)(ST|ND|RD|TH)\b", r"\1", t)
    for pat in (r"(\d{1,2})[ -]?([A-Z]{3})[A-Z]*[ '’\-]*(\d{2,4})", r"(\d{4})[-.](\d{2})[-.](\d{2})", r"(\d{1,2})[-.](\d{1,2})[-.](\d{2,4})"):
        m = re.search(pat, t)
        if m:
            iso, _ = parse_date(" ".join(m.groups()) if m.group(2).isalpha() else "-".join(m.groups()))
            if iso:
                return iso
    return None


# ---------------------------------------------------------------- similarity
def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def jaro_winkler(a: str, b: str, p: float = 0.1) -> float:
    if a == b:
        return 1.0
    la, lb = len(a), len(b)
    if not la or not lb:
        return 0.0
    rng = max(la, lb) // 2 - 1
    am, bm = [False] * la, [False] * lb
    m = 0
    for i, ca in enumerate(a):
        lo, hi = max(0, i - rng), min(i + rng + 1, lb)
        for j in range(lo, hi):
            if not bm[j] and b[j] == ca:
                am[i] = bm[j] = True
                m += 1
                break
    if not m:
        return 0.0
    t, k = 0, 0
    for i in range(la):
        if am[i]:
            while not bm[k]:
                k += 1
            if a[i] != b[k]:
                t += 1
            k += 1
    jaro = (m / la + m / lb + (m - t / 2) / m) / 3
    pre = 0
    for ca, cb in zip(a[:4], b[:4]):
        if ca != cb:
            break
        pre += 1
    return jaro + pre * p * (1 - jaro)


def token_set_ratio(a: str, b: str) -> float:
    ta, tb = set(norm(a).split()), set(norm(b).split())
    if not ta or not tb:
        return 0.0
    return 2 * len(ta & tb) / (len(ta) + len(tb))


def trigrams(s: str) -> set[str]:
    s = f"  {compact(s)} "
    return {s[i:i + 3] for i in range(len(s) - 2)}


# ---------------------------------------------------------------- spreadsheet safety
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "＝", "＋", "－", "＠")


def safe_cell(v):
    """Neutralise spreadsheet formula injection in exported text cells."""
    if isinstance(v, str) and v.startswith(_FORMULA_START):
        return "'" + v
    return v
