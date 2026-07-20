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
import { ChatTranscriptStore } from '@/pages/ChatPage/chatTranscriptStore'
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
    activeClientRef.current?.send(op)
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
