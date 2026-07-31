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

import { isChatSessionAttentionEvent } from '@/features/chat/sessionListLifecycle'
import { ProtocolViolation } from '@/shared/api/attribution'
import {
  type PostHocVerificationRecord,
  parsePostHocVerificationRecord,
} from '@/shared/api/posthocVerification'
import type {
  AnswerPreviewEvent,
  RealtimeRuntimeEvent,
  RuntimeEnvelope,
  RuntimeStreamEvent,
} from '@/shared/api/streaming'
import { buildChatHistoryFromEvents, mentionsFromRunStarted } from './chatHistoryFromEvents'
import { type ChatPageAction, chatPageActions, chatPageReducer } from './chatPageReducer'
import {
  THROTTLE_INTERVAL_MS,
  buildLoadingMessage,
  buildUserMessage,
  createBatchedThrottle,
  normalizeStoredProposalGroups,
  runTimelineItemKey,
} from './chatStreamUtils'
import type { ChatMention } from './mentions/types'
import type { ProposalGroupView } from './proposals/types'
import {
  type RuntimeEventProjectionState,
  applyProjectionEffects,
  createRuntimeEventProjectionState,
  projectRuntimeEvent,
} from './runtimeEventProjector'
import type { ChatMessage, MessageFeedback, RunTimelineItem, ThinkingTimelineEvent } from './types'
import { getTimeCode } from './utils'

export type TranscriptHydrationSource = 'pending' | 'events' | 'legacy'

/** Immutable, view-facing slice exposed through `useSyncExternalStore`. */
export interface ChatSessionSnapshot {
  messages: ChatMessage[]
  isProcessing: boolean
  /** True once the transcript is hydrated (events rebuilt, legacy loaded, or empty). */
  historyReady: boolean
  hydrationSource: TranscriptHydrationSource
  /** run_id of the in-flight turn (bound on `run_started`), else null. */
  activeRunId: string | null
  /** Terminal outcome of the most recently settled local observation. */
  lastRunOutcome: 'completed' | 'failed' | 'cancelled' | null
  /** Highest persisted attention event this client has actually rendered. */
  latestAttentionGlobalSeq: number
}

export const EMPTY_SESSION_SNAPSHOT: ChatSessionSnapshot = {
  messages: [],
  isProcessing: false,
  historyReady: false,
  hydrationSource: 'pending',
  activeRunId: null,
  lastRunOutcome: null,
  latestAttentionGlobalSeq: 0,
}

function latestAttentionSeq(envelopes: RuntimeEnvelope[]): number {
  let latest = 0
  for (const envelope of envelopes) {
    if (isChatSessionAttentionEvent(envelope.event.event)) {
      latest = Math.max(latest, envelope.globalSeq)
    }
  }
  return latest
}

interface ActiveTurn {
  /** Bound on `run_started`; null while a locally-sent turn awaits its first event. */
  runId: string | null
  /** Local turn id for Stop targeting; null for a remote/resumed turn. */
  requestId: string | null
  loadingMessageId: number
  userMessageId?: number
  thinkingStartTime: number
  projection: RuntimeEventProjectionState
  hasStartedThinking: boolean
  commitErrorToMessage: boolean
  submittedPrompt?: string
  submittedMentions?: ChatMention[]
  thinkingThrottle: { add: (chunk: ThinkingTimelineEvent) => void; flush: () => void }
  previewThrottle: { add: (event: AnswerPreviewEvent) => void; flush: () => void }
  timelineThrottle: { add: (item: RunTimelineItem) => void; flush: () => void }
}

/** Drain every coalescing sink so the transcript matches the events applied. */
const flushTurnThrottles = (turn: ActiveTurn | null | undefined): void => {
  turn?.thinkingThrottle.flush()
  turn?.previewThrottle.flush()
  turn?.timelineThrottle.flush()
}

interface PendingSessionState {
  feedbackVotes: Record<string, MessageFeedback | null>
  proposalGroups: Record<string, ProposalGroupView[]>
  postHocVerifications: Record<string, PostHocVerificationRecord>
}

