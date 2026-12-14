<script setup>
import { computed, ref, watch, nextTick } from 'vue';
import DatePicker from 'primevue/datepicker';
import AutoComplete from 'primevue/autocomplete';
import FGStageRevert from './FGStageRevert.vue';

// NMTG_FG_DEPARTMENT_JOURNEY_V1
// Display-only FG department journey.
// No API calls, database writes or approval actions.

const props = defineProps({
  fg: { type: Object, default: () => ({}) },
  journey: { type: Object, default: () => ({}) },
  loading: { type: Boolean, default: false },
  refreshJourney: { type: Function, default: null },
  localTraceability: { type: Boolean, default: false },
  sourceOnly: { type: Boolean, default: false },
  sourceRecord: { type: Object, default: () => ({}) },
  sourceComponents: { type: Array, default: () => [] },
  importedSo: { type: Object, default: null },
  showImportedRate: { type: Boolean, default: false }
});

const emit = defineEmits(['back', 'select-department', 'refresh', 'source-stage', 'source-saved']);
const selectedDepartment = ref('ppc');
const sourceRef = computed(() => props.fg.source_ref || '');
const sourceApi = computed(() => sourceRef.value
  ? '/api/dispatch-planning/traceability/imports/' + sourceRef.value : '');
const sourceOptions = computed(() => props.journey.imported_options || {});
const hasImportWorkflow = computed(() => Boolean(sourceRef.value));
const nativeAssemblyMissing = computed(() => props.localTraceability && props.fg.item_id &&
  !String(props.fg.assembly_name || '').trim());
const unlinkedImportedSo = computed(() => Boolean(props.importedSo && !props.fg.item_id && !sourceRef.value));

const departmentDefinitions = [
  { key: 'ppc', title: 'SFG Production', subtitle: 'Planning Approval' },
  { key: 'quality', title: 'Quality', subtitle: 'Quality Clearance' },
  { key: 'assembly', title: 'Assembly', subtitle: 'FG Assembly' },
  { key: 'assembly_qc', title: 'Quality Check 2', subtitle: 'Post-Assembly Inspection' },
  { key: 'packaging', title: 'Box Packing', subtitle: 'Packing Operation' },
  { key: 'wooden_packing', title: 'Wooden Packing', subtitle: 'Clutch Packing Route' },
  { key: 'store', title: 'Store', subtitle: 'FG Receipt' },
  { key: 'dispatch', title: 'Dispatch', subtitle: 'Actual Dispatch' }
];

// NMTG_DEV09G1_DYNAMIC_PRODUCT_TIMELINE_V1
// Display backend routes; never grant approval permissions.
const isClutchFg = computed(() =>
  props.journey.product_flow?.product_family === 'Clutch'
);

const visibleDepartmentDefinitions = computed(() => {
  const ordered = props.journey.product_flow?.ordered_stages;

  const known = Object.fromEntries(departmentDefinitions.map(department => [department.key, department]));
  const stages = Array.isArray(ordered) && ordered.length ? ordered : [
    { key: 'ppc', title: 'Production SFG' },
    { key: 'quality', title: 'Quality Check 1' },
    { key: 'assembly', title: 'Assembly' }
  ];
  return stages.filter(({ key }) => known[key] && (isClutchFg.value || key !== 'packaging'))
    .map(({ key, title }) => ({
      ...known[key],
      title: key === 'assembly' && !isClutchFg.value ? 'Assembly + Box Packing' : title || known[key].title
    }));
});

const routeControls = {
  Store: { label: 'Store', description: 'Transfer to Store for receipt', icon: 'pi pi-home' },
  'Wooden Packing': {
    label: 'Wooden Box Pack', description: 'Transfer for wooden box packing', icon: 'pi pi-box'
  }
};
const routeChoices = computed(() => (props.journey.product_flow?.branch_options || [])
  .filter(value => Object.hasOwn(routeControls, value))
  .map(value => ({
    ...routeControls[value],
    value
  })));

// NMTG_FGPQ10_LEDGER_DISPLAY_STATUS
// Visual status only; no approval or operation DB changes.
function fgPqDisplayStatus(definition) {
  if (sourceRef.value) return null;
  const packingStage = definition.key === 'packaging' ||
    (definition.key === 'assembly' && !isClutchFg.value && !props.fg.source_only);
  const packing = props.journey.departments?.packaging;
  if (packingStage && packing?.operation_status === 'Completed') {
    return { state: packing.state, label: packing.label };
  }

  const pq = props.journey.partial_quantity || {};
  if (pq.active !== true) return null;

  const name = {
    assembly: 'Assembly',
    packaging: 'Packaging'
  }[definition.key];

  if (!name) return null;

  const stage = (pq.stages || []).find(
    row => row.department === name
  );
  if (!stage) return null;

  const available = Number(stage.available || 0);
  const moved = Number(stage.moved_out || 0);
  const held = Number(stage.hold || 0);
  const rejected = Number(stage.rejected || 0);

  const planned = Number(props.fg.calculated_fg_qty);

  if (
    ![available, moved, held, rejected].every(
      n => Number.isSafeInteger(n) && n >= 0
    )
  ) return null;

  if (available > 0) {
    return { state: 'progress', label: 'In Progress' };
  }

  if (
    available === 0 &&
    moved > 0 &&
    held === 0 &&
    rejected === 0 &&
    Number.isSafeInteger(planned) &&
    planned > 0 &&
    moved === planned
  ) {
    return { state: 'completed', label: 'Completed' };
  }

  return null;
}

// Read-only quantity from the FG partial ledger.
function fgPendingRouteQty(name) {
  const ledger = props.journey.partial_quantity || {};
  if (ledger.active !== true) return 0;

  const row = (ledger.stages || []).find(
    stage => stage.department === name
  );

  const qty = Number(row?.available ?? 0);

  return Number.isSafeInteger(qty) && qty > 0 ? qty : 0;
}

const departments = computed(() => {
  const supplied = props.journey.departments || {};
  return visibleDepartmentDefinitions.value.map((definition, index) => {
    const record = supplied[definition.key] || {};
    const state = ['completed', 'progress', 'pending', 'blocked',
      'na'].includes(record.state) ? record.state : 'na';
    const combined = definition.key === 'assembly' && !isClutchFg.value && !props.fg.source_only;
    const packing = supplied.packaging || {};
    let pqDisplay = fgPqDisplayStatus(definition);
    if (combined && record.operation_status === 'Completed' &&
        packing.operation_status === 'Completed' && packing.state !== 'blocked') {
      pqDisplay = { state: 'completed', label: 'Done' };
    } else if (combined && (pqDisplay?.state === 'completed' || state === 'completed') &&
        packing.operation_status !== 'Completed') {
      pqDisplay = { state: 'progress', label: 'Box Packing Pending' };
    }
    const displayState = pqDisplay?.state || state;

    const applicable = record.state !== 'skipped';

    return {
      ...definition,
      number: index + 1,
      state: applicable ? displayState : 'skipped',
      label: applicable ? (pqDisplay?.label || record.label || (
        state === 'na' ? 'Not Available' :
        state === 'progress' ? 'In Progress' :
        state === 'completed' ? 'Completed' :
        state === 'blocked' ? 'Blocked' : 'Pending'
      )) : 'Not Applicable',
      updated_at: record.updated_at || '',
      updated_by: record.updated_by || '',
      note: record.note || '',
      details: record.details || '',
      // NMTG_FG_RECORDED_QTY_UI_V1
      operation_qty: record.operation_qty ?? null,
      operation_status: record.operation_status || 'Not Started',
      applicable
    };
  });
});

const timelineDepartments = computed(() => departments.value.map(department => {
  if (department.key !== 'dispatch' || department.state === 'completed') return department;

  return {
    ...department,
    state: 'pending',
    label: props.journey.departments?.sales?.state === 'completed'
      ? 'Awaiting Actual Dispatch'
      : 'Awaiting Billing'
  };
}));

// NMTG_FIRST_OPEN_STAGE_V1
const firstOpenKey = computed(() => {
  const open = departments.value.find(d => {
    const chip = stateChip(d.state);
    return chip !== 'Done' && chip !== 'Not Applicable';
  });
  return open ? open.key : '';
});

// NMTG_FG_PLANNED_ACTUAL_DISPLAY_V1
// NMTG_FGPQ07B_LIVE_QTY_UI
// NMTG_STATE_CHIP_V1
function stateChip(state) {
  if (state === 'completed') return 'Done';
  if (state === 'progress') return 'In Progress';
  if (state === 'blocked') return 'Blocked';
  if (state === 'skipped' || state === 'na') return 'Not Applicable';
  return 'Pending';
}

function stageQuantityText(department) {
  const partial = props.journey.partial_quantity || {};
  const names = {
    assembly: 'Assembly',
    assembly_qc: 'Assembly QC2',
    packaging: 'Packaging',
    wooden_packing: 'Wooden Packing'
  };

  if (partial.active === true) {
    const name = names[department.key];
    const row = (partial.stages || []).find(
      r => r.department === name
    );

    if (row) {
      return 'Available: ' + Number(row.available || 0) + ' Nos.';
    }
  }

  const status = String(
    department.operation_status || 'Not Started'
  );

  if (
    status === 'Completed' ||
    status === 'Approved' ||
    department.state === 'completed'
  ) {
    const qty = department.operation_qty;
    return qty === null || qty === undefined
      ? 'Actual Qty: Not Recorded'
      : 'Actual Qty: ' + qty + ' Nos.';
  }

  const planned = props.fg.calculated_fg_qty;

  if (
    ['OK', 'UPLOADED_SOURCE'].includes(props.fg.fg_qty_status) &&
    planned !== null &&
    planned !== undefined &&
    planned !== ''
  ) {
    return 'Planned Qty: ' + planned + ' Nos.';
  }

  return 'Planned Qty: Verification Required';
}

const completedCount = computed(() =>
  departments.value.filter(d => d.state === 'completed').length
);

const applicableCount = computed(() =>
  departments.value.filter(d => d.applicable).length
);

const progressPercent = computed(() =>
  applicableCount.value
    ? Math.round(completedCount.value * 100 / applicableCount.value)
    : 0
);


// NMTG_FG_CURRENT_STAGE_UI_V1
const currentFgStage = computed(() => {
  const stage = props.journey.current_stage || {};
  return {
    key: String(stage.key || ''),
    label: String(stage.label || 'Stage not available'),
    phase: String(stage.phase || 'waiting')
  };
});

const currentFgStageName = computed(() => {
  const stage = visibleDepartmentDefinitions.value.find(
    d => d.key === currentFgStage.value.key
  );
  return stage ? stage.title : 'Current Stage';
});

const selectedStage = computed(() =>
  departments.value.find(d => d.key === selectedDepartment.value)
  || departments.value[0]
);

// NMTG_PPC_SFG_TRACEABILITY_V1
const ppcSfgLoading = ref(false);
const ppcSfgError = ref('');
const ppcSfgComponents = ref([]);

// NMTG_PPC_JC_LINK_V1
const ppcJcLinkOpen = ref(false);
const ppcJcLinkInput = ref('');
const ppcJcLinkBusy = ref(false);
const ppcJcLinkMessage = ref('');
// NMTG_PPC_INLINE_JC_LINK_V5
const ppcJcLinkIsError = ref(false);
// NMTG_DYNAMIC_BOM_JC_FIELDS_V1
const ppcBomComponents = ref([]);
const ppcBomInputs = ref({});
const ppcBomLoading = ref(false);
const ppcBomError = ref('');
let ppcBomRequestId = 0;

// NMTG_BOM_DEDUPE_V1
let ppcBomLoadedKey = '';
async function loadFgSfgBom() {
  const itemId = Number(props.fg.item_id);
  if (String(itemId) === ppcBomLoadedKey) return;
  ppcBomLoadedKey = String(itemId);
  const requestId = ++ppcBomRequestId;
  ppcBomComponents.value = [];
  ppcBomInputs.value = {};
  ppcBomError.value = '';
  if (!Number.isSafeInteger(itemId) || itemId <= 0) return;
  ppcBomLoading.value = true;
  try {
    const response = await fetch(
      '/api/dispatch-planning/fg-sfg-bom/' + itemId,
      { credentials: 'same-origin', cache: 'no-store' }
    );
    const data = await response.json();
    if (!response.ok || !data.success) {
      throw new Error(data.error || 'Unable to load FG BOM');
    }
    if (requestId !== ppcBomRequestId || Number(props.fg.item_id) !== itemId) return;
    if (props.fg.work_order_no && !props.fg.source_only) {
      if (!fgActionAccess.value.ppc) return;
      const query = new URLSearchParams({ wo: props.fg.work_order_no });
      const candidates = await fetch('/api/dispatch-planning/fg-jc-candidates?' + query,
        { credentials:'same-origin', cache:'no-store' });
      const result = await candidates.json();
      if (requestId !== ppcBomRequestId) return;
      if (!candidates.ok || !result.success || !result.data.some(row => Number(row.item_id) === itemId)) {
        throw new Error(result.error || 'The WO no longer contains this FG candidate.');
      }
    }
    ppcBomComponents.value = Array.isArray(data.components) ? data.components : [];
    ppcBomInputs.value = Object.fromEntries(
      ppcBomComponents.value.map(c => [c.child_code, ''])
    );
  } catch (error) {
    if (requestId === ppcBomRequestId) {
      ppcBomError.value = error.message || 'Unable to load SFG list';
      ppcBomLoadedKey = '';
    }
  } finally {
    if (requestId === ppcBomRequestId) ppcBomLoading.value = false;
  }
}

watch(() => props.fg.item_id, () => {
  ppcJcLinkMessage.value = '';
  ppcJcLinkIsError.value = false;
  void loadFgSfgBom();
}, { immediate: true });

const ppcBomHasInput = computed(() => Object.values(ppcBomInputs.value)
  .some(value => String(value || '').trim()));


function openPpcJcLink() {
  ppcJcLinkMessage.value = '';
  ppcJcLinkOpen.value = true;
}

async function savePpcJcLink() {
  if (ppcJcLinkBusy.value || ppcBomLoading.value || ppcBomError.value) return;
  if (!ppcBomComponents.value.length) return;

  const numbers = [];
  const sfgByJc = {};
  ppcJcLinkMessage.value = '';
  ppcJcLinkIsError.value = false;

  for (const component of ppcBomComponents.value) {
    const childCode = String(component.child_code || '').trim();
    const tokens = String(ppcBomInputs.value[childCode] || '')
      .split(/[\s,;]+/).filter(Boolean);
    for (const number of tokens) {
      if (!/^\d{1,12}$/.test(number)) {
        ppcJcLinkIsError.value = true;
        ppcJcLinkMessage.value = 'Use numeric Job Card numbers for ' + childCode;
        return;
      }
      const normalized = number.replace(/^0+(?=\d)/, '');
      if (sfgByJc[normalized]) {
        ppcJcLinkIsError.value = true;
        ppcJcLinkMessage.value = 'Duplicate JC: ' + number;
        return;
      }
      sfgByJc[normalized] = childCode;
      numbers.push(number);
    }
  }

  if (!numbers.length || numbers.length > 20) {
    ppcJcLinkIsError.value = true;
    ppcJcLinkMessage.value = 'Enter 1–20 Job Card numbers across the SFG fields.';
    return;
  }

  const fgId = Number(props.fg.item_id);
  if (!Number.isSafeInteger(fgId) || fgId <= 0) {
    ppcJcLinkIsError.value = true;
    ppcJcLinkMessage.value = 'Invalid FG record. Refresh the page.';
    return;
  }

  ppcJcLinkBusy.value = true;
  try {
    const response = await fetch('/api/dispatch-planning/fg-jc-link/' + fgId, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_card_numbers: numbers, sfg_by_jc: sfgByJc })
    });
    const data = await response.json();
    if (!response.ok || !data.success) {
      throw new Error(data.error || 'JC validation failed.');
    }
    if (Number(props.fg.item_id) !== fgId) return;
    const linked = Array.isArray(data.linked) ? data.linked.length : 0;
    const already = Array.isArray(data.already_linked) ? data.already_linked.length : 0;
    ppcJcLinkMessage.value = linked + ' linked, ' + already + ' already linked.';
    ppcJcLinkIsError.value = false;
    selectedDepartment.value = 'ppc';
    await loadFgSfgBom();
    await loadPpcSfgTimeline();
  } catch (error) {
    ppcJcLinkIsError.value = true;
    ppcJcLinkMessage.value = error.message || 'Unable to link Job Cards.';
  } finally {
    ppcJcLinkBusy.value = false;
  }
}

watch(() => props.fg.item_id, () => {
  ppcJcLinkIsError.value = false;
});
watch(() => props.fg.item_id, () => {
  ppcJcLinkOpen.value = false;
  ppcJcLinkInput.value = '';
  ppcJcLinkMessage.value = '';
});


// NMTG_PPC_JC_FIND_V1
const jcFindValue = ref('');
const jcFindMessage = ref('');
const jcFindError = ref(false);
const jcFindMatched = ref('');

function normalizePpcJc(value) {
  return String(value ?? '').trim().replace(/^0+(?=\d)/, '');
}

async function findPpcJcByNumber() {
  const raw = String(jcFindValue.value || '').trim();

  jcFindMessage.value = '';
  jcFindError.value = false;
  jcFindMatched.value = '';

  if (!/^\d{1,12}$/.test(raw)) {
    jcFindError.value = true;
    jcFindMessage.value = 'Enter a valid numeric Job Card number.';
    return;
  }

  const wanted = normalizePpcJc(raw);

  for (const group of ppcSfgGroups.value) {
    const index = group.components.findIndex(
      item => normalizePpcJc(item.job_card_no) === wanted
    );

    if (index < 0) continue;

    selectPpcSfg(group.key);

    const component = group.components[index];
    const key = ppcJcKey(component, index);

    expandedPpcJcs.value = {
      ...expandedPpcJcs.value,
      [key]: true
    };

    jcFindMatched.value = key;
    jcFindMessage.value =
      'JC ' + component.job_card_no + ' found in ' + group.code;

    await nextTick();

    const cards = document.querySelectorAll(
      '.nmtg-fgj-right-ppc-drawer [data-ppc-jc-key]'
    );

    const target = Array.from(cards).find(
      el => el.getAttribute('data-ppc-jc-key') === key
    );

    target?.scrollIntoView({
      behavior: 'smooth',
      block: 'center'
    });

    return;
  }

  jcFindError.value = true;
  jcFindMessage.value =
    'This JC is not linked to the selected WO/SFG.';
}

// NMTG_PPC_QUANTITY_UI_V1
function ppcQtyValue(value) {
  if (value === null || value === undefined || value === '') {
    return 'Not Recorded';
  }
  return value;
}


// NMTG_PPC_SIDE_DRAWER_V2
const ppcDrawerOpen = ref(false);

// NMTG_PPC_TABBED_MODAL_V2
const activePpcSfg = ref('');

const ppcSfgGroups = computed(() => {
  const groups = new Map();

  for (const component of ppcSfgComponents.value) {
    const code = String(component.child_code || '').trim()
      || 'Unspecified SFG';

    if (!groups.has(code)) {
      groups.set(code, {
        key: code,
        code,
        components: []
      });
    }

    groups.get(code).components.push(component);
  }

  return [...groups.values()];
});

const activePpcSfgComponents = computed(() => {
  const group = ppcSfgGroups.value.find(
    sfg => sfg.key === activePpcSfg.value
  );
  return group ? group.components : [];
});

// NMTG_PPC_TAB_AUTO_EXPAND_AND_COMPACT_FG_V1
function selectPpcSfg(key) {
  const group = ppcSfgGroups.value.find(
    item => item.key === key
  );

  if (!group) return;

  activePpcSfg.value = key;

  const first = group.components[0];

  if (first) {
    const jcKey = ppcJcKey(first, 0);

    expandedPpcJcs.value = {
      ...expandedPpcJcs.value,
      [jcKey]: true
    };
  }
}

// NMTG_FG_PILL_MODAL_V1
const stageModalOpen = ref(false);
const stageFooter = ref(null);

function closeStageModal() {
  if (stageBusy.value || movementBusy.value) return;
  stageModalOpen.value = false;
}

// NMTG_PPC_JC_PILL_SEARCH_V2
// NMTG_PPC_JC_AUTOCOMPLETE_V3

const ppcPillOptions = ref([]);
const ppcPillSuggestions = ref([]);
const ppcPillLoading = ref(false);
const ppcPillError = ref('');
const ppcPillLoadedItemId = ref(null);

let ppcPillRequest = 0;

function filterPpcPillOptions(query) {
  const raw = String(query ?? '').trim();

  const wanted = raw.replace(/^0+(?=\d)/, '');

  ppcPillSuggestions.value = ppcPillOptions.value
    .filter(option => {
      if (!wanted) return true;

      return option.shortNo.includes(wanted) ||
        option.jcNo.includes(raw);
    })
    .slice(0, 100);
}

async function loadPpcPillOptions() {
  const itemId = Number(props.fg.item_id);

  if (!Number.isSafeInteger(itemId) || itemId <= 0) {
    return;
  }

  if (ppcPillLoadedItemId.value === itemId) {
    filterPpcPillOptions(
      typeof jcFindValue.value === 'string'
        ? jcFindValue.value
        : ''
    );
    return;
  }

  if (ppcPillLoading.value) return;

  const requestId = ++ppcPillRequest;

  ppcPillLoading.value = true;
  ppcPillError.value = '';

  try {
    const response = await fetch(
      '/api/dispatch-planning/assembly-details/' +
        encodeURIComponent(itemId),
      {
        credentials: 'same-origin',
        cache: 'no-store'
      }
    );

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw new Error(
        data.error || 'Unable to load linked Job Cards.'
      );
    }

    if (requestId !== ppcPillRequest) return;
    if (Number(props.fg.item_id) !== itemId) return;

    const components = Array.isArray(data.components)
      ? data.components
      : [];

    const sfgIndexes = new Map();
    const seen = new Set();
    const options = [];

    for (const component of components) {
      const code = String(
        component.child_code || 'Unspecified SFG'
      ).trim();

      const jcNo = String(
        component.job_card_no || ''
      ).trim();

      if (!/^\d{1,12}$/.test(jcNo)) continue;

      if (!sfgIndexes.has(code)) {
        sfgIndexes.set(code, sfgIndexes.size + 1);
      }

      const uniqueKey = code + '|' + jcNo;

      if (seen.has(uniqueKey)) continue;
      seen.add(uniqueKey);

      const sfgNumber = sfgIndexes.get(code);
      const shortNo = jcNo.replace(/^0+(?=\d)/, '');

      options.push({
        jcNo,
        shortNo,
        code,
        sfgNumber,
        label: 'JC ' + shortNo + ' · SFG ' + sfgNumber
      });
    }

    ppcPillOptions.value = options;
    ppcPillLoadedItemId.value = itemId;

    filterPpcPillOptions(
      typeof jcFindValue.value === 'string'
        ? jcFindValue.value
        : ''
    );
  } catch (error) {
    if (requestId === ppcPillRequest) {
      ppcPillError.value =
        error.message || 'Unable to load Job Cards.';
    }
  } finally {
    if (requestId === ppcPillRequest) {
      ppcPillLoading.value = false;
    }
  }
}

function completePpcPillSearch(event) {
  filterPpcPillOptions(event?.query || '');
  void loadPpcPillOptions();
}

async function choosePpcPillOption(event) {
  const option = event?.value;

  if (!option || !option.jcNo) return;

  // Display the shortened JC number.
  jcFindValue.value = option.shortNo;

  // Reuse the existing finder, which selects the correct
  // SFG and expands the matching Job Card.
  await findPpcJcFromPill();
}

// Clear stale options when another FG is selected.
watch(
  () => props.fg.item_id,
  () => {
    ++ppcPillRequest;

    ppcPillOptions.value = [];
    ppcPillSuggestions.value = [];
    ppcPillLoadedItemId.value = null;
    ppcPillLoading.value = false;
    ppcPillError.value = '';

    jcFindValue.value = '';
    jcFindMessage.value = '';
    jcFindError.value = false;
    jcFindMatched.value = '';
  }
);
async function findPpcJcFromPill() {
  const raw = String(jcFindValue.value || '').trim();

  jcFindMessage.value = '';
  jcFindError.value = false;
  jcFindMatched.value = '';

  if (!/^\d{1,12}$/.test(raw)) {
    jcFindError.value = true;
    jcFindMessage.value = 'Enter a valid JC number.';
    return;
  }

  const itemId = Number(props.fg.item_id);

  selectedDepartment.value = 'ppc';
  stageModalOpen.value = false;
  ppcDrawerOpen.value = true;

  // Allow the stage watcher to react before the explicit load.
  await nextTick();
  await loadPpcSfgTimeline();

  if (Number(props.fg.item_id) !== itemId) return;

  if (ppcSfgError.value) {
    jcFindError.value = true;
    jcFindMessage.value = ppcSfgError.value;
    ppcDrawerOpen.value = false;
    return;
  }

  await nextTick();
  await findPpcJcByNumber();

  // Keep the pill visible if the JC was not found.
  if (jcFindError.value) {
    ppcDrawerOpen.value = false;
  }
}
function selectFgDepartment(key) {
  // NMTG_SOURCE_FG_PILL_DRAWER_V1
  // Never route uploaded-source actions to normal JC endpoints.
  if (props.fg.source_only === true) {
    selectedDepartment.value = key;
    ppcDrawerOpen.value = false;
    sourceResetNative();
    stageModalOpen.value = true;
    return;
  }

  selectedDepartment.value = key;

  if (key === 'ppc') {
    stageModalOpen.value = false;
    ppcDrawerOpen.value = true;
  } else {
    ppcDrawerOpen.value = false;
    stageModalOpen.value = true;
  }
}

function closePpcDrawer() {
  ppcDrawerOpen.value = false;
}
let ppcSfgRequest = 0;

// NMTG_PPC_SFG_COLLAPSIBLE_V2
const expandedPpcJcs = ref({});

function ppcJcKey(component, index) {
  return String(
    component.component_item_id ||
    component.job_card_no ||
    index
  );
}

function togglePpcJc(key) {
  expandedPpcJcs.value = {
    ...expandedPpcJcs.value,
    [key]: !expandedPpcJcs.value[key]
  };
}

function ppcProcessStatus(process) {
  const status = String(process.status || 'pending').toLowerCase();
  return ['completed', 'current', 'pending'].includes(status)
    ? status : 'pending';
}

function ppcProcessTime(value) {
  if (!value) return '-';
  const text = String(value).replace('T', ' ');
  return text.slice(0, 16);
}

async function loadPpcSfgTimeline() {
  const requestId = ++ppcSfgRequest;
  const itemId = Number(props.fg.item_id);

  ppcSfgComponents.value = [];
  ppcSfgError.value = '';

  if (selectedDepartment.value !== 'ppc') return;
  if (!Number.isSafeInteger(itemId) || itemId <= 0) return;

  ppcSfgLoading.value = true;

  try {
    const response = await fetch(
      '/api/dispatch-planning/assembly-details/' +
        encodeURIComponent(itemId),
      {
        credentials: 'same-origin',
        cache: 'no-store'
      }
    );

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw new Error(
        data.error || 'Unable to load Job Card timeline.'
      );
    }

    if (requestId !== ppcSfgRequest) return;
    if (Number(props.fg.item_id) !== itemId) return;

    ppcSfgComponents.value = Array.isArray(data.components)
      ? data.components
      : [];

    const firstGroup = ppcSfgGroups.value[0];
    activePpcSfg.value = firstGroup ? firstGroup.key : '';

    const first = firstGroup?.components?.[0];
    expandedPpcJcs.value = first
      ? { [ppcJcKey(first, 0)]: true }
      : {};
  } catch (error) {
    if (requestId === ppcSfgRequest) {
      ppcSfgError.value = error.message ||
        'Unable to load Job Card timeline.';
    }
  } finally {
    if (requestId === ppcSfgRequest) {
      ppcSfgLoading.value = false;
    }
  }
}

watch(
  [() => props.fg.item_id, selectedDepartment],
  loadPpcSfgTimeline,
  { immediate: true }
);

// NMTG_DEV09L2_CURRENT_STAGE_AUTO_SELECT_V1
// Select the current unfinished FG stage, not always PPC.
// Manual selections remain available.
const preferredFgStage = computed(() => {
  const applicable = departments.value.filter(
    d => d.applicable !== false
  );

  const currentKey = String(
    props.journey.current_stage?.key || ''
  );

  const current = applicable.find(
    d => d.key === currentKey &&
      !['completed', 'skipped', 'blocked', 'na'].includes(d.state)
  );

  const nextPending = applicable.find(
    d => ['pending', 'progress'].includes(d.state)
  );

  const nextAvailable = applicable.find(
    d => !['completed', 'skipped'].includes(d.state)
  );

  return (
    current?.key ||
    nextPending?.key ||
    nextAvailable?.key ||
    applicable[0]?.key ||
    'ppc'
  );
});

watch(
  [() => props.fg.item_id, preferredFgStage],
  ([itemId, target], previous = []) => {
    const [previousItemId, previousTarget] = previous;

    if (!itemId) return;

    if (itemId !== previousItemId) {
      selectedDepartment.value = target;
      stageModalOpen.value = false;
      ppcDrawerOpen.value = false;
    } else if (target !== previousTarget && !stageModalOpen.value && !ppcDrawerOpen.value) {
      selectedDepartment.value = target;
    }
  },
  { immediate: true }
);


// NMTG_FG_INLINE_OPERATIONS_V1
// NMTG_FG_INLINE_MOVEMENT_STORE_V1
const fgMovementInfo = ref({});

const fgPackagingComplete = computed(() =>
  String(
    props.journey.departments?.packaging?.operation_status || ''
  ) === 'Completed'
);

const fgStoreReceived = computed(() =>
  Boolean(fgMovementInfo.value.store_received_at)
);

// NMTG_STORE_RECEIPT_QTY_V1
const storeReceiptPending = computed(() => {
  if (sourceRef.value) return sourceOptions.value.store || 0;
  if (fgStoreReceived.value) return 0;
  const ledger = props.journey.partial_quantity || {};
  if (ledger.active === true) {
    const stages = ledger.stages || [];
    if (stages.some(stage => stage.department === 'Store Pending')) {
      return fgPendingRouteQty('Store Pending');
    }
    if (stages.length === 2 && stages.some(stage => stage.department === 'Store Received')) {
      return fgPendingRouteQty('Packaging');
    }
    return 0;
  }
  return fgPackagingComplete.value
    ? Number(props.journey.departments?.packaging?.operation_qty || 0)
    : 0;
});
const storeQc2Cleared = computed(() =>
  !isClutchFg.value || ['Approved', 'Completed'].includes(
    String(props.journey.departments?.assembly_qc?.operation_status || '').trim()
  )
);
const storeReceivedQty = computed(() => {
  const received = props.journey.partial_quantity?.stages?.find(row => row.department === 'Store Received');
  if (received) return Number(received.available) + Number(received.moved_out) +
    Number(received.hold) + Number(received.rejected);
  return fgStoreReceived.value ? Number(props.journey.departments?.packaging?.operation_qty || 0) : 0;
});
const storeReceiptUnavailable = computed(() => {
  if (fgAccessLoading.value) return 'Checking Store receipt eligibility...';
  if (!fgActionAccess.value.store) return fgActionError.value || 'Store department permission is required.';
  if (fgStoreReceived.value) return 'Store receipt is already finalized.';
  if (fgAlreadyDispatched.value) return 'FG has already been physically dispatched.';
  if (sourceRef.value) return storeReceiptPending.value > 0 ? '' : 'No quantity is pending for Store receipt.';
  const upstream = props.journey.departments || {};
  if (props.localTraceability ? !productionCanAdvance.value
    : (upstream.ppc?.approval_status !== 'Approved' || upstream.quality?.approval_status !== 'Approved')) {
    return 'SFG Production and QC1 must be Approved before Store receipt. ' +
      'SFG Production: ' + (upstream.ppc?.approval_status || 'Pending') + '. ' +
      'QC1: ' + (upstream.quality?.approval_status || 'Pending') + '.';
  }
  if (['On Hold', 'Rejected'].includes(upstream.store?.approval_status)) {
    return 'The Store decision is ' + upstream.store.approval_status + ' and requires reconciliation.';
  }
  if (!storeQc2Cleared.value) return 'Quality Check 2 approval is required before Store receipt.';
  if (!['Undecided', 'Store'].includes(fgMovementInfo.value.movement_route || 'Undecided')) {
    return 'FG is not assigned to Store.';
  }
  const stages = props.journey.partial_quantity?.stages || [];
  const source = stages.find(row => row.department === 'Store Pending') ||
    stages.find(row => row.department === 'Packaging');
  if (Number(source?.hold) || Number(source?.rejected)) return 'Store hold/rejected quantity requires review.';
  if (storeReceiptPending.value <= 0) return 'No verified quantity is pending for Store receipt.';
  return '';
});

