<script setup>
import {
    computed, onMounted, onBeforeUnmount, ref, watch
} from 'vue';

import NMTGStandardTable from '../shared/NMTGStandardTable.vue';
import DispatchSoToWoAllocator from './DispatchSoToWoAllocator.vue';

// NMTG_UNALLOCATED_NATIVE_TOAST_V1
const emit = defineEmits(['allocation-saved']);

// NMTG_UNALLOCATED_SO_TAB_UI_V1
// NMTG_UNALLOCATED_SO_JMS_GRID_V3

// NMTG_SO_TO_WO_ADVANCE_UI_PARITY_V2
const columns = [
  { key: 'action', label: 'Assign WO', width: 145 },
  { key: 'so_no', label: 'SO No.', width: 125 },
  { key: 'customer_name', label: 'Customer Name', width: 255 },
  { key: 'family_key', label: 'Product Family', width: 170 },
  { key: 'model_key', label: 'Model', width: 145 },
  { key: 'size_key', label: 'Size', width: 165 },
  { key: 'pending_qty', label: 'Pending Qty', width: 135 },
  { key: 'delivery_date', label: 'Delivery Date', width: 155 },
  { key: 'match_status', label: 'Matching Status', width: 190 },
  { key: 'source_row', label: 'Excel Row', width: 115 },

];

const rows = ref([]);
const assignTarget = ref(null);
const summary = ref(null);
const sourceName = ref('');
const loading = ref(false);
const error = ref('');
const search = ref('');
const status = ref('all');

const page = ref(1);
const pageSize = ref(50);
const sortField = ref('delivery_date');
const sortAsc = ref(true);

const hiddenColumns = ref([]);
const columnMenuOpen = ref(false);
const columnFilters = ref({});
const activeFilter = ref('');
const filterSearch = ref('');
const filterDraft = ref([]);
const filterPopupPosition = ref({ top: 80, left: 300 });

let requestSequence = 0;

const numberFormat = new Intl.NumberFormat('en-IN');

function formatQty(value) {
  return numberFormat.format(Number(value || 0));
}

function formatDate(value) {
  const date = String(value || '');

  if (!/^\d{4}-\d{2}-\d{2}/.test(date)) {
    return '-';
  }

  return (
    date.slice(8, 10) + '/' +
    date.slice(5, 7) + '/' +
    date.slice(0, 4)
  );
}

async function load() {
  const sequence = ++requestSequence;
  loading.value = true;
  error.value = '';

  try {
    const response = await fetch(
      '/api/dispatch-planning/so-source/unallocated',
      { credentials: 'same-origin' }
    );

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw new Error(
        data.error || 'Unable to load unallocated SOs'
      );
    }

    if (data.truncated) {
      throw new Error(
        'The API returned incomplete results. Please check the source.'
      );
    }

    if (sequence !== requestSequence) return;

    rows.value = Array.isArray(data.rows) ? data.rows : [];
    summary.value = data.summary || null;
    sourceName.value = data.source_name || '';
    page.value = 1;
  } catch (err) {
    if (sequence === requestSequence) {
      error.value = err.message || 'Could not load records';
    }
  } finally {
    if (sequence === requestSequence) {
      loading.value = false;
    }
  }
}

function cellValue(line, key) {
  const value = line[key];

  if (value === null || value === undefined || value === '') {
    return '-';
  }

  return String(value);
}

const visibleColumns = computed(() =>
  columns.filter(col => !hiddenColumns.value.includes(col.key))
);

function setColumnVisible(key, checked) {
  if (checked) {
    hiddenColumns.value = hiddenColumns.value.filter(
      item => item !== key
    );
  } else if (visibleColumns.value.length > 1) {
    hiddenColumns.value = [...hiddenColumns.value, key];
  }
}

function sortBy(key) {
  if (sortField.value === key) {
    sortAsc.value = !sortAsc.value;
  } else {
    sortField.value = key;
    sortAsc.value = true;
  }

  page.value = 1;
}

function closeFilter() {
  activeFilter.value = '';
  filterSearch.value = '';
}

function openFilter(key, event) {
  const rect = event?.currentTarget?.getBoundingClientRect();

  if (rect) {
    const width = Math.min(430, window.innerWidth - 24);
    const height = Math.min(400, window.innerHeight - 24);

    filterPopupPosition.value = {
      top: Math.max(
        12,
        Math.min(
          rect.bottom + 8,
          window.innerHeight - height - 12
        )
      ),
      left: Math.max(
        12,
        Math.min(
          rect.left,
          window.innerWidth - width - 12
        )
      )
    };
  }
  if (activeFilter.value === key) {
    closeFilter();
    return;
  }

  activeFilter.value = key;
  filterDraft.value = [...(columnFilters.value[key] || [])];
  filterSearch.value = '';
  columnMenuOpen.value = false;
}

const activeFilterLabel = computed(() =>
  columns.find(col => col.key === activeFilter.value)?.label || ''
);

const filterOptions = computed(() => {
  if (!activeFilter.value) return [];

  const values = rows.value.map(line =>
    cellValue(line, activeFilter.value)
  );

  return [...new Set(values)].sort((a, b) =>
    a.localeCompare(b, undefined, {
      numeric: true,
      sensitivity: 'base'
    })
  );
});

const searchedFilterOptions = computed(() => {
  const term = filterSearch.value.trim().toLowerCase();

  return filterOptions.value.filter(value =>
    value.toLowerCase().includes(term)
  );
});

function toggleDraft(value, checked) {
  if (checked) {
    filterDraft.value = [...new Set([...filterDraft.value, value])];
  } else {
    filterDraft.value = filterDraft.value.filter(
      item => item !== value
    );
  }
}

