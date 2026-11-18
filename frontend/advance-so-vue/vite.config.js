import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
export default defineConfig({plugins:[vue()],base:'/advance-so-allocation/',build:{outDir:'dist',emptyOutDir:true}});