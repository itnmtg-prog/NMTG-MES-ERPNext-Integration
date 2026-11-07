import { createApp } from "vue";
import App from "./App.vue";

const host = document.getElementById(
  "oee-machine-operator-vue"
);

if (!host) {
  throw new Error(
    "OEE Machine Operator Vue mount element was not found."
  );
}

createApp(App).mount(host);