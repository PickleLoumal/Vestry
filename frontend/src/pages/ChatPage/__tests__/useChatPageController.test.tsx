/**
 * useChatPageController (VES-168 event-sourcing rewrite).
 *
 * The controller is now a pure subscriber to the resident
 * {@link ChatTranscriptStore} exposed by {@link ChatStreamProvider}. It no
 * longer REST-loads history on mount — transcripts arrive via WS replay — and,
 * critically, switching/creating/deleting sessions must NOT interrupt an
 * in-flight server run (`b-no-session-switch-interrupt`).
 */

import 'fake-indexeddb/auto'

import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import type { CanonicalChatNotification } from '@/shared/api/ws'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, useLocation, useNavigate } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MODEL_STORAGE_KEY, SESSION_STORAGE_KEY, scopedChatStorageKey } from '../chatStreamUtils'

const mocks = vi.hoisted(() => ({
  customFetch: vi.fn(),
  requestBetaFeedback: vi.fn(),
  requestScrollToActiveMessage: vi.fn(),
  scrollTranscriptToBottom: vi.fn(),
  handleScroll: vi.fn(),
  invalidateLedgerDerivedQueries: vi.fn(),
}))

vi.mock('@/lib/betaFeedback', () => ({ requestBetaFeedback: mocks.requestBetaFeedback }))

const authMocks = vi.hoisted(() => ({
  state: {
    me: { id: 'user-1', username: 'user-1', displayName: null },
    status: 'authed',
  },
}))

const chatPreferenceMocks = vi.hoisted(() => ({ defaultModeId: 'glm-5.2-effort-high' }))
vi.mock('../useChatModelPreferences', () => ({
  useChatModelPreferences: () => ({ preferences: chatPreferenceMocks }),
}))

class TestBroadcastChannel {
  private static readonly channels = new Map<string, Set<TestBroadcastChannel>>()
  onmessage: ((event: MessageEvent) => void) | null = null

  constructor(private readonly name: string) {
    const channels = TestBroadcastChannel.channels.get(name) ?? new Set()
    channels.add(this)
    TestBroadcastChannel.channels.set(name, channels)
  }

  postMessage(data: unknown): void {
    for (const channel of TestBroadcastChannel.channels.get(this.name) ?? []) {
      if (channel !== this) channel.onmessage?.({ data } as MessageEvent)
    }
  }

  addEventListener(_type: 'message', listener: (event: MessageEvent) => void): void {
    this.onmessage = listener
  }

  removeEventListener(_type: 'message', listener: (event: MessageEvent) => void): void {
    if (this.onmessage === listener) this.onmessage = null
  }

  close(): void {
    TestBroadcastChannel.channels.get(this.name)?.delete(this)
  }

  static reset(): void {
    TestBroadcastChannel.channels.clear()
  }
}

const FakeApiError = vi.hoisted(
  () =>
    class extends Error {
      constructor(
        public status: number,
        public body: unknown
      ) {
        super('api-error')
      }
    }
)

vi.mock('@/shared/api', () => ({
  customFetch: mocks.customFetch,
  // biome-ignore lint/style/useNamingConvention: mock must match exported class.
  ApiError: FakeApiError,
}))

vi.mock('@/shared/api/chatAttachments', () => ({
  discardChatAttachment: vi.fn().mockResolvedValue(undefined),
  discardChatAttachments: vi.fn().mockResolvedValue(undefined),
}))

vi.mock('@/components/transactions/api', () => ({
  invalidateLedgerDerivedQueries: mocks.invalidateLedgerDerivedQueries,
}))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => authMocks.state,
}))

vi.mock('../chatModelSelection', () => ({
  // Mirror the canonical GLM profiles used by these controller tests.
  // biome-ignore lint/style/useNamingConvention: mock must match the exported constant.
  DEFAULT_CHAT_MODEL_ID: 'glm-5.2-effort-high',
  isAllowedChatModelId: (modelId: string) =>
    /^glm-5\.2-effort-(none|high|max)$/.test(modelId) || /^glm-5\.1(?:-thinking)?$/.test(modelId),
  chatModelReasoningEffort: (modelId: string) =>
    modelId.includes('max') ? 'max' : modelId.includes('high') ? 'high' : 'off',
  getModelById: (modelId: string) => ({
    id: modelId,
    provider: modelId.startsWith('gemini') ? 'gemini' : modelId.startsWith('glm') ? 'glm' : 'xai',
    providerModel: modelId.startsWith('glm-5.1') ? 'glm-5.1' : 'glm-5.2',
  }),
}))

vi.mock('../useChatScroll', () => ({
  useChatScroll: () => ({
    activeMessageRef: { current: null },
    messagesEndRef: { current: null },
    tailSpacerRef: { current: null },
    scrollContainerRef: { current: null },
    handleScroll: mocks.handleScroll,
    handleUserScrollIntent: vi.fn(),
    requestScrollToActiveMessage: mocks.requestScrollToActiveMessage,
    scrollTranscriptToBottom: mocks.scrollTranscriptToBottom,
  }),
}))

const wsMocks = vi.hoisted(() => {
  class FakeChatWsClient {
    static latest: FakeChatWsClient | null = null
    handlers: Record<string, (...args: unknown[]) => void> = {}
    constructor() {
      FakeChatWsClient.latest = this
    }
    setHandlers(handlers: Record<string, (...args: unknown[]) => void>) {
      this.handlers = handlers
    }
    sessionId = 's'
    connect = vi.fn(async (sessionId: string, _afterSeq?: number) => {
      this.sessionId = sessionId
    })
    close = vi.fn()
    send = vi.fn()
    request = vi.fn(async (request: Record<string, unknown>) => {
      this.send(request)
      if (request.method === 'turn/start') {
        return {
          turn: {
            id: 'server-turn-id',
            items: [],
            error: null,
            status: 'inProgress',
            startedAt: null,
            completedAt: null,
          },
        }
      }
      return {}
    })
    getLastSeq = vi.fn(() => 0)
    resetSessionSeq = vi.fn()
    resetAllSessionState = vi.fn()
    canonicalSeq = 0

    emitSidecar(envelope: RuntimeEnvelope) {
      this.handlers.onSidecarEnvelope?.(envelope)
    }
    emitCanonical(message: CanonicalChatNotification, globalSeq = ++this.canonicalSeq) {
      this.canonicalSeq = Math.max(this.canonicalSeq, globalSeq)
      this.handlers.onCanonicalNotification?.(message, globalSeq)
    }
    replayComplete(seq = 0) {
      return this.handlers.onReplayComplete?.(seq)
    }
  }
  return { FakeChatWsClient }
})

vi.mock('@/shared/api/ws', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match exported class.
  ChatWsClient: wsMocks.FakeChatWsClient,
  // biome-ignore lint/style/useNamingConvention: mock must match exported class.
  ChatWsRequestError: class ChatWsRequestError extends Error {
    constructor(
      public code: string,
      message: string
    ) {
      super(message)
    }
  },
}))

