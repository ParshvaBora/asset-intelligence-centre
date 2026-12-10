"""Canonical data dictionary and schema-mapping suggestions.

Suggestions combine header synonyms with value profiling (dates parse as dates,
quantities as numbers...). Suggestions are never silently final: the user
confirms in the Import centre and confirmed mappings are stored per
(role, header signature) so the next export with the same layout reuses them
and a changed layout is reported as schema drift.
"""
from __future__ import annotations

import hashlib
import json
import re

from ..domain.text import norm, parse_date, parse_number

# field: (type, description, synonyms)
DICTIONARY: dict[str, dict[str, tuple[str, str, list[str]]]] = {
    "asset": {
        "asset_id": ("id", "Unique internal asset/equipment code", ["ASSET ID", "ASSET CODE", "ASSET NO", "EQUIPMENT CODE", "EQUIPMENT NO", "EQPT CODE", "EQUIP CODE", "MACHINE CODE", "MACHINE NO", "FLEET NO", "FLEET CODE", "ASSET TAG", "TAG NO", "M/C NO", "M/C CODE", "ASSET"]),
        "serial_no": ("id", "Manufacturer serial number (scope by make)", ["SERIAL NO", "SERIAL NUMBER", "SR NO.", "SL NO MACHINE", "MACHINE SERIAL", "PIN", "PRODUCT ID", "S/N", "SERIAL"]),
        "chassis_no": ("id", "Vehicle chassis number", ["CHASSIS NO", "CHASSIS NUMBER", "CHASIS NO", "VIN", "CHASSIS"]),
        "engine_no": ("id", "Engine number (engine may be replaced)", ["ENGINE NO", "ENGINE NUMBER", "ENG NO", "ENGINE SR NO"]),
        "registration_no": ("id", "Vehicle registration number", ["REGISTRATION NO", "REG NO", "VEHICLE NO", "RTO NO", "REGN NO", "VEHICLE NUMBER", "REGISTRATION"]),
        "description": ("text", "Free-text equipment description", ["DESCRIPTION", "ASSET DESCRIPTION", "EQUIPMENT DESCRIPTION", "ASSET NAME", "EQUIPMENT NAME", "PARTICULARS", "ITEM DESCRIPTION", "MACHINE NAME", "EQUIPMENT", "NAME OF EQUIPMENT", "NAME OF MACHINE"]),
        "asset_type": ("text", "Equipment type label", ["ASSET TYPE", "EQUIPMENT TYPE", "TYPE", "CATEGORY", "EQUIPMENT CATEGORY", "MACHINE TYPE", "ASSET CATEGORY", "TYPE OF EQUIPMENT", "ASSET CLASS", "SUB TYPE"]),
        "make": ("text", "Make / brand as recorded", ["MAKE", "BRAND", "MANUFACTURER", "OEM", "MFG", "COMPANY"]),
        "model": ("text", "Model / variant", ["MODEL", "MODEL NO", "MODEL NUMBER", "VARIANT"]),
        "capacity": ("text", "Capacity / size specification", ["CAPACITY", "SIZE", "SPECIFICATION", "SPEC", "RATING", "KVA", "CAPACITY/SIZE"]),
        "department": ("text", "Owning department", ["DEPARTMENT", "DEPT", "DIVISION", "OWNING DEPARTMENT", "BUSINESS UNIT", "VERTICAL"]),
        "using_department": ("text", "Using department (if distinct)", ["USING DEPARTMENT", "USER DEPARTMENT", "USED BY"]),
        "sbu": ("text", "SBU / TB group", ["SBU", "TB GROUP", "BRANCH", "SBU/TB GROUP"]),
        "site": ("text", "Current site/project allocation", ["SITE", "SITE NAME", "PROJECT SITE", "LOCATION", "CURRENT SITE", "CURRENT LOCATION", "ALLOCATED SITE", "SITE/PROJECT", "PLANT LOCATION", "DEPLOYED AT", "PRESENT LOCATION", "WORK SITE"]),
        "project": ("text", "Project / contract", ["PROJECT", "PROJECT NAME", "CONTRACT", "JOB", "PROJECT CODE", "CUSTOMER"]),
        "site_status": ("text", "Site active/inactive status", ["SITE STATUS", "PROJECT STATUS", "SITE ACTIVE", "ACTIVE/INACTIVE", "ACTIVE / NON ACTIVE", "SITE STATE"]),
        "allocation_date": ("date", "Date allocated to current site", ["ALLOCATION DATE", "DEPLOYMENT DATE", "MOBILISATION DATE", "MOBILIZATION DATE", "DATE OF DEPLOYMENT", "TRANSFER DATE", "ARRIVAL DATE", "SINCE"]),
        "status": ("text", "Operational / working status", ["STATUS", "ASSET STATUS", "WORKING STATUS", "CONDITION", "MACHINE STATUS", "OPERATIONAL STATUS", "WORK STATUS", "PRESENT STATUS", "CURRENT STATUS", "REMARKS STATUS"]),
        "ownership": ("text", "Owned / hired / leased", ["OWNERSHIP", "OWN/HIRE", "OWNED/HIRED", "HIRE/OWN", "OWNERSHIP TYPE"]),
        "vendor": ("text", "Supplier / rental owner", ["VENDOR", "SUPPLIER", "HIRED FROM", "OWNER NAME", "PARTY", "DEALER"]),
        "acquisition_date": ("date", "Acquisition / purchase date", ["PURCHASE DATE", "ACQUISITION DATE", "DATE OF PURCHASE", "CAPITALISATION DATE", "PUT TO USE DATE", "YEAR OF PURCHASE", "MFG YEAR"]),
        "acquisition_value": ("amount", "Acquisition / capitalised cost", ["PURCHASE VALUE", "ACQUISITION COST", "COST", "PURCHASE COST", "GROSS BLOCK", "CAPITALISED VALUE", "BOOK VALUE", "VALUE"]),
        "qty": ("qty", "Quantity on the register row (if group rows)", ["QTY", "QUANTITY", "NOS", "NO OF UNITS", "NUMBERS"]),
        "snapshot_date": ("date", "Report / snapshot date of the row", ["AS ON", "AS ON DATE", "REPORT DATE", "SNAPSHOT DATE", "DATE AS ON", "UPDATED ON", "LAST UPDATED"]),
        "remarks": ("text", "Remarks", ["REMARKS", "REMARK", "NOTES", "COMMENTS"]),
        "po_no": ("id", "Purchase order number (if recorded on the register)", ["PO NO", "PO NUMBER", "P.O. NO", "PURCHASE ORDER NO", "PO REF"]),
        "grn_no": ("id", "Goods receipt note number", ["GRN NO", "GRN NUMBER", "GRN", "MRN NO"]),
        "credit_period": ("text", "Credit period / payment terms", ["CREDIT PERIOD", "CREDIT DAYS", "PAYMENT TERMS"]),
        "foc": ("text", "Free of cost indicator", ["FOC", "FREE OF COST", "F.O.C"]),
    },
    "po": {
        "po_no": ("id", "Purchase order number", ["PO NO", "PO NUMBER", "P.O. NO", "PO", "ORDER NO", "PURCHASE ORDER", "PURCHASE ORDER NO", "PO REF", "P O NO", "PO#"]),
        "po_line_no": ("id", "PO line / item serial", ["LINE NO", "PO LINE", "ITEM NO", "LINE", "SR NO", "S NO", "SL NO", "ITEM SR"]),
        "revision": ("id", "Amendment / revision", ["REVISION", "AMENDMENT", "AMD NO", "REV", "REV NO", "AMENDMENT NO"]),
        "po_date": ("date", "PO release/approval date", ["PO DATE", "ORDER DATE", "RELEASE DATE", "RELEASED DATE", "APPROVAL DATE", "DATE"]),
        "po_status": ("text", "PO status", ["STATUS", "PO STATUS", "ORDER STATUS"]),
        "vendor": ("text", "Vendor / supplier", ["VENDOR", "SUPPLIER", "VENDOR NAME", "PARTY", "PARTY NAME", "SUPPLIER NAME"]),
        "item_code": ("id", "Item code", ["ITEM CODE", "MATERIAL CODE", "PART NO", "ITEM NO.", "MATERIAL NO", "CODE"]),
        "description": ("text", "Item description", ["DESCRIPTION", "ITEM DESCRIPTION", "ITEM NAME", "MATERIAL DESCRIPTION", "PARTICULARS", "EQUIPMENT", "ITEM"]),
        "asset_type": ("text", "Equipment type", ["ASSET TYPE", "EQUIPMENT TYPE", "TYPE", "CATEGORY"]),
        "make": ("text", "Make", ["MAKE", "BRAND", "MANUFACTURER", "OEM"]),
        "model": ("text", "Model", ["MODEL", "MODEL NO"]),
        "capacity": ("text", "Capacity", ["CAPACITY", "SIZE", "SPECIFICATION"]),
        "qty": ("qty", "Ordered quantity", ["QTY", "QUANTITY", "ORDER QTY", "ORDERED QTY", "PO QTY", "ORD QTY"]),
        "cancelled_qty": ("qty", "Cancelled quantity", ["CANCELLED QTY", "CANCEL QTY", "SHORT CLOSED QTY", "SHORT CLOSE QTY"]),
        "uom": ("text", "Unit of measure", ["UOM", "UNIT", "UNITS", "U/M"]),
        "rate": ("amount", "Unit rate", ["RATE", "UNIT PRICE", "PRICE", "UNIT RATE", "BASIC RATE"]),
        "amount": ("amount", "Line amount", ["AMOUNT", "VALUE", "LINE VALUE", "TOTAL VALUE", "BASIC AMOUNT", "PO VALUE", "NET AMOUNT"]),
        "currency": ("text", "Currency", ["CURRENCY", "CURR", "CCY"]),
        "due_date": ("date", "Agreed delivery / due date", ["DUE DATE", "DELIVERY DATE", "SCHEDULE DATE", "EXPECTED DATE", "PROMISED DATE", "REQUIRED BY", "DELIVERY SCHEDULE"]),
        "site": ("text", "Delivery site / project", ["SITE", "DELIVERY SITE", "PROJECT", "LOCATION", "SHIP TO", "DELIVERY LOCATION", "PROJECT SITE"]),
        "department": ("text", "Department", ["DEPARTMENT", "DEPT", "DIVISION"]),
        "pi_no": ("id", "Proforma invoice number", ["PI NO", "PI NUMBER", "PROFORMA INVOICE", "PROFORMA INVOICE NO", "PI REF", "PI"]),
        "pi_date": ("date", "Proforma invoice received date", ["PI DATE", "PI RECEIVED DATE", "PROFORMA DATE", "PI RECEIVED"]),
        "grn_no": ("id", "Goods receipt note number", ["GRN NO", "GRN NUMBER", "GRN", "MRN NO", "GOODS RECEIPT NO"]),
        "credit_period": ("text", "Credit period / payment terms", ["CREDIT PERIOD", "CREDIT DAYS", "PAYMENT TERMS", "CREDIT", "PAYMENT TERM"]),
        "foc": ("text", "Free of cost indicator", ["FOC", "FREE OF COST", "F.O.C", "FOC/PAID", "FOC Y/N"]),
        "remarks": ("text", "Remarks", ["REMARKS", "REMARK", "NOTES", "COMMENTS"]),
    },
    "do": {
        "do_no": ("id", "Delivery/dispatch order number", ["DO NO", "DO NUMBER", "D.O. NO", "DELIVERY ORDER", "DELIVERY ORDER NO", "DISPATCH NO", "DC NO", "CHALLAN NO", "DO", "DO#", "DISPATCH ORDER NO"]),
        "do_line_no": ("id", "DO line", ["DO LINE", "LINE NO", "ITEM NO", "LINE", "SR NO", "SL NO"]),
        "do_date": ("date", "DO creation/issue date", ["DO DATE", "ISSUE DATE", "DELIVERY ORDER DATE", "DATE", "CHALLAN DATE", "DC DATE"]),
        "do_type": ("text", "DO type (purchase/transfer/return)", ["DO TYPE", "TYPE", "TRANSACTION TYPE", "MOVEMENT TYPE", "DOC TYPE"]),
        "do_status": ("text", "DO status", ["STATUS", "DO STATUS", "DISPATCH STATUS"]),
        "po_no": ("id", "Referenced PO number", ["PO NO", "PO NUMBER", "PO REF", "AGAINST PO", "REF PO", "PO", "ORDER NO", "PURCHASE ORDER"]),
        "po_line_no": ("id", "Referenced PO line", ["PO LINE", "PO LINE NO", "PO ITEM", "PO SR NO"]),
        "item_code": ("id", "Item code", ["ITEM CODE", "MATERIAL CODE", "PART NO", "CODE"]),
        "description": ("text", "Item description", ["DESCRIPTION", "ITEM DESCRIPTION", "ITEM NAME", "PARTICULARS", "EQUIPMENT", "ITEM"]),
        "make": ("text", "Make", ["MAKE", "BRAND"]),
        "model": ("text", "Model", ["MODEL"]),
        "qty_issued": ("qty", "DO issued quantity", ["DO QTY", "ISSUED QTY", "ISSUE QTY", "QTY", "QUANTITY", "DELIVERY QTY"]),
        "qty_dispatched": ("qty", "Confirmed dispatched quantity", ["DISPATCHED QTY", "DISPATCH QTY", "SHIPPED QTY", "DESPATCHED QTY"]),
        "qty_received": ("qty", "Verified received quantity", ["RECEIVED QTY", "RECEIPT QTY", "GRN QTY", "ACCEPTED QTY", "RECD QTY"]),
        "uom": ("text", "Unit of measure", ["UOM", "UNIT", "UNITS"]),
        "dispatch_date": ("date", "Actual dispatch date", ["DISPATCH DATE", "DESPATCH DATE", "SHIPPED DATE", "GATE OUT DATE"]),
        "receipt_date": ("date", "Verified receipt date", ["RECEIPT DATE", "GRN DATE", "RECEIVED DATE", "ARRIVAL DATE", "MRN DATE"]),
        "from_site": ("text", "Origin", ["FROM", "FROM SITE", "ORIGIN", "SOURCE", "DISPATCH FROM", "FROM LOCATION"]),
        "to_site": ("text", "Destination site", ["TO", "TO SITE", "DESTINATION", "DELIVERY SITE", "SITE", "DISPATCH TO", "TO LOCATION", "PROJECT"]),
        "vendor": ("text", "Vendor / transporter", ["VENDOR", "SUPPLIER", "PARTY", "TRANSPORTER"]),
        "asset_id": ("id", "Asset code if serialised", ["ASSET ID", "ASSET CODE", "EQUIPMENT CODE", "MACHINE NO"]),
        "serial_no": ("id", "Serial", ["SERIAL NO", "SERIAL NUMBER", "CHASSIS NO"]),
        "grn_no": ("id", "Goods receipt note number", ["GRN NO", "GRN NUMBER", "GRN", "MRN NO"]),
        "credit_period": ("text", "Credit period / payment terms", ["CREDIT PERIOD", "CREDIT DAYS", "PAYMENT TERMS"]),
        "foc": ("text", "Free of cost indicator", ["FOC", "FREE OF COST", "F.O.C"]),
        "remarks": ("text", "Remarks", ["REMARKS", "REMARK", "NOTES", "COMMENTS"]),
    },
    "site_master": {
        "site": ("text", "Site / project name", ["SITE", "SITE NAME", "PROJECT", "PROJECT NAME", "LOCATION"]),
        "site_status": ("text", "Active/inactive/closed", ["STATUS", "SITE STATUS", "PROJECT STATUS", "ACTIVE/INACTIVE"]),
        "status_date": ("date", "Status effective date", ["STATUS DATE", "CLOSED DATE", "CLOSURE DATE", "COMPLETION DATE", "AS ON"]),
        "project": ("text", "Project / customer", ["CUSTOMER", "CLIENT", "PROJECT CODE"]),
    },
}

