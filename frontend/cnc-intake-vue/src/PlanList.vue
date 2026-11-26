<script setup lang="ts">
import {ref,computed,onMounted} from 'vue';
import Button from 'primevue/button';
import Select from 'primevue/select';
import Dialog from 'primevue/dialog';
import {notifyPlanning} from './usePlanning';
import './plan-list.css';
import {watch} from 'vue';
import ColumnFilter from './ColumnFilter.vue';
import {renderPlanPrint} from './planPrint';
const props=defineProps<{initialSearch?:string}>();
const emit=defineEmits<{(e:'back'):void}>();
interface PlanRow {job_card_item_id:number;process_day_id:number;revision:number;job_card_no:string;work_order_no:string|null;sales_order_no:string|null;item_code:string|null;item_name:string;job_card_quantity:number|string|null;shop_process:string;machine_no:string;machine_id:number;zone:string|null;operator_name:string;employee_no:string;plan_date:string|null;shift_name:string|null;machine_sequence:number|null;can_schedule:boolean;plan_status:string;last_updated_by:string|null;assigned_at:string;}
const rows=ref<PlanRow[]>([]),loading=ref(false),saving=ref(false),canEdit=ref(false),csrf=ref(''),shifts=ref<string[]>([]),query=ref(props.initialSearch||'');
const dateFilter=ref(''),shiftFilter=ref<string|null>(null),zoneFilter=ref<string|null>(null),machineFilter=ref<number|null>(null),statusFilter=ref('ALL');
const edit=ref<PlanRow|null>(null),editDate=ref(''),editShift=ref<string|null>(null),editSequence=ref<number|null>(null),clearDialog=ref(false);
const zones=computed(()=>[...new Set(rows.value.map(r=>r.zone||'Unspecified'))].sort());
const machines=computed(()=>[...new Map(rows.value.filter(r=>!zoneFilter.value||(r.zone||'Unspecified')===zoneFilter.value).map(r=>[r.machine_id,{id:r.machine_id,label:r.machine_no}])).values()].sort((a,b)=>a.label.localeCompare(b.label,undefined,{numeric:true})));
const baseFiltered=computed(()=>rows.value.filter(r=>(!dateFilter.value||r.plan_date===dateFilter.value)&&(!shiftFilter.value||r.shift_name===shiftFilter.value)&&(!zoneFilter.value||(r.zone||'Unspecified')===zoneFilter.value)&&(!machineFilter.value||r.machine_id===machineFilter.value)&&(statusFilter.value==='ALL'||r.plan_status===statusFilter.value)&&[r.job_card_no,r.work_order_no,r.sales_order_no,r.item_name,r.item_code,r.machine_no,r.operator_name].some(v=>String(v||'').toLowerCase().includes(query.value.trim().toLowerCase()))).sort((a,b)=>(a.plan_date||'9999').localeCompare(b.plan_date||'9999')||(a.shift_name||'').localeCompare(b.shift_name||'')||(a.zone||'').localeCompare(b.zone||'')||(a.machine_no||'').localeCompare(b.machine_no||'',undefined,{numeric:true})||(a.machine_sequence??99999)-(b.machine_sequence??99999)||a.job_card_item_id-b.job_card_item_id));

// cnc-plan-header-filters-v21
const columnFilters=ref<Partial<Record<keyof PlanRow,string[]>>>({});
const columnKey=ref<keyof PlanRow>('job_card_no');
const columnOpen=ref(false);
const columnSort=ref<keyof PlanRow|null>(null);
const columnDirection=ref<'asc'|'desc'>('asc');

function columnValue(r:PlanRow,key:keyof PlanRow){
 return key==='plan_date'
  ?displayField(dateLabel(r.plan_date))
  :displayField(r[key]);
}

function matchesColumns(r:PlanRow,except?:keyof PlanRow){
 return Object.entries(columnFilters.value).every(
  ([key,values])=>key===except||
   values!.includes(columnValue(r,key as keyof PlanRow))
 );
}

