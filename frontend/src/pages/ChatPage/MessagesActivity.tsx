import { Shimmer } from '@/components/ai-elements/shimmer'
import { PluginLogo } from '@/components/plugins/PluginLogo'
import { ChevronRightIcon } from '@/components/ui/Icons'
import { MESSAGES_PRESENTATION, pluginActivityLabel } from '@/lib/pluginPresentation'
import { getActiveProfileTimezone } from '@/shared/profileTimezone'
import { type ReactNode, useEffect, useId, useState } from 'react'
import { customFetchBlob } from '@/shared/api/fetcher'
import { Button } from '@/components/ui/Button'
import { useChatScrollLayoutChange } from './ChatScrollLayoutContext'
import { CommentaryDisclosure } from './CommentaryDisclosure'
import type { ToolActivityDetails } from './types'

const record = (value: unknown): Record<string, unknown> =>
  value != null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
const rows = (value: unknown) => (Array.isArray(value) ? value.map(record) : [])
const text = (value: unknown) => (typeof value === 'string' ? value : '')
const count = (value: unknown) => (typeof value === 'number' ? value.toLocaleString() : '')
function dateLabel(value: unknown) {
  const valueText = text(value)
  const date = new Date(valueText)
  return Number.isNaN(date.getTime())
    ? valueText
    : date.toLocaleString(undefined, {
        timeZone: getActiveProfileTimezone(),
        dateStyle: 'medium',
        timeStyle: 'short',
      })
}

function MessagesImagePreview({
  contentHref,
  sha256,
  byteLength,
}: {
  contentHref: string
  sha256: string
  byteLength: number
}) {
  const [url, setUrl] = useState<string | null>(null)
  const [error, setError] = useState(false)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let objectUrl: string | null = null
    setUrl(null)
    setError(false)
    void customFetchBlob(contentHref, { sha256, byteLength }, {}, controller.signal).then(
      (blob) => {
        if (controller.signal.aborted) return
        objectUrl = URL.createObjectURL(blob)
        setUrl(objectUrl)
      },
      () => {
        if (!controller.signal.aborted) setError(true)
      }
    )
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [contentHref, sha256, byteLength, attempt])
  if (error)
    return (
      <div role="alert" className="text-subtle">
        Could not load this message image.{' '}
        <Button variant="ghost" size="sm" onClick={() => setAttempt((value) => value + 1)}>
          Retry image
        </Button>
      </div>
    )
  return url ? (
    <img
      src={url}
      alt="Message attachment"
      className="max-h-80 max-w-full rounded-lg object-contain"
    />
  ) : (
    <p className="text-subtle">Loading message image…</p>
  )
}

