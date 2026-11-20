<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { AlertCircle, BarChart3, Check, CircleHelp, ClipboardCheck, Download, LoaderCircle, RefreshCw, Users, X } from 'lucide-vue-next'
import { api, download, setCsrfToken } from './api'
import AppDialog from './components/AppDialog.vue'
import DailyView from './views/DailyView.vue'
import ReportsView from './views/ReportsView.vue'
import PeopleView from './views/PeopleView.vue'
import type { Bootstrap, Notice } from './types'

type View = 'daily' | 'reports' | 'people'
const view = ref<View>('daily')
const data = ref<Bootstrap | null>(null)
const loading = ref(true)
const error = ref('')
const dirty = ref(false)
const saving = ref(false)
const refreshingAccess = ref(false)
const helpOpen = ref(false)
const backupLoading = ref(false)
const notice = ref<Notice | null>(null)
let noticeTimeout: ReturnType<typeof setTimeout> | undefined
const canEdit = computed(() => data.value?.can_edit === true)
const userName = computed(() => data.value?.current_user.full_name || data.value?.current_user.username || '')

async function bootstrap() {
  const result = await api<Bootstrap>('/api/bootstrap')
  setCsrfToken(result.csrf_token)
  return result
}
async function loadBootstrap() {
  loading.value = true; error.value = ''
  try { data.value = await bootstrap() }
  catch (e) { error.value = e instanceof Error ? e.message : 'The attendance roster could not be loaded.' }
  finally { loading.value = false }
}
async function refreshAccess() {
  if (saving.value || refreshingAccess.value) return
  refreshingAccess.value = true
  try {
    // Keep the current view mounted, so session recovery never discards a draft.
    data.value = await bootstrap()
    error.value = ''
    showNotice({ text: canEdit.value ? 'JMS session refreshed. Your attendance draft is unchanged.' : 'JMS session refreshed. Your account has read-only attendance access.', kind: 'success' })
  } catch (e) { showNotice({ text: e instanceof Error ? e.message : 'Your JMS access could not be refreshed.', kind: 'error' }) }
  finally { refreshingAccess.value = false }
}
function changeView(next: View) {
  if (next === view.value || saving.value) return
  if (dirty.value && !window.confirm('You have unsaved attendance changes. Discard them and leave this section?')) return
  dirty.value = false; view.value = next
}
function showNotice(value: Notice) {
  notice.value = value
  clearTimeout(noticeTimeout)
  if (value.kind !== 'error') noticeTimeout = setTimeout(() => { notice.value = null }, 6500)
}
async function backup() {
  if (dirty.value) { showNotice({ text: 'Save or discard your attendance changes before downloading a database backup.', kind: 'info' }); return }
  backupLoading.value = true
  try { await download('/api/backup', `attendance-backup-${new Date().toISOString().slice(0, 10)}.json`); showNotice({ text: 'Your full attendance backup has been downloaded.', kind: 'success' }) }
  catch (e) { showNotice({ text: e instanceof Error ? e.message : 'The backup could not be downloaded.', kind: 'error' }) }
  finally { backupLoading.value = false }
}
onMounted(loadBootstrap)
onBeforeUnmount(() => { clearTimeout(noticeTimeout); setCsrfToken('') })
</script>