const filtered=computed(()=>{
 const result=baseFiltered.value.filter(r=>matchesColumns(r));
 const key=columnSort.value;
 if(!key)return result;

 return result.sort((a,b)=>{
  const x=key==='plan_date'
   ?String(a.plan_date||''):columnValue(a,key);
  const y=key==='plan_date'
   ?String(b.plan_date||''):columnValue(b,key);
  return x.localeCompare(y,undefined,{numeric:true})*
   (columnDirection.value==='asc'?1:-1);
 });
});

const columnOptions=computed(()=>[
 ...new Set(
  baseFiltered.value
   .filter(r=>matchesColumns(r,columnKey.value))
   .map(r=>columnValue(r,columnKey.value))
 )
].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true})));

const columnLabel=computed(()=>
 listColumns.find(c=>c.key===columnKey.value)?.label||'Column filter'
);

function openColumn(key:keyof PlanRow){
 columnKey.value=key;
 columnOpen.value=true;
}

function applyColumn(values:string[]|undefined){
 const next={...columnFilters.value};
 if(values===undefined)delete next[columnKey.value];
 else next[columnKey.value]=values;
 columnFilters.value=next;
 page.value=1;
 columnOpen.value=false;
}

function clearColumns(){
 columnFilters.value={};
 columnSort.value=null;
 page.value=1;
}

function sortColumn(order:'asc'|'desc'){
 columnSort.value=columnKey.value;
 columnDirection.value=order;
 page.value=1;
 columnOpen.value=false;
}

watch(
 [query,dateFilter,shiftFilter,zoneFilter,machineFilter,statusFilter],
 ()=>{page.value=1}
);

const page=ref(1),pageSize=25;
const pages=computed(()=>Math.max(1,Math.ceil(filtered.value.length/pageSize)));
const currentPage=computed(()=>Math.min(page.value,pages.value));
const visible=computed(()=>filtered.value.slice((currentPage.value-1)*pageSize,currentPage.value*pageSize));
const counts=computed(()=>({scheduled:rows.value.filter(r=>r.plan_status==='Scheduled').length,unscheduled:rows.value.filter(r=>r.plan_status==='Unscheduled').length,review:rows.value.filter(r=>r.plan_status==='Needs review').length}));
async function request(url:string,options:RequestInit={}){const response=await fetch(url,{credentials:'same-origin',cache:'no-store',...options});let data;try{data=await response.json()}catch{throw new Error('Session expired or unexpected response. Log in and refresh.')}if(!response.ok||!data.success)throw new Error(data.error||'Planning request failed.');return data}
async function load(silent=false){loading.value=true;try{const data=await request('/api/cnc-intake/plan');rows.value=data.rows.filter((r:PlanRow)=>r.plan_date&&r.shift_name&&r.machine_sequence);shifts.value=data.shifts;csrf.value=data.csrf_token;canEdit.value=data.can_edit;return true}catch(e){if(!silent)notifyPlanning(e instanceof Error?e.message:'Unable to load plan.','error');return false}finally{loading.value=false}}
function reset(){clearColumns();dateFilter.value='';shiftFilter.value=null;zoneFilter.value=null;machineFilter.value=null;statusFilter.value='ALL';query.value='';page.value=1}
function dateLabel(value:string|null){return value?new Date(value+'T00:00:00').toLocaleDateString('en-GB'):'—'}
function escape(value:unknown){return displayField(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]!))}
async function printPlan(){
 if(!dateFilter.value||!shiftFilter.value){notifyPlanning('Choose a plan date and shift before printing.','warning');return}
 const popup=window.open('','_blank');if(!popup){notifyPlanning('Allow pop-ups to open the print sheet.','warning');return}
 popup.document.write('<title>Preparing plan</title><p>Loading latest saved plan…</p>');popup.document.close();
 if(!await load()){popup.close();return}
 const printable=filtered.value.filter(r=>r.can_schedule&&r.plan_date&&r.shift_name&&r.machine_sequence);
 if(!printable.length){popup.close();notifyPlanning('No printable scheduled jobs match these filters. Unscheduled and Needs review jobs are excluded.','warning');return}

 const documentHtml=renderPlanPrint(
  printable,
  dateLabel(dateFilter.value),
  shiftFilter.value,
  new Date().toLocaleString('en-GB',{timeZone:'Asia/Kolkata'})+' IST'
 );
 popup.document.open();
 popup.document.write(documentHtml);
 popup.document.close();
 popup.focus();

 notifyPlanning(`Print preview opened: ${printable.length} operations. Use Print / Save as PDF on the sheet.`,'success');
}
// cnc-plan-list-v19
const listColumns:{key:keyof PlanRow;label:string;width:number}[]=[
 {key:'plan_date',label:'Plan Date',width:115},
 {key:'shift_name',label:'Shift',width:90},
 {key:'zone',label:'Zone',width:65},
 {key:'machine_no',label:'Machine',width:100},
 {key:'machine_sequence',label:'Seq.',width:60},
 {key:'job_card_no',label:'JC No',width:125},
 {key:'work_order_no',label:'WO No',width:120},
 {key:'sales_order_no',label:'SO No',width:115},
 {key:'item_code',label:'Item Code',width:145},
 {key:'item_name',label:'Item Name',width:275},
 {key:'shop_process',label:'Operation',width:175},
 {key:'job_card_quantity',label:'Qty',width:70},
 {key:'operator_name',label:'Operator',width:200},
 {key:'plan_status',label:'Status',width:120},
 {key:'last_updated_by',label:'Updated By',width:130}
];
onMounted(()=>load());


