import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
export default defineConfig({resolve:{dedupe:['vue','primevue']},plugins:[vue()],base:'/dispatch-planning/',build:{outDir:'dist',emptyOutDir:true}});
