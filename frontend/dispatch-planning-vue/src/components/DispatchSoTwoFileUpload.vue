<script setup>
// NMTG_TWO_FILE_SO_IMPORT_V1 -- advance-plan reservation import, 5-WO pilot.
import { ref, computed } from 'vue';
import FileUpload from 'primevue/fileupload';
import NMTGStandardTable from '../shared/NMTGStandardTable.vue';
// NMTG_SO_IMPORT_PRIMEVUE_V2

const emit = defineEmits(['applied']);
const open = ref(false);
const busy = ref(false);
const message = ref('');
const failure = ref('');
const woFile = ref(null);
const salesFile = ref(null);
const uploadKeys = ref({ wo: 0, sales: 0 });
const results = ref(null);
const showUnmatched = ref(false);
const selectedLines = ref({});
const canUploadWo = document.getElementById('app')?.dataset.salesWoUpload === '1';
const selectedReservations = computed(() => Object.entries(selectedLines.value)
  .filter(([, option]) => Number.isInteger(option))
  .map(([id, option]) => ({ id, option })));
const canConfirm = computed(() => results.value?.can_confirm && selectedReservations.value.length > 0
  && selectedReservations.value.length <= results.value.pilot_limit && !busy.value);

const canPreview = computed(() => !!woFile.value && !!salesFile.value && !busy.value);
const allRows = computed(() => {
  const rows = results.value?.rows || [];
  const rank = x => {
    const order = ['ready', 'choose_so_line', 'already_has_so', 'so_conflict',
                   'multiple_groups', 'duplicate_csv', 'invalid_qty',
                   'so_not_in_excel', 'wo_not_found'];
    const index = order.indexOf(x.status);
    return index < 0 ? 999 : index;
  };
  const sorted = [...rows].sort((a, b) => rank(a) - rank(b));
  return showUnmatched.value ? sorted : sorted.filter(row => row.status !== 'wo_not_found');
});
const statusText = {
  ready: 'Ready', choose_so_line: 'Choose Excel line', already_has_so: 'SO already in JMS',
  so_conflict: 'SO conflict', wo_not_found: 'WO not found',
  multiple_groups: 'Multiple FG groups', already_allocated: 'SO already allocated', duplicate_csv: 'Duplicate in WO file',
  so_not_in_excel: 'No complete SO details', invalid_qty: 'Invalid quantity',
  missing_so: 'Missing SO', too_many_so_lines: 'Too many SO delivery lines'
};
// NMTG_SO_IMPORT_SALES_KPI_V2
const otherStatuses = computed(() => {
  const counts = results.value?.counts || {};
  const primary = new Set([
    'ready', 'choose_so_line', 'already_has_so', 'wo_not_found'
  ]);
  return Object.entries(counts)
    .filter(([key, qty]) => !primary.has(key) && Number(qty) > 0)
    .map(([key, qty]) => ({
      label: statusText[key] || key,
      count: Number(qty)
    }));
});

const otherCount = computed(() =>
  otherStatuses.value.reduce((total, row) => total + row.count, 0)
);

const countedTotal = computed(() =>
  Object.values(results.value?.counts || {})
    .reduce((sum, count) => sum + Number(count || 0), 0)
);

function fileChanged(event, kind) {
  const file = event?.files?.[0] || event?.target?.files?.[0] || null;
  if (kind === 'wo') woFile.value = file;
  else salesFile.value = file;
  results.value = null;
  failure.value = '';
  message.value = '';
}

function resetUpload(kind) {
  if (kind === 'wo') woFile.value = null;
  else salesFile.value = null;
  uploadKeys.value = {
    ...uploadKeys.value,
    [kind]: uploadKeys.value[kind] + 1
  };
  results.value = null;
  failure.value = '';
  message.value = '';
}

function changeUploadFiles() {
  resetUpload('wo');
  resetUpload('sales');
}

