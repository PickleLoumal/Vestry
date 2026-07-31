import {
  type AnswerDocument,
  type AttributionGraphSnapshot,
  parseAttributedAnswer,
} from '@/shared/api/attribution'
import {
  type PostHocVerificationRecord,
  parsePostHocVerificationRecord,
} from '@/shared/api/posthocVerification'
import type { ReasoningDeltaEvent } from '@/shared/api/sse'
import {
  type ArtifactPayload,
  type LogChunk,
  type ProposalGroupPayload,
  type RunCompletedEvent,
  type RuntimeStreamEvent,
  type ToolPermissionRequestEvent,
  type ToolPermissionResolvedEvent,
  type ToolResultEvent,
  type UsageSummary,
  normalizeToolDisplay,
  parseProposalGroupFromToolOutput,
  parseProposalGroupPayload,
} from '@/shared/api/streaming'
import { getActiveProfileTimezone } from '@/shared/profileTimezone'
import type { ChatMention } from './mentions/types'
import type { ProposalGroupView } from './proposals/types'
import type {
  ChatMessage,
  ReasoningDeltaEvent as InternalReasoningDeltaEvent,
  RunTimelineItem,
  ThinkingTimelineEvent,
  ToolPermissionState,
} from './types'
import { getTimeCode } from './utils'

/** Maximum thinking steps to retain (prevents memory issues in long conversations) */
export const MAX_THINKING_STEPS = 200

/** Throttle interval for UI updates during streaming (milliseconds) */
export const THROTTLE_INTERVAL_MS = 50

/** Persist last active session between refreshes */
export const SESSION_STORAGE_KEY = 'vestry_active_session'
export const MODEL_STORAGE_KEY = 'vestry_model'

export const scopedChatStorageKey = (baseKey: string, userId: string | null | undefined): string =>
  userId ? `${baseKey}:${userId}` : baseKey

export interface SessionHistoryItem {
  id: string
  query: string
  created_at: string
  interaction_kind?: string | null
  interaction_metadata?: Record<string, unknown> | null
  success?: boolean | null
  thinking_steps?: unknown
  thinking_start_ms?: number
  markdown?: string | null
  response_summary?: string | null
  reasoning_text?: string | null
  artifacts?: ArtifactPayload[] | null
  proposal_groups?: unknown
  tool_permissions?: unknown
  usage?: UsageSummary | null
  duration_ms?: number | null
  document?: AnswerDocument | null
  attribution?: AttributionGraphSnapshot | null
  posthoc_verification?: unknown
  feedback_vote?: 1 | -1 | null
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

const humanizeRuntimeLabel = (value: string): string =>
  value.replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim()

const isNonEmptyString = (value: unknown): value is string =>
  typeof value === 'string' && value.trim().length > 0

const isPlainRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)

const runtimeDisplayLabel = (display: unknown, fallback: string): string =>
  normalizeToolDisplay(display)?.label ?? fallback

/**
 * Tool failures may be replayed from sessions created before backend error
 * projection was hardened. Never render their free-form summary/label: it can
 * contain provider arguments, validation internals, or implementation details.
 */
export const safeRuntimeToolResultDisplay = (event: ToolResultEvent) => {
  const display = normalizeToolDisplay(event.display)
  if (!display || event.status !== 'error') {
    return display
  }
  const userFacingName = isNonEmptyString(display.user_facing_name)
    ? display.user_facing_name.trim()
    : humanizeRuntimeLabel(event.tool_name)
  return {
    ...display,
    state: 'error' as const,
    label: `Failed ${userFacingName}`,
  }
}

const stringFromUnknownRecord = (
  record: Record<string, unknown> | null | undefined,
  key: string
): string | null => {
  const value = record?.[key]
  return isNonEmptyString(value) ? value.trim() : null
}

const rememberToolSavedSummary = (
  toolName: string,
  output: Record<string, unknown> | null
): string | null => {
  if (toolName !== 'remember' || output?.ok !== true) {
    return null
  }
  const title = stringFromUnknownRecord(output, 'title')
  return title ? `Saved ${title}` : null
}

const USER_HIDDEN_SKILL_IDS = new Set(['fact-citation'])

const isUserHiddenSkillId = (skillId: string): boolean => USER_HIDDEN_SKILL_IDS.has(skillId.trim())

const positiveNumberFromUnknown = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : null

const durationMsFromRunCompletedHistory = (thinkingSteps: unknown): number | null => {
  if (!Array.isArray(thinkingSteps)) {
    return null
  }

  for (let index = thinkingSteps.length - 1; index >= 0; index -= 1) {
    const raw = thinkingSteps[index]
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
      continue
    }
    const record = raw as Record<string, unknown>
    if (record.event !== 'run_completed') {
      continue
    }
    const output = record.output
    if (!output || typeof output !== 'object' || Array.isArray(output)) {
      continue
    }
    const durationMs = positiveNumberFromUnknown((output as Record<string, unknown>).duration_ms)
    if (durationMs !== null) {
      return durationMs
    }
  }

  return null
}

const withAttributedSourceMetadata = (
  metadata: Record<string, unknown>,
  sources: Array<{ url: string; title?: string | null; source_type?: string | null }>
): Record<string, unknown> => {
  if (sources.length === 0) {
    return metadata
  }

  return {
    ...metadata,
    source_uris: sources.map((source) => source.url),
    sources: sources.map((source) => source.title ?? source.url),
    source_count: sources.length,
  }
}

