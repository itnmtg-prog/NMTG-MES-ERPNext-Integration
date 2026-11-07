# NMTG Production Process Management (JMS)

In-house job and production tracking system for **NMTG Mechtrans Techniques Pvt. Ltd.**
(gearboxes, backstops, shrink discs, locking assemblies).

It covers the life of a job card from sales order through BOM explosion, raw material
cutting, process routing, shop-floor OEE capture, quality gating, and dispatch. It is a
server-rendered Flask application with Vue 3 islands mounted into specific pages, backed
by a single MySQL database.

---

## At a glance

| | |
|---|---|
| HTTP routes | **297** (247 under `/api`, 50 page routes) |
| Route groups (blueprints) | 26 registered, from 40 modules in `routes/` |
| MySQL tables | ~78 in `jms_demo2` |
| Vue 3 applications | 10, built to `static/vue/` |
| Jinja templates | 51 |
| Source size | ~24 MB excluding `.git` |

---

## Stack

| Layer | Technology | Notes |
|---|---|---|
| Language | Python 3.14 | |
| Web framework | Flask 3.0.3 | owns 295 of 297 routes |
| ASGI layer | FastAPI 0.142 + `a2wsgi` | `asgi.py` mounts the whole Flask app inside FastAPI; migration in progress |
| Server (prod) | `waitress` (WSGI) or `uvicorn` (ASGI) | see `deploy/` |
| Database | MySQL 8.0, database `jms_demo2` | `mysql-connector-python`, raw SQL, no ORM |
| Templating | Jinja2 | 51 templates in `templates/` |
| Front end | Vue 3 + Vite + PrimeVue | 10 apps in `frontend/`, bundles in `static/vue/` |
| Charts | Chart.js, Frappe Charts | vendored in `static/vendor/` |
| Files | `openpyxl`, `xlrd`, `pandas`, `pypdf` | Excel upload/export, job card PDFs |
| Desktop shell | `pywebview` + PyInstaller | optional, `deploy/` |

There is **no ORM and no migration tool**. All SQL is hand-written inside the route
modules, and some tables are created at runtime by application code
(see `permission_utils.ensure_permission_tables`).

---

## Repository layout

```
demo2/
├─ app.py                  Flask app factory, loads .env, registers all blueprints
├─ asgi.py                 FastAPI entry point; mounts the Flask app, declares migrated routers
├─ db.py                   MySQL connection helper; loads .env itself so it works standalone
├─ auth_utils.py           login_required / page_required / api_required decorators, PAGE_ACCESS map
├─ permission_utils.py     field- and page-level permission checks
├─ cutting_size_utils.py   cutting size helpers
│
├─ routes/                 Flask blueprints (40 modules) - the bulk of the application
├─ routers/                FastAPI routers for endpoints already migrated off Flask
├─ templates/              Jinja2 templates (51)
├─ static/                 css, js, vendor libs, and built Vue bundles under static/vue/
├─ frontend/               Vue 3 + Vite sources (10 apps), built into static/vue/
│
├─ db/                     schema and bootstrap SQL  (INCOMPLETE - see Known gaps)
├─ scripts/                operational scripts (create_admin, find_review_files)
├─ deploy/                 server entry points, PyInstaller spec
├─ docs/                   this documentation, plus audit outputs under docs/audits/
└─ logs/                   runtime logs (gitignored)
```

---

## Module map

Route counts are live, taken from `app.url_map`. Sizes are the module on disk.

### Core production flow

| Module | Routes | URL prefix | Responsibility |
|---|---|---|---|
| `pages.py` (8 KB) | 18 | `/`, `/page1`…`/page5`, `-vue` variants | renders every page; the `pageN` names are historical |
| `job_cards.py` (229 KB) | 23 | `/api/job_card*`, `/api/advance-plan/*` | job card creation, bulk Excel upload with a review queue, advance plan SO allocation |
| `data_view.py` (206 KB) | 22 | `/api/data/*`, `/api/wip_summary`, `/api/dispatch/*` | all read models: WIP summary, planning sheet, process report, dashboards, audit trail |
| `process_master.py` (112 KB) | 19 | `/api/*` | process routing master, route drafts, tree export |
| `bom.py` (7 KB) | 3 | `/api/*` | BOM explosion over `bom_links` / `item_processes` |
| `cutting_plan.py` (133 KB) | 17 | `/cutting-plan`, `/api/*` | raw material cutting plans, batches, print views |
| `raw_material_shortage.py` (131 KB) | 7 | `/raw-material-shortage` | net shortage and material planning |
| `subcontracting_planning.py` (9 KB) | 2 | `/subcontracting-planning` | subcontractor planning |
| `department_planning.py` (9 KB) | 3 | `/department-planning` | department-level planning sheet |
| `advance_so_allocation.py` (21 KB) | 7 | `/advance-so-allocation` | advance sales order allocation |

