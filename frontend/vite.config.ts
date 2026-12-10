/// <reference types="vitest/config" />
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// The API mounts its routes at the root (no /api prefix), so in dev every
// top-level API path is proxied to the FastAPI server and /ui stays with Vite.
const API_PATHS = [
  '/advisor',
  '/applications',
  '/approvals',
  '/approve',
  '/compliance',
  '/dashboard',
  '/disclosures',
  '/entities',
  '/health',
  '/inbox',
  '/llc-profiles',
  '/opportunities',
  '/presence',
  '/sourcing',
  '/swarm',
  '/time-entries',
  '/treasury',
  '/workloads',
]
const apiTarget = process.env.CHIMERA_API_URL ?? 'http://127.0.0.1:8000'

export default defineConfig({
  base: '/ui/',
  plugins: [vue()],
  // Every component uses <script setup>, so Vue's Options API support is dead
  // weight in the bundle.
  define: {
    __VUE_OPTIONS_API__: 'false',
    __VUE_PROD_DEVTOOLS__: 'false',
    __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: 'false',
  },
  server: {
    port: 5173,
    proxy: Object.fromEntries(API_PATHS.map((path) => [path, { target: apiTarget }])),
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    // mermaid is large and loaded lazily on the swarm screen only.
    chunkSizeWarningLimit: 4000,
    // Every browser that supports backdrop-filter supports modulepreload.
    modulePreload: { polyfill: false },
  },
  test: {
    environment: 'jsdom',
    include: ['tests/**/*.test.ts'],
  },
})