function hide() { if (!busy.value) open.value = false; }
async function jsonResult(response) {
  const json = await response.json().catch(() => ({}));
  if (!response.ok || !json.success) throw new Error(json.error || `HTTP ${response.status}`);
  return json;
}
// NMTG_SO_CSV_PREVIEW_UI_V1
async function inspect() {
  if (!canPreview.value) return;
  busy.value = true;
  failure.value = '';
  message.value = '';
  try {
    const data = new FormData();
    data.append('wo_file', woFile.value);
    data.append('sales_file', salesFile.value);
    const response = await fetch('/api/dispatch-planning/so-import/preview', {
      method: 'POST', credentials: 'same-origin', body: data
    });
    results.value = await jsonResult(response);
    selectedLines.value = {};
        message.value = `Preview checked ${results.value.total_csv} WO entries and ` +
      `${results.value.total_excel} Sales Order lines. Nothing has been saved.`;
  } catch (e) { failure.value = e.message || 'Preview failed'; }
  finally { busy.value = false; }
}
async function importSoSource() {
  // NMTG_SO_NUMBER_DATE_MATCH_V1
  if (!salesFile.value || !woFile.value || busy.value) return;
  busy.value = true;
  failure.value = '';
  message.value = '';
  try {
    const body = new FormData();
    body.append('file', salesFile.value);
    body.append('wo_file', woFile.value);

    const response = await fetch('/api/dispatch-planning/so-source/upload', {
      method: 'POST', credentials: 'same-origin', body
    });
    const result = await jsonResult(response);
    message.value = `${result.count} SO lines imported from your file; ${result.matchable} eligible for exact model/size matching. ` +
      'No WO/SO allocation was created. Open Advance Plan → + Assign SO to choose a matching line.';
    emit('applied');
  } catch (e) {
    failure.value = e.message || 'SO Excel import failed';
  } finally {
    busy.value = false;
  }
}
async function confirmReservations() {
  if (!canConfirm.value || !window.confirm('Save the selected WO/SO reservations?')) return;
  busy.value = true;
  failure.value = '';
  try {
    const response = await fetch('/api/dispatch-planning/so-import/confirm', {
      method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({ token:results.value.token, selected:selectedReservations.value })
    });
    const result = await jsonResult(response);
    results.value = null;
    selectedLines.value = {};
    message.value = `Saved ${result.count} WO/SO planning reservations.`;
    emit('applied');
  } catch (err) { failure.value = err.message; }
  finally { busy.value = false; }
}

async function uploadWoEvidence() {
  if (!woFile.value || busy.value) return;
  busy.value = true;
  failure.value = '';
  try {
    const data = new FormData();
    data.append('wo_file',woFile.value);
    const result = await jsonResult(await fetch('/api/dispatch-planning/so-source/upload-wo', {
      method:'POST', credentials:'same-origin', body:data
    }));
    message.value = result.message || 'WO evidence uploaded.';
    emit('applied');
  } catch (err) { failure.value = err.message; }
  finally { busy.value = false; }
}
// NMTG_SO_IMPORT_STANDARD_V1

const previewColumns = [
    { key: "wo", label: "WO No.", width: 140 },
    { key: "so", label: "SO No.", width: 125 },
    { key: "so_qty", label: "SO Qty", width: 100 },
    // NMTG_SO_PREVIEW_TWO_DATES_V1
    { key: "so_date", label: "SO Date", width: 140 },
    { key: "preview_delivery_date", label: "Delivery Date", width: 150 },
    { key: "preview_status", label: "Match Status", width: 250 },
    { key: "source_description", label: "Sales Item Description", width: 230 },
    { key: "source_due_qty", label: "Sales Due Qty", width: 125 },
    { key: "preview_amount", label: "Reported Sales Amount", width: 150 },
    { key: "source_pending_value", label: "Pending Sales Value", width: 150 },
    { key: "preview_detail", label: "Uploaded SO Customer / Rate", width: 340 },
    { key: "jms_customer", label: "JMS Customer", width: 270 }
].map(column => ({ ...column, sortable: true, filterable: true }));

function uploadedDetails(row) {
    if (!row.so) return 'SO number missing from WO report';
    const source = salesFile.value?.name.toLowerCase().endsWith('.csv') ? 'CSV' : 'Excel';
    const status = row.excel_source_status ?? row.excel_status;
    const detail = row.excel_source_detail ?? row.excel_detail;
    if (row.enrichment_status === 'jms_so_not_in_excel') return `Existing JMS SO absent from uploaded ${source}`;
    if (row.enrichment_status === 'wo_so_unverified') return 'WO/SO relationship unverified';
    if (status === 'missing_so') return `No matching SO line in uploaded ${source}`;
    if (!detail) return status === 'review' ? 'Review Required' : '-';

    const values = [
        status === 'review' ? 'Review Required' : null,
        detail.customer,
        detail.rate != null && detail.rate !== '' ? `Rate ${detail.rate}` : null,
        detail.source_filename
    ].filter(Boolean);
    const rows = (detail.source_rows || []).filter(line => line.row)
        .map(line => [line.sheet, `row ${line.row}`].filter(Boolean).join(' '));
    if (rows.length) values.push(rows.join(', '));
    if (detail.unclassified_amount != null && detail.original_amount == null) values.push('Amount scope unverified');
    if (detail.original_amount_scope) values.push(detail.original_amount_scope);
    if (detail.rate && detail.rate_billing_supported === false) values.push('Rate exceeds transaction precision');
    if (detail.conflicts?.length) values.push('Conflicts: ' + detail.conflicts.join(', '));
    if (row.missing_excel_fields?.length) values.push('Missing: ' + row.missing_excel_fields.join(', '));
    if (status === 'incomplete') values.push('Incomplete uploaded SO details');
    return values.join(' | ');
}

