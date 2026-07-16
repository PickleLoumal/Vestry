import type { RuntimeStreamEvent } from '@/shared/api/streaming'

export const CHAT_SESSION_LIST_INVALIDATED_EVENT = 'vestry:chat-session-list-invalidated'

// Browser mirror of backend ATTENTION_RUNTIME_EVENTS. These names are part of
// the generated RuntimeStreamEvent contract crossing the WebSocket boundary.
const CHAT_SESSION_ATTENTION_EVENTS = new Set<RuntimeStreamEvent['event']>([
  'run_completed',
  'run_failed',
  'tool_permission_request',
])

export function isChatSessionAttentionEvent(eventName: RuntimeStreamEvent['event']): boolean {
  return CHAT_SESSION_ATTENTION_EVENTS.has(eventName)
}

export function invalidateChatSessionList(): void {
  if (typeof window === 'undefined') return
  window.dispatchEvent(new Event(CHAT_SESSION_LIST_INVALIDATED_EVENT))
}
