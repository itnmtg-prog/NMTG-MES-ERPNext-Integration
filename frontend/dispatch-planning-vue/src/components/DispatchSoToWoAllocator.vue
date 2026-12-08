<script setup>
import { computed, onMounted, ref } from 'vue';

// NMTG_SO_TO_WO_DRAWER_V1
const props = defineProps({
  sourceLineId: { type: Number, required: true }
});

const emit = defineEmits(['close', 'saved']);

const loading = ref(true);
const saving = ref(false);
const error = ref('');
const detail = ref(null);
const wos = ref([]);

// NMTG_SO_TO_WO_ADVANCE_UI_PARITY_V2
const woSearch = ref('');

const matchingWos = computed(() => {
  const term = woSearch.value.trim().toLowerCase();

  if (!term) return wos.value;

  return wos.value.filter(wo =>
    [
      wo.work_order_no,
      wo.fg_item_code
    ].join(' ').toLowerCase().includes(term)
  );
});
const selectedIds = ref([]);
const quantities = ref({});

const selectedBreakdown = computed(() =>
  selectedIds.value.map(id => {
    const wo = wos.value.find(
      item => Number(item.fg_item_id) === id
    );

    return {
      id,
      woNo: wo?.work_order_no || String(id),
      qty: Number(quantities.value[id] || 0)
    };
  })
);

const remainingQty = computed(() =>
  Number(detail.value?.so_remaining_qty || 0)
);

const selectedTotal = computed(() =>
  selectedIds.value.reduce(
    (total, id) => total + Number(quantities.value[id] || 0),
    0
  )
);

const remainingAfter = computed(() =>
  Math.max(0, remainingQty.value - selectedTotal.value)
);

const overAllocated = computed(() =>
  selectedTotal.value > remainingQty.value
);

const validSelection = computed(() => {
  if (!selectedIds.value.length) return false;

  return selectedIds.value.every(id => {
    const wo = wos.value.find(
      item => Number(item.fg_item_id) === id
    );

    const qty = Number(quantities.value[id]);

    return wo &&
      Number.isInteger(qty) &&
      qty > 0 &&
      qty <= Number(wo.wo_available_qty);
  });
});

const canSave = computed(() =>
  !loading.value &&
  !saving.value &&
  !error.value &&
  validSelection.value &&
  selectedTotal.value <= remainingQty.value
);

function formatQty(value) {
  return Number(value || 0).toLocaleString('en-IN');
}

function toggleWo(wo, checked) {
  const id = Number(wo.fg_item_id);

  if (!checked) {
    selectedIds.value = selectedIds.value.filter(
      value => value !== id
    );

    quantities.value = {
      ...quantities.value,
      [id]: 0
    };

    return;
  }

  if (selectedIds.value.includes(id)) return;

  const stillRequired = Math.max(
    0,
    remainingQty.value - selectedTotal.value
  );

  selectedIds.value = [...selectedIds.value, id];

  quantities.value = {
    ...quantities.value,
    [id]: Math.min(
      Number(wo.wo_available_qty),
      stillRequired
    )
  };
}

function updateQty(id, value) {
  quantities.value = {
    ...quantities.value,
    [id]: value === '' ? '' : Number(value)
  };
}

function close() {
  if (!saving.value) emit('close');
}

async function load() {
  loading.value = true;
  error.value = '';

  try {
    const url =
      '/api/dispatch-planning/so-source/suggest-wos-for-line' +
      '?source_line_id=' + encodeURIComponent(props.sourceLineId);

    const response = await fetch(url, {
      credentials: 'same-origin'
    });

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw new Error(data.error || 'Could not find matching WOs');
    }

    detail.value = data;
    wos.value = Array.isArray(data.suggested_wos)
      ? data.suggested_wos
      : [];

    selectedIds.value = [];
    quantities.value = {};
  } catch (err) {
    error.value = err.message || 'WO lookup failed';
  } finally {
    loading.value = false;
  }
}

async function save() {
  if (!canSave.value) return;

  saving.value = true;
  error.value = '';

  const assignments = selectedIds.value.map(id => ({
    item_id: id,
    source_line_id: props.sourceLineId,
    qty: Number(quantities.value[id])
  }));

  try {
    const response = await fetch(
      '/api/dispatch-planning/so-source/assign-batch',
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ assignments })
      }
    );

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw new Error(
        result.error || 'Could not save WO allocation'
      );
    }

    emit('saved', {
      so_no: detail.value.so_no,
      qty: selectedTotal.value,
      count: assignments.length
    });
  } catch (err) {
    error.value = err.message || 'WO allocation failed';
  } finally {
    saving.value = false;
  }
}

