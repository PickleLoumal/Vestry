import type { ChatMessage } from './types'
import { readableMemory } from '@/components/memory/MemoryContent'
import type { WikiSource } from '@/shared/api/generated/model'
import { gmailMessages, gmailPreview, gmailPreviewFromUrl, preferGmailPreview, type GmailPreview } from '@/lib/gmailPreview'

export interface ChatSourceBrowseEntry {
  url: string
  domain: string
  title: string | null
  body?: string
  summary?: string
  sources?: WikiSource[]
  kind?: 'memory' | 'conversation' | 'gmail' | 'skill'
  resource?: string
  gmail?: GmailPreview
  referenceId?: string
}

type SourceMessage = Pick<ChatMessage, 'attribution' | 'runTimeline' | 'memoryCitation'>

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
      const linkedMail = gmailPreviewFromUrl(url.href, title)
      const gmail = linkedMail ? preferGmailPreview(previous?.gmail, linkedMail) : previous?.gmail
      if (gmail) {
        entries.set(url.href, { url: url.href, domain: 'Gmail', kind: 'gmail', title: gmail.subject, gmail })
        return
      }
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
    if (evidence.source !== 'web' && evidence.metadata?.plugin !== 'gmail') continue
    const title =
      evidence.metadata?.source_title ??
      (evidence.tool_name === 'web_search' || evidence.metadata?.plugin === 'gmail' ? evidence.label : null)
    add(evidence.metadata?.url, title)
  }
  for (const item of message.runTimeline ?? []) {
    if (item.kind === 'tool' && item.toolName.startsWith('gmail_')) {
      for (const mail of gmailMessages(item.details?.output)) {
        const preview = gmailPreview(mail)
        if (!preview) continue
        const url = preview.url ?? `gmail:${preview.id}`
        const gmail = preferGmailPreview(entries.get(url)?.gmail, preview)
        entries.set(url, { url, domain: 'Gmail', kind: 'gmail', title: gmail.subject, gmail })
      }
    }
    if (item.kind === 'work_activity' && item.activityKey === 'web_search') {
      for (const source of item.details?.sources ?? []) add(source.url, source.title)
    }
  }
  for (const citation of message.memoryCitation?.entries ?? []) {
    if (!citation.path.startsWith('knowledge/') || !citation.path.endsWith('.md')) continue
    const id = citation.path.slice(10, -3)
    // Search, read and save all publish the same immutable passage evidence.
    const excerpt = citation.evidence_id
      ? message.attribution?.evidence.find((item) => item.evidence_id === citation.evidence_id)
      : undefined
    const result = [...(message.runTimeline ?? [])].reverse().find((item) => {
      if (item.kind !== 'tool' || item.details?.status !== 'success') return false
      if (citation.evidence_id && item.callId !== excerpt?.origin_call_id) return false
      const output = item.details.output as { path?: string; id?: string } | undefined
      return (
        (item.toolName === 'memories_read' && output?.path === citation.path) ||
        (item.toolName === 'memories_save_page' && output?.id === id)
      )
    })
    const output =
      result?.kind === 'tool'
        ? (result.details?.output as {
            title?: string
            body?: string
            content?: string
            summary?: string
            sources?: WikiSource[]
          })
        : undefined
    const page = output?.content ? readableMemory(output.content, citation.path) : output
    const snapshot = excerpt ? { ...page, title: excerpt.label, body: excerpt.display_value } : page
    const url = `/memory?topic=${encodeURIComponent(id)}`
    const previousBody = excerpt ? entries.get(url)?.body : undefined
    const body = [previousBody, snapshot?.body].filter(Boolean).join('\n\n')
    entries.set(url, {
      url,
      domain: 'Memory',
      title: snapshot?.title ?? citation.note,
      ...(body ? { body } : {}),
      ...(snapshot?.summary ? { summary: snapshot.summary } : {}),
      ...(snapshot?.sources ? { sources: snapshot.sources } : {}),
      kind: 'memory',
      referenceId: id,
    })
  }
  for (const id of message.memoryCitation?.rollout_ids ?? []) {
    const path = `sessions/${id}.jsonl`
    const result = [...(message.runTimeline ?? [])]
      .reverse()
      .find(
        (item) =>
          item.kind === 'tool' &&
          item.toolName === 'memories_read' &&
          (item.details?.output as { path?: string } | undefined)?.path === path
      )
    const output =
      result?.kind === 'tool' ? (result.details?.output as { content?: string }) : undefined
    const url = `/chat?session=${encodeURIComponent(id)}`
    entries.set(url, {
      url,
      domain: 'Past conversation',
      title: null,
      ...(output?.content ? { body: readableMemory(output.content, path).body } : {}),
      kind: 'conversation',
      referenceId: id,
    })
  }
  const result = [...entries.values()]
  messageSources.set(message, result)
  return result
}

/** One source projection for the answer footer and the conversation workspace. */
export function collectChatSources(messages: SourceMessage[]): ChatSourceBrowseEntry[] {
  const entries = new Map<string, ChatSourceBrowseEntry>()
  for (const message of messages) {
    for (const source of sourcesForMessage(message)) {
      const previous = entries.get(source.url)
      const gmail = source.gmail
        ? preferGmailPreview(previous?.gmail, source.gmail) : previous?.gmail
      entries.set(source.url, {
        ...source,
        title: source.title ?? previous?.title ?? null,
        ...((source.body ?? previous?.body) ? { body: source.body ?? previous?.body } : {}),
        ...(gmail ? { kind: 'gmail', gmail, title: gmail.subject } : {}),
      })
    }
  }
  return [...entries.values()]
}
