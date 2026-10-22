import { ChevronDownIcon, ChevronLeftIcon, ChevronRightIcon } from '@/components/icons/AppIcons'
import * as React from 'react'
import { type DayButton, DayPicker, type RootProps, getDefaultClassNames } from 'react-day-picker'

import { Button, buttonVariants } from '@/components/ui/Button'
import { cn } from '@/lib/utils'

/** YYYY-MM-DD -> income / expense in reporting currency */
export type CalendarDayBalance = {
  income: number
  expense: number
}

const DayBalancesCtx = React.createContext<
  Readonly<Record<string, CalendarDayBalance>> | undefined
>(undefined)

const CalendarCaptionLayoutCtx =
  React.createContext<React.ComponentProps<typeof DayPicker>['captionLayout']>('label')
const CalendarWeekStartsOnCtx = React.createContext(0)

function CalendarRoot({ className, rootRef, ...props }: RootProps) {
  const captionLayout = React.useContext(CalendarCaptionLayoutCtx)
  const internalRef = React.useRef<HTMLDivElement>(null)

  React.useEffect(() => {
    const element = internalRef.current
    if (!element || captionLayout === 'label') return
    const labels = element.querySelectorAll<HTMLElement>('.rdp-caption_label')
    if (labels.length >= 2) {
      labels[labels.length - 1].style.color = 'var(--muted-foreground)'
    }
  })

  return (
    <div
      data-slot="calendar"
      ref={(element) => {
        internalRef.current = element
        if (typeof rootRef === 'function') rootRef(element)
        else if (rootRef && typeof rootRef === 'object') rootRef.current = element
      }}
      className={cn(className)}
      {...props}
    />
  )
}

