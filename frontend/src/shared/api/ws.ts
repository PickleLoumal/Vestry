/**
 * WebSocket chat transport (VES-168).
 *
 * One resident WebSocket is owned per session. Requests, responses, and
 * notifications use the same JSON-RPC-like
 * envelope as Codex app-server (without a `jsonrpc` member). Reconnects resume
 * from the last durable event cursor through a Vestry-namespaced bootstrap.
 */

import { Subscription, timer } from 'rxjs'

import {
  adjustWebSocketQueuedOps,
  recordWebSocketEvent,
  recordWebSocketProtocolError,
} from '@/lib/performanceMetrics'
import { getSupabaseAccessToken } from '@/lib/supabaseClient'
import { captureTelemetryError, recoverTelemetryFailure } from '@/lib/telemetry'
import { annotateFailure } from '../../../../packages/telemetry/sentry'
import {
  MemoryCitationSchema,
  type MemoryCitation,
  ProtocolViolation,
} from '@vestry/runtime-contracts'
import type { ChatAttachmentReferenceModel } from './generated/model'
import { isLocalAppMode } from './runtime'
import {
  type RuntimeEnvelope,
  type NormalizedToolDisplay,
  type ToolExecutionGroup,
  type ToolResultEvent,
  type RuntimeStreamEvent,
  safeParseRuntimeStreamEvent,
} from './streaming'
import { VESTRY_WS_SUBPROTOCOL, apiWebSocketUrl } from './websocket'

export type ChatClientRequest =
  | {
      id: string | number
      method: 'thread/turns/list'
      params: { threadId: string; beforeSequence?: number; limit?: number }
    }
  | {
      id: string | number
      method: 'vestry/subscribe'
      params: {
        sessionId: string
        afterSeq?: number
        accessToken?: string
      }
    }
  | {
      id: string | number
      method: 'turn/start'
      params: {
        threadId: string
        clientUserMessageId?: string
        input: ChatUserInput[]
        model?: string
        effort?: string
        responsesapiClientMetadata?: Record<string, string>
      }
    }
  | {
      id: string | number
      method: 'turn/steer'
      params: {
        threadId: string
        expectedTurnId: string
        clientUserMessageId?: string
        input: ChatUserInput[]
      }
    }
  | {
      id: string | number
      method: 'vestry/latencyObservation'
      params: {
        runId: string
        clientTurnId: string
        milestone: 'browser_first_agent_message_paint'
        elapsedMs: number
      }
    }
  | {
      id: string | number
      method: 'turn/interrupt'
      params: { threadId: string; turnId: string }
    }
  | {
      id: string | number
      method: 'thread/revert'
      params: { threadId: string; beforeTurnId: string }
    }
  | {
      id: string | number
      method: 'thread/fork'
      params: {
        threadId: string
        lastTurnId?: string
        beforeTurnId?: string
        attachmentSourceIds?: string[]
        excludeTurns?: boolean
      }
    }
  | {
      id: string | number
      method: 'vestry/toolPermission/resolve'
      params: {
        callId: string
        approved: boolean
        answers?: Record<string, string>
      }
    }

type ChatImageInput = ChatAttachmentReferenceModel & {
  type: 'image'
  detail?: 'auto' | 'low' | 'high' | 'original'
}

type ChatFileInput = ChatAttachmentReferenceModel & { type: 'file' }

export type ChatUserInput =
  | { type: 'text'; text: string; textElements?: Record<string, unknown>[] }
  | { type: 'mention'; name: string; path: string }
  | ChatImageInput
  | ChatFileInput

export type AnalysisOutcomes = Record<string, {
  status: 'succeeded' | 'failed' | 'cancelled'
  duration_ms: number | null
  exit_code: number | null
  error_code: string | null
  error_message: string | null
}>

export interface ChatTurnWire {
  analysisOutcomes?: AnalysisOutcomes
  id: string
  items: unknown[]
  itemsView: 'notLoaded' | 'summary' | 'full'
  error: Record<string, unknown> | null
  status: 'completed' | 'interrupted' | 'failed' | 'inProgress'
  startedAt: number | null
  completedAt: number | null
  durationMs: number | null
}

export type ChatThreadItem = { startedAtMs?: number | null } & (
  | {
      type: 'userMessage'
      id: string
      clientId: string | null
      content: ChatUserInput[]
    }
  | {
      type: 'agentMessage'
      id: string
      text: string
      phase: 'commentary' | 'final_answer' | null
      status?: 'completed' | 'retracted'
      memoryCitation?: MemoryCitation | null
    }
  | { type: 'reasoning'; id: string; summary: string[]; content: string[]; summaryRetracted?: boolean }
  | {
      type: 'contextCompaction'
      id: string
      source: 'automatic' | 'manual'
      status: 'inProgress' | 'completed' | 'failed'
      durationMs: number | null
    }
  | {
      type: 'commandExecution'
      id: string
      command: string
      cwd: string
      status: 'inProgress' | 'completed' | 'failed' | 'declined'
      aggregatedOutput: string | null
      exitCode: number | null
      durationMs: number | null
    }
  | {
      type: 'fileChange'
      id: string
      changes: Record<string, unknown>[]
      status: 'inProgress' | 'completed' | 'failed' | 'declined'
    }
  | {
      type: 'mcpToolCall'
      id: string
      callId?: string | null
      server: string
      tool: string
      status: 'inProgress' | 'completed' | 'failed'
      arguments: unknown
      result: unknown | null
      error: unknown | null
      durationMs: number | null
    }
  | {
      type: 'dynamicToolCall'
      id: string
      callId?: string | null
      namespace: string | null
      tool: string
      status: 'inProgress' | 'completed' | 'failed'
      arguments: unknown
      contentItems: unknown[] | null
      success: boolean | null
      durationMs: number | null
      display?: NormalizedToolDisplay | null
      executionGroup?: ToolExecutionGroup | null
      output?: unknown
      artifacts?: ToolResultEvent['artifacts']
      outcome?: ToolResultEvent['outcome']
      summary?: string | null
    }
)

