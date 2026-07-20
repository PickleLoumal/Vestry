/** Derive stable first-segment proxy keys from the generated FastAPI contract. */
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
 * Static mounts that FastAPI serves but OpenAPI never lists (e.g. avatar
 * StaticFiles at `/uploads`). Without these, Vite SPA falls through and
 * profile `<img src="/uploads/avatars/...">` loads HTML → onError → initials.
 */
export const EXTRA_DEV_PROXY_PREFIXES = ['/uploads'] as const

/** OpenAPI-derived API roots plus static mounts needed for local SPA + API. */
export function collectDevProxyPrefixes(paths: Iterable<string>): string[] {
  return [...new Set([...collectOpenApiProxyPrefixes(paths), ...EXTRA_DEV_PROXY_PREFIXES])].sort()
}
