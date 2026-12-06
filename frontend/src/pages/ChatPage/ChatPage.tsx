// @refresh reset
// Hook-only controller dependencies lack Fast Refresh signatures. Remount on
// development edits so changed hook order cannot reuse incompatible state.
import type { ChatTurnSendPayload, FinancialMissionIntent } from '@/components/chat/chatTurnQueue'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import {
  APP_SIDEBAR_RESIZE_END_EVENT,
  isAppSidebarResizing,
} from '@/components/layout/appSidebarResizeLifecycle'
import {
  VESTRY_DECISION_VISIBLE_MS,
  type VestryDecisionOutcome,
  VestryDecisionPill,
} from '@/components/ui/VestryDecisionBar'
import { RunningSpinner } from '@/components/ui/spinner'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  CsvImportCard,
  type CsvImportSession,
  CsvImportWorkspace,
  approveCsvImport,
  getCsvImport,
  retryCsvImport,
} from '@/features/csv-import'
import { useFinancialMission } from '@/features/missions'
import { cn } from '@/lib/utils'
import { useListChatArtifactsAgentsSessionsSessionIdArtifactsGet } from '@/shared/api/generated/endpoints/agents/agents'
import { useGetAiSessionTokenTotalsAiUsageSessionsSessionIdTokensGet } from '@/shared/api/generated/endpoints/ai-usage/ai-usage'
import type { ChatSuggestion } from '@/shared/api/generated/model'
import { ACTIVE_CSV_IMPORT_STORAGE_KEY } from '@/shared/userStorage'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  type ComponentProps,
  memo,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react'
import { useOutletContext } from 'react-router'
import { toast } from 'sonner'
import { useVqlEvidenceSource, VqlEvidenceReader } from './vqlEvidence'
import { FollowUpContext } from './AnswerFollowUps'
import { ASK_USER_QUESTION_TOOL_NAME, AskQuestionCard } from './AskQuestionCard'
import { ChatApprovalModeControl } from './ChatApprovalModeControl'
import { ChatCsvPreviewProvider } from './ChatCsvPreview'
import { ChatInput } from './ChatInput'
import { ChatNavigationRail } from './ChatNavigationRail'
import { ChatScrollLayoutProvider } from './ChatScrollLayoutContext'
import {
  ChatTranscriptViewport,
  ChatViewportRow,
  type ChatVirtualEntry,
  ChatVirtualTranscript,
} from './ChatTranscriptViewport'
import { StructuredStrategistRow, mergeProposalGroupsForDisplay } from './StructuredStrategistRow'
import { SuggestedPrompts, consumeSuggestedPrompt } from './SuggestedPrompts'
import { ToolPermissionCard } from './ToolPermissionCard'
import { TranscriptRow } from './TranscriptRow'
import { useMessageProjection } from './chatMessageProjection'
import { collectChatSources } from './chatSources'
import { getStorageItem, resolveTimelineToolPermission, setStorageItem } from './chatStreamUtils'
import type { ChatTranscriptStore } from './chatTranscriptStore'
import { type ProposalSource, proposalSource } from './chatWorkspaceFiles'
import type { ToolPermissionState } from './types'
import { useChatPageController } from './useChatPageController'

const SOURCE_FIELDS = ['attribution', 'runTimeline', 'memoryCitation'] as const
const PERMISSION_FIELDS = ['role', 'toolPermissions'] as const
const PROPOSAL_FIELDS = ['id', 'role', 'runTimeline', 'proposalGroups', 'streamComplete'] as const
const TURN_FIELDS = ['id', 'role'] as const

type MessageRowProps = Omit<
  ComponentProps<typeof StructuredStrategistRow>,
  'showLogo' | 'proposalDecisionSources' | 'msg'
> & {
  proposalDecisionSources: NonNullable<
    ComponentProps<typeof StructuredStrategistRow>['proposalDecisionSources']
  >
  sessionId: string
  messageId: number
  store: ChatTranscriptStore
  transcriptViewport: ChatTranscriptViewport
  index: number
  turnId: number
  previousRole: string | undefined
  latestTurnAnchorIndex: number | null
  handleActiveMessageRef: (node: HTMLDivElement | null) => void
  onEditMessage: ComponentProps<typeof TranscriptRow>['onEditMessage']
}
const MessageRow = memo(function MessageRow({
  messageId,
  store,
  sessionId,
  transcriptViewport,
  index,
  turnId,
  previousRole,
  latestTurnAnchorIndex,
  handleActiveMessageRef,
  dockedToolPermissionCallId,
  proposalDecisionContainer,
  proposalDecisionSources,
  onEditMessage,
  onApproveProposalGroup,
  onApproveProposalGroupItem,
  onRejectProposalGroup,
  onRejectProposalGroupItem,
  onEditProposalGroupItem,
  onFeedback,
  onToolPermissionDecision,
  onRegenerate,
}: MessageRowProps) {
  const subscribe = useCallback(
    (listener: () => void) => store.subscribeMessage(sessionId, messageId, listener),
    [store, sessionId, messageId]
  )
  const read = useCallback(
    () => store.getMessage(sessionId, messageId),
    [store, sessionId, messageId]
  )
  const msg = useSyncExternalStore(subscribe, read)
  const evidenceSource = useVqlEvidenceSource(store.resolveEvidence, sessionId, msg)
  if (!msg) return null
  return (
    <ChatViewportRow
      key={`${sessionId}:${msg.id}`}
      viewport={transcriptViewport}
      messageId={msg.id}
      role={msg.role}
      turnId={turnId}
      retained={
        (latestTurnAnchorIndex !== null && index >= latestTurnAnchorIndex) ||
        msg.toolPermissions?.some((permission) => permission.status === 'pending') === true ||
        mergeProposalGroupsForDisplay(msg.runTimeline, msg.proposalGroups).some(
          (group) =>
            proposalDecisionSources.get(group.group_id)?.messageId === msg.id &&
            group.items.some((item) => item.status === 'pending')
        )
      }
      activeRef={index === latestTurnAnchorIndex ? handleActiveMessageRef : undefined}
      className={cn(
        index > 0 &&
          (msg.role === 'strategist' && previousRole === 'user'
            ? 'mt-8 md:mt-10'
            : 'mt-16 md:mt-24')
      )}
    >
      {msg.role === 'strategist' ? (
        <VqlEvidenceReader.Provider value={evidenceSource}>
          <StructuredStrategistRow
            msg={msg}
            dockedToolPermissionCallId={dockedToolPermissionCallId}
            proposalDecisionContainer={proposalDecisionContainer}
            proposalDecisionSources={proposalDecisionSources}
            onApproveProposalGroup={onApproveProposalGroup}
            onApproveProposalGroupItem={onApproveProposalGroupItem}
            onRejectProposalGroup={onRejectProposalGroup}
            onRejectProposalGroupItem={onRejectProposalGroupItem}
            onEditProposalGroupItem={onEditProposalGroupItem}
            onFeedback={onFeedback}
            onToolPermissionDecision={onToolPermissionDecision}
            onRegenerate={onRegenerate}
            showLogo={false}
          />
        </VqlEvidenceReader.Provider>
      ) : (
        <TranscriptRow msg={msg} onEditMessage={onEditMessage} />
      )}
    </ChatViewportRow>
  )
})

