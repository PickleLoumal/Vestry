import GradualBlur from '@/components/ui/GradualBlur'
import { AnalysisRenderer, FormulaAccordion, Markdown, ReferenceList } from '@/components/widgets'
import { customFetch, streamAgentChat } from '@/shared/api'
import type {
  AnalysisPart,
  FactRow,
  SourceRow,
  UsageSummary,
} from '@/shared/api/streaming'
import { AnimatePresence, motion } from 'framer-motion'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ChatInput } from './ChatInput'
import { ChatSessionSidebar } from './ChatSessionSidebar'
import { ThinkingBlock } from './ThinkingBlock'
import { TranscriptRow } from './TranscriptRow'
import { WealthSidebar } from './WealthSidebar'
import type { ApprovalRequest, ChatMessage, ThinkingTimelineEvent } from './types'
import { getTimeCode } from './utils'

// =============================================================================
// Constants for Performance Optimization
// =============================================================================

/** Maximum thinking steps to retain (prevents memory issues in long conversations) */
const MAX_THINKING_STEPS = 200

/** Throttle interval for UI updates during streaming (milliseconds) */
const THROTTLE_INTERVAL_MS = 50

/** Persist last active session between refreshes */
const SESSION_STORAGE_KEY = 'vestry_active_session'
const GROK_MODEL_STORAGE_KEY = 'vestry_grok_model'

interface SessionHistoryItem {
  id: string
  query: string
  created_at: string
  thinking_steps?: ThinkingTimelineEvent[]
  thinking_start_ms?: number
  markdown?: string | null
  markdown_compat?: string | null
  response_summary?: string | null
  source_urls?: string[] | null
  sources?: SourceRow[] | null
  approvals?: ApprovalRequest[] | null
  usage?: UsageSummary | null
  duration_ms?: number | null
  references?: ChatMessage['references'] | null
  formulas?: ChatMessage['formulas'] | null
  document?: unknown | null
  parts?: AnalysisPart[] | null
  facts?: FactRow[] | null
  formula_fact_ids?: ChatMessage['formulaFactIds'] | null
  stream_version?: string | null
}

interface ActiveStreamRequest {
  requestId: string
  controller: AbortController
  loadingMessageId: number
}

interface AbortActiveStreamOptions {
  clearProcessing?: boolean
  removeLoadingMessage?: boolean
}

const isAbortError = (error: unknown): boolean => {
  if (error instanceof DOMException) {
    return error.name === 'AbortError'
  }
  return error instanceof Error && error.name === 'AbortError'
}

