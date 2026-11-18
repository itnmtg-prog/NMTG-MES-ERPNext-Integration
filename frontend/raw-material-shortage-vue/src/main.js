import { createApp } from "vue";
import App from "./App.vue";

const host =
  document.getElementById(
    "raw-material-shortage-vue-app"
  );

if (!host) {
  throw new Error(
    "Material Planning Vue mount element not found."
  );
}

createApp(App).mount(host);