const CSV_IMPORT_POLLING_STATUSES = new Set(['queued', 'parsing', 'analyzing', 'committing'])
const COMPOSER_TRANSCRIPT_GAP_PX = 32
const ACTIVE_COMPOSER_TRANSCRIPT_GAP_PX = 80
/** Empty-state greetings — professional, simple financial check-in questions (Mark / Humanizer). */
const EMPTY_STATE_GREETINGS = [
  'What would you like to analyze today?',
  'Would like to adjust your budget targets?',
  'What would you like to query in your ledger?',
  'What decision would you like to model today?',
  'What financial scenarios should we model next?',
  'Curious about your recent spending patterns?',
  'Curious where your money is going?',
] as const

function pickEmptyStateGreeting(): string {
  const index = Math.floor(Math.random() * EMPTY_STATE_GREETINGS.length)
  return EMPTY_STATE_GREETINGS[index] ?? EMPTY_STATE_GREETINGS[0]
}

const interactionFailureDescription = (error: unknown): string =>
  error instanceof Error && error.message.trim() ? error.message : 'Please try again.'

/**
 * VESTRY TERMINAL - SWISS INTELLIGENCE CHAT
 * ------------------------------------
 * Design Philosophy: International Typographic Style (Swiss Style).
 * Refined Layout: Clean grids, purposeful whitespace, and structured hierarchy.
 */

export interface ChatPageProps {
  fixedSessionId?: string | null
  onSessionSettled?: () => void
  onInteractionStateChange?: (state: ChatInteractionState) => void
}

export interface ChatInteractionState {
  isProcessing: boolean
  hasPendingQuestion: boolean
}

const isComposerInputTarget = (target: EventTarget | null): boolean =>
  target instanceof Element && Boolean(target.closest('input, textarea, [contenteditable="true"]'))

