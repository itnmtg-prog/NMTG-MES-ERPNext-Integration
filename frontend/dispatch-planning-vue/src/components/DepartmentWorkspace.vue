<script setup>
import { computed, ref, watch, onUnmounted } from 'vue';
import InputText from 'primevue/inputtext';

// NMTG_DEPARTMENT_WORKSPACE_V1
// Presentation-only component. No API calls or database writes.

const props = defineProps({
  department: {
    type: String,
    required: true
  },
  records: {
    type: Array,
    default: () => []
  },
  loading: {
    type: Boolean,
    default: false
  }
});

const emit = defineEmits(['open-record']);

const activeTab = ref('pending');
const searchText = ref('');

// NMTG_DEPARTMENT_QUEUE_CLIENT_V2
const queueRecords = ref([]);
const queueLoading = ref(false);
const queueError = ref('');
const queuePage = ref(0);
const queueHasMore = ref(false);
const queueRefreshing = ref(false);
let queueRequest = 0;

async function loadQueue(reset = false) {
  if (queueLoading.value) return;

  const department = String(props.department || '').toLowerCase();

  if (!['ppc', 'quality', 'sales', 'assembly', 'packaging', 'store'].includes(department)) {
    queueRecords.value = [];
    queueHasMore.value = false;
    queueError.value = 'Department queue is not connected yet.';
    return;
  }

  const requestId = ++queueRequest;
  const nextPage = reset ? 1 : queuePage.value + 1;

  queueLoading.value = true;
  queueRefreshing.value = reset;
  queueError.value = '';

  try {
    const args = new URLSearchParams({
      department,
      page: String(nextPage),
      page_size: '100'
    });

    const response = await fetch(
      '/api/dispatch-planning/department-queue?' + args,
      { credentials: 'same-origin' }
    );

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw new Error(
        result.error || 'Unable to load department records'
      );
    }

    if (requestId !== queueRequest) return;

    queueRecords.value = reset
      ? (result.data || [])
      : [...queueRecords.value, ...(result.data || [])];

    queuePage.value = nextPage;
    queueHasMore.value = Boolean(result.has_more);

  } catch (error) {
    if (requestId === queueRequest) {
      queueError.value = error.message || 'Queue loading failed';
    }
  } finally {
    if (requestId === queueRequest) {
      queueLoading.value = false;
      queueRefreshing.value = false;
    }
  }
}

function refreshQueue() {
  loadQueue(true);
}

watch(
  () => props.department,
  () => {
    queueRequest++;
    queueLoading.value = false;
    queuePage.value = 0;
    queueRecords.value = [];
    queueHasMore.value = false;
    searchText.value = '';
    activeTab.value = 'pending';
    loadQueue(true);
  },
  { immediate: true }
);

onUnmounted(() => {
  queueRequest++;
});



const departmentNames = {
  ppc: 'PPC',
  quality: 'Quality',
  assembly: 'Assembly',
  packaging: 'Packaging',
  store: 'Store',
  sales: 'Sales & Billing',
  dispatch: 'Dispatch'
};

const departmentTitle = computed(
  () => departmentNames[props.department] || 'Department'
);

const tabs = [
  { key: 'pending', label: 'Pending' },
  { key: 'progress', label: 'In Progress' },
  { key: 'completed', label: 'Completed' }
];

const normalizedRecords = computed(() =>
  queueRecords.value.map(record => ({
    ...record,
    workspace_status: String(
      record.workspace_status || 'pending'
    ).trim().toLowerCase()
  }))
);

const counts = computed(() => {
  const result = {
    pending: 0,
    progress: 0,
    completed: 0
  };

  for (const record of normalizedRecords.value) {
    if (Object.hasOwn(result, record.workspace_status)) {
      result[record.workspace_status]++;
    }
  }

  return result;
});

const visibleRecords = computed(() => {
  const query = searchText.value.trim().toLowerCase();

  return normalizedRecords.value.filter(record => {
    if (record.workspace_status !== activeTab.value) {
      return false;
    }

    if (!query) return true;

    return [
      record.so_no,
      record.work_order_no,
      record.assembly_name,
      record.customer_name
    ].some(value =>
      String(value || '').toLowerCase().includes(query)
    );
  });
});

function openRecord(record) {
  emit('open-record', record);
}
</script>

