# User guide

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