interface SessionRuntime {
  nextMessageId: number
  replaying: boolean
  replayBuffer: RuntimeEnvelope[]
  pendingSessionState: PendingSessionState | null
  activeRun: ActiveTurn | null
  protocolFailedRunIds: Set<string>
}

export interface ActiveRunMeta {
  runId: string | null
  requestId: string | null
  loadingMessageId: number
  userMessageId?: number
  hasStartedThinking: boolean
  submittedPrompt?: string
  submittedMentions?: ChatMention[]
}

export interface StartLocalTurnInput {
  requestId: string
  query: string
  mentions?: ChatMention[]
  commitErrorToMessage?: boolean
}

export interface StartBranchTurnInput {
  requestId: string
  visibleMessages: ChatMessage[]
  userMessageId: number
  /** Regenerate reuses the target strategist row; edit allocates a fresh one. */
  loadingMessageId?: number
  commitErrorToMessage?: boolean
}

const DEFAULT_MAX_SESSIONS = 4
// Parsing a growing Markdown tail at ~50fps competes with scrolling and the
// thinking timeline. The first delta still paints immediately; later deltas
// are coalesced to ~16fps, then flushed synchronously at run boundaries.
const ANSWER_PREVIEW_THROTTLE_MS = 64
// Reasoning and assistant-message deltas each upsert a timeline item carrying
// the full accumulated text, so an unthrottled sink re-renders the whole
// transcript once per token. Coalesced to ~16fps and flushed at run boundaries.
const RUN_TIMELINE_THROTTLE_MS = 64

/**
 * A thinking item carries the full accumulated reasoning text and merges by
 * replacement, so only the last of a consecutive same-key run is observable.
 * Every other kind (tools especially) accumulates across updates and is kept.
 */
const collapseStreamedThinking = (items: RunTimelineItem[]): RunTimelineItem[] => {
  const collapsed: RunTimelineItem[] = []
  for (const item of items) {
    const previous = collapsed.at(-1)
    if (
      previous?.kind === 'thinking' &&
      item.kind === 'thinking' &&
      runTimelineItemKey(previous) === runTimelineItemKey(item)
    ) {
      collapsed[collapsed.length - 1] = item
      continue
    }
    collapsed.push(item)
  }
  return collapsed
}

export class ChatTranscriptStore {
  private snapshots = new Map<string, ChatSessionSnapshot>()
  private runtimes = new Map<string, SessionRuntime>()
  private listeners = new Set<() => void>()
  private lru: string[] = []
  private protectedSessionId: string | null = null
  private readonly maxSessions: number
  private readonly onEvict?: (sessionId: string) => void

  constructor(options: { maxSessions?: number; onEvict?: (sessionId: string) => void } = {}) {
    this.maxSessions = options.maxSessions ?? DEFAULT_MAX_SESSIONS
    this.onEvict = options.onEvict
  }

