import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render } from '@testing-library/react'
import { act, createElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const authState = vi.hoisted(() => ({
  me: { id: 'user-1' },
  status: 'authed',
}))

vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => authState }))
vi.mock('@/lib/supabaseClient', () => ({ getSupabaseAccessToken: vi.fn() }))
vi.mock('@/shared/api/runtime', () => ({
  getApiBaseUrl: () => 'http://localhost:8000',
  isLocalAppMode: () => true,
}))
vi.mock('@/shared/api/websocket', () => ({
  VESTRY_WS_SUBPROTOCOL: 'vestry.v2',
  apiWebSocketUrl: (path: string) => `ws://localhost${path}`,
}))

import { invalidateChatSessionList } from '@/features/chat/sessionListLifecycle'
import { AutomationUpdatesBridge, applyAutomationUpdatesMessage } from './AutomationUpdatesBridge'
import { automationKeys } from './hooks'
import { toast } from 'sonner'

vi.mock('sonner', () => ({ toast: { info: vi.fn(), error: vi.fn(), dismiss: vi.fn() } }))

class MockSocket {
  static instances: MockSocket[] = []
  static OPEN = 1
  static CONNECTING = 0
  readyState = MockSocket.CONNECTING
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  onclose: (() => void) | null = null
  close = vi.fn(() => this.onclose?.())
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
  it('closes the old account connection on switching and never reconnects after logout', async () => {
    vi.useFakeTimers()
    const queryClient = new QueryClient()
    const bridge = () => createElement(QueryClientProvider, { client: queryClient }, createElement(AutomationUpdatesBridge))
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
    const rendered = render(createElement(QueryClientProvider, { client: queryClient }, createElement(AutomationUpdatesBridge)))
    await act(async () => Promise.resolve())
    const socket = MockSocket.instances[0]!
    socket.open()
    expect(JSON.parse(socket.send.mock.calls[0]![0])).toMatchObject({ online: true })
    online = false
    await act(async () => window.dispatchEvent(new Event('offline')))
    expect(JSON.parse(socket.send.mock.calls.at(-1)![0])).toEqual({ type: 'background_work_activity', online: false })
    expect(toast.info).toHaveBeenCalledOnce()
    expect(toast.error).not.toHaveBeenCalled()
    online = true
    await act(async () => window.dispatchEvent(new Event('online')))
    expect(JSON.parse(socket.send.mock.calls.at(-1)![0])).toEqual({ type: 'background_work_activity', online: true })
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
      createElement(
        QueryClientProvider,
        { client: queryClient },
        createElement(AutomationUpdatesBridge)
      )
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

    await applyAutomationUpdatesMessage(queryClient, {
      schema_version: 1,
      event: 'automation_projection_changed',
      automation_id: '11111111-1111-4111-8111-111111111111',
      updated_at: '2026-08-14T12:00:00Z',
    })

    expect(invalidate).toHaveBeenCalledWith({ queryKey: automationKeys.list() })
    expect(invalidate).toHaveBeenCalledWith({ queryKey: automationKeys.unreadRunCount() })
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: automationKeys.detail('11111111-1111-4111-8111-111111111111'),
    })
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: automationKeys.runs('11111111-1111-4111-8111-111111111111'),
    })
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: automationKeys.memory('11111111-1111-4111-8111-111111111111'),
    })
  })

  it('refreshes every run cache after reconnect', async () => {
    const queryClient = new QueryClient()
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries').mockResolvedValue()

    await applyAutomationUpdatesMessage(queryClient, {
      schema_version: 1,
      event: 'automation_updates_ready',
    })

    expect(invalidate).toHaveBeenCalledExactlyOnceWith({ queryKey: automationKeys.all })
  })

  it('closes a half-open socket when typed heartbeats stop arriving', async () => {
    vi.useFakeTimers()
    const queryClient = new QueryClient()
    render(
      createElement(
        QueryClientProvider,
        { client: queryClient },
        createElement(AutomationUpdatesBridge)
      )
    )
    await act(async () => Promise.resolve())
    const socket = MockSocket.instances[0]
    expect(socket).toBeDefined()
    socket?.open()

    await act(async () => vi.advanceTimersByTimeAsync(40_000))
    socket?.emit({ schema_version: 1, event: 'automation_updates_heartbeat' })
    await act(async () => vi.advanceTimersByTimeAsync(20_000))
    expect(socket?.close).not.toHaveBeenCalled()

    await act(async () => vi.advanceTimersByTimeAsync(35_000))
    expect(socket?.close).toHaveBeenCalledOnce()
  })
})
