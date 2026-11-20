import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, mock, test } from 'node:test'
import ts from 'typescript'

const source = readFileSync(new URL('../src/api.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText
const { api, download, endpoint, setCsrfToken } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`)
const json = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })

beforeEach(() => setCsrfToken(''))
afterEach(() => mock.restoreAll())

test('all attendance endpoints stay under the JMS module prefix', () => {
  assert.equal(endpoint('/api/bootstrap'), '/attendance/api/bootstrap')
  assert.equal(endpoint('/api/report?include_archived=1'), '/attendance/api/report?include_archived=1')
  assert.equal(endpoint('/attendance/api/backup'), '/attendance/api/backup')
  assert.throws(() => endpoint('https://example.invalid/api/bootstrap'))
})

test('GET requests use the JMS session without a CSRF token in the URL or headers', async () => {
  let observed
  mock.method(globalThis, 'fetch', async (path, options) => { observed = { path, options }; return json({ people: [] }) })
  assert.deepEqual(await api('/api/bootstrap'), { people: [] })
  assert.equal(observed.path, '/attendance/api/bootstrap')
  assert.equal(observed.options.credentials, 'same-origin')
  assert.equal(observed.options.cache, 'no-store')
  assert.equal(observed.options.headers.has('X-CSRF-Token'), false)
})

test('a mutation without a token is rejected before sending the request', async () => {
  const fetch = mock.method(globalThis, 'fetch', async () => json({}))
  await assert.rejects(api('/api/attendance', { method: 'PUT', body: '{}' }), error => error.status === 403 && error.code === 'csrf_missing' && /draft has been kept/i.test(error.message))
  assert.equal(fetch.mock.callCount(), 0)
})

test('PUT sends the in-memory CSRF token as a header and retains same-origin credentials', async () => {
  setCsrfToken('unit-test-token')
  let observed
  mock.method(globalThis, 'fetch', async (path, options) => { observed = { path, options }; return json({ revision: 1 }) })
  await api('/api/attendance', { method: 'PUT', body: JSON.stringify({ date: '2026-11-20', entries: [] }) })
  assert.equal(observed.path, '/attendance/api/attendance')
  assert.equal(observed.options.credentials, 'same-origin')
  assert.equal(observed.options.headers.get('X-CSRF-Token'), 'unit-test-token')
  assert.equal(observed.options.headers.get('Content-Type'), 'application/json')
  assert.equal(observed.options.body.includes('unit-test-token'), false)
})

test('401 explains session recovery and clears a stale in-memory token', async () => {
  setCsrfToken('unit-test-token')
  const fetch = mock.method(globalThis, 'fetch', async () => json({ error: 'Login required' }, 401))
  await assert.rejects(api('/api/attendance?date=2026-11-20'), error => error.status === 401 && /another tab/i.test(error.message) && /unsaved/i.test(error.message))
  await assert.rejects(api('/api/attendance', { method: 'PUT', body: '{}' }), error => error.code === 'csrf_missing')
  assert.equal(fetch.mock.callCount(), 1)
})

test('expired CSRF and forbidden access give actionable messages while retaining drafts', async () => {
  mock.method(globalThis, 'fetch', async () => json({ code: 'csrf_invalid', error: 'CSRF token invalid' }, 403))
  await assert.rejects(api('/api/bootstrap'), error => error.status === 403 && /Refresh access/.test(error.message) && /draft has been kept/i.test(error.message))
  mock.restoreAll()
  mock.method(globalThis, 'fetch', async () => json({ code: 'forbidden', error: 'Not permitted' }, 403))
  await assert.rejects(api('/api/bootstrap'), error => error.status === 403 && /does not have permission/i.test(error.message))
})

test('HTML sign-in responses are not treated as valid API data or downloaded backups', async () => {
  mock.method(globalThis, 'fetch', async () => new Response('<html>Sign in</html>', { status: 200, headers: { 'Content-Type': 'text/html' } }))
  await assert.rejects(api('/api/bootstrap'), error => error.code === 'session_expired')
  await assert.rejects(download('/api/backup', 'backup.json'), error => error.code === 'session_expired')
})

test('revision conflicts retain their status for the existing draft conflict workflow', async () => {
  setCsrfToken('unit-test-token')
  mock.method(globalThis, 'fetch', async () => json({ code: 'conflict', error: 'Attendance changed in another session.' }, 409))
  await assert.rejects(api('/api/attendance', { method: 'PUT', body: '{}' }), error => error.status === 409 && error.code === 'conflict')
})

test('connection failures tell the user that their unsaved edits remain', async () => {
  mock.method(globalThis, 'fetch', async () => { throw new TypeError('Failed to fetch') })
  await assert.rejects(api('/api/bootstrap'), /unsaved changes are still here/i)
})
