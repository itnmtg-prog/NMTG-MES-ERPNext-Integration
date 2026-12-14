<script setup>
import { computed, nextTick, ref, watch } from "vue";
import Button from "primevue/button";
import Drawer from "primevue/drawer";
import FileUpload from "primevue/fileupload";
import InputText from "primevue/inputtext";
import ProgressBar from "primevue/progressbar";
import Select from "primevue/select";
import Textarea from "primevue/textarea";
import NMTGStandardTable from "../../shared/NMTGStandardTable.vue";
import company from "../../../config/jobwork_company.json";
import cuttingPrintStyles from "../../../static/css/cutting_plan_print.css?raw";
import nmtgLogo from "../../../static/img/nmtg_logo.svg?raw";

const api = "/ppc/job-work";
const mib = 1024 * 1024;
const decimalPattern = /^([0-9]{1,12}|[0-9]{1,3}(?:,[0-9]{3}){1,3})(?:\.([0-9]{1,6}))?$/;
const qtyScale = 3;
const weightScale = 6;
const totalWeightScale = qtyScale + weightScale;
const headerFields = [
    ["party_name", "Party name", 200],
    ["party_address", "Address", 1000],
    ["challan_no", "Original challan number", 64],
    ["date", "Date", 10],
    ["processing_type", "Processing type", 200],
];
const headerFieldRows = [headerFields.slice(0, 2), headerFields.slice(2)];
const forgingOnly = new Set(["forging_size", "hrc"]);
const numericColumns = new Set(["qty", "weight_per_pc", "total_weight"]);
const columns = [
    ["mtc_no", "NMTG MTC No.", 145],
    ["model_size", "Model Size", 220],
    ["part", "Part", 140],
    ["material", "Material", 170],
    ["forging_size", "Forging Size", 190],
    ["hrc", "HRC", 100],
    ["qty", "Qty", 90],
    ["weight_per_pc", "Weight / Pc (kg)", 145],
    ["total_weight", "Total Weight (kg)", 155],
    ["jobcard_no", "Jobcard No.", 155],
].map(([key, label, width]) => ({
    key, label, width, minWidth: Math.min(width, 100),
    align: numericColumns.has(key) ? "right" : "left", sortable: true, filterable: true,
    pinRight: key === "jobcard_no", hideable: key !== "jobcard_no",
}));
const optionalFields = ["material", "forging_size", "hrc", "weight_per_pc"];

const visible = ref(false);
const drafts = ref([]);
const selectedId = ref("");
const busy = ref(false);
const exporting = ref(false);
const uploadControl = ref(null);
const selectedFiles = ref([]);
const uploadProgress = ref(null);
const uploadMessages = ref([]);
let nextRowId = 0;

const active = computed(() => drafts.value.find(item => item.fingerprint === selectedId.value));
const isForging = computed(() => active.value?.header.processing_type
    .split(",").some(part => part.trim().toLowerCase() === "forging") ?? false);
const availableColumns = computed(() => isForging.value ? columns : columns.filter(col => !forgingOnly.has(col.key)));
const challanOptions = computed(() => drafts.value.map(draft => ({
    value: draft.fingerprint,
    label: [draft.filename, draft.header.challan_no].filter(Boolean).join(" · "),
})));
const partyKey = name => name.trim().replace(/\s+/g, " ").toLowerCase();
const focusedCell = ref(null);
watch(active, () => { focusedCell.value = null; });

function focusCell(row, key) {
    focusedCell.value = { id: row.id, key, value: row[key] };
}

const tableRows = computed(() => (active.value?.rows || []).map(row => {
    const values = { ...row };
    // Keep the active editor mounted under sorting or filtering until blur.
    if (focusedCell.value?.id === row.id) {
        values[focusedCell.value.key] = focusedCell.value.value;
    }
    const weight = rowWeight(values);
    values.total_weight = weight === null ? "" : Number(formatAmount(weight, totalWeightScale));
    for (const [key, scale] of [["qty", qtyScale], ["weight_per_pc", weightScale]]) {
        const amount = scaledAmount(values[key], scale);
        if (amount !== null) values[key] = Number(formatAmount(amount, scale));
    }
    return { ...values, source: row };
}));

