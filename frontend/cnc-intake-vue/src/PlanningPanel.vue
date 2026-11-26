<script setup lang="ts">
import {ref,computed} from 'vue';
import Dialog from 'primevue/dialog';
import Select from 'primevue/select';
import Button from 'primevue/button';
import {notifyPlanning} from './usePlanning';
import type {Job,Machine,Operator} from './types';
const props=defineProps<{machineId?:number; jobs:Job[];machines:(Machine&{label:string;search:string})[];operators:(Operator&{label:string;search:string})[]}>();
const emit=defineEmits<{(e:'close'):void;(e:'saved'):void}>();
const jobs=ref([...props.jobs].sort((a,b)=>(a.assignment?.machine_sequence??99999)-(b.assignment?.machine_sequence??99999)));
const first=props.jobs[0]?.assignment;
function common(key:string,fallback:any){const values=props.jobs.map(j=>(j.assignment as any)?.[key]);return values.every(v=>v===values[0])?(values[0]??fallback):fallback}
const date=ref<string>(common('plan_date',new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())));
const shift=ref<string>(common('shift_name','Shift 1'));
const machine=ref<number|null>(props.machineId??common('machine_id',null)),operator=ref<number|null>(common('operator_master_id',null));
const saving=ref(false),error=ref('');
const valid=computed(()=>date.value&&shift.value&&props.machines.some(m=>m.id===machine.value)&&props.operators.some(o=>o.id===operator.value)&&jobs.value.length<=200);
function move(index:number,delta:number){const list=[...jobs.value];[list[index],list[index+delta]]=[list[index+delta],list[index]];jobs.value=list}
async function save(){
 if(!valid.value||saving.value)return;
 saving.value=true;error.value='';
 try{
  // Refresh CSRF only; keep original revisions so stale edits are rejected.
  const current=await fetch('/api/cnc-intake/rows?view=table',{credentials:'same-origin',cache:'no-store'});
  const token=await current.json();if(!current.ok||!token.success)throw new Error(token.error||'Refresh the page and sign in again.');
  const response=await fetch(props.machineId?'/api/cnc-intake/machine-plan':'/api/cnc-intake/plan-batch',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CNC-Intake-CSRF':token.csrf_token},body:JSON.stringify({machine_id:machine.value,operator_master_id:operator.value,plan_date:date.value,shift_name:shift.value,jobs:jobs.value.map(r=>({job_card_item_id:r.job_card_item_id,process_day_id:r.process_day_id,expected_revision:r.assignment_revision}))})});
  const data=await response.json();if(!response.ok||!data.success)throw new Error(data.error||'Plan could not be saved.');
  notifyPlanning(`${jobs.value.length} job-card operations saved. Shared machine, operator, date and shift applied.`,'success');emit('saved');
 }catch(e){error.value=e instanceof Error?e.message:'Unable to confirm save. Refresh before retrying.';notifyPlanning(error.value,'error')}
 finally{saving.value=false}
}


// cnc-missing-fields-v18
function displayField(v:unknown):string {
 const text=v==null?'':String(v).trim();
 return !text||text==='No WO'||/^[?\uFFFD\u2013\u2014-]+$/.test(text)?'-':text;
}
</script>
<template>
<Dialog :visible="true" modal header="Plan selected job cards" class="cnc-plan-dialog" :style="{width:'720px',maxWidth:'95vw'}" :closable="!saving" :closeOnEscape="!saving" @update:visible="v=>{if(!v&&!saving)emit('close')}">
<p class="cnc-panel-note">{{displayField(jobs.length)}} selected · These choices apply to every job card below.</p>
<div class="cnc-planning-form"><label>Plan date<input v-model="date" type="date" :disabled="saving"></label><label>Shift<Select v-model="shift" :options="['Shift 1','Shift 2']" :disabled="saving"/></label><label>Machine<Select v-model="machine" :options="machines" optionLabel="label" optionValue="id" filter :filterFields="['search']" placeholder="Search machine" :disabled="saving||!!machineId"/></label><label>Operator<Select v-model="operator" :options="operators" optionLabel="label" optionValue="id" filter :filterFields="['search']" placeholder="Search operator" :disabled="saving"/></label></div>
<strong>Running order</strong><p class="cnc-panel-note">Use the arrows to arrange these jobs. Existing positions on this machine, date and shift are reused; additional jobs follow the current queue.</p>
<ol class="cnc-panel-order"><li v-for="(job,index) in jobs" :key="job.job_card_item_id+':'+job.process_day_id"><span class="cnc-order-number">{{displayField(index+1)}}</span><div><strong>JC {{displayField(job.job_card_no)}}</strong><small>{{displayField(job.item_name)}}</small><small>{{displayField(job.shop_process)}} · Qty {{displayField(job.job_card_quantity)}}</small></div><Button icon="pi pi-arrow-up" text severity="secondary" :aria-label="'Move '+job.job_card_no+' up'" :disabled="saving||index===0" @click="move(index,-1)"/><Button icon="pi pi-arrow-down" text severity="secondary" :aria-label="'Move '+job.job_card_no+' down'" :disabled="saving||index===jobs.length-1" @click="move(index,1)"/></li></ol>
<p v-if="jobs.length>200" class="cnc-panel-error">Select at most 200 operations per plan.</p><p v-if="error" role="alert" class="cnc-panel-error">{{displayField(error)}}</p>
<template #footer><Button label="Cancel" severity="secondary" outlined :disabled="saving" @click="emit('close')"/><Button :label="'Save plan ('+jobs.length+')'" icon="pi pi-check" :loading="saving" :disabled="!valid||saving" @click="save"/></template>
</Dialog>
</template>
