import { BudgetPaceTickStrip } from '@/components/budgeting/MonthlyPaceCard'
import { StatementTimeline } from '@/components/timeline/StatementTimeline'
import { TransactionCard } from '@/components/transactions/TransactionCard'
import { useTransactionsList } from '@/components/transactions/api'
import type { TransactionResponse } from '@/components/transactions/types'
import { Skeleton } from '@/components/ui/skeleton'
import { type DreamRunSummary, useDreamRuns } from '@/hooks/useCuratedMemory'
import { cn, formatCurrency } from '@/lib/utils'
import { type BudgetPlanResponse, useBudgetPlan } from '@/shared/api/budgetPlan'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import { useListCategoriesCategoriesGet } from '@/shared/api/generated/endpoints/categories/categories'
import type { AccountResponse, CategoryResponse } from '@/shared/api/generated/model'
import {
  type PaymentOccurrenceItem,
  type PaymentOccurrenceSourceType,
  usePaymentOccurrences,
} from '@/shared/api/paymentOccurrences'
import { Calendar02Icon, CreditCardIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactNode, useMemo, useState } from 'react'
import {
  ACTIVITY_TRANSACTION_COLLAPSE_LIMIT,
  type ActivityDateRange,
  type ActivityTimelineDay,
  buildActivityTimelineDays,
  getOverviewActivityRange,
} from './activityTimeline'

const MONEY_DECIMALS = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const

function clampRatio(value: number): number {
  if (!Number.isFinite(value)) return 0
  return Math.min(1, Math.max(0, value))
}

function getBudgetPaceLabel(plan: BudgetPlanResponse): string {
  const pace = plan.pace
  if (pace.status === 'reserve') {
    return `${formatCurrency(pace.reserve_amount, plan.currency, MONEY_DECIMALS)} reserve`
  }
  if (pace.status === 'deficit') {
    return `${formatCurrency(pace.deficit_amount, plan.currency, MONEY_DECIMALS)} deficit`
  }
  if (pace.status === 'past') return 'Period complete'
  if (pace.status === 'future') return 'Planned month'
  if (pace.status === 'no_budget') return 'No budget set'
  return 'On pace'
}

