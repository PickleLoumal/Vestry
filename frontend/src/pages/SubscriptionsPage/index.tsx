import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  FREQUENCY_LABEL,
  FREQUENCY_ORDER,
  SubscriptionCalendarView,
  SubscriptionForm,
  SubscriptionInsights,
  SubscriptionStatRail,
  SubscriptionsTable,
  classifyDue,
  daysUntil,
  formatMoney,
  normalizeMonthlyAmount,
  useDeleteSubscription,
  useRunAutoPost,
  useSubscriptions,
} from '@/components/subscriptions'
import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Card, CardContent } from '@/components/ui/Card'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
} from '@/components/ui/alert-dialog'
import { Separator } from '@/components/ui/separator'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { useListLedgersLedgersGet } from '@/shared/api/generated/endpoints/ledgers/ledgers'
import type { LedgerResponse, SubscriptionResponse } from '@/shared/api/generated/model'
import { Tabs as BaseTabs } from '@base-ui/react/tabs'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { CalendarDays, List, Loader2, Plus, Zap } from 'lucide-react'
import { useMemo, useState, useTransition } from 'react'

type FilterMode = 'all' | 'active' | 'due-soon' | 'paused'
type ScheduleView = 'calendar' | 'list'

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
        (new Date(`${sub.next_billing_date}T00:00:00`).setHours(0, 0, 0, 0) - today) / 86_400_000
      )
      return days <= 7
    }
    return true
  })

  const sortByDue = (a: SubscriptionResponse, b: SubscriptionResponse) => {
    return daysUntil(a.next_billing_date) - daysUntil(b.next_billing_date)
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
  const reduceMotion = useReducedMotion()
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [editing, setEditing] = useState<SubscriptionResponse | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<SubscriptionResponse | null>(null)
  const [filter, setFilter] = useState<FilterMode>('active')
  const [scheduleView, setScheduleView] = useState<ScheduleView>('calendar')
  const [actionError, setActionError] = useState<string | null>(null)
  const [, startTransition] = useTransition()

  const { data, isLoading, isError } = useSubscriptions(false)
  const { data: accountsData } = useAccountsForType('expense')
  const { data: ledgersRes } = useListLedgersLedgersGet()
  const deleteSubscription = useDeleteSubscription()
  const runAutoPost = useRunAutoPost()

  const subscriptions = useMemo(() => data?.items ?? [], [data])
  const ledgers = useMemo(() => extractArray<LedgerResponse>(ledgersRes), [ledgersRes])
  const reportingCurrency = getCanonicalLedger(ledgers)?.reporting_currency ?? 'HKD'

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
      (sub) => sub.active && classifyDue(daysUntil(sub.next_billing_date)) === 'overdue'
    ).length
  }, [subscriptions])

  const totalShown = groups.reduce((sum, group) => sum + group.items.length, 0)

  const openCreate = () => {
    setActionError(null)
    setEditing(null)
    setIsFormOpen(true)
  }

  const openEdit = (subscription: SubscriptionResponse) => {
    setActionError(null)
    setEditing(subscription)
    setIsFormOpen(true)
  }

  const handleDelete = (subscription: SubscriptionResponse) => {
    setActionError(null)
    setDeleteTarget(subscription)
  }

  const confirmDelete = async () => {
    if (!deleteTarget) return
    try {
      await deleteSubscription.mutateAsync({ id: deleteTarget.id })
      setDeleteTarget(null)
    } catch {
      setActionError('Delete failed. Please try again.')
    }
  }

  const handleAutoPost = async () => {
    try {
      setActionError(null)
      await runAutoPost.mutateAsync({ as_of: getTodayISO() })
    } catch {
      setActionError('Auto-post failed. Please try again.')
    }
  }

  const isEmpty = subscriptions.length === 0

  /** Header actions: matches Overview's right-aligned action chips on the breadcrumb bar. */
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
          className="flex w-full flex-col gap-8 p-6 lg:p-8 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Subscriptions"
        >
          {/* ───────────── Action error / overdue banner ───────────── */}
          {(actionError || isError) && (
            <Alert variant="destructive" className="border-rose-200 bg-rose-50 text-rose-700">
              <AlertTitle>Request failed</AlertTitle>
              <AlertDescription>
                {actionError ?? 'Failed to load subscriptions. Please refresh and retry.'}
              </AlertDescription>
            </Alert>
          )}

          {!isError && overdueCount > 0 && (
            <Alert className="border-amber-200 bg-amber-50/60 text-amber-900">
              <AlertTitle className="flex items-center gap-2 text-sm">
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-amber-500" />
                {overdueCount} overdue {overdueCount === 1 ? 'subscription' : 'subscriptions'}
              </AlertTitle>
              <AlertDescription className="text-xs text-amber-800/80">
                Some recurring bills are past due. Run auto-post or update each next-billing date
                from the row.
              </AlertDescription>
            </Alert>
          )}

          {/* ───────────── KPI rail ───────────── */}
          {isLoading ? (
            <div className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {[0, 1, 2, 3].map((index) => (
                <Card
                  key={index}
                  className="border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none"
                >
                  <div className="flex flex-col">
                    <div className="flex h-[29px] items-center px-1">
                      <Skeleton className="h-3 w-24 rounded-md bg-zinc-200/80" />
                    </div>
                    <Card className="border-zinc-200/80 bg-white shadow-sm">
                      <CardContent className="flex h-[130px] flex-col justify-between p-4">
                        <Skeleton className="h-9 w-32 rounded-lg" />
                        <Skeleton className="h-3 w-40 rounded" />
                      </CardContent>
                    </Card>
                  </div>
                </Card>
              ))}
            </div>
          ) : (
            <SubscriptionStatRail subscriptions={subscriptions} baseCurrency={reportingCurrency} />
          )}

          <Separator className="bg-zinc-200/70" decorative />

          {/* ───────────── Insights (cadence mix · top vendors · 6mo trend) ───────────── */}
          {!isLoading && !isEmpty && (
            <SubscriptionInsights subscriptions={subscriptions} baseCurrency={reportingCurrency} />
          )}

          <BaseTabs.Root
            value={isEmpty ? 'list' : scheduleView}
            onValueChange={(value) => {
              if (value === 'calendar' || value === 'list') {
                setScheduleView(value)
              }
            }}
            className="flex flex-col gap-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-col gap-1">
                <h2 className="text-sm font-medium text-foreground">Subscription schedule</h2>
                <p className="text-xs text-muted-foreground">
                  Calendar-first planning for recurring charges and standing orders.
                </p>
              </div>
              <BaseTabs.List
                activateOnFocus
                className="relative inline-flex h-9 items-center gap-1 rounded-lg border border-zinc-200/70 bg-zinc-50/80 p-1"
                aria-label="Subscription schedule views"
              >
                <BaseTabs.Tab
                  value="calendar"
                  disabled={isEmpty}
                  className="inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-xs font-medium text-muted-foreground transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-[active]:bg-white data-[active]:text-foreground data-[active]:shadow-sm disabled:pointer-events-none disabled:opacity-50"
                >
                  <CalendarDays data-icon="inline-start" className="size-3.5" />
                  Calendar
                </BaseTabs.Tab>
                <BaseTabs.Tab
                  value="list"
                  className="inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-xs font-medium text-muted-foreground transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-[active]:bg-white data-[active]:text-foreground data-[active]:shadow-sm"
                >
                  <List data-icon="inline-start" className="size-3.5" />
                  List
                </BaseTabs.Tab>
              </BaseTabs.List>
            </div>

            <BaseTabs.Panel value="calendar" className="focus-visible:outline-none">
              {!isLoading && !isEmpty && (
                <SubscriptionCalendarView
                  subscriptions={subscriptions}
                  baseCurrency={reportingCurrency}
                  onEdit={openEdit}
                />
              )}
            </BaseTabs.Panel>

            <BaseTabs.Panel value="list" className="focus-visible:outline-none">
              <Card className="border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none">
                <div className="flex min-w-0 flex-col">
                  <div className="flex h-[29px] w-full shrink-0 items-center justify-between px-1">
                    <span className="text-xs font-normal text-muted-foreground">
                      Standing charges
                    </span>
                    <span className="text-[11px] tabular-nums text-muted-foreground">
                      {totalShown} of {subscriptions.length} shown
                    </span>
                  </div>
                  <Card className="min-w-0 overflow-hidden border-zinc-200/80 bg-white shadow-sm">
                    <CardContent className="flex flex-col gap-5 p-4 lg:p-5">
                      <div
                        role="tablist"
                        aria-label="Filter subscriptions"
                        className="inline-flex w-fit items-center gap-1 rounded-lg border border-zinc-200/70 bg-zinc-50/60 p-1"
                      >
                        {FILTERS.map((option) => {
                          const isActive = filter === option.value
                          return (
                            <button
                              key={option.value}
                              role="tab"
                              type="button"
                              aria-selected={isActive}
                              onClick={() => startTransition(() => setFilter(option.value))}
                              className={cn(
                                'relative h-7 rounded-md px-3 text-xs font-medium tracking-tight transition-colors',
                                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                                isActive
                                  ? 'text-foreground'
                                  : 'text-muted-foreground hover:text-foreground'
                              )}
                            >
                              {isActive && (
                                <motion.span
                                  layoutId="filter-pill"
                                  className="absolute inset-0 rounded-md bg-white shadow-sm ring-1 ring-zinc-200/70"
                                  transition={
                                    reduceMotion
                                      ? { duration: 0 }
                                      : { type: 'spring', stiffness: 320, damping: 28 }
                                  }
                                />
                              )}
                              <span className="relative">{option.label}</span>
                            </button>
                          )
                        })}
                      </div>

                      <AnimatePresence mode="wait">
                        {isLoading ? (
                          <motion.div
                            key="loading"
                            initial={reduceMotion ? undefined : { opacity: 0 }}
                            animate={reduceMotion ? undefined : { opacity: 1 }}
                            exit={reduceMotion ? undefined : { opacity: 0 }}
                            className="flex flex-col gap-1"
                          >
                            {[1, 2, 3, 4, 5, 6].map((index) => (
                              <div
                                key={index}
                                className="flex items-center gap-3 border-b border-zinc-100 px-2 py-2.5"
                              >
                                <Skeleton className="h-7 w-7 rounded-md bg-zinc-100" />
                                <Skeleton className="h-3 w-2/5 bg-zinc-100" />
                                <Skeleton className="ml-auto h-3 w-16 bg-zinc-100" />
                              </div>
                            ))}
                          </motion.div>
                        ) : isEmpty ? (
                          <motion.div
                            key="empty"
                            initial={reduceMotion ? undefined : { opacity: 0, y: 18 }}
                            animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
                            exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
                            className="flex flex-col items-center gap-5 py-20 text-center"
                          >
                            <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-zinc-50 ring-1 ring-zinc-200/70">
                              <Plus className="size-5 text-muted-foreground" />
                            </div>
                            <div className="flex max-w-md flex-col gap-1.5">
                              <p className="text-base font-medium text-foreground">
                                No subscriptions yet
                              </p>
                              <p className="text-sm text-muted-foreground">
                                Add your first recurring expense to start tracking standing charges.
                              </p>
                            </div>
                            <Button
                              type="button"
                              size="sm"
                              onClick={openCreate}
                              className="h-8 px-2.5 text-[13px] shadow-none"
                            >
                              <Plus data-icon="inline-start" className="size-3.5" />
                              Add subscription
                            </Button>
                          </motion.div>
                        ) : groups.length === 0 ? (
                          <motion.div
                            key="filter-empty"
                            initial={reduceMotion ? undefined : { opacity: 0 }}
                            animate={reduceMotion ? undefined : { opacity: 1 }}
                            exit={reduceMotion ? undefined : { opacity: 0 }}
                            className="flex flex-col items-center gap-2 py-16 text-center"
                          >
                            <p className="text-sm font-medium text-foreground">
                              Nothing matches this filter
                            </p>
                            <p className="max-w-md text-xs text-muted-foreground">
                              Try a different filter or add a subscription that fits.
                            </p>
                          </motion.div>
                        ) : (
                          <motion.div
                            key="list"
                            layout
                            initial={reduceMotion ? undefined : { opacity: 0, y: 12 }}
                            animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
                            exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
                            transition={reduceMotion ? { duration: 0 } : { duration: 0.28 }}
                            className="flex flex-col gap-7"
                          >
                            {groups.map((group) => (
                              <section
                                key={group.frequency}
                                aria-label={`${group.label} subscriptions`}
                              >
                                <header className="mb-1 flex items-baseline justify-between gap-4 border-b border-zinc-200/70 pb-1.5">
                                  <div className="flex items-baseline gap-3">
                                    <h2 className="text-xs font-normal text-muted-foreground">
                                      {group.label}
                                    </h2>
                                    <span className="text-[11px] tabular-nums text-muted-foreground/70">
                                      {group.items.length}{' '}
                                      {group.items.length === 1 ? 'item' : 'items'}
                                    </span>
                                  </div>
                                  {!group.isPaused && group.monthlySubtotal > 0 && (
                                    <p className="text-[11px] tabular-nums text-muted-foreground">
                                      {formatMoney(group.monthlySubtotal, 'HKD')}
                                      <span className="ml-1 text-muted-foreground/70">
                                        /mo equiv.
                                      </span>
                                    </p>
                                  )}
                                </header>

                                <SubscriptionsTable
                                  subscriptions={group.items}
                                  accountNameById={accountNameById}
                                  onEdit={openEdit}
                                  onDelete={handleDelete}
                                />
                              </section>
                            ))}
                          </motion.div>
                        )}
                      </AnimatePresence>
                    </CardContent>
                  </Card>
                </div>
              </Card>
            </BaseTabs.Panel>
          </BaseTabs.Root>
        </main>
      </div>

      <SubscriptionForm open={isFormOpen} editing={editing} onClose={() => setIsFormOpen(false)} />

      <AlertDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null)
        }}
      >
        <AlertDialogContent className="max-w-md border-0 shadow-xl sm:max-w-md">
          <div className="flex flex-col gap-3">
            <h2 className="text-xl font-semibold tracking-tight">Delete subscription?</h2>
            <AlertDialogDescription>
              <span className="font-medium text-foreground">{deleteTarget?.name}</span> will be
              permanently removed.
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
