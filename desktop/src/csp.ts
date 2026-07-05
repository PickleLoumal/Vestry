import type { AppConfig } from './paths'

const REMOTE_ICON_IMAGE_SOURCES = [
  'https://cdn.jsdelivr.net',
  'https://flagcdn.com',
  'https://www.google.com',
  'https://*.gstatic.com',
  'https://*.mzstatic.com',
]

const REMOTE_ICON_CONNECT_SOURCES = ['https://cdn.jsdelivr.net']

export function buildDesktopCsp(appConfig: Pick<AppConfig, 'supabaseUrl'> = {}): string {
  const connectSources = [
    "'self'",
    'ws://127.0.0.1:*',
    'http://127.0.0.1:*',
    ...REMOTE_ICON_CONNECT_SOURCES,
  ]
  if (appConfig.supabaseUrl) connectSources.push(appConfig.supabaseUrl)

  return [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' data: https://fonts.gstatic.com",
    `img-src 'self' data: blob: ${REMOTE_ICON_IMAGE_SOURCES.join(' ')}`,
    "media-src 'self' blob:",
    `connect-src ${connectSources.join(' ')}`,
    "object-src 'none'",
    "base-uri 'self'",
  ].join('; ')
}