export const metadataForRuntimeToolResult = (event: ToolResultEvent): Record<string, unknown> => {
  const display = safeRuntimeToolResultDisplay(event)
  const output = isPlainRecord(event.output) ? event.output : null
  const rememberSummary = rememberToolSavedSummary(event.tool_name, output)
  const meta: Record<string, unknown> = {
    tool: event.tool_name,
    call_id: event.call_id,
    duration_ms: event.duration_ms,
    status: event.status,
  }
  if (event.item_id != null) meta.item_id = event.item_id
  if (event.output_index != null) meta.output_index = event.output_index
  if (event.provider_turn != null) meta.provider_turn = event.provider_turn

  if (event.status !== 'error' && isNonEmptyString(event.summary)) {
    meta.summary = event.summary.trim()
  }
  if (event.status === 'error') {
    const errorCode =
      stringFromUnknownRecord(output, 'error_code') ?? stringFromUnknownRecord(output, 'error_type')
    if (errorCode) {
      meta.error_code = errorCode
    }
  }
  if (rememberSummary) {
    meta.summary = rememberSummary
  }

  if (display) {
    meta.display = rememberSummary ? { ...display, label: rememberSummary } : display
  }

  if (event.tool_name === 'bookkeeping_suggest_defaults' && output) {
    if (typeof output.confidence === 'string' && output.confidence.trim()) {
      meta.bookkeeping_confidence = output.confidence.trim()
    }
    if (typeof output.match_count === 'number') {
      meta.bookkeeping_match_count = output.match_count
    }
    if (typeof output.overall_score === 'number') {
      meta.bookkeeping_overall_score = output.overall_score
    }
    if (typeof output.top_account_score === 'number') {
      meta.bookkeeping_top_account_score = output.top_account_score
    }
    if (typeof output.top_category_score === 'number') {
      meta.bookkeeping_top_category_score = output.top_category_score
    }
    if (typeof output.top_account_confidence === 'string' && output.top_account_confidence.trim()) {
      meta.bookkeeping_account_confidence = output.top_account_confidence.trim()
    }
    if (
      typeof output.top_category_confidence === 'string' &&
      output.top_category_confidence.trim()
    ) {
      meta.bookkeeping_category_confidence = output.top_category_confidence.trim()
    }
    if (typeof output.match_strategy === 'string' && output.match_strategy.trim()) {
      meta.bookkeeping_match_strategy = output.match_strategy.trim()
    }
    if (typeof output.candidate_source === 'string' && output.candidate_source.trim()) {
      meta.bookkeeping_candidate_source = output.candidate_source.trim()
    }
    if (Array.isArray(output.matched_terms)) {
      meta.bookkeeping_matched_terms = output.matched_terms
    }
    if (Array.isArray(output.recent_matches)) {
      meta.bookkeeping_recent_matches = output.recent_matches
    }
    if (Array.isArray(output.top_accounts)) {
      meta.bookkeeping_top_accounts = output.top_accounts
    }
    if (Array.isArray(output.top_categories)) {
      meta.bookkeeping_top_categories = output.top_categories
    }
  }

  return meta
}

export const toolPermissionFromRuntimeRequest = (
  event: ToolPermissionRequestEvent
): ToolPermissionState => ({
  callId: event.call_id,
  toolName: event.tool_name,
  arguments: event.arguments ?? {},
  decision: 'ask',
  status: 'pending',
  reason: event.reason ?? null,
  matchedRule: event.matched_rule ?? null,
  ...(event.item_id != null ? { itemId: event.item_id } : {}),
  ...(event.output_index != null ? { outputIndex: event.output_index } : {}),
  ...(event.provider_turn != null ? { providerTurn: event.provider_turn } : {}),
})

export const toolPermissionFromRuntimeResolved = (
  event: ToolPermissionResolvedEvent
): ToolPermissionState => ({
  callId: event.call_id,
  toolName: event.tool_name,
  arguments: {},
  decision: event.decision,
  status:
    event.decision === 'ask'
      ? 'pending'
      : event.decision === 'deny'
        ? 'denied'
        : event.decision === 'passthrough'
          ? 'passthrough'
          : 'allowed',
  reason: event.reason ?? null,
  matchedRule: event.matched_rule ?? null,
  ...(event.item_id != null ? { itemId: event.item_id } : {}),
  ...(event.output_index != null ? { outputIndex: event.output_index } : {}),
  ...(event.provider_turn != null ? { providerTurn: event.provider_turn } : {}),
})

const metadataForToolPermissionRequest = (
  event: ToolPermissionRequestEvent
): Record<string, unknown> => {
  const display = normalizeToolDisplay(event.display)
  return {
    tool: event.tool_name,
    call_id: event.call_id,
    arguments: event.arguments,
    permission_status: 'pending',
    ...(event.item_id != null ? { item_id: event.item_id } : {}),
    ...(event.output_index != null ? { output_index: event.output_index } : {}),
    ...(event.provider_turn != null ? { provider_turn: event.provider_turn } : {}),
    ...(isNonEmptyString(event.reason) ? { reason: event.reason.trim() } : {}),
    ...(isNonEmptyString(event.matched_rule) ? { matched_rule: event.matched_rule.trim() } : {}),
    ...(display ? { display } : {}),
  }
}

const askUserQuestionRequestMetadata = (
  event: ToolPermissionRequestEvent
): Record<string, unknown> => {
  const metadata = metadataForToolPermissionRequest(event)
  const { display: Display, ...rest } = metadata
  return rest
}

const metadataForToolPermissionResolved = (
  event: ToolPermissionResolvedEvent
): Record<string, unknown> => {
  const display = normalizeToolDisplay(event.display)
  return {
    tool: event.tool_name,
    call_id: event.call_id,
    permission_decision: event.decision,
    ...(event.item_id != null ? { item_id: event.item_id } : {}),
    ...(event.output_index != null ? { output_index: event.output_index } : {}),
    ...(event.provider_turn != null ? { provider_turn: event.provider_turn } : {}),
    permission_status:
      event.decision === 'ask'
        ? 'pending'
        : event.decision === 'deny'
          ? 'denied'
          : event.decision === 'passthrough'
            ? 'passthrough'
            : 'allowed',
    ...(isNonEmptyString(event.reason) ? { reason: event.reason.trim() } : {}),
    ...(isNonEmptyString(event.matched_rule) ? { matched_rule: event.matched_rule.trim() } : {}),
    ...(display ? { display } : {}),
  }
}

const metadataForRunCompleted = (event: RunCompletedEvent): Record<string, unknown> => {
  const graph = event.output.attribution
  const meta: Record<string, unknown> = {}

  if (event.output.duration_ms != null) {
    meta.duration_ms = event.output.duration_ms
  }
  if (event.output.usage) {
    meta.usage = event.output.usage
  }
  if (event.output.provider_model) {
    meta.provider_model = event.output.provider_model
  }
  if (graph.evidence.length > 0) {
    meta.evidence_count = graph.evidence.length
  }
  if (graph.claims.length > 0) meta.claim_count = graph.claims.length

  return withAttributedSourceMetadata(
    meta,
    graph.sources.flatMap((source) =>
      source.uri ? [{ url: source.uri, title: source.title, source_type: source.source_kind }] : []
    )
  )
}

