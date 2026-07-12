export const CHAT_SESSION_LIST_INVALIDATED_EVENT = 'vestry:chat-session-list-invalidated'

export function invalidateChatSessionList(): void {
  if (typeof window === 'undefined') return
  window.dispatchEvent(new Event(CHAT_SESSION_LIST_INVALIDATED_EVENT))
}
