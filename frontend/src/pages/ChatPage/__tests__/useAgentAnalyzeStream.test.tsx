/**
 * useAgentAnalyzeStream (VES-168 event-sourcing rewrite).
 *
 * The hook no longer drives an SSE stream itself — it is a thin delegator over
 * the resident {@link ChatTranscriptStore} (turn lifecycle) and the
 * {@link ChatWsClient} (op transport) exposed by {@link ChatStreamProvider}.
 * These tests mount the hook inside a real provider with a faked WS client and
 * assert the store mutations + the ops sent on the wire. The deep projection /
 * replay behaviour lives in `chatTranscriptStore.test.ts` and
 * `chatHistoryFromEvents.test.ts`.
 */

import { ChatStreamProvider, useChatStream } from '@/components/chat/ChatStreamProvider'
import { act, renderHook } from '@testing-library/react'
import { type ReactNode, useEffect } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ChatMention } from '../mentions/types'
import type { ChatMessage, ToolPermissionState } from '../types'
import { useAgentAnalyzeStream } from '../useAgentAnalyzeStream'

vi.mock('../chatModelSelection', () => ({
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
  providerOptionsForChatModel: (modelId: string) => {
    if (!modelId.startsWith('glm')) return undefined
    if (modelId.startsWith('glm-5.1')) {
      return { thinking: modelId === 'glm-5.1-thinking' }
    }
    if (
      modelId === 'glm-thinking-max' ||
      modelId === 'glm-5.2-effort-max' ||
      modelId.endsWith('-max')
    ) {
      return { thinking: true, reasoning_effort: 'max' as const }
    }
    if (
      modelId === 'glm-thinking' ||
      modelId === 'glm-5.2-effort-high' ||
      modelId.includes('effort-high')
    ) {
      return { thinking: true, reasoning_effort: 'high' as const }
    }
    if (modelId.includes('effort-') && !modelId.endsWith('-none') && !modelId.endsWith('-minimal')) {
      const effort = modelId.split('effort-')[1]
      return { thinking: true, reasoning_effort: effort as 'high' }
    }
    return { thinking: false }
  },
}))

vi.mock('../utils', () => ({ getTimeCode: () => '10:00:00' }))

// ChatStreamProvider now reads the authed user (user-scoped session reset), so
// the provider-backed harness must supply a UserAuthContext value.
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'user-1', username: 'user-1', displayName: null } }),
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
    connect = vi.fn(async () => {})
    close = vi.fn()
    send = vi.fn()
    getLastSeq = vi.fn(() => 0)
    resetSessionSeq = vi.fn()
    resetAllSessionState = vi.fn()
  }
  return { FakeChatWsClient }
})

vi.mock('@/shared/api/ws', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match exported class.
  ChatWsClient: wsMocks.FakeChatWsClient,
}))

const wrapper = ({ children }: { children: ReactNode }) => (
  <ChatStreamProvider>{children}</ChatStreamProvider>
)

const SESSION_ID = 'session-1'

interface HarnessOptions {
  input?: string
  chatHistory?: ChatMessage[]
  currentRoute?: string | null
  modelPreference?: string
}

const setInput = vi.fn()
const setMentions = vi.fn()

function useHarness(options: HarnessOptions = {}) {
  const stream = useChatStream()
  useEffect(() => {
    stream.connect(SESSION_ID)
  }, [stream.connect])
  const analyze = useAgentAnalyzeStream({
    input: options.input ?? '',
    setInput,
    mentions: [],
    setMentions,
    sessionId: SESSION_ID,
    currentRoute: options.currentRoute,
    modelPreference: options.modelPreference ?? 'reasoning',
    chatHistory: options.chatHistory ?? [],
  })
  return { stream, analyze }
}

