import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  FREQUENCY_LABEL,
  type LinkedCharge,
  SubscriptionBrandMark,
  type SubscriptionChargeStats,
  SubscriptionForm,
  classifyDue,
  daysUntil,
  formatDateLabel,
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
import { useListCategoriesCategoriesGet } from '@/shared/api'
import type { CategoryResponse, SubscriptionResponse } from '@/shared/api/generated/model'
import { motion, useReducedMotion } from 'framer-motion'
import {
  ArrowDownRight,
  ArrowUpRight,
  ChevronRight,
  CircleSlash,
  Loader2,
  Pencil,
  Trash2,
  TrendingUp,
  Zap,
} from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'

/* ────────────────────────── helpers ────────────────────────── */

function getTodayISO(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}

function formatRelativeDate(iso: string): string {
  const days = daysUntil(iso)
  if (days === 0) return 'Today'
  if (days === 1) return 'Tomorrow'
  if (days === -1) return 'Yesterday'
  if (days > 0 && days <= 30) return `In ${days}d`
  if (days < 0 && days >= -30) return `${Math.abs(days)}d ago`
  return formatDateLabel(iso)
}

function formatAbsoluteDate(iso: string): string {
  const parsed = new Date(`${iso}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) return iso
  return new Intl.DateTimeFormat('en-HK', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(parsed)
}

/* ────────────────────────── KPI card primitive ────────────────────────── */

interface KpiTileProps {
  label: string
  value: string
  meta: string
  index: number
  emphasize?: 'positive' | 'negative' | 'warning' | null
}

function KpiTile({ label, value, meta, index, emphasize = null }: KpiTileProps) {
  const reduceMotion = useReducedMotion()

  return (
    <motion.div
      initial={reduceMotion ? undefined : { opacity: 0, y: 8 }}
      animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
      transition={
        reduceMotion ? { duration: 0 } : { delay: index * 0.04, duration: 0.32, ease: 'easeOut' }
      }
    >
      <Card className="border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none">
        <div className="flex flex-col">
          <div className="flex h-[29px] w-full items-center px-1">
            <span className="min-w-0 truncate text-xs font-normal text-muted-foreground">
              {label}
            </span>
          </div>
          <Card className="border-zinc-200/80 bg-white shadow-sm">
            <CardContent className="flex h-[130px] flex-col justify-between p-4">
              <p
                className={cn(
                  'text-4xl font-light tabular-nums tracking-tight',
                  emphasize === 'negative' && 'text-rose-600',
                  emphasize === 'positive' && 'text-emerald-600',
                  emphasize === 'warning' && 'text-amber-600',
                  !emphasize && 'text-foreground'
                )}
              >
                {value}
              </p>
              <p className="text-xs leading-snug text-muted-foreground">{meta}</p>
            </CardContent>
          </Card>
        </div>
      </Card>
    </motion.div>
  )
}

/* ────────────────────────── Charge history row ────────────────────────── */

function ChargeRow({
  charge,
  expected,
  currency,
}: {
  charge: LinkedCharge
  expected: number
  currency: string
}) {
  const symbol = getCurrencySymbol(currency)
  const driftAbs = Math.abs(charge.driftPct)
  const driftIsMajor = driftAbs >= 0.05
  const driftIsMinor = driftAbs >= 0.005 && driftAbs < 0.05

  return (
    <div className="group flex items-center gap-4 border-b border-zinc-200/60 px-2 py-3 last:border-b-0 hover:bg-zinc-50/60">
      <div className="flex w-24 flex-col">
        <span className="text-[13px] font-medium tabular-nums text-foreground">
          {formatAbsoluteDate(charge.date)}
        </span>
        <span className="text-[11px] text-muted-foreground/70">
          {formatRelativeDate(charge.date)}
        </span>
      </div>

      <div className="min-w-0 flex-1">
        <p className="truncate text-[13px] text-foreground">{charge.transaction.description}</p>
        {charge.transaction.category_name && (
          <p className="mt-0.5 text-[11px] text-muted-foreground/70">
            {charge.transaction.category_path ?? charge.transaction.category_name}
          </p>
        )}
      </div>

      {/* Drift indicator (only when meaningful) */}
      <div className="hidden w-28 items-center justify-end gap-1.5 md:flex">
        {driftIsMajor && (
          <span
            className={cn(
              'inline-flex items-center gap-0.5 rounded-sm px-1.5 py-0.5 text-[10px] font-medium tabular-nums',
              charge.drift > 0 ? 'bg-rose-50 text-rose-700' : 'bg-emerald-50 text-emerald-700'
            )}
          >
            {charge.drift > 0 ? (
              <ArrowUpRight className="size-3" />
            ) : (
              <ArrowDownRight className="size-3" />
            )}
            {(driftAbs * 100).toFixed(1)}%
          </span>
        )}
        {driftIsMinor && (
          <span className="text-[10px] tabular-nums text-muted-foreground/70">
            ±{(driftAbs * 100).toFixed(1)}%
          </span>
        )}
        {!driftIsMajor && !driftIsMinor && expected > 0 && (
          <span className="text-[10px] uppercase tracking-[0.16em] text-muted-foreground/50">
            on plan
          </span>
        )}
      </div>

      <div className="flex w-28 flex-col items-end gap-0.5">
        <span className="text-[14px] font-medium tabular-nums tracking-tight text-foreground">
          {symbol}
          {charge.amount.toLocaleString(undefined, {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          })}
        </span>
      </div>
    </div>
  )
}

/* ────────────────────────── Page ────────────────────────── */

export function SubscriptionDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()

  const [isFormOpen, setIsFormOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const { data, isLoading, isError } = useSubscriptions(false)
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
      await deleteSubscription.mutateAsync({ id: subscription.id })
      setDeleteOpen(false)
      navigate('/subscriptions')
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
              <Card
                key={i}
                className="border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 shadow-none"
              >
                <div className="flex h-[29px] items-center px-1">
                  <Skeleton className="h-3 w-24 rounded-md bg-zinc-200/80" />
                </div>
                <Card className="border-zinc-200/80 bg-white shadow-sm">
                  <CardContent className="flex h-[130px] flex-col justify-between p-4">
                    <Skeleton className="h-9 w-32 rounded-lg" />
                    <Skeleton className="h-3 w-40 rounded" />
                  </CardContent>
                </Card>
              </Card>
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
  const days = daysUntil(subscription.next_due_date)
  const dueState = classifyDue(days)
  const isOverdue = dueState === 'overdue'
  const isDueSoon = dueState === 'today' || dueState === 'soon'
  const cadenceLabel = FREQUENCY_LABEL[subscription.frequency] ?? subscription.frequency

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

          {/* ───────── Hero: identity + headline amount ───────── */}
          <Card className="border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none">
            <div className="flex h-[29px] w-full items-center px-1">
              <span className="text-xs font-normal text-muted-foreground">Subscription</span>
            </div>
            <Card className="border-zinc-200/80 bg-white shadow-sm">
              <CardContent className="flex flex-col items-start gap-6 p-6 lg:flex-row lg:items-center lg:justify-between lg:p-8">
                <div className="flex items-center gap-5">
                  <SubscriptionBrandMark
                    name={subscription.name}
                    sourceUrl={subscription.source_url}
                    iconKey={subscription.icon_key}
                    iconUrl={subscription.icon_url}
                    size="lg"
                    dimmed={!subscription.active}
                  />
                  <div className="flex flex-col gap-1.5">
                    <div className="flex items-center gap-2">
                      <h1 className="text-[22px] font-medium leading-tight tracking-tight text-foreground">
                        {subscription.name}
                      </h1>
                      {!subscription.active && (
                        <span className="rounded-sm bg-zinc-100 px-1.5 py-px text-[10px] font-normal text-muted-foreground">
                          Paused
                        </span>
                      )}
                      {subscription.auto_post && subscription.active && (
                        <span className="rounded-sm border border-zinc-200/70 bg-white px-1.5 py-px text-[10px] font-normal text-muted-foreground">
                          Auto-post
                        </span>
                      )}
                    </div>
                    <p className="text-sm text-muted-foreground">
                      {cadenceLabel}
                      {account && (
                        <>
                          <span className="mx-1.5 text-muted-foreground/40">·</span>
                          <Link
                            to={`/accounts/${account.id}`}
                            className="underline-offset-2 hover:text-foreground hover:underline"
                          >
                            {account.name}
                          </Link>
                        </>
                      )}
                      {category && (
                        <>
                          <span className="mx-1.5 text-muted-foreground/40">·</span>
                          <span>{category.name}</span>
                        </>
                      )}
                    </p>
                  </div>
                </div>

                <div className="flex flex-col items-start gap-1 lg:items-end">
                  <p className="text-[44px] font-light leading-none tabular-nums tracking-tight text-foreground">
                    {symbol}
                    {subscription.amount.toLocaleString()}
                  </p>
                  <p className="text-[11px] uppercase tracking-[0.18em] text-muted-foreground/70">
                    {subscription.currency} per {subscription.frequency.replace(/ly$/, '')}
                  </p>
                </div>
              </CardContent>
            </Card>
          </Card>

          {/* ───────── Overdue / drift banners ───────── */}
          {isOverdue && subscription.active && (
            <Alert className="border-rose-200 bg-rose-50/70 text-rose-900">
              <AlertTitle className="flex items-center gap-2 text-sm">
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-rose-500" />
                {Math.abs(days)} {Math.abs(days) === 1 ? 'day' : 'days'} overdue
              </AlertTitle>
              <AlertDescription className="text-xs text-rose-800/80">
                Next charge was due {formatAbsoluteDate(subscription.next_due_date)}. Run auto-post
                or edit the billing anchor to bring this current.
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

          {/* ───────── KPI rail ───────── */}
          <section
            aria-label="Subscription KPIs"
            className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4"
          >
            <KpiTile
              index={0}
              label="Per charge"
              value={`${symbol}${subscription.amount.toLocaleString()}`}
              meta={`${cadenceLabel} cadence`}
            />
            <KpiTile
              index={1}
              label="Monthly equivalent"
              value={formatMoney(monthly, subscription.currency)}
              meta={
                subscription.frequency === 'monthly'
                  ? 'Same as per-charge'
                  : `${formatMoney(yearly, subscription.currency)} per year`
              }
            />
            <KpiTile
              index={2}
              label="Next charge"
              value={isOverdue ? `${Math.abs(days)}d` : days === 0 ? 'Today' : `${days}d`}
              meta={`${formatAbsoluteDate(subscription.next_due_date)} · ${formatRelativeDate(subscription.next_due_date)}`}
              emphasize={isOverdue ? 'negative' : isDueSoon ? 'warning' : null}
            />
            <KpiTile
              index={3}
              label="Paid year-to-date"
              value={
                statsLoading
                  ? '—'
                  : formatMoney(stats?.paidYearToDate ?? 0, subscription.currency, 0)
              }
              meta={
                stats && stats.charges.length > 0
                  ? `${stats.charges.length} matched ${stats.charges.length === 1 ? 'charge' : 'charges'} in ledger`
                  : 'No matched charges yet'
              }
            />
          </section>

          <Separator className="bg-zinc-200/70" decorative />

          {/* ───────── Two-column grid: ledger panel + charge history ───────── */}
          <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
            {/* ── Ledger panel ── */}
            <Card className="border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none">
              <div className="flex h-[29px] w-full items-center px-1">
                <span className="text-xs font-normal text-muted-foreground">Ledger linkage</span>
              </div>
              <Card className="border-zinc-200/80 bg-white shadow-sm">
                <CardContent className="flex flex-col gap-0 p-0">
                  <DetailRow
                    label="Charged to"
                    value={
                      account ? (
                        <Link
                          to={`/accounts/${account.id}`}
                          className="group flex items-center gap-1 text-foreground hover:underline"
                        >
                          {account.name}
                          <ChevronRight className="size-3 text-muted-foreground transition-transform group-hover:translate-x-0.5" />
                        </Link>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )
                    }
                    sub={account ? `${account.currency_code} · ${account.type}` : undefined}
                  />
                  <DetailRow
                    label="Category"
                    value={
                      category ? (
                        <span className="text-foreground">
                          {category.full_path ?? category.name}
                        </span>
                      ) : (
                        <span className="text-muted-foreground/70">Uncategorized</span>
                      )
                    }
                  />
                  <DetailRow
                    label="Auto-post"
                    value={
                      subscription.auto_post ? (
                        <span className="inline-flex items-center gap-1.5 text-foreground">
                          <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Enabled
                        </span>
                      ) : (
                        <span className="text-muted-foreground">Manual</span>
                      )
                    }
                    sub={
                      subscription.auto_post
                        ? 'A transaction is created on each due date.'
                        : 'You add charges manually.'
                    }
                  />
                  <DetailRow
                    label="Status"
                    value={
                      subscription.active ? (
                        <span className="text-foreground">Active</span>
                      ) : (
                        <span className="text-muted-foreground">Paused</span>
                      )
                    }
                  />
                  <DetailRow
                    label="Annualized"
                    value={
                      <span className="tabular-nums text-foreground">
                        {formatMoney(yearly, subscription.currency)}
                      </span>
                    }
                    sub={`${formatMoney(monthly, subscription.currency)} per month equivalent`}
                  />
                  {stats && stats.charges.length > 0 && (
                    <DetailRow
                      label="Lifetime paid"
                      value={
                        <span className="tabular-nums text-foreground">
                          {formatMoney(stats.paidLifetime, subscription.currency, 0)}
                        </span>
                      }
                      sub={`Across ${stats.charges.length} matched ${stats.charges.length === 1 ? 'charge' : 'charges'}`}
                      isLast
                    />
                  )}
                </CardContent>
              </Card>
            </Card>

            {/* ── Charge history ── */}
            <Card className="border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none">
              <div className="flex h-[29px] w-full items-center justify-between px-1">
                <span className="text-xs font-normal text-muted-foreground">Charge history</span>
                {stats && stats.charges.length > 0 && (
                  <span className="text-[11px] tabular-nums text-muted-foreground">
                    {stats.charges.length} {stats.charges.length === 1 ? 'charge' : 'charges'}
                  </span>
                )}
              </div>
              <Card className="border-zinc-200/80 bg-white shadow-sm">
                <CardContent className="flex flex-col gap-3 p-5 lg:p-6">
                  <ChargeHistory
                    stats={stats}
                    isLoading={statsLoading}
                    subscription={subscription}
                  />
                  <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground/70">
                    Matched on description, charging account, and currency. Charges added before
                    auto-post was enabled may not appear here.
                  </p>
                </CardContent>
              </Card>
            </Card>
          </div>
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

/* ────────────────────────── small subcomponents ────────────────────────── */

function DetailRow({
  label,
  value,
  sub,
  isLast = false,
}: {
  label: string
  value: React.ReactNode
  sub?: string
  isLast?: boolean
}) {
  return (
    <div
      className={cn(
        'flex items-start justify-between gap-4 px-5 py-3.5 lg:px-6',
        !isLast && 'border-b border-zinc-200/60'
      )}
    >
      <div className="flex flex-col">
        <span className="text-xs font-normal text-muted-foreground">{label}</span>
        {sub && <span className="mt-0.5 text-[11px] text-muted-foreground/70">{sub}</span>}
      </div>
      <div className="text-right text-[13px]">{value}</div>
    </div>
  )
}

function ChargeHistory({
  stats,
  isLoading,
  subscription,
}: {
  stats: SubscriptionChargeStats | null
  isLoading: boolean
  subscription: SubscriptionResponse
}) {
  if (isLoading) {
    return (
      <div className="flex flex-col gap-1">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="flex items-center gap-4 border-b border-zinc-100 px-2 py-3">
            <Skeleton className="h-8 w-20 bg-zinc-100" />
            <Skeleton className="h-4 flex-1 bg-zinc-100" />
            <Skeleton className="h-4 w-20 bg-zinc-100" />
          </div>
        ))}
      </div>
    )
  }

  if (!stats || stats.charges.length === 0) {
    return (
      <div className="flex flex-col items-center gap-4 py-12 text-center">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-zinc-50 ring-1 ring-zinc-200/70">
          <Zap className="size-4 text-muted-foreground" aria-hidden />
        </div>
        <div className="flex flex-col gap-1">
          <p className="text-sm font-medium text-foreground">No matched charges yet</p>
          <p className="max-w-sm text-xs text-muted-foreground">
            {subscription.auto_post
              ? `When auto-post runs on ${formatAbsoluteDate(subscription.next_due_date)}, the resulting transaction will appear here.`
              : `Enable auto-post to automatically link charges, or add a transaction with the description "${subscription.name}" to match it.`}
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="flex flex-col">
      {stats.charges.map((charge) => (
        <ChargeRow
          key={charge.transaction.id}
          charge={charge}
          expected={subscription.amount}
          currency={subscription.currency}
        />
      ))}
    </div>
  )
}
