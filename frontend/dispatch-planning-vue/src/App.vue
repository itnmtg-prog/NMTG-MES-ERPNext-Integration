<script setup>
import {
    onMounted as nmtgMobileMounted,
    onBeforeUnmount as nmtgMobileUnmount
} from "vue";
import { onBeforeUnmount as nmtgToolbarUnmount } from "vue";
// NMTG_DISPATCH_NATIVE_TABLE_V1
import NMTGNativeTable from "./shared/NMTGNativeTable.vue";
// NMTG_DISPATCH_TRACE_CLEANUP_V1
import DatePicker from 'primevue/datepicker';
// NMTG_PD_CALENDAR_LAYER_V5

// NMTG_DISPATCH_PRODUCT_SIZE_V1

import { ref, computed, watch, onMounted, nextTick } from 'vue';
import Button from 'primevue/button';
import InputText from 'primevue/inputtext';
import Tag from 'primevue/tag';
import Select from 'primevue/select';
import DepartmentWorkspace from './components/DepartmentWorkspace.vue';
import DispatchSoBatchAllocator from './components/DispatchSoBatchAllocator.vue';
import UnallocatedSalesOrders from './components/UnallocatedSalesOrders.vue'; // NMTG_UNALLOCATED_SO_TAB_UI_V1 // NMTG_SO_BATCH_UI_V1
import DispatchSoTwoFileUpload from './components/DispatchSoTwoFileUpload.vue';
import PartialBillingCell from './components/PartialBillingCell.vue';
import PartialBillingDrawer from './components/PartialBillingDrawer.vue';
import FGDepartmentJourney from './components/FGDepartmentJourney.vue';
import './fg-journey-polish.css';
import './dispatch-so-wo-ui-polish.css'; // NMTG_DISPATCH_SO_WO_UI_POLISH_V3
import AssignedSoDrawer from './components/AssignedSoDrawer.vue';
import AssignedSoActions from './components/AssignedSoActions.vue';

const tab = ref('production');
const unallocatedTabOpen = ref(false);
const period = ref('daily');
const selectedDate = ref(new Date().toLocaleDateString('en-CA'));
const search = ref('');
const appliedGlobalSearch = ref('');
const showSearchRates = ref(false);

const rows = ref([]);
// NMTG_ADV_SO_ALLOC_V1: WO SO reservations split only planning rows.
const assignedSoAccess = ref({ view:false, edit:false });
const assignedSoDrawer = ref(null);
function openAssignedSo(mode,row) {
  if (!assignedSoAccess.value.edit) return;
  if (row.assignment_actions?.model === 'job_card_link') {
    assignedSoDrawer.value = { mode, nativeItemId:row.item_id, wo:row.work_order_no };
    return;
  }
  if (!row.allocation_id || row.assignment_actions?.disabled_reason) return;
  assignedSoDrawer.value = { mode, allocationId:row.allocation_id, wo:row.work_order_no };
}
function openWoAssignmentHistory(wo) {
  closeAssembly();
  assignedSoDrawer.value = { mode:'history', wo };
}
async function assignedSoSaved(result) {
  assignedSoDrawer.value = null;
  await load({ retainPage:true });
  window.ERP?.toast(['cancel','native_cancel'].includes(result.operation)
    ? `${result.returned_qty} Nos. returned to Advance Plan.`
    : `${result.transferred_qty} Nos. transferred to ${result.transfer.destination_so}.`, 'success');
}
const soAllocationEditable = ref(false);
// NMTG_INLINE_BILLING_CHIPS_UI_V1
const billingTermsEditable = ref(false);
const billingTermBusy = ref(false);
// NMTG_SO_IMPORT_SALES_KPI_V2
const soImportEditable = ref(false);
const soAllocationDialog = ref(null);
const soBatchTarget = ref(null);

async function onSoBatchSaved(result) {
  soBatchTarget.value = null;
  await load();
  const count = Number(result.count || 0);
  const qty = (result.assignments || []).reduce(
    (sum, a) => sum + Number(a.allocated_qty || 0), 0
  );
  notice.value = count + ' WO/SO allocations saved successfully. Total: ' + qty + ' Nos.';
}
// NMTG_UNALLOCATED_NATIVE_TOAST_V1
async function onUnallocatedWoSaved(result) {
  await load();

  const count = Number(result.count || 0);
  const qty = Number(result.qty || 0);

  notice.value =
    count + ' WO/SO allocations saved successfully. Total: ' +
    qty + ' Nos.';
}

const soAllocationNo = ref('');
const soAllocationQty = ref('');
// NMTG_ADVANCE_PERIOD_V6: Delivery date belongs to the assigned SO portion.
const soAllocationDate = ref('');

// NMTG_SO_CALENDAR_V6_2_FIX
const soAllocationCalendarValue = computed({
  get() {
    const raw = String(soAllocationDate.value || '').slice(0, 10);
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw);
    if (!match) return null;

    const y = Number(match[1]);
    const m = Number(match[2]);
    const d = Number(match[3]);
    const result = new Date(y, m - 1, d);

    if (result.getFullYear() !== y ||
        result.getMonth() !== m - 1 ||
        result.getDate() !== d) return null;

    return result;
  },
  set(date) {
    if (!(date instanceof Date) || isNaN(date.getTime())) {
      soAllocationDate.value = '';
      return;
    }

    const y = date.getFullYear();
    const m = String(date.getMonth() + 1).padStart(2, '0');
    const d = String(date.getDate()).padStart(2, '0');

    soAllocationDate.value = `${y}-${m}-${d}`;
  }
});
// NMTG_SO_MODAL_INTERACTION_FIX_V6_1: browser date-picker trigger.
const soAllocationDateInput = ref(null);
function openSoAllocationCalendar() {
  const input = soAllocationDateInput.value;
  if (!input) return;
  try {
    if (typeof input.showPicker === 'function') {
      input.showPicker();
      return;
    }
  } catch (_) {
    // Fallback for browsers that do not expose showPicker().
  }
  input.focus();
  input.click();
}
// NMTG_ADV_SO_CUSTOMER_V2: Searchable customer dropdown (existing Job Cards).
const soCustomerName = ref('');
const soCustomerOptions = ref([]);
const soCustomerLoading = ref(false);
const soCustomerError = ref('');
let soCustomerRequestId = 0;
let soCustomerTimer = null;
async function loadSoCustomers(q = '') {
  const id = ++soCustomerRequestId;
  soCustomerLoading.value = true;
  soCustomerError.value = '';
  try {
    const response = await fetch(
      '/api/dispatch-planning/so-allocation-customers?q=' + encodeURIComponent(q),
      { credentials: 'same-origin', cache: 'no-store' }
    );
    const data = await response.json();
    if (!response.ok || !data.success) throw Error(data.error || 'Customers could not be loaded');
    if (id !== soCustomerRequestId) return;
    soCustomerOptions.value = Array.isArray(data.data) ? data.data : [];
  } catch (e) {
    if (id !== soCustomerRequestId) return;
    soCustomerError.value = e.message;
  } finally {
    if (id === soCustomerRequestId) soCustomerLoading.value = false;
  }
}
function filterSoCustomers(event) {
  if (soCustomerTimer) clearTimeout(soCustomerTimer);
  const q = String(event?.value || '').trim();
  soCustomerTimer = setTimeout(() => loadSoCustomers(q), 200);
}
// NMTG_SO_SOURCE_MATCH_V1 -- Excel-backed exact FG model+size matches.
const soSourceRows = ref([]);
const soSourceSelected = ref('');
// NMTG_DISPATCH_SO_WO_SUGGESTION_UI_V1 -- read-only suggestions; assignment is user confirmed.
const soWoSuggestions = ref([]);
const soWoSelected = ref('');
const soWoRemaining = ref(null);
const soWoBusy = ref(false);
const soWoError = ref('');
let soWoRequestId = 0;
const selectedSoWo = computed(() => soWoSuggestions.value.find(
  w => String(w.fg_item_id) === String(soWoSelected.value)
) || null);
const soEffectiveMaxQty = computed(() => {
  const source = soSourceRows.value.find(x => String(x.id) === String(soSourceSelected.value));
  if (!source || !selectedSoWo.value) return 0;
  return Math.max(0, Math.min(
    Number(source.available_qty || 0),
    Number(soWoRemaining.value ?? 0),
    Number(selectedSoWo.value.wo_available_qty || 0)
  ));
});
function clearSoWoSuggestions() {
  soWoRequestId++;
  soWoSuggestions.value = [];
  soWoSelected.value = '';
  soWoRemaining.value = null;
  soWoBusy.value = false;
  soWoError.value = '';
}
async function loadSoWoSuggestions(itemId, lineId) {
  const requestId = ++soWoRequestId;
  soWoSuggestions.value = [];
  soWoSelected.value = '';
  soWoRemaining.value = null;
  soWoError.value = '';
  soWoBusy.value = true;
  try {
    const params = new URLSearchParams({ item_id: String(itemId), source_line_id: String(lineId) });
    const response = await fetch('/api/dispatch-planning/so-source/suggest-wos?' + params, {
      credentials: 'same-origin', cache: 'no-store'
    });
    const data = await response.json();
    if (!response.ok || !data.success) throw Error(data.error || 'Could not load eligible WOs');
    if (requestId !== soWoRequestId) return;
    soWoSuggestions.value = Array.isArray(data.suggested_wos) ? data.suggested_wos : [];
    soWoRemaining.value = Number(data.so_remaining_qty || 0);
    // The WO from whose Advance Plan row the modal opened is the initial choice,
    // but the operator must still press Assign SO to create an allocation.
    const current = soWoSuggestions.value.find(w => String(w.fg_item_id) === String(itemId));
    if (current) soWoSelected.value = String(current.fg_item_id);

    if (!soWoSuggestions.value.length) {
      soWoError.value = 'No eligible WO is currently available for this SO line.';
    }
    soAllocationQty.value = selectedSoWo.value
      ? String(Math.min(Number(soAllocationQty.value || soEffectiveMaxQty.value), soEffectiveMaxQty.value))
      : '';
  } catch (error) {
    if (requestId !== soWoRequestId) return;
    soWoError.value = error.message || 'WO suggestions failed';
  } finally {
    if (requestId === soWoRequestId) soWoBusy.value = false;
  }
}
function selectSuggestedWo(wo) {
  soWoSelected.value = String(wo.fg_item_id);
  soWoError.value = '';
  soAllocationQty.value = String(Math.min(
    Number(soWoRemaining.value || 0), Number(wo.wo_available_qty || 0)
  ));
  soAllocationError.value = '';
}
const soSourceBusy = ref(false);
const soSourceUploadBusy = ref(false);
const soSourceError = ref('');
const soSourceInfo = ref('');
const soSourceContext = ref('');
// Modal UI: only filters the already approved SO source options.
const soSourceSearch = ref('');
const soSourceFilteredRows = computed(() => {
  const query = soSourceSearch.value.toLowerCase().trim();
  if (!query) return soSourceRows.value;
  return soSourceRows.value.filter(row =>
    (String(row.so_no || '') + ' ' + String(row.customer_name || '')).toLowerCase().includes(query)
  );
});
watch(soAllocationDialog, () => { soSourceSearch.value = ''; });
let soSourceRequestId = 0;

async function loadSoSourceMatches(itemId) {
  const requestId = ++soSourceRequestId;
  soSourceBusy.value = true;
  soSourceError.value = '';
  try {
    const response = await fetch(
      '/api/dispatch-planning/so-source/matches?item_id=' + encodeURIComponent(itemId),
      { credentials: 'same-origin', cache: 'no-store' }
    );
    const data = await response.json();
    if (!response.ok || !data.success) throw Error(data.error || 'Could not find matching SOs');
    if (requestId !== soSourceRequestId) return;
    soSourceRows.value = Array.isArray(data.options) ? data.options : [];
    soSourceContext.value = String(data.item_code || '') + ' / ' + String(data.model || '') + ' / ' + String(data.size || '');
    soSourceInfo.value = data.batch_id
      ? soSourceRows.value.length + ' matching SO lines in ' + data.source_name + '.'
      : 'Upload the Sales Order Due with rate.xlsx file to enable SO suggestions.';
  } catch (error) {
    if (requestId !== soSourceRequestId) return;
    soSourceError.value = error.message || 'Could not load Sales Orders';
  } finally {
    if (requestId === soSourceRequestId) soSourceBusy.value = false;
  }
}

async function uploadSoSourceExcel(event) {
  const file = event?.target?.files?.[0];
  if (!file || soSourceUploadBusy.value || !soAllocationDialog.value) return;
  soSourceUploadBusy.value = true;
  soSourceError.value = '';
  try {
    const body = new FormData();
    body.append('file', file);
    const response = await fetch('/api/dispatch-planning/so-source/upload', {
      method: 'POST', credentials: 'same-origin', body
    });
    const result = await response.json();
    if (!response.ok || !result.success) throw Error(result.error || 'Could not upload SO Excel');
    soSourceInfo.value = result.count + ' SO lines saved. ' + result.matchable + ' have model, size, due qty and DD.';
    await loadSoSourceMatches(soAllocationDialog.value.item_id);
  } catch (error) {
    soSourceError.value = error.message || 'Could not upload SO Excel';
  } finally {
    soSourceUploadBusy.value = false;
    if (event?.target) event.target.value = '';
  }
}

function chooseSoSourceLine() {
  clearSoWoSuggestions();
  const line = soSourceRows.value.find(x => String(x.id) === String(soSourceSelected.value));
  if (!line || !soAllocationDialog.value) return;
  loadSoWoSuggestions(soAllocationDialog.value.item_id, line.id);
  soAllocationNo.value = String(line.so_no);
  soAllocationQty.value = String(Math.min(Number(line.available_qty || 0), soAllocationMaxQty.value));
  soCustomerName.value = String(line.customer_name);
  soCustomerOptions.value = [String(line.customer_name)];
  soAllocationDate.value = String(line.delivery_date || '').slice(0, 10);
  soAllocationError.value = '';
}

const soAllocationBusy = ref(false);
const soAllocationError = ref('');

function uploadedSearchRow(source) {
  return {
    view_key: 'source:' + source.source + ':' + source.source_id,
    source_readonly: true,
    source_detail: [source.source, source.review].filter(Boolean).join(' | '),
    allocation_kind: source.review ? 'Review Required' : 'Uploaded / Unlinked',
    so_no: source.so_no,
    so_date: source.so_date,
    so_report_qty: source.so_qty ?? source.due_qty,
    source_due_quantity: source.so_qty == null && source.due_qty != null,
    work_order_no: source.work_order_no,
    parent_code: source.item_code,
    customer_name: source.customer_name,
    assembly_name: source.item_description,
    product_size: source.size_description,
    delivery_date: source.delivery_date,
    unit_rate: source.unit_rate
  };
}

function expandSoPlanningRows(source, assignmentAccess) {
  return source.flatMap(base => {
    const allocations = base.so_allocations || [];
    const native = base.native_release;
    if (!allocations.length && !native) {
      return [{
        ...base,
        allocation_qty: base.calculated_fg_qty,
        allocation_split: false,
        view_key: String(base.item_id) + ':base'
      }];
    }
    const shared = {
      ...base,
      allocation_split: true,
      sales_source: null,
    partial_billing_status: 'RECONCILIATION',
    partial_billing_status_label: base.billing_can_bill ? 'SO Billing' : base.partial_billing_status_label,
      partial_billed_qty: null,
      partial_billing_remaining: null,
      partial_billed_amount: null
    };
    const result = allocations.map(a => ({
      ...shared,
      view_key: String(base.item_id) + ':so:' + a.id,
      so_no: a.so_no,
      customer_name: a.customer_name || '',
      unit_rate: a.unit_rate ?? null,
      delivery_date: a.delivery_date || null,
      // NMTG_RECORD_IMPORTED_DATES_UI_V1
      so_date: a.so_date || null,
      billing_term: a.billing_term ?? null,
      so_report_qty: a.so_report_qty ?? null,
      source_delivery_date: a.source_delivery_date || null,
      source_dd_ambiguous: Boolean(a.source_dd_ambiguous),
      allocation_date: a.delivery_date || (native ? base.delivery_date : null) || null,
      allocation_kind: 'SO Assigned',
      assignment_actions: native ? {model:'dispatch_allocation', disabled_reason:
        assignmentAccess.edit ? (base.allocation_error || '') : 'You do not have permission to edit or cancel SO assignments.'
      } : base.assignment_actions,
      allocation_id: a.id,
      allocation_qty: a.qty,
      calculated_fg_qty: a.qty
    }));
    if (native?.assigned_qty > 0) {
      result.unshift({
        ...shared,
        view_key: String(base.item_id) + ':native',
        allocation_qty: native.assigned_qty,
        calculated_fg_qty: native.assigned_qty
      });
    }
    if (base.allocation_available > 0) {
      result.push({
        ...shared,
        view_key: String(base.item_id) + ':advance',
        so_no: '',
        customer_name: native ? 'Advance Plan' : '',
        so_report_qty: null,
        so_date: null,
        source_delivery_date: null,
        unit_rate: null,
        allocation_kind: 'Advance Plan',
        allocation_id: null,
        allocation_qty: base.allocation_available,
        calculated_fg_qty: base.allocation_available
      });
    }
    return result;
  });
}

function openSoAllocation(row) {
  if (!soAllocationEditable.value ||
      row.allocation_kind !== 'Advance Plan' ||
      Number(row.allocation_qty) <= 0) return;

  soBatchTarget.value = { ...row };
}
// NMTG_ADV_SO_EDIT_V3: Edit the saved SO, customer and qty in the same modal.
const soAllocationIsEdit = computed(() => !!soAllocationDialog.value?.allocation_id);
const soAllocationMaxQty = computed(() => {
  const row = soAllocationDialog.value;
  if (!row) return 0;
  return Number(row.allocation_qty || 0) +
    (row.allocation_id ? Number(row.allocation_available || 0) : 0);
});
function closeSoAllocation() {
  if (!soAllocationBusy.value) {
    if (soCustomerTimer) clearTimeout(soCustomerTimer);
    soCustomerRequestId++;
    soSourceRequestId++;
    clearSoWoSuggestions();
    soSourceSelected.value = '';
    soAllocationDialog.value = null;
  }
}
async function saveSoAllocation() {
  const row = soAllocationDialog.value;
  if (!row || soAllocationBusy.value) return;
  const qty = Number(soAllocationQty.value);
  const no = String(soAllocationNo.value || '').trim();
  const customerName = String(soCustomerName.value || '').trim();
  const editing = soAllocationIsEdit.value;
  const maxQty = (!editing && soSourceSelected.value) ? soEffectiveMaxQty.value : soAllocationMaxQty.value;
  if (!no || no.length > 64 || !Number.isSafeInteger(qty) || qty < 1 || qty > maxQty) {
    soAllocationError.value = 'Enter an SO number and a whole quantity within the available WO capacity.';
    return;
  }
  if (!customerName) {
    soAllocationError.value = 'Select a customer name from the dropdown.';
    return;
  }
  const deliveryDate = String(soAllocationDate.value || '').slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(deliveryDate)) {
    soAllocationError.value = 'Select the SO delivery date for Daily / Weekly / Monthly planning.';
    return;
  }
  if (!editing && soSourceRows.value.length && !soSourceSelected.value) {
    soAllocationError.value = 'Select a matching SO from the uploaded Excel file.';
    return;
  }
  if (soSourceSelected.value) {
    if (soWoBusy.value || soWoError.value || !selectedSoWo.value) {
      soAllocationError.value = 'Choose a verified eligible WO. Reload SO matches if suggestions failed.';
      return;
    }
    const line = soSourceRows.value.find(x => String(x.id) === String(soSourceSelected.value));
    // NMTG_MULTI_SO_ALLOC_V1: Allocate the selected WO.
    const chosenWo = selectedSoWo.value;
    if (!chosenWo) {
      soAllocationError.value = 'Select an eligible Work Order first.';
      return;
    }
    if (!line || editing || qty > Number(line.available_qty)) {
      soAllocationError.value = 'Invalid or insufficient source SO quantity; reload the matches.';
      return;
    }
    soAllocationBusy.value = true;
    soAllocationError.value = '';
    try {
      const response = await fetch('/api/dispatch-planning/so-source/assign', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ item_id: Number(chosenWo.fg_item_id), source_line_id: Number(line.id), qty })
      });
      const result = await response.json();
      if (!response.ok || !result.success) throw Error(result.error || 'SO allocation failed');
      const assignedWoNo = String(selectedSoWo.value?.work_order_no || '');
      soAllocationDialog.value = null;
      await load();
      notice.value = 'SO ' + result.so_no + ' / ' + result.customer_name + ': ' + qty
        + ' Nos. assigned to WO ' + assignedWoNo + '; '
        + result.remaining_qty + ' Nos. remain in Advance Plan.';
    } catch (error) {
      soAllocationError.value = error.message || 'Could not assign SO';
    } finally {
      soAllocationBusy.value = false;
    }
    return;
  }
  soAllocationBusy.value = true;
  soAllocationError.value = '';
  try {
    const payload = {
      item_id: row.item_id, so_no: no, customer_name: customerName,
      qty, delivery_date: deliveryDate
    };
    if (editing) {
      payload.expected_so_no = row.so_no;
      payload.expected_customer_name = row.customer_name || '';
      payload.expected_qty = row.allocation_qty;
      payload.expected_delivery_date = row.allocation_date || '';
    }
    const url = '/api/dispatch-planning/so-allocations' +
      (editing ? '/' + row.allocation_id : '');
    const resp = await fetch(url, {
      method: editing ? 'PUT' : 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) throw Error(data.error || 'SO allocation could not be saved');
    soAllocationDialog.value = null;
    await load();
    notice.value = 'SO ' + no + ' / ' + customerName + ': ' + qty
      + ' Nos. ' + (editing ? 'updated' : 'assigned') + ' for WO ' + row.work_order_no
      + ' (delivery ' + formatDispatchDate(deliveryDate) + '); '
      + data.remaining_qty + ' Nos. remain advance planned.';
  } catch (e) { soAllocationError.value = e.message; }
  finally { soAllocationBusy.value = false; }
}
const loading = ref(true);
const error = ref('');
const notice = ref('');
const saving = ref({});
const permissions = ref({});

// NMTG_ROLE_WORKSPACE_INTEGRATION_V1
const workspaceDepartment = ref('');
// NMTG_FG_JOURNEY_PREVIEW_V2
// NMTG_DISPATCH_SEPARATE_VIEWS_V1
const dispatchPageKind = (() => {
  const pathname = window.location.pathname.replace(/\/+$/, '');
  return pathname === '/dispatch-planning/records'
    ? 'records'
    : 'traceability';
})();

const fgJourneyPreview = ref(
  dispatchPageKind === 'traceability'
);

// NMTG_FG_JOURNEY_LIVE_V1
// NMTG_FG_SEARCH_FIRST_V1
const journeyInputId = ref('');

// NMTG_FG_JOURNEY_SEARCH_UI_V1
const journeySearch = ref('');
const journeySearchResults = ref([]);
// NMTG_UPLOADED_SOURCE_UI_V1
const uploadedWoRows = ref([]);
const uploadedSoRows = ref([]);
const importedTraceability = window.location.pathname.replace(/\/+$/, '') === '/dispatch-planning/traceability';
const importedTraceabilityUrl = '/api/dispatch-planning/traceability/imports';
const importedJourneyRef = ref('');
const importedMetadataByFg = ref(new Map());
function importKey(...values) {
  return JSON.stringify(values.map(value => String(value ?? '').trim().toUpperCase()));
}

const importedSoChoices = computed(() => {
  if (importedTraceability) {
    return uploadedSoRows.value.flatMap(record => {
      const links = Array.isArray(record.linked_fgs) ? record.linked_fgs : [];
      return links.length ? links.map(fg => ({ record, fg })) : [{ record, fg: null }];
    });
  }
  const represented = new Set(journeySearchResults.value.map(fg => importKey(fg.so_no, fg.item_id)));
  for (const record of uploadedWoRows.value) {
    if (record.jms_fg_item_id) represented.add(importKey(record.so_no, record.jms_fg_item_id));
  }

  return uploadedSoRows.value.flatMap(record => {
    const links = Array.isArray(record.linked_fgs) ? record.linked_fgs.filter(fg => fg?.item_id) : [];
    if (!links.length) return [{ record, fg: null }];

    return links.flatMap(fg => {
      const key = importKey(record.so_no, fg.item_id);
      if (represented.has(key)) return [];
      represented.add(key);
      return [{ record, fg }];
    });
  });
});

function importedSourceRows(data, jmsRecords) {
  if (importedTraceability) {
    const work = Array.isArray(data.wo_records) ? data.wo_records : [];
    const sales = Array.isArray(data.so_records) ? data.so_records : [];
    const sourcesByFg = new Map();
    const normalIds = new Set(jmsRecords.map(record => record.item_id));
    for (const record of [...work, ...sales]) {
      for (const fg of record.linked_fgs || []) {
        const records = sourcesByFg.get(fg.item_id) || [];
        records.push(record);
        sourcesByFg.set(fg.item_id, records);
      }
    }

    // A native result represents one corresponding imported line. Keep
    // distinct lines selectable when they share the same verified FG.
    importedMetadataByFg.value = new Map([...sourcesByFg]
      .filter(([, records]) => records.length === 1)
      .map(([itemId, records]) => [itemId, records[0]]));
    function visibleLinks(record) {
      return (record.linked_fgs || []).filter(fg =>
        !normalIds.has(fg.item_id) || sourcesByFg.get(fg.item_id).length > 1);
    }
    const workOrders = work.flatMap(record => {
      if (!record.linked_fgs?.length) return [record];
      const links = visibleLinks(record);
      return links.length ? [{ ...record, visible_links: links }] : [];
    });
    const salesOrders = sales.flatMap(record => {
      if (!record.linked_fgs?.length) return [record];
      const links = visibleLinks(record);
      return links.length ? [{ ...record, linked_fgs: links }] : [];
    });
    return { workOrders, salesOrders };
  }

  const jmsKeys = new Set(jmsRecords.map(fg => importKey(fg.so_no, fg.item_id)));
  const woRecords = Array.isArray(data.wo_records) ? data.wo_records : [];
  const soRecords = Array.isArray(data.so_records) ? data.so_records : [];
  const seenWorkOrders = new Set();

  const workOrders = woRecords.filter(record => {
    if (record.jms_fg_item_id && jmsKeys.has(importKey(record.so_no, record.jms_fg_item_id))) {
      return false;
    }
    const key = importKey(record.so_no, record.work_order_no, record.item_code || record.item_description);
    if (seenWorkOrders.has(key)) return false;
    seenWorkOrders.add(key);
    return true;
  });

  const linesByProduct = new Map();
  for (const record of soRecords) {
    if (!record.so_no || !record.item_code) continue;
    const key = importKey(record.so_no, record.item_code);
    const lines = linesByProduct.get(key) || [];
    lines.push(record);
    linesByProduct.set(key, lines);
  }
  const mappedLines = new Set();
  for (const order of workOrders) {
    const lines = linesByProduct.get(importKey(order.so_no, order.item_code));
    if (lines?.length !== 1) continue;
    order.importedSo = lines[0];
    mappedLines.add(lines[0]);
  }

  return {
    workOrders,
    salesOrders: soRecords.filter(record =>
      !mappedLines.has(record) || (Array.isArray(record.linked_fgs) && record.linked_fgs.length > 0))
  };
}
const journeyChoices = computed(() => [
  ...journeySearchResults.value.map(fg => () => selectJourneySearchResult(fg)),
  ...uploadedWoRows.value.map(record => () => openUploadedSourceJourney(record)),
  ...importedSoChoices.value.map(({ record, fg }) => () => openImportedSo(record, fg))
]);
const selectedImportedSo = ref(null);
const uploadedSoTruncated = ref(false);
const showImportedSoRates = ref(false);
const uploadedSearchTerm = ref('');
const uploadedLookupError = ref('');
const journeySearchLoading = ref(false);
const journeySearchError = ref('');
const journeySearchOpen = ref(false);
// NMTG_FG_SEARCH_KEYBOARD_WO_V1
const journeySearchActiveIndex = ref(-1);
let journeySearchSequence = 0;
let journeySearchTimer = null;
// NMTG_SEARCH_SCOPE_V1
const journeyScope = ref('all');
function setJourneyScope(v) {
  journeyScope.value = v;
  if (String(journeySearch.value || '').trim().length >= 2) {
    searchFgJourney();
  }
}

// NMTG_SEARCH_DEDUPE_V1
let lastIssuedSearch = '';
let lastIssuedAt = 0;
async function searchFgJourney() {
  const query = String(journeySearch.value || '').trim();
  if (query.length >= 2 && query === lastIssuedSearch && Date.now() - lastIssuedAt < 2000) return;
  if (query.length >= 2) { lastIssuedSearch = query; lastIssuedAt = Date.now(); }
  const requestId = ++journeySearchSequence;

  if (query.length < 2) {
    journeySearchLoading.value = false;
    uploadedWoRows.value = [];
    uploadedSoRows.value = [];
    uploadedSoTruncated.value = false;
    uploadedLookupError.value = '';
    uploadedSearchTerm.value = '';
    journeySearchResults.value = [];
    journeySearchOpen.value = false;
    journeySearchError.value = '';
    return;
  }

  journeySearchLoading.value = true;
  journeySearchError.value = '';
  journeySearchOpen.value = true;

  try {
    const params = new URLSearchParams({ q: query, scope: journeyScope.value });

    const response = await fetch(
      '/api/dispatch-planning/fg-search?' + params,
      {
        method: 'GET',
        credentials: 'same-origin',
        cache: 'no-store'
      }
    );

    const contentType =
      response.headers.get('content-type') || '';

    if (!contentType.includes('application/json')) {
      throw new Error(
        'FG Search API returned HTTP ' + response.status
      );
    }

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw new Error(
        result.error || 'Unable to search FG records.'
      );
    }

    if (requestId !== journeySearchSequence) return;

    journeySearchResults.value = Array.isArray(result.data)
      ? result.data
      : [];

    // Uploaded source records never become JMS FG identities.
    uploadedSearchTerm.value = query;
    try {
      const sourceResponse = await fetch(
        (importedTraceability ? importedTraceabilityUrl : '/api/dispatch-planning/uploaded-search') + '?' + params,
        {
          method: 'GET',
          credentials: 'same-origin',
          cache: 'no-store'
        }
      );
      const sourceData = await sourceResponse.json();

      if (!sourceResponse.ok || !sourceData.success) {
        throw new Error(
          sourceData.error || 'Uploaded source search failed'
        );
      }

      if (requestId !== journeySearchSequence) return;

      const { workOrders, salesOrders } = importedSourceRows(sourceData, journeySearchResults.value);
      uploadedWoRows.value = workOrders;
      uploadedSoRows.value = salesOrders;
      uploadedSoTruncated.value = Boolean(sourceData.so_truncated);
      showImportedSoRates.value = Boolean(sourceData.show_so_rates);
      uploadedLookupError.value = '';
    } catch (sourceError) {
      if (requestId !== journeySearchSequence) return;
      uploadedWoRows.value = [];
      uploadedSoRows.value = [];
      uploadedSoTruncated.value = false;
      uploadedLookupError.value =
        sourceError.message || 'Uploaded source search failed';
    }

    journeySearchActiveIndex.value = -1;

    const normalizedQuery = query.toUpperCase();
    const exactWoMatches = journeySearchResults.value.filter(
      record => String(record.work_order_no || '').trim()
        .toUpperCase() === normalizedQuery
    );

    // Prefer a real JMS Job Card when available.
    if (exactWoMatches.length === 1) {
      selectJourneySearchResult(exactWoMatches[0]);
    } else if (exactWoMatches.length === 0) {
      const uploadedMatches = uploadedWoRows.value.filter(
        row => String(row.work_order_no || '').trim()
          .toUpperCase() === normalizedQuery
      );

      if (uploadedMatches.length === 1) {
        openUploadedSourceJourney(uploadedMatches[0]);
      }
    }

  } catch (err) {
    if (requestId !== journeySearchSequence) return;

    journeySearchError.value =
      err.message || 'FG search failed.';

    journeySearchResults.value = [];

  } finally {
    if (requestId === journeySearchSequence) {
      journeySearchLoading.value = false;
    }
  }
}

function onJourneySearchInput() {
  clearTimeout(journeySearchTimer);

  ++journeySearchSequence;

  selectedImportedSo.value = null;
  importedMetadataByFg.value = new Map();
  uploadedSoTruncated.value = false;
  uploadedWoRows.value = [];
  uploadedSoRows.value = [];
  uploadedLookupError.value = '';
  uploadedSearchTerm.value = '';
  journeySearchResults.value = [];
  journeySearchError.value = '';
  journeySearchActiveIndex.value = -1;

  if (String(journeySearch.value || '').trim().length < 2) {
    journeySearchOpen.value = false;
    journeySearchLoading.value = false;
    return;
  }

  journeySearchOpen.value = true;
  journeySearchLoading.value = true;

  journeySearchTimer = setTimeout(() => {
    searchFgJourney();
  }, 300);
}

// NMTG_FG_SEARCH_KEYBOARD_WO_V1
async function onJourneySearchKeydown(event) {
  const key = event.key;

  if (key === 'ArrowDown' || key === 'ArrowUp') {
    event.preventDefault();

    const count = journeyChoices.value.length;
    if (!count) return;

    journeySearchOpen.value = true;

    if (key === 'ArrowDown') {
      journeySearchActiveIndex.value =
        (journeySearchActiveIndex.value + 1) % count;
    } else {
      journeySearchActiveIndex.value =
        journeySearchActiveIndex.value < 0
          ? count - 1
          : (journeySearchActiveIndex.value - 1 + count) % count;
    }

    nextTick(() => {
      const list = document.querySelectorAll(
        '.nmtg-fgj-search-result'
      );
      list[journeySearchActiveIndex.value]?.scrollIntoView({
        block: 'nearest'
      });
    });

    return;
  }

  if (key !== 'Enter') return;

  event.preventDefault();

  const query = String(journeySearch.value || '').trim();
  if (query.length < 2) return;

  // Resolve an unfinished search before selecting.
  if (journeySearchLoading.value) {
    clearTimeout(journeySearchTimer);
    await searchFgJourney();
  }

  const choices = journeyChoices.value;
  if (journeySearchActiveIndex.value >= 0) {
    choices[journeySearchActiveIndex.value]?.();
    return;
  }

  const exactWoMatches = journeySearchResults.value.filter(
    record => String(record.work_order_no || '').trim()
      .toUpperCase() === query.toUpperCase()
  );
  if (exactWoMatches.length === 1) {
    selectJourneySearchResult(exactWoMatches[0]);
    return;
  }
  if (choices.length === 1) choices[0]();
}

