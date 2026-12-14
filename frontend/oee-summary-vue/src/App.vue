<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";

import Button from "primevue/button";
import InputText from "primevue/inputtext";
import Select from "primevue/select";
import Skeleton from "primevue/skeleton";
import Tag from "primevue/tag";

const bootstrap = window.NMTG_OEE_SUMMARY || {};
const canExport = !!bootstrap.canExport;
const API = "/api/oee-machine-summary";

const loading = ref(false);
const errorMessage = ref("");

const allRows = ref([]);
const totals = ref({});
const activities = ref([]);
// OSV_BOTTOM_TABS_FIX_V1
const topLosses = ref([]);
const toolEntries = ref([]);

const page = ref(1);
const perPage = ref(50);
const perPageOptions = [25, 50, 100, 250, 500];

const search = ref("");
const sortCol = ref("");
const bottomTab = ref("loss");
const sortOrder = ref("desc");

const preset = ref("today");
const filters = ref({
  from_date: "",
  to_date: "",
  zone: "",
  machine_id: "",
  operator_master_id: ""
});

const opts = ref({ zones: [], machines: [], operators: [], zone_default: "" });

const presets = [
  { key: "today", label: "Today" },
  { key: "yesterday", label: "Yesterday" },
  { key: "this_week", label: "This Week" },
  { key: "last_week", label: "Last Week" },
  { key: "this_month", label: "This Month" },
  { key: "last_month", label: "Last Month" }
];

const columns = ref([
  { key: "entry_date", label: "Date", width: 110, visible: true },
  { key: "shift_name", label: "Shift", width: 80, visible: true },
  { key: "start_time", label: "Start", width: 95, visible: true },
  { key: "end_time", label: "End", width: 95, visible: true },
  { key: "machine", label: "Machine", width: 180, visible: true },
  { key: "operator_name", label: "Operator", width: 230, visible: true },
  { key: "job_card_no", label: "JC No.", width: 125, visible: true },
  { key: "item_name", label: "Item", width: 260, visible: true },
  { key: "size", label: "Size", width: 140, visible: true },
  { key: "process_name", label: "Operation", width: 170, visible: true },
  { key: "ok_qty", label: "OK", width: 70, visible: true, num: 0 },
  { key: "rejected_qty", label: "Reject", width: 80, visible: false, num: 0 },
  { key: "hold_qty", label: "Rework", width: 80, visible: false, num: 0 },
  { key: "planned_minutes", label: "Planned", width: 90, visible: true, num: 1 },
  { key: "utilization_minutes", label: "Util", width: 85, visible: true, num: 1 },
  { key: "run_minutes", label: "Run", width: 85, visible: true, num: 1 },
  { key: "ar_pct", label: "AR %", width: 80, visible: true, num: 1, pct: true },
  { key: "pr_pct", label: "PR %", width: 80, visible: true, num: 1, pct: true },
  { key: "qr_pct", label: "QR %", width: 80, visible: true, num: 1, pct: true },
  { key: "oee_pct", label: "OEE %", width: 90, visible: true, num: 1, pct: true }
]);

const visibleColumns = computed(() => columns.value.filter((c) => c.visible));

// OSV_COL_DRAG_V1
const COL_ORDER_KEY = "osv.colOrder.v1";
const drag = ref({ from: "", over: "", side: "" });

function saveColOrder() {
  try {
    localStorage.setItem(COL_ORDER_KEY, JSON.stringify(columns.value.map((c) => c.key)));
  } catch (e) { }
}

function restoreColOrder() {
  try {
    const raw = localStorage.getItem(COL_ORDER_KEY);
    if (!raw) { return; }
    const order = JSON.parse(raw);
    if (!Array.isArray(order) || !order.length) { return; }
    const byKey = {};
    for (const c of columns.value) { byKey[c.key] = c; }
    const next = [];
    for (const k of order) {
      if (byKey[k]) { next.push(byKey[k]); delete byKey[k]; }
    }
    for (const c of columns.value) {
      if (byKey[c.key]) { next.push(c); }
    }
    columns.value = next;
  } catch (e) { }
}

function resetColOrder() {
  try { localStorage.removeItem(COL_ORDER_KEY); } catch (e) { }
  try { localStorage.removeItem(COL_WIDTH_KEY); } catch (e) { }
  window.location.reload();
}

function onColDragStart(ev, column) {
  if (resizing.value) { ev.preventDefault(); return; }
  drag.value.from = column.key;
  ev.dataTransfer.effectAllowed = "move";
  try { ev.dataTransfer.setData("text/plain", column.key); } catch (e) { }
}

function onColDragOver(ev, column) {
  if (!drag.value.from || drag.value.from === column.key) { return; }
  const r = ev.currentTarget.getBoundingClientRect();
  drag.value.over = column.key;
  drag.value.side = ev.clientX < r.left + r.width / 2 ? "left" : "right";
}

// OSV_COL_DRAG_SCROLL_V1
let colAutoTimer = null;

function stopColAuto() {
  if (colAutoTimer) { clearInterval(colAutoTimer); colAutoTimer = null; }
}

function onTableDragOver(ev) {
  if (!drag.value.from) { return; }
  const el = ev.currentTarget;
  const r = el.getBoundingClientRect();
  const edge = 90;
  let dx = 0;
  if (ev.clientX < r.left + edge) { dx = -18; }
  else if (ev.clientX > r.right - edge) { dx = 18; }
  stopColAuto();
  if (dx) {
    colAutoTimer = setInterval(function () { el.scrollLeft += dx; }, 16);
  }
}

function onColDragEnd() {
  stopColAuto();
  drag.value = { from: "", over: "", side: "" };
}

function onColDrop(column) {
  const fromKey = drag.value.from;
  const side = drag.value.side;
  onColDragEnd();
  if (!fromKey || fromKey === column.key) { return; }

  const list = columns.value.slice();
  const fi = list.findIndex((c) => c.key === fromKey);
  if (fi < 0) { return; }
  const moved = list.splice(fi, 1)[0];
  let ti = list.findIndex((c) => c.key === column.key);
  if (ti < 0) { return; }
  if (side === "right") { ti += 1; }
  list.splice(ti, 0, moved);
  columns.value = list;
  saveColOrder();
}

// OSV_KEYNAV_V1
const tableScroll = ref(null);
const canLeft = ref(false);
const canRight = ref(false);

function onTableScroll() {
  const el = tableScroll.value;
  if (!el) { canLeft.value = false; canRight.value = false; return; }
  canLeft.value = el.scrollLeft > 2;
  canRight.value = el.scrollLeft + el.clientWidth < el.scrollWidth - 2;
}

function colOffsets() {
  const out = [0];
  let acc = 0;
  for (const col of visibleColumns.value) { acc += col.width; out.push(acc); }
  return out;
}

function scrollCols(dir) {
  const el = tableScroll.value;
  if (!el) { return; }
  const offs = colOffsets();
  const cur = el.scrollLeft;
  let target;
  if (dir > 0) {
    target = offs.find((o) => o > cur + 1);
    if (target === undefined) { target = el.scrollWidth; }
  } else {
    const prev = offs.filter((o) => o < cur - 1);
    target = prev.length ? prev[prev.length - 1] : 0;
  }
  el.scrollTo({ left: target, behavior: "smooth" });
  setTimeout(onTableScroll, 350);
}

function scrollEdge(side) {
  const el = tableScroll.value;
  if (!el) { return; }
  el.scrollTo({ left: side ? el.scrollWidth : 0, behavior: "smooth" });
  setTimeout(onTableScroll, 350);
}

function isTyping() {
  const a = document.activeElement;
  if (!a) { return false; }
  const t = String(a.tagName || "").toUpperCase();
  return t === "INPUT" || t === "TEXTAREA" || t === "SELECT" || a.isContentEditable;
}

function onKeyNav(e) {
  if (isTyping()) { return; }
  if (edit.value.open || aedit.value.open || view.value.open || del.value.open) { return; }
  if (headerFilter.value.open || columnPopover.value.open) { return; }
  if (e.key === "ArrowRight") { e.preventDefault(); scrollCols(1); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); scrollCols(-1); }
  else if (e.key === "Home") { e.preventDefault(); scrollEdge(0); }
  else if (e.key === "End") { e.preventDefault(); scrollEdge(1); }
}
// OSV_COL_RESIZE_V1
const COL_WIDTH_KEY = "osv.colWidths.v1";
const resizing = ref(false);
let rz = null;

function saveColWidths() {
  try {
    const m = {};
    for (const col of columns.value) { m[col.key] = col.width; }
    localStorage.setItem(COL_WIDTH_KEY, JSON.stringify(m));
  } catch (e) { }
}

function restoreColWidths() {
  try {
    const raw = localStorage.getItem(COL_WIDTH_KEY);
    if (!raw) { return; }
    const m = JSON.parse(raw);
    for (const col of columns.value) {
      const w = Number(m[col.key]);
      if (w >= 60) { col.width = w; }
    }
  } catch (e) { }
}

function onResizeMove(e) {
  if (!rz) { return; }
  rz.col.width = Math.max(60, Math.round(rz.start + (e.clientX - rz.x)));
}

function onResizeUp() {
  if (!rz) { return; }
  rz = null;
  document.removeEventListener("mousemove", onResizeMove);
  document.removeEventListener("mouseup", onResizeUp);
  document.body.classList.remove("osv-resizing");
  saveColWidths();
  setTimeout(function () { resizing.value = false; onTableScroll(); }, 0);
}

function startResize(e, column) {
  resizing.value = true;
  rz = { col: column, x: e.clientX, start: Number(column.width) || 100 };
  document.addEventListener("mousemove", onResizeMove);
  document.addEventListener("mouseup", onResizeUp);
  document.body.classList.add("osv-resizing");
}
// OSV_ENTER_NAV_V1
function onDrawerEnter(e) {
  if (e.key !== "Enter") { return; }
  if (e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey || e.isComposing) { return; }

  const t = e.target;
  if (!t || !t.closest) { return; }

  const tag = String(t.tagName || "").toUpperCase();
  if (tag === "TEXTAREA" || tag === "BUTTON") { return; }
  if (t.getAttribute("role") === "combobox" || t.closest(".p-select")) { return; }

  const root = t.closest(".osv-drawer");
  if (!root) { return; }

  e.preventDefault();

  const sel = "input:not([type=hidden]):not([disabled]),textarea:not([disabled]),[role=combobox]";
  const list = Array.prototype.slice.call(root.querySelectorAll(sel)).filter(function (el) {
    return el.offsetWidth > 0 || el.offsetHeight > 0;
  });

  const i = list.indexOf(t);
  if (i < 0) { return; }

  const next = list[i + (e.shiftKey ? -1 : 1)];
  if (!next) { return; }

  next.focus();
  if (typeof next.select === "function") {
    try { next.select(); } catch (err) { }
  }
}
function colDragClass(column) {
  if (drag.value.over !== column.key) { return ""; }
  return drag.value.side === "left" ? "osv-drop-left" : "osv-drop-right";
}

