import {ref} from 'vue';
import type {Job,Machine,Operator,Draft} from './types';
export function notifyPlanning(message:string,type:'success'|'warning'|'error'|'info'='info'){
 const host=window as typeof window & {ERP?:{toast:(message:string,type:string,options?:{timeout:number})=>void};showToast?:(message:string,type:string)=>void};
 if(host.ERP?.toast)host.ERP.toast(message,type,{timeout:type==='error'||type==='warning'?8000:4000});
 else if(host.showToast)host.showToast(message,type);
 else window.alert(message);
}
export function usePlanning(){
 const rows=ref<Job[]>([]),machines=ref<Machine[]>([]),operators=ref<Operator[]>([]),loading=ref(false),canEdit=ref(false),error=ref(''),notice=ref(''),csrf=ref(''),busy=ref<number|null>(null);
 let readOnlyNotified=false;
 async function json(url:string,init:RequestInit={}){const response=await fetch(url,{credentials:'same-origin',cache:'no-store',...init});let data;try{data=await response.json()}catch{throw new Error('Session expired or server returned an unexpected response. Log in and refresh.')}if(!response.ok||!data.success)throw new Error(data.error||`Request failed (${response.status})`);return data}
 async function load(silent=false){loading.value=true;error.value='';try{const data=await json('/api/cnc-intake/rows?view=table&item_times=1');rows.value=data.rows;machines.value=data.machines;operators.value=data.operators;canEdit.value=data.can_edit;csrf.value=data.csrf_token;if(!canEdit.value&&!readOnlyNotified&&!silent){notifyPlanning('Read-only access. Assignment changes require planner permissions.','warning');readOnlyNotified=true}return true}catch(e){error.value=e instanceof Error?e.message:'Unable to load jobs';if(!silent)notifyPlanning(error.value,'error');return false}finally{loading.value=false}}
 async function mutate(row:Job,draft:Draft,remove=false,quiet=false){busy.value=row.job_card_item_id;error.value='';notice.value='';try{const payload:Record<string,number|string|null>={job_card_item_id:row.job_card_item_id,process_day_id:row.process_day_id,expected_revision:draft.revision};if(!remove){payload.machine_id=draft.machine;payload.operator_master_id=draft.operator;payload.plan_date=draft.planDate;payload.shift_name=draft.shift;payload.machine_sequence=draft.sequence}await json('/api/cnc-intake/'+(remove?'delete':'assign'),{method:'POST',headers:{'Content-Type':'application/json','X-CNC-Intake-CSRF':csrf.value},body:JSON.stringify(payload)});const ok=await load(true);notice.value=remove?'Assignment deleted. Job card and production data are unchanged.':'Plan saved.';if(!ok)notice.value+=' Saved successfully, but refresh failed. Refresh before editing again.';if(!quiet)notifyPlanning(notice.value,ok?'success':'warning');return true}catch(e){error.value=e instanceof Error?e.message:'Unable to save';if(!quiet)notifyPlanning(error.value,'error');return false}finally{busy.value=null}}
 async function setReadiness(row:Job,chip:string,state:string){
  busy.value=row.job_card_item_id;error.value='';notice.value='';
  try{await json('/api/cnc-intake/readiness',{method:'POST',headers:{'Content-Type':'application/json','X-CNC-Intake-CSRF':csrf.value},body:JSON.stringify({job_card_item_id:row.job_card_item_id,process_day_id:row.process_day_id,expected_revision:row.readiness_revision,chip,state})});const ok=await load(true);notice.value=ok?'Readiness saved.':'Readiness saved, but refresh failed. Refresh before editing again.';notifyPlanning(notice.value,ok?'success':'warning');return true}
  catch(e){error.value=e instanceof Error?e.message:'Unable to save readiness';notifyPlanning(error.value,'error');return false}finally{busy.value=null}
 }
 return {rows,machines,operators,csrf,loading,canEdit,error,notice,busy,load,mutate,setReadiness};
}
