<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import Button from 'primevue/button';
import Drawer from 'primevue/drawer';
import InputText from 'primevue/inputtext';
import Select from 'primevue/select';
import Textarea from 'primevue/textarea';

const props = defineProps({ mode: String, allocationId: [String, Number], nativeItemId: Number, wo: String });
const emit = defineEmits(['close', 'saved']);
const root = '/api/dispatch-planning';
const native = Boolean(props.nativeItemId);
const allocation = native ? root + '/native-so-assignments/' + props.nativeItemId
  : root + '/so-allocations/' + props.allocationId;
const editMode = props.mode === 'edit';
const historyMode = ref(props.mode === 'history');
const title = computed(() => historyMode.value ? 'Assignment History' : editMode ? 'Edit Assigned SO — Transfer Quantity' : 'Cancel SO Assignment');
const details = ref(null);
const customer = ref(null);
const destination = ref(null);
const customers = ref([]);
const options = ref([]);
const qty = ref('');
const reason = ref('');
const remarks = ref('');
const confirmed = ref(false);
const loading = ref(true);
const loadingOptions = ref(false);
const saving = ref(false);
const error = ref('');
const optionsError = ref('');
const validationError = ref('');
const validation = ref(null);
const history = ref([]);
const selected = computed(() => options.value.find(line => line.id === destination.value));
let sequence = 0;
let optionSequence = 0;
let timer;
let active = true;

const allowed = computed(() => details.value?.can_edit && details.value.eligible);
const qtyValid = computed(() => /^\d+$/.test(String(qty.value)) && Number.isSafeInteger(Number(qty.value)) && Number(qty.value) > 0);
const canSave = computed(() => allowed.value && !saving.value && reason.value.trim()
  && (editMode ? !!validation.value?.valid
    : confirmed.value && (native ? !!validation.value : !!remarks.value.trim())));
const qtyDisplay = value => value == null ? 'Unavailable' : String(value);

async function fetchJson(url, opts = {}) {
  const response = await fetch(url, { credentials:'same-origin', cache:'no-store', ...opts });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.success) throw new Error(data.error || 'The assignment service is unavailable. Try again.');
  return data;
}

function headers() {
  return { 'Content-Type':'application/json', 'X-CSRF-Token':details.value?.csrf || '' };
}

async function loadHistory() {
  loading.value = true;
  error.value = '';
  try {
    const url = native ? allocation + '/history'
      : root + '/so-assignment-history?' + new URLSearchParams({ wo:props.wo });
    history.value = (await fetchJson(url)).changes;
  } catch (err) {
    error.value = err.message;
  } finally {
    loading.value = false;
  }
}

async function loadDetails() {
  loading.value = true;
  error.value = '';
  validation.value = null;
  validationError.value = '';
  try {
    const data = await fetchJson(allocation + (native ? '/cancellation' : '/assignment'));
    details.value = native ? {
      ...data, can_edit:true,
      assignment:{so_no:data.so_no,customer_name:data.customer_name,
        original_qty:data.original_qty,qty:data.assigned_qty}
    } : data;
    qty.value = native && !editMode && data.releasable_qty ? String(data.releasable_qty) : '';
    if (editMode && allowed.value) {
      await loadOptions(customer.value);
    }
  } catch (err) {
    error.value = err.message;
  } finally {
    loading.value = false;
  }
}

async function loadOptions(currentCustomer) {
  const request = ++optionSequence;
  loadingOptions.value = true;
  optionsError.value = '';
  options.value = [];
  try {
    const data = await fetchJson(allocation + '/destinations?' + new URLSearchParams({ customer:currentCustomer || '' }));
    if (!active || request !== optionSequence) return;
    customers.value = data.customers;
    options.value = data.options.map(line => ({
      ...line, label:native ? line.so_no : `${line.so_no} · row ${line.source_row} · ${line.remaining} available`,
    }));
  } catch (err) {
    if (active && request === optionSequence) optionsError.value = err.message;
  } finally {
    if (active && request === optionSequence) loadingOptions.value = false;
  }
}

