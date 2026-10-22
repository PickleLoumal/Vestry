/** Derive stable first-segment proxy keys from the generated FastAPI contract. */
const DESKTOP_STARTUP_COOKIE = 'vestry_desktop_startup'
const DESKTOP_STARTUP_TOKEN_PATTERN = /^[0-9A-Za-z_-]{43}$/

/** Shared HTTP/WebSocket transport flags for every OpenAPI-derived proxy root. */
export function devApiProxyTransportOptions() {
  return {
    changeOrigin: true,
    secure: false,
    ws: true,
  } as const
}

export function mergeDesktopStartupCookie(
  cookieHeader: string | undefined,
  token: string
): string | undefined {
  if (!DESKTOP_STARTUP_TOKEN_PATTERN.test(token)) return cookieHeader

  const cookies = (cookieHeader ?? '')
    .split(';')
    .map((cookie) => cookie.trim())
    .filter((cookie) => cookie && !cookie.startsWith(`${DESKTOP_STARTUP_COOKIE}=`))
  cookies.push(`${DESKTOP_STARTUP_COOKIE}=${token}`)
  return cookies.join('; ')
}

export function collectOpenApiProxyPrefixes(paths: Iterable<string>): string[] {
  const apiPaths = new Set(paths)
  const prefixes = new Set<string>()

  for (const apiPath of apiPaths) {
    if (!apiPath.startsWith('/') || apiPath === '/') continue
    const nextSlash = apiPath.indexOf('/', 1)
    prefixes.add(nextSlash === -1 ? apiPath : apiPath.slice(0, nextSlash))
  }

  return [...prefixes]
    .map((prefix) => {
      // Preserve an explicit slash collection root such as `/accounts/` when
      // the API does not also expose `/accounts`. Vite prefix matching would
      // otherwise proxy the colliding `/accounts` SPA navigation.
      if (!apiPaths.has(prefix) && apiPaths.has(`${prefix}/`)) {
        return `${prefix}/`
      }
      return prefix
    })
    .sort()
}

/**
 * Static mounts and WebSocket-only routes that OpenAPI never lists.
 * Without these, requests fall through to Vite instead of reaching FastAPI.
 */
export const EXTRA_DEV_PROXY_PREFIXES = ['/uploads', '/updates/ws'] as const

/** OpenAPI-derived API roots plus static mounts needed for local SPA + API. */
export function collectDevProxyPrefixes(paths: Iterable<string>): string[] {
  return [...new Set([...collectOpenApiProxyPrefixes(paths), ...EXTRA_DEV_PROXY_PREFIXES])].sort()
}
