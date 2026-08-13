import { moneyDisplayString } from '@/components/common/MoneyParts'
import { cn } from '@/lib/utils'
import type {
  SubscriptionOccurrenceResponse,
  SubscriptionResponse,
} from '@/shared/api/generated/model'
import { format } from 'date-fns'
import { type ReactNode, useMemo } from 'react'

const WEEKDAY_LABELS = [
  { key: 'mon', label: 'M' },
  { key: 'tue', label: 'T' },
  { key: 'wed', label: 'W' },
  { key: 'thu', label: 'T' },
  { key: 'fri', label: 'F' },
  { key: 'sat', label: 'S' },
  { key: 'sun', label: 'S' },
]

const MONEY_TITLE_OPTIONS = { minimumFractionDigits: 0, maximumFractionDigits: 2 } as const

export interface CompactCalendarItem {
  id: string
  name: string
  amount: number
  currency: string
}

export function toCalendarDateKey(date: Date): string {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function parseLocalDate(iso: string): Date | null {
  const [year, month, day] = iso.slice(0, 10).split('-').map(Number)
  if (!year || !month || !day) return null
  return new Date(year, month - 1, day)
}

export function compactCalendarMonthLabel(date: Date): string {
  return new Intl.DateTimeFormat('en-HK', {
    month: 'short',
    year: 'numeric',
  }).format(date)
}

export function buildCompactCalendarMonthCells(monthDate: Date): Date[] {
  const first = new Date(monthDate.getFullYear(), monthDate.getMonth(), 1)
  const mondayOffset = (first.getDay() + 6) % 7
  const cursor = new Date(first)
  cursor.setDate(first.getDate() - mondayOffset)

  return Array.from({ length: 42 }, () => {
    const current = new Date(cursor)
    cursor.setDate(cursor.getDate() + 1)
    return current
  })
}

export function buildSubscriptionDueDateMap(
  items: SubscriptionResponse[],
  occurrences: SubscriptionOccurrenceResponse[],
  monthDate: Date
) {
  const byDate = new Map<string, Map<string, SubscriptionResponse>>()
  if (!Array.isArray(occurrences)) return byDate

  const addSubscriptionDate = (dateKey: string, item: SubscriptionResponse) => {
    const dueDate = parseLocalDate(dateKey)
    if (!dueDate) return
    if (
      dueDate.getFullYear() !== monthDate.getFullYear() ||
      dueDate.getMonth() !== monthDate.getMonth()
    ) {
      return
    }

    const entries = byDate.get(dateKey) ?? new Map<string, SubscriptionResponse>()
    entries.set(item.id, item)
    byDate.set(dateKey, entries)
  }

  const subscriptionsById = new Map(items.map((item) => [item.id, item]))
  for (const occurrence of occurrences) {
    const item = subscriptionsById.get(occurrence.subscription_id)
    if (item) addSubscriptionDate(occurrence.due_date, item)
  }

  return new Map(
    Array.from(byDate.entries()).map(([key, dueItems]) => [
      key,
      Array.from(dueItems.values()).sort((a, b) => a.name.localeCompare(b.name)),
    ])
  )
}

function formatCalendarDayLabel(dateKey: string): string {
  const date = parseLocalDate(dateKey)
  if (!date) return dateKey
  return format(date, 'MMM d')
}

function totalDueAmount(items: readonly CompactCalendarItem[]): number {
  return items.reduce((sum, item) => sum + Math.max(0, item.amount), 0)
}

function heatLevel(amount: number, maxAmount: number): number {
  if (amount <= 0 || maxAmount <= 0) return 0
  const ratio = amount / maxAmount
  if (ratio >= 0.8) return 5
  if (ratio >= 0.6) return 4
  if (ratio >= 0.4) return 3
  if (ratio >= 0.2) return 2
  return 1
}

type CompactCalendarHeatTone = 'orange' | 'muted'

function heatCircleClass(level: number, tone: CompactCalendarHeatTone): string {
  if (tone === 'muted') {
    switch (level) {
      case 5:
        return 'bg-stone-500 text-white hover:bg-stone-600'
      case 4:
        return 'bg-stone-400 text-white hover:bg-stone-500'
      case 3:
        return 'bg-stone-300 text-stone-950 hover:bg-stone-400'
      case 2:
        return 'bg-stone-200 text-stone-950 hover:bg-stone-300'
      case 1:
        return 'bg-stone-100 text-stone-950 hover:bg-stone-200'
      default:
        return ''
    }
  }

  switch (level) {
    case 5:
      return 'bg-orange-500 text-white hover:bg-orange-600'
    case 4:
      return 'bg-orange-400 text-white hover:bg-orange-500'
    case 3:
      return 'bg-orange-300 text-zinc-950 hover:bg-orange-400'
    case 2:
      return 'bg-orange-200 text-zinc-950 hover:bg-orange-300'
    case 1:
      return 'bg-orange-100 text-zinc-950 hover:bg-orange-200'
    default:
      return ''
  }
}

function selectedCircleClass(tone: CompactCalendarHeatTone): string {
  return tone === 'muted'
    ? 'border-transparent ring-2 ring-stone-200'
    : 'border-orange-600 ring-2 ring-orange-100'
}

function calendarDayAriaLabel({
  hasDue,
  dateLabel,
  dueCount,
  itemLabelSingular,
  itemLabelPlural,
  ariaSeparator,
  allowEmptySelection,
  isInMonth,
}: {
  hasDue: boolean
  dateLabel: string
  dueCount: number
  itemLabelSingular: string
  itemLabelPlural: string
  ariaSeparator: string
  allowEmptySelection: boolean
  isInMonth: boolean
}): string | undefined {
  if (hasDue) {
    const itemLabel = dueCount === 1 ? itemLabelSingular : itemLabelPlural
    return `${dateLabel}${ariaSeparator}${dueCount} ${itemLabel}`
  }
  if (allowEmptySelection && isInMonth) {
    return `${dateLabel}${ariaSeparator}no ${itemLabelPlural}`
  }
  return undefined
}

interface CompactCalendarDayButtonProps {
  date: Date
  dateKey: string
  dueItems: readonly CompactCalendarItem[]
  maxDueAmount: number
  isInMonth: boolean
  isToday: boolean
  isSelected: boolean
  allowEmptySelection: boolean
  itemLabelSingular: string
  itemLabelPlural: string
  ariaSeparator: string
  heatTone: CompactCalendarHeatTone
  todayClassName?: string
  formatDateAriaLabel?: (date: Date, dateKey: string) => string
  onSelect: (dateKey: string) => void
}

function CompactCalendarDayButton({
  date,
  dateKey,
  dueItems,
  maxDueAmount,
  isInMonth,
  isToday,
  isSelected,
  allowEmptySelection,
  itemLabelSingular,
  itemLabelPlural,
  ariaSeparator,
  heatTone,
  todayClassName,
  formatDateAriaLabel,
  onSelect,
}: CompactCalendarDayButtonProps) {
  const hasDue = dueItems.length > 0
  const isSelectable = isInMonth && (hasDue || allowEmptySelection)
  const dueAmount = totalDueAmount(dueItems)
  const level = heatLevel(dueAmount, maxDueAmount)
  const dateLabel = formatDateAriaLabel?.(date, dateKey) ?? formatCalendarDayLabel(dateKey)
  const title = hasDue
    ? dueItems
        .map(
          (item) =>
            `${item.name} · ${moneyDisplayString(item.amount, item.currency, MONEY_TITLE_OPTIONS)}`
        )
        .join('\n')
    : undefined

  return (
    <button
      type="button"
      title={title}
      disabled={!isSelectable}
      onClick={() => onSelect(dateKey)}
      aria-pressed={isSelected && isSelectable}
      aria-label={calendarDayAriaLabel({
        hasDue,
        dateLabel,
        dueCount: dueItems.length,
        itemLabelSingular,
        itemLabelPlural,
        ariaSeparator,
        allowEmptySelection,
        isInMonth,
      })}
      className={cn(
        'relative flex h-7 w-full items-center justify-center rounded-full text-muted-foreground',
        'disabled:pointer-events-none disabled:cursor-default disabled:opacity-100',
        isSelectable && 'cursor-pointer'
      )}
    >
      <span
        className={cn(
          'flex h-6 w-6 items-center justify-center rounded-full border border-transparent leading-none tabular-nums transition-colors',
          isInMonth && !hasDue && 'text-foreground',
          !isInMonth && 'opacity-35',
          isToday && !hasDue && 'bg-zinc-100 font-medium',
          hasDue && heatCircleClass(level, heatTone),
          isToday && todayClassName,
          isSelected && isSelectable && selectedCircleClass(heatTone)
        )}
      >
        {date.getDate()}
      </span>
    </button>
  )
}

export interface CompactSubscriptionCalendarProps {
  monthDate: Date
  itemsByDate: ReadonlyMap<string, readonly CompactCalendarItem[]>
  selectedDateKey: string | null
  onSelectDate: (dateKey: string) => void
  today?: Date
  className?: string
  showHeader?: boolean
  allowEmptySelection?: boolean
  itemLabelSingular?: string
  itemLabelPlural?: string
  headerCountLabel?: string
  headerSummary?: ReactNode
  ariaSeparator?: string
  heatTone?: CompactCalendarHeatTone
  todayClassName?: string
  formatDateAriaLabel?: (date: Date, dateKey: string) => string
}

export function CompactSubscriptionCalendar({
  monthDate,
  itemsByDate,
  selectedDateKey,
  onSelectDate,
  today: todayProp,
  className,
  showHeader = true,
  allowEmptySelection = false,
  itemLabelSingular = 'payment',
  itemLabelPlural = 'payments',
  headerCountLabel = 'charges',
  headerSummary,
  ariaSeparator = ': ',
  heatTone = 'orange',
  todayClassName,
  formatDateAriaLabel,
}: CompactSubscriptionCalendarProps) {
  const today = useMemo(() => todayProp ?? new Date(), [todayProp])
  const cells = useMemo(() => buildCompactCalendarMonthCells(monthDate), [monthDate])
  const dueCount = Array.from(itemsByDate.values()).reduce(
    (sum, dueItems) => sum + dueItems.length,
    0
  )
  const maxDueAmount = Math.max(0, ...Array.from(itemsByDate.values()).map(totalDueAmount))
  const todayKey = toCalendarDateKey(today)

  return (
    <div className={cn(showHeader && 'mt-2 pt-3', className)}>
      {showHeader ? (
        <div className="mb-2 flex items-center justify-between gap-3">
          <span className="text-[12px] font-medium text-foreground">
            {compactCalendarMonthLabel(monthDate)}
          </span>
          <span className="text-[11px] text-muted-foreground">
            {headerSummary ?? (
              <>
                {dueCount} {headerCountLabel}
              </>
            )}
          </span>
        </div>
      ) : null}
      <div className="vestry-type-small grid aspect-square w-full grid-cols-7 grid-rows-7 items-center justify-items-center px-2 py-1 text-center">
        {WEEKDAY_LABELS.map((weekday) => (
          <span
            key={weekday.key}
            className="flex h-5 items-center justify-center text-muted-foreground"
          >
            {weekday.label}
          </span>
        ))}
        {cells.map((date) => {
          const key = toCalendarDateKey(date)
          const dueItems = itemsByDate.get(key) ?? []
          const isInMonth = date.getMonth() === monthDate.getMonth()

          return (
            <CompactCalendarDayButton
              key={key}
              date={date}
              dateKey={key}
              dueItems={dueItems}
              maxDueAmount={maxDueAmount}
              isInMonth={isInMonth}
              isToday={key === todayKey}
              isSelected={key === selectedDateKey}
              allowEmptySelection={allowEmptySelection}
              itemLabelSingular={itemLabelSingular}
              itemLabelPlural={itemLabelPlural}
              ariaSeparator={ariaSeparator}
              heatTone={heatTone}
              todayClassName={todayClassName}
              formatDateAriaLabel={formatDateAriaLabel}
              onSelect={onSelectDate}
            />
          )
        })}
      </div>
    </div>
  )
}
