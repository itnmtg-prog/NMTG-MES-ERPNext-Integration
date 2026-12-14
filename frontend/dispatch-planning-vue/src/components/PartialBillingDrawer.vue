<script setup>
import { computed, onMounted, ref } from 'vue';
import Drawer from 'primevue/drawer';
import Button from 'primevue/button';

const props = defineProps({ row: { type: Object, required: true } });
const emit = defineEmits(['close', 'saved']);
const details = ref(null);
const quantity = ref('');
const mode = ref('');
const transactionTerm = ref('');
const busy = ref(false);
const error = ref('');
const money = new Intl.NumberFormat('en-IN', {
  style: 'currency', currency: 'INR', maximumFractionDigits: 4
});
const number = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 4 });
const display = (value, formatter) => value == null ? '—' : formatter.format(value);
const qty = value => display(value, number);
const amount = value => display(value, money);
const confirmedQty = computed(() => mode.value === 'remaining'
  ? details.value?.eligible_remaining_qty : Number(quantity.value));
const validQty = computed(() => (mode.value === 'remaining' || /^\d+$/.test(quantity.value))
  && Number.isSafeInteger(confirmedQty.value)
  && confirmedQty.value > 0 && confirmedQty.value <= details.value?.eligible_remaining_qty);
const hasUnbilledQty = computed(() => !details.value?.fully_billed
  && details.value?.eligible_remaining_qty > 0);
const canStartBill = computed(() => details.value?.can_create_bills && hasUnbilledQty.value && details.value.can_bill);
const validTerm = computed(() => Boolean(details.value?.billing_term || transactionTerm.value));
const billAmount = computed(() => {
  if (!validQty.value || details.value?.unit_rate == null) return null;
  const [whole, fraction = ''] = String(details.value.unit_rate).split('.');
  const rateUnits = BigInt(whole + fraction.padEnd(4, '0'));
  const total = (rateUnits * BigInt(confirmedQty.value)).toString().padStart(5, '0');
  return total.slice(0, -4) + '.' + total.slice(-4);
});
const dispatchedQty = computed(() => details.value?.dispatched_qty ?? props.row.historical_dispatched_qty);
const dispatchedAmount = computed(() => dispatchedQty.value != null && details.value?.unit_rate != null
  ? Number(dispatchedQty.value) * Number(details.value.unit_rate) : null);

async function jsonRequest(url, options) {
  const response = await fetch(url, { credentials: 'same-origin', ...options });
  const data = await response.json();
  if (!response.ok || !data.success) throw new Error(data.error || 'Billing request failed.');
  return data;
}

async function load(before = null) {
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    const params = new URLSearchParams();
    if (props.row.allocation_id) params.set('allocation_id', props.row.allocation_id);
    if (before) params.set('before', before);
    const data = await jsonRequest(
      '/api/dispatch-planning/partial-billing/preview/' + props.row.item_id + '?' + params
    );
    if (before) {
      details.value.history.push(...data.history.filter(
        bill => !details.value.history.some(existing => existing.id === bill.id)
      ));
      details.value.history_before = data.history_before;
    } else {
      details.value = data;
      mode.value = '';
      quantity.value = '';
      transactionTerm.value = '';
    }
  } catch (err) {
    error.value = err.message;
  } finally {
    busy.value = false;
  }
}

