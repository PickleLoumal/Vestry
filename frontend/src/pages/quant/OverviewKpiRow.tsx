import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import { compareMonthlySnapshots } from '@/components/dashboard/NetWorthTrendChart'
import type { PiggyBank } from '@/components/savings'
import { MetricCard } from '@/components/ui/MetricCard'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { cn } from '@/lib/utils'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import type { ExpenseMtdMonthComparison } from '@/shared/api/generated/model/expenseMtdMonthComparison'
import type { IncomeMtdMonthComparison } from '@/shared/api/generated/model/incomeMtdMonthComparison'
import type { QuantMetrics } from '@/shared/api/generated/model/quantMetrics'
import type { CashFlowItem, QuantReport } from '@/shared/api/types'
import NumberFlow, { type Format, NumberFlowGroup } from '@number-flow/react'
import {
  ArrowDownIcon,
  ArrowUpIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
} from '@radix-ui/react-icons'
import { Undo2 } from 'lucide-react'
import { type ReactNode, useMemo } from 'react'

const KPI_TICKS = 40
const KPI_TICK_INDICES = Array.from({ length: KPI_TICKS }, (_, tick) => tick)
const KPI_LOADING_CARD_KEYS = ['net-wealth', 'total-savings', 'income', 'expenses'] as const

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
const KPI_TICK_CRITICAL_FILL = '#dc2626'
const KPI_TICK_WIDTH = 2
const KPI_TICK_GAP = 2
const KPI_TICK_HEIGHT = 8
const KPI_TICK_NEEDLE_HEIGHT = 14
const KPI_TICK_SVG_WIDTH = KPI_TICKS * KPI_TICK_WIDTH + (KPI_TICKS - 1) * KPI_TICK_GAP
const KPI_TICK_SVG_HEIGHT = KPI_TICK_NEEDLE_HEIGHT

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
      className="tabular-nums"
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
 * KPI window: **calendar** month / quarter / year (not trailing-N).
 * Compare **上周期同期**: month↔prior month, quarter QTD↔prior quarter same span, YTD↔prior-year same months.
 */
export type IncomeKpiWindow = 'month' | 'quarter' | 'year'

function periodKeyCalendar(y: number, month1to12: number): string {
  return `${y}-${String(month1to12).padStart(2, '0')}`
}

function periodKeyFromDate(date: Date): string {
  return periodKeyCalendar(date.getFullYear(), date.getMonth() + 1)
}

function isSameCalendarMonth(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth()
}

function buildCashFlowByPeriod(cashFlow: CashFlowItem[] | undefined): Map<string, CashFlowItem> {
  const m = new Map<string, CashFlowItem>()
  for (const c of cashFlow ?? []) {
    if (c.period) m.set(c.period, c)
  }
  return m
}

/** Previous calendar month key from *now* (local). */
function priorCalendarMonthPeriod(now: Date): string {
  const d = new Date(now.getFullYear(), now.getMonth() - 1, 1)
  return periodKeyCalendar(d.getFullYear(), d.getMonth() + 1)
}

function calendarQuarterFromDate(now: Date): { year: number; quarter: number } {
  const m = now.getMonth() + 1
  return { year: now.getFullYear(), quarter: Math.floor((m - 1) / 3) + 1 }
}

function monthsInCalendarQuarter(year: number, quarter: number): string[] {
  const start = (quarter - 1) * 3 + 1
  return [
    periodKeyCalendar(year, start),
    periodKeyCalendar(year, start + 1),
    periodKeyCalendar(year, start + 2),
  ]
}

function priorCalendarQuarter(year: number, quarter: number): { year: number; quarter: number } {
  if (quarter > 1) return { year, quarter: quarter - 1 }
  return { year: year - 1, quarter: 4 }
}

/** Months in current calendar quarter from quarter start through current month (QTD). */
function currentQuarterPeriodsYtd(now: Date): string[] {
  const { year, quarter } = calendarQuarterFromDate(now)
  const curM = now.getMonth() + 1
  const qStartM = (quarter - 1) * 3 + 1
  const endM = Math.min(curM, qStartM + 2)
  const out: string[] = []
  for (let m = qStartM; m <= endM; m++) {
    out.push(periodKeyCalendar(year, m))
  }
  return out
}

