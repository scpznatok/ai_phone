import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';

const backend = process.env.AI_PHONE_DEV_TARGET ?? 'http://127.0.0.1:8000';
export default defineConfig({
  plugins: [svelte()],
  server: { strictPort: true, proxy: {
    '/api': backend,
    '/ws': { target: backend, ws: true },
    '/health': backend,
  } },
});
