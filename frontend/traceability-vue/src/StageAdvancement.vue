<script setup>
import { computed, ref } from "vue";
import Button from "primevue/button";
import Dialog from "primevue/dialog";
import Message from "primevue/message";

const props = defineProps({
    jobCardNo: String,
    item: Object,
    stageRoute: Object,
    splitRoutes: Array,
    changedBy: String
});
const emit = defineEmits(["refresh"]);

const normalize = value => String(value ?? "").trim().toLowerCase();
const plannedQty = computed(() => Number(props.item.job_card_qty || props.item.so_qty || 0));

const visible = ref(false);
const saving = ref(false);
const reviewing = ref(false);
const uncertain = ref(false);
const formError = ref("");
const route = ref(null);
const quantity = ref("");
const remark = ref("");
const rmReason = ref("");
const sendToVendor = ref(false);
const vendor = ref("");
const vendors = ref([]);
const leadDays = ref("");
const gateBlocked = ref(false);
const overrideReason = ref("");
const requestId = ref("");

function selectRoute(selection) {
    route.value = selection;
    quantity.value = selection.split ? "" : Number(props.item.actual_qty) || plannedQty.value || "";
    leadDays.value = selection.leadDays || "";
    rmReason.value = "";
    requestId.value = "";
}

function open() {
    selectRoute(props.stageRoute);
    reviewing.value = false;
    uncertain.value = false;
    formError.value = "";
    gateBlocked.value = false;
    overrideReason.value = "";
    remark.value = "";
    sendToVendor.value = false;
    vendor.value = "";
    visible.value = true;
}

defineExpose({ open });

async function loadVendors() {
    if (!sendToVendor.value || vendors.value.length) return;
    try {
        const response = await fetch("/api/subcontractors", { credentials: "same-origin" });
        const result = await response.json();
        if (result.success) vendors.value = result.subcontractors || [];
    } catch {
        // A vendor name can also be entered directly.
    }
}

function showError(message) {
    formError.value = message;
    window.ERP?.toast(message, "error");
}

function review() {
    formError.value = "";
    if (sendToVendor.value) {
        if (!vendor.value.trim() || !Number.isSafeInteger(Number(leadDays.value)) || Number(leadDays.value) < 1) {
            showError("Enter a subcontractor and positive whole lead days.");
            return;
        }
    } else if (!route.value.subcontract) {
        const raw = String(quantity.value).trim();
        const amount = Number(raw);
        const maximum = route.value.split ? route.value.qty : plannedQty.value;
        const invalidAmount = raw && (!/^\d+$/.test(raw) || !Number.isSafeInteger(amount) || amount > maximum);
        if (invalidAmount || (route.value.split && amount < 1)) {
            showError(`Enter a whole quantity between ${route.value.split ? 1 : 0} and ${maximum}.`);
            return;
        }
        if (!route.value.split && amount > 0 && amount < maximum) {
            showError("Partial Qty requires an eligible source route. No stage movement was sent.");
            return;
        }
    }
    if (route.value.split && !requestId.value) {
        const random = crypto.getRandomValues(new Uint32Array(1))[0] % 100000;
        requestId.value = String(BigInt(Date.now()) * 100000n + BigInt(random));
    }
    reviewing.value = true;
}

function movement() {
    const { from, to, split, subcontract } = route.value;
    if (sendToVendor.value) {
        return ["/api/wip/subcontract", { process: to, vendor_name: vendor.value.trim(),
            lead_days: Number(leadDays.value), stage_remark: remark.value.trim() }];
    }
    if (subcontract) return ["/api/wip/subcontract_complete", { process: from }];
    return ["/api/wip/update", {
        new_stage: to,
        actual_qty: String(quantity.value).trim() || null,
        rejected_qty: 0,
        rework_qty: 0,
        rework_remarks: "",
        stage_remark: remark.value.trim(),
        rm_hold_reason: normalize(to) === "raw material" ? rmReason.value || null : null,
        ...(split && { pq_sfg_partial: true, source_process: from, pq_request_id: requestId.value })
    }];
}

function reload() {
    visible.value = false;
    emit("refresh");
}

async function subcontractIsCurrent(process) {
    const response = await fetch(`/api/quality_check/fetch/${encodeURIComponent(props.jobCardNo)}`, {
        credentials: "same-origin",
        cache: "no-store"
    });
    const result = await response.json();
    if (!response.ok || result.success !== true) return false;
    const item = result.items?.find(row => props.item.id != null
        ? row.id === props.item.id : row.item_name === props.item.item_name);
    const source = item?.process_timeline?.find(row => normalize(row.process_name) === normalize(process));
    return normalize(item?.wip_status) === normalize(process) && Boolean(source?.is_subcontract) && !source.out_time;
}

async function save(override = false) {
    if (saving.value || uncertain.value || !reviewing.value) return;
    if (override && (!gateBlocked.value || !overrideReason.value.trim())) {
        showError("Enter a reason for the child Job Card override.");
        return;
    }
    if (!override && gateBlocked.value) return;

    const [endpoint, fields] = override
        ? ["/api/quality_check/child_c_gate/continue_anyway", { override_reason: overrideReason.value.trim() }]
        : movement();
    saving.value = true;
    formError.value = "";
    try {
        // The legacy subcontract completion request carries a process name, but no expected state.
        if (endpoint === "/api/wip/subcontract_complete" && !await subcontractIsCurrent(fields.process)) {
            uncertain.value = true;
            showError("This subcontract stage may have changed. Refresh the Job Card before continuing.");
            return;
        }
        const response = await fetch(endpoint, {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                job_card_no: props.jobCardNo,
                item_name: props.item.item_name,
                ...(!override && { changed_by: props.changedBy }),
                ...fields
            })
        });
        const result = await response.json();
        if (!response.ok || result.success !== true) {
            gateBlocked.value = override || (result.status === "CHILD_C_GATE_BLOCKED" && result.continue_anyway_allowed === true);
            showError(result.error || `Save failed (${response.status}).`);
            return;
        }
        window.ERP?.toast(result.message || (override ? "Child Job Card override saved." : "Stage saved."), "success");
        reload();
    } catch {
        uncertain.value = true;
        showError("The save could not be confirmed. Refresh the Job Card to check its saved state before trying again.");
    } finally {
        saving.value = false;
    }
}
</script>

