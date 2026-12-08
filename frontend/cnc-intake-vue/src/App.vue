<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount,reactive,ref,watch} from 'vue';
import Button from 'primevue/button';
import Select from 'primevue/select';
import Dialog from 'primevue/dialog';
import ColumnFilter from './ColumnFilter.vue';
import PlanList from './PlanList.vue';
import PlanningPanel from './PlanningPanel.vue';
import RunTiming from './RunTiming.vue';
import Drawer from 'primevue/drawer';
import {usePlanning,notifyPlanning} from './usePlanning';
import type {Column,Draft,Job} from './types';
import './screen.css';
const {rows,machines,operators,loading,canEdit,csrf,error,notice,busy,load,mutate,setReadiness}=usePlanning();
const groupedColumns=ref<Column[]>([
 {key:'job_card_no',label:'JC / WO',width:190},{key:'item_name',label:'Item / Child code',width:230},
 {key:'job_card_quantity',label:'Qty',width:65},{key:'delivery_date',label:'Delivery',width:110},
 {key:'current_process',label:'Operation',width:155},{key:'readiness',label:'Readiness',width:190},
 {key:'plan',label:'Plan',width:245}
]);
// cnc-columns-v16
const flatColumns=ref<Column[]>([
 {key:'job_card_no',label:'JC No',width:165},
 {key:'work_order_no',label:'WO No',width:125},
 {key:'sales_order_no',label:'SO No',width:115},
 {key:'item_code',label:'Item Code',width:145},
 {key:'item_name',label:'Item Name',width:260},
 {key:'job_card_quantity',label:'Qty',width:70},
 {key:'delivery_date',label:'Delivery',width:120},
 {key:'current_process',label:'Current Stage',width:170},
 {key:'shop_process',label:'Plan Operation',width:170},
 {key:'readiness',label:'Readiness',width:200},
 {key:'machine',label:'Machine',width:110},
 {key:'operator',label:'Operator',width:210},
 {key:'plan_date',label:'Plan Date',width:130},
 {key:'shift_name',label:'Shift',width:95},
 {key:'machine_sequence',label:'Seq.',width:70},
 {key:'actions',label:'Actions',width:100}
]);
const drawerColumns:Column[]=[
 {key:'job_card_no',label:'JC No',width:140},
 {key:'item_code',label:'Item code',width:145},
 {key:'item_name',label:'Item name',width:215},
 {key:'shop_process',label:'Operation',width:190},
 {key:'job_card_quantity',label:'Target qty',width:90},
 {key:'actual_qty',label:'Actual qty',width:85},
 {key:'handling',label:'Load/unload min/pc',width:130},
 {key:'timing',label:'Run timing',width:115},
 {key:'cycle',label:'Cycle min/pc',width:105},
 {key:'setup',label:'Setup min',width:95}
];
const columns=computed(()=>{
 if(viewMode.value==='MACHINE')return drawerColumns;
 return isFlat.value?flatColumns.value:groupedColumns.value;
});
const activeScreen=ref('intake'),planSearch=ref('');
function openPlan(job=''){if(dirty.value){notifyPlanning('Save or cancel your unsaved selections before opening the plan list.','warning');return}planSearch.value=job;activeScreen.value='plan'}
function backToIntake(){if(activeScreen.value==='intake')return;activeScreen.value='intake';load()}
const searchText=ref(''),viewMode=ref('FLAT');
const isFlat=computed(()=>['FLAT','MACHINE'].includes(viewMode.value));
// cnc-machine-drawer-v23
const machineDrawerOpen=ref(false);
const selectedMachine=ref<number|null>(null),machineSearch=ref('');

function closeMachineDrawer(value:boolean){
 if(!value&&(panelOpen.value||busy.value!==null||readinessEdit.value||deleteRow.value||filterOpen.value))return;
 machineDrawerOpen.value=value;
 if(!value)selected.value=new Set();
}

const currentMachine=computed(()=>machines.value.find(m=>m.id===selectedMachine.value));
function machineFits(r:Job){return viewMode.value!=='MACHINE'||!!currentMachine.value?.supported_processes?.includes(r.machine_process||r.shop_process)}
const machineCards=computed(()=>machines.value.filter(m=>/^(CNC|VMC)/i.test(m.machine_no)&&`${m.machine_no} ${m.machine_name} ${m.zone||''}`.toLowerCase().includes(machineSearch.value.toLowerCase())).map(m=>({...m,eligible:rows.value.filter(r=>r.can_assign&&(group.value==='ALL'||r.group===group.value)&&m.supported_processes?.includes(r.machine_process||r.shop_process)).length})));
const dailyDate=ref(new Intl.DateTimeFormat('en-CA',{
 timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'
}).format(new Date()));

const dailyJobs=computed(()=>{
 const byMachine=new Map<number,Job[]>();
 for(const row of rows.value){
  const assignment=row.assignment;
  if(!assignment?.plan_date||assignment.plan_date!==dailyDate.value)continue;
  const jobs=byMachine.get(assignment.machine_id)??[];
  jobs.push(row);
  byMachine.set(assignment.machine_id,jobs);
 }
 for(const jobs of byMachine.values()){
  jobs.sort((a,b)=>
   (a.assignment?.shift_name||'').localeCompare(b.assignment?.shift_name||'')||
   (a.assignment?.machine_sequence??0)-(b.assignment?.machine_sequence??0));
 }
 return byMachine;
});

