import { cn } from '../../lib/utils'
import type { FactRow } from '@/shared/api/streaming'

interface FactSpanProps {
  fact: FactRow
  onSelect?: (factId: string) => void
  selected?: boolean
  className?: string
}

export const FactSpan = ({ fact, onSelect, selected = false, className }: FactSpanProps) => {
  return (
    <button
      type="button"
      data-fact-id={fact.id}
      onClick={() => onSelect?.(fact.id)}
      title={`${fact.label} · ${fact.source}`}
      className={cn(
        'inline rounded-sm text-zinc-900 tabular-nums underline decoration-zinc-300 underline-offset-2 transition-colors',
        'hover:decoration-zinc-700 focus-visible:outline-none focus-visible:decoration-zinc-900',
        selected && 'decoration-zinc-900',
        className
      )}
    >
      {fact.display_value}
    </button>
  )
}