export interface ItemStartedMessage {
  type: 'item/started'
  item: ChatThreadItem
  threadId: string
  turnId: string
  startedAtMs: number
}

export interface ItemCompletedMessage {
  type: 'item/completed'
  item: ChatThreadItem
  threadId: string
  turnId: string
  completedAtMs: number
}

export interface TurnLifecycleMessage {
  type: 'turn/started' | 'turn/completed'
  threadId: string
  turn: ChatTurnWire
}

export interface ChatItemDeltaMessage {
  type:
    | 'item/agentMessage/delta'
    | 'item/reasoning/summaryTextDelta'
    | 'item/reasoning/summaryPartAdded'
    | 'item/reasoning/textDelta'
    | 'item/commandExecution/outputDelta'
    | 'item/fileChange/patchUpdated'
  threadId: string
  turnId: string
  itemId: string
  delta?: string
  /** Absolute character offset for non-durable live text deltas. */
  textOffset?: number
  summaryIndex?: number
  contentIndex?: number
  changes?: Record<string, unknown>[]
}

export interface ChatErrorNotification {
  type: 'error'
  error: Record<string, unknown>
  willRetry: boolean
  threadId: string
  turnId: string
}

export type CanonicalChatNotification =
  | TurnLifecycleMessage
  | ItemStartedMessage
  | ItemCompletedMessage
  | ChatItemDeltaMessage
  | ChatErrorNotification

export class ChatWsRequestError extends Error {
  readonly code: string
  readonly data?: Record<string, unknown>

  isMissingActiveTurn(method?: string): boolean {
    if (method === 'turn/steer') return this.code === 'NO_ACTIVE_TURN'
    return method === 'turn/interrupt' && (
      this.code === 'NO_ACTIVE_TURN' || this.message.trim() === 'no active turn to interrupt'
    )
  }

  constructor(code: string, message: string, data?: Record<string, unknown>) {
    super(message)
    this.name = 'ChatWsRequestError'
    this.code = code
    this.data = data
  }
}

export type ChatWsStatus = 'idle' | 'connecting' | 'open' | 'closed'

export interface ChatWsHandlers {
  /** Explicit Vestry product sidecar, never a main-transcript lifecycle event. */
  onSidecarEnvelope?: (envelope: RuntimeEnvelope) => void
  /** Highest canonical seq replayed; the live tail follows. */
  onReplayComplete?: (
    seq: number, history?: ChatHistoryPagination, reportProgress?: () => void
  ) => void | Promise<void>
  /** Session-state sidecar (visible Turn tip + mutable answer-state hydration). */
  onSessionState?: (message: SessionStateMessage) => void
  /** Codex item lifecycle notification used to commit pending steer input. */
  onItemStarted?: (message: ItemStartedMessage) => void
  onItemCompleted?: (message: ItemCompletedMessage) => void
  onTurnStarted?: (message: TurnLifecycleMessage) => void
  onTurnCompleted?: (message: TurnLifecycleMessage) => void
  onThreadReverted?: (sequence: number) => void
  onThreadStarted?: (thread: Record<string, unknown>) => void
  /** The sole main-transcript input: one sequenced Codex v2 notification. */
  onCanonicalNotification?: (message: CanonicalChatNotification, globalSeq: number) => void
  onTransientNotification?: (message: ChatItemDeltaMessage) => void
  onProtocolViolation?: (error: Error, runId: string | null, seq: number) => void
  /** Called only when automatic recovery has stopped. */
  onBootstrapError?: (error: unknown) => void
  onStatusChange?: (status: ChatWsStatus) => void
}

/** Per-interaction mutable metadata carried by the {@link SessionStateMessage}. */
export interface SessionStateInteraction {
  interaction_id: string
  proposal_groups?: unknown[]
  approvals?: unknown[]
  posthoc_verification?: unknown
}

/**
 * Sidecar frame (VES-168 a-session-state). Sent before `replay_complete`,
 * carrying mutable metadata that does not live in the append-only event log:
 * the newest visible Turn, feedback votes, hydrated proposals, and verification.
 */
export interface SessionStateMessage {
  session_id: string
  active_tip_turn_id: string | null
  active_turn_id?: string | null
  feedback_votes: Record<string, 1 | -1>
  interactions: SessionStateInteraction[]
}

export interface ChatHistoryPagination {
  beforeSequence: number | null
  hasMore: boolean
}

export interface ChatHistoryPage extends ChatHistoryPagination {
  historyRevision: number
  notifications: unknown[]
  sessionState: Record<string, unknown>
}

export type ChatHistoryFrame =
  | { kind: 'canonical'; notification: CanonicalChatNotification; globalSeq: number }
  | { kind: 'sidecar'; envelope: RuntimeEnvelope }

type ChatServerEnvelope = {
  scope?: unknown
  id?: string | number
  method?: string
  seq?: unknown
  params?: unknown
  result?: unknown
  error?: unknown
}

export const parseChatSessionState = (params: Record<string, unknown>): SessionStateMessage => ({
  session_id: typeof params.sessionId === 'string' ? params.sessionId : '',
  active_tip_turn_id: typeof params.activeTipTurnId === 'string' ? params.activeTipTurnId : null,
  active_turn_id: typeof params.activeTurnId === 'string' ? params.activeTurnId : null,
  feedback_votes: isRecord(params.feedbackVotes) ? params.feedbackVotes as Record<string, 1 | -1> : {},
  interactions: Array.isArray(params.interactions) ? params.interactions as SessionStateInteraction[] : [],
})

const MAX_RECONNECT_ATTEMPTS = 8
const MAX_BACKOFF_MS = 15_000
const BOOTSTRAP_IDLE_MS = 60_000
const MAX_QUEUED_OPS = 512
const READ_ONLY_REQUESTS = new Set<ChatClientRequest['method']>([
  'thread/turns/list', 'vestry/subscribe', 'vestry/latencyObservation',
])
const UNSEQUENCED_CONTROL_NOTIFICATION_METHODS = new Set([
  'thread/started',
  'thread/reverted',
  'vestry/replay/completed',
  'vestry/session/state',
])

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)