function openImportedSo(record, fg) {
  if (fg) {
    selectJourneySearchResult(fg, record);
    return;
  }

  ++journeySearchSequence;
  ++journeyRequestId;
  clearTimeout(journeySearchTimer);

  selectedImportedSo.value = record;
  journeyInputId.value = '';
  importedJourneyRef.value = importedTraceability ? record.source_ref || '' : '';
  journeyFg.value = null;
  journeyData.value = null;
  journeyLoading.value = false;
  journeyError.value = '';
  journeySearchOpen.value = false;
  journeySearchLoading.value = false;
  journeySearchActiveIndex.value = -1;
  if (importedJourneyRef.value) loadImportedJourney();
}

async function loadImportedJourney() {
  const sourceRef = importedJourneyRef.value;
  if (!sourceRef) return;
  const requestId = ++journeyRequestId;
  const keepExisting = journeyFg.value?.source_ref === sourceRef;
  journeyLoading.value = !keepExisting;
  journeyError.value = '';
  try {
    const response = await fetch(importedTraceabilityUrl + '/' + sourceRef, { cache: 'no-store' });
    const result = await response.json();
    if (requestId !== journeyRequestId || importedJourneyRef.value !== sourceRef) return;
    if (!response.ok || !result.success) throw new Error(result.error || 'Unable to open the imported record.');
    if (result.linked_fgs?.length === 1) {
      selectJourneySearchResult(result.linked_fgs[0], result.imported);
      return;
    }
    if (!result.fg || !result.journey) throw new Error('Search again to select the verified JMS FG for this record.');
    // NMTG_JOURNEY_NO_CHURN_V1
    const nextImportedJourney = { ...result.journey, importedEditable: result.editable || {} };
    if (!journeyFg.value || JSON.stringify(journeyFg.value) !== JSON.stringify(result.fg)) {
      journeyFg.value = result.fg;
    }
    if (!journeyData.value || JSON.stringify(journeyData.value) !== JSON.stringify(nextImportedJourney)) {
      journeyData.value = nextImportedJourney;
    }
    selectedImportedSo.value = result.imported;
  } catch (error) {
    if (requestId === journeyRequestId && !keepExisting) journeyError.value = error.message;
  } finally {
    if (requestId === journeyRequestId) journeyLoading.value = false;
  }
}

function openUploadedSourceJourney(record) {
  if (!record || !record.source_id) return;

  if (importedTraceability) {
    openImportedSo(record, record.visible_links?.[0] || null);
    journeySearch.value = [record.work_order_no, record.so_no, record.item_code].filter(Boolean).join(' | ');
    return;
  }

  const { importedSo, ...workOrder } = record;
  const details = {
    ...importedSo,
    ...workOrder,
    source_filename: workOrder.source,
    customer_name: importedSo?.customer_name || workOrder.customer_name,
    so_qty: importedSo?.so_qty ?? workOrder.so_qty
  };
  const itemId = Number(record.jms_fg_item_id);
  const fg = Number(record.jms_group_count) === 1 && Number.isSafeInteger(itemId) && itemId > 0
    ? { item_id: itemId }
    : null;

  openImportedSo(details, fg);
  journeySearch.value = [record.work_order_no, record.so_no, record.item_code].filter(Boolean).join(' | ');
}

function selectJourneySearchResult(record, importedSo = null) {
  if (!record || !record.item_id) return;
  selectedImportedSo.value = importedSo || (importedTraceability
    ? importedMetadataByFg.value.get(record.item_id) || null : null);
  importedJourneyRef.value = '';

  ++journeySearchSequence;
  clearTimeout(journeySearchTimer);

  journeySearchOpen.value = false;
  journeySearchResults.value = [];
  journeySearchLoading.value = false;
  journeySearchActiveIndex.value = -1;

  journeyInputId.value = String(record.item_id);

  if (!importedSo) {
    journeySearch.value = [
      record.assembly_name,
      record.so_no,
      record.work_order_no
    ].filter(Boolean).join(' | ');
  }

  loadFgJourney();
}

const journeyFg = ref(null);
const journeyData = ref(null);
const journeyLoading = ref(false);
const journeyError = ref('');
let journeyRequestId = 0;

// NMTG_FG_LIVE_SYNC_V1
async function loadFgJourney() {
  if (importedJourneyRef.value) return loadImportedJourney();
  const itemId = String(journeyInputId.value || '').trim();

  const requestId = ++journeyRequestId;

  if (!/^[1-9][0-9]*$/.test(itemId)) {
    journeyError.value = 'Enter a valid positive FG item ID.';
    journeyFg.value = null;
    journeyData.value = null;
    journeyLoading.value = false;
    return;
  }

  const keepExisting = Boolean(
    journeyFg.value &&
    journeyData.value &&
    String(journeyFg.value.item_id) === itemId
  );

  journeyLoading.value = !keepExisting;
  journeyError.value = '';

  if (!keepExisting) {
    journeyFg.value = null;
    journeyData.value = null;
  }

  try {
    const response = await fetch(
      (dispatchPageKind === 'traceability'
        ? '/api/dispatch-planning/traceability/fg-journey/'
        : '/api/dispatch-planning/fg-journey/') + encodeURIComponent(itemId),
      {
        method: 'GET',
        credentials: 'same-origin',
        cache: 'no-store'
      }
    );

    const type = response.headers.get('content-type') || '';

    if (!type.includes('application/json')) {
      throw new Error(
        'Journey API returned non-JSON response (HTTP ' +
        response.status + ').'
      );
    }

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw new Error(
        result.error || 'Unable to load FG Journey.'
      );
    }

    if (
      requestId !== journeyRequestId ||
      String(journeyInputId.value || '').trim() !== itemId ||
      !fgJourneyPreview.value
    ) return;

    if (!result.fg || !result.journey) {
      throw new Error('Incomplete FG Journey response.');
    }

    // NMTG_JOURNEY_NO_CHURN_V1
    if (!journeyFg.value || JSON.stringify(journeyFg.value) !== JSON.stringify(result.fg)) {
      journeyFg.value = result.fg;
    }
    if (!journeyData.value || JSON.stringify(journeyData.value) !== JSON.stringify(result.journey)) {
      journeyData.value = result.journey;
    }
    journeyError.value = '';

  } catch (err) {
    if (requestId !== journeyRequestId) return;

    if (keepExisting) {
      // A transient refresh failure must not hide valid FG data.
      console.warn(
        'FG Journey refresh failed:',
        err.message || err
      );
    } else {
      journeyError.value =
        err.message || 'Unable to load FG Journey.';
      journeyFg.value = null;
      journeyData.value = null;
    }
  } finally {
    if (requestId === journeyRequestId) {
      journeyLoading.value = false;
    }
  }
}


// Permanent Dispatch Planning two-page navigation.
function openDepartmentTraceabilityPage() {
  window.location.assign('/dispatch-planning/traceability');
}

function openAllRecordsPage() {
  window.location.assign('/dispatch-planning/records');
}

function closeFgJourney() {
  ++journeyRequestId;
  fgJourneyPreview.value = false;
  journeyLoading.value = false;
  journeyError.value = '';
}


// NMTG_ADMIN_WORKSPACE_PREVIEW_V1
const workspaceAdminPreview = ref(false);

function selectWorkspacePreview(event) {
  if (!workspaceAdminPreview.value) return;

  const target = event.target.value;
  if (!['', 'ppc', 'quality', 'sales', 'assembly', 'packaging', 'store', 'fg_journey_preview'].includes(target)) {
    return;
  }

  closeAssembly();
  if (target === 'fg_journey_preview') {
    fgJourneyPreview.value = true;
    workspaceDepartment.value = '';
    loadFgJourney();
    return;
  }

  ++journeyRequestId;
  fgJourneyPreview.value = false;
  journeyLoading.value = false;
  workspaceDepartment.value = target;
}


const workspaceActive = computed(() =>
  ['ppc', 'quality', 'sales', 'assembly', 'packaging', 'store'].includes(
    workspaceDepartment.value
  )
);

async function loadWorkspaceIdentity() {
  try {
    const response = await fetch(
      '/api/dispatch-planning/workspace-identity',
      {
        credentials: 'same-origin',
        cache: 'no-store'
      }
    );

    if (!response.ok) {
      throw new Error('Workspace identity unavailable');
    }

    const identity = await response.json();

    if (!identity.success) {
      throw new Error(identity.error || 'Invalid workspace identity');
    }

    // Existing notification deep links retain their overview behavior.
    if (ddHasTarget) {
      workspaceDepartment.value = '';
      return;
    }

    const role = String(identity.role || '').toLowerCase();

    // Preview only for actual Admin role.
    // Special-user permission does not grant queue API access.
    workspaceAdminPreview.value =
      role === 'admin' && Boolean(identity.is_admin);

    const defaultWorkspace = String(
      identity.default_workspace || ''
    ).toLowerCase();

    const allowed = Array.isArray(identity.workspaces)
      ? identity.workspaces
      : [];

    if (
      !identity.is_admin &&
      ['ppc', 'quality', 'sales', 'assembly', 'packaging', 'store'].includes(role) &&
      defaultWorkspace === role &&
      allowed.includes(role)
    ) {
      workspaceDepartment.value = role;
    } else {
      workspaceDepartment.value = '';
    }

  } catch (error) {
    // Preserve the existing overview when identity is unavailable.
    // Server-side API permissions remain authoritative.
    workspaceDepartment.value = '';
    console.error('Workspace identity:', error);
  }
}

// NMTG_DISPATCH_PRODUCTION_DATE_V1
const productionDateEditable = ref(false);
// NMTG_DD_REPEAT_FUTURE_V1
const editingProductionDate = ref(null);
const editingProductionRow = ref(null);
const productionDateDraft = ref('');
const productionDateRemarkDraft = ref('');
const productionDateSaving = ref(false);


const productionCalendarValue = computed({
  get() {
    const text = String(productionDateDraft.value || '');
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);

    if (!match) return null;

    return new Date(
      Number(match[1]),
      Number(match[2]) - 1,
      Number(match[3])
    );
  },
  set(value) {
    if (!(value instanceof Date) || Number.isNaN(value.getTime())) {
      return;
    }

    productionDateDraft.value = [
      String(value.getFullYear()).padStart(4, '0'),
      String(value.getMonth() + 1).padStart(2, '0'),
      String(value.getDate()).padStart(2, '0')
    ].join('-');
  }
});

// NMTG_PD_MODAL_VISUAL_V9
const productionModalFont = ref('inherit');

function syncProductionModalFont() {
  const reference = document.querySelector(
    '.dispatch-v2-table'
  ) || document.querySelector('.dvv-table') || document.body;

  productionModalFont.value =
    window.getComputedStyle(reference).fontFamily;
}

// NMTG_PD_REMARK_VIEW_V12
const productionRemarkViewer = ref(null);

// NMTG_PD_REMARK_V131
function showProductionRemark(row, event, kind) {
  const rect = event.currentTarget.getBoundingClientRect();
  const width = 410;
  const left = Math.max(
    12,
    Math.min(rect.right - width, window.innerWidth - width - 12)
  );

  // NMTG_DELIVERY_REMARK_POPOVER_V1
  const isDelivery = kind === 'delivery';

  const note = String(
    (isDelivery
      ? row.delivery_date_remark
      : row.production_date_remark) || ''
  ).trim();

  productionRemarkViewer.value = {
    item_id: row.item_id,
    kind: isDelivery ? 'delivery' : 'production',
    title: isDelivery
      ? 'Delivery Date Remark'
      : 'Production Date Remark',
    date: isDelivery
      ? (row.delivery_date || '')
      : (row.production_date || row.delivery_date || ''),
    note,
    top: Math.min(rect.bottom + 8, window.innerHeight - 190),
    left
  };
}

function closeProductionRemark() {
  productionRemarkViewer.value = null;
}

function beginProductionDateEdit(row) {
  if (!productionDateEditable.value || productionDateSaving.value) return;
  syncProductionModalFont();
  editingProductionDate.value = row.item_id;
  editingProductionRow.value = row;
  productionDateDraft.value = row.production_date || row.delivery_date || '';
  productionDateRemarkDraft.value = '';
  error.value = '';
}

function cancelProductionDateEdit() {
  if (productionDateSaving.value) return;
  editingProductionDate.value = null;
  editingProductionRow.value = null;
  productionDateDraft.value = '';
  productionDateRemarkDraft.value = '';
}

async function saveProductionDate(row) {
  if (!productionDateEditable.value || productionDateSaving.value) return;

  if (!/^\d{4}-\d{2}-\d{2}$/.test(productionDateDraft.value)) {
    error.value = 'Select a valid Production Date.';
    return;
  }

  const previousProductionDate = String(
    row.production_date || row.delivery_date || ''
  ).slice(0, 10);

  const dateChanged =
    productionDateDraft.value !== previousProductionDate;

  const productionRemark =
    String(productionDateRemarkDraft.value || '').trim();

  if (dateChanged && !productionRemark) {
    error.value = 'Remark is mandatory when Production Date changes.';
    return;
  }

  if (productionRemark.length > 1000) {
    error.value = 'Remark cannot exceed 1000 characters.';
    return;
  }

  productionDateSaving.value = true;
  error.value = '';
  notice.value = '';

  try {
    const response = await fetch(
      '/api/dispatch-planning/production-date',
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          item_id: row.item_id,
          production_date: productionDateDraft.value,
          remark: productionRemark
        })
      }
    );

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw new Error(data.error || 'Production Date save failed');
    }

    row.production_date = data.production_date;
    editingProductionDate.value = null;
  editingProductionRow.value = null;
    productionDateRemarkDraft.value = '';
    row.production_date_remark = data.production_date_remark || '';
    await load();
    notice.value = 'Production Date saved successfully';
  } catch (e) {
    error.value = 'Production Date save failed: ' + e.message;
  } finally {
    productionDateSaving.value = false;
  }
}
// NMTG_DELIVERY_DATE_UI_V1
const editingDeliveryDate = ref(null);
const editingDeliveryRow = ref(null);
const deliveryDateDraft = ref('');
const deliveryDateRemarkDraft = ref('');
const deliveryDateSaving = ref(false);

const deliveryCalendarValue = computed({
  get() {
    const text = String(deliveryDateDraft.value || '');
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
    if (!match) return null;
    return new Date(
      Number(match[1]),
      Number(match[2]) - 1,
      Number(match[3])
    );
  },
  set(value) {
    if (!(value instanceof Date) || Number.isNaN(value.getTime())) {
      return;
    }
    deliveryDateDraft.value = [
      String(value.getFullYear()).padStart(4, '0'),
      String(value.getMonth() + 1).padStart(2, '0'),
      String(value.getDate()).padStart(2, '0')
    ].join('-');
  }
});

function beginDeliveryDateEdit(row) {
  if (deliveryDateSaving.value) return;
  editingDeliveryDate.value = row.item_id;
  editingDeliveryRow.value = row;
  deliveryDateDraft.value = String(row.delivery_date || '').slice(0, 10);
  deliveryDateRemarkDraft.value = '';
}

function cancelDeliveryDateEdit() {
  if (deliveryDateSaving.value) return;
  editingDeliveryDate.value = null;
  editingDeliveryRow.value = null;
  deliveryDateDraft.value = '';
  deliveryDateRemarkDraft.value = '';
}

async function saveDeliveryDate(row) {
  if (!row || deliveryDateSaving.value) return;

  if (!/^\d{4}-\d{2}-\d{2}$/.test(deliveryDateDraft.value)) {
    error.value = 'Select a valid Delivery Date.';
    return;
  }

  const deliveryRemark = String(deliveryDateRemarkDraft.value || '').trim();

  if (!deliveryRemark) {
    error.value = 'Remark is mandatory when the Delivery Date changes.';
    return;
  }

  if (deliveryRemark.length > 1000) {
    error.value = 'Remark cannot exceed 1000 characters.';
    return;
  }

  deliveryDateSaving.value = true;
  error.value = '';
  notice.value = '';

  try {
    const response = await fetch(
      '/api/dispatch-planning/delivery-date',
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          item_id: row.item_id,
          delivery_date: deliveryDateDraft.value,
          remark: deliveryRemark
        })
      }
    );

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw new Error(data.error || 'Delivery Date save failed');
    }

    row.delivery_date = data.delivery_date;
    row.delivery_date_remark = data.delivery_date_remark || '';
    editingDeliveryDate.value = null;
  editingDeliveryRow.value = null;
    deliveryDateRemarkDraft.value = '';
    const savedCustomerDate = String(data.delivery_date || '').slice(0, 10);
    if (
      savedCustomerDate &&
      !String(search.value || '').trim() &&
      ['daily', 'weekly', 'monthly'].includes(period.value)
    ) {
      selectedDate.value = savedCustomerDate;
    }
    await load();
    notice.value = 'Delivery Date saved. ' + data.items_updated +
      ' job card item(s) updated.';
  } catch (e) {
    error.value = 'Delivery Date save failed: ' + e.message;
  } finally {
    deliveryDateSaving.value = false;
  }
}

const sortField = ref('delivery_date');
const sortAsc = ref(true);
const filters = ref({});

// NMTG_DISPATCH_HEADER_FILTERS_V2
const openHeaderFilter = ref('');

// NMTG_DISPATCH_SEARCHABLE_HEADER_FILTER_V3
// NMTG_HEADER_MULTISELECT_V4_1
const headerFilterDraft = ref([]);
const headerFilterSearch = ref('');
const headerFilterPosition = ref({ top: 0, left: 0 });

function toggleHeaderFilter(key, event) {
  if (openHeaderFilter.value === key) {
    closeHeaderFilter();
    return;
  }

  // NMTG_HEADER_FILTER_ALIGNMENT_V4_2
  const rect = event.currentTarget.getBoundingClientRect();
  const width = Math.min(310, window.innerWidth - 16);
  const below = window.innerHeight - rect.bottom - 14;
  const above = rect.top - 14;
  const openBelow = below >= 210 || below >= above;

  const maxHeight = Math.max(
    120,
    Math.min(440, openBelow ? below : above)
  );

  headerFilterPosition.value = {
    left: Math.max(
      8,
      Math.min(rect.left, window.innerWidth - width - 8)
    ),
    top: openBelow
      ? rect.bottom + 6
      : Math.max(8, rect.top - maxHeight - 6),
    maxHeight
  };

  const applied = filters.value[key];

  headerFilterDraft.value = Array.isArray(applied)
    ? [...applied]
    : applied ? [String(applied)] : [];

  headerFilterSearch.value = '';
  openHeaderFilter.value = key;
}

function searchedHeaderFilterOptions(key) {
  const query = headerFilterSearch.value.trim().toLowerCase();
  const options = columnFilterOptions(key);

  return query
    ? options.filter(value =>
        String(value).toLowerCase().includes(query)
      )
    : options;
}

function toggleHeaderFilterValue(value) {
  const v = String(value);

  headerFilterDraft.value = headerFilterDraft.value.includes(v)
    ? headerFilterDraft.value.filter(x => x !== v)
    : [...headerFilterDraft.value, v];
}

function selectAllHeaderFilter(key) {
  const visible = searchedHeaderFilterOptions(key).map(String);

  headerFilterDraft.value = Array.from(
    new Set([...headerFilterDraft.value, ...visible])
  );
}

function clearHeaderFilterDraft() {
  headerFilterDraft.value = [];
}

function applyHeaderFilter(key) {
  const next = {...filters.value};

  if (headerFilterDraft.value.length) {
    next[key] = [...headerFilterDraft.value];
  } else {
    delete next[key];
  }

  filters.value = next;
  closeHeaderFilter();
}

function closeHeaderFilter() {
  openHeaderFilter.value = '';
  headerFilterSearch.value = '';
  headerFilterDraft.value = [];
}

const sidebarExpanded = ref(false);

const drawerOpen = ref(false);
const drawerLoading = ref(false);
const drawerError = ref('');
const drawerData = ref(null);
// NMTG_DISPATCH_DRAWER_REMARKS_V1
const drawerDepartmentRemarks = computed(() => {
  const approvals = drawerData.value?.approvals || {};

  const departments = [
    ['ppc', 'SFG Production'],
    ['quality', 'Quality'],
    ['assembly', 'Assembly'],
    ['packaging', 'Packaging'],
    ['store', 'Store'],
    ['sales', 'Sales'],
    ['dispatch', 'Dispatch']
  ];

  return departments
    .map(([key, label]) => ({
      key,
      label,
      remark: String(approvals[key + '_note'] || '').trim(),
      updatedBy: approvals[key + '_updated_by'] || '',
      updatedAt: approvals[key + '_updated_at'] || ''
    }))
    .filter(item => item.remark.length > 0);
});

// NMTG_FG_STAGE_QTY_UI_V1
// Stage quantity rendered as actual over total on the report page.
// Returns null when nothing is recorded, so the cell stays clean
// instead of showing a fabricated zero.
const STAGE_QTY_KEYS = {
  ppc_note: 'ppc',
  quality_note: 'quality',
  assembly_note: 'assembly',
  packaging_note: 'packaging',
  store_note: 'store'
};

// NMTG_SO_SCOPED_STAGE_QTY_V1
function stageQtyFor(row, key) {
  const stage = STAGE_QTY_KEYS[key];
  if (!stage) return null;

  const block = row?.stage_qty?.[stage];
  if (!block || block.actual == null || block.total == null) {
    return null;
  }

  const woDone = Number(block.actual);
  const woTotal = Number(block.total);

  if (!Number.isFinite(woDone) || !Number.isFinite(woTotal)) {
    return null;
  }

  const originalResult = {
    done: woDone,
    remaining: Math.max(0, woTotal - woDone),
    total: woTotal,
    woDone,
    woTotal,
    allocationScoped: false
  };

  if (!row.allocation_split) return originalResult;

  const kind = row.allocation_kind;
  if (kind !== 'SO Assigned' && kind !== 'Advance Plan') {
    return originalResult;
  }

  const allocations = Array.isArray(row.so_allocations)
    ? row.so_allocations
    : [];

  let usedBefore = 0;

  if (kind === 'SO Assigned') {
    const index = allocations.findIndex(
      a => String(a.id) === String(row.allocation_id)
    );

    if (index < 0) return null;

    usedBefore = allocations.slice(0, index).reduce(
      (sum, a) => sum + Number(a.qty || 0), 0
    );
  } else {
    usedBefore = allocations.reduce(
      (sum, a) => sum + Number(a.qty || 0), 0
    );
  }

  const portion = Number(row.allocation_qty);

  if (!Number.isSafeInteger(portion) || portion <= 0) {
    return null;
  }

  const availableDone = Math.max(
    0, Math.min(woDone, woTotal) - usedBefore
  );

  const done = Math.min(portion, availableDone);

  return {
    done,
    remaining: Math.max(0, portion - done),
    total: portion,
    woDone,
    woTotal,
    allocationScoped: true
  };
}

// Stages whose status is the quantity itself, no dropdown.
// NMTG_STORE_LOCKS_PREVIOUS_V1
function storeLocked(row, key) {
  const before = ['ppc_note', 'quality_note', 'assembly_note', 'packaging_note'];
  if (!before.includes(key)) return false;
  return String(approvalStatus(row, 'store_note') || '').trim() === 'Approved';
}

function qtyOnlyStage(key) {
  return (
    key === 'ppc_note' || key === 'quality_note'
    || key === 'assembly_note' || key === 'packaging_note'
  );
}

const selectedAssemblyRow = ref(null);
let drawerRequest = 0;

// NMTG_RECORD_FG_MOVEMENT_HISTORY_V1
const recordMovementHistory = ref([]);
const recordMovementHistoryLoading = ref(false);
const recordMovementHistoryError = ref('');

// NMTG_FG_TRACEABILITY_UI_V1
const fgTraceLoading = ref(false);
const fgTraceError = ref('');
const fgTraceData = ref(null);

// NMTG_FG_OPERATION_ACTIONS_V2
const fgTraceBusy = ref(false);
const fgTraceActionError = ref('');

// NMTG_FG_MOVEMENT_ACTIONS_V1



function fgOperationInfo(department) {
  return (fgTraceData.value?.operations || [])
    .find(item => item.department === department) || {};
}

function fgOperationStatus(department) {
  return fgOperationInfo(department).operation_status || 'Not Started';
}


async function submitFgOperation(department, action) {
  if (fgTraceBusy.value || !fgTraceData.value) return;
  if (!fgTraceData.value.editable?.[department]) return;
  if (!['Assembly', 'Packaging'].includes(department)) return;
  if (!['Start', 'Complete'].includes(action)) return;

  const status = fgOperationStatus(department);

  if (action === 'Start' && status !== 'Not Started') return;
  if (action === 'Complete' && status !== 'In Progress') return;

  if (
    department === 'Packaging' &&
    fgOperationStatus('Assembly') !== 'Completed'
  ) return;

  const row = selectedAssemblyRow.value;
  if (!row?.item_id) return;

  const itemId = row.item_id;
  const requestId = drawerRequest;

  fgTraceBusy.value = true;
  fgTraceActionError.value = '';

  try {
    await window.ERP.saveRequest(
      '/api/dispatch-fg-traceability/operation',
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          item_id: itemId,
          department,
          action
        })
      },
      { key: 'fg:' + itemId }
    );

    if (requestId === drawerRequest) {
      window.ERP.toast(department + ' action recorded.', 'success');
      await openAssembly(row);
    }
  } catch (error) {
    if (requestId === drawerRequest) {
      if (error.outcomeUnknown) await openAssembly(row);
      fgTraceActionError.value = error.message;
    }
  } finally {
    fgTraceBusy.value = false;
  }
}


async function loadFgTraceability(itemId, requestId) {
  fgTraceLoading.value = true;
  fgTraceError.value = '';
  fgTraceData.value = null;

  try {
    const response = await fetch(
      '/api/dispatch-fg-traceability/' + encodeURIComponent(itemId),
      { credentials: 'same-origin' }
    );

    const json = await response.json();

    if (!response.ok || !json.success) {
      throw new Error(json.error || 'Unable to load FG Traceability');
    }

    if (requestId === drawerRequest) {
      fgTraceData.value = json;

    }
  } catch (error) {
    if (requestId === drawerRequest) {
      fgTraceError.value =
        error.message || 'Unable to load FG Traceability';
    }
  } finally {
    if (requestId === drawerRequest) {
      fgTraceLoading.value = false;
    }
  }
}


// NMTG_DD_NOTIFICATION_DEEPLINK_V1
const ddLinkParams = new URLSearchParams(window.location.search);
const ddTargetId = Number(ddLinkParams.get('item_id'));
const ddTargetDate = ddLinkParams.get('date') || '';
const ddTargetProduction = ddLinkParams.get('production_status') || '';

const ddHasTarget =
  Number.isSafeInteger(ddTargetId) && ddTargetId > 0 &&
  /^\d{4}-\d{2}-\d{2}$/.test(ddTargetDate);

if (ddHasTarget) {
  selectedDate.value = ddTargetDate;
  period.value = 'daily';
  tab.value = ddTargetProduction === 'Completed'
    ? 'completed'
    : 'production';
}


// NMTG_LAST_UPDATED_DATAVIEW_V4
function latestDepartmentUpdate(row) {
  const departments = [
    ['ppc', 'SFG Production'],
    ['quality', 'Quality'],
    ['assembly', 'Assembly'],
    ['packaging', 'Packaging'],
    ['store', 'Store'],
    ['sales', 'Sales'],
    ['dispatch', 'Dispatch']
  ];

  const updates = departments.map(([key, label]) => ({
    department: label,
    actor: String(row[key + '_updated_by'] || '').trim(),
    stamp: String(row[key + '_updated_at'] || '')
      .trim().replace('T', ' ').slice(0, 19),
    status: String(row[key + '_status'] || 'Pending')
  })).filter(x => /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(x.stamp));

  // NMTG_ACTUAL_DISPATCH_LAST_UPDATED_V1
  // Physical dispatch is a separate terminal event.
  // Preserve the original legacy approval timestamps.
  if (Number(row.is_dispatched) === 1) {
    const dispatchedStamp = String(row.dispatched_at || '')
      .trim().replace('T', ' ').slice(0, 19);

    if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(dispatchedStamp)) {
      updates.push({
        department: 'Dispatch',
        actor: String(row.dispatched_by || '').trim(),
        stamp: dispatchedStamp,
        status: 'Actually Dispatched'
      });
    }
  }

  if (!updates.length) return '-';

  updates.sort((a, b) => b.stamp.localeCompare(a.stamp));
  const latest = updates[0];

  // Timestamp has no timezone conversion; display stored local time.
  const m = latest.stamp.match(
    /^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})/
  );

  if (!m) return '-';

  const months = [
    'Jan','Feb','Mar','Apr','May','Jun',
    'Jul','Aug','Sep','Oct','Nov','Dec'
  ];

  const month = months[Number(m[2]) - 1] || m[2];
  const hour24 = Number(m[4]);
  const hour12 = String(hour24 % 12 || 12).padStart(2, '0');
  const ampm = hour24 >= 12 ? 'PM' : 'AM';

  const formattedTime =
    m[3] + ' ' + month + ' ' + m[1] + ' ' +
    hour12 + ':' + m[5] + ' ' + ampm;

  return (
    (latest.actor || 'Unknown') +
    ' | ' + formattedTime +
    ' | ' + latest.department +
    ' | ' + latest.status
  );
}

const visibleCols = ref(false);
// NMTG_DP_TABLE_REFINEMENT_V1
// NMTG_DP_SIMPLE_COLUMNS_V1
const columns = [
  ['so_no','SO No.',150],
  ['work_order_no','WO No.',150],
  ['customer_name','Customer Name',240],
  ['parent_code','FG Item Code',160],
  ['assembly_name','Item Name',300],
  ['so_report_qty','SO Qty',120],
  ['wo_qty','WO Qty',120],
  ['so_date','SO Date',140],
  ['billing_term','Billing Term',200],
  ['so_amount','SO Amount',150],
  ['unit_rate','Rate',130],
  ['product_size','Size',170],
  ['delivery_date','Delivery Date',160],
  ['production_date','Production Date',165],
  ['ppc_note','SFG Production',200],
  ['quality_note','Quality',200],
  ['assembly_note','Assembly',200],
  ['packaging_note','Packaging',200],
  ['store_note','Store',200],
  ['sales_status','Billing',170],
  ['dispatch_note','Dispatch',200]
];
const hidden = ref([]);
try {
  const savedHidden = JSON.parse(localStorage.getItem('nmtg_dp_hidden_columns') || '[]');
  if (Array.isArray(savedHidden)) hidden.value = savedHidden;
} catch { /* storage unavailable */ }
watch(hidden, value => {
  try {
    localStorage.setItem('nmtg_dp_hidden_columns', JSON.stringify(value));
  } catch { /* storage unavailable */ }
});
const periodColumns = computed(() =>
  columns.filter(([key]) =>
    (key !== 'store_note' || period.value !== 'monthly' || appliedGlobalSearch.value) &&
    (key !== 'unit_rate' || showSearchRates.value))
);
// NMTG_COL_ORDER_RESIZE_V1
const colOrder = ref([]);
const colWidths = ref({});
// NMTG_DP_FREEZE_FILTERED_RATE_V2
const frozenColumnCount = ref(0);

// NMTG_DISPATCH_INDIVIDUAL_COLUMN_LOCK_V3
const pinnedColumnKeys = ref([]);

try {
  const savedPins = JSON.parse(
    localStorage.getItem('nmtg_dp_pinned_columns_v3') || '[]'
  );

  if (Array.isArray(savedPins)) {
    pinnedColumnKeys.value = savedPins.filter(
      key => typeof key === 'string'
    );
  }
} catch (_) {}

function togglePinnedColumn(key) {
  const pins = pinnedColumnKeys.value;

  pinnedColumnKeys.value = pins.includes(key)
    ? pins.filter(k => k !== key)
    : [...pins, key];

  try {
    localStorage.setItem(
      'nmtg_dp_pinned_columns_v3',
      JSON.stringify(pinnedColumnKeys.value)
    );
  } catch (_) {}
}

try {
  const saved = Number(localStorage.getItem('nmtg_dp_frozen_count_v2') || 0);
  if (Number.isInteger(saved) && saved >= 0) {
    frozenColumnCount.value = saved;
  }
} catch (_) {}

function saveFrozenColumns() {
  try {
    localStorage.setItem(
      'nmtg_dp_frozen_count_v2',
      String(frozenColumnCount.value)
    );
  } catch (_) {}
}
try {
  const savedOrder = JSON.parse(
    localStorage.getItem('nmtg_dp_col_order') || '[]'
  );
  if (Array.isArray(savedOrder)) {
    colOrder.value = savedOrder;
    if (colOrder.value.length &&
        !colOrder.value.includes('parent_code')) {
      const woIndex = colOrder.value.indexOf('work_order_no');
      if (woIndex >= 0) {
        colOrder.value.splice(woIndex + 1, 0, 'parent_code');
      }
    }
  }
  // NMTG_SINGLE_IMPORTED_DD_LAYOUT_V2
  if (
    colOrder.value.length &&
    localStorage.getItem('nmtg_dp_single_dd_layout_v2') !== '1'
  ) {
    const order = colOrder.value.filter(
      k => k !== 'source_delivery_date' && k !== 'so_date'
    );
    const index = order.indexOf('so_no');
    if (index >= 0) order.splice(index + 1, 0, 'so_date');
    colOrder.value = order;
    localStorage.setItem('nmtg_dp_col_order', JSON.stringify(order));
    localStorage.setItem('nmtg_dp_single_dd_layout_v2', '1');
  }

  // NMTG_VERIFIED_SO_REPORT_QTY_V1
  if (
    colOrder.value.length &&
    !colOrder.value.includes('so_report_qty')
  ) {
    const order = [...colOrder.value];
    const soDateIndex = order.indexOf('so_date');
    const soIndex = order.indexOf('so_no');
    const after = soDateIndex >= 0 ? soDateIndex : soIndex;

    if (after >= 0) {
      order.splice(after + 1, 0, 'so_report_qty');
      colOrder.value = order;
      localStorage.setItem(
        'nmtg_dp_col_order',
        JSON.stringify(order)
      );
    }
  }

  // NMTG_INLINE_BILLING_CHIPS_UI_V1
  if (
    colOrder.value.length &&
    !colOrder.value.includes('billing_term')
  ) {
    const order = [...colOrder.value];

    const index = order.indexOf('so_amount') >= 0
      ? order.indexOf('so_amount')
      : order.indexOf('customer_name');

    if (index >= 0) {
      order.splice(index + 1, 0, 'billing_term');
      colOrder.value = order;
      localStorage.setItem(
        'nmtg_dp_col_order',
        JSON.stringify(order)
      );
    }
  }

  const savedWidth = JSON.parse(
    localStorage.getItem('nmtg_dp_col_width') || '{}'
  );
  if (savedWidth && typeof savedWidth === 'object') {
    colWidths.value = savedWidth;
  }
} catch (e) { /* storage unavailable */ }
function persistColumnPrefs() {
  try {
    localStorage.setItem(
      'nmtg_dp_col_order', JSON.stringify(colOrder.value)
    );
    localStorage.setItem(
      'nmtg_dp_col_width', JSON.stringify(colWidths.value)
    );
  } catch (e) { /* storage unavailable */ }
}
const unpinnedOrderedColumns = computed(() => {
  const cols = periodColumns.value.filter(
    c => !hidden.value.includes(c[0]) &&
      (c[0] !== 'so_amount' || workspaceAdminPreview.value)
  );
  if (!colOrder.value.length) return cols;
  const rank = key => {
    const i = colOrder.value.indexOf(key);
    return i === -1 ? 9999 : i;
  };
  return [...cols].sort((a, b) => rank(a[0]) - rank(b[0]));
});
const activeColumns = computed(() => {
  const pinned = new Set(pinnedColumnKeys.value);

  return [...unpinnedOrderedColumns.value].sort(
    (a, b) =>
      Number(pinned.has(b[0])) -
      Number(pinned.has(a[0]))
  );
});
function colWidth(key, fallback) {
  const w = Number(colWidths.value[key] || 0);
  return (w > 40 ? w : (Number(fallback) || 120)) + 'px';
}
function isFrozenColumn(key) {
  return pinnedColumnKeys.value.includes(key);
}

