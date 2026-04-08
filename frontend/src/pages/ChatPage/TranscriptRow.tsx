import type { ChatMessage } from './types'

interface TranscriptRowProps {
  msg: ChatMessage
}

export const TranscriptRow = ({ msg }: TranscriptRowProps) => {
  const isUser = msg.role === 'user'

  // User message - Block stays right; text is left-aligned inside the block
  if (isUser) {
    return (
      <div className="py-1 flex justify-end">
        <div className="text-[16px] font-normal leading-relaxed text-zinc-900 whitespace-pre-wrap max-w-4xl text-left">
          {msg.content}
        </div>
      </div>
    )
  }

  return (
    <div className="py-1">
      <div className="max-w-5xl whitespace-pre-wrap rounded-2xl border border-zinc-200 bg-zinc-50 px-4 py-3 text-[15px] leading-7 text-zinc-700">
        {msg.content}
      </div>
    </div>
  )
}
