<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue';

const props = defineProps({
  itemId: { type: [Number, String], required: true },
  stage: { type: String, required: true },
  label: { type: String, required: true },
  allowStage: { type: Boolean, required: true },
  revision: { type: Object, required: true },
  saveAction: { type: Function, required: true },
  refresh: { type: Function, required: true },
  previewUrl: { type: String, default: '' },
  showUnavailable: { type: Boolean, default: false }
});

const emit = defineEmits(['availability']);
const preview = ref(null);
const loading = ref(false);
const saving = ref(false);
const error = ref('');
const notice = ref('');
const selected = ref(null);
const quantity = ref('');
const reason = ref('');
const fieldId = computed(() => 'fg-revert-' + props.stage);
let previewRequest = 0;

const reversibleQty = computed(() => {
  if (!preview.value) return 0;
  return preview.value.normal.reversible_qty ||
    preview.value.transfers.reduce((total, movement) => total + movement.reversible_qty, 0);
});

const hasStageAction = computed(() => props.allowStage && preview.value?.normal.eligible === true);
const hasAction = computed(() => hasStageAction.value ||
  preview.value?.transfers.some(movement => movement.reversible_qty > 0 && !movement.reason) === true
);
// NMTG_REVERT_STABLE_AVAILABILITY_V1
let lastAvailability = null;
watch([hasAction, loading], () => {
  if (loading.value && lastAvailability === true) return;
  if (!preview.value && lastAvailability !== null) return;
  if (hasAction.value === lastAvailability) return;
  lastAvailability = hasAction.value;
  emit('availability', hasAction.value);
}, { immediate: true });
onBeforeUnmount(() => { previewRequest++; });

const currentMovement = computed(() =>
  preview.value?.transfers.find(movement => movement.id === selected.value?.id)
);
const canSubmit = computed(() => Boolean(selected.value &&
  (selected.value.id
    ? currentMovement.value && !currentMovement.value.reason &&
      Number.isSafeInteger(Number(quantity.value)) && Number(quantity.value) > 0 &&
      Number(quantity.value) <= currentMovement.value.reversible_qty
    : hasStageAction.value)
));

function displayQty(value) {
  return value == null ? 'Unverified' : value + ' Nos.';
}

async function readPreview(itemId, stage, requestId = '') {
  const query = new URLSearchParams({ stage });
  if (requestId) query.set('request_id', requestId);
  const url = props.previewUrl || '/api/dispatch-fg-stage/revert-preview/' + itemId;
  const response = await fetch(url + '?' + query, {
    credentials: 'same-origin',
    cache: 'no-store'
  });
  const data = await response.json();
  if (!response.ok || !data.success) throw new Error(data.error || 'Unable to check reversal eligibility.');
  return data;
}

// NMTG_REVERT_NO_FLICKER_V1
let previewKey = '';
async function loadPreview() {
  const key = String(props.itemId) + '|' + props.stage;
  if (loading.value && key === previewKey) return;
  const request = ++previewRequest;
  loading.value = true;
  if (key !== previewKey) preview.value = null;
  previewKey = key;
  try {
    const result = await readPreview(props.itemId, props.stage);
    if (request === previewRequest) preview.value = result;
  } catch (err) {
    if (request === previewRequest) error.value = err.message || 'Unable to check reversal eligibility.';
  } finally {
    if (request === previewRequest) loading.value = false;
  }
}

function selectReversal(movement) {
  selected.value = movement;
  quantity.value = movement.id ? movement.reversible_qty : '';
  reason.value = '';
  error.value = '';
  notice.value = '';
}

function cancel() {
  selected.value = null;
  quantity.value = '';
  reason.value = '';
}

watch(() => [props.itemId, props.stage], () => {
  cancel();
  error.value = '';
  notice.value = '';
});
let previewTimer = null;
function queuePreview() {
  if (previewTimer) clearTimeout(previewTimer);
  previewTimer = setTimeout(function () { previewTimer = null; loadPreview(); }, 120);
}
watch(() => [props.itemId, props.stage, props.revision], queuePreview, { immediate: true });