function applyFilter() {
  const next = { ...columnFilters.value };

  if (filterDraft.value.length) {
    next[activeFilter.value] = [...filterDraft.value];
  } else {
    delete next[activeFilter.value];
  }

  columnFilters.value = next;
  closeFilter();
}

function clearAll() {
  search.value = '';
  status.value = 'all';
  columnFilters.value = {};
  closeFilter();
  page.value = 1;
}

const filteredRows = computed(() => {
  const term = search.value.trim().toLowerCase();

  return rows.value.filter(line => {
    if (
      status.value === 'ready' &&
      line.match_status !== 'Ready for Matching'
    ) return false;

    if (
      status.value === 'mapping' &&
      line.match_status !== 'Needs Mapping'
    ) return false;

    if (
      status.value === 'overdue' &&
      !line.is_overdue
    ) return false;

    if (term) {
      const searchable = [
        line.so_no,
        line.customer_name,
        line.family_key,
        line.model_key,
        line.size_key,
        line.delivery_date,
        line.match_status,
        line.source_row
      ].join(' ').toLowerCase();

      if (!searchable.includes(term)) return false;
    }

    return Object.entries(columnFilters.value).every(
      ([key, allowed]) =>
        !allowed.length || allowed.includes(cellValue(line, key))
    );
  });
});

const sortedRows = computed(() =>
  [...filteredRows.value].sort((a, b) => {
    const key = sortField.value;
    let result;

    if (key === 'pending_qty' || key === 'source_row') {
      result = Number(a[key] || 0) - Number(b[key] || 0);
    } else {
      result = String(a[key] ?? '').localeCompare(
        String(b[key] ?? ''),
        undefined,
        { numeric: true, sensitivity: 'base' }
      );
    }

    if (result === 0) {
      result =
        Number(a.source_line_id || 0) -
        Number(b.source_line_id || 0);
    }

    return sortAsc.value ? result : -result;
  })
);

const totalPages = computed(() =>
  Math.max(1, Math.ceil(sortedRows.value.length / pageSize.value))
);

const firstRecord = computed(() =>
  sortedRows.value.length
    ? (page.value - 1) * pageSize.value + 1
    : 0
);

const lastRecord = computed(() =>
  Math.min(page.value * pageSize.value, sortedRows.value.length)
);

const pageRows = computed(() =>
  sortedRows.value.slice(
    (page.value - 1) * pageSize.value,
    page.value * pageSize.value
  )
);

const soCount = computed(() =>
  new Set(filteredRows.value.map(line =>
    String(line.so_no || '').trim().toLowerCase()
  )).size
);

watch(
  [search, status, pageSize, columnFilters],
  () => { page.value = 1; }
);

function goToPage(value) {
  page.value = Math.min(
    totalPages.value,
    Math.max(1, Number(value) || 1)
  );
}

