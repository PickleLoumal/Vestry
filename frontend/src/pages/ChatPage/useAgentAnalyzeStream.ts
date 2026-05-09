import { streamAgentChat } from '@/shared/api'
import type {
  AnalysisPart,
  AnswerDeltaEvent,
  ArtifactPayload,
  FactRow,
  RunCompletedEvent,
  RuntimeStreamEvent,
  SourceRow,
  VerifiedClaim,
} from '@/shared/api/streaming'
import { type Dispatch, type SetStateAction, useCallback, useEffect, useRef, useState } from 'react'
import { getModelById } from './chatModelSelection'
import { type ChatPageAction, chatPageActions } from './chatPageReducer'
import {
  EMPTY_PARTS,
  THROTTLE_INTERVAL_MS,
  analysisPartsFromMarkdown,
  buildAskedQuestionTimelineEvent,
  createBatchedThrottle,
  factRowsFromRuntimeEvidence,
  factRowsFromRuntimeRecords,
  isAbortError,
  proposalGroupFromToolOutput,
  reasoningDeltaToTimelineEvent,
  reasoningTokensFromEvent,
  runtimeEventToThinkingTimeline,
  sourceRowsFromRuntimeProvenance,
  toolPermissionFromRuntimeRequest,
  toolPermissionFromRuntimeResolved,
  upsertFactRows,
  upsertProposalGroups,
  upsertSourceRows,
} from './chatStreamUtils'
import type { ChatMention } from './mentions/types'
import type {
  ChatMessage,
  ProposalGroupView,
  ThinkingTimelineEvent,
  ToolPermissionState,
} from './types'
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

