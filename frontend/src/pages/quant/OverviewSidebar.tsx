import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import {
  CompactSubscriptionCalendar,
  SubscriptionAmountStack,
  SubscriptionPreviewDialog,
  buildSubscriptionDueDateMap,
  useSubscriptionChargeStats,
} from '@/components/subscriptions'
import { SubscriptionBrandMark } from '@/components/subscriptions/SubscriptionBrandMark'
import { useSubscriptions } from '@/components/subscriptions/api'
import { useAccountsForType } from '@/components/transactions/api'
import { MetricCard } from '@/components/ui/MetricCard'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import type { AccountOption, SubscriptionResponse } from '@/shared/api/generated/model'
import { RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { format, parseISO } from 'date-fns'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useOutletContext } from 'react-router-dom'

export { buildSubscriptionDueDateMap as buildDueDateMap }
export { resolveSubscriptionAmountDisplay } from '@/components/subscriptions'

function upcomingSubscriptions(items: SubscriptionResponse[]) {
  return [...items]
    .filter((s) => s.active)
    .sort((a, b) => a.next_due_date.localeCompare(b.next_due_date))
    .slice(0, 6)
}

export function subscriptionsForDate(items: SubscriptionResponse[], dateKey: string | null) {
  if (!dateKey) return []

  return [...items]
    .filter(
      (s) =>
        s.active &&
        (s.next_due_date.slice(0, 10) === dateKey ||
          (s.paid_occurrence_dates ?? []).some((paidDate) => paidDate.slice(0, 10) === dateKey))
    )
    .sort((a, b) => a.next_due_date.localeCompare(b.next_due_date) || a.name.localeCompare(b.name))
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
  selectedDateKey: string | null
  onSelectDate: (dateKey: string) => void
}

function UpcomingPaymentsCalendar({
  items,
  selectedDateKey,
  onSelectDate,
}: UpcomingPaymentsCalendarProps) {
  const timezone = useProfileTimezone()
  const today = useMemo(
    () => dateFromLocalDateKey(getLocalDateKey(new Date(), timezone)),
    [timezone]
  )
  const monthDate = useMemo(() => new Date(today.getFullYear(), today.getMonth(), 1), [today])
  const dueDateMap = useMemo(
    () => buildSubscriptionDueDateMap(items, monthDate),
    [items, monthDate]
  )

  return (
    <CompactSubscriptionCalendar
      monthDate={monthDate}
      itemsByDate={dueDateMap}
      selectedDateKey={selectedDateKey}
      onSelectDate={onSelectDate}
      today={today}
      headerCountLabel="charges"
    />
  )
}

const EMPTY_PAYMENT_PLACEHOLDERS = ['empty-a', 'empty-b', 'empty-c'] as const

function EmptyPaymentPlaceholders() {
  return (
    <>
      {EMPTY_PAYMENT_PLACEHOLDERS.map((key) => (
        <li key={key} className="border-t border-zinc-100 first:border-t-0" aria-hidden>
          <div className="flex w-full min-w-0 items-center gap-3 px-2 py-3">
            <span className="size-8 shrink-0 rounded-full bg-zinc-100" />
            <div className="min-w-0 flex-1">
              <div className="flex min-w-0 items-baseline justify-between gap-3">
                <span className="h-3.5 w-24 rounded-sm bg-zinc-100" />
                <span className="h-3.5 w-14 rounded-sm bg-zinc-100" />
              </div>
              <div className="mt-2 flex min-w-0 items-center justify-between gap-3">
                <span className="h-3 w-28 rounded-sm bg-zinc-100" />
                <span className="h-3 w-16 rounded-sm bg-zinc-100" />
              </div>
            </div>
          </div>
        </li>
      ))}
    </>
  )
}

function UpcomingPaymentsLoading() {
  return (
    <div
      className="pointer-events-none select-none opacity-[0.38]"
      aria-label="Loading upcoming payments"
    >
      <UpcomingPaymentsCalendar items={[]} selectedDateKey={null} onSelectDate={() => {}} />
      <ul className="flex flex-col">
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
  const { data: subData, isLoading: subLoading } = useSubscriptions(true)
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
    () => subscriptionsForDate(subscriptionItems, selectedPaymentDateKey),
    [subscriptionItems, selectedPaymentDateKey]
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
    <div className={cn('flex flex-col gap-4', className)}>
      <MetricCard
        as="section"
        label="Upcoming payments"
        labelClassName="vestry-type-small quant-overview-title"
        className={cn(isEmpty && 'opacity-[0.38]')}
        contentClassName="flex flex-col p-4 pt-0"
      >
        <div>
          {subLoading ? (
            <UpcomingPaymentsLoading />
          ) : (
            <div
              className={cn(isEmpty && 'pointer-events-none select-none')}
              aria-disabled={isEmpty || undefined}
            >
              {isEmpty ? <p className="sr-only">No active subscriptions.</p> : null}
              <div ref={calendarRootRef}>
                <UpcomingPaymentsCalendar
                  items={subscriptionItems}
                  selectedDateKey={selectedPaymentDateKey}
                  onSelectDate={setSelectedPaymentDateKey}
                />
              </div>
              <ul ref={paymentListRef} className="flex flex-col">
                {isEmpty ? (
                  <EmptyPaymentPlaceholders />
                ) : (
                  visiblePayments.map((s) => {
                    const account = accountById(accounts, s.account_id)
                    const paymentDate = selectedPaymentDateKey ?? s.next_due_date.slice(0, 10)

                    return (
                      <li
                        key={`${paymentDate}:${s.id}`}
                        className="border-t border-zinc-100 first:border-t-0"
                      >
                        <button
                          type="button"
                          aria-label={`Preview ${s.name} subscription`}
                          className="flex w-full min-w-0 items-center gap-3 rounded-md px-2 py-3 text-left transition-colors hover:bg-zinc-50/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-2 focus-visible:ring-offset-white"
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
                              <SubscriptionAmountStack
                                subscription={s}
                                baseCurrency={baseCurrency}
                                fxRates={fxRates}
                              />
                            </div>
                            <div className="mt-1 flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-1 text-muted-foreground">
                              <span className="flex min-w-0 items-center gap-x-2">
                                <HugeiconsIcon
                                  icon={RepeatIcon}
                                  size={12}
                                  strokeWidth={1.7}
                                  className="shrink-0 text-zinc-400"
                                  aria-hidden
                                />
                                <span>{formatSubscriptionDueDate(paymentDate)}</span>
                                <span>·</span>
                                <span className="capitalize">{s.frequency}</span>
                              </span>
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