const excelFilters = ref({});

const headerFilter = ref({
  open: false,
  key: "",
  label: "",
  top: 0,
  left: 0,
  search: "",
  draft: [],
  options: []
});

const columnPopover = ref({ open: false, top: 0, left: 0 });
const popEl = ref(null);

function val(r, key) {
  if (key === "machine") {
    return ((r.machine_no || "") + " " + (r.machine_name || "")).trim();
  }
  return r[key];
}

function text(r, c) {
  const v = val(r, c.key);
  if (c.num !== undefined) {
    const n = Number(v || 0);
    return (
      n.toLocaleString(undefined, {
        minimumFractionDigits: c.num,
        maximumFractionDigits: c.num
      }) + (c.pct ? "%" : "")
    );
  }
  return v === null || v === undefined || v === "" ? "\u2014" : String(v);
}

function cellClass(r, c) {
  const out = [];
  if (c.num !== undefined) out.push("dvv-cell-center");
  if (c.key === "oee_pct") {
    const n = Number(r.oee_pct || 0);
    if (n < 45) out.push("dvv-cell-negative");
    else if (n < 70) out.push("dvv-cell-warning");
  }
  return out;
}

function isFilterable() {
  return true;
}

function isExcelFilterActive(key) {
  const a = excelFilters.value[key];
  return !!(a && a.length);
}

function sortIcon(c) {
  if (sortCol.value !== c.key) return "pi pi-sort-alt";
  return sortOrder.value === "asc" ? "pi pi-sort-amount-up" : "pi pi-sort-amount-down";
}

function sortBy(c) {
  if (sortCol.value === c.key) {
    sortOrder.value = sortOrder.value === "asc" ? "desc" : "asc";
  } else {
    sortCol.value = c.key;
    sortOrder.value = "asc";
  }
  page.value = 1;
}

function operatorFilterKey(value) {
  return String(value ?? "")
    .normalize("NFKC")
    .replace(/\s+/g, " ")
    .trim()
    .toLocaleLowerCase("en");
}

function filterValueKey(key, value) {
  const text = String(value ?? "");
  return key === "operator_name" ? operatorFilterKey(text) : text;
}

function rowsExcept(skipKey) {
  let out = allRows.value;

  const q = search.value.trim().toLowerCase();
  if (q) {
    out = out.filter((r) =>
      columns.value.some((c) =>
        String(val(r, c.key) ?? "").toLowerCase().includes(q)
      )
    );
  }

  for (const c of columns.value) {
    if (c.key === skipKey) continue;
    const sel = excelFilters.value[c.key];
    if (!sel || !sel.length) continue;
    out = out.filter((r) => {
      const value = filterValueKey(c.key, val(r, c.key));
      return sel.some((selected) => filterValueKey(c.key, selected) === value);
    });
  }

  return out;
}

const filteredRows = computed(() => rowsExcept("__none__"));

const sortedRows = computed(() => {
  const k = sortCol.value;
  if (!k) return filteredRows.value;
  const dir = sortOrder.value === "asc" ? 1 : -1;
  return filteredRows.value.slice().sort((a, b) => {
    const av = val(a, k);
    const bv = val(b, k);
    if (typeof av === "number" && typeof bv === "number") return (av - bv) * dir;
    return (
      String(av ?? "").localeCompare(String(bv ?? ""), undefined, { numeric: true }) * dir
    );
  });
});

const total = computed(() => sortedRows.value.length);
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / perPage.value)));
const rows = computed(() => {
  const start = (page.value - 1) * perPage.value;
  return sortedRows.value.slice(start, start + perPage.value);
});
const firstRecord = computed(() => (total.value ? (page.value - 1) * perPage.value + 1 : 0));
const lastRecord = computed(() => Math.min(page.value * perPage.value, total.value));

function previousPage() { if (page.value > 1) page.value -= 1; }
function nextPage() { if (page.value < totalPages.value) page.value += 1; }
function changePerPage() { page.value = 1; }

function popTop(rect, h) {
  const margin = 12;
  let top = rect.bottom + 4;
  if (top + h > window.innerHeight - margin) {
    top = Math.max(margin, window.innerHeight - h - margin);
  }
  return top;
}

function openHeaderFilter(ev, column) {
  const rect = ev.currentTarget.getBoundingClientRect();
  const uniqueValues = new Map();
  for (const r of rowsExcept(column.key)) {
    const display = String(val(r, column.key) ?? "");
    const key = filterValueKey(column.key, display);
    if (!uniqueValues.has(key)) {
      uniqueValues.set(key, display);
    }
  }

  headerFilter.value = {
    open: true,
    key: column.key,
    label: column.label,
    top: popTop(rect, 430),
    left: Math.max(8, Math.min(rect.left - 150, window.innerWidth - 312)),
    search: "",
    draft: (excelFilters.value[column.key] || []).slice(),
    options: Array.from(uniqueValues.values()).sort((a, b) =>
      a.localeCompare(b, undefined, { numeric: true })
    )
  };
  columnPopover.value.open = false;

  nextTick(() => {
    const el = popEl.value;
    if (!el) return;
    const margin = 12;
    const h = el.offsetHeight || 430;
    let top = rect.bottom + 4;
    if (top + h > window.innerHeight - margin) {
      top = Math.max(margin, window.innerHeight - h - margin);
    }
    headerFilter.value.top = top;
  });
}

function closeHeaderFilter() { headerFilter.value.open = false; }

const visibleHeaderFilterOptions = computed(() => {
  const q = headerFilter.value.search.trim().toLowerCase();
  if (!q) return headerFilter.value.options;
  return headerFilter.value.options.filter((o) => String(o).toLowerCase().includes(q));
});

function toggleHeaderFilterValue(option, checked) {
  const v = String(option);
  const d = headerFilter.value.draft;
  if (checked && !d.includes(v)) d.push(v);
  if (!checked) headerFilter.value.draft = d.filter((x) => x !== v);
}

function selectAllHeaderValues() {
  headerFilter.value.draft = visibleHeaderFilterOptions.value.map((o) => String(o));
}

function clearHeaderValuesDraft() { headerFilter.value.draft = []; }

function applyHeaderFilter() {
  const next = { ...excelFilters.value };
  if (!headerFilter.value.draft.length) delete next[headerFilter.value.key];
  else next[headerFilter.value.key] = headerFilter.value.draft.slice();
  excelFilters.value = next;
  page.value = 1;
  closeHeaderFilter();
}

function clearHeaderFilter() {
  const next = { ...excelFilters.value };
  delete next[headerFilter.value.key];
  excelFilters.value = next;
  page.value = 1;
  closeHeaderFilter();
}

function clearAllExcelFilters() {
  excelFilters.value = {};
  page.value = 1;
}

const activeExcelFilters = computed(() =>
  Object.entries(excelFilters.value)
    .filter(([, v]) => v && v.length)
    .map(([k, v]) => ({
      key: k,
      label: (columns.value.find((c) => c.key === k) || {}).label || k,
      count: v.length
    }))
);

function openColumnPopover(ev) {
  const rect = ev.currentTarget.getBoundingClientRect();
  columnPopover.value = {
    open: true,
    top: popTop(rect, 430),
    left: Math.max(8, Math.min(rect.left, window.innerWidth - 292))
  };
  headerFilter.value.open = false;
}

function closeColumnPopover() { columnPopover.value.open = false; }

function onDocClick() {
  closeHeaderFilter();
  closeColumnPopover();
}

function iso(d) {
  const z = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return z.toISOString().slice(0, 10);
}

function applyPreset(key) {
  preset.value = key;
  if (key === "custom") return;

  const now = new Date();
  let from = new Date(now);
  let to = new Date(now);

  if (key === "yesterday") { from.setDate(now.getDate() - 1); to = new Date(from); }
  if (key === "this_week") { from.setDate(now.getDate() - ((now.getDay() + 6) % 7)); }
  if (key === "last_week") {
    to = new Date(now);
    to.setDate(now.getDate() - ((now.getDay() + 6) % 7) - 1);
    from = new Date(to);
    from.setDate(to.getDate() - 6);
  }
  if (key === "this_month") { from = new Date(now.getFullYear(), now.getMonth(), 1); }
  if (key === "last_month") {
    from = new Date(now.getFullYear(), now.getMonth() - 1, 1);
    to = new Date(now.getFullYear(), now.getMonth(), 0);
  }

  filters.value.from_date = iso(from);
  filters.value.to_date = iso(to);
  loadData();
}

function resetFilters() {
  filters.value.zone = opts.value.zone_default || "";
  filters.value.machine_id = "";
  filters.value.operator_master_id = "";
  search.value = "";
  excelFilters.value = {};
  applyPreset("today");
}

function qs() {
  const p = new URLSearchParams();
  if (filters.value.from_date) p.set("from_date", filters.value.from_date);
  if (filters.value.to_date) p.set("to_date", filters.value.to_date);
  if (filters.value.zone) p.set("zone", filters.value.zone);
  if (filters.value.machine_id) p.set("machine_id", filters.value.machine_id);
  if (filters.value.operator_master_id) {
    p.set("operator_master_id", filters.value.operator_master_id);
  }
  return p;
}

async function loadOptions() {
  try {
    const res = await fetch(API + "/filters", { credentials: "same-origin" });
    const d = await res.json();
    if (d && !d.error) {
      opts.value = d;
      if (d.zone_default && !filters.value.zone) filters.value.zone = d.zone_default;
    }
  } catch (e) {
    errorMessage.value = String(e.message || e);
  }
}

async function loadData() {
  loading.value = true;
  errorMessage.value = "";
  try {
    const res = await fetch(API + "/flat?" + qs().toString(), {
      credentials: "same-origin",
      cache: "no-store"
    });
    const d = await res.json();
    if (d.error) throw new Error(d.error);
    allRows.value = d.sessions || [];
    totals.value = d.totals || {};
    activities.value = d.activities || [];
    topLosses.value = d.top_losses || [];
    toolEntries.value = d.tool_entries || [];
    excelFilters.value = {};
    page.value = 1;
  } catch (e) {
    errorMessage.value = String(e.message || e);
    allRows.value = [];
    totals.value = {};
    activities.value = [];
    topLosses.value = [];
    toolEntries.value = [];
  } finally {
    loading.value = false;
  }
}


