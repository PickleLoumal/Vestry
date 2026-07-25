import { Button } from '@/components/ui/Button'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { Dialog, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { Delete02Icon, PencilEdit02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { formatDistanceToNow, parseISO } from 'date-fns'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { normalizeMemoryMarkdown } from './memoryMarkdown'

export interface MemoryDetailDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  memory: CuratedMemoryItem | null
  onEdit: (memory: CuratedMemoryItem) => void
  onDelete: (memory: CuratedMemoryItem) => void
}

function relativeTime(iso: string | null | undefined): string {
  if (!iso) return ''
  try {
    return formatDistanceToNow(parseISO(iso), { addSuffix: true })
  } catch {
    return iso
  }
}

export function MemoryDetailDialog({
  open,
  onOpenChange,
  memory,
  onEdit,
  onDelete,
}: MemoryDetailDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <VestryLightDialogContent
        className="max-h-[80vh] w-[min(92vw,672px)] overflow-hidden"
        data-testid="memory-detail-dialog"
      >
        <DialogHeader className="shrink-0 space-y-1.5 px-5 pb-3 pt-5 text-left">
          <DialogTitle className="text-[14px] font-medium leading-5 tracking-[-0.02em] text-zinc-950">
            {memory?.title ?? 'Memory'}
          </DialogTitle>
          <DialogDescription className="text-[13px] leading-5 text-zinc-500">
            {memory ? relativeTime(memory.created_at) : ''}
          </DialogDescription>
        </DialogHeader>

        <div className="max-h-[60vh] overflow-y-auto px-5 pb-4 pt-1">
          <div className="prose prose-sm prose-zinc max-w-none text-sm text-zinc-800">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>
              {normalizeMemoryMarkdown(memory?.body ?? '')}
            </ReactMarkdown>
          </div>
        </div>

        <div className="flex shrink-0 items-center justify-between px-5 py-3">
          <Button
            type="button"
            variant="destructive"
            size="sm"
            disabled={!memory}
            aria-label="Delete memory"
            onClick={() => {
              if (memory) onDelete(memory)
            }}
          >
            <HugeiconsIcon icon={Delete02Icon} size={14} strokeWidth={1.7} aria-hidden />
            Delete
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={!memory}
            aria-label="Edit memory"
            onClick={() => {
              if (memory) onEdit(memory)
            }}
          >
            <HugeiconsIcon icon={PencilEdit02Icon} size={14} strokeWidth={1.7} aria-hidden />
            Edit
          </Button>
        </div>
      </VestryLightDialogContent>
    </Dialog>
  )
}
