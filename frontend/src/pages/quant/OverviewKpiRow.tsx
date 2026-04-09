import NumberFlow, { type Format, NumberFlowGroup } from '@number-flow/react'
import type { PiggyBank } from '@/components/savings'
import { Card, CardContent } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { cn, formatCurrency } from '@/lib/utils'
import type { BudgetComparisonItem } from '@/shared/api/generated/model/budgetComparisonItem'
import type { BudgetComparisonResponse } from '@/shared/api/generated/model/budgetComparisonResponse'
import type { QuantReport } from '@/shared/api/types'
import { BUSINESS_TAG_FALLBACK, longBusinessTagLabel } from '@/shared/businessTags'
import { ArrowDownIcon, ArrowUpIcon } from '@radix-ui/react-icons'
import { useMemo } from 'react'

const KPI_TICKS = 40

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
const KPI_LIABILITY_BAR = 'bg-red-600'
const KPI_LIABILITY_TEXT = 'text-red-600'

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
  let decIdx = parts.findIndex((p) => p.type === 'decimal')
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
  const sentiment: 'up' | 'down' = invertTrend
    ? direction === 'up'
      ? 'down'
      : 'up'
    : direction
  return {
    mode: 'trend',
    direction,
    sentiment,
    pct: Math.abs(raw).toFixed(2),
  }
}

