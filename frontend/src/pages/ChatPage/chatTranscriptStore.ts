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

import type { ChatFileAttachment, ChatImageAttachment } from '@/components/chat/chatTurnQueue'
import {
  isChatSessionAttentionEvent,
  isChatTerminalAttentionStatus,
} from '@/features/chat/sessionListLifecycle'
import { recordWebSocketProtocolError } from '@/lib/performanceMetrics'
import {
  type PostHocVerificationRecord,
  parsePostHocVerificationRecord,
} from '@/shared/api/posthocVerification'
import type {
  FinancialMissionUpdatedEvent,
  RuntimeEnvelope,
  RuntimeStreamEvent,
} from '@/shared/api/streaming'
import type {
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
import { TranscriptSequences, type TranscriptSequenceRanges } from './transcriptSequences'
import { type ChatPageAction, chatPageActions, chatPageReducer } from './chatPageReducer'
import {
  THROTTLE_INTERVAL_MS,
  buildLoadingMessage,
  buildUserMessage,
  createBatchedThrottle,
  normalizeStoredProposalGroups,
  proposalGroupFromToolOutput,
  runTimelineItemKey,
  runtimeEventToRunTimelineItems,
  toolPermissionFromRuntimeRequest,
  toolPermissionFromRuntimeResolved,
  verificationSidecarToActivityStep,
} from './chatStreamUtils'
import { type ChatMention, chatMentionFromPath } from './mentions/types'
import type { ProposalGroupView } from './proposals/types'
import type {
  AnswerRevealOrigin,
  ChatMessage,
  ContextWindowUsage,
  MessageFeedback,
  RunTimelineItem,
  ThinkingTimelineEvent,
  ToolActivityDetails,
} from './types'

export type TranscriptHydrationSource = 'pending' | 'events'

/** Immutable, view-facing slice exposed through `useSyncExternalStore`. */
export interface ChatSessionSnapshot {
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
  hasStartedThinking: boolean
  submittedPrompt?: string
  submittedMentions?: ChatMention[]
  submittedImages?: ChatImageAttachment[]
  submittedFiles?: ChatFileAttachment[]
  thinkingThrottle: {
    add: (chunk: ThinkingTimelineEvent) => void
    flush: () => void
  }
  timelineThrottle: { add: (item: RunTimelineItem) => void; flush: () => void }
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
    activeRun: Omit<ActiveTurn, 'thinkingThrottle' | 'timelineThrottle' | 'answerThrottle'> | null
  }
}

interface SessionRuntime {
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

/**
 * A thinking item carries the full accumulated reasoning text and merges by
 * replacement, so only the last of a consecutive same-key run is observable.
 * Every other kind (tools especially) accumulates across updates and is kept.
 */
const replacesPendingThinking = (previous: RunTimelineItem, next: RunTimelineItem): boolean =>
  previous.kind === 'thinking' &&
  next.kind === 'thinking' &&
  runTimelineItemKey(previous) === runTimelineItemKey(next)

export class ChatTranscriptStore {
  private snapshots = new Map<string, ChatSessionSnapshot>()
  private runtimes = new Map<string, SessionRuntime>()
  private listeners = new Set<() => void>()
  private lru: string[] = []
  private protectedSessionId: string | null = null
  private readonly maxSessions: number
  private readonly onEvict?: (sessionId: string) => void
  private readonly onFinancialMissionUpdated?: (
    sessionId: string,
    mission: FinancialMissionUpdatedEvent['mission'],
    globalSeq: number,
    runId: string
  ) => void

