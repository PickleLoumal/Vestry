/**
 * useAgentAnalyzeStream (VES-168 event-sourcing rewrite).
 *
 * The hook delegates transport ownership to the resident chat stream — it is a thin layer over
 * the resident {@link ChatTranscriptStore} (turn lifecycle) and the
 * {@link ChatWsClient} (op transport) exposed by {@link ChatStreamProvider}.
 * These tests mount the hook inside a real provider with a faked WS client and
 * assert the store mutations + the ops sent on the wire. The deep projection /
 * canonical replay behaviour lives in `chatTranscriptStore.test.ts`.
 */

import { ChatStreamProvider, useChatStream } from '@/components/chat/ChatStreamProvider'
import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import type { CanonicalChatNotification } from '@/shared/api/ws'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { type ReactNode, useEffect, useState } from 'react'
import 'fake-indexeddb/auto'

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { chatPageActions } from '../chatPageReducer'
import type { ChatMention } from '../mentions/types'
import type { ChatMessage, ToolPermissionState } from '../types'
import { useAgentAnalyzeStream } from '../useAgentAnalyzeStream'

vi.mock('../chatModelSelection', () => ({
  chatModelReasoningEffort: (modelId: string) =>
    modelId.includes('none') ? 'off' : modelId.includes('max') ? 'max' : 'high',
  getModelById: (modelId: string) => ({
    id: modelId,
    provider: modelId.startsWith('gemini') ? 'gemini' : modelId.startsWith('glm') ? 'glm' : 'xai',
    providerModel: modelId.startsWith('gemini')
      ? 'gemini-3-flash-preview'
      : modelId.startsWith('glm-5.1')
        ? 'glm-5.1'
        : modelId.startsWith('glm')
          ? 'glm-5.2'
          : 'grok-4.3-latest',
  }),
}))

vi.mock('../utils', () => ({ getTimeCode: () => '10:00:00' }))

const automationApiMocks = vi.hoisted(() => ({
  runAutomationNow: vi.fn(async () => undefined),
}))

vi.mock('@/features/automations/api', () => ({
  runAutomationNow: automationApiMocks.runAutomationNow,
}))

// ChatStreamProvider now reads the authed user (user-scoped session reset), so
// the provider-backed harness must supply a UserAuthContext value.
const authCapabilities = vi.hoisted(() => ({ financialMissions: false }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: { id: 'user-1', username: 'user-1', displayName: null, capabilities: authCapabilities },
  }),
}))

