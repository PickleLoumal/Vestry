import { useChatStream } from '@/components/chat/ChatStreamProvider'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { invalidateChatSessionList } from '@/features/chat/sessionListLifecycle'
import { requestBetaFeedback } from '@/lib/betaFeedback'
import { captureTelemetryEvent } from '@/lib/telemetry'
import { ApiError, customFetch } from '@/shared/api'
import type { SessionReadStateUpdate } from '@/shared/api/generated/model'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { DEFAULT_CHAT_MODEL_ID, isAllowedChatModelId } from './chatModelSelection'
import { type ChatPageAction, chatPageActions } from './chatPageReducer'
import {
  MODEL_STORAGE_KEY,
  SESSION_STORAGE_KEY,
  type SessionHistoryItem,
  buildChatHistoryFromHistory,
  getStorageItem,
  normalizeStoredProposalGroups,
  scopedChatStorageKey,
  setStorageItem,
} from './chatStreamUtils'
import type { ChatMention } from './mentions/types'
import type { MessageFeedback } from './types'
import { useAgentAnalyzeStream } from './useAgentAnalyzeStream'
import { useChatScroll } from './useChatScroll'

const DEFAULT_MODEL = DEFAULT_CHAT_MODEL_ID
const CHAT_DRAFT_PREFIX = 'vestry_chat_draft:'

type InteractionFeedbackResponse = {
  interaction_id: string
  session_id: string
  feedback_vote: 1 | -1 | null
}

const feedbackToVote = (feedback: MessageFeedback | null): 1 | -1 | null =>
  feedback === 'up' ? 1 : feedback === 'down' ? -1 : null

const voteToFeedback = (vote: 1 | -1 | null | undefined): MessageFeedback | null =>
  vote === 1 ? 'up' : vote === -1 ? 'down' : null

function isRetryableReadStateError(error: unknown): boolean {
  if (error instanceof ApiError) {
    return error.status === 408 || error.status === 429 || error.status >= 500
  }
  // The Fetch API reports transport failures as TypeError. Other thrown values
  // (validation/programming errors) are terminal and must not create a retry loop.
  return error instanceof TypeError
}

function coerceProposalGroupVersion(raw: unknown): number | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw) || !('version' in raw)) {
    return null
  }
  const v = (raw as { version: unknown }).version
  if (typeof v === 'number' && Number.isFinite(v)) {
    return v
  }
  if (typeof v === 'string') {
    const n = Number(v)
    return Number.isFinite(n) ? n : null
  }
  return null
}

function chatLocationWantsFreshSession(search: string) {
  const q = new URLSearchParams(search)
  return q.get('new') === '1' || q.get('new') === 'true'
}

function chatLocationPrefill(search: string) {
  const value = new URLSearchParams(search).get('prefill')?.trim()
  return value ? value.slice(0, 50_000) : ''
}

export function chatLocationSessionId(search: string) {
  const value = new URLSearchParams(search).get('session')?.trim()
  return value ? value.slice(0, 256) : null
}

function draftStorageKey(sessionId: string, userId: string | null | undefined) {
  return scopedChatStorageKey(`${CHAT_DRAFT_PREFIX}${sessionId}`, userId)
}

type EditingMessageDraft = {
  messageId: number
  originalContent: string
}

export interface UseChatPageControllerOptions {
  /** A server-owned session that guided flows may not replace or expose in history. */
  fixedSessionId?: string | null
  /** Called after a runtime turn completes so guided flows can refresh their side data. */
  onSessionSettled?: () => void
}

