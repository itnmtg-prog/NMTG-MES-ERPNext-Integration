<script setup>
// NMTG_SINGLE_WO_MULTI_SO_V1
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue';

const props = defineProps({
  itemId: { type: Number, required: true },
  preferredWo: { type: String, default: '' },
  availableQty: { type: Number, default: 0 },
  existingSourceLineIds: { type: Array, default: () => [] },
  existingManualSoNos: { type: Array, default: () => [] }
});

const emit = defineEmits(['close', 'saved']);

const sources = ref([]);
const selectedIds = ref([]);
const quantityById = ref({});
const searchText = ref('');
const sourceName = ref('');
const context = ref('');
const loading = ref(false);
const saving = ref(false);
const error = ref('');

// NMTG_SINGLE_WO_ALTERNATE_SUGGEST_V1
const alternateWos = ref([]);
const selectedAlternateId = ref('');
const alternateLoading = ref(false);
const alternateError = ref('');
let alternateRequestId = 0;
let alternateTimer = null;

const busy = computed(() => loading.value || saving.value);

const woAvailable = computed(() =>
  Math.max(0, Number(props.availableQty) || 0)
);

const sourceById = computed(() =>
  new Map(sources.value.map(s => [Number(s.id), s]))
);

const chosenSources = computed(() =>
  selectedIds.value
    .map(id => sourceById.value.get(Number(id)))
    .filter(Boolean)
);

const selectedTotal = computed(() =>
  chosenSources.value.reduce(
    (sum, s) => sum + Number(quantityById.value[s.id] || 0),
    0
  )
);

const shortageQty = computed(() =>
  Math.max(0, selectedTotal.value - woAvailable.value)
);

const woRemaining = computed(() =>
  Math.max(0, woAvailable.value - selectedTotal.value)
);

const selectedAlternate = computed(() =>
  alternateWos.value.find(
    wo => String(wo.fg_item_id) === String(selectedAlternateId.value)
  ) || null
);

function allocationSplit(source) {
  let assignedBefore = 0;

  for (const previous of chosenSources.value) {
    if (Number(previous.id) === Number(source.id)) break;

    assignedBefore += Math.max(
      0, Number(quantityById.value[previous.id] || 0)
    );
  }

  const qty = Math.max(
    0, Number(quantityById.value[source.id] || 0)
  );

  const original = Math.min(
    qty,
    Math.max(0, woAvailable.value - assignedBefore)
  );

  return {
    original,
    alternate: qty - original
  };
}

const firstShortageLineId = computed(() => {
  const source = chosenSources.value.find(
    s => allocationSplit(s).alternate > 0
  );

  return source ? Number(source.id) : null;
});

function normalizedSo(value) {
  return String(value || '').trim().toLowerCase();
}

// NMTG_SAME_SO_MULTI_EXCEL_LINES_V3
// Different Excel rows of the same SO are independent allocations.
const existingLineSet = computed(() =>
  new Set(props.existingSourceLineIds.map(id => Number(id)))
);

const manualSoSet = computed(() =>
  new Set(props.existingManualSoNos.map(normalizedSo))
);

function alreadyAssigned(source) {
  return existingLineSet.value.has(Number(source.id)) ||
    manualSoSet.value.has(normalizedSo(source.so_no));
}

const visibleSources = computed(() => {
  const q = searchText.value.trim().toLowerCase();

  if (!q) return sources.value;

  return sources.value.filter(s =>
    (
      String(s.so_no || '') + ' ' +
      String(s.customer_name || '') + ' ' +
      String(s.source_row || '')
    ).toLowerCase().includes(q)
  );
});

function isSelected(source) {
  return selectedIds.value.includes(Number(source.id));
}

