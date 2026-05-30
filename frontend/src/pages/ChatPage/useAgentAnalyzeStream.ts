import { useChatStream } from '@/components/chat/ChatStreamProvider'
import type { RuntimeStreamEvent } from '@/shared/api/streaming'
import type { ChatClientOp } from '@/shared/api/ws'
import { type Dispatch, type SetStateAction, useCallback, useEffect, useRef, useState } from 'react'
import { getModelById } from './chatModelSelection'
import { type ChatPageAction, chatPageActions } from './chatPageReducer'
import {
  EMPTY_PARTS,
  THROTTLE_INTERVAL_MS,
  buildAskedQuestionTimelineEvent,
  createBatchedThrottle,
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
  /** Server run_id this view is rendering (set on the first `run_started`). */
  runId?: string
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
  /**
   * True once the session transcript has been loaded (or there was nothing to
   * load). Gates resume-on-mount so a freshly-rebuilt in-flight turn is never
   * clobbered by a late `replaceHistory` from the REST history load.
   */
  historyReady: boolean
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
  historyReady,
  onRequestStarted,
  onCurrentRequestSettled,
  onBranchRequestSettled,
}: UseAgentAnalyzeStreamOptions): UseAgentAnalyzeStreamResult {
  const stream = useChatStream()
  const [isProcessing, setIsProcessing] = useState(false)
  const activeStreamRef = useRef<ActiveStreamRequest | null>(null)
  // Guards against resuming the same run twice (e.g. on re-render churn).
  const resumedRunIdRef = useRef<string | null>(null)

  // `connect`/`getLastSeq` are stable (useCallback([])), unlike `stream` whose
  // identity changes on every status update. Depending on the whole `stream`
  // here re-fired connect on each status change → a reconnect storm. Bind only
  // to the stable methods so we connect once per session.
  const { connect: streamConnect, getLastSeq: streamGetLastSeq } = stream
  const { activeRunId: streamActiveRunId, getActiveRun: streamGetActiveRun } = stream

  // Bind the resident socket to the active session. Replaying historical
  // events is harmless: with no active turn the provider's runtime handlers
  // are null, so backfilled events are dropped while `last_seq` advances —
  // live turns then stream cleanly above that cursor.
  useEffect(() => {
    streamConnect(sessionId, streamGetLastSeq())
  }, [sessionId, streamConnect, streamGetLastSeq])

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
      // Stop key → server-side interrupt op (cancels the live turn) plus the
      // local AbortController that settles the in-flight turn promise.
      stream.sendInterrupt()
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
    [dispatchChatHistory, setInput, setMentions, stream]
  )

  // VES-168 F2: no unmount-abort. The session actor owns the run; navigating
  // away or unmounting the view must NOT cancel the turn. Re-subscription on
  // remount (via the resident provider) keeps continuity.

  const runStrategistStream = useCallback(
    async ({
      op,
      requestId,
      controller,
      loadingMessageId,
      thinkingStartTime,
      userMessageId,
      commitErrorToMessage = true,
      replayEvents,
    }: {
      op: ChatClientOp | null
      requestId: string
      controller: AbortController
      loadingMessageId: number
      thinkingStartTime: number
      userMessageId?: number
      commitErrorToMessage?: boolean
      /**
       * Events already emitted by an in-flight turn (resume-on-mount). Replayed
       * through the projector before live tailing so the thinking/answer-so-far
       * are reconstructed losslessly. The socket dedup (`seq <= lastSeq`) does
       * not apply here — these come from the resident provider's in-memory
       * active-run buffer, not the wire.
       */
      replayEvents?: RuntimeStreamEvent[]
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

      // VES-168: the turn runs server-side in the session actor. We subscribe
      // the resident WS to this turn's events (the actor guarantees at-most-one
      // active turn, so all live runtime events belong to us) and resolve when
      // a terminal event lands — or when the local controller aborts.
      return await new Promise<'success' | 'error' | 'aborted'>((resolve) => {
        let settled = false

        const settle = (outcome: 'success' | 'error' | 'aborted') => {
          if (settled) {
            return
          }
          settled = true
          stream.setRuntimeHandlers(null)
          controller.signal.removeEventListener('abort', onAbort)
          flushThinkingSteps()
          dispatchChatHistory(chatPageActions.markSseComplete(loadingMessageId))
          if (isCurrentRequest()) {
            activeStreamRef.current = null
            setIsProcessing(false)
            onCurrentRequestSettled?.()
          }
          resolve(outcome)
        }

        function onAbort() {
          settle('aborted')
        }

        const handleEvent = (event: RuntimeStreamEvent) => {
          if (!isCurrentRequest()) {
            return
          }
          if (event.event === 'run_started' && activeStreamRef.current) {
            activeStreamRef.current.runId = event.run_id
          }
          try {
            projectEvent(event)
          } catch (error) {
            console.error('Analysis failed', error)
            const errorMessage = error instanceof Error ? error.message : String(error)
            if (commitErrorToMessage) {
              dispatchChatHistory(
                chatPageActions.commitAssistantError(loadingMessageId, errorMessage)
              )
            }
            settle('error')
            return
          }
          if (terminalEventReceived) {
            settle('success')
          }
        }

        controller.signal.addEventListener('abort', onAbort)
        stream.setRuntimeHandlers({
          onRunStarted: handleEvent,
          onPhase: handleEvent,
          onRetrieval: handleEvent,
          onToolCall: handleEvent,
          onToolPermissionRequest: handleEvent,
          onToolPermissionResolved: handleEvent,
          onToolResult: handleEvent,
          onVerification: handleEvent,
          onReasoningDelta: handleEvent,
          onReasoning: handleEvent,
          onArtifact: handleEvent,
          onAnswerDelta: handleEvent,
          onRunCompleted: handleEvent,
          onRunFailed: handleEvent,
        })

        // Resume path: replay the in-flight turn's events-so-far synchronously
        // (handlers are installed, no await yields, so no live event can slip
        // in between snapshot and replay), then live events tail naturally.
        if (replayEvents) {
          for (const event of replayEvents) {
            if (settled) break
            handleEvent(event)
          }
        }

        if (op !== null) {
          stream.send?.(op)
        }
      })
    },
    [dispatchChatHistory, onCurrentRequestSettled, stream]
  )

  // VES-168: re-attach to a turn that is still running server-side (e.g. the
  // user navigated away mid-turn and came back). Rebuild the user + loading
  // messages and replay the buffered events into the projector, then tail live.
  const resumeActiveRun = useCallback(
    (active: { sessionId: string; runId: string; events: RuntimeStreamEvent[] }) => {
      const requestId = crypto.randomUUID()
      const controller = new AbortController()
      const userMessageId = getNextMessageId()
      const loadingMessageId = getNextMessageId()
      const runStarted = active.events.find(
        (event): event is Extract<RuntimeStreamEvent, { event: 'run_started' }> =>
          event.event === 'run_started'
      )
      const query = runStarted?.input ?? ''
      const thinkingStartTime = Date.now()

      activeStreamRef.current = {
        requestId,
        controller,
        loadingMessageId,
        submittedUserMessageId: userMessageId,
        hasStartedThinking: false,
        runId: active.runId,
      }

      if (query) {
        dispatchChatHistory(
          chatPageActions.appendUserMessage(buildUserMessage(userMessageId, query))
        )
      }
      dispatchChatHistory(
        chatPageActions.appendLoadingMessage(
          buildLoadingMessage(loadingMessageId, thinkingStartTime)
        )
      )
      setIsProcessing(true)

      void runStrategistStream({
        op: null,
        requestId,
        controller,
        loadingMessageId,
        thinkingStartTime,
        userMessageId,
        replayEvents: active.events,
      })
    },
    [dispatchChatHistory, getNextMessageId, runStrategistStream, sessionId]
  )

  // Drive resume once the transcript is loaded (so a late `replaceHistory`
  // can't clobber the rebuilt turn) and a run is in flight that we are not
  // already rendering. The hook remounts on navigation, so `activeStreamRef`
  // and `resumedRunIdRef` reset — letting the returning view re-attach.
  useEffect(() => {
    if (!historyReady || !streamActiveRunId) return
    if (activeStreamRef.current) return
    if (resumedRunIdRef.current === streamActiveRunId) return
    const active = streamGetActiveRun(sessionId)
    if (!active || active.runId !== streamActiveRunId) return
    if (active.sessionId !== sessionId) {
      return
    }
    resumedRunIdRef.current = active.runId
    resumeActiveRun(active)
  }, [historyReady, streamActiveRunId, streamGetActiveRun, resumeActiveRun, sessionId])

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
        op: {
          op: 'user_turn',
          query,
          provider: selectedModel.provider,
          provider_model: selectedModel.providerModel,
          enable_web_search: webSearchEnabled,
          mentions: queryMentions as unknown as Array<Record<string, unknown>>,
          mode: 'new',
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
      dispatchChatHistory,
      getNextMessageId,
      input,
      mentions,
      modelPreference,
      onRequestStarted,
      runStrategistStream,
      setInput,
      setMentions,
      webSearchEnabled,
    ]
  )

  const startBranchStream = useCallback(
    async ({
      op,
      visibleMessages,
      userMessageId,
      loadingMessageId: explicitLoadingMessageId,
    }: {
      op: ChatClientOp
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
        op,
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
        op: {
          op: 'user_turn',
          mode: 'edit',
          interaction_id: target.interactionId,
          query,
          provider: selectedModel.provider,
          provider_model: selectedModel.providerModel,
          enable_web_search: webSearchEnabled,
          mentions: (editedUserMessage.mentions ?? []) as unknown as Array<
            Record<string, unknown>
          >,
          expected_active_tip_interaction_id: expectedActiveTipInteractionId,
        },
        visibleMessages: [...chatHistory.slice(0, targetIndex), editedUserMessage],
        userMessageId: editedUserMessage.id,
      })
    },
    [chatHistory, modelPreference, setInput, setMentions, startBranchStream, webSearchEnabled]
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
        op: {
          op: 'user_turn',
          mode: 'regenerate',
          interaction_id: target.interactionId,
          query: userMessage.content,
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
    [chatHistory, modelPreference, startBranchStream, webSearchEnabled]
  )

  // VES-168 B4: the run is long-lived, so the in-process permission waiter is
  // always present. Resolving is a single `tool_permission` op — the same live
  // turn resumes and keeps streaming into the already-installed handlers; no
  // graph re-run / continuation stream.
  const handleToolPermissionDecision = useCallback(
    async (messageId: number, permission: ToolPermissionState, approved: boolean) => {
      dispatchChatHistory(
        chatPageActions.upsertToolPermission(
          messageId,
          resolvedToolPermissionState(permission, approved)
        )
      )
      stream.sendToolPermission({
        op: 'tool_permission',
        call_id: permission.callId,
        approved,
      })
    },
    [dispatchChatHistory, stream]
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
      stream.sendToolPermission({
        op: 'tool_permission',
        call_id: permission.callId,
        approved: true,
        answers,
      })
    },
    [dispatchChatHistory, stream]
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
