import type { BeforeSend, BeforeSendEvent } from '@vercel/analytics/react'

const ROUTE_REDACTIONS: [RegExp, string][] = [
  [/^\/accounts\/[^/]+\/?$/, '/accounts/[id]'],
  [/^\/subscriptions\/[^/]+\/?$/, '/subscriptions/[id]'],
  [/^\/memory\/dream\/runs\/[^/]+\/?$/, '/memory/dream/runs/[runId]'],
]

export function redactAnalyticsPathname(pathname: string): string {
  for (const [pattern, replacement] of ROUTE_REDACTIONS) {
    if (pattern.test(pathname)) return replacement
  }
  return pathname || '/'
}

export function redactAnalyticsUrl(value: string): string {
  const isAbsoluteUrl = /^[a-zA-Z][a-zA-Z\d+.-]*:\/\//.test(value)
  try {
    const url = new URL(value, isAbsoluteUrl ? undefined : 'https://vestry.local')
    url.pathname = redactAnalyticsPathname(url.pathname)
    url.search = ''
    url.hash = ''
    return isAbsoluteUrl ? url.toString() : url.pathname
  } catch {
    const withoutHash = value.split('#', 1)[0] ?? ''
    const pathname = withoutHash.split('?', 1)[0] ?? '/'
    return redactAnalyticsPathname(pathname)
  }
}

export const beforeSendAnalyticsEvent: BeforeSend = (event: BeforeSendEvent): BeforeSendEvent => ({
  ...event,
  url: redactAnalyticsUrl(event.url),
})
