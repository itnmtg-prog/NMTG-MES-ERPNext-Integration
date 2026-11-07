# Data model

Database `jms_demo2`, MySQL 8.0. Approximately 78 tables, grouped below by domain.

Row counts are `information_schema` estimates taken 2026-11-04 from the development
database. They indicate relative scale, not exact totals.

There is **no ORM**. Every query is hand-written SQL inside the route modules, so the
"owned by" column is where to look for the logic behind each table.

> For the gap between this document and `db/*.sql`, see `docs/SETUP.md` section 2.
> The repository's SQL files define 12 of these tables. The rest exist only in running
> databases.

---

## Item and BOM master

The product structure. NMTG's catalogue is deep: ~19,000 items and ~42,500 BOM links.

| Table | Rows | Owned by | Purpose |
|---|---|---|---|
| `items` | 18,997 | `bom.py`, `job_cards.py` | item master, parent and child codes |
| `bom_links` | 42,541 | `bom.py` | parent to child BOM edges, the explosion graph |
| `item_processes` | 49,296 | `bom.py`, `process_master.py` | which processes apply to which item |
| `processes` | 65 | `process_master.py` | process name master |
| `process_master` | 11,838 | `process_master.py` | per-item process routing, the live routing table |
| `process_master_route_drafts` | 9 | `process_master.py` | unpublished routing drafts |
| `process_master_change_log` | 657 | `process_master.py` | routing change audit |
| `process_default_days` | 52 | `job_cards.py` | default lead days per process |
| `customer_master` | 3,862 | `job_cards.py` | customers, drives name autocomplete |
| `subcontractor_master` | 27 | `subcontracting_planning.py` | subcontractors |
| `so_mapping_master` | 5,331 | `job_cards.py` | sales order to item mapping |

## Job cards

The spine of the system. A job card has items; each item walks a process route.

| Table | Rows | Owned by | Purpose |
|---|---|---|---|
| `job_cards` | 3,291 | `job_cards.py` | job card header: SO, customer, work order, date |
| `job_card_items` | 3,292 | `job_cards.py`, `data_view.py` | line items, carries `wip_status` and `remaining_days` |
| `job_card_process_days` | 30,465 | `data_view.py`, `dispatch_planning.py` | **the per-process state machine.** One row per job card item per process, with `in_time`, `out_time`, `lead_date`, `end_date` |
| `job_card_process_exclusions` | 673 | `process_master.py` | processes skipped for a specific job card |
| `job_card_stage_qty` | 1,350 | `wip_split_qty.py`, `dispatch_planning.py` | quantity held at each stage |
| `job_card_qty_movements` | 1,082 | `wip_split_qty.py` | quantity movement ledger between stages |
| `job_card_upload_reviews` | 883 | `job_cards.py` | the bulk-upload review queue |
| `upload_mapping_templates` | 0 | `smart_upload.py` | saved column mappings. **Empty** |
| `child_c_gate_overrides` | 101 | `quality_check.py` | manual overrides of the `-C` child gate |
| `advance_plan_so_allocations` | 788 | `advance_so_allocation.py` | advance plan SO allocation |

### The `-C` child gate

Parent items whose code ends in `-C` cannot advance until their children complete.
`child_c_gate_overrides` records manual bypasses. The rule is enforced in
`quality_check.py`, and OEE terminal completions bypass it deliberately.

## Raw material and cutting

| Table | Rows | Owned by | Purpose |
|---|---|---|---|
| `raw_material_stock_items` | 28,296 | `raw_material_shortage.py` | RM stock lines |
| `raw_material_stock_uploads` | 47 | `raw_material_shortage.py` | upload batches |
| `raw_material_stock_edit_log` | 19 | `raw_material_shortage.py` | manual stock edits |
| `raw_material_receipt_status` | 19 | `raw_material_shortage.py` | receipt status |
| `cutting_plans` | 2,610 | `cutting_plan.py` | cutting plan header |
| `cutting_plan_batches` | 0 | `cutting_plan.py` | batch split. **Empty** |
| `cutting_plan_audit` | 4,611 | `cutting_plan.py` | cutting plan changes |

