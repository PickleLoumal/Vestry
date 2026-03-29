import type {
  AnalysisPart,
  FactRow,
  SourceRow,
  UsageSummary,
} from '@/shared/api/streaming'
import type { ApprovalRequest, ChatMessage, ThinkingTimelineEvent } from './types'

/** Maximum thinking steps to retain (prevents memory issues in long conversations) */
export const MAX_THINKING_STEPS = 200

/** Throttle interval for UI updates during streaming (milliseconds) */
export const THROTTLE_INTERVAL_MS = 50

/** Persist last active session between refreshes */
export const SESSION_STORAGE_KEY = 'vestry_active_session'
export const MODEL_STORAGE_KEY = 'vestry_model'

export interface SessionHistoryItem {
  id: string
  query: string
  created_at: string
  thinking_steps?: unknown
  thinking_start_ms?: number
  response_summary?: string | null
  reasoning_text?: string | null
  source_urls?: string[] | null
  sources?: SourceRow[] | null
  approvals?: unknown
  usage?: UsageSummary | null
  duration_ms?: number | null
  references?: ChatMessage['references'] | null
  formulas?: ChatMessage['formulas'] | null
  parts?: unknown
  facts?: FactRow[] | null
  formula_fact_ids?: ChatMessage['formulaFactIds'] | null
}

export const isAbortError = (error: unknown): boolean => {
  if (error instanceof DOMException) {
    return error.name === 'AbortError'
  }
  return error instanceof Error && error.name === 'AbortError'
}

