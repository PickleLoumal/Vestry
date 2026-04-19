import path from 'node:path'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
// Test options live in vitest.config.ts so `vite` / `vite build` do not resolve `vitest`.
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
      // Ensure single React instance to prevent "Invalid hook call" errors
      // when using @assistant-ui/react with React 19
      react: path.resolve(__dirname, './node_modules/react'),
      'react-dom': path.resolve(__dirname, './node_modules/react-dom'),
    },
  },
  optimizeDeps: {
    // Force Vite to pre-bundle these dependencies together
    include: ['react', 'react-dom', '@assistant-ui/react'],
  },
  // Same-origin proxy for /admin/* so the cookie-session admin auth works in
  // dev without CORS gymnastics. FastAPI runs on :8000 by default; override
  // with VESTRY_ADMIN_PROXY_TARGET if it lives elsewhere.
  server: {
    proxy: {
      '/admin': {
        target: process.env.VESTRY_ADMIN_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
        secure: false,
      },
    },
  },
})
