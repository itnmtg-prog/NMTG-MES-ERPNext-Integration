<script setup>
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
import FGDepartmentJourney from './components/FGDepartmentJourney.vue';
import './fg-journey-polish.css';
const tab = ref('production');
const period = ref('daily');
const selectedDate = ref(new Date().toLocaleDateString('en-CA'));
const search = ref('');
const rows = ref([]);
const loading = ref(false);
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
const journeySearchLoading = ref(false);
const journeySearchError = ref('');
const journeySearchOpen = ref(false);
// NMTG_FG_SEARCH_KEYBOARD_WO_V1
const journeySearchActiveIndex = ref(-1);
let journeySearchSequence = 0;
let journeySearchTimer = null;

async function searchFgJourney() {
  const query = String(journeySearch.value || '').trim();
  const requestId = ++journeySearchSequence;

  if (query.length < 2) {
    journeySearchResults.value = [];
    journeySearchOpen.value = false;
    journeySearchError.value = '';
    return;
  }

  journeySearchLoading.value = true;
  journeySearchError.value = '';
  journeySearchOpen.value = true;

  try {
    const params = new URLSearchParams({ q: query });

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

    journeySearchActiveIndex.value = -1;

    const normalizedQuery = query.toUpperCase();
    const exactWoMatches = journeySearchResults.value.filter(
      record => String(record.work_order_no || '').trim()
        .toUpperCase() === normalizedQuery
    );

    // Directly open only a uniquely matching full WO.
    if (exactWoMatches.length === 1) {
      selectJourneySearchResult(exactWoMatches[0]);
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

    const count = journeySearchResults.value.length;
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

  const results = journeySearchResults.value;
  if (!results.length) return;

  const exactWoMatches = results.filter(
    record => String(record.work_order_no || '').trim()
      .toUpperCase() === query.toUpperCase()
  );

  if (exactWoMatches.length === 1) {
    selectJourneySearchResult(exactWoMatches[0]);
    return;
  }

  const index = journeySearchActiveIndex.value >= 0
    ? journeySearchActiveIndex.value
    : 0;

  selectJourneySearchResult(results[index]);
}
function selectJourneySearchResult(record) {
  if (!record || !record.item_id) return;

  ++journeySearchSequence;
  clearTimeout(journeySearchTimer);

  journeySearchOpen.value = false;
  journeySearchResults.value = [];
  journeySearchLoading.value = false;
  journeySearchActiveIndex.value = -1;

  journeyInputId.value = String(record.item_id);

  journeySearch.value = [
    record.assembly_name,
    record.so_no,
    record.work_order_no
  ].filter(Boolean).join(' | ');

  loadFgJourney();
}

const journeyFg = ref(null);
const journeyData = ref(null);
const journeyLoading = ref(false);
const journeyError = ref('');
let journeyRequestId = 0;

// NMTG_FG_LIVE_SYNC_V1
async function loadFgJourney() {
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
      '/api/dispatch-planning/fg-journey/' +
        encodeURIComponent(itemId),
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

    journeyFg.value = result.fg;
    journeyData.value = result.journey;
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
const editingProductionDate = ref(null);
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
  productionDateDraft.value = row.production_date || row.delivery_date || '';
  productionDateRemarkDraft.value = '';
  error.value = '';
}

function cancelProductionDateEdit() {
  if (productionDateSaving.value) return;
  editingProductionDate.value = null;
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
    productionDateRemarkDraft.value = '';
    row.production_date_remark = data.production_date_remark || '';
    notice.value = 'Production Date saved successfully';
  } catch (e) {
    error.value = 'Production Date save failed: ' + e.message;
  } finally {
    productionDateSaving.value = false;
  }
}
// NMTG_DELIVERY_DATE_UI_V1
const editingDeliveryDate = ref(null);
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
  deliveryDateDraft.value = String(row.delivery_date || '').slice(0, 10);
  deliveryDateRemarkDraft.value = '';
}

