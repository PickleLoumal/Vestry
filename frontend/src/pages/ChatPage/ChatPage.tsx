import { VestryLogo } from '@/components/brand/VestryLogo'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import {
  APP_SIDEBAR_RESIZE_END_EVENT,
  isAppSidebarResizing,
} from '@/components/layout/appSidebarResizeLifecycle'
import GradualBlur from '@/components/ui/GradualBlur'
import { ReferenceList } from '@/components/widgets'
import {
  CsvImportCard,
  type CsvImportSession,
  CsvImportWorkspace,
  approveCsvImport,
  getCsvImport,
  retryCsvImport,
  uploadCsvImport,
} from '@/features/csv-import'
import { cn } from '@/lib/utils'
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
import {
  type ReactNode,
  type UIEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { useOutletContext } from 'react-router-dom'
import { ASK_USER_QUESTION_TOOL_NAME, AskQuestionCard } from './AskQuestionCard'
import { ChatInput } from './ChatInput'
import { type ChatSourceBrowseEntry, ChatSourcesBrowsePanel } from './ChatSourcesBrowsePanel'
import { type ChatTranscriptView, ChatTranscriptViewMenu } from './ChatTranscriptViewMenu'
import { StructuredStrategistRow } from './StructuredStrategistRow'
import { TranscriptRow } from './TranscriptRow'
import {
  deriveSourceUrlsFromFacts,
  getStorageItem,
  resolveTimelineToolPermission,
  setStorageItem,
} from './chatStreamUtils'
import { pickRandomSuggestedTasks, type SuggestedTask } from './suggestedTasks'
import type { ChatMessage } from './types'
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
  const [transcriptView, setTranscriptView] = useState<ChatTranscriptView>('answer')
  const [factsMessageId, setFactsMessageId] = useState<number | null>(null)
  const [composerReservePx, setComposerReservePx] = useState(160)
  const [csvImportSession, setCsvImportSession] = useState<CsvImportSession | null>(null)
  const [csvWorkspaceOpen, setCsvWorkspaceOpen] = useState(false)
  const [csvActionPending, setCsvActionPending] = useState(false)
  const [csvImportError, setCsvImportError] = useState<string | null>(null)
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

  const handleCsvFiles = useCallback(
    async (files: FileList) => {
      const file = files[0] ?? files.item?.(0)
      if (!file || csvActionPending) return
      if (!file.name.toLocaleLowerCase().endsWith('.csv') && file.type !== 'text/csv') {
        setCsvImportError('Choose a transaction CSV file.')
        return
      }
      setCsvActionPending(true)
      setCsvImportError(null)
      try {
        const next = await uploadCsvImport(file)
        rememberCsvImportSession(next)
      } catch (error: unknown) {
        setCsvImportError(error instanceof Error ? error.message : 'Unable to upload this CSV')
      } finally {
        setCsvActionPending(false)
      }
    },
    [csvActionPending, rememberCsvImportSession]
  )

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
    isProcessing,
    isSessionHistoryLoading,
    isEmptySession,
    isEditingMessage,
    composerFocusKey,
    abortActiveStream,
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
  } = useChatPageController({ fixedSessionId, onSessionSettled })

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

  const draftUpdateKeysRef = useRef(new Set<string>())
  const showOnboardingIntro = isOnboarding && isEmptySession && Boolean(onboardingIntro)
  const onboardingGuideMessage = useMemo<ChatMessage>(
    () => ({
      id: -1,
      role: 'strategist',
      content: onboardingIntro ?? '',
      timestamp: 'onboarding-guide',
      sseComplete: true,
    }),
    [onboardingIntro]
  )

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
        if (item.kind !== 'tool' || item.step.metadata?.status !== 'success') continue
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

  const handleComposerReserveRef = useCallback((node: HTMLDivElement | null) => {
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
      const nextReserve = Math.max(104, Math.ceil(node.getBoundingClientRect().height + 32))
      setComposerReservePx((current) => (current === nextReserve ? current : nextReserve))
    }

    updateReserve()
    const observer = new ResizeObserver(updateReserve)
    observer.observe(node)
    composerReserveObserverRef.current = observer
  }, [])

  useEffect(() => {
    const reconcileComposerReserve = () => {
      const node = composerReserveNodeRef.current
      if (!node || !composerReservePendingRef.current) return
      composerReservePendingRef.current = false
      const nextReserve = Math.max(104, Math.ceil(node.getBoundingClientRect().height + 32))
      setComposerReservePx((current) => (current === nextReserve ? current : nextReserve))
    }
    window.addEventListener(APP_SIDEBAR_RESIZE_END_EVENT, reconcileComposerReserve)
    return () => window.removeEventListener(APP_SIDEBAR_RESIZE_END_EVENT, reconcileComposerReserve)
  }, [])

  useEffect(
    () => () => {
      composerReserveObserverRef.current?.disconnect()
      composerReserveObserverRef.current = null
    },
    []
  )

  /** Last strategist row in transcript — Facts / Sources tabs scope to this message only. */
  const latestStrategistMessage = useMemo(() => {
    for (let i = chatHistory.length - 1; i >= 0; i--) {
      const m = chatHistory[i]
      if (m.role === 'strategist') {
        return m
      }
    }
    return null
  }, [chatHistory])

  const factsStrategistMessage = useMemo(
    () =>
      chatHistory.find(
        (message) => message.role === 'strategist' && message.id === factsMessageId
      ) ?? latestStrategistMessage,
    [chatHistory, factsMessageId, latestStrategistMessage]
  )

  const handleTranscriptViewChange = useCallback(
    (view: ChatTranscriptView) => {
      if (view === 'facts') {
        setFactsMessageId(latestStrategistMessage?.id ?? null)
      }
      setTranscriptView(view)
    },
    [latestStrategistMessage]
  )

  const handleFactNavigation = useCallback(
    (messageId: number, factId: string) => {
      handleFactSelect(messageId, factId)
      if (isOnboarding) return
      setFactsMessageId(messageId)
      setTranscriptView('facts')
    },
    [handleFactSelect, isOnboarding]
  )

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
    for (const s of m.sources ?? []) {
      const rawUrl = typeof s.url === 'string' ? s.url.trim() : ''
      if (!rawUrl.startsWith('http://') && !rawUrl.startsWith('https://')) {
        continue
      }
      let domain = rawUrl
      try {
        domain = new URL(rawUrl).hostname.replace(/^www\./, '')
      } catch {
        /* keep raw */
      }
      map.set(rawUrl, { url: rawUrl, title: s.title ?? null, domain })
    }
    const urls = deriveSourceUrlsFromFacts(m.facts, m.sourceUrls, m.sources)
    for (const url of urls) {
      if (map.has(url)) {
        continue
      }
      let domain = url
      try {
        domain = new URL(url).hostname.replace(/^www\./, '')
      } catch {
        /* keep raw */
      }
      map.set(url, { url, title: null, domain })
    }
    return [...map.values()]
  }, [latestStrategistMessage])

  useEffect(() => {
    setTranscriptView('answer')
    setFactsMessageId(null)
  }, [sessionId])

  const pendingQuestion = useMemo(() => {
    for (let messageIndex = chatHistory.length - 1; messageIndex >= 0; messageIndex -= 1) {
      const message = chatHistory[messageIndex]
      if (!message || message.role !== 'strategist') continue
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
  const hasPendingQuestion = pendingQuestion !== null

  useEffect(() => {
    if (hasPendingQuestion) {
      setTranscriptView('answer')
    }
  }, [hasPendingQuestion])

  useEffect(() => {
    if (isSessionHistoryLoading) return
    onInteractionStateChange?.({ isProcessing, hasPendingQuestion })
  }, [hasPendingQuestion, isProcessing, isSessionHistoryLoading, onInteractionStateChange])

  /** Ignore wheel/touch/pointer inside the work panel so collapsing it cannot trigger a second scroll jump. */
  const guardedTranscriptScrollIntent = useCallback(
    (event: UIEvent) => {
      const t = event.target
      if (t instanceof Element && t.closest('[data-thinking-panel]')) {
        return
      }
      handleUserScrollIntent()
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
      onSessionSelect: handleSessionSelect,
      onNewSession: handleNewSession,
      onSessionDeleted: handleSessionDeleted,
    })
    return () => setChatSessionApi(null)
  }, [
    sessionId,
    sessionRefreshTrigger,
    handleSessionSelect,
    handleNewSession,
    handleSessionDeleted,
    isOnboarding,
    setChatSessionApi,
  ])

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
                isOnboarding ? 'max-w-[30rem]' : 'max-w-[700px]'
              )}
            >
              <AskQuestionCard
                permission={pendingQuestion.permission}
                className="w-full"
                facts={pendingQuestion.message.facts}
                verifiedClaims={pendingQuestion.message.verifiedClaims}
                selectedFactId={pendingQuestion.message.selectedFactId ?? null}
                onFactSelect={(factId) => handleFactNavigation(pendingQuestion.message.id, factId)}
                onSubmit={(answers) =>
                  handleAskUserQuestionSubmit(
                    pendingQuestion.message.id,
                    pendingQuestion.permission,
                    answers
                  )
                }
                onSkip={(answers) =>
                  handleAskUserQuestionSubmit(
                    pendingQuestion.message.id,
                    pendingQuestion.permission,
                    answers
                  )
                }
              />
            </div>
          ) : null}
          <ChatInput
            input={input}
            setInput={setInput}
            mentions={mentions}
            setMentions={setMentions}
            isProcessing={isProcessing}
            handleSend={handleSend}
            onStopGeneration={abortActiveStream}
            isEditingMessage={isEditingMessage}
            onCancelEdit={handleCancelMessageEdit}
            focusKey={composerFocusKey}
            model={modelPreference}
            onModelChange={setModelPreference}
            focusMode={isOnboarding}
            onAddFiles={handleCsvFiles}
            dropUp
            composerPlaceholderVariant={composerPlaceholderVariant}
            composerPlaceholder={composerPlaceholder}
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
        'flex h-full min-h-0 flex-1 flex-col overflow-hidden text-[15px] font-normal tracking-[-0.01em] text-zinc-900 [font-family:var(--font-family-sans)] selection:bg-zinc-900 selection:text-white',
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
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.6, ease: [0.23, 1, 0.32, 1] }}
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
                  <h1 className="mb-0 mt-7 text-center text-[20px] leading-[1.15] tracking-[-0.02em] text-zinc-900 [font-family:var(--font-family-sans)] md:text-[24px]">
                    {emptyStateGreeting}
                  </h1>

                  {/* Shared LayoutGroup: pill width morph + composer height grow share timing. */}
                  <LayoutGroup id="chat-empty-suggestion-pills">
                    <div className="relative z-[1] mt-8 w-full max-w-[760px]">
                      {renderComposerStack({ composerPlaceholderVariant: 'welcome' })}
                    </div>

                    {!hasPendingQuestion ? (
                      <div className="mx-auto mt-6 w-full max-w-[760px]">
                        <div className="flex w-full flex-nowrap items-center justify-center gap-2">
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
                                  'group inline-flex h-8 items-center rounded-full bg-white shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_0_rgba(0,0,0,0.04)] transition-[background-color,box-shadow] duration-150 ease-out hover:bg-zinc-100 hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.08),0_2px_4px_0_rgba(0,0,0,0.06)]',
                                  isApplied
                                    ? 'min-w-0 shrink-0 grow-0 bg-zinc-100 shadow-[0_0_0_1px_rgba(0,0,0,0.1),0_1px_2px_-1px_rgba(0,0,0,0.08)]'
                                    : 'min-w-0 max-w-full shrink'
                                )}
                              >
                                <button
                                  type="button"
                                  aria-pressed={isApplied}
                                  className={cn(
                                    'inline-flex h-8 items-center gap-2 rounded-full pl-3.5 text-left transition-[padding,transform] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] active:scale-[0.96] motion-reduce:transition-none motion-reduce:active:scale-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-4',
                                    isApplied ? 'min-w-max shrink-0 pr-1' : 'min-w-0 pr-3.5'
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
                                  <span
                                    className={cn(
                                      'text-[13px]/[16px] font-medium tracking-[-0.01em] text-zinc-900',
                                      isApplied
                                        ? 'whitespace-nowrap'
                                        : 'min-w-0 truncate'
                                    )}
                                  >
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
                                        isApplied
                                          ? 'opacity-100'
                                          : 'pointer-events-none opacity-0'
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
                    onWheel={guardedTranscriptScrollIntent}
                    onTouchMove={guardedTranscriptScrollIntent}
                    onPointerDown={guardedTranscriptScrollIntent}
                    data-chat-scroll-container
                    className={cn(
                      'absolute inset-0 overflow-y-auto scrollbar-hide',
                      transcriptView !== 'sources' ? 'z-[1]' : 'pointer-events-none invisible z-0'
                    )}
                  >
                    <div
                      ref={scrollContentRef}
                      className={cn(
                        'px-8 pt-12 md:px-16',
                        showOnboardingIntro && 'flex min-h-full items-center pt-0'
                      )}
                      style={{
                        paddingBottom: `calc(${composerReservePx}px + env(safe-area-inset-bottom))`,
                      }}
                    >
                      <div
                        className={cn(
                          'mx-auto w-full',
                          showOnboardingIntro
                            ? 'flex max-w-5xl items-center justify-center'
                            : 'max-w-3xl'
                        )}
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
                              onFactSelect={handleFactNavigation}
                              onToolPermissionDecision={handleToolPermissionDecision}
                              showLogo={false}
                            />
                          </motion.section>
                        ) : (
                          <div>
                            <AnimatePresence initial={false}>
                              {chatHistory.map((msg, index) => (
                                <motion.div
                                  key={msg.id}
                                  data-chat-message-role={msg.role}
                                  initial={{ opacity: 0 }}
                                  animate={{ opacity: 1 }}
                                  transition={{
                                    duration: 0.5,
                                    ease: [0.23, 1, 0.32, 1],
                                    delay: index === chatHistory.length - 1 ? 0 : 0.1,
                                  }}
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
                                    data-chat-active-turn-anchor={
                                      index === latestTurnAnchorIndex ? true : undefined
                                    }
                                  >
                                    {msg.role === 'strategist' ? (
                                      <StructuredStrategistRow
                                        msg={msg}
                                        onFactSelect={handleFactNavigation}
                                        onApproveProposalGroup={handleApproveProposalGroup}
                                        onApproveProposalGroupItem={handleApproveProposalGroupItem}
                                        onRejectProposalGroup={handleRejectProposalGroup}
                                        onRejectProposalGroupItem={handleRejectProposalGroupItem}
                                        onEditProposalGroupItem={handleEditProposalGroupItem}
                                        onFeedback={handleMessageFeedback}
                                        onToolPermissionDecision={handleToolPermissionDecision}
                                        onRegenerate={isOnboarding ? undefined : handleRegenerate}
                                        showLogo={!isOnboarding}
                                      />
                                    ) : (
                                      <TranscriptRow
                                        msg={msg}
                                        onEditMessage={isOnboarding ? undefined : handleEditMessage}
                                      />
                                    )}
                                  </div>
                                </motion.div>
                              ))}
                            </AnimatePresence>
                          </div>
                        )}
                        <div ref={messagesEndRef} />
                        <div ref={tailSpacerRef} data-chat-tail-spacer aria-hidden />
                        <div data-chat-collapse-reserve aria-hidden />
                      </div>
                    </div>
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

                  <AnimatePresence initial={false}>
                    {!isOnboarding && transcriptView === 'facts' ? (
                      <motion.aside
                        key="facts-side-panel"
                        data-testid="facts-side-panel"
                        aria-label="Facts"
                        initial={{ clipPath: 'inset(0 0 0 100%)', opacity: 0.82 }}
                        animate={{ clipPath: 'inset(0 0 0 0%)', opacity: 1 }}
                        exit={{ clipPath: 'inset(0 0 0 100%)', opacity: 0.82 }}
                        transition={{ duration: 0.24, ease: [0.23, 1, 0.32, 1] }}
                        className="absolute inset-y-0 right-0 z-[60] w-[min(27.5rem,calc(100%-0.5rem))] overflow-hidden will-change-[clip-path,opacity]"
                      >
                        <div
                          aria-hidden
                          className="pointer-events-none absolute inset-y-0 left-0 w-6 bg-gradient-to-r from-transparent to-white"
                        />
                        <div className="absolute inset-y-0 right-0 flex w-[calc(100%-1.5rem)] flex-col bg-white">
                          <div
                            aria-hidden
                            className="pointer-events-none absolute inset-x-0 top-0 z-[5] h-10 bg-gradient-to-b from-white via-white/90 to-transparent"
                          />
                          <div
                            aria-hidden
                            className="pointer-events-none absolute inset-x-0 bottom-0 z-[5] h-12 bg-gradient-to-t from-white via-white/90 to-transparent"
                          />
                          <button
                            type="button"
                            aria-label="Close facts"
                            className="absolute top-2 right-2 z-10 flex size-7 items-center justify-center rounded-[8px] text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
                            onClick={() => setTranscriptView('answer')}
                          >
                            <HugeiconsIcon
                              icon={Cancel01Icon}
                              size={15}
                              strokeWidth={1.6}
                              aria-hidden
                            />
                          </button>
                          <div className="min-h-0 flex-1 overflow-y-auto px-5 pt-10 pb-12 scrollbar-hide">
                            {factsStrategistMessage ? (
                              factsStrategistMessage.facts?.length ||
                              factsStrategistMessage.references?.length ? (
                                <ReferenceList
                                  layout="page"
                                  defaultOpen
                                  scopeId={`facts-panel-${factsStrategistMessage.id}`}
                                  facts={factsStrategistMessage.facts ?? []}
                                  verifiedClaims={factsStrategistMessage.verifiedClaims ?? []}
                                  references={factsStrategistMessage.references ?? []}
                                  selectedFactId={factsStrategistMessage.selectedFactId ?? null}
                                  onFocusRelease={() =>
                                    handleFactSelect(factsStrategistMessage.id, null)
                                  }
                                />
                              ) : (
                                <p className="text-[13px] leading-normal text-zinc-500">
                                  No facts or references for:{' '}
                                  <span className="font-medium text-zinc-800">
                                    {promptBeforeLatestStrategist || '—'}
                                  </span>
                                </p>
                              )
                            ) : (
                              <p className="text-[13px] leading-normal text-zinc-500">
                                No assistant reply yet.
                              </p>
                            )}
                          </div>
                        </div>
                      </motion.aside>
                    ) : null}
                  </AnimatePresence>
                </div>
              </div>

              {transcriptView !== 'sources' && (
                <div className="pointer-events-none absolute bottom-0 left-0 right-0 z-[50] isolate flex flex-col items-center px-8 md:px-16 pb-4 pt-20">
                  {transcriptView !== 'sources' && !isOnboarding ? (
                    <div
                      data-testid="chat-composer-background"
                      className="pointer-events-none absolute inset-0 z-0 bg-gradient-to-t from-white via-white/95 to-transparent"
                      aria-hidden
                    />
                  ) : null}
                  {renderComposerStack({
                    reserveRef: handleComposerReserveRef,
                    showInput: transcriptView !== 'sources',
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