const isChatThreadItem = (value: unknown): value is ChatThreadItem => {
  if (!isRecord(value) || typeof value.id !== 'string' || typeof value.type !== 'string')
    return false
  switch (value.type) {
    case 'userMessage':
      return (
        Array.isArray(value.content) &&
        (value.clientId === null ||
          value.clientId === undefined ||
          typeof value.clientId === 'string')
      )
    case 'agentMessage':
      return (
        typeof value.text === 'string' &&
        (value.phase === null || value.phase === 'commentary' || value.phase === 'final_answer') &&
        (value.status === undefined ||
          value.status === 'completed' ||
          value.status === 'retracted') &&
        (value.memoryCitation == null ||
          MemoryCitationSchema.safeParse(value.memoryCitation).success)
      )
    case 'reasoning':
      return Array.isArray(value.summary) && value.summary.every((part) => typeof part === 'string') &&
        Array.isArray(value.content) &&
        (value.summaryRetracted === undefined || typeof value.summaryRetracted === 'boolean')
    case 'contextCompaction':
      return (
        (value.source === 'automatic' || value.source === 'manual') &&
        (value.status === 'inProgress' ||
          value.status === 'completed' ||
          value.status === 'failed') &&
        (value.durationMs === null || typeof value.durationMs === 'number')
      )
    case 'commandExecution':
      return typeof value.command === 'string' && typeof value.status === 'string'
    case 'fileChange':
      return Array.isArray(value.changes) && typeof value.status === 'string'
    case 'mcpToolCall':
      return (
        typeof value.server === 'string' &&
        typeof value.tool === 'string' &&
        typeof value.status === 'string' &&
        (value.callId == null || typeof value.callId === 'string')
      )
    case 'dynamicToolCall':
      return (
        typeof value.tool === 'string' &&
        typeof value.status === 'string' &&
        (value.callId == null || typeof value.callId === 'string')
      )
    default:
      return false
  }
}

const dispatchSidecarEvent = (
  event: RuntimeStreamEvent,
  handlers: ChatWsHandlers,
  globalSeq: number,
  scope?: RuntimeEnvelope['scope']
): void => {
  handlers.onSidecarEnvelope?.({ globalSeq, event, ...(scope ? { scope } : {}) })
}

type ConnectionLifecycle =
  | { kind: 'stopped' }
  | { kind: 'acquiring'; scope: Subscription }
  | { kind: 'connected'; scope: Subscription; socket: WebSocket }
  | { kind: 'backoff'; scope: Subscription }

/**
 * A resident chat WebSocket bound to a single session. Survives route changes
 * (the provider keeps one instance) and reconnects with `after_seq` continuity.
 */
export class ChatWsClient {
  private lifecycle: ConnectionLifecycle = { kind: 'stopped' }

  private get socket(): WebSocket | null {
    return this.lifecycle.kind === 'connected' ? this.lifecycle.socket : null
  }
  private sessionId: string | null = null
  private subscribeRequestId: string | null = null
  private handlers: ChatWsHandlers
  private lastSeq = 0
  private lastSeqBySession = new Map<string, number>()
  private status: ChatWsStatus = 'idle'
  private reconnectAttempts = 0
  private outboundQueue: ChatClientRequest[] = []
  private pendingRequests = new Map<
    string | number,
    {
      resolve: (result: unknown) => void
      reject: (error: unknown) => void
      sent: boolean
      method: ChatClientRequest['method']
    }
  >()

  constructor(handlers: ChatWsHandlers = {}) {
    this.handlers = handlers
  }

  setHandlers(handlers: ChatWsHandlers): void {
    this.handlers = handlers
  }

  getStatus(): ChatWsStatus {
    return this.status
  }

  getLastSeq(): number {
    return this.lastSeq
  }

  /**
   * Forget the cached cursor for a session so the next `connect(sessionId, 0)`
   * triggers a full replay from `after_seq=0` instead of resuming from the
   * remembered `lastSeqBySession`. Used when the resident store evicts a
   * session (LRU) or when a full transcript rebuild is required.
   */
  resetSessionSeq(sessionId: string): void {
    this.lastSeqBySession.delete(sessionId)
    if (this.sessionId === sessionId) {
      this.lastSeq = 0
    }
  }

  /** Forget all session-local transport state. Used when the authenticated user changes. */
  resetAllSessionState(): void {
    this.close()
    this.sessionId = null
    this.lastSeq = 0
    this.lastSeqBySession.clear()
    this.reconnectAttempts = 0
  }

  /** Connect (or re-point) to a session. Replays from `afterSeq`. */
  async connect(sessionId: string, afterSeq = 0): Promise<void> {
    const previousSessionId = this.sessionId
    const isSessionSwitch = previousSessionId !== sessionId
    if (previousSessionId) {
      this.lastSeqBySession.set(previousSessionId, this.lastSeq)
    }

    if (isSessionSwitch) {
      this.disposeConnection()
      if (previousSessionId !== null) {
        this.rejectAllRequests('THREAD_CHANGED', 'chat request belongs to the previous thread')
        this.clearOutboundQueue()
      }
    }

    // An explicit connect after stopping gets a fresh retry budget. Repeated
    // connect calls during an active backoff must not reset it.
    if (this.lifecycle.kind === 'stopped') this.reconnectAttempts = 0
    this.sessionId = sessionId
    this.lastSeq =
      this.lastSeqBySession.get(sessionId) ?? (previousSessionId === null ? afterSeq : 0)
    await this.open()
  }

