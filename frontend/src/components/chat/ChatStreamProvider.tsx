/**
 * Resident chat stream provider (VES-168 · F1 + event-sourcing b-provider-store).
 *
 * Mounted above the router so the chat WebSocket and the transcript store both
 * survive route changes ("the agent process owns the session; the UI is just a
 * subscriber"). It owns a single {@link ChatWsClient} and a single
 * {@link ChatTranscriptStore}, and performs **resident ingest**: WS envelopes
 * are projected into the store regardless of whether the chat view is mounted,
 * so navigating away mid-turn no longer drops thinking steps or freezes the run.
 *
 * Cold session → full replay (`after_seq=0`) buffered then rebuilt via
 * `buildChatHistoryFromEvents`. Warm session (cached in the store) → incremental
 * tail from the remembered cursor; missed events ingest live onto the existing
 * transcript. Replay never re-hydrates a warm session.
 */

import { useUserAuth } from '@/contexts/UserAuthContext'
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
  const { me } = useUserAuth()
  const clientRef = useRef<ChatWsClient | null>(null)
  const storeRef = useRef<ChatTranscriptStore | null>(null)
  const proposalHandlerRef = useRef<((m: ProposalDecisionMessage) => void) | null>(null)
  const currentSessionIdRef = useRef<string | null>(null)
  const currentUserIdRef = useRef<string | null>(me?.id ?? null)
  // The user id as of the latest render; `connect` stamps it on each bind so
  // the user-change effect can tell whether the current binding was already
  // made for the NEW user (page controllers' effects run before ours).
  const renderedUserIdRef = useRef<string | null>(me?.id ?? null)
  renderedUserIdRef.current = me?.id ?? null
  const boundForUserIdRef = useRef<string | null>(null)
  const [status, setStatus] = useState<ChatWsStatus>('idle')

  if (clientRef.current === null) {
    clientRef.current = new ChatWsClient()
  }
  if (storeRef.current === null) {
    storeRef.current = new ChatTranscriptStore({
      // LRU eviction forgets the WS cursor so a later revisit replays in full.
      onEvict: (sessionId) => clientRef.current?.resetSessionSeq(sessionId),
    })
  }

  const store = storeRef.current

  // Resident ingest: runtime events are projected into the store keyed by the
  // currently-bound session (not delegated to a view), so the projection keeps
  // running while the chat page is unmounted.
  useEffect(() => {
    const activeClient = clientRef.current
    const activeStore = storeRef.current
    if (!activeClient || !activeStore) return

    const handlers: ChatWsHandlers = {
      onEnvelope: (envelope) => {
        const sessionId = currentSessionIdRef.current
        if (sessionId) {
          activeStore.ingestEnvelope(sessionId, envelope)
        }
      },
      onReplayComplete: (seq, transcriptSource) => {
        const sessionId = currentSessionIdRef.current
        if (sessionId) {
          activeStore.completeReplay(sessionId, seq, transcriptSource)
        }
      },
      onSessionState: (message) => {
        const sessionId = currentSessionIdRef.current
        if (sessionId) {
          activeStore.applySessionState(sessionId, message)
        }
      },
      onProposalDecision: (m) => proposalHandlerRef.current?.(m),
      onStatusChange: setStatus,
    }
    activeClient.setHandlers(handlers)
    return () => {
      activeClient.close()
    }
  }, [])

  const connect = useCallback((sessionId: string) => {
    const activeClient = clientRef.current
    const activeStore = storeRef.current
    if (!activeClient || !activeStore) return
    currentSessionIdRef.current = sessionId
    boundForUserIdRef.current = renderedUserIdRef.current
    activeStore.setActiveSession(sessionId)
    const snapshot = activeStore.getSnapshot(sessionId)
    const warm = snapshot.historyReady && snapshot.hydrationSource !== 'pending'
    if (!warm) {
      // Cold: forget any cursor and replay the full active chain from scratch.
      activeClient.resetSessionSeq(sessionId)
      activeStore.beginReplay(sessionId)
    }
    void activeClient.connect(sessionId, 0)
  }, [])

  // Authenticated-user change: drop every cached transcript and all transport
  // state. NOTE: page controllers' user-change effects run BEFORE this one
  // (child effects flush first), so by the time we clear, the controller may
  // have already re-bound the NEW user's session — `boundForUserIdRef` tells
  // us. Killing that in-flight bind without restoring it left the UI stuck on
  // "Restoring chat history…" forever (no later code re-connects).
  useEffect(() => {
    const userId = me?.id ?? null
    if (currentUserIdRef.current === userId) {
      return
    }
    const rebindSessionId =
      boundForUserIdRef.current === userId ? currentSessionIdRef.current : null
    currentUserIdRef.current = userId
    currentSessionIdRef.current = null
    proposalHandlerRef.current = null
    storeRef.current?.clearAll()
    clientRef.current?.resetAllSessionState()
    if (rebindSessionId) {
      connect(rebindSessionId)
    }
  }, [me?.id, connect])

  const setProposalDecisionHandler = useCallback(
    (handler: ((m: ProposalDecisionMessage) => void) | null) => {
      proposalHandlerRef.current = handler
    },
    []
  )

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
  const ctx = useContext(ChatStreamContext)
  if (ctx === null) {
    throw new Error('useChatStream must be used within a ChatStreamProvider')
  }
  return ctx
}
