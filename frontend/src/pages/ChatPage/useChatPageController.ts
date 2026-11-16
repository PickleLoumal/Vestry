import { useChatStream } from '@/components/chat/ChatStreamProvider'
import type {
  ChatFileAttachment,
  ChatImageAttachment,
  ChatTurnSendPayload,
  ChatTurnSubmission,
} from '@/components/chat/chatTurnQueue'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { toastIcons } from '@/components/ui/toast-icons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { invalidateChatSessionList } from '@/features/chat/sessionListLifecycle'
import { requestBetaFeedback } from '@/lib/betaFeedback'
import { useVisibleExternalStore } from '@/lib/pageVisibility'
import { getVestryPlugin } from '@/pages/PluginsPage/catalog'
import { ApiError, customFetch } from '@/shared/api'
import { discardChatAttachments } from '@/shared/api/chatAttachments'
import type { SessionReadStateResponse } from '@/shared/api/generated/model'
import { ChatWsRequestError } from '@/shared/api/ws'
import { CHAT_DRAFT_STORAGE_PREFIX } from '@/shared/userStorage'
import { useQueryClient } from '@tanstack/react-query'
import {
  type Dispatch,
  type SetStateAction,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react'
import { useLocation, useNavigate } from 'react-router'
import { toast } from 'sonner'
import { migrateStoredDeepSeekModelPreference } from './chatModelPreferenceMigration'
import {
  DEFAULT_CHAT_MODEL_ID,
  chatModelReasoningEffort,
  getModelById,
  isAllowedChatModelId,
} from './chatModelSelection'
import { type ChatPageAction, chatPageActions } from './chatPageReducer'
import {
  MODEL_STORAGE_KEY,
  SESSION_STORAGE_KEY,
  getStorageItem,
  normalizeStoredProposalGroups,
  scopedChatStorageKey,
  setStorageItem,
} from './chatStreamUtils'
import { type ChatMention, chatMentionsEqual, mentionFromPlugin } from './mentions/types'
import { showApprovedProposalToast } from './proposalOutcomeToast'
import type { MessageFeedback } from './types'
import { useAgentAnalyzeStream } from './useAgentAnalyzeStream'
import { useChatModelPreferences } from './useChatModelPreferences'
import { useChatScroll } from './useChatScroll'

const DEFAULT_MODEL = DEFAULT_CHAT_MODEL_ID
const CHAT_DRAFT_PERSIST_DELAY_MS = 250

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
  return q.get('new') === '1' || q.get('new') === 'true' || q.get('fresh') === '1'
}

function chatLocationPrefill(search: string) {
  const value = new URLSearchParams(search).get('prefill')?.trim()
  return value ? value.slice(0, 50_000) : ''
}

function chatLocationPrefillMentions(search: string): ChatMention[] {
  const params = new URLSearchParams(search)
  const id = params.get('plugin') ?? ''
  const plugin = getVestryPlugin(id)
  if (plugin) return [mentionFromPlugin(plugin)]
  // Server resolves this actor-owned installation to canonical metadata. The
  // URL supplies a display snapshot only, never tools or execution authority.
  if (/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(id)) {
    return [{ type: 'plugin', id, label_snapshot: (params.get('pluginName') || id).slice(0, 256) }]
  }
  return []
}

export function chatLocationSessionId(search: string) {
  const value = new URLSearchParams(search).get('session')?.trim()
  return value ? value.slice(0, 256) : null
}

function draftStorageKey(sessionId: string, userId: string | null | undefined) {
  return scopedChatStorageKey(`${CHAT_DRAFT_STORAGE_PREFIX}${sessionId}`, userId)
}

type EditingMessageDraft = {
  turnId: string
}

type QueuedEditDraft = {
  threadId: string
  index: number
  previousId: string | null
  nextId: string | null
  submission: ChatTurnSubmission
}

function editedQueueOrder(currentIds: readonly string[], draft: QueuedEditDraft): string[] {
  const ids = currentIds.filter((id) => id !== draft.submission.clientUserMessageId)
  let insertAt = ids.length
  const nextIndex = draft.nextId ? ids.indexOf(draft.nextId) : -1
  const previousIndex = draft.previousId ? ids.indexOf(draft.previousId) : -1
  if (nextIndex >= 0) insertAt = nextIndex
  else if (previousIndex >= 0) insertAt = previousIndex + 1
  ids.splice(insertAt, 0, draft.submission.clientUserMessageId)
  return ids
}

export interface UseChatPageControllerOptions {
  /** A server-owned session that guided flows may not replace or expose in history. */
  fixedSessionId?: string | null
  /** Called after a runtime turn completes so guided flows can refresh their side data. */
  onSessionSettled?: () => void
  /** Entry-point composers open the canonical chat after their send is admitted. */
  navigateOnSend?: boolean
}

