# Asset Intelligence Centre (local)

A private, single-computer application for equipment asset management and analytics.
It ingests the PO, DO and asset master Excel files **locally**, reconciles them, and provides an
operational Asset Management screen (add assets, procurement → logistics → status → site workflow)
plus analytics. Company data never leaves the computer.

## Quick start

| | macOS | Windows |
|---|---|---|
| One-time setup | double-click `setup_mac.command` | double-click `setup_windows.bat`, then run `windows_firewall_block.ps1` once as administrator |
| Start (company data) | `start_mac.command` | `start_windows.bat` |
| Try with synthetic data | `start_demo_mac.command` | `start_demo_windows.bat` |
| Update public equipment knowledge | `update_public_knowledge_mac.command` | `update_public_knowledge_windows.bat` |
| Check privacy enforcement | `verify_privacy_mac.command` | `python launch\verify_privacy.py` |

The browser opens `http://127.0.0.1:8501/`. Use **Shut down** (top right) to stop.
Requirements: Python 3.10+ (3.12 tested) and `openpyxl` (pinned in `requirements.txt`). No other packages, no internet access at runtime.

## First import of your files

1. Start the app. The **Data sources** panel is at the top of Asset Management.
2. Drop each file on its own slot:
   * your purchase-order workbook → **Purchase Order file**
   * your delivery-order workbook → **Delivery Order file**
   * your master asset workbook → **Master Asset file**
3. Check each card (worksheets, records, report date, warnings; *Review mapping* if advised) and click **Analyse & Reconcile All Files**.
4. The asset register below fills automatically. **Total assets** and **Month-wise** (top right) compare uploads over time. Later uploads replace the current data; earlier versions are kept as old data.

Optional pre-check without touching the database (prints counts and structure only, never cell contents):
```
python3 launch/dry_run_import.py --po "<PO file>" --do "<DO file>" --asset "<asset master file>"
```

## Documentation
* `docs/USER_GUIDE.md` – screens and daily use
* `docs/SECURITY.md` – privacy model, isolation layers, verification
* `docs/ARCHITECTURE_DECISIONS.md` – design choices and why
* `docs/METRICS.md` – every KPI's definition and population
* `docs/DATA_DICTIONARY.md` – canonical fields and recognised headers
* `docs/ASSUMPTIONS.md` – open business questions (e.g. FOC meaning)
* `docs/IMPLEMENTATION_CHECKLIST.md` – acceptance criteria → tests
* `docs/KNOWN_LIMITATIONS.md`

## Tests
```
python3 -m pytest -q tests/        # synthetic data only
```