  private async open(): Promise<void> {
    if (!this.sessionId || this.lifecycle.kind !== 'stopped') return
    const scope = new Subscription()
    this.subscribeRequestId = null
    this.lifecycle = { kind: 'acquiring', scope }
    let stage = 'access_token'
    let lastProgress = performance.now()
    const checkProgress = () => {
      const remaining = BOOTSTRAP_IDLE_MS - (performance.now() - lastProgress)
      if (remaining > 0) {
        watchdog = setTimeout(checkProgress, remaining)
      } else {
        this.retryConnection(scope, new ChatWsRequestError(
          'CHAT_BOOTSTRAP_TIMEOUT', 'Chat subscription stopped responding',
          { stage, failure_type: 'TimeoutError' }
        ))
      }
    }
    let watchdog = setTimeout(checkProgress, BOOTSTRAP_IDLE_MS)
    scope.add(() => clearTimeout(watchdog))
    this.setStatus('connecting')
    try {
      const token = isLocalAppMode() ? null : await Promise.race([
        getSupabaseAccessToken(),
        new Promise<null>(resolve => scope.add(() => resolve(null))),
      ])
      if (scope.closed) return
      stage = 'connect'
      lastProgress = performance.now()
      const protocols = [VESTRY_WS_SUBPROTOCOL]

      const url = apiWebSocketUrl('/agents/ws')
      const socket = new WebSocket(url, protocols)
      this.lifecycle = { kind: 'connected', scope, socket }
      scope.add(() => {
        socket.onopen = socket.onmessage = socket.onerror = socket.onclose = null
        socket.close()
      })
      const subscribeRequestId = crypto.randomUUID()
      this.subscribeRequestId = subscribeRequestId

      socket.onopen = () => {
        // Ignore a socket that has since been superseded or torn down.
        if (this.socket !== socket) return
        stage = 'replay'
        lastProgress = performance.now()
        this.setStatus('open')
        void this.request({
          id: subscribeRequestId,
          method: 'vestry/subscribe',
          params: {
            sessionId: this.sessionId as string,
            afterSeq: this.lastSeq,
            ...(token ? { accessToken: token } : {}),
          },
        })
          .then(() => {
            if (!scope.closed) {
              clearTimeout(watchdog)
              this.reconnectAttempts = 0
              recoverTelemetryFailure('chat_ws_connect_failed', this.sessionId ?? undefined)
            }
          })
          .catch((error: unknown) => {
            if (scope.closed) return
            const retryable =
              !(error instanceof ChatWsRequestError) ||
              error.data?.retryable === true ||
              error.code === 'TRANSPORT_DISCONNECTED'
            if (retryable) {
              this.retryConnection(scope, error)
            } else {
              this.close()
              this.handlers.onBootstrapError?.(error)
            }
          })
        this.flushOutboundQueue()
      }
      const incoming: ChatServerEnvelope[] = []
      let subscriptionAckReceived = false
      // Local work can extend publication only once the server has replied.
      const reportReplayProgress = () => {
        if (subscriptionAckReceived && !scope.closed) lastProgress = performance.now()
      }
      let draining = false
      const drain = async () => {
        draining = true
        let head = 0
        let count = 0
        let deadline = performance.now() + 8
        try {
          while (head < incoming.length && this.socket === socket) {
            const message = incoming[head++]
            const before = this.lastSeq
            const result = this.handleEnvelope(message, reportReplayProgress)
            if (this.pendingRequests.has(subscribeRequestId)) {
              if (this.lastSeq > before) lastProgress = performance.now()
              if (stage === 'replay' && message.method === 'vestry/session/state') {
                stage = 'publish_replay'
                lastProgress = performance.now()
              }
            }
            if (result) {
              await result
              deadline = performance.now() + 8
              count = 0
            }
            if (++count >= 200 || performance.now() >= deadline) {
              if (head < incoming.length)
                await new Promise<void>((resolve) => setTimeout(resolve, 0))
              deadline = performance.now() + 8
              count = 0
            }
          }
        } catch (error) {
          if (this.socket === socket) {
            const message = incoming[head - 1]
            annotateFailure(error, 'chat.frame.project', {
              session_id: this.sessionId, request_id: subscribeRequestId,
              method: message?.method, seq: message?.seq,
            })
            captureTelemetryError(error, 'chat_history_projection_failed', {
              session_id: this.sessionId,
              request_id: subscribeRequestId,
              last_seq: this.lastSeq,
              method: message?.method,
              seq: message?.seq,
            })
            if (this.sessionId) this.resetSessionSeq(this.sessionId)
            this.handlers.onBootstrapError?.(error)
            this.close()
          }
        } finally {
          incoming.length = 0
          draining = false
        }
      }
      socket.onmessage = (raw) => {
        if (this.socket !== socket) return
        const message = this.parseMessage(raw.data)
        if (!message) return
        // The server acknowledges a subscription after its replay. Publish that
        // prefix before declaring recovery. Interrupts and rejections stay immediate.
        const subscriptionAck = !message.method && message.id === subscribeRequestId && !message.error
        if (subscriptionAck && !subscriptionAckReceived) {
          subscriptionAckReceived = true
          stage = 'publish_replay'
          lastProgress = performance.now()
        }
        if (
          !message.method && !subscriptionAck &&
          (typeof message.id === 'string' || typeof message.id === 'number')
        ) {
          this.handleResponse(message)
          return
        }
        incoming.push(message)
        if (!draining) void drain()
      }
      socket.onerror = () => {
        /* surfaced via onclose */
      }
      socket.onclose = (event) => {
        if (this.socket !== socket) return
        if ([1008, 4400, 4401, 4403, 4500].includes(event?.code)) {
          this.close()
          this.handlers.onBootstrapError?.(
            new ChatWsRequestError('CHAT_SUBSCRIPTION_REJECTED', 'Chat subscription was rejected')
          )
          return
        }
        this.retryConnection(scope, new ChatWsRequestError(
          'TRANSPORT_DISCONNECTED', 'Chat WebSocket disconnected',
          { close_code: event?.code, was_clean: event?.wasClean }
        ))
      }
    } catch (error) {
      if (!scope.closed) this.retryConnection(scope, error)
      throw error
    }
  }

