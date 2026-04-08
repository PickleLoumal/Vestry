import { transactionKeys } from '@/components/transactions/api'
import { ApiError, type QuantReport, customFetch } from '@/shared/api'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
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
import { useAgentAnalyzeStream } from './useAgentAnalyzeStream'
import { useChatScroll } from './useChatScroll'

const DEFAULT_MODEL = 'reasoning'
const ALLOWED_MODELS = ['fast', 'reasoning', 'gemini', 'gemini-thinking']

export function useChatPageController() {
  const queryClient = useQueryClient()
  const [input, setInput] = useState('')

  const [modelPreference, setModelPreference] = useState<string>(() => {
    const stored = getStorageItem(MODEL_STORAGE_KEY)
    return stored && ALLOWED_MODELS.includes(stored) ? stored : DEFAULT_MODEL
  })

  const initialSessionId = useMemo(() => getStorageItem(SESSION_STORAGE_KEY), [])
  const [sessionId, setSessionId] = useState<string>(() => initialSessionId ?? crypto.randomUUID())
  const hasRestoredSession = useRef(false)
  const activeSessionIdRef = useRef(sessionId)
  const historyLoadVersionRef = useRef(0)
  const nextMessageIdRef = useRef(1)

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

  const [quantMetrics, setQuantMetrics] = useState<QuantReport['metrics'] | null>(null)
  const [sessionRefreshTrigger, setSessionRefreshTrigger] = useState(0)
  const requestStartedHandlerRef = useRef<() => void>(() => {})
  const [chatHistory, dispatchChatHistory] = useReducer(chatPageReducer, [])

  useEffect(() => {
    const fetchQuantMetrics = async () => {
      try {
        const data = await customFetch<QuantReport>('/quant/deepscan', {
          method: 'POST',
          body: { cash_flow_months: 3 },
        })

        if (data.metrics) {
          setQuantMetrics(data.metrics)
        } else {
          console.log('Initial metrics fetch failed, will populate on first query')
        }
      } catch {
        console.log('Initial metrics parse failed')
      }
    }

    void fetchQuantMetrics()
  }, [])

  const handleCurrentRequestSettled = useCallback(() => {
    setSessionRefreshTrigger((prev) => prev + 1)
  }, [])

  const handleRequestStarted = useCallback(() => {
    invalidateHistoryLoads()
    requestStartedHandlerRef.current()
  }, [invalidateHistoryLoads])

  const { abortActiveStream, handleSend, handleToolPermissionDecision, isProcessing } =
    useAgentAnalyzeStream({
      input,
      setInput,
      sessionId,
      modelPreference,
      getNextMessageId,
      dispatchChatHistory,
      onRequestStarted: handleRequestStarted,
      onCurrentRequestSettled: handleCurrentRequestSettled,
    })

  const {
    messagesEndRef,
    scrollContainerRef,
    handleScroll,
    requestScrollToUserMessage,
    scrollTranscriptToTop,
  } = useChatScroll({
    chatHistory,
    isProcessing,
  })

  useEffect(() => {
    requestStartedHandlerRef.current = requestScrollToUserMessage
  }, [requestScrollToUserMessage])

  const handleFactSelect = useCallback((messageId: number, factId: string) => {
    dispatchChatHistory(chatPageActions.selectFact(messageId, factId))
  }, [])

  const loadSessionHistory = useCallback(
    async (id: string) => {
      const requestVersion = historyLoadVersionRef.current + 1
      historyLoadVersionRef.current = requestVersion

      const isStaleRequest = () =>
        historyLoadVersionRef.current !== requestVersion || activeSessionIdRef.current !== id

      try {
        const history = await customFetch<SessionHistoryItem[]>(`/agents/sessions/${id}/history`)

        if (isStaleRequest()) {
          return
        }

        if (history.length === 0) {
          dispatchChatHistory(chatPageActions.clearConversation())
          return
        }

        const startingMessageId = nextMessageIdRef.current
        const restoredHistory = buildChatHistoryFromHistory(history, startingMessageId)
        nextMessageIdRef.current = startingMessageId + restoredHistory.length

        dispatchChatHistory(chatPageActions.replaceHistory(restoredHistory))
        scrollTranscriptToTop()
      } catch (error) {
        if (isStaleRequest()) {
          return
        }

        console.error('Failed to fetch session history:', error)
        dispatchChatHistory(chatPageActions.clearConversation())
      }
    },
    [scrollTranscriptToTop]
  )

  useEffect(() => {
    if (!initialSessionId || hasRestoredSession.current) {
      return
    }

    hasRestoredSession.current = true
    void loadSessionHistory(initialSessionId)
  }, [initialSessionId, loadSessionHistory])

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
  }, [abortActiveStream, invalidateHistoryLoads, setActiveSession])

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
      setSessionRefreshTrigger((prev) => prev + 1)
    },
    [sessionId, abortActiveStream, invalidateHistoryLoads, setActiveSession]
  )

  const applyProposalGroupFromApi = useCallback(
    (messageId: number, raw: unknown) => {
      const [next] = normalizeStoredProposalGroups(
        raw && typeof raw === 'object' && !Array.isArray(raw) ? [raw] : []
      )
      if (next) {
        dispatchChatHistory(chatPageActions.upsertProposalGroup(messageId, next))
      }
    },
    []
  )

  const handleApproveProposalGroup = useCallback(
    async (messageId: number, groupId: string, version: number) => {
      try {
        const response = await customFetch<{ proposal_group: Record<string, unknown> }>(
          `/agents/proposal-groups/${encodeURIComponent(groupId)}/approve-all`,
          {
            method: 'POST',
            body: { expected_version: version },
          }
        )
        applyProposalGroupFromApi(messageId, response.proposal_group)
        void queryClient.invalidateQueries({ queryKey: transactionKeys.all })
        void queryClient.invalidateQueries({ queryKey: ['quant'] })
      } catch (error) {
        if (error instanceof ApiError && error.status === 409 && error.body && typeof error.body === 'object') {
          const body = error.body as { proposal_group?: unknown }
          if (body.proposal_group) {
            applyProposalGroupFromApi(messageId, body.proposal_group)
            return
          }
        }
        console.error('Failed to approve proposal group:', error)
      }
    },
    [applyProposalGroupFromApi, queryClient]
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
          {
            method: 'PATCH',
            body: { expected_version: version, patch },
          }
        )
        applyProposalGroupFromApi(messageId, response.proposal_group)
      } catch (error) {
        if (error instanceof ApiError && error.status === 409 && error.body && typeof error.body === 'object') {
          const body = error.body as { proposal_group?: unknown; detail?: unknown }
          if (body.proposal_group) {
            applyProposalGroupFromApi(messageId, body.proposal_group)
            return
          }
        }
        console.error('Failed to edit proposal group item:', error)
      }
    },
    [applyProposalGroupFromApi]
  )

  const handleApprovalDecision = useCallback(
    async (messageId: number, proposalId: string, approved: boolean) => {
      try {
        const response = await customFetch<{
          proposal: {
            proposal_id: string
            status: 'approved' | 'rejected' | 'pending'
            execution_result?: Record<string, unknown> | null
          }
        }>('/agents/approve', {
          method: 'POST',
          body: {
            proposal_id: proposalId,
            approved,
          },
        })

        dispatchChatHistory(
          chatPageActions.applyApprovalDecision({
            messageId,
            proposalId,
            status: response.proposal.status,
            executionResult: response.proposal.execution_result ?? null,
          })
        )

        if (approved && response.proposal.status === 'approved') {
          void queryClient.invalidateQueries({ queryKey: transactionKeys.all })
          void queryClient.invalidateQueries({ queryKey: ['quant'] })
        }
      } catch (error) {
        console.error('Failed to apply approval decision:', error)
      }
    },
    [queryClient]
  )

  const isEmptySession =
    chatHistory.length === 0 ||
    (chatHistory.length === 1 &&
      chatHistory[0].role === 'strategist' &&
      chatHistory[0].ref?.startsWith('SYS-'))

  return {
    input,
    setInput,
    modelPreference,
    setModelPreference,
    sessionId,
    sessionRefreshTrigger,
    quantMetrics,
    chatHistory,
    isProcessing,
    isEmptySession,
    handleSend,
    handleScroll,
    handleSessionSelect,
    handleNewSession,
    handleSessionDeleted,
    handleFactSelect,
    handleApprovalDecision,
    handleApproveProposalGroup,
    handleEditProposalGroupItem,
    handleToolPermissionDecision,
    messagesEndRef,
    scrollContainerRef,
  }
}