watch(customer, value => {
  destination.value = null;
  if (allowed.value) loadOptions(value);
});

watch([customer, destination, qty], () => {
  clearTimeout(timer);
  const request = ++sequence;
  validation.value = null;
  validationError.value = '';
  if (!editMode || !allowed.value || !destination.value) return;
  if (!qtyValid.value) {
    validationError.value = 'Enter a positive whole number to transfer.';
    return;
  }
  timer = setTimeout(async () => {
    try {
      const data = await fetchJson(allocation + '/validate', {
        method:'POST', headers:headers(),
        body:JSON.stringify({ destination_id:destination.value, customer:customer.value,
          qty:qty.value, version:details.value.version }),
      });
      if (active && request === sequence) validation.value = data;
    } catch (err) {
      if (active && request === sequence) validationError.value = err.message;
    }
  }, 180);
});

watch([qty,reason], () => {
  if (!native || editMode) return;
  clearTimeout(timer);
  const request = ++sequence;
  validation.value = null;
  validationError.value = '';
  if (!allowed.value || !qtyValid.value || !reason.value.trim()) return;
  timer = setTimeout(async () => {
    try {
      const data = await fetchJson(allocation + '/validate', {
        method:'POST', headers:headers(), body:JSON.stringify({
          qty:qty.value, reason:reason.value.trim(), version:details.value.version
        })
      });
      if (active && request === sequence) validation.value = data;
    } catch (err) {
      if (active && request === sequence) validationError.value = err.message;
    }
  }, 180);
});

async function save() {
  if (!canSave.value) return;
  saving.value = true;
  error.value = '';
  try {
    const requestId = crypto.randomUUID();
    const payload = {
      version:details.value.version, request_id:requestId,
      reason:reason.value.trim(), remarks:remarks.value.trim(),
      ...(editMode ? { destination_id:destination.value, customer:customer.value, qty:qty.value, destination_version:validation.value.destination_version }
        : { confirmed:confirmed.value, ...(native ? {qty:qty.value} : {}) }),
    };
    const result = await window.ERP.saveRequest(
      allocation + (editMode ? '/assignment' : '/cancel'),
      { method:editMode ? 'PUT' : 'POST', credentials:'same-origin', headers:headers(), body:JSON.stringify(payload) },
      { key:'assigned-so:' + allocation, reconcile:async () => {
        const stored = await fetchJson(allocation + '/history?' + new URLSearchParams({ request_id:requestId }));
        return stored.changes[0]?.result || null;
      } },
    );
    emit('saved',result);
  } catch (err) {
    error.value = err.message;
    validation.value = null;
    confirmed.value = false;
  } finally {
    saving.value = false;
  }
}

onMounted(historyMode.value ? loadHistory : loadDetails);
onBeforeUnmount(() => { active = false; clearTimeout(timer); });
</script>