async function saveReversal() {
  if (!canSubmit.value || !reason.value.trim() || loading.value || saving.value) return;
  const itemId = props.itemId;
  const stage = props.stage;
  const movement = selected.value;
  const requestId = crypto.randomUUID();
  const body = { item_id: itemId, stage, request_id: requestId, remark: reason.value.trim() };
  if (movement.id) {
    body.movement_id = movement.id;
    body.qty = Number(quantity.value);
  }
  saving.value = true;
  error.value = '';

  try {
    await props.saveAction('/api/dispatch-fg-stage/revert', body, async () => {
      const result = await readPreview(itemId, stage, requestId);
      return result.recorded ? { success: true, recovered: true } : null;
    });
    if (props.itemId !== itemId || props.stage !== stage) return;
    cancel();
    notice.value = movement.id ? 'Returned ' + body.qty + ' Nos. to ' + movement.source + '.' : props.label + ' reverted.';
    await props.refresh();
    await loadPreview();
  } catch (err) {
    if (props.itemId !== itemId || props.stage !== stage) return;
    if (err.outcomeUnknown) {
      cancel();
      await props.refresh();
    }
    await loadPreview();
    if (props.itemId === itemId && props.stage === stage) {
      error.value = err.message || 'Unable to save the reversal.';
    }
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <section v-if="props.showUnavailable || hasAction || (props.allowStage && (preview || error)) || notice"
           class="nmtg-fgj-operation-panel nmtg-fgj-stage-panel" :aria-labelledby="fieldId">
    <h3 :id="fieldId">{{ label }} reversal</h3>
    <p v-if="loading && !preview" class="nmtg-fgj-operation-hint" role="status">Checking reversal eligibility…</p>

    <template v-else-if="preview">
      <div class="nmtg-rv-summary">
        <span>Reversible stock</span><strong>{{ displayQty(reversibleQty) }}</strong>
      </div>

      <template v-if="!selected">
        <button v-if="hasStageAction" type="button" class="nmtg-rv-btn" :disabled="saving"
                @click="selectReversal({})">
          Revert {{ label }}
        </button>
        <p v-else-if="props.allowStage" class="nmtg-rv-block">{{ preview.normal.reason }}</p>
        <p v-else-if="props.showUnavailable && !preview.transfers.length" class="nmtg-rv-block">
          Nothing available to revert.
        </p>

        <div v-for="movement in preview.transfers" :key="movement.id" class="nmtg-rv-move">
          <div class="nmtg-rv-move-head">
            <span>{{ movement.source }} &#8594; {{ movement.destination }}</span>
            <strong>{{ displayQty(movement.reversible_qty) }}</strong>
          </div>
          <p v-if="movement.reason" class="nmtg-rv-block">{{ movement.reason }}</p>
          <button v-else-if="movement.reversible_qty" type="button" class="nmtg-rv-btn" :disabled="saving"
                  @click="selectReversal(movement)">
            Return {{ movement.reversible_qty }} Nos. to {{ movement.source }}
          </button>
        </div>
      </template>

      <form v-else @submit.prevent="saveReversal">
        <template v-if="selected.id">
          <p>Return stock from {{ selected.destination }} to {{ selected.source }}.</p>
          <p v-if="!currentMovement || currentMovement.reason" class="nmtg-fgj-operation-hint">
            {{ currentMovement?.reason || 'This movement has no remaining quantity to reverse.' }}
          </p>
          <label :for="fieldId + '-qty'">Quantity to return</label>
          <input :id="fieldId + '-qty'" v-model="quantity" type="number" min="1" step="1"
                 :max="currentMovement?.reversible_qty" :disabled="saving || !currentMovement?.reversible_qty" required />
        </template>
        <p v-if="!selected.id && !hasStageAction" class="nmtg-fgj-operation-hint">
          {{ preview.normal.reason }}
        </p>
        <label :for="fieldId + '-reason'">Revert reason (required)</label>
        <textarea :id="fieldId + '-reason'" v-model="reason" :maxlength="selected.id ? 950 : 1000" rows="2"
                  :disabled="saving" required></textarea>
        <div class="nmtg-fgj-modal-actions">
          <button type="button" class="nmtg-fgj-modal-cancel" :disabled="saving" @click="cancel">Cancel</button>
          <button type="submit" class="nmtg-rv-btn"
                  :disabled="saving || !canSubmit || !reason.trim()">
            {{ saving ? 'Saving…' : 'Confirm Revert' }}
          </button>
        </div>
      </form>
    </template>
    <p v-if="error" class="nmtg-fgj-operation-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="nmtg-fgj-operation-success" role="status">{{ notice }}</p>
  </section>
</template>

<style scoped>
/* NMTG_REVERT_UI_V2 */
h3 { margin: 0 0 10px; font-size: 14px; font-weight: 800; color: #0f172a; }
.nmtg-rv-summary { display: flex; align-items: baseline; gap: 8px; margin: 0 0 12px; }
.nmtg-rv-summary span { font-size: 11px; font-weight: 700; color: #64748b; text-transform: uppercase; letter-spacing: .3px; }
.nmtg-rv-summary strong { font-size: 16px; font-weight: 800; color: #0f172a; }
.nmtg-rv-move { padding: 10px 12px; border: 1px solid #e2e8f0; border-radius: 10px; background: #fff; margin-top: 10px; }
.nmtg-rv-move-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 8px; }
.nmtg-rv-move-head span { font-size: 13px; font-weight: 700; color: #334155; }
.nmtg-rv-move-head strong { font-size: 13px; font-weight: 800; color: #0f172a; white-space: nowrap; }
.nmtg-rv-block { margin: 0; font-size: 12px; font-weight: 600; color: #b91c1c; }
.nmtg-rv-btn { display: inline-flex; align-items: center; justify-content: center; width: 100%; padding: 10px 16px; border: 0; border-radius: 9px; background: #dc2626; color: #fff; font-size: 13px; font-weight: 700; cursor: pointer; }
.nmtg-rv-btn:hover:not(:disabled) { background: #b91c1c; }
.nmtg-rv-btn:disabled { opacity: .5; cursor: not-allowed; }
form label { display: block; margin: 12px 0 5px; font-size: 12px; font-weight: 700; color: #475569; }
form input[type="number"], form textarea { width: 100%; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 9px; font-size: 14px; box-sizing: border-box; }
form p { margin: 4px 0; font-size: 13px; color: #475569; }
.nmtg-fgj-modal-actions { display: flex; gap: 10px; margin-top: 14px; }
.nmtg-fgj-modal-actions button { flex: 1; padding: 10px 16px; border-radius: 9px; font-weight: 700; font-size: 13px; cursor: pointer; }
.nmtg-fgj-modal-actions .nmtg-fgj-modal-cancel { border: 1px solid #cbd5e1; background: #fff; color: #334155; }
.nmtg-fgj-modal-actions button:disabled { opacity: .5; cursor: not-allowed; }
</style>