  private static isCriticalRequest(request: ChatClientRequest): boolean {
    return (
      request.method === 'turn/start' ||
      request.method === 'turn/steer' ||
      request.method === 'turn/interrupt'
    )
  }

  private commitDurableSequence(seq: number): void {
    this.lastSeq = seq
    if (this.sessionId) this.lastSeqBySession.set(this.sessionId, seq)
    recordWebSocketEvent()
  }

  private reportProtocolError(
    error: Error,
    context: Record<string, unknown> = {},
    frame?: ChatServerEnvelope
  ): void {
    if (frame) annotateFailure(error, 'chat.frame.decode', {
      session_id: this.sessionId, method: frame.method, seq: frame.seq,
      request_id: this.subscribeRequestId,
      run_id: context.run_id,
    })
    recordWebSocketProtocolError()
    captureTelemetryError(error, 'chat_ws_protocol_invalid', {
      session_id: this.sessionId,
      request_id: this.subscribeRequestId,
      last_seq: this.lastSeq,
      ...context,
    })
  }

  private parseMessage(data: unknown): ChatServerEnvelope | null {
    if (typeof data !== 'string') {
      this.reportProtocolError(new ProtocolViolation('Non-text WebSocket message'))
      return null
    }
    let message: ChatServerEnvelope
    try {
      message = JSON.parse(data)
    } catch {
      // Do not attach the raw frame: it can contain conversation or financial data.
      this.reportProtocolError(new ProtocolViolation('Malformed WebSocket JSON'))
      return null
    }
    if (!isRecord(message)) {
      this.reportProtocolError(new ProtocolViolation('WebSocket envelope must be an object'))
      return null
    }
    return message
  }

  static parseHistoryNotifications(notifications: unknown[], sessionId?: string): ChatHistoryFrame[] {
    const frames: ChatHistoryFrame[] = []
    const decoder = new ChatWsClient({
      onCanonicalNotification: (notification, globalSeq) => frames.push({ kind: 'canonical', notification, globalSeq }),
      onSidecarEnvelope: (envelope) => frames.push({ kind: 'sidecar', envelope }),
      onProtocolViolation: (error) => { throw error },
    })
    decoder.sessionId = sessionId ?? null
    for (const notification of notifications) {
      if (!isRecord(notification)) throw new ProtocolViolation('Invalid history notification')
      const previousCount = frames.length
      decoder.handleEnvelope(notification)
      if (frames.length !== previousCount + 1) throw new ProtocolViolation('Invalid history notification')
    }
    return frames
  }

