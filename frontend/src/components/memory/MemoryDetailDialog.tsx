import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { formatDistanceToNow, parseISO } from 'date-fns'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { normalizeMemoryMarkdown } from './memoryMarkdown'

export interface MemoryDetailDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  memory: CuratedMemoryItem | null
}

function relativeTime(iso: string | null | undefined): string {
  if (!iso) return ''
  try {
    return formatDistanceToNow(parseISO(iso), { addSuffix: true })
  } catch {
    return iso
  }
}

export function MemoryDetailDialog({ open, onOpenChange, memory }: MemoryDetailDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="max-h-[80vh] max-w-2xl overflow-hidden"
        data-testid="memory-detail-dialog"
      >
        <DialogHeader>
          <DialogTitle>{memory?.title ?? 'Memory'}</DialogTitle>
          <DialogDescription>{memory ? relativeTime(memory.created_at) : ''}</DialogDescription>
        </DialogHeader>

        <div className="max-h-[60vh] overflow-y-auto pr-1">
          <div className="prose prose-sm prose-zinc max-w-none text-sm text-zinc-800">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>
              {normalizeMemoryMarkdown(memory?.body ?? '')}
            </ReactMarkdown>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
