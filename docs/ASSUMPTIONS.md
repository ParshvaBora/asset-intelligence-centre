# Assumptions & open business questions

Each item is also visible in the app (Visualize ▸ Knowledge centre ▸ assumptions) where it can be updated.

| # | Topic | Assumption used now | Impact if wrong | Status |
|---|---|---|---|---|
| 1 | "DO Done" vs "DO Received" | Same procurement milestone; the final display text is "DO Received". It is **not** evidence of physical delivery – physical arrival is Logistics → Located (and GRN when available). | If DO Received should mean goods received, an extra milestone is needed | Open – please confirm |
| 2 | FOC meaning | Free-of-cost supply/item. Text kept as entered; classified foc / paid / partial / unclassified. No financial value is derived. | FOC KPIs would need re-classification | Open – please confirm |
| 3 | Credit period | Days stated in the text ("45 days", "Net 30", a bare number). Months converted at 30 days only when written as months. No payment due date is inferred (invoice dates are not captured). | Ageing of payables not available | Accepted |
| 4 | File roles | your purchase-order workbook = PO, your delivery-order workbook = DO, your master asset workbook = asset master (as instructed). | – | Confirmed by user |
| 5 | PO/DO planning sheets without document numbers | Rows are kept as planned lines ("PO Initiated / PO pending" or "DO Done"), excluded from PO quantity reconciliation, and linked to each other only after human review. | If a PO-number column exists under an unusual heading, map it in the Import screen to enable full reconciliation | Open – check mapping on first import |
| 6 | Imported asset master rows | Pre-existing assets: procurement not tracked; located at the recorded site; status mapped working→Active, idle→Idle, breakdown/maintenance→Under Maintenance, retired/scrap→Inactive; anything else → Not assessed | Status labels with other meanings can be mapped in Review ▸ Vocabulary | Accepted |
| 7 | Multi-sheet asset master | Each sheet that looks like an asset register is offered; summary/pivot sheets should be left unticked in the Import screen to avoid counting the same machines twice (identical asset IDs are merged, rows without IDs are not) | Possible double counting if summary sheets are imported | Open – choose sheets on first import |
| 8 | Monthly comparison | Built from recorded events and evidence dates from the first import onward; earlier months show "Unavailable" | – | Accepted |
| 9 | New uploads | A new PO or DO file replaces the previous one (they are cumulative exports); the previous file is kept as an older version. A master asset file with an earlier report date is kept as dated history; same or later date replaces. | If PO/DO exports are incremental (only new rows), import them as separate months and confirm | Open – please confirm export type |
| 10 | Asset ↔ transaction links | Only an identical ERP asset code / serial / chassis / engine number links a DO line to a physical asset automatically. GRN or PO references with consistent equipment are *high confidence* and go to review; make + model alone is never proof. | – | Accepted |
