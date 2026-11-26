<script setup>
import { computed, onMounted, ref, watch } from 'vue';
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
  if (!sortedRows.value.length) return;

  function quote(value) {
    return '"' +
      String(value ?? '').replace(/"/g, '""') +
      '"';
  }

  const header = visibleColumns.value.map(
    col => quote(col.label)
  );

  const lines = sortedRows.value.map(line =>
    visibleColumns.value.map(col =>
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
</script>

<template>
  <section class="so-unalloc">
    <div class="so-u-heading">
      <div>
        <h2>Unallocated Sales Orders</h2>
        <p>SO quantities still pending Work Order allocation.</p>
        <small v-if="sourceName">Source: {{ sourceName }}</small>
      </div>

      <button
        class="so-u-btn"
        type="button"
        :disabled="loading"
        @click="load"
      >
        <i class="pi pi-refresh"></i> Refresh
      </button>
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

      <select
        v-model="status"
        aria-label="Filter matching status"
        class="so-u-select"
      >
        <option value="all">All Records</option>
        <option value="ready">Ready for Matching</option>
        <option value="mapping">Needs Mapping</option>
        <option value="overdue">Overdue</option>
      </select>

      <button class="so-u-btn" type="button" @click="clearAll">
        <i class="pi pi-filter-slash"></i> Clear
      </button>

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
          <label v-for="col in columns" :key="col.key">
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
            class="so-u-btn"
            @click="columnMenuOpen = false"
          >Done</button>
        </div>
      </div>

      <button
        class="so-u-btn"
        type="button"
        :disabled="!sortedRows.length"
        @click="exportCsv"
      >
        <i class="pi pi-download"></i> Export CSV
      </button>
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

      <div v-if="loading" class="so-u-message">
        Loading Sales Orders...
      </div>

      <div v-else-if="!sortedRows.length" class="so-u-message">
        No matching Sales Order records.
      </div>

      <div v-else class="dvv-table-scroll dispatch-v2-scroll so-u-scroll">
        <table class="dvv-table dispatch-v2-table so-u-table">
          <colgroup>
            <col
              v-for="col in visibleColumns"
              :key="col.key"
              :style="{ width: col.width + 'px' }"
            />
          </colgroup>

          <thead>
            <tr>
              <th
                v-for="col in visibleColumns"
                :key="col.key"
                scope="col"
              >
                <div class="so-u-th-inner">
                  <button
                    v-if="col.key !== 'action'"
                    class="so-u-sort"
                    type="button"
                    @click="sortBy(col.key)"
                  >
                    {{ col.label }}
                    <i
                      class="pi"
                      :class="
                        sortField !== col.key
                          ? 'pi-sort-alt'
                          : sortAsc
                            ? 'pi-sort-amount-up-alt'
                            : 'pi-sort-amount-down'
                      "
                    ></i>
                  </button>

                  <span v-else class="so-u-sort">Assign WO</span>

                  <button
                    v-if="col.key !== 'action'"
                    class="so-u-filter-button"
                    :class="{
                      selected: !!columnFilters[col.key]?.length
                    }"
                    type="button"
                    :title="'Filter ' + col.label"
                    :aria-label="'Filter ' + col.label"
                    @click.stop="openFilter(col.key, $event)"
                  >
                    <i class="pi pi-filter"></i>
                  </button>
                </div>
              </th>
            </tr>
          </thead>

          <tbody>
            <tr
              v-for="line in pageRows"
              :key="line.source_line_id"
            >
              <td
                v-for="col in visibleColumns"
                :key="col.key"
                :title="cellValue(line, col.key)"
                :class="{
                  'so-u-num': col.key === 'pending_qty',
                  'so-u-so': col.key === 'so_no'
                }"
              >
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

                <template v-else>
                  <span class="so-u-ellipsis">
                    {{ cellValue(line, col.key) }}
                  </span>
                </template>
              </td>
            </tr>
          </tbody>
        </table>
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

</style>