function exportCsv() {
    const exportColumns = !compactMobile.value
        ? (sharedTable.value?.getVisibleColumns() || visibleColumns.value)
        : visibleColumns.value;

  if (!sortedRows.value.length) return;

  function quote(value) {
    return '"' +
      String(value ?? '').replace(/"/g, '""') +
      '"';
  }

  const header = exportColumns.map(
    col => quote(col.label)
  );

  const lines = sortedRows.value.map(line =>
    exportColumns.map(col =>
      quote(cellValue(line, col.key) === '-'
        ? ''
        : cellValue(line, col.key))
    ).join(',')
  );

  const csv = [header.join(','), ...lines].join('\r\n');

  const blob = new Blob(['\uFEFF', csv], {
    type: 'text/csv;charset=utf-8;'
  });

  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');

  anchor.href = url;
  anchor.download = 'Unallocated_Sales_Orders.csv';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();

  URL.revokeObjectURL(url);
}


// NMTG_SO_TO_WO_DRAWER_V1
function openWoAssignment(line) {
  if (line.match_status !== 'Ready for Matching') return;
  assignTarget.value = { ...line };
}

async function onWoAssignmentSaved(result) {
  assignTarget.value = null;
  await load();
  emit('allocation-saved', result);
}

onMounted(load);


// NMTG_UNALLOCATED_SHARED_TABLE_V1

const sharedTable = ref(null);
const unallocatedRoot = ref(null);

const mobileViewport = ref(
    window.innerWidth <= 768
);

const fullMobileTable = ref(false);

const compactMobile = computed(() =>
    mobileViewport.value && !fullMobileTable.value
);

const lockedColumns = ref(["action"]);

function toggleColumnLock(key) {
    lockedColumns.value = lockedColumns.value.includes(key)
        ? lockedColumns.value.filter(k => k !== key)
        : [...lockedColumns.value, key];
}

const standardColumns = computed(() =>
    columns.map(col => ({
        ...col,
        visible: !hiddenColumns.value.includes(col.key),
        sortable: col.key !== "action",
        filterable: col.key !== "action",
        pinLeft: lockedColumns.value.includes(col.key),
        align: "center",
        cellClass: col.key === "so_no"
            ? "so-u-so"
            : col.key === "pending_qty"
                ? "so-u-num"
                : ""
    }))
);

const mobileColumns = computed(() => {
    if (fullMobileTable.value) return null;

    return [
        ["so_no", "SO No.", 92],
        ["model_key", "Model / Size", 105],
        ["pending_qty", "Pending", 65],
        ["action", "Assign WO", 90]
    ].map(([key, label, width]) => ({
        ...columns.find(c => c.key === key),
        key,
        label,
        width,
        visible: true,
        hideable: false,
        sortable: false,
        filterable: false,
        resizable: false,
        align: "center"
    }));
});

const standardSort = computed(() => ({
    key: sortField.value,
    direction: sortAsc.value ? "asc" : "desc"
}));

const standardActiveFilters = computed(() =>
    Object.keys(columnFilters.value).filter(
        key => columnFilters.value[key]?.length
    )
);

function getEventColumn(args) {
    for (const arg of args) {
        if (typeof arg === "string" &&
            columns.some(c => c.key === arg))
            return arg;

        const key = arg?.key || arg?.column?.key;

        if (columns.some(c => c.key === key))
            return key;
    }

    return null;
}

function handleStandardSort(...args) {
    const key = getEventColumn(args);

    if (key && key !== "action")
        sortBy(key);
}

function handleStandardFilter(...args) {
    const key = getEventColumn(args);

    const event = args.find(
        arg => arg?.currentTarget?.getBoundingClientRect
    ) || args.find(
        arg => arg?.event?.currentTarget
    )?.event;

    if (key && key !== "action")
        openFilter(key, event);
}

function syncMobileViewport() {
    mobileViewport.value = window.innerWidth <= 768;
}

function closeUnallocatedMenus(event) {
    const root = unallocatedRoot.value;

    if (!root || !(event.target instanceof Element))
        return;

    const wrap = root.querySelector(".so-u-columns-wrap");

    if (wrap && !wrap.contains(event.target))
        columnMenuOpen.value = false;

    root.querySelectorAll(
        "details.so-u-more[open], details.so-u-status-menu[open]"
    ).forEach(menu => {
        if (!menu.contains(event.target))
            menu.open = false;
    });
}

function closeUnallocatedOnEscape(event) {
    if (event.key !== "Escape") return;

    columnMenuOpen.value = false;
    closeFilter();

    unallocatedRoot.value?.querySelectorAll(
        "details.so-u-more[open], details.so-u-status-menu[open]"
    ).forEach(menu => {
        menu.open = false;
    });
}

onMounted(() => {
    window.addEventListener("resize", syncMobileViewport);

    document.addEventListener(
        "click", closeUnallocatedMenus, true
    );

    document.addEventListener(
        "keydown", closeUnallocatedOnEscape
    );
});

onBeforeUnmount(() => {
    window.removeEventListener("resize", syncMobileViewport);

    document.removeEventListener(
        "click", closeUnallocatedMenus, true
    );

    document.removeEventListener(
        "keydown", closeUnallocatedOnEscape
    );
});



// NMTG_DP_FONT_DROPDOWN_STANDARD_V1

const nmtgStatusOptions = [
    { value: "all", label: "All Records" },
    { value: "ready", label: "Ready for Matching" },
    { value: "mapping", label: "Needs Mapping" },
    { value: "overdue", label: "Overdue" }
];

const nmtgStatusLabel = computed(() =>
    nmtgStatusOptions.find(
        option => option.value === status.value
    )?.label || "All Records"
);

function selectNmtgStatus(value, event) {
    status.value = value;

    const menu = event.currentTarget.closest("details");

    if (menu) {
        menu.open = false;
        menu.querySelector("summary")?.focus();
    }
}

</script>

<template>
  <section ref="unallocatedRoot" class="so-unalloc erp-grid-scope">
    <div class="so-u-heading">
      <div>
        <h2>Unallocated Sales Orders</h2>
        <p>SO quantities still pending Work Order allocation.</p>
        <small v-if="sourceName">Source: {{ sourceName }}</small>
      </div>

      
    </div>

    <div v-if="summary" class="so-u-stats">
      <div>
        <span>SOs with Pending Qty</span>
        <strong>{{ formatQty(summary.total_sos) }}</strong>
      </div>
      <div>
        <span>SO Lines</span>
        <strong>{{ formatQty(summary.total_lines) }}</strong>
      </div>
      <div>
        <span>Pending Qty</span>
        <strong>{{ formatQty(summary.total_pending_qty) }}</strong>
      </div>
      <div>
        <span>Ready for Matching</span>
        <strong>{{ formatQty(summary.ready_lines) }}</strong>
      </div>
      <div>
        <span>Needs Mapping</span>
        <strong>{{ formatQty(summary.needs_mapping) }}</strong>
      </div>
      <div>
        <span>Overdue Lines</span>
        <strong>{{ formatQty(summary.overdue_lines) }}</strong>
      </div>
    </div>

    <div v-if="error" class="so-u-error" role="alert">
      {{ error }}
    </div>

    <div class="so-u-toolbar">
      <div class="so-u-search">
        <i class="pi pi-search"></i>
        <input
          v-model="search"
          type="search"
          placeholder="Search SO, customer, model, size..."
          aria-label="Search unallocated SOs"
        />
      </div>

      
<details class="so-u-status-menu nmtg-standard-select">

    <summary aria-label="Filter matching status"
             @click="columnMenuOpen = false; closeFilter()">

        <span>{{ nmtgStatusLabel }}</span>
        <i class="pi pi-chevron-down"></i>

    </summary>

    <div class="nmtg-standard-select-panel">

        <button
            v-for="option in nmtgStatusOptions"
            :key="option.value"
            type="button"
            :class="{ selected: status === option.value }"
            :aria-pressed="status === option.value"
            @click="selectNmtgStatus(option.value, $event)">

            <span>{{ option.label }}</span>

            <i v-if="status === option.value"
               class="pi pi-check"></i>

        </button>

    </div>

</details>

      

      <div class="so-u-columns-wrap">
        <button
          class="so-u-btn"
          type="button"
          :aria-expanded="columnMenuOpen"
          @click="columnMenuOpen = !columnMenuOpen; closeFilter()"
        >
          <i class="pi pi-table"></i> Columns
        </button>

        <div v-if="columnMenuOpen" class="so-u-columns-menu">
          <strong>Visible Columns</strong>
          
<div v-for="col in columns"
     :key="col.key"
     class="so-u-column-setting">

    <label>
            <input
              type="checkbox"
              :checked="!hiddenColumns.includes(col.key)"
              :disabled="
                !hiddenColumns.includes(col.key) &&
                visibleColumns.length === 1
              "
              @change="setColumnVisible(col.key, $event.target.checked)"
            />
            {{ col.label }}
          </label>

    <button
        type="button"
        class="so-u-lock"
        :class="{ locked: lockedColumns.includes(col.key) }"
        :aria-pressed="lockedColumns.includes(col.key)"
        :title="(lockedColumns.includes(col.key)
            ? 'Unlock ' : 'Lock ') + col.label"
        @click.stop="toggleColumnLock(col.key)">

        <i :class="lockedColumns.includes(col.key)
            ? 'pi pi-lock'
            : 'pi pi-lock-open'"></i>

    </button>
