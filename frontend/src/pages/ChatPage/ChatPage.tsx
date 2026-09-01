import { VestryLogo } from '@/components/brand/VestryLogo'
import type { ChatTurnSendPayload, FinancialMissionIntent } from '@/components/chat/chatTurnQueue'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import {
  APP_SIDEBAR_RESIZE_END_EVENT,
  isAppSidebarResizing,
} from '@/components/layout/appSidebarResizeLifecycle'
import GradualBlur from '@/components/ui/GradualBlur'
import {
  VESTRY_DECISION_VISIBLE_MS,
  type VestryDecisionOutcome,
  VestryDecisionPill,
} from '@/components/ui/VestryDecisionBar'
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
import { createClientTextAnswer } from '@/shared/api/attribution'
import {
  Activity01Icon,
  AirplaneTakeOff01Icon,
  Alert02Icon,
  Analytics02Icon,
  ArrowDataTransferHorizontalIcon,
  BalanceScaleIcon,
  BellDotIcon,
  Calendar03Icon,
  Cancel01Icon,
  ChartAnalysisIcon,
  ChartAverageIcon,
  ChartDecreaseIcon,
  ChartIncreaseIcon,
  ChartLineData02Icon,
  CoinsSwapIcon,
  DashboardSpeed01Icon,
  File01Icon,
  FlashIcon,
  HeartCheckIcon,
  Home01Icon,
  HourglassIcon,
  MoneyBag02Icon,
  PauseIcon,
  PieChartIcon,
  PiggyBankIcon,
  ReceiptTextIcon,
  RefreshIcon,
  Scissor01Icon,
  SearchVisualIcon,
  Shield01Icon,
  ShoppingBag01Icon,
  ShuffleIcon,
  Store01Icon,
  Target01Icon,
  Wallet01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { AnimatePresence, LayoutGroup, motion, useReducedMotion } from 'framer-motion'
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useOutletContext } from 'react-router'
import { toast } from 'sonner'
import type { AgentActivityState } from './AgentActivityPill'
import { ASK_USER_QUESTION_TOOL_NAME, AskQuestionCard } from './AskQuestionCard'
import { ChatInput } from './ChatInput'
import { ChatScrollLayoutProvider } from './ChatScrollLayoutContext'
import { type ChatSourceBrowseEntry, ChatSourcesBrowsePanel } from './ChatSourcesBrowsePanel'
import { type ChatTranscriptView, ChatTranscriptViewMenu } from './ChatTranscriptViewMenu'
import { isToolTimelineItemTerminal } from './RunActivityTimeline'
import { StructuredStrategistRow, mergeProposalGroupsForDisplay } from './StructuredStrategistRow'
import { ToolPermissionCard } from './ToolPermissionCard'
import { TranscriptRow } from './TranscriptRow'
import { getStorageItem, resolveTimelineToolPermission, setStorageItem } from './chatStreamUtils'
import { type SuggestedTask, pickRandomSuggestedTasks } from './suggestedTasks'
import type { ChatMessage, ToolPermissionState } from './types'
import { useChatPageController } from './useChatPageController'

const EMPTY_STATE_SUGGESTION_COUNT = 4
const SUGGESTION_ACCENT_CLASSES = [
  'text-blue-600',
  'text-violet-600',
  'text-emerald-600',
  'text-orange-600',
] as const
const ACTIVE_CSV_IMPORT_STORAGE_KEY = 'vestry:active-csv-import'
const CSV_IMPORT_POLLING_STATUSES = new Set(['queued', 'parsing', 'analyzing', 'committing'])
const COMPOSER_TRANSCRIPT_GAP_PX = 32
const ACTIVE_COMPOSER_TRANSCRIPT_GAP_PX = 80
const buildOnboardingGuideAnswer = (text: string, sessionId: string | null) =>
  createClientTextAnswer({
    text,
    documentId: 'client_onboarding_guide',
    runId: 'client_onboarding_guide_run',
    sessionId: sessionId ?? 'client_onboarding_session',
  })

