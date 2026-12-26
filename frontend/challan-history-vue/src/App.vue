<!-- JOBWORK_CHALLAN_HISTORY_VUE_V1: read-only; never writes -->
<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import Button from "primevue/button";
import NMTGStandardTable from "../../shared/NMTGStandardTable.vue";
import { historyStore } from "./store.js";

const props = defineProps({
    dataUrl: { type: String, required: true },
    excelUrl: { type: String, required: true },
    selectedId: { type: Number, default: 0 }
});

const rows = ref([]);
const loading = ref(true);
const error = ref("");

function plain(value) {
    return value === null || value === undefined ? "" : String(value);
}

// Rows arrive newest first (date, then id) from the server; that order
// is the table's default until a header sort is clicked.
const columns = [
    { key: "challan_no", label: "Challan No.", width: 130, align: "center",
      sortable: true, filterable: true, hideable: false },
    // Dates are DD-MM-YYYY text, which the shared table can only sort as
    // text (by day first), so the Date column is not sortable.
    { key: "challan_date", label: "Date", width: 110, align: "center",
      sortable: false, filterable: true },
    { key: "party_name", label: "Party", width: 220, align: "center",
      sortable: true, filterable: true },
    { key: "processing_type", label: "Processing Type", width: 140, align: "center",
      sortable: true, filterable: true },
    { key: "total_qty", label: "Total Qty", width: 110, align: "center",
      sortable: true, filterable: true, format: plain },
    { key: "total_weight", label: "Total Weight (kg)", width: 140, align: "center",
      sortable: true, filterable: true, format: plain },
    { key: "created_by_name", label: "Created By", width: 140, align: "center",
      sortable: true, filterable: true },
    { key: "print", label: "Print", width: 100, align: "center",
      sortable: false, filterable: false, searchable: false, hideable: false }
];

// JOBWORK_CHALLAN_LINES_PANEL_V1: highlight follows the shared store so
// "Close record" in the lines panel clears it.
historyStore.selectedId = props.selectedId;

function rowClass(row) {
    return historyStore.selectedId && row.id === historyStore.selectedId ? "jwh-selected" : "";
}

// JOBWORK_CHALLAN_HISTORY_TABS_V1
// Date tabs filter on challan_date on the SERVER (before the 500 row cap).
// Changing tab only swaps the rows; the table component keeps its column
// filters, sort and layout because it is never re-created.
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const tabs = [
    { key: "today", label: "Today" },
    { key: "yesterday", label: "Yesterday" },
    { key: "this_month", label: "This Month" },
    { key: "last_month", label: "Last Month" },
    { key: "custom_month", label: "Custom Month" }
];
const activeTab = ref("today");
const range = ref({ from: "", to: "" });
const customMonth = ref(null);          // { year, month } once picked
const picker = ref(null);               // { year, top, left } while open
const tabStrip = ref(null);
let requestSeq = 0;

function iso(d) {
    return d.getFullYear() + "-" +
        String(d.getMonth() + 1).padStart(2, "0") + "-" +
        String(d.getDate()).padStart(2, "0");
}

function monthRange(year, month) {
    return { from: iso(new Date(year, month, 1)), to: iso(new Date(year, month + 1, 0)) };
}

function tabRange(key) {
    const now = new Date();
    if (key === "today") return { from: iso(now), to: iso(now) };
    if (key === "yesterday") {
        const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
        return { from: iso(d), to: iso(d) };
    }
    if (key === "last_month") return monthRange(now.getFullYear(), now.getMonth() - 1);
    return monthRange(now.getFullYear(), now.getMonth());
}

function tabLabel(tab) {
    if (tab.key === "custom_month" && customMonth.value)
        return tab.label + " · " + MONTHS[customMonth.value.month] + " " + customMonth.value.year;
    return tab.label;
}

function rangeQuery() {
    return new URLSearchParams({ from_date: range.value.from, to_date: range.value.to }).toString();
}

async function load() {
    const seq = ++requestSeq;
    historyStore.period = tabQuery();
    loading.value = true;
    error.value = "";
    try {
        const response = await fetch(props.dataUrl + "?" + rangeQuery(), {
            credentials: "same-origin",
            cache: "no-store",
            headers: { Accept: "application/json" }
        });
        const body = await response.json().catch(() => ({}));
        if (!response.ok || body.success === false)
            throw new Error(body.error || "Could not load challans (" + response.status + ")");
        if (seq === requestSeq) rows.value = Array.isArray(body.rows) ? body.rows : [];
    } catch (e) {
        if (seq === requestSeq) {
            rows.value = [];
            error.value = e.message || "Could not load challans";
        }
    } finally {
        if (seq === requestSeq) loading.value = false;
    }
}