</div>
          <button
            type="button"
            class="so-u-btn"
            @click="columnMenuOpen = false"
          >Done</button>
        </div>
      </div>

      
<details class="so-u-more">
    <summary title="More actions" aria-label="More actions"
             @click="columnMenuOpen = false; closeFilter()">
        <i class="pi pi-ellipsis-h"></i>
    </summary>

    <div class="so-u-more-menu">
        <button class="so-u-btn" type="button" @click="clearAll">
        <i class="pi pi-filter-slash"></i> Clear
      </button>
        <button
        class="so-u-btn"
        type="button"
        :disabled="!sortedRows.length"
        @click="exportCsv"
      >
        <i class="pi pi-download"></i> Export CSV
      </button>
        <button
        class="so-u-btn"
        type="button"
        :disabled="loading"
        @click="load"
      >
        <i class="pi pi-refresh"></i> Refresh
      </button>
    </div>
</details>

    </div>

    <div
      v-if="activeFilter"
      class="so-u-filter-backdrop"
      @click="closeFilter"
    ></div>

    <div
      v-if="activeFilter"
      class="so-u-filter-panel"
      :style="{
        top: filterPopupPosition.top + 'px',
        left: filterPopupPosition.left + 'px'
      }"
    >
      <div class="so-u-filter-heading">
        <strong>Filter: {{ activeFilterLabel }}</strong>
        <button type="button" @click="closeFilter">
          <i class="pi pi-times"></i>
        </button>
      </div>

      <input
        v-model="filterSearch"
        type="search"
        class="so-u-filter-search"
        placeholder="Search column values..."
      />

      <div class="so-u-filter-options">
        <label
          v-for="value in searchedFilterOptions"
          :key="value"
        >
          <input
            type="checkbox"
            :checked="filterDraft.includes(value)"
            @change="toggleDraft(value, $event.target.checked)"
          />
          <span :title="value">{{ value }}</span>
        </label>

        <p v-if="!searchedFilterOptions.length">
          No matching values.
        </p>
      </div>

      <div class="so-u-filter-actions">
        <button
          type="button"
          class="so-u-btn"
          @click="filterDraft = [...filterOptions]"
        >Select All</button>

        <button
          type="button"
          class="so-u-btn"
          @click="filterDraft = []"
        >Clear All</button>

        <button
          type="button"
          class="so-u-btn so-u-primary"
          @click="applyFilter"
        >Apply Filter</button>
      </div>
    </div>

    <div class="dvv-table-card so-u-card">

    <div v-if="mobileViewport" class="so-u-mobile-switch">
        <span>{{ compactMobile ? 'Compact View' : 'Full Table' }}</span>

        <button type="button"
                class="so-u-btn"
                @click="fullMobileTable = !fullMobileTable; closeFilter()">
            <i class="pi pi-table"></i>
            {{ compactMobile ? 'Full Table' : 'Compact View' }}
        </button>
    </div>
      <div class="so-u-card-title">
        <div>
          <strong>Unallocated Sales Orders</strong>
          <span>
            {{ formatQty(soCount) }} SOs ·
            {{ formatQty(sortedRows.length) }} lines
          </span>
        </div>
        <small>
          {{ visibleColumns.length }} columns visible ·
          Click headers to sort or filter
        </small>
      </div>

      <div v-if="loading" class="so-u-message">
        Loading Sales Orders...
      </div>

      <div v-else-if="!sortedRows.length" class="so-u-message">
        No matching Sales Order records.
      </div>

      
<NMTGStandardTable
    v-else
    ref="sharedTable"
    class="so-u-standard"
    :columns="standardColumns"
    :mobile-columns="mobileColumns"
    :rows="pageRows"
    row-key="source_line_id"
    :total="sortedRows.length"
    :page="page"
    :page-size="pageSize"
    :sort="standardSort"
    :active-filters="standardActiveFilters"
    :pagination="false"
    :client-side="false"
    preference-key="unallocated-so-standard-v1"
    external-toolbar
    @sort="handleStandardSort"
    @filter="handleStandardFilter"