function toggleSource(source) {
  if (busy.value || alreadyAssigned(source)) return;

  const id = Number(source.id);

  if (isSelected(source)) {
    selectedIds.value = selectedIds.value.filter(x => x !== id);
  } else {


    const freeQty = Math.max(0, woRemaining.value);

    if (!Number(quantityById.value[id])) {
      quantityById.value[id] = Math.min(
        Number(source.available_qty || 0),
        freeQty
      );
    }

    selectedIds.value = [...selectedIds.value, id];
  }

  error.value = '';
}

function quantityChanged(source) {
  if (busy.value || alreadyAssigned(source)) return;

  const qty = Number(quantityById.value[source.id] || 0);

  // Entering a positive quantity also selects the SO line.
  if (qty > 0 && !isSelected(source)) {
    selectedIds.value = [
      ...selectedIds.value,
      Number(source.id)
    ];
  }

  error.value = '';
}

const validationError = computed(() => {
  if (!chosenSources.value.length) {
    return 'Select at least one Sales Order.';
  }

  if (chosenSources.value.length > 100) {
    return 'Maximum 100 SO lines per allocation.';
  }



  for (const source of chosenSources.value) {
    const qty = Number(quantityById.value[source.id]);
    const available = Number(source.available_qty || 0);


    if (alreadyAssigned(source)) {
      return 'SO ' + source.so_no +
        ' is already assigned to this WO.';
    }


    if (!Number.isSafeInteger(qty) || qty < 1) {
      return 'Enter a positive whole quantity for SO ' +
        source.so_no;
    }

    if (qty > available) {
      return 'SO ' + source.so_no +
        ' has only ' + available + ' Nos. available.';
    }
  }

  if (shortageQty.value > 0) {
    if (!selectedAlternate.value) {
      return 'Select another matching WO for the remaining ' +
        shortageQty.value + ' Nos.';
    }

    if (Number(selectedAlternate.value.wo_available_qty) <
        shortageQty.value) {
      return 'Selected WO cannot cover the remaining ' +
        shortageQty.value + ' Nos.';
    }
  }

  return '';
});

const canConfirm = computed(() =>
  !busy.value &&
  chosenSources.value.length > 0 &&
  selectedTotal.value > 0 &&
  !validationError.value
);

function refreshAlternateWos() {
  ++alternateRequestId;
  const requestId = alternateRequestId;

  if (alternateTimer) {
    clearTimeout(alternateTimer);
    alternateTimer = null;
  }

  alternateWos.value = [];
  selectedAlternateId.value = '';
  alternateError.value = '';
  alternateLoading.value = false;

  if (!firstShortageLineId.value || shortageQty.value <= 0) {
    return;
  }

  alternateLoading.value = true;

  alternateTimer = setTimeout(async () => {
    alternateTimer = null;

    try {
      const params = new URLSearchParams({
        item_id: String(props.itemId),
        source_line_id: String(firstShortageLineId.value)
      });

      const response = await fetch(
        '/api/dispatch-planning/so-source/suggest-wos?' + params,
        {
          credentials: 'same-origin',
          cache: 'no-store'
        }
      );

      const data = await response.json();

      if (!response.ok || !data.success) {
        throw Error(data.error || 'Unable to find matching WOs');
      }

      if (requestId !== alternateRequestId) return;

      alternateWos.value = (
        Array.isArray(data.suggested_wos)
          ? data.suggested_wos
          : []
      ).filter(wo =>
        Number(wo.fg_item_id) !== Number(props.itemId) &&
        Number(wo.wo_available_qty) > 0
      ).sort((a, b) => {
        const aEnough = Number(a.wo_available_qty) >= shortageQty.value;
        const bEnough = Number(b.wo_available_qty) >= shortageQty.value;

        if (aEnough !== bEnough) return aEnough ? -1 : 1;

        return String(a.work_order_no).localeCompare(
          String(b.work_order_no),
          undefined,
          { numeric: true }
        );
      });

    } catch (e) {
      if (requestId !== alternateRequestId) return;

      alternateError.value =
        e.message || 'Unable to find matching WOs';

    } finally {
      if (requestId === alternateRequestId) {
        alternateLoading.value = false;
      }
    }
  }, 250);
}

