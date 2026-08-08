/**
 * WebSocket chat transport (VES-168).
 *
 * Replaces the per-request SSE fetch with a single resident WebSocket per
 * session. The client sends typed ops (SQ) and receives server messages (EQ);
 * runtime events are validated with the existing Zod schema and dispatched to
 * handlers. Reconnects resume from the last `global_seq` via `after_seq`.
 */

import {
  adjustWebSocketQueuedOps,
  recordWebSocketEvent,
  recordWebSocketProtocolError,
} from '@/lib/performanceMetrics'
import { getSupabaseAccessToken } from '@/lib/supabaseClient'
import { ProtocolViolation } from './attribution'
import { getApiBaseUrl, isLocalAppMode } from './runtime'
import {
  type RealtimeRuntimeEvent,
  type RuntimeEnvelope,
  type RuntimeStreamEvent,
  type SseParserOptions,
  safeParseRuntimeStreamEvent,
} from './sse'

export type ChatClientOp =
  | {
      op: 'subscribe'
      session_id: string
      after_seq?: number
      access_token?: string
      capabilities?: ['work_activity']
    }
  | {
      op: 'user_turn'
      query: string
      model_profile_id: string
      current_route?: string | null
      active_ledger_id?: string | null
      enable_web_search?: boolean
      mentions?: Record<string, unknown>[]
      expected_active_tip_interaction_id?: string | null
      mode?: 'new' | 'edit' | 'regenerate'
      interaction_id?: string | null
      client_turn_id: string
      client_sent_at_ms?: number
    }
  | {
      op: 'latency_observation'
      run_id: string
      client_turn_id: string
      milestone: 'browser_first_preview_paint'
      elapsed_ms: number
    }
  | { op: 'interrupt'; run_id: string }
  | { op: 'tool_permission'; call_id: string; approved: boolean; answers?: Record<string, string> }
  | { op: 'approve' | 'reject'; proposal_id: string }

export interface ProposalDecisionMessage {
  proposal_id: string
  status: 'ok' | 'not_found' | 'conflict' | 'error'
  proposal?: unknown
  detail?: string
}

export type ChatWsStatus = 'idle' | 'connecting' | 'open' | 'closed'

export interface ChatWsHandlers extends SseParserOptions {
  /**
   * Envelope handler: receives `{globalSeq, event}` for every runtime event
   * (replay + live). Preferred for the event-sourced ingest path that needs
   * the session-monotonic cursor for idempotent projection. Fires before the
   * per-type `on*` handlers.
   */
  onEnvelope?: (envelope: RuntimeEnvelope) => void
  /** Live-first state; durable reasoning copies follow with a replay cursor. */
  onTransientEvent?: (event: RealtimeRuntimeEvent) => void
  /**
   * Highest persisted seq replayed completed; live tail follows.
   * `transcriptSource` distinguishes event-sourced sessions (`events`) from
   * pre-`chat_run_events` sessions (`legacy`) so the client can fall back to
   * the REST `/history` rendering path for the latter.
   */
  onReplayComplete?: (seq: number, transcriptSource?: 'events' | 'legacy') => void
  /** Session-state sidecar (active tip + mutable answer-state hydration). */
  onSessionState?: (message: SessionStateMessage) => void
  /** Proposal approve/reject result broadcast by the actor (B4). */
  onProposalDecision?: (message: ProposalDecisionMessage) => void
  onProtocolViolation?: (error: ProtocolViolation, runId: string | null, seq: number) => void
  onServerError?: (detail: string) => void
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
 * Sidecar frame (VES-168 a-session-state). Sent right after `replay_complete`,
 * carrying mutable metadata that does not live in the append-only event log:
 * the active branch tip, feedback votes, hydrated proposals, and verification.
 */
export interface SessionStateMessage {
  session_id: string
  active_tip_interaction_id: string | null
  feedback_votes: Record<string, 1 | -1>
  interactions: SessionStateInteraction[]
}

const WS_MARKER_SUBPROTOCOL = 'vestry.v1'
const MAX_BACKOFF_MS = 15_000
const MAX_DISTINCT_PROTOCOL_WARNINGS = 50

/**
 * Persisted sessions may contain the pre-contract `run_started.graph` field.
 * Keep the canonical parser strict; normalize only this known replay envelope
 * at the WebSocket compatibility boundary.
 */
const normalizePersistedRuntimeEvent = (value: unknown): unknown => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return value
  const event = value as Record<string, unknown>
  if (event.event !== 'run_started' || !Object.hasOwn(event, 'graph')) return value
  const { graph: _removedRuntimeIdentity, ...currentContract } = event
  return currentContract
}