function sameChallan(first, second) {
    return Boolean(first.party_name.trim() && first.challan_no.trim() && first.date)
        && partyKey(first.party_name) === partyKey(second.party_name)
        && first.challan_no.trim().toUpperCase() === second.challan_no.trim().toUpperCase()
        && first.date === second.date;
}

function reportText(value) {
    const text = (value ?? "").trim();
    return /^(missing|null|undefined)$/i.test(text) ? "" : text;
}

function addressLine(value) {
    const lines = value.split(/\r\n?|\n/).map(line => line.trim()).filter(Boolean);
    return lines.reduce((address, line) => address ? address + (/[,;]$/.test(address) ? " " : ", ") + line : line, "");
}

function editAddress(value) {
    const draft = active.value;
    draft.header.party_address = value === addressLine(draft.originalPartyAddress) ? draft.originalPartyAddress : value;
}

function pasteAddress(event) {
    const pasted = event.clipboardData?.getData("text") ?? "";
    if (!/[\r\n]/.test(pasted)) return;

    event.preventDefault();
    const input = event.target;
    const start = input.selectionStart;
    const end = input.selectionEnd;
    const line = addressLine(pasted);
    if (start === 0 && end === input.value.length) {
        active.value.header.party_address = pasted;
    } else {
        editAddress(input.value.slice(0, start) + line + input.value.slice(end));
    }
    nextTick(() => input.setSelectionRange(start + line.length, start + line.length));
}

function scaledAmount(input, scale) {
    const match = decimalPattern.exec(reportText(input));
    if (!match) return null;
    const fraction = match[2] ?? "";
    if (fraction.length > scale) return null;
    return BigInt(match[1].replaceAll(",", "") + fraction.padEnd(scale, "0"));
}

function formatAmount(amount, scale) {
    if (amount === null) return "";
    const digits = String(amount).padStart(scale + 1, "0");
    const fraction = digits.slice(-scale).replace(/0+$/, "");
    return digits.slice(0, -scale) + (fraction ? "." + fraction : "");
}

function rowWeight(row) {
    const qty = scaledAmount(row.qty, qtyScale);
    const piece = scaledAmount(row.weight_per_pc, weightScale);
    return qty === null || piece === null ? null : qty * piece;
}

const total = computed(() => (active.value?.rows || []).reduce((sum, row) => {
    const qty = scaledAmount(row.qty, qtyScale);
    return qty === null ? sum : (sum ?? 0n) + qty;
}, null));
const weightSummary = computed(() => {
    const rows = active.value?.rows || [];
    const weights = rows.map(rowWeight).filter(weight => weight !== null);
    return {
        label: weights.length === rows.length ? "Total weight" : "Known-weight subtotal",
        value: weights.length ? formatAmount(weights.reduce((sum, weight) => sum + weight, 0n), totalWeightScale) : "",
    };
});
const missingOptional = computed(() => optionalFields.filter(key => isForging.value || !forgingOnly.has(key)).map(key => ({
    label: columns.find(col => col.key === key).label,
    count: (active.value?.rows || []).filter(row => !reportText(row[key])).length,
})).filter(field => field.count));
const repeatedCards = computed(() => {
    if (!active.value) return [];
    const otherCards = new Set(drafts.value.filter(draft => draft !== active.value)
        .flatMap(draft => draft.rows.map(row => reportText(row.jobcard_no))));
    return [...new Set(active.value.rows.filter(row => {
        const key = reportText(row.jobcard_no);
        return key && otherCards.has(key);
    }).map(row => row.jobcard_no.trim()))];
});

function notify(message, type) {
    window.ERP.toast(message, type);
}

async function responseFrom(path, options) {
    const response = await fetch(api + path, options);
    if (!response.ok) {
        const data = await response.json().catch(() => null);
        throw new Error(data?.error || "The Job Work Challan request failed.");
    }
    return response;
}