function frozenColumnStyle(key) {
  if (!isFrozenColumn(key)) return {};

  let left = 0;

  for (const col of activeColumns.value) {
    if (col[0] === key) break;

    if (isFrozenColumn(col[0])) {
      left += parseFloat(colWidth(col[0], col[2]));
    }
  }

  return {
    position: 'sticky',
    left: left + 'px',
    zIndex: 6
  };
}
let dragColKey = '';
function onColDragStart(key, ev) {
  dragColKey = key;
  if (ev.dataTransfer) {
    ev.dataTransfer.effectAllowed = 'move';
    try { ev.dataTransfer.setData('text/plain', key); } catch (e) {}
  }
}
function onColDrop(key) {
  if (!dragColKey || dragColKey === key) { dragColKey = ''; return; }
  const keys = activeColumns.value.map(c => c[0]);
  const from = keys.indexOf(dragColKey);
  const to = keys.indexOf(key);
  dragColKey = '';
  if (from < 0 || to < 0) return;
  keys.splice(to, 0, keys.splice(from, 1)[0]);
  colOrder.value = keys;
  persistColumnPrefs();
}
function startColResize(key, startWidth, ev) {
  ev.preventDefault();
  ev.stopPropagation();
  const x0 = ev.clientX;
  const base = Number(colWidths.value[key] || startWidth || 120);
  const move = e => {
    const next = Math.max(60, base + (e.clientX - x0));
    colWidths.value = { ...colWidths.value, [key]: next };
  };
  const up = () => {
    window.removeEventListener('mousemove', move);
    window.removeEventListener('mouseup', up);
    persistColumnPrefs();
  };
  window.addEventListener('mousemove', move);
  window.addEventListener('mouseup', up);
}
function resetColumnLayout() {
  colOrder.value = [];
  colWidths.value = {};
  persistColumnPrefs();
}
// NMTG_DISPATCH_COMBINED_CARRY_V3
// NMTG_EXPANDABLE_CARRY_V4
const carryExpanded = ref(false);

function planningPeriodStart() {
  const dateText = String(selectedDate.value || '').slice(0, 10);
  const parts = dateText.split('-').map(Number);

  if (parts.length !== 3 || parts.some(n => !Number.isInteger(n))) {
    return dateText;
  }

  const d = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));

  if (period.value === 'weekly') {
    const offset = (d.getUTCDay() + 6) % 7;
    d.setUTCDate(d.getUTCDate() - offset);
  } else if (period.value === 'monthly') {
    d.setUTCDate(1);
  }

  return d.toISOString().slice(0, 10);
}

function normalizedCarryRow(row) {
  if (appliedGlobalSearch.value) {
    return { ...row, plan_type: row.allocation_kind === 'Advance Plan' ? 'Advance Plan' : 'Global Search', overdue_days: 0 };
  }
  const dd = String(row.delivery_date || '').slice(0, 10);
  const carried = !!dd && dd < planningPeriodStart();

  let overdue = 0;

  if (carried) {
    const a = Date.parse(dd + 'T00:00:00Z');
    const b = Date.parse(
      String(selectedDate.value).slice(0, 10) + 'T00:00:00Z'
    );

    if (Number.isFinite(a) && Number.isFinite(b)) {
      overdue = Math.max(0, Math.floor((b - a) / 86400000));
    }
  }

  return {
    ...row,
    plan_type: period.value === 'advance'
      ? (!row.allocation_id ? 'Advance Plan' : 'Needs SO Delivery Date')
      : (carried ? 'Carry Forward' : 'Current Plan'),
    overdue_days: period.value === 'advance' ? 0 : (carried ? overdue : 0)
  };
}

const carryForwardRows = computed(() =>
  rows.value.filter(r => r.plan_type === 'Carry Forward')
);

const currentPlanRows = computed(() =>
  rows.value.filter(r => r.plan_type !== 'Carry Forward')
);

const carryTableRows = computed(() =>
  filtered.value.filter(r => r.plan_type === 'Carry Forward')
);

const currentTableRows = computed(() =>
  filtered.value.filter(r => r.plan_type !== 'Carry Forward')
);

// NMTG_CARRY_EXCLUSIVE_DD_GROUP_V5
// NMTG_DUE_HEAT_V1
function dueHeatClass(row) {
  if (tab.value === 'dispatched') return '';
  if (Number(row.is_dispatched || 0) === 1) return '';
  const d = Number(row.overdue_days || 0);
  if (d <= 0) return '';
  if (d <= 7) return 'nmtg-due-soft';
  if (d <= 15) return 'nmtg-due-warn';
  return 'nmtg-due-hot';
}

// NMTG_DISPATCH_SO_AMOUNT_DEV_V1
function nmtgSoAmount(row) {
  // NMTG_EXISTING_SO_AMOUNT_MATCH_V1
  const excelAmount = row.so_source_amount;

  if (excelAmount !== null &&
      excelAmount !== undefined &&
      String(excelAmount).trim() !== '') {
    const amount = Number(excelAmount);
    if (Number.isFinite(amount)) return amount;
  }
  if (row.allocation_kind === 'Advance Plan') return null;

  const rate = row.unit_rate;
  const qty = Number(
    row.allocation_id
      ? row.allocation_qty
      : row.calculated_fg_qty
  );

  if (rate === null || rate === undefined ||
      String(rate).trim() === '') return null;

  const price = Number(rate);

  if (!Number.isFinite(price) ||
      !Number.isFinite(qty) ||
      qty < 0 || price < 0) return null;

  return Math.round((price * qty + Number.EPSILON) * 100) / 100;
}

function formatNmtgSoAmount(value) {
  if (value === null || value === undefined ||
      value === '') return '—';

  const amount = Number(value);
  if (!Number.isFinite(amount)) return '—';

  return '₹ ' + amount.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  });
}
const displayRows = computed(() => {
  if (appliedGlobalSearch.value) return filtered.value;
  const byDate = (a, b) => {
    const d = String(a.delivery_date || '')
      .localeCompare(String(b.delivery_date || ''));
    if (d !== 0) return d;
    return String(a.so_no || '')
      .localeCompare(String(b.so_no || ''), undefined,
        { numeric: true });
  };
  return [
    ...[...currentTableRows.value].sort(byDate),
    ...[...carryTableRows.value].sort(byDate)
  ];
});

// NMTG_DP_FILTERED_RATE_TOTAL_V2
const filteredRateEntries = computed(() =>
  displayRows.value
    .filter(r =>
      !r.__section &&
      r.so_amount !== null &&
      r.so_amount !== undefined &&
      String(r.so_amount).trim() !== ''
    )
    .map(r =>
      Number(String(r.so_amount).replace(/[₹,\s]/g, ''))
    )
    .filter(n => Number.isFinite(n))
);

const filteredRateTotal = computed(() =>
  filteredRateEntries.value.reduce((sum, rate) => sum + rate, 0)
);

const formattedRateTotal = computed(() =>
  new Intl.NumberFormat('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  }).format(filteredRateTotal.value)
);

// NMTG_DP_PAGED_RENDER_V4
// Only the visible window mounts PrimeVue status controls; the full result
// remains in memory for header filters, sorting and Export CSV.
const pagerSize = ref(50);
const pagerPage = ref(1);
const planningTableScroll = ref(null);
const pagerPages = computed(() =>
  Math.max(1, Math.ceil(displayRows.value.length / pagerSize.value))
);
const pagerActualPage = computed(() =>
  Math.max(1, Math.min(pagerPage.value, pagerPages.value))
);
const pagerStart = computed(() =>
  displayRows.value.length ? (pagerActualPage.value - 1) * pagerSize.value + 1 : 0
);
const pagerEnd = computed(() =>
  Math.min(displayRows.value.length, pagerActualPage.value * pagerSize.value)
);
const pagedRows = computed(() =>
  displayRows.value.slice(pagerStart.value ? pagerStart.value - 1 : 0, pagerEnd.value)
);
function goPager(target) {
  const page = Math.max(1, Math.min(Number(target) || 1, pagerPages.value));
  if (page === pagerPage.value) return;
  pagerPage.value = page;
  nextTick(() => {
    if (planningTableScroll.value) planningTableScroll.value.scrollTop = 0;
  });
}
watch([filters, sortField, sortAsc, tab, period, selectedDate], () => {
  pagerPage.value = 1;
}, { deep: true });

const oldestCarryDate = computed(() => {
  const dates = carryForwardRows.value
    .map(r => String(r.delivery_date || ''))
    .filter(Boolean)
    .sort();

  return dates.length ? dates[0] : '';
});

const label = computed(() => tab.value === 'production' ? 'In Production' : (tab.value === 'dispatched' ? 'Dispatched' : 'Completed'));
// NMTG_DISPATCH_COLUMN_DROPDOWN_FILTER_V1
function columnFilterValue(row, key) {
  if (appliedGlobalSearch.value && key === 'delivery_date') {
    return String(row.source_delivery_date || row.delivery_date || '').slice(0, 10);
  }
  if (row.source_readonly) return String(row[key] ?? '');
  if (key === 'sr') return '';
  if (key === 'sales_status') {
    const quantities = billingQuantities(row);
    return quantities ? [quantities.billed, quantities.pending, quantities.total].join(' | ') : 'Review';
  }
  if (key.endsWith('_note')) {
    return String(row[key.replace('_note', '_status')] || 'Pending');
  }
  return String(row[key] ?? '');
}

function columnFilterOptions(key) {
  if (key.endsWith('_note')) {
    return ['Pending', 'Approved', 'On Hold', 'Rejected'];
  }

  const unique = new Set();

  rows.value.forEach(row => {
    const value = columnFilterValue(row, key);
    if (value !== '') unique.add(value);
  });

  return Array.from(unique).sort((a,b) =>
    a.localeCompare(b, undefined, {numeric:true})
  );
}

// NMTG_ADVANCE_PERIOD_V6: Advance shows only unreserved balances, plus
// older SO assignments that need a delivery date before they can be planned.
function rowInPeriod(row) {
  if (appliedGlobalSearch.value) return true;

  if (period.value === 'advance') {
    return row.allocation_kind === 'Advance Plan'
      || (!!row.allocation_id && !String(row.allocation_date || '').trim());
  }
  if (row.allocation_kind === 'Advance Plan') return false;
  if (!row.allocation_id) return true; // Original SO: Flask already date-filtered.
  const due = String(row.allocation_date || '').slice(0, 10);
  if (!due) return false;
  const start = planningPeriodStart().split('-').map(Number);
  const limit = new Date(Date.UTC(start[0], start[1] - 1, start[2]));
  if (period.value === 'weekly') limit.setUTCDate(limit.getUTCDate() + 7);
  else if (period.value === 'monthly') limit.setUTCMonth(limit.getUTCMonth() + 1);
  else limit.setUTCDate(limit.getUTCDate() + 1);
  return due < limit.toISOString().slice(0, 10); // Includes carry-forward.
}
const filtered = computed(() => {
  let data = rows.value.filter(r => rowInPeriod(r) && activeColumns.value.every(([key]) =>
    !filters.value[key] ||
    (Array.isArray(filters.value[key])
      ? filters.value[key].includes(columnFilterValue(r, key))
      : columnFilterValue(r, key) === filters.value[key])
  ));
  if (sortField.value !== 'sr') data = [...data].sort((a,b) => {
    const key = sortField.value;
    const useDisplayValue = appliedGlobalSearch.value || key === 'sales_status';
    const x = useDisplayValue ? columnFilterValue(a, key) : a[key] ?? '';
    const y = useDisplayValue ? columnFilterValue(b, key) : b[key] ?? '';
    const n=String(x).localeCompare(String(y), undefined,{numeric:true});
    return sortAsc.value?n:-n;
  });
  // Carry-forward rows stay on top regardless of column sorting.
  data = [...data].sort((a, b) => {
    const ac = a.plan_type === 'Carry Forward' ? 1 : 0;
    const bc = b.plan_type === 'Carry Forward' ? 1 : 0;

    if (ac !== bc) return bc - ac;

    if (ac && bc) {
      return String(a.delivery_date || '')
        .localeCompare(String(b.delivery_date || ''));
    }

    return 0;
  });

  return data;
});
// NMTG_DP_PAGED_RENDER_V4_1: filtered is now initialized before this watcher.
watch(pagerPages, maxPages => {
  if (pagerPage.value > maxPages) pagerPage.value = maxPages;
});
// NMTG_DP_PAGED_RENDER_V4: prevent stale parallel browser requests.
// NMTG_DP_REQ_REUSE_V5: identical in-flight loads share the same fetch.
// A changed tab, period, date or search still aborts the obsolete request.
let seq=0;
let rowsAbortController = null;
let rowsRequestKey = null;
async function load({ retainPage = false } = {}) {
  const args = new URLSearchParams({tab:tab.value,period:period.value,date:selectedDate.value,search:search.value});
  const requestKey = args.toString();
  if (rowsAbortController && rowsRequestKey === requestKey) return;
  const id=++seq;
  if (rowsAbortController) rowsAbortController.abort();
  const controller = new AbortController();
  rowsAbortController = controller;
  rowsRequestKey = requestKey;
  loading.value=true;error.value='';notice.value='';
  try {
    const resp=await fetch('/api/dispatch-planning/rows?'+args,{credentials:'same-origin', signal:controller.signal});
    const type=resp.headers.get('content-type')||'';
    if (!type.includes('application/json')) throw Error('API returned HTML instead of JSON (HTTP '+resp.status+'). Check Flask login/logs.');
    const json=await resp.json();
    if (!resp.ok || !json.success) throw Error(json.error||'Could not load records');
    if(id!==seq)return;
    appliedGlobalSearch.value = json.search_query || '';
    showSearchRates.value = !!(json.show_record_rates ?? json.show_search_rates);
    if (json.global_search && !retainPage) pagerPage.value = 1;
    const query = appliedGlobalSearch.value.toUpperCase();
    const soSearch = /^S\d{5,}$/.test(query);
    const assignmentAccess = json.assigned_so_access || { view:false, edit:false };
    const linkedRows = expandSoPlanningRows(json.data || [], assignmentAccess)
      .filter(row => !soSearch || String(row.so_no || '').toUpperCase() === query ||
        (!row.allocation_id && row.uploaded_identifiers?.includes(query)))
      .map(normalizedCarryRow).map(row => ({ ...row, so_amount: nmtgSoAmount(row) }));
    rows.value = [...linkedRows, ...(json.uploaded_unlinked || []).map(uploadedSearchRow)];
    soAllocationEditable.value=!!json.so_allocation_editable;
    assignedSoAccess.value=assignmentAccess;
    billingTermsEditable.value=!!json.billing_terms_editable;
    soImportEditable.value=!!json.so_import_editable;
    carryExpanded.value=false;
    permissions.value=json.editable||{};
    productionDateEditable.value=!!json.production_date_editable;
    if(json.truncated) notice.value = 'Showing the first ' + json.result_limit + ' records. Narrow your search or date.';
    if (json.uploaded_truncated) {
      notice.value = [notice.value, 'Uploaded results are limited to 250 records.'].filter(Boolean).join(' ');
    }
  } catch(e) {if(id===seq){rows.value=[];showSearchRates.value=false;appliedGlobalSearch.value='';error.value=e.message;}}
  finally{
    if (rowsAbortController === controller) {
      rowsAbortController = null;
      rowsRequestKey = null;
    }
    if(id===seq)loading.value=false;
  }
}
// NMTG_DISPATCH_TOAST_COMPACT_V3
// NMTG_DISPATCH_NATIVE_TOAST_FIXED_V2
// Reuse the existing JMS notification from static/js/base.js.
// NMTG_DISPATCH_STATUS_TOAST_V1
watch(notice, (message) => {
    if (!message) return;

    const match = message.match(/ action saved: (Pending|Approved|On Hold|Rejected)$/);

    const toastTypes = {
        'Pending': 'info',
        'Approved': 'success',
        'On Hold': 'warning',
        'Rejected': 'error'
    };

    const type = match ? toastTypes[match[1]] : 'info';

    if (window.ERP && typeof window.ERP.toast === 'function') {
        window.ERP.toast(message, type);
    } else if (typeof window.showToast === 'function') {
        window.showToast(message, type);
    }
});

watch(error, (message) => {
    if (message && typeof window.showToast === 'function') {
        window.showToast(message, 'error');
    }
});
function sortBy(key){if(key==='sr')return;sortAsc.value=sortField.value===key?!sortAsc.value:true;sortField.value=key;}
function clearFilters(){filters.value={};search.value='';load();}
// NMTG_DISPATCH_DEPT_ACTION_UI_V1
const departmentActions = ['Pending', 'Approved', 'On Hold', 'Rejected'];

// NMTG_DISPATCH_COMPACT_APPROVAL_V1
// NMTG_APPROVAL_DROPDOWN_CANCEL_V3
const approvalSelectVersion = ref(0);

function approvalStatusIcon(status) {
  return {
    'Pending': 'pi pi-clock',
    'Approved': 'pi pi-check-circle',
    'Actually Dispatched': 'pi pi-check-circle',
    'On Hold': 'pi pi-pause-circle',
    'Rejected': 'pi pi-times-circle'
  }[status] || 'pi pi-circle';
}

const editingApproval = ref('');
const approvalDraft = ref({ status: 'Pending', note: '' });

// NMTG_DISPATCH_STATUS_CONSISTENCY_V1
function approvalStatus(row, field) {
  if (field === 'dispatch_note' && Number(row.is_dispatched) === 1) {
    return 'Actually Dispatched';
  }
  return row[field.replace('_note', '_status')] || 'Pending';
}

function approvalStatusClass(status) {
  if (
    status === 'Approved' ||
    status === 'Done' ||
    status === 'Actually Dispatched'
  ) return 'approved';
  if (status === 'On Hold') return 'hold';
  if (status === 'Rejected') return 'rejected';
  return 'pending';
}

function openApprovalEdit(row, field) {
  if (!permissions.value[field]) return;

  approvalDraft.value = {
    status: approvalStatus(row, field),
    note: String(row[field] ?? '')
  };

  editingApproval.value = row.item_id + '_' + field;
  error.value = '';
}

// NMTG_APPROVAL_DROPDOWN_V1
function chooseApprovalStatus(row, field, status) {
  if (field === 'dispatch_note' && Number(row.is_dispatched) === 1) return;
  if (!permissions.value[field]) return;
  if (!departmentActions.includes(status)) return;

  openApprovalEdit(row, field);
  approvalDraft.value.status = status;
}

// NMTG_APPROVAL_REMARK_VIEW_V1
const remarkViewer = ref(null);

function openRemarkViewer(event, row, field) {
  const rect = event.currentTarget.getBoundingClientRect();
  const width = Math.min(330, window.innerWidth - 24);

  remarkViewer.value = {
    key: String(row.item_id) + '_' + field,
    title: field.replace('_note', '').toUpperCase() + ' Remark',
    status: approvalStatus(row, field),
    note: String(row[field] || '').trim(),
    top: Math.min(rect.bottom + 8, window.innerHeight - 180),
    left: Math.max(
      12,
      Math.min(rect.right - width, window.innerWidth - width - 12)
    ),
    width: width
  };
}

function closeRemarkViewer() {
  remarkViewer.value = null;
}

function closeApprovalEdit() {
  if (Object.values(saving.value).some(Boolean)) return;
  approvalSelectVersion.value += 1;
  editingApproval.value = '';
}

async function commitApprovalEdit(row, field) {
  const status = approvalDraft.value.status;
  // NMTG_APPROVAL_REMARK_COLORS_V1
  const note = status === 'Approved'
    ? ''
    : String(approvalDraft.value.note ?? '').trim();

  if ((status === 'Pending' || status === 'On Hold' || status === 'Rejected') && !note) {
    error.value = 'Please enter a reason for ' + status + '.';
    return;
  }

  const key = row.item_id + '_' + field;
  if (saving.value[key]) return;
  if (!permissions.value[field]) {
    error.value = 'Permission denied for this department.';
    return;
  }
  if (!departmentActions.includes(status)) {
    error.value = 'Please select a valid department action.';
    return;
  }
  if (field === 'dispatch_note' && Number(row.is_dispatched) === 1) {
    error.value = 'This FG has already been dispatched.';
    return;
  }

  saving.value[key] = true;
  error.value = '';
  notice.value = '';
  try {
    const result = await window.ERP.saveRequest('/api/dispatch-planning/approval', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ period: period.value, item_id: row.item_id, field, value: note, status })
    }, { key: 'fg:' + row.item_id });
    row[field] = result.value;
    const department = field.replace('_note', '');
    row[department + '_status'] = result.status;
    row[department + '_updated_by'] = result.updated_by || '';
    row[department + '_updated_at'] = result.updated_at || '';
    if (editingApproval.value === key) editingApproval.value = '';
    notice.value = department.toUpperCase() + ' action saved: ' + result.status;
    window.ERP.toast(notice.value, 'success');
  } catch (err) {
    if (err.outcomeUnknown) await load();
    error.value = err.message;
  } finally {
    saving.value[key] = false;
  }
}

// NMTG_INLINE_BILLING_CHIPS_UI_V1
async function saveInlineBillingTerm(row, term) {
  if (!billingTermsEditable.value || billingTermBusy.value) return;

  const name = String(row.customer_name || '').trim();
  if (!name) return;

  const previous = row.billing_term || null;
  if (previous === term) return;

  billingTermBusy.value = true;

  try {
    const response = await fetch(
      '/api/dispatch-planning/customer-billing-terms/by-customer',
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          customer_name: name,
          billing_term: term
        })
      }
    );

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw new Error(result.error || 'Unable to save billing term');
    }

    const customerKey = name.toUpperCase();

    // Refresh the term on every visible row for this customer.
    for (const item of rows.value) {
      if (
        String(item.customer_name || '').trim().toUpperCase()
        === customerKey
      ) {
        item.billing_term = result.billing_term || null;
      }

      for (const allocation of item.so_allocations || []) {
        if (
          String(allocation.customer_name || '').trim().toUpperCase()
          === customerKey
        ) {
          allocation.billing_term = result.billing_term || null;
        }
      }
    }

    row.billing_term = result.billing_term || null;

    if (typeof window.showToast === 'function') {
      window.showToast('Billing term updated', 'success');
    }

  } catch (err) {
    if (typeof window.showToast === 'function') {
      window.showToast(err.message, 'error');
    } else {
      error.value = err.message;
    }
  } finally {
    billingTermBusy.value = false;
  }
}

const billingRow = ref(null);

function billingQuantities(row) {
  const billed = row.partial_billed_qty;
  const pending = row.partial_billing_remaining;
  // The ledger only supplies remaining quantity against a verified SO total.
  if (row.partial_billing_status === 'Review' || !Number.isSafeInteger(billed)
    || !Number.isSafeInteger(pending) || billed < 0 || pending < 0 || billed + pending <= 0) return null;
  return { billed, pending, total: billed + pending };
}

function updateBillingRows(data) {
  for (const row of rows.value) {
    if (row.allocation_split || String(row.so_no || '').trim().toUpperCase() !== data.so_no
      || String(row.parent_code || '').trim().toUpperCase() !== data.fg_item_code) continue;
    row.partial_billing_status = data.billing_status;
    row.partial_billing_status_label = data.billing_status_label;
    row.billing_review_reason = data.blocked_reason || row.billing_review_reason;
    if (data.can_bill != null) row.billing_can_bill = data.can_bill;
    row.partial_billed_qty = data.total_billed_qty;
    row.partial_billing_remaining = data.remaining_qty;
    row.partial_billed_amount = data.total_billed_amount;
  }
}

// NMTG_ACTUAL_DISPATCH_UI_V2
const actualDispatchDate = ref(new Date().toLocaleDateString('en-CA'));
const actualDispatchSaving = ref(false);
const dispatchConfirmOpen = ref(false);

function markAssemblyDispatched() {
  if (!selectedAssemblyRow.value || actualDispatchSaving.value) return;

  // NMTG_DISPATCH_SAFETY_UI_V3
  if (!drawerData.value?.dispatch_eligibility?.eligible) {
    drawerError.value =
      'Dispatch blocked. Resolve the listed approval issues.';
    return;
  }

  if (!permissions.value.dispatch_note) {
    drawerError.value = 'Dispatch permission required.';
    return;
  }

  if (!/^\d{4}-\d{2}-\d{2}$/.test(actualDispatchDate.value)) {
    drawerError.value = 'Select a valid actual dispatch date.';
    return;
  }

  if (actualDispatchDate.value > new Date().toLocaleDateString('en-CA')) {
    drawerError.value = 'Actual dispatch date cannot be in the future.';
    return;
  }

  drawerError.value = '';
  dispatchConfirmOpen.value = true;
}

async function confirmActualDispatch() {
  const row = selectedAssemblyRow.value;

  if (!row || actualDispatchSaving.value) return;

  actualDispatchSaving.value = true;
  drawerError.value = '';

  try {
    const date = actualDispatchDate.value;
    const itemId = row.item_id;
    const data = await window.ERP.saveRequest('/api/dispatch-planning/mark-dispatched', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ item_id: itemId, actual_dispatch_date: date })
    }, { key: 'fg:' + itemId, reconcile: async () => {
      const response = await fetch('/api/dispatch-planning/assembly-details/' + itemId, { cache: 'no-store' });
      const saved = (await response.json()).actual_dispatch;
      return response.ok && saved?.is_dispatched && saved.actual_dispatch_date === date
        ? { ...saved, success: true } : null;
    } });

    dispatchConfirmOpen.value = false;

    row.is_dispatched = true;
    row.actual_dispatch_date = data.actual_dispatch_date;
    row.dispatched_by = data.dispatched_by;

    if (selectedAssemblyRow.value?.item_id === row.item_id) await openAssembly(row);

    if (window.ERP && typeof window.ERP.toast === 'function') {
      window.ERP.toast('Actual material dispatch confirmed.', 'success');
    }

  } catch (err) {
    if (err.outcomeUnknown && selectedAssemblyRow.value?.item_id === row.item_id) await openAssembly(row);
    drawerError.value = err.message;
    dispatchConfirmOpen.value = false;
  } finally {
    actualDispatchSaving.value = false;
  }
}


// NMTG_RECORD_FG_MOVEMENT_HISTORY_V1
async function loadRecordMovementHistory(itemId, requestId) {
  recordMovementHistoryLoading.value = true;
  recordMovementHistoryError.value = '';
  recordMovementHistory.value = [];

  try {
    const response = await fetch(
      '/api/dispatch-planning/fg-journey/' +
        encodeURIComponent(itemId),
      { credentials: 'same-origin', cache: 'no-store' }
    );

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw new Error(data.error || 'History could not be loaded');
    }

    if (requestId !== drawerRequest) return;

    // Ensure the response belongs to the selected SO/WO/FG.
    const selected = selectedAssemblyRow.value;
    const fg = data.fg || {};

    for (const field of ['so_no', 'work_order_no', 'parent_code']) {
      if (
        String(fg[field] || '').trim() !==
        String(selected?.[field] || '').trim()
      ) {
        throw new Error('History identity mismatch: ' + field);
      }
    }

    recordMovementHistory.value =
      Array.isArray(data.journey?.movement_history)
        ? data.journey.movement_history
        : [];

  } catch (err) {
    if (requestId === drawerRequest) {
      recordMovementHistoryError.value =
        err.message || 'Movement history unavailable';
    }
  } finally {
    if (requestId === drawerRequest) {
      recordMovementHistoryLoading.value = false;
    }
  }
}

async function openAssembly(row) {
  const requestId = ++drawerRequest;
  selectedAssemblyRow.value = row;
  drawerOpen.value = true;
  drawerLoading.value = true;
  drawerError.value = '';
  drawerData.value = null;
  fgTraceData.value = null;
  fgTraceActionError.value = '';
  fgTraceError.value = '';
  fgTraceLoading.value = false;
  recordMovementHistory.value = [];
  recordMovementHistoryLoading.value = false;
  recordMovementHistoryError.value = '';

  try {
    const resp = await fetch(
      '/api/dispatch-planning/assembly-details/' + row.item_id,
      { credentials: 'same-origin' }
    );
    const json = await resp.json();

    if (!resp.ok || !json.success) {
      throw Error(json.error || 'Unable to load assembly details');
    }

    if (requestId === drawerRequest) {
      drawerData.value = json;
      loadFgTraceability(row.item_id, requestId);
      loadRecordMovementHistory(row.item_id, requestId);
    }
  } catch (e) {
    if (requestId === drawerRequest) drawerError.value = e.message;
  } finally {
    if (requestId === drawerRequest) drawerLoading.value = false;
  }
}

function closeAssembly() {
  if (actualDispatchSaving.value || fgTraceBusy.value) return;
  drawerRequest++;
  drawerOpen.value = false;
}

    // NMTG_DISPATCH_SFG_DETAILS_V6
    function linkedSfgRows(c) {
      const list = drawerData.value?.components || [];
      const numbers = (c.job_card_nos || []).map(String);
      return list.filter(x =>
        String(x.child_code || '').trim() === String(c.sfg_code || '').trim() &&
        numbers.includes(String(x.job_card_no || '').trim())
      );
    }

    function sfgJobCards(c) {
      const rows = linkedSfgRows(c);
      const numbers = rows.length
        ? rows.map(x => String(x.job_card_no))
        : (c.job_card_nos || []).map(String);
      return [...new Set(numbers)].join(', ') || '-';
    }

    function sfgName(c) {
      const names = linkedSfgRows(c)
        .map(x => String(x.item_name || '').trim())
        .filter(Boolean);
      return [...new Set(names)].join(', ') || '-';
    }
    // NMTG_DISPATCH_DATE_DMY_V1
    function formatDispatchDate(value) {
      if (value === null || value === undefined || value === '') return '-';
      const text = String(value).trim();
      const m = text.match(/^(\d{4})-(\d{2})-(\d{2})([T\s](.*))?$/);
      if (!m) return text;
      const date = `${m[3]}/${m[2]}/${m[1]}`;
      return m[5] ? `${date} ${m[5]}` : date;
    }
function displayValue(value) {
  return value === null || value === undefined || value === ''
    ? '-' : value;
}

function goHome(){window.location.href='/';}
function exportCsv(){
 const keys=activeColumns.value.map(c=>c[0]);
 const quote = value => {
   const text = String(value ?? '');
   const safe = typeof value === 'string' && /^\s*[=+@-]/.test(text) && text !== '-' ? "'" + text : text;
   return '"' + safe.replaceAll('"', '""') + '"';
 };
 const lines=[activeColumns.value.map(c=>quote(c[1])).join(',')];
 (appliedGlobalSearch.value ? displayRows.value : filtered.value).forEach((r,i)=>lines.push(keys.map(k=>{
   if (r.allocation_split && (
       k==='historical_dispatched_qty' ||
       k==='historical_pending_qty'
   )) return quote('');
   if (k === 'sales_status') return quote(columnFilterValue(r, k));
   if (k === 'delivery_date' && appliedGlobalSearch.value) return quote(formatDispatchDate(columnFilterValue(r, k)));
   return quote(k==='sr'?i+1:
     (k==='delivery_date'||k==='production_date'||k==='so_date'||k==='source_delivery_date')
       ? formatDispatchDate(r[k]) : r[k]);
 }).join(',')));
 const blob=new Blob(['\uFEFF'+lines.join('\r\n')],{type:'text/csv;charset=utf-8'});
 const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='dispatch_planning_'+tab.value+'_'+selectedDate.value+'.csv';a.click();URL.revokeObjectURL(url);
}
watch([tab,period,selectedDate],load);

// Department workspace routing, independent of the existing data load.
onMounted(() => {
  loadWorkspaceIdentity();
});

// NMTG_DD_DEEPLINK_RESOLVER_V2
onMounted(async () => {
  if (!ddHasTarget) {
    if (dispatchPageKind !== 'traceability') await load();
    return;
  }

  try {
    const response = await fetch(
      '/api/dispatch-planning/resolve-fg/' + ddTargetId,
      { credentials: 'same-origin', cache: 'no-store' }
    );

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw new Error(
        result.error || 'FG assembly could not be located.'
      );
    }

    const currentDate = result.delivery_date;
    const currentTab = result.production_status === 'Completed'
      ? 'completed'
      : 'production';

    const currentId = Number(result.item_id);

    if (!/^\d{4}-\d{2}-\d{2}$/.test(currentDate)) {
      throw new Error('Current delivery date is invalid.');
    }

    if (!Number.isSafeInteger(currentId) || currentId <= 0) {
      throw new Error('Current FG assembly ID is invalid.');
    }

    period.value = 'daily';
    selectedDate.value = currentDate;
    tab.value = currentTab;
    search.value = '';
    filters.value = {};

    // NMTG_DD_DEEPLINK_TIMING_V3
    // Flush the date/tab watchers before the authoritative load.
    await nextTick();
    await load();

    const target = rows.value.find(
      row => Number(row.item_id) === currentId
    );

    if (!target) {
      throw new Error(
        'FG assembly was located but is not visible in Dispatch Planning.'
      );
    }

    const url = new URL(window.location.href);

    url.searchParams.set('item_id', String(currentId));
    url.searchParams.set('date', currentDate);
    url.searchParams.set(
      'production_status',
      result.production_status
    );

    window.history.replaceState(
      window.history.state,
      '',
      url.pathname + url.search + url.hash
    );

    await openAssembly(target);

  } catch (err) {
    loading.value = false;
    error.value = 'Unable to open notification: ' + err.message;
  }
});

