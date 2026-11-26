<script setup>
import { computed, nextTick, ref } from 'vue';

const examples = [
  { icon:'📋', title:'Pending Job Cards', text:'Show pending-quantity Job Cards in CNC Machining for the last 30 days, export to Excel.' },
  { icon:'📊', title:'Stage-wise Production', text:'Generate an all-history WIP stage summary with planned, actual and pending quantities, grouped by stage.' },
  { icon:'⏰', title:'Overdue Orders', text:'Show overdue, unfinished Job Cards with delivery dates before today. Export to PDF.' },
  { icon:'🔍', title:'Process Delays', text:'Show manufacturing processes whose elapsed days exceeded planned days during November 2026.' },
];
const messages = ref([
  { id: 'hello', role: 'assistant', text: 'Describe the production report you need. I’ll interpret your request, retrieve matching records from JMS, and prepare a PDF or Excel file. You can also refine a previous request in the chat.' }
]);
const input = ref('');
const format = ref('xlsx');
const busy = ref(false);
const error = ref('');
const scroller = ref(null);
const history = ref([]);
const result = ref(null);
const hasReport = computed(() => result.value?.download_url);

function applyExample(item) { input.value = item.text; format.value = /PDF/i.test(item.text) ? 'pdf' : 'xlsx'; }
function clearChat() { messages.value = [messages.value[0]]; history.value = []; result.value = null; error.value = ''; input.value = ''; }
function asText(value) { return value === null || value === undefined || value === '' ? '—' : String(value); }
function readableDate(d) { return d || 'All history'; }
function timestamp() { return new Intl.DateTimeFormat('en-IN', { hour: '2-digit', minute:'2-digit' }).format(new Date()); }
async function scrollDown() { await nextTick(); if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight; }
async function generate() {
  const prompt = input.value.trim();
  if (!prompt || busy.value) return;
  if (prompt.length > 1200) { error.value = 'Please shorten your report request to 1,200 characters.'; return; }
  error.value = '';
  const prior = history.value.slice(-3);
  history.value.push(prompt);
  messages.value.push({id: String(Date.now()) + 'user', role:'user', text:prompt, time:timestamp()});
  input.value = '';
  result.value = null;
  busy.value = true;
  await scrollDown();
  try {
    const res = await fetch('/api/ai-reports/generate', {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type':'application/json', 'X-JMS-AI-Report':'1'},
      body: JSON.stringify({message: prompt, format:format.value, history: prior})
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok || !json.success) throw new Error(json.error || `Report request failed (HTTP ${res.status})`);
    result.value = json;
    messages.value.push({id:String(Date.now())+'assistant',role:'assistant',
      text:json.narrative || 'JMS report generated.', time:timestamp(), report:json});
  } catch(e) {
    error.value = e.message || 'Could not generate this report.';
    messages.value.push({id:String(Date.now())+'error',role:'error',text:error.value, time:timestamp()});
  } finally { busy.value = false; await scrollDown(); }
}
function downloadReport(url) { if (typeof url === 'string' && url.startsWith('/api/ai-reports/download/')) window.location.href = url; }
</script>

<template>
<div class="page">
  <header class="topbar">
    <div class="brand">
      <div class="brand-mark">N</div>
      <div><div class="brand-upper">NMTG <span>/ JMS</span></div><div class="brand-sub">Manufacturing Intelligence</div></div>
    </div>
    <div class="top-actions">
      <span class="env"><span class="dot"></span> Connected to JMS</span>
      <a class="back" href="/dispatch-planning/records">← Dispatch Planning</a>
    </div>
  </header>
  <div class="layout">
    <aside class="sidebar">
      <div class="side-label">REPORTING WORKSPACE</div>
      <div class="side-heading"><span class="side-icon">✦</span> AI Report Assistant</div>
      <p class="side-copy">Ask questions about Job Cards, production stages, overdue work and process delays.</p>
      <div class="section-caption">START WITH AN EXAMPLE</div>
      <button v-for="(ex,i) in examples" :key="i" type="button" class="example" :disabled="busy" @click="applyExample(ex)">
        <span class="emoji">{{ ex.icon }}</span><span>{{ ex.title }}</span><span class="arrow">›</span>
      </button>
      <div class="side-divider"></div>
      <button class="reset" type="button" :disabled="busy" @click="clearChat">↻ &nbsp; New conversation</button>
      <div class="side-notice"><strong>Data accuracy</strong><p>All figures come from read-only, validated JMS queries. AI interprets results; it does not write to your database.</p></div>
      <div class="small-print">V1 · Production reporting<br/>Admin / Plant Head access</div>
    </aside>
    <main class="chat-main">
      <div class="chat-head"><div><div class="eyebrow">DATA & ANALYTICS / AI REPORTS</div><h1>What report can I prepare?</h1><p>Describe it naturally, then download a report with real JMS data.</p></div><div class="mini-icon">✦</div></div>
      <div ref="scroller" class="thread" aria-live="polite">
        <div v-for="message in messages" :key="message.id" class="message" :class="message.role">
          <div class="avatar">{{ message.role === 'user' ? 'U' : message.role === 'error' ? '!' : '✦' }}</div>
          <div class="msg-main"><div class="msg-meta">{{ message.role === 'user' ? 'You' : message.role === 'error' ? 'Report error' : 'JMS AI' }} <time v-if="message.time">{{ message.time }}</time></div>
            <div class="msg-bubble">{{ message.text }}</div>
            <div v-if="message.report" class="result-card">
              <div class="result-top"><span class="file-circle">{{ message.report.plan.format === 'pdf' ? 'PDF' : 'XLS' }}</span><div class="file-title"><strong>{{ message.report.plan.title }}</strong><small>{{ message.report.summary.scope }} · {{ message.report.summary.record_count }} result rows/groups</small></div><span class="ready">READY</span></div>
              <div class="metric-strip">
                <div><span>Result rows/groups</span><strong>{{ message.report.summary.record_count }}</strong></div>
                <div v-if="message.report.summary.planned_qty !== undefined"><span>Planned (Nos.)</span><strong>{{ Number(message.report.summary.planned_qty).toLocaleString('en-IN') }}</strong></div>
                <div v-if="message.report.summary.pending_qty !== undefined"><span>Pending (Nos.)</span><strong>{{ Number(message.report.summary.pending_qty).toLocaleString('en-IN') }}</strong></div>
                <div v-if="message.report.summary.max_delay_days !== undefined"><span>Max delay</span><strong>{{ message.report.summary.max_delay_days }}d</strong></div>
              </div>
              <div v-if="message.report.preview?.length" class="preview-wrap"><div class="preview-title">DATA PREVIEW <span>First {{ message.report.preview_count }} rows</span></div>
                <div class="preview-scroll"><table><thead><tr><th v-for="col in message.report.columns" :key="col">{{ col }}</th></tr></thead><tbody><tr v-for="(row,i) in message.report.preview" :key="i"><td v-for="col in message.report.columns" :key="col" :title="asText(row[col])">{{ asText(row[col]) }}</td></tr></tbody></table></div>
              </div>
              <div class="result-footer"><div class="download-tip">Generated locally · Link expires in 30 minutes</div><button type="button" class="download" @click="downloadReport(message.report.download_url)">↓ &nbsp; Download {{ message.report.plan.format === 'pdf' ? 'PDF' : 'Excel' }}</button></div>
            </div>
          </div>
        </div>
        <div v-if="busy" class="message assistant"><div class="avatar">✦</div><div class="msg-main"><div class="msg-meta">JMS AI</div><div class="working"><span class="spinner"></span> Interpreting request, checking JMS and preparing your report…</div></div></div>
      </div>
      <div class="composer"><div class="compose-box"><textarea v-model="input" rows="2" maxlength="1200" :disabled="busy" placeholder="Example: List overdue CNC Job Cards from 1 Nov to 20 Nov 2026 grouped by stage..." @keydown.enter.exact.prevent="generate"></textarea><div class="composer-footer"><div class="format-picker"><label for="report-format">Export as</label><select id="report-format" v-model="format" :disabled="busy"><option value="xlsx">Excel (.xlsx)</option><option value="pdf">PDF (.pdf)</option></select></div><span class="hint">Enter to send · Shift+Enter for a new line</span><button type="button" class="send" :disabled="busy || !input.trim()" @click="generate">{{busy?'Generating…':'Generate report'}} <span>↗</span></button></div></div><p class="footnote">AI may be inaccurate in interpretation. Report values come from JMS. V1 is limited to Job Card and production-stage data.</p></div>
    </main>
  </div>
</div>
</template>

<style>
:root{font-family:Inter,system-ui,-apple-system,'Segoe UI',Arial,sans-serif;background:#f3f6fa;color:#192c43}*{box-sizing:border-box}body{margin:0}button,select,textarea{font:inherit}button{cursor:pointer}button:disabled{cursor:not-allowed;opacity:.55}.page{min-height:100vh}.topbar{height:72px;border-bottom:1px solid #dfe7ef;background:#fff;display:flex;align-items:center;justify-content:space-between;padding:0 32px}.brand{display:flex;align-items:center;gap:12px}.brand-mark{width:38px;height:38px;border-radius:11px;background:#163d68;color:white;display:grid;place-items:center;font-weight:800;font-size:23px}.brand-upper{font-size:14px;font-weight:800;letter-spacing:.05em}.brand-upper span{font-weight:600;color:#8ba1b4}.brand-sub{font-size:11px;color:#718399;margin-top:3px}.top-actions{display:flex;align-items:center;gap:21px}.env{display:flex;align-items:center;gap:7px;color:#537266;font-size:12px;font-weight:600}.dot{background:#23a67b;width:7px;height:7px;border-radius:50%}.back{color:#3f6489;text-decoration:none;font-size:12px;font-weight:700}.layout{display:grid;grid-template-columns:286px minmax(0,1fr);min-height:calc(100vh - 72px)}.sidebar{background:#fff;border-right:1px solid #dfe7ef;padding:29px 19px;display:flex;flex-direction:column;gap:0}.side-label,.section-caption,.eyebrow,.preview-title{font-size:10px;font-weight:800;letter-spacing:.12em;color:#8395a8}.side-heading{font-size:18px;font-weight:800;line-height:1.3;margin:18px 0 10px;display:flex;align-items:center;gap:8px}.side-icon{color:#1479c9}.side-copy{color:#7a899a;line-height:1.6;font-size:12px;margin:0 0 33px}.section-caption{margin-bottom:12px}.example{width:100%;display:flex;align-items:center;gap:11px;text-align:left;padding:12px 10px;background:white;border:0;border-radius:9px;color:#344f6d;font-weight:650;font-size:12px;margin-bottom:4px}.example:hover{background:#f1f6fc}.emoji{font-size:15px}.arrow{margin-left:auto;color:#b0bdc9;font-size:20px}.side-divider{height:1px;background:#edf1f5;margin:18px 3px}.reset{border:1px solid #d8e2eb;background:white;color:#4f6173;font-weight:700;padding:10px;border-radius:9px;text-align:left;font-size:12px}.reset:hover{background:#f7fafd}.side-notice{background:#f2f7fc;border-radius:10px;padding:14px;margin-top:24px;border:1px solid #e0ebf7}.side-notice strong{font-size:12px;color:#2c5073}.side-notice p{font-size:11px;color:#61768e;line-height:1.55;margin:7px 0 0}.small-print{font-size:10px;color:#a0acb8;line-height:1.7;margin-top:auto;padding-top:28px}.chat-main{display:flex;flex-direction:column;min-height:calc(100vh - 72px);max-height:calc(100vh - 72px);min-width:0}.chat-head{padding:30px 38px 24px;display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #e4eaf1;background:#fff}.chat-head h1{font-size:25px;line-height:1.2;letter-spacing:-.03em;margin:10px 0 7px;color:#18324f}.chat-head p{font-size:12px;color:#7d8da2;margin:0}.mini-icon{font-size:23px;color:#5c91c7;width:41px;height:41px;background:#f1f7ff;border:1px solid #e0ebf5;border-radius:12px;display:grid;place-items:center}.thread{flex:1;overflow-y:auto;padding:29px max(24px,calc((100% - 1000px)/2)) 36px;background:#f6f8fb;scroll-behavior:smooth}.message{display:flex;align-items:flex-start;gap:13px;margin-bottom:28px}.avatar{background:#143e6c;color:#fff;border-radius:10px;width:30px;height:30px;flex-shrink:0;display:grid;place-items:center;font-size:15px;font-weight:700}.message.user .avatar{background:#dce9f4;color:#1e547e}.message.error .avatar{background:#fee2e2;color:#a00}.msg-main{min-width:0;max-width:100%;flex:1}.msg-meta{font-size:12px;font-weight:750;color:#294563;display:flex;gap:11px;align-items:center;margin:1px 0 9px}.msg-meta time{font-size:10px;font-weight:400;color:#8ca0b2}.msg-bubble{background:#fff;border:1px solid #e2e8f0;padding:16px 19px;border-radius:0 13px 13px 13px;color:#445b72;line-height:1.65;font-size:13px;white-space:pre-wrap;box-shadow:0 4px 15px rgba(36,66,99,.025)}.message.user .msg-bubble{background:#eaf2fa;border-color:#dbe7f2}.message.error .msg-bubble{background:#fff6f6;border-color:#fecaca;color:#bd2828}.result-card{margin-top:13px;background:white;border:1px solid #dbe6f1;border-radius:12px;overflow:hidden;box-shadow:0 10px 30px rgba(38,64,91,.05)}.result-top{display:flex;align-items:center;gap:12px;padding:16px 17px;border-bottom:1px solid #edf1f5}.file-circle{width:42px;height:42px;border-radius:9px;background:#e6f1fa;display:grid;place-items:center;color:#23649a;font-weight:850;font-size:11px;flex-shrink:0}.file-title{display:flex;flex-direction:column;gap:4px;min-width:0;flex:1}.file-title strong{font-size:13px;overflow-wrap:anywhere}.file-title small{font-size:10px;color:#8596a7}.ready{font-size:9px;font-weight:900;color:#15805b;letter-spacing:.05em;background:#e7f7ef;padding:5px 7px;border-radius:4px}.metric-strip{display:flex;flex-wrap:wrap;gap:18px;padding:16px 18px;background:#fbfdff;border-bottom:1px solid #edf1f5}.metric-strip>div{display:flex;flex-direction:column;gap:5px;min-width:90px}.metric-strip span{font-size:10px;color:#8a9baf}.metric-strip strong{font-size:18px;color:#254765;letter-spacing:-.02em}.preview-wrap{padding:15px 17px 8px}.preview-title{display:flex;justify-content:space-between;gap:8px;margin-bottom:10px}.preview-title span{letter-spacing:0;text-transform:none;color:#8293a6;font-weight:500}.preview-scroll{max-height:260px;overflow:auto;border:1px solid #e3e9ef;border-radius:7px}table{border-collapse:collapse;width:100%;white-space:nowrap;font-size:11px}th,td{text-align:left;padding:10px 12px;border-bottom:1px solid #e8edf2;max-width:220px;text-overflow:ellipsis;overflow:hidden}th{position:sticky;top:0;background:#eff5fa;color:#58718c;font-weight:800;z-index:1}tbody tr:hover{background:#f7fbff}.result-footer{padding:15px 17px;display:flex;align-items:center;gap:12px;justify-content:space-between}.download-tip{color:#94a2b2;font-size:10px}.download,.send{border:0;border-radius:8px;background:#176fc0;color:white;font-size:12px;font-weight:750;padding:11px 17px}.download:hover,.send:hover{background:#115ba0}.working{background:white;border:1px solid #e4eaf1;border-radius:9px;padding:17px;color:#6c839a;font-size:12px;display:flex;align-items:center;gap:12px}.spinner{display:inline-block;width:15px;height:15px;border:2px solid #d5e8fa;border-top-color:#2b7cc8;border-radius:50%;animation:rotate .8s linear infinite}@keyframes rotate{to{transform:rotate(360deg)}}.composer{background:#fff;border-top:1px solid #e0e6ed;padding:16px max(24px,calc((100% - 1000px)/2)) 13px}.compose-box{border:1px solid #cbd9e7;border-radius:12px;background:#fff;padding:12px 13px 11px;box-shadow:0 3px 12px rgba(25,55,90,.03)}.compose-box:focus-within{border-color:#81b4e3;box-shadow:0 0 0 3px #e5f2fd}.compose-box textarea{outline:0;border:0;resize:none;width:100%;height:62px;font-size:13px;line-height:1.6;color:#203b58}.compose-box textarea::placeholder{color:#9aa9b8}.composer-footer{display:flex;align-items:center;gap:14px;justify-content:space-between}.format-picker{display:flex;align-items:center;gap:8px;color:#7b8da2;font-size:11px;font-weight:600}.format-picker select{background:#f2f6fa;border:1px solid #dee6ee;border-radius:7px;padding:7px 10px;color:#365574;font-size:12px;font-weight:700}.hint{margin-left:auto;color:#a2afbb;font-size:10px}.send span{margin-left:8px}.footnote{color:#9aa9b7;text-align:center;font-size:10px;margin:11px 0 0}@media(max-width:870px){.layout{grid-template-columns:1fr}.sidebar{display:none}.topbar{padding:0 17px}.env{display:none}.chat-head{padding:25px 20px}.thread{padding:24px 18px}.composer{padding:15px}.chat-main{max-height:calc(100vh - 72px)}.hint{display:none}.top-actions{gap:6px}}@media(max-width:520px){.chat-head h1{font-size:21px}.metric-strip{gap:12px}.result-footer{flex-direction:column;align-items:flex-start}.send{padding:10px}.chat-head .mini-icon{display:none}}
</style>
