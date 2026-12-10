# Architecture decisions

| # | Decision | Why | Trade-off |
|---|---|---|---|
| 1 | Python standard library + `openpyxl` only; vanilla JS UI with own SVG charts | Smallest supply-chain and network surface; runs offline; nothing to fetch from CDNs | Charts are simpler than a BI tool |
| 2 | SQLite (WAL) single private file; every change in one `BEGIN IMMEDIATE` transaction | Atomic, restorable, no server; easy local backup | Single-user by design |
| 3 | Layers: raw staging (immutable rows + SHA-256) → canonical model rebuilt deterministically → human decisions (persist, reapplied) → operational records (never rebuilt) | Imports are idempotent and reversible; decisions survive refreshes; rebuild can't destroy manual work | Rebuild cost grows with history (≈0.05 s on synthetic) |
| 4 | Mapping by (role, header signature), confirmed by the user | Users don't rename their exports; layout changes are detected as schema drift | First import needs one confirmation |
| 5 | Identity keys only from strong identifiers (asset ID, make+serial, registration, chassis); no fuzzy merges | Two machines of the same model must remain two | Some records stay "identity unresolved" until reviewed |
| 6 | DO→PO links classed (verified, approved, probable, ambiguous, contradictory, unmatched, transfer); only verified/approved/contradictory are counted | No allocation by model similarity | Review queue needed for weak references |
| 7 | Operational record per imported identity / PO line / unlinked DO line; quantity kept, not expanded into invented units | No Cartesian expansion; counts are honest (a line of qty 3 is one record showing Qty 3) | Unit-level tracking for multi-quantity lines needs a split action (future) |
| 8 | Field-level precedence: `manual_fields` + `op_conflict` | Imports never silently overwrite manual corrections | Conflicts need attention |
| 9 | Event log with *recorded* and *effective* time; month-end states replayed from events; daily KPI snapshots recorded prospectively | Monthly comparison from real history, not today's list; missing history shown as Unavailable | History starts at first import/entry |
| 10 | Optimistic concurrency (`version`, expected stage) + idempotency token on Add | Double clicks / two tabs cannot apply a step twice | Stale tab gets a "reload" message |
| 11 | "DO Done" milestone displayed as final "DO Received" | Spec asks for this display; treated as the same milestone (see ASSUMPTIONS) | Physical arrival is tracked by Logistics/GRN, not by this label |
| 12 | Planning rows without PO/DO numbers kept as planned lines, excluded from PO quantity reconciliation | Planning-style PO/DO workbooks may have no PO/DO number column; dropping rows would lose assets; mixing them into PO metrics would misstate pending PO quantities | Stable key is a content fingerprint: editing a row in a later file creates a new line (older one superseded only if identical) |
| 13 | Workbooks streamed in read-only mode, trailing empty extent trimmed, layout read from sheet XML | Large registers (≈100 MB XML) load in minutes instead of hanging; formatting to row 1,048,576 costs nothing | Requires `openpyxl` internals for sheet path (fallback: values only, warning) |
| 14 | OS sandbox (macOS Seatbelt) + in-process audit hook + CSP; public research in a separate sandbox that cannot read private folders | Defence in depth; each layer independently verified | Windows relies on firewall rule; Linux has no OS layer here |
