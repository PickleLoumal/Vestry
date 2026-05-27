import { getSupabaseAccessToken } from '@/lib/supabaseClient'
import { streamAgentChat } from '@/shared/api'
import { getApiBaseUrl } from '@/shared/api/runtime'
import type { RuntimeStreamEvent } from '@/shared/api/streaming'
import { type Dispatch, type SetStateAction, useCallback, useEffect, useRef, useState } from 'react'
import { getModelById } from './chatModelSelection'
import { type ChatPageAction, chatPageActions } from './chatPageReducer'
import {
  EMPTY_PARTS,
  THROTTLE_INTERVAL_MS,
  buildAskedQuestionTimelineEvent,
  createBatchedThrottle,
  isAbortError,
} from './chatStreamUtils'
import type { ChatMention } from './mentions/types'
import {
  type RuntimeEventProjectionEffect,
  createRuntimeEventProjectionState,
  projectRuntimeEvent,
} from './runtimeEventProjector'
import type { ChatMessage, ThinkingTimelineEvent, ToolPermissionState } from './types'
import { getTimeCode } from './utils'

interface ActiveStreamRequest {
  requestId: string
  controller: AbortController
  loadingMessageId: number
  usesExistingMessage?: boolean
  submittedUserMessageId?: number
  submittedPrompt?: string
  submittedMentions?: ChatMention[]
  hasStartedThinking: boolean
}

export interface AbortActiveStreamOptions {
  clearProcessing?: boolean
  removeLoadingMessage?: boolean
  restorePromptIfNoThinking?: boolean
}

interface UseAgentAnalyzeStreamOptions {
  input: string
  setInput: Dispatch<SetStateAction<string>>
  mentions: ChatMention[]
  setMentions: Dispatch<SetStateAction<ChatMention[]>>
  sessionId: string
  modelPreference: string
  webSearchEnabled: boolean
  chatHistory: ChatMessage[]
  getNextMessageId: () => number
  dispatchChatHistory: Dispatch<ChatPageAction>
  onRequestStarted?: () => void
  onCurrentRequestSettled?: () => void
  onBranchRequestSettled?: () => void
}

interface UseAgentAnalyzeStreamResult {
  isProcessing: boolean
  abortActiveStream: (options?: AbortActiveStreamOptions) => void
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

const buildUserMessage = (
  messageId: number,
  query: string,
  mentions?: ChatMention[]
): ChatMessage => ({
  id: messageId,
  role: 'user',
  content: query,
  mentions: mentions && mentions.length > 0 ? mentions : undefined,
  timestamp: getTimeCode(),
})

const buildLoadingMessage = (messageId: number, thinkingStartTime: number): ChatMessage => ({
  id: messageId,
  role: 'strategist',
  content: '',
  timestamp: getTimeCode(),
  isLoading: true,
  sseComplete: false,
  thinkingSteps: [],
  thinkingStartTime,
  parts: EMPTY_PARTS,
  facts: [],
  sources: [],
  artifacts: [],
  proposalGroups: [],
  toolPermissions: [],
  usage: null,
  durationMs: null,
  verifiedClaims: [],
  formulaFactIds: {},
  selectedFactId: null,
})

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

type ToolPermissionResolveAck = {
  status: 'live_waiter_notified' | 'continuation_required'
  session_id: string
  call_id: string
}

const resolveToolPermission = async (body: {
  session_id: string
  call_id: string
  approved: boolean
  answers?: Record<string, string>
}): Promise<ToolPermissionResolveAck> => {
  const accessToken = await getSupabaseAccessToken()
  const headers = new Headers({
    'Content-Type': 'application/json',
    Accept: 'application/json',
  })
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)

  const response = await fetch(`${getApiBaseUrl()}/agents/tool-permissions/resolve`, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    credentials: 'omit',
  })

  if (!response.ok) {
    const detail = await response.text()
    throw new Error(detail || `Tool permission resolve failed with ${response.status}`)
  }

  return (await response.json()) as ToolPermissionResolveAck
}

