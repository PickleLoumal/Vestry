// @refresh reset
// This controller consumer also needs fresh hook state after development edits.
import { ChatApprovalModeControl } from './ChatApprovalModeControl'
import { cn } from '@/lib/utils'
import { ChatInput } from '@/pages/ChatPage/ChatInput'
import { useChatPageController } from '@/pages/ChatPage/useChatPageController'

export function FloatingChatInputDock({ className }: { className?: string }) {
  const {
    input,
    setInput,
    images,
    setImages,
    files,
    setFiles,
    composerDraftKey,
    mentions,
    setMentions,
    isProcessing,
    turnQueueSnapshot,
    isEditingMessage,
    composerFocusKey,
    modelPreference,
    sessionId,
    setModelPreference,
    abortActiveStream,
    handleSteerQueuedTurn,
    handleRetryQueuedTurn,
    handleResumeQueuedTurns,
    handleCheckSubmissionStatus,
    handleReorderQueuedTurns,
    handleDeleteQueuedTurn,
    handleEditQueuedTurn,
    handleOpenQueuedTurnInSideChat,
    handleQueueingPreferenceChange,
    handleSend,
    handleCancelMessageEdit,
  } = useChatPageController({ navigateOnSend: true })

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
          handleSend={handleSend}
          onStopGeneration={abortActiveStream}
          turnQueue={turnQueueSnapshot}
          onSteerQueuedTurn={handleSteerQueuedTurn}
          onRetryQueuedTurn={handleRetryQueuedTurn}
          onResumeQueuedTurns={handleResumeQueuedTurns}
            onCheckSubmissionStatus={handleCheckSubmissionStatus}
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
          dropUp
          containerClassName="max-w-none"
          composerPlaceholderVariant="welcome"
        />
      </div>
    </div>
  )
}