// cnc-missing-fields-v18
function displayField(v:unknown):string {
 const text=v==null?'':String(v).trim();
 return !text||text==='No WO'||/^[?\uFFFD\u2013\u2014-]+$/.test(text)?'-':text;
}
</script>
<template>
<section class="cnc-plan-screen">
 <div class="cnc-plan-top"><div><h2>Saved production plans</h2><p>Saved plans from What to Plan. Use this screen to filter and print.</p></div><div><Button label="What to Plan" icon="pi pi-arrow-left" outlined @click="emit('back')"/><Button label="Refresh" icon="pi pi-refresh" severity="secondary" outlined :disabled="loading||saving" @click="load()"/><Button label="Print plan" icon="pi pi-print" :disabled="loading||saving" @click="printPlan"/></div></div>
 <div class="cnc-plan-counts"><span><b>{{displayField(counts.scheduled)}}</b> Scheduled</span><span><b>{{displayField(counts.review)}}</b> Needs review</span></div>
 <div class="cnc-plan-filters" @change="page=1"><label>Plan date<input v-model="dateFilter" type="date"></label><label>Shift<Select v-model="shiftFilter" :options="shifts" showClear placeholder="All shifts"/></label><label>Zone<Select v-model="zoneFilter" :options="zones" showClear placeholder="All zones" @update:model-value="machineFilter=null;page=1"/></label><label>Machine<Select v-model="machineFilter" :options="machines" optionLabel="label" optionValue="id" filter showClear placeholder="All machines"/></label><label>Status<Select v-model="statusFilter" :options="['ALL','Scheduled','Needs review']"/></label><label class="cnc-plan-search">Search<input v-model="query" type="search" placeholder="JC, WO, SO, item or operator" @input="page=1"></label><button class="cnc-link" @click="reset">Reset filters</button></div>


 <div class="cnc-plan-filter-summary">
  <span>{{filtered.length}} matching plans</span>
  <span v-if="Object.keys(columnFilters).length">
   {{Object.keys(columnFilters).length}} column filters active
  </span>
  <button v-if="Object.keys(columnFilters).length||columnSort"
   @click="clearColumns">
   Clear column filters / sort
  </button>
 </div>
 <div class="cnc-plan-table-wrap" :aria-busy="loading">
 <table class="cnc-plan-table cnc-plan-separate">
 <colgroup>
  <col v-for="c in listColumns" :key="c.key"
   :style="{width:c.width+'px'}">
 </colgroup>
 <thead><tr>
  <th v-for="c in listColumns" :key="c.key"
   :style="{width:c.width+'px',minWidth:c.width+'px'}">
   