>
    <template #cell-default="{ row: line, column: col }">
        <template v-if="col.key === 'action'">
                  <button
                    v-if="line.match_status === 'Ready for Matching'"
                    type="button"
                    class="so-u-assign"
                    @click="openWoAssignment(line)"
                  >
                    <i class="pi pi-plus-circle"></i>
                    Assign WO
                  </button>
                  <span v-else class="so-u-no-match">
                    Needs Mapping
                  </span>
                </template>

                <template v-else-if="col.key === 'delivery_date'">
                  {{ formatDate(line.delivery_date) }}
                  <small
                    v-if="line.is_overdue"
                    class="so-u-overdue"
                  >Overdue</small>
                </template>

                <template v-else-if="col.key === 'match_status'">
                  <span
                    class="so-u-status"
                    :class="
                      line.match_status === 'Ready for Matching'
                        ? 'ready'
                        : 'mapping'
                    "
                  >
                    {{ line.match_status }}
                  </span>
                </template>

                <template v-else-if="col.key === 'pending_qty'">
                  {{ formatQty(line.pending_qty) }}
                </template>

                <template v-else-if="compactMobile && col.key === 'model_key'">
        <div class="so-u-mobile-model">
            <strong>{{ cellValue(line, 'model_key') }}</strong>
            <small>{{ cellValue(line, 'size_key') }}</small>
        </div>
    </template>

    <template v-else>
                  <span class="so-u-ellipsis">
                    {{ cellValue(line, col.key) }}
                  </span>
                </template>
              
    </template>
</NMTGStandardTable>

    <div class="so-u-pager">
        <span>
          Showing <strong>{{ formatQty(firstRecord) }}–{{ formatQty(lastRecord) }}</strong>
          of <strong>{{ formatQty(sortedRows.length) }}</strong>
        </span>

        <div class="so-u-page-controls">
          <label for="so-u-page-size">Rows per page</label>
          <select
            id="so-u-page-size"
            v-model.number="pageSize"
            class="so-u-select"
          >
            <option :value="10">10</option>
            <option :value="25">25</option>
            <option :value="50">50</option>
            <option :value="100">100</option>
          </select>

          <button
            class="so-u-nav-btn"
            type="button"
            title="First page"
            :disabled="page <= 1"
            @click="goToPage(1)"
          ><i class="pi pi-angle-double-left"></i></button>

          <button
            class="so-u-nav-btn"
            type="button"
            title="Previous page"
            :disabled="page <= 1"
            @click="goToPage(page - 1)"
          ><i class="pi pi-angle-left"></i></button>

          <strong class="so-u-page-label">
            Page {{ page }} / {{ totalPages }}
          </strong>

          <button
            class="so-u-nav-btn"
            type="button"
            title="Next page"
            :disabled="page >= totalPages"
            @click="goToPage(page + 1)"
          ><i class="pi pi-angle-right"></i></button>

          <button
            class="so-u-nav-btn"
            type="button"
            title="Last page"
            :disabled="page >= totalPages"
            @click="goToPage(totalPages)"
          ><i class="pi pi-angle-double-right"></i></button>
        </div>
      </div>

      
    </div>

    <p class="so-u-note">
      Assign eligible SO quantities to matching Work Orders.
      Partially allocated SO lines remain visible until fully assigned.
    </p>
    <DispatchSoToWoAllocator
      v-if="assignTarget"
      :source-line-id="Number(assignTarget.source_line_id)"
      @close="assignTarget = null"
      @saved="onWoAssignmentSaved"
    />
  </section>
</template>

<style scoped>
.so-unalloc {
  color: #283b55;
  padding: 6px 0 25px;
  font-size: 13px;
}

.so-u-heading,
.so-u-card-title,
.so-u-pager,
.so-u-toolbar,
.so-u-page-controls,
.so-u-th-inner,
.so-u-filter-heading,
.so-u-filter-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.so-u-heading {
  margin-bottom: 18px;
}

.so-u-heading h2 {
  margin: 0 0 5px;
  font-size: 21px;
  font-weight: 700;
}

.so-u-heading p {
  margin: 0 0 5px;
  color: #64758d;
}

.so-u-heading small,
.so-u-note {
  color: #77869b;
}

.so-u-stats {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}

