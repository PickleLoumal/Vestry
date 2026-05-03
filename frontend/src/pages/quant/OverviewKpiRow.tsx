import type { PiggyBank } from '@/components/savings'
import { compareMonthlySnapshots } from '@/components/dashboard/NetWorthTrendChart'
import { Card, CardContent } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { cn, formatCurrency } from '@/lib/utils'
import { useBudgetComparisonBudgetsComparisonGet } from '@/shared/api/generated/endpoints/budgets/budgets'
import type { BudgetComparisonItem } from '@/shared/api/generated/model/budgetComparisonItem'
import type { BudgetComparisonResponse } from '@/shared/api/generated/model/budgetComparisonResponse'
import type { ExpenseMtdMonthComparison } from '@/shared/api/generated/model/expenseMtdMonthComparison'
import type { IncomeMtdMonthComparison } from '@/shared/api/generated/model/incomeMtdMonthComparison'
import type { QuantMetrics } from '@/shared/api/generated/model/quantMetrics'
import type { CashFlowItem, QuantReport } from '@/shared/api/types'
import { BUSINESS_TAG_FALLBACK, longBusinessTagLabel } from '@/shared/businessTags'
import NumberFlow, { type Format, NumberFlowGroup } from '@number-flow/react'
import {
  ArrowDownIcon,
  ArrowUpIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
} from '@radix-ui/react-icons'
import { Undo2 } from 'lucide-react'
import { useMemo } from 'react'
import { getExpenseKpiBudgetComparisonParams } from './overviewBudgetPeriod'

const KPI_TICKS = 40
const KPI_TICK_INDICES = Array.from({ length: KPI_TICKS }, (_, tick) => tick)

/** All KPI currency figures: always two decimal places (Quant display SSOT). */
const KPI_MONEY_FMT = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const

/** Matches `TransactionList` summary NumberFlow (en-HK + 2dp currency). */
const TOOLBAR_NUMBER_LOCALES = 'en-HK'

function toolbarCurrencyFormat(currency: string): Format {
  return {
    style: 'currency',
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }
}

const TOOLBAR_MOM_FLAT_PERCENT_FORMAT: Format = {
  style: 'percent',
  maximumFractionDigits: 2,
  minimumFractionDigits: 0,
  signDisplay: 'never',
}