const previewRows = computed(() =>
    allRows.value.map(row => {
        const evidence = row.excel_source_detail ?? row.excel_detail;
        return {
            ...row,
            preview_status: statusText[row.status] || row.status,
            preview_delivery_date: evidence?.delivery_date || '-',
            preview_amount: evidence?.amount ?? '-',
            source_pending_value: evidence?.pending_line_value ?? '-',
            source_description: evidence?.description || '-',
            source_due_qty: evidence?.due_qty ?? '-',
            preview_detail: uploadedDetails(row),
            jms_customer: row.jms_customer || '-'
        };
    })
);

const importFont = computed(() => {
    if (!open.value || typeof document === "undefined")
        return '"IBM Plex Sans", sans-serif';

    const reference =
        document.querySelector(".dispatch-main .dvv-table td") ||
        document.querySelector(".dispatch-main") ||
        document.body;

    return window.getComputedStyle(reference).fontFamily;
});

</script>

<template>
  <button type="button" class="so-import-launch" @click="open = true">
    <i class="pi pi-upload"></i> Import WO / SO
  </button>

  <Teleport to="body">
<div v-if="open" class="so-import-backdrop" @click.self="hide">
    <section class="so-import-dialog"
     :style="{ '--nmtg-import-font': importFont }"
     role="dialog" aria-modal="true" aria-label="Import WO and SO">
      <header class="so-import-top">
        <div>
          <div class="so-import-overline">Dispatch Planning / Advance Plan</div>
          <h2>WO → Sales Order Import</h2>
          <p>Upload both reports, preview WO matches, then import the SO Excel as lookup data for + Assign SO. Preview is read-only.</p>
        </div>
        <button type="button" class="so-import-close" :disabled="busy" aria-label="Close" @click="hide">×</button>
      </header>
