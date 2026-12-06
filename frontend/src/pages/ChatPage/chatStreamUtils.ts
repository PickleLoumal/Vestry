import type { AnalysisOutcomes } from '@/shared/api/ws'
import {
  type PostHocVerificationRecord,
  parsePostHocVerificationRecord,
} from '@/shared/api/posthocVerification'
import {
  type ArtifactPayload,
  type LogChunk,
  type NormalizedToolDisplay,
  type ProposalGroupPayload,
  type RuntimeStreamEvent,
  type ToolPermissionRequestEvent,
  type ToolPermissionResolvedEvent,
  type UsageSummary,
  normalizeToolDisplay,
  parseArtifactPayloadsForAnswer,
  parseProposalGroupFromToolOutput,
  parseProposalGroupPayload,
} from '@/shared/api/streaming'
import {
  type AnswerDocument,
  type AttributionGraphSnapshot,
  parseAttributedAnswer,
} from '@vestry/runtime-contracts'
import type { ChatMention } from './mentions/types'
import type { ProposalGroupView } from './proposals/types'
import { preparationFromLegacyLog } from './workActivity'
import type {
  ChatMessage,
  RunTimelineItem,
  ThinkingTimelineEvent,
  ToolActivityDetails,
  ToolPermissionState,
} from './types'

/** Maximum thinking steps to retain (prevents memory issues in long conversations) */
export const MAX_THINKING_STEPS = 200

/** Throttle interval for UI updates during streaming (milliseconds) */
export const THROTTLE_INTERVAL_MS = 50

/** Persist last active session between refreshes */
export { SESSION_STORAGE_KEY } from '@/shared/userStorage'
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

const isNonEmptyString = (value: unknown): value is string =>
  typeof value === 'string' && value.trim().length > 0

const isPlainRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)

const USER_HIDDEN_SKILL_IDS = new Set(['citation', 'fact-citation'])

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
  arguments: event.answers === null ? {} : { answers: event.answers },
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

type SidecarActivityContext = {
  timestamp?: number
  elapsedMs?: number
}

const buildSidecarLog = (
  action: string,
  agent: LogChunk['agent'],
  context: SidecarActivityContext,
  metadata?: Record<string, unknown>
): LogChunk => ({
  type: 'log',
  agent,
  action,
  timestamp: context.timestamp,
  elapsed_ms: context.elapsedMs,
  ...(metadata && Object.keys(metadata).length > 0 ? { metadata } : {}),
})

type RetrievalSidecarEvent = Extract<RuntimeStreamEvent, { event: 'retrieval' }>

export const retrievalSidecarToActivitySteps = (
  event: RetrievalSidecarEvent,
  context: SidecarActivityContext = {}
): ThinkingTimelineEvent[] => {
  if (event.source !== 'skill') return []
  const skillIds = event.items
    .map((item) => item.provenance?.title)
    .filter((title): title is string => typeof title === 'string')
    .filter((skillId) => !isUserHiddenSkillId(skillId))
  const count = skillIds.length
  if (count === 0) return []
  return [
    buildSidecarLog(
      `Matched ${count} ${count === 1 ? 'skill' : 'skills'}`,
      'orchestrator',
      context,
      { source: 'skill', skills: skillIds }
    ),
  ]
}

/**
 * Canonical projection from one live/replayed runtime sidecar event into the ordered
 * Work timeline. Events that belong to another surface intentionally project
 * to no timeline items.
 */
