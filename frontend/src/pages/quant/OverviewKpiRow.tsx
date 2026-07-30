import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { compareMonthlySnapshots } from '@/components/dashboard/NetWorthTrendChart'
import type { Goal } from '@/components/goals/api'
import { useQuantPosition, useTransactionSummary } from '@/components/transactions/api'
import { getComparisonSummaryParams } from '@/components/transactions/periodRange'
import { MetricCard } from '@/components/ui/MetricCard'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import type { QuantReport } from '@/shared/api/types'
import {
  Cash01Icon,
  MoneyReceive01Icon,
  MoneySend01Icon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import NumberFlow, { type Format, NumberFlowGroup } from '@number-flow/react'
import { ArrowDownIcon, ArrowUpIcon } from '@radix-ui/react-icons'
import { type ReactNode, useMemo } from 'react'

const KPI_TICKS = 40
const KPI_TICK_INDICES = Array.from({ length: KPI_TICKS }, (_, tick) => tick)
const KPI_LOADING_CARD_KEYS = ['net-wealth', 'cash', 'income', 'expenses'] as const

/** All KPI currency figures: always two decimal places (Quant display SSOT). */
const KPI_MONEY_FMT = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const

/** Matches `TransactionList` summary NumberFlow (en-HK + 2dp currency). */
const TOOLBAR_NUMBER_LOCALES = 'en-HK'

const TOOLBAR_MOM_FLAT_PERCENT_FORMAT: Format = {
  style: 'percent',
  maximumFractionDigits: 2,
  minimumFractionDigits: 0,
  signDisplay: 'never',
}

/** Liability / negative trend: same red-600 family as text + symmetric to emerald-600 ticks. */
const KPI_LIABILITY_TEXT = 'text-red-600'
const KPI_TICK_EMPTY_FILL = 'rgba(228, 228, 231, 0.7)'
const KPI_TICK_PACE_MARKER_FILL = '#f2b705'
const KPI_TICK_DEFICIT_FILL = '#dc2626'
const KPI_TICK_WIDTH = 2
const KPI_TICK_GAP = 2
const KPI_TICK_HEIGHT = 8
const KPI_TICK_NEEDLE_HEIGHT = 14
const KPI_TICK_SVG_WIDTH = KPI_TICKS * KPI_TICK_WIDTH + (KPI_TICKS - 1) * KPI_TICK_GAP
const KPI_TICK_SVG_HEIGHT = KPI_TICK_NEEDLE_HEIGHT

function KpiTitle({ title }: { title: 'Net wealth' | 'Cash' | 'Income' | 'Expenses' }) {
  const icon =
    title === 'Net wealth'
      ? WalletCardsIcon
      : title === 'Cash'
        ? Cash01Icon
        : title === 'Income'
          ? MoneyReceive01Icon
          : MoneySend01Icon

  return (
    <span className="flex min-w-0 items-center gap-1.5">
      <HugeiconsIcon
        icon={icon}
        size={13}
        strokeWidth={1.7}
        className="shrink-0 text-zinc-400"
        aria-hidden
      />
      <span className="truncate">{title}</span>
    </span>
  )
}

function normalizeKpiMoneyValue(value: number, maximumFractionDigits: number): number {
  if (Object.is(value, -0) || value === 0) return 0
  const zeroDisplayThreshold = 0.5 / 10 ** maximumFractionDigits
  return Math.abs(value) < zeroDisplayThreshold ? 0 : value
}

function ToolbarMoneyFlow({
  amount,
  currency,
  className,
}: {
  amount: number
  currency: string
  className?: string
}) {
  const maxFD = KPI_MONEY_FMT.maximumFractionDigits
  const normalized = normalizeKpiMoneyValue(amount, maxFD)
  return (
    <MoneyParts
      amount={normalized}
      currency={currency}
      options={KPI_MONEY_FMT}
      className={cn('tabular-nums', className)}
    />
  )
}

/** Currency: two decimal places; optional hero line fades decimal + cents to 50% opacity. */
function KpiCurrencyParts({
  amount,
  currency,
  leadingToneClassName,
  fadeFractional = false,
}: {
  amount: number
  currency: string
  leadingToneClassName?: string
  /** Only the large KPI headline uses split opacity; captions stay solid. */
  fadeFractional?: boolean
}) {
  const maxFD = KPI_MONEY_FMT.maximumFractionDigits
  const normalized = normalizeKpiMoneyValue(amount, maxFD)
  return (
    <MoneyParts
      amount={normalized}
      currency={currency}
      options={KPI_MONEY_FMT}
      animated
      className={cn(
        'tabular-nums',
        leadingToneClassName,
        // NumberFlow ignores integer/minor classNames; fade cents via ::part.
        fadeFractional && '[&::part(fraction)]:opacity-50 [&::part(decimal)]:opacity-50'
      )}
      integerClassName={leadingToneClassName}
      currencyClassName={leadingToneClassName}
      minorClassName={
        fadeFractional ? cn(leadingToneClassName, 'opacity-50') : leadingToneClassName
      }
    />
  )
}

/** MoM percent: solid color for full value + % (parent flex gap does not split digits). */
function KpiPctParts({ pct, sign, className }: { pct: string; sign?: string; className?: string }) {
  return (
    <span className={cn('tabular-nums', className)}>
      {sign}
      {pct}%
    </span>
  )
}

/**
 * Month-over-month display: arrow follows **actual change direction**; color follows **sentiment**
 * (emerald = favorable, red = unfavorable). Inverted series (e.g. expenses) flip only sentiment.
 * Percent magnitude is always positive; sign is not repeated in the digits.
 */
export type MomDisplay =
  | { mode: 'dash' }
  | { mode: 'flat'; pct: string }
  | { mode: 'trend'; direction: 'up' | 'down'; sentiment: 'up' | 'down'; pct: string }

function momCompare(cur: number, prev: number | undefined, invertTrend = false): MomDisplay {
  if (prev == null || !Number.isFinite(prev) || Math.abs(prev) < 1e-9) {
    return { mode: 'dash' }
  }
  const raw = ((cur - prev) / Math.abs(prev)) * 100
  const direction: 'up' | 'down' = raw >= 0 ? 'up' : 'down'
  if (Math.abs(raw) < 0.05) {
    return { mode: 'flat', pct: raw.toFixed(2) }
  }
  const sentiment: 'up' | 'down' = invertTrend ? (direction === 'up' ? 'down' : 'up') : direction
  return {
    mode: 'trend',
    direction,
    sentiment,
    pct: Math.abs(raw).toFixed(2),
  }
}

/**
 * Legacy KPI window (calendar month / quarter / year). The Overview KPI row now
 * uses the Transactions `Period` presets; this type remains for
 * `SpendingSummaryCard`, which still renders its own window tabs.
 */
export type IncomeKpiWindow = 'month' | 'quarter' | 'year'

function KpiMomRow({
  mom,
  compact = false,
  animatePct = false,
  compareSuffix: compareSuffixProp,
}: {
  mom: MomDisplay
  compact?: boolean
  /** When true (toolbar), match `TransactionList` NumberFlow digit transitions. */
  animatePct?: boolean
  /** Non-compact KPI row only; page ranges compare with the adjacent prior range. */
  compareSuffix?: string
}) {
  const iconCls = compact ? 'h-2.5 w-2.5' : 'h-3 w-3'
  const longSuffix = compareSuffixProp ?? ' vs prior period'
  const suffix = compact ? ' MoM' : longSuffix
  if (mom.mode === 'dash') {
    return (
      <Skeleton
        className={cn('rounded-md bg-zinc-200/80', compact ? 'h-2.5 w-14' : 'h-3 w-16')}
        aria-label="Comparison unavailable"
      />
    )
  }
  if (mom.mode === 'flat') {
    const flatRatio = Number.parseFloat(mom.pct) / 100
    return (
      <>
        <span className="text-muted-foreground">— </span>
        {animatePct && Number.isFinite(flatRatio) ? (
          <NumberFlow
            value={flatRatio}
            locales={TOOLBAR_NUMBER_LOCALES}
            format={TOOLBAR_MOM_FLAT_PERCENT_FORMAT}
            className="tabular-nums text-foreground"
          />
        ) : (
          <KpiPctParts pct={mom.pct} className="text-foreground" />
        )}
        <span className="text-muted-foreground">{suffix}</span>
      </>
    )
  }
  const Icon = mom.direction === 'up' ? ArrowUpIcon : ArrowDownIcon
  const trendCls = mom.sentiment === 'up' ? 'text-emerald-600' : KPI_LIABILITY_TEXT
  const trendRatio = Number.parseFloat(mom.pct) / 100
  return (
    <>
      <Icon className={cn(iconCls, 'shrink-0', trendCls)} aria-hidden />
      {animatePct && Number.isFinite(trendRatio) ? (
        <NumberFlow
          value={trendRatio}
          locales={TOOLBAR_NUMBER_LOCALES}
          format={TOOLBAR_MOM_FLAT_PERCENT_FORMAT}
          className={cn('tabular-nums', trendCls)}
        />
      ) : (
        <KpiPctParts pct={mom.pct} className={trendCls} />
      )}
      <span className="text-muted-foreground">{suffix}</span>
    </>
  )
}

function tickFillColor(filledIndex: number, filledCount: number): string {
  if (filledCount <= 0) return KPI_TICK_EMPTY_FILL
  const t = filledIndex / Math.max(filledCount - 1, 1)
  if (t < 0.35) return '#5a9a88'
  if (t < 0.7) return '#6dad95'
  return '#77bba6'
}

/** Horizontal tick-strip (discrete progress); optional `flat` = uniform segment height (no needle bump). */
function KpiTickStrip({
  ratio,
  flat = false,
  paceMarkerRatio,
  deficitOverPace = false,
}: {
  ratio: number
  flat?: boolean
  paceMarkerRatio?: number
  deficitOverPace?: boolean
}) {
  const r = Number.isFinite(ratio) ? Math.min(1, Math.max(0, ratio)) : 0
  const marker =
    paceMarkerRatio != null && Number.isFinite(paceMarkerRatio)
      ? Math.min(1, Math.max(0, paceMarkerRatio))
      : null
  const filled = Math.round(r * KPI_TICKS)
  const needleIdx = filled <= 0 ? 0 : Math.min(KPI_TICKS - 1, filled - 1)
  const markerIdx =
    marker == null ? null : Math.min(KPI_TICKS - 1, Math.max(0, Math.round(marker * KPI_TICKS) - 1))
  const svgHeight = flat ? KPI_TICK_HEIGHT : KPI_TICK_SVG_HEIGHT
  const paceMarkerLabel =
    marker == null ? '' : `, pace marker at ${(marker * 100).toFixed(0)} percent`
  return (
    <div
      className={cn('flex w-full', flat ? 'items-center py-0' : 'items-end py-1')}
      role="img"
      aria-label={`About ${(r * 100).toFixed(0)} percent; ${filled} filled segments${flat ? paceMarkerLabel : `, marker on segment ${needleIdx + 1}${paceMarkerLabel}`}`}
    >
      <svg
        width={KPI_TICK_SVG_WIDTH}
        height={svgHeight}
        viewBox={`0 0 ${KPI_TICK_SVG_WIDTH} ${svgHeight}`}
        className="block max-w-full shrink-0 overflow-visible"
        aria-hidden="true"
        focusable="false"
      >
        {KPI_TICK_INDICES.map((tick) => {
          const isPaceMarker = markerIdx === tick
          const isDeficitOverPace =
            deficitOverPace && markerIdx != null && tick > markerIdx && tick < filled
          const height = flat || tick !== needleIdx ? KPI_TICK_HEIGHT : KPI_TICK_NEEDLE_HEIGHT
          return (
            <rect
              key={`kpi-tick-${tick}`}
              x={tick * (KPI_TICK_WIDTH + KPI_TICK_GAP)}
              y={svgHeight - height}
              width={KPI_TICK_WIDTH}
              height={height}
              rx={KPI_TICK_WIDTH / 2}
              ry={KPI_TICK_WIDTH / 2}
              fill={
                isPaceMarker
                  ? KPI_TICK_PACE_MARKER_FILL
                  : isDeficitOverPace
                    ? KPI_TICK_DEFICIT_FILL
                    : tick < filled
                      ? tickFillColor(tick, filled)
                      : KPI_TICK_EMPTY_FILL
              }
              shapeRendering="geometricPrecision"
            />
          )
        })}
      </svg>
    </div>
  )
}

function clamp01(x: number): number {
  if (!Number.isFinite(x)) return 0
  return Math.min(1, Math.max(0, x))
}

function expenseBudgetStrip(
  budgetPlan: BudgetPlanResponse | null | undefined,
  reportingCurrency: string,
  gaugeRatio: number,
  expenseBarRatio: number
): {
  tickExpense: number
  expenseBudgetLine:
    | {
        spent: number
        budget: number
        dailyBudget: number
        currency: string
        paceMarker: number
        pace: BudgetPlanResponse['pace']
      }
    | undefined
} {
  const tb = budgetPlan?.total_amount ?? 0
  const ts = budgetPlan?.spent ?? 0
  const dailyBudget = budgetPlan?.daily_budget_amount ?? 0
  // Budget totals are reporting-currency values. The persisted Settings value
  // wins even if a stale API payload still carries an older currency label.
  const budgetCurrency = reportingCurrency
  const paceMarker = clamp01((budgetPlan?.pace?.expected_pct ?? 0) / 100)

  if (budgetPlan && tb > 0) {
    return {
      tickExpense: clamp01(ts / tb),
      expenseBudgetLine: {
        spent: ts,
        budget: tb,
        dailyBudget,
        currency: budgetCurrency,
        paceMarker,
        pace: budgetPlan.pace,
      },
    }
  }
  return {
    tickExpense: clamp01(Number.isFinite(gaugeRatio) ? gaugeRatio : expenseBarRatio),
    expenseBudgetLine: undefined,
  }
}

/** Shared model for the Overview “Monthly expenses” KPI and the AppLayout spend strip. */
export type ExpenseKpiBlock = {
  currency: string
  amount: number
  momExpense: MomDisplay
  tickExpense: number
  expenseBudgetLine:
    | {
        spent: number
        budget: number
        dailyBudget: number
        currency: string
        paceMarker: number
        pace: BudgetPlanResponse['pace']
      }
    | undefined
}

export function buildExpenseKpiBlock(
  report: QuantReport | null | undefined,
  budgetPlan: BudgetPlanResponse | null | undefined,
  reportingCurrency: string
): ExpenseKpiBlock {
  const metrics = report?.metrics
  const cf = [...(metrics?.cash_flow ?? [])].sort((a, b) => a.period.localeCompare(b.period))
  const last = cf[cf.length - 1]
  const prev = cf[cf.length - 2]
  const exp6 = cf.slice(-6).map((c) => c.expense)
  const mtd = metrics?.expense_mtd_month
  const curMtd = mtd?.current_mtd_expense
  const priMtd = mtd?.prior_mtd_expense
  const expense =
    typeof curMtd === 'number' && Number.isFinite(curMtd)
      ? curMtd
      : (last?.expense ?? metrics?.avg_monthly_expense ?? 0)
  const prevExpense = typeof priMtd === 'number' && Number.isFinite(priMtd) ? priMtd : prev?.expense
  /** Prefer ledger MTD vs same calendar span last month (Quant SQL). `cash_flow` pairs latest period (partial month) with prior period (often full month) — not comparable for MoM %. */
  const momExpense =
    typeof curMtd === 'number' &&
    typeof priMtd === 'number' &&
    Number.isFinite(curMtd) &&
    Number.isFinite(priMtd)
      ? momCompare(curMtd, priMtd, true)
      : momCompare(expense, prevExpense, true)
  const maxExp = exp6.length ? Math.max(...exp6, 1e-9) : 1
  const gaugeRatio = expense / maxExp
  const expenseHi = exp6.length ? Math.max(...exp6, expense, 1e-9) : Math.max(expense, 1e-9)
  const expenseBarRatio = expenseHi > 0 ? expense / expenseHi : 0
  const { tickExpense, expenseBudgetLine } = expenseBudgetStrip(
    budgetPlan,
    reportingCurrency,
    gaugeRatio,
    expenseBarRatio
  )
  return {
    currency: reportingCurrency,
    amount: expense,
    momExpense,
    tickExpense,
    expenseBudgetLine,
  }
}

function toolbarTodayVsDailyBudgetRatio(
  todaySpent: number | null | undefined,
  dailyBudgetAmount: number
): number {
  if (!(dailyBudgetAmount > 0) || todaySpent == null || !Number.isFinite(todaySpent)) {
    return 0
  }
  return Math.min(1, Math.max(0, todaySpent / dailyBudgetAmount))
}

function paceStatusLabel(pace: BudgetPlanResponse['pace']): string {
  if (pace.status === 'reserve') return 'Reserve'
  if (pace.status === 'deficit') return 'Deficit'
  if (pace.status === 'on_pace') return 'On pace'
  if (pace.status === 'past') return 'Period complete'
  if (pace.status === 'future') return 'Planned month'
  return 'No budget set'
}

function paceAmountLabel(line: NonNullable<ExpenseKpiBlock['expenseBudgetLine']>): ReactNode {
  const pace = line.pace
  if (pace.status === 'reserve') {
    return (
      <MoneyParts amount={pace.reserve_amount} currency={line.currency} options={KPI_MONEY_FMT} />
    )
  }
  if (pace.status === 'deficit') {
    return (
      <MoneyParts amount={pace.deficit_amount} currency={line.currency} options={KPI_MONEY_FMT} />
    )
  }
  return paceStatusLabel(pace)
}

function paceAmountClassName(pace: BudgetPlanResponse['pace']): string {
  if (pace.status === 'reserve') return 'text-emerald-600'
  if (pace.status === 'deficit') return 'text-red-600'
  return 'text-zinc-900'
}

function paceRunOutRiskLabel(pace: BudgetPlanResponse['pace']): string {
  if (pace.historical_risk_pct != null && Number.isFinite(pace.historical_risk_pct)) {
    return `${pace.historical_risk_pct.toFixed(1)}%`
  }
  if (
    pace.eta_status === 'runs_out_before_month_end' ||
    pace.eta_status === 'already_over_budget'
  ) {
    return '≈ 100%'
  }
  return '≈ 0%'
}

function MonthlyPaceHoverDetails({
  line,
}: {
  line: NonNullable<ExpenseKpiBlock['expenseBudgetLine']>
}) {
  const pace = line.pace
  const rows = [
    { label: 'Used', value: `${pace.actual_pct.toFixed(1)}%` },
    { label: 'Expected', value: `${pace.expected_pct.toFixed(1)}%` },
    { label: 'Position', value: paceAmountLabel(line), valueClassName: paceAmountClassName(pace) },
    {
      label: 'Daily budget',
      value: (
        <MoneyParts amount={line.dailyBudget} currency={line.currency} options={KPI_MONEY_FMT} />
      ),
    },
    { label: 'Run-out risk', value: paceRunOutRiskLabel(pace) },
  ]

  return (
    <div className="pointer-events-none absolute left-1/2 top-full z-50 mt-2 hidden w-72 -translate-x-1/2 rounded-[18px] border border-zinc-200/35 bg-white p-4 text-[12px] shadow-[0_1px_2px_rgba(0,0,0,0.025),0_12px_28px_rgba(0,0,0,0.08)] ring-1 ring-black/[0.02] group-hover:block group-focus-within:block">
      <div className="pb-2 text-[11px] font-normal text-zinc-400">Monthly pace</div>
      <div className="flex flex-col gap-1">
        {rows.map(({ label, value, valueClassName = 'text-zinc-900' }) => (
          <div key={label} className="flex items-center justify-between gap-4">
            <span className="text-zinc-500">{label}</span>
            <span className={`text-right tabular-nums ${valueClassName}`}>{value}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

/**
 * Donut ring: **today spent** vs backend dynamic daily budget pace. Swiss gray arc on zinc track.
 */
function ToolbarDailyBudgetRing({
  ratio,
  currency,
  dailyBudgetAmount,
  todaySpent,
}: {
  ratio: number
  currency: string
  dailyBudgetAmount: number
  todaySpent: number | null | undefined
}) {
  const r = Math.min(1, Math.max(0, ratio))
  /** Smaller footprint, heavier stroke for legibility in the top bar. */
  const size = 13
  const stroke = 3
  const cx = size / 2
  const radius = cx - stroke / 2
  const circ = 2 * Math.PI * radius
  const offset = circ * (1 - r)

  const spentLabel =
    todaySpent != null && Number.isFinite(todaySpent)
      ? moneyDisplayString(todaySpent, currency, KPI_MONEY_FMT)
      : '—'
  const dailyLabel =
    dailyBudgetAmount > 0 ? moneyDisplayString(dailyBudgetAmount, currency, KPI_MONEY_FMT) : '—'

  const ariaLabel =
    dailyBudgetAmount > 0
      ? `Daily budget pace ${dailyLabel}, spent ${spentLabel}, ${(r * 100).toFixed(0)} percent of daily pace`
      : 'No monthly tag budget; daily pace unavailable'

  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      className="shrink-0"
      role="img"
      aria-label={ariaLabel}
    >
      <title>{ariaLabel}</title>
      <circle
        cx={cx}
        cy={cx}
        r={radius}
        fill="none"
        className="text-zinc-200"
        stroke="currentColor"
        strokeWidth={stroke}
      />
      <circle
        cx={cx}
        cy={cx}
        r={radius}
        fill="none"
        className="text-zinc-600"
        stroke="currentColor"
        strokeWidth={stroke}
        strokeLinecap="round"
        strokeDasharray={circ}
        strokeDashoffset={offset}
        transform={`rotate(-90 ${cx} ${cx})`}
      />
    </svg>
  )
}

/**
 * One-row shell: **Today** (label → amount → **daily-budget ring**) and **Monthly** (label → spent/limit → flat strip), then MoM.
 */
export function ExpenseKpiToolbarPanel({
  block,
  todaySpent,
  todayCurrency,
  todayLabel = 'Today',
  monthlyLabel = 'Monthly',
  className,
}: {
  block: ExpenseKpiBlock
  todaySpent: number | null | undefined
  /** Falls back to budget/ledger currency when omitted. */
  todayCurrency?: string
  todayLabel?: string
  monthlyLabel?: string
  className?: string
}) {
  const budgetCurr = block.expenseBudgetLine?.currency ?? block.currency
  const spendDayCurr = todayCurrency ?? budgetCurr
  const dailyBudgetAmount = block.expenseBudgetLine?.dailyBudget ?? 0
  const todayRingRatio = toolbarTodayVsDailyBudgetRatio(todaySpent, dailyBudgetAmount)

  return (
    <NumberFlowGroup>
      <div
        className={cn(
          'flex h-8 max-w-full items-center gap-3 overflow-visible font-sans text-[13px] font-normal tracking-[-0.01em]',
          className
        )}
      >
        <div className="flex min-w-0 shrink-0 items-center gap-2">
          <span className="shrink-0 text-[11px] leading-none text-muted-foreground">
            {todayLabel}
          </span>
          {dailyBudgetAmount > 0 ? (
            <p className="flex shrink-0 flex-nowrap items-baseline gap-x-1 text-[13px] text-foreground">
              <span className="shrink-0">
                {todaySpent != null && Number.isFinite(todaySpent) ? (
                  <ToolbarMoneyFlow amount={todaySpent} currency={spendDayCurr} />
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
              </span>
              <span className="shrink-0 text-muted-foreground">/</span>
              <ToolbarMoneyFlow
                amount={dailyBudgetAmount}
                currency={spendDayCurr}
                className="text-muted-foreground"
              />
            </p>
          ) : (
            <span className="shrink-0 text-foreground">
              {todaySpent != null && Number.isFinite(todaySpent) ? (
                <ToolbarMoneyFlow amount={todaySpent} currency={spendDayCurr} />
              ) : (
                <span className="text-muted-foreground">—</span>
              )}
            </span>
          )}
          <ToolbarDailyBudgetRing
            ratio={todayRingRatio}
            currency={spendDayCurr}
            dailyBudgetAmount={dailyBudgetAmount}
            todaySpent={todaySpent}
          />
        </div>

        <div className="h-4 w-px shrink-0 bg-zinc-200/70" aria-hidden />

        <div className="flex min-w-0 flex-1 items-center gap-2">
          <span className="shrink-0 text-[11px] leading-none text-muted-foreground">
            {monthlyLabel}
          </span>
          {block.expenseBudgetLine ? (
            <p className="flex shrink-0 flex-nowrap items-baseline gap-x-1 text-[13px] text-foreground">
              <span className="shrink-0">
                <ToolbarMoneyFlow
                  amount={block.expenseBudgetLine.spent}
                  currency={block.expenseBudgetLine.currency}
                />
              </span>
              <span className="shrink-0 text-muted-foreground">/</span>
              <ToolbarMoneyFlow
                amount={block.expenseBudgetLine.budget}
                currency={block.expenseBudgetLine.currency}
                className="text-muted-foreground"
              />
            </p>
          ) : (
            <span className="shrink-0 text-[11px] text-muted-foreground">—</span>
          )}
          <button
            type="button"
            aria-label="Show monthly pace details"
            className="group relative min-w-0 flex-1 cursor-pointer rounded-md px-2 py-1 text-left transition-colors hover:bg-zinc-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
          >
            <KpiTickStrip
              ratio={block.tickExpense}
              flat
              paceMarkerRatio={block.expenseBudgetLine?.paceMarker}
              deficitOverPace={block.expenseBudgetLine?.pace.status === 'deficit'}
            />
            {block.expenseBudgetLine ? (
              <MonthlyPaceHoverDetails line={block.expenseBudgetLine} />
            ) : null}
          </button>
        </div>

        <div className="h-4 w-px shrink-0 bg-zinc-200/70" aria-hidden />

        <div className="flex shrink-0 flex-nowrap items-center gap-x-1 text-[11px]">
          <KpiMomRow mom={block.momExpense} compact animatePct />
        </div>
      </div>
    </NumberFlowGroup>
  )
}

export function OverviewKpiRow({
  report,
  isLoading,
  reportingCurrency,
  startDate,
  endDate,
  className,
  cardGridClassName,
}: {
  report: QuantReport | null | undefined
  isLoading: boolean
  /** Settings reporting currency; the page-level hook is the only preference source. */
  reportingCurrency: string | null
  /** Savings goals own the accounts included in the Total savings KPI. */
  savingsGoals?: Goal[] | undefined
  /** Resolved YYYY-MM-DD bounds from the page-level PeriodSelector. */
  startDate?: string
  endDate?: string
  className?: string
  cardGridClassName?: string
}) {
  const hasRange = Boolean(startDate && endDate)
  const { data: summaryData, isPending: summaryPending } = useTransactionSummary({
    startDate,
    endDate,
    enabled: hasRange,
  })
  const comparisonParams = useMemo(
    () => getComparisonSummaryParams(startDate, endDate),
    [startDate, endDate]
  )
  const { data: priorSummaryData } = useTransactionSummary({
    ...(comparisonParams ?? {}),
    enabled: comparisonParams !== null,
  })
  const { data: positionData, isPending: positionPending } = useQuantPosition(endDate, hasRange)
  const { data: priorPositionData, isPending: priorPositionPending } = useQuantPosition(
    comparisonParams?.endDate,
    comparisonParams !== null
  )

  const model = useMemo(() => {
    const metrics = report?.metrics
    const nw = metrics?.net_worth
    const snaps = [...(metrics?.monthly_snapshots ?? [])].sort(compareMonthlySnapshots)
    const balance = positionData?.net_worth ?? nw?.net_worth ?? null
    const cash = positionData?.liquid_assets ?? nw?.financial_structure?.liquid_assets ?? null
    const priorBalance = priorPositionData?.net_worth ?? snaps[snaps.length - 2]?.net_worth
    const momBalance =
      balance == null ? ({ mode: 'dash' } as const) : momCompare(balance, priorBalance, false)
    const momCash =
      cash == null
        ? ({ mode: 'dash' } as const)
        : momCompare(cash, priorPositionData?.liquid_assets, false)

    /** Income/Expense follow the selected period via `/transactions/summary` (journal SSOT). */
    const income = summaryData?.income ?? 0
    const expense = summaryData?.expense ?? 0
    const momIncome = momCompare(income, priorSummaryData?.income, false)
    const momExpense = momCompare(expense, priorSummaryData?.expense, true)

    return {
      currency: reportingCurrency ?? '',
      balance,
      cash,
      income,
      expense,
      momBalance,
      momCash,
      momIncome,
      momExpense,
    }
  }, [positionData, priorPositionData, priorSummaryData, report, reportingCurrency, summaryData])

  if (
    isLoading ||
    !reportingCurrency ||
    (hasRange &&
      ((summaryPending && summaryData === undefined) ||
        (positionPending && positionData === undefined) ||
        (priorPositionPending && priorPositionData === undefined)))
  ) {
    return (
      <div
        className={cn(
          'grid items-start gap-3 sm:grid-cols-2 xl:grid-cols-4',
          cardGridClassName,
          className
        )}
      >
        {KPI_LOADING_CARD_KEYS.map((key) => (
          <MetricCard
            key={key}
            layout="kpi"
            padding="md"
            label={<Skeleton className="h-3 w-24 rounded-md bg-zinc-200/80" />}
            labelClassName="vestry-type-small quant-overview-title"
            contentClassName="!h-auto pt-3 pb-2"
            className="ring-1 ring-black/[0.045] shadow-none"
          >
            <Skeleton className="h-12 w-full rounded-lg" />
          </MetricCard>
        ))}
      </div>
    )
  }

  const cards = [
    {
      title: 'Net wealth',
      amount: model.balance,
      mom: model.momBalance,
      compareSuffix: ' vs prior period',
    },
    {
      title: 'Cash',
      amount: model.cash,
      mom: model.momCash,
      compareSuffix: ' vs prior period',
    },
    {
      title: 'Income',
      amount: model.income,
      mom: model.momIncome,
      compareSuffix: ' vs prior period',
    },
    {
      title: 'Expenses',
      amount: model.expense,
      mom: model.momExpense,
      compareSuffix: ' vs prior period',
    },
  ] as const

  return (
    <div
      className={cn(
        'grid items-start gap-3 sm:grid-cols-2 xl:grid-cols-4',
        cardGridClassName,
        className
      )}
    >
      {cards.map((c) => {
        return (
          <MetricCard
            key={c.title}
            layout="kpi"
            padding="md"
            label={<KpiTitle title={c.title} />}
            labelClassName="vestry-type-small quant-overview-title"
            contentClassName="!h-auto pt-3 pb-2"
            className="relative ring-1 ring-black/[0.045] shadow-none"
          >
            <div className="flex h-7 min-w-0 items-center justify-between gap-3">
              <p className="vestry-type-money min-w-0 text-foreground">
                {c.amount === null ? (
                  <span aria-label="Total unavailable">—</span>
                ) : (
                  <KpiCurrencyParts amount={c.amount} currency={model.currency} fadeFractional />
                )}
              </p>
              <div className="flex min-h-4 shrink-0 items-center gap-x-1 text-[11px] font-normal tabular-nums">
                <KpiMomRow
                  mom={c.mom}
                  animatePct
                  compareSuffix={
                    'compareSuffix' in c && typeof c.compareSuffix === 'string'
                      ? c.compareSuffix
                      : undefined
                  }
                />
              </div>
            </div>
          </MetricCard>
        )
      })}
    </div>
  )
}
