<script setup>
import { computed } from "vue";

const props = defineProps({
    stages: Array,
    wipStatus: String,
    currentIndex: Number,
    routes: Map,
    operatorStageIndex: Number,
    operatorAction: String,
    operatorNextProcess: String
});
defineEmits(["select"]);

const normalize = value => String(value ?? "").trim().toLowerCase();
const nextStages = computed(() => {
    const names = new Set([...props.routes.values()].map(route => normalize(route.to)));
    if (props.operatorStageIndex >= 0 && props.operatorNextProcess) names.add(normalize(props.operatorNextProcess));
    return names;
});

function pillState(stage) {
    const wip = normalize(props.wipStatus);
    const timeline = stage.timeline;
    const store = normalize(stage.processName) === "store";
    const activeVendor = Boolean(timeline?.is_subcontract);

    if (store && (timeline?.in_time || timeline?.out_time)) return "completed";
    if (!store && !activeVendor && Number(timeline?.stage_qty) > 0) return "current";
    if (["store", "completed", "complete"].includes(wip)) return "completed";
    if (wip !== "pending" && props.currentIndex >= 0 && stage.index < props.currentIndex) return "completed";
    if (activeVendor) return "subcontract";
    if (wip !== "pending" && stage.index === props.currentIndex) return "current";
    return "pending";
}

function duration(stage, status) {
    const planned = stage.plannedDays;
    const actual = stage.actualDays;
    if (status === "pending") return planned > 0 ? `${planned}d` : "";
    if (status === "current") return planned > 0 ? `${actual ?? 0}d / ${planned}d` : `${actual ?? 0}d so far`;
    if (status === "completed" && actual != null) return `${actual}d`;
    return "";
}

function timing(stage, status) {
    if (stage.actualDays == null || !stage.plannedDays || status === "pending") return "";
    const difference = stage.actualDays - stage.plannedDays;
    if (status === "subcontract") {
        if (difference < 0) return `${-difference}d left`;
        return difference ? `+${difference}d late` : "Due today";
    }
    if (difference > 0) return status === "current" ? `+${difference}d over` : `+${difference}d late`;
    return status === "completed" && difference < 0 ? `${-difference}d early` : "";
}

const pills = computed(() => props.stages.map(stage => {
    const status = pillState(stage);
    const action = props.routes.has(stage.index) ? "Advance Stage"
        : props.operatorStageIndex === stage.index ? props.operatorAction : "";
    const isNext = nextStages.value.has(normalize(stage.processName));
    return { stage, status, action, isNext, duration: duration(stage, status), timing: timing(stage, status) };
}));
</script>

<template>
    <section class="tr-section-card tr-pill-view" aria-labelledby="tr-pill-heading">
        <h2 id="tr-pill-heading">Process Stages</h2>
        <ol v-if="pills.length" class="tr-pill-list">
            <li v-for="{ stage, status, action, isNext, duration, timing } in pills" :key="stage.index">
                <button type="button" class="tr-process-pill" :class="[`is-${status}`, { 'is-overdue': stage.delayed }]"
                    :aria-label="`${stage.processName}, ${status === 'current' ? 'current stage' : status}${isNext ? ', next stage' : ''}${action ? `, ${action}` : ', view details'}`"
                    @click="$emit('select', stage)">
                    <span class="tr-process-pill-heading">
                        <span class="tr-process-pill-number">P{{ stage.index + 1 }}</span>
                        <i v-if="status === 'completed'" class="fa fa-check" aria-hidden="true" />
                        <span v-else-if="status === 'current'" class="tr-process-pill-dot" />
                        <i v-else-if="status === 'subcontract'" class="fa fa-truck" aria-hidden="true" />
                        <span v-if="isNext" class="tr-process-pill-next">Next stage</span>
                    </span>
                    <strong>{{ stage.processName }}</strong>
                    <span v-if="status === 'subcontract'" class="tr-process-pill-detail">{{ stage.vendorName }}</span>
                    <span v-if="stage.timeline?.stage_qty != null" class="tr-process-pill-qty">Qty: {{ stage.timeline.stage_qty }}</span>
                    <span v-if="duration || timing" class="tr-process-pill-detail">{{ duration }}<span v-if="timing"> {{ timing }}</span></span>
                    <span v-if="action" class="tr-process-pill-action">{{ action }}</span>
                </button>
            </li>
        </ol>
        <p v-else class="tr-gantt-no-route">No process route was returned for this item.</p>
    </section>
