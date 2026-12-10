# Acceptance checklist → automated tests

Run `python3 -m pytest -q tests/` (synthetic data only). Last run: **60 passed**.

## Master specification §14 (`tests/test_acceptance_master.py`)
| Scenario | Test |
|---|---|
| Leading blanks, repeated headers, merged/two-row headers, subtotals | `test_structure_rows_preserved_and_explained`, `test_two_row_merged_header_detected` |
| Duplicate import, amended PO | `test_duplicate_import_is_idempotent`, `test_amended_po_uses_latest_revision_without_double_count` |
| PO 10, DOs 4 + 3 | `test_po_10_two_dos_4_plus_3` |
| Cancellation | `test_cancelled_line_not_pending` |
| DO created / dispatched / no GRN distinct | `test_created_vs_dispatched_vs_received_distinct` |
| No arbitrary DO→PO allocation | `test_no_arbitrary_allocation_without_key` |
| Excess, UOM mismatch, transfers, returns | `test_excess_and_uom_flagged`, `test_transfer_and_unmatched_dos_not_counted_as_fulfilment` |
| Same model, different serials | `test_same_model_different_serials_stay_distinct` |
| Two sites at once; history across dates | `test_simultaneous_two_sites_is_conflict`, `test_history_across_snapshots_no_duplicate_unit` |
| Wrong-column values; W100H/W100HR, HD99/HD99i; ACE alias; conversion labels | `test_wrong_column_values_classified`, `test_model_variants_never_merged`, `test_ace_is_contextual_not_legal_identity`, `test_conversion_label_keeps_role` |
| Separate status dimensions | `test_status_dimensions_separate` |
| Missing inputs → Unavailable | `test_missing_inputs_are_unavailable_not_zero` |
| Drill-through reconciles | `test_drill_reconciles_to_kpi` |
| Invalid file keeps last valid state | `test_invalid_file_rejected_state_retained` |
| Decision persist / reapply / undo / audit | `test_value_decision_persist_reapply_undo` |
| Formula-safe exports | `test_safe_export_formula_injection` |
| Backup / restore | `test_backup_and_restore` |
| Outbound HTTP/DNS blocked; no CDN; research sandbox; loopback, Host, CSRF | `test_netguard_blocks_outbound_and_dns`, `test_static_ui_has_no_external_urls`, `test_research_sandbox_profile_denies_private_dirs`, `test_server_binds_loopback_and_checks_host_and_csrf`; OS level: `launch/verify_privacy.py` (12/12) |

## Asset Management addendum §20 (`tests/test_acceptance_ops.py`)
Add form mandatory fields & placeholders · standardisation keeps original · credit/FOC/multiline remarks · double submit & unique IDs · duplicate warning · similar new-site confirmation · new asset appears first · procurement sequence, history, final state, stale-click protection · correction keeps history · imported state from evidence · idempotent resync · logistics gating, movement cycles, site required · awaiting verification · status independent of site status · site actions & transfer history · import never overwrites manual edit (conflict) · audited edits · archive not delete · PO-number match needs review then merges · make/model alone never links · search/filters/sorts · Visualize KPIs drill to the same records · monthly unavailable before history · no network/AI libraries in ops modules · planning sheets without numbers kept as planned.

## Data sources, reconciliation and versions (`tests/test_sources.py`)
| Scenario | Test |
|---|---|
| Three fixed upload slots; staging summary; separate measures; reference templates | `test_three_slots_stage_and_reconcile` |
| DO→asset and asset→PO classes (verified / contradictory / unmatched / no reference); make+model alone never links | `test_asset_level_link_classes` |
| New file becomes current, old version kept; disappeared lines flagged Old (not deleted); restore without duplicates | `test_replace_keeps_old_version_and_flags_old_records` |
| Total assets (new / no longer listed / site & status changed) and month-wise | `test_total_assets_and_monthwise` |
| File dropped in the wrong slot is flagged | `test_wrong_file_in_slot_is_flagged` |
| Remove withdraws data, keeps the file | `test_remove_source_withdraws_data_but_keeps_file` |
| Per-row date column does not make assets old | `test_row_level_dates_do_not_make_assets_old` |

## Real files (local, redacted)
`launch/dry_run_import.py` on the user's own workbooks (run locally; only redacted counts are printed): **PASS** (structure, import, rebuild, sync, Visualize) – see KNOWN_LIMITATIONS for the benchmark.