async function save() {
  if (busy.value || error.value || !canStartBill.value || !validQty.value || !validTerm.value) return;
  busy.value = true;
  let uncertain = false;
  try {
    const requestId = crypto.randomUUID();
    const data = await window.ERP.saveRequest('/api/dispatch-planning/partial-billing/entries', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        item_id: props.row.item_id,
        request_id: requestId,
        allocation_id: props.row.allocation_id,
        billed_qty: confirmedQty.value,
        expected_billed_qty: details.value.billed_qty,
        expected_unit_rate: details.value.unit_rate,
        expected_billing_term: details.value.billing_term,
        billing_term: details.value.billing_term || transactionTerm.value,
        bill_remaining: mode.value === 'remaining'
      })
    }, {
      key: 'billing:' + details.value.so_no + ':' + details.value.fg_item_code,
      reconcile: async () => {
        const params = new URLSearchParams({ request_id: requestId });
        if (props.row.allocation_id) params.set('allocation_id', props.row.allocation_id);
        const saved = await jsonRequest('/api/dispatch-planning/partial-billing/preview/' + props.row.item_id + '?' + params);
        return saved.request_receipt ? { success: true, recovered: saved } : null;
      }
    });
    if (data.recovered) {
      details.value = data.recovered;
      emit('saved', {
        ...data.recovered,
        total_billed_qty: data.recovered.billed_qty,
        total_billed_amount: data.recovered.billed_amount
      });
      mode.value = '';
      quantity.value = '';
      window.ERP.toast('Billing transaction recorded.', 'success');
      return;
    }
    Object.assign(details.value, {
      billed_qty: data.total_billed_qty,
      remaining_qty: data.remaining_qty,
      billed_amount: data.total_billed_amount,
      billing_status: data.billing_status,
      billing_status_label: data.billing_status_label,
      bill_count: details.value.bill_count + 1,
      eligible_remaining_qty: data.eligible_remaining_qty,
      fully_billed: data.fully_billed,
      can_bill: data.can_bill,
      quantity_reason: data.eligible_remaining_qty ? null : 'No eligible unbilled quantity remains on this WO/SO.'
    });
    details.value.history.unshift(data.entry);
    emit('saved', data);
    mode.value = '';
    quantity.value = '';
    window.ERP?.toast('Billing transaction recorded.', 'success');
  } catch (err) {
    uncertain = Boolean(err.outcomeUnknown);
    error.value = err.message;
    window.ERP?.toast(err.message, 'error');
  } finally {
    busy.value = false;
    if (uncertain) {
      const message = error.value;
      await load();
      error.value = message;
    }
  }
}

onMounted(() => load());
</script>

