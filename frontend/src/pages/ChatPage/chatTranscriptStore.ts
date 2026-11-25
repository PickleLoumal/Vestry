/**
 * Resident chat transcript store (VES-168 b-provider-store).
 *
 * The single source of truth for chat transcripts, lifted out of the
 * `ChatPage` reducer (which died on unmount) into a process-level store held by
 * {@link ChatStreamProvider}. Keyed by `sessionId`, each entry folds the live
 * WS event stream — and the active-chain replay — through the SAME projector +
 * effect applier, so navigating away no longer drops thinking steps and the
 * server-owned run keeps streaming into the store while the view is unmounted.
 *
 * Framework-agnostic on purpose: React binds via `useSyncExternalStore` over
 * {@link ChatTranscriptStore.subscribe} / {@link ChatTranscriptStore.getSnapshot}.
 */

import { LIVE_EVIDENCE_MARKER } from '@/components/widgets/answerMarkdown'
import { createLiveEvidenceIndex } from '@/components/widgets/liveEvidenceReferences'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import type { ChatFileAttachment, ChatImageAttachment } from '@/components/chat/chatTurnQueue'
import { annotateFailure } from '../../../../packages/telemetry/sentry'
import {
  isChatSessionAttentionEvent,
  isChatTerminalAttentionStatus,
} from '@/features/chat/sessionListLifecycle'
import { recordWebSocketProtocolError } from '@/lib/performanceMetrics'
import {
  type PostHocVerificationRecord,
  parsePostHocVerificationRecord,
} from '@/shared/api/posthocVerification'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import type {
  FinancialMissionUpdatedEvent,
  RuntimeEnvelope,
  RuntimeStreamEvent,
  ToolExecutionGroup,
} from '@/shared/api/streaming'
import type {
  AnalysisOutcomes,
  CanonicalChatNotification,
  ChatErrorNotification,
  ChatItemDeltaMessage,
  ChatThreadItem,
  ItemStartedMessage,
} from '@/shared/api/ws'
import {
  materializedEvidenceFromToolOutput,
  parseAttributedAnswer,
} from '@vestry/runtime-contracts'
import { projectPageMessage } from './chatMessageProjection'
import {
  type ChatPageAction,
  chatPageActions,
  chatPageReducer,
  createChatHistoryDraft,
  finishChatHistoryDraft,
  getChatHistoryClientMessage,
  getChatHistoryMessage,
  getChatHistoryMessageIndex,
  insertChatHistoryMessage,
  updateMessageById,
} from './chatPageReducer'
import {
  THROTTLE_INTERVAL_MS,
  buildLoadingMessage,
  buildUserMessage,
  createBatchedThrottle,
  normalizeStoredProposalGroups,
  proposalGroupFromToolOutput,
  runtimeEventToRunTimelineItems,
  toolPermissionFromRuntimeRequest,
  toolPermissionFromRuntimeResolved,
} from './chatStreamUtils'
import { type ChatMention, chatMentionFromPath } from './mentions/types'
import type { ProposalGroupView } from './proposals/types'
import { type TranscriptSequenceRanges, TranscriptSequences } from './transcriptSequences'
import type {
  AnswerRevealOrigin,
  ChatMessage,
  ContextWindowUsage,
  MessageFeedback,
  RunTimelineItem,
  ThinkingTimelineEvent,
  ToolActivityDetails,
} from './types'

export const CHAT_TRANSCRIPT_PROJECTION_VERSION = 9

export type TranscriptHydrationSource = 'pending' | 'events'

/** Immutable, view-facing slice exposed through `useSyncExternalStore`. */
export interface ChatHistoryPagination {
  beforeSequence: number | null
  hasMore: boolean
  isLoading: boolean
  error: string | null
}

export interface ChatSessionSnapshot {
  /** Sequence of the last change to the visible history boundary. */
  historyRevision: number
  historyPagination: ChatHistoryPagination
  messages: ChatMessage[]
  /** Last provider-observed usage for this session's active context window. */
  contextWindowUsage: ContextWindowUsage | null
  isProcessing: boolean
  /** True once the canonical event transcript is rebuilt or confirmed empty. */
  historyReady: boolean
  /** Terminal bootstrap failure; cached history may still be available. */
  historyError: string | null
  hydrationSource: TranscriptHydrationSource
  /** run_id of the in-flight turn (bound on `run_started`), else null. */
  activeRunId: string | null
  /** Terminal outcome of the most recently settled local observation. */
  lastRunOutcome: 'completed' | 'interrupted' | 'failed' | null
  /** Highest persisted attention event this client has actually rendered. */
  latestAttentionGlobalSeq: number
}

export const EMPTY_SESSION_SNAPSHOT: ChatSessionSnapshot = {
  historyRevision: 0,
  historyPagination: { beforeSequence: null, hasMore: false, isLoading: false, error: null },
  messages: [],
  contextWindowUsage: null,
  isProcessing: false,
  historyReady: false,
  historyError: null,
  hydrationSource: 'pending',
  activeRunId: null,
  lastRunOutcome: null,
  latestAttentionGlobalSeq: 0,
}

type DeferredThinking = {
  kind: 'deferred_thinking'
  itemId: string
  summary: string[]
  content: string[]
  completedAtMs: number | null
}
type PendingTimelineItem = RunTimelineItem | DeferredThinking

interface ActiveTurn {
  /** Bound on `run_started`; null while a locally-sent turn awaits its first event. */
  runId: string | null
  /** Local turn id for Stop targeting; null for a remote/resumed turn. */
  requestId: string | null
  loadingMessageId: number
  userMessageId?: number
  thinkingStartTime: number
  sidecarMaxSeq: number
  evidenceFrontierVersionByCall: Map<string, number>
  canonicalItems: Map<string, ChatThreadItem>
  itemFirstSequence: Map<string, number>
  timelineFirstSequence: Map<string, number>
  hasStartedThinking: boolean
  submittedPrompt?: string
  submittedMentions?: ChatMention[]
  submittedImages?: ChatImageAttachment[]
  submittedFiles?: ChatFileAttachment[]
  thinkingThrottle: {
    add: (chunk: ThinkingTimelineEvent) => void
    flush: () => void
  }
  timelineThrottle: {
    add: (item: PendingTimelineItem) => void
    flush: () => void
  }
  answerThrottle: { add: (action: ChatPageAction) => void; flush: () => void }
}

/** Drain every coalescing sink so the transcript matches the events applied. */
const flushTurnThrottles = (turn: ActiveTurn | null | undefined): void => {
  turn?.thinkingThrottle.flush()
  turn?.timelineThrottle.flush()
  turn?.answerThrottle.flush()
}

interface PendingSessionState {
  activeTurnId: string | null
  feedbackVotes: Record<string, MessageFeedback | null>
  proposalGroups: Record<string, ProposalGroupView[]>
  postHocVerifications: Record<string, PostHocVerificationRecord>
}

export interface ChatSessionStateMessage {
  active_tip_turn_id?: string | null
  active_turn_id?: string | null
  feedback_votes?: Record<string, 1 | -1>
  interactions?: Array<{
    interaction_id: string
    proposal_groups?: unknown[]
    posthoc_verification?: unknown
  }>
}

export type ChatTranscriptFrame =
  | {
      kind: 'canonical'
      notification: CanonicalChatNotification
      globalSeq: number
    }
  | { kind: 'sidecar'; envelope: RuntimeEnvelope }
  | {
      kind: 'protocol-failure'
      runId: string | null
      message: string
      globalSeq: number
    }

export interface ChatTranscriptReplica {
  threadId: string
  projectionVersion: number
  materializationId: string
  historyReady: boolean
  replaySeq: number
  snapshot: ChatSessionSnapshot
  runtime: {
    nextMessageId: number
    seenFrameKeys: TranscriptSequenceRanges
    seenThreadItemIds: Set<string>
    protocolFailedRunIds: Set<string>
    sessionState: ChatSessionStateMessage | null
    pendingSessionState: PendingSessionState | null
    turnRows: Map<string, number>
    detachedTurns: Map<
      string,
      Omit<ActiveTurn, 'thinkingThrottle' | 'timelineThrottle' | 'answerThrottle'>
    >
    activeRun: Omit<ActiveTurn, 'thinkingThrottle' | 'timelineThrottle' | 'answerThrottle'> | null
  }
}

interface EvidenceReadState {
  runId: string
  missing: Map<string, number>
  running: boolean
  retryEpoch: number
  failedVersion?: number
}

interface SessionRuntime {
  materializationId: string
  currentSequence: number
  detachedTurns: Map<string, ActiveTurn>
  turnRows: Map<string, number>
  nextMessageId: number
  replaying: boolean
  replayFrames: ChatTranscriptFrame[]
  replayFrameKeys: Set<string>
  seenFrameKeys: TranscriptSequences
  replaySeq: number
  sessionState: ChatSessionStateMessage | null
  seenThreadItemIds: Set<string>
  pendingSessionState: PendingSessionState | null
  activeRun: ActiveTurn | null
  protocolFailedRunIds: Set<string>
}

const transcriptFrameGlobalSeq = (frame: ChatTranscriptFrame): number =>
  frame.kind === 'sidecar' ? frame.envelope.globalSeq : frame.globalSeq

const transcriptFrameKey = (frame: ChatTranscriptFrame): string => {
  if (frame.kind === 'sidecar') return `sidecar:${frame.envelope.globalSeq}`
  if (frame.kind === 'protocol-failure') return `protocol-failure:${frame.globalSeq}`
  return `canonical:${frame.globalSeq}`
}

const canonicalNotificationRunId = (notification: CanonicalChatNotification): string =>
  'turn' in notification ? notification.turn.id : notification.turnId

type ChatSidecarEvent = Extract<
  RuntimeStreamEvent,
  {
    event:
      | 'work_update'
      | 'work_activity'
      | 'context_window_usage'
      | 'retrieval'
      | 'tool_permission_request'
      | 'tool_permission_resolved'
      | 'tool_result'
      | 'evidence_frontier_updated'
      | 'verification'
      | 'answer_document'
      | 'artifact'
  }
>

export interface ActiveRunMeta {
  runId: string | null
  requestId: string | null
  loadingMessageId: number
  userMessageId?: number
  hasStartedThinking: boolean
  submittedPrompt?: string
  submittedMentions?: ChatMention[]
  submittedImages?: ChatImageAttachment[]
  submittedFiles?: ChatFileAttachment[]
}

export interface StartLocalTurnInput {
  requestId: string
  query: string
  mentions?: ChatMention[]
  images?: ChatImageAttachment[]
  files?: ChatFileAttachment[]
}

const DEFAULT_MAX_SESSIONS = 4
// The empty item start never consumes this budget: the first meaningful delta
// paints immediately. Later accumulated snapshots coalesce to ~31fps, then
// flush synchronously at lifecycle boundaries so Markdown work stays bounded
// without making fast provider streams appear as one terminal replacement.
const RUN_TIMELINE_THROTTLE_MS = 32

const cloneThreadItem = (item: ChatThreadItem): ChatThreadItem => {
  switch (item.type) {
    case 'userMessage':
      return {
        ...item,
        content: item.content.map((content) => ({ ...content })),
      }
    case 'reasoning':
      return {
        ...item,
        summary: [...item.summary],
        content: [...item.content],
      }
    case 'fileChange':
      return {
        ...item,
        changes: item.changes.map((change) => ({ ...change })),
      }
    default:
      return { ...item }
  }
}

const canonicalToolDetailStatus = (
  status: 'inProgress' | 'completed' | 'failed' | 'declined'
): ToolActivityDetails['status'] =>
  status === 'inProgress' ? 'inProgress' : status === 'completed' ? 'success' : 'error'

/** Only consecutive complete display snapshots may replace one another.
 * Tool/permission updates can carry complementary fields and must all survive.
 */
const replacesPendingTimeline = (
  previous: PendingTimelineItem,
  next: PendingTimelineItem
): boolean =>
  (previous.kind === 'thinking' ||
    previous.kind === 'deferred_thinking' ||
    previous.kind === 'commentary') &&
  previous.kind === next.kind &&
  previous.itemId === next.itemId

export interface ChatReplayEffects {
  onDataChanged: (scope?: 'all') => void
  onFinancialMissionUpdated: (
    sessionId: string,
    mission: FinancialMissionUpdatedEvent['mission'],
    globalSeq: number,
    runId: string
  ) => void
  prepare: (isCurrent: () => boolean) => Promise<() => boolean>
}