/** Empty-state greetings — professional, simple financial check-in questions (Mark / Humanizer). */
const EMPTY_STATE_GREETINGS = [
  'What would you like to analyze today?',
  'Would like to adjust your budget targets?',
  'What would you like to query in your ledger?',
  'Would like to model a travel budget today?',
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

/** Per-task icons — keyed by `SuggestedTask.id` so titles never collide. */
const SUGGESTED_TASK_ICONS: Readonly<Record<string, IconSvgElement>> = {
  'tokyo-trip-liquidity': AirplaneTakeOff01Icon,
  'account-health-review': HeartCheckIcon,
  'last-month-expense-breakdown': ReceiptTextIcon,
  'burn-rate-runway-now': HourglassIcon,
  'abnormal-expenses-this-month': SearchVisualIcon,
  'portfolio-weekly-check': ChartAnalysisIcon,
  'savings-rate-thirty': PiggyBankIcon,
  'spending-trend-twelve-months': ChartLineData02Icon,
  'subscription-audit': BellDotIcon,
  'apartment-upgrade-stress-test': Home01Icon,
  'emergency-buffer-adequacy': Shield01Icon,
  'fastest-rising-categories': Alert02Icon,
  'big-purchase-funding-plan': ShoppingBag01Icon,
  'idle-cash-analysis': MoneyBag02Icon,
  'fixed-vs-discretionary-split': PieChartIcon,
  'budget-slippage-review': Target01Icon,
  'merchant-spend-creep': Store01Icon,
  'cashflow-by-account': ArrowDataTransferHorizontalIcon,
  'annual-prepay-decision': Calendar03Icon,
  'lifestyle-creep-analysis': ChartIncreaseIcon,
  'travel-spending-habit': AirplaneTakeOff01Icon,
  'best-rebalance-move': BalanceScaleIcon,
  'rmb-to-hkd-conversion': CoinsSwapIcon,
  'cash-allocation-plan': Wallet01Icon,
  'discretionary-freeze-sixty-days': PauseIcon,
  'current-spending-pressure-points': DashboardSpeed01Icon,
  'income-drop-twenty-percent': ChartDecreaseIcon,
  'month-end-forecast': Calendar03Icon,
  'spending-clusters': ChartAverageIcon,
  'next-forty-five-day-safety': Shield01Icon,
  'account-anomaly-scan': Activity01Icon,
  'avoidable-expenses-last-quarter': Scissor01Icon,
  'build-safety-buffer-faster': PiggyBankIcon,
  'quarterly-money-brief': File01Icon,
  'budget-reset-recommendations': RefreshIcon,
  'highest-leverage-move-this-month': FlashIcon,
}

function getSuggestedTaskIcon(taskId: string, _title: string): IconSvgElement {
  return SUGGESTED_TASK_ICONS[taskId] ?? Analytics02Icon
}

/**
 * VESTRY TERMINAL - SWISS INTELLIGENCE CHAT
 * ------------------------------------
 * Design Philosophy: International Typographic Style (Swiss Style).
 * Refined Layout: Clean grids, purposeful whitespace, and structured hierarchy.
 */

export interface ChatPageProps {
  mode?: 'standard' | 'onboarding'
  fixedSessionId?: string | null
  onboardingIntro?: string | null
  composerPlaceholder?: string | null
  composerAccessory?: ReactNode
  onOnboardingDraftUpdated?: () => void
  onSessionSettled?: () => void
  onInteractionStateChange?: (state: ChatInteractionState) => void
}

export interface ChatInteractionState {
  isProcessing: boolean
  hasPendingQuestion: boolean
}

export default function ChatPage({
  mode = 'standard',
  fixedSessionId = null,
  onboardingIntro = null,
  composerPlaceholder = null,
  composerAccessory = null,
  onOnboardingDraftUpdated,
  onSessionSettled,
  onInteractionStateChange,
}: ChatPageProps = {}) {
  const { setChatSessionApi } = useOutletContext<AppLayoutChatOutletContext>()
  const isOnboarding = mode === 'onboarding'
  const prefersReducedMotion = useReducedMotion()
  const [suggestedTasks, setSuggestedTasks] = useState(() =>
    pickRandomSuggestedTasks(EMPTY_STATE_SUGGESTION_COUNT)
  )
  const [appliedSuggestedTask, setAppliedSuggestedTask] = useState<SuggestedTask | null>(null)
  const [missionArmed, setMissionArmed] = useState(false)
  const [transcriptView, setTranscriptView] = useState<ChatTranscriptView>('answer')
  const [composerReservePx, setComposerReservePx] = useState(160)
  const [csvImportSession, setCsvImportSession] = useState<CsvImportSession | null>(null)
  const [csvWorkspaceOpen, setCsvWorkspaceOpen] = useState(false)
  const [csvActionPending, setCsvActionPending] = useState(false)
  const [csvImportError, setCsvImportError] = useState<string | null>(null)
  const [toolPermissionOutcome, setToolPermissionOutcome] = useState<{
    callId: string
    outcome: VestryDecisionOutcome
  } | null>(null)
  const awaitingToolPermissionResolutionRef = useRef<string | null>(null)
  const [isAgentActivityResumeDelayed, setIsAgentActivityResumeDelayed] = useState(false)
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

  const showNextSuggestedGroup = useCallback(() => {
    setSuggestedTasks(pickRandomSuggestedTasks(EMPTY_STATE_SUGGESTION_COUNT))
  }, [])

  const {
    input,
    setInput,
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
    isEmptySession,
    isEditingMessage,
    composerFocusKey,
    abortActiveStream,
    handleSteerQueuedTurn,
    handleRetryQueuedTurn,
    handleResumeQueuedTurns,
    handleReorderQueuedTurns,
    handleDeleteQueuedTurn,
    handleEditQueuedTurn,
    handleOpenQueuedTurnInSideChat,
    handleQueueingPreferenceChange,
    handleSend,
    handleEditMessage,
    handleCancelMessageEdit,
    handleRegenerate,
    handleScroll,
    handleUserScrollIntent,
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
  const { mission, missionRunId } = useFinancialMission(isOnboarding ? null : sessionId)

  const applySuggestedTask = useCallback(
    (task: SuggestedTask) => {
      setAppliedSuggestedTask(task)
      setInput(task.prompt)
    },
    [setInput]
  )

  const dismissAppliedSuggestion = useCallback(() => {
    setAppliedSuggestedTask(null)
    setInput('')
  }, [setInput])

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
        selectedTask && query === selectedTask.prompt
          ? {
              mode: 'required',
              sourceId: selectedTask.id,
              expectedNodes: selectedTask.nodes,
            }
          : missionArmed
            ? { mode: 'required' }
            : undefined

      setAppliedSuggestedTask(null)
      setMissionArmed(false)
      await handleSend({
        query,
        mentions: payload?.mentions ?? mentions,
        images: payload?.images ?? [],
        ...(financialMissionIntent ? { financialMissionIntent } : {}),
      })
    },
    [appliedSuggestedTask, handleSend, input, mentions, missionArmed]
  )

  const draftUpdateKeysRef = useRef(new Set<string>())
  const showOnboardingIntro = isOnboarding && isEmptySession && Boolean(onboardingIntro)
  const onboardingGuideMessage = useMemo<ChatMessage>(() => {
    const answer = buildOnboardingGuideAnswer(onboardingIntro ?? '', fixedSessionId)
    return {
      id: -1,
      role: 'strategist',
      answerItemId: answer.document.document_id,
      answerRevealOrigin: 'immediate',
      content: answer.document.plain_text,
      document: answer.document,
      attribution: answer.attribution,
      timestamp: 'onboarding-guide',
      streamComplete: true,
    }
  }, [fixedSessionId, onboardingIntro])

  useEffect(() => {
    if (!isOnboarding || !onOnboardingDraftUpdated) return
    for (const message of chatHistory) {
      const notifyDraftUpdate = (callId: unknown, tool: string) => {
        if (!tool.startsWith('onboarding_') || !tool.endsWith('_draft_update')) return
        const key = `${message.id}:${String(callId ?? '')}:${tool}`
        if (draftUpdateKeysRef.current.has(key)) return
        draftUpdateKeysRef.current.add(key)
        onOnboardingDraftUpdated()
      }

      for (const step of message.thinkingSteps ?? []) {
        if (step.type !== 'log') continue
        const tool = typeof step.metadata?.tool === 'string' ? step.metadata.tool : ''
        notifyDraftUpdate(step.metadata?.call_id, tool)
      }

      for (const item of message.runTimeline ?? []) {
        if (
          item.kind !== 'tool' ||
          !['success', 'completed'].includes(String(item.step.metadata?.status))
        ) {
          continue
        }
        notifyDraftUpdate(item.callId, item.toolName)
      }
    }
  }, [chatHistory, isOnboarding, onOnboardingDraftUpdated])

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

  /** Last strategist row in transcript — the Sources tab scopes to this message only. */
  const latestStrategistMessage = useMemo(() => {
    for (let i = chatHistory.length - 1; i >= 0; i--) {
      const m = chatHistory[i]
      if (m.role === 'strategist') {
        return m
      }
    }
    return null
  }, [chatHistory])

  const handleTranscriptViewChange = useCallback((view: ChatTranscriptView) => {
    setTranscriptView(view)
  }, [])

  /** User prompt for the same turn as the latest strategist message (preceding user row). */
  const promptBeforeLatestStrategist = useMemo(() => {
    const strat = latestStrategistMessage
    if (!strat) {
      return ''
    }
    const idx = chatHistory.findIndex((m) => m.id === strat.id)
    if (idx <= 0) {
      return ''
    }
    for (let i = idx - 1; i >= 0; i--) {
      const m = chatHistory[i]
      if (m.role === 'user') {
        return m.content.trim()
      }
    }
    return ''
  }, [chatHistory, latestStrategistMessage])

  const latestStrategistSourceEntries = useMemo((): ChatSourceBrowseEntry[] => {
    const m = latestStrategistMessage
    if (!m) {
      return []
    }
    const map = new Map<string, ChatSourceBrowseEntry>()
    for (const source of m.attribution?.sources ?? []) {
      const rawUrl = typeof source.uri === 'string' ? source.uri.trim() : ''
      if (!rawUrl.startsWith('http://') && !rawUrl.startsWith('https://')) {
        continue
      }
      let domain = rawUrl
      try {
        domain = new URL(rawUrl).hostname.replace(/^www\./, '')
      } catch {
        /* keep raw */
      }
      map.set(rawUrl, { url: rawUrl, title: source.title ?? null, domain })
    }
    return [...map.values()]
  }, [latestStrategistMessage])

  useEffect(() => {
    setTranscriptView('answer')
  }, [sessionId])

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
    missionRunId !== null && missionRunId === activeInteractionRunId ? mission : null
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
    for (const message of chatHistory) {
      if (message.role !== 'strategist') continue
      for (const permission of message.toolPermissions ?? []) {
        if (permission.status !== 'pending') resolved.set(permission.callId, permission)
      }
    }
    return resolved
  }, [chatHistory])
  const latestComposerProposal = useMemo(() => {
    for (let messageIndex = chatHistory.length - 1; messageIndex >= 0; messageIndex -= 1) {
      const message = chatHistory[messageIndex]
      if (!message || message.role !== 'strategist') continue
      const groups = mergeProposalGroupsForDisplay(
        message.runTimeline ?? [],
        message.proposalGroups ?? []
      )
      for (let groupIndex = groups.length - 1; groupIndex >= 0; groupIndex -= 1) {
        const proposalGroup = groups[groupIndex]
        if (
          proposalGroup?.kind === 'transaction_batch' ||
          proposalGroup?.kind === 'create_installment' ||
          proposalGroup?.kind === 'credit_card_payment' ||
          proposalGroup?.kind === 'account_reconciliation' ||
          proposalGroup?.kind === 'goal_definition' ||
          proposalGroup?.kind === 'goal_lifecycle' ||
          proposalGroup?.kind === 'goal_funding_binding' ||
          proposalGroup?.kind === 'goal_funds' ||
          proposalGroup?.kind === 'goal_archive'
        ) {
          return { message, proposalGroup }
        }
      }
    }
    return null
  }, [chatHistory])
  const hasPendingQuestion = pendingQuestion !== null
  const agentActivityState = useMemo<AgentActivityState | null>(() => {
    if (
      !isProcessing ||
      pendingQuestion ||
      pendingToolPermission ||
      latestComposerProposal ||
      toolPermissionOutcome ||
      isAgentActivityResumeDelayed
    ) {
      return null
    }

    const activeMessage = [...chatHistory]
      .reverse()
      .find((message) => message.role === 'strategist' && message.streamComplete === false)
    const timeline = activeMessage?.runTimeline ?? []

    if (timeline.some((item) => item.kind === 'tool' && !isToolTimelineItemTerminal(item))) {
      return 'solving'
    }
    if (timeline.some((item) => item.kind === 'thinking' && item.completedAtMs === null)) {
      return 'thinking'
    }
    if (
      timeline.length === 0 &&
      (activeMessage?.reasoningText?.trim() ||
        activeMessage?.thinkingSteps?.some((step) => step.type === 'reasoning_delta'))
    ) {
      return 'thinking'
    }
    return 'searching'
  }, [
    chatHistory,
    isProcessing,
    latestComposerProposal,
    pendingQuestion,
    pendingToolPermission,
    isAgentActivityResumeDelayed,
    toolPermissionOutcome,
  ])

  useEffect(() => {
    awaitingToolPermissionResolutionRef.current = null
    setToolPermissionOutcome(null)
    setIsAgentActivityResumeDelayed(false)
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
      setIsAgentActivityResumeDelayed(true)
    }, VESTRY_DECISION_VISIBLE_MS)

    return () => window.clearTimeout(timeoutId)
  }, [toolPermissionOutcome])

  useEffect(() => {
    if (!isAgentActivityResumeDelayed) return
    const timeoutId = window.setTimeout(
      () => setIsAgentActivityResumeDelayed(false),
      prefersReducedMotion ? 180 : 280
    )
    return () => window.clearTimeout(timeoutId)
  }, [isAgentActivityResumeDelayed, prefersReducedMotion])

  useEffect(() => {
    if (hasPendingQuestion) {
      setTranscriptView('answer')
    }
  }, [hasPendingQuestion])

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
      try {
        await handleAskUserQuestionSubmit(messageId, permission, answers)
      } catch (error) {
        toast.error(
          action === 'skip' ? 'Could not skip these questions' : 'Could not submit answers',
          {
            description: interactionFailureDescription(error),
          }
        )
      }
    },
    [handleAskUserQuestionSubmit]
  )

  const submitToolPermissionDecision = useCallback(
    async (messageId: number, permission: ToolPermissionState, approved: boolean) => {
      try {
        await handleToolPermissionDecision(messageId, permission, approved)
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
    if (isOnboarding) {
      setChatSessionApi(null)
      return
    }
    setChatSessionApi({
      sessionId,
      sessionRefreshTrigger,
      onSessionDeleted: handleSessionDeleted,
    })
    return () => setChatSessionApi(null)
  }, [sessionId, sessionRefreshTrigger, handleSessionDeleted, isOnboarding, setChatSessionApi])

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
              className="mb-2 rounded-[12px] border border-red-100 bg-red-50 px-3 py-2 text-[11px] text-red-700"
            >
              {csvImportError}
            </p>
          ) : null}
          {composerAccessory ? (
            <div data-testid="composer-accessory" className="mb-2 flex w-full justify-center">
              {composerAccessory}
            </div>
          ) : null}
          {pendingQuestion ? (
            <div
              data-testid="pending-question-dock"
              className={cn(
                'mx-auto max-h-[min(34rem,calc(100vh-12rem))] w-full overflow-y-auto',
                showFinancialMissionStep ? 'mb-14' : 'mb-2',
                isOnboarding ? 'max-w-[30rem]' : 'max-w-[700px]'
              )}
            >
              <AskQuestionCard
                permission={pendingQuestion.permission}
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
                    onDecision={async (_callId, approved) => {
                      await submitToolPermissionDecision(
                        pendingToolPermission.message.id,
                        pendingToolPermission.permission,
                        approved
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
                exit={prefersReducedMotion ? { opacity: 0, scale: 1 } : { opacity: 0, scale: 0.98 }}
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
          <AnimatePresence>
            {latestComposerProposal ? (
              <motion.div
                key={latestComposerProposal.proposalGroup.group_id}
                initial={{ opacity: 0, scale: prefersReducedMotion ? 1 : 0.98 }}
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
                data-testid="proposal-decision-dock"
                className="mx-auto mb-2 w-full max-w-[700px]"
              >
                <ToolPermissionCard
                  proposalGroup={latestComposerProposal.proposalGroup}
                  messageId={latestComposerProposal.message.id}
                  canAct={latestComposerProposal.message.streamComplete !== false}
                  decisionOnly
                  onApproveProposalGroup={handleApproveProposalGroup}
                  onApproveProposalGroupItem={handleApproveProposalGroupItem}
                  onRejectProposalGroup={handleRejectProposalGroup}
                  onRejectProposalGroupItem={handleRejectProposalGroupItem}
                  onEditProposalGroupItem={handleEditProposalGroupItem}
                />
              </motion.div>
            ) : null}
          </AnimatePresence>
          <ChatInput
            input={input}
            setInput={setInput}
            mentions={mentions}
            setMentions={setMentions}
            isProcessing={isProcessing}
            handleSend={handleComposerSend}
            onStopGeneration={abortActiveStream}
            turnQueue={turnQueueSnapshot}
            onSteerQueuedTurn={handleSteerQueuedTurn}
            onRetryQueuedTurn={handleRetryQueuedTurn}
            onResumeQueuedTurns={handleResumeQueuedTurns}
            onReorderQueuedTurns={handleReorderQueuedTurns}
            onDeleteQueuedTurn={handleDeleteQueuedTurn}
            onEditQueuedTurn={handleEditQueuedTurn}
            onOpenQueuedTurnInSideChat={handleOpenQueuedTurnInSideChat}
            onQueueingPreferenceChange={handleQueueingPreferenceChange}
            isEditingMessage={isEditingMessage}
            onCancelEdit={handleCancelMessageEdit}
            focusKey={composerFocusKey}
            model={modelPreference}
            onModelChange={setModelPreference}
            focusMode={isOnboarding}
            missionArmed={missionArmed || Boolean(appliedSuggestedTask)}
            onMissionArmedChange={(armed) => {
              setMissionArmed(armed)
              if (!armed) setAppliedSuggestedTask(null)
            }}
            dropUp
            composerPlaceholderVariant={composerPlaceholderVariant}
            composerPlaceholder={composerPlaceholder}
            agentActivityState={agentActivityState}
            financialMission={activeTurnMission}
            contextWindowUsage={contextWindowUsage}
          />
        </div>
      ) : null}
    </div>
  )

  return (
    <div
      data-testid="chat-page-surface"
      data-chat-page-mode={mode}
      className={cn(
        'vestry-compact-typography vestry-chat-typography vestry-text-primary flex h-full min-h-0 flex-1 flex-col overflow-hidden [font-family:var(--font-family-sans)] selection:bg-zinc-900 selection:text-white',
        isOnboarding ? 'relative z-10 bg-transparent' : 'bg-white'
      )}
    >
      <div className="flex min-h-0 flex-1 flex-col">
        <main
          data-testid="chat-main-surface"
          className={cn(
            'relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden',
            isOnboarding ? 'bg-transparent' : 'bg-white'
          )}
        >
          {isEmptySession && !isOnboarding ? (
            /* EMPTY SESSION: greeting → centered composer → suggestion pills below. */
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
                  <motion.span
                    className="inline-flex size-14 shrink-0 cursor-pointer items-center justify-center"
                    whileHover={{ y: -2, scale: 1.08, rotate: -3 }}
                    whileTap={{ scale: 0.96, rotate: 0 }}
                    transition={{ type: 'spring', stiffness: 420, damping: 18, mass: 0.7 }}
                    data-testid="new-chat-logo"
                  >
                    <VestryLogo variant="muted" className="size-full" />
                  </motion.span>
                  <h1 className="vestry-type-display vestry-text-primary mb-0 mt-7 text-center [font-family:var(--font-family-sans)]">
                    {emptyStateGreeting}
                  </h1>

                  {/* Shared LayoutGroup: pill width morph + composer height grow share timing. */}
                  <LayoutGroup id="chat-empty-suggestion-pills">
                    <div className="relative z-[1] mt-8 w-full max-w-[760px]">
                      {renderComposerStack({ composerPlaceholderVariant: 'welcome' })}
                    </div>

                    {!hasPendingQuestion ? (
                      <div className="mx-auto mt-6 w-full">
                        <div className="flex w-full flex-wrap items-center justify-center gap-2">
                          {suggestedTasks.map((task, index) => {
                            const isApplied = appliedSuggestedTask?.id === task.id
                            return (
                              <motion.div
                                key={task.id}
                                layout={!prefersReducedMotion}
                                transition={{
                                  layout: {
                                    duration: prefersReducedMotion ? 0 : 0.2,
                                    ease: [0.23, 1, 0.32, 1],
                                  },
                                }}
                                className={cn(
                                  'group inline-flex h-8 shrink-0 items-center rounded-full bg-[rgba(255,255,255,0.6)] shadow-[0_1px_2px_rgba(0,0,0,0.024),0_0_0_1px_rgba(0,0,0,0.036)] transition-[background-color,box-shadow] duration-150 ease-out hover:bg-white',
                                  isApplied &&
                                    'bg-white shadow-[0_1px_2px_rgba(0,0,0,0.035),0_0_0_1px_rgba(0,0,0,0.06)]'
                                )}
                              >
                                <button
                                  type="button"
                                  aria-pressed={isApplied}
                                  className={cn(
                                    'inline-flex h-8 shrink-0 items-center gap-2 rounded-full pl-3.5 text-left transition-[padding,transform] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] active:scale-[0.96] motion-reduce:transition-none motion-reduce:active:scale-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-4',
                                    isApplied ? 'pr-1' : 'pr-3.5'
                                  )}
                                  onClick={() => {
                                    if (isApplied) dismissAppliedSuggestion()
                                    else applySuggestedTask(task)
                                  }}
                                >
                                  <HugeiconsIcon
                                    icon={getSuggestedTaskIcon(task.id, task.title)}
                                    size={14}
                                    strokeWidth={1.7}
                                    className={cn(
                                      'shrink-0',
                                      SUGGESTION_ACCENT_CLASSES[
                                        index % SUGGESTION_ACCENT_CLASSES.length
                                      ]
                                    )}
                                    aria-hidden
                                  />
                                  <span className="whitespace-nowrap text-[13px]/[16px] font-medium tracking-[-0.01em] text-zinc-900">
                                    {task.title}
                                  </span>
                                </button>
                                <div
                                  className={cn(
                                    'grid transition-[grid-template-columns] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none',
                                    isApplied ? 'grid-cols-[1fr]' : 'grid-cols-[0fr]'
                                  )}
                                >
                                  <div className="min-w-0 overflow-hidden">
                                    <button
                                      type="button"
                                      tabIndex={isApplied ? 0 : -1}
                                      disabled={!isApplied}
                                      aria-hidden={!isApplied}
                                      className={cn(
                                        'mr-1.5 flex size-5 shrink-0 items-center justify-center rounded-full text-zinc-400 transition-[opacity,background-color,color] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] hover:bg-zinc-200/80 hover:text-zinc-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 motion-reduce:transition-none',
                                        isApplied ? 'opacity-100' : 'pointer-events-none opacity-0'
                                      )}
                                      aria-label={`Clear suggestion ${task.title}`}
                                      onClick={dismissAppliedSuggestion}
                                    >
                                      <HugeiconsIcon
                                        icon={Cancel01Icon}
                                        size={12}
                                        strokeWidth={1.8}
                                        aria-hidden
                                      />
                                    </button>
                                  </div>
                                </div>
                              </motion.div>
                            )
                          })}
                        </div>
                        <button
                          type="button"
                          className="mx-auto mt-4 flex items-center gap-1.5 rounded-full px-3 py-2 text-[12px] font-normal tracking-normal text-zinc-500 transition-colors hover:text-zinc-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-4"
                          onClick={showNextSuggestedGroup}
                        >
                          <HugeiconsIcon
                            icon={ShuffleIcon}
                            size={14}
                            strokeWidth={1.7}
                            aria-hidden
                          />
                          <span>Shuffle</span>
                        </button>
                      </div>
                    ) : null}
                  </LayoutGroup>
                </div>
              </motion.div>
            </div>
          ) : (
            /* ACTIVE SESSION */
            <>
              <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
                <div className="relative min-h-0 flex-1 min-w-0">
                  {!isOnboarding ? (
                    <div className="absolute top-3 right-3 z-[55]">
                      <ChatTranscriptViewMenu
                        value={transcriptView}
                        onChange={handleTranscriptViewChange}
                      />
                    </div>
                  ) : null}

                  {/* Top GradualBlur overlays the scroll parent only */}
                  <GradualBlur
                    position="top"
                    height="4rem"
                    exponential={true}
                    strength={0}
                    divCount={4}
                    opacity={0.8}
                    zIndex={10}
                    className="pointer-events-none"
                  />

                  {/* Answer and Sources keep independent scroll positions. Facts opens on the right. */}
                  <div
                    ref={scrollContainerRef}
                    onScroll={handleScroll}
                    onWheel={handleTranscriptScrollIntent}
                    onTouchMove={handleTranscriptScrollIntent}
                    onPointerDown={handleTranscriptScrollIntent}
                    data-chat-scroll-container
                    className={cn(
                      'absolute inset-0 overflow-y-auto scrollbar-hide [overflow-anchor:none]',
                      transcriptView !== 'sources' ? 'z-[1]' : 'pointer-events-none invisible z-0'
                    )}
                  >
                    <ChatScrollLayoutProvider coordinator={scrollLayoutCoordinator}>
                      <div
                        ref={scrollViewportContentRef}
                        className={cn(
                          'px-8 pt-12 md:px-16',
                          showOnboardingIntro && 'flex min-h-full items-center pt-0'
                        )}
                      >
                        <div
                          ref={scrollContentRef}
                          className={cn(
                            'mx-auto w-full',
                            showOnboardingIntro
                              ? 'flex max-w-5xl items-center justify-center'
                              : 'max-w-3xl'
                          )}
                          style={{
                            paddingBottom: `calc(${composerReservePx}px + env(safe-area-inset-bottom))`,
                          }}
                        >
                          {showOnboardingIntro ? (
                            <motion.section
                              data-testid="onboarding-intro"
                              aria-label="onboarding introduction"
                              initial={{ opacity: 0, y: 10 }}
                              animate={{ opacity: 1, y: 0 }}
                              transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
                              className="w-full max-w-3xl text-left"
                            >
                              <StructuredStrategistRow
                                msg={onboardingGuideMessage}
                                onToolPermissionDecision={handleToolPermissionDecision}
                                showLogo={false}
                              />
                            </motion.section>
                          ) : (
                            <div>
                              {chatHistory.map((msg, index) => (
                                <div
                                  key={msg.id}
                                  data-chat-message-role={msg.role}
                                  className={cn(
                                    index > 0 &&
                                      (msg.role === 'strategist' &&
                                      chatHistory[index - 1]?.role === 'user'
                                        ? 'mt-8 md:mt-10'
                                        : 'mt-16 md:mt-24')
                                  )}
                                >
                                  <div
                                    ref={
                                      index === latestTurnAnchorIndex
                                        ? handleActiveMessageRef
                                        : undefined
                                    }
                                  >
                                    {msg.role === 'strategist' ? (
                                      <StructuredStrategistRow
                                        msg={msg}
                                        dockedToolPermissionCallId={
                                          pendingQuestion?.permission.callId ??
                                          pendingToolPermission?.permission.callId
                                        }
                                        dockedProposalGroupId={
                                          latestComposerProposal?.proposalGroup.group_id
                                        }
                                        onApproveProposalGroup={handleApproveProposalGroup}
                                        onApproveProposalGroupItem={handleApproveProposalGroupItem}
                                        onRejectProposalGroup={handleRejectProposalGroup}
                                        onRejectProposalGroupItem={handleRejectProposalGroupItem}
                                        onEditProposalGroupItem={handleEditProposalGroupItem}
                                        onFeedback={handleMessageFeedback}
                                        onToolPermissionDecision={handleToolPermissionDecision}
                                        onRegenerate={isOnboarding ? undefined : handleRegenerate}
                                        showLogo={false}
                                      />
                                    ) : (
                                      <TranscriptRow
                                        msg={msg}
                                        onEditMessage={isOnboarding ? undefined : handleEditMessage}
                                      />
                                    )}
                                  </div>
                                </div>
                              ))}
                            </div>
                          )}
                          <div ref={messagesEndRef} />
                        </div>
                        <div ref={tailSpacerRef} aria-hidden />
                      </div>
                    </ChatScrollLayoutProvider>
                  </div>

                  <div
                    hidden={isOnboarding}
                    className={cn(
                      'absolute inset-0 overflow-y-auto scrollbar-hide',
                      transcriptView === 'sources' ? 'z-[1]' : 'pointer-events-none invisible z-0'
                    )}
                  >
                    <div className="px-8 pt-12 pb-12 md:px-16">
                      <div className="mx-auto w-full max-w-3xl">
                        <ChatSourcesBrowsePanel
                          entries={latestStrategistSourceEntries}
                          turnUserPrompt={promptBeforeLatestStrategist}
                        />
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              {transcriptView !== 'sources' && (
                <div className="pointer-events-none absolute bottom-0 left-0 right-0 z-[50] isolate flex flex-col items-center px-8 md:px-16 pb-4 pt-20">
                  {!isOnboarding ? (
                    <div
                      data-testid="chat-composer-background"
                      className="pointer-events-none absolute inset-0 z-0 bg-gradient-to-t from-white via-white/95 to-transparent"
                      aria-hidden
                    />
                  ) : null}
                  {renderComposerStack({
                    reserveRef: handleComposerReserveRef,
                    showInput: true,
                  })}
                </div>
              )}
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
  )
}