// Imported after the ws mock so the provider picks up the fake client.
import { ChatStreamProvider, useChatStream } from '@/components/chat/ChatStreamProvider'

const env = (event: RuntimeStreamEvent, globalSeq = 2): RuntimeEnvelope => ({ globalSeq, event })

const turnStarted = (runId: string): CanonicalChatNotification => ({
  type: 'turn/started',
  threadId: 's',
  turn: {
    id: runId,
    items: [],
    itemsView: 'notLoaded',
    error: null,
    status: 'inProgress',
    startedAt: null,
    completedAt: null,
    durationMs: null,
  },
})

const userItemStarted = (runId: string, input: string): CanonicalChatNotification => ({
  type: 'item/started',
  threadId: 's',
  turnId: runId,
  startedAtMs: 0,
  item: {
    type: 'userMessage',
    id: `${runId}:user`,
    clientId: null,
    content: [{ type: 'text', text: input }],
  },
})

const agentItemStarted = (runId: string): CanonicalChatNotification => ({
  type: 'item/started',
  threadId: 's',
  turnId: runId,
  startedAtMs: 1,
  item: {
    type: 'agentMessage',
    id: `${runId}:assistant`,
    text: '',
    phase: 'final_answer',
  },
})

const agentItemCompleted = (runId: string, text: string): CanonicalChatNotification => ({
  type: 'item/completed',
  threadId: 's',
  turnId: runId,
  completedAtMs: 2,
  item: {
    type: 'agentMessage',
    id: `${runId}:assistant`,
    text,
    phase: 'final_answer',
  },
})

const answerDocument = (runId: string, text: string): RuntimeStreamEvent => {
  const answer = attributedAnswerFixture(text, { runId, sessionId: client()?.sessionId ?? 's' })
  return {
    event: 'answer_document',
    run_id: runId,
    sequence: 1,
    node: null,
    document: answer.document,
    attribution: answer.attribution,
    final_response_identity: {
      response_id: `response-${runId}`,
      item_id: `${runId}:assistant`,
      output_index: 0,
      provider_turn: 0,
      phase: 'final_answer',
    },
  }
}

const turnCompleted = (runId: string): CanonicalChatNotification => ({
  type: 'turn/completed',
  threadId: 's',
  turn: {
    id: runId,
    items: [],
    itemsView: 'notLoaded',
    error: null,
    status: 'completed',
    startedAt: null,
    completedAt: null,
    durationMs: null,
  },
})

const emitCompletedReplay = (runId: string, input: string, text: string) => {
  client()?.emitCanonical(turnStarted(runId), 1)
  client()?.emitCanonical(userItemStarted(runId, input), 2)
  client()?.emitCanonical(agentItemStarted(runId), 3)
  client()?.emitCanonical(agentItemCompleted(runId, text), 4)
  client()?.emitSidecar(env(answerDocument(runId, text), 5))
  client()?.emitCanonical(turnCompleted(runId), 6)
}

let storage: Record<string, string> = {}
let queryClient: QueryClient

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={queryClient}>
    <MemoryRouter initialEntries={['/chat']}>
      <ChatStreamProvider>{children}</ChatStreamProvider>
    </MemoryRouter>
  </QueryClientProvider>
)

const sentOps = () => wsMocks.FakeChatWsClient.latest?.send.mock.calls.map((c) => c[0]) ?? []
const client = () => wsMocks.FakeChatWsClient.latest