function uploadBatch(form, onUploaded) {
    return new Promise((resolve, reject) => {
        const request = new XMLHttpRequest();
        request.open("POST", api + "/extract");
        request.responseType = "json";
        request.upload.onprogress = event => {
            if (event.lengthComputable) uploadProgress.value = Math.round(100 * event.loaded / event.total);
        };
        request.upload.onload = () => {
            uploadProgress.value = 100;
            onUploaded();
        };
        request.onload = () => {
            if (request.status >= 200 && request.status < 300 && Array.isArray(request.response?.results)) {
                resolve(request.response);
            } else {
                reject(new Error(request.response?.error || "The PDF upload failed."));
            }
        };
        request.onerror = () => reject(new Error("The PDF upload failed."));
        request.send(form);
    });
}

async function upload({ originalEvent }) {
    // Keep the existing batch validation, including files rejected by the picker.
    const files = Array.from(originalEvent.dataTransfer?.files ?? originalEvent.target.files);
    uploadControl.value?.clear();
    if (busy.value || !files.length) return;
    selectedFiles.value = files.map(file => file.name);
    uploadMessages.value = [];
    if (files.length > 10 || files.reduce((sum, file) => sum + file.size, 0) > 40 * mib) {
        const message = "Select up to 10 PDFs with a combined size of 40 MiB or less.";
        uploadMessages.value = [message];
        notify(message, "error");
        return;
    }
    const form = new FormData();
    for (const file of files) {
        if (!/\.pdf$/i.test(file.name) || file.size > 10 * mib) {
            uploadMessages.value.push(file.name + ": select a PDF of 10 MiB or less.");
        } else {
            form.append("files", file);
        }
    }
    if (!form.has("files")) {
        notify(uploadMessages.value[0], "error");
        return;
    }
    busy.value = true;
    uploadProgress.value = null;
    let statusToast = window.ERP.toast("Uploading challan PDFs.", "info", { timeout: 0 });
    try {
        const { results } = await uploadBatch(form, () => {
            statusToast.close();
            statusToast = window.ERP.toast("Upload complete. Reading challan PDFs.", "info", { timeout: 0 });
        });
        let imported = 0;
        for (const result of results) {
            const draft = result.draft;
            if (result.error) {
                uploadMessages.value.push(result.filename + ": " + result.error);
            } else if (drafts.value.some(record => record.fingerprint === draft.fingerprint
                    || sameChallan(record.header, draft.header))) {
                uploadMessages.value.push(result.filename + ": duplicate challan skipped.");
            } else {
                draft.filename = result.filename;
                draft.originalPartyAddress = draft.header.party_address;
                draft.remark = "";
                for (const row of draft.rows) row.id = ++nextRowId;
                drafts.value.push(draft);
                if (!selectedId.value) selectedId.value = draft.fingerprint;
                imported++;
            }
        }
        if (imported) notify("Challan PDFs added to the preview: " + imported, "success");
        if (uploadMessages.value.length) {
            notify(uploadMessages.value.length === 1 ? uploadMessages.value[0] : "Review the PDF upload messages.", "warning");
        }
    } catch (error) {
        uploadMessages.value.push(error.message);
        notify(error.message, "error");
    } finally {
        statusToast.close();
        busy.value = false;
    }
}

function addRow() {
    if (active.value.rows.length >= 2500) return;
    const values = Object.fromEntries(columns.filter(col => col.key !== "total_weight").map(col => [col.key, ""]));
    active.value.rows.push({ ...values, id: ++nextRowId });
}

function removeRow(id) {
    const index = active.value.rows.findIndex(row => row.id === id);
    if (index !== -1) active.value.rows.splice(index, 1);
}

function removeDraft() {
    drafts.value = drafts.value.filter(draft => draft !== active.value);
    selectedId.value = drafts.value[0]?.fingerprint || "";
}