</template>

<style scoped>
.tr-pill-view h2 {
    margin: 0 0 .85rem;
    color: var(--tr-text-2);
    font-size: .8125rem;
    letter-spacing: .04em;
    text-transform: uppercase;
}

.tr-pill-list {
    display: flex;
    flex-wrap: wrap;
    gap: .625rem;
    padding: 0;
    margin: 0;
    list-style: none;
}

.tr-process-pill {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: .3125rem;
    width: 9.375rem;
    max-width: 100%;
    min-height: 5rem;
    padding: .625rem .875rem;
    border: 1px solid var(--tr-border-strong);
    border-radius: .5rem;
    background: var(--tr-card);
    color: var(--tr-text-2);
    cursor: pointer;
    font: inherit;
    text-align: left;
    overflow-wrap: anywhere;
    transition: transform .15s, box-shadow .15s;
}

.tr-process-pill:hover { transform: translateY(-2px); box-shadow: 0 4px 14px rgb(0 0 0 / 14%); }
.tr-process-pill:focus-visible { outline: 2px solid var(--tr-blue); outline-offset: 3px; }
.tr-process-pill-heading { display: flex; align-items: center; gap: .35rem; width: 100%; }
.tr-process-pill-number, .tr-process-pill-qty, .tr-process-pill-next {
    padding: .125rem .4rem;
    border-radius: .625rem;
    font-size: .6875rem;
    font-weight: 700;
}
.tr-process-pill-number { background: var(--tr-soft); }
.tr-process-pill-qty { background: #eef2ff; color: #3730a3; }
.tr-process-pill-next { margin-inline-start: auto; background: #dbeafe; color: #1e40af; }
.tr-process-pill-detail, .tr-process-pill-action { font-size: .75rem; }
.tr-process-pill-action { font-weight: 700; text-decoration: underline; text-underline-offset: 2px; }

.tr-process-pill.is-completed { background: #f0fdf4; border-color: #86efac; color: #166534; }
.is-completed .tr-process-pill-number { background: #dcfce7; }
.tr-process-pill.is-current { background: #1a56db; border-color: #1a56db; color: #fff; }
.is-current .tr-process-pill-number { background: rgb(255 255 255 / 20%); }
.tr-process-pill-dot { width: .4375rem; height: .4375rem; border-radius: 50%; background: currentColor; }
.tr-process-pill.is-subcontract { background: #fffbeb; border-color: #f59e0b; color: #92400e; }
.is-subcontract .tr-process-pill-number { background: #fef3c7; }
.tr-process-pill.is-overdue { border-color: #f87171; box-shadow: 0 0 0 2px rgb(248 113 113 / 20%); }

:global(html.jms-dark-theme .tr-pill-view .tr-process-pill.is-completed) { background: var(--tr-green-soft); border-color: #3c805b; color: #9ae4b5; }
:global(html.jms-dark-theme .tr-pill-view .is-completed .tr-process-pill-number) { background: #205038; }
:global(html.jms-dark-theme .tr-pill-view .tr-process-pill.is-subcontract) { background: var(--tr-amber-soft); border-color: #a8752c; color: #ffd189; }
:global(html.jms-dark-theme .tr-pill-view .is-subcontract .tr-process-pill-number) { background: #543916; }

@media (max-width: 480px) {
    .tr-pill-list { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .tr-process-pill { width: 100%; min-height: 100%; }
}
@media (prefers-reduced-motion: reduce) {
    .tr-process-pill { transition: none; }
    .tr-process-pill:hover { transform: none; }
}
</style>
