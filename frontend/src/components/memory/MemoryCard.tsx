/**
 * MemoryCard (PR D)
 *
 * Visual representation of a single curated memory row. Pure presentation —
 * actions (edit, delete, history) bubble up via callbacks so the page can
 * keep dialog state.
 *
 * Bodies are rendered with `react-markdown` + `remark-gfm` so simple
 * formatting (bullets, bold, code) survives, but we deliberately do NOT
 * reuse the chat `<Markdown>` widget — it's tied to citation handling and
 * is overkill for short memory blurbs.
 */

import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardHeader } from '@/components/ui/Card'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { formatDistanceToNow, parseISO } from 'date-fns'
import { History as HistoryIcon, Pencil, Trash2 } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

export interface MemoryCardProps {
  memory: CuratedMemoryItem
  onEdit: (memory: CuratedMemoryItem) => void
  onDelete: (memory: CuratedMemoryItem) => void
  onShowHistory?: (memory: CuratedMemoryItem) => void
  className?: string
}

function relativeTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  try {
    return formatDistanceToNow(parseISO(iso), { addSuffix: true })
  } catch {
    return iso
  }
}

function confidenceTone(confidence: number): string {
  if (confidence >= 0.85) return 'border-emerald-200 bg-emerald-50 text-emerald-800'
  if (confidence >= 0.6) return 'border-zinc-200 bg-zinc-50 text-zinc-700'
  return 'border-amber-200 bg-amber-50 text-amber-900'
}

function sourceTone(source: string): string {
  if (source.startsWith('user_')) return 'border-blue-200 bg-blue-50 text-blue-800'
  if (source === 'dream') return 'border-violet-200 bg-violet-50 text-violet-800'
  return 'border-zinc-200 bg-zinc-50 text-zinc-700'
}

export function MemoryCard({
  memory,
  onEdit,
  onDelete,
  onShowHistory,
  className,
}: MemoryCardProps) {
  return (
    <Card className={cn('flex flex-col gap-2', className)} data-testid={`memory-card-${memory.id}`}>
      <CardHeader className="flex flex-row items-start justify-between gap-2 pb-2">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-2">
            <span className="truncate font-mono text-sm font-semibold text-zinc-900">
              {memory.title}
            </span>
            <Badge
              variant="outline"
              className={cn(
                'px-1.5 py-0 text-[10px] font-medium',
                confidenceTone(memory.confidence)
              )}
            >
              {(memory.confidence * 100).toFixed(0)}%
            </Badge>
            <Badge
              variant="outline"
              className={cn(
                'px-1.5 py-0 text-[10px] font-medium uppercase tracking-wide',
                sourceTone(memory.source)
              )}
            >
              {memory.source}
            </Badge>
          </div>
          <p className="mt-1 text-[11px] text-zinc-500">
            updated {relativeTime(memory.updated_at)}
            {memory.last_referenced_at
              ? ` · last referenced ${relativeTime(memory.last_referenced_at)}`
              : ''}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {onShowHistory ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-8 px-2"
              onClick={() => onShowHistory(memory)}
              data-testid={`memory-card-history-${memory.id}`}
            >
              <HistoryIcon className="size-4" />
            </Button>
          ) : null}
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-8 px-2"
            onClick={() => onEdit(memory)}
            data-testid={`memory-card-edit-${memory.id}`}
          >
            <Pencil className="size-4" />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-8 px-2 text-red-600 hover:bg-red-50 hover:text-red-700"
            onClick={() => onDelete(memory)}
            data-testid={`memory-card-delete-${memory.id}`}
          >
            <Trash2 className="size-4" />
          </Button>
        </div>
      </CardHeader>
      <CardContent className="prose prose-sm prose-zinc max-w-none pt-0 text-sm text-zinc-800">
        <ReactMarkdown remarkPlugins={[remarkGfm]}>{memory.body}</ReactMarkdown>
      </CardContent>
    </Card>
  )
}