// NMTG FG Live Refresh - read-only, every 15 seconds.
let fgPeriodicRefreshBusy = false;

watch(
  fgJourneyPreview,
  (enabled, _previous, onCleanup) => {
    if (!enabled) return;

    const handle = window.setInterval(async () => {
      if (
        fgPeriodicRefreshBusy ||
        journeyLoading.value ||
        !journeyFg.value ||
        !journeyData.value ||
        document.visibilityState !== 'visible'
      ) return;

      const activeId = String(journeyInputId.value || '').trim();

      if (
        !activeId ||
        String(journeyFg.value.item_id) !== activeId
      ) return;

      fgPeriodicRefreshBusy = true;

      try {
        await loadFgJourney();
      } finally {
        fgPeriodicRefreshBusy = false;
      }
    }, 15000);

    onCleanup(() => {
      window.clearInterval(handle);
    });
  },
  { immediate: true }
);

// NMTG Two Page Initial Journey Load
watch(
  fgJourneyPreview,
  (enabled) => {
    if (
      enabled &&
      journeyInputId.value &&
      !journeyFg.value &&
      !journeyLoading.value
    ) {
      loadFgJourney();
    }
  },
  { immediate: true }
);



// NMTG_DP_CONTROL_CLEANUP_V1

function closeOtherPlanningMenus(event) {
    const toolbar = document.querySelector(
        ".nmtg-dp-trial-toolbar"
    );

    const target = event.target;

    if (!toolbar || !(target instanceof Element))
        return;

    // Never interrupt an active import dialog.
    if (document.querySelector(".so-import-backdrop"))
        return;

    toolbar.querySelectorAll(
        "details.nmtg-trial-menu[open]"
    ).forEach(menu => {
        if (!menu.contains(target))
            menu.open = false;
    });

    const columns = toolbar.querySelector(".columns-wrap");

    if (visibleCols.value &&
        columns &&
        !columns.contains(target)) {
        visibleCols.value = false;
    }

    if (toolbar.contains(target) &&
        openHeaderFilter.value) {
        closeHeaderFilter();
    }
}

function closePlanningMenusOnEscape(event) {
    if (event.key !== "Escape")
        return;

    if (document.querySelector(".so-import-backdrop"))
        return;

    document.querySelectorAll(
        ".nmtg-dp-trial-toolbar details[open]"
    ).forEach(menu => {
        menu.open = false;
    });

    visibleCols.value = false;
}

onMounted(() => {
    document.addEventListener(
        "click", closeOtherPlanningMenus, true
    );

    document.addEventListener(
        "keydown", closePlanningMenusOnEscape
    );
});

nmtgToolbarUnmount(() => {
    document.removeEventListener(
        "click", closeOtherPlanningMenus, true
    );

    document.removeEventListener(
        "keydown", closePlanningMenusOnEscape
    );
});



// NMTG_DP_COMPACT_MOBILE_V1

const nmtgDispatchMobile = ref(
    typeof window !== "undefined" &&
    window.innerWidth <= 768
);

const nmtgDispatchFullTable = ref(false);

const nmtgDispatchCompact = computed(() =>
    nmtgDispatchMobile.value && !appliedGlobalSearch.value &&
    !nmtgDispatchFullTable.value
);

function syncNmtgDispatchMobile() {
    nmtgDispatchMobile.value = window.innerWidth <= 768;
}

nmtgMobileMounted(() => {
    syncNmtgDispatchMobile();

    window.addEventListener(
        "resize", syncNmtgDispatchMobile
    );
});

nmtgMobileUnmount(() => {
    window.removeEventListener(
        "resize", syncNmtgDispatchMobile
    );
});

function toggleNmtgDispatchTable() {
    closeHeaderFilter();

    nmtgDispatchFullTable.value =
        !nmtgDispatchFullTable.value;

    nextTick(() => {
        if (planningTableScroll.value) {
            planningTableScroll.value.scrollLeft = 0;
            planningTableScroll.value.scrollTop = 0;
        }
    });
}

function nmtgMobilePlannedQty(row) {
    const key = "calculated_fg_qty";

    if (!periodColumns.value.some(c => c[0] === key))
        return "-";

    return row[key] ?? "-";
}


</script>
<template>



<div class="dispatch-shell">
 <aside class="dispatch-sidebar" :class="{expanded:sidebarExpanded}" aria-label="Navigation">
  <button class="side-square selected" title="JMS" @click="sidebarExpanded=!sidebarExpanded"><i class="pi pi-th-large"></i></button>
  <a class="side-square" href="/" title="JMS Home"><i class="pi pi-home"></i></a>
  <a class="side-square" href="/page5-vue" title="Data View"><i class="pi pi-table"></i></a>
  <span class="side-line"></span>
  <button class="side-square selected-alt" title="Dispatch Planning"><i class="pi pi-truck"></i></button>
  <span v-if="sidebarExpanded" class="side-expanded-label">Dispatch Planning</span>
 </aside>
 <main class="dvv-page dispatch-main">
  <!-- NMTG_TRACE_LANDING_FIXED_V2 -->
   <header v-if="fgJourneyPreview"
           class="dvv-header nmtg-trace-header">
     <div>
       <div class="dvv-breadcrumb">
         Planning
         <i class="pi pi-angle-right"></i>
         Dispatch Traceability
       </div>

       <div class="dvv-title-row">
         <h1>Dispatch Traceability</h1>
         <Tag
           value="Department Journey"
           severity="info"
           rounded
         />
       </div>

       <p>
         Track finished goods across departments,
         approvals, movement and dispatch.
       </p>
     </div>
   </header>
   <header v-if="!fgJourneyPreview" class="dvv-header nmtg-dp-compact-header">
   <div>
    <div class="dvv-breadcrumb">Planning <i class="pi pi-angle-right"></i> Dispatch Planning</div>
    <div class="dvv-title-row"><h1>Dispatch Planning</h1><Tag value="Vue Module" severity="info" rounded /></div>
    <p>Delivery schedule, production status and cross-team approvals.</p>
   </div>
   
  </header>
  

   
    

    <!-- Separate-page FG Search -->
    <div
      v-if="fgJourneyPreview"
      class="nmtg-trace-search-heading"
    >
      <strong>FINISHED GOODS SEARCH</strong>
      <span>
        Search by SO, WO, FG ID, Customer, Model
        or Parent Code.
      </span>
    </div>
    <div
        v-if="fgJourneyPreview"
        class="nmtg-fgj-search-panel"
      >
        <div class="nmtg-fgj-search-field">
          <i class="pi pi-search"></i>

          <input
            v-model="journeySearch"
            type="search"
            autocomplete="off"
            placeholder="Search SO, WO, FG ID, Customer, Model or Parent Code..."
            aria-label="Search finished goods"
            @input="onJourneySearchInput"
            @keydown="onJourneySearchKeydown"
            @focus="journeySearchOpen = (
              journeySearchResults.length +
              uploadedWoRows.length +
              importedSoChoices.length
            ) > 0"
            @keyup.esc="journeySearchOpen = false"
          />

          <span v-if="journeySearchLoading">
            <i class="pi pi-spin pi-spinner"></i>
          </span>
        </div>

        

        <div
          v-if="journeySearchOpen"
          class="nmtg-fgj-search-results"
        >
          <div
            v-if="journeySearchError"
            class="nmtg-fgj-search-message"
            role="alert"
          >
            {{ journeySearchError }}
          </div>

          <div
            v-else-if="journeySearchLoading"
            class="nmtg-fgj-search-message"
          >
            Searching finished goods...
          </div>

          <div
            v-else-if="!journeySearchResults.length
              && !uploadedWoRows.length
              && !importedSoChoices.length"
            class="nmtg-fgj-search-message"
          >
            No matching FG or imported SO records found.
          </div>

          <button
            v-for="(record, index) in journeySearchResults"
            :key="record.item_id"
            type="button"
            class="nmtg-fgj-search-result"
            :class="{ 'is-keyboard-active': index === journeySearchActiveIndex }"
            @click="selectJourneySearchResult(record)"
          >
            <span class="nmtg-fgj-search-result-main">
              <strong>{{ record.assembly_name || '-' }}</strong>
              <small>
                {{ record.customer_name || '-' }}
              </small>
            </span>

            <span class="nmtg-fgj-search-result-meta">
              <strong>FG {{ record.item_id }}</strong>
              <small>SO {{ record.so_no || '-' }}</small>
              <small>WO {{ record.work_order_no || '-' }}</small>
              <small>{{ record.parent_code || '-' }}</small>
            </span>
          </button>

          <button
            v-for="(record, index) in uploadedWoRows"
            :key="'uploaded-wo-' + record.source_id"
            type="button"
            class="nmtg-fgj-search-result"
            :class="{ 'is-keyboard-active': journeySearchResults.length + index === journeySearchActiveIndex }"
            @click="openUploadedSourceJourney(record)"
          >
            <span class="nmtg-fgj-search-result-main">
              <strong>
                {{ record.item_description || record.item_code }}
              </strong>
              <small>Uploaded WO SO.csv</small>
            </span>
            <span class="nmtg-fgj-search-result-meta">
              <strong>WO {{ record.work_order_no || '-' }}</strong>
              <small>SO {{ record.so_no || '-' }}</small>
              <small>{{ record.item_code || '-' }}</small>
            </span>
          </button>

          <button
            v-for="({ record, fg }, index) in importedSoChoices"
            :key="'uploaded-so-' + record.source_id + (fg ? '-fg-' + fg.item_id : '')"
            type="button"
            class="nmtg-fgj-search-result"
            :class="{ 'is-keyboard-active': journeySearchResults.length + uploadedWoRows.length + index === journeySearchActiveIndex }"
            @click="openImportedSo(record, fg)"
          >
            <span class="nmtg-fgj-search-result-main">
              <strong>SO {{ record.so_no }} · {{ record.item_description || record.item_code || 'Imported line' }}</strong>
              <small v-if="record.size">{{ record.size }}</small>
              <small>{{ record.customer_name || '—' }}</small>
              <small>Batch {{ record.batch_id }} · {{ record.source_sheet ? record.source_sheet + ' · ' : '' }}Row {{ record.source_row }}</small>
            </span>
            <span class="nmtg-fgj-search-result-meta">
              <strong v-if="fg">WO {{ fg.work_order_no }} · FG {{ fg.item_id }} · {{ fg.parent_code }}</strong>
              <small v-else>No linked JMS FG record</small>
              <small>Due Qty {{ record.due_qty || '—' }}</small>
              <small v-if="showImportedSoRates">Rate {{ record.unit_rate || '—' }}</small>
              <small>{{ record.delivery_date || '—' }}</small>
            </span>
          </button>
          <div v-if="uploadedSoTruncated" class="nmtg-fgj-search-message">
            Enter the full SO number to see all of its imported lines.
          </div>
          <div v-if="uploadedLookupError" class="nmtg-fgj-search-message" role="alert">
            {{ uploadedLookupError }}
          </div>
        </div>
      </div>


    <!-- FG Journey standalone Admin preview -->
    <div
      v-if="fgJourneyPreview"
      class="nmtg-fgj-live-container"
    >
      <div
        v-if="journeyLoading"
        role="status"
        style="padding:18px 12px"
      >
        <i class="pi pi-spin pi-spinner"></i>
        Loading FG Department Journey...
      </div>

      <div
        v-else-if="journeyError"
        role="alert"
        style="padding:14px;color:#b91c1c"
      >
        <i class="pi pi-exclamation-triangle"></i>
        {{ journeyError }}
      </div>


      <FGDepartmentJourney
        v-else-if="(journeyFg && journeyData) || selectedImportedSo"
        :key="journeyFg?.item_id || importedJourneyRef || [selectedImportedSo?.source, selectedImportedSo?.source_id].join(':')"
        :fg="journeyFg || undefined"
        :journey="journeyData || undefined"
        :loading="journeyLoading"
        :refresh-journey="loadFgJourney"
        :local-traceability="importedTraceability"
        :imported-so="selectedImportedSo"
        :show-imported-rate="showImportedSoRates"
        @back="openAllRecordsPage"
      />

      <!-- NMTG_DISPATCH_EMPTY_STATE_RESTORE_V1 -->
      <section v-else class="nmtg-trace-empty">
        <div class="nmtg-trace-empty-icon">
          <i class="pi pi-sitemap"></i>
        </div>

        <h2>Search a Finished Good to begin</h2>

        <p>
          Product information, department journey,
          approval status, movement details and
          activity history will appear here.
        </p>
      </section>
    </div>
    <template v-else-if="!fgJourneyPreview">
   <nav class="dvv-tabs dispatch-main-tabs nmtg-dp-compact-tabs">
   <button type="button" :class="{active:!unallocatedTabOpen && tab==='production'}" @click="unallocatedTabOpen=false;tab='production'"><i class="pi pi-cog"></i> In Production</button>
   <button type="button" :class="{active:!unallocatedTabOpen && tab==='completed'}" @click="unallocatedTabOpen=false;tab='completed'"><i class="pi pi-check-circle"></i> Completed</button><button type="button" :class="{active:!unallocatedTabOpen && tab==='dispatched'}" @click="unallocatedTabOpen=false;tab='dispatched'"><i class="pi pi-send"></i> Dispatched</button>
     <button type="button" :class="{active:unallocatedTabOpen}" @click="unallocatedTabOpen=true"><i class="pi pi-list"></i> Unallocated SOs</button>
</nav>
  <UnallocatedSalesOrders
    v-if="unallocatedTabOpen"
    @allocation-saved="onUnallocatedWoSaved"
  />
  <template v-else>

  

<section class="dvv-toolbar dispatch-v2-toolbar nmtg-dp-compact-toolbar nmtg-dp-trial-toolbar">

    <!-- NMTG_DP_GROUPED_TOOLBAR_TRIAL_V1 -->

    <div class="dvv-search-wrap"><i class="pi pi-search"></i><InputText v-model="search" class="dvv-search" placeholder="Search SO, WO, customer, assembly..." @keyup.enter="load" /><button v-if="search" class="dvv-clear-search" @click="search='';load()" title="Clear search"><i class="pi pi-times"></i></button></div>

    <details class="nmtg-trial-menu nmtg-trial-period">

        <summary title="Planning period">
            <i class="pi pi-calendar"></i>

            <span>
                {{ period === 'advance'
                    ? 'Advance Plan'
                    : period === 'overdue'
                        ? 'Carry Fwd'
                        : period.charAt(0).toUpperCase() + period.slice(1)
                }}
            </span>

            <i class="pi pi-chevron-down"></i>
        </summary>

        <div class="nmtg-trial-dropdown"
             @click="$event.target.closest('button') &&
                ($event.currentTarget.closest('details').open = false)">
            <div class="period-select"><button v-for="p in ['daily','weekly','monthly','advance']" :key="p" :class="{active:period===p}" @click="period=p">
      <i
        :class="{
          'pi pi-calendar': p==='daily',
          'pi pi-calendar-plus': p==='weekly',
          'pi pi-calendar-clock': p==='monthly',
          'pi pi-inbox': p==='advance',
          'pi pi-history': p==='overdue'
        }"
        aria-hidden="true"
        style="margin-right:5px;font-size:12px"
      ></i>
      {{ p==='advance' ? 'Advance Plan'
        : (p==='overdue' ? 'Carry Fwd' : p[0].toUpperCase()+p.slice(1))
      }}
    </button></div>
        </div>

    </details>

    <label v-if="period!=='advance'" class="dispatch-date"><!-- NMTG_DISPATCH_CARRY_FORWARD_V2 -->
    <span>{{ period==='overdue' ? 'Overdue as of' : 'Delivery date' }}</span><span style="position:relative;display:inline-flex;align-items:center;gap:9px;padding:7px 11px;border:1px solid #dce5ef;border-radius:6px;white-space:nowrap">
  <span>{{formatDispatchDate(selectedDate)}}</span>
  <i class="pi pi-calendar"></i>
  <input
    type="date"
    v-model="selectedDate"
    aria-label="Select delivery date"
    style="position:absolute;right:0;top:0;width:38px;height:100%;opacity:0;cursor:pointer"
  />
</span></label>

    <div class="nmtg-trial-icon">
        <Button aria-label="Search" title="Search" label="Search" icon="pi pi-search" size="small" @click="load" />
    </div>

    

    <div class="nmtg-trial-icon">
        <div class="columns-wrap"><Button aria-label="Columns" title="Columns" label="Columns" icon="pi pi-table" severity="secondary" outlined size="small" @click="visibleCols=!visibleCols" />
<div v-if="visibleCols"
     class="columns-menu nmtg-dp-column-settings">

    <div class="nmtg-column-settings-heading">
        <strong>Columns</strong>

        <button type="button"
                class="nmtg-menu-close"
                aria-label="Close columns"
                @click.stop="visibleCols = false">
            <i class="pi pi-times"></i>
        </button>
    </div>

    <div class="nmtg-column-settings-legend">
        <span>Visible columns</span>
        <span>Lock</span>
    </div>

    <div class="nmtg-column-settings-list">

        <div
            v-for="c in periodColumns.filter(
                c => c[0] !== 'sr' &&
                (c[0] !== 'so_amount' || workspaceAdminPreview)
            )"
            :key="c[0]"
            class="nmtg-column-settings-row">

            <label>
                <input
                    type="checkbox"
                    :checked="!hidden.includes(c[0])"
                    @change="hidden = $event.target.checked
                        ? hidden.filter(k => k !== c[0])
                        : [...hidden, c[0]]"
                />

                <span>{{ c[1] }}</span>
            </label>

            <button
                type="button"
                class="nmtg-menu-lock"
                :class="{ 'is-locked': isFrozenColumn(c[0]) }"
                :aria-pressed="isFrozenColumn(c[0])"
                :aria-label="(isFrozenColumn(c[0])
                    ? 'Unlock ' : 'Lock ') + c[1]"
                :title="(isFrozenColumn(c[0])
                    ? 'Unlock ' : 'Lock ') + c[1]"
                @click.stop="togglePinnedColumn(c[0])">

                <i :class="isFrozenColumn(c[0])
                    ? 'pi pi-lock'
                    : 'pi pi-lock-open'"></i>

            </button>
        </div>
    </div>
</div></div>
    </div>

    <details class="nmtg-trial-menu nmtg-trial-more">

        <summary title="More actions" aria-label="More actions">
            <i class="pi pi-ellipsis-h"></i>
        </summary>

        <div class="nmtg-trial-dropdown">

            <div @click="$event.currentTarget.closest('details').open = false">
                <Button label="Export CSV" icon="pi pi-download" severity="secondary" outlined size="small" @click="exportCsv" />
            </div>

            <div class="nmtg-clear-in-menu"
          @click="$event.currentTarget.closest('details').open = false">

        <Button
            label="Clear Filters"
            icon="pi pi-filter-slash"
            severity="secondary"
            outlined
            size="small"
            @click="clearFilters"
        />
    </div>

    <DispatchSoTwoFileUpload v-if="soImportEditable" @applied="load" />



        </div>

    </details>

</section>
  
  

  <NMTGNativeTable class="dvv-table-card dispatch-assignment-table">
   <div v-if="period==='advance' && rows.some(r => r.allocation_id && !r.allocation_date)" class="nmtg-so-info">
    Some previously assigned SOs have no delivery date. They remain visible in Advance Plan until a date is verified.
   </div>
   <div class="dvv-table-info"><div><strong>
      {{ appliedGlobalSearch ? 'Global Search - ' + appliedGlobalSearch : period==='advance' ? 'Advance Plan - Available WO Qty' : label + ' - Delivery Plan' }}
      <small v-if="appliedGlobalSearch">All planning periods</small>
    </strong><span v-if="loading" role="status">Loading records</span><span v-else-if="!error">{{displayRows.length.toLocaleString('en-IN')}} records</span></div><div class="dvv-table-info-right">
<!-- NMTG_FG_STAGE_QTY_LEGEND_V2 -->
<!-- NMTG_DP_MOBILE_CONTROLS_V2 -->

<div class="nmtg-qty-legend">

    <span class="nmtg-legend-item">
        <i class="nmtg-legend-dot completed"></i>
        <span>Completed and moved on</span>
    </span>

    <span class="nmtg-legend-item">
        <i class="nmtg-legend-dot remaining"></i>
        <span>Remaining at stage</span>
    </span>

    <span class="nmtg-legend-item">
        <i class="nmtg-legend-dot total"></i>
        <span>Total Qty</span>
    </span>

</div>
</div></div>
   <!-- NMTG_DP_PAGED_RENDER_V4: all records still support filtering and CSV export. -->
   <div class="nmtg-dp-pager nmtg-pagination" aria-label="Planning table pagination">
     <span>Showing <b>{{ pagerStart }}–{{ pagerEnd }}</b> of <b>{{ displayRows.length.toLocaleString('en-IN') }}</b></span>
     <div class="nmtg-dp-pager-controls nmtg-page-actions">
       <label>Rows per page
         <select class="nmtg-page-size" v-model.number="pagerSize" @change="goPager(1)" aria-label="Rows per page">
           <option :value="25">25</option><option :value="50">50</option><option :value="100">100</option>
         </select>
       </label>
       <button type="button" title="First page" aria-label="First page" :disabled="loading || pagerActualPage===1" @click="goPager(1)"><i class="pi pi-angle-double-left"></i></button>
       <button type="button" title="Previous page" aria-label="Previous page" :disabled="loading || pagerActualPage===1" @click="goPager(pagerActualPage-1)"><i class="pi pi-angle-left"></i></button>
       <span class="nmtg-dp-page-number nmtg-page-label">Page {{ pagerActualPage }} / {{ pagerPages }}</span>
       <button type="button" title="Next page" aria-label="Next page" :disabled="loading || pagerActualPage===pagerPages" @click="goPager(pagerActualPage+1)"><i class="pi pi-angle-right"></i></button>
       <button type="button" title="Last page" aria-label="Last page" :disabled="loading || pagerActualPage===pagerPages" @click="goPager(pagerPages)"><i class="pi pi-angle-double-right"></i></button>
     </div>
   </div>
   

<!-- NMTG_DP_COMPACT_MOBILE_V1 -->

<div v-if="nmtgDispatchMobile && !appliedGlobalSearch"
     class="nmtg-dp-mobile-switch">

    <span>
        {{ nmtgDispatchCompact
            ? 'Compact View'
            : 'Full Table' }}
    </span>

    <button
        type="button"
        class="nmtg-mobile-switch-button"
        @click="toggleNmtgDispatchTable">

        <i :class="nmtgDispatchCompact
            ? 'pi pi-table'
            : 'pi pi-list'"></i>

        {{ nmtgDispatchCompact
            ? 'Full Table'
            : 'Compact View' }}

    </button>
</div>

<div ref="planningTableScroll" class="dvv-table-scroll dispatch-v2-scroll erp-grid-scroll">

<table v-if="nmtgDispatchCompact"
       class="erp-grid nmtg-dp-mobile-table">

    <colgroup>
        <col style="width:40%">
        <col style="width:25%">
        <col style="width:15%">
        <col style="width:80px">
    </colgroup>

    <thead>
        <tr>
            <th>SO / WO No. and Billing</th>
            <th>Assembly</th>
            <th>Planned Qty</th>
            <th scope="col" class="dispatch-assignment-action-cell">Actions</th>
        </tr>
    </thead>

    <tbody>

        <tr v-if="loading">
            <td colspan="4">Loading records...</td>
        </tr>

        <tr v-else-if="!pagedRows.length">
            <td colspan="4">No matching records.</td>
        </tr>

        <template v-else>

            <template
                v-for="row in pagedRows"
                :key="row.view_key || row.item_id || row.__section">

                <tr v-if="row.__section"
                    class="nmtg-carry-group-row nmtg-carry-group-overdue">

                    <td colspan="4"
                        class="nmtg-carry-dd-cell">

                        {{ row.__section }}

                    </td>
                </tr>

                <tr v-else
                    :class="{
                        'dispatch-clickable-row': !row.allocation_split,
                        'nmtg-so-readonly-row': row.allocation_split,
                        'nmtg-due-soft': dueHeatClass(row)==='nmtg-due-soft',
                        'nmtg-due-warn': dueHeatClass(row)==='nmtg-due-warn',
                        'nmtg-due-hot': dueHeatClass(row)==='nmtg-due-hot'
                    }"
                    :title="row.allocation_split
                        ? 'SO-specific stage actions are locked'
                        : ''"
                    @click="!row.allocation_split && openAssembly(row)">

                    <td>
                        <div class="nmtg-mobile-so-wo">

                            
        <div class="nmtg-so-inline">
          <strong v-if="row.so_no && row.so_no !== '-'">
        {{ row.so_no }}
    </strong>
        </div>
      

                            <span class="nmtg-mobile-wo"
     v-if="row.work_order_no && row.work_order_no !== '-'">
                                {{ row.work_order_no }}
                            </span>
                            <PartialBillingCell :row="row" :quantities="billingQuantities(row)"
                              @open="billingRow = row" />
                        </div>
                    </td>

                    <td class="nmtg-mobile-assembly">
                        {{ row.assembly_name || '-' }}
                    </td>

                    <td class="nmtg-mobile-qty">
                        {{ nmtgMobilePlannedQty(row) }}
                        <span v-if="row.allocation_error" class="nmtg-so-error-text" :title="row.allocation_error">Check qty</span>
                    </td>
                    <td class="dispatch-assignment-action-cell" @click.stop>
      <AssignedSoActions :row="row" :can-assign="soAllocationEditable"
        @open="mode => openAssignedSo(mode,row)" @assign="openSoAllocation(row)" />
    </td>

                </tr>

            </template>

        </template>

    </tbody>

</table>

<table v-else class="dvv-table dispatch-v2-table erp-grid">
    <thead>
  <tr>
    <th
      v-for="[key,title,width] in activeColumns"
      :key="key"
      :style="{width:colWidth(key,width),minWidth:colWidth(key,width),position:'relative',...frozenColumnStyle(key)}"
      class="nmtg-header-filter-th" :class="{'nmtg-dp-frozen':isFrozenColumn(key)}"
      draggable="true"
      @dragstart="onColDragStart(key,$event)"
      @dragover.prevent
      @drop="onColDrop(key)"
    >
      <div class="dvv-th-inner nmtg-header-filter-inner erp-grid-th">
      
        <button
          type="button"
          class="dvv-th-sort erp-grid-sort"
          @click="sortBy(key)"
        >
          {{ title }}
          <i
            v-if="sortField===key"
            :class="sortAsc
              ? 'pi pi-sort-amount-up-alt'
              : 'pi pi-sort-amount-down'"
          ></i>
          <i
            v-else-if="key!=='sr'"
            class="pi pi-sort-alt muted-sort"
          ></i>
        </button>

        <button
          v-if="key!=='sr'"
          type="button"
          class="nmtg-header-filter-button erp-grid-filter"
          :class="{active:!!filters[key]}"
          :title="'Filter ' + title"
          :aria-label="'Filter ' + title"
          @click.stop="toggleHeaderFilter(key,$event)"
        >
          <i class="pi pi-filter" aria-hidden="true"></i>
        </button>
      </div>

      <span
        class="nmtg-col-resizer"
        title="Drag to resize"
        @mousedown="startColResize(key,width,$event)"
        @click.stop
      ></span>

      <Teleport to="body">
        <template v-if="key!=='sr' && openHeaderFilter===key">
          <div
            class="nmtg-filter-v3-backdrop"
            @click="closeHeaderFilter"
          ></div>

          <div
            class="nmtg-filter-v3-popup nmtg-filter-v41-popup nmtg-standard-filter-popup"
            :style="{
              top:headerFilterPosition.top+'px',
              left:headerFilterPosition.left+'px',
              maxHeight:headerFilterPosition.maxHeight+'px'
            }"
            role="dialog"
            :aria-label="'Filter ' + title"
            @click.stop
            @keydown.esc.stop="closeHeaderFilter"
          >
            <div class="nmtg-filter-v3-heading">
              <strong>{{ title }}</strong>
              <button
                type="button"
                title="Close"
                @click.stop="closeHeaderFilter"
              >
                <i class="pi pi-times"></i>
              </button>
            </div>

            <div class="nmtg-filter-v3-search">
              <i class="pi pi-search"></i>
              <input
                v-model="headerFilterSearch"
                type="text"
                :placeholder="'Search ' + title"
                :aria-label="'Search ' + title"
              />
            </div>

            <div class="nmtg-filter-v41-tools">
              <button
                type="button"
                @click="selectAllHeaderFilter(key)"
              >Select All</button>
              <button
                type="button"
                @click="clearHeaderFilterDraft"
              >Clear All</button>
            </div>

            <div class="nmtg-filter-v3-options">
              <label
                v-for="option in searchedHeaderFilterOptions(key)"
                :key="option"
                class="nmtg-filter-v41-option"
                :class="{
                  selected:headerFilterDraft.includes(String(option))
                }"
              >
                <input
                  type="checkbox"
                  :checked="headerFilterDraft.includes(String(option))"
                  @change="toggleHeaderFilterValue(option)"
                />
                <span :title="String(option)">{{ option }}</span>
              </label>

              <div
                v-if="searchedHeaderFilterOptions(key).length===0"
                class="nmtg-filter-v3-empty"
              >
                No matching values
              </div>
            </div>

            <div class="nmtg-filter-v41-footer">
              <span>{{ headerFilterDraft.length }} selected</span>
              <div class="nmtg-filter-v41-actions">
                <button
                  type="button"
                  class="nmtg-filter-v41-cancel"
                  @click="closeHeaderFilter"
                >Cancel</button>
                <button
                  type="button"
                  class="nmtg-filter-v41-apply"
                  @click="applyHeaderFilter(key)"
                >Apply</button>
              </div>
            </div>
          </div>
        </template>
      </Teleport>
    </th>
    <th scope="col" class="dispatch-assignment-action-cell">Actions</th>
  </tr>
</thead>
    <tbody><tr v-if="loading"><td :colspan="activeColumns.length + 1" class="dispatch-empty">Loading records...</td></tr>
    <tr v-else-if="error"><td :colspan="activeColumns.length + 1" class="dispatch-empty" role="alert">{{ error }}</td></tr>
    <tr v-else-if="displayRows.length===0"><td :colspan="activeColumns.length + 1" class="dispatch-empty">{{ appliedGlobalSearch ? 'No matching search records.' : period==='advance'
      ? 'No advance WO balances found for this selection.'
      : (period==='overdue' ? 'No overdue undispatched records found for this selection.'
      : 'No matching records for this delivery period. Try another date or planning period.')
    }}</td></tr>
    <template
      v-for="(row,i) in (loading?[]:pagedRows)"
      :key="row.view_key || row.item_id"
    >
      <tr
        v-if="row.__section"
        class="nmtg-carry-group-row"
        :class="'nmtg-carry-group-overdue'"
      >
        <td :colspan="activeColumns.length + 1" class="nmtg-carry-dd-cell"><div class="nmtg-carry-dd-inner">
          <i
            :class="'fa fa-calendar'"
            aria-hidden="true"
          ></i>
          {{ row.__section }}
          
        </div></td>
      </tr>
      <tr v-else-if="row.source_readonly" class="nmtg-so-readonly-row" :title="row.source_detail">
        <td v-for="[key] in activeColumns" :key="key"
            :class="{'nmtg-dp-frozen':isFrozenColumn(key)}" :style="frozenColumnStyle(key)">
          <span v-if="key === 'allocation_kind'" class="nmtg-so-kind nmtg-source-search-status"
                :title="row.source_detail">{{ row.allocation_kind }}</span>
          <span v-else-if="key === 'so_date' || key === 'delivery_date'">{{ formatDispatchDate(row[key]) }}</span>
          <span v-else-if="key === 'so_report_qty'" :title="row.source_due_quantity ? 'Uploaded SO due quantity' : undefined">
            {{ row.so_report_qty == null ? '-' : Number(row.so_report_qty).toLocaleString('en-IN') + ' Nos.' }}
          </span>
          <span v-else>{{ (row[key] ?? '') === '' ? '-' : row[key] }}</span>
        </td>
        <td class="dispatch-assignment-action-cell"></td>
      </tr>
      <tr
        v-else
        :class="{
          'dispatch-clickable-row': !row.allocation_split,
          'nmtg-so-readonly-row': row.allocation_split,
          'nmtg-due-soft': dueHeatClass(row)==='nmtg-due-soft',
          'nmtg-due-warn': dueHeatClass(row)==='nmtg-due-warn',
          'nmtg-due-hot': dueHeatClass(row)==='nmtg-due-hot'
        }"
        :title="row.allocation_split ? 'WO-wide stage quantities shown for reference. SO-specific stage actions are locked in this draft.' : ''"
        @click="!row.allocation_split && openAssembly(row)"
      ><td v-for="[key] in activeColumns" :key="key" :class="{'dispatch-number':key==='calculated_fg_qty','nmtg-dp-frozen':isFrozenColumn(key)}" :style="frozenColumnStyle(key)">
      <template v-if="key==='sr'">{{pagerStart + i}}</template>
      <template v-else-if="key==='so_no'">
        <div class="nmtg-so-inline" @click.stop>
          <strong>{{ row.so_no || '-' }}</strong>
          <small v-if="!row.so_no && /^S\d{5,}$/i.test(appliedGlobalSearch) &&
                       row.uploaded_identifiers?.includes(appliedGlobalSearch.toUpperCase())">
            Uploaded SO {{ appliedGlobalSearch.toUpperCase() }}
          </small>
        </div>
      </template>
      <template v-else-if="key==='allocation_kind'">
        <span class="nmtg-so-kind" :class="row.allocation_kind==='Advance Plan' ? 'is-advance' : 'is-so'">
         {{ row.allocation_kind || 'Existing SO' }}
        </span>
      </template>
      <template v-else-if="key==='historical_dispatched_qty' || key==='historical_pending_qty'">
  <span
    v-if="row.allocation_split && row.historical_dispatch_status"
    title="WO-level history cannot be attributed to this SO allocation"
  >WO-level</span>
  <strong
    v-else-if="row[key] !== null && row[key] !== undefined"
    style="white-space:nowrap"
  >{{ Number(row[key]).toLocaleString('en-IN') }} Nos.</strong>
  <span v-else>-</span>
