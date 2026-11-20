# Attendance inside JMS

The attendance module uses the **existing JMS login and MySQL connection**. Its page is `/attendance` and its API is under `/attendance/api/`. It does not run a second Python web server, create separate login accounts, or use the standalone attendance application's SQLite database.

The Flask blueprint is registered by `app.py`. When JMS runs through `asgi.py`, attendance is served by the existing Flask application mounted inside FastAPI. Keep that fallback mount last; no separate FastAPI attendance router or service is required.

This guide describes installing and operating the prepared integration. It does not imply that the changes have been deployed to a production server.

## Before installation

Use an existing, working JMS installation and its normal Python environment. The setup command reads the same database configuration through `db.py`, including the existing environment variables or local `.env` file. Preserve that configuration; do not replace production credentials with example values.

**Page Rights must already be operational.** The setup preflight checks the existing `system_pages`, `role_page_permissions`, and `user_page_overrides` tables, their runtime-required columns and unique keys, and the `users` fields needed at runtime: `id`, `username`, `full_name`, `role`, and `is_active`. This includes `user_page_overrides.note`, which the existing Page Rights save operation writes. It also checks for another page already using the attendance key, endpoint, or path. The repository's top-level `schema.sql` alone does not create a complete JMS database or its Page Rights system.

Take a current backup of the JMS database using your established database backup procedure before applying installation changes. Test against a staging copy of the actual production MySQL environment first.

### Keep private inputs outside the source checkout

The repository contains code and synthetic tests. It must not contain employee names, live attendance exports, passwords, or a copied production database.

The separately supplied `private_roster` folder must contain:

| File | Purpose |
|---|---|
| `people.json` | Current active roster, including stable application IDs |
| `archived_people.json` | Retained identities omitted from the current roster |
| `roster_metadata.json` | Roster version, source filename, sheet, and active/archive counts |

Put this folder outside the JMS checkout. Keep any JSON attendance backup outside the checkout as well. The setup command rejects input paths inside the source checkout, even if a local ignore rule would otherwise hide them from Git.

The Windows paths below are examples. Substitute the locations you chose, and run commands from the JMS project folder using its normal Python environment.

## Install without existing attendance history

Use this route only when there is no attendance history to transfer. The initial roster is populated, but no daily attendance is invented.

Open PowerShell:

```powershell
Set-Location "C:\JMS"
$attendanceRoster = "C:\JMSPrivate\private_roster"

python scripts\attendance_setup.py --roster-dir "$attendanceRoster" --check
```

Review the reported tables to create, roster version, counts, and page-registration action. `--check` is read-only and is also the default when neither mode is supplied. A preflight error must be resolved before proceeding.

Apply the same reviewed input:

```powershell
python scripts\attendance_setup.py --roster-dir "$attendanceRoster" --apply
```

This creates only the five attendance tables, applies the roster revision, and registers the Attendance page in the Workforce group. **It grants access to no user and no role.** Restart the existing JMS service after installing the changed application code, then grant access as described below.

## First install with existing attendance history

If the standalone attendance application or hosted attendance page already contains records, use its **Download backup** action to obtain an `attendance-register-v1` JSON backup. A CSV export is not a complete migration backup because it does not preserve all day revisions and audit history.

Choose this route **before running any roster-only `--apply`**. Backup import requires all five attendance tables to be empty. The command deliberately refuses to overwrite an already seeded or used attendance module.

Include the backup in **both** the check and the apply command:

```powershell
Set-Location "C:\JMS"
$attendanceRoster = "C:\JMSPrivate\private_roster"
$attendanceBackup = "C:\JMSPrivate\attendance-backup.json"

python scripts\attendance_setup.py --roster-dir "$attendanceRoster" --backup "$attendanceBackup" --check
```

After reviewing that exact combination of roster and backup:

```powershell
python scripts\attendance_setup.py --roster-dir "$attendanceRoster" --backup "$attendanceBackup" --apply
```

The import validates and preserves people, saved attendance, date revisions, and audit history. Older version-1 backups without active flags or roster revisions are supported. A newer bundled roster revision is then applied once, retaining omitted identities as archived. A backup that already records that roster revision retains its later manual roster changes.

