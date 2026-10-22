import { InstallmentDetailDialog } from '@/components/installments/InstallmentDetailDialog'
import { InstallmentPaymentRow } from '@/components/installments/InstallmentPaymentRow'
import { useInstallments } from '@/components/installments/api'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import {
  SubscriptionPreviewDialog,
  toCalendarDateKey,
  useSubscriptionChargeStats,
} from '@/components/subscriptions'
import {
  type InstallmentCalendarEntry,
  SubscriptionCalendar,
} from '@/components/subscriptions/SubscriptionCalendar'
import { SubscriptionPaymentRow } from '@/components/subscriptions/SubscriptionPaymentRow'
import { useSubscriptions } from '@/components/subscriptions/api'
import { useTransactionAccounts } from '@/components/transactions/api'
import type { AccountOption } from '@/components/transactions/types'
import { HeightReveal } from '@/components/ui/HeightReveal'
import { MetricCard } from '@/components/ui/MetricCard'
import { useCategories } from '@/features/categories/hooks'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import { useReadPaymentOccurrencesLedgersPaymentOccurrencesGet } from '@/shared/api/generated/endpoints/ledgers/ledgers'
import type {
  SubscriptionOccurrenceResponse,
  SubscriptionResponse,
} from '@/shared/api/generated/model'
import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useOutletContext } from 'react-router'
import { OverviewSectionTitle } from './OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'
import {
  type OverviewPayment,
  overviewPaymentsFromOccurrences,
  upcomingOverviewPayments,
} from './overviewPayments'

export { buildSubscriptionDueDateMap as buildDueDateMap } from '@/components/subscriptions'
export { resolveSubscriptionAmountDisplay } from '@/components/subscriptions'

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
  payments: OverviewPayment[]
  accounts: AccountOption[]
  selectedDateKey: string | null
  onSelectDate: (dateKey: string) => void
  visibleMonth: Date
  onVisibleMonthChange: (month: Date) => void
}

