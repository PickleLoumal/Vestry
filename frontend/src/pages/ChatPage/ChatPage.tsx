import { VestryLogo } from '@/components/brand/VestryLogo'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import GradualBlur from '@/components/ui/GradualBlur'
import { ReferenceList } from '@/components/widgets'
import { useUserAuth } from '@/contexts/UserAuthContext'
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
import { ArrowMoveDownRightIcon, ShuffleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, motion } from 'framer-motion'
import { type UIEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import { AskQuestionCard } from './AskQuestionCard'
import { ChatInput } from './ChatInput'
import { type ChatSourceBrowseEntry, ChatSourcesBrowsePanel } from './ChatSourcesBrowsePanel'
import { ChatTranscriptTabs, type ChatTranscriptView } from './ChatTranscriptTabs'
import { StructuredStrategistRow } from './StructuredStrategistRow'
import { TranscriptRow } from './TranscriptRow'
import { deriveSourceUrlsFromFacts, getStorageItem, setStorageItem } from './chatStreamUtils'
import { pickRandomSuggestedTasks } from './suggestedTasks'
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

function getGreeting() {
  const hour = new Date().getHours()
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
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
  onSessionSettled,
  onInteractionStateChange,
}: ChatPageProps = {}) {
  const { setChatSessionApi } = useOutletContext<AppLayoutChatOutletContext>()
  const isOnboarding = mode === 'onboarding'
  const { me } = useUserAuth()
  const [suggestedTasks, setSuggestedTasks] = useState(() =>
    pickRandomSuggestedTasks(EMPTY_STATE_SUGGESTION_COUNT)
  )
  const [transcriptView, setTranscriptView] = useState<ChatTranscriptView>('answer')
  const [composerReservePx, setComposerReservePx] = useState(160)
  const [csvImportSession, setCsvImportSession] = useState<CsvImportSession | null>(null)
  const [csvWorkspaceOpen, setCsvWorkspaceOpen] = useState(false)
  const [csvActionPending, setCsvActionPending] = useState(false)
  const [csvImportError, setCsvImportError] = useState<string | null>(null)
  const csvApprovalKeysRef = useRef<Record<string, string>>({})
  const composerReserveObserverRef = useRef<ResizeObserver | null>(null)
  const greetingName = me?.displayName?.trim() || me?.username || 'there'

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
    webSearchEnabled,
    setWebSearchEnabled,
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

    if (!node || typeof ResizeObserver === 'undefined') {
      return
    }

    const updateReserve = () => {
      const nextReserve = Math.max(104, Math.ceil(node.getBoundingClientRect().height + 32))
      setComposerReservePx((current) => (current === nextReserve ? current : nextReserve))
    }

    updateReserve()
    const observer = new ResizeObserver(updateReserve)
    observer.observe(node)
    composerReserveObserverRef.current = observer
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
  }, [sessionId])

  const pendingAskQuestions = chatHistory
    .filter((msg) => msg.role === 'strategist')
    .flatMap((msg) =>
      (msg.toolPermissions || [])
        .filter((p) => p.toolName === 'ask_user_question' && p.status === 'pending')
        .map((p) => ({
          messageId: msg.id,
          permission: p,
          toolPermissions: msg.toolPermissions || [],
          facts: msg.facts ?? [],
          verifiedClaims: msg.verifiedClaims ?? [],
          selectedFactId: msg.selectedFactId ?? null,
        }))
    )

  const hasPendingQuestion = pendingAskQuestions.length > 0

  useEffect(() => {
    if (isSessionHistoryLoading) return
    onInteractionStateChange?.({ isProcessing, hasPendingQuestion })
  }, [hasPendingQuestion, isProcessing, isSessionHistoryLoading, onInteractionStateChange])

  /** Ignore wheel/touch/pointer inside Thinking panel — bubbling was marking transcript intent and triggering resume pin after Thought collapse (second tiny scroll jump). */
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
      {pendingAskQuestions.map(
        ({ messageId, permission, toolPermissions, facts, verifiedClaims, selectedFactId }) => (
          <div
            key={permission.callId}
            className="pointer-events-auto relative z-[2] mx-auto w-full max-w-[min(45rem,96%)] shrink-0"
          >
            <AskQuestionCard
              permission={permission}
              disabled={!handleAskUserQuestionSubmit}
              className="w-full"
              facts={facts}
              verifiedClaims={verifiedClaims}
              selectedFactId={selectedFactId}
              onFactSelect={(factId) => handleFactSelect(messageId, factId)}
              onSubmit={async (answers) => {
                if (!handleAskUserQuestionSubmit) return
                const latest =
                  toolPermissions.find((candidate) => candidate.callId === permission.callId) ??
                  permission
                await handleAskUserQuestionSubmit(messageId, latest, answers)
              }}
              onCancel={async () => {
                const latest =
                  toolPermissions.find((candidate) => candidate.callId === permission.callId) ??
                  permission
                await handleToolPermissionDecision(messageId, latest, false)
              }}
            />
          </div>
        )
      )}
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
            webSearchEnabled={webSearchEnabled}
            onWebSearchEnabledChange={setWebSearchEnabled}
            focusMode={isOnboarding}
            onAddFiles={handleCsvFiles}
            dropUp
            composerPlaceholderVariant={composerPlaceholderVariant}
          />
        </div>
      ) : null}
    </div>
  )

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-white text-[16px] font-normal tracking-[-0.01em] text-zinc-900 [font-family:var(--font-family-sans)] selection:bg-zinc-900 selection:text-white">
      <div className="flex min-h-0 flex-1 flex-col">
        <main className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-white">
          {isEmptySession && !isOnboarding ? (
            /* EMPTY SESSION: a centered launchpad above the unchanged welcome composer. */
            <div className="relative flex min-h-0 flex-1 flex-col px-5 tracking-normal md:px-10">
              <motion.div
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.6, ease: [0.23, 1, 0.32, 1] }}
                className="mx-auto flex min-h-0 w-full max-w-[1120px] flex-1 flex-col"
              >
                <div className="min-h-0 flex-1 overflow-y-auto scrollbar-hide">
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
                    <h1 className="mb-0 mt-8 flex items-center justify-center gap-3 text-center text-[40px] font-normal leading-[1.1] tracking-[-0.06em] text-zinc-900 [font-family:var(--font-family-sans)] md:text-[48px]">
                      <span className="font-[200]">{getGreeting()}</span>,{' '}
                      <span className="font-[400]">{greetingName}</span>
                    </h1>

                    {pendingAskQuestions.length === 0 ? (
                      <div className="mt-11 w-full">
                        <div className="grid w-full grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                          {suggestedTasks.map((task, index) => (
                            <button
                              key={task.id}
                              type="button"
                              className="group flex min-h-[132px] flex-col justify-between rounded-2xl border border-zinc-200 bg-white px-5 py-5 text-left transition-[border-color,background-color,transform] hover:-translate-y-0.5 hover:border-zinc-300 hover:bg-zinc-50/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-4"
                              onClick={() => setInput(task.prompt)}
                            >
                              <HugeiconsIcon
                                icon={ArrowMoveDownRightIcon}
                                size={18}
                                strokeWidth={1.8}
                                className={cn(
                                  'shrink-0 transition-transform group-hover:translate-x-0.5 group-hover:translate-y-0.5',
                                  SUGGESTION_ACCENT_CLASSES[
                                    index % SUGGESTION_ACCENT_CLASSES.length
                                  ]
                                )}
                                aria-hidden
                              />
                              <span className="mt-7 line-clamp-3 text-[15px] font-medium leading-5 tracking-[-0.015em] text-zinc-900 [text-wrap:pretty]">
                                {task.title}
                              </span>
                            </button>
                          ))}
                        </div>
                        <button
                          type="button"
                          className="mx-auto mt-5 flex items-center gap-2 rounded-full px-3 py-2 text-[14px] font-medium tracking-normal text-zinc-500 transition-colors hover:text-zinc-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-4"
                          onClick={showNextSuggestedGroup}
                        >
                          <HugeiconsIcon
                            icon={ShuffleIcon}
                            size={16}
                            strokeWidth={1.7}
                            aria-hidden
                          />
                          <span>Shuffle</span>
                        </button>
                      </div>
                    ) : null}
                  </div>
                </div>

                <div className="relative z-[1] flex shrink-0 justify-center pb-6 pt-3">
                  {renderComposerStack({ composerPlaceholderVariant: 'welcome' })}
                </div>
              </motion.div>
            </div>
          ) : (
            /* ACTIVE SESSION: transcript tabs squeeze the scroll region from the top */
            <>
              <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
                {!isOnboarding ? (
                  <div className="shrink-0">
                    <ChatTranscriptTabs value={transcriptView} onChange={setTranscriptView} />
                  </div>
                ) : null}

                <div className="relative min-h-0 flex-1 min-w-0">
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

                  {/* Three stacked scroll panes — each keeps its own scrollTop when switching tabs */}
                  <div
                    ref={scrollContainerRef}
                    onScroll={handleScroll}
                    onWheel={guardedTranscriptScrollIntent}
                    onTouchMove={guardedTranscriptScrollIntent}
                    onPointerDown={guardedTranscriptScrollIntent}
                    data-chat-scroll-container
                    className={cn(
                      'absolute inset-0 overflow-y-auto scrollbar-hide',
                      transcriptView === 'answer' ? 'z-[1]' : 'pointer-events-none invisible z-0'
                    )}
                  >
                    <div
                      ref={scrollContentRef}
                      className="px-8 pt-12 md:px-16"
                      style={{
                        paddingBottom: `calc(${composerReservePx}px + env(safe-area-inset-bottom))`,
                      }}
                    >
                      <div className="mx-auto w-full max-w-3xl">
                        {isOnboarding && chatHistory.length === 0 ? (
                          <div className="mb-16 max-w-md pt-8">
                            <p className="text-[11px] font-medium tracking-[0.08em] text-zinc-400">
                              Guided setup
                            </p>
                            <h1 className="mt-2 text-[28px] font-medium leading-tight tracking-[-0.04em] text-zinc-900">
                              Start wherever feels natural
                            </h1>
                            <p className="mt-3 text-[14px] leading-6 text-zinc-500">
                              Tell Vestry what matters to you. The structured draft will update as
                              you talk.
                            </p>
                          </div>
                        ) : null}
                        <div className="space-y-16 md:space-y-24">
                          <AnimatePresence initial={false}>
                            {chatHistory.map((msg, index) => (
                              <motion.div
                                key={msg.id}
                                initial={{ opacity: 0 }}
                                animate={{ opacity: 1 }}
                                transition={{
                                  duration: 0.5,
                                  ease: [0.23, 1, 0.32, 1],
                                  delay: index === chatHistory.length - 1 ? 0 : 0.1,
                                }}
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
                                      onFactSelect={handleFactSelect}
                                      onApproveProposalGroup={handleApproveProposalGroup}
                                      onApproveProposalGroupItem={handleApproveProposalGroupItem}
                                      onRejectProposalGroup={handleRejectProposalGroup}
                                      onRejectProposalGroupItem={handleRejectProposalGroupItem}
                                      onEditProposalGroupItem={handleEditProposalGroupItem}
                                      onFeedback={handleMessageFeedback}
                                      onToolPermissionDecision={handleToolPermissionDecision}
                                      onAskUserQuestionSubmit={handleAskUserQuestionSubmit}
                                      onRegenerate={isOnboarding ? undefined : handleRegenerate}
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
                      transcriptView === 'facts' ? 'z-[1]' : 'pointer-events-none invisible z-0'
                    )}
                  >
                    <div className="px-8 pt-12 pb-12 md:px-16">
                      <div className="mx-auto w-full max-w-3xl">
                        {latestStrategistMessage ? (
                          latestStrategistMessage.facts?.length ||
                          latestStrategistMessage.references?.length ? (
                            <ReferenceList
                              layout="page"
                              defaultOpen
                              scopeId={`transcript-tab-${latestStrategistMessage.id}`}
                              facts={latestStrategistMessage.facts ?? []}
                              verifiedClaims={latestStrategistMessage.verifiedClaims ?? []}
                              references={latestStrategistMessage.references ?? []}
                              selectedFactId={latestStrategistMessage.selectedFactId ?? null}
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

              {(transcriptView === 'answer' || pendingAskQuestions.length > 0) && (
                <div className="pointer-events-none absolute bottom-0 left-0 right-0 z-[50] isolate flex flex-col items-center px-8 md:px-16 pb-4 pt-20">
                  {transcriptView === 'answer' ? (
                    <div
                      className="pointer-events-none absolute inset-0 z-0 bg-gradient-to-t from-white via-white/95 to-transparent"
                      aria-hidden
                    />
                  ) : null}
                  {renderComposerStack({
                    reserveRef: handleComposerReserveRef,
                    showInput: transcriptView === 'answer',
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