const nativeFgActionAccess = ref({});
const fgActionAccess = computed(() => sourceRef.value
  ? props.journey.importedEditable || {}
  : nativeFgActionAccess.value);
const fgAccessLoading = ref(false);
const fgActionBusy = ref(false);
const fgActionError = ref('');
const fgActionNotice = ref('');
let fgAccessRequest = 0;

const activeOperationDepartment = computed(() => {
  const key = selectedDepartment.value;
  if (key === 'assembly') return 'Assembly';
  if (key === 'packaging') return 'Packaging';
  return '';
});

const activeOperationStatus = computed(() => {
  const name = activeOperationDepartment.value;
  if (!name) return '';
  const key = name.toLowerCase();
  return String(
    props.journey.departments?.[key]?.operation_status
      || 'Not Started'
  );
});

const operationCanEdit = computed(() => {
  const name = activeOperationDepartment.value;
  return Boolean(name && fgActionAccess.value[name]);
});

const nextOperationAction = computed(() => {
  if (!operationCanEdit.value) return '';
  if (activeOperationStatus.value === 'Not Started') return 'Start';
  if (activeOperationStatus.value === 'In Progress') return 'Complete';
  return '';
});

async function loadFgActionAccess() {
  const itemId = Number(props.fg.item_id);
  const requestId = ++fgAccessRequest;

  nativeFgActionAccess.value = {};
  fgMovementInfo.value = {};

  fgActionError.value = '';
  fgActionNotice.value = '';

  // The imported journey already includes the server's current permissions.
  if (sourceRef.value || !Number.isSafeInteger(itemId) || itemId <= 0) {
    fgAccessLoading.value = false;
    return;
  }

  fgAccessLoading.value = true;

  try {
    const response = await fetch(
      '/api/dispatch-fg-traceability/' + encodeURIComponent(itemId),
      {
        method: 'GET',
        credentials: 'same-origin',
        cache: 'no-store'
      }
    );

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw new Error(result.error || 'Unable to verify access.');
    }

    if (requestId !== fgAccessRequest) return;

    nativeFgActionAccess.value = nativeAssemblyMissing.value ? {} : result.editable || {};
    fgMovementInfo.value = result.movement || {};
    if (fgActionAccess.value.ppc) void loadFgSfgBom();

  } catch (err) {
    if (requestId === fgAccessRequest) {
      fgActionError.value =
        err.message || 'Unable to check department permissions.';
    }
  } finally {
    if (requestId === fgAccessRequest) {
      fgAccessLoading.value = false;
    }
  }
}

// NMTG_ACCESS_WATCH_STABLE_V1
watch(
  [() => props.fg.item_id, sourceRef],
  () => {
    loadFgActionAccess();
  },
  { immediate: true }
);



// NMTG_DEV09L1_DISPATCH_ACCESS_REFRESH_V1
// Refresh real backend authorization when Dispatch is selected.
// This does not alter the actual Dispatch safety gates.
watch(
  [
    selectedDepartment,
    () => props.journey?.current_stage?.key
  ],
  ([stage]) => {
    if (stage === 'dispatch') {
      loadFgActionAccess();
    }
  }
);


// NMTG_FG_SALES_DISPATCH_ACTIONS_V1
const fgDispatchDate = ref('');

// NMTG_DEV09L9_UNIFIED_DISPATCH_DATE_V1
// Convert the PrimeVue Date object to the existing ISO date string.

const fgDispatchCalendarValue = computed({
  get() {
    const value = String(fgDispatchDate.value || '');
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);

    if (!match) return null;

    const year = Number(match[1]);
    const month = Number(match[2]);
    const day = Number(match[3]);

    const date = new Date(year, month - 1, day);

    if (
      date.getFullYear() !== year ||
      date.getMonth() !== month - 1 ||
      date.getDate() !== day
    ) {
      return null;
    }

    return date;
  },
  set(value) {
    if (!(value instanceof Date) || Number.isNaN(value.getTime())) {
      return;
    }

    const y = String(value.getFullYear()).padStart(4, '0');
    const m = String(value.getMonth() + 1).padStart(2, '0');
    const d = String(value.getDate()).padStart(2, '0');

    fgDispatchDate.value = y + '-' + m + '-' + d;
  }
});

const fgDispatchMaxDate = computed(() => {
  const parts = fgToday().split('-').map(Number);
  return new Date(parts[0], parts[1] - 1, parts[2]);
});



const fgFinalBusy = ref(false);
const fgFinalError = ref('');
const fgFinalNotice = ref('');

const fgToday = () => {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return y + '-' + m + '-' + day;
};

function resetFgFinalActions() {
  fgDispatchDate.value = fgToday();
  fgFinalBusy.value = false;
  fgFinalError.value = '';
  fgFinalNotice.value = '';
}

watch(
  () => props.fg.item_id,
  resetFgFinalActions,
  { immediate: true }
);

function saveFgAction(url, body, reconcile) {
  if (sourceApi.value) {
    const action = {
      'packing-destination-transfer': 'transfer',
      'partial-packaging-transfer': 'transfer',
      'partial-store-receipt': 'receive',
      next: 'next',
      'complete-advance': 'complete-advance',
      'wooden-dispatch-handoff': 'wooden-dispatch-handoff',
      revert: 'revert'
    }[url.split('/').at(-1)];
    if (!action) return Promise.reject(new Error('This action requires a verified JMS FG.'));
    return window.ERP.saveRequest(sourceApi.value + '/' + action, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...body, item_id: undefined })
    }, { key: 'imported-fg:' + sourceRef.value, reconcile });
  }
  const operation = url.split('/').at(-1);
  const traceabilityOperations = ['next', 'complete-advance', 'partial-assembly-transfer', 'partial-qc2-transfer',
    'partial-packaging-transfer', 'packing-destination-transfer', 'partial-store-receipt', 'wooden-dispatch-handoff'];
  if (props.localTraceability && url.startsWith('/api/dispatch-fg-stage/') && traceabilityOperations.includes(operation)) {
    url = '/api/dispatch-planning/traceability/imports/verified/' + operation;
  }
  return window.ERP.saveRequest(url, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  }, { key: 'fg:' + body.item_id, reconcile });
}

async function refreshSavedFg() {
  if (props.refreshJourney) await props.refreshJourney();
  else emit('refresh');
  await loadFgActionAccess();
}

async function refreshRevertedFg() {
  await refreshSavedFg();
  if (!departments.value.some(department => department.key === selectedDepartment.value)) {
    closeStageModal();
  }
}

async function readFgMovementReceipt(itemId, requestId) {
  const response = await fetch(
    (sourceApi.value || '/api/dispatch-fg-traceability/' + itemId) + '?request_id=' + encodeURIComponent(requestId),
    { cache: 'no-store' }
  );
  const data = await response.json();
  return response.ok && data.request_receipt
    ? { success: true, recovered: true, ...data.request_receipt } : null;
}

async function confirmSavedDispatch(itemId, date) {
  if (!date) return null;
  const response = await fetch('/api/dispatch-planning/assembly-details/' + itemId, { cache: 'no-store' });
  const data = await response.json();
  const dispatch = data.actual_dispatch;
  return response.ok && dispatch?.is_dispatched && dispatch.actual_dispatch_date === date
    ? { ...dispatch, success: true } : null;
}

async function sendFgFinalAction(url, payload, successMessage) {
  const itemId = Number(props.fg.item_id);

  if (
    fgFinalBusy.value ||
    !Number.isSafeInteger(itemId) ||
    itemId <= 0
  ) return;

  fgFinalBusy.value = true;
  fgFinalError.value = '';
  fgFinalNotice.value = '';

  try {
    await saveFgAction(url, { item_id: itemId, ...payload },
      () => confirmSavedDispatch(itemId, payload.actual_dispatch_date));

    if (Number(props.fg.item_id) !== itemId) return;

    fgFinalNotice.value = successMessage;
    await refreshSavedFg();

  } catch (err) {
    if (err.outcomeUnknown && Number(props.fg.item_id) === itemId) {
      await refreshSavedFg();
    }
    if (Number(props.fg.item_id) === itemId) {
      fgFinalError.value =
        err.message || 'Unable to save action.';
    }
  } finally {
    fgFinalBusy.value = false;
  }
}


// NMTG_FG_FINAL_ACTION_PERMISSIONS_V1
// NMTG_FG_POST_DISPATCH_UI_LOCK_V1
// Current journey state is refreshed from the backend.
const fgAlreadyDispatched = computed(() =>
  Number(props.fg.is_dispatched || 0) === 1 ||
  Number(props.journey.actual_dispatch?.is_dispatched || 0) === 1 ||
  String(props.journey.departments?.dispatch?.label || '')
    .trim().toLowerCase() === 'actually dispatched'
);

// NMTG_DEV09L6_DISPATCH_ACCESS_V1
// Verify backend permission for the selected FG and open drawer.
// Does not modify Dispatch records or bypass backend validation.

const fgDispatchAccess = ref({
  loading: false,
  allowed: false,
  error: ''
});

let fgDispatchAccessRequest = 0;

watch(
  [() => props.fg.item_id, selectedDepartment, stageModalOpen],
  async ([itemId, stage, opened]) => {
    const requestId = ++fgDispatchAccessRequest;

    fgDispatchAccess.value = {
      loading: false,
      allowed: false,
      error: ''
    };

    const id = Number(itemId);

    if (
      props.fg.source_only ||
      fgAlreadyDispatched.value ||
      stage !== 'dispatch' ||
      !opened ||
      !Number.isSafeInteger(id) ||
      id <= 0
    ) return;

    fgDispatchAccess.value = {
      loading: true,
      allowed: false,
      error: ''
    };

    try {
      const response = await fetch(
        '/api/dispatch-fg-traceability/' +
          encodeURIComponent(id),
        {
          method: 'GET',
          credentials: 'same-origin',
          cache: 'no-store'
        }
      );

      const result = await response.json();

      if (requestId !== fgDispatchAccessRequest) return;

      if (!response.ok || result.success !== true || result.editable?.dispatch !== true) {
        fgDispatchAccess.value = {
          loading: false,
          allowed: false,
          error: result.error || 'Dispatch permission was not granted.'
        };
        return;
      }

      const details = await fetch('/api/dispatch-planning/assembly-details/' + id, {
        credentials: 'same-origin',
        cache: 'no-store'
      });
      const data = await details.json();
      if (requestId !== fgDispatchAccessRequest) return;
      const eligibility = data.dispatch_eligibility;
      const allowed = details.ok && eligibility?.eligible === true;
      fgDispatchAccess.value = {
        loading: false,
        allowed,
        error: allowed ? '' : (eligibility?.blocking_reasons?.join('. ') ||
          data.error || 'Actual Dispatch is not available.')
      };
    } catch (error) {
      if (requestId === fgDispatchAccessRequest) {
        fgDispatchAccess.value = {
          loading: false,
          allowed: false,
          error: 'Unable to verify Dispatch permission.'
        };
      }
    }
  },
  { immediate: true }
);

const fgCanEditDispatch = computed(() =>
  !fgAlreadyDispatched.value &&
  !fgDispatchAccess.value.loading &&
  fgDispatchAccess.value.allowed === true
);

async function submitFgDispatchInline() {
  if (!fgCanEditDispatch.value) return;
  const actualDate = fgDispatchDate.value;
  const itemId = Number(props.fg.item_id);

  if (
    !/^\d{4}-\d{2}-\d{2}$/.test(actualDate) ||
    actualDate > fgToday()
  ) {
    fgFinalError.value =
      'Enter a valid dispatch date, not in the future.';
    return;
  }

  const message =
    'Confirm ACTUAL DISPATCH for FG ' + itemId +
    ' on ' + actualDate + '?\n\n' +
    'This will update the real LOCAL dispatch record. ' +
    'Backend approval and traceability gates will apply.';

  if (!window.confirm(message)) return;

  await sendFgFinalAction(
    '/api/dispatch-planning/mark-dispatched',
    { actual_dispatch_date: actualDate },
    'Actual dispatch successfully recorded.'
  );
}


async function submitInlineFgOperation() {
  const department = activeOperationDepartment.value;
  const action = nextOperationAction.value;
  const itemId = Number(props.fg.item_id);

  if (
    !department ||
    !action ||
    fgActionBusy.value ||
    fgAccessLoading.value ||
    !operationCanEdit.value ||
    !Number.isSafeInteger(itemId) ||
    itemId <= 0
  ) return;

  const confirmed = window.confirm(
    action + ' ' + department + ' for FG ' + itemId + '?'
  );
  if (!confirmed) return;

  fgActionBusy.value = true;
  fgActionError.value = '';
  fgActionNotice.value = '';

  try {
    await saveFgAction('/api/dispatch-fg-traceability/operation', {
      item_id: itemId, department, action
    });

    if (Number(props.fg.item_id) !== itemId) return;

    fgActionNotice.value =
      department + ' operation ' + action + ' successful.';

    window.ERP.toast(fgActionNotice.value, 'success');
    await refreshSavedFg();

  } catch (err) {
    if (Number(props.fg.item_id) === itemId) {
      if (err.outcomeUnknown) {
        await refreshSavedFg();
      }
      fgActionError.value =
        err.message || 'Unable to save operation.';
    }
  } finally {
    fgActionBusy.value = false;
  }
}

// NMTG_FG_STAGE_FLOW_UI_V1
// One-click Next Stage and one-stage Revert.
// Calls /api/dispatch-fg-stage/* only. No local stage rules.
// NMTG_FGPQ13_STORE_RECEIPT_UI
const pqStoreQty = ref('');
const pqStoreRemark = ref('');
const pqStoreError = ref('');
const pqStoreBusy = ref(false);
const storeQtyError = computed(() => {
  const raw = String(pqStoreQty.value ?? '').trim();
  const qty = Number(raw);
  if (!raw) return 'Enter the actual received quantity.';
  if (!/^[1-9]\d*$/.test(raw) || !Number.isSafeInteger(qty) || qty > 1000000) {
    return 'Enter a whole quantity from 1 to 1,000,000 Nos.';
  }
  if (qty > storeReceiptPending.value) {
    return 'Received Qty exceeds the pending Store balance of ' + storeReceiptPending.value + ' Nos.';
  }
  return '';
});
const storeReceiptMessage = computed(() =>
  pqStoreError.value || storeReceiptUnavailable.value || storeQtyError.value
);
watch(pqStoreQty, () => { pqStoreError.value = ''; });

async function submitPqStoreReceipt() {
  if (pqStoreBusy.value) return;
  const itemId = Number(props.fg.item_id);
  const qty = Number(pqStoreQty.value);
  if ((!sourceRef.value && (!Number.isSafeInteger(itemId) || itemId <= 0))
      || storeReceiptUnavailable.value || storeQtyError.value) return;
  pqStoreError.value = '';

  if (!window.confirm(
    'Confirm Store receipt of ' + qty + ' Nos.?'
  )) return;

  pqStoreBusy.value = true;

  try {
    const requestId = crypto.randomUUID();
    await saveFgAction('/api/dispatch-fg-stage/partial-store-receipt', {
      item_id: itemId,
      qty,
      request_id: requestId,
      remark: String(pqStoreRemark.value || '').trim()
    }, () => readFgMovementReceipt(itemId, requestId));

    if (!sourceRef.value && Number(props.fg.item_id) !== itemId) return;
    window.ERP.toast('Store receipt recorded.', 'success');
    pqStoreQty.value = '';
    pqStoreRemark.value = '';
    pqStoreRemark.value = '';
    await refreshSavedFg();
  } catch (error) {
    if (error.outcomeUnknown && (sourceRef.value || Number(props.fg.item_id) === itemId)) {
      await refreshSavedFg();
    }
    pqStoreError.value =
      error.message || 'Unable to confirm Store receipt.';
  } finally {
    pqStoreBusy.value = false;
  }
}

const stageBusy = ref(false);
const stageError = ref('');
const stageNotice = ref('');
const stageRemark = ref('');
// NMTG_FG_STAGE_QTY_INPUT_FIX_V1
const stageQty = ref('');
// NMTG_DEV09I2_QC2_FRONTEND_V1
const qc2Decision = ref('');

const STAGE_PERMISSION_KEY = {
  ppc: 'ppc',
  quality: 'quality',
  assembly: 'Assembly',
  assembly_qc: 'quality',
  packaging: 'Packaging',
  wooden_packing: 'Packaging',
  store: 'store',
  sales: 'sales',
  dispatch: 'dispatch'
};

const stageKey = computed(() => String(selectedDepartment.value || ''));

// NMTG_SOURCE_SHARED_NATIVE_DRAWER_V1
// Shared drawer; separate backends according to FG identity.
const sourceNativeQty = ref('');
const sourceNativeRemark = ref('');
const sourceNativeConfirmed = ref(false);
const sourceNativeRevert = ref(false);
const sourceNativeBusy = ref(false);
const sourceNativeError = ref('');

function sourceResetNative() {
  sourceNativeQty.value = String(props.fg.calculated_fg_qty ?? '');
  sourceNativeRemark.value = '';
  sourceNativeConfirmed.value = false;
  sourceNativeRevert.value = false;
  sourceNativeBusy.value = false;
  sourceNativeError.value = '';
}

const sourceNativeNext = computed(() => ({
  ppc: 'Quality Check 1',
  quality: 'Assembly + Box Pack',
  wooden_packing: 'Downstream Dispatch Process',
  store: 'Downstream Dispatch Process'
}[stageKey.value] || 'Next Department'));

const sourceNativeAction = computed(() => {
  if (!props.fg.source_only) return '';

  const key = stageKey.value;
  const state = stageData.value.state || 'pending';

  if (['ppc', 'quality'].includes(key)) {
    return state === 'pending' ? 'approve' : '';
  }

  if (key === 'assembly') {
    return state === 'pending' ? 'complete' : '';
  }

  if (key === 'wooden_packing' && props.journey.departments?.assembly?.state === 'completed') {
    return state === 'pending'
      ? 'start'
      : state === 'progress' ? 'complete' : '';
  }

  if (key === 'store' && props.journey.departments?.assembly?.state === 'completed') {
    return state === 'pending'
      ? 'receive'
      : state === 'progress' ? 'approve' : '';
  }

  return '';
});

const sourceNativeCanRevert = computed(() => {
  if (!props.fg.source_only) return false;

  return [
    'ppc', 'quality', 'assembly', 'wooden_packing', 'store'
  ].includes(stageKey.value) && [
    'completed', 'progress'
  ].includes(stageData.value.state);
});

const sourceNativeNeedsQty = computed(() =>
  ['ppc', 'quality', 'assembly'].includes(stageKey.value)
  || (
    stageKey.value === 'wooden_packing'
    && sourceNativeAction.value === 'complete'
  )
  || (
    stageKey.value === 'store'
    && sourceNativeAction.value === 'receive'
  )
);

const sourceNativeNeedsConfirm = computed(() =>
  sourceNativeAction.value !== 'start'
  && Boolean(sourceNativeAction.value)
);

async function sourceSubmitNative() {
  if (sourceNativeBusy.value) return;

  sourceNativeError.value = '';

  const id = Number(props.fg.source_id);
  const stage = stageKey.value;
  const action = sourceNativeRevert.value
    ? 'revert'
    : sourceNativeAction.value;

  if (!Number.isSafeInteger(id) || id <= 0 || !action) return;

  const remark = String(sourceNativeRemark.value || '').trim();

  if (action === 'revert' && !remark) {
    sourceNativeError.value = 'Revert reason is required.';
    return;
  }

  if (
    action !== 'revert'
    && sourceNativeNeedsConfirm.value
    && !sourceNativeConfirmed.value
  ) {
    sourceNativeError.value = 'Confirm the actual department activity.';
    return;
  }

  const raw = String(sourceNativeQty.value || '').trim();
  const qty = Number(raw);
  const planned = Number(props.fg.calculated_fg_qty);

  if (
    action !== 'revert'
    && sourceNativeNeedsQty.value
    && (
      !/^[1-9]\d*$/.test(raw)
      || !Number.isSafeInteger(qty)
      || qty !== planned
    )
  ) {
    sourceNativeError.value =
      'Enter the verified quantity of ' + planned + ' Nos.';
    return;
  }

  let url = '';
  let payload = { stage, action, remark };

  if (
    stage === 'assembly'
    || (
      action === 'revert'
      && ['ppc', 'quality'].includes(stage)
    )
  ) {
    url = '/api/dispatch-planning/source-fg-action/' + id;

  } else if (['ppc', 'quality'].includes(stage)) {
    url = '/api/dispatch-planning/source-fg-stage/' + id;
    payload = { stage, qty, confirmed: true, remark };

  } else {
    url = '/api/dispatch-planning/source-fg-tail/' + id;
  }

  if (action !== 'revert' && sourceNativeNeedsQty.value) {
    payload.qty = qty;
  }

  if (action !== 'revert' && sourceNativeNeedsConfirm.value) {
    payload.confirmed = true;
  }

  sourceNativeBusy.value = true;

  try {
    const response = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    const data = await response.json().catch(() => ({}));

    if (!response.ok || !data.success) {
      throw new Error(
        data.error || 'Unable to save department action'
      );
    }

    stageModalOpen.value = false;
    emit('source-saved');

  } catch (error) {
    sourceNativeError.value =
      error.message || 'Unable to save department action.';

  } finally {
    sourceNativeBusy.value = false;
  }
}


const stageLabel = computed(() => {
  const found = visibleDepartmentDefinitions.value.find(
    d => d.key === stageKey.value
  );
  return found?.title || departmentDefinitions.find(d => d.key === stageKey.value)?.title || '';
});

const stageData = computed(() =>
  props.journey.departments?.[stageKey.value] || {}
);

const stageIsDone = computed(() => {
  const key = stageKey.value;
  const data = stageData.value;

  if (key === 'ppc' || key === 'quality') {
    return String(data.approval_status || '') === 'Approved';
  }
  if (key === 'assembly_qc') {
    return ['Approved', 'On Hold', 'Rejected'].includes(
      String(data.operation_status || '')
    );
  }
  if (key === 'assembly' || key === 'packaging' || key === 'wooden_packing') {
    return String(data.operation_status || '') === 'Completed';
  }
  if (key === 'store') {
    return Boolean(fgMovementInfo.value.store_received_at);
  }
  if (key === 'sales') {
    return String(data.billing_status || '') === 'Done';
  }
  if (key === 'dispatch') {
    const total = Number(props.journey.total_items || 0);
    const done = Number(props.journey.dispatched_items || 0);
    return total > 0 && done === total;
  }
  return false;
});

const stageCanAct = computed(() => {
  const key = STAGE_PERMISSION_KEY[stageKey.value];
  return Boolean(stageKey.value !== 'sales' && key && fgActionAccess.value[key] === true);
});

// NMTG_FGPQ06_ASSEMBLY_UI_V1
const fgPartial = computed(() =>
  props.journey.partial_quantity || {}
);
const fgPartialActive = computed(() =>
  fgPartial.value.active === true
);
const trackedWoodenPacking = computed(() =>
  stageKey.value === 'wooden_packing' && fgPartialActive.value
);
const woodenPackingAvailable = computed(() => fgPendingRouteQty('Wooden Packing'));
const assemblyAvailable = computed(() => {
  const row = (fgPartial.value.stages || []).find(
    r => r.department === 'Assembly'
  );
  return row ? Number(row.available) : null;
});
const assemblyPartialMode = computed(() =>
  stageKey.value === 'assembly' && fgPartialActive.value
);

const assembly = computed(() => props.journey.departments?.assembly || {});
const packing = computed(() => props.journey.departments?.packaging || {});
const assemblyComplete = computed(() => assembly.value.operation_status === 'Completed');
const combinedPackingStage = computed(() => stageKey.value === 'assembly' && !isClutchFg.value);
const packingStage = computed(() => combinedPackingStage.value || stageKey.value === 'packaging');
const completeAndAdvance = computed(() => props.localTraceability && combinedPackingStage.value);
const packingLedger = computed(() => (fgPartial.value.stages || []).find(row => row.department === 'Packaging'));
const packedQty = computed(() =>
  (sourceRef.value || fgPackagingComplete.value || completeAndAdvance.value) && packing.value.operation_qty != null
    ? Number(packing.value.operation_qty) : null
);
const transferredPackingQty = computed(() => Number(packingLedger.value?.moved_out || 0));
const packingAvailable = computed(() => sourceRef.value ? (sourceOptions.value.packed || 0) : packingLedger.value
  ? Number(packingLedger.value.available || 0)
  : fgPartialActive.value || fgStoreReceived.value || fgAlreadyDispatched.value ||
    props.journey.legacy_route_selected ? 0 : packedQty.value || 0);
const packingTotal = computed(() => packingAvailable.value + transferredPackingQty.value);
const productionApproved = computed(() =>
  ['ppc', 'quality'].every(key => props.journey.departments?.[key]?.approval_status === 'Approved')
);
const productionCanAdvance = computed(() => ['ppc', 'quality'].every(key =>
  ['Approved', 'Pending'].includes(props.journey.departments?.[key]?.approval_status)));
const combinedCompletionAllowed = computed(() => combinedPackingStage.value && productionCanAdvance.value);
const assemblyUpstreamReady = computed(() =>
  combinedPackingStage.value || props.localTraceability ? productionCanAdvance.value : productionApproved.value
);
const packingQc2Cleared = computed(() => {
  if (!isClutchFg.value) return true;
  const qc2 = props.journey.departments?.assembly_qc;
  return qc2?.operation_status === 'Approved' && Number(qc2.operation_qty) > 0 &&
    Number(qc2.operation_qty) === Number(assembly.value.operation_qty);
});
const packingNeedsReview = computed(() =>
  ['On Hold', 'Rejected'].includes(packing.value.approval_status) ||
  ['Approved', 'On Hold', 'Rejected'].includes(packing.value.operation_status)
);
const upstreamPackingClear = computed(() => (fgPartial.value.stages || [])
  .filter(row => ['Assembly', 'Assembly QC2', 'Packaging'].includes(row.department))
  .every(row => !Number(row.hold) && !Number(row.rejected) &&
    (row.department === 'Packaging' || !Number(row.available)))
);
const restoreCombinedPacking = computed(() => combinedCompletionAllowed.value && fgPartialActive.value &&
  assembly.value.operation_status === 'Not Started' && assemblyAvailable.value == null &&
  packingAvailable.value > 0 && transferredPackingQty.value === 0);
const packingOnly = computed(() => packingStage.value && assemblyComplete.value);
const canCompletePacking = computed(() =>
  (packingOnly.value || restoreCombinedPacking.value) && !fgPackagingComplete.value && fgActionAccess.value.Packaging &&
  (!combinedPackingStage.value || combinedCompletionAllowed.value) &&
  (fgPartialActive.value
    ? assemblyUpstreamReady.value && packingTotal.value > 0 && upstreamPackingClear.value
    : !fgPartial.value.movement_count) &&
  !fgStoreReceived.value && !packingNeedsReview.value && packingQc2Cleared.value
);

const movementBusy = ref(false);
const movementQty = ref('');
const movementRemark = ref('');
const movementRoute = ref('');
const movementError = ref('');
const movementBlockReason = computed(() => {
  if (fgAccessLoading.value || props.loading) return 'Checking transfer eligibility...';
  if (!fgActionAccess.value.Packaging) return 'Box Packing permission is required to transfer FG.';
  if (sourceRef.value) return packingAvailable.value > 0 ? '' : 'No Box Packing quantity is available to transfer.';
  if (fgAlreadyDispatched.value) return 'FG has already been physically dispatched.';
  if (fgStoreReceived.value) return 'Store receipt is finalized.';
  if (combinedPackingStage.value) {
    if (!combinedCompletionAllowed.value) return 'The SFG Production or QC1 decision requires review.';
  } else if (props.localTraceability ? !productionCanAdvance.value : !productionApproved.value) {
    return 'The SFG Production or QC1 decision requires review before transfer.';
  }
  if (packingNeedsReview.value || !packingQc2Cleared.value) return 'Box Packing or QC2 requires reconciliation.';
  if (props.journey.departments?.sales?.billing_status === 'Done') return 'Billing is already complete.';
  if (props.journey.legacy_route_selected && !fgPartialActive.value) return 'The existing route requires stock reconciliation.';
  if (packingAvailable.value <= 0) return 'No Box Packing quantity is available to transfer.';
  const verifiedStock = fgPartialActive.value
    ? fgPartial.value.movement_count > 0 && !Number(packingLedger.value?.hold) &&
      !Number(packingLedger.value?.rejected) && packedQty.value === packingTotal.value
    : !fgPartial.value.movement_count && props.journey.movement_route === 'Undecided' &&
      assemblyComplete.value && packedQty.value === Number(assembly.value.operation_qty) &&
      (combinedPackingStage.value || props.localTraceability ? props.journey.packing_destination_approvals_ready
        : assembly.value.approval_status === 'Approved' && packing.value.approval_status === 'Approved');
  if (!verifiedStock) return 'Box Packing completion, approvals or balances require reconciliation.';
  if (!routeChoices.value.length) return 'No transfer destination is available for this product.';
  return '';
});
const canMoveFg = computed(() =>
  !props.fg.source_only && (sourceRef.value || fgPackagingComplete.value) && !movementBlockReason.value
);
const canEnterPartialMovement = computed(() => props.localTraceability || combinedPackingStage.value || fgPartialActive.value);
const selectedPackingRoute = computed(() => {
  const routes = props.journey.packing_destination_routes || [];
  return !props.localTraceability && combinedPackingStage.value && routes.length === 1 ? routes[0] : '';
});

const woodenHandoffBusy = ref(false);
const woodenHandoffError = ref('');
const canHandOffWoodenPacking = computed(() =>
  stageKey.value === 'wooden_packing' && stageIsDone.value && stageCanAct.value &&
  (!sourceRef.value || props.journey.wooden_dispatch_handoff_eligible) &&
  !fgAlreadyDispatched.value && !props.journey.wooden_dispatch_handoff
);

async function advanceWoodenPackingToDispatch() {
  const itemId = props.fg.item_id;
  const importedRef = sourceRef.value;
  const sameRecord = () => props.fg.item_id === itemId && sourceRef.value === importedRef;
  if (!canHandOffWoodenPacking.value || woodenHandoffBusy.value) return;
  woodenHandoffBusy.value = true;
  woodenHandoffError.value = '';
  try {
    await saveFgAction('/api/dispatch-fg-stage/wooden-dispatch-handoff', { item_id: itemId });
    if (!sameRecord()) return;
    await refreshSavedFg();
    if (sameRecord()) selectFgDepartment('dispatch');
  } catch (err) {
    if (sameRecord()) woodenHandoffError.value = err.message;
  } finally {
    woodenHandoffBusy.value = false;
  }
}
watch([() => props.fg.item_id, stageKey, stageModalOpen], () => {
  woodenHandoffError.value = '';
});

watch([() => props.fg.item_id, stageKey, stageModalOpen, packingAvailable], () => {
  movementQty.value = !canEnterPartialMovement.value && stageKey.value === 'packaging'
    ? packingAvailable.value : '';
  movementRemark.value = '';
  movementRoute.value = '';
  movementError.value = '';
});