function selectTab(key, event) {
    if (key === "custom_month") {
        openPicker(event);
        return;
    }
    picker.value = null;
    activeTab.value = key;
    range.value = tabRange(key);
    load();
}

function openPicker(event) {
    if (picker.value) {
        picker.value = null;
        return;
    }
    const rect = event.currentTarget.getBoundingClientRect();
    const host = tabStrip.value.getBoundingClientRect();
    picker.value = {
        year: customMonth.value ? customMonth.value.year : new Date().getFullYear(),
        top: rect.bottom - host.top + 8,
        left: Math.max(0, Math.min(rect.left - host.left, host.width - 270))
    };
}

function pickMonth(month) {
    const year = picker.value.year;
    customMonth.value = { year, month };
    activeTab.value = "custom_month";
    range.value = monthRange(year, month);
    picker.value = null;
    load();
}

function pickThisMonth() {
    picker.value.year = new Date().getFullYear();
    pickMonth(new Date().getMonth());
}

function isPicked(month) {
    return !!customMonth.value && customMonth.value.year === picker.value.year &&
        customMonth.value.month === month;
}

function isCurrent(month) {
    const now = new Date();
    return now.getFullYear() === picker.value.year && now.getMonth() === month;
}

function closePickerOutside(event) {
    if (!picker.value) return;
    const pop = document.getElementById("jwh-month-picker");
    const tab = tabStrip.value && tabStrip.value.querySelector('[data-tab="custom_month"]');
    if ((pop && pop.contains(event.target)) || (tab && tab.contains(event.target))) return;
    picker.value = null;
}

function closePickerEsc(event) {
    if (event.key === "Escape") picker.value = null;
}

// Keep the period when drilling into a challan: ?challan=ID&tab=KEY[&month=YYYY-MM]
function tabQuery() {
    const q = new URLSearchParams({ tab: activeTab.value });
    if (activeTab.value === "custom_month" && customMonth.value)
        q.set("month", customMonth.value.year + "-" + String(customMonth.value.month + 1).padStart(2, "0"));
    return q.toString();
}

function challanHref(row) {
    return "?challan=" + row.id + "&" + tabQuery();
}

function restoreTabFromUrl() {
    const q = new URLSearchParams(window.location.search);
    const key = q.get("tab");
    const month = /^(\d{4})-(\d{2})$/.exec(q.get("month") || "");
    if (key === "custom_month" && month && +month[2] >= 1 && +month[2] <= 12) {
        customMonth.value = { year: +month[1], month: +month[2] - 1 };
        activeTab.value = "custom_month";
        range.value = monthRange(customMonth.value.year, customMonth.value.month);
        return;
    }
    if (tabs.some(t => t.key === key && key !== "custom_month")) activeTab.value = key;
    range.value = tabRange(activeTab.value);
}

const emptyMessage = computed(() =>
    "No challans saved in this period. A challan is saved when its Excel is exported.");

// JOBWORK_CHALLAN_HISTORY_EXCEL_V1: server builds the workbook for the
// active period (same rows the table loaded, before column filters).
function exportExcel() {
    window.location.href = props.excelUrl + "?" + rangeQuery();
}

onMounted(() => {
    document.addEventListener("mousedown", closePickerOutside, true);
    document.addEventListener("keydown", closePickerEsc);
    restoreTabFromUrl();
    load();
});

onBeforeUnmount(() => {
    document.removeEventListener("mousedown", closePickerOutside, true);
    document.removeEventListener("keydown", closePickerEsc);
});
</script>

