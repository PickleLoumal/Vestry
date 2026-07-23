const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost'])

export function isLoopbackHttpUrl(value: string): boolean {
  try {
    const url = new URL(value)
    return (
      (url.protocol === 'http:' || url.protocol === 'https:') &&
      LOOPBACK_HOSTS.has(url.hostname) &&
      !url.username &&
      !url.password
    )
  } catch {
    return false
  }
}

export function originOf(value: string): string | null {
  try {
    const url = new URL(value)
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return null
    if (url.username || url.password) return null
    return url.origin
  } catch {
    return null
  }
}

export function encodeCorsAllowedOrigins(
  values: ReadonlyArray<string | null | undefined>
): string | undefined {
  const origins = new Set<string>()
  for (const value of values) {
    if (!value) continue
    const origin = originOf(value)
    if (origin && isLoopbackHttpUrl(origin)) origins.add(origin)
  }
  return origins.size > 0 ? JSON.stringify([...origins]) : undefined
}

export function desktopStartupCookieOrigins(
  apiPort: number,
  devRendererUrl?: string | null
): string[] {
  const origins = new Set([`http://127.0.0.1:${apiPort}`])
  const devOrigin = originOf(devRendererUrl ?? '')
  if (devOrigin && isLoopbackHttpUrl(devOrigin)) origins.add(devOrigin)
  return [...origins]
}

export function isTrustedRendererUrl(
  value: string,
  trustedOrigins: ReadonlySet<string>,
  trustedSplashUrl?: string
): boolean {
  if (trustedSplashUrl && value === trustedSplashUrl) return true
  const origin = originOf(value)
  return origin !== null && trustedOrigins.has(origin)
}

export function isSafeExternalUrl(value: string): boolean {
  try {
    const url = new URL(value)
    return url.protocol === 'https:' && !url.username && !url.password
  } catch {
    return false
  }
}
