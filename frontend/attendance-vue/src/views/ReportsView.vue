<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AlertCircle, CalendarRange, Download, FileSpreadsheet, LoaderCircle, Search, SlidersHorizontal } from 'lucide-vue-next'
import { api, download } from '../api'
import StatCards from '../components/StatCards.vue'
import Pagination from '../components/Pagination.vue'
import PersonIdentity from '../components/PersonIdentity.vue'
import AppDialog from '../components/AppDialog.vue'
import { duration, formatDate, indiaToday, monthStart } from '../utils'
import type { Notice, RecordEntry, Report, SummaryRow } from '../types'

const props = defineProps<{ departments: string[] }>()
const emit = defineEmits<{ notice: [notice: Notice] }>()
const from = ref(monthStart())
const to = ref(indiaToday())
const includeArchived = ref(false)
const report = ref<Report | null>(null)
const loading = ref(false)
const error = ref('')
const query = ref('')
const department = ref('')
const page = ref(1)
const downloadMode = ref('')
const selectedPerson = ref<SummaryRow | null>(null)
const detailLoading = ref(false)
const detailError = ref('')
const detailRows = ref<Array<{ date: string; record?: RecordEntry }>>([])
const detailRange = ref({ from: '', to: '' })
let detailSequence = 0
const filtersChanged = computed(() => report.value && (report.value.from !== from.value || report.value.to !== to.value || report.value.include_archived !== includeArchived.value))
const reportDepartments = computed(() => report.value ? [...new Set(report.value.rows.map(person => person.department))].sort() : props.departments)
const filtered = computed(() => (report.value?.rows ?? []).filter(p => (!department.value || p.department === department.value) && `${p.name} ${p.person_id}`.toLowerCase().includes(query.value.trim().toLowerCase())))
const paged = computed(() => filtered.value.slice((page.value - 1) * 25, page.value * 25))
watch([query, department], () => { page.value = 1 })
async function loadReport() {
  if (!from.value || !to.value) { error.value = 'Choose both a start and an end date.'; return }
  if (from.value > to.value) { error.value = 'The end date must be on or after the start date.'; return }
  if ((Date.parse(to.value) - Date.parse(from.value)) / 86400000 > 365) { error.value = 'Choose a range of 366 calendar days or fewer.'; return }
  error.value = ''; loading.value = true
  try {
    report.value = await api<Report>(`/api/report?from=${from.value}&to=${to.value}&include_archived=${includeArchived.value ? 1 : 0}`)
    if (department.value && !reportDepartments.value.includes(department.value)) department.value = ''
    page.value = 1
  }
  catch (e) { error.value = e instanceof Error ? e.message : 'The report could not be loaded.' }
  finally { loading.value = false }
}
function thisMonth() { from.value = monthStart(); to.value = indiaToday(); void loadReport() }
async function exportReport(mode: 'summary' | 'detail') {
  if (!report.value) return
  downloadMode.value = mode
  try { await download(`/api/export?from=${report.value.from}&to=${report.value.to}&mode=${mode}&include_archived=${report.value.include_archived ? 1 : 0}`, `attendance-${mode}-${report.value.from}-${report.value.to}.csv`) }
  catch (e) { emit('notice', { text: e instanceof Error ? e.message : 'The export failed.', kind: 'error' }) }
  finally { downloadMode.value = '' }
}
async function personDetail(person: SummaryRow) {
  if (!report.value || loading.value) return
  const sequence = ++detailSequence
  selectedPerson.value = person; detailLoading.value = true; detailError.value = ''; detailRows.value = []
  const start = report.value.from, end = report.value.to
  detailRange.value = { from: start, to: end }
  try {
    const data = await api<{ entries: RecordEntry[] }>(`/api/records?from=${start}&to=${end}&person_id=${encodeURIComponent(person.person_id)}`)
    if (sequence !== detailSequence || selectedPerson.value?.person_id !== person.person_id) return
    const records = new Map(data.entries.map(e => [e.date, e]))
    const rows: Array<{ date: string; record?: RecordEntry }> = []
    for (let timestamp = Date.parse(start); timestamp <= Date.parse(end); timestamp += 86400000) { const day = new Date(timestamp).toISOString().slice(0, 10); rows.push({ date: day, record: records.get(day) }) }
    detailRows.value = rows
  } catch (e) { if (sequence === detailSequence) detailError.value = e instanceof Error ? e.message : 'The attendance history could not be loaded.' }
  finally { if (sequence === detailSequence) detailLoading.value = false }
}
function closeDetail() { detailSequence++; selectedPerson.value = null; detailLoading.value = false }
onMounted(loadReport)
onBeforeUnmount(() => { detailSequence++ })
</script>

