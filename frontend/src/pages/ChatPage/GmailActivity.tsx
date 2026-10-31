import { Shimmer } from '@/components/ai-elements/shimmer'
import { PluginLogo } from '@/components/plugins/PluginLogo'
import { ChevronRightIcon } from '@/components/ui/Icons'
import { GMAIL_PRESENTATION, pluginActivityLabel } from '@/lib/pluginPresentation'
import { gmailMessages, gmailPreview, gmailPreviewFromUrl } from '@/lib/gmailPreview'
import { memo, useId, useState } from 'react'
import type { ReactNode } from 'react'
import { useChatScrollLayoutChange } from './ChatScrollLayoutContext'
import { CommentaryDisclosure } from './CommentaryDisclosure'
import { useChatSourcePreview } from './ChatCsvPreview'
import { GmailAttachmentButton } from './GmailAttachmentButton'
import type { ToolActivityDetails } from './types'

const record = (value: unknown): Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown> : {}
const rows = (value: unknown) => Array.isArray(value) ? value.map(record) : []
const text = (value: unknown) => typeof value === 'string' ? value.trim() : ''
const stringList = (value: unknown) => Array.isArray(value) ? value.map(text).filter(Boolean).join(', ') : ''
type Field = { label: string; value: string }

function fields(values: Record<string, unknown>): Field[] {
  return Object.entries(values).flatMap(([label, value]) => {
    const display = typeof value === 'number' ? value.toLocaleString() : text(value)
    return display ? [{ label, value: display }] : []
  })
}

function Metadata({ values }: { values: Field[] }) {
  return values.length > 0 ? (
    <dl className="flex min-w-0 flex-wrap gap-x-4 gap-y-1 text-subtle">
      {values.map(field => (
        <div key={field.label} className="flex min-w-0 items-baseline gap-2">
          <dt className="shrink-0">{field.label}</dt>
          <dd className="min-w-0 break-words [overflow-wrap:anywhere]">{field.value}</dd>
        </div>
      ))}
    </dl>
  ) : null
}

function attachmentNames(payload: Record<string, unknown>): string[] {
  const name = text(payload.filename)
  return [...(name ? [name] : []), ...rows(payload.parts).flatMap(attachmentNames)]
}

function messageDate(message: Record<string, unknown>, header: string): string {
  const timestamp = Number(message.internal_date)
  const date = message.internal_date && Number.isFinite(timestamp)
    ? new Date(timestamp) : new Date(header)
  return Number.isNaN(date.getTime()) ? header : date.toLocaleDateString(undefined, {
    year: 'numeric', month: 'short', day: 'numeric',
  })
}

function mailUrl(value: unknown): string | undefined {
  try {
    const url = new URL(text(value))
    return url.protocol === 'https:' && url.hostname === 'mail.google.com' ? url.href : undefined
  } catch {
    return undefined
  }
}

function MessageResult({ message }: { message: Record<string, unknown> }) {
  const openSource = useChatSourcePreview()
  const payload = record(message.payload)
  const headers = new Map(rows(payload.headers).map(header => [text(header.name).toLowerCase(), text(header.value)]))
  const subject = headers.has('subject') ? headers.get('subject') || 'No subject' : 'Email'
  const href = mailUrl(message.url)
  const gmail = gmailPreview(message) ?? (href ? gmailPreviewFromUrl(href, subject) : null)
  const outgoing = Array.isArray(message.label_ids)
    && message.label_ids.some(label => label === 'SENT' || label === 'DRAFT')
  const participantLabel = outgoing ? 'To' : 'From'
  const participant = headers.get(outgoing ? 'to' : 'from')
  const date = messageDate(message, headers.get('date') ?? '')
  const attachments = attachmentNames(payload).join(', ')
  return (
    <li className="flex min-w-0 items-center gap-3 overflow-hidden whitespace-nowrap">
      {openSource && gmail
        ? <button type="button" className="min-w-0 flex-[2] truncate text-left text-strong hover:underline"
            aria-label={`Preview ${subject}`} onClick={() => {
              openSource({ url: gmail.url ?? `gmail:${gmail.id}`, domain: 'Gmail', kind: 'gmail', title: gmail.subject, gmail })
            }}>{subject}</button>
        : <span className="min-w-0 flex-[2] truncate text-strong">{subject}</span>}
      {participant && <span className="min-w-0 flex-1 truncate text-subtle">
        <span className="sr-only">{participantLabel}: </span>{participant}
      </span>}
      {date && <span className="shrink-0 text-subtle">{date}</span>}
      {attachments && <span className="min-w-0 max-w-[25%] truncate text-subtle">
        <span className="sr-only">Attachments: </span>{attachments}
      </span>}
    </li>
  )
}

function fileSize(value: unknown): string {
  if (typeof value !== 'number' || value < 0) return ''
  if (value < 1024) return `${value} B`
  if (value < 1024 ** 2) return `${(value / 1024).toLocaleString(undefined, { maximumFractionDigits: 1 })} KB`
  return `${(value / 1024 ** 2).toLocaleString(undefined, { maximumFractionDigits: 1 })} MB`
}

