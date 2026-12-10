"""Generate SYNTHETIC demo workbooks (no production data) with deliberate edge cases.

    python -m tests.make_synthetic [out_dir] [--scale N]

Edge cases embedded (see docs/IMPLEMENTATION_CHECKLIST.md acceptance table):
  title rows + blank leading rows, two-row merged header, repeated header, subtotal rows,
  hidden column, NBSP/whitespace, leading-zero IDs, scientific-notation serial, Indian
  number format, text + serial dates, misspellings (LIUGOUNG), orthographic alias (VOGELE),
  capacity in make (5000 LTR), status in make (NOT PURCHASED), W100H vs W100HR, same model
  different serials, asset in two sites in one snapshot, transfer between snapshots,
  asset missing from later snapshot, formula-like text, PO 10 -> DOs 4 + 3, multiple POs for
  the same model, cancelled line, amended PO, excess dispatch, UOM mismatch, return,
  dispatched without receipt, DO without PO, DO referencing unknown PO, transfer DO.
"""
from __future__ import annotations

import random
import sys
from datetime import date, timedelta
from pathlib import Path

import openpyxl
from openpyxl.styles import Font

FLEET = [  # (type, dept, make, model, capacity)
    ("MILLING MACHINE", "MILLING", "WIRTGEN", "W 100 H", ""), ("MILLING MACHINE", "MILLING", "WIRTGEN", "W 100 HR", ""),
    ("MILLING MACHINE", "MILLING", "WIRTGEN", "W 200", ""), ("SOIL STABILIZER", "MILLING", "WIRTGEN", "WR 240", ""),
    ("PAVER", "PAVER", "VOGELE", "SUPER 1800-3", ""), ("PAVER", "PAVER", "VÖGELE", "SUPER 1800-3", ""),
    ("MULTIPLEX SENSOR", "PAVER", "MOBA", "MS-3", ""), ("CONCRETE PAVER", "PAVER", "GOMACO", "GP-2600", ""),
    ("SOIL COMPACTOR", "ROLLER", "HAMM", "HD99", ""), ("TANDEM ROLLER", "ROLLER", "HAMM", "HD99i", ""),
    ("SOIL COMPACTOR", "ROLLER", "CASE", "1107EX", ""), ("PTR", "ROLLER", "DYNAPAC", "CP 221", ""),
    ("EXCAVATOR", "EXCAVATOR", "TATA HITACHI", "EX 200", ""), ("EXCAVATOR", "EXCAVATOR", "CATERPILLAR", "320D", ""),
    ("WHEEL LOADER", "EX LOADER", "LIUGOUNG", "CLG 856", ""), ("WHEEL LOADER", "EX LOADER", "LIUGONG", "CLG 856", ""),
    ("WHEEL LOADER ", "EX LOADER", "TATA HITACHI", "TL 340H", ""), ("CRUSHER JAW", "CRUSHER", "PUZZOLANA", "PJ 3042", ""),
    ("CRUSHER CONE", "CRUSHER", "METSO", "HP 300", ""), ("SCREEN", "CRUSHER", "TEREX POWERSCREEN", "CHIEFTAIN 2100X", ""),
    ("DG SET", "RENTAL", "CUMMINS", "C 125 D5", "125 KVA"), ("DG SET", "RENTAL", "KIRLOSKAR", "KG1-62.5", "62.5 KVA"),
    ("WATER TANKER", "RENTAL", "5000 LTR", "", ""), ("TRANSIT MIXER", "RENTAL", "SCHWING STETTER", "AM 6", "6 CUM"),
    ("CAMPER", "RENTAL", "TATA ", "YODHA", ""), ("CAMPER TO DIESEL TANKER", "RENTAL", "TATA", "YODHA", ""),
    ("GRADER", "RENTAL", "CATERPILLAR", "120K", ""), ("PORTA CABIN", "RENTAL", "LOCAL", "", ""),
    ("MOTOR CYCLE", "RENTAL", "HERO", "SPLENDOR", ""), ("GREASE PUMP", "EX LOADER", "LOCAL", "", ""),
    ("BREAKER", "EXCAVATOR", "EVERDIGM", "EHB 20", ""), ("READY MIX PLANT", "CONTRACT", "SCHWING STETTER", "CP 30", ""),
    ("N/A", "N/A", "NOT PURCHASED", "", ""), ("LATE MACHINE", "RENTAL", "LOCAL", "", ""),
]
SITES = [("NH-48 Vadodara Package 3", "ACTIVE"), ("Pune Ring Road Pkg 2", "ACTIVE"), ("Mumbai Coastal Rd", "ACTIVE"),
         ("Nagpur Yard", "ACTIVE"), ("Solapur Bypass", "INACTIVE"), ("Nashik Plant", "CLOSED"),
         ("Ahmednagar Site", "ACTIVE"), ("Satara Highway", "INACTIVE")]
