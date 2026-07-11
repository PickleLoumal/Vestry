import { VestryLogo } from '@/components/brand/VestryLogo'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import GradualBlur from '@/components/ui/GradualBlur'
import { ReferenceList } from '@/components/widgets'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { cn } from '@/lib/utils'
import { ArrowMoveDownRightIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { format } from 'date-fns'
import { AnimatePresence, motion } from 'framer-motion'
import { Shuffle } from 'lucide-react'
import {
  type CSSProperties,
  type UIEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { useOutletContext } from 'react-router-dom'
import { AskQuestionCard } from './AskQuestionCard'
import { ChatInput } from './ChatInput'
import { type ChatSourceBrowseEntry, ChatSourcesBrowsePanel } from './ChatSourcesBrowsePanel'
import { ChatTranscriptTabs, type ChatTranscriptView } from './ChatTranscriptTabs'
import { StructuredStrategistRow } from './StructuredStrategistRow'
import { TranscriptRow } from './TranscriptRow'
import { deriveSourceUrlsFromFacts } from './chatStreamUtils'
import { pickRandomSuggestedTasks } from './suggestedTasks'
import { useChatPageController } from './useChatPageController'

const EMPTY_STATE_SUGGESTION_COUNT = 3
/** Lift empty-state anchor to optically center against AppLayout top chrome (date strip). */
const EMPTY_STATE_CENTER_LIFT_PX = 64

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
  const [emptyComposerHeightPx, setEmptyComposerHeightPx] = useState(92)
  const composerReserveObserverRef = useRef<ResizeObserver | null>(null)
  const emptyComposerObserverRef = useRef<ResizeObserver | null>(null)
  const greetingName = me?.displayName?.trim() || me?.username || 'there'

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

  const handleEmptyComposerRef = useCallback((node: HTMLDivElement | null) => {
    emptyComposerObserverRef.current?.disconnect()
    emptyComposerObserverRef.current = null

    if (!node || typeof ResizeObserver === 'undefined') {
      return
    }

    const updateHeight = () => {
      const nextHeight = Math.max(92, Math.ceil(node.getBoundingClientRect().height))
      setEmptyComposerHeightPx((current) => (current === nextHeight ? current : nextHeight))
    }

    updateHeight()
    const observer = new ResizeObserver(updateHeight)
    observer.observe(node)
    emptyComposerObserverRef.current = observer
  }, [])

  useEffect(
    () => () => {
      composerReserveObserverRef.current?.disconnect()
      composerReserveObserverRef.current = null
      emptyComposerObserverRef.current?.disconnect()
      emptyComposerObserverRef.current = null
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

  const emptyComposerHalfHeightPx = Math.ceil(emptyComposerHeightPx / 2)
  const emptyStateAnchorStyle = {
    '--empty-center-lift': `${EMPTY_STATE_CENTER_LIFT_PX}px`,
  } as CSSProperties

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
            /* EMPTY SESSION: composer center is the anchor; greeting above, suggestions below. */
            <div className="relative flex min-h-0 flex-1 flex-col px-8 tracking-normal md:px-16">
              <motion.div
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.6, ease: [0.23, 1, 0.32, 1] }}
                style={emptyStateAnchorStyle}
                className="relative mx-auto min-h-0 w-full max-w-3xl flex-1"
              >
                <div
                  className="absolute inset-x-0"
                  style={{
                    bottom: `calc(50% + var(--empty-center-lift) + ${emptyComposerHalfHeightPx + 28}px)`,
                  }}
                >
                  <p className="mb-3 text-[13px] font-medium text-zinc-400">
                    {format(new Date(), 'EEEE, MMMM d')}
                  </p>
                  <h1 className="mb-0 flex items-center gap-3 text-[40px] font-normal leading-[1.1] tracking-[-0.06em] text-zinc-900 [font-family:var(--font-family-sans)] md:text-[48px]">
                    <motion.span
                      className="inline-flex size-12 shrink-0 translate-y-px cursor-pointer items-center justify-center"
                      whileHover={{ y: -2, scale: 1.08, rotate: -3 }}
                      whileTap={{ scale: 0.96, rotate: 0 }}
                      transition={{ type: 'spring', stiffness: 420, damping: 18, mass: 0.7 }}
                    >
                      <VestryLogo className="size-full" />
                    </motion.span>
                    <span className="font-[200]">{getGreeting()}</span>,{' '}
                    <span className="font-[400]">{greetingName}</span>
                  </h1>
                </div>

                <div
                  ref={handleEmptyComposerRef}
                  className="absolute inset-x-0 z-[1] flex -translate-y-1/2 justify-center"
                  style={{ top: 'calc(50% - var(--empty-center-lift))' }}
                >
                  {renderComposerStack({ composerPlaceholderVariant: 'welcome' })}
                </div>

                {pendingAskQuestions.length === 0 ? (
                  <div
                    className="absolute inset-x-0"
                    style={{
                      top: `calc(50% - var(--empty-center-lift) + ${emptyComposerHalfHeightPx + 16}px)`,
                    }}
                  >
                    <div className="flex w-full flex-col gap-2 px-[22px]">
                      {suggestedTasks.map((task) => (
                        <button
                          key={task.id}
                          type="button"
                          className="group flex w-full items-start gap-2 rounded-lg px-0 py-0.5 text-left text-[15px] leading-[1.5] tracking-normal text-zinc-400 transition-colors hover:text-zinc-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-4"
                          onClick={() => setInput(task.prompt)}
                        >
                          <HugeiconsIcon
                            icon={ArrowMoveDownRightIcon}
                            size={15}
                            strokeWidth={1.6}
                            className="mt-[3px] shrink-0 text-zinc-300 transition-colors group-hover:text-zinc-500"
                            aria-hidden
                          />
                          <span className="[text-wrap:pretty]">{task.title}</span>
                        </button>
                      ))}
                    </div>
                    <button
                      type="button"
                      className="mx-auto mt-6 flex items-center gap-2 rounded-full px-3 py-2 text-[14px] font-medium tracking-normal text-zinc-500 transition-colors hover:text-zinc-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-4"
                      onClick={showNextSuggestedGroup}
                    >
                      <Shuffle className="size-4" strokeWidth={1.7} aria-hidden />
                      <span>Shuffle</span>
                    </button>
                  </div>
                ) : null}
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
    </div>
  )
}
