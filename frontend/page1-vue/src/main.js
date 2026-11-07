import { createApp } from "vue";
import App from "./App.vue";

const host =
  document.getElementById(
    "page1-vue-app"
  );

if (!host) {
  throw new Error(
    "Page 1 Vue mount element not found."
  );
}

createApp(App).mount(host);