STATUSES = ["WORKING", "WORKING", "WORKING", "IDLE", "BREAKDOWN", "UNDER MAINTENANCE", "NOT WORKING", "", "STANDBY", "IN TRANSIT", "WORKING"]


def _header(ws, row, parents, labels):
    """Two-row header: parent labels merged over groups."""
    col = 1
    for text, span in parents:
        ws.cell(row, col, text).font = Font(bold=True)
        if span > 1:
            ws.merge_cells(start_row=row, start_column=col, end_row=row, end_column=col + span - 1)
        col += span
    for i, lab in enumerate(labels, 1):
        ws.cell(row + 1, i, lab).font = Font(bold=True)


def asset_workbook(path: Path, as_on: date, rng: random.Random, n: int, variant: int):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Asset Register"
    ws["A1"] = "SYNTHETIC DEMO CO. — NOT REAL DATA"
    ws["A2"] = f"Equipment Site Allocation as on {as_on.strftime('%d-%m-%Y')}"
    labels = ["Asset Code", "Serial No", "Reg No", "Asset Type", "Make", "Model", "Capacity", "Department",
              "Site Name", "Site Status", "Working Status", "Allocation Date", "Ownership", "Purchase Value (Rs)", "Internal Ref", "Remarks"]
    _header(ws, 4, [("Identification", 3), ("Equipment", 4), ("Allocation", 5), ("Commercial", 2), ("", 1), ("", 1)], labels)
    ws.column_dimensions["O"].hidden = True
    r = 6
    rows = []
    for i in range(n):
        t, dept, make, model, cap = FLEET[i % len(FLEET)]
        code = f"{i + 1:06d}" if i % 7 == 0 else f"EQ-{1000 + i}"
        serial = f"SN{rng.randint(100000, 999999)}"
        if i == 5:
            serial = "1.23457E+11"  # scientific notation damage
        site, sstat = SITES[(i * 3 + variant * (i % 5 == 0)) % len(SITES)]
        status = STATUSES[(i + variant) % len(STATUSES)]
        alloc = as_on - timedelta(days=rng.randint(3, 400))
        v = rng.randint(5, 250) * 100000
        val = _indian(v) if i % 3 == 0 else (v if i % 3 == 1 else f"{v:,}")  # Indian grouping, numeric, intl grouping
        reg = f"MH12AB{rng.randint(1000, 9999)}" if t.strip() in ("CAMPER", "WATER TANKER", "TRANSIT MIXER", "MOTOR CYCLE", "CAMPER TO DIESEL TANKER") else ""
        own = "OWNED" if i % 9 else "HIRED"
        remark = "=HYPERLINK(\"http://example.invalid\")" if i == 11 else ("Synthetic row" if i == 12 else "")
        rows.append([code, serial, reg, t, make if i != 3 else "WIRTGEN ", model, cap, dept, site, sstat, status,
                     alloc if i % 4 else alloc.strftime("%d.%m.%Y"), own, val, f"REF{i}", remark])
    # simultaneous conflict: same asset code in two sites
    dup = list(rows[2])
    dup[8], dup[9] = "Mumbai Coastal Rd", "ACTIVE"
    rows.insert(20, dup)
    if variant == 1:
        rows = [x for x in rows if x[0] != "EQ-1009"]  # asset missing from later snapshot
        rows[15][8] = "Solapur Bypass"  # transfer
    for idx, row in enumerate(rows):
        if idx == 30:
            for c, lab in enumerate(labels, 1):
                ws.cell(r, c, lab)  # repeated header (page break export)
            r += 1
        if idx == 45:
            ws.cell(r, 1, "Sub Total RENTAL")
            ws.cell(r, 14, "4,50,00,000")
            r += 1
            r += 1  # blank row
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
        r += 1
    ws.cell(r + 1, 1, "Grand Total")
    ws.cell(r + 1, 14, "99,99,99,999")
    ws.cell(r + 3, 1, "Prepared by: synthetic generator. This is not company data.")
    # optional site master sheet
    sm = wb.create_sheet("Sites")
    sm.append(["Site Name", "Site Status", "Status Date"])
    for s, st in SITES:
        sm.append([s, st, as_on.strftime("%d/%m/%Y")])
    wb.save(path)