onMounted(load);


// NMTG_DP_FONT_DROPDOWN_STANDARD_V1
// Presentation only: inherit the main table font.

const nmtgAllocationFont = (() => {
    if (typeof document === "undefined")
        return '"IBM Plex Sans", sans-serif';

    const reference =
        document.querySelector(".so-unalloc .erp-grid td") ||
        document.querySelector(".dispatch-main") ||
        document.getElementById("app") ||
        document.body;

    return window.getComputedStyle(reference).fontFamily;
})();

</script>

<template>
  <Teleport to="body">
    <div class="reverse-mask nmtg-alloc-mask" @click.self="close">
      <aside
        class="reverse-drawer nmtg-alloc-drawer"
:style="{ '--nmtg-alloc-main-font': nmtgAllocationFont }"
        role="dialog"
        aria-modal="true"
        aria-label="Assign Work Orders to Sales Order"
        @keydown.esc="close"
      >
        <header class="reverse-head nmtg-alloc-header">
          <div>
            <small>DISPATCH PLANNING / UNALLOCATED SOs</small>
            <h2>Assign Work Orders to Sales Order</h2>
            <p>Select matching WOs and allocate quantities.</p>
          </div>

          <button
            type="button"
            class="reverse-close"
            title="Close"
            :disabled="saving"
            @click="close"
          >
            <i class="pi pi-times"></i>
          </button>
        </header>

        <div class="reverse-content nmtg-alloc-content">
          <p v-if="loading" class="reverse-message nmtg-alloc-message">
            Finding eligible Work Orders...
          </p>

          <template v-else-if="detail">
            <section class="reverse-so nmtg-alloc-identity">
              <div>
                <small>Sales Order</small>
                <strong>{{ detail.so_no }}</strong>
                <span>{{ detail.customer_name || '-' }}</span>
              </div>

              <div class="reverse-so-right">
                <small>Delivery Date</small>
                <strong>{{ detail.delivery_date || '-' }}</strong>
              </div>
            </section>

            <div class="reverse-model nmtg-alloc-model">
              {{ detail.family_key }} /
              {{ detail.model_key }} /
              {{ detail.size_key }}
            </div>

            <div class="reverse-stats nmtg-alloc-stats">
              <div>
                <small>SO Required</small>
                <strong>{{ formatQty(detail.so_due_qty) }}</strong>
              </div>
              <div>
                <small>Already Allocated</small>
                <strong>{{ formatQty(detail.so_allocated_qty) }}</strong>
              </div>
              <div>
                <small>SO Remaining</small>
                <strong>{{ formatQty(remainingQty) }}</strong>
              </div>
            </div>

            <div class="reverse-section-title nmtg-alloc-section-head">
              <strong>Matching Available Work Orders</strong>
              <small>{{ wos.length }} eligible WOs</small>
            </div>

            <div v-if="wos.length" class="reverse-search nmtg-alloc-search-wrap">
              <i class="pi pi-search"></i>
              <input
                v-model="woSearch"
                type="search"
                placeholder="Search available WO or FG code..."
                aria-label="Search matching Work Orders"
              />
            </div>

            <p v-if="!wos.length" class="reverse-empty nmtg-alloc-message">
              No eligible Work Order is currently available
              for this model and size. The SO will remain pending.
            </p>

            <p
              v-else-if="!matchingWos.length"
              class="reverse-empty nmtg-alloc-message"
            >
              No matching Work Orders found.
            </p>

            <div v-else class="reverse-wo-list nmtg-alloc-list">
              <label
                v-for="wo in matchingWos"
                :key="wo.fg_item_id"
                class="reverse-wo nmtg-alloc-entry"
                :class="{
                  selected: selectedIds.includes(Number(wo.fg_item_id))
                }"
              >
                <input
                  type="checkbox"
                  :checked="selectedIds.includes(Number(wo.fg_item_id))"
                  :disabled="saving"
                  @change="toggleWo(wo, $event.target.checked)"
                />

                <div class="reverse-wo-info nmtg-alloc-details">
                  <strong>{{ wo.work_order_no }}</strong>
                  <small>{{ wo.fg_item_code }}</small>
                  <span>
                    Available:
                    <b>{{ formatQty(wo.wo_available_qty) }} Nos.</b>
                  </span>
                </div>

                <div class="reverse-qty nmtg-alloc-qty">
                  <small>Assign Qty</small>
                  <input
                    type="number"
                    min="1"
                    step="1"
                    :max="wo.wo_available_qty"
                    :disabled="
                      !selectedIds.includes(Number(wo.fg_item_id)) ||
                      saving
                    "
                    :value="quantities[wo.fg_item_id] ?? 0"
                    @input="updateQty(wo.fg_item_id, $event.target.value)"
                  />
                </div>
              </label>
            </div>

            <section class="reverse-summary nmtg-alloc-summary">
              <h3>Allocation Summary</h3>

              <div class="reverse-summary-line nmtg-alloc-summary-row">
                <span>SO Remaining Before</span>
                <strong>{{ formatQty(remainingQty) }} Nos.</strong>
              </div>

              <div
                v-for="split in selectedBreakdown"
                :key="split.id"
                class="reverse-summary-line reverse-breakdown nmtg-alloc-summary-row"
              >
                <span>{{ split.woNo }}</span>
                <strong>{{ formatQty(split.qty) }} Nos.</strong>
              </div>

              <div class="reverse-summary-line nmtg-alloc-summary-row">
                <span>Total Selected WO Quantity</span>
                <strong>{{ formatQty(selectedTotal) }} Nos.</strong>
              </div>

              <div class="reverse-summary-line reverse-final nmtg-alloc-summary-row nmtg-alloc-balance">
                <span>SO Remaining After Save</span>
                <strong>{{ formatQty(remainingAfter) }} Nos.</strong>
              </div>

              <p v-if="overAllocated" class="reverse-warning nmtg-alloc-error">
                The allocated quantity exceeds the SO balance.
                Reduce the selected quantities.
              </p>

              <p
                v-else-if="selectedIds.length && !validSelection"
                class="reverse-warning nmtg-alloc-error"
              >
                Each selected WO must have a positive whole-number
                quantity within its available balance.
              </p>
            </section>
          </template>

          <p v-if="error" class="reverse-error nmtg-alloc-error" role="alert">
            {{ error }}
          </p>
        </div>

        <footer class="reverse-footer nmtg-alloc-footer">
          <span>
            Allocations use the Sales Order's delivery date.
          </span>

          <div>
            <button
              type="button"
              class="reverse-cancel nmtg-alloc-secondary"
              :disabled="saving"
              @click="close"
            >
              Cancel
            </button>

            <button
              type="button"
              class="reverse-save nmtg-alloc-primary"
              :disabled="!canSave"
              @click="save"
            >
              <i class="pi pi-check"></i>
              {{ saving ? 'Saving...' : 'Assign Selected WOs' }}
            </button>
          </div>
        </footer>
      </aside>
    </div>
  </Teleport>
