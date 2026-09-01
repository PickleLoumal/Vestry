import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import {
  Calendar,
  calendarEnlargedClassName,
  calendarEnlargedClassNames,
} from '@/components/ui/calendar'
import { VestryCalendarMonthHeader } from '@/components/ui/VestryCalendarMonthHeader'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import type {
  AccountOption,
  MarketQuote,
  SubscriptionOccurrenceResponse,
  SubscriptionResponse,
} from '@/shared/api/generated/model'
import { Calendar03Icon, RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useCallback, useMemo, useState } from 'react'
import type { MonthCaptionProps } from 'react-day-picker'
import { SubscriptionAmountStack } from './SubscriptionAmountStack'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import { useSubscriptionOccurrences } from './api'
import { type ConvertedMoneySummary, summarizeConvertedMoney } from './currency'
import { dateKeysToLocalDates, toCalendarDateKey } from './subscriptionCalendarUtils'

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

function dateInMonth(monthDate: Date, day: number): Date {
  const lastDay = new Date(monthDate.getFullYear(), monthDate.getMonth() + 1, 0).getDate()
  return new Date(monthDate.getFullYear(), monthDate.getMonth(), Math.min(day, lastDay))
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
  occurrences: SubscriptionOccurrenceResponse[]
): CalendarBill[] {
  const subscriptionsById = new Map(subscriptions.map((item) => [item.id, item]))
  const bills = occurrences.flatMap((occurrence): CalendarBill[] => {
    const subscription = subscriptionsById.get(occurrence.subscription_id)
    if (!subscription) return []
    return [
      {
        subscription,
        dueDate: parseISODate(occurrence.due_date),
        dueDateISO: occurrence.due_date,
        status:
          occurrence.status === 'posted'
            ? 'paid'
            : occurrence.status === 'overdue'
              ? 'overdue'
              : 'pending',
      },
    ]
  })
  return bills.sort((a, b) => {
    if (a.dueDateISO !== b.dueDateISO) return a.dueDateISO.localeCompare(b.dueDateISO)
    return b.subscription.amount - a.subscription.amount
  })
}

function formatSelectedDate(date: Date): string {
  return new Intl.DateTimeFormat('en-HK', {
    weekday: 'long',
    month: 'short',
    day: 'numeric',
  }).format(date)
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

function buildChargeCountByDate(bills: CalendarBill[]): Map<string, number> {
  const byDate = new Map<string, number>()
  for (const bill of bills) {
    byDate.set(bill.dueDateISO, (byDate.get(bill.dueDateISO) ?? 0) + 1)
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
  const asOf = getLocalDateKey(today, timezone)
  const { data: occurrenceData } = useSubscriptionOccurrences(
    toISODate(range.start),
    toISODate(range.end),
    asOf
  )
  const bills = useMemo(
    () => collectBillsForRange(subscriptions, occurrenceData ?? []),
    [subscriptions, occurrenceData]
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
  const chargeCountByDate = useMemo(() => buildChargeCountByDate(monthBills), [monthBills])
  const markedDates = useMemo(
    () => dateKeysToLocalDates(chargeCountByDate.keys()),
    [chargeCountByDate]
  )
  const monthSummary = summarizeBills(monthBills, baseCurrency, fxRates)
  const selectedDateValue = useMemo(() => parseISODate(selectedISO), [selectedISO])
  const currentMonth = useMemo(
    () => new Date(today.getFullYear(), today.getMonth(), 1),
    [today]
  )

  const handleMonthChange = useCallback(
    (nextMonth: Date) => {
      setVisibleMonth(nextMonth)
      const selectedDay = parseISODate(selectedISO).getDate()
      setSelectedISO(toISODate(dateInMonth(nextMonth, selectedDay)))
    },
    [selectedISO]
  )

  const returnToToday = useCallback(() => {
    setVisibleMonth(currentMonth)
    setSelectedISO(toISODate(today))
  }, [currentMonth, today])

  const MonthCaption = useCallback(
    (props: MonthCaptionProps) => (
      <VestryCalendarMonthHeader
        {...props}
        currentMonth={currentMonth}
        onReturnToCurrentMonth={returnToToday}
      />
    ),
    [currentMonth, returnToToday]
  )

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
        <div className="relative min-w-0">
          <Calendar
            mode="single"
            month={visibleMonth}
            onMonthChange={handleMonthChange}
            selected={selectedDateValue}
            onSelect={(nextDate) => {
              if (!nextDate) return
              setSelectedISO(toISODate(nextDate))
              setVisibleMonth(new Date(nextDate.getFullYear(), nextDate.getMonth(), 1))
            }}
            today={today}
            weekStartsOn={1}
            showOutsideDays
            fixedWeeks
            modifiers={{ marked: markedDates }}
            labels={{
              labelDayButton: (date, modifiers) => {
                const dateLabel = formatSelectedDate(date)
                const chargeCount = chargeCountByDate.get(toCalendarDateKey(date)) ?? 0
                const parts = [dateLabel]
                if (chargeCount > 0) {
                  parts.push(`${chargeCount} ${chargeCount === 1 ? 'charge' : 'charges'}`)
                } else {
                  parts.push('no charges')
                }
                if (modifiers.today) parts.push('today')
                if (modifiers.selected) parts.push('selected')
                return parts.join(', ')
              },
            }}
            components={{ Nav: () => <></>, MonthCaption }}
            className={calendarEnlargedClassName}
            classNames={calendarEnlargedClassNames}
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
              <output className="flex h-full min-h-[240px] flex-col items-center justify-center gap-4 px-6 text-center">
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
              </output>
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
                          iconSource={sub.icon_source}
                          iconUrl={sub.icon_url}
                          size="sm"
                          dimmed={!sub.active}
                        />
                        <div className="flex min-w-0 items-center gap-1.5">
                          <p className="truncate text-[13px] font-medium tracking-tight text-zinc-900">
                            {sub.name}
                          </p>
                          {sub.auto_post ? (
                            <HugeiconsIcon
                              icon={RepeatIcon}
                              size={12}
                              strokeWidth={1.8}
                              className="size-3 shrink-0 text-emerald-600"
                              aria-label="Automatic posting enabled"
                            />
                          ) : null}
                          {account ? (
                            <AccountCardPill
                              value={account.name}
                              accountName={account.name}
                              cardLast4={account.card_last4}
                              network={account.card_network}
                              variant="account"
                              size="xs"
                              className="max-w-[7.5rem] shrink-0 border-transparent bg-zinc-50/80"
                              textClassName="max-w-[5.5rem]"
                            />
                          ) : null}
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
