# Demo2 to Next.js Migration Audit

Audit date: 2026-06-02  
Existing project: `D:\Het\demo2`  
Requested new frontend project: `D:\Het\demo3_next`

This audit was prepared before creating or modifying the Next.js project. No conversion work has started yet.

## A. Existing Project Structure

Important files and folders:

- `app.py`: Flask entry point. Registers all route blueprints and runs the backend on port `5000`.
- `db.py`: MySQL connection helper for database `jms_demo2`.
- `routes/`: Flask route modules for pages, job cards, process master, quality checks, analytics, data view, and audit trail.
- `templates/`: Jinja HTML pages currently rendered by Flask.
- `static/css/`: Shared and page-specific CSS.
- `static/js/`: Shared and page-specific browser JavaScript.
- `static/img/`: NMTG logo/image assets.
- `db_setup.sql`: Creates the database and main tables.
- `db_process_days.sql`: Adds process-day tracking and sample data.
- `load_data.py`: Imports planning/process master Excel data into MySQL.
- `fix_db_columns.py`: Adds `part`, `dia`, and `length` columns to `job_card_items`.
- `update_process_days_schema.py`: Adds `in_time`, `out_time`, and `actual_days` to `job_card_process_days`.
- `verify_jc_108999.py`, `verify_jc_109002.py`: Debug scripts for specific job cards.
- `page3_current.zip`: Backup/archive containing `page3.html`, `page3.css`, and `page3.js`.
- `__pycache__/` and `routes/__pycache__/`: Generated Python cache files. These should not be migrated.
- `.claude/`: Local tooling/config directory. This should not be part of the app migration.

Complete app file groups:

```text
app.py
db.py
db_setup.sql
db_process_days.sql
load_data.py
fix_db_columns.py
update_process_days_schema.py
verify_jc_108999.py
verify_jc_109002.py
page3_current.zip

routes/
  __init__.py
  pages.py
  job_cards.py
  process_master.py
  quality_check.py
  analytics.py
  data_view.py
  audit_trail.py

templates/
  base.html
  page1.html
  page2.html
  page3.html
  page4.html
  page5.html

static/
  css/
    base.css
    page1.css
    page2.css
    page3.css
    page4.css
    page5.css
  js/
    base.js
    page1.js
    page2.js
    page3.js
    page4.js
    page5.js
  img/
    NMTGIndia_logo.svg
    nmtg_logo.svg
    nmtg_logo_color_back.svg
    nmtg_logo_color_back.jpg
```

## B. Frontend Audit

### HTML Templates

- `templates/base.html`: Shared layout, navbar, logo area, toast container, global CSS/JS includes.
- `templates/page1.html`: Job Card Entry / PPC page.
- `templates/page2.html`: Process Master page.
- `templates/page3.html`: Traceability / quality check page.
- `templates/page4.html`: Analytics dashboard.
- `templates/page5.html`: Data View page with tabs, filters, sorting, and export buttons.

### CSS Files

- `static/css/base.css`: Shared design tokens, navbar styling, toast styling.
- `static/css/page1.css`: PPC job card form, autocomplete, process date grid.
- `static/css/page2.css`: Process Master table, stats, modals, process checkboxes, drag cards.
- `static/css/page3.css`: Traceability search, job card cards, process pills, WIP status, quality form, modal.
- `static/css/page4.css`: Analytics cards and chart layout.
- `static/css/page5.css`: Data View tabs, toolbar, filters, sticky table, exports, process report cards.

The CSS repeats `:root`, `body`, and navbar rules in several page files. In Next.js, shared tokens and navbar styles should be centralized in `app/globals.css`.

### JavaScript Files

- `static/js/base.js`
  - Provides global `showToast(msg, type)`.

- `static/js/page1.js`
  - Loads item names from `/api/items`.
  - Handles item autocomplete.
  - Auto-fills material and process lead-date inputs.
  - Validates job card number, item name, and quantity.
  - Builds `process_days`.
  - Saves job card through `POST /api/job_card`.
  - Resets form and defaults SO/job card dates to today.

- `static/js/page2.js`
  - Loads process names from `/api/process_names`.
  - Loads Process Master records from `/api/process_master`.
  - Renders Process Master table and stats.
  - Filters table by item/material.
  - Opens/closes add/edit modals.
  - Saves, updates, and deletes Process Master records.
  - Supports checkbox-based process selection.
  - Supports drag reorder for edit process list.

- `static/js/page3.js`
  - Fetches job card details from `/api/quality_check/fetch/<job_card_no>`.
  - Renders job card header and item sections.
  - Renders color-coded process pills.
  - Opens confirmation modal for WIP stage changes.
  - Updates WIP via `POST /api/wip/update`.
  - Submits quality checks via `POST /api/quality_check`.
  - Uses `sessionStorage.prefillJC` for navigation from Process Report.

- `static/js/page4.js`
  - Uses Chart.js.
  - Fetches summary, item quality, supervisor performance, daily checks, and WIP distribution.
  - Renders doughnut, bar, and line charts.

