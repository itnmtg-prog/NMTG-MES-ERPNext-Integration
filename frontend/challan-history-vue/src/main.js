// JOBWORK_CHALLAN_HISTORY_VUE_V1 - read-only challan history table
import { createApp } from "vue";
import PrimeVue from "primevue/config";
import Aura from "@primeuix/themes/aura";

import "primeicons/primeicons.css";

import App from "./App.vue";
import LinesPanel from "./LinesPanel.vue";

const primeVueOptions = {
  ripple: true,
  theme: {
    preset: Aura,
    options: {
      darkModeSelector: ".jms-dark-theme",
      cssLayer: false
    }
  }
};

// JOBWORK_CHALLAN_LINES_PANEL_V1: drill-down lines, data rendered into the page
// by the history route (no extra request). Mounted before the list so the
// list's selected-row highlight and the panel share one store.
const linesEl = document.getElementById("challan-lines-vue");
const linesData = document.getElementById("challan-lines-data");

if (linesEl && linesData) {
  let data = null;
  try { data = JSON.parse(linesData.textContent || "null"); } catch (e) { data = null; }
  if (data && data.selected) {
    createApp(LinesPanel, {
      selected: data.selected,
      columns: data.columns || [],
      lines: data.lines || []
    }).use(PrimeVue, primeVueOptions).mount(linesEl);
  }
}

const el = document.getElementById("challan-history-vue");

if (el) {
  const app = createApp(App, {
    dataUrl: el.dataset.url || "",
    excelUrl: el.dataset.excelUrl || "",
    selectedId: Number(el.dataset.selected) || 0
  });

  app.use(PrimeVue, primeVueOptions);

  app.mount(el);
}
