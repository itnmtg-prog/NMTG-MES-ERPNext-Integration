import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import { fileURLToPath } from "node:url";

const inputFile = fileURLToPath(
  new URL("./src/main.js", import.meta.url)
);
const jobworkFile = fileURLToPath(new URL("./src/jobwork.js", import.meta.url));

export default defineConfig({
  base: "./",
  plugins: [
    vue()
  ],

  resolve: { dedupe: ["vue", "primevue"] },

  build: {
    outDir: "../../static/vue/page1",
    emptyOutDir: true,

    rollupOptions: {
      input: { app: inputFile, jobwork: jobworkFile },

      output: {
        entryFileNames: "[name].js",

        chunkFileNames:
          "assets/[name]-[hash].js",

        assetFileNames: (assetInfo) => {
          const name =
            String(
              assetInfo.name || ""
            );

          if (
            name.endsWith(".css")
          ) {
            return name === "jobwork.css" ? "jobwork.css" : "app.css";
          }

          return "assets/[name]-[hash][extname]";
        }
      }
    }
  }
});