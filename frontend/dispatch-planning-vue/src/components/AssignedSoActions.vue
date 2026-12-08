<script setup>
import vTooltip from 'primevue/tooltip';

const props = defineProps({
  row: { type: Object, required: true },
  canAssign: Boolean,
});
const emit = defineEmits(['open', 'assign']);
const actions = [
  { mode: 'edit', label: 'Edit Assigned SO', icon: 'pi-pencil' },
  { mode: 'cancel', label: 'Cancel SO Assignment', icon: 'pi-times' },
];
function reason(action) {
  const access = props.row.assignment_actions;
  if (access?.model === 'job_card_link') {
    return action.mode === 'cancel'
      ? access.cancel_disabled_reason ?? access.disabled_reason
      : access.disabled_reason;
  }
  return access?.disabled_reason
    || (!props.row.allocation_id && access ? 'No separate JMS allocation is available.' : '');
}
</script>

<template>
  <div class="nmtg-actions dispatch-so-row-actions" @click.stop>
    <button v-if="canAssign && row.allocation_kind === 'Advance Plan' && Number(row.allocation_qty) > 0 && !row.allocation_error"
            type="button" title="Assign SO" aria-label="Assign SO" @click="emit('assign')">
      <i class="pi pi-plus" aria-hidden="true"></i>
    </button>
    <template v-if="row.assignment_actions && row.allocation_kind !== 'Advance Plan'">
      <span v-for="action in actions" :key="action.mode" class="dispatch-so-action-trigger"
            :tabindex="reason(action) ? 0 : undefined" :title="reason(action) || undefined"
            :aria-label="reason(action) ? `${action.label} ${row.so_no}. ${reason(action)}` : undefined"
            v-tooltip.left.focus="reason(action)">
        <button type="button" :title="reason(action) ? undefined : action.label" :disabled="Boolean(reason(action))"
                :aria-label="`${action.label} ${row.so_no}`" :class="{ 'nmtg-action-danger': action.mode === 'cancel' }"
                @click="emit('open', action.mode)">
          <i class="pi" :class="action.icon" aria-hidden="true"></i>
        </button>
      </span>
    </template>
  </div>
</template>

<style scoped>
.dispatch-so-row-actions { display: flex; gap: 4px; align-items: center; justify-content: center; }
.dispatch-so-action-trigger { display: inline-flex; }
.dispatch-so-row-actions button { display: inline-grid; place-items: center; }
.dispatch-so-row-actions button:disabled { pointer-events: none; }
.dispatch-so-action-trigger[tabindex] { cursor: not-allowed; }
</style>
