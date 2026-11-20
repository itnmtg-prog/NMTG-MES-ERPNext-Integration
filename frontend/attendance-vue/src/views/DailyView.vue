<script setup lang="ts">
import { computed, onBeforeUnmount, ref, toRef, watch } from 'vue'
import { AlertCircle, Check, CheckCheck, Download, History, LoaderCircle, LockKeyhole, Save, Search, ShieldCheck, SlidersHorizontal, X } from 'lucide-vue-next'
import { api, download } from '../api'
import { useAttendance } from '../composables/useAttendance'
import AttendanceTable from '../components/AttendanceTable.vue'
import StatCards from '../components/StatCards.vue'
import Pagination from '../components/Pagination.vue'
import AppDialog from '../components/AppDialog.vue'
import { duration, formatDate, formatTime, indiaToday, weekday } from '../utils'
import type { AuditChange, Entry, Notice, Person } from '../types'

const props = defineProps<{ people: Person[]; departments: string[]; canEdit: boolean }>()
const emit = defineEmits<{ dirty: [value: boolean]; saving: [value: boolean]; notice: [notice: Notice] }>()
const { date, entries, updatedAt, loading, saving, error, conflict, loaded, dirtyIds, archivedDirtyIds, dirty, stats, load, update, save, discard, discardArchived, downloadDraft } = useAttendance(toRef(props, 'people'), toRef(props, 'canEdit'))
const query = ref('')
const department = ref('')
const statusFilter = ref('all')
const page = ref(1)
const pageSize = 25
const downloading = ref(false)
const auditOpen = ref(false)
const auditLoading = ref(false)
const auditError = ref('')
const changes = ref<AuditChange[]>([])
let auditSequence = 0

