import type { IncomingMessage } from 'node:http'
import path from 'node:path'
import { sentryVitePlugin } from '@sentry/vite-plugin'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const apiProxyTarget = process.env.VESTRY_ADMIN_PROXY_TARGET || 'http://127.0.0.1:8000'
const apiProxy = {
  target: apiProxyTarget,
  changeOrigin: true,
  secure: false,
  bypass: (req: IncomingMessage) => {
    if (req.method === 'GET' && req.headers.accept?.includes('text/html')) {
      return '/index.html'
    }
    return undefined
  },
}

// VES-168: the chat runtime is a WebSocket. Proxy the upgrade to FastAPI with
// `ws: true`; no `bypass` (that index.html shortcut would break the handshake).
const wsProxy = {
  target: apiProxyTarget.replace(/^http/, 'ws'),
  changeOrigin: true,
  secure: false,
  ws: true,
}

// https://vite.dev/config/
// Test options live in vitest.config.ts so `vite` / `vite build` do not resolve `vitest`.
const sentryPlugin =
  process.env.SENTRY_AUTH_TOKEN &&
  process.env.SENTRY_ORG &&
  (process.env.SENTRY_RENDERER_PROJECT || process.env.SENTRY_PROJECT)
    ? sentryVitePlugin({
        authToken: process.env.SENTRY_AUTH_TOKEN,
        org: process.env.SENTRY_ORG,
        project: process.env.SENTRY_RENDERER_PROJECT || process.env.SENTRY_PROJECT,
        release: { name: process.env.VITE_SENTRY_RELEASE },
        sourcemaps: { filesToDeleteAfterUpload: ['dist/**/*.map'] },
        telemetry: false,
      })
    : null

export default defineConfig({
  plugins: [react(), ...(sentryPlugin ? [sentryPlugin] : [])],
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
  build: {
    sourcemap: 'hidden',
  },
  // Same-origin proxy for cookie-session auth in dev without CORS gymnastics.
  // FastAPI runs on :8000 by default; override with VESTRY_ADMIN_PROXY_TARGET
  // if it lives elsewhere.
  server: {
    proxy: {
      // Must precede '/agents' so the WebSocket upgrade matches the ws proxy.
      '/agents/ws': wsProxy,
      '/admin': apiProxy,
      '/auth': apiProxy,
      '/memory/curated': apiProxy,
      '/memory/profile-signals': apiProxy,
      '/memory/dream': apiProxy,
      '/onboarding': apiProxy,
      '/accounts/': apiProxy,
      '/agents': apiProxy,
      '/automations': apiProxy,
      '/automation-runs': apiProxy,
      '/budgets': apiProxy,
      '/categories': apiProxy,
      '/context': apiProxy,
      '/goals': apiProxy,
      '/imports': apiProxy,
      '/installments': apiProxy,
      '/landing': apiProxy,
      '/ledgers': apiProxy,
      '/market': apiProxy,
      '/quant': apiProxy,
      '/subscriptions': apiProxy,
      '/transactions': apiProxy,
      '/uploads': apiProxy,
    },
  },
})