export const getStorageItem = (key: string): string | null => {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

export const setStorageItem = (key: string, value: string): void => {
  try {
    localStorage.setItem(key, value)
  } catch {
    // Ignore storage errors (private mode, disabled storage).
  }
}

/** Max fact rows to mirror into each completed-tool row for the thinking panel */
const TOOL_RESULT_PREVIEW_LIMIT = 28

export function indicatorValuesFromToolEvidence(
  evidence: unknown,
): Array<{ indicator: string; value: string; group: string | null }> {
  if (!Array.isArray(evidence)) {
    return []
  }
  return evidence
    .filter((e): e is Record<string, unknown> => Boolean(e) && typeof e === 'object' && !Array.isArray(e))
    .filter((e) => typeof e.label === 'string' && typeof e.display_value === 'string')
    .sort((a, b) => {
      const da = typeof a.display_order === 'number' ? a.display_order : 10_000
      const db = typeof b.display_order === 'number' ? b.display_order : 10_000
      return da - db
    })
    .slice(0, TOOL_RESULT_PREVIEW_LIMIT)
    .map((e) => {
      const g = e.group
      const group = typeof g === 'string' && g.trim() ? g.trim() : null
      return { indicator: e.label as string, value: e.display_value as string, group }
    })
}

export function metadataForToolEnd(raw: Record<string, unknown>): Record<string, unknown> {
  const toolName = raw.tool_name
  if (typeof toolName !== 'string') {
    return {}
  }
  const evidence = raw.evidence
  const indicators = indicatorValuesFromToolEvidence(evidence)
  const meta: Record<string, unknown> = {
    tool: toolName,
    call_id: raw.call_id,
    duration_ms: raw.duration_ms,
    evidence_count: Array.isArray(evidence) ? evidence.length : 0,
  }
  if (typeof raw.summary === 'string' && raw.summary.trim()) {
    meta.summary = raw.summary.trim()
  }
  if (indicators.length > 0) {
    meta.indicator_values = indicators
  }
  return meta
}

export const normalizeThinkingTimeline = (value: unknown): ThinkingTimelineEvent[] => {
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

    if (raw.type === 'reasoning_delta' && typeof raw.text === 'string') {
      return [
        {
          type: 'reasoning_delta' as const,
          text: raw.text,
          timestamp: ts ?? 0,
          elapsed_ms: typeof raw.elapsed_ms === 'number' ? raw.elapsed_ms : 0,
        },
      ]
    }

    if (raw.type === 'thinking' && typeof raw.reasoning_tokens === 'number') {
      return []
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
        metadata: metadataForToolEnd(raw),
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

export const normalizeStoredApprovals = (value: unknown): ApprovalRequest[] => {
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

/**
 * Creates a throttled function that BATCHES all calls during the interval.
 * Unlike a normal throttle that only keeps the last call, this accumulates
 * all items and flushes them together - critical for streaming data.
 */
export function createBatchedThrottle<T>(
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
      flushBatch()
    } else if (!timeoutId) {
      timeoutId = setTimeout(flushBatch, interval - timeSinceLastExecution)
    }
  }

  return { add, flush: flushBatch }
}

export const EMPTY_PARTS: AnalysisPart[] = []

const cloneAnalysisPart = (part: AnalysisPart): AnalysisPart =>
  part.type === 'text'
    ? { type: 'text', text: part.text }
    : { type: 'ref', fact_id: part.fact_id }

const formatSessionTimestamp = (createdAt: string): string =>
  new Date(createdAt).toLocaleTimeString('en-US', {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })

export const normalizeStoredAnalysisParts = (value: unknown): AnalysisPart[] => {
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

export const hasAnalysisParts = (
  parts: AnalysisPart[] | null | undefined
): parts is AnalysisPart[] => Array.isArray(parts) && parts.length > 0

export const ensureAnalysisParts = (parts: AnalysisPart[] | null | undefined): AnalysisPart[] =>
  normalizeStoredAnalysisParts(parts).map(cloneAnalysisPart)

export const appendThinkingSteps = (
  existing: ThinkingTimelineEvent[] | null | undefined,
  next: ThinkingTimelineEvent[] | null | undefined,
  limit = MAX_THINKING_STEPS,
): ThinkingTimelineEvent[] => {
  if (limit <= 0) {
    return []
  }

  const combined = [...(existing ?? []), ...(next ?? [])]
  if (combined.length <= limit) {
    return combined
  }

  if (limit === 1) {
    return [combined[combined.length - 1]]
  }

  return [combined[0], ...combined.slice(-(limit - 1))]
}

export const upsertFactRows = (existing: FactRow[] | undefined, nextFact: FactRow): FactRow[] => {
  const current = existing ?? []
  const nextIndex = current.findIndex((fact) => fact.id === nextFact.id)

  if (nextIndex < 0) {
    return [...current, nextFact]
  }

  return current.map((fact, index) => (index === nextIndex ? nextFact : fact))
}

export const upsertSourceRows = (
  existing: SourceRow[] | undefined,
  nextSource: SourceRow,
): SourceRow[] => {
  const current = existing ?? []
  const nextIndex = current.findIndex((source) => source.url === nextSource.url)

  if (nextIndex < 0) {
    return [...current, nextSource]
  }

  return current.map((source, index) => (index === nextIndex ? nextSource : source))
}

export const upsertApprovalRequests = (
  existing: ApprovalRequest[] | undefined,
  nextApproval: ApprovalRequest,
): ApprovalRequest[] => {
  const current = existing ?? []
  const nextIndex = current.findIndex((approval) => approval.proposal_id === nextApproval.proposal_id)

  if (nextIndex < 0) {
    return [...current, nextApproval]
  }

  return current.map((approval, index) => (index === nextIndex ? nextApproval : approval))
}

export const appendAnalysisPart = (
  parts: AnalysisPart[] | null | undefined,
  part: AnalysisPart
): AnalysisPart[] => [...ensureAnalysisParts(parts), cloneAnalysisPart(part)]

export const deriveMarkdownFromParts = (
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

export const formatReasoningTokenSummary = (usage: UsageSummary | null | undefined): string | undefined => {
  const reasoningTokens = usage?.reasoning_tokens ?? 0
  if (reasoningTokens <= 0) {
    return undefined
  }
  return `Used ${reasoningTokens.toLocaleString()} reasoning tokens.`
}

export const deriveSourceUrlsFromFacts = (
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

export const buildChatHistoryFromHistory = (
  history: SessionHistoryItem[],
  startingMessageId = Date.now(),
): ChatMessage[] => {
  const messages: ChatMessage[] = []
  let msgId = startingMessageId

  for (const item of history) {
    const timestamp = formatSessionTimestamp(item.created_at)
    const thinkingSteps = normalizeThinkingTimeline(item.thinking_steps)
    const hasThinkingSteps = thinkingSteps.length > 0
    const thinkingStartTime =
      typeof item.thinking_start_ms === 'number'
        ? item.thinking_start_ms
        : (thinkingSteps[0]?.timestamp ?? new Date(item.created_at).getTime())

    messages.push({
      id: msgId++,
      role: 'user',
      content: item.query,
      timestamp,
    })

    const sourceUrls = Array.isArray(item.source_urls) ? item.source_urls : []
    const sources = Array.isArray(item.sources) ? item.sources : []
    const approvals = normalizeStoredApprovals(item.approvals)
    const references = Array.isArray(item.references) ? item.references : []
    const formulas = item.formulas ?? {}
    const parts = normalizeStoredAnalysisParts(item.parts)
    const facts = Array.isArray(item.facts) ? item.facts : []
    const formulaFactIds = item.formula_fact_ids ?? {}
    const content =
      deriveMarkdownFromParts(parts, facts) ||
      item.response_summary ||
      'Analysis complete.'

    messages.push({
      id: msgId++,
      role: 'strategist',
      content,
      sourceUrls,
      sources,
      approvals,
      usage: item.usage ?? null,
      durationMs: item.duration_ms ?? null,
      formulas,
      parts,
      facts,
      formulaFactIds,
      selectedFactId: null,
      references,
      timestamp,
      ref: `HIST-${item.id.slice(0, 4).toUpperCase()}`,
      thinkingSteps: hasThinkingSteps ? thinkingSteps : undefined,
      thinkingStartTime: hasThinkingSteps ? thinkingStartTime : undefined,
      reasoningText: typeof item.reasoning_text === 'string' ? item.reasoning_text : undefined,
    })
  }

  return messages
}
