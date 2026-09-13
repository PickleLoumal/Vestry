import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Standalone letter preview: no product providers, API proxy, or desktop renderer cache.
export default defineConfig({
  root: fileURLToPath(new URL('.', import.meta.url)),
  plugins: [react()],
  cacheDir: 'node_modules/.vite-invitation',
  publicDir: false,
  server: { host: '127.0.0.1', port: 5181, strictPort: true },
  build: {
    outDir: 'dist-invitation',
    rollupOptions: {
      input: fileURLToPath(new URL('./invitation.html', import.meta.url)),
    },
  },
})
