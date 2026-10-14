import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import {
  SubscriptionBrandMark,
  SubscriptionCalendarView,
  SubscriptionForm,
  SubscriptionStatRail,
  SubscriptionsTable,
  classifyDue,
  daysUntil,
  useSubscriptions,
} from '@/components/subscriptions'
import { useTransactionAccounts } from '@/components/transactions/api'
import { Button, workspaceAddButtonClassName } from '@/components/ui/Button'
import { OrbitCarousel } from '@/components/ui/OrbitCarousel'
import { OVERVIEW_KPI_GRID_CLASS_NAME, OverviewKpiCard } from '@/components/ui/OverviewKpiCard'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryFilterPill } from '@/components/ui/VestryFilterPill'
import { EmptyFilterIllustration } from '@/components/ui/empty-filter-illustration'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { Skeleton } from '@/components/ui/skeleton'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { cn } from '@/lib/utils'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import type { AccountOption } from '@/components/transactions/types'
import { Calendar03Icon, PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactNode, useEffect, useMemo, useState } from 'react'
import { useOutletContext, useSearchParams } from 'react-router'

type FilterMode = 'all' | 'active' | 'due-soon' | 'paused'

const FILTERS: Array<{ value: FilterMode; label: string }> = [
  { value: 'active', label: 'Active' },
  { value: 'due-soon', label: 'Due ≤ 7d' },
  { value: 'paused', label: 'Paused' },
  { value: 'all', label: 'All' },
]

function StatusNote({
  tone,
  children,
}: {
  tone: 'danger' | 'warning'
  children: ReactNode
}) {
  return (
    <div className="flex items-start gap-2.5 rounded-[10px] border border-border/70 bg-surface-soft/70 px-3 py-2.5 text-[12px] leading-relaxed text-secondary-text">
      <span
        aria-hidden
        className={cn(
          'mt-[5px] size-1.5 shrink-0 rounded-full',
          tone === 'danger' && 'bg-rose-500',
          tone === 'warning' && 'bg-amber-500'
        )}
      />
      <span>{children}</span>
    </div>
  )
}

function filterSubscriptions(
  subscriptions: SubscriptionResponse[],
  filter: FilterMode,
  todayDate: Date
): SubscriptionResponse[] {
  const today = todayDate.getTime()

  const filtered = subscriptions.filter((sub) => {
    if (filter === 'active') return sub.active
    if (filter === 'paused') return !sub.active
    if (filter === 'due-soon') {
      if (!sub.active || !sub.next_due_date) return false
      const days = Math.round(
        (new Date(`${sub.next_due_date}T00:00:00`).setHours(0, 0, 0, 0) - today) / 86_400_000
      )
      return days <= 7
    }
    return true
  })

  const sortByDue = (a: SubscriptionResponse, b: SubscriptionResponse) => {
    if (!a.next_due_date) return b.next_due_date ? 1 : 0
    if (!b.next_due_date) return -1
    return daysUntil(a.next_due_date, todayDate) - daysUntil(b.next_due_date, todayDate)
  }

  return filtered.sort(sortByDue)
}