<template>
  <Drawer :visible="true" :header="title" position="right" modal class="assigned-so-drawer"
          style="width: min(36rem, 100vw); box-sizing: border-box"
          :dismissable="!saving" :close-on-escape="!saving" :show-close-icon="!saving"
          @update:visible="visible => { if (!visible && !saving) emit('close'); }">
    <p v-if="loading" role="status">Loading {{ historyMode ? 'assignment history' : 'assignment' }}…</p>
    <p v-if="error" class="assignment-error" role="alert">{{ error }}</p>
    <Button v-if="error && !historyMode" label="Reload assignment" text
            :disabled="loading || saving" @click="loadDetails" />

    <section v-if="historyMode" aria-label="Assignment history">
      <Button v-if="details" label="Back to assignment" text size="small" @click="historyMode=false; error=''" />
      <p v-if="!loading && !history.length">No assignment changes found.</p>
      <ol v-else class="assignment-history">
        <li v-for="entry in history" :key="entry.id" class="assignment-panel">
          <strong>{{ entry.operation === 'transfer' ? 'Transferred' : 'Cancelled' }} · {{ entry.work_order_no }}</strong>
          <div>{{ entry.before_assignment.so_no }} · {{ entry.before_assignment.customer_name }}
            · {{ entry.before_assignment.qty }} Nos.</div>
          <div v-if="entry.result.transfer">
            Source {{ entry.result.transfer.source_before }} → {{ entry.result.transfer.source_after }} Nos.
            · {{ entry.result.transfer.destination_so }} ({{ entry.result.transfer.destination_customer }})
            {{ entry.result.transfer.destination_before }} → {{ entry.result.transfer.destination_after }} Nos.
          </div>
          <div v-else>Returned to Advance Plan · {{ entry.result.returned_qty }} Nos.</div>
          <p>{{ entry.reason }}</p><p v-if="entry.remarks">{{ entry.remarks }}</p>
          <small>{{ entry.changed_by }} · {{ entry.changed_at }}</small>
        </li>
      </ol>
    </section>

    <form v-else-if="details" class="assigned-so-form" @submit.prevent="save">
      <section aria-labelledby="assignment-current">
        <div class="assignment-section-heading"><h2 id="assignment-current">Current Assignment</h2>
          <Button label="History" text size="small" type="button" :disabled="saving" @click="historyMode=true; loadHistory()" />
        </div>
        <dl class="assignment-panel assignment-summary">
          <div><dt>SO Number</dt><dd>{{ details.assignment.so_no }}</dd></div>
          <div><dt>Customer</dt><dd>{{ details.assignment.customer_name }}</dd></div>
          <div><dt>Work Order</dt><dd>{{ details.work_order_no }}</dd></div>
          <div><dt>FG Item Code</dt><dd>{{ details.fg_code }}</dd></div>
          <div class="assignment-wide"><dt>FG Description / Size</dt><dd>{{ details.description }}{{ details.size ? ' · ' + details.size : '' }}</dd></div>
          <div v-if="!native"><dt>Original SO Quantity</dt><dd>{{ qtyDisplay(details.assignment.original_qty) }}</dd></div>
          <div><dt>Allocated Qty</dt><dd>{{ qtyDisplay(details.assignment.qty) }}</dd></div>
          <div v-if="native"><dt>Releasable Quantity</dt><dd>{{ qtyDisplay(details.releasable_qty) }}</dd></div>
          <div><dt>Already Billed</dt><dd>{{ qtyDisplay(details.billed_qty) }}</dd></div>
          <div><dt>Already Dispatched</dt><dd>{{ qtyDisplay(details.dispatched_qty) }}</dd></div>
          <div v-if="Number(details.historical_dispatched_qty) > 0"><dt>Historical Dispatch Qty</dt><dd>{{ details.historical_dispatched_qty }}</dd></div>
        </dl>
        <p v-if="!details.can_edit" role="status">Your access permits viewing only.</p>
        <ul v-if="details.restrictions.length" class="assignment-error" role="alert">
          <li v-for="restriction in details.restrictions" :key="restriction">{{ restriction }}</li>
        </ul>
      </section>

      <section v-if="editMode" aria-labelledby="assignment-new">
        <h2 id="assignment-new">Transfer To</h2>
        <fieldset :disabled="!allowed || saving" class="assignment-panel">
          <label for="assignment-customer">Destination Customer</label>
          <Select input-id="assignment-customer" v-model="customer" :options="customers" filter
                  placeholder="Select a customer" :loading="loadingOptions" />
          <label for="assignment-destination">Destination SO Number</label>
          <Select input-id="assignment-destination" v-model="destination" :options="options" option-label="label"
                  option-value="id" filter placeholder="Select an eligible SO" :disabled="!customer || loadingOptions"
                  :loading="loadingOptions" />
          <p v-if="optionsError" role="alert" class="assignment-error">{{ optionsError }}
            <button type="button" @click="loadOptions(customer)">Retry</button>
          </p>
          <dl v-if="selected && !native" class="assignment-summary">
            <div><dt>Destination Original SO Quantity</dt><dd>{{ qtyDisplay(selected.original_qty) }}</dd></div>
            <div><dt>Remaining Allocatable Quantity</dt><dd>{{ selected.remaining }} Nos.</dd></div>
          </dl>
          <label for="assignment-qty">Quantity to Transfer</label>
          <InputText id="assignment-qty" v-model="qty" inputmode="numeric" autocomplete="off" />
          <label for="assignment-reason">Transfer Reason</label>
          <InputText id="assignment-reason" v-model="reason" maxlength="160" required />
        </fieldset>
        <div v-if="validation || validationError" class="assignment-panel assignment-validation" aria-live="polite">
          <h3>Validation Summary</h3>
          <p v-if="validationError" class="assignment-error">{{ validationError }}</p>
          <ul v-if="validation">
            <li v-for="check in validation.checks" :key="check.message" :class="{ 'assignment-error':!check.ok }">
              <i :class="check.ok ? 'pi pi-check' : 'pi pi-exclamation-circle'" aria-hidden="true"></i>
              {{ check.message }}
            </li>
          </ul>
          <dl v-if="native && validation?.transfer" class="assignment-summary" aria-label="Destination Sales Due">
            <div><dt>Sales Due Quantity</dt><dd>{{ validation.transfer.sales_due?.quantity ?? 'Unknown' }}</dd></div>
            <div><dt>Sales Due Remaining</dt><dd>{{ validation.transfer.sales_due?.remaining ?? 'Unknown' }}</dd></div>
            <div><dt>Sales Due Delivery Date</dt><dd>{{ validation.transfer.sales_due?.delivery_date ?? 'Unknown' }}</dd></div>
          </dl>
          <dl v-if="validation?.transfer" class="assignment-comparison" aria-label="Transfer before and after">
            <div class="assignment-comparison-heading"><span>Quantity</span><span>Before</span><span>After</span></div>
            <div><dt>Source SO allocation</dt><dd>{{ validation.transfer.source_before }}</dd><dd>{{ validation.transfer.source_after }}</dd></div>
            <div><dt>Destination SO allocation</dt><dd>{{ validation.transfer.destination_before }}</dd><dd>{{ validation.transfer.destination_after }}</dd></div>
            <div><dt>Total WO allocated</dt><dd>{{ validation.transfer.wo_before }}</dd><dd>{{ validation.transfer.wo_after }}</dd></div>
          </dl>
        </div>
      </section>

      <section v-else-if="native" aria-labelledby="native-cancellation-impact">
        <h2 id="native-cancellation-impact">Cancellation Impact</h2>
        <fieldset :disabled="!allowed || saving" class="assignment-panel">
          <label for="native-release-qty">Quantity to Release</label>
          <InputText id="native-release-qty" v-model="qty" inputmode="numeric" autocomplete="off" />
          <label for="assignment-reason">Cancellation Reason</label>
          <InputText id="assignment-reason" v-model="reason" maxlength="160" required />
          <label class="assignment-confirm"><input type="checkbox" v-model="confirmed" />
            Confirm release of this JMS allocation
          </label>
        </fieldset>
        <p v-if="validationError" class="assignment-error" role="alert">{{ validationError }}</p>
        <dl v-if="validation" class="assignment-comparison" aria-label="Cancellation before and after">
          <div class="assignment-comparison-heading"><span>Quantity</span><span>Before</span><span>After</span></div>
          <div><dt>Native SO allocated</dt><dd>{{ validation.assigned_before }}</dd><dd>{{ validation.assigned_after }}</dd></div>
          <div><dt>Advance Plan available</dt><dd>{{ validation.advance_before }}</dd><dd>{{ validation.advance_after }}</dd></div>
          <div><dt>Released to</dt><dd></dd><dd>Advance Plan</dd></div>
        </dl>
      </section>

      <section v-else aria-labelledby="assignment-impact">
        <h2 id="assignment-impact">Impact Summary</h2>
        <dl class="assignment-panel assignment-summary">
          <div><dt>Assignment Qty Released</dt><dd>{{ details.return_to_advance }} Nos.</dd></div>
          <div><dt>Returning to Advance Plan</dt><dd>{{ details.return_to_advance }} Nos.</dd></div>
          <div><dt>Other Assigned Qty</dt><dd>{{ details.remaining_assigned }} Nos.</dd></div>
          <div><dt>Original SO Source Qty Released</dt><dd>{{ details.original_source_release }} Nos.</dd></div>
        </dl>
        <p>JMS releases this reservation and retains its history. Billing, production and dispatch records remain intact. The original Sales Order and source line stay active.</p>
        <fieldset :disabled="!allowed || saving" class="assignment-panel">
          <label for="assignment-reason">Cancellation Reason</label>
          <InputText id="assignment-reason" v-model="reason" maxlength="160" required />
          <label for="assignment-remarks">Remarks</label>
          <Textarea id="assignment-remarks" v-model="remarks" maxlength="600" rows="2" required />
          <label class="assignment-confirm"><input type="checkbox" v-model="confirmed" />
            Confirm release of this JMS allocation
          </label>
        </fieldset>
      </section>

      <div class="assignment-footer">
        <Button :label="editMode ? 'Close' : 'Back'" severity="secondary" outlined :disabled="saving" @click="emit('close')" />
        <Button :label="editMode ? 'Confirm Quantity Transfer' : native ? 'Confirm Cancellation' : 'Confirm Cancel'" type="submit"
                :severity="editMode ? undefined : 'danger'" :disabled="!canSave" :loading="saving" />
      </div>
    </form>
  </Drawer>