  constructor(
    options: {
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
    return createBatchedThrottle<RunTimelineItem>(
      (items) => {
        // Publish the legacy reasoning field with the timeline, not per token.
        // Otherwise useSyncExternalStore observes a new message for every delta
        // even though the visible timeline is nominally coalesced.
        const latestThinking = items.findLast((item) => item.kind === 'thinking')
        if (latestThinking?.kind === 'thinking') {
          this.dispatchSilent(
            sessionId,
            chatPageActions.setReasoningText(loadingMessageId, latestThinking.text)
          )
        }
        this.dispatch(sessionId, chatPageActions.upsertRunTimelineItems(loadingMessageId, items))
      },
      RUN_TIMELINE_THROTTLE_MS,
      replacesPendingThinking
    )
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
    for (let index = current.messages.length - 1; index >= 0 && !steeringMatch; index -= 1) {
      const candidate = current.messages[index]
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
          status: 'accepted',
        })
      )
      return true
    }
    const clientId = message.item.clientId
    const localMessageIndex = clientId
      ? current.messages.findIndex((candidate) => candidate.clientUserMessageId === clientId)
      : -1
    if (localMessageIndex >= 0) {
      const messages = [...current.messages]
      const localMessage = messages[localMessageIndex]
      if (localMessage) {
        messages[localMessageIndex] = {
          ...localMessage,
          content: text || mentions.map((mention) => `@${mention.label_snapshot}`).join(' '),
          mentions: mentions.length > 0 ? mentions : undefined,
          images: images.length > 0 ? images : undefined,
          files: files.length > 0 ? files : undefined,
          interactionId: message.turnId,
        }
      }
      if (activeRun?.requestId === item.clientId) {
        activeRun.runId = message.turnId
      }
      this.patch(sessionId, {
        messages,
        ...(activeRun ? { activeRunId: message.turnId } : {}),
      })
      return true
    }