/**
 * Same **length** as `currentQuarterPeriodsYtd`, but in the **prior** calendar quarter (上季度同期).
 * e.g. 本季只过 1 个月 → 只取上季第 1 个月；本季过满两月 → 上季前两月。
 */
function priorCalendarQuarterAlignedToCurrentYtd(now: Date): string[] {
  const depth = currentQuarterPeriodsYtd(now).length
  if (depth <= 0) return []
  const { year: cy, quarter: cq } = calendarQuarterFromDate(now)
  const pq = priorCalendarQuarter(cy, cq)
  return monthsInCalendarQuarter(pq.year, pq.quarter).slice(0, depth)
}

/** Jan … current month (YTD, local). */
function yearToDatePeriods(now: Date): string[] {
  const y = now.getFullYear()
  const endM = now.getMonth() + 1
  const out: string[] = []
  for (let m = 1; m <= endM; m++) out.push(periodKeyCalendar(y, m))
  return out
}

function fullYearPeriods(now: Date): string[] {
  const y = now.getFullYear()
  const out: string[] = []
  for (let m = 1; m <= 12; m++) out.push(periodKeyCalendar(y, m))
  return out
}

function priorFullYearPeriods(now: Date): string[] {
  const y = now.getFullYear() - 1
  const out: string[] = []
  for (let m = 1; m <= 12; m++) out.push(periodKeyCalendar(y, m))
  return out
}

/** Prior calendar year, Jan … same month index as now (去年同期 / 等长 YTD). */
function priorYearToDatePeriods(now: Date): string[] {
  const y = now.getFullYear() - 1
  const endM = now.getMonth() + 1
  const out: string[] = []
  for (let m = 1; m <= endM; m++) out.push(periodKeyCalendar(y, m))
  return out
}

function sumCashFlowField(
  byPeriod: Map<string, CashFlowItem>,
  periods: string[],
  field: 'income' | 'expense'
): number {
  let s = 0
  for (const p of periods) {
    const row = byPeriod.get(p)
    if (!row) continue
    s += field === 'income' ? (row.income ?? 0) : (row.expense ?? 0)
  }
  return s
}

function incomeKpiCompareSuffix(window: IncomeKpiWindow): string {
  switch (window) {
    case 'month':
      return ' MoM'
    case 'quarter':
      return ' QoQ'
    case 'year':
      return ' YoY'
  }
}

function incomeKpiTitle(window: IncomeKpiWindow): string {
  switch (window) {
    case 'month':
      return 'Monthly income'
    case 'quarter':
      return 'Quarterly income'
    case 'year':
      return 'Annual income'
  }
}

function computeIncomeKpiFromCashFlow(
  cashFlow: CashFlowItem[] | undefined,
  window: IncomeKpiWindow,
  incomeMtd: IncomeMtdMonthComparison | null | undefined,
  anchorDate: Date
): {
  amount: number
  mom: MomDisplay
  title: string
  compareSuffix: string
} {
  const now = anchorDate
  const by = buildCashFlowByPeriod(cashFlow)
  const title = incomeKpiTitle(window)
  const compareSuffix = incomeKpiCompareSuffix(window)

  /** Month tab: same MTD vs prior-month same calendar span as toolbar / `LedgerAnalyticsRepository._flow_mtd_vs_prior_calendar_month`. */
  if (window === 'month' && isSameCalendarMonth(anchorDate, new Date())) {
    const cur = incomeMtd?.current_mtd_income
    const pri = incomeMtd?.prior_mtd_income
    if (
      typeof cur === 'number' &&
      typeof pri === 'number' &&
      Number.isFinite(cur) &&
      Number.isFinite(pri)
    ) {
      return {
        amount: cur,
        mom: momCompare(cur, pri, false),
        title,
        compareSuffix,
      }
    }
  }

  if (by.size === 0) {
    return { amount: 0, mom: { mode: 'dash' }, title, compareSuffix }
  }

  let currentPeriods: string[]
  let priorPeriods: string[]
  switch (window) {
    case 'month':
      currentPeriods = [periodKeyCalendar(now.getFullYear(), now.getMonth() + 1)]
      priorPeriods = [priorCalendarMonthPeriod(now)]
      break
    case 'quarter':
      currentPeriods = currentQuarterPeriodsYtd(now)
      priorPeriods = priorCalendarQuarterAlignedToCurrentYtd(now)
      break
    case 'year':
      currentPeriods = isSameCalendarMonth(anchorDate, new Date())
        ? yearToDatePeriods(now)
        : fullYearPeriods(now)
      priorPeriods = isSameCalendarMonth(anchorDate, new Date())
        ? priorYearToDatePeriods(now)
        : priorFullYearPeriods(now)
      break
  }

  const amount = sumCashFlowField(by, currentPeriods, 'income')
  const priorAmount = sumCashFlowField(by, priorPeriods, 'income')
  const mom = momCompare(amount, priorAmount, false)

  return { amount, mom, title, compareSuffix }
}

