import { ArrowLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Calendar } from '@/components/ui/calendar'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { vestrySelectionMenuShellClassName } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { Undo02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import { type MonthCaptionProps, useDayPicker } from 'react-day-picker'

function dateKeyToLocalDate(value: string): Date | undefined {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  if (!match) return undefined
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
  return date.getFullYear() === Number(match[1]) &&
    date.getMonth() === Number(match[2]) - 1 &&
    date.getDate() === Number(match[3])
    ? date
    : undefined
}

function localDateToDateKey(date: Date) {
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, '0'),
    String(date.getDate()).padStart(2, '0'),
  ].join('-')
}

function dateKeyDisplayLabel(value: string) {
  const date = dateKeyToLocalDate(value)
  if (!date) return 'Select date'
  return new Intl.DateTimeFormat('en-US', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(date)
}

export function VestryDatePicker({
  value,
  minimumValue,
  onChange,
  ariaLabel = 'Select date',
}: {
  value: string
  minimumValue?: string
  onChange: (value: string) => void
  ariaLabel?: string
}) {
  const [open, setOpen] = useState(false)
  const selected = dateKeyToLocalDate(value)
  const minimumDate = minimumValue ? dateKeyToLocalDate(minimumValue) : undefined
  const currentMonth = minimumDate ?? new Date()
  const [calendarMonth, setCalendarMonth] = useState(selected ?? currentMonth)

  function CalendarMonthHeader({
    calendarMonth: displayedMonth,
    displayIndex: DisplayIndex,
    className,
    ...props
  }: MonthCaptionProps) {
    const { previousMonth, nextMonth, goToMonth } = useDayPicker()
    const displayedDate = displayedMonth.date
    const isViewingCurrentMonth =
      displayedDate.getFullYear() === currentMonth.getFullYear() &&
      displayedDate.getMonth() === currentMonth.getMonth()
    const navigationButtonClassName =
      'flex size-7 items-center justify-center rounded-md text-zinc-600 transition-colors hover:bg-zinc-100 hover:text-zinc-950 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50'

    return (
      <div
        {...props}
        className={cn(className, 'flex w-full items-center justify-between gap-3 pl-1')}
      >
        <span className="select-none text-[12px] font-medium text-zinc-800">
          {displayedDate.toLocaleDateString('en-US', { month: 'long', year: 'numeric' })}
        </span>
        <div
          className="ml-auto flex shrink-0 items-center gap-1"
          aria-label="Calendar month navigation"
        >
          {!isViewingCurrentMonth ? (
            <button
              type="button"
              aria-label="Back to current month"
              onClick={() => goToMonth(currentMonth)}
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
    )
  }

  return (
    <Popover
      open={open}
      onOpenChange={(nextOpen) => {
        if (nextOpen) setCalendarMonth(selected ?? currentMonth)
        setOpen(nextOpen)
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={ariaLabel}
          className="h-7 w-[7.75rem] shrink-0 rounded-[8px] border border-zinc-200 bg-white px-2 text-left text-[13px] tabular-nums text-zinc-900 transition-colors hover:bg-zinc-50 focus-visible:border-zinc-300 focus-visible:outline-none data-[state=open]:border-zinc-300 data-[state=open]:ring-2 data-[state=open]:ring-zinc-300/60"
        >
          {dateKeyDisplayLabel(value)}
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        side="bottom"
        sideOffset={6}
        className={cn(vestrySelectionMenuShellClassName, 'w-72 rounded-[14px] p-3')}
      >
        <div className="relative w-full">
          <Calendar
            mode="single"
            month={calendarMonth}
            onMonthChange={setCalendarMonth}
            selected={selected}
            disabled={minimumDate ? { before: minimumDate } : undefined}
            onSelect={(nextDate) => {
              if (!nextDate || (minimumDate && nextDate < minimumDate)) return
              onChange(localDateToDateKey(nextDate))
              setOpen(false)
            }}
            weekStartsOn={1}
            showOutsideDays
            fixedWeeks
            components={{ Nav: () => <></>, MonthCaption: CalendarMonthHeader }}
            className="w-full p-0 [--cell-size:2.25rem] [&_[data-day-highlight]]:size-6"
            classNames={{
              months: 'relative flex w-full flex-col',
              month: 'flex w-full flex-col gap-4',
              month_caption: 'flex h-[--cell-size] w-full items-center',
              weekdays: 'flex border-b border-zinc-200 pb-3',
              weekday: 'flex-1 select-none text-[12px] font-normal text-zinc-500',
              week: 'mt-1.5 flex h-[--cell-size] w-full',
            }}
          />
        </div>
      </PopoverContent>
    </Popover>
  )
}