export function MessagesDetails({
  toolName,
  details,
}: { toolName: string; details: ToolActivityDetails }) {
  const output = record(details.output)
  const messages = rows(output.messages)
  const chats = rows(output.chats)
  const senders = new Map(
    rows(output.senders).map((sender) => [
      text(sender.local_ref),
      text(sender.name) || text(sender.handle),
    ])
  )
  const chatNames = new Map(chats.map((chat) => [text(chat.local_ref), text(chat.display_name)]))
  const overall = record(output.overall_activity)
  const image = record(output.image)
  const isSearch = toolName === 'messages_search_messages'
  const isRead = toolName === 'messages_read_messages'
  const isFind = toolName === 'messages_find_chats'
  const more = Boolean(output.next_cursor || output.has_more)
  const error =
    text(details.error) ||
    text(record(details.error).message) ||
    text(record(details.error).code) ||
    (details.status === 'error' ? text(details.summary) : '')
  return (
    <div className="vcw-activity-detail-rail vestry-type-normal space-y-3">
      {messages.length > 0 && (
        <ul className="space-y-3" aria-label="Message results">
          {messages.map((message, index) => (
            <li key={`${text(message.date)}:${index}`} className="space-y-1">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-subtle">
                <span className="text-strong">
                  {message.sender === 'me'
                    ? 'You'
                    : senders.get(text(message.sender)) || 'Unknown sender'}
                </span>
                {chatNames.get(text(message.chat)) && (
                  <span>{chatNames.get(text(message.chat))}</span>
                )}
                <time dateTime={text(message.date)}>{dateLabel(message.date)}</time>
                {message.is_unread === true && <span>Unread</span>}
              </div>
              {text(message.body) && (
                <p className="whitespace-pre-wrap break-words text-strong">{text(message.body)}</p>
              )}
              {rows(message.attachments).length > 0 && (
                <ul className="text-subtle" aria-label="Message attachments">
                  {rows(message.attachments).map((attachment, attachmentIndex) => (
                    <li key={text(attachment.id) || attachmentIndex}>
                      {text(attachment.filename) || 'Attachment'}
                      {text(attachment.mime_type) ? ` · ${text(attachment.mime_type)}` : ''}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
      {isFind && chats.length > 0 && (
        <ul className="space-y-2" aria-label="Conversations">
          {chats.map((chat, index) => (
            <li
              key={text(chat.chat_guid) || index}
              className="flex flex-wrap items-baseline gap-x-3 gap-y-1"
            >
              <span className="text-strong">{text(chat.display_name) || 'Conversation'}</span>
              <span className="text-subtle">{text(chat.service)}</span>
              {text(chat.last_message_date) && (
                <time className="text-subtle" dateTime={text(chat.last_message_date)}>
                  {dateLabel(chat.last_message_date)}
                </time>
              )}
              {typeof chat.unread_count === 'number' && chat.unread_count > 0 && (
                <span className="text-subtle">{count(chat.unread_count)} unread</span>
              )}
            </li>
          ))}
        </ul>
      )}
      {toolName === 'messages_count_message_activity' && (
        <>
          {typeof overall.total === 'number' && (
            <dl className="flex flex-wrap gap-x-5 gap-y-1">
              {[
                ['Messages', overall.total],
                ['Sent', overall.sent],
                ['Received', overall.received],
              ].map(([label, value]) => (
                <div key={String(label)} className="flex gap-2">
                  <dt className="text-subtle">{String(label)}</dt>
                  <dd className="text-strong tabular-nums">{count(value)}</dd>
                </div>
              ))}
            </dl>
          )}
          {chats.length > 0 && (
            <ul className="space-y-2">
              {chats.map((chat, index) => (
                <li key={text(chat.chat_guid) || index} className="flex flex-wrap gap-x-3">
                  <span className="text-strong">{text(chat.display_name) || 'Conversation'}</span>
                  <span className="text-subtle">
                    {count(chat.total)} messages · {count(chat.sent)} sent · {count(chat.received)}{' '}
                    received
                  </span>
                </li>
              ))}
            </ul>
          )}
          {text(output.time_zone) && (
            <p className="text-subtle">Time zone: {text(output.time_zone)}</p>
          )}
        </>
      )}
      {toolName === 'messages_read_image' &&
        text(image.content_href) &&
        text(image.sha256) &&
        typeof image.byte_length === 'number' && (
          <MessagesImagePreview
            contentHref={text(image.content_href)}
            sha256={text(image.sha256)}
            byteLength={image.byte_length}
          />
        )}
      {output.permission_filtered === true && (
        <p className="text-subtle">
          {text(output.permission_filter_message) ||
            'Some conversations were omitted because reading was not approved.'}
        </p>
      )}
      {text(output.message) && (
        <p className="whitespace-pre-wrap text-subtle">{text(output.message)}</p>
      )}
      {details.status === 'success' &&
        !messages.length &&
        !chats.length &&
        (isSearch || isRead || isFind) &&
        !more &&
        !output.permission_filtered &&
        !output.message && (
          <p className="text-subtle">
            {isFind ? 'No matching conversations' : 'No matching messages'}
          </p>
        )}
      {more && <p className="text-subtle">More results are available.</p>}
      {error && (
        <p role="alert" className="break-words text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}

export function MessagesActivity({
  toolName,
  details,
  isActive,
  leadingVisual,
}: {
  toolName: string
  details: ToolActivityDetails | null
  isActive: boolean
  leadingVisual?: ReactNode
}) {
  const [expanded, setExpanded] = useState(false)
  const panelId = useId()
  const layout = useChatScrollLayoutChange()
  const label =
    pluginActivityLabel(
      toolName,
      details?.status ?? (isActive ? 'running' : 'success'),
      details?.arguments,
      details?.output
    ) ?? 'Messages'
  const hasDetails = Boolean(details && (details.output || details.error))
  const content = (
    <>
      {leadingVisual ?? <PluginLogo plugin={MESSAGES_PRESENTATION} size="mention" />}
      {isActive && details?.status !== 'success' && details?.status !== 'error' ? (
        <Shimmer as="span" className="min-w-0 truncate" cadenced textSwapOnChange={false}>
          {label}
        </Shimmer>
      ) : (
        <span className="min-w-0 truncate">{label}</span>
      )}
      {hasDetails && (
        <ChevronRightIcon className={`size-3 shrink-0 ${expanded ? 'rotate-90' : ''}`} />
      )}
    </>
  )
  return (
    <div className="vestry-type-normal flex min-w-0 flex-col" data-messages-activity>
      {hasDetails ? (
        <button
          type="button"
          className="vestry-type-normal flex min-w-0 items-center gap-1.5 text-left text-subtle"
          aria-label={label}
          aria-expanded={expanded}
          aria-controls={panelId}
          onClick={() => {
            layout.beginLayoutChange({
              source: 'tool-row',
              action: expanded ? 'collapse' : 'expand',
              targetId: panelId,
              label,
            })
            setExpanded(!expanded)
          }}
        >
          {content}
        </button>
      ) : (
        <div className="flex min-w-0 items-center gap-1.5 text-subtle">{content}</div>
      )}
      <CommentaryDisclosure
        id={panelId}
        open={expanded}
        onAnimationComplete={layout.finishLayoutChange}
      >
        {expanded && details && <MessagesDetails toolName={toolName} details={details} />}
      </CommentaryDisclosure>
    </div>
  )
}