function cancelDeliveryDateEdit() {
  if (deliveryDateSaving.value) return;
  editingDeliveryDate.value = null;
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
    deliveryDateRemarkDraft.value = '';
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

function stageQtyFor(row, key) {
  const stage = STAGE_QTY_KEYS[key];
  if (!stage) return null;
  const block = row && row.stage_qty ? row.stage_qty[stage] : null;
  if (!block) return null;
  const actual = block.actual;
  const total = block.total;
  if (actual === null || actual === undefined) return null;
  if (total === null || total === undefined) return null;
  return {
    done: Number(actual),
    remaining: Math.max(0, Number(total) - Number(actual)),
    total: Number(total)
  };
}

// Stages whose status is the quantity itself, no dropdown.
function qtyOnlyStage(key) {
  return (
    key === 'ppc_note' || key === 'quality_note'
    || key === 'assembly_note' || key === 'packaging_note'
  );
}

const selectedAssemblyRow = ref(null);
let drawerRequest = 0;

// NMTG_FG_TRACEABILITY_UI_V1
const fgTraceLoading = ref(false);
const fgTraceError = ref('');
const fgTraceData = ref(null);

// NMTG_FG_OPERATION_ACTIONS_V2
const fgTraceBusy = ref(false);
const fgTraceActionError = ref('');

// NMTG_FG_MOVEMENT_ACTIONS_V1
const fgMovementChoice = ref('');
const fgMovementRemark = ref('');
const fgStoreReceiptRemark = ref('');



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
    const response = await fetch(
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
      }
    );

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw new Error(result.error || 'FG operation failed');
    }

    if (requestId === drawerRequest) {
      await openAssembly(row);
    }
  } catch (error) {
    if (requestId === drawerRequest) {
      fgTraceActionError.value = error.message;
    }
  } finally {
    fgTraceBusy.value = false;
  }
}


function fgMovementRoute() {
  return fgTraceData.value?.movement?.movement_route || 'Undecided';
}

function fgPackagingComplete() {
  return fgOperationStatus('Packaging') === 'Completed';
}

function fgStoreReceived() {
  return Boolean(fgTraceData.value?.movement?.store_received_at);
}

async function submitFgMovement() {
  if (fgTraceBusy.value || !fgTraceData.value) return;
  if (!fgTraceData.value.editable?.movement) return;
  if (!fgPackagingComplete() || fgStoreReceived()) return;

  const route = fgMovementChoice.value;
  const oldRoute = fgMovementRoute();
  const remark = fgMovementRemark.value.trim();

  if (!['Store', 'Direct Dispatch'].includes(route)) {
    fgTraceActionError.value = 'Select a movement destination';
    return;
  }

  if (route === oldRoute) {
    fgTraceActionError.value = 'Selected route is already active';
    return;
  }

  if (oldRoute !== 'Undecided' && !remark) {
    fgTraceActionError.value =
      'Remark is mandatory when changing the movement route';
    return;
  }

  const row = selectedAssemblyRow.value;
  if (!row?.item_id) return;

  const itemId = row.item_id;
  const requestId = drawerRequest;

  if (!window.confirm('Confirm FG movement destination: ' + route + '?')) {
    return;
  }

  fgTraceBusy.value = true;
  fgTraceActionError.value = '';

  try {
    const response = await fetch(
      '/api/dispatch-fg-traceability/movement',
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          item_id: itemId,
          route: route,
          remark: remark
        })
      }
    );

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw new Error(result.error || 'Movement route update failed');
    }

    if (
      requestId === drawerRequest &&
      selectedAssemblyRow.value?.item_id === itemId
    ) {
      await openAssembly(row);
    }
  } catch (error) {
    if (requestId === drawerRequest) {
      fgTraceActionError.value =
        error.message || 'Unable to update movement route';
    }
  } finally {
    fgTraceBusy.value = false;
  }
}

