import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { MoneyParts } from '@/components/common/MoneyParts'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import {
  CompactSubscriptionCalendar,
  SubscriptionAmountStack,
  SubscriptionPreviewDialog,
  buildSubscriptionDueDateMap,
  summarizeConvertedMoney,
  useSubscriptionChargeStats,
  useSubscriptionOccurrences,
} from '@/components/subscriptions'
import { SubscriptionBrandMark } from '@/components/subscriptions/SubscriptionBrandMark'
import { useSubscriptions } from '@/components/subscriptions/api'
import { useAccountsForType } from '@/components/transactions/api'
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
import { format, parseISO } from 'date-fns'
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

function formatSubscriptionDueDate(date: string): string {
  try {
    return format(parseISO(date), 'MMM d, yyyy')
  } catch {
    return date
  }
}

function accountById(accounts: AccountOption[], accountId: string): AccountOption | null {
  return accounts.find((account) => account.id === accountId) ?? null
}

interface UpcomingPaymentsCalendarProps {
  items: SubscriptionResponse[]
  occurrences: SubscriptionOccurrenceResponse[]
  selectedDateKey: string | null
  onSelectDate: (dateKey: string) => void
  baseCurrency: string
  fxRates: MarketQuote[] | undefined
}

function UpcomingPaymentsCalendar({
  items,
  occurrences,
  selectedDateKey,
  onSelectDate,
  baseCurrency,
  fxRates,
}: UpcomingPaymentsCalendarProps) {
  const timezone = useProfileTimezone()
  const today = useMemo(
    () => dateFromLocalDateKey(getLocalDateKey(new Date(), timezone)),
    [timezone]
  )
  const monthDate = useMemo(() => new Date(today.getFullYear(), today.getMonth(), 1), [today])
  const dueDateMap = useMemo(
    () => buildSubscriptionDueDateMap(items, occurrences, monthDate),
    [items, occurrences, monthDate]
  )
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

  return (
    <CompactSubscriptionCalendar
      monthDate={monthDate}
      itemsByDate={dueDateMap}
      selectedDateKey={selectedDateKey}
      onSelectDate={onSelectDate}
      today={today}
      headerSummary={headerSummary}
      heatTone="muted"
      className={cn(
        '!mt-0 !pt-0 [&>div:last-child]:px-0',
        // Scale the day grid with the wider Overview column: taller rows and
        // larger day circles so the calendar grows proportionally.
        '[&>div:last-child>button]:h-10 [&>div:last-child>button>span]:size-7 [&>div:last-child>button>span]:text-[12px]'
      )}
    />
  )
}

const EMPTY_PAYMENT_PLACEHOLDERS = ['empty-a', 'empty-b', 'empty-c'] as const

