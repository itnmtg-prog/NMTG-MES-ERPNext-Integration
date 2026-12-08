<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue';

// Read-only JMS Attendance Dashboard: never invents missing attendance records.
const api = '/api/attendance-dashboard';
function localIso() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
}
const reportDate = ref(localIso());
const period = ref('today');
const department = ref('');
const shift = ref('');
const trendDays = ref(14);
const busy = ref(false);
const downloadBusy = ref(false);
const error = ref('');
const report = ref(null);
const previewOpen = ref(false);
const previewLoading = ref(false);
const previewView = ref('records');
const previewHeaders = ref([]);
const previewRows = ref([]);
const previewError = ref('');
let sequence = 0;
let previewSequence = 0;

function query(extra = {}) {
  return new URLSearchParams({date:reportDate.value, period:period.value,
    department:department.value, shift:shift.value,
    trend_days:String(trendDays.value), ...extra}).toString();
}
function toast(message, type = 'error') {
  if (window.ERP && typeof window.ERP.toast === 'function') window.ERP.toast(message, type);
}
async function loadOverview() {
  const current = ++sequence;
  busy.value = true;
  error.value = '';
  try {
    const response = await fetch(`${api}/overview?${query()}`, {credentials:'same-origin',cache:'no-store'});
    const data = await response.json();
    if (!response.ok || !data.success) throw new Error(data.error || `HTTP ${response.status}`);
    if (current !== sequence) return;
    report.value = data;
  } catch (e) {
    if (current !== sequence) return;
    report.value = null;
    error.value = e.message || 'Unable to load dashboard';
    toast(error.value);
  } finally {
    if (current === sequence) busy.value = false;
  }
}
const summary = computed(() => report.value?.summary || {});
const trend = computed(() => report.value?.trend || []);
const departments = computed(() => report.value?.departments || []);
const shifts = computed(() => report.value?.shifts || []);
const exceptions = computed(() => report.value?.exceptions || []);
const exceptionFilter = ref('all');
const filteredExceptions = computed(() => exceptionFilter.value === 'all' ? exceptions.value : exceptions.value.filter(r => r.status === exceptionFilter.value));
const uniqueDepartments = computed(() => report.value?.departments_available || []);
const total = computed(() => Number(summary.value.total || 0));
const counts = computed(() => [Number(summary.value.present||0),Number(summary.value.absent||0),Number(summary.value.unrecorded||0)]);
const percentages = computed(() => counts.value.map(n => total.value ? 100*n/total.value : 0));
const donutStyle = computed(() => ({background: `conic-gradient(#4199db 0% ${percentages.value[0]}%,#edaeb5 ${percentages.value[0]}% ${percentages.value[0]+percentages.value[1]}%,#dae4ee ${percentages.value[0]+percentages.value[1]}% 100%)`}));
const metrics = computed(() => [
  {label: period.value === 'today' ? 'Employees' : 'Employee-days', value: num(summary.value.total), detail: period.value === 'today' ? 'In selected workforce' : 'Across selected reporting days', color:'ink'},
  {label:'Present', value:num(summary.value.present), detail:'Saved present records', color:'green'},
  {label:'Absent', value:num(summary.value.absent), detail:'Saved absent records', color:'red'},
  {label:'Unrecorded', value:num(summary.value.unrecorded), detail:'Missing entries, not automatically absent', color:'ink'},
  {label:'Attendance rate', value:`${Number(summary.value.rate||0).toFixed(1)}%`, detail:'Present ÷ recorded entries', color:'ink'},
  {label:'Overtime', value:hours(summary.value.overtime),detail:'Additional hours recorded',color:'ink'},
  {label:'Short leave',value:hours(summary.value.shortleave),detail:'Hours deducted',color:'ink'},
  {label:'Net hours',value:hours(summary.value.net),detail:'Shift + overtime − short leave',color:'ink'}
]);
function num(n) { return Number(n||0).toLocaleString('en-IN'); }
function hours(m) { return `${(Number(m||0)/60).toFixed(2)}h`; }
function percent(n,d) { return d ? Math.round(100*n/d*10)/10 : 0; }
function weekday(s) { const d=new Date(`${s}T12:00:00`); return `${d.getDate()}/${d.getMonth()+1}`; }
function dateLabel(s) { if (!s) return ''; const d=new Date(`${s}T12:00:00`); return d.toLocaleDateString('en-IN',{day:'2-digit',month:'short',year:'numeric'}); }
function barHeight(day, field) { const t=Number(day.total||0); return t ? Math.max(0,100*Number(day[field]||0)/t) : 0; }
function focusTrend(day) { if (!day?.date) return; reportDate.value=day.date; period.value='today'; }