/** Liability / negative trend: same red-600 family as text + symmetric to emerald-600 ticks. */
const KPI_LIABILITY_TEXT = 'text-red-600'
const KPI_BALANCE_ASSET_FILL = '#059669'
const KPI_BALANCE_LIABILITY_FILL = '#dc2626'
const KPI_BALANCE_EMPTY_FILL = 'rgba(228, 228, 231, 0.7)'
const KPI_TICK_EMPTY_FILL = 'rgba(228, 228, 231, 0.7)'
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
    <NumberFlow
      value={normalized}
      locales={TOOLBAR_NUMBER_LOCALES}
      format={toolbarCurrencyFormat(currency)}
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
  const fmt = new Intl.NumberFormat('en-HK', {
    style: 'currency',
    currency,
    minimumFractionDigits: KPI_MONEY_FMT.minimumFractionDigits,
    maximumFractionDigits: maxFD,
  })
  if (!fadeFractional) {
    return <span className={leadingToneClassName}>{fmt.format(normalized)}</span>
  }
  const formatted = fmt.format(normalized)
  const parts = fmt.formatToParts(normalized)
  const decIdx = parts.findIndex((p) => p.type === 'decimal')
  let head: string
  let tail: string
  if (decIdx !== -1) {
    head = parts
      .slice(0, decIdx)
      .map((p) => p.value)
      .join('')
    tail = parts
      .slice(decIdx)
      .map((p) => p.value)
      .join('')
  } else {
    const lastDot = formatted.lastIndexOf('.')
    const lastComma = formatted.lastIndexOf(',')
    const sep = Math.max(lastDot, lastComma)
    if (sep > 0 && sep < formatted.length - 1) {
      head = formatted.slice(0, sep)
      tail = formatted.slice(sep)
    } else {
      return <span className={leadingToneClassName}>{formatted}</span>
    }
  }
  const tailClass = leadingToneClassName
    ? cn(leadingToneClassName, 'opacity-50')
    : 'text-foreground/50'
  return (
    <span className="whitespace-nowrap tabular-nums">
      <span className={leadingToneClassName}>{head}</span>
      <span className={tailClass}>{tail}</span>
    </span>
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

function peakFieldInCashFlow(
  byPeriod: Map<string, CashFlowItem>,
  field: 'income' | 'expense'
): number {
  let peak = 0
  for (const c of byPeriod.values()) {
    const v = field === 'income' ? (c.income ?? 0) : (c.expense ?? 0)
    if (v > peak) peak = v
  }
  return Math.max(peak, 1e-9)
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
  tickRatio: number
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
      const peakMonth = by.size > 0 ? peakFieldInCashFlow(by, 'income') : Math.max(cur, 1e-9)
      return {
        amount: cur,
        mom: momCompare(cur, pri, false),
        tickRatio: clamp01(cur / peakMonth),
        title,
        compareSuffix,
      }
    }
  }

  if (by.size === 0) {
    return { amount: 0, mom: { mode: 'dash' }, tickRatio: 0, title, compareSuffix }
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

  const peakMonth = peakFieldInCashFlow(by, 'income')
  const nM = Math.max(1, currentPeriods.length)
  const tickRatio = clamp01(amount / (nM * peakMonth))

  return { amount, mom, tickRatio, title, compareSuffix }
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

/**
 * Assets vs liabilities share of (assets + liabilities) from Quant net_worth — emerald / red ticks, no needle.
 */
function KpiBalanceALStrip({ assets, liabilities }: { assets: number; liabilities: number }) {
  const ta = Number.isFinite(assets) ? Math.max(0, assets) : 0
  const tl = Number.isFinite(liabilities) ? Math.max(0, liabilities) : 0
  const gross = ta + tl
  const greenThrough =
    gross > 0 ? Math.min(KPI_TICKS, Math.max(0, Math.round((ta / gross) * KPI_TICKS))) : 0
  const pctAssets = gross > 0 ? Math.round((ta / gross) * 100) : 0
  const tickWidth = 2
  const tickGap = 2
  const tickHeight = 8
  const svgWidth = KPI_TICKS * tickWidth + (KPI_TICKS - 1) * tickGap
  const svgHeight = tickHeight
  return (
    <div
      className="flex w-full py-1"
      role="img"
      aria-label={`Assets about ${pctAssets} percent of assets plus liabilities (Quant net worth)`}
    >
      <svg
        width={svgWidth}
        height={svgHeight}
        viewBox={`0 0 ${svgWidth} ${svgHeight}`}
        className="block max-w-full shrink-0 overflow-visible"
        aria-hidden="true"
        focusable="false"
      >
        {KPI_TICK_INDICES.map((tick) => (
          <rect
            key={`bal-al-${tick}`}
            x={tick * (tickWidth + tickGap)}
            y={0}
            width={tickWidth}
            height={tickHeight}
            rx={1}
            fill={
              gross <= 0
                ? KPI_BALANCE_EMPTY_FILL
                : tick < greenThrough
                  ? KPI_BALANCE_ASSET_FILL
                  : KPI_BALANCE_LIABILITY_FILL
            }
            shapeRendering="geometricPrecision"
          />
        ))}
      </svg>
    </div>
  )
}

/** Horizontal tick-strip (discrete progress); optional `flat` = uniform segment height (no needle bump). */
function KpiTickStrip({ ratio, flat = false }: { ratio: number; flat?: boolean }) {
  const r = Number.isFinite(ratio) ? Math.min(1, Math.max(0, ratio)) : 0
  const filled = Math.round(r * KPI_TICKS)
  const needleIdx = filled <= 0 ? 0 : Math.min(KPI_TICKS - 1, filled - 1)
  const svgHeight = flat ? KPI_TICK_HEIGHT : KPI_TICK_SVG_HEIGHT
  return (
    <div
      className={cn('flex w-full', flat ? 'items-center py-0' : 'items-end py-1')}
      role="img"
      aria-label={`About ${(r * 100).toFixed(0)} percent; ${filled} filled segments${flat ? '' : `, marker on segment ${needleIdx + 1}`}`}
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
              fill={tick < filled ? tickFillColor(tick, filled) : KPI_TICK_EMPTY_FILL}
              shapeRendering="geometricPrecision"
            />
          )
        })}
      </svg>
    </div>
  )
}

