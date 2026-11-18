import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import { fileURLToPath } from "node:url";

const inputFile = fileURLToPath(
  new URL("./src/main.js", import.meta.url)
);

export default defineConfig({
  plugins: [
    vue()
  ],

  build: {
    outDir: "../../static/vue/raw-material-shortage",
    emptyOutDir: true,

    rollupOptions: {
      input: inputFile,

      output: {
        entryFileNames: "app.js",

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
            return "app.css";
          }

          return "assets/[name]-[hash][extname]";
        }
      }
    }
  }
});