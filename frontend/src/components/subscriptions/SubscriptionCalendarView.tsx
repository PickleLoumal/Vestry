import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useMemo, useState } from 'react'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import {
  type ConvertedMoneySummary,
  convertMoneyAmount,
  normalizeCurrencyCode,
  summarizeConvertedMoney,
} from './currency'
import { FREQUENCY_SHORT, formatMoney, getCurrencySymbol } from './utils'

interface SubscriptionCalendarViewProps {
  subscriptions: SubscriptionResponse[]
  baseCurrency?: string
  fxRates?: MarketQuote[]
  today?: Date
  onEdit: (sub: SubscriptionResponse) => void
}

interface CalendarBill {
  subscription: SubscriptionResponse
  dueDate: Date
  dueDateISO: string
  daysFromToday: number
  status: 'overdue' | 'paid' | 'pending'
}

interface CalendarCell {
  date: Date
  iso: string
  inMonth: boolean
  isToday: boolean
  isSelected: boolean
  bills: CalendarBill[]
}

const WEEKDAY_LABELS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

function startOfLocalDay(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate())
}

function toISODate(date: Date): string {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function parseISODate(iso: string): Date {
  const [year, month, day] = iso.split('-').map(Number)
  return new Date(year, (month ?? 1) - 1, day ?? 1)
}

function parseISODatePrefix(iso: string): Date {
  return parseISODate(iso.slice(0, 10))
}

function addMonthsClamped(date: Date, months: number): Date {
  const day = date.getDate()
  const next = new Date(date.getFullYear(), date.getMonth() + months, 1)
  const lastDay = new Date(next.getFullYear(), next.getMonth() + 1, 0).getDate()
  next.setDate(Math.min(day, lastDay))
  return next
}

function dateInMonth(monthDate: Date, day: number): Date {
  const lastDay = new Date(monthDate.getFullYear(), monthDate.getMonth() + 1, 0).getDate()
  return new Date(monthDate.getFullYear(), monthDate.getMonth(), Math.min(day, lastDay))
}

function addFrequency(date: Date, frequency: string): Date {
  if (frequency === 'weekly') {
    const next = new Date(date)
    next.setDate(next.getDate() + 7)
    return next
  }
  if (frequency === 'quarterly') return addMonthsClamped(date, 3)
  if (frequency === 'yearly') return addMonthsClamped(date, 12)
  return addMonthsClamped(date, 1)
}

function addMonthsClampedToAnchor(date: Date, months: number, anchorDay: number): Date {
  const monthIndex = date.getMonth() + months
  const year = date.getFullYear() + Math.floor(monthIndex / 12)
  const month = ((monthIndex % 12) + 12) % 12
  return clampedDate(year, month, anchorDay)
}

function clampedDate(year: number, monthIndex: number, day: number): Date {
  const lastDay = new Date(year, monthIndex + 1, 0).getDate()
  return new Date(year, monthIndex, Math.min(day, lastDay))
}

function nextOccurrenceOnOrAfter(anchor: Date, frequency: string, start: Date): Date {
  const normalized = frequency.toLowerCase().trim()

  if (normalized === 'weekly') {
    const daysUntilAnchor = (anchor.getDay() - start.getDay() + 7) % 7
    const next = new Date(start)
    next.setDate(start.getDate() + daysUntilAnchor)
    return next
  }

  if (normalized === 'yearly') {
    let candidate = clampedDate(start.getFullYear(), anchor.getMonth(), anchor.getDate())
    if (candidate.getTime() < start.getTime()) {
      candidate = clampedDate(start.getFullYear() + 1, anchor.getMonth(), anchor.getDate())
    }
    return candidate
  }

  const monthStep = normalized === 'quarterly' ? 3 : 1
  for (let monthOffset = 0; monthOffset < monthStep + 12; monthOffset += 1) {
    const monthIndex = start.getMonth() + monthOffset
    const year = start.getFullYear() + Math.floor(monthIndex / 12)
    const month = monthIndex % 12
    if (normalized === 'quarterly' && (month - anchor.getMonth()) % 3 !== 0) continue
    const candidate = clampedDate(year, month, anchor.getDate())
    if (candidate.getTime() >= start.getTime()) return candidate
  }

  return clampedDate(start.getFullYear(), start.getMonth(), anchor.getDate())
}

function previousOccurrenceOnOrBefore(anchor: Date, frequency: string, end: Date): Date {
  const normalized = frequency.toLowerCase().trim()

  if (normalized === 'weekly') {
    const daysSinceAnchor = (end.getDay() - anchor.getDay() + 7) % 7
    const previous = new Date(end)
    previous.setDate(end.getDate() - daysSinceAnchor)
    return previous
  }

  const candidate = nextOccurrenceOnOrAfter(anchor, frequency, end)
  if (toISODate(candidate) === toISODate(end)) return candidate

  if (normalized === 'quarterly') return addMonthsClampedToAnchor(candidate, -3, anchor.getDate())
  if (normalized === 'yearly') return addMonthsClampedToAnchor(candidate, -12, anchor.getDate())
  return addMonthsClampedToAnchor(candidate, -1, anchor.getDate())
}

function effectiveScheduleStart(anchor: Date, frequency: string, createdAt: Date): Date {
  const createdDay = startOfLocalDay(createdAt)
  const anchorDay = startOfLocalDay(anchor)
  if (anchorDay.getTime() >= createdDay.getTime()) return createdDay

  const previous = previousOccurrenceOnOrBefore(anchorDay, frequency, createdDay)
  return toISODate(previous) === toISODate(anchorDay) ? anchorDay : createdDay
}

function daysBetween(from: Date, to: Date): number {
  return Math.round((startOfLocalDay(to).getTime() - startOfLocalDay(from).getTime()) / 86_400_000)
}

function getCalendarRange(monthDate: Date): { start: Date; end: Date } {
  const monthStart = new Date(monthDate.getFullYear(), monthDate.getMonth(), 1)
  const monthEnd = new Date(monthDate.getFullYear(), monthDate.getMonth() + 1, 0)
  const start = new Date(monthStart)
  const mondayOffset = (monthStart.getDay() + 6) % 7
  start.setDate(monthStart.getDate() - mondayOffset)

  const end = new Date(monthEnd)
  const sundayOffset = 6 - ((monthEnd.getDay() + 6) % 7)
  end.setDate(monthEnd.getDate() + sundayOffset)

  return { start, end }
}

function collectBillsForRange(
  subscriptions: SubscriptionResponse[],
  rangeStart: Date,
  rangeEnd: Date,
  today: Date
): CalendarBill[] {
  const bills: CalendarBill[] = []
  const startMs = startOfLocalDay(rangeStart).getTime()
  const endMs = startOfLocalDay(rangeEnd).getTime()

  for (const subscription of subscriptions) {
    if (!subscription.active) continue
    const anchor = parseISODate(subscription.billing_anchor_date)
    const createdAt = parseISODatePrefix(subscription.created_at)
    const scheduleStart = effectiveScheduleStart(anchor, subscription.frequency, createdAt)
    const lowerBoundMs = Math.max(startMs, startOfLocalDay(scheduleStart).getTime())
    let cursor = nextOccurrenceOnOrAfter(anchor, subscription.frequency, new Date(lowerBoundMs))

    for (let guard = 0; guard < 160 && cursor.getTime() < lowerBoundMs; guard += 1) {
      cursor = addFrequency(cursor, subscription.frequency)
    }

    const paidOccurrenceDates = new Set(subscription.paid_occurrence_dates)
    for (let guard = 0; guard < 24 && cursor.getTime() <= endMs; guard += 1) {
      const dueDateISO = toISODate(cursor)
      const daysFromToday = daysBetween(today, cursor)
      bills.push({
        subscription,
        dueDate: cursor,
        dueDateISO,
        daysFromToday,
        status: paidOccurrenceDates.has(dueDateISO)
          ? 'paid'
          : daysFromToday < 0
            ? 'overdue'
            : 'pending',
      })
      cursor = addFrequency(cursor, subscription.frequency)
    }
  }

  return bills.sort((a, b) => {
    if (a.dueDateISO !== b.dueDateISO) return a.dueDateISO.localeCompare(b.dueDateISO)
    return b.subscription.amount - a.subscription.amount
  })
}

function buildCalendarCells(
  monthDate: Date,
  selectedISO: string,
  today: Date,
  bills: CalendarBill[]
): CalendarCell[] {
  const { start, end } = getCalendarRange(monthDate)
  const byDate = new Map<string, CalendarBill[]>()
  for (const bill of bills) {
    byDate.set(bill.dueDateISO, [...(byDate.get(bill.dueDateISO) ?? []), bill])
  }

  const cells: CalendarCell[] = []
  const cursor = new Date(start)
  while (cursor.getTime() <= end.getTime()) {
    const iso = toISODate(cursor)
    cells.push({
      date: new Date(cursor),
      iso,
      inMonth: cursor.getMonth() === monthDate.getMonth(),
      isToday: iso === toISODate(today),
      isSelected: iso === selectedISO,
      bills: byDate.get(iso) ?? [],
    })
    cursor.setDate(cursor.getDate() + 1)
  }

  return cells
}

function formatMonthTitle(date: Date): string {
  return new Intl.DateTimeFormat('en-HK', {
    month: 'long',
    year: 'numeric',
  }).format(date)
}

function formatSelectedDate(date: Date): string {
  return new Intl.DateTimeFormat('en-HK', {
    weekday: 'long',
    month: 'short',
    day: 'numeric',
  }).format(date)
}

function getStatusLabel(status: CalendarBill['status']): string {
  if (status === 'paid') return 'Paid'
  if (status === 'overdue') return 'Overdue'
  return 'Pending'
}

function isFullyConverted(summary: ConvertedMoneySummary): boolean {
  return summary.convertedCount === summary.totalCount
}

function formatConvertedTotal(summary: ConvertedMoneySummary, currency: string): string {
  if (summary.totalCount > 0 && summary.convertedCount === 0) return 'FX pending'
  const suffix = isFullyConverted(summary) ? '' : '+'
  return `${formatMoney(summary.amount, currency)}${suffix}`
}

function summarizeBills(
  bills: CalendarBill[],
  baseCurrency: string,
  fxRates: MarketQuote[] | undefined
): ConvertedMoneySummary {
  return summarizeConvertedMoney(
    bills,
    baseCurrency,
    fxRates,
    (bill) => bill.subscription.amount,
    (bill) => bill.subscription.currency
  )
}

function CalendarBillIconStack({
  bills,
  selected,
}: {
  bills: CalendarBill[]
  selected: boolean
}) {
  const visibleBills = bills.slice(0, 4)
  const hiddenCount = bills.length - visibleBills.length
  const stackWidth = visibleBills.length > 0 ? 24 + (visibleBills.length - 1) * 15 : 0
  const totalWidth = hiddenCount > 0 ? stackWidth + 22 : stackWidth

  if (bills.length === 0) return <span className="h-6" aria-hidden="true" />

  return (
    <span
      className="relative block h-6 leading-none"
      style={{ width: totalWidth }}
      aria-hidden="true"
    >
      {visibleBills.map((bill, index) => (
        <span
          key={`${bill.subscription.id}-${bill.dueDateISO}`}
          className="absolute top-0 block h-6 w-6"
          style={{ left: index * 15, zIndex: 10 - index }}
        >
          <SubscriptionBrandMark
            name={bill.subscription.name}
            sourceUrl={bill.subscription.source_url}
            iconKey={bill.subscription.icon_key}
            iconUrl={bill.subscription.icon_url}
            size="sm"
            dimmed={!bill.subscription.active}
          />
        </span>
      ))}
      {hiddenCount > 0 && (
        <span
          className={cn(
            'absolute top-0 flex h-6 min-w-6 items-center justify-center rounded-md bg-zinc-100 px-1 text-[9px] font-medium tabular-nums text-zinc-600',
            selected && 'bg-white/15 text-white'
          )}
          style={{ left: stackWidth - 1 }}
        >
          +{hiddenCount}
        </span>
      )}
    </span>
  )
}

export function SubscriptionCalendarView({
  subscriptions,
  baseCurrency = 'HKD',
  fxRates,
  today: todayProp,
  onEdit,
}: SubscriptionCalendarViewProps) {
  const today = useMemo(() => startOfLocalDay(todayProp ?? new Date()), [todayProp])
  const [visibleMonth, setVisibleMonth] = useState(
    () => new Date(today.getFullYear(), today.getMonth(), 1)
  )
  const [selectedISO, setSelectedISO] = useState(() => toISODate(today))

  const range = useMemo(() => getCalendarRange(visibleMonth), [visibleMonth])
  const bills = useMemo(
    () => collectBillsForRange(subscriptions, range.start, range.end, today),
    [subscriptions, range.start, range.end, today]
  )
  const cells = useMemo(
    () => buildCalendarCells(visibleMonth, selectedISO, today, bills),
    [visibleMonth, selectedISO, today, bills]
  )

  const selectedDate = parseISODate(selectedISO)
  const selectedBills = bills.filter((bill) => bill.dueDateISO === selectedISO)
  const selectedDaySummary = summarizeBills(selectedBills, baseCurrency, fxRates)
  const monthBills = bills.filter((bill) => bill.dueDate.getMonth() === visibleMonth.getMonth())
  const monthSummary = summarizeBills(monthBills, baseCurrency, fxRates)

  const moveMonth = (delta: number) => {
    const nextMonth = addMonthsClamped(visibleMonth, delta)
    const selectedDay = parseISODate(selectedISO).getDate()
    setVisibleMonth(nextMonth)
    setSelectedISO(toISODate(dateInMonth(nextMonth, selectedDay)))
  }

  return (
    <section aria-label="Subscription billing calendar">
      <header className="flex items-baseline justify-between gap-4 border-b border-zinc-100 pb-3">
        <h2 className="text-[13px] font-medium tracking-tight text-zinc-900">Billing calendar</h2>
        <span className="text-[11px] tabular-nums text-zinc-400">
          {monthBills.length} charges · {formatConvertedTotal(monthSummary, baseCurrency)}
          {isFullyConverted(monthSummary) ? ' converted' : ''}
        </span>
      </header>

      <div className="grid gap-x-10 gap-y-8 pt-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="flex min-h-[520px] min-w-0 flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Previous month"
                onClick={() => moveMonth(-1)}
              >
                <ChevronLeft data-icon="inline-start" />
              </Button>
              <h2 className="min-w-[180px] text-center text-sm font-medium text-foreground">
                {formatMonthTitle(visibleMonth)}
              </h2>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Next month"
                onClick={() => moveMonth(1)}
              >
                <ChevronRight data-icon="inline-start" />
              </Button>
            </div>

            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setVisibleMonth(new Date(today.getFullYear(), today.getMonth(), 1))
                setSelectedISO(toISODate(today))
              }}
              className="h-7 text-xs"
            >
              Today
            </Button>
          </div>

          <div className="flex flex-col gap-1.5">
            <div className="grid grid-cols-7 gap-px overflow-hidden rounded-lg bg-zinc-100">
              {WEEKDAY_LABELS.map((weekday) => (
                <div
                  key={weekday}
                  className="bg-zinc-50 px-2 py-2 text-[10px] font-medium text-muted-foreground/70"
                >
                  {weekday}
                </div>
              ))}
            </div>

            <div className="grid grid-cols-7 gap-px overflow-hidden rounded-lg bg-zinc-100">
              {cells.map((cell) => {
                const total = summarizeBills(cell.bills, baseCurrency, fxRates)
                const hasBills = cell.bills.length > 0

                return (
                  <button
                    key={cell.iso}
                    type="button"
                    aria-pressed={cell.isSelected}
                    aria-label={`${formatSelectedDate(cell.date)}${
                      hasBills
                        ? `, ${cell.bills.length} ${cell.bills.length === 1 ? 'charge' : 'charges'}`
                        : ', no charges'
                    }`}
                    onClick={() => setSelectedISO(cell.iso)}
                    className={cn(
                      'group flex min-h-[86px] flex-col items-start gap-2 bg-white p-2 text-left transition-colors',
                      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
                      !cell.inMonth && 'bg-zinc-50/80 text-muted-foreground/50',
                      cell.isSelected && 'bg-zinc-900 text-white',
                      !cell.isSelected && hasBills && 'hover:bg-zinc-50',
                      !cell.isSelected && !hasBills && 'hover:bg-zinc-50/60'
                    )}
                  >
                    <span className="flex w-full items-center justify-between gap-2">
                      <span
                        className={cn(
                          'flex size-6 items-center justify-center rounded-md text-xs tabular-nums',
                          cell.isToday && !cell.isSelected && 'bg-zinc-100 text-foreground',
                          cell.isToday && cell.isSelected && 'bg-white/15 text-white'
                        )}
                      >
                        {cell.date.getDate()}
                      </span>
                      {hasBills && (
                        <span
                          className={cn(
                            'text-[10px] tabular-nums text-muted-foreground',
                            cell.isSelected && 'text-white/70'
                          )}
                        >
                          {cell.bills.length}
                        </span>
                      )}
                    </span>

                    <span className="flex min-h-6 w-full items-center overflow-hidden">
                      <CalendarBillIconStack bills={cell.bills} selected={cell.isSelected} />
                    </span>

                    {hasBills && (
                      <span
                        className={cn(
                          'mt-auto text-[11px] tabular-nums text-muted-foreground',
                          cell.isSelected && 'text-white/70'
                        )}
                      >
                        {formatConvertedTotal(total, baseCurrency)}
                      </span>
                    )}
                  </button>
                )
              })}
            </div>
          </div>
        </div>

        <div className="flex min-h-[520px] flex-col gap-5 lg:border-l lg:border-zinc-100 lg:pl-8">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <p className="text-[11px] text-muted-foreground">Selected total</p>
              <p className="mt-1 text-2xl font-light leading-none tabular-nums tracking-tight text-foreground">
                {formatConvertedTotal(selectedDaySummary, baseCurrency)}
              </p>
            </div>
            <div>
              <p className="text-[11px] text-muted-foreground">Charges</p>
              <p className="mt-1 text-2xl font-light leading-none tabular-nums tracking-tight text-foreground">
                {selectedBills.length}
              </p>
            </div>
          </div>

          <div className="border-t border-zinc-200/70 pt-4">
            <p className="text-[11px] text-muted-foreground/70">Selected day</p>
            <h3 className="mt-1 text-base font-medium text-foreground">
              {formatSelectedDate(selectedDate)}
            </h3>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto">
            {selectedBills.length === 0 ? (
              <div className="flex h-full min-h-[240px] flex-col items-center justify-center rounded-lg border border-dashed border-zinc-200 bg-zinc-50/50 px-6 text-center">
                <p className="text-sm font-medium text-foreground">No bills on this date</p>
                <p className="mt-1 max-w-[220px] text-xs text-muted-foreground">
                  Pick a marked day in the calendar to inspect upcoming charges.
                </p>
              </div>
            ) : (
              <ul className="divide-y divide-zinc-100">
                {selectedBills.map((bill) => {
                  const sub = bill.subscription
                  const cadence = FREQUENCY_SHORT[sub.frequency] ?? `/${sub.frequency.slice(0, 2)}`
                  const convertedAmount = convertMoneyAmount(
                    sub.amount,
                    sub.currency,
                    baseCurrency,
                    fxRates
                  )
                  const showConvertedAmount =
                    convertedAmount !== null &&
                    normalizeCurrencyCode(sub.currency) !== normalizeCurrencyCode(baseCurrency)
                  return (
                    <li key={`${sub.id}-${bill.dueDateISO}`}>
                      <button
                        type="button"
                        onClick={() => onEdit(sub)}
                        aria-label={`Open ${sub.name} preview`}
                        className="group grid w-full grid-cols-[auto_minmax(0,1fr)_auto_auto] items-center gap-2.5 rounded-lg px-2 py-2.5 text-left transition-colors hover:bg-zinc-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-900"
                      >
                        <SubscriptionBrandMark
                          name={sub.name}
                          sourceUrl={sub.source_url}
                          iconKey={sub.icon_key}
                          iconUrl={sub.icon_url}
                          size="sm"
                          dimmed={!sub.active}
                        />
                        <div className="min-w-0">
                          <p className="truncate text-[13px] font-medium tracking-tight text-zinc-900">
                            {sub.name}
                          </p>
                          <p className="mt-0.5 flex items-center gap-1 truncate text-[11px] text-zinc-400">
                            <span
                              className={cn(
                                bill.status === 'overdue' && 'text-rose-600',
                                bill.status === 'paid' && 'text-emerald-600'
                              )}
                            >
                              {getStatusLabel(bill.status)}
                            </span>
                            <span className="text-zinc-300">·</span>
                            <span className="truncate">
                              {sub.auto_post ? 'Auto-post' : 'Manual'}
                            </span>
                          </p>
                        </div>
                        <div className="shrink-0 text-right">
                          <p className="whitespace-nowrap text-[13px] tabular-nums text-zinc-900">
                            <span className="text-zinc-400">{getCurrencySymbol(sub.currency)}</span>
                            {sub.amount.toLocaleString()}
                            <span className="ml-1 text-[10px] text-zinc-400">{cadence}</span>
                          </p>
                          {showConvertedAmount && (
                            <p className="mt-0.5 whitespace-nowrap text-[10px] tabular-nums text-zinc-400">
                              {formatMoney(convertedAmount, baseCurrency)} equiv.
                            </p>
                          )}
                        </div>
                        <ChevronRight
                          className="size-3.5 shrink-0 text-zinc-300 transition-transform group-hover:translate-x-0.5 group-hover:text-zinc-600"
                          strokeWidth={1.5}
                          aria-hidden
                        />
                      </button>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </div>
      </div>
    </section>
  )
}