/** 固定支出 → 日常开支 → 意外支出 → 未选 tag：与预算 API / BUSINESS_TAG_FALLBACK 一致，已用金额合计. */
function tagSpentBreakdownFromItems(
  items: BudgetComparisonItem[]
): readonly [number, number, number, number] {
  const tagRows = items.filter((i) => i.scope_type === 'tag')
  const byLong = new Map<string, number>()
  for (const row of tagRows) {
    const raw = (row.scope_value ?? row.category_name)?.trim()
    if (!raw) continue
    const long = longBusinessTagLabel(raw)
    byLong.set(long, (byLong.get(long) ?? 0) + row.spent)
  }
  return [
    byLong.get(BUSINESS_TAG_FALLBACK[0]) ?? 0,
    byLong.get(BUSINESS_TAG_FALLBACK[1]) ?? 0,
    byLong.get(BUSINESS_TAG_FALLBACK[2]) ?? 0,
    items
      .filter((i) => i.scope_type === 'total' && i.category_name === 'Unbudgeted')
      .reduce((sum, row) => sum + row.spent, 0),
  ] as const
}

/** Split `totalUnits` into integer counts proportional to weights (largest remainder). */
function allocateDiscreteShares(totalUnits: number, weights: readonly number[]): number[] {
  const wSum = weights.reduce((a, b) => a + b, 0)
  if (totalUnits <= 0 || wSum <= 0) return weights.map(() => 0)
  const exact = weights.map((w) => (w / wSum) * totalUnits)
  const floors = exact.map((x) => Math.floor(x))
  const rem = totalUnits - floors.reduce((a, b) => a + b, 0)
  const order = exact
    .map((_, i) => i)
    .sort((i, j) => exact[j] - Math.floor(exact[j]) - (exact[i] - Math.floor(exact[i])))
  const out = [...floors]
  for (let k = 0; k < rem; k++) out[order[k]]++
  return out
}

/** 已用刻度按 tag 拆分上色（顺序同 BUSINESS_TAG_FALLBACK）；未选 tag 用灰色. */
const EXPENSE_TAG_TICK_COLORS = ['#eab308', '#059669', '#dc2626', '#a1a1aa'] as const // 固定 / 日常 / 意外 / 未选 tag