<template>
  <section class="view reports-view">
    <div class="page-heading"><div><div class="eyebrow">ATTENDANCE AT A GLANCE</div><h1>Attendance reports</h1><p>A clear record of presence, absence, and time adjustments.</p></div><span class="heading-chip"><FileSpreadsheet :size="16" />Saved records</span></div>
    <form class="report-range panel" @submit.prevent="loadReport"><div class="range-icon"><CalendarRange :size="23" /></div><div class="range-fields"><label for="report-from">From<input id="report-from" v-model="from" type="date" data-erpdp="attendance-native" min="2000-01-01" max="2100-12-31" :disabled="loading" required /></label><span class="range-separator">to</span><label for="report-to">To<input id="report-to" v-model="to" type="date" data-erpdp="attendance-native" min="2000-01-01" max="2100-12-31" :disabled="loading" required /></label></div><label class="archive-filter"><input v-model="includeArchived" type="checkbox" :disabled="loading" />Include archived people</label><button type="submit" class="button primary" :disabled="loading"><LoaderCircle v-if="loading" :size="16" class="spin" />{{ loading ? 'Loading…' : 'Apply filters' }}</button><button type="button" class="text-button" :disabled="loading" @click="thisMonth">This month</button><span v-if="filtersChanged" class="range-pending">Apply to update the report</span></form>
    <div v-if="error" class="error-banner" role="alert"><AlertCircle :size="20" /><p>{{ error }}</p></div>
    <template v-if="report">
      <StatCards :total="report.days" :present="report.totals.present_days" :absent="report.totals.absent_days" :overtime="report.totals.overtime_minutes" :short-leave="report.totals.short_leave_minutes" report />
      <div class="report-period"><span>{{ formatDate(report.from, true) }} – {{ formatDate(report.to, true) }} · {{ report.include_archived ? 'Active and archived people' : 'Active people' }}</span><span><b>{{ report.totals.unmarked_days.toLocaleString('en-IN') }}</b> unmarked person-days</span></div>
      <div class="register-panel" :aria-busy="loading">
        <div class="register-heading"><div class="register-title"><h2>Person-wise summary</h2><span class="soft-badge">{{ report.rows.length }} people</span></div><div class="register-actions"><button class="button small" :disabled="loading || !!downloadMode" @click="exportReport('detail')"><LoaderCircle v-if="downloadMode === 'detail'" :size="16" class="spin" /><Download v-else :size="16" />Daily CSV</button><button class="button small" :disabled="loading || !!downloadMode" @click="exportReport('summary')"><LoaderCircle v-if="downloadMode === 'summary'" :size="16" class="spin" /><Download v-else :size="16" />Summary CSV</button></div></div>
        <div class="filter-bar"><div class="search-field"><Search :size="18" /><input v-model="query" type="search" placeholder="Search by name or ID…" aria-label="Search report by person" /></div><div class="department-filter"><SlidersHorizontal :size="16" /><select v-model="department" aria-label="Report department"><option value="">All departments</option><option v-for="dept in reportDepartments" :key="dept" :value="dept">{{ dept }}</option></select></div><span class="filter-caption">Select a name to view daily history</span></div>
        <div v-if="paged.length" class="table-scroll"><table class="data-table summary-table"><thead><tr><th scope="col">Person</th><th scope="col">Department</th><th scope="col" class="number-cell">Present</th><th scope="col" class="number-cell">Absent</th><th scope="col" class="number-cell">Unmarked</th><th scope="col">Overtime</th><th scope="col">Short leave</th></tr></thead><tbody><tr v-for="person in paged" :key="person.person_id"><td><div class="report-person-cell"><button class="person-link" :disabled="loading" @click="personDetail(person)"><PersonIdentity :id="person.person_id" :name="person.name" /></button><span v-if="person.is_active === 0" class="soft-badge archived-badge">Archived</span></div></td><td><span class="department-label">{{ person.department }}</span></td><td class="number-cell green-text">{{ person.present_days }}</td><td class="number-cell red-text">{{ person.absent_days }}</td><td class="number-cell muted">{{ person.unmarked_days }}</td><td :class="{ 'green-text': person.overtime_minutes }">{{ duration(person.overtime_minutes) }}</td><td :class="{ 'amber-text': person.short_leave_minutes }">{{ duration(person.short_leave_minutes) }}</td></tr></tbody></table></div>
        <div v-else class="empty-state"><Search :size="30" /><h3>No people match these filters</h3><p>Try a different search or department.</p></div>
        <Pagination :total="filtered.length" :page="page" :page-size="25" @change="page = $event" />
      </div>
      <div class="report-definition"><strong>How to read this report</strong><p>Present and Absent count person-days within the selected inclusive range. Unmarked means no attendance was saved for that person and date. All calendar days are included; weekends and holidays are not automatically classified. Overtime and short leave remain separate totals.</p></div>
    </template>
    <div v-else-if="loading" class="empty-state panel"><LoaderCircle :size="28" class="spin" /><h3>Preparing your report</h3><p>Reading the saved attendance records.</p></div>
    <AppDialog v-if="selectedPerson" :title="selectedPerson.name" wide @close="closeDetail"><div class="detail-person-meta"><span>{{ selectedPerson.person_id }}</span><span v-if="selectedPerson.is_active === 0" class="archived-badge">Archived</span><span>{{ selectedPerson.department }}</span><span>{{ `${formatDate(detailRange.from, true)} – ${formatDate(detailRange.to, true)}` }}</span></div><div v-if="detailLoading" class="empty-state"><LoaderCircle :size="24" class="spin" /><p>Loading daily history…</p></div><div v-else-if="detailError" class="error-banner" role="alert">{{ detailError }}</div><div v-else class="table-scroll detail-table-wrapper"><table class="data-table detail-table"><thead><tr><th>Date</th><th>Attendance</th><th>Overtime</th><th>Short leave</th><th>Note</th></tr></thead><tbody><tr v-for="row in detailRows" :key="row.date"><td>{{ formatDate(row.date, true) }}</td><td><span class="record-status" :class="row.record?.status || 'unmarked'">{{ row.record?.status === 'present' ? 'Present' : row.record?.status === 'absent' ? 'Absent' : 'Unmarked' }}</span></td><td>{{ duration(row.record?.overtime_minutes ?? 0) }}</td><td>{{ duration(row.record?.short_leave_minutes ?? 0) }}</td><td class="note-cell">{{ row.record?.notes || '—' }}</td></tr></tbody></table></div></AppDialog>
  </section>
</template>
