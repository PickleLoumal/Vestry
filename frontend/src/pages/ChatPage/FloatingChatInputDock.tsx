// @refresh reset
// This controller consumer also needs fresh hook state after development edits.
import { ChatApprovalModeControl } from './ChatApprovalModeControl'
import type { ChatTurnSendPayload } from '@/components/chat/chatTurnQueue'
import { cn } from '@/lib/utils'
import { ChatInput } from '@/pages/ChatPage/ChatInput'
import { useChatPageController } from '@/pages/ChatPage/useChatPageController'
import { useCallback } from 'react'
import { useNavigate } from 'react-router'

export function FloatingChatInputDock({ className }: { className?: string }) {
  const navigate = useNavigate()
  const {
    input,
    setInput,
    mentions,
    setMentions,
    isProcessing,
    turnQueueSnapshot,
    isEditingMessage,
    composerFocusKey,
    modelPreference,
    chatModelProviders,
    sessionId,
    setModelPreference,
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
    handleCancelMessageEdit,
  } = useChatPageController()

  const handleDockSend = useCallback(
    async (payload?: ChatTurnSendPayload) => {
      const query = payload?.query ?? input
      if (!query.trim() && !payload?.images?.length && !payload?.files?.length) {
        return
      }
      await handleSend(payload)
      navigate('/chat')
    },
    [handleSend, input, navigate]
  )

  return (
    <div
      className={cn(
        'pointer-events-none absolute inset-x-0 bottom-0 z-[50] isolate flex flex-col items-center pb-4 pt-20',
        className
      )}
    >
      <div
        className="pointer-events-none absolute inset-0 z-0 bg-gradient-to-t from-background via-background/95 to-transparent"
        aria-hidden
      />
      <div className="relative z-[1] w-full">
        <ChatInput
            key={sessionId}
          approvalModeControl={<ChatApprovalModeControl />}
          sessionId={sessionId}
          input={input}
          setInput={setInput}
          mentions={mentions}
          setMentions={setMentions}
          isProcessing={isProcessing}
          handleSend={handleDockSend}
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
          modelProviders={chatModelProviders}
          onModelChange={setModelPreference}
          dropUp
          containerClassName="max-w-none"
          composerPlaceholderVariant="welcome"
        />
      </div>
    </div>
  )
}
