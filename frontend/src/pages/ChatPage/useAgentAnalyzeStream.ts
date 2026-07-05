import { useChatStream } from '@/components/chat/ChatStreamProvider'
import { type Dispatch, type SetStateAction, useCallback } from 'react'
import { getModelById } from './chatModelSelection'
import { chatPageActions } from './chatPageReducer'
import { buildAskedQuestionTimelineEvent } from './chatStreamUtils'
import type { ChatMention } from './mentions/types'
import type { ChatMessage, ToolPermissionState } from './types'

export interface InterruptActiveStreamOptions {
  removeLoadingMessage?: boolean
  restorePromptIfNoThinking?: boolean
}

interface UseAgentAnalyzeStreamOptions {
  input: string
  setInput: Dispatch<SetStateAction<string>>
  mentions: ChatMention[]
  setMentions: (mentions: ChatMention[]) => void
  sessionId: string
  currentRoute?: string | null
  modelPreference: string
  webSearchEnabled: boolean
  chatHistory: ChatMessage[]
}

interface UseAgentAnalyzeStreamResult {
  /** Explicit Stop only — never used for session switches (the run is server-owned). */
  interruptActiveRun: (options?: InterruptActiveStreamOptions) => void
  handleSend: (payload?: { query: string; mentions: ChatMention[] }) => Promise<void>
  handleEditMessage: (messageId: number, newContent: string) => Promise<void>
  handleRegenerate: (messageId: number) => Promise<void>
  handleToolPermissionDecision: (
    messageId: number,
    permission: ToolPermissionState,
    approved: boolean
  ) => Promise<void>
  handleAskUserQuestionSubmit: (
    messageId: number,
    permission: ToolPermissionState,
    answers: Record<string, string>
  ) => Promise<void>
}

const resolvedToolPermissionState = (
  permission: ToolPermissionState,
  approved: boolean
): ToolPermissionState => {
  if (approved) {
    return {
      ...permission,
      decision: 'allow',
      status: 'allowed',
      reason: permission.reason ?? 'User approved the action.',
      matchedRule: permission.matchedRule ?? 'user-decision',
    }
  }

  return {
    ...permission,
    decision: 'deny',
    status: 'denied',
    reason: 'User denied the action.',
    matchedRule: permission.matchedRule ?? 'user-decision',
  }
}

const activeTipInteractionId = (messages: ChatMessage[]): string | null => {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const interactionId = messages[index]?.interactionId
    if (interactionId) {
      return interactionId
    }
  }
  return null
}

const mentionsStillPresent = (query: string, mentions: ChatMention[] | undefined): ChatMention[] =>
  (mentions ?? []).filter((mention) => query.includes(`@${mention.label_snapshot}`))

const providerOptionsFor = (selectedModel: ReturnType<typeof getModelById>) =>
  selectedModel.provider === 'glm'
    ? {
        thinking: selectedModel.id === 'glm-thinking',
        ...(selectedModel.id === 'glm-thinking' ? { reasoning_effort: 'max' as const } : {}),
      }
    : undefined