/** Typed Gmail metadata owns the detail body; the generic evidence summary is not a result. */
const GmailDetails = memo(function GmailDetails({ toolName, details }: {
  toolName: string
  details: ToolActivityDetails
}) {
  const args = record(details.arguments)
  const output = record(details.output)
  const searching = toolName === 'gmail_search_emails' || toolName === 'gmail_search_email_ids'
  const criteria = searching ? [] : fields({
    Labels: stringList(args.label_names) || stringList(args.label_ids),
    To: args.to,
    Cc: args.cc,
    Bcc: args.bcc,
    'Add labels': stringList(args.add_label_names) || stringList(args.add_labels) || text(args.label_name),
    'Remove labels': stringList(args.remove_label_names) || stringList(args.remove_labels),
  })
  const messages = gmailMessages(output)
  // Identical subjects can belong to different emails; only message identity deduplicates.
  const uniqueMessages = [...new Map(messages.map((message, index) => [text(message.id) || `row:${index}`, message])).values()]
  const attachment = record(output.attachment)
  const attachmentName = text(attachment.filename) || text(args.filename) || 'Attachment'
  const profile = record(output.profile)
  const labels = rows(output.labels)
  const error = text(details.error) || text(record(details.error).message) || text(record(details.error).code)
    || (details.status === 'error' && details.summary !== 'Gmail source' ? text(details.summary) : '')
  const failures = rows(output.errors)
  const affectedCount = Array.isArray(output.affected_ids) ? output.affected_ids.length : 0
  const hasResults = uniqueMessages.length > 0 || Boolean(output.attachment) || Boolean(output.profile)
    || labels.length > 0 || affectedCount > 0
  return (
    <div className="vcw-activity-detail-rail vestry-type-normal space-y-3">
      {criteria.length > 0 && (
        <section aria-label="Request details" className="space-y-1">
          <div className="text-subtle">Request</div>
          <Metadata values={criteria} />
        </section>
      )}
      {hasResults && (
        <section aria-label="Results" className="space-y-2">
          {uniqueMessages.length > 0 && <ul className="space-y-3">
            {uniqueMessages.map((message, index) => <MessageResult key={text(message.id) || index} message={message} />)}
          </ul>}
          {output.attachment != null && <div className="flex min-w-0 items-center gap-2 whitespace-nowrap">
            <GmailAttachmentButton attachment={{
              name: attachmentName, mediaType: text(attachment.mime_type),
              messageId: text(attachment.message_id) || text(args.message_id),
              attachmentId: text(attachment.attachment_id) || text(args.attachment_id) || undefined,
              sourceId: text(attachment.source_id) || undefined,
              path: text(attachment.path) || undefined, sha256: text(attachment.sha256) || undefined,
              size: typeof attachment.size === 'number' ? attachment.size : undefined,
            }} />
            <span className="shrink-0 text-subtle">{fileSize(attachment.size)}</span>
          </div>}
          {output.profile != null && <div className="space-y-1">
            <div className="text-strong">{text(profile.email)}</div>
            <Metadata values={fields({ Emails: profile.messages_total, Threads: profile.threads_total })} />
          </div>}
          {labels.length > 0 && <ul className="space-y-2">
            {labels.map((label, index) => <li key={text(label.id) || index} className="space-y-1">
              <div className="text-strong">{text(label.name)}</div>
              <Metadata values={fields({ Emails: label.messages_total, Unread: label.messages_unread })} />
            </li>)}
          </ul>}
          {affectedCount > 0 && <div className="text-subtle">{affectedCount} {toolName === 'gmail_archive_emails' ? 'threads' : 'emails'} affected</div>}
        </section>
      )}
      {!hasResults && details.status === 'success' && searching && !output.partial && !output.next_page_token && failures.length === 0 && <p className="text-subtle">No matching emails</p>}
      {output.partial === true && <p className="text-subtle">Some results could not be retrieved.</p>}
      {(Boolean(output.next_page_token) || rows(output.threads).some(thread => thread.truncated)) && <p className="text-subtle">More results are available.</p>}
      {error && <p role="alert" className="break-words text-destructive">{error}</p>}
      {failures.map((failure, index) => <p role="alert" key={`${text(failure.id)}:${index}`} className="break-words text-destructive">
        {text(failure.code).replaceAll('_', ' ')}{text(failure.id) ? ` (${text(failure.id)})` : ''}
      </p>)}
    </div>
  )
})

export function GmailActivity({ toolName, details, isActive, leadingVisual }: {
  toolName: string
  details: ToolActivityDetails | null
  isActive: boolean
  leadingVisual?: ReactNode
}) {
  const [expanded, setExpanded] = useState(false)
  const panelId = useId()
  const layout = useChatScrollLayoutChange()
  const label = pluginActivityLabel(toolName, details?.status ?? (isActive ? 'running' : 'success'), details?.arguments, details?.output) ?? 'Gmail'
  const hasDetails = Boolean(details && (details.arguments || details.output || details.error))
  const contents = <>
    {leadingVisual ?? <PluginLogo plugin={GMAIL_PRESENTATION} size="mention" />}
    {isActive && details?.status !== 'success' && details?.status !== 'error'
      ? <Shimmer as="span" className="min-w-0 truncate" cadenced textSwapOnChange={false}>{label}</Shimmer>
      : <span className="min-w-0 truncate">{label}</span>}
    {hasDetails && <ChevronRightIcon className={`size-3 shrink-0 ${expanded ? 'rotate-90' : ''}`} />}
  </>
  return (
    <div className="vestry-type-normal flex min-w-0 flex-col" data-gmail-activity>
      {hasDetails ? <button
        type="button"
        className="vestry-type-normal flex min-w-0 items-center gap-1.5 text-left text-subtle"
        aria-label={label}
        aria-expanded={expanded}
        aria-controls={panelId}
        onClick={() => {
          layout.beginLayoutChange({ source: 'tool-row', action: expanded ? 'collapse' : 'expand', targetId: panelId, label })
          setExpanded(!expanded)
        }}
      >{contents}</button> : <div className="flex min-w-0 items-center gap-1.5 text-subtle">{contents}</div>}
      <CommentaryDisclosure id={panelId} open={expanded} onAnimationComplete={layout.finishLayoutChange}>
        {expanded && details && <GmailDetails toolName={toolName} details={details} />}
      </CommentaryDisclosure>
    </div>
  )
}
