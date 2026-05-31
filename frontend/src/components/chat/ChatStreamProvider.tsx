/**
 * Resident chat stream provider (VES-168 · F1).
 *
 * Mounted above the router so the chat WebSocket survives route changes
 * ("the agent process owns the session; the UI is just a subscriber"). It
 * owns a single {@link ChatWsClient}, the active-session binding, and the
 * typed op senders. Runtime events are delegated to the currently active
 * turn's handlers (set by the chat controller), keeping the existing
 * projector/reducer pipeline unchanged.
 */

import type { RuntimeStreamEvent } from '@/shared/api/streaming'
import {
  type ChatClientOp,
  ChatWsClient,
  type ChatWsHandlers,
  type ChatWsStatus,
  type ProposalDecisionMessage,
} from '@/shared/api/ws'
import {
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'

/** The events of the session's single in-flight turn (run_started .. terminal). */
export interface ActiveRunSnapshot {
  sessionId: string
  runId: string
  events: RuntimeStreamEvent[]
}

const TERMINAL_RUN_EVENTS = new Set(['run_completed', 'run_failed'])

const startActiveRun = (
  activeRuns: Map<string, ActiveRunSnapshot>,
  sessionId: string,
  event: RuntimeStreamEvent
) => {
  const active = { sessionId, runId: event.run_id, events: [event] }
  activeRuns.set(sessionId, active)
  return active.runId
}

const appendActiveRunEvent = (
  activeRuns: Map<string, ActiveRunSnapshot>,
  sessionId: string,
  event: RuntimeStreamEvent
) => {
  const active = activeRuns.get(sessionId)
  if (!active || active.runId !== event.run_id) return null
  active.events.push(event)
  if (!TERMINAL_RUN_EVENTS.has(event.event)) return active.runId
  activeRuns.delete(sessionId)
  return null
}

const trackRunEvent = (
  activeRuns: Map<string, ActiveRunSnapshot>,
  sessionId: string,
  event: RuntimeStreamEvent
) =>
  event.event === 'run_started'
    ? startActiveRun(activeRuns, sessionId, event)
    : appendActiveRunEvent(activeRuns, sessionId, event)

export interface ChatStreamContextValue {
  status: ChatWsStatus
  /** Bind the resident socket to a session and replay from `afterSeq`. */
  connect: (sessionId: string, afterSeq?: number) => void
  /** Install the active turn's runtime-event handlers (null to clear). */
  setRuntimeHandlers: (handlers: ChatWsHandlers | null) => void
  /** Install a proposal approve/reject result handler (null to clear). */
  setProposalDecisionHandler: (handler: ((m: ProposalDecisionMessage) => void) | null) => void
  /** Send any client op (the resident socket queues it if reconnecting). */
  send: (op: ChatClientOp) => void
  sendUserTurn: (op: Extract<ChatClientOp, { op: 'user_turn' }>) => void
  sendInterrupt: () => void
  sendToolPermission: (op: Extract<ChatClientOp, { op: 'tool_permission' }>) => void
  sendProposalDecision: (op: Extract<ChatClientOp, { op: 'approve' | 'reject' }>) => void
  getLastSeq: () => number
  /**
   * run_id of the session's currently-running turn, or null when idle.
   * Changes (non-null on `run_started`, null on terminal) so a remounting
   * view can detect "there is a turn in flight to resume".
   */
  activeRunId: string | null
  /** Snapshot of the in-flight turn's events so far (for lossless re-attach). */
  getActiveRun: (sessionId?: string) => ActiveRunSnapshot | null
}

const ChatStreamContext = createContext<ChatStreamContextValue | null>(null)

export function ChatStreamProvider({ children }: { children: ReactNode }) {
  const clientRef = useRef<ChatWsClient | null>(null)
  const runtimeHandlersRef = useRef<ChatWsHandlers | null>(null)
  const proposalHandlerRef = useRef<((m: ProposalDecisionMessage) => void) | null>(null)
  const [status, setStatus] = useState<ChatWsStatus>('idle')

  // Active-turn tracking lives in the resident provider (not the view) so it
  // survives route changes. Replay events are staged until `replay_complete`;
  // completed historical runs never become active, but in-flight replayed runs
  // can still be resumed by a remounting chat view.
  const activeRunsRef = useRef<Map<string, ActiveRunSnapshot>>(new Map())
  const currentSessionIdRef = useRef<string | null>(null)
  const replayBuffersRef = useRef<Map<string, ActiveRunSnapshot>>(new Map())
  const replayingSessionsRef = useRef<Set<string>>(new Set())
  const [activeRunId, setActiveRunId] = useState<string | null>(null)

  if (clientRef.current === null) {
    clientRef.current = new ChatWsClient()
  }

  useEffect(() => {
    const client = clientRef.current
    if (!client) return

    const trackActiveRun = (event: RuntimeStreamEvent) => {
      const sessionId = currentSessionIdRef.current
      if (!sessionId) return
      if (replayingSessionsRef.current.has(sessionId)) {
        trackRunEvent(replayBuffersRef.current, sessionId, event)
        return
      }

      const nextRunId = trackRunEvent(activeRunsRef.current, sessionId, event)
      if (currentSessionIdRef.current === sessionId) {
        setActiveRunId(nextRunId)
      }
    }

    // Stable delegating handlers: route runtime events to whichever turn is
    // active, and proposal decisions / status to their registered consumers.
    const delegate: ChatWsHandlers = {
      onEvent: (event) => {
        trackActiveRun(event)
        runtimeHandlersRef.current?.onEvent?.(event)
      },
      onRunStarted: (e) => runtimeHandlersRef.current?.onRunStarted?.(e),
      onPhase: (e) => runtimeHandlersRef.current?.onPhase?.(e),
      onRetrieval: (e) => runtimeHandlersRef.current?.onRetrieval?.(e),
      onToolCall: (e) => runtimeHandlersRef.current?.onToolCall?.(e),
      onToolPermissionRequest: (e) => runtimeHandlersRef.current?.onToolPermissionRequest?.(e),
      onToolPermissionResolved: (e) => runtimeHandlersRef.current?.onToolPermissionResolved?.(e),
      onToolResult: (e) => runtimeHandlersRef.current?.onToolResult?.(e),
      onVerification: (e) => runtimeHandlersRef.current?.onVerification?.(e),
      onReasoningDelta: (e) => runtimeHandlersRef.current?.onReasoningDelta?.(e),
      onReasoning: (e) => runtimeHandlersRef.current?.onReasoning?.(e),
      onAnswerDelta: (e) => runtimeHandlersRef.current?.onAnswerDelta?.(e),
      onArtifact: (e) => runtimeHandlersRef.current?.onArtifact?.(e),
      onRunCompleted: (e) => runtimeHandlersRef.current?.onRunCompleted?.(e),
      onRunFailed: (e) => runtimeHandlersRef.current?.onRunFailed?.(e),
      onReplayComplete: (seq) => {
        const sessionId = currentSessionIdRef.current
        if (sessionId) {
          replayingSessionsRef.current.delete(sessionId)
          const active = replayBuffersRef.current.get(sessionId) ?? null
          replayBuffersRef.current.delete(sessionId)
          if (active) {
            activeRunsRef.current.set(sessionId, active)
          }
          if (currentSessionIdRef.current === sessionId) {
            setActiveRunId(active?.runId ?? activeRunsRef.current.get(sessionId)?.runId ?? null)
          }
        }
        runtimeHandlersRef.current?.onReplayComplete?.(seq)
      },
      onProposalDecision: (m) => proposalHandlerRef.current?.(m),
      onStatusChange: setStatus,
    }
    client.setHandlers(delegate)
    return () => {
      client.close()
    }
  }, [])

  const connect = useCallback((sessionId: string, afterSeq = 0) => {
    currentSessionIdRef.current = sessionId
    replayBuffersRef.current.delete(sessionId)
    replayingSessionsRef.current.add(sessionId)
    setActiveRunId(activeRunsRef.current.get(sessionId)?.runId ?? null)
    void clientRef.current?.connect(sessionId, afterSeq)
  }, [])

  const setRuntimeHandlers = useCallback((handlers: ChatWsHandlers | null) => {
    runtimeHandlersRef.current = handlers
  }, [])

  const setProposalDecisionHandler = useCallback(
    (handler: ((m: ProposalDecisionMessage) => void) | null) => {
      proposalHandlerRef.current = handler
    },
    []
  )

  const send = useCallback((op: ChatClientOp) => {
    clientRef.current?.send(op)
  }, [])

  const sendUserTurn = useCallback((op: Extract<ChatClientOp, { op: 'user_turn' }>) => {
    clientRef.current?.send(op)
  }, [])

  const sendInterrupt = useCallback(() => {
    clientRef.current?.send({ op: 'interrupt' })
  }, [])

  const sendToolPermission = useCallback((op: Extract<ChatClientOp, { op: 'tool_permission' }>) => {
    clientRef.current?.send(op)
  }, [])

  const sendProposalDecision = useCallback(
    (op: Extract<ChatClientOp, { op: 'approve' | 'reject' }>) => {
      clientRef.current?.send(op)
    },
    []
  )

  const getLastSeq = useCallback(() => clientRef.current?.getLastSeq() ?? 0, [])

  const getActiveRun = useCallback((sessionId?: string): ActiveRunSnapshot | null => {
    const targetSessionId = sessionId ?? currentSessionIdRef.current
    const active = targetSessionId ? activeRunsRef.current.get(targetSessionId) : null
    if (!active) return null
    // Snapshot the events so the caller can replay synchronously without the
    // buffer mutating underneath it as live events keep arriving.
    return { sessionId: active.sessionId, runId: active.runId, events: [...active.events] }
  }, [])

  const value = useMemo<ChatStreamContextValue>(
    () => ({
      status,
      connect,
      setRuntimeHandlers,
      setProposalDecisionHandler,
      send,
      sendUserTurn,
      sendInterrupt,
      sendToolPermission,
      sendProposalDecision,
      getLastSeq,
      activeRunId,
      getActiveRun,
    }),
    [
      status,
      connect,
      setRuntimeHandlers,
      setProposalDecisionHandler,
      send,
      sendUserTurn,
      sendInterrupt,
      sendToolPermission,
      sendProposalDecision,
      getLastSeq,
      activeRunId,
      getActiveRun,
    ]
  )

  return <ChatStreamContext.Provider value={value}>{children}</ChatStreamContext.Provider>
}

export function useChatStream(): ChatStreamContextValue {
  const ctx = useContext(ChatStreamContext)
  if (ctx === null) {
    throw new Error('useChatStream must be used within a ChatStreamProvider')
  }
  return ctx
}