async function submitFgStoreReceipt() {
  if (fgTraceBusy.value || !fgTraceData.value) return;
  if (!fgTraceData.value.editable?.store) return;
  if (!fgPackagingComplete()) return;
  if (fgMovementRoute() !== 'Store' || fgStoreReceived()) return;

  const row = selectedAssemblyRow.value;
  if (!row?.item_id) return;

  const itemId = row.item_id;
  const requestId = drawerRequest;

  if (!window.confirm('Confirm physical receipt of this FG in Store?')) {
    return;
  }

  fgTraceBusy.value = true;
  fgTraceActionError.value = '';

  try {
    const response = await fetch(
      '/api/dispatch-fg-traceability/store-receipt',
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          item_id: itemId,
          remark: fgStoreReceiptRemark.value.trim()
        })
      }
    );

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw new Error(result.error || 'Store receipt confirmation failed');
    }

    if (
      requestId === drawerRequest &&
      selectedAssemblyRow.value?.item_id === itemId
    ) {
      await openAssembly(row);
    }
  } catch (error) {
    if (requestId === drawerRequest) {
      fgTraceActionError.value =
        error.message || 'Unable to confirm Store receipt';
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
      fgMovementChoice.value =
        ['Store', 'Direct Dispatch'].includes(
          json.movement?.movement_route
        )
          ? json.movement.movement_route
          : '';
      fgMovementRemark.value = '';
      fgStoreReceiptRemark.value = '';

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
const columns = [
  ['sr','No.',55], ['so_no','SO No.',140], ['work_order_no','WO No.',145],
  ['customer_name','Customer Name',260], ['assembly_name','Assembly Name',330],
  ['product_size', 'Size', 175],
  ['calculated_fg_qty','Planned FG Qty',150], ['delivery_date','Delivery Date',145],
  ['plan_type','Plan Type',155],
  ['overdue_days','Overdue Days',125],
  ['production_date','Production Date',175],
  ['ppc_note','SFG Production',225], ['quality_note','Quality',225],
  ['assembly_note','Assembly',225], ['packaging_note','Packaging',225],
  ['store_note','Store',225], ['sales_status','Sales',180],
  ['dispatch_note','Dispatch',225], ['last_updated','Last Updated',420]
];
const hidden = ref([]);
const periodColumns = computed(() =>
  columns.filter(c => c[0] !== 'store_note' || period.value !== 'monthly')
);
const activeColumns = computed(() =>
  periodColumns.value.filter(c => !hidden.value.includes(c[0]))
);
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
    plan_type: carried ? 'Carry Forward' : 'Current Plan',
    overdue_days: carried ? overdue : 0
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
const displayRows = computed(() => {
  if (!carryExpanded.value) {
    return currentTableRows.value;
  }

  const result = [];

  const overdueRows = [...carryTableRows.value].sort((a, b) => {
    const dateOrder = String(a.delivery_date || '')
      .localeCompare(String(b.delivery_date || ''));

    if (dateOrder !== 0) return dateOrder;

    return String(a.so_no || '')
      .localeCompare(String(b.so_no || ''), undefined, {numeric:true});
  });

  let previousDate = null;

  for (const row of overdueRows) {
    const deliveryDate = String(row.delivery_date || '').slice(0, 10);

    if (deliveryDate !== previousDate) {
      const groupCount = overdueRows.filter(item =>
        String(item.delivery_date || '').slice(0, 10) === deliveryDate
      ).length;

      result.push({
        __section: 'Delivery Date: ' + formatDispatchDate(deliveryDate)
          + ' | ' + groupCount + ' pending records',
        item_id: '__carry_dd_' + deliveryDate,
        __carryDate: true
      });

      previousDate = deliveryDate;
    }

    result.push(row);
  }

  return result;
});

const oldestCarryDate = computed(() => {
  const dates = carryForwardRows.value
    .map(r => String(r.delivery_date || ''))
    .filter(Boolean)
    .sort();

  return dates.length ? dates[0] : '';
});

const label = computed(() => tab.value === 'production' ? 'In Production' : 'Completed');
// NMTG_DISPATCH_COLUMN_DROPDOWN_FILTER_V1
function columnFilterValue(row, key) {
  if (key === 'sr') return '';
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

const filtered = computed(() => {
  let data = rows.value.filter(r => activeColumns.value.every(([key]) =>
    !filters.value[key] ||
    (Array.isArray(filters.value[key])
      ? filters.value[key].includes(columnFilterValue(r, key))
      : columnFilterValue(r, key) === filters.value[key])
  ));
  if (sortField.value !== 'sr') data = [...data].sort((a,b) => {
    const x=a[sortField.value]??'', y=b[sortField.value]??'';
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
let seq=0;
async function load() {
  const id=++seq; loading.value=true;error.value='';notice.value='';
  const args = new URLSearchParams({tab:tab.value,period:period.value,date:selectedDate.value,search:search.value});
  try {
    const resp=await fetch('/api/dispatch-planning/rows?'+args,{credentials:'same-origin'});
    const type=resp.headers.get('content-type')||'';
    if (!type.includes('application/json')) throw Error('API returned HTML instead of JSON (HTTP '+resp.status+'). Check Flask login/logs.');
    const json=await resp.json();
    if (!resp.ok || !json.success) throw Error(json.error||'Could not load records');
    if(id!==seq)return;
    rows.value=(json.data||[]).map(normalizedCarryRow);
    carryExpanded.value=false;
    permissions.value=json.editable||{};
    productionDateEditable.value=!!json.production_date_editable;
    if(json.truncated)notice.value='Showing first 10,000 records. Narrow your search or date.';
  } catch(e) {if(id===seq){rows.value=[];error.value=e.message;}}
  finally{if(id===seq)loading.value=false;}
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
const salesStatuses = ['Not Done', 'Done'];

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

  const statusField = field.replace('_note', '_status');
  const previousNote = row[field];
  const previousStatus = row[statusField];

  row[field] = note;
  row[statusField] = status;

  await save(row, field);

  if (error.value) {
    row[field] = previousNote;
    row[statusField] = previousStatus;
    return;
  }

  editingApproval.value = '';
}


async function save(row, field) {
  if (field === 'dispatch_note' && Number(row.is_dispatched) === 1) {
    error.value = 'This FG has already been dispatched.';
    return;
  }
  const statusField = field.replace('_note', '_status');
  const status = row[statusField] || 'Pending';
  const note = String(row[field] ?? '').trim();

  if (!permissions.value[field]) {
    error.value = 'Permission denied for this department.';
    return;
  }

  if (!departmentActions.includes(status)) {
    error.value = 'Please select a valid department action.';
    return;
  }

  if ((status === 'Pending' || status === 'On Hold' || status === 'Rejected') && !note) {
    error.value = 'Please enter a reason for ' + status + '.';
    return;
  }

  const k = row.item_id + '_' + field;
  if (saving.value[k]) return;

  saving.value[k] = true;
  error.value = '';
  notice.value = '';

  try {
    const resp = await fetch('/api/dispatch-planning/approval', {
      method: 'POST',
      credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
          period: period.value,
        item_id: row.item_id,
        field: field,
        value: note,
        status: status
      })
    });

    const type = resp.headers.get('content-type') || '';
    if (!type.includes('application/json')) {
      throw Error('Server returned HTML instead of JSON');
    }

    const json = await resp.json();

    if (!resp.ok || !json.success) {
      throw Error(json.error || 'Save failed');
    }

    row[field] = json.value;
    row[statusField] = json.status || status;
    const department = field.replace('_note', '');
    row[department + '_updated_by'] = json.updated_by || '';
    row[department + '_updated_at'] = json.updated_at || '';

    notice.value = field.replace('_note', '').toUpperCase()
      + ' action saved: ' + row[statusField];

  } catch (e) {
    error.value = 'Save failed: ' + e.message;
  } finally {
    saving.value[k] = false;
  }
}

async function saveSales(row, status) {
  if (!permissions.value.sales_status || !salesStatuses.includes(status)) {
    return;
  }

  const key = row.item_id + '_sales_status';
  if (saving.value[key]) return;

  const previous = row.sales_status || 'Not Done';
  row.sales_status = status;
  saving.value[key] = true;
  error.value = '';
  notice.value = '';

  try {
    const response = await fetch('/api/dispatch-planning/sales', {
      method: 'POST',
      credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({item_id: row.item_id, status})
    });
    const data = await response.json();

    if (!response.ok || !data.success) {
      throw new Error(data.error || 'Sales status save failed');
    }

    row.sales_status = data.status;
    row.sales_updated_by = data.updated_by || '';
    row.sales_updated_at = data.updated_at || '';
    notice.value = 'SALES status saved: ' + data.status;
  } catch (e) {
    row.sales_status = previous;
    error.value = 'Sales status save failed: ' + e.message;
  } finally {
    saving.value[key] = false;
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
    const response = await fetch('/api/dispatch-planning/mark-dispatched', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        item_id: row.item_id,
        actual_dispatch_date: actualDispatchDate.value
      })
    });

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw new Error(data.error || 'Dispatch confirmation failed');
    }

    dispatchConfirmOpen.value = false;

    row.is_dispatched = true;
    row.actual_dispatch_date = data.actual_dispatch_date;
    row.dispatched_by = data.dispatched_by;

    if (drawerData.value) {
      drawerData.value.actual_dispatch = data;
    }

    if (window.ERP && typeof window.ERP.toast === 'function') {
      window.ERP.toast('Actual material dispatch confirmed.', 'success');
    }

  } catch (err) {
    drawerError.value = err.message;
    dispatchConfirmOpen.value = false;
  } finally {
    actualDispatchSaving.value = false;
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
    }
  } catch (e) {
    if (requestId === drawerRequest) drawerError.value = e.message;
  } finally {
    if (requestId === drawerRequest) drawerLoading.value = false;
  }
}

