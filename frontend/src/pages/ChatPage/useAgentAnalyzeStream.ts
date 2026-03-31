import { streamAgentChat } from '@/shared/api'
import type {
  AnalysisPart,
  FactRow,
  RunCompletedEvent,
  RuntimeStreamEvent,
  SourceRow,
  VerifiedClaim,
} from '@/shared/api/streaming'
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from 'react'
import { getModelById } from './ChatInput'
import { chatPageActions, type ChatPageAction } from './chatPageReducer'
import {
  analysisPartsFromMarkdown,
  createBatchedThrottle,
  EMPTY_PARTS,
  factRowsFromRuntimeEvidence,
  factRowsFromRuntimeRecords,
  isAbortError,
  runtimeEventToThinkingTimeline,
  sourceRowsFromRuntimeProvenance,
  THROTTLE_INTERVAL_MS,
  upsertFactRows,
  upsertSourceRows,
} from './chatStreamUtils'
import type { ChatMessage, ThinkingTimelineEvent } from './types'
import { getTimeCode } from './utils'

interface ActiveStreamRequest {
  requestId: string
  controller: AbortController
  loadingMessageId: number
}

export interface AbortActiveStreamOptions {
  clearProcessing?: boolean
  removeLoadingMessage?: boolean
}

interface UseAgentAnalyzeStreamOptions {
  input: string
  setInput: Dispatch<SetStateAction<string>>
  sessionId: string
  modelPreference: string
  getNextMessageId: () => number
  dispatchChatHistory: Dispatch<ChatPageAction>
  onRequestStarted?: () => void
  onCurrentRequestSettled?: () => void
}

interface UseAgentAnalyzeStreamResult {
  isProcessing: boolean
  abortActiveStream: (options?: AbortActiveStreamOptions) => void
  handleSend: () => Promise<void>
}

const buildUserMessage = (messageId: number, query: string): ChatMessage => ({
  id: messageId,
  role: 'user',
  content: query,
  timestamp: getTimeCode(),
})

const buildLoadingMessage = (
  messageId: number,
  thinkingStartTime: number
): ChatMessage => ({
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
  approvals: [],
  usage: null,
  durationMs: null,
  verifiedClaims: [],
  formulaFactIds: {},
  selectedFactId: null,
})

const buildCanonicalAssistantParts = (
  payload: RunCompletedEvent,
  streamedMarkdown: string
): AnalysisPart[] => {
  const answerText = payload.output.answer.text.trim()
  if (answerText.length > 0) {
    return analysisPartsFromMarkdown(payload.output.answer.text)
  }

  if (streamedMarkdown.trim().length > 0) {
    return analysisPartsFromMarkdown(streamedMarkdown)
  }

  return [...EMPTY_PARTS]
}