  private handleEnvelope(message: ChatServerEnvelope, reportProgress?: () => void): void | Promise<void> {
    const params =
      message.params && typeof message.params === 'object' && !Array.isArray(message.params)
        ? (message.params as Record<string, unknown>)
        : null
    if (this.sessionId && message.method && (
      (typeof params?.threadId === 'string' && params.threadId !== this.sessionId) ||
      (message.method === 'vestry/session/state' && params?.sessionId !== this.sessionId) ||
      (isRecord(message.scope) && typeof message.scope.threadId === 'string' && message.scope.threadId !== this.sessionId)
    )) {
      const error = new ProtocolViolation('Chat frame belongs to a different conversation')
      // A frame with the wrong identity must not be attached to this session's report.
      this.reportProtocolError(error, { method: message.method })
      if (!this.socket) {
        this.handlers.onProtocolViolation?.(error, null, this.lastSeq)
        return
      }
      this.resetSessionSeq(this.sessionId)
      this.close()
      this.handlers.onBootstrapError?.(error)
      return
    }
    const transient = message.seq === undefined &&
      (message.method === 'item/agentMessage/delta' ||
        message.method === 'item/reasoning/textDelta' ||
        message.method === 'item/reasoning/summaryTextDelta') &&
      Number.isSafeInteger(params?.textOffset) && Number(params?.textOffset) >= 0
    let durableSeq: number | null = null
    if (message.method && !transient && !UNSEQUENCED_CONTROL_NOTIFICATION_METHODS.has(message.method)) {
      if (!Number.isSafeInteger(message.seq) || Number(message.seq) <= 0) {
        this.reportProtocolError(new ProtocolViolation('Missing or invalid durable sequence'), {
          method: message.method,
        }, message)
        return
      }
      durableSeq = Number(message.seq)
      if (durableSeq <= this.lastSeq) return
    }
    const reportCanonicalContractViolation = (detail: string, runId: unknown): void => {
      const error = new ProtocolViolation(detail)
      this.reportProtocolError(error, {
        method: message.method,
        run_id: runId,
        seq: durableSeq,
      }, message)
      if (durableSeq !== null) this.handlers.onProtocolViolation?.(
        error,
        typeof runId === 'string' ? runId : null,
        durableSeq
      )
    }
    switch (message.method) {
      case 'vestry/work/update':
      case 'vestry/work/activity':
      case 'vestry/contextWindow/usageUpdated':
      case 'vestry/retrieval':
      case 'vestry/toolPermission/requested':
      case 'vestry/toolPermission/resolved':
      case 'vestry/tool/result':
      case 'vestry/evidence/frontierUpdated':
      case 'vestry/financialMission/updated':
      case 'vestry/verification/updated':
      case 'vestry/answer/document':
      case 'vestry/artifact/created': {
        const seq = durableSeq as number
        const eventNameByMethod = {
          'vestry/work/update': 'work_update',
          'vestry/work/activity': 'work_activity',
          'vestry/contextWindow/usageUpdated': 'context_window_usage',
          'vestry/retrieval': 'retrieval',
          'vestry/toolPermission/requested': 'tool_permission_request',
          'vestry/toolPermission/resolved': 'tool_permission_resolved',
          'vestry/tool/result': 'tool_result',
          'vestry/evidence/frontierUpdated': 'evidence_frontier_updated',
          'vestry/financialMission/updated': 'financial_mission_updated',
          'vestry/verification/updated': 'verification',
          'vestry/answer/document': 'answer_document',
          'vestry/artifact/created': 'artifact',
        } as const
        const eventParams = params ?? {}
        const parsed = safeParseRuntimeStreamEvent({
          ...eventParams,
          event: eventNameByMethod[message.method],
        })
        if (!parsed.success) {
          const error = parsed.error
          this.reportProtocolError(error, {
            method: message.method,
            run_id: eventParams.run_id,
            seq,
            validation_issues: parsed.error.issues,
          }, message)
          const runId = typeof eventParams.run_id === 'string' ? eventParams.run_id : null
          this.handlers.onProtocolViolation?.(error, runId, seq)
          return
        }
        let scope: RuntimeEnvelope['scope']
        if (message.scope !== undefined) {
          const candidate = message.scope
          if (!isRecord(candidate) ||
            typeof candidate.threadId !== 'string' || !candidate.threadId ||
            typeof candidate.turnId !== 'string' || !candidate.turnId ||
            (this.sessionId !== null && candidate.threadId !== this.sessionId) ||
            candidate.turnId !== parsed.data.run_id) {
            reportCanonicalContractViolation('Sidecar does not identify the active conversation', parsed.data.run_id)
            return
          }
          scope = { threadId: candidate.threadId, turnId: candidate.turnId }
        }
        this.commitDurableSequence(seq)
        dispatchSidecarEvent(parsed.data, this.handlers, seq, scope)
        return
      }
      case 'vestry/replay/completed': {
        const seq = typeof params?.seq === 'number' ? params.seq : this.lastSeq
        this.lastSeq = Math.max(this.lastSeq, seq)
        if (this.sessionId) {
          this.lastSeqBySession.set(this.sessionId, this.lastSeq)
        }
        const history = typeof params?.hasMore === 'boolean' &&
          (params.beforeSequence === null || (Number.isSafeInteger(params.beforeSequence) && Number(params.beforeSequence) > 0))
          ? { beforeSequence: params.beforeSequence as number | null, hasMore: params.hasMore }
          : undefined
        return this.handlers.onReplayComplete?.(this.lastSeq, history, reportProgress)
      }
      case 'vestry/session/state':
        if (!params) {
          this.reportProtocolError(new ProtocolViolation(`Invalid ${message.method} contract`), {}, message)
          return
        }
        this.handlers.onSessionState?.(parseChatSessionState(params))
        return
      case 'thread/reverted': {
        if (!this.sessionId || params?.threadId !== this.sessionId) return
        const sequence = params?.sequence
        if (typeof sequence !== 'number' || !Number.isSafeInteger(sequence) || sequence <= 0) {
          this.reportProtocolError(new ProtocolViolation('Invalid history revision'), {}, message)
          return
        }
        this.resetSessionSeq(this.sessionId)
        this.handlers.onThreadReverted?.(sequence)
        return
      }
      case 'thread/started': {
        if (!isRecord(params?.thread) || typeof params.thread.id !== 'string') {
          this.reportProtocolError(new ProtocolViolation(`Invalid ${message.method} contract`), {}, message)
          return
        }
        this.handlers.onThreadStarted?.(params.thread)
        return
      }
      case 'turn/started':
      case 'turn/completed': {
        const turn = params?.turn
        if (
          !turn ||
          typeof turn !== 'object' ||
          Array.isArray(turn) ||
          typeof (turn as Record<string, unknown>).id !== 'string' ||
          !Array.isArray((turn as Record<string, unknown>).items) ||
          typeof (turn as Record<string, unknown>).itemsView !== 'string' ||
          typeof (turn as Record<string, unknown>).status !== 'string' ||
          typeof params?.threadId !== 'string'
        ) {
          reportCanonicalContractViolation(
            `Invalid ${message.method} contract`,
            isRecord(turn) ? turn.id : null
          )
          return
        }
        const lifecycleMessage: TurnLifecycleMessage = {
          type: message.method,
          threadId: params.threadId,
          turn: turn as unknown as ChatTurnWire,
        }
        this.commitDurableSequence(durableSeq as number)
        this.handlers.onCanonicalNotification?.(lifecycleMessage, durableSeq as number)
        if (message.method === 'turn/started') {
          this.handlers.onTurnStarted?.(lifecycleMessage)
        } else {
          this.handlers.onTurnCompleted?.(lifecycleMessage)
        }
        return
      }
      case 'item/started': {
        const item = params?.item
        if (
          !isChatThreadItem(item) ||
          typeof params?.threadId !== 'string' ||
          typeof params.turnId !== 'string' ||
          typeof params.startedAtMs !== 'number'
        ) {
          reportCanonicalContractViolation('Invalid item/started contract', params?.turnId)
          return
        }
        const notification: ItemStartedMessage = {
          type: 'item/started',
          item,
          threadId: params.threadId,
          turnId: params.turnId,
          startedAtMs: params.startedAtMs,
        }
        this.commitDurableSequence(durableSeq as number)
        this.handlers.onCanonicalNotification?.(notification, durableSeq as number)
        this.handlers.onItemStarted?.(notification)
        return
      }
      case 'item/completed': {
        const item = params?.item
        if (
          !isChatThreadItem(item) ||
          (item.type === 'agentMessage' && item.phase === null && item.status !== 'retracted') ||
          typeof params?.threadId !== 'string' ||
          typeof params.turnId !== 'string' ||
          typeof params.completedAtMs !== 'number'
        ) {
          reportCanonicalContractViolation('Invalid item/completed contract', params?.turnId)
          return
        }
        const notification: ItemCompletedMessage = {
          type: 'item/completed',
          item,
          threadId: params.threadId,
          turnId: params.turnId,
          completedAtMs: params.completedAtMs,
        }
        this.commitDurableSequence(durableSeq as number)
        this.handlers.onCanonicalNotification?.(notification, durableSeq as number)
        this.handlers.onItemCompleted?.(notification)
        return
      }
      case 'item/agentMessage/delta':
      case 'item/reasoning/summaryTextDelta':
      case 'item/reasoning/summaryPartAdded':
      case 'item/reasoning/textDelta':
      case 'item/commandExecution/outputDelta':
      case 'item/fileChange/patchUpdated': {
        if (
          typeof params?.threadId !== 'string' ||
          typeof params.turnId !== 'string' ||
          typeof params.itemId !== 'string'
        ) {
          reportCanonicalContractViolation(`Invalid ${message.method} contract`, params?.turnId)
          return
        }
        const needsDelta =
          message.method !== 'item/reasoning/summaryPartAdded' &&
          message.method !== 'item/fileChange/patchUpdated'
        if (needsDelta && typeof params.delta !== 'string') {
          reportCanonicalContractViolation(`Invalid ${message.method} contract`, params.turnId)
          return
        }
        if (
          (message.method === 'item/reasoning/summaryTextDelta' ||
            message.method === 'item/reasoning/summaryPartAdded') &&
          (!Number.isSafeInteger(params.summaryIndex) || Number(params.summaryIndex) < 0)
        ) {
          reportCanonicalContractViolation(`Invalid ${message.method} contract`, params.turnId)
          return
        }
        if (
          message.method === 'item/reasoning/textDelta' &&
          typeof params.contentIndex !== 'number'
        ) {
          reportCanonicalContractViolation(`Invalid ${message.method} contract`, params.turnId)
          return
        }
        if (message.method === 'item/fileChange/patchUpdated' && !Array.isArray(params.changes)) {
          reportCanonicalContractViolation(`Invalid ${message.method} contract`, params.turnId)
          return
        }
        if (params.textOffset !== undefined &&
          (!Number.isSafeInteger(params.textOffset) || Number(params.textOffset) < 0)) {
          reportCanonicalContractViolation(`Invalid ${message.method} text offset`, params.turnId)
          return
        }
        const notification: ChatItemDeltaMessage = {
          type: message.method,
          threadId: params.threadId,
          turnId: params.turnId,
          itemId: params.itemId,
          ...(typeof params.delta === 'string' ? { delta: params.delta } : {}),
          ...(typeof params.textOffset === 'number' ? { textOffset: params.textOffset } : {}),
          ...(typeof params.summaryIndex === 'number' ? { summaryIndex: params.summaryIndex } : {}),
          ...(typeof params.contentIndex === 'number' ? { contentIndex: params.contentIndex } : {}),
          ...(Array.isArray(params.changes)
            ? { changes: params.changes as Record<string, unknown>[] }
            : {}),
        }
        if (transient) this.handlers.onTransientNotification?.(notification)
        else {
          this.commitDurableSequence(durableSeq as number)
          this.handlers.onCanonicalNotification?.(notification, durableSeq as number)
        }
        return
      }
      case 'error': {
        if (
          !isRecord(params?.error) ||
          typeof params?.willRetry !== 'boolean' ||
          typeof params.threadId !== 'string' ||
          typeof params.turnId !== 'string'
        ) {
          reportCanonicalContractViolation('Invalid error notification contract', params?.turnId)
          return
        }
        const notification: ChatErrorNotification = {
          type: 'error',
          error: params.error,
          willRetry: params.willRetry,
          threadId: params.threadId,
          turnId: params.turnId,
        }
        this.commitDurableSequence(durableSeq as number)
        this.handlers.onCanonicalNotification?.(notification, durableSeq as number)
        return
      }
    }

    this.handleResponse(message)
  }