const isRealtimeRuntimeEvent = (event: RuntimeStreamEvent): event is RealtimeRuntimeEvent => {
  switch (event.event) {
    case 'answer_preview_delta':
    case 'answer_preview_retract':
    case 'answer_preview_reset':
    case 'reasoning_window_started':
    case 'reasoning_delta':
    case 'reasoning_window_completed':
      return true
    default:
      return false
  }
}

const toWsUrl = (httpBase: string): string => {
  const base = httpBase.startsWith('http') ? httpBase : `${window.location.origin}${httpBase}`
  return `${base.replace(/^http/, 'ws')}/agents/ws`
}

const dispatchRuntimeEvent = (
  event: RuntimeStreamEvent,
  handlers: ChatWsHandlers,
  globalSeq: number
): void => {
  handlers.onEnvelope?.({ globalSeq, event })
  handlers.onEvent?.(event)
  switch (event.event) {
    case 'run_started':
      handlers.onRunStarted?.(event)
      break
    case 'work_update':
      handlers.onWorkUpdate?.(event)
      break
    case 'work_activity':
      handlers.onWorkActivity?.(event)
      break
    case 'retrieval':
      handlers.onRetrieval?.(event)
      break
    case 'tool_call':
      handlers.onToolCall?.(event)
      break
    case 'tool_permission_request':
      handlers.onToolPermissionRequest?.(event)
      break
    case 'tool_permission_resolved':
      handlers.onToolPermissionResolved?.(event)
      break
    case 'tool_result':
      handlers.onToolResult?.(event)
      break
    case 'verification':
      handlers.onVerification?.(event)
      break
    case 'reasoning_window_started':
      handlers.onReasoningWindowStarted?.(event)
      break
    case 'reasoning_delta':
      handlers.onReasoningDelta?.(event)
      break
    case 'reasoning_window_completed':
      handlers.onReasoningWindowCompleted?.(event)
      break
    case 'assistant_message_started':
      handlers.onAssistantMessageStarted?.(event)
      break
    case 'assistant_message_delta':
      handlers.onAssistantMessageDelta?.(event)
      break
    case 'assistant_message':
      handlers.onAssistantMessage?.(event)
      break
    case 'answer_preview_delta':
      handlers.onAnswerPreviewDelta?.(event)
      break
    case 'answer_preview_retract':
      handlers.onAnswerPreviewRetract?.(event)
      break
    case 'answer_preview_reset':
      handlers.onAnswerPreviewReset?.(event)
      break
    case 'answer_document':
      handlers.onAnswerDocument?.(event)
      break
    case 'artifact':
      handlers.onArtifact?.(event)
      break
    case 'run_completed':
      handlers.onRunCompleted?.(event)
      break
    case 'run_failed':
      handlers.onRunFailed?.(event)
      break
  }
}

/**
 * A resident chat WebSocket bound to a single session. Survives route changes
 * (the provider keeps one instance) and reconnects with `after_seq` continuity.
 */
