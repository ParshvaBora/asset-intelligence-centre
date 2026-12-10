# Asset Intelligence Centre (local)

A private, single-computer application for equipment asset management and analytics.
It ingests the PO, DO and asset master Excel files **locally**, reconciles them, and provides an
operational Asset Management screen (add assets, procurement → logistics → status → site workflow)
plus analytics. Company data never leaves the computer.

## Download and run (no installation)

**[⬇ Download the latest version](../../releases/latest)**

| | Windows | Mac (Apple silicon) |
|---|---|---|
| Download | `AssetIntelligence-Windows.exe` | `AssetIntelligence-Mac.zip` |
| First time | Double-click the file. If a blue *Windows protected your PC* box appears, click **More info → Run anyway** (shown once, because the app is not code-signed). | Open the zip, drag **Asset Intelligence** to *Applications*, open it. If macOS blocks it, open *System Settings → Privacy & Security* and click **Open Anyway** (once, because the app is not code-signed). |
| After that | Double-click it. | Open it from Applications or Launchpad. |

The dashboard opens in your normal browser at `http://127.0.0.1:…` (this computer only). Opening the app again while it runs just re-opens the dashboard. **Shut down** (top right) stops it.

**Where your data is kept** (only on this computer, never in the app file):
* Windows: `%LOCALAPPDATA%\AssetIntelligence` — not synced to OneDrive
* Mac: `~/Library/Application Support/AssetIntelligence`

Back up that folder to keep a copy of the database and uploaded files; put it back on a new computer to move everything.

## Running from source (developers)

| | macOS | Windows |
|---|---|---|
| One-time setup | `setup_mac.command` | `setup_windows.bat`, then `windows_firewall_block.ps1` once as administrator |
| Start (company data) | `start_mac.command` | `start_windows.bat` |
| Try with synthetic data | `start_demo_mac.command` | `start_demo_windows.bat` |
| Check privacy enforcement | `verify_privacy_mac.command` | `python launch\verify_privacy.py` |

Requirements: Python 3.10+ (3.12 tested) and `openpyxl` (pinned in `requirements.txt`). Data then lives in `private_db/` and `private_data/` inside the project folder.
Build the desktop apps yourself with `pyinstaller packaging/AssetIntelligence.spec`; pushing a `v*` tag builds, tests and publishes both on GitHub (`.github/workflows/build-apps.yml`).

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

## Third-party assets

- Urbanist typeface, © The Urbanist Project Authors, SIL Open Font License 1.1. Bundled in `aic/server/static/fonts/` with its licence, so the app never loads fonts from the internet.