async function exportReport(format) {
    const draft = active.value;
    const header = Object.fromEntries(
        headerFields.map(([key]) => [key, reportText(draft.header[key])])
    );
    const remark = draft.remark.trim();
    const number = header.challan_no.replace(/[^a-z0-9_-]+/gi, "");
    const filename = number ? "Job Work Challan " + number : "Job Work Challan";
    try {
        if (format === "pdf" || format === "print") {
            const report = {
                title: "Job Work Challan",
                filename: filename + ".pdf",
                metadata: headerFields.filter(([key]) => key !== "date").map(([key, label]) => [label, header[key]]),
                headers: availableColumns.value.map(col => col.label),
                columnWidths: availableColumns.value.map(col => col.width),
                rows: draft.rows.map(row => availableColumns.value.map(({ key }) => {
                    if (key === "total_weight") return formatAmount(rowWeight(row), totalWeightScale);
                    const scale = key === "qty" ? qtyScale : key === "weight_per_pc" ? weightScale : 0;
                    const amount = scale ? scaledAmount(row[key], scale) : null;
                    return amount === null ? reportText(row[key]) : formatAmount(amount, scale);
                })),
            };
            const totalQty = formatAmount(total.value, qtyScale);
            window.ERP.export.printChallan({
                ...report,
                company,
                printStyles: cuttingPrintStyles,
                logo: "data:image/svg+xml;charset=utf-8," + encodeURIComponent(nmtgLogo),
                date: header.date,
                totalQty,
                weightSummary: weightSummary.value,
                remark,
                autoPrint: format === "print",
            });
            return;
        }
        exporting.value = true;
        const response = await responseFrom("/excel", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ header, rows: draft.rows, remark }),
        });
        const href = URL.createObjectURL(await response.blob());
        const link = Object.assign(document.createElement("a"), { href, download: filename + ".xlsx" });
        link.click();
        setTimeout(() => URL.revokeObjectURL(href), 1000);
        notify("Excel challan downloaded.", "success");
    } catch (error) {
        notify(error.message, "error");
    } finally {
        exporting.value = false;
    }
}
</script>

