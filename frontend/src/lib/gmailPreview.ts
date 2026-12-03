export type GmailPreview = {
  id: string
  url?: string
  subject: string
  from: string
  to: string
  cc: string
  date: string
  body: { text: string; html: boolean }[]
  snippet: string
  attachments: { name: string; mediaType: string; size?: number; attachmentId?: string }[]
}

export type GmailAttachmentPreview = {
  messageId: string
  attachmentId?: string
  name: string
  mediaType: string
  sourceId?: string
  path?: string
  sha256?: string
  size?: number
}

const record = (value: unknown): Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown> : {}
const rows = (value: unknown) => Array.isArray(value) ? value.map(record) : []
const text = (value: unknown) => typeof value === 'string' ? value.trim() : ''

export function gmailMessages(output: unknown): Record<string, unknown>[] {
  const value = record(output)
  return [...rows(value.messages), ...rows(value.threads).flatMap(thread => rows(thread.messages)),
    ...rows(value.drafts).flatMap(draft => draft.message ? [record(draft.message)] : [])]
}

/** Native Gmail result URLs retain the message identity even without a body snapshot. */
export function gmailPreviewFromUrl(value: string, title?: string | null): GmailPreview | null {
  try {
    const url = new URL(value)
    if (url.protocol !== 'https:' || url.hostname !== 'mail.google.com') return null
    const match = url.hash.match(/^#(?:all|inbox|sent|drafts|trash|spam|starred)\/([^/?#]+)$/)
    if (!match) return null
    const id = decodeURIComponent(match[1])
    if (!/^[A-Za-z0-9_-]+$/.test(id)) return null
    return { id, url: url.href, subject: title || 'Email', from: '', to: '', cc: '', date: '', body: [], snippet: '', attachments: [] }
  } catch { return null }
}

function mailBody(part: Record<string, unknown>): GmailPreview['body'] {
  if (text(part.filename)) return []
  const content = text(record(part.body).content)
  const mime = text(part.mime_type).toLowerCase().split(';')[0]
  if (content && (mime === 'text/plain' || mime === 'text/html'))
    return [{ text: content, html: mime === 'text/html' }]
  const children = rows(part.parts).map(mailBody).filter(parts => parts.length > 0)
  // An alternative is another encoding of the same body, not another message.
  if (mime === 'multipart/alternative')
    return children.find(parts => parts.some(part => part.html)) ?? children[0] ?? []
  return children.flat()
}

function attachments(part: Record<string, unknown>): GmailPreview['attachments'] {
  const name = text(part.filename)
  const size = record(part.body).size
  return [...(name ? [{ name, mediaType: text(part.mime_type),
    attachmentId: text(record(part.body).attachment_id) || undefined,
    ...(typeof size === 'number' ? { size } : {}),
  }] : []), ...rows(part.parts).flatMap(attachments)]
}

export function gmailPreview(message: Record<string, unknown>): GmailPreview | null {
  const id = text(message.id)
  if (!id) return null
  const payload = record(message.payload)
  const readable = message.format === 'readable'
  const headers = new Map(rows(readable ? message.headers : payload.headers).map(header => [text(header.name).toLowerCase(), text(header.value)]))
  let url: string | undefined
  try {
    const parsed = new URL(text(message.url))
    if (parsed.protocol === 'https:' && parsed.hostname === 'mail.google.com') url = parsed.href
  } catch { /* A stored message can still be previewed without an external link. */ }
  return {
    id, url,
    subject: headers.has('subject') ? headers.get('subject') || 'No subject' : 'Email',
    from: headers.get('from') ?? '', to: headers.get('to') ?? '', cc: headers.get('cc') ?? '',
    date: headers.get('date') ?? '',
    body: readable ? rows(message.body).map(part => ({ text: text(part.text), html: false })) : mailBody(payload),
    snippet: text(message.snippet),
    attachments: readable ? rows(message.attachments).map(part => ({
      name: text(part.filename) || 'Attachment', mediaType: text(part.mime_type),
      attachmentId: text(part.attachment_id) || undefined,
      ...(typeof part.size === 'number' ? { size: part.size } : {}),
    })) : attachments(payload),
  }
}

/** A later search snapshot must not replace an already-read full body with a snippet. */
export function preferGmailPreview(previous: GmailPreview | undefined, next: GmailPreview): GmailPreview {
  if (!previous) return next
  if (previous.body.length > 0 && next.body.length === 0) return previous
  if (previous.body.length === 0 && next.body.length === 0 && previous.snippet && !next.snippet) return previous
  return next
}