</template>
<template v-else-if="key==='historical_dispatch_status'">
  <span
    :title="row.allocation_split
      ? 'Historical quantities are WO-level, not SO-specific'
      : 'Historical WO dispatch quantity reconciliation'"
  >
    {{ row.allocation_split && row.historical_dispatch_status
       ? 'WO-level / SO review'
       : (row.historical_dispatch_status || '-') }}
  </span>
</template>
<template v-else-if="key==='calculated_fg_qty'">
  <span
    v-if="row.calculated_fg_qty !== null && row.calculated_fg_qty !== undefined"
    style="font-weight:700;color:#174b81;white-space:nowrap"
    :title="(row.fg_qty_warnings || []).join('; ')"
  >
    {{row.calculated_fg_qty}} Nos.
    <i
      v-if="row.fg_qty_status !== 'OK'"
      class="pi pi-exclamation-triangle"
      style="color:#b7791f;margin-left:5px"
    ></i>
  </span>
  <span
    v-else
    style="font-weight:600;color:#a16207;white-space:nowrap"
    :title="(row.fg_qty_warnings || []).join('; ')"
  >
    <i class="pi pi-exclamation-circle"></i> Verify
  </span>
  <span v-if="row.allocation_error" class="nmtg-so-error-text" :title="row.allocation_error">Check qty</span>
</template>
      <template v-else-if="key==='production_date'">
  <!-- NMTG_PRODUCTION_POPUP_V2 -->
  <div class="nmtg-pd-compact-cell" @click.stop>
    <span>{{ formatDispatchDate(row.production_date || row.delivery_date) }}</span>
<button
      v-if="productionDateEditable && !row.allocation_split"
      type="button"
      class="nmtg-pd-calendar-button"
      title="Edit Production Date"
      aria-label="Edit Production Date"
      @click.stop="beginProductionDateEdit(row)"
    >
      <i class="pi pi-calendar" aria-hidden="true"></i>
    </button>
<button
      v-if="String(row.production_date_remark || '').trim()"
      type="button"
      class="nmtg-pd-remark-button"
      title="View Production Date Remark"
      aria-label="View Production Date Remark"
      @click.stop="showProductionRemark(row, $event)"
    >
      <i class="fa fa-commenting-o" aria-hidden="true"></i>
    </button>
    
    

  </div>
</template>
<!-- NMTG_RECORD_IMPORTED_DATES_UI_V1 -->
<template v-else-if="key==='so_report_qty'">
  <strong>
    {{ row.so_report_qty == null
      ? '-'
      : Number(row.so_report_qty).toLocaleString('en-IN') + ' Nos.' }}
  </strong>
</template>
<template v-else-if="key==='so_date'">
  <span>{{ formatDispatchDate(row.so_date) }}</span>
</template>
<template v-else-if="key==='delivery_date'">
  <!-- NMTG_SINGLE_IMPORTED_DD_LAYOUT_V2 -->
  <div class="nmtg-pd-compact-cell" @click.stop
       :title="row.source_dd_ambiguous
         ? 'Multiple SO delivery dates; exact source line not identified'
         : 'Delivery Date from uploaded SO Excel'">
    <span>{{ formatDispatchDate(row.source_delivery_date || (appliedGlobalSearch ? row.delivery_date : null)) }}</span>
  </div>
</template>
<template v-else-if="key==='plan_type'">
        <span
          class="nmtg-carry-plan-type"
          :class="row.plan_type==='Carry Forward'
            ? 'is-overdue' : 'is-current'"
        >
          <i
            :class="row.plan_type==='Carry Forward'
              ? 'fa fa-history'
              : 'fa fa-calendar-check-o'"
            aria-hidden="true"
          ></i>
          {{ row.plan_type || 'Current Plan' }}
        </span>
      </template>

      <template v-else-if="key==='overdue_days'">
        <span
          :class="{
            'nmtg-carry-days': Number(row.overdue_days || 0) > 0
          }"
        >
          {{ row.overdue_days || 0 }}
        </span>
      </template>

      <template v-else-if="key==='assembly_name'">
        <span>{{row.assembly_name}}</span>
      </template>
      <!-- NMTG_DISPATCH_COMPACT_APPROVAL_V1 -->
<!-- NMTG_APPROVAL_DROPDOWN_UX_V2 -->

      <!-- NMTG_LAST_UPDATED_SEPARATE_V2 -->
      
<template v-else-if="key === 'last_updated'">
  <div
    class="nmtg-last-updated-dataview"
    :title="latestDepartmentUpdate(row)"
  >
    {{ latestDepartmentUpdate(row) }}
  </div>
</template>

<template v-else-if="key.endsWith('_note')">
  <!-- NMTG_FG_STAGE_QTY_UI_V1 -->
  <div
    class="nmtg-approval-cell nmtg-approval-select-v2"
    :title="row.allocation_split && stageQtyFor(row, key)?.allocationScoped
      ? 'Allocation-based stage share, not separate SO production. WO recorded: ' + stageQtyFor(row, key).woDone + ' / ' + stageQtyFor(row, key).woTotal + ' Nos.'
      : ''"
    @click.stop
    :style="qtyOnlyStage(key)
      ? 'display:flex;flex-direction:row;align-items:center;justify-content:center;gap:10px;white-space:nowrap'
      : ''"
  >
    <span v-if="stageQtyFor(row, key)" class="nmtg-rpt">
      <span class="nmtg-rpt-box r"><b>{{ stageQtyFor(row, key).done }}</b></span>
      <span class="nmtg-rpt-box p"><b>{{ stageQtyFor(row, key).remaining }}</b></span>
      <span class="nmtg-rpt-box t"><b>{{ stageQtyFor(row, key).total }}</b></span>
      <span v-if="stageQtyFor(row, key).date" class="nmtg-rpt-date">{{ formatDispatchDate(stageQtyFor(row, key).date) }}</span>
    </span>
    <Select
      v-if="!qtyOnlyStage(key)"
      :key="row.item_id + '_' + key + '_' + approvalSelectVersion"
      :modelValue="approvalStatus(row,key)"
      :options="departmentActions"
      :disabled="row.allocation_split || !permissions[key] || (key==='dispatch_note' && Number(row.is_dispatched)===1) || (key==='store_note' && period==='monthly') || !!saving[row.item_id+'_'+key] || storeLocked(row, key)"
      filter
      filterPlaceholder="Search status..."
      appendTo="body"
      :showClear="false"
      class="nmtg-approval-prime-select"
      :class="approvalStatusClass(approvalStatus(row,key))"
      :aria-label="'Select ' + key.replace('_note','') + ' action'"
      @update:modelValue="chooseApprovalStatus(row,key,$event)"
      @click.stop
    >
      <template #value="{ value }">
        <span
          v-if="value"
          class="nmtg-approval-status-with-icon"
        >
          <i :class="approvalStatusIcon(value)" aria-hidden="true"></i>
          <span>{{ value }}</span>
        </span>
        <span v-else>Select Status</span>
      </template>
      <template #option="{ option }">
        <span class="nmtg-approval-status-with-icon">
          <i :class="approvalStatusIcon(option)" aria-hidden="true"></i>
          <span>{{ option }}</span>
        </span>
      </template>
    </Select>
  
    <button
      type="button"
      class="nmtg-approval-remark-view"
      :class="{ 'has-remark': String(row[key] || '').trim().length > 0 }"
      :title="String(row[key] || '').trim() ? 'View saved remark' : 'No remark saved'"
      :aria-label="'View ' + key.replace('_note','') + ' remark'"
      @click.stop="openRemarkViewer($event,row,key)"
    >
      <i class="fa fa-commenting-o" aria-hidden="true"></i>
    </button>

    <Teleport to="body">
      <template v-if="remarkViewer?.key === String(row.item_id) + '_' + key">
        <div
          style="position:fixed;inset:0;z-index:99990;background:transparent"
          @click.stop="closeRemarkViewer"
        ></div>
        <div
          role="dialog"
          aria-label="Saved approval remark"
          :style="{
            position:'fixed',
            top: remarkViewer.top + 'px',
            left: remarkViewer.left + 'px',
            width: remarkViewer.width + 'px',
            zIndex:99991,
            background:'#fff',
            border:'1px solid #dce5ef',
            borderRadius:'10px',
            boxShadow:'0 12px 35px rgba(15,23,42,.16)',
            padding:'15px',
            boxSizing:'border-box'
          }"
          @click.stop
        >
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px">
            <strong style="font-size:13px;color:#193452">
              {{ remarkViewer.title }}
            </strong>
            <button
              type="button"
              title="Close remark"
              aria-label="Close remark"
              @click.stop="closeRemarkViewer"
              style="border:0;background:transparent;color:#64748b;cursor:pointer"
            >
              <i class="pi pi-times"></i>
            </button>
          </div>
          <div style="font-size:11px;color:#64748b;margin-bottom:8px">
            Saved Status: {{ remarkViewer.status }}
          </div>
          <div
            style="font-size:12px;color:#334155;line-height:1.65;white-space:pre-wrap;overflow-wrap:anywhere;max-height:240px;overflow-y:auto"
          >
            {{ remarkViewer.note || 'No remark saved.' }}
          </div>
        </div>
      </template>
    </Teleport>

  </div>
  <!-- NMTG_BILLING_DISPATCH_DATES_V1 -->
  <div
    v-if="key === 'dispatch_note' && Number(row.is_dispatched) === 1 && row.actual_dispatch_date"
    class="nmtg-rpt-date"
  >
    {{ formatDispatchDate(row.actual_dispatch_date) }}
  </div>

<Teleport to="body">
    <div
      v-if="editingApproval === row.item_id + '_' + key"
      class="nmtg-approval-overlay"
      @click.self="closeApprovalEdit"
    >
      <div
        class="nmtg-approval-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Edit department action"
        @click.stop
      >
        <div class="nmtg-approval-modal-header">
          <div>
            <div class="nmtg-approval-modal-eyebrow">
              DISPATCH PLANNING
            </div>
            <h3>
              {{ key.replace('_note','').toUpperCase() }} Action
            </h3>
          </div>
          <button
            type="button"
            class="nmtg-approval-close"
            aria-label="Close"
            @click="closeApprovalEdit"
          >
            <i class="pi pi-times"></i>
          </button>
        </div>

        <div class="nmtg-approval-modal-body">
          <div class="nmtg-approval-assembly">
            {{ row.assembly_name || 'Assembly' }}
          </div>

          <!-- NMTG_MODAL_ACTION_DROPDOWN_REMOVAL_V1 -->
          <div
            style="display:flex;align-items:center;gap:9px;
                   padding:11px 13px;margin:5px 0 18px;
                   background:#f3f7fb;border:1px solid #dce5ef;
                   border-radius:8px;color:#193452;
                   font-size:13px;font-weight:700"
          >
            <i
              :class="approvalStatusIcon(approvalDraft.status)"
              aria-hidden="true"
            ></i>
            <span>{{ approvalDraft.status }}</span>
          </div>

          <div v-if="approvalDraft.status !== 'Approved'">
<label class="nmtg-approval-label">
            Remark
            <span
              v-if="['Pending','On Hold','Rejected'].includes(approvalDraft.status)"
              class="nmtg-approval-required"
            >
              Required *
            </span>
            <span v-else class="nmtg-approval-optional">
              Optional
            </span>
          </label>

          <textarea
            v-model="approvalDraft.note"
            maxlength="1000"
            rows="4"
            class="nmtg-approval-textarea"
            :placeholder="
              ['Pending','On Hold','Rejected'].includes(approvalDraft.status)
                ? 'Please explain the reason...'
                : 'Add a remark (optional)...'
            "
          ></textarea>

          <div class="nmtg-approval-character-count">
            {{ approvalDraft.note.length }} / 1000
          </div>

          <div
            v-if="['Pending','On Hold','Rejected'].includes(approvalDraft.status)
              && !approvalDraft.note.trim()"
            class="nmtg-approval-validation"
          >
            <i class="pi pi-info-circle"></i>
            A reason is required for this action.
          </div>
        </div>

        
          </div>

          <div class="nmtg-approval-modal-footer">
          <button
            type="button"
            class="nmtg-approval-cancel"
            @click="closeApprovalEdit"
          >
            Cancel
          </button>

          <button
            type="button"
            class="nmtg-approval-save"
            :disabled="
              !!saving[row.item_id+'_'+key]
              || (
                ['Pending','On Hold','Rejected'].includes(approvalDraft.status)
                && !approvalDraft.note.trim()
              )
            "
            @click="commitApprovalEdit(row,key)"
          >
            <i class="pi pi-save"></i>
            {{ saving[row.item_id+'_'+key] ? 'Saving...' : 'Save Action' }}
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
<!-- NMTG_INLINE_BILLING_CHIPS_UI_V1 -->
<template v-else-if="key==='billing_term'">
  <div class="nmtg-inline-billing-terms" @click.stop>
    <template v-if="billingTermsEditable && row.customer_name">
      <button
        v-for="choice in ['PI', 'CR', null]"
        :key="choice || 'unset'"
        type="button"
        class="nmtg-billing-chip"
        :class="{
          'is-selected': (row.billing_term || null) === choice
        }"
        :disabled="billingTermBusy"
        @click.stop="saveInlineBillingTerm(row, choice)"
      >
        {{ choice || 'Not Set' }}
      </button>
    </template>

    <span v-else class="nmtg-billing-readonly">
      {{ row.billing_term || 'Not Set' }}
    </span>
  </div>
</template>

<template v-else-if="key === 'sales_status'">
  <PartialBillingCell :row="row" :quantities="billingQuantities(row)"
    @open="billingRow = row" />
</template>
<template v-else>{{key === 'delivery_date' ? formatDispatchDate(row[key]) : (row[key] ?? '-')}}</template>
    </td>
    <td class="dispatch-assignment-action-cell" @click.stop>
      <AssignedSoActions :row="row" :can-assign="soAllocationEditable"
        @open="mode => openAssignedSo(mode,row)" @assign="openSoAllocation(row)" />
    </td>
    </tr></template></tbody>
   <tfoot
  v-if="!loading && workspaceAdminPreview && activeColumns.some(c => c[0] === 'so_amount')"
  class="nmtg-dp-rate-total-footer"
>
  <tr>
    <td
      v-for="[key,title,width] in activeColumns"
      :key="key"
      :style="{
        width: colWidth(key,width),
        minWidth: colWidth(key,width),
        ...frozenColumnStyle(key)
      }"
      :class="{ 'nmtg-dp-frozen': isFrozenColumn(key) }"
    >
      <strong v-if="key === 'so_amount'">
        {{ filteredRateEntries.length ? '₹ ' + formattedRateTotal : '—' }}
      </strong>
      <span v-else-if="key === activeColumns[0][0]">
        Total SO Amount ({{ filteredRateEntries.length }} rows)
      </span>
    </td>
    <td class="dispatch-assignment-action-cell"></td>
  </tr>
</tfoot>
</table></div>
   <div v-if="displayRows.length > pagerSize" class="nmtg-dp-pager nmtg-dp-pager-bottom nmtg-pagination" aria-label="Planning table pagination bottom">
     <span>Showing <b>{{ pagerStart }}–{{ pagerEnd }}</b> of <b>{{ displayRows.length.toLocaleString('en-IN') }}</b></span>
     <div class="nmtg-dp-pager-controls nmtg-page-actions">
       <button type="button" title="First page" aria-label="First page" :disabled="loading || pagerActualPage===1" @click="goPager(1)"><i class="pi pi-angle-double-left"></i></button>
       <button type="button" title="Previous page" aria-label="Previous page" :disabled="loading || pagerActualPage===1" @click="goPager(pagerActualPage-1)"><i class="pi pi-angle-left"></i></button>
       <span class="nmtg-dp-page-number nmtg-page-label">Page {{ pagerActualPage }} / {{ pagerPages }}</span>
       <button type="button" title="Next page" aria-label="Next page" :disabled="loading || pagerActualPage===pagerPages" @click="goPager(pagerActualPage+1)"><i class="pi pi-angle-right"></i></button>
       <button type="button" title="Last page" aria-label="Last page" :disabled="loading || pagerActualPage===pagerPages" @click="goPager(pagerPages)"><i class="pi pi-angle-double-right"></i></button>
     </div>
   </div>
  </NMTGNativeTable>
  </template>
   </template>
 </main>

 <AssignedSoDrawer v-if="assignedSoDrawer" v-bind="assignedSoDrawer"
   @close="assignedSoDrawer=null" @saved="assignedSoSaved" />

 <PartialBillingDrawer
   v-if="billingRow" :row="billingRow" @close="billingRow = null" @saved="updateBillingRows"
 />
 <DispatchSoBatchAllocator
  v-if="soBatchTarget"
  :item-id="Number(soBatchTarget.item_id)"
  :preferred-wo="String(soBatchTarget.work_order_no || '')"
  :available-qty="Number(soBatchTarget.allocation_qty || 0)"
  :existing-source-line-ids="(soBatchTarget.so_allocations || []).map(a => a.source_line_id).filter(id => id != null)"
  :existing-manual-so-nos="(soBatchTarget.so_allocations || []).filter(a => a.source_line_id == null).map(a => a.so_no)"
  @close="soBatchTarget = null"
  @saved="onSoBatchSaved"
/>
<!-- NMTG_ADV_SO_ALLOC_V1: Planning SO split entry (not dispatch). -->
 <!-- NMTG_SO_MODAL_INTERACTION_FIX_V6_1: close only with X / Cancel -->
 <div v-if="soAllocationDialog" class="nmtg-so-overlay">
  <div class="nmtg-so-modal" role="dialog" aria-modal="true" aria-label="Sales Order allocation" @click.stop>
   <div class="nmtg-so-modal-head">
    <div><small>ADVANCE PLAN · SO ALLOCATION</small><h3>{{ soAllocationIsEdit ? 'Edit Sales Order' : 'Assign Sales Order' }}</h3></div>
    <button type="button" title="Close" @click="closeSoAllocation"><i class="pi pi-times"></i></button>
   </div>
   <p><b>WO {{ soAllocationDialog.work_order_no }}</b> · {{ soAllocationDialog.assembly_name }}</p>
   <p class="nmtg-so-balance">{{ soAllocationIsEdit ? 'Maximum allowed for this SO:' : 'Available to allocate:' }} <b>{{ soAllocationMaxQty }} Nos.</b></p>
   <div class="nmtg-so-modal-main" :class="{ 'nmtg-so-modal-main--edit': soAllocationIsEdit }">
   <div v-if="!soAllocationIsEdit" class="nmtg-so-source-panel">
    <div class="nmtg-so-source-heading">
     <div>
      <span class="nmtg-so-eyebrow">STEP 1 · SOURCE MATCH</span>
      <h4>Matching Sales Orders</h4>
      <p>Exact FG model and size from your uploaded Excel file</p>
     </div>
     <span class="nmtg-so-match-count">{{ soSourceRows.length }} match{{ soSourceRows.length === 1 ? '' : 'es' }}</span>
    </div>
    <div class="nmtg-so-identity" title="FG item code / model / size">{{ soSourceContext }}</div>
    <div v-if="soSourceBusy || soSourceUploadBusy" class="nmtg-so-state" role="status">
     <i class="pi pi-spin pi-spinner"></i> Loading SO records…
    </div>
    <p v-if="soSourceError" class="nmtg-so-error" role="alert">{{ soSourceError }}</p>
    <template v-if="soSourceRows.length">
     <label for="nmtg-so-search" class="nmtg-so-search-label">Search by SO or customer</label>
     <input id="nmtg-so-search" v-model.trim="soSourceSearch" type="search"
      class="nmtg-so-search" placeholder="Search SO number or customer…" autocomplete="off" />
     <div class="nmtg-so-option-list" role="group" aria-label="Matching Sales Order lines">
      <button v-for="entry in soSourceFilteredRows" :key="entry.id"
       type="button" class="nmtg-so-option"
       :class="{ 'is-selected': String(soSourceSelected) === String(entry.id) }"
       :aria-pressed="String(soSourceSelected) === String(entry.id)"
       :disabled="soSourceBusy || soAllocationBusy"
       @click="soSourceSelected = String(entry.id); chooseSoSourceLine()">
       <span class="nmtg-so-option-top">
        <strong>{{ entry.so_no }}</strong>
        <span class="nmtg-so-option-row">Excel row {{ entry.source_row }}</span>
        <i :class="String(soSourceSelected) === String(entry.id) ? 'pi pi-check-circle' : 'pi pi-circle'" aria-hidden="true"></i>
       </span>
       <span class="nmtg-so-option-customer">{{ entry.customer_name }}</span>
       <span class="nmtg-so-option-bottom">
        <span>Available <b>{{ entry.available_qty }}</b> / Due {{ entry.due_qty }}</span>
        <span>DD {{ entry.delivery_date }}</span>
        <!-- NMTG_HIDE_SO_RATE_IN_MODAL_V1 -->
       </span>
      </button>
      <div v-if="!soSourceFilteredRows.length" class="nmtg-so-no-filter-match">
       No matching SO or customer for this search.
      </div>
     </div>
    </template>
    <p v-else-if="!soSourceBusy && !soSourceUploadBusy" class="nmtg-so-empty">
     {{ soSourceInfo || 'No exact SO match from the imported Excel. Manual assignment remains available.' }}
    </p>
    <p v-if="soSourceRows.length" class="nmtg-so-source-summary">{{ soSourceInfo }}</p>
    <details class="nmtg-so-replace-source">
     <summary><i class="pi pi-file-excel" aria-hidden="true"></i> Replace imported SO Excel</summary>
     <label>Sales Order Due with rate.xlsx
      <input type="file" accept=".xlsx" :disabled="soSourceUploadBusy || soAllocationBusy"
       @change="uploadSoSourceExcel" />
     </label>
     <small>Replacing source data affects available suggestions. It does not assign any WO automatically.</small>
    </details>
   </div>
   <div class="nmtg-so-workflow-side">
     <section v-if="!soAllocationIsEdit && soSourceSelected" class="nmtg-so-wo-picker" aria-label="Choose eligible work order">
      <div class="nmtg-so-wo-heading">
       <div>
        <span class="nmtg-so-step-tag">STEP 2 Â· WORK ORDER</span>
        <h4>Choose Work Order</h4>
       </div>
       <div v-if="soWoRemaining !== null" class="nmtg-so-remaining-pill">
        <strong>{{ soWoRemaining }}</strong> Nos. remaining
       </div>
      </div>
      <p class="nmtg-so-wo-intro">Select one eligible WO for this Sales Order. No allocation is saved until you confirm.</p>
      <p v-if="soWoBusy" class="nmtg-so-wo-loading" role="status"><i class="pi pi-spin pi-spinner"></i> Finding eligible work orders...</p>
      <p v-if="soWoError" class="nmtg-so-error" role="alert">{{ soWoError }}</p>
      <div v-if="soWoSuggestions.length" class="nmtg-so-wo-options" role="group" aria-label="Work Order alternatives">
       <button v-for="wo in soWoSuggestions" :key="wo.fg_item_id" type="button"
        class="nmtg-so-wo-card" :class="{ 'is-selected': soWoSelected === String(wo.fg_item_id) }"
        :aria-pressed="soWoSelected === String(wo.fg_item_id)"
        :disabled="soWoBusy || soAllocationBusy" @click="selectSuggestedWo(wo)">
        <span class="nmtg-so-wo-radio" aria-hidden="true"><i v-if="soWoSelected === String(wo.fg_item_id)" class="pi pi-check"></i></span>
        <span class="nmtg-so-wo-card-id"><strong>{{ wo.work_order_no }}</strong><small>{{ wo.fg_item_code }}</small></span>
        <span class="nmtg-so-wo-card-stat"><small>Available</small><strong>{{ wo.wo_available_qty }}</strong></span>
        <span class="nmtg-so-wo-card-stat nmtg-so-wo-card-stat--suggest"><small>Can allocate</small><strong>{{ wo.suggested_qty }}</strong></span>
       </button>
      </div>
      <p v-if="!soWoBusy && !soWoError && soWoSuggestions.length && !selectedSoWo" class="nmtg-so-wo-hint">Select a WO above to enter the allocation quantity.</p>
      <p v-if="selectedSoWo" class="nmtg-so-wo-confirmation"><i class="pi pi-check-circle"></i> Selected: <b>{{ selectedSoWo.work_order_no }}</b></p>
     </section>
    <div class="nmtg-so-modal-fields">
    <div class="nmtg-so-fields-title"><strong>Allocation Details</strong><span>{{ soSourceSelected && !soAllocationIsEdit ? 'STEP 3' : 'STEP 2' }}</span></div>
    <label>Sales Order No.<input v-model.trim="soAllocationNo" :readonly="!!soSourceSelected" required maxlength="64" placeholder="e.g. 999" autofocus /></label>
    <label>Allocation Qty<input v-model="soAllocationQty" required type="number" min="1" step="1" :max="!soAllocationIsEdit && soSourceSelected ? soEffectiveMaxQty : soAllocationMaxQty" placeholder="e.g. 25" /></label>
    <div class="nmtg-so-customer-field">
     <label for="nmtg-so-customer">Customer Name <span class="nmtg-so-required">*</span></label>
     <Select inputId="nmtg-so-customer" v-model="soCustomerName"
       :options="soCustomerOptions" filter :loading="soCustomerLoading" :disabled="!!soSourceSelected"
       filterPlaceholder="Type to find a customer..." placeholder="Select customer"
       appendTo="self" class="nmtg-so-customer-select"
       @filter="filterSoCustomers" />
     <span v-if="soCustomerError" class="nmtg-so-error" role="alert">{{ soCustomerError }}</span>
     <small class="nmtg-so-customer-hint">Search existing customers by typing their name.</small>
    </div>
    <div class="nmtg-so-delivery">
  <label for="nmtg-so-delivery-date">
    SO Delivery Date
  </label>

  <DatePicker
    inputId="nmtg-so-delivery-date"
    v-model="soAllocationCalendarValue"
    dateFormat="dd-mm-yy"
    :manualInput="false"
    :disabled="soAllocationBusy || !!soSourceSelected"
    appendTo="body"
    showIcon
    iconDisplay="input"
    showButtonBar
    class="nmtg-so-prime-datepicker"
    panelClass="nmtg-so-prime-calendar-panel"
  />

  <small>
    Used to place the assigned quantity in Daily / Weekly / Monthly plans.
  </small>
</div>
   </div>
    </div> <!-- /nmtg-so-workflow-side -->
   </div>
   <div v-if="soAllocationError" class="nmtg-so-error" role="alert">{{ soAllocationError }}</div>
   <div class="nmtg-so-foot">
    <button type="button" @click="closeSoAllocation" :disabled="soAllocationBusy">Cancel</button>
    <button type="button" class="nmtg-so-primary" :disabled="soAllocationBusy || (!!soSourceSelected && (soWoBusy || !!soWoError || !selectedSoWo || soEffectiveMaxQty < 1))" @click="saveSoAllocation">
      <i class="pi pi-check"></i> {{ soAllocationBusy ? 'Saving...' : (soAllocationIsEdit ? 'Save Changes' : 'Assign SO') }}
    </button>
   </div>
  </div>
 </div>

 <div v-if="drawerOpen" class="dispatch-drawer-overlay" @click.self="closeAssembly">
  <aside class="dispatch-detail-drawer" role="dialog" aria-modal="true" aria-label="Assembly Details">
   <header class="dispatch-drawer-header">
    <div>
     <div class="dispatch-drawer-kicker">DISPATCH PLANNING</div>
     <h2>Assembly Details</h2>
    </div>
    <Button v-if="assignedSoAccess.view && drawerData?.assembly?.work_order_no"
      label="Assignment History" icon="pi pi-history" text size="small"
      @click="openWoAssignmentHistory(drawerData.assembly.work_order_no)" />
    <button type="button" class="dispatch-drawer-close" @click="closeAssembly" aria-label="Close details">
     <i class="pi pi-times"></i>
    </button>
   </header>

   <div class="dispatch-drawer-content">
    <p v-if="drawerLoading">Loading assembly details...</p>
    <p v-else-if="drawerError" class="dispatch-drawer-error">{{drawerError}}</p>

    <template v-else-if="drawerData">
      
      

      <Teleport to="body">
        <div
          v-if="dispatchConfirmOpen"
          style="position:fixed;inset:0;z-index:100000;display:flex;align-items:center;justify-content:center;padding:20px;background:rgba(15,23,42,.55)"
          @click.self="!actualDispatchSaving && (dispatchConfirmOpen = false)"
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Confirm Material Dispatch"
            style="width:100%;max-width:440px;background:#fff;border-radius:14px;box-shadow:0 18px 65px rgba(0,0,0,.22);overflow:hidden"
          >
            <div style="padding:22px 24px 15px;display:flex;align-items:center;gap:12px">
              <span style="background:#eaf4ff;color:#1769aa;width:44px;height:44px;border-radius:12px;display:flex;align-items:center;justify-content:center">
                <i class="fa fa-truck" style="font-size:20px" aria-hidden="true"></i>
              </span>
              <div>
                <div style="font-size:17px;font-weight:750;color:#1d314e">
                  Confirm Material Dispatch
                </div>
                <div style="font-size:12px;color:#738198;margin-top:4px">
                  Final confirmation for the full FG assembly
                </div>
              </div>
            </div>

            <div style="padding:0 24px 18px;color:#40516a;font-size:13px;line-height:1.8">
              <div style="font-weight:700;color:#24364e;overflow-wrap:anywhere">
                {{ selectedAssemblyRow?.assembly_name || '-' }}
              </div>
              <div>SO: {{ selectedAssemblyRow?.so_no || '-' }}</div>
              <div>WO: {{ selectedAssemblyRow?.work_order_no || '-' }}</div>
              <div>Actual Date: <strong>{{ formatDispatchDate(actualDispatchDate) }}</strong></div>
              <div style="background:#fff6e8;color:#935e16;border-radius:8px;padding:11px;margin-top:12px;font-size:12px">
                <i class="fa fa-exclamation-circle" aria-hidden="true"></i>
                Confirm only when material has actually been dispatched.
              </div>
            </div>

            <div style="display:flex;justify-content:flex-end;gap:10px;padding:15px 24px;background:#f7f9fc;border-top:1px solid #edf1f5">
              <button
                type="button"
                :disabled="actualDispatchSaving"
                @click="dispatchConfirmOpen = false"
                style="padding:10px 16px;border:1px solid #ced8e5;background:#fff;border-radius:8px;color:#34465f;font-weight:600;cursor:pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                :disabled="actualDispatchSaving"
                @click="confirmActualDispatch"
                style="padding:10px 18px;border:0;background:#1769aa;border-radius:8px;color:#fff;font-weight:700;cursor:pointer"
              >
                <i class="fa fa-check" aria-hidden="true"></i>
                {{ actualDispatchSaving ? 'Saving...' : 'Confirm Dispatch' }}
              </button>
            </div>
          </div>
        </div>
      </Teleport>



     <section class="dispatch-drawer-section">
      <h3>Order &amp; Assembly</h3>
      <div class="dispatch-drawer-facts">
       <div><label>SO No.</label><strong>{{displayValue(drawerData.assembly.so_no)}}</strong></div>
       <!-- NMTG_RECORD_IMPORTED_DATES_UI_V1 -->
       <div>
         <label>SO Date</label>
         <strong>{{formatDispatchDate(selectedAssemblyRow?.so_date)}}</strong>
       </div>
       <div>
         <label>SO Qty</label>
         <strong>
           {{ selectedAssemblyRow?.so_report_qty == null
             ? '-'
             : Number(selectedAssemblyRow.so_report_qty).toLocaleString('en-IN') + ' Nos.' }}
         </strong>
       </div>
       <div>
         <label>Delivery Date</label>
         <strong>{{formatDispatchDate(selectedAssemblyRow?.source_delivery_date)}}</strong>
       </div>

       <div><label>WO No.</label><strong>{{displayValue(drawerData.assembly.work_order_no)}}</strong></div>
       <div><label>Customer</label><strong>{{displayValue(drawerData.assembly.customer_name)}}</strong></div>
       <div><label>Assembly Code</label><strong>{{displayValue(drawerData.assembly.parent_code)}}</strong></div>
       <div class="wide"><label>Assembly Name</label><strong>{{displayValue(drawerData.assembly.assembly_name)}}</strong></div>
       <div>
  <label>Planned FG Qty</label>
  <strong v-if="selectedAssemblyRow?.calculated_fg_qty != null">
    {{selectedAssemblyRow.calculated_fg_qty}} Nos.
  </strong>
  <strong v-else>Verification Required</strong>
</div>
       <!-- NMTG_LAST_UPDATED_IN_DRAWER_V1 -->
       <div class="wide">
         <label>Last Updated</label>
         <strong>{{ selectedAssemblyRow ? (latestDepartmentUpdate(selectedAssemblyRow) || '-') : '-' }}</strong>
       </div>
      </div>
     </section>


      <!-- NMTG_DISPATCH_DRAWER_SFG_RESTORE_V1 -->
<section class="dispatch-drawer-section">
      <!-- NMTG_DISPATCH_FG_UI_V5 -->
<div v-if="selectedAssemblyRow" style="margin-bottom:20px">
  <h3>FG Quantity</h3>

  

  <div style="padding:12px;border:1px solid #dbe5f1;border-radius:8px;margin:10px 0">
    <strong
      v-if="selectedAssemblyRow.calculated_fg_qty != null"
      style="font-size:22px;color:#174b81"
    >
      {{selectedAssemblyRow.calculated_fg_qty}} Nos.
    </strong>
    <strong v-else>Verification Required</strong>

    
  </div>

  <div
    v-if="(selectedAssemblyRow.fg_qty_warnings || []).length"
    style="padding:10px;border:1px solid #e6d7ae;border-radius:7px;margin:10px 0;color:#8a580a;font-size:12px;overflow-wrap:anywhere"
  >
    <div
      v-for="(warning,index) in selectedAssemblyRow.fg_qty_warnings"
      :key="index"
      style="padding:3px 0"
    >
      <i class="pi pi-exclamation-triangle"></i>
      {{warning}}
    </div>
  </div>

      <div style="overflow-x:auto;margin:12px 0">
      <table class="dispatch-fg-clean-table">
        <thead>
          <tr>
            <th>JC No.</th>
            <th>SFG Name</th>
            <th>SFG Code</th>
            <th>Planned Qty</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="c in (selectedAssemblyRow.fg_qty_components || [])"
            :key="c.sfg_code"
          >
            <td>{{sfgJobCards(c)}}</td>
            <td style="text-align:left">{{sfgName(c)}}</td>
            <td>{{c.sfg_code}}</td>
            <td>
              {{displayValue(c.planned_sfg_qty)}}
              <span v-if="c.planned_sfg_qty != null">Nos.</span>
            </td>
            <td>{{c.status}}</td>
          </tr>
        </tbody>
      </table>
    </div>