async function submitMovement() {
  if (!canMoveFg.value || movementBusy.value) return;
  const itemId = Number(props.fg.item_id);
  const qty = Number(movementQty.value);
  const destination = routeChoices.value.find(choice => choice.value === movementRoute.value);
  if (!destination) {
    movementError.value = 'Select the actual transfer destination.';
    return;
  }
  if (!Number.isSafeInteger(qty) || qty < 1 || qty > packingAvailable.value ||
      (!canEnterPartialMovement.value && qty !== packingAvailable.value)) {
    movementError.value = canEnterPartialMovement.value
      ? 'Enter a whole quantity within the available Box Packing balance.'
      : 'Enter the full completed Box Packing quantity.';
    return;
  }
  if (!window.confirm('Confirm physical transfer of ' + qty + ' Nos. to ' + destination.label + '?')) return;

  movementBusy.value = true;
  movementError.value = '';
  const requestId = crypto.randomUUID();
  try {
    const endpoint = combinedPackingStage.value ? 'packing-destination-transfer' : 'partial-packaging-transfer';
    await saveFgAction('/api/dispatch-fg-stage/' + endpoint, {
      item_id: itemId,
      route: destination.value,
      qty,
      single_destination: false,
      remark: movementRemark.value.trim(),
      request_id: requestId
    }, () => readFgMovementReceipt(itemId, requestId));
    if (!sourceRef.value && Number(props.fg.item_id) !== itemId) return;
    await refreshSavedFg();
    if (!sourceRef.value && Number(props.fg.item_id) !== itemId) return;
    movementQty.value = '';
    movementRemark.value = '';
    movementRoute.value = '';
    window.ERP.toast('Moved ' + qty + ' Nos. to ' + destination.label + '.', 'success');
    selectFgDepartment(destination.value === 'Store' ? 'store' : 'wooden_packing');
  } catch (err) {
    if (!sourceRef.value && Number(props.fg.item_id) !== itemId) return;
    if (err.outcomeUnknown) await refreshSavedFg();
    if ((sourceRef.value || Number(props.fg.item_id) === itemId)) {
      movementError.value = err.message || 'Unable to confirm FG movement.';
    }
  } finally {
    movementBusy.value = false;
  }
}

const stageNeedsQty = computed(() =>
  ['assembly', 'assembly_qc', 'packaging', 'wooden_packing'].includes(stageKey.value)
);

// PPC and Quality are derived from saved SFG/JC progress.
// Their stage-flow endpoints intentionally reject manual changes.
const stageIsDerived = computed(() =>
  stageKey.value === 'ppc' || stageKey.value === 'quality'
);
const stageNextLabel = computed(() => ({
  ppc: 'Quality',
  quality: 'Assembly',
  assembly: isClutchFg.value ? 'Quality Check 2' : '',
  assembly_qc: 'Box Packing'
}[stageKey.value] || ''));

const stageIsTerminal = computed(() => stageKey.value === 'dispatch');
const assemblyReady = computed(() =>
  assemblyUpstreamReady.value && (fgPartialActive.value
    ? assemblyAvailable.value > 0
    : props.fg.fg_qty_status === 'OK' && Number(props.fg.calculated_fg_qty) > 0)
);
const canCompleteWoodenPacking = computed(() => {
  if (!fgPackagingComplete.value || !storeQc2Cleared.value) return false;
  if (!trackedWoodenPacking.value) {
    return packedQty.value > 0 && (props.journey.movement_route === 'Wooden Packing' ||
      fgStoreReceived.value || (props.journey.movement_route !== 'Store' &&
        (isClutchFg.value || stageData.value.operation_status === 'In Progress')));
  }
  const wooden = fgPartial.value.stages?.find(row => row.department === 'Wooden Packing');
  return (props.localTraceability ? productionCanAdvance.value : productionApproved.value) &&
    woodenPackingAvailable.value > 0 &&
    !Number(wooden?.hold) && !Number(wooden?.rejected) && !Number(wooden?.moved_out) &&
    packingLedger.value && !Number(packingLedger.value.hold) && !Number(packingLedger.value.rejected) &&
    packingAvailable.value === 0 && packedQty.value === transferredPackingQty.value;
});

const importedStageLimit = computed(() => {
  const options = sourceOptions.value;
  if (stageKey.value === 'assembly') {
    if (combinedPackingStage.value && options.packaging) return options.packaging;
    return props.fg.calculated_fg_qty == null ? 1000000 : options.assembly || 0;
  }
  return ({ assembly_qc: options.inspection, packaging: options.packaging, wooden_packing: options.wooden })[stageKey.value] || 0;
});
const combinedQtyLimit = computed(() => {
  if (sourceRef.value) {
    const options = sourceOptions.value;
    return (options.packed || 0) + (options.packaging || options.assembly ||
      (props.fg.calculated_fg_qty == null ? 1000000 : 0));
  }
  const balance = fgPartial.value.stages?.find(row => row.department === 'Assembly');
  const quantity = balance ? Number(balance.available || 0)
    : assemblyComplete.value
      ? (!fgPartialActive.value && !fgPackagingComplete.value ? Number(assembly.value.operation_qty || 0) : 0)
      : Number(props.fg.calculated_fg_qty || 0);
  return Math.max(0, quantity) + packingAvailable.value;
});
const combinedDestination = computed(() => {
  const destinations = props.journey.packing_destination_routes || [];
  return destinations.length === 1 ? destinations[0] : '';
});
const stageCanNext = computed(() => {
  if (completeAndAdvance.value) {
    return !fgAccessLoading.value && Boolean(fgActionAccess.value.Packaging) &&
      !fgAlreadyDispatched.value && !packingNeedsReview.value && combinedQtyLimit.value > 0 &&
      (sourceRef.value || (productionCanAdvance.value && assembly.value.state !== 'blocked'
        && props.journey.departments?.sales?.billing_status !== 'Done' && !fgStoreReceived.value));
  }
  if (sourceRef.value) {
    const allowed = combinedPackingStage.value && sourceOptions.value.packaging
      ? fgActionAccess.value.Packaging
      : stageCanAct.value || (combinedPackingStage.value && fgActionAccess.value.Packaging);
    return !fgAccessLoading.value && Boolean(allowed) && importedStageLimit.value > 0;
  }
  if (fgAlreadyDispatched.value || fgAccessLoading.value || stageIsDerived.value ||
      stageIsTerminal.value || stageKey.value === 'store') return false;
  if (packingOnly.value || restoreCombinedPacking.value) return canCompletePacking.value;
  if (stageIsDone.value) return false;
  if (stageKey.value === 'assembly') {
    const combinedAccess = combinedPackingStage.value && !fgPartialActive.value && fgActionAccess.value.Packaging;
    return assemblyReady.value && assembly.value.state !== 'blocked' &&
      (!combinedPackingStage.value || !packingNeedsReview.value) && (stageCanAct.value || combinedAccess);
  }
  if (!stageCanAct.value) return false;
  if (stageKey.value === 'wooden_packing') return canCompleteWoodenPacking.value;
  if (stageKey.value === 'packaging') return false;
  return true;
});

const reversalOpen = ref(false);
const reversalAvailability = ref({});
watch([() => props.fg.item_id, stageKey, stageModalOpen], () => {
  reversalOpen.value = false;
  reversalAvailability.value = {};
});
const showReversal = computed(() => reversalStages.value.some(([key]) => reversalAvailability.value[key]));
const hasCompletedReversal = computed(() => reversalStages.value.some(
  ([key, , allowStage]) => allowStage && reversalAvailability.value[key]
));

const reversalStages = computed(() => {
  if (nativeAssemblyMissing.value) return [];
  if (sourceRef.value) {
    if (!fgPartialActive.value && !assembly.value.operation_qty && !packing.value.operation_qty) return [];
    if (combinedPackingStage.value) return [['assembly_pack', 'Assembly + Box Packing', false],
      ['packaging', 'Box Packing', false]];
    const label = ({ assembly: 'Assembly', assembly_qc: 'Quality Check 2', packaging: 'Box Packing',
      wooden_packing: 'Wooden Packing', store: 'Store' })[stageKey.value];
    return label ? [[stageKey.value, label, false]] : [];
  }
  if (combinedPackingStage.value) {
    const packingReverted = (props.journey.events || []).some(event =>
      event.department === 'Packaging' && event.old_value === 'Completed' && event.new_value === 'Not Started');
    const stages = [];
    if (fgPackagingComplete.value || (completeAndAdvance.value && fgPartial.value.movement_count)) {
      stages.push(['packaging', 'Box Packing', fgPackagingComplete.value]);
    }
    if (assemblyComplete.value && (fgPackagingComplete.value || packingReverted)) {
      stages.push(['assembly', 'Assembly', true]);
    } else if (completeAndAdvance.value && fgPartial.value.movement_count) {
      stages.push(['assembly', 'Assembly', false]);
    }
    return stages;
  }

  const hasMovements = Number(fgPartial.value.movement_count) > 0;
  const details = {
    assembly: ['Assembly', assemblyComplete.value, hasMovements],
    assembly_qc: ['Quality Check 2', stageIsDone.value, hasMovements],
    packaging: ['Box Packing', fgPackagingComplete.value, hasMovements],
    wooden_packing: ['Wooden Packing', stageIsDone.value, woodenPackingAvailable.value > 0],
    store: ['Store', fgStoreReceived.value, fgPendingRouteQty('Store Pending') > 0 || storeReceivedQty.value > 0]
  }[stageKey.value];
  return details && (details[1] || details[2]) ? [[stageKey.value, details[0], details[1]]] : [];
});

function resetStageAction() {
  stageError.value = '';
  stageNotice.value = '';
  stageRemark.value = '';
  stageQty.value = '';
  qc2Decision.value = '';
  pqStoreQty.value = '';
  pqStoreRemark.value = '';
  pqStoreError.value = '';
}

watch(
  [() => props.fg.item_id, selectedDepartment, stageModalOpen],
  resetStageAction
);

async function submitImportedStage() {
  if (stageBusy.value || !stageCanNext.value) return;
  const raw = String(stageQty.value ?? '').trim();
  const qty = Number(raw);
  if (!/^[1-9]\d*$/.test(raw) || qty > importedStageLimit.value) {
    stageError.value = 'Enter a whole quantity within the available balance.';
    return;
  }
  const stage = combinedPackingStage.value ? 'assembly_pack' : stageKey.value;
  const remark = stageRemark.value.trim();
  if (stage === 'assembly_qc' && (!qc2Decision.value || (qc2Decision.value !== 'Approved' && !remark))) {
    stageError.value = 'Record the inspection decision and provide a reason for a hold or rejection.';
    return;
  }
  if (!window.confirm('Record ' + qty + ' Nos. at ' + stageLabel.value + '?')) return;
  stageBusy.value = true;
  stageError.value = '';
  try {
    const requestId = crypto.randomUUID();
    await saveFgAction('/api/dispatch-fg-stage/next', {
      stage, qty, remark, decision: qc2Decision.value, request_id: requestId
    }, () => readFgMovementReceipt(null, requestId));
    window.ERP.toast(stageLabel.value + ' saved.', 'success');
    stageQty.value = '';
    stageRemark.value = '';
    qc2Decision.value = '';
    await refreshSavedFg();
  } catch (error) {
    if (error.outcomeUnknown) await refreshSavedFg();
    stageError.value = error.message || 'Unable to save stage action.';
  } finally {
    stageBusy.value = false;
  }
}

async function submitCompleteAndAdvance() {
  if (stageBusy.value || !stageCanNext.value) return;
  const raw = String(stageQty.value ?? '').trim();
  const qty = Number(raw);
  if (!/^[1-9]\d*$/.test(raw) || qty > Math.min(combinedQtyLimit.value, 1000000)) {
    stageError.value = 'Enter a whole quantity within the available balance.';
    return;
  }
  const destination = routeChoices.value.find(choice => choice.value === movementRoute.value);
  if (!destination) {
    stageError.value = 'Select the next department.';
    return;
  }
  if (!window.confirm('Complete and advance ' + qty + ' Nos. to ' + destination.label + '?')) return;

  stageBusy.value = true;
  stageError.value = '';
  const itemId = props.fg.item_id;
  const requestId = crypto.randomUUID();
  try {
    await saveFgAction('/api/dispatch-fg-stage/complete-advance', {
      item_id: itemId, qty, route: destination.value, remark: stageRemark.value.trim(),
      confirmed_initial_qty: props.fg.calculated_fg_qty, request_id: requestId
    }, () => readFgMovementReceipt(itemId, requestId));
    // Unmount the stage previews before refreshing the affected journey.
    stageModalOpen.value = false;
    selectedDepartment.value = destination.value === 'Store' ? 'store' : 'wooden_packing';
    if (props.refreshJourney) await props.refreshJourney();
    else emit('refresh');
    window.ERP.toast('Advanced ' + qty + ' Nos. to ' + destination.label + '.', 'success');
  } catch (error) {
    stageError.value = error.message || 'Unable to complete and advance.';
  } finally {
    stageBusy.value = false;
  }
}

async function submitStageAction(mode) {
  if (completeAndAdvance.value) return submitCompleteAndAdvance();
  if (sourceRef.value) return submitImportedStage();
  const itemId = Number(props.fg.item_id);
  const stage = stageKey.value;

  if (
    stageBusy.value ||
    fgAccessLoading.value ||
    !stage ||
    !Number.isSafeInteger(itemId) ||
    itemId <= 0
  ) return;

  const remark = String(stageRemark.value || '').trim();

  if (mode === 'next' && !stageCanNext.value) return;

  if (mode === 'next' && stageNeedsQty.value) {
    const rawQty = String(stageQty.value ?? '').trim();
    const qty = Number(rawQty);

    if (
      !/^[1-9]\d*$/.test(rawQty) ||
      !Number.isSafeInteger(qty) ||
      qty > 1000000
    ) {
      stageError.value =
        'Enter a valid Actual Quantity (whole number, 1 to 1000000).';
      return;
    }
  }
  if (mode === 'next' && stage === 'assembly_qc') {
    if (!['Approved', 'On Hold', 'Rejected'].includes(qc2Decision.value)) {
      stageError.value = 'Select the QC2 inspection decision.';
      return;
    }

    // NMTG_DEV09I5_QC2_CONDITIONAL_REMARK_V1
    if (qc2Decision.value !== 'Approved' && !remark) {
      stageError.value =
        'Inspection reason is required for On Hold or Rejected.';
      return;
    }
  }

  // FGPQ06: route Assembly partial movement to separate API.
  const plannedFgQty = Number(props.fg.calculated_fg_qty);
  const enteredQty = Number(stageQty.value);
  if (mode === 'next' && trackedWoodenPacking.value &&
      enteredQty !== woodenPackingAvailable.value) {
    stageError.value = 'Enter the full available Wooden Packing quantity.';
    return;
  }
  const useAssemblyPartial =
    mode === 'next' &&
    stage === 'assembly' && !packingOnly.value && !restoreCombinedPacking.value &&
    (
      fgPartialActive.value ||
      (
        props.fg.fg_qty_status === 'OK' &&
        Number.isSafeInteger(plannedFgQty) &&
        plannedFgQty > 0 &&
        enteredQty < plannedFgQty
      )
    );

  if (useAssemblyPartial && !stageCanAct.value) {
    stageError.value = 'Assembly department access is required to advance a partial Assembly quantity.';
    return;
  }

  if (useAssemblyPartial && !assemblyUpstreamReady.value) {
    stageError.value = combinedPackingStage.value
      ? 'The SFG Production or QC1 decision requires review.'
      : 'Production SFG and QC1 must be Approved before transferring a partial Assembly quantity.';
    return;
  }

  // NMTG_FGPQ13_QC2_PARTIAL_UI
  const useQc2Partial =
    mode === 'next' &&
    stage === 'assembly_qc' &&
    fgPartialActive.value;

  if (useQc2Partial) {
    const qc2Row = (fgPartial.value.stages || []).find(
      r => r.department === 'Assembly QC2'
    );
    const qc2Available = Number(qc2Row?.available);
    const qc2Entered = Number(stageQty.value);
    if (
      !Number.isSafeInteger(qc2Available) ||
      qc2Available <= 0 ||
      !Number.isSafeInteger(qc2Entered) ||
      qc2Entered <= 0 ||
      qc2Entered > qc2Available
    ) {
      stageError.value =
        'Enter a quantity within the available Quality Check 2 balance.';
      return;
    }
  }

  if (mode === 'next' && (packingOnly.value || restoreCombinedPacking.value) &&
      fgPartialActive.value && enteredQty !== packingTotal.value) {
    stageError.value = 'Enter the total Box Packing quantity, including previously transferred stock.';
    return;
  }

  if (mode === 'next' && stage === 'assembly' && !packingOnly.value && !restoreCombinedPacking.value) {
    if (fgPartialActive.value) {
      if (
        !Number.isSafeInteger(assemblyAvailable.value) ||
        assemblyAvailable.value <= 0 ||
        enteredQty > assemblyAvailable.value
      ) {
        stageError.value =
          'Actual Qty exceeds the available Assembly balance.';
        return;
      }
    } else if (
      !Number.isSafeInteger(plannedFgQty) ||
      plannedFgQty <= 0 ||
      props.fg.fg_qty_status !== 'OK'
    ) {
      stageError.value =
        'FG quantity must be verified before advancement.';
      return;
    }
  }

  if (
    mode === 'next' &&
    fgPartialActive.value &&
    !['assembly', 'packaging', 'assembly_qc', 'wooden_packing'].includes(stage)
  ) {
    stageError.value =
      'Partial quantities are active. This department requires the quantity-aware workflow.';
    return;
  }

  const verb = useAssemblyPartial ? 'Advance' : packingStage.value ? 'Complete' : 'Advance';
  const actionLabel = mode === 'next' && packingOnly.value ? 'Box Packing' : stageLabel.value;
  if (!window.confirm(verb + ' ' + actionLabel + ' for FG ' + itemId + '?')) return;

  stageBusy.value = true;
  stageError.value = '';
  stageNotice.value = '';

  try {
    const sentStage = combinedPackingStage.value ? 'assembly_pack' : stage;
    const body = { item_id: itemId, stage: sentStage, remark: remark };

    if (mode === 'next' && stageNeedsQty.value) {
      body.qty = Number(stageQty.value);
    }
    if (mode === 'next' && stage === 'assembly_qc') {
      body.decision = qc2Decision.value;
    }

    if (useAssemblyPartial) {
      body.confirmed_initial_qty = fgPartialActive.value
        ? undefined
        : plannedFgQty;
      body.request_id = crypto.randomUUID();
    }

    if (useQc2Partial) {
      body.request_id = crypto.randomUUID();
    }

    const url = useAssemblyPartial
      ? '/api/dispatch-fg-stage/partial-assembly-transfer'
      : useQc2Partial
        ? '/api/dispatch-fg-stage/partial-qc2-transfer'
        : '/api/dispatch-fg-stage/' + mode;
    const result = await saveFgAction(url, body,
      body.request_id ? () => readFgMovementReceipt(itemId, body.request_id) : undefined);

    if (Number(props.fg.item_id) !== itemId) return;

    stageNotice.value = result.recovered
      ? 'Recorded movement verified.'
      : useAssemblyPartial
      ? (
          'Moved ' + result.moved_qty + ' Nos. to ' +
          result.next_department + '. Assembly remaining: ' +
          result.source_remaining + ' Nos.'
        )
      : (
          String(result.stage_label || stageLabel.value) +
          ': ' + String(result.status || 'Updated')
        );

    window.ERP.toast(stageNotice.value, 'success');
    stageRemark.value = '';
    stageQty.value = '';
    qc2Decision.value = '';

    await refreshSavedFg();

  } catch (err) {
    if (err.outcomeUnknown && Number(props.fg.item_id) === itemId) {
      await refreshSavedFg();
    }
    if (Number(props.fg.item_id) === itemId) {
      stageError.value =
        err.message || 'Unable to save stage action.';
    }
  } finally {
    stageBusy.value = false;
  }
}
const events = computed(() =>
  Array.isArray(props.journey.events) ? props.journey.events : []
);
// NMTG_FG_LAST_SFG_MOVEMENT_V1
const movementHistory = computed(() =>
  Array.isArray(props.journey.movement_history)
    ? props.journey.movement_history : []
);

function statusIcon(state) {
  return state === 'completed' ? 'pi pi-check-circle'
    : state === 'progress' ? 'pi pi-circle-fill'
    : state === 'blocked' ? 'pi pi-exclamation-circle'
    : state === 'skipped' ? 'pi pi-minus-circle'
    : state === 'pending' ? 'pi pi-clock'
    : 'pi pi-circle';
}

function valueOrDash(value) {
  return value === null || value === undefined || value === ''
    ? '-' : String(value);
}

// NMTG_SOURCE_FG_NATIVE_TIMELINE_V2
// Read-only uploaded-source preview. Never save using a JMS FG ID.
const pilotSourceJourney = ref(null);
const pilotSourceLoading = ref(false);
const pilotSourceError = ref('');


// NMTG_SOURCE_FG_STAGE_UI_V1
// Only the uploaded pilot uses these controls.
// Other JMS Save APIs remain completely unchanged.
const pilotSourceReload = ref(0);

const pilotSourceDrawerOpen = ref(false);
const pilotSelectedStage = ref('ppc');
const pilotSourceRevertMode = ref(false);


function openPilotSourcePill(stage) {
  pilotSelectedStage.value = String(stage || '');
  pilotSourceRevertMode.value = false;

  pilotStageQty.value = String(
    pilotSourceJourney.value?.fg?.calculated_fg_qty || 1
  );
  pilotStageRemark.value = '';
  pilotStageConfirmed.value = false;
  pilotStageError.value = '';
  pilotStageNotice.value = '';
  pilotSourceDrawerOpen.value = true;
}

const pilotStageQty = ref('1');
const pilotStageRemark = ref('');
const pilotStageConfirmed = ref(false);
const pilotStageBusy = ref(false);
const pilotStageError = ref('');
const pilotStageNotice = ref('');

const pilotNextStage = computed(() => {
  const stages = pilotSourceJourney.value?.journey?.departments;
  if (!stages) return '';

  if (stages.ppc?.state !== 'completed') return 'ppc';
  if (stages.quality?.state !== 'completed') return 'quality';
  return '';
});

const pilotNextStageLabel = computed(() =>
  pilotNextStage.value === 'ppc'
    ? 'SFG Production'
    : pilotNextStage.value === 'quality'
      ? 'Quality Check 1'
      : ''
);


// NMTG_SOURCE_REVERT_ASSEMBLY_UI_V1
function pilotStageDone(key) {
  return pilotSourceJourney.value?.journey
    ?.departments?.[key]?.state === 'completed';
}

function pilotCanRevertStage(key) {
  if (!pilotStageDone(key)) return false;

  if (key === 'assembly') return true;

  if (key === 'quality') {
    return !pilotStageDone('assembly');
  }

  if (key === 'ppc') {
    return !pilotStageDone('quality')
      && !pilotStageDone('assembly');
  }

  return false;
}

const pilotAssemblyReady = computed(() =>
  pilotStageDone('ppc')
  && pilotStageDone('quality')
  && !pilotStageDone('assembly')
);


// NMTG_SOURCE_FG_TAIL_UI_V1
const pilotTailStatus = computed(() => {
  const stage = pilotSelectedStage.value;
  const record = pilotSourceJourney.value?.journey
    ?.departments?.[stage] || {};

  if (stage === 'wooden_packing') {
    if (record.state === 'completed') return 'Completed';
    if (record.state === 'progress') return 'In Progress';
    return 'Pending';
  }

  if (stage === 'store') {
    if (record.state === 'completed') return 'Approved';
    if (record.state === 'progress') return 'Received';
    return 'Pending';
  }

  return 'Pending';
});

const pilotTailAction = computed(() => {
  const stage = pilotSelectedStage.value;
  const status = pilotTailStatus.value;

  if (stage === 'wooden_packing') {
    if (status === 'Pending') return 'start';
    if (status === 'In Progress') return 'complete';
  }

  if (stage === 'store') {
    if (status === 'Pending') return 'receive';
    if (status === 'Received') return 'approve';
  }

  return '';
});

const pilotTailCanRevert = computed(() =>
  ['In Progress', 'Completed', 'Received', 'Approved']
    .includes(pilotTailStatus.value)
);

async function savePilotSourceTail(action) {
  if (pilotStageBusy.value) return;

  const stage = pilotSelectedStage.value;

  if (!['wooden_packing', 'store'].includes(stage)) return;

  pilotStageError.value = '';

  if (action === 'revert') {
    if (!pilotTailCanRevert.value) {
      pilotStageError.value = 'This stage cannot be reverted.';
      return;
    }

    if (!String(pilotStageRemark.value || '').trim()) {
      pilotStageError.value = 'Revert reason is required.';
      return;
    }
  } else if (action !== pilotTailAction.value) {
    pilotStageError.value = 'Stage status changed. Reload the WO.';
    return;
  }

  const payload = {
    stage,
    action,
    remark: String(pilotStageRemark.value || '').trim()
  };

  if (['complete', 'receive'].includes(action)) {
    const raw = String(pilotStageQty.value || '').trim();
    const planned = Number(
      pilotSourceJourney.value?.fg?.calculated_fg_qty
    );

    if (
      !/^[1-9]\d*$/.test(raw)
      || Number(raw) !== planned
    ) {
      pilotStageError.value =
        'Enter the verified quantity of ' + planned + ' Nos.';
      return;
    }

    payload.qty = Number(raw);
  }

  if (['complete', 'receive', 'approve'].includes(action)) {
    if (!pilotStageConfirmed.value) {
      pilotStageError.value =
        'Confirm the actual department activity.';
      return;
    }

    payload.confirmed = true;
  }

  pilotStageBusy.value = true;

  try {
    const response = await fetch(
      '/api/dispatch-planning/source-fg-tail/4452',
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }
    );

    const result = await response.json().catch(() => ({}));

    if (!response.ok || !result.success) {
      throw new Error(
        result.error || 'Department action could not be saved'
      );
    }

    pilotSourceDrawerOpen.value = false;
    pilotSourceRevertMode.value = false;
    pilotStageRemark.value = '';
    pilotStageConfirmed.value = false;
    pilotSourceReload.value += 1;

  } catch (error) {
    pilotStageError.value =
      error.message || 'Unable to save department action.';
  } finally {
    pilotStageBusy.value = false;
  }
}

async function savePilotSourceExtra(action) {
  if (pilotStageBusy.value) return;

  pilotStageError.value = '';
  pilotStageNotice.value = '';

  const stage = action === 'complete'
    ? 'assembly'
    : pilotSelectedStage.value;

  const remark = String(pilotStageRemark.value || '').trim();

  const payload = {
    action,
    stage,
    remark
  };

  if (action === 'revert') {
    if (!pilotCanRevertStage(stage)) {
      pilotStageError.value =
        'Revert completed downstream stages first.';
      return;
    }

    if (!remark) {
      pilotStageError.value = 'Revert reason is required.';
      return;
    }
  } else {
    const raw = String(pilotStageQty.value || '').trim();
    const qty = Number(raw);
    const planned = Number(
      pilotSourceJourney.value?.fg?.calculated_fg_qty
    );

    if (!pilotAssemblyReady.value) {
      pilotStageError.value =
        'Complete Production SFG and QC1 first.';
      return;
    }

    if (
      !/^[1-9]\d*$/.test(raw)
      || !Number.isSafeInteger(qty)
      || qty !== planned
    ) {
      pilotStageError.value =
        'Enter the verified planned quantity of '
        + planned + ' Nos.';
      return;
    }

    if (!pilotStageConfirmed.value) {
      pilotStageError.value =
        'Confirm actual Assembly completion.';
      return;
    }

    payload.qty = qty;
    payload.confirmed = true;
  }

  pilotStageBusy.value = true;

  try {
    const response = await fetch(
      '/api/dispatch-planning/source-fg-action/4452',
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(payload)
      }
    );

    const result = await response.json().catch(() => ({}));

    if (!response.ok || !result.success) {
      throw new Error(
        result.error || 'Unable to save department action'
      );
    }

    pilotSourceDrawerOpen.value = false;
    pilotSourceRevertMode.value = false;
    pilotStageRemark.value = '';
    pilotStageConfirmed.value = false;

    // Reload authoritative saved states and audit history.
    pilotSourceReload.value += 1;

  } catch (error) {
    pilotStageError.value =
      error.message || 'Unable to save department action.';
  } finally {
    pilotStageBusy.value = false;
  }
}

async function savePilotSourceStage() {
  const stage = pilotNextStage.value;

  if (pilotStageBusy.value || !stage) return;

  pilotStageError.value = '';
  pilotStageNotice.value = '';

  const qtyText = String(pilotStageQty.value || '').trim();
  const qty = Number(qtyText);
  const planned = Number(
    pilotSourceJourney.value?.fg?.calculated_fg_qty
  );

  if (
    !/^[1-9]\d*$/.test(qtyText) ||
    !Number.isSafeInteger(qty) ||
    qty !== planned
  ) {
    pilotStageError.value =
      'Enter the full pilot quantity: ' + planned + ' Nos.';
    return;
  }

  if (!pilotStageConfirmed.value) {
    pilotStageError.value =
      'Confirm the actual department activity before saving.';
    return;
  }

  pilotStageBusy.value = true;

  try {
    const response = await fetch(
      '/api/dispatch-planning/source-fg-stage/4452',
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          stage,
          qty,
          confirmed: true,
          remark: String(pilotStageRemark.value || '').trim()
        })
      }
    );

    const result = await response.json().catch(() => ({}));

    if (!response.ok || !result.success) {
      throw new Error(result.error || 'Unable to save stage');
    }

    pilotStageNotice.value =
      pilotNextStageLabel.value + ' saved successfully.';

    pilotStageConfirmed.value = false;
    pilotStageRemark.value = '';

    // Reload saved statuses and audit history from the API.
    pilotSourceReload.value += 1;
    pilotSourceDrawerOpen.value = false;

  } catch (error) {
    pilotStageError.value =
      error.message || 'Department entry could not be saved.';
  } finally {
    pilotStageBusy.value = false;
  }
}

let pilotSourceRequest = 0;

watch(
  () => [props.sourceOnly, props.sourceRecord?.source_id, pilotSourceReload.value],
  async ([sourceOnly, sourceId]) => {
    const requestId = ++pilotSourceRequest;

    pilotSourceJourney.value = null;
    pilotSourceError.value = '';

    if (!sourceOnly || Number(sourceId) !== 4452) {
      pilotSourceLoading.value = false;
      return;
    }

    pilotSourceLoading.value = true;

    try {
      const response = await fetch(
        '/api/dispatch-planning/source-fg-journey/4452',
        {
          credentials: 'same-origin',
          cache: 'no-store'
        }
      );

      const result = await response.json();

      if (!response.ok || !result.success) {
        throw new Error(result.error || 'Source journey unavailable');
      }

      if (requestId !== pilotSourceRequest) return;

      if (!result.fg || !result.journey) {
        throw new Error('Incomplete source journey response');
      }

      pilotSourceJourney.value = result;
    } catch (error) {
      if (requestId === pilotSourceRequest) {
        pilotSourceError.value =
          error.message || 'Unable to load uploaded WO journey';
      }
    } finally {
      if (requestId === pilotSourceRequest) {
        pilotSourceLoading.value = false;
      }
    }
  },
  { immediate: true }
);

</script>

<template>
  <div class="nmtg-fgj">
    <!-- Main page owns the Traceability header -->


    <!-- NMTG_SHARED_SOURCE_JOURNEY_V1 -->
    <!-- This branch uses the real Journey component styling.
         No JMS item ID or write actions are supplied. -->
    
    <!-- NMTG_SOURCE_FG_NATIVE_TIMELINE_V2 -->
    <template v-if="sourceOnly && Number(sourceRecord.source_id) === 4452">
      <section v-if="pilotSourceLoading" class="nmtg-fgj-panel">
        Loading uploaded WO journey...
      </section>

      <section v-else-if="pilotSourceError" class="nmtg-fgj-panel">
        {{ pilotSourceError }}
      </section>

      <template v-else-if="pilotSourceJourney">
        

<!-- NMTG_SOURCE_SHARED_NATIVE_DRAWER_V1: native drawer reused -->


