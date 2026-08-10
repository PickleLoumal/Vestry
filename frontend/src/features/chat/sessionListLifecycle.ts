import type { RuntimeStreamEvent } from '@/shared/api/streaming'

export const CHAT_SESSION_LIST_INVALIDATED_EVENT = 'vestry:chat-session-list-invalidated'

// Browser mirror of the backend sidecar attention contract. Canonical terminal
// attention is classified separately from its typed turn/completed record.
const CHAT_SESSION_ATTENTION_EVENTS = new Set<RuntimeStreamEvent['event']>([
  'tool_permission_request',
])

export function isChatSessionAttentionEvent(eventName: RuntimeStreamEvent['event']): boolean {
  return CHAT_SESSION_ATTENTION_EVENTS.has(eventName)
}

export function isChatTerminalAttentionStatus(
  status: 'completed' | 'interrupted' | 'failed' | 'inProgress'
): boolean {
  return status === 'completed' || status === 'interrupted' || status === 'failed'
}

export function invalidateChatSessionList(): void {
  if (typeof window === 'undefined') return
  window.dispatchEvent(new Event(CHAT_SESSION_LIST_INVALIDATED_EVENT))
}
