import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { afterEach, mock, test } from 'node:test'
import * as Vue from 'vue'
import ts from 'typescript'

const source = readFileSync(new URL('../src/composables/useAttendance.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const instantiate = new Function('require', 'exports', compiled)
class ApiError extends Error { constructor(message, status) { super(message); this.status = status } }

async function fixture() {
  const requests = []
  let saveError = null
  const api = async (_path, options) => {
    if (options?.method === 'PUT') {
      requests.push(JSON.parse(options.body))
      if (saveError) throw saveError
      return { date: '2026-11-20', revision: 1, updated_at: '2026-11-20T08:00:00Z', entries: requests.at(-1).entries }
    }
    return { date: '2026-11-20', revision: 0, updated_at: null, entries: [] }
  }
  const exports = {}
  instantiate(name => {
    if (name === 'vue') return { ...Vue, onMounted() {}, onBeforeUnmount() {} }
    if (name === '../api') return { api, ApiError }
    if (name === '../utils') return { indiaToday: () => '2026-11-20' }
    throw new Error(`Unexpected module: ${name}`)
  }, exports)
  const people = Vue.ref([
    { id: 'TEST-A', name: 'Example A', department: 'Example', source_sheet: 'Sheet1', source_row: 2 },
    { id: 'TEST-B', name: 'Example B', department: 'Example', source_sheet: 'Sheet1', source_row: 3 },
  ])
  const canEdit = Vue.ref(true)
  const state = exports.useAttendance(people, canEdit)
  await state.load()
  return { state, people, canEdit, requests, failSaves: error => { saveError = error } }
}

async function exportedDraft(state) {
  let blob
  const previousDocument = globalThis.document
  globalThis.document = { createElement: () => ({ click() {} }) }
  mock.method(URL, 'createObjectURL', value => { blob = value; return 'blob:attendance-test' })
  mock.method(URL, 'revokeObjectURL', () => {})
  mock.method(globalThis, 'setTimeout', callback => { callback(); return 0 })
  try { state.downloadDraft(); return JSON.parse(await blob.text()) }
  finally {
    if (previousDocument === undefined) delete globalThis.document
    else globalThis.document = previousDocument
  }
}
afterEach(() => mock.restoreAll())

test('archived dirty entries remain exportable and cannot be submitted until explicitly discarded', async () => {
  const { state, people, requests } = await fixture()
  state.update('TEST-A', { status: 'present', overtime_minutes: 45, notes: 'Keep this draft' })
  state.update('TEST-B', { status: 'absent', notes: 'Active person change' })
  // Mirrors Refresh access receiving a roster where A has been archived.
  people.value = people.value.filter(person => person.id !== 'TEST-A')
  assert.equal(state.dirty.value, true)
  assert.deepEqual([...state.dirtyIds.value], ['TEST-A', 'TEST-B'])
  assert.deepEqual([...state.archivedDirtyIds.value], ['TEST-A'])
  state.update('TEST-A', { status: 'absent' })
  assert.equal(state.entries.value['TEST-A'].status, 'present', 'An archived draft cannot receive further attendance edits.')
  const draft = await exportedDraft(state)
  assert.deepEqual(draft.entries.map(entry => entry.person_id), ['TEST-A', 'TEST-B'])
  assert.equal(draft.entries[0].overtime_minutes, 45)
  assert.equal(draft.entries[0].notes, 'Keep this draft')
  assert.equal(await state.save(), false)
  assert.match(state.error.value, /archived attendance changes cannot be saved/i)
  assert.equal(requests.length, 0, 'No write request may include an archived person.')
  state.discardArchived()
  assert.deepEqual([...state.archivedDirtyIds.value], [])
  assert.deepEqual([...state.dirtyIds.value], ['TEST-B'])
  assert.equal(state.entries.value['TEST-B'].notes, 'Active person change')
  assert.equal(await state.save(), true)
  assert.deepEqual(requests[0].entries.map(entry => entry.person_id), ['TEST-B'])
})

test('session failure and subsequent read-only access retain edits without permitting writes', async () => {
  const { state, canEdit, requests, failSaves } = await fixture()
  state.update('TEST-A', { status: 'present', short_leave_minutes: 90 })
  failSaves(new ApiError('JMS session expired', 401))
  assert.equal(await state.save(), false)
  assert.equal(state.dirty.value, true)
  assert.equal(state.entries.value['TEST-A'].short_leave_minutes, 90)
  canEdit.value = false
  state.update('TEST-A', { status: 'absent' })
  assert.equal(state.entries.value['TEST-A'].status, 'present')
  assert.equal(await state.save(), false)
  assert.equal(requests.length, 1, 'Read-only mode must not send another write.')
  assert.equal(state.dirty.value, true)
})