</div>

<h3>Linked SFG Job Cards ({{drawerData.components.length}})</h3>
      
      <div v-if="!drawerData.components.length" class="dispatch-drawer-empty">No linked active component records found.</div>
      <div v-for="c in drawerData.components" :key="c.component_item_id" class="dispatch-component-card">
       <div class="dispatch-component-head">
        <strong>JC {{c.job_card_no}}</strong>
        <span :class="c.is_completed?'dispatch-status-done':'dispatch-status-wip'">{{c.is_completed?'Completed':'In Production'}}</span>
       </div>
       <div>{{displayValue(c.item_name)}}</div>
       <div class="dispatch-component-meta">
        <span>Code: {{displayValue(c.child_code)}}</span>
        <span>Stage: {{displayValue(c.wip_status)}}</span>
        <span>Component Qty: {{displayValue(c.component_qty)}}</span>
        <span>Actual Qty: {{displayValue(c.actual_qty)}}</span>
        <span>Delivery: {{formatDispatchDate(c.delivery_date)}}</span>
       </div>
       <!-- NMTG_DISPATCH_JC_TIMELINE_UI_V1 -->
       <div class="dispatch-jc-timeline">
        <div class="dispatch-jc-timeline-title">
         <i class="pi pi-sitemap"></i>
         Manufacturing Process Timeline
        </div>

        <div
         v-if="!(c.process_timeline || []).length"
         class="dispatch-jc-timeline-empty"
        >
         Process timeline not available for this Job Card.
        </div>

        <div
         v-for="(p,idx) in (c.process_timeline || [])"
         :key="idx"
         class="dispatch-jc-stage"
         :class="'dispatch-jc-stage-' + p.status"
        >
         <div class="dispatch-jc-stage-line">
          <i
           :class="p.status === 'completed'
             ? 'pi pi-check-circle'
             : p.status === 'current'
               ? 'pi pi-circle-fill'
               : 'pi pi-circle'"
          ></i>
         </div>

         <div class="dispatch-jc-stage-content">
          <div class="dispatch-jc-stage-heading">
           <strong>{{idx+1}}. {{p.process_name}}</strong>
            <span
              v-if="p.out_time"
              class="nmtg-drawer-green-out-date"
            >
              {{ formatDispatchDate(String(p.out_time).slice(0, 10)) }}
            </span>
          </div>

          
         </div>
        </div>
       </div>
      </div>
     </section>


<!-- NMTG_RECORD_FG_MOVEMENT_HISTORY_V1 -->
<section class="dispatch-drawer-section">
  <h3>
    <i class="pi pi-history" style="margin-right:8px"></i>
    FG Movement History
  </h3>

  <p style="font-size:12px;color:#64748b;margin:7px 0 15px">
    SO: {{ selectedAssemblyRow?.so_no || '-' }}
    <span style="margin:0 9px">|</span>
    WO: {{ selectedAssemblyRow?.work_order_no || '-' }}
  </p>

  <div
    v-if="recordMovementHistoryLoading"
    style="padding:14px;color:#64748b"
  >
    <i class="pi pi-spin pi-spinner"></i>
    Loading movement history...
  </div>

  <div
    v-else-if="recordMovementHistoryError"
    role="alert"
    style="padding:12px;color:#b4232a"
  >
    {{ recordMovementHistoryError }}
  </div>

  <div
    v-else-if="!recordMovementHistory.length"
    style="padding:14px;color:#64748b"
  >
    No recorded movements available for this FG.
  </div>

  <div
    v-else
    style="display:grid;gap:10px"
  >
    <div
      v-for="entry in recordMovementHistory"
      :key="entry.key"
      style="border:1px solid #e2e8f0;border-radius:9px;padding:13px;display:grid;gap:9px"
    >
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <span
          style="padding:4px 8px;border-radius:5px;background:#eef4ff;color:#1d4ed8;font-size:11px;font-weight:800"
        >
          {{ entry.kind }}
        </span>

        <strong style="font-size:13px;color:#0f172a">
          {{ entry.title }}
        </strong>
      </div>

      <div
        style="display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:#475569"
      >
        <span><strong>{{ entry.reference }}</strong></span>

        <span v-if="entry.item_code">
          SFG: {{ entry.item_code }}
        </span>

        <span v-if="entry.qty !== null && entry.qty !== undefined">
          Qty: <strong>{{ entry.qty }} Nos.</strong>
        </span>

        <span v-if="entry.detail">
          {{ entry.detail }}
        </span>
      </div>

      <div
        style="display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:#64748b"
      >
        <span>
          <i class="pi pi-user"></i>
          {{ entry.person || 'Not recorded' }}
        </span>

        <span>
          <i class="pi pi-clock"></i>
          {{ entry.at || 'Not recorded' }}
        </span>
      </div>
    </div>
  </div>
</section>

<!-- NMTG_DISPATCH_DRAWER_REMARKS_V1 -->
<section class="dispatch-drawer-section">
  <h3>Material Dispatch Status</h3>

  <div
    v-if="selectedAssemblyRow?.is_dispatched ||
      drawerData.actual_dispatch?.is_dispatched"
    class="nmtg-drawer-status-box nmtg-drawer-status-done"
  >
    <div class="nmtg-drawer-status-heading">
      <i class="pi pi-check-circle"></i>
      Material Dispatched
    </div>

    <div class="nmtg-drawer-status-meta">
      <div>
        <span>Actual Dispatch Date</span>
        <strong>
          {{ formatDispatchDate(
            selectedAssemblyRow?.actual_dispatch_date ||
            drawerData.actual_dispatch?.actual_dispatch_date
          ) }}
        </strong>
      </div>
      <div>
        <span>Confirmed By</span>
        <strong>
          {{ selectedAssemblyRow?.dispatched_by ||
             drawerData.actual_dispatch?.dispatched_by || '-' }}
        </strong>
      </div>
    </div>
  </div>

  <div
    v-else
    class="nmtg-drawer-status-box nmtg-drawer-status-pending"
  >
    <div class="nmtg-drawer-status-heading">
      <i class="pi pi-clock"></i>
      Not Dispatched
    </div>
    <p>
      Actual material dispatch has not been confirmed.
    </p>
  </div>
</section>

<section class="dispatch-drawer-section">
  <h3>Department Remarks</h3>

  <div
    v-if="!drawerDepartmentRemarks.length"
    class="nmtg-drawer-no-remarks"
  >
    No department remarks recorded.
  </div>

  <div v-else class="nmtg-drawer-remarks-list">
    <div
      v-for="item in drawerDepartmentRemarks"
      :key="item.key"
      class="nmtg-drawer-remark-item"
    >
      <strong class="nmtg-drawer-remark-dept">
        {{ item.label }}
      </strong>

      <p>{{ item.remark }}</p>

      <div
        v-if="item.updatedBy || item.updatedAt"
        class="nmtg-drawer-remark-meta"
      >
        <span v-if="item.updatedBy">
          By: {{ item.updatedBy }}
        </span>
        <span v-if="item.updatedAt">
          {{ formatDispatchDate(item.updatedAt) }}
        </span>
      </div>
    </div>
  </div>
</section>
    </template>
   </div>
  </aside>
 </div>

</div>

  <Teleport to="body">
    <div
      v-if="editingDeliveryDate !== null"
      class="nmtg-pd-modal-overlay"
      @click.self="cancelDeliveryDateEdit"
    >
      <div class="nmtg-pd-modal" :style="{fontFamily:productionModalFont, '--nmtg-pd-ui-font':productionModalFont}" role="dialog"
        aria-modal="true"
        aria-label="Edit Delivery Date"
      >
        <div class="nmtg-pd-modal-header">
          <div>
            <h3>Edit Delivery Date</h3>
            <p>Update the committed customer delivery date.</p>
          </div>
          <button
            type="button"
            class="nmtg-pd-modal-close"
            :disabled="deliveryDateSaving"
            @click="cancelDeliveryDateEdit"
            aria-label="Close"
          >
            <i class="pi pi-times"></i>
          </button>
        </div>

        <div class="nmtg-pd-modal-body">
          <label class="nmtg-pd-field-label" for="nmtg-dd-date">
            Delivery Date
          </label>

          <DatePicker
            inputId="nmtg-dd-date"
            v-model="deliveryCalendarValue"
            dateFormat="dd/mm/yy"
            :manualInput="false"
            :disabled="deliveryDateSaving"
            appendTo="body"
            showIcon
            iconDisplay="input"
            class="nmtg-pd-prime-calendar"
            :style="{fontFamily:productionModalFont, '--nmtg-pd-ui-font':productionModalFont}"
            panelClass="nmtg-pd-calendar-panel"
          />


          <label class="nmtg-pd-field-label" for="nmtg-dd-remark">
            Reason for Date Change
            <span class="nmtg-pd-required">*</span>
          </label>

          <p class="nmtg-pd-remark-help">
            Remark is mandatory for every Delivery Date change.
            The date is applied to every job card item in this FG.
          </p>
          <textarea id="nmtg-dd-remark"
            v-model="deliveryDateRemarkDraft"
            :disabled="deliveryDateSaving"
            class="nmtg-pd-modal-remark"
            rows="3"
            maxlength="1000"
            placeholder="Enter reason for changing the delivery date..."
          ></textarea>
        </div>

        <div class="nmtg-pd-modal-footer">
          <button
            type="button"
            class="nmtg-pd-cancel-button"
            :disabled="deliveryDateSaving"
            @click="cancelDeliveryDateEdit"
          >
            Cancel
          </button>
          <button
            type="button"
            class="nmtg-pd-save-button"
            :disabled="deliveryDateSaving ||
              !editingDeliveryRow ||
              !deliveryDateRemarkDraft.trim()"
            @click="saveDeliveryDate(
              editingDeliveryRow
            )"
          >
            <i class="fa fa-floppy-o" aria-hidden="true"></i>
            {{ deliveryDateSaving ? 'Saving...' : 'Save Date' }}
          </button>
        </div>
      </div>
    </div>
  </Teleport>

  <Teleport to="body">
    <div
      v-if="editingProductionDate !== null"
      class="nmtg-pd-modal-overlay"
      @click.self="cancelProductionDateEdit"
    >
      <div class="nmtg-pd-modal" :style="{fontFamily:productionModalFont, '--nmtg-pd-ui-font':productionModalFont}" role="dialog"
        aria-modal="true"
        aria-label="Edit Production Date"
      >
        <div class="nmtg-pd-modal-header">
          <div>
            <h3>Edit Production Date</h3>
            <p>Update the planned production completion date.</p>
          </div>
          <button
            type="button"
            class="nmtg-pd-modal-close"
            :disabled="productionDateSaving"
            @click="cancelProductionDateEdit"
            aria-label="Close"
          >
            <i class="pi pi-times"></i>
          </button>
        </div>

        <div class="nmtg-pd-modal-body">
          <label class="nmtg-pd-field-label" for="nmtg-pd-date">
            Production Date
          </label>
          
          <!-- NMTG_SINGLE_DATE_PICKER_V41 -->
          
          <DatePicker
            inputId="nmtg-pd-date"
            v-model="productionCalendarValue"
            dateFormat="dd/mm/yy"
            :manualInput="false"
            :disabled="productionDateSaving"
            appendTo="body"
            showIcon
            iconDisplay="input"
            class="nmtg-pd-prime-calendar"
            :style="{fontFamily:productionModalFont, '--nmtg-pd-ui-font':productionModalFont}"
            panelClass="nmtg-pd-calendar-panel"
          />



          <label class="nmtg-pd-field-label"
            for="nmtg-pd-remark"
          >
            Reason for Date Change
            <span
              v-if="productionDateDraft !== String(
                editingProductionRow
                  ?.production_date ||
                editingProductionRow
                  ?.delivery_date || ''
              ).slice(0,10)"
              class="nmtg-pd-required"
            >*</span>
          </label>

          <!-- NMTG_PD_REMARK_FIX_V8 -->
          <p class="nmtg-pd-remark-help">
            Remark is mandatory when the Production Date changes.
          </p>
          <textarea id="nmtg-pd-remark"
            v-model="productionDateRemarkDraft"
            :disabled="productionDateSaving"
            class="nmtg-pd-modal-remark"
            rows="3"
            maxlength="1000"
            placeholder="Enter reason for changing the date..."
          ></textarea>
        </div>

        <div class="nmtg-pd-modal-footer">
          <button
            type="button"
            class="nmtg-pd-cancel-button"
            :disabled="productionDateSaving"
            @click="cancelProductionDateEdit"
          >
            Cancel
          </button>
          <button
            type="button"
            class="nmtg-pd-save-button"
            :disabled="productionDateSaving ||
              !editingProductionRow ||
              (
                productionDateDraft !== String(
                  editingProductionRow
                    ?.production_date ||
                  editingProductionRow
                    ?.delivery_date || ''
                ).slice(0,10)
                && !productionDateRemarkDraft.trim()
              )"
            @click="saveProductionDate(
              editingProductionRow
            )"
          >
            <i class="fa fa-floppy-o" aria-hidden="true"></i>
            {{ productionDateSaving ? 'Saving...' : 'Save Date' }}
          </button>
        </div>
      </div>
    </div>
  </Teleport>


  
  <Teleport to="body">
    <div
      v-if="productionRemarkViewer"
      class="nmtg-pd-v131-backdrop"
      @click="closeProductionRemark"
    ></div>

    <div
      v-if="productionRemarkViewer"
      class="nmtg-pd-v131-popup"
      :style="{
        top: productionRemarkViewer.top + 'px',
        left: productionRemarkViewer.left + 'px'
      }"
      role="dialog"
      aria-label="Production Date Remark"
      @click.stop
      @keydown.esc="closeProductionRemark"
    >
      <div class="nmtg-pd-v131-header">
        <strong>Production Date Remark</strong>
        <button
          type="button"
          aria-label="Close Remark"
          @click="closeProductionRemark"
        >
          <i class="pi pi-times" aria-hidden="true"></i>
        </button>
      </div>

      <div class="nmtg-pd-v131-meta">
        Production Date:
        {{ formatDispatchDate(productionRemarkViewer.date) }}
      </div>

      <div class="nmtg-pd-v131-text">
        {{ productionRemarkViewer.note || 'No remark saved.' }}
      </div>
    </div>
  </Teleport>


</template>


<style scoped>

/* Production Date remark V8 */
.nmtg-pd-remark-help {
  margin: -2px 0 9px;
  color: #64748b;
  font-size: 11px;
  line-height: 1.45;
}




/* Match the existing NMTG JMS font throughout the editor. */
.nmtg-pd-modal,
.nmtg-pd-modal input,
.nmtg-pd-modal textarea,
.nmtg-pd-modal button,
.nmtg-pd-modal label,
.nmtg-pd-prime-calendar,
.nmtg-pd-prime-calendar *,
.nmtg-pd-calendar-panel,
.nmtg-pd-calendar-panel * {
    font-family: inherit !important;
}

/* Explicit inheritance from the application's main font. */
.nmtg-pd-modal,
.nmtg-pd-calendar-panel {
    font-family: var(
        --font-family,
        var(--p-font-family, Arial, sans-serif)
    ) !important;
}


/* NMTG_PD_OVERLAY_FIX_V6 */

/* Allow the DatePicker overlay to extend outside modal body. */
.nmtg-pd-modal {
  overflow: visible !important;
  position: relative;
  isolation: isolate;
}

.nmtg-pd-modal-body {
  position: relative;
  z-index: 5;
  overflow: visible !important;
}

.nmtg-pd-modal-footer {
  position: relative;
  z-index: 1;
}

/* Full-width PrimeVue DatePicker. */
.nmtg-pd-prime-calendar,
.nmtg-pd-modal-body .p-datepicker {
  display: flex !important;
  position: relative;
  width: 100% !important;
  min-width: 0;
  margin-bottom: 18px;
}

.nmtg-pd-prime-calendar .p-datepicker-input,
.nmtg-pd-prime-calendar .p-inputtext,
.nmtg-pd-modal-body .p-datepicker input {
  display: block !important;
  width: 100% !important;
  min-width: 0 !important;
  flex: 1 1 auto !important;
  height: 46px !important;
  box-sizing: border-box !important;
  padding: 11px 42px 11px 13px !important;
  border: 1px solid #cbd5e1 !important;
  border-radius: 8px !important;
  background: #fff !important;
  color: #193452 !important;
  font-family: inherit !important;
  font-size: 14px !important;
  font-weight: 600 !important;
  opacity: 1 !important;
}

.nmtg-pd-prime-calendar .p-datepicker-dropdown,
.nmtg-pd-prime-calendar .p-datepicker-input-icon-container {
  position: absolute !important;
  right: 10px !important;
  top: 50% !important;
  transform: translateY(-50%) !important;
  z-index: 2;
}

.nmtg-pd-prime-calendar .p-datepicker-panel,
.nmtg-pd-calendar-panel {
  z-index: 100 !important;
  background: #fff !important;
  box-shadow: 0 12px 32px rgba(15,23,42,.18);
}

/* Calendar stays above popup footer. */
.nmtg-pd-modal-body .p-datepicker-panel {
  position: absolute;
  z-index: 100 !important;
}

@media (max-width: 500px) {
  .nmtg-pd-modal {
    max-width: calc(100vw - 24px);
  }
}


/* Production Date calendar overlay V5 */
.nmtg-pd-prime-calendar {
  display: block;
  width: 100%;
  margin-bottom: 18px;
}

.nmtg-pd-prime-calendar .p-inputtext,
.nmtg-pd-prime-calendar input {
  width: 100%;
  box-sizing: border-box;
  min-height: 44px;
  border-radius: 8px;
  border: 1px solid #cbd5e1;
  color: #193452;
  font-size: 13px;
  font-weight: 600;
}

.nmtg-pd-calendar-panel {
  z-index: 30050 !important;
}


/* NMTG_PRODUCTION_POPUP_STYLE_V3 */
.nmtg-pd-date-parts {
  display: grid;
  grid-template-columns: 0.8fr 1.35fr 1fr;
  gap: 10px;
  margin-bottom: 19px;
}

.nmtg-pd-date-parts > div {
  min-width: 0;
}

.nmtg-pd-date-parts label {
  display: block;
  margin-bottom: 7px;
  color: #475569;
  font-size: 11px;
  font-weight: 700;
}

.nmtg-pd-date-parts select {
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
  padding: 10px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  color: #193452;
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
}

.nmtg-pd-date-parts select:focus {
  border-color: #1769aa;
  outline: 2px solid rgba(23,105,170,.12);
}


/* Production Date modal V2 */
.nmtg-pd-compact-cell {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  min-height: 24px;
  font-weight: 600;
  white-space: nowrap;
}
.nmtg-pd-calendar-button {
  border: 0;
  background: transparent;
  color: #64748b;
  padding: 6px;
  cursor: pointer;
  border-radius: 6px;
}
.nmtg-pd-calendar-button:hover {
  background: #eaf2fc;
  color: #1769aa;
}
.nmtg-pd-modal-overlay {
  position: fixed;
  inset: 0;
  z-index: 20000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(15,23,42,.42);
}
.nmtg-pd-modal {
  width: 100%;
  max-width: 430px;
  background: #fff;
  border-radius: 12px;
  box-shadow: 0 20px 60px rgba(15,23,42,.22);
  overflow: hidden;
  font-family: inherit;
}
.nmtg-pd-modal-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding: 20px 22px 16px;
  border-bottom: 1px solid #e2e8f0;
}
.nmtg-pd-modal-header h3 {
  margin: 0;
  color: #193452;
  font-size: 17px;
  font-weight: 700;
}
.nmtg-pd-modal-header p {
  margin: 5px 0 0;
  color: #64748b;
  font-size: 12px;
}
.nmtg-pd-modal-close {
  border: 0;
  background: #f1f5f9;
  border-radius: 7px;
  padding: 8px;
  cursor: pointer;
}
.nmtg-pd-modal-body {
  display: flex;
  flex-direction: column;
  padding: 20px 22px;
}
.nmtg-pd-field-label {
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 700;
  color: #334155;
}
.nmtg-pd-required {
  color: #dc2626;
}
.nmtg-pd-modal-input,
.nmtg-pd-modal-remark {
  box-sizing: border-box;
  width: 100%;
  padding: 11px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  color: #193452;
  font: inherit;
  font-size: 13px;
  outline: none;
}
.nmtg-pd-modal-input {
  margin-bottom: 18px;
}
.nmtg-pd-modal-remark {
  resize: vertical;
  min-height: 82px;
}
.nmtg-pd-modal-input:focus,
.nmtg-pd-modal-remark:focus {
  border-color: #2563a6;
  box-shadow: 0 0 0 3px rgba(37,99,166,.12);
}
.nmtg-pd-modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 15px 22px;
  border-top: 1px solid #e2e8f0;
  background: #f8fafc;
}
.nmtg-pd-cancel-button,
.nmtg-pd-save-button {
  padding: 10px 15px;
  border-radius: 7px;
  font: inherit;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.nmtg-pd-cancel-button {
  background: #fff;
  border: 1px solid #cbd5e1;
  color: #334155;
}
.nmtg-pd-save-button {
  background: #1769aa;
  border: 1px solid #1769aa;
  color: #fff;
}
.nmtg-pd-save-button:disabled {
  opacity: .48;
  cursor: not-allowed;
}


/* Production Date change remark */
.nmtg-production-date-cell:has(.nmtg-production-remark-input) {
  flex-wrap: wrap;
}

.nmtg-production-remark-input {
  display: block;
  flex: 1 0 100%;
  box-sizing: border-box;
  width: 100%;
  min-width: 190px;
  margin-top: 7px;
  padding: 9px 10px;
  border: 1px solid #cbd5e1;
  border-radius: 7px;
  background: #fff;
  color: #213547;
  font-family: inherit;
  font-size: 12px;
  line-height: 1.45;
  resize: vertical;
}

.nmtg-production-remark-input:focus {
  border-color: #2563a6;
  outline: 2px solid rgba(37,99,166,.14);
}


/* NMTG_DRAWER_OUT_DATE_V71 */
.dispatch-jc-stage-heading .nmtg-drawer-green-out-date {
    color: #16804a !important;
    font-size: 12px;
    font-weight: 700;
    margin-left: auto;
    white-space: nowrap;
    background: transparent !important;
    border: none !important;
    padding: 0 !important;
}


/* NMTG_CARRY_LAYOUT_FIX_V6 */

/* Balanced summary strip */
.nmtg-carry-summary {
  display: grid !important;
  grid-template-columns: minmax(240px, 1fr) auto auto;
  align-items: center !important;
  justify-content: initial !important;
  column-gap: 28px;
  row-gap: 14px;
  padding: 15px 20px !important;
}

.nmtg-carry-summary-main {
  min-width: 0;
  justify-self: start;
}

.nmtg-carry-summary-main > div {
  min-width: 0;
}

.nmtg-carry-summary-main strong {
  font-size: 13px;
  line-height: 1.4;
}

.nmtg-carry-summary-main span {
  line-height: 1.5;
}

.nmtg-carry-summary-stats {
  display: grid !important;
  grid-template-columns: repeat(3, max-content);
  gap: 25px !important;
  align-items: center;
  justify-self: end;
}

.nmtg-carry-summary-stats > div {
  align-items: flex-start;
  text-align: left;
  min-width: 75px;
}

.nmtg-carry-summary-stats strong {
  font-size: 15px;
  font-weight: 700;
  line-height: 1.4;
  white-space: nowrap;
}

.nmtg-carry-summary-stats span {
  font-size: 11px;
  white-space: nowrap;
}

.nmtg-carry-view-button {
  justify-self: end;
  margin: 0 !important;
}

/* DD grouping: keep heading inside the visible scroll area */
.dispatch-v2-table .nmtg-carry-group-row > td.nmtg-carry-dd-cell {
  text-align: left !important;
  direction: ltr !important;
  padding: 0 !important;
  height: 43px;
  background: #fff0dc !important;
  border-bottom: 1px solid #efd0a7 !important;
  vertical-align: middle !important;
}

.nmtg-carry-dd-inner {
  position: sticky;
  left: 0;
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 8px;
  width: max-content;
  max-width: calc(100vw - 125px);
  min-height: 43px;
  padding: 10px 16px;
  margin: 0;
  color: #95530f;
  font-family: inherit;
  font-size: 12px;
  font-weight: 700;
  text-align: left;
  white-space: normal;
  overflow-wrap: anywhere;
}

.nmtg-carry-dd-inner i {
  flex: 0 0 auto;
  margin-right: 3px;
}

/* Responsive summary */
@media (max-width: 1250px) {
  .nmtg-carry-summary {
    grid-template-columns: minmax(200px, 1fr) auto;
  }

  .nmtg-carry-summary-stats {
    justify-self: end;
  }

  .nmtg-carry-view-button {
    grid-column: 1 / -1;
    justify-self: end;
  }
}

@media (max-width: 700px) {
  .nmtg-carry-summary {
    grid-template-columns: 1fr;
    gap: 15px;
  }

  .nmtg-carry-summary-stats {
    justify-self: start;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    width: 100%;
    gap: 10px !important;
  }

  .nmtg-carry-summary-stats > div {
    min-width: 0;
  }

  .nmtg-carry-summary-stats span {
    white-space: normal;
  }

  .nmtg-carry-view-button {
    grid-column: 1;
    justify-self: stretch;
  }
}


/* NMTG_EXPANDABLE_CARRY_V4 */
.nmtg-carry-view-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 9px;
  padding: 9px 14px;
  border: 1px solid #dca55d;
  border-radius: 7px;
  background: #fff;
  color: #95530f;
  font-family: inherit;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
  cursor: pointer;
}

.nmtg-carry-view-button:hover {
  background: #fff0d9;
}

.nmtg-carry-group-row td {
  padding: 12px 15px !important;
  font-family: inherit;
  font-size: 12px;
  font-weight: 700;
  text-align: left;
  letter-spacing: .1px;
}

.nmtg-carry-group-row i {
  margin-right: 9px;
}

.nmtg-carry-group-overdue td {
  background: #fff0dc !important;
  color: #95530f !important;
  border-bottom: 1px solid #efd0a7 !important;
}

.nmtg-carry-group-current td {
  background: #eaf3ff !important;
  color: #174d82 !important;
  border-bottom: 1px solid #cbdff5 !important;
}

.nmtg-carry-overdue-record td:first-child {
  border-left: 3px solid #e5a03f;
}

@media(max-width:850px) {
  .nmtg-carry-view-button {
    width: 100%;
  }
}


/* NMTG_DISPATCH_TAB_ICONS_V1_1 */
.period-select button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 3px;
  white-space: nowrap;
}


/* NMTG_APPROVAL_REMARK_COLORS_V1 */

/* Main table and approval modal status selectors */

.nmtg-approval-prime-select.pending {
  background: #f1f5f9;
  border-color: #cbd5e1;
}

.nmtg-approval-prime-select.approved {
  background: #ecfdf3;
  border-color: #86d7a4;
}

.nmtg-approval-prime-select.hold {
  background: #fff7e6;
  border-color: #efc36b;
}

.nmtg-approval-prime-select.rejected {
  background: #fef2f2;
  border-color: #f5a5a5;
}

.nmtg-approval-prime-select.pending .p-select-label,
.nmtg-approval-prime-select.pending :deep(.p-select-label) {
  color: #475569 !important;
  font-weight: 700;
}

.nmtg-approval-prime-select.approved .p-select-label,
.nmtg-approval-prime-select.approved :deep(.p-select-label) {
  color: #15803d !important;
  font-weight: 700;
}

.nmtg-approval-prime-select.hold .p-select-label,
.nmtg-approval-prime-select.hold :deep(.p-select-label) {
  color: #a16207 !important;
  font-weight: 700;
}

.nmtg-approval-prime-select.rejected .p-select-label,
.nmtg-approval-prime-select.rejected :deep(.p-select-label) {
  color: #b91c1c !important;
  font-weight: 700;
}

/* Match selected-value icon to its status */

.nmtg-approval-prime-select.pending .nmtg-approval-status-with-icon {
  color: #475569;
}

.nmtg-approval-prime-select.approved .nmtg-approval-status-with-icon {
  color: #15803d;
}

.nmtg-approval-prime-select.hold .nmtg-approval-status-with-icon {
  color: #a16207;
}

.nmtg-approval-prime-select.rejected .nmtg-approval-status-with-icon {
  color: #b91c1c;
}


/* NMTG_HEADER_FILTER_ALIGNMENT_V4_2 */
.nmtg-filter-v41-popup {
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  overflow: hidden;
}

.nmtg-filter-v41-popup .nmtg-filter-v3-heading,
.nmtg-filter-v41-popup .nmtg-filter-v3-search,
.nmtg-filter-v41-popup .nmtg-filter-v41-tools,
.nmtg-filter-v41-popup .nmtg-filter-v41-footer {
  flex-shrink: 0;
}

.nmtg-filter-v41-popup .nmtg-filter-v3-options {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  max-height: none;
}

.nmtg-filter-v41-popup .nmtg-filter-v3-search input {
  min-width: 0;
}


/* NMTG_DISPATCH_SEARCHABLE_HEADER_FILTER_V3 */
.nmtg-filter-v3-backdrop {
  position: fixed;
  inset: 0;
  z-index: 10990;
  background: transparent;
}

.nmtg-filter-v3-popup {
  position: fixed;
  z-index: 10991;
  width: 280px;
  max-width: calc(100vw - 16px);
  background: #fff;
  border: 1px solid #dce5f0;
  border-radius: 10px;
  box-shadow: 0 14px 36px rgba(15,35,65,.20);
  overflow: hidden;
  color: #334155;
}

.nmtg-filter-v3-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 14px;
  border-bottom: 1px solid #e8edf5;
  font-size: 12px;
}

.nmtg-filter-v3-heading button {
  border: 0;
  background: transparent;
  color: #64748b;
  cursor: pointer;
}

.nmtg-filter-v3-search {
  margin: 11px 12px;
  border: 1px solid #d4deeb;
  border-radius: 7px;
  display: flex;
  align-items: center;
  padding: 0 10px;
  gap: 8px;
  color: #94a3b8;
}

.nmtg-filter-v3-search input {
  width: 100%;
  height: 37px;
  border: none;
  outline: none;
  background: transparent;
  color: #334155;
  font-size: 12px;
}

.nmtg-filter-v3-options {
  max-height: 225px;
  overflow-y: auto;
  padding: 4px 6px;
}

.nmtg-filter-v3-option {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  border: none;
  background: #fff;
  border-radius: 6px;
  padding: 9px 10px;
  color: #334155;
  font-size: 12px;
  text-align: left;
  cursor: pointer;
}

.nmtg-filter-v3-option span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nmtg-filter-v3-option:hover {
  background: #eff6ff;
}

.nmtg-filter-v3-option.selected {
  background: #e4f5ec;
  color: #047857;
  font-weight: 700;
}

.nmtg-filter-v3-empty {
  padding: 15px;
  text-align: center;
  font-size: 12px;
  color: #94a3b8;
}

.nmtg-filter-v3-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-top: 1px solid #e8edf5;
  padding: 10px 12px;
  font-size: 11px;
  color: #94a3b8;
}

.nmtg-filter-v3-footer button {
  border: none;
  background: transparent;
  color: #1769aa;
  font-weight: 700;
  cursor: pointer;
}


/* NMTG_DISPATCH_HEADER_FILTERS_V2 */
.nmtg-header-filter-th {
  position: relative;
}

.nmtg-header-filter-inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.nmtg-header-filter-inner .dvv-th-sort {
  min-width: 0;
}

.nmtg-header-filter-button {
  flex-shrink: 0;
  width: 24px;
  height: 26px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid transparent;
  border-radius: 5px;
  background: transparent;
  color: #8496aa;
  cursor: pointer;
}

.nmtg-header-filter-button:hover,
.nmtg-header-filter-button.active {
  background: #e8f2ff;
  color: #1769aa;
  border-color: #c2dcfc;
}

.nmtg-header-filter-menu {
  position: absolute;
  top: calc(100% - 1px);
  right: 0;
  min-width: 210px;
  max-width: 290px;
  padding: 12px;
  background: #fff;
  border: 1px solid #d7e2ed;
  border-radius: 8px;
  box-shadow: 0 12px 28px rgba(20,40,70,.16);
  z-index: 100;
  text-align: left;
}

.nmtg-header-filter-title {
  margin-bottom: 9px;
  font-size: 12px;
  font-weight: 700;
  color: #334155;
}

.nmtg-header-filter-select {
  width: 100%;
  height: 36px;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 5px 8px;
  background: #fff;
  font-size: 12px;
  color: #334155;
}

.nmtg-header-filter-clear {
  margin-top: 9px;
  border: none;
  background: transparent;
  color: #1769aa;
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
}


/* NMTG_DISPATCH_COLUMN_DROPDOWN_FILTER_V1 */
.nmtg-column-filter-select {
  width: 100%;
  min-width: 90px;
  height: 32px;
  padding: 4px 24px 4px 8px;
  border: 1px solid #d5dfeb;
  border-radius: 6px;
  background: #fff;
  color: #334155;
  font-size: 11px;
  cursor: pointer;
}
.nmtg-column-filter-select:focus {
  outline: none;
  border-color: #3b82f6;
  box-shadow: 0 0 0 2px rgba(59,130,246,.1);
}


/* NMTG_DISPATCH_PRODUCTION_DATE_V1 */
.nmtg-production-date-cell {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}
.nmtg-production-date-input {
  width: 135px;
  min-width: 0;
  height: 32px;
  padding: 3px 5px;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  background: #fff;
  color: #334155;
  font-size: 11px;
}
.nmtg-production-date-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 28px;
  padding: 0;
  border: 1px solid #dbe4ef;
  border-radius: 6px;
  background: #fff;
  color: #2563a6;
  cursor: pointer;
}
.nmtg-production-date-action:hover {
  background: #eff6ff;
  border-color: #93c5fd;
}
.nmtg-production-date-action:disabled {
  opacity: .5;
  cursor: not-allowed;
}


