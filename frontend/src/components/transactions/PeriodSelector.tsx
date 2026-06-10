import { ChevronLeft, ChevronRight } from 'lucide-react'

import { cn } from '../../lib/utils'

export type Period = 'month' | 'this_year' | 'all' | 'custom'

/** Calendar month for `period === 'month'` (monthIndex 0–11). */
export type MonthCursor = { year: number; monthIndex: number }

export function shiftMonthCursor(cursor: MonthCursor, deltaMonths: number): MonthCursor {
  const d = new Date(cursor.year, cursor.monthIndex + deltaMonths, 1)
  return { year: d.getFullYear(), monthIndex: d.getMonth() }
}

interface PeriodSelectorProps {
  value: Period
  onChange: (period: Period) => void
  monthCursor: MonthCursor
  onMonthCursorChange: (next: MonthCursor) => void
  className?: string
}

export function PeriodSelector({
  value,
  onChange,
  monthCursor,
  onMonthCursorChange,
  className,
}: PeriodSelectorProps) {
  const monthLabel = new Date(monthCursor.year, monthCursor.monthIndex, 1).toLocaleDateString(
    'en-US',
    { month: 'short' }
  )

  const goMonth = (delta: number) => {
    onChange('month')
    onMonthCursorChange(shiftMonthCursor(monthCursor, delta))
  }

  const tabs: { value: Period; label: string }[] = [
    { value: 'this_year', label: 'this year' },
    { value: 'all', label: 'all time' },
    { value: 'custom', label: 'custom' },
  ]

  const controlText = 'text-[13px] font-medium tabular-nums'

  return (
    <div className={cn('flex flex-wrap select-none items-center gap-7 sm:gap-9', className)}>
      <div
        className={cn(
          'flex items-center gap-1',
          controlText,
          value === 'month' ? 'text-zinc-900' : 'text-zinc-400'
        )}
      >
        <button
          type="button"
          aria-label="Next month"
          onClick={() => goMonth(1)}
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-sm text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-900"
        >
          <ChevronLeft className="size-5" aria-hidden />
        </button>
        <button
          type="button"
          onClick={() => onChange('month')}
          className={cn(
            'px-1 text-left transition-colors hover:text-zinc-900',
            value === 'month' ? 'text-zinc-900' : 'text-zinc-500'
          )}
        >
          {monthLabel}
        </button>
        <button
          type="button"
          aria-label="Previous month"
          onClick={() => goMonth(-1)}
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-sm text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-900"
        >
          <ChevronRight className="size-5" aria-hidden />
        </button>
        <button
          type="button"
          onClick={() => onChange('month')}
          className={cn(
            'transition-colors hover:text-zinc-900',
            value === 'month' ? 'text-zinc-900' : 'text-zinc-500'
          )}
        >
          {monthCursor.year}
        </button>
      </div>

      {tabs.map((tab) => (
        <button
          key={tab.value}
          type="button"
          onClick={() => onChange(tab.value)}
          className={cn(
            'text-[13px] font-medium capitalize transition-colors duration-300',
            value === tab.value ? 'text-zinc-900' : 'text-zinc-400 hover:text-zinc-600'
          )}
        >
          {tab.label}
        </button>
      ))}
    </div>
  )
}
