import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import type { Period } from '@/components/transactions/PeriodSelector'
import { FlowTrendKpiCard } from '@/components/ui/FlowTrendKpiCard'
import { OverviewKpiCard } from '@/components/ui/OverviewKpiCard'
import { Skeleton } from '@/components/ui/skeleton'
import { VestrySelectionMenuShell } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import type { QuantOverviewMetricComparison } from '@/shared/api/generated/model/quantOverviewMetricComparison'
import type { QuantOverviewPeriodResponse } from '@/shared/api/generated/model/quantOverviewPeriodResponse'
import type { QuantReport } from '@/shared/api/types'
import {
  Cash01Icon,
  MoneyReceive01Icon,
  MoneySend01Icon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import NumberFlow, { type Format, NumberFlowGroup } from '@number-flow/react'
import { ArrowDownIcon, ArrowUpIcon } from '@radix-ui/react-icons'
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'
import { type QuantMetricRouteKey, buildQuantMetricHref } from './quantMetricRoutes'

const KPI_TICKS = 40
const KPI_RING_TICKS = 16
const KPI_RING_TICK_INDICES = Array.from({ length: KPI_RING_TICKS }, (_, tick) => tick)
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

const KPI_FAVORABLE_TEXT = 'text-[#2F7D45]'
const KPI_LIABILITY_TEXT = 'text-[#B45A66]'
const KPI_TICK_EMPTY_FILL = 'rgba(228, 228, 231, 0.7)'
const KPI_TICK_PACE_MARKER_FILL = '#f2b705'
const KPI_TICK_PROJECTED_MARKER_FILL = '#8b7cf0'
const KPI_TICK_DEFICIT_FILL = '#dc2626'
const KPI_TICK_ACTUAL_START_FILL = '#5a9a88'
const KPI_TICK_ACTUAL_MIDDLE_FILL = '#6dad95'
const KPI_TICK_ACTUAL_END_FILL = '#77bba6'
const KPI_TICK_WIDTH = 2
const KPI_TICK_GAP = 2
const KPI_TICK_HEIGHT = 8
const KPI_TICK_NEEDLE_HEIGHT = 14
const KPI_TICK_SVG_HEIGHT = KPI_TICK_NEEDLE_HEIGHT
const MONTHLY_DETAILS_CLOSE_DELAY_MS = 180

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
  | { mode: 'unavailable'; reason: 'zero_baseline' | 'crosses_zero' | null }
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

function periodComparison(
  comparison: QuantOverviewMetricComparison,
  invertTrend = false
): MomDisplay {
  if (
    comparison.percentage_state !== 'available' ||
    comparison.percentage_change == null ||
    !Number.isFinite(comparison.percentage_change)
  ) {
    return {
      mode: 'unavailable',
      reason: comparison.percentage_unavailable_reason,
    }
  }
  const raw = comparison.percentage_change
  if (Math.abs(raw) < 0.05) {
    return { mode: 'flat', pct: raw.toFixed(2) }
  }
  const direction: 'up' | 'down' = raw >= 0 ? 'up' : 'down'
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
  if (mom.mode === 'unavailable') {
    return (
      <span className="text-muted-foreground">
        {mom.reason === 'crosses_zero' ? 'Crossed zero' : 'No baseline'}
      </span>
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
        {suffix ? <span className="text-muted-foreground">{suffix}</span> : null}
      </>
    )
  }
  const Icon = mom.direction === 'up' ? ArrowUpIcon : ArrowDownIcon
  const trendCls = mom.sentiment === 'up' ? KPI_FAVORABLE_TEXT : KPI_LIABILITY_TEXT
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
      {suffix ? <span className="text-muted-foreground">{suffix}</span> : null}
    </>
  )
}

function tickFillColor(filledIndex: number, filledCount: number): string {
  if (filledCount <= 0) return KPI_TICK_EMPTY_FILL
  const t = filledIndex / Math.max(filledCount - 1, 1)
  if (t < 0.35) return KPI_TICK_ACTUAL_START_FILL
  if (t < 0.7) return KPI_TICK_ACTUAL_MIDDLE_FILL
  return KPI_TICK_ACTUAL_END_FILL
}