<template>
  <section class="dvv-workspace-native">

    <!-- NMTG_NATIVE_WORKSPACE_LAYOUT_V2 -->
    <header class="dvv-header">
      <div>
        <div class="dvv-breadcrumb">
          Planning
          <i class="pi pi-angle-right" aria-hidden="true"></i>
          Dispatch Planning
          <i class="pi pi-angle-right" aria-hidden="true"></i>
          {{ departmentTitle }}
        </div>

        <div class="dvv-title-row">
          <h1>{{ departmentTitle }} Workspace</h1>
        </div>

        <p>Department work queue and FG tracking.</p>
      </div>

      <div class="dvv-header-actions">
        <button
          type="button"
          class="nmtg-native-refresh"
          :disabled="queueLoading"
          @click="refreshQueue"
        >
          <i class="pi pi-refresh" aria-hidden="true"></i>
          Refresh
        </button>
      </div>
    </header>

    <nav
      class="dvv-tabs dispatch-main-tabs"
      aria-label="Department work queue status"
    >
      <button
        v-for="item in tabs"
        :key="item.key"
        type="button"
        :class="{ active: activeTab === item.key }"
        @click="activeTab = item.key"
      >
        <i
          :class="item.key === 'completed'
            ? 'pi pi-check-circle'
            : item.key === 'progress'
              ? 'pi pi-clock'
              : 'pi pi-inbox'"
          aria-hidden="true"
        ></i>
        {{ item.label }} ({{ counts[item.key] }})
      </button>
    </nav>

    <section class="dvv-toolbar dispatch-v2-toolbar">
      <div class="dvv-search-wrap">
        <i class="pi pi-search" aria-hidden="true"></i>

        <!-- NMTG_WORKSPACE_NATIVE_SEARCH_V1 -->
        <InputText
          v-model="searchText"
          class="dvv-search"
          placeholder="Search SO, WO, FG, customer..."
          aria-label="Search department records"
        />
        <button
          v-if="searchText"
          type="button"
          class="dvv-clear-search"
          title="Clear search"
          aria-label="Clear search"
          @click="searchText = ''"
        >
          <i class="pi pi-times" aria-hidden="true"></i>
        </button>
      </div>

      <div class="dvv-toolbar-actions">
        <span class="nmtg-native-loaded-count">
          {{ queueRecords.length }} loaded records
        </span>
      </div>
    </section>

    <div
      v-if="queueError"
      class="nmtg-workspace-error"
      role="alert"
    >
      {{ queueError }}
    </div>

    <div
      v-if="queueLoading && !queueRecords.length"
      class="nmtg-workspace-empty"
    >
      Loading department records...
    </div>

    <div
      v-else-if="!visibleRecords.length"
      class="nmtg-workspace-empty"
    >
      <i class="fa fa-inbox" aria-hidden="true"></i>
      <strong>No records to display</strong>
      <span>
        No matching records in this work queue.
      </span>
    </div>

    <!-- NMTG_WORKSPACE_NATIVE_TABLE_V1 -->
    <div v-else class="dvv-table-card">
      <div class="dvv-table-info">
        <div>
          <strong>{{ departmentTitle }} Work Queue</strong>
          <span>{{ visibleRecords.length }} visible records</span>
        </div>
        <div class="dvv-table-info-right">
          <span>{{ queueRecords.length }} loaded records</span>
        </div>
      </div>
      <div class="dvv-table-scroll dispatch-v2-scroll">
      <table class="dvv-table dispatch-v2-table">
        <thead>
          <tr>
            <th>SO No.</th>
            <th>WO No.</th>
            <th>FG Model / Assembly</th>
            <th>Customer</th>
            <th>Status</th>
            <th>Details</th>
          </tr>
        </thead>

        <tbody>
          <tr
            v-for="record in visibleRecords"
            :key="record.item_id"
          >
            <td>{{ record.so_no || '-' }}</td>
            <td>{{ record.work_order_no || '-' }}</td>
            <td>{{ record.assembly_name || '-' }}</td>
            <td>{{ record.customer_name || '-' }}</td>
            <td>
              <!-- NMTG_DEPARTMENT_STATUS_DISPLAY_V1 -->
              <!-- NMTG_WORKSPACE_TABLE_REFINEMENT_V1 -->
              <span
                class="nmtg-workspace-status nmtg-workspace-status-refined"
                :class="{
                  approved: ['Approved', 'Done', 'Completed'].includes(
                    record.status_detail || record.workspace_status
                  ),
                  hold: record.status_detail === 'On Hold',
                  rejected: record.status_detail === 'Rejected',
                  pending: !['Approved', 'Done', 'Completed',
                    'On Hold', 'Rejected'].includes(
                    record.status_detail || record.workspace_status
                  )
                }"
              >
                <i
                  :class="
                    ['Approved', 'Done', 'Completed'].includes(
                      record.status_detail || record.workspace_status
                    )
                      ? 'pi pi-check-circle'
                      : record.status_detail === 'On Hold'
                        ? 'pi pi-pause-circle'
                        : record.status_detail === 'Rejected'
                          ? 'pi pi-times-circle'
                          : record.workspace_status === 'progress'
                            ? 'pi pi-clock'
                            : 'pi pi-circle'
                  "
                  aria-hidden="true"
                ></i>
                <span>
                  {{
                    ['ppc', 'quality', 'sales'].includes(department)
                      ? (record.status_detail || 'Pending')
                      : record.workspace_status === 'progress'
                        ? 'In Progress'
                        : record.workspace_status === 'completed'
                          ? 'Completed'
                          : 'Pending'
                  }}
                </span>
              </span>
            </td>
            <td>
              <button
                type="button"
                class="nmtg-workspace-open nmtg-workspace-detail-action"
                @click="openRecord(record)"
              >
                <i class="pi pi-eye" aria-hidden="true"></i>
                View Details
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      </div>
    </div>

    <div v-if="queueHasMore" class="nmtg-workspace-more">
      <button
        type="button"
        :disabled="queueLoading"
        @click="loadQueue(false)"
      >
        {{ queueLoading ? 'Loading...' : 'Load More Records' }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.nmtg-workspace {
  width: 100%;
  padding: 22px;
  background: #f6f8fc;
  color: #20364d;
}
.nmtg-workspace-header {
  margin-bottom: 20px;
}
.nmtg-workspace-eyebrow {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1px;
  color: #52769b;
}
.nmtg-workspace-header h2 {
  margin: 5px 0;
  font-size: 24px;
  font-weight: 700;
}
.nmtg-workspace-header p {
  margin: 0;
  color: #718196;
  font-size: 13px;
}
.nmtg-workspace-counters {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 20px;
}
.nmtg-workspace-counter {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 7px;
  padding: 18px;
  background: #fff;
  border: 1px solid #dfe7f0;
  border-radius: 12px;
  cursor: pointer;
  text-align: left;
}
.nmtg-workspace-counter.active {
  border-color: #3073ae;
  box-shadow: 0 0 0 1px #3073ae;
}
.nmtg-workspace-counter strong {
  font-size: 27px;
  color: #1e456b;
}
.nmtg-workspace-counter span {
  color: #75869a;
  font-size: 12px;
}
.nmtg-workspace-toolbar {
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 15px;
}
.nmtg-workspace-tabs {
  display: flex;
  gap: 5px;
}
.nmtg-workspace-tabs button {
  padding: 9px 15px;
  border: 1px solid #dce5ef;
  background: #fff;
  border-radius: 7px;
  cursor: pointer;
  color: #45617e;
}
.nmtg-workspace-tabs button.active {
  background: #235f99;
  border-color: #235f99;
  color: #fff;
}
.nmtg-workspace-toolbar input {
  min-width: 240px;
  padding: 9px 12px;
  border: 1px solid #d2dce7;
  border-radius: 8px;
  background: #fff;
}
.nmtg-workspace-table-wrap {
  overflow-x: auto;
  background: #fff;
  border: 1px solid #e0e7ef;
  border-radius: 10px;
}
.nmtg-workspace-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.nmtg-workspace-table th,
.nmtg-workspace-table td {
  padding: 13px;
  text-align: left;
  border-bottom: 1px solid #edf1f6;
}
.nmtg-workspace-table th {
  background: #f1f5fa;
  font-weight: 700;
  color: #445d76;
}
.nmtg-workspace-status {
  text-transform: capitalize;
  font-weight: 600;
  color: #426384;
}
.nmtg-workspace-open {
  border: 0;
  background: #e9f2fc;
  color: #215b91;
  padding: 7px 11px;
  border-radius: 6px;
  cursor: pointer;
}
.nmtg-workspace-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 9px;
  padding: 55px 20px;
  color: #8090a1;
  background: #fff;
  border: 1px solid #e1e8f0;
  border-radius: 10px;
}
@media (max-width: 680px) {
  .nmtg-workspace {
    padding: 12px;
  }
  .nmtg-workspace-counters {
    gap: 7px;
  }
  .nmtg-workspace-counter {
    padding: 12px;
  }
  .nmtg-workspace-toolbar input {
    width: 100%;
    min-width: 0;
  }
}

