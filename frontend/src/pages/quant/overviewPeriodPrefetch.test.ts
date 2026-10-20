import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { afterEach, expect, it, vi } from 'vitest'
import { prefetchOverviewRangeData } from '@/components/transactions/api'
import { prefetchOverviewPresetData } from './overviewPeriodPrefetch'

vi.mock('@/components/transactions/api', () => ({ prefetchOverviewRangeData: vi.fn().mockResolvedValue(undefined) }))
afterEach(() => vi.clearAllMocks())

function foregroundRead(client: QueryClient) {
  let finish!: () => void
  const pending = new Promise<void>(resolve => { finish = resolve })
  const observer = new QueryObserver(client, {
    queryKey: ['visible'], queryFn: async () => { await pending; return {} },
  })
  const unsubscribe = observer.subscribe(() => {})
  return { finish, unsubscribe }
}

it('warms all the same presets after foreground reads settle', async () => {
  const client = new QueryClient()
  const read = foregroundRead(client)
  try {
    const warming = prefetchOverviewPresetData(client, 'Asia/Hong_Kong', 10)
    await new Promise(resolve => setTimeout(resolve, 20))
    expect(prefetchOverviewRangeData).not.toHaveBeenCalled()
    read.finish()
    await warming
    expect(prefetchOverviewRangeData).toHaveBeenCalled()
  } finally {
    read.finish(); read.unsubscribe(); client.clear()
  }
})

it('releases the wait on route cancellation without starting more reads', async () => {
  const client = new QueryClient()
  const read = foregroundRead(client)
  const controller = new AbortController()
  try {
    const warming = prefetchOverviewPresetData(client, 'Asia/Hong_Kong', 10, controller.signal)
    await new Promise(resolve => setTimeout(resolve, 20))
    controller.abort()
    await warming
    expect(prefetchOverviewRangeData).not.toHaveBeenCalled()
  } finally {
    read.finish(); read.unsubscribe(); client.clear()
  }
})