// OEE_EXPORT_ENTRY_IDS_V1
function exportSummary() {
  const p = qs();
  const hasCol = Object.keys(excelFilters.value).some(
    (k) => (excelFilters.value[k] || []).length
  );
  const hasSearch = search.value.trim() !== "";

  if (hasCol || hasSearch) {
    const ids = filteredRows.value
      .map((r) => r.entry_id)
      .filter((x) => x !== null && x !== undefined && x !== "");

    if (!ids.length) {
      toast("No rows match the current filters.", "warn");
      return;
    }
    if (ids.length > 2000) {
      toast("Too many filtered rows, exporting the full date range instead.", "warn");
    } else {
      p.set("entry_ids", ids.join(","));
    }
  }

  window.location.href = API + "/export-excel-summary?" + p.toString();
}

const edit = ref({
  open: false,
  loading: false,
  saving: false,
  error: "",
  entryId: null,
  idealCycle: 0,
  form: {},
  losses: [],
  processes: []
});

function toast(message, kind) {
  const k = kind || "success";
  if (window.ERP && typeof window.ERP.toast === "function") {
    window.ERP.toast(message, k);
    return;
  }
  console.log("[" + k + "] " + message);
}

function intOr(v) {
  const n = parseInt(v, 10);
  return isNaN(n) ? 0 : n;
}

function hmsParts(v) {
  const p = String(v || "").trim().split(":");
  const h = intOr(p[0]);
  const m = intOr(p[1]);
  const s = intOr(p[2]);
  return { h, m, s };
}

function hmsToMinutes(v) {
  const p = hmsParts(v);
  return p.h * 60 + p.m + p.s / 60;
}

function minToHms(mins, secs) {
  const m = intOr(mins);
  const s = intOr(secs);
  const h = Math.floor(m / 60);
  const mm = m % 60;
  return (
    String(h).padStart(2, "0") + ":" +
    String(mm).padStart(2, "0") + ":" +
    String(s).padStart(2, "0")
  );
}

function t3(v) {
  if (!v) return "";
  const p = String(v).split(":");
  while (p.length < 3) p.push("00");
  return p.slice(0, 3).map((x) => String(x).padStart(2, "0")).join(":");
}

const PR_LOSS_CODES = ["A17", "A21", "A22"];
const SETUP_CODE = "A7";

function lossMin(code) {
  const l = (edit.value.losses || []).find(
    (x) => String(x.loss_code || "").toUpperCase() === code
  );
  return l ? Number(l.loss_minutes) || 0 : 0;
}

const editLossTotal = computed(() =>
  (edit.value.losses || []).reduce((s, l) => s + (Number(l.loss_minutes) || 0), 0)
);

const live = computed(() => {
  const f = edit.value.form || {};

  let planned = 660;
  const st = String(f.start_time || "").trim();
  const en = String(f.end_time || "").trim();
  if (st && en) {
    let d = hmsToMinutes(en) - hmsToMinutes(st);
    if (d < 0) d += 1440;
    planned = d;
  }

  const totalLoss = editLossTotal.value;
  const prLoss = PR_LOSS_CODES.reduce((s, c) => s + lossMin(c), 0);

  const util = Math.max(planned - totalLoss, 0);
  const afterPr = Math.max(util - prLoss, 0);

  const cyc = hmsToMinutes(f.cycle_hms);
  const lu = hmsToMinutes(f.lu_hms);

  const ok = intOr(f.ok_qty);
  const rej = intOr(f.rejected_qty);
  const rw = intOr(f.hold_qty);
  const totQty = ok + rej + rw;

  const run = ok * (cyc + lu);

  const ar = planned > 0 ? Math.min(util / planned, 1) : 0;
  const pr = afterPr > 0 ? run / afterPr : 0;
  const qr = totQty > 0 ? ok / totQty : 1;
  const oee = ar * pr * qr;

  const ideal = Number(edit.value.idealCycle || 0);
  const target = ideal > 0 ? Math.max(planned - lossMin(SETUP_CODE), 0) / ideal : 0;
  const plva = target > 0 ? totQty / target : 0;

  return {
    planned: planned,
    util: util,
    run: run,
    target: target,
    ar: ar * 100,
    pr: pr * 100,
    qr: qr * 100,
    oee: oee * 100,
    plva: plva * 100
  };
});

// OSV_NUM_HELPER_V1
function num(v, d) {
  if (v === null || v === undefined || v === "") return "-";
  const n = Number(v);
  if (!isFinite(n)) return "-";
  return n.toFixed(d === undefined ? 0 : d);
}
// OSV_HMS_V2
function hmsPad2(n) {
  return (n < 10 ? "0" : "") + n;
}

function hmsComplete(x) {
  const raw = String(x || "").trim();
  if (!raw) { return ""; }

  let h, m, s;

  if (raw.indexOf(":") >= 0) {
    const p = raw.split(":");
    h = Number(p[0] || 0);
    m = Number(p[1] || 0);
    s = Number(p[2] || 0);
  } else {
    let d = raw.replace(/\D/g, "").slice(0, 6);
    if (!d) { return ""; }
    if (d.length % 2 === 1) { d = "0" + d; }
    d = (d + "0000").slice(0, 6);
    h = Number(d.slice(0, 2));
    m = Number(d.slice(2, 4));
    s = Number(d.slice(4, 6));
  }

  if (!isFinite(h) || !isFinite(m) || !isFinite(s)) { return ""; }
  if (h < 0 || m < 0 || s < 0 || h > 23 || m > 59 || s > 59) { return ""; }

  return hmsPad2(h) + ":" + hmsPad2(m) + ":" + hmsPad2(s);
}