type RuntimeThinkingContext = {
  timestamp?: number
  elapsedMs?: number
}

const buildRuntimeLog = (
  action: string,
  agent: LogChunk['agent'],
  context: RuntimeThinkingContext,
  metadata?: Record<string, unknown>
): ThinkingTimelineEvent => ({
  type: 'log',
  agent,
  action,
  timestamp: context.timestamp,
  elapsed_ms: context.elapsedMs,
  ...(metadata && Object.keys(metadata).length > 0 ? { metadata } : {}),
})

export const runtimeEventToThinkingTimeline = (
  event: RuntimeStreamEvent,
  context: RuntimeThinkingContext = {}
): ThinkingTimelineEvent[] => {
  switch (event.event) {
    case 'run_started':
      return [
        buildRuntimeLog('Starting analysis pipeline', 'orchestrator', context, {
          thread_id: event.thread_id,
          ...(event.metadata && Object.keys(event.metadata).length > 0
            ? { metadata: event.metadata }
            : {}),
        }),
      ]

    case 'work_activity':
      return []

    case 'retrieval': {
      // Skill discovery (Layer 3) surfaces as a "Matched N skills" step — the
      // classifier's recommendations, not actual loads. Real loads render as
      // separate `Skill` tool rows ("Learned ..."). RAG prefetch stays
      // suppressed (noisy; context is still injected silently).
      if (event.source === 'skill') {
        const skillIds = (Array.isArray(event.items) ? event.items : [])
          .map((item) => item.provenance?.title)
          .filter((title): title is string => typeof title === 'string')
          .filter((skillId) => !isUserHiddenSkillId(skillId))
        const count = skillIds.length
        if (count <= 0) {
          return []
        }
        return [
          buildRuntimeLog(
            `Matched ${count} ${count === 1 ? 'skill' : 'skills'}`,
            'orchestrator',
            context,
            {
              source: 'skill',
              skills: skillIds,
            }
          ),
        ]
      }
      return []
    }

    case 'tool_call': {
      const display = normalizeToolDisplay(event.display)
      return [
        buildRuntimeLog(display?.label ?? `Calling ${event.tool_name}`, 'orchestrator', context, {
          tool: event.tool_name,
          call_id: event.call_id,
          arguments: event.arguments,
          ...(event.item_id != null ? { item_id: event.item_id } : {}),
          ...(event.output_index != null ? { output_index: event.output_index } : {}),
          ...(event.provider_turn != null ? { provider_turn: event.provider_turn } : {}),
          ...(display ? { display } : {}),
        }),
      ]
    }

    case 'tool_permission_request':
      if (event.tool_name === 'ask_user_question') {
        return [
          buildRuntimeLog(
            'Asking question',
            'orchestrator',
            context,
            askUserQuestionRequestMetadata(event)
          ),
        ]
      }
      return [
        buildRuntimeLog(
          runtimeDisplayLabel(event.display, `Permission required for ${event.tool_name}`),
          'orchestrator',
          context,
          metadataForToolPermissionRequest(event)
        ),
      ]

    case 'tool_permission_resolved':
      if (event.tool_name === 'ask_user_question') {
        return []
      }
      return [
        buildRuntimeLog(
          runtimeDisplayLabel(
            event.display,
            event.decision === 'ask'
              ? `Permission required for ${event.tool_name}`
              : event.decision === 'deny'
                ? `Permission denied for ${event.tool_name}`
                : event.decision === 'passthrough'
                  ? `Permission bypassed for ${event.tool_name}`
                  : `Permission allowed for ${event.tool_name}`
          ),
          'orchestrator',
          context,
          metadataForToolPermissionResolved(event)
        ),
      ]

    case 'tool_result': {
      const display = safeRuntimeToolResultDisplay(event)
      return [
        buildRuntimeLog(
          runtimeDisplayLabel(
            display,
            event.status === 'error' ? `Failed ${event.tool_name}` : `Completed ${event.tool_name}`
          ),
          'orchestrator',
          context,
          metadataForRuntimeToolResult(event)
        ),
      ]
    }

    case 'verification': {
      const evidenceCount = event.checked_mention_count
      const citationCount = event.checked_citation_group_count ?? 0
      const checkedSummary =
        evidenceCount > 0
          ? `${evidenceCount} evidence ${evidenceCount === 1 ? 'reference' : 'references'}${
              citationCount > 0
                ? ` across ${citationCount} citation ${citationCount === 1 ? 'group' : 'groups'}`
                : ''
            }`
          : null
      return [
        buildRuntimeLog(
          event.status === 'passed'
            ? checkedSummary
              ? `Verified ${checkedSummary}`
              : 'Verification passed'
            : event.status === 'failed'
              ? checkedSummary
                ? `Verification failed after checking ${checkedSummary}`
                : 'Verification failed'
              : checkedSummary
                ? `Verification flagged after checking ${checkedSummary}`
                : 'Verification flagged',
          'guardian',
          context,
          {
            verifier: event.verifier,
            status: event.status,
            summary: event.summary,
            graph_hash: event.graph_hash,
            issue_count: event.issues.length,
            checked_claim_count: event.checked_claim_count,
            checked_mention_count: event.checked_mention_count,
            checked_formula_count: event.checked_formula_count,
            checked_citation_group_count: citationCount,
          }
        ),
      ]
    }

    case 'artifact':
      return [
        buildRuntimeLog(
          `Generated ${event.artifact.title ?? humanizeRuntimeLabel(event.artifact.kind)} artifact`,
          'strategist',
          context,
          {
            artifact_id: event.artifact.artifact_id,
            kind: event.artifact.kind,
            mime_type: event.artifact.mime_type,
            source_ids: event.artifact.source_ids,
          }
        ),
      ]

    case 'run_completed':
      return [
        buildRuntimeLog('Response ready', 'strategist', context, metadataForRunCompleted(event)),
      ]

    case 'run_failed':
      return [
        buildRuntimeLog('Runtime failed', 'strategist', context, {
          code: event.error.code,
          message: event.error.message,
          retryable: event.error.retryable,
        }),
      ]

    case 'reasoning_window_started':
      return []

    case 'reasoning_delta':
      return []

    case 'reasoning_window_completed':
      return []

    case 'assistant_message_started':
      return []

    case 'assistant_message_delta':
      return []

    case 'assistant_message':
      return []

    case 'answer_document':
      return []
  }

  return []
}