## OEE and shop floor

Captured at the operator terminal. Most of the logic is in `routes/quality_check.py`
despite the file name.

| Table | Rows | Owned by | Purpose |
|---|---|---|---|
| `oee_entries` | 1,618 | `oee.py`, `oee_persistence.py` | an OEE run: machine, operator, times, quantities |
| `oee_entry_losses` | 3,915 | `oee.py` | loss events against a run |
| `oee_entry_extra_processes` | 2 | `oee.py` | extra processes added mid-run |
| `oee_entry_audit_log` | 563 | `oee.py` | OEE entry edits |
| `oee_loss_types` | 27 | `oee.py` | loss type master |
| `oee_loss_settlements` | 5 | `oee.py` | loss settlement records |
| `oee_machines` | 30 | `quality_check.py` | machine master |
| `oee_operator_master` | 77 | `quality_check.py` | operator master |
| `oee_reference_master` | 53 | `oee_calculations.py` | reference cycle times, the OEE formula basis |
| `oee_run_processes` | 81 | `quality_check.py` | processes within a run |
| `oee_review_queue` | 3 | `oee.py` | entries flagged for review |
| `oee_zone_logins` | 5 | `auth.py` | shop-floor zone terminal logins |
| `operator_completion_log` | 1,075 | `quality_check.py` | operator completions |
| `oee_external_job_cards` | 21,357 | `quality_check.py` | job cards from outside the system, run on NMTG machines |

### Tool room

| Table | Rows | Owned by | Purpose |
|---|---|---|---|
| `oee_tool_master` | 549 | `quality_check.py` | tool master |
| `oee_tool_uid` | 8 | `quality_check.py` | individually tracked tool instances |
| `oee_tool_entries` | 33 | `quality_check.py` | tool usage against a run |
| `oee_tool_movements` | 25 | `quality_check.py` | tool issue and return |

## Quality

Smaller than the file size of `quality_check.py` suggests.

| Table | Rows | Owned by | Purpose |
|---|---|---|---|
| `quality_checks` | 9 | `quality_check.py` | quality check header |
| `quality_check_details` | 9 | `quality_check.py` | per-parameter results |
| `rework_log` | 0 | `quality_check.py` | rework events. **Empty** |
| `rework_process_days` | 0 | `quality_check.py` | process days added by rework. **Empty** |
| `revoke_log` | 0 | `quality_check.py` | stage revocations. **Empty** |
| `revoke_process_days` | 0 | `quality_check.py` | process days from revocation. **Empty** |
| `stage_qty_log` | 0 | `wip_split_qty.py` | stage quantity log. **Empty** |

## Dispatch and finished goods

The newest area, built out through October 2026.

| Table | Rows | Owned by | Purpose |
|---|---|---|---|
| `dispatch_planning_approvals` | 198 | `dispatch_planning.py` | approval records |
| `delivery_date_change_log` | 2 | `dispatch_planning.py` | delivery date changes |
| `dispatch_notification_reads` | 64 | `dispatch_planning.py` | who has read which notification |
| `dispatch_fg_stage_qty` | 8 | `dispatch_fg_stage_flow.py` | FG quantity by stage |
| `dispatch_fg_qty_movements` | 8 | `dispatch_fg_stage_flow.py` | FG quantity movements |
| `dispatch_fg_movement` | 9 | `dispatch_fg_stage_flow.py` | FG movement records |
| `dispatch_fg_operations` | 29 | `dispatch_fg_stage_flow.py` | FG operations |
| `dispatch_fg_event_history` | 68 | `dispatch_fg_journey.py` | FG event timeline |
| `so_pending_import` | 1,586 | `data_view.py` | imported pending SO data |
| `so_dispatched_import` | 4,756 | `data_view.py` | imported dispatched SO data |
| `dispatch_history_import` | 4,973 | `data_view.py` | imported dispatch history |

The three `*_import` tables are staging tables fed by Excel uploads from an external
ERP. They are not written by the application's own workflow.

## Users, permissions, audit

