import { createApp } from "vue";
import PrimeVue from "primevue/config";
import Aura from "@primeuix/themes/aura";
import "primeicons/primeicons.css";
import JobWorkChallan from "./JobWorkChallan.vue";

const host = document.getElementById("ppc-jobwork");
createApp(JobWorkChallan)
    .use(PrimeVue, {
        theme: { preset: Aura, options: { darkModeSelector: ".jms-dark-theme" } }
    })
    .mount(host);

