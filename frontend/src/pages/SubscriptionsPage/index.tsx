import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import {
  type ConvertedMoneySummary,
  FREQUENCY_LABEL,
  FREQUENCY_ORDER,
  SubscriptionCalendarView,
  SubscriptionForm,
  SubscriptionInsights,
  SubscriptionPreviewDialog,
  SubscriptionStatRail,
  SubscriptionsTable,
  classifyDue,
  daysUntil,
  formatMoney,
  normalizeMonthlyAmount,
  summarizeConvertedSubscriptionPeriod,
  useDeleteSubscription,
  useRunAutoPost,
  useSubscriptionChargeStats,
  useSubscriptions,
} from '@/components/subscriptions'
import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
} from '@/components/ui/alert-dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { useListLedgersLedgersGet } from '@/shared/api/generated/endpoints/ledgers/ledgers'
import type { LedgerResponse, SubscriptionResponse } from '@/shared/api/generated/model'
import { Loader2, Plus, Zap } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useNavigate, useOutletContext } from 'react-router-dom'

type FilterMode = 'all' | 'active' | 'due-soon' | 'paused'

const FILTERS: Array<{ value: FilterMode; label: string }> = [
  { value: 'active', label: 'Active' },
  { value: 'due-soon', label: 'Due ≤ 7d' },
  { value: 'paused', label: 'Paused' },
  { value: 'all', label: 'All' },
]

