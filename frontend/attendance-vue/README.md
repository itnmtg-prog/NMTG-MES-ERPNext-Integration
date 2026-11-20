# JMS attendance frontend

This Vue 3 module mounts inside the existing JMS `base.html` layout. It supplies Daily attendance, Reports, and People sections without adding another sidebar or altering the document body.

## Build

Use Node 22 or later. From this directory:

```bash
npm ci
npm run build
npm test
```

The build creates `static/vue/attendance/attendance.js` and `static/vue/attendance/attendance.css`. The Jinja template `templates/attendance.html` loads those exact filenames. Commit the source, lockfile, template, and built assets together.

## Backend contract

The API helper maps existing `/api/...` view requests to `/attendance/api/...` and always sends the same-origin JMS session cookie. Bootstrap must return the roster and reporting metadata plus:

```text
csrf_token: string
can_edit: boolean
current_user: { id, username, full_name }
```

The CSRF token is held only in memory. Mutations send `X-CSRF-Token`; downloads and reads do not put a token in their URL. `can_edit=false` disables attendance editing in both the controls and the attendance state composable. The server remains responsible for authorization and validation.

Refresh access obtains a new bootstrap/token without unmounting the current attendance view, preserving unsaved drafts. Session-expired, forbidden, invalid-token, connection-error, and stale-revision responses are reported without resetting edited entries. A draft can be downloaded before any deliberate reload or navigation.

The roster and all attendance records are loaded from the authenticated backend. No employee dataset, workbook, database, credentials, or session token belongs in this frontend directory or its public assets.

## Styling and verification

Every stylesheet selector is scoped to `#jms-attendance-root`; animation names are prefixed. Native dialogs remain descendants of the module root, even while displayed in the browser's top layer. JMS dark mode is inherited through scoped overrides. The save bar stays within the module layout.

`npm run typecheck` checks Vue and TypeScript. `npm test` verifies API prefixing, same-origin credentials, CSRF headers and missing-token handling, session and permission errors, revision-conflict handling, CSS scoping, and template/build filename agreement. Run the build before the tests so the built CSS can also be checked.