### OEE and shop floor

| Module | Routes | URL prefix | Responsibility |
|---|---|---|---|
| `quality_check.py` (745 KB) | **80** | `/api/oee-machine/*`, `/api/oee-tool-list`, `/api/oee-external-jc` | **misleadingly named.** Despite the file name, this owns the operator terminal: machine runs, loss capture, operator master, tool room, external job cards. Quality checks are a small part of it. |
| `oee.py` (104 KB) | 12 | `/api/*`, `/oee-loss-settlement` | OEE entries, loss settlement |
| `oee_dashboard.py` (101 KB) | 5 | `/oee-dashboard`, `/api/*` | OEE dashboard aggregation |
| `oee_machine_summary.py` (92 KB) | 9 | `/oee-machine-summary`, `/api/*` | machine-wise OEE summary; its `*_core_v1` functions are shared with the FastAPI router |
| `oee_calculations.py` (6 KB) | helper | — | OEE formula profiles |
| `oee_persistence.py` (19 KB) | helper | — | OEE write path |

### Dispatch and finished goods

| Module | Routes | URL prefix | Responsibility |
|---|---|---|---|
| `dispatch_planning.py` (110 KB) | 17 | `/dispatch-planning`, `/api/*` | dispatch planning, stage quantities, delivery dates, approvals |
| `dispatch_fg_stage_flow.py` (72 KB) | 6 | `/api/*` | finished goods stage flow |
| `dispatch_fg_traceability.py` (25 KB) | 4 | `/api/*` | FG traceability |
| `dispatch_fg_journey.py` (23 KB) | 1 | `/api/*` | FG journey view |
| `dispatch_fg_search.py` (3 KB) | 1 | `/api/*` | FG search |
| `dispatch_department_queue.py` (10 KB) | 1 | `/api/*` | department dispatch queue |
| `dispatch_auto_approval.py` (19 KB) | helper | — | auto-approval rules |
| `dispatch_fg_gate.py` (16 KB) | helper | — | FG gating rules |
| `dispatch_fg_derived_status.py` (9 KB) | helper | — | derived FG status |
| `dispatch_fg_product_flow.py` (6 KB) | helper | — | product flow |
| `dispatch_workspace_access.py` (1 KB) | helper | — | workspace access check |

### Platform

| Module | Routes | URL prefix | Responsibility |
|---|---|---|---|
| `auth.py` (12 KB) | 2 | `/login`, `/logout` | session login, lockout, login activity |
| `users.py` (38 KB) | 13 | `/api/*` | user CRUD, roles, per-user permissions |
| `page_rights.py` (9 KB) | 7 | `/page-rights`, `/api/*` | page-level rights administration |
| `analytics.py` (46 KB) | 14 | `/api/*` | analytics endpoints for the Vue analytics app |
| `audit_trail.py` (2 KB) | 2 | `/api/*` | audit trail reads |
| `system_backup.py` (2 KB) | 1 | `/api/*` | triggers a system backup |
| `smart_upload.py` (8 KB) | helper | — | generic upload mapping |
| `wip_split_qty.py` (14 KB) | helper | — | WIP quantity splitting |

**14 of the 40 modules in `routes/` are not registered as blueprints.** Most are helpers
imported by registered modules. Whether any are genuinely unreachable has not yet been
established; that is the first task of the dead-code pass.

---

## Front end

Ten Vue 3 + Vite applications under `frontend/`, each built into `static/vue/<name>/`
and mounted by a `*_vue.html` template. The non-Vue pages are plain Jinja plus
hand-written JS in `static/js/`.

