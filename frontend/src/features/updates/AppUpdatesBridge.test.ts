import { QueryClient, QueryClientProvider, QueryObserver } from '@tanstack/react-query'
import { cleanup, render } from '@testing-library/react'
import { act, createElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const authState = vi.hoisted(() => ({
  me: { id: 'user-1' },
  status: 'authed',
}))

vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => authState }))
const authChanges = vi.hoisted(() => ({
  onAuthStateChange: vi.fn(),
  unsubscribe: vi.fn(),
  getAccess: vi.fn(),
  local: vi.fn(() => true),
}))
vi.mock('@/lib/supabaseClient', () => ({
  supabase: { auth: { onAuthStateChange: authChanges.onAuthStateChange } },
  getSupabaseAccessContext: authChanges.getAccess,
}))
vi.mock('@/shared/api/runtime', () => ({
  getApiBaseUrl: () => 'http://localhost:8000',
  isLocalAppMode: authChanges.local,
  isLocalApiBaseUrl: () => true,
}))
vi.mock('@/shared/api/websocket', () => ({
  VESTRY_WS_SUBPROTOCOL: 'vestry.v2',
  apiWebSocketUrl: (path: string) => `ws://localhost${path}`,
}))

import { automationKeys } from '@/features/automations/hooks'
import { invalidateChatSessionList } from '@/features/chat/sessionListLifecycle'
import { captureTelemetryError } from '@/lib/telemetry'
import { userClient } from '@/lib/userClient'
import { toast } from 'sonner'
import { AppUpdatesBridge, applyAppUpdatesMessage } from './AppUpdatesBridge'

vi.mock('sonner', () => ({ toast: { info: vi.fn(), error: vi.fn(), dismiss: vi.fn() } }))
vi.mock('@/lib/telemetry', () => ({ captureTelemetryError: vi.fn() }))

class MockSocket {
  static instances: MockSocket[] = []
  static OPEN = 1
  static CONNECTING = 0
  readyState = MockSocket.CONNECTING
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onclose: ((event: { code: number }) => void) | null = null
  close = vi.fn((code = 1000) => this.onclose?.({ code }))
  send = vi.fn()

  constructor(
    readonly url: string,
    readonly protocols?: string[]
  ) {
    MockSocket.instances.push(this)
  }

  open() {
    this.readyState = MockSocket.OPEN
    this.onopen?.()
  }

