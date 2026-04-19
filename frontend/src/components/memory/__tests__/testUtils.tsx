/**
 * Shared test helpers for the curated memory UI.
 *
 * Each test gets a fresh QueryClient (retries disabled — we don't want the
 * happy-path tests to wait for failed retries). The Sonner `<Toaster>`
 * isn't mounted here because none of the assertions look at toast DOM;
 * we only verify the underlying mutation calls and dialog state.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { type RenderResult, render } from '@testing-library/react'
import type { ReactElement } from 'react'

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  })
}

export function renderWithClient(
  ui: ReactElement,
  client: QueryClient = makeQueryClient()
): RenderResult & { client: QueryClient } {
  const result = render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
  return Object.assign(result, { client })
}

/**
 * Build a fetch double that routes by URL substring → handler. Handlers
 * receive `(input, init)` and may be async. Unmatched calls reject so
 * tests fail loudly rather than silently hanging on a TanStack query.
 */
export function makeFetchRouter(
  routes: Array<{
    match: (url: string, init?: RequestInit) => boolean
    handler: (url: string, init?: RequestInit) => Promise<Response> | Response
  }>
): typeof globalThis.fetch {
  return (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input.toString()
    const route = routes.find((r) => r.match(url, init))
    if (!route) throw new Error(`unmocked fetch: ${init?.method ?? 'GET'} ${url}`)
    return route.handler(url, init)
  }) as typeof globalThis.fetch
}

export function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

/**
 * adminClient passes a Headers object through to fetch. Reading a value
 * back portably means going through .get() rather than indexing.
 */
export function getHeader(init: RequestInit | undefined, name: string): string | null {
  const raw = init?.headers
  if (!raw) return null
  if (raw instanceof Headers) return raw.get(name)
  if (Array.isArray(raw)) {
    const found = raw.find(([k]) => k.toLowerCase() === name.toLowerCase())
    return found ? found[1] : null
  }
  const obj = raw as Record<string, string>
  for (const [k, v] of Object.entries(obj)) {
    if (k.toLowerCase() === name.toLowerCase()) return v
  }
  return null
}
