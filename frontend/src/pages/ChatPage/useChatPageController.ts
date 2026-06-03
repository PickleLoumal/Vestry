import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { ApiError, customFetch } from '@/shared/api'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { chatPageActions, chatPageReducer } from './chatPageReducer'
import {
  MODEL_STORAGE_KEY,
  SESSION_STORAGE_KEY,
  type SessionHistoryItem,
  buildChatHistoryFromHistory,
  getStorageItem,
  normalizeStoredProposalGroups,
  setStorageItem,
} from './chatStreamUtils'
import type { ChatMention } from './mentions/types'
import type { MessageFeedback } from './types'
import { useAgentAnalyzeStream } from './useAgentAnalyzeStream'
import { useChatScroll } from './useChatScroll'

const DEFAULT_MODEL = 'reasoning'
const ALLOWED_MODELS = ['fast', 'reasoning', 'gemini', 'gemini-thinking']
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

function draftStorageKey(sessionId: string) {
  return `${CHAT_DRAFT_PREFIX}${sessionId}`
}

const INITIAL_REQUEST_STARTED_HANDLER = () => {}

type EditingMessageDraft = {
  messageId: number
  originalContent: string
}

export function useChatPageController() {
  const queryClient = useQueryClient()
  const location = useLocation()
  const navigate = useNavigate()
  const [input, setInput] = useState('')
  const [mentions, setMentions] = useState<ChatMention[]>([])
  const [editingMessageDraft, setEditingMessageDraft] = useState<EditingMessageDraft | null>(null)
  const [composerFocusKey, setComposerFocusKey] = useState(0)
  const setComposerMentions = useCallback((nextMentions: ChatMention[]) => {
    setMentions(nextMentions)
  }, [])

  const [modelPreference, setModelPreference] = useState<string>(() => {
    const stored = getStorageItem(MODEL_STORAGE_KEY)
    return stored && ALLOWED_MODELS.includes(stored) ? stored : DEFAULT_MODEL
  })
  const [webSearchEnabled, setWebSearchEnabled] = useState(false)

  const initialSessionId = useMemo(() => getStorageItem(SESSION_STORAGE_KEY), [])
  const [sessionId, setSessionId] = useState<string>(() => initialSessionId ?? crypto.randomUUID())
  const hasRestoredSession = useRef(false)
  const activeSessionIdRef = useRef(sessionId)
  const historyLoadVersionRef = useRef(0)
  const nextMessageIdRef = useRef(1)
  const loadSessionHistoryRef = useRef<((id: string) => Promise<void>) | null>(null)

  const setActiveSession = useCallback((id: string) => {
    activeSessionIdRef.current = id
    setSessionId(id)
    setStorageItem(SESSION_STORAGE_KEY, id)
  }, [])

  const invalidateHistoryLoads = useCallback(() => {
    historyLoadVersionRef.current += 1
  }, [])

  const getNextMessageId = useCallback(() => {
    const id = nextMessageIdRef.current
    nextMessageIdRef.current += 1
    return id
  }, [])

  useEffect(() => {
    setStorageItem(MODEL_STORAGE_KEY, modelPreference)
  }, [modelPreference])

  useEffect(() => {
    activeSessionIdRef.current = sessionId
  }, [sessionId])

  useEffect(() => {
    const raw = getStorageItem(draftStorageKey(sessionId))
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
  }, [sessionId])

  useEffect(() => {
    setStorageItem(draftStorageKey(sessionId), JSON.stringify({ input, mentions }))
  }, [input, mentions, sessionId])

  const [sessionRefreshTrigger, setSessionRefreshTrigger] = useState(0)
  const requestStartedHandlerRef = useRef(INITIAL_REQUEST_STARTED_HANDLER)
  const [chatHistory, dispatchChatHistory] = useReducer(chatPageReducer, [])
  // One-way latch (per mount): true once the transcript load settles or there
  // is nothing to load. Gates resume-on-mount so the rebuilt in-flight turn is
  // not clobbered by a late `replaceHistory`. Resets on remount (navigation).
  const [historyReady, setHistoryReady] = useState(false)
  const [isSessionHistoryLoading, setIsSessionHistoryLoading] = useState(
    () => Boolean(initialSessionId) && !chatLocationWantsFreshSession(location.search)
  )

  const handleCurrentRequestSettled = useCallback(() => {
    setSessionRefreshTrigger((prev) => prev + 1)
  }, [])

  const handleRequestStarted = useCallback(() => {
    invalidateHistoryLoads()
    setIsSessionHistoryLoading(false)
    setSessionRefreshTrigger((prev) => prev + 1)
    requestStartedHandlerRef.current()
  }, [invalidateHistoryLoads])

  const handleBranchRequestSettled = useCallback(() => {
    // Branch streams already update the live transcript with the new run_id.
    // Reloading history here remounts the whole transcript, causing answer flicker and scroll loss.
    setSessionRefreshTrigger((prev) => prev + 1)
  }, [])

  const {
    abortActiveStream,
    handleSend: runSend,
    handleEditMessage: runEditMessage,
    handleRegenerate,
    handleToolPermissionDecision,
    handleAskUserQuestionSubmit,
    isProcessing,
  } = useAgentAnalyzeStream({
    input,
    setInput,
    mentions,
    setMentions: setComposerMentions,
    sessionId,
    modelPreference,
    webSearchEnabled,
    chatHistory,
    getNextMessageId,
    dispatchChatHistory,
    historyReady,
    onRequestStarted: handleRequestStarted,
    onCurrentRequestSettled: handleCurrentRequestSettled,
    onBranchRequestSettled: handleBranchRequestSettled,
  })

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
    abortActiveStream({ restorePromptIfNoThinking: true })
    setComposerFocusKey((prev) => prev + 1)
  }, [abortActiveStream])

  const {
    activeMessageRef,
    messagesEndRef,
    tailSpacerRef,
    scrollContainerRef,
    handleScroll,
    handleUserScrollIntent,
    requestScrollToActiveMessage,
  } = useChatScroll({
    chatHistory,
    isProcessing,
  })

  useEffect(() => {
    requestStartedHandlerRef.current = requestScrollToActiveMessage
  }, [requestScrollToActiveMessage])

  const handleFactSelect = useCallback((messageId: number, factId: string) => {
    dispatchChatHistory(chatPageActions.selectFact(messageId, factId))
  }, [])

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
        } else {
          toast.success('Feedback cleared', { description: 'Your vote was removed.' })
        }
      } catch (error) {
        dispatchChatHistory(chatPageActions.setMessageFeedback(messageId, previousFeedback, false))
        console.error('Failed to save message feedback:', error)
        toast.error('Could not save feedback. Please try again.')
      }
    },
    [chatHistory, sessionId]
  )

  const loadSessionHistory = useCallback(
    async (id: string) => {
      const requestVersion = historyLoadVersionRef.current + 1
      historyLoadVersionRef.current = requestVersion
      setIsSessionHistoryLoading(true)

      const isStaleRequest = () =>
        historyLoadVersionRef.current !== requestVersion || activeSessionIdRef.current !== id

      try {
        const history = await customFetch<SessionHistoryItem[]>(`/agents/sessions/${id}/history`)

        if (isStaleRequest()) {
          return
        }

        if (history.length === 0) {
          dispatchChatHistory(chatPageActions.clearConversation())
          setHistoryReady(true)
          setIsSessionHistoryLoading(false)
          return
        }

        const startingMessageId = nextMessageIdRef.current
        const restoredHistory = buildChatHistoryFromHistory(history, startingMessageId)
        const maxRestoredId = restoredHistory.length
          ? Math.max(...restoredHistory.map((m) => m.id))
          : startingMessageId - 1
        nextMessageIdRef.current = maxRestoredId + 1

        dispatchChatHistory(chatPageActions.replaceHistory(restoredHistory))
        setHistoryReady(true)
        setIsSessionHistoryLoading(false)
        requestScrollToActiveMessage()
      } catch (error) {
        if (isStaleRequest()) {
          return
        }

        console.error('Failed to fetch session history:', error)
        dispatchChatHistory(chatPageActions.clearConversation())
        setHistoryReady(true)
        setIsSessionHistoryLoading(false)
      }
    },
    [requestScrollToActiveMessage]
  )

  useEffect(() => {
    loadSessionHistoryRef.current = loadSessionHistory
  }, [loadSessionHistory])

  useEffect(() => {
    if (chatLocationWantsFreshSession(location.search)) {
      setHistoryReady(true)
      setIsSessionHistoryLoading(false)
      return
    }
    if (!initialSessionId) {
      setHistoryReady(true)
      setIsSessionHistoryLoading(false)
      return
    }
    if (hasRestoredSession.current) {
      return
    }

    hasRestoredSession.current = true
    void loadSessionHistory(initialSessionId)
  }, [location.search, initialSessionId, loadSessionHistory])

  useEffect(() => {
    setStorageItem(SESSION_STORAGE_KEY, sessionId)
  }, [sessionId])

  const handleSessionSelect = useCallback(
    async (id: string) => {
      abortActiveStream()
      setActiveSession(id)
      await loadSessionHistory(id)
    },
    [abortActiveStream, loadSessionHistory, setActiveSession]
  )

  const handleNewSession = useCallback(() => {
    abortActiveStream()
    invalidateHistoryLoads()
    const newId = crypto.randomUUID()
    setActiveSession(newId)
    dispatchChatHistory(chatPageActions.clearConversation())
    setIsSessionHistoryLoading(false)
    setInput('')
    setComposerMentions([])
    setEditingMessageDraft(null)
  }, [abortActiveStream, invalidateHistoryLoads, setActiveSession])

  useEffect(() => {
    if (!chatLocationWantsFreshSession(location.search)) {
      return
    }
    handleNewSession()
    hasRestoredSession.current = true
    navigate('/chat', { replace: true })
  }, [location.search, handleNewSession, navigate])

  const handleSessionDeleted = useCallback(
    (deletedId: string) => {
      if (deletedId !== sessionId) {
        return
      }

      abortActiveStream()
      invalidateHistoryLoads()
      const newId = crypto.randomUUID()
      setActiveSession(newId)
      dispatchChatHistory(chatPageActions.clearConversation())
      setIsSessionHistoryLoading(false)
      setInput('')
      setComposerMentions([])
      setEditingMessageDraft(null)
      setSessionRefreshTrigger((prev) => prev + 1)
    },
    [sessionId, abortActiveStream, invalidateHistoryLoads, setActiveSession]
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
          toast.error(error instanceof Error ? error.message : 'Could not reject. Please try again.')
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
    webSearchEnabled,
    setWebSearchEnabled,
    sessionId,
    sessionRefreshTrigger,
    chatHistory,
    isProcessing,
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
  }
}