</template>

<style scoped>
.reverse-mask {
  position: fixed;
  inset: 0;
  z-index: 99999;
  background: rgba(17, 28, 47, 0.55);
  display: flex;
  justify-content: flex-end;
}

.reverse-drawer {
  width: min(700px, 100vw);
  height: 100%;
  background: #fff;
  box-shadow: -8px 0 30px #13294425;
  display: flex;
  flex-direction: column;
  color: #263c58;
  font: 13px Arial, sans-serif;
}

.reverse-head {
  padding: 23px 25px;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  border-bottom: 1px solid #e0e8f1;
}

.reverse-head small {
  color: #47719c;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 1px;
}

.reverse-head h2 {
  font-size: 21px;
  margin: 9px 0 6px;
}

.reverse-head p {
  margin: 0;
  color: #71839a;
}

.reverse-close {
  cursor: pointer;
  background: #f5f8fc;
  border: 1px solid #dce5ef;
  border-radius: 8px;
  width: 35px;
  height: 35px;
}

.reverse-content {
  padding: 20px 25px;
  overflow-y: auto;
  flex: 1;
  background: #fbfcfe;
}

.reverse-so,
.reverse-stats,
.reverse-wo,
.reverse-summary-line,
.reverse-section-title,
.reverse-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.reverse-so {
  padding: 17px;
  background: #fff;
  border: 1px solid #dce5ef;
  border-radius: 9px;
  align-items: flex-start;
}

