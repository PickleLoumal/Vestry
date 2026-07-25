import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { MoneyParts } from '@/components/common/MoneyParts'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import {
  FREQUENCY_LABEL,
  FREQUENCY_ORDER,
  SubscriptionCalendarView,
  SubscriptionForm,
  SubscriptionStatRail,
  SubscriptionsTable,
  classifyDue,
  daysUntil,
  normalizeMonthlyAmount,
  summarizeConvertedSubscriptionPeriod,
  useRunAutoPost,
  useSubscriptions,
} from '@/components/subscriptions'
import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { MetricCard } from '@/components/ui/MetricCard'
import { VestryFilterPill } from '@/components/ui/VestryFilterPill'
import { EmptyFilterIllustration } from '@/components/ui/empty-filter-illustration'
import { Separator } from '@/components/ui/separator'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import type { AccountOption, SubscriptionResponse } from '@/shared/api/generated/model'
import { Calendar03Icon, FlashIcon, Loading03Icon, PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactNode, useMemo, useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'

function todayISO(timeZone: string): string {
  return getLocalDateKey(new Date(), timeZone)
}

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
  tone: 'danger' | 'success' | 'warning'
  children: ReactNode
}) {
  return (
    <div className="flex items-start gap-2.5 rounded-[10px] border border-zinc-200/70 bg-zinc-50/70 px-3 py-2.5 text-[12px] leading-relaxed text-zinc-600">
      <span
        aria-hidden
        className={cn(
          'mt-[5px] size-1.5 shrink-0 rounded-full',
          tone === 'danger' && 'bg-rose-500',
          tone === 'success' && 'bg-emerald-500',
          tone === 'warning' && 'bg-amber-500'
        )}
      />
      <span>{children}</span>
    </div>
  )
}

interface GroupedSubscriptions {
  frequency: (typeof FREQUENCY_ORDER)[number] | 'paused'
  label: string
  items: SubscriptionResponse[]
  monthlySubtotal: number
  isPaused: boolean
}

function extractArray<T>(payload: unknown): T[] {
  if (Array.isArray(payload)) return payload as T[]
  if (!payload || typeof payload !== 'object') return []

  const record = payload as Record<string, unknown>
  if (Array.isArray(record.items)) return record.items as T[]
  if (Array.isArray(record.data)) return record.data as T[]

  return []
}

function groupSubscriptions(
  subscriptions: SubscriptionResponse[],
  filter: FilterMode,
  todayDate: Date
): GroupedSubscriptions[] {
  const today = todayDate.getTime()

  const filtered = subscriptions.filter((sub) => {
    if (filter === 'active') return sub.active
    if (filter === 'paused') return !sub.active
    if (filter === 'due-soon') {
      if (!sub.active) return false
      const days = Math.round(
        (new Date(`${sub.next_due_date}T00:00:00`).setHours(0, 0, 0, 0) - today) / 86_400_000
      )
      return days <= 7
    }
    return true
  })

  const sortByDue = (a: SubscriptionResponse, b: SubscriptionResponse) => {
    return daysUntil(a.next_due_date, todayDate) - daysUntil(b.next_due_date, todayDate)
  }

  const buckets = new Map<string, SubscriptionResponse[]>()
  const paused: SubscriptionResponse[] = []

  for (const sub of filtered) {
    if (!sub.active) {
      paused.push(sub)
      continue
    }
    const key = sub.frequency
    if (!buckets.has(key)) buckets.set(key, [])
    buckets.get(key)?.push(sub)
  }

  const groups: GroupedSubscriptions[] = []

  for (const freq of FREQUENCY_ORDER) {
    const items = buckets.get(freq) ?? []
    if (items.length === 0) continue
    const sorted = [...items].sort(sortByDue)
    const monthlySubtotal = sorted.reduce((sum, sub) => sum + normalizeMonthlyAmount(sub), 0)
    groups.push({
      frequency: freq,
      label: FREQUENCY_LABEL[freq] ?? freq,
      items: sorted,
      monthlySubtotal,
      isPaused: false,
    })
  }

  if (paused.length > 0 && filter !== 'active' && filter !== 'due-soon') {
    groups.push({
      frequency: 'paused',
      label: 'Paused',
      items: [...paused].sort(sortByDue),
      monthlySubtotal: 0,
      isPaused: true,
    })
  }

  return groups
}

