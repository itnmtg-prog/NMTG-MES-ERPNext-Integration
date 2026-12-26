<!-- JOBWORK_CHALLAN_LINES_PANEL_V1: read-only drill-down of one challan's lines -->
<script setup>
import { ref } from "vue";
import Button from "primevue/button";
import NMTGStandardTable from "../../shared/NMTGStandardTable.vue";
import { historyStore } from "./store.js";

const props = defineProps({
    selected: { type: Object, required: true },
    columns: { type: Array, default: () => [] },   // [[key, label], ...] holding values only
    lines: { type: Array, default: () => [] }
});

const open = ref(true);

const NUMERIC = new Set(["line_no", "rm_dia", "cut_size_mm", "forging_od", "forging_id",
                         "forging_tl", "qty", "weight_per_pc", "total_weight"]);
const WIDE = { model_size: 220, material: 160, challan_remark: 200, mtc_no: 160, child_code: 140 };

function plain(value) {
    return value === null || value === undefined ? "" : String(value);
}

const tableColumns = [["line_no", "Line"], ...props.columns].map(([key, label]) => ({
    key, label,
    width: key === "line_no" ? 80 : (WIDE[key] || 120),
    align: "center",
    sortable: true,
    filterable: true,
    hideable: key !== "line_no",
    format: plain
}));

// Numbers arrive as text from the page; sort/filter them as numbers.
const rows = props.lines.map((line, index) => {
    const row = { _row: index };
    for (const { key } of tableColumns) {
        const value = line[key];
        row[key] = NUMERIC.has(key) && value !== "" && value !== null && value !== undefined &&
            Number.isFinite(Number(value)) ? Number(value) : (value ?? "");
    }
    return row;
});

const heading = [props.selected.challan_no, props.selected.challan_date,
                 props.selected.party_name, props.selected.processing_type].join(" · ");

function exportExcel() {
    window.location.href = "/ppc/job-work/history/" + props.selected.id + "/excel";
}

// Close: hide the panel, drop ?challan= but keep the list's active tab.
function closeRecord() {
    open.value = false;
    historyStore.selectedId = 0;
    const query = historyStore.period || (() => {
        const q = new URLSearchParams(window.location.search);
        q.delete("challan");
        return q.toString();
    })();
    window.history.replaceState(window.history.state, "",
        window.location.pathname + (query ? "?" + query : ""));
}
</script>

<template>
    <div v-if="open" class="jwh-lines-card jwh-history erp-grid-scope">
        <div class="jwh-lines-head">
            <h2>Challan {{ heading }}</h2>
            <Button icon="pi pi-times"
                label="Close record"
                severity="secondary"
                outlined
                size="small"
                @click="closeRecord" />
        </div>

        <NMTGStandardTable
            :columns="tableColumns"
            :rows="rows"
            row-key="_row"
            :error="rows.length ? '' : 'This challan has no saved lines.'"
            :page-size="500"
            preference-key="jobwork-challan-history-lines"
            client-side
        >
            <template #toolbar>
                <Button icon="pi pi-file-excel"
                    label="Export Excel"
                    size="small"
                    :disabled="!rows.length"
                    title="Download this challan's lines (column filters are not applied)"
                    @click="exportExcel" />
            </template>
        </NMTGStandardTable>
    </div>
</template>

<style>
.jwh-lines-card { background: #fff; border: 1px solid #d6dee6; border-radius: 8px; padding: 12px; margin-bottom: 18px; }
html.jms-dark-theme .jwh-lines-card { background: var(--dvv-surface); border-color: var(--dvv-border); }
.jwh-lines-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
.jwh-lines-head h2 { margin: 0; font-size: 16px; }
</style>