export function useChatPageController({
  fixedSessionId = null,
  onSessionSettled,
  navigateOnSend = false,
}: UseChatPageControllerOptions = {}) {
  const queryClient = useQueryClient()
  const location = useLocation()
  const navigate = useNavigate()
  const { me } = useUserAuth()
  const {
    store,
    loadOlderHistory,
    turnQueue,
    connect,
    submitTurn,
    steerQueuedTurn,
    retryQueuedTurn,
    resumeQueuedTurns,
    reorderQueuedTurns,
    restoreQueuedTurn,
    reconcileThread,
    removeQueuedTurn,
    deleteQueuedTurn,
    setQueueingPreference,
  } = useChatStream()
  const userId = me?.id ?? null
  const { preferences: chatModelPreferences } = useChatModelPreferences(userId)
  const defaultChatModelRef = useRef(chatModelPreferences.defaultModeId)
  defaultChatModelRef.current = chatModelPreferences.defaultModeId
  const activeSessionStorageKey = useMemo(
    () => scopedChatStorageKey(SESSION_STORAGE_KEY, userId),
    [userId]
  )

  const composerOperation = useRef({
    revision: 0,
    pendingRevision: -1,
    key: '',
    pending: null as Promise<boolean> | null,
  })
  const [input, updateInput] = useState('')
  const setInput = useCallback<Dispatch<SetStateAction<string>>>((value) => {
    composerOperation.current.revision += 1
    updateInput(value)
  }, [])
  const [mentions, setMentions] = useState<ChatMention[]>([])
  const [images, updateImages] = useState<ChatImageAttachment[]>([])
  const [files, updateFiles] = useState<ChatFileAttachment[]>([])
  const setImages = useCallback<Dispatch<SetStateAction<ChatImageAttachment[]>>>((value) => {
    composerOperation.current.revision += 1
    updateImages(value)
  }, [])
  const setFiles = useCallback<Dispatch<SetStateAction<ChatFileAttachment[]>>>((value) => {
    composerOperation.current.revision += 1
    updateFiles(value)
  }, [])
  const [editingMessageDraft, setEditingMessageDraft] = useState<EditingMessageDraft | null>(null)
  const [queuedEditDraft, setQueuedEditDraft] = useState<QueuedEditDraft | null>(null)
  const [composerFocusKey, setComposerFocusKey] = useState(0)
  const setComposerMentions = useCallback((nextMentions: ChatMention[]) => {
    composerOperation.current.revision += 1
    setMentions((currentMentions) =>
      chatMentionsEqual(currentMentions, nextMentions) ? currentMentions : nextMentions
    )
  }, [])

  // biome-ignore lint/correctness/useExhaustiveDependencies: Auth changes invalidate pending fork completions.
  useEffect(
    () => () => {
      composerOperation.current.revision += 1
    },
    [userId]
  )

  const [modelPreference, setModelPreference] = useState<string>(() => {
    const stored = migrateStoredDeepSeekModelPreference({
      modelKey: MODEL_STORAGE_KEY,
      read: getStorageItem,
      write: setStorageItem,
    })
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
  const feedbackDialogSessionRef = useRef<string | null>(sessionId)
  useEffect(() => {
    feedbackDialogSessionRef.current = sessionId
    return () => {
      feedbackDialogSessionRef.current = null
    }
  }, [sessionId])
  const didBindInitialRef = useRef(false)
  const handledSessionLinkRef = useRef<string | null>(null)
  const userIdRef = useRef(userId)

  // ── Resident transcript store subscription (single source of truth) ──────
  const getSnapshot = useCallback(() => store.getPageSnapshot(sessionId), [store, sessionId])
  const subscribe = useCallback(
    (listener: () => void) => store.subscribePage(sessionId, listener),
    [store, sessionId]
  )
  const snapshot = useVisibleExternalStore(subscribe, getSnapshot)
  const getTurnQueueSnapshot = useCallback(
    () => turnQueue.snapshot(sessionId),
    [sessionId, turnQueue]
  )
  const turnQueueSnapshot = useSyncExternalStore(turnQueue.subscribe, getTurnQueueSnapshot)
  const chatHistory = snapshot.messages
  const contextWindowUsage = snapshot.contextWindowUsage
  const isProcessing = snapshot.isProcessing
  const activeRunId = snapshot.activeRunId
  const historyReady = snapshot.historyReady
  const latestAttentionGlobalSeq = snapshot.latestAttentionGlobalSeq
  const sessionHistoryError = snapshot.historyError
  const isSessionHistoryLoading = !historyReady && !sessionHistoryError
  const retrySessionHistory = useCallback(() => connect(sessionId), [connect, sessionId])

  useEffect(() => {
    if (!queuedEditDraft || queuedEditDraft.threadId === sessionId) return
    void restoreQueuedTurn(
      queuedEditDraft.threadId,
      queuedEditDraft.index,
      queuedEditDraft.submission
    )
    setQueuedEditDraft(null)
  }, [queuedEditDraft, restoreQueuedTurn, sessionId])

  const dispatchChatHistory = useCallback(
    (action: ChatPageAction) => store.dispatch(sessionId, action),
    [store, sessionId]
  )

  const handleSteerQueuedTurn = useCallback(
    (clientUserMessageId: string) => {
      void steerQueuedTurn(sessionId, clientUserMessageId)
    },
    [sessionId, steerQueuedTurn]
  )

  const handleRetryQueuedTurn = useCallback(
    (clientUserMessageId: string) => {
      void retryQueuedTurn(sessionId, clientUserMessageId)
    },
    [retryQueuedTurn, sessionId]
  )

  const handleResumeQueuedTurns = useCallback(() => {
    void resumeQueuedTurns(sessionId)
  }, [resumeQueuedTurns, sessionId])
  const handleCheckSubmissionStatus = useCallback(() => {
    void reconcileThread(sessionId)
  }, [reconcileThread, sessionId])

  const handleReorderQueuedTurns = useCallback(
    (orderedIds: readonly string[]) => {
      void reorderQueuedTurns(sessionId, orderedIds)
    },
    [reorderQueuedTurns, sessionId]
  )

  const handleDeleteQueuedTurn = useCallback(
    (clientUserMessageId: string) => {
      void deleteQueuedTurn(sessionId, clientUserMessageId)
    },
    [deleteQueuedTurn, sessionId]
  )

  const releaseUnsubmittedAttachments = useCallback(() => {
    const reserved = new Set(
      [
        ...(queuedEditDraft?.submission.images ?? []),
        ...(queuedEditDraft?.submission.files ?? []),
      ].map((file) => file.sourceId)
    )
    const abandoned = [...images, ...files].filter((file) => !reserved.has(file.sourceId))
    if (abandoned.length)
      void discardChatAttachments(sessionId, abandoned).catch((error: unknown) => {
        toast.error('Could not discard draft files', {
          description: error instanceof Error ? error.message : 'Please try again.',
        })
      })
  }, [files, images, queuedEditDraft, sessionId])

  const handleEditQueuedTurn = useCallback(
    async (clientUserMessageId: string) => {
      const revision = ++composerOperation.current.revision
      if (queuedEditDraft) {
        await restoreQueuedTurn(
          queuedEditDraft.threadId,
          queuedEditDraft.index,
          queuedEditDraft.submission
        )
      }
      const removed = await removeQueuedTurn(sessionId, clientUserMessageId)
      if (!removed) return
      if (composerOperation.current.revision !== revision) {
        await restoreQueuedTurn(sessionId, removed.index, removed.submission)
        return
      }
      releaseUnsubmittedAttachments()
      const items = turnQueue.snapshot(sessionId).items
      const { index, submission } = removed
      setQueuedEditDraft({
        threadId: sessionId,
        index,
        previousId: items[index - 1]?.submission.clientUserMessageId ?? null,
        nextId: items[index]?.submission.clientUserMessageId ?? null,
        submission,
      })
      setEditingMessageDraft(null)
      setInput(submission.query)
      setComposerMentions(submission.mentions)
      setImages(submission.images ?? [])
      setFiles(submission.files ?? [])
      setComposerFocusKey((key) => key + 1)
    },
    [
      queuedEditDraft,
      releaseUnsubmittedAttachments,
      removeQueuedTurn,
      restoreQueuedTurn,
      sessionId,
      setComposerMentions,
      setInput,
      setImages,
      setFiles,
      turnQueue,
    ]
  )

  const handleQueueingPreferenceChange = useCallback(
    (preference: 'queue' | 'steer') => {
      void setQueueingPreference(sessionId, preference)
    },
    [sessionId, setQueueingPreference]
  )

  // Handlers passed down to transcript rows must read the transcript here
  // rather than close over `chatHistory`: every streaming delta replaces that
  // array, and a changed callback identity re-renders every memoized row.
  const readMessages = useCallback(() => store.getSnapshot(sessionId).messages, [store, sessionId])

  const setActiveSession = useCallback(
    (id: string) => {
      composerOperation.current.revision += 1
      setSessionId(id)
      if (!fixedSessionId) setStorageItem(activeSessionStorageKey, id)
    },
    [activeSessionStorageKey, fixedSessionId]
  )

  useEffect(() => {
    setStorageItem(MODEL_STORAGE_KEY, modelPreference)
  }, [modelPreference])

  const pendingDraftSave = useRef<{ save: () => void; timeoutId: number } | null>(null)
  const restoringDraft = useRef(false)
  useEffect(() => {
    restoringDraft.current = true
    const flush = () => {
      const pending = pendingDraftSave.current
      if (pending) {
        window.clearTimeout(pending.timeoutId)
        pending.save()
      }
      pendingDraftSave.current = null
    }
    const raw = getStorageItem(draftStorageKey(sessionId, userId))
    if (!raw) {
      setInput('')
      setMentions([])
      setImages([])
      setFiles([])
      setEditingMessageDraft(null)
      return flush
    }
    try {
      const parsed = JSON.parse(raw) as {
        input?: unknown
        mentions?: unknown
        images?: ChatImageAttachment[]
        files?: ChatFileAttachment[]
        edit?: EditingMessageDraft
      }
      setInput(typeof parsed.input === 'string' ? parsed.input : '')
      setMentions(Array.isArray(parsed.mentions) ? (parsed.mentions as ChatMention[]) : [])
      setImages(Array.isArray(parsed.images) ? parsed.images : [])
      setFiles(Array.isArray(parsed.files) ? parsed.files : [])
      setEditingMessageDraft(typeof parsed.edit?.turnId === 'string' ? parsed.edit : null)
    } catch {
      setInput('')
      setMentions([])
      setImages([])
      setFiles([])
      setEditingMessageDraft(null)
    }
    return flush
  }, [sessionId, setInput, setImages, setFiles, userId])

  useEffect(() => {
    // The restore effect has just changed ownership; this render still carries
    // the outgoing draft. Wait for the restored state before scheduling a write.
    if (restoringDraft.current) {
      restoringDraft.current = false
      return
    }
    const save = () => {
      setStorageItem(
        draftStorageKey(sessionId, userId),
        JSON.stringify({
          input,
          mentions,
          images: images.map(({ previewUrl: Preview, ...image }) => image),
          files,
          edit: editingMessageDraft,
        })
      )
    }
    const timeoutId = window.setTimeout(() => {
      if (pendingDraftSave.current?.save !== save) return
      save()
      pendingDraftSave.current = null
    }, CHAT_DRAFT_PERSIST_DELAY_MS)
    pendingDraftSave.current = { save, timeoutId }
    return () => window.clearTimeout(timeoutId)
  }, [input, mentions, images, files, editingMessageDraft, sessionId, userId])

  const [sessionRefreshTrigger, setSessionRefreshTrigger] = useState(0)

  const activateSession = useCallback(
    (threadId: string, options: { fresh?: boolean } = {}) => {
      if (options.fresh) {
        setModelPreference(defaultChatModelRef.current)
        store.reset(threadId)
      }
      setActiveSession(threadId)
      setEditingMessageDraft(null)
      connect(threadId)
      if (!fixedSessionId) {
        handledSessionLinkRef.current = threadId
        navigate(`/chat?session=${encodeURIComponent(threadId)}`)
      }
      invalidateChatSessionList()
    },
    [connect, fixedSessionId, navigate, setActiveSession, store]
  )

  const {
    interruptActiveRun,
    handleSend: runSend,
    handleFollowUp,
    handleEditMessage: runEditMessage,
    handleRegenerate: runRegenerate,
    forkAndSubmitTurn,
    handleToolPermissionDecision,
    handleAskUserQuestionSubmit,
  } = useAgentAnalyzeStream({
    input,
    mentions,
    sessionId,
    currentRoute: location.pathname,
    modelPreference,
  })

  const {
    activeMessageRef,
    messagesEndRef,
    tailSpacerRef,
    scrollContainerRef,
    scrollViewportContentRef,
    scrollContentRef,
    handleScroll,
    handleUserScrollIntent,
    beginLayoutChange,
    finishLayoutChange,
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
        setModelPreference(defaultChatModelRef.current)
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
    setModelPreference(defaultChatModelRef.current)
    const stored = fixedSessionId ?? getStorageItem(activeSessionStorageKey)
    const nextSessionId = stored ?? crypto.randomUUID()
    setInput('')
    setMentions([])
    setEditingMessageDraft(null)
    setActiveSession(nextSessionId)
    bindSession(nextSessionId, { fresh: !stored })
  }, [activeSessionStorageKey, bindSession, fixedSessionId, setActiveSession, setInput, userId])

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

  // `session` is the canonical document identity for a chat workspace tab.
  // Keep it in the URL so switching between tabs cannot collapse distinct
  // conversations back into one global `/chat` location. `fresh=1` is only a
  // one-shot creation instruction and is removed after the resident store is reset.
  useEffect(() => {
    if (fixedSessionId) return
    const requestedSessionId = chatLocationSessionId(location.search)
    if (!requestedSessionId) {
      handledSessionLinkRef.current = null
      return
    }
    if (handledSessionLinkRef.current === requestedSessionId) return
    const fresh = chatLocationWantsFreshSession(location.search)
    didBindInitialRef.current = true
    handledSessionLinkRef.current = requestedSessionId
    setInput('')
    setComposerMentions([])
    setEditingMessageDraft(null)
    setActiveSession(requestedSessionId)
    bindSession(requestedSessionId, { fresh })
    if (fresh) {
      navigate(`/chat?session=${encodeURIComponent(requestedSessionId)}`, {
        replace: true,
        state: location.state,
      })
    }
  }, [
    location.search,
    location.state,
    bindSession,
    navigate,
    setActiveSession,
    setComposerMentions,
    fixedSessionId,
    setInput,
  ])

  // Legacy "New session" deep-link (?new=1). Older product surfaces can invoke
  // it while ChatPage is already mounted, so this must react to live
  // `location.search`. Allocate a fresh id, reset the composer, and replace the
  // one-shot query with the canonical session URL.
  //
  // Prefill must be written to draft storage BEFORE setActiveSession: the
  // sessionId-scoped draft restore effect runs on the next render and would
  // otherwise clear a brand-new session's empty draft, wiping setInput(prefill).
  useEffect(() => {
    if (fixedSessionId) return
    if (!chatLocationWantsFreshSession(location.search)) {
      return
    }
    if (chatLocationSessionId(location.search)) return
    const prefill = chatLocationPrefill(location.search)
    const prefillMentions = chatLocationPrefillMentions(location.search)
    didBindInitialRef.current = true
    const newId = crypto.randomUUID()
    handledSessionLinkRef.current = newId
    setStorageItem(
      draftStorageKey(newId, userId),
      JSON.stringify({ input: prefill, mentions: prefillMentions })
    )
    setActiveSession(newId)
    bindSession(newId, { fresh: true })
    setInput(prefill)
    setComposerMentions(prefillMentions)
    setEditingMessageDraft(null)
    if (prefill) setComposerFocusKey((previous) => previous + 1)
    navigate(`/chat?session=${encodeURIComponent(newId)}`, {
      replace: true,
      state: location.state,
    })
  }, [
    location.search,
    location.state,
    bindSession,
    navigate,
    setActiveSession,
    setComposerMentions,
    fixedSessionId,
    userId,
    setInput,
  ])

  // Persist the exact sequence of the latest rendered attention record. The
  // same cursor is produced by live ingest and replay, so read state cannot
  // advance through a detached lifecycle or transport heuristic.
  useEffect(() => {
    if (latestAttentionGlobalSeq <= 0) return
    const body = { through_global_seq: latestAttentionGlobalSeq }
    let cancelled = false
    let retryAttempt = 0
    let retryTimer: ReturnType<typeof setTimeout> | undefined
    function scheduleRetry() {
      retryAttempt += 1
      const retryDelayMs = Math.min(1_000 * 2 ** (retryAttempt - 1), 30_000)
      retryTimer = setTimeout(persistReadCursor, retryDelayMs)
    }

    function persistReadCursor() {
      void customFetch<SessionReadStateResponse>(
        `/agents/sessions/${encodeURIComponent(sessionId)}/read-state`,
        {
          method: 'PUT',
          body,
        }
      )
        .then((response) => {
          if (cancelled) return
          const acknowledgedSeq = response.last_read_global_seq
          if (
            !Number.isSafeInteger(acknowledgedSeq) ||
            acknowledgedSeq < latestAttentionGlobalSeq
          ) {
            scheduleRetry()
            return
          }
          invalidateChatSessionList()
        })
        .catch((error: unknown) => {
          if (cancelled) return
          if (!isRetryableReadStateError(error)) {
            return
          }
          scheduleRetry()
        })
    }

    persistReadCursor()
    return () => {
      cancelled = true
      if (retryTimer !== undefined) clearTimeout(retryTimer)
    }
  }, [latestAttentionGlobalSeq, sessionId])

  // Derive turn-started / settled side effects from the store's isProcessing
  // transitions (the run itself is driven by the resident ingest, not here).
  const prevProcessingRef = useRef({ sessionId, isProcessing: false })
  useEffect(() => {
    const previous = prevProcessingRef.current
    prevProcessingRef.current = { sessionId, isProcessing }
    if (previous.sessionId !== sessionId) return
    if (!previous.isProcessing && isProcessing) {
      requestScrollToActiveMessage()
      setSessionRefreshTrigger((p) => p + 1)
    } else if (previous.isProcessing && !isProcessing) {
      setSessionRefreshTrigger((p) => p + 1)
      onSessionSettled?.()
    }
  }, [isProcessing, onSessionSettled, requestScrollToActiveMessage, sessionId])

  const handleEditMessage = useCallback(
    (messageId: number) => {
      const message = readMessages().find(
        (candidate) => candidate.id === messageId && candidate.role === 'user'
      )
      if (!message?.interactionId) {
        return
      }
      releaseUnsubmittedAttachments()
      if (queuedEditDraft) {
        void restoreQueuedTurn(
          queuedEditDraft.threadId,
          queuedEditDraft.index,
          queuedEditDraft.submission
        )
        setQueuedEditDraft(null)
      }
      setInput(message.content)
      setComposerMentions(message.mentions ?? [])
      setImages(message.images ?? [])
      setFiles(message.files ?? [])
      setEditingMessageDraft({
        turnId: message.interactionId,
      })
      setComposerFocusKey((prev) => prev + 1)
    },
    [
      queuedEditDraft,
      releaseUnsubmittedAttachments,
      readMessages,
      restoreQueuedTurn,
      setComposerMentions,
      setInput,
      setImages,
      setFiles,
    ]
  )

  const handleCancelMessageEdit = useCallback(() => {
    releaseUnsubmittedAttachments()
    const queuedDraft = queuedEditDraft
    if (queuedDraft) {
      void restoreQueuedTurn(queuedDraft.threadId, queuedDraft.index, queuedDraft.submission)
      setQueuedEditDraft(null)
    }
    setEditingMessageDraft(null)
    setInput('')
    setComposerMentions([])
    setImages([])
    setFiles([])
  }, [
    queuedEditDraft,
    releaseUnsubmittedAttachments,
    restoreQueuedTurn,
    setComposerMentions,
    setInput,
    setImages,
    setFiles,
  ])

  const submitQueuedEdit = useCallback(
    async (draft: QueuedEditDraft, payload: ChatTurnSendPayload): Promise<boolean> => {
      const selectedModel = getModelById(modelPreference)
      const selectedEffort = chatModelReasoningEffort(modelPreference)
      const updated = {
        ...draft.submission,
        ...payload,
        clientUserMessageId: crypto.randomUUID(),
        model: selectedModel.providerModel,
        effort: selectedEffort === 'off' ? 'none' : selectedEffort,
      }
      try {
        const outcome = await submitTurn(sessionId, updated)
        // A failed admission is already retained by the queue. Restoring another
        // copy or keeping it in the composer would introduce a second retry owner.
        if (outcome === 'failed') return false
      } catch (error) {
        await restoreQueuedTurn(sessionId, draft.index, updated)
        toast.error('Could not update queued message', {
          description: error instanceof Error ? error.message : 'The message was restored.',
        })
        return false
      }
      try {
        const currentIds = turnQueue
          .snapshot(sessionId)
          .items.map((item) => item.submission.clientUserMessageId)
        await reorderQueuedTurns(
          sessionId,
          editedQueueOrder(currentIds, { ...draft, submission: updated })
        )
      } catch (error) {
        // Admission already succeeded; an ordering failure cannot undo it or
        // justify restoring a second copy of an active submission.
        toast.error('Could not reorder queued messages', {
          description: error instanceof Error ? error.message : 'Please try again.',
        })
      }
      return true
    },
    [modelPreference, reorderQueuedTurns, restoreQueuedTurn, sessionId, submitTurn, turnQueue]
  )

  const submitComposerOperation = useCallback(
    (
      key: string,
      start: () => Promise<{ accepted: boolean; threadId?: string } | null>,
      consumeDraft: boolean,
      errorTitle: string
    ): Promise<boolean> => {
      const operation = composerOperation.current
      if (
        operation.pending &&
        operation.key === key &&
        operation.pendingRevision === operation.revision
      )
        return operation.pending
      const revision = ++operation.revision
      const pending = Promise.resolve()
        .then(start)
        .then((result) => {
          if (!result || operation.revision !== revision) return false
          if (consumeDraft) {
            // Session-switch cleanup must not flush the pre-submit draft back over
            // the consumed value while React batches these state changes.
            if (pendingDraftSave.current) window.clearTimeout(pendingDraftSave.current.timeoutId)
            pendingDraftSave.current = null
            setStorageItem(
              draftStorageKey(sessionId, userId),
              JSON.stringify({ input: '', mentions: [] })
            )
            setInput('')
            setComposerMentions([])
            setImages([])
            setFiles([])
            setEditingMessageDraft(null)
            setQueuedEditDraft(null)
          }
          if (result.threadId) activateSession(result.threadId)
          return result.accepted
        })
        .catch((error: unknown) => {
          if (operation.revision !== revision) return false
          toast.error(errorTitle, {
            description: error instanceof Error ? error.message : 'Please try again.',
          })
          return false
        })
        .finally(() => {
          if (operation.pending === pending) operation.pending = null
        })
      operation.key = key
      operation.pendingRevision = revision
      operation.pending = pending
      return pending
    },
    [activateSession, sessionId, setComposerMentions, setInput, setImages, setFiles, userId]
  )

  const handleOpenQueuedTurnInSideChat = useCallback(
    async (clientUserMessageId: string): Promise<void> => {
      await submitComposerOperation(
        `side-chat:${clientUserMessageId}`,
        async () => {
          const removed = await removeQueuedTurn(sessionId, clientUserMessageId)
          if (!removed) return null
          const { index, submission } = removed
          try {
            return await forkAndSubmitTurn(submission)
          } catch (error) {
            try {
              await restoreQueuedTurn(sessionId, index, submission)
            } catch (restoreError) {
              throw new AggregateError(
                [error, restoreError],
                'Could not restore the queued message after side chat failed.'
              )
            }
            throw error
          }
        },
        false,
        'Could not open side chat'
      )
    },
    [forkAndSubmitTurn, removeQueuedTurn, restoreQueuedTurn, sessionId, submitComposerOperation]
  )

  const handleRegenerate = useCallback(
    async (messageId: number): Promise<void> => {
      await submitComposerOperation(
        `regenerate:${messageId}`,
        async () => {
          return runRegenerate(messageId)
        },
        false,
        'Could not regenerate the answer'
      )
    },
    [runRegenerate, submitComposerOperation]
  )

  const handleSend = useCallback(
    async (payload?: ChatTurnSendPayload) => {
      const submission = payload ?? { query: input, mentions, images, files }
      if (!submission.query.trim() && !submission.images?.length && !submission.files?.length)
        return false
      const queuedDraft = queuedEditDraft
      if (queuedDraft) {
        return submitComposerOperation(
          `queue:${queuedDraft.submission.clientUserMessageId}`,
          async () => {
            const accepted = await submitQueuedEdit(queuedDraft, submission)
            return { accepted, ...(accepted && navigateOnSend ? { threadId: sessionId } : {}) }
          },
          true,
          'Could not update queued message'
        )
      }
      if (!editingMessageDraft) {
        return submitComposerOperation(
          'send',
          async () => {
            const outcome = await runSend(submission)
            if (!outcome) return null
            return {
              accepted: outcome !== 'failed',
              ...(outcome !== 'failed' && navigateOnSend ? { threadId: sessionId } : {}),
            }
          },
          true,
          'Could not send message'
        )
      }
      const targetTurnId = editingMessageDraft.turnId
      return submitComposerOperation(
        `edit:${targetTurnId}`,
        async () => {
          return runEditMessage(targetTurnId, submission)
        },
        true,
        'Could not send edited message'
      )
    },
    [
      editingMessageDraft,
      input,
      mentions,
      images,
      files,
      navigateOnSend,
      sessionId,
      queuedEditDraft,
      runEditMessage,
      runSend,
      submitComposerOperation,
      submitQueuedEdit,
    ]
  )

  const handleStopGeneration = useCallback(() => {
    void interruptActiveRun().catch((error: unknown) => {
      // A terminal may win the race between the user's click and the actor's
      // interrupt admission. Codex treats this as an already-settled request;
      // the canonical terminal owns the visible state transition.
      if (error instanceof ChatWsRequestError && error.message === 'no active turn to interrupt') {
        return
      }
      toast.error('Could not stop this run')
    })
    setComposerFocusKey((prev) => prev + 1)
  }, [interruptActiveRun])

  const handleMessageFeedback = useCallback(
    async (
      messageId: number,
      feedback: MessageFeedback | null,
      animationComplete?: Promise<boolean>
    ) => {
      const message = readMessages().find((candidate) => candidate.id === messageId)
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
          toast.success('Thanks', {
            icon: toastIcons.thumbsUp,
            description: 'We saved your helpful vote.',
          })
        } else if (vote === -1) {
          toast.success('Thanks', {
            icon: toastIcons.thumbsDown,
            description: 'We saved your feedback.',
          })
          // Save immediately; only the follow-up dialog waits for the local effect.
          if (animationComplete && !(await animationComplete)) return
          if (
            feedbackDialogSessionRef.current !== sessionId ||
            readMessages().find((candidate) => candidate.id === messageId)?.feedback !== 'down'
          )
            return
          const failedTools =
            message.runTimeline?.filter(
              (item) => item.kind === 'tool' && item.details?.status === 'error'
            ) ?? []
          const failedTool =
            failedTools.length === 1 && failedTools[0]?.kind === 'tool' ? failedTools[0] : null
          requestBetaFeedback('thumbs_down', 'ai_response', {
            sessionId,
            interactionId: message.interactionId,
            messageId: String(messageId),
            ...(failedTool ? { callId: failedTool.callId, toolName: failedTool.toolName } : {}),
          })
        } else {
          toast.success('Feedback cleared', {
            icon: toastIcons.delete,
            description: 'Your vote was removed.',
          })
        }
      } catch (error) {
        dispatchChatHistory(chatPageActions.setMessageFeedback(messageId, previousFeedback, false))
        console.error('Failed to save message feedback:', error)
        toast.error('Could not save feedback. Please try again.')
      }
    },
    [dispatchChatHistory, readMessages, sessionId]
  )

  const handleSessionSelect = useCallback(
    // VES-168 b-no-session-switch-interrupt: switching sessions must NOT
    // interrupt the in-flight run — the actor owns it and keeps streaming into
    // the store. We just re-point the socket and re-subscribe.
    async (id: string) => {
      activateSession(id)
      scrollTranscriptToBottom()
    },
    [activateSession, scrollTranscriptToBottom]
  )

  const handleNewSession = useCallback(() => {
    const newId = crypto.randomUUID()
    activateSession(newId, { fresh: true })
    setInput('')
    setComposerMentions([])
    setEditingMessageDraft(null)
  }, [activateSession, setComposerMentions, setInput])

  const handleSessionDeleted = useCallback(
    (deletedId: string) => {
      if (deletedId !== sessionId) {
        return
      }
      const newId = crypto.randomUUID()
      activateSession(newId, { fresh: true })
      setInput('')
      setComposerMentions([])
      setEditingMessageDraft(null)
      setSessionRefreshTrigger((prev) => prev + 1)
    },
    [sessionId, activateSession, setComposerMentions, setInput]
  )

  const applyProposalGroupFromApi = useCallback(
    (messageId: number, raw: unknown) => {
      const wrapped = raw && typeof raw === 'object' && !Array.isArray(raw) ? [raw] : []
      const normalized = normalizeStoredProposalGroups(wrapped)
      const next = normalized[0]
      if (next) {
        dispatchChatHistory(chatPageActions.upsertProposalGroup(messageId, next))
      }
      return next ?? null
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
        return applyProposalGroupFromApi(messageId, response.proposal_group)
      } catch {
        return null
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
          const approved =
            applyProposalGroupFromApi(messageId, response.proposal_group) ??
            (await tryRefreshProposalGroupFromServer(messageId, groupId))
          setSessionRefreshTrigger((prev) => prev + 1)
          void invalidateLedgerDerivedQueries(queryClient)
          if (approved) showApprovedProposalToast(approved, navigate, queryClient)
          else toast.warning('Approved, but the result could not be loaded. Refresh to view it.')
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
                icon: toastIcons.sync,
                description: 'Your view was updated to match the latest version on the server.',
              })
              return
            }
            const refreshed = await tryRefreshProposalGroupFromServer(messageId, groupId)
            if (refreshed) {
              toast.error('Could not approve', {
                description:
                  typeof body.detail === 'string'
                    ? body.detail
                    : 'Approval failed. The card has been refreshed; no approval was completed.',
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
    [applyProposalGroupFromApi, navigate, queryClient, tryRefreshProposalGroupFromServer]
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
          const approved =
            applyProposalGroupFromApi(messageId, response.proposal_group) ??
            (await tryRefreshProposalGroupFromServer(messageId, groupId))
          setSessionRefreshTrigger((prev) => prev + 1)
          void invalidateLedgerDerivedQueries(queryClient)
          if (approved) showApprovedProposalToast(approved, navigate, queryClient)
          else toast.warning('Approved, but the result could not be loaded. Refresh to view it.')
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
                icon: toastIcons.sync,
                description: 'Your view was updated to match the latest version on the server.',
              })
              return
            }
            const refreshed = await tryRefreshProposalGroupFromServer(messageId, groupId)
            if (refreshed) {
              toast.error('Could not approve', {
                description:
                  typeof body.detail === 'string'
                    ? body.detail
                    : 'Approval failed. The card has been refreshed; no approval was completed.',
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
    [applyProposalGroupFromApi, navigate, queryClient, tryRefreshProposalGroupFromServer]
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
                icon: toastIcons.sync,
                description: 'Your view was updated to match the latest version on the server.',
              })
              return
            }
            const refreshed = await tryRefreshProposalGroupFromServer(messageId, groupId)
            if (refreshed) {
              toast.info('Proposal status updated', {
                icon: toastIcons.sync,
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
                icon: toastIcons.sync,
                description: 'Your view was updated to match the latest version on the server.',
              })
              return
            }
            const refreshed = await tryRefreshProposalGroupFromServer(messageId, groupId)
            if (refreshed) {
              toast.info('Proposal status updated', {
                icon: toastIcons.sync,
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
      try {
        const response = await customFetch<{ proposal_group: Record<string, unknown> }>(
          `/agents/proposal-groups/${encodeURIComponent(groupId)}/items/${encodeURIComponent(itemId)}`,
          { method: 'PATCH', body: { expected_version: version, patch } }
        )
        applyProposalGroupFromApi(messageId, response.proposal_group)
        const saved = normalizeStoredProposalGroups([response.proposal_group])[0]
        if (!saved) throw new Error('The server returned an invalid proposal.')
        return saved
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          const body = error.body as { proposal_group?: Record<string, unknown> } | undefined
          if (body?.proposal_group) applyProposalGroupFromApi(messageId, body.proposal_group)
          else await tryRefreshProposalGroupFromServer(messageId, groupId)
          throw new Error(
            'This proposal changed while you were editing. Review the latest values before retrying.'
          )
        }
        throw error
      }
    },
    [applyProposalGroupFromApi, tryRefreshProposalGroupFromServer]
  )

  const isEmptySession =
    !isSessionHistoryLoading &&
    !sessionHistoryError &&
    (chatHistory.length === 0 ||
      (chatHistory.length === 1 &&
        chatHistory[0].role === 'strategist' &&
        chatHistory[0].ref?.startsWith('SYS-')))

  return {
    transcriptStore: store,
    historyPagination: snapshot.historyPagination,
    loadOlderHistory,
    input,
    setInput,
    mentions,
    setMentions: setComposerMentions,
    images,
    setImages,
    files,
    setFiles,
    composerDraftKey: `${composerFocusKey}:${editingMessageDraft?.turnId ?? queuedEditDraft?.submission.clientUserMessageId ?? 'new'}`,
    isEditingMessage: editingMessageDraft !== null || queuedEditDraft !== null,
    composerFocusKey,
    modelPreference,
    setModelPreference,
    sessionId,
    sessionRefreshTrigger,
    chatHistory,
    contextWindowUsage,
    isProcessing,
    activeRunId,
    turnQueueSnapshot,
    isSessionHistoryLoading,
    sessionHistoryError,
    retrySessionHistory,
    isEmptySession,
    abortActiveStream: handleStopGeneration,
    handleSteerQueuedTurn,
    handleRetryQueuedTurn,
    handleResumeQueuedTurns,
    handleCheckSubmissionStatus,
    handleReorderQueuedTurns,
    handleDeleteQueuedTurn,
    handleEditQueuedTurn,
    handleOpenQueuedTurnInSideChat,
    handleQueueingPreferenceChange,
    handleSend,
    handleFollowUp,
    handleEditMessage,
    handleCancelMessageEdit,
    handleRegenerate,
    handleScroll,
    handleUserScrollIntent,
    beginLayoutChange,
    finishLayoutChange,
    handleSessionSelect,
    handleNewSession,
    handleSessionDeleted,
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
    scrollViewportContentRef,
    scrollContentRef,
  }
}
