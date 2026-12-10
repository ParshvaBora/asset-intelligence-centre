# User guide

## Data sources (top of the Asset Management screen)
Three separate upload slots, one per business source. The slot decides what the file is: the application never guesses a file's role.

| Slot | File | Business question |
|---|---|---|
| Purchase Order file | your purchase-order workbook | What has been ordered, and what remains outstanding? |
| Delivery Order file | your delivery-order workbook | What has progressed towards dispatch, delivery and deployment? |
| Master Asset file | your master asset workbook | What equipment do we have, where is it, what is its status? |

1. Drag a file onto its slot (or click *browse*). It is read on this computer only. The card shows file name, size, worksheets detected/selected, records, reporting date, whether the layout matches the reference template, and validation warnings (for example a master asset file dropped into the PO slot).
2. *Review mapping* shows every column and the meaning suggested from its title and values; change anything that is wrong. Unmapped columns are kept as extra information.
3. **Analyse & Reconcile All Files** imports the staged files, reconciles PO ↔ DO ↔ asset register and refreshes the asset register below. Nothing needs to be re-entered with *+ Add asset*.
4. The panel then shows the separate measures (POs, PO lines, ordered quantity, DOs, DO quantities, register assets, planned records, verified physical assets) and how records were matched: **Verified**, **High confidence**, **Probable**, **Ambiguous**, **Contradictory**, **Unmatched**. Only verified links are applied automatically; probable/high-confidence links appear as *possible link* review items on the affected assets.
5. *Hide* collapses the panel. Imported data is kept: you do not upload again when you reopen the application.

**Reference templates.** The first accepted file in each slot becomes that source's reference layout. Later files with the same layout are mapped automatically; a different layout is flagged before analysis.

**New uploads and old data.** A new file becomes the current data for its slot. The previous file is kept as an *older version* (Versions → Restore brings it back). For the master asset file, a file with an earlier report date is kept as dated history. Records whose line is no longer in the current file are kept as **Old** records — hidden from the working list (a note above the list shows how many; *Show here* lists them) and visible in *Total assets*. Nothing is deleted.

## Total assets
Current master file compared with the previous upload: totals, **new since previous**, **no longer listed (old)**, **site changed**, **status changed**, all old records, breakdowns by department / type / site (current, previous, change), master file versions, and PO / DO current vs previous file.

## Month-wise assets
Each month uses the latest master asset file dated in that month (report date from the file name or title, or set on the card before analysing). Shows assets per month, new and no-longer-listed versus the previous month, POs / PO lines / ordered quantity by PO date, DO lines and quantities by DO date, records added and manual entries, and department and type pivots by month. Months without a master file show “—”: nothing is estimated.

## Asset Management (default screen)
Each asset is one row: **information** on the left, then **Procurement**, **Logistics**, **Operational status** and **Site**.

* **+ Add** (top left) – new asset. Fields in order: PO Number, GRN Number, Type, Model, Make, Vendor, Credit Period, FOC, Remarks, Site to be placed. All are required except Site. If a value is not available yet, type or click *Pending*, *Not Assigned* or *Not Applicable* – it is stored as a missing-information state, not as a value.
  * Suggestions come from this computer only. Under Type/Model/Make/Vendor the form shows the standardised name (e.g. `w200xp` → `W 200 XP`, `ACE` → `Action Construction Equipment Limited`). Choose *Use standardised* or *Keep as typed*; tick *flag for review* if unsure. The typed text is always kept.
  * A site name that looks like an existing one (spelling variant) must be picked from the list or confirmed as new.
  * A record with the same PO, make and model triggers a duplicate warning. *Create Asset* cannot be submitted twice.
* **Procurement** – one button showing the current stage. Clicking it records the next milestone with a timestamp: PO Initiated → PO Done → PI Received → DO Done. After DO Done the cell shows **✓ DO Received** and no further action. *Correct…* moves the stage back or forward with a mandatory reason; earlier milestones stay in the history, marked *reverted*.
* **Logistics** – *Dispatched*, *In Transit*, *Located* are available once procurement is complete (or for pre-existing assets). Dispatched asks for origin/destination/transporter/vehicle/ETA (optional). Located needs the actual site, or *awaiting site verification*. Clicking *Dispatched* after *Located* starts a new movement; the earlier one is kept.
* **Operational status** – Active / Inactive / Idle / Under Maintenance. New assets show *Not assessed*. Independent of whether the site is active.
* **Site** – Assign (destination), Confirm (current site), Transfer (new destination), Remove (with reason). Previous site and dates are shown.
* Click the **asset ID** for the full profile: all fields with original vs standardised values, source file/sheet/row for imported records, import conflicts (*Keep manual* / *Use import*), possible links to imported records (*Same asset – link* / *Different – reject*), time in each status, full history, *Edit details*, *Review flags*, *Archive* (records are archived, never deleted).
* **Search** covers ID, PO, GRN, type, make, model, vendor (typed and standardised), site, remarks, credit, FOC. **Filters**: procurement, logistics, status, site, department, type, make, vendor, FOC; *Advanced filters*: model, credit band, origin, site state/status, archived, data-quality flags, date ranges, minimum days in stage/status/transit. **Sort**: recently added, oldest, recently updated, procurement stage, site, department, longest pending procurement, longest idle, type, make, model. *Compact* shows more rows.

## Visualize (top right)
Operational analytics on the same data. Click any number, bar or segment to open exactly those assets.
A Overview KPIs (planned vs verified physical counted separately) · B Status (doughnut; by department, site, type, make; time in status) · C Site allocation · D Departments (department → type → make → model tree) · E Procurement pipeline (stages, ageing, milestone durations, vendor/department progress) · F Logistics (stages, days since dispatch, ETA passed, transporters) · G Monthly comparison (current vs previous month, 12-month trend, custom dates; months before recorded history are *Unavailable*) · H Make/model/vendor · I Commercial (credit period bands, FOC; no payment due dates are inferred) · J Action centre.
The left menu holds the import-evidence analyses (reconciliation, PO/DO quantities, idle & redeployment, review queue, import & data quality, knowledge centre, metric dictionary). **◂ Back to Asset Management** returns.

## How imports and manual entries work together
* Asset master rows → *pre-existing* assets (procurement not tracked), located at their recorded site, status from the recorded status.
* PO rows → planned records: PO Done when a PO number exists, *PO Initiated / PO pending* for planning rows without a number; PI and DO evidence advances the stage; dispatch/receipt evidence sets logistics.
* DO rows not tied to a PO line → records at DO Done; similar PO records are offered for review (never merged automatically).
* A manual asset with the same ERP asset code as an imported one is linked automatically; the same PO number only creates a review suggestion.
* Re-importing never overwrites what a person entered: differences appear as conflicts in the profile.

## Backups
Visualize ▸ Import & data quality ▸ *Create backup* / *Restore* (a safety copy is made before restoring). Backups stay in `private_db/backups/`.
