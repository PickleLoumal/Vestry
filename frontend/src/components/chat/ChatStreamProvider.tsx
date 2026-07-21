/**
 * Resident chat stream provider (VES-168 · F1 + event-sourcing b-provider-store).
 *
 * Mounted above the router so the chat WebSocket and the transcript store both
 * survive route changes ("the agent process owns the session; the UI is just a
 * subscriber"). It owns one {@link ChatWsClient} per resident session plus a
 * single {@link ChatTranscriptStore}, and performs **resident ingest**: WS
 * envelopes are projected into the store regardless of whether the chat view
 * is mounted, so navigating away or switching sessions mid-turn no longer
 * drops thinking steps or freezes the run.
 *
 * Cold session → full replay (`after_seq=0`) buffered then rebuilt via
 * `buildChatHistoryFromEvents`. Warm session (cached in the store) → incremental
 * tail from the remembered cursor; missed events ingest live onto the existing
 * transcript. Replay never re-hydrates a warm session.
 */

import {
  invalidateChatSessionList,
  isChatSessionAttentionEvent,
} from '@/features/chat/sessionListLifecycle'
import { type TelemetryEventProperties, captureTelemetryEvent } from '@/lib/telemetry'
import { ChatTranscriptStore } from '@/pages/ChatPage/chatTranscriptStore'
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

const monotonicNow = (): number =>
  typeof performance === 'undefined' ? Date.now() : performance.now()

const afterNextBrowserPaint = (callback: () => void): void => {
  if (typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
    setTimeout(callback, 0)
    return
  }
  // React's external-store update commits before the first callback. The
  // browser paints that commit between the two animation frames.
  window.requestAnimationFrame(() => window.requestAnimationFrame(callback))
}

const tokenTelemetryProperties = (
  usage:
    | {
        input_tokens?: number
        cached_input_tokens?: number
        output_tokens?: number
        reasoning_tokens?: number
      }
    | null
    | undefined,
  providerModel: string | null | undefined
): TelemetryEventProperties => ({
  ...(usage
    ? {
        input_tokens: usage.input_tokens ?? 0,
        cached_input_tokens: usage.cached_input_tokens ?? 0,
        output_tokens: usage.output_tokens ?? 0,
        reasoning_tokens: usage.reasoning_tokens ?? 0,
      }
    : {}),
  ...(providerModel ? { provider_model: providerModel } : {}),
})

const reportRunTelemetry = (
  event: RuntimeStreamEvent,
  {
    historyReady,
    reportedKeys,
  }: {
    historyReady: boolean
    reportedKeys: Set<string>
  }
): void => {
  if (!historyReady) return
  if (
    event.event !== 'run_started' &&
    event.event !== 'run_completed' &&
    event.event !== 'run_failed'
  ) {
    return
  }

  const key = `${event.run_id}:${event.event}`
  if (reportedKeys.has(key)) return
  reportedKeys.add(key)
  if (reportedKeys.size > 2_048) {
    const oldest = reportedKeys.values().next().value
    if (oldest) reportedKeys.delete(oldest)
  }

  if (event.event === 'run_started') {
    captureTelemetryEvent('chat_run_started')
    return
  }
  if (event.event === 'run_completed') {
    captureTelemetryEvent('chat_run_completed', {
      result: 'completed',
      ...tokenTelemetryProperties(event.output.usage, event.output.provider_model),
    })
    return
  }

  const cancelled = event.error.code === 'TURN_ABORTED'
  const cancellationReason = event.error.details?.reason
  captureTelemetryEvent(cancelled ? 'chat_run_cancelled' : 'chat_run_failed', {
    result: cancelled
      ? cancellationReason === 'interrupted'
        ? 'user_cancelled'
        : 'cancelled'
      : 'failed',
    error_code: event.error.code,
    ...tokenTelemetryProperties(event.usage, event.provider_model),
  })
}

export interface ChatStreamContextValue {
  status: ChatWsStatus
  /** The resident transcript store (subscribe via `useSyncExternalStore`). */
  store: ChatTranscriptStore
  /**
   * Bind the resident socket to a session. Cold sessions trigger a full replay
   * + rebuild; warm (cached) sessions resume the incremental tail.
   */
  connect: (sessionId: string) => void
  /** Install a proposal approve/reject result handler (null to clear). */
  setProposalDecisionHandler: (handler: ((m: ProposalDecisionMessage) => void) | null) => void
  sendUserTurn: (op: Extract<ChatClientOp, { op: 'user_turn' }>) => void
  sendInterrupt: () => void
  sendToolPermission: (op: Extract<ChatClientOp, { op: 'tool_permission' }>) => void
  sendProposalDecision: (op: Extract<ChatClientOp, { op: 'approve' | 'reject' }>) => void
}

const ChatStreamContext = createContext<ChatStreamContextValue | null>(null)