/* NMTG_APPROVAL_REMARK_VIEW_V1 */
.nmtg-approval-remark-view.has-remark {
  color: #2563a6 !important;
  background: #eff6ff !important;
  border-color: #bfdbfe !important;
}


/* Approval dropdown status icons */
.nmtg-approval-status-with-icon {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  white-space: nowrap;
}
.nmtg-approval-status-with-icon > i {
  font-size: 14px;
  flex-shrink: 0;
}


/* NMTG_APPROVAL_DROPDOWN_UX_V2 */
.nmtg-approval-select-v2 {
  min-width: 148px;
}
.nmtg-approval-prime-select {
  width: 100%;
  min-width: 145px;
  border-radius: 8px;
  border: 1px solid #cbd5e1;
  background: #fff;
  min-height: 38px;
  font-size: 12px;
  box-shadow: none;
}
.nmtg-approval-prime-select:focus-within {
  border-color: #16a085;
  box-shadow: 0 0 0 2px rgba(16, 185, 129, .10);
}
.nmtg-approval-prime-select .p-select-label {
  padding: 9px 11px;
  font-weight: 600;
}
.nmtg-approval-prime-select.p-disabled {
  opacity: .7;
  background: #f8fafc;
}
.nmtg-approval-prime-select.approved .p-select-label {
  color: #047857;
}
.nmtg-approval-prime-select.pending .p-select-label {
  color: #1d4ed8;
}
.nmtg-approval-prime-select.hold .p-select-label {
  color: #b45309;
}
.nmtg-approval-prime-select.rejected .p-select-label {
  color: #dc2626;
}

.dispatch-clickable-row {
  cursor: pointer;
}
.dispatch-clickable-row:hover > td {
  background-color: #eef6ff !important;
}

.dispatch-jc-timeline {
  margin-top: 14px;
  padding: 12px;
  border: 1px solid #e1e8f0;
  border-radius: 8px;
  background: #fbfcff;
}
.dispatch-jc-timeline-title {
  font-size: 12px;
  font-weight: 700;
  color: #174b81;
  margin-bottom: 13px;
}
.dispatch-jc-timeline-title i {
  margin-right: 6px;
}
.dispatch-jc-timeline-empty {
  color: #64748b;
  font-size: 12px;
}
.dispatch-jc-stage {
  display: flex;
  gap: 12px;
  min-height: 50px;
}
.dispatch-jc-stage-line {
  width: 16px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  flex-direction: column;
  color: #94a3b8;
}
.dispatch-jc-stage-line::after {
  content: "";
  width: 2px;
  flex: 1;
  background: #e2e8f0;
  margin: 4px 0;
}
.dispatch-jc-stage:last-child .dispatch-jc-stage-line::after {
  display: none;
}
.dispatch-jc-stage-completed .dispatch-jc-stage-line {
  color: #16804a;
}
.dispatch-jc-stage-current .dispatch-jc-stage-line {
  color: #1769c2;
}
.dispatch-jc-stage-content {
  flex: 1;
  min-width: 0;
  padding-bottom: 15px;
}
.dispatch-jc-stage-heading {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
  font-size: 12px;
}
.dispatch-jc-stage-heading strong {
  overflow-wrap: anywhere;
}
.dispatch-jc-stage-heading span {
  white-space: nowrap;
  font-size: 11px;
  font-weight: 600;
  color: #64748b;
}
.dispatch-jc-stage-completed .dispatch-jc-stage-heading span {
  color: #16804a;
}
.dispatch-jc-stage-current .dispatch-jc-stage-heading span {
  color: #1769c2;
}
.dispatch-jc-stage-current .dispatch-jc-stage-content {
  background: #eff6ff;
  border-radius: 6px;
  padding: 7px 9px;
  margin: -7px 0 10px -9px;
}
.dispatch-jc-stage-meta {
  margin-top: 5px;
  display: flex;
  flex-wrap: wrap;
  gap: 5px 12px;
  font-size: 10px;
  color: #64748b;
}

/* NMTG_DISPATCH_FG_CLEANUP_V7 */
.dispatch-fg-clean-table {
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
    font-size: 12px;
    margin: 4px 0 12px;
}
.dispatch-fg-clean-table th {
    background: #f1f5fa;
    color: #334155;
    padding: 11px 10px;
    font-size: 11px;
    font-weight: 700;
    border-bottom: 1px solid #dce5ef;
    text-align: left;
}
.dispatch-fg-clean-table td {
    padding: 11px 10px;
    border-bottom: 1px solid #e8edf3;
    color: #334155;
    vertical-align: middle;
    text-align: left;
    overflow-wrap: anywhere;
}
.dispatch-fg-clean-table tbody tr:hover {
    background: #f8fbff;
}
.dispatch-fg-clean-table td:first-child {
    white-space: nowrap;
    font-weight: 600;
    color: #174b81;
}
.dispatch-fg-clean-table td:nth-child(4) {
    font-weight: 700;
    color: #174b81;
    white-space: nowrap;
}
.dispatch-fg-clean-table td:last-child {
    color: #64748b;
    font-size: 11px;
}

</style>


<style>

/* NMTG_DISPATCH_COMBINED_CARRY_V3 */
.nmtg-carry-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 14px;
  padding: 15px 18px;
  margin: 0 0 14px;
  background: #fffaf2;
  border: 1px solid #f0d5a2;
  border-left: 4px solid #d58a20;
  border-radius: 9px;
  font-family: inherit;
  color: #193452;
}

.nmtg-carry-summary-main {
  display: flex;
  align-items: center;
  gap: 12px;
}

.nmtg-carry-summary-main > i {
  color: #b66b10;
  font-size: 20px;
}

