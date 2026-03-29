import { streamAgentChat } from '@/shared/api'
import type {
  AnalysisPart,
  FactRow,
  SourceRow,
  UsageSummary,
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
  createBatchedThrottle,
  EMPTY_PARTS,
  isAbortError,
  metadataForToolEnd,
  THROTTLE_INTERVAL_MS,
} from './chatStreamUtils'
import type { ApprovalRequest, ChatMessage, ThinkingTimelineEvent } from './types'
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
  formulaFactIds: {},
  selectedFactId: null,
})

const getModelLane = (modelPreference: string): string | undefined => {
  const selectedModel = getModelById(modelPreference)

  switch (selectedModel.provider) {
    case 'xai':
      return modelPreference === 'fast' ? 'fast' : 'reasoning'
    case 'deepseek':
      return modelPreference === 'deepseek-chat' ? 'fast' : 'reasoning'
    default:
      return undefined
  }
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

    const handleFact = (fact: FactRow) => {
      if (!isCurrentRequest()) {
        return
      }

      dispatchChatHistory(chatPageActions.upsertFact(loadingMessageId, fact))
    }

    const handleSource = (source: SourceRow) => {
      if (!isCurrentRequest()) {
        return
      }

      dispatchChatHistory(chatPageActions.upsertSource(loadingMessageId, source))
    }

    const handleApproval = (approval: ApprovalRequest) => {
      if (!isCurrentRequest()) {
        return
      }

      dispatchChatHistory(
        chatPageActions.upsertApproval(loadingMessageId, approval)
      )
    }

    const handleText = (text: string) => {
      if (!isCurrentRequest()) {
        return
      }

      dispatchChatHistory(
        chatPageActions.appendTextPart(loadingMessageId, text)
      )
    }

    const handleRef = (factId: string) => {
      if (!isCurrentRequest()) {
        return
      }

      dispatchChatHistory(chatPageActions.appendRefPart(loadingMessageId, factId))
    }

    const handleDone = (payload: {
      response_id: string
      parts: AnalysisPart[]
      facts: FactRow[]
      sources: SourceRow[]
      approvals: ApprovalRequest[]
      usage: UsageSummary
      duration_ms: number
      formulas: Record<string, string>
      formula_fact_ids: Record<string, string[]>
    }) => {
      if (hasCommittedParts || !isCurrentRequest()) {
        return
      }

      hasCommittedParts = true

      dispatchChatHistory(
        chatPageActions.commitAssistantDone({
          messageId: loadingMessageId,
          parts: payload.parts,
          facts: payload.facts ?? [],
          sources: payload.sources ?? [],
          approvals: payload.approvals ?? [],
          usage: payload.usage ?? null,
          durationMs: payload.duration_ms ?? null,
          formulas: payload.formulas ?? {},
          formulaFactIds: payload.formula_fact_ids ?? {},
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
          model: getModelLane(modelPreference),
        },
        signal: controller.signal,
        onThinking: (payload) => {
          if (!payload.text) {
            return
          }

          if (!isCurrentRequest()) {
            return
          }

          dispatchChatHistory(
            chatPageActions.appendReasoningText(
              loadingMessageId,
              payload.text
            )
          )
          addThinkingStep({
            type: 'reasoning_delta' as const,
            text: payload.text,
            timestamp: Date.now(),
            elapsed_ms: Date.now() - thinkingStartTime,
          })
        },
        onToolStart: (payload) => {
          addThinkingStep({
            type: 'log' as const,
            agent: 'orchestrator' as const,
            action: `Calling ${payload.tool_name}`,
            timestamp: Date.now(),
            elapsed_ms: Date.now() - thinkingStartTime,
            metadata: {
              tool: payload.tool_name,
              call_id: payload.call_id,
              is_native: payload.is_native,
            },
          })
        },
        onToolEnd: (payload) => {
          addThinkingStep({
            type: 'log' as const,
            agent: 'orchestrator' as const,
            action: `Completed ${payload.tool_name}`,
            timestamp: Date.now(),
            elapsed_ms: Date.now() - thinkingStartTime,
            metadata: metadataForToolEnd(
              payload as unknown as Record<string, unknown>
            ),
          })

          for (const fact of payload.evidence ?? []) {
            handleFact(fact)
          }
        },
        onText: (payload) => {
          handleText(payload.text)
        },
        onRef: (payload) => {
          handleRef(payload.fact_id)
        },
        onSource: (payload) => {
          addThinkingStep({
            type: 'log' as const,
            agent: 'scout' as const,
            action: `Found source: ${payload.title ?? payload.url}`,
            timestamp: Date.now(),
            elapsed_ms: Date.now() - thinkingStartTime,
            metadata: { source_urls: [payload.url], sources: [payload.url] },
          })
          handleSource({
            url: payload.url,
            title: payload.title,
            source_type: payload.source_type,
          })
        },
        onApproval: (payload) => {
          handleApproval({
            ...payload,
            status: 'pending',
            executionResult: null,
          })
        },
        onDone: (payload) => {
          flushThinkingSteps()
          handleDone(payload)
        },
        onError: (chunk) => {
          throw new Error(chunk.detail || 'Unknown error')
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
      })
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