.reverse-so > div {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.reverse-so strong {
  font-size: 17px;
  color: #1c5d9f;
}

.reverse-so small,
.reverse-stats small,
.reverse-qty small {
  font-size: 11px;
  color: #72859b;
}

.reverse-so-right {
  text-align: right;
}

.reverse-model {
  margin: 12px 0;
  padding: 10px 12px;
  background: #eff5fc;
  border-radius: 7px;
  color: #355878;
  font-weight: 600;
}

.reverse-stats {
  margin-bottom: 22px;
}

.reverse-stats > div {
  display: flex;
  flex-direction: column;
  gap: 8px;
  flex: 1;
  background: #fff;
  border: 1px solid #dce5ef;
  border-radius: 9px;
  padding: 15px;
}

.reverse-stats strong {
  font-size: 22px;
}

.reverse-section-title {
  margin-bottom: 12px;
}

.reverse-section-title small {
  color: #76869a;
}

.reverse-wo-list {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.reverse-wo {
  cursor: pointer;
  background: #fff;
  border: 1px solid #dce5ef;
  border-radius: 9px;
  padding: 15px;
  justify-content: flex-start;
}

.reverse-wo.selected {
  border-color: #73afea;
  background: #eef6ff;
}

.reverse-wo-info {
  display: flex;
  flex-direction: column;
  gap: 5px;
  flex: 1;
}

.reverse-wo-info strong {
  font-size: 14px;
  color: #1d5e9e;
}

.reverse-wo-info small,
.reverse-wo-info span {
  color: #73849b;
  font-size: 11px;
}

.reverse-qty {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.reverse-qty input {
  box-sizing: border-box;
  width: 105px;
  padding: 9px;
  border-radius: 6px;
  border: 1px solid #c9d9e9;
  font: inherit;
  font-weight: 700;
}

.reverse-qty input:disabled {
  background: #f5f7fa;
  color: #9ba9b9;
}

.reverse-summary {
  margin-top: 22px;
  background: #f0f6fd;
  border: 1px solid #d4e2f2;
  border-radius: 9px;
  padding: 16px;
}

.reverse-summary h3 {
  font-size: 15px;
  margin: 0 0 15px;
}

.reverse-summary-line {
  margin: 10px 0;
}

.reverse-final {
  border-top: 1px solid #d2e1f0;
  padding-top: 12px;
  color: #17693e;
}

.reverse-warning,
.reverse-error {
  color: #b4232a;
  background: #fff0ef;
  padding: 11px;
  border-radius: 6px;
}

.reverse-empty,
.reverse-message {
  padding: 24px;
  background: white;
  color: #71839a;
  border: 1px solid #dce5ef;
  border-radius: 9px;
}

.reverse-footer {
  border-top: 1px solid #dce5ef;
  padding: 15px 22px;
  background: white;
}

.reverse-footer span {
  font-size: 11px;
  color: #71839a;
}

.reverse-footer > div {
  display: flex;
  gap: 8px;
}

.reverse-cancel,
.reverse-save {
  cursor: pointer;
  border-radius: 7px;
  padding: 11px 15px;
  font: inherit;
  font-weight: 700;
}

.reverse-cancel {
  background: white;
  border: 1px solid #d3dfea;
}

.reverse-save {
  background: #1376cc;
  border: 1px solid #1376cc;
  color: white;
}

.reverse-save:disabled {
  opacity: 0.5;
  cursor: default;
}

@media (max-width: 580px) {
  .reverse-stats {
    flex-wrap: wrap;
  }

  .reverse-footer {
    flex-direction: column;
    align-items: stretch;
  }

  .reverse-footer > div {
    justify-content: flex-end;
  }
}

/* NMTG_SO_TO_WO_ADVANCE_UI_PARITY_V2 */

.reverse-search {
  display: flex;
  align-items: center;
  gap: 9px;
  margin: 0 0 12px;
  padding: 0 12px;
  background: #fff;
  border: 1px solid #d7e1ed;
  border-radius: 7px;
}

.reverse-search .pi {
  color: #8496af;
}

.reverse-search input {
  width: 100%;
  height: 40px;
  border: 0;
  outline: 0;
  background: transparent;
  color: #304660;
  font: inherit;
}

.reverse-breakdown {
  padding: 5px 0;
  color: #365c83;
}

.reverse-breakdown span {
  font-weight: 600;
}

.reverse-wo.selected {
  border-color: #63a4eb;
  box-shadow: inset 3px 0 0 #2581d7;
}

</style>