function closeAssembly() {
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
 const quote=v=>'"'+String(v??'').replaceAll('"','""')+'"';
 const lines=[activeColumns.value.map(c=>quote(c[1])).join(',')];
 filtered.value.forEach((r,i)=>lines.push(keys.map(k=>quote(k==='sr'?i+1:(k==='delivery_date'||k==='production_date')?formatDispatchDate(r[k]):r[k])).join(',')));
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
    await load();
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
   <header v-if="!fgJourneyPreview" class="dvv-header">
   <div>
    <div class="dvv-breadcrumb">Planning <i class="pi pi-angle-right"></i> Dispatch Planning</div>
    <div class="dvv-title-row"><h1>Dispatch Planning</h1><Tag value="Vue Module" severity="info" rounded /></div>
    <p>Delivery schedule, production status and cross-team approvals.</p>
   </div>
   <div class="dvv-header-actions">
    <Button label="JMS Home" icon="pi pi-arrow-left" severity="secondary" outlined size="small" @click="goHome" />
    <Button label="Refresh" icon="pi pi-refresh" severity="secondary" outlined size="small" :loading="loading" @click="load" />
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
            @focus="journeySearchOpen = journeySearchResults.length > 0"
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
            v-else-if="!journeySearchResults.length"
            class="nmtg-fgj-search-message"
          >
            No matching FG records found.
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
        v-else-if="journeyFg && journeyData"
        :fg="journeyFg"
        :journey="journeyData"
        :loading="journeyLoading"
        @refresh="loadFgJourney"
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
   <nav class="dvv-tabs dispatch-main-tabs">
   <button type="button" :class="{active:tab==='production'}" @click="tab='production'"><i class="pi pi-cog"></i> In Production</button>
   <button type="button" :class="{active:tab==='completed'}" @click="tab='completed'"><i class="pi pi-check-circle"></i> Completed</button>
  </nav>
  <section class="dvv-toolbar dispatch-v2-toolbar">
   <div class="dvv-search-wrap"><i class="pi pi-search"></i><InputText v-model="search" class="dvv-search" placeholder="Search SO, WO, customer, assembly..." @keyup.enter="load" /><button v-if="search" class="dvv-clear-search" @click="search='';load()" title="Clear search"><i class="pi pi-times"></i></button></div>
   <div class="dvv-toolbar-actions">
    <div class="period-select"><button v-for="p in ['daily','weekly','monthly']" :key="p" :class="{active:period===p}" @click="period=p">
      <i
        :class="{
          'pi pi-calendar': p==='daily',
          'pi pi-calendar-plus': p==='weekly',
          'pi pi-calendar-clock': p==='monthly',
          'pi pi-history': p==='overdue'
        }"
        aria-hidden="true"
        style="margin-right:5px;font-size:12px"
      ></i>
      {{ p==='overdue'
        ? 'Carry Fwd'
        : p[0].toUpperCase()+p.slice(1)
      }}
    </button></div>
    <label class="dispatch-date"><!-- NMTG_DISPATCH_CARRY_FORWARD_V2 -->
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
    <Button label="Search" icon="pi pi-search" size="small" @click="load" />
    <Button label="Clear" icon="pi pi-filter-slash" severity="secondary" outlined size="small" @click="clearFilters" />
    <div class="columns-wrap"><Button label="Columns" icon="pi pi-table" severity="secondary" outlined size="small" @click="visibleCols=!visibleCols" /><div v-if="visibleCols" class="columns-menu"><label v-for="c in periodColumns" :key="c[0]"><input type="checkbox" :checked="!hidden.includes(c[0])" @change="hidden=$event.target.checked?hidden.filter(k=>k!==c[0]):[...hidden,c[0]]" /> {{c[1]}}</label></div></div>
    <Button label="Export CSV" icon="pi pi-download" severity="secondary" outlined size="small" @click="exportCsv" />
   </div>
  </section>
  
  
  <!-- NMTG_DISPATCH_COMBINED_CARRY_V3 -->
  <section
    v-if="!loading"
    class="nmtg-carry-summary"
    aria-label="Dispatch planning carry-forward summary"
  >
    <div class="nmtg-carry-summary-main">
      <i class="fa fa-exclamation-triangle" aria-hidden="true"></i>
      <div>
        <strong>Pending Carry Forward</strong>
        <span>
          Previous delivery dates awaiting actual dispatch
        </span>
      </div>
    </div>

    <div class="nmtg-carry-summary-stats">
      <div>
        <strong>{{ carryForwardRows.length }}</strong>
        <span>Carry Forward</span>
      </div>
      <div>
        <strong>{{ currentPlanRows.length }}</strong>
        <span>Current Plan</span>
      </div>
      <div>
        <strong>{{ oldestCarryDate
          ? formatDispatchDate(oldestCarryDate)
          : '-' }}</strong>
        <span>Oldest Pending DD</span>
      </div>
    </div>
  
    <button
      type="button"
      class="nmtg-carry-view-button"
      :aria-expanded="carryExpanded"
      @click="carryExpanded = !carryExpanded"
    >
      <i
        :class="carryExpanded
          ? 'fa fa-chevron-up'
          : 'fa fa-chevron-down'"
        aria-hidden="true"
      ></i>
      {{ carryExpanded ? 'Back to Current Plan' : 'View Carry Forward' }}
    </button>