  emit(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) })
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  authChanges.local.mockReturnValue(true)
  authChanges.onAuthStateChange.mockReturnValue({
    data: { subscription: { unsubscribe: authChanges.unsubscribe } },
  })
  authState.me = { id: 'user-1' }
  authState.status = 'authed'
  MockSocket.instances = []
  vi.stubGlobal('WebSocket', MockSocket as unknown as typeof WebSocket)
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('Automation update cache projection', () => {
  it.each([4401, 4500, 1011])('only retries transient close codes (%s)', async code => {
    vi.useFakeTimers()
    render(createElement(QueryClientProvider, { client: new QueryClient() }, createElement(AppUpdatesBridge)))
    await act(async () => Promise.resolve())
    const socket = MockSocket.instances[0]!
    socket.open()
    socket.onclose?.({ code })
    await act(async () => vi.advanceTimersByTimeAsync(30_000))
    expect(MockSocket.instances).toHaveLength(code === 1011 ? 2 : 1)
    expect(captureTelemetryError).not.toHaveBeenCalled()
  })
  it.each(['before rejection', 'after rejection'] as const)(
    'resubscribes once when the same owner rotates credentials %s', async (timing) => {
      vi.useFakeTimers()
      authChanges.local.mockReturnValue(false)
      authChanges.getAccess.mockResolvedValue({ userId: 'user-1', accessToken: 'old' })
      const view = render(
        createElement(QueryClientProvider, { client: new QueryClient() }, createElement(AppUpdatesBridge))
      )
      await act(async () => {})
      const socket = MockSocket.instances[0]!
      const [notify] = authChanges.onAuthStateChange.mock.calls[0]!
      const rotate = (id: string, access_token: string) =>
        notify('TOKEN_REFRESHED', { user: { id }, access_token })
      socket.open()
      expect(JSON.parse(socket.send.mock.calls[0]![0])).toMatchObject({ access_token: 'old' })
      if (timing === 'after rejection') {
        socket.close(4401)
        rotate('other-owner', 'new')
        rotate('user-1', 'old')
        window.dispatchEvent(new Event('online'))
        await act(async () => vi.advanceTimersByTimeAsync(30_000))
        expect(MockSocket.instances).toHaveLength(1)
      }
      authChanges.getAccess.mockResolvedValue({ userId: 'user-1', accessToken: 'new' })
      rotate('user-1', 'new')
      rotate('user-1', 'new')
      if (timing === 'before rejection') {
        await act(async () => vi.advanceTimersByTimeAsync(1000))
        expect(MockSocket.instances).toHaveLength(1)
        socket.close(4401)
      }
      await act(async () => vi.advanceTimersByTimeAsync(1000))
      expect(MockSocket.instances).toHaveLength(2)
      MockSocket.instances[1]!.open()
      expect(JSON.parse(MockSocket.instances[1]!.send.mock.calls[0]![0])).toMatchObject({ access_token: 'new' })
      view.unmount()
      expect(authChanges.unsubscribe).toHaveBeenCalledOnce()
    }
  )

  it('reports a broken wire contract once per closing socket and ignores an ordinary disconnect', async () => {
    vi.useFakeTimers()
    const client = new QueryClient()
    render(createElement(QueryClientProvider, { client }, createElement(AppUpdatesBridge)))
    await act(async () => Promise.resolve())
    let socket = MockSocket.instances[0]!
    socket.open()
    socket.onclose?.({ code: 1006 })
    expect(captureTelemetryError).not.toHaveBeenCalled()
    await act(async () => vi.advanceTimersByTimeAsync(1_000))
    socket = MockSocket.instances[1]!
    socket.open()
    for (let i = 0; i < 100; i++) socket.onmessage?.({ data: 'private-invalid-JSON' })
    expect(captureTelemetryError).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ name: 'SyntaxError', message: 'Invalid JSON from /updates/ws' }),
      'app_updates_protocol_invalid',
      { api_route: '/updates/ws' },
    )
    expect(socket.close).toHaveBeenCalledOnce()
  })

  it('reports a synchronous socket configuration failure', async () => {
    const error = new DOMException('Invalid socket URL', 'SyntaxError')
    vi.stubGlobal('WebSocket', class { constructor() { throw error } })
    render(createElement(QueryClientProvider, { client: new QueryClient() }, createElement(AppUpdatesBridge)))
    await act(async () => Promise.resolve())
    expect(captureTelemetryError).toHaveBeenCalledExactlyOnceWith(error, 'app_updates_connect_failed', { api_route: '/updates/ws' })
  })

  it('accepts the offset timestamps sent by PostgreSQL without reconnecting', async () => {
    const client = new QueryClient()
    const invalidate = vi.spyOn(client, 'invalidateQueries').mockResolvedValue()
    render(createElement(QueryClientProvider, { client }, createElement(AppUpdatesBridge)))
    await act(async () => Promise.resolve())
    const socket = MockSocket.instances[0]!
    socket.open()
    await act(async () => socket.emit({
      schema_version: 1,
      event: 'automation_projection_changed',
      automation_id: '11111111-1111-4111-8111-111111111111',
      updated_at: '2026-10-22T05:50:24.520849+08:00',
    }))
    expect(socket.close).not.toHaveBeenCalled()
    expect(invalidate).toHaveBeenCalledWith({ queryKey: automationKeys.runLists() })
  })

  it('closes the old account connection on switching and never reconnects after logout', async () => {
    vi.useFakeTimers()
    const queryClient = new QueryClient()
    const bridge = () =>
      createElement(QueryClientProvider, { client: queryClient }, createElement(AppUpdatesBridge))
    const rendered = render(bridge())
    await act(async () => Promise.resolve())
    const first = MockSocket.instances[0]!
    first.open()
    authState.me = { id: 'user-2' }
    rendered.rerender(bridge())
    await act(async () => Promise.resolve())
    expect(first.close).toHaveBeenCalledOnce()
    expect(MockSocket.instances).toHaveLength(2)
    const second = MockSocket.instances[1]!
    second.open()
    authState.status = 'unauthed'
    rendered.rerender(bridge())
    expect(second.close).toHaveBeenCalledOnce()
    await act(async () => vi.advanceTimersByTimeAsync(60_000))
    window.dispatchEvent(new Event('online'))
    expect(MockSocket.instances).toHaveLength(2)
  })

  it('reports offline as waiting, resumes once online, and removes activity listeners', async () => {
    let online = true
    vi.spyOn(navigator, 'onLine', 'get').mockImplementation(() => online)
    const queryClient = new QueryClient()
    const rendered = render(
      createElement(QueryClientProvider, { client: queryClient }, createElement(AppUpdatesBridge))
    )
    await act(async () => Promise.resolve())
    const socket = MockSocket.instances[0]!
    socket.open()
    expect(JSON.parse(socket.send.mock.calls[0]![0])).toMatchObject({ online: true })
    online = false
    await act(async () => window.dispatchEvent(new Event('offline')))
    expect(JSON.parse(socket.send.mock.calls.at(-1)![0])).toEqual({
      type: 'background_work_activity',
      online: false,
    })
    expect(toast.info).toHaveBeenCalledOnce()
    expect(toast.error).not.toHaveBeenCalled()
    online = true
    await act(async () => window.dispatchEvent(new Event('online')))
    expect(JSON.parse(socket.send.mock.calls.at(-1)![0])).toEqual({
      type: 'background_work_activity',
      online: true,
    })
    expect(toast.dismiss).toHaveBeenCalledWith('background-work-offline')
    rendered.unmount()
    const count = socket.send.mock.calls.length
    window.dispatchEvent(new Event('offline'))
    expect(socket.send.mock.calls).toHaveLength(count)
    vi.restoreAllMocks()
  })

  it('refreshes unread and run caches after a chat is read and removes the listener on unmount', async () => {
    const queryClient = new QueryClient()
    const key = automationKeys.runs('automation-1')
    queryClient.setQueryData(automationKeys.unreadRunCount(), {
      count: 5,
      by_automation: { 'automation-1': 5 },
    })
    queryClient.setQueryData(key, [{ read_state: { is_unread: true } }])
    const rendered = render(
      createElement(QueryClientProvider, { client: queryClient }, createElement(AppUpdatesBridge))
    )
    await act(async () => {
      invalidateChatSessionList()
    })
    expect(queryClient.getQueryState(automationKeys.unreadRunCount())?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true)
    rendered.unmount()
    queryClient.setQueryData(automationKeys.unreadRunCount(), { count: 0, by_automation: {} })
    invalidateChatSessionList()
    expect(queryClient.getQueryState(automationKeys.unreadRunCount())?.isInvalidated).toBe(false)
  })

  it('invalidates the canonical run, roster, and unread queries', async () => {
    const queryClient = new QueryClient()
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries').mockResolvedValue()

    await applyAppUpdatesMessage(
      queryClient,
      {
        schema_version: 1,
        event: 'automation_projection_changed',
        automation_id: '11111111-1111-4111-8111-111111111111',
        updated_at: '2026-08-14T12:00:00Z',
      },
      'user-1'
    )

    expect(invalidate).toHaveBeenCalledWith({ queryKey: automationKeys.list() })
    expect(invalidate).toHaveBeenCalledWith({ queryKey: automationKeys.runLists() })
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: automationKeys.detail('11111111-1111-4111-8111-111111111111'),
    })
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: automationKeys.memory('11111111-1111-4111-8111-111111111111'),
    })
  })

  it('refreshes every run cache after reconnect', async () => {
    const queryClient = new QueryClient()
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries').mockResolvedValue()

    await applyAppUpdatesMessage(
      queryClient,
      {
        schema_version: 1,
        event: 'app_updates_ready',
      },
      'user-1'
    )

    expect(invalidate).toHaveBeenCalledWith({ queryKey: automationKeys.all })
    expect(invalidate).toHaveBeenCalledWith(
      expect.objectContaining({ queryKey: ['notifications', 'user-1'] }),
      { throwOnError: true }
    )
  })

  it('closes a half-open socket when typed heartbeats stop arriving', async () => {
    vi.useFakeTimers()
    const queryClient = new QueryClient()
    render(
      createElement(QueryClientProvider, { client: queryClient }, createElement(AppUpdatesBridge))
    )
    await act(async () => Promise.resolve())
    const socket = MockSocket.instances[0]
    expect(socket).toBeDefined()
    socket?.open()

    await act(async () => vi.advanceTimersByTimeAsync(40_000))
    socket?.emit({ schema_version: 1, event: 'app_updates_heartbeat' })
    await act(async () => vi.advanceTimersByTimeAsync(20_000))
    expect(socket?.close).not.toHaveBeenCalled()

    await act(async () => vi.advanceTimersByTimeAsync(35_000))
    expect(socket?.close).toHaveBeenCalledOnce()
  })
})