function getTodayISO(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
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

function getLedgerCreatedAtMs(createdAt: string | Date | null | undefined): number {
  if (!createdAt) return Number.MAX_SAFE_INTEGER
  const value = new Date(createdAt).getTime()
  return Number.isFinite(value) ? value : Number.MAX_SAFE_INTEGER
}

function getCanonicalLedger(ledgers: LedgerResponse[]): LedgerResponse | null {
  return ledgers.reduce<LedgerResponse | null>((canonical, ledger) => {
    if (canonical === null) return ledger
    return getLedgerCreatedAtMs(ledger.created_at) < getLedgerCreatedAtMs(canonical.created_at)
      ? ledger
      : canonical
  }, null)
}

function groupSubscriptions(
  subscriptions: SubscriptionResponse[],
  filter: FilterMode
): GroupedSubscriptions[] {
  const today = new Date().setHours(0, 0, 0, 0)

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
    return daysUntil(a.next_due_date) - daysUntil(b.next_due_date)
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

function formatConvertedSubtotal(summary: ConvertedMoneySummary, currency: string): string {
  if (summary.totalCount > 0 && summary.convertedCount === 0) return 'FX pending'
  const suffix = summary.convertedCount === summary.totalCount ? '' : '+'
  return `${formatMoney(summary.amount, currency)}${suffix}`
}

export function SubscriptionsPage() {
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [editing, setEditing] = useState<SubscriptionResponse | null>(null)
  const [previewing, setPreviewing] = useState<SubscriptionResponse | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<SubscriptionResponse | null>(null)
  const [filter, setFilter] = useState<FilterMode>('active')
  const [actionError, setActionError] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)

  const { data, isLoading, isError } = useSubscriptions(false)
  const { data: accountsData } = useAccountsForType('expense')
  const { data: ledgersRes } = useListLedgersLedgersGet()
  const deleteSubscription = useDeleteSubscription()
  const runAutoPost = useRunAutoPost()
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()
  const navigate = useNavigate()
  const { stats: previewStats, isLoading: isPreviewStatsLoading } =
    useSubscriptionChargeStats(previewing)

  const subscriptions = useMemo(() => data?.items ?? [], [data])
  const ledgers = useMemo(() => extractArray<LedgerResponse>(ledgersRes), [ledgersRes])
  const reportingCurrency = getCanonicalLedger(ledgers)?.reporting_currency ?? 'HKD'
  const fxRates = layoutContext?.marketData?.fx_rates

  /** Map account_id → display name for the row chips. */
  const accountNameById = useMemo(() => {
    const map = new Map<string, string>()
    for (const account of accountsData?.source_accounts ?? []) {
      map.set(account.id, account.name)
    }
    return map
  }, [accountsData])

  const groups = useMemo(() => groupSubscriptions(subscriptions, filter), [subscriptions, filter])

  const overdueCount = useMemo(() => {
    return subscriptions.filter(
      (sub) => sub.active && classifyDue(daysUntil(sub.next_due_date)) === 'overdue'
    ).length
  }, [subscriptions])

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
    setPreviewing(null)
    setEditing(subscription)
    setIsFormOpen(true)
  }

  const openPreview = (subscription: SubscriptionResponse) => {
    setActionError(null)
    setSuccessMessage(null)
    setPreviewing(subscription)
  }

  const handleDelete = (subscription: SubscriptionResponse) => {
    setActionError(null)
    setSuccessMessage(null)
    setDeleteTarget(subscription)
  }

  const confirmDelete = async () => {
    if (!deleteTarget) return
    try {
      await deleteSubscription.mutateAsync({ id: deleteTarget.id })
      setSuccessMessage(`Deleted ${deleteTarget.name}.`)
      setDeleteTarget(null)
    } catch {
      setActionError('Delete failed. Please try again.')
    }
  }

  const handleAutoPost = async () => {
    try {
      setActionError(null)
      const result = await runAutoPost.mutateAsync({ as_of: getTodayISO() })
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
            <Loader2 data-icon="inline-start" className="animate-spin" />
            Posting…
          </>
        ) : (
          <>
            <Zap data-icon="inline-start" className="size-3.5" />
            Run auto-post
          </>
        )}
      </Button>
      <Button
        type="button"
        size="sm"
        onClick={openCreate}
        className="h-8 px-2.5 text-[13px] font-medium shadow-none"
      >
        <Plus data-icon="inline-start" className="size-3.5" />
        New subscription
      </Button>
    </>
  )

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Subscriptions' }]} actions={headerActions} />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="flex w-full flex-col gap-12 p-6 lg:p-8 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Subscriptions"
        >
          {/* Status notes — flat, no banner chrome */}
          {(actionError || isError) && (
            <p className="border-l-2 border-rose-300 pl-4 text-[13px] leading-relaxed text-rose-700">
              {actionError ?? 'Failed to load subscriptions. Please refresh and retry.'}
            </p>
          )}

          {!actionError && !isError && successMessage && (
            <p className="border-l-2 border-emerald-300 pl-4 text-[13px] leading-relaxed text-emerald-700">
              {successMessage}
            </p>
          )}

          {!isError && overdueCount > 0 && (
            <p className="border-l-2 border-amber-300 pl-4 text-[13px] leading-relaxed text-zinc-600">
              <span className="text-zinc-900">
                {overdueCount} overdue {overdueCount === 1 ? 'subscription' : 'subscriptions'}.
              </span>{' '}
              Run auto-post or update the billing anchor from the row.
            </p>
          )}

          {/* KPI band */}
          {isLoading ? (
            <section className="grid grid-cols-2 gap-x-10 gap-y-8 lg:grid-cols-4">
              {[0, 1, 2, 3].map((index) => (
                <div key={index} className="flex flex-col gap-2.5">
                  <Skeleton className="h-3 w-20 rounded bg-zinc-100" />
                  <Skeleton className="h-7 w-28 rounded bg-zinc-100" />
                  <Skeleton className="h-3 w-32 rounded bg-zinc-100" />
                </div>
              ))}
            </section>
          ) : (
            <SubscriptionStatRail
              subscriptions={subscriptions}
              baseCurrency={reportingCurrency}
              fxRates={fxRates}
            />
          )}

          {/* Billing calendar */}
          {isLoading ? (
            <section>
              <div className="flex items-baseline justify-between border-b border-zinc-100 pb-3">
                <Skeleton className="h-3.5 w-28 rounded bg-zinc-100" />
                <Skeleton className="h-3 w-36 rounded bg-zinc-100" />
              </div>
              <Skeleton className="mt-6 min-h-[460px] rounded-lg bg-zinc-50" />
            </section>
          ) : (
            <SubscriptionCalendarView
              subscriptions={subscriptions}
              baseCurrency={reportingCurrency}
              fxRates={fxRates}
              onEdit={openPreview}
            />
          )}

          {/* Insights — cadence mix · 6mo trend */}
          {!isLoading && !isEmpty && (
            <SubscriptionInsights
              subscriptions={subscriptions}
              baseCurrency={reportingCurrency}
              fxRates={fxRates}
            />
          )}

          {/* Roster */}
          <section className="flex flex-col gap-6">
            <div className="flex items-baseline justify-between gap-4 border-b border-zinc-100">
              <div className="flex gap-6" role="tablist" aria-label="Filter subscriptions">
                {FILTERS.map((option) => {
                  const isActive = filter === option.value
                  return (
                    <button
                      key={option.value}
                      type="button"
                      role="tab"
                      aria-selected={isActive}
                      onClick={() => setFilter(option.value)}
                      className={cn(
                        '-mb-px border-b pb-2.5 text-[12px] transition-colors',
                        isActive
                          ? 'border-zinc-900 text-zinc-900'
                          : 'border-transparent text-zinc-400 hover:text-zinc-600'
                      )}
                    >
                      {option.label}
                    </button>
                  )
                })}
              </div>
              <span className="pb-2.5 text-[11px] tabular-nums text-zinc-400">
                {totalShown} of {subscriptions.length} shown
              </span>
            </div>

            {isLoading ? (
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
            ) : isEmpty ? (
              <div className="flex flex-col items-center gap-5 py-24 text-center">
                <div className="h-px w-12 bg-zinc-200" aria-hidden />
                <div className="flex max-w-md flex-col gap-1.5">
                  <p className="text-sm text-foreground">No subscriptions yet</p>
                  <p className="text-[13px] text-muted-foreground">
                    Add your first recurring expense to start tracking standing charges.
                  </p>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={openCreate}
                  className="h-8 px-3 text-[13px] shadow-none"
                >
                  <Plus data-icon="inline-start" className="size-3.5" />
                  Add subscription
                </Button>
              </div>
            ) : groups.length === 0 ? (
              <div className="flex flex-col items-center gap-2 py-20 text-center">
                <p className="text-sm text-foreground">Nothing matches this filter</p>
                <p className="max-w-md text-[13px] text-muted-foreground">
                  Try a different filter or add a subscription that fits.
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
                    !group.isPaused && monthlySubtotal.convertedCount > 0
                      ? `${formatConvertedSubtotal(monthlySubtotal, reportingCurrency)} /mo equiv.`
                      : undefined
                  return (
                    <SubscriptionsTable
                      key={group.frequency}
                      label={group.label}
                      subtotal={subtotal}
                      subscriptions={group.items}
                      accountNameById={accountNameById}
                      onEdit={openEdit}
                      onDelete={handleDelete}
                    />
                  )
                })}
              </div>
            )}
          </section>
        </main>
      </div>

      <SubscriptionForm open={isFormOpen} editing={editing} onClose={() => setIsFormOpen(false)} />
      <SubscriptionPreviewDialog
        open={previewing !== null}
        subscription={previewing}
        stats={previewStats}
        isLoadingCharges={isPreviewStatsLoading}
        accountName={previewing ? accountNameById.get(previewing.account_id) : null}
        onOpenChange={(open) => {
          if (!open) setPreviewing(null)
        }}
        onOpenDetail={() => {
          if (previewing) navigate(`/subscriptions/${previewing.id}`)
        }}
      />

      <AlertDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null)
        }}
      >
        <AlertDialogContent className="max-w-md border-0 shadow-xl sm:max-w-md">
          <div className="flex flex-col gap-3">
            <h2 className="text-lg font-medium tracking-tight">Delete subscription?</h2>
            <AlertDialogDescription>
              <span className="text-foreground">{deleteTarget?.name}</span> will be permanently
              removed.
            </AlertDialogDescription>
            <p className="text-xs text-muted-foreground">This action cannot be undone.</p>
          </div>
          <div className="flex justify-end gap-2">
            <AlertDialogCancel asChild>
              <Button variant="ghost" size="sm">
                Cancel
              </Button>
            </AlertDialogCancel>
            <AlertDialogAction asChild>
              <Button
                variant="destructive"
                size="sm"
                onClick={confirmDelete}
                disabled={deleteSubscription.isPending}
                aria-busy={deleteSubscription.isPending}
              >
                {deleteSubscription.isPending ? (
                  <>
                    <Loader2 data-icon="inline-start" className="animate-spin" />
                    Deleting…
                  </>
                ) : (
                  'Delete'
                )}
              </Button>
            </AlertDialogAction>
          </div>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
