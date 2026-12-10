"""Parsing of operational form values: placeholders, credit period, FOC.

Raw text is always kept; these functions only derive *additional* structured values.
Nothing here guesses: unrecognised text stays 'unclassified' for review.
"""
from __future__ import annotations

import re

from ..domain.text import clean, norm

PLACEHOLDERS = {
    "PENDING": "pending", "TBD": "pending", "TO BE DECIDED": "pending", "AWAITED": "pending", "YET TO RECEIVE": "pending",
    "NOT ASSIGNED": "not_assigned", "UNASSIGNED": "not_assigned", "NOT YET ASSIGNED": "not_assigned",
    "NOT APPLICABLE": "not_applicable", "N/A": "not_applicable", "NA": "not_applicable", "N A": "not_applicable",
}
PLACEHOLDER_LABEL = {"pending": "Pending", "not_assigned": "Not Assigned", "not_applicable": "Not Applicable"}


def placeholder_state(v) -> str | None:
    """Return pending / not_assigned / not_applicable if the value is a recognised placeholder."""
    n = norm(v).replace(".", "")
    return PLACEHOLDERS.get(n) or PLACEHOLDERS.get(n.replace("/", " ").strip())


def value_state(v) -> tuple[str | None, str]:
    """(value or None, state) where state is value | pending | not_assigned | not_applicable | missing."""
    c = clean(v)
    if not c:
        return None, "missing"
    ph = placeholder_state(c)
    if ph:
        return None, ph
    return c, "value"


_DAYS = re.compile(r"(\d{1,3})\s*(?:DAYS?|DYS?|D\b)")
_NET = re.compile(r"\bNET\s*(\d{1,3})\b")
_ONLY_NUM = re.compile(r"^\s*(\d{1,3})\s*$")
_MONTHS = re.compile(r"(\d{1,2})\s*MONTHS?")


def parse_credit(raw) -> tuple[int | None, str]:
    """Credit period -> (days, state). States: days | advance | immediate | placeholder states | multiple | unclassified | missing.
    Months are converted at 30 days only when written as months (recorded in state 'months_converted')."""
    c = clean(raw)
    if not c:
        return None, "missing"
    ph = placeholder_state(c)
    if ph:
        return None, ph
    n = norm(c)
    if re.search(r"\b(ADVANCE|PREPAID|100% ADV)\b", n):
        return None, "advance"
    if re.search(r"\b(IMMEDIATE|ON DELIVERY|COD|AGAINST DELIVERY)\b", n):
        return 0, "immediate"
    found = [int(x) for x in _DAYS.findall(n)] + [int(x) for x in _NET.findall(n)]
    m = _ONLY_NUM.match(n)
    if m:
        found.append(int(m.group(1)))
    found = sorted(set(found))
    if len(found) == 1:
        return found[0], "days"
    if len(found) > 1:
        return None, "multiple"
    mm = _MONTHS.findall(n)
    if len(set(mm)) == 1:
        return int(mm[0]) * 30, "months_converted"
    return None, "unclassified"


FOC_RULES = [
    (r"^(FOC|F O C|FREE|FREE OF COST|FREE OF CHARGE|YES|Y|TRUE)$", "foc"),
    (r"^(NO|N|NOT FOC|NON FOC|PAID|CHARGEABLE|FALSE)$", "paid"),
    (r"\bPARTIAL", "partial"),
    (r"\bFOC\b|\bFREE OF (COST|CHARGE)\b", "foc_mentioned"),
]
FOC_LABEL = {"foc": "FOC", "paid": "Not FOC (paid)", "partial": "Partial FOC", "foc_mentioned": "Mentions FOC (review)",
             "pending": "Pending", "not_assigned": "Not Assigned", "not_applicable": "Not Applicable",
             "missing": "Missing", "unclassified": "Unclassified (review)"}


def parse_foc(raw) -> str:
    c = clean(raw)
    if not c:
        return "missing"
    ph = placeholder_state(c)
    if ph:
        return ph
    n = norm(c).replace(".", " ").strip()
    n = re.sub(r"\s+", " ", n)
    for pat, cls in FOC_RULES:
        if re.search(pat, n):
            return cls
    return "unclassified"


def credit_band(days, state) -> str:
    if state in ("pending", "not_assigned", "not_applicable", "missing", "unclassified", "multiple"):
        return {"multiple": "Multiple values (review)", "unclassified": "Unclassified (review)"}.get(state, PLACEHOLDER_LABEL.get(state, "Missing"))
    if state == "advance":
        return "Advance"
    if days is None:
        return "Missing"
    if days == 0:
        return "Immediate / 0 days"
    for hi, lab in ((30, "1-30 days"), (45, "31-45 days"), (60, "46-60 days"), (90, "61-90 days")):
        if days <= hi:
            return lab
    return ">90 days"
