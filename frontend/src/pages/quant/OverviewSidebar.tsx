import type { AccountOption } from '@/components/transactions/types'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import {
  SubscriptionPreviewDialog,
  buildSubscriptionDueDateMap,
  toCalendarDateKey,
  useSubscriptionChargeStats,
  useSubscriptionOccurrences,
} from '@/components/subscriptions'
import { SubscriptionCalendar } from '@/components/subscriptions/SubscriptionCalendar'
import { SubscriptionPaymentRow } from '@/components/subscriptions/SubscriptionPaymentRow'
import { useSubscriptions } from '@/components/subscriptions/api'
import { useAccountsForType } from '@/components/transactions/api'
import { MetricCard } from '@/components/ui/MetricCard'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import type {
  SubscriptionOccurrenceResponse,
  SubscriptionResponse,
} from '@/shared/api/generated/model'
import { useEffect, useMemo, useRef, useState } from 'react'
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

export { subscriptionPaymentDateLabel } from '@/components/subscriptions/SubscriptionPaymentRow'

interface UpcomingPaymentsCalendarProps {
  items: SubscriptionResponse[]
  occurrences: SubscriptionOccurrenceResponse[]
  selectedDateKey: string | null
  onSelectDate: (dateKey: string) => void
  visibleMonth: Date
  onVisibleMonthChange: (month: Date) => void
}

function UpcomingPaymentsCalendar({
  items,
  occurrences,
  selectedDateKey,
  onSelectDate,
  visibleMonth,
  onVisibleMonthChange,
}: UpcomingPaymentsCalendarProps) {
  const timezone = useProfileTimezone()
  const today = useMemo(
    () => dateFromLocalDateKey(getLocalDateKey(new Date(), timezone)),
    [timezone]
  )
  const dueDateMap = useMemo(
    () => buildSubscriptionDueDateMap(items, occurrences, visibleMonth),
    [items, occurrences, visibleMonth]
  )
  const selectedDate = useMemo(() => {
    if (!selectedDateKey) return undefined
    const [year, month, day] = selectedDateKey.split('-').map(Number)
    if (!year || !month || !day) return undefined
    return new Date(year, month - 1, day)
  }, [selectedDateKey])

  return (
    <div className="relative min-w-0">
      <SubscriptionCalendar
        month={visibleMonth}
        onMonthChange={onVisibleMonthChange}
        selected={selectedDate}
        onSelect={(date) => onSelectDate(toCalendarDateKey(date))}
        today={today}
        subscriptionsByDate={dueDateMap}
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

function UpcomingPaymentsLoading({ stacked = false }: { stacked?: boolean }) {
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
  const { data: occurrenceData, isError: occurrencesFailed } = useSubscriptionOccurrences(
    monthStart,
    monthEnd,
    asOf
  )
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
            <UpcomingPaymentsLoading stacked={stacked} />
          ) : (
            <div
              className={cn(layoutClasses.container, isEmpty && 'pointer-events-none select-none')}
              aria-disabled={isEmpty || undefined}
            >
              {isEmpty ? <p className="sr-only">No active subscriptions.</p> : null}
              <div ref={calendarRootRef} className={layoutClasses.calendar}>
                {occurrencesFailed ? (
                  <p role="alert" className="pb-3 text-sm text-muted-foreground">
                    Unable to load billing dates. Please refresh and retry.
                  </p>
                ) : null}
                <UpcomingPaymentsCalendar
                  items={subscriptionItems}
                  occurrences={occurrenceData ?? []}
                  selectedDateKey={selectedPaymentDateKey}
                  onSelectDate={setSelectedPaymentDateKey}
                  visibleMonth={visibleMonth}
                  onVisibleMonthChange={setVisibleMonth}
                />
              </div>
              <ul ref={paymentListRef} className="flex min-w-0 flex-1 flex-col">
                {isEmpty ? (
                  <EmptyPaymentPlaceholders />
                ) : (
                  visiblePayments.map((s) => {
                    const paymentDate = selectedPaymentDateKey ?? s.next_due_date ?? asOf

                    return (
                      <SubscriptionPaymentRow
                        key={`${paymentDate}:${s.id}`}
                        subscription={s}
                        paymentDate={paymentDate}
                        occurrence={occurrenceData?.find(
                          (item) => item.subscription_id === s.id && item.due_date === paymentDate
                        )}
                        baseCurrency={baseCurrency}
                        fxRates={fxRates}
                        onSelect={setPreviewing}
                      />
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
