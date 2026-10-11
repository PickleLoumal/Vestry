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
 * Section header within a HoldingsTable. The first cell owns the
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
    <tr className="vestry-holdings-row vestry-holdings-section">
      <th scope="row" data-align="left">
        <button
          type="button"
          onClick={onToggle}
          disabled={!hasChildren}
          className="flex w-full items-center rounded-sm text-left transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-foreground/15 disabled:cursor-default"
          aria-expanded={expanded}
          aria-label={ariaLabel}
        >
          {label}
        </button>
      </th>
      {trailingCells.map((cell) => (
        <td key={cell.key} className={cn('text-right tabular-nums', cell.className)}>
          <span className="text-muted-foreground">{cell.content}</span>
        </td>
      ))}
    </tr>
  )
}