export class ChatTranscriptStore {
  readonly projectionVersion = CHAT_TRANSCRIPT_PROJECTION_VERSION
  private readonly materializationEpoch = crypto.randomUUID()
  private materializationSequence = 0
  private buildingReplay = false
  private rows = new Map<
    string,
    {
      order: number[]
      byId: Map<number, ChatMessage>
      positions: Map<number, number>
      materialized: ChatMessage[] | null
    }
  >()
  private fullSnapshots = new Map<
    string,
    { source: ChatSessionSnapshot; snapshot: ChatSessionSnapshot }
  >()
  private pageSnapshots = new Map<
    string,
    { source: ChatSessionSnapshot; snapshot: ChatSessionSnapshot }
  >()
  private pageChanges = new Map<string, Set<number> | null>()
  private snapshots = new Map<string, ChatSessionSnapshot>()
  private runtimes = new Map<string, SessionRuntime>()
  private listeners = new Set<() => void>()
  private sessionListeners = new Map<string, Set<() => void>>()
  private activityListeners = new Set<() => void>()
  private publishedActivity = new Map<
    string,
    Pick<ChatSessionSnapshot, 'historyReady' | 'isProcessing'>
  >()
  private pendingSessions = new Set<string>()
  private lru: string[] = []
  private protectedSessionId: string | null = null
  private readonly createReplayEffects?: () => ChatReplayEffects
  private readonly onDataChanged?: (scope?: 'all') => void
  private readonly maxSessions: number
  private readonly onEvict?: (sessionId: string) => void
  private readonly onFinancialMissionUpdated?: (
    sessionId: string,
    mission: FinancialMissionUpdatedEvent['mission'],
    globalSeq: number,
    runId: string
  ) => void

  private readonly resolveEvidence?: (
    sessionId: string,
    runId: string,
    version: number,
    references: string[]
  ) => Promise<Record<string, MaterializedToolEvidence>>
  private evidenceReads = new WeakMap<SessionRuntime, Map<number, EvidenceReadState>>()

  constructor(
    options: {
      resolveEvidence?: ChatTranscriptStore['resolveEvidence']
      createReplayEffects?: () => ChatReplayEffects
      onDataChanged?: (scope?: 'all') => void
      maxSessions?: number
      onEvict?: (sessionId: string) => void
      onFinancialMissionUpdated?: (
        sessionId: string,
        mission: FinancialMissionUpdatedEvent['mission'],
        globalSeq: number,
        runId: string
      ) => void
    } = {}
  ) {
    this.resolveEvidence = options.resolveEvidence
    this.createReplayEffects = options.createReplayEffects
    this.onDataChanged = options.onDataChanged
    this.maxSessions = options.maxSessions ?? DEFAULT_MAX_SESSIONS
    this.onEvict = options.onEvict
    this.onFinancialMissionUpdated = options.onFinancialMissionUpdated
  }