// Parse the real protected CSV endpoint for a complete report preview.
function parseCSV(input) {
  const text = input.replace(/^\uFEFF/,'');
  const rows=[]; let row=[], field='', quoted=false;
  for (let i=0;i<text.length;i++) {
    const c=text[i];
    if (c==='"') { if (quoted && text[i+1]==='"') {field+='"';i++;} else quoted=!quoted; }
    else if (c===',' && !quoted) {row.push(field);field='';}
    else if ((c==='\n'||c==='\r') && !quoted) {
      if(c==='\r'&&text[i+1]==='\n') i++;
      row.push(field);field='';if(row.some(v=>v!=='')) rows.push(row);row=[];
    } else field+=c;
  }
  if(field!==''||row.length) {row.push(field);rows.push(row);}
  return rows;
}
async function fetchCSV(view) {
  const response = await fetch(`${api}/export.csv?${query({view})}`, {credentials:'same-origin',cache:'no-store'});
  if(!response.ok) {
    let message=`Report download failed (${response.status})`;
    try { const d=await response.json(); message=d.error||message; } catch (_) {}
    throw new Error(message);
  }
  if (!(response.headers.get('Content-Type')||'').toLowerCase().includes('text/csv')) throw new Error('Report session expired. Sign in again.');
  const raw=await response.text();
  const disposition=response.headers.get('Content-Disposition')||'';
  const found=/filename="?([^";]+)"?/i.exec(disposition);
  return {raw, filename:found?.[1]||`attendance_${view}.csv`};
}
async function showPreview(view='records') {
  const requestId = ++previewSequence;
  previewView.value=view; previewOpen.value=true;
  previewLoading.value=true; previewError.value=''; previewHeaders.value=[];previewRows.value=[];
  try {
    const {raw}=await fetchCSV(view);
    if (requestId !== previewSequence || !previewOpen.value) return;
    const parsed=parseCSV(raw);
    previewHeaders.value=parsed[0]||[];
    previewRows.value=parsed.slice(1);
  } catch (e) { if (requestId === previewSequence && previewOpen.value) {previewError.value=e.message||'Could not load report';toast(previewError.value);} }
  finally { if(requestId === previewSequence) previewLoading.value=false; }
}
async function downloadCSV(view='records') {
  if(downloadBusy.value)return;
  downloadBusy.value=true;
  try {
    const {raw,filename}=await fetchCSV(view);
    const link=document.createElement('a');
    const href=URL.createObjectURL(new Blob([raw],{type:'text/csv;charset=utf-8'}));
    link.href=href;link.download=filename;document.body.appendChild(link);link.click();link.remove();
    setTimeout(()=>URL.revokeObjectURL(href),1000);
    toast('Report downloaded successfully.','success');
  } catch(e) {toast(e.message||'CSV download failed');error.value=e.message||'CSV download failed';}
  finally {downloadBusy.value=false;}
}
function closePreview(){previewOpen.value=false;++previewSequence;}
function onKey(e){ if(e.key==='Escape'&&previewOpen.value)closePreview(); }
watch([reportDate,period,department,shift,trendDays],()=>{closePreview();void loadOverview();});
onMounted(()=>{document.addEventListener('keydown',onKey);void loadOverview();});
onBeforeUnmount(()=>document.removeEventListener('keydown',onKey));
</script>

