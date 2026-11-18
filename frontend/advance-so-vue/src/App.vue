<template>
  <div class="aso">
    <div class="aso-head">
      <div>
        <div class="crumb">Planning <span>&rsaquo;</span> Advance Plan SO Allocation</div>
        <h1>Advance Plan SO Allocation</h1>
      </div>
      <div class="acts" v-if="tab === 'review'">
        <button class="btn" :disabled="!selectedCount || busy" @click="doReject">
          Reject{{ selectedCount ? ' (' + selectedCount + ')' : '' }}
        </button>
        <button class="btn dark" :disabled="!selectedCount || busy" @click="doApprove(false)">
          Approve selected{{ selectedCount ? ' (' + selectedCount + ')' : '' }}
        </button>
        <button class="btn green" :disabled="!totalPending || busy" @click="doApprove(true)">
          Approve all {{ totalPending }}
        </button>
      </div>
    </div>

    <div class="tabs">
      <button :class="{ act: tab === 'review' }" @click="go('review')">Review assignments</button>
      <button :class="{ act: tab === 'assigned' }" @click="go('assigned')">SO wise assigned advance plan</button>
    </div>

    <div class="card bar">
      <label class="file" v-if="tab === 'review'">
        <input type="file" accept=".csv" @change="pickFile" />
        <span class="fname">{{ file ? file.name : 'Choose pending SO export (.csv)' }}</span>
      </label>
      <button class="btn dark" v-if="tab === 'review'" :disabled="!file || busy" @click="doUpload">
        {{ busy ? 'Working...' : 'Upload &amp; auto assign' }}
      </button>
      <div class="search">
        <input v-model="q" @keyup.enter="reload" placeholder="Search SO, customer, item code, WO, job card" />
        <button class="btn sm" :disabled="busy" @click="reload">Search</button>
        <button class="btn sm ghost" v-if="q" @click="clearSearch">Clear</button>
      </div>
      <span class="msg" :class="{ bad: msgBad }">{{ msg }}</span>
    </div>

    <!-- REVIEW TAB -->
    <template v-if="tab === 'review'">
      <div class="tiles">
        <div class="tile"><div class="k">AWAITING REVIEW</div><div class="v">{{ totalPending }}</div></div>
        <div class="tile"><div class="k">UNITS PROPOSED</div><div class="v green">{{ totalQty }}</div></div>
        <div class="tile"><div class="k">DISTINCT SO</div><div class="v">{{ totalSo }}</div></div>
        <div class="tile"><div class="k">SHOWING</div><div class="v">{{ rows.length }}</div></div>
        <div class="tile"><div class="k">SELECTED</div><div class="v">{{ selectedCount }}</div></div>
      </div>

      <div class="card">
        <div class="tblwrap" v-if="rows.length">
          <table class="tbl">
            <thead>
              <tr>
                <th class="chk"><input type="checkbox" :checked="allOn" @change="toggleAll($event)" /></th>
                <th>SO No.</th><th>Customer</th><th>Item Code</th><th>Description</th>
                <th>Size</th><th>Advance Job Card</th><th>JC Date</th><th class="num">Assign Qty</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in rows" :key="r.id" :class="{ on: r.sel }" @click="r.sel = !r.sel">
                <td class="chk"><input type="checkbox" v-model="r.sel" @click.stop /></td>
                <td class="mono">{{ r.so_no }}</td>
                <td class="cust">{{ r.customer_name }}</td>
                <td class="mono">{{ r.parent_code }}</td>
                <td class="desc">{{ r.item_description }}</td>
                <td class="dim">{{ r.size }}</td>
                <td class="mono">{{ r.job_card_no }}</td>
                <td class="mono dim">{{ r.job_card_date || '-' }}</td>
                <td class="num alloc">{{ r.allocated_qty }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="empty" v-else>
          <div class="eicon">&#9711;</div>
          <div class="etitle">{{ busy ? 'Working...' : 'Nothing awaiting review' }}</div>
          <div class="ehint">Upload a pending SO export. Advance stock is assigned automatically and listed here.</div>
        </div>
      </div>
    </template>

    <!-- ASSIGNED TAB -->
    <template v-else>
      <div class="tiles">
        <div class="tile"><div class="k">SO LINES</div><div class="v">{{ sos.length }}</div></div>
        <div class="tile"><div class="k">ASSIGNED QTY</div><div class="v green">{{ sumAssigned }}</div></div>
        <div class="tile"><div class="k">SO QTY</div><div class="v">{{ sumSoQty }}</div></div>
        <div class="tile"><div class="k">BALANCE TO MAKE</div><div class="v">{{ sumBalance }}</div></div>
        <div class="tile"><div class="k">WORK ORDERS</div><div class="v">{{ woCount }}</div></div>
      </div>

      <div class="card">
        <div class="tblwrap" v-if="sos.length">
          <table class="tbl grid">
            <thead>
              <tr>
                <th>Customer</th><th>SO No.</th><th>Item</th>
                <th class="num">SO Qty</th><th class="num">SO Assigned Qty</th>
                <th>Adv WO No.</th><th class="num">Adv WO Qty</th>
                <th>Job Card No.</th><th>SFG Item Name</th>
                <th class="num">Adv JO Qty</th><th class="num">Assign Job Qty</th>
                <th class="num">Assigned WO Qty</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="so in sos" :key="so.so_no + so.fg_item_code">
                <template v-for="(wo, wi) in so.wos" :key="wo.adv_wo_no">
                  <tr v-for="(c, ci) in wo.cards" :key="c.job_card_no"
                      :class="{ sotop: wi === 0 && ci === 0 }">
                    <td v-if="wi === 0 && ci === 0" :rowspan="so.rowspan" class="cust sogrp">{{ so.customer_name }}</td>
                    <td v-if="wi === 0 && ci === 0" :rowspan="so.rowspan" class="mono sogrp">{{ so.so_no }}</td>
                    <td v-if="wi === 0 && ci === 0" :rowspan="so.rowspan" class="sogrp">
                      <div class="mono">{{ so.fg_item_code }}</div>
                      <div class="sub">{{ so.fg_item_desc }}</div>
                    </td>
                    <td v-if="wi === 0 && ci === 0" :rowspan="so.rowspan" class="num sogrp">{{ so.so_qty }}</td>
                    <td v-if="wi === 0 && ci === 0" :rowspan="so.rowspan" class="num sogrp alloc">{{ so.so_assigned_qty }}</td>

                    <td v-if="ci === 0" :rowspan="wo.cards.length" class="mono wogrp">{{ wo.adv_wo_no }}</td>
                    <td v-if="ci === 0" :rowspan="wo.cards.length" class="num wogrp">{{ woQty(wo) }}</td>

                    <td class="mono">{{ c.job_card_no }}</td>
                    <td class="sfg">{{ c.sfg_item_name }}</td>
                    <td class="num dim">{{ c.adv_jo_qty }}</td>
                    <td class="num alloc">{{ c.assign_job_qty }}</td>

                    <td v-if="ci === 0" :rowspan="wo.cards.length" class="num wogrp alloc">{{ wo.assigned_wo_qty }}</td>
                  </tr>
                </template>
              </template>
            </tbody>
          </table>
        </div>
        <div class="empty" v-else>
          <div class="eicon">&#9711;</div>
          <div class="etitle">{{ busy ? 'Loading...' : 'No assignments yet' }}</div>
          <div class="ehint">Assignments appear here once a pending SO file has been uploaded.</div>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue';

const tab = ref('review');
const file = ref(null);
const rows = ref([]);
const sos = ref([]);
const q = ref('');
const busy = ref(false);
const msg = ref('');
const msgBad = ref(false);
const totalPending = ref(0);
const totalQty = ref(0);
const totalSo = ref(0);

const selected = computed(() => rows.value.filter(r => r.sel));
const selectedCount = computed(() => selected.value.length);
const allOn = computed(() => rows.value.length > 0 && rows.value.every(r => r.sel));
const sumAssigned = computed(() => sos.value.reduce((a, s) => a + Number(s.so_assigned_qty || 0), 0));
const sumSoQty = computed(() => sos.value.reduce((a, s) => a + Number(s.so_qty || 0), 0));
const sumBalance = computed(() => sos.value.reduce((a, s) => a + Number(s.balance_qty || 0), 0));
const woCount = computed(() => {
  const set = new Set();
  sos.value.forEach(s => s.wos.forEach(w => set.add(w.adv_wo_no)));
  return set.size;
});

function woQty(wo) {
  return Number(wo.adv_wo_qty || 0);
}
function say(t, bad) { msg.value = t; msgBad.value = !!bad; }
function pickFile(e) { file.value = (e.target.files || [])[0] || null; say(''); }
function toggleAll(e) { const on = e.target.checked; rows.value.forEach(r => { r.sel = on; }); }
function clearSearch() { q.value = ''; reload(); }
function go(t) { tab.value = t; reload(); }
function reload() { return tab.value === 'review' ? load() : loadAssigned(); }

async function load() {
  busy.value = true;
  try {
    const url = '/api/advance-so/pending' + (q.value ? '?q=' + encodeURIComponent(q.value) : '');
    const res = await fetch(url);
    const d = await res.json();
    if (!d.success) { say(d.error || 'Failed to load', true); return; }
    rows.value = (d.rows || []).map(r => Object.assign({ sel: false }, r));
    totalPending.value = d.total_pending; totalQty.value = d.total_qty; totalSo.value = d.total_so;
    say(d.shown + ' of ' + d.total_pending + ' shown.');
  } catch (err) { say('Load error: ' + err, true); }
  finally { busy.value = false; }
}

async function loadAssigned() {
  busy.value = true;
  try {
    const url = '/api/advance-so/assigned' + (q.value ? '?q=' + encodeURIComponent(q.value) : '');
    const res = await fetch(url);
    const d = await res.json();
    if (!d.success) { say(d.error || 'Failed to load', true); return; }
    sos.value = d.sos || [];
    say(d.count + ' SO lines with assigned advance plan.');
  } catch (err) { say('Load error: ' + err, true); }
  finally { busy.value = false; }
}

async function doUpload() {
  if (!file.value) return;
  busy.value = true; say('Uploading and matching...');
  try {
    const fd = new FormData(); fd.append('file', file.value);
    const res = await fetch('/api/advance-so/upload', { method: 'POST', body: fd });
    const d = await res.json();
    if (!d.success) { say(d.error || 'Upload failed', true); return; }
    say('Loaded ' + d.loaded + ' SO lines, proposed ' + d.proposed + ' assignments.');
    q.value = ''; await load();
  } catch (err) { say('Upload error: ' + err, true); }
  finally { busy.value = false; }
}

async function doApprove(all) {
  const n = all ? totalPending.value : selectedCount.value;
  if (!n) return;
  if (!window.confirm('Approve ' + n + ' assignment' + (n > 1 ? 's' : '') + '?')) return;
  busy.value = true;
  try {
    const body = all ? { all: true } : { ids: selected.value.map(r => r.id) };
    const res = await fetch('/api/advance-so/approve', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const d = await res.json();
    if (!d.success) { say(d.error || 'Approve failed', true); return; }
    say('Approved ' + d.approved + ', job cards stamped: ' + d.cards_stamped + '.');
    await load();
  } catch (err) { say('Approve error: ' + err, true); }
  finally { busy.value = false; }
}

async function doReject() {
  if (!selectedCount.value) return;
  const reason = window.prompt('Reason for rejecting ' + selectedCount.value + ' assignment(s)?');
  if (reason === null) return;
  if (!reason.trim()) { say('Reason is required', true); return; }
  busy.value = true;
  try {
    const res = await fetch('/api/advance-so/reject', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids: selected.value.map(r => r.id), reason: reason.trim() }) });
    const d = await res.json();
    if (!d.success) { say(d.error || 'Reject failed', true); return; }
    say('Rejected ' + d.rejected + '.'); await load();
  } catch (err) { say('Reject error: ' + err, true); }
  finally { busy.value = false; }
}