const vHms = {
  mounted(el) {
    el.setAttribute("inputmode", "numeric");
    el.setAttribute("autocomplete", "off");
    el.setAttribute("spellcheck", "false");
    el.maxLength = 8;
    if (!el.placeholder) { el.placeholder = "HH:MM:SS"; }

    function done() {
      const full = hmsComplete(el.value);
      if (full && full !== el.value) {
        el.value = full;
        el.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }
    function onKey(e) {
      if (e.key === "Enter" || e.key === "Tab" || e.key === "ArrowUp" || e.key === "ArrowDown") {
        done();
      }
    }

    el.addEventListener("blur", done);
    el.addEventListener("keydown", onKey);
    el.__hmsOff = function () {
      el.removeEventListener("blur", done);
      el.removeEventListener("keydown", onKey);
    };
  },
  unmounted(el) {
    if (el.__hmsOff) { el.__hmsOff(); }
  }
};
function pct1(v) {
  return (Number(v) || 0).toFixed(1);
}

const zoneOptions = computed(() =>
  (opts.value.zones || []).map((z) => ({ label: z, value: z }))
);

const machineOptions = computed(() =>
  (opts.value.machines || []).map((m) => ({
    label: (m.machine_no || "") + " " + (m.machine_name || ""),
    value: String(m.id)
  }))
);

const operatorOptions = computed(() =>
  (opts.value.operators || []).map((o) => ({
    label: (o.employee_no || "") + " - " + (o.operator_name || ""),
    value: String(o.id)
  }))
);

const editorOperatorOptions = computed(() =>
  (opts.value.operators || []).map((o) => ({
    label: (o.employee_no || "") + " - " + (o.operator_name || ""),
    value: String(o.employee_no || "")
  }))
);

const processOptions = computed(() =>
  (edit.value.processes || []).map((p) => ({ label: p, value: p }))
);

const shiftOptions = computed(() => {
  const set = new Set(["1st", "2nd"]);
  for (const r of allRows.value) if (r.shift_name) set.add(r.shift_name);
  if (edit.value.form && edit.value.form.shift_name) {
    set.add(edit.value.form.shift_name);
  }
  return Array.from(set).map((s) => ({ label: s, value: s }));
});

async function openEdit(r) {
  edit.value = {
    open: true,
    loading: true,
    saving: false,
    error: "",
    entryId: r.entry_id,
    idealCycle: 0,
    form: {},
    losses: [],
    processes: []
  };

  try {
    const [eRes, mRes, pRes] = await Promise.all([
      fetch("/api/oee/entry/" + r.entry_id, { credentials: "same-origin", cache: "no-store" }),
      fetch("/api/oee/master-data", { credentials: "same-origin", cache: "no-store" }),
      fetch("/api/oee-machine/oee-allowed-processes", { credentials: "same-origin", cache: "no-store" })
    ]);

    const eData = await eRes.json();
    if (!eData.success) throw new Error(eData.error || "Unable to load entry");

    const mData = await mRes.json();
    const pData = await pRes.json();

    const e = eData.entry || {};

    const saved = {};
    for (const l of eData.losses || []) {
      saved[String(l.loss_code || "").toUpperCase().trim()] = Number(l.loss_minutes) || 0;
    }

    const types = Array.isArray(mData.loss_types) ? mData.loss_types : [];
    types.sort((a, b) => (a.display_order || 0) - (b.display_order || 0));

    edit.value.losses = types.map((lt) => {
      const code = String(lt.loss_code || "").toUpperCase().trim();
      const v = saved[code] || 0;
      return {
        loss_type_id: lt.id,
        loss_code: lt.loss_code,
        loss_name: lt.loss_name,
        loss_minutes: v ? String(v) : ""
      };
    });

    edit.value.processes = Array.isArray(pData.processes) ? pData.processes : [];
    edit.value.idealCycle = Number(e.ideal_cycle_minutes || 0);

    edit.value.form = {
      entry_date: String(e.entry_date || "").slice(0, 10),
      shift_name: e.shift_name || "",
      zone: e.zone || "",
      machine_id: e.machine_id ? String(e.machine_id) : "",
      machine_no: e.machine_no || "",
      machine_name: e.machine_name || "",
      operator_master_id: e.operator_master_id ? String(e.operator_master_id) : "",
      operator_employee_no: e.operator_employee_no || "",
      operator_name: e.operator_name || "",
      editor_operator: "",
      job_card_no: e.job_card_no || "",
      item_name: e.item_name || "",
      process_name: e.process_name || "",
      start_time: t3(e.start_time),
      end_time: t3(e.end_time),
      cycle_hms: minToHms(e.cycle_minutes, e.cycle_seconds),
      lu_hms: minToHms(e.load_unload_minutes, e.load_unload_seconds),
      ok_qty: intOr(e.ok_qty),
      rejected_qty: intOr(e.rejected_qty),
      hold_qty: intOr(e.hold_qty),
      remarks: e.remarks || ""
    };

    const cur = String(edit.value.form.process_name || "").toLowerCase().trim();
    if (cur && !edit.value.processes.some((p) => String(p).toLowerCase().trim() === cur)) {
      edit.value.processes = [edit.value.form.process_name].concat(edit.value.processes);
    }
  } catch (e) {
    edit.value.error = String(e.message || e);
  } finally {
    edit.value.loading = false;
  }
}

function closeEdit() {
  edit.value.open = false;
}

function onEditMachine() {
  const m = opts.value.machines.find(
    (x) => String(x.id) === String(edit.value.form.machine_id)
  );
  edit.value.form.machine_no = m ? m.machine_no : "";
  edit.value.form.machine_name = m ? m.machine_name : "";
}

function onEditOperator() {
  const o = opts.value.operators.find(
    (x) => String(x.id) === String(edit.value.form.operator_master_id)
  );
  edit.value.form.operator_employee_no = o ? o.employee_no : "";
  edit.value.form.operator_name = o ? o.operator_name : "";
}

// OEE_EDIT_REVIEW_SUBMISSION_V1
const reviewSubmit = ref({
  open: false, entryId: null, reason: "", saving: false, error: ""
});

async function submitEditForReview() {
  const current = edit.value;

  if (!current.open || current.loading ||
      current.saving || reviewSubmit.value.saving) return;

  if (!reviewSubmit.value.open ||
      reviewSubmit.value.entryId !== current.entryId) {
    reviewSubmit.value = {
      open: true,
      entryId: current.entryId,
      reason: "",
      saving: false,
      error: ""
    };
    return;
  }

  const reason = reviewSubmit.value.reason.trim();

  if (reason.length < 8 || reason.length > 500) {
    reviewSubmit.value.error =
      "Enter a correction reason between 8 and 500 characters.";
    return;
  }

  if (
    String(bootstrap.role || "").toLowerCase() === "operator" &&
    !String(current.form.editor_operator || "").trim()
  ) {
    reviewSubmit.value.error =
      "Select your operator code before submitting for review.";
    return;
  }

  reviewSubmit.value.saving = true;
  reviewSubmit.value.error = "";

  try {
    const response = await fetch(
      "/api/oee/entry/" + current.entryId,
      { credentials: "same-origin", cache: "no-store" }
    );

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw Error(data.error || "Unable to load original entry.");
    }

    const previous = data.entry || {};
    const form = current.form;

    const text = (v) => String(v ?? "").trim();
    const ident = (v) => text(v) === "0" ? "" : text(v);

    const whole = (v, field) => {
      const value = text(v);

      if (!/^\d+$/.test(value)) {
        throw Error(field + " must be a nonnegative whole number.");
      }

      return Number(value);
    };

    const cyc = hmsParts(form.cycle_hms);
    const lu = hmsParts(form.lu_hms);

    const comparisons = [
      ["job_card_no", text(form.job_card_no), text(previous.job_card_no)],
      ["process_name", text(form.process_name), text(previous.process_name)],
      ["start_time", t3(form.start_time), t3(previous.start_time)],
      ["end_time", t3(form.end_time), t3(previous.end_time)],
      ["cycle_minutes", cyc.h * 60 + cyc.m, Number(previous.cycle_minutes || 0)],
      ["cycle_seconds", cyc.s, Number(previous.cycle_seconds || 0)],
      ["load_unload_minutes", lu.h * 60 + lu.m, Number(previous.load_unload_minutes || 0)],
      ["load_unload_seconds", lu.s, Number(previous.load_unload_seconds || 0)],
      ["ok_qty", whole(form.ok_qty, "OK Qty"), Number(previous.ok_qty || 0)],
      ["rejected_qty", whole(form.rejected_qty, "Rejected Qty"), Number(previous.rejected_qty || 0)],
      ["hold_qty", whole(form.hold_qty, "Rework Qty"), Number(previous.hold_qty || 0)],
      ["remarks", text(form.remarks), text(previous.remarks)]
    ];

    const proposed = {};

    comparisons.forEach(([field, wanted, existing]) => {
      if (wanted !== existing) {
        proposed[field] = wanted;
      }
    });

    // Do not silently discard fields unsupported by the first review API.
    const unsupported = [
      ["Entry Date", text(form.entry_date), text(previous.entry_date).slice(0, 10)],
      ["Shift", text(form.shift_name), text(previous.shift_name)],
      ["Zone", text(form.zone), text(previous.zone)],
      ["Machine", ident(form.machine_id), ident(previous.machine_id)],
      ["Operator", ident(form.operator_master_id), ident(previous.operator_master_id)],
      ["Item Name", text(form.item_name), text(previous.item_name)]
    ]
      .filter(([, wanted, existing]) => wanted !== existing)
      .map(([field]) => field);

    const lossSignature = (records) => JSON.stringify(
      (records || [])
        .filter(x => Number(x.loss_minutes || 0) > 0)
        .map(x => [
          text(x.loss_code).toUpperCase(),
          Number(x.loss_minutes)
        ])
        .sort((a, b) => a[0].localeCompare(b[0]))
    );

    if (lossSignature(current.losses) !== lossSignature(data.losses)) {
      unsupported.push("Losses");
    }

    if (unsupported.length) {
      throw Error(
        "Review submission is not yet supported for: " +
        unsupported.join(", ") +
        ". No request was submitted."
      );
    }

    if (!Object.keys(proposed).length) {
      throw Error("No changed fields to submit for review.");
    }

    const submitResponse = await fetch(
      "/api/oee/correction-requests",
      {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          entry_id: current.entryId,
          proposed_data: proposed,
          reason,
          editor_operator: text(form.editor_operator)
        })
      }
    );

    const result = await submitResponse.json();

    if (!submitResponse.ok || !result.success) {
      throw Error(result.error || "Review submission failed.");
    }

    toast(
      "Correction request #" + result.request_id +
      " submitted for review. Production data unchanged.",
      "success"
    );

    reviewSubmit.value = {
      open: false,
      entryId: null,
      reason: "",
      saving: false,
      error: ""
    };

    closeEdit();

  } catch (error) {
    reviewSubmit.value.error = String(error.message || error);
    edit.value.error = reviewSubmit.value.error;
    toast(reviewSubmit.value.error, "warn");
  } finally {
    reviewSubmit.value.saving = false;
  }
}

async function saveEdit() {
  const f = edit.value.form;

  if (!f.process_name) {
    edit.value.error = "Select an allowed Process / Setup.";
    toast("Select an allowed Process / Setup.", "warn");
    return;
  }
  if (String(bootstrap.role || "").toLowerCase() === "operator" && !f.editor_operator) {
    edit.value.error = "Select your operator code, it must match the entry's operator.";
    toast("Select your operator code.", "warn");
    return;
  }

  edit.value.saving = true;
  edit.value.error = "";

  const cyc = hmsParts(f.cycle_hms);
  const lu = hmsParts(f.lu_hms);

  const payload = {
    entry_id: edit.value.entryId,
    entry_date: f.entry_date,
    shift_name: f.shift_name,
    zone: f.zone,
    machine_id: f.machine_id ? intOr(f.machine_id) : null,
    machine_no: f.machine_no,
    machine_name: f.machine_name,
    operator_master_id: f.operator_master_id ? intOr(f.operator_master_id) : null,
    operator_employee_no: f.operator_employee_no,
    operator_name: f.operator_name,
    editor_operator: String(f.editor_operator || "").trim(),
    job_card_no: f.job_card_no,
    item_name: f.item_name,
    process_name: f.process_name,
    start_time: t3(f.start_time),
    end_time: t3(f.end_time),
    cycle_minutes: cyc.h * 60 + cyc.m,
    cycle_seconds: cyc.s,
    load_unload_minutes: lu.h * 60 + lu.m,
    load_unload_seconds: lu.s,
    ok_qty: intOr(f.ok_qty),
    rejected_qty: intOr(f.rejected_qty),
    hold_qty: intOr(f.hold_qty),
    remarks: f.remarks,
    losses: edit.value.losses
      .map((l) => ({
        loss_type_id: l.loss_type_id,
        loss_code: l.loss_code,
        loss_name: l.loss_name,
        loss_minutes: Number(l.loss_minutes) || 0
      }))
      .filter((l) => l.loss_minutes > 0)
  };

  try {
    const res = await fetch("/api/oee/entry/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      cache: "no-store",
      body: JSON.stringify(payload)
    });
    const d = await res.json();
    if (!d.success) throw new Error(d.error || "Update failed");
    toast("Entry updated. Metrics recomputed.", "success");
    closeEdit();
    await loadData();
    if (clog.value.allowed) await loadChangeLog();
  } catch (e) {
    edit.value.error = String(e.message || e);
    toast(String(e.message || e), "error");
  } finally {
    edit.value.saving = false;
  }
}
// OSV_ACT_EDIT_V1
const aedit = ref({
  open: false, loading: false, saving: false, error: "",
  entryId: null, type: "", title: "", form: {}, losses: []
});

const aeditLossTotal = computed(() =>
  (aedit.value.losses || []).reduce((s, l) => s + (Number(l.loss_minutes) || 0), 0)
);

const aeditDuration = computed(() => {
  const f = aedit.value.form || {};
  const st = String(f.start_time || "").trim();
  const en = String(f.end_time || "").trim();
  if (!st || !en) return 0;
  let d = hmsToMinutes(en) - hmsToMinutes(st);
  if (d < 0) d += 1440;
  return d;
});

const aeditMismatch = computed(() => {
  if (aedit.value.type !== "MACHINE_LOSS") return false;
  return Math.abs(aeditDuration.value - aeditLossTotal.value) >= 0.01;
});

async function openActivityEdit(a) {
  aedit.value = {
    open: true, loading: true, saving: false, error: "",
    entryId: a.entry_id, type: "", title: "", form: {}, losses: []
  };
  try {
    const [eRes, mRes] = await Promise.all([
      fetch("/api/oee/entry/" + a.entry_id, { credentials: "same-origin", cache: "no-store" }),
      fetch("/api/oee/master-data", { credentials: "same-origin", cache: "no-store" })
    ]);
    const eData = await eRes.json();
    if (!eData.success) throw new Error(eData.error || "Unable to load activity.");
    if (!eData.can_edit) throw new Error("You do not have permission to edit this activity.");

    const e = eData.entry || {};
    const t = String(e.activity_type || "").trim().toUpperCase();
    if (t !== "MACHINE_LOSS" && t !== "TOOL_ROOM" && t !== "DEVELOPMENT") {
      throw new Error("This is not an editable activity entry.");
    }

    const mData = await mRes.json();
    const saved = {};
    for (const l of eData.losses || []) {
      saved[String(l.loss_code || "").toUpperCase().trim()] = Number(l.loss_minutes) || 0;
    }
    const types = Array.isArray(mData.loss_types) ? mData.loss_types : [];
    types.sort((x, y) => (x.display_order || 0) - (y.display_order || 0));
    aedit.value.losses = types.map((lt) => {
      const code = String(lt.loss_code || "").toUpperCase().trim();
      const vv = saved[code] || 0;
      return {
        loss_type_id: lt.id, loss_code: lt.loss_code,
        loss_name: lt.loss_name, loss_minutes: vv ? String(vv) : ""
      };
    });

    aedit.value.type = t;
    aedit.value.title = a.activity_name || e.item_name || t;
    aedit.value.form = {
      entry_date: String(e.entry_date || "").slice(0, 10),
      shift_name: e.shift_name || "",
      zone: e.zone || "",
      machine_id: e.machine_id ? String(e.machine_id) : "",
      operator_master_id: e.operator_master_id ? String(e.operator_master_id) : "",
      editor_operator: "",
      start_time: t3(e.start_time),
      end_time: t3(e.end_time),
      remarks: e.remarks || ""
    };
  } catch (err) {
    toast(String(err.message || err), "error");
    aedit.value.open = false;
  } finally {
    aedit.value.loading = false;
  }
}

