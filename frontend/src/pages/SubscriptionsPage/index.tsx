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
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { cn } from '@/lib/utils'
import { useListLedgersLedgersGet } from '@/shared/api/generated/endpoints/ledgers/ledgers'
import type { LedgerResponse, SubscriptionResponse } from '@/shared/api/generated/model'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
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

function isFilterMode(value: string): value is FilterMode {
  return FILTERS.some((option) => option.value === value)
}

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
  const reduceMotion = useReducedMotion()
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [editing, setEditing] = useState<SubscriptionResponse | null>(null)
  const [previewing, setPreviewing] = useState<SubscriptionResponse | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<SubscriptionResponse | null>(null)
  const [filter, setFilter] = useState<FilterMode>('active')
  const [actionError, setActionError] = useState<string | null>(null)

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
    setEditing(null)
    setIsFormOpen(true)
  }

  const openEdit = (subscription: SubscriptionResponse) => {
    setActionError(null)
    setPreviewing(null)
    setEditing(subscription)
    setIsFormOpen(true)
  }

  const openPreview = (subscription: SubscriptionResponse) => {
    setActionError(null)
    setPreviewing(subscription)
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
                Some recurring bills are past due. Run auto-post or update the billing anchor from
                the row.
              </AlertDescription>
            </Alert>
          )}

          {/* ───────────── KPI hero band (full-width, airy opening) ───────────── */}
          {isLoading ? (
            <section className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {[0, 1, 2, 3].map((index) => (
                <Card
                  key={index}
                  className="rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]"
                >
                  <div className="flex h-[29px] items-center px-1">
                    <Skeleton className="h-3 w-24 rounded-md bg-zinc-200/80" />
                  </div>
                  <Card className="rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.025),0_5px_14px_rgba(0,0,0,0.03)] ring-1 ring-black/[0.02]">
                    <CardContent className="flex h-[130px] flex-col justify-between p-4">
                      <Skeleton className="h-9 w-32 rounded-lg" />
                      <Skeleton className="h-3 w-40 rounded" />
                    </CardContent>
                  </Card>
                </Card>
              ))}
            </section>
          ) : (
            <SubscriptionStatRail
              subscriptions={subscriptions}
              baseCurrency={reportingCurrency}
              fxRates={fxRates}
              layout="grid"
            />
          )}

          <Separator className="bg-zinc-200/70" decorative />

          {/* ───────────── Billing calendar (full width) ───────────── */}
          {isLoading ? (
            <Card className="rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] p-1.5 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]">
              <div className="flex h-[29px] items-center justify-between px-1">
                <Skeleton className="h-3 w-28 rounded-md bg-zinc-200/80" />
                <Skeleton className="h-3 w-36 rounded-md bg-zinc-200/80" />
              </div>
              <Card className="overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)] ring-1 ring-black/[0.02]">
                <CardContent className="flex min-h-[520px] flex-col gap-4 p-4 lg:p-5">
                  <div className="flex items-center justify-between">
                    <Skeleton className="h-7 w-44 rounded-lg" />
                    <Skeleton className="h-7 w-16 rounded-lg" />
                  </div>
                  <Skeleton className="min-h-[430px] rounded-lg bg-zinc-100" />
                </CardContent>
              </Card>
            </Card>
          ) : (
            <SubscriptionCalendarView
              subscriptions={subscriptions}
              baseCurrency={reportingCurrency}
              fxRates={fxRates}
              onEdit={openPreview}
            />
          )}

          {/* ───────────── Insights (cadence mix · 6mo trend) ───────────── */}
          {!isLoading && !isEmpty && (
            <SubscriptionInsights
              subscriptions={subscriptions}
              baseCurrency={reportingCurrency}
              fxRates={fxRates}
            />
          )}

          <Separator className="bg-zinc-200/70" decorative />

          <section className="flex flex-col gap-4">
            <Card className="rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]">
              <div className="flex min-w-0 flex-col">
                <div className="flex h-[29px] w-full shrink-0 items-center justify-between px-1">
                  <span className="text-xs font-normal text-muted-foreground">
                    Standing charges
                  </span>
                  <span className="text-[11px] tabular-nums text-muted-foreground">
                    {totalShown} of {subscriptions.length} shown
                  </span>
                </div>
                <Card className="min-w-0 overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)] ring-1 ring-black/[0.02]">
                  <CardContent className="flex flex-col gap-5 p-4 lg:p-5">
                    <ToggleGroup
                      type="single"
                      value={filter}
                      onValueChange={(value) => {
                        if (isFilterMode(value)) {
                          setFilter(value)
                        }
                      }}
                      aria-label="Filter subscriptions"
                      className="w-fit rounded-[12px] bg-[#F7F7F7] p-1 shadow-[0_1px_2px_rgba(0,0,0,0.018),0_3px_8px_rgba(0,0,0,0.018)]"
                    >
                      {FILTERS.map((option) => (
                        <ToggleGroupItem
                          key={option.value}
                          value={option.value}
                          size="sm"
                          className={cn(
                            'h-8 rounded-lg px-3 text-[12px] font-normal tracking-normal text-zinc-500 shadow-none transition-colors duration-200 ease-[cubic-bezier(0.2,0,0,1)]',
                            'data-[state=on]:bg-white data-[state=on]:text-zinc-900 data-[state=on]:shadow-[0_1px_2px_rgba(0,0,0,0.03),0_5px_12px_rgba(0,0,0,0.03)]'
                          )}
                        >
                          {option.label}
                        </ToggleGroupItem>
                      ))}
                    </ToggleGroup>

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
                          {groups.map((group) => {
                            const monthlySubtotal = summarizeConvertedSubscriptionPeriod(
                              group.items,
                              reportingCurrency,
                              fxRates,
                              'monthly'
                            )
                            return (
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
                                  {!group.isPaused && monthlySubtotal.convertedCount > 0 && (
                                    <p className="text-[11px] tabular-nums text-muted-foreground">
                                      {formatConvertedSubtotal(monthlySubtotal, reportingCurrency)}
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
                            )
                          })}
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </CardContent>
                </Card>
              </div>
            </Card>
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