function KpiMomRow({
  mom,
  compact = false,
  animatePct = false,
}: {
  mom: MomDisplay
  compact?: boolean
  /** When true (toolbar), match `TransactionList` NumberFlow digit transitions. */
  animatePct?: boolean
}) {
  const iconCls = compact ? 'h-2.5 w-2.5' : 'h-3 w-3'
  const suffix = compact ? ' MoM' : ' vs last month'
  if (mom.mode === 'dash') {
    return <span className="text-muted-foreground">{compact ? '— MoM' : '— vs last month'}</span>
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

function tickFillClass(filledIndex: number, filledCount: number): string {
  if (filledCount <= 0) return ''
  const t = filledIndex / Math.max(filledCount - 1, 1)
  if (t < 0.35) return 'bg-[#5a9a88]'
  if (t < 0.7) return 'bg-[#6dad95]'
  return 'bg-[#77bba6]'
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
  return (
    <div
      className="flex w-full flex-nowrap gap-[2px] py-1"
      role="img"
      aria-label={`Assets about ${pctAssets} percent of assets plus liabilities (Quant net worth)`}
    >
      {Array.from({ length: KPI_TICKS }, (_, i) => (
        <span
          key={`bal-al-${i}`}
          className={cn(
            'h-2 shrink-0 self-end rounded-full w-[2px]',
            gross <= 0 ? 'bg-zinc-200/70' : i < greenThrough ? 'bg-emerald-600' : KPI_LIABILITY_BAR
          )}
        />
      ))}
    </div>
  )
}

/** Horizontal tick-strip (discrete progress); optional `flat` = uniform segment height (no needle bump). */
function KpiTickStrip({ ratio, flat = false }: { ratio: number; flat?: boolean }) {
  const r = Number.isFinite(ratio) ? Math.min(1, Math.max(0, ratio)) : 0
  const filled = Math.round(r * KPI_TICKS)
  const needleIdx = filled <= 0 ? 0 : Math.min(KPI_TICKS - 1, filled - 1)
  return (
    <div
      className={cn('flex w-full flex-nowrap gap-[2px]', flat ? 'items-center py-0' : 'items-end py-1')}
      role="img"
      aria-label={`About ${(r * 100).toFixed(0)} percent; ${filled} filled segments${flat ? '' : `, marker on segment ${needleIdx + 1}`}`}
    >
      {Array.from({ length: KPI_TICKS }, (_, i) => (
        <span
          key={`kpi-tick-${i}`}
          className={cn(
            'shrink-0 rounded-full w-[2px]',
            flat || i !== needleIdx ? 'h-2' : 'h-3.5 self-end',
            i < filled ? tickFillClass(i, filled) : 'bg-zinc-200/70'
          )}
        />
      ))}
    </div>
  )
}

/** 固定支出 → 日常开支 → 意外支出：与预算 API / BUSINESS_TAG_FALLBACK 一致，已用金额合计. */
function tagSpentTripleFromItems(items: BudgetComparisonItem[]): readonly [number, number, number] {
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
  ] as const
}

/** Split `totalUnits` into integer counts proportional to weights (largest remainder). */
function allocateDiscreteShares(totalUnits: number, weights: readonly number[]): number[] {
  const wSum = weights.reduce((a, b) => a + b, 0)
  if (totalUnits <= 0 || wSum <= 0) return weights.map(() => 0)
  const exact = weights.map((w) => (w / wSum) * totalUnits)
  const floors = exact.map((x) => Math.floor(x))
  let rem = totalUnits - floors.reduce((a, b) => a + b, 0)
  const order = exact
    .map((_, i) => i)
    .sort((i, j) => exact[j] - Math.floor(exact[j]) - (exact[i] - Math.floor(exact[i])))
  const out = [...floors]
  for (let k = 0; k < rem; k++) out[order[k]]++
  return out
}

/** 已用刻度按 tag 拆分上色（顺序同 BUSINESS_TAG_FALLBACK）；无分类数据时退回单色渐变条. */
const EXPENSE_TAG_TICK_COLORS = ['bg-yellow-500', 'bg-emerald-600', 'bg-red-600'] as const // 固定 / 日常 / 意外

function KpiExpenseTagTickStrip({
  utilizationRatio,
  tagSpents,
  flat = false,
}: {
  utilizationRatio: number
  tagSpents: readonly [number, number, number]
  flat?: boolean
}) {
  const r = Number.isFinite(utilizationRatio) ? Math.min(1, Math.max(0, utilizationRatio)) : 0
  const filled = Math.round(r * KPI_TICKS)
  const needleIdx = filled <= 0 ? 0 : Math.min(KPI_TICKS - 1, filled - 1)
  const sumSpent = tagSpents[0] + tagSpents[1] + tagSpents[2]
  const counts =
    filled > 0 && sumSpent > 0 ? allocateDiscreteShares(filled, tagSpents) : null
  const cum0 = 0
  const cum1 = counts ? cum0 + counts[0] : 0
  const cum2 = counts ? cum1 + counts[1] : 0

  const tagIndexForFilledSlot = (i: number): number => {
    if (!counts) return 0
    if (i < cum1) return 0
    if (i < cum2) return 1
    return 2
  }

  const ariaLabel =
    filled > 0 && sumSpent > 0
      ? `Budget used about ${(r * 100).toFixed(0)} percent. Share of tag spending: ${BUSINESS_TAG_FALLBACK.map(
          (label, idx) => `${label} ${((tagSpents[idx] / sumSpent) * 100).toFixed(0)} percent`
        ).join(', ')}`
      : `About ${(r * 100).toFixed(0)} percent used; ${filled} filled segments`

  return (
    <div
      className={cn('flex w-full flex-nowrap gap-[2px]', flat ? 'items-center py-0' : 'items-end py-1')}
      role="img"
      aria-label={ariaLabel}
    >
      {Array.from({ length: KPI_TICKS }, (_, i) => {
        const fillCls =
          i >= filled
            ? 'bg-zinc-200/70'
            : counts && sumSpent > 0
              ? EXPENSE_TAG_TICK_COLORS[tagIndexForFilledSlot(i)]
              : tickFillClass(i, filled)
        return (
          <span
            key={`kpi-exp-tag-${i}`}
            className={cn(
              'shrink-0 rounded-full w-[2px]',
              flat || i !== needleIdx ? 'h-2' : 'h-3.5 self-end',
              fillCls
            )}
          />
        )
      })}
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
  expenseTagSpents: readonly [number, number, number] | null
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
  const expense = last?.expense ?? metrics?.avg_monthly_expense ?? 0
  const prevExpense = prev?.expense
  const mtd = metrics?.expense_mtd_month
  const curMtd = mtd?.current_mtd_expense
  const priMtd = mtd?.prior_mtd_expense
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
      ? tagSpentTripleFromItems(tagBudgetComparison.items ?? [])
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
    dailyBudgetAmount > 0
      ? formatCurrency(dailyBudgetAmount, currency, KPI_MONEY_FMT)
      : '—'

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
          <span className="shrink-0 text-[11px] leading-none text-muted-foreground">{todayLabel}</span>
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
          <span className="shrink-0 text-[11px] leading-none text-muted-foreground">{monthlyLabel}</span>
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

export function OverviewKpiRow({
  report,
  isLoading,
  piggyBanks,
  tagBudgetComparison,
}: {
  report: QuantReport | null | undefined
  isLoading: boolean
  /** From GET /piggy-banks/list — drives Total savings KPI */
  piggyBanks?: PiggyBank[] | undefined
  /** Tag-scoped month comparison — drives Monthly expenses budget strip + caption */
  tagBudgetComparison?: BudgetComparisonResponse | null | undefined
}) {
  const model = useMemo(() => {
    const metrics = report?.metrics
    const nw = metrics?.net_worth
    const cf = [...(metrics?.cash_flow ?? [])].sort((a, b) => a.period.localeCompare(b.period))
    const snaps = [...(metrics?.monthly_snapshots ?? [])].sort((a, b) =>
      a.month.localeCompare(b.month)
    )
    const last = cf[cf.length - 1]
    const prev = cf[cf.length - 2]
    const inc6 = cf.slice(-6).map((c) => c.income)
    const { savingsTotal, savingsTargetTotal, tickPiggy } = aggregatePiggyKpi(piggyBanks)

    const balance = nw?.net_worth ?? 0
    const income = last?.income ?? metrics?.avg_monthly_income ?? 0

    const prevIncome = prev?.income
    const prevSnap = snaps[snaps.length - 2]?.net_worth

    const momBalance = momCompare(balance, prevSnap, false)
    const momIncome = momCompare(income, prevIncome, false)
    const momSavings: MomDisplay = { mode: 'dash' }

    const incomeHi = inc6.length ? Math.max(...inc6, income, 1e-9) : Math.max(income, 1e-9)
    const incomeRatio = incomeHi > 0 ? income / incomeHi : 0

    const baseCurrency = nw?.base_currency ?? 'HKD'
    const expenseKpi = buildExpenseKpiBlock(report, tagBudgetComparison)

    const totalAssets = nw?.total_assets ?? 0
    const totalLiabilities = nw?.total_liabilities ?? 0

    return {
      currency: baseCurrency,
      balance,
      income,
      expense: expenseKpi.amount,
      savings: savingsTotal,
      savingsTargetTotal,
      momBalance,
      momIncome,
      momExpense: expenseKpi.momExpense,
      momSavings,
      balanceALStrip: { assets: totalAssets, liabilities: totalLiabilities },
      tickIncome: clamp01(incomeRatio),
      tickSavings:
        savingsTargetTotal > 0
          ? clamp01(savingsTotal / savingsTargetTotal)
          : clamp01(tickPiggy),
      tickExpense: expenseKpi.tickExpense,
      expenseBudgetLine: expenseKpi.expenseBudgetLine,
      expenseTagSpents: expenseKpi.expenseTagSpents,
    }
  }, [report, piggyBanks, tagBudgetComparison])

  if (isLoading) {
    return (
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <Card
            key={`kpi-sk-${i}`}
            className="border-zinc-200/50 bg-[#F3F4F3] px-1.5 pb-1.5 pt-0 text-left shadow-none"
          >
            <div className="flex flex-col">
              <div className="flex h-[29px] items-center px-1 pb-0 pt-0">
                <Skeleton className="h-3 w-24 rounded-md bg-zinc-200/80" />
              </div>
              <Card className="border-zinc-200/80 bg-white shadow-sm">
                <CardContent className="flex h-[130px] flex-col justify-between p-4">
                  <Skeleton className="h-20 w-full rounded-lg" />
                </CardContent>
              </Card>
            </div>
          </Card>
        ))}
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
      title: 'Monthly income',
      amount: model.income,
      mom: model.momIncome,
      tickRatio: model.tickIncome,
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
      title: 'Monthly expenses',
      amount: model.expense,
      mom: model.momExpense,
      tickRatio: model.tickExpense,
      budgetLine: model.expenseBudgetLine,
    },
  ] as const

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {cards.map((c) => (
        <Card
          key={c.title}
          className="border-zinc-200/50 bg-[#F3F4F3] px-1.5 pb-1.5 pt-0 text-left shadow-none"
        >
          <div className="flex flex-col">
            <span className="inline-flex h-[29px] w-full items-center px-1 pb-0 pt-0 text-xs font-normal text-muted-foreground">
              {c.title}
            </span>
            <Card className="overflow-hidden border-zinc-200/80 bg-white shadow-sm">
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
                            c.savingsDetail.pct >= 100
                              ? 'text-emerald-600'
                              : 'text-foreground'
                          )}
                        >
                          {c.savingsDetail.pct.toFixed(1)}%
                        </span>
                        <span className="text-muted-foreground">
                          {c.savingsDetail.pct >= 100 ? ' complete' : ' toward goal'}
                        </span>
                      </>
                    ) : (
                      <KpiMomRow mom={c.mom} />
                    )}
                  </p>
                </div>
              </CardContent>
            </Card>
          </div>
        </Card>
      ))}
    </div>
  )
}