function shortId(id: string): string {
  if (!id) return 'Unassigned'
  if (id.length <= 12) return id
  return `${id.slice(0, 6)}…${id.slice(-4)}`
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function extractAccounts(data: unknown): AccountResponse[] {
  if (Array.isArray(data)) return data as AccountResponse[]
  if (!isRecord(data)) return []
  if (Array.isArray(data.data)) return data.data as AccountResponse[]
  if (Array.isArray(data.items)) return data.items as AccountResponse[]
  return []
}

function extractCategories(data: unknown): CategoryResponse[] {
  if (Array.isArray(data)) return data as CategoryResponse[]
  if (!isRecord(data)) return []
  if (Array.isArray(data.items)) return data.items as CategoryResponse[]
  if (Array.isArray(data.data)) return data.data as CategoryResponse[]
  return []
}

function buildNameMap<T extends { id: string }>(
  items: T[],
  getLabel: (item: T) => string
): Map<string, string> {
  return new Map(items.map((item) => [item.id, getLabel(item)]))
}

function sectionCount(day: ActivityTimelineDay): number {
  return (
    day.transactions.length +
    day.installmentPayments.length +
    day.subscriptionPayments.length +
    day.dreamRuns.length
  )
}

function ActivityBudgetPace({
  plan,
  isLoading,
  isError,
}: {
  plan: BudgetPlanResponse | null
  isLoading: boolean
  isError: boolean
}) {
  if (isLoading && !plan) {
    return (
      <div className="rounded-lg border border-zinc-100 bg-zinc-50/70 p-3">
        <Skeleton className="h-3 w-full bg-zinc-100" />
        <div className="mt-3 flex justify-between gap-4">
          <Skeleton className="h-4 w-28 bg-zinc-100" />
          <Skeleton className="h-4 w-24 bg-zinc-100" />
        </div>
      </div>
    )
  }

  if (!plan) {
    return (
      <div className="rounded-lg border border-dashed border-zinc-200 bg-zinc-50/60 p-3 text-[12px] text-zinc-500">
        {isError ? 'Budget pace unavailable.' : 'No budget plan for this month.'}
      </div>
    )
  }

  const actualPct = clampRatio(plan.pace.actual_pct / 100)
  const expectedPct = clampRatio(plan.pace.expected_pct / 100)
  const remainingTone = plan.remaining < 0 ? 'text-rose-600' : 'text-zinc-500'

  return (
    <div className="rounded-lg border border-zinc-100 bg-zinc-50/60 p-3">
      <BudgetPaceTickStrip
        ratio={actualPct}
        paceMarkerRatio={expectedPct}
        criticalRisk={plan.pace.historical_risk_band === 'critical'}
      />
      <div className="mt-3 grid gap-x-5 gap-y-1 text-[12px] leading-snug sm:grid-cols-[minmax(0,1fr)_auto]">
        <span className="font-medium tabular-nums text-zinc-900">
          {Math.round(plan.pace.actual_pct)}% used
        </span>
        <span className={cn('tabular-nums sm:text-right', remainingTone)}>
          {formatCurrency(plan.remaining, plan.currency, MONEY_DECIMALS)} remaining
        </span>
        <span className="tabular-nums text-zinc-500">{getBudgetPaceLabel(plan)}</span>
        <span className="tabular-nums text-zinc-500 sm:text-right">
          {formatCurrency(plan.period_daily_budget_amount, plan.currency, MONEY_DECIMALS)} daily
          pace
        </span>
      </div>
    </div>
  )
}

function DayPaceSummary({
  day,
  plan,
}: {
  day: ActivityTimelineDay
  plan: BudgetPlanResponse | null
}) {
  const inBudgetPeriod =
    plan != null && day.date >= plan.period_start && day.date <= plan.period_end
  const dailyBudget = inBudgetPeriod ? plan.period_daily_budget_amount : null
  const currency = plan?.currency ?? day.dailySpendCurrency

  return (
    <div className="flex shrink-0 items-center gap-3 text-[12px] tabular-nums text-zinc-500">
      <span>{formatCurrency(day.dailySpend, currency, MONEY_DECIMALS)} spent</span>
      {dailyBudget != null ? (
        <span className="hidden text-zinc-400 sm:inline">
          {formatCurrency(dailyBudget, currency, MONEY_DECIMALS)} pace
        </span>
      ) : null}
    </div>
  )
}

function ActivitySection({
  title,
  count,
  children,
}: {
  title: string
  count: number
  children: ReactNode
}) {
  if (count === 0) return null

  return (
    <div className="border-t border-zinc-100 first:border-t-0">
      <div className="flex h-8 items-center justify-between gap-3">
        <span className="text-[12px] font-medium text-zinc-500">{title}</span>
        <span className="text-[11px] tabular-nums text-zinc-400">{count}</span>
      </div>
      <div className="flex flex-col divide-y divide-zinc-100">{children}</div>
    </div>
  )
}

function PaymentMark({ sourceType }: { sourceType: PaymentOccurrenceSourceType }) {
  const icon = sourceType === 'installment' ? CreditCardIcon : Calendar02Icon
  return (
    <span className="flex size-6 shrink-0 items-center justify-center" aria-hidden>
      <HugeiconsIcon icon={icon} size={14} strokeWidth={1.55} className="text-zinc-400" />
    </span>
  )
}

function StatusPill({ status }: { status: PaymentOccurrenceItem['status'] }) {
  return (
    <span
      className={cn(
        'rounded-full border px-1.5 py-0.5 text-[10px] font-medium capitalize leading-none',
        status === 'overdue' && 'border-rose-200 bg-rose-50 text-rose-700',
        status === 'due' && 'border-zinc-200 bg-zinc-50 text-zinc-600',
        status === 'posted' && 'border-emerald-200 bg-emerald-50 text-emerald-700'
      )}
    >
      {status}
    </span>
  )
}

function PaymentOccurrenceRow({
  payment,
  accountLabel,
  categoryLabel,
}: {
  payment: PaymentOccurrenceItem
  accountLabel: string
  categoryLabel: string | null
}) {
  const sourceLabel = payment.source_type === 'installment' ? 'Installment' : 'Subscription'
  const sequence =
    payment.payment_number != null && payment.installments_total != null
      ? `${payment.payment_number}/${payment.installments_total}`
      : null

  return (
    <div className="flex items-center gap-3 py-3.5">
      <PaymentMark sourceType={payment.source_type} />
      <div className="min-w-0 flex-1">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          <span className="truncate text-[13px] font-normal leading-snug text-zinc-900">
            {payment.name || sourceLabel}
          </span>
          <StatusPill status={payment.status} />
          {sequence ? (
            <span className="text-[11px] tabular-nums text-zinc-400">{sequence}</span>
          ) : null}
        </div>
        <div className="mt-1 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-[11px] leading-snug text-zinc-400">
          <span className="truncate">{accountLabel}</span>
          {categoryLabel ? <span className="truncate">{categoryLabel}</span> : null}
          {payment.tags.map((tag) => (
            <span
              key={`${payment.source_id}-${payment.occurrence_date}-${tag}`}
              className="truncate"
            >
              #{tag}
            </span>
          ))}
        </div>
      </div>
      <div className="shrink-0 text-right text-[14px] font-normal tracking-tight tabular-nums text-zinc-900">
        {'\u2212'}
        {formatCurrency(payment.amount, payment.currency, MONEY_DECIMALS)}
      </div>
    </div>
  )
}

function DreamRunRow({ run }: { run: DreamRunSummary }) {
  const opsApplied = run.ops_applied ?? 0
  const opsProposed = run.ops_proposed ?? 0
  const phase = run.current_phase ? ` · ${run.current_phase}` : ''

  return (
    <div className="flex items-center gap-3 py-3.5">
      <span className="flex size-6 shrink-0 items-center justify-center" aria-hidden>
        <span className="size-1.5 rounded-full bg-zinc-300" />
      </span>
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13px] font-normal leading-snug text-zinc-900">
          Dream profile
        </div>
        <div className="mt-1 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-[11px] leading-snug text-zinc-400">
          <span className="truncate">{run.status + phase}</span>
          <span className="tabular-nums">
            ops {opsApplied}/{opsProposed}
          </span>
          <span className="truncate">{run.trigger}</span>
        </div>
      </div>
    </div>
  )
}