<template>
    <section v-if="stageRoute" class="tr-drawer-section">
        <h3>Stage Advancement</h3>
        <div><span>Source stage</span><strong>{{ stageRoute.from }}</strong></div>
        <div><span>Next stage</span><strong>{{ stageRoute.to }}</strong></div>
        <div v-if="stageRoute.split"><span>Available quantity</span><strong>{{ stageRoute.qty }}</strong></div>
        <Button label="Advance Stage" @click="open" />
    </section>

    <Dialog v-model:visible="visible" modal header="Advance Stage" :closable="!saving && !uncertain"
        :close-on-escape="!saving && !uncertain" :dismissable-mask="false" class="tr-advance-dialog">
        <form v-if="route" @submit.prevent="reviewing ? save() : review()" novalidate>
            <p class="tr-advance-job"><strong>{{ jobCardNo }}</strong> · {{ item.item_name }}</p>
            <p><strong>{{ route.from }}</strong> → <strong>{{ route.to }}</strong></p>

            <template v-if="!reviewing">
                <label v-if="route.split && splitRoutes.length > 1">
                    Source route
                    <select :value="route.from" @change="selectRoute(splitRoutes.find(entry => entry.from === $event.target.value))">
                        <option v-for="entry in splitRoutes" :key="entry.from" :value="entry.from">
                            {{ entry.from }} → {{ entry.to }} ({{ entry.qty }} available)
                        </option>
                    </select>
                </label>
                <label v-if="!route.split && route.hasNext" class="tr-advance-toggle">
                    <input v-model="sendToVendor" type="checkbox" @change="loadVendors" />
                    Send next stage to subcontracting
                </label>
                <template v-if="sendToVendor">
                    <label>
                        Subcontractor
                        <input v-model="vendor" list="tr-stage-vendors" />
                        <datalist id="tr-stage-vendors">
                            <option v-for="entry in vendors" :key="entry.id" :value="entry.subcontractor_name" />
                        </datalist>
                    </label>
                    <label>Lead days<input v-model="leadDays" type="number" min="1" step="1" :readonly="route.leadDays > 0" /></label>
                </template>
                <label v-else-if="!route.subcontract">
                    {{ route.split ? `Quantity to advance (${route.qty} available)` : `Actual quantity (${plannedQty} planned)` }}
                    <input v-model="quantity" type="text" inputmode="numeric" />
                </label>
                <label v-if="!route.subcontract && !sendToVendor && normalize(route.to) === 'raw material'">
                    Raw material status
                    <select v-model="rmReason">
                        <option value="">Select if applicable</option>
                        <option value="testing">Testing</option>
                        <option value="shortage">Shortage</option>
                    </select>
                </label>
                <label v-if="!route.subcontract || sendToVendor">
                    Stage change remark (optional)
                    <textarea v-model="remark" rows="3" />
                </label>
            </template>

            <template v-else>
                <p v-if="sendToVendor">Send to {{ vendor }} for {{ leadDays }} lead days?</p>
                <p v-else-if="route.subcontract">Complete subcontracting for {{ route.from }}?</p>
                <p v-else>Confirm advancement{{ quantity !== '' ? ` of ${quantity} pieces` : '' }}?</p>
            </template>

            <Message v-if="formError" severity="error" :closable="false">{{ formError }}</Message>
            <label v-if="gateBlocked && !uncertain">
                Child Job Card override reason
                <textarea v-model="overrideReason" rows="3" :disabled="saving" />
            </label>
            <div class="tr-advance-actions">
                <Button v-if="uncertain" type="button" label="Refresh Job Card" @click="reload" />
                <template v-else>
                    <Button type="button" :label="reviewing ? 'Back' : 'Cancel'" severity="secondary"
                        :disabled="saving" @click="reviewing ? (reviewing = false, gateBlocked = false, formError = '') : visible = false" />
                    <Button v-if="gateBlocked" type="button" label="Continue Anyway" :loading="saving"
                        :disabled="saving" @click="save(true)" />
                    <Button v-else type="submit" :label="reviewing ? 'Confirm Advancement' : 'Review Advancement'"
                        :loading="saving" :disabled="saving" />
                </template>
            </div>
        </form>
    </Dialog>
</template>

<style>
.tr-advance-dialog { width: min(34rem, calc(100vw - 1.5rem)); }
.tr-advance-dialog form { display: grid; gap: .75rem; }
.tr-advance-dialog p { margin: 0; overflow-wrap: anywhere; }
.tr-advance-job { font-size: .875rem; }
.tr-advance-dialog label { display: grid; gap: .35rem; }
.tr-advance-dialog label.tr-advance-toggle { display: flex; align-items: center; }
.tr-advance-dialog input:not([type=checkbox]), .tr-advance-dialog select, .tr-advance-dialog textarea {
    width: 100%;
    border: 1px solid var(--p-content-border-color);
    border-radius: .4rem;
    padding: .55rem;
    background: var(--p-content-background);
    color: inherit;
    font: inherit;
}
.tr-advance-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: .5rem; }
</style>
