import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import { fileURLToPath } from "url";
import { dirname, resolve } from "path";

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

// JOBWORK_CHALLAN_HISTORY_VUE_V1
// Always build with an explicit --outDir outside the project (see BUILD.md).
export default defineConfig({
  resolve: {
    dedupe: ["vue", "primevue"]
  },

  plugins: [
    vue()
  ],

  base: "/static/vue/challan-history/",

  build: {
    outDir: resolve(__dirname, "../../static/vue/challan-history"),

    emptyOutDir: true,

    cssCodeSplit: false,

    rollupOptions: {
      input: resolve(__dirname, "src/main.js"),

      output: {
        entryFileNames: "challan-history.js",
        chunkFileNames: "assets/[name]-[hash].js",
        assetFileNames: (assetInfo) => {
          const name = assetInfo.name || "";
          if (name.endsWith(".css")) return "challan-history.css";
          return "assets/[name]-[hash][extname]";
        }
      }
    }
  }
});