function ActivityDayContent({
  day,
  expanded,
  onToggleExpanded,
  accountNames,
  categoryNames,
}: {
  day: ActivityTimelineDay
  expanded: boolean
  onToggleExpanded: (date: string) => void
  accountNames: Map<string, string>
  categoryNames: Map<string, string>
}) {
  const visibleTransactions = expanded
    ? day.transactions
    : day.transactions.slice(0, ACTIVITY_TRANSACTION_COLLAPSE_LIMIT)
  const hiddenTransactionCount = day.transactions.length - visibleTransactions.length

  return (
    <div className="flex flex-col">
      <ActivitySection title="Transactions" count={day.transactions.length}>
        {visibleTransactions.map((transaction) => (
          <TransactionCard key={transaction.id} transaction={transaction} />
        ))}
        {hiddenTransactionCount > 0 ? (
          <button
            type="button"
            className="py-3 text-left text-[12px] font-medium text-zinc-500 transition-colors hover:text-zinc-900"
            onClick={() => onToggleExpanded(day.date)}
          >
            Show {hiddenTransactionCount} more transactions
          </button>
        ) : day.transactions.length > ACTIVITY_TRANSACTION_COLLAPSE_LIMIT ? (
          <button
            type="button"
            className="py-3 text-left text-[12px] font-medium text-zinc-500 transition-colors hover:text-zinc-900"
            onClick={() => onToggleExpanded(day.date)}
          >
            Collapse transactions
          </button>
        ) : null}
      </ActivitySection>

      <ActivitySection title="Installment payments" count={day.installmentPayments.length}>
        {day.installmentPayments.map((payment) => (
          <PaymentOccurrenceRow
            key={`${payment.source_type}-${payment.source_id}-${payment.occurrence_date}-${payment.payment_number ?? 'single'}`}
            payment={payment}
            accountLabel={accountNames.get(payment.account_id) ?? shortId(payment.account_id)}
            categoryLabel={
              payment.category_id
                ? (categoryNames.get(payment.category_id) ?? shortId(payment.category_id))
                : null
            }
          />
        ))}
      </ActivitySection>

      <ActivitySection title="Subscriptions" count={day.subscriptionPayments.length}>
        {day.subscriptionPayments.map((payment) => (
          <PaymentOccurrenceRow
            key={`${payment.source_type}-${payment.source_id}-${payment.occurrence_date}`}
            payment={payment}
            accountLabel={accountNames.get(payment.account_id) ?? shortId(payment.account_id)}
            categoryLabel={
              payment.category_id
                ? (categoryNames.get(payment.category_id) ?? shortId(payment.category_id))
                : null
            }
          />
        ))}
      </ActivitySection>

      <ActivitySection title="Dream profile" count={day.dreamRuns.length}>
        {day.dreamRuns.map((run) => (
          <DreamRunRow key={run.id} run={run} />
        ))}
      </ActivitySection>
    </div>
  )
}