/* NMTG DEPARTMENT QUEUE CLIENT V2 */
.nmtg-workspace-queue-tools {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 12px;
  color: #73859a;
  font-size: 12px;
}
.nmtg-workspace-queue-tools button,
.nmtg-workspace-more button {
  padding: 9px 14px;
  border: 1px solid #cbd9e8;
  border-radius: 8px;
  background: #fff;
  color: #245c8d;
  font-weight: 700;
  cursor: pointer;
}
.nmtg-workspace-queue-tools button:disabled,
.nmtg-workspace-more button:disabled {
  opacity: .5;
  cursor: not-allowed;
}
.nmtg-workspace-error {
  padding: 12px;
  margin-bottom: 12px;
  background: #fff4f4;
  border: 1px solid #e5c2c2;
  border-radius: 8px;
  color: #a03333;
  font-size: 12px;
}
.nmtg-workspace-more {
  display: flex;
  justify-content: center;
  padding: 18px;
}


/* NMTG_WORKSPACE_TABLE_STYLE_V1 */
/* Align department table with existing Dispatch Planning styling. */

.nmtg-workspace-table-wrap {
  width: 100%;
  overflow-x: auto;
}

.nmtg-workspace-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
}

.nmtg-workspace-table th {
  white-space: nowrap;
}