const buildCanonicalAssistantParts = (
  payload: RunCompletedEvent,
  streamedMarkdown: string
): AnalysisPart[] | null => {
  if (payload.output.answer.visibility === 'transient') {
    return null
  }

  const answerText = payload.output.answer.text.trim()
  if (answerText.length > 0) {
    return analysisPartsFromMarkdown(payload.output.answer.text)
  }

  if (streamedMarkdown.trim().length > 0) {
    return analysisPartsFromMarkdown(streamedMarkdown)
  }

  return [...EMPTY_PARTS]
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

const isProposalTool = (toolName: string): boolean => toolName.startsWith('propose_')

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

const mergeVerifiedClaims = (
  existingClaims: VerifiedClaim[],
  claims: VerifiedClaim[] | null | undefined
): VerifiedClaim[] => {
  if (!Array.isArray(claims) || claims.length === 0) {
    return existingClaims
  }

  let nextClaims = existingClaims
  for (const claim of claims) {
    const nextIndex = nextClaims.findIndex((existing) => existing.fact_id === claim.fact_id)
    if (nextIndex < 0) {
      nextClaims = [...nextClaims, claim]
      continue
    }
    nextClaims = nextClaims.map((existing, index) => (index === nextIndex ? claim : existing))
  }
  return nextClaims
}

const createUserActionPauseControls = ({
  isCurrentRequest,
  flushThinkingSteps,
  dispatchChatHistory,
  loadingMessageId,
  setIsProcessing,
}: {
  isCurrentRequest: () => boolean
  flushThinkingSteps: () => void
  dispatchChatHistory: Dispatch<ChatPageAction>
  loadingMessageId: number
  setIsProcessing: Dispatch<SetStateAction<boolean>>
}) => {
  let timer: ReturnType<typeof setTimeout> | null = null

  const clear = () => {
    if (timer === null) {
      return
    }
    clearTimeout(timer)
    timer = null
  }

  const pause = () => {
    if (!isCurrentRequest()) {
      return
    }
    flushThinkingSteps()
    dispatchChatHistory(chatPageActions.markSseComplete(loadingMessageId))
    setIsProcessing(false)
  }

  return {
    clear,
    schedule: () => {
      clear()
      timer = setTimeout(() => {
        timer = null
        pause()
      }, 0)
    },
  }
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
      const userActionPause = createUserActionPauseControls({
        isCurrentRequest,
        flushThinkingSteps,
        dispatchChatHistory,
        loadingMessageId,
        setIsProcessing,
      })

      let hasCommittedParts = false
      let terminalEventReceived = false
      let streamedMarkdown = ''
      let collectedFacts: FactRow[] = []
      let collectedVerifiedClaims: VerifiedClaim[] = []
      let collectedSources: SourceRow[] = []
      let collectedArtifacts: ArtifactPayload[] = []
      let collectedProposalGroups: ProposalGroupView[] = []
      // Track reasoning display state per provider turn.
      // A new model turn only begins after tool results are fed back into the loop.
      let turnHasReasoningDelta = false
      let turnHasReasoningFallback = false

      const resetReasoningTurn = () => {
        turnHasReasoningDelta = false
        turnHasReasoningFallback = false
      }

      const upsertSources = (sources: SourceRow[]) => {
        if (!isCurrentRequest()) {
          return
        }

        for (const source of sources) {
          if (!collectedSources.some((existing) => existing.url === source.url)) {
            collectedSources = [...collectedSources, source]
          }

          dispatchChatHistory(chatPageActions.upsertSource(loadingMessageId, source))
        }
      }

      const upsertFacts = (facts: FactRow[]) => {
        if (!isCurrentRequest()) {
          return
        }

        for (const fact of facts) {
          collectedFacts = upsertFactRows(collectedFacts, fact)
          dispatchChatHistory(chatPageActions.upsertFact(loadingMessageId, fact))
        }
      }

      const upsertArtifacts = (artifacts: ArtifactPayload[]) => {
        if (!isCurrentRequest()) {
          return
        }

        for (const artifact of artifacts) {
          if (
            !collectedArtifacts.some((existing) => existing.artifact_id === artifact.artifact_id)
          ) {
            collectedArtifacts = [...collectedArtifacts, artifact]
          } else {
            collectedArtifacts = collectedArtifacts.map((existing) =>
              existing.artifact_id === artifact.artifact_id ? artifact : existing
            )
          }
          dispatchChatHistory(chatPageActions.upsertArtifact(loadingMessageId, artifact))
        }
      }

      const upsertVerifiedClaims = (claims: VerifiedClaim[] | null | undefined) => {
        collectedVerifiedClaims = mergeVerifiedClaims(collectedVerifiedClaims, claims)
      }

      const addRuntimeEvent = (event: RuntimeStreamEvent) => {
        if (!isCurrentRequest()) {
          return
        }

        markThinkingStarted()
        const nextChunks = runtimeEventToThinkingTimeline(event, {
          timestamp: Date.now(),
          elapsedMs: Date.now() - thinkingStartTime,
        })

        for (const chunk of nextChunks) {
          addThinkingStep(chunk)
        }
      }

      const handleAnswerDelta = (payload: AnswerDeltaEvent) => {
        if (!isCurrentRequest()) {
          return
        }

        markThinkingStarted()
        if (payload.visibility === 'transient') {
          return
        }

        streamedMarkdown += payload.delta
        dispatchChatHistory(chatPageActions.appendTextPart(loadingMessageId, payload.delta))
      }

      const handleDone = (payload: RunCompletedEvent) => {
        if (hasCommittedParts || !isCurrentRequest()) {
          return
        }

        hasCommittedParts = true
        const canonicalParts = buildCanonicalAssistantParts(payload, streamedMarkdown)
        const completedSources = sourceRowsFromRuntimeProvenance(payload.output.evidence.provenance)
        const committedSources = completedSources.reduce(
          (sources, source) => upsertSourceRows(sources, source),
          collectedSources
        )
        dispatchChatHistory(
          chatPageActions.commitAssistantDone({
            messageId: loadingMessageId,
            parts: canonicalParts,
            facts: collectedFacts,
            sources: committedSources,
            artifacts: payload.output.artifacts?.length
              ? payload.output.artifacts
              : [...collectedArtifacts],
            proposalGroups: [...collectedProposalGroups],
            usage: payload.output.usage ?? null,
            durationMs: payload.output.duration_ms ?? null,
            verifiedClaims: collectedVerifiedClaims,
            formulas: {},
            formulaFactIds: {},
            interactionId: payload.run_id,
            timestamp: getTimeCode(),
            ref: `REC-${Math.floor(Math.random() * 900) + 100}`,
          })
        )

        if (userMessageId !== undefined) {
          dispatchChatHistory(
            chatPageActions.setMessageInteractionId(userMessageId, payload.run_id)
          )
        }
      }

      try {
        await streamAgentChat({
          endpoint,
          body,
          signal: controller.signal,
          onRunStarted: (payload) => {
            addRuntimeEvent(payload)
          },
          onPhase: (payload) => {
            addRuntimeEvent(payload)
          },
          onRetrieval: (payload) => {
            addRuntimeEvent(payload)
            upsertSources(
              sourceRowsFromRuntimeProvenance(payload.items.map((item) => item.provenance))
            )
          },
          onToolCall: (payload) => {
            addRuntimeEvent(payload)
          },
          onToolPermissionRequest: (payload) => {
            addRuntimeEvent(payload)
            if (isProposalTool(payload.tool_name)) {
              return
            }
            dispatchChatHistory(
              chatPageActions.upsertToolPermission(
                loadingMessageId,
                toolPermissionFromRuntimeRequest(payload)
              )
            )
            userActionPause.schedule()
          },
          onToolPermissionResolved: (payload) => {
            addRuntimeEvent(payload)
            userActionPause.clear()
            if (isProposalTool(payload.tool_name)) {
              return
            }
            dispatchChatHistory(
              chatPageActions.upsertToolPermission(
                loadingMessageId,
                toolPermissionFromRuntimeResolved(payload)
              )
            )
          },
          onToolResult: (payload) => {
            const proposalGroup = proposalGroupFromToolOutput(payload.tool_name, payload.output)
            if (proposalGroup) {
              collectedProposalGroups = upsertProposalGroups(collectedProposalGroups, proposalGroup)
              dispatchChatHistory(
                chatPageActions.upsertProposalGroup(loadingMessageId, proposalGroup)
              )
            }
            const mappedSources = sourceRowsFromRuntimeProvenance(payload.provenance)
            const mappedFacts = factRowsFromRuntimeRecords(payload.evidence, payload.provenance, {
              toolName: payload.tool_name,
            })
            addRuntimeEvent(payload)
            upsertArtifacts(payload.artifacts)
            upsertSources(mappedSources)
            upsertFacts(mappedFacts)
            resetReasoningTurn()
          },
          onVerification: (payload) => {
            addRuntimeEvent(payload)
            upsertSources(sourceRowsFromRuntimeProvenance(payload.provenance))
            upsertFacts(factRowsFromRuntimeRecords(payload.evidence, payload.provenance))
            upsertVerifiedClaims(payload.claims)
          },
          onReasoningDelta: (payload) => {
            if (!isCurrentRequest()) {
              return
            }
            // Build timeline step via the single mapping function.
            // addRuntimeEvent is intentionally NOT used here: runtimeEventToThinkingTimeline
            // delegates to reasoningDeltaToTimelineEvent, so calling addRuntimeEvent would
            // produce an identical step — double-dispatching the same event.
            const timelineEvent = reasoningDeltaToTimelineEvent(payload, {
              timestamp: Date.now(),
              elapsedMs: Date.now() - thinkingStartTime,
            })
            markThinkingStarted()
            addThinkingStep(timelineEvent)
            turnHasReasoningDelta = true
            dispatchChatHistory(
              chatPageActions.appendReasoningText(loadingMessageId, payload.delta)
            )
          },
          onReasoning: (payload) => {
            if (!isCurrentRequest()) {
              return
            }
            const tokens = reasoningTokensFromEvent(payload)
            // Only append the token-count summary when no streaming deltas arrived this turn.
            // If deltas were streamed, the full reasoning text is already in reasoningText and
            // appending a summary here would duplicate or reorder the content.
            if (tokens > 0 && !turnHasReasoningDelta && !turnHasReasoningFallback) {
              turnHasReasoningFallback = true
              dispatchChatHistory(
                chatPageActions.appendReasoningText(
                  loadingMessageId,
                  `Used ${tokens.toLocaleString()} reasoning tokens.`
                )
              )
            }
          },
          onArtifact: (payload) => {
            addRuntimeEvent(payload)
            upsertArtifacts([payload.artifact])
            upsertSources(sourceRowsFromRuntimeProvenance(payload.provenance))
          },
          onAnswerDelta: (payload) => {
            handleAnswerDelta(payload)
          },
          onRunCompleted: (payload) => {
            terminalEventReceived = true
            addRuntimeEvent(payload)
            upsertSources(sourceRowsFromRuntimeProvenance(payload.output.evidence.provenance))
            upsertFacts(factRowsFromRuntimeEvidence(payload.output.evidence))
            flushThinkingSteps()
            handleDone(payload)
          },
          onRunFailed: (payload) => {
            terminalEventReceived = true
            addRuntimeEvent(payload)
            throw new Error(payload.error.message || 'Unknown error')
          },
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
        userActionPause.clear()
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

  const handleToolPermissionDecision = useCallback(
    async (messageId: number, permission: ToolPermissionState, approved: boolean) => {
      abortActiveStream({ clearProcessing: false, removeLoadingMessage: true })

      dispatchChatHistory(
        chatPageActions.upsertToolPermission(
          messageId,
          resolvedToolPermissionState(permission, approved)
        )
      )

      const requestId = crypto.randomUUID()
      const controller = new AbortController()
      const loadingMessageId = messageId
      activeStreamRef.current = {
        requestId,
        controller,
        loadingMessageId,
        usesExistingMessage: true,
        hasStartedThinking: false,
      }

      setIsProcessing(true)

      const thinkingStartTime = Date.now()
      dispatchChatHistory(chatPageActions.setMessageStreamingState(loadingMessageId, true, false))
      onRequestStarted?.()

      const outcome = await runStrategistStream({
        endpoint: '/agents/tool-permissions/resolve/sse',
        body: {
          session_id: sessionId,
          call_id: permission.callId,
          approved,
        },
        requestId,
        controller,
        loadingMessageId,
        thinkingStartTime,
        commitErrorToMessage: false,
      })
      if (outcome === 'error') {
        dispatchChatHistory(
          chatPageActions.upsertToolPermission(messageId, {
            ...permission,
            decision: 'ask',
            status: 'pending',
          })
        )
      }
    },
    [abortActiveStream, dispatchChatHistory, onRequestStarted, runStrategistStream, sessionId]
  )

  const handleAskUserQuestionSubmit = useCallback(
    async (messageId: number, permission: ToolPermissionState, answers: Record<string, string>) => {
      abortActiveStream({ clearProcessing: false, removeLoadingMessage: true })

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

      const requestId = crypto.randomUUID()
      const controller = new AbortController()
      const loadingMessageId = messageId
      activeStreamRef.current = {
        requestId,
        controller,
        loadingMessageId,
        usesExistingMessage: true,
        hasStartedThinking: false,
      }

      setIsProcessing(true)

      const thinkingStartTime = Date.now()
      dispatchChatHistory(chatPageActions.setMessageStreamingState(loadingMessageId, true, false))
      onRequestStarted?.()

      const outcome = await runStrategistStream({
        endpoint: '/agents/tool-permissions/resolve/sse',
        body: {
          session_id: sessionId,
          call_id: permission.callId,
          approved: true,
          answers,
        },
        requestId,
        controller,
        loadingMessageId,
        thinkingStartTime,
        commitErrorToMessage: false,
      })
      if (outcome === 'error') {
        dispatchChatHistory(
          chatPageActions.upsertToolPermission(messageId, {
            ...permission,
            decision: 'ask',
            status: 'pending',
          })
        )
      }
    },
    [abortActiveStream, dispatchChatHistory, onRequestStarted, runStrategistStream, sessionId]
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