<div class="cnc-plan-header">
 <span>{{c.label}}</span>
 <button class="cnc-plan-filter-button"
  :class="{active:columnFilters[c.key]!==undefined||columnSort===c.key}"
  :aria-label="'Filter '+c.label"
  :title="'Filter '+c.label"
  :aria-pressed="columnFilters[c.key]!==undefined"
  @click.stop="openColumn(c.key)">
  <i :class="columnSort===c.key?(columnDirection==='asc'?'pi pi-sort-amount-up-alt':'pi pi-sort-amount-down'):'pi pi-filter'"
   aria-hidden="true"></i>
 </button>
</div>

  </th>
 </tr></thead>
 <tbody>
 <tr v-if="!visible.length">
  <td :colspan="listColumns.length">
   {{loading?'Loading plan...':'No saved plans match these filters.'}}
  </td>
 </tr>
 <tr v-for="r in visible" :key="r.job_card_item_id+':'+r.process_day_id">
  <td v-for="c in listColumns" :key="c.key"
   :title="displayField(r[c.key])"
   :class="{'cnc-plan-number':c.key==='machine_sequence'||c.key==='job_card_quantity'}">
   <template v-if="c.key==='plan_date'">
    {{displayField(dateLabel(r.plan_date))}}
   </template>
   <span v-else-if="c.key==='plan_status'"
    :class="['cnc-plan-badge',r.plan_status==='Needs review'?'review':'scheduled']">
    {{displayField(r.plan_status)}}
   </span>
   <template v-else>{{displayField(r[c.key])}}</template>
  </td>
 </tr>
 </tbody>
 </table>
 </div>

 <div class="cnc-plan-footer"><span>{{displayField(filtered.length)}} assignments · Page {{displayField(currentPage)}} / {{displayField(pages)}}</span><Button icon="pi pi-angle-left" text aria-label="Previous plan page" :disabled="currentPage<=1" @click="page=currentPage-1"/><Button icon="pi pi-angle-right" text aria-label="Next plan page" :disabled="currentPage>=pages" @click="page=currentPage+1"/></div>
 <p class="cnc-plan-note">Create or edit plans in What to Plan. Sequence is unique per machine, date and shift. Shift dates refer to the day the shift starts. Print uses all matching scheduled rows across pages; Unscheduled and Needs review rows are excluded.</p>


 <ColumnFilter
  :open="columnOpen"
  :label="columnLabel"
  :values="columnOptions"
  :selected="columnFilters[columnKey]"
  @close="columnOpen=false"
  @apply="applyColumn"
  @sort="sortColumn"/>
</section>
</template>

<style scoped>
.cnc-plan-separate{
 table-layout:fixed;width:max-content;min-width:100%
}
.cnc-plan-separate th{
 position:sticky;top:0;background:#edf3f9;z-index:2
}
.cnc-plan-separate td{
 height:44px;white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis;padding:8px 10px;font-size:12px
}
.cnc-plan-separate td.cnc-plan-number{
 text-align:right;font-variant-numeric:tabular-nums
}
.cnc-plan-top h2{font-size:18px;color:#173c61}
.cnc-plan-top :deep(.p-button:not(.p-button-outlined)){
 background:#185b96;border-color:#185b96
}
.cnc-plan-table-wrap{max-height:58vh;overflow:auto}
</style>

<style scoped>
.cnc-plan-header{
 display:flex;
 align-items:center;
 justify-content:space-between;
 gap:5px;
}
.cnc-plan-filter-button{
 display:inline-flex;
 align-items:center;
 justify-content:center;
 width:25px;
 height:26px;
 flex-shrink:0;
 border:0;
 border-radius:4px;
 background:transparent;
 color:#71849b;
 cursor:pointer;
}
.cnc-plan-filter-button:hover,
.cnc-plan-filter-button.active{
 background:#dceafa;
 color:#125d9b;
}
.cnc-plan-filter-button:focus-visible{
 outline:2px solid #125d9b;
 outline-offset:2px;
}
.cnc-plan-filter-summary{
 display:flex;
 align-items:center;
 gap:14px;
 padding:9px 18px;
 border-top:1px solid #e2e8f0;
 background:#f7faff;
 font-size:12px;
 color:#52657a;
}
.cnc-plan-filter-summary button{
 background:none;
 border:0;
 color:#125d9b;
 cursor:pointer;
 font:inherit;
}
</style>