.nmtg-workspace-table td {
  vertical-align: middle;
}

.nmtg-workspace-detail-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  white-space: nowrap;
}

.nmtg-workspace-status.approved {
  color: #15803d;
  background: #ecfdf3;
  border-color: #bbf7d0;
}

.nmtg-workspace-status.hold {
  color: #a16207;
  background: #fef9c3;
  border-color: #fde68a;
}

.nmtg-workspace-status.rejected {
  color: #b91c1c;
  background: #fef2f2;
  border-color: #fecaca;
}

.nmtg-workspace-status.pending {
  color: #475569;
  background: #f1f5f9;
  border-color: #cbd5e1;
}


/* NMTG WORKSPACE HEADER AND TOOLBAR V1 */
.nmtg-workspace-header {
  margin-bottom: 14px;
}
.nmtg-workspace-tabs {
  display: flex;
  align-items: center;
  gap: 6px;
}
.nmtg-workspace-tab-count {
  display: inline-flex;
  justify-content: center;
  align-items: center;
  min-width: 22px;
  min-height: 20px;
  margin-left: 7px;
  padding: 1px 6px;
  border-radius: 6px;
  font-size: 11px;
  font-weight: 700;
  background: rgba(100,116,139,.12);
}
.nmtg-workspace-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.nmtg-workspace-search {
  display: flex;
  align-items: center;
  flex: 1 1 300px;
  min-width: 180px;
}
.nmtg-workspace-search input {
  width: 100%;
  min-width: 0;
}
.nmtg-workspace-toolbar-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}
.nmtg-workspace-loaded-count {
  font-size: 11px;
  color: #718096;
  white-space: nowrap;
}
.nmtg-workspace-refresh {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 8px 12px;
  border: 1px solid #d7e0ea;
  background: #fff;
  border-radius: 7px;
  color: #385675;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.nmtg-workspace-refresh:disabled {
  opacity: .55;
  cursor: not-allowed;
}
@media (max-width: 700px) {
  .nmtg-workspace-toolbar {
    align-items: stretch;
  }
  .nmtg-workspace-search {
    flex-basis: 100%;
  }
  .nmtg-workspace-tabs {
    overflow-x: auto;
  }
}


/* NMTG WORKSPACE TABLE REFINEMENT V1 */
.nmtg-workspace-table-wrap {
  width: 100%;
  overflow-x: auto;
  border: 1px solid #e0e7ef;
  border-radius: 9px;
  background: #fff;
}

.nmtg-workspace-table {
  width: 100%;
  min-width: 760px;
  border-collapse: collapse;
}

.nmtg-workspace-table thead th {
  padding: 11px 13px;
  text-align: left;
  vertical-align: middle;
  white-space: nowrap;
  font-size: 11px;
  font-weight: 700;
}

.nmtg-workspace-table tbody td {
  padding: 11px 13px;
  vertical-align: middle;
  font-size: 12px;
  line-height: 1.45;
}

.nmtg-workspace-table tbody tr:hover {
  background: #f7fafc;
}

.nmtg-workspace-status-refined {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 25px;
  padding: 3px 9px;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  font-size: 11px;
  font-weight: 700;
  white-space: nowrap;
}

.nmtg-workspace-status-refined i {
  font-size: 12px;
}

.nmtg-workspace-detail-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 29px;
  padding: 5px 10px;
  white-space: nowrap;
  cursor: pointer;
}

.nmtg-workspace-detail-action i {
  font-size: 12px;
}

@media (max-width: 700px) {
  .nmtg-workspace-table {
    min-width: 760px;
  }
}


/* NMTG NATIVE WORKSPACE LAYOUT V2 */
.dvv-workspace-native {
  width: 100%;
  min-width: 0;
}

.nmtg-native-refresh {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 8px 12px;
  border: 1px solid var(--dvv-border);
  border-radius: 6px;
  background: var(--dvv-surface);
  color: var(--dvv-text);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.nmtg-native-refresh:disabled {
  opacity: .5;
  cursor: not-allowed;
}

.nmtg-native-loaded-count {
  color: var(--dvv-muted);
  font-size: 11px;
}

</style>
