import { useQuantDeepscan, useTransactionSummary } from '@/components/transactions/api'
import { cn, formatCurrency } from '@/lib/utils'
import { useBudgetComparisonBudgetsComparisonGet } from '@/shared/api/generated/endpoints/budgets/budgets'
import {
  ArrowDownIcon,
  ArrowUpIcon,
  CalendarIcon,
  Crosshair2Icon,
  TokensIcon,
} from '@radix-ui/react-icons'
import { PlaneTakeoff, Receipt, Wallet } from 'lucide-react'
import { useMemo } from 'react'

/** Matches greeting `<h1>` on ChatPage — serif for narrative only. */
const SUMMARY_SERIF_STYLE = {
  fontFamily: 'Georgia, "Times New Roman", serif',
} as const

function ProseSpan({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <span className={className} style={SUMMARY_SERIF_STYLE}>
      {children}
    </span>
  )
}

type ChatPageSummaryInputs = {
  todaySpent: number | null
  currentMtdExpense: number | null
  priorMtdExpense: number | null
  budgetUtilizationPct: number | null
  budgetRemaining: number | null
  budgetTotal: number | null
  runwayMonths: number | null
  netWorth: number | null
  liabilities: number | null
  currency: string
}

function getLocalIsoDate(date = new Date()): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function getLocalMonthValue(date = new Date()): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  return `${year}-${month}`
}

function isFiniteNumber(value: number | null | undefined): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

function formatMoney(amount: number, currency: string): string {
  return formatCurrency(amount, currency, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
}

function formatMonths(months: number): string {
  const rounded = months.toFixed(1)
  return `${rounded} ${Math.abs(months - 1) < 0.05 ? 'month' : 'months'}`
}

function formatPct(pct: number): string {
  return `${Math.abs(pct).toFixed(1)}%`
}

type MtdComparison =
  | { kind: 'trend'; direction: 'up' | 'down'; pct: number }
  | { kind: 'flat' }
  | null

function getMtdComparison(
  currentMtdExpense: number | null,
  priorMtdExpense: number | null
): MtdComparison {
  if (!isFiniteNumber(currentMtdExpense) || !isFiniteNumber(priorMtdExpense)) {
    return null
  }
  if (Math.abs(priorMtdExpense) < 1e-9) {
    return null
  }

  const pct = ((currentMtdExpense - priorMtdExpense) / Math.abs(priorMtdExpense)) * 100
  if (Math.abs(pct) < 0.05) {
    return { kind: 'flat' }
  }

  return {
    kind: 'trend',
    direction: pct >= 0 ? 'up' : 'down',
    pct,
  }
}

/** Donut ring matching `utilization` 0–100%+; over 100% fills ring in semantic rose. */
function BudgetUtilRing({ utilizationPct }: { utilizationPct: number }) {
  const size = 14
  const stroke = 2
  const cx = size / 2
  const cy = size / 2
  const r = (size - stroke) / 2
  const circumference = 2 * Math.PI * r
  const safe = Number.isFinite(utilizationPct) ? utilizationPct : 0
  const overBudget = safe > 100
  const arcLength = overBudget ? circumference : (Math.min(Math.max(safe, 0), 100) / 100) * circumference

  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      className="shrink-0 text-zinc-200"
      aria-hidden
    >
      <circle
        cx={cx}
        cy={cy}
        r={r}
        fill="none"
        className="stroke-current"
        strokeWidth={stroke}
      />
      <circle
        cx={cx}
        cy={cy}
        r={r}
        fill="none"
        strokeWidth={stroke}
        strokeLinecap="round"
        className={overBudget ? 'stroke-rose-600' : 'stroke-zinc-600'}
        strokeDasharray={`${arcLength} ${circumference}`}
        transform={`rotate(-90 ${cx} ${cy})`}
      />
    </svg>
  )
}

function MetricSpan({
  icon: Icon,
  leading,
  children,
  className,
  iconClassName,
}: {
  icon?: React.ElementType
  leading?: React.ReactNode
  children: React.ReactNode
  className?: string
  /** When set, icon follows trend semantics (e.g. emerald/rose); otherwise zinc. */
  iconClassName?: string
}) {
  const prefix =
    leading != null ? (
      <span className="mr-1 inline-flex shrink-0 items-center">{leading}</span>
    ) : Icon != null ? (
      <Icon className={cn('mr-1 size-3.5 shrink-0', iconClassName ?? 'text-zinc-400')} />
    ) : null

  return (
    <span
      className={cn(
        'inline-flex items-center align-middle px-[3px] font-sans text-[14px] font-medium leading-[1.8] tabular-nums text-zinc-900',
        className
      )}
    >
      {prefix}
      {children}
    </span>
  )
}

