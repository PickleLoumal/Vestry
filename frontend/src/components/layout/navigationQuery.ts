import {
  type FetchQueryOptions,
  type QueryClient,
  type QueryKey,
  QueryObserver,
  hashKey,
} from '@tanstack/react-query'

export const NAVIGATION_GC_TIME = 10 * 60_000
export const NAVIGATION_REQUEST_GRACE = 10_000
const MAX_PENDING_NAVIGATION_QUERIES = 12
const pending = new WeakMap<
  QueryClient,
  Map<string, { done: Promise<void>; release: () => void }>
>()

/** Keep only an intended first-screen request alive briefly across route unmounts.
 * A disabled observer retains the in-flight read without starting a second fetch
 * or triggering refetch-on-focus. Normal cancellation resumes after the deadline.
 */
export function prefetchNavigationQuery<T, K extends QueryKey>(
  client: QueryClient,
  options: FetchQueryOptions<T, Error, T, K>
) {
  let requests = pending.get(client)
  if (!requests) {
    requests = new Map()
    pending.set(client, requests)
  }
  const key = hashKey(options.queryKey)
  const existing = requests.get(key)
  if (existing) return existing.done

  const retainedOptions = { ...options, gcTime: NAVIGATION_GC_TIME }
  const done = client.prefetchQuery(retainedOptions)
  if (client.getQueryState(options.queryKey)?.fetchStatus === 'idle') return done
  if (requests.size >= MAX_PENDING_NAVIGATION_QUERIES) requests.values().next().value?.release()
  const observer = new QueryObserver(client, { ...retainedOptions, enabled: false })
  const unsubscribe = observer.subscribe(() => {})
  let released = false
  const release = () => {
    if (released) return
    released = true
    clearTimeout(timer)
    unsubscribe()
    if (requests.get(key) === entry) requests.delete(key)
  }
  const timer = setTimeout(release, NAVIGATION_REQUEST_GRACE)
  const entry = { done: Promise.resolve(), release }
  requests.set(key, entry)
  entry.done = done.finally(release)
  return entry.done
}

export function releaseNavigationQueries(client: QueryClient) {
  for (const entry of pending.get(client)?.values() ?? []) entry.release()
  pending.delete(client)
}