export function useChatPageController({
  fixedSessionId = null,
  onSessionSettled,
}: UseChatPageControllerOptions = {}) {
  const queryClient = useQueryClient()
  const location = useLocation()
  const navigate = useNavigate()
  const { me } = useUserAuth()
  const { store, connect } = useChatStream()
  const userId = me?.id ?? null
  const activeSessionStorageKey = useMemo(
    () => scopedChatStorageKey(SESSION_STORAGE_KEY, userId),
    [userId]
  )

  const [input, setInput] = useState('')
  const [mentions, setMentions] = useState<ChatMention[]>([])
  const [editingMessageDraft, setEditingMessageDraft] = useState<EditingMessageDraft | null>(null)
  const [composerFocusKey, setComposerFocusKey] = useState(0)
  const setComposerMentions = useCallback((nextMentions: ChatMention[]) => {
    setMentions(nextMentions)
  }, [])

  const [modelPreference, setModelPreference] = useState<string>(() => {
    const stored = getStorageItem(MODEL_STORAGE_KEY)
    return stored && isAllowedChatModelId(stored) ? stored : DEFAULT_MODEL
  })
  const initialSessionId = useMemo(() => {
    return (
      fixedSessionId ??
      chatLocationSessionId(location.search) ??
      getStorageItem(activeSessionStorageKey)
    )
  }, [activeSessionStorageKey, fixedSessionId, location.search])
  const [sessionId, setSessionId] = useState<string>(() => initialSessionId ?? crypto.randomUUID())
  const activeSessionIdRef = useRef(sessionId)
  const historyLoadVersionRef = useRef(0)
  const didBindInitialRef = useRef(false)
  const handledSessionLinkRef = useRef<string | null>(null)
  const userIdRef = useRef(userId)

  // ── Resident transcript store subscription (single source of truth) ──────
  const getSnapshot = useCallback(() => store.getSnapshot(sessionId), [store, sessionId])
  const snapshot = useSyncExternalStore(store.subscribe, getSnapshot)
  const chatHistory = snapshot.messages
  const isProcessing = snapshot.isProcessing
  const historyReady = snapshot.historyReady
  const latestAttentionGlobalSeq = snapshot.latestAttentionGlobalSeq
  const lastRunOutcome = snapshot.lastRunOutcome
  const completedRunUsage = useMemo(() => {
    for (let index = chatHistory.length - 1; index >= 0; index -= 1) {
      const message = chatHistory[index]
      if (message.role === 'strategist') return message.usage ?? null
    }
    return null
  }, [chatHistory])
  const isSessionHistoryLoading = !historyReady
  const submittedReadCursorsRef = useRef(new Map<string, number>())

  const dispatchChatHistory = useCallback(
    (action: ChatPageAction) => store.dispatch(sessionId, action),
    [store, sessionId]
  )

  const setActiveSession = useCallback(
    (id: string) => {
      activeSessionIdRef.current = id
      setSessionId(id)
      if (!fixedSessionId) setStorageItem(activeSessionStorageKey, id)
    },
    [activeSessionStorageKey, fixedSessionId]
  )

  const invalidateHistoryLoads = useCallback(() => {
    historyLoadVersionRef.current += 1
  }, [])

  useEffect(() => {
    setStorageItem(MODEL_STORAGE_KEY, modelPreference)
  }, [modelPreference])

  useEffect(() => {
    activeSessionIdRef.current = sessionId
  }, [sessionId])

  useEffect(() => {
    const raw = getStorageItem(draftStorageKey(sessionId, userId))
    if (!raw) {
      setInput('')
      setMentions([])
      return
    }
    try {
      const parsed = JSON.parse(raw) as { input?: unknown; mentions?: unknown }
      setInput(typeof parsed.input === 'string' ? parsed.input : '')
      setMentions(Array.isArray(parsed.mentions) ? (parsed.mentions as ChatMention[]) : [])
    } catch {
      setInput('')
      setMentions([])
    }
  }, [sessionId, userId])

  useEffect(() => {
    setStorageItem(draftStorageKey(sessionId, userId), JSON.stringify({ input, mentions }))
  }, [input, mentions, sessionId, userId])

  const [sessionRefreshTrigger, setSessionRefreshTrigger] = useState(0)

  const {
    interruptActiveRun,
    handleSend: runSend,
    handleEditMessage: runEditMessage,
    handleRegenerate,
    handleToolPermissionDecision,
    handleAskUserQuestionSubmit,
  } = useAgentAnalyzeStream({
    input,
    setInput,
    mentions,
    setMentions: setComposerMentions,
    sessionId,
    currentRoute: location.pathname,
    modelPreference,
    chatHistory,
  })

  const {
    activeMessageRef,
    messagesEndRef,
    tailSpacerRef,
    scrollContainerRef,
    scrollContentRef,
    handleScroll,
    handleUserScrollIntent,
    requestScrollToActiveMessage,
    scrollTranscriptToBottom,
  } = useChatScroll({
    chatHistory,
    isProcessing,
  })

  // Bind the resident socket to a session. Fresh sessions reset to empty-ready
  // (no replay round-trip / spinner); existing sessions cold-replay.
  const bindSession = useCallback(
    (id: string, options: { fresh?: boolean } = {}) => {
      if (options.fresh) {
        store.reset(id)
      }
      connect(id)
    },
    [connect, store]
  )

  useEffect(() => {
    if (userIdRef.current === userId) {
      return
    }
    userIdRef.current = userId
    const stored = fixedSessionId ?? getStorageItem(activeSessionStorageKey)
    const nextSessionId = stored ?? crypto.randomUUID()
    invalidateHistoryLoads()
    setInput('')
    setMentions([])
    setEditingMessageDraft(null)
    setActiveSession(nextSessionId)
    bindSession(nextSessionId, { fresh: !stored })
  }, [
    activeSessionStorageKey,
    bindSession,
    fixedSessionId,
    invalidateHistoryLoads,
    setActiveSession,
    userId,
  ])

  // Initial bind (once). Restore an existing session (cold replay) or start a
  // fresh one (?new=1 or no stored session).
  useEffect(() => {
    if (didBindInitialRef.current) {
      return
    }
    didBindInitialRef.current = true
    // A ?new=1 deep-link is owned by the dedicated effect below (it also fires
    // when the query changes while the page stays mounted), so skip it here.
    if (chatLocationWantsFreshSession(location.search) || chatLocationSessionId(location.search)) {
      return
    }
    bindSession(sessionId, { fresh: !initialSessionId })
  }, [location.search, initialSessionId, sessionId, bindSession])

  // Automation results and other product surfaces deep-link into the standard
  // Chat runtime with `?session=<id>`. This works both on a cold mount and when
  // Chat is already mounted, then strips the query so refreshes remain clean.
  useEffect(() => {
    if (fixedSessionId) return
    const requestedSessionId = chatLocationSessionId(location.search)
    if (!requestedSessionId) {
      handledSessionLinkRef.current = null
      return
    }
    if (
      chatLocationWantsFreshSession(location.search) ||
      handledSessionLinkRef.current === requestedSessionId
    ) {
      return
    }
    didBindInitialRef.current = true
    handledSessionLinkRef.current = requestedSessionId
    invalidateHistoryLoads()
    setInput('')
    setComposerMentions([])
    setEditingMessageDraft(null)
    setActiveSession(requestedSessionId)
    bindSession(requestedSessionId)
    navigate('/chat', { replace: true })
  }, [
    location.search,
    bindSession,
    invalidateHistoryLoads,
    navigate,
    setActiveSession,
    setComposerMentions,
    fixedSessionId,
  ])

  // "New session" deep-link (?new=1). The sidebar button navigates here while
  // ChatPage is ALREADY mounted, so this must react to live `location.search`
  // changes — a once-only initial-bind guard would swallow it (the reported
  // "New session 无效" bug). Allocate a fresh id, reset the composer, and strip
  // the query so a refresh doesn't re-trigger a brand-new session.
  //
  // Prefill must be written to draft storage BEFORE setActiveSession: the
  // sessionId-scoped draft restore effect runs on the next render and would
  // otherwise clear a brand-new session's empty draft, wiping setInput(prefill).
  useEffect(() => {
    if (fixedSessionId) return
    if (!chatLocationWantsFreshSession(location.search)) {
      return
    }
    const prefill = chatLocationPrefill(location.search)
    didBindInitialRef.current = true
    const newId = crypto.randomUUID()
    invalidateHistoryLoads()
    setStorageItem(
      draftStorageKey(newId, userId),
      JSON.stringify({ input: prefill, mentions: [] })
    )
    setActiveSession(newId)
    bindSession(newId, { fresh: true })
    setInput(prefill)
    setComposerMentions([])
    setEditingMessageDraft(null)
    if (prefill) setComposerFocusKey((previous) => previous + 1)
    navigate('/chat', { replace: true })
  }, [
    location.search,
    bindSession,
    invalidateHistoryLoads,
    navigate,
    setActiveSession,
    setComposerMentions,
    fixedSessionId,
    userId,
  ])

  // Legacy fallback: a pre-event-sourcing session has no `chat_run_events`, so
  // the store flags `hydrationSource: 'legacy'` and defers to REST `/history`.
  const loadLegacyHistory = useCallback(
    async (id: string) => {
      const requestVersion = historyLoadVersionRef.current + 1
      historyLoadVersionRef.current = requestVersion
      const isStale = () =>
        historyLoadVersionRef.current !== requestVersion || activeSessionIdRef.current !== id

      try {
        const history = await customFetch<SessionHistoryItem[]>(`/agents/sessions/${id}/history`)
        if (isStale()) {
          return
        }
        const messages = history.length ? buildChatHistoryFromHistory(history, 1) : []
        const nextId = messages.length ? Math.max(...messages.map((m) => m.id)) + 1 : 1
        store.hydrateLegacy(id, messages, nextId)
        scrollTranscriptToBottom()
      } catch (error) {
        if (isStale()) {
          return
        }
        console.error('Failed to fetch session history:', error)
        store.hydrateLegacy(id, [], 1)
      }
    },
    [store, scrollTranscriptToBottom]
  )

  useEffect(() => {
    if (snapshot.hydrationSource === 'legacy' && !snapshot.historyReady) {
      void loadLegacyHistory(sessionId)
    }
  }, [snapshot.hydrationSource, snapshot.historyReady, sessionId, loadLegacyHistory])

  // The WS cursor is persisted before delivery. Once Chat has actually
  // rendered an attention event (or replayed it), advance the server cursor
  // through that exact global_seq. The monotonic backend contract makes this
  // safe across reconnects, StrictMode effects, and multiple clients.
  useEffect(() => {
    if (!historyReady || latestAttentionGlobalSeq <= 0) return
    const submitted = submittedReadCursorsRef.current.get(sessionId) ?? 0
    if (latestAttentionGlobalSeq <= submitted) return

    submittedReadCursorsRef.current.set(sessionId, latestAttentionGlobalSeq)
    const body: SessionReadStateUpdate = {
      through_global_seq: latestAttentionGlobalSeq,
    }
    let cancelled = false
    let persisted = false
    let retryAttempt = 0
    let retryTimer: ReturnType<typeof setTimeout> | undefined

    const persistReadCursor = () => {
      void customFetch(`/agents/sessions/${encodeURIComponent(sessionId)}/read-state`, {
        method: 'PUT',
        body,
      })
        .then(() => {
          persisted = true
          if (!cancelled) invalidateChatSessionList()
        })
        .catch((error: unknown) => {
          if (cancelled) return
          if (!isRetryableReadStateError(error)) {
            if (submittedReadCursorsRef.current.get(sessionId) === latestAttentionGlobalSeq) {
              submittedReadCursorsRef.current.delete(sessionId)
            }
            return
          }
          retryAttempt += 1
          const retryDelayMs = Math.min(1_000 * 2 ** (retryAttempt - 1), 30_000)
          retryTimer = setTimeout(persistReadCursor, retryDelayMs)
        })
    }

    persistReadCursor()
    return () => {
      cancelled = true
      if (retryTimer !== undefined) clearTimeout(retryTimer)
      if (
        !persisted &&
        submittedReadCursorsRef.current.get(sessionId) === latestAttentionGlobalSeq
      ) {
        submittedReadCursorsRef.current.delete(sessionId)
      }
    }
  }, [historyReady, latestAttentionGlobalSeq, sessionId])

  // Derive turn-started / settled side effects from the store's isProcessing
  // transitions (the run itself is driven by the resident ingest, not here).
  const prevProcessingRef = useRef({ sessionId, isProcessing: false })
  useEffect(() => {
    const previous = prevProcessingRef.current
    prevProcessingRef.current = { sessionId, isProcessing }
    if (previous.sessionId !== sessionId) return
    if (!previous.isProcessing && isProcessing) {
      invalidateHistoryLoads()
      requestScrollToActiveMessage()
      setSessionRefreshTrigger((p) => p + 1)
      captureTelemetryEvent('chat_run_started')
    } else if (previous.isProcessing && !isProcessing) {
      setSessionRefreshTrigger((p) => p + 1)
      if (lastRunOutcome === 'completed') {
        captureTelemetryEvent('chat_run_completed', {
          result: 'completed',
          ...(completedRunUsage
            ? {
                input_tokens: completedRunUsage.input_tokens ?? 0,
                output_tokens: completedRunUsage.output_tokens ?? 0,
                reasoning_tokens: completedRunUsage.reasoning_tokens ?? 0,
              }
            : {}),
        })
      } else if (lastRunOutcome === 'failed') {
        captureTelemetryEvent('chat_run_failed', { result: 'failed' })
      }
      onSessionSettled?.()
    }
  }, [
    completedRunUsage,
    isProcessing,
    invalidateHistoryLoads,
    lastRunOutcome,
    onSessionSettled,
    requestScrollToActiveMessage,
    sessionId,
  ])

  const handleEditMessage = useCallback(
    (messageId: number) => {
      const message = chatHistory.find(
        (candidate) => candidate.id === messageId && candidate.role === 'user'
      )
      if (!message?.interactionId) {
        return
      }
      setInput(message.content)
      setComposerMentions(message.mentions ?? [])
      setEditingMessageDraft({
        messageId,
        originalContent: message.content,
      })
      setComposerFocusKey((prev) => prev + 1)
    },
    [chatHistory, setComposerMentions]
  )

  const handleCancelMessageEdit = useCallback(() => {
    setEditingMessageDraft(null)
    setInput('')
    setComposerMentions([])
  }, [setComposerMentions])

  const handleSend = useCallback(
    async (payload?: { query: string; mentions: ChatMention[] }) => {
      const query = payload?.query ?? input
      if (!editingMessageDraft) {
        await runSend(payload)
        return
      }
      if (!query.trim()) {
        return
      }
      const targetMessageId = editingMessageDraft.messageId
      setEditingMessageDraft(null)
      await runEditMessage(targetMessageId, query)
    },
    [editingMessageDraft, input, runEditMessage, runSend]
  )

  const handleStopGeneration = useCallback(() => {
    captureTelemetryEvent('chat_run_cancelled', { result: 'user_cancelled' })
    interruptActiveRun({ restorePromptIfNoThinking: true })
    setComposerFocusKey((prev) => prev + 1)
  }, [interruptActiveRun])

  const handleFactSelect = useCallback(
    (messageId: number, factId: string | null) => {
      dispatchChatHistory(chatPageActions.selectFact(messageId, factId))
    },
    [dispatchChatHistory]
  )

  const handleMessageFeedback = useCallback(
    async (messageId: number, feedback: MessageFeedback | null) => {
      const message = chatHistory.find((candidate) => candidate.id === messageId)
      if (!message?.interactionId) {
        return
      }

      const previousFeedback = message.feedback ?? null
      dispatchChatHistory(chatPageActions.setMessageFeedback(messageId, feedback, false))

      try {
        const response = await customFetch<InteractionFeedbackResponse>(
          `/agents/sessions/${encodeURIComponent(sessionId)}/interactions/${encodeURIComponent(
            message.interactionId
          )}/feedback`,
          {
            method: 'PUT',
            body: { vote: feedbackToVote(feedback) },
          }
        )
        dispatchChatHistory(
          chatPageActions.setMessageFeedback(
            messageId,
            voteToFeedback(response.feedback_vote),
            false
          )
        )
        const vote = response.feedback_vote
        if (vote === 1) {
          toast.success('Thanks', { description: 'We saved your helpful vote.' })
        } else if (vote === -1) {
          toast.success('Thanks', { description: 'We saved your feedback.' })
          requestBetaFeedback('thumbs_down', 'ai_response', {
            sessionId,
            interactionId: message.interactionId,
            messageId: String(messageId),
          })
        } else {
          toast.success('Feedback cleared', { description: 'Your vote was removed.' })
        }
      } catch (error) {
        dispatchChatHistory(chatPageActions.setMessageFeedback(messageId, previousFeedback, false))
        console.error('Failed to save message feedback:', error)
        toast.error('Could not save feedback. Please try again.')
      }
    },
    [chatHistory, dispatchChatHistory, sessionId]
  )

  const handleSessionSelect = useCallback(
    // VES-168 b-no-session-switch-interrupt: switching sessions must NOT
    // interrupt the in-flight run — the actor owns it and keeps streaming into
    // the store. We just re-point the socket and re-subscribe.
    async (id: string) => {
      setActiveSession(id)
      bindSession(id)
      scrollTranscriptToBottom()
    },
    [bindSession, scrollTranscriptToBottom, setActiveSession]
  )

  const handleNewSession = useCallback(() => {
    invalidateHistoryLoads()
    const newId = crypto.randomUUID()
    setActiveSession(newId)
    bindSession(newId, { fresh: true })
    setInput('')
    setComposerMentions([])
    setEditingMessageDraft(null)
  }, [bindSession, invalidateHistoryLoads, setActiveSession, setComposerMentions])

  const handleSessionDeleted = useCallback(
    (deletedId: string) => {
      if (deletedId !== sessionId) {
        return
      }
      invalidateHistoryLoads()
      const newId = crypto.randomUUID()
      setActiveSession(newId)
      bindSession(newId, { fresh: true })
      setInput('')
      setComposerMentions([])
      setEditingMessageDraft(null)
      setSessionRefreshTrigger((prev) => prev + 1)
    },
    [sessionId, bindSession, invalidateHistoryLoads, setActiveSession, setComposerMentions]
  )

  const applyProposalGroupFromApi = useCallback(
    (messageId: number, raw: unknown) => {
      const wrapped = raw && typeof raw === 'object' && !Array.isArray(raw) ? [raw] : []
      const normalized = normalizeStoredProposalGroups(wrapped)
      const next = normalized[0]
      if (next) {
        dispatchChatHistory(chatPageActions.upsertProposalGroup(messageId, next))
      }
    },
    [dispatchChatHistory]
  )

  /** When the server returns 409 with only `detail` (no `proposal_group`), refresh from GET. */
  const tryRefreshProposalGroupFromServer = useCallback(
    async (messageId: number, groupId: string) => {
      try {
        const response = await customFetch<{ proposal_group: Record<string, unknown> }>(
          `/agents/proposal-groups/${encodeURIComponent(groupId)}`,
          { method: 'GET' }
        )
        applyProposalGroupFromApi(messageId, response.proposal_group)
        return true
      } catch {
        return false
      }
    },
    [applyProposalGroupFromApi]
  )

  const handleApproveProposalGroup = useCallback(
    async (messageId: number, groupId: string, version: number) => {
      let attemptVersion = version
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const response = await customFetch<{ proposal_group: Record<string, unknown> }>(
            `/agents/proposal-groups/${encodeURIComponent(groupId)}/approve-all`,
            {
              method: 'POST',
              body: { expected_version: attemptVersion },
            }
          )
          applyProposalGroupFromApi(messageId, response.proposal_group)
          setSessionRefreshTrigger((prev) => prev + 1)
          void invalidateLedgerDerivedQueries(queryClient)
          toast.success('Approved', { description: 'The proposal has been posted to the ledger.' })
          return
        } catch (error) {
          if (
            error instanceof ApiError &&
            error.status === 409 &&
            error.body &&
            typeof error.body === 'object'
          ) {
            const body = error.body as {
              proposal_group?: Record<string, unknown>
              detail?: unknown
            }
            const pg = body.proposal_group
            if (pg) {
              applyProposalGroupFromApi(messageId, pg)
              const nextV = coerceProposalGroupVersion(pg)
              if (attempt === 0 && nextV !== null && nextV !== attemptVersion) {
                attemptVersion = nextV
                continue
              }
              toast.info('Proposal synced', {
                description: 'Your view was updated to match the latest version on the server.',
              })
              return
            }
            const refreshed = await tryRefreshProposalGroupFromServer(messageId, groupId)
            if (refreshed) {
              toast.info('Proposal status updated', {
                description:
                  'The server could not complete that action. The card now shows the latest status.',
              })
              return
            }
          }
          console.error('Failed to approve proposal group:', error)
          toast.error(
            error instanceof Error ? error.message : 'Could not approve. Please try again.'
          )
          return
        }
      }
    },
    [applyProposalGroupFromApi, queryClient, tryRefreshProposalGroupFromServer]
  )

  const handleApproveProposalGroupItem = useCallback(
    async (
      messageId: number,
      groupId: string,
      itemId: string,
      version: number,
      patch: Record<string, unknown>,
      supersedePendingSiblings: boolean
    ) => {
      let attemptVersion = version
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const response = await customFetch<{ proposal_group: Record<string, unknown> }>(
            `/agents/proposal-groups/${encodeURIComponent(groupId)}/items/${encodeURIComponent(itemId)}/approve`,
            {
              method: 'POST',
              body: {
                expected_version: attemptVersion,
                patch,
                supersede_pending_siblings: supersedePendingSiblings,
              },
            }
          )
          applyProposalGroupFromApi(messageId, response.proposal_group)
          setSessionRefreshTrigger((prev) => prev + 1)
          void invalidateLedgerDerivedQueries(queryClient)
          toast.success('Approved', { description: 'The budget plan has been posted.' })
          return
        } catch (error) {
          if (
            error instanceof ApiError &&
            error.status === 409 &&
            error.body &&
            typeof error.body === 'object'
          ) {
            const body = error.body as {
              proposal_group?: Record<string, unknown>
              detail?: unknown
            }
            const pg = body.proposal_group
            if (pg) {
              applyProposalGroupFromApi(messageId, pg)
              const nextV = coerceProposalGroupVersion(pg)
              if (attempt === 0 && nextV !== null && nextV !== attemptVersion) {
                attemptVersion = nextV
                continue
              }
              toast.info('Proposal synced', {
                description: 'Your view was updated to match the latest version on the server.',
              })
              return
            }
            const refreshed = await tryRefreshProposalGroupFromServer(messageId, groupId)
            if (refreshed) {
              toast.info('Proposal status updated', {
                description:
                  'The server could not complete that action. The card now shows the latest status.',
              })
              return
            }
          }
          console.error('Failed to approve proposal group item:', error)
          toast.error(
            error instanceof Error ? error.message : 'Could not approve. Please try again.'
          )
          return
        }
      }
    },
    [applyProposalGroupFromApi, queryClient, tryRefreshProposalGroupFromServer]
  )

  const handleRejectProposalGroup = useCallback(
    async (messageId: number, groupId: string, version: number) => {
      let attemptVersion = version
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const response = await customFetch<{ proposal_group: Record<string, unknown> }>(
            `/agents/proposal-groups/${encodeURIComponent(groupId)}/reject-all`,
            {
              method: 'POST',
              body: { expected_version: attemptVersion },
            }
          )
          applyProposalGroupFromApi(messageId, response.proposal_group)
          setSessionRefreshTrigger((prev) => prev + 1)
          toast.info('Rejected', { description: 'Nothing was posted to the ledger.' })
          return
        } catch (error) {
          if (
            error instanceof ApiError &&
            error.status === 409 &&
            error.body &&
            typeof error.body === 'object'
          ) {
            const body = error.body as { proposal_group?: Record<string, unknown> }
            const pg = body.proposal_group
            if (pg) {
              applyProposalGroupFromApi(messageId, pg)
              const nextV = coerceProposalGroupVersion(pg)
              if (attempt === 0 && nextV !== null && nextV !== attemptVersion) {
                attemptVersion = nextV
                continue
              }
              toast.info('Proposal synced', {
                description: 'Your view was updated to match the latest version on the server.',
              })
              return
            }
            const refreshed = await tryRefreshProposalGroupFromServer(messageId, groupId)
            if (refreshed) {
              toast.info('Proposal status updated', {
                description:
                  'The server could not complete that action. The card now shows the latest status.',
              })
              return
            }
          }
          console.error('Failed to reject proposal group:', error)
          toast.error(
            error instanceof Error ? error.message : 'Could not reject. Please try again.'
          )
          return
        }
      }
    },
    [applyProposalGroupFromApi, tryRefreshProposalGroupFromServer]
  )

  const handleRejectProposalGroupItem = useCallback(
    async (messageId: number, groupId: string, itemId: string, version: number) => {
      let attemptVersion = version
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const response = await customFetch<{ proposal_group: Record<string, unknown> }>(
            `/agents/proposal-groups/${encodeURIComponent(groupId)}/items/${encodeURIComponent(itemId)}/reject`,
            {
              method: 'POST',
              body: { expected_version: attemptVersion },
            }
          )
          applyProposalGroupFromApi(messageId, response.proposal_group)
          setSessionRefreshTrigger((prev) => prev + 1)
          toast.info('Rejected', { description: 'That scenario was not posted to the ledger.' })
          return
        } catch (error) {
          if (
            error instanceof ApiError &&
            error.status === 409 &&
            error.body &&
            typeof error.body === 'object'
          ) {
            const body = error.body as { proposal_group?: Record<string, unknown> }
            const pg = body.proposal_group
            if (pg) {
              applyProposalGroupFromApi(messageId, pg)
              const nextV = coerceProposalGroupVersion(pg)
              if (attempt === 0 && nextV !== null && nextV !== attemptVersion) {
                attemptVersion = nextV
                continue
              }
              toast.info('Proposal synced', {
                description: 'Your view was updated to match the latest version on the server.',
              })
              return
            }
            const refreshed = await tryRefreshProposalGroupFromServer(messageId, groupId)
            if (refreshed) {
              toast.info('Proposal status updated', {
                description:
                  'The server could not complete that action. The card now shows the latest status.',
              })
              return
            }
          }
          console.error('Failed to reject proposal group item:', error)
          toast.error(
            error instanceof Error ? error.message : 'Could not reject. Please try again.'
          )
          return
        }
      }
    },
    [applyProposalGroupFromApi, tryRefreshProposalGroupFromServer]
  )

  const handleEditProposalGroupItem = useCallback(
    async (
      messageId: number,
      groupId: string,
      itemId: string,
      version: number,
      patch: Record<string, unknown>
    ) => {
      let attemptVersion = version
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const response = await customFetch<{ proposal_group: Record<string, unknown> }>(
            `/agents/proposal-groups/${encodeURIComponent(groupId)}/items/${encodeURIComponent(itemId)}`,
            {
              method: 'PATCH',
              body: { expected_version: attemptVersion, patch },
            }
          )
          applyProposalGroupFromApi(messageId, response.proposal_group)
          return
        } catch (error) {
          if (
            error instanceof ApiError &&
            error.status === 409 &&
            error.body &&
            typeof error.body === 'object'
          ) {
            const body = error.body as {
              proposal_group?: Record<string, unknown>
              detail?: unknown
            }
            const pg = body.proposal_group
            if (pg) {
              applyProposalGroupFromApi(messageId, pg)
              const nextV = coerceProposalGroupVersion(pg)
              if (attempt === 0 && nextV !== null && nextV !== attemptVersion) {
                attemptVersion = nextV
                continue
              }
              toast.info('Proposal synced', {
                description: 'Your view was updated to match the latest version on the server.',
              })
              return
            }
            const refreshed = await tryRefreshProposalGroupFromServer(messageId, groupId)
            if (refreshed) {
              toast.info('Proposal status updated', {
                description: String(
                  (body as { detail?: unknown }).detail ??
                    'This proposal may no longer be editable on the server.'
                ),
              })
              return
            }
          }
          console.error('Failed to edit proposal group item:', error)
          return
        }
      }
    },
    [applyProposalGroupFromApi, tryRefreshProposalGroupFromServer]
  )

  const isEmptySession =
    !isSessionHistoryLoading &&
    (chatHistory.length === 0 ||
      (chatHistory.length === 1 &&
        chatHistory[0].role === 'strategist' &&
        chatHistory[0].ref?.startsWith('SYS-')))

  return {
    input,
    setInput,
    mentions,
    setMentions: setComposerMentions,
    isEditingMessage: editingMessageDraft !== null,
    composerFocusKey,
    modelPreference,
    setModelPreference,
    sessionId,
    sessionRefreshTrigger,
    chatHistory,
    isProcessing,
    isSessionHistoryLoading,
    isEmptySession,
    abortActiveStream: handleStopGeneration,
    handleSend,
    handleEditMessage,
    handleCancelMessageEdit,
    handleRegenerate,
    handleScroll,
    handleUserScrollIntent,
    handleSessionSelect,
    handleNewSession,
    handleSessionDeleted,
    handleFactSelect,
    handleApproveProposalGroup,
    handleApproveProposalGroupItem,
    handleRejectProposalGroup,
    handleRejectProposalGroupItem,
    handleEditProposalGroupItem,
    handleMessageFeedback,
    handleToolPermissionDecision,
    handleAskUserQuestionSubmit,
    activeMessageRef,
    messagesEndRef,
    tailSpacerRef,
    scrollContainerRef,
    scrollContentRef,
  }
}
