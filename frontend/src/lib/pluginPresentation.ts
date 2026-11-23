import gmailLogo from '@/assets/plugin-icons/gmail.png'
import messagesLogo from '@/assets/plugin-icons/messages.png'

export const GMAIL_PRESENTATION = { id: 'gmail', name: 'Gmail', logo: gmailLogo } as const
export const MESSAGES_PRESENTATION = { id: 'messages', name: 'Messages', logo: messagesLogo } as const

// Codex-style activity labels, aligned with the actual Vestry operation.
const gmailActivities: Record<string, readonly [string, string]> = {
  get_profile: ['Getting profile', 'Got profile'],
  search_email_ids: ['Searching emails', 'Searched emails'],
  search_emails: ['Searching emails', 'Searched emails'],
  read_email: ['Reading emails', 'Read emails'],
  batch_read_email: ['Reading emails', 'Read emails'],
  read_email_thread: ['Reading email thread', 'Read email thread'],
  batch_read_email_threads: ['Reading email threads', 'Read email threads'],
  read_attachment: ['Getting attachment', 'Got attachment'],
  list_labels: ['Listing labels', 'Listed labels'],
  create_label: ['Creating label', 'Created label'],
  apply_labels_to_emails: ['Applying labels to emails', 'Applied labels to emails'],
  batch_modify_email: ['Updating email labels', 'Updated email labels'],
  bulk_label_matching_emails: ['Labeling matching emails', 'Labeled matching emails'],
  archive_emails: ['Archiving emails', 'Archived emails'],
  delete_emails: ['Deleting emails', 'Deleted emails'],
  list_drafts: ['Listing drafts', 'Listed drafts'],
  create_draft: ['Creating draft', 'Created draft'],
  update_draft: ['Updating draft', 'Updated draft'],
  send_draft: ['Sending draft', 'Sent draft'],
  send_email: ['Sending email', 'Sent email'],
  forward_emails: ['Forwarding emails', 'Forwarded emails'],
}

export function pluginForTool(toolName: string | null | undefined) {
  if (toolName?.startsWith('messages_')) return MESSAGES_PRESENTATION
  return toolName?.startsWith('gmail_') ? GMAIL_PRESENTATION : null
}

const record = (value: unknown): Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {}
const text = (value: unknown): string => typeof value === 'string' ? value.trim() : ''
const strings = (value: unknown): string[] => Array.isArray(value)
  ? value.flatMap(item => text(item) ? [text(item)] : [])
  : []

function activityContext(operation: string, argumentsValue: unknown, outputValue: unknown): string {
  const args = record(argumentsValue)
  const output = record(outputValue)
  let context = ''
  switch (operation) {
    case 'read_attachment':
      context = text(record(output.attachment).filename) || text(args.filename)
      break
    case 'search_email_ids':
    case 'search_emails':
    case 'bulk_label_matching_emails':
      context = text(args.query)
      break
    case 'create_label':
      context = text(args.name)
      break
    case 'list_labels':
      context = strings(args.label_names).join(', ')
      break
    case 'apply_labels_to_emails':
      context = [...strings(args.add_label_names), ...strings(args.remove_label_names)].join(', ')
      break
    case 'forward_emails':
      context = text(args.to)
      break
    default:
      // Codex's batch_read_email label does not concatenate returned message subjects.
      context = text(args.subject)
  }
  return context.replace(/\s+/g, ' ').trim()
}

export function pluginActivityLabel(
  toolName: string | null | undefined,
  state: string,
  argumentsValue?: unknown,
  outputValue?: unknown,
) {
  if (!toolName || !pluginForTool(toolName)) return null
  const isMessages = toolName.startsWith('messages_')
  const operation = toolName.slice(isMessages ? 'messages_'.length : 'gmail_'.length)
  const messageActivities: Record<string, readonly [string, string]> = {
    find_chats: ['Finding conversations', 'Found conversations'],
    read_messages: ['Reading messages', 'Read messages'],
    search_messages: ['Searching messages', 'Searched messages'],
    count_message_activity: ['Counting messages', 'Counted messages'],
    read_image: ['Reading message image', 'Read message image'],
    send_message: ['Sending message', 'Sent message'],
  }
  const activity = (isMessages ? messageActivities : gmailActivities)[operation]
  if (!activity) return null
  const recovery = record(record(outputValue).recovery)
  if (state === 'error' && recovery.code === 'search_required')
    return `${isMessages ? 'Messages' : 'Gmail'} tool was not active`
  const label = state === 'error'
    ? `Failed to ${operation === 'read_attachment' ? 'get attachment' : operation.replaceAll('_', ' ')}`
    : state === 'success' ? activity[1]
    : state === 'running' || state === 'inProgress' ? activity[0] : null
  // Codex's Gmail formatter (Gn/M) limits invocation context to 40 characters.
  const normalized = isMessages
    ? text(record(argumentsValue).text) || strings(record(argumentsValue).participants).join(', ')
    : activityContext(operation, argumentsValue, outputValue)
  const preview = normalized.length > 40 ? `${normalized.slice(0, 39).trimEnd()}…` : normalized
  return label && preview ? `${label} "${preview}"` : label
}

export function pluginForSource(source: string) {
  try {
    const url = new URL(source.includes('://') ? source : `https://${source}`)
    return ['http:', 'https:'].includes(url.protocol) && url.hostname === 'mail.google.com'
      ? GMAIL_PRESENTATION
      : null
  } catch {
    return null
  }
}
