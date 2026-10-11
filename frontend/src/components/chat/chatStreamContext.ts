import { createContext, useContext } from 'react'
import type { ChatStreamContextValue } from './ChatStreamProvider'

export const ChatStreamContext = createContext<ChatStreamContextValue | null>(null)

export function useOptionalChatStream(): ChatStreamContextValue | null {
  return useContext(ChatStreamContext)
}

export function useChatStream(): ChatStreamContextValue {
  const value = useOptionalChatStream()
  if (value === null) {
    throw new Error('useChatStream must be used within a ChatStreamProvider')
  }
  return value
}
