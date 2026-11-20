<script setup lang="ts">
import { ref } from 'vue'
import { Check, MessageSquare, RotateCcw } from 'lucide-vue-next'
import PersonIdentity from './PersonIdentity.vue'
import { MINUTES, optionLabel } from '../utils'
import type { Entry, Person } from '../types'
defineProps<{ people: Person[]; entries: Record<string, Entry>; disabled: boolean; dirtyIds: string[]; readOnly?: boolean }>()
const emit = defineEmits<{ update: [id: string, changes: Partial<Entry>] }>()
const noteId = ref<string | null>(null)
const selectMinutes = (event: Event) => Number((event.target as HTMLSelectElement).value)
</script>
<template>
  <div class="table-scroll attendance-scroll">
    <table class="data-table attendance-table">
      <thead><tr><th class="person-column" scope="col">Person</th><th scope="col">Department</th><th scope="col">Attendance</th><th scope="col"><span class="green-text">+</span> Overtime</th><th scope="col"><span class="amber-text">−</span> Short leave</th><th class="actions-column" scope="col"><span class="sr-only">Row actions</span></th></tr></thead>
      <tbody>
        <template v-for="person in people" :key="person.id">
          <tr :class="{ 'changed-row': dirtyIds.includes(person.id), 'absent-row': entries[person.id]?.status === 'absent' }">
            <td><PersonIdentity :id="person.id" :name="person.name" /></td>
            <td><span class="department-label">{{ person.department }}</span></td>
            <td><div class="status-control" :aria-label="`Attendance for ${person.name}`" role="group">
              <button type="button" class="status-button present" :class="{ selected: entries[person.id]?.status === 'present' }" :aria-pressed="entries[person.id]?.status === 'present'" :aria-label="`Present: ${person.name}`" :disabled="disabled || readOnly" @click="emit('update', person.id, { status: 'present' })"><span class="selection-square"><Check v-if="entries[person.id]?.status === 'present'" :size="11" :stroke-width="3" /></span>Present</button>
              <button type="button" class="status-button absent" :class="{ selected: entries[person.id]?.status === 'absent' }" :aria-pressed="entries[person.id]?.status === 'absent'" :aria-label="`Absent: ${person.name}`" :disabled="disabled || readOnly" @click="emit('update', person.id, { status: 'absent' })"><span class="selection-square"><Check v-if="entries[person.id]?.status === 'absent'" :size="11" :stroke-width="3" /></span>Absent</button>
            </div></td>
            <td><select class="time-select overtime-select" :aria-label="`Overtime for ${person.name}`" :disabled="disabled || readOnly || entries[person.id]?.status !== 'present'" :value="entries[person.id]?.overtime_minutes || 0" @change="emit('update', person.id, { overtime_minutes: selectMinutes($event) })"><option v-for="minutes in MINUTES" :key="minutes" :value="minutes">{{ optionLabel(minutes, '+') }}</option></select></td>
            <td><select class="time-select leave-select" :aria-label="`Short leave for ${person.name}`" :disabled="disabled || readOnly || entries[person.id]?.status !== 'present'" :value="entries[person.id]?.short_leave_minutes || 0" @change="emit('update', person.id, { short_leave_minutes: selectMinutes($event) })"><option v-for="minutes in MINUTES" :key="minutes" :value="minutes">{{ optionLabel(minutes, '−') }}</option></select></td>
            <td><div class="row-actions"><button class="icon-button note-button" :class="{ 'has-note': entries[person.id]?.notes }" :aria-label="`Notes for ${person.name}`" :aria-expanded="noteId === person.id" :title="entries[person.id]?.notes || (readOnly ? 'View attendance note' : 'Add a note')" :disabled="disabled || !entries[person.id]?.status" @click="noteId = noteId === person.id ? null : person.id"><MessageSquare :size="16" /></button><button class="icon-button" :aria-label="`Clear attendance for ${person.name}`" title="Clear back to Unmarked" :disabled="disabled || readOnly || !entries[person.id]?.status" @click="emit('update', person.id, { status: null })"><RotateCcw :size="15" /></button></div></td>
          </tr>
          <tr v-if="noteId === person.id" class="note-row"><td colspan="6"><div class="note-editor"><label :for="`note-${person.id}`">Note for {{ person.name }}</label><input :id="`note-${person.id}`" type="text" maxlength="300" placeholder="Optional reason or attendance note" :readonly="readOnly" :disabled="disabled || !entries[person.id]?.status" :value="entries[person.id]?.notes || ''" @input="emit('update', person.id, { notes: ($event.target as HTMLInputElement).value })" /><span>{{ entries[person.id]?.notes.length || 0 }}/300</span><button class="text-button" @click="noteId = null">Done</button></div></td></tr>
        </template>
      </tbody>
    </table>
  </div>
</template>