| Vue app | Mounted by |
|---|---|
| `page1-vue` | `templates/page1_vue.html` |
| `data-view-vue` | `templates/page2_vue.html` |
| `traceability-vue` | `templates/page3_vue.html` |
| `process-master-vue` | `templates/page4_vue.html` |
| `analytics-vue` | analytics page |
| `oee-machine-operator-vue` | `templates/oee_machine_operator_vue.html` |
| `oee-summary-vue` | `templates/oee_machine_summary_vue.html` |
| `raw-material-shortage-vue` | `templates/raw_material_shortage_vue.html` |
| `dispatch-planning-vue` | `templates/dispatch_planning_vue.html` |
| `advance-so-vue` | `templates/advance_so_allocation_vue.html` |

Some of the largest hand-written assets are not Vue at all:
`static/js/oee_machine_operator.js` is 860 KB, `static/js/page3.js` is 344 KB,
`static/js/cutting_plan.js` is 309 KB.

---

## Authorization model

Three layers, which do not fully agree with each other:

1. **Static role map** in `auth_utils.PAGE_ACCESS` — hardcoded `{page: {role: "full"|"read"}}`
   for roles `admin`, `plant_head`, `supervisor`, `operator`.
2. **Database page rights** — `user_page_permissions`, `role_page_permissions`,
   `user_page_overrides`, `system_pages`.
3. **Database field rights** — `user_field_permissions`, plus
   `supervisor_process_access` for per-process access.

Decorators: `@login_required`, `@page_required(page)`, `@api_required(page, modes)`.

> **A named user is hardcoded into the permission layer.**
> `permission_utils.is_gaurang_special_identity()` grants full access to `user_id` 5 or 33,
> or any user named `gaurang`, across six pages, bypassing both database layers. This is a
> person, not a role, embedded in authorization logic. It must become a real permission
> record before any migration or audit.

---

## Flask to FastAPI migration

`asgi.py` is the real entry point for the ASGI path. FastAPI owns the routers declared
above the mount; everything else falls through to the Flask app mounted at `/`.

Migrated so far:

- `routers/_probe.py` — health probe
- `routers/oee_summary.py` — `/api/oee-machine-summary/filters` and `/flat`

The migrated router calls the **same** `*_core_v1` functions as the Flask blueprint
(`routes/oee_machine_summary.py`), so there is one copy of the SQL. `jms_ctx` carries the
Flask session dict and query string into those helpers. On startup, `asgi.py` prints which
half owns which URL.

Follow that pattern for further migration. The Flask mount must stay last in `asgi.py`;
a mount at `/` swallows anything declared after it.

---

## Known gaps

Recorded honestly so they are not discovered the hard way.

1. **`db/` cannot recreate the database.** The three SQL files define 12 tables. The live
   database has ~78. There is no migration history and no full schema dump in the repo.
   A new developer cannot stand up a working instance from this repository alone.
2. **A named user is hardcoded in authorization.** See above.
3. **`routes/quality_check.py` is 745 KB and misnamed.** It holds 80 routes, mostly the
   OEE operator terminal rather than quality checks.
4. **Five overlapping permission tables** plus a hardcoded Python role map. The effective
   permission for a given user and page requires reading all of them.
5. **Dev and production run different dependency versions.** See the drift note at the
   bottom of `requirements.txt`. The `mysql-connector-python` 8 to 9 gap matters because
   `db.py` hardcodes `auth_plugin="mysql_native_password"`.
6. **No tests.** No test suite, no fixtures, no CI.
7. **Backup artefacts inside the live database**: `job_card_stage_qty_bak_20261007`,
   `oee_retest_snapshot_entries_20260814`, `oee_retest_snapshot_losses_20260814`.
8. **Page naming is historical.** `page1` through `page5` are real production pages with
   real meanings that the names do not convey. See the module map.

---

## Documentation

| File | Contents |
|---|---|
| `docs/SETUP.md` | prerequisites, environment variables, database bootstrap, how to run, Vue builds |
| `docs/DATA_MODEL.md` | every table grouped by domain, with row counts and which module owns it |
| `docs/audits/` | earlier UI/UX and BOM UOM audit outputs |
| `docs/HANDOFF.md` | historical session handoff note; superseded by this README |
