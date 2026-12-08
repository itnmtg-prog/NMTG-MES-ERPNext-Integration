const normalize = value => String(value ?? "").trim().toLowerCase();
const terminal = value => ["store", "completed", "complete"].includes(normalize(value));

export function stageRoutes(item, stages, accessibleProcesses) {
    const byIndex = new Map();
    const splitRoutes = [];
    if (!item || terminal(item.wip_status)) return { byIndex, splitRoutes };

    const canEdit = name => !accessibleProcesses ||
        accessibleProcesses.some(process => normalize(process) === normalize(name));
    const timeline = item.process_timeline || [];
    const hasLedger = timeline.some(row => row.stage_qty != null);
    const currentProcess = normalize(item.wip_status);

    for (const [index, row] of timeline.slice(0, -1).entries()) {
        const bootstrap = normalize(row.process_name) === currentProcess ? item.pq_bootstrap_qty : 0;
        const qty = Number(hasLedger ? row.stage_qty : bootstrap);
        const next = timeline[index + 1];
        if (!next.process_name || row.is_subcontract || terminal(row.process_name) ||
            !canEdit(row.process_name) || !Number.isSafeInteger(qty) || qty <= 0) continue;
        splitRoutes.push({ from: row.process_name, to: next.process_name, qty, split: true, leadDays: next.lead_days });
    }

    for (const stage of stages) {
        if (terminal(stage.processName) || !canEdit(stage.processName)) continue;
        const split = splitRoutes.find(route => normalize(route.from) === normalize(stage.processName));
        if (split) {
            byIndex.set(stage.index, split);
            continue;
        }

        const subcontract = Boolean(stage.timeline?.is_subcontract);
        if (stage.index !== item.wip_process_index || currentProcess === "pending" || stage.timeline?.out_time) continue;
        if (!subcontract && stage.timeline?.stage_qty != null && Number(stage.timeline.stage_qty) <= 0) continue;

        const next = item.processes?.[stage.index + 1];
        const terminalC = !subcontract && /-C$/i.test(String(item.item_name || "").replace(/\s+/g, ""));
        byIndex.set(stage.index, {
            from: stage.processName,
            to: next || (terminalC ? "Completed" : "Store"),
            subcontract,
            hasNext: Boolean(next),
            leadDays: timeline.find(row => normalize(row.process_name) === normalize(next))?.lead_days
        });
    }

    return { byIndex, splitRoutes };
}