<div class="so-import-body">

            <!-- NMTG_SO_IMPORT_COMPACT_V3 -->
      <div v-if="!results" class="so-import-files">

        <div class="so-import-file">
          <div class="so-import-file-head">
            <span class="so-import-step">01</span>
            <div>
              <strong>WO-SO Mapping Report</strong>
              <small>Work Order, Sales Order and Quantity</small>
            </div>
            <span class="so-import-format">CSV</span>
          </div>
          <div class="so-import-file-line">
            <FileUpload
              :key="uploadKeys.wo"
              mode="basic"
              name="wo_file"
              accept=".csv,text/csv"
              chooseLabel="Select CSV"
              :customUpload="true"
              :auto="false"
              :multiple="false"
              :maxFileSize="12582912"
              :disabled="busy"
              class="so-import-prime-upload"
              @select="fileChanged($event, 'wo')"
            />
            <span class="so-import-file-meta">
              {{ woFile ? woFile.name : 'No CSV selected' }}
            </span>
            <button v-if="woFile" type="button"
              class="so-import-remove"
              @click="resetUpload('wo')">Remove</button>
          </div>
        </div>

        <div class="so-import-file">
          <div class="so-import-file-head">
            <span class="so-import-step">02</span>
            <div>
              <strong>Sales Order Due with Rate</strong>
              <small>Customer, Delivery Date and Unit Rate</small>
            </div>
            <span class="so-import-format">CSV / XLSX</span>
          </div>
          <div class="so-import-file-line">
            <FileUpload
              :key="uploadKeys.sales"
              mode="basic"
              name="sales_file"
              accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              chooseLabel="Select CSV / Excel"
              :customUpload="true"
              :auto="false"
              :multiple="false"
              :maxFileSize="12582912"
              :disabled="busy"
              class="so-import-prime-upload"
              @select="fileChanged($event, 'sales')"
            />
            <span class="so-import-file-meta">
              {{ salesFile ? salesFile.name : 'No CSV / Excel selected' }}
            </span>
            <button v-if="salesFile" type="button"
              class="so-import-remove"
              @click="resetUpload('sales')">Remove</button>
          </div>
        </div>
      </div>

      <div v-else class="so-import-file-summary">
        <i class="pi pi-check-circle"></i>
        <span>Files checked: {{ woFile?.name }} and {{ salesFile?.name }}</span>
        <button type="button" @click="changeUploadFiles">
          Change files
        </button>
      </div>

      <div class="so-import-actions">
        <button v-if="canUploadWo" type="button" class="so-import-preview"
                :disabled="busy || !woFile" @click="uploadWoEvidence">Import WO evidence</button>
        <button type="button" class="so-import-preview" :disabled="!canPreview" @click="inspect">
          <i class="pi pi-search"></i> {{ busy ? 'Working…' : 'Preview WO Matches' }}
        </button>
        <!-- NMTG_SO_IMPORT_NO_REVIEW_V2 -->
        <button type="button" class="so-import-confirm" :disabled="busy || !salesFile || !woFile" @click="importSoSource">
          <i class="pi pi-database"></i> {{ busy ? 'Working…' : 'Import SO File for Assign SO' }}
        </button>
        <span class="so-import-note">Import saves source lines only. No WO/SO is assigned here.</span>
      </div>
      <p v-if="message" class="so-import-message" role="status">{{ message }}</p>
      <p v-if="failure" class="so-import-error" role="alert">{{ failure }}</p>


      <template v-if="results">
        <div class="so-import-table-top">
          <div v-if="results.can_confirm">
            <label v-for="row in allRows.filter(row => ['ready','choose_so_line'].includes(row.status))"
                   :key="row.id">
              {{ row.wo }} / {{ row.so }}
              <select v-model="selectedLines[row.id]" :aria-label="'SO line for ' + row.wo">
                <option :value="null">Skip this WO</option>
                <option v-for="line in row.options" :key="line.id" :value="line.id">
                  {{ line.customer }} / {{ line.delivery_date }} / {{ line.due_qty }}
                </option>
              </select>
            </label>
            <button type="button" :disabled="!canConfirm" @click="confirmReservations">Save selected reservations</button>
          </div>
          <b>WO matching preview</b>
          <label><input v-model="showUnmatched" type="checkbox" /> Include unmatched WOs</label>
        </div>
        <div class="so-import-scroll">
          
<NMTGStandardTable
    class="so-import-preview-table"
    :columns="previewColumns"
    :rows="previewRows"
    row-key="id"
    :total="previewRows.length"
    :page-size="25"
    :loading="busy"
    :client-side="true"
    preference-key="dispatch-so-import-preview-v1"
>
    <template #cell-default="{ row, column }">

        <strong v-if="column.key === 'wo'">
            {{ row.wo }}
        </strong>

        <template v-else-if="column.key === 'so_date' || column.key === 'preview_delivery_date'">
            {{ row[column.key] || '-' }}
        </template>

        <template v-else-if="column.key === 'preview_status'">
            <span class="so-import-status" :class="row.status">
                {{ row.preview_status }}
            </span>

            <small class="so-import-reason">
                {{ row.message }}
            </small>
        </template>

        <span v-else-if="column.key === 'preview_detail'"
              class="so-import-preview-detail">
            {{ row.preview_detail }}
        </span>

        <template v-else>
            {{ row[column.key] ?? '-' }}
        </template>

    </template>
</NMTGStandardTable>

<p v-if="!allRows.length" class="so-import-empty">
    No matching/assignable WOs in these files.
</p>
        </div>
        <footer class="so-import-footer">
          <span>Preview only. Import the SO Excel above to use it in + Assign SO. No WO is allocated from this screen.</span>
        </footer>
      </template>
      <div v-else class="so-import-instructions">
        Choose an SO Excel file and click Import SO Excel to save real source lines. Both reports are required for the read-only preview. SO allocation happens separately under + Assign SO.
      </div>
    </div>
    </section>
  </div>
  </Teleport>
</template>