/**
 * Maps a wire `reasoning_delta` SSE event to the internal `ReasoningDeltaEvent` timeline shape.
 * The ordered run-timeline projector renders raw reasoning; this helper keeps
 * the older aggregate thinking timeline shape available to history utilities.
 */
export const reasoningDeltaToTimelineEvent = (
  event: ReasoningDeltaEvent,
  context: { timestamp?: number; elapsedMs?: number } = {}
): InternalReasoningDeltaEvent => {
  const wire = (event as { elapsed_ms?: number | null }).elapsed_ms
  const fromServer =
    typeof wire === 'number' && Number.isFinite(wire) && wire >= 0 ? wire : undefined
  return {
    type: 'reasoning_delta',
    text: event.delta,
    timestamp: context.timestamp ?? 0,
    elapsed_ms: fromServer !== undefined ? fromServer : (context.elapsedMs ?? 0),
  }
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
    const elapsedMs = typeof raw.elapsed_ms === 'number' ? raw.elapsed_ms : undefined

    if (raw.type === 'log') {
      return [raw as unknown as ThinkingTimelineEvent]
    }

    if (raw.type === 'reasoning_delta' && typeof raw.text === 'string') {
      return []
    }

    if (typeof raw.event === 'string') {
      return runtimeEventToThinkingTimeline(raw as RuntimeStreamEvent, {
        timestamp: ts,
        elapsedMs,
      })
    }

    if (raw.type === 'thinking' && typeof raw.reasoning_tokens === 'number') {
      return []
    }

    return []
  })
}

function proposalGroupPayloadToView(g: ProposalGroupPayload): ProposalGroupView {
  return {
    group_id: g.group_id,
    kind: g.kind,
    status: g.status,
    title: g.title,
    summary: g.summary,
    version: g.version,
    created_at: g.created_at,
    approved_at: g.approved_at ?? null,
    executed_at: g.executed_at ?? null,
    expires_at: g.expires_at ?? null,
    items: g.items.map((it) => ({
      item_id: it.item_id,
      display_order: it.display_order,
      action_type: it.action_type,
      status: it.status,
      execution_result:
        it.execution_result && typeof it.execution_result === 'object' ? it.execution_result : null,
      legacy_proposal_id:
        typeof it.legacy_proposal_id === 'string' && it.legacy_proposal_id
          ? it.legacy_proposal_id
          : null,
      current_revision: {
        revision_id: it.current_revision.revision_id,
        supersedes_revision_id: it.current_revision.supersedes_revision_id ?? null,
        summary: it.current_revision.summary,
        details: { ...it.current_revision.details },
        impact_snapshot: { ...it.current_revision.impact_snapshot },
        payload: { ...it.current_revision.payload },
        status: it.current_revision.status,
        created_at: it.current_revision.created_at,
      },
    })),
  }
}

export function proposalGroupFromToolOutput(
  toolName: string,
  output: unknown
): ProposalGroupView | null {
  if (!toolName.startsWith('propose_')) {
    return null
  }
  const parsed = parseProposalGroupFromToolOutput(output)
  if (!parsed) {
    return null
  }
  return proposalGroupPayloadToView(parsed)
}

export function upsertProposalGroups(
  groups: ProposalGroupView[],
  next: ProposalGroupView
): ProposalGroupView[] {
  const idx = groups.findIndex((x) => x.group_id === next.group_id)
  if (idx === -1) {
    return [...groups, next]
  }
  const copy = [...groups]
  copy[idx] = next
  return copy
}

export function normalizeStoredProposalGroups(value: unknown): ProposalGroupView[] {
  if (!Array.isArray(value)) {
    return []
  }
  return value.flatMap((entry) => {
    const parsed = parseProposalGroupPayload(entry)
    if (parsed) {
      return [proposalGroupPayloadToView(parsed)]
    }
    const g = proposalGroupFromToolOutput('propose_transaction', {
      proposal_group: entry,
      summary: '',
    })
    return g ? [g] : []
  })
}