export const runtimeEventToRunTimelineItems = (
  event: RuntimeStreamEvent,
  context: SidecarActivityContext = {}
): RunTimelineItem[] => {
  switch (event.event) {
    case 'work_update':
      return [
        {
          kind: 'work_update',
          itemId: event.item_id,
          providerTurn: event.provider_turn,
          state: event.state,
          labelKey: event.label_key,
          relatedCallIds: [...event.related_call_ids],
        },
      ]
    case 'work_activity':
      if (event.activity_key === 'context_compaction') {
        return [{ kind: 'context_compaction', itemId: event.item_id, source: 'automatic',
          status: event.status, durationMs: event.duration_ms }]
      }
      return [
        {
          kind: 'work_activity',
          itemId: event.activity_key === 'checking_evidence'
            ? `${event.run_id}:checking-evidence`
            : event.item_id,
          activityKey: event.activity_key,
          status: event.status,
          durationMs: event.duration_ms,
          metadata: { ...event.metadata },
          details: event.details,
        },
      ]
    case 'retrieval':
      return retrievalSidecarToActivitySteps(event, context).flatMap((step, index) =>
        step.type === 'log'
          ? [
              {
                kind: 'activity' as const,
                itemId: `${event.run_id}:${event.sequence}:${index}`,
                step,
              },
            ]
          : []
      )
    case 'tool_permission_request':
    case 'tool_permission_resolved': {
      const permission =
        event.event === 'tool_permission_request'
          ? toolPermissionFromRuntimeRequest(event)
          : toolPermissionFromRuntimeResolved(event)
      const kind =
        normalizeToolDisplay(event.display)?.interaction_kind === 'question'
          ? 'ask_question'
          : 'permission'
      return [{ kind, callId: event.call_id, permission }]
    }
    case 'tool_result': {
      const display = normalizeToolDisplay(event.display)
      return [
        {
          kind: 'tool',
          callId: event.call_id,
          toolName: event.tool_name,
          itemId: event.item_id,
          outputIndex: event.output_index,
          providerTurn: event.provider_turn,
          step: {
            type: 'log',
            agent: 'orchestrator',
            action: `${event.status === 'success' ? 'Completed' : 'Failed'} ${event.tool_name}`,
            timestamp: context.timestamp,
            elapsed_ms: context.elapsedMs,
            metadata: {
              tool: event.tool_name,
              call_id: event.call_id,
              status: event.status,
              summary: event.summary,
              duration_ms: event.duration_ms,
              outcome: event.outcome,
              ...(display ? { display } : {}),
            },
          },
          display,
          ...(event.execution_group ? { executionGroup: event.execution_group } : {}),
          details: {
            status: event.status,
            summary: event.summary,
            output: event.output,
            artifacts: event.artifacts,
            durationMs: event.duration_ms,
            outcome: event.outcome,
          },
        },
      ]
    }
    case 'verification':
      return [{
        kind: 'work_activity',
        itemId: `${event.run_id}:checking-evidence`,
        activityKey: 'checking_evidence',
        status: event.status === 'failed' ? 'failed' : 'completed',
        metadata: {
          verification_status: event.status,
          checked_mention_count: event.checked_mention_count,
          checked_claim_count: event.checked_claim_count,
          checked_formula_count: event.checked_formula_count,
          checked_citation_group_count: event.checked_citation_group_count,
          issue_count: event.issues.length,
          summary: event.summary,
          graph_hash: event.graph_hash,
        },
      }]
    default:
      return []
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
    if (raw.type === 'log') {
      return [raw as unknown as ThinkingTimelineEvent]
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
    approval_grant: g.approval_grant ?? null,
    automatic_approval_error: g.automatic_approval_error ?? null,
    items: g.items.map((it) => ({
      item_id: it.item_id,
      display_order: it.display_order,
      action_type: it.action_type,
      status: it.status,
      execution_result:
        it.execution_result && typeof it.execution_result === 'object' ? it.execution_result : null,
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
  output: unknown
): ProposalGroupView | null {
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
    return parsed ? [proposalGroupPayloadToView(parsed)] : []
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
  interval: number,
  replacesPending?: (previous: T, next: T) => boolean
): { add: (item: T) => void; flush: () => void } {
  let batch: T[] = []
  let timeoutId: ReturnType<typeof setTimeout> | null = null
  let lastExecution = 0

  const flushBatch = () => {
    // Clear the drained batch before notifying subscribers: a subscriber may
    // synchronously export a checkpoint, which flushes these same throttles.
    if (timeoutId) {
      clearTimeout(timeoutId)
      timeoutId = null
    }
    if (batch.length > 0) {
      const pending = batch
      batch = []
      lastExecution = Date.now()
      fn(pending)
    }
  }

  const add = (item: T) => {
    const previous = batch.at(-1)
    if (previous !== undefined && replacesPending?.(previous, item)) {
      batch[batch.length - 1] = item
    } else {
      batch.push(item)
    }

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
        is_system: candidate.is_system === true,
        system_purpose:
          typeof candidate.system_purpose === 'string' ? candidate.system_purpose : null,
        managed_by_goal_id:
          typeof candidate.managed_by_goal_id === 'string' ? candidate.managed_by_goal_id : null,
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
      answerItemId: nextAnswer ? strategistMessage.answerItemId : candidate.answerItemId,
      answerRevealOrigin: nextAnswer
        ? strategistMessage.answerRevealOrigin
        : candidate.answerRevealOrigin,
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
    case 'commentary':
      return `assistant:${item.itemId}`
    case 'steering_user_message':
      return `steering:${item.clientUserMessageId ?? item.itemId}`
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

const mergeToolActivityDetails = (
  base: ToolActivityDetails | undefined,
  overlay: ToolActivityDetails | undefined
): ToolActivityDetails | undefined => {
  if (!base) return overlay
  if (!overlay) return base
  return { ...base, ...overlay, status: overlay.status === 'unknown' ? base.status : overlay.status }
}

const mergeToolRunTimelineItem = (
  previous: Extract<RunTimelineItem, { kind: 'tool' }>,
  next: Extract<RunTimelineItem, { kind: 'tool' }>
): Extract<RunTimelineItem, { kind: 'tool' }> => {
  const previousMetadata = isPlainRecord(previous.step.metadata) ? previous.step.metadata : {}
  const nextMetadata = isPlainRecord(next.step.metadata) ? next.step.metadata : {}
  const previousDisplay = previous.display ?? normalizeToolDisplay(previousMetadata.display)
  const nextDisplay = next.display ?? normalizeToolDisplay(nextMetadata.display)
  const previousStatus = toolCallStatus(previous)
  const previousTerminal = previousStatus === 'success' || previousStatus === 'error'
  const nextStatus = toolCallStatus(next)
  const nextTerminal = nextStatus === 'success' || nextStatus === 'error'

  // Replay/live races can deliver a duplicate call after its result. Preserve
  // useful call metadata without reopening a terminal tool lifecycle.
  if (previousTerminal && !nextTerminal) {
    const nextEvidenceFrontierMetadata = Object.fromEntries(
      Object.entries(nextMetadata).filter(([key]) => key.startsWith('evidence_'))
    )
    return {
      ...next,
      ...previous,
      display: previousDisplay,
      details: mergeToolActivityDetails(next.details, previous.details),
      step: {
        ...next.step,
        ...previous.step,
        metadata: {
          ...nextMetadata,
          ...previousMetadata,
          ...nextEvidenceFrontierMetadata,
          ...(previousDisplay ? { display: previousDisplay } : {}),
        },
      },
    }
  }

  const resultStatus = nextTerminal ? nextStatus : null
  const resultSummary = isNonEmptyString(nextMetadata.summary) ? nextMetadata.summary.trim() : null
  const mergedDisplayInput =
    previousDisplay || nextDisplay
      ? {
          ...(previousDisplay ?? {}),
          ...(nextDisplay ?? {}),
          ...(nextDisplay || resultStatus ? { label_source: nextDisplay?.label_source } : {}),
          ...(nextDisplay?.state ? {} : resultStatus ? { state: resultStatus } : {}),
          ...(nextDisplay?.label ? {} : resultSummary ? { label: resultSummary } : {}),
        }
      : null
  const mergedDisplay = normalizeToolDisplay(mergedDisplayInput)

  return {
    ...previous,
    ...next,
    display: mergedDisplay,
    details: mergeToolActivityDetails(previous.details, next.details),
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

// Older transcripts can contain just "Completed tool_search" and no display contract.
const LEGACY_TOOL_ACTION = /^(Calling|Executing|Running|Completed?|Failed)\s+([\w.]+(?: [\w]+)*)(?:: .*)?$/i
const PIPELINE_MILESTONES = new Set([
  'Starting analysis pipeline',
  'Starting full intelligence gathering',
  'Tool collection complete',
  'Tool execution complete',
  'Streaming synthesis complete',
  'Analysis complete',
  'Response ready',
])
const INTERNAL_TOOL_FAILURES = new Map([
  ['tool_search', 'Could not find an available tool'],
  ['tool_result_fetch', 'Could not read an earlier result'],
  ['vql_describe', 'Could not read the ledger fields'],
  ['citation_check', "Could not check the answer's sources"],
])

/** A single display decision for live tool items, sidecar activities and legacy log steps. */
export function presentToolActivityStep(
  step: LogChunk,
  details?: ToolActivityDetails | null,
  toolName?: string | null,
  displayOverride?: NormalizedToolDisplay | null
): LogChunk | null {
  const metadata = step.metadata ?? {}
  const display = displayOverride ?? (metadata.display ? normalizeToolDisplay(metadata.display) : null)
  if (display?.interaction_kind === 'permission' || display?.interaction_kind === 'question') return step

  const action = step.action?.trim() ?? ''
  const legacy = LEGACY_TOOL_ACTION.exec(action)
  const identity = toolName ?? metadata.tool_name ?? metadata.tool ?? legacy?.[2]
  const name = typeof identity === 'string'
    ? identity.trim().split('.').pop()?.toLowerCase().replaceAll(' ', '_')
    : undefined

  const result = recordValue(details?.output ?? metadata.output ?? metadata.result ?? metadata)
  const failed = (details?.status ?? recordedToolStatus(step, display)) === 'error'
  if (action === 'Model reasoning' || /^Retrieved [\w_]+ context$/.test(action)) return null
  if (!name && !display && !failed && (PIPELINE_MILESTONES.has(action) || /^completed?$/i.test(action) || !action)) {
    if (details?.summary == null && details?.output == null &&
      metadata.summary == null && metadata.output == null && metadata.result == null) return null
  }

  const responseAction = details?.outcome?.response_action
    ?? recordValue(metadata.outcome).response_action
    ?? result.response_action
  if (name === 'vql_query' && failed) {
    const summary = details?.summary ?? result.summary ?? metadata.summary
    if (responseAction === 'repair_call' ||
      (responseAction == null && typeof summary === 'string' && summary.startsWith('Invalid VQL plan:'))) return null
  }

  const args = recordValue(details?.arguments ?? metadata.arguments)
  const skillId = args.skill ?? result.skill_id
  const internalFailure = name === 'skill' && typeof skillId === 'string' && isUserHiddenSkillId(skillId)
    ? 'Could not load the citation guidance'
    : INTERNAL_TOOL_FAILURES.get(name ?? '')
  if (internalFailure) {
    if (!failed || responseAction === 'repair_call') return null
    return {
      ...step,
      action: internalFailure,
      ...(display && { metadata: {
        ...metadata,
        display: { ...display, hidden: false, state: 'error', label: internalFailure },
      } }),
    }
  }

  if (display?.hidden) return null
  const group = recordValue(result.proposal_group)
  if (!failed && group.status === 'approved' && recordValue(group.approval_grant).mode === 'approve_for_me') return null
  return step
}

export const isRenderableRunTimelineItem = (item: RunTimelineItem): boolean => {
  if (item.kind === 'reasoning_summary') return item.completedAtMs === null
  if (item.kind === 'commentary') return item.text.trim().length > 0
  if (item.kind === 'tool') {
    return presentToolActivityStep(item.step, item.details, item.toolName, item.display) !== null
  }
  if (item.kind === 'activity') return presentToolActivityStep(item.step) !== null
  return item.kind !== 'thinking'
}

export const isActivityPhaseControl = (item: RunTimelineItem): item is Extract<RunTimelineItem, { kind: 'tool' }> & { toolName: 'update_running_summary' } =>
  item.kind === 'tool' && item.toolName === 'update_running_summary'

// Hidden controls still carry grouping information for live and restored timelines.
const retainTimelineItem = (item: RunTimelineItem) => isActivityPhaseControl(item) || isRenderableRunTimelineItem(item)

type TimelineTool = Extract<RunTimelineItem, { kind: 'tool' }>
const recordValue = (value: unknown): Record<string, unknown> => (isPlainRecord(value) ? value : {})
export const isAnalysisTool = (item: TimelineTool): boolean =>
  ['analysis_exec', 'analysis_write'].includes(item.toolName.split('.').pop() ?? '')

function recordedToolStatus(step: LogChunk, display?: NormalizedToolDisplay | null): ToolActivityDetails['status'] | undefined {
  const metadata = step.metadata
  const status = metadata?.status ?? display?.state ?? recordValue(metadata?.display).state
    ?? LEGACY_TOOL_ACTION.exec(step.action)?.[1].toLowerCase()
  switch (status) {
    case 'success':
    case 'complete':
    case 'completed':
      return 'success'
    case 'error':
    case 'failed':
    case 'declined':
      return 'error'
    case 'calling':
    case 'executing':
    case 'running':
    case 'inProgress':
    case 'started':
    case 'pending':
      return 'inProgress'
    default:
      if (/^Asked\s+\d+\s+questions?$/i.test(step.action)) return 'success'
      if (/^Asking(?:\s+\d+)?\s+questions?$/i.test(step.action)) return 'inProgress'
      return undefined
  }
}

function toolCallStatus(item: TimelineTool): 'running' | 'success' | 'error' | 'unknown' {
  const status = item.details?.status ?? recordedToolStatus(item.step, item.display)
  return status === 'inProgress' ? 'running' : status ?? 'unknown'
}

/** Decode invocation fields only when an old snapshot actually recorded them. */
export function legacyToolActivityDetails(step: LogChunk, toolName?: string | null): ToolActivityDetails | null {
  if (toolName === 'ask_user_question') return null
  const meta = step.metadata ?? {}
  const outputKey = ['output', 'result', 'content_items', 'changes'].find(key => Object.hasOwn(meta, key))
  const status = recordedToolStatus(step)
  if (!status && !outputKey && !['arguments', 'error', 'summary'].some(key => Object.hasOwn(meta, key))) return null
  return {
    status: status ?? 'unknown',
    ...(Object.hasOwn(meta, 'arguments') && { arguments: meta.arguments }),
    ...(typeof meta.summary === 'string' && { summary: meta.summary }),
    ...(outputKey && { output: meta[outputKey] }),
    ...(Object.hasOwn(meta, 'error') && { error: meta.error }),
    ...(typeof meta.duration_ms === 'number' && { durationMs: meta.duration_ms }),
  }
}

/** Project stored logs into the same item identities and lifecycle used by live turns. */
export function runTimelineFromThinkingSteps(steps: ThinkingTimelineEvent[]): RunTimelineItem[] {
  const items: RunTimelineItem[] = []
  const openCalls = new Map<string, string[]>()
  for (const [index, step] of steps.entries()) {
    if (step.type !== 'log') continue
    const itemId = `legacy:${index}`
    const preparation = preparationFromLegacyLog(itemId, step)
    if (preparation) {
      items.push(preparation)
      continue
    }
    const metadata = step.metadata ?? {}
    const recordedName = metadata.tool_name ?? metadata.tool
    const toolName = typeof recordedName === 'string' ? recordedName : LEGACY_TOOL_ACTION.exec(step.action)?.[2]
    const callId = typeof metadata.call_id === 'string' && metadata.call_id.trim() ? metadata.call_id : null
    const status = recordedToolStatus(step)
    if (!toolName || (!status && !callId)) {
      items.push({ kind: 'activity', itemId: callId ?? itemId, step })
      continue
    }

    let key = callId ?? itemId
    if (!callId) {
      // Early snapshots recorded names and phases without provider call IDs.
      // Pair their starts and results in recorded order, retaining repeated invocations.
      const pending = openCalls.get(toolName) ?? []
      if (status === 'inProgress') {
        pending.push(key)
        openCalls.set(toolName, pending)
      } else if (status && pending.length > 0) {
        key = pending.shift()!
      }
    }
    const details = legacyToolActivityDetails(step, toolName)
    items.push({
      kind: 'tool', callId: key, toolName, step,
      ...(details && { details }),
      ...(metadata.display ? { display: normalizeToolDisplay(metadata.display) } : {}),
    })
  }
  return mergeRunTimelineItems([], items)
}

/** A successful tool call may have yielded a command that is still running. */
export function analysisExecutionStatus(output: unknown, toolStatus: unknown) {
  const status = recordValue(output).status
  switch (status) {
    case 'running':
    case 'succeeded':
    case 'failed':
    case 'cancelled':
    case 'unknown':
      return status
    default:
      if (toolStatus === 'success') return 'succeeded'
      if (toolStatus === 'error') return 'failed'
      return toolStatus === 'unknown' ? 'unknown' : 'running'
  }
}

export const toolActivityStatus = (
  item: TimelineTool
): 'running' | 'success' | 'error' | 'cancelled' | 'unknown' => {
  const status = toolCallStatus(item)
  if (isAnalysisTool(item)) {
    const execution = analysisExecutionStatus(item.details?.output, status)
    return execution === 'succeeded' ? 'success' : execution === 'failed' ? 'error' : execution
  }
  return status
}

const sameAnalysisExecution = (left: TimelineTool, right: TimelineTool): boolean => {
  if (left.callId === right.callId || left.executionCalls?.[right.callId]) return true
  const a = recordValue(left.details?.output)
  const b = recordValue(right.details?.output)
  const executionId = b.execution_id ?? recordValue(right.details?.arguments).execution_id
  if (a.execution_id && executionId) return a.execution_id === executionId
  const session = b.session_id ?? recordValue(right.details?.arguments).session_id
  return a.session_id != null && session != null && a.session_id === session
}

const mergeAnalysisExecution = (previous: TimelineTool, next: TimelineTool): TimelineTool => {
  const calls = {
    ...(previous.executionCalls ?? {
      [previous.callId]: previous.details ?? { status: 'inProgress' as const },
    }),
  }
  const priorCall = calls[next.callId]
  calls[next.callId] = (priorCall &&
  priorCall.status !== 'inProgress' &&
  next.details?.status === 'inProgress'
    ? mergeToolActivityDetails(next.details, priorCall)
    : mergeToolActivityDetails(priorCall, next.details)) ?? { status: 'inProgress' }
  const results = Object.values(calls)
    .map((call) => recordValue(call.output))
    .filter((output) => Object.keys(output).length > 0)
  const output = Object.assign({}, ...results)
  for (const key of ['ledger_results', 'ledger_errors']) {
    const receipts = results.flatMap(result => Array.isArray(result[key]) ? result[key] : [])
    if (receipts.length) output[key] = receipts
  }
  for (const stream of ['stdout', 'stderr']) {
    const chunks = results.map(result => recordValue(result[stream]))
    output[stream] = {
      ...recordValue(output[stream]),
      text: chunks.map(chunk => chunk.text ?? '').join(''),
    }
    if (chunks.some(chunk => typeof chunk.diagnostic_text === 'string')) {
      output[stream].diagnostic_text = chunks.map(chunk => chunk.diagnostic_text ?? chunk.text ?? '').join('')
    }
  }
  return {
    ...mergeToolRunTimelineItem(previous, next),
    callId: previous.callId,
    itemId: previous.itemId,
    toolName: previous.toolName,
    executionGroup: previous.executionGroup,
    executionCalls: calls,
    details: {
      ...previous.details,
      ...next.details,
      status: next.details?.status ?? previous.details?.status ?? 'inProgress',
      startedAtMs: previous.details?.startedAtMs ?? next.details?.startedAtMs,
      durationMs: typeof output.duration_ms === 'number' ? output.duration_ms : null,
      arguments: previous.details?.arguments ?? next.details?.arguments,
      output,
    },
    step: {
      ...previous.step,
      metadata: {
        ...previous.step.metadata,
        ...next.step.metadata,
        tool: previous.toolName,
      },
    },
  }
}

// Published timelines are immutable. Text updates keep all their item positions,
// so successive deltas can share the index without reclassifying old tools.
const timelineIndexes = new WeakMap<RunTimelineItem[], ReadonlyMap<string, number>>()

function indexTimelineItems(items: RunTimelineItem[]): Map<string, number> {
  const index = new Map<string, number>()
  items.forEach((item, position) => {
    const key = runTimelineItemKey(item)
    if (!index.has(key)) index.set(key, position)
  })
  return index
}

/** Merge new run items without moving the position established by each item's first event. */
export const mergeRunTimelineItems = (
  existing: RunTimelineItem[] | null | undefined,
  next: RunTimelineItem[] | null | undefined
): RunTimelineItem[] => {
  const source = existing ?? []
  const publishedIndex = timelineIndexes.get(source)
  const merged = publishedIndex ? source.slice() : source.filter(retainTimelineItem)
  let ownedIndex = publishedIndex ? undefined : indexTimelineItems(merged)
  let changed = false
  let canReuseIndex = true
  for (const nextItem of next ?? []) {
    const key = runTimelineItemKey(nextItem)
    let index = (ownedIndex ?? publishedIndex)?.get(key) ?? -1
    if (nextItem.kind === 'tool' && isAnalysisTool(nextItem)) {
      index = merged.findIndex(
        (item) => item.kind === 'tool' && isAnalysisTool(item) && sameAnalysisExecution(item, nextItem)
      )
    }
    if (!retainTimelineItem(nextItem)) {
      if (index >= 0) {
        const previous = merged[index]
        if (previous.kind === 'tool' && nextItem.kind === 'tool' &&
          toolActivityStatus(previous) === 'error' && toolActivityStatus(nextItem) === 'running') continue
        merged.splice(index, 1)
        ownedIndex = indexTimelineItems(merged)
        changed = true
      }
      continue
    }
    if (index < 0) {
      ownedIndex ??= new Map(publishedIndex ?? [])
      ownedIndex.set(key, merged.length)
      merged.push(nextItem)
      changed = true
      continue
    }
    const previousItem = merged[index]
    let replacement = nextItem
    if (previousItem.kind === 'tool' && nextItem.kind === 'tool') {
      replacement =
        isAnalysisTool(previousItem) && isAnalysisTool(nextItem)
          ? mergeAnalysisExecution(previousItem, nextItem)
          : mergeToolRunTimelineItem(previousItem, nextItem)
    } else if (previousItem.kind === 'work_activity' && nextItem.kind === 'work_activity') {
      replacement =
        previousItem.status !== 'started' && nextItem.status === 'started'
          ? previousItem
          : {
              ...previousItem,
              ...nextItem,
              itemId: previousItem.itemId,
              metadata: { ...previousItem.metadata, ...nextItem.metadata },
            }
    } else if (
      previousItem.kind === 'context_compaction' &&
      nextItem.kind === 'context_compaction'
    ) {
      replacement =
        previousItem.status !== 'started' && nextItem.status === 'started'
          ? previousItem
          : { ...previousItem, ...nextItem, itemId: previousItem.itemId }
    } else if (
      (previousItem.kind === 'permission' || previousItem.kind === 'ask_question') &&
      previousItem.kind === nextItem.kind
    ) {
      const permission = upsertToolPermissions([previousItem.permission], nextItem.permission)[0]
      replacement = permission ? { ...previousItem, ...nextItem, permission } : nextItem
    }
    if (replacement === previousItem) continue
    merged[index] = replacement
    changed = true
    if (replacement !== nextItem && !retainTimelineItem(replacement)) canReuseIndex = false
    if (runTimelineItemKey(replacement) !== runTimelineItemKey(previousItem)) ownedIndex = indexTimelineItems(merged)
  }
  if (publishedIndex && !changed) return source
  const index = ownedIndex ?? publishedIndex
  if (canReuseIndex && index) timelineIndexes.set(merged, index)
  return merged
}

/** A turn boundary closes the live observation. Only a receipt establishes
 * how a yielded command exited; a missing poll does not establish cancellation. */
export function finishTimelineTools(
  items: RunTimelineItem[] | undefined,
  { outcomes, errorSummary }: { outcomes?: AnalysisOutcomes; errorSummary?: string }
): RunTimelineItem[] | undefined {
  return items?.map((item) => {
    if (item.kind !== 'tool') return item
    const status = toolActivityStatus(item)
    if (isAnalysisTool(item)) {
      if (status !== 'running' && status !== 'unknown') return item
      const output = recordValue(item.details?.output)
      const receipt = typeof output.execution_id === 'string' ? outcomes?.[output.execution_id] : undefined
      if (status === 'unknown' && !receipt) return item
      return {
        ...item,
        details: {
          ...item.details,
          status: receipt?.status === 'succeeded' ? 'success' : 'error',
          durationMs: receipt?.duration_ms ?? null,
          output: { ...output, ...(receipt ?? { status: 'unknown', duration_ms: null }) },
        },
      }
    }
    if (status !== 'running' || errorSummary === undefined) return item
    const metadata = recordValue(item.step.metadata)
    const display = metadata.display
    return {
      ...item,
      details: { ...item.details, status: 'error', summary: errorSummary },
      step: {
        ...item.step,
        action: `Failed ${item.toolName}: ${errorSummary}`,
        metadata: {
          ...metadata,
          status: 'error',
          summary: errorSummary,
          ...(isPlainRecord(display) ? { display: { ...display, state: 'error', label: errorSummary } } : {}),
        },
      },
    }
  })
}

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
  mentions?: ChatMention[],
  clientUserMessageId?: string,
  images?: import('@/components/chat/chatTurnQueue').ChatImageAttachment[],
  files?: import('@/components/chat/chatTurnQueue').ChatFileAttachment[]
): ChatMessage => ({
  id: messageId,
  role: 'user',
  content: query,
  ...(clientUserMessageId ? { clientUserMessageId } : {}),
  mentions: mentions && mentions.length > 0 ? mentions : undefined,
  images: images && images.length > 0 ? images : undefined,
  files: files && files.length > 0 ? files : undefined,
  timestamp: new Date().toISOString(),
})

/** Strategist placeholder that streams thinking/answer until the turn commits. */
export const buildLoadingMessage = (messageId: number, thinkingStartTime: number): ChatMessage => ({
  id: messageId,
  role: 'strategist',
  content: '',
  timestamp: new Date(thinkingStartTime).toISOString(),
  isLoading: true,
  streamComplete: false,
  thinkingSteps: [],
  runTimeline: [],
  thinkingStartTime,
  document: null,
  attribution: null,
  liveEvidence: [],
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
    const timestamp = item.created_at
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

    const attributedAnswer = succeeded
      ? parseAttributedAnswer({
          document: item.document,
          attribution: item.attribution,
        })
      : null
    const artifacts =
      succeeded && attributedAnswer
        ? parseArtifactPayloadsForAnswer(item.artifacts ?? [], attributedAnswer)
        : []
    const proposalGroups = succeeded ? normalizeStoredProposalGroups(item.proposal_groups) : []
    const toolPermissions = succeeded ? normalizeStoredToolPermissions(item.tool_permissions) : []
    const questionTimeline: RunTimelineItem[] = toolPermissions.flatMap((permission) =>
      permission.toolName === 'ask_user_question'
        ? [{ kind: 'ask_question', callId: permission.callId, permission }]
        : []
    )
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
      answerItemId: attributedAnswer ? `${item.id}:persisted-answer` : undefined,
      answerRevealOrigin: attributedAnswer ? 'immediate' : undefined,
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
