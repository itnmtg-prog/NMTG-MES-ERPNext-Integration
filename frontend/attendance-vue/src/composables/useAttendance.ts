import { computed, onBeforeUnmount, onMounted, ref, toRaw, type Ref } from 'vue'
import { api, ApiError } from '../api'
import { indiaToday } from '../utils'
import type { DayResponse, Entry, Person, Status } from '../types'

export function useAttendance(people: Ref<Person[]>, canEdit: Ref<boolean>) {
  const date = ref(indiaToday())
  const baseline = ref<Record<string, Entry>>({})
  const entries = ref<Record<string, Entry>>({})
  const revision = ref(0)
  const updatedAt = ref<string | null>(null)
  const loading = ref(true)
  const saving = ref(false)
  const error = ref('')
  const conflict = ref(false)
  const loaded = ref(false)
  let sequence = 0
  const blank = (id: string): Entry => ({ person_id: id, status: null, overtime_minutes: 0, short_leave_minutes: 0, notes: '' })
  const comparable = (entry: Entry) => JSON.stringify([entry.status, entry.overtime_minutes, entry.short_leave_minutes, entry.notes])
  const activeIds = computed(() => new Set(people.value.map(person => person.id)))
  // A refreshed roster may archive someone whose unsaved draft still needs recovery.
  const dirtyIds = computed(() => [...new Set([...Object.keys(baseline.value), ...Object.keys(entries.value)])].filter(id => comparable(entries.value[id] ?? blank(id)) !== comparable(baseline.value[id] ?? blank(id))))
  const archivedDirtyIds = computed(() => dirtyIds.value.filter(id => !activeIds.value.has(id)))
  const dirty = computed(() => dirtyIds.value.length > 0)
  const stats = computed(() => {
    const values = people.value.map(person => entries.value[person.id]).filter((entry): entry is Entry => !!entry)
    return { total: people.value.length, present: values.filter(e => e.status === 'present').length, absent: values.filter(e => e.status === 'absent').length, overtime: values.reduce((s, e) => s + e.overtime_minutes, 0), shortLeave: values.reduce((s, e) => s + e.short_leave_minutes, 0), unmarked: people.value.length - values.filter(e => e.status).length }
  })
  function applyResponse(data: DayResponse) {
    const mapped: Record<string, Entry> = Object.fromEntries(people.value.map(p => [p.id, blank(p.id)]))
    for (const entry of data.entries) if (entry.person_id in mapped) mapped[entry.person_id] = { ...blank(entry.person_id), ...entry }
    baseline.value = structuredClone(mapped)
    entries.value = mapped
    revision.value = data.revision; updatedAt.value = data.updated_at; loaded.value = true
  }
  async function load(nextDate = date.value): Promise<boolean> {
    const current = ++sequence
    loading.value = true; error.value = ''; conflict.value = false
    try {
      const data = await api<DayResponse>(`/api/attendance?date=${encodeURIComponent(nextDate)}`)
      if (current !== sequence) return false
      applyResponse(data); date.value = nextDate
      return true
    } catch (e) { if (current === sequence) error.value = e instanceof Error ? e.message : 'Attendance could not be loaded.'; return false }
    finally { if (current === sequence) loading.value = false }
  }
  function update(id: string, changes: Partial<Entry>) {
    if (!canEdit.value || !activeIds.value.has(id) || loading.value || saving.value || !loaded.value) return
    const next = { ...(entries.value[id] ?? blank(id)), ...changes }
    if (next.status !== 'present') { next.overtime_minutes = 0; next.short_leave_minutes = 0 }
    if (next.status === null) next.notes = ''
    entries.value[id] = next
  }
  function status(id: string, status: Status) { update(id, { status }) }
  async function save(): Promise<boolean> {
    if (!canEdit.value || !dirty.value || saving.value || loading.value) return false
    if (archivedDirtyIds.value.length) {
      error.value = 'Your draft includes people who are no longer in the active roster. Archived attendance changes cannot be saved. Download your draft, then explicitly discard the archived changes or reload saved records.'
      return false
    }
    saving.value = true; error.value = ''; conflict.value = false
    try {
      const changes = dirtyIds.value.map(id => { const { person_id, status, overtime_minutes, short_leave_minutes, notes } = entries.value[id]!; return { person_id, status, overtime_minutes, short_leave_minutes, notes } })
      const data = await api<DayResponse>('/api/attendance', { method: 'PUT', body: JSON.stringify({ date: date.value, expected_revision: revision.value, entries: changes }) })
      applyResponse(data); return true
    } catch (e) {
      conflict.value = e instanceof ApiError && e.status === 409
      error.value = conflict.value ? 'This date was updated in another session. Your changes are still here. Download your draft before reloading, then reapply it to the latest records.' : (e instanceof Error ? e.message : 'Your changes could not be saved. Please try again.')
      return false
    } finally { saving.value = false }
  }
  function discard() { entries.value = structuredClone(toRaw(baseline.value)); error.value = ''; conflict.value = false }
  function discardArchived() {
    for (const id of archivedDirtyIds.value) {
      if (baseline.value[id]) entries.value[id] = structuredClone(toRaw(baseline.value[id]))
      else delete entries.value[id]
    }
    error.value = ''; conflict.value = false
  }
  function downloadDraft() {
    const blob = new Blob([JSON.stringify({ date: date.value, expected_revision: revision.value, entries: dirtyIds.value.map(id => entries.value[id]) }, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = `attendance-draft-${date.value}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const unload = (event: BeforeUnloadEvent) => { if (dirty.value) { event.preventDefault(); event.returnValue = '' } }
  onMounted(() => { window.addEventListener('beforeunload', unload); void load() })
  onBeforeUnmount(() => { sequence++; window.removeEventListener('beforeunload', unload) })
  return { date, entries, revision, updatedAt, loading, saving, error, conflict, loaded, dirtyIds, archivedDirtyIds, dirty, stats, load, update, status, save, discard, discardArchived, downloadDraft }
}
