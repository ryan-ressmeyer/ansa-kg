import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [sveltekit()],
  server: {
    proxy: {
      '/nodes': 'http://localhost:7327',
      '/edges': 'http://localhost:7327',
      '/query': 'http://localhost:7327',
      '/types': 'http://localhost:7327',
      '/plugins': 'http://localhost:7327',
      '/healthz': 'http://localhost:7327',
      '/views': 'http://localhost:7327',
    },
  },
});
