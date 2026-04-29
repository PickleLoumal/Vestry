import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import GradualBlur from '@/components/ui/GradualBlur'
import { format } from 'date-fns'
import { AnimatePresence, motion } from 'framer-motion'
import { List, RotateCw } from 'lucide-react'
import { useCallback, useEffect, useMemo, useState, type UIEvent } from 'react'
import { useOutletContext } from 'react-router-dom'
import { ChatInput } from './ChatInput'
import { AskQuestionCard } from './AskQuestionCard'
import { pickRandomSuggestedTasks } from './suggestedTasks'
import { StructuredStrategistRow } from './StructuredStrategistRow'
import { TranscriptRow } from './TranscriptRow'
import { useChatPageController } from './useChatPageController'
import { ChatPageSummary } from './ChatPageSummary'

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
  const [suggestedTasks, setSuggestedTasks] = useState(() => pickRandomSuggestedTasks())

  const showNextSuggestedGroup = useCallback(() => {
    setSuggestedTasks(pickRandomSuggestedTasks())
  }, [])
    // summaryText handled by ChatPageSummary component
  const {
    input,
    setInput,
    modelPreference,
    setModelPreference,
    webSearchEnabled,
    setWebSearchEnabled,
    sessionId,
    sessionRefreshTrigger,
    chatHistory,
    isProcessing,
    isEmptySession,
    abortActiveStream,
    handleSend,
    handleScroll,
    handleUserScrollIntent,
    handleSessionSelect,
    handleNewSession,
    handleSessionDeleted,
    handleFactSelect,
    handleApproveProposalGroup,
    handleRejectProposalGroup,
    handleEditProposalGroupItem,
    handleMessageFeedback,
    handleToolPermissionDecision,
    handleAskUserQuestionSubmit,
    activeMessageRef,
    messagesEndRef,
    tailSpacerRef,
    scrollContainerRef,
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

  const pendingAskQuestions = chatHistory
    .filter((msg) => msg.role === 'strategist')
    .flatMap((msg) =>
      (msg.toolPermissions || [])
        .filter((p) => p.toolName === 'ask_user_question' && p.status === 'pending')
        .map((p) => ({ messageId: msg.id, permission: p, toolPermissions: msg.toolPermissions || [] }))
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
                      <span className="text-[#8BA382]">{getGreeting()}</span>, Jiajun
                    </h1>
                <ChatPageSummary />

                    {/* Suggested Queries Card */}
                    <div className="rounded-lg border text-card-foreground border-zinc-200/50 bg-[#F3F4F3] px-1.5 pb-1.5 pt-0 text-left shadow-none">
                      <div className="flex items-center justify-between gap-2 px-2.5 py-2.5">
                        <div className="flex min-w-0 items-center gap-2">
                          <List className="size-4 shrink-0 text-zinc-500" />
                          <span className="text-[13px] font-medium text-zinc-500">Try asking something like…</span>
                        </div>
                        <button
                          type="button"
                          aria-label="Show next suggested queries"
                          className="shrink-0 rounded-md p-1 text-zinc-400 transition-colors hover:bg-zinc-200/50 hover:text-zinc-600"
                          onClick={showNextSuggestedGroup}
                        >
                          <RotateCw className="size-4" aria-hidden />
                        </button>
                      </div>

                      <div className="flex flex-col gap-1.5">
                        {suggestedTasks.map((task) => (
                          <div
                            key={task.id}
                            className="flex cursor-pointer items-center rounded-md border border-zinc-200/50 bg-white px-4 py-3 text-left shadow-sm transition-colors hover:border-zinc-300"
                            onClick={() => setInput(task.prompt)}
                          >
                            <span className="text-[14px] text-zinc-700">{task.title}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </motion.div>
                </div>
              </div>

              {/* FLOATING INPUT: isolate + high z so gradient never paints over the question card */}
              <div className="pointer-events-none absolute bottom-0 left-0 right-0 z-[50] isolate flex flex-col items-center px-8 md:px-16 pb-10 pt-20">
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
                  ))}
                  <div className="pointer-events-auto relative z-[1] w-full">
                    <ChatInput
                      input={input}
                      setInput={setInput}
                      isProcessing={isProcessing}
                      handleSend={handleSend}
                      onStopGeneration={abortActiveStream}
                      model={modelPreference}
                      onModelChange={setModelPreference}
                      webSearchEnabled={webSearchEnabled}
                      onWebSearchEnabledChange={setWebSearchEnabled}
                      dropUp
                    />
                  </div>
                </div>
              </div>
            </div>
          ) : (
            /* ACTIVE SESSION: Normal chat layout */
            <>
              {/* Top GradualBlur overlay */}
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

              {/* Scrollable transcript area */}
              <div
                ref={scrollContainerRef}
                onScroll={handleScroll}
                onWheel={guardedTranscriptScrollIntent}
                onTouchMove={guardedTranscriptScrollIntent}
                onPointerDown={guardedTranscriptScrollIntent}
                data-chat-scroll-container
                className="absolute inset-0 overflow-y-auto scrollbar-hide"
              >
                <div className="max-w-6xl mx-auto px-8 md:px-16 pt-12 pb-48">
                  {/* Messages - top to bottom */}
                  <div className="space-y-16 md:space-y-24">
                    <AnimatePresence initial={false}>
                      {chatHistory.map((msg, index) => (
                        <motion.div
                          key={msg.id}
                          initial={{ opacity: 0, y: 20 }}
                          animate={{ opacity: 1, y: 0 }}
                          transition={{
                            duration: 0.5,
                            ease: [0.23, 1, 0.32, 1],
                            delay: index === chatHistory.length - 1 ? 0 : 0.1,
                          }}
                        >
                          <div ref={index === latestTurnAnchorIndex ? activeMessageRef : undefined}>
                            {msg.role === 'strategist' ? (
                              <StructuredStrategistRow
                                msg={msg}
                                onFactSelect={handleFactSelect}
                                onApproveProposalGroup={handleApproveProposalGroup}
                                onRejectProposalGroup={handleRejectProposalGroup}
                                onEditProposalGroupItem={handleEditProposalGroupItem}
                                onFeedback={handleMessageFeedback}
                                onToolPermissionDecision={handleToolPermissionDecision}
                                onAskUserQuestionSubmit={handleAskUserQuestionSubmit}
                              />
                            ) : (
                              <TranscriptRow msg={msg} />
                            )}
                          </div>
                        </motion.div>
                      ))}
                    </AnimatePresence>
                  </div>
                  <div ref={messagesEndRef} />
                  <div ref={tailSpacerRef} aria-hidden />
                  <div data-chat-collapse-reserve aria-hidden />
                </div>
              </div>

              {/* FLOATING INPUT: isolate + high z so gradient never paints over the question card */}
              <div className="pointer-events-none absolute bottom-0 left-0 right-0 z-[50] isolate flex flex-col items-center px-8 md:px-16 pb-10 pt-20">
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
                  ))}
                  <div className="pointer-events-auto relative z-[1] w-full">
                    <ChatInput
                      input={input}
                      setInput={setInput}
                      isProcessing={isProcessing}
                      handleSend={handleSend}
                      onStopGeneration={abortActiveStream}
                      model={modelPreference}
                      onModelChange={setModelPreference}
                      webSearchEnabled={webSearchEnabled}
                      onWebSearchEnabledChange={setWebSearchEnabled}
                      dropUp
                    />
                  </div>
                </div>
              </div>
            </>
          )}
        </main>
      </div>
    </div>
  )
}
