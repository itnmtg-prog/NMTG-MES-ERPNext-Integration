# NMTG Standard Table Framework V1.0

This is the mandatory LOCAL development procedure for every new or changed JMS business-data table. OEE Summary remains the visual reference. The shared implementation is:

- `static/css/erp-grid.css`
- `frontend/shared/NMTGStandardTable.vue`
- `frontend/shared/NMTGNativeTable.vue`
- `frontend/shared/useNMTGTable.js`
- `static/js/erp-lib.js`

## Start a module

1. Read `AGENTS.md` and inspect `frontend/shared/NMTGTableStarter.vue` plus the current shared component interface.
2. Use `NMTGStandardTable.vue` for a new table. Do not copy the component or CSS.
3. Define stable column keys, a genuinely unique `rowKey`, and a stable module-and-table-specific `preferenceKey` such as `dispatch:unallocated-so:v1`.
4. Choose one data mode deliberately:
   - `clientSide: true`: pass the complete data set; the component owns search, filters, sort, and pagination.
   - `clientSide: false`: the module owns data retrieval and must handle `sort`, `filter`, `page-change`, and `page-size-change` events.
5. Provide loading, empty, error, desktop, mobile, light, and dark behavior. Never add a serial-number column.
6. Put module-only styles in that module. Do not restyle `.erp-grid` globally.
7. Use `NMTGNativeTable.vue` only for an approved complex existing table whose calculations/actions cannot safely move. Register the exact file and approval reason in `config/table_compliance.json`.

Minimal parent usage:

```vue
<script setup>
import NMTGTableStarter from "../../shared/NMTGTableStarter.vue";
const columns = [
  { key: "job_card_no", label: "JC No", sortable: true, filterable: true },
  { key: "status", label: "Status", sortable: true, filterable: true }
];
</script>

<template>
  <NMTGTableStarter
    title="Example"
    :columns="columns"
    :rows="rows"
    row-key="id"
    preference-key="module:example:v1"
    client-side
  />
</template>
```

## CSS loading

`templates/base.html` centrally loads `erp-grid.css` after page CSS and before `theme.css`. Pages extending `base.html` must not load it again. A standalone business-table page must explicitly load `/static/css/erp-grid.css`. The checker verifies the common layout; standalone legacy/print pages remain frozen exceptions until separately approved for migration.

## Offline exports

The common layout loads locally hosted SheetJS 0.20.3 before `erp-lib.js`. Do not add CDN export libraries.

```js
ERP.export.excel({
  headers: ["JC No", "Status"],
  rows: records.map(row => [row.job_card_no, row.status]),
  widths: [16, 24],
  sheetName: "Job Cards",
  filename: "job-cards.xlsx"
});

ERP.export.pdf({
  title: "Job Cards",
  headers: ["JC No", "Status"],
  rows: records.map(row => [row.job_card_no, row.status]),
  filename: "job-cards.pdf"
});
```

Excel export neutralizes formula-leading strings. PDF export opens a self-contained print view and uses the browser's offline **Print / Save as PDF** function. Server-generated downloads may remain when business formatting or volume requires them; they must not introduce an internet dependency.

## Compliance

Run:

```powershell
python scripts/table_compliance.py
python scripts/table_compliance.py --json
```

The checker rejects unregistered raw tables, unregistered native adapters, standard tables missing `row-key` or `preference-key`, duplicate shared libraries, serial-number columns, online Excel/PDF dependencies, stale exceptions, and missing common CSS/SheetJS loading.

`frozen_legacy` is a baseline, not a reusable design approval. A new raw-table file fails. Adding a new raw table inside a frozen file is also prohibited by procedure and must be caught during review; migrate only with project-owner approval.

## Dependency-aware staged builds

Plan affected builds from changed files:

```powershell
python scripts/build_frontends.py --changed frontend/shared/NMTGStandardTable.vue
```

Build affected modules into LOCAL staging (never runtime assets):

```powershell
python scripts/build_frontends.py --changed frontend/shared/NMTGStandardTable.vue --build
```

Build one module or all modules into staging:

```powershell
python scripts/build_frontends.py --module data-view-vue --build
python scripts/build_frontends.py --all --build
```

The default output is `.local-build/frontend/<module>`. The tool refuses staging under `frontend/`, `static/`, or a path containing `SERVER`. It never publishes. Deployment requires a separate, explicit project-owner-approved procedure after LOCAL validation.

## Required validation record

For each table change, record:

- compliance checker result;
- staged build result for every affected module;
- sorting, filtering, resizing, reordering, visibility, preference persistence, pagination, count, loading, empty, and error checks;
- desktop/mobile and light/dark checks;
- authorized/unauthorized behavior;
- Excel export with network disabled and PDF print-view behavior;
- preserved totals, exports, calculations, permissions, and module actions;
- confirmation that SERVER, database, Department Workspace, and unrelated runtime bundles were not changed.

LOCAL approval is required before any separately authorized LIVE work.