<template>
    <Button label="Job Work Challan" severity="secondary" outlined @click="visible = true" />
    <Drawer v-model:visible="visible" position="right" modal block-scroll :dismissable="false"
        header="Job Work Challan" aria-label="Job Work Challan" class="jobwork-drawer"
        @hide="focusedCell = null">
        <section class="jobwork-panel">
            <FileUpload ref="uploadControl" mode="advanced" custom-upload multiple accept=".pdf,application/pdf"
                choose-label="Upload Challan PDFs" choose-icon="pi pi-upload"
                :show-upload-button="false" :show-cancel-button="false" :disabled="busy" @select="upload">
                <template #content>
                    <div class="jobwork-upload">
                        <small>Up to 10 PDFs per upload, 10 MiB each and 40 MiB combined.</small>
                        <ul v-if="selectedFiles.length" class="jobwork-files" aria-label="Selected PDFs">
                            <li v-for="(name, index) in selectedFiles" :key="index">{{ name }}</li>
                        </ul>
                        <div v-if="busy" class="jobwork-upload-progress">
                            <ProgressBar :mode="uploadProgress === null ? 'indeterminate' : 'determinate'"
                                :value="uploadProgress ?? 0" :show-value="false" />
                            <small role="status">{{ uploadProgress === 100 ? 'Reading PDFs' : 'Uploading PDFs' }}
                                <template v-if="uploadProgress !== null && uploadProgress < 100">
                                    ({{ uploadProgress }}%)
                                </template>
                            </small>
                        </div>
                    </div>
                </template>
            </FileUpload>
            <ul v-if="uploadMessages.length" role="status" class="jobwork-messages">
                <li v-for="(message, index) in uploadMessages" :key="index">{{ message }}</li>
            </ul>

            <template v-if="active">
                <div class="jobwork-actions">
                    <div class="jobwork-field jobwork-selector">
                        <label id="jobwork-challan-label" for="jobwork-challan">Challan to Review</label>
                        <Select v-model="selectedId" input-id="jobwork-challan" aria-labelledby="jobwork-challan-label"
                            :options="challanOptions" option-label="label" option-value="value"
                            :filter="challanOptions.length > 1" reset-filter-on-hide
                            filter-placeholder="Search by filename or challan number"
                            :pt="{ overlay: { class: 'jobwork-select-overlay' } }" />
                    </div>
                    <Button label="Remove Draft" severity="secondary" text @click="removeDraft" />
                </div>

                <div class="jobwork-fields">
                    <div v-for="(fields, index) in headerFieldRows" :key="index" class="jobwork-fields-row">
                        <label v-for="[key, label, limit] in fields" :key="key" class="jobwork-field">
                            <span>{{ label }}</span>
                            <InputText v-if="key === 'party_address'" :model-value="addressLine(active.header[key])"
                                @update:model-value="editAddress" @paste="pasteAddress" />
                            <InputText v-else v-model="active.header[key]" :maxlength="limit"
                                :type="key === 'date' ? 'date' : 'text'" />
                        </label>
                    </div>
                </div>

                <ul v-if="active.warnings.length" class="jobwork-messages">
                    <li v-for="(message, index) in active.warnings" :key="index">{{ message }}</li>
                </ul>
                <p v-if="missingOptional.length">
                    Missing optional details per column —
                    {{ missingOptional.map(field => field.label + ' (' + field.count + ')').join(', ') }}
                </p>
                <p v-if="repeatedCards.length" role="status">
                    Job Cards also present in another uploaded challan — {{ repeatedCards.join(', ') }}
                </p>

                <NMTGStandardTable title="Job Card preview" class="jobwork-table" :columns="availableColumns" :rows="tableRows"
                    row-key="id" :preference-key="isForging ? 'ppc:job-work-challan:v2' : 'ppc:job-work-challan:standard:v1'"
                    client-side show-table-info>
                    <template #toolbar>
                        <Button label="Add row" size="small" severity="secondary" outlined
                            :disabled="active.rows.length >= 2500" @click="addRow" />
                    </template>
                    <template #cell-default="{ row, column }">
                        <span v-if="column.key === 'total_weight'">{{ formatAmount(rowWeight(row.source), totalWeightScale) }}</span>
                        <div v-else class="jobwork-cell" :class="{ 'jobwork-cell-number': numericColumns.has(column.key) }">
                            <InputText :model-value="row.source[column.key]" :aria-label="column.label"
                                @update:model-value="row.source[column.key] = $event"
                                @focus="focusCell(row.source, column.key)" @blur="focusedCell = null"
                                :title="row.source.item_code || undefined"
                                :inputmode="['qty', 'weight_per_pc'].includes(column.key) ? 'decimal' : undefined"
                                :maxlength="column.key === 'jobcard_no' ? 22 : 250" size="small" />
                            <Button v-if="column.key === 'jobcard_no'" label="×" text size="small"
                                severity="secondary" aria-label="Remove Job Card row" @click="removeRow(row.id)" />
                        </div>
                    </template>
                </NMTGStandardTable>

                <label class="jobwork-field">
                    <span>Challan Remark</span>
                    <Textarea v-model="active.remark" rows="2" auto-resize />
                </label>
            </template>
        </section>
        <template v-if="active" #footer>
            <div class="jobwork-actions jobwork-footer">
                <span>{{ active.rows.length }} Job Cards
                    <template v-if="total !== null"> · Total quantity {{ formatAmount(total, qtyScale) }}</template>
                    <template v-if="active.declared_qty"> · Printed quantity {{ active.declared_qty }}</template>
                    <template v-if="weightSummary.value"> · {{ weightSummary.label }} {{ weightSummary.value }} kg</template>
                </span>
                <Button label="Export Excel" :disabled="exporting"
                    :loading="exporting" @click="exportReport('excel')" />
                <Button label="Export PDF" severity="secondary" outlined
                    @click="exportReport('pdf')" />
                <Button label="Print Challan" @click="exportReport('print')" />
            </div>
        </template>
    </Drawer>
</template>