<style scoped>
.so-import-launch {display:inline-flex;align-items:center;gap:7px;white-space:nowrap;border:1px solid #93c5fd;border-radius:7px;padding:8px 12px;background:#eff6ff;color:#075ac9;font-size:12px;font-weight:700;cursor:pointer}
.so-import-launch:hover {background:#dbeafe}
.so-import-backdrop {position:fixed;inset:0;z-index:100080;background:rgba(15,23,42,.55);display:flex;align-items:center;justify-content:center;padding:18px}
.so-import-dialog {width:min(1160px,96vw);max-height:94vh;overflow:auto;background:#fff;border-radius:16px;box-shadow:0 20px 90px #09193255;color:#19324b;font-size:13px}
.so-import-top {padding:22px 26px 13px;display:flex;justify-content:space-between;align-items:flex-start;border-bottom:1px solid #e2e8f0}
.so-import-overline {font-size:10px;font-weight:750;letter-spacing:.09em;color:#64748b;text-transform:uppercase}
.so-import-top h2 {margin:5px 0;font-size:23px;line-height:1.25}
.so-import-top p {margin:0;color:#64748b}
.so-import-close {background:#f1f5f9;border:0;border-radius:9px;width:34px;height:34px;font-size:26px;cursor:pointer;color:#334155}
.so-import-files {display:grid;grid-template-columns:1fr 1fr;gap:14px;padding:20px 26px 8px}
.so-import-file {border:1px dashed #93b5da;background:#f8fbff;border-radius:10px;padding:15px;display:grid;gap:8px;min-width:0}
.so-import-file span {display:flex;flex-direction:column;gap:4px}
.so-import-file span small {color:#64748b}
.so-import-file>small {font-size:11px;color:#64748b;overflow-wrap:anywhere}
.so-import-file input {max-width:100%;font-size:12px}
.so-import-actions {padding:8px 26px 12px;display:flex;align-items:center;gap:15px;flex-wrap:wrap}
.so-import-preview,.so-import-confirm {border:0;border-radius:8px;background:#077ddd;color:#fff;font-weight:700;padding:10px 16px;cursor:pointer}
.so-import-preview:disabled,.so-import-confirm:disabled {opacity:.5;cursor:not-allowed}
.so-import-note,.so-import-muted {color:#64748b;font-size:11px}
.so-import-message {margin:0 26px 11px;padding:10px;border-radius:7px;background:#eff6ff;color:#1d4ed8}
.so-import-error {margin:0 26px 11px;padding:10px;border-radius:7px;background:#fef2f2;color:#b91c1c}
.so-import-stats {display:flex;gap:10px;flex-wrap:wrap;padding:5px 26px 12px}
.so-import-stats span {border:1px solid #e2e8f0;border-radius:8px;padding:8px 12px;background:#f8fafc}
.so-import-table-top {display:flex;align-items:center;gap:15px;padding:7px 26px;flex-wrap:wrap}
.so-import-table-top>span {margin-left:auto;font-size:11px;color:#64748b}
.so-import-scroll {margin:0 26px;max-height:34vh;overflow:auto;border:1px solid #e2e8f0;border-radius:9px}
.so-import-table {border-collapse:collapse;width:100%;min-width:880px;font-size:12px}
.so-import-table th {text-align:left;position:sticky;top:0;background:#f1f5f9;color:#475569;padding:10px;z-index:1}
.so-import-table td {padding:10px;border-top:1px solid #edf2f7;vertical-align:top}
.so-import-table tr:hover td {background:#f8fbff}
.so-import-table select {max-width:400px;width:100%;border:1px solid #cbd5e1;border-radius:6px;padding:8px;font:inherit}
.so-import-status {display:inline-block;padding:4px 7px;border-radius:5px;background:#f1f5f9;color:#475569;font-size:11px;font-weight:700}
.so-import-status.ready {background:#dcfce7;color:#166534}
.so-import-status.choose_so_line {background:#fff7ed;color:#9a3412}
.so-import-reason {display:block;color:#64748b;margin-top:3px}
.so-import-footer {display:flex;align-items:center;justify-content:flex-end;gap:18px;padding:17px 26px 22px}
.so-import-instructions {background:#f8fafc;border-radius:8px;margin:12px 26px 22px;padding:14px;color:#64748b}
@media(max-width:720px){.so-import-files{grid-template-columns:1fr}.so-import-backdrop{padding:6px}.so-import-top{padding:16px}.so-import-files,.so-import-actions,.so-import-stats,.so-import-table-top{padding-left:16px;padding-right:16px}.so-import-scroll{margin:0 16px}}
</style>

<style scoped>
/* NMTG_SO_IMPORT_PRIMEVUE_V2 */

.so-import-file-title {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.so-import-file-title strong {
  color: #17345b;
  font-size: 13px;
}

.so-import-file-title small {
  color: #64748b;
  font-size: 11px;
}

.so-import-prime-upload {
  width: 100%;
  min-width: 0;
}

.so-import-prime-upload :deep(.p-fileupload-header) {
  padding: 9px 11px;
  border: 1px solid #dbe5f0;
  border-bottom: 0;
  background: #ffffff;
}

.so-import-prime-upload :deep(.p-fileupload-content) {
  min-height: 95px;
  padding: 12px;
  border: 1px solid #dbe5f0;
  background: #f8fbff;
}

.so-import-prime-upload :deep(.p-button) {
  font-size: 12px;
  font-weight: 600;
}

.so-import-drop-hint {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 9px;
  color: #64748b;
  font-size: 12px;
  text-align: center;
  min-height: 65px;
}

.so-import-drop-hint .pi {
  color: #3b82f6;
  font-size: 25px;
}

.so-import-test-warning {
  margin: 10px 26px;
  padding: 12px;
  background: #fff7ed;
  border: 1px solid #fed7aa;
  border-radius: 8px;
  color: #9a3412;
  font-weight: 600;
}
</style>
<style scoped>
/* NMTG_SO_IMPORT_COMPACT_V3 */
.so-import-dialog {
  display: flex !important;
  flex-direction: column;
  max-height: calc(100vh - 32px) !important;
  overflow: hidden !important;
}
.so-import-top {
  flex-shrink: 0;
  padding: 15px 22px 12px !important;
}
.so-import-top h2 {
  font-size: 20px !important;
}
.so-import-files {
  flex-shrink: 0;
  gap: 12px !important;
  padding: 12px 22px 6px !important;
}
.so-import-file {
  border: 1px solid #dbe4ef !important;
  border-radius: 12px !important;
  background: #fff !important;
  padding: 13px !important;
  display: flex !important;
  flex-direction: column !important;
  gap: 12px !important;
}
.so-import-file-head {
  display: flex;
  align-items: center;
  gap: 10px;
}
.so-import-file-head > div {
  display: flex;
  flex-direction: column;
  gap: 3px;
  flex: 1;
  min-width: 0;
}
.so-import-file-head strong {
  color: #19375a;
  font-size: 13px;
}
.so-import-file-head small {
  color: #64748b;
  font-size: 11px;
}
.so-import-step, .so-import-format {
  display: inline-flex !important;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.so-import-step {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: #eaf3ff;
  color: #1767bd;
  font-weight: 800;
}
.so-import-format {
  border-radius: 5px;
  background: #f1f5f9;
  padding: 5px 7px;
  color: #52637a;
  font-size: 10px;
  font-weight: 700;
}
.so-import-file-line {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.so-import-file-meta {
  display: block !important;
  flex: 1;
  color: #52637a;
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.so-import-remove {
  border: 0;
  background: transparent;
  color: #c2413b;
  font-size: 11px;
  cursor: pointer;
}
.so-import-prime-upload :deep(.p-button) {
  font-size: 12px !important;
  padding: 9px 12px !important;
  border-radius: 8px !important;
  white-space: nowrap;
}
.so-import-file-summary {
  margin: 10px 22px 0;
  padding: 10px 12px;
  border: 1px solid #c9e5d4;
  border-radius: 9px;
  background: #f5fbf7;
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: #286044;
}
.so-import-file-summary span {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
.so-import-file-summary button {
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 6px 10px;
  background: #fff;
  cursor: pointer;
  white-space: nowrap;
}
.so-import-actions, .so-import-stats, .so-import-table-top {
  padding-left: 22px !important;
  padding-right: 22px !important;
  flex-shrink: 0;
}
.so-import-scroll {
  flex: 1 1 280px;
  min-height: 150px;
  max-height: none !important;
  margin: 0 22px !important;
  overflow: auto;
}
.so-import-footer {
  flex-shrink: 0;
  padding: 12px 22px !important;
  border-top: 1px solid #e2e8f0;
  background: white;
}
.so-import-test-copy {
  margin: 5px 22px 9px;
  padding: 9px 12px;
  background: #fff7ed;
  border: 1px solid #fed7aa;
  border-radius: 8px;
  color: #9a3412;
  font-size: 12px;
  font-weight: 600;
}
@media (max-width: 800px) {
  .so-import-dialog {
    overflow-y: auto !important;
  }
  .so-import-files {
    grid-template-columns: 1fr !important;
  }
  .so-import-scroll {
    min-height: 220px;
    max-height: 40vh !important;
  }
}
</style>
