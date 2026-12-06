import { useMemo } from 'react'
import type { ChatMessage } from './types'

/** A selector's dependencies, not a second transcript. Keep its array stable
 * when an unrelated field (usually streamed text) changes. Entries are scoped
 * to the current history and discarded on removal/session replacement.
 */
export function createMessageProjection<K extends keyof ChatMessage>(keys: readonly K[]) {
  let previous: Pick<ChatMessage, K>[] = []
  return (messages: readonly ChatMessage[]): Pick<ChatMessage, K>[] => {
    let changed = previous.length !== messages.length
    const next = messages.map((message, index) => {
      const before = previous[index]
      if (before && keys.every((key) => Object.is(before[key], message[key]))) return before
      changed = true
      return Object.fromEntries(keys.map((key) => [key, message[key]])) as Pick<ChatMessage, K>
    })
    if (changed) previous = next
    return previous
  }
}

export function useMessageProjection<K extends keyof ChatMessage>(
  messages: readonly ChatMessage[],
  keys: readonly K[]
) {
  const select = useMemo(() => createMessageProjection(keys), [keys])
  return useMemo(() => select(messages), [select, messages])
}

/** Fields consumed by page-wide sources, approvals, turn navigation and composer.
 * Streaming work text is owned by the subscribed message row. */
export function projectPageMessage(message: ChatMessage, previous?: ChatMessage): ChatMessage {
  const timeline = message.runTimeline?.filter(
    (item) => item.kind !== 'thinking' && item.kind !== 'reasoning_summary' && item.kind !== 'commentary'
  )
  const previousTimeline = previous?.runTimeline
  const stableTimeline =
    timeline &&
    previousTimeline &&
    timeline.length === previousTimeline.length &&
    timeline.every((item, index) => item === previousTimeline[index])
      ? previousTimeline
      : timeline
  const next: ChatMessage = {
    ...message,
    content: message.role === 'user' || message.streamComplete !== false ? message.content : '',
    thinkingSteps: undefined,
    answerItemSequence: undefined,
    latestWorkItemSequence: undefined,
    runTimeline: stableTimeline,
    progress: undefined,
  }
  return previous &&
    (Object.keys(next) as Array<keyof ChatMessage>).every((key) => next[key] === previous[key])
    ? previous
    : next
}