  // ── External-store contract ──────────────────────────────────────────────

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }

  /** Notify only when this session's immutable snapshot changes. */
  subscribeSession = (sessionId: string, listener: () => void): (() => void) => {
    let previous = this.getInternalSnapshot(sessionId)
    const publish = () => {
      const next = this.getInternalSnapshot(sessionId)
      if (Object.is(previous, next)) return
      previous = next
      listener()
    }
    return this.listenSession(sessionId, publish)
  }

  private listenSession(sessionId: string, publish: () => void): () => void {
    let listeners = this.sessionListeners.get(sessionId)
    if (!listeners) {
      listeners = new Set()
      this.sessionListeners.set(sessionId, listeners)
    }
    listeners.add(publish)
    return () => {
      listeners.delete(publish)
      if (listeners.size === 0 && this.sessionListeners.get(sessionId) === listeners) {
        this.sessionListeners.delete(sessionId)
      }
    }
  }

  /** The sidebar's resident/fallback running-state selector, across all sessions. */
  subscribeSessionActivity = (listener: () => void): (() => void) => {
    this.activityListeners.add(listener)
    return () => {
      this.activityListeners.delete(listener)
    }
  }

  private getInternalSnapshot = (sessionId: string): ChatSessionSnapshot =>
    this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT

  /** Materialize only for consumers that explicitly need the entire history. */
  getSnapshot = (sessionId: string): ChatSessionSnapshot => {
    const source = this.getInternalSnapshot(sessionId)
    if (source === EMPTY_SESSION_SNAPSHOT) return source
    const cached = this.fullSnapshots.get(sessionId)
    if (cached?.source === source) return cached.snapshot
    const snapshot = { ...source }
    this.fullSnapshots.set(sessionId, { source, snapshot })
    return snapshot
  }

  /** Page metadata excludes streaming row content. Each visible row subscribes separately. */
  getMessage = (sessionId: string, messageId: number): ChatMessage | undefined =>
    this.buildingReplay
      ? getChatHistoryMessage(this.getInternalSnapshot(sessionId).messages, messageId)
      : this.rows.get(sessionId)?.byId.get(messageId)

  subscribeMessage = (sessionId: string, messageId: number, listener: () => void): (() => void) => {
    let previous = this.getMessage(sessionId, messageId)
    return this.listenSession(sessionId, () => {
      const next = this.getMessage(sessionId, messageId)
      if (next === previous) return
      previous = next
      listener()
    })
  }

  getPageSnapshot = (sessionId: string): ChatSessionSnapshot => {
    const source = this.getInternalSnapshot(sessionId)
    const cached = this.pageSnapshots.get(sessionId)
    if (cached?.source === source) return cached.snapshot
    const changes = this.pageChanges.get(sessionId)
    const rows = this.rows.get(sessionId)
    let messages = cached?.snapshot.messages
    if (!messages || changes == null || messages.length !== (rows?.order.length ?? 0)) {
      messages = rows ? rows.order.map((id) => projectPageMessage(rows.byId.get(id)!)) : []
    } else if (changes.size > 0) {
      for (const id of changes) {
        const index = rows?.positions.get(id)
        if (index === undefined) continue
        const before = messages[index]
        const next = projectPageMessage(rows!.byId.get(id)!, before)
        if (next === before) continue
        if (messages === cached?.snapshot.messages) messages = messages.slice()
        messages[index] = next
      }
    }
    const before = cached?.snapshot
    const unchanged =
      before &&
      messages === before.messages &&
      (Object.keys(source) as Array<keyof ChatSessionSnapshot>).every(
        (key) => key === 'messages' || source[key] === before[key]
      )
    const snapshot = unchanged ? before : copySessionSnapshot(source, { messages })
    this.pageSnapshots.set(sessionId, { source, snapshot })
    this.pageChanges.set(sessionId, new Set())
    return snapshot
  }

  subscribePage = (sessionId: string, listener: () => void): (() => void) => {
    let previous = this.getPageSnapshot(sessionId)
    return this.listenSession(sessionId, () => {
      const next = this.getPageSnapshot(sessionId)
      if (next === previous) return
      previous = next
      listener()
    })
  }

  private emit(): void {
    if (this.buildingReplay) return
    const changedSessions = this.pendingSessions
    this.pendingSessions = new Set()
    // Keep the global observation contract (including synchronous checkpoint
    // listeners). Narrow subscribers use the same publication boundary.
    for (const listener of this.listeners) {
      listener()
    }
    let activityChanged = false
    for (const sessionId of changedSessions) {
      for (const listener of this.sessionListeners.get(sessionId) ?? []) listener()
      const snapshot = this.snapshots.get(sessionId)
      const previous = this.publishedActivity.get(sessionId)
      if (!snapshot) {
        activityChanged = this.publishedActivity.delete(sessionId) || activityChanged
      } else if (
        !previous ||
        previous.historyReady !== snapshot.historyReady ||
        previous.isProcessing !== snapshot.isProcessing
      ) {
        this.publishedActivity.set(sessionId, {
          historyReady: snapshot.historyReady,
          isProcessing: snapshot.isProcessing,
        })
        activityChanged = true
      }
    }
    if (activityChanged) {
      for (const listener of this.activityListeners) listener()
    }
  }

  private setSnapshot(
    sessionId: string,
    snapshot: ChatSessionSnapshot,
    changedIds?: number[]
  ): void {
    let nextSnapshot = snapshot
    const previous = this.snapshots.get(sessionId)
    if (Object.is(previous, snapshot)) return
    if (!this.buildingReplay) {
      if (changedIds === undefined) {
        const messages = snapshot.messages
        const byId = new Map<number, ChatMessage>()
        const positions = new Map<number, number>()
        messages.forEach((row, index) => {
          if (!byId.has(row.id)) {
            byId.set(row.id, row)
            positions.set(row.id, index)
          }
        })
        this.rows.set(sessionId, {
          order: messages.map((row) => row.id),
          byId,
          positions,
          materialized: messages,
        })
        this.pageChanges.set(sessionId, null)
      } else if (this.pageChanges.get(sessionId) !== null) {
        const changes = this.pageChanges.get(sessionId) ?? new Set<number>()
        for (const id of changedIds) changes.add(id)
        this.pageChanges.set(sessionId, changes)
      }
      const rows = this.rows.get(sessionId)!
      // Internal metadata owns a live view; the public getter copies it before
      // returning, so already-returned arrays and rows remain immutable.
      nextSnapshot = copySessionSnapshot(snapshot, {})
      Object.defineProperty(nextSnapshot, 'messages', {
        enumerable: true,
        configurable: true,
        get: () => {
          rows.materialized ??= rows.order.map((id) => rows.byId.get(id)!)
          return rows.materialized
        },
      })
    }
    this.snapshots.set(sessionId, nextSnapshot)
    const runtime = this.runtimes.get(sessionId)
    if (runtime)
      runtime.materializationId = `${this.materializationEpoch}:${++this.materializationSequence}`
    this.pendingSessions.add(sessionId)
    if (!this.buildingReplay && this.resolveEvidence) {
      const ids =
        changedIds ??
        nextSnapshot.messages.filter((row) => row.evidenceFrontier).map((row) => row.id)
      for (const id of ids) queueMicrotask(() => this.hydrateEvidence(sessionId, id))
    }
  }

  resumeEvidenceReads(sessionId?: string): void {
    for (const id of sessionId === undefined ? this.runtimes.keys() : [sessionId]) {
      const runtime = this.runtimes.get(id)
      if (!runtime) continue
      for (const [messageId, state] of this.evidenceReads.get(runtime) ?? []) {
        state.retryEpoch++
        state.failedVersion = undefined
        this.hydrateEvidence(id, messageId)
      }
    }
  }

  private hydrateEvidence(sessionId: string, messageId: number): void {
    const runtime = this.runtimes.get(sessionId)
    const message = this.getMessage(sessionId, messageId)
    const frontier = message?.evidenceFrontier
    if (!runtime || !message || !frontier || !this.resolveEvidence) return
    let reads = this.evidenceReads.get(runtime)
    if (!reads) {
      reads = new Map()
      this.evidenceReads.set(runtime, reads)
    }
    let state = reads.get(messageId)
    if (!state || state.runId !== frontier.runId) {
      state = { runId: frontier.runId, missing: new Map(), running: false, retryEpoch: 0 }
      reads.set(messageId, state)
    }
    if (state.running || state.failedVersion === frontier.version) return
    const index = createLiveEvidenceIndex(message.liveEvidence ?? [])
    const wanted = new Set<string>()
    const collect = (value: unknown): void => {
      if (typeof value === 'string') {
        for (const match of value.matchAll(LIVE_EVIDENCE_MARKER))
          for (const ref of match[2].split(',')) wanted.add(ref.trim())
        for (const match of value.matchAll(/\]\((?:value|cite|fact):([^\s)]+)\)/g))
          for (const ref of match[1].split(',')) wanted.add(ref.trim())
      } else if (Array.isArray(value)) value.forEach(collect)
      else if (value && typeof value === 'object') Object.values(value).forEach(collect)
    }
    collect([message.content, message.runTimeline, message.toolPermissions])
    const references = [...wanted]
      .filter((ref) => !index.get(ref) && (state.missing.get(ref) ?? -1) < frontier.version)
      .slice(0, 128)
    if (!references.length) return
    state.running = true
    const retryEpoch = state.retryEpoch
    void this.resolveEvidence(sessionId, frontier.runId, frontier.version, references)
      .then((result) => {
        state.running = false
        if (this.runtimes.get(sessionId) !== runtime) return
        const current = this.getMessage(sessionId, messageId)
        if (current?.evidenceFrontier?.runId !== frontier.runId) return
        for (const ref of references) {
          if (!Object.hasOwn(result, ref)) state.missing.set(ref, frontier.version)
        }
        this.dispatch(
          sessionId,
          chatPageActions.upsertLiveEvidence(
            messageId,
            Object.entries(result).map(([reference, evidence]) => ({
              ...evidence,
              references: [reference],
            }))
          )
        )
        this.hydrateEvidence(sessionId, messageId)
      })
      .catch((error) => {
        state.running = false
        annotateFailure(
          error,
          'chat.evidence.resolve',
          { session_id: sessionId, run_id: frontier.runId },
          { references }
        )
        if (this.runtimes.get(sessionId) !== runtime) return
        if (state.retryEpoch === retryEpoch) state.failedVersion = frontier.version
        this.hydrateEvidence(sessionId, messageId)
      })
  }

  // ── Internal helpers ─────────────────────────────────────────────────────

  private ensure(sessionId: string): SessionRuntime {
    let runtime = this.runtimes.get(sessionId)
    if (!runtime) {
      runtime = {
        materializationId: `${this.materializationEpoch}:${++this.materializationSequence}`,
        currentSequence: 0,
        detachedTurns: new Map(),
        turnRows: new Map(),
        nextMessageId: 1,
        replaying: false,
        replayFrames: [],
        replayFrameKeys: new Set(),
        seenFrameKeys: new TranscriptSequences(),
        replaySeq: 0,
        sessionState: null,
        seenThreadItemIds: new Set(),
        pendingSessionState: null,
        activeRun: null,
        protocolFailedRunIds: new Set(),
      }
      this.runtimes.set(sessionId, runtime)
      this.setSnapshot(sessionId, { ...EMPTY_SESSION_SNAPSHOT })
    }
    this.touch(sessionId)
    return runtime
  }

  private patch(sessionId: string, partial: Partial<ChatSessionSnapshot>): void {
    const current = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
    if (
      (Object.keys(partial) as Array<keyof ChatSessionSnapshot>).every((key) =>
        Object.is(current[key], partial[key])
      )
    ) {
      return
    }
    this.setSnapshot(
      sessionId,
      copySessionSnapshot(current, partial),
      'messages' in partial ? undefined : []
    )
  }

  private touch(sessionId: string): void {
    const index = this.lru.indexOf(sessionId)
    if (index >= 0) {
      this.lru.splice(index, 1)
    }
    this.lru.push(sessionId)
    this.evictIfNeeded()
  }

  private evictIfNeeded(): void {
    while (this.lru.length > this.maxSessions) {
      const candidate = this.lru.find(
        (id) => id !== this.protectedSessionId && !this.runtimes.get(id)?.activeRun // never evict a running turn
      )
      if (!candidate) {
        return
      }
      this.lru = this.lru.filter((id) => id !== candidate)
      this.runtimes.delete(candidate)
      this.snapshots.delete(candidate)
      this.rows.delete(candidate)
      this.fullSnapshots.delete(candidate)
      this.pageSnapshots.delete(candidate)
      this.pageChanges.delete(candidate)
      this.pendingSessions.add(candidate)
      this.onEvict?.(candidate)
    }
  }

  /** Mark the active session so the LRU never evicts it. */
  setActiveSession(sessionId: string): void {
    this.protectedSessionId = sessionId
    this.ensure(sessionId)
    this.emit()
  }

  // ── Message-id allocation + dispatch ─────────────────────────────────────

  allocateMessageId(sessionId: string): number {
    const runtime = this.ensure(sessionId)
    const id = runtime.nextMessageId
    runtime.nextMessageId += 1
    return id
  }

  /** Apply a reducer action to a session's transcript (structural-sharing aware). */
  dispatch(sessionId: string, action: ChatPageAction): void {
    if (this.reduce(sessionId, action)) this.emit()
  }

  private dispatchSilent(sessionId: string, action: ChatPageAction): void {
    this.reduce(sessionId, action)
  }

  private reduce(sessionId: string, action: ChatPageAction): boolean {
    const current = this.getInternalSnapshot(sessionId)
    const rows = this.rows.get(sessionId)
    if (
      !this.buildingReplay &&
      rows &&
      'messageId' in action &&
      action.type !== 'remove_message' &&
      action.type !== 'remove_loading_message'
    ) {
      const previous = rows.byId.get(action.messageId)
      if (!previous) return false
      const next = chatPageReducer([previous], action)[0]!
      if (next === previous) return false
      rows.byId.set(action.messageId, next)
      rows.materialized = null
      this.setSnapshot(sessionId, copySessionSnapshot(current, {}), [action.messageId])
      return true
    }
    const messages = current.messages
    const next = chatPageReducer(messages, action)
    if (next === messages) return false
    this.setSnapshot(sessionId, copySessionSnapshot(current, { messages: next }))
    return true
  }

  private makeThrottle(sessionId: string, loadingMessageId: number) {
    return createBatchedThrottle<ThinkingTimelineEvent>((chunks) => {
      this.dispatch(sessionId, chatPageActions.appendThinkingChunks(loadingMessageId, chunks))
    }, THROTTLE_INTERVAL_MS)
  }

  private makeTimelineThrottle(sessionId: string, loadingMessageId: number) {
    const throttle = createBatchedThrottle<PendingTimelineItem>(
      (pending) => {
        const items: RunTimelineItem[] = pending.map((item) =>
          item.kind === 'deferred_thinking'
            ? {
                kind: 'thinking',
                itemId: item.itemId,
                text: [...item.summary, ...item.content].filter(Boolean).join('\n\n'),
                completedAtMs: item.completedAtMs,
              }
            : item
        )
        // Publish the legacy reasoning field with the timeline, not per token.
        // Otherwise useSyncExternalStore observes a new message for every delta
        // even though the visible timeline is nominally coalesced.
        const latestThinking = items.reduce<
          Extract<RunTimelineItem, { kind: 'thinking' }> | undefined
        >((latest, item) => (item.kind === 'thinking' ? item : latest), undefined)
        if (latestThinking?.kind === 'thinking') {
          this.dispatchSilent(
            sessionId,
            chatPageActions.setReasoningText(loadingMessageId, latestThinking.text)
          )
        }
        this.dispatch(sessionId, chatPageActions.upsertRunTimelineItems(loadingMessageId, items))
      },
      RUN_TIMELINE_THROTTLE_MS,
      replacesPendingTimeline
    )
    return {
      flush: throttle.flush,
      add: (item: PendingTimelineItem) => {
        const runtime = this.runtimes.get(sessionId)
        const run =
          runtime?.activeRun?.loadingMessageId === loadingMessageId
            ? runtime.activeRun
            : [...(runtime?.detachedTurns.values() ?? [])].find(
                (turn) => turn.loadingMessageId === loadingMessageId
              )
        const key = 'itemId' in item ? item.itemId : 'callId' in item ? item.callId : null
        if (run && key && !run.timelineFirstSequence.has(key)) {
          run.timelineFirstSequence.set(
            key,
            run.itemFirstSequence.get(key) ?? runtime?.currentSequence ?? 0
          )
        }
        throttle.add(item)
      },
    }
  }

  private makeAnswerThrottle(sessionId: string) {
    // At most one subsequent target per display-sized interval. The leading
    // text and lifecycle boundaries are immediate; reveal animation is unchanged.
    return createBatchedThrottle<ChatPageAction>(
      (actions) => {
        for (const action of actions) this.dispatchSilent(sessionId, action)
        this.emit()
      },
      16,
      (previous, next) =>
        previous.type === 'set_canonical_assistant_item' &&
        next.type === 'set_canonical_assistant_item' &&
        previous.itemId === next.itemId
    )
  }

  // ── Turn lifecycle ───────────────────────────────────────────────────────

  startLocalTurn(
    sessionId: string,
    input: StartLocalTurnInput
  ): { loadingMessageId: number; userMessageId: number } {
    const runtime = this.ensure(sessionId)
    // A new turn supersedes any stale local turn machinery without killing the
    // server run (serialized server-side); flush its throttle defensively.
    flushTurnThrottles(runtime.activeRun)

    const userMessageId = this.allocateMessageId(sessionId)
    const loadingMessageId = this.allocateMessageId(sessionId)
    const thinkingStartTime = Date.now()

    this.dispatchSilent(
      sessionId,
      chatPageActions.appendUserMessage(
        buildUserMessage(
          userMessageId,
          input.query,
          input.mentions,
          input.requestId,
          input.images,
          input.files
        )
      )
    )
    this.dispatchSilent(
      sessionId,
      chatPageActions.appendLoadingMessage(buildLoadingMessage(loadingMessageId, thinkingStartTime))
    )

    runtime.activeRun = {
      runId: null,
      requestId: input.requestId,
      loadingMessageId,
      userMessageId,
      thinkingStartTime,
      sidecarMaxSeq: 0,
      evidenceFrontierVersionByCall: new Map(),
      canonicalItems: new Map(),
      itemFirstSequence: new Map(),
      timelineFirstSequence: new Map(),
      hasStartedThinking: false,
      submittedPrompt: input.query,
      submittedMentions: input.mentions,
      submittedImages: input.images,
      submittedFiles: input.files,
      thinkingThrottle: this.makeThrottle(sessionId, loadingMessageId),
      timelineThrottle: this.makeTimelineThrottle(sessionId, loadingMessageId),
      answerThrottle: this.makeAnswerThrottle(sessionId),
    }
    this.patch(sessionId, { isProcessing: true, lastRunOutcome: null })
    this.emit()
    return { loadingMessageId, userMessageId }
  }

  /**
   * Append a distinct steering item to the active turn before transport. The
   * canonical user item later accepts this exact item by client identity rather
   * than becoming another top-level transcript message.
   */
  stageLocalSteer(sessionId: string, input: StartLocalTurnInput, targetTurnId: string): number {
    const runtime = this.ensure(sessionId)
    const current = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
    const existingOwner = current.messages.find((message) =>
      message.runTimeline?.some(
        (item) =>
          item.kind === 'steering_user_message' &&
          (item.clientUserMessageId ?? item.itemId) === input.requestId
      )
    )
    if (existingOwner) return existingOwner.id

    let owner: ChatMessage | undefined
    for (let index = current.messages.length - 1; index >= 0; index -= 1) {
      const candidate = current.messages[index]
      if (
        candidate?.role === 'strategist' &&
        (candidate.interactionId === targetTurnId ||
          (candidate.isLoading && candidate.id === runtime.activeRun?.loadingMessageId))
      ) {
        owner = candidate
        break
      }
    }
    if (!owner) return -1

    this.dispatchSilent(
      sessionId,
      chatPageActions.upsertRunTimelineItem(owner.id, {
        kind: 'steering_user_message',
        itemId: input.requestId,
        targetTurnId,
        clientUserMessageId: input.requestId,
        content: input.query,
        mentions: input.mentions,
        images: input.images,
        files: input.files,
        timestamp: new Date().toISOString(),
        status: 'pending',
      })
    )
    this.emit()
    return owner.id
  }

  /** Remove only an unaccepted optimistic steering item after request failure. */
  rejectLocalSteer(sessionId: string, clientUserMessageId: string): void {
    const current = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
    let changed = false
    const messages = current.messages
      .filter((message) => {
        const keep = message.clientUserMessageId !== clientUserMessageId
        changed ||= !keep
        return keep
      })
      .map((message) => {
        const runTimeline = message.runTimeline?.filter((item) => {
          const keep =
            item.kind !== 'steering_user_message' ||
            (item.clientUserMessageId ?? item.itemId) !== clientUserMessageId
          changed ||= !keep
          return keep
        })
        return runTimeline?.length === message.runTimeline?.length
          ? message
          : { ...message, runTimeline }
      })
    if (!changed) return
    this.patch(sessionId, { messages })
    this.emit()
  }

  /**
   * Codex's interrupt fallback settles a locally in-progress turn when the
   * server reports that no active turn exists. No synthetic terminal item or
   * cancellation copy is added; this only reconciles stale client state.
   */
  reconcileMissingActiveTurn(sessionId: string, expectedTurnId: string): boolean {
    const run = this.runtimes.get(sessionId)?.activeRun
    if (!run) return false
    if (expectedTurnId && run.runId && run.runId !== expectedTurnId) return false
    this.finalizeTurn(sessionId, 'interrupted')
    return true
  }

  /** Snapshot of the active turn for Stop / prompt-restore (no mutation). */
  peekActiveRun(sessionId: string): ActiveRunMeta | null {
    const run = this.runtimes.get(sessionId)?.activeRun
    if (!run) {
      return null
    }
    return {
      runId: run.runId,
      requestId: run.requestId,
      loadingMessageId: run.loadingMessageId,
      userMessageId: run.userMessageId,
      hasStartedThinking: run.hasStartedThinking,
      submittedPrompt: run.submittedPrompt,
      submittedMentions: run.submittedMentions,
      submittedImages: run.submittedImages,
      submittedFiles: run.submittedFiles,
    }
  }

  /** Settle a known turn/start request failure without inventing a server terminal. */
  rejectLocalTurn(sessionId: string, message: string): void {
    const runtime = this.runtimes.get(sessionId)
    const run = runtime?.activeRun
    if (!runtime || !run) return
    flushTurnThrottles(run)
    this.dispatchSilent(
      sessionId,
      chatPageActions.commitAssistantError(run.loadingMessageId, message)
    )
    this.finalizeTurn(sessionId, 'failed')
  }

  private applyThreadItemSilent(
    sessionId: string,
    runtime: SessionRuntime,
    message: ItemStartedMessage
  ): boolean {
    if (message.item.type !== 'userMessage') return false
    const item = message.item
    const timestamp = new Date(message.startedAtMs).toISOString()
    if (runtime.seenThreadItemIds.has(item.id)) return false
    runtime.seenThreadItemIds.add(item.id)

    const text = item.content
      .filter((item): item is Extract<typeof item, { type: 'text' }> => item.type === 'text')
      .map((item) => item.text)
      .filter((value) => value.trim())
      .join('\n')
    const mentions: ChatMention[] = item.content
      .filter((item): item is Extract<typeof item, { type: 'mention' }> => item.type === 'mention')
      .map((item) => chatMentionFromPath(item.name, item.path))
      .filter((mention): mention is ChatMention => mention !== null)
    const images: ChatImageAttachment[] = message.item.content
      .filter((item): item is Extract<typeof item, { type: 'image' }> => item.type === 'image')
      .map((item, index) => ({
        id: item.id || `${message.item.id}:image:${index}`,
        name: item.name || `Image ${index + 1}`,
        detail: item.detail ?? 'high',
        mediaType: item.mediaType,
        sourceId: item.sourceId,
        relativePath: item.relativePath,
        sha256: item.sha256,
        byteLength: item.byteLength,
        contentHref: item.contentHref,
      }))
    const files: ChatFileAttachment[] = message.item.content
      .filter((item): item is Extract<typeof item, { type: 'file' }> => item.type === 'file')
      .map((item) => ({
        id: item.id,
        name: item.name,
        mediaType: item.mediaType,
        sourceId: item.sourceId,
        relativePath: item.relativePath,
        sha256: item.sha256,
        byteLength: item.byteLength,
        contentHref: item.contentHref,
      }))
    if (!text && mentions.length === 0 && images.length === 0 && files.length === 0) return false

    const current = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
    const activeRun = runtime.activeRun
    const canonicalContent =
      text || mentions.map((mention) => `@${mention.label_snapshot}`).join(' ')
    let steeringMatch:
      | {
          owner: ChatMessage
          item: Extract<RunTimelineItem, { kind: 'steering_user_message' }>
        }
      | undefined
    for (const candidate of activeRun
      ? [getChatHistoryMessage(current.messages, activeRun.loadingMessageId)]
      : []) {
      if (candidate?.role !== 'strategist') continue
      for (
        let itemIndex = (candidate.runTimeline?.length ?? 0) - 1;
        itemIndex >= 0;
        itemIndex -= 1
      ) {
        const item = candidate.runTimeline?.[itemIndex]
        if (item?.kind !== 'steering_user_message' || item.status !== 'pending') continue
        const clientIdentityMatches =
          message.item.clientId != null && item.clientUserMessageId === message.item.clientId
        const contentMatches = item.content.trim() === canonicalContent.trim()
        if (clientIdentityMatches || contentMatches) {
          steeringMatch = { owner: candidate, item }
          break
        }
      }
    }
    if (steeringMatch) {
      this.dispatchSilent(
        sessionId,
        chatPageActions.upsertRunTimelineItem(steeringMatch.owner.id, {
          kind: 'steering_user_message',
          itemId: steeringMatch.item.itemId,
          targetTurnId: message.turnId,
          clientUserMessageId:
            steeringMatch.item.clientUserMessageId ?? message.item.clientId ?? undefined,
          serverUserMessageId: message.item.id,
          content: canonicalContent,
          mentions: mentions.length > 0 ? mentions : undefined,
          images: images.length > 0 ? images : undefined,
          files: files.length > 0 ? files : undefined,
          timestamp,
          status: 'accepted',
        })
      )
      return true
    }
    const clientId = message.item.clientId
    const localMessage = clientId
      ? getChatHistoryClientMessage(current.messages, clientId)
      : undefined
    if (localMessage) {
      const messages = updateMessageById(current.messages, localMessage.id, (row) => ({
        ...row,
        content: canonicalContent,
        mentions: mentions.length > 0 ? mentions : undefined,
        images: images.length > 0 ? images : undefined,
        files: files.length > 0 ? files : undefined,
        interactionId: message.turnId,
        timestamp,
      }))
      if (activeRun?.requestId === item.clientId) activeRun.runId = message.turnId
      this.patch(sessionId, { messages, ...(activeRun ? { activeRunId: message.turnId } : {}) })
      return true
    }

    const isSteeringMessage = activeRun?.userMessageId !== undefined
    if (isSteeringMessage && activeRun) {
      this.dispatchSilent(
        sessionId,
        chatPageActions.upsertRunTimelineItem(activeRun.loadingMessageId, {
          kind: 'steering_user_message',
          itemId: message.item.clientId ?? message.item.id,
          targetTurnId: message.turnId,
          clientUserMessageId: message.item.clientId ?? undefined,
          serverUserMessageId: message.item.id,
          content: text || mentions.map((mention) => `@${mention.label_snapshot}`).join(' '),
          mentions: mentions.length > 0 ? mentions : undefined,
          images: images.length > 0 ? images : undefined,
          files: files.length > 0 ? files : undefined,
          timestamp,
          status: 'accepted',
        })
      )
      return true
    }

    const messageId = this.allocateMessageId(sessionId)
    const committed = {
      ...buildUserMessage(
        messageId,
        text || mentions.map((mention) => `@${mention.label_snapshot}`).join(' '),
        mentions,
        message.item.clientId ?? undefined,
        images,
        files
      ),
      interactionId: message.turnId,
      timestamp,
    }
    const loadingId = runtime.turnRows.get(message.turnId) ?? activeRun?.loadingMessageId
    const insertAt =
      loadingId === undefined ? undefined : getChatHistoryMessageIndex(current.messages, loadingId)
    const messages = insertChatHistoryMessage(current.messages, committed, insertAt)
    if (activeRun) activeRun.userMessageId = messageId
    this.patch(sessionId, { messages })
    return true
  }

  // ── Canonical replay ─────────────────────────────────────────────────────

  beginReplay(sessionId: string, historyRevision?: number): void {
    const currentRevision = this.getInternalSnapshot(sessionId).historyRevision
    const runtime = historyRevision !== undefined && historyRevision > currentRevision
      ? this.resetRuntime(sessionId)
      : this.ensure(sessionId)
    if (runtime.replaying && historyRevision === undefined) return
    runtime.pendingSessionState = null
    runtime.replaying = true
    runtime.replayFrames = []
    runtime.replayFrameKeys.clear()
    runtime.seenThreadItemIds.clear()
    this.patch(sessionId, {
      historyReady: false,
      historyError: null,
      ...(historyRevision === undefined ? {} : { historyRevision }),
      historyPagination: EMPTY_SESSION_SNAPSHOT.historyPagination,
      hydrationSource: 'pending',
    })
    this.emit()
  }

  failReplay(sessionId: string, message: string, settleActiveRun = false): void {
    const runtime = this.ensure(sessionId)
    runtime.replaying = false
    runtime.replayFrames = []
    runtime.replayFrameKeys.clear()
    if (settleActiveRun) this.finalizeTurn(sessionId, 'failed', false)
    this.patch(sessionId, { historyError: message })
    this.emit()
  }

  completeReplay(sessionId: string, seq: number): void {
    for (const step of this.replaySteps(sessionId, seq)) {
      void step
      /* synchronous reference path */
    }
  }

  /** Offline restoration of inputs recorded at the failed replay boundary. */
  static async replayDiagnostic(failure: {
    identity: { session_id: string; seq: number }
    inputs: { frames: ChatTranscriptFrame[]; snapshot: ChatSessionSnapshot;
      pendingSessionState: PendingSessionState | null; sessionState: ChatSessionStateMessage | null }
  }): Promise<void> {
    const store = new ChatTranscriptStore()
    const { session_id: sessionId, seq } = failure.identity
    Object.assign(store.ensure(sessionId), {
      replaying: true, replayFrames: failure.inputs.frames,
      pendingSessionState: failure.inputs.pendingSessionState,
      sessionState: failure.inputs.sessionState,
    })
    store.snapshots.set(sessionId, failure.inputs.snapshot)
    try {
      await store.completeReplayAsync(sessionId, seq)
    } finally {
      store.clearAll()
    }
  }

  /** Build off-store so task yields cannot expose a partially reconstructed turn. */
  async completeReplayAsync(
    sessionId: string,
    seq: number,
    isCurrent: () => boolean = () => true
  ): Promise<boolean> {
    const source = this.ensure(sessionId)
    if (!source.replaying) {
      this.completeReplay(sessionId, seq)
      return true
    }
    const frames = source.replayFrames
    const valid = () =>
      isCurrent() &&
      this.runtimes.get(sessionId) === source &&
      source.replaying &&
      source.replayFrames === frames
    const preparedEffects = this.createReplayEffects?.()
    const effects: (() => void)[] = []
    const staging = new ChatTranscriptStore({
      onDataChanged:
        preparedEffects?.onDataChanged ??
        ((scope) => effects.push(() => this.onDataChanged?.(scope))),
      onFinancialMissionUpdated:
        preparedEffects?.onFinancialMissionUpdated ??
        ((...args) => effects.push(() => this.onFinancialMissionUpdated?.(...args))),
    })
    flushTurnThrottles(source.activeRun)
    const staged = staging.ensure(sessionId)
    Object.assign(staged, {
      replaying: true,
      replayFrames: [...frames],
      pendingSessionState: source.pendingSessionState,
      sessionState: source.sessionState,
    })
    staging.snapshots.set(sessionId, this.getInternalSnapshot(sessionId))
    let count = 0
    let deadline = performance.now() + 8
    try {
      for (const step of staging.replaySteps(sessionId, seq)) {
        void step
        if (++count < 200 && performance.now() < deadline) continue
        // A task boundary, rather than a microtask, allows input and painting.
        await new Promise<void>((resolve) => setTimeout(resolve, 0))
        if (!valid()) return false
        count = 0
        deadline = performance.now() + 8
      }
    } catch (error) {
      annotateFailure(error, 'chat.transcript.replay', { session_id: sessionId, seq, failed_seq: staged.currentSequence }, {
        frames, snapshot: this.getInternalSnapshot(sessionId),
        pendingSessionState: source.pendingSessionState, sessionState: source.sessionState,
      })
      throw error
    }
    if (!valid()) return false
    if (preparedEffects) {
      while (true) {
        const commitEffects = await preparedEffects.prepare(valid)
        if (!valid()) return false
        if (commitEffects()) break
      }
    }
    // Transfer the isolated state without cloning the whole transcript twice.
    // Throttles capture their store, so rebind the surviving live turn on commit.
    if (staged.activeRun) {
      staged.activeRun.thinkingThrottle = this.makeThrottle(
        sessionId,
        staged.activeRun.loadingMessageId
      )
      staged.activeRun.timelineThrottle = this.makeTimelineThrottle(
        sessionId,
        staged.activeRun.loadingMessageId
      )
      staged.activeRun.answerThrottle = this.makeAnswerThrottle(sessionId)
    }
    for (const turn of staged.detachedTurns.values()) {
      turn.thinkingThrottle = this.makeThrottle(sessionId, turn.loadingMessageId)
      turn.timelineThrottle = this.makeTimelineThrottle(sessionId, turn.loadingMessageId)
      turn.answerThrottle = this.makeAnswerThrottle(sessionId)
    }
    this.runtimes.set(sessionId, staged)
    this.setSnapshot(sessionId, staging.getSnapshot(sessionId))
    this.emit()
    for (const effect of effects) effect()
    return true
  }

  private *replaySteps(sessionId: string, seq: number): Generator<void> {
    const runtime = this.ensure(sessionId)
    runtime.replaySeq = Math.max(runtime.replaySeq, seq)
    if (!runtime.replaying) {
      // Warm reconnect (no `beginReplay`): any missed events were ingested live
      // onto the existing transcript — there is nothing to rebuild, and we must
      // NOT reset `messages` (that would wipe an optimistic in-flight turn).
      if (this.getInternalSnapshot(sessionId).historyError) {
        this.patch(sessionId, { historyError: null })
        this.emit()
      }
      return
    }
    runtime.replaying = false
    this.buildingReplay = true
    const frames = runtime.replayFrames.sort(
      (left, right) => transcriptFrameGlobalSeq(left) - transcriptFrameGlobalSeq(right)
    )
    runtime.replayFrames = []
    runtime.replayFrameKeys.clear()
    runtime.seenFrameKeys = new TranscriptSequences()
    runtime.replaySeq = seq
    let replayAttentionSeq = 0
    flushTurnThrottles(runtime.activeRun)
    runtime.activeRun = null
    runtime.nextMessageId = 1
    runtime.seenThreadItemIds.clear()
    runtime.protocolFailedRunIds.clear()
    runtime.turnRows.clear()
    runtime.detachedTurns.clear()
    this.patch(sessionId, {
      messages: createChatHistoryDraft(),
      contextWindowUsage: null,
      historyReady: false,
      hydrationSource: 'events',
      isProcessing: false,
      activeRunId: null,
      lastRunOutcome: null,
      latestAttentionGlobalSeq: 0,
    })
    for (const frame of frames) {
      yield
      runtime.seenFrameKeys.add(transcriptFrameKey(frame))
      if (
        (frame.kind === 'sidecar' && isChatSessionAttentionEvent(frame.envelope.event.event)) ||
        (frame.kind === 'canonical' &&
          frame.notification.type === 'turn/completed' &&
          isChatTerminalAttentionStatus(frame.notification.turn.status))
      ) {
        replayAttentionSeq = Math.max(replayAttentionSeq, transcriptFrameGlobalSeq(frame))
      }
      if (frame.kind === 'canonical') {
        if (runtime.protocolFailedRunIds.has(canonicalNotificationRunId(frame.notification))) {
          continue
        }
        runtime.currentSequence = frame.globalSeq
        this.applyCanonicalSilent(sessionId, runtime, frame.notification, 'immediate')
      } else if (frame.kind === 'sidecar') {
        if (runtime.protocolFailedRunIds.has(frame.envelope.event.run_id)) continue
        this.projectSidecarEnvelope(sessionId, runtime, frame.envelope, 'immediate')
      } else {
        this.applyProtocolFailureSilent(sessionId, runtime, frame.runId, frame.message)
      }
    }

    // `turn/started` in replay reconstructs the existing strategist row, while
    // session state is the authority on whether that same turn is still live.
    // Preserve the reconstructed runtime when the identities agree; clearing
    // it here would make applyPendingSessionState append a duplicate Working
    // row for the very same turn. A replay-only tail that is not authoritative
    // must be settled so its clock cannot keep running forever.
    const replayedRuntime = this.ensure(sessionId)
    flushTurnThrottles(replayedRuntime.activeRun)
    const authoritativeActiveTurnId = replayedRuntime.pendingSessionState?.activeTurnId ?? null
    if (replayedRuntime.activeRun?.runId !== authoritativeActiveTurnId) {
      if (replayedRuntime.activeRun) {
        this.dispatchSilent(
          sessionId,
          chatPageActions.markStreamComplete(replayedRuntime.activeRun.loadingMessageId)
        )
      }
      if (replayedRuntime.activeRun?.runId) {
        replayedRuntime.detachedTurns.set(
          replayedRuntime.activeRun.runId,
          replayedRuntime.activeRun
        )
      }
      replayedRuntime.activeRun = null
    }
    this.patch(sessionId, {
      historyReady: true,
      historyError: null,
      isProcessing: replayedRuntime.activeRun !== null,
      activeRunId: replayedRuntime.activeRun?.runId ?? null,
      latestAttentionGlobalSeq: replayAttentionSeq,
    })
    this.applyPendingSessionState(sessionId)
    const replayMessages = finishChatHistoryDraft(this.getInternalSnapshot(sessionId).messages)
    this.buildingReplay = false
    this.patch(sessionId, { messages: replayMessages })
    this.emit()
  }

  private resetRuntime(sessionId: string): SessionRuntime {
    const previous = this.runtimes.get(sessionId)
    if (previous) {
      flushTurnThrottles(previous.activeRun)
      for (const turn of previous.detachedTurns.values()) flushTurnThrottles(turn)
      this.runtimes.delete(sessionId)
    }
    return this.ensure(sessionId)
  }

  /** Reset a session to empty (new session / cleared conversation). */
  reset(sessionId: string): void {
    this.resetRuntime(sessionId)
    this.patch(sessionId, { historyReady: true, hydrationSource: 'events' })
    this.emit()
  }

  /** Drop every cached transcript. Used when the authenticated data owner changes. */
  clearAll(): void {
    for (const runtime of this.runtimes.values()) {
      flushTurnThrottles(runtime.activeRun)
    }
    for (const sessionId of this.snapshots.keys()) this.pendingSessions.add(sessionId)
    this.snapshots.clear()
    this.rows.clear()
    this.fullSnapshots.clear()
    this.pageSnapshots.clear()
    this.pageChanges.clear()
    this.runtimes.clear()
    this.lru = []
    this.protectedSessionId = null
    this.emit()
  }

  // ── Session-state sidecar (mutable answer-state hydration) ───────────────

  applySessionState(sessionId: string, message: ChatSessionStateMessage): void {
    const runtime = this.ensure(sessionId)
    runtime.sessionState = structuredClone(message)
    const feedbackVotes: Record<string, MessageFeedback | null> = {}
    for (const [interactionId, vote] of Object.entries(message.feedback_votes ?? {})) {
      feedbackVotes[interactionId] = vote === 1 ? 'up' : vote === -1 ? 'down' : null
    }
    const proposalGroups: Record<string, ProposalGroupView[]> = {}
    const postHocVerifications: Record<string, PostHocVerificationRecord> = {}
    for (const interaction of message.interactions ?? []) {
      if (Array.isArray(interaction.proposal_groups) && interaction.proposal_groups.length > 0) {
        const normalized = normalizeStoredProposalGroups(interaction.proposal_groups)
        if (normalized.length > 0) {
          proposalGroups[interaction.interaction_id] = normalized
        }
      }
      if (interaction.posthoc_verification != null) {
        const record = parsePostHocVerificationRecord(interaction.posthoc_verification)
        if (record.result.interactionId === interaction.interaction_id) {
          postHocVerifications[interaction.interaction_id] = record
        }
      }
    }

    const pending: PendingSessionState = {
      activeTurnId: message.active_turn_id ?? null,
      feedbackVotes,
      proposalGroups,
      postHocVerifications,
    }
    const snapshot = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
    if (snapshot.historyReady) {
      this.applyReadySessionState(sessionId, pending)
    } else {
      // Buffer until the transcript is hydrated, then re-apply (idempotent).
      runtime.pendingSessionState = pending
    }
  }

  private applyPendingSessionState(sessionId: string): void {
    const runtime = this.runtimes.get(sessionId)
    const pending = runtime?.pendingSessionState
    if (!runtime || !pending) {
      return
    }
    runtime.pendingSessionState = null
    this.applyReadySessionState(sessionId, pending, false)
  }

  private applyReadySessionState(
    sessionId: string,
    pending: PendingSessionState,
    emit = true
  ): void {
    const runtime = this.ensure(sessionId)
    if (pending.activeTurnId && !runtime.protocolFailedRunIds.has(pending.activeTurnId)) {
      this.ensureCanonicalTurn(sessionId, runtime, pending.activeTurnId)
    } else {
      flushTurnThrottles(runtime.activeRun)
      if (runtime.activeRun?.runId)
        runtime.detachedTurns.set(runtime.activeRun.runId, runtime.activeRun)
      runtime.activeRun = null
      this.patch(sessionId, { isProcessing: false, activeRunId: null })
    }
    this.dispatchSilent(sessionId, chatPageActions.mergeSessionState(pending))
    if (emit) this.emit()
  }

  /** Fold one sequenced Codex v2 notification into the resident transcript. */
  ingestCanonical(
    sessionId: string,
    notification: CanonicalChatNotification,
    globalSeq: number
  ): void {
    const runtime = this.ensure(sessionId)
    if (runtime.replaying) {
      const frame = { kind: 'canonical' as const, notification, globalSeq }
      const frameKey = transcriptFrameKey(frame)
      if (runtime.replayFrameKeys.has(frameKey)) return
      runtime.replayFrameKeys.add(frameKey)
      runtime.replayFrames.push(frame)
      return
    }
    const frameKey = `canonical:${globalSeq}`
    if (runtime.seenFrameKeys.has(frameKey)) return
    runtime.seenFrameKeys.add(frameKey)
    runtime.replaySeq = Math.max(runtime.replaySeq, globalSeq)
    if (runtime.protocolFailedRunIds.has(canonicalNotificationRunId(notification))) return
    if (
      notification.type === 'turn/completed' &&
      isChatTerminalAttentionStatus(notification.turn.status)
    ) {
      const current = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
      if (globalSeq > current.latestAttentionGlobalSeq) {
        this.patch(sessionId, { latestAttentionGlobalSeq: globalSeq })
      }
    }
    const before = this.getInternalSnapshot(sessionId)
    runtime.currentSequence = globalSeq
    this.applyCanonicalSilent(sessionId, runtime, notification)
    if (this.getInternalSnapshot(sessionId) !== before) this.emit()
  }

  /** Transient text belongs to its canonical item but never advances durable coverage. */
  ingestTransientCanonical(sessionId: string, notification: ChatItemDeltaMessage): void {
    const runtime = this.ensure(sessionId)
    // The transport sends item snapshots first. A completed/missing item has no live sink.
    if (runtime.replaying || runtime.activeRun?.runId !== notification.turnId) return
    this.projectCanonicalDelta(sessionId, runtime, notification, 'live')
  }

  setHistoryPagination(sessionId: string, historyPagination: ChatHistoryPagination): void {
    this.ensure(sessionId)
    this.patch(sessionId, { historyPagination })
    this.emit()
  }

  /** Fold an older page privately, then prepend without disturbing the live turn. */
  async prependHistoryPage(
    sessionId: string,
    frames: ChatTranscriptFrame[],
    sessionState: ChatSessionStateMessage,
    historyRevision = this.getInternalSnapshot(sessionId).historyRevision
  ): Promise<void> {
    const staging = new ChatTranscriptStore()
    staging.beginReplay(sessionId)
    const staged = staging.ensure(sessionId)
    staged.replayFrames = frames
    staging.applySessionState(sessionId, { ...sessionState, active_turn_id: null })
    await staging.completeReplayAsync(
      sessionId,
      Math.max(0, ...frames.map(transcriptFrameGlobalSeq))
    )
    const runtime = this.ensure(sessionId)
    const snapshot = this.getInternalSnapshot(sessionId)
    if (snapshot.historyRevision !== historyRevision || !snapshot.historyReady) return
    const presentTurns = new Set(snapshot.messages.map((row) => row.interactionId).filter(Boolean))
    const older = staging
      .getSnapshot(sessionId)
      .messages.filter((row) => !row.interactionId || !presentTurns.has(row.interactionId))
      .map((row) => ({ ...row, id: this.allocateMessageId(sessionId) }))
    if (!older.length) return
    for (const row of older)
      if (row.role === 'strategist' && row.interactionId)
        runtime.turnRows.set(row.interactionId, row.id)
    this.patch(sessionId, { messages: [...older, ...snapshot.messages] })
    this.emit()
  }

  exportReplica(sessionId: string): ChatTranscriptReplica {
    const runtime = this.ensure(sessionId)
    // A replica is a materialized checkpoint, not a second event archive.
    // Drain pending UI projections so its cursor never runs ahead of its data.
    flushTurnThrottles(runtime.activeRun)
    let activeRun: ChatTranscriptReplica['runtime']['activeRun'] = null
    if (runtime.activeRun) {
      const {
        thinkingThrottle: Thinking,
        timelineThrottle: Timeline,
        answerThrottle: Answer,
        ...state
      } = runtime.activeRun
      activeRun = state
    }
    const detachedTurns = new Map(
      [...runtime.detachedTurns].map(([id, turn]) => {
        flushTurnThrottles(turn)
        const {
          thinkingThrottle: Thinking,
          timelineThrottle: Timeline,
          answerThrottle: Answer,
          ...state
        } = turn
        return [id, state] as const
      })
    )
    const snapshot = this.getInternalSnapshot(sessionId)
    return structuredClone({
      threadId: sessionId,
      projectionVersion: this.projectionVersion,
      materializationId: runtime.materializationId,
      historyReady: snapshot.historyReady,
      replaySeq: runtime.replaySeq,
      snapshot,
      runtime: {
        nextMessageId: runtime.nextMessageId,
        turnRows: runtime.turnRows,
        detachedTurns,
        seenFrameKeys: runtime.seenFrameKeys.ranges,
        seenThreadItemIds: runtime.seenThreadItemIds,
        protocolFailedRunIds: runtime.protocolFailedRunIds,
        sessionState: runtime.sessionState,
        pendingSessionState: runtime.pendingSessionState,
        activeRun,
      },
    })
  }

  importReplica(sessionId: string, replica: ChatTranscriptReplica): boolean {
    // Sequence coverage is not proof that an older projector accepted the frames.
    // An incompatible checkpoint has no reusable cursor; its owner must replay.
    if (replica.projectionVersion !== this.projectionVersion || replica.threadId !== sessionId) return false
    if (!replica.historyReady && !replica.snapshot.historyError) return true
    const runtime = this.ensure(sessionId)
    const snapshot = this.getInternalSnapshot(sessionId)
    if (replica.snapshot.historyRevision < snapshot.historyRevision) return true
    const sameHistory = replica.snapshot.historyRevision === snapshot.historyRevision
    if (sameHistory && replica.snapshot.historyError && snapshot.historyReady) {
      this.failReplay(sessionId, replica.snapshot.historyError, !replica.snapshot.isProcessing)
      return true
    }
    if (sameHistory && snapshot.historyReady && replica.replaySeq < runtime.replaySeq) return true
    if (
      sameHistory && snapshot.historyReady &&
      !snapshot.historyError &&
      replica.replaySeq === runtime.replaySeq &&
      runtime.activeRun?.runId === null
    )
      return true
    const alreadyRepresented = runtime.materializationId === replica.materializationId
    if (sameHistory && snapshot.historyReady && alreadyRepresented) {
      this.patch(sessionId, { historyError: null })
      if (replica.runtime.sessionState) {
        this.applySessionState(sessionId, structuredClone(replica.runtime.sessionState))
      }
      return true
    }
    const incomingRows = new Map<string, ChatMessage>()
    for (const row of replica.snapshot.messages) {
      const key = `${row.interactionId}:${row.role}`
      if (!incomingRows.has(key)) incomingRows.set(key, row)
    }
    if (
      sameHistory && !alreadyRepresented &&
      snapshot.messages.some((message) => {
        if (!message.document) return false
        const incoming = incomingRows.get(`${message.interactionId}:${message.role}`)
        if (!incoming) return false
        const revision = message.document.revision
        const incomingRevision = incoming?.document?.revision ?? 0
        return incomingRevision < revision
      })
    )
      return true
    flushTurnThrottles(runtime.activeRun)
    const checkpoint = structuredClone(replica)
    try {
      checkpoint.snapshot.messages = checkpoint.snapshot.messages.map((message) => ({
        ...message,
        // Replica data crosses a window/storage boundary; validate here before
        // passing the canonical pair to the typed reducer and renderer.
        ...(message.document || message.attribution
          ? parseAttributedAnswer({
              document: message.document,
              attribution: message.attribution,
            })
          : {}),
        ...(message.answerRevealOrigin ? { answerRevealOrigin: 'immediate' as const } : {}),
      }))
    } catch {
      return false
    }
    const incomingTurns = new Set(checkpoint.snapshot.messages.map((row) => row.interactionId))
    const firstIncomingTurn = snapshot.messages.findIndex((row) =>
      incomingTurns.has(row.interactionId)
    )
    const olderLocal = sameHistory && firstIncomingTurn > 0 ? snapshot.messages.slice(0, firstIncomingTurn) : []
    if (olderLocal.length) {
      const localRows = new Map(
        snapshot.messages.map((row) => [`${row.interactionId}:${row.role}`, row.id])
      )
      let nextId = Math.max(runtime.nextMessageId, checkpoint.runtime.nextMessageId)
      const remapped = new Map<number, number>()
      checkpoint.snapshot.messages = checkpoint.snapshot.messages.map((row) => {
        const id = localRows.get(`${row.interactionId}:${row.role}`) ?? nextId++
        remapped.set(row.id, id)
        return { ...row, id }
      })
      for (const [turnId, id] of checkpoint.runtime.turnRows)
        checkpoint.runtime.turnRows.set(turnId, remapped.get(id) ?? id)
      for (const turn of [
        ...checkpoint.runtime.detachedTurns.values(),
        checkpoint.runtime.activeRun,
      ]) {
        if (!turn) continue
        turn.loadingMessageId = remapped.get(turn.loadingMessageId) ?? turn.loadingMessageId
        if (turn.userMessageId !== undefined)
          turn.userMessageId = remapped.get(turn.userMessageId) ?? turn.userMessageId
      }
      checkpoint.runtime.nextMessageId = nextId
      checkpoint.snapshot.messages = [...olderLocal, ...checkpoint.snapshot.messages]
      for (const row of olderLocal)
        if (row.role === 'strategist' && row.interactionId)
          checkpoint.runtime.turnRows.set(row.interactionId, row.id)
      checkpoint.snapshot.historyPagination = snapshot.historyPagination
    }
    checkpoint.snapshot.historyPagination ??= EMPTY_SESSION_SNAPSHOT.historyPagination
    Object.assign(runtime, checkpoint.runtime, {
      seenFrameKeys: new TranscriptSequences(checkpoint.runtime.seenFrameKeys),
      replaying: false,
      replayFrames: [],
      replayFrameKeys: new Set<string>(),
      replaySeq: checkpoint.replaySeq,
      detachedTurns: new Map(
        [...checkpoint.runtime.detachedTurns].map(([id, turn]) => [
          id,
          {
            ...turn,
            thinkingThrottle: this.makeThrottle(sessionId, turn.loadingMessageId),
            timelineThrottle: this.makeTimelineThrottle(sessionId, turn.loadingMessageId),
            answerThrottle: this.makeAnswerThrottle(sessionId),
          },
        ])
      ),
      activeRun: checkpoint.runtime.activeRun
        ? {
            ...checkpoint.runtime.activeRun,
            thinkingThrottle: this.makeThrottle(
              sessionId,
              checkpoint.runtime.activeRun.loadingMessageId
            ),
            timelineThrottle: this.makeTimelineThrottle(
              sessionId,
              checkpoint.runtime.activeRun.loadingMessageId
            ),
            answerThrottle: this.makeAnswerThrottle(sessionId),
          }
        : null,
    })
    this.setSnapshot(sessionId, checkpoint.snapshot)
    runtime.materializationId = checkpoint.materializationId
    this.emit()
    return true
  }

  private applyCanonicalSilent(
    sessionId: string,
    runtime: SessionRuntime,
    notification: CanonicalChatNotification,
    answerRevealOrigin: AnswerRevealOrigin = 'live'
  ): void {
    switch (notification.type) {
      case 'turn/started':
        this.applyCanonicalTurnTiming(
          sessionId,
          this.ensureCanonicalTurn(sessionId, runtime, notification.turn.id),
          notification.turn.startedAt,
          notification.turn.durationMs
        )
        return
      case 'turn/completed': {
        const matchingRun =
          runtime.activeRun?.runId === notification.turn.id
            ? runtime.activeRun
            : runtime.activeRun === null
              ? this.ensureCanonicalTurn(sessionId, runtime, notification.turn.id)
              : null
        if (matchingRun) {
          this.applyCanonicalTurnTiming(
            sessionId,
            matchingRun,
            notification.turn.startedAt,
            notification.turn.durationMs
          )
        }
        const status = notification.turn.status
        if (status !== 'inProgress') {
          const failure = notification.turn.error?.message
          const failureMessage = typeof failure === 'string' ? failure : undefined
          if (matchingRun) this.finalizeTurn(sessionId, status, true, notification.turn.analysisOutcomes, failureMessage)
          else
            this.finalizeHistoricalTurn(
              sessionId,
              notification.turn.id,
              status,
              notification.turn.startedAt,
              notification.turn.durationMs,
              notification.turn.analysisOutcomes,
              failureMessage
            )
        }
        return
      }
      case 'item/started': {
        const run = this.ensureCanonicalTurn(sessionId, runtime, notification.turnId)
        const startedItem = run.canonicalItems.get(notification.item.id)
        if (!run.itemFirstSequence.has(notification.item.id))
          run.itemFirstSequence.set(notification.item.id, runtime.currentSequence)
        // The provider assigns an assistant item's semantic phase when the
        // canonical item starts. Repeated lifecycle frames must never reset a
        // streamed item or change the surface that owns it.
        if (notification.item.type === 'agentMessage' && startedItem) {
          if (
            startedItem.type !== 'agentMessage' ||
            startedItem.phase !== notification.item.phase
          ) {
            recordWebSocketProtocolError()
          }
          return
        }
        run.canonicalItems.set(notification.item.id, cloneThreadItem(notification.item))
        if (notification.item.type === 'userMessage') {
          this.applyThreadItemSilent(sessionId, runtime, notification)
        } else {
          this.projectCanonicalItem(sessionId, runtime, notification.item, null, answerRevealOrigin)
        }
        return
      }
      case 'item/completed': {
        const run = this.ensureCanonicalTurn(sessionId, runtime, notification.turnId)
        const startedItem = run.canonicalItems.get(notification.item.id)
        if (!run.itemFirstSequence.has(notification.item.id))
          run.itemFirstSequence.set(notification.item.id, runtime.currentSequence)
        if (notification.item.type === 'agentMessage') {
          // A provisional item resolves once at completion. A known phase
          // remains immutable, and an unresolved completion is only a retraction.
          if (
            startedItem?.type !== 'agentMessage' ||
            (startedItem.phase !== null && startedItem.phase !== notification.item.phase) ||
            (notification.item.phase === null && notification.item.status !== 'retracted')
          ) {
            recordWebSocketProtocolError()
            return
          }
        }
        if (
          notification.item.type === 'agentMessage' &&
          startedItem?.type === 'agentMessage' &&
          startedItem.phase === null &&
          notification.item.phase === 'commentary'
        ) {
          // Resolve the same provisional surface into the existing work timeline.
          // Flush first so no pending answer-throttle entry can revive its text.
          run.answerThrottle.flush()
          this.dispatchSilent(
            sessionId,
            chatPageActions.retractCanonicalAssistantItem(
              run.loadingMessageId,
              notification.item.id
            )
          )
        }
        run.canonicalItems.set(notification.item.id, cloneThreadItem(notification.item))
        if (notification.item.type !== 'userMessage') {
          // The final item seals with document.plain_text; its following typed
          // answer owns presentation. Keep an existing Markdown preview during
          // that handoff, while the canonical item above accepts the full seal.
          // Commentary/reasoning completions repair any missed transient suffix.
          const presentationItem =
            notification.item.type === 'agentMessage' &&
            notification.item.phase === 'final_answer' &&
            startedItem?.type === 'agentMessage' &&
            startedItem.text.length > 0
              ? { ...notification.item, text: startedItem.text }
              : notification.item
          this.projectCanonicalItem(
            sessionId,
            runtime,
            presentationItem,
            notification.completedAtMs,
            answerRevealOrigin
          )
          if (
            notification.item.type === 'agentMessage' &&
            startedItem?.type === 'agentMessage' &&
            startedItem.phase === null &&
            notification.item.phase === 'commentary'
          ) {
            run.timelineThrottle.flush()
            this.restoreTimelineItemOrder(sessionId, run, notification.item.id)
          }
        }
        return
      }
      case 'error':
        this.ensureCanonicalTurn(sessionId, runtime, notification.turnId)
        this.projectCanonicalError(sessionId, runtime, notification)
        return
      default:
        this.ensureCanonicalTurn(sessionId, runtime, notification.turnId)
        this.projectCanonicalDelta(sessionId, runtime, notification, answerRevealOrigin)
    }
  }

  private restoreTimelineItemOrder(sessionId: string, run: ActiveTurn, itemId: string): void {
    const snapshot = this.getInternalSnapshot(sessionId)
    const message = getChatHistoryMessage(snapshot.messages, run.loadingMessageId)
    const timeline = message?.runTimeline
    const index = timeline?.findIndex((item) => 'itemId' in item && item.itemId === itemId) ?? -1
    const firstSequence = run.itemFirstSequence.get(itemId)
    if (!timeline || index < 0 || firstSequence === undefined) return
    const earlier = timeline.findIndex((item, position) => {
      if (position >= index) return false
      const key = 'itemId' in item ? item.itemId : 'callId' in item ? item.callId : null
      return key != null && (run.timelineFirstSequence.get(key) ?? -1) > firstSequence
    })
    if (earlier < 0) return
    const reordered = [...timeline]
    const [item] = reordered.splice(index, 1)
    reordered.splice(earlier, 0, item!)
    this.patch(sessionId, {
      messages: updateMessageById(snapshot.messages, run.loadingMessageId, (row) => ({
        ...row,
        runTimeline: reordered,
      })),
    })
  }

  private ensureCanonicalTurn(
    sessionId: string,
    runtime: SessionRuntime,
    turnId: string
  ): ActiveTurn {
    if (runtime.activeRun?.runId === turnId) return runtime.activeRun
    const detached = runtime.detachedTurns.get(turnId)
    if (detached) {
      flushTurnThrottles(runtime.activeRun)
      if (runtime.activeRun?.runId)
        runtime.detachedTurns.set(runtime.activeRun.runId, runtime.activeRun)
      runtime.detachedTurns.delete(turnId)
      runtime.activeRun = detached
      return detached
    }
    if (runtime.activeRun?.runId === null) {
      runtime.activeRun.runId = turnId
      runtime.turnRows.set(turnId, runtime.activeRun.loadingMessageId)
      this.patch(sessionId, { activeRunId: turnId, isProcessing: true })
      return runtime.activeRun
    }
    flushTurnThrottles(runtime.activeRun)
    const existingRowId = runtime.turnRows.get(turnId)
    const rows =
      existingRowId === undefined
        ? this.appendRemoteTurnRows(sessionId)
        : { loadingMessageId: existingRowId }
    runtime.turnRows.set(turnId, rows.loadingMessageId)
    const activeRun: ActiveTurn = {
      runId: turnId,
      requestId: null,
      loadingMessageId: rows.loadingMessageId,
      thinkingStartTime: Date.now(),
      sidecarMaxSeq: 0,
      evidenceFrontierVersionByCall: new Map(),
      canonicalItems: new Map(),
      itemFirstSequence: new Map(),
      timelineFirstSequence: new Map(),
      hasStartedThinking: false,
      thinkingThrottle: this.makeThrottle(sessionId, rows.loadingMessageId),
      timelineThrottle: this.makeTimelineThrottle(sessionId, rows.loadingMessageId),
      answerThrottle: this.makeAnswerThrottle(sessionId),
    }
    runtime.activeRun = activeRun
    this.dispatchSilent(
      sessionId,
      chatPageActions.setMessageInteractionId(rows.loadingMessageId, turnId)
    )
    this.patch(sessionId, {
      isProcessing: true,
      activeRunId: turnId,
      lastRunOutcome: null,
    })
    return activeRun
  }

  private applyCanonicalTurnTiming(
    sessionId: string,
    run: ActiveTurn,
    startedAt: number | null,
    durationMs: number | null
  ): void {
    const thinkingStartTime =
      typeof startedAt === 'number' && Number.isFinite(startedAt) ? startedAt * 1000 : null
    if (thinkingStartTime !== null) run.thinkingStartTime = thinkingStartTime
    const message = this.getMessage(sessionId, run.loadingMessageId)
    if (thinkingStartTime !== null && !message?.answerItemId) {
      this.dispatchSilent(
        sessionId,
        chatPageActions.setMessageTimestamp(
          run.loadingMessageId,
          new Date(thinkingStartTime).toISOString()
        )
      )
    }
    this.dispatchSilent(
      sessionId,
      chatPageActions.setMessageTurnTiming(run.loadingMessageId, {
        thinkingStartTime,
        durationMs:
          typeof durationMs === 'number' && Number.isFinite(durationMs) ? durationMs : null,
      })
    )
  }

  private finalizeHistoricalTurn(
    sessionId: string,
    turnId: string,
    outcome: 'completed' | 'failed' | 'interrupted',
    startedAt: number | null,
    durationMs: number | null,
    analysisOutcomes?: AnalysisOutcomes,
    failureMessage?: string
  ): void {
    const rowId = this.runtimes.get(sessionId)?.turnRows.get(turnId)
    const message = rowId === undefined ? undefined : this.getMessage(sessionId, rowId)
    if (!message) return
    this.dispatchSilent(
      sessionId,
      chatPageActions.setMessageTurnTiming(message.id, {
        thinkingStartTime:
          typeof startedAt === 'number' && Number.isFinite(startedAt) ? startedAt * 1000 : null,
        durationMs:
          typeof durationMs === 'number' && Number.isFinite(durationMs) ? durationMs : null,
      })
    )
    this.dispatch(sessionId, chatPageActions.markStreamComplete(message.id, outcome, analysisOutcomes, failureMessage))
  }

  private projectCanonicalItem(
    sessionId: string,
    runtime: SessionRuntime,
    item: Exclude<ChatThreadItem, { type: 'userMessage' }>,
    completedAtMs: number | null,
    answerRevealOrigin: AnswerRevealOrigin
  ): void {
    const run = runtime.activeRun
    if (!run) return
    if (this.getMessage(sessionId, run.loadingMessageId)?.providerRetryCount && (
      (item.type === 'agentMessage' && item.status !== 'retracted' && item.text) ||
      (item.type === 'reasoning' && (item.summary.some(Boolean) || item.content.some(Boolean))) ||
      ((item.type === 'mcpToolCall' || item.type === 'dynamicToolCall' ||
        item.type === 'commandExecution' || item.type === 'fileChange') && item.status === 'inProgress')
    )) {
      this.dispatchSilent(sessionId, { type: 'provider_retry', messageId: run.loadingMessageId, retrying: false })
    }
    switch (item.type) {
      case 'reasoning': {
        const empty = !item.summary.some(Boolean) && !item.content.some(Boolean)
        if (empty && completedAtMs === null) {
          // Keep the empty row without consuming the leading text publication.
          run.timelineThrottle.flush()
          this.dispatchSilent(sessionId, chatPageActions.setReasoningText(run.loadingMessageId, ''))
          this.dispatchSilent(
            sessionId,
            chatPageActions.upsertRunTimelineItems(run.loadingMessageId, [
              {
                kind: 'thinking',
                itemId: item.id,
                text: '',
                completedAtMs,
              },
            ])
          )
        } else {
          // Canonical arrays are mutable; capture this event's parts, but defer
          // joining the growing text until the unchanged throttle boundary.
          run.timelineThrottle.add({
            kind: 'deferred_thinking',
            itemId: item.id,
            summary: item.summary.slice(),
            content: item.content.slice(),
            completedAtMs,
          })
          if (completedAtMs !== null) run.timelineThrottle.flush()
        }
        return
      }
      case 'contextCompaction':
        run.timelineThrottle.add({
          kind: 'context_compaction',
          itemId: item.id,
          status:
            item.status === 'inProgress'
              ? 'started'
              : item.status === 'completed'
                ? 'completed'
                : 'failed',
          source: item.source,
          durationMs: item.durationMs,
        })
        // Compaction is a lifecycle boundary, not a coalesced text delta.
        run.timelineThrottle.flush()
        return
      case 'agentMessage': {
        const isEmptyStart = completedAtMs === null && item.text.length === 0
        if (item.phase === 'commentary') {
          if (!isEmptyStart && item.status !== 'retracted') {
            run.timelineThrottle.add({
              kind: 'commentary',
              itemId: item.id,
              phase: 'commentary',
              text: item.text,
              completedAtMs,
            })
          }
          return
        }
        if (item.status === 'retracted') {
          run.answerThrottle.flush()
          // The reducer owns the single canonical answer identity and ignores
          // retractions for older attempts.
          this.dispatchSilent(
            sessionId,
            chatPageActions.retractCanonicalAssistantItem(run.loadingMessageId, item.id)
          )
          return
        }
        if (completedAtMs !== null) {
          this.dispatchSilent(
            sessionId,
            chatPageActions.setMessageTimestamp(
              run.loadingMessageId,
              new Date(completedAtMs).toISOString()
            )
          )
        }
        const action = chatPageActions.setCanonicalAssistantItem(
          run.loadingMessageId,
          item.id,
          item.text,
          answerRevealOrigin
        )
        if (isEmptyStart) {
          run.answerThrottle.flush()
          this.dispatchSilent(sessionId, action)
        } else {
          run.answerThrottle.add(action)
          if (completedAtMs !== null || answerRevealOrigin === 'immediate')
            run.answerThrottle.flush()
        }
        return
      }
      case 'commandExecution':
        this.upsertCanonicalTool(
          sessionId,
          run,
          item.id,
          item.id,
          item.command,
          {
            cwd: item.cwd,
            output: item.aggregatedOutput,
            exit_code: item.exitCode,
            duration_ms: item.durationMs,
          },
          {
            status: canonicalToolDetailStatus(item.status),
            arguments: { command: item.command, cwd: item.cwd },
            output: item.aggregatedOutput,
            durationMs: item.durationMs,
          }
        )
        return
      case 'fileChange':
        this.upsertCanonicalTool(
          sessionId,
          run,
          item.id,
          item.id,
          'Apply file changes',
          { changes: item.changes },
          {
            status: canonicalToolDetailStatus(item.status),
            output: item.changes,
          }
        )
        return
      case 'mcpToolCall':
        this.upsertCanonicalTool(
          sessionId,
          run,
          item.id,
          item.callId ?? item.id,
          item.tool,
          {
            server: item.server,
            arguments: item.arguments,
            result: item.result,
            error: item.error,
            duration_ms: item.durationMs,
          },
          {
            status: canonicalToolDetailStatus(item.status),
            arguments: item.arguments,
            output: item.result,
            error: item.error,
            durationMs: item.durationMs,
          }
        )
        return
      case 'dynamicToolCall':
        this.upsertCanonicalTool(
          sessionId,
          run,
          item.id,
          item.callId ?? item.id,
          item.tool,
          {
            display: item.display,
            execution_group: item.executionGroup,
            namespace: item.namespace,
            arguments: item.arguments,
            content_items: item.contentItems,
            success: item.success,
            duration_ms: item.durationMs,
          },
          {
            status:
              item.status === 'completed' && item.success === false
                ? 'error'
                : canonicalToolDetailStatus(item.status),
            startedAtMs: item.startedAtMs,
            arguments: item.arguments,
            output: item.output === undefined ? item.contentItems : item.output,
            artifacts: item.artifacts,
            outcome: item.outcome,
            summary: item.summary,
            durationMs: item.durationMs,
          }
        )
        if (item.status !== 'inProgress' && item.output !== undefined) {
          this.applyToolResultEffects(sessionId, run, item.tool, item.output, item.success === true)
        }
    }
  }

  private upsertCanonicalTool(
    _sessionId: string,
    run: ActiveTurn,
    itemId: string,
    callId: string,
    toolName: string,
    metadata: Record<string, unknown>,
    details: ToolActivityDetails
  ): void {
    const terminal = details.status !== 'inProgress'
    run.timelineThrottle.add({
      kind: 'tool',
      callId,
      toolName,
      itemId,
      display: normalizeToolDisplay(metadata.display),
      ...(metadata.execution_group
        ? { executionGroup: metadata.execution_group as ToolExecutionGroup }
        : {}),
      step: {
        type: 'log',
        agent: 'orchestrator',
        action: terminal
          ? details.status === 'success'
            ? `Completed ${toolName}`
            : `Failed ${toolName}`
          : `Running ${toolName}`,
        timestamp: Date.now(),
        metadata: { ...metadata, status: details.status },
      },
      details,
    })
  }

  private projectCanonicalDelta(
    sessionId: string,
    runtime: SessionRuntime,
    notification: ChatItemDeltaMessage,
    answerRevealOrigin: AnswerRevealOrigin
  ): void {
    const run = runtime.activeRun
    const previous = run?.canonicalItems.get(notification.itemId)
    if (!run || !previous) return
    switch (notification.type) {
      case 'item/agentMessage/delta':
        if (previous.type !== 'agentMessage') return
        previous.text = appendTextAtOffset(
          previous.text,
          notification.delta ?? '',
          notification.textOffset
        )
        this.projectCanonicalItem(sessionId, runtime, previous, null, answerRevealOrigin)
        return
      case 'item/reasoning/summaryPartAdded':
        if (previous.type !== 'reasoning') return
        previous.summary[notification.summaryIndex ?? previous.summary.length] ??= ''
        this.projectCanonicalItem(sessionId, runtime, previous, null, answerRevealOrigin)
        return
      case 'item/reasoning/summaryTextDelta':
        if (previous.type !== 'reasoning') return
        previous.summary[notification.summaryIndex ?? 0] =
          (previous.summary[notification.summaryIndex ?? 0] ?? '') + (notification.delta ?? '')
        this.projectCanonicalItem(sessionId, runtime, previous, null, answerRevealOrigin)
        return
      case 'item/reasoning/textDelta':
        if (previous.type !== 'reasoning') return
        previous.content[notification.contentIndex ?? 0] = appendTextAtOffset(
          previous.content[notification.contentIndex ?? 0] ?? '',
          notification.delta ?? '',
          notification.textOffset
        )
        this.projectCanonicalItem(sessionId, runtime, previous, null, answerRevealOrigin)
        return
      case 'item/commandExecution/outputDelta':
        if (previous.type !== 'commandExecution') return
        previous.aggregatedOutput = `${previous.aggregatedOutput ?? ''}${notification.delta ?? ''}`
        this.projectCanonicalItem(sessionId, runtime, previous, null, answerRevealOrigin)
        return
      case 'item/fileChange/patchUpdated':
        if (previous.type !== 'fileChange') return
        previous.changes = notification.changes ?? []
        this.projectCanonicalItem(sessionId, runtime, previous, null, answerRevealOrigin)
    }
  }

  private projectCanonicalError(
    sessionId: string,
    runtime: SessionRuntime,
    notification: ChatErrorNotification
  ): void {
    const run = runtime.activeRun
    if (!run) return
    if (notification.willRetry) {
      this.dispatchSilent(sessionId, {
        type: 'provider_retry', messageId: run.loadingMessageId, retrying: true,
      })
      return
    }
    const message =
      typeof notification.error.message === 'string' ? notification.error.message : 'Unknown error'
    run.timelineThrottle.add({
      kind: 'error',
      itemId: `error:${notification.turnId}:${String(notification.error.code ?? message)}`,
      message,
      code: typeof notification.error.code === 'string' ? notification.error.code : undefined,
    })
  }

  private projectSidecarEnvelope(
    sessionId: string,
    runtime: SessionRuntime,
    envelope: RuntimeEnvelope,
    answerRevealOrigin: AnswerRevealOrigin = 'live'
  ): void {
    if (envelope.scope &&
      (envelope.scope.threadId !== sessionId || envelope.scope.turnId !== envelope.event.run_id)) {
      throw new Error('Sidecar does not identify the active conversation')
    }
    runtime.currentSequence = envelope.globalSeq
    switch (envelope.event.event) {
      case 'financial_mission_updated':
        this.onFinancialMissionUpdated?.(
          sessionId,
          envelope.event.mission,
          envelope.globalSeq,
          envelope.event.run_id
        )
        return
      case 'work_update':
      case 'work_activity':
      case 'context_window_usage':
      case 'retrieval':
      case 'tool_permission_request':
      case 'tool_permission_resolved':
      case 'tool_result':
      case 'evidence_frontier_updated':
      case 'verification':
      case 'answer_document':
      case 'artifact':
        this.projectSidecarEvent(
          sessionId,
          runtime,
          envelope.event,
          envelope.globalSeq,
          answerRevealOrigin,
          envelope.scope
        )
        return
      default:
        return
    }
  }

  // ── Live ingest ──────────────────────────────────────────────────────────

  reportProtocolViolation(
    sessionId: string,
    runId: string | null,
    message: string,
    globalSeq: number
  ): void {
    const runtime = this.ensure(sessionId)
    const frame = {
      kind: 'protocol-failure' as const,
      runId,
      message,
      globalSeq,
    }
    const frameKey = transcriptFrameKey(frame)
    if (runtime.replaying) {
      if (runtime.replayFrameKeys.has(frameKey)) return
      runtime.replayFrameKeys.add(frameKey)
      runtime.replayFrames.push(frame)
      return
    }
    if (runtime.seenFrameKeys.has(frameKey)) return
    runtime.seenFrameKeys.add(frameKey)
    runtime.replaySeq = Math.max(runtime.replaySeq, globalSeq)
    this.applyProtocolFailureSilent(sessionId, runtime, runId, message)
    this.emit()
  }

  private applyProtocolFailureSilent(
    sessionId: string,
    runtime: SessionRuntime,
    runId: string | null,
    message: string
  ): void {
    const activeRun = runtime.activeRun
    const failedRunId = runId ?? activeRun?.runId ?? null
    if (failedRunId && runtime.protocolFailedRunIds.has(failedRunId)) return
    if (failedRunId) runtime.protocolFailedRunIds.add(failedRunId)
    if (
      activeRun &&
      (!failedRunId || activeRun.runId === null || activeRun.runId === failedRunId)
    ) {
      flushTurnThrottles(activeRun)
      this.dispatchSilent(
        sessionId,
        chatPageActions.commitAssistantError(
          activeRun.loadingMessageId,
          `Protocol violation: ${message}`
        )
      )
      this.finalizeTurn(sessionId, 'failed', false)
      return
    }

    const messageId = this.allocateMessageId(sessionId)
    this.dispatchSilent(
      sessionId,
      chatPageActions.appendLoadingMessage({
        ...buildLoadingMessage(messageId, Date.now()),
        role: 'system',
        content: `Error: Protocol violation: ${message}`,
        isLoading: false,
        streamComplete: true,
      })
    )
  }

  ingestSidecarEnvelope(sessionId: string, envelope: RuntimeEnvelope): void {
    const runtime = this.ensure(sessionId)
    if (runtime.replaying) {
      const frame = { kind: 'sidecar' as const, envelope }
      const frameKey = transcriptFrameKey(frame)
      if (runtime.replayFrameKeys.has(frameKey)) return
      runtime.replayFrameKeys.add(frameKey)
      runtime.replayFrames.push(frame)
      return
    }

    const frameKey = `sidecar:${envelope.globalSeq}`
    if (runtime.seenFrameKeys.has(frameKey)) return
    runtime.seenFrameKeys.add(frameKey)
    runtime.replaySeq = Math.max(runtime.replaySeq, envelope.globalSeq)

    const { globalSeq, event } = envelope
    if (runtime.protocolFailedRunIds.has(event.run_id)) return

    if (isChatSessionAttentionEvent(event.event)) {
      const current = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
      if (globalSeq > current.latestAttentionGlobalSeq) {
        this.patch(sessionId, { latestAttentionGlobalSeq: globalSeq })
        this.emit()
      }
    }

    try {
      this.projectSidecarEnvelope(sessionId, runtime, envelope)
    } catch (error) {
      if (event.event !== 'answer_document') throw error
      recordWebSocketProtocolError()
      this.applyProtocolFailureSilent(
        sessionId,
        runtime,
        event.run_id,
        'Invalid answer publication'
      )
      this.emit()
    }
  }

  private applyToolResultEffects(
    sessionId: string,
    run: ActiveTurn,
    toolName: string,
    output: unknown,
    success: boolean
  ): void {
    // A command can commit before exiting or yielding, including on failure.
    if (
      (toolName === 'analysis_exec' || toolName === 'analysis_write') &&
      typeof output === 'object' &&
      output !== null &&
      !Array.isArray(output) &&
      'unlimited' in output &&
      output.unlimited === true
    ) {
      this.onDataChanged?.('all')
    }
    const liveEvidence = materializedEvidenceFromToolOutput(output)
    if (liveEvidence.length > 0) {
      this.dispatch(
        sessionId,
        chatPageActions.upsertLiveEvidence(run.loadingMessageId, liveEvidence)
      )
    }
    if (success) {
      const proposalGroup = proposalGroupFromToolOutput(output)
      if (proposalGroup) {
        if (proposalGroup.status === 'approved') this.onDataChanged?.()
        this.dispatch(
          sessionId,
          chatPageActions.upsertProposalGroup(run.loadingMessageId, proposalGroup)
        )
      }
    }
  }

  private projectSidecarEvent(
    sessionId: string,
    runtime: SessionRuntime,
    event: ChatSidecarEvent,
    globalSeq?: number,
    answerRevealOrigin: AnswerRevealOrigin = 'live',
    scope?: RuntimeEnvelope['scope']
  ): void {
    const run = runtime.activeRun
    if (!run || run.runId !== event.run_id) {
      return
    }
    if (globalSeq !== undefined) {
      if (globalSeq <= run.sidecarMaxSeq) return
      run.sidecarMaxSeq = globalSeq
    }

    const now = Date.now()
    const context = { timestamp: now, elapsedMs: now - run.thinkingStartTime }
    runtimeEventToRunTimelineItems(event, context).forEach((item) => {
      run.timelineThrottle.add(item)
    })
    switch (event.event) {
      case 'context_window_usage':
        this.patch(sessionId, {
          contextWindowUsage: {
            activeContextTokens: event.active_context_tokens,
            modelContextWindow: event.model_context_window,
            providerModel: event.provider_model,
            source: event.source,
          },
        })
        this.emit()
        return
      case 'work_update':
      case 'work_activity':
      case 'retrieval':
        return
      case 'tool_permission_request':
      case 'tool_permission_resolved': {
        const permission =
          event.event === 'tool_permission_request'
            ? toolPermissionFromRuntimeRequest(event)
            : toolPermissionFromRuntimeResolved(event)
        this.dispatch(
          sessionId,
          chatPageActions.upsertToolPermission(run.loadingMessageId, permission)
        )
        return
      }
      case 'tool_result': {
        // Read compatibility for persisted protocols predating canonical tool details.
        this.applyToolResultEffects(
          sessionId,
          run,
          event.tool_name,
          event.output,
          event.status === 'success'
        )
        return
      }
      case 'evidence_frontier_updated': {
        const previousVersion = run.evidenceFrontierVersionByCall.get(event.cause_call_id) ?? -1
        if (event.frontier_version <= previousVersion) return
        run.evidenceFrontierVersionByCall.set(event.cause_call_id, event.frontier_version)
        if (event.frontier) {
          const previous = this.getMessage(sessionId, run.loadingMessageId)?.evidenceFrontier
          if (!previous || previous.version < event.frontier_version)
            this.dispatch(
              sessionId,
              chatPageActions.setEvidenceFrontier(run.loadingMessageId, {
                runId: event.run_id,
                version: event.frontier_version,
              })
            )
        } else if (event.added?.length) {
          this.dispatch(
            sessionId,
            chatPageActions.upsertLiveEvidence(run.loadingMessageId, event.added)
          )
        }
        return
      }
      case 'verification':
        return
      case 'answer_document': {
        run.answerThrottle.flush()
        const itemId = event.final_response_identity.item_id
        const startedItem = run.canonicalItems.get(itemId)
        const currentMessage = this.getMessage(sessionId, run.loadingMessageId)
        if (
          (startedItem &&
            (startedItem.type !== 'agentMessage' || startedItem.phase !== 'final_answer')) ||
          (currentMessage?.answerItemId !== undefined && currentMessage.answerItemId !== itemId)
        ) {
          throw new Error('Answer document does not identify the canonical final item')
        }
        if (currentMessage?.document) {
          const previous = currentMessage.document
          if (event.document.revision < previous.revision) return
          if (event.document.revision === previous.revision) {
            if (
              event.document.digest !== previous.digest ||
              event.attribution.graph_hash !== currentMessage.attribution?.graph_hash
            )
              throw new Error('Answer document revision conflict')
            return
          }
        }
        // WS / cross-window ingress already validated this canonical pair.
        const answer = {
          document: event.document,
          attribution: event.attribution,
        }
        if (
          answer.attribution.run_id !== event.run_id ||
          // A scoped durable record authorizes delivery to this thread. The
          // graph retains its original authoring session through nested forks.
          // Old servers/frames have no binding and keep the strict legacy rule.
          (!scope && answer.attribution.session_id !== sessionId)
        )
          throw new Error('Answer document does not identify the active conversation')
        this.dispatch(
          sessionId,
          chatPageActions.setAttributedAnswer(
            run.loadingMessageId,
            itemId,
            answerRevealOrigin,
            answer.document,
            answer.attribution,
            event.final_response_identity.memory_citation
          )
        )
        return
      }
      case 'artifact':
        this.dispatch(
          sessionId,
          chatPageActions.upsertArtifact(run.loadingMessageId, event.artifact)
        )
        return
      default:
        return
    }
  }

  private appendRemoteTurnRows(sessionId: string): {
    loadingMessageId: number
  } {
    const loadingMessageId = this.allocateMessageId(sessionId)
    const thinkingStartTime = Date.now()
    this.dispatchSilent(
      sessionId,
      chatPageActions.appendLoadingMessage(buildLoadingMessage(loadingMessageId, thinkingStartTime))
    )
    return { loadingMessageId }
  }

  private finalizeTurn(
    sessionId: string,
    outcome: 'completed' | 'interrupted' | 'failed',
    emit = true,
    analysisOutcomes?: AnalysisOutcomes,
    failureMessage?: string
  ): void {
    const runtime = this.runtimes.get(sessionId)
    const run = runtime?.activeRun
    if (!runtime || !run) {
      return
    }
    flushTurnThrottles(run)
    if (run.runId) {
      this.dispatchSilent(
        sessionId,
        chatPageActions.setMessageInteractionId(run.loadingMessageId, run.runId)
      )
      if (run.userMessageId !== undefined) {
        this.dispatchSilent(
          sessionId,
          chatPageActions.setMessageInteractionId(run.userMessageId, run.runId)
        )
      }
    }
    this.dispatchSilent(
      sessionId,
      chatPageActions.markStreamComplete(run.loadingMessageId, outcome, analysisOutcomes, failureMessage)
    )
    if (run.runId) runtime.detachedTurns.delete(run.runId)
    runtime.activeRun = null
    this.patch(sessionId, {
      isProcessing: false,
      activeRunId: null,
      lastRunOutcome: outcome,
    })
    if (emit) this.emit()
  }
}

/** Offset snapshots can overlap live deltas after reconnect or terminal persistence. */
function appendTextAtOffset(previous: string, delta: string, offset?: number): string {
  if (offset === undefined) return previous + delta
  if (offset > previous.length || offset + delta.length <= previous.length) return previous
  return previous + delta.slice(previous.length - offset)
}

/** Copy metadata without evaluating a lazy internal messages property. */
function copySessionSnapshot(
  source: ChatSessionSnapshot,
  partial: Partial<ChatSessionSnapshot>
): ChatSessionSnapshot {
  const descriptors = Object.getOwnPropertyDescriptors(source)
  for (const [key, value] of Object.entries(partial))
    descriptors[key] = { value, writable: true, enumerable: true, configurable: true }
  return Object.defineProperties({}, descriptors) as ChatSessionSnapshot
}
