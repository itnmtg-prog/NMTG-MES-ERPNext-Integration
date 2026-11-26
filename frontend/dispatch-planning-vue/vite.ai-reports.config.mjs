import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import path from 'node:path';
export default defineConfig({
  plugins: [vue()],
  base: '/static/ai-reports/',
  build: {
    outDir: path.resolve(process.cwd(), '../../static/ai-reports'),
    emptyOutDir: true,
    rollupOptions: { input: path.resolve(process.cwd(), 'ai-reports.html') }
  }
});
