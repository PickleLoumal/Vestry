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
  MockSocket.instances = []
  vi.stubGlobal('WebSocket', MockSocket as unknown as typeof WebSocket)
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('Automation update cache projection', () => {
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
