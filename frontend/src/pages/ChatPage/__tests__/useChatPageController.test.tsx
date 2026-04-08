import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { chatPageActions } from '../chatPageReducer'
import { MODEL_STORAGE_KEY, SESSION_STORAGE_KEY } from '../chatStreamUtils'

const controllerMocks = vi.hoisted(() => ({
  customFetch: vi.fn(),
  handleSend: vi.fn(),
  abortActiveStream: vi.fn(),
  handleScroll: vi.fn(),
  requestScrollToUserMessage: vi.fn(),
  scrollTranscriptToTop: vi.fn(),
}))

const streamHookCalls: Array<Record<string, unknown>> = []
const scrollHookCalls: Array<Record<string, unknown>> = []

vi.mock('@/shared/api', () => ({
  customFetch: controllerMocks.customFetch,
}))

vi.mock('../useAgentAnalyzeStream', () => ({
  useAgentAnalyzeStream: (options: Record<string, unknown>) => {
    streamHookCalls.push(options)

    return {
      isProcessing: false,
      handleSend: controllerMocks.handleSend,
      abortActiveStream: controllerMocks.abortActiveStream,
    }
  },
}))

vi.mock('../useChatScroll', () => ({
  useChatScroll: (options: Record<string, unknown>) => {
    scrollHookCalls.push(options)

    return {
      messagesEndRef: { current: null },
      scrollContainerRef: { current: null },
      handleScroll: controllerMocks.handleScroll,
      requestScrollToUserMessage: controllerMocks.requestScrollToUserMessage,
      scrollTranscriptToTop: controllerMocks.scrollTranscriptToTop,
    }
  },
}))

const createDeferred = <T,>() => {
  let resolve!: (value: T | PromiseLike<T>) => void
  let reject!: (reason?: unknown) => void

  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })

  return { promise, resolve, reject }
}

const buildFact = (
  overrides: Partial<{
    id: string
    source: 'quant' | 'calc' | 'scout'
    kind: 'metric' | 'price' | 'ratio' | 'cashflow' | 'simulation' | 'derived'
    label: string
    display_value: string
    query_timestamp: string
    fact_scope: 'user_financial' | 'external_market' | 'derived'
    url: string
  }> = {}
) => ({
  id: 'fact-1',
  source: 'quant' as const,
  kind: 'metric' as const,
  label: 'Runway',
  display_value: 'USD 100',
  query_timestamp: '2026-03-28T10:00:00Z',
  fact_scope: 'user_financial' as const,
  ...overrides,
})

const buildApproval = (
  overrides: Partial<{
    proposal_id: string
    action_type: string
    summary: string
    details: Record<string, unknown>
    impact?: Record<string, unknown>
    status?: 'pending' | 'approved' | 'rejected'
  }> = {}
) => ({
  proposal_id: 'proposal-1',
  action_type: 'create_transaction',
  summary: 'Record runway adjustment',
  details: { amount: 42 },
  impact: { cash_delta: -42 },
  status: 'pending' as const,
  ...overrides,
})

const buildHistoryItem = (
  overrides: Partial<{
    id: string
    query: string
    response_summary: string
    parts: Array<Record<string, unknown>>
    facts: Array<ReturnType<typeof buildFact>>
    approvals: Array<ReturnType<typeof buildApproval>>
  }> = {}
) => ({
  id: 'hist-1',
  query: 'stored question',
  created_at: '2026-03-24T00:00:00Z',
  response_summary: 'Stored answer',
  source_urls: [],
  references: [],
  formulas: {},
  parts: [
    { type: 'text', text: 'Stored answer ' },
    { type: 'ref', fact_id: 'fact-1' },
  ],
  facts: [buildFact()],
  approvals: [],
  formula_fact_ids: {},
  ...overrides,
})

let storage: Record<string, string> = {}
let queryClient: QueryClient

const queryClientWrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={queryClient}>
    <MemoryRouter initialEntries={['/chat']}>{children}</MemoryRouter>
  </QueryClientProvider>
)