<style scoped>
.jobwork-panel { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.9rem; }
.jobwork-upload, .jobwork-upload-progress { display: grid; gap: 0.4rem; }
.jobwork-files { margin: 0; padding-inline-start: 1.1rem; overflow-wrap: anywhere; }
.jobwork-upload-progress :deep(.p-progressbar) { height: 0.4rem; }
.jobwork-panel :deep(.p-fileupload-content) { padding-block: 0.5rem; }
.jobwork-panel :deep(.p-fileupload-header) { padding-block: 0.5rem; }
.jobwork-panel p, .jobwork-messages { margin: 0; }
.jobwork-fields, .jobwork-fields-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    align-items: start;
    gap: 0.75rem 1rem;
}
.jobwork-fields-row > .jobwork-field { align-content: start; }
.jobwork-fields input { height: 40px; }
.jobwork-fields :deep(.erp-dp-field) {
    width: 100%;
    min-width: 0;
    height: 40px !important;
}

@media (min-width: 601px) {
    .jobwork-fields-row { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    .jobwork-fields-row:first-child { grid-template-columns: minmax(0, 7fr) minmax(0, 13fr); }
}

.jobwork-field { display: grid; gap: 0.3rem; min-width: 0; }
.jobwork-field > span, .jobwork-field > label { font-weight: 600; }
.jobwork-field :is(input, textarea) { width: 100%; min-width: 0; }
.jobwork-field textarea { overflow-wrap: anywhere; resize: none; }
.jobwork-selector { flex: 1 1 18rem; max-width: 32rem; }
.jobwork-selector :deep(.p-select) { width: 100%; min-width: 0; }
.jobwork-actions { display: flex; align-items: end; gap: 0.5rem; flex-wrap: wrap; }
.jobwork-cell { display: flex; align-items: center; }
.jobwork-cell input { width: 100%; min-width: 0; height: 34px; text-align: left; }
.jobwork-cell-number input { text-align: right; }
.jobwork-table { width: 100%; min-width: 0; }
.jobwork-table :deep(.erp-grid-scroll) {
    max-height: clamp(12rem, 45dvh, 32rem);
    scrollbar-width: auto;
    scrollbar-color: var(--dvv-muted) var(--dvv-surface-soft);
}
.jobwork-table :deep(.nmtg-scroll-arrow) { display: none; }
.jobwork-table :deep(.erp-grid th) { padding-inline-end: 10px; }
.jobwork-table :deep(.erp-grid-sort span) { white-space: normal; overflow-wrap: anywhere; }
@media (max-width: 600px) {
    .jobwork-table :deep(.erp-grid :is(th, td).nmtg-pinned-right) {
        position: relative !important;
        right: auto !important;
        z-index: auto !important;
        box-shadow: none !important;
    }
}
.jobwork-footer { align-items: center; }
.jobwork-footer span { margin-inline-end: auto; }
</style>


<style>
.p-drawer-right .jobwork-drawer {
    width: 75vw;
    max-width: 1150px;
    /* Keep the table's fixed filter panels positioned in the viewport. */
    transform: none;
    font-family: "IBM Plex Sans", sans-serif;
}
.jobwork-drawer > :is(.p-drawer-header, .p-drawer-footer) {
    flex: 0 0 auto;
    padding: 0.75rem 1rem;
    border-color: var(--p-drawer-border-color);
    border-style: solid;
}
.jobwork-drawer > .p-drawer-header { border-width: 0 0 1px; }
.jobwork-drawer > .p-drawer-footer { border-width: 1px 0 0; }
.jobwork-drawer > .p-drawer-content {
    flex: 1 1 0;
    min-height: 0;
    overflow: hidden auto;
    padding: 0.9rem 1rem;
}
.jobwork-select-overlay { font-family: "IBM Plex Sans", sans-serif; max-width: 95vw; }
.jobwork-select-overlay .p-select-option { white-space: normal; overflow-wrap: anywhere; }
@media (max-width: 768px) {
    .p-drawer-right .jobwork-drawer { width: 100vw; border-inline-start-width: 0; }
    .jobwork-drawer > .p-drawer-footer { padding-bottom: max(0.75rem, env(safe-area-inset-bottom)); }
}
</style>
