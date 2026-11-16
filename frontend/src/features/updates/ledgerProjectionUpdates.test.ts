import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'

vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({}) }))
vi.mock('@/lib/supabaseClient', () => ({ getSupabaseAccessToken: vi.fn() }))
vi.mock('@/shared/api/runtime', () => ({
  getApiBaseUrl: () => 'http://localhost',
  isLocalAppMode: () => true,
}))
vi.mock('@/shared/api/websocket', () => ({
  VESTRY_WS_SUBPROTOCOL: 'vestry.v2',
  apiWebSocketUrl: (path: string) => path,
}))
vi.mock('sonner', () => ({
  toast: { info: vi.fn(), error: vi.fn(), dismiss: vi.fn() },
}))
import { applyAppUpdatesMessage } from './AppUpdatesBridge'
import { invalidateLedgerDerivedQueries, transactionKeys } from '@/components/transactions/api'
import { subscriptionKeys } from '@/components/subscriptions/queryKeys'
import { installmentKeys } from '@/components/installments/queryKeys'

const ledgerKeys = [
  transactionKeys.list({}),
  transactionKeys.detail('payment'),
  subscriptionKeys.list(false, '2026-11-15'),
  installmentKeys.list(),
]
const ledgerUpdate = {
  schema_version: 1,
  event: 'ledger_projection_changed',
  ledger_id: '00000000-0000-0000-0000-000000000001',
  recurring_changed: true,
} as const

it.each([ledgerUpdate, { schema_version: 1, event: 'app_updates_ready' } as const])(
  'refreshes all financial projections after $event, including restored connections',
  async (message) => {
    const client = new QueryClient({
      defaultOptions: { queries: { staleTime: Infinity } },
    })
    for (const key of ledgerKeys) client.setQueryData(key, { old: true })
    await applyAppUpdatesMessage(client, message, 'owner')
    for (const key of ledgerKeys) expect(client.getQueryState(key)?.isInvalidated).toBe(true)
    client.clear()
  }
)

it('reading a notification refreshes only its inbox, not the ledger', async () => {
  const client = new QueryClient()
  for (const key of ledgerKeys) client.setQueryData(key, { old: true })
  const inbox = ['notifications', 'owner', 'list']
  client.setQueryData(inbox, {})
  await applyAppUpdatesMessage(
    client,
    { schema_version: 1, event: 'notification_projection_changed' },
    'owner'
  )
  expect(client.getQueryState(inbox)?.isInvalidated).toBe(true)
  for (const key of ledgerKeys) expect(client.getQueryState(key)?.isInvalidated).toBe(false)
  client.clear()
})

it('transaction writes use the same detail cache invalidation owner', async () => {
  const client = new QueryClient()
  const detail = transactionKeys.detail('payment')
  client.setQueryData(detail, { amount: 10 })
  await invalidateLedgerDerivedQueries(client)
  expect(client.getQueryState(detail)?.isInvalidated).toBe(true)
  client.clear()
})

it('keeps a permanent detail read error in its query without rejecting the WS refresh', async () => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  const key = transactionKeys.detail('deleted-payment')
  const failure = Object.assign(new Error('Transaction not found'), {
    status: 404,
  })
  const observer = new QueryObserver(client, {
    queryKey: key,
    queryFn: async () => {
      throw failure
    },
  })
  const unsubscribe = observer.subscribe(() => {})
  try {
    for (const message of [
      ledgerUpdate,
      { schema_version: 1, event: 'app_updates_ready' } as const,
    ]) {
      await expect(applyAppUpdatesMessage(client, message, 'owner')).resolves.not.toBeInstanceOf(
        Error
      )
      expect(client.getQueryState(key)?.error).toBe(failure)
    }
  } finally {
    unsubscribe()
    client.clear()
  }
})
