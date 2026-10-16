import { VestryCalendarMonthHeader } from '@/components/ui/VestryCalendarMonthHeader'
import {
  Calendar,
  calendarEnlargedClassName,
  calendarEnlargedClassNames,
} from '@/components/ui/calendar'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { vestrySelectionMenuShellClassName } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { type ReactNode, useState } from 'react'
import type { MonthCaptionProps } from 'react-day-picker'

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
  maximumValue,
  onChange,
  ariaLabel = 'Select date',
  disabled = false,
  trigger,
  triggerClassName,
}: {
  value: string
  minimumValue?: string
  maximumValue?: string
  onChange: (value: string) => void
  ariaLabel?: string
  disabled?: boolean
  trigger?: ReactNode
  triggerClassName?: string
}) {
  const [open, setOpen] = useState(false)
  const selected = dateKeyToLocalDate(value)
  const minimumDate = minimumValue ? dateKeyToLocalDate(minimumValue) : undefined
  const maximumDate = maximumValue ? dateKeyToLocalDate(maximumValue) : undefined
  const currentMonth = minimumDate ?? new Date()
  const [calendarMonth, setCalendarMonth] = useState(selected ?? currentMonth)

  function MonthCaption(props: MonthCaptionProps) {
    return <VestryCalendarMonthHeader {...props} currentMonth={currentMonth} />
  }

  return (
    <Popover
      open={disabled ? false : open}
      onOpenChange={(nextOpen) => {
        if (disabled) return
        if (nextOpen) setCalendarMonth(selected ?? currentMonth)
        setOpen(nextOpen)
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={ariaLabel}
          disabled={disabled}
          className={
            triggerClassName ??
            'h-7 w-[7.75rem] shrink-0 rounded-[8px] border border-border bg-background px-2 text-left text-[13px] tabular-nums text-foreground transition-colors hover:bg-surface-soft focus-visible:border-border-strong focus-visible:outline-none data-[state=open]:border-border-strong data-[state=open]:ring-2 data-[state=open]:ring-border-strong/60 disabled:cursor-not-allowed disabled:opacity-50'
          }
        >
          {trigger ?? dateKeyDisplayLabel(value)}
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
            disabled={[
              ...(minimumDate ? [{ before: minimumDate }] : []),
              ...(maximumDate ? [{ after: maximumDate }] : []),
            ]}
            onSelect={(nextDate) => {
              if (
                !nextDate ||
                (minimumDate && nextDate < minimumDate) ||
                (maximumDate && nextDate > maximumDate)
              )
                return
              onChange(localDateToDateKey(nextDate))
              setOpen(false)
            }}
            weekStartsOn={1}
            showOutsideDays
            fixedWeeks
            components={{ Nav: () => <></>, MonthCaption }}
            className={calendarEnlargedClassName}
            classNames={calendarEnlargedClassNames}
          />
        </div>
      </PopoverContent>
    </Popover>
  )
}