watch(
  () => [firstShortageLineId.value, shortageQty.value],
  refreshAlternateWos
);

onBeforeUnmount(() => {
  ++alternateRequestId;
  if (alternateTimer) clearTimeout(alternateTimer);
});
async function loadSources() {
  loading.value = true;
  error.value = '';

  try {
    const response = await fetch(
      '/api/dispatch-planning/so-source/matches?item_id=' +
        encodeURIComponent(props.itemId),
      {
        credentials: 'same-origin',
        cache: 'no-store'
      }
    );

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw Error(data.error || 'Could not load Sales Orders');
    }

    sources.value = Array.isArray(data.options)
      ? data.options : [];

    sourceName.value = data.source_name || '';

    context.value = [
      data.item_code,
      data.model,
      data.size
    ].filter(Boolean).join(' / ');

    quantityById.value = Object.fromEntries(
      sources.value.map(s => [String(s.id), 0])
    );

  } catch (e) {
    error.value = e.message || 'Unable to load matching SOs';
  } finally {
    loading.value = false;
  }
}

async function confirmAllocations() {
  if (!canConfirm.value) return;

  saving.value = true;
  error.value = '';

  try {
    const assignments = chosenSources.value.flatMap(source => {
      const split = allocationSplit(source);
      const result = [];

      if (split.original > 0) {
        result.push({
          item_id: Number(props.itemId),
          source_line_id: Number(source.id),
          qty: split.original
        });
      }

      if (split.alternate > 0 && selectedAlternate.value) {
        result.push({
          item_id: Number(selectedAlternate.value.fg_item_id),
          source_line_id: Number(source.id),
          qty: split.alternate
        });
      }

      return result;
    });

    const response = await fetch(
      '/api/dispatch-planning/so-source/assign-batch',
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ assignments })
      }
    );

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw Error(data.error || 'SO allocation failed');
    }

    emit('saved', data);

  } catch (e) {
    error.value = e.message || 'Unable to save allocations';
  } finally {
    saving.value = false;
  }
}

onMounted(loadSources);


// NMTG_DP_FONT_DROPDOWN_STANDARD_V1
// Presentation only: inherit the main table font.

const nmtgAllocationFont = (() => {
    if (typeof document === "undefined")
        return '"IBM Plex Sans", sans-serif';

    const reference =
        document.querySelector(".dispatch-main .dvv-table td") ||
        document.querySelector(".dispatch-main") ||
        document.getElementById("app") ||
        document.body;

    return window.getComputedStyle(reference).fontFamily;
})();

</script>

<template>
<Teleport to="body">
  <div class="single-so-overlay nmtg-alloc-mask"
       @click.self="!busy && emit('close')">

    <aside class="single-so-drawer nmtg-alloc-drawer"