export const normalizeStoredToolPermissions = (value: unknown): ToolPermissionState[] => {
  if (!Array.isArray(value)) {
    return []
  }

  return value.flatMap((entry) => {
    if (!entry || typeof entry !== 'object') {
      return []
    }

    const candidate = entry as Record<string, unknown>
    const callId =
      typeof candidate.call_id === 'string'
        ? candidate.call_id
        : typeof candidate.callId === 'string'
          ? candidate.callId
          : null
    const toolName =
      typeof candidate.tool_name === 'string'
        ? candidate.tool_name
        : typeof candidate.toolName === 'string'
          ? candidate.toolName
          : null
    const decision =
      candidate.decision === 'ask' ||
      candidate.decision === 'allow' ||
      candidate.decision === 'deny' ||
      candidate.decision === 'passthrough'
        ? candidate.decision
        : null

    if (!callId || !toolName || !decision) {
      return []
    }

    const rawArguments = candidate.arguments
    const argumentsValue =
      rawArguments && typeof rawArguments === 'object' && !Array.isArray(rawArguments)
        ? (rawArguments as Record<string, unknown>)
        : {}
    const status =
      candidate.status === 'pending' ||
      candidate.status === 'allowed' ||
      candidate.status === 'denied' ||
      candidate.status === 'passthrough'
        ? candidate.status
        : decision === 'ask'
          ? 'pending'
          : decision === 'deny'
            ? 'denied'
            : decision === 'passthrough'
              ? 'passthrough'
              : 'allowed'

    return [
      {
        callId,
        toolName,
        arguments: argumentsValue,
        decision,
        status,
        reason: typeof candidate.reason === 'string' ? candidate.reason : null,
        matchedRule:
          typeof candidate.matched_rule === 'string'
            ? candidate.matched_rule
            : typeof candidate.matchedRule === 'string'
              ? candidate.matchedRule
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

const formatSessionTimestamp = (createdAt: string): string =>
  new Date(createdAt).toLocaleTimeString('en-US', {
    timeZone: getActiveProfileTimezone(),
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })

const failedHistoryContent = (item: SessionHistoryItem): string => {
  const markdown = isNonEmptyString(item.markdown) ? item.markdown.trim() : null
  if (markdown?.startsWith('## Run failed')) {
    const detail = markdown.replace(/^## Run failed\s*/, '').trim()
    return detail ? `Error: ${detail}` : 'Error: Analysis failed.'
  }

  const summary = isNonEmptyString(item.response_summary) ? item.response_summary.trim() : null
  if (summary) {
    return summary.startsWith('Error:') ? summary : `Error: ${summary}`
  }

  return 'Error: Analysis failed.'
}

/** True when this history row is a tool-permission continuation (persisted or legacy shape). */
export const isToolPermissionHistoryRow = (item: SessionHistoryItem): boolean => {
  if (item.interaction_kind === 'tool_permission_decision') {
    return true
  }
  const metadata = item.interaction_metadata
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) {
    return false
  }
  const callId = metadata.call_id
  const toolName = metadata.tool_name
  if (
    typeof callId !== 'string' ||
    !callId.trim() ||
    typeof toolName !== 'string' ||
    !toolName.trim()
  ) {
    return false
  }
  const decision = metadata.decision
  const approved = metadata.approved
  return decision === 'allow' || decision === 'deny' || approved === true || approved === false
}

const toolPermissionHistoryContent = (item: SessionHistoryItem): string | null => {
  if (!isToolPermissionHistoryRow(item)) {
    return null
  }

  const metadata = item.interaction_metadata
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) {
    return null
  }

  const toolName =
    typeof metadata.tool_name === 'string' && metadata.tool_name.trim().length > 0
      ? metadata.tool_name.trim()
      : null
  const decision =
    metadata.decision === 'allow' || metadata.decision === 'deny'
      ? metadata.decision
      : metadata.approved === true
        ? 'allow'
        : metadata.approved === false
          ? 'deny'
          : null

  if (!toolName || !decision) {
    return null
  }

  const action = decision === 'allow' ? 'Approved' : 'Denied'
  return `${action} tool permission for ${toolName}.`
}

const historyUserContent = (item: SessionHistoryItem): string =>
  toolPermissionHistoryContent(item) ?? item.query

const historyMentions = (item: SessionHistoryItem): ChatMention[] | undefined => {
  const metadata = item.interaction_metadata
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) return undefined
  const rawMentions = metadata.mentions
  if (!Array.isArray(rawMentions)) return undefined
  const mentions = rawMentions.flatMap((raw): ChatMention[] => {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return []
    const candidate = raw as Record<string, unknown>
    if (candidate.type !== 'account') return []
    if (typeof candidate.id !== 'string' || typeof candidate.label_snapshot !== 'string') return []
    return [
      {
        type: 'account',
        id: candidate.id,
        label_snapshot: candidate.label_snapshot,
        account_type: typeof candidate.account_type === 'string' ? candidate.account_type : null,
        currency_code: typeof candidate.currency_code === 'string' ? candidate.currency_code : null,
        card_network: typeof candidate.card_network === 'string' ? candidate.card_network : null,
        card_last4: typeof candidate.card_last4 === 'string' ? candidate.card_last4 : null,
      },
    ]
  })
  return mentions.length > 0 ? mentions : undefined
}

const historyToolPermissionMetadata = (
  item: SessionHistoryItem
): { callId: string; toolName: string } | null => {
  const metadata = item.interaction_metadata
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) {
    return null
  }
  const callId =
    typeof metadata.call_id === 'string' && metadata.call_id.trim().length > 0
      ? metadata.call_id.trim()
      : null
  const toolName =
    typeof metadata.tool_name === 'string' && metadata.tool_name.trim().length > 0
      ? metadata.tool_name.trim()
      : null
  if (!callId || !toolName) {
    return null
  }
  return { callId, toolName }
}

const isAskUserQuestionDecisionHistoryRow = (item: SessionHistoryItem): boolean => {
  if (!isToolPermissionHistoryRow(item)) {
    return false
  }
  return historyToolPermissionMetadata(item)?.toolName === 'ask_user_question'
}

const mergeAskUserQuestionDecisionIntoPreviousMessage = (
  messages: ChatMessage[],
  options: {
    callId: string
    strategistMessage: ChatMessage
    toolPermissions: ToolPermissionState[]
  }
): boolean => {
  const { callId, strategistMessage, toolPermissions } = options
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const candidate = messages[index]
    if (candidate.role !== 'strategist' || !candidate.toolPermissions?.length) {
      continue
    }
    if (!candidate.toolPermissions.some((permission) => permission.callId === callId)) {
      continue
    }

    const nextProposalGroups = (strategistMessage.proposalGroups ?? []).reduce(
      (groups, group) => upsertProposalGroups(groups, group),
      candidate.proposalGroups ?? []
    )
    const nextArtifacts = [
      ...(candidate.artifacts ?? []),
      ...(strategistMessage.artifacts ?? []).filter(
        (artifact) =>
          !(candidate.artifacts ?? []).some(
            (existing) => existing.artifact_id === artifact.artifact_id
          )
      ),
    ]
    const nextAnswer =
      strategistMessage.document && strategistMessage.attribution
        ? parseAttributedAnswer({
            document: strategistMessage.document,
            attribution: strategistMessage.attribution,
          })
        : null

    Object.assign(candidate, {
      content: nextAnswer?.document.plain_text ?? candidate.content,
      document: nextAnswer?.document ?? candidate.document,
      attribution: nextAnswer?.attribution ?? candidate.attribution,
      interactionId: strategistMessage.interactionId,
      artifacts: nextArtifacts,
      proposalGroups: nextProposalGroups,
      usage: strategistMessage.usage ?? candidate.usage ?? null,
      durationMs: strategistMessage.durationMs ?? candidate.durationMs ?? null,
      thinkingSteps: appendThinkingSteps(
        candidate.thinkingSteps,
        strategistMessage.thinkingSteps,
        MAX_THINKING_STEPS
      ),
      runTimeline: mergeRunTimelineItems(candidate.runTimeline, strategistMessage.runTimeline),
      thinkingStartTime: candidate.thinkingStartTime ?? strategistMessage.thinkingStartTime,
      timestamp: strategistMessage.timestamp,
      ref: strategistMessage.ref,
    })

    for (const permission of toolPermissions) {
      candidate.toolPermissions = upsertToolPermissions(candidate.toolPermissions, permission)
      if (permission.toolName === 'ask_user_question') {
        candidate.runTimeline = mergeRunTimelineItems(candidate.runTimeline, [
          { kind: 'ask_question', callId: permission.callId, permission },
        ])
      }
    }
    return true
  }

  return false
}

export const appendThinkingSteps = (
  existing: ThinkingTimelineEvent[] | null | undefined,
  next: ThinkingTimelineEvent[] | null | undefined,
  limit = MAX_THINKING_STEPS
): ThinkingTimelineEvent[] => {
  if (limit <= 0) {
    return []
  }

  const combined = coalesceAdjacentReasoningDeltas([...(existing ?? []), ...(next ?? [])])
  if (combined.length <= limit) {
    return combined
  }

  if (limit === 1) {
    return [combined[combined.length - 1]]
  }

  return [combined[0], ...combined.slice(-(limit - 1))]
}

export const runTimelineItemKey = (item: RunTimelineItem): string => {
  switch (item.kind) {
    case 'tool':
    case 'ask_question':
    case 'permission':
      return `${item.kind}:${item.callId}`
    case 'proposal':
      return `proposal:${item.groupId}`
    default:
      return `${item.kind}:${item.itemId}`
  }
}

const mergeToolRunTimelineItem = (
  previous: Extract<RunTimelineItem, { kind: 'tool' }>,
  next: Extract<RunTimelineItem, { kind: 'tool' }>
): Extract<RunTimelineItem, { kind: 'tool' }> => {
  const previousMetadata = isPlainRecord(previous.step.metadata) ? previous.step.metadata : {}
  const nextMetadata = isPlainRecord(next.step.metadata) ? next.step.metadata : {}
  const previousDisplay = previous.display ?? normalizeToolDisplay(previousMetadata.display)
  const nextDisplay = next.display ?? normalizeToolDisplay(nextMetadata.display)
  const previousTerminal =
    previousMetadata.status === 'success' ||
    previousMetadata.status === 'error' ||
    previousDisplay?.state === 'success' ||
    previousDisplay?.state === 'error'
  const nextTerminal =
    nextMetadata.status === 'success' ||
    nextMetadata.status === 'error' ||
    nextDisplay?.state === 'success' ||
    nextDisplay?.state === 'error'

  // Replay/live races can deliver a duplicate call after its result. Preserve
  // useful call metadata without reopening a terminal tool lifecycle.
  if (previousTerminal && !nextTerminal) {
    return {
      ...next,
      ...previous,
      display: previousDisplay,
      step: {
        ...next.step,
        ...previous.step,
        metadata: {
          ...nextMetadata,
          ...previousMetadata,
          ...(previousDisplay ? { display: previousDisplay } : {}),
        },
      },
    }
  }

  const resultStatus =
    nextMetadata.status === 'success' || nextMetadata.status === 'error'
      ? nextMetadata.status
      : null
  const resultSummary = isNonEmptyString(nextMetadata.summary) ? nextMetadata.summary.trim() : null
  const mergedDisplayInput =
    previousDisplay || nextDisplay
      ? {
          ...(previousDisplay ?? {}),
          ...(nextDisplay ?? {}),
          ...(nextDisplay?.state ? {} : resultStatus ? { state: resultStatus } : {}),
          ...(nextDisplay?.label ? {} : resultSummary ? { label: resultSummary } : {}),
        }
      : null
  const mergedDisplay = normalizeToolDisplay(mergedDisplayInput)

  return {
    ...previous,
    ...next,
    display: mergedDisplay,
    step: {
      ...previous.step,
      ...next.step,
      metadata: {
        ...previousMetadata,
        ...nextMetadata,
        ...(mergedDisplay ? { display: mergedDisplay } : {}),
      },
    },
  }
}

/** Merge new run items without moving the position established by each item's first event. */
export const mergeRunTimelineItems = (
  existing: RunTimelineItem[] | null | undefined,
  next: RunTimelineItem[] | null | undefined
): RunTimelineItem[] => {
  let merged = [...(existing ?? [])]
  for (const nextItem of next ?? []) {
    const key = runTimelineItemKey(nextItem)
    let index = merged.findIndex((item) => runTimelineItemKey(item) === key)
    if (index < 0 && nextItem.kind === 'work_activity' && nextItem.status === 'completed') {
      for (let candidate = merged.length - 1; candidate >= 0; candidate -= 1) {
        const item = merged[candidate]
        if (
          item.kind === 'work_activity' &&
          item.activityKey === nextItem.activityKey &&
          item.status === 'started'
        ) {
          index = candidate
          break
        }
      }
    }
    if (index < 0) {
      merged = [...merged, nextItem]
      continue
    }
    const previousItem = merged[index]
    let replacement = nextItem
    if (previousItem.kind === 'tool' && nextItem.kind === 'tool') {
      replacement = mergeToolRunTimelineItem(previousItem, nextItem)
    } else if (previousItem.kind === 'work_activity' && nextItem.kind === 'work_activity') {
      replacement =
        previousItem.status === 'completed' && nextItem.status === 'started'
          ? previousItem
          : {
              ...previousItem,
              ...nextItem,
              itemId: previousItem.itemId,
              metadata: { ...previousItem.metadata, ...nextItem.metadata },
            }
    } else if (
      (previousItem.kind === 'permission' || previousItem.kind === 'ask_question') &&
      previousItem.kind === nextItem.kind
    ) {
      const permission = upsertToolPermissions([previousItem.permission], nextItem.permission)[0]
      replacement = permission ? { ...previousItem, ...nextItem, permission } : nextItem
    }
    merged = merged.map((item, itemIndex) => (itemIndex === index ? replacement : item))
  }
  return merged
}

/** Convert unfinished tool rows into a terminal error state on stop/failure. */
export const settleRunningRunTimelineTools = (
  items: RunTimelineItem[] | null | undefined,
  summary: string
): RunTimelineItem[] =>
  (items ?? []).map((item) => {
    if (item.kind !== 'tool') {
      return item
    }
    const metadata = isPlainRecord(item.step.metadata) ? item.step.metadata : {}
    const display = isPlainRecord(metadata.display) ? metadata.display : null
    const isTerminal =
      metadata.status === 'success' ||
      metadata.status === 'error' ||
      display?.state === 'success' ||
      display?.state === 'error'
    if (isTerminal) {
      return item
    }
    return {
      ...item,
      step: {
        ...item.step,
        action: `Failed ${item.toolName}: ${summary}`,
        metadata: {
          ...metadata,
          status: 'error',
          summary,
          ...(display
            ? {
                display: {
                  ...display,
                  state: 'error',
                  label: summary,
                },
              }
            : {}),
        },
      },
    }
  })

const isThinkingReasoningDelta = (
  event: ThinkingTimelineEvent
): event is Extract<ThinkingTimelineEvent, { type: 'reasoning_delta' }> =>
  event.type === 'reasoning_delta'

const coalesceAdjacentReasoningDeltas = (
  steps: ThinkingTimelineEvent[]
): ThinkingTimelineEvent[] => {
  const out: ThinkingTimelineEvent[] = []

  for (const step of steps) {
    const previous = out[out.length - 1]
    if (previous && isThinkingReasoningDelta(previous) && isThinkingReasoningDelta(step)) {
      out[out.length - 1] = {
        ...previous,
        text: `${previous.text}${step.text}`,
        timestamp: previous.timestamp || step.timestamp,
        elapsed_ms: Math.max(previous.elapsed_ms ?? 0, step.elapsed_ms ?? 0),
      }
      continue
    }
    out.push(step)
  }

  return out
}

export const upsertToolPermissions = (
  existing: ToolPermissionState[] | undefined,
  nextPermission: ToolPermissionState
): ToolPermissionState[] => {
  const current = existing ?? []
  const nextIndex = current.findIndex((permission) => permission.callId === nextPermission.callId)

  if (nextIndex < 0) {
    return [...current, nextPermission]
  }

  const previousPermission = current[nextIndex]
  const nextArguments = nextPermission.arguments ?? {}
  const keepTerminalDecision =
    previousPermission.status !== 'pending' && nextPermission.status === 'pending'
  const mergedPermission: ToolPermissionState = {
    ...previousPermission,
    ...nextPermission,
    arguments:
      Object.keys(nextArguments).length > 0
        ? { ...(previousPermission.arguments ?? {}), ...nextArguments }
        : previousPermission.arguments,
    decision: keepTerminalDecision ? previousPermission.decision : nextPermission.decision,
    status: keepTerminalDecision ? previousPermission.status : nextPermission.status,
    reason: keepTerminalDecision
      ? (previousPermission.reason ?? null)
      : (nextPermission.reason ?? previousPermission.reason ?? null),
    matchedRule: keepTerminalDecision
      ? (previousPermission.matchedRule ?? null)
      : (nextPermission.matchedRule ?? previousPermission.matchedRule ?? null),
  }

  return current.map((permission, index) => (index === nextIndex ? mergedPermission : permission))
}

/**
 * Resolve the timeline snapshot and the message-level permission snapshot without
 * allowing a late/replayed pending event to reopen an already terminal decision.
 * Both the transcript row and the composer dock must use this same resolver so
 * they cannot disagree about whether a question is still active.
 */
export const resolveTimelineToolPermission = (
  timelinePermission: ToolPermissionState,
  storedPermission: ToolPermissionState | undefined
): ToolPermissionState => {
  if (!storedPermission) return timelinePermission
  return upsertToolPermissions([timelinePermission], storedPermission)[0] ?? timelinePermission
}

export type LlmPricingTier = {
  inputPerMTok: number
  outputPerMTok: number
  /** When true, reasoning tokens bill at the output rate (Gemini). */
  billReasoningAsOutput?: boolean
}

/** Published on-demand rates (USD / MTok). Update when provider price cards change. */
export const LLM_PRICING_BY_MODEL: Record<string, LlmPricingTier> = {
  'gemini-3.5-flash': { inputPerMTok: 1.5, outputPerMTok: 9.0, billReasoningAsOutput: true },
  'gemini-3-flash-preview': { inputPerMTok: 0.5, outputPerMTok: 3.0, billReasoningAsOutput: true },
  'grok-4.5': { inputPerMTok: 2.0, outputPerMTok: 6.0 },
  'grok-4.5-latest': { inputPerMTok: 2.0, outputPerMTok: 6.0 },
  'grok-4.3-latest': { inputPerMTok: 1.25, outputPerMTok: 2.5 },
  'grok-4.3': { inputPerMTok: 1.25, outputPerMTok: 2.5 },
  'grok-4-1-fast-reasoning': { inputPerMTok: 1.25, outputPerMTok: 2.5 },
}

export const DEFAULT_LLM_PRICING_MODEL = 'grok-4.3-latest'

export const resolveLlmPricingTier = (modelId?: string | null): LlmPricingTier => {
  const normalized = modelId?.trim().toLowerCase() ?? ''
  if (normalized && LLM_PRICING_BY_MODEL[normalized]) {
    return LLM_PRICING_BY_MODEL[normalized]
  }
  for (const [key, tier] of Object.entries(LLM_PRICING_BY_MODEL)) {
    if (normalized.includes(key)) {
      return tier
    }
  }
  return LLM_PRICING_BY_MODEL[DEFAULT_LLM_PRICING_MODEL]
}

export const estimateLlmRunCostUsd = (
  usage: UsageSummary | null | undefined,
  modelId?: string | null
): number | null => {
  if (!usage) {
    return null
  }
  const inputTokens = usage.input_tokens ?? 0
  const outputTokens = usage.output_tokens ?? 0
  const reasoningTokens = usage.reasoning_tokens ?? 0
  if (inputTokens + outputTokens + reasoningTokens <= 0) {
    return null
  }

  const tier = resolveLlmPricingTier(modelId)
  const billableOutput = outputTokens + (tier.billReasoningAsOutput ? reasoningTokens : 0)
  const inputCost = (inputTokens / 1_000_000) * tier.inputPerMTok
  const outputCost = (billableOutput / 1_000_000) * tier.outputPerMTok
  return inputCost + outputCost
}

export const formatUsdEstimate = (amount: number | null | undefined): string | null => {
  if (amount == null || !Number.isFinite(amount) || amount <= 0) {
    return null
  }
  if (amount < 0.001) {
    return '< $0.001'
  }
  if (amount < 0.01) {
    return `~$${amount.toFixed(3)}`
  }
  if (amount < 1) {
    return `~$${amount.toFixed(2)}`
  }
  return `~$${amount.toFixed(2)}`
}

export const formatRunCostSummary = (
  usage: UsageSummary | null | undefined,
  modelId?: string | null
): string | null => formatUsdEstimate(estimateLlmRunCostUsd(usage, modelId))

export const formatReasoningTokenSummary = (
  usage: UsageSummary | null | undefined
): string | undefined => {
  const reasoningTokens = usage?.reasoning_tokens ?? 0
  if (reasoningTokens <= 0) {
    return undefined
  }
  return `Used ${reasoningTokens.toLocaleString()} reasoning tokens.`
}

/** Optimistic user bubble appended the instant a turn is sent (and rebuilt on replay). */
export const buildUserMessage = (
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

/** Strategist placeholder that streams thinking/answer until the turn commits. */
export const buildLoadingMessage = (messageId: number, thinkingStartTime: number): ChatMessage => ({
  id: messageId,
  role: 'strategist',
  content: '',
  timestamp: getTimeCode(),
  isLoading: true,
  sseComplete: false,
  thinkingSteps: [],
  runTimeline: [],
  thinkingStartTime,
  document: null,
  attribution: null,
  artifacts: [],
  proposalGroups: [],
  toolPermissions: [],
  usage: null,
  durationMs: null,
})

export const buildChatHistoryFromHistory = (
  history: SessionHistoryItem[],
  startingMessageId = Date.now()
): ChatMessage[] => {
  const messages: ChatMessage[] = []
  let msgId = startingMessageId

  for (const item of history) {
    const timestamp = formatSessionTimestamp(item.created_at)
    const succeeded = item.success !== false
    const thinkingSteps = normalizeThinkingTimeline(item.thinking_steps)
    const hasThinkingSteps = thinkingSteps.length > 0
    const firstStepTimestamp =
      typeof thinkingSteps[0]?.timestamp === 'number' && thinkingSteps[0].timestamp > 0
        ? thinkingSteps[0].timestamp
        : null
    const thinkingStartTime =
      typeof item.thinking_start_ms === 'number'
        ? item.thinking_start_ms
        : (firstStepTimestamp ?? new Date(item.created_at).getTime())
    const restoredDurationMs =
      typeof item.duration_ms === 'number'
        ? item.duration_ms
        : durationMsFromRunCompletedHistory(item.thinking_steps)

    const artifacts = succeeded && Array.isArray(item.artifacts) ? item.artifacts : []
    const proposalGroups = succeeded ? normalizeStoredProposalGroups(item.proposal_groups) : []
    const toolPermissions = succeeded ? normalizeStoredToolPermissions(item.tool_permissions) : []
    const questionTimeline: RunTimelineItem[] = toolPermissions.flatMap((permission) =>
      permission.toolName === 'ask_user_question'
        ? [{ kind: 'ask_question', callId: permission.callId, permission }]
        : []
    )
    const attributedAnswer = succeeded
      ? parseAttributedAnswer({ document: item.document, attribution: item.attribution })
      : null
    const postHocVerification: PostHocVerificationRecord | null =
      succeeded && item.posthoc_verification != null
        ? parsePostHocVerificationRecord(item.posthoc_verification)
        : null
    const feedback = item.feedback_vote === 1 ? 'up' : item.feedback_vote === -1 ? 'down' : null
    const content = succeeded
      ? (attributedAnswer?.document.plain_text ?? '')
      : failedHistoryContent(item)

    const strategistMessage: ChatMessage = {
      id: msgId + 1,
      role: succeeded ? 'strategist' : 'system',
      content,
      interactionId: item.id,
      artifacts,
      proposalGroups,
      toolPermissions,
      usage: succeeded ? (item.usage ?? null) : null,
      durationMs: succeeded ? restoredDurationMs : null,
      document: attributedAnswer?.document ?? null,
      attribution: attributedAnswer?.attribution ?? null,
      postHocVerification,
      feedback,
      feedbackPending: false,
      timestamp,
      ref: `HIST-${item.id.slice(0, 4).toUpperCase()}`,
      thinkingSteps: hasThinkingSteps ? thinkingSteps : undefined,
      thinkingStartTime: hasThinkingSteps ? thinkingStartTime : undefined,
      runTimeline: questionTimeline.length > 0 ? questionTimeline : undefined,
    }

    const askUserQuestionDecisionMeta = isAskUserQuestionDecisionHistoryRow(item)
      ? historyToolPermissionMetadata(item)
      : null

    const mergedAskUserQuestionDecision = askUserQuestionDecisionMeta
      ? mergeAskUserQuestionDecisionIntoPreviousMessage(messages, {
          callId: askUserQuestionDecisionMeta.callId,
          strategistMessage,
          toolPermissions,
        })
      : false

    if (askUserQuestionDecisionMeta && mergedAskUserQuestionDecision) {
      continue
    }

    messages.push({
      id: msgId,
      role: 'user',
      content: historyUserContent(item),
      mentions: historyMentions(item),
      interactionId: item.id,
      timestamp,
    })
    messages.push(strategistMessage)
    msgId += 2

    const resolvedToolPermissions = toolPermissions.filter(
      (permission) => permission.status !== 'pending'
    )
    for (const permission of resolvedToolPermissions) {
      for (let index = messages.length - 2; index >= 0; index -= 1) {
        const candidate = messages[index]
        if (candidate.role !== 'strategist' || !candidate.toolPermissions?.length) {
          continue
        }
        if (!candidate.toolPermissions.some((existing) => existing.callId === permission.callId)) {
          continue
        }
        candidate.toolPermissions = upsertToolPermissions(candidate.toolPermissions, permission)
        if (permission.toolName === 'ask_user_question') {
          candidate.runTimeline = mergeRunTimelineItems(candidate.runTimeline, [
            { kind: 'ask_question', callId: permission.callId, permission },
          ])
        }
        break
      }
    }
  }

  return messages
}
