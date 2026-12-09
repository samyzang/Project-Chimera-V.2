/// <reference types="vitest/config" />
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// The API mounts its routes at the root (no /api prefix), so in dev every
// top-level API path is proxied to the FastAPI server and /ui stays with Vite.
const API_PATHS = [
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
  server: {
    port: 5173,
    proxy: Object.fromEntries(API_PATHS.map((path) => [path, { target: apiTarget }])),
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    // mermaid is large and loaded lazily on the swarm screen only.
    chunkSizeWarningLimit: 4000,
  },
  test: {
    environment: 'jsdom',
    include: ['tests/**/*.test.ts'],
  },
})