- `static/js/page5.js`
  - Defines Data View tab configuration.
  - Loads data from multiple API endpoints.
  - Renders dynamic table headers and bodies.
  - Supports global search, per-column filters, date range filters, status dropdown filters, and sorting.
  - Exports filtered data as CSV, Excel, and PDF.
  - Renders Process Report cards.
  - Exports Process Report to Excel.
  - Navigates to Traceability page with `sessionStorage.prefillJC`.

### UI Parts to Become React Components

- Shared layout and navbar.
- Toast notification.
- PPC job card form.
- Item autocomplete.
- Process lead-date grid.
- Process Master stats cards.
- Process Master data table.
- Add/edit item modals.
- Process checkbox selector.
- Drag-reorder process list.
- Traceability job card search.
- Job card info bar.
- Traceability item cards.
- Process stage pills.
- Stage confirmation modal.
- Supervisor selector.
- Quality result controls.
- Analytics stat cards.
- Chart components.
- Data View tab bar.
- Filterable/sortable data table.
- Export controls.
- Process Report cards.

### External Frontend Dependencies

Current frontend uses CDN scripts:

- Google Fonts: IBM Plex Sans.
- Chart.js on `page4.html`.
- SheetJS/XLSX on `page5.html`.
- jsPDF on `page5.html`.
- jsPDF AutoTable on `page5.html`.

In Next.js, these should become npm dependencies:

- `chart.js`
- `react-chartjs-2`
- `xlsx`
- `jspdf`
- `jspdf-autotable`

## C. Backend Audit

### Framework

The backend uses Flask with `flask_cors.CORS(app)` enabled.

Database access uses `mysql.connector` through `db.py`.

### Page Routes

These currently render Jinja templates:

- `GET /`
- `GET /page2`
- `GET /page3`
- `GET /page4`
- `GET /page5`

After migration, these routes should no longer be needed for the frontend, except temporarily during transition.

### API Routes

Job cards:

- `GET /api/items`
- `GET /api/process_names`
- `GET /api/supervisors`
- `POST /api/job_card`
- `GET /api/job_cards`

Process master:

- `GET /api/process_master`
- `POST /api/process_master`
- `PUT /api/process_master/<id>`
- `DELETE /api/process_master/<id>`

Quality / Traceability:

- `GET /api/quality_check/fetch/<job_card_no>`
- `POST /api/wip/update`
- `POST /api/quality_check`
- `GET /api/quality_check/history/<job_card_no>`

Analytics:

- `GET /api/analytics/summary`
- `GET /api/analytics/wip_distribution`
- `GET /api/analytics/quality_by_item`
- `GET /api/analytics/supervisor_performance`
- `GET /api/analytics/daily_checks`

Data View:

- `GET /api/data/job_cards`
- `GET /api/data/quality_checks`
- `GET /api/data/process_report`
- `GET /api/data/process_timeline`

Audit trail:

- `GET /api/audit_trail`
- `GET /api/audit_trail/<job_card_no>`

### Database Usage

Database: `jms_demo2`

Main tables:

- `process_master`
- `supervisors`
- `job_cards`
- `job_card_items`
- `quality_checks`
- `quality_check_details`
- `audit_trail`
- `job_card_process_days`

### File Upload / Download

No active Flask upload/download API endpoint was found.

Excel import exists in `load_data.py`, but it is a utility script, not a live web endpoint.

Frontend exports are generated in the browser.

### Excel / PDF Logic

- Excel import backend utility: `load_data.py`, using `pandas.read_excel`.
- Excel export frontend: SheetJS/XLSX in `page5.js`.
- PDF export frontend: jsPDF and AutoTable in `page5.js`.

## D. Data Flow Audit

### Job Card Entry

1. Page 1 loads item master data from `GET /api/items`.
2. User searches an item with client-side autocomplete.
3. Selected item fills material and process lead-date fields.
4. User submits job card to `POST /api/job_card`.
5. Backend inserts into:
   - `job_cards`
   - `job_card_items`
   - `job_card_process_days`

### Job Card Number Search / Fetch

1. Page 3 accepts a job card number.
2. Frontend calls `GET /api/quality_check/fetch/<job_card_no>`.
3. Backend fetches:
   - job card header
   - job card items
   - process master data
   - process timeline data
   - supervisors
4. Frontend renders job card info, item cards, WIP status, process pills, quality result fields, and supervisor dropdown.

### Process Steps

Process steps come mainly from `process_master.p1` through `process_master.p8`.

The backend also cross-references `job_card_process_days`.

`quality_check.py` contains fuzzy process matching for variations such as:

- `R/Turning`
- `Rough Turning`
- `RT`

### Dynamic Process Rows

- Page 1 dynamically renders lead-date fields for selected item processes.
- Page 3 dynamically renders process pills for each item.
- Page 5 dynamically renders process report cards and process columns.

### Save / Submit

- Page 1 saves job cards through `POST /api/job_card`.
- Page 3 updates WIP through `POST /api/wip/update`.
- Page 3 saves quality checks through `POST /api/quality_check`.
- Page 2 saves Process Master entries through `POST /api/process_master`.
- Page 2 updates Process Master entries through `PUT /api/process_master/<id>`.
- Page 2 deletes Process Master entries through `DELETE /api/process_master/<id>`.