.so-u-stats > div {
  background: white;
  border: 1px solid #dce5f0;
  border-radius: 9px;
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.so-u-stats span {
  font-size: 12px;
  color: #74859d;
}

.so-u-stats strong {
  font-size: 24px;
  color: #1e3859;
  font-weight: 750;
}

.so-u-toolbar {
  justify-content: flex-start;
  flex-wrap: wrap;
  background: white;
  border: 1px solid #dce5ef;
  border-radius: 9px;
  padding: 12px;
  margin-bottom: 14px;
}

.so-u-search {
  display: flex;
  align-items: center;
  flex: 1 1 320px;
  gap: 10px;
  border: 1px solid #d7e0ec;
  border-radius: 7px;
  padding: 0 12px;
  min-width: 220px;
}

.so-u-search input {
  border: 0;
  outline: 0;
  width: 100%;
  height: 36px;
  background: transparent;
  color: #304660;
  font: inherit;
}

.so-u-btn,
.so-u-nav-btn,
.so-u-select {
  border: 1px solid #d7e1ed;
  border-radius: 7px;
  background: white;
  color: #344c69;
  padding: 9px 12px;
  font: inherit;
}

.so-u-btn,
.so-u-nav-btn {
  cursor: pointer;
  white-space: nowrap;
}

.so-u-btn:hover,
.so-u-nav-btn:hover:not(:disabled) {
  background: #eef5fd;
}

.so-u-btn:disabled,
.so-u-nav-btn:disabled {
  cursor: default;
  opacity: 0.45;
}

.so-u-columns-wrap {
  position: relative;
}

.so-u-columns-menu {
  position: absolute;
  right: 0;
  top: calc(100% + 5px);
  z-index: 20;
  width: 230px;
  background: white;
  border: 1px solid #d7e1ed;
  border-radius: 9px;
  padding: 14px;
  box-shadow: 0 10px 25px #1e385920;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.so-u-columns-menu label {
  display: flex;
  gap: 9px;
  align-items: center;
  cursor: pointer;
}

.so-u-card {
  background: white;
  border: 1px solid #dce5ef;
  border-radius: 9px;
  overflow: hidden;
}

.so-u-card-title {
  padding: 15px 12px;
  border-bottom: 1px solid #e1e7f0;
}

.so-u-card-title > div {
  display: flex;
  align-items: center;
  gap: 9px;
}

.so-u-card-title strong {
  font-weight: 700;
}

.so-u-card-title span,
.so-u-card-title small {
  color: #74839a;
  font-size: 12px;
}

.so-u-pager {
  padding: 12px;
  color: #596b82;
  font-size: 12px;
}

.so-u-page-controls {
  gap: 8px;
}

.so-u-page-controls .so-u-select {
  padding: 7px 9px;
}

.so-u-nav-btn {
  width: 34px;
  height: 33px;
  padding: 0;
}

.so-u-page-label {
  padding: 0 10px;
  white-space: nowrap;
}

.so-u-scroll {
  overflow: auto;
  max-height: 490px;
  border-top: 1px solid #dce5ef;
}

.so-u-table {
  table-layout: fixed;
  width: max-content;
  min-width: 100%;
  border-collapse: collapse;
}

.so-u-table thead th {
  position: sticky;
  top: 0;
  z-index: 2;
  padding: 0;
  background: #f2f6fb;
  border-right: 1px solid #e0e7f0;
  border-bottom: 1px solid #dce5ef;
}

.so-u-th-inner {
  min-height: 47px;
  gap: 3px;
  padding: 0 9px;
}

.so-u-sort {
  border: 0;
  padding: 0;
  background: transparent;
  color: #30445f;
  font: inherit;
  font-weight: 700;
  font-size: 12px;
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 7px;
  text-align: left;
  min-width: 0;
}

.so-u-sort .pi {
  color: #8496af;
  font-size: 11px;
}

.so-u-filter-button {
  flex: 0 0 auto;
  border: 0;
  padding: 5px;
  background: transparent;
  color: #8596ac;
  cursor: pointer;
}

.so-u-filter-button.selected {
  color: #1468b5;
  background: #e4f1ff;
  border-radius: 5px;
}

.so-u-table tbody td {
  padding: 13px 10px;
  border-right: 1px solid #e4eaf2;
  border-bottom: 1px solid #e4eaf2;
  font-size: 12px;
  color: #334960;
  vertical-align: middle;
}

.so-u-table tbody tr:hover {
  background: #f3f8ff;
}

.so-u-ellipsis {
  display: block;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.so-u-table td.so-u-so {
  color: #155ca2;
  font-weight: 700;
}

.so-u-table td.so-u-num {
  text-align: right;
  font-weight: 700;
}

.so-u-overdue {
  display: block;
  margin-top: 4px;
  color: #bd2532;
  font-size: 11px;
}

.so-u-status {
  display: inline-block;
  white-space: nowrap;
  padding: 5px 8px;
  border-radius: 6px;
  font-size: 11px;
  font-weight: 700;
}

.so-u-status.ready {
  background: #e2f4e8;
  color: #186c40;
}

.so-u-status.mapping {
  background: #fff0d7;
  color: #995b08;
}

.so-u-filter-panel {
  background: white;
  border: 1px solid #d7e1ed;
  border-radius: 9px;
  padding: 14px;
  margin-bottom: 12px;
  max-width: 440px;
  box-shadow: 0 4px 15px #1e385910;
}

.so-u-filter-heading {
  margin-bottom: 12px;
}

.so-u-filter-heading button {
  border: 0;
  background: none;
  cursor: pointer;
}

.so-u-filter-search {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid #d7e1ed;
  border-radius: 6px;
  padding: 9px;
  margin-bottom: 10px;
}

.so-u-filter-options {
  max-height: 210px;
  overflow-y: auto;
}

.so-u-filter-options label {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 5px;
  cursor: pointer;
}

.so-u-filter-options span {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.so-u-filter-actions {
  justify-content: flex-start;
  margin-top: 12px;
  flex-wrap: wrap;
}

.so-u-primary {
  background: #1477d1;
  border-color: #1477d1;
  color: white;
}

.so-u-primary:hover {
  background: #1065b5;
}

.so-u-message {
  padding: 45px;
  text-align: center;
  color: #64758d;
}

.so-u-error {
  padding: 12px;
  margin-bottom: 12px;
  background: #fff0ef;
  border: 1px solid #f1caca;
  border-radius: 7px;
  color: #aa2930;
}

.so-u-note {
  font-size: 12px;
  margin-top: 14px;
}

@media (max-width: 1150px) {
  .so-u-stats {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 650px) {
  .so-u-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .so-u-pager,
  .so-u-heading {
    flex-wrap: wrap;
  }

  .so-u-page-controls {
    flex-wrap: wrap;
  }
}

.so-u-assign {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 7px 10px;
  color: #145fa8;
  background: #e9f3ff;
  border: 1px solid #bdd8f6;
  border-radius: 6px;
  font: inherit;
  font-size: 11px;
  font-weight: 700;
  white-space: nowrap;
  cursor: pointer;
}

.so-u-assign:hover {
  background: #d7eaff;
}

.so-u-no-match {
  font-size: 11px;
  color: #a06a20;
}


/* NMTG_SO_TO_WO_ADVANCE_UI_PARITY_V2 */

.so-u-table thead th:first-child {
  position: sticky;
  left: 0;
  top: 0;
  z-index: 5;
  background: #f2f6fb;
  box-shadow: 2px 0 5px #1e38590b;
}

.so-u-table tbody td:first-child {
  position: sticky;
  left: 0;
  z-index: 3;
  background: #fff;
  box-shadow: 2px 0 5px #1e38590b;
  text-align: center;
}

.so-u-table tbody tr:hover td:first-child {
  background: #f3f8ff;
}

.so-u-filter-backdrop {
  position: fixed;
  inset: 0;
  z-index: 9997;
  background: transparent;
}

.so-u-filter-panel {
  position: fixed;
  z-index: 9998;
  width: min(430px, calc(100vw - 24px));
  max-width: none;
  max-height: calc(100vh - 24px);
  box-sizing: border-box;
  overflow-y: auto;
  margin: 0;
}

.so-u-table .so-u-assign {
  white-space: nowrap;
}



/* NMTG_UNALLOCATED_SHARED_TABLE_V1 */

.so-unalloc {
    font-family: "IBM Plex Sans", sans-serif;
    color: var(--dvv-text);
    min-width: 0;
    padding: 4px 0 16px;
}

.so-u-heading {
    margin-bottom: 8px;
}

.so-u-heading h2 {
    font-size: 19px;
    margin-bottom: 2px;
}

.so-u-heading p {
    display: none;
}

.so-u-heading small,
.so-u-note {
    color: var(--dvv-muted);
}

/* Compact KPI cards */

.so-u-stats {
    gap: 6px;
    margin-bottom: 9px;
}

.so-u-stats > div {
    background: var(--dvv-surface);
    border-color: var(--dvv-border);
    padding: 10px 12px;
    gap: 4px;
}

.so-u-stats span {
    font-size: 12px;
    color: var(--dvv-muted);
}

.so-u-stats strong {
    font-size: 20px;
    color: var(--dvv-text);
    font-weight: 600;
}

/* Toolbar */

.so-u-toolbar {
    background: var(--dvv-surface);
    border-color: var(--dvv-border);
    padding: 8px;
    gap: 7px;
    margin-bottom: 9px;
    overflow: visible !important;
}

.so-u-search {
    flex: 1 1 240px;
    max-width: 620px;
    min-width: 0;
    border-color: var(--dvv-border-strong);
}

.so-u-search input {
    height: 38px;
    font-size: 15.5px;
    color: var(--dvv-text);
}

.so-u-btn,
.so-u-select,
.so-u-nav-btn {
    background: var(--dvv-surface);
    color: var(--dvv-text-2);
    border-color: var(--dvv-border);
    font-size: 13.5px;
}

.so-u-btn:hover:not(:disabled),
.so-u-nav-btn:hover:not(:disabled) {
    background: var(--dvv-surface-hover);
}

.so-u-more {
    position: relative;
}

.so-u-more > summary {
    display: grid;
    place-items: center;
    list-style: none;
    width: 38px;
    height: 38px;
    border: 1px solid var(--dvv-border);
    border-radius: 6px;
    cursor: pointer;
}

.so-u-more > summary::-webkit-details-marker {
    display: none;
}

.so-u-more-menu {
    position: absolute;
    right: 0;
    top: calc(100% + 5px);
    width: 180px;
    background: var(--dvv-surface);
    border: 1px solid var(--dvv-border);
    border-radius: 8px;
    padding: 6px;
    z-index: 1000;
    box-shadow: 0 6px 20px rgba(0,0,0,.12);
}

.so-u-more-menu > button {
    display: block;
    width: 100% !important;
    text-align: left;
    margin-bottom: 4px;
}

/* Columns menu */

.so-u-columns-menu {
    width: 280px;
    max-width: calc(100vw - 24px);
    max-height: 65dvh;
    overflow-y: auto;
    background: var(--dvv-surface);
    border-color: var(--dvv-border);
    color: var(--dvv-text);
    z-index: 1100;
    box-sizing: border-box;
}

.so-u-column-setting {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
}

.so-u-column-setting label {
    flex: 1;
    min-width: 0;
    font-size: 14px;
}

.so-u-lock {
    width: 30px !important;
    min-width: 30px !important;
    height: 30px;
    flex: 0 0 30px;
    border: 1px solid var(--dvv-border);
    border-radius: 5px;
    background: var(--dvv-surface);
    color: var(--dvv-muted);
}

.so-u-lock.locked {
    background: var(--dvv-blue-soft);
    color: var(--dvv-blue-dark);
}

/* Shared table */

.so-u-card {
    background: var(--dvv-surface);
    border-color: var(--dvv-border);
}

.so-u-card-title {
    padding: 9px 11px;
    border-color: var(--dvv-border);
    flex-wrap: wrap;
}

.so-u-card-title strong {
    color: var(--dvv-text);
    font-size: 16px;
    font-weight: 600;
}

.so-u-standard :deep(.erp-grid-card) {
    border: 0;
    border-radius: 0;
}

.so-u-standard :deep(.erp-grid-scroll) {
    max-height: 490px;
}

.so-u-standard :deep(.erp-grid th) {
    font-size: 12px;
    font-weight: 600;
}

.so-u-standard :deep(.erp-grid td) {
    font-size: 12.5px;
    font-weight: 500;
}

.so-u-standard :deep(td.so-u-so) {
    text-align: center !important;
    color: var(--dvv-blue-dark);
    font-weight: 600;
}

.so-u-standard :deep(td.so-u-num) {
    text-align: center !important;
    font-weight: 600;
}

/* Pagination */

.so-u-pager {
    padding: 8px 10px;
    min-height: 54px;
    border-top: 1px solid var(--dvv-border);
    color: var(--dvv-muted);
    font-size: 13.5px;
    background: var(--dvv-surface);
}

.so-u-page-controls {
    gap: 6px;
}

/* Filter popup */

.so-u-filter-panel {
    width: min(340px, calc(100vw - 24px));
    background: var(--dvv-surface);
    border-color: var(--dvv-border);
    color: var(--dvv-text);
}

.so-u-filter-heading strong {
    font-size: 16px;
}

.so-u-filter-heading button {
    width: 32px !important;
    height: 32px;
    color: var(--dvv-text-2);
}

.so-u-filter-search {
    font-size: 15.5px;
    background: var(--dvv-input-bg, var(--dvv-surface));
    color: var(--dvv-text);
    border-color: var(--dvv-border);
}

.so-u-filter-options label {
    font-size: 15px;
    min-height: 34px;
}

.so-u-filter-actions button {
    font-size: 14px;
    min-height: 36px;
}

.so-u-primary {
    background: #047857;
    border-color: #047857;
    color: #fff;
}

.so-u-primary:hover {
    background: #065f46 !important;
}

/* Dark mode - preserve matching status meanings */

:global(html.jms-dark-theme) .so-u-assign {
    background: var(--nmtg-dark-blue-bg, #142d40);
    color: var(--nmtg-dark-blue-text, #93c5fd);
    border-color: #365e80;
}

:global(html.jms-dark-theme) .so-u-status.ready {
    background: var(--nmtg-dark-green-bg, #183326);
    color: var(--nmtg-dark-green-text, #86efac);
}

:global(html.jms-dark-theme) .so-u-status.mapping,
:global(html.jms-dark-theme) .so-u-no-match {
    background: var(--nmtg-dark-orange-bg, #39291a);
    color: var(--nmtg-dark-orange-text, #fdba74);
}

:global(html.jms-dark-theme) .so-u-overdue {
    color: var(--nmtg-dark-red-text, #fda4af);
}

:global(html.jms-dark-theme) .so-u-error {
    background: var(--nmtg-dark-red-bg, #402327);
    color: var(--nmtg-dark-red-text, #fda4af);
    border-color: #87434c;
}

/* Mobile layout */

.so-u-mobile-switch {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 7px 10px;
    font-size: 13px;
    border-bottom: 1px solid var(--dvv-border);
}

.so-u-mobile-model {
    display: flex;
    flex-direction: column;
    gap: 3px;
    overflow-wrap: anywhere;
}

.so-u-mobile-model small {
    font-size: 11.5px;
    color: var(--dvv-muted);
}

@media (max-width: 768px) {

    .so-u-stats {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }

    .so-u-toolbar {
        display: grid;
        grid-template-columns:
            minmax(0, 1fr) 42px 38px;
        align-items: center;
    }

    .so-u-search {
        grid-column: 1 / -1;
        max-width: none;
        width: 100%;
        box-sizing: border-box;
    }

    .so-u-toolbar > .so-u-select {
        width: 100% !important;
        min-width: 0 !important;
    }

    .so-u-columns-wrap > button {
        width: 42px !important;
        height: 38px;
        padding: 0;
        font-size: 0;
    }

    .so-u-columns-wrap > button i {
        font-size: 16px;
    }

    .so-u-columns-menu,
    .so-u-filter-panel {
        position: fixed !important;
        top: 50% !important;
        left: 50% !important;
        right: auto !important;
        transform: translate(-50%, -50%);
        width: min(350px, calc(100vw - 24px));
        max-height: 80dvh;
    }

    .so-u-standard.nmtg-mobile-compact
    :deep(.erp-grid th),
    .so-u-standard.nmtg-mobile-compact
    :deep(.erp-grid td) {
        min-width: 0 !important;
        padding: 6px 3px !important;
        white-space: normal !important;
        overflow-wrap: anywhere;
    }

    .so-u-standard.nmtg-mobile-compact
    :deep(th[data-key="so_no"]) {
        width: 27% !important;
    }

    .so-u-standard.nmtg-mobile-compact
    :deep(th[data-key="model_key"]) {
        width: 28% !important;
    }

    .so-u-standard.nmtg-mobile-compact
    :deep(th[data-key="pending_qty"]) {
        width: 17% !important;
    }

    .so-u-standard.nmtg-mobile-compact
    :deep(th[data-key="action"]) {
        width: 28% !important;
    }

    .so-u-assign {
        width: auto !important;
        max-width: 100%;
        min-height: 34px;
        padding: 5px !important;
        white-space: normal;
    }

    .so-u-pager {
        flex-direction: column;
        align-items: stretch;
    }

    .so-u-page-controls {
        display: grid;
        grid-template-columns:
            34px 34px minmax(0, 1fr) 34px 34px;
        gap: 5px;
    }

    .so-u-page-controls > label {
        grid-column: 1 / 4;
    }

    .so-u-page-controls > select {
        grid-column: 4 / 6;
        width: 100% !important;
        min-width: 0;
    }

    .so-u-page-controls > button {
        width: 34px !important;
        min-width: 34px !important;
        height: 34px !important;
        padding: 0 !important;
    }

    .so-u-page-label {
        padding: 0;
        text-align: center;
        font-size: 12px;
    }
}



/* NMTG_UNALLOCATED_MOBILE_ALIGNMENT_V1 */

@media (max-width: 768px) {

    .so-u-mobile-switch {
        display: flex !important;
        flex-direction: row !important;
        align-items: center !important;
        justify-content: space-between !important;
        gap: 8px;
        padding: 7px 10px;
    }

    .so-u-mobile-switch > span {
        flex: 0 0 auto;
        white-space: nowrap !important;
        font-size: 13px;
    }

    .so-u-mobile-switch > button.so-u-btn {
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        flex: 0 0 auto !important;
        width: auto !important;
        min-width: 0 !important;
        min-height: 34px;
        padding: 5px 10px !important;
        white-space: nowrap !important;
        gap: 6px;
        font-size: 12px;
    }

    .so-u-mobile-switch > button > i {
        flex-shrink: 0;
    }
}

</style>