const sentOps = () => wsMocks.FakeChatWsClient.latest?.send.mock.calls.map((c) => c[0]) ?? []
const lastOp = () => sentOps().at(-1) as Record<string, unknown> | undefined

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
    wsMocks.FakeChatWsClient.latest = null
    setInput.mockClear()
    setMentions.mockClear()
  })

  it('starts an optimistic local turn and sends a user_turn op', async () => {
    const { result } = renderHook(() => useHarness({ input: 'hello world' }), { wrapper })

    await act(async () => {
      await result.current.analyze.handleSend()
    })

    const snap = result.current.stream.store.getSnapshot(SESSION_ID)
    expect(snap.isProcessing).toBe(true)
    expect(snap.messages.map((m) => m.role)).toEqual(['user', 'strategist'])
    expect(snap.messages[0].content).toBe('hello world')

    expect(lastOp()).toMatchObject({
      op: 'user_turn',
      query: 'hello world',
      mode: 'new',
      provider: 'xai',
      enable_web_search: true,
    })
    expect(setInput).toHaveBeenCalledWith('')
  })

  it('passes the current route through the user_turn op for path-filtered skills', async () => {
    const { result } = renderHook(
      () => useHarness({ input: 'what should I do here?', currentRoute: '/transactions' }),
      { wrapper }
    )

    await act(async () => {
      await result.current.analyze.handleSend()
    })

    expect(lastOp()).toMatchObject({
      op: 'user_turn',
      query: 'what should I do here?',
      current_route: '/transactions',
    })
  })

  it('sends GLM fast mode with thinking disabled', async () => {
    const { result } = renderHook(
      () => useHarness({ input: 'hello glm', modelPreference: 'glm' }),
      { wrapper }
    )

    await act(async () => {
      await result.current.analyze.handleSend()
    })

    expect(lastOp()).toMatchObject({
      op: 'user_turn',
      query: 'hello glm',
      provider: 'glm',
      provider_model: 'glm-5.2',
      provider_options: { thinking: false },
    })
  })

  it('sends GLM thinking mode with thinking enabled', async () => {
    const { result } = renderHook(
      () => useHarness({ input: 'hello glm thinking', modelPreference: 'glm-thinking' }),
      { wrapper }
    )

    await act(async () => {
      await result.current.analyze.handleSend()
    })

    expect(lastOp()).toMatchObject({
      op: 'user_turn',
      query: 'hello glm thinking',
      provider: 'glm',
      provider_model: 'glm-5.2',
      provider_options: { thinking: true, reasoning_effort: 'high' },
    })
  })

  it('sends GLM max reasoning effort for glm-thinking-max', async () => {
    const { result } = renderHook(
      () => useHarness({ input: 'hello glm max', modelPreference: 'glm-thinking-max' }),
      { wrapper }
    )

    await act(async () => {
      await result.current.analyze.handleSend()
    })

    expect(lastOp()).toMatchObject({
      op: 'user_turn',
      provider: 'glm',
      provider_model: 'glm-5.2',
      provider_options: { thinking: true, reasoning_effort: 'max' },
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
    setInput.mockClear()
    setMentions.mockClear()
  })

  it('edit branches from the target user row with mode=edit + expected tip', async () => {
    const history = [userMessage(1, 'original', 'int-1'), strategistMessage(2, 'int-1')]
    const { result } = renderHook(() => useHarness({ chatHistory: history }), { wrapper })

    await act(async () => {
      await result.current.analyze.handleEditMessage(1, 'edited prompt')
    })

    const snap = result.current.stream.store.getSnapshot(SESSION_ID)
    // Branch replaced history with [editedUser, loading].
    expect(snap.messages.map((m) => m.role)).toEqual(['user', 'strategist'])
    expect(snap.messages[0].content).toBe('edited prompt')
    expect(snap.isProcessing).toBe(true)

    expect(lastOp()).toMatchObject({
      op: 'user_turn',
      mode: 'edit',
      interaction_id: 'int-1',
      query: 'edited prompt',
      expected_active_tip_interaction_id: 'int-1',
    })
  })

  it('regenerate reuses the strategist row with mode=regenerate', async () => {
    const mentions: ChatMention[] = [
      {
        type: 'account',
        id: 'acc-pluse',
        label_snapshot: 'Pluse HKD',
        account_type: 'liability',
        subtype: 'credit_card',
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

    await act(async () => {
      await result.current.analyze.handleRegenerate(2)
    })

    expect(lastOp()).toMatchObject({
      op: 'user_turn',
      mode: 'regenerate',
      interaction_id: 'int-1',
      query: '@Pluse HKD installment',
      mentions,
    })
  })
})

describe('useAgentAnalyzeStream — interrupt', () => {
  beforeEach(() => {
    wsMocks.FakeChatWsClient.latest = null
    setInput.mockClear()
    setMentions.mockClear()
  })

  it('Stop sends an interrupt op, cancels the run, and restores the prompt', async () => {
    const { result } = renderHook(() => useHarness({ input: 'draft prompt' }), { wrapper })

    await act(async () => {
      await result.current.analyze.handleSend()
    })
    expect(result.current.stream.store.getSnapshot(SESSION_ID).isProcessing).toBe(true)

    act(() => {
      result.current.analyze.interruptActiveRun({ restorePromptIfNoThinking: true })
    })

    expect(sentOps().some((op) => (op as { op: string }).op === 'interrupt')).toBe(true)
    const snap = result.current.stream.store.getSnapshot(SESSION_ID)
    expect(snap.isProcessing).toBe(false)
    // No thinking had started → the prompt is restored to the composer.
    expect(setInput).toHaveBeenCalledWith('draft prompt')
  })

  it('interrupt is a no-op when there is no active run', () => {
    const { result } = renderHook(() => useHarness(), { wrapper })
    act(() => {
      result.current.analyze.interruptActiveRun()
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

  it('resolves a tool permission op and updates the card', async () => {
    const history = [strategistMessage(5, 'int-x')]
    const { result } = renderHook(() => useHarness({ chatHistory: history }), { wrapper })
    // Seed the message into the store so the dispatch has a target.
    act(() => {
      result.current.stream.store.hydrateLegacy(SESSION_ID, history, 6)
    })

    await act(async () => {
      await result.current.analyze.handleToolPermissionDecision(5, permission, true)
    })

    expect(lastOp()).toMatchObject({ op: 'tool_permission', call_id: 'call-1', approved: true })
    const msg = result.current.stream.store.getSnapshot(SESSION_ID).messages.find((m) => m.id === 5)
    expect(msg?.toolPermissions?.[0]?.status).toBe('allowed')
  })

  it('submits ask-user answers with the tool permission op', async () => {
    const history = [strategistMessage(5, 'int-x')]
    const { result } = renderHook(() => useHarness({ chatHistory: history }), { wrapper })
    act(() => {
      result.current.stream.store.hydrateLegacy(SESSION_ID, history, 6)
    })

    await act(async () => {
      await result.current.analyze.handleAskUserQuestionSubmit(5, permission, { q1: 'yes' })
    })

    expect(lastOp()).toMatchObject({
      op: 'tool_permission',
      call_id: 'call-1',
      approved: true,
      answers: { q1: 'yes' },
    })
  })
})
