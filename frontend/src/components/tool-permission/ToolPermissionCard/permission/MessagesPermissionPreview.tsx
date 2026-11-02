import { PluginLogo } from '@/components/plugins/PluginLogo'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import { MESSAGES_PRESENTATION } from '@/lib/pluginPresentation'
import { useEffect, useState } from 'react'
import { userClient } from '@/lib/userClient'
import type { PermissionCardProps } from '../types'

const strings = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
const field =
  'w-full rounded-lg border border-token-border bg-token-main-surface-primary px-3 py-2 text-sm text-token-foreground disabled:opacity-60'

/** Approval owns the exact message fields that will be sent, not a second send operation. */
export function MessagesPermissionPreview({ permission, onDecision }: PermissionCardProps) {
  const args = permission.arguments ?? {}
  const isSend = permission.toolName === 'messages_send_message'
  const [message, setMessage] = useState(typeof args.text === 'string' ? args.text : '')
  const [recipients, setRecipients] = useState(strings(args.recipients).join(', '))
  const [attachments, setAttachments] = useState(strings(args.attachments))
  const [alwaysAllow, setAlwaysAllow] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const isPending = permission.status === 'pending' && onDecision != null
  const [readScope, setReadScope] = useState<Array<{
    chat_guid: string
    display_name: string
  }> | null>(null)
  const [selectedChats, setSelectedChats] = useState<string[]>([])
  const [scopeError, setScopeError] = useState<string | null>(null)
  const [scopeAttempt, setScopeAttempt] = useState(0)
  const isBodyRead = [
    'messages_read_messages',
    'messages_search_messages',
    'messages_read_image',
  ].includes(permission.toolName)
  const requiresChatScope = ['messages_read_messages', 'messages_read_image'].includes(
    permission.toolName
  )
  useEffect(() => {
    if (!isPending) return
    const controller = new AbortController()
    setReadScope(null)
    setScopeError(null)
    void userClient
      .get<{ chats: Array<{ chat_guid: string; display_name: string }> }>(
        `/plugins/messages/approvals/${encodeURIComponent(permission.callId)}`,
        { signal: controller.signal }
      )
      .then(
        (result) => {
          if (controller.signal.aborted) return
          setReadScope(result.chats)
          setSelectedChats(result.chats.map((chat) => chat.chat_guid))
        },
        (cause) => {
          if (!controller.signal.aborted)
            setScopeError(
              cause instanceof Error ? cause.message : 'Could not load the requested conversations.'
            )
        }
      )
    return () => controller.abort()
  }, [permission.callId, isPending, isSend, scopeAttempt])
  const recipientValues = recipients
    .split(/[,\n]/)
    .map((value) => value.trim())
    .filter(Boolean)
  const messageLength = Array.from(message).length
  const sendLimitError =
    messageLength > 10000
      ? 'Messages can contain up to 10,000 characters.'
      : recipientValues.length > 20
        ? 'Choose at most 20 recipients.'
        : attachments.length > 10
          ? 'Choose at most 10 attachments.'
          : null
  const canSend = isSend
    ? !sendLimitError &&
      (message.length > 0 || attachments.length > 0) &&
      (Boolean(args.chat_guid) || recipientValues.length > 0)
    : readScope !== null && (!requiresChatScope || readScope.length === 0 || selectedChats.length > 0)
  async function decide(approved: boolean) {
    if (!onDecision || pending) return
    setPending(true)
    setError(null)
    try {
      const answers: Record<string, string> = { mode: alwaysAllow ? 'alwaysAllow' : 'once' }
      if (isBodyRead && approved) answers.read_chat_guids = JSON.stringify(selectedChats)
      if (isSend && approved) {
        answers.text = message
        answers.attachments = JSON.stringify(attachments)
        if (!args.chat_guid) answers.recipients = JSON.stringify(recipientValues)
      }
      await onDecision(permission.callId, approved, approved ? answers : undefined)
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : 'Could not submit this decision. Please try again.'
      )
    } finally {
      setPending(false)
    }
  }
  return (
    <VestryCard className="overflow-hidden text-sm" aria-label="Messages approval">
      <div className="flex items-center gap-2 border-b border-token-border px-4 py-3">
        <PluginLogo plugin={MESSAGES_PRESENTATION} size="mention" />
        <span className="font-medium">
          {isSend ? 'Review message before sending' : 'Allow Messages access'}
        </span>
        {!isPending && (
          <span className="ml-auto text-token-text-secondary">
            {permission.status === 'allowed'
              ? 'Allowed'
              : permission.status === 'denied'
                ? 'Declined'
                : 'Completed'}
          </span>
        )}
      </div>
      <div className="space-y-3 px-4 py-3">
        {permission.reason && (
          <p className="whitespace-pre-wrap text-token-text-secondary">{permission.reason}</p>
        )}
        {!isSend && isPending && (
          <div className="space-y-2">
            {readScope === null && !scopeError && (
              <p className="text-token-text-secondary">Loading requested conversations…</p>
            )}
            {scopeError && (
              <p role="alert">
                {scopeError}{' '}
                <button
                  type="button"
                  className="underline"
                  onClick={() => setScopeAttempt((value) => value + 1)}
                >
                  Retry
                </button>
              </p>
            )}
            {readScope?.map((chat) => (
              <label key={chat.chat_guid} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  aria-label={`Read ${chat.display_name}`}
                  checked={selectedChats.includes(chat.chat_guid)}
                  disabled={pending}
                  onChange={(event) =>
                    setSelectedChats((current) =>
                      event.target.checked
                        ? [...current, chat.chat_guid]
                        : current.filter((guid) => guid !== chat.chat_guid)
                    )
                  }
                />
                <span>{chat.display_name}</span>
              </label>
            ))}
          </div>
        )}
        {isSend && (
          <>
            {typeof args.chat_guid === 'string' ? (
              <p className="text-token-text-secondary">
                Conversation:{' '}
                {readScope?.find((chat) => chat.chat_guid === args.chat_guid)?.display_name ||
                  args.chat_guid.split(';').at(-1) ||
                  args.chat_guid}
              </p>
            ) : (
              <label className="block space-y-1">
                <span>Recipients</span>
                <input
                  className={field}
                  aria-label="Message recipients"
                  disabled={!isPending || pending}
                  value={recipients}
                  onChange={(event) => setRecipients(event.target.value)}
                />
                <span className="text-xs text-token-text-secondary">
                  Separate recipients with commas.
                </span>
              </label>
            )}
            <label className="block space-y-1">
              <span>Message</span>
              <textarea
                className={`${field} min-h-24 resize-y`}
                aria-label="Message text"
                disabled={!isPending || pending}
                value={message}
                onChange={(event) => setMessage(event.target.value)}
              />
            </label>
            {attachments.length > 0 && (
              <ul className="space-y-1" aria-label="Attachments to send">
                {attachments.map((attachment, index) => (
                  <li
                    key={`${attachment}:${index}`}
                    className="flex items-center justify-between gap-2"
                  >
                    <span className="min-w-0 truncate">
                      {attachment.split('/').at(-1) || attachment}
                    </span>
                    {isPending && (
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        disabled={pending}
                        aria-label={`Remove attachment ${attachment.split('/').at(-1) || attachment}`}
                        onClick={() =>
                          setAttachments(attachments.filter((_, candidate) => candidate !== index))
                        }
                      >
                        Remove
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
        {isSend && (
          <p className="text-xs text-token-text-secondary">
            {messageLength.toLocaleString()} / 10,000 characters
          </p>
        )}
        {isSend && sendLimitError && (
          <p role="alert" className="text-destructive">
            {sendLimitError}
          </p>
        )}
        {isPending && (isSend || (readScope?.length ?? 0) > 0) && (
          <label className="flex items-start gap-2">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={alwaysAllow}
              disabled={pending}
              onChange={(event) => setAlwaysAllow(event.target.checked)}
            />
            <span>
              {isSend
                ? 'Always allow sending to these conversations'
                : 'Always allow reading these conversations'}
              <span className="mt-1 block text-xs text-token-text-secondary">
                {isSend
                  ? 'Future messages to these conversations will not require message or recipient confirmation.'
                  : 'This applies only to the conversations in this request.'}
              </span>
            </span>
          </label>
        )}
        {error && (
          <p role="alert" className="text-destructive">
            {error}
          </p>
        )}
      </div>
      {isPending && (
        <div className="flex justify-end gap-2 border-t border-token-border px-4 py-3">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={pending}
            onClick={() => void decide(false)}
          >
            Decline
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={pending || !canSend}
            onClick={() => void decide(true)}
          >
            {isSend ? 'Send message' : alwaysAllow ? 'Always allow' : 'Allow once'}
          </Button>
        </div>
      )}
    </VestryCard>
  )
}