function closeActivityEdit() { aedit.value.open = false; }

async function saveActivityEdit() {
  const f = aedit.value.form;

  if (aeditMismatch.value) {
    const msg = "Machine Loss time mismatch. Start-End duration is "
      + aeditDuration.value.toFixed(2) + " min, but A1-A27 total is "
      + aeditLossTotal.value.toFixed(2) + " min.";
    aedit.value.error = msg;
    toast(msg, "error");
    return;
  }
  if (String(bootstrap.role || "").toLowerCase() === "operator" && !f.editor_operator) {
    aedit.value.error = "Select your operator code.";
    toast("Select your operator code.", "warn");
    return;
  }

  aedit.value.saving = true;
  aedit.value.error = "";

  const payload = {
    entry_id: aedit.value.entryId,
    editor_operator: String(f.editor_operator || "").trim(),
    machine_id: f.machine_id ? intOr(f.machine_id) : null,
    operator_master_id: f.operator_master_id ? intOr(f.operator_master_id) : null,
    entry_date: f.entry_date,
    shift_name: f.shift_name,
    zone: f.zone,
    start_time: t3(f.start_time),
    end_time: t3(f.end_time),
    remarks: f.remarks,
    losses: aedit.value.losses
      .map((l) => ({
        loss_type_id: l.loss_type_id, loss_code: l.loss_code,
        loss_name: l.loss_name, loss_minutes: Number(l.loss_minutes) || 0
      }))
      .filter((l) => l.loss_minutes > 0)
  };

  try {
    const res = await fetch("/api/oee/entry/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      cache: "no-store",
      body: JSON.stringify(payload)
    });
    const d = await res.json();
    if (!d.success) throw new Error(d.error || "Activity update failed.");
    toast("Activity updated successfully.", "success");
    closeActivityEdit();
    await loadData();
    if (clog.value.allowed) await loadChangeLog();
  } catch (err) {
    aedit.value.error = String(err.message || err);
    toast(String(err.message || err), "error");
  } finally {
    aedit.value.saving = false;
  }
}
// OSV_CHANGELOG_V1
const clog = ref({
  allowed: true, loading: false, rows: [], count: 0,
  from: "", to: "", action: ""
});

const clogActionOptions = [
  { label: "All", value: "" },
  { label: "Update", value: "update" },
  { label: "Delete", value: "delete" }
];

function clogVal(x) {
  if (x === null || x === undefined || x === "") return "empty";
  return String(x);
}

function clogDefaults() {
  const now = new Date();
  const from = new Date(now);
  from.setDate(now.getDate() - 7);
  clog.value.from = iso(from);
  clog.value.to = iso(now);
}

async function loadChangeLog() {
  clog.value.loading = true;
  try {
    const p = new URLSearchParams();
    p.set("limit", "300");
    if (clog.value.from) p.set("date_from", clog.value.from);
    if (clog.value.to) p.set("date_to", clog.value.to);
    if (clog.value.action) p.set("action", clog.value.action);

    const res = await fetch("/api/oee/entry-audit?" + p.toString(), {
      credentials: "same-origin",
      cache: "no-store"
    });

    if (res.status === 403) {
      clog.value.allowed = false;
      clog.value.rows = [];
      clog.value.count = 0;
      if (bottomTab.value === "clog") bottomTab.value = "loss";
      return;
    }

    const d = await res.json();
    if (d && d.success === false) {
      throw new Error(d.error || "Change log request failed.");
    }

    clog.value.allowed = true;
    clog.value.rows = d.rows || [];
    clog.value.count = d.count === undefined ? clog.value.rows.length : d.count;
  } catch (err) {
    clog.value.rows = [];
    clog.value.count = 0;
    toast(String(err.message || err), "error");
  } finally {
    clog.value.loading = false;
  }
}
const view = ref({ open: false, row: null });

function openView(r) {
  view.value = { open: true, row: r };
}

function closeView() {
  view.value.open = false;
}

const del = ref({ open: false, row: null, reason: "", busy: false, error: "" });

function openDelete(r) {
  del.value = { open: true, row: r, reason: "", busy: false, error: "" };
}

// OSV_ACT_DELETE_V1
async function openActivityDelete(a) {
  try {
    const res = await fetch("/api/oee/entry/" + a.entry_id, {
      credentials: "same-origin",
      cache: "no-store"
    });
    const d = await res.json();
    if (!d.success) throw new Error(d.error || "Unable to load activity.");
    if (!d.can_delete) {
      throw new Error("You do not have permission to delete this activity.");
    }
    del.value = {
      open: true,
      row: {
        entry_id: a.entry_id,
        entry_date: a.entry_date,
        job_card_no: (a.activity_type || "Activity") + " / " + (a.activity_name || "-")
      },
      reason: "",
      busy: false,
      error: ""
    };
  } catch (e) {
    toast(String(e.message || e), "error");
  }
}
function closeDelete() {
  del.value.open = false;
}

async function confirmDelete() {
  const reason = String(del.value.reason || "").trim();
  if (!reason) {
    del.value.error = "A reason is required.";
    toast("A reason is required to delete an entry.", "warn");
    return;
  }

  del.value.busy = true;
  del.value.error = "";

  try {
    const res = await fetch("/api/oee/entry/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      cache: "no-store",
      body: JSON.stringify({
        entry_id: del.value.row.entry_id,
        reason: reason
      })
    });

    const d = await res.json();
    if (!d.success) throw new Error(d.error || "Delete failed");

    toast("Entry deleted.", "success");
    closeDelete();
    await loadData();
    if (clog.value.allowed) await loadChangeLog();
  } catch (e) {
    del.value.error = String(e.message || e);
    toast(String(e.message || e), "error");
  } finally {
    del.value.busy = false;
  }
}

function fld(v, suffix) {
  if (v === null || v === undefined || v === "") return "\u2014";
  return String(v) + (suffix || "");
}

function kpi(v, d) {
  return Number(v || 0).toLocaleString(undefined, {
    minimumFractionDigits: d,
    maximumFractionDigits: d
  });
}

onMounted(async () => {
  document.addEventListener("click", onDocClick);
  document.addEventListener("keydown", onKeyNav);
  document.addEventListener("keydown", onDrawerEnter);
  window.addEventListener("resize", onTableScroll);
  setTimeout(onTableScroll, 900);
  restoreColOrder();
  restoreColWidths();
  await loadOptions();
  clogDefaults();
  loadChangeLog();
  applyPreset("today");
});

onBeforeUnmount(() => {
  document.removeEventListener("click", onDocClick);
  document.removeEventListener("keydown", onKeyNav);
  document.removeEventListener("keydown", onDrawerEnter);
  window.removeEventListener("resize", onTableScroll);
});
</script>


