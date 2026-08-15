import type { ChatMessage } from './types'

export type LatestTurnResponsePhase = 'idle' | 'prework' | 'final_answer'

/** Exact local-conversation phase reduction used by the Codex desktop thread. */
export const responsePhaseForMessage = (
  message: Pick<ChatMessage, 'content' | 'isLoading' | 'runTimeline' | 'streamComplete'>
): LatestTurnResponsePhase => {
  if (!message.isLoading && message.streamComplete !== false) return 'idle'

  let hasPrework = false
  for (const item of message.runTimeline ?? []) {
    if (item.kind === 'commentary') {
      hasPrework = true
      continue
    }
    if (item.kind === 'final_answer') {
      if (item.status !== 'retracted') return 'final_answer'
      continue
    }
    if (item.kind !== 'error') hasPrework = true
  }

  if (message.content.length > 0) return 'final_answer'
  return hasPrework ? 'prework' : 'idle'
}

export const latestResponsePhaseForHistory = (
  history: readonly unknown[]
): LatestTurnResponsePhase => {
  for (let index = history.length - 1; index >= 0; index -= 1) {
    const candidate = history[index]
    if (!candidate || typeof candidate !== 'object' || Array.isArray(candidate)) continue
    const message = candidate as Partial<ChatMessage>
    if (message.role !== 'strategist') continue
    return responsePhaseForMessage({
      content: typeof message.content === 'string' ? message.content : '',
      isLoading: message.isLoading,
      runTimeline: Array.isArray(message.runTimeline) ? message.runTimeline : [],
      streamComplete: message.streamComplete,
    })
  }
  return 'idle'
}