<template>
  <Drawer
    :visible="true" header="SO Billing" position="right" modal
    :dismissable="!busy" :close-on-escape="!busy" :show-close-icon="!busy"
    class="nmtg-billing-drawer"
    @update:visible="visible => { if (!visible && !busy) emit('close'); }"
  >
    <p v-if="busy && !details" role="status">Loading billing details…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <Button v-if="error" label="Reload billing details" severity="secondary" :disabled="busy" @click="load()" />

    <div v-if="details" class="nmtg-billing-sections">
      <section aria-labelledby="billing-order-heading">
        <div class="nmtg-billing-section-head">
          <h2 id="billing-order-heading">Sales order</h2>
          <span class="nmtg-billing-state" :data-status="details.fully_billed ? 'YES' : details.billing_status">
            {{ details.fully_billed ? 'Fully Billed' : details.billing_status_label || details.billing_status }}
          </span>
        </div>
        <dl class="nmtg-billing-identity nmtg-billing-panel">
          <div class="nmtg-billing-customer">
            <dt>Customer</dt>
            <dd>{{ details.customer_name || 'Customer unavailable' }}</dd>
          </div>
          <div><dt>SO No.</dt><dd>{{ details.so_no || 'Unassigned' }}</dd></div>
          <div><dt>WO No.</dt><dd>{{ details.work_order_no }}</dd></div>
          <div><dt>Billing Term</dt><dd>{{ details.billing_term || 'Not set' }}</dd></div>
        </dl>
      </section>

      <section aria-labelledby="billing-summary-heading">
        <div class="nmtg-billing-section-head">
          <h2 id="billing-summary-heading">Billing summary</h2>
        </div>
        <dl class="nmtg-billing-totals">
          <div><dt>{{ details.so_qty_shared_across_wos ? 'SO Qty (shared across WOs)' : 'SO Qty' }}</dt><dd :title="details.so_qty_source">{{ qty(details.so_qty) }}</dd></div>
          <div><dt>SO Rate</dt><dd>{{ amount(details.unit_rate) }}</dd></div>
          <div><dt>Total SO Amount</dt><dd>{{ amount(details.so_amount) }}</dd></div>
          <div><dt>Already Billed Qty</dt><dd>{{ qty(details.billed_qty) }}</dd></div>
          <div><dt>Pending SO Billing Qty</dt><dd>{{ qty(details.remaining_qty) }}</dd></div>
          <div><dt>Eligible Unbilled WO Qty</dt><dd>{{ qty(details.eligible_remaining_qty) }}</dd></div>
          <div><dt>Billed Amount</dt><dd>{{ amount(details.billed_amount) }}</dd></div>
          <div><dt>Dispatched Qty</dt><dd>{{ qty(dispatchedQty) }}</dd></div>
          <div v-if="dispatchedAmount != null"><dt>Dispatched Amount</dt><dd>{{ amount(dispatchedAmount) }}</dd></div>
        </dl>
      </section>

      <ul v-if="details.warnings?.length" aria-label="Billing warnings" class="nmtg-billing-panel nmtg-billing-note">
        <li v-for="warning in details.warnings" :key="warning">{{ warning }}</li>
      </ul>

      <p v-if="!details.can_create_bills && !details.fully_billed" class="nmtg-billing-note" role="status">
        Only Admin and Sales can create bills.
      </p>

      <section v-if="details.can_create_bills && !details.fully_billed" aria-labelledby="billing-actions-heading">
        <div class="nmtg-billing-section-head">
          <h2 id="billing-actions-heading">Billing actions</h2>
        </div>
        <div class="nmtg-billing-panel">
          <p v-if="details.blocked_reason || details.quantity_reason" class="nmtg-billing-note" role="status">
            {{ details.blocked_reason || details.quantity_reason }}
          </p>
          <div v-if="hasUnbilledQty && !mode" class="nmtg-billing-actions">
            <Button label="Make Bill" :disabled="busy || !!error || !canStartBill" @click="mode = 'partial'" />
            <Button label="Bill Remaining" severity="secondary"
              :disabled="busy || !!error || !canStartBill" @click="mode = 'remaining'" />
          </div>
          <form v-if="canStartBill && mode" class="nmtg-billing-form" @submit.prevent="save">
            <label v-if="mode === 'partial'">
              Bill Qty (Nos.)
              <input v-model="quantity" inputmode="numeric" pattern="[0-9]+" required :disabled="busy"
                aria-describedby="billing-qty-limit" />
            </label>
            <p v-if="mode === 'partial'" id="billing-qty-limit" class="nmtg-billing-note">
              Up to {{ qty(details.eligible_remaining_qty) }} Nos. can be billed.
            </p>
            <p v-if="mode === 'remaining'">Record the remaining <strong>{{ qty(details.eligible_remaining_qty) }} Nos.</strong> for {{ details.so_no }}?</p>
            <label v-if="!details.billing_term">
              Billing term for this bill
              <select v-model="transactionTerm" required :disabled="busy">
                <option value="">Select PI or CR</option>
                <option value="PI">PI</option>
                <option value="CR">CR</option>
              </select>
            </label>
            <div class="nmtg-billing-quote"><span>Bill Amount</span><output aria-live="polite">{{ amount(billAmount) }}</output></div>
            <div class="nmtg-billing-actions">
              <Button type="submit" :label="mode === 'remaining' ? 'Confirm Bill Remaining' : 'Confirm Bill'"
                :loading="busy" :disabled="!validQty || !validTerm || !!error" />
              <Button label="Cancel" severity="secondary" :disabled="busy" @click="mode = ''; quantity = ''" />
            </div>
          </form>
        </div>
      </section>

      <section aria-labelledby="billing-history-heading">
        <div class="nmtg-billing-section-head">
          <h2 id="billing-history-heading">Billing history</h2>
        </div>
        <p v-if="!details.history.length" class="nmtg-billing-panel nmtg-billing-note">No verified transactions for this row.</p>
        <ol v-else class="nmtg-billing-history">
          <li v-for="bill in details.history" :key="bill.id" class="nmtg-billing-panel">
            <div class="nmtg-billing-transaction">
              <strong>{{ bill.bill_no }}</strong>
              <span class="nmtg-billing-transaction-amount">{{ amount(bill.billed_amount) }}</span>
            </div>
            <div class="nmtg-billing-history-meta">
              <span>{{ new Date(bill.bill_date).toLocaleDateString('en-IN', { dateStyle: 'medium', timeZone: 'UTC' }) }}</span>
              <span>{{ bill.work_order_no }}</span>
              <span>{{ bill.billing_term }}</span>
            </div>
            <p class="nmtg-billing-transaction-qty">{{ qty(bill.billed_qty) }} Nos. × {{ amount(bill.unit_rate) }}</p>
            <p class="nmtg-billing-note">Recorded by {{ bill.billed_by }}</p>
          </li>
        </ol>
        <Button v-if="details.history_before" class="nmtg-billing-more" label="Load older transactions"
          severity="secondary" :disabled="busy" @click="load(details.history_before)" />
      </section>
    </div>
  </Drawer>
</template>

