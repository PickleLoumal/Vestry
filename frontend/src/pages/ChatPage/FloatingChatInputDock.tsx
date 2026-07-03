import { cn } from '@/lib/utils'
import { ChatInput } from '@/pages/ChatPage/ChatInput'
import type { ChatMention } from '@/pages/ChatPage/mentions/types'
import { useChatPageController } from '@/pages/ChatPage/useChatPageController'
import { useCallback } from 'react'
import { useNavigate } from 'react-router-dom'

export function FloatingChatInputDock({ className }: { className?: string }) {
  const navigate = useNavigate()
  const {
    input,
    setInput,
    mentions,
    setMentions,
    isProcessing,
    isEditingMessage,
    composerFocusKey,
    modelPreference,
    setModelPreference,
    webSearchEnabled,
    setWebSearchEnabled,
    abortActiveStream,
    handleSend,
    handleCancelMessageEdit,
  } = useChatPageController()

  const handleDockSend = useCallback(
    async (payload?: { query: string; mentions: ChatMention[] }) => {
      const query = payload?.query ?? input
      if (!query.trim()) {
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
        className="pointer-events-none absolute inset-0 z-0 bg-gradient-to-t from-white via-white/95 to-transparent"
        aria-hidden
      />
      <div className="relative z-[1] w-full">
        <ChatInput
          input={input}
          setInput={setInput}
          mentions={mentions}
          setMentions={setMentions}
          isProcessing={isProcessing}
          handleSend={handleDockSend}
          onStopGeneration={abortActiveStream}
          isEditingMessage={isEditingMessage}
          onCancelEdit={handleCancelMessageEdit}
          focusKey={composerFocusKey}
          model={modelPreference}
          onModelChange={setModelPreference}
          webSearchEnabled={webSearchEnabled}
          onWebSearchEnabledChange={setWebSearchEnabled}
          dropUp
          containerClassName="max-w-none"
          composerPlaceholderVariant="welcome"
        />
      </div>
    </div>
  )
}