:style="{ '--nmtg-alloc-main-font': nmtgAllocationFont }"
           role="dialog"
           aria-modal="true"
           aria-label="Allocate one Work Order to Sales Orders">

      <header class="single-so-header nmtg-alloc-header">
        <div>
          <small>DISPATCH PLANNING / ADVANCE PLAN</small>
          <h2>Assign Work Order to Sales Orders</h2>
          <p>Allocate one WO across multiple matching SOs.</p>
        </div>

        <button type="button"
                aria-label="Close"
                :disabled="busy"
                @click="emit('close')">
          <i class="pi pi-times"></i>
        </button>
      </header>

      <div class="single-so-content nmtg-alloc-content">

        <section class="single-so-wo nmtg-alloc-identity">
          <div>
            <small>SELECTED WORK ORDER</small>
            <strong>{{ preferredWo }}</strong>
            <span>{{ context || 'Loading FG details...' }}</span>
          </div>
          <div class="single-so-wo-qty">
            <small>Available to Allocate</small>
            <strong>{{ woAvailable }} Nos.</strong>
          </div>
        </section>

        <section class="single-so-totals nmtg-alloc-stats">
          <div>
            <small>WO Available</small>
            <strong>{{ woAvailable }}</strong>
          </div>
          <div>
            <small>Total SO Requested</small>
            <strong>{{ selectedTotal }}</strong>
          </div>
          <div :class="{ negative: woRemaining < 0 }">
            <small>WO Remaining</small>
            <strong>{{ woRemaining }}</strong>
          </div>
        </section>

        <section class="single-so-section nmtg-alloc-section">
          <div class="single-so-section-head nmtg-alloc-section-head">
            <div>
              <h3>Select Sales Orders</h3>
              <p>Choose multiple SOs and enter the quantity for each.</p>
            </div>
            <span>{{ chosenSources.length }} selected</span>
          </div>

          <input v-model.trim="searchText"
                 class="single-so-search nmtg-alloc-search"
                 type="search"
                 placeholder="Search SO number, customer, Excel row" />

          <p v-if="loading" class="single-so-info nmtg-alloc-message">
            Loading matching Sales Orders...
          </p>

          <p v-else-if="!sources.length" class="single-so-info nmtg-alloc-message">
            No matching SO lines with remaining quantities.
          </p>

          <div v-else class="single-so-list nmtg-alloc-list">
            <div v-for="source in visibleSources"
                 :key="source.id"
                 class="single-so-entry nmtg-alloc-entry"
                 :class="{
                   selected: isSelected(source),
                   locked: alreadyAssigned(source)
                 }">

              <input
                type="checkbox"
                :checked="isSelected(source)"
                :disabled="busy || alreadyAssigned(source)"
                :aria-label="'Select SO ' + source.so_no"
                @change="toggleSource(source)"
              />

              <div class="single-so-details nmtg-alloc-details">
                <div class="single-so-identity">
                  <strong>{{ source.so_no }}</strong>
                  <span>Excel row {{ source.source_row }}</span>
                </div>

                <div class="single-so-customer">
                  {{ source.customer_name }}
                </div>

                <div class="single-so-meta">
                  <span>SO Due: <b>{{ source.due_qty }}</b></span>
                  <span>SO Remaining: <b>{{ source.available_qty }}</b></span>
                  <!-- NMTG_ASSIGN_SO_DATE_DISPLAY_V1 -->
                  <span>SO Date: {{ source.so_date || '-' }}</span>
                  <span>DD: {{ source.delivery_date || '-' }}</span>
                </div>

                <small v-if="alreadyAssigned(source)"
                       class="single-so-muted">
                  This source line is already assigned, or SO manually allocated to this WO
                </small>


              </div>

              <div class="single-so-input nmtg-alloc-qty">
                <label :for="'so-qty-' + source.id">
                  Assign Qty
                </label>
                <input
                  :id="'so-qty-' + source.id"
                  v-model.number="quantityById[source.id]"
                  type="number"
                  min="0"
                  step="1"
                  :max="source.available_qty"
                  :disabled="busy || alreadyAssigned(source)"
                  @input="quantityChanged(source)"
                />
              </div>
            </div>

            <p v-if="!visibleSources.length" class="single-so-info nmtg-alloc-message">
              No Sales Orders match your search.
            </p>
          </div>

          <small v-if="sourceName" class="single-so-source">
            Source: {{ sourceName }}
          </small>
        </section>

        <section v-if="shortageQty > 0"
                 class="single-so-section single-so-alternate-section nmtg-alloc-section">
          <div class="single-so-section-head nmtg-alloc-section-head">
            <div>
              <h3>Additional Work Order Required</h3>
              <p>
                {{ preferredWo }} can cover {{ woAvailable }} Nos.
                Another matching WO is needed for
                <b>{{ shortageQty }} Nos.</b>
              </p>
            </div>
          </div>

          <p v-if="alternateLoading" class="single-so-info nmtg-alloc-message">
            <i class="pi pi-spin pi-spinner"></i>
            Finding matching Work Orders...
          </p>

          <p v-if="alternateError"
             class="single-so-error nmtg-alloc-error" role="alert">
            {{ alternateError }}
          </p>

          <div v-if="alternateWos.length"
               class="single-so-alternate-list">
            <button v-for="wo in alternateWos"
                    :key="wo.fg_item_id"
                    type="button"
                    class="single-so-alternate-option nmtg-alloc-option"
                    :class="{
                      selected: selectedAlternateId === String(wo.fg_item_id)
                    }"
                    :disabled="busy || alternateLoading ||
                      Number(wo.wo_available_qty) < shortageQty"
                    @click="selectedAlternateId = String(wo.fg_item_id)">
              <span>
                <strong>{{ wo.work_order_no }}</strong>
                <small>{{ wo.fg_item_code }}</small>
              </span>
              <span>
                <small>WO Available</small>
                <strong>{{ wo.wo_available_qty }} Nos.</strong>
              </span>
              <span>
                <small>To Allocate</small>
                <strong>{{ shortageQty }} Nos.</strong>
              </span>
              <i :class="selectedAlternateId === String(wo.fg_item_id)
                ? 'pi pi-check-circle'
                : 'pi pi-circle'"></i>
            </button>
          </div>

          <p v-else-if="!alternateLoading && !alternateError"
             class="single-so-info nmtg-alloc-message">
            No additional matching WO is currently available.
          </p>

          <p class="single-so-alternate-help">
            Select one suggested WO to cover the shortage.
            No allocation is saved until you confirm.
          </p>
        </section>
        <section v-if="chosenSources.length"
                 class="single-so-review nmtg-alloc-summary">
          <h3>Allocation Summary</h3>

          <div v-for="source in chosenSources"
               :key="source.id"
               class="single-so-review-row nmtg-alloc-summary-row">
            <span>
              {{ source.so_no }}
              <small>Excel row {{ source.source_row }}</small>
            </span>
            <span class="single-so-review-qty">
              <strong>
                {{ Number(quantityById[source.id] || 0) }} Nos.
              </strong>
              <small v-if="allocationSplit(source).original > 0">
                {{ allocationSplit(source).original }} from {{ preferredWo }}
              </small>
              <small v-if="allocationSplit(source).alternate > 0">
                {{ allocationSplit(source).alternate }} from
                {{ selectedAlternate?.work_order_no || 'additional WO' }}
              </small>
            </span>
          </div>

          <div class="single-so-review-total nmtg-alloc-summary-total">
            <span>Total to Allocate</span>
            <strong>{{ selectedTotal }} Nos.</strong>
          </div>

          <div class="single-so-review-balance nmtg-alloc-balance">
            WO Remaining after Save:
            <strong>{{ woRemaining }} Nos.</strong>
          </div>
        </section>

        <p v-if="chosenSources.length && validationError"
           class="single-so-error nmtg-alloc-error">
          {{ validationError }}
        </p>

        <p v-if="error" class="single-so-error nmtg-alloc-error" role="alert">
          {{ error }}
        </p>
      </div>

      <footer class="single-so-footer nmtg-alloc-footer">
        <span>
          Allocation will use <b>{{ preferredWo }}</b>
          <template v-if="shortageQty > 0">
            and <b>{{ selectedAlternate?.work_order_no || 'another WO' }}</b>
          </template>
          together.
        </span>

        <div>
          <button type="button"
                  class="single-so-cancel nmtg-alloc-secondary"
                  :disabled="busy"
                  @click="emit('close')">
            Cancel
          </button>

          <button type="button"
                  class="single-so-save nmtg-alloc-primary"
                  :disabled="!canConfirm"
                  @click="confirmAllocations">
            <i class="pi pi-check"></i>
            {{ saving ? 'Saving...' : 'Assign Selected SOs' }}
          </button>
        </div>
      </footer>

    </aside>
  </div>