</section>

  <section class="dvv-table-card">
   <div class="dvv-table-info"><div><strong>
      {{ carryExpanded
        ? 'Carry Forward Records - Grouped by Delivery Date'
        : label + ' - Current Plan Records'
      }}
    </strong><span>{{(carryExpanded ? carryTableRows.length : currentTableRows.length).toLocaleString('en-IN')}} records</span></div><div class="dvv-table-info-right"><!-- NMTG_FG_STAGE_QTY_LEGEND_V1 --><span style="display:inline-flex;align-items:center;gap:5px"><span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:#15803d"></span>Completed and moved on<span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:#b4232a;margin-left:12px"></span>Remaining at stage</span><span>{{activeColumns.length}} columns visible</span><span>Click headers to sort; use column filters</span></div></div>
   <div class="dvv-table-scroll dispatch-v2-scroll"><table class="dvv-table dispatch-v2-table">
    <thead>
  <tr>
    <th
      v-for="[key,title,width] in activeColumns"
      :key="key"
      :style="{width:width+'px',minWidth:width+'px'}"
      class="nmtg-header-filter-th"
    >
      <div class="dvv-th-inner nmtg-header-filter-inner">
        <button
          type="button"
          class="dvv-th-sort"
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
          class="nmtg-header-filter-button"
          :class="{active:!!filters[key]}"
          :title="'Filter ' + title"
          :aria-label="'Filter ' + title"
          @click.stop="toggleHeaderFilter(key,$event)"
        >
          <i class="fa fa-filter" aria-hidden="true"></i>
        </button>
      </div>

      <Teleport to="body">
        <template v-if="key!=='sr' && openHeaderFilter===key">
          <div
            class="nmtg-filter-v3-backdrop"
            @click="closeHeaderFilter"
          ></div>

          <div
            class="nmtg-filter-v3-popup nmtg-filter-v41-popup"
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
  </tr>
