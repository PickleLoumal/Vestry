import { ArrowLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { cn } from '@/lib/utils'
import { Undo02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ReactNode } from 'react'
import { type MonthCaptionProps, useDayPicker } from 'react-day-picker'

export function VestryCalendarMonthHeader({
  currentMonth,
  onReturnToCurrentMonth,
  meta,
  labelClassName,
  calendarMonth: displayedMonth,
  displayIndex: DisplayIndex,
  className,
  ...props
}: MonthCaptionProps & {
  /** Month treated as “current” for the undo control. */
  currentMonth: Date
  /** Fires after navigating back to `currentMonth` (e.g. also select today). */
  onReturnToCurrentMonth?: () => void
  /** Optional trailing meta before month nav (e.g. month total). */
  meta?: ReactNode
  labelClassName?: string
}) {
  const { previousMonth, nextMonth, goToMonth } = useDayPicker()
  const displayedDate = displayedMonth.date
  const isViewingCurrentMonth =
    displayedDate.getFullYear() === currentMonth.getFullYear() &&
    displayedDate.getMonth() === currentMonth.getMonth()
  const navigationButtonClassName =
    'flex size-7 items-center justify-center rounded-md text-secondary-text transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50'

  return (
    <div
      {...props}
      className={cn(className, 'flex w-full items-center justify-between gap-3 pl-1')}
    >
      <span className={cn('select-none text-[12px] font-medium text-strong', labelClassName)}>
        {displayedDate.toLocaleDateString('en-US', { month: 'long', year: 'numeric' })}
      </span>
      <div className="ml-auto flex shrink-0 items-center gap-2">
        {meta ? <div className="text-[11px] tabular-nums text-muted-foreground">{meta}</div> : null}
        <div className="flex items-center gap-1" aria-label="Calendar month navigation">
          {!isViewingCurrentMonth ? (
            <button
              type="button"
              aria-label="Back to current month"
              onClick={() => {
                goToMonth(currentMonth)
                onReturnToCurrentMonth?.()
              }}
              className={navigationButtonClassName}
            >
              <HugeiconsIcon icon={Undo02Icon} size={12} strokeWidth={1.8} aria-hidden />
            </button>
          ) : null}
          <button
            type="button"
            aria-label="Previous month"
            disabled={!previousMonth}
            onClick={() => previousMonth && goToMonth(previousMonth)}
            className={navigationButtonClassName}
          >
            <HugeiconsIcon icon={ArrowLeft01Icon} size={14} strokeWidth={1.8} aria-hidden />
          </button>
          <button
            type="button"
            aria-label="Next month"
            disabled={!nextMonth}
            onClick={() => nextMonth && goToMonth(nextMonth)}
            className={navigationButtonClassName}
          >
            <HugeiconsIcon icon={ArrowRight01Icon} size={14} strokeWidth={1.8} aria-hidden />
          </button>
        </div>
      </div>
    </div>
  )
}
