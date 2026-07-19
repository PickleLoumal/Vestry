/** Derive stable first-segment proxy keys from the generated FastAPI contract. */
export function collectOpenApiProxyPrefixes(paths: Iterable<string>): string[] {
  const prefixes = new Set<string>()

  for (const apiPath of paths) {
    if (!apiPath.startsWith('/') || apiPath === '/') continue
    const nextSlash = apiPath.indexOf('/', 1)
    prefixes.add(nextSlash === -1 ? apiPath : apiPath.slice(0, nextSlash))
  }

  return [...prefixes].sort()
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