function chooseMachine(id:number){
 selectedMachine.value=id;
 selected.value=new Set();
 searchText.value='';
 group.value='ALL';
 page.value=1;
 sortKey.value='';
 clearFilters();
 machineDrawerOpen.value=true;
}
watch(viewMode,()=>{selected.value=new Set();page.value=1;clearFilters()});

const group=ref('ALL'),page=ref(1),size=ref(25),filters=reactive<Record<string,string[]>>({}),sortKey=ref(''),sortDirection=ref<'asc'|'desc'>('asc');
const drafts=reactive<Record<number,Draft>>({}),editing=reactive<Record<number,boolean>>({});
const filterKey=ref(''),filterOpen=ref(false),deleteRow=ref<Job|null>(null),confirmRefresh=ref(false);
const selected=ref(new Set<number>()),batchBusy=ref(false);
const selectedRows=computed(()=>filtered.value.filter(r=>selected.value.has(r.job_card_item_id)));
function selectable(r:Job){return canEdit.value&&r.can_assign&&!loading.value&&!batchBusy.value&&busy.value===null}
function toggleRows(jobs:Job[]){const eligible=jobs.filter(selectable);const remove=eligible.length>0&&eligible.every(r=>selected.value.has(r.job_card_item_id));const next=new Set(selected.value);for(const r of eligible){if(remove)next.delete(r.job_card_item_id);else next.add(r.job_card_item_id)}selected.value=next}
function allSelected(jobs:Job[]){const eligible=jobs.filter(r=>r.can_assign);return eligible.length>0&&eligible.every(r=>selected.value.has(r.job_card_item_id))}
const panelJobs=ref<Job[]>([]);
const panelOpen=ref(false);
const dirty=computed(()=>panelOpen.value);
function openPanel(jobs:Job[]){panelJobs.value=jobs.filter(r=>r.can_assign);if(!panelJobs.value.length)return;panelOpen.value=true}
async function panelSaved(){panelOpen.value=false;selected.value=new Set();await load()}
const counts=computed(()=>({current:rows.value.filter(r=>r.group==='CURRENT_IN_SHOP').length,previous:rows.value.filter(r=>r.group==='IMMEDIATE_PREVIOUS').length}));
const machineOptions=computed(()=>machines.value.map(m=>({...m,label:`${m.machine_no} · ${m.zone||'No zone'}`,search:`${m.machine_no} ${m.machine_name} ${m.zone||''} ${m.machine_category}`})));
const operatorOptions=computed(()=>operators.value.map(o=>({...o,label:`${o.operator_name} · ${o.employee_no}`,search:`${o.operator_name} ${o.employee_no}`})));
// cnc-action-icons-v17
const timingJob=ref<Job|null>(null);
const capacityRows=ref<{
 machine_id:number;shift_name:string;pending:string|number;used:string|null
}[]>([]);
const capError=ref('');
let generation=0;

async function loadCapacity(){
 const ticket=++generation;
 capacityRows.value=[];
 capError.value='';
 if(viewMode.value!=='MACHINE')return;
 try{
  const response=await fetch('/api/cnc-intake/timing?date='+encodeURIComponent(dailyDate.value),{cache:'no-store'});
  const data=await response.json();
  if(!response.ok||!data.success)throw Error();
  if(ticket===generation)capacityRows.value=data.capacity;
 }catch{
  if(ticket===generation)capError.value='Capacity unavailable';
 }
}
watch([dailyDate,viewMode,rows],loadCapacity);

function remaining(machine:number,shift:string|null|undefined){
 if(capError.value)return capError.value;
 const entry=capacityRows.value.find(e=>e.machine_id===machine&&e.shift_name===shift);
 if(!entry)return '-';
 if(Number(entry.pending))return 'Timing pending ('+entry.pending+')';
 const minutes=660-Number(entry.used);
 return (Math.abs(minutes)/60).toFixed(2)+(minutes<0?' h over':' h left')
}

function planned(r:Job,machine:number){
 const t=r.item_times?.[machine];
 if(!t||t.cycle==null||t.handling==null||t.setup==null||r.job_card_quantity==null)return 'Pending';
 return ((Number(r.job_card_quantity)*(t.cycle+t.handling)+t.setup)/60).toFixed(2)
}