### Export

Page 5 exports currently filtered frontend rows:

- CSV: custom Blob download.
- Excel: SheetJS/XLSX.
- PDF: jsPDF and AutoTable.
- Process Report Excel: SheetJS/XLSX.

## E. Migration Plan

### Recommended Next.js Structure

```text
demo3_next/
  app/
    layout.jsx
    page.jsx
    process-master/
      page.jsx
    traceability/
      page.jsx
    analytics/
      page.jsx
    data-view/
      page.jsx
    globals.css
  components/
    Navbar.jsx
    Toast.jsx
    Modal.jsx
    DataTable.jsx
    ExportButtons.jsx
    ProcessPills.jsx
    JobCardForm.jsx
    ProcessMasterForm.jsx
    ProcessReportCards.jsx
  lib/
    api.js
    exports.js
    constants.js
  public/
    img/
      NMTGIndia_logo.svg
      nmtg_logo.svg
      nmtg_logo_color_back.svg
      nmtg_logo_color_back.jpg
```

### Page Mapping

- `templates/page1.html` -> `app/page.jsx`
- `templates/page2.html` -> `app/process-master/page.jsx`
- `templates/page3.html` -> `app/traceability/page.jsx`
- `templates/page4.html` -> `app/analytics/page.jsx`
- `templates/page5.html` -> `app/data-view/page.jsx`
- `templates/base.html` -> `app/layout.jsx`, `components/Navbar.jsx`, `components/Toast.jsx`

### Python Backend Recommendation

Keep Flask backend separate and API-based.

Initial migration can keep backend in `D:\Het\demo2`.

Later backend can optionally be reorganized:

```text
backend/
  app.py
  db.py
  routes/
  services/
  scripts/
```

### API Calling from Next.js

Use an environment variable:

```text
NEXT_PUBLIC_API_BASE_URL=http://localhost:5000
```

Create a helper:

```js
const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:5000";
```

All frontend calls should use the Flask base URL, because relative paths like `/api/items` would point to Next.js instead of Flask.

### CSS Conversion

- Move shared CSS variables, body styles, navbar styles, and toast styles into `app/globals.css`.
- Preserve existing class names during first migration to reduce risk.
- Convert inline style attributes only where React requires object syntax or where component extraction makes cleanup natural.
- Replace inline HTML handlers with React event props.

### Excel / PDF Export After Migration

Recommended first version:

- Keep export generation in browser.
- Replace CDN globals with imports from npm packages:
  - `xlsx`
  - `jspdf`
  - `jspdf-autotable`

Possible future version:

- Move official report generation to Flask endpoints if server-controlled formatting, auditability, or file storage is required.

## F. Risk / Issue Report

Risks and issues found:

- Many inline event handlers must become React event handlers.
- Current JavaScript depends on global variables and global functions.
- Current API URLs are relative, such as `/api/items`; Next.js needs Flask base URL.
- Backend page rendering and API responsibilities are mixed.
- MySQL credentials are hardcoded in `db.py`.
- Excel file paths are hardcoded in `load_data.py`:
  - `D:\Het\Planning sheet 26-27-work for it-2.xlsx`
  - `D:\Het\Master_Output.xlsx`
- Several files show garbled Gujarati/comment text, likely from encoding issues.
- Page CSS duplicates shared tokens and navbar styling.
- CSS uses `:has()`, which may be a browser compatibility concern.
- Page 5 has tab configuration for `pm` and `at`, but visible tabs only include `jc`, `qc`, `pt`, and `pr`.
- `renderProcessTimeline()` exists in `page3.js`, but does not appear to be inserted in the rendered item HTML.
- `page3_current.zip` is an archive/backup and should not be part of the Next.js app.
- `__pycache__` files should not be copied.
- No `requirements.txt` was found for Python dependencies.
- No frontend package file currently exists.
- No auth/session flow was found.
- Browser-side export depends on external CDN globals in the current app.
- `db_process_days.sql` uses `ADD COLUMN IF NOT EXISTS`, which may not work on some older MySQL versions.

## G. Final Conversion Strategy

Recommended execution:

1. Confirm the audit and migration scope.
2. Create `D:\Het\demo3_next`.
3. Scaffold a Next.js frontend-only project.
4. Copy image assets into `public/img`.
5. Add `NEXT_PUBLIC_API_BASE_URL`.
6. Build shared layout, navbar, and toast provider.
7. Migrate Page 1 PPC / Job Card Entry.
8. Migrate Page 2 Process Master.
9. Migrate Page 3 Traceability and WIP update flow.
10. Migrate Page 4 Analytics using React Chart.js integration.
11. Migrate Page 5 Data View, filters, sorting, exports, and process report.
12. Replace CDN libraries with npm packages.
13. Test all pages against Flask running on port `5000`.
14. Verify every existing API flow still works.
15. Optionally remove Flask template-rendering routes after the Next.js frontend is verified.

## Confirmation Needed

The audit is complete. The next step is to create the separate Next.js project at:

```text
D:\Het\demo3_next
```

No migration files should be created until confirmation is given.