export function useAgentAnalyzeStream({
  input,
  setInput,
  mentions,
  setMentions,
  sessionId,
  currentRoute,
  modelPreference,
  webSearchEnabled,
  chatHistory,
}: UseAgentAnalyzeStreamOptions): UseAgentAnalyzeStreamResult {
  // Session binding (connect / replay) is owned by the controller — it knows
  // fresh-vs-restore and `?new=1`. The hook only sends ops + drives the store.
  const { store, sendUserTurn, sendInterrupt, sendToolPermission } = useChatStream()

  // Explicit Stop: cancel the server run and drop the local loading row. NEVER
  // called on session switch — the actor owns the run and must keep running.
  const interruptActiveRun = useCallback(
    (options: InterruptActiveStreamOptions = {}) => {
      const meta = store.peekActiveRun(sessionId)
      if (!meta) {
        return
      }
      sendInterrupt()
      const shouldRestore = options.restorePromptIfNoThinking && !meta.hasStartedThinking
      const removeLoadingMessage = options.removeLoadingMessage || shouldRestore
      store.cancelActiveRun(sessionId, { removeLoadingMessage })
      if (shouldRestore && meta.submittedPrompt !== undefined) {
        setInput(meta.submittedPrompt)
        setMentions(meta.submittedMentions ?? [])
      }
    },
    [sessionId, sendInterrupt, setInput, setMentions, store]
  )

  const handleSend = useCallback(
    async (payload?: { query: string; mentions: ChatMention[] }) => {
      const query = payload?.query ?? input
      const queryMentions = payload?.mentions ?? mentions
      if (!query.trim()) {
        return
      }

      const requestId = crypto.randomUUID()
      store.startLocalTurn(sessionId, { requestId, query, mentions: queryMentions })
      setInput('')
      setMentions([])

      const selectedModel = getModelById(modelPreference)
      const providerOptions = providerOptionsFor(selectedModel)
      sendUserTurn({
        op: 'user_turn',
        query,
        provider: selectedModel.provider,
        provider_model: selectedModel.providerModel,
        ...(providerOptions ? { provider_options: providerOptions } : {}),
        current_route: currentRoute,
        enable_web_search: webSearchEnabled,
        mentions: queryMentions as unknown as Record<string, unknown>[],
        mode: 'new',
      })
    },
    [
      input,
      mentions,
      currentRoute,
      modelPreference,
      sendUserTurn,
      sessionId,
      setInput,
      setMentions,
      store,
      webSearchEnabled,
    ]
  )

  const handleEditMessage = useCallback(
    async (messageId: number, newContent: string) => {
      const targetIndex = chatHistory.findIndex(
        (message) => message.id === messageId && message.role === 'user'
      )
      const target = targetIndex >= 0 ? chatHistory[targetIndex] : undefined
      const query = newContent.trim()
      if (!target?.interactionId || !query) {
        return
      }

      const selectedModel = getModelById(modelPreference)
      const expectedActiveTipInteractionId = activeTipInteractionId(chatHistory)
      const editedUserMessage: ChatMessage = {
        ...target,
        content: query,
        mentions: mentionsStillPresent(query, target.mentions),
      }
      setInput('')
      setMentions([])

      const providerOptions = providerOptionsFor(selectedModel)
      const requestId = crypto.randomUUID()
      store.startBranchTurn(sessionId, {
        requestId,
        visibleMessages: [...chatHistory.slice(0, targetIndex), editedUserMessage],
        userMessageId: editedUserMessage.id,
      })
      sendUserTurn({
        op: 'user_turn',
        mode: 'edit',
        interaction_id: target.interactionId,
        query,
        provider: selectedModel.provider,
        provider_model: selectedModel.providerModel,
        ...(providerOptions ? { provider_options: providerOptions } : {}),
        current_route: currentRoute,
        enable_web_search: webSearchEnabled,
        mentions: (editedUserMessage.mentions ?? []) as unknown as Record<string, unknown>[],
        expected_active_tip_interaction_id: expectedActiveTipInteractionId,
      })
    },
    [
      chatHistory,
      currentRoute,
      modelPreference,
      sendUserTurn,
      sessionId,
      setInput,
      setMentions,
      store,
      webSearchEnabled,
    ]
  )

  const handleRegenerate = useCallback(
    async (messageId: number) => {
      const targetIndex = chatHistory.findIndex(
        (message) => message.id === messageId && message.role === 'strategist'
      )
      const target = targetIndex >= 0 ? chatHistory[targetIndex] : undefined
      if (!target?.interactionId) {
        return
      }
      let userIndex = targetIndex - 1
      while (userIndex >= 0 && chatHistory[userIndex]?.role !== 'user') {
        userIndex -= 1
      }
      const userMessage = userIndex >= 0 ? chatHistory[userIndex] : undefined
      if (!userMessage) {
        return
      }

      const selectedModel = getModelById(modelPreference)
      const providerOptions = providerOptionsFor(selectedModel)
      const expectedActiveTipInteractionId = activeTipInteractionId(chatHistory)
      const requestId = crypto.randomUUID()
      store.startBranchTurn(sessionId, {
        requestId,
        visibleMessages: chatHistory.slice(0, targetIndex),
        userMessageId: userMessage.id,
        loadingMessageId: target.id,
      })
      sendUserTurn({
        op: 'user_turn',
        mode: 'regenerate',
        interaction_id: target.interactionId,
        query: userMessage.content,
        provider: selectedModel.provider,
        provider_model: selectedModel.providerModel,
        ...(providerOptions ? { provider_options: providerOptions } : {}),
        current_route: currentRoute,
        enable_web_search: webSearchEnabled,
        mentions: (userMessage.mentions ?? []) as unknown as Record<string, unknown>[],
        expected_active_tip_interaction_id: expectedActiveTipInteractionId,
      })
    },
    [chatHistory, currentRoute, modelPreference, sendUserTurn, sessionId, store, webSearchEnabled]
  )

  // VES-168 B4: the run is long-lived, so the in-process permission waiter is
  // always present. Resolving is a single `tool_permission` op — the same live
  // turn resumes and keeps streaming into the resident ingest; no re-run.
  const handleToolPermissionDecision = useCallback(
    async (messageId: number, permission: ToolPermissionState, approved: boolean) => {
      store.dispatch(
        sessionId,
        chatPageActions.upsertToolPermission(
          messageId,
          resolvedToolPermissionState(permission, approved)
        )
      )
      sendToolPermission({
        op: 'tool_permission',
        call_id: permission.callId,
        approved,
      })
    },
    [sendToolPermission, sessionId, store]
  )

  const handleAskUserQuestionSubmit = useCallback(
    async (messageId: number, permission: ToolPermissionState, answers: Record<string, string>) => {
      const merged: ToolPermissionState = {
        ...permission,
        arguments: { ...permission.arguments, answers },
      }
      store.dispatch(
        sessionId,
        chatPageActions.upsertToolPermission(messageId, resolvedToolPermissionState(merged, true))
      )
      const answeredQuestionStep = buildAskedQuestionTimelineEvent({
        ...resolvedToolPermissionState(merged, true),
        arguments: merged.arguments,
      })
      if (answeredQuestionStep) {
        store.dispatch(
          sessionId,
          chatPageActions.appendThinkingChunks(messageId, [answeredQuestionStep])
        )
      }
      sendToolPermission({
        op: 'tool_permission',
        call_id: permission.callId,
        approved: true,
        answers,
      })
    },
    [sendToolPermission, sessionId, store]
  )

  return {
    interruptActiveRun,
    handleSend,
    handleEditMessage,
    handleRegenerate,
    handleToolPermissionDecision,
    handleAskUserQuestionSubmit,
  }
}
