import { createHash } from 'node:crypto'
import { readFileSync, readdirSync } from 'node:fs'
import type { IncomingMessage } from 'node:http'
import path from 'node:path'
import { sentryVitePlugin } from '@sentry/vite-plugin'
import react from '@vitejs/plugin-react'
import { type ProxyOptions, defineConfig } from 'vite'
import { viteStaticCopy } from 'vite-plugin-static-copy'
import { getChangelogFeed } from './src/pages/ChangelogPage/feed'
import openApiContract from './src/shared/api/openapi.json'
import {
  collectDevProxyPrefixes,
  devApiProxyTransportOptions,
  mergeDesktopStartupCookie,
} from './vite.api-proxy'

const apiProxyTarget = process.env.VESTRY_ADMIN_PROXY_TARGET || 'http://127.0.0.1:8000'
const desktopStartupTokenFile = process.env.VESTRY_DESKTOP_STARTUP_TOKEN_FILE?.trim()

// Vite hashes the patches directory's mtime, which does not change when an
// existing patch is edited. Include its contents in the optimizer identity so
// Electron cannot combine new application/Worker code with an old engine.
const dependencyPatches = readdirSync(path.resolve(__dirname, 'patches'))
  .filter((name) => name.endsWith('.patch'))
  .sort()
  .map((name) => path.resolve(__dirname, 'patches', name))
const dependencyPatchHash = createHash('sha256')
for (const patch of dependencyPatches) {
  dependencyPatchHash.update(path.basename(patch)).update(readFileSync(patch))
}
const dependencyPatchRevision = dependencyPatchHash.digest('hex')

function readDesktopStartupToken(): string {
  if (!desktopStartupTokenFile) return ''
  try {
    return readFileSync(desktopStartupTokenFile, 'utf8').trim()
  } catch {
    return ''
  }
}

const configureDesktopStartupAuthorization: ProxyOptions['configure'] = (proxy) => {
  const attachCookie = (
    proxyRequest: import('node:http').ClientRequest,
    request: IncomingMessage
  ) => {
    const cookie = mergeDesktopStartupCookie(request.headers.cookie, readDesktopStartupToken())
    if (cookie) proxyRequest.setHeader('cookie', cookie)
  }
  proxy.on('proxyReq', attachCookie)
  proxy.on('proxyReqWs', attachCookie)
}

const apiProxy: ProxyOptions = {
  target: apiProxyTarget,
  ...devApiProxyTransportOptions(),
  configure: configureDesktopStartupAuthorization,
  bypass: (req: IncomingMessage) => {
    if (req.method === 'GET' && req.headers.accept?.includes('text/html')) {
      return '/index.html'
    }
    return undefined
  },
}

const apiProxyRules = Object.fromEntries(
  collectDevProxyPrefixes(Object.keys(openApiContract.paths)).map((prefix) => [prefix, apiProxy])
)

// VES-168: the chat runtime is a WebSocket. Proxy the upgrade to FastAPI with
// `ws: true`; no `bypass` (that index.html shortcut would break the handshake).
const wsProxy: ProxyOptions = {
  target: apiProxyTarget.replace(/^http/, 'ws'),
  changeOrigin: true,
  secure: false,
  ws: true,
  configure: configureDesktopStartupAuthorization,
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
        release: {
          name: process.env.VITE_SENTRY_RELEASE,
          setCommits: { auto: true, ignoreMissing: true },
        },
        sourcemaps: { filesToDeleteAfterUpload: ['dist/**/*.map'] },
        telemetry: false,
      })
    : null

export default defineConfig({
  // Ship route templates without the OpenAPI request and response schemas.
  define: { __VESTRY_API_ROUTES__: JSON.stringify(Object.keys(openApiContract.paths).map(path => path.replace(/\/$/, '') || '/')) },
  plugins: [
    // PDF.js resolves these resources by name from its worker. Ship them locally
    // in both Vite dev and desktop builds, rather than depending on a CDN.
    viteStaticCopy({ targets: [
      ...['cmaps', 'standard_fonts', 'wasm', 'iccs'].map(directory => ({
        src: path.resolve(__dirname, 'node_modules/pdfjs-dist', directory), dest: 'pdfjs',
      })),
      { src: path.resolve(__dirname, 'node_modules/pdfjs-dist/web/images'), dest: 'pdfjs' },
    ] }),
    {
      name: 'desktop-optimizer-isolation',
      config(config, { command }) {
        if (command !== 'serve' || process.env.VITE_VESTRY_RUNTIME_MODE !== 'local_app') return
        // Concurrent desktop renderers must never replace each other's module
        // graph. Keep disk caching across restarts, but give each port one owner.
        const port = config.server?.port ?? 5173
        return {
          cacheDir: `.cache/node_modules/.vite-desktop-${port}`,
          server: { strictPort: true },
        }
      },
    },
    {
      name: `patched-dependencies-${dependencyPatchRevision}`,
      configResolved(config) {
        // Use Vite's config restart/full-reload lifecycle, including disposal of
        // old Workers, rather than hot-swapping one half of the renderer.
        config.configFileDependencies.push(...dependencyPatches)
      },
    },
    react(),
    {
      name: 'changelog-bootstrap',
      resolveId(id) {
        if (id === 'virtual:changelog-bootstrap') return '\0virtual:changelog-bootstrap'
      },
      load(id) {
        if (id !== '\0virtual:changelog-bootstrap') return
        // Embed only three summaries from the canonical history, not its full text.
        // fetchedAt=0 keeps this offline seed stale until a real fetch succeeds.
        const releases = getChangelogFeed()
          .items.slice(0, 3)
          .map((item) => ({
            id: item.id,
            title: item.title,
            date_published: item.date_published,
            url: item.url,
          }))
        return `export default ${JSON.stringify({ fetchedAt: 0, releases })}`
      },
    },
    ...(sentryPlugin ? [sentryPlugin] : []),
  ],
  // The long-lived Electron renderer must not share optimizer files with
  // short-lived web, Vitest, or Storybook Vite processes in this worktree.
  cacheDir:
    process.env.VITE_VESTRY_RUNTIME_MODE === 'local_app'
      ? '.cache/node_modules/.vite-desktop'
      : '.cache/node_modules/.vite',
  resolve: {
    dedupe: ['react', 'react-dom'],
    alias: {
      '@': path.resolve(__dirname, './src'),
      '@vestry/runtime-contracts': path.resolve(
        __dirname,
        '../packages/runtime-contracts/src/index.ts'
      ),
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
  worker: {
    format: 'es',
    // Workers have their own Rollup pipeline. The renderer uploads all chunks once.
    plugins: () => sentryPlugin ? sentryVitePlugin({
      release: { create: false, finalize: false, inject: false },
      sourcemaps: { disable: 'disable-upload' },
      telemetry: false,
    }) : [],
    // Rollup generates worker chunks in memory. Use the renderer's output root
    // so shared chunks have identical relative source paths in both maps.
    rollupOptions: { output: { dir: path.resolve(__dirname, 'dist') } },
  },
  // Same-origin proxy for cookie-session auth in dev without CORS gymnastics.
  // FastAPI runs on :8000 by default; override with VESTRY_ADMIN_PROXY_TARGET
  // if it lives elsewhere.
  server: {
    proxy: {
      // Must precede '/agents' so the WebSocket upgrade matches the ws proxy.
      '/agents/ws': wsProxy,
      ...apiProxyRules,
    },
  },
})