    const isSteeringMessage =
      activeRun?.userMessageId !== undefined ||
      current.messages.some(
        (candidate) => candidate.role === 'user' && candidate.interactionId === message.turnId
      )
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
    }
    let insertAt = -1
    for (let index = current.messages.length - 1; index >= 0; index -= 1) {
      const candidate = current.messages[index]
      if (
        candidate?.role === 'strategist' &&
        (candidate.interactionId === message.turnId ||
          (candidate.isLoading && candidate.id === runtime.activeRun?.loadingMessageId))
      ) {
        insertAt = index
        break
      }
    }
    const messages = [...current.messages]
    if (insertAt >= 0) messages.splice(insertAt, 0, committed)
    else messages.push(committed)
    if (activeRun) activeRun.userMessageId = messageId
    this.patch(sessionId, { messages })
    return true
  }

  // ── Canonical replay ─────────────────────────────────────────────────────

  beginReplay(sessionId: string): void {
    const runtime = this.ensure(sessionId)
    if (runtime.replaying) {
      return
    }
    runtime.replaying = true
    runtime.replayFrames = []
    runtime.replayFrameKeys.clear()
    runtime.seenThreadItemIds.clear()
    this.patch(sessionId, { historyReady: false, historyError: null, hydrationSource: 'pending' })
    this.emit()
  }

  failReplay(sessionId: string, message: string): void {
    const runtime = this.ensure(sessionId)
    runtime.replaying = false
    runtime.replayFrames = []
    runtime.replayFrameKeys.clear()
    this.patch(sessionId, { historyError: message })
    this.emit()
  }

  completeReplay(sessionId: string, seq: number): void {
    const runtime = this.ensure(sessionId)
    runtime.replaySeq = Math.max(runtime.replaySeq, seq)
    if (!runtime.replaying) {
      // Warm reconnect (no `beginReplay`): any missed events were ingested live
      // onto the existing transcript — there is nothing to rebuild, and we must
      // NOT reset `messages` (that would wipe an optimistic in-flight turn).
      if (this.getSnapshot(sessionId).historyError) {
        this.patch(sessionId, { historyError: null })
        this.emit()
      }
      return
    }
    runtime.replaying = false
    const frames = runtime.replayFrames.sort(
      (left, right) => transcriptFrameGlobalSeq(left) - transcriptFrameGlobalSeq(right)
    )
    runtime.replayFrames = []
    runtime.replayFrameKeys.clear()
    runtime.seenFrameKeys = new TranscriptSequences()
    for (const frame of frames) runtime.seenFrameKeys.add(transcriptFrameKey(frame))
    runtime.replaySeq = seq
    const replayAttentionSeq = frames.reduce((latest, frame) => {
      if (frame.kind === 'sidecar') {
        return isChatSessionAttentionEvent(frame.envelope.event.event)
          ? Math.max(latest, frame.envelope.globalSeq)
          : latest
      }
      return frame.kind === 'canonical' &&
        frame.notification.type === 'turn/completed' &&
        isChatTerminalAttentionStatus(frame.notification.turn.status)
        ? Math.max(latest, frame.globalSeq)
        : latest
    }, 0)
    flushTurnThrottles(runtime.activeRun)
    runtime.activeRun = null
    runtime.nextMessageId = 1
    runtime.seenThreadItemIds.clear()
    runtime.protocolFailedRunIds.clear()
    this.patch(sessionId, {
      messages: [],
      contextWindowUsage: null,
      historyReady: false,
      hydrationSource: 'events',
      isProcessing: false,
      activeRunId: null,
      lastRunOutcome: null,
      latestAttentionGlobalSeq: replayAttentionSeq,
    })
    for (const frame of frames) {
      if (frame.kind === 'canonical') {
        if (runtime.protocolFailedRunIds.has(canonicalNotificationRunId(frame.notification))) {
          continue
        }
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
      replayedRuntime.activeRun = null
    }
    this.patch(sessionId, {
      historyReady: true,
      historyError: null,
      isProcessing: replayedRuntime.activeRun !== null,
      activeRunId: replayedRuntime.activeRun?.runId ?? null,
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
    runtime.replayFrames = []
    runtime.replayFrameKeys.clear()
    runtime.seenFrameKeys.clear()
    runtime.replaySeq = 0
    runtime.sessionState = null
    runtime.seenThreadItemIds.clear()
    runtime.pendingSessionState = null
    runtime.protocolFailedRunIds.clear()
    runtime.nextMessageId = 1
    this.patch(sessionId, {
      messages: [],
      contextWindowUsage: null,
      isProcessing: false,
      historyReady: true,
      historyError: null,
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
    const before = this.getSnapshot(sessionId)
    this.applyCanonicalSilent(sessionId, runtime, notification)
    if (this.getSnapshot(sessionId) !== before) this.emit()
  }

  exportReplica(sessionId: string): ChatTranscriptReplica {
    const runtime = this.ensure(sessionId)
    // A replica is a materialized checkpoint, not a second event archive.
    // Drain pending UI projections so its cursor never runs ahead of its data.
    flushTurnThrottles(runtime.activeRun)
    const snapshot = this.getSnapshot(sessionId)
    let activeRun: ChatTranscriptReplica['runtime']['activeRun'] = null
    if (runtime.activeRun) {
      const {
        thinkingThrottle: _thinking,
        timelineThrottle: _timeline,
        answerThrottle: _answer,
        ...state
      } = runtime.activeRun
      activeRun = state
    }
    return structuredClone({
      historyReady: snapshot.historyReady,
      replaySeq: runtime.replaySeq,
      snapshot,
      runtime: {
        nextMessageId: runtime.nextMessageId,
        seenFrameKeys: runtime.seenFrameKeys.ranges,
        seenThreadItemIds: runtime.seenThreadItemIds,
        protocolFailedRunIds: runtime.protocolFailedRunIds,
        sessionState: runtime.sessionState,
        pendingSessionState: runtime.pendingSessionState,
        activeRun,
      },
    })
  }

  importReplica(sessionId: string, replica: ChatTranscriptReplica): void {
    if (!replica.historyReady && !replica.snapshot.historyError) return
    const runtime = this.ensure(sessionId)
    const snapshot = this.getSnapshot(sessionId)
    if (replica.snapshot.historyError && snapshot.historyReady) {
      this.failReplay(sessionId, replica.snapshot.historyError)
      return
    }
    if (snapshot.historyReady && replica.replaySeq < runtime.replaySeq) return
    const alreadyRepresented = runtime.seenFrameKeys.includes(replica.runtime.seenFrameKeys)
    if (snapshot.historyReady && alreadyRepresented) {
      this.patch(sessionId, { historyError: null })
      if (replica.runtime.sessionState) {
        this.applySessionState(sessionId, structuredClone(replica.runtime.sessionState))
      }
      return
    }
    flushTurnThrottles(runtime.activeRun)
    const checkpoint = structuredClone(replica)
    Object.assign(runtime, checkpoint.runtime, {
      seenFrameKeys: new TranscriptSequences(checkpoint.runtime.seenFrameKeys),
      replaying: false,
      replayFrames: [],
      replayFrameKeys: new Set<string>(),
      replaySeq: checkpoint.replaySeq,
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
    checkpoint.snapshot.messages = checkpoint.snapshot.messages.map((message) =>
      message.answerRevealOrigin ? { ...message, answerRevealOrigin: 'immediate' } : message
    )
    this.snapshots.set(sessionId, checkpoint.snapshot)
    this.emit()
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
          if (matchingRun) this.finalizeTurn(sessionId, status)
          else
            this.finalizeHistoricalTurn(
              sessionId,
              notification.turn.id,
              notification.turn.startedAt,
              notification.turn.durationMs
            )
        }
        return
      }
      case 'item/started': {
        const run = this.ensureCanonicalTurn(sessionId, runtime, notification.turnId)
        const startedItem = run.canonicalItems.get(notification.item.id)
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
        if (notification.item.type === 'agentMessage') {
          // Completion is an update to the item established at item/started,
          // not another opportunity to infer or reclassify its phase. Ignore
          // incomplete or contradictory lifecycle pairs at the projection
          // boundary so they cannot erase an already-visible answer.
          if (
            startedItem?.type !== 'agentMessage' ||
            startedItem.phase !== notification.item.phase
          ) {
            recordWebSocketProtocolError()
            return
          }
        }
        run.canonicalItems.set(notification.item.id, cloneThreadItem(notification.item))
        if (notification.item.type !== 'userMessage') {
          const projectedItem =
            notification.item.type === 'agentMessage' &&
            startedItem?.type === 'agentMessage' &&
            startedItem.text.length > 0
              ? { ...notification.item, text: startedItem.text }
              : notification.item
          this.projectCanonicalItem(
            sessionId,
            runtime,
            projectedItem,
            notification.completedAtMs,
            answerRevealOrigin
          )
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

  private ensureCanonicalTurn(
    sessionId: string,
    runtime: SessionRuntime,
    turnId: string
  ): ActiveTurn {
    if (runtime.activeRun?.runId === turnId) return runtime.activeRun
    if (runtime.activeRun?.runId === null) {
      runtime.activeRun.runId = turnId
      this.patch(sessionId, { activeRunId: turnId, isProcessing: true })
      return runtime.activeRun
    }
    flushTurnThrottles(runtime.activeRun)
    const rows = this.appendRemoteTurnRows(sessionId)
    const activeRun: ActiveTurn = {
      runId: turnId,
      requestId: null,
      loadingMessageId: rows.loadingMessageId,
      thinkingStartTime: Date.now(),
      sidecarMaxSeq: 0,
      evidenceFrontierVersionByCall: new Map(),
      canonicalItems: new Map(),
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
    startedAt: number | null,
    durationMs: number | null
  ): void {
    const message = (this.snapshots.get(sessionId) ?? EMPTY_SESSION_SNAPSHOT).messages.find(
      (candidate) => candidate.role === 'strategist' && candidate.interactionId === turnId
    )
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
    this.dispatch(sessionId, chatPageActions.markStreamComplete(message.id))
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
    switch (item.type) {
      case 'reasoning': {
        const text = [...item.summary, ...item.content].filter(Boolean).join('\n\n')
        const thinking: RunTimelineItem = {
          kind: 'thinking',
          itemId: item.id,
          text,
          completedAtMs,
        }
        if (text.length === 0 && completedAtMs === null) {
          // Keep the empty Thinking row without spending the first text paint.
          run.timelineThrottle.flush()
          this.dispatchSilent(sessionId, chatPageActions.setReasoningText(run.loadingMessageId, ''))
          this.dispatchSilent(
            sessionId,
            chatPageActions.upsertRunTimelineItems(run.loadingMessageId, [thinking])
          )
        } else {
          run.timelineThrottle.add(thinking)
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
            arguments: item.arguments,
            output: item.contentItems,
            durationMs: item.durationMs,
          }
        )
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
        previous.text += notification.delta ?? ''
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
        previous.content[notification.contentIndex ?? 0] =
          (previous.content[notification.contentIndex ?? 0] ?? '') + (notification.delta ?? '')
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
    _sessionId: string,
    runtime: SessionRuntime,
    notification: ChatErrorNotification
  ): void {
    const run = runtime.activeRun
    if (!run) return
    const message =
      typeof notification.error.message === 'string' ? notification.error.message : 'Unknown error'
    run.timelineThrottle.add({
      kind: 'error',
      itemId: `error:${notification.turnId}:${String(notification.error.code ?? message)}`,
      message,
      code: typeof notification.error.code === 'string' ? notification.error.code : undefined,
      retryable: notification.willRetry,
    })
  }

  private projectSidecarEnvelope(
    sessionId: string,
    runtime: SessionRuntime,
    envelope: RuntimeEnvelope,
    answerRevealOrigin: AnswerRevealOrigin = 'live'
  ): void {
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
          answerRevealOrigin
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

    this.projectSidecarEnvelope(sessionId, runtime, envelope)
  }

  private projectSidecarEvent(
    sessionId: string,
    runtime: SessionRuntime,
    event: ChatSidecarEvent,
    globalSeq?: number,
    answerRevealOrigin: AnswerRevealOrigin = 'live'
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
        const liveEvidence = materializedEvidenceFromToolOutput(event.output)
        if (liveEvidence.length > 0) {
          this.dispatch(
            sessionId,
            chatPageActions.upsertLiveEvidence(run.loadingMessageId, liveEvidence)
          )
        }
        if (event.status === 'success') {
          const proposalGroup = proposalGroupFromToolOutput(event.tool_name, event.output)
          if (proposalGroup) {
            this.dispatch(
              sessionId,
              chatPageActions.upsertProposalGroup(run.loadingMessageId, proposalGroup)
            )
          }
        }
        return
      }
      case 'evidence_frontier_updated': {
        const previousVersion = run.evidenceFrontierVersionByCall.get(event.cause_call_id) ?? -1
        if (event.frontier_version <= previousVersion) return
        run.evidenceFrontierVersionByCall.set(event.cause_call_id, event.frontier_version)
        if (event.added.length > 0) {
          this.dispatch(
            sessionId,
            chatPageActions.upsertLiveEvidence(run.loadingMessageId, event.added)
          )
        }
        run.timelineThrottle.add({
          kind: 'tool',
          callId: event.cause_call_id,
          toolName: event.added[0]?.item.tool_name ?? 'evidence',
          step: {
            type: 'log',
            agent: 'orchestrator',
            action: `Evidence proof ${event.proof_status}`,
            timestamp: now,
            metadata: {
              evidence_frontier_version: event.frontier_version,
              evidence_frontier_size: event.frontier_size,
              evidence_snapshot_hash: event.snapshot_hash,
              evidence_proof_status: event.proof_status,
              evidence_proof_attempts: event.proof_attempts,
              evidence_proof_error_type: event.proof_error_type,
            },
          },
        })
        return
      }
      case 'verification': {
        const step = verificationSidecarToActivityStep(event, context)
        run.timelineThrottle.add({
          kind: 'verification',
          itemId: `${event.run_id}:${event.sequence}`,
          verifier: event.verifier ?? 'verification',
          status: event.status,
          summary: event.summary,
          step,
        })
        return
      }
      case 'answer_document': {
        run.answerThrottle.flush()
        const itemId = event.final_response_identity.item_id
        const startedItem = run.canonicalItems.get(itemId)
        const currentMessage = this.getSnapshot(sessionId).messages.find(
          (message) => message.id === run.loadingMessageId
        )
        if (
          (startedItem &&
            (startedItem.type !== 'agentMessage' || startedItem.phase !== 'final_answer')) ||
          (currentMessage?.answerItemId !== undefined && currentMessage.answerItemId !== itemId)
        ) {
          recordWebSocketProtocolError()
          return
        }
        const answer = parseAttributedAnswer({
          document: event.document,
          attribution: event.attribution,
        })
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
    emit = true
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
    this.dispatchSilent(sessionId, chatPageActions.markStreamComplete(run.loadingMessageId))
    runtime.activeRun = null
    this.patch(sessionId, {
      isProcessing: false,
      activeRunId: null,
      lastRunOutcome: outcome,
    })
    if (emit) this.emit()
  }
}