  private handleResponse(message: ChatServerEnvelope): void {
    const requestId =
      typeof message.id === 'string' || typeof message.id === 'number' ? message.id : null
    if (requestId === null) {
      this.reportProtocolError(new ProtocolViolation('Missing WebSocket response ID'), {}, message)
      return
    }
    const pending = this.pendingRequests.get(requestId)
    this.pendingRequests.delete(requestId)
    if (message.error && typeof message.error === 'object' && !Array.isArray(message.error)) {
      const value = message.error as Record<string, unknown>
      const data =
        value.data && typeof value.data === 'object' && !Array.isArray(value.data)
          ? (value.data as Record<string, unknown>)
          : undefined
      const error = new ChatWsRequestError(
        typeof data?.code === 'string'
          ? data.code
          : typeof value.code === 'number'
            ? String(value.code)
            : 'REQUEST_FAILED',
        typeof value.message === 'string' ? value.message : 'Chat request failed',
        data
      )
      // The backend owns permanent bootstrap defects. Retriable bootstrap
      // failures reach Sentry only if transport recovery is exhausted.
      if (
        !error.isMissingActiveTurn(pending?.method) &&
        !['CHAT_BOOTSTRAP_FAILED', 'CHAT_AUTH_REQUIRED', 'INTERNAL_ERROR'].includes(error.code)
      ) {
        captureTelemetryError(error, 'chat_ws_request_failed', {
          session_id: this.sessionId,
          request_id: requestId,
          method: pending?.method,
          error_code: error.code,
          error_details: data,
        })
      }
      pending?.reject(error)
      return
    }
    pending?.resolve(message.result ?? {})
  }

  /** Send a request now if open; otherwise queue until the socket reconnects. */
  send(request: ChatClientRequest): void {
    if (this.lifecycle.kind === 'stopped') {
      throw new ChatWsRequestError('TRANSPORT_CLOSED', 'connect a session before sending chat requests')
    }
    if (this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.sendNow(request)
      return
    }
    if (request.method === 'vestry/subscribe' || request.method === 'vestry/latencyObservation') {
      throw new ChatWsRequestError('TRANSPORT_DISCONNECTED', `${request.method} requires its original open socket`)
    }
    if (this.outboundQueue.length >= MAX_QUEUED_OPS) {
      const error = new ChatWsRequestError(
        'TURN_QUEUE_FULL',
        `chat transport queue reached its ${MAX_QUEUED_OPS}-request limit`
      )
      captureTelemetryError(error, 'chat_ws_send_failed', {
        session_id: this.sessionId,
        request_id: request.id,
        method: request.method,
      })
      throw error
    }
    this.outboundQueue.push(request)
    adjustWebSocketQueuedOps(1)
  }

