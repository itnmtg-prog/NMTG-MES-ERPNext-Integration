import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import path from 'node:path';

export default defineConfig({
  plugins: [vue()],
  base: '/static/jms-ai-widget/',
  build: {
    outDir: '../../static/jms-ai-widget',
    emptyOutDir: true,
    rollupOptions: {
      input: path.resolve('src/jms-ai-widget/main.js'),
      output: {
        entryFileNames: 'widget.js',
        chunkFileNames: 'assets/[name]-[hash].js',
        assetFileNames: 'assets/[name]-[hash][extname]'
      }
    }
  }
});