describe('useChatPageController', () => {
  beforeEach(() => {
    streamHookCalls.length = 0
    scrollHookCalls.length = 0
    storage = {}
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })

    vi.stubGlobal('localStorage', {
      getItem: (key: string) => (Object.hasOwn(storage, key) ? storage[key] : null),
      setItem: (key: string, value: string) => {
        storage[key] = value
      },
      removeItem: (key: string) => {
        delete storage[key]
      },
      clear: () => {
        for (const key of Object.keys(storage)) {
          delete storage[key]
        }
      },
      key: () => null,
      get length() {
        return Object.keys(storage).length
      },
    } as Storage)

    controllerMocks.customFetch.mockReset()
    controllerMocks.handleSend.mockReset()
    controllerMocks.abortActiveStream.mockReset()
    controllerMocks.handleScroll.mockReset()
    controllerMocks.requestScrollToUserMessage.mockReset()
    controllerMocks.scrollTranscriptToTop.mockReset()
    vi.spyOn(console, 'log').mockImplementation(() => {})
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    vi.spyOn(console, 'error').mockImplementation(() => {})
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('exports the extracted chat page controller boundary', async () => {
    await expect(import('../useChatPageController')).resolves.toHaveProperty(
      'useChatPageController'
    )
  })

  it('drops unsupported stored model preferences and falls back to the supported default', async () => {
    storage[MODEL_STORAGE_KEY] = 'deepseek-chat'

    controllerMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/quant/deepscan') {
        return Promise.resolve({})
      }

      return Promise.resolve([])
    })

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), {
      wrapper: queryClientWrapper,
    })

    await waitFor(() => {
      expect(streamHookCalls.length).toBeGreaterThan(0)
    })

    expect(result.current.modelPreference).toBe('reasoning')
    expect(streamHookCalls.at(-1)).toMatchObject({
      modelPreference: 'reasoning',
    })
  })

  it('restores the stored session history and wires request-start scrolling through the controller seam', async () => {
    storage[SESSION_STORAGE_KEY] = 'stored-session'
    storage[MODEL_STORAGE_KEY] = 'gemini-thinking'

    controllerMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/quant/deepscan') {
        return Promise.resolve({
          metrics: { net_worth: 123_000 },
        })
      }

      if (url === '/agents/sessions/stored-session/history') {
        return Promise.resolve([buildHistoryItem()])
      }

      return Promise.resolve([])
    })

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), {
      wrapper: queryClientWrapper,
    })

    await waitFor(() => {
      expect(result.current.chatHistory).toHaveLength(2)
    })

    expect(result.current.sessionId).toBe('stored-session')
    expect(result.current.modelPreference).toBe('gemini-thinking')
    expect(result.current.isEmptySession).toBe(false)
    expect(result.current.chatHistory.map((message) => message.content)).toEqual([
      'stored question',
      'Stored answer USD 100',
    ])
    expect(controllerMocks.scrollTranscriptToTop).toHaveBeenCalledTimes(1)
    expect(streamHookCalls.at(-1)).toMatchObject({
      sessionId: 'stored-session',
      modelPreference: 'gemini-thinking',
    })
    expect(scrollHookCalls.at(-1)).toMatchObject({
      isProcessing: false,
    })

    act(() => {
      const latestCall = streamHookCalls.at(-1) as { onRequestStarted?: () => void } | undefined
      latestCall?.onRequestStarted?.()
    })

    expect(controllerMocks.requestScrollToUserMessage).toHaveBeenCalledTimes(1)
  })

  it('starts a new session by aborting the current stream and clearing restored history', async () => {
    storage[SESSION_STORAGE_KEY] = 'stored-session'

    controllerMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/quant/deepscan') {
        return Promise.resolve({})
      }

      if (url === '/agents/sessions/stored-session/history') {
        return Promise.resolve([buildHistoryItem()])
      }

      return Promise.resolve([])
    })

    vi.spyOn(globalThis.crypto, 'randomUUID').mockReturnValue('fresh-session')

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), {
      wrapper: queryClientWrapper,
    })

    await waitFor(() => {
      expect(result.current.chatHistory).toHaveLength(2)
    })

    act(() => {
      result.current.handleNewSession()
    })

    expect(controllerMocks.abortActiveStream).toHaveBeenCalledTimes(1)
    expect(result.current.sessionId).toBe('fresh-session')
    expect(result.current.chatHistory).toEqual([])
    expect(result.current.isEmptySession).toBe(true)
    expect(storage[SESSION_STORAGE_KEY]).toBe('fresh-session')
  })

  it('ignores a stale empty history response after the user switches to a different session', async () => {
    const sessionAHistory = createDeferred<Array<ReturnType<typeof buildHistoryItem>>>()
    const sessionBHistory = createDeferred<Array<ReturnType<typeof buildHistoryItem>>>()

    controllerMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/quant/deepscan') {
        return Promise.resolve({})
      }

      if (url === '/agents/sessions/session-a/history') {
        return sessionAHistory.promise
      }

      if (url === '/agents/sessions/session-b/history') {
        return sessionBHistory.promise
      }

      return Promise.resolve([])
    })

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), {
      wrapper: queryClientWrapper,
    })

    act(() => {
      void result.current.handleSessionSelect('session-a')
      void result.current.handleSessionSelect('session-b')
    })

    await waitFor(() => {
      expect(result.current.sessionId).toBe('session-b')
    })

    await act(async () => {
      sessionBHistory.resolve([
        buildHistoryItem({
          id: 'hist-b',
          query: 'question B',
          response_summary: 'answer B',
          parts: [
            { type: 'text', text: 'answer B ' },
            { type: 'ref', fact_id: 'fact-b' },
          ],
          facts: [
            buildFact({
              id: 'fact-b',
              display_value: 'USD 200',
            }),
          ],
        }),
      ])
      await sessionBHistory.promise
    })

    await waitFor(() => {
      expect(result.current.chatHistory.map((message) => message.content)).toEqual([
        'question B',
        'answer B USD 200',
      ])
    })

    await act(async () => {
      sessionAHistory.resolve([])
      await sessionAHistory.promise
    })

    expect(result.current.sessionId).toBe('session-b')
    expect(result.current.chatHistory.map((message) => message.content)).toEqual([
      'question B',
      'answer B USD 200',
    ])
  })

  it('ignores a stale history response after the user starts a new session', async () => {
    const pendingHistory = createDeferred<Array<ReturnType<typeof buildHistoryItem>>>()

    controllerMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/quant/deepscan') {
        return Promise.resolve({})
      }

      if (url === '/agents/sessions/session-a/history') {
        return pendingHistory.promise
      }

      return Promise.resolve([])
    })

    vi.spyOn(globalThis.crypto, 'randomUUID').mockReturnValue('fresh-session')

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), {
      wrapper: queryClientWrapper,
    })

    act(() => {
      void result.current.handleSessionSelect('session-a')
    })

    await waitFor(() => {
      expect(result.current.sessionId).toBe('session-a')
    })

    act(() => {
      result.current.handleNewSession()
    })

    expect(result.current.sessionId).toBe('fresh-session')
    expect(result.current.chatHistory).toEqual([])

    await act(async () => {
      pendingHistory.resolve([
        buildHistoryItem({
          query: 'stale question',
          response_summary: 'stale answer',
        }),
      ])
      await pendingHistory.promise
    })

    expect(result.current.sessionId).toBe('fresh-session')
    expect(result.current.chatHistory).toEqual([])
  })

  it('ignores a stale same-session history response after new local chat activity starts', async () => {
    const pendingHistory = createDeferred<Array<ReturnType<typeof buildHistoryItem>>>()

    controllerMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/quant/deepscan') {
        return Promise.resolve({})
      }

      if (url === '/agents/sessions/session-a/history') {
        return pendingHistory.promise
      }

      return Promise.resolve([])
    })

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), {
      wrapper: queryClientWrapper,
    })

    act(() => {
      void result.current.handleSessionSelect('session-a')
    })

    await waitFor(() => {
      expect(result.current.sessionId).toBe('session-a')
    })

    act(() => {
      const latestCall = streamHookCalls.at(-1) as
        | {
            dispatchChatHistory?: (
              action: ReturnType<typeof chatPageActions.appendUserMessage>
            ) => void
            onRequestStarted?: () => void
          }
        | undefined

      latestCall?.dispatchChatHistory?.(
        chatPageActions.appendUserMessage({
          id: 1,
          role: 'user',
          content: 'live question',
          timestamp: '10:00:00',
        })
      )
      latestCall?.dispatchChatHistory?.(
        chatPageActions.appendLoadingMessage({
          id: 2,
          role: 'strategist',
          content: '',
          timestamp: '10:00:01',
          isLoading: true,
          sseComplete: false,
          thinkingSteps: [],
          parts: [],
          facts: [],
          sources: [],
          approvals: [],
          usage: null,
          durationMs: null,
          formulaFactIds: {},
          selectedFactId: null,
        })
      )
      latestCall?.onRequestStarted?.()
    })

    expect(result.current.chatHistory.map((message) => message.content)).toEqual([
      'live question',
      '',
    ])

    await act(async () => {
      pendingHistory.resolve([
        buildHistoryItem({
          query: 'stale question',
          response_summary: 'stale answer',
        }),
      ])
      await pendingHistory.promise
    })

    expect(result.current.sessionId).toBe('session-a')
    expect(result.current.chatHistory.map((message) => message.content)).toEqual([
      'live question',
      '',
    ])
  })

  it('swallows approval submission failures and leaves the local approval state unchanged', async () => {
    storage[SESSION_STORAGE_KEY] = 'stored-session'

    controllerMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/quant/deepscan') {
        return Promise.resolve({})
      }

      if (url === '/agents/sessions/stored-session/history') {
        return Promise.resolve([
          buildHistoryItem({
            approvals: [buildApproval()],
          }),
        ])
      }

      if (url === '/agents/approve') {
        return Promise.reject(new Error('Approval failed'))
      }

      return Promise.resolve([])
    })

    const { useChatPageController } = await import('../useChatPageController')
    const { result } = renderHook(() => useChatPageController(), {
      wrapper: queryClientWrapper,
    })

    await waitFor(() => {
      expect(result.current.chatHistory).toHaveLength(2)
    })

    const strategistMessage = result.current.chatHistory[1]
    expect(strategistMessage?.approvals?.[0]?.status).toBe('pending')

    await expect(
      result.current.handleApprovalDecision(strategistMessage.id, 'proposal-1', true)
    ).resolves.toBeUndefined()

    expect(result.current.chatHistory[1]?.approvals?.[0]?.status).toBe('pending')
  })
})
