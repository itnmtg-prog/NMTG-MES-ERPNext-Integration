<script setup>
defineProps({
  row: { type: Object, required: true },
  quantities: { type: Object, default: null }
});
const emit = defineEmits(['open']);
</script>

<template>
  <div class="nmtg-approval-cell nmtg-billing-chip-cell" @click.stop>
    <component
      :is="row.item_id ? 'button' : 'span'"
      :type="row.item_id ? 'button' : undefined"
      class="nmtg-rpt nmtg-billing-chip-trigger"
      :aria-label="row.item_id
        ? 'Open billing for ' + (row.so_no || row.work_order_no) + (quantities
          ? `: ${quantities.billed} billed, ${quantities.pending} pending, ${quantities.total} total SO quantity`
          : ': ' + (row.partial_billing_status_label || 'Billing Status Unavailable'))
        : undefined"
      :title="row.billing_review_reason || row.partial_billing_status_label"
      @click="row.item_id && emit('open')"
    >
      <template v-if="quantities">
        <span class="nmtg-rpt-box r" title="Already Billed Qty"><b>{{ quantities.billed }}</b></span>
        <span class="nmtg-rpt-box p" title="Pending Billing Qty"><b>{{ quantities.pending }}</b></span>
        <span class="nmtg-rpt-box t" title="Total SO Qty"><b>{{ quantities.total }}</b></span>
      </template>
      <span v-else class="nmtg-rpt-box t"><b>{{ row.partial_billing_status_label || 'Billing Status Unavailable' }}</b></span>
    </component>
    <button
      v-if="row.item_id"
      type="button"
      class="nmtg-approval-remark-view"
      title="View SO billing and history"
      :aria-label="'View SO billing and history for ' + (row.so_no || row.work_order_no)"
      @click="emit('open')"
    >
      <i class="fa fa-commenting-o" aria-hidden="true"></i>
    </button>
  </div>
</template>

<style scoped>
button.nmtg-billing-chip-trigger {
  border: 0;
  background: transparent;
  padding: 0;
  cursor: pointer;
}
.nmtg-billing-chip-cell .nmtg-rpt {
  flex-wrap: nowrap;
}
</style>
