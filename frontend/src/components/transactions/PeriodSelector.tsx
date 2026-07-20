import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { cn } from '@/lib/utils'
import { Clock03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

export type Period = '3m' | '6m' | '30d' | 'mtd' | 'last_month' | 'ytd' | 'custom'

const PRESET_OPTIONS: readonly { value: Exclude<Period, 'custom'>; label: string }[] = [
  { value: '3m', label: '3M' },
  { value: '6m', label: '6M' },
  { value: '30d', label: '30d' },
  { value: 'mtd', label: 'MTD' },
  { value: 'last_month', label: 'Last month' },
  { value: 'ytd', label: 'YTD' },
]

interface PeriodSelectorProps {
  value: Period
  onChange: (period: Period) => void
  onCustomRequest: () => void
  /** Resolved YYYY-MM-DD bounds for the active period (preset or custom). */
  startDate?: string
  endDate?: string
  className?: string
  /** Accessible name for the control group. */
  'aria-label'?: string
}

function parseLocalYmd(ymd: string): Date {
  const [y, m, d] = ymd.split('-').map((x) => Number.parseInt(x, 10))
  return new Date(y, m - 1, d)
}

/** e.g. "Jun 01 - Jun 30" */
export function formatPeriodRangeLabel(startDate?: string, endDate?: string): string {
  if (!startDate || !endDate) return 'Select range'
  const fmt = (ymd: string) => {
    const date = parseLocalYmd(ymd)
    const month = date.toLocaleDateString('en-US', { month: 'short' })
    const day = date.getDate().toString().padStart(2, '0')
    return `${month} ${day}`
  }
  return `${fmt(startDate)} - ${fmt(endDate)}`
}

export function PeriodSelector({
  value,
  onChange,
  onCustomRequest,
  startDate,
  endDate,
  className,
  'aria-label': ariaLabel = 'Date range',
}: PeriodSelectorProps) {
  const rangeLabel = formatPeriodRangeLabel(startDate, endDate)

  return (
    <div
      className={cn('flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2', className)}
      role="group"
      aria-label={ariaLabel}
    >
      <button
        type="button"
        onClick={onCustomRequest}
        aria-label={`Custom date range: ${rangeLabel}`}
        aria-pressed={value === 'custom'}
        className={cn(
          // Fixed width so "Jun 01 - Jun 30" vs "Jun 19 - Jul 18" does not shift the toolbar.
          'inline-flex h-7 w-[8.5rem] shrink-0 items-center justify-between gap-1.5 rounded-[8px] border border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] transition-colors',
          'text-zinc-800 hover:bg-zinc-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
          value === 'custom' && 'bg-zinc-50'
        )}
      >
        <span className="min-w-0 flex-1 truncate text-left tabular-nums">{rangeLabel}</span>
        <HugeiconsIcon
          icon={ArrowDown01Icon}
          size={13}
          strokeWidth={1.7}
          className="shrink-0 text-zinc-400"
          aria-hidden
        />
      </button>

      <div className="flex min-w-0 items-center gap-1">
        <HugeiconsIcon
          icon={Clock03Icon}
          size={14}
          strokeWidth={1.7}
          className="mr-0.5 shrink-0 text-zinc-400"
          aria-hidden
        />
        {PRESET_OPTIONS.map((option) => {
          const active = value === option.value
          return (
            <button
              key={option.value}
              type="button"
              onClick={() => onChange(option.value)}
              aria-pressed={active}
              className={cn(
                'rounded-full px-2.5 py-1 text-[12px] font-medium tracking-[-0.01em] transition-colors',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
                active
                  ? 'bg-zinc-100 text-zinc-900'
                  : 'text-zinc-600 hover:text-zinc-900'
              )}
            >
              {option.label}
            </button>
          )
        })}
      </div>
    </div>
  )
}
