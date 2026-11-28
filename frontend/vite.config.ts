import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';

export default defineConfig(({ command }) => ({
  plugins: [svelte()],
  base: command === 'serve' ? '/' : '/static/v2/',
  build: {
    outDir: '../server/static/v2',
    emptyOutDir: true,
    target: 'esnext',
    sourcemap: false,
    chunkSizeWarningLimit: 900,
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8001', changeOrigin: true, headers: { origin: 'http://127.0.0.1:8001' } },
      '/admin/analytics': { target: 'http://127.0.0.1:8001', changeOrigin: true, headers: { origin: 'http://127.0.0.1:8001' } },
      '/translations': { target: 'http://127.0.0.1:8001', changeOrigin: true, headers: { origin: 'http://127.0.0.1:8001' } },
      '/translations_by_folder': { target: 'http://127.0.0.1:8001', changeOrigin: true, headers: { origin: 'http://127.0.0.1:8001' } },
      '/folders': { target: 'http://127.0.0.1:8001', changeOrigin: true, headers: { origin: 'http://127.0.0.1:8001' } },
      '/translate': { target: 'http://127.0.0.1:8001', changeOrigin: true, headers: { origin: 'http://127.0.0.1:8001' } },
      '/cleanup': { target: 'http://127.0.0.1:8001', changeOrigin: true, headers: { origin: 'http://127.0.0.1:8001' } },
      '/fetch_missing_titles': { target: 'http://127.0.0.1:8001', changeOrigin: true, headers: { origin: 'http://127.0.0.1:8001' } },
      '/static/audio': { target: 'http://127.0.0.1:8001', changeOrigin: true },
    },
  },
}));