</thead>
    <tbody><tr v-if="loading"><td :colspan="activeColumns.length" class="dispatch-empty">Loading records...</td></tr>
    <tr v-else-if="(carryExpanded ? carryTableRows.length===0 : currentTableRows.length===0)"><td :colspan="activeColumns.length" class="dispatch-empty">{{ period==='overdue'
      ? 'No overdue undispatched records found for this selection.'
      : 'No matching records for this delivery period. Try another date or planning period.'
    }}</td></tr>
    <template
      v-for="(row,i) in (loading?[]:displayRows)"
      :key="row.item_id"
    >
      <tr
        v-if="row.__section"
        class="nmtg-carry-group-row"
        :class="'nmtg-carry-group-overdue'"
      >
        <td :colspan="activeColumns.length" class="nmtg-carry-dd-cell"><div class="nmtg-carry-dd-inner">
          <i
            :class="'fa fa-calendar'"
            aria-hidden="true"
          ></i>
          {{ row.__section }}
          
        </div></td>
      </tr>
      <tr
        v-else
        class="dispatch-clickable-row"
        :class="{
          'nmtg-carry-overdue-record':row.plan_type==='Carry Forward'
        }"
        @click="openAssembly(row)"
      ><td v-for="[key] in activeColumns" :key="key" :class="{'dispatch-number':key==='calculated_fg_qty'}">
      <template v-if="key==='sr'">{{i+1}}</template>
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
</template>
      <template v-else-if="key==='production_date'">
  <!-- NMTG_PRODUCTION_POPUP_V2 -->
  <div class="nmtg-pd-compact-cell" @click.stop>
    <span>{{ formatDispatchDate(row.production_date || row.delivery_date) }}</span>
