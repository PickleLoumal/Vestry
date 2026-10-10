import type { AccountOption } from '@/components/transactions/types'
import { SubscriptionCalendar } from '@/components/subscriptions/SubscriptionCalendar'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { VestryCard } from '@/components/ui/VestryCard'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import type {
  MarketQuote,
  SubscriptionOccurrenceResponse,
  SubscriptionResponse,
} from '@/shared/api/generated/model'
import { Calendar03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useCallback, useMemo, useState } from 'react'
import { SubscriptionPaymentRow } from './SubscriptionPaymentRow'
import { useSubscriptionOccurrences } from './api'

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
  occurrence: SubscriptionOccurrenceResponse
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
        occurrence,
      },
    ]
  })
  return bills.sort((a, b) => {
    if (a.dueDateISO !== b.dueDateISO) return a.dueDateISO.localeCompare(b.dueDateISO)
    return b.occurrence.amount - a.occurrence.amount
  })
}

export function SubscriptionCalendarView({
  subscriptions,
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
  const { data: occurrenceData, isError: occurrencesFailed } = useSubscriptionOccurrences(
    toISODate(range.start),
    toISODate(range.end),
    asOf
  )
  const bills = useMemo(
    () => collectBillsForRange(subscriptions, occurrenceData ?? []),
    [subscriptions, occurrenceData]
  )

  const selectedBills = useMemo(
    () => bills.filter((bill) => bill.dueDateISO === selectedISO),
    [bills, selectedISO]
  )
  const monthBills = useMemo(
    () => bills.filter((bill) => bill.dueDate.getMonth() === visibleMonth.getMonth()),
    [bills, visibleMonth]
  )
  const subscriptionsByDate = useMemo(() => {
    const result = new Map<string, SubscriptionResponse[]>()
    for (const bill of monthBills)
      result.set(bill.dueDateISO, [...(result.get(bill.dueDateISO) ?? []), bill.subscription])
    return result
  }, [monthBills])
  const selectedDateValue = useMemo(() => parseISODate(selectedISO), [selectedISO])

  const handleMonthChange = useCallback(
    (nextMonth: Date) => {
      setVisibleMonth(nextMonth)
      const selectedDay = parseISODate(selectedISO).getDate()
      setSelectedISO(toISODate(dateInMonth(nextMonth, selectedDay)))
    },
    [selectedISO]
  )

  return (
    <section aria-label="Subscription billing calendar">
      <OverviewSectionTitle>Billing calendar</OverviewSectionTitle>
      <VestryCard padding="md" className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}>
        <div className="grid gap-x-10 gap-y-8 lg:grid-cols-[minmax(240px,360px)_minmax(0,1fr)]">
          <div className="relative min-w-0">
            <SubscriptionCalendar
              month={visibleMonth}
              onMonthChange={handleMonthChange}
              selected={selectedDateValue}
              onSelect={(date) => setSelectedISO(toISODate(date))}
              today={today}
              subscriptionsByDate={subscriptionsByDate}
            />
          </div>

          <div className="flex min-h-[360px] flex-col gap-5 lg:border-l lg:border-border-soft lg:pl-8">
            <div className="-mx-3 min-h-0 flex-1 overflow-y-auto px-3">
              {occurrencesFailed ? (
                <p role="alert" className="py-6 text-sm text-muted-foreground">
                  Unable to load billing dates. Please refresh and retry.
                </p>
              ) : selectedBills.length === 0 ? (
                <output className="flex h-full min-h-[240px] flex-col items-center justify-center gap-4 px-6 text-center">
                  <HugeiconsIcon
                    icon={Calendar03Icon}
                    size={20}
                    strokeWidth={1.6}
                    className="text-muted-foreground"
                    aria-hidden
                  />
                  <div className="flex max-w-sm flex-col gap-1.5">
                    <p className="text-[13px] tracking-[-0.01em] text-muted-foreground">
                      No bills on this date
                    </p>
                    <p className="text-[13px] tracking-[-0.01em] text-subtle">
                      Pick a marked day in the calendar to inspect charges.
                    </p>
                  </div>
                </output>
              ) : (
                <ul>
                  {selectedBills.map((bill) => (
                    <SubscriptionPaymentRow
                      key={`${bill.subscription.id}-${bill.dueDateISO}`}
                      subscription={bill.subscription}
                      paymentDate={bill.dueDateISO}
                      occurrence={bill.occurrence}
                      baseCurrency={baseCurrency}
                      fxRates={fxRates}
                      onSelect={onEdit}
                      actionLabel="Edit"
                      amountPresentation="tag"
                      separators={false}
                    />
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      </VestryCard>
    </section>
  )
}