ROLE_LABELS = {"asset": "Asset management / site allocation", "po": "PO released", "do": "DO issued / dispatched",
               "site_master": "Site / project master (optional)"}


def all_synonym_tokens() -> set[str]:
    toks: set[str] = set()
    for role in DICTIONARY.values():
        for _, _, syns in role.values():
            for s in syns:
                toks.add(norm(s))
                toks.update(t for t in re.split(r"[ ./_\-()#:]+", norm(s)) if len(t) > 2)
    toks -= {"NO", "DATE", "THE", "OF"}
    return toks


def signature(labels: list[str]) -> str:
    return hashlib.sha256(json.dumps([norm(l) for l in labels]).encode()).hexdigest()[:16]


def _header_score(label: str, syns: list[str]) -> float:
    h = norm(label.split(" | ")[-1].split("__")[0])
    full = norm(label)
    h_c = re.sub(r"[^A-Z0-9]", "", h)
    best = 0.0
    for s in syns:
        sn = norm(s)
        sc = re.sub(r"[^A-Z0-9]", "", sn)
        if h == sn or full == sn or h_c == sc:
            return 1.0
        if len(sn) > 2 and re.search(rf"(?<![A-Z]){re.escape(sn)}(?![A-Z])", h):
            best = max(best, 0.75 + 0.2 * len(sn) / max(len(h), 1))
    return min(best, 0.95)