it('routes notification hints only to the authenticated inbox and leaves heartbeat idle', async () => {
  const client = new QueryClient()
  const own = ['notifications', 'user-1', 'count']
  const other = ['notifications', 'user-2', 'count']
  client.setQueryData(own, { unread_count: 0 })
  client.setQueryData(other, { unread_count: 3 })
  await applyAppUpdatesMessage(
    client,
    { schema_version: 1, event: 'notification_projection_changed' },
    'user-1'
  )
  expect(client.getQueryState(own)?.isInvalidated).toBe(true)
  expect(client.getQueryState(other)?.isInvalidated).toBe(false)
  client.setQueryData(own, { unread_count: 1 })
  await applyAppUpdatesMessage(
    client,
    { schema_version: 1, event: 'app_updates_heartbeat' },
    'user-1'
  )
  expect(client.getQueryState(own)?.isInvalidated).toBe(false)
})

it('replaces an initial in-flight snapshot when a committed notification arrives', async () => {
  const { QueryObserver } = await import('@tanstack/react-query')
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  let oldResponse!: (value: number) => void
  const fetcher = vi
    .fn()
    .mockImplementationOnce(
      () =>
        new Promise<number>((resolve) => {
          oldResponse = resolve
        })
    )
    .mockResolvedValue(1)
  const key = ['notifications', 'user-1', 'count']
  const observer = new QueryObserver(client, { queryKey: key, queryFn: fetcher })
  const unsubscribe = observer.subscribe(() => {})
  await applyAppUpdatesMessage(
    client,
    { schema_version: 1, event: 'notification_projection_changed' },
    'user-1'
  )
  oldResponse(0)
  await Promise.resolve()
  expect(client.getQueryData(key)).toBe(1)
  expect(fetcher).toHaveBeenCalledTimes(2)
  unsubscribe()
  client.clear()
})