/** Compact top-bar strip; dimensions intentionally remain independent from the Budget page card. */
function KpiTickStrip({
  ratio,
  flat = false,
  tickCount = KPI_TICKS,
  paceMarkerRatio,
  projectedMarkerRatio,
  deficitOverPace = false,
}: {
  ratio: number
  flat?: boolean
  tickCount?: number
  paceMarkerRatio?: number
  projectedMarkerRatio?: number | null
  deficitOverPace?: boolean
}) {
  const ticks = Math.max(1, Math.floor(tickCount))
  const tickIndices = Array.from({ length: ticks }, (_, tick) => tick)
  const svgWidth = ticks * KPI_TICK_WIDTH + (ticks - 1) * KPI_TICK_GAP
  const r = Number.isFinite(ratio) ? Math.min(1, Math.max(0, ratio)) : 0
  const marker =
    paceMarkerRatio != null && Number.isFinite(paceMarkerRatio)
      ? Math.min(1, Math.max(0, paceMarkerRatio))
      : null
  const projected =
    projectedMarkerRatio != null && Number.isFinite(projectedMarkerRatio)
      ? Math.min(1, Math.max(0, projectedMarkerRatio))
      : null
  const filled = Math.round(r * ticks)
  const needleIdx = filled <= 0 ? 0 : Math.min(ticks - 1, filled - 1)
  const markerIdx =
    marker == null ? null : Math.min(ticks - 1, Math.max(0, Math.round(marker * ticks) - 1))
  const projectedIdx =
    projected == null ? null : Math.min(ticks - 1, Math.max(0, Math.round(projected * ticks) - 1))
  const svgHeight = flat ? KPI_TICK_HEIGHT : KPI_TICK_SVG_HEIGHT
  const paceMarkerLabel =
    marker == null ? '' : `, pace marker at ${(marker * 100).toFixed(0)} percent`
  const projectedMarkerLabel =
    projected == null ? '' : `, projected marker at ${(projected * 100).toFixed(0)} percent`
  return (
    <div
      className={cn('flex w-full', flat ? 'items-center py-0' : 'items-end py-1')}
      role="img"
      aria-label={`About ${(r * 100).toFixed(0)} percent; ${filled} filled segments${flat ? `${paceMarkerLabel}${projectedMarkerLabel}` : `, marker on segment ${needleIdx + 1}${paceMarkerLabel}${projectedMarkerLabel}`}`}
    >
      <svg
        width={svgWidth}
        height={svgHeight}
        viewBox={`0 0 ${svgWidth} ${svgHeight}`}
        className="block max-w-full shrink-0 overflow-visible"
        aria-hidden="true"
        focusable="false"
      >
        {tickIndices.map((tick) => {
          const isProjectedMarker = projectedIdx === tick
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
                isProjectedMarker
                  ? KPI_TICK_PROJECTED_MARKER_FILL
                  : isPaceMarker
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

function BudgetUtilizationTickRing({
  ratio,
  paceMarkerRatio,
  projectedMarkerRatio,
  deficitOverPace,
}: {
  ratio: number
  paceMarkerRatio: number
  projectedMarkerRatio: number | null
  deficitOverPace: boolean
}) {
  const size = 24
  const center = size / 2
  const innerRadius = 7
  const outerRadius = 11
  const actual = clamp01(ratio)
  const pace = clamp01(paceMarkerRatio)
  const projected = projectedMarkerRatio == null ? null : clamp01(projectedMarkerRatio)
  const filled = Math.round(actual * KPI_RING_TICKS)
  const paceMarker = Math.min(
    KPI_RING_TICKS - 1,
    Math.max(0, Math.round(pace * KPI_RING_TICKS) - 1)
  )
  const projectedMarker =
    projected == null
      ? null
      : Math.min(KPI_RING_TICKS - 1, Math.max(0, Math.round(projected * KPI_RING_TICKS) - 1))

  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      className="shrink-0 overflow-visible"
      role="img"
      aria-label={`Budget used ${(actual * 100).toFixed(1)} percent`}
    >
      <title>Budget utilization</title>
      {KPI_RING_TICK_INDICES.map((tick) => {
        const isProjectedMarker = projectedMarker === tick
        const isPaceMarker = paceMarker === tick
        const isDeficitOverPace = deficitOverPace && tick > paceMarker && tick < filled
        const stroke = isProjectedMarker
          ? KPI_TICK_PROJECTED_MARKER_FILL
          : isPaceMarker
            ? KPI_TICK_PACE_MARKER_FILL
            : isDeficitOverPace
              ? KPI_TICK_DEFICIT_FILL
              : tick < filled
                ? tickFillColor(tick, filled)
                : KPI_TICK_EMPTY_FILL
        return (
          <line
            key={`budget-ring-tick-${tick}`}
            x1={center}
            y1={center - outerRadius}
            x2={center}
            y2={center - innerRadius}
            stroke={stroke}
            strokeWidth={1.8}
            strokeLinecap="round"
            transform={`rotate(${(tick / KPI_RING_TICKS) * 360} ${center} ${center})`}
          />
        )
      })}
    </svg>
  )
}

function clamp01(x: number): number {
  if (!Number.isFinite(x)) return 0
  return Math.min(1, Math.max(0, x))
}

function savingsRate(
  income: number | null | undefined,
  expense: number | null | undefined
): number | null {
  if (
    typeof income !== 'number' ||
    !Number.isFinite(income) ||
    typeof expense !== 'number' ||
    !Number.isFinite(expense)
  ) {
    return null
  }
  return income > 0 ? ((income - expense) / income) * 100 : null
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
  monthlySavingsRate: number | null
  monthlySavingsRateChange: number | null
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
  const monthlySavingsRate = savingsRate(metrics?.income_mtd_month?.current_mtd_income, curMtd)
  const priorMonthlySavingsRate = savingsRate(metrics?.income_mtd_month?.prior_mtd_income, priMtd)
  const monthlySavingsRateChange =
    monthlySavingsRate == null || priorMonthlySavingsRate == null
      ? null
      : monthlySavingsRate - priorMonthlySavingsRate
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
    monthlySavingsRate,
    monthlySavingsRateChange,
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

function signedPercentage(value: number | null): string {
  if (value == null || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(1)}%`
}

function MonthlyPaceHoverDetails({
  id,
  open,
  line,
  monthlySavingsRate,
  monthlySavingsRateChange,
}: {
  id: string
  open: boolean
  line: NonNullable<ExpenseKpiBlock['expenseBudgetLine']>
  monthlySavingsRate: number | null
  monthlySavingsRateChange: number | null
}) {
  const pace = line.pace
  const projectedAmount = pace.projected_month_end_amount
  const projectedPct =
    projectedAmount != null && line.budget > 0 ? (projectedAmount / line.budget) * 100 : null
  const budgetUsedLabel = `${pace.actual_pct.toFixed(1)}%`
  const savingsRateLabel =
    monthlySavingsRate == null || !Number.isFinite(monthlySavingsRate)
      ? '—'
      : `${monthlySavingsRate.toFixed(1)}%`
  const savingsTone =
    monthlySavingsRate != null && monthlySavingsRate < 0 ? 'text-rose-600' : 'text-emerald-600'
  const savingsChangeTone =
    monthlySavingsRateChange != null && monthlySavingsRateChange < 0
      ? 'text-rose-600'
      : 'text-emerald-600'
  const paceRows = [
    {
      label: 'Actual',
      color: pace.status === 'deficit' ? KPI_TICK_DEFICIT_FILL : KPI_TICK_ACTUAL_MIDDLE_FILL,
      amount: line.spent,
      percentage: pace.actual_pct,
    },
    {
      label: 'Expected',
      color: KPI_TICK_PACE_MARKER_FILL,
      amount: pace.expected_amount,
      percentage: pace.expected_pct,
    },
    {
      label: 'Projected',
      color: KPI_TICK_PROJECTED_MARKER_FILL,
      amount: projectedAmount,
      percentage: projectedPct,
    },
  ]

  return (
    <VestrySelectionMenuShell
      id={id}
      className={cn(
        'electron-no-drag pointer-events-auto absolute top-full left-1/2 z-50 mt-2 w-[22rem] -translate-x-1/2 px-4 pt-3.5 pb-4 text-[12px] [--vestry-type-money-line-height:24px] [--vestry-type-money-size:20px] [--vestry-type-money-weight:400]',
        open ? 'block' : 'hidden'
      )}
    >
      <p className="font-medium text-[13px] leading-4 tracking-[-0.01em] text-zinc-900">
        Monthly budget
      </p>

      <div className="grid grid-cols-2 gap-5 py-3.5">
        <div className="min-w-0">
          <p className="text-zinc-500">Budget used</p>
          <div className="mt-1 flex items-center gap-2">
            <BudgetUtilizationTickRing
              ratio={pace.actual_pct / 100}
              paceMarkerRatio={pace.expected_pct / 100}
              projectedMarkerRatio={
                projectedAmount != null && line.budget > 0 ? projectedAmount / line.budget : null
              }
              deficitOverPace={pace.status === 'deficit'}
            />
            <p className="vestry-type-money text-zinc-950">{budgetUsedLabel}</p>
          </div>
          <p
            className={cn(
              'mt-1 ml-8 text-[11px] tabular-nums',
              pace.delta_pct <= 0 ? 'text-emerald-600' : 'text-rose-600'
            )}
          >
            {signedPercentage(pace.delta_pct)}
          </p>
        </div>
        <div className="min-w-0 text-right">
          <p className="text-zinc-500">Savings rate</p>
          <p className={cn('vestry-type-money mt-1', savingsTone)}>{savingsRateLabel}</p>
          <p className={cn('mt-1 text-[11px] tabular-nums', savingsChangeTone)}>
            {signedPercentage(monthlySavingsRateChange)}
          </p>
        </div>
      </div>

      <div>
        <div className="flex flex-col gap-1.5">
          {paceRows.map(({ label, color, amount, percentage }) => (
            <div
              key={label}
              className="grid grid-cols-[minmax(0,1fr)_auto_auto] items-baseline gap-3"
            >
              <span className="flex min-w-0 items-center gap-2 text-zinc-600">
                <span
                  className="size-2 shrink-0 rounded-full"
                  style={{ backgroundColor: color }}
                  aria-hidden
                />
                {label}
              </span>
              <span className="text-right text-zinc-900 tabular-nums">
                {amount == null ? (
                  '—'
                ) : (
                  <MoneyParts amount={amount} currency={line.currency} options={KPI_MONEY_FMT} />
                )}
              </span>
              <span className="w-11 text-right text-zinc-400 tabular-nums">
                {percentage == null ? '—' : `${percentage.toFixed(1)}%`}
              </span>
            </div>
          ))}
        </div>

        <div className="mt-1.5 flex items-center justify-between gap-4">
          <span className="text-zinc-500">Daily budget</span>
          <span className="text-right text-zinc-900 tabular-nums">
            <MoneyParts
              amount={line.dailyBudget}
              currency={line.currency}
              options={KPI_MONEY_FMT}
            />
          </span>
        </div>
      </div>
    </VestrySelectionMenuShell>
  )
}

function MonthlyPaceHoverDisclosure({ block }: { block: ExpenseKpiBlock }) {
  const [open, setOpen] = useState(false)
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const detailsId = useId()

  const clearScheduledClose = useCallback(() => {
    if (closeTimerRef.current == null) return
    clearTimeout(closeTimerRef.current)
    closeTimerRef.current = null
  }, [])

  const openDetails = useCallback(() => {
    clearScheduledClose()
    setOpen(true)
  }, [clearScheduledClose])

  const scheduleClose = useCallback(() => {
    clearScheduledClose()
    closeTimerRef.current = setTimeout(() => {
      closeTimerRef.current = null
      setOpen(false)
    }, MONTHLY_DETAILS_CLOSE_DELAY_MS)
  }, [clearScheduledClose])

  useEffect(() => clearScheduledClose, [clearScheduledClose])

  return (
    <div
      className="relative min-w-0 flex-1"
      onPointerEnter={openDetails}
      onPointerLeave={scheduleClose}
      onFocusCapture={openDetails}
      onBlurCapture={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) scheduleClose()
      }}
      onKeyDown={(event) => {
        if (event.key !== 'Escape') return
        clearScheduledClose()
        setOpen(false)
      }}
    >
      <button
        type="button"
        aria-label="Show monthly pace details"
        aria-expanded={open}
        aria-controls={detailsId}
        className="electron-no-drag w-full cursor-pointer rounded-md px-2 py-1 text-left transition-colors hover:bg-zinc-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
      >
        <KpiTickStrip
          ratio={block.tickExpense}
          flat
          paceMarkerRatio={block.expenseBudgetLine?.paceMarker}
          projectedMarkerRatio={
            block.expenseBudgetLine?.pace.projected_month_end_amount != null &&
            block.expenseBudgetLine.budget > 0
              ? block.expenseBudgetLine.pace.projected_month_end_amount /
                block.expenseBudgetLine.budget
              : null
          }
          deficitOverPace={block.expenseBudgetLine?.pace.status === 'deficit'}
        />
      </button>
      {block.expenseBudgetLine ? (
        <MonthlyPaceHoverDetails
          id={detailsId}
          open={open}
          line={block.expenseBudgetLine}
          monthlySavingsRate={block.monthlySavingsRate}
          monthlySavingsRateChange={block.monthlySavingsRateChange}
        />
      ) : null}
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
          <MonthlyPaceHoverDisclosure block={block} />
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
  period,
  isLoading,
  reportingCurrency,
  selectedPeriod = 'mtd',
  startDate,
  endDate,
  className,
  cardGridClassName,
}: {
  period: QuantOverviewPeriodResponse | null | undefined
  isLoading: boolean
  /** Settings reporting currency; the page-level hook is the only preference source. */
  reportingCurrency: string | null
  selectedPeriod?: Period
  startDate?: string
  endDate?: string
  className?: string
  cardGridClassName?: string
}) {
  const model = useMemo(() => {
    return {
      currency: period?.reporting_currency ?? reportingCurrency ?? '',
      balance: period?.net_worth.current ?? null,
      cash: period?.liquid_assets.current ?? null,
      income: period?.income.current ?? null,
      expense: period?.expense.current ?? null,
      momBalance: period ? periodComparison(period.net_worth) : ({ mode: 'dash' } as const),
      momCash: period ? periodComparison(period.liquid_assets) : ({ mode: 'dash' } as const),
      momIncome: period ? periodComparison(period.income) : ({ mode: 'dash' } as const),
      momExpense: period ? periodComparison(period.expense, true) : ({ mode: 'dash' } as const),
      netWorthTrend: period?.positions.map((point) => point.net_worth) ?? [],
      cashTrend: period?.positions.map((point) => point.liquid_assets) ?? [],
      incomeTrend: period?.flows.map((bucket) => bucket.income) ?? [],
      expenseTrend: period?.flows.map((bucket) => bucket.expense) ?? [],
    }
  }, [period, reportingCurrency])

  if (isLoading || !reportingCurrency || !period) {
    return (
      <div
        className={cn(
          'grid items-start gap-3 [--vestry-type-money-line-height:24px] [--vestry-type-money-size:22px] sm:grid-cols-2 xl:grid-cols-4',
          cardGridClassName,
          className
        )}
      >
        {KPI_LOADING_CARD_KEYS.map((key) => (
          <OverviewKpiCard
            key={key}
            label={<Skeleton className="h-3 w-24 rounded-md bg-zinc-200/80" />}
          >
            <Skeleton className="h-12 w-full rounded-lg" />
          </OverviewKpiCard>
        ))}
      </div>
    )
  }

  const cards = [
    {
      title: 'Net wealth',
      icon: WalletCardsIcon,
      amount: model.balance,
      mom: model.momBalance,
      compareSuffix: '',
      trend: model.netWorthTrend,
      invertTrend: false,
      route: 'net-worth',
    },
    {
      title: 'Cash',
      icon: Cash01Icon,
      amount: model.cash,
      mom: model.momCash,
      compareSuffix: '',
      trend: model.cashTrend,
      invertTrend: false,
      route: 'cash',
    },
    {
      title: 'Income',
      icon: MoneyReceive01Icon,
      amount: model.income,
      mom: model.momIncome,
      compareSuffix: '',
      trend: model.incomeTrend,
      invertTrend: false,
      route: 'income',
    },
    {
      title: 'Expenses',
      icon: MoneySend01Icon,
      amount: model.expense,
      mom: model.momExpense,
      compareSuffix: '',
      trend: model.expenseTrend,
      invertTrend: true,
      route: 'expenses',
    },
  ] as const

  return (
    <div
      className={cn(
        'grid items-start gap-3 [--vestry-type-money-line-height:24px] [--vestry-type-money-size:22px] sm:grid-cols-2 xl:grid-cols-4',
        cardGridClassName,
        className
      )}
    >
      {cards.map((c) => {
        const href = buildQuantMetricHref({
          route: c.route as QuantMetricRouteKey,
          period: selectedPeriod,
          startDate,
          endDate,
        })
        return (
          <Link
            key={c.title}
            to={href}
            aria-label={`Open ${c.title} trend`}
            className="group min-w-0 rounded-[18px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
          >
            <FlowTrendKpiCard
              title={c.title}
              titleIcon={c.icon}
              value={
                c.amount === null ? (
                  <span aria-label="Total unavailable">—</span>
                ) : (
                  <KpiCurrencyParts amount={c.amount} currency={model.currency} fadeFractional />
                )
              }
              change={
                <KpiMomRow
                  mom={c.mom}
                  animatePct
                  compareSuffix={
                    'compareSuffix' in c && typeof c.compareSuffix === 'string'
                      ? c.compareSuffix
                      : undefined
                  }
                />
              }
              trend={c.trend}
              invertTrend={c.invertTrend}
              revealSignature={`${c.route}:${period.start_date}:${period.end_date}`}
              className="transition-colors group-hover:bg-zinc-50/40"
            />
          </Link>
        )
      })}
    </div>
  )
}