function value(r:Job,key:string):string{
 if(key==='handling')return String(r.item_times?.[String(selectedMachine.value)]?.handling??'-');
 if(key==='timing')return r.item_times?.[String(selectedMachine.value)]?'Edit timing':'Enter timing';

 if(key==='actual_qty')return '';
 if(key==='cycle'||key==='setup'){
  return String(r.item_times?.[String(selectedMachine.value)]?.[key]??'-');
 }
if(key==='work_order_no'){const wo=String(r.work_order_no??'').trim();return !wo||/^[?\uFFFD\u2014\u2013-]+$/.test(wo)?'-':wo;}if(key==='plan_date')return r.assignment?.plan_date||(r.assignment?'Unscheduled':'');if(key==='shift_name')return r.assignment?.shift_name||'';if(key==='machine_sequence')return String(r.assignment?.machine_sequence??'');if(key==='plan')return r.assignment?.plan_date?`${r.assignment.plan_date} · ${r.assignment.shift_name} · #${r.assignment.machine_sequence}`:'Unscheduled';if(key==='readiness')return 'Mat: '+(r.material_readiness?.state||'unchecked')+' · Tool: '+(r.readiness?.tool||'unchecked')+' · Fix: '+(r.readiness?.fixture||'unchecked')+' · Docs: '+(r.readiness?.docs||'unchecked');if(key==='machine')return r.assignment?.machine_no||'';if(key==='operator')return r.assignment?`${r.assignment.operator_name||'Unknown'} · ${r.assignment.employee_no||''}`:'';if(key==='assign')return r.assignment?'Assigned':'Unassigned';return String((r as unknown as Record<string,unknown>)[key]??'')}
function matches(r:Job,except=''){return machineFits(r)&&[r.work_order_no,r.sales_order_no,r.customer_name,r.job_card_no,r.item_code,r.item_name].some(x=>String(x??'').toLowerCase().includes(searchText.value.trim().toLowerCase()))&&(group.value==='ALL'||r.group===group.value)&&Object.entries(filters).every(([k,v])=>k===except||v.includes(value(r,k)))}
const filtered=computed(()=>rows.value.filter(r=>matches(r)).slice().sort((a,b)=>{if(!sortKey.value)return Number(b.urgent)-Number(a.urgent)||(a.delivery_date||'9999').localeCompare(b.delivery_date||'9999')||a.job_card_no.localeCompare(b.job_card_no)||a.job_card_item_id-b.job_card_item_id;const x=value(a,sortKey.value),y=value(b,sortKey.value);return (x.localeCompare(y,undefined,{numeric:true})||a.job_card_item_id-b.job_card_item_id)*(sortDirection.value==='asc'?1:-1)}));
interface WorkOrderGroup {key:string;wo:string;rows:Job[];jcCount:number;urgent:boolean;due:string|null}
const expanded=ref(new Set<string>());
const workOrders=computed(()=>{
 const groups=new Map<string,WorkOrderGroup>();
 for(const row of filtered.value){
  const wo=viewMode.value==='SO'?(row.sales_order_no||'').trim():viewMode.value==='ITEM'?(row.item_code||'').trim():isFlat.value?'All job cards':(row.work_order_no||'').trim();
  const key=wo?viewMode.value+':'+wo:'missing:'+viewMode.value+':'+row.job_card_no;
  let parent=groups.get(key);
  if(!parent){parent={key,wo,rows:[],jcCount:0,urgent:false,due:null};groups.set(key,parent)}
  parent.rows.push(row);parent.urgent ||= row.urgent;
  if(row.delivery_date&&(!parent.due||row.delivery_date<parent.due))parent.due=row.delivery_date;
 }
 for(const parent of groups.values())parent.jcCount=new Set(parent.rows.map(row=>row.job_card_no)).size;
 return [...groups.values()];
});
const recordCount=computed(()=>isFlat.value?filtered.value.length:workOrders.value.length);
const pages=computed(()=>Math.max(1,Math.ceil(recordCount.value/size.value)));
const currentPage=computed(()=>Math.min(page.value,pages.value));
const visible=computed(()=>isFlat.value?workOrders.value.map(g=>({...g,rows:g.rows.slice((currentPage.value-1)*size.value,currentPage.value*size.value)})):workOrders.value.slice((currentPage.value-1)*size.value,currentPage.value*size.value));
const matchingJCCount=computed(()=>new Set(filtered.value.map(r=>r.job_card_no)).size);
function toggleWorkOrder(key:string){const next=new Set(expanded.value);if(next.has(key))next.delete(key);else next.add(key);expanded.value=next}
function expandAll(){expanded.value=new Set(workOrders.value.map(g=>g.key))}
function collapseAll(){expanded.value=new Set()}
const filterValues=computed(()=>[...new Set(rows.value.filter(r=>matches(r,filterKey.value)).map(r=>value(r,filterKey.value)))].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true})));
const filterLabel=computed(()=>columns.value.find(c=>c.key===filterKey.value)?.label||'Filter');
function openFilter(c:Column){filterKey.value=c.key;filterOpen.value=true}
function applyFilter(v:string[]|undefined){if(v===undefined)delete filters[filterKey.value];else filters[filterKey.value]=v;page.value=1;filterOpen.value=false}
function sort(c:Column){if(c.key==='actions'||c.key==='actual_qty')return;sortDirection.value=sortKey.value===c.key&&sortDirection.value==='asc'?'desc':'asc';sortKey.value=c.key;page.value=1}
function clearFilters(){Object.keys(filters).forEach(k=>delete filters[k]);page.value=1}
function draft(r:Job):Draft{return drafts[r.job_card_item_id]||{machine:r.assignment?.machine_id??null,operator:r.assignment?.operator_master_id??null,planDate:r.assignment?.plan_date||'',shift:r.assignment?.shift_name||null,sequence:r.assignment?.machine_sequence??null,revision:r.assignment_revision??r.assignment?.revision??0}}
function setDraft(r:Job,key:'machine'|'operator'|'planDate'|'shift'|'sequence',val:number|string|null){drafts[r.job_card_item_id]={...draft(r),[key]:val}}
function changed(r:Job){const d=draft(r);return d.machine!==(r.assignment?.machine_id??null)||d.operator!==(r.assignment?.operator_master_id??null)||d.planDate!==(r.assignment?.plan_date||'')||d.shift!==(r.assignment?.shift_name||null)||d.sequence!==(r.assignment?.machine_sequence??null)}
function cancelEdit(r:Job){delete editing[r.job_card_item_id];delete drafts[r.job_card_item_id]}
async function remove(){const r=deleteRow.value;if(!r)return;const success=await mutate(r,{...draft(r),revision:r.assignment_revision},true);if(success){cancelEdit(r);deleteRow.value=null}}
async function refresh(){if(batchBusy.value)return;if(dirty.value){confirmRefresh.value=true;return}await load()}
async function forceRefresh(){confirmRefresh.value=false;Object.keys(drafts).forEach(k=>delete drafts[Number(k)]);Object.keys(editing).forEach(k=>delete editing[Number(k)]);await load()}
function formatDate(s:string|null){return s?new Date(s+'T00:00:00').toLocaleDateString('en-GB',{day:'2-digit',month:'short',year:'numeric'}):'—'}
function updated(s:string|null){return s?new Date(s).toLocaleString('en-GB',{timeZone:'Asia/Kolkata',day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'})+' IST':''}
const manualChips=[{key:'tool',short:'Tool',label:'Tooling'},{key:'fixture',short:'Fix',label:'Fixture'},{key:'docs',short:'Docs',label:'Documents'}];
const readinessEdit=ref<{row:Job;chip:string;label:string}|null>(null);
async function confirmReadiness(state:string){if(!readinessEdit.value)return;const {row,chip}=readinessEdit.value;if(await setReadiness(row,chip,state))readinessEdit.value=null}
let resizing:{c:Column;x:number;width:number}|null=null;
function startResize(e:PointerEvent,c:Column){resizing={c,x:e.clientX,width:c.width};document.addEventListener('pointermove',resize);document.addEventListener('pointerup',stopResize,{once:true})}
function resize(e:PointerEvent){if(resizing)resizing.c.width=Math.max(85,Math.min(600,resizing.width+e.clientX-resizing.x))}
function stopResize(){resizing=null;document.removeEventListener('pointermove',resize);document.removeEventListener('pointerup',stopResize)}
function beforeUnload(e:BeforeUnloadEvent){if(dirty.value){e.preventDefault();e.returnValue=''}}
onMounted(()=>{load();window.addEventListener('beforeunload',beforeUnload)});onBeforeUnmount(()=>{stopResize();window.removeEventListener('beforeunload',beforeUnload)});


// cnc-missing-fields-v18
function displayField(v:unknown):string {
 const text=v==null?'':String(v).trim();
 return !text||text==='No WO'||/^[?\uFFFD\u2013\u2014-]+$/.test(text)?'-':text;
}
</script>
<template>
<div class="dvv-page cnc-page" :class="{'cnc-flat-view':isFlat}">
 <header class="dvv-header"><div><div class="dvv-breadcrumb">Planning / CNC &amp; VMC</div><div class="dvv-title-row"><h1>{{displayField(activeScreen==='intake'?'What to Plan':'Plan List & Print')}}</h1></div><p>{{displayField(activeScreen==='intake'?'Select job cards, then plan them together in one panel.':'Prepare and print the saved machine plan.')}}</p></div><div v-if="activeScreen==='intake'" class="dvv-header-actions"><Button label="Refresh" icon="pi pi-refresh" severity="secondary" outlined :disabled="loading||busy!==null||batchBusy" @click="refresh"/></div></header>
 <nav class="cnc-screen-nav" aria-label="Planning screens"><button :class="{active:activeScreen==='intake'}" @click="backToIntake">What to Plan</button><button :class="{active:activeScreen==='plan'}" @click="openPlan()">Plan List &amp; Print</button></nav>
 <PlanList v-if="activeScreen==='plan'" :initial-search="planSearch" @back="backToIntake"/>
 <template v-else><nav v-if="viewMode!=='MACHINE'" class="dvv-tabs" aria-label="Job group"><button v-for="g in [{id:'ALL',label:'All jobs',count:rows.length},{id:'CURRENT_IN_SHOP',label:'At CNC / shop',count:counts.current},{id:'IMMEDIATE_PREVIOUS',label:'Previous stage',count:counts.previous}]" :key="g.id" :class="{active:group===g.id}" @click="group=g.id;page=1">{{displayField(g.label)}} <span class="cnc-count">{{displayField(g.count)}}</span></button></nav>
 <section class="dvv-table-card"><div class="cnc-view-bar"><input v-if="viewMode!=='MACHINE'" v-model="searchText" type="search" aria-label="Search work orders and job cards" placeholder="WO, SO, customer, JC, child code or item" @input="page=1"><input v-if="viewMode==='MACHINE'" v-model="machineSearch" type="search" placeholder="Search machine" aria-label="Search machines"><div class="cnc-view-options" aria-label="Group jobs"><button v-for="v in [{id:'WO',label:'By work order'},{id:'SO',label:'By sales order'},{id:'ITEM',label:'By item (combine)'},{id:'FLAT',label:'Flat list'},{id:'MACHINE',label:'By machine'}]" :key="v.id" :aria-pressed="viewMode===v.id" :class="{active:viewMode===v.id}" @click="viewMode=v.id;page=1">{{displayField(v.label)}}</button></div></div>
<div v-if="viewMode==='MACHINE'" class="cnc-machine-flat-list">
 
<div class="daily-head">
 <strong>Daily machine plan</strong>
 <label>Plan date <input type="date" v-model="dailyDate"></label>
</div>

<table class="daily-board">
 <thead>
  <tr>
   <th>Machine</th><th>Model</th><th>Shift</th><th>Seq.</th>
   <th>JC No</th><th>Item code</th><th class="daily-item-name">Item name</th><th>Operation</th>
   <th>Target qty</th><th>Actual qty</th>
   <th>Cycle min/pc</th><th>Load/unload min/pc</th><th>Setup min</th><th>Planned h</th><th>Shift balance</th>
  </tr>
 </thead>
 <tbody>
  <template v-for="m in machineCards" :key="m.id">
   <tr v-for="(job,i) in (dailyJobs.get(m.id)??[null])"
    :key="job?.process_day_id??'idle'"
    @click="chooseMachine(m.id)">
    <td v-if="!i" :rowspan="dailyJobs.get(m.id)?.length||1">
     <button type="button" aria-haspopup="dialog"
      @click.stop="chooseMachine(m.id)">{{m.machine_no}}</button>
    </td>
    <td v-if="!i" :rowspan="dailyJobs.get(m.id)?.length||1">
     {{displayField(m.machine_name)}}
    </td>
    <template v-if="job">
     <td>{{displayField(job.assignment?.shift_name)}}</td>
     <td>{{displayField(job.assignment?.machine_sequence)}}</td>
     <td>{{job.job_card_no}}</td>
     <td>{{displayField(job.item_code)}}</td>
       <td class="daily-item-name" :title="displayField(job.item_name)">
        {{displayField(job.item_name)}}
       </td>
     <td>{{job.shop_process}}</td>
     <td>{{displayField(job.job_card_quantity)}}</td>
     <td></td>
     <td>{{job.item_times?.[m.id]?.cycle??'-'}}</td>
     <td>{{job.item_times?.[m.id]?.handling??'-'}}</td><td>{{job.item_times?.[m.id]?.setup??'-'}}</td><td>{{planned(job,m.id)}}</td><td>{{remaining(m.id,job.assignment?.shift_name)}}</td>
    </template>
    <td v-else colspan="13" class="daily-idle">No JCs planned</td>
   </tr>
  </template>
  <tr v-if="!machineCards.length">
   <td colspan="15">{{loading?'Loading machines...':error||'No matching machines.'}}</td>
  </tr>
 </tbody>
</table>
</div>
<component :is="viewMode==='MACHINE'?Drawer:'div'"
 :visible="machineDrawerOpen"
 @update:visible="closeMachineDrawer"
 position="right"
 :modal="true"
 :blockScroll="true"
 :dismissable="!panelOpen&&!readinessEdit&&!deleteRow&&!filterOpen&&busy===null"
 :closeOnEscape="!panelOpen&&!readinessEdit&&!deleteRow&&!filterOpen&&busy===null"
 :showCloseIcon="!panelOpen&&!readinessEdit&&!deleteRow&&!filterOpen&&busy===null"
 :header="(currentMachine?.machine_no||'Machine')+' - Job cards'"
 :class="viewMode==='MACHINE'?'dvv-page cnc-page cnc-flat-view cnc-machine-drawer':''">

 <div v-if="viewMode==='MACHINE'" class="cnc-drawer-controls">
  <input v-model="searchText" type="search"
   placeholder="Search JC, WO, SO, item code or item"
   aria-label="Search compatible job cards"
   @input="page=1">

  <Select v-model="group"
   :options="[
    {id:'ALL',label:'All stages'},
    {id:'CURRENT_IN_SHOP',label:'At CNC / shop'},
    {id:'IMMEDIATE_PREVIOUS',label:'Previous stage'}
   ]"
   optionLabel="label"
   optionValue="id"
   aria-label="Job stage"
   @update:model-value="page=1"/>
 </div>
<div class="cnc-panel-heading"><div class="cnc-panel-title"><strong>{{displayField(isFlat?'Job cards':viewMode==='SO'?'Sales orders & job cards':viewMode==='ITEM'?'Items & job cards':'Work orders & job cards')}}</strong><span class="cnc-total-pill">{{displayField(matchingJCCount)}} JCs</span><span v-if="!isFlat" class="cnc-group-count">{{displayField(workOrders.length)}} {{displayField(workOrders.length===1?'group':'groups')}}</span></div><div class="cnc-panel-tools"><span class="cnc-sort-note"><i class="pi pi-sort-amount-down" aria-hidden="true"></i>{{displayField(sortKey?'Custom sort':'Urgent first · Earliest due')}}</span><button v-if="sortKey" class="cnc-link" @click="sortKey='';page=1">Reset sort</button><div v-if="!isFlat" class="cnc-expand-tools"><button @click="expandAll">Expand all</button><button @click="collapseAll">Collapse all</button></div><button class="cnc-filter-clear" :disabled="!Object.keys(filters).length" @click="clearFilters"><i class="pi pi-filter-slash" aria-hidden="true"></i>Clear filters<span v-if="Object.keys(filters).length"> ({{displayField(Object.keys(filters).length)}})</span></button></div></div>
 <div class="cnc-panel-selection"><label><input type="checkbox" :checked="allSelected(visible.flatMap(g=>g.rows))" :disabled="!canEdit||loading||busy!==null" @change="toggleRows(visible.flatMap(g=>g.rows))"> Select page</label><strong>{{displayField(selectedRows.length)}} selected</strong><button v-if="selectedRows.length" class="cnc-link" @click="selected=new Set()">Clear selection</button><Button label="Plan selected" icon="pi pi-calendar" :disabled="!selectedRows.length||loading||busy!==null" @click="openPanel(selectedRows)"/></div>

 <div v-if="viewMode!=='MACHINE'" class="cnc-legends"><div class="cnc-legend-group" aria-label="Process 1 stage legend"><strong>Current stage</strong><span><i class="cnc-swatch cnc-swatch-current" aria-hidden="true"></i>At CNC / shop</span><span><i class="cnc-swatch cnc-swatch-previous" aria-hidden="true"></i>Previous stage</span></div><div class="cnc-legend-group" aria-label="Readiness legend"><strong>Readiness</strong><span><i class="cnc-status-dot available" aria-hidden="true"></i>Available</span><span><i class="cnc-status-dot partial" aria-hidden="true"></i>Partial material</span><span><i class="cnc-status-dot unavailable" aria-hidden="true"></i>Unavailable</span><span><i class="cnc-status-dot unchecked" aria-hidden="true"></i>Waiting / not checked</span></div></div>
 <div class="cnc-order-list" :aria-busy="loading">
 <div v-if="loading&&!rows.length" class="cnc-empty">Loading job cards…</div>
 <div v-else-if="!visible.length" class="cnc-empty">{{displayField(error?'Unable to load records.':viewMode==='MACHINE'&&!currentMachine?.supported_processes?.length?'Processes not configured for this machine.':'No jobs match these filters.')}}</div>
 <section v-for="parent in visible" :key="parent.key" class="cnc-order" :class="{'cnc-order-open':expanded.has(parent.key)}">
 <div v-if="!isFlat" class="cnc-order-summary">
 <input type="checkbox" :checked="allSelected(parent.rows)" :disabled="!parent.rows.some(selectable)" :aria-label="'Select jobs in '+(parent.wo||parent.rows[0].job_card_no)" @change="toggleRows(parent.rows)">
 <button class="cnc-order-toggle" :aria-expanded="expanded.has(parent.key)" @click="toggleWorkOrder(parent.key)">
 <i :class="expanded.has(parent.key)?'pi pi-chevron-down':'pi pi-chevron-right'" aria-hidden="true"></i>
 <span class="cnc-order-name"><strong>{{displayField(parent.wo||('No '+(viewMode==='SO'?'SO':viewMode==='ITEM'?'item code':'WO')+' · JC '+parent.rows[0].job_card_no))}}</strong><span class="cnc-order-count">{{displayField(parent.jcCount)}} JC{{displayField(parent.jcCount===1?'':'s')}}</span><span v-if="parent.urgent" class="cnc-urgent">Urgent</span></span>
 <span class="cnc-order-date">Due {{displayField(formatDate(parent.due))}}</span>
 <span class="cnc-order-stages">{{displayField(parent.rows.filter(r=>r.group==='CURRENT_IN_SHOP').length)}} at shop · {{displayField(parent.rows.filter(r=>r.group==='IMMEDIATE_PREVIOUS').length)}} previous stage</span>
 <span class="cnc-order-assigned">{{displayField(parent.rows.filter(r=>r.assignment).length)}} / {{displayField(parent.rows.length)}} assigned</span>
 </button></div>
 <div v-if="isFlat||expanded.has(parent.key)" class="cnc-order-details" role="region" :aria-label="'Job cards for '+(parent.wo||parent.rows[0].job_card_no)">
 <div class="dvv-table-scroll cnc-child-scroll" tabindex="0" :aria-label="'Scrollable job table for '+(parent.wo||parent.rows[0].job_card_no)"><table class="dvv-table cnc-table"><colgroup><col v-for="c in columns" :key="c.key" :style="{width:c.width+'px'}"></colgroup><thead><tr><th v-for="c in columns" :key="c.key" scope="col" :class="{'cnc-stage-header':c.key==='current_process'}" :style="{width:c.width+'px',minWidth:c.width+'px'}"><div class="dvv-th-inner"><button class="dvv-th-sort" :disabled="c.key==='actions'||c.key==='actual_qty'" @click="sort(c)"><span>{{displayField(c.label)}}</span><i v-if="sortKey===c.key" :class="sortDirection==='asc'?'pi pi-sort-amount-up-alt':'pi pi-sort-amount-down'"></i></button><button v-if="c.key!=='actions'&&c.key!=='actual_qty'" class="dvv-th-filter" :class="{active:filters[c.key]}" :aria-label="'Filter '+c.label" @click.stop="openFilter(c)"><i class="pi pi-filter"></i></button></div><span class="cnc-resize" @pointerdown.stop.prevent="startResize($event,c)" title="Drag to resize"></span></th></tr></thead><tbody> <tr v-for="r in parent.rows" :key="r.job_card_item_id+':'+r.process_day_id" class="cnc-jc-child" :class="{'dvv-row-urgent':r.urgent}">

 <template v-if="isFlat">
 <td v-for="c in columns" :key="c.key" :data-field="c.key"
  :class="[c.key==='current_process'?(r.group==='CURRENT_IN_SHOP'?'cnc-stage-current':'cnc-stage-previous'):'',{'cnc-number':c.key==='job_card_quantity'||c.key==='machine_sequence'}]"
  :title="c.key==='actions'?(r.assignment_block_reason||''):value(r,c.key)">

 <template v-if="c.key==='job_card_no'">
  <input type="checkbox" class="cnc-row-check"
   :checked="selected.has(r.job_card_item_id)"
   :disabled="!selectable(r)"
   :aria-label="'Select JC '+r.job_card_no"
   @change="toggleRows([r])">
  <strong class="cnc-jc">{{displayField(r.job_card_no)}}</strong>
  <i v-if="r.urgent" class="pi pi-flag-fill cnc-urgent" title="Urgent"></i>
 </template>

 <template v-else-if="c.key==='readiness'"><div class="cnc-readiness"><span class="cnc-chip" :class="'state-'+(r.material_readiness?.state||'unchecked')" :title="r.material_readiness?.reason" :aria-label="'Material: '+(r.material_readiness?.state||'unchecked')">Mat</span><button v-for="chip in manualChips" :key="chip.key" class="cnc-chip" :class="'state-'+(r.readiness?.[chip.key]||'unchecked')" :disabled="!canEdit||!r.can_assign||busy!==null||batchBusy||loading" :title="chip.label+': '+(r.readiness?.[chip.key]||'unchecked')+' · '+(r.readiness_updated_by||'Not checked')" :aria-label="chip.label+' for '+r.job_card_no+': '+(r.readiness?.[chip.key]||'unchecked')" @click="readinessEdit={row:r,chip:chip.key,label:chip.label}">{{displayField(chip.short)}}</button><span class="cnc-chip" :class="'state-'+(r.assignment?.machine_id?'available':'unchecked')" :title="r.assignment?.machine_no||'No saved machine assignment'" :aria-label="'Machine: '+(r.assignment?.machine_id?'assigned':'not assigned')">M/c</span><span class="cnc-chip" :class="'state-'+(r.assignment?.operator_master_id?'available':'unchecked')" :title="r.assignment?.operator_name||'No saved operator assignment'" :aria-label="'Operator: '+(r.assignment?.operator_master_id?'assigned':'not assigned')">Men</span></div></template>
 <template v-else-if="c.key==='actions'"><div class="cnc-actions"><button :disabled="!canEdit||!r.can_assign||busy!==null||loading" :title="r.assignment?'Edit plan':'Plan job card'" :aria-label="(r.assignment?'Edit plan for JC ':'Plan JC ')+r.job_card_no" @click="openPanel([r])"><i :class="r.assignment?'pi pi-pencil':'pi pi-calendar-plus'" aria-hidden="true"></i></button><button v-if="r.assignment" class="cnc-delete" :disabled="!canEdit||busy!==null||loading" :aria-label="'Delete assignment '+r.job_card_no" title="Delete assignment" @click="deleteRow=r"><i class="pi pi-trash"></i></button></div></template>

 <template v-else-if="c.key==='timing'">
 <button type="button" class="cnc-link" :disabled="!canEdit||!r.can_assign"
  @click="timingJob=r">{{value(r,'timing')}}</button>
 </template>
 <template v-else-if="c.key==='actual_qty'"></template>
 <template v-else-if="c.key==='delivery_date'">
  {{displayField(formatDate(r.delivery_date))}}
 </template>

 <template v-else-if="c.key==='plan_date'">
  {{displayField(r.assignment?.plan_date?formatDate(r.assignment.plan_date):r.assignment?'Unscheduled':'?')}}
 </template>

 <template v-else-if="c.key==='shop_process'">
  {{displayField(r.shop_process)}}<span v-if="!r.can_assign" class="cnc-previous"> ? Subcontracted</span>
 </template>

 <template v-else>{{displayField(value(r,c.key)||'?')}}</template>
 </td>
 </template>
 <template v-else> <td><input type="checkbox" class="cnc-row-check" :checked="selected.has(r.job_card_item_id)" :disabled="!selectable(r)" :aria-label="'Select JC '+r.job_card_no" @change="toggleRows([r])"><strong class="cnc-jc">{{displayField(r.job_card_no)}}</strong><small :title="r.work_order_no||'No WO'">{{displayField(r.work_order_no||'No WO')}}</small><i v-if="r.urgent" class="pi pi-flag-fill cnc-urgent" title="Urgent"></i></td>
 <td :title="r.item_name||''"><span class="cnc-item-name">{{displayField(r.item_name||'—')}}</span><small>{{displayField(r.item_code||'—')}}<template v-if="r.sales_order_no"> · {{displayField(r.sales_order_no)}}</template></small></td><td>{{displayField(r.job_card_quantity??'—')}}</td>
 <td>{{displayField(formatDate(r.delivery_date))}}</td>
 <td :class="r.group==='CURRENT_IN_SHOP'?'cnc-stage-current':'cnc-stage-previous'" :title="r.current_process+' · '+(r.group==='CURRENT_IN_SHOP'?'At CNC / shop':'Previous stage')"><span class="cnc-item-name">{{displayField(r.shop_process)}}</span><small v-if="r.current_process!==r.shop_process">From {{displayField(r.current_process)}}</small><small v-if="!r.can_assign" class="cnc-previous">Subcontracted</small></td>
 <td><div class="cnc-readiness"><span class="cnc-chip" :class="'state-'+(r.material_readiness?.state||'unchecked')" :title="r.material_readiness?.reason" :aria-label="'Material: '+(r.material_readiness?.state||'unchecked')">Mat</span><button v-for="chip in manualChips" :key="chip.key" class="cnc-chip" :class="'state-'+(r.readiness?.[chip.key]||'unchecked')" :disabled="!canEdit||!r.can_assign||busy!==null||batchBusy||loading" :title="chip.label+': '+(r.readiness?.[chip.key]||'unchecked')+' · '+(r.readiness_updated_by||'Not checked')" :aria-label="chip.label+' for '+r.job_card_no+': '+(r.readiness?.[chip.key]||'unchecked')" @click="readinessEdit={row:r,chip:chip.key,label:chip.label}">{{displayField(chip.short)}}</button><span class="cnc-chip" :class="'state-'+(r.assignment?.machine_id?'available':'unchecked')" :title="r.assignment?.machine_no||'No saved machine assignment'" :aria-label="'Machine: '+(r.assignment?.machine_id?'assigned':'not assigned')">M/c</span><span class="cnc-chip" :class="'state-'+(r.assignment?.operator_master_id?'available':'unchecked')" :title="r.assignment?.operator_name||'No saved operator assignment'" :aria-label="'Operator: '+(r.assignment?.operator_master_id?'assigned':'not assigned')">Men</span></div></td>
 <td><template v-if="r.assignment"><strong>{{displayField(r.assignment.machine_no)}}</strong><small>{{displayField(r.assignment.operator_name)}}</small><small v-if="r.assignment.plan_date">{{displayField(formatDate(r.assignment.plan_date))}} · {{displayField(r.assignment.shift_name)}} · #{{displayField(r.assignment.machine_sequence)}}</small><small v-else class="cnc-previous">Assigned · schedule needed</small></template><span v-else class="cnc-muted">Not planned</span><div class="cnc-actions"><button :disabled="!canEdit||!r.can_assign||busy!==null||loading" :title="r.assignment?'Edit plan':'Plan job card'" :aria-label="(r.assignment?'Edit plan for JC ':'Plan JC ')+r.job_card_no" @click="openPanel([r])"><i :class="r.assignment?'pi pi-pencil':'pi pi-calendar-plus'" aria-hidden="true"></i></button><button v-if="r.assignment" class="cnc-delete" :disabled="!canEdit||busy!==null||loading" :aria-label="'Delete assignment '+r.job_card_no" title="Delete assignment" @click="deleteRow=r"><i class="pi pi-trash"></i></button></div></td></template>

 </tr>
 </tbody></table></div></div>
 </section></div>
 <footer class="dvv-pagination"><div class="dvv-page-count">Showing {{displayField(recordCount?(currentPage-1)*size+1:0)}}–{{displayField(Math.min(currentPage*size,recordCount))}} of {{displayField(recordCount)}} {{displayField(isFlat?'JC records':'groups')}}</div><div class="cnc-pages"><Select v-model="size" :options="[25,50,100]" aria-label="Records per page" @update:model-value="page=1"/><Button icon="pi pi-angle-left" severity="secondary" text aria-label="Previous page" :disabled="currentPage<=1" @click="page=currentPage-1"/><span>{{displayField(currentPage)}} / {{displayField(pages)}}</span><Button icon="pi pi-angle-right" severity="secondary" text aria-label="Next page" :disabled="currentPage>=pages" @click="page=currentPage+1"/></div></footer>
</component>
 </section>
 </template>
 <RunTiming v-if="timingJob&&selectedMachine"
 :job="timingJob" :machine="selectedMachine" :csrf="csrf"
 @close="timingJob=null" @saved="timingJob=null;load()"/>
 <PlanningPanel v-if="panelOpen" :jobs="panelJobs" :machine-id="viewMode==='MACHINE'?(selectedMachine??undefined):undefined" :machines="machineOptions" :operators="operatorOptions" @close="panelOpen=false" @saved="panelSaved"/>
 <Dialog :visible="!!readinessEdit" @update:visible="v=>{if(!v&&busy===null)readinessEdit=null}" :header="(readinessEdit?.label||'Readiness')+' · JC '+(readinessEdit?.row.job_card_no||'')" modal :closable="busy===null" :style="{width:'430px'}"><p>Set availability for {{displayField(readinessEdit?.row.shop_process)}}.</p><p v-if="readinessEdit?.row.readiness_updated_by">Last readiness update: {{displayField(readinessEdit.row.readiness_updated_by)}} · {{displayField(updated(readinessEdit.row.readiness_updated_at))}}</p><template #footer><Button label="Not checked" severity="secondary" :disabled="busy!==null" @click="confirmReadiness('unchecked')"/><Button label="Not available" severity="danger" :disabled="busy!==null" @click="confirmReadiness('unavailable')"/><Button label="Available" :disabled="busy!==null" @click="confirmReadiness('available')"/></template></Dialog>
 <ColumnFilter :open="filterOpen" :label="filterLabel" :values="filterValues" :selected="filters[filterKey]" @close="filterOpen=false" @apply="applyFilter" @sort="order=>{sortKey=filterKey;sortDirection=order;page=1;filterOpen=false}"/>
 <Dialog :visible="!!deleteRow" @update:visible="deleteRow=null" header="Delete planning assignment?" modal :closable="busy===null" :style="{width:'440px'}"><p>Remove the machine and operator assignment for JC <strong>{{displayField(deleteRow?.job_card_no)}}</strong>?</p><p>The job card, quantities and production records will remain unchanged.</p><template #footer><Button label="Cancel" severity="secondary" outlined :disabled="busy!==null||batchBusy" @click="deleteRow=null"/><Button label="Delete assignment" severity="danger" :loading="busy!==null" @click="remove"/></template></Dialog>
 <Dialog v-model:visible="confirmRefresh" header="Discard unsaved selections?" modal :style="{width:'420px'}"><p>Refreshing will replace your unsaved selections with the latest saved assignments.</p><template #footer><Button label="Keep editing" severity="secondary" @click="confirmRefresh=false"/><Button label="Discard and refresh" @click="forceRefresh"/></template></Dialog>
</div>
</template>