</Teleport>
</template>

<style scoped>
.single-so-overlay {
  position: fixed;
  inset: 0;
  z-index: 100500;
  background: rgba(15, 28, 46, .57);
  display: flex;
  justify-content: flex-end;
}

.single-so-drawer {
  width: min(820px, 97vw);
  height: 100dvh;
  background: #fff;
  color: #243751;
  display: flex;
  flex-direction: column;
  box-shadow: -16px 0 60px rgba(12, 29, 49, .25);
  font-family: inherit;
  min-width: 0;
}

.single-so-header {
  padding: 20px 25px;
  border-bottom: 1px solid #e1e8f0;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}

.single-so-header small {
  font-size: 10px;
  font-weight: 800;
  letter-spacing: .08em;
  color: #527ca4;
}

.single-so-header h2 {
  margin: 6px 0;
  font-size: 20px;
  color: #193b5b;
}

.single-so-header p {
  margin: 0;
  color: #6c8196;
  font-size: 12px;
}

.single-so-header button {
  border: 1px solid #d9e2ed;
  background: #f5f8fc;
  border-radius: 8px;
  width: 34px;
  height: 34px;
  cursor: pointer;
}

.single-so-content {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px 25px;
  display: grid;
  align-content: start;
  gap: 17px;
}

.single-so-wo {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  padding: 16px;
  background: #f2f8fe;
  border: 1px solid #d2e4f5;
  border-radius: 12px;
}

.single-so-wo > div:first-child {
  display: grid;
  gap: 6px;
}

.single-so-wo small,
.single-so-totals small {
  color: #6d839a;
  font-size: 10px;
  font-weight: 700;
}

.single-so-wo strong {
  font-size: 18px;
  color: #174b7d;
}

.single-so-wo span {
  font-size: 11px;
  color: #657c95;
}

.single-so-wo-qty {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 7px;
  white-space: nowrap;
}

.single-so-totals {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 9px;
}

.single-so-totals > div {
  padding: 12px;
  border: 1px solid #e0e7ef;
  border-radius: 9px;
  display: grid;
  gap: 6px;
}

.single-so-totals strong {
  color: #1e507e;
  font-size: 22px;
}

.single-so-totals .negative strong {
  color: #b91c1c;
}

.single-so-section {
  border: 1px solid #e0e7ef;
  border-radius: 12px;
  padding: 17px;
}

.single-so-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.single-so-section-head h3,
.single-so-review h3 {
  font-size: 16px;
  color: #243d5b;
  margin: 0 0 5px;
}

.single-so-section-head p {
  margin: 0;
  font-size: 12px;
  color: #74859a;
}

.single-so-section-head > span {
  font-size: 11px;
  font-weight: 700;
  color: #1769aa;
  background: #edf6fe;
  padding: 7px 10px;
  border-radius: 20px;
}

.single-so-search {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid #cbd9e7;
  border-radius: 8px;
  padding: 11px;
  font: inherit;
  font-size: 12px;
  margin-bottom: 12px;
}

.single-so-list {
  display: grid;
  gap: 8px;
  max-height: 370px;
  overflow-y: auto;
}

.single-so-entry {
  display: grid;
  grid-template-columns: 18px minmax(0, 1fr) 108px;
  gap: 12px;
  align-items: center;
  padding: 12px;
  border: 1px solid #e0e8f1;
  border-radius: 9px;
  background: #fcfdff;
}

.single-so-entry.selected {
  background: #f0f8ff;
  border-color: #6ba7d9;
}

.single-so-entry.locked {
  opacity: .6;
}

.single-so-entry > input {
  accent-color: #1479c6;
  cursor: pointer;
}

.single-so-details {
  display: grid;
  gap: 5px;
  min-width: 0;
}

.single-so-identity {
  display: flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
}

.single-so-identity strong {
  font-size: 13px;
  color: #1a5688;
}

.single-so-identity span {
  font-size: 10px;
  color: #71869b;
}

.single-so-customer {
  font-size: 11px;
  color: #334c66;
  overflow-wrap: anywhere;
}

.single-so-meta {
  display: flex;
  gap: 6px 13px;
  flex-wrap: wrap;
  font-size: 10px;
  color: #718198;
}

.single-so-meta b {
  color: #274b6e;
}

.single-so-muted {
  color: #946b27;
  font-size: 10px;
}

.single-so-input label {
  display: block;
  color: #526a83;
  font-size: 10px;
  font-weight: 700;
  margin-bottom: 6px;
}

.single-so-input input {
  width: 100%;
  box-sizing: border-box;
  padding: 9px;
  border: 1px solid #b9cde0;
  border-radius: 7px;
  font: inherit;
  font-size: 13px;
  font-weight: 700;
}

.single-so-source {
  display: block;
  margin-top: 10px;
  color: #78889a;
  font-size: 10px;
}

.single-so-info {
  padding: 14px;
  background: #f6f9fc;
  color: #698099;
  border-radius: 8px;
  font-size: 12px;
}

.single-so-review {
  border: 1px solid #d7e7f4;
  border-radius: 12px;
  background: #f7fbff;
  padding: 16px;
}

.single-so-review-row,
.single-so-review-total,
.single-so-review-balance {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 0;
  font-size: 12px;
}

.single-so-review-row {
  border-bottom: 1px solid #e2ebf4;
}

.single-so-review-total {
  margin-top: 7px;
  font-weight: 800;
  color: #174b81;
}

.single-so-review-balance {
  color: #17744b;
  font-weight: 700;
}

.single-so-error {
  color: #af303c;
  background: #fff1f2;
  border-radius: 8px;
  padding: 11px;
  font-size: 12px;
}

.single-so-footer {
  padding: 15px 25px;
  border-top: 1px solid #e1e8f0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.single-so-footer > span {
  font-size: 11px;
  color: #6c8196;
}

.single-so-footer > div {
  display: flex;
  gap: 9px;
}

.single-so-footer button {
  border-radius: 8px;
  padding: 10px 14px;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}

.single-so-cancel {
  background: #fff;
  border: 1px solid #d1dce8;
}

.single-so-save {
  background: #1277b7;
  color: white;
  border: 1px solid #1277b7;
}

.single-so-footer button:disabled {
  opacity: .5;
  cursor: not-allowed;
}

@media (max-width: 650px) {
  .single-so-drawer { width: 100vw; }
  .single-so-header,
  .single-so-content,
  .single-so-footer { padding: 14px; }
  .single-so-entry {
    grid-template-columns: 18px minmax(0, 1fr);
  }
  .single-so-input {
    grid-column: 2;
    width: 140px;
  }
  .single-so-footer {
    flex-direction: column;
    align-items: stretch;
  }
}
.single-so-alternate-section {
  border-color: #c8dff1;
  background: #f8fbff;
}
.single-so-alternate-list {
  display: grid;
  gap: 8px;
}
.single-so-alternate-option {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto 22px;
  align-items: center;
  gap: 15px;
  width: 100%;
  padding: 12px;
  text-align: left;
  border: 1px solid #dce6ef;
  border-radius: 9px;
  background: white;
  color: #254563;
  cursor: pointer;
}
.single-so-alternate-option.selected {
  border-color: #2184c7;
  background: #eef7ff;
}
.single-so-alternate-option:disabled {
  opacity: .48;
  cursor: not-allowed;
}
.single-so-alternate-option strong {
  display: block;
  font-size: 13px;
  color: #174b7d;
}
.single-so-alternate-option small {
  display: block;
  font-size: 10px;
  color: #71859b;
  margin-top: 4px;
}
.single-so-alternate-option i {
  color: #1678bd;
  font-size: 18px;
}
.single-so-alternate-help {
  margin: 10px 0 0;
  color: #71859b;
  font-size: 11px;
}
.single-so-review-qty {
  display: grid;
  text-align: right;
  gap: 4px;
}
.single-so-review-qty small {
  font-size: 10px;
  color: #71859b;
}
@media (max-width: 650px) {
  .single-so-alternate-option {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 10px;
  }
}
</style>