If the command reports nonempty attendance tables, stop and review the migration state. Do not delete, truncate, or replace tables to force the import. There is no automatic merge into an already populated attendance module.

The old standalone/hosted database and the JMS database do not synchronize. For the final cutover, stop attendance edits in the old application, export the final backup, and use that export for the reviewed production import. Continue entry in JMS after cutover.

## Grant attendance to selected JMS users

Attendance starts **denied by default**, including for administrators and Plant Head accounts. Having another JMS role, a legacy special identity, or a role-level attendance permission does not grant attendance access.

An active JMS administrator manages the selected accounts through the existing interface:

1. Open **Page Rights**.
2. Select **By User**.
3. Choose the intended existing JMS account.
4. Enable **Attendance** and save that user's rights.
5. Repeat only for the other accounts that should have attendance access.

Attendance is a per-user permission; do not grant it under **By Role**. To revoke access, remove Attendance from that user's selection and save. Other JMS pages retain their existing role/override behavior.

The server checks the current database account, active flag, page status, and explicit user grant on every attendance request, including CSV and backup downloads. Hiding or showing a sidebar link is not the access-control boundary. Deactivating the account or revoking its attendance grant blocks subsequent requests even if a browser still has an older JMS session.

| Account state | Attendance behavior |
|---|---|
| No explicit attendance grant | Page and attendance API denied |
| Selected active user whose current role is not `plant_head` | Can view and enter/correct attendance |
| Selected active user whose current database role is `plant_head` | Read-only access to records, reports, history, and downloads |
| Inactive user or inactive attendance page | Access denied |

Plant Head read-only behavior is enforced on the server using the **current database role**, not just the role value stored in an old session. It cannot be bypassed by manually calling the save API.

## Daily use

Open **Attendance** from the JMS navigation. The initial attendance date uses India time. Select another date when entering or correcting a different day's records.

- Select **Present** or **Absent** for each person. These choices are mutually exclusive.
- People with no saved entry remain **Unmarked**. Unmarked is never automatically counted as Absent.
- For Present people, record overtime and short leave independently. Both may be present on the same date and remain separate database values.
- The available duration amounts are **30 minutes, 45 minutes, 60 minutes, 1.5 hours, 2, 3, 4, 5, and 6 hours**, plus None. Overtime is shown with `+`; short leave with `−`. Both are stored as positive integer minutes in their own columns.
- Absent and cleared entries have zero overtime and zero short leave. A note is optional for a marked entry, up to 300 characters.
- Bulk Present applies only to the filtered, currently unmarked people. Review the displayed count before using it.
- **Save attendance** saves all changed rows, including edits on another page or hidden by a filter. The save is atomic: records, day revision, and audit changes succeed together or roll back together.

If another session saved the same date first, the server returns a revision conflict rather than overwriting that session. Your unsaved edits remain in the page. Download the draft if needed, reload the saved records, review the differences, and reapply the intended changes. Do not force a revision value or bypass the check with direct database updates.

If the JMS session expires or access changes while the page is open, refresh or sign in again as directed. A stale page does not retain permission to save.

## Reports, archived people, and audit

Reports cover an inclusive range of up to 366 **calendar days**. They show Present, Absent, and Unmarked person-days, plus separate overtime and short-leave totals. No work schedule, holiday classification, employment start date, standard shift length, or payroll calculation is inferred.

The default view contains the current active roster. **Include archived people** adds retained archived identities and their history. Archived people are excluded from daily entry and cannot receive new attendance through the normal save API. The active/archive status is a roster state, not a JMS login permission.

Stable person IDs are retained across source updates; do not regenerate or renumber them. Applying a roster revision archives omitted identities rather than deleting their attendance. Repeating setup with an already applied revision does not reapply that roster or undo later manual changes.

Select a person in Reports to inspect daily history. CSV downloads contain saved records, and the report's archive scope is preserved. The final CSV column identifies Active or Archived roster status.