function UpcomingPaymentsCalendar({
  payments,
  accounts,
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
  const { subscriptionsByDate, installmentsByDate } = useMemo(() => {
    const subscriptionsByDate = new Map<string, SubscriptionResponse[]>()
    const installmentsByDate = new Map<string, InstallmentCalendarEntry[]>()
    for (const payment of payments) {
      if (payment.kind === 'subscription') {
        const items = subscriptionsByDate.get(payment.paymentDate) ?? []
        subscriptionsByDate.set(payment.paymentDate, [...items, payment.subscription])
      } else {
        const items = installmentsByDate.get(payment.paymentDate) ?? []
        installmentsByDate.set(payment.paymentDate, [
          ...items,
          {
            id: payment.installment.id,
            name: payment.installment.name,
            paymentNumber: payment.paymentNumber,
            account: accountById(accounts, payment.installment.account_id) ?? {
              id: payment.installment.account_id,
              name: '',
            },
          },
        ])
      }
    }
    return { subscriptionsByDate, installmentsByDate }
  }, [payments, accounts])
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
        subscriptionsByDate={subscriptionsByDate}
        installmentsByDate={installmentsByDate}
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
        <li key={key} className="border-t border-border-soft first:border-t-0" aria-hidden>
          <div className="flex w-full min-w-0 items-center gap-3 py-3">
            <span className="size-8 shrink-0 rounded-full bg-muted" />
            <div className="flex min-w-0 flex-1 items-center gap-3">
              <span className="h-3.5 w-24 rounded-sm bg-muted" />
              <span className="h-3 w-14 rounded-sm bg-muted" />
              <span className="ms-auto h-3.5 w-28 rounded-sm bg-muted" />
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
          payments={[]}
          accounts={[]}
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

const PAYMENT_PREVIEW_COUNT = 6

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
  const {
    data: subData,
    isLoading: subLoading,
    isError: subscriptionsFailed,
  } = useSubscriptions(true, asOf)
  const {
    data: installmentData,
    isLoading: installmentsLoading,
    isError: installmentsFailed,
  } = useInstallments(false)
  const todayDate = dateFromLocalDateKey(asOf)
  const [visibleMonth, setVisibleMonth] = useState(
    () => new Date(todayDate.getFullYear(), todayDate.getMonth(), 1)
  )
  const monthStart = toCalendarDateKey(
    new Date(visibleMonth.getFullYear(), visibleMonth.getMonth(), 1)
  )
  const monthEnd = toCalendarDateKey(
    new Date(visibleMonth.getFullYear(), visibleMonth.getMonth() + 1, 0)
  )
  const {
    data: occurrenceData,
    isLoading: occurrencesLoading,
    isError: occurrencesFailed,
  } = useReadPaymentOccurrencesLedgersPaymentOccurrencesGet(
    { start_date: monthStart, end_date: monthEnd, as_of: asOf },
    { query: { staleTime: 60_000 } }
  )
  const { data: accountsData } = useTransactionAccounts()
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()
  const fxRates = layoutContext?.marketData?.fx_rates
  const subscriptionItems = subData?.items ?? []
  const installmentItems = installmentData?.items ?? []
  const accounts = accountsData?.source_accounts ?? []
  const calendarRootRef = useRef<HTMLDivElement | null>(null)
  const paymentListRef = useRef<HTMLDivElement | null>(null)
  const paymentRowsRef = useRef<HTMLUListElement | null>(null)
  const paymentListId = useId()
  const [showAllPayments, setShowAllPayments] = useState(false)
  const [previewHeight, setPreviewHeight] = useState(PAYMENT_PREVIEW_COUNT * 49)
  const [selectedPaymentDateKey, setSelectedPaymentDateKey] = useState<string | null>(null)
  const [previewing, setPreviewing] = useState<SubscriptionResponse | null>(null)
  const [previewInstallmentId, setPreviewInstallmentId] = useState<string | null>(null)
  const previewInstallment =
    installmentItems.find((item) => item.id === previewInstallmentId) ?? null
  const { data: categoriesData } = useCategories()
  const upcoming = useMemo(
    () => upcomingOverviewPayments(subscriptionItems, installmentItems),
    [subscriptionItems, installmentItems]
  )
  const calendarPayments = useMemo(
    () =>
      overviewPaymentsFromOccurrences(
        subscriptionItems,
        installmentItems,
        occurrenceData?.items ?? []
      ),
    [subscriptionItems, installmentItems, occurrenceData]
  )
  const selectedPayments = useMemo(
    () => calendarPayments.filter((payment) => payment.paymentDate === selectedPaymentDateKey),
    [calendarPayments, selectedPaymentDateKey]
  )
  const visiblePayments = selectedPaymentDateKey ? selectedPayments : upcoming
  const hasMorePayments = visiblePayments.length > PAYMENT_PREVIEW_COUNT
  const paymentsCollapsed = hasMorePayments && !showAllPayments
  const { stats: previewStats } = useSubscriptionChargeStats(previewing)

  useEffect(() => {
    if (!selectedPaymentDateKey) return

    const handlePointerDown = (event: PointerEvent) => {
      const target = event.target
      if (!(target instanceof Node)) return
      if (calendarRootRef.current?.contains(target)) return
      if (paymentListRef.current?.contains(target)) return

      setSelectedPaymentDateKey(null)
      setShowAllPayments(false)
    }

    document.addEventListener('pointerdown', handlePointerDown)
    return () => document.removeEventListener('pointerdown', handlePointerDown)
  }, [selectedPaymentDateKey])

  const loading = subLoading || installmentsLoading
  const paymentsFailed = subscriptionsFailed || installmentsFailed
  const isEmpty =
    !loading && !paymentsFailed && subscriptionItems.length === 0 && installmentItems.length === 0
  const layoutClasses = upcomingPaymentsLayoutClasses(stacked)

  useLayoutEffect(() => {
    const list = paymentRowsRef.current
    if (!list || loading || !hasMorePayments) return
    const previewRows = visiblePayments
      .slice(0, PAYMENT_PREVIEW_COUNT)
      .map((_, index) => list.children[index])
      .filter((row): row is HTMLElement => row instanceof HTMLElement)
    const measure = () => {
      const height = previewRows.reduce((total, row) => total + row.offsetHeight, 0)
      if (height > 0) setPreviewHeight(height)
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    for (const row of previewRows) observer.observe(row)
    return () => observer.disconnect()
  }, [hasMorePayments, visiblePayments, loading])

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
          {loading ? (
            <UpcomingPaymentsLoading stacked={stacked} />
          ) : (
            <div
              className={cn(layoutClasses.container, isEmpty && 'pointer-events-none select-none')}
              aria-disabled={isEmpty || undefined}
            >
              {isEmpty ? <p className="sr-only">No subscriptions or installments.</p> : null}
              <div ref={calendarRootRef} className={layoutClasses.calendar}>
                {occurrencesFailed || paymentsFailed ? (
                  <p role="alert" className="pb-3 text-sm text-muted-foreground">
                    Unable to load billing dates. Please refresh and retry.
                  </p>
                ) : null}
                <UpcomingPaymentsCalendar
                  payments={calendarPayments}
                  accounts={accounts}
                  selectedDateKey={selectedPaymentDateKey}
                  onSelectDate={(date) => {
                    setSelectedPaymentDateKey(date)
                    setShowAllPayments(false)
                  }}
                  visibleMonth={visibleMonth}
                  onVisibleMonthChange={(month) => {
                    setVisibleMonth(month)
                    setSelectedPaymentDateKey(null)
                    setShowAllPayments(false)
                  }}
                />
              </div>
              <div
                ref={paymentListRef}
                className={cn('relative min-w-0 flex-1', hasMorePayments && 'pb-4')}
              >
                <HeightReveal
                  open={!paymentsCollapsed}
                  keepMounted
                  collapsedHeight={previewHeight}
                  collapsedOpacity={1}
                  className={cn(
                    '-mx-3 px-3',
                    paymentsCollapsed &&
                      '[mask-image:linear-gradient(to_bottom,#000_calc(100%_-_36px),transparent_100%)]'
                  )}
                >
                  <ul ref={paymentRowsRef} id={paymentListId} className="flex min-w-0 flex-col">
                    {isEmpty || (selectedPaymentDateKey && occurrencesLoading) ? (
                      <EmptyPaymentPlaceholders />
                    ) : visiblePayments.length === 0 ? (
                      paymentsFailed || (selectedPaymentDateKey && occurrencesFailed) ? (
                        <li className="py-3 text-[13px] text-muted-foreground">
                          Payment details are unavailable.
                        </li>
                      ) : null
                    ) : (
                      visiblePayments.map((payment, index) =>
                        payment.kind === 'subscription' ? (
                          <SubscriptionPaymentRow
                            key={`subscription:${payment.paymentDate}:${payment.subscription.id}`}
                            inert={paymentsCollapsed && index >= PAYMENT_PREVIEW_COUNT}
                            subscription={payment.subscription}
                            paymentDate={payment.paymentDate}
                            occurrence={payment}
                            baseCurrency={baseCurrency}
                            fxRates={fxRates}
                            onSelect={setPreviewing}
                          />
                        ) : (
                          <InstallmentPaymentRow
                            key={`installment:${payment.paymentDate}:${payment.installment.id}:${payment.paymentNumber}`}
                            {...payment}
                            inert={paymentsCollapsed && index >= PAYMENT_PREVIEW_COUNT}
                            account={
                              accountById(accounts, payment.installment.account_id) ?? {
                                id: payment.installment.account_id,
                                name: '',
                              }
                            }
                            baseCurrency={baseCurrency}
                            fxRates={fxRates}
                            onSelect={(plan) => setPreviewInstallmentId(plan.id)}
                          />
                        )
                      )
                    )}
                  </ul>
                </HeightReveal>
                {hasMorePayments ? (
                  <button
                    type="button"
                    aria-expanded={showAllPayments}
                    aria-controls={paymentListId}
                    className="absolute bottom-0 left-1/2 -translate-x-1/2 rounded-sm text-[12px] leading-4 text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-border-strong"
                    onClick={() => setShowAllPayments((value) => !value)}
                  >
                    {showAllPayments
                      ? 'See less'
                      : `Show ${visiblePayments.length - PAYMENT_PREVIEW_COUNT} more`}
                  </button>
                ) : null}
              </div>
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
      <InstallmentDetailDialog
        open={previewInstallment !== null}
        installment={previewInstallment}
        accountName={
          previewInstallment
            ? accountById(accounts, previewInstallment.account_id)?.name
            : undefined
        }
        accountNetwork={
          previewInstallment
            ? accountById(accounts, previewInstallment.account_id)?.card_network
            : undefined
        }
        cardLast4={
          previewInstallment
            ? accountById(accounts, previewInstallment.account_id)?.card_last4
            : undefined
        }
        categoryName={
          categoriesData?.items.find((item) => item.id === previewInstallment?.category_id)?.name
        }
        onOpenChange={(open) => {
          if (!open) setPreviewInstallmentId(null)
        }}
      />
    </div>
  )
}