watch(dirty, value => emit('dirty', value), { immediate: true })
watch(saving, value => emit('saving', value), { immediate: true })
const matched = computed(() => props.people.filter(person => {
  const text = query.value.toLocaleLowerCase().trim()
  return (!text || `${person.name} ${person.id}`.toLocaleLowerCase().includes(text)) && (!department.value || person.department === department.value)
}))
const filtered = computed(() => matched.value.filter(p => statusFilter.value === 'all' || (entries.value[p.id]?.status ?? 'unmarked') === statusFilter.value))
const paged = computed(() => filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const bulkEligible = computed(() => filtered.value.filter(p => !entries.value[p.id]?.status))
const tabs = computed(() => [
  { key: 'all', label: 'All people', count: matched.value.length },
  { key: 'unmarked', label: 'Unmarked', count: matched.value.filter(p => !entries.value[p.id]?.status).length },
  { key: 'present', label: 'Present', count: matched.value.filter(p => entries.value[p.id]?.status === 'present').length },
  { key: 'absent', label: 'Absent', count: matched.value.filter(p => entries.value[p.id]?.status === 'absent').length },
])
watch([query, department, statusFilter, date], () => { page.value = 1 })
watch(() => filtered.value.length, total => { page.value = Math.max(1, Math.min(page.value, Math.ceil(total / pageSize))) })
async function changeDate(next: string) {
  if (!next || next === date.value || saving.value) return
  if (dirty.value && !window.confirm('You have unsaved attendance changes. Discard them and open another date?')) return
  await load(next)
}
async function dateInput(event: Event) { const field = event.target as HTMLInputElement; await changeDate(field.value); field.value = date.value }
async function handleSave() {
  const count = dirtyIds.value.length
  if (await save()) emit('notice', { text: `${count} attendance ${count === 1 ? 'record' : 'records'} saved for ${formatDate(date.value, true)}.`, kind: 'success' })
}
function bulkPresent() { if (props.canEdit) for (const person of bulkEligible.value) update(person.id, { status: 'present' }) }
function discardChanges() { if (props.canEdit && window.confirm('Discard all unsaved changes for this date?')) discard() }
function discardArchivedChanges() {
  if (window.confirm('Discard only the unsaved changes for people who are no longer active? Download your draft first if you need to keep those entries. Changes for active people will be kept.')) discardArchived()
}
async function reload() { if (dirty.value && !window.confirm('Reloading will discard your unsaved changes. Download your draft first if you need to keep it. Continue?')) return; await load() }
async function exportDay() {
  downloading.value = true
  try { await download(`/api/export?from=${date.value}&to=${date.value}&mode=detail`, `attendance-${date.value}.csv`) }
  catch (e) { emit('notice', { text: e instanceof Error ? e.message : 'The export failed.', kind: 'error' }) }
  finally { downloading.value = false }
}
async function showAudit() {
  const sequence = ++auditSequence
  auditOpen.value = true; auditLoading.value = true; auditError.value = ''
  try { const data = await api<{ changes: AuditChange[] }>(`/api/audit?date=${date.value}`); if (sequence === auditSequence) changes.value = data.changes }
  catch (e) { if (sequence === auditSequence) auditError.value = e instanceof Error ? e.message : 'Change history could not be loaded.' }
  finally { if (sequence === auditSequence) auditLoading.value = false }
}
function closeAudit() { auditSequence++; auditOpen.value = false; auditLoading.value = false }
onBeforeUnmount(() => { auditSequence++ })
function entrySummary(entry: Entry | null) { if (!entry?.status) return 'Unmarked'; let text = entry.status === 'present' ? 'Present' : 'Absent'; if (entry.overtime_minutes) text += ` · +${duration(entry.overtime_minutes)} overtime`; if (entry.short_leave_minutes) text += ` · −${duration(entry.short_leave_minutes)} short leave`; if (entry.notes) text += ` · ${entry.notes}`; return text }
</script>

<template>
  <section class="view daily-view">
    <div class="page-heading"><div><div class="eyebrow">YOUR DAILY REGISTER</div><h1>Daily attendance</h1><p>{{ canEdit ? 'Mark attendance and record overtime or short leave.' : 'Review attendance, overtime, and short leave.' }}</p></div><div class="date-control"><label for="attendance-date">Attendance date</label><div><input id="attendance-date" type="date" data-erpdp="attendance-native" min="2000-01-01" max="2100-12-31" :value="date" :disabled="loading || saving" @change="dateInput" /><button class="button small" :disabled="date === indiaToday() || loading || saving" @click="changeDate(indiaToday())">Today</button></div></div></div>
    <div v-if="!canEdit" class="attendance-access-banner" role="status"><LockKeyhole :size="20" /><div><strong>Read-only attendance access</strong><p>You can review attendance, view reports, and download records. Your JMS account cannot change attendance.</p></div></div>
    <StatCards :total="stats.total" :present="stats.present" :absent="stats.absent" :overtime="stats.overtime" :short-leave="stats.shortLeave" />

    <div class="register-panel">
      <div class="register-heading"><div class="register-title"><h2>{{ weekday(date) }}, {{ formatDate(date, true) }}</h2><span class="soft-badge" :class="{ complete: stats.unmarked === 0 }">{{ stats.unmarked ? `${stats.unmarked} unmarked` : 'Register complete' }}</span></div><div class="register-actions"><button class="button small quiet" :disabled="loading || saving" @click="showAudit"><History :size="16" />Change log</button><button class="button small" :disabled="loading || saving || dirty || downloading" :title="dirty ? 'Save your changes before exporting' : 'Download the saved attendance for this date'" @click="exportDay"><LoaderCircle v-if="downloading" :size="16" class="spin" /><Download v-else :size="16" />Export day</button></div></div>
      <div class="register-progress"><div :style="{ width: `${stats.total ? (stats.total - stats.unmarked) / stats.total * 100 : 0}%` }"></div></div>
      <div class="filter-bar"><div class="search-field"><Search :size="18" /><input v-model="query" type="search" aria-label="Search people by name or ID" placeholder="Search by name or ID…" /><button v-if="query" class="icon-button" aria-label="Clear search" @click="query = ''"><X :size="15" /></button></div><div class="department-filter"><SlidersHorizontal :size="16" /><select v-model="department" aria-label="Filter by department"><option value="">All departments</option><option v-for="dept in departments" :key="dept" :value="dept">{{ dept }}</option></select></div><button class="button bulk-button" :disabled="!canEdit || !bulkEligible.length || loading || saving || !loaded" :title="`Mark all ${bulkEligible.length} filtered unmarked people present, across every page`" @click="bulkPresent"><CheckCheck :size="17" />Mark {{ bulkEligible.length }} present</button></div>
      <div class="status-tabs" aria-label="Filter attendance status"><button v-for="tab in tabs" :key="tab.key" class="status-tab" :class="{ active: statusFilter === tab.key }" :aria-pressed="statusFilter === tab.key" @click="statusFilter = tab.key">{{ tab.label }}<span>{{ tab.count }}</span></button><span class="table-hint">{{ canEdit ? 'Select Present to add time' : 'Saved attendance only' }}</span></div>
      <div v-if="error" class="error-banner" role="alert"><AlertCircle :size="20" /><div><strong>{{ conflict ? 'A newer version is available' : 'Attendance needs attention' }}</strong><p>{{ error }}</p><div class="inline-actions"><button v-if="dirty" class="text-button" @click="downloadDraft">Download my draft</button><button class="text-button" :disabled="loading || saving" @click="reload">{{ loaded ? 'Reload saved records' : 'Try again' }}</button></div></div></div>
      <div v-if="archivedDirtyIds.length" class="error-banner" role="alert"><AlertCircle :size="20" /><div><strong>The active roster has changed</strong><p>{{ archivedDirtyIds.length }} unsaved {{ archivedDirtyIds.length === 1 ? 'entry belongs' : 'entries belong' }} to people who are no longer active: {{ archivedDirtyIds.join(', ') }}. These entries are retained in your draft, but archived attendance changes cannot be saved.</p><div class="inline-actions"><button class="text-button" @click="downloadDraft">Download complete draft</button><button class="text-button" :disabled="loading || saving" @click="discardArchivedChanges">Discard archived changes</button><button class="text-button" :disabled="loading || saving" @click="reload">Reload saved records</button></div></div></div>
      <div v-if="loading" class="empty-state loading-state"><LoaderCircle :size="26" class="spin" /><h3>Loading the register</h3><p>Getting the saved records for this date.</p></div>
      <AttendanceTable v-else-if="loaded && paged.length" :people="paged" :entries="entries" :disabled="saving" :read-only="!canEdit" :dirty-ids="dirtyIds" @update="update" />
      <div v-else-if="loaded" class="empty-state"><Search :size="30" /><h3>{{ statusFilter === 'unmarked' && !query && !department ? 'Everyone has been marked' : 'No people match these filters' }}</h3><p>{{ statusFilter === 'unmarked' && !query && !department ? 'Save any remaining changes to complete this date.' : 'Try another name, department, or attendance status.' }}</p><button v-if="query || department || statusFilter !== 'all'" class="button" @click="query = ''; department = ''; statusFilter = 'all'">Clear filters</button></div>
      <Pagination v-if="loaded && !loading" :total="filtered.length" :page="page" :page-size="pageSize" @change="page = $event" />
    </div>
    <div class="table-footnote"><ShieldCheck :size="16" /><span>Overtime and short leave are saved separately. Absent entries have no added or deducted time.</span><span class="bulk-explanation">Bulk marking applies to filtered unmarked people on all pages.</span></div>
    <div class="save-bar"><div class="save-status"><span class="save-status-icon" :class="{ pending: dirty }"><Save v-if="dirty" :size="18" /><Check v-else :size="19" /></span><div><strong>{{ dirty ? `${dirtyIds.length} unsaved ${dirtyIds.length === 1 ? 'change' : 'changes'}` : updatedAt ? 'All changes saved' : canEdit ? 'Ready for attendance' : 'View attendance' }}</strong><span>{{ dirty ? (canEdit ? 'Save to update the attendance database.' : 'Your draft is kept. Download it before leaving.') : updatedAt ? `Last saved at ${formatTime(updatedAt)} IST` : canEdit ? 'Mark people present or absent to begin.' : 'Choose a date to review saved attendance.' }}</span></div></div><div class="save-actions"><button v-if="dirty" class="button quiet draft-download" :disabled="saving" @click="downloadDraft"><Download :size="16" />Download draft</button><button v-if="dirty" class="button quiet" :disabled="!canEdit || saving || loading" @click="discardChanges">Discard changes</button><button class="button primary save-button" :disabled="!canEdit || !dirty || archivedDirtyIds.length > 0 || saving || loading" @click="handleSave"><LoaderCircle v-if="saving" :size="18" class="spin" /><Save v-else :size="18" />{{ !canEdit ? 'Read-only access' : saving ? 'Saving attendance…' : 'Save attendance' }}</button></div></div>

    <AppDialog v-if="auditOpen" :title="`Changes · ${formatDate(date, true)}`" wide @close="closeAudit">
      <p class="dialog-description">Saved changes for this date, newest first. Unsaved edits are not included.</p>
      <div v-if="auditLoading" class="empty-state"><LoaderCircle class="spin" :size="24" /><p>Loading changes…</p></div>
      <div v-else-if="auditError" class="error-banner" role="alert">{{ auditError }}</div>
      <div v-else-if="!changes.length" class="empty-state"><History :size="32" /><h3>No saved changes yet</h3><p>Changes appear here after attendance is saved.</p></div>
      <ol v-else class="audit-list"><li v-for="change in changes" :key="change.id"><div><strong>{{ change.name }}</strong><span>{{ formatTime(change.changed_at) }} IST</span></div><p class="audit-previous">Before: {{ entrySummary(change.previous) }}</p><p>After: {{ entrySummary(change.current) }}</p></li></ol>
    </AppDialog>
  </section>
</template>