<template>
  <main class="ad-dashboard">
    <header class="ad-header">
      <div><div class="ad-breadcrumb">NMTG <b>›</b> WORKFORCE <b>›</b> DASHBOARD</div>
        <h1>Attendance Dashboard</h1>
        <p>Workforce availability, time adjustments &amp; attendance trends</p>
      </div>
      <div class="ad-actions">
        <label class="ad-date-field">Reporting date<input v-model="reportDate" type="date" aria-label="Reporting date" /></label>
        <button class="ad-btn" type="button" @click="showPreview('records')"><i class="pi pi-file"></i> View report</button>
        <button class="ad-btn ad-export" type="button" :disabled="downloadBusy" @click="downloadCSV('records')"><i class="pi pi-download"></i> Export CSV</button>
      </div>
    </header>

    <div class="ad-filters">
      <div class="ad-period" role="group" aria-label="Reporting period">
        <button type="button" :class="{active:period==='today'}" @click="period='today'">Selected day</button>
        <button type="button" :class="{active:period==='week'}" @click="period='week'">Last 7 days</button>
        <button type="button" :class="{active:period==='month'}" @click="period='month'">Last 30 days</button>
      </div>
      <select v-model="department" aria-label="Department filter"><option value="">All departments</option><option v-for="d in uniqueDepartments" :key="d" :value="d">{{ d }}</option></select>
      <select v-model="shift" aria-label="Shift filter"><option value="">All shifts</option><option value="General">General</option><option value="Day">Day</option><option value="Night">Night</option></select>
      <span class="ad-live"><span></span> LIVE JMS DATA</span>
    </div>
    <p v-if="error" class="ad-error" role="alert">{{ error }} <button @click="loadOverview">Retry</button></p>
    <p v-if="busy" class="ad-loading" role="status">Loading attendance analytics…</p>

    <section class="ad-metrics" aria-label="Attendance overview">
      <div v-for="card in metrics" :key="card.label" class="ad-metric">
        <div class="ad-metric-label">{{ card.label }}</div>
        <div class="ad-metric-value" :class="card.color">{{ busy && !report ? '—' : card.value }}</div>
        <div class="ad-metric-detail">{{ card.detail }}</div>
      </div>
    </section>

    <div class="ad-layout">
      <section class="ad-panel">
        <header class="ad-panel-header"><div><h2>Attendance trend</h2><p>Daily status distribution · click any bar to inspect its date</p></div>
          <select v-model.number="trendDays" aria-label="Trend days"><option :value="7">7 days</option><option :value="14">14 days</option><option :value="30">30 days</option></select>
        </header>
        <div class="ad-chart">
          <div class="ad-legend"><span><i class="blue"></i> Present</span><span><i class="pink"></i> Absent</span><span><i class="gray"></i> Unrecorded</span><small>Share of employee-day records</small></div>
          <div class="ad-trend-stage"><div class="ad-chart-guides"><div>100%</div><div>75%</div><div>50%</div><div>25%</div><div>0%</div></div>
            <div class="ad-bars"><button v-for="day in trend" :key="day.date" type="button" class="ad-bar" :class="{selected:day.date===reportDate}" :title="`${dateLabel(day.date)} · ${day.present} present, ${day.absent} absent, ${day.unrecorded} unrecorded`" @click="focusTrend(day)">
              <span class="ad-barstack"><span class="ad-bar-present" :style="{height:barHeight(day,'present')+'%'}"></span><span class="ad-bar-absent" :style="{height:barHeight(day,'absent')+'%'}"></span><span class="ad-bar-unrecorded" :style="{height:barHeight(day,'unrecorded')+'%'}"></span></span>
              <span class="ad-bar-date">{{ weekday(day.date) }}</span></button>
            </div>
          </div>
        </div>
        <footer class="ad-panel-footer"><span>Showing {{ trend.length }} dates through {{ dateLabel(reportDate) }}</span><span>Click a bar to inspect that date</span></footer>
      </section>

      <section class="ad-panel ad-composition">
        <header class="ad-panel-header"><div><h2>Attendance composition</h2><p>{{ period==='today' ? 'Selected day' : period==='week' ? 'Last 7 days' : 'Last 30 days' }} · current filters</p></div>
          <button class="ad-link" type="button" @click="showPreview('records')">Breakdown</button></header>
        <div class="ad-composition-body"><div class="ad-donut" :style="donutStyle"><div class="ad-donut-inside"><strong>{{ Number(summary.rate||0).toFixed(1) }}%</strong><span>ATTENDANCE RATE</span></div></div>
          <div class="ad-composition-legend"><div><span><i class="blue"></i> Present</span><strong>{{ num(summary.present) }}</strong></div><div><span><i class="pink"></i> Absent</span><strong>{{ num(summary.absent) }}</strong></div><div><span><i class="gray"></i> Unrecorded</span><strong>{{ num(summary.unrecorded) }}</strong></div><p>Unrecorded entries are excluded from attendance-rate calculation until marked Present or Absent.</p></div>
        </div>
      </section>
    </div>

    <div class="ad-layout ad-secondary">
      <section class="ad-panel">
        <header class="ad-panel-header"><div><h2>Department-wise attendance</h2><p>Present / Absent / Unrecorded by department</p></div><button type="button" class="ad-link" @click="downloadCSV('departments')">Export departments</button></header>
        <div class="ad-departments"><button v-for="d in departments" :key="d.department" type="button" class="ad-dept-row" :title="`Filter by ${d.department}`" @click="department=d.department"><span class="ad-dept-name">{{ d.department }}</span>
          <span class="ad-progress"><i class="blue" :style="{width:percent(d.present,d.total)+'%'}"></i><i class="pink" :style="{width:percent(d.absent,d.total)+'%'}"></i><i class="gray" :style="{width:percent(d.unrecorded,d.total)+'%'}"></i></span>
          <span class="ad-dept-rate">{{ Number(d.rate||0).toFixed(1) }}%<small>{{ d.present }}/{{ d.total }}</small></span></button>
          <p v-if="!departments.length" class="ad-none">No records match these filters.</p>
        </div>
      </section>
      <section class="ad-panel">
        <header class="ad-panel-header"><div><h2>Shift coverage</h2><p>Recorded shifts in the selected period</p></div></header>
        <div class="ad-shifts"><button v-for="s in shifts" :key="s.name" type="button" class="ad-shift-card" @click="shift=s.name"><span>{{ s.name.toUpperCase() }}</span><strong>{{ num(s.total) }} <small>records</small></strong><p>{{ s.duration }} · {{ hours(s.net) }} net</p></button></div>
        <div class="ad-shift-metrics"><div><span>Total overtime</span><strong>{{ hours(summary.overtime) }}</strong></div><div><span>Total short leave</span><strong>{{ hours(summary.shortleave) }}</strong></div><div><span>Net working time</span><strong>{{ hours(summary.net) }}</strong></div></div>
        <p class="ad-shift-foot">Shift filters include saved records with that shift. Absent and Unrecorded records have no shift assigned.</p>
      </section>
    </div>

    <section class="ad-panel ad-attention">
      <header class="ad-panel-header"><div><h2>Attention required</h2><p>Absent or unrecorded employee-day entries</p></div><div class="ad-attention-tools"><select v-model="exceptionFilter" aria-label="Filter attendance exceptions"><option value="all">All exceptions</option><option value="Absent">Absent only</option><option value="Unrecorded">Unrecorded only</option></select><span class="ad-attention-count">{{ num(report?.exception_count) }} entries</span></div></header>
      <div class="ad-attention-scroll"><table><thead><tr><th>Date</th><th>Employee</th><th>Department</th><th>Status</th><th>Shift</th></tr></thead><tbody>
        <tr v-for="item in filteredExceptions" :key="item.date+'-'+item.employee_id"><td>{{ dateLabel(item.date) }}</td><td>{{ item.employee_name }}</td><td>{{ item.department }}</td><td><span class="ad-tag" :class="item.status==='Absent'?'absent':'unrecorded'">{{ item.status }}</span></td><td>{{ item.shift||'—' }}</td></tr>
        <tr v-if="!filteredExceptions.length"><td colspan="5" class="ad-none">No exceptions match the current filters.</td></tr>
      </tbody></table></div>
      <footer class="ad-panel-footer"><span v-if="report?.exception_count>exceptions.length">Showing first {{ exceptions.length }} of {{ num(report.exception_count) }} exceptions</span><span v-else>Attendance exceptions use saved records and unrecorded gaps.</span><button class="ad-link" type="button" @click="showPreview('records')">View full report</button></footer>
    </section>

    <div v-if="previewOpen" class="ad-modal-shade" @click.self="closePreview"><section class="ad-modal" role="dialog" aria-modal="true" aria-label="Attendance report preview">
      <header><div><h2>Attendance report</h2><p>{{ dateLabel(reportDate) }} · {{ period==='today'?'Selected day':period==='week'?'Last 7 days':'Last 30 days' }}</p></div><button class="ad-modal-x" aria-label="Close report" @click="closePreview"><i class="pi pi-times"></i></button></header>
      <div class="ad-modal-tools"><div class="ad-period"><button type="button" :class="{active:previewView==='records'}" @click="showPreview('records')">Employee records</button><button type="button" :class="{active:previewView==='departments'}" @click="showPreview('departments')">Department summary</button></div><button class="ad-btn ad-export" :disabled="downloadBusy" @click="downloadCSV(previewView)"><i class="pi pi-download"></i> Download CSV</button></div>
      <p v-if="previewLoading" class="ad-none">Loading report preview…</p><p v-else-if="previewError" class="ad-error">{{ previewError }}</p>
      <template v-else><div class="ad-preview-scroll"><table><thead><tr><th v-for="(h,i) in previewHeaders" :key="i">{{ h }}</th></tr></thead><tbody><tr v-for="(row,i) in previewRows.slice(0,100)" :key="i"><td v-for="(cell,j) in row" :key="j">{{ cell }}</td></tr><tr v-if="!previewRows.length"><td :colspan="previewHeaders.length||1" class="ad-none">No records match this report.</td></tr></tbody></table></div><p class="ad-preview-foot">Showing {{ Math.min(100,previewRows.length) }} of {{ num(previewRows.length) }} rows · CSV includes all rows.</p></template>
    </section></div>
  </main>
</template>