function useActivityTimelineSources(range: ActivityDateRange) {
  const transactionsQuery = useTransactionsList({
    page: 1,
    limit: 500,
    startDate: range.startDate,
    endDate: range.endDate,
  })
  const paymentsQuery = usePaymentOccurrences({
    startDate: range.startDate,
    endDate: range.endDate,
    asOf: range.asOfDate,
  })
  const budgetQuery = useBudgetPlan(range.budgetMonth)
  const dreamRunsQuery = useDreamRuns({ limit: 8 })
  const accountsQuery = useListAccountsAccountsGet()
  const categoriesQuery = useListCategoriesCategoriesGet()

  const accounts = useMemo(() => extractAccounts(accountsQuery.data), [accountsQuery.data])
  const categories = useMemo(() => extractCategories(categoriesQuery.data), [categoriesQuery.data])
  const accountNames = useMemo(() => buildNameMap(accounts, (account) => account.name), [accounts])
  const categoryNames = useMemo(
    () => buildNameMap(categories, (category) => category.full_path || category.name),
    [categories]
  )

  const transactions = transactionsQuery.isError
    ? []
    : ((transactionsQuery.data?.transactions ?? []) as TransactionResponse[])
  const payments = paymentsQuery.isError ? [] : (paymentsQuery.data?.items ?? [])
  const dreamRuns = dreamRunsQuery.isError ? [] : (dreamRunsQuery.data?.runs ?? [])
  const plan = budgetQuery.isError ? null : (budgetQuery.data ?? null)

  const timelineDays = useMemo(
    () =>
      buildActivityTimelineDays({
        transactions,
        payments,
        dreamRuns,
        startDate: range.startDate,
        endDate: range.endDate,
        fallbackCurrency: plan?.currency ?? 'HKD',
      }),
    [dreamRuns, payments, plan?.currency, range.endDate, range.startDate, transactions]
  )

  const sourceErrors = [
    transactionsQuery.isError ? 'transactions' : null,
    paymentsQuery.isError ? 'payments' : null,
    dreamRunsQuery.isError ? 'dream profile' : null,
  ].filter(Boolean)
  const isInitialLoading =
    timelineDays.length === 0 &&
    (transactionsQuery.isPending || paymentsQuery.isPending || dreamRunsQuery.isPending)

  return {
    accountNames,
    categoryNames,
    timelineDays,
    sourceErrors,
    isInitialLoading,
    plan,
    isBudgetLoading: budgetQuery.isPending,
    isBudgetError: budgetQuery.isError,
  }
}

export function ActivityTimelineCard({ className }: { className?: string }) {
  const [expandedDates, setExpandedDates] = useState<Set<string>>(() => new Set())
  const range = useMemo(() => getOverviewActivityRange(), [])
  const {
    accountNames,
    categoryNames,
    timelineDays,
    sourceErrors,
    isInitialLoading,
    plan,
    isBudgetLoading,
    isBudgetError,
  } = useActivityTimelineSources(range)

  const toggleExpanded = (date: string) => {
    setExpandedDates((current) => {
      const next = new Set(current)
      if (next.has(date)) {
        next.delete(date)
      } else {
        next.add(date)
      }
      return next
    })
  }

  return (
    <section
      className={cn(
        'rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]',
        className
      )}
      aria-label="Activity timeline"
    >
      <div className="flex h-[29px] w-full shrink-0 items-center justify-between gap-3 px-1 pr-2">
        <span className="text-xs font-normal text-muted-foreground">Activity</span>
        <span className="text-[11px] tabular-nums text-zinc-400">
          {range.startDate} – {range.endDate}
        </span>
      </div>

      <div className="min-w-0 overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)] ring-1 ring-black/[0.02]">
        <div className="flex flex-col gap-5 p-5">
          <ActivityBudgetPace plan={plan} isLoading={isBudgetLoading} isError={isBudgetError} />

          {sourceErrors.length > 0 ? (
            <div className="rounded-lg border border-zinc-100 bg-zinc-50/70 px-3 py-2 text-[12px] text-zinc-500">
              Showing partial activity. Unavailable: {sourceErrors.join(', ')}.
            </div>
          ) : null}

          {isInitialLoading ? (
            <div className="space-y-3 py-3">
              <Skeleton className="h-12 w-full bg-zinc-100" />
              <Skeleton className="h-20 w-full bg-zinc-100" />
              <Skeleton className="h-16 w-full bg-zinc-100" />
            </div>
          ) : timelineDays.length === 0 ? (
            <div className="flex h-40 items-center justify-center rounded-lg border border-dashed border-zinc-200 bg-zinc-50/50 text-sm text-muted-foreground">
              No activity in this window.
            </div>
          ) : (
            <StatementTimeline
              days={timelineDays.map((day) => ({
                key: day.date,
                dateLabel: day.dateLabel,
                weekday: day.weekday,
                isToday: day.isToday,
                count: sectionCount(day),
                summary: <DayPaceSummary day={day} plan={plan} />,
                children: (
                  <ActivityDayContent
                    day={day}
                    expanded={expandedDates.has(day.date)}
                    onToggleExpanded={toggleExpanded}
                    accountNames={accountNames}
                    categoryNames={categoryNames}
                  />
                ),
              }))}
            />
          )}
        </div>
      </div>
    </section>
  )
}
