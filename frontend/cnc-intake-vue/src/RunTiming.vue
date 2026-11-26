<script setup lang="ts">
import {ref,onMounted} from 'vue';
import Dialog from 'primevue/dialog';
import {notifyPlanning} from './usePlanning';
import type {Job} from './types';

const props=defineProps<{job:Job;machine:number;csrf:string}>();
const emit=defineEmits(['close','saved']);
const ids={
 item:props.job.job_card_item_id,
 step:props.job.process_day_id,
 machine:props.machine
};
const form=ref<any>(null),scope=ref('run'),busy=ref(false),error=ref('');
const fields=[
 ['part','Part'],['model','Model'],['size_label','Actual size'],
 ['cycle','Cycle min/pc'],['handling','Load/unload min/pc'],['setup','Setup min/run']
];

async function requestTiming(save=false,lookup=false){
 busy.value=true;
 error.value='';
 try{
  const query=new URLSearchParams(Object.entries(ids).map(([k,v])=>[k,String(v)]));
  if(lookup){
   for(const k of ['part','model','size_label'])query.set(k,form.value[k]);
  }
  const response=await fetch('/api/cnc-intake/timing?'+query,{
   cache:'no-store',
   method:save?'POST':'GET',
   headers:{'Content-Type':'application/json','X-CNC-Intake-CSRF':props.csrf},
   body:save?JSON.stringify({...form.value,...ids,scope:scope.value}):undefined
  });
  const data=await response.json();
  if(!response.ok||!data.success)throw Error(data.error||'Unable to load timing.');
  if(save){
   notifyPlanning('Run timing accepted.','success');
   emit('saved');
  }else{
   form.value=data.timing;
   if(form.value.a7!=null)form.value.setup=form.value.a7;
  }
 }catch(e){
  error.value=e instanceof Error?e.message:'Request failed.';
 }finally{
  busy.value=false;
 }
}
onMounted(()=>requestTiming());
</script>

<template>
<Dialog modal :visible="true" :header="'Run timing · '+job.job_card_no"
 :closable="!busy" :closeOnEscape="!busy"
 @update:visible="v=>{if(!v)emit('close')}"
 :style="{width:'480px',maxWidth:'96vw'}">
 <p>{{job.item_name}} · {{job.shop_process}}</p>
 <form v-if="form" @submit.prevent="requestTiming(true)">
  <p><strong>{{form.source}}</strong></p>
  <label v-for="([key,label],i) in fields" :key="key" class="timing-field">
   {{label}}
   <input v-model="form[key]" :type="i<3?'text':'number'"
    step="0.001" min="0" :required="i>=3"
    :disabled="busy||(key==='setup'&&form.a7!=null)">
  </label>
  <small>{{form.a7!=null?'Setup supplied by A7':'Enter setup once for this run'}}</small>
  <p><button type="button" :disabled="busy"
   @click="requestTiming(false,true)">Look up model and size</button></p>
  <label class="timing-field">Save cycle and load/unload for
   <select v-model="scope">
    <option value="run">This run only</option>
    <option value="size">This model and size</option>
    <option value="model">Model default for all sizes</option>
   </select>
  </label>
  <button type="submit" :disabled="busy">Accept timing</button>
 </form>
 <p v-if="error" role="alert">{{error}}</p>
</Dialog>
</template>

<style scoped>
.timing-field{display:grid;grid-template-columns:145px 1fr;align-items:center;gap:10px;margin:10px 0}
.timing-field input,.timing-field select{min-width:0;padding:6px;font:inherit}
</style>
