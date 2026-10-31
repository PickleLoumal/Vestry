import gmailLogo from '@/assets/plugin-icons/gmail.png'

export const GMAIL_PRESENTATION = { id: 'gmail', name: 'Gmail', logo: gmailLogo } as const

// Activity wording from Codex 26.1027.30824's Gmail activity labels.
const gmailActivities: Record<string, readonly [string, string]> = {
  get_profile: ['Getting profile', 'Got profile'],
  search_email_ids: ['Searching emails', 'Searched emails'],
  search_emails: ['Searching emails', 'Searched emails'],
  read_email: ['Reading emails', 'Read emails'],
  batch_read_email: ['Reading emails', 'Read emails'],
  read_email_thread: ['Reading email thread', 'Read email thread'],
  batch_read_email_threads: ['Reading email threads', 'Read email threads'],
  read_attachment: ['Reading attachment', 'Read attachment'],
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
  return toolName?.startsWith('gmail_') ? GMAIL_PRESENTATION : null
}

export function pluginActivityLabel(toolName: string | null | undefined, state: string) {
  if (!toolName || !pluginForTool(toolName)) return null
  const activity = gmailActivities[toolName.slice('gmail_'.length)]
  if (!activity) return null
  if (state === 'error') return `Failed to ${toolName.slice('gmail_'.length).replaceAll('_', ' ')}`
  if (state === 'success') return activity[1]
  if (state === 'running' || state === 'inProgress') return activity[0]
  return null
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
