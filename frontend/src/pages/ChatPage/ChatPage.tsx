import GradualBlur from '@/components/ui/GradualBlur'
import { AnimatePresence, motion } from 'framer-motion'
import { ChatInput } from './ChatInput'
import { ChatSessionSidebar } from './ChatSessionSidebar'
import { StructuredStrategistRow } from './StructuredStrategistRow'
import { TranscriptRow } from './TranscriptRow'
import { WealthSidebar } from './WealthSidebar'
import { useChatPageController } from './useChatPageController'

/**
 * VESTRY TERMINAL - SWISS INTELLIGENCE CHAT
 * ------------------------------------
 * Design Philosophy: International Typographic Style (Swiss Style).
 * Refined Layout: Clean grids, purposeful whitespace, and structured hierarchy.
 */

export default function ChatPage() {
  const {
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
  } = useChatPageController()

  return (
    <div className="h-screen bg-white text-zinc-900 font-sans text-[16px] font-normal tracking-[-0.01em] selection:bg-zinc-900 selection:text-white overflow-hidden flex flex-col pt-[54px]">
      {/* TRIPTYCH LAYOUT - Three independent scrolling columns */}
      <div className="flex flex-1 min-h-0">
        {/* LEFT COLUMN: Sessions - Independent scroll */}
        <aside className="w-[380px] shrink-0 select-none overflow-y-auto border-r border-zinc-100 bg-zinc-50/50 scrollbar-hide [&_input]:select-text [&_textarea]:select-text">
          <ChatSessionSidebar
            currentSessionId={sessionId}
            onSessionSelect={handleSessionSelect}
            onNewSession={handleNewSession}
            onSessionDeleted={handleSessionDeleted}
            refreshTrigger={sessionRefreshTrigger}
          />
        </aside>

        {/* CENTER COLUMN: Chat - Independent scroll + floating input */}
        <main className="flex-1 flex flex-col min-w-0 min-h-0 relative overflow-hidden bg-white">
          {isEmptySession ? (
            /* EMPTY SESSION: Centered greeting + input (input-centered, not title-centered) */
            <div className="flex-1 flex flex-col items-center justify-center px-8 md:px-16 pb-24">
              <div className="w-full max-w-3xl flex flex-col items-center">
                {/* Greeting */}
                <motion.div
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.6, ease: [0.23, 1, 0.32, 1] }}
                  className="mb-10 text-center"
                >
                  <h1 className="text-[32px] md:text-[40px] font-normal text-zinc-900 tracking-tight leading-[1.1] mb-3">
                    What would you like to know?
                  </h1>
                  <p className="text-[15px] text-zinc-400 font-normal">
                    Ask about your finances, market trends, or spending decisions
                  </p>
                </motion.div>

                {/* Centered Input (includes model selector) */}
                <div className="w-full max-w-3xl">
                  <ChatInput
                    input={input}
                    setInput={setInput}
                    isProcessing={isProcessing}
                    handleSend={handleSend}
                    model={modelPreference}
                    onModelChange={setModelPreference}
                  />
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
                          {msg.role === 'strategist' ? (
                            <StructuredStrategistRow
                              msg={msg}
                              onFactSelect={handleFactSelect}
                              onApprovalDecision={handleApprovalDecision}
                              onApproveProposalGroup={handleApproveProposalGroup}
                              onEditProposalGroupItem={handleEditProposalGroupItem}
                              onToolPermissionDecision={handleToolPermissionDecision}
                            />
                          ) : (
                            <TranscriptRow msg={msg} />
                          )}
                        </motion.div>
                      ))}
                    </AnimatePresence>
                  </div>

                  <div ref={messagesEndRef} />
                </div>
              </div>

              {/* FLOATING INPUT - Absolute positioned with gradient fade */}
              <div className="absolute bottom-0 left-0 right-0 z-20 pointer-events-none px-8 md:px-16 pb-10 pt-32 bg-gradient-to-t from-white via-white/95 to-transparent flex justify-center">
                <div className="w-full max-w-3xl">
                  <ChatInput
                    input={input}
                    setInput={setInput}
                    isProcessing={isProcessing}
                    handleSend={handleSend}
                    model={modelPreference}
                    onModelChange={setModelPreference}
                    dropUp
                  />
                </div>
              </div>
            </>
          )}
        </main>

        {/* RIGHT COLUMN: Wealth Sidebar - Independent scroll */}
        <aside className="w-[380px] hidden xl:flex flex-col flex-shrink-0 border-l border-zinc-100 bg-white min-h-0">
          <div className="flex-1 overflow-y-auto scrollbar-hide">
            <WealthSidebar quantMetrics={quantMetrics} />
          </div>
        </aside>
      </div>
    </div>
  )
}