</template>

<style scoped>
:global(.assigned-so-drawer.p-drawer) {
  font-family: "IBM Plex Sans", sans-serif;
}
:global(.assigned-so-drawer .p-drawer-content) { padding-inline: clamp(.75rem, 3vw, 1.5rem); overflow-y: auto }
.assigned-so-form, fieldset, .assignment-history { display:grid; gap:.75rem }
section, fieldset, .assignment-summary > div { min-width:0 }
section h2, h3 { margin:.25rem 0 .5rem; font-size:.95rem; font-weight:700 }
.assignment-panel { padding:.8rem; border:1px solid var(--p-content-border-color); border-radius:.55rem; margin:0 }
.assignment-summary { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:.5rem 1rem; overflow-wrap:anywhere }
.assignment-wide { grid-column:1 / -1 }
dt, small { font-size:.8rem; color:var(--p-text-muted-color) }
dd { font-weight:600; margin:.15rem 0 0 }
fieldset { margin-top:.5rem }
fieldset > :is(input, textarea, :deep(.p-select)) { box-sizing:border-box; min-width:0; width:100% }
.assignment-error { color:var(--p-red-600); overflow-wrap:anywhere }
:global(html.jms-dark-theme) .assignment-error { color:var(--p-red-300) }
.assignment-validation { margin-top:.6rem }
.assignment-validation ul { padding-inline-start:1rem }
.assignment-footer { display:flex; justify-content:flex-end; gap:.6rem; margin-block:.5rem }
.assignment-section-heading { display:flex; gap:.5rem; align-items:center; justify-content:space-between }
.assignment-comparison { margin-block:.75rem 0; }
.assignment-comparison > div { display:grid; grid-template-columns:minmax(0,1fr) 4rem 4rem; align-items:center; gap:.25rem; padding:.45rem 0; border-top:1px solid var(--p-content-border-color) }
.assignment-comparison dd, .assignment-comparison-heading > :not(:first-child) { text-align:center }
.assignment-comparison-heading { font-weight:600; font-size:.8rem }
.assignment-history { list-style:none; margin:0; padding:0 }
.assignment-history li { overflow-wrap:anywhere }
.assignment-history p { margin:.25rem 0 }
.assignment-confirm { display:flex; align-items:center; gap:.5rem }
@media (max-width:360px) { .assignment-footer { flex-wrap:wrap } }
</style>