describe('useChatPageController (event-sourced subscriber)', () => {
  beforeEach(() => {
    chatPreferenceMocks.defaultModeId = 'glm-5.2-effort-high'
    TestBroadcastChannel.reset()
    vi.stubGlobal('BroadcastChannel', TestBroadcastChannel)
    Object.defineProperty(navigator, 'locks', {
      configurable: true,
      value: {
        request: async <T,>(
          name: string,
          optionsOrCallback: LockOptions | ((lock: Lock | null) => Promise<T> | T),
          maybeCallback?: (lock: Lock | null) => Promise<T> | T
        ): Promise<T> => {
          const callback =
            typeof optionsOrCallback === 'function' ? optionsOrCallback : maybeCallback
          if (!callback) throw new TypeError('Missing lock callback')
          return callback({ name, mode: 'exclusive' } as Lock)
        },
      },
    })
    storage = {}
    authMocks.state.me = { id: 'user-1', username: 'user-1', displayName: null }
    authMocks.state.status = 'authed'
    wsMocks.FakeChatWsClient.latest = null
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => (key in storage ? storage[key] : null),
      setItem: (key: string, value: string) => {
        storage[key] = value
      },
      removeItem: (key: string) => {
        delete storage[key]
      },
      clear: () => {
        storage = {}
      },
      key: () => null,
      get length() {
        return Object.keys(storage).length
      },
    } as Storage)
    mocks.customFetch.mockReset()
    mocks.customFetch.mockResolvedValue({ is_unread: false })
    mocks.requestScrollToActiveMessage.mockReset()
    mocks.scrollTranscriptToBottom.mockReset()
    vi.spyOn(console, 'error').mockImplementation(() => {})
  })

  afterEach(() => {
    cleanup()
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('flushes a draft when leaving before the debounce fires', async () => {
    const { useChatPageController } = await import('../useChatPageController')
    const { result, unmount } = renderHook(() => useChatPageController(), { wrapper })
    const sessionId = result.current.sessionId
    act(() => result.current.setInput('unfinished navigation draft'))
    unmount()
    const draft = Object.entries(storage).find(
      ([key]) => key.includes(sessionId) && key.includes('draft')
    )
    expect(draft).toBeDefined()
    expect(JSON.parse(draft![1]).input).toBe('unfinished navigation draft')
  })

  it('flushes the outgoing draft without writing it into the next session', async () => {
    const { useChatPageController } = await import('../useChatPageController')
    const { result, unmount } = renderHook(() => useChatPageController(), { wrapper })
    const outgoing = result.current.sessionId
    act(() => result.current.setInput('outgoing draft'))
    await act(async () => {
      await result.current.handleSessionSelect('another-session')
    })
    expect(result.current.input).toBe('')
    act(() => result.current.setInput('incoming draft'))
    unmount()
    const read = (id: string) =>
      JSON.parse(
        Object.entries(storage).find(([key]) => key.includes(id) && key.includes('draft'))![1]
      ).input
    expect(read(outgoing)).toBe('outgoing draft')
    expect(read('another-session')).toBe('incoming draft')
  })

  it('falls back to the supported default for an unsupported stored model', async () => {
    storage[MODEL_STORAGE_KEY] = 'deepseek-chat'
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current.modelPreference).toBe('glm-5.2-effort-high')
  })

  it('falls back to the GLM default for retired non-GLM model ids', async () => {
    storage[MODEL_STORAGE_KEY] = 'reasoning'
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current.modelPreference).toBe('glm-5.2-effort-high')
  })

  it('accepts a stored GLM 5.1 model preference', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'existing-chat'
    storage[MODEL_STORAGE_KEY] = 'glm-5.1-thinking'
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current.modelPreference).toBe('glm-5.1-thinking')
  })

  it('accepts a stored canonical GLM max-effort model preference', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'existing-chat'
    storage[MODEL_STORAGE_KEY] = 'glm-5.2-effort-max'
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current.modelPreference).toBe('glm-5.2-effort-max')
  })

  it('starts a fresh session ready and empty when no session is stored', async () => {
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(result.current.isEmptySession).toBe(true)
    })
    expect(result.current.chatHistory).toEqual([])
  })

  it('uses the configured default for new chats while keeping an active per-chat override', async () => {
    chatPreferenceMocks.defaultModeId = 'glm-5.2-effort-max'
    const { useChatPageController } = await import('../useChatPageController')
    const { result, rerender } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current.modelPreference).toBe('glm-5.2-effort-max')
    act(() => result.current.setModelPreference('glm-5.1-thinking'))
    chatPreferenceMocks.defaultModeId = 'glm-5.2-effort-high'
    rerender()
    expect(result.current.modelPreference).toBe('glm-5.1-thinking')
    act(() => result.current.handleNewSession())
    expect(result.current.modelPreference).toBe('glm-5.2-effort-high')
  })

  it('allocates a brand-new session id when deep-linked with ?new=1 (history New session)', async () => {
    // A stored session exists and the history page navigates to /chat?new=1.
    // Reusing the stored id here would reset+rebind the SAME conversation, so
    // "New session" appears to do nothing (the reported bug).
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'old-session'

    const freshWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/chat?new=1']}>
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper: freshWrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalled()
    })

    const boundIds = client()?.connect.mock.calls.map((call) => call[0] as string) ?? []
    expect(boundIds.length).toBeGreaterThan(0)
    for (const id of boundIds) {
      expect(id).not.toBe('old-session')
    }
    // The bound session is a fresh UUID, not the stored conversation.
    expect(boundIds[boundIds.length - 1]).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-/)
  })

  it('starts a new session when navigated to ?new=1 while ALREADY mounted (sidebar New)', async () => {
    // Reproduces the reported bug: on /chat the sidebar "New session" navigates
    // to /chat?new=1 WITHOUT remounting ChatPage, so a once-only initial-bind
    // guard would swallow ?new=1 and leave the same conversation on screen.
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'old-session'

    let navigateTo: ((to: string) => void) | null = null
    const NavGrabber = () => {
      navigateTo = useNavigate()
      return null
    }
    const mountedWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/chat']}>
          <NavGrabber />
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper: mountedWrapper })

    // Initial bind restores the stored conversation.
    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('old-session', expect.anything())
    })
    const previousClient = client()

    // Sidebar "New session" navigates to ?new=1 on the still-mounted page.
    act(() => {
      navigateTo?.('/chat?new=1')
    })

    await waitFor(() => {
      expect(client()).not.toBe(previousClient)
      expect(client()?.connect).toHaveBeenCalled()
    })
    const newBoundId = client()?.connect.mock.calls.at(-1)?.[0] as string
    expect(newBoundId).not.toBe('old-session')
    expect(newBoundId).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-/)
  })

  it('prefills the composer from ?new=1&prefill= without draft restore wiping it', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'old-session'
    const prefill = 'Help me set a monthly budget for this month.'

    const prefillWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[`/chat?new=1&prefill=${encodeURIComponent(prefill)}`]}>
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper: prefillWrapper })

    await waitFor(() => {
      expect(result.current.input).toBe(prefill)
    })
    expect(result.current.sessionId).not.toBe('old-session')
    expect(result.current.composerFocusKey).toBeGreaterThan(0)
  })

  it.each([
    ['goal', 'Goal'],
    ['pdf', 'PDF'],
    ['spreadsheets', 'Spreadsheets'],
  ])('restores %s as a typed plugin mention from its prompt', async (pluginId, name) => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'old-session'
    const prefill = `@${name} Help me with this file`

    const prefillWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter
          initialEntries={[`/chat?new=1&prefill=${encodeURIComponent(prefill)}&plugin=${pluginId}`]}
        >
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper: prefillWrapper })

    await waitFor(() => {
      expect(result.current.input).toBe(prefill)
      expect(result.current.mentions).toEqual([
        { type: 'plugin', id: pluginId, label_snapshot: name },
      ])
    })
    expect(result.current.sessionId).not.toBe('old-session')
  })

  it('binds the requested standard Chat session from an automation deep-link', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'old-session'
    let currentLocation = ''
    const LocationGrabber = () => {
      const location = useLocation()
      currentLocation = `${location.pathname}${location.search}`
      return null
    }

    const deepLinkWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/chat?session=automation-session']}>
          <LocationGrabber />
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper: deepLinkWrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('automation-session', expect.anything())
    })
    expect(result.current.sessionId).toBe('automation-session')
    expect(storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')]).toBe('automation-session')
    expect(client()?.connect).not.toHaveBeenCalledWith('old-session', expect.anything())
    expect(currentLocation).toBe('/chat?session=automation-session')
  })

  it('consumes fresh once while preserving the requested tab session in the URL', async () => {
    let currentLocation = ''
    const LocationGrabber = () => {
      const location = useLocation()
      currentLocation = `${location.pathname}${location.search}`
      return null
    }
    const freshSessionWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/chat?session=fresh-tab-session&fresh=1']}>
          <LocationGrabber />
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper: freshSessionWrapper })

    await waitFor(() => {
      expect(result.current.sessionId).toBe('fresh-tab-session')
      expect(currentLocation).toBe('/chat?session=fresh-tab-session')
    })
    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('fresh-tab-session', expect.anything())
    })
    expect(result.current.chatHistory).toEqual([])
  })

  it('switches to a session deep-link while Chat is already mounted', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'old-session'
    let navigateTo: ((to: string) => void) | null = null
    const NavGrabber = () => {
      navigateTo = useNavigate()
      return null
    }
    const mountedWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/chat']}>
          <NavGrabber />
          <ChatStreamProvider>{children}</ChatStreamProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper: mountedWrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('old-session', expect.anything())
    })
    act(() => {
      navigateTo?.('/chat?session=automation-session')
    })
    await waitFor(() => {
      expect(result.current.sessionId).toBe('automation-session')
    })
    expect(client()?.connect).toHaveBeenLastCalledWith('automation-session', expect.anything())
  })

  it('rebuilds a stored session from replayed events (no REST history call)', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'ev-session'
    mocks.customFetch.mockResolvedValue([])

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('ev-session', expect.any(Number))
    })

    act(() => {
      emitCompletedReplay('run-1', 'stored question', 'Stored answer')
      client()?.replayComplete(6)
    })

    await waitFor(() => {
      expect(result.current.chatHistory.map((m) => m.role)).toEqual(['user', 'strategist'])
    })
    expect(result.current.chatHistory[0].content).toBe('stored question')
    // No REST /history fetch for an event-sourced session.
    expect(mocks.customFetch).not.toHaveBeenCalledWith(
      expect.stringContaining('/history'),
      expect.anything()
    )
  })

  it.each(['finished', 'cancelled', 'navigated', 'unmounted'] as const)(
    'saves a down vote immediately and gates its dialog on the %s animation',
    async (outcome) => {
      storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 's'
      mocks.customFetch.mockImplementation(async (url: string) =>
        url.endsWith('/feedback') ? { feedback_vote: -1 } : { is_unread: false }
      )
      const { useChatPageController } = await import('../useChatPageController')
      const { result, unmount } = renderHook(() => useChatPageController(), { wrapper })
      await waitFor(() => expect(client()?.connect).toHaveBeenCalled())
      act(() => {
        emitCompletedReplay('feedback-run', 'question', 'answer')
        client()?.replayComplete(6)
      })
      await waitFor(() => expect(result.current.chatHistory).toHaveLength(2))
      const messageId = result.current.chatHistory[1].id
      let finish!: (completed: boolean) => void
      const animationComplete = new Promise<boolean>((resolve) => {
        finish = resolve
      })
      let submission!: Promise<void>
      await act(async () => {
        submission = result.current.handleMessageFeedback(messageId, 'down', animationComplete)
      })
      expect(mocks.customFetch).toHaveBeenCalledWith(
        '/agents/sessions/s/interactions/feedback-run/feedback',
        { method: 'PUT', body: { vote: -1 } }
      )
      expect(result.current.chatHistory[1].feedback).toBe('down')
      expect(mocks.requestBetaFeedback).not.toHaveBeenCalled()
      if (outcome === 'navigated') act(() => result.current.handleNewSession())
      if (outcome === 'unmounted') unmount()
      await act(async () => {
        finish(outcome !== 'cancelled')
        await submission
      })
      expect(mocks.requestBetaFeedback).toHaveBeenCalledTimes(outcome === 'finished' ? 1 : 0)
    }
  )

  it('advances the durable read cursor through the attention event rendered by replay', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'read-session'
    mocks.customFetch.mockResolvedValue({
      session_id: 'read-session',
      last_read_global_seq: 6,
      latest_attention_global_seq: 6,
      is_unread: false,
    })

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('read-session', expect.any(Number))
    })

    act(() => {
      emitCompletedReplay('read-run', 'stored question', 'Stored answer')
    })
    expect(mocks.customFetch).not.toHaveBeenCalled()
    act(() => {
      client()?.replayComplete(6)
    })

    await waitFor(() => {
      expect(mocks.customFetch).toHaveBeenCalledWith('/agents/sessions/read-session/read-state', {
        method: 'PUT',
        body: { through_global_seq: 6 },
      })
    })
  })

  it('advances from an approved permission record to the exact terminal record sequence', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'read-live-session'
    mocks.customFetch.mockResolvedValue({ is_unread: false })

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('read-live-session', expect.any(Number))
    })
    await act(async () => {
      await client()?.replayComplete(0)
    })

    const permissionRequest = {
      event: 'tool_permission_request',
      run_id: 'read-live-run',
      sequence: 1,
      call_id: 'call-bind-account',
      tool_name: 'propose_goal_funding_binding',
      arguments: {},
      reason: 'Approval required.',
      matched_rule: 'requires-user-interaction',
    } as RuntimeStreamEvent

    act(() => {
      client()?.emitCanonical(turnStarted('read-live-run'), 2200)
      client()?.emitCanonical(userItemStarted('read-live-run', 'Bind this account'), 2201)
      client()?.emitSidecar(env(permissionRequest, 2305))
      client()?.emitCanonical(agentItemStarted('read-live-run'), 3100)
      client()?.emitCanonical(agentItemCompleted('read-live-run', 'Approved'), 3101)
      client()?.emitSidecar(env(answerDocument('read-live-run', 'Approved'), 3102))
      client()?.emitCanonical(turnCompleted('read-live-run'), 3196)
    })

    await waitFor(() => {
      const readStateCalls = mocks.customFetch.mock.calls.filter(([path]) =>
        String(path).endsWith('/read-state')
      )
      expect(readStateCalls.at(-1)?.[1]).toEqual({
        method: 'PUT',
        body: { through_global_seq: 3196 },
      })
    })
  })

  it('does not write read state before replay or for a fresh empty session', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'fresh-session'

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('fresh-session', expect.any(Number))
    })
    expect(mocks.customFetch).not.toHaveBeenCalled()

    act(() => {
      client()?.replayComplete(0)
    })
    await act(async () => {})

    expect(mocks.customFetch).not.toHaveBeenCalled()
  })

  it('retries a rendered read cursor after a transient persistence failure', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'retry-read-session'

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('retry-read-session', expect.any(Number))
    })
    mocks.customFetch
      .mockRejectedValueOnce(new TypeError('Network request failed'))
      .mockResolvedValue({ is_unread: false })
    vi.useFakeTimers()

    act(() => {
      emitCompletedReplay('retry-read-run', 'stored question', 'Stored answer')
      client()?.replayComplete(6)
    })
    await act(async () => {})

    expect(mocks.customFetch).toHaveBeenCalledTimes(1)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000)
    })
    expect(mocks.customFetch).toHaveBeenCalledTimes(2)
  })

  it('retries until the server acknowledges the rendered attention sequence', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'lagging-read-session'

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('lagging-read-session', expect.any(Number))
    })
    mocks.customFetch
      .mockResolvedValueOnce({
        session_id: 'lagging-read-session',
        last_read_global_seq: 5,
        latest_attention_global_seq: 5,
        is_unread: false,
      })
      .mockResolvedValueOnce({
        session_id: 'lagging-read-session',
        last_read_global_seq: 6,
        latest_attention_global_seq: 6,
        is_unread: false,
      })
    vi.useFakeTimers()

    act(() => {
      emitCompletedReplay('lagging-read-run', 'stored question', 'Stored answer')
      client()?.replayComplete(6)
    })
    await act(async () => {})

    expect(mocks.customFetch).toHaveBeenCalledTimes(1)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000)
    })
    expect(mocks.customFetch).toHaveBeenCalledTimes(2)
  })

  it('does not retry a rendered read cursor after a terminal client error', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'missing-read-session'

    const { useChatPageController } = await import('../useChatPageController')
    renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith('missing-read-session', expect.any(Number))
    })
    mocks.customFetch.mockRejectedValue(new FakeApiError(404, { detail: 'Session not found' }))
    vi.useFakeTimers()

    act(() => {
      emitCompletedReplay('missing-read-run', 'stored question', 'Stored answer')
      client()?.replayComplete(6)
    })
    await act(async () => {})

    expect(mocks.customFetch).toHaveBeenCalledTimes(1)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(120_000)
    })
    expect(mocks.customFetch).toHaveBeenCalledTimes(1)
  })

  it('handleNewSession resets to a fresh empty session without interrupting', async () => {
    storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')] = 'ev-session'
    mocks.customFetch.mockResolvedValue([])
    vi.spyOn(globalThis.crypto, 'randomUUID').mockReturnValue(
      '11111111-1111-1111-1111-111111111111'
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    act(() => {
      client()?.replayComplete(0)
    })

    act(() => {
      result.current.handleNewSession()
    })

    expect(result.current.sessionId).toBe('11111111-1111-1111-1111-111111111111')
    expect(result.current.chatHistory).toEqual([])
    expect(result.current.isEmptySession).toBe(true)
    expect(storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')]).toBe(
      '11111111-1111-1111-1111-111111111111'
    )
    // No interrupt op was sent for a session lifecycle change.
    expect(sentOps().some((op) => (op as { op?: string }).op === 'interrupt')).toBe(false)
  })

  it('switching sessions never interrupts an in-flight run', async () => {
    const otherSessionId = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
    mocks.customFetch.mockResolvedValue([])
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(client()).not.toBeNull()
    })
    act(() => {
      client()?.replayComplete(0)
    })

    // Kick off a turn on the current session.
    await act(async () => {
      await result.current.handleSend({ query: 'long running task', mentions: [] })
    })
    expect(result.current.isProcessing).toBe(true)

    // Switch to another session.
    await act(async () => {
      await result.current.handleSessionSelect(otherSessionId)
    })

    expect(result.current.sessionId).toBe(otherSessionId)
    expect(sentOps().some((op) => (op as { op?: string }).op === 'interrupt')).toBe(false)
    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith(otherSessionId, expect.any(Number))
    })
    expect(mocks.customFetch).not.toHaveBeenCalledWith(
      `/agents/sessions/${otherSessionId}/read-state`,
      expect.anything()
    )
  })

  it('does not restore another user active session from the legacy global key', async () => {
    storage[SESSION_STORAGE_KEY] = 'main-user-session'
    authMocks.state.me = { id: 'demo-user', username: 'demo', displayName: null }
    vi.spyOn(globalThis.crypto, 'randomUUID').mockReturnValue(
      '22222222-2222-2222-2222-222222222222'
    )

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })

    await waitFor(() => {
      expect(result.current.sessionId).toBe('22222222-2222-2222-2222-222222222222')
    })
    expect(result.current.chatHistory).toEqual([])
    expect(storage[scopedChatStorageKey(SESSION_STORAGE_KEY, 'demo-user')]).toBeUndefined()
    await waitFor(() => {
      expect(client()?.connect).toHaveBeenCalledWith(
        '22222222-2222-2222-2222-222222222222',
        expect.any(Number)
      )
    })
  })

  it('does not expose the legacy single-proposal approval handler', async () => {
    mocks.customFetch.mockResolvedValue([])
    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), { wrapper })
    expect(result.current).not.toHaveProperty('handleApprovalDecision')
  })
  const prepareForkEdit = async (
    attachments: Pick<
      import('@/components/chat/chatTurnQueue').ChatTurnSendPayload,
      'files' | 'images'
    > = {},
    options: import('../useChatPageController').UseChatPageControllerOptions = {}
  ) => {
    const { useChatPageController } = await import('@/pages/ChatPage/useChatPageController')
    const { ChatInput } = await import('@/pages/ChatPage/ChatInput')
    const { chatPageActions } = await import('@/pages/ChatPage/chatPageReducer')
    let page: ReturnType<typeof useChatPageController>
    let stream: ReturnType<typeof useChatStream>
    function Harness() {
      const location = useLocation()
      page = useChatPageController(options)
      stream = useChatStream()
      return (
        <>
          <output data-testid="page-value">{page.input}</output>
          <output data-testid="review-url">{location.search}</output>
          <ChatInput
            sessionId={page.sessionId}
            images={page.images}
            setImages={page.setImages}
            files={page.files}
            setFiles={page.setFiles}
            draftKey={page.composerDraftKey}
            input={page.input}
            setInput={page.setInput}
            mentions={page.mentions}
            setMentions={page.setMentions}
            isEditingMessage={page.isEditingMessage}
            isProcessing={page.isProcessing}
            sendDisabled={Boolean(page.sessionHistoryError)}
            handleSend={page.handleSend}
            model="glm-5.2-effort-high"
            onModelChange={vi.fn()}
          />
        </>
      )
    }
    render(<Harness />, {
      wrapper: ({ children }) => (
        <QueryClientProvider client={queryClient}>
          <MemoryRouter initialEntries={['/chat?session=review-source']}>
            <ChatStreamProvider>{children}</ChatStreamProvider>
          </MemoryRouter>
        </QueryClientProvider>
      ),
    })
    await waitFor(() => expect(client()).not.toBeNull())
    await act(async () => {
      client()!.replayComplete()
    })
    const source = page!.sessionId
    act(() =>
      stream!.store.dispatch(
        source,
        chatPageActions.replaceHistory([
          {
            id: 1,
            role: 'user',
            content: 'original request',
            ...attachments,
            interactionId: 'turn-1',
            mentions: [],
            time: '12:00',
          },
          { id: 2, role: 'strategist', content: 'answer', interactionId: 'turn-1', time: '12:00' },
        ])
      )
    )
    act(() => page!.handleEditMessage(1))
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'edited request' } })
    const sourceClient = client()!
    const original = sourceClient.request.getMockImplementation()!
    let release!: () => void
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    sourceClient.request.mockImplementation(async (request) => {
      if (request.method === 'thread/fork') {
        await gate
        return { thread: { id: 'review-fork' } }
      }
      return original(request)
    })
    return { getPage: () => page!, getStream: () => stream!, source, sourceClient, release }
  }

  async function completeFork(h: Awaited<ReturnType<typeof prepareForkEdit>>) {
    h.release()
    await waitFor(() =>
      expect(
        client()!.connect.mock.calls.some((call: unknown[]) => call[0] === 'review-fork')
      ).toBe(true)
    )
    await act(async () => {
      client()!.replayComplete()
    })
    await waitFor(() =>
      expect(client()!.send.mock.calls.some((call) => call[0].method === 'turn/start')).toBe(true)
    )
    await act(async () => {})
  }

  it('preserves the submitted edit through the real composer when fork transport fails', async () => {
    const h = await prepareForkEdit()
    h.sourceClient.request.mockRejectedValueOnce(new Error('synthetic fork failure'))
    fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
    await waitFor(() => expect(h.sourceClient.request).toHaveBeenCalled())
    await act(async () => {})
    expect(h.getPage().sessionId).toBe(h.source)
    expect(h.getPage().isEditingMessage).toBe(true)
    expect(h.getPage().input).toBe('edited request')
  }, 20000)

  it.each(['replay', 'admission', 'request-queue'])(
    'preserves the submitted edit when fork %s fails',
    async (stage) => {
      const h = await prepareForkEdit()
      fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
      h.release()
      await waitFor(() => expect(client()).not.toBe(h.sourceClient))
      if (stage === 'replay') {
        await act(async () => {
          client()!.handlers.onBootstrapError?.(new Error('synthetic replay failure'), false)
        })
      } else {
        client()!.request.mockRejectedValueOnce(
          Object.assign(new Error('synthetic admission failure'), {
            code: stage === 'request-queue' ? 'CHAT_REQUEST_QUEUE_FULL' : 'TURN_START_FAILED',
          })
        )
        await act(async () => {
          client()!.replayComplete()
        })
      }
      await act(async () => {})
      expect(h.getPage().sessionId).toBe(h.source)
      expect(h.getPage().input).toBe('edited request')
      expect(h.getPage().isEditingMessage).toBe(true)
      await waitFor(() => expect(h.getStream().turnQueue.snapshot('review-fork').items).toEqual([]))
      expect(mocks.customFetch.mock.calls.some(([, options]) => options?.method === 'DELETE')).toBe(
        false
      )
    }
  )

  it('does not consume a newer edit when an earlier request finishes', async () => {
    const h = await prepareForkEdit()
    fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
    await waitFor(() => expect(h.sourceClient.request).toHaveBeenCalled())
    act(() => {
      h.getPage().handleCancelMessageEdit()
      h.getPage().handleEditMessage(1)
    })
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'newer edit' } })
    await completeFork(h)
    expect(h.getPage().sessionId).toBe(h.source)
    expect(h.getPage().input).toBe('newer edit')
    expect(h.getPage().isEditingMessage).toBe(true)
  })

  it('does not navigate or clear a draft after the user switches conversations', async () => {
    const h = await prepareForkEdit()
    fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
    await waitFor(() => expect(h.sourceClient.request).toHaveBeenCalled())
    await act(async () => {
      await h.getPage().handleSessionSelect('another-thread')
    })
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'new conversation draft' } })
    await completeFork(h)
    expect(h.getPage().sessionId).toBe('another-thread')
    expect(h.getPage().input).toBe('new conversation draft')
  })

  it('admits repeated clicks once and consumes only the successful edit', async () => {
    const timers = vi.spyOn(window, 'setTimeout')
    const h = await prepareForkEdit()
    const draftWrite = timers.mock.calls.filter(([, delay]) => delay === 250).at(-1)?.[0]
    fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
    fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
    await waitFor(() => expect(h.sourceClient.request).toHaveBeenCalledTimes(1))
    expect(h.getPage().input).toBe('edited request')
    await completeFork(h)
    expect(
      h.sourceClient.request.mock.calls.filter((call) => call[0].method === 'thread/fork')
    ).toHaveLength(1)
    expect(h.getPage().sessionId).toBe('review-fork')
    expect(h.getPage().isEditingMessage).toBe(false)
    // Even an already-queued stale timer cannot overwrite the consumed draft.
    if (typeof draftWrite === 'function') draftWrite()
    const draft = Object.entries(storage).find(
      ([key]) => key.includes(h.source) && key.includes('draft')
    )
    expect(JSON.parse(draft![1]).input).toBe('')
  })

  it('retries the same preserved edit after a failed fork', async () => {
    const h = await prepareForkEdit()
    h.sourceClient.request.mockRejectedValueOnce(new Error('synthetic fork failure'))
    await act(async () => {
      await h.getPage().handleSend()
    })
    expect(h.getPage().input).toBe('edited request')
    fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
    await completeFork(h)
    expect(h.getPage().sessionId).toBe('review-fork')
    expect(
      h.sourceClient.request.mock.calls.filter((call) => call[0].method === 'thread/fork')
    ).toHaveLength(2)
  })

  it('keeps the newer fork selected when two edits complete in reverse order', async () => {
    const h = await prepareForkEdit()
    fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
    await waitFor(() => expect(h.sourceClient.request).toHaveBeenCalledTimes(1))
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'second edit' } })
    h.sourceClient.request.mockResolvedValueOnce({ thread: { id: 'newer-fork' } })
    fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
    await waitFor(() => expect(client()!.sessionId).toBe('newer-fork'))
    await act(async () => {
      client()!.replayComplete()
    })
    await waitFor(() => expect(h.getPage().sessionId).toBe('newer-fork'))
    act(() => h.getPage().setInput('draft in newer fork'))
    await completeFork(h)
    expect(h.getPage().sessionId).toBe('newer-fork')
    expect(h.getPage().input).toBe('draft in newer fork')
  })

  it.each(['replay', 'admission', 'request-queue'])(
    'regeneration leaves the source selected when %s fails',
    async (stage) => {
      const h = await prepareForkEdit()
      let pending!: Promise<void>
      act(() => {
        pending = h.getPage().handleRegenerate(2)
      })
      h.release()
      await waitFor(() => expect(client()).not.toBe(h.sourceClient))
      expect(h.getPage().sessionId).toBe(h.source)
      if (stage === 'replay') {
        await act(async () => {
          client()!.handlers.onBootstrapError?.(new Error('synthetic replay failure'), false)
        })
      } else {
        client()!.request.mockRejectedValueOnce(
          Object.assign(new Error('synthetic admission failure'), {
            code: stage === 'request-queue' ? 'CHAT_REQUEST_QUEUE_FULL' : 'TURN_START_FAILED',
          })
        )
        await act(async () => {
          client()!.replayComplete()
        })
      }
      await act(async () => {
        await pending
      })
      expect(h.getPage().sessionId).toBe(h.source)
      expect(h.getPage().input).toBe('edited request')
    }
  )
  it('successful regeneration must leave source edit mode', async () => {
    const h = await prepareForkEdit()
    act(() => {
      void h.getPage().handleRegenerate(2)
    })
    await completeFork(h)
    expect(h.getPage().sessionId).toBe('review-fork')
    expect(h.getPage().isEditingMessage).toBe(false)
  })

  it('successful edit must commit canonical fork URL', async () => {
    const h = await prepareForkEdit()
    fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
    await completeFork(h)
    expect(h.getPage().sessionId).toBe('review-fork')
    expect(screen.getByTestId('review-url').textContent).toBe('?session=review-fork')
  })

  it('edit must submit the complete current composer payload', async () => {
    const h = await prepareForkEdit()
    const mention = { type: 'account' as const, id: 'new-account', label_snapshot: 'New Account' }
    const file = {
      id: 'new-file',
      name: 'invoice.pdf',
      mediaType: 'application/pdf',
      sourceId: 'attachment:new-file',
      relativePath: 'invoice.pdf',
      sha256: 'a'.repeat(64),
      byteLength: 100,
      contentHref: '/file/new-file',
    }
    act(() => {
      void h
        .getPage()
        .handleSend({ query: '@New Account edited request', mentions: [mention], files: [file] })
    })
    await completeFork(h)
    const request = client()!
      .send.mock.calls.map((call) => call[0])
      .find((call) => call.method === 'turn/start')
    expect(
      h.sourceClient.request.mock.calls
        .map((call) => call[0])
        .find((call) => call.method === 'thread/fork')?.params?.attachmentSourceIds
    ).toEqual(['attachment:new-file'])
    expect(request?.params?.input).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ type: 'mention', name: 'New Account' }),
        expect.objectContaining({ type: 'file', id: 'new-file' }),
      ])
    )
  })

  it('side chat replay failure must restore the removed queued request', async () => {
    const h = await prepareForkEdit()
    act(() => {
      h.getPage().handleCancelMessageEdit()
      h.getStream().turnQueue.restoreQueued(h.source, 0, {
        clientUserMessageId: 'queued-1',
        query: 'queued request',
        mentions: [],
        model: 'glm-5.2',
        effort: 'high',
      })
    })
    let pending!: Promise<void>
    let rejected: unknown
    act(() => {
      pending = h
        .getPage()
        .handleOpenQueuedTurnInSideChat('queued-1')
        .catch((error) => {
          rejected = error
        })
    })
    h.release()
    await waitFor(() => expect(client()).not.toBe(h.sourceClient))
    await act(async () => {
      client()!.handlers.onBootstrapError?.(new Error('synthetic replay failure'), false)
      await pending
    })
    expect({
      rejected: rejected instanceof Error ? rejected.message : null,
      queue: h
        .getStream()
        .turnQueue.snapshot(h.source)
        .items.map((item) => item.submission.query),
    }).toEqual({ rejected: null, queue: ['queued request'] })
  })

  it('delayed side chat cannot steal selection after user moves to another chat', async () => {
    const h = await prepareForkEdit()
    act(() => {
      h.getPage().handleCancelMessageEdit()
      h.getStream().turnQueue.restoreQueued(h.source, 0, {
        clientUserMessageId: 'queued-1',
        query: 'queued request',
        mentions: [],
        model: 'glm-5.2',
        effort: 'high',
      })
      void h.getPage().handleOpenQueuedTurnInSideChat('queued-1')
    })
    await waitFor(() => expect(h.sourceClient.request).toHaveBeenCalled())
    await act(async () => {
      await h.getPage().handleSessionSelect('another-thread')
    })
    act(() => h.getPage().setInput('another chat draft'))
    await completeFork(h)
    expect({ session: h.getPage().sessionId, draft: h.getPage().input }).toEqual({
      session: 'another-thread',
      draft: 'another chat draft',
    })
  })

  const savedFile = {
    id: 'source-file',
    name: 'invoice.pdf',
    mediaType: 'application/pdf',
    sourceId: 'attachment:source-file',
    relativePath: 'invoice.pdf',
    sha256: 'a'.repeat(64),
    byteLength: 100,
    contentHref: '/invoice.pdf',
  }

  it('edits attachments explicitly, without implicitly reattaching a removed historical file', async () => {
    const h = await prepareForkEdit({ files: [savedFile] })
    expect(h.getPage().files).toEqual([savedFile])
    fireEvent.click(screen.getByRole('button', { name: 'Remove invoice.pdf' }))
    await waitFor(() => expect(h.getPage().files).toEqual([]))
    fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
    await completeFork(h)
    const fork = h.sourceClient.request.mock.calls
      .map((call) => call[0])
      .find((call) => call.method === 'thread/fork')
    expect(fork?.params?.attachmentSourceIds).toEqual([])
    const start = client()!
      .send.mock.calls.map((call) => call[0])
      .find((call) => call.method === 'turn/start')
    expect(start?.params?.input).toEqual([{ type: 'text', text: 'edited request' }])
  })

  it('persists the whole edit draft by stable turn identity when moving away and back', async () => {
    const h = await prepareForkEdit({ files: [savedFile] })
    await act(async () => {
      await h.getPage().handleSessionSelect('another-thread')
    })
    expect(h.getPage().files).toEqual([])
    expect(h.getPage().isEditingMessage).toBe(false)
    await act(async () => {
      await h.getPage().handleSessionSelect(h.source)
    })
    expect(h.getPage().files).toEqual([savedFile])
    expect(h.getPage().input).toBe('edited request')
    expect(h.getPage().isEditingMessage).toBe(true)
  })

  it('cancel and re-edit initialize one complete draft without stale newly-added attachments', async () => {
    const h = await prepareForkEdit({ files: [savedFile] })
    act(() =>
      h
        .getPage()
        .setFiles([savedFile, { ...savedFile, id: 'new-file', sourceId: 'attachment:new-file' }])
    )
    act(() => h.getPage().handleCancelMessageEdit())
    expect(h.getPage().files).toEqual([])
    act(() => h.getPage().handleEditMessage(1))
    expect(h.getPage().files).toEqual([savedFile])
  })

  it('a newly added attachment invalidates an earlier edit completion just like new text', async () => {
    const h = await prepareForkEdit()
    fireEvent.click(screen.getByRole('button', { name: 'Review send' }))
    await waitFor(() => expect(h.sourceClient.request).toHaveBeenCalled())
    act(() => h.getPage().setFiles([savedFile]))
    await completeFork(h)
    expect(h.getPage().sessionId).toBe(h.source)
    expect(h.getPage().files).toEqual([savedFile])
    expect(h.getPage().isEditingMessage).toBe(true)
  })

  it('keeps a normal composer draft intact when admission cannot reach replay readiness', async () => {
    const h = await prepareForkEdit({}, { navigateOnSend: true })
    act(() => {
      h.getPage().handleCancelMessageEdit()
      h.getPage().setInput('normal pending request')
      h.getPage().setFiles([savedFile])
      h.sourceClient.handlers.onBootstrapError?.(new Error('synthetic offline'), false)
    })
    await act(async () => {
      expect(await h.getPage().handleSend()).toBe(false)
    })
    expect(h.getPage().input).toBe('normal pending request')
    expect(h.getPage().files).toEqual([savedFile])
    expect(screen.getByTestId('review-url').textContent).toBe('?session=review-source')
  })

  it('entry-point send activates the admitted session through the canonical navigation owner', async () => {
    const h = await prepareForkEdit({}, { navigateOnSend: true })
    act(() => {
      h.getPage().handleCancelMessageEdit()
      h.getPage().setInput('entry-point request')
    })
    await act(async () => {
      expect(await h.getPage().handleSend()).toBe(true)
    })
    expect(h.getPage().input).toBe('')
    expect(screen.getByTestId('review-url').textContent).toBe('?session=review-source')
    expect(
      h.sourceClient.request.mock.calls.some(([request]) => request.method === 'turn/start')
    ).toBe(true)
  })

  it('reports failed provider admission without a second composer retry copy', async () => {
    const h = await prepareForkEdit({}, { navigateOnSend: true })
    act(() => {
      h.getPage().handleCancelMessageEdit()
      h.getPage().setInput('rejected request')
      h.getPage().setFiles([savedFile])
    })
    h.sourceClient.request.mockRejectedValueOnce(
      Object.assign(new Error('synthetic admission rejection'), { code: 'TURN_START_FAILED' })
    )
    await act(async () => {
      expect(await h.getPage().handleSend()).toBe(false)
    })
    expect(h.getPage().input).toBe('')
    expect(h.getPage().files).toEqual([])
    expect(h.getStream().turnQueue.snapshot(h.source).items).toEqual([
      expect.objectContaining({
        delivery: 'queued',
        pausedReason: 'sendFailed',
        submission: expect.objectContaining({ query: 'rejected request', files: [savedFile] }),
      }),
    ])
    expect(screen.getByTestId('review-url').textContent).toBe('?session=review-source')
  })

  it('reports failed queued-edit admission while retaining exactly one queue-owned retry', async () => {
    const h = await prepareForkEdit()
    act(() => {
      h.getPage().handleCancelMessageEdit()
      h.getStream().turnQueue.restoreQueued(h.source, 0, {
        clientUserMessageId: 'queued-rejection',
        query: 'queued original',
        mentions: [],
        model: 'glm-5.2',
        effort: 'high',
      })
    })
    await act(async () => {
      await h.getPage().handleEditQueuedTurn('queued-rejection')
    })
    act(() => h.getPage().setInput('queued edited'))
    h.sourceClient.request.mockRejectedValueOnce(
      Object.assign(new Error('synthetic admission rejection'), { code: 'TURN_START_FAILED' })
    )
    await act(async () => {
      expect(await h.getPage().handleSend()).toBe(false)
    })
    expect(h.getPage().input).toBe('')
    expect(h.getPage().isEditingMessage).toBe(false)
    expect(h.getStream().turnQueue.snapshot(h.source).items).toEqual([
      expect.objectContaining({
        delivery: 'queued',
        pausedReason: 'sendFailed',
        submission: expect.objectContaining({
          query: 'queued edited',
          clientUserMessageId: expect.not.stringMatching(/^queued-rejection$/),
        }),
      }),
    ])
  })

  it('a delayed queue edit restores its removed entry without replacing a newer draft', async () => {
    const h = await prepareForkEdit()
    act(() => {
      h.getPage().handleCancelMessageEdit()
      h.getStream().turnQueue.restoreQueued(h.source, 0, {
        clientUserMessageId: 'queued-edit-race',
        query: 'queued request',
        mentions: [],
        model: 'glm-5.2',
        effort: 'high',
        files: [savedFile],
      })
    })
    const queue = h.getStream().turnQueue
    const original = queue.removeQueuedForMutation.bind(queue)
    let release!: () => void
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    vi.spyOn(queue, 'removeQueuedForMutation').mockImplementationOnce(async (...args) => {
      const removed = await original(...args)
      await gate
      return removed
    })
    let pending!: Promise<void>
    act(() => {
      pending = h.getPage().handleEditQueuedTurn('queued-edit-race')
    })
    await waitFor(() => expect(queue.snapshot(h.source).items).toHaveLength(0))
    act(() => h.getPage().setInput('new draft while queue edit waits'))
    await act(async () => {
      release()
      await pending
    })
    expect(h.getPage().input).toBe('new draft while queue edit waits')
    expect(h.getPage().files).toEqual([])
    expect(queue.snapshot(h.source).items.map((item) => item.submission)).toEqual([
      expect.objectContaining({ clientUserMessageId: 'queued-edit-race', files: [savedFile] }),
    ])
  })

  it('a rejected target whose local cleanup fails remains the only retry owner', async () => {
    const h = await prepareForkEdit()
    act(() => {
      h.getPage().handleCancelMessageEdit()
      h.getStream().turnQueue.restoreQueued(h.source, 0, {
        clientUserMessageId: 'queued-cleanup',
        query: 'queued request',
        mentions: [],
        model: 'glm-5.2',
        effort: 'high',
      })
    })
    const queue = h.getStream().turnQueue
    const original = queue.removeQueuedForMutation.bind(queue)
    vi.spyOn(queue, 'removeQueuedForMutation').mockImplementation(async (threadId, messageId) => {
      if (threadId === 'review-fork') throw new Error('local cleanup failed')
      return original(threadId, messageId)
    })
    let pending!: Promise<void>
    act(() => {
      pending = h.getPage().handleOpenQueuedTurnInSideChat('queued-cleanup')
    })
    h.release()
    await waitFor(() => expect(client()).not.toBe(h.sourceClient))
    await act(async () => {
      client()!.request.mockRejectedValueOnce(
        Object.assign(new Error('synthetic rejection'), { code: 'TURN_START_FAILED' })
      )
      await client()!.replayComplete()
      await pending
    })
    expect(h.getPage().sessionId).toBe('review-fork')
    expect(queue.snapshot(h.source).items).toEqual([])
    expect(queue.snapshot('review-fork').items).toEqual([
      expect.objectContaining({
        pausedReason: 'sendFailed',
        submission: expect.objectContaining({ query: 'queued request' }),
      }),
    ])
  })

  it.each(['edit', 'regenerate', 'side-chat'] as const)(
    'hands uncertain %s admission to the fork queue without deleting or duplicating its input',
    async (kind) => {
      const h = await prepareForkEdit()
      act(() => {
        if (kind === 'edit') void h.getPage().handleSend()
        else if (kind === 'regenerate') void h.getPage().handleRegenerate(2)
        else {
          h.getPage().handleCancelMessageEdit()
          h.getStream().turnQueue.restoreQueued(h.source, 0, {
            clientUserMessageId: 'uncertain-side',
            query: 'side input',
            mentions: [],
            model: 'glm-5.2',
            effort: 'high',
          })
          void h.getPage().handleOpenQueuedTurnInSideChat('uncertain-side')
        }
      })
      h.release()
      await waitFor(() => expect(client()).not.toBe(h.sourceClient))
      client()!.request.mockRejectedValueOnce(
        Object.assign(new Error('ack unknown'), { code: 'INTERNAL_ERROR' })
      )
      await act(async () => {
        await client()!.replayComplete()
      })
      await waitFor(() => expect(h.getPage().sessionId).toBe('review-fork'))
      expect(h.getPage().isEditingMessage).toBe(false)
      expect(h.getStream().turnQueue.snapshot('review-fork').startPending).toBe(true)
      expect(h.getStream().turnQueue.snapshot(h.source).items).toEqual([])
      expect(mocks.customFetch.mock.calls.some(([, options]) => options?.method === 'DELETE')).toBe(
        false
      )
    }
  )
})

vi.mock('@/pages/ChatPage/ChatModelEffortPicker', () => ({ ChatModelEffortPicker: () => null }))
vi.mock('@/pages/ChatPage/mentions/ChatComposer', () => ({
  ChatComposer: ({
    input,
    onPayloadChange,
    onSend,
  }: {
    input: string
    onPayloadChange: (payload: { query: string; mentions: [] }) => void
    onSend: () => void
  }) => (
    <>
      <input
        value={input}
        onChange={(event) => onPayloadChange({ query: event.target.value, mentions: [] })}
      />
      <button type="button" onClick={onSend}>
        Review send
      </button>
    </>
  ),
}))
