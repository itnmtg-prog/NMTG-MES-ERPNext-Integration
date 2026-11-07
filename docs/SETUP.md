# Setup

How to get NMTG JMS running from a clean checkout.

> **Read this first.** The `db/` folder cannot recreate the database. See
> [Database](#2-database) below. You need a dump from a running instance.

---

## 1. Prerequisites

| | Version used | Notes |
|---|---|---|
| Python | 3.14 | 3.12 or newer should work; nothing requires 3.14 specifically |
| MySQL | 8.0 | database name `jms_demo2` |
| Node.js | 18+ | only needed to rebuild the Vue apps |

```powershell
python --version
mysql --version
node --version
```

### Python packages

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

`requirements-desktop.txt` is optional and only needed to build the PyInstaller desktop
shell. Nothing in the web application imports it.

Note the version drift block at the bottom of `requirements.txt`. The dev machine and the
production server have been running different versions of Flask, Werkzeug and
`mysql-connector-python`. The connector gap matters: versions 8 and 9 differ in
authentication plugin handling and `db.py` hardcodes
`auth_plugin="mysql_native_password"`. If connection fails with an auth plugin error,
that line is the first place to look.

---

## 2. Database

### What is in the repository

`db/` contains three SQL files defining **12 tables**:

| File | Tables |
|---|---|
| `db/schema.sql` | `processes`, `items`, `bom_links`, `item_processes` |
| `db/db_setup.sql` | `process_master`, `supervisors`, `job_cards`, `job_card_items`, `quality_checks`, `quality_check_details`, `audit_trail` |
| `db/db_process_days.sql` | `job_card_process_days` |

### What the application actually needs

Around **78 tables**. The other ~66 were created incrementally over the life of the
project, some by hand in the MySQL client and some at runtime by application code
(`permission_utils.ensure_permission_tables` issues `CREATE TABLE IF NOT EXISTS` on
`user_field_permissions` and `user_page_permissions` on demand).

There is no migration tool and no migration history.

### Therefore

**To stand up a working instance you need a `mysqldump` from a running instance.**

```powershell
# on a machine that has a working database
mysqldump -u root -p --routines --events --single-transaction jms_demo2 > jms_demo2_full.sql

# on the new machine
mysql -u root -p -e "CREATE DATABASE jms_demo2 CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;"
mysql -u root -p jms_demo2 < jms_demo2_full.sql
```

If you need a structure-only copy without production data:

```powershell
mysqldump -u root -p --no-data --routines jms_demo2 > jms_demo2_schema.sql
```

Committing that structure-only dump to `db/` would close this gap permanently and is the
single highest-value fix for onboarding.

### First admin user

Once the schema exists:

```powershell
python scripts\create_admin.py
```

---

## 3. Environment variables

Copy `.env.example` to `.env` in the project root and fill it in.

```
FLASK_SECRET_KEY=<random string, not a guessable word>
DB_HOST=127.0.0.1
DB_PORT=3306
DB_NAME=jms_demo2
DB_USER=root
DB_PASSWORD=<password>
```

Optional, for managed MySQL that requires TLS:

```
DB_SSL_CA=<path to the CA bundle>
```

`db.py` sets `ssl_verify_cert` automatically when `DB_SSL_CA` is present and skips SSL
entirely when it is not.

### How `.env` is loaded

Both `app.py` and `db.py` parse `.env` themselves. There is no `python-dotenv`
dependency. Both use `os.environ.setdefault`, so a real environment variable always wins
over the file. `db.py` resolves `.env` relative to its own location, which is what lets
`scripts/` and `deploy/` run without importing `app` first.

If `DB_PASSWORD` is absent, `db.py` raises a `RuntimeError` naming the problem rather than
a bare `KeyError`.

Never commit `.env`. It is gitignored, and `.env.example` is the only variant that is
tracked.

---

## 4. Running it

Three entry points. Pick one.

### Development, Flask only

```powershell
python app.py
```

Serves on `http://127.0.0.1:5000` with the debugger and the stat reloader. `app.py`
lists specific templates and static files in `extra_files` so the reloader picks up
template edits.

### Development or production, FastAPI with Flask mounted inside

```powershell
uvicorn asgi:api --host 0.0.0.0 --port 5000
```

This is the path the migration is heading down. FastAPI serves the migrated routers and
everything else falls through to Flask. On startup it prints which half owns which URL.
Interactive API docs for the migrated half are at `/api/docs`.

### Production, Flask only, WSGI

```powershell
python deploy\production_server.py
```

`waitress` on `0.0.0.0:5000`, 16 threads. Writes tracebacks to
`jms_server_error.log` next to the script.

### Desktop shell, optional

```powershell
pip install -r requirements-desktop.txt
python deploy\desktop_app.py                      # opens a pywebview window at :5000
pyinstaller deploy\NMTG-Production.spec           # builds dist\NMTG-Production.exe
```

The desktop app is only a window pointing at `http://127.0.0.1:5000`. A server must
already be running. The spec resolves its script path through `SPECPATH`, so it can be
built from the project root.

---

## 5. Rebuilding the Vue apps

Ten independent Vite projects under `frontend/`. Each builds into `static/vue/<name>/`,
which is where the Jinja templates load the bundle from.

```powershell
cd frontend\data-view-vue
npm install
npm run build
```

Repeat per app. `node_modules` is gitignored, so `npm install` is required on a fresh
checkout. The built bundles under `static/vue/` **are** tracked, so the application runs
without ever building the front end. You only need to build an app if you change its
source.

All apps to build, if you need every one:

```
frontend\advance-so-vue
frontend\analytics-vue
frontend\data-view-vue
frontend\dispatch-planning-vue
frontend\oee-machine-operator-vue
frontend\oee-summary-vue
frontend\page1-vue
frontend\process-master-vue
frontend\raw-material-shortage-vue
frontend\traceability-vue
```

Note: `frontend\data-view-vue\user-management-vue\` is a Vue project nested inside
another Vue project. It has its own `vite.config.js` but no `package.json` of its own.
This is accidental and should be promoted to `frontend\user-management-vue\`.

---

## 6. Linting

```powershell
pip install ruff
ruff check .
```

Configured in `pyproject.toml`. The rule set is deliberately narrow (`E`, `F`, `W`) and
import sorting is **off**: `app.py` and `asgi.py` place imports after code on purpose,
and reordering them breaks startup. Both carry an explicit `E402` exemption.

Do not run `ruff format` on this codebase without agreeing it first. It would rewrite
nearly every file and bury real changes.

---

## 7. Troubleshooting

| Symptom | Cause |
|---|---|
| `RuntimeError: DB_PASSWORD is not set` | no `.env` in the project root, or the key is missing |
| `KeyError: 'FLASK_SECRET_KEY'` | same, `app.py` reads it directly at line 177 |
| Auth plugin error on connect | `mysql-connector-python` major version vs the `auth_plugin` line in `db.py` |
| `ModuleNotFoundError: No module named 'db'` in a script | the path shim at the top of the file was removed; it must stay |
| `ModuleNotFoundError: a2wsgi` or `fastapi` | `pip install -r requirements.txt`, the old requirements file omitted them |
| A Vue page renders blank | the bundle under `static/vue/<name>/` is missing or stale; rebuild that app |
| A table does not exist | the schema came from `db/` rather than a full dump; see section 2 |