it('recovers a failed WS-triggered badge refresh through reconnect without opening the inbox', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const key = ['notifications', 'user-1', 'count']
  const fetcher = vi
    .fn()
    .mockImplementationOnce(() => userClient.get('/notifications/count'))
    .mockResolvedValue({ unread_count: 0 })
  const observer = new QueryObserver(client, {
    queryKey: key,
    queryFn: fetcher,
    initialData: { unread_count: 11 },
    staleTime: Infinity,
  })
  const unsubscribe = observer.subscribe(() => {})
  const view = render(
    createElement(QueryClientProvider, { client }, createElement(AppUpdatesBridge))
  )
  await act(async () => Promise.resolve())
  const socket = MockSocket.instances[0]!
  socket.open()
  await act(async () => {
    socket.emit({ schema_version: 1, event: 'notification_projection_changed' })
  })
  expect(client.getQueryData(key)).toEqual({ unread_count: 11 })
  expect(socket.close).toHaveBeenCalledOnce()
  expect(vi.mocked(captureTelemetryError).mock.calls.map(([, code]) => code)).toEqual(['api_request_failed'])
  await act(async () => vi.advanceTimersByTimeAsync(1_000))
  const reconnected = MockSocket.instances[1]!
  reconnected.open()
  await act(async () => reconnected.emit({ schema_version: 1, event: 'app_updates_ready' }))
  expect(client.getQueryData(key)).toEqual({ unread_count: 0 })
  expect(fetcher).toHaveBeenCalledTimes(2)
  fetcher.mockRejectedValueOnce(new Error('a later refresh failed'))
  await act(async () =>
    reconnected.emit({ schema_version: 1, event: 'notification_projection_changed' })
  )
  await act(async () => vi.advanceTimersByTimeAsync(1_000))
  expect(MockSocket.instances).toHaveLength(3)
  expect(vi.mocked(captureTelemetryError).mock.calls.map(([, code]) => code))
    .toEqual(['api_request_failed', 'app_updates_refresh_failed'])
  view.unmount()
  unsubscribe()
  client.clear()
})

