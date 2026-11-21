import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { useTransaction } from '@/components/transactions/api'
import { captureTelemetryError } from '@/lib/telemetry'
import { ReadyNotificationPanel } from './ReadyNotificationPanel'
import type { Notification } from '@/shared/api/generated/model'

vi.mock('@/lib/telemetry', () => ({ captureTelemetryError: vi.fn() }))
vi.mock('@/shared/api/runtime', () => ({
  getApiBaseUrl: () => 'http://127.0.0.1:58512',
  isLocalAppMode: () => true,
}))

const clients: QueryClient[] = []
function client() {
  const value = new QueryClient({
    defaultOptions: { queries: { retry: 1, retryDelay: 0, staleTime: 60_000 } },
  })
  clients.push(value)
  return value
}
afterEach(() => {
  clients.splice(0).forEach((value) => value.clear())
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

function Detail({ id }: { id: string }) {
  const query = useTransaction(id)
  return (
    <div>
      {query.isPending && <span data-notification-detail-loading />}
      {query.isError ? 'Read failed' : (query.data?.description ?? 'Loading')}
    </div>
  )
}

it('shares an in-flight read and cancels it only after the last detail unmounts', async () => {
  let requestSignal: AbortSignal | null | undefined
  const fetch = vi.fn(
    (_url: string, init: RequestInit) =>
      new Promise<Response>((_resolve, reject) => {
        requestSignal = init.signal
        requestSignal?.addEventListener('abort', () => reject(requestSignal?.reason))
      })
  )
  vi.stubGlobal('fetch', fetch)
  const queryClient = client()
  const view = (two: boolean) => (
    <QueryClientProvider client={queryClient}>
      <Detail id="shared" />
      {two && <Detail id="shared" />}
    </QueryClientProvider>
  )
  const rendered = render(view(true))
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1))
  expect(requestSignal).toBeInstanceOf(AbortSignal)
  rendered.rerender(view(false))
  expect(requestSignal?.aborted).toBe(false)
  rendered.unmount()
  expect(requestSignal?.aborted).toBe(true)
  await act(async () => {})
  expect(captureTelemetryError).not.toHaveBeenCalled()
})

it('cancels a superseded pending notification without fetching the promoted detail twice', async () => {
  let discardedSignal: AbortSignal | null | undefined
  const fetch = vi.fn((url: string, init: RequestInit) => {
    if (url.endsWith('/discarded'))
      return new Promise<Response>((_resolve, reject) => {
        discardedSignal = init.signal
        discardedSignal?.addEventListener('abort', () => reject(discardedSignal?.reason))
      })
    return Promise.resolve(new Response(JSON.stringify({ description: url.split('/').at(-1) })))
  })
  vi.stubGlobal('fetch', fetch)
  const queryClient = client()
  const entries = ['first', 'discarded', 'last'].map(
    (id, index) =>
      ({
        id: index + 1,
        href: id,
      }) as Notification
  )
  const panel = (item: Notification) => (
    <QueryClientProvider client={queryClient}>
      <ReadyNotificationPanel item={item}>
        {(entry) => <Detail id={entry.href} />}
      </ReadyNotificationPanel>
    </QueryClientProvider>
  )
  const rendered = render(panel(entries[0]))
  await waitFor(() =>
    expect(screen.getByText('first').parentElement).not.toHaveAttribute('aria-hidden')
  )
  rendered.rerender(panel(entries[1]))
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
  rendered.rerender(panel(entries[2]))
  await waitFor(() =>
    expect(screen.getByText('last').parentElement).not.toHaveAttribute('aria-hidden')
  )
  expect(discardedSignal?.aborted).toBe(true)
  expect(fetch).toHaveBeenCalledTimes(3)
  expect(captureTelemetryError).not.toHaveBeenCalled()
})

it('retains a failed-attempt diagnostic even when the one automatic retry succeeds', async () => {
  const fetch = vi
    .fn()
    .mockRejectedValueOnce(new TypeError('Failed to fetch'))
    .mockResolvedValueOnce(new Response(JSON.stringify({ description: 'Recovered' })))
  vi.stubGlobal('fetch', fetch)
  render(
    <QueryClientProvider client={client()}>
      <Detail id="retry" />
    </QueryClientProvider>
  )
  expect(await screen.findByText('Recovered')).toBeInTheDocument()
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(captureTelemetryError).toHaveBeenCalledTimes(1)
  expect(captureTelemetryError).toHaveBeenCalledWith(
    expect.any(TypeError),
    'api_request_failed',
    expect.objectContaining({ stage: 'transport' }),
    []
  )
})