<div class="nmtg-fgj-source-shared">
          <FGDepartmentJourney
            :fg="pilotSourceJourney.fg"
            :journey="pilotSourceJourney.journey"
            :loading="false"
            :source-only="false"
            :source-components="pilotSourceJourney.sfg_components"
            @source-saved="pilotSourceReload += 1"
          />
        </div>
      </template>
    </template>

    <template v-else-if="sourceOnly">

      <section class="nmtg-fgj-current-banner">
        <div class="nmtg-fgj-current-banner-icon">
          <i class="pi pi-info-circle"></i>
        </div>
        <div class="nmtg-fgj-current-banner-info">
          <span>CURRENT FG STAGE</span>
          <strong>Not verified in JMS</strong>
          <small>
            The uploaded report does not establish production progress.
          </small>
        </div>
        <span class="nmtg-fgj-current-phase">
          Source only
        </span>
      </section>

      <section class="nmtg-fgj-panel">
        <div class="nmtg-fgj-section-head">
          <div>
            <span class="nmtg-fgj-eyebrow">
              SELECTED FINISHED GOODS
            </span>
            <h2>{{ sourceRecord.item_description || '-' }}</h2>
          </div>

          <div class="nmtg-fgj-inline-qty">
            <div class="nmtg-fgj-inline-qty-heading">
              <i class="pi pi-box"></i>
              <span>UPLOADED QUANTITY</span>
            </div>
            <strong class="nmtg-fgj-inline-qty-value">
              {{ sourceRecord.wo_qty || sourceRecord.due_qty || '-' }}
              Nos.
            </strong>
          </div>
        </div>

        <div class="nmtg-fgj-info-grid">
          <div>
            <span>Sales Order</span>
            <strong>{{ sourceRecord.so_no || '-' }}</strong>
          </div>
          <div>
            <span>Work Order</span>
            <strong>{{ sourceRecord.work_order_no || '-' }}</strong>
          </div>
          <div>
            <span>Customer</span>
            <strong>
              {{ ['PEND W.O QTY', 'PARTY NAME'].includes(
                   String(sourceRecord.customer_name || '')
                     .trim().toUpperCase()
                 ) ? '-' : (sourceRecord.customer_name || '-') }}
            </strong>
          </div>
          <div>
            <span>Parent Code</span>
            <strong>{{ sourceRecord.item_code || '-' }}</strong>
          </div>
          <div>
            <span>Delivery Date</span>
            <strong>{{ sourceRecord.delivery_date || '-' }}</strong>
          </div>
          <div>
            <span>SO Date</span>
            <strong>{{ sourceRecord.so_date || '-' }}</strong>
          </div>
          <div>
            <span>WO Date</span>
            <strong>{{ sourceRecord.wo_date || '-' }}</strong>
          </div>
          <div>
            <span>Size</span>
            <strong>{{ sourceRecord.size || '-' }}</strong>
          </div>
          <div>
            <span>SO Quantity</span>
            <strong>
              {{ sourceRecord.so_qty || sourceRecord.due_qty || '-' }}
            </strong>
          </div>
          <div>
            <span>WO Quantity</span>
            <strong>{{ sourceRecord.wo_qty || '-' }}</strong>
          </div>
          <div>
            <span>Pending WO Quantity</span>
            <strong>{{ sourceRecord.pending_wo_qty || '-' }}</strong>
          </div>
        </div>
      </section>

      <section class="nmtg-fgj-panel">
        <div class="nmtg-fgj-section-head">
          <div>
            <span class="nmtg-fgj-eyebrow">DEPARTMENT ROUTE</span>
            <h2>FG Department Timeline</h2>
            <p>
              Department status cannot be verified without a JMS FG record.
            </p>
          </div>
          <div class="nmtg-fgj-progress-summary">
            <strong>Not available</strong>
          </div>
        </div>

        <div class="nmtg-fgj-route-scroll">
          <div class="nmtg-fgj-route">
            <template
              v-for="(stage, index) in [
                'Production SFG Status',
                'Quality Check 1',
                'Assembly + Box Pack',
                'Wooden Box Pack',
                'Store',
                'Sales',
                'Dispatch'
              ]"
              :key="stage"
            >
              <div class="nmtg-fgj-stage-shell">
                <div
                  class="nmtg-fgj-stage state-skipped"
                  style="cursor:default"
                >
                  <div class="nmtg-fgj-stage-top">
                    <span>D{{ index + 1 }}</span>
                    <i class="pi pi-minus-circle"></i>
                  </div>
                  <strong>{{ stage }}</strong>
                  <span class="nmtg-fgj-chip">
                    Not verified
                  </span>
                  <span class="nmtg-fgj-stage-status">
                    No JMS status available
                  </span>
                </div>
              </div>

              <span
                v-if="index < 6"
                class="nmtg-fgj-connector"
              >
                <i class="pi pi-angle-right"></i>
              </span>
            </template>
          </div>
        </div>
      </section>

      <section
        class="nmtg-fgj-panel nmtg-fgj-sfg-entry-panel"
      >
        <div class="nmtg-fgj-section-head">
          <div>
            <span class="nmtg-fgj-eyebrow">
              PRODUCTION SFG
            </span>
            <h2>SFG Job Card Entry</h2>
          </div>
        </div>

        <p style="color:#64748b;font-size:13px">
          SFG Job Card Entry is unavailable because this
          uploaded record has no verified JMS FG identity.
          No Job Card or production movement will be created.
        </p>
      </section>
    </template>

    <div v-else-if="loading" class="nmtg-fgj-panel">
      Loading FG journey...
    </div>

    <template v-else>
      
        <section v-if="!unlinkedImportedSo" class="nmtg-fgj-current-banner"
                 aria-label="Current finished goods stage">
          <div class="nmtg-fgj-current-banner-icon">
            <i class="pi pi-map-marker"></i>
          </div>

          <div class="nmtg-fgj-current-banner-info">
            <span>CURRENT FG STAGE</span>
            <strong>{{ currentFgStage.label }}</strong>
            <small>
              {{ currentFgStageName }} - Automatically calculated
              from saved progress
            </small>
          </div>

          <span class="nmtg-fgj-current-phase">
            {{
              currentFgStage.phase === 'completed'
                ? 'Completed'
                : currentFgStage.phase === 'progress'
                  ? 'In Progress'
                  : currentFgStage.phase === 'action'
                    ? 'Action Required'
                    : 'Waiting'
            }}
          </span>
        </section>

        <!-- FG PRODUCT INFORMATION -->
      <section class="nmtg-fgj-panel" aria-label="Selected Finished Goods">
        <div class="nmtg-fgj-section-head">
          <div>
            <span class="nmtg-fgj-eyebrow">SELECTED FINISHED GOODS</span>
            <h2>{{ valueOrDash(fg.assembly_name || importedSo?.item_description || importedSo?.item_code) }}</h2>
            <p v-if="importedSo?.size">{{ importedSo.size }}</p>
            <p v-if="unlinkedImportedSo">A verified JMS FG link is required before stage actions can be saved.</p>
            <p v-if="nativeAssemblyMissing">The linked JMS FG needs an assembly name before stage actions can be saved.</p>
          </div>
          
        
<!-- NMTG_FG_QTY_INSIDE_PRODUCT_CARD_V1 -->
        <div v-if="!unlinkedImportedSo" class="nmtg-fgj-inline-qty">
          <div class="nmtg-fgj-inline-qty-heading">
            <i class="pi pi-box" aria-hidden="true"></i>
            <span>{{ fg.source_only ? 'UPLOADED WO QTY' : 'PLANNED FG QTY' }}</span>
          </div>

          <strong
            v-if="fg.calculated_fg_qty !== null
              && fg.calculated_fg_qty !== undefined
              && ['OK', 'UPLOADED_SOURCE'].includes(fg.fg_qty_status)"
            class="nmtg-fgj-inline-qty-value"
          >
            {{ fg.calculated_fg_qty }} Nos.
          </strong>

          <strong
            v-else
            class="nmtg-fgj-inline-qty-unverified"
          >
            Verification Required
          </strong>

          <div
            v-if="(fg.fg_qty_warnings || []).length"
            class="nmtg-fgj-inline-qty-warnings"
          >
            <div
              v-for="(warning, index) in fg.fg_qty_warnings"
              :key="index"
            >
              <i
                class="pi pi-exclamation-triangle"
                aria-hidden="true"
              ></i>
              {{ warning }}
            </div>
          </div>
        </div>
</div>

        <div class="nmtg-fgj-info-grid">


          <div>
            <span>Sales Order</span>
            <strong>{{ valueOrDash(unlinkedImportedSo ? importedSo.so_no : fg.so_no) }}</strong>
          </div>
          <div v-if="!unlinkedImportedSo || importedSo.work_order_no">
            <span>Work Order</span>
            <strong>{{ valueOrDash(fg.work_order_no || importedSo?.work_order_no) }}</strong>
          </div>
          <div>
            <span>Customer</span>
            <strong>{{ valueOrDash(unlinkedImportedSo ? importedSo.customer_name : fg.customer_name) }}</strong>
          </div>
          <div v-if="!unlinkedImportedSo || importedSo.item_code">
            <span>{{ unlinkedImportedSo ? 'Item Code' : 'Parent Code' }}</span>
            <strong>{{ valueOrDash(unlinkedImportedSo ? importedSo.item_code : fg.parent_code) }}</strong>
          </div>
          <div>
            <span>Delivery Date</span>
            <strong>{{ valueOrDash(unlinkedImportedSo ? importedSo.delivery_date : fg.delivery_date) }}</strong>
          </div>
          <div v-if="importedSo && !unlinkedImportedSo && importedSo.so_no !== fg.so_no">
            <span>Imported Sales Order</span>
            <strong>{{ valueOrDash(importedSo.so_no) }}</strong>
          </div>
          <div v-if="importedSo?.customer_name && !unlinkedImportedSo && importedSo.customer_name !== fg.customer_name">
            <span>Imported Customer</span>
            <strong>{{ valueOrDash(importedSo.customer_name) }}</strong>
          </div>
          <div v-if="importedSo?.work_order_no && fg.work_order_no && importedSo.work_order_no !== fg.work_order_no">
            <span>Imported Work Order</span>
            <strong>{{ importedSo.work_order_no }}</strong>
          </div>
          <div v-if="importedSo?.delivery_date && !unlinkedImportedSo && importedSo.delivery_date !== fg.delivery_date">
            <span>Imported Delivery Date</span>
            <strong>{{ valueOrDash(importedSo.delivery_date) }}</strong>
          </div>
          <div v-for="[label, value] in [
            ['SO Date', importedSo?.so_date],
            ['WO Date', importedSo?.wo_date],
            ['Uploaded WO Quantity', importedSo?.wo_qty],
            ['Pending WO Quantity', importedSo?.pending_wo_qty],
            ['Pending SO Quantity', importedSo?.pending_so_qty],
            ['SO Quantity', importedSo?.so_qty],
            ['Due Quantity', importedSo?.due_qty]
          ].filter(([, value]) => value != null && value !== '')" :key="label">
            <span>{{ label }}</span>
            <strong>{{ value }}</strong>
          </div>
          <div v-if="showImportedRate && importedSo?.unit_rate != null">
            <span>Rate</span>
            <strong>{{ valueOrDash(importedSo.unit_rate) }}</strong>
          </div>
          <div v-if="!fg.source_only && journey.movement_route && journey.movement_route !== 'Undecided'">
            <span>Actual Movement</span>
            <strong>{{ journey.movement_route }}</strong>
          </div>
        </div>
        <p v-if="importedSo" class="nmtg-fgj-import-source">
          {{ importedSo.source_filename || importedSo.source }}
          {{ importedSo.batch_id ? ' · Batch ' + importedSo.batch_id : '' }} ·
          {{ importedSo.source_sheet ? importedSo.source_sheet + ' · ' : '' }}Row {{ importedSo.source_row }}
        </p>
      </section>

      <!-- DEPARTMENT JOURNEY -->
      <section class="nmtg-fgj-panel">
        <div class="nmtg-fgj-section-head">
          <div>
            <span class="nmtg-fgj-eyebrow">DEPARTMENT ROUTE</span>
            <h2>FG Department Timeline</h2>
            <p v-if="unlinkedImportedSo">No verified department progress is available for this record.</p>
            
          </div>
          <div v-if="!unlinkedImportedSo" class="nmtg-fgj-progress-summary">
            <strong>{{ progressPercent }}%</strong>
            <span>{{ completedCount }} of {{ applicableCount }} visible stages completed</span>
          </div>
        </div>

        <div v-if="!unlinkedImportedSo" class="nmtg-fgj-progress">
          <span :style="{ width: progressPercent + '%' }"></span>
        </div>

        <div v-if="!unlinkedImportedSo" class="nmtg-fgj-legend">
                  <span><i class="completed"></i> Done</span>
                  <span><i class="progress"></i> In Progress</span>
                  <span><i class="pending"></i> Pending</span>
                  <span><i class="na"></i> Not Applicable</span>
          
          
        </div>

        <div class="nmtg-fgj-route-scroll">
          <div class="nmtg-fgj-route">
            <template v-for="(department, index) in timelineDepartments"
                      :key="department.key">
                            <div
                class="nmtg-fgj-stage-shell"
                :class="{ 'is-ppc': department.key === 'ppc' }"
              >
<button
                type="button"
                class="nmtg-fgj-stage"
                :class="[
                  'state-' + department.state,
                  {
                     selected: selectedDepartment === department.key,
                     'is-dispatch': department.key === 'dispatch',
                     'is-current': (
                         journey.partial_quantity?.active
                           ? department.state === 'progress'
                           : firstOpenKey === department.key
                       )
                       && department.state !== 'blocked'
                       && department.state !== 'completed'
                   }
                ]"
                :disabled="unlinkedImportedSo"
                @click="selectFgDepartment(department.key)"
              >
                <div class="nmtg-fgj-stage-top">
                  <span>D{{ department.number }}</span>
                  <i :class="statusIcon(department.state)"></i>
                </div>
                <strong>{{ department.title }}</strong>
                <small>{{ department.subtitle }}</small>
                  <span class="nmtg-fgj-chip" :class="'chip-' + department.state">
                    {{ unlinkedImportedSo ? 'Unavailable' : stateChip(department.state) }}
                  </span>
                <span v-if="!unlinkedImportedSo" class="nmtg-fgj-stage-status">
                  {{ department.label }}
                </span>
                <span
                  v-if="!unlinkedImportedSo && ['assembly', 'assembly_qc', 'packaging', 'wooden_packing'].includes(department.key)"
                  class="nmtg-fgj-recorded-qty"
                  :style="journey.partial_quantity?.active
                    ? {
                        fontSize: '13px',
                        fontWeight: '800',
                        lineHeight: '1.3',
                        padding: '7px 9px'
                      }
                    : {}"
                >
                  {{ stageQuantityText(department) }}
                </span>
                <span
                  v-if="department.key === 'dispatch' && fgPendingRouteQty('Direct Dispatch Pending') > 0"
                  style="display:block;margin-top:6px;padding:6px 8px;border-radius:7px;background:#eff6ff;color:#1d4ed8;font-size:13px;font-weight:800"
                >
                  Pending Dispatch:
                  {{ fgPendingRouteQty('Direct Dispatch Pending') }} Nos.
                </span>
              </button>
                <!-- NMTG_PPC_INLINE_LAYOUT_V6 -->


                <!-- NMTG_PPC_JC_LINK_V1 -->
                
                
              </div>
              <span v-if="index < departments.length - 1"
                    class="nmtg-fgj-connector">
                <i class="pi pi-angle-right"></i>
              </span>
            </template>


          </div>
        </div>
      </section>


      <!-- NMTG_FG_LAST_SFG_MOVEMENT_V1 -->
      <section class="nmtg-fgj-panel" aria-label="FG Movement History">
        <div class="nmtg-fgj-section-head">
          <div>
            <span class="nmtg-fgj-eyebrow">TRACEABILITY</span>
            <h2>FG Movement History</h2>
            <p>Latest genuine stage for each SFG JC; recorded FG movements and actions.</p>
          </div>
          <strong>{{ movementHistory.length }} entries</strong>
        </div>

        <div v-if="!movementHistory.length" style="color:#64748b;padding:12px 0">
          No verified movement history recorded.
        </div>

        <div
          v-for="entry in movementHistory"
          :key="entry.key"
          style="padding:12px 0;border-bottom:1px solid #e2e8f0;display:grid;gap:5px"
        >
          <div style="display:flex;align-items:center;gap:9px;flex-wrap:wrap">
            <span style="font-size:11px;font-weight:800;color:#2563eb">
              {{ entry.kind }}
            </span>
            <strong style="color:#0f172a">{{ entry.title }}</strong>
          </div>

          <div style="display:flex;gap:15px;flex-wrap:wrap;font-size:12px;color:#475569">
            <span><strong>{{ entry.reference }}</strong></span>
            <span v-if="entry.item_code">SFG: {{ entry.item_code }}</span>
            <span v-if="entry.qty !== null && entry.qty !== undefined">
              Qty: <strong>{{ entry.qty }} Nos.</strong>
            </span>
            <span v-if="entry.detail">{{ entry.detail }}</span>
          </div>

          <div style="font-size:12px;color:#475569">
            <i class="pi pi-user"></i>
            {{ entry.person || 'Not recorded' }}
            <span style="margin-left:12px">
              <i class="pi pi-clock"></i>
              {{ entry.at || 'Not recorded' }}
            </span>
          </div>
        </div>
      </section>

      <template v-if="!unlinkedImportedSo">
      <!-- NMTG_SFG_FULLWIDTH_LAYOUT_DEV_V1 -->
      <section
        v-if="!hasImportWorkflow && departments.some(d => d.key === 'ppc')"
        class="nmtg-fgj-panel nmtg-fgj-sfg-entry-panel"
        aria-label="SFG Job Card Entry"
      >
        <div class="nmtg-fgj-section-head">
          <div>
            <span class="nmtg-fgj-eyebrow">PRODUCTION SFG</span>
            <h2>SFG Job Card Entry</h2>
            <p>Enter Job Cards against the actual SFG components of this FG.</p>
          </div>
          <span class="nmtg-fgj-sfg-entry-count">
            {{ fg.source_only ? sourceComponents.length : ppcBomComponents.length }} SFG Components
          </span>
        </div>


<!-- NMTG_SOURCE_FG_DISPLAY_CLEANUP_V2 -->
<div v-if="fg.source_only" class="nmtg-fgj-jc-bom">
  <div
    v-for="component in sourceComponents"
    :key="component.child_code"
    class="nmtg-fgj-jc-bom-item"
  >
    <div>
      <strong>{{ component.item_name || component.child_code }}</strong>
      <span>
        {{ component.child_code }}
        | BOM Qty: {{ component.bom_quantity }}
      </span>
    </div>
  </div>
  <small v-if="!sourceComponents.length">
    No production SFG components found in BOM.
  </small>
</div>

<form v-else
  class="nmtg-fgj-jc-inline-v6 nmtg-fgj-jc-bom nmtg-fgj-sfg-entry-form"
  @submit.prevent.stop="savePpcJcLink"
  @click.stop
  @keydown.stop
>
  <div class="nmtg-fgj-jc-bom-heading">SFG Job Cards</div>
  <small v-if="ppcBomLoading" class="nmtg-fgj-jc-bom-status">Loading FG BOM...</small>
  <small v-else-if="ppcBomError" class="nmtg-fgj-jc-feedback-v6 is-error">{{ ppcBomError }}</small>
  <small v-else-if="!ppcBomComponents.length" class="nmtg-fgj-jc-bom-status">
    No Make/Nos. SFG components found for this FG Item Code. Check the BOM.
  </small>
  <template v-else>
    <div v-for="(component, index) in ppcBomComponents"
         :key="component.child_code" class="nmtg-fgj-jc-bom-item">
      <label :for="'nmtg-sfg-jc-' + fg.item_id + '-' + index">
        <strong>{{ component.item_name || component.child_code }}</strong>
        <span>{{ component.child_code }}</span>
      </label>
      <input
        :id="'nmtg-sfg-jc-' + fg.item_id + '-' + index"
        v-model="ppcBomInputs[component.child_code]"
        type="text"
        inputmode="numeric"
        autocomplete="off"
        spellcheck="false"
        placeholder="Job Card No. (comma for multiple)"
        :disabled="ppcJcLinkBusy"
        @keydown.enter.prevent.stop
      />
      <small v-if="component.linked_jcs?.length" class="nmtg-fgj-jc-bom-linked">
        Manually linked: {{ component.linked_jcs.join(', ') }}
      </small>
    </div>
    <button type="submit" class="nmtg-fgj-jc-bom-save"
            :disabled="ppcJcLinkBusy || !ppcBomHasInput">
      <i :class="ppcJcLinkBusy ? 'pi pi-spin pi-spinner' : 'pi pi-check'"></i>
      {{ ppcJcLinkBusy ? 'Validating...' : 'Validate & Link JCs' }}
    </button>
  </template>
  <small v-if="ppcJcLinkMessage" class="nmtg-fgj-jc-feedback-v6"
         :class="{ 'is-error': ppcJcLinkIsError }"
         :role="ppcJcLinkIsError ? 'alert' : 'status'">
    {{ ppcJcLinkMessage }}
  </small>
</form>
      </section>

      <!-- NMTG_FG_PILL_MODAL_V1 -->
<Teleport to="body">
  <div
    v-if="stageModalOpen"
    class="nmtg-ppc-modal-overlay nmtg-fgj-right-drawer-overlay"
    :class="{ 'nmtg-fgj-combined-advance-overlay': completeAndAdvance }"
    @click.self="closeStageModal"
  >
    <section
      class="nmtg-ppc-modal nmtg-fgj-stage-modal nmtg-fgj-right-stage-drawer"
      role="dialog"
      aria-modal="true"
      :class="{ 'nmtg-fgj-verified-drawer': !fg.source_only }"
      :aria-label="selectedStage.title + ' Stage Control'"
    >
      <div class="nmtg-ppc-modal-header">
        <div>
          <h2>{{ selectedStage.title }}</h2>
          <span class="nmtg-fgj-right-status" :class="'state-' + selectedStage.state"><i :class="statusIcon(selectedStage.state)" aria-hidden="true"></i>{{ selectedStage.label }}</span>
          <p
            v-if="!packingStage && ['assembly', 'assembly_qc', 'wooden_packing'].includes(stageKey) && stageIsDone"
            class="nmtg-fgj-modal-recorded-qty"
          >
            {{ stageQuantityText(selectedStage) }}
          </p>
        </div>
        <button
          type="button"
          class="nmtg-ppc-modal-close"
          :disabled="stageBusy"
          @click="closeStageModal"
          aria-label="Close department modal"
        >
          <i class="pi pi-times"></i>
        </button>
      </div>
      <div class="nmtg-fgj-right-meta" aria-label="Sales order and work order">
        <div><span>Sales Order</span><strong>{{ valueOrDash(fg.so_no) }}</strong></div>
        <div><span>Work Order</span><strong>{{ valueOrDash(fg.work_order_no) }}</strong></div>
      </div>
      <div class="nmtg-fgj-stage-modal-body" :class="{ 'nmtg-fgj-stage-is-assembly': stageKey === 'assembly' && stageIsDone }">

        <!-- NMTG_SOURCE_SHARED_NATIVE_DRAWER_V1 -->
        <template v-if="fg.source_only">

          <div class="nmtg-fgj-transition">
            <div>
              <span>Current Department</span>
              <strong>{{ stageLabel }}</strong>
            </div>

            <i class="pi pi-arrow-right" aria-hidden="true"></i>

            <div>
              <span>Next Department</span>
              <strong>{{ sourceNativeNext }}</strong>
            </div>
          </div>

          <div class="nmtg-fgj-operation-panel nmtg-fgj-stage-panel">

            <template v-if="sourceNativeRevert || sourceNativeAction">

              <form @submit.prevent="sourceSubmitNative">

                <div
                  v-if="!sourceNativeRevert"
                  class="nmtg-fgj-modal-qty-grid"
                >
                  <div class="nmtg-fgj-modal-qty-cell">
                    <span>Planned FG Qty</span>
                    <strong>{{ fg.calculated_fg_qty }} Nos.</strong>
                  </div>

                  <div class="nmtg-fgj-modal-qty-cell">
                    <template v-if="sourceNativeNeedsQty">
                      <label>Actual Qty (required)</label>
                      <input
                        v-model="sourceNativeQty"
                        type="number"
                        min="1"
                        step="1"
                        :max="fg.calculated_fg_qty"
                        :disabled="sourceNativeBusy"
                        required
                        style="width:100%;min-height:44px;box-sizing:border-box;padding:9px;border:1px solid #cbd5e1;border-radius:8px"
                      />
                    </template>

                    <template v-else>
                      <span>Current Status</span>
                      <strong>{{ selectedStage.label }}</strong>
                    </template>
                  </div>
                </div>

                <label>
                  {{
                    sourceNativeRevert
                      ? 'Revert Reason (required)'
                      : 'Remarks (optional)'
                  }}
                </label>

                <textarea
                  v-model="sourceNativeRemark"
                  rows="2"
                  maxlength="1000"
                  :required="sourceNativeRevert"
                  :disabled="sourceNativeBusy"
                  :placeholder="
                    sourceNativeRevert
                      ? 'Enter reason for reverting'
                      : 'Optional remark for this stage'
                  "
                ></textarea>

                <label
                  v-if="!sourceNativeRevert && sourceNativeNeedsConfirm"
                  style="display:flex;align-items:flex-start;gap:10px;text-transform:none;letter-spacing:normal;font-size:13px"
                >
                  <input
                    v-model="sourceNativeConfirmed"
                    type="checkbox"
                    :disabled="sourceNativeBusy"
                    style="flex:0 0 18px;width:18px;max-width:18px;height:18px;margin:2px 0 0"
                  />
                  <span>
                    I confirm the actual department activity
                    for this quantity.
                  </span>
                </label>

                <div
                  v-if="sourceNativeError"
                  role="alert"
                  class="nmtg-fgj-operation-error"
                >
                  {{ sourceNativeError }}
                </div>

                <div class="nmtg-fgj-modal-actions">
                  <button
                    type="button"
                    class="nmtg-fgj-modal-cancel"
                    :disabled="sourceNativeBusy"
                    @click="
                      sourceNativeRevert
                        ? (sourceNativeRevert = false)
                        : (stageModalOpen = false)
                    "
                  >
                    Cancel
                  </button>

                  <button
                    type="submit"
                    class="nmtg-fgj-operation-button"
                    :disabled="
                      sourceNativeBusy
                      || (
                        !sourceNativeRevert
                        && sourceNativeNeedsConfirm
                        && !sourceNativeConfirmed
                      )
                    "
                  >
                    <i
                      :class="
                        sourceNativeRevert
                          ? 'pi pi-undo'
                          : 'pi pi-arrow-right'
                      "
                    ></i>

                    {{
                      sourceNativeBusy ? 'Saving...' :
                      sourceNativeRevert ? 'Confirm Revert' :
                      sourceNativeAction === 'start'
                        ? 'Start Wooden Box Pack' :
                      sourceNativeAction === 'receive'
                        ? 'Confirm Store Receipt' :
                      sourceNativeAction === 'approve'
                        ? 'Approve ' + stageLabel :
                      sourceNativeAction === 'complete'
                        ? 'Complete Assembly' :
                        'Save'
                    }}
                  </button>
                </div>
              </form>
            </template>

            <div
              v-else
              class="nmtg-fgj-operation-hint"
            >
              No further action is available at this stage.
            </div>

            <button
              v-if="sourceNativeCanRevert && !sourceNativeRevert"
              type="button"
              class="nmtg-fgj-operation-button nmtg-fgj-revert-button"
              style="margin-top:14px"
              @click="
                sourceNativeRevert = true;
                sourceNativeRemark = '';
                sourceNativeError = '';
              "
            >
              <i class="pi pi-undo"></i>
              Revert This Stage
            </button>
          </div>

        </template>
        <template v-else>

          <!-- NMTG_FG_PAGE3_STAGE_MODAL_V2 -->
          <div v-if="packingStage" class="nmtg-fgj-modal-qty-grid" aria-label="Box Packing quantities">
            <div class="nmtg-fgj-modal-qty-cell">
              <span>Planned FG Qty</span>
              <strong>{{ fg.fg_qty_status === 'OK' && fg.calculated_fg_qty != null
                ? fg.calculated_fg_qty + ' Nos.' : 'Verification Required' }}</strong>
            </div>
            <div class="nmtg-fgj-modal-qty-cell">
              <span>Actual Packed Qty</span>
              <strong>{{ packedQty == null ? 'Not yet recorded' : packedQty + ' Nos.' }}</strong>
            </div>
            <template v-if="packingLedger || fgPackagingComplete">
              <div class="nmtg-fgj-modal-qty-cell">
                <span>Transferred from Box Packing</span>
                <strong>{{ transferredPackingQty }} Nos.</strong>
              </div>
              <div class="nmtg-fgj-modal-qty-cell">
                <span>Remaining at Box Packing</span>
                <strong>{{ packingAvailable }} Nos.</strong>
              </div>
            </template>
          </div>
          <section v-if="!completeAndAdvance && (combinedPackingStage || (packingStage && (fgPackagingComplete || (hasImportWorkflow && packedQty))))"
                   class="nmtg-fgj-operation-panel"
                   aria-labelledby="fg-next-department">
            <h3 id="fg-next-department">Select Next Department</h3>
              <p v-if="importedSo && !canMoveFg" class="nmtg-fgj-operation-hint" role="status">
                {{ fgAccessLoading || !fgActionAccess.Packaging || fgPackagingComplete || packedQty || packingNeedsReview
                  ? movementBlockReason
                  : 'Enter the actual quantity and complete Box Packing to enable Store or Wooden Box Pack.' }}
              </p>
              <p v-else-if="!fgPackagingComplete && !canMoveFg" class="nmtg-fgj-operation-hint">
                Complete Assembly and Box Packing to confirm the destination.
              </p>
              <form v-if="canMoveFg || (!importedSo && !fgPackagingComplete)"
                    id="fg-destination-form" class="nmtg-fgj-destination-form"
                    @submit.prevent="submitMovement">
                <label for="fg-movement-qty">Actual Transfer Qty</label>
                <input id="fg-movement-qty" v-model="movementQty" type="number" min="1"
                       :max="packingAvailable" step="1" required
                       :readonly="!canEnterPartialMovement" :disabled="movementBusy || !canMoveFg" />
                <div class="nmtg-fgj-destinations" role="radiogroup" aria-label="Select Next Department">
                  <label v-for="choice in routeChoices" :key="choice.value"
                         class="nmtg-fgj-destination-card" :class="{ 'is-selected': movementRoute === choice.value }">
                    <input v-model="movementRoute" type="radio" name="fg-movement-route" :value="choice.value"
                           class="nmtg-fgj-destination-input"
                           :disabled="movementBusy || !canMoveFg"
                           required />
                    <span class="nmtg-fgj-destination-mark" aria-hidden="true"></span>
                    <i :class="choice.icon" class="nmtg-fgj-destination-icon" aria-hidden="true"></i>
                    <span class="nmtg-fgj-destination-copy">
                      <strong>{{ choice.label }}</strong>
                      <small>{{ choice.description }}</small>
                    </span>
                  </label>
                </div>
                <label for="fg-movement-remark">Movement Remarks (optional)</label>
                <textarea id="fg-movement-remark" v-model="movementRemark" rows="2" maxlength="1000"
                          :disabled="movementBusy || !canMoveFg"></textarea>
                <Teleport v-if="stageFooter && canMoveFg" :to="stageFooter">
                  <button type="submit" form="fg-destination-form" class="nmtg-fgj-operation-button"
                          :disabled="movementBusy || !movementRoute || !Number.isSafeInteger(Number(movementQty)) ||
                            Number(movementQty) < 1 || Number(movementQty) > packingAvailable">
                    {{ movementBusy ? 'Saving...' : (combinedPackingStage ? 'Confirm Advancement' : 'Confirm Transfer') }}
                  </button>
                </Teleport>
              </form>
            <p v-else-if="!importedSo" class="nmtg-fgj-operation-hint">{{ movementBlockReason }}</p>
            <p v-if="movementError" class="nmtg-fgj-operation-error" role="alert">{{ movementError }}</p>
          </section>
          <div v-if="canHandOffWoodenPacking" class="nmtg-fgj-operation-panel">
            <button type="button" class="nmtg-fgj-operation-button"
                    :disabled="woodenHandoffBusy || stageBusy" @click="advanceWoodenPackingToDispatch">
              {{ woodenHandoffBusy ? 'Saving...' : 'Advance to Dispatch' }}
            </button>
            <p v-if="woodenHandoffError" class="nmtg-fgj-operation-error" role="alert">{{ woodenHandoffError }}</p>
          </div>
          <div class="nmtg-fgj-transition" v-if="stageNextLabel && !(combinedPackingStage && fgPackagingComplete)">
            <div>
              <span>Current Department</span>
              <strong>{{ stageLabel }}</strong>
            </div>
            <i class="pi pi-arrow-right" aria-hidden="true"></i>
            <div>
              <span>Next Department</span>
              <strong>{{ stageNextLabel }}</strong>
            </div>
          </div>

