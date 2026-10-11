import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'
import { MetricCard } from './MetricCard'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'
import './holdings-table.css'

/** Presentation port of the local Wealthsimple HoldingsTable; callers own data and state. */
export function HoldingsTable({
  label,
  children,
  className,
  stickyHeaders = false,
}: {
  label: string
  children: ReactNode
  className?: string
  stickyHeaders?: boolean
}) {
  return (
    <MetricCard
      className={cn(
        'vestry-holdings vestry-data-table',
        stickyHeaders && 'vestry-holdings-sticky',
        OVERVIEW_OUTER_CARD_SHADOW_CLASS,
        className
      )}
      contentClassName="p-0"
    >
      <section
        className="vestry-holdings-scroll scrollbar-hide"
        aria-label={`${label}, scroll horizontally on smaller screens`}
        // biome-ignore lint/a11y/noNoninteractiveTabindex: Keyboard users focus this overflow region to scroll the table with arrow keys.
        tabIndex={0}
      >
        <table className="vestry-holdings-table" aria-label={label}>
          {children}
        </table>
      </section>
    </MetricCard>
  )
}
