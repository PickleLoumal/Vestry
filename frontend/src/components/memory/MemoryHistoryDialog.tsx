/**
 * MemoryHistoryDialog (PR D — optional drawer)
 *
 * Lazy-loads the supersede chain for a single memory id via
 * `useCuratedHistory`. The chain is returned chronologically (root → tip)
 * by the recursive CTE on the server, so we render it top-down with the
 * tip badged as "current" and earlier rows badged as "archived".
 *
 * Implemented as a Dialog because the codebase doesn't yet have a Sheet
 * primitive — semantics are the same: a focused inspector that closes
 * via overlay/Escape and doesn't navigate.
 */

import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { useCuratedHistory } from '@/hooks/useCuratedMemory'
import { UserApiError } from '@/lib/userClient'
import { cn } from '@/lib/utils'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { formatDistanceToNow, parseISO } from 'date-fns'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { normalizeMemoryMarkdown } from './memoryMarkdown'

export interface MemoryHistoryDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  memoryId: string | null
}

function formatTimestamp(iso?: string | null): string {
  if (!iso) return ''
  try {
    return formatDistanceToNow(parseISO(iso), { addSuffix: true })
  } catch {
    return iso
  }
}

function HistoryEntry({ entry, isTip }: { entry: CuratedMemoryItem; isTip: boolean }) {
  return (
    <li
      className={cn(
        'rounded-md border p-3 text-sm',
        isTip ? 'border-emerald-200 bg-emerald-50' : 'border-zinc-200 bg-zinc-50/50'
      )}
      data-testid="memory-history-entry"
    >
      <div className="mb-1.5 flex flex-wrap items-center gap-2">
        <span className="font-medium text-zinc-900">{entry.title}</span>
        {isTip ? (
          <Badge variant="outline" className="border-emerald-400 text-emerald-700">
            Current
          </Badge>
        ) : (
          <Badge variant="outline" className="border-zinc-400 text-zinc-600">
            Archived
          </Badge>
        )}
        <Badge variant="outline" className="text-[10px] uppercase tracking-wide">
          {entry.source}
        </Badge>
        <span className="ml-auto text-[11px] text-zinc-500">
          {formatTimestamp(entry.created_at)}
        </span>
      </div>
      <div className="prose prose-sm max-w-none text-zinc-800">
        <ReactMarkdown remarkPlugins={[remarkGfm]}>
          {normalizeMemoryMarkdown(entry.body)}
        </ReactMarkdown>
      </div>
      <div className="mt-2 flex flex-wrap gap-3 text-[11px] text-zinc-500">
        <span>id: {entry.id.slice(0, 8)}</span>
        <span>confidence: {(entry.confidence * 100).toFixed(0)}%</span>
        {entry.superseded_by ? (
          <span>→ superseded by {entry.superseded_by.toString().slice(0, 8)}</span>
        ) : null}
      </div>
    </li>
  )
}

export function MemoryHistoryDialog({ open, onOpenChange, memoryId }: MemoryHistoryDialogProps) {
  const history = useCuratedHistory(memoryId, { enabled: open && Boolean(memoryId) })
  const chain = history.data?.chain ?? []
  const tipId = chain.length > 0 ? chain[chain.length - 1].id : null

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="max-h-[80vh] max-w-2xl overflow-hidden"
        data-testid="memory-history-dialog"
      >
        <DialogHeader>
          <DialogTitle>Supersede chain</DialogTitle>
          <DialogDescription>
            {memoryId ? `Audit trail for ${memoryId.slice(0, 8)}` : ''}
          </DialogDescription>
        </DialogHeader>

        <div className="max-h-[60vh] overflow-y-auto pr-1">
          {history.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-20 w-full" />
              <Skeleton className="h-20 w-full" />
            </div>
          ) : history.error ? (
            <div className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-900">
              {history.error instanceof UserApiError
                ? history.error.message
                : 'Failed to load history.'}
            </div>
          ) : chain.length === 0 ? (
            <div className="rounded-md border border-dashed border-zinc-200 p-4 text-center text-sm text-zinc-500">
              No history available.
            </div>
          ) : (
            <ol className="space-y-2" data-testid="memory-history-list">
              {chain.map((entry) => (
                <HistoryEntry key={entry.id} entry={entry} isTip={entry.id === tipId} />
              ))}
            </ol>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