def _indian(v: int) -> str:
    s = str(v)
    last3, rest = s[-3:], s[:-3]
    parts = []
    while len(rest) > 2:
        parts.insert(0, rest[-2:])
        rest = rest[:-2]
    if rest:
        parts.insert(0, rest)
    return ",".join(parts + [last3]) if parts else last3


def po_workbook(path: Path, rng: random.Random, scale: int):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PO Released"
    ws.append(["SYNTHETIC PO RELEASED REGISTER — NOT REAL DATA"])
    ws.append([])
    ws.append(["PO No", "Line No", "Amd No", "PO Date", "Vendor Name", "Item Code", "Item Description", "Make", "Model",
               "Order Qty", "UOM", "Rate", "Amount", "Delivery Date", "Delivery Site", "Department", "Status"])
    base = date(2026, 6, 1)
    rows = [
        # PO 10 qty -> DOs 4 + 3
        ["4500001", 10, 0, base, "SYNTH RENTALS PVT LTD", "IT-CUT-01", "Cutting teeth for WIRTGEN W 100 H", "WIRTGEN", "", 10, "NOS", "1,850", "18,500", base + timedelta(days=30), "Pune Ring Road Pkg 2", "MILLING", "RELEASED"],
        ["4500001", 20, 0, base, "SYNTH RENTALS PVT LTD", "IT-DRUM-01", "Milling drum 1000 mm", "WIRTGEN", "", 1, "NOS", "12,50,000", "12,50,000", base + timedelta(days=45), "Pune Ring Road Pkg 2", "MILLING", "RELEASED"],
        # multiple POs for same type/make/model (no line no on DO)
        ["4500002", 10, 0, base + timedelta(days=5), "DEMO EQUIPMENT TRADERS", "EQ-EXC", "CAT 320D Excavator", "CATERPILLAR", "320D", 1, "NOS", "95,00,000", "95,00,000", base + timedelta(days=60), "Mumbai Coastal Rd", "EXCAVATOR", "RELEASED"],
        ["4500003", 10, 0, base + timedelta(days=6), "DEMO EQUIPMENT TRADERS", "EQ-EXC", "CAT 320D Excavator", "CATERPILLAR", "320D", 1, "NOS", "95,00,000", "95,00,000", base + timedelta(days=60), "Nagpur Yard", "EXCAVATOR", "RELEASED"],
        ["4500003", 20, 0, base + timedelta(days=6), "DEMO EQUIPMENT TRADERS", "SP-BKT", "Excavator bucket 1.2 cum", "CATERPILLAR", "", 1, "NOS", "4,50,000", "4,50,000", base + timedelta(days=60), "Nagpur Yard", "EXCAVATOR", "RELEASED"],
        # cancelled line
        ["4500004", 10, 0, base + timedelta(days=8), "SAMPLE MOTORS LTD", "VEH-TIP", "Tipper 16 cum", "TATA", "SIGNA 2823", 2, "NOS", "38,00,000", "76,00,000", base + timedelta(days=40), "Solapur Bypass", "RENTAL", "CANCELLED"],
        # amended PO: rev 0 then rev 1 with qty change (same file, revision column)
        ["4500005", 10, 0, base + timedelta(days=10), "FICTIONAL ROAD EQUIP LLP", "EQ-ROL", "Soil compactor 11 ton HAMM HD99", "HAMM", "HD99", 3, "NOS", "45,00,000", "1,35,00,000", base + timedelta(days=70), "Ahmednagar Site", "ROLLER", "RELEASED"],
        ["4500005", 10, 1, base + timedelta(days=12), "FICTIONAL ROAD EQUIP LLP", "EQ-ROL", "Soil compactor 11 ton HAMM HD99", "HAMM", "HD99", 2, "NOS", "45,00,000", "90,00,000", base + timedelta(days=70), "Ahmednagar Site", "ROLLER", "AMENDED"],
        # excess dispatch target
        ["4500006", 10, 0, base + timedelta(days=15), "SYNTH RENTALS PVT LTD", "FL-HYD", "Hydraulic oil 68", "", "", 200, "LTR", "180", "36,000", base + timedelta(days=20), "Nagpur Yard", "RENTAL", "RELEASED"],
        # UOM mismatch target
        ["4500007", 10, 0, base + timedelta(days=16), "SYNTH RENTALS PVT LTD", "FL-DSL", "Diesel", "", "", 5000, "LTR", "92", "4,60,000", base + timedelta(days=18), "Pune Ring Road Pkg 2", "RENTAL", "RELEASED"],
        # no DO at all, overdue
        ["4500008", 10, 0, base + timedelta(days=20), "DEMO EQUIPMENT TRADERS", "EQ-PAV", "VOGELE SUPER 1800-3 sensor paver", "VOGELE", "SUPER 1800-3", 1, "NOS", "2,10,00,000", "2,10,00,000", base + timedelta(days=50), "Satara Highway", "PAVER", "RELEASED"],
        # dispatched without receipt
        ["4500009", 10, 0, base + timedelta(days=25), "FICTIONAL ROAD EQUIP LLP", "EQ-W100HR", "Wirtgen W 100 HR cold milling machine", "WIRTGEN", "W 100 HR", 1, "NOS", "3,20,00,000", "3,20,00,000", base + timedelta(days=90), "Mumbai Coastal Rd", "MILLING", "RELEASED"],
    ]
    for i in range(scale):  # filler lines
        d = base + timedelta(days=rng.randint(0, 150))
        q = rng.randint(1, 20)
        rows.append([f"46{i:05d}", 10, 0, d, "FILLER SUPPLIES PVT LTD", f"SP-{i:04d}", rng.choice(["Filter element", "Grease cartridge", "V belt", "Hydraulic hose"]), "", "", q, "NOS", "1,200", f"{q * 1200:,}", d + timedelta(days=30), SITES[i % len(SITES)][0], "RENTAL", "RELEASED"])
    for row in rows:
        ws.append(row)
    ws.append([None] * 11 + ["Total", "=SUM(M4:M20)"])
    wb.save(path)