.nmtg-carry-summary-main > div {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.nmtg-carry-summary-main strong {
  font-size: 13px;
}

.nmtg-carry-summary-main span {
  font-size: 11px;
  color: #687b90;
}

.nmtg-carry-summary-stats {
  display: flex;
  gap: 24px;
  flex-wrap: wrap;
}

.nmtg-carry-summary-stats > div {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.nmtg-carry-summary-stats strong {
  font-size: 15px;
  color: #8e4c08;
  font-weight: 700;
}

.nmtg-carry-summary-stats span {
  font-size: 10px;
  color: #6b7b8d;
}

.nmtg-carry-plan-type {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 8px;
  border-radius: 6px;
  font-size: 11px;
  font-weight: 700;
  white-space: nowrap;
}

.nmtg-carry-plan-type.is-overdue {
  background: #fff0dc;
  color: #a45b0e;
  border: 1px solid #f1d0a0;
}

.nmtg-carry-plan-type.is-current {
  background: #eaf4ff;
  color: #1769aa;
  border: 1px solid #c8e0f8;
}

.nmtg-carry-days {
  color: #b45309;
  font-weight: 700;
}

@media (max-width: 850px) {
  .nmtg-carry-summary-stats {
    gap: 16px;
  }
}


/* NMTG_HEADER_MULTISELECT_V4_1 */
.nmtg-filter-v41-popup {
  width: 310px;
  max-width: calc(100vw - 16px);
  font-family: inherit;
  color: #193452;
}

.nmtg-filter-v41-popup,
.nmtg-filter-v41-popup button,
.nmtg-filter-v41-popup input {
  font-family: inherit;
}

.nmtg-filter-v41-tools {
  display: flex;
  justify-content: space-between;
  padding: 0 13px 9px;
}

.nmtg-filter-v41-tools button {
  border: 0;
  background: transparent;
  color: #1769aa;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.nmtg-filter-v41-option {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 11px;
  border-radius: 6px;
  color: #334155;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}

.nmtg-filter-v41-option:hover {
  background: #eff6ff;
}

.nmtg-filter-v41-option.selected {
  background: #eaf3ff;
  color: #174b81;
}

.nmtg-filter-v41-option input {
  width: 15px;
  height: 15px;
  margin: 0;
  flex-shrink: 0;
  accent-color: #1769aa;
}

.nmtg-filter-v41-option span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nmtg-filter-v41-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 11px 13px;
  border-top: 1px solid #e8edf5;
  font-size: 12px;
  color: #64748b;
}

.nmtg-filter-v41-actions {
  display: flex;
  gap: 8px;
}

.nmtg-filter-v41-actions button {
  padding: 8px 13px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.nmtg-filter-v41-cancel {
  color: #475569;
  background: #fff;
  border: 1px solid #d6e0ec;
}

.nmtg-filter-v41-apply {
  color: #fff;
  background: #1769aa;
  border: 1px solid #1769aa;
}

.nmtg-filter-v41-apply:hover {
  background: #12578c;
}

/* NMTG_DISPATCH_COMPACT_APPROVAL_V1 */

.nmtg-rpt { display: inline-flex; gap: 4px; flex-wrap: wrap; justify-content: center; }
.nmtg-rpt-date { flex-basis: 100%; text-align: center; font-size: 10px; font-weight: 700; color: #64748b; margin-top: 2px; }
.nmtg-rpt-box { display: inline-flex; flex-direction: column; align-items: center;
  min-width: 34px; padding: 2px 5px; border: 1px solid #dfe5ec;
  border-radius: 5px; background: #fff; line-height: 1.15; }
.nmtg-rpt-box b { font-size: 14px; font-weight: 800; }
.nmtg-rpt-box i { font-style: normal; font-size: 9px; font-weight: 700;
  color: #9aa7b4; letter-spacing: .5px; }
.nmtg-rpt-box.r b { color: #15803d; }
.nmtg-rpt-box.p b { color: #b4232a; }
.nmtg-rpt-box.t b { color: #374151; }

.nmtg-approval-remark-view {
  flex: 0 0 34px;
  width: 34px;
  height: 35px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid #d8e1eb;
  border-radius: 7px;
  background: #fff;
  color: #94a3b8;
  cursor: pointer;
}

.nmtg-approval-cell {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 34px;
}

.nmtg-approval-remark-view:hover {
  border-color: #60a5fa !important;
  background: #eff6ff !important;
}

.nmtg-approval-status {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 6px 10px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  border: 1px solid transparent;
}

.nmtg-approval-status.pending {
  color: #64748b;
  background: #f1f5f9;
  border-color: #e2e8f0;
}
.nmtg-approval-status.approved {
  color: #15803d;
  background: #f0fdf4;
  border-color: #bbf7d0;
}
.nmtg-approval-status.hold {
  color: #a16207;
  background: #fffbeb;
  border-color: #fde68a;
}
.nmtg-approval-status.rejected {
  color: #b91c1c;
  background: #fef2f2;
  border-color: #fecaca;
}

.nmtg-approval-edit {
  border: 1px solid #e2e8f0;
  background: #fff;
  color: #64748b;
  border-radius: 6px;
  width: 29px;
  height: 29px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.nmtg-approval-edit:hover {
  color: #1d4ed8;
  background: #eff6ff;
  border-color: #bfdbfe;
}

.nmtg-approval-overlay {
  position: fixed;
  inset: 0;
  z-index: 99999;
  background: rgba(15,23,42,.52);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
}

.nmtg-approval-modal {
  width: 100%;
  max-width: 520px;
  max-height: calc(100vh - 32px);
  overflow-y: auto;
  background: white;
  border-radius: 12px;
  box-shadow: 0 20px 60px rgba(15,23,42,.22);
  color: #172b4d;
}

.nmtg-approval-modal-header {
  padding: 22px 24px 18px;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  border-bottom: 1px solid #edf0f5;
}

.nmtg-approval-modal-eyebrow {
  font-size: 10px;
  letter-spacing: 1px;
  font-weight: 700;
  color: #94a3b8;
  margin-bottom: 5px;
}

.nmtg-approval-modal-header h3 {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
}

.nmtg-approval-close {
  border: none;
  background: #f1f5f9;
  border-radius: 7px;
  padding: 8px 10px;
  cursor: pointer;
  color: #64748b;
}

.nmtg-approval-modal-body {
  padding: 22px 24px;
}

.nmtg-approval-assembly {
  font-size: 12px;
  line-height: 1.5;
  background: #f8fafc;
  padding: 12px;
  border: 1px solid #e2e8f0;
  border-radius: 7px;
  margin-bottom: 22px;
}

.nmtg-approval-label {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 10px;
  font-size: 13px;
  font-weight: 700;
}

.nmtg-approval-action-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 9px;
  margin-bottom: 24px;
}

.nmtg-approval-action-option {
  display: flex;
  gap: 9px;
  align-items: center;
  justify-content: flex-start;
  padding: 12px 13px;
  font-size: 13px;
  font-weight: 600;
  border: 1px solid #e2e8f0;
  border-radius: 7px;
  background: white;
  color: #475569;
  cursor: pointer;
}

.nmtg-approval-action-option:hover {
  background: #f8fafc;
}

.nmtg-approval-action-option.selected {
  border-color: #2563eb;
  box-shadow: 0 0 0 2px rgba(37,99,235,.12);
  color: #1d4ed8;
  background: #eff6ff;
}

.nmtg-approval-required {
  color: #dc2626;
  font-weight: 600;
  font-size: 11px;
}

.nmtg-approval-optional {
  color: #94a3b8;
  font-size: 11px;
  font-weight: 500;
}

.nmtg-approval-textarea {
  width: 100%;
  box-sizing: border-box;
  resize: vertical;
  min-height: 110px;
  padding: 12px;
  border: 1px solid #cbd5e1;
  border-radius: 7px;
  outline: none;
  font: inherit;
  font-size: 13px;
  line-height: 1.5;
}

.nmtg-approval-textarea:focus {
  border-color: #2563eb;
  box-shadow: 0 0 0 3px rgba(37,99,235,.1);
}

.nmtg-approval-character-count {
  text-align: right;
  color: #94a3b8;
  font-size: 11px;
  margin-top: 5px;
}

.nmtg-approval-validation {
  color: #b45309;
  font-size: 12px;
  margin-top: 10px;
}

.nmtg-approval-modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 16px 24px;
  background: #f8fafc;
  border-top: 1px solid #edf0f5;
}

.nmtg-approval-cancel,
.nmtg-approval-save {
  padding: 10px 18px;
  border-radius: 7px;
  cursor: pointer;
  font-weight: 600;
  font-size: 13px;
}

.nmtg-approval-cancel {
  color: #475569;
  background: white;
  border: 1px solid #cbd5e1;
}

.nmtg-approval-save {
  color: white;
  background: #2563eb;
  border: 1px solid #2563eb;
}

.nmtg-approval-save:disabled {
  opacity: .45;
  cursor: not-allowed;
}

@media (max-width: 480px) {
  .nmtg-approval-modal-body,
  .nmtg-approval-modal-header,
  .nmtg-approval-modal-footer {
    padding-left: 16px;
    padding-right: 16px;
  }
}
</style>

<style>
/* NMTG_DISPATCH_PENDING_REQUIRED_V2 */

/* Main table badges */
.nmtg-approval-status.pending {
    color: #1d4ed8;
    background: #eff6ff;
    border-color: #93c5fd;
}
.nmtg-approval-status.approved {
    color: #047857;
    background: #ecfdf5;
    border-color: #6ee7b7;
}
.nmtg-approval-status.hold {
    color: #c2410c;
    background: #fff7ed;
    border-color: #fdba74;
}
.nmtg-approval-status.rejected {
    color: #be123c;
    background: #fff1f2;
    border-color: #fda4af;
}

/* Popup action options */
.nmtg-approval-action-option.pending.selected {
    color: #1d4ed8;
    background: #eff6ff;
    border-color: #3b82f6;
    box-shadow: 0 0 0 2px rgba(59,130,246,.12);
}
.nmtg-approval-action-option.approved.selected {
    color: #047857;
    background: #ecfdf5;
    border-color: #10b981;
    box-shadow: 0 0 0 2px rgba(16,185,129,.12);
}
.nmtg-approval-action-option.hold.selected {
    color: #c2410c;
    background: #fff7ed;
    border-color: #f97316;
    box-shadow: 0 0 0 2px rgba(249,115,22,.12);
}
.nmtg-approval-action-option.rejected.selected {
    color: #be123c;
    background: #fff1f2;
    border-color: #f43f5e;
    box-shadow: 0 0 0 2px rgba(244,63,94,.12);
}
</style>

<style>
/* NMTG_DISPATCH_REMARK_FONT_FIX_V1 */

/* Compact status and visible department remark */
.nmtg-approval-cell {
    flex-wrap: wrap;
    justify-content: flex-start;
    align-content: center;
    gap: 5px 8px;
    font-family: inherit;
}

.nmtg-approval-table-remark {
    flex: 0 0 100%;
    order: 3;
    min-width: 0;
    font-size: 11px;
    line-height: 1.4;
    color: #475569;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    overflow: hidden;
    text-align: left;
}

/* Same typography as modern JMS UI */
.nmtg-approval-modal {
    font-family: Inter, -apple-system, BlinkMacSystemFont,
                 "Segoe UI", Arial, sans-serif !important;
    font-size: 13px;
    line-height: 1.5;
}

.nmtg-approval-modal button,
.nmtg-approval-modal input,
.nmtg-approval-modal textarea,
.nmtg-approval-modal label {
    font-family: inherit !important;
}

.nmtg-approval-modal-header h3 {
    font-family: inherit !important;
}
</style>

<style>
/* NMTG_DISPATCH_TOAST_COMPACT_V3 */

.nmtg-approval-cell {
    display: flex !important;
    flex-direction: row !important;
    flex-wrap: nowrap !important;
    align-items: center !important;
    justify-content: center !important;
    gap: 7px !important;
    min-height: 34px;
}

.nmtg-approval-note-icon {
    width: 27px;
    height: 27px;
    min-width: 27px;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    background: white;
    color: #64748b;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    padding: 0;
    cursor: pointer;
    flex-shrink: 0;
}

.nmtg-approval-note-icon:hover {
    background: #eff6ff;
    color: #2563eb;
    border-color: #bfdbfe;
}

/* Success and error at bottom-right */
.nmtg-dispatch-toast {
    position: fixed;
    right: 24px;
    bottom: 24px;
    z-index: 100100;
    width: min(390px, calc(100vw - 32px));
    box-sizing: border-box;
    display: flex;
    align-items: flex-start;
    gap: 10px;
    padding: 14px 15px;
    border-radius: 9px;
    background: white;
    box-shadow: 0 10px 35px rgba(15,23,42,.18);
    border: 1px solid #e2e8f0;
    color: #334155;
    font-family: Inter, "Segoe UI", Arial, sans-serif;
    font-size: 13px;
    line-height: 1.5;
}

.nmtg-dispatch-toast.success {
    border-left: 4px solid #16a34a;
}

.nmtg-dispatch-toast.success > i {
    color: #16a34a;
    font-size: 17px;
}

.nmtg-dispatch-toast.error {
    border-left: 4px solid #dc2626;
}

.nmtg-dispatch-toast.error > i {
    color: #dc2626;
    font-size: 17px;
}

.nmtg-dispatch-toast span {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
}

.nmtg-dispatch-toast button {
    background: transparent;
    border: 0;
    color: #94a3b8;
    cursor: pointer;
    padding: 2px;
}

.nmtg-dispatch-toast button:hover {
    color: #334155;
}

/* NMTG_PD_MODAL_VISUAL_STYLE_V9 */

/* Consistent four-corner modal appearance. */
.nmtg-pd-modal {
  border-radius: 12px !important;
  background: #ffffff !important;
}

.nmtg-pd-modal-header {
  border-radius: 12px 12px 0 0 !important;
}

.nmtg-pd-modal-footer {
  border-radius: 0 0 12px 12px !important;
  overflow: hidden;
}

/* Preserve the live page font across all editor controls. */
.nmtg-pd-modal,
.nmtg-pd-modal h3,
.nmtg-pd-modal p,
.nmtg-pd-modal label,
.nmtg-pd-modal input,
.nmtg-pd-modal textarea,
.nmtg-pd-modal button,
.nmtg-pd-modal select,
.nmtg-pd-modal .p-datepicker,
.nmtg-pd-modal .p-datepicker *,
.nmtg-pd-prime-calendar,
.nmtg-pd-prime-calendar *,
.nmtg-pd-calendar-panel,
.nmtg-pd-calendar-panel * {
  font-family: inherit !important;
}

/* Do not clip the calendar overlay. */
.nmtg-pd-modal,
.nmtg-pd-modal-body {
  overflow: visible !important;
}

/* Bottom visual corners belong to the footer. */
.nmtg-pd-modal-footer {
  border-bottom-left-radius: 12px !important;
  border-bottom-right-radius: 12px !important;
}



/* NMTG_PD_EXACT_FONT_V10 */

/* Match the actual computed Dispatch Planning font. */
.nmtg-pd-modal,
.nmtg-pd-modal *,
.nmtg-pd-modal input,
.nmtg-pd-modal textarea,
.nmtg-pd-modal button,
.nmtg-pd-modal label,
.nmtg-pd-modal .p-datepicker,
.nmtg-pd-modal .p-datepicker *,
.nmtg-pd-calendar-panel,
.nmtg-pd-calendar-panel * {
    font-family: var(--nmtg-pd-ui-font) !important;
}

/* Preserve the successfully corrected four corners. */
.nmtg-pd-modal {
    border-radius: 12px !important;
}

.nmtg-pd-modal-footer {
    border-radius: 0 0 12px 12px !important;
}



/* NMTG_PD_UI_FIX_V11 */

/* Center the date and calendar as a single group in table cells. */
.dispatch-v2-table td:has(> .nmtg-pd-compact-cell) {
    text-align: center !important;
}

.dispatch-v2-table .nmtg-pd-compact-cell {
    display: inline-flex !important;
    width: max-content !important;
    max-width: 100%;
    min-height: 32px;
    align-items: center !important;
    justify-content: center !important;
    gap: 12px !important;
    margin: 0 auto !important;
    vertical-align: middle;
    white-space: nowrap;
}

.dispatch-v2-table .nmtg-pd-calendar-button {
    display: inline-flex !important;
    align-items: center;
    justify-content: center;
    flex: 0 0 auto;
    margin: 0 !important;
    width: 28px;
    height: 28px;
    padding: 4px !important;
}

/* Save icon appearance and spacing. */
.nmtg-pd-save-button {
    display: inline-flex !important;
    align-items: center;
    justify-content: center;
    gap: 8px;
}

.nmtg-pd-save-button .fa {
    display: inline-block !important;
    color: inherit !important;
    font-size: 14px !important;
    line-height: 1 !important;
    font-family: FontAwesome !important;
    font-weight: normal !important;
}



/* Production Date read-only remark viewer */
.nmtg-pd-remark-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #1769aa;
  padding: 5px;
  cursor: pointer;
  font-size: 15px;
}
.nmtg-pd-remark-button:hover {
  background: #eaf2fc;
}
.nmtg-pd-remark-button .fa {
  font-family: FontAwesome !important;
}
.nmtg-pd-remark-overlay {
  position: fixed;
  inset: 0;
  z-index: 30060;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  background: rgba(15,23,42,.42);
}
.nmtg-pd-remark-dialog {
  width: 100%;
  max-width: 420px;
  overflow: hidden;
  border-radius: 12px;
  background: white;
  color: #193452;
  box-shadow: 0 20px 60px rgba(15,23,42,.2);
  font-family: inherit;
}
.nmtg-pd-remark-dialog-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding: 19px 20px;
  border-bottom: 1px solid #e2e8f0;
}
.nmtg-pd-remark-dialog-head strong {
  font-size: 16px;
}
.nmtg-pd-remark-dialog-head p {
  margin: 5px 0 0;
  font-size: 12px;
  color: #64748b;
}
.nmtg-pd-remark-dialog-head button {
  border: 0;
  background: #f1f5f9;
  border-radius: 7px;
  padding: 8px 10px;
  cursor: pointer;
}
.nmtg-pd-remark-dialog-body {
  padding: 22px 20px;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.nmtg-pd-remark-dialog-footer {
  display: flex;
  justify-content: flex-end;
  padding: 13px 20px;
  background: #f8fafc;
  border-top: 1px solid #e2e8f0;
}
.nmtg-pd-remark-dialog-footer button {
  padding: 9px 17px;
  color: white;
  background: #1769aa;
  border: 0;
  border-radius: 7px;
  font-weight: 700;
  cursor: pointer;
}



/* NMTG_PD_REMARK_V131 */
.nmtg-pd-v131-backdrop {
  position: fixed;
  inset: 0;
  z-index: 30100;
  background: transparent;
}

.nmtg-pd-v131-popup {
  position: fixed;
  z-index: 30101;
  width: 410px;
  max-width: calc(100vw - 24px);
  box-sizing: border-box;
  padding: 17px 18px 19px;
  background: #fff;
  border: 1px solid #dbe5ef;
  border-radius: 13px;
  box-shadow: 0 12px 36px rgba(18,45,76,.16);
  color: #233c59;
  font-family: inherit;
}

.nmtg-pd-v131-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.nmtg-pd-v131-header strong {
  font-size: 13px;
  font-weight: 700;
}

.nmtg-pd-v131-header button {
  border: none;
  background: transparent;
  color: #64748b;
  font-size: 16px;
  cursor: pointer;
  padding: 2px;
}

.nmtg-pd-v131-meta {
  font-size: 12px;
  color: #64748b;
  margin-bottom: 13px;
}

.nmtg-pd-v131-text {
  color: #42556e;
  font-size: 13px;
  line-height: 1.55;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

/* Preserve the centered compact date group. */
.dispatch-v2-table .nmtg-pd-compact-cell {
  display: inline-flex !important;
  width: max-content !important;
  align-items: center !important;
  justify-content: center !important;
  gap: 10px !important;
  margin: 0 auto !important;
}



/* NMTG_LAST_UPDATED_SEPARATE_V2 */
.nmtg-last-updated-list {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 2px 0;
  min-width: 0;
}

.nmtg-last-updated-entry {
  display: grid;
  grid-template-columns: 61px minmax(0, 1fr);
  gap: 7px;
  align-items: start;
  padding-bottom: 5px;
  border-bottom: 1px solid #edf1f6;
}

.nmtg-last-updated-entry:last-child {
  border-bottom: none;
  padding-bottom: 0;
}

.nmtg-last-updated-dept {
  color: #426382;
  font-weight: 700;
  font-size: 11px;
}

.nmtg-last-updated-details {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.nmtg-last-updated-person {
  color: #223c58;
  font-weight: 600;
  font-size: 11.5px;
  overflow-wrap: anywhere;
}

.nmtg-last-updated-details small {
  color: #7a899c;
  font-size: 10px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}



/* NMTG_LAST_UPDATED_COMPACT_V3 */

.nmtg-last-updated-list {
    display: flex !important;
    flex-direction: column !important;
    gap: 4px !important;
    padding: 0 !important;
    margin: 0 !important;
    width: 100%;
}

.nmtg-last-updated-entry {
    display: grid !important;
    grid-template-columns: 53px minmax(0, 1fr) !important;
    align-items: center !important;
    gap: 6px !important;
    padding: 1px 0 !important;
    margin: 0 !important;
    min-height: 19px !important;
    border: none !important;
    background: transparent !important;
}

.nmtg-last-updated-dept {
    color: #56708c !important;
    font-size: 10.5px !important;
    font-weight: 700 !important;
    white-space: nowrap !important;
}

.nmtg-last-updated-details {
    display: flex !important;
    flex-direction: row !important;
    align-items: center !important;
    justify-content: space-between !important;
    gap: 6px !important;
    min-width: 0 !important;
    width: 100% !important;
}

.nmtg-last-updated-person {
    min-width: 0 !important;
    flex: 1 1 auto !important;
    color: #284565 !important;
    font-size: 11px !important;
    font-weight: 600 !important;
    overflow: hidden !important;
    text-overflow: ellipsis !important;
    white-space: nowrap !important;
    overflow-wrap: normal !important;
}

.nmtg-last-updated-details small {
    flex: 0 0 auto !important;
    color: #8392a5 !important;
    font-size: 10px !important;
    font-weight: 400 !important;
    white-space: nowrap !important;
    font-variant-numeric: tabular-nums !important;
}



/* NMTG_LAST_UPDATED_DATAVIEW_V4 */
.nmtg-last-updated-dataview {
  width: 100%;
  padding: 7px 5px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.45;
  color: #43536b;
  text-align: center;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-variant-numeric: tabular-nums;
}


/* NMTG FG TRACEABILITY UI V1 */
.nmtg-fgtrace-panel {
  border: 1px solid #dbe5f0;
  border-radius: 12px;
  padding: 18px;
  background: #fff;
}
.nmtg-fgtrace-heading {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 16px;
}
.nmtg-fgtrace-heading h3 {
  margin: 0 0 5px;
  color: #203752;
}
.nmtg-fgtrace-heading p {
  margin: 0;
  color: #77869a;
  font-size: 12px;
}
.nmtg-fgtrace-label {
  background: #eaf3ff;
  color: #235d95;
  border-radius: 20px;
  padding: 5px 11px;
  font-size: 11px;
  font-weight: 700;
}
.nmtg-fgtrace-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0,1fr));
  gap: 12px;
}
.nmtg-fgtrace-card {
  border: 1px solid #e0e7f0;
  border-radius: 10px;
  padding: 15px;
  min-width: 0;
}
.nmtg-fgtrace-card-title {
  display: flex;
  align-items: center;
  gap: 9px;
  color: #294867;
  margin-bottom: 12px;
}
.nmtg-fgtrace-status {
  display: inline-block;
  padding: 5px 10px;
  border-radius: 20px;
  background: #f1f4f7;
  color: #62738a;
  font-size: 11px;
  font-weight: 700;
}
.nmtg-fgtrace-status.progress {
  background: #fff4dc;
  color: #98640b;
}
.nmtg-fgtrace-status.complete {
  background: #e5f5eb;
  color: #177044;
}
.nmtg-fgtrace-meta {
  display: grid;
  gap: 5px;
  margin-top: 12px;
  color: #62738a;
  font-size: 11px;
  overflow-wrap: anywhere;
}
.nmtg-fgtrace-movement,
.nmtg-fgtrace-history {
  margin-top: 16px;
  padding-top: 15px;
  border-top: 1px solid #e7ecf3;
}
.nmtg-fgtrace-movement h4,
.nmtg-fgtrace-history h4 {
  margin: 0 0 12px;
  color: #2b4664;
  font-size: 13px;
}
.nmtg-fgtrace-route {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
  padding: 12px;
  border-radius: 8px;
  background: #f3f7fc;
  color: #254766;
}
.nmtg-fgtrace-route small,
.nmtg-fgtrace-receipt small {
  color: #718197;
}
.nmtg-fgtrace-receipt {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin-top: 10px;
  padding: 10px 12px;
  border: 1px solid #e1e8ef;
  border-radius: 8px;
  font-size: 12px;
}
.nmtg-fgtrace-event {
  display: grid;
  gap: 5px;
  padding: 11px 0;
  border-bottom: 1px solid #edf1f5;
  color: #5f7288;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.nmtg-fgtrace-event-heading {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.nmtg-fgtrace-event strong {
  color: #29445e;
}
.nmtg-fgtrace-event small {
  color: #76859a;
}
.nmtg-fgtrace-message {
  padding: 12px 0;
  color: #718197;
  font-size: 12px;
}
.nmtg-fgtrace-error {
  padding: 12px;
  border: 1px solid #e8cccc;
  border-radius: 8px;
  background: #fff6f6;
  color: #a23737;
  font-size: 12px;
}
@media (max-width:640px) {
  .nmtg-fgtrace-grid {
    grid-template-columns: 1fr;
  }
}



/* NMTG FG OPERATION ACTIONS V2 */
.nmtg-fgtrace-actions { margin-top: 14px; }
.nmtg-fgtrace-action-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  min-height: 36px;
  padding: 9px 12px;
  border: 0;
  border-radius: 8px;
  background: #235f99;
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.nmtg-fgtrace-action-btn:disabled {
  background: #a9b6c4;
  cursor: not-allowed;
}
.nmtg-fgtrace-finished {
  color: #177044;
  font-size: 12px;
  font-weight: 700;
}



/* NMTG FG MOVEMENT ACTIONS V1 */
.nmtg-fgmove-form {
  display: grid;
  gap: 10px;
  margin-top: 14px;
  padding: 14px;
  background: #f7f9fc;
  border: 1px solid #dce5ee;
  border-radius: 10px;
}
.nmtg-fgmove-label {
  color: #344e68;
  font-size: 12px;
  font-weight: 700;
}
.nmtg-fgmove-input {
  display: block;
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
  padding: 9px 11px;
  border: 1px solid #cbd6e2;
  border-radius: 7px;
  background: #fff;
  color: #253e57;
  font: inherit;
  font-size: 12px;
}
.nmtg-fgmove-input:disabled {
  background: #edf1f5;
  color: #8190a0;
  cursor: not-allowed;
}
.nmtg-fgmove-form small {
  color: #86651e;
  font-size: 11px;
}



/* NMTG ADMIN WORKSPACE PREVIEW V1 */
.nmtg-admin-workspace-switcher {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  padding: 12px 16px;
  margin: 12px 0;
  border: 1px solid #d7e3ef;
  border-radius: 10px;
  background: #f2f7fc;
}
.nmtg-admin-workspace-switcher label {
  color: #244c70;
  font-weight: 700;
  font-size: 12px;
}
.nmtg-admin-workspace-switcher select {
  padding: 8px 12px;
  min-width: 210px;
  border: 1px solid #c8d8e8;
  border-radius: 7px;
  background: white;
  color: #243d57;
  font-size: 12px;
}
.nmtg-admin-workspace-switcher small {
  color: #74879b;
  font-size: 11px;
}

</style>

<style>

/* NMTG FG Journey live search */
.nmtg-fgj-search-panel {
  position: relative;
  display: flex;
  align-items: center;
  gap: 14px;
  flex: 1;
  min-width: 280px;
  max-width: 880px;
}

.nmtg-fgj-search-field {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: 1;
  min-width: 240px;
  background: #fff;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  padding: 0 12px;
  height: 38px;
}

.nmtg-fgj-search-field:focus-within {
  border-color: #1685ed;
  box-shadow: 0 0 0 2px rgba(22,133,237,.1);
}

.nmtg-fgj-search-field input {
  width: 100%;
  min-width: 0;
  border: none;
  outline: none;
  font: inherit;
  background: transparent;
  color: #263242;
}

.nmtg-fgj-current-id {
  font-size: 12px;
  color: #64748b;
  white-space: nowrap;
}

.nmtg-fgj-search-results {
  position: absolute;
  z-index: 100;
  top: calc(100% + 8px);
  left: 0;
  right: 0;
  max-height: 400px;
  overflow-y: auto;
  background: #fff;
  border: 1px solid #cbd5e1;
  border-radius: 10px;
  box-shadow: 0 12px 30px rgba(15,23,42,.15);
}

.nmtg-fgj-search-result {
  display: flex;
  width: 100%;
  justify-content: space-between;
  gap: 20px;
  text-align: left;
  padding: 12px 14px;
  border: none;
  border-bottom: 1px solid #edf2f7;
  background: #fff;
  cursor: pointer;
  color: #253247;
}

.nmtg-fgj-search-result:hover,
.nmtg-fgj-search-result.is-keyboard-active,
.nmtg-fgj-search-result:focus-visible {
  background: #eff6ff;
}

.nmtg-fgj-search-result-main,
.nmtg-fgj-search-result-meta {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.nmtg-fgj-search-result-main {
  flex: 1;
  min-width: 0;
}

.nmtg-fgj-search-result-meta {
  min-width: 145px;
  font-size: 11px;
}

.nmtg-fgj-search-result small {
  font-size: 11px;
  color: #64748b;
}

.nmtg-fgj-search-message {
  padding: 16px;
  color: #64748b;
  font-size: 12px;
}

@media (max-width: 780px) {
  .nmtg-fgj-search-panel {
    flex-wrap: wrap;
    min-width: 0;
    width: 100%;
  }

  .nmtg-fgj-search-results {
    min-width: 0;
  }

  .nmtg-fgj-search-result {
    flex-direction: column;
    gap: 8px;
  }
}

</style>

<style>

/* NMTG permanent two-page navigation */
.nmtg-dispatch-two-page-nav {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 12px 0 14px;
  padding: 5px;
  background: #edf2f8;
  border: 1px solid #dbe4ef;
  border-radius: 10px;
  width: fit-content;
  max-width: 100%;
  flex-wrap: wrap;
}

.nmtg-dispatch-two-page-nav button {
  appearance: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 9px;
  border: 1px solid transparent;
  border-radius: 7px;
  padding: 10px 17px;
  background: transparent;
  color: #53657c;
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}

.nmtg-dispatch-two-page-nav button:hover {
  color: #1768a6;
  background: #f8fbff;
}

.nmtg-dispatch-two-page-nav button.active {
  background: #fff;
  color: #086db0;
  border-color: #d6e4f2;
  box-shadow: 0 1px 3px rgba(15,23,42,.07);
}

.nmtg-dispatch-two-page-nav button:focus-visible {
  outline: 2px solid #1685ed;
  outline-offset: 2px;
}

.nmtg-fgj-search-panel {
  margin-bottom: 14px;
}

@media (max-width: 600px) {
  .nmtg-dispatch-two-page-nav {
    width: 100%;
  }

  .nmtg-dispatch-two-page-nav button {
    flex: 1;
    padding: 10px;
    font-size: 12px;
  }
}

</style>

<style>

/* NMTG separate Dispatch Planning page links */
.nmtg-dispatch-page-linkbar {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  margin: 4px 0 14px;
}

.nmtg-dispatch-back-link {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 9px 13px;
  border: 1px solid #d7e2ee;
  border-radius: 8px;
  background: #fff;
  color: #28638e;
  font-size: 12px;
  font-weight: 650;
  text-decoration: none;
}

.nmtg-dispatch-back-link:hover {
  background: #f1f8ff;
  border-color: #afcfeb;
}

.nmtg-dispatch-back-link:focus-visible {
  outline: 2px solid #1685ed;
  outline-offset: 2px;
}

</style>

<style>

/* NMTG Dispatch Traceability search-first empty state */
.nmtg-fgj-welcome {
  width: 100%;
  min-height: 420px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  padding: 48px 24px;
  background: #fff;
  border: 1px solid #e1e8f0;
  border-radius: 14px;
  text-align: center;
}

.nmtg-fgj-welcome-icon {
  width: 66px;
  height: 66px;
  display: flex;
  justify-content: center;
  align-items: center;
  border-radius: 18px;
  background: #eaf5ff;
  color: #0877cd;
  font-size: 28px;
  margin-bottom: 18px;
}

.nmtg-fgj-welcome h1 {
  font-size: 25px;
  color: #1e334e;
  margin: 0 0 10px;
}

.nmtg-fgj-welcome p {
  max-width: 520px;
  color: #708198;
  font-size: 14px;
  line-height: 1.7;
  margin: 0 0 28px;
}

.nmtg-fgj-welcome-steps {
  width: 100%;
  max-width: 480px;
  display: grid;
  gap: 12px;
  text-align: left;
}

.nmtg-fgj-welcome-steps div {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  border: 1px solid #e8eef5;
  border-radius: 9px;
  background: #f8fafc;
  color: #425670;
  font-size: 12px;
}

.nmtg-fgj-welcome-steps i {
  color: #0877cd;
  font-size: 15px;
}

</style>

<style>

/* NMTG Dispatch Traceability landing */

.nmtg-trace-header {
  margin-bottom: 18px !important;
}

.nmtg-trace-header h1 {
  font-size: 27px;
  font-weight: 750;
  letter-spacing: -.025em;
}

.nmtg-trace-search-heading {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 18px 18px 0;
  background: #fff;
  border: 1px solid #dfe7f0;
  border-bottom: 0;
  border-radius: 12px 12px 0 0;
}

.nmtg-trace-search-heading strong {
  color: #344f6c;
  font-size: 11px;
  font-weight: 750;
  letter-spacing: .05em;
}

.nmtg-trace-search-heading span {
  color: #718399;
  font-size: 12px;
}

.nmtg-trace-search-heading + .nmtg-fgj-search-panel {
  max-width: none !important;
  margin: 0 0 15px !important;
  padding: 12px 18px 18px;
  background: #fff;
  border: 1px solid #dfe7f0;
  border-top: 0;
  border-radius: 0 0 12px 12px;
}

.nmtg-trace-search-heading
+ .nmtg-fgj-search-panel
.nmtg-fgj-search-field {
  height: 45px !important;
  box-shadow: none;
}

.nmtg-trace-empty {
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  min-height: 460px;
  padding: 48px 24px;
  background: #fff;
  border: 1px dashed #cedaea;
  border-radius: 12px;
  text-align: center;
  gap: 13px;
}

.nmtg-trace-empty-icon {
  width: 64px;
  height: 64px;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 6px;
  border-radius: 16px;
  background: #eaf5ff;
  color: #0877cd;
  font-size: 25px;
}

.nmtg-trace-empty h2 {
  margin: 0;
  color: #1a2d45;
  font-size: 19px;
  font-weight: 750;
}

.nmtg-trace-empty p {
  max-width: 550px;
  margin: 0;
  color: #718399;
  font-size: 13px;
  line-height: 1.7;
}


/* NMTG_DISPATCH_DRAWER_SIMPLIFIED_V1 */
.nmtg-drawer-qty-summary {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 15px;
  background: #f2f7fd;
  border: 1px solid #dce8f5;
  border-radius: 10px;
}

.nmtg-drawer-qty-summary span {
  color: #61758d;
  font-size: 12px;
  font-weight: 600;
}

.nmtg-drawer-qty-summary strong {
  color: #17558f;
  font-size: 19px;
  white-space: nowrap;
}

.nmtg-drawer-readiness {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 12px 14px;
  border-radius: 9px;
  font-size: 13px;
  font-weight: 700;
}

.nmtg-drawer-readiness-done {
  background: #eaf8ef;
  color: #177245;
}

.nmtg-drawer-readiness-blocked {
  background: #fff1f0;
  color: #ae3029;
}

.nmtg-drawer-blockers {
  padding: 12px 14px;
  font-size: 12px;
  line-height: 1.65;
  color: #854341;
}

.nmtg-drawer-blockers > div {
  padding: 3px 0;
}

.nmtg-drawer-readiness-details {
  margin-top: 10px;
  font-size: 12px;
  color: #52657d;
}

.nmtg-drawer-readiness-details summary {
  cursor: pointer;
  font-weight: 650;
  color: #1769aa;
}

.nmtg-drawer-readiness-details ul {
  margin: 10px 0 0;
  padding-left: 18px;
}

.nmtg-drawer-readiness-note {
  color: #64748b;
  font-size: 12px;
}

@media (max-width: 480px) {
  .nmtg-drawer-qty-summary {
    align-items: flex-start;
    flex-direction: column;
  }
}

/* NMTG_DISPATCH_DRAWER_REMARKS_V1 */
.nmtg-drawer-status-box {
  padding: 14px;
  border-radius: 9px;
  border: 1px solid #e0e7ef;
}

.nmtg-drawer-status-heading {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 700;
}

.nmtg-drawer-status-done {
  background: #effaf3;
  color: #187345;
}

.nmtg-drawer-status-pending {
  background: #f7f9fc;
  color: #52657d;
}

.nmtg-drawer-status-pending p {
  margin: 8px 0 0;
  font-size: 12px;
}

.nmtg-drawer-status-meta {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-top: 12px;
}

.nmtg-drawer-status-meta div {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.nmtg-drawer-status-meta span {
  font-size: 11px;
  color: #64748b;
}

.nmtg-drawer-status-meta strong {
  font-size: 12px;
  color: #263b53;
}

.nmtg-drawer-remarks-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.nmtg-drawer-remark-item {
  padding: 12px 14px;
  border: 1px solid #e3eaf2;
  border-radius: 9px;
  background: #fafcff;
}

.nmtg-drawer-remark-dept {
  display: block;
  color: #194c7e;
  font-size: 12px;
}

.nmtg-drawer-remark-item p {
  margin: 7px 0;
  font-size: 12px;
  line-height: 1.5;
  color: #35465b;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.nmtg-drawer-remark-meta {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 6px 12px;
  font-size: 10px;
  color: #8090a4;
}

.nmtg-drawer-no-remarks {
  padding: 14px;
  background: #f7f9fc;
  border-radius: 8px;
  color: #708198;
  font-size: 12px;
}

/* NMTG_DISPATCH_REMARKS_COMPACT_V1 */
.nmtg-drawer-remarks-list {
  display: flex;
  flex-direction: column;
  gap: 0;
  border: 1px solid #e0e7ef;
  border-radius: 9px;
  overflow: hidden;
}

.nmtg-drawer-remark-item {
  display: grid;
  grid-template-columns: minmax(130px, 35%) minmax(0, 1fr);
  grid-template-areas:
    "department remark"
    "department metadata";
  align-items: start;
  gap: 5px 15px;
  padding: 12px 14px;
  margin: 0;
  border: 0;
  border-bottom: 1px solid #e8edf3;
  border-radius: 0;
  background: #fff;
}

.nmtg-drawer-remark-item:last-child {
  border-bottom: 0;
}

.nmtg-drawer-remark-dept {
  grid-area: department;
  color: #174b81;
  font-size: 12px;
  font-weight: 700;
  line-height: 1.5;
}

.nmtg-drawer-remark-item p {
  grid-area: remark;
  margin: 0;
  padding: 0;
  color: #30445c;
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.nmtg-drawer-remark-meta {
  grid-area: metadata;
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-start;
  gap: 4px 12px;
  margin-top: 2px;
  font-size: 10px;
  color: #7b8ca1;
}

@media (max-width: 540px) {
  .nmtg-drawer-remark-item {
    grid-template-columns: minmax(0, 1fr);
    grid-template-areas:
      "department"
      "remark"
      "metadata";
    gap: 5px;
  }
}
/* NMTG_DUE_HEAT_V1 */
.dispatch-v2-table tbody tr.nmtg-due-soft > td { background:#fff7cc !important; }
.dispatch-v2-table tbody tr.nmtg-due-warn > td { background:#ffdfa8 !important; }
.dispatch-v2-table tbody tr.nmtg-due-hot > td { background:#ffc9c4 !important; color:#7f1d1d; }
.dispatch-v2-table tbody tr.nmtg-due-hot > td { font-weight:600; }
/* NMTG_COL_ORDER_RESIZE_V1 */
.nmtg-col-resizer { position:absolute; top:0; right:0; width:7px; height:100%; cursor:col-resize; user-select:none; }
.nmtg-col-resizer:hover { background:#93c5fd; }
.dispatch-v2-table thead th[draggable="true"] { cursor:grab; }
.dispatch-v2-table thead th[draggable="true"]:active { cursor:grabbing; }
/* NMTG_SEARCH_SCOPE_V1 */
.nmtg-fgj-scope { display:flex; gap:6px; margin-bottom:8px; }
.nmtg-fgj-scope button { padding:5px 13px; border:1px solid #cbd5e1; border-radius:999px; background:#fff; font-size:12px; font-weight:700; color:#475569; cursor:pointer; }
.nmtg-fgj-scope button.active { background:#1d4ed8; border-color:#1d4ed8; color:#fff; }
</style>

<!-- NMTG_ADV_SO_ALLOC_V1 -->
<style>
.nmtg-so-inline {display:flex;align-items:center;gap:7px;white-space:nowrap;}
.nmtg-so-inline strong {font-size:12px;color:#142c49;}
.nmtg-so-assign {border:1px solid #93c5fd;border-radius:6px;padding:5px 8px;
 background:#eff6ff;color:#1d4ed8;font-size:11px;font-weight:700;cursor:pointer;}
.nmtg-so-assign:hover {background:#dbeafe;}
.nmtg-so-remove {border:1px solid #fecaca;background:#fff7f7;color:#b91c1c;
 border-radius:5px;width:24px;height:24px;cursor:pointer;}
.nmtg-so-kind {display:inline-block;border-radius:5px;padding:4px 7px;font-weight:700;font-size:11px;
 background:#e0f2fe;color:#075985;white-space:nowrap;}
.nmtg-source-search-status {
  color: var(--theme-text, #243b53);
  border: 1px solid var(--theme-border, #cbd5e1);
}
.nmtg-so-kind.is-advance {background:#ffedd5;color:#9a3412;}
.nmtg-so-readonly-row {cursor:default!important;}
.nmtg-so-readonly-row .nmtg-approval-cell {opacity:.78;}
.nmtg-so-info {padding:9px 14px;background:#fff9eb;color:#92400e;
 font-size:12px;border-bottom:1px solid #fde68a;}
.nmtg-so-overlay {position:fixed;inset:0;z-index:99999;background:rgba(15,23,42,.38);
 display:flex;align-items:center;justify-content:center;padding:20px;}
.nmtg-so-modal {width:min(460px,100%);padding:23px;background:#fff;border-radius:12px;
 box-shadow:0 18px 60px rgba(10,24,46,.27);font:inherit;color:#193452;}
.nmtg-so-modal-head {display:flex;align-items:flex-start;justify-content:space-between;gap:12px;}
.nmtg-so-modal-head h3 {font-size:21px;margin:3px 0 14px;}
.nmtg-so-modal-head small {font-size:10px;color:#64748b;letter-spacing:1px;font-weight:700;}
.nmtg-so-modal-head button {border:0;background:transparent;cursor:pointer;color:#64748b;}
.nmtg-so-modal p {font-size:13px;line-height:1.5;margin:0 0 10px;}
.nmtg-so-modal p.nmtg-so-balance {padding:11px 13px;border-radius:7px;
 background:#eff6ff;border:1px solid #bfdbfe;margin:15px 0;}
.nmtg-so-modal-fields {display:grid;grid-template-columns:1fr 1fr;gap:12px;}
.nmtg-so-modal-fields label {display:grid;gap:7px;font-size:12px;font-weight:700;}
.nmtg-so-modal-fields input {width:100%;box-sizing:border-box;padding:10px;border-radius:7px;
 border:1px solid #cbd5e1;font:inherit;font-size:13px;}
.nmtg-so-error {font-size:12px;color:#b91c1c;margin-top:12px;}
.nmtg-so-error-text {font-size:10px;color:#b91c1c;}
.nmtg-so-foot {display:flex;gap:10px;justify-content:flex-end;margin-top:22px;}
.nmtg-so-foot button {padding:9px 17px;border:1px solid #cbd5e1;border-radius:7px;
 background:white;font:inherit;font-size:13px;cursor:pointer;}
.nmtg-so-foot button.nmtg-so-primary {color:white;background:#0284c7;border-color:#0284c7;}
.nmtg-so-foot button:disabled {opacity:.55;cursor:not-allowed;}
</style>

<!-- NMTG_ADV_SO_EDIT_V3 -->
<style>
.nmtg-so-edit {border:1px solid #bfdbfe;background:#eff6ff;color:#1d4ed8;
 border-radius:5px;width:24px;height:24px;cursor:pointer;}
.nmtg-so-edit:hover {background:#dbeafe;}
</style>

<!-- NMTG_ADV_SO_CUSTOMER_V2 -->
<style>
.nmtg-so-customer-field { grid-column:1 / -1; display:grid;gap:7px; }
.nmtg-so-customer-field > label {display:block;font-size:12px;font-weight:700;}
.nmtg-so-required {color:#dc2626;}
.nmtg-so-customer-select {width:100%;min-width:0;}
.nmtg-so-customer-select.p-select {width:100%;}
.nmtg-so-customer-hint {font-size:11px;color:#64748b;}
</style>

<!-- NMTG_DP_PAGED_RENDER_V4 -->
<style scoped>
.nmtg-dp-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 9px 12px;
  background: #f8fafc;
  border-top: 1px solid #e2e8f0;
  border-bottom: 1px solid #e2e8f0;
  color: #334155;
  font-size: 12px;
}
.nmtg-dp-pager-controls {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 5px;
}
.nmtg-dp-pager-controls label {
  display: inline-flex;
  gap: 7px;
  align-items: center;
  margin-right: 10px;
}
.nmtg-dp-pager-controls select,
.nmtg-dp-pager-controls button {
  border: 1px solid #cbd5e1;
  background: white;
  color: #0f3558;
  border-radius: 6px;
  min-height: 30px;
  font: inherit;
}
.nmtg-dp-pager-controls select { padding: 3px 8px; }
.nmtg-dp-pager-controls button { width: 32px; cursor: pointer; }
.nmtg-dp-pager-controls button:hover:not(:disabled) {
  border-color: #2389e7;
  background: #eaf4ff;
}
.nmtg-dp-pager-controls button:disabled { opacity: .4; cursor: not-allowed; }
.nmtg-dp-page-number { min-width: 88px; text-align: center; font-weight: 700; }
.nmtg-dp-pager-bottom { border-top: none; }
</style>

<!-- NMTG_ADVANCE_PERIOD_V6 -->
<style>
.nmtg-so-delivery { grid-column: 1 / -1; display: grid; gap: 7px;
  font-size: 12px; font-weight: 700; }
.nmtg-so-delivery input { width: 100%; box-sizing: border-box; padding: 10px;
  border: 1px solid #cbd5e1; border-radius: 7px; font: inherit; font-size: 13px; }
.nmtg-so-delivery small { color: #64748b; font-weight: 400; font-size: 11px; }
</style>
<!-- NMTG_SO_MODAL_INTERACTION_FIX_V6_1 -->
<style>
.nmtg-so-modal { position: relative; overflow: visible !important; isolation: isolate; }
.nmtg-so-modal .nmtg-so-customer-field { position: relative; z-index: 5; min-width: 0; }
.nmtg-so-modal .nmtg-so-customer-select .p-select-overlay { z-index: 100 !important; }
.nmtg-so-modal .nmtg-so-delivery { min-width: 0; }
.nmtg-so-date-control { display: flex; align-items: stretch; gap: 8px; min-width: 0; }
.nmtg-so-date-control input[type="date"] {
  flex: 1; min-width: 0; width: auto; position: relative; z-index: 1;
  color-scheme: light; background: #fff; cursor: pointer;
}
.nmtg-so-date-control input[type="date"]::-webkit-calendar-picker-indicator {
  opacity: 1; cursor: pointer;
}
.nmtg-so-date-control .nmtg-so-calendar-btn {
  flex: 0 0 42px; display: inline-flex; align-items: center; justify-content: center;
  border: 1px solid #bfdbfe; border-radius: 7px;
  color: #1769aa; background: #eff6ff; cursor: pointer; font-size: 16px;
}
.nmtg-so-date-control .nmtg-so-calendar-btn:hover { background: #dbeafe; }
.nmtg-so-date-control .nmtg-so-calendar-btn:focus-visible { outline: 2px solid #2563eb; outline-offset: 2px; }
</style>
<style>
/* NMTG_SO_CALENDAR_V6_2_FIX */

.nmtg-so-modal .nmtg-so-prime-datepicker {
    display: flex !important;
    width: 100% !important;
    min-width: 0;
    position: relative;
}

.nmtg-so-prime-datepicker .p-datepicker-input {
    width: 100% !important;
    min-width: 0 !important;
    height: 44px;
    box-sizing: border-box;
    padding: 10px 43px 10px 12px !important;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #fff;
    color: #193452;
    font-size: 14px;
}

.nmtg-so-prime-datepicker .p-datepicker-input-icon-container {
    right: 12px !important;
    cursor: pointer;
}

.nmtg-so-prime-calendar-panel {
    z-index: 100100 !important;
    border-radius: 16px !important;
    font-family: inherit !important;
}

.nmtg-so-prime-calendar-panel .p-datepicker-buttonbar {
    border-top: 1px solid #e2e8f0;
}

/* Keep Today; hide the extra Clear control */
.nmtg-so-prime-calendar-panel .p-datepicker-buttonbar button:last-child {
    display: none !important;
}
</style>
<style>
/* NMTG_SO_SOURCE_MATCH_V1 */
.nmtg-so-source-panel { margin:12px 0; padding:12px; border:1px solid #cbd5e1; border-radius:9px; background:#f8fafc; display:grid; gap:8px; font-size:13px; }
.nmtg-so-source-panel small { color:#475569; }
.nmtg-so-modal { max-height:92vh; overflow-y:auto; }
</style>


<style>
/* NMTG_ASSIGN_SO_MODAL_UI_V1 : UI ONLY. No API or allocation logic changes. */
.nmtg-so-overlay {
  padding: 16px !important;
  overflow-y: auto;
  align-items: safe center;
}
.nmtg-so-modal {
  width: min(920px, 100%) !important;
  max-height: none !important;
  overflow: visible !important;
  padding: 22px 24px 18px !important;
  border-radius: 17px !important;
  box-sizing: border-box;
  margin: auto;
}
.nmtg-so-modal-head { align-items: center; margin-bottom: 6px; }
.nmtg-so-modal-head h3 { margin: 5px 0 8px; font-size: 23px; line-height: 1.15; }
.nmtg-so-modal-head button { width: 32px; height: 32px; border-radius: 8px; background: #f1f5f9; }
.nmtg-so-modal > p { margin-bottom: 8px; }
.nmtg-so-modal > p.nmtg-so-balance { margin: 11px 0 16px; }
.nmtg-so-modal-main {
  display: grid;
  grid-template-columns: minmax(0, 1.12fr) minmax(0, .88fr);
  gap: 16px;
  align-items: start;
}
.nmtg-so-modal-main--edit { grid-template-columns: minmax(0, 1fr); }
.nmtg-so-modal-main > * { min-width: 0; }
.nmtg-so-modal .nmtg-so-source-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 15px;
  border: 1px solid #cbdced;
  background: #f8fbff;
  border-radius: 12px;
  min-width: 0;
}
.nmtg-so-source-heading { display: flex; align-items: start; justify-content: space-between; gap: 10px; }
.nmtg-so-source-heading h4 { font-size: 15px; color: #173b65; margin: 4px 0 4px; }
.nmtg-so-source-heading p { font-size: 11px !important; color: #64748b; margin: 0 !important; }
.nmtg-so-eyebrow { font-size: 10px; letter-spacing: .5px; color: #64748b; font-weight: 800; }
.nmtg-so-match-count { flex-shrink: 0; background: #e0f2fe; color: #075985; padding: 5px 9px; border-radius: 20px; font-size: 11px; font-weight: 800; }
.nmtg-so-identity { overflow-wrap: anywhere; font-size: 11px; color: #486581; background: #edf2f7; padding: 7px 10px; border-radius: 7px; }
.nmtg-so-search-label { font-size: 11px; font-weight: 700; color: #344b65; }
.nmtg-so-search { display: block; width: 100%; box-sizing: border-box; height: 37px; border: 1px solid #cbd5e1; background: #fff; border-radius: 8px; padding: 8px 11px; font: inherit; font-size: 12px; }
.nmtg-so-search:focus { outline: 2px solid #8bbfff; outline-offset: 1px; }
.nmtg-so-option-list { display: grid; gap: 7px; max-height: 240px; overflow-y: auto; padding: 2px; scrollbar-width: thin; }
.nmtg-so-option { width: 100%; text-align: left; padding: 10px 11px; display: flex; flex-direction: column; gap: 5px; background: #fff; border: 1px solid #dae3ef; border-radius: 9px; font: inherit; color: #23384e; cursor: pointer; box-sizing: border-box; }
.nmtg-so-option:hover:not(:disabled) { border-color: #69a9eb; background: #f0f7ff; }
.nmtg-so-option:focus-visible { outline: 2px solid #2563eb; outline-offset: 1px; }
.nmtg-so-option.is-selected { border-color: #2563eb; background: #eff6ff; box-shadow: 0 0 0 1px #2563eb; }
.nmtg-so-option:disabled { cursor: progress; opacity: .65; }
.nmtg-so-option-top { display: flex; align-items: center; gap: 8px; }
.nmtg-so-option-top strong { font-size: 13px; color: #0f4b83; }
.nmtg-so-option-top .pi { margin-left: auto; color: #6b86a4; }
.nmtg-so-option.is-selected .nmtg-so-option-top .pi { color: #2563eb; }
.nmtg-so-option-row { font-size: 10px; color: #64748b; padding: 3px 6px; border-radius: 5px; background: #f1f5f9; }
.nmtg-so-option-customer { font-size: 12px; font-weight: 600; overflow-wrap: anywhere; line-height: 1.35; }
.nmtg-so-option-bottom { display: flex; flex-wrap: wrap; gap: 5px 11px; font-size: 11px; color: #52667f; }
.nmtg-so-option-bottom b { color: #173b65; }
.nmtg-so-option-rate { color: #047857; font-weight: 700; }
.nmtg-so-source-summary, .nmtg-so-empty, .nmtg-so-state { font-size: 11px !important; color: #64748b; margin: 0 !important; }
.nmtg-so-no-filter-match { font-size: 12px; color: #64748b; padding: 12px; }
.nmtg-so-replace-source { border-top: 1px solid #dce6f2; padding-top: 10px; font-size: 11px; color: #405b78; }
.nmtg-so-replace-source summary { font-weight: 700; cursor: pointer; }
.nmtg-so-replace-source label { display: grid; gap: 5px; margin-top: 9px; }
.nmtg-so-replace-source input[type=file] { width: 100%; font-size: 11px; }
.nmtg-so-replace-source small { display: block; margin-top: 6px; }
.nmtg-so-modal-main .nmtg-so-modal-fields { align-content: start; gap: 12px; }
.nmtg-so-modal-main .nmtg-so-modal-fields label { min-width: 0; }
.nmtg-so-modal-main .nmtg-so-modal-fields input { min-width: 0; }
.nmtg-so-fields-title { grid-column: 1/-1; display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 2px; }
.nmtg-so-fields-title strong { color: #173b65; font-size: 15px; }
.nmtg-so-fields-title span { font-size: 10px; font-weight: 800; color: #64748b; letter-spacing: .5px; }
.nmtg-so-modal .nmtg-so-foot { margin-top: 16px; padding-top: 13px; border-top: 1px solid #e2e8f0; }
.nmtg-so-modal .nmtg-so-foot button { padding: 10px 19px; font-weight: 700; }
@media (max-width: 720px) {
  .nmtg-so-overlay { align-items: flex-start; padding: 10px !important; }
  .nmtg-so-modal { width: 100% !important; padding: 17px 14px !important; margin: 0 auto; }
  .nmtg-so-modal-main { grid-template-columns: 1fr; }
  .nmtg-so-option-list { max-height: 200px; }
}
@media (max-width: 410px) {
  .nmtg-so-modal .nmtg-so-modal-fields { grid-template-columns: 1fr; }
  .nmtg-so-modal .nmtg-so-modal-fields > * { grid-column: 1 / -1; }
}

/* NMTG_DP_FREEZE_FILTERED_RATE_V2 */

.nmtg-dp-freeze-picker {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 7px 11px;
    border: 1px solid #d8e3ef;
    border-radius: 8px;
    background: #fff;
    color: #315779;
    font-size: 12px;
    font-weight: 700;
    white-space: nowrap;
}

.nmtg-dp-freeze-picker select {
    min-width: 46px;
    padding: 2px;
    background: #f1f6fc;
    border: 0;
    border-radius: 5px;
    color: #11589f;
    cursor: pointer;
}

.dispatch-v2-table thead th.nmtg-dp-frozen {
    background: #eaf3ff !important;
    z-index: 15 !important;
}

.dispatch-v2-table tbody td.nmtg-dp-frozen {
    background: #fff;
    z-index: 6 !important;
    border-right: 1px solid #d8e3ef;
}

.dispatch-v2-table tbody tr.nmtg-due-soft td.nmtg-dp-frozen {
    background: #fff7cc !important;
}

.dispatch-v2-table tbody tr.nmtg-due-warn td.nmtg-dp-frozen {
    background: #ffdfa8 !important;
}

.dispatch-v2-table tbody tr.nmtg-due-hot td.nmtg-dp-frozen {
    background: #ffc9c4 !important;
}

.dispatch-v2-table tfoot.nmtg-dp-rate-total-footer td {
    position: sticky;
    bottom: 0;
    background: #eaf3ff !important;
    border-top: 2px solid #8ebcec;
    color: #164b82;
    padding: 13px 10px;
    font-size: 12px;
    font-weight: 750;
    white-space: nowrap;
    z-index: 18;
}

.dispatch-v2-table tfoot.nmtg-dp-rate-total-footer td.nmtg-dp-frozen {
    z-index: 20 !important;
}

.dispatch-v2-table tfoot.nmtg-dp-rate-total-footer strong {
    color: #084a98;
    font-size: 14px;
    font-weight: 800;
}

/* NMTG_DISPATCH_INDIVIDUAL_COLUMN_LOCK_V3 */

/* Deliberate two-row toolbar instead of crowded wrapping. */
.dispatch-v2-toolbar {
    display: flex !important;
    flex-direction: column !important;
    align-items: stretch !important;
    gap: 10px !important;
    padding: 12px 14px !important;
}

.dispatch-v2-toolbar .dvv-search-wrap {
    width: 100% !important;
    max-width: 480px !important;
    flex: none !important;
    min-width: 0 !important;
    box-sizing: border-box;
}

.dispatch-v2-toolbar .dvv-toolbar-actions {
    display: flex !important;
    flex-direction: row !important;
    flex-wrap: nowrap !important;
    align-items: center !important;
    justify-content: flex-start !important;
    gap: 7px !important;
    min-width: 0 !important;
    width: 100% !important;
    overflow-x: auto !important;
    padding: 1px 0 5px !important;
    scrollbar-width: thin;
}

.dispatch-v2-toolbar .dvv-toolbar-actions > * {
    flex: 0 0 auto !important;
    margin-top: 0 !important;
    margin-bottom: 0 !important;
}

.dispatch-v2-toolbar .period-select {
    flex-shrink: 0 !important;
    white-space: nowrap;
}

.dispatch-v2-toolbar .period-select button {
    padding: 7px 9px !important;
}

.dispatch-v2-toolbar .dispatch-date {
    white-space: nowrap;
}

/* Lock button inside individual column headers. */
.dispatch-v2-table .nmtg-dp-column-lock {
    display: inline-flex;
    justify-content: center;
    align-items: center;
    width: 21px;
    height: 22px;
    min-width: 21px;
    padding: 0;
    border: 0;
    border-radius: 5px;
    background: transparent;
    color: #94a3b8;
    cursor: pointer;
}

.dispatch-v2-table .nmtg-dp-column-lock i {
    font-size: 11px;
}

.dispatch-v2-table .nmtg-dp-column-lock:hover {
    background: #dbeafe;
    color: #1d4ed8;
}

.dispatch-v2-table .nmtg-dp-column-lock.is-locked {
    background: #dbeafe;
    color: #1459c2;
}

.dispatch-v2-table thead th.nmtg-dp-frozen {
    position: sticky !important;
    background: #eaf3ff !important;
    z-index: 15 !important;
    box-shadow: 1px 0 0 #c7d8eb;
}

.dispatch-v2-table tbody td.nmtg-dp-frozen {
    position: sticky !important;
    z-index: 6 !important;
    box-shadow: 1px 0 0 #d5e1ef;
}

.dispatch-v2-table tfoot.nmtg-dp-rate-total-footer td.nmtg-dp-frozen {
    z-index: 21 !important;
}

@media (max-width: 700px) {
    .dispatch-v2-toolbar {
        padding: 10px !important;
    }

    .dispatch-v2-toolbar .dvv-search-wrap {
        max-width: none !important;
    }
}

/* NMTG_DISPATCH_SO_AMOUNT_DEV_V1 */
.nmtg-so-amount-value {
    color: #174b81;
    font-weight: 750;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
}
</style>

<style>
/* NMTG_DD_SINGLE_PICKER_STACK_V2 */
.nmtg-pd-calendar-panel {
  z-index: 2147483000 !important;
}
</style>




<style>
.nmtg-inline-billing-terms {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: nowrap;
  white-space: nowrap;
}
.nmtg-billing-chip {
  font: 600 12px "IBM Plex Sans", sans-serif;
  padding: 5px 8px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #475569;
  border-radius: 6px;
  cursor: pointer;
}
.nmtg-billing-chip.is-selected {
  background: #dbeafe;
  border-color: #2563eb;
  color: #1d4ed8;
}
.nmtg-billing-chip:hover:not(:disabled) {
  border-color: #2563eb;
}
.nmtg-billing-chip:disabled {
  opacity: .55;
  cursor: wait;
}
.nmtg-billing-readonly {
  font-weight: 650;
  color: #334155;
}
</style>

<style scoped>
.dispatch-v2-scroll :is(th, td).dispatch-assignment-action-cell {
  position: sticky;
  right: 0;
  z-index: 4;
  width: 86px;
  min-width: 86px;
  max-width: 86px;
  text-align: center;
  box-sizing: border-box;
  padding-inline: 4px;
  background: var(--dvv-surface, var(--p-content-background));
  border-left: 1px solid var(--dvv-border, var(--p-content-border-color));
}
.dispatch-v2-scroll th.dispatch-assignment-action-cell {
  z-index: 18;
  background: var(--dvv-head, var(--dvv-surface, var(--p-content-background)));
}
.dispatch-assignment-table :deep(.nmtg-native-arrow.nmtg-native-right) { right: 92px; }
</style>
