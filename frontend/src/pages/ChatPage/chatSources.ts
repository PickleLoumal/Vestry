import type { ChatMessage } from './types'

export interface ChatSourceBrowseEntry {
  url: string
  domain: string
  title: string | null
}

type SourceMessage = Pick<ChatMessage, 'attribution' | 'runTimeline'>

// Transcript snapshots are immutable: a stream update replaces only its message.
// Weak keys let discarded messages/sessions and their projections be collected.
const messageSources = new WeakMap<SourceMessage, ChatSourceBrowseEntry[]>()

function sourcesForMessage(message: SourceMessage): ChatSourceBrowseEntry[] {
  const cached = messageSources.get(message)
  if (cached) return cached
  const entries = new Map<string, ChatSourceBrowseEntry>()
  const add = (rawUrl: unknown, rawTitle: unknown) => {
    if (typeof rawUrl !== 'string') return
    try {
      const url = new URL(rawUrl)
      if (!['https:', 'http:'].includes(url.protocol)) return
      const title = typeof rawTitle === 'string' && rawTitle.trim() ? rawTitle.trim() : null
      const previous = entries.get(url.href)
      entries.set(url.href, {
        url: url.href,
        domain: url.hostname.replace(/^www\./, ''),
        title: title ?? previous?.title ?? null,
      })
    } catch {
      /* Internal evidence references are not web pages. */
    }
  }
  for (const source of message.attribution?.sources ?? []) {
    add(source.uri, source.title === source.metadata?.tool_name ? null : source.title)
  }
  for (const evidence of message.attribution?.evidence ?? []) {
    if (evidence.source !== 'web') continue
    const title =
      evidence.metadata?.source_title ??
      (evidence.tool_name === 'web_search' ? evidence.label : null)
    add(evidence.metadata?.url, title)
  }
  for (const item of message.runTimeline ?? []) {
    if (item.kind === 'work_activity' && item.activityKey === 'web_search') {
      for (const source of item.details?.sources ?? []) add(source.url, source.title)
    }
  }
  const result = [...entries.values()]
  messageSources.set(message, result)
  return result
}

/** Source titles come from web evidence/search results, never tool display names. */
export function collectChatSources(messages: SourceMessage[]): ChatSourceBrowseEntry[] {
  const entries = new Map<string, ChatSourceBrowseEntry>()
  for (const message of messages) {
    for (const source of sourcesForMessage(message)) {
      const previous = entries.get(source.url)
      entries.set(source.url, {
        ...source,
        title: source.title ?? previous?.title ?? null,
      })
    }
  }
  return [...entries.values()]
}
