import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  NAVIGATION_GC_TIME,
  NAVIGATION_REQUEST_GRACE,
  prefetchNavigationQuery,
  releaseNavigationQueries,
} from './navigationQuery'

const clients: QueryClient[] = []
function setup(id = 'screen') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  clients.push(client)
  let resolve!: (value: string[]) => void
  let signal!: AbortSignal
  const queryFn = vi.fn((context: { signal: AbortSignal }) => {
    signal = context.signal
    return new Promise<string[]>((done) => {
      resolve = done
    })
  })
  return {
    client,
    options: { queryKey: [id], queryFn, staleTime: 30_000 },
    resolve: (value: string[]) => resolve(value),
    signal: () => signal,
  }
}
afterEach(() => {
  for (const client of clients.splice(0)) {
    releaseNavigationQueries(client)
    client.clear()
  }
  vi.useRealTimers()
})

describe('navigation request retention', () => {
  it('collects inactive cached data after the finite navigation cache window', async () => {
    vi.useFakeTimers()
    const state = setup()
    const done = prefetchNavigationQuery(state.client, state.options)
    state.resolve(['cached row'])
    await done
    await vi.advanceTimersByTimeAsync(NAVIGATION_GC_TIME - 1)
    expect(state.client.getQueryData(state.options.queryKey)).toEqual(['cached row'])
    await vi.advanceTimersByTimeAsync(1)
    expect(state.client.getQueryData(state.options.queryKey)).toBeUndefined()
  })

  it('reuses an in-flight request through page unmount and releases after completion', async () => {
    const state = setup()
    const done = prefetchNavigationQuery(state.client, state.options)
    expect(prefetchNavigationQuery(state.client, state.options)).toBe(done)
    const page = new QueryObserver(state.client, state.options)
    const leave = page.subscribe(() => {})
    leave()
    expect(state.signal().aborted).toBe(false)
    state.resolve(['cached row'])
    await done
    expect(state.options.queryFn).toHaveBeenCalledTimes(1)
    const query = state.client.getQueryCache().find({ queryKey: state.options.queryKey })!
    expect(query.getObserversCount()).toBe(0)
    expect(query.state.data).toEqual(['cached row'])
    await prefetchNavigationQuery(state.client, state.options)
    expect(state.options.queryFn).toHaveBeenCalledTimes(1)
  })

  it('releases an abandoned read at the deadline and permits a fresh request', async () => {
    vi.useFakeTimers()
    const state = setup()
    const done = prefetchNavigationQuery(state.client, state.options)
    const abandoned = state.signal()
    await vi.advanceTimersByTimeAsync(NAVIGATION_REQUEST_GRACE)
    await done
    expect(abandoned.aborted).toBe(true)
    const next = prefetchNavigationQuery(state.client, state.options)
    state.resolve(['new'])
    await next
    expect(state.options.queryFn).toHaveBeenCalledTimes(2)
  })

  it('does not abort the visible page when its retention deadline expires', async () => {
    vi.useFakeTimers()
    const state = setup()
    const done = prefetchNavigationQuery(state.client, state.options)
    const page = new QueryObserver(state.client, state.options)
    const leave = page.subscribe(() => {})
    await vi.advanceTimersByTimeAsync(NAVIGATION_REQUEST_GRACE)
    expect(state.signal().aborted).toBe(false)
    state.resolve(['visible'])
    await done
    leave()
  })

  it('bounds concurrent retained reads and preserves explicit cancellation', async () => {
    const state = setup()
    const signals: AbortSignal[] = []
    for (let i = 0; i < 13; i++) {
      void prefetchNavigationQuery(state.client, {
        queryKey: ['screen', i],
        queryFn: ({ signal }) => {
          signals.push(signal)
          return new Promise<string>(() => {})
        },
      })
    }
    expect(signals[0].aborted).toBe(true)
    expect(signals.slice(1).every((signal) => !signal.aborted)).toBe(true)
    await state.client.cancelQueries()
    state.client.clear()
    expect(signals.every((signal) => signal.aborted)).toBe(true)
    expect(state.client.getQueryCache().getAll()).toHaveLength(0)
  })
})