export function buildChatPageSummary({
  todaySpent,
  currentMtdExpense,
  priorMtdExpense,
  budgetUtilizationPct,
  budgetRemaining,
  budgetTotal,
  runwayMonths,
  netWorth,
  liabilities,
  currency,
}: ChatPageSummaryInputs): React.ReactNode | null {
  if (
    !isFiniteNumber(todaySpent) ||
    !isFiniteNumber(currentMtdExpense) ||
    !isFiniteNumber(runwayMonths) ||
    !isFiniteNumber(netWorth) ||
    !isFiniteNumber(liabilities)
  ) {
    return null
  }

  const comparison = getMtdComparison(currentMtdExpense, priorMtdExpense)

  const mtdSentenceParts: React.ReactNode[] = [
    <ProseSpan key="mtd-1">Month to date, spending stands at </ProseSpan>,
    <MetricSpan key="mtd-val" icon={CalendarIcon}>
      {formatMoney(currentMtdExpense, currency)}
    </MetricSpan>,
  ]

  if (comparison?.kind === 'trend') {
    const trendIsUp = comparison.direction === 'up'
    const trendColor = trendIsUp ? 'text-rose-600' : 'text-emerald-600'
    mtdSentenceParts.push(
      <ProseSpan key="mtd-2">, </ProseSpan>,
      <MetricSpan
        key="mtd-trend"
        icon={trendIsUp ? ArrowUpIcon : ArrowDownIcon}
        className={trendColor}
        iconClassName={trendColor}
      >
        {formatPct(comparison.pct)}
      </MetricSpan>,
      <ProseSpan key="mtd-3"> versus the same point last month</ProseSpan>
    )
  } else if (comparison?.kind === 'flat') {
    mtdSentenceParts.push(
      <ProseSpan key="mtd-flat">, flat versus the same point last month</ProseSpan>
    )
  }

  const hasBudgetClause =
    isFiniteNumber(budgetUtilizationPct) &&
    isFiniteNumber(budgetRemaining) &&
    isFiniteNumber(budgetTotal) &&
    budgetTotal > 0

  if (hasBudgetClause) {
    mtdSentenceParts.push(
      <ProseSpan key="budget-1">, with </ProseSpan>,
      <MetricSpan key="budget-pct" leading={<BudgetUtilRing utilizationPct={budgetUtilizationPct} />}>
        {budgetUtilizationPct.toFixed(1)}%
      </MetricSpan>,
      <ProseSpan key="budget-2"> of this month's budget used and </ProseSpan>,
      <MetricSpan key="budget-rem" icon={Crosshair2Icon}>
        {formatMoney(Math.abs(budgetRemaining), currency)}
      </MetricSpan>,
      <ProseSpan key="budget-3">
        {budgetRemaining >= 0 ? ' remaining.' : ' over budget.'}
      </ProseSpan>
    )
  } else {
    mtdSentenceParts.push(<ProseSpan key="mtd-end">.</ProseSpan>)
  }

  return (
    <>
      <ProseSpan>Today you've spent </ProseSpan>
      <MetricSpan icon={Wallet}>{formatMoney(todaySpent, currency)}</MetricSpan>
      <ProseSpan>. </ProseSpan>
      {mtdSentenceParts}
      <ProseSpan>Runway stands at </ProseSpan>
      <MetricSpan icon={PlaneTakeoff}>{formatMonths(runwayMonths)}</MetricSpan>
      <ProseSpan>; net worth is </ProseSpan>
      <MetricSpan icon={TokensIcon}>{formatMoney(netWorth, currency)}</MetricSpan>
      <ProseSpan>, and liabilities are </ProseSpan>
      <MetricSpan icon={Receipt}>{formatMoney(liabilities, currency)}</MetricSpan>
      <ProseSpan>.</ProseSpan>
    </>
  )
}

export function ChatPageSummary() {
  const today = getLocalIsoDate()
  const budgetMonth = getLocalMonthValue()

  const { data: quantReport } = useQuantDeepscan()
  const { data: todaySummary } = useTransactionSummary({
    startDate: today,
    endDate: today,
  })
  const { data: tagBudgetComparison } = useBudgetComparisonBudgetsComparisonGet({
    period_type: 'month',
    period_value: budgetMonth,
    scope_family: 'tag',
  })

  const content = useMemo(() => {
    const netWorth = quantReport?.metrics?.net_worth
    const expenseMtdMonth = quantReport?.metrics?.expense_mtd_month
    const runway = quantReport?.metrics?.survival_runway
    const currency =
      todaySummary?.currency ??
      netWorth?.base_currency ??
      tagBudgetComparison?.items.find((item) => item.scope_type === 'tag')?.currency ??
      'HKD'

    return buildChatPageSummary({
      todaySpent: todaySummary?.expense ?? null,
      currentMtdExpense: expenseMtdMonth?.current_mtd_expense ?? null,
      priorMtdExpense: expenseMtdMonth?.prior_mtd_expense ?? null,
      budgetUtilizationPct: tagBudgetComparison?.total_utilization_pct ?? null,
      budgetRemaining: tagBudgetComparison?.total_remaining ?? null,
      budgetTotal: tagBudgetComparison?.total_budget ?? null,
      runwayMonths: runway?.months ?? null,
      netWorth: netWorth?.net_worth ?? null,
      liabilities: netWorth?.total_liabilities ?? null,
      currency,
    })
  }, [quantReport, tagBudgetComparison, todaySummary])

  if (!content) return null

  return (
    <p className="mb-8 -mt-[14px] max-w-[54rem] align-middle text-left text-[14px] leading-[1.8] text-zinc-500">
      {content}
    </p>
  )
}