export function SubscriptionsPage() {
  const timezone = useProfileTimezone()
  const today = useMemo(
    () => dateFromLocalDateKey(getLocalDateKey(new Date(), timezone)),
    [timezone]
  )
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [editing, setEditing] = useState<SubscriptionResponse | null>(null)
  const [filter, setFilter] = useState<FilterMode>('active')
  const [actionError, setActionError] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)

  const { data, isLoading, isError } = useSubscriptions(false)
  const { data: accountsData } = useAccountsForType('expense')
  const { currency: reportingCurrency, isLoading: reportingCurrencyLoading } =
    useReportingCurrency()
  const pageLoading = isLoading || reportingCurrencyLoading || !reportingCurrency
  const runAutoPost = useRunAutoPost()
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()

  const subscriptions = useMemo(() => data?.items ?? [], [data])
  const fxRates = layoutContext?.marketData?.fx_rates

  const accountsById = useMemo(() => {
    const map = new Map<string, AccountOption>()
    for (const account of accountsData?.source_accounts ?? []) {
      map.set(account.id, account)
    }
    return map
  }, [accountsData])

  const groups = useMemo(
    () => groupSubscriptions(subscriptions, filter, today),
    [subscriptions, filter, today]
  )

  const overdueCount = useMemo(() => {
    return subscriptions.filter(
      (sub) => sub.active && classifyDue(daysUntil(sub.next_due_date, today)) === 'overdue'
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

  const totalShown = groups.reduce((sum, group) => sum + group.items.length, 0)
  const isEmpty = subscriptions.length === 0

  const openCreate = () => {
    setActionError(null)
    setSuccessMessage(null)
    setEditing(null)
    setIsFormOpen(true)
  }

  const openEdit = (subscription: SubscriptionResponse) => {
    setActionError(null)
    setSuccessMessage(null)
    setEditing(subscription)
    setIsFormOpen(true)
  }

  const handleAutoPost = async () => {
    try {
      setActionError(null)
      const result = await runAutoPost.mutateAsync({ as_of: todayISO(timezone) })
      setSuccessMessage(
        result.posted_count > 0
          ? `${result.posted_count} subscription ${result.posted_count === 1 ? 'charge' : 'charges'} posted automatically.`
          : 'No subscription charges were due for auto-post.'
      )
    } catch {
      setSuccessMessage(null)
      setActionError('Auto-post failed. Please try again.')
    }
  }

  const headerActions = (
    <>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        onClick={handleAutoPost}
        disabled={runAutoPost.isPending}
        aria-busy={runAutoPost.isPending}
        className="h-8 px-2.5 text-[13px] font-medium text-muted-foreground shadow-none hover:text-foreground"
      >
        {runAutoPost.isPending ? (
          <>
            <HugeiconsIcon
              icon={Loading03Icon}
              size={14}
              strokeWidth={1.7}
              className="animate-spin"
              aria-hidden
            />
            Posting…
          </>
        ) : (
          <>
            <HugeiconsIcon icon={FlashIcon} size={14} strokeWidth={1.7} aria-hidden />
            Run auto-post
          </>
        )}
      </Button>
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={openCreate}
        className="h-7 gap-1.5 rounded-[8px] border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 shadow-none hover:bg-zinc-50 hover:text-zinc-700"
      >
        <HugeiconsIcon
          icon={PlusSignIcon}
          size={14}
          strokeWidth={1.8}
          className="shrink-0 text-zinc-500"
          aria-hidden
        />
        New subscription
      </Button>
    </>
  )

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Subscriptions' }]} actions={headerActions} />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container flex min-h-full w-full flex-col gap-8 overflow-x-hidden p-4 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Subscriptions"
        >
          {(actionError || isError || successMessage || (!isError && overdueCount > 0)) && (
            <div className="flex flex-col gap-2" aria-label="Subscription status">
              {(actionError || isError) && (
                <StatusNote tone="danger">
                  {actionError ?? 'Failed to load subscriptions. Please refresh and retry.'}
                </StatusNote>
              )}

              {!actionError && !isError && successMessage && (
                <StatusNote tone="success">{successMessage}</StatusNote>
              )}

              {!isError && overdueCount > 0 && (
                <StatusNote tone="warning">
                  <span className="font-medium text-zinc-900">
                    {overdueCount} overdue {overdueCount === 1 ? 'subscription' : 'subscriptions'}.
                  </span>{' '}
                  Run auto-post or update the billing anchor from the row.
                </StatusNote>
              )}
            </div>
          )}

          {!pageLoading && !isError && isEmpty ? (
            <div
              className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center"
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
                <p className="text-[13px] tracking-[-0.01em] text-zinc-500">No subscriptions yet</p>
                <p className="text-[13px] tracking-[-0.01em] text-zinc-400">
                  Add your first recurring expense to start tracking standing charges.
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={openCreate}
                className="h-7 gap-1.5 rounded-[8px] border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 shadow-none hover:bg-zinc-50 hover:text-zinc-700"
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={14}
                  strokeWidth={1.8}
                  className="shrink-0 text-zinc-500"
                  aria-hidden
                />
                Add subscription
              </Button>
            </div>
          ) : (
            <>
              {/* KPI band */}
              {pageLoading ? (
                <section className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4">
                  {[0, 1, 2, 3].map((index) => (
                    <MetricCard
                      key={index}
                      layout="kpi"
                      label={<Skeleton className="h-3 w-20 rounded-full bg-zinc-200/70" />}
                    >
                      <Skeleton className="h-7 w-28 rounded-md bg-zinc-100" />
                      <Skeleton className="h-2.5 w-32 rounded-full bg-zinc-100" />
                    </MetricCard>
                  ))}
                </section>
              ) : (
                <SubscriptionStatRail
                  subscriptions={subscriptions}
                  baseCurrency={reportingCurrency}
                  fxRates={fxRates}
                />
              )}

              <Separator className="bg-zinc-200/70" decorative />

              {/* Billing calendar */}
              {pageLoading ? (
                <section>
                  <div className="flex items-baseline justify-between border-b border-zinc-100 pb-3">
                    <Skeleton className="h-3.5 w-28 rounded bg-zinc-100" />
                    <Skeleton className="h-3 w-36 rounded bg-zinc-100" />
                  </div>
                  <Skeleton className="mt-6 min-h-[460px] rounded-[18px] bg-zinc-50" />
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
              <section className="flex min-h-0 flex-1 flex-col gap-6">
                <div className="flex flex-wrap items-center justify-between gap-4">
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
                  <span className="text-[11px] tabular-nums text-zinc-400">
                    {totalShown} of {subscriptions.length} shown
                  </span>
                </div>

                {pageLoading ? (
                  <div className="flex flex-col">
                    {[1, 2, 3, 4, 5, 6].map((index) => (
                      <div
                        key={index}
                        className="flex items-center gap-3 border-b border-zinc-100 px-2 py-3"
                      >
                        <Skeleton className="h-7 w-7 rounded-md bg-zinc-100" />
                        <Skeleton className="h-3 w-2/5 bg-zinc-100" />
                        <Skeleton className="ml-auto h-3 w-16 bg-zinc-100" />
                      </div>
                    ))}
                  </div>
                ) : groups.length === 0 ? (
                  <div
                    className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center"
                    role="status"
                  >
                    <EmptyFilterIllustration />
                    <p className="text-[13px] tracking-[-0.01em] text-zinc-500">
                      No subscriptions matching this filter
                    </p>
                  </div>
                ) : (
                  <div className="flex flex-col">
                    {groups.map((group) => {
                      const monthlySubtotal = summarizeConvertedSubscriptionPeriod(
                        group.items,
                        reportingCurrency,
                        fxRates,
                        'monthly'
                      )
                      const subtotal =
                        !group.isPaused && monthlySubtotal.convertedCount > 0 ? (
                          <span className="flex items-baseline gap-1 tabular-nums">
                            <MoneyParts
                              amount={monthlySubtotal.amount}
                              currency={reportingCurrency}
                              options={{ minimumFractionDigits: 0, maximumFractionDigits: 2 }}
                            />
                            {monthlySubtotal.convertedCount < monthlySubtotal.totalCount
                              ? '+'
                              : null}
                            <span className="text-zinc-400">/ mo equiv.</span>
                          </span>
                        ) : undefined
                      return (
                        <SubscriptionsTable
                          key={group.frequency}
                          label={group.label}
                          subtotal={subtotal}
                          subscriptions={group.items}
                          accountsById={accountsById}
                          baseCurrency={reportingCurrency}
                          fxRates={fxRates}
                          onEdit={openEdit}
                        />
                      )
                    })}
                  </div>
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