def do_workbook(path: Path, rng: random.Random, scale: int):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "DO Issued"
    ws.append(["DO No", "DO Date", "DO Type", "PO No", "PO Line", "Item Code", "Description", "DO Qty", "UOM", "Dispatch Date", "Receipt Date", "From", "To Site", "Status"])
    b = date(2026, 6, 10)
    rows = [
        ["DO-9001", b, "PURCHASE", "4500001", 10, "IT-CUT-01", "Cutting teeth", 4, "NOS", b + timedelta(days=2), b + timedelta(days=6), "Vendor", "Pune Ring Road Pkg 2", "RECEIVED"],
        ["DO-9002", b + timedelta(days=9), "PURCHASE", "4500001", 10, "IT-CUT-01", "Cutting teeth", 3, "NOS", b + timedelta(days=11), None, "Vendor", "Pune Ring Road Pkg 2", "DISPATCHED"],
        # PO with two lines, DO without line or item code -> ambiguous
        ["DO-9003", b + timedelta(days=20), "PURCHASE", "4500003", None, None, "CAT 320D Excavator", 1, "NOS", None, None, "Vendor", "Nagpur Yard", "ISSUED"],
        # excess dispatch 250 vs 200
        ["DO-9004", b + timedelta(days=8), "PURCHASE", "4500006", 10, "FL-HYD", "Hydraulic oil 68", 250, "LTR", b + timedelta(days=9), b + timedelta(days=10), "Vendor", "Nagpur Yard", "RECEIVED"],
        # UOM mismatch KL vs LTR
        ["DO-9005", b + timedelta(days=9), "PURCHASE", "4500007", 10, "FL-DSL", "Diesel", 5, "KL", b + timedelta(days=9), None, "Vendor", "Pune Ring Road Pkg 2", "DISPATCHED"],
        # return / reversal
        ["DO-9006", b + timedelta(days=15), "RETURN", "4500006", 10, "FL-HYD", "Hydraulic oil 68 returned", -50, "LTR", b + timedelta(days=15), None, "Nagpur Yard", "Vendor", "RETURN"],
        # dispatched without receipt
        ["DO-9007", b + timedelta(days=40), "PURCHASE", "4500009", 10, "EQ-W100HR", "W 100 HR", 1, "NOS", b + timedelta(days=42), None, "Vendor", "Mumbai Coastal Rd", "DISPATCHED"],
        # DO created, not dispatched
        ["DO-9008", b + timedelta(days=30), "PURCHASE", "4500005", 10, "EQ-ROL", "HD99", 1, "NOS", None, None, "Vendor", "Ahmednagar Site", "ISSUED"],
        # no PO reference
        ["DO-9009", b + timedelta(days=31), "PURCHASE", None, None, None, "Grease pump", 1, "NOS", None, None, "Vendor", "Nagpur Yard", "ISSUED"],
        # PO not in PO data
        ["DO-9010", b + timedelta(days=32), "PURCHASE", "4599999", 10, None, "Unknown item", 2, "NOS", None, None, "Vendor", "Nagpur Yard", "ISSUED"],
        # internal transfer
        ["DO-9011", b + timedelta(days=33), "STOCK TRANSFER", None, None, None, "Tandem roller HAMM HD99i transfer", 1, "NOS", b + timedelta(days=34), None, "Solapur Bypass", "Pune Ring Road Pkg 2", "DISPATCHED"],
        # duplicate exported row
        ["DO-9001", b, "PURCHASE", "4500001", 10, "IT-CUT-01", "Cutting teeth", 4, "NOS", b + timedelta(days=2), b + timedelta(days=6), "Vendor", "Pune Ring Road Pkg 2", "RECEIVED"],
    ]
    for i in range(scale // 2):
        d = b + timedelta(days=rng.randint(0, 120))
        rows.append([f"DO-7{i:04d}", d, "PURCHASE", f"46{i:05d}", 10, f"SP-{i:04d}", "Filler spare", rng.randint(1, 5), "NOS",
                     d + timedelta(days=1) if i % 3 else None, None, "Vendor", SITES[i % len(SITES)][0], "DISPATCHED" if i % 3 else "ISSUED"])
    for r in rows:
        ws.append(r)
    wb.save(path)


def main(out_dir: str = "sample_data", scale: int = 40):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(42)
    asset_workbook(out / "SYNTHETIC_Asset_Allocation_as_on_31-10-2026.xlsx", date(2026, 10, 31), rng, max(scale, 60), 0)
    asset_workbook(out / "SYNTHETIC_Asset_Allocation_as_on_30-11-2026.xlsx", date(2026, 11, 30), random.Random(42), max(scale, 60), 1)
    po_workbook(out / "SYNTHETIC_PO_Released.xlsx", rng, scale)
    do_workbook(out / "SYNTHETIC_DO_Issued.xlsx", rng, scale)
    print("synthetic workbooks written to", out.resolve())


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sc = 40
    if "--scale" in sys.argv:
        sc = int(sys.argv[sys.argv.index("--scale") + 1])
        args = [a for a in args if a != str(sc)]
    main(args[0] if args else "sample_data", sc)