<button
      v-if="productionDateEditable"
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
<template v-else-if="key==='delivery_date'">
  <!-- NMTG_DELIVERY_DATE_UI_V1 -->
  <div class="nmtg-pd-compact-cell" @click.stop>
    <span>{{ formatDispatchDate(row.delivery_date) }}</span>
    <button
      v-if="permissions['dispatch_note']"
      type="button"
      class="nmtg-pd-calendar-button"
      title="Edit Delivery Date"
      aria-label="Edit Delivery Date"
      @click.stop="beginDeliveryDateEdit(row)"
    >
      <i class="pi pi-calendar" aria-hidden="true"></i>
    </button>
    <button
      v-if="String(row.delivery_date_remark || '').trim()"
      type="button"
      class="nmtg-pd-remark-button"
      title="View Delivery Date Remark"
      aria-label="Delivery Date Remark"
      @click.stop="showProductionRemark(row, $event, 'delivery')"
    >
      <i class="fa fa-commenting-o" aria-hidden="true"></i>
    </button>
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
    @click.stop
    :style="qtyOnlyStage(key)
      ? 'display:flex;flex-direction:row;align-items:center;justify-content:center;gap:10px;white-space:nowrap'
      : ''"
  >
    <span
      v-if="stageQtyFor(row, key)"
      style="font-size:15px;font-weight:800;line-height:1.4;white-space:nowrap"
    ><span style="color:#15803d">{{ stageQtyFor(row, key).done }}</span><span style="color:#9aa7b4;margin:0 4px">/</span><span :style="{ color: stageQtyFor(row, key).remaining > 0 ? '#b4232a' : '#9aa7b4' }">{{ stageQtyFor(row, key).remaining }}</span></span>
    <Select
      v-if="!qtyOnlyStage(key)"
      :key="row.item_id + '_' + key + '_' + approvalSelectVersion"
      :modelValue="approvalStatus(row,key)"
      :options="departmentActions"
      :disabled="!permissions[key] || (key==='dispatch_note' && Number(row.is_dispatched)===1) || (key==='store_note' && period!=='daily') || !!saving[row.item_id+'_'+key]"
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
      style="flex:0 0 34px;width:34px;height:35px;display:inline-flex;align-items:center;justify-content:center;border:1px solid #d8e1eb;border-radius:7px;background:#fff;color:#94a3b8;cursor:pointer"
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
<template v-else-if="key === 'sales_status'">
  <div class="nmtg-approval-cell nmtg-approval-select-v2" @click.stop>
    <Select
      :modelValue="row.sales_status || 'Not Done'"
      :options="salesStatuses"
      :disabled="!permissions.sales_status || !!saving[row.item_id+'_sales_status']"
      appendTo="body"
      :showClear="false"
      class="nmtg-approval-prime-select"
      :class="approvalStatusClass(row.sales_status || 'Not Done')"
      aria-label="Select Sales billing status"
      @update:modelValue="saveSales(row,$event)"
      @click.stop
    >
      <template #value="{ value }">
        <span class="nmtg-approval-status-with-icon">
          <i
            :class="value === 'Done' ? 'pi pi-check-circle' : 'pi pi-clock'"
            aria-hidden="true"
          ></i>
          <span>{{ value || 'Not Done' }}</span>
        </span>
      </template>
      <template #option="{ option }">
        <span class="nmtg-approval-status-with-icon">
          <i
            :class="option === 'Done' ? 'pi pi-check-circle' : 'pi pi-clock'"
            aria-hidden="true"
          ></i>
          <span>{{ option }}</span>
        </span>
      </template>
    </Select>
  </div>