export class ChatWsClient {
  private socket: WebSocket | null = null
  private sessionId: string | null = null
  private handlers: ChatWsHandlers
  private lastSeq = 0
  private lastSeqBySession = new Map<string, number>()
  private status: ChatWsStatus = 'idle'
  private reconnectAttempts = 0
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  private connectEpoch = 0
  // Guards the async window in `open()` (token fetch) so concurrent connect
  // calls can't race two sockets onto `this.socket`.
  private connecting = false
  private closedByCaller = false
  private pendingOps: ChatClientOp[] = []
  private loggedProtocolWarnings = new Set<string>()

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
    this.connecting = false
    this.clearPendingOps()
  }

  /** Connect (or re-point) to a session. Replays from `afterSeq`. */
  async connect(sessionId: string, afterSeq = 0): Promise<void> {
    const previousSessionId = this.sessionId
    const isSessionSwitch = previousSessionId !== sessionId
    if (isSessionSwitch) {
      this.connectEpoch += 1
    }

    if (previousSessionId) {
      this.lastSeqBySession.set(previousSessionId, this.lastSeq)
    }

    if (isSessionSwitch) {
      if (this.reconnectTimer) {
        clearTimeout(this.reconnectTimer)
        this.reconnectTimer = null
      }
      const previousSocket = this.socket
      this.socket = null
      previousSocket?.close()
      this.connecting = false
      this.reconnectAttempts = 0
    }

    this.sessionId = sessionId
    this.lastSeq =
      this.lastSeqBySession.get(sessionId) ?? (previousSessionId === null ? afterSeq : 0)
    this.closedByCaller = false
    await this.open(this.connectEpoch)
  }

  private async open(epoch = this.connectEpoch): Promise<void> {
    if (epoch !== this.connectEpoch) return
    if (!this.sessionId || this.connecting) return
    if (
      this.socket &&
      (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING)
    ) {
      return
    }

    // Hold the guard across the whole async body — the token fetch yields, and
    // a re-entrant open() during that yield must not spawn a second socket.
    this.connecting = true
    this.setStatus('connecting')
    try {
      const token = isLocalAppMode() ? '' : ((await getSupabaseAccessToken()) ?? '')
      if (epoch !== this.connectEpoch || this.closedByCaller || !this.sessionId) return
      const protocols = [WS_MARKER_SUBPROTOCOL]

      const url = toWsUrl(getApiBaseUrl())
      const socket = new WebSocket(url, protocols)
      this.socket = socket

      socket.onopen = () => {
        // Ignore a socket that has since been superseded or torn down.
        if (this.socket !== socket) return
        this.reconnectAttempts = 0
        this.setStatus('open')
        this.rawSend({
          op: 'subscribe',
          session_id: this.sessionId as string,
          after_seq: this.lastSeq,
          capabilities: ['work_activity'],
          ...(token ? { access_token: token } : {}),
        })
        const queuedOps = this.pendingOps.splice(0)
        adjustWebSocketQueuedOps(-queuedOps.length)
        for (const op of queuedOps) {
          this.rawSend(op)
        }
      }
      socket.onmessage = (raw) => {
        if (this.socket !== socket) return
        this.handleMessage(raw.data)
      }
      socket.onerror = () => {
        /* surfaced via onclose */
      }
      socket.onclose = () => {
        if (this.socket !== socket) return
        this.socket = null
        this.setStatus('closed')
        if (!this.closedByCaller) {
          this.scheduleReconnect()
        }
      }
    } finally {
      this.connecting = false
    }
  }

  private handleMessage(data: unknown): void {
    if (typeof data !== 'string') {
      recordWebSocketProtocolError()
      return
    }
    let message: { type?: string; seq?: number; data?: unknown; [k: string]: unknown }
    try {
      message = JSON.parse(data)
    } catch {
      recordWebSocketProtocolError()
      return
    }
    switch (message.type) {
      case 'event': {
        const seq = typeof message.seq === 'number' ? message.seq : 0
        if (seq <= this.lastSeq) return
        const normalizedEvent = normalizePersistedRuntimeEvent(message.data)
        const parsed = safeParseRuntimeStreamEvent(normalizedEvent)
        if (!parsed.success) {
          recordWebSocketProtocolError()
          const rawEvent =
            message.data && typeof message.data === 'object' && !Array.isArray(message.data)
              ? (message.data as Record<string, unknown>)
              : null
          this.handlers.onProtocolViolation?.(
            new ProtocolViolation('Invalid runtime event contract', parsed.error.issues),
            typeof rawEvent?.run_id === 'string' ? rawEvent.run_id : null,
            seq
          )
          if (import.meta.env?.DEV) {
            const eventName = typeof rawEvent?.event === 'string' ? rawEvent.event : 'unknown'
            const issueSummary = parsed.error.issues
              .map((issue) => `${issue.path.join('.') || '<root>'}: ${issue.message}`)
              .join(' | ')
            const warningKey = `${eventName}:${issueSummary}`
            if (
              this.loggedProtocolWarnings.size < MAX_DISTINCT_PROTOCOL_WARNINGS &&
              !this.loggedProtocolWarnings.has(warningKey)
            ) {
              this.loggedProtocolWarnings.add(warningKey)
              console.warn(`[ChatWs] ${eventName} validation failed: ${issueSummary}`)
            }
          }
          return
        }
        this.lastSeq = seq
        if (this.sessionId) {
          this.lastSeqBySession.set(this.sessionId, this.lastSeq)
        }
        recordWebSocketEvent()
        dispatchRuntimeEvent(parsed.data, this.handlers, seq)
        break
      }
      case 'transient_event': {
        const parsed = safeParseRuntimeStreamEvent(message.data)
        if (!parsed.success) {
          recordWebSocketProtocolError()
          const rawEvent =
            message.data && typeof message.data === 'object' && !Array.isArray(message.data)
              ? (message.data as Record<string, unknown>)
              : null
          this.handlers.onProtocolViolation?.(
            new ProtocolViolation('Invalid transient runtime event contract', parsed.error.issues),
            typeof rawEvent?.run_id === 'string' ? rawEvent.run_id : null,
            this.lastSeq
          )
          return
        }
        if (!isRealtimeRuntimeEvent(parsed.data)) {
          recordWebSocketProtocolError()
          this.handlers.onProtocolViolation?.(
            new ProtocolViolation('Non-realtime event sent through transient channel'),
            parsed.data.run_id,
            this.lastSeq
          )
          return
        }
        recordWebSocketEvent()
        this.handlers.onTransientEvent?.(parsed.data)
        break
      }
      case 'replay_complete': {
        const seq = typeof message.seq === 'number' ? message.seq : this.lastSeq
        this.lastSeq = Math.max(this.lastSeq, seq)
        if (this.sessionId) {
          this.lastSeqBySession.set(this.sessionId, this.lastSeq)
        }
        const transcriptSource =
          message.transcript_source === 'legacy' || message.transcript_source === 'events'
            ? message.transcript_source
            : undefined
        this.handlers.onReplayComplete?.(this.lastSeq, transcriptSource)
        break
      }
      case 'session_state':
        this.handlers.onSessionState?.(message as unknown as SessionStateMessage)
        break
      case 'proposal_decision':
        this.handlers.onProposalDecision?.(message as unknown as ProposalDecisionMessage)
        break
      case 'error':
        this.handlers.onServerError?.(String(message.detail ?? 'Unknown error'))
        break
    }
  }

  /** Send an op now if open; otherwise queue until the socket reconnects. */
  send(op: ChatClientOp): void {
    if (this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.rawSend(op)
      return
    }
    if (op.op !== 'subscribe') {
      this.pendingOps.push(op)
      adjustWebSocketQueuedOps(1)
    }
    void this.open(this.connectEpoch)
  }

  private rawSend(op: ChatClientOp): void {
    if (this.socket?.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(op))
    }
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer) return
    const delay = Math.min(MAX_BACKOFF_MS, 500 * 2 ** this.reconnectAttempts)
    this.reconnectAttempts += 1
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null
      void this.open(this.connectEpoch)
    }, delay)
  }

  private setStatus(status: ChatWsStatus): void {
    if (this.status === status) return
    this.status = status
    this.handlers.onStatusChange?.(status)
  }

  private clearPendingOps(): void {
    adjustWebSocketQueuedOps(-this.pendingOps.length)
    this.pendingOps = []
  }

  close(): void {
    this.closedByCaller = true
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    this.clearPendingOps()
    this.socket?.close()
    this.socket = null
    this.setStatus('closed')
  }
}