export function useAgentAnalyzeStream({
  input,
  setInput,
  mentions,
  setMentions,
  sessionId,
  modelPreference,
  webSearchEnabled,
  chatHistory,
  getNextMessageId,
  dispatchChatHistory,
  onRequestStarted,
  onCurrentRequestSettled,
  onBranchRequestSettled,
}: UseAgentAnalyzeStreamOptions): UseAgentAnalyzeStreamResult {
  const [isProcessing, setIsProcessing] = useState(false)
  const activeStreamRef = useRef<ActiveStreamRequest | null>(null)

  const abortActiveStream = useCallback(
    (options: AbortActiveStreamOptions = {}) => {
      const {
        clearProcessing = true,
        removeLoadingMessage = false,
        restorePromptIfNoThinking = false,
      } = options
      const activeStream = activeStreamRef.current

      if (!activeStream) {
        return
      }

      activeStreamRef.current = null
      activeStream.controller.abort()

      const shouldRestorePrompt = restorePromptIfNoThinking && !activeStream.hasStartedThinking

      if ((removeLoadingMessage || shouldRestorePrompt) && !activeStream.usesExistingMessage) {
        dispatchChatHistory(chatPageActions.removeLoadingMessage(activeStream.loadingMessageId))
      }

      if (shouldRestorePrompt && activeStream.submittedPrompt !== undefined) {
        if (activeStream.submittedUserMessageId !== undefined) {
          dispatchChatHistory(chatPageActions.removeMessage(activeStream.submittedUserMessageId))
        }
        setInput(activeStream.submittedPrompt)
        setMentions(activeStream.submittedMentions ?? [])
      }

      if (clearProcessing) {
        setIsProcessing(false)
      }
    },
    [dispatchChatHistory, setInput, setMentions]
  )

  useEffect(() => {
    return () => {
      activeStreamRef.current?.controller.abort()
      activeStreamRef.current = null
    }
  }, [])

  const runStrategistStream = useCallback(
    async ({
      endpoint,
      body,
      requestId,
      controller,
      loadingMessageId,
      thinkingStartTime,
      userMessageId,
      commitErrorToMessage = true,
    }: {
      endpoint: string
      body: Record<string, unknown>
      requestId: string
      controller: AbortController
      loadingMessageId: number
      thinkingStartTime: number
      userMessageId?: number
      commitErrorToMessage?: boolean
    }): Promise<'success' | 'error' | 'aborted'> => {
      const isCurrentRequest = () => activeStreamRef.current?.requestId === requestId
      const markThinkingStarted = () => {
        const activeStream = activeStreamRef.current
        if (activeStream?.requestId !== requestId || activeStream.hasStartedThinking) {
          return
        }
        activeStream.hasStartedThinking = true
      }

      const updateThinkingSteps = (chunks: ThinkingTimelineEvent[]) => {
        if (!isCurrentRequest()) {
          return
        }

        dispatchChatHistory(chatPageActions.appendThinkingChunks(loadingMessageId, chunks))
      }

      const { add: addThinkingStep, flush: flushThinkingSteps } = createBatchedThrottle(
        updateThinkingSteps,
        THROTTLE_INTERVAL_MS
      )

      let terminalEventReceived = false
      let projectionState = createRuntimeEventProjectionState()

      const applyRuntimeProjectionEffect = (effect: RuntimeEventProjectionEffect) => {
        switch (effect.type) {
          case 'thinking_chunks':
            for (const chunk of effect.chunks) {
              addThinkingStep(chunk)
            }
            break

          case 'sources':
            for (const source of effect.sources) {
              dispatchChatHistory(chatPageActions.upsertSource(loadingMessageId, source))
            }
            break

          case 'facts':
            for (const fact of effect.facts) {
              dispatchChatHistory(chatPageActions.upsertFact(loadingMessageId, fact))
            }
            break

          case 'artifacts':
            for (const artifact of effect.artifacts) {
              dispatchChatHistory(chatPageActions.upsertArtifact(loadingMessageId, artifact))
            }
            break

          case 'proposal_group':
            dispatchChatHistory(chatPageActions.upsertProposalGroup(loadingMessageId, effect.group))
            break

          case 'tool_permission':
            dispatchChatHistory(
              chatPageActions.upsertToolPermission(loadingMessageId, effect.permission)
            )
            break

          case 'answer_delta':
            dispatchChatHistory(chatPageActions.appendTextPart(loadingMessageId, effect.delta))
            break

          case 'reasoning_text':
            if (effect.text) {
              dispatchChatHistory(
                chatPageActions.appendReasoningText(loadingMessageId, effect.text)
              )
            }
            break

          case 'assistant_done':
            flushThinkingSteps()
            dispatchChatHistory(
              chatPageActions.commitAssistantDone({
                messageId: loadingMessageId,
                parts: effect.parts,
                facts: effect.facts,
                sources: effect.sources,
                artifacts: effect.artifacts,
                proposalGroups: effect.proposalGroups,
                usage: effect.usage,
                durationMs: effect.durationMs,
                verifiedClaims: effect.verifiedClaims,
                formulas: {},
                formulaFactIds: {},
                interactionId: effect.interactionId,
                timestamp: getTimeCode(),
                ref: `REC-${Math.floor(Math.random() * 900) + 100}`,
              })
            )

            if (userMessageId !== undefined) {
              dispatchChatHistory(
                chatPageActions.setMessageInteractionId(userMessageId, effect.interactionId)
              )
            }
            break

          case 'run_failed':
            throw new Error(effect.errorMessage)
        }
      }

      const projectEvent = (event: RuntimeStreamEvent) => {
        if (!isCurrentRequest()) {
          return
        }

        const now = Date.now()
        const projection = projectRuntimeEvent(event, projectionState, {
          timestamp: now,
          elapsedMs: now - thinkingStartTime,
        })
        projectionState = projection.state
        if (projection.startedThinking) {
          markThinkingStarted()
        }
        if (projection.terminal !== null) {
          terminalEventReceived = true
        }
        for (const effect of projection.effects) {
          applyRuntimeProjectionEffect(effect)
        }
      }

      try {
        await streamAgentChat({
          endpoint,
          body,
          signal: controller.signal,
          onRunStarted: projectEvent,
          onPhase: projectEvent,
          onRetrieval: projectEvent,
          onToolCall: projectEvent,
          onToolPermissionRequest: projectEvent,
          onToolPermissionResolved: projectEvent,
          onToolResult: projectEvent,
          onVerification: projectEvent,
          onReasoningDelta: projectEvent,
          onReasoning: projectEvent,
          onArtifact: projectEvent,
          onAnswerDelta: projectEvent,
          onRunCompleted: projectEvent,
          onRunFailed: projectEvent,
          onValidationError: (error, rawLine) => {
            if (import.meta.env?.DEV) {
              console.warn(
                '[ChatPage] Stream validation failed:',
                error.format(),
                '\nRaw:',
                rawLine
              )
            }
          },
          throwOnValidationError: true,
        })

        if (!terminalEventReceived) {
          throw new Error('LangGraph stream ended without a terminal event')
        }
      } catch (error) {
        if (isAbortError(error)) {
          return 'aborted'
        }

        if (!isCurrentRequest()) {
          return 'aborted'
        }

        console.error('Analysis failed', error)
        const errorMessage = error instanceof Error ? error.message : String(error)

        if (commitErrorToMessage) {
          dispatchChatHistory(chatPageActions.commitAssistantError(loadingMessageId, errorMessage))
        }
        return 'error'
      } finally {
        flushThinkingSteps()
        dispatchChatHistory(chatPageActions.markSseComplete(loadingMessageId))

        if (isCurrentRequest()) {
          activeStreamRef.current = null
          setIsProcessing(false)
          onCurrentRequestSettled?.()
        }
      }

      return 'success'
    },
    [dispatchChatHistory, onCurrentRequestSettled]
  )

  const handleSend = useCallback(
    async (payload?: { query: string; mentions: ChatMention[] }) => {
      const query = payload?.query ?? input
      const queryMentions = payload?.mentions ?? mentions
      if (!query.trim()) {
        return
      }

      abortActiveStream({ clearProcessing: false, removeLoadingMessage: true })

      const requestId = crypto.randomUUID()
      const controller = new AbortController()
      const userMessageId = getNextMessageId()
      const loadingMessageId = getNextMessageId()
      activeStreamRef.current = {
        requestId,
        controller,
        loadingMessageId,
        submittedUserMessageId: userMessageId,
        submittedPrompt: query,
        submittedMentions: queryMentions,
        hasStartedThinking: false,
      }

      dispatchChatHistory(
        chatPageActions.appendUserMessage(buildUserMessage(userMessageId, query, queryMentions))
      )
      setInput('')
      setMentions([])
      setIsProcessing(true)

      const thinkingStartTime = Date.now()
      dispatchChatHistory(
        chatPageActions.appendLoadingMessage(
          buildLoadingMessage(loadingMessageId, thinkingStartTime)
        )
      )
      onRequestStarted?.()

      const selectedModel = getModelById(modelPreference)
      await runStrategistStream({
        endpoint: '/agents/analyze/sse',
        body: {
          query,
          session_id: sessionId,
          provider: selectedModel.provider,
          provider_model: selectedModel.providerModel,
          enable_web_search: webSearchEnabled,
          mentions: queryMentions,
        },
        requestId,
        controller,
        loadingMessageId,
        thinkingStartTime,
        userMessageId,
      })
    },
    [
      abortActiveStream,
      chatHistory,
      dispatchChatHistory,
      getNextMessageId,
      input,
      mentions,
      modelPreference,
      onRequestStarted,
      runStrategistStream,
      sessionId,
      setInput,
      setMentions,
      webSearchEnabled,
    ]
  )

  const startBranchStream = useCallback(
    async ({
      endpoint,
      body,
      visibleMessages,
      userMessageId,
      loadingMessageId: explicitLoadingMessageId,
    }: {
      endpoint: string
      body: Record<string, unknown>
      visibleMessages: ChatMessage[]
      userMessageId: number
      loadingMessageId?: number
    }) => {
      abortActiveStream({ clearProcessing: false, removeLoadingMessage: true })

      const requestId = crypto.randomUUID()
      const controller = new AbortController()
      const loadingMessageId = explicitLoadingMessageId ?? getNextMessageId()
      activeStreamRef.current = {
        requestId,
        controller,
        loadingMessageId,
        hasStartedThinking: false,
      }

      const thinkingStartTime = Date.now()
      dispatchChatHistory(
        chatPageActions.replaceHistory([
          ...visibleMessages,
          buildLoadingMessage(loadingMessageId, thinkingStartTime),
        ])
      )
      setIsProcessing(true)
      onRequestStarted?.()

      const outcome = await runStrategistStream({
        endpoint,
        body,
        requestId,
        controller,
        loadingMessageId,
        thinkingStartTime,
        userMessageId,
      })
      if (outcome === 'success') {
        onBranchRequestSettled?.()
      }
    },
    [
      abortActiveStream,
      dispatchChatHistory,
      getNextMessageId,
      onBranchRequestSettled,
      onRequestStarted,
      runStrategistStream,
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
      await startBranchStream({
        endpoint: `/agents/sessions/${encodeURIComponent(sessionId)}/interactions/${encodeURIComponent(
          target.interactionId
        )}/edit/sse`,
        body: {
          query,
          provider: selectedModel.provider,
          provider_model: selectedModel.providerModel,
          enable_web_search: webSearchEnabled,
          mentions: editedUserMessage.mentions ?? [],
          expected_active_tip_interaction_id: expectedActiveTipInteractionId,
        },
        visibleMessages: [...chatHistory.slice(0, targetIndex), editedUserMessage],
        userMessageId: editedUserMessage.id,
      })
    },
    [
      chatHistory,
      modelPreference,
      sessionId,
      setInput,
      setMentions,
      startBranchStream,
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
      const expectedActiveTipInteractionId = activeTipInteractionId(chatHistory)
      await startBranchStream({
        endpoint: `/agents/sessions/${encodeURIComponent(sessionId)}/interactions/${encodeURIComponent(
          target.interactionId
        )}/regenerate/sse`,
        body: {
          provider: selectedModel.provider,
          provider_model: selectedModel.providerModel,
          enable_web_search: webSearchEnabled,
          expected_active_tip_interaction_id: expectedActiveTipInteractionId,
        },
        visibleMessages: chatHistory.slice(0, targetIndex),
        userMessageId: userMessage.id,
        loadingMessageId: target.id,
      })
    },
    [chatHistory, modelPreference, sessionId, startBranchStream, webSearchEnabled]
  )

  const startToolPermissionContinuation = useCallback(
    async ({
      messageId,
      body,
    }: {
      messageId: number
      body: {
        session_id: string
        call_id: string
        approved: boolean
        answers?: Record<string, string>
      }
    }): Promise<'success' | 'error' | 'aborted'> => {
      if (activeStreamRef.current) {
        abortActiveStream({ clearProcessing: false, removeLoadingMessage: false })
      }

      const requestId = crypto.randomUUID()
      const controller = new AbortController()
      activeStreamRef.current = {
        requestId,
        controller,
        loadingMessageId: messageId,
        usesExistingMessage: true,
        hasStartedThinking: false,
      }

      setIsProcessing(true)
      const thinkingStartTime = Date.now()
      dispatchChatHistory(chatPageActions.setMessageStreamingState(messageId, true, false))
      onRequestStarted?.()

      return await runStrategistStream({
        endpoint: '/agents/tool-permissions/resolve/sse',
        body,
        requestId,
        controller,
        loadingMessageId: messageId,
        thinkingStartTime,
        commitErrorToMessage: false,
      })
    },
    [abortActiveStream, dispatchChatHistory, onRequestStarted, runStrategistStream]
  )

  const handleToolPermissionDecision = useCallback(
    async (messageId: number, permission: ToolPermissionState, approved: boolean) => {
      dispatchChatHistory(
        chatPageActions.upsertToolPermission(
          messageId,
          resolvedToolPermissionState(permission, approved)
        )
      )

      const body = {
        session_id: sessionId,
        call_id: permission.callId,
        approved,
      }

      try {
        const ack = await resolveToolPermission(body)
        if (ack.status === 'live_waiter_notified') {
          return
        }
        const outcome = await startToolPermissionContinuation({ messageId, body })
        if (outcome !== 'error') {
          return
        }
      } catch (error) {
        console.error('Tool permission resolve failed', error)
      }

      dispatchChatHistory(
        chatPageActions.upsertToolPermission(messageId, {
          ...permission,
          decision: 'ask',
          status: 'pending',
        })
      )
    },
    [dispatchChatHistory, sessionId, startToolPermissionContinuation]
  )

  const handleAskUserQuestionSubmit = useCallback(
    async (messageId: number, permission: ToolPermissionState, answers: Record<string, string>) => {
      const merged: ToolPermissionState = {
        ...permission,
        arguments: { ...permission.arguments, answers },
      }
      dispatchChatHistory(
        chatPageActions.upsertToolPermission(messageId, resolvedToolPermissionState(merged, true))
      )
      const answeredQuestionStep = buildAskedQuestionTimelineEvent({
        ...resolvedToolPermissionState(merged, true),
        arguments: merged.arguments,
      })
      if (answeredQuestionStep) {
        dispatchChatHistory(chatPageActions.appendThinkingChunks(messageId, [answeredQuestionStep]))
      }

      const body = {
        session_id: sessionId,
        call_id: permission.callId,
        approved: true,
        answers,
      }

      try {
        const ack = await resolveToolPermission(body)
        if (ack.status === 'live_waiter_notified') {
          return
        }
        const outcome = await startToolPermissionContinuation({ messageId, body })
        if (outcome !== 'error') {
          return
        }
      } catch (error) {
        console.error('ask_user_question resolve failed', error)
      }

      dispatchChatHistory(
        chatPageActions.upsertToolPermission(messageId, {
          ...permission,
          decision: 'ask',
          status: 'pending',
        })
      )
    },
    [dispatchChatHistory, sessionId, startToolPermissionContinuation]
  )

  return {
    isProcessing,
    abortActiveStream,
    handleSend,
    handleEditMessage,
    handleRegenerate,
    handleToolPermissionDecision,
    handleAskUserQuestionSubmit,
  }
}