  /** Send one correlated Codex method and resolve only its matching response. */
  request<Result>(request: ChatClientRequest): Promise<Result> {
    if (this.pendingRequests.has(request.id)) {
      const error = new ChatWsRequestError(
        'DUPLICATE_REQUEST_ID',
        `request id ${request.id} is already pending`
      )
      captureTelemetryError(error, 'chat_ws_send_failed', {
        session_id: this.sessionId,
        request_id: request.id,
        method: request.method,
      })
      return Promise.reject(error)
    }
    return new Promise<Result>((resolve, reject) => {
      this.pendingRequests.set(request.id, {
        resolve: (result) => resolve(result as Result),
        reject,
        sent: false,
        method: request.method,
      })
      try {
        this.send(request)
      } catch (error) {
        const pending = this.pendingRequests.get(request.id)
        this.pendingRequests.delete(request.id)
        pending?.reject(error)
      }
    })
  }

  private flushOutboundQueue(): void {
    // Keep the queue resident until each operation has actually been attempted.
    this.outboundQueue.sort((a, b) =>
      Number(ChatWsClient.isCriticalRequest(b)) - Number(ChatWsClient.isCriticalRequest(a))
    )
    while (this.socket?.readyState === WebSocket.OPEN && this.outboundQueue.length) {
      const request = this.outboundQueue.shift()
      if (!request) break
      adjustWebSocketQueuedOps(-1)
      try {
        this.sendNow(request)
      } catch {
        // sendNow settles this operation and retires the connection. The unsent
        // tail remains owned by the queue for the next connection.
        break
      }
    }
  }

  private sendNow(request: ChatClientRequest): void {
    const state = this.lifecycle
    if (state.kind !== 'connected') {
      throw new ChatWsRequestError('TRANSPORT_DISCONNECTED', 'chat socket is not connected')
    }
    try {
      if (state.socket.readyState !== WebSocket.OPEN) {
        throw new ChatWsRequestError('TRANSPORT_DISCONNECTED', 'chat socket is not open')
      }
      state.socket.send(JSON.stringify(request))
      const pending = this.pendingRequests.get(request.id)
      if (pending) pending.sent = true
    } catch (error) {
      const pending = this.pendingRequests.get(request.id)
      this.pendingRequests.delete(request.id)
      pending?.reject(error)
      this.retryConnection(state.scope, error, request)
      throw error
    }
  }

  private disposeConnection(): void {
    const previous = this.lifecycle
    this.lifecycle = { kind: 'stopped' }
    if (previous.kind !== 'stopped') previous.scope.unsubscribe()
  }

  private retryConnection(scope: Subscription, failure: unknown, failedRequest?: ChatClientRequest): void {
    if (scope.closed) return
    const exhausted = this.reconnectAttempts >= MAX_RECONNECT_ATTEMPTS
    const interrupted = [...this.pendingRequests]
      .filter(([, request]) => request.sent && !READ_ONLY_REQUESTS.has(request.method))
      .map(([id, request]) => ({ id, method: request.method }))
    if (failedRequest && !READ_ONLY_REQUESTS.has(failedRequest.method)) {
      interrupted.push({ id: failedRequest.id, method: failedRequest.method })
    }
    if (exhausted || interrupted.length) {
      const details = failure instanceof ChatWsRequestError ? failure.data : undefined
      captureTelemetryError(failure, exhausted ? 'chat_ws_connect_failed' : 'chat_ws_send_failed', {
        session_id: this.sessionId,
        request_id: interrupted[0]?.id ?? this.subscribeRequestId,
        method: interrupted[0]?.method ?? 'vestry/subscribe',
        interrupted_operations: interrupted,
        retry_count: this.reconnectAttempts,
        last_seq: this.lastSeq,
        stage: details?.stage,
        failure_type: details?.failure_type,
        close_code: details?.close_code,
      })
    }
    if (exhausted) {
      this.close()
      this.handlers.onBootstrapError?.(new ChatWsRequestError(
        'CHAT_RECONNECT_EXHAUSTED', 'Unable to reconnect to the conversation'
      ))
      return
    }
    this.disposeConnection()
    this.rejectSentRequests('TRANSPORT_DISCONNECTED', 'chat transport disconnected before the response arrived')
    const delay = Math.min(MAX_BACKOFF_MS, 500 * 2 ** this.reconnectAttempts++)
    const waiting = new Subscription()
    this.lifecycle = { kind: 'backoff', scope: waiting }
    waiting.add(timer(delay).subscribe(() => {
      this.disposeConnection()
      void this.open().catch(() => {}) // open reports failures and owns recovery
    }))
    this.setStatus('closed')
  }

  private setStatus(status: ChatWsStatus): void {
    if (this.status === status) return
    this.status = status
    this.handlers.onStatusChange?.(status)
  }

  private clearOutboundQueue(): void {
    adjustWebSocketQueuedOps(-this.outboundQueue.length)
    this.outboundQueue = []
  }

  private rejectSentRequests(code: string, message: string): void {
    for (const [requestId, pending] of this.pendingRequests) {
      if (!pending.sent) continue
      this.pendingRequests.delete(requestId)
      pending.reject(new ChatWsRequestError(code, message))
    }
  }

  private rejectAllRequests(code: string, message: string): void {
    for (const pending of this.pendingRequests.values()) {
      pending.reject(new ChatWsRequestError(code, message))
    }
    this.pendingRequests.clear()
  }

  close(): void {
    this.disposeConnection()
    this.rejectAllRequests('TRANSPORT_CLOSED', 'chat transport was closed')
    this.clearOutboundQueue()
    this.setStatus('closed')
  }
}