it('backs off repeated snapshot failures even when each WebSocket opens successfully', async () => {
  vi.useFakeTimers()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const observer = new QueryObserver(client, {
    queryKey: ['notifications', 'user-1', 'count'],
    queryFn: () => Promise.reject(new Error('snapshot unavailable')),
    initialData: { unread_count: 11 },
    staleTime: Infinity,
  })
  const unsubscribe = observer.subscribe(() => {})
  const view = render(
    createElement(QueryClientProvider, { client }, createElement(AppUpdatesBridge))
  )
  await act(async () => Promise.resolve())
  for (const delay of [1_000, 2_000, 4_000]) {
    const socket = MockSocket.instances.at(-1)!
    socket.open()
    await act(async () => socket.emit({ schema_version: 1, event: 'app_updates_ready' }))
    expect(socket.close).toHaveBeenCalledOnce()
    const before = MockSocket.instances.length
    await act(async () => vi.advanceTimersByTimeAsync(delay - 1))
    expect(MockSocket.instances).toHaveLength(before)
    await act(async () => vi.advanceTimersByTimeAsync(1))
    expect(MockSocket.instances).toHaveLength(before + 1)
  }
  view.unmount()
  unsubscribe()
  client.clear()
})

it('keeps the socket open when a newer hint supersedes an initial snapshot', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const observer = new QueryObserver(client, {
    queryKey: ['notifications', 'user-1', 'count'],
    queryFn: () => new Promise(() => {}),
    staleTime: Infinity,
  })
  const unsubscribe = observer.subscribe(() => {})
  const view = render(
    createElement(QueryClientProvider, { client }, createElement(AppUpdatesBridge))
  )
  await act(async () => Promise.resolve())
  const socket = MockSocket.instances[0]!
  socket.open()
  await act(async () => socket.emit({ schema_version: 1, event: 'app_updates_ready' }))
  await act(async () =>
    socket.emit({ schema_version: 1, event: 'notification_projection_changed' })
  )
  expect(socket.close).not.toHaveBeenCalled()
  view.unmount()
  unsubscribe()
  client.clear()
})

it('does not couple inbox synchronization to a failing immutable detail lookup', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const key = ['notifications', 'user-1', 'count']
  const count = new QueryObserver(client, {
    queryKey: key,
    queryFn: () => Promise.resolve({ unread_count: 0 }),
    initialData: { unread_count: 11 },
    staleTime: Infinity,
  })
  const lookup = vi.fn().mockRejectedValue(new Error('historical detail unavailable'))
  const detail = new QueryObserver(client, {
    queryKey: ['notifications', 'user-1', 'memory-changes', 1],
    queryFn: lookup,
    initialData: [],
    staleTime: Infinity,
  })
  const unsubscribeCount = count.subscribe(() => {})
  const unsubscribeDetail = detail.subscribe(() => {})
  await applyAppUpdatesMessage(
    client,
    { schema_version: 1, event: 'notification_projection_changed' },
    'user-1'
  )
  expect(client.getQueryData(key)).toEqual({ unread_count: 0 })
  expect(lookup).not.toHaveBeenCalled()
  unsubscribeCount()
  unsubscribeDetail()
  client.clear()
})

it('refreshes each active automation projection once per event, including prefix children', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
  const id = '11111111-1111-4111-8111-111111111111'
  const keys = [automationKeys.list(), automationKeys.overview(), automationKeys.unreadRunCount(),
    automationKeys.runs(id), automationKeys.runs('another'), automationKeys.detail(id), automationKeys.memory(id),
    [...automationKeys.runLists(), 'insights', 'user-1']]
  const pending: (() => void)[] = []
  const reads = keys.map(() => vi.fn(() => new Promise<string>((resolve) => pending.push(() => resolve('fresh')))))
  const unsubscribe = keys.map((key, index) => {
    client.setQueryData(key, 'cached')
    return new QueryObserver(client, { queryKey: key, queryFn: reads[index], staleTime: Infinity }).subscribe(() => {})
  })
  try {
    for (let event = 1; event <= 2; event++) {
      const refresh = applyAppUpdatesMessage(client, {
        schema_version: 1, event: 'automation_projection_changed', automation_id: id,
        updated_at: '2026-10-22T05:50:24.520849+08:00',
      }, 'user-1')
      reads.forEach((read) => expect(read).toHaveBeenCalledTimes(event))
      pending.splice(0).forEach((resolve) => resolve())
      await refresh
      keys.forEach((key) => expect(client.getQueryData(key)).toBe('fresh'))
    }
  } finally {
    unsubscribe.forEach((stop) => stop())
    client.clear()
  }
})
