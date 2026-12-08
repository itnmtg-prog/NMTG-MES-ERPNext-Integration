# NMTG JMS - Mandatory Development Instructions

## 1. Official Table Design Standard

Framework: NMTG Standard Table Framework V1.0
Approved design reference: OEE Summary.

Every new business-data table must follow this framework.
Independent table designs require explicit project-owner approval.

## 2. Single Source of Truth

- static/css/erp-grid.css
- frontend/shared/NMTGStandardTable.vue
- frontend/shared/NMTGNativeTable.vue
- frontend/shared/useNMTGTable.js
- static/js/erp-lib.js

Reuse these files. Do not duplicate the shared table library.

## 3. New Vue Modules

Use NMTGStandardTable.vue for new business-data tables.
Define columns, rows, unique row keys and module-specific actions.
Provide a stable and unique preference key.
Inspect the current shared component interface before implementation.
Use the appropriate client-side or server-side data mode.
Connect sorting, filtering and pagination to the existing data source.

## 4. Existing Complex Tables

Use NMTGNativeTable.vue where an existing complex table
cannot safely be replaced with NMTGStandardTable.vue.

Preserve existing calculations, grouped rows, totals,
business rules, permissions and special actions.

Do not migrate existing modules without project-owner approval.

## 5. Mandatory Visual Standards

- IBM Plex Sans typography.
- OEE Summary table appearance.
- Centralized header and row styling.
- Consistent borders, spacing and alignment.
- Standard sorting and filter icons.
- Consistent table controls and pagination.
- Light and dark mode compatibility.
- Mobile responsive layout.
- No Sr. No. column.
- No unnecessary independent table CSS.

## 6. Standard Table Functionality

Use the shared functionality where applicable:

- Column sorting.
- Excel-style column filters.
- Column resizing and reordering.
- Column visibility controls.
- Saved column preferences.
- Sticky headers and scrolling.
- Pagination and record counts.
- Loading, empty and error states.

Preserve module-specific exports, totals and actions.
Do not assume that the shared component implements every business feature.

## 7. CSS Loading

Load erp-grid.css through the common JMS layout.
Standalone pages must explicitly include the shared stylesheet.
Do not duplicate the stylesheet unnecessarily.
Scope module-specific styling to the respective module.
Do not override the approved table design globally.

## 8. Existing Approved Implementations

Data View:
- frontend/data-view-vue/src/App.vue
- Reusable standard table component.

Dispatch Planning:
- frontend/dispatch-planning-vue/src/App.vue
- Native table adapter.
- Standard tables for Unallocated SOs and import previews.

Use these implementations as practical references.

Department Workspace is deferred.
Do not modify it as part of unrelated table standardization.

## 9. Shared Library Changes

Identify every dependent module before changing shared components.
Rebuild and test all affected frontend modules.
Do not assume compiled modules update automatically.

Respect module-specific Vite output directories.
Preserve existing runtime assets and rollback versions.
Do not blindly replace SERVER-specific bundles.
Keep unsupported LOCAL pilot functionality out of LIVE releases.

## 10. Development and Deployment Safety

Develop and test on LOCAL first.
Modify LIVE SERVER only with explicit approval.
Preserve existing backend contracts and permissions.
Do not modify production data for UI standardization.
Do not change database schema for UI-only work.
Do not perform Git operations without explicit approval.
Do not overwrite unrelated SERVER-specific fixes.

## 11. Definition of Done

A new or modified table is complete only after:

- Shared framework compliance is verified.
- Existing functionality is preserved.
- Authorized and unauthorized user behavior is verified.
- Desktop and mobile layouts are tested.
- Light and dark mode are tested.
- Sorting, filtering and column controls are verified.
- Affected frontend builds pass.
- LOCAL testing is approved before LIVE deployment.

## 12. Future Development Sessions

Read this file before implementing any JMS module.
The centralized table framework is mandatory.
Do not introduce a competing table design system.

Record any approved exception with its scope and reason.

## 13. Starter Template and Compliance Gate

- Start from `frontend/shared/NMTGTableStarter.vue` and the procedure in `docs/NMTG_TABLE_FRAMEWORK_V1.md`.
- Run `python scripts/table_compliance.py` for every table change.
- `config/table_compliance.json` is the reviewed baseline. `frozen_legacy` entries may be preserved but must not be copied or expanded with new raw tables.
- Register a new standard-table consumer in `approved_standard`.
- Register `NMTGNativeTable.vue` only after explicit project-owner approval, with the exact scope and reason.
- Department Workspace remains a protected, frozen exception and must stay untouched.

## 14. Centralized LOCAL Builds

- Use `python scripts/build_frontends.py --changed <paths>` to identify affected Vite modules.
- Add `--build` only for LOCAL staged builds. Default output is `.local-build/frontend`; it does not replace runtime assets.
- The build tool must never target `frontend/`, `static/`, a path containing `SERVER`, or LIVE assets.
- A shared component change requires successful staged builds of every detected consumer.
- Runtime CSS/JS and template changes require compliance and browser validation but no Vite rebuild unless a frontend source also changed.
- Publishing staged output is a separate deployment action and requires explicit approval.

## 15. Offline Export Standard

- `templates/base.html` loads local `static/vendor/sheetjs/0.20.3/xlsx.full.min.js` before `static/js/erp-lib.js`.
- New client Excel exports must call `ERP.export.excel(...)` and must work with network access disabled.
- New client PDF exports must call `ERP.export.pdf(...)`, which uses the offline browser Print / Save as PDF flow.
- Do not add CDN SheetJS, jsPDF, pdfMake, or other online export dependencies.
- Preserve approved server-generated exports when they are required for volume or business formatting.
- Export only authorized/visible data, neutralize spreadsheet formulas, use meaningful filenames/sheet names, and preserve current filters/sorting when applicable.

## 16. Mandatory Future Table Procedure

Before implementation: confirm business ownership, permissions, data mode, row identity, preference key, mobile columns, exports, totals, and special actions.

During implementation: reuse the shared component/CSS, keep backend contracts intact, scope module CSS, and do not introduce a serial-number column.

Before completion:

- Run the compliance checker.
- Run all affected staged frontend builds.
- Test sorting, filtering, column controls, persistence, pagination, counts, and loading/empty/error states.
- Test desktop/mobile, light/dark, authorized/unauthorized behavior, and offline Excel/PDF.
- Confirm totals, calculations, permissions, exports, and special actions are preserved.
- Record any approved exception in the compliance manifest and final report.

Stop at LOCAL verification. SERVER or LIVE work requires a new explicit approval.