export function useAgentAnalyzeStream({
  input,
  setInput,
  sessionId,
  modelPreference,
  getNextMessageId,
  dispatchChatHistory,
  onRequestStarted,
  onCurrentRequestSettled,
}: UseAgentAnalyzeStreamOptions): UseAgentAnalyzeStreamResult {
  const [isProcessing, setIsProcessing] = useState(false)
  const activeStreamRef = useRef<ActiveStreamRequest | null>(null)

  const abortActiveStream = useCallback(
    (options: AbortActiveStreamOptions = {}) => {
      const { clearProcessing = true, removeLoadingMessage = false } = options
      const activeStream = activeStreamRef.current

      if (!activeStream) {
        return
      }

      activeStreamRef.current = null
      activeStream.controller.abort()

      if (removeLoadingMessage) {
        dispatchChatHistory(
          chatPageActions.removeLoadingMessage(activeStream.loadingMessageId)
        )
      }

      if (clearProcessing) {
        setIsProcessing(false)
      }
    },
    [dispatchChatHistory]
  )

  useEffect(() => {
    return () => {
      activeStreamRef.current?.controller.abort()
      activeStreamRef.current = null
    }
  }, [])

  const handleSend = useCallback(async () => {
    if (!input.trim()) {
      return
    }

    const query = input
    abortActiveStream({ clearProcessing: false, removeLoadingMessage: true })

    const requestId = crypto.randomUUID()
    const controller = new AbortController()
    const userMessageId = getNextMessageId()
    const loadingMessageId = getNextMessageId()
    activeStreamRef.current = {
      requestId,
      controller,
      loadingMessageId,
    }

    const isCurrentRequest = () =>
      activeStreamRef.current?.requestId === requestId

    dispatchChatHistory(
      chatPageActions.appendUserMessage(buildUserMessage(userMessageId, query))
    )
    setInput('')
    setIsProcessing(true)
    onRequestStarted?.()

    const thinkingStartTime = Date.now()
    dispatchChatHistory(
      chatPageActions.appendLoadingMessage(
        buildLoadingMessage(loadingMessageId, thinkingStartTime)
      )
    )

    const updateThinkingSteps = (chunks: ThinkingTimelineEvent[]) => {
      if (!isCurrentRequest()) {
        return
      }

      dispatchChatHistory(
        chatPageActions.appendThinkingChunks(loadingMessageId, chunks)
      )
    }

    const { add: addThinkingStep, flush: flushThinkingSteps } =
      createBatchedThrottle(updateThinkingSteps, THROTTLE_INTERVAL_MS)

    let hasCommittedParts = false
    let terminalEventReceived = false
    let streamedMarkdown = ''
    let collectedFacts: FactRow[] = []
    let collectedVerifiedClaims: VerifiedClaim[] = []
    let collectedSources: SourceRow[] = []

    const upsertSources = (sources: SourceRow[]) => {
      if (!isCurrentRequest()) {
        return
      }

      for (const source of sources) {
        if (!collectedSources.some((existing) => existing.url === source.url)) {
          collectedSources = [...collectedSources, source]
        }

        dispatchChatHistory(
          chatPageActions.upsertSource(loadingMessageId, source)
        )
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

    const upsertVerifiedClaims = (claims: VerifiedClaim[]) => {
      for (const claim of claims) {
        const nextIndex = collectedVerifiedClaims.findIndex(
          (existing) => existing.fact_id === claim.fact_id
        )
        if (nextIndex < 0) {
          collectedVerifiedClaims = [...collectedVerifiedClaims, claim]
          continue
        }
        collectedVerifiedClaims = collectedVerifiedClaims.map((existing, index) =>
          index === nextIndex ? claim : existing
        )
      }
    }

    const addRuntimeEvent = (event: RuntimeStreamEvent) => {
      if (!isCurrentRequest()) {
        return
      }

      const nextChunks = runtimeEventToThinkingTimeline(event, {
        timestamp: Date.now(),
        elapsedMs: Date.now() - thinkingStartTime,
      })

      for (const chunk of nextChunks) {
        addThinkingStep(chunk)
      }
    }

    const handleAnswerDelta = (text: string) => {
      if (!isCurrentRequest()) {
        return
      }

      streamedMarkdown += text
      dispatchChatHistory(
        chatPageActions.appendTextPart(loadingMessageId, text)
      )
    }

    const handleDone = (payload: RunCompletedEvent) => {
      if (hasCommittedParts || !isCurrentRequest()) {
        return
      }

      hasCommittedParts = true
      const canonicalParts = buildCanonicalAssistantParts(
        payload,
        streamedMarkdown
      )
      const completedSources = sourceRowsFromRuntimeProvenance(
        payload.output.evidence.provenance
      )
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
          approvals: [],
          usage: payload.output.usage ?? null,
          durationMs: payload.output.duration_ms ?? null,
          verifiedClaims: collectedVerifiedClaims,
          formulas: {},
          formulaFactIds: {},
          timestamp: getTimeCode(),
          ref: `REC-${Math.floor(Math.random() * 900) + 100}`,
        })
      )
    }

    try {
      const selectedModel = getModelById(modelPreference)
      await streamAgentChat({
        endpoint: '/agents/analyze/sse',
        body: {
          query,
          session_id: sessionId,
          provider: selectedModel.provider,
          provider_model: selectedModel.providerModel,
        },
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
            sourceRowsFromRuntimeProvenance(
              payload.items.map((item) => item.provenance)
            )
          )
        },
        onToolCall: (payload) => {
          addRuntimeEvent(payload)
        },
        onToolResult: (payload) => {
          const mappedSources = sourceRowsFromRuntimeProvenance(payload.provenance)
          const mappedFacts = factRowsFromRuntimeRecords(payload.evidence, payload.provenance, {
            toolName: payload.tool_name,
          })
          addRuntimeEvent(payload)
          upsertSources(mappedSources)
          upsertFacts(mappedFacts)
        },
        onVerification: (payload) => {
          addRuntimeEvent(payload)
          upsertSources(sourceRowsFromRuntimeProvenance(payload.provenance))
          upsertFacts(factRowsFromRuntimeRecords(payload.evidence, payload.provenance))
          upsertVerifiedClaims(payload.claims)
        },
        onArtifact: (payload) => {
          addRuntimeEvent(payload)
          upsertSources(sourceRowsFromRuntimeProvenance(payload.provenance))
        },
        onAnswerDelta: (payload) => {
          handleAnswerDelta(payload.delta)
        },
        onRunCompleted: (payload) => {
          terminalEventReceived = true
          addRuntimeEvent(payload)
          upsertSources(
            sourceRowsFromRuntimeProvenance(payload.output.evidence.provenance)
          )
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
        return
      }

      if (!isCurrentRequest()) {
        return
      }

      console.error('Analysis failed', error)
      const errorMessage =
        error instanceof Error ? error.message : String(error)

      dispatchChatHistory(
        chatPageActions.commitAssistantError(loadingMessageId, errorMessage)
      )
    } finally {
      flushThinkingSteps()
      dispatchChatHistory(chatPageActions.markSseComplete(loadingMessageId))

      if (isCurrentRequest()) {
        activeStreamRef.current = null
        setIsProcessing(false)
        onCurrentRequestSettled?.()
      }
    }
  }, [
    abortActiveStream,
    dispatchChatHistory,
    input,
    modelPreference,
    onCurrentRequestSettled,
    onRequestStarted,
    sessionId,
    setInput,
    getNextMessageId,
  ])

  return {
    isProcessing,
    abortActiveStream,
    handleSend,
  }
}
