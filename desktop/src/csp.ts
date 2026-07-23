import type { AppConfig } from './paths'

const REMOTE_ICON_IMAGE_SOURCES = [
  'https://cdn.jsdelivr.net',
  'https://flagcdn.com',
  'https://www.google.com',
  'https://*.gstatic.com',
  'https://*.mzstatic.com',
]

const REMOTE_ICON_CONNECT_SOURCES = ['https://cdn.jsdelivr.net']

interface DesktopCspOptions {
  allowViteDev?: boolean
  localConnectOrigins?: string[]
}

export function buildDesktopCsp(
  appConfig: Pick<AppConfig, 'supabaseUrl' | 'posthog' | 'sentry'> = {},
  options: DesktopCspOptions = {}
): string {
  const connectSources = ["'self'", ...REMOTE_ICON_CONNECT_SOURCES]
  for (const candidate of options.localConnectOrigins ?? []) {
    try {
      const origin = new URL(candidate).origin
      connectSources.push(origin)
      if (origin.startsWith('http://')) {
        connectSources.push(origin.replace(/^http:/, 'ws:'))
      } else if (origin.startsWith('https://')) {
        connectSources.push(origin.replace(/^https:/, 'wss:'))
      }
    } catch {
      // Invalid local origins stay blocked by CSP.
    }
  }
  if (appConfig.supabaseUrl) connectSources.push(appConfig.supabaseUrl)
  if (appConfig.posthog?.enabled && appConfig.posthog.host) {
    try {
      connectSources.push(new URL(appConfig.posthog.host).origin)
    } catch {
      // Invalid optional telemetry hosts stay blocked by CSP.
    }
  }
  if (appConfig.sentry?.enabled) {
    for (const dsn of [appConfig.sentry.desktopDsn, appConfig.sentry.sidecarDsn]) {
      if (!dsn) continue
      try {
        connectSources.push(new URL(dsn).origin)
      } catch {
        // Invalid optional DSNs stay blocked by CSP.
      }
    }
  }

  const scriptSources = ["'self'"]
  const workerSources = ["'self'"]
  if (options.allowViteDev) {
    // Vite injects an inline React Refresh preamble in dev. Keep production CSP strict.
    scriptSources.push("'unsafe-inline'")
    // Vite's HMR client coordinates tabs through a blob-backed SharedWorker.
    workerSources.push('blob:')
  }

  return [
    "default-src 'self'",
    `script-src ${scriptSources.join(' ')}`,
    `worker-src ${workerSources.join(' ')}`,
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' data: https://fonts.gstatic.com",
    `img-src 'self' data: blob: ${REMOTE_ICON_IMAGE_SOURCES.join(' ')}`,
    "media-src 'self' blob:",
    `connect-src ${connectSources.join(' ')}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-src 'none'",
    "frame-ancestors 'none'",
  ].join('; ')
}