<template>
  <div class="dvv-page">

    <header class="dvv-header">
      <div>
        <div class="dvv-breadcrumb">
          <span>OEE</span>
          <i class="pi pi-angle-right"></i>
          <span>Summary</span>
        </div>

        <div class="dvv-title-row">
          <h1>OEE Summary</h1>
        </div>

      </div>

      <div class="dvv-header-actions" v-if="canExport">

        <Button
          icon="pi pi-table"
          label="Export Summary"
          size="small"
          @click="exportSummary"
        />
      </div>
    </header>

    <div class="dvv-tabs">
      <button
        v-for="p in presets"
        :key="p.key"
        :class="{ active: preset === p.key }"
        @click="applyPreset(p.key)"
      >{{ p.label }}</button>
    </div>

    <section class="dvv-toolbar">
      <div class="dvv-search-wrap">
        <i class="pi pi-search"></i>
        <InputText
          v-model="search"
          class="dvv-search"
          placeholder="Search machine, operator, JC, item, operation..."
        />
        <button
          v-if="search"
          type="button"
          class="dvv-clear-search"
          @click="search = ''"
        >
          <i class="pi pi-times"></i>
        </button>
      </div>

      <div class="dvv-toolbar-actions">
        <Button
          icon="pi pi-table"
          label="Columns"
          severity="secondary"
          outlined
          size="small"
          @click.stop="openColumnPopover"
        />

      </div>
    </section>

    <div v-if="activeExcelFilters.length" class="dvv-active-excel-filters">
      <span>Column filters</span>
      <span v-for="f in activeExcelFilters" :key="f.key" class="dvv-filter-chip">
        {{ f.label }} <strong>{{ f.count }}</strong>
      </span>
      <button type="button" class="dvv-chip-clear" @click="clearAllExcelFilters">
        Clear all
      </button>
    </div>
    <!-- OSV_KPI_GATE_V1 -->
    <div v-if="canExport" class="dvv-kpi-row">
      <div class="dvv-kpi"><span>Sessions</span><strong>{{ total }}</strong></div>
      <div class="dvv-kpi"><span>Avg OEE</span><strong>{{ kpi(totals.avg_oee_pct, 1) }}%</strong></div>
      <div class="dvv-kpi"><span>Planned</span><strong>{{ kpi(totals.total_planned, 0) }} min</strong></div>
      <div class="dvv-kpi"><span>Utilised</span><strong>{{ kpi(totals.total_util, 0) }} min</strong></div>
      <div class="dvv-kpi"><span>OK Produced</span><strong>{{ kpi(totals.total_ok, 0) }}</strong></div>
      <div class="dvv-kpi"><span>Losses</span><strong>{{ kpi(totals.total_losses_min, 0) }} min</strong></div>
      <div class="dvv-kpi"><span>Activities</span><strong>{{ activities.length }}</strong></div>
      <div class="dvv-kpi"><span>Tool Entries</span><strong>{{ kpi(totals.tool_entry_count, 0) }}</strong></div>
    </div>

    <section class="dvv-table-card">
   <div v-if="bottomTab === 'sess'" class="dvv-table-info">
        <div>
          <strong>OEE Sessions</strong>
          <span>{{ Number(total || 0).toLocaleString('en-IN') }} records</span>
        </div>
        <div class="dvv-table-info-right">
          <span>{{ visibleColumns.length }} columns visible</span>
          <span v-if="errorMessage" style="color:#c43c3c">{{ errorMessage }}</span>
        </div>
      </div>

      <div v-if="loading && !allRows.length" class="dvv-table-loading">
        <Skeleton v-for="n in 10" :key="n" height="39px" class="dvv-skeleton" />
      </div>

      <div v-else ref="tableScroll" class="dvv-table-scroll" @scroll="onTableScroll" @dragover.prevent="onTableDragOver" @dragleave="stopColAuto" @drop="stopColAuto">
        <table class="dvv-table">

          <thead>
            <tr>
              <th
                v-for="column in visibleColumns"
                :key="column.key"
                :style="{ minWidth: column.width + 'px', width: column.width + 'px' }"
                :data-key="column.key"
                :class="colDragClass(column)"
                draggable="true"
                @dragstart="onColDragStart($event, column)"
                @dragover.prevent="onColDragOver($event, column)"
                @drop.prevent="onColDrop(column)"
                @dragend="onColDragEnd"
              >
                <div class="dvv-th-inner">
                  <button type="button" class="dvv-th-sort" @click="sortBy(column)">
                    <span>{{ column.label }}</span>
                    <i :class="sortIcon(column)"></i>
                  </button>

                  <button
                    v-if="isFilterable(column.key)"
                    type="button"
                    class="dvv-th-filter"
                    :class="{ active: isExcelFilterActive(column.key) }"
                    title="Filter column"
                    @click.stop="openHeaderFilter($event, column)"
                  >
                    <i class="pi pi-filter"></i>
                  </button>
                </div>
                <span class="osv-resize" @mousedown.stop.prevent="startResize($event, column)"></span>
              </th>

              <th class="dvv-action-head">Actions</th>
            </tr>
          </thead>

          <tbody>
            <tr v-if="!loading && !rows.length">
              <td :colspan="visibleColumns.length + 1" class="dvv-empty">
                <i class="pi pi-search"></i>
                <strong>No records found</strong>
                <span>Change search or filters and try again.</span>
              </td>
            </tr>

            <tr v-else v-for="r in rows" :key="r.entry_id" @click="openView(r)">
              <td
                v-for="column in visibleColumns"
                :key="column.key"
                :class="cellClass(r, column)"
              >
                <span class="dvv-cell-ellipsis">{{ text(r, column) }}</span>
              </td>

              <td class="dvv-row-actions">

                <button title="Edit" :disabled="!r.can_edit" @click.stop="openEdit(r)">
                  <i class="pi pi-pencil"></i>
                </button>
                <button title="Delete" :disabled="!r.can_delete" @click.stop="openDelete(r)">
                  <i class="pi pi-trash"></i>
                </button>
              </td>
            </tr>
          </tbody>

        </table>
      </div>

      <button
        type="button"
        class="osv-navx left"
        v-show="canLeft"
        title="Previous column, Left arrow"
        @click="scrollCols(-1)"
      ><i class="pi pi-chevron-left"></i></button>
      <button
        type="button"
        class="osv-navx right"
        v-show="canRight"
        title="Next column, Right arrow"
        @click="scrollCols(1)"
      ><i class="pi pi-chevron-right"></i></button>

      <footer class="dvv-pagination">
        <div class="dvv-page-count">
          Showing <strong>{{ firstRecord }}</strong> &ndash;
          <strong>{{ lastRecord }}</strong> of
          <strong>{{ Number(total || 0).toLocaleString('en-IN') }}</strong>
        </div>

        <div class="dvv-pagination-actions">
          <span>Rows</span>
          <Select
            v-model="perPage"
            :options="perPageOptions"
            class="dvv-per-page"
            @change="changePerPage"
          />
          <Button
            icon="pi pi-angle-left"
            severity="secondary"
            outlined
            size="small"
            :disabled="page <= 1"
            @click="previousPage"
          />
          <span class="dvv-page-label">
            Page <strong>{{ page }}</strong> of <strong>{{ totalPages }}</strong>
          </span>
          <Button
            icon="pi pi-angle-right"
            severity="secondary"
            outlined
            size="small"
            :disabled="page >= totalPages"
            @click="nextPage"
          />
        </div>
      </footer>

    </section>

    <div
      v-if="columnPopover.open"
      class="dvv-column-popover"
      :style="{ top: columnPopover.top + 'px', left: columnPopover.left + 'px' }"
      @click.stop
    >
      <div class="dvv-popover-head">
        <div>
          <strong>Columns</strong>
          <span>Show or hide</span>
        </div>
        <button type="button" @click="closeColumnPopover">
          <i class="pi pi-times"></i>
        </button>
      </div>

      <button type="button" class="osv-colreset" @click="resetColOrder">
        Reset column order and width
      </button>
      <div class="dvv-column-list">
        <label v-for="c in columns" :key="c.key">
          <input type="checkbox" v-model="c.visible" />
          <span>{{ c.label }}</span>
        </label>
      </div>
    </div>

    <div
      v-if="headerFilter.open"
      ref="popEl"
      class="dvv-header-filter-popover"
      :style="{ top: headerFilter.top + 'px', left: headerFilter.left + 'px' }"
      @click.stop
    >
      <div class="dvv-popover-head">
        <div>
          <strong>{{ headerFilter.label }}</strong>
          <span>Filter values</span>
        </div>
        <button type="button" @click="closeHeaderFilter">
          <i class="pi pi-times"></i>
        </button>
      </div>

      <div class="dvv-filter-sort-actions">
        <button
          type="button"
          @click="sortCol = headerFilter.key; sortOrder = 'asc'; page = 1; closeHeaderFilter()"
        >
          <i class="pi pi-sort-amount-up"></i> Sort A to Z
        </button>
        <button
          type="button"
          @click="sortCol = headerFilter.key; sortOrder = 'desc'; page = 1; closeHeaderFilter()"
        >
          <i class="pi pi-sort-amount-down"></i> Sort Z to A
        </button>
      </div>

      <div class="dvv-filter-search">
        <i class="pi pi-search"></i>
        <input v-model="headerFilter.search" type="text" placeholder="Search values..." />
      </div>

      <div class="dvv-filter-select-actions">
        <button type="button" @click="selectAllHeaderValues">Select All</button>
        <button type="button" @click="clearHeaderValuesDraft">Deselect All</button>
      </div>

      <div class="dvv-filter-values">
        <label v-for="option in visibleHeaderFilterOptions" :key="String(option)">
          <input
            type="checkbox"
            :checked="headerFilter.draft.includes(String(option))"
            @change="toggleHeaderFilterValue(option, $event.target.checked)"
          />
          <span>{{ option === '' ? '(Blanks)' : option }}</span>
        </label>
      </div>

      <div class="dvv-filter-select-actions" style="padding: 9px 10px">
        <Button
          label="Clear"
          severity="secondary"
          outlined
          size="small"
          @click="clearHeaderFilter"
        />
        <Button label="Apply" size="small" @click="applyHeaderFilter" />
      </div>
    </div>

    <div v-if="view.open" class="osv-scrim" @click="closeView"></div>
    <aside v-if="view.open" class="osv-drawer" @click.stop>
      <header class="osv-drawer-head">
        <div>
          <strong>{{ view.row.job_card_no || 'Entry' }}</strong>
          <span>{{ view.row.entry_date }} &middot; Shift {{ view.row.shift_name }}</span>
        </div>
        <button type="button" @click="closeView"><i class="pi pi-times"></i></button>
      </header>

      <div class="osv-drawer-body">

        <div class="osv-sec">Identity</div>
        <dl class="osv-dl">
          <dt>Machine</dt><dd>{{ fld(view.row.machine_no) }} {{ view.row.machine_name }}</dd>
          <dt>Zone</dt><dd>{{ fld(view.row.zone) }}</dd>
          <dt>Operator</dt><dd>{{ fld(view.row.operator_name) }}</dd>
          <dt>Employee No</dt><dd>{{ fld(view.row.employee_no) }}</dd>
        </dl>

        <div class="osv-sec">Job Card</div>
        <dl class="osv-dl">
          <dt>Item</dt><dd>{{ fld(view.row.item_name) }}</dd>
          <dt>Size</dt><dd>{{ fld(view.row.size) }}</dd>
          <dt>Operation</dt><dd>{{ fld(view.row.process_name) }}</dd>
          <dt>Cycle</dt><dd>{{ view.row.cycle_minutes }}m {{ view.row.cycle_seconds }}s</dd>
          <dt>Load / Unload</dt>
          <dd>{{ view.row.load_unload_minutes }}m {{ view.row.load_unload_seconds }}s</dd>
        </dl>

        <div class="osv-sec">Timing</div>
        <dl class="osv-dl">
          <dt>Start</dt><dd>{{ fld(view.row.start_time) }}</dd>
          <dt>End</dt><dd>{{ fld(view.row.end_time) }}</dd>
          <dt>Planned</dt><dd>{{ fld(view.row.planned_minutes, ' min') }}</dd>
          <dt>Utilisation</dt><dd>{{ fld(view.row.utilization_minutes, ' min') }}</dd>
          <dt>Run</dt><dd>{{ fld(view.row.run_minutes, ' min') }}</dd>
          <dt>AR Loss</dt><dd>{{ fld(view.row.ar_loss_minutes, ' min') }}</dd>
          <dt>PR Loss</dt><dd>{{ fld(view.row.pr_loss_minutes, ' min') }}</dd>
        </dl>

        <div class="osv-sec">Quantity</div>
        <dl class="osv-dl">
          <dt>OK</dt><dd>{{ view.row.ok_qty }}</dd>
          <dt>Rejected</dt><dd>{{ view.row.rejected_qty }}</dd>
          <dt>Rework</dt><dd>{{ view.row.hold_qty }}</dd>
          <dt>Target</dt><dd>{{ fld(view.row.target_qty) }}</dd>
        </dl>

        <div class="osv-sec">Ratios</div>
        <dl class="osv-dl">
          <dt>Availability</dt><dd>{{ view.row.ar_pct }}%</dd>
          <dt>Performance</dt><dd>{{ view.row.pr_pct }}%</dd>
          <dt>Quality</dt><dd>{{ view.row.qr_pct }}%</dd>
          <dt>OEE</dt><dd><strong>{{ view.row.oee_pct }}%</strong></dd>
        </dl>

        <div class="osv-sec">
          Losses
          <span>{{ (view.row.losses || []).length }}</span>
        </div>
        <table class="osv-mini" v-if="(view.row.losses || []).length">
          <thead>
            <tr><th>Code</th><th>Reason</th><th>Cat</th><th>Minutes</th></tr>
          </thead>
          <tbody>
            <tr v-for="(l, i) in view.row.losses" :key="i">
              <td>{{ l.code }}</td>
              <td>{{ l.name }}</td>
              <td>{{ l.category }}</td>
              <td>{{ l.minutes }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="osv-none">No detailed losses recorded.</p>

        <div class="osv-sec">
          Tool Entries
          <span>{{ (view.row.tools || []).length }}</span>
        </div>
        <table class="osv-mini" v-if="(view.row.tools || []).length">
          <thead>
            <tr><th>Pos</th><th>UID</th><th>Tool</th><th>Life</th></tr>
          </thead>
          <tbody>
            <tr v-for="(x, i) in view.row.tools" :key="i">
              <td>{{ x.position_code || x.position }}</td>
              <td>{{ x.uid }}</td>
              <td>{{ x.tool_name }}</td>
              <td>{{ x.tool_life }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="osv-none">No tool entries.</p>

        <div class="osv-sec">Remarks</div>
        <p class="osv-remark">{{ fld(view.row.remarks) }}</p>

      </div>
    </aside>



    <div v-if="edit.open" class="osv-scrim" @click="closeEdit"></div>
    <aside v-if="edit.open" class="osv-drawer" @click.stop>
      <header class="osv-drawer-head">
        <div>
          <strong>Edit entry #{{ edit.entryId }}</strong>
          <span>{{ edit.form.job_card_no }} &middot; {{ edit.form.item_name }}</span>
        </div>
        <button type="button" @click="closeEdit"><i class="pi pi-times"></i></button>
      </header>

      <div v-if="!edit.loading" class="osv-live">
        <div class="osv-live-cell">
          <span>OEE</span>
          <strong :class="live.oee >= 70 ? 'ok' : live.oee >= 45 ? 'mid' : 'bad'">
            {{ pct1(live.oee) }}%
          </strong>
        </div>
        <div class="osv-live-cell">
          <span>PLVA</span>
          <strong>{{ pct1(live.plva) }}%</strong>
        </div>
        <div class="osv-live-cell">
          <span>PR</span>
          <strong>{{ pct1(live.pr) }}%</strong>
        </div>
        <div class="osv-live-cell">
          <span>AR</span>
          <strong>{{ pct1(live.ar) }}%</strong>
        </div>
        <div class="osv-live-cell">
          <span>QR</span>
          <strong>{{ pct1(live.qr) }}%</strong>
        </div>

      </div>

      <div class="osv-drawer-body">
        <p v-if="edit.loading" class="osv-none">Loading entry...</p>

        <template v-else>
          <p v-if="edit.error" class="osv-err">{{ edit.error }}</p>

          <div class="osv-sec">Identity</div>
          <div class="osv-form">
            <div class="osv-fld"><span>Entry Date</span>
              <input type="date" v-model="edit.form.entry_date" />
            </div>
            <div class="osv-fld"><span>Shift</span>
              <Select
                v-model="edit.form.shift_name"
                :options="shiftOptions"
                optionLabel="label"
                optionValue="value"
                placeholder="Select shift"
                class="osv-sel"
              />
            </div>
            <div class="osv-fld"><span>Zone</span>
              <Select
                v-model="edit.form.zone"
                :options="zoneOptions"
                optionLabel="label"
                optionValue="value"
                placeholder="Select zone"
                showClear
                class="osv-sel"
              />
            </div>
            <div class="osv-fld"><span>Machine</span>
              <Select
                v-model="edit.form.machine_id"
                :options="machineOptions"
                optionLabel="label"
                optionValue="value"
                placeholder="Select machine"
                filter
                showClear
                class="osv-sel"
                @change="onEditMachine"
              />
            </div>
            <div class="osv-fld wide"><span>Operator</span>
              <Select
                v-model="edit.form.operator_master_id"
                :options="operatorOptions"
                optionLabel="label"
                optionValue="value"
                placeholder="Select operator"
                filter
                showClear
                class="osv-sel"
                @change="onEditOperator"
              />
            </div>
            <div class="osv-fld wide">
              <span>Your operator code, required when an operator edits</span>
              <Select
                v-model="edit.form.editor_operator"
                :options="editorOperatorOptions"
                optionLabel="label"
                optionValue="value"
                placeholder="Select your code"
                filter
                showClear
                class="osv-sel"
              />
            </div>
          </div>

          <div class="osv-sec">Job Card</div>
          <div class="osv-form">
            <div class="osv-fld"><span>JC No.</span>
              <input type="text" v-model="edit.form.job_card_no" />
            </div>
            <div class="osv-fld"><span>Item</span>
              <input type="text" v-model="edit.form.item_name" />
            </div>
            <div class="osv-fld wide"><span>Process / Setup</span>
              <Select
                v-model="edit.form.process_name"
                :options="processOptions"
                optionLabel="label"
                optionValue="value"
                placeholder="Select process"
                filter
                class="osv-sel"
              />
            </div>
          </div>

          <div class="osv-sec">Timing</div>
          <div class="osv-form">
            <div class="osv-fld"><span>Start Time</span>
              <input type="text" inputmode="numeric" placeholder="HH:MM:SS"
                     v-hms v-model="edit.form.start_time" />
            </div>
            <div class="osv-fld"><span>End Time</span>
              <input type="text" inputmode="numeric" placeholder="HH:MM:SS"
                     v-hms v-model="edit.form.end_time" />
            </div>
            <div class="osv-fld"><span>Cycle Time</span>
              <input type="text" inputmode="numeric" placeholder="HH:MM:SS"
                     v-hms v-model="edit.form.cycle_hms" />
            </div>
            <div class="osv-fld"><span>Load / Unload</span>
              <input type="text" inputmode="numeric" placeholder="HH:MM:SS"
                     v-hms v-model="edit.form.lu_hms" />
            </div>
          </div>

          <div class="osv-sec">Quantity</div>
          <div class="osv-form">
            <div class="osv-fld"><span>OK Qty</span>
              <input type="text" inputmode="numeric" v-model="edit.form.ok_qty" />
            </div>
            <div class="osv-fld"><span>Rejected Qty</span>
              <input type="text" inputmode="numeric" v-model="edit.form.rejected_qty" />
            </div>
            <div class="osv-fld"><span>Rework Qty</span>
              <input type="text" inputmode="numeric" v-model="edit.form.hold_qty" />
            </div>
          </div>

          <div class="osv-sec">
            Losses
            <span>{{ editLossTotal }} min total</span>
          </div>
          <div class="osv-loss-grid">
            <div class="osv-fld-loss" v-for="(l, i) in edit.losses" :key="l.loss_code">
              <span>
                <strong>{{ l.loss_code }}</strong>
                {{ l.loss_name }}
              </span>
              <input
                type="text"
                inputmode="decimal"
                placeholder="0"
                v-model="edit.losses[i].loss_minutes"
              />
            </div>
          </div>

          <div class="osv-sec">Remarks</div>
          <textarea class="osv-remark-input" rows="3" v-model="edit.form.remarks"></textarea>
        </template>
      </div>

      <div class="osv-modal-actions">
        <Button label="Cancel" severity="secondary" outlined size="small" @click="closeEdit" />
        <Button
          label="Save Changes"
          size="small"
          :loading="edit.saving"
          :disabled="edit.loading"
          @click="saveEdit"
        />
      </div>
    </aside>
    <section class="dvv-table-card" style="margin-top:10px">
      <div class="dvv-tabs" style="margin:0;padding:0 10px">
        <button
          :class="{ active: bottomTab === 'loss' }"
          @click="bottomTab = 'loss'"
        >
          <i class="pi pi-exclamation-triangle"></i>
          Top Losses
          <span class="dvv-filter-chip">{{ topLosses.length }}</span>
        </button>
        <button
          :class="{ active: bottomTab === 'act' }"
          @click="bottomTab = 'act'"
        >
          <i class="pi pi-cog"></i>
          Activities
          <span class="dvv-filter-chip">{{ activities.length }}</span>
        </button>
        <button
          :class="{ active: bottomTab === 'tool' }"
          @click="bottomTab = 'tool'"
        >
          <i class="pi pi-wrench"></i>
          Tool Entries
          <span class="dvv-filter-chip">{{ toolEntries.length }}</span>
        </button>
        <button
          v-if="clog.allowed"
          :class="{ active: bottomTab === 'clog' }"
          @click="bottomTab = 'clog'"
        >
          <i class="pi pi-history"></i>
          Change Log
          <span class="dvv-filter-chip">{{ clog.count }}</span>
        </button>
      </div>
      <div class="dvv-table-scroll">

        <table v-if="bottomTab === 'loss'" class="dvv-table">
          <thead>
            <tr>
              <th style="width:90px">Code</th>
              <th class="dvv-th-left">Reason</th>
              <th style="width:90px">Category</th>
              <th style="width:110px">Minutes</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!topLosses.length">
              <td colspan="4" class="dvv-empty">
                <i class="pi pi-check-circle"></i>
                <strong>No losses recorded</strong>
                <span>Nothing was logged against A1 to A27 in this period.</span>
              </td>
            </tr>
            <tr v-for="(l, i) in topLosses" :key="i">
              <td>{{ l.code }}</td>
              <td class="dvv-cell-left">{{ l.name }}</td>
              <td>{{ l.category }}</td>
              <td class="dvv-cell-center">{{ num(l.total_min, 1) }}</td>
            </tr>
          </tbody>
        </table>

        <table v-if="bottomTab === 'act'" class="dvv-table">
          <thead>
            <tr>
              <th style="width:110px">Date</th>
              <th style="width:80px">Shift</th>
              <th style="width:140px">Type</th>
              <th class="dvv-th-left" style="width:230px">Name</th>
              <th style="width:180px">Machine</th>
              <th style="width:220px">Operator</th>
              <th style="width:95px">Start</th>
              <th style="width:95px">End</th>
              <th style="width:100px">Planned</th>
              <th style="width:95px">Util</th>
              <th style="width:100px">AR Loss</th>
              <th style="width:100px">PR Loss</th>
              <th class="dvv-th-left">Remarks</th>
              <th class="dvv-action-head">Actions</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!activities.length">
              <td colspan="14" class="dvv-empty">
                <i class="pi pi-search"></i>
                <strong>No activities</strong>
                <span>No Tool Room, Development or Machine Loss entries in this period.</span>
              </td>
            </tr>
            <tr v-for="a in activities" :key="a.entry_id">
              <td>{{ a.entry_date }}</td>
              <td>{{ a.shift_name }}</td>
              <td>{{ a.activity_type }}</td>
              <td class="dvv-cell-left">{{ a.activity_name || '-' }}</td>
              <td>{{ a.machine_no }} {{ a.machine_name }}</td>
              <td>{{ a.operator_name || '-' }}</td>
              <td>{{ a.start_time }}</td>
              <td>{{ a.end_time }}</td>
              <td class="dvv-cell-center">{{ num(a.planned_minutes, 1) }}</td>
              <td class="dvv-cell-center">{{ num(a.utilization_minutes, 1) }}</td>
              <td class="dvv-cell-center">{{ num(a.ar_loss_minutes, 1) }}</td>
              <td class="dvv-cell-center">{{ num(a.pr_loss_minutes, 1) }}</td>
              <td class="dvv-cell-left">{{ a.remarks || '-' }}</td>
              <td class="dvv-row-actions">
                <button title="Edit activity" @click.stop="openActivityEdit(a)">
                  <i class="pi pi-pencil"></i>
                </button>
                <button title="Delete activity" @click.stop="openActivityDelete(a)">
                  <i class="pi pi-trash"></i>
                </button>
              </td>
            </tr>
          </tbody>
        </table>

        <div v-if="bottomTab === 'clog'">
          <div class="osv-clog-bar">
            <div class="osv-clog-fld">
              <span>From</span>
              <input type="date" v-model="clog.from" />
            </div>
            <div class="osv-clog-fld">
              <span>To</span>
              <input type="date" v-model="clog.to" />
            </div>
            <div class="osv-clog-fld">
              <span>Action</span>
              <Select v-model="clog.action" :options="clogActionOptions"
                optionLabel="label" optionValue="value" class="osv-sel" />
            </div>
            <Button icon="pi pi-refresh" label="Refresh" size="small"
              :loading="clog.loading" @click="loadChangeLog" />
            <span class="osv-clog-count">{{ clog.count }} rows</span>
          </div>

          <table class="dvv-table">
            <thead>
              <tr>
                <th style="width:160px">When</th>
                <th style="width:95px">Action</th>
                <th style="width:85px">Entry</th>
                <th style="width:135px">JC</th>
                <th style="width:125px">Machine</th>
                <th style="width:155px">Field</th>
                <th class="dvv-th-left">Change</th>
                <th style="width:145px">By</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!clog.rows.length">
                <td colspan="8" class="dvv-empty">
                  <i class="pi pi-history"></i>
                  <strong>No changes in this range</strong>
                  <span>Widen the dates or clear the action filter.</span>
                </td>
              </tr>
              <tr v-for="(r, i) in clog.rows" :key="i">
                <td>{{ r.changed_at }}</td>
                <td>
                  <span class="osv-chip" :class="r.action === 'delete' ? 'del' : 'upd'">
                    {{ r.action }}
                  </span>
                </td>
                <td>#{{ r.oee_entry_id }}</td>
                <td>{{ r.job_card_no || '-' }}</td>
                <td>{{ r.machine_no || '-' }}</td>
                <td>{{ r.field_name || '-' }}</td>
                <td class="dvv-cell-left">
                  <span v-if="r.action === 'delete'" class="osv-clog-del">Entry deleted</span>
                  <span v-else>
                    <span class="osv-clog-old">{{ clogVal(r.old_value) }}</span>
                    <i class="pi pi-arrow-right osv-clog-arrow"></i>
                    <span class="osv-clog-new">{{ clogVal(r.new_value) }}</span>
                  </span>
                  <div v-if="r.reason" class="osv-clog-reason">{{ r.reason }}</div>
                </td>
                <td>{{ r.changed_by_name || '-' }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <table v-if="bottomTab === 'tool'" class="dvv-table">
          <thead>
            <tr>
              <th style="width:110px">Date</th>
              <th style="width:80px">Shift</th>
              <th style="width:140px">JC No.</th>
              <th class="dvv-th-left" style="width:240px">Item</th>
              <th style="width:180px">Machine</th>
              <th style="width:220px">Operator</th>
              <th style="width:120px">Position</th>
              <th style="width:150px">UID</th>
              <th class="dvv-th-left" style="width:200px">Tool</th>
              <th style="width:100px">Life</th>
              <th class="dvv-th-left">Remark</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!toolEntries.length">
              <td colspan="11" class="dvv-empty">
                <i class="pi pi-search"></i>
                <strong>No tool entries</strong>
                <span>No tools were logged in this period.</span>
              </td>
            </tr>
            <tr v-for="x in toolEntries" :key="x.tool_id">
              <td>{{ x.entry_date }}</td>
              <td>{{ x.shift_name }}</td>
              <td>{{ x.job_card_no }}</td>
              <td class="dvv-cell-left">{{ x.item_name || '-' }}</td>
              <td>{{ x.machine_no }} {{ x.machine_name }}</td>
              <td>{{ x.operator_name || '-' }}</td>
              <td>{{ x.position_code || x.position }}</td>
              <td>{{ x.uid || '-' }}</td>
              <td class="dvv-cell-left">{{ x.tool_name || '-' }}</td>
              <td class="dvv-cell-center">{{ x.tool_life === null ? '-' : num(x.tool_life, 1) }}</td>
              <td class="dvv-cell-left">{{ x.remark || '-' }}</td>
            </tr>
          </tbody>
        </table>

      </div>
    </section>

    <div v-if="aedit.open" class="osv-scrim" @click="closeActivityEdit"></div>
    <aside v-if="aedit.open" class="osv-drawer" @click.stop>
      <header class="osv-drawer-head">
        <div>
          <strong>Edit activity #{{ aedit.entryId }}</strong>
          <span>{{ aedit.type }} &middot; {{ aedit.title }}</span>
        </div>
        <button type="button" @click="closeActivityEdit"><i class="pi pi-times"></i></button>
      </header>

      <div v-if="!aedit.loading && aedit.type === 'MACHINE_LOSS'" class="osv-live">
        <div class="osv-live-cell">
          <span>Duration</span>
          <strong>{{ pct1(aeditDuration) }} min</strong>
        </div>
        <div class="osv-live-cell">
          <span>A1-A27 Total</span>
          <strong :class="aeditMismatch ? 'bad' : 'ok'">{{ pct1(aeditLossTotal) }} min</strong>
        </div>
      </div>

      <div class="osv-drawer-body">
        <p v-if="aedit.loading" class="osv-none">Loading activity...</p>

        <template v-else>
          <p v-if="aedit.error" class="osv-err">{{ aedit.error }}</p>

          <div class="osv-sec">Identity</div>
          <div class="osv-form">
            <div class="osv-fld"><span>Entry Date</span>
              <input type="date" v-model="aedit.form.entry_date" />
            </div>
            <div class="osv-fld"><span>Shift</span>
              <Select v-model="aedit.form.shift_name" :options="shiftOptions"
                optionLabel="label" optionValue="value" placeholder="Select shift" class="osv-sel" />
            </div>
            <div class="osv-fld"><span>Zone</span>
              <Select v-model="aedit.form.zone" :options="zoneOptions"
                optionLabel="label" optionValue="value" placeholder="Select zone" showClear class="osv-sel" />
            </div>
            <div class="osv-fld"><span>Machine</span>
              <Select v-model="aedit.form.machine_id" :options="machineOptions"
                optionLabel="label" optionValue="value" placeholder="Select machine" filter showClear class="osv-sel" />
            </div>
            <div class="osv-fld wide"><span>Operator</span>
              <Select v-model="aedit.form.operator_master_id" :options="operatorOptions"
                optionLabel="label" optionValue="value" placeholder="Select operator" filter showClear class="osv-sel" />
            </div>
            <div class="osv-fld wide">
              <span>Your operator code, required when an operator edits</span>
              <Select v-model="aedit.form.editor_operator" :options="editorOperatorOptions"
                optionLabel="label" optionValue="value" placeholder="Select your code" filter showClear class="osv-sel" />
            </div>
          </div>

          <div class="osv-sec">Timing</div>
          <div class="osv-form">
            <div class="osv-fld"><span>Start Time</span>
              <input type="text" inputmode="numeric" placeholder="HH:MM:SS" v-hms v-model="aedit.form.start_time" />
            </div>
            <div class="osv-fld"><span>End Time</span>
              <input type="text" inputmode="numeric" placeholder="HH:MM:SS" v-hms v-model="aedit.form.end_time" />
            </div>
          </div>

          <div v-if="aedit.type === 'MACHINE_LOSS'" class="osv-sec">
            Losses
            <span>{{ pct1(aeditLossTotal) }} min total</span>
          </div>
          <div v-if="aedit.type === 'MACHINE_LOSS'" class="osv-loss-grid">
            <div class="osv-fld-loss" v-for="(l, i) in aedit.losses" :key="l.loss_code">
              <span><strong>{{ l.loss_code }}</strong> {{ l.loss_name }}</span>
              <input type="text" inputmode="decimal" placeholder="0"
                v-model="aedit.losses[i].loss_minutes" />
            </div>
          </div>

          <div class="osv-sec">Remarks</div>
          <textarea class="osv-remark-input" rows="3" v-model="aedit.form.remarks"></textarea>
        </template>
      </div>

      <div class="osv-modal-actions">
        <Button label="Cancel" severity="secondary" outlined size="small" @click="closeActivityEdit" />
        <Button label="Save Changes" size="small" :loading="aedit.saving"
          :disabled="aedit.loading" @click="saveActivityEdit" />
      </div>
    </aside>

    <div v-if="del.open" class="osv-scrim" @click="closeDelete"></div>
    <div v-if="del.open" class="osv-modal" @click.stop>
      <header class="osv-drawer-head">
        <div>
          <strong>Delete entry</strong>
          <span>{{ del.row.job_card_no }} &middot; {{ del.row.entry_date }}</span>
        </div>
        <button type="button" @click="closeDelete"><i class="pi pi-times"></i></button>
      </header>

      <div class="osv-modal-body">
        <p>
          This marks the entry as deleted and removes it from every OEE figure.
          Give a reason, it is stored on the audit trail.
        </p>
        <input
          v-model="del.reason"
          type="text"
          placeholder="Reason for deleting"
          @keyup.enter="confirmDelete"
        />
        <p v-if="del.error" class="osv-err">{{ del.error }}</p>
      </div>

      <div class="osv-modal-actions">
        <Button
          label="Cancel"
          severity="secondary"
          outlined
          size="small"
          @click="closeDelete"
        />
        <Button
          label="Delete"
          severity="danger"
          size="small"
          :loading="del.busy"
          @click="confirmDelete"
        />
      </div>
    </div>

  </div>
</template>