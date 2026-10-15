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
  messages: readonly ChatMessage[], keys: readonly K[]
) {
  const select = useMemo(() => createMessageProjection(keys), [keys])
  return useMemo(() => select(messages), [select, messages])
}