The change log records before/after values. New JMS saves also retain the authenticated user's display identity and immutable JMS user ID. Imported legacy audit entries keep their original actor text and may have no JMS user ID. Save timestamps use UTC ISO values; the page displays times for its India-time workflow.

## Database ownership and backups

Only these five new tables store attendance data:

| Table | Purpose |
|---|---|
| `attendance_people` | Stable roster identities and active/archive flags |
| `attendance_days` | Date revision and last-save metadata |
| `attendance_records` | One attendance record per person per date |
| `attendance_audit` | Before/after values and actor identity |
| `attendance_roster_revisions` | Applied source-roster versions |

Setup also registers the single `system_pages` row for Attendance. It does not replace existing JMS employee tables, audit tables, role grants, or user grants. Schema creation and roster import happen only through explicit maintenance, never during page requests.

**Download backup** exports all attendance dates, all retained people, active flags, day revisions, audit entries, and roster revisions in the portable JSON format. It includes archived history regardless of the currently displayed report filters. Save current edits before downloading it.

Keep normal MySQL backups as well. The attendance JSON backup is a module transfer/recovery format; it does not back up JMS users, permissions, other modules, uploaded files, or configuration. Browser restore is not provided. The setup import accepts a valid backup only when the attendance tables are empty.

MySQL schema statements commit separately from the later data transaction. A schema error can leave empty attendance tables. Resolve the reported cause and rerun preflight; do not drop unrelated tables or assume the entire schema installation was automatically rolled back.

## Cutover and rollback

Use the existing JMS deployment procedure for code and service restarts. Preserve the live `.env`, database, uploads/media, and other runtime files. Do not overlay a development directory or an old database dump onto the running installation.

For cutover, retain the previous code release and database backup, complete the final attendance import if required, restart JMS, and verify access with both a selected and an unselected account. Verify that a selected Plant Head can read but cannot save. Check a known saved date and its exported report before continuing normal entry.

If rollback is required, first remove attendance access or deactivate its page through the administrative maintenance process so users cannot keep writing or follow an unavailable page. Preserve a current attendance JSON backup and the live database, then restore the prior **application code** through the normal release process. Keep the attendance tables and their data; code rollback does not require dropping them or restoring an older whole-JMS database over newer records.

Do not switch back to a stale standalone attendance database if JMS has accepted new entries. Preserve those entries and plan their transfer before resuming another system. This integration does not provide two-way synchronization.

## Frontend builds and verification

The prebuilt Vue assets are committed under `static/vue/attendance/`. Normal installation does not require Node.js or an npm build. The source is under `frontend/attendance-vue/`; rebuild only when editing that frontend:

```powershell
Set-Location "C:\JMS\frontend\attendance-vue"
npm ci
npm test
npm run build
```

The build includes TypeScript checking and writes the assets used by the JMS attendance template. Keep the source and rebuilt assets together in the same code change.

Run Python tests from the JMS project folder using a test environment with pytest and the existing application dependencies:

```powershell
Set-Location "C:\JMS"
python -m pytest tests -q
```

Real database tests are opt-in. Point `ATTENDANCE_MYSQL_TEST_CONFIG` at a **disposable test server**, not production. Supply a JSON object accepted by `mysql.connector`, with the test host, port, user, and password. For example, after replacing the placeholders with disposable-test settings:

```powershell
$env:ATTENDANCE_MYSQL_TEST_CONFIG = '{"host":"127.0.0.1","port":3307,"user":"test_runner","password":"TEST_ONLY_PASSWORD"}'
python -m pytest tests -q
Remove-Item Env:\ATTENDANCE_MYSQL_TEST_CONFIG
```

These tests create and drop their own UUID-named test databases and need the corresponding privileges on that disposable server. They use synthetic people and permissions. They exercise access denial, selected-user grants, Plant Head restrictions, atomic saves, concurrent revisions, archived history, backup import, and setup preservation of existing rights.

The isolated database suite has been run on **MariaDB 11.8.6**. That is useful compatibility evidence, not a production MySQL deployment test. Before production release, run preflight and the relevant workflows against a staging copy using the actual MySQL 8 version, SQL mode, character set/collation, permissions, and JMS runtime configuration.