const wsMocks = vi.hoisted(() => {
  class FakeChatWsClient {
    static latest: FakeChatWsClient | null = null
    static forkReplayError: Error | null = null
    static turnStartError: Error | null = null
    handlers: Record<string, (...args: unknown[]) => void> = {}
    constructor() {
      FakeChatWsClient.latest = this
    }
    setHandlers(handlers: Record<string, (...args: unknown[]) => void>) {
      this.handlers = handlers
    }
    connect = vi.fn(async (sessionId: string) => {
      if (sessionId === 'thread-fork' && FakeChatWsClient.forkReplayError) {
        this.handlers.onBootstrapError?.(FakeChatWsClient.forkReplayError, false)
        return
      }
      if (sessionId === 'thread-fork') await this.handlers.onReplayComplete?.(0)
    })
    close = vi.fn()
    send = vi.fn()
    interruptResolve: (() => void) | null = null
    request = vi.fn(async (request: Record<string, unknown>) => {
      this.send(request)
      if (request.method === 'turn/start') {
        if (FakeChatWsClient.turnStartError) throw FakeChatWsClient.turnStartError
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
      if (request.method === 'turn/interrupt') {
        await new Promise<void>((resolve) => {
          this.interruptResolve = resolve
        })
      }
      if (request.method === 'thread/fork') {
        return { thread: { id: 'thread-fork' } }
      }
      return {}
    })
    canonicalSeq = 0
    emitCanonical(message: CanonicalChatNotification) {
      this.handlers.onCanonicalNotification?.(message, ++this.canonicalSeq)
      if (message.type === 'turn/started') this.handlers.onTurnStarted?.(message)
      if (message.type === 'turn/completed') this.handlers.onTurnCompleted?.(message)
    }
    emitSidecar(envelope: RuntimeEnvelope) {
      this.handlers.onSidecarEnvelope?.(envelope)
    }
    getLastSeq = vi.fn(() => 0)
    resetSessionSeq = vi.fn()
    resetAllSessionState = vi.fn()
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

const wrapper = ({ children }: { children: ReactNode }) => {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: { queries: { retry: false } },
      })
  )
  useEffect(() => () => queryClient.clear(), [queryClient])
  return (
    <QueryClientProvider client={queryClient}>
      <ChatStreamProvider>{children}</ChatStreamProvider>
    </QueryClientProvider>
  )
}

const SESSION_ID = 'session-1'

interface HarnessOptions {
  input?: string
  chatHistory?: ChatMessage[]
  currentRoute?: string | null
  modelPreference?: string
  sessionId?: string
}

const setInput = vi.fn()
const setMentions = vi.fn()

class TestBroadcastChannel {
  onmessage: ((event: MessageEvent) => void) | null = null
  postMessage(_data: unknown): void {}
  close(): void {}
}

function useHarness(options: HarnessOptions = {}) {
  const stream = useChatStream()
  const sessionId = options.sessionId ?? SESSION_ID
  useEffect(() => {
    stream.connect(sessionId)
  }, [sessionId, stream.connect])
  useEffect(() => {
    if (options.chatHistory) {
      stream.store.dispatch(sessionId, chatPageActions.replaceHistory(options.chatHistory))
    }
  }, [options.chatHistory, sessionId, stream.store])
  const analyze = useAgentAnalyzeStream({
    input: options.input ?? '',
    mentions: [],
    sessionId,
    currentRoute: options.currentRoute,
    modelPreference: options.modelPreference ?? 'reasoning',
  })
  return { stream, analyze }
}

const sentOps = () => wsMocks.FakeChatWsClient.latest?.send.mock.calls.map((c) => c[0]) ?? []
const lastOp = () => sentOps().at(-1) as Record<string, unknown> | undefined

const completeInitialReplay = async () => {
  await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
  await act(async () => {
    await wsMocks.FakeChatWsClient.latest?.handlers.onReplayComplete?.(0)
  })
}

const userMessage = (
  id: number,
  content: string,
  interactionId: string,
  mentions?: ChatMention[]
): ChatMessage => ({
  id,
  role: 'user',
  content,
  timestamp: '10:00:00',
  interactionId,
  mentions,
})

const strategistMessage = (id: number, interactionId: string): ChatMessage => ({
  id,
  role: 'strategist',
  content: 'answer',
  timestamp: '10:00:00',
  interactionId,
  isLoading: false,
})

describe('useAgentAnalyzeStream — send', () => {
  beforeEach(() => {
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
    wsMocks.FakeChatWsClient.latest = null
    setInput.mockClear()
    setMentions.mockClear()
    automationApiMocks.runAutomationNow.mockClear()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('starts an optimistic local turn and sends canonical turn/start', async () => {
    const { result } = renderHook(() => useHarness({ input: 'hello world' }), { wrapper })
    await completeInitialReplay()

    await act(async () => {
      await result.current.analyze.handleSend()
    })

    const snap = result.current.stream.store.getSnapshot(SESSION_ID)
    expect(snap.isProcessing).toBe(true)
    expect(snap.messages.map((m) => m.role)).toEqual(['user', 'strategist'])
    expect(snap.messages[0].content).toBe('hello world')

    expect(lastOp()).toMatchObject({
      method: 'turn/start',
      params: {
        threadId: SESSION_ID,
        input: [{ type: 'text', text: 'hello world' }],
        model: 'grok-4.3-latest',
        effort: 'high',
        responsesapiClientMetadata: { enable_web_search: 'true' },
      },
    })
    expect(setInput).not.toHaveBeenCalled()
  })

  it('sends the displayed follow-up without hidden expansion or clearing the composer draft', async () => {
    const { result } = renderHook(() => useHarness({ input: 'my unfinished draft' }), { wrapper })
    await completeInitialReplay()
    setInput.mockClear()
    await act(async () => {
      await result.current.analyze.handleFollowUp({
        kind: 'question',
        label: 'Which costs increased?',
        prompt: 'Compare costs and create a new monthly budget.',
      })
    })
    expect(lastOp()).toMatchObject({
      method: 'turn/start',
      params: {
        threadId: SESSION_ID,
        input: [{ type: 'text', text: 'Which costs increased?' }],
      },
    })
    expect(result.current.stream.store.getSnapshot(SESSION_ID).messages[0].content).toBe(
      'Which costs increased?'
    )
    expect(setInput).not.toHaveBeenCalled()
  })

  it('passes the current route through canonical turn/start', async () => {
    const { result } = renderHook(
      () => useHarness({ input: 'what should I do here?', currentRoute: '/transactions' }),
      { wrapper }
    )
    await completeInitialReplay()

    await act(async () => {
      await result.current.analyze.handleSend()
    })

    expect(lastOp()).toMatchObject({
      method: 'turn/start',
      params: {
        input: [{ type: 'text', text: 'what should I do here?' }],
        responsesapiClientMetadata: { current_route: '/transactions' },
      },
    })
  })

  it.each([false, true])(
    'honors Mission runtime availability (%s) at the transport boundary',
    async (enabled) => {
      authCapabilities.financialMissions = enabled
      const { result } = renderHook(() => useHarness(), { wrapper })
      await completeInitialReplay()

      await act(async () => {
        await result.current.analyze.handleSend({
          query: 'Assess my cash safety for the next 45 days.',
          mentions: [],
          financialMissionIntent: {
            mode: 'required',
            sourceId: 'cash-safety-45-days',
          },
        })
      })

      const metadata = (lastOp().params as { responsesapiClientMetadata: Record<string, unknown> })
        .responsesapiClientMetadata
      if (enabled) {
        expect(metadata).toMatchObject({
          financial_mission_mode: 'required',
          financial_mission_source_id: 'cash-safety-45-days',
        })
      } else {
        expect(metadata).not.toHaveProperty('financial_mission_mode')
        expect(metadata).not.toHaveProperty('financial_mission_source_id')
      }
      authCapabilities.financialMissions = false
    }
  )

  it('sends the canonical GLM off profile', async () => {
    const { result } = renderHook(
      () => useHarness({ input: 'hello glm', modelPreference: 'glm-5.2-effort-none' }),
      { wrapper }
    )
    await completeInitialReplay()

    await act(async () => {
      await result.current.analyze.handleSend()
    })

    expect(lastOp()).toMatchObject({
      method: 'turn/start',
      params: {
        input: [{ type: 'text', text: 'hello glm' }],
        model: 'glm-5.2',
        effort: 'none',
      },
    })
  })

  it('sends the canonical GLM high profile', async () => {
    const { result } = renderHook(
      () => useHarness({ input: 'hello glm thinking', modelPreference: 'glm-5.2-effort-high' }),
      { wrapper }
    )
    await completeInitialReplay()

    await act(async () => {
      await result.current.analyze.handleSend()
    })

    expect(lastOp()).toMatchObject({
      method: 'turn/start',
      params: {
        input: [{ type: 'text', text: 'hello glm thinking' }],
        model: 'glm-5.2',
        effort: 'high',
      },
    })
  })

  it('sends the canonical GLM max profile', async () => {
    const { result } = renderHook(
      () => useHarness({ input: 'hello glm max', modelPreference: 'glm-5.2-effort-max' }),
      { wrapper }
    )
    await completeInitialReplay()

    await act(async () => {
      await result.current.analyze.handleSend()
    })

    expect(lastOp()).toMatchObject({
      method: 'turn/start',
      params: { model: 'glm-5.2', effort: 'max' },
    })
  })

  it('does not send when the query is blank', async () => {
    const { result } = renderHook(() => useHarness({ input: '   ' }), { wrapper })
    await act(async () => {
      await result.current.analyze.handleSend()
    })
    expect(sentOps()).toHaveLength(0)
  })
})

describe('useAgentAnalyzeStream — edit & regenerate', () => {
  beforeEach(() => {
    wsMocks.FakeChatWsClient.latest = null
    wsMocks.FakeChatWsClient.forkReplayError = null
    wsMocks.FakeChatWsClient.turnStartError = null
    setInput.mockClear()
    setMentions.mockClear()
    automationApiMocks.runAutomationNow.mockClear()
  })

  it.each(['replay', 'submission'])(
    'keeps the source and draft after fork %s fails',
    async (stage) => {
      const history = [
        userMessage(1, 'first prompt', 'int-1'),
        strategistMessage(2, 'int-1'),
        userMessage(3, 'second prompt', 'int-2'),
      ]
      const { result } = renderHook(() => useHarness({ chatHistory: history }), { wrapper })
      await completeInitialReplay()
      act(() => {
        result.current.stream.store.dispatch(SESSION_ID, chatPageActions.replaceHistory(history))
      })
      if (stage === 'replay') {
        wsMocks.FakeChatWsClient.forkReplayError = new Error(
          'Answer document does not identify the active conversation'
        )
      } else {
        wsMocks.FakeChatWsClient.turnStartError = Object.assign(new Error('Turn start rejected'), {
          code: 'TURN_START_FAILED',
        })
      }

      await act(async () => {
        await expect(
          result.current.analyze.handleEditMessage('int-2', {
            query: 'edited prompt',
            mentions: [],
          })
        ).rejects.toThrow()
      })

      expect(setInput).not.toHaveBeenCalled()
      expect(setMentions).not.toHaveBeenCalled()
      expect(result.current.stream.store.getSnapshot(SESSION_ID).messages).toEqual(history)
      if (stage === 'replay') {
        expect(sentOps().some((op) => op.method === 'turn/start')).toBe(false)
      }
    }
  )

  it('edit forks before the target turn and starts a regular turn in the fork', async () => {
    const history = [userMessage(1, 'original', 'int-1'), strategistMessage(2, 'int-1')]
    const { result } = renderHook(() => useHarness({ chatHistory: history }), { wrapper })
    await completeInitialReplay()
    act(() => {
      result.current.stream.store.dispatch(SESSION_ID, chatPageActions.replaceHistory(history))
    })
    const sourceClient = wsMocks.FakeChatWsClient.latest

    await act(async () => {
      await expect(
        result.current.analyze.handleEditMessage('int-1', { query: 'edited prompt', mentions: [] })
      ).resolves.toEqual({ threadId: 'thread-fork', accepted: true })
    })
    await waitFor(() => {
      expect(wsMocks.FakeChatWsClient.latest?.connect).toHaveBeenCalledWith('thread-fork', 0)
    })

    const snap = result.current.stream.store.getSnapshot('thread-fork')
    expect(snap.messages.map((m) => m.role)).toEqual(['user', 'strategist'])
    expect(snap.messages[0].content).toBe('edited prompt')
    expect(snap.isProcessing).toBe(true)

    expect(sourceClient?.send.mock.calls[0]?.[0]).toMatchObject({
      method: 'thread/fork',
      params: { threadId: SESSION_ID, beforeTurnId: 'int-1', excludeTurns: true },
    })
    expect(lastOp()).toMatchObject({
      method: 'turn/start',
      params: {
        threadId: 'thread-fork',
        input: [{ type: 'text', text: 'edited prompt' }],
      },
    })
    expect(setInput).not.toHaveBeenCalled()
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
  })

  it('regenerate forks before the target turn and resubmits its user input', async () => {
    const mentions: ChatMention[] = [
      {
        type: 'account',
        id: 'acc-pluse',
        label_snapshot: 'Pluse HKD',
        account_type: 'credit_card',
        currency_code: 'HKD',
        card_network: 'unionpay',
        card_last4: '1785',
      },
    ]
    const history = [
      userMessage(1, '@Pluse HKD installment', 'int-1', mentions),
      strategistMessage(2, 'int-1'),
    ]
    const { result } = renderHook(() => useHarness({ chatHistory: history }), { wrapper })
    await completeInitialReplay()
    act(() => {
      result.current.stream.store.dispatch(SESSION_ID, chatPageActions.replaceHistory(history))
    })
    const sourceClient = wsMocks.FakeChatWsClient.latest

    await act(async () => {
      await result.current.analyze.handleRegenerate(2)
    })
    await waitFor(() => {
      expect(wsMocks.FakeChatWsClient.latest?.connect).toHaveBeenCalledWith('thread-fork', 0)
    })

    expect(sourceClient?.send.mock.calls[0]?.[0]).toMatchObject({
      method: 'thread/fork',
      params: { threadId: SESSION_ID, beforeTurnId: 'int-1' },
    })
    expect(lastOp()).toMatchObject({
      method: 'turn/start',
      params: {
        threadId: 'thread-fork',
        input: [
          { type: 'text', text: '@Pluse HKD installment' },
          { type: 'mention', name: 'Pluse HKD', path: 'account://acc-pluse' },
        ],
      },
    })
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
  })

  it('regenerate queues a new Automation run for an Automation attempt session', async () => {
    const automationId = 'd0cde512-06d7-41d8-8c84-64e1f4581b1d'
    const sessionId = `automation:${automationId}:run:e98dbda0-b550-48d3-b8bb-54d8c259586e:attempt:2`
    const history = [userMessage(1, 'consolidate profile', 'int-1'), strategistMessage(2, 'int-1')]
    const { result } = renderHook(() => useHarness({ chatHistory: history, sessionId }), {
      wrapper,
    })
    await completeInitialReplay()
    act(() => {
      result.current.stream.store.dispatch(sessionId, chatPageActions.replaceHistory(history))
    })

    await act(async () => {
      await result.current.analyze.handleRegenerate(2)
    })

    expect(automationApiMocks.runAutomationNow).toHaveBeenCalledWith(automationId)
    expect(wsMocks.FakeChatWsClient.latest?.send).not.toHaveBeenCalledWith(
      expect.objectContaining({ method: 'thread/fork' })
    )
  })
})

describe('useAgentAnalyzeStream — interrupt', () => {
  beforeEach(() => {
    wsMocks.FakeChatWsClient.latest = null
    setInput.mockClear()
    setMentions.mockClear()
  })

  it('Stop waits for canonical interrupted completion and preserves the visible turn until then', async () => {
    const { result } = renderHook(() => useHarness({ input: 'draft prompt' }), { wrapper })

    await completeInitialReplay()

    await act(async () => {
      await result.current.analyze.handleSend()
    })
    expect(result.current.stream.store.getSnapshot(SESSION_ID).isProcessing).toBe(true)

    const interrupt = result.current.analyze.interruptActiveRun()

    await waitFor(() =>
      expect(
        sentOps().find((op) => (op as { method: string }).method === 'turn/interrupt')
      ).toMatchObject({
        method: 'turn/interrupt',
        params: { threadId: SESSION_ID, turnId: 'server-turn-id' },
      })
    )
    expect(result.current.stream.store.getSnapshot(SESSION_ID).isProcessing).toBe(true)
    expect(result.current.stream.store.getSnapshot(SESSION_ID).messages[0]?.content).toBe(
      'draft prompt'
    )

    await act(async () => {
      wsMocks.FakeChatWsClient.latest?.emitCanonical({
        type: 'turn/started',
        threadId: SESSION_ID,
        turn: {
          id: 'server-turn-id',
          items: [],
          itemsView: 'notLoaded',
          error: null,
          status: 'inProgress',
          startedAt: null,
          completedAt: null,
          durationMs: null,
        },
      })
      wsMocks.FakeChatWsClient.latest?.emitCanonical({
        type: 'turn/completed',
        threadId: SESSION_ID,
        turn: {
          id: 'server-turn-id',
          items: [],
          itemsView: 'notLoaded',
          error: null,
          status: 'interrupted',
          startedAt: null,
          completedAt: null,
          durationMs: null,
        },
      })
      wsMocks.FakeChatWsClient.latest?.interruptResolve?.()
      await interrupt
    })
    const snap = result.current.stream.store.getSnapshot(SESSION_ID)
    expect(snap.isProcessing).toBe(false)
    expect(snap.messages[0]?.content).toBe('draft prompt')
  })

  it('interrupt is a no-op when there is no active run', async () => {
    const { result } = renderHook(() => useHarness(), { wrapper })
    await act(async () => {
      await result.current.analyze.interruptActiveRun()
    })
    expect(sentOps()).toHaveLength(0)
  })
})

describe('useAgentAnalyzeStream — tool permission', () => {
  beforeEach(() => {
    wsMocks.FakeChatWsClient.latest = null
  })

  const permission: ToolPermissionState = {
    callId: 'call-1',
    toolName: 'remember',
    status: 'pending',
    arguments: {},
  } as ToolPermissionState

  it('keeps permission pending after RPC acknowledgement until the canonical event arrives', async () => {
    const { result } = renderHook(() => useHarness(), { wrapper })
    await completeInitialReplay()
    const runId = 'permission-run'
    act(() => {
      wsMocks.FakeChatWsClient.latest?.emitCanonical({
        type: 'turn/started',
        threadId: SESSION_ID,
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
      wsMocks.FakeChatWsClient.latest?.emitSidecar({
        globalSeq: 1,
        event: {
          event: 'tool_permission_request',
          run_id: runId,
          sequence: 1,
          call_id: permission.callId,
          tool_name: permission.toolName,
          display: null,
          arguments: {},
          reason: null,
          matched_rule: null,
        } as RuntimeStreamEvent,
      })
    })
    const pendingMessage = result.current.stream.store
      .getSnapshot(SESSION_ID)
      .messages.find((message) =>
        message.toolPermissions?.some((candidate) => candidate.callId === permission.callId)
      )
    const pendingPermission = pendingMessage?.toolPermissions?.find(
      (candidate) => candidate.callId === permission.callId
    )
    expect(pendingMessage).toBeDefined()
    expect(pendingPermission).toMatchObject({ status: 'pending' })
    await act(async () => {
      await result.current.analyze.handleToolPermissionDecision(
        pendingMessage?.id ?? 0,
        pendingPermission ?? permission,
        true
      )
    })

    expect(lastOp()).toMatchObject({
      method: 'vestry/toolPermission/resolve',
      params: { callId: 'call-1', approved: true },
    })
    expect(
      result.current.stream.store
        .getSnapshot(SESSION_ID)
        .messages.flatMap((message) => message.toolPermissions ?? [])
        .find((candidate) => candidate.callId === permission.callId)
    ).toMatchObject({ status: 'pending' })

    act(() => {
      wsMocks.FakeChatWsClient.latest?.emitSidecar({
        globalSeq: 2,
        event: {
          event: 'tool_permission_resolved',
          run_id: runId,
          sequence: 2,
          call_id: permission.callId,
          tool_name: permission.toolName,
          display: null,
          decision: 'allow',
          reason: 'User decision.',
          matched_rule: 'user-decision',
          answers: null,
        } as RuntimeStreamEvent,
      })
    })
    expect(
      result.current.stream.store
        .getSnapshot(SESSION_ID)
        .messages.flatMap((message) => message.toolPermissions ?? [])
        .find((candidate) => candidate.callId === permission.callId)
    ).toMatchObject({ status: 'allowed' })
  })

  it('carries Messages reviewed fields and approval scope through the existing resolve transport', async () => {
    const messagePermission = { ...permission, toolName: 'messages_send_message' }
    const history = [
      { ...strategistMessage(5, 'messages-x'), toolPermissions: [messagePermission] },
    ]
    const { result } = renderHook(() => useHarness({ chatHistory: history }), { wrapper })
    await completeInitialReplay()
    const answers = {
      mode: 'once',
      text: 'Reviewed message',
      recipients: '["+85211112222"]',
      attachments: '[]',
    }
    await act(async () => {
      await result.current.analyze.handleToolPermissionDecision(5, messagePermission, true, answers)
    })
    expect(lastOp()).toMatchObject({
      method: 'vestry/toolPermission/resolve',
      params: { callId: messagePermission.callId, approved: true, answers },
    })
  })

  it('keeps a permission pending when the resolution request fails', async () => {
    const history = [{ ...strategistMessage(5, 'int-x'), toolPermissions: [permission] }]
    const { result } = renderHook(() => useHarness({ chatHistory: history }), { wrapper })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    await act(async () => {
      await wsMocks.FakeChatWsClient.latest?.handlers.onReplayComplete?.(0)
    })
    act(() =>
      result.current.stream.store.dispatch(SESSION_ID, chatPageActions.replaceHistory(history))
    )
    wsMocks.FakeChatWsClient.latest?.request.mockRejectedValueOnce(
      new Error('Permission transport unavailable')
    )

    await expect(
      result.current.analyze.handleToolPermissionDecision(5, permission, true)
    ).rejects.toThrow('Permission transport unavailable')

    const msg = result.current.stream.store.getSnapshot(SESSION_ID).messages.find((m) => m.id === 5)
    expect(msg?.toolPermissions?.[0]?.status).toBe('pending')
  })

  it('submits ask-user answers with the tool permission op', async () => {
    const history = [strategistMessage(5, 'int-x')]
    const { result } = renderHook(() => useHarness({ chatHistory: history }), { wrapper })
    await waitFor(() => expect(wsMocks.FakeChatWsClient.latest).not.toBeNull())
    await act(async () => {
      await wsMocks.FakeChatWsClient.latest?.handlers.onReplayComplete?.(0)
    })
    await act(async () => {
      await result.current.analyze.handleAskUserQuestionSubmit(5, permission, { q1: 'yes' })
    })

    expect(lastOp()).toMatchObject({
      method: 'vestry/toolPermission/resolve',
      params: { callId: 'call-1', approved: true, answers: { q1: 'yes' } },
    })
  })
})
