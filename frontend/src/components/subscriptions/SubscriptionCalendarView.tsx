import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import type { AccountOption, MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { Calendar03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo, useState } from 'react'
import {
  type CompactCalendarItem,
  CompactSubscriptionCalendar,
} from './CompactSubscriptionCalendar'
import { SubscriptionAmountStack } from './SubscriptionAmountStack'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import { type ConvertedMoneySummary, summarizeConvertedMoney } from './currency'

interface SubscriptionCalendarViewProps {
  subscriptions: SubscriptionResponse[]
  accountsById?: Map<string, AccountOption>
  baseCurrency: string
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

function ConvertedSummaryAmount({ summary }: { summary: ConvertedMoneySummary }) {
  if (summary.totalCount > 0 && summary.convertedCount === 0) return 'FX pending'
  return (
    <span className="whitespace-nowrap tabular-nums">
      <MoneyParts
        amount={summary.amount}
        currency={summary.targetCurrency}
        options={{ minimumFractionDigits: 0, maximumFractionDigits: 2 }}
      />
      {isFullyConverted(summary) ? null : '+'}
    </span>
  )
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

function buildCalendarItemsByDate(bills: CalendarBill[]): Map<string, CompactCalendarItem[]> {
  const byDate = new Map<string, CompactCalendarItem[]>()

  for (const bill of bills) {
    const sub = bill.subscription
    const items = byDate.get(bill.dueDateISO) ?? []
    items.push({
      id: `${sub.id}-${bill.dueDateISO}`,
      name: sub.name,
      amount: sub.amount,
      currency: sub.currency,
    })
    byDate.set(bill.dueDateISO, items)
  }

  return byDate
}

export function SubscriptionCalendarView({
  subscriptions,
  accountsById = new Map(),
  baseCurrency,
  fxRates,
  today: todayProp,
  onEdit,
}: SubscriptionCalendarViewProps) {
  const timezone = useProfileTimezone()
  const today = useMemo(
    () => startOfLocalDay(todayProp ?? dateFromLocalDateKey(getLocalDateKey(new Date(), timezone))),
    [todayProp, timezone]
  )
  const [visibleMonth, setVisibleMonth] = useState(
    () => new Date(today.getFullYear(), today.getMonth(), 1)
  )
  const [selectedISO, setSelectedISO] = useState(() => toISODate(today))

  const range = useMemo(() => getCalendarRange(visibleMonth), [visibleMonth])
  const bills = useMemo(
    () => collectBillsForRange(subscriptions, range.start, range.end, today),
    [subscriptions, range.start, range.end, today]
  )

  const selectedDate = parseISODate(selectedISO)
  const selectedBills = useMemo(
    () => bills.filter((bill) => bill.dueDateISO === selectedISO),
    [bills, selectedISO]
  )
  const selectedDaySummary = summarizeBills(selectedBills, baseCurrency, fxRates)
  const monthBills = useMemo(
    () => bills.filter((bill) => bill.dueDate.getMonth() === visibleMonth.getMonth()),
    [bills, visibleMonth]
  )
  const calendarItemsByDate = useMemo(() => buildCalendarItemsByDate(monthBills), [monthBills])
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
          {monthBills.length} charges · <ConvertedSummaryAmount summary={monthSummary} />
          {isFullyConverted(monthSummary) ? ' converted' : ''}
        </span>
      </header>

      <div className="grid gap-x-10 gap-y-8 pt-6 lg:grid-cols-[minmax(240px,360px)_minmax(0,1fr)]">
        <div className="flex min-w-0 flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Previous month"
                onClick={() => moveMonth(-1)}
              >
                <HugeiconsIcon icon={ArrowLeft01Icon} size={14} strokeWidth={1.7} aria-hidden />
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
                <HugeiconsIcon icon={ArrowRight01Icon} size={14} strokeWidth={1.7} aria-hidden />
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

          <CompactSubscriptionCalendar
            monthDate={visibleMonth}
            itemsByDate={calendarItemsByDate}
            selectedDateKey={selectedISO}
            onSelectDate={setSelectedISO}
            today={today}
            showHeader={false}
            allowEmptySelection
            itemLabelSingular="charge"
            itemLabelPlural="charges"
            ariaSeparator=", "
            formatDateAriaLabel={(date) => formatSelectedDate(date)}
          />
        </div>

        <div className="flex min-h-[360px] flex-col gap-5 lg:border-l lg:border-zinc-100 lg:pl-8">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <p className="text-[11px] text-muted-foreground">Selected total</p>
              <p className="mt-1 text-2xl font-light leading-none tabular-nums tracking-tight text-foreground">
                <ConvertedSummaryAmount summary={selectedDaySummary} />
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
            <h3 className="text-base font-medium text-foreground">
              {formatSelectedDate(selectedDate)}
            </h3>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto">
            {selectedBills.length === 0 ? (
              <div
                className="flex h-full min-h-[240px] flex-col items-center justify-center gap-4 px-6 text-center"
                role="status"
              >
                <HugeiconsIcon
                  icon={Calendar03Icon}
                  size={20}
                  strokeWidth={1.6}
                  className="text-zinc-500"
                  aria-hidden
                />
                <div className="flex max-w-sm flex-col gap-1.5">
                  <p className="text-[13px] tracking-[-0.01em] text-zinc-500">
                    No bills on this date
                  </p>
                  <p className="text-[13px] tracking-[-0.01em] text-zinc-400">
                    Pick a marked day in the calendar to inspect upcoming charges.
                  </p>
                </div>
              </div>
            ) : (
              <ul className="divide-y divide-zinc-100">
                {selectedBills.map((bill) => {
                  const sub = bill.subscription
                  const account = accountsById.get(sub.account_id)
                  return (
                    <li key={`${sub.id}-${bill.dueDateISO}`}>
                      <button
                        type="button"
                        onClick={() => onEdit(sub)}
                        aria-label={`Edit ${sub.name} subscription`}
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
                          <div className="mt-0.5 flex min-w-0 flex-wrap items-center gap-1.5 text-[11px] text-zinc-400">
                            <span
                              className={cn(
                                bill.status === 'overdue' && 'text-rose-600',
                                bill.status === 'paid' && 'text-emerald-600'
                              )}
                            >
                              {getStatusLabel(bill.status)}
                            </span>
                            <span className="text-zinc-300">·</span>
                            <span>{sub.auto_post ? 'Auto-post' : 'Manual'}</span>
                            {account ? (
                              <AccountCardPill
                                value={account.name}
                                accountName={account.name}
                                cardLast4={account.card_last4}
                                network={account.card_network}
                                variant="account"
                                size="xs"
                                className="max-w-[7.5rem] border-transparent bg-zinc-50/80"
                                textClassName="max-w-[5.5rem]"
                              />
                            ) : null}
                          </div>
                        </div>
                        <SubscriptionAmountStack
                          subscription={sub}
                          baseCurrency={baseCurrency}
                          fxRates={fxRates}
                        />
                        <HugeiconsIcon
                          icon={ArrowRight01Icon}
                          size={14}
                          strokeWidth={1.5}
                          className="size-3.5 shrink-0 text-zinc-300 transition-transform group-hover:translate-x-0.5 group-hover:text-zinc-600"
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
