# Known limitations & benchmark

## Benchmark (measured, not targets)
Hardware: Apple M2, 8 GB RAM, macOS 27. Python 3.12.4, openpyxl 3.1.5.
* Synthetic set (4 workbooks, ~180 rows): import + rebuild + sync < 1 s; test suite 60 tests ≈ 11 s.
* Production-size register (≈10 MB compressed workbook, ~1,000+ records): about 1–2 minutes end-to-end, dominated by reading the workbook.
* Bottleneck: openpyxl parsing of very large sheet XML (two streaming passes: cached values + formulas). The earlier full-load reader did not finish in 10 minutes; the streaming reader is now used.

## Limitations
1. Planning-style PO/DO workbooks may have no PO/DO number column Map it in the Import screen if one exists; otherwise rows are planned lines and PO-quantity reconciliation stays empty (by design – see ASSUMPTIONS #5).
2. Asset master: several sheets have no recognised site or status column; those assets show *Unknown site* / *Not assessed* until mapped. 171 source cells contain Excel error values (#N/A etc.) – flagged, not guessed.
3. PO/DO lines with quantity > 1 are one record each (no automatic per-unit split).
4. Row identity for planning rows without numbers is a content fingerprint: if a row is edited in a later export, it becomes a new planned line (the old one remains until rolled back).
5. OS-level network isolation: macOS (Seatbelt) built in; Windows via firewall rule script; Linux not provided.
6. `sandbox-exec` is deprecated by Apple but still functional on this macOS; `verify_privacy` detects if it stops working.
7. Single user, single computer; no user accounts or roles.
8. Public research fetches fail behind TLS-inspecting proxies until the corporate CA is installed for Python (verification is never disabled).
9. Monthly comparison starts at the first recorded event; history before the first import cannot be reconstructed.
10. Duplicate detection for manual entries is limited to same PO + make + model; other duplicates are found via Review ▸ Possible duplicates.
11. Month-wise and Total assets history start with the uploads made in this application. Earlier months can be added by uploading those months' master files (report date from the file name/title, or set on the card).
12. When a PO/DO workbook has no recognisable PO/DO number column, so PO→DO and DO→asset matching stays *unmatched* until such a column is mapped (Review mapping). Asset→PO references in the master file then show as *unmatched* (PO not in the PO file).
13. Quick-filter counts on the dashboard cover all current records; they do not narrow with other active filters.
