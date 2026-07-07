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

import { Card, CardContent, CardHeader } from '@/components/ui/Card'
import { SOFT_CARD_SURFACE_CLASS } from '@/components/ui/cardSurface'
import { cn } from '@/lib/utils'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { formatDistanceToNow, parseISO } from 'date-fns'
import type { KeyboardEvent } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { normalizeMemoryMarkdown } from './memoryMarkdown'

export interface MemoryCardProps {
  memory: CuratedMemoryItem
  onOpen?: (memory: CuratedMemoryItem) => void
  className?: string
}

export const MEMORY_CARD_SURFACE_CLASS = SOFT_CARD_SURFACE_CLASS

function relativeTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  try {
    return formatDistanceToNow(parseISO(iso), { addSuffix: true })
  } catch {
    return iso
  }
}

export function MemoryCard({ memory, onOpen, className }: MemoryCardProps) {
  const interactive = Boolean(onOpen)

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!onOpen) return
    if (event.key !== 'Enter' && event.key !== ' ') return
    event.preventDefault()
    onOpen(memory)
  }

  return (
    <Card
      className={cn(
        MEMORY_CARD_SURFACE_CLASS,
        interactive &&
          'cursor-pointer transition-[background-color,box-shadow,transform] hover:bg-zinc-50/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 active:scale-[0.995]',
        className
      )}
      data-testid={`memory-card-${memory.id}`}
      role={interactive ? 'button' : undefined}
      tabIndex={interactive ? 0 : undefined}
      onClick={onOpen ? () => onOpen(memory) : undefined}
      onKeyDown={handleKeyDown}
    >
      <CardHeader className="pb-2">
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 items-baseline gap-2">
            <span className="truncate text-sm font-semibold text-zinc-900">{memory.title}</span>
          </div>
          <p className="mt-1 text-[11px] text-zinc-500">{relativeTime(memory.created_at)}</p>
        </div>
      </CardHeader>
      <CardContent className="prose prose-sm prose-zinc max-w-none pt-0 text-sm text-zinc-800">
        <ReactMarkdown remarkPlugins={[remarkGfm]}>
          {normalizeMemoryMarkdown(memory.body)}
        </ReactMarkdown>
      </CardContent>
    </Card>
  )
}