<template>
  <div class="attendance-module">
    <header class="attendance-module-toolbar">
      <nav class="attendance-module-tabs" aria-label="Attendance sections">
        <button type="button" :class="{ active: view === 'daily' }" :aria-current="view === 'daily' ? 'page' : undefined" :disabled="saving" @click="changeView('daily')"><ClipboardCheck :size="18" />Daily attendance</button>
        <button type="button" :class="{ active: view === 'reports' }" :aria-current="view === 'reports' ? 'page' : undefined" :disabled="saving" @click="changeView('reports')"><BarChart3 :size="18" />Reports</button>
        <button type="button" :class="{ active: view === 'people' }" :aria-current="view === 'people' ? 'page' : undefined" :disabled="saving" @click="changeView('people')"><Users :size="18" />People<span v-if="data" class="soft-badge">{{ data.people.length }}</span></button>
      </nav>
      <div class="attendance-module-actions">
        <button class="button small quiet" type="button" :disabled="saving || refreshingAccess || loading" @click="refreshAccess"><LoaderCircle v-if="refreshingAccess" :size="16" class="spin" /><RefreshCw v-else :size="16" />Refresh access</button>
        <button class="button small" type="button" :disabled="!data || backupLoading || saving || dirty" :title="dirty ? 'Save changes before downloading a backup' : 'Download all saved dates and the complete roster'" @click="backup"><LoaderCircle v-if="backupLoading" :size="16" class="spin" /><Download v-else :size="16" />Backup</button>
        <button class="icon-button" type="button" aria-label="How attendance works" @click="helpOpen = true"><CircleHelp :size="20" /></button>
      </div>
    </header>
    <div v-if="data" class="attendance-session-summary"><span>{{ userName }} · {{ canEdit ? 'Attendance editing enabled' : 'Read-only attendance access' }}</span><span>India Standard Time</span></div>
    <main class="attendance-content">
      <div v-if="loading" class="app-loading"><div class="loading-logo"><ClipboardCheck :size="32" /></div><h1>Opening the attendance register</h1><p>Loading your JMS attendance access and current roster…</p><LoaderCircle :size="24" class="spin" /></div>
      <div v-else-if="error || !data" class="app-loading"><AlertCircle :size="36" class="red-text" /><h1>Attendance could not be opened</h1><p>{{ error }}</p><button class="button primary" type="button" @click="loadBootstrap">Try again</button></div>
      <DailyView v-else-if="view === 'daily'" :people="data.people" :departments="data.departments" :can-edit="canEdit" @dirty="dirty = $event" @saving="saving = $event" @notice="showNotice" />
      <ReportsView v-else-if="view === 'reports'" :departments="data.departments" @notice="showNotice" />
      <PeopleView v-else :people="data.people" :departments="data.departments" :source="data.source" />
    </main>
    <Transition name="toast"><div v-if="notice" class="toast-message" :class="notice.kind" :role="notice.kind === 'error' ? 'alert' : 'status'"><AlertCircle v-if="notice.kind === 'error'" :size="21" /><Check v-else :size="21" /><span>{{ notice.text }}</span><button class="icon-button" type="button" aria-label="Dismiss notification" @click="notice = null"><X :size="18" /></button></div></Transition>
    <AppDialog v-if="helpOpen" title="A simple daily routine" @close="helpOpen = false"><div class="help-content"><p class="dialog-description">Use one register each day to record attendance for everyone in your roster.</p><section><h3>Choose the date</h3><p>The register opens on today’s date in India Standard Time. Use the date picker to enter or correct another day. Each date starts with everyone Unmarked.</p></section><section><h3>Mark each person</h3><p>Select Present or Absent beside a name. Only one can be selected. Use the reset icon to return an entry to Unmarked. “Mark present” fills only filtered people who are still Unmarked, across all pages.</p></section><section><h3>Add overtime or short leave</h3><p>For a Present person, choose time in either column: 30 minutes, 45 minutes, 1 hour, 1.5 hours, 2, 3, 4, 5, or 6 hours. Both may be recorded on the same day and are stored separately. Selecting Absent clears both durations.</p></section><section><h3>Save the register</h3><p>Click Save attendance to write every changed row, including changes hidden by filters or on other pages. The save bar confirms the result. The Change log keeps the saved edit history.</p></section><section><h3>Review and export</h3><p>Reports show attendance totals for a date range. Select a person to see their daily history. CSV exports use saved records, and Download backup includes all dates and the roster as JSON.</p></section><div class="help-note"><strong>Unmarked is different from Absent.</strong><p>Reports include every calendar day, including weekends and holidays. No shift length or payroll deduction is assumed. Overtime and short leave are actual durations you enter.</p></div></div></AppDialog>
  </div>
</template>
