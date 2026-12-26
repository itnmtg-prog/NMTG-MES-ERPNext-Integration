// JOBWORK_CHALLAN_LINES_PANEL_V1 - state shared by the list and the lines panel
// (both apps come from this one bundle, so they share this module).
import { reactive } from "vue";

export const historyStore = reactive({
    selectedId: 0,      // challan open in the drill-down panel (0 = none)
    period: ""          // list's active tab as a query string, e.g. "tab=today"
});
