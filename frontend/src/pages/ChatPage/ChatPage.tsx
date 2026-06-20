import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import GradualBlur from '@/components/ui/GradualBlur'
import { ReferenceList } from '@/components/widgets'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { cn } from '@/lib/utils'
import { format } from 'date-fns'
import { AnimatePresence, motion } from 'framer-motion'
import { List, RotateCw } from 'lucide-react'
import { type UIEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import { AskQuestionCard } from './AskQuestionCard'
import { ChatInput } from './ChatInput'
import { ChatPageSummary } from './ChatPageSummary'
import { type ChatSourceBrowseEntry, ChatSourcesBrowsePanel } from './ChatSourcesBrowsePanel'
import { ChatTranscriptTabs, type ChatTranscriptView } from './ChatTranscriptTabs'
import { StructuredStrategistRow } from './StructuredStrategistRow'
import { TranscriptRow } from './TranscriptRow'
import { deriveSourceUrlsFromFacts } from './chatStreamUtils'
import { pickRandomSuggestedTasks } from './suggestedTasks'
import { useChatPageController } from './useChatPageController'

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

export default function ChatPage() {
  const { setChatSessionApi } = useOutletContext<AppLayoutChatOutletContext>()
  const { me } = useUserAuth()
  const [suggestedTasks, setSuggestedTasks] = useState(() => pickRandomSuggestedTasks())
  const [transcriptView, setTranscriptView] = useState<ChatTranscriptView>('answer')
  const [composerReservePx, setComposerReservePx] = useState(160)
  const composerReserveObserverRef = useRef<ResizeObserver | null>(null)
  const greetingName = me?.displayName?.trim() || me?.username || 'there'

  const showNextSuggestedGroup = useCallback(() => {
    setSuggestedTasks(pickRandomSuggestedTasks())
  }, [])
  // summaryText handled by ChatPageSummary component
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
  } = useChatPageController()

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
    setChatSessionApi,
  ])

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-white font-sans text-[16px] font-normal tracking-[-0.01em] text-zinc-900 selection:bg-zinc-900 selection:text-white">
      <div className="flex min-h-0 flex-1 flex-col">
        <main className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-white">
          {isEmptySession ? (
            /* EMPTY SESSION: Centered greeting + suggestions, bottom-aligned input */
            <div className="flex-1 flex flex-col relative">
              <div className="flex-1 overflow-y-auto scrollbar-hide flex flex-col items-center justify-center px-8 md:px-16">
                <div className="w-full max-w-3xl pb-32">
                  <motion.div
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.6, ease: [0.23, 1, 0.32, 1] }}
                    className="flex flex-col"
                  >
                    <p className="text-[13px] text-zinc-400 font-medium mb-3">
                      {format(new Date(), 'EEEE, MMMM d')}
                    </p>
                    <h1
                      className="text-[40px] md:text-[48px] text-zinc-900 tracking-tight leading-[1.1] mb-10"
                      style={{ fontFamily: 'Georgia, "Times New Roman", serif' }}
                    >
                      <span className="text-[#8BA382]">{getGreeting()}</span>, {greetingName}
                    </h1>
                    <ChatPageSummary />

                    {/* Suggested queries: single gray shell; rows are white tiles (no nested card) */}
                    <div className="rounded-[18px] border border-zinc-200/85 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left text-card-foreground shadow-[0_12px_24px_-20px_rgba(0,0,0,0.24)]">
                      <div className="flex min-h-9 items-center justify-between gap-2 px-1 pt-1 pb-0.5">
                        <div className="flex min-w-0 items-center gap-2">
                          <List
                            className="size-4 shrink-0 translate-y-px text-zinc-500"
                            aria-hidden="true"
                          />
                          <span className="text-[13px] font-medium text-zinc-500 [text-wrap:pretty]">
                            Try asking something like…
                          </span>
                        </div>
                        <button
                          type="button"
                          aria-label="Show next suggested queries"
                          className="group inline-flex size-10 shrink-0 items-center justify-center rounded-full text-zinc-400 transition-[transform] active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-2"
                          onClick={showNextSuggestedGroup}
                        >
                          <span className="inline-flex size-8 items-center justify-center rounded-full transition-[background-color,color] group-hover:bg-zinc-200/60 group-hover:text-zinc-600">
                            <RotateCw className="size-4 shrink-0" aria-hidden="true" />
                          </span>
                        </button>
                      </div>

                      <div className="flex flex-col gap-1.5">
                        {suggestedTasks.map((task) => (
                          <button
                            key={task.id}
                            type="button"
                            className="flex min-h-12 w-full items-center rounded-xl bg-white px-4 py-3 text-left shadow-[0_1px_2px_rgba(0,0,0,0.04),0_6px_16px_rgba(0,0,0,0.04)] transition-[background-color,box-shadow,transform] hover:bg-zinc-50/90 hover:shadow-[0_1px_3px_rgba(0,0,0,0.05),0_8px_20px_rgba(0,0,0,0.055)] active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-1"
                            onClick={() => setInput(task.prompt)}
                          >
                            <span className="text-[14px] leading-snug text-zinc-700 [text-wrap:pretty]">
                              {task.title}
                            </span>
                          </button>
                        ))}
                      </div>
                    </div>
                  </motion.div>
                </div>
              </div>

              {/* FLOATING INPUT: isolate + high z so gradient never paints over the question card */}
              <div className="pointer-events-none absolute bottom-0 left-0 right-0 z-[50] isolate flex flex-col items-center px-8 md:px-16 pb-4 pt-20">
                <div
                  className="pointer-events-none absolute inset-0 z-0 bg-gradient-to-t from-white via-white/95 to-transparent"
                  aria-hidden
                />
                <div className="pointer-events-none relative z-[1] flex w-full max-w-3xl flex-col">
                  {pendingAskQuestions.map(({ messageId, permission, toolPermissions }) => (
                    <div
                      key={permission.callId}
                      className="pointer-events-auto relative z-[2] mx-auto w-full max-w-[min(45rem,96%)] shrink-0"
                    >
                      <AskQuestionCard
                        permission={permission}
                        disabled={!handleAskUserQuestionSubmit}
                        className="w-full"
                        onSubmit={async (answers) => {
                          if (!handleAskUserQuestionSubmit) return
                          const latest =
                            toolPermissions.find(
                              (candidate) => candidate.callId === permission.callId
                            ) ?? permission
                          await handleAskUserQuestionSubmit(messageId, latest, answers)
                        }}
                        onCancel={async () => {
                          const latest =
                            toolPermissions.find(
                              (candidate) => candidate.callId === permission.callId
                            ) ?? permission
                          await handleToolPermissionDecision(messageId, latest, false)
                        }}
                      />
                    </div>
                  ))}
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
                      composerPlaceholderVariant="welcome"
                      dropUp
                    />
                  </div>
                </div>
              </div>
            </div>
          ) : (
            /* ACTIVE SESSION: transcript tabs squeeze the scroll region from the top */
            <>
              <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
                <div className="shrink-0">
                  <ChatTranscriptTabs value={transcriptView} onChange={setTranscriptView} />
                </div>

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
                                      onRegenerate={handleRegenerate}
                                    />
                                  ) : (
                                    <TranscriptRow msg={msg} onEditMessage={handleEditMessage} />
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
                    className={cn(
                      'absolute inset-0 overflow-y-auto scrollbar-hide',
                      transcriptView === 'facts' ? 'z-[1]' : 'pointer-events-none invisible z-0'
                    )}
                  >
                    <div className="mx-auto max-w-6xl px-8 pt-12 pb-12 md:px-16">
                      <div className="max-w-5xl">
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
                    className={cn(
                      'absolute inset-0 overflow-y-auto scrollbar-hide',
                      transcriptView === 'sources' ? 'z-[1]' : 'pointer-events-none invisible z-0'
                    )}
                  >
                    <div className="mx-auto max-w-6xl px-8 pt-12 pb-12 md:px-16">
                      <ChatSourcesBrowsePanel
                        entries={latestStrategistSourceEntries}
                        turnUserPrompt={promptBeforeLatestStrategist}
                      />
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
                  <div
                    ref={handleComposerReserveRef}
                    className="pointer-events-none relative z-[1] flex w-full max-w-3xl flex-col"
                  >
                    {pendingAskQuestions.map(
                      ({
                        messageId,
                        permission,
                        toolPermissions,
                        facts,
                        verifiedClaims,
                        selectedFactId,
                      }) => (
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
                                toolPermissions.find(
                                  (candidate) => candidate.callId === permission.callId
                                ) ?? permission
                              await handleAskUserQuestionSubmit(messageId, latest, answers)
                            }}
                            onCancel={async () => {
                              const latest =
                                toolPermissions.find(
                                  (candidate) => candidate.callId === permission.callId
                                ) ?? permission
                              await handleToolPermissionDecision(messageId, latest, false)
                            }}
                          />
                        </div>
                      )
                    )}
                    {transcriptView === 'answer' ? (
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
                          dropUp
                        />
                      </div>
                    ) : null}
                  </div>
                </div>
              )}
            </>
          )}
        </main>
      </div>
    </div>
  )
}