export function SubscriptionsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const requestedSubscriptionId = searchParams.get('subscription_id')
  const timezone = useProfileTimezone()
  const today = useMemo(
    () => dateFromLocalDateKey(getLocalDateKey(new Date(), timezone)),
    [timezone]
  )
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [editing, setEditing] = useState<SubscriptionResponse | null>(null)
  const [filter, setFilter] = useState<FilterMode>('active')

  const asOf = getLocalDateKey(today, timezone)
  const { data, isLoading, isError } = useSubscriptions(false, asOf)
  const { data: accountsData } = useTransactionAccounts()
  const { currency: reportingCurrency, isLoading: reportingCurrencyLoading } =
    useReportingCurrency()
  const pageLoading = isLoading || reportingCurrencyLoading || !reportingCurrency
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()

  const subscriptions = useMemo(() => data?.items ?? [], [data])
  useEffect(() => {
    if (!requestedSubscriptionId || !data) return
    const subscription = data.items.find((item) => item.id === requestedSubscriptionId)
    if (!subscription) return
    setEditing(subscription)
    setIsFormOpen(true)
    setSearchParams(
      (current) => {
        const next = new URLSearchParams(current)
        next.delete('subscription_id')
        return next
      },
      { replace: true }
    )
  }, [requestedSubscriptionId, data, setSearchParams])

  const activeSubscriptions = useMemo(
    () => subscriptions.filter((subscription) => subscription.active),
    [subscriptions]
  )
  const fxRates = layoutContext?.marketData?.fx_rates

  const accountsById = useMemo(() => {
    const map = new Map<string, AccountOption>()
    for (const account of accountsData?.source_accounts ?? []) {
      map.set(account.id, account)
    }
    return map
  }, [accountsData])

  const visibleSubscriptions = useMemo(
    () => filterSubscriptions(subscriptions, filter, today),
    [subscriptions, filter, today]
  )

  const nonAutoPostOverdueCount = useMemo(() => {
    return subscriptions.filter(
      (sub) =>
        sub.active &&
        !sub.auto_post &&
        sub.next_due_date != null &&
        classifyDue(daysUntil(sub.next_due_date, today)) === 'overdue'
    ).length
  }, [subscriptions, today])

  const autoPostOverdueCount = useMemo(() => {
    return subscriptions.filter(
      (sub) =>
        sub.active &&
        sub.auto_post &&
        sub.next_due_date != null &&
        classifyDue(daysUntil(sub.next_due_date, today)) === 'overdue'
    ).length
  }, [subscriptions, today])

  const filterCounts = useMemo(() => {
    const todayMs = today.getTime()
    let active = 0
    let dueSoon = 0
    let paused = 0
    for (const sub of subscriptions) {
      if (!sub.active) {
        paused += 1
        continue
      }
      active += 1
      const days = Math.round(
        (new Date(`${sub.next_due_date}T00:00:00`).setHours(0, 0, 0, 0) - todayMs) / 86_400_000
      )
      if (days <= 7) dueSoon += 1
    }
    return {
      active,
      'due-soon': dueSoon,
      paused,
      all: subscriptions.length,
    } satisfies Record<FilterMode, number>
  }, [subscriptions, today])

  const isEmpty = subscriptions.length === 0

  const openCreate = () => {
    setEditing(null)
    setIsFormOpen(true)
  }

  const openEdit = (subscription: SubscriptionResponse) => {
    setEditing(subscription)
    setIsFormOpen(true)
  }

  const headerActions = (
    <Button
      type="button"
      variant="outline"
      size="sm"
      className={workspaceAddButtonClassName}
      onClick={openCreate}
    >
      <HugeiconsIcon
        icon={PlusSignIcon}
        size={14}
        strokeWidth={1.8}
        className="shrink-0 text-muted-foreground"
        aria-hidden
      />
      New subscription
    </Button>
  )

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-background font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Subscriptions' }]} actions={headerActions} />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container mx-auto flex min-h-full w-full max-w-[1600px] flex-col gap-8 overflow-x-hidden p-4 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Subscriptions"
        >
          {(isError || (!isError && (nonAutoPostOverdueCount > 0 || autoPostOverdueCount > 0))) && (
            <div className="flex flex-col gap-2" aria-label="Subscription status">
              {isError && (
                <StatusNote tone="danger">
                  Failed to load subscriptions. Please refresh and retry.
                </StatusNote>
              )}

              {!isError && nonAutoPostOverdueCount > 0 && (
                <StatusNote tone="warning">
                  <span className="font-medium text-foreground">
                    {nonAutoPostOverdueCount} overdue{' '}
                    {nonAutoPostOverdueCount === 1 ? 'subscription has' : 'subscriptions have'}
                    automatic posting off.
                  </span>{' '}
                  Enable automatic posting or update the schedule from the row.
                </StatusNote>
              )}

              {!isError && autoPostOverdueCount > 0 && (
                <StatusNote tone="warning">
                  <span className="font-medium text-foreground">
                    {autoPostOverdueCount} automatic{' '}
                    {autoPostOverdueCount === 1 ? 'charge is' : 'charges are'} still overdue.
                  </span>{' '}
                  Vestry will retry automatically; check the account or schedule if this persists.
                </StatusNote>
              )}
            </div>
          )}

          {!pageLoading && !isError && isEmpty ? (
            <output className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center">
              <HugeiconsIcon
                icon={Calendar03Icon}
                size={20}
                strokeWidth={1.6}
                className="text-muted-foreground"
                aria-hidden
              />
              <div className="flex max-w-sm flex-col gap-1.5">
                <p className="text-[13px] tracking-[-0.01em] text-muted-foreground">
                  No subscriptions yet
                </p>
                <p className="text-[13px] tracking-[-0.01em] text-subtle">
                  Add your first recurring expense to start tracking standing charges.
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={openCreate}
                className={workspaceAddButtonClassName}
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={14}
                  strokeWidth={1.8}
                  className="shrink-0 text-muted-foreground"
                  aria-hidden
                />
                Add subscription
              </Button>
            </output>
          ) : (
            <>
              {/* KPI band */}
              {pageLoading ? (
                <section className={OVERVIEW_KPI_GRID_CLASS_NAME}>
                  {[0, 1, 2, 3].map((index) => (
                    <OverviewKpiCard
                      key={index}
                      label={<Skeleton className="h-3 w-20 rounded-full bg-surface-pressed/70" />}
                    >
                      <Skeleton className="h-7 w-28 rounded-md bg-muted" />
                      <Skeleton className="h-2.5 w-32 rounded-full bg-muted" />
                    </OverviewKpiCard>
                  ))}
                </section>
              ) : (
                <SubscriptionStatRail
                  subscriptions={subscriptions}
                  baseCurrency={reportingCurrency}
                  fxRates={fxRates}
                />
              )}

              {!pageLoading && !isError && activeSubscriptions.length > 0 && (
                <OrbitCarousel
                  className="mx-auto max-w-[720px]"
                  label="Active subscription icons"
                  pauseOnHover
                  controlsPlacement="overlay"
                  itemWidth={48}
                  itemHeight={48}
                  radiusX={Math.max(110, activeSubscriptions.length * 9)}
                  radiusY={18}
                  viewBoxHeight={156}
                  duration={Math.max(6.4, activeSubscriptions.length * 0.8)}
                  blur={5}
                  itemStyle={{ background: 'transparent' }}
                  pauseLabel="Pause animation"
                  playLabel="Play animation"
                >
                  {activeSubscriptions.map((subscription) => (
                    <span key={subscription.id} className="block size-full">
                      <SubscriptionBrandMark
                        name={subscription.name}
                        sourceUrl={subscription.source_url}
                        iconSource={subscription.icon_source}
                        iconUrl={subscription.icon_url}
                        size="lg"
                        className="size-full"
                      />
                      <span className="sr-only">{subscription.name}</span>
                    </span>
                  ))}
                </OrbitCarousel>
              )}

              {/* Billing calendar */}
              {pageLoading ? (
                <section>
                  <OverviewSectionTitle>Billing calendar</OverviewSectionTitle>
                  <VestryCard padding="md" className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}>
                    <Skeleton className="min-h-[460px] rounded-[18px] bg-surface-soft" />
                  </VestryCard>
                </section>
              ) : (
                <SubscriptionCalendarView
                  subscriptions={subscriptions}
                  accountsById={accountsById}
                  baseCurrency={reportingCurrency}
                  fxRates={fxRates}
                  onEdit={openEdit}
                />
              )}

              {/* Roster */}
              <section className="flex min-h-0 flex-1 flex-col">
                <OverviewSectionTitle>Subscriptions</OverviewSectionTitle>
                <div className="mb-3 flex flex-wrap items-center justify-between gap-4 px-2">
                  <fieldset
                    className="m-0 flex flex-wrap gap-2 border-0 p-0"
                    aria-label="Filter subscriptions"
                  >
                    {FILTERS.map((option) => {
                      const selected = filter === option.value
                      const count = filterCounts[option.value]
                      return (
                        <VestryFilterPill
                          key={option.value}
                          label={option.label}
                          count={count}
                          selected={selected}
                          onClick={() => setFilter(option.value)}
                        />
                      )
                    })}
                  </fieldset>
                </div>

                {pageLoading ? (
                  <VestryCard padding="md" className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}>
                    {[1, 2, 3, 4, 5, 6].map((index) => (
                      <div
                        key={index}
                        className="flex items-center gap-3 border-b border-border-soft px-2 py-3"
                      >
                        <Skeleton className="h-7 w-7 rounded-md bg-muted" />
                        <Skeleton className="h-3 w-2/5 bg-muted" />
                        <Skeleton className="ml-auto h-3 w-16 bg-muted" />
                      </div>
                    ))}
                  </VestryCard>
                ) : visibleSubscriptions.length === 0 ? (
                  <VestryCard padding="md" className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}>
                    <output className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center">
                      <EmptyFilterIllustration />
                      <p className="text-[13px] tracking-[-0.01em] text-muted-foreground">
                        No subscriptions matching this filter
                      </p>
                    </output>
                  </VestryCard>
                ) : (
                  <SubscriptionsTable
                    subscriptions={visibleSubscriptions}
                    accountsById={accountsById}
                    baseCurrency={reportingCurrency}
                    fxRates={fxRates}
                    onEdit={openEdit}
                  />
                )}
              </section>
            </>
          )}
        </main>
      </div>

      <SubscriptionForm open={isFormOpen} editing={editing} onClose={() => setIsFormOpen(false)} />
    </div>
  )
}
