import { WorkspaceIcon, workspaceFileIcon } from '@/components/chat-workspace/WorkspaceChrome'
import { RunningSpinner } from '@/components/ui/spinner'
import type { GmailAttachmentPreview } from '@/lib/gmailPreview'
import { useState } from 'react'
import { toast } from 'sonner'
import { useGmailAttachmentPreview } from './ChatCsvPreview'

export function GmailAttachmentButton({ attachment }: { attachment: GmailAttachmentPreview }) {
  const open = useGmailAttachmentPreview()
  const [loading, setLoading] = useState(false)
  const icon = workspaceFileIcon(attachment)
  const content = <>
    {loading ? <RunningSpinner className="size-4 shrink-0" /> :
      <WorkspaceIcon name={icon} className={`size-4 shrink-0${icon === 'pdf' ? ' scale-125' : ''}`} />}
    <span className="min-w-0 truncate">{attachment.name}</span>
  </>
  if (!open) return <span className="flex min-w-0 items-center gap-1.5">{content}</span>
  return <button type="button" disabled={loading} title={attachment.name}
    aria-label={`Preview ${attachment.name}`}
    className="flex min-w-0 items-center gap-1.5 text-left text-strong hover:underline underline-offset-4 disabled:cursor-wait"
    onClick={async () => {
      setLoading(true)
      try { await open(attachment) }
      catch (error) { toast.error(error instanceof Error ? error.message : 'Could not open attachment.') }
      finally { setLoading(false) }
    }}>{content}</button>
}
