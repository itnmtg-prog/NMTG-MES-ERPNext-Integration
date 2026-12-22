import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import { fileURLToPath } from "url";
import { dirname, resolve } from "path";

const here = dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  plugins: [vue()],
  base: "/static/vue/attendance-dashboard/",
  build: {
    outDir: resolve(here, "../../static/vue/attendance-dashboard"),
    emptyOutDir: true,
    cssCodeSplit: false,
    rollupOptions: {
      input: resolve(here, "src/main.js"),
      output: {
        entryFileNames: "attendance-dashboard.js",
        chunkFileNames: "assets/[name]-[hash].js",
        assetFileNames: info =>
          (info.name || "").endsWith(".css")
            ? "attendance-dashboard.css"
            : "assets/[name]-[hash][extname]"
      }
    }
  }
});