export default function ChatPage({
  fixedSessionId = null,
  onSessionSettled,
  onInteractionStateChange,
}: ChatPageProps = {}) {
  const { setChatSessionApi } = useOutletContext<AppLayoutChatOutletContext>()
  const { me } = useUserAuth()
  const missionsEnabled = me?.capabilities?.financialMissions === true
  const prefersReducedMotion = useReducedMotion()
  const [appliedSuggestedTask, setAppliedSuggestedTask] = useState<ChatSuggestion | null>(null)
  const [suggestionsInteraction, setSuggestionsInteraction] = useState<{
    sessionId: string | null
  } | null>(null)
  const [armedMission, setArmedMission] = useState<symbol | null>(null)
  const missionArmed = armedMission !== null
  const handleMissionArmedChange = useCallback((armed: boolean) => {
    setArmedMission(armed ? Symbol() : null)
    if (!armed) setAppliedSuggestedTask(null)
  }, [])
  const [dropOverlayContainer, setDropOverlayContainer] = useState<HTMLElement | null>(null)
  const attachDropOverlayContainer = useCallback((node: HTMLElement | null) => {
    // The workspace panel owns the visible rounded edge; the inner chat main
    // is rectangular and cannot supply that contour to a portalled overlay.
    setDropOverlayContainer(node?.closest<HTMLElement>('#workspace-tab-panel') ?? node)
  }, [])
  const [composerReservePx, setComposerReservePx] = useState(160)
  const [csvImportSession, setCsvImportSession] = useState<CsvImportSession | null>(null)
  const [csvWorkspaceOpen, setCsvWorkspaceOpen] = useState(false)
  const [csvActionPending, setCsvActionPending] = useState(false)
  const [csvImportError, setCsvImportError] = useState<string | null>(null)
  const [toolPermissionOutcome, setToolPermissionOutcome] = useState<{
    callId: string
    outcome: VestryDecisionOutcome
  } | null>(null)
  const [submittedQuestion, setSubmittedQuestion] = useState<{
    sessionId: string
    callId: string
  } | null>(null)
  const awaitingToolPermissionResolutionRef = useRef<string | null>(null)
  const csvApprovalKeysRef = useRef<Record<string, string>>({})
  const composerReserveObserverRef = useRef<ResizeObserver | null>(null)
  const composerReserveNodeRef = useRef<HTMLDivElement | null>(null)
  const composerReservePendingRef = useRef(false)
  const [emptyStateGreeting] = useState(pickEmptyStateGreeting)

  const rememberCsvImportSession = useCallback((next: CsvImportSession) => {
    setCsvImportSession(next)
    setStorageItem(ACTIVE_CSV_IMPORT_STORAGE_KEY, next.id)
  }, [])

  useEffect(() => {
    const storedId = getStorageItem(ACTIVE_CSV_IMPORT_STORAGE_KEY)
    if (!storedId) return
    const controller = new AbortController()
    getCsvImport(storedId, controller.signal)
      .then(rememberCsvImportSession)
      .catch(() => {
        try {
          window.localStorage.removeItem(ACTIVE_CSV_IMPORT_STORAGE_KEY)
        } catch {
          // Storage may be disabled or replaced by a partial test/runtime shim.
        }
      })
    return () => controller.abort()
  }, [rememberCsvImportSession])

  useEffect(() => {
    if (!csvImportSession || !CSV_IMPORT_POLLING_STATUSES.has(csvImportSession.status)) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      getCsvImport(csvImportSession.id, controller.signal)
        .then(rememberCsvImportSession)
        .catch((error: unknown) => {
          if (!controller.signal.aborted) {
            setCsvImportError(
              error instanceof Error ? error.message : 'Unable to refresh the CSV import'
            )
          }
        })
    }, 1500)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [csvImportSession, rememberCsvImportSession])

  const handleCsvApprove = useCallback(async () => {
    if (!csvImportSession || csvActionPending) return
    const keyScope = `${csvImportSession.id}:${csvImportSession.version}`
    const idempotencyKey =
      csvApprovalKeysRef.current[keyScope] ??
      `csv-import-${keyScope}-${globalThis.crypto?.randomUUID?.() ?? Date.now()}`
    csvApprovalKeysRef.current[keyScope] = idempotencyKey
    setCsvActionPending(true)
    setCsvImportError(null)
    try {
      rememberCsvImportSession(
        await approveCsvImport(csvImportSession.id, {
          version: csvImportSession.version,
          idempotency_key: idempotencyKey,
        })
      )
    } catch (error: unknown) {
      setCsvImportError(error instanceof Error ? error.message : 'Unable to approve this import')
    } finally {
      setCsvActionPending(false)
    }
  }, [csvActionPending, csvImportSession, rememberCsvImportSession])

  const handleCsvRetry = useCallback(async () => {
    if (!csvImportSession || csvActionPending) return
    setCsvActionPending(true)
    setCsvImportError(null)
    try {
      rememberCsvImportSession(await retryCsvImport(csvImportSession.id))
    } catch (error: unknown) {
      setCsvImportError(error instanceof Error ? error.message : 'Unable to retry this import')
    } finally {
      setCsvActionPending(false)
    }
  }, [csvActionPending, csvImportSession, rememberCsvImportSession])

  const {
    transcriptStore,
    historyPagination,
    loadOlderHistory,
    input,
    setInput,
    images,
    setImages,
    files,
    setFiles,
    composerDraftKey,
    mentions,
    setMentions,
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
    hasConversation,
    isEmptySession,
    isEditingMessage,
    composerFocusKey,
    abortActiveStream,
    handleSteerQueuedTurn,
    handleRetryQueuedTurn,
    handleReorderQueuedTurns,
    handleDeleteQueuedTurn,
    handleEditQueuedTurn,
    handleOpenQueuedTurnInSideChat,
    handleSend,
    handleFollowUp,
    handleEditMessage,
    handleCancelMessageEdit,
    handleRegenerate,
    handleScroll,
    handleUserScrollIntent,
    onHistoryOffsetChange,
    beginLayoutChange,
    finishLayoutChange,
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
  } = useChatPageController({ fixedSessionId, onSessionSettled })
  const { mission, missionRunId } = useFinancialMission(missionsEnabled ? sessionId : null)

  const applySuggestedTask = useCallback(
    (task: ChatSuggestion) => {
      setAppliedSuggestedTask(task)
      setInput(task.prompt)
    },
    [setInput]
  )

  useEffect(() => {
    if (!appliedSuggestedTask) return
    if (input !== appliedSuggestedTask.prompt) {
      setAppliedSuggestedTask(null)
    }
  }, [appliedSuggestedTask, input])

  const handleComposerSend = useCallback(
    async (payload?: ChatTurnSendPayload) => {
      const query = payload?.query ?? input
      const selectedTask = appliedSuggestedTask
      const financialMissionIntent: FinancialMissionIntent | undefined =
        missionsEnabled && armedMission ? { mode: 'required' } : undefined

      const accepted = await handleSend({
        query,
        mentions: payload?.mentions ?? mentions,
        images: payload?.images ?? [],
        files: payload?.files ?? [],
        ...(financialMissionIntent ? { financialMissionIntent } : {}),
      })
      if (!accepted) return
      setAppliedSuggestedTask((current) => current === selectedTask ? null : current)
      setArmedMission((current) => current === armedMission ? null : current)
      if (selectedTask && query === selectedTask.prompt) {
        void consumeSuggestedPrompt(selectedTask).catch(() => {
          // Sending succeeded; a feedback failure must never resend the turn.
          toast.error('Unable to update suggested prompts')
        })
      }
    },
    [appliedSuggestedTask, armedMission, handleSend, input, mentions, missionsEnabled]
  )

  const latestTurnAnchorIndex = useMemo(() => {
    if (chatHistory.length === 0) {
      return null
    }
    const lastIdx = chatHistory.length - 1
    const last = chatHistory[lastIdx]
    if (last?.role === 'strategist') {
      for (let i = lastIdx - 1; i >= 0; i--) {
        if (chatHistory[i]?.role === 'user') {
          return i
        }
      }
      return null
    }
    return last?.role === 'user' ? lastIdx : null
  }, [chatHistory])

  const handleActiveMessageRef = useCallback(
    (node: HTMLDivElement | null) => {
      ;(activeMessageRef as { current: HTMLDivElement | null }).current = node
    },
    [activeMessageRef]
  )
  const scrollLayoutCoordinator = useMemo(
    () => ({ beginLayoutChange, finishLayoutChange }),
    [beginLayoutChange, finishLayoutChange]
  )
  // The activity pill is absolutely positioned above ChatInput, so its 48px
  // footprint is not included in the measured composer height.
  const composerTranscriptGapPx = isProcessing
    ? ACTIVE_COMPOSER_TRANSCRIPT_GAP_PX
    : COMPOSER_TRANSCRIPT_GAP_PX

  const handleComposerReserveRef = useCallback(
    (node: HTMLDivElement | null) => {
      composerReserveObserverRef.current?.disconnect()
      composerReserveObserverRef.current = null
      composerReserveNodeRef.current = node

      if (!node || typeof ResizeObserver === 'undefined') {
        return
      }

      const updateReserve = () => {
        if (isAppSidebarResizing()) {
          composerReservePendingRef.current = true
          return
        }
        composerReservePendingRef.current = false
        const nextReserve = Math.max(
          104,
          Math.ceil(node.getBoundingClientRect().height + composerTranscriptGapPx)
        )
        setComposerReservePx((current) => (current === nextReserve ? current : nextReserve))
      }

      updateReserve()
      const observer = new ResizeObserver(updateReserve)
      observer.observe(node)
      composerReserveObserverRef.current = observer
    },
    [composerTranscriptGapPx]
  )

  useEffect(() => {
    const reconcileComposerReserve = () => {
      const node = composerReserveNodeRef.current
      if (!node || !composerReservePendingRef.current) return
      composerReservePendingRef.current = false
      const nextReserve = Math.max(
        104,
        Math.ceil(node.getBoundingClientRect().height + composerTranscriptGapPx)
      )
      setComposerReservePx((current) => (current === nextReserve ? current : nextReserve))
    }
    window.addEventListener(APP_SIDEBAR_RESIZE_END_EVENT, reconcileComposerReserve)
    return () => window.removeEventListener(APP_SIDEBAR_RESIZE_END_EVENT, reconcileComposerReserve)
  }, [composerTranscriptGapPx])

  useEffect(
    () => () => {
      composerReserveObserverRef.current?.disconnect()
      composerReserveObserverRef.current = null
    },
    []
  )

  const sourceMessages = useMessageProjection(chatHistory, SOURCE_FIELDS)
  const permissionMessages = useMessageProjection(chatHistory, PERMISSION_FIELDS)
  const proposalMessages = useMessageProjection(chatHistory, PROPOSAL_FIELDS)
  const turnMessages = useMessageProjection(chatHistory, TURN_FIELDS)
  const sourceEntries = useMemo(() => collectChatSources(sourceMessages), [sourceMessages])
  const workspaceRunning = useMemo(
    () =>
      chatHistory.some((message) => message.isLoading === true && message.streamComplete !== true),
    [chatHistory]
  )

  const { data: workspaceArtifacts } = useListChatArtifactsAgentsSessionsSessionIdArtifactsGet(
    sessionId ?? '',
    {
      query: {
        queryKey: ['chat-artifacts', me?.id, sessionId],
        enabled: !!sessionId && !workspaceRunning,
        networkMode: 'always',
      },
    }
  )

  const { data: sessionUsage } = useGetAiSessionTokenTotalsAiUsageSessionsSessionIdTokensGet(
    sessionId ?? '',
    {
      query: {
        queryKey: ['chat-session-tokens', me?.id, sessionId],
        enabled: !!sessionId && !workspaceRunning,
        staleTime: 0,
        networkMode: 'always',
      },
    }
  )

  const pendingQuestion = useMemo(() => {
    for (let messageIndex = chatHistory.length - 1; messageIndex >= 0; messageIndex -= 1) {
      const message = chatHistory[messageIndex]
      if (!message || message.role !== 'strategist') continue
      if (message.streamComplete === true || message.isLoading !== true) continue
      const permissions = message.toolPermissions ?? []
      const permissionsByCallId = new Map(
        permissions.map((permission) => [permission.callId, permission] as const)
      )
      const runTimeline = message.runTimeline ?? []
      const timelineQuestionCallIds = new Set<string>()
      for (let itemIndex = runTimeline.length - 1; itemIndex >= 0; itemIndex -= 1) {
        const item = runTimeline[itemIndex]
        if (!item || item.kind !== 'ask_question') continue
        timelineQuestionCallIds.add(item.callId)
        const permission = resolveTimelineToolPermission(
          item.permission,
          permissionsByCallId.get(item.callId)
        )
        if (permission.status === 'pending') {
          return { message, permission }
        }
      }
      for (
        let permissionIndex = permissions.length - 1;
        permissionIndex >= 0;
        permissionIndex -= 1
      ) {
        const permission = permissions[permissionIndex]
        if (
          permission &&
          !timelineQuestionCallIds.has(permission.callId) &&
          permission.toolName === ASK_USER_QUESTION_TOOL_NAME &&
          permission.status === 'pending'
        ) {
          return { message, permission }
        }
      }
    }
    return null
  }, [chatHistory])
  const activeInteractionRunId = pendingQuestion?.message.interactionId ?? activeRunId
  const activeTurnMission =
    missionsEnabled && missionRunId !== null && missionRunId === activeInteractionRunId
      ? mission
      : null
  const showFinancialMissionStep = isProcessing && activeTurnMission !== null
  const pendingToolPermission = useMemo(() => {
    for (let messageIndex = chatHistory.length - 1; messageIndex >= 0; messageIndex -= 1) {
      const message = chatHistory[messageIndex]
      if (!message || message.role !== 'strategist') continue
      if (message.streamComplete === true || message.isLoading !== true) continue
      const permissions = message.toolPermissions ?? []
      const permissionsByCallId = new Map(
        permissions.map((permission) => [permission.callId, permission] as const)
      )
      const timelinePermissionCallIds = new Set<string>()

      for (let itemIndex = (message.runTimeline ?? []).length - 1; itemIndex >= 0; itemIndex -= 1) {
        const item = message.runTimeline?.[itemIndex]
        if (!item || item.kind !== 'permission') continue
        timelinePermissionCallIds.add(item.callId)
        const permission = resolveTimelineToolPermission(
          item.permission,
          permissionsByCallId.get(item.callId)
        )
        if (permission.status === 'pending' && !permission.toolName.startsWith('propose_')) {
          return { message, permission }
        }
      }

      for (
        let permissionIndex = permissions.length - 1;
        permissionIndex >= 0;
        permissionIndex -= 1
      ) {
        const permission = permissions[permissionIndex]
        if (
          permission &&
          !timelinePermissionCallIds.has(permission.callId) &&
          permission.toolName !== ASK_USER_QUESTION_TOOL_NAME &&
          !permission.toolName.startsWith('propose_') &&
          permission.status === 'pending'
        ) {
          return { message, permission }
        }
      }
    }
    return null
  }, [chatHistory])
  const resolvedToolPermissionsByCallId = useMemo(() => {
    const resolved = new Map<string, ToolPermissionState>()
    for (const message of permissionMessages) {
      if (message.role !== 'strategist') continue
      for (const permission of message.toolPermissions ?? []) {
        if (permission.status !== 'pending') resolved.set(permission.callId, permission)
      }
    }
    return resolved
  }, [permissionMessages])
  const [proposalDecisionContainer, setProposalDecisionContainer] = useState<HTMLDivElement | null>(
    null
  )
  const proposalSourcesRef = useRef(
    new Map<
      string,
      {
        messageId: number
        canAct: boolean
        proposalGroup: ReturnType<typeof mergeProposalGroupsForDisplay>[number]
      }
    >()
  )
  const proposalDecisionSources = useMemo(() => {
    const sources = new Map<
      string,
      {
        messageId: number
        canAct: boolean
        proposalGroup: ReturnType<typeof mergeProposalGroupsForDisplay>[number]
      }
    >()
    for (const message of proposalMessages) {
      if (message.role !== 'strategist') continue
      for (const proposalGroup of mergeProposalGroupsForDisplay(
        message.runTimeline,
        message.proposalGroups
      )) {
        const existing = sources.get(proposalGroup.group_id)
        if (!existing || proposalGroup.version >= existing.proposalGroup.version) {
          sources.set(proposalGroup.group_id, {
            messageId: message.id,
            canAct: message.streamComplete !== false,
            proposalGroup,
          })
        }
      }
    }
    const previous = proposalSourcesRef.current
    if (
      sources.size === previous.size &&
      [...sources].every(([id, source]) => {
        const before = previous.get(id)
        return (
          before?.messageId === source.messageId &&
          before.canAct === source.canAct &&
          before.proposalGroup === source.proposalGroup
        )
      })
    )
      return previous
    proposalSourcesRef.current = sources
    return sources
  }, [proposalMessages])
  const proposalFilesRef = useRef(new Map<number, ProposalSource>())
  const workspaceFiles = useMemo(() => {
    const retained = new Map<number, ProposalSource>()
    const result = [
      ...(workspaceArtifacts ?? []),
      ...proposalMessages.flatMap((message) => {
        if (message.role !== 'strategist') return []
        const candidates = mergeProposalGroupsForDisplay(
          message.runTimeline,
          message.proposalGroups
        ).map((group) => ({
          ...proposalDecisionSources.get(group.group_id)!,
          onEditProposalGroupItem: handleEditProposalGroupItem,
        }))
        const before = proposalFilesRef.current.get(message.id)
        const unchanged =
          before &&
          before.proposals.length === candidates.length &&
          candidates.every((proposal, index) => {
            const previous = before.proposals[index]
            return (
              previous.proposalGroup === proposal.proposalGroup &&
              previous.messageId === proposal.messageId &&
              previous.canAct === proposal.canAct &&
              previous.onEditProposalGroupItem === proposal.onEditProposalGroupItem
            )
          })
        const source = unchanged ? before : proposalSource(message.id, candidates)
        if (source) retained.set(message.id, source)
        return source ? [source] : []
      }),
    ]
    proposalFilesRef.current = retained
    return result
  }, [workspaceArtifacts, proposalMessages, proposalDecisionSources, handleEditProposalGroupItem])
  const hasPendingQuestion = pendingQuestion !== null

  useEffect(() => {
    awaitingToolPermissionResolutionRef.current = null
    setToolPermissionOutcome(null)
    setSubmittedQuestion(null)
  }, [sessionId])

  useEffect(() => {
    if (pendingToolPermission) {
      awaitingToolPermissionResolutionRef.current = pendingToolPermission.permission.callId
      return
    }
    const callId = awaitingToolPermissionResolutionRef.current
    if (!callId) return
    const permission = resolvedToolPermissionsByCallId.get(callId)
    if (!permission || permission.toolName === ASK_USER_QUESTION_TOOL_NAME) return
    if (permission.status !== 'allowed' && permission.status !== 'denied') return
    awaitingToolPermissionResolutionRef.current = null
    setToolPermissionOutcome({
      callId,
      outcome: permission.status === 'allowed' ? 'authorized' : 'declined',
    })
  }, [pendingToolPermission, resolvedToolPermissionsByCallId])

  useEffect(() => {
    if (!toolPermissionOutcome) return
    const callId = toolPermissionOutcome.callId
    const timeoutId = window.setTimeout(() => {
      setToolPermissionOutcome((current) => (current?.callId === callId ? null : current))
    }, VESTRY_DECISION_VISIBLE_MS)

    return () => window.clearTimeout(timeoutId)
  }, [toolPermissionOutcome])

  useEffect(() => {
    if (isSessionHistoryLoading) return
    onInteractionStateChange?.({ isProcessing, hasPendingQuestion })
  }, [hasPendingQuestion, isProcessing, isSessionHistoryLoading, onInteractionStateChange])

  const submitQuestionDecision = useCallback(
    async (
      messageId: number,
      permission: ToolPermissionState,
      answers: Record<string, string>,
      action: 'submit' | 'skip'
    ) => {
      setSubmittedQuestion({ sessionId, callId: permission.callId })
      try {
        await handleAskUserQuestionSubmit(messageId, permission, answers)
      } catch (error) {
        setSubmittedQuestion((current) =>
          current?.sessionId === sessionId && current.callId === permission.callId ? null : current
        )
        toast.error(
          action === 'skip' ? 'Could not skip these questions' : 'Could not submit answers',
          {
            description: interactionFailureDescription(error),
          }
        )
      }
    },
    [handleAskUserQuestionSubmit, sessionId]
  )

  const submitToolPermissionDecision = useCallback(
    async (
      messageId: number,
      permission: ToolPermissionState,
      approved: boolean,
      answers?: Record<string, string>
    ) => {
      try {
        await handleToolPermissionDecision(messageId, permission, approved, answers)
      } catch (error) {
        toast.error(
          approved ? 'Could not authorize this action' : 'Could not decline this action',
          {
            description: interactionFailureDescription(error),
          }
        )
      }
    },
    [handleToolPermissionDecision]
  )

  const handleTranscriptScrollIntent = useCallback(
    (event: { type: string; deltaY?: number }) => {
      handleUserScrollIntent({ type: event.type, deltaY: event.deltaY })
    },
    [handleUserScrollIntent]
  )

  useEffect(() => {
    setChatSessionApi({
      sessionId,
      sessionRefreshTrigger,
      onSessionDeleted: handleSessionDeleted,
    })
    return () => setChatSessionApi(null)
  }, [sessionId, sessionRefreshTrigger, handleSessionDeleted, setChatSessionApi])

  const handleNavigationJump = useCallback(() => {
    handleUserScrollIntent({ type: 'pointerdown' })
  }, [handleUserScrollIntent])

  const messageTurnIds = useMemo(() => {
    let turnId: number | undefined
    return turnMessages.map((message) => {
      if (message.role === 'user') turnId = message.id
      return turnId
    })
  }, [turnMessages])
  const transcriptViewport = useMemo(() => new ChatTranscriptViewport(onHistoryOffsetChange), [sessionId, onHistoryOffsetChange])
  const attachTranscriptViewport = useCallback(
    (node: HTMLDivElement | null) => {
      scrollContainerRef.current = node
      transcriptViewport.attach(node)
    },
    [scrollContainerRef, transcriptViewport]
  )
  useEffect(() => {
    transcriptViewport.attach(scrollContainerRef.current)
    return () => transcriptViewport.attach(null)
  }, [scrollContainerRef, transcriptViewport])

  const transcriptEntries = useMemo<ChatVirtualEntry[]>(
    () =>
      chatHistory.map((msg, index) => ({
        id: msg.id,
        turnId: messageTurnIds[index] ?? msg.id,
        retained:
          (latestTurnAnchorIndex !== null && index >= latestTurnAnchorIndex) ||
          msg.toolPermissions?.some((permission) => permission.status === 'pending') === true ||
          mergeProposalGroupsForDisplay(msg.runTimeline, msg.proposalGroups).some(
            (group) =>
              proposalDecisionSources.get(group.group_id)?.messageId === msg.id &&
              group.items.some((item) => item.status === 'pending')
          ),
      })),
    [chatHistory, messageTurnIds, latestTurnAnchorIndex, proposalDecisionSources]
  )

  const renderTranscriptRow = useCallback(
    (entry: ChatVirtualEntry, index: number) => (
      <MessageRow
        key={`${sessionId}:${entry.id}`}
        messageId={entry.id}
        store={transcriptStore}
        sessionId={sessionId}
        transcriptViewport={transcriptViewport}
        index={index}
        turnId={entry.turnId}
        previousRole={chatHistory[index - 1]?.role}
        latestTurnAnchorIndex={latestTurnAnchorIndex}
        handleActiveMessageRef={handleActiveMessageRef}
        dockedToolPermissionCallId={
          pendingQuestion?.permission.callId ?? pendingToolPermission?.permission.callId
        }
        proposalDecisionContainer={proposalDecisionContainer}
        proposalDecisionSources={proposalDecisionSources}
        onApproveProposalGroup={handleApproveProposalGroup}
        onApproveProposalGroupItem={handleApproveProposalGroupItem}
        onRejectProposalGroup={handleRejectProposalGroup}
        onRejectProposalGroupItem={handleRejectProposalGroupItem}
        onEditProposalGroupItem={handleEditProposalGroupItem}
        onFeedback={handleMessageFeedback}
        onToolPermissionDecision={handleToolPermissionDecision}
        onRegenerate={handleRegenerate}
        onEditMessage={chatHistory[index]?.interactionId === activeRunId ? undefined : handleEditMessage}
      />
    ),
    [
      activeRunId,
      chatHistory,
      sessionId,
      transcriptStore,
      transcriptViewport,
      latestTurnAnchorIndex,
      handleActiveMessageRef,
      pendingQuestion?.permission.callId,
      pendingToolPermission?.permission.callId,
      proposalDecisionContainer,
      proposalDecisionSources,
      handleApproveProposalGroup,
      handleApproveProposalGroupItem,
      handleRejectProposalGroup,
      handleRejectProposalGroupItem,
      handleEditProposalGroupItem,
      handleMessageFeedback,
      handleToolPermissionDecision,
      handleRegenerate,
      handleEditMessage,
    ]
  )

  const loadPreviousPage = useCallback(() => {
    if (!historyPagination.hasMore || historyPagination.isLoading) return
    void loadOlderHistory(sessionId)
  }, [
    historyPagination.hasMore,
    historyPagination.isLoading,
    loadOlderHistory,
    sessionId,
  ])
  const handleTranscriptScroll = useCallback(
    (event: React.UIEvent<HTMLDivElement>) => {
      handleScroll()
      if (event.currentTarget.scrollTop < 240 && !historyPagination.error) loadPreviousPage()
    },
    [handleScroll, loadPreviousPage, historyPagination.error]
  )

  const renderComposerStack = ({
    composerPlaceholderVariant = 'followUp',
    reserveRef,
    showInput = true,
  }: {
    composerPlaceholderVariant?: 'welcome' | 'followUp'
    reserveRef?: (node: HTMLDivElement | null) => void
    showInput?: boolean
  } = {}) => (
    <div
      ref={reserveRef}
      className="pointer-events-none relative z-[1] flex w-full max-w-3xl flex-col"
    >
      {showInput ? (
        <div className="pointer-events-auto relative z-[1] w-full">
          {csvImportSession ? (
            <CsvImportCard
              className="mb-3 max-h-[min(22rem,42vh)] overflow-y-auto"
              session={csvImportSession}
              onOpenWorkspace={() => setCsvWorkspaceOpen(true)}
              onApprove={csvImportSession.status === 'ready' ? handleCsvApprove : undefined}
              onRetry={csvImportSession.status === 'failed' ? handleCsvRetry : undefined}
              actionPending={csvActionPending}
            />
          ) : null}
          {csvImportError ? (
            <p
              role="alert"
              className="mb-2 rounded-[12px] border border-red-edge bg-red-soft px-3 py-2 text-[11px] text-red-ink"
            >
              {csvImportError}
            </p>
          ) : null}
          {pendingQuestion ? (
            <div
              data-testid="pending-question-dock"
              hidden={
                submittedQuestion?.sessionId === sessionId &&
                submittedQuestion.callId === pendingQuestion.permission.callId
              }
              className={cn(
                'mx-auto max-h-[min(34rem,calc(100vh-12rem))] w-full overflow-y-auto',
                showFinancialMissionStep ? 'mb-14' : 'mb-2',
                'max-w-[700px]'
              )}
            >
              <AskQuestionCard
                key={pendingQuestion.permission.callId}
                permission={pendingQuestion.permission}
                liveEvidence={pendingQuestion.message.liveEvidence}
                className="w-full"
                onSubmit={(answers) =>
                  submitQuestionDecision(
                    pendingQuestion.message.id,
                    pendingQuestion.permission,
                    answers,
                    'submit'
                  )
                }
                onSkip={(answers) =>
                  submitQuestionDecision(
                    pendingQuestion.message.id,
                    pendingQuestion.permission,
                    answers,
                    'skip'
                  )
                }
              />
            </div>
          ) : null}
          <div className="pointer-events-none absolute inset-x-0 bottom-full z-20 mx-auto flow-root w-full max-w-[700px]">
            <AnimatePresence mode="wait">
              {pendingToolPermission ? (
                <motion.div
                  key={pendingToolPermission.permission.callId}
                  initial={{
                    opacity: 0,
                    scale: prefersReducedMotion ? 1 : 0.98,
                  }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{
                    opacity: 0,
                    scale: prefersReducedMotion ? 1 : 0.98,
                    transition: {
                      duration: prefersReducedMotion ? 0.12 : 0.2,
                      ease: 'easeInOut',
                    },
                  }}
                  transition={{
                    duration: prefersReducedMotion ? 0.12 : 0.2,
                    delay: prefersReducedMotion ? 0.12 : 0.2,
                    ease: 'easeInOut',
                  }}
                  className="pointer-events-auto absolute inset-x-0 bottom-full z-20 w-full pb-2"
                >
                  <div
                    data-testid="pending-tool-permission-dock"
                    className="mx-auto w-full max-w-[700px]"
                  >
                    <ToolPermissionCard
                      permission={pendingToolPermission.permission}
                      onDecision={async (_callId, approved, answers) => {
                        await submitToolPermissionDecision(
                          pendingToolPermission.message.id,
                          pendingToolPermission.permission,
                          approved,
                          answers
                        )
                      }}
                    />
                  </div>
                </motion.div>
              ) : toolPermissionOutcome ? (
                <motion.div
                  key={`${toolPermissionOutcome.callId}-${toolPermissionOutcome.outcome}`}
                  initial={{
                    opacity: 0,
                    scale: prefersReducedMotion ? 1 : 0.98,
                  }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={
                    prefersReducedMotion ? { opacity: 0, scale: 1 } : { opacity: 0, scale: 0.98 }
                  }
                  transition={{
                    duration: prefersReducedMotion ? 0.12 : 0.2,
                    ease: 'easeInOut',
                  }}
                  className="pointer-events-auto absolute inset-x-0 bottom-full z-20 mx-auto w-fit pb-4"
                >
                  <VestryDecisionPill outcome={toolPermissionOutcome.outcome} />
                </motion.div>
              ) : null}
            </AnimatePresence>
            {/* Approval overlays never contribute to the measured composer reserve. */}
            <div
              ref={setProposalDecisionContainer}
              data-testid="proposal-decision-dock"
              className="pointer-events-auto -mx-4 max-h-[40vh] overflow-y-auto px-4 pb-4 empty:hidden [&:not(:empty)]:-mb-2"
            />
          </div>
          <ChatInput
            key={sessionId}
            approvalModeControl={<ChatApprovalModeControl />}
            dropOverlayContainer={dropOverlayContainer}
            sessionId={sessionId}
            images={images}
            setImages={setImages}
            files={files}
            setFiles={setFiles}
            draftKey={composerDraftKey}
            input={input}
            setInput={setInput}
            mentions={mentions}
            setMentions={setMentions}
            isProcessing={isProcessing}
            handleSend={handleComposerSend}
            sendDisabled={Boolean(sessionHistoryError)}
            onStopGeneration={abortActiveStream}
            turnQueue={turnQueueSnapshot}
            onSteerQueuedTurn={handleSteerQueuedTurn}
            onRetryQueuedTurn={handleRetryQueuedTurn}
            onReorderQueuedTurns={handleReorderQueuedTurns}
            onDeleteQueuedTurn={handleDeleteQueuedTurn}
            onEditQueuedTurn={handleEditQueuedTurn}
            onOpenQueuedTurnInSideChat={handleOpenQueuedTurnInSideChat}
            isEditingMessage={isEditingMessage}
            onCancelEdit={handleCancelMessageEdit}
            focusKey={composerFocusKey}
            model={modelPreference}
            onModelChange={setModelPreference}
            missionArmed={missionsEnabled && missionArmed}
            onMissionArmedChange={missionsEnabled ? handleMissionArmedChange : undefined}
            dropUp
            composerPlaceholderVariant={composerPlaceholderVariant}
            financialMission={activeTurnMission}
            contextWindowUsage={contextWindowUsage}
          />
        </div>
      ) : null}
    </div>
  )

  const followUpContext = useMemo(
    () => ({ send: handleFollowUp, disabled: isProcessing }),
    [handleFollowUp, isProcessing]
  )

  return (
    <FollowUpContext.Provider value={followUpContext}>
      <ChatCsvPreviewProvider
        showConversationActions={hasConversation}
        sessionId={sessionId}
        files={workspaceFiles}
        sessionTokens={sessionId ? sessionUsage?.total_tokens : 0}
        sourceEntries={sourceEntries}
      >
        <div
          data-testid="chat-page-surface"
          className="vestry-compact-typography vestry-chat-typography vestry-text-primary flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-background [font-family:var(--font-family-sans)] selection:bg-inverse selection:text-inverse-foreground"
        >
          <div className="flex min-h-0 flex-1 flex-col">
            <main
              ref={attachDropOverlayContainer}
              data-testid="chat-main-surface"
              className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-background"
            >
              {isSessionHistoryLoading && chatHistory.length === 0 ? (
                <div className="pointer-events-none absolute inset-0 z-[2] flex items-center justify-center">
                  <RunningSpinner className="size-4" />
                </div>
              ) : null}
              {sessionHistoryError ? (
                <div
                  role="alert"
                  className="mx-auto flex items-center gap-3 px-5 py-3 text-sm text-muted-foreground"
                >
                  <span>{sessionHistoryError}</span>
                  <button
                    type="button"
                    className="text-foreground underline underline-offset-4"
                    onClick={retrySessionHistory}
                  >
                    Try again
                  </button>
                </div>
              ) : null}
              {isEmptySession ? (
                /* Suggestions sit outside the centered greeting/composer flow. */
                <div className="relative flex min-h-0 flex-1 flex-col px-5 tracking-normal md:px-10">
                  <motion.div
                    initial={prefersReducedMotion ? false : { opacity: 0.92 }}
                    animate={{ opacity: 1 }}
                    transition={{
                      duration: prefersReducedMotion ? 0 : 0.16,
                      ease: [0.23, 1, 0.32, 1],
                    }}
                    className="mx-auto flex min-h-0 w-full max-w-[1180px] flex-1 flex-col overflow-y-auto scrollbar-hide"
                  >
                    <div className="flex min-h-full flex-col items-center justify-center py-10 md:py-14">
                      <h1 className="vestry-type-display vestry-text-primary m-0 text-center [font-family:var(--font-family-sans)]">
                        {emptyStateGreeting}
                      </h1>

                      <div
                        className="relative z-[1] mt-8 w-full max-w-[760px]"
                        onPointerDownCapture={(event) => {
                          if (event.button === 0 && isComposerInputTarget(event.target)) {
                            setSuggestionsInteraction({ sessionId })
                          }
                        }}
                        onInputCapture={(event) => {
                          // Composition and paste need no printable keydown.
                          if (isComposerInputTarget(event.target)) {
                            setSuggestionsInteraction({ sessionId })
                          }
                        }}
                        onKeyDownCapture={(event) => {
                          if (
                            isComposerInputTarget(event.target) &&
                            !event.metaKey &&
                            !event.ctrlKey &&
                            !event.altKey &&
                            (event.key.length === 1 ||
                              ['Backspace', 'Delete', 'ArrowDown'].includes(event.key))
                          ) {
                            setSuggestionsInteraction({ sessionId })
                          }
                        }}
                        onKeyUpCapture={(event) => {
                          // Tab may begin outside this composer. Its keyup records
                          // keyboard entry without treating autofocus as intent.
                          if (event.key === 'Tab' && isComposerInputTarget(event.target)) {
                            setSuggestionsInteraction({ sessionId })
                          }
                        }}
                        onBlurCapture={(event) => {
                          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                            setSuggestionsInteraction(null)
                          }
                        }}
                      >
                        {renderComposerStack({ composerPlaceholderVariant: 'welcome' })}
                        {!hasPendingQuestion ? (
                          <div className="absolute inset-x-0 top-full px-3 pt-5 sm:px-5">
                            <SuggestedPrompts
                              key={sessionId}
                              onSelect={applySuggestedTask}
                              visible={Boolean(
                                suggestionsInteraction &&
                                  suggestionsInteraction.sessionId === sessionId
                              )}
                              paused={Boolean(input.trim())}
                            />
                          </div>
                        ) : null}
                      </div>
                    </div>
                  </motion.div>
                </div>
              ) : (
                /* ACTIVE SESSION */
                <>
                  <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
                    <div className="relative min-h-0 flex-1 min-w-0">
                      <div
                        aria-hidden="true"
                        data-app-shell-main-content-top-fade="full-bleed"
                        className="cw-chat-top-fade"
                      />

                      <ChatNavigationRail
                        key={sessionId ?? 'new-session'}
                        messages={chatHistory}
                        scrollContainerRef={scrollContainerRef}
                        onNavigate={handleNavigationJump}
                        viewport={transcriptViewport}
                      />
                      {/* Sources live in the workspace panel; the transcript stays visible. */}
                      <div
                        ref={attachTranscriptViewport}
                        onScroll={handleTranscriptScroll}
                        onWheel={handleTranscriptScrollIntent}
                        onTouchMove={handleTranscriptScrollIntent}
                        onPointerDown={handleTranscriptScrollIntent}
                        data-chat-scroll-container
                        className="absolute inset-0 z-[1] overflow-y-auto scrollbar-hide [overflow-anchor:none]"
                      >
                        <ChatScrollLayoutProvider coordinator={scrollLayoutCoordinator}>
                          <div ref={scrollViewportContentRef} className="px-8 pt-12 md:px-16">
                            <div
                              ref={scrollContentRef}
                              data-chat-navigation-content
                              className="mx-auto w-full max-w-3xl"
                              style={{
                                paddingBottom: `calc(${composerReservePx}px + env(safe-area-inset-bottom))`,
                              }}
                            >
                              <div>
                                {historyPagination.hasMore && (
                                  <button
                                    type="button"
                                    className="mb-6 text-sm text-muted-foreground"
                                    disabled={historyPagination.isLoading}
                                    onClick={loadPreviousPage}
                                  >
                                    {historyPagination.isLoading
                                      ? 'Loading earlier messages…'
                                      : historyPagination.error
                                        ? 'Retry loading earlier messages'
                                        : 'Load earlier messages'}
                                  </button>
                                )}
                                <ChatVirtualTranscript
                                  viewport={transcriptViewport}
                                  entries={transcriptEntries}
                                  renderRow={renderTranscriptRow}
                                />
                              </div>
                              <div ref={messagesEndRef} />
                            </div>
                            <div ref={tailSpacerRef} aria-hidden />
                          </div>
                        </ChatScrollLayoutProvider>
                      </div>
                    </div>
                  </div>

                  <div className="pointer-events-none absolute bottom-0 left-0 right-0 z-[50] isolate flex flex-col items-center px-8 md:px-16 pb-4 pt-20">
                    <div
                      data-testid="chat-composer-background"
                      className="pointer-events-none absolute inset-0 z-0 bg-gradient-to-t from-background via-background/95 to-transparent"
                      aria-hidden
                    />
                    {renderComposerStack({
                      reserveRef: handleComposerReserveRef,
                      showInput: true,
                    })}
                  </div>
                </>
              )}
            </main>
          </div>
          {csvImportSession ? (
            <CsvImportWorkspace
              open={csvWorkspaceOpen}
              session={csvImportSession}
              onOpenChange={setCsvWorkspaceOpen}
              onSessionChange={rememberCsvImportSession}
            />
          ) : null}
        </div>
      </ChatCsvPreviewProvider>
    </FollowUpContext.Provider>
  )
}