def _value_fit(ftype: str, values: list) -> float:
    vals = [v for v in values if v is not None and str(v).strip() != ""]
    if not vals:
        return 0.5
    if ftype == "date":
        ok = sum(1 for v in vals if parse_date(v)[0])
        return ok / len(vals)
    if ftype in ("qty", "amount"):
        ok = sum(1 for v in vals if parse_number(v)[0] is not None)
        return ok / len(vals)
    if ftype == "text":
        ok = sum(1 for v in vals if isinstance(v, str) and not re.fullmatch(r"[\d.,\-/ ]+", v.strip()))
        return 0.4 + 0.6 * ok / len(vals)
    return 0.8


def suggest_mapping(role: str, labels: list[str], sample_rows: list[dict]) -> dict[str, dict]:
    """Return {label: {target, score, method}} with each target used at most once."""
    fields = DICTIONARY[role]
    cand = []
    for lab in labels:
        values = [r.get(lab) for r in sample_rows]
        for fld, (ftype, _, syns) in fields.items():
            hs = _header_score(lab, syns)
            if hs <= 0:
                continue
            vf = _value_fit(ftype, values)
            score = round(0.7 * hs + 0.3 * vf, 3)
            if ftype in ("date", "qty", "amount") and vf < 0.3 and any(values):
                score -= 0.3  # header says date/qty but values disagree
            if ftype != "date" and re.search(r"\b(DATE|DT)\b", norm(lab)) and not re.search(r"\b(DATE|DT)\b", " ".join(norm(x) for x in syns)):
                score -= 0.35  # 'Status Date' is a date, not a status
            cand.append((score, lab, fld, f"header:{hs:.2f} values:{vf:.2f}"))
    cand.sort(key=lambda x: -x[0])
    used_l, used_f, out = set(), set(), {}
    for score, lab, fld, method in cand:
        if lab in used_l or fld in used_f or score < 0.6:
            continue
        out[lab] = {"target": fld, "score": score, "method": method}
        used_l.add(lab)
        used_f.add(fld)
    for lab in labels:
        out.setdefault(lab, {"target": None, "score": 0, "method": "unmapped (kept as raw)"})
    return out


def role_fit(labels: list[str]) -> dict[str, float]:
    res = {}
    for role, fields in DICTIONARY.items():
        hits = 0.0
        for lab in labels:
            best = max((_header_score(lab, syns) for _, _, syns in fields.values()), default=0)
            hits += best >= 0.75
        key_bonus = {"asset": ["asset_id", "site"], "po": ["po_no"], "do": ["do_no"], "site_master": ["site_status"]}[role]
        for k in key_bonus:
            if any(_header_score(l, fields[k][2]) >= 0.9 for l in labels):
                hits += 2
        res[role] = round(hits, 2)
    return res
