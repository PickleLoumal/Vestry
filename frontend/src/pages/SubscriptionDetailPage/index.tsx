import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  FREQUENCY_LABEL,
  SubscriptionBrandMark,
  SubscriptionForm,
  classifyDue,
  daysUntil,
  formatMoney,
  getCurrencySymbol,
  normalizeMonthlyAmount,
  normalizeYearlyAmount,
  useDeleteSubscription,
  useRunAutoPost,
  useSubscriptionChargeStats,
  useSubscriptions,
} from '@/components/subscriptions'
import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { MetricCard } from '@/components/ui/MetricCard'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
} from '@/components/ui/alert-dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import { useListCategoriesCategoriesGet } from '@/shared/api'
import type { CategoryResponse, SubscriptionResponse } from '@/shared/api/generated/model'
import { CircleSlash, Loader2, Pencil, Trash2, TrendingUp, Zap } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router'

function todayISO(timeZone: string): string {
  return getLocalDateKey(new Date(), timeZone)
}

/* ────────────────────────── helpers ────────────────────────── */

function formatAbsoluteDate(iso: string): string {
  const parsed = new Date(`${iso}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) return iso
  return new Intl.DateTimeFormat('en-HK', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(parsed)
}

function formatDateChip(iso: string): { month: string; day: string; weekday: string } {
  const parsed = new Date(`${iso}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) return { month: '—', day: '—', weekday: '' }
  return {
    month: new Intl.DateTimeFormat('en-US', { month: 'short' }).format(parsed).toUpperCase(),
    day: new Intl.DateTimeFormat('en-US', { day: 'numeric' }).format(parsed),
    weekday: new Intl.DateTimeFormat('en-US', { weekday: 'short' }).format(parsed),
  }
}

/* ────────────────────────── Page ────────────────────────── */