export function ChatStreamProvider({ children }: { children: ReactNode }) {
  const clientsRef = useRef<Map<string, ChatWsClient>>(new Map())
  const activeClientRef = useRef<ChatWsClient | null>(null)
  const storeRef = useRef<ChatTranscriptStore | null>(null)
  const proposalHandlerRef = useRef<((m: ProposalDecisionMessage) => void) | null>(null)
  const currentSessionIdRef = useRef<string | null>(null)
  const replayingSessionIdsRef = useRef<Set<string>>(new Set())
  const replayAttentionSessionIdsRef = useRef<Set<string>>(new Set())
  const clientTurnTimingsRef = useRef<Map<string, { sessionId: string; startedAt: number }>>(
    new Map()
  )
  const runClientTurnIdsRef = useRef<Map<string, string>>(new Map())
  const scheduledPaintRunIdsRef = useRef<Set<string>>(new Set())
  const reportedTelemetryKeysRef = useRef<Set<string>>(new Set())
  const [status, setStatus] = useState<ChatWsStatus>('idle')

  if (storeRef.current === null) {
    storeRef.current = new ChatTranscriptStore({
      // LRU eviction closes the matching transport and forgets its cursor so a
      // later revisit rebuilds from a full replay.
      onEvict: (sessionId) => {
        const client = clientsRef.current.get(sessionId)
        client?.resetSessionSeq(sessionId)
        client?.close()
        clientsRef.current.delete(sessionId)
        replayingSessionIdsRef.current.delete(sessionId)
        replayAttentionSessionIdsRef.current.delete(sessionId)
      },
    })
  }

  const store = storeRef.current

  const getOrCreateClient = useCallback((sessionId: string): ChatWsClient => {
    const existing = clientsRef.current.get(sessionId)
    if (existing) return existing

    const client = new ChatWsClient()
    const handlers: ChatWsHandlers = {
      onEnvelope: (envelope) => {
        const activeStore = storeRef.current
        if (!activeStore) return
        const wasHistoryReady = activeStore.getSnapshot(sessionId).historyReady
        reportRunTelemetry(envelope.event, {
          historyReady: wasHistoryReady,
          reportedKeys: reportedTelemetryKeysRef.current,
        })

        if (envelope.event.event === 'run_started') {
          const clientTurnId = envelope.event.metadata.client_turn_id
          const timing =
            typeof clientTurnId === 'string'
              ? clientTurnTimingsRef.current.get(clientTurnId)
              : undefined
          if (timing?.sessionId === sessionId) {
            runClientTurnIdsRef.current.set(envelope.event.run_id, clientTurnId)
          }
        }

        activeStore.ingestEnvelope(sessionId, envelope)
        if (isChatSessionAttentionEvent(envelope.event.event)) {
          if (replayingSessionIdsRef.current.has(sessionId)) {
            replayAttentionSessionIdsRef.current.add(sessionId)
          } else {
            invalidateChatSessionList()
          }
        }

        const terminal =
          envelope.event.event === 'run_completed' || envelope.event.event === 'run_failed'
        if (terminal && !scheduledPaintRunIdsRef.current.has(envelope.event.run_id)) {
          const clientTurnId = runClientTurnIdsRef.current.get(envelope.event.run_id)
          if (clientTurnId) clientTurnTimingsRef.current.delete(clientTurnId)
          runClientTurnIdsRef.current.delete(envelope.event.run_id)
        }
        if (
          terminal &&
          currentSessionIdRef.current !== sessionId &&
          !replayingSessionIdsRef.current.has(sessionId)
        ) {
          // The terminal envelope has already been projected and invalidated.
          // The cursor remains on this client for a later incremental revisit.
          client.close()
        }
      },
      onTransientEvent: (event) => {
        storeRef.current?.ingestTransientEvent(sessionId, event)
        if (
          event.event !== 'answer_preview_delta' ||
          scheduledPaintRunIdsRef.current.has(event.run_id)
        ) {
          return
        }
        const clientTurnId = runClientTurnIdsRef.current.get(event.run_id)
        const timing = clientTurnId ? clientTurnTimingsRef.current.get(clientTurnId) : undefined
        if (!clientTurnId || !timing || timing.sessionId !== sessionId) return

        scheduledPaintRunIdsRef.current.add(event.run_id)
        afterNextBrowserPaint(() => {
          const elapsedMs = Math.min(30 * 60 * 1000, monotonicNow() - timing.startedAt)
          client.send({
            op: 'latency_observation',
            run_id: event.run_id,
            client_turn_id: clientTurnId,
            milestone: 'browser_first_preview_paint',
            elapsed_ms: Math.max(0, Number(elapsedMs.toFixed(3))),
          })
          clientTurnTimingsRef.current.delete(clientTurnId)
          runClientTurnIdsRef.current.delete(event.run_id)
          scheduledPaintRunIdsRef.current.delete(event.run_id)
        })
      },
      onReplayComplete: (seq, transcriptSource) => {
        const activeStore = storeRef.current
        if (!activeStore) return

        activeStore.completeReplay(sessionId, seq, transcriptSource)
        replayingSessionIdsRef.current.delete(sessionId)
        if (replayAttentionSessionIdsRef.current.delete(sessionId)) {
          // Historical attention is already represented by the server summary;
          // one refresh after the replay is sufficient regardless of event count.
          invalidateChatSessionList()
        }
        if (
          currentSessionIdRef.current !== sessionId &&
          !activeStore.getSnapshot(sessionId).isProcessing
        ) {
          client.close()
        }
      },
      onSessionState: (message) => {
        storeRef.current?.applySessionState(sessionId, message)
      },
      onProposalDecision: (message) => proposalHandlerRef.current?.(message),
      onProtocolViolation: (error, runId) => {
        storeRef.current?.reportProtocolViolation(sessionId, runId, error.message)
      },
      onStatusChange: (nextStatus) => {
        if (nextStatus === 'connecting') {
          // Every socket open starts with an after_seq replay, including the
          // transport's own automatic reconnects.
          replayingSessionIdsRef.current.add(sessionId)
        }
        if (currentSessionIdRef.current === sessionId) setStatus(nextStatus)
      },
    }
    client.setHandlers(handlers)
    clientsRef.current.set(sessionId, client)
    return client
  }, [])

  useEffect(() => {
    return () => {
      for (const client of clientsRef.current.values()) client.close()
      clientsRef.current.clear()
      activeClientRef.current = null
      replayingSessionIdsRef.current.clear()
      replayAttentionSessionIdsRef.current.clear()
      clientTurnTimingsRef.current.clear()
      runClientTurnIdsRef.current.clear()
      scheduledPaintRunIdsRef.current.clear()
      reportedTelemetryKeysRef.current.clear()
    }
  }, [])

  const connect = useCallback(
    (sessionId: string) => {
      const activeStore = storeRef.current
      if (!activeStore) return

      const previousSessionId = currentSessionIdRef.current
      if (previousSessionId && previousSessionId !== sessionId) {
        const previousSnapshot = activeStore.getSnapshot(previousSessionId)
        if (!previousSnapshot.isProcessing) {
          clientsRef.current.get(previousSessionId)?.close()
        }
      }

      currentSessionIdRef.current = sessionId
      activeStore.setActiveSession(sessionId)
      const client = getOrCreateClient(sessionId)
      activeClientRef.current = client

      const clientStatus = client.getStatus?.() ?? 'idle'
      setStatus(clientStatus)
      if (clientStatus === 'open' || clientStatus === 'connecting') return

      const snapshot = activeStore.getSnapshot(sessionId)
      const warm = snapshot.historyReady && snapshot.hydrationSource !== 'pending'
      replayingSessionIdsRef.current.add(sessionId)
      replayAttentionSessionIdsRef.current.delete(sessionId)
      if (!warm) {
        // Cold: forget any cursor and replay the full active chain from scratch.
        client.resetSessionSeq(sessionId)
        activeStore.beginReplay(sessionId)
      }
      void client.connect(sessionId, 0)
    },
    [getOrCreateClient]
  )

  const setProposalDecisionHandler = useCallback(
    (handler: ((m: ProposalDecisionMessage) => void) | null) => {
      proposalHandlerRef.current = handler
    },
    []
  )

  const sendUserTurn = useCallback((op: Extract<ChatClientOp, { op: 'user_turn' }>) => {
    const client = activeClientRef.current
    const sessionId = currentSessionIdRef.current
    if (!client || !sessionId) return
    clientTurnTimingsRef.current.set(op.client_turn_id, {
      sessionId,
      startedAt: monotonicNow(),
    })
    client.send({ ...op, client_sent_at_ms: Date.now() })
  }, [])

  const sendInterrupt = useCallback(() => {
    activeClientRef.current?.send({ op: 'interrupt' })
  }, [])

  const sendToolPermission = useCallback((op: Extract<ChatClientOp, { op: 'tool_permission' }>) => {
    activeClientRef.current?.send(op)
  }, [])

  const sendProposalDecision = useCallback(
    (op: Extract<ChatClientOp, { op: 'approve' | 'reject' }>) => {
      activeClientRef.current?.send(op)
    },
    []
  )

  const value = useMemo<ChatStreamContextValue>(
    () => ({
      status,
      store,
      connect,
      setProposalDecisionHandler,
      sendUserTurn,
      sendInterrupt,
      sendToolPermission,
      sendProposalDecision,
    }),
    [
      status,
      store,
      connect,
      setProposalDecisionHandler,
      sendUserTurn,
      sendInterrupt,
      sendToolPermission,
      sendProposalDecision,
    ]
  )

  return <ChatStreamContext.Provider value={value}>{children}</ChatStreamContext.Provider>
}

export function useChatStream(): ChatStreamContextValue {
  const ctx = useOptionalChatStream()
  if (ctx === null) {
    throw new Error('useChatStream must be used within a ChatStreamProvider')
  }
  return ctx
}

export function useOptionalChatStream(): ChatStreamContextValue | null {
  return useContext(ChatStreamContext)
}