<style>
.p-drawer-right .nmtg-billing-drawer.p-drawer {
  --billing-surface: var(--p-content-background, #fff);
  --billing-border: var(--p-content-border-color, #e2e8f0);
  --billing-text: var(--p-text-color, #20262d);
  --billing-muted: var(--p-text-muted-color, #526578);
  box-sizing: border-box;
  width: min(580px, 100%);
  font: 400 14px/1.45 "IBM Plex Sans", sans-serif;
  color: var(--billing-text);
  background: var(--billing-surface);
}

.nmtg-billing-drawer .p-drawer-header {
  padding: 14px 24px;
  min-height: 56px;
  border-bottom: 1px solid var(--billing-border);
}
.nmtg-billing-drawer .p-drawer-title { font-size: 18px; font-weight: 700; }
.nmtg-billing-drawer .p-drawer-content {
  box-sizing: border-box;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior-y: contain;
  padding: 20px 24px 28px;
}
.nmtg-billing-drawer .p-button { font-weight: 700; min-height: 44px; }
.nmtg-billing-sections { display: grid; gap: 24px; }
.nmtg-billing-sections > section { min-width: 0; }
.nmtg-billing-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--billing-border);
}
.nmtg-billing-section-head h2 {
  margin: 0;
  font-size: 13px;
  font-weight: 700;
  letter-spacing: .04em;
  text-transform: uppercase;
}
.nmtg-billing-panel, .nmtg-billing-totals > div {
  min-width: 0;
  padding: 14px 16px;
  border: 1px solid var(--billing-border);
  border-radius: 8px;
  background: var(--billing-surface);
  overflow-wrap: anywhere;
}
.nmtg-billing-identity {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin: 0;
}
.nmtg-billing-customer { grid-column: 1 / -1; }
.nmtg-billing-drawer dt, .nmtg-billing-quote > span {
  color: var(--billing-muted);
  font-size: 13px;
  font-weight: 600;
}
.nmtg-billing-drawer dd { margin: 4px 0 0; font-weight: 700; }
.nmtg-billing-customer dd { font-size: 16px; }
.nmtg-billing-totals {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  grid-auto-rows: 1fr;
  gap: 10px;
  margin: 0;
}
.nmtg-billing-totals dd, .nmtg-billing-quote output {
  font-size: 19px;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
}
.nmtg-billing-note { margin: 0; color: var(--billing-muted); }
.nmtg-billing-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.nmtg-billing-form { display: grid; gap: 12px; }
.nmtg-billing-form p { margin: 0; }
.nmtg-billing-form label, .nmtg-billing-quote { display: grid; gap: 5px; font-weight: 700; }
.nmtg-billing-form input {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  min-height: 40px;
  color: inherit;
  background: var(--p-form-field-background, var(--billing-surface));
  border: 1px solid var(--billing-border);
  border-radius: 6px;
  font: inherit;
}
.nmtg-billing-history { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }
.nmtg-billing-history li { display: grid; gap: 6px; }
.nmtg-billing-transaction {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, max-content);
  align-items: baseline;
  gap: 10px 14px;
}
.nmtg-billing-transaction strong { min-width: 0; overflow-wrap: anywhere; }
.nmtg-billing-transaction-amount { font-size: 17px; font-weight: 700; font-variant-numeric: tabular-nums; }
.nmtg-billing-history-meta { display: flex; flex-wrap: wrap; gap: 4px 14px; color: var(--billing-muted); font-size: 13px; }
.nmtg-billing-transaction-qty { margin: 0; font-variant-numeric: tabular-nums; }
.nmtg-billing-more { margin-top: 10px; }
.nmtg-billing-state {
  padding: 3px 9px;
  border: 1px solid var(--billing-border);
  border-radius: 6px;
  font-size: 12px;
  font-weight: 700;
}
.nmtg-billing-state[data-status="YES"] { background: color-mix(in srgb, #24a37a 20%, var(--billing-surface)); }
.nmtg-billing-state[data-status="PARTIAL"] { background: color-mix(in srgb, #3986da 22%, var(--billing-surface)); }
.nmtg-billing-state[data-status="Review"] { background: color-mix(in srgb, #e0a535 24%, var(--billing-surface)); }

@media (max-width: 430px) {
  .nmtg-billing-drawer .p-drawer-header, .nmtg-billing-drawer .p-drawer-content {
    padding-inline: 16px;
  }
  .nmtg-billing-identity { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .nmtg-billing-totals, .nmtg-billing-transaction { grid-template-columns: minmax(0, 1fr); }
  .nmtg-billing-totals { grid-auto-rows: auto; }
  .nmtg-billing-transaction { row-gap: 4px; }
  .nmtg-billing-actions > .p-button { flex: 1 1 130px; }
}
</style>