  // ── External-store contract ──────────────────────────────────────────────

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }

  getSnapshot = (sessionId: string): ChatSessionSnapshot =>
    this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT

  private emit(): void {
    for (const listener of this.listeners) {
      listener()
    }
  }

  // ── Internal helpers ─────────────────────────────────────────────────────

  private ensure(sessionId: string): SessionRuntime {
    let runtime = this.runtimes.get(sessionId)
    if (!runtime) {
      runtime = {
        nextMessageId: 1,
        replaying: false,
        replayBuffer: [],
        pendingSessionState: null,
        activeRun: null,
        protocolFailedRunIds: new Set(),
      }
      this.runtimes.set(sessionId, runtime)
      this.snapshots.set(sessionId, { ...EMPTY_SESSION_SNAPSHOT })
    }
    this.touch(sessionId)
    return runtime
  }

  private patch(sessionId: string, partial: Partial<ChatSessionSnapshot>): void {
    const current = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
    this.snapshots.set(sessionId, { ...current, ...partial })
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
    const current = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
    const nextMessages = chatPageReducer(current.messages, action)
    if (nextMessages === current.messages) {
      return
    }
    this.patch(sessionId, { messages: nextMessages })
    this.emit()
  }

  private dispatchSilent(sessionId: string, action: ChatPageAction): void {
    const current = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
    const nextMessages = chatPageReducer(current.messages, action)
    if (nextMessages !== current.messages) {
      this.snapshots.set(sessionId, { ...current, messages: nextMessages })
    }
  }

  private makeThrottle(sessionId: string, loadingMessageId: number) {
    return createBatchedThrottle<ThinkingTimelineEvent>((chunks) => {
      this.dispatch(sessionId, chatPageActions.appendThinkingChunks(loadingMessageId, chunks))
    }, THROTTLE_INTERVAL_MS)
  }

  private makeTimelineThrottle(sessionId: string, loadingMessageId: number) {
    return createBatchedThrottle<RunTimelineItem>((items) => {
      this.dispatch(
        sessionId,
        chatPageActions.upsertRunTimelineItems(loadingMessageId, collapseStreamedThinking(items))
      )
    }, RUN_TIMELINE_THROTTLE_MS)
  }

  private makePreviewThrottle(sessionId: string, loadingMessageId: number) {
    return createBatchedThrottle<AnswerPreviewEvent>((events) => {
      const runtime = this.runtimes.get(sessionId)
      const run = runtime?.activeRun
      if (!runtime || !run || run.loadingMessageId !== loadingMessageId || events.length === 0) {
        return
      }
      this.dispatch(
        sessionId,
        chatPageActions.applyAnswerPreviewOperations(
          loadingMessageId,
          events.map((event) => {
            if (event.event === 'answer_preview_delta') {
              return { kind: 'append' as const, text: event.delta }
            }
            if (event.event === 'answer_preview_retract') {
              return { kind: 'retract' as const, chars: event.chars }
            }
            return { kind: 'reset' as const }
          })
        )
      )
    }, ANSWER_PREVIEW_THROTTLE_MS)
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
        buildUserMessage(userMessageId, input.query, input.mentions)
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
      projection: createRuntimeEventProjectionState(),
      hasStartedThinking: false,
      commitErrorToMessage: input.commitErrorToMessage ?? true,
      submittedPrompt: input.query,
      submittedMentions: input.mentions,
      thinkingThrottle: this.makeThrottle(sessionId, loadingMessageId),
      previewThrottle: this.makePreviewThrottle(sessionId, loadingMessageId),
      timelineThrottle: this.makeTimelineThrottle(sessionId, loadingMessageId),
    }
    this.patch(sessionId, { isProcessing: true, lastRunOutcome: null })
    this.emit()
    return { loadingMessageId, userMessageId }
  }

  startBranchTurn(sessionId: string, input: StartBranchTurnInput): { loadingMessageId: number } {
    const runtime = this.ensure(sessionId)
    flushTurnThrottles(runtime.activeRun)

    const loadingMessageId = input.loadingMessageId ?? this.allocateMessageId(sessionId)
    const thinkingStartTime = Date.now()

    this.dispatchSilent(
      sessionId,
      chatPageActions.replaceHistory([
        ...input.visibleMessages,
        buildLoadingMessage(loadingMessageId, thinkingStartTime),
      ])
    )

    runtime.activeRun = {
      runId: null,
      requestId: input.requestId,
      loadingMessageId,
      userMessageId: input.userMessageId,
      thinkingStartTime,
      projection: createRuntimeEventProjectionState(),
      hasStartedThinking: false,
      commitErrorToMessage: input.commitErrorToMessage ?? true,
      thinkingThrottle: this.makeThrottle(sessionId, loadingMessageId),
      previewThrottle: this.makePreviewThrottle(sessionId, loadingMessageId),
      timelineThrottle: this.makeTimelineThrottle(sessionId, loadingMessageId),
    }
    this.patch(sessionId, { isProcessing: true, lastRunOutcome: null })
    this.emit()
    return { loadingMessageId }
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
    }
  }

  /** Explicit Stop: drop the local turn machinery and optionally the loading row. */
  cancelActiveRun(sessionId: string, options: { removeLoadingMessage?: boolean } = {}): void {
    const runtime = this.runtimes.get(sessionId)
    const run = runtime?.activeRun
    if (!runtime) {
      return
    }
    if (!run) {
      if (!runtime.snapshot.isProcessing) {
        return
      }
      this.patch(sessionId, {
        isProcessing: false,
        activeRunId: null,
        lastRunOutcome: 'cancelled',
      })
      this.emit()
      return
    }
    flushTurnThrottles(run)
    this.dispatchSilent(sessionId, chatPageActions.resetAnswerPreview(run.loadingMessageId))
    runtime.activeRun = null
    if (options.removeLoadingMessage) {
      this.dispatchSilent(sessionId, chatPageActions.removeLoadingMessage(run.loadingMessageId))
      if (run.userMessageId !== undefined) {
        this.dispatchSilent(sessionId, chatPageActions.removeMessage(run.userMessageId))
      }
    } else {
      this.dispatchSilent(
        sessionId,
        chatPageActions.settleRunTimelineTools(run.loadingMessageId, 'Stopped by user')
      )
      this.dispatchSilent(sessionId, chatPageActions.markSseComplete(run.loadingMessageId))
    }
    this.patch(sessionId, {
      isProcessing: false,
      activeRunId: null,
      lastRunOutcome: 'cancelled',
    })
    this.emit()
  }

  // ── Replay (events vs legacy) ────────────────────────────────────────────

  beginReplay(sessionId: string): void {
    const runtime = this.ensure(sessionId)
    if (runtime.replaying) {
      return
    }
    runtime.replaying = true
    runtime.replayBuffer = []
    this.patch(sessionId, { historyReady: false, hydrationSource: 'pending' })
    this.emit()
  }

  completeReplay(
    sessionId: string,
    _seq: number,
    transcriptSource?: 'events' | 'legacy'
  ): { needsLegacyHistory: boolean } {
    const runtime = this.ensure(sessionId)
    if (!runtime.replaying) {
      // Warm reconnect (no `beginReplay`): any missed events were ingested live
      // onto the existing transcript — there is nothing to rebuild, and we must
      // NOT reset `messages` (that would wipe an optimistic in-flight turn).
      return { needsLegacyHistory: false }
    }
    runtime.replaying = false
    const buffer = runtime.replayBuffer
    runtime.replayBuffer = []
    const replayAttentionSeq = latestAttentionSeq(buffer)

    if (buffer.length === 0) {
      if (transcriptSource === 'legacy') {
        // Pre-event-sourcing session: defer to the REST `/history` path.
        this.patch(sessionId, { hydrationSource: 'legacy', historyReady: false })
        this.emit()
        return { needsLegacyHistory: true }
      }
      // Brand-new (or empty) event-sourced session.
      this.patch(sessionId, {
        messages: [],
        historyReady: true,
        hydrationSource: 'events',
        isProcessing: false,
        activeRunId: null,
        lastRunOutcome: null,
        latestAttentionGlobalSeq: replayAttentionSeq,
      })
      this.emit()
      return { needsLegacyHistory: false }
    }

    let result: ReturnType<typeof buildChatHistoryFromEvents>
    try {
      result = buildChatHistoryFromEvents(buffer, runtime.nextMessageId)
    } catch (error) {
      console.error('Failed to rebuild chat history from runtime events:', error)
      const messageId = runtime.nextMessageId
      runtime.nextMessageId += 1
      runtime.activeRun = null
      this.patch(sessionId, {
        messages: [
          {
            id: messageId,
            role: 'system',
            content:
              'Could not restore this chat session. Select another session or start a new chat.',
            timestamp: getTimeCode(),
            ref: 'SYS-REPLAY-ERROR',
            document: null,
            attribution: null,
            artifacts: [],
            proposalGroups: [],
            toolPermissions: [],
          },
        ],
        historyReady: true,
        hydrationSource: 'events',
        isProcessing: false,
        activeRunId: null,
        lastRunOutcome: null,
        latestAttentionGlobalSeq: replayAttentionSeq,
      })
      this.applyPendingSessionState(sessionId)
      this.emit()
      return { needsLegacyHistory: false }
    }
    runtime.nextMessageId = result.nextMessageId

    this.patch(sessionId, {
      messages: result.messages,
      historyReady: true,
      hydrationSource: 'events',
      latestAttentionGlobalSeq: replayAttentionSeq,
    })

    if (result.inflightRun) {
      const { runId, loadingMessageId, userMessageId, thinkingStartTime, projection } =
        result.inflightRun
      runtime.activeRun = {
        runId,
        requestId: null,
        loadingMessageId,
        userMessageId,
        thinkingStartTime,
        projection,
        hasStartedThinking: true,
        commitErrorToMessage: true,
        thinkingThrottle: this.makeThrottle(sessionId, loadingMessageId),
        previewThrottle: this.makePreviewThrottle(sessionId, loadingMessageId),
        timelineThrottle: this.makeTimelineThrottle(sessionId, loadingMessageId),
      }
      this.patch(sessionId, {
        isProcessing: true,
        activeRunId: runId,
        lastRunOutcome: null,
      })
    } else {
      this.patch(sessionId, {
        isProcessing: false,
        activeRunId: null,
        lastRunOutcome: null,
      })
    }

    this.applyPendingSessionState(sessionId)
    this.emit()
    return { needsLegacyHistory: false }
  }

  /** Hydrate a legacy (pre-event) session from a REST-built transcript. */
  hydrateLegacy(sessionId: string, messages: ChatMessage[], nextMessageId: number): void {
    const runtime = this.ensure(sessionId)
    runtime.nextMessageId = nextMessageId
    this.patch(sessionId, {
      messages,
      historyReady: true,
      hydrationSource: 'legacy',
    })
    this.applyPendingSessionState(sessionId)
    this.emit()
  }

  /** Reset a session to empty (new session / cleared conversation). */
  reset(sessionId: string): void {
    const runtime = this.ensure(sessionId)
    flushTurnThrottles(runtime.activeRun)
    runtime.activeRun = null
    runtime.replaying = false
    runtime.replayBuffer = []
    runtime.pendingSessionState = null
    runtime.nextMessageId = 1
    this.patch(sessionId, {
      messages: [],
      isProcessing: false,
      historyReady: true,
      hydrationSource: 'events',
      activeRunId: null,
      lastRunOutcome: null,
      latestAttentionGlobalSeq: 0,
    })
    this.emit()
  }

  /** Drop every cached transcript. Used when the authenticated data owner changes. */
  clearAll(): void {
    for (const runtime of this.runtimes.values()) {
      flushTurnThrottles(runtime.activeRun)
    }
    this.snapshots.clear()
    this.runtimes.clear()
    this.lru = []
    this.protectedSessionId = null
    this.emit()
  }

  // ── Session-state sidecar (mutable answer-state hydration) ───────────────

  applySessionState(
    sessionId: string,
    message: {
      feedback_votes?: Record<string, 1 | -1>
      interactions?: Array<{
        interaction_id: string
        proposal_groups?: unknown[]
        posthoc_verification?: unknown
      }>
    }
  ): void {
    const runtime = this.ensure(sessionId)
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
      feedbackVotes,
      proposalGroups,
      postHocVerifications,
    }
    const snapshot = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
    if (snapshot.historyReady) {
      this.dispatch(sessionId, chatPageActions.mergeSessionState(pending))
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
    this.dispatchSilent(sessionId, chatPageActions.mergeSessionState(pending))
  }

  // ── Live ingest ──────────────────────────────────────────────────────────

  reportProtocolViolation(sessionId: string, runId: string | null, message: string): void {
    const runtime = this.ensure(sessionId)
    if (runId && runtime.protocolFailedRunIds.has(runId)) return
    if (runId) runtime.protocolFailedRunIds.add(runId)
    const activeRun = runtime.activeRun
    if (activeRun && (!runId || activeRun.runId === null || activeRun.runId === runId)) {
      flushTurnThrottles(activeRun)
      this.dispatch(
        sessionId,
        chatPageActions.commitAssistantError(
          activeRun.loadingMessageId,
          `Protocol violation: ${message}`
        )
      )
      this.finalizeTurn(sessionId, 'failed')
      return
    }

    const messageId = this.allocateMessageId(sessionId)
    this.dispatch(
      sessionId,
      chatPageActions.appendLoadingMessage({
        ...buildLoadingMessage(messageId, Date.now()),
        role: 'system',
        content: `Error: Protocol violation: ${message}`,
        isLoading: false,
        sseComplete: true,
      })
    )
  }

  ingestEnvelope(sessionId: string, envelope: RuntimeEnvelope): void {
    const runtime = this.ensure(sessionId)
    if (runtime.replaying) {
      runtime.replayBuffer.push(envelope)
      return
    }

    const { globalSeq, event } = envelope
    if (runtime.protocolFailedRunIds.has(event.run_id)) return

    if (isChatSessionAttentionEvent(event.event)) {
      const current = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
      if (globalSeq > current.latestAttentionGlobalSeq) {
        this.patch(sessionId, { latestAttentionGlobalSeq: globalSeq })
        this.emit()
      }
    }

    if (
      event.event === 'answer_document' ||
      event.event === 'run_completed' ||
      event.event === 'run_failed'
    ) {
      runtime.activeRun?.previewThrottle.flush()
    }

    this.projectEvent(sessionId, runtime, event, globalSeq)
  }

  ingestTransientEvent(sessionId: string, event: RealtimeRuntimeEvent): void {
    const runtime = this.ensure(sessionId)
    if (runtime.replaying || runtime.protocolFailedRunIds.has(event.run_id)) return
    this.ensureRunForEnvelope(sessionId, runtime, event)
    const run = runtime.activeRun
    if (!run) return
    if (
      event.event === 'answer_preview_delta' ||
      event.event === 'answer_preview_retract' ||
      event.event === 'answer_preview_reset'
    ) {
      run.previewThrottle.add(event)
      return
    }
    this.projectEvent(sessionId, runtime, event)
  }

  private projectEvent(
    sessionId: string,
    runtime: SessionRuntime,
    event: RuntimeStreamEvent,
    globalSeq?: number
  ): void {
    this.ensureRunForEnvelope(sessionId, runtime, event)

    const run = runtime.activeRun
    if (!run) {
      return
    }

    const now = Date.now()
    let projection: ReturnType<typeof projectRuntimeEvent>
    try {
      projection = projectRuntimeEvent(event, run.projection, {
        ...(globalSeq !== undefined ? { globalSeq } : {}),
        timestamp: now,
        elapsedMs: now - run.thinkingStartTime,
      })
    } catch (error) {
      if (!(error instanceof ProtocolViolation)) throw error
      runtime.protocolFailedRunIds.add(event.run_id)
      flushTurnThrottles(run)
      this.dispatch(
        sessionId,
        chatPageActions.commitAssistantError(
          run.loadingMessageId,
          `Protocol violation: ${error.message}`
        )
      )
      this.finalizeTurn(sessionId, 'failed')
      return
    }
    run.projection = projection.state
    if (projection.startedThinking) {
      run.hasStartedThinking = true
    }

    applyProjectionEffects(projection.effects, {
      dispatch: (action) => this.dispatch(sessionId, action),
      loadingMessageId: run.loadingMessageId,
      userMessageId: run.userMessageId,
      addThinkingChunk: run.thinkingThrottle.add,
      flushThinking: run.thinkingThrottle.flush,
      addRunTimelineItem: run.timelineThrottle.add,
      flushRunTimeline: run.timelineThrottle.flush,
      commitErrorToMessage: run.commitErrorToMessage,
    })

    if (projection.terminal !== null) {
      this.finalizeTurn(sessionId, projection.terminal)
    }
  }

  private ensureRunForEnvelope(
    sessionId: string,
    runtime: SessionRuntime,
    event: RuntimeStreamEvent
  ): void {
    if (runtime.activeRun?.runId === event.run_id) return

    if (event.event === 'run_started' && runtime.activeRun?.runId === null) {
      // Bind the locally-sent optimistic turn to its server run.
      runtime.activeRun.runId = event.run_id
      this.patch(sessionId, { activeRunId: event.run_id })
      this.emit()
      return
    }

    // A reconnect can legitimately begin at the first event after
    // run_started (including a terminal event). Never discard a persisted
    // answer merely because the local optimistic run state was lost while
    // the view was unmounted; create/adopt a row and project the event.
    this.startRemoteTurn(sessionId, event)
  }

  private startRemoteTurn(sessionId: string, event: RuntimeStreamEvent): void {
    const runtime = this.ensure(sessionId)
    const snapshot = this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT
    const startedEvent = event.event === 'run_started' ? event : null
    const query = startedEvent?.input ?? ''
    const rows =
      this.adoptRemoteTurnRows(snapshot.messages, query) ??
      this.appendRemoteTurnRows(sessionId, query, startedEvent)

    runtime.activeRun = {
      runId: event.run_id,
      requestId: null,
      loadingMessageId: rows.loadingMessageId,
      ...(rows.userMessageId !== undefined ? { userMessageId: rows.userMessageId } : {}),
      thinkingStartTime: Date.now(),
      projection: createRuntimeEventProjectionState(),
      hasStartedThinking: false,
      commitErrorToMessage: true,
      thinkingThrottle: this.makeThrottle(sessionId, rows.loadingMessageId),
      previewThrottle: this.makePreviewThrottle(sessionId, rows.loadingMessageId),
      timelineThrottle: this.makeTimelineThrottle(sessionId, rows.loadingMessageId),
    }
    this.patch(sessionId, {
      isProcessing: true,
      activeRunId: event.run_id,
      lastRunOutcome: null,
    })
    this.emit()
  }

  private adoptRemoteTurnRows(
    messages: ChatMessage[],
    query: string
  ): { loadingMessageId: number; userMessageId?: number } | null {
    const loadingTail = messages[messages.length - 1]
    const userTail = messages[messages.length - 2]
    if (loadingTail?.role !== 'strategist' || !loadingTail.isLoading) return null
    if (query && (userTail?.role !== 'user' || userTail.content !== query)) return null
    return {
      loadingMessageId: loadingTail.id,
      ...(userTail?.role === 'user' ? { userMessageId: userTail.id } : {}),
    }
  }

  private appendRemoteTurnRows(
    sessionId: string,
    query: string,
    startedEvent: Extract<RuntimeStreamEvent, { event: 'run_started' }> | null
  ): { loadingMessageId: number; userMessageId?: number } {
    const userMessageId = query ? this.allocateMessageId(sessionId) : undefined
    const loadingMessageId = this.allocateMessageId(sessionId)
    const thinkingStartTime = Date.now()
    if (query && userMessageId !== undefined) {
      this.dispatchSilent(
        sessionId,
        chatPageActions.appendUserMessage(
          buildUserMessage(userMessageId, query, mentionsFromRunStarted(startedEvent))
        )
      )
    }
    this.dispatchSilent(
      sessionId,
      chatPageActions.appendLoadingMessage(buildLoadingMessage(loadingMessageId, thinkingStartTime))
    )
    return {
      loadingMessageId,
      ...(userMessageId !== undefined ? { userMessageId } : {}),
    }
  }

  private finalizeTurn(sessionId: string, outcome: 'completed' | 'failed'): void {
    const runtime = this.runtimes.get(sessionId)
    const run = runtime?.activeRun
    if (!runtime || !run) {
      return
    }
    flushTurnThrottles(run)
    this.dispatch(sessionId, chatPageActions.markSseComplete(run.loadingMessageId))
    runtime.activeRun = null
    this.patch(sessionId, { isProcessing: false, activeRunId: null, lastRunOutcome: outcome })
    this.emit()
  }
}
