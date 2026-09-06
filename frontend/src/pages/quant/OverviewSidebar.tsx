import { MoneyParts } from '@/components/common/MoneyParts'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import {
  SubscriptionAmountStack,
  SubscriptionPreviewDialog,
  buildSubscriptionDueDateMap,
  dateKeysToLocalDates,
  summarizeConvertedMoney,
  toCalendarDateKey,
  useSubscriptionChargeStats,
  useSubscriptionOccurrences,
} from '@/components/subscriptions'
import { SubscriptionBrandMark } from '@/components/subscriptions/SubscriptionBrandMark'
import { useSubscriptions } from '@/components/subscriptions/api'
import { useAccountsForType } from '@/components/transactions/api'
import {
  Calendar,
  calendarEnlargedClassName,
  calendarEnlargedClassNames,
} from '@/components/ui/calendar'
import { VestryCalendarMonthHeader } from '@/components/ui/VestryCalendarMonthHeader'
import { MetricCard } from '@/components/ui/MetricCard'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import type {
  AccountOption,
  MarketQuote,
  SubscriptionOccurrenceResponse,
  SubscriptionResponse,
} from '@/shared/api/generated/model'
import { RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { MonthCaptionProps } from 'react-day-picker'
import { useOutletContext } from 'react-router'
import { OverviewSectionTitle } from './OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'

export { buildSubscriptionDueDateMap as buildDueDateMap }
export { resolveSubscriptionAmountDisplay } from '@/components/subscriptions'

function upcomingSubscriptions(items: SubscriptionResponse[]) {
  return [...items]
    .filter((s) => s.active && s.next_due_date)
    .sort((a, b) => (a.next_due_date ?? '').localeCompare(b.next_due_date ?? ''))
    .slice(0, 6)
}

export function subscriptionsForDate(
  items: SubscriptionResponse[],
  occurrences: SubscriptionOccurrenceResponse[],
  dateKey: string | null
) {
  if (!dateKey) return []
  const ids = new Set(
    occurrences.filter((item) => item.due_date === dateKey).map((item) => item.subscription_id)
  )
  return items.filter((item) => ids.has(item.id)).sort((a, b) => a.name.localeCompare(b.name))
}

function accountById(accounts: AccountOption[], accountId: string): AccountOption | null {
  return accounts.find((account) => account.id === accountId) ?? null
}

function ordinalDay(day: number): string {
  const remainder100 = day % 100
  if (remainder100 >= 11 && remainder100 <= 13) return `${day}th`
  if (day % 10 === 1) return `${day}st`
  if (day % 10 === 2) return `${day}nd`
  if (day % 10 === 3) return `${day}rd`
  return `${day}th`
}

export function subscriptionPaymentDateLabel(dateKey: string): string {
  const [year, month, day] = dateKey.split('-').map(Number)
  if (!year || !month || !day) return dateKey
  const monthLabel = new Intl.DateTimeFormat('en-US', { month: 'long' }).format(
    new Date(year, month - 1, day)
  )
  return `${ordinalDay(day)}, ${monthLabel}`
}

interface UpcomingPaymentsCalendarProps {
  items: SubscriptionResponse[]
  occurrences: SubscriptionOccurrenceResponse[]
  selectedDateKey: string | null
  onSelectDate: (dateKey: string) => void
  visibleMonth: Date
  onVisibleMonthChange: (month: Date) => void
  baseCurrency: string
  fxRates: MarketQuote[] | undefined
}

function UpcomingPaymentsCalendar({
  items,
  occurrences,
  selectedDateKey,
  onSelectDate,
  visibleMonth,
  onVisibleMonthChange,
  baseCurrency,
  fxRates,
}: UpcomingPaymentsCalendarProps) {
  const timezone = useProfileTimezone()
  const today = useMemo(
    () => dateFromLocalDateKey(getLocalDateKey(new Date(), timezone)),
    [timezone]
  )
  const currentMonth = useMemo(
    () => new Date(today.getFullYear(), today.getMonth(), 1),
    [today]
  )
  const dueDateMap = useMemo(
    () => buildSubscriptionDueDateMap(items, occurrences, visibleMonth),
    [items, occurrences, visibleMonth]
  )
  const markedDates = useMemo(() => dateKeysToLocalDates(dueDateMap.keys()), [dueDateMap])
  const selectedDate = useMemo(() => {
    if (!selectedDateKey) return undefined
    const [year, month, day] = selectedDateKey.split('-').map(Number)
    if (!year || !month || !day) return undefined
    return new Date(year, month - 1, day)
  }, [selectedDateKey])
  const monthPayments = useMemo(() => Array.from(dueDateMap.values()).flat(), [dueDateMap])
  const monthTotal = useMemo(
    () =>
      summarizeConvertedMoney(
        monthPayments,
        baseCurrency,
        fxRates,
        (payment) => payment.amount,
        (payment) => payment.currency
      ),
    [baseCurrency, fxRates, monthPayments]
  )
  const isFullyConverted = monthTotal.convertedCount === monthTotal.totalCount
  const headerSummary =
    monthTotal.totalCount > 0 && monthTotal.convertedCount === 0 ? (
      'FX pending'
    ) : (
      <>
        <MoneyParts
          amount={monthTotal.amount}
          currency={monthTotal.targetCurrency}
          options={{ minimumFractionDigits: 0, maximumFractionDigits: 2 }}
        />
        {isFullyConverted ? null : '+'}
      </>
    )

  const returnToToday = useCallback(() => {
    onVisibleMonthChange(currentMonth)
    onSelectDate(toCalendarDateKey(today))
  }, [currentMonth, onSelectDate, onVisibleMonthChange, today])

  const MonthCaption = useCallback(
    (props: MonthCaptionProps) => (
      <VestryCalendarMonthHeader
        {...props}
        currentMonth={currentMonth}
        onReturnToCurrentMonth={returnToToday}
        meta={headerSummary}
      />
    ),
    [currentMonth, headerSummary, returnToToday]
  )

  return (
    <div className="relative min-w-0">
      <Calendar
        mode="single"
        month={visibleMonth}
        onMonthChange={onVisibleMonthChange}
        selected={selectedDate}
        onSelect={(nextDate) => {
          if (!nextDate) return
          onSelectDate(toCalendarDateKey(nextDate))
          onVisibleMonthChange(new Date(nextDate.getFullYear(), nextDate.getMonth(), 1))
        }}
        today={today}
        weekStartsOn={1}
        showOutsideDays
        fixedWeeks
        modifiers={{ marked: markedDates }}
        components={{ Nav: () => <></>, MonthCaption }}
        className={calendarEnlargedClassName}
        classNames={{ ...calendarEnlargedClassNames, weekdays: 'flex pb-2' }}
      />
    </div>
  )
}

const EMPTY_PAYMENT_PLACEHOLDERS = ['empty-a', 'empty-b', 'empty-c'] as const

function upcomingPaymentsLayoutClasses(stacked: boolean) {
  return {
    container: cn('flex flex-col gap-4', !stacked && 'sm:flex-row sm:items-start sm:gap-5'),
    calendar: cn('w-full shrink-0', !stacked && 'max-w-[22rem] sm:w-[22rem]'),
  }
}

function EmptyPaymentPlaceholders() {
  return (
    <>
      {EMPTY_PAYMENT_PLACEHOLDERS.map((key) => (
        <li key={key} className="border-t border-zinc-100 first:border-t-0" aria-hidden>
          <div className="flex w-full min-w-0 items-center gap-3 py-3">
            <span className="size-8 shrink-0 rounded-full bg-zinc-100" />
            <div className="flex min-w-0 flex-1 items-center gap-3">
              <span className="h-3.5 w-24 rounded-sm bg-zinc-100" />
              <span className="h-3 w-14 rounded-sm bg-zinc-100" />
              <span className="ms-auto h-3.5 w-28 rounded-sm bg-zinc-100" />
            </div>
          </div>
        </li>
      ))}
    </>
  )
}

function UpcomingPaymentsLoading({
  baseCurrency,
  fxRates,
  stacked = false,
}: {
  baseCurrency: string
  fxRates: MarketQuote[] | undefined
  stacked?: boolean
}) {
  const layoutClasses = upcomingPaymentsLayoutClasses(stacked)
  return (
    <div
      className={cn('pointer-events-none select-none opacity-[0.38]', layoutClasses.container)}
      aria-label="Loading upcoming payments"
    >
      <div className={layoutClasses.calendar}>
        <UpcomingPaymentsCalendar
          items={[]}
          occurrences={[]}
          selectedDateKey={null}
          onSelectDate={() => {}}
          visibleMonth={new Date()}
          onVisibleMonthChange={() => {}}
          baseCurrency={baseCurrency}
          fxRates={fxRates}
        />
      </div>
      <ul className="flex min-w-0 flex-1 flex-col">
        <EmptyPaymentPlaceholders />
      </ul>
    </div>
  )
}

export interface OverviewSidebarProps {
  className?: string
  baseCurrency: string
  stacked?: boolean
}

export function OverviewSidebar({
  className,
  baseCurrency,
  stacked = false,
}: OverviewSidebarProps) {
  const timezone = useProfileTimezone()
  const asOf = getLocalDateKey(new Date(), timezone)
  const { data: subData, isLoading: subLoading } = useSubscriptions(true, asOf)
  const todayDate = dateFromLocalDateKey(asOf)
  const [visibleMonth, setVisibleMonth] = useState(
    () => new Date(todayDate.getFullYear(), todayDate.getMonth(), 1)
  )
  const monthStart = getLocalDateKey(
    new Date(visibleMonth.getFullYear(), visibleMonth.getMonth(), 1),
    timezone
  )
  const monthEnd = getLocalDateKey(
    new Date(visibleMonth.getFullYear(), visibleMonth.getMonth() + 1, 0),
    timezone
  )
  const { data: occurrenceData } = useSubscriptionOccurrences(monthStart, monthEnd, asOf)
  const { data: accountsData } = useAccountsForType('expense')
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()
  const fxRates = layoutContext?.marketData?.fx_rates
  const subscriptionItems = subData?.items ?? []
  const accounts = accountsData?.source_accounts ?? []
  const calendarRootRef = useRef<HTMLDivElement | null>(null)
  const paymentListRef = useRef<HTMLUListElement | null>(null)
  const [selectedPaymentDateKey, setSelectedPaymentDateKey] = useState<string | null>(null)
  const [previewing, setPreviewing] = useState<SubscriptionResponse | null>(null)
  const upcoming = useMemo(() => upcomingSubscriptions(subscriptionItems), [subscriptionItems])
  const selectedPayments = useMemo(
    () => subscriptionsForDate(subscriptionItems, occurrenceData ?? [], selectedPaymentDateKey),
    [subscriptionItems, occurrenceData, selectedPaymentDateKey]
  )
  const visiblePayments = selectedPaymentDateKey ? selectedPayments : upcoming
  const { stats: previewStats } = useSubscriptionChargeStats(previewing)

  useEffect(() => {
    if (!selectedPaymentDateKey) return

    const handlePointerDown = (event: PointerEvent) => {
      const target = event.target
      if (!(target instanceof Node)) return
      if (calendarRootRef.current?.contains(target)) return
      if (paymentListRef.current?.contains(target)) return

      setSelectedPaymentDateKey(null)
    }

    document.addEventListener('pointerdown', handlePointerDown)
    return () => document.removeEventListener('pointerdown', handlePointerDown)
  }, [selectedPaymentDateKey])

  const isEmpty = !subLoading && upcoming.length === 0
  const layoutClasses = upcomingPaymentsLayoutClasses(stacked)

  return (
    <div className={cn('flex min-w-0 flex-col', className)}>
      <OverviewSectionTitle id="overview-upcoming-payments-heading">
        Upcoming payments
      </OverviewSectionTitle>
      <MetricCard
        as="section"
        padding="md"
        aria-labelledby="overview-upcoming-payments-heading"
        className={cn(OVERVIEW_OUTER_CARD_SHADOW_CLASS, isEmpty && 'opacity-[0.38]')}
        contentClassName="flex flex-col"
      >
        <div>
          {subLoading ? (
            <UpcomingPaymentsLoading
              baseCurrency={baseCurrency}
              fxRates={fxRates}
              stacked={stacked}
            />
          ) : (
            <div
              className={cn(layoutClasses.container, isEmpty && 'pointer-events-none select-none')}
              aria-disabled={isEmpty || undefined}
            >
              {isEmpty ? <p className="sr-only">No active subscriptions.</p> : null}
              <div ref={calendarRootRef} className={layoutClasses.calendar}>
                <UpcomingPaymentsCalendar
                  items={subscriptionItems}
                  occurrences={occurrenceData ?? []}
                  selectedDateKey={selectedPaymentDateKey}
                  onSelectDate={setSelectedPaymentDateKey}
                  visibleMonth={visibleMonth}
                  onVisibleMonthChange={setVisibleMonth}
                  baseCurrency={baseCurrency}
                  fxRates={fxRates}
                />
              </div>
              <ul ref={paymentListRef} className="flex min-w-0 flex-1 flex-col">
                {isEmpty ? (
                  <EmptyPaymentPlaceholders />
                ) : (
                  visiblePayments.map((s) => {
                    const paymentDate = selectedPaymentDateKey ?? s.next_due_date ?? asOf

                    return (
                      <li
                        key={`${paymentDate}:${s.id}`}
                        className="border-t border-zinc-100 first:border-t-0"
                      >
                        <button
                          type="button"
                          aria-label={`Preview ${s.name} subscription`}
                          className="flex w-full min-w-0 items-center gap-3 rounded-md py-3 text-left transition-colors hover:bg-zinc-50/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-2 focus-visible:ring-offset-white"
                          onClick={() => setPreviewing(s)}
                        >
                          <SubscriptionBrandMark
                            name={s.name}
                            sourceUrl={s.source_url}
                            iconSource={s.icon_source}
                            iconUrl={s.icon_url}
                            size="sm"
                            dimmed={!s.active}
                          />
                          <div className="vestry-type-small flex min-w-0 flex-1 items-center gap-3">
                            <div className="flex min-w-0 items-center gap-2">
                              <span className="min-w-0 truncate text-[13px] font-medium leading-tight text-foreground">
                                {s.name}
                              </span>
                              <span className="flex shrink-0 items-center gap-1 text-muted-foreground">
                                <HugeiconsIcon
                                  icon={RepeatIcon}
                                  size={12}
                                  strokeWidth={1.7}
                                  className="shrink-0 text-zinc-400"
                                  aria-hidden
                                />
                                <span>{subscriptionPaymentDateLabel(paymentDate)}</span>
                              </span>
                            </div>
                            <div className="ms-auto shrink-0 text-muted-foreground">
                              <SubscriptionAmountStack
                                subscription={s}
                                baseCurrency={baseCurrency}
                                fxRates={fxRates}
                              />
                            </div>
                          </div>
                        </button>
                      </li>
                    )
                  })
                )}
              </ul>
            </div>
          )}
        </div>
      </MetricCard>
      <SubscriptionPreviewDialog
        open={previewing !== null}
        subscription={previewing}
        stats={previewStats}
        accountName={previewing ? accountById(accounts, previewing.account_id)?.name : null}
        onOpenChange={(open) => {
          if (!open) setPreviewing(null)
        }}
      />
    </div>
  )
}
