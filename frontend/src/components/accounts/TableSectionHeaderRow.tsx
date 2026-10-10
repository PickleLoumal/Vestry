import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'

export interface TableSectionHeaderCell {
  key: string
  content?: ReactNode
  className?: string
}

export interface TableSectionHeaderRowProps {
  label: ReactNode
  expanded: boolean
  hasChildren: boolean
  onToggle: () => void
  trailingCells: TableSectionHeaderCell[]
  ariaLabel?: string
}

/**
 * Shared rounded section bar for financial tables. The first cell owns the
 * disclosure control; trailing cells keep the table's column grid intact.
 */
export function TableSectionHeaderRow({
  label,
  expanded,
  hasChildren,
  onToggle,
  trailingCells,
  ariaLabel,
}: TableSectionHeaderRowProps) {
  return (
    <tr className="text-sm">
      <td className="rounded-l-lg bg-muted/80 p-0 text-left">
        <button
          type="button"
          onClick={onToggle}
          disabled={!hasChildren}
          className="flex min-h-9 w-full items-center rounded-l-lg px-4 py-2 text-left transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-foreground/15 disabled:cursor-default disabled:hover:bg-transparent"
          aria-expanded={expanded}
          aria-label={ariaLabel}
        >
          <span className="text-sm font-normal text-strong">{label}</span>
        </button>
      </td>
      {trailingCells.map((cell, index) => (
        <td
          key={cell.key}
          className={cn(
            'bg-muted/80 px-3 py-2 text-right text-sm font-normal tabular-nums text-secondary-text',
            index === trailingCells.length - 1 && 'rounded-r-lg',
            cell.className
          )}
        >
          {cell.content}
        </td>
      ))}
    </tr>
  )
}