function EmptyPaymentPlaceholders() {
  return (
    <>
      {EMPTY_PAYMENT_PLACEHOLDERS.map((key) => (
        <li key={key} className="border-t border-zinc-100 first:border-t-0" aria-hidden>
          <div className="flex w-full min-w-0 items-center gap-3 py-3">
            <span className="size-8 shrink-0 rounded-full bg-zinc-100" />
            <div className="min-w-0 flex-1">
              <div className="flex min-w-0 items-baseline justify-between gap-3">
                <span className="h-3.5 w-24 rounded-sm bg-zinc-100" />
                <span className="h-3.5 w-28 rounded-sm bg-zinc-100" />
              </div>
              <div className="mt-2 flex min-w-0 items-center justify-between gap-3">
                <span className="h-3 w-14 rounded-sm bg-zinc-100" />
                <span className="h-3 w-16 rounded-sm bg-zinc-100" />
              </div>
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
}: {
  baseCurrency: string
  fxRates: MarketQuote[] | undefined
}) {
  return (
    <div
      className="pointer-events-none flex flex-col gap-4 select-none opacity-[0.38] sm:flex-row sm:items-start sm:gap-5"
      aria-label="Loading upcoming payments"
    >
      <div className="w-full max-w-[22rem] shrink-0 sm:w-[22rem]">
        <UpcomingPaymentsCalendar
          items={[]}
          selectedDateKey={null}
          onSelectDate={() => {}}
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
}

export function OverviewSidebar({ className, baseCurrency }: OverviewSidebarProps) {
  const timezone = useProfileTimezone()
  const asOf = getLocalDateKey(new Date(), timezone)
  const { data: subData, isLoading: subLoading } = useSubscriptions(true, asOf)
  const monthDate = dateFromLocalDateKey(asOf)
  const monthStart = getLocalDateKey(
    new Date(monthDate.getFullYear(), monthDate.getMonth(), 1),
    timezone
  )
  const monthEnd = getLocalDateKey(
    new Date(monthDate.getFullYear(), monthDate.getMonth() + 1, 0),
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
    () =>
      subscriptionsForDate(subscriptionItems, occurrenceData ?? [], selectedPaymentDateKey),
    [subscriptionItems, occurrenceData, selectedPaymentDateKey]
  )
  const visiblePayments = selectedPaymentDateKey ? selectedPayments : upcoming
  const { stats: previewStats, isLoading: isPreviewStatsLoading } =
    useSubscriptionChargeStats(previewing)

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
            <UpcomingPaymentsLoading baseCurrency={baseCurrency} fxRates={fxRates} />
          ) : (
            <div
              className={cn(
                'flex flex-col gap-4 sm:flex-row sm:items-start sm:gap-5',
                isEmpty && 'pointer-events-none select-none'
              )}
              aria-disabled={isEmpty || undefined}
            >
              {isEmpty ? <p className="sr-only">No active subscriptions.</p> : null}
              <div ref={calendarRootRef} className="w-full max-w-[22rem] shrink-0 sm:w-[22rem]">
                <UpcomingPaymentsCalendar
                  items={subscriptionItems}
                  occurrences={occurrenceData ?? []}
                  selectedDateKey={selectedPaymentDateKey}
                  onSelectDate={setSelectedPaymentDateKey}
                  baseCurrency={baseCurrency}
                  fxRates={fxRates}
                />
              </div>
              <ul ref={paymentListRef} className="flex min-w-0 flex-1 flex-col">
                {isEmpty ? (
                  <EmptyPaymentPlaceholders />
                ) : (
                  visiblePayments.map((s) => {
                    const account = accountById(accounts, s.account_id)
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
                            iconKey={s.icon_key}
                            iconUrl={s.icon_url}
                            size="sm"
                            dimmed={!s.active}
                          />
                          <div className="vestry-type-small min-w-0 flex-1">
                            <div className="flex min-w-0 items-baseline justify-between gap-3">
                              <span className="min-w-0 truncate text-[13px] font-medium leading-tight text-foreground">
                                {s.name}
                              </span>
                              <span className="flex shrink-0 items-center gap-x-2 text-right text-muted-foreground">
                                <HugeiconsIcon
                                  icon={RepeatIcon}
                                  size={12}
                                  strokeWidth={1.7}
                                  className="shrink-0 text-zinc-400"
                                  aria-hidden
                                />
                                <span>{formatSubscriptionDueDate(paymentDate)}</span>
                                <span aria-hidden>·</span>
                                <span className="capitalize">{s.schedule.frequency}</span>
                              </span>
                            </div>
                            <div className="mt-1 flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-1 text-muted-foreground">
                              <SubscriptionAmountStack
                                subscription={s}
                                baseCurrency={baseCurrency}
                                fxRates={fxRates}
                              />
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
        isLoadingCharges={isPreviewStatsLoading}
        accountName={previewing ? accountById(accounts, previewing.account_id)?.name : null}
        onOpenChange={(open) => {
          if (!open) setPreviewing(null)
        }}
      />
    </div>
  )
}
