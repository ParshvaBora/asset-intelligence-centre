# Metric definitions

Every KPI is calculated in one place and every displayed number opens the exact records behind it.
**Unknown is not zero:** where inputs are missing a KPI shows *Unavailable – missing …*.

## Operational (Asset Management / Visualize) – `aic/ops/views.py`
Population: active operational records (archived and merged records excluded). A PO or DO line counts as **one record** whatever its quantity (quantity shown on the record).

| KPI | Definition |
|---|---|
| Total asset records | All active records: manual + asset master + planned PO lines + unlinked DO lines |
| Verified physical assets | Logistics = Located **and** site state = Confirmed |
| Planned / awaiting procurement | Procurement stage PO Initiated, PO Done or PI Received |
| Active / Inactive / Idle / Under maintenance | Current operational status (independent of site status) |
| Awaiting status assessment | Status = Not assessed |
| Awaiting dispatch | Procurement = DO Received and logistics = not dispatched |
| Dispatched / in transit | Logistics = Dispatched or In Transit (current movement) |
| Located | Logistics = Located |
| Allocated / Unallocated | Has an intended or confirmed site / has neither |
| Active / inactive sites | Distinct sites (with at least one record) by site status from the site master or manual setting |
| Added this / previous month | By first evidence date: entry date for manual records, document/snapshot date for imported ones |
| Milestone durations | Median and 90th percentile days between recorded milestone timestamps; milestones without a source date are excluded |
| Days in stage / status / transit | From the timestamp of the last change to now |
| Month-end position | Replay of dated events up to the month end; months before the first event = Unavailable |
| Credit period bands | From parsed credit days; non-numeric text shown as its own band |

## Import evidence (reconciliation) – `aic/analytics/engine.py`
See Visualize ▸ Metric dictionary in the app (generated from the code): current fleet as of a reporting date from dated snapshots, headline status priority, PO→DO quantities (net ordered, issued, dispatched, received, pending, excess – each `None` when there is no evidence), lead times, commitment, idle intervals (lower bound), redeployment candidates (capacity-compatible only), utilisation and NBV (Unavailable until hours/financial basis are provided).