function KpiExpenseTagTickStrip({
  utilizationRatio,
  tagSpents,
  flat = false,
}: {
  utilizationRatio: number
  tagSpents: readonly [number, number, number, number]
  flat?: boolean
}) {
  const r = Number.isFinite(utilizationRatio) ? Math.min(1, Math.max(0, utilizationRatio)) : 0
  const filled = Math.round(r * KPI_TICKS)
  const needleIdx = filled <= 0 ? 0 : Math.min(KPI_TICKS - 1, filled - 1)
  const svgHeight = flat ? KPI_TICK_HEIGHT : KPI_TICK_SVG_HEIGHT
  const sumSpent = tagSpents[0] + tagSpents[1] + tagSpents[2] + tagSpents[3]
  const counts = filled > 0 && sumSpent > 0 ? allocateDiscreteShares(filled, tagSpents) : null
  const cum0 = 0
  const cum1 = counts ? cum0 + counts[0] : 0
  const cum2 = counts ? cum1 + counts[1] : 0

  const tagIndexForFilledSlot = (i: number): number => {
    if (!counts) return 0
    if (i < cum1) return 0
    if (i < cum2) return 1
    const cum3 = cum2 + counts[2]
    if (i < cum3) return 2
    return 3
  }

  const ariaLabel =
    filled > 0 && sumSpent > 0
      ? `Budget used about ${(r * 100).toFixed(0)} percent. Share of tag spending: ${[
          ...BUSINESS_TAG_FALLBACK,
          '未选 tag',
        ]
          .map((label, idx) => `${label} ${((tagSpents[idx] / sumSpent) * 100).toFixed(0)} percent`)
          .join(', ')}`
      : `About ${(r * 100).toFixed(0)} percent used; ${filled} filled segments`

  return (
    <div
      className={cn('flex w-full', flat ? 'items-center py-0' : 'items-end py-1')}
      role="img"
      aria-label={ariaLabel}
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
          const height = flat || tick !== needleIdx ? KPI_TICK_HEIGHT : KPI_TICK_NEEDLE_HEIGHT
          const fill =
            tick >= filled
              ? KPI_TICK_EMPTY_FILL
              : counts && sumSpent > 0
                ? EXPENSE_TAG_TICK_COLORS[tagIndexForFilledSlot(tick)]
                : tickFillColor(tick, filled)
          return (
            <rect
              key={`kpi-exp-tag-${tick}`}
              x={tick * (KPI_TICK_WIDTH + KPI_TICK_GAP)}
              y={svgHeight - height}
              width={KPI_TICK_WIDTH}
              height={height}
              rx={KPI_TICK_WIDTH / 2}
              ry={KPI_TICK_WIDTH / 2}
              fill={fill}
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

function aggregatePiggyKpi(banks: PiggyBank[] | undefined): {
  savingsTotal: number
  savingsTargetTotal: number
  tickPiggy: number
} {
  const list = banks ?? []
  const savingsTotal = list.reduce((sum, pb) => sum + pb.current_amount, 0)
  const savingsTargetTotal = list.reduce((sum, pb) => {
    const t = pb.target_amount
    if (t == null || !Number.isFinite(t) || t <= 0) return sum
    return sum + t
  }, 0)
  const pctSamples = list
    .map((pb) => pb.percentage)
    .filter((p): p is number => p != null && Number.isFinite(p))
  const tickPiggy =
    pctSamples.length > 0 ? pctSamples.reduce((a, b) => a + b, 0) / pctSamples.length / 100 : 0
  return { savingsTotal, savingsTargetTotal, tickPiggy }
}

function expenseBudgetStrip(
  tagBudgetComparison: BudgetComparisonResponse | null | undefined,
  baseCurrency: string,
  gaugeRatio: number,
  expenseBarRatio: number
): {
  tickExpense: number
  expenseBudgetLine: { spent: number; budget: number; currency: string } | undefined
} {
  const tb = tagBudgetComparison?.total_budget ?? 0
  const ts = tagBudgetComparison?.total_spent ?? 0
  const tagBudgetCurrency =
    tagBudgetComparison?.items?.find((i) => i.scope_type === 'tag')?.currency ?? baseCurrency

  if (tagBudgetComparison && tb > 0) {
    return {
      tickExpense: clamp01(ts / tb),
      expenseBudgetLine: {
        spent: ts,
        budget: tb,
        currency: tagBudgetCurrency,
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
  expenseBudgetLine: { spent: number; budget: number; currency: string } | undefined
  expenseTagSpents: readonly [number, number, number, number] | null
}

export function buildExpenseKpiBlock(
  report: QuantReport | null | undefined,
  tagBudgetComparison: BudgetComparisonResponse | null | undefined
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
  const baseCurrency = nw?.base_currency ?? 'HKD'
  const maxExp = exp6.length ? Math.max(...exp6, 1e-9) : 1
  const gaugeRatio = expense / maxExp
  const expenseHi = exp6.length ? Math.max(...exp6, expense, 1e-9) : Math.max(expense, 1e-9)
  const expenseBarRatio = expenseHi > 0 ? expense / expenseHi : 0
  const { tickExpense, expenseBudgetLine } = expenseBudgetStrip(
    tagBudgetComparison,
    baseCurrency,
    gaugeRatio,
    expenseBarRatio
  )
  const expenseTagSpents =
    tagBudgetComparison && (tagBudgetComparison.total_budget ?? 0) > 0
      ? tagSpentBreakdownFromItems(tagBudgetComparison.items ?? [])
      : null
  return {
    currency: baseCurrency,
    amount: expense,
    momExpense,
    tickExpense,
    expenseBudgetLine,
    expenseTagSpents,
  }
}

function daysInCurrentMonth(): number {
  const d = new Date()
  return new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate()
}

/** One calendar day’s even share of the monthly tag budget (daily budget pace). */
function toolbarDailyBudgetFromMonth(monthBudget: number): number {
  if (!(monthBudget > 0)) return 0
  const dim = daysInCurrentMonth()
  if (dim <= 0) return 0
  return monthBudget / dim
}

function toolbarTodayVsDailyBudgetRatio(
  todaySpent: number | null | undefined,
  monthBudget: number
): number {
  if (!(monthBudget > 0) || todaySpent == null || !Number.isFinite(todaySpent)) {
    return 0
  }
  const daily = toolbarDailyBudgetFromMonth(monthBudget)
  if (!(daily > 0)) return 0
  return Math.min(1, Math.max(0, todaySpent / daily))
}

/**
 * Donut ring: **today spent** vs **daily budget pace** (monthly tag budget ÷ days in month). Swiss gray arc on zinc track.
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
      ? formatCurrency(todaySpent, currency, KPI_MONEY_FMT)
      : '—'
  const dailyLabel =
    dailyBudgetAmount > 0 ? formatCurrency(dailyBudgetAmount, currency, KPI_MONEY_FMT) : '—'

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
  const monthBudget = block.expenseBudgetLine?.budget ?? 0
  const dailyBudgetAmount = toolbarDailyBudgetFromMonth(monthBudget)
  const todayRingRatio = toolbarTodayVsDailyBudgetRatio(todaySpent, monthBudget)

  return (
    <NumberFlowGroup>
      <div
        className={cn(
          'flex h-10 max-w-full items-center gap-3 overflow-hidden font-sans text-[13px] font-normal tracking-[-0.01em]',
          className
        )}
      >
        <div className="flex min-w-0 shrink-0 items-center gap-2">
          <span className="shrink-0 text-[11px] leading-none text-muted-foreground">
            {todayLabel}
          </span>
          <span className="shrink-0 text-foreground">
            {todaySpent != null && Number.isFinite(todaySpent) ? (
              <ToolbarMoneyFlow amount={todaySpent} currency={spendDayCurr} />
            ) : (
              <span className="text-muted-foreground">—</span>
            )}
          </span>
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
          <div className="min-w-0 flex-1">
            {block.expenseTagSpents ? (
              <KpiExpenseTagTickStrip
                utilizationRatio={block.tickExpense}
                tagSpents={block.expenseTagSpents}
                flat
              />
            ) : (
              <KpiTickStrip ratio={block.tickExpense} flat />
            )}
          </div>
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
      <TabsList className="relative flex h-10 overflow-hidden rounded-[12px] border-0 bg-[#F7F7F7] p-1 shadow-[0_1px_2px_rgba(0,0,0,0.018),0_3px_8px_rgba(0,0,0,0.018)]">
        <span
          aria-hidden
          className="pointer-events-none absolute inset-y-1 left-1 w-20 rounded-lg bg-white shadow-[0_1px_2px_rgba(0,0,0,0.03),0_5px_12px_rgba(0,0,0,0.03)] transition-transform duration-200 ease-[cubic-bezier(0.2,0,0,1)]"
          style={{ transform: `translateX(${activeIndex * 5}rem)` }}
        />
        <TabsTrigger
          value="month"
          aria-label="Monthly"
          className="relative z-10 min-h-8 min-w-20 rounded-lg px-3 text-[12px] font-normal text-zinc-500 transition-colors duration-200 ease-[cubic-bezier(0.2,0,0,1)] data-[state=active]:bg-transparent data-[state=active]:text-zinc-900 data-[state=active]:shadow-none"
        >
          Month
        </TabsTrigger>
        <TabsTrigger
          value="quarter"
          aria-label="Quarterly"
          className="relative z-10 min-h-8 min-w-20 rounded-lg px-3 text-[12px] font-normal text-zinc-500 transition-colors duration-200 ease-[cubic-bezier(0.2,0,0,1)] data-[state=active]:bg-transparent data-[state=active]:text-zinc-900 data-[state=active]:shadow-none"
        >
          Quarter
        </TabsTrigger>
        <TabsTrigger
          value="year"
          aria-label="Yearly"
          className="relative z-10 min-h-8 min-w-20 rounded-lg px-3 text-[12px] font-normal text-zinc-500 transition-colors duration-200 ease-[cubic-bezier(0.2,0,0,1)] data-[state=active]:bg-transparent data-[state=active]:text-zinc-900 data-[state=active]:shadow-none"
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
    <div className="flex h-10 w-[13.5rem] items-center justify-end gap-0.5 text-[12px] font-normal text-zinc-700">
      <div className="size-10 shrink-0">
        <button
          type="button"
          aria-label="Return to current period"
          className={cn(
            'group inline-flex size-10 items-center justify-center rounded-full text-zinc-400 transition-[opacity,transform] active:scale-[0.96]',
            showReturnToCurrent ? 'opacity-100' : 'pointer-events-none opacity-0'
          )}
          onClick={() => onValueChange(new Date())}
          tabIndex={showReturnToCurrent ? undefined : -1}
        >
          <span className="inline-flex size-8 items-center justify-center rounded-full transition-[background-color,color] duration-150 ease-[cubic-bezier(0.2,0,0,1)] group-hover:bg-zinc-100 group-hover:text-zinc-900">
            <Undo2 className="size-3.5 shrink-0" strokeWidth={1.5} aria-hidden />
          </span>
        </button>
      </div>
      <button
        type="button"
        aria-label="Previous period"
        disabled={!canGoPrevious}
        className={cn(
          'group inline-flex size-10 shrink-0 items-center justify-center rounded-full transition-[transform] active:scale-[0.96]',
          canGoPrevious ? 'text-zinc-400' : 'cursor-default text-zinc-200'
        )}
        onClick={() => {
          if (canGoPrevious) onValueChange(previousPeriod)
        }}
      >
        <span
          className={cn(
            'inline-flex size-8 items-center justify-center rounded-full transition-[background-color,color] duration-150 ease-[cubic-bezier(0.2,0,0,1)]',
            canGoPrevious && 'group-hover:bg-zinc-100 group-hover:text-zinc-900'
          )}
        >
          <ChevronLeftIcon className="size-3.5" aria-hidden />
        </span>
      </button>
      <div className="flex h-8 w-[5.5rem] shrink-0 items-center justify-center px-1 text-sm">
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
          'group inline-flex size-10 shrink-0 items-center justify-center rounded-full transition-[transform] active:scale-[0.96]',
          canGoNext ? 'text-zinc-400' : 'cursor-default text-zinc-200'
        )}
        onClick={() => {
          if (canGoNext) onValueChange(nextPeriod)
        }}
      >
        <span
          className={cn(
            'inline-flex size-8 items-center justify-center rounded-full transition-[background-color,color] duration-150 ease-[cubic-bezier(0.2,0,0,1)]',
            canGoNext && 'group-hover:bg-zinc-100 group-hover:text-zinc-900'
          )}
        >
          <ChevronRightIcon className="size-3.5" aria-hidden />
        </span>
      </button>
    </div>
  )
}

export function OverviewKpiRow({
  report,
  isLoading,
  piggyBanks,
  kpiWindow,
  onKpiWindowChange,
  periodAnchorDate,
  onPeriodAnchorDateChange,
}: {
  report: QuantReport | null | undefined
  isLoading: boolean
  /** From GET /piggy-banks/list — drives Total savings KPI */
  piggyBanks?: PiggyBank[] | undefined
  kpiWindow: IncomeKpiWindow
  onKpiWindowChange: (window: IncomeKpiWindow) => void
  periodAnchorDate: Date
  onPeriodAnchorDateChange: (date: Date) => void
}) {
  const expenseBudgetQueryParams = useMemo(
    () => getExpenseKpiBudgetComparisonParams(kpiWindow, periodAnchorDate),
    [kpiWindow, periodAnchorDate]
  )
  const { data: expenseBudgetPayload, isLoading: expenseBudgetLoading } =
    useBudgetComparisonBudgetsComparisonGet({
      ...expenseBudgetQueryParams,
      scope_family: 'tag',
    })
  const tagBudgetComparison = expenseBudgetPayload as BudgetComparisonResponse | undefined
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
    const { savingsTotal, savingsTargetTotal, tickPiggy } = aggregatePiggyKpi(piggyBanks)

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

    const baseCurrency = nw?.base_currency ?? 'HKD'
    const expenseKpiStrip = buildExpenseKpiBlock(report, tagBudgetComparison)

    const totalAssets = nw?.total_assets ?? 0
    const totalLiabilities = nw?.total_liabilities ?? 0

    return {
      currency: baseCurrency,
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
      balanceALStrip: { assets: totalAssets, liabilities: totalLiabilities },
      tickIncome: incomeKpi.tickRatio,
      tickSavings:
        savingsTargetTotal > 0 ? clamp01(savingsTotal / savingsTargetTotal) : clamp01(tickPiggy),
      tickExpense: expenseKpiStrip.tickExpense,
      expenseBudgetLine: expenseKpiStrip.expenseBudgetLine,
      expenseTagSpents: expenseKpiStrip.expenseTagSpents,
    }
  }, [report, piggyBanks, tagBudgetComparison, kpiWindow, periodAnchorDate])

  if (isLoading) {
    return (
      <div className="flex flex-col gap-5">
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
        <div className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Card
              key={`kpi-sk-${i}`}
              className="rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]"
            >
              <div className="flex flex-col">
                <div className="flex h-[29px] items-center px-1 pb-0 pt-0">
                  <Skeleton className="h-3 w-24 rounded-md bg-zinc-200/80" />
                </div>
                <Card className="rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.025),0_5px_14px_rgba(0,0,0,0.03)] ring-1 ring-black/[0.02]">
                  <CardContent className="flex h-[130px] flex-col justify-between p-4">
                    <Skeleton className="h-20 w-full rounded-lg" />
                  </CardContent>
                </Card>
              </div>
            </Card>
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
      alStrip: model.balanceALStrip,
    },
    {
      title: 'Total savings',
      amount: model.savings,
      mom: model.momSavings,
      tickRatio: model.tickSavings,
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
      tickRatio: model.tickIncome,
      compareSuffix: model.incomeCompareSuffix,
    },
    {
      title: model.expenseTitle,
      amount: model.expense,
      mom: model.momExpense,
      tickRatio: model.tickExpense,
      budgetLine: model.expenseBudgetLine,
      compareSuffix: model.expenseCompareSuffix,
      isBudgetLoading: expenseBudgetLoading,
    },
  ] as const

  const kpiShellClass =
    'rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]'

  return (
    <div className="flex flex-col gap-5">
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
      <div className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map((c) => {
          const body = (
            <div className="flex flex-col">
              <span
                className={cn(
                  'inline-flex h-[29px] w-full items-center px-1 pb-0 pt-0 text-xs font-normal text-muted-foreground'
                )}
              >
                <span className="min-w-0 truncate">{c.title}</span>
              </span>
              <Card className="relative overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.025),0_5px_14px_rgba(0,0,0,0.03)] ring-1 ring-black/[0.02]">
                <CardContent className="flex h-[130px] flex-col justify-between p-4">
                  <p className="text-4xl font-light tabular-nums tracking-tight text-foreground">
                    <KpiCurrencyParts amount={c.amount} currency={model.currency} fadeFractional />
                  </p>
                  <div className="mt-4 flex flex-col gap-2">
                    {'alStrip' in c && c.alStrip ? (
                      <div className="flex min-w-0 flex-row items-end gap-3">
                        <div className="min-w-0 flex-1">
                          <KpiBalanceALStrip
                            assets={c.alStrip.assets}
                            liabilities={c.alStrip.liabilities}
                          />
                        </div>
                        <p className="flex shrink-0 flex-nowrap items-baseline gap-x-1 text-xs font-normal tabular-nums">
                          <span className="shrink-0">
                            <KpiCurrencyParts
                              amount={c.alStrip.assets}
                              currency={model.currency}
                              leadingToneClassName="text-emerald-600"
                            />
                          </span>
                          <span className="shrink-0 text-muted-foreground">/</span>
                          <span className={cn('shrink-0', KPI_LIABILITY_TEXT)}>
                            <KpiCurrencyParts
                              amount={c.alStrip.liabilities}
                              currency={model.currency}
                              leadingToneClassName={KPI_LIABILITY_TEXT}
                            />
                          </span>
                        </p>
                      </div>
                    ) : 'isBudgetLoading' in c && c.isBudgetLoading ? (
                      <div className="flex min-w-0 flex-row items-end gap-3">
                        <div className="min-w-0 flex-1">
                          <Skeleton className="h-2 w-full rounded-full bg-zinc-100" />
                        </div>
                        <Skeleton className="h-4 w-28 shrink-0 rounded-md bg-zinc-100" />
                      </div>
                    ) : 'budgetLine' in c && c.budgetLine ? (
                      <div className="flex min-w-0 flex-row items-end gap-3">
                        <div className="min-w-0 flex-1">
                          {model.expenseTagSpents ? (
                            <KpiExpenseTagTickStrip
                              utilizationRatio={'tickRatio' in c ? c.tickRatio : 0}
                              tagSpents={model.expenseTagSpents}
                            />
                          ) : (
                            <KpiTickStrip ratio={'tickRatio' in c ? c.tickRatio : 0} />
                          )}
                        </div>
                        <p className="flex shrink-0 flex-nowrap items-baseline gap-x-1 text-xs font-normal tabular-nums">
                          <span className="shrink-0 text-foreground">
                            <KpiCurrencyParts
                              amount={c.budgetLine.spent}
                              currency={c.budgetLine.currency}
                            />
                          </span>
                          <span className="shrink-0 text-foreground/45">/</span>
                          <span className="text-foreground/55">
                            <KpiCurrencyParts
                              amount={c.budgetLine.budget}
                              currency={c.budgetLine.currency}
                              leadingToneClassName="text-foreground/55"
                            />
                          </span>
                        </p>
                      </div>
                    ) : 'savingsDetail' in c && c.savingsDetail ? (
                      <div className="flex min-w-0 flex-row items-end gap-3">
                        <div className="min-w-0 flex-1">
                          <KpiTickStrip ratio={'tickRatio' in c ? c.tickRatio : 0} />
                        </div>
                        <p className="flex shrink-0 flex-nowrap items-baseline gap-x-1 text-xs font-normal tabular-nums">
                          <span className="shrink-0 text-foreground">
                            <KpiCurrencyParts
                              amount={c.savingsDetail.saved}
                              currency={c.savingsDetail.currency}
                            />
                          </span>
                          <span className="shrink-0 text-foreground/45">/</span>
                          <span className="text-foreground/55">
                            <KpiCurrencyParts
                              amount={c.savingsDetail.goal}
                              currency={c.savingsDetail.currency}
                              leadingToneClassName="text-foreground/55"
                            />
                          </span>
                        </p>
                      </div>
                    ) : (
                      <KpiTickStrip ratio={'tickRatio' in c ? c.tickRatio : 0} />
                    )}
                    <p className="flex flex-wrap items-center gap-x-1 py-1 text-xs font-normal tabular-nums">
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
                  </div>
                </CardContent>
              </Card>
            </div>
          )

          return (
            <Card key={c.title} className={cn(kpiShellClass, 'relative pb-1.5')}>
              {body}
            </Card>
          )
        })}
      </div>
    </div>
  )
}