<!-- NMTG_FG_STAGE_FLOW_UI_V1 -->
          <div v-if="!stageIsTerminal && stageKey !== 'store' && (completeAndAdvance || !(packingStage && fgPackagingComplete))"
               class="nmtg-fgj-operation-panel nmtg-fgj-stage-panel">
            <div v-if="stageKey === 'sales'" class="nmtg-fgj-operation-hint">
              Record billing quantities from the Billing column in Dispatch Planning Records.
            </div>
            <div v-else-if="stageIsDerived" class="nmtg-fgj-operation-hint">
              This status is derived automatically from SFG Job Card progress.
              Manual advance and revert are not available.
            </div>

            <div v-else-if="fgAccessLoading" class="nmtg-fgj-operation-hint">
              Checking department access...
            </div>

            <div v-else-if="!stageCanAct && !stageCanNext" class="nmtg-fgj-operation-hint">
              <template v-if="stageKey === 'wooden_packing'">
                Wooden Packing action is not yet enabled.
              </template>
              <template v-else>
                View only. {{ stageLabel }} department access required.
              </template>
            </div>

            <template v-else>
              <template v-if="stageCanNext">
                <template v-if="stageNeedsQty">
                  <div class="nmtg-fgj-modal-qty-grid" :class="{ 'nmtg-fgj-single-qty': packingStage }">
                    <div v-if="trackedWoodenPacking" class="nmtg-fgj-modal-qty-cell">
                      <span>Available Wooden Packing Qty</span>
                      <strong>{{ woodenPackingAvailable }} Nos.</strong>
                    </div>
                    <div v-else-if="!packingStage" class="nmtg-fgj-modal-qty-cell">
                      <span>Planned FG Qty</span>
                      <strong>
                        {{ fg.fg_qty_status === 'OK'
                          && fg.calculated_fg_qty != null
                            ? fg.calculated_fg_qty + ' Nos.'
                            : 'Verification Required' }}
                      </strong>
                    </div>
                    <div class="nmtg-fgj-modal-qty-cell">
                      <label for="fg-stage-actual-qty">
                        {{ completeAndAdvance || (importedSo && combinedPackingStage && !packingOnly && !sourceOptions.packaging)
                          ? 'Actual Assembly + Box Packing Qty (required)'
                          : packingOnly ? 'Actual Box Packing Qty (required)' : 'Actual Qty (required)' }}
                      </label>
                      <input
                        id="fg-stage-actual-qty"
                        v-model="stageQty"
                        type="number"
                        min="1"
                        :max="completeAndAdvance ? combinedQtyLimit : hasImportWorkflow ? importedStageLimit : packingOnly && fgPartialActive ? packingTotal
                          : assemblyPartialMode ? (assemblyAvailable ?? 0) : 1000000"
                        step="1"
                        inputmode="numeric"
                        placeholder="Enter quantity"
                        :disabled="stageBusy"
                      />
                    </div>
                  </div>
                  <p v-if="!completeAndAdvance && !hasImportWorkflow && (packingOnly || restoreCombinedPacking) && fgPartialActive" class="nmtg-fgj-operation-hint">
                    Record {{ packingTotal }} Nos. including any quantity already transferred.
                  </p>
                  <div
                    v-if="!completeAndAdvance && !hasImportWorkflow && assemblyPartialMode && !packingOnly && !restoreCombinedPacking"
                    class="nmtg-fgj-operation-hint"
                    style="margin-bottom:12px;padding:14px 16px;background:#eff6ff;border:1px solid #bfdbfe;border-radius:10px;color:#1e3a8a"
                  >
                    <strong style="display:block;font-size:23px;font-weight:800;line-height:1.35;color:#1d4ed8;margin-bottom:4px">
                      Available at Assembly: {{ assemblyAvailable ?? 0 }} Nos.
                    </strong>
                    <div>
                      Enter the quantity to advance.
                      Remaining quantity stays at Assembly.
                    </div>
                  </div>
                </template>
                <template v-if="stageKey === 'assembly_qc'">
                  <div class="nmtg-fgj-qc2-label">
                    QC2 Inspection Decision (required)
                  </div>
                  <div class="nmtg-fgj-qc2-options"
                       role="radiogroup"
                       aria-label="QC2 Inspection Decision">
                    <label
                      v-for="decision in ['Approved', 'On Hold', 'Rejected']"
                      :key="decision"
                      class="nmtg-fgj-qc2-option"
                      :class="{ 'is-selected': qc2Decision === decision }"
                    >
                      <input
                        v-model="qc2Decision"
                        type="radio"
                        name="qc2-inspection-decision"
                        :value="decision"
                        :disabled="stageBusy"
                      />
                      <span class="nmtg-fgj-qc2-dot"
                            aria-hidden="true"></span>
                      <span>{{ decision }}</span>
                    </label>
                  </div>
                </template>
                <template v-if="completeAndAdvance">
                  <h3 id="fg-complete-destination">Select Next Department</h3>
                  <div class="nmtg-fgj-destinations" role="radiogroup" aria-labelledby="fg-complete-destination">
                    <label v-for="choice in routeChoices" :key="choice.value"
                           class="nmtg-fgj-destination-card" :class="{ 'is-selected': movementRoute === choice.value }">
                      <input v-model="movementRoute" type="radio" name="fg-movement-route" :value="choice.value"
                             class="nmtg-fgj-destination-input"
                             :disabled="stageBusy" />
                      <span class="nmtg-fgj-destination-mark" aria-hidden="true"></span>
                      <i :class="choice.icon" class="nmtg-fgj-destination-icon" aria-hidden="true"></i>
                      <span class="nmtg-fgj-destination-copy">
                        <strong>{{ choice.label }}</strong>
                        <small>{{ choice.description }}</small>
                      </span>
                    </label>
                  </div>
                </template>
                <label for="fg-stage-remark">
                  {{ stageKey === 'assembly_qc'
                    ? (qc2Decision === 'Approved'
                        ? 'QC2 Inspection Remark (optional)'
                        : 'QC2 Inspection Reason (required)')
                    : 'Remarks (optional)' }}
                </label>
                <textarea
                  id="fg-stage-remark"
                  v-model="stageRemark"
                  rows="2"
                  maxlength="1000"
                  :placeholder="stageKey === 'assembly_qc' && qc2Decision !== 'Approved' ? 'Enter inspection reason' : 'Optional remark for this stage'"
                ></textarea>

                <Teleport v-if="stageFooter" :to="stageFooter" :disabled="!combinedPackingStage">
                  <div class="nmtg-fgj-modal-actions">
                    <button type="button" class="nmtg-fgj-modal-cancel"
                            :disabled="stageBusy" @click="closeStageModal">
                      Cancel
                    </button>
                    <button
                      type="button"
                      class="nmtg-fgj-operation-button"
                      :disabled="stageBusy || (completeAndAdvance && !movementRoute)"
                      @click="submitStageAction('next')"
                    >
                      <i class="pi pi-arrow-right" aria-hidden="true"></i>
                      {{ stageBusy
                        ? 'Saving...'
                        : completeAndAdvance ? 'Complete & Advance'
                        : (stageKey === 'assembly_qc'
                            ? 'Record QC2 Decision'
                            : hasImportWorkflow && combinedPackingStage ? (sourceOptions.packaging ? 'Complete Box Packing' : 'Complete Assembly + Box Packing')
                            : packingOnly ? 'Complete Box Packing'
                            : stageKey === 'assembly' && !restoreCombinedPacking && (fgPartialActive ||
                              (Number(stageQty) > 0 && Number(stageQty) < Number(fg.calculated_fg_qty)))
                              ? (hasImportWorkflow ? 'Complete Assembly' : 'Advance Assembly Quantity')
                            : combinedPackingStage ? 'Complete Assembly + Box Packing'
                            : stageKey === 'wooden_packing' ? 'Complete Wooden Packing'
                            : 'Advance to ' + stageNextLabel) }}
                    </button>
                  </div>
                </Teleport>
              </template>

              <div
                v-if="!stageCanNext"
                class="nmtg-fgj-operation-hint"
              >
                No stage action is available at present.
              </div>
            </template>

            <div
              v-if="stageError"
              class="nmtg-fgj-operation-error"
              role="alert"
            >
              {{ stageError }}
            </div>

            <div
              v-if="stageNotice"
              class="nmtg-fgj-operation-success"
              role="status"
            >
              {{ stageNotice }}
            </div>
          </div>
          <div
            v-if="false && activeOperationDepartment"
            class="nmtg-fgj-operation-panel"
          >
            <div class="nmtg-fgj-operation-heading">
              <i class="pi pi-cog"></i>
              Department Operation
            </div>

            <div class="nmtg-fgj-operation-row">
              <span>Operation Status</span>
              <strong>{{ activeOperationStatus }}</strong>
            </div>

            <div v-if="fgAccessLoading" class="nmtg-fgj-operation-hint">
              Checking department access...
            </div>

            <div
              v-else-if="!operationCanEdit"
              class="nmtg-fgj-operation-hint"
            >
              View only. Department operation access required.
            </div>

            <button
              v-if="false"
              type="button"
              class="nmtg-fgj-operation-button"
              :disabled="fgActionBusy || fgAccessLoading"
              @click="submitInlineFgOperation"
            >
              <i
                :class="nextOperationAction === 'Start'
                  ? 'pi pi-play'
                  : 'pi pi-check-circle'"
              ></i>
              {{ fgActionBusy ? 'Saving...' :
                 nextOperationAction + ' ' + activeOperationDepartment }}
            </button>

            <div
              v-if="fgActionError"
              class="nmtg-fgj-operation-error"
              role="alert"
            >
              {{ fgActionError }}
            </div>

            <div
              v-if="fgActionNotice"
              class="nmtg-fgj-operation-success"
              role="status"
            >
              {{ fgActionNotice }}
            </div>
          </div>

          <section v-if="stageKey === 'store'" class="nmtg-fgj-stage-panel nmtg-fgj-receipt-panel"
                   aria-labelledby="fg-store-receipt-heading">
            <h3 id="fg-store-receipt-heading">Store Receipt</h3>
            <div class="nmtg-fgj-modal-qty-grid">
              <div class="nmtg-fgj-modal-qty-cell">
                <span>Pending Qty</span><strong>{{ storeReceiptPending }} Nos.</strong>
              </div>
              <div class="nmtg-fgj-modal-qty-cell">
                <span>Actual Received Qty</span><strong>{{ storeReceivedQty }} Nos.</strong>
              </div>
            </div>
            <template v-if="!fgStoreReceived">
              <label for="fg-store-partial-qty">Actual Received Qty (required)</label>
              <input id="fg-store-partial-qty" v-model="pqStoreQty" type="number" min="1"
                     :max="storeReceiptPending" step="1" inputmode="numeric" placeholder="Enter quantity"
                     :disabled="pqStoreBusy || storeReceiptPending < 1" />
              <label for="fg-store-partial-remark">Receipt Remarks (optional)</label>
              <textarea id="fg-store-partial-remark" v-model="pqStoreRemark" rows="2"
                        maxlength="1000" :disabled="pqStoreBusy"></textarea>
            </template>
            <Teleport v-if="stageFooter" :to="stageFooter">
              <p v-if="storeReceiptMessage" id="fg-store-receipt-reason"
                 :class="{ 'nmtg-fgj-footer-error': pqStoreError }" aria-live="polite">
                {{ storeReceiptMessage }}
              </p>
              <button type="button" class="nmtg-fgj-operation-button"
                      :disabled="pqStoreBusy || !!storeReceiptUnavailable || !!storeQtyError"
                      :aria-describedby="storeReceiptMessage ? 'fg-store-receipt-reason' : undefined"
                      @click="submitPqStoreReceipt">
                {{ pqStoreBusy ? 'Saving...' : 'Confirm Store Receipt' }}
              </button>
            </Teleport>
          </section>

          <div
            v-if="selectedDepartment === 'dispatch'"
            class="nmtg-fgj-final-panel"
          >
            <h3>Actual Dispatch</h3>

            <div
              v-if="fgAlreadyDispatched"
              class="nmtg-fgj-final-hint"
              style="padding:12px;margin-bottom:12px"
            >
              <strong>Actual Dispatch Completed</strong>
              <p>This FG is already dispatched. Further changes are locked.</p>
              <p v-if="props.journey.actual_dispatch?.actual_dispatch_date || props.fg.actual_dispatch_date">
                Actual Dispatch Date:
                {{ props.journey.actual_dispatch?.actual_dispatch_date || props.fg.actual_dispatch_date }}
              </p>
            </div>

            <template v-if="fgCanEditDispatch">
              <label for="fg-actual-dispatch-date">
                Actual Dispatch Date
              </label>

            <DatePicker
              inputId="fg-actual-dispatch-date"
              v-model="fgDispatchCalendarValue"
              dateFormat="dd-mm-yy"
              :manualInput="false"
              :showOnFocus="true"
              :maxDate="fgDispatchMaxDate"
              :disabled="fgFinalBusy"
              showIcon
              iconDisplay="input"
              appendTo="body"
              panelClass="nmtg-fgj-dispatch-date-panel"
              class="nmtg-fgj-dispatch-date"
            />


            <button
              type="button"
              class="nmtg-fgj-operation-button"
              :disabled="fgFinalBusy || fgDispatchAccess.loading || !fgDispatchDate"
              @click="submitFgDispatchInline"
            >
              <i class="pi pi-send"></i>
              {{
                fgFinalBusy
                  ? 'Processing...'
                  : 'Confirm Actual Dispatch'
              }}
            </button>

            <p class="nmtg-fgj-final-hint">
              Actual Dispatch requires all applicable approvals
              and FG traceability clearance.
              Backend safety gates prevent invalid dispatch.
            </p>
            </template>

            <p
              v-if="!fgCanEditDispatch && !fgAlreadyDispatched"
              class="nmtg-fgj-operation-hint"
            >
              {{ fgDispatchAccess.loading
                ? 'Checking Actual Dispatch eligibility...'
                : fgDispatchAccess.error || 'Actual Dispatch is not available.' }}
            </p>
          </div>

          <div
            v-if="selectedDepartment === 'dispatch' && fgFinalError"
            class="nmtg-fgj-operation-error"
            role="alert"
          >
            {{ fgFinalError }}
          </div>

          <div
            v-if="selectedDepartment === 'dispatch' && fgFinalNotice"
            class="nmtg-fgj-operation-success"
            role="status"
          >
            {{ fgFinalNotice }}
          </div>


          <section v-if="reversalStages.length" v-show="completeAndAdvance || showReversal" class="nmtg-fgj-reversal-section"
                   aria-labelledby="fg-reversal-heading">
            <div class="nmtg-fgj-reversal-heading">
              <h3 id="fg-reversal-heading">{{ hasCompletedReversal ? 'Reversal' : 'Stock Returns' }}</h3>
              <button type="button" class="nmtg-fgj-modal-cancel"
                      :aria-expanded="reversalOpen" aria-controls="fg-stage-reversals"
                      @click="reversalOpen = !reversalOpen">
                <i class="pi pi-undo" aria-hidden="true"></i>
                {{ hasCompletedReversal ? (reversalOpen ? 'Hide Revert' : 'Revert')
                  : (reversalOpen ? 'Hide Stock Returns' : 'Return Stock') }}
              </button>
            </div>
            <div v-if="!completeAndAdvance || reversalOpen" id="fg-stage-reversals" v-show="reversalOpen">
              <FGStageRevert
                v-for="[key, label, allowStage] in reversalStages"
                :key="(fg.item_id || sourceRef) + ':' + key"
                :item-id="fg.item_id || sourceRef"
                :preview-url="sourceApi ? sourceApi + '/revert-preview' : ''"
                :stage="key"
                :label="label"
                :allow-stage="allowStage"
                :show-unavailable="completeAndAdvance"
                :revision="journey"
                :save-action="saveFgAction"
                :refresh="refreshRevertedFg"
                @availability="reversalAvailability[key] = $event"
              />
            </div>
          </section>

      <details class="nmtg-fgj-activity-details">
  <summary>Previous activity</summary>
  <div class="nmtg-fgj-activity-content">
    <div><span>Updated By</span><strong>{{ valueOrDash(selectedStage.updated_by) }}</strong></div>
    <div><span>Updated At</span><strong>{{ valueOrDash(selectedStage.updated_at) }}</strong></div>
    <div><span>Previous Remarks</span><strong>{{ valueOrDash(selectedStage.note) }}</strong></div>
  </div>
</details>
        </template>
      </div>
      <footer ref="stageFooter" class="nmtg-fgj-drawer-footer"></footer>
    </section>
  </div>
</Teleport><!-- NMTG_PPC_SIDE_DRAWER_V2 -->
      <Teleport to="body">
        <div
          v-if="ppcDrawerOpen"
          class="nmtg-ppc-modal-overlay nmtg-fgj-right-drawer-overlay"
          @click.self="closePpcDrawer"
        >
          <aside
            class="nmtg-ppc-modal nmtg-fgj-right-ppc-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="SFG Job Card Traceability"
          >
            <div class="nmtg-ppc-modal-header">
              <div>
                <span>Production SFG Status</span>
                <h2>SFG / Job Card Traceability</h2>
                <p>{{ valueOrDash(fg.assembly_name) }}</p>
              </div>

              <button
                type="button"
                class="nmtg-ppc-modal-close"
                aria-label="Close drawer"
                @click="closePpcDrawer"
              >
                <i class="fa fa-times" aria-hidden="true"></i>
              </button>
            </div>

            <div class="nmtg-ppc-modal-summary">
              <span>SO: {{ valueOrDash(fg.so_no) }}</span>
              <span>WO: {{ valueOrDash(fg.work_order_no) }}</span>
              <span>Linked JCs: {{ ppcSfgComponents.length }}</span>
            </div>

            <div
              v-if="ppcSfgGroups.length"
              class="nmtg-ppc-modal-tabs"
              role="tablist"
              aria-label="SFG selection"
            >
              <button
                v-for="(sfg, index) in ppcSfgGroups"
                :key="sfg.key"
                type="button"
                role="tab"
                class="nmtg-ppc-modal-tab"
                :class="{ active: activePpcSfg === sfg.key }"
                :aria-selected="activePpcSfg === sfg.key"
                @click="selectPpcSfg(sfg.key)"
              >
                <strong>SFG {{ index + 1 }}</strong>
                <small>{{ sfg.code }}</small>
                <span>{{ sfg.components.length }} JC</span>
              </button>
            </div>

            <div class="nmtg-ppc-modal-body">
<!-- NMTG_PPC_SFG_COLLAPSIBLE_V2 -->
          <div
            v-if="ppcDrawerOpen"
            class="nmtg-ppc-sfg-container"
          >
            <div class="nmtg-ppc-sfg-title">
              <i class="fa fa-sitemap" aria-hidden="true"></i>
              SFG / Job Card Traceability
            </div>

            <div v-if="ppcSfgLoading" class="nmtg-ppc-sfg-message">
              Loading linked Job Cards...
            </div>

            <div
              v-else-if="ppcSfgError"
              class="nmtg-ppc-sfg-message"
              role="alert"
            >
              {{ ppcSfgError }}
            </div>

            <div
              v-else-if="!ppcSfgComponents.length"
              class="nmtg-ppc-sfg-message"
            >
              No linked Job Cards available.
            </div>

            <div
              v-for="(component, jcIndex) in activePpcSfgComponents"
              :key="ppcJcKey(component, jcIndex)"
              class="nmtg-ppc-jc-card"
              :data-ppc-jc-key="ppcJcKey(component, jcIndex)"
              :class="{
                'nmtg-ppc-jc-found':
                  jcFindMatched === ppcJcKey(component, jcIndex)
              }"
            >
              <button
                type="button"
                class="nmtg-ppc-jc-heading"
                :aria-expanded="Boolean(expandedPpcJcs[ppcJcKey(component, jcIndex)])"
                @click="togglePpcJc(ppcJcKey(component, jcIndex))"
              >
                <span class="nmtg-ppc-jc-heading-text">
                  <strong>JC {{ component.job_card_no }}</strong>
                  <small>
                    {{ component.item_name || component.child_code || '-' }}
                  </small>
                </span>
                <i
                  class="fa"
                  :class="expandedPpcJcs[ppcJcKey(component, jcIndex)]
                    ? 'fa-chevron-up' : 'fa-chevron-down'"
                  aria-hidden="true"
                ></i>
              </button>

              <!-- NMTG_PPC_QUANTITY_UI_V1 -->
              <div class="nmtg-ppc-jc-qty-summary">
                <div>
                  <span>JC Planned</span>
                  <strong>{{ ppcQtyValue(component.jc_planned_qty) }}</strong>
                </div>
                <div>
                  <span>Actual</span>
                  <strong>{{ ppcQtyValue(component.actual_qty) }}</strong>
                </div>
                <div>
                  <span>Pending</span>
                  <strong>{{ ppcQtyValue(component.jc_pending_qty) }}</strong>
                </div>
                <div>
                  <span>Hold</span>
                  <strong>{{ ppcQtyValue(component.jc_hold_qty) }}</strong>
                </div>
                <div>
                  <span>Rejected</span>
                  <strong>{{ ppcQtyValue(component.jc_rejected_qty) }}</strong>
                </div>
              </div>


              <div
                v-if="!component.has_stage_qty_records"
                class="nmtg-ppc-jc-qty-notice"
              >
                <i
                  class="pi pi-info-circle"
                  aria-hidden="true"
                ></i>
                Process quantity records are not available.
                JC-level quantities are shown above.
              </div>
              <div
                v-if="component.has_stage_qty_records
                  && (component.process_timeline || []).filter(
                       p => p.quantity_recorded).length
                     < (component.process_timeline || []).length"
                class="nmtg-ppc-jc-qty-notice"
              >
                <i
                  class="pi pi-info-circle"
                  aria-hidden="true"
                ></i>
                Stage quantities recorded for
                {{ (component.process_timeline || []).filter(
                     p => p.quantity_recorded).length }}
                of {{ (component.process_timeline || []).length }}
                processes. The others have no record.
              </div>

              <div
                v-if="expandedPpcJcs[ppcJcKey(component, jcIndex)]"
                class="nmtg-ppc-jc-processes"
              >
                <div
                  v-for="(process, processIndex) in (component.process_timeline || [])"
                  :key="processIndex"
                  class="nmtg-ppc-process"
                >
                  <div
                    class="nmtg-ppc-process-indicator"
                    :class="'nmtg-ppc-process-' + ppcProcessStatus(process)"
                  >
                    <i
                      class="fa"
                      :class="ppcProcessStatus(process) === 'completed'
                        ? 'fa-check' :
                        ppcProcessStatus(process) === 'current'
                          ? 'fa-circle' : 'fa-clock-o'"
                      aria-hidden="true"
                    ></i>
                  </div>

                  <div class="nmtg-ppc-process-content">
                    <div class="nmtg-ppc-process-top">
                      <strong>
                        {{ processIndex + 1 }}. {{ process.process_name }}
                      </strong>
                      <span
                        class="nmtg-ppc-process-status"
                        :class="'nmtg-ppc-status-' + ppcProcessStatus(process)"
                      >
                        {{ ppcProcessStatus(process) }}
                      </span>
                    </div>

                    <div class="nmtg-ppc-process-times">
                      <span>In: {{ ppcProcessTime(process.in_time) }}</span>
                      <span>Out: {{ ppcProcessTime(process.out_time) }}</span>
                    </div>

                    <div v-if="component.has_stage_qty_records && process.quantity_recorded"
                      class="nmtg-ppc-stage-qty">
                      <template
                        v-if="process.quantity_recorded && process.stage_quantity"
                      >
                        <div>
                          <span>Available</span>
                          <strong>{{ ppcQtyValue(process.stage_quantity.qty_available) }}</strong>
                        </div>
                        <div>
                          <span>Hold</span>
                          <strong>{{ ppcQtyValue(process.stage_quantity.qty_hold) }}</strong>
                        </div>
                        <div>
                          <span>Rejected</span>
                          <strong>{{ ppcQtyValue(process.stage_quantity.qty_rejected) }}</strong>
                        </div>
                        <div>
                          <span>Moved Out</span>
                          <strong>{{ ppcQtyValue(process.stage_quantity.qty_moved_out) }}</strong>
                        </div>
                      </template>

                      <div
                        v-else-if="process.quantity_recorded"
                        class="nmtg-ppc-qty-empty"
                      >
                        Multiple stage records - review required
                      </div>

                      <div
                        v-else
                        class="nmtg-ppc-qty-empty"
                      >
                        Quantity: Not Recorded
                      </div>
                    </div>


                    <div
                      v-if="process.is_subcontract && process.vendor_name"
                      class="nmtg-ppc-process-vendor"
                    >
                      Vendor: {{ process.vendor_name }}
                    </div>
                  </div>
                </div>

                <p
                  v-if="!(component.process_timeline || []).length"
                  class="nmtg-ppc-sfg-message"
                >
                  No saved process timeline.
                </p>
              </div>
            </div>
          </div>


            </div>
          </aside>
        </div>
      </Teleport>


    </template>
    </template>
  </div>

  
</template>

