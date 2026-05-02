import {
  useQuantDeepscan,
  useTransactionCategoryBreakdown,
  useTransactionSummary,
} from '@/components/transactions/api'
import { resolveCategoryIcon } from '@/components/transactions/categoryResolve'
import { CATEGORY_ICON_DISPLAY, splitCategoryPath } from '@/components/transactions/categoryUi'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { cn, formatCurrency } from '@/lib/utils'
import { useBudgetComparisonBudgetsComparisonGet } from '@/shared/api/generated/endpoints/budgets/budgets'
import type { TransactionCategoryBreakdownItem } from '@/shared/api/generated/model/transactionCategoryBreakdownItem'
import {
  ArrowDownIcon,
  ArrowUpIcon,
  CalendarIcon,
  Crosshair2Icon,
  TokensIcon,
} from '@radix-ui/react-icons'
import { PlaneTakeoff, Receipt, Wallet } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'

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
  todayCategoryItems: TransactionCategoryBreakdownItem[] | null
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

type BudgetComparisonSummary = {
  items?: Array<{ scope_type?: string; currency?: string }>
  total_utilization_pct?: number
  total_remaining?: number
  total_budget?: number
}

function getLocalIsoDate(date = new Date()): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function formatLocalDateShort(iso: string): string {
  const d = new Date(`${iso}T12:00:00`)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString('en-HK', { day: 'numeric', month: 'short', year: 'numeric' })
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

const TODAY_CATEGORY_AVATAR_CAP = 8

function iconLabelFromCategoryPath(path: string): string {
  const sp = splitCategoryPath(path)
  if (!sp) return path.trim() || 'Category'
  return sp.child ?? sp.parent
}

function iconLabelFromBreakdownItem(item: TransactionCategoryBreakdownItem): string {
  const path = item.category_path
  if (path) {
    return iconLabelFromCategoryPath(path)
  }
  return item.category_name?.trim() || item.category || 'Category'
}

/** Overlapping category avatars — matches `SpendingSummaryCard` “Categories for this day”. */
function TodayCategoryAvatarStack({
  items,
  currency,
}: {
  items: TransactionCategoryBreakdownItem[]
  currency: string
}) {
  const slice = items.slice(0, TODAY_CATEGORY_AVATAR_CAP)
  if (slice.length === 0) return null

  return (
    <div
      className="inline-flex max-w-[160px] flex-row flex-nowrap items-center"
      aria-label="Categories for this day"
    >
      {slice.map((item, i) => {
        const label = iconLabelFromBreakdownItem(item)
        const Icon = resolveCategoryIcon({
          iconKey: item.category_icon_key,
          label,
        })
        return (
          <Avatar
            key={`${item.category_path ?? item.category}-${i}`}
            className={cn(
              'relative size-4 shrink-0 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.06),0_2px_8px_rgba(0,0,0,0.08)]',
              i > 0 && '-ml-1'
            )}
            style={{ zIndex: slice.length - i }}
            title={`${label} · ${formatMoney(item.amount, currency)}`}
          >
            <AvatarFallback className="rounded-full bg-zinc-100 text-zinc-500">
              <Icon {...CATEGORY_ICON_DISPLAY} size={9} aria-hidden className="block" />
            </AvatarFallback>
          </Avatar>
        )
      })}
    </div>
  )
}

/** Hover / tap (keyboard: Enter or Space) to see today’s category expense rows. */
function TodaySpentBreakdownAnchor({
  todaySpent,
  currency,
  todayCategoryItems,
}: {
  todaySpent: number
  currency: string
  todayCategoryItems: TransactionCategoryBreakdownItem[]
}) {
  const [open, setOpen] = useState(false)
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const clearCloseTimer = () => {
    if (closeTimerRef.current != null) {
      clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
  }

  const openPanel = () => {
    clearCloseTimer()
    setOpen(true)
  }

  /** `0` ms: close on next task so `PopoverContent` `pointerenter` can cancel when crossing the anchor↔panel gap. */
  const scheduleClose = () => {
    clearCloseTimer()
    closeTimerRef.current = setTimeout(() => setOpen(false), 0)
  }

  useEffect(() => {
    return () => {
      if (closeTimerRef.current != null) {
        clearTimeout(closeTimerRef.current)
      }
    }
  }, [])

  const rows = todayCategoryItems.filter((row) => row.amount > 1e-9)

  const metric = (
    <MetricSpan
      className="px-0"
      leading={<TodayCategoryAvatarStack items={todayCategoryItems} currency={currency} />}
    >
      {formatMoney(todaySpent, currency)}
    </MetricSpan>
  )

  if (rows.length === 0) {
    return metric
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverAnchor asChild>
        <button
          type="button"
          className={cn(
            'inline-flex cursor-pointer rounded-sm border-0 bg-transparent px-1 py-0',
            'font-inherit text-inherit transition-[background-color,color]',
            'text-zinc-600 hover:bg-zinc-200/30 hover:text-zinc-900',
            open && 'bg-zinc-200/30 text-zinc-900'
          )}
          onPointerEnter={openPanel}
          onPointerLeave={scheduleClose}
          onClick={() => setOpen((v) => !v)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') setOpen(false)
          }}
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-label="Today’s spending by category"
        >
          {metric}
        </button>
      </PopoverAnchor>
      <PopoverContent
        align="start"
        side="top"
        sideOffset={6}
        className={cn(
          'w-64 max-h-56 overflow-y-auto rounded-md bg-white p-0 text-zinc-900',
          'shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_24px_rgba(0,0,0,0.08)]',
          'data-[state=closed]:zoom-out-100 data-[state=open]:zoom-in-100',
          'data-[state=open]:duration-100 data-[state=closed]:duration-0'
        )}
        onPointerEnter={clearCloseTimer}
        onPointerLeave={scheduleClose}
      >
        <div className="flex flex-col px-3 py-2.5">
          <div className="flex flex-row items-baseline justify-between gap-3 pb-2 shadow-[inset_0_-1px_0_0_rgba(0,0,0,0.06)]">
            <span className="text-[11px] font-medium text-zinc-500">Today</span>
            <span className="text-[11px] tabular-nums text-zinc-500">
              {formatLocalDateShort(getLocalIsoDate())}
            </span>
          </div>
          <ul className="flex flex-col py-1.5">
            {rows.map((item, i) => {
              const label = iconLabelFromBreakdownItem(item)
              return (
                <li key={`${item.category_path ?? item.category}-${i}`}>
                  <div className="flex flex-row items-baseline justify-between gap-3 py-1 text-[12px]">
                    <span className="min-w-0 flex-1 pr-2 text-zinc-700">{label}</span>
                    <span className="shrink-0 tabular-nums text-zinc-600">
                      {formatMoney(item.amount, currency)}
                    </span>
                  </div>
                </li>
              )
            })}
          </ul>
          <div className="flex flex-row items-baseline justify-between gap-3 pt-2 text-[12px] font-medium text-zinc-900 shadow-[inset_0_1px_0_0_rgba(0,0,0,0.06)]">
            <span>Total</span>
            <span className="tabular-nums">{formatMoney(todaySpent, currency)}</span>
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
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
  const arcLength = overBudget
    ? circumference
    : (Math.min(Math.max(safe, 0), 100) / 100) * circumference

  return (
    // biome-ignore lint/a11y/noSvgWithoutTitle: decorative utilization ring; figure is in adjoining text
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      className="shrink-0 text-zinc-200"
      aria-hidden
    >
      <circle cx={cx} cy={cy} r={r} fill="none" className="stroke-current" strokeWidth={stroke} />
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
  icon?: React.ComponentType<{ className?: string }>
  leading?: React.ReactNode
  children: React.ReactNode
  className?: string
  /** When set, icon follows trend semantics (e.g. emerald/rose); otherwise zinc. */
  iconClassName?: string
}) {
  const prefix =
    leading != null ? (
      <span className="mr-1 inline-flex shrink-0 items-center self-center -translate-y-px">
        {leading}
      </span>
    ) : Icon != null ? (
      <Icon
        className={cn(
          'mr-1 size-3.5 shrink-0 self-center -translate-y-px',
          iconClassName ?? 'text-zinc-400'
        )}
      />
    ) : null

  return (
    <span
      className={cn(
        'inline-flex items-baseline align-baseline px-[3px] font-sans text-[14px] font-medium leading-none tabular-nums text-zinc-900',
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
  todayCategoryItems,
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
      <MetricSpan
        key="budget-pct"
        leading={<BudgetUtilRing utilizationPct={budgetUtilizationPct} />}
      >
        {budgetUtilizationPct.toFixed(1)}%
      </MetricSpan>,
      <ProseSpan key="budget-2"> of this month's budget used and </ProseSpan>,
      <MetricSpan key="budget-rem" icon={Crosshair2Icon}>
        {formatMoney(Math.abs(budgetRemaining), currency)}
      </MetricSpan>,
      <ProseSpan key="budget-3">{budgetRemaining >= 0 ? ' remaining.' : ' over budget.'}</ProseSpan>
    )
  } else {
    mtdSentenceParts.push(<ProseSpan key="mtd-end">.</ProseSpan>)
  }

  const hasTodayCategories =
    todayCategoryItems != null &&
    todayCategoryItems.length > 0 &&
    todayCategoryItems.some((row) => row.amount > 1e-9)

  return (
    <>
      <ProseSpan>Today you've spent </ProseSpan>
      {hasTodayCategories ? (
        <TodaySpentBreakdownAnchor
          todaySpent={todaySpent}
          currency={currency}
          todayCategoryItems={todayCategoryItems}
        />
      ) : (
        <MetricSpan icon={Wallet}>{formatMoney(todaySpent, currency)}</MetricSpan>
      )}
      <ProseSpan>. </ProseSpan>
      {mtdSentenceParts}
      <ProseSpan>Income-stable runway stands at </ProseSpan>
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

  const quantQuery = useQuantDeepscan()
  const { data: quantReport } = quantQuery
  const todaySummaryQuery = useTransactionSummary({
    startDate: today,
    endDate: today,
  })
  const { data: todaySummary } = todaySummaryQuery
  const todayCategoryQuery = useTransactionCategoryBreakdown({
    startDate: today,
    endDate: today,
  })
  const { data: todayCategoryBreakdown } = todayCategoryQuery
  const tagBudgetQuery = useBudgetComparisonBudgetsComparisonGet({
    period_type: 'month',
    period_value: budgetMonth,
    scope_family: 'tag',
  })
  const { data: tagBudgetComparison } = tagBudgetQuery

  const content = useMemo(() => {
    const netWorth = quantReport?.metrics?.net_worth
    const expenseMtdMonth = quantReport?.metrics?.expense_mtd_month
    const runway = quantReport?.metrics?.survival_runway
    const budgetComparisonEnvelope = tagBudgetComparison as
      | (BudgetComparisonSummary & {
          data?: BudgetComparisonSummary
          status?: number
        })
      | null
      | undefined
    const budgetComparison =
      budgetComparisonEnvelope?.status === 200
        ? budgetComparisonEnvelope.data
        : budgetComparisonEnvelope?.data ?? budgetComparisonEnvelope
    const todaySummaryCurrency = (todaySummary as { currency?: string } | null | undefined)?.currency
    const currency =
      todaySummaryCurrency ??
      netWorth?.base_currency ??
      budgetComparison?.items?.find((item) => item.scope_type === 'tag')?.currency ??
      'HKD'

    return buildChatPageSummary({
      todaySpent: todaySummary?.expense ?? null,
      todayCategoryItems: todayCategoryBreakdown?.items ?? null,
      currentMtdExpense: expenseMtdMonth?.current_mtd_expense ?? null,
      priorMtdExpense: expenseMtdMonth?.prior_mtd_expense ?? null,
      budgetUtilizationPct: budgetComparison?.total_utilization_pct ?? null,
      budgetRemaining: budgetComparison?.total_remaining ?? null,
      budgetTotal: budgetComparison?.total_budget ?? null,
      runwayMonths: runway?.months ?? null,
      netWorth: netWorth?.net_worth ?? null,
      liabilities: netWorth?.total_liabilities ?? null,
      currency,
    })
  }, [quantReport, tagBudgetComparison, todayCategoryBreakdown, todaySummary])

  if (!content) return null

  return (
    <p className="mb-8 -mt-[14px] max-w-[54rem] align-middle text-left text-[14px] leading-[1.8] text-zinc-500">
      {content}
    </p>
  )
}