function toDateKey(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function fmtCompact(n: number): string {
  const abs = Math.abs(Math.round(n * 100) / 100)
  if (abs >= 1000) return `${(n / 1000).toFixed(1)}k`
  if (abs >= 1) return Math.round(n).toString()
  return n.toFixed(1)
}

/** Enlarged single-month grid used by date pickers and billing calendars. */
export const calendarEnlargedClassName =
  'w-full p-0 [--cell-size:2.5rem] [&_[data-day-highlight]]:size-6'

export const calendarEnlargedClassNames = {
  months: 'relative flex w-full flex-col',
  month: 'flex w-full flex-col gap-3',
  month_caption: 'flex h-7 w-full items-center',
  weekdays: 'flex border-b border-border pb-2',
  weekday: 'flex-1 select-none text-center text-[12px] font-normal text-muted-foreground',
  week: 'mt-1 flex h-[--cell-size] w-full items-center',
} as const

function Calendar({
  className,
  classNames,
  showOutsideDays = true,
  captionLayout = 'label',
  buttonVariant = 'ghost',
  formatters,
  components,
  dayBalances,
  weekStartsOn = 0,
  ...props
}: React.ComponentProps<typeof DayPicker> & {
  buttonVariant?: React.ComponentProps<typeof Button>['variant']
  dayBalances?: Readonly<Record<string, CalendarDayBalance>>
}) {
  const defaultClassNames = getDefaultClassNames()

  return (
    <CalendarCaptionLayoutCtx.Provider value={captionLayout}>
      <CalendarWeekStartsOnCtx.Provider value={weekStartsOn}>
        <DayBalancesCtx.Provider value={dayBalances}>
          <DayPicker
            weekStartsOn={weekStartsOn}
            showOutsideDays={showOutsideDays}
            className={cn(
              'bg-transparent group/calendar p-3 [--cell-size:2rem] [[data-slot=card-content]_&]:bg-transparent [[data-slot=popover-content]_&]:bg-transparent',
              String.raw`rtl:**:[.rdp-button\_next>svg]:rotate-180`,
              String.raw`rtl:**:[.rdp-button\_previous>svg]:rotate-180`,
              className
            )}
            captionLayout={captionLayout}
            formatters={{
              formatMonthDropdown: (date) => date.toLocaleString('default', { month: 'short' }),
              ...formatters,
            }}
            classNames={{
              root: cn('w-fit', defaultClassNames.root),
              months: cn('relative flex flex-col gap-4 md:flex-row', defaultClassNames.months),
              month: cn('flex w-full flex-col gap-4', defaultClassNames.month),
              nav: cn(
                'absolute inset-x-0 top-0 flex w-full items-center justify-end gap-1',
                defaultClassNames.nav
              ),
              button_previous: cn(
                buttonVariants({ variant: buttonVariant }),
                'h-[--cell-size] w-[--cell-size] select-none p-0 aria-disabled:opacity-50',
                defaultClassNames.button_previous
              ),
              button_next: cn(
                buttonVariants({ variant: buttonVariant }),
                'h-[--cell-size] w-[--cell-size] select-none p-0 aria-disabled:opacity-50',
                defaultClassNames.button_next
              ),
              month_caption: cn(
                'flex h-[--cell-size] w-full items-center justify-start pl-3',
                defaultClassNames.month_caption
              ),
              dropdowns: cn(
                'flex h-[--cell-size] items-center justify-start gap-1.5 font-medium',
                defaultClassNames.dropdowns
              ),
              dropdown_root: cn(
                'relative inline-flex h-auto min-h-0 items-center gap-0.5 border-0 bg-transparent p-0 shadow-none ring-0 outline-none',
                'has-focus:ring-0 has-focus:ring-offset-0',
                defaultClassNames.dropdown_root
              ),
              dropdown: cn('absolute inset-0 cursor-pointer opacity-0', defaultClassNames.dropdown),
              caption_label: cn(
                'select-none font-medium',
                captionLayout === 'label'
                  ? 'text-sm'
                  : 'inline-flex items-center text-sm cursor-pointer [&>svg]:hidden',
                defaultClassNames.caption_label
              ),
              table: 'w-full border-collapse',
              weekdays: cn('flex', defaultClassNames.weekdays),
              weekday: cn(
                'text-muted-foreground flex-1 select-none rounded-md text-[0.8rem] font-normal',
                defaultClassNames.weekday
              ),
              week: cn('mt-2 flex w-full', defaultClassNames.week),
              week_number_header: cn(
                'w-[--cell-size] select-none',
                defaultClassNames.week_number_header
              ),
              week_number: cn(
                'text-muted-foreground select-none text-[0.8rem]',
                defaultClassNames.week_number
              ),
              day: cn(
                'group/day relative aspect-square h-full w-full select-none p-0 text-center [&:first-child[data-selected=true]_button]:rounded-l-md [&:last-child[data-selected=true]_button]:rounded-r-md',
                defaultClassNames.day
              ),
              range_start: 'bg-transparent',
              range_middle: 'bg-transparent',
              range_end: 'bg-transparent',
              today: cn('rounded-md', defaultClassNames.today),
              outside: cn(
                'text-muted-foreground aria-selected:text-muted-foreground',
                defaultClassNames.outside
              ),
              disabled: cn('text-muted-foreground opacity-50', defaultClassNames.disabled),
              hidden: cn('invisible', defaultClassNames.hidden),
              ...classNames,
            }}
            components={{
              Root: CalendarRoot,
              Chevron: ({ className, orientation, ...props }) => {
                if (orientation === 'left') {
                  return <ChevronLeftIcon className={cn('size-4', className)} {...props} />
                }

                if (orientation === 'right') {
                  return <ChevronRightIcon className={cn('size-4', className)} {...props} />
                }

                return <ChevronDownIcon className={cn('size-4', className)} {...props} />
              },
              DayButton: CalendarDayButton,
              WeekNumber: ({ children, ...props }) => {
                return (
                  <td {...props}>
                    <div className="flex size-[--cell-size] items-center justify-center text-center">
                      {children}
                    </div>
                  </td>
                )
              },
              ...components,
            }}
            {...props}
          />
        </DayBalancesCtx.Provider>
      </CalendarWeekStartsOnCtx.Provider>
    </CalendarCaptionLayoutCtx.Provider>
  )
}

function CalendarDayButton({
  tileFooter,
  appearance = 'default',
  className,
  day,
  modifiers,
  children,
  ...props
}: React.ComponentProps<typeof DayButton> & {
  appearance?: 'default' | 'tile'
  tileFooter?: React.ReactNode
}) {
  const defaultClassNames = getDefaultClassNames()
  const balances = React.useContext(DayBalancesCtx)
  const weekStartsOn = React.useContext(CalendarWeekStartsOnCtx)
  const hasDayBalancesCtx = balances != null
  const bal = modifiers.outside ? undefined : balances?.[toDateKey(day.date)]
  const hasBalance = bal != null && (bal.income > 0 || bal.expense > 0)

  const ref = React.useRef<HTMLButtonElement>(null)
  React.useEffect(() => {
    if (modifiers.focused) ref.current?.focus()
  }, [modifiers.focused])

  const isSelected = !!modifiers.selected
  const isRangeMiddle = !!modifiers.range_middle
  const shouldHighlightDay = isSelected && !isRangeMiddle
  const isMarked = !!modifiers.marked
  const dayOfWeek = day.date.getDay()
  const isWeekStart = dayOfWeek === weekStartsOn
  const isWeekEnd = dayOfWeek === (weekStartsOn + 6) % 7

  const rangeHighlightClass = (() => {
    if (modifiers.range_start && modifiers.range_end) {
      return 'left-[calc(50%-0.875rem)] right-[calc(50%-0.875rem)] rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)]'
    }
    if (modifiers.range_start) {
      return isWeekEnd
        ? 'left-[calc(50%-0.875rem)] right-[calc(50%-0.875rem)] rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)]'
        : 'left-[calc(50%-0.875rem)] -right-px rounded-l-lg supports-[corner-shape:squircle]:rounded-l-[calc(var(--radius-lg)*1.8)]'
    }
    if (modifiers.range_end) {
      return isWeekStart
        ? 'left-[calc(50%-0.875rem)] right-[calc(50%-0.875rem)] rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)]'
        : '-left-px right-[calc(50%-0.875rem)] rounded-r-lg supports-[corner-shape:squircle]:rounded-r-[calc(var(--radius-lg)*1.8)]'
    }
    if (modifiers.range_middle) {
      if (isWeekStart) return 'left-0 -right-px rounded-l-lg supports-[corner-shape:squircle]:rounded-l-[calc(var(--radius-lg)*1.8)]'
      if (isWeekEnd) return '-left-px right-0 rounded-r-lg supports-[corner-shape:squircle]:rounded-r-[calc(var(--radius-lg)*1.8)]'
      return '-inset-x-px'
    }
    return null
  })()

  const baseBtn =
    'data-[range-middle=true]:bg-transparent data-[range-middle=true]:text-foreground data-[range-start=true]:bg-transparent data-[range-start=true]:text-foreground data-[range-end=true]:bg-transparent data-[range-end=true]:text-foreground data-[range-end=true]:rounded-none data-[range-middle=true]:rounded-none data-[range-start=true]:rounded-none focus-visible:ring-0 focus-visible:ring-offset-0 focus-visible:outline-none'

  if (appearance === 'tile') {
    return (
      <Button
        {...props}
        ref={ref}
        variant="ghost"
        data-day-tile
        data-today={modifiers.today || undefined}
        data-outside={modifiers.outside || undefined}
        data-selected-single={isSelected || undefined}
        className={cn(
          'relative flex h-full w-full flex-col justify-between gap-1 rounded-[14px] supports-[corner-shape:squircle]:rounded-[calc(14px*1.8)] border-0 bg-surface-soft px-1 py-2 text-foreground hover:bg-surface-soft focus-visible:ring-2 focus-visible:ring-primary/50',
          modifiers.outside && 'bg-transparent text-disabled hover:bg-transparent',
          className
        )}
      >
        <span className="text-[13px] font-medium leading-5 tabular-nums">{children}</span>
        <span aria-hidden className="flex h-6 w-full items-center justify-center">
          {!modifiers.outside && tileFooter}
        </span>
      </Button>
    )
  }

  return (
    <Button
      ref={ref}
      variant="ghost"
      size="icon"
      data-day={day.date.toLocaleDateString()}
      data-selected-single={
        modifiers.selected &&
        !modifiers.range_start &&
        !modifiers.range_end &&
        !modifiers.range_middle
      }
      data-range-start={modifiers.range_start}
      data-range-end={modifiers.range_end}
      data-range-middle={modifiers.range_middle}
      data-today={modifiers.today || undefined}
      className={cn(
        baseBtn,
        'relative isolate flex w-full! min-w-[--cell-size] overflow-visible border-0! font-normal leading-none',
        hasDayBalancesCtx
          ? 'h-full flex-col items-center justify-start gap-0 p-0 hover:bg-transparent'
          : 'group/day h-full flex-col items-center justify-center gap-0 rounded-full hover:bg-transparent focus-visible:ring-0',
        defaultClassNames.day,
        className
      )}
      {...props}
    >
      {rangeHighlightClass ? (
        <span
          data-day-range-highlight
          aria-hidden
          className={cn(
            'pointer-events-none absolute z-0 -translate-y-1/2 bg-muted supports-[corner-shape:squircle]:[corner-shape:squircle]',
            hasDayBalancesCtx ? 'top-1/2 h-8' : 'top-[calc(50%-3px)] h-7',
            rangeHighlightClass
          )}
        />
      ) : null}
      {hasDayBalancesCtx ? (
        <>
          {/* Row 1: date number — flex-1, centered; underline for selected / today / hover */}
          <span
            className={cn(
              'flex flex-1 w-full items-center justify-center text-xs tabular-nums',
              isSelected && 'font-semibold'
            )}
          >
            <span
              className={cn(
                'pb-px border-b-[1.5px] border-transparent group-hover/day:border-border-strong transition-colors',
                modifiers.today && !isSelected && 'border-border-strong',
                isSelected && 'border-primary'
              )}
            >
              {children}
            </span>
          </span>
          {/* Row 2: balance footer — 2 fixed slots (expense top / income bottom) */}
          <div
            className="grid w-full shrink-0 grid-rows-2 font-mono"
            style={{ height: 18 }}
            aria-hidden
          >
            <span className="flex h-[9px] items-center justify-center text-[7px] leading-none text-red-400">
              {hasBalance && bal.expense > 0 ? `−${fmtCompact(bal.expense)}` : '\u00A0'}
            </span>
            <span className="flex h-[9px] items-center justify-center text-[7px] leading-none text-emerald-ink">
              {hasBalance && bal.income > 0 ? `+${fmtCompact(bal.income)}` : '\u00A0'}
            </span>
          </div>
        </>
      ) : (
        <span className="relative z-10 flex flex-col items-center justify-center gap-0.5">
          <span
            data-day-highlight
            className={cn(
              'flex size-7 shrink-0 items-center justify-center rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] supports-[corner-shape:squircle]:[corner-shape:squircle] text-xs tabular-nums transition-[background-color,color,box-shadow] group-hover/day:bg-muted group-focus-visible/day:ring-2 group-focus-visible/day:ring-subtle/40',
              modifiers.today && !isSelected && 'bg-muted font-medium text-foreground',
              isMarked && !shouldHighlightDay && 'font-medium text-foreground',
              shouldHighlightDay &&
                'bg-primary font-medium text-primary-foreground group-hover/day:bg-primary group-focus-visible/day:ring-primary/35'
            )}
          >
            {children}
          </span>
          {/* Reserved marker band — keeps day numbers aligned whether marked or not */}
          <span aria-hidden className="flex h-1 items-center justify-center">
            <span
              data-day-marker
              className={cn(
                'size-1 rounded-full',
                isMarked && !shouldHighlightDay ? 'bg-primary' : 'bg-transparent'
              )}
            />
          </span>
        </span>
      )}
    </Button>
  )
}

export { Calendar, CalendarDayButton }