<template>
  <div class="jwh-history erp-grid-scope">
    <!-- Tab strip: same look as the OEE Summary page's .dvv-tabs -->
    <div ref="tabStrip" class="dvv-tabs jwh-tabs" role="tablist">
        <button v-for="tab in tabs"
            :key="tab.key"
            type="button"
            role="tab"
            :data-tab="tab.key"
            :aria-selected="activeTab === tab.key"
            :class="{ active: activeTab === tab.key }"
            @click="selectTab(tab.key, $event)">{{ tabLabel(tab) }}</button>

        <div v-if="picker" id="jwh-month-picker" class="jwh-month-picker"
            :style="{ top: picker.top + 'px', left: picker.left + 'px' }">
            <div class="jwh-mp-head">
                <button type="button" class="jwh-mp-nav" aria-label="Previous year"
                    @click="picker.year--"><i class="pi pi-angle-left" /></button>
                <span class="jwh-mp-year">{{ picker.year }}</span>
                <button type="button" class="jwh-mp-nav" aria-label="Next year"
                    @click="picker.year++"><i class="pi pi-angle-right" /></button>
            </div>
            <div class="jwh-mp-grid">
                <button v-for="(name, m) in MONTHS" :key="name" type="button"
                    class="jwh-mp-month"
                    :class="{ sel: isPicked(m), cur: isCurrent(m) }"
                    @click="pickMonth(m)">{{ name }}</button>
            </div>
            <div class="jwh-mp-foot">
                <button type="button" class="jwh-mp-link" @click="picker = null">Cancel</button>
                <button type="button" class="jwh-mp-link" @click="pickThisMonth">This month</button>
            </div>
        </div>
    </div>

    <NMTGStandardTable
        :columns="columns"
        :rows="rows"
        row-key="id"
        :row-class="rowClass"
        :loading="loading"
        :error="error || (!loading && !rows.length ? emptyMessage : '')"
        :page-size="500"
        preference-key="jobwork-challan-history"
        client-side
    >
        <template #toolbar>
            <Button icon="pi pi-file-excel"
                label="Export Excel"
                size="small"
                :disabled="loading"
                title="Download every challan in the selected period (column filters are not applied)"
                @click="exportExcel" />
        </template>

        <template #cell-challan_no="{ row }">
            <a :href="challanHref(row)">{{ row.challan_no }}</a>
        </template>

        <template #cell-print="{ row }">
            <a class="jwh-print"
               :href="'/ppc/job-work/history/' + row.id + '/print'"
               target="_blank" rel="noopener"
               title="Reprint this challan"><i class="fa fa-print" aria-hidden="true"></i>Print</a>
        </template>
    </NMTGStandardTable>
  </div>
</template>

<style>
/* JOBWORK_CHALLAN_HISTORY_TABS_V1 - values copied from the OEE Summary .dvv-tabs */
.jwh-history .jwh-tabs { position: relative; display: flex; align-items: center; gap: 3px; margin-bottom: 11px; border-bottom: 1px solid var(--dvv-border); }
.jwh-history .jwh-tabs > button { position: relative; display: flex; align-items: center; gap: 7px; padding: 11px 15px; border: 0; background: transparent; color: var(--dvv-text-2); font-family: inherit; font-size: 16px; font-weight: 500; cursor: pointer; }
.jwh-history .jwh-tabs > button:after { content: ""; position: absolute; right: 10px; bottom: -1px; left: 10px; height: 2px; border-radius: 2px 2px 0 0; background: transparent; }
.jwh-history .jwh-tabs > button:hover { color: var(--dvv-text); }
.jwh-history .jwh-tabs > button.active { color: var(--dvv-blue); font-weight: 600; }
.jwh-history .jwh-tabs > button.active:after { background: var(--dvv-blue); }

/* Custom Month picker - same layout as the OEE Summary month popover */
.jwh-month-picker { position: absolute; z-index: 9999; width: 258px; box-sizing: border-box; background: var(--dvv-surface); border: 1px solid var(--dvv-border); border-radius: 10px; box-shadow: 0 12px 32px rgba(15,23,42,.16); padding: 12px; }
.jwh-mp-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.jwh-mp-year { font-weight: 600; font-size: 14px; color: var(--dvv-text); }
.jwh-mp-nav { border: none; background: transparent; cursor: pointer; color: var(--dvv-text-2); font-size: 17px; line-height: 1; padding: 4px 10px; border-radius: 7px; }
.jwh-mp-nav:hover, .jwh-mp-month:hover { background: var(--dvv-surface-hover); }
.jwh-mp-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 7px; }
.jwh-mp-month { padding: 10px 0; border: 0; background: transparent; text-align: center; font-family: inherit; font-size: 13px; color: var(--dvv-text-2); border-radius: 7px; cursor: pointer; }
.jwh-mp-month.sel, .jwh-mp-month.sel:hover { background: #2563eb; color: #fff; }
.jwh-mp-month.cur { box-shadow: inset 0 0 0 1px #93c5fd; }
.jwh-mp-foot { display: flex; justify-content: space-between; margin-top: 10px; padding-top: 9px; border-top: 1px solid var(--dvv-border); }
.jwh-mp-link { border: none; background: transparent; color: #2563eb; font-family: inherit; font-size: 12px; cursor: pointer; padding: 2px 4px; }
.jwh-mp-link:hover { text-decoration: underline; }

/* JOBWORK_CHALLAN_HISTORY_CENTER_V1 - centre every header and cell */
.jwh-history .erp-grid th .erp-grid-th { justify-content: center; }
.jwh-history .erp-grid th .erp-grid-sort { flex: 0 1 auto !important; justify-content: center; }
.jwh-history .erp-grid th .erp-grid-th > span { flex: 0 1 auto !important; text-align: center; }
.jwh-history .erp-grid td { text-align: center !important; }
.jwh-history .erp-grid td .erp-grid-ellipsis { text-align: center; }
</style>