export function SubscriptionDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const timezone = useProfileTimezone()
  const asOf = getLocalDateKey(new Date(), timezone)

  const [isFormOpen, setIsFormOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)

  const { data, isLoading, isError } = useSubscriptions(false, asOf)
  const { data: accountsData } = useAccountsForType('expense')
  const { data: categoriesData } = useListCategoriesCategoriesGet()
  const deleteSubscription = useDeleteSubscription()
  const runAutoPost = useRunAutoPost()

  const subscription: SubscriptionResponse | null = useMemo(() => {
    return data?.items.find((s) => s.id === id) ?? null
  }, [data, id])

  const { stats, isLoading: statsLoading } = useSubscriptionChargeStats(subscription)

  const account = useMemo(
    () => accountsData?.source_accounts.find((a) => a.id === subscription?.account_id) ?? null,
    [accountsData, subscription]
  )

  const category = useMemo<CategoryResponse | null>(() => {
    if (!subscription?.category_id) return null
    /**
     * Orval types this as a Response wrapper, but `customFetch` unwraps to the inner body
     * at runtime, so we narrow defensively (same pattern as `QuickAddForm`).
     */
    const items =
      categoriesData && 'items' in categoriesData && Array.isArray(categoriesData.items)
        ? (categoriesData.items as CategoryResponse[])
        : []
    return items.find((c) => c.id === subscription.category_id) ?? null
  }, [categoriesData, subscription])

  /* ───── action handlers ───── */

  const handleDelete = async () => {
    if (!subscription) return
    try {
      await deleteSubscription.mutateAsync({
        id: subscription.id,
        expectedVersion: subscription.version,
      })
      setSuccessMessage(null)
      setDeleteOpen(false)
      navigate('/subscriptions')
    } catch {
      setActionError('Delete failed. Please try again.')
    }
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

  /* ───── states: loading / not found / error ───── */

  if (isLoading) {
    return (
      <div className="flex min-h-0 w-full flex-1 flex-col bg-white">
        <AccountsWorkspaceHeader
          breadcrumbs={[{ label: 'Subscriptions', to: '/subscriptions' }, { label: 'Loading…' }]}
        />
        <main className="min-h-0 flex-1 overflow-y-auto p-6 lg:p-8">
          <div className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <MetricCard
                key={i}
                label={<Skeleton className="h-3 w-24 rounded-md bg-zinc-200/80" />}
                contentClassName="flex h-[130px] flex-col justify-between p-4"
              >
                <Skeleton className="h-9 w-32 rounded-lg" />
                <Skeleton className="h-3 w-40 rounded" />
              </MetricCard>
            ))}
          </div>
        </main>
      </div>
    )
  }

  if (isError) {
    return (
      <div className="flex min-h-0 w-full flex-1 flex-col bg-white">
        <AccountsWorkspaceHeader
          breadcrumbs={[{ label: 'Subscriptions', to: '/subscriptions' }, { label: 'Error' }]}
        />
        <main className="min-h-0 flex-1 overflow-y-auto p-6 lg:p-8">
          <Alert variant="destructive" className="border-rose-200 bg-rose-50 text-rose-700">
            <AlertTitle>Failed to load subscription</AlertTitle>
            <AlertDescription>Refresh the page and try again.</AlertDescription>
          </Alert>
        </main>
      </div>
    )
  }

  if (!subscription) {
    return (
      <div className="flex min-h-0 w-full flex-1 flex-col bg-white">
        <AccountsWorkspaceHeader
          breadcrumbs={[{ label: 'Subscriptions', to: '/subscriptions' }, { label: 'Not found' }]}
        />
        <main className="min-h-0 flex-1 overflow-y-auto p-6 lg:p-8">
          <div className="flex flex-col items-center gap-4 py-24 text-center">
            <CircleSlash className="size-8 text-muted-foreground/60" aria-hidden />
            <div className="flex flex-col gap-1.5">
              <p className="text-base font-medium text-foreground">Subscription not found</p>
              <p className="max-w-md text-sm text-muted-foreground">
                It may have been deleted or you don't have access to it.
              </p>
            </div>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="h-8 px-2.5 text-[13px]"
              onClick={() => navigate('/subscriptions')}
            >
              Back to subscriptions
            </Button>
          </div>
        </main>
      </div>
    )
  }

  /* ───── derived display values ───── */

  const symbol = getCurrencySymbol(subscription.currency)
  const monthly = normalizeMonthlyAmount(subscription)
  const yearly = normalizeYearlyAmount(subscription)
  const days = subscription.next_due_date
    ? daysUntil(subscription.next_due_date)
    : Number.POSITIVE_INFINITY
  const dueState = classifyDue(days)
  const isOverdue = dueState === 'overdue'
  const cadenceLabel =
    FREQUENCY_LABEL[subscription.schedule.frequency] ?? subscription.schedule.frequency
  const dueChip = subscription.next_due_date
    ? formatDateChip(subscription.next_due_date)
    : { month: '—', day: '—', weekday: 'Paused' }
  const detailMetaRows = [
    {
      label: 'Next charge',
      value: subscription.next_due_date
        ? formatAbsoluteDate(subscription.next_due_date)
        : 'No upcoming charge',
    },
    { label: 'Account', value: account?.name ?? 'Unassigned' },
    { label: 'Category', value: category?.full_path ?? category?.name ?? 'Uncategorized' },
    { label: 'Tags', value: subscription.tags.length > 0 ? subscription.tags.join(', ') : '—' },
    { label: 'Monthly equiv.', value: formatMoney(monthly, subscription.currency) },
    { label: 'Annualized', value: formatMoney(yearly, subscription.currency) },
  ]
  const recentHeroCharges = stats?.charges.slice(0, 5) ?? []

  /* ───── header actions ───── */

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
        variant="ghost"
        size="sm"
        onClick={() => setIsFormOpen(true)}
        className="h-8 px-2.5 text-[13px] font-medium shadow-none"
      >
        <Pencil data-icon="inline-start" className="size-3.5" />
        Edit
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        onClick={() => setDeleteOpen(true)}
        className="h-8 px-2.5 text-[13px] font-medium text-muted-foreground shadow-none hover:text-rose-600"
      >
        <Trash2 data-icon="inline-start" className="size-3.5" />
        Delete
      </Button>
    </>
  )

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[
          { label: 'Subscriptions', to: '/subscriptions' },
          { label: subscription.name },
        ]}
        actions={headerActions}
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="flex w-full flex-col gap-8 p-6 lg:p-8 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label={`Subscription details for ${subscription.name}`}
        >
          {actionError && (
            <Alert variant="destructive" className="border-rose-200 bg-rose-50 text-rose-700">
              <AlertTitle>Request failed</AlertTitle>
              <AlertDescription>{actionError}</AlertDescription>
            </Alert>
          )}

          {!actionError && successMessage && (
            <Alert className="border-emerald-200 bg-emerald-50/70 text-emerald-900">
              <AlertTitle className="text-sm">Updated</AlertTitle>
              <AlertDescription className="text-xs text-emerald-800/80">
                {successMessage}
              </AlertDescription>
            </Alert>
          )}

          <section
            className="overflow-hidden rounded-[18px] bg-white shadow-[0_0_0_1px_rgba(0,0,0,0.025),0_16px_44px_rgba(0,0,0,0.06)]"
            aria-label="Subscription overview"
          >
            <div className="flex min-h-[520px] flex-col">
              <div className="grid grid-cols-1 border-b border-zinc-100 lg:grid-cols-[minmax(0,0.86fr)_minmax(360px,1.14fr)]">
                <div className="px-6 pb-16 pt-5">
                  <div className="flex h-full min-h-[260px] flex-col justify-between gap-[1.5cm] pt-1">
                    <div className="flex items-start justify-between gap-4">
                      <SubscriptionBrandMark
                        name={subscription.name}
                        sourceUrl={subscription.source_url}
                        iconSource={subscription.icon_source}
                        iconUrl={subscription.icon_url}
                        size="lg"
                        dimmed={!subscription.active}
                        className="size-12 rounded-2xl text-[13px]"
                      />
                      <span className="flex h-12 flex-col items-center justify-center text-center">
                        <span className="rounded-md bg-zinc-900 px-1.5 py-0.5 text-[9px] font-medium leading-none tracking-wide text-white shadow-sm">
                          {dueChip.month}
                        </span>
                        <span className="mt-1 text-sm font-semibold leading-none tabular-nums text-zinc-900">
                          {dueChip.day}
                        </span>
                        <span className="mt-1.5 text-[8px] leading-none text-zinc-400">
                          {dueChip.weekday}
                        </span>
                      </span>
                    </div>

                    <div className="flex flex-col gap-3">
                      <div className="flex flex-col gap-1.5">
                        <h1
                          className={cn(
                            'truncate text-[13px] font-medium leading-snug text-zinc-500',
                            !subscription.active && 'text-zinc-400'
                          )}
                        >
                          {subscription.name}
                        </h1>
                        <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
                          <span className="text-[28px] font-semibold leading-none tracking-tight tabular-nums text-zinc-900">
                            {formatMoney(subscription.amount, subscription.currency)}
                          </span>
                          <span className="text-sm text-zinc-400">
                            {subscription.schedule.frequency === 'monthly' ? '/mo' : cadenceLabel}
                          </span>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="rounded-md bg-zinc-100 px-2 py-0.5 text-[11px] font-normal text-zinc-600">
                          {cadenceLabel}
                        </span>
                        <span
                          className={cn(
                            'rounded-md px-2 py-0.5 text-[11px] font-normal',
                            subscription.auto_post
                              ? 'bg-emerald-50 text-emerald-700'
                              : 'bg-zinc-100 text-zinc-600'
                          )}
                        >
                          {subscription.auto_post ? 'Auto-post' : 'Manual'}
                        </span>
                        <span
                          className={cn(
                            'rounded-md px-2 py-0.5 text-[11px] font-normal',
                            subscription.active
                              ? 'bg-zinc-100 text-zinc-600'
                              : 'bg-amber-50 text-amber-700'
                          )}
                        >
                          {subscription.active ? 'Active' : 'Paused'}
                        </span>
                      </div>
                    </div>
                  </div>
                </div>

                <div className="flex min-h-[260px] flex-col justify-end border-t border-zinc-100 px-6 pb-16 pt-5 lg:border-l lg:border-t-0">
                  <div className="flex flex-col gap-2.5">
                    {detailMetaRows.map((row) => (
                      <div
                        key={row.label}
                        className="flex items-center gap-3 border-b border-zinc-100 pb-2.5"
                      >
                        <span className="w-28 shrink-0 whitespace-nowrap text-[12px] font-medium text-zinc-400">
                          {row.label}
                        </span>
                        <div className="flex min-w-0 flex-1 items-center justify-end gap-2 text-right">
                          <span className="truncate text-[13px] font-medium text-zinc-700">
                            {row.value}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              <div className="flex min-h-0 flex-1 flex-col px-6 py-6">
                <div className="mb-3 flex items-center justify-between gap-3">
                  <h2 className="text-[13px] font-medium text-zinc-700">Recent transactions</h2>
                  {stats ? (
                    <span className="text-[11px] tabular-nums text-zinc-400">
                      {stats.charges.length} matched
                    </span>
                  ) : null}
                </div>

                {statsLoading ? (
                  <div className="flex flex-col gap-1">
                    {[0, 1, 2, 3, 4].map((index) => (
                      <div key={index} className="grid grid-cols-[minmax(0,1fr)_auto] gap-3 py-3">
                        <Skeleton className="h-4 w-44 bg-zinc-100" />
                        <Skeleton className="h-4 w-16 bg-zinc-100" />
                      </div>
                    ))}
                  </div>
                ) : recentHeroCharges.length === 0 ? (
                  <div className="flex min-h-[260px] flex-col items-center justify-center text-center">
                    <Zap className="size-4 text-zinc-400" aria-hidden />
                    <p className="mt-2 text-[13px] font-medium text-zinc-700">No recent charges</p>
                    <p className="mt-1 max-w-xs text-[12px] text-zinc-400">
                      Matched ledger transactions will appear here when charges post.
                    </p>
                  </div>
                ) : (
                  <ul className="min-h-0 flex-1 divide-y divide-zinc-100 overflow-y-auto">
                    {recentHeroCharges.map((charge) => (
                      <li
                        key={charge.transaction.id}
                        className="grid grid-cols-[minmax(0,1fr)_auto] gap-3 py-3"
                      >
                        <div className="min-w-0">
                          <p className="truncate text-[13px] font-medium text-zinc-800">
                            {charge.transaction.description || subscription.name}
                          </p>
                          <p className="mt-0.5 truncate text-[11px] text-zinc-400">
                            {formatAbsoluteDate(charge.date)}
                            {charge.transaction.source_account
                              ? ` · ${charge.transaction.source_account}`
                              : ''}
                          </p>
                        </div>
                        <p className="whitespace-nowrap text-[13px] font-medium tabular-nums text-zinc-900">
                          {formatMoney(charge.amount, charge.currency)}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </section>

          {/* ───────── Overdue / drift banners ───────── */}
          {isOverdue && subscription.active && subscription.next_due_date && (
            <Alert className="border-rose-200 bg-rose-50/70 text-rose-900">
              <AlertTitle className="flex items-center gap-2 text-sm">
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-rose-500" />
                {Math.abs(days)} {Math.abs(days) === 1 ? 'day' : 'days'} overdue
              </AlertTitle>
              <AlertDescription className="text-xs text-rose-800/80">
                Next charge was due {formatAbsoluteDate(subscription.next_due_date)}. Run auto-post
                or edit the schedule to bring this current.
              </AlertDescription>
            </Alert>
          )}

          {stats?.driftLevel === 'major' && stats.lastCharge && (
            <Alert className="border-amber-200 bg-amber-50/60 text-amber-900">
              <AlertTitle className="flex items-center gap-2 text-sm">
                <TrendingUp className="size-3.5" />
                Price drift detected
              </AlertTitle>
              <AlertDescription className="text-xs text-amber-800/80">
                Last charge on {formatAbsoluteDate(stats.lastCharge.date)} was{' '}
                <span className="font-medium tabular-nums">
                  {symbol}
                  {stats.lastCharge.amount.toLocaleString()}
                </span>{' '}
                — {(Math.abs(stats.lastCharge.driftPct) * 100).toFixed(1)}%{' '}
                {stats.lastCharge.drift > 0 ? 'above' : 'below'} the expected{' '}
                <span className="font-medium tabular-nums">
                  {symbol}
                  {subscription.amount.toLocaleString()}
                </span>
                . Consider updating the recurring amount.
              </AlertDescription>
            </Alert>
          )}
        </main>
      </div>

      {/* Edit dialog */}
      <SubscriptionForm
        open={isFormOpen}
        editing={subscription}
        onClose={() => setIsFormOpen(false)}
      />

      {/* Delete confirmation */}
      <AlertDialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <AlertDialogContent className="max-w-md border-0 shadow-xl sm:max-w-md">
          <div className="flex flex-col gap-3">
            <h2 className="text-xl font-semibold tracking-tight">Delete subscription?</h2>
            <AlertDialogDescription>
              <span className="font-medium text-foreground">{subscription.name}</span> will be
              permanently removed. Any historical charges in the ledger will remain unaffected.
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
                onClick={handleDelete}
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