function expenseKpiTitle(window: IncomeKpiWindow): string {
  switch (window) {
    case 'month':
      return 'Monthly expenses'
    case 'quarter':
      return 'Quarterly expenses'
    case 'year':
      return 'Annual expenses'
  }
}

/** Calendar-aligned expense sums from `cash_flow` (same windows as income); compare sentiment inverted. */
function computeExpenseKpiFromCashFlow(
  cashFlow: CashFlowItem[] | undefined,
  window: IncomeKpiWindow,
  expenseMtd: ExpenseMtdMonthComparison | null | undefined,
  anchorDate: Date
): {
  amount: number
  mom: MomDisplay
  title: string
  compareSuffix: string
} {
  const now = anchorDate
  const by = buildCashFlowByPeriod(cashFlow)
  const title = expenseKpiTitle(window)
  const compareSuffix = incomeKpiCompareSuffix(window)

  if (window === 'month' && isSameCalendarMonth(anchorDate, new Date())) {
    const cur = expenseMtd?.current_mtd_expense
    const pri = expenseMtd?.prior_mtd_expense
    if (
      typeof cur === 'number' &&
      typeof pri === 'number' &&
      Number.isFinite(cur) &&
      Number.isFinite(pri)
    ) {
      return {
        amount: cur,
        mom: momCompare(cur, pri, true),
        title,
        compareSuffix,
      }
    }
  }

  if (by.size === 0) {
    return { amount: 0, mom: { mode: 'dash' }, title, compareSuffix }
  }

  let currentPeriods: string[]
  let priorPeriods: string[]
  switch (window) {
    case 'month':
      currentPeriods = [periodKeyCalendar(now.getFullYear(), now.getMonth() + 1)]
      priorPeriods = [priorCalendarMonthPeriod(now)]
      break
    case 'quarter':
      currentPeriods = currentQuarterPeriodsYtd(now)
      priorPeriods = priorCalendarQuarterAlignedToCurrentYtd(now)
      break
    case 'year':
      currentPeriods = isSameCalendarMonth(anchorDate, new Date())
        ? yearToDatePeriods(now)
        : fullYearPeriods(now)
      priorPeriods = isSameCalendarMonth(anchorDate, new Date())
        ? priorYearToDatePeriods(now)
        : priorFullYearPeriods(now)
      break
  }

  const amount = sumCashFlowField(by, currentPeriods, 'expense')
  const priorAmount = sumCashFlowField(by, priorPeriods, 'expense')
  const mom = momCompare(amount, priorAmount, true)

  return { amount, mom, title, compareSuffix }
}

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
  /** Non-compact KPI row only; e.g. quarter/year income comparisons. */
  compareSuffix?: string
}) {
  const iconCls = compact ? 'h-2.5 w-2.5' : 'h-3 w-3'
  const longSuffix = compareSuffixProp ?? ' MoM'
  const suffix = compact ? ' MoM' : longSuffix
  if (mom.mode === 'dash') {
    return <span className="text-muted-foreground">{compact ? '— MoM' : `—${longSuffix}`}</span>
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
  criticalOverPace = false,
}: {
  ratio: number
  flat?: boolean
  paceMarkerRatio?: number
  criticalOverPace?: boolean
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
          const isCriticalOverPace =
            criticalOverPace && markerIdx != null && tick > markerIdx && tick < filled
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
                  : isCriticalOverPace
                    ? KPI_TICK_CRITICAL_FILL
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

function aggregatePiggyKpi(
  banks: PiggyBank[] | undefined,
  summary?: {
    total_current_reporting?: number
    total_target_reporting?: number
    percentage_reporting?: number | null
  }
): {
  savingsTotal: number
  savingsTargetTotal: number
} {
  const list = banks ?? []
  const savingsTotal =
    summary?.total_current_reporting ?? list.reduce((sum, pb) => sum + pb.current_amount, 0)
  const savingsTargetTotal =
    summary?.total_target_reporting ??
    list.reduce((sum, pb) => {
      const t = pb.target_amount
      if (t == null || !Number.isFinite(t) || t <= 0) return sum
      return sum + t
    }, 0)
  return { savingsTotal, savingsTargetTotal }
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
  const budgetCurrency = budgetPlan?.currency ?? reportingCurrency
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
  budgetPlan: BudgetPlanResponse | null | undefined
): ExpenseKpiBlock {
  const metrics = report?.metrics
  const nw = metrics?.net_worth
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
  const reportingCurrency = nw?.reporting_currency ?? 'HKD'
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
    <div className="pointer-events-none absolute left-1/2 top-full z-50 mt-2 hidden w-72 -translate-x-1/2 rounded-[18px] border border-zinc-200/35 bg-white p-3 text-[12px] shadow-[0_1px_2px_rgba(0,0,0,0.025),0_12px_28px_rgba(0,0,0,0.08)] ring-1 ring-black/[0.02] group-hover:block group-focus-within:block">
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
          'flex h-10 max-w-full items-center gap-3 overflow-visible font-sans text-[13px] font-normal tracking-[-0.01em]',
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
              criticalOverPace={block.expenseBudgetLine?.pace.historical_risk_band === 'critical'}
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

function KpiPeriodTabs({
  value,
  onValueChange,
  ariaLabel,
}: {
  value: IncomeKpiWindow
  onValueChange: (v: IncomeKpiWindow) => void
  ariaLabel: string
}) {
  const activeIndex = value === 'month' ? 0 : value === 'quarter' ? 1 : 2

  return (
    <Tabs
      value={value}
      onValueChange={(v) => {
        if (v === 'month' || v === 'quarter' || v === 'year') onValueChange(v)
      }}
      className="w-full sm:w-auto"
      aria-label={ariaLabel}
    >
      <TabsList className="relative flex h-8 overflow-hidden rounded-[10px] border-0 bg-[#F7F7F7] p-0.5 shadow-[0_1px_2px_rgba(0,0,0,0.018),0_3px_8px_rgba(0,0,0,0.018)]">
        <span
          aria-hidden
          className="pointer-events-none absolute inset-y-0.5 left-0.5 w-16 rounded-[8px] bg-white shadow-[0_1px_2px_rgba(0,0,0,0.03),0_5px_12px_rgba(0,0,0,0.03)] transition-transform duration-200 ease-[cubic-bezier(0.2,0,0,1)]"
          style={{ transform: `translateX(${activeIndex * 4}rem)` }}
        />
        <TabsTrigger
          value="month"
          aria-label="Monthly"
          className="relative z-10 min-h-7 min-w-16 rounded-[8px] px-2.5 text-[11px] font-normal text-zinc-500 transition-colors duration-200 ease-[cubic-bezier(0.2,0,0,1)] data-[state=active]:bg-transparent data-[state=active]:text-zinc-900 data-[state=active]:shadow-none"
        >
          Month
        </TabsTrigger>
        <TabsTrigger
          value="quarter"
          aria-label="Quarterly"
          className="relative z-10 min-h-7 min-w-16 rounded-[8px] px-2.5 text-[11px] font-normal text-zinc-500 transition-colors duration-200 ease-[cubic-bezier(0.2,0,0,1)] data-[state=active]:bg-transparent data-[state=active]:text-zinc-900 data-[state=active]:shadow-none"
        >
          Quarter
        </TabsTrigger>
        <TabsTrigger
          value="year"
          aria-label="Yearly"
          className="relative z-10 min-h-7 min-w-16 rounded-[8px] px-2.5 text-[11px] font-normal text-zinc-500 transition-colors duration-200 ease-[cubic-bezier(0.2,0,0,1)] data-[state=active]:bg-transparent data-[state=active]:text-zinc-900 data-[state=active]:shadow-none"
        >
          Year
        </TabsTrigger>
      </TabsList>
    </Tabs>
  )
}

function addPeriod(date: Date, window: IncomeKpiWindow, direction: -1 | 1): Date {
  const next = new Date(date)
  if (window === 'month') {
    next.setMonth(next.getMonth() + direction)
  } else if (window === 'quarter') {
    next.setMonth(next.getMonth() + direction * 3)
  } else {
    next.setFullYear(next.getFullYear() + direction)
  }
  return next
}

function hasPeriodData(
  date: Date,
  window: IncomeKpiWindow,
  availableMonthKeys: Set<string> | undefined
): boolean {
  if (availableMonthKeys == null) return true
  if (availableMonthKeys.size === 0) return false
  if (window === 'month') return availableMonthKeys.has(periodKeyFromDate(date))
  if (window === 'quarter') {
    const { year, quarter } = calendarQuarterFromDate(date)
    return monthsInCalendarQuarter(year, quarter).some((period) => availableMonthKeys.has(period))
  }
  const year = date.getFullYear()
  return Array.from(availableMonthKeys).some((period) => period.startsWith(`${year}-`))
}

function isViewingCurrentPeriod(
  anchor: Date,
  window: IncomeKpiWindow,
  now: Date = new Date()
): boolean {
  if (window === 'month') {
    return anchor.getFullYear() === now.getFullYear() && anchor.getMonth() === now.getMonth()
  }
  if (window === 'quarter') {
    return (
      anchor.getFullYear() === now.getFullYear() &&
      Math.floor(anchor.getMonth() / 3) === Math.floor(now.getMonth() / 3)
    )
  }
  return anchor.getFullYear() === now.getFullYear()
}

function periodNavigatorParts(date: Date, window: IncomeKpiWindow): { head: string; year: string } {
  const year = String(date.getFullYear())
  if (window === 'month') {
    return { head: date.toLocaleDateString('en-HK', { month: 'short' }), year }
  }
  if (window === 'quarter') {
    return { head: `Q${Math.floor(date.getMonth() / 3) + 1}`, year }
  }
  return { head: '', year }
}

function KpiPeriodNavigator({
  value,
  window,
  availableMonthKeys,
  onValueChange,
}: {
  value: Date
  window: IncomeKpiWindow
  availableMonthKeys?: Set<string>
  onValueChange: (date: Date) => void
}) {
  const showReturnToCurrent = !isViewingCurrentPeriod(value, window)
  const { head, year } = periodNavigatorParts(value, window)
  const previousPeriod = addPeriod(value, window, -1)
  const nextPeriod = addPeriod(value, window, 1)
  const canGoPrevious = hasPeriodData(previousPeriod, window, availableMonthKeys)
  const canGoNext = hasPeriodData(nextPeriod, window, availableMonthKeys)

  return (
    <div className="flex h-8 w-[11.5rem] items-center justify-end gap-0 text-[11px] font-normal text-zinc-700">
      <div className="size-8 shrink-0">
        <button
          type="button"
          aria-label="Return to current period"
          className={cn(
            'group inline-flex size-8 items-center justify-center rounded-full text-zinc-400 transition-[opacity,transform] active:scale-[0.96]',
            showReturnToCurrent ? 'opacity-100' : 'pointer-events-none opacity-0'
          )}
          onClick={() => onValueChange(new Date())}
          tabIndex={showReturnToCurrent ? undefined : -1}
        >
          <span className="inline-flex size-7 items-center justify-center rounded-full transition-[background-color,color] duration-150 ease-[cubic-bezier(0.2,0,0,1)] group-hover:bg-zinc-100 group-hover:text-zinc-900">
            <Undo2 className="size-3 shrink-0" strokeWidth={1.5} aria-hidden />
          </span>
        </button>
      </div>
      <button
        type="button"
        aria-label="Previous period"
        disabled={!canGoPrevious}
        className={cn(
          'group inline-flex size-8 shrink-0 items-center justify-center rounded-full transition-[transform] active:scale-[0.96]',
          canGoPrevious ? 'text-zinc-400' : 'cursor-default text-zinc-200'
        )}
        onClick={() => {
          if (canGoPrevious) onValueChange(previousPeriod)
        }}
      >
        <span
          className={cn(
            'inline-flex size-7 items-center justify-center rounded-full transition-[background-color,color] duration-150 ease-[cubic-bezier(0.2,0,0,1)]',
            canGoPrevious && 'group-hover:bg-zinc-100 group-hover:text-zinc-900'
          )}
        >
          <ChevronLeftIcon className="size-3" aria-hidden />
        </span>
      </button>
      <div className="flex h-7 w-[5rem] shrink-0 items-center justify-center px-1 text-[12px]">
        <div className="flex w-full items-baseline justify-center gap-1.5">
          {head ? <span className="w-8 shrink-0 text-right text-zinc-700">{head}</span> : null}
          <span
            className={cn(
              'tabular-nums text-zinc-700',
              head ? 'w-10 text-left' : 'w-full text-center'
            )}
          >
            {year}
          </span>
        </div>
      </div>
      <button
        type="button"
        aria-label="Next period"
        disabled={!canGoNext}
        className={cn(
          'group inline-flex size-8 shrink-0 items-center justify-center rounded-full transition-[transform] active:scale-[0.96]',
          canGoNext ? 'text-zinc-400' : 'cursor-default text-zinc-200'
        )}
        onClick={() => {
          if (canGoNext) onValueChange(nextPeriod)
        }}
      >
        <span
          className={cn(
            'inline-flex size-7 items-center justify-center rounded-full transition-[background-color,color] duration-150 ease-[cubic-bezier(0.2,0,0,1)]',
            canGoNext && 'group-hover:bg-zinc-100 group-hover:text-zinc-900'
          )}
        >
          <ChevronRightIcon className="size-3" aria-hidden />
        </span>
      </button>
    </div>
  )
}

export function OverviewKpiRow({
  report,
  isLoading,
  piggyBanks,
  piggySummary,
  kpiWindow,
  onKpiWindowChange,
  periodAnchorDate,
  onPeriodAnchorDateChange,
  className,
  cardGridClassName,
}: {
  report: QuantReport | null | undefined
  isLoading: boolean
  /** From GET /piggy-banks/list — drives Total savings KPI */
  piggyBanks?: PiggyBank[] | undefined
  piggySummary?: {
    total_current_reporting?: number
    total_target_reporting?: number
    percentage_reporting?: number | null
  }
  kpiWindow: IncomeKpiWindow
  onKpiWindowChange: (window: IncomeKpiWindow) => void
  periodAnchorDate: Date
  onPeriodAnchorDateChange: (date: Date) => void
  className?: string
  cardGridClassName?: string
}) {
  const availableMonthKeys = useMemo(() => {
    const metrics = report?.metrics
    if (!metrics) return undefined
    const keys = new Set<string>()
    for (const row of metrics.cash_flow ?? []) {
      if (row.period) keys.add(row.period)
    }
    for (const row of metrics.monthly_snapshots ?? []) {
      if (row.month) keys.add(row.month)
    }
    return keys
  }, [report])

  const model = useMemo(() => {
    const metrics = report?.metrics
    /** `schema.ts` QuantMetrics lags OpenAPI — MTD fields come from deepscan JSON. */
    const m = metrics as QuantMetrics | undefined
    const nw = metrics?.net_worth
    const cf = metrics?.cash_flow ?? []
    const snaps = [...(metrics?.monthly_snapshots ?? [])].sort(compareMonthlySnapshots)
    const { savingsTotal, savingsTargetTotal } = aggregatePiggyKpi(piggyBanks, piggySummary)

    const balance = nw?.net_worth ?? 0
    const prevSnap = snaps[snaps.length - 2]?.net_worth

    const momBalance = momCompare(balance, prevSnap, false)
    const incomeKpi = computeIncomeKpiFromCashFlow(
      cf,
      kpiWindow,
      m?.income_mtd_month,
      periodAnchorDate
    )
    const expenseKpiUi = computeExpenseKpiFromCashFlow(
      cf,
      kpiWindow,
      m?.expense_mtd_month,
      periodAnchorDate
    )
    const momSavings: MomDisplay = { mode: 'dash' }

    const reportingCurrency = nw?.reporting_currency ?? 'HKD'

    return {
      currency: reportingCurrency,
      balance,
      income: incomeKpi.amount,
      incomeTitle: incomeKpi.title,
      incomeCompareSuffix: incomeKpi.compareSuffix,
      expense: expenseKpiUi.amount,
      expenseTitle: expenseKpiUi.title,
      expenseCompareSuffix: expenseKpiUi.compareSuffix,
      savings: savingsTotal,
      savingsTargetTotal,
      momBalance,
      momIncome: incomeKpi.mom,
      momExpense: expenseKpiUi.mom,
      momSavings,
    }
  }, [report, piggyBanks, piggySummary, kpiWindow, periodAnchorDate])

  if (isLoading) {
    return (
      <div className={cn('flex flex-col gap-3', className)}>
        <div className="flex w-full min-w-0 items-center justify-between gap-2">
          <KpiPeriodTabs
            value={kpiWindow}
            onValueChange={onKpiWindowChange}
            ariaLabel="KPI comparison period"
          />
          <KpiPeriodNavigator
            value={periodAnchorDate}
            window={kpiWindow}
            availableMonthKeys={availableMonthKeys}
            onValueChange={onPeriodAnchorDateChange}
          />
        </div>
        <div
          className={cn('grid items-start gap-3 sm:grid-cols-2 xl:grid-cols-4', cardGridClassName)}
        >
          {KPI_LOADING_CARD_KEYS.map((key) => (
            <MetricCard
              key={key}
              label={<Skeleton className="h-3 w-24 rounded-md bg-zinc-200/80" />}
              headerClassName="px-3"
              contentClassName="flex h-[82px] flex-col justify-between p-3"
            >
              <Skeleton className="h-12 w-full rounded-lg" />
            </MetricCard>
          ))}
        </div>
      </div>
    )
  }

  const cards = [
    {
      title: 'Net wealth',
      amount: model.balance,
      mom: model.momBalance,
    },
    {
      title: 'Total savings',
      amount: model.savings,
      mom: model.momSavings,
      savingsDetail:
        model.savingsTargetTotal > 0
          ? {
              saved: model.savings,
              goal: model.savingsTargetTotal,
              currency: model.currency,
              pct: (model.savings / model.savingsTargetTotal) * 100,
            }
          : undefined,
    },
    {
      title: model.incomeTitle,
      amount: model.income,
      mom: model.momIncome,
      compareSuffix: model.incomeCompareSuffix,
    },
    {
      title: model.expenseTitle,
      amount: model.expense,
      mom: model.momExpense,
      compareSuffix: model.expenseCompareSuffix,
    },
  ] as const

  return (
    <div className={cn('flex flex-col gap-3', className)}>
      <div className="flex w-full min-w-0 items-center justify-between gap-2">
        <KpiPeriodTabs
          value={kpiWindow}
          onValueChange={onKpiWindowChange}
          ariaLabel="KPI comparison period"
        />
        <KpiPeriodNavigator
          value={periodAnchorDate}
          window={kpiWindow}
          availableMonthKeys={availableMonthKeys}
          onValueChange={onPeriodAnchorDateChange}
        />
      </div>
      <div
        className={cn('grid items-start gap-3 sm:grid-cols-2 xl:grid-cols-4', cardGridClassName)}
      >
        {cards.map((c) => {
          return (
            <MetricCard
              key={c.title}
              label={c.title}
              className="relative"
              headerClassName="px-3"
              contentClassName="flex h-[82px] flex-col justify-between p-3"
            >
              <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-foreground">
                <KpiCurrencyParts amount={c.amount} currency={model.currency} fadeFractional />
              </p>
              <p className="flex min-h-4 flex-wrap items-center gap-x-1 text-[11px] font-normal tabular-nums">
                {'savingsDetail' in c && c.savingsDetail ? (
                  <>
                    <span
                      className={cn(
                        'tabular-nums',
                        c.savingsDetail.pct >= 100 ? 'text-emerald-600' : 'text-foreground'
                      )}
                    >
                      {c.savingsDetail.pct.toFixed(1)}%
                    </span>
                    <span className="text-muted-foreground">
                      {c.savingsDetail.pct >= 100 ? ' complete' : ' toward goal'}
                    </span>
                  </>
                ) : (
                  <KpiMomRow
                    mom={c.mom}
                    compareSuffix={
                      'compareSuffix' in c && typeof c.compareSuffix === 'string'
                        ? c.compareSuffix
                        : undefined
                    }
                  />
                )}
              </p>
            </MetricCard>
          )
        })}
      </div>
    </div>
  )
}
