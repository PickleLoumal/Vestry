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