</template>
<template v-else>{{key === 'delivery_date' ? formatDispatchDate(row[key]) : (row[key] ?? '-')}}</template>
    </td></tr></template></tbody>
   </table></div>
  </section>
   </template>
 </main>

 <div v-if="drawerOpen" class="dispatch-drawer-overlay" @click.self="closeAssembly">
  <aside class="dispatch-detail-drawer" role="dialog" aria-modal="true" aria-label="Assembly Details">
   <header class="dispatch-drawer-header">
    <div>
     <div class="dispatch-drawer-kicker">DISPATCH PLANNING</div>
     <h2>Assembly Details</h2>
    </div>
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
            appendTo="self"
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
              !rows.some(r => r.item_id === editingDeliveryDate) ||
              !deliveryDateRemarkDraft.trim()"
            @click="saveDeliveryDate(
              rows.find(r => r.item_id === editingDeliveryDate)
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
            appendTo="self"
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
                rows.find(r => r.item_id === editingProductionDate)
                  ?.production_date ||
                rows.find(r => r.item_id === editingProductionDate)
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
              !rows.some(r => r.item_id === editingProductionDate) ||
              (
                productionDateDraft !== String(
                  rows.find(r => r.item_id === editingProductionDate)
                    ?.production_date ||
                  rows.find(r => r.item_id === editingProductionDate)
                    ?.delivery_date || ''
                ).slice(0,10)
                && !productionDateRemarkDraft.trim()
              )"
            @click="saveProductionDate(
              rows.find(r => r.item_id === editingProductionDate)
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
.nmtg-approval-remark-view:hover {
  border-color: #60a5fa !important;
  background: #eff6ff !important;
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

.nmtg-approval-cell {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 34px;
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
</style>