onMounted(load);
</script>

<style scoped>
.aso { padding: 22px 26px 40px; font-family: 'IBM Plex Sans', Inter, Segoe UI, system-ui, sans-serif;
       color: #1f2937; background: #fafbfc; min-height: 100%; }
.aso-head { display: flex; align-items: flex-end; justify-content: space-between; margin-bottom: 14px; gap: 14px; }
.crumb { font-size: 12.5px; color: #8a97a6; margin-bottom: 4px; }
.crumb span { margin: 0 5px; }
h1 { margin: 0; font-size: 26px; font-weight: 700; color: #111827; letter-spacing: -.3px; }
.acts { display: flex; gap: 8px; flex-wrap: wrap; }

.tabs { display: flex; gap: 4px; margin-bottom: 14px; border-bottom: 1px solid #e6eaef; }
.tabs button { background: none; border: 0; padding: 10px 16px; font-size: 13.5px; font-weight: 600;
               color: #6b7280; cursor: pointer; border-bottom: 2px solid transparent; font-family: inherit; }
.tabs button.act { color: #0f2a4d; border-bottom-color: #1e3a5f; }

.card { background: #fff; border: 1px solid #e6eaef; border-radius: 8px;
        box-shadow: 0 1px 2px rgba(16,32,56,.04); margin-bottom: 16px; }
.bar { display: flex; align-items: center; gap: 12px; padding: 14px 16px; flex-wrap: wrap; }
.file { display: inline-flex; align-items: center; cursor: pointer; }
.file input { display: none; }
.fname { padding: 8px 14px; border: 1px dashed #c6d0db; border-radius: 6px; font-size: 13px;
         color: #4b5563; background: #f8fafc; }
.file:hover .fname { border-color: #1e3a5f; color: #0f2a4d; }
.search { display: flex; align-items: center; gap: 6px; }
.search input { width: 330px; padding: 8px 12px; border: 1px solid #d7dee6; border-radius: 6px;
                font-size: 13px; font-family: inherit; }
.search input:focus { outline: none; border-color: #1e3a5f; }
.msg { font-size: 13px; color: #15803d; margin-left: auto; }
.msg.bad { color: #b91c1c; }

.btn { padding: 8px 16px; border: 1px solid #d7dee6; background: #fff; border-radius: 6px;
       font-size: 13px; font-weight: 500; cursor: pointer; color: #374151; }
.btn:hover:not(:disabled) { background: #f3f6f9; }
.btn:disabled { opacity: .45; cursor: default; }
.btn.sm { padding: 7px 12px; font-size: 12.5px; }
.btn.ghost { border-color: transparent; color: #6b7280; }
.btn.dark { background: #1e3a5f; border-color: #1e3a5f; color: #fff; }
.btn.green { background: #15a05c; border-color: #15a05c; color: #fff; font-weight: 600; }

.tiles { display: grid; grid-template-columns: repeat(5, 1fr); margin-bottom: 16px;
         background: #fff; border: 1px solid #e6eaef; border-radius: 8px; overflow: hidden; }
.tile { padding: 14px 18px; border-right: 1px solid #eef1f5; }
.tile:last-child { border-right: 0; }
.tile .k { font-size: 11px; font-weight: 600; letter-spacing: .6px; color: #8a97a6; margin-bottom: 6px; }
.tile .v { font-size: 24px; font-weight: 700; color: #111827; }
.tile .v.green { color: #15a05c; }

.tblwrap { max-height: 64vh; overflow: auto; border-radius: 8px; }
.tbl { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.tbl th { position: sticky; top: 0; z-index: 2; text-align: left; padding: 10px 12px;
          background: #f6f8fa; border-bottom: 1px solid #e6eaef; font-weight: 600;
          color: #5b6775; white-space: nowrap; font-size: 11.5px; letter-spacing: .3px; }
.tbl td { padding: 9px 12px; border-bottom: 1px solid #f0f3f6; vertical-align: top; }
.tbl.grid td { border-right: 1px solid #f0f3f6; }
.tbl tr.on td { background: #eef6ff; }
.tbl tr.sotop td { border-top: 2px solid #dfe6ee; }
.sogrp { background: #fbfcfe; vertical-align: top; }
.wogrp { background: #fdfdfe; vertical-align: top; }
.chk { width: 36px; text-align: center; }
.num { text-align: right; font-family: 'IBM Plex Mono', ui-monospace, Consolas, monospace; }
.alloc { font-weight: 700; color: #15a05c; }
.dim { color: #7b8794; }
.mono { font-family: 'IBM Plex Mono', ui-monospace, Consolas, monospace; }
.sub { font-size: 11px; color: #8a97a6; margin-top: 2px; }
.cust { max-width: 190px; }
.desc { max-width: 240px; color: #4b5563; }
.sfg { max-width: 260px; color: #4b5563; }

.empty { padding: 64px 20px; text-align: center; }
.eicon { font-size: 30px; color: #c3cdd8; margin-bottom: 10px; }
.etitle { font-size: 15px; font-weight: 600; color: #374151; margin-bottom: 5px; }
.ehint { font-size: 13px; color: #8a97a6; }
</style>