const getStorageItem = (key: string): string | null => {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

const setStorageItem = (key: string, value: string): void => {
  try {
    localStorage.setItem(key, value)
  } catch {
    // Ignore storage errors (private mode, disabled storage).
  }
}

const normalizeThinkingTimeline = (value: unknown): ThinkingTimelineEvent[] => {
  if (!Array.isArray(value)) {
    return []
  }

  return value.flatMap((entry): ThinkingTimelineEvent[] => {
    if (!entry || typeof entry !== 'object') {
      return []
    }

    const raw = entry as Record<string, unknown>
    const ts = typeof raw.timestamp === 'number' ? raw.timestamp : undefined

    if (raw.type === 'log') {
      return [raw as unknown as ThinkingTimelineEvent]
    }

    if (raw.type === 'thinking' && typeof raw.reasoning_tokens === 'number') {
      return [{
        type: 'log' as const,
        agent: 'orchestrator' as const,
        action: `Reasoning (${(raw.reasoning_tokens as number).toLocaleString()} tokens)`,
        timestamp: ts,
      }]
    }

    if (raw.type === 'tool_start' && typeof raw.tool_name === 'string') {
      return [{
        type: 'log' as const,
        agent: 'orchestrator' as const,
        action: `Calling ${raw.tool_name}`,
        timestamp: ts,
        metadata: { tool: raw.tool_name, call_id: raw.call_id },
      }]
    }

    if (raw.type === 'tool_end' && typeof raw.tool_name === 'string') {
      return [{
        type: 'log' as const,
        agent: 'orchestrator' as const,
        action: `Completed ${raw.tool_name}`,
        timestamp: ts,
        metadata: {
          tool: raw.tool_name,
          call_id: raw.call_id,
          duration_ms: raw.duration_ms,
          evidence_count: Array.isArray(raw.evidence) ? raw.evidence.length : 0,
        },
      }]
    }

    if (raw.type === 'source' && typeof raw.url === 'string') {
      return [{
        type: 'log' as const,
        agent: 'scout' as const,
        action: `Found source: ${typeof raw.title === 'string' ? raw.title : raw.url}`,
        timestamp: ts,
        metadata: { source_urls: [raw.url], sources: [raw.url] },
      }]
    }

    return [raw as unknown as ThinkingTimelineEvent]
  })
}

const normalizeStoredApprovals = (value: unknown): ApprovalRequest[] => {
  if (!Array.isArray(value)) {
    return []
  }

  return value.flatMap((entry) => {
    if (!entry || typeof entry !== 'object') {
      return []
    }

    const candidate = entry as Record<string, unknown>
    if (typeof candidate.proposal_id !== 'string' || typeof candidate.summary !== 'string') {
      return []
    }

    return [
      {
        proposal_id: candidate.proposal_id,
        action_type: typeof candidate.action_type === 'string' ? candidate.action_type : 'proposal',
        summary: candidate.summary,
        details:
          candidate.details && typeof candidate.details === 'object'
            ? (candidate.details as Record<string, unknown>)
            : {},
        impact:
          candidate.impact && typeof candidate.impact === 'object'
            ? (candidate.impact as Record<string, unknown>)
            : undefined,
        status:
          candidate.status === 'approved' || candidate.status === 'rejected' || candidate.status === 'pending'
            ? candidate.status
            : 'pending',
        executionResult:
          candidate.executionResult && typeof candidate.executionResult === 'object'
            ? (candidate.executionResult as Record<string, unknown>)
            : null,
      },
    ]
  })
}

// =============================================================================
// Utility: Batched Throttle for Streaming Updates
// =============================================================================

/**
 * Creates a throttled function that BATCHES all calls during the interval.
 * Unlike a normal throttle that only keeps the last call, this accumulates
 * all items and flushes them together - critical for streaming data.
 */
function createBatchedThrottle<T>(
  fn: (items: T[]) => void,
  interval: number
): { add: (item: T) => void; flush: () => void } {
  let batch: T[] = []
  let timeoutId: ReturnType<typeof setTimeout> | null = null
  let lastExecution = 0

  const flushBatch = () => {
    if (batch.length > 0) {
      fn(batch)
      batch = []
      lastExecution = Date.now()
    }
    if (timeoutId) {
      clearTimeout(timeoutId)
      timeoutId = null
    }
  }

  const add = (item: T) => {
    batch.push(item)

    const now = Date.now()
    const timeSinceLastExecution = now - lastExecution

    if (timeSinceLastExecution >= interval) {
      // Enough time has passed, flush immediately
      flushBatch()
    } else if (!timeoutId) {
      // Schedule a flush
      timeoutId = setTimeout(flushBatch, interval - timeSinceLastExecution)
    }
  }

  return { add, flush: flushBatch }
}

const EMPTY_PARTS: AnalysisPart[] = []

const cloneAnalysisPart = (part: AnalysisPart): AnalysisPart =>
  part.type === 'text'
    ? { type: 'text', text: part.text }
    : { type: 'ref', fact_id: part.fact_id }

const normalizeStoredAnalysisParts = (value: unknown): AnalysisPart[] => {
  if (!Array.isArray(value)) {
    return [...EMPTY_PARTS]
  }

  const normalized: AnalysisPart[] = []

  for (const part of value) {
    if (!part || typeof part !== 'object') {
      continue
    }

    if ((part as { type?: unknown }).type === 'text' && typeof (part as { text?: unknown }).text === 'string') {
      normalized.push({
        type: 'text',
        text: (part as { text: string }).text,
      })
      continue
    }

    if (
      (part as { type?: unknown }).type === 'ref' &&
      typeof (part as { fact_id?: unknown }).fact_id === 'string' &&
      (part as { fact_id: string }).fact_id.length > 0
    ) {
      normalized.push({
        type: 'ref',
        fact_id: (part as { fact_id: string }).fact_id,
      })
    }
  }

  return normalized
}

const hasAnalysisParts = (
  parts: AnalysisPart[] | null | undefined
): parts is AnalysisPart[] => Array.isArray(parts) && parts.length > 0

const ensureAnalysisParts = (parts: AnalysisPart[] | null | undefined): AnalysisPart[] =>
  normalizeStoredAnalysisParts(parts).map(cloneAnalysisPart)

const legacyDocumentToParts = (document: unknown): AnalysisPart[] => {
  if (
    !document ||
    typeof document !== 'object' ||
    !Array.isArray((document as { blocks?: unknown }).blocks)
  ) {
    return [...EMPTY_PARTS]
  }

  const blocks = (document as { blocks: unknown[] }).blocks
  const parts: AnalysisPart[] = []
  let previousBlockType: unknown = null

  for (const block of blocks) {
    if (!block || typeof block !== 'object' || !Array.isArray((block as { parts?: unknown }).parts)) {
      continue
    }

    const blockParts = (block as { parts: unknown[] }).parts
    const blockType = (block as { type?: unknown }).type
    const nextBlockParts: AnalysisPart[] = []

    if (blockType === 'heading') {
      nextBlockParts.push({ type: 'text', text: '## ' })
    }

    if (blockType === 'bullet_item') {
      nextBlockParts.push({ type: 'text', text: '- ' })
    }

    for (const part of blockParts) {
      if (!part || typeof part !== 'object') {
        continue
      }

      if ((part as { kind?: unknown }).kind === 'text' && typeof (part as { text?: unknown }).text === 'string') {
        nextBlockParts.push({
          type: 'text',
          text: (part as { text: string }).text,
        })
      }

      if (
        (part as { kind?: unknown }).kind === 'fact_ref' &&
        typeof (part as { fact_id?: unknown }).fact_id === 'string'
      ) {
        nextBlockParts.push({
          type: 'ref',
          fact_id: (part as { fact_id: string }).fact_id,
        })
      }
    }

    if (!nextBlockParts.length) {
      continue
    }

    if (parts.length) {
      const separator =
        blockType === 'bullet_item' && previousBlockType === 'bullet_item' ? '\n' : '\n\n'
      parts.push({ type: 'text', text: separator })
    }

    parts.push(...nextBlockParts)
    previousBlockType = blockType
  }

  return parts
}

const upsertFactRows = (existing: FactRow[] | undefined, nextFact: FactRow): FactRow[] => {
  const current = existing ?? []
  const nextIndex = current.findIndex((fact) => fact.id === nextFact.id)

  if (nextIndex < 0) {
    return [...current, nextFact]
  }

  return current.map((fact, index) => (index === nextIndex ? nextFact : fact))
}

const appendAnalysisPart = (
  parts: AnalysisPart[] | null | undefined,
  part: AnalysisPart
): AnalysisPart[] => [...ensureAnalysisParts(parts), cloneAnalysisPart(part)]

const deriveMarkdownFromParts = (
  parts: AnalysisPart[] | null | undefined,
  facts: FactRow[] | undefined
): string => {
  if (!parts?.length) {
    return ''
  }

  const factLookup = new Map((facts ?? []).map((fact) => [fact.id, fact.display_value]))
  return parts
    .map((part) => {
      if (part.type === 'text') {
        return part.text
      }
      return factLookup.get(part.fact_id) ?? `[${part.fact_id}]`
    })
    .join('')
}

const deriveSourceUrlsFromFacts = (
  facts: FactRow[] | undefined,
  existing: string[] | undefined,
  sources?: SourceRow[]
): string[] => {
  if (existing && existing.length > 0) {
    return existing
  }

  if (sources && sources.length > 0) {
    return Array.from(
      new Set(
        sources
          .map((source) => source.url)
          .filter((url): url is string => typeof url === 'string' && url.trim().length > 0)
      )
    )
  }

  if (!facts?.length) {
    return []
  }

  return Array.from(
    new Set(
      facts
        .map((fact) => fact.url)
        .filter((url): url is string => typeof url === 'string' && url.trim().length > 0)
    )
  )
}

interface StructuredStrategistRowProps {
  msg: ChatMessage
  onFactSelect: (messageId: number, factId: string) => void
}

const StructuredStrategistRow = ({ msg, onFactSelect }: StructuredStrategistRowProps) => {
  const thinkingSteps = msg.thinkingSteps ?? []
  const parts = msg.parts ?? EMPTY_PARTS
  const facts = msg.facts ?? []
  const messageScopeId = `message-${msg.id}`
  const sourceUrls = deriveSourceUrlsFromFacts(facts, msg.sourceUrls, msg.sources)
  const hasStructuredNarrative = hasAnalysisParts(parts)
  const fallbackMarkdown = msg.markdownCompat ?? msg.markdown ?? msg.content
  const shouldRenderFallbackMarkdown =
    !msg.isLoading && !hasStructuredNarrative && !!fallbackMarkdown
  const hasSourceUrls = sourceUrls.length > 0
  const hasFormulas = !!msg.formulas && Object.keys(msg.formulas).length > 0

  const getDomain = (url: string): string => {
    try {
      return new URL(url).hostname.replace('www.', '')
    } catch {
      return url.slice(0, 30)
    }
  }

  return (
    <div className="py-1">
      {msg.isLoading ? (
        <ThinkingBlock
          steps={thinkingSteps}
          startTime={msg.thinkingStartTime ?? Date.now()}
          isComplete={false}
          placeholderText={fallbackMarkdown || 'Initiating analysis…'}
          reasoningText={msg.reasoningText}
        />
      ) : thinkingSteps.length > 0 ? (
        <div className="mb-6">
          <ThinkingBlock
            steps={thinkingSteps}
            startTime={msg.thinkingStartTime ?? Date.now()}
            isComplete={true}
            reasoningText={msg.reasoningText}
          />
        </div>
      ) : null}

      {(hasStructuredNarrative || shouldRenderFallbackMarkdown) && (
        <div className={msg.isLoading ? 'mt-4 max-w-5xl' : 'max-w-5xl'}>
          {hasStructuredNarrative ? (
            <AnalysisRenderer
              parts={parts}
              facts={facts}
              selectedFactId={msg.selectedFactId ?? null}
              onFactSelect={(factId) => onFactSelect(msg.id, factId)}
            />
          ) : (
            <Markdown
              content={fallbackMarkdown}
              compatibilityMode={true}
              scopeId={messageScopeId}
              showFormulaAccordion={false}
              formulas={msg.formulas}
              references={msg.references}
            />
          )}
        </div>
      )}

      {!msg.isLoading && hasFormulas && msg.formulas && (
        <div className="max-w-5xl">
          <FormulaAccordion formulas={msg.formulas} />
        </div>
      )}

      {!msg.isLoading && msg.sseComplete !== false && facts.length > 0 && (
        <ReferenceList
          scopeId={messageScopeId}
          facts={facts}
          references={msg.references}
          selectedFactId={msg.selectedFactId ?? null}
        />
      )}

      {hasSourceUrls && (
        <div className="mt-8 flex items-center gap-4">
          <div className="flex items-center gap-2">
            <div className="flex items-center -space-x-1.5">
              {sourceUrls.slice(0, 5).map((url, index) => {
                const domain = getDomain(url)
                const faviconUrl = `https://www.google.com/s2/favicons?domain=${domain}&sz=16`

                return (
                  <a
                    key={index}
                    href={url}
                    target="_blank"
                    rel="noopener noreferrer"
                    title={domain}
                    className="relative w-4 h-4 rounded-full bg-white border border-zinc-200 flex items-center justify-center overflow-hidden hover:z-10 hover:scale-125 transition-transform"
                    style={{ zIndex: 10 - index }}
                  >
                    <img
                      src={faviconUrl}
                      alt={domain}
                      className="w-2.5 h-2.5"
                      onError={(event) => {
                        ;(event.target as HTMLImageElement).style.display = 'none'
                        ;(event.target as HTMLImageElement).nextElementSibling?.classList.remove(
                          'hidden'
                        )
                      }}
                    />
                    <span className="hidden text-[7px] font-medium text-zinc-500">
                      {domain.charAt(0)}
                    </span>
                  </a>
                )
              })}
            </div>
            <span className="text-[11px] text-zinc-400">
              {sourceUrls.length} source{sourceUrls.length > 1 ? 's' : ''}
            </span>
          </div>
        </div>
      )}
    </div>
  )
}

/**
 * VESTRY TERMINAL - SWISS INTELLIGENCE CHAT
 * ------------------------------------
 * Design Philosophy: International Typographic Style (Swiss Style).
 * Refined Layout: Clean grids, purposeful whitespace, and structured hierarchy.
 */

export default function ChatPage() {
  const [input, setInput] = useState('')
  const [isProcessing, setIsProcessing] = useState(false)

  // Grok lane selection (persisted in localStorage)
  const [modelPreference, setModelPreference] = useState<'fast' | 'reasoning'>(() => {
    const stored = getStorageItem(GROK_MODEL_STORAGE_KEY)
    return stored === 'fast' ? 'fast' : 'reasoning'
  })

  // Session ID for conversation memory continuity
  const initialSessionId = useMemo(() => getStorageItem(SESSION_STORAGE_KEY), [])
  const [sessionId, setSessionId] = useState<string>(() => initialSessionId ?? crypto.randomUUID())
  const hasRestoredSession = useRef(false)
  const activeStreamRef = useRef<ActiveStreamRequest | null>(null)

  // Persist Grok lane selection locally
  useEffect(() => {
    setStorageItem(GROK_MODEL_STORAGE_KEY, modelPreference)
  }, [modelPreference])

  // Real metrics from API response (SSOT: QuantReport.metrics)
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const [quantMetrics, setQuantMetrics] = useState<any | null>(null)

  // Trigger to refresh session sidebar after message sent
  const [sessionRefreshTrigger, setSessionRefreshTrigger] = useState(0)

  // Start with empty history - shows centered greeting for new sessions
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([])

  const messagesEndRef = useRef<HTMLDivElement>(null)
  const scrollContainerRef = useRef<HTMLDivElement>(null)

  // Fetch quant metrics on mount
  useEffect(() => {
    const fetchQuantMetrics = async () => {
      try {
        const data = await customFetch<{ metrics?: any }>('/quant/deepscan', {
          method: 'POST',
          body: {},
        })

        if (data.metrics) {
          setQuantMetrics(data.metrics)
        } else {
          console.log('Initial metrics fetch failed, will populate on first query')
        }
      } catch {
        console.log('Initial metrics parse failed')
      }
    }

    fetchQuantMetrics()
  }, [])

  // Auto-scroll: on send + during streaming if user is near bottom
  // Uses instant scroll during streaming to avoid smooth-animation race condition
  // (smooth scroll can't keep up with growing content → isNearBottom goes false)
  const scrollToUserMessage = useRef(false)
  const isNearBottom = useRef(true)
  const lastProgrammaticScroll = useRef(0)

  const handleScroll = useCallback(() => {
    // Ignore scroll events caused by our own programmatic scrolling
    if (Date.now() - lastProgrammaticScroll.current < 150) return
    const container = scrollContainerRef.current
    if (!container) return
    const threshold = 150 // px from bottom
    isNearBottom.current =
      container.scrollHeight - container.scrollTop - container.clientHeight < threshold
  }, [])

  const abortActiveStream = useCallback((options: AbortActiveStreamOptions = {}) => {
    const { clearProcessing = true, removeLoadingMessage = false } = options
    const activeStream = activeStreamRef.current

    if (!activeStream) {
      return
    }

    activeStreamRef.current = null
    activeStream.controller.abort()

    if (removeLoadingMessage) {
      setChatHistory((prev) =>
        prev.filter((message) => message.id !== activeStream.loadingMessageId || !message.isLoading)
      )
    }

    if (clearProcessing) {
      setIsProcessing(false)
    }
  }, [])

  const handleFactSelect = useCallback((messageId: number, factId: string) => {
    setChatHistory((prev) =>
      prev.map((message) =>
        message.id === messageId ? { ...message, selectedFactId: factId } : message
      )
    )
  }, [])

  useEffect(() => {
    const shouldScroll = scrollToUserMessage.current || (isProcessing && isNearBottom.current)
    if (shouldScroll) {
      if (scrollToUserMessage.current) {
        // User just sent message — smooth scroll to bottom
        messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
        scrollToUserMessage.current = false
      } else {
        // Streaming update — instant scroll (no animation conflict)
        const container = scrollContainerRef.current
        if (container) {
          container.scrollTop = container.scrollHeight
          lastProgrammaticScroll.current = Date.now()
          isNearBottom.current = true // We know we're at bottom
        }
      }
    }
  }, [chatHistory, isProcessing])

  const loadSessionHistory = useCallback(async (id: string) => {
    try {
      const history = await customFetch<SessionHistoryItem[]>(`/agents/sessions/${id}/history`)

      if (history.length === 0) {
        // Empty history - show centered greeting
        setChatHistory([])
        return
      }

      // Convert history to ChatMessage format
      const messages: ChatMessage[] = []
      let msgId = Date.now()
      for (const item of history) {
        const timestamp = new Date(item.created_at).toLocaleTimeString('en-US', {
          hour12: false,
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
        })

        const thinkingSteps = normalizeThinkingTimeline(item.thinking_steps)
        const thinkingStartTime =
          typeof item.thinking_start_ms === 'number'
            ? item.thinking_start_ms
            : (thinkingSteps[0]?.timestamp ?? new Date(item.created_at).getTime())
        const hasThinkingSteps = thinkingSteps.length > 0

        // Add user message
        messages.push({
          id: msgId++,
          role: 'user',
          content: item.query,
          timestamp,
        })

        const markdownCompat =
          typeof item.markdown_compat === 'string' && item.markdown_compat.trim().length > 0
            ? item.markdown_compat
            : null
        const markdown =
          markdownCompat ??
          (typeof item.markdown === 'string' && item.markdown.trim().length > 0
            ? item.markdown
            : (item.response_summary ?? 'Analysis complete.'))
        const sourceUrls = Array.isArray(item.source_urls) ? item.source_urls : []
        const sources = Array.isArray(item.sources) ? item.sources : []
        const approvals = normalizeStoredApprovals(item.approvals)
        const references = Array.isArray(item.references) ? item.references : []
        const formulas = item.formulas ?? {}
        const storedParts = normalizeStoredAnalysisParts(item.parts)
        const flatDocumentParts = normalizeStoredAnalysisParts(item.document)
        const parts =
          storedParts.length > 0
            ? storedParts
            : flatDocumentParts.length > 0
              ? flatDocumentParts
              : legacyDocumentToParts(item.document)
        const facts = Array.isArray(item.facts) ? item.facts : []
        const formulaFactIds = item.formula_fact_ids ?? {}
        const content =
          markdown ||
          deriveMarkdownFromParts(parts, facts) ||
          item.response_summary ||
          'Analysis complete.'

        messages.push({
          id: msgId++,
          role: 'strategist',
          content,
          markdown,
          markdownCompat,
          sourceUrls,
          sources,
          approvals,
          usage: item.usage ?? null,
          durationMs: item.duration_ms ?? null,
          formulas,
          parts,
          facts,
          formulaFactIds,
          streamVersion: item.stream_version ?? null,
          selectedFactId: null,
          references,
          timestamp,
          ref: `HIST-${item.id.slice(0, 4).toUpperCase()}`,
          thinkingSteps: hasThinkingSteps ? thinkingSteps : undefined,
          thinkingStartTime: hasThinkingSteps ? thinkingStartTime : undefined,
        })
      }

      setChatHistory(messages)

      // Scroll to top when loading history
      setTimeout(() => {
        scrollContainerRef.current?.scrollTo({ top: 0, behavior: 'smooth' })
      }, 100)
    } catch (error) {
      console.error('Failed to fetch session history:', error)
      // Network error - show empty greeting instead of error message
      setChatHistory([])
    }
  }, [])

  useEffect(() => {
    if (!initialSessionId || hasRestoredSession.current) {
      return
    }
    hasRestoredSession.current = true
    void loadSessionHistory(initialSessionId)
  }, [initialSessionId, loadSessionHistory])

  useEffect(() => {
    setStorageItem(SESSION_STORAGE_KEY, sessionId)
  }, [sessionId])

  useEffect(() => {
    return () => {
      activeStreamRef.current?.controller.abort()
      activeStreamRef.current = null
    }
  }, [])

  const handleSend = async () => {
    if (!input.trim()) return

    const query = input
    abortActiveStream({ clearProcessing: false, removeLoadingMessage: true })

    const requestId = crypto.randomUUID()
    const controller = new AbortController()
    const userMessageId = Date.now()
    const loadingMessageId = userMessageId + 1
    activeStreamRef.current = {
      requestId,
      controller,
      loadingMessageId,
    }

    const isCurrentRequest = () => activeStreamRef.current?.requestId === requestId

    const userMsg: ChatMessage = {
      id: userMessageId,
      role: 'user',
      content: query,
      timestamp: getTimeCode(),
    }

    setChatHistory((prev) => [...prev, userMsg])
    setInput('')
    setIsProcessing(true)
    scrollToUserMessage.current = true // Scroll to user's message

    // Add loading message
    const thinkingStartTime = Date.now()
    const loadingMsg: ChatMessage = {
      id: loadingMessageId,
      role: 'strategist',
      content: 'Initiating secure analysis pipeline…',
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
    }
    setChatHistory((prev) => [...prev, loadingMsg])

    const updateThinkingSteps = (chunks: ThinkingTimelineEvent[]) => {
      if (!isCurrentRequest()) return

      setChatHistory((prev) =>
        prev.map((m) => {
          if (m.id !== loadingMessageId) return m
          const steps = [...(m.thinkingSteps ?? []), ...chunks]
          const trimmed =
            steps.length > MAX_THINKING_STEPS
              ? [steps[0], ...steps.slice(-(MAX_THINKING_STEPS - 1))]
              : steps
          return {
            ...m,
            thinkingSteps: trimmed,
          }
        })
      )
    }

    const { add: addThinkingStep, flush: flushThinkingSteps } = createBatchedThrottle(
      updateThinkingSteps,
      THROTTLE_INTERVAL_MS
    )

    let hasCommittedParts = false

    const updateLoadingMessage = (updater: (message: ChatMessage) => ChatMessage) => {
      if (!isCurrentRequest()) {
        return
      }

      setChatHistory((prev) =>
        prev.map((message) => {
          if (message.id !== loadingMessageId) {
            return message
          }

          return updater(message)
        })
      )
    }

    const handleFact = (fact: FactRow) => {
      updateLoadingMessage((message) => ({
        ...message,
        facts: upsertFactRows(message.facts, fact),
      }))
    }

    const handleSource = (source: SourceRow) => {
      updateLoadingMessage((message) => {
        const nextSources = [
          ...(message.sources ?? []).filter((existing) => existing.url !== source.url),
          source,
        ]
        return {
          ...message,
          sources: nextSources,
        }
      })
    }

    const handleApproval = (approval: ApprovalRequest) => {
      updateLoadingMessage((message) => {
        const nextApprovals = [
          ...(message.approvals ?? []).filter((existing) => existing.proposal_id !== approval.proposal_id),
          approval,
        ]
        return {
          ...message,
          approvals: nextApprovals,
        }
      })
    }

    const handleText = (text: string) => {
      updateLoadingMessage((message) => ({
        ...message,
        parts: appendAnalysisPart(message.parts, {
          type: 'text',
          text,
        }),
      }))
    }

    const handleRef = (factId: string) => {
      updateLoadingMessage((message) => ({
        ...message,
        parts: appendAnalysisPart(message.parts, {
          type: 'ref',
          fact_id: factId,
        }),
      }))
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
      stream_version: string
      markdown_compat?: string | null
    }) => {
      if (hasCommittedParts || !isCurrentRequest()) {
        return
      }

      hasCommittedParts = true

      const nextFacts = payload.facts ?? []

      setChatHistory((prev) =>
        prev.map((message) => {
          if (message.id !== loadingMessageId) {
            return message
          }

          const nextParts = ensureAnalysisParts(payload.parts)
          const markdownCompat =
            payload.markdown_compat ??
            deriveMarkdownFromParts(nextParts, nextFacts) ??
            message.markdownCompat ??
            message.markdown ??
            ''

          const nextSelectedFactId =
            message.selectedFactId && nextFacts.some((fact) => fact.id === message.selectedFactId)
              ? message.selectedFactId
              : null

          return {
            ...message,
            isLoading: false,
            content: markdownCompat,
            markdown: markdownCompat,
            markdownCompat,
            parts: nextParts,
            facts: nextFacts,
            sources: payload.sources ?? [],
            approvals: payload.approvals ?? [],
            usage: payload.usage ?? null,
            durationMs: payload.duration_ms ?? null,
            formulas: payload.formulas ?? {},
            formulaFactIds: payload.formula_fact_ids ?? {},
            streamVersion: payload.stream_version,
            selectedFactId: nextSelectedFactId,
            timestamp: getTimeCode(),
            ref: `REC-${Math.floor(Math.random() * 900) + 100}`,
          }
        })
      )
    }

    try {
      await streamAgentChat({
        endpoint: '/agents/analyze/sse',
        body: { query, session_id: sessionId, model: modelPreference },
        signal: controller.signal,
        onThinking: (payload) => {
          if (payload.text) {
            if (!isCurrentRequest()) return
            setChatHistory((prev) =>
              prev.map((m) =>
                m.id === loadingMessageId
                  ? { ...m, reasoningText: (m.reasoningText ?? '') + payload.text }
                  : m
              )
            )
            return
          }
          if (payload.reasoning_tokens > 0) {
            addThinkingStep({
              type: 'log' as const,
              agent: 'orchestrator' as const,
              action: `Reasoning (${payload.reasoning_tokens.toLocaleString()} tokens)`,
              timestamp: Date.now(),
              elapsed_ms: Date.now() - thinkingStartTime,
            })
          }
        },
        onToolStart: (payload) => {
          addThinkingStep({
            type: 'log' as const,
            agent: 'orchestrator' as const,
            action: `Calling ${payload.tool_name}`,
            timestamp: Date.now(),
            elapsed_ms: Date.now() - thinkingStartTime,
            metadata: { tool: payload.tool_name, call_id: payload.call_id, is_native: payload.is_native },
          })
        },
        onToolEnd: (payload) => {
          addThinkingStep({
            type: 'log' as const,
            agent: 'orchestrator' as const,
            action: `Completed ${payload.tool_name}`,
            timestamp: Date.now(),
            elapsed_ms: Date.now() - thinkingStartTime,
            metadata: {
              tool: payload.tool_name,
              call_id: payload.call_id,
              duration_ms: payload.duration_ms,
              evidence_count: payload.evidence?.length ?? 0,
            },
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
            console.warn('[ChatPage] Stream validation failed:', error.format(), '\nRaw:', rawLine)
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
      const errorMessage = error instanceof Error ? error.message : String(error)

      // In-place transition to error state (same message, no flash)
      setChatHistory((prev) =>
        prev.map((m) => {
          if (m.id !== loadingMessageId) return m
          return {
            ...m,
            isLoading: false,
            role: 'system' as const,
            content: `Error: ${errorMessage}`,
            markdown: undefined,
            markdownCompat: undefined,
            parts: EMPTY_PARTS,
            facts: [],
            sources: [],
            approvals: [],
            usage: null,
            durationMs: null,
          }
        })
      )
    } finally {
      flushThinkingSteps()
      setChatHistory((prev) =>
        prev.map((m) => (m.id === loadingMessageId ? { ...m, sseComplete: true } : m))
      )
      if (isCurrentRequest()) {
        activeStreamRef.current = null
        setIsProcessing(false)
        // Refresh session list to show updated preview/time
        setSessionRefreshTrigger((prev) => prev + 1)
      }
    }
  }

  const handleSessionSelect = async (id: string) => {
    abortActiveStream()
    setSessionId(id)
    setStorageItem(SESSION_STORAGE_KEY, id)
    await loadSessionHistory(id)
  }

  const handleNewSession = () => {
    abortActiveStream()
    const newId = crypto.randomUUID()
    setSessionId(newId)
    setStorageItem(SESSION_STORAGE_KEY, newId)
    // Empty chat history for new session - shows centered greeting
    setChatHistory([])
  }

  const handleApprovalDecision = useCallback(
    async (messageId: number, proposalId: string, approved: boolean) => {
      const response = await customFetch<{
        proposal: {
          proposal_id: string
          status: 'approved' | 'rejected' | 'pending'
          execution_result?: Record<string, unknown> | null
        }
      }>('/agents/approve', {
        method: 'POST',
        body: {
          proposal_id: proposalId,
          approved,
        },
      })

      setChatHistory((prev) =>
        prev.map((message) => {
          if (message.id !== messageId) {
            return message
          }

          return {
            ...message,
            approvals: (message.approvals ?? []).map((approval) =>
              approval.proposal_id === proposalId
                ? {
                    ...approval,
                    status: response.proposal.status,
                    executionResult: response.proposal.execution_result ?? null,
                  }
                : approval
            ),
          }
        })
      )
    },
    []
  )

  // Detect if this is a fresh/empty session (no real conversation yet)
  const isEmptySession =
    chatHistory.length === 0 ||
    (chatHistory.length === 1 &&
      chatHistory[0].role === 'strategist' &&
      chatHistory[0].ref?.startsWith('SYS-'))

  return (
    <div className="h-screen bg-white text-zinc-900 font-sans text-[16px] font-normal tracking-[-0.01em] selection:bg-zinc-900 selection:text-white overflow-hidden flex flex-col pt-[54px]">
      {/* TRIPTYCH LAYOUT - Three independent scrolling columns */}
      <div className="flex flex-1 min-h-0">
        {/* LEFT COLUMN: Sessions - Independent scroll */}
        <aside className="w-[380px] flex-shrink-0 border-r border-zinc-100 overflow-y-auto scrollbar-hide bg-zinc-50/50">
          <ChatSessionSidebar
            currentSessionId={sessionId}
            onSessionSelect={handleSessionSelect}
            onNewSession={handleNewSession}
            refreshTrigger={sessionRefreshTrigger}
          />
        </aside>

        {/* CENTER COLUMN: Chat - Independent scroll + floating input */}
        <main className="flex-1 flex flex-col min-w-0 min-h-0 relative overflow-hidden bg-white">
          {isEmptySession ? (
            /* EMPTY SESSION: Centered greeting + input (input-centered, not title-centered) */
            <div className="flex-1 flex flex-col items-center justify-center px-8 md:px-16 pb-24">
              <div className="w-full max-w-3xl flex flex-col items-center">
                {/* Greeting */}
                <motion.div
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.6, ease: [0.23, 1, 0.32, 1] }}
                  className="mb-10 text-center"
                >
                  <h1 className="text-[32px] md:text-[40px] font-normal text-zinc-900 tracking-tight leading-[1.1] mb-3">
                    What would you like to know?
                  </h1>
                  <p className="text-[15px] text-zinc-400 font-normal">
                    Ask about your finances, market trends, or spending decisions
                  </p>
                </motion.div>

                {/* Centered Input (includes model selector) */}
                <div className="w-full max-w-3xl">
                  <ChatInput
                    input={input}
                    setInput={setInput}
                    isProcessing={isProcessing}
                    handleSend={handleSend}
                    model={modelPreference}
                    onModelChange={(v) => setModelPreference(v as 'fast' | 'reasoning')}
                  />
                </div>
              </div>
            </div>
          ) : (
            /* ACTIVE SESSION: Normal chat layout */
            <>
              {/* Top GradualBlur overlay */}
              <GradualBlur
                position="top"
                height="4rem"
                exponential={true}
                strength={0}
                divCount={4}
                opacity={0.8}
                zIndex={10}
                className="pointer-events-none"
              />

              {/* Scrollable transcript area */}
              <div
                ref={scrollContainerRef}
                onScroll={handleScroll}
                className="absolute inset-0 overflow-y-auto scrollbar-hide"
              >
                <div className="max-w-6xl mx-auto px-8 md:px-16 pt-12 pb-48">
                  {/* Messages - top to bottom */}
                  <div className="space-y-16 md:space-y-24">
                    <AnimatePresence initial={false}>
                      {chatHistory.map((msg, index) => (
                        <motion.div
                          key={msg.id}
                          initial={{ opacity: 0, y: 20 }}
                          animate={{ opacity: 1, y: 0 }}
                          transition={{
                            duration: 0.5,
                            ease: [0.23, 1, 0.32, 1],
                            delay: index === chatHistory.length - 1 ? 0 : 0.1,
                          }}
                        >
                          {msg.role === 'strategist' ? (
                            <StructuredStrategistRow msg={msg} onFactSelect={handleFactSelect} />
                          ) : (
                            <TranscriptRow
                              msg={msg}
                              onApprovalDecision={handleApprovalDecision}
                            />
                          )}
                        </motion.div>
                      ))}
                    </AnimatePresence>
                  </div>

                  <div ref={messagesEndRef} />
                </div>
              </div>

              {/* FLOATING INPUT - Absolute positioned with gradient fade */}
              <div className="absolute bottom-0 left-0 right-0 z-20 pointer-events-none px-8 md:px-16 pb-10 pt-32 bg-gradient-to-t from-white via-white/95 to-transparent flex justify-center">
                <div className="w-full max-w-3xl">
                  <ChatInput
                    input={input}
                    setInput={setInput}
                    isProcessing={isProcessing}
                    handleSend={handleSend}
                    model={modelPreference}
                    onModelChange={(v) => setModelPreference(v as 'fast' | 'reasoning')}
                    dropUp
                  />
                </div>
              </div>
            </>
          )}
        </main>

        {/* RIGHT COLUMN: Wealth Sidebar - Independent scroll */}
        <aside className="w-[380px] hidden xl:flex flex-col flex-shrink-0 border-l border-zinc-100 bg-white min-h-0">
          <div className="flex-1 overflow-y-auto scrollbar-hide">
            <WealthSidebar quantMetrics={quantMetrics} />
          </div>
        </aside>
      </div>
    </div>
  )
}