<style scoped>
/* NMTG_FG_DEPARTMENT_JOURNEY_STYLE_V1 */
.nmtg-fgj {
  width: 100%;
  min-width: 0;
  color: var(--dvv-text, #203348);
  font-family: inherit;
}
.nmtg-fgj-panel {
  min-width: 0;
  margin-bottom: 11px;
  padding: 15px;
  border: 1px solid var(--dvv-border, #dfe5ea);
  border-radius: 9px;
  background: var(--dvv-surface, #fff);
}
.nmtg-fgj-section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 15px;
  margin-bottom: 14px;
}
.nmtg-fgj-section-head h2, .nmtg-fgj-current h2 {
  margin: 3px 0 0;
  font-size: 16px;
  font-weight: 650;
}
.nmtg-fgj-section-head p {
  margin: 4px 0 0;
  color: var(--dvv-muted, #7b8794);
  font-size: 12px;
}
.nmtg-fgj-eyebrow {
  display: block;
  color: var(--dvv-muted, #7b8794);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: .035em;
}
.nmtg-fgj-muted {
  color: var(--dvv-muted, #7b8794);
  font-size: 11px;
}
.nmtg-fgj-info-grid {
  display: grid;
  grid-template-columns: repeat(3,minmax(0,1fr));
  gap: 15px;
}
.nmtg-fgj-import-source {
  margin: 0.75rem 0 0;
  font-size: 0.85rem;
  overflow-wrap: anywhere;
}
.nmtg-fgj-info-grid span, .nmtg-fgj-detail span {
  display: block;
  margin-bottom: 4px;
  color: var(--dvv-muted, #7b8794);
  font-size: 10px;
  font-weight: 600;
  text-transform: uppercase;
}
.nmtg-fgj-info-grid strong, .nmtg-fgj-detail strong {
  display: block;
  overflow-wrap: anywhere;
  font-size: 12px;
  font-weight: 600;
}
.nmtg-fgj-progress-summary {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  white-space: nowrap;
}
.nmtg-fgj-progress-summary strong {
  color: var(--dvv-blue, #0288f7);
  font-size: 20px;
}
.nmtg-fgj-progress-summary span {
  color: var(--dvv-muted, #7b8794);
  font-size: 10px;
}
.nmtg-fgj-progress {
  height: 5px;
  overflow: hidden;
  border-radius: 6px;
  background: var(--dvv-surface-soft, #eef1f5);
}
.nmtg-fgj-progress > span {
  display: block;
  height: 100%;
  background: #188d50;
}
.nmtg-fgj-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 13px;
  margin: 12px 0;
  font-size: 10px;
  color: var(--dvv-text-2, #526171);
}
.nmtg-fgj-legend span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.nmtg-fgj-legend i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #cbd4dc;
}
.nmtg-fgj-legend i.completed { background: #188d50; }
.nmtg-fgj-legend i.completed { background: #15803d; }
.nmtg-fgj-legend i.progress { background: #1d4ed8; }
.nmtg-fgj-legend i.pending { background: #94a3b8; }
.nmtg-fgj-legend i.na { background: #cbd5e1; }
.nmtg-fgj-legend i.progress { background: #0288f7; }
.nmtg-fgj-legend i.blocked { background: #cf4444; }
.nmtg-fgj-route-scroll { overflow-x: auto; padding: 4px 0 12px; }
.nmtg-fgj-route {
  display: flex;
  align-items: center;
  width: max-content;
  min-width: 100%;
}
.nmtg-fgj-stage {
  width: 160px;
  min-height: 146px;
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  gap: 6px;
  padding: 12px;
  border: 1px solid var(--dvv-border, #dfe5ea);
  border-radius: 9px;
  background: var(--dvv-surface-soft, #f7f9fb);
  color: inherit;
  text-align: left;
  cursor: pointer;
}
.nmtg-fgj-stage.selected { outline: 2px solid #0288f7; }
.nmtg-fgj-stage.state-completed {
  background: #eef9f2;
  border-color: #92d7ad;
}
.nmtg-fgj-stage.state-progress {
  background: #edf7ff;
  border-color: #82c6f3;
}
.nmtg-fgj-stage.state-blocked {
  background: #fff0f0;
  border-color: #eba9a9;
}
.nmtg-fgj-stage.state-skipped { opacity: .65; }
.nmtg-fgj-stage-top {
  display: flex;
  justify-content: space-between;
  color: var(--dvv-muted, #7b8794);
  font-size: 11px;
}
.nmtg-fgj-stage > strong { font-size: 13px; }
.nmtg-fgj-stage > small {
  color: var(--dvv-muted, #7b8794);
  font-size: 10px;
}
.nmtg-fgj-stage-status {
  margin-top: auto;
  font-size: 11px;
  font-weight: 650;
}
.nmtg-fgj-connector {
  display: flex;
  width: 28px;
  justify-content: center;
  color: #abb7c3;
}
.nmtg-fgj-lower {
  display: grid;
  grid-template-columns: minmax(0,1.7fr) minmax(290px,.7fr);
  gap: 11px;
  align-items: start;
}
.nmtg-fgj-table-scroll { overflow-x: auto; }
.nmtg-fgj-table-scroll table {
  width: 100%;
  border-collapse: collapse;
  font-size: 11px;
}
.nmtg-fgj-table-scroll th, .nmtg-fgj-table-scroll td {
  padding: 10px 8px;
  text-align: left;
  border-bottom: 1px solid var(--dvv-border, #dfe5ea);
  white-space: nowrap;
}
.nmtg-fgj-table-scroll th {
  background: var(--dvv-surface-soft, #f7f9fb);
  color: var(--dvv-muted, #7b8794);
  font-size: 10px;
}
.nmtg-fgj-table-scroll tbody tr { cursor: pointer; }
.nmtg-fgj-table-scroll tbody tr:hover,
.nmtg-fgj-table-scroll tbody tr.active {
  background: var(--dvv-surface-soft, #f7f9fb);
}
.nmtg-fgj-state {
  padding: 3px 7px;
  border-radius: 5px;
  background: #eef1f5;
}
.nmtg-fgj-state.state-completed { background: #eef9f2; color: #188d50; }
.nmtg-fgj-state.state-progress { background: #edf7ff; color: #0288f7; }
.nmtg-fgj-state.state-blocked { background: #fff0f0; color: #cf4444; }
.nmtg-fgj-selected-state {
  margin: 12px 0;
  padding: 12px;
  border-radius: 7px;
  background: var(--dvv-surface-soft, #f7f9fb);
  color: var(--dvv-blue, #0288f7);
  font-size: 13px;
  font-weight: 650;
}
.nmtg-fgj-detail {
  padding: 10px 0;
  border-bottom: 1px solid var(--dvv-border, #dfe5ea);
}
.nmtg-fgj-button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin-top: 11px;
  padding: 9px 12px;
  border: 1px solid var(--dvv-border, #dfe5ea);
  border-radius: 6px;
  background: var(--dvv-surface, #fff);
  color: var(--dvv-text, #203348);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}
.nmtg-fgj-empty {
  padding: 20px 0;
  text-align: center;
  color: var(--dvv-muted, #7b8794);
  font-size: 12px;
}
.nmtg-fgj-event {
  display: grid;
  grid-template-columns: 20px minmax(0,1fr) auto;
  gap: 10px;
  padding: 10px 0;
  border-bottom: 1px solid var(--dvv-border, #dfe5ea);
  font-size: 12px;
}
.nmtg-fgj-event > i { color: #0288f7; }
.nmtg-fgj-event p {
  margin: 3px 0 0;
  color: var(--dvv-muted, #7b8794);
}
.nmtg-fgj-event-meta {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 3px;
  color: var(--dvv-muted, #7b8794);
  font-size: 10px;
}
@media (max-width: 1000px) {
  .nmtg-fgj-lower { grid-template-columns: 1fr; }
}
@media (max-width: 650px) {
  .nmtg-fgj-info-grid { grid-template-columns: repeat(2,minmax(0,1fr)); }
  .nmtg-fgj-section-head { flex-wrap: wrap; }
  .nmtg-fgj-event { grid-template-columns: 20px minmax(0,1fr); }
  .nmtg-fgj-event-meta { grid-column: 2; align-items: flex-start; }
}

/* NMTG_FG_COMPACT_STATUS_V1 */

/* Smaller legend labels and color indicators */
.nmtg-fgj-legend {
  gap: 12px !important;
  font-size: 10px !important;
}

.nmtg-fgj-legend span {
  font-size: 10px !important;
  gap: 4px !important;
}

.nmtg-fgj-legend i,
.nmtg-fgj-legend .dot {
  width: 6px !important;
  height: 6px !important;
  min-width: 6px !important;
  font-size: 6px !important;
}

/* Compact status pills in department timeline */
.nmtg-fgj-chip {
  display: inline-block; margin-top: 8px; padding: 2px 10px;
  border-radius: 11px; font-size: 11px; font-weight: 700;
  letter-spacing: .3px; text-transform: uppercase;
}
.nmtg-fgj-chip.chip-completed { background: #e7f6ee; color: #15803d; }
.nmtg-fgj-chip.chip-progress  { background: #e6effc; color: #1d4ed8; }
.nmtg-fgj-chip.chip-pending   { background: #eef1f5; color: #64748b; }
.nmtg-fgj-chip.chip-blocked   { background: #fdecec; color: #b4232a; }
.nmtg-fgj-chip.chip-skipped,
.nmtg-fgj-chip.chip-na        { background: #f4f5f7; color: #9aa7b4; }
.nmtg-fgj-stage-status { display:block; margin-top:5px; font-size:11.5px; color:#6b7280; }
.nmtg-fgj-state {
  display: inline-flex !important;
  align-items: center;
  max-width: 100%;
  padding: 2px 6px !important;
  border-radius: 4px !important;
  font-size: 10px !important;
  font-weight: 600 !important;
  line-height: 1.25 !important;
}

/* Smaller status text on department cards */
.nmtg-fgj-stage-status {
  font-size: 10px !important;
  line-height: 1.25 !important;
}

/* Compact selected department status */
.nmtg-fgj-selected-state {
  padding: 7px 9px !important;
  font-size: 11px !important;
}


/* NMTG_FG_COMPACT_STEPPER_V1 */
/* Visual-only compact seven-department stepper. */

.nmtg-fgj-stage {
    flex: 0 0 122px !important;
    width: 122px !important;
    min-width: 122px !important;
    max-width: 122px !important;
    min-height: 86px !important;
    height: 86px !important;
    padding: 9px 10px !important;
    border: 1px solid #e0e7ef !important;
    border-radius: 7px !important;
    background: #ffffff !important;
    box-shadow: none !important;
    transform: none !important;
    overflow: hidden;
}

.nmtg-fgj-stage:hover {
    transform: none !important;
    background: #f5f9ff !important;
    border-color: #9ac6eb !important;
    box-shadow: none !important;
}

.nmtg-fgj-stage.selected {
    border: 1px solid #83b7e6 !important;
    border-bottom: 3px solid #0877cd !important;
    background: #f1f7ff !important;
    box-shadow: none !important;
}

.nmtg-fgj-stage.state-completed {
    background: #f2faf5 !important;
    border-color: #b7ddc8 !important;
    box-shadow: none !important;
}

.nmtg-fgj-stage.state-progress {
    background: #f1f7ff !important;
    border-color: #b2d5f2 !important;
    box-shadow: none !important;
}

.nmtg-fgj-stage.state-pending {
    background: #ffffff !important;
    box-shadow: none !important;
}

.nmtg-fgj-stage.state-blocked {
    background: #fff7f6 !important;
    box-shadow: none !important;
}

.nmtg-fgj-stage.selected {
    border-bottom: 3px solid #0877cd !important;
}

.nmtg-fgj-stage-top {
    margin: 0 !important;
    padding: 0 !important;
    font-size: 9px !important;
    line-height: 1 !important;
}

.nmtg-fgj-stage-top i {
    font-size: 12px !important;
}

.nmtg-fgj-stage strong {
    display: block;
    font-size: 12px !important;
    line-height: 1.15 !important;
    margin: 2px 0 0 !important;
}

.nmtg-fgj-stage small {
    display: none !important;
}

.nmtg-fgj-stage-status {
    font-size: 9px !important;
    line-height: 1.15 !important;
    font-weight: 600 !important;
    padding: 0 !important;
    margin-top: 3px !important;
}

@media (max-width: 700px) {
    .nmtg-fgj-stage {
        flex-basis: 110px !important;
        width: 110px !important;
        min-width: 110px !important;
        max-width: 110px !important;
    }
}

@media (prefers-reduced-motion: reduce) {
    .nmtg-fgj-stage {
        transition: none !important;
    }
}


/* Inline FG department operations */

.nmtg-fgj-operation-panel {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid #e3eaf2;
}

.nmtg-fgj-operation-heading {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 13px;
  font-size: 12px;
  font-weight: 700;
  color: #254565;
}

.nmtg-fgj-operation-heading i {
  color: #0877cd;
}

.nmtg-fgj-operation-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: space-between;
  font-size: 11px;
  padding: 8px 0 13px;
}

.nmtg-fgj-operation-row span {
  color: #64748b;
}

.nmtg-fgj-operation-row strong {
  color: #223750;
}

.nmtg-fgj-operation-button {
  display: inline-flex;
  justify-content: center;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 39px;
  border: 1px solid #0877cd;
  border-radius: 8px;
  background: #0877cd;
  color: #fff;
  cursor: pointer;
  font-size: 12px;
  font-weight: 700;
}

.nmtg-fgj-operation-button:hover:not(:disabled) {
  background: #0565ae;
}

.nmtg-fgj-operation-button:disabled {
  opacity: .55;
  cursor: not-allowed;
}

.nmtg-fgj-operation-hint {
  padding: 10px;
  background: #f4f7fb;
  border-radius: 7px;
  font-size: 11px;
  color: #66788c;
}

.nmtg-fgj-operation-error,
.nmtg-fgj-operation-success {
  margin-top: 10px;
  padding: 9px;
  border-radius: 6px;
  font-size: 11px;
}

.nmtg-fgj-operation-error {
  background: #fff1f1;
  color: #b42318;
}

.nmtg-fgj-operation-success {
  background: #effaf3;
  color: #15734b;
}



/* FG movement and Store receipt panel */

.nmtg-fgj-flow-panel {
  margin-top: 16px;
  padding-top: 15px;
  border-top: 1px solid #e3eaf2;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.nmtg-fgj-flow-panel h3 {
  color: #233e5b;
  font-size: 13px;
  font-weight: 700;
  margin: 0 0 3px;
}

.nmtg-fgj-flow-info {
  font-size: 11px;
  color: #65758a;
  margin-bottom: 5px;
}

.nmtg-fgj-flow-info strong {
  color: #223750;
}

.nmtg-fgj-flow-panel label {
  font-size: 11px;
  font-weight: 650;
  color: #53677e;
}

.nmtg-fgj-flow-panel select,
.nmtg-fgj-flow-panel textarea {
  width: 100%;
  padding: 9px 10px;
  border: 1px solid #cbd8e6;
  border-radius: 7px;
  background: #fff;
  color: #233750;
  font: inherit;
  font-size: 12px;
}

.nmtg-fgj-flow-panel select:focus,
.nmtg-fgj-flow-panel textarea:focus {
  outline: 2px solid #a9d5f6;
  outline-offset: 1px;
}


/* Sales and Dispatch inline actions */

.nmtg-fgj-final-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-top: 15px;
  margin-top: 16px;
  border-top: 1px solid #e3eaf2;
}

.nmtg-fgj-final-panel h3 {
  margin: 0 0 4px;
  color: #233e5b;
  font-size: 13px;
  font-weight: 700;
}

.nmtg-fgj-final-panel label {
  color: #53677e;
  font-size: 11px;
  font-weight: 650;
}

.nmtg-fgj-final-panel select,
.nmtg-fgj-final-panel input[type="date"] {
  width: 100%;
  min-height: 38px;
  padding: 8px 10px;
  border: 1px solid #cbd8e6;
  border-radius: 7px;
  background: #fff;
  color: #233750;
  font: inherit;
  font-size: 12px;
}

.nmtg-fgj-final-hint {
  margin: 2px 0 0;
  color: #718399;
  font-size: 11px;
  line-height: 1.5;
}


/* NMTG_FG_CURRENT_INDICATOR_POLISH_V1 */
/* System-derived current stage UI */

.nmtg-fgj-current-banner {
  display: flex;
  align-items: center;
  gap: 13px;
  padding: 13px 16px;
  margin-bottom: 13px;
  border: 1px solid #c9def5;
  background: #f1f7ff;
  border-radius: 10px;
}

.nmtg-fgj-current-banner-icon {
  width: 36px;
  height: 36px;
  min-width: 36px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 9px;
  background: #dcecff;
  color: #0877cd;
}

.nmtg-fgj-current-banner-info {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.nmtg-fgj-current-banner-info span {
  font-size: 9px;
  color: #52789c;
  font-weight: 750;
  letter-spacing: .06em;
}

.nmtg-fgj-current-banner-info strong {
  color: #193d61;
  font-size: 14px;
}

.nmtg-fgj-current-banner-info small {
  font-size: 10px;
  color: #6c83a0;
}

.nmtg-fgj-current-phase {
  white-space: nowrap;
  border: 1px solid #c5dcf4;
  border-radius: 6px;
  background: #fff;
  color: #236caa;
  padding: 5px 8px;
  font-size: 10px;
  font-weight: 700;
}

.nmtg-fgj-stage.is-current {
  position: relative;
}

.nmtg-fgj-stage.is-current::before {
  content: "CURRENT";
  position: absolute;
  top: 5px;
  right: 7px;
  left: auto;
  width: auto;
  height: auto;
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  color: #0877cd;
  font-family: Arial, sans-serif;
  font-size: 8px;
  line-height: 1;
  font-weight: 750;
  letter-spacing: .03em;
}

@media (max-width: 600px) {
  .nmtg-fgj-current-banner {
    flex-wrap: wrap;
  }
}


.nmtg-fgj-stage.is-current .nmtg-fgj-stage-top {
  padding-right: 47px !important;
}

.nmtg-fgj-stage.is-current {
  border-top-color: #8fc3ee !important;
}


/* NMTG_PPC_SFG_COLLAPSIBLE_V2 */
.nmtg-ppc-sfg-container {
  margin: 14px 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.nmtg-ppc-sfg-title {
  font-weight: 700;
  font-size: 13px;
  color: #233c5a;
  display: flex;
  align-items: center;
  gap: 8px;
}
.nmtg-ppc-sfg-message {
  font-size: 12px;
  color: #687991;
  padding: 12px;
}
.nmtg-ppc-jc-card {
  border: 1px solid #dce5ef;
  border-radius: 10px;
  overflow: hidden;
  background: #fff;
  min-width: 0;
}
.nmtg-ppc-jc-heading {
  width: 100%;
  border: 0;
  background: #f6f9fd;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 12px;
  text-align: left;
  cursor: pointer;
  color: #233c5a;
}
.nmtg-ppc-jc-heading-text {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.nmtg-ppc-jc-heading-text strong {
  font-size: 12px;
}
.nmtg-ppc-jc-heading-text small {
  font-size: 11px;
  color: #61758e;
  overflow-wrap: anywhere;
}
.nmtg-ppc-jc-processes {
  padding: 14px 12px;
}
.nmtg-ppc-process {
  display: flex;
  gap: 10px;
  position: relative;
  padding-bottom: 17px;
}
.nmtg-ppc-process:not(:last-child)::before {
  content: "";
  position: absolute;
  left: 11px;
  top: 23px;
  bottom: 0;
  width: 2px;
  background: #e2e8f0;
}
.nmtg-ppc-process-indicator {
  width: 24px;
  height: 24px;
  min-width: 24px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  font-size: 10px;
  background: #eef1f5;
  color: #77869a;
}
.nmtg-ppc-process-completed {
  background: #e7f6eb;
  color: #238449;
}
.nmtg-ppc-process-current {
  background: #e7f1ff;
  color: #256dc1;
}
.nmtg-ppc-process-content {
  flex: 1;
  min-width: 0;
}
.nmtg-ppc-process-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 7px;
}
.nmtg-ppc-process-top strong {
  font-size: 12px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.nmtg-ppc-process-status {
  font-size: 10px;
  text-transform: capitalize;
  border-radius: 12px;
  padding: 3px 6px;
  white-space: nowrap;
  background: #f1f3f6;
  color: #64748b;
}
.nmtg-ppc-status-completed {
  background: #e8f7ee;
  color: #21814b;
}
.nmtg-ppc-status-current {
  background: #e8f1ff;
  color: #2364ad;
}
.nmtg-ppc-process-times {
  display: flex;
  flex-wrap: wrap;
  gap: 3px 12px;
  margin-top: 6px;
  font-size: 10px;
  color: #687991;
}
.nmtg-ppc-process-vendor {
  font-size: 10px;
  color: #8a6121;
  margin-top: 5px;
}




/* NMTG_PPC_TABBED_MODAL_V2 */
.nmtg-ppc-modal-overlay {
  position: fixed;
  inset: 0;
  z-index: 100000;
  display: flex;
  justify-content: center;
  align-items: center;
  padding: 20px;
  background: rgba(15,23,42,.55);
}

.nmtg-ppc-modal {
  width: min(1200px, 96vw);
  height: min(850px, 92vh);
  min-width: 0;
  background: #fff;
  border-radius: 16px;
  box-shadow: 0 25px 80px rgba(0,0,0,.25);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.nmtg-ppc-modal-header {
  padding: 18px 24px;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  border-bottom: 1px solid #e4eaf2;
}

.nmtg-ppc-modal-header h2 {
  margin: 5px 0;
  font-size: 21px;
  color: #173452;
}

.nmtg-ppc-modal-header p {
  margin: 0;
  font-size: 12px;
  color: #64748b;
}

.nmtg-ppc-modal-header span {
  font-size: 11px;
  font-weight: 700;
  color: #64748b;
}

.nmtg-ppc-modal-close {
  width: 36px;
  height: 36px;
  border: 1px solid #dce5ef;
  background: #f8fafc;
  border-radius: 9px;
  cursor: pointer;
}

.nmtg-ppc-modal-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 24px;
  padding: 12px 24px;
  background: #f6f9fc;
  border-bottom: 1px solid #e4eaf2;
  font-size: 12px;
}

.nmtg-ppc-modal-tabs {
  display: flex;
  gap: 8px;
  padding: 14px 24px;
  overflow-x: auto;
  border-bottom: 1px solid #e4eaf2;
  flex-shrink: 0;
}

.nmtg-ppc-modal-tab {
  min-width: 150px;
  padding: 10px 14px;
  border: 1px solid #dce5ef;
  border-radius: 9px;
  background: #f8fafc;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  text-align: left;
  gap: 4px;
  color: #34506b;
}

.nmtg-ppc-modal-tab.active {
  background: #edf5ff;
  border-color: #2d75bd;
  color: #175b9d;
}

.nmtg-ppc-modal-tab strong {
  font-size: 12px;
}

.nmtg-ppc-modal-tab small {
  font-size: 11px;
}

.nmtg-ppc-modal-tab span {
  font-size: 10px;
  color: #64748b;
}

.nmtg-ppc-modal-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px 24px;
}

.nmtg-ppc-modal-body .nmtg-ppc-sfg-container {
  width: 100%;
  min-width: 0;
  margin: 0;
}

.nmtg-ppc-modal-body .nmtg-ppc-sfg-title {
  display: none;
}

.nmtg-ppc-modal-body .nmtg-ppc-jc-processes {
  display: grid;
  grid-template-columns: repeat(2,minmax(0,1fr));
  gap: 10px 18px;
  padding: 16px;
}

.nmtg-ppc-modal-body .nmtg-ppc-process {
  padding: 12px;
  border: 1px solid #e5ebf2;
  border-radius: 9px;
}

.nmtg-ppc-modal-body .nmtg-ppc-process::before {
  display: none;
}

@media (max-width: 700px) {
  .nmtg-ppc-modal-overlay {
    padding: 8px;
  }

  .nmtg-ppc-modal {
    width: 100%;
    height: 96vh;
  }

  .nmtg-ppc-modal-header,
  .nmtg-ppc-modal-body {
    padding: 14px;
  }

  .nmtg-ppc-modal-tabs {
    padding: 10px 14px;
  }

  .nmtg-ppc-modal-body .nmtg-ppc-jc-processes {
    grid-template-columns: 1fr;
  }
}


/* NMTG_PPC_QUANTITY_UI_V1 */

.nmtg-ppc-jc-qty-summary {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
  padding: 12px 14px;
  border-top: 1px solid #e4eaf2;
  background: #f8fafc;
}

.nmtg-ppc-jc-qty-summary > div {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
  padding: 9px;
  background: #fff;
  border: 1px solid #e5ebf2;
  border-radius: 8px;
}

.nmtg-ppc-jc-qty-summary span,
.nmtg-ppc-stage-qty span {
  color: #697b91;
  font-size: 10px;
}

.nmtg-ppc-jc-qty-summary strong {
  font-size: 15px;
  color: #23415f;
  overflow-wrap: anywhere;
}

.nmtg-ppc-stage-qty {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px;
  margin-top: 10px;
}

.nmtg-ppc-stage-qty > div:not(.nmtg-ppc-qty-empty) {
  background: #f6f9fd;
  border: 1px solid #e7edf5;
  border-radius: 6px;
  padding: 7px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.nmtg-ppc-stage-qty strong {
  font-size: 12px;
  color: #244563;
}

.nmtg-ppc-qty-empty {
  grid-column: 1 / -1;
  padding: 8px 10px;
  background: #f8fafc;
  color: #77869a;
  border-radius: 6px;
  font-size: 11px;
}

@media (max-width: 700px) {
  .nmtg-ppc-jc-qty-summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .nmtg-ppc-stage-qty {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}


/* NMTG_FG_TOP_QTY_KPI_V1 */

.nmtg-fgj-qty-kpi-panel {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  padding: 20px 24px;
  margin-bottom: 14px;
  background: linear-gradient(110deg, #edf5ff, #ffffff);
  border: 1px solid #c9dcf2;
  border-radius: 13px;
  min-width: 0;
}

.nmtg-fgj-qty-kpi-icon {
  width: 48px;
  height: 48px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #dcecff;
  border-radius: 12px;
  color: #1766ae;
  font-size: 23px;
}

.nmtg-fgj-qty-kpi-content {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.nmtg-fgj-qty-kpi-label {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: .07em;
  color: #52708c;
}

.nmtg-fgj-qty-kpi-value {
  color: #15548d;
  font-size: 30px;
  line-height: 1.2;
  font-weight: 800;
}

.nmtg-fgj-qty-kpi-unverified {
  font-size: 19px;
  font-weight: 700;
  color: #99631c;
}

.nmtg-fgj-qty-kpi-content small {
  font-size: 11px;
  color: #72859a;
}

.nmtg-fgj-qty-kpi-warnings {
  font-size: 11px;
  color: #97621c;
  margin-top: 8px;
  overflow-wrap: anywhere;
}

.nmtg-fgj-qty-kpi-warnings > div {
  margin-bottom: 4px;
}

@media (max-width: 650px) {
  .nmtg-fgj-qty-kpi-panel {
    padding: 15px;
    gap: 11px;
  }

  .nmtg-fgj-qty-kpi-value {
    font-size: 24px;
  }
}


/* NMTG_FG_QTY_INSIDE_PRODUCT_CARD_V1 */

/* Hide obsolete current-stage banner without changing stage logic. */
.nmtg-fgj-current-banner {
  display: none !important;
}

/* Keep planned FG quantity within the selected FG card. */
.nmtg-fgj-info-grid .nmtg-fgj-inline-qty {
  grid-column: 1 / -1;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 7px;
  padding: 14px 18px;
  background: linear-gradient(110deg, #edf5ff, #f8fbff);
  border: 1px solid #d6e6f7;
  border-radius: 10px;
  min-width: 0;
}

.nmtg-fgj-inline-qty-heading {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #52708c;
}

.nmtg-fgj-inline-qty-heading span {
  font-size: 11px;
  letter-spacing: .05em;
  font-weight: 700;
}

.nmtg-fgj-inline-qty-value {
  font-size: 28px;
  color: #15548d;
  line-height: 1.2;
  font-weight: 800;
}

.nmtg-fgj-inline-qty-unverified {
  font-size: 17px;
  color: #99631c;
}

.nmtg-fgj-inline-qty-warnings {
  font-size: 11px;
  color: #97621c;
  overflow-wrap: anywhere;
}

.nmtg-fgj-inline-qty-warnings > div {
  margin-top: 4px;
}

@media (max-width: 650px) {
  .nmtg-fgj-info-grid .nmtg-fgj-inline-qty {
    padding: 12px;
  }

  .nmtg-fgj-inline-qty-value {
    font-size: 24px;
  }
}


/* NMTG_FG_QTY_RIGHT_HEADER_V2 */

.nmtg-fgj-section-head > .nmtg-fgj-inline-qty {
  box-sizing: border-box;
  width: 220px;
  flex: 0 0 220px;
  max-width: 100%;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  padding: 12px 15px;
  background: #edf5ff;
  border: 1px solid #cfdef1;
  border-radius: 11px;
  text-align: left;
}

.nmtg-fgj-section-head .nmtg-fgj-inline-qty-value {
  font-size: 26px;
  font-weight: 800;
  line-height: 1.2;
  color: #15548d;
}

.nmtg-fgj-section-head .nmtg-fgj-inline-qty-heading span {
  font-size: 10px;
}

.nmtg-fgj-section-head .nmtg-fgj-inline-qty-warnings {
  font-size: 10px;
  overflow-wrap: anywhere;
}

@media (max-width: 650px) {
  .nmtg-fgj-section-head > .nmtg-fgj-inline-qty {
    flex: 1 1 100%;
    width: 100%;
  }
}


/* NMTG_PPC_TAB_AUTO_EXPAND_AND_COMPACT_FG_V1 */

.nmtg-fgj-section-head > .nmtg-fgj-inline-qty {
  flex: 0 0 auto;
  width: auto;
  min-width: 156px;
  max-width: 210px;
  min-height: 0;
  padding: 9px 13px;
  gap: 2px;
  align-self: flex-start;
  background: #f4f8fd;
  border: 1px solid #d9e5f2;
  border-radius: 8px;
  box-shadow: none;
}

.nmtg-fgj-section-head .nmtg-fgj-inline-qty-heading {
  gap: 6px;
  line-height: 1.3;
}

.nmtg-fgj-section-head .nmtg-fgj-inline-qty-heading span {
  font-size: 10px;
  font-weight: 700;
  color: #56718d;
}

.nmtg-fgj-section-head .nmtg-fgj-inline-qty-value {
  font-size: 21px;
  font-weight: 800;
  line-height: 1.3;
  color: #175b9b;
}

.nmtg-fgj-section-head .nmtg-fgj-inline-qty-unverified {
  font-size: 12px;
  line-height: 1.4;
}

.nmtg-ppc-jc-qty-notice {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 0;
  padding: 9px 14px;
  border-top: 1px solid #edf1f6;
  font-size: 11px;
  color: #708199;
  background: #fbfcfe;
}

.nmtg-ppc-jc-qty-notice .pi {
  color: #5685b9;
  flex-shrink: 0;
}

@media (max-width: 650px) {
  .nmtg-fgj-section-head > .nmtg-fgj-inline-qty {
    flex: 0 0 auto;
    width: auto;
    max-width: 100%;
    min-width: 145px;
  }
}


/* NMTG_FG_STAGE_FLOW_UI_V1 */
.nmtg-fgj-stage-panel label {
  display: block;
  margin: 9px 0 4px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: .04em;
  text-transform: uppercase;
  color: #66788c;
}

.nmtg-fgj-stage-panel select,
.nmtg-fgj-stage-panel textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 7px 9px;
  border: 1px solid #d5dde7;
  border-radius: 7px;
  background: #fff;
  color: #243344;
  font-size: 12px;
  font-family: inherit;
}

.nmtg-fgj-stage-panel textarea {
  resize: vertical;
}

.nmtg-fgj-stage-panel .nmtg-fgj-operation-button {
  margin-top: 10px;
}

.nmtg-fgj-stage-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.nmtg-fgj-stage-actions .nmtg-fgj-operation-button {
  flex: 1 1 auto;
  width: auto;
}

.nmtg-fgj-revert-button {
  background: #b4232a;
  border-color: #b4232a;
}

.nmtg-fgj-revert-button:hover:not(:disabled) {
  background: #991c22;
  border-color: #991c22;
}

.nmtg-fgj-cancel-button {
  background: #78889a;
  border-color: #78889a;
}

.nmtg-fgj-cancel-button:hover:not(:disabled) {
  background: #5d6b7b;
  border-color: #5d6b7b;
}

/* NMTG_FG_PILL_MODAL_V1 */
.nmtg-fgj-stage-modal {
  width: min(650px, 96vw);
  height: auto;
  max-height: 90vh;
}

.nmtg-fgj-stage-modal-body {
  padding: 20px 24px;
  overflow-y: auto;
  min-height: 0;
}

.nmtg-fgj-stage-modal .nmtg-fgj-detail {
  margin-bottom: 12px;
}

.nmtg-fgj-stage-modal .nmtg-fgj-operation-panel {
  margin-top: 16px;
}

.nmtg-fgj-stage-modal input,
.nmtg-fgj-stage-modal select,
.nmtg-fgj-stage-modal textarea {
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
}

@media (max-width: 600px) {
  .nmtg-fgj-stage-modal-body {
    padding: 16px;
  }
}

/* NMTG_FG_COMPACT_MODAL_V1 */
.nmtg-fgj-stage-modal {
  width: min(600px, 95vw);
  max-height: 88vh;
}

.nmtg-fgj-stage-modal .nmtg-ppc-modal-header {
  padding: 16px 22px;
  align-items: center;
}

.nmtg-fgj-stage-modal .nmtg-ppc-modal-header h2 {
  margin: 0;
  font-size: 23px;
}

.nmtg-fgj-stage-modal .nmtg-fgj-stage-modal-body {
  padding: 18px 22px;
}

.nmtg-fgj-next-stage-hint {
  padding: 10px 12px;
  border-radius: 8px;
  background: #eff6ff;
  color: #244c76;
  margin-bottom: 12px;
}

.nmtg-fgj-activity-details {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid #e2e8f0;
}

.nmtg-fgj-activity-details summary {
  cursor: pointer;
  font-weight: 650;
  color: #475569;
}

.nmtg-fgj-activity-content {
  padding-top: 12px;
  display: grid;
  gap: 10px;
}

.nmtg-fgj-activity-content > div {
  display: flex;
  justify-content: space-between;
  gap: 15px;
  font-size: 13px;
}

.nmtg-fgj-activity-content span {
  color: #64748b;
}

.nmtg-fgj-activity-content strong {
  color: #1e293b;
  text-align: right;
}

/* NMTG_FG_QTY_INPUT_STYLE_V1 */
.nmtg-fgj-stage-modal #fg-stage-actual-qty {
  display: block;
  width: 100%;
  height: 44px;
  padding: 0 14px;
  margin: 6px 0 14px;
  box-sizing: border-box;
  border: 1px solid #cbd5e1;
  border-radius: 9px;
  background: #fff;
  color: #1e293b;
  font-family: inherit;
  font-size: 14px;
  font-weight: 500;
  line-height: normal;
  outline: none;
  box-shadow: none;
  transition: border-color .2s, box-shadow .2s;
  -moz-appearance: textfield;
  appearance: textfield;
}

.nmtg-fgj-stage-modal #fg-stage-actual-qty::placeholder {
  color: #94a3b8;
  font-weight: 400;
}

.nmtg-fgj-stage-modal #fg-stage-actual-qty:focus {
  border-color: #1684f5;
  box-shadow: 0 0 0 3px rgba(22,132,245,.12);
}

.nmtg-fgj-stage-modal #fg-stage-actual-qty::-webkit-inner-spin-button,
.nmtg-fgj-stage-modal #fg-stage-actual-qty::-webkit-outer-spin-button {
  -webkit-appearance: none;
  margin: 0;
}

/* NMTG_FG_RECORDED_QTY_UI_V1 */
.nmtg-fgj-recorded-qty {
  display: block;
  margin-top: 7px;
  padding: 4px 7px;
  border-radius: 6px;
  background: #eff6ff;
  color: #0759a4;
  font-size: 11px;
  font-weight: 700;
  white-space: nowrap;
}

.nmtg-fgj-stage-modal .nmtg-fgj-modal-recorded-qty {
  margin: 6px 0 0;
  color: #64748b;
  font-size: 12px;
}

.nmtg-fgj-modal-recorded-qty strong {
  color: #0969b5;
  font-size: 13px;
}

/* NMTG_FG_PLANNED_ACTUAL_DISPLAY_V1 */
.nmtg-fgj-stage .nmtg-fgj-recorded-qty {
  white-space: normal;
  overflow-wrap: anywhere;
  line-height: 1.35;
  text-align: left;
}

.nmtg-fgj-stage-modal .nmtg-fgj-modal-recorded-qty {
  color: #0969b5;
  font-weight: 700;
}

/* NMTG_FG_QTY_PILL_LAYOUT_V1 */
.nmtg-fgj-route .nmtg-fgj-stage {
  height: 124px !important;
  min-height: 124px !important;
  box-sizing: border-box !important;
  padding: 10px !important;
  gap: 5px !important;
}

.nmtg-fgj-stage .nmtg-fgj-stage-status {
  margin-top: 4px !important;
}

.nmtg-fgj-stage .nmtg-fgj-recorded-qty {
  display: block;
  width: 100%;
  margin-top: auto;
  padding: 5px 6px;
  box-sizing: border-box;
  font-size: 10px;
  line-height: 1.3;
  border-radius: 5px;
  white-space: normal;
  overflow-wrap: anywhere;
}

/* NMTG_FG_PRODUCTION_SFG_RENAME_V1 */
.nmtg-fgj-stage > strong {
  overflow-wrap: normal;
  word-break: normal;
  white-space: normal;
  line-height: 1.25;
}

.nmtg-fgj-stage {
  min-width: 122px;
}

/* NMTG_FG_PAGE3_PILL_REFERENCE_V1 */
/* Visual adaptation of Page 3 process pills. */

.nmtg-fgj-route-scroll {
  overflow-x: auto;
  padding: 8px 3px 14px;
}

.nmtg-fgj-route {
  display: flex;
  flex-wrap: wrap;
  align-items: stretch;
  gap: 10px;
  width: 100%;
  min-width: 0;
}

.nmtg-fgj-connector {
  display: none !important;
}

.nmtg-fgj-route .nmtg-fgj-stage {
  position: relative;
  display: flex;
  flex: 0 0 156px !important;
  flex-direction: column;
  width: 156px !important;
  min-width: 156px !important;
  max-width: 156px !important;
  height: auto !important;
  min-height: 120px !important;
  padding: 11px 12px !important;
  gap: 7px !important;
  box-sizing: border-box;
  border-radius: 9px !important;
  overflow: visible;
  text-align: left;
  transition:
    transform .15s ease,
    box-shadow .15s ease,
    border-color .15s ease;
}

.nmtg-fgj-route .nmtg-fgj-stage:hover {
  transform: translateY(-2px) !important;
  box-shadow: 0 4px 14px rgba(15,23,42,.12) !important;
}

.nmtg-fgj-route .nmtg-fgj-stage:focus-visible {
  outline: 3px solid #60a5fa !important;
  outline-offset: 3px;
}

.nmtg-fgj-stage-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.nmtg-fgj-stage > strong {
  font-size: 13px !important;
  line-height: 1.3 !important;
  white-space: normal !important;
  overflow-wrap: normal;
}

.nmtg-fgj-stage .nmtg-fgj-stage-status {
  margin-top: 3px !important;
  font-size: 11px !important;
  line-height: 1.35 !important;
}

.nmtg-fgj-stage .nmtg-fgj-recorded-qty {
  margin-top: auto;
  width: 100%;
  padding: 5px 7px;
  border-radius: 6px;
  box-sizing: border-box;
  font-size: 10px;
  line-height: 1.4;
  white-space: normal;
  overflow-wrap: anywhere;
}

/* Completed: Page 3 green process state. */
.nmtg-fgj-route .nmtg-fgj-stage.state-completed {
  background: #f0fdf4 !important;
  border: 1px solid #86efac !important;
  color: #166534;
}

.nmtg-fgj-stage.state-completed .nmtg-fgj-stage-status {
  color: #15803d;
}

/* Current: Page 3 blue active process state. */
.nmtg-fgj-route .nmtg-fgj-stage.is-current {
  background: #1d4ed8 !important;
  border: 2px solid #1d4ed8 !important;
  color: #fff !important;
  animation: nmtg-fg-current-pulse 2s ease-in-out infinite;
}

.nmtg-fgj-stage.is-current > strong,
.nmtg-fgj-stage.is-current > small,
.nmtg-fgj-stage.is-current .nmtg-fgj-stage-top,
.nmtg-fgj-stage.is-current .nmtg-fgj-stage-status,
.nmtg-fgj-stage.is-dispatch.state-pending > strong,
.nmtg-fgj-stage.is-dispatch.state-pending > small,
.nmtg-fgj-stage.is-dispatch.state-pending .nmtg-fgj-stage-top,
.nmtg-fgj-stage.is-dispatch.state-pending .nmtg-fgj-stage-status {
  color: #fff !important;
}

.nmtg-fgj-stage.is-current .nmtg-fgj-recorded-qty {
  background: rgba(255,255,255,.94);
  color: #1d4ed8;
}

/* Pending: neutral and readable. */
.nmtg-fgj-route .nmtg-fgj-stage.state-pending {
  background: #fff !important;
  border: 1px solid #d9e2ec !important;
  color: #334155;
}

/* In progress: light blue. */
.nmtg-fgj-route .nmtg-fgj-stage.state-progress {
  background: #eff6ff !important;
  border: 1px solid #93c5fd !important;
}

/* Blocked: subtle warning styling. */
.nmtg-fgj-route .nmtg-fgj-stage.state-blocked {
  background: #fff5f5 !important;
  border: 1px solid #fca5a5 !important;
}

/* Selected remains distinct from current. */
.nmtg-fgj-route .nmtg-fgj-stage.selected:not(.is-current) {
  outline: 2px solid #2563eb !important;
  outline-offset: 2px;
}

@keyframes nmtg-fg-current-pulse {
  0%, 100% {
    box-shadow: 0 0 0 3px rgba(37,99,235,.18);
  }
  50% {
    box-shadow: 0 0 0 7px rgba(37,99,235,.08);
  }
}

@media (prefers-reduced-motion: reduce) {
  .nmtg-fgj-route .nmtg-fgj-stage {
    transition: none;
    animation: none !important;
  }
}

/* NMTG_FG_PAGE3_STAGE_MODAL_V2: Page 3 structure, FG-specific controls. */
.nmtg-fgj-route .nmtg-fgj-stage {
  flex: 0 0 160px !important;
  width: 160px !important;
  min-width: 160px !important;
  max-width: 160px !important;
  min-height: 126px !important;
  padding: 12px !important;
  border-radius: 8px !important;
  box-shadow: none !important;
}
.nmtg-fgj-route .nmtg-fgj-stage.state-blocked {
  background: #fff1f2 !important;
  color: #9f1239 !important;
  border-color: #fda4af !important;
  animation: none !important;
}
.nmtg-fgj-stage.state-blocked > strong,
.nmtg-fgj-stage.state-blocked > small,
.nmtg-fgj-stage.state-blocked .nmtg-fgj-stage-top,
.nmtg-fgj-stage.state-blocked .nmtg-fgj-stage-status {
  color: #9f1239 !important;
}
.nmtg-fgj-route .nmtg-fgj-stage.selected:not(.is-current) {
  outline: 2px solid #1d4ed8 !important;
  outline-offset: 2px;
}
.nmtg-fgj-route .nmtg-fgj-stage.state-completed.selected {
  outline-color: #16a34a !important;
}
.nmtg-fgj-route .nmtg-fgj-stage.is-current:not(.state-blocked),
.nmtg-fgj-route .nmtg-fgj-stage.is-dispatch.state-pending {
  background: #1d4ed8 !important;
  border-color: #1d4ed8 !important;
}

.nmtg-fgj-stage-modal {
  width: min(560px, 95vw);
  max-height: min(88vh, 780px);
  height: auto;
  border-radius: 10px;
}
.nmtg-fgj-stage-modal .nmtg-ppc-modal-header {
  padding: 20px 24px 16px;
}
.nmtg-fgj-stage-modal .nmtg-ppc-modal-header h2 {
  font-size: 21px;
  line-height: 1.25;
}
.nmtg-fgj-stage-modal .nmtg-fgj-stage-modal-body {
  padding: 18px 24px 24px;
}
.nmtg-fgj-transition {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 20px minmax(0, 1fr);
  align-items: center;
  gap: 12px;
  margin-bottom: 18px;
  padding: 12px 14px;
  border: 1px solid #e2e8f0;
  border-radius: 7px;
  background: #f8fafc;
}
.nmtg-fgj-transition > div {
  display: flex;
  flex-direction: column;
  min-width: 0;
  gap: 5px;
}
.nmtg-fgj-transition span,
.nmtg-fgj-modal-qty-cell span,
.nmtg-fgj-modal-qty-cell label {
  color: #64748b;
  font-size: 11px;
  font-weight: 700;
}
.nmtg-fgj-transition strong {
  color: #1e3a5f;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.nmtg-fgj-transition > i {
  color: #2563eb;
  text-align: center;
}
.nmtg-fgj-stage-modal .nmtg-fgj-stage-panel {
  margin: 0;
  padding: 0;
  border: 0;
  background: transparent;
  box-shadow: none;
}
.nmtg-fgj-modal-qty-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 14px;
}
.nmtg-fgj-modal-qty-cell {
  min-width: 0;
  padding: 11px 12px;
  border: 1px solid #dbe3ef;
  border-radius: 7px;
  background: #f8fafc;
}
.nmtg-fgj-modal-qty-cell strong {
  display: block;
  margin-top: 9px;
  font-size: 18px;
  color: #1d4ed8;
}
.nmtg-fgj-modal-qty-cell label {
  margin: 0 0 6px;
}
.nmtg-fgj-stage-modal #fg-stage-actual-qty {
  height: 40px;
  margin: 0;
  padding: 8px 10px;
  border-radius: 5px;
  font-size: 16px;
  font-weight: 700;
}
.nmtg-fgj-modal-actions {
  display: flex;
  gap: 10px;
  justify-content: flex-end;
  margin-top: 18px;
}
.nmtg-fgj-modal-actions .nmtg-fgj-operation-button {
  width: auto;
  margin: 0;
  padding: 10px 16px;
}
.nmtg-fgj-modal-cancel {
  border: 1px solid #cbd5e1;
  background: #fff;
  color: #475569;
  border-radius: 6px;
  padding: 10px 16px;
  cursor: pointer;
}
.nmtg-fgj-modal-cancel:disabled { opacity: .6; cursor: not-allowed; }
@media (max-width: 500px) {
  .nmtg-fgj-modal-qty-grid { grid-template-columns: 1fr; }
  .nmtg-fgj-modal-actions { flex-direction: column-reverse; }
  .nmtg-fgj-modal-actions .nmtg-fgj-operation-button,
  .nmtg-fgj-modal-cancel { width: 100%; }
}

/* NMTG_FG_RIGHT_DRAWER_REBASE_DEV08D_V1 */
/* UI layout only. Uses the original DEV-08B action template and handlers. */
.nmtg-ppc-modal-overlay.nmtg-fgj-right-drawer-overlay {
  display: flex;
  justify-content: flex-end;
  align-items: stretch;
  padding: 0;
}
/* Keep rapid repeat advances clickable while the previous success toast is visible. */
.nmtg-ppc-modal-overlay.nmtg-fgj-combined-advance-overlay {
  z-index: 100001;
}
.nmtg-fgj-right-stage-drawer,
.nmtg-fgj-right-ppc-drawer {
  flex-shrink: 0;
  height: 100vh;
  height: 100dvh;
  max-height: 100vh;
  max-height: 100dvh;
  border-radius: 0;
  box-shadow: -14px 0 44px rgba(15, 23, 42, .24);
  animation: nmtg-fgj-right-drawer-enter .18s ease-out;
}
.nmtg-ppc-modal.nmtg-fgj-right-stage-drawer {
  width: min(560px, 100vw);
  max-width: 100vw;
  min-width: 0;
}
.nmtg-ppc-modal.nmtg-fgj-right-ppc-drawer {
  width: min(860px, 100vw);
  max-width: 100vw;
  min-width: 0;
}
.nmtg-fgj-right-stage-drawer .nmtg-ppc-modal-header {
  padding: 22px 24px 16px;
  align-items: flex-start;
}
.nmtg-fgj-right-stage-drawer .nmtg-ppc-modal-header h2 {
  font-size: 26px;
  line-height: 1.18;
  margin: 0 0 10px;
}
.nmtg-fgj-right-status {
  display: inline-flex;
  padding: 7px 12px;
  font-size: 12px;
  line-height: 1.3;
  font-weight: 700;
  border: 1px solid #d9e2ec;
  background: #f8fafc;
  color: #52657d;
  border-radius: 8px;
}
.nmtg-fgj-right-status.state-completed {
  background: #f0fdf4;
  border-color: #bbf7d0;
  color: #166534;
}
.nmtg-fgj-right-status.state-blocked {
  background: #fff1f2;
  border-color: #fecdd3;
  color: #9f1239;
}
.nmtg-fgj-right-status.state-progress {
  background: #eff6ff;
  border-color: #bfdbfe;
  color: #1d4ed8;
}
.nmtg-fgj-right-meta {
  flex-shrink: 0;
  display: grid;
  grid-template-columns: repeat(2,minmax(0,1fr));
  gap: 12px;
  padding: 16px 24px;
  border-bottom: 1px solid #e5ebf2;
}
.nmtg-fgj-right-meta div {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.nmtg-fgj-right-meta span {
  font-size: 11px;
  color: #64748b;
  font-weight: 600;
}
.nmtg-fgj-right-meta strong {
  font-size: 14px;
  color: #173452;
  overflow-wrap: anywhere;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-stage-modal-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px 24px 28px;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-transition {
  margin: 0 0 20px;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-modal-qty-grid {
  gap: 14px;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-modal-qty-cell {
  padding: 12px;
}
.nmtg-fgj-right-stage-drawer #fg-stage-actual-qty {
  min-height: 44px;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-modal-actions {
  gap: 12px;
  margin-top: 24px;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-modal-actions .nmtg-fgj-operation-button {
  min-height: 44px;
  width: auto;
  flex: 1 1 auto;
  white-space: normal;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-modal-cancel {
  min-height: 44px;
  flex: 0 0 auto;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-activity-details {
  margin-top: 22px;
}
.nmtg-fgj-right-ppc-drawer .nmtg-ppc-modal-header,
.nmtg-fgj-right-ppc-drawer .nmtg-ppc-modal-summary,
.nmtg-fgj-right-ppc-drawer .nmtg-ppc-modal-tabs {
  flex-shrink: 0;
}
.nmtg-fgj-right-ppc-drawer .nmtg-ppc-modal-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}
@keyframes nmtg-fgj-right-drawer-enter {
  from { opacity: .82; transform: translateX(16px); }
  to { opacity: 1; transform: translateX(0); }
}
@media (max-width: 600px) {
  .nmtg-ppc-modal.nmtg-fgj-right-stage-drawer,
  .nmtg-ppc-modal.nmtg-fgj-right-ppc-drawer {
    width: 100vw;
  }
  .nmtg-fgj-right-stage-drawer .nmtg-ppc-modal-header,
  .nmtg-fgj-right-stage-drawer .nmtg-fgj-stage-modal-body,
  .nmtg-fgj-right-ppc-drawer .nmtg-ppc-modal-body {
    padding-left: 16px;
    padding-right: 16px;
  }
  .nmtg-fgj-right-meta {
    padding: 14px 16px;
  }
  .nmtg-fgj-right-stage-drawer .nmtg-fgj-modal-actions .nmtg-fgj-operation-button,
  .nmtg-fgj-right-stage-drawer .nmtg-fgj-modal-actions .nmtg-fgj-modal-cancel {
    flex: 1 1 auto;
  }
}
@media (prefers-reduced-motion: reduce) {
  .nmtg-fgj-right-stage-drawer,
  .nmtg-fgj-right-ppc-drawer { animation: none; }
}


/* NMTG_FG_DRAWER_AUTO_HEIGHT_DEV08E_V1 */

/* Keep the drawer aligned to the right, starting at the top. */
.nmtg-ppc-modal-overlay.nmtg-fgj-right-drawer-overlay {
    align-items: flex-start;
}

/* Compact department drawer - use only required height. */
.nmtg-ppc-modal.nmtg-fgj-right-stage-drawer {
    height: auto;
    max-height: calc(100dvh - 24px);
    margin-top: 12px;
    border-radius: 12px 0 0 12px;
}

/* Allow content to shrink and scroll when taller than the screen. */
.nmtg-fgj-right-stage-drawer .nmtg-fgj-stage-modal-body {
    flex: 0 1 auto;
    min-height: 0;
    overflow-y: auto;
}

/* SFG/JC drawer deliberately remains full-height. */
.nmtg-ppc-modal.nmtg-fgj-right-ppc-drawer {
    height: 100dvh;
    max-height: 100dvh;
    margin-top: 0;
    border-radius: 0;
}


/* NMTG_FG_DOCKED_DRAWER_DEV08F_V1 */
/* Full-height right-side workspace: stage history and actions remain inside. */
.nmtg-ppc-modal-overlay.nmtg-fgj-right-drawer-overlay {
  display: flex !important;
  align-items: stretch !important;
  justify-content: flex-end !important;
  padding: 0 !important;
  background: rgba(15, 23, 42, .48);
}
.nmtg-ppc-modal.nmtg-fgj-right-stage-drawer {
  height: 100vh !important;
  height: 100dvh !important;
  max-height: 100vh !important;
  max-height: 100dvh !important;
  margin: 0 !important;
  padding: 0 !important;
  border-radius: 0 !important;
  border-left: 1px solid #dce5f0;
  background: #f7f9fc;
  box-shadow: -16px 0 40px rgba(15, 23, 42, .14);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.nmtg-fgj-right-stage-drawer .nmtg-ppc-modal-header {
  flex: 0 0 auto;
  padding: 24px 26px 19px;
  background: #fff;
  border-bottom: 1px solid #e7edf5;
}
.nmtg-fgj-right-stage-drawer .nmtg-ppc-modal-header h2 {
  font-size: 27px;
  font-weight: 750;
  color: #153553;
  letter-spacing: -.35px;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-right-status {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  border-radius: 999px;
  font-size: 12px;
  margin-top: 3px;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-modal-recorded-qty {
  margin: 9px 0 0;
  font-size: 12px;
  font-weight: 750;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-right-meta {
  flex: 0 0 auto;
  padding: 16px 26px;
  background: #fff;
  border-bottom: 1px solid #e7edf5;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-stage-modal-body {
  display: flex !important;
  flex-direction: column !important;
  flex: 1 1 auto !important;
  min-height: 0 !important;
  height: auto !important;
  max-height: none !important;
  overflow-y: auto !important;
  padding: 22px 26px 26px;
  background: #f7f9fc;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-transition {
  flex: 0 0 auto;
  background: #fff;
  border: 1px solid #dce5f0;
  border-radius: 13px;
  box-shadow: 0 2px 7px rgba(31, 50, 77, .025);
  padding: 17px 18px;
  margin: 0 0 18px;
  min-height: 68px;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-transition strong {
  font-size: 15px;
  color: #173a5d;
  line-height: 1.35;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-transition > i {
  font-size: 18px;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-activity-details {
  margin: 0 0 18px;
  padding: 0;
  border: 1px solid #dce5f0;
  border-radius: 13px;
  background: #fff;
  overflow: hidden;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-activity-details > summary {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 15px 18px;
  color: #173a5d;
  font-size: 13px;
  font-weight: 750;
  cursor: pointer;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-activity-details[open] > summary {
  border-bottom: 1px solid #edf1f6;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-activity-content {
  padding: 14px 18px 17px;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-stage-panel {
  flex: 0 0 auto;
  border: 1px solid #dce5f0;
  border-radius: 13px;
  background: #fff;
  padding: 16px !important;
  margin: 0 0 14px !important;
}
/* Completed Assembly: keep the guarded Revert action at the bottom. */
.nmtg-fgj-right-stage-drawer .nmtg-fgj-stage-is-assembly > .nmtg-fgj-stage-panel {
  margin-top: auto !important;
  margin-bottom: 0 !important;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-stage-is-assembly .nmtg-fgj-revert-button {
  background: #fff5f5 !important;
  color: #b42318 !important;
  border: 1px solid #e8b2b2 !important;
  border-radius: 10px !important;
  min-height: 46px;
  width: 100%;
  box-shadow: none !important;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-stage-is-assembly .nmtg-fgj-revert-button:hover:not(:disabled) {
  background: #feecec !important;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-modal-qty-cell {
  background: #f8fafc;
  border-radius: 10px;
}
.nmtg-fgj-right-stage-drawer input,
.nmtg-fgj-right-stage-drawer select,
.nmtg-fgj-right-stage-drawer textarea {
  border-radius: 10px;
}
.nmtg-fgj-right-stage-drawer .nmtg-fgj-operation-error,
.nmtg-fgj-right-stage-drawer .nmtg-fgj-operation-success {
  border-radius: 10px;
  line-height: 1.5;
}
@media (max-width: 600px) {
  .nmtg-ppc-modal.nmtg-fgj-right-stage-drawer { width: 100vw !important; }
  .nmtg-fgj-right-stage-drawer .nmtg-ppc-modal-header,
  .nmtg-fgj-right-stage-drawer .nmtg-fgj-stage-modal-body { padding-left: 17px; padding-right: 17px; }
  .nmtg-fgj-right-stage-drawer .nmtg-fgj-right-meta { padding-left: 17px; padding-right: 17px; }
}

/* NMTG DEV-09H3 - Destination radio cards */

.nmtg-fgj-destinations {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin: 6px 0 12px;
}

.nmtg-fgj-destination-card {
  display: flex;
  position: relative;
  align-items: center;
  gap: 10px;
  min-height: 67px;
  min-width: 0;
  padding: 12px;
  border: 1px solid #cbd5e1;
  border-radius: 12px;
  background: #fff;
  cursor: pointer;
  transition: border-color .15s, background .15s, box-shadow .15s;
}

.nmtg-fgj-destination-card:hover {
  border-color: #2563eb;
  background: #f8fbff;
}

.nmtg-fgj-destination-card.is-selected {
  background: #eff6ff;
  border-color: #2563eb;
  box-shadow: inset 0 0 0 1px #2563eb;
}

.nmtg-fgj-destination-card:focus-within {
  outline: 2px solid #2563eb;
  outline-offset: 2px;
}

.nmtg-fgj-destination-input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
}

.nmtg-fgj-destination-mark {
  width: 18px;
  height: 18px;
  box-sizing: border-box;
  flex: 0 0 18px;
  border-radius: 50%;
  border: 2px solid #94a3b8;
  background: #fff;
}

.nmtg-fgj-destination-card.is-selected .nmtg-fgj-destination-mark {
  border-color: #2563eb;
}

.nmtg-fgj-destination-card.is-selected
.nmtg-fgj-destination-mark::after {
  content: '';
  display: block;
  width: 8px;
  height: 8px;
  margin: 3px;
  border-radius: 50%;
  background: #2563eb;
}

.nmtg-fgj-destination-icon {
  color: #64748b;
  font-size: 18px;
}

.nmtg-fgj-destination-card.is-selected .nmtg-fgj-destination-icon {
  color: #2563eb;
}

.nmtg-fgj-destination-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.nmtg-fgj-destination-copy strong {
  color: #0f172a;
  font-size: 13px;
  font-weight: 700;
}

.nmtg-fgj-destination-copy small {
  color: #64748b;
  font-size: 11px;
  line-height: 1.4;
}

@media (max-width: 680px) {
  .nmtg-fgj-destinations {
    grid-template-columns: minmax(0, 1fr);
  }
}


/* NMTG_DEV09H4_RADIO_LAYOUT_FIX_V1 */

.nmtg-fgj-destinations {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  align-items: stretch;
}

.nmtg-fgj-destinations > label.nmtg-fgj-destination-card {
  position: relative;
  display: flex;
  flex-direction: row;
  align-items: center;
  justify-content: flex-start;
  width: 100%;
  min-width: 0;
  min-height: 77px;
  box-sizing: border-box;
  margin: 0;
  padding: 12px;
  gap: 10px;
  border: 1px solid #ccd8e8;
  border-radius: 12px;
  background: #ffffff;
  box-shadow: none;
  font-size: 13px;
  font-weight: 500;
  line-height: 1.3;
  letter-spacing: normal;
  text-transform: none;
  text-align: left;
  cursor: pointer;
}

.nmtg-fgj-destinations > label.nmtg-fgj-destination-card:hover {
  background: #f7faff;
  border-color: #6aa1ef;
}

.nmtg-fgj-destinations > label.nmtg-fgj-destination-card.is-selected {
  padding: 11px;
  border: 2px solid #2563eb;
  background: #eff6ff;
  box-shadow: 0 2px 7px rgba(37, 99, 235, 0.08);
}

/* Remove the extra focus ring shown after mouse selection. */
.nmtg-fgj-destinations > label.nmtg-fgj-destination-card:focus-within {
  outline: none;
  outline-offset: 0;
}

/* Retain visible focus for keyboard navigation. */
.nmtg-fgj-destinations > label.nmtg-fgj-destination-card:has(
  .nmtg-fgj-destination-input:focus-visible
) {
  outline: 2px solid #60a5fa;
  outline-offset: 3px;
}

/* Prevent the modal's generic input styles from stretching radio inputs. */
.nmtg-fgj-destinations input.nmtg-fgj-destination-input,
.nmtg-fgj-stage-modal .nmtg-fgj-destinations input.nmtg-fgj-destination-input {
  position: absolute;
  display: block;
  width: 1px;
  min-width: 0;
  max-width: 1px;
  height: 1px;
  min-height: 0;
  max-height: 1px;
  padding: 0;
  margin: 0;
  border: 0;
  opacity: 0;
  clip-path: inset(50%);
  pointer-events: none;
}

.nmtg-fgj-destinations .nmtg-fgj-destination-mark {
  display: block;
  width: 18px;
  height: 18px;
  flex: 0 0 18px;
  box-sizing: border-box;
  margin: 0;
  border: 2px solid #9aaec7;
  border-radius: 50%;
  background: #ffffff;
}

.nmtg-fgj-destinations > .is-selected .nmtg-fgj-destination-mark {
  border-color: #2563eb;
}

.nmtg-fgj-destinations > .is-selected
.nmtg-fgj-destination-mark::after {
  content: '';
  display: block;
  width: 8px;
  height: 8px;
  margin: 3px;
  border-radius: 50%;
  background: #2563eb;
}

.nmtg-fgj-destinations .nmtg-fgj-destination-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 32px;
  width: 32px;
  height: 32px;
  border-radius: 8px;
  background: #f0f5fb;
  color: #527293;
  font-size: 16px;
  line-height: 1;
}

.nmtg-fgj-destinations > .is-selected .nmtg-fgj-destination-icon {
  background: #dbeafe;
  color: #1d4ed8;
}

.nmtg-fgj-destinations .nmtg-fgj-destination-copy {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  min-width: 0;
  margin: 0;
  gap: 4px;
  text-align: left;
  text-transform: none;
}

.nmtg-fgj-destinations .nmtg-fgj-destination-copy strong {
  display: block;
  width: 100%;
  font-size: 12px;
  font-weight: 750;
  color: #17324f;
  line-height: 1.3;
  letter-spacing: normal;
  text-transform: none;
  overflow-wrap: break-word;
}

.nmtg-fgj-destinations .nmtg-fgj-destination-copy small {
  display: block;
  width: 100%;
  font-size: 10.5px;
  font-weight: 400;
  color: #60758d;
  line-height: 1.35;
  letter-spacing: normal;
  text-transform: none;
  overflow-wrap: break-word;
}

@media (max-width: 680px) {
  .nmtg-fgj-destinations {
    grid-template-columns: minmax(0, 1fr);
  }
}


/* NMTG_DEV09I2_QC2_FRONTEND_V1 */

.nmtg-fgj-qc2-label {
  font-size: 12px;
  font-weight: 700;
  color: #244568;
  margin: 12px 0 8px;
}

.nmtg-fgj-qc2-options {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin-bottom: 12px;
}

.nmtg-fgj-stage-modal .nmtg-fgj-qc2-options label.nmtg-fgj-qc2-option {
  position: relative;
  display: flex;
  flex-direction: row;
  align-items: center;
  justify-content: center;
  gap: 8px;
  margin: 0;
  padding: 11px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 10px;
  background: #fff;
  color: #253e59;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: normal;
  text-transform: none;
  cursor: pointer;
}

.nmtg-fgj-stage-modal .nmtg-fgj-qc2-options label.nmtg-fgj-qc2-option.is-selected {
  padding: 10px 7px;
  border: 2px solid #2563eb;
  background: #eff6ff;
  color: #1d4ed8;
}

.nmtg-fgj-qc2-options input[type="radio"] {
  position: absolute;
  display: block;
  width: 1px;
  height: 1px;
  min-width: 0;
  min-height: 0;
  padding: 0;
  margin: 0;
  opacity: 0;
  clip-path: inset(50%);
}

.nmtg-fgj-qc2-dot {
  display: block;
  width: 15px;
  height: 15px;
  flex: 0 0 15px;
  box-sizing: border-box;
  border: 2px solid #9aaec7;
  border-radius: 50%;
  background: #fff;
}

.nmtg-fgj-qc2-option.is-selected .nmtg-fgj-qc2-dot {
  border-color: #2563eb;
  box-shadow: inset 0 0 0 3px #fff;
  background: #2563eb;
}

.nmtg-fgj-qc2-option:has(input:focus-visible) {
  outline: 2px solid #60a5fa;
  outline-offset: 2px;
}

@media (max-width: 500px) {
  .nmtg-fgj-qc2-options {
    grid-template-columns: 1fr;
  }
}

</style>


<style>
/* NMTG DEV-09L9: Unified Dispatch DatePicker */

.nmtg-fgj-dispatch-date {
  display: block;
  width: 100%;
  margin-bottom: 14px;
}

.nmtg-fgj-dispatch-date .p-datepicker-input,
.nmtg-fgj-dispatch-date .p-inputtext {
  width: 100%;
  min-height: 45px;
  box-sizing: border-box;
  border: 1px solid #cbd5e1;
  border-radius: 9px;
  padding: 10px 42px 10px 13px;
  font-family: inherit;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
}

.nmtg-fgj-dispatch-date-panel {
  z-index: 100200 !important;
  font-family: inherit;
}
</style>

<style scoped>
/* NMTG_PPC_JC_FIND_V1 */

.nmtg-ppc-jc-finder {
  padding: 12px 18px;
  background: #f8fbff;
  border-bottom: 1px solid #dce5ef;
}

.nmtg-ppc-jc-finder label {
  display: block;
  margin-bottom: 7px;
  font-size: 12px;
  font-weight: 700;
  color: #234365;
}

.nmtg-ppc-jc-finder-row {
  display: flex;
  gap: 9px;
}

.nmtg-ppc-jc-finder input {
  flex: 1;
  min-width: 0;
  height: 40px;
  padding: 0 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font-size: 13px;
  color: #193452;
  background: white;
}

.nmtg-ppc-jc-finder input:focus {
  outline: 2px solid #93c5fd;
  outline-offset: 1px;
}

.nmtg-ppc-jc-finder-row button {
  border: 0;
  border-radius: 8px;
  padding: 0 16px;
  background: #0879e8;
  color: white;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}

.nmtg-ppc-jc-finder-row button:disabled {
  opacity: .5;
  cursor: not-allowed;
}

.nmtg-ppc-jc-finder small {
  display: block;
  margin-top: 7px;
  color: #238449;
  font-size: 12px;
}

.nmtg-ppc-jc-finder small.is-error {
  color: #dc2626;
}

.nmtg-ppc-jc-found {
  border: 2px solid #3b82f6 !important;
  box-shadow: 0 0 0 3px #dbeafe;
}

@media (max-width: 500px) {
  .nmtg-ppc-jc-finder-row {
    flex-direction: column;
  }

  .nmtg-ppc-jc-finder-row button {
    min-height: 38px;
  }
}
</style>
<style scoped>
/* NMTG_PPC_JC_PILL_SEARCH_V2 */

.nmtg-fgj-route .nmtg-fgj-stage-shell {
  position: relative;
  display: flex;
  flex: 0 0 156px;
  width: 156px;
  min-width: 156px;
  max-width: 156px;
  align-self: stretch;
}

.nmtg-fgj-route .nmtg-fgj-stage-shell > .nmtg-fgj-stage {
  flex: 1 1 auto !important;
  width: 100% !important;
  min-width: 0 !important;
  max-width: none !important;
}

.nmtg-fgj-route .nmtg-fgj-stage-shell.is-ppc > .nmtg-fgj-stage {
  min-height: 164px !important;
  padding-bottom: 48px !important;
}

.nmtg-fgj-pill-jc {
  position: absolute;
  bottom: 10px;
  left: 9px;
  right: 9px;
  height: 31px;
  display: flex;
  align-items: center;
  overflow: hidden;
  background: #fff;
  border: 1px solid #bfcee0;
  border-radius: 6px;
  z-index: 2;
}

.nmtg-fgj-pill-jc:focus-within {
  border-color: #1683e9;
  box-shadow: 0 0 0 2px #dbeafe;
}

.nmtg-fgj-pill-jc input {
  flex: 1;
  width: 0;
  min-width: 0;
  height: 100%;
  border: 0;
  outline: none;
  background: transparent;
  padding: 0 7px;
  font-size: 11px;
  color: #173b60;
}

.nmtg-fgj-pill-jc button {
  width: 30px;
  height: 100%;
  border: 0;
  border-left: 1px solid #e2e8f0;
  background: #edf5ff;
  color: #0877cd;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
}

.nmtg-fgj-pill-jc button:hover {
  background: #dbeafe;
}

.nmtg-fgj-pill-jc button:disabled {
  opacity: .5;
  cursor: wait;
}

.nmtg-fgj-pill-jc-error {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  z-index: 20;
  width: 200px;
  padding: 7px 9px;
  border: 1px solid #fecaca;
  border-radius: 6px;
  background: #fff5f5;
  color: #b91c1c;
  font-size: 11px;
  box-shadow: 0 3px 12px rgba(0,0,0,.08);
}
</style>
<style>
/* NMTG_PPC_JC_AUTOCOMPLETE_V3 */

.nmtg-fgj-pill-jc {
  overflow: visible !important;
}

.nmtg-fgj-jc-autocomplete {
  display: flex !important;
  flex: 1 1 auto;
  width: 0;
  min-width: 0;
  height: 100%;
  align-items: stretch;
}

.nmtg-fgj-jc-autocomplete .p-autocomplete-input {
  flex: 1 1 auto !important;
  width: 0 !important;
  min-width: 0 !important;
  height: 100% !important;
  padding: 0 5px !important;
  border: 0 !important;
  border-radius: 0 !important;
  box-shadow: none !important;
  font-size: 11px !important;
  color: #173b60 !important;
  background: transparent !important;
}

.nmtg-fgj-jc-autocomplete .p-autocomplete-dropdown {
  flex: 0 0 23px !important;
  width: 23px !important;
  min-width: 23px !important;
  height: 100% !important;
  padding: 0 !important;
  border: 0 !important;
  border-left: 1px solid #e2e8f0 !important;
  border-radius: 0 !important;
  background: #f1f5f9 !important;
  color: #315779 !important;
}

.nmtg-fgj-jc-option {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 4px 2px;
  font-size: 12px;
  color: #193452;
}

.nmtg-fgj-jc-option strong {
  font-weight: 700;
}

.nmtg-fgj-jc-option small {
  color: #64748b;
  font-size: 11px;
}

.p-autocomplete-overlay:has(.nmtg-fgj-jc-option) {
  z-index: 100200 !important;
  min-width: 230px !important;
  max-width: 340px !important;
  max-height: 290px;
  overflow-y: auto;
}
</style>
<style>
/* NMTG_PPC_JC_LINK_V1 */

.nmtg-fgj-stage-shell.is-ppc .nmtg-fgj-pill-jc {
  right: 43px !important;
}

.nmtg-fgj-pill-link-jcs {
  position: absolute;
  right: 9px;
  bottom: 10px;
  z-index: 3;
  width: 29px;
  height: 31px;
  border: 1px solid #bfd4ee;
  border-radius: 7px;
  background: #eaf3ff;
  color: #1767bd;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
}

.nmtg-fgj-pill-link-jcs:hover {
  background: #dbeafe;
}

.nmtg-jc-link-overlay {
  position: fixed;
  inset: 0;
  z-index: 110000;
  background: rgba(16,31,51,.45);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 18px;
}

.nmtg-jc-link-dialog {
  width: min(420px, 100%);
  background: white;
  border-radius: 14px;
  box-shadow: 0 18px 65px rgba(0,0,0,.25);
  overflow: hidden;
  color: #193452;
}

.nmtg-jc-link-dialog header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  padding: 18px 20px;
  border-bottom: 1px solid #e4edf6;
}

.nmtg-jc-link-dialog h3 {
  margin: 0 0 5px;
  font-size: 17px;
}

.nmtg-jc-link-dialog p {
  margin: 0;
  font-size: 12px;
  color: #64748b;
}

.nmtg-jc-link-dialog header button {
  border: 0;
  background: transparent;
  font-size: 24px;
  cursor: pointer;
}

.nmtg-jc-link-dialog form {
  padding: 18px 20px 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.nmtg-jc-link-dialog label {
  font-size: 13px;
  font-weight: 700;
}

.nmtg-jc-link-dialog textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 12px;
  border: 1px solid #cbd5e1;
  border-radius: 9px;
  font-family: inherit;
  resize: vertical;
}

.nmtg-jc-link-dialog small {
  color: #64748b;
  font-size: 11px;
  line-height: 1.5;
}

.nmtg-jc-link-dialog .nmtg-jc-link-error {
  color: #b91c1c;
  font-size: 12px;
}

.nmtg-jc-link-dialog footer {
  display: flex;
  gap: 9px;
  justify-content: flex-end;
  margin-top: 10px;
}

.nmtg-jc-link-dialog footer button {
  border-radius: 8px;
  padding: 10px 13px;
  cursor: pointer;
  font-weight: 700;
  font-size: 12px;
}

.nmtg-jc-link-cancel {
  background: white;
  border: 1px solid #cbd5e1;
  color: #334155;
}

.nmtg-jc-link-save {
  background: #0879e8;
  border: 1px solid #0879e8;
  color: white;
}

.nmtg-jc-link-dialog footer button:disabled {
  opacity: .5;
  cursor: wait;
}
</style>
<style>
/* NMTG_PPC_INLINE_JC_LINK_V5 */

.nmtg-fgj-route
.nmtg-fgj-stage-shell.is-ppc > .nmtg-fgj-stage {
  min-height: 222px !important;
  padding-bottom: 105px !important;
}

.nmtg-fgj-route
.nmtg-fgj-stage-shell.is-ppc
.nmtg-fgj-inline-jc-v5 {
  position: absolute !important;
  left: 8px !important;
  right: 8px !important;
  bottom: 8px !important;
  width: auto !important;
  height: auto !important;
  min-height: 0 !important;
  padding: 6px !important;
  border: 1px solid #d4e1f0 !important;
  border-radius: 8px !important;
  background: rgba(255,255,255,.97) !important;
  display: flex !important;
  flex-direction: column !important;
  gap: 5px !important;
  box-sizing: border-box;
  overflow: visible !important;
  z-index: 3;
}

.nmtg-fgj-inline-jc-v5 label {
  color: #23456b;
  font-size: 10px;
  font-weight: 700;
}

.nmtg-fgj-inline-jc-row {
  display: flex;
  gap: 4px;
  align-items: stretch;
}

.nmtg-fgj-inline-jc-row textarea {
  flex: 1 1 auto;
  min-width: 0;
  width: 0;
  height: 42px;
  box-sizing: border-box;
  resize: none;
  padding: 5px 6px;
  border: 1px solid #bfcee0;
  border-radius: 5px;
  background: white;
  font: 11px/15px inherit;
  color: #163957;
  outline: none;
  overflow-y: auto;
}

.nmtg-fgj-inline-jc-row textarea:focus {
  border-color: #1683e9;
  box-shadow: 0 0 0 2px #dbeafe;
}

.nmtg-fgj-inline-jc-row button {
  flex: 0 0 28px;
  width: 28px;
  border: 0;
  border-radius: 5px;
  background: #0879e8;
  color: white;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
}

.nmtg-fgj-inline-jc-row button:hover {
  background: #0366c5;
}

.nmtg-fgj-inline-jc-row button:disabled {
  opacity: .5;
  cursor: not-allowed;
}

.nmtg-fgj-inline-jc-feedback {
  display: block;
  color: #15803d;
  font-size: 10px;
  line-height: 1.35;
  overflow-wrap: anywhere;
}

.nmtg-fgj-inline-jc-feedback.is-error {
  color: #dc2626;
}
</style>
<style>
/* NMTG_PPC_INLINE_LAYOUT_V6 */

.nmtg-fgj-route .nmtg-fgj-stage-shell.is-ppc {
  display: flex !important;
  flex-direction: column !important;
  flex: 0 0 174px !important;
  width: 174px !important;
  min-width: 174px !important;
  max-width: 174px !important;
  height: auto !important;
  align-self: flex-start !important;
  position: relative !important;
  background: #f8fbff;
  border: 1px solid #cbd9e9;
  border-radius: 10px;
  overflow: hidden;
  box-sizing: border-box;
}

.nmtg-fgj-route
.nmtg-fgj-stage-shell.is-ppc > .nmtg-fgj-stage {
  flex: 0 0 auto !important;
  width: 100% !important;
  min-width: 0 !important;
  max-width: 100% !important;
  height: auto !important;
  min-height: 126px !important;
  padding: 12px !important;
  padding-bottom: 12px !important;
  margin: 0 !important;
  border-radius: 9px 9px 0 0 !important;
  border-bottom: 0 !important;
  box-shadow: none !important;
  box-sizing: border-box;
}

.nmtg-fgj-stage-shell.is-ppc
.nmtg-fgj-jc-inline-v6 {
  position: static !important;
  inset: auto !important;
  display: flex !important;
  flex-direction: column !important;
  flex: 0 0 auto !important;
  width: 100% !important;
  min-width: 0 !important;
  height: auto !important;
  min-height: 0 !important;
  padding: 9px !important;
  margin: 0 !important;
  gap: 6px !important;
  background: #f8fbff !important;
  border: 0 !important;
  border-top: 1px solid #dce6f2 !important;
  border-radius: 0 0 9px 9px !important;
  box-sizing: border-box !important;
  overflow: visible !important;
  z-index: 1;
}

.nmtg-fgj-jc-inline-v6 label {
  display: block;
  font-size: 11px;
  font-weight: 700;
  color: #254768;
}

.nmtg-fgj-jc-row-v6 {
  display: flex !important;
  flex-direction: row !important;
  align-items: center !important;
  gap: 5px !important;
  width: 100%;
  min-width: 0;
}

.nmtg-fgj-jc-row-v6 input {
  display: block !important;
  flex: 1 1 auto !important;
  width: 0 !important;
  min-width: 0 !important;
  height: 33px !important;
  padding: 0 8px !important;
  border: 1px solid #cbd5e1 !important;
  border-radius: 6px !important;
  background: #fff !important;
  color: #193452 !important;
  font-family: inherit !important;
  font-size: 11px !important;
  box-sizing: border-box !important;
  outline: none;
}

.nmtg-fgj-jc-row-v6 input:focus {
  border-color: #1683e9 !important;
  box-shadow: 0 0 0 2px #dbeafe;
}

.nmtg-fgj-jc-row-v6 button {
  display: flex !important;
  align-items: center;
  justify-content: center;
  flex: 0 0 32px !important;
  width: 32px !important;
  height: 33px !important;
  padding: 0 !important;
  border: 0 !important;
  border-radius: 6px !important;
  background: #0879e8 !important;
  color: white !important;
  cursor: pointer;
}

.nmtg-fgj-jc-row-v6 button:disabled {
  opacity: .5;
  cursor: not-allowed;
}

.nmtg-fgj-jc-feedback-v6 {
  display: block;
  font-size: 10px;
  line-height: 1.4;
  color: #15803d;
  overflow-wrap: anywhere;
}

.nmtg-fgj-jc-feedback-v6.is-error {
  color: #dc2626;
}
</style>
<style>
/* NMTG_DYNAMIC_BOM_JC_FIELDS_V1 */
.nmtg-fgj-route .nmtg-fgj-stage-shell.is-ppc {
  flex-basis: 258px !important;
  width: 258px !important;
  min-width: 258px !important;
  max-width: 258px !important;
}
.nmtg-fgj-jc-bom-heading { font-size: 12px; font-weight: 800; color: #173d64; }
.nmtg-fgj-jc-bom-item {
  display: grid; gap: 5px; min-width: 0;
  padding: 9px 7px; border: 1px solid #d7e5f2;
  border-radius: 8px; background: white;
}
.nmtg-fgj-jc-bom-item label { line-height: 1.35; overflow-wrap: anywhere; }
.nmtg-fgj-jc-bom-item label strong { display: block; font-size: 11px; }
.nmtg-fgj-jc-bom-item label span { display: block; font-size: 10px; color: #64748b; }
.nmtg-fgj-jc-bom-item input {
  display: block; width: 100%; min-width: 0; height: 35px;
  box-sizing: border-box; padding: 7px 8px;
  border: 1px solid #cbd5e1; border-radius: 6px;
  background: #fff; color: #1e293b; font-size: 11px;
}
.nmtg-fgj-jc-bom-item input:focus { outline: 2px solid #bfdbfe; border-color: #2563eb; }
.nmtg-fgj-jc-bom-linked { color: #15803d; font-size: 10px; overflow-wrap: anywhere; }
.nmtg-fgj-jc-bom-status { color: #64748b; font-size: 11px; line-height: 1.5; }
.nmtg-fgj-jc-bom-save {
  border: 0; border-radius: 7px; background: #0879e8;
  color: white; font-size: 11px; font-weight: 750;
  padding: 9px 7px; cursor: pointer;
}
.nmtg-fgj-jc-bom-save:disabled { opacity: .5; cursor: not-allowed; }

/* NMTG_SFG_FULLWIDTH_LAYOUT_DEV_V1 */

/* Keep the Production SFG pill compact. */
.nmtg-fgj-route .nmtg-fgj-stage-shell.is-ppc {
    flex: 0 0 174px !important;
    width: 174px !important;
    min-width: 174px !important;
    max-width: 174px !important;
    align-self: stretch !important;
}

.nmtg-fgj-route .nmtg-fgj-stage-shell.is-ppc > .nmtg-fgj-stage {
    min-height: 126px !important;
    padding: 12px !important;
    border-radius: 9px !important;
    border-bottom: 1px solid #dce6f2 !important;
}

/* New full-width entry panel. */
.nmtg-fgj-sfg-entry-panel {
    width: 100%;
    box-sizing: border-box;
    margin-top: 14px;
    padding: 20px 22px;
    background: #fff;
    border: 1px solid #dce6f2;
    border-radius: 12px;
}

.nmtg-fgj-sfg-entry-count {
    display: inline-flex;
    align-items: center;
    padding: 7px 12px;
    border-radius: 20px;
    background: #eef5ff;
    color: #1859a0;
    font-size: 12px;
    font-weight: 750;
    white-space: nowrap;
}

.nmtg-fgj-sfg-entry-panel .nmtg-fgj-sfg-entry-form {
    display: grid !important;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)) !important;
    gap: 14px !important;
    width: 100% !important;
    min-width: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
    background: transparent !important;
    border: 0 !important;
    position: static !important;
    height: auto !important;
    box-sizing: border-box;
}

.nmtg-fgj-sfg-entry-panel .nmtg-fgj-jc-bom-heading,
.nmtg-fgj-sfg-entry-panel .nmtg-fgj-jc-bom-status,
.nmtg-fgj-sfg-entry-panel .nmtg-fgj-jc-feedback-v6,
.nmtg-fgj-sfg-entry-panel .nmtg-fgj-jc-bom-save {
    grid-column: 1 / -1;
}

.nmtg-fgj-sfg-entry-panel .nmtg-fgj-jc-bom-heading {
    font-size: 13px;
    font-weight: 750;
    color: #24486b;
}

.nmtg-fgj-sfg-entry-panel .nmtg-fgj-jc-bom-item {
    padding: 15px;
    gap: 10px;
    background: #f8fbff;
    border: 1px solid #d8e5f3;
    border-radius: 10px;
}

.nmtg-fgj-sfg-entry-panel .nmtg-fgj-jc-bom-item label strong {
    display: block;
    font-size: 13px;
    line-height: 1.45;
}

.nmtg-fgj-sfg-entry-panel .nmtg-fgj-jc-bom-item label span {
    display: block;
    margin-top: 4px;
    font-size: 11px;
}

.nmtg-fgj-sfg-entry-panel .nmtg-fgj-jc-bom-item input {
    width: 100%;
    height: 42px;
    font-size: 13px;
    padding: 9px 12px;
}

.nmtg-fgj-sfg-entry-panel .nmtg-fgj-jc-bom-save {
    justify-self: end;
    min-width: 220px;
    min-height: 42px;
    padding: 11px 18px;
    font-size: 13px;
    border-radius: 8px;
}

@media (max-width: 650px) {
    .nmtg-fgj-sfg-entry-panel {
        padding: 14px;
    }

    .nmtg-fgj-sfg-entry-panel .nmtg-fgj-section-head {
        flex-wrap: wrap;
    }

    .nmtg-fgj-sfg-entry-panel .nmtg-fgj-sfg-entry-form {
        grid-template-columns: 1fr !important;
    }

    .nmtg-fgj-sfg-entry-panel .nmtg-fgj-jc-bom-save {
        justify-self: stretch;
        width: 100%;
    }
}
</style>

<style>

/* NMTG_SOURCE_DRAWER_ALIGN_FIX_V2 */

.nmtg-source-pilot-drawer .nmtg-fgj-stage-modal-body {
    display: block;
    padding: 24px;
}

.nmtg-source-pilot-drawer
.nmtg-fgj-panel[aria-label="Department Entry"] {
    width: 100%;
    margin: 0 !important;
    padding: 0 !important;
    border: none !important;
    border-radius: 0 !important;
    box-shadow: none !important;
    background: transparent !important;
}

.nmtg-source-pilot-drawer
.nmtg-fgj-panel[aria-label="Department Entry"]
> .nmtg-fgj-section-head {
    display: none;
}

.nmtg-source-pilot-drawer form {
    display: grid !important;
    grid-template-columns: minmax(0, 1fr);
    max-width: none !important;
    width: 100%;
    gap: 18px !important;
}

.nmtg-source-pilot-drawer form > label {
    display: grid;
    gap: 8px;
    margin: 0;
    width: 100%;
    font-size: 14px;
    font-weight: 650;
    text-align: left;
}

.nmtg-source-pilot-drawer form input[type="number"],
.nmtg-source-pilot-drawer form textarea {
    width: 100% !important;
    box-sizing: border-box;
    font-size: 14px;
    padding: 12px;
    border: 1px solid #cbd5e1;
    border-radius: 9px;
}

.nmtg-source-pilot-drawer form input[type="number"] {
    min-height: 46px;
}

.nmtg-source-pilot-drawer form textarea {
    min-height: 90px;
    resize: vertical;
}

.nmtg-source-pilot-drawer
form > label.nmtg-source-pilot-confirm {
    display: flex !important;
    flex-direction: row !important;
    justify-content: flex-start !important;
    align-items: flex-start !important;
    gap: 12px !important;
    width: 100%;
    margin: 0;
    font-size: 13px;
    font-weight: 500;
    line-height: 1.5;
    text-align: left;
}

.nmtg-source-pilot-drawer
.nmtg-source-pilot-confirm input[type="checkbox"] {
    flex: 0 0 18px !important;
    display: block;
    width: 18px !important;
    min-width: 18px !important;
    max-width: 18px !important;
    height: 18px !important;
    margin: 2px 0 0 !important;
    padding: 0 !important;
    accent-color: #0879e8;
}

.nmtg-source-pilot-drawer
.nmtg-source-pilot-confirm span {
    flex: 1 1 auto;
    min-width: 0;
    text-align: left;
}

.nmtg-source-pilot-drawer
form .nmtg-fgj-jc-bom-save {
    display: flex;
    justify-content: center;
    align-items: center;
    gap: 9px;
    width: 100% !important;
    min-height: 46px;
    padding: 12px 18px;
    border-radius: 9px;
    font-size: 14px;
    font-weight: 700;
}

</style>

<style>

/* NMTG_SOURCE_REVERT_ASSEMBLY_UI_V1 */
.nmtg-source-pilot-drawer .nmtg-source-extra-form,
.nmtg-source-pilot-drawer .nmtg-source-extra-action {
    display: grid;
    gap: 18px;
    width: 100%;
}

.nmtg-source-pilot-drawer .nmtg-source-extra-form > label {
    display: grid;
    gap: 8px;
    font-size: 14px;
    font-weight: 650;
}

.nmtg-source-pilot-drawer .nmtg-source-extra-form
input[type="number"],
.nmtg-source-pilot-drawer .nmtg-source-extra-form textarea {
    width: 100%;
    min-height: 46px;
    padding: 12px;
    box-sizing: border-box;
    border: 1px solid #cbd5e1;
    border-radius: 9px;
    font: inherit;
}

.nmtg-source-pilot-drawer .nmtg-source-extra-status {
    background: #f1f5f9;
    border-radius: 9px;
    padding: 14px;
    font-size: 14px;
}

.nmtg-source-pilot-drawer .nmtg-source-route-choices {
    display: grid;
    gap: 10px;
    margin: 0;
    padding: 12px;
    border: 1px solid #cbd5e1;
    border-radius: 9px;
}

.nmtg-source-pilot-drawer .nmtg-source-route-choices legend {
    padding: 0 5px;
    font-size: 14px;
    font-weight: 700;
}

.nmtg-source-pilot-drawer .nmtg-source-route-choices label {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 10px;
    border-radius: 8px;
    cursor: pointer;
}

.nmtg-source-pilot-drawer
.nmtg-source-route-choices input[type="radio"],
.nmtg-source-pilot-drawer
.nmtg-source-pilot-confirm input[type="checkbox"] {
    display: inline-block;
    flex: 0 0 18px;
    width: 18px !important;
    min-width: 18px !important;
    max-width: 18px !important;
    height: 18px !important;
    margin: 0 !important;
}

.nmtg-source-pilot-drawer .nmtg-source-extra-buttons {
    display: flex;
    gap: 12px;
}

.nmtg-source-pilot-drawer .nmtg-source-extra-buttons button {
    flex: 1;
    min-height: 44px;
}

.nmtg-source-pilot-drawer .nmtg-source-revert-button {
    border: 1px solid #b4232a;
    background: #fff5f5;
    color: #b4232a;
    border-radius: 9px;
    padding: 12px 16px;
    font-weight: 700;
    cursor: pointer;
}

.nmtg-source-pilot-drawer .nmtg-source-extra-form
.nmtg-fgj-jc-bom-save {
    width: 100%;
    min-height: 46px;
    font-size: 14px;
}

.nmtg-source-pilot-drawer .nmtg-source-error {
    color: #b42318;
    font-size: 13px;
}

</style>

<style>

/* NMTG_SOURCE_ASSEMBLY_NATIVE_LAYOUT_V1 */

.nmtg-source-pilot-drawer .nmtg-source-assembly-status {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin-top: 12px;
  padding: 7px 12px;
  border: 1px solid #d9e4f0;
  border-radius: 24px;
  font-size: 12px;
  font-weight: 700;
  color: #54708f;
}

.nmtg-source-pilot-drawer .nmtg-source-native-assembly {
  width: 100%;
  max-width: none !important;
  display: grid !important;
  gap: 18px !important;
  margin: 0;
}

.nmtg-source-pilot-drawer .nmtg-source-transition {
  margin: 0 !important;
}

.nmtg-source-pilot-drawer .nmtg-source-assembly-content {
  display: grid;
  gap: 18px;
  padding: 18px;
  background: #fff;
  border: 1px solid #dce5f0;
  border-radius: 13px;
}

.nmtg-source-pilot-drawer .nmtg-source-qty-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.nmtg-source-pilot-drawer .nmtg-source-qty-card {
  display: flex !important;
  flex-direction: column;
  justify-content: center;
  gap: 12px;
  min-width: 0;
  margin: 0;
  padding: 13px;
  border: 1px solid #dce5f0;
  border-radius: 11px;
  background: #f8fafc;
}

.nmtg-source-pilot-drawer .nmtg-source-qty-card > span,
.nmtg-source-pilot-drawer .nmtg-source-remarks > span {
  font-size: 12px;
  font-weight: 750;
  color: #536c8a;
  text-transform: uppercase;
}

.nmtg-source-pilot-drawer .nmtg-source-qty-card > strong {
  color: #2454d4;
  font-size: 19px;
  font-weight: 800;
}

.nmtg-source-pilot-drawer .nmtg-source-qty-actual input {
  width: 100%;
  height: 46px;
  box-sizing: border-box;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  padding: 10px 12px;
  font-size: 14px;
}

.nmtg-source-pilot-drawer .nmtg-source-route-cards {
  display: block;
  margin: 0;
  padding: 0;
  border: 0;
  min-width: 0;
}

.nmtg-source-pilot-drawer .nmtg-source-route-cards legend {
  margin-bottom: 10px;
  padding: 0;
  font-size: 12px;
  font-weight: 750;
  color: #536c8a;
}

.nmtg-source-pilot-drawer .nmtg-source-route-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.nmtg-source-pilot-drawer .nmtg-source-destination-card {
  display: flex !important;
  flex-direction: row !important;
  align-items: center !important;
  gap: 10px;
  margin: 0;
  padding: 13px;
  min-width: 0;
  min-height: 82px;
  border: 1px solid #cbdced;
  border-radius: 11px;
  background: #fff;
  cursor: pointer;
}

.nmtg-source-pilot-drawer
.nmtg-source-destination-card.is-selected {
  border: 2px solid #2563eb;
  background: #eff6ff;
}

.nmtg-source-pilot-drawer
.nmtg-source-destination-card input[type="radio"] {
  position: static !important;
  display: block;
  flex: 0 0 18px;
  width: 18px !important;
  min-width: 18px !important;
  max-width: 18px !important;
  height: 18px !important;
  margin: 0 !important;
  padding: 0 !important;
  accent-color: #2563eb;
}

.nmtg-source-pilot-drawer .nmtg-source-destination-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 34px;
  width: 34px;
  height: 34px;
  border-radius: 8px;
  color: #51789d;
  background: #f0f5fa;
}

.nmtg-source-pilot-drawer .nmtg-source-destination-text {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.nmtg-source-pilot-drawer .nmtg-source-destination-text strong {
  font-size: 13px;
  color: #1b3554;
}

.nmtg-source-pilot-drawer .nmtg-source-destination-text small {
  font-size: 11px;
  line-height: 1.4;
  color: #64748b;
}

.nmtg-source-pilot-drawer .nmtg-source-remarks {
  display: grid;
  gap: 8px;
  margin: 0;
}

.nmtg-source-pilot-drawer .nmtg-source-remarks textarea {
  min-height: 54px;
  width: 100%;
  box-sizing: border-box;
}

.nmtg-source-pilot-drawer .nmtg-source-assembly-footer {
  display: flex;
  align-items: stretch;
  gap: 12px;
  margin-top: 3px;
}

.nmtg-source-pilot-drawer .nmtg-source-assembly-footer button {
  min-height: 46px;
}

.nmtg-source-pilot-drawer
.nmtg-source-assembly-footer .nmtg-fgj-operation-button {
  width: auto !important;
  flex: 1 1 auto;
  margin: 0;
}

@media (max-width: 600px) {
  .nmtg-source-pilot-drawer .nmtg-source-qty-grid,
  .nmtg-source-pilot-drawer .nmtg-source-route-grid {
    grid-template-columns: 1fr;
  }

  .nmtg-source-pilot-drawer .nmtg-source-assembly-content {
    padding: 12px;
  }
}

</style>

<style>

/* NMTG_SOURCE_FG_TAIL_UI_V1 */
.nmtg-source-pilot-drawer .nmtg-source-tail {
  display: grid;
  gap: 18px;
  width: 100%;
}

.nmtg-source-pilot-drawer .nmtg-source-tail-qty-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.nmtg-source-pilot-drawer
.nmtg-source-tail-qty-grid .nmtg-fgj-modal-qty-cell {
  min-width: 0;
  padding: 15px;
  background: #f8fafc;
  border: 1px solid #dce5f0;
  border-radius: 11px;
}

.nmtg-source-pilot-drawer
.nmtg-source-tail-qty-grid strong {
  display: block;
  margin-top: 10px;
  font-size: 19px;
  font-weight: 800;
  color: #2454d4;
}

.nmtg-source-pilot-drawer .nmtg-source-tail-form {
  display: grid;
  gap: 17px;
  width: 100%;
}

.nmtg-source-pilot-drawer .nmtg-source-tail-form > label {
  display: grid;
  gap: 8px;
  margin: 0;
  font-size: 14px;
  font-weight: 650;
}

.nmtg-source-pilot-drawer
.nmtg-source-tail-form input[type="number"],
.nmtg-source-pilot-drawer
.nmtg-source-tail-form textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 12px;
  border: 1px solid #cbd5e1;
  border-radius: 9px;
  font: inherit;
}

.nmtg-source-pilot-drawer
.nmtg-source-tail-form input[type="number"] {
  min-height: 46px;
}

.nmtg-source-pilot-drawer .nmtg-source-tail-actions {
  display: flex;
  gap: 12px;
  align-items: stretch;
}

.nmtg-source-pilot-drawer .nmtg-source-tail-actions button {
  min-height: 46px;
}

.nmtg-source-pilot-drawer
.nmtg-source-tail-actions .nmtg-fgj-operation-button {
  width: auto;
  flex: 1;
}

.nmtg-source-pilot-drawer .nmtg-source-tail-completed {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 13px;
  border: 1px solid #bbdfca;
  border-radius: 9px;
  background: #f0fdf4;
  color: #166534;
  font-weight: 700;
}

@media (max-width: 600px) {
  .nmtg-source-pilot-drawer .nmtg-source-tail-qty-grid {
    grid-template-columns: 1fr;
  }
}


.nmtg-fgj-verified-drawer {
  font-family: "IBM Plex Sans", Arial, sans-serif;
}
.nmtg-fgj-verified-drawer input[type="number"] {
  min-height: 44px;
  min-width: 0;
  padding: 8px 12px;
  border: 1px solid #cbd5e1;
  background: #fff;
  color: #173452;
  font: inherit;
  font-size: 15px;
}
.nmtg-fgj-verified-drawer button,
.nmtg-fgj-verified-drawer textarea {
  font-family: inherit;
}
.nmtg-fgj-verified-drawer .nmtg-ppc-modal-close {
  flex: 0 0 44px;
  width: 44px !important;
  min-height: 44px;
}
.nmtg-fgj-verified-drawer .nmtg-fgj-single-qty {
  grid-template-columns: minmax(0, 1fr);
}
.nmtg-fgj-verified-drawer .nmtg-fgj-stage-modal-body {
  gap: 14px;
}
.nmtg-fgj-verified-drawer .nmtg-fgj-activity-details,
.nmtg-fgj-verified-drawer .nmtg-fgj-modal-qty-grid {
  margin-bottom: 0;
}
.nmtg-fgj-verified-drawer .nmtg-fgj-stage-is-assembly > .nmtg-fgj-stage-panel {
  margin-top: 0 !important;
}
.nmtg-fgj-verified-drawer .nmtg-fgj-stage-panel {
  margin-bottom: 0 !important;
}
.nmtg-fgj-destination-form,
.nmtg-fgj-receipt-panel {
  display: grid;
  gap: 10px;
}
.nmtg-fgj-verified-drawer .nmtg-fgj-operation-panel:has(> .nmtg-fgj-destination-form) {
  margin: 0;
  padding: 16px;
}
.nmtg-fgj-verified-drawer .nmtg-fgj-destinations {
  margin: 0;
}
.nmtg-fgj-verified-drawer .nmtg-fgj-destinations > .nmtg-fgj-destination-card {
  box-sizing: border-box;
  min-height: 72px;
}
.nmtg-fgj-verified-drawer .nmtg-fgj-destination-form textarea,
.nmtg-fgj-verified-drawer .nmtg-fgj-receipt-panel textarea {
  min-height: 58px;
  padding: 10px 12px;
  border: 1px solid #cbd5e1;
  resize: vertical;
}
.nmtg-fgj-drawer-footer {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: flex-end;
  gap: 14px;
  padding: 12px 26px;
  background: #fff;
  border-top: 1px solid #dce5f0;
}
.nmtg-fgj-drawer-footer:empty {
  display: none;
}
.nmtg-fgj-drawer-footer .nmtg-fgj-modal-actions {
  flex: 1 1 auto;
  margin: 0 !important;
}
.nmtg-fgj-drawer-footer .nmtg-fgj-operation-button,
.nmtg-fgj-drawer-footer .nmtg-fgj-modal-cancel {
  min-height: 44px !important;
  white-space: normal;
}
.nmtg-fgj-drawer-footer > .nmtg-fgj-operation-button {
  flex: 0 0 auto;
  width: auto;
  min-width: 176px;
}
.nmtg-fgj-drawer-footer > p {
  flex: 1 1 0;
  min-width: 0;
  overflow-wrap: anywhere;
  margin: 0;
  font-size: 13px;
  line-height: 1.4;
  color: #475569;
}
.nmtg-fgj-drawer-footer .nmtg-fgj-footer-error {
  color: #b42318;
}
.nmtg-fgj-reversal-section {
  flex: 0 0 auto;
  padding: 14px 16px;
  border: 1px solid #e4d9d9;
  border-radius: 12px;
  background: #fff;
}
.nmtg-fgj-reversal-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.nmtg-fgj-reversal-heading h3,
.nmtg-fgj-receipt-panel h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}
.nmtg-fgj-reversal-section .nmtg-fgj-modal-cancel,
.nmtg-fgj-reversal-section button {
  min-height: 44px !important;
}
.nmtg-fgj-reversal-section .nmtg-fgj-stage-panel {
  margin-top: 12px !important;
}
.nmtg-fgj-reversal-section .nmtg-fgj-revert-button:not(:disabled) {
  color: #b42318;
  border: 1px solid #e8b2b2;
  background: #fff5f5;
}
@media (max-width: 600px) {
  .nmtg-fgj-drawer-footer {
    flex-wrap: wrap;
    padding: 10px 17px;
  }
  .nmtg-fgj-drawer-footer > p,
  .nmtg-fgj-drawer-footer > .nmtg-fgj-operation-button {
    flex: 1 0 100%;
    width: 100%;
  }
  .nmtg-fgj-drawer-footer .nmtg-fgj-modal-actions {
    flex-direction: row;
  }
  .nmtg-fgj-drawer-footer .nmtg-fgj-modal-actions .nmtg-fgj-modal-cancel,
  .nmtg-fgj-reversal-heading button {
    width: auto !important;
  }
  .nmtg-fgj-drawer-footer .nmtg-fgj-modal-actions .nmtg-fgj-operation-button {
    width: auto !important;
    min-width: 0;
  }
}
</style>