| Table | Rows | Owned by | Purpose |
|---|---|---|---|
| `users` | 30 | `auth.py`, `users.py` | accounts; passwords are Werkzeug scrypt hashes |
| `supervisors` | 5 | `job_cards.py` | supervisor list, predates `users.role` |
| `user_login_activity` | 963 | `auth.py` | login history, updated at most every 5 minutes per session |
| `audit_trail` | 22,811 | `data_view.py`, `audit_trail.py` | global change audit: `changed_by`, `changed_at` |
| `system_pages` | 19 | `page_rights.py` | the page registry that rights are granted against |
| `role_page_permissions` | 51 | `page_rights.py` | page access by role |
| `user_page_permissions` | 75 | `permission_utils.py` | page access by user |
| `user_page_overrides` | 10 | `page_rights.py` | per-user overrides |
| `user_field_permissions` | 186 | `permission_utils.py` | field-level view and edit rights |
| `supervisor_process_access` | 267 | `permission_utils.py` | which processes a supervisor may act on |

### Permission sprawl

Six tables plus a hardcoded Python dictionary (`auth_utils.PAGE_ACCESS`) all contribute
to one decision. Resolving "can user X do Y on page Z" currently means consulting all of
them, and they can disagree.

On top of that, `permission_utils.is_gaurang_special_identity()` grants full access to
`user_id` 5 or 33, or any user named `gaurang`, bypassing every table above. A person is
hardcoded into authorization logic.

Also note `user_field_permissions` and `user_page_permissions` are created at runtime by
`permission_utils.ensure_permission_tables()` via `CREATE TABLE IF NOT EXISTS`, so they
may not exist until a code path touches them.

---

## Tables that should not be in a production database

| Table | Rows | Why |
|---|---|---|
| `job_card_stage_qty_bak_20261007` | 175 | manual backup of `job_card_stage_qty` |
| `oee_retest_snapshot_entries_20260814` | 6 | dated test snapshot |
| `oee_retest_snapshot_losses_20260814` | 162 | dated test snapshot |

These are safe to drop once confirmed, but confirm first. Dump them before dropping.

## Empty tables

`upload_mapping_templates`, `cutting_plan_batches`, `rework_log`, `rework_process_days`,
`revoke_log`, `revoke_process_days`, `stage_qty_log`.

Zero rows means either an unused feature or a feature that was built and never adopted.
Each one needs a decision: implement, or drop. Determining which is part of the
dead-code pass.

---

## Notes for an ERPNext / Frappe mapping

Observations only, not a migration plan.

| JMS concept | Likely Frappe shape |
|---|---|
| `items` + `bom_links` + `item_processes` | Item, BOM, BOM Item, Operation |
| `process_master` | Routing and Operation |
| `job_cards` + `job_card_items` | Work Order and Work Order Item |
| `job_card_process_days` | Job Card, one per operation |
| `oee_entries` + `oee_entry_losses` | Job Card Time Log, plus a custom loss child table |
| `cutting_plans` | Stock Entry (Repack), or a custom DocType |
| `raw_material_stock_items` | Bin and Stock Ledger Entry |
| `quality_checks` + `quality_check_details` | Quality Inspection and Quality Inspection Reading |
| `audit_trail` | Version, Frappe tracks this natively |
| the six permission tables | Role, Role Permission, User Permission, Custom DocPerm |

Three things will not map cleanly and need design decisions:

1. **The `-C` child gate.** Parent cannot advance until children complete, with manual
   override. Frappe has no equivalent; it needs a custom validation hook.
2. **Field-level permissions per user.** `user_field_permissions` is per user, per page,
   per field. Frappe's permission model is per role, per DocType, with Property Setters
   for field-level control. The current model does not translate directly.
3. **`job_card_process_days` as a state machine.** 30,465 rows carrying `in_time`,
   `out_time`, `lead_date` and `end_date` per process per item. The closest Frappe
   analogue is Job Card, but the lead-date and remaining-days arithmetic is custom
   and lives in `data_view.py` and `dispatch_planning.py`.
