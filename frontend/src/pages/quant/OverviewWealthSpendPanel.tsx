import {
  BudgetCompositionStrip,
  createBudgetCompositionColorMap,
} from '@/components/budgeting/BudgetCompositionStrip'
import { MoneyParts, moneyDisplayString } from '@/components/common/MoneyParts'
import {
  NET_WORTH_DOWN_COLOR,
  NET_WORTH_UP_COLOR,
  NetWorthTrendChart,
} from '@/components/dashboard/NetWorthTrendChart'
import { formatPeriodRangeLabel } from '@/components/transactions/PeriodSelector'
import { useTransactionCategoryBreakdown } from '@/components/transactions/api'
import { splitCategoryPath } from '@/components/transactions/categoryUi'
import type { TransactionCategoryBreakdownItem } from '@/components/transactions/types'
import { MetricCard } from '@/components/ui/MetricCard'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import type { MonthlySnapshot } from '@/shared/api/generated/model/monthlySnapshot'
import type { QuantOverviewMetricComparison } from '@/shared/api/generated/model/quantOverviewMetricComparison'
import type { QuantOverviewPeriodResponse } from '@/shared/api/generated/model/quantOverviewPeriodResponse'
import type { ResilienceFloor } from '@/shared/api/generated/model/resilienceFloor'
import NumberFlow, { type Format } from '@number-flow/react'
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router'
import { OverviewRecentActivity } from './OverviewRecentActivity'
import { OverviewSectionTitle } from './OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'

const TOP_CATEGORY_COUNT = 5
const LEDGER_CATEGORY_PATH_SEP = ' / '
const SPEND_DELTA_LOCALES = 'en-HK'
const SPEND_DELTA_PERCENT_FORMAT: Format = {
  style: 'percent',
  maximumFractionDigits: 1,
  minimumFractionDigits: 0,
  signDisplay: 'never',
}
const MONEY_OPTIONS = {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
}

type SpendOverviewCategory = {
  key: string
  categoryPath: string
  amount: number
  iconKey?: string | null
}

export type WealthTrendMetric = 'net_worth' | 'cash' | 'expense' | 'income'

const TREND_METRIC_LABELS: Record<WealthTrendMetric, string> = {
  // biome-ignore lint/style/useNamingConvention: keyed by WealthTrendMetric values.
  net_worth: 'Net wealth',
  cash: 'Cash',
  expense: 'Expenses',
  income: 'Income',
}

export interface OverviewWealthSpendPanelProps {
  period: QuantOverviewPeriodResponse | null | undefined
  resilienceFloor?: ResilienceFloor | null
  isLoading: boolean
  baseCurrency: string
  startDate?: string
  endDate?: string
  timezone: string
  className?: string
}

export interface OverviewWealthTrendPanelProps {
  period: QuantOverviewPeriodResponse | null | undefined
  resilienceFloor?: ResilienceFloor | null
  isLoading: boolean
  baseCurrency?: string
  metric?: WealthTrendMetric
  showMetricToggle?: boolean
  className?: string
}

export interface OverviewSpendingPanelProps {
  period: QuantOverviewPeriodResponse | null | undefined
  startDate?: string
  endDate?: string
  isLoading: boolean
  baseCurrency?: string
  className?: string
}

function expenseTopLevelPathFromLedger(fullPath: string): string {
  const raw = fullPath.trim() || 'Uncategorized'
  const index = raw.indexOf(LEDGER_CATEGORY_PATH_SEP)
  if (index === -1) return raw
  return raw.slice(0, index).trim() || 'Uncategorized'
}

function iconLabelFromCategoryPath(path: string): string {
  const split = splitCategoryPath(path)
  if (!split) return path.trim() || 'Category'
  return split.child ?? split.parent
}

function categoriesFromBreakdownItems(
  items: TransactionCategoryBreakdownItem[] | null | undefined
): SpendOverviewCategory[] {
  if (!items?.length) return []
  const categories = new Map<string, SpendOverviewCategory>()
  for (const item of items) {
    const fullPath =
      item.category_path?.trim() ||
      item.category_name?.trim() ||
      item.category?.trim() ||
      'Uncategorized'
    const parent = expenseTopLevelPathFromLedger(fullPath)
    const key = `rollup:${parent}`
    const existing = categories.get(key)
    if (existing) {
      existing.amount += item.amount ?? 0
      if (!existing.iconKey && item.category_icon_key) {
        existing.iconKey = item.category_icon_key
      }
      continue
    }
    categories.set(key, {
      key,
      categoryPath: parent,
      amount: item.amount ?? 0,
      iconKey: item.category_icon_key ?? null,
    })
  }
  return [...categories.values()]
    .filter((row) => row.amount > 1e-9)
    .sort((left, right) => right.amount - left.amount)
    .slice(0, TOP_CATEGORY_COUNT)
}

function useSpendOverview({
  period,
  startDate,
  endDate,
}: {
  period: QuantOverviewPeriodResponse | null | undefined
  startDate?: string
  endDate?: string
}) {
  const hasRange = Boolean(startDate && endDate)
  const { data: categoryBreakdown } = useTransactionCategoryBreakdown({
    startDate,
    endDate,
    enabled: hasRange,
  })

  return useMemo(
    () => ({
      total: period?.expense.current ?? 0,
      categories: categoriesFromBreakdownItems(categoryBreakdown?.items),
    }),
    [period?.expense.current, categoryBreakdown?.items]
  )
}

function comparisonForMetric(
  period: QuantOverviewPeriodResponse,
  metric: WealthTrendMetric
): QuantOverviewMetricComparison {
  if (metric === 'net_worth') return period.net_worth
  if (metric === 'cash') return period.liquid_assets
  return period[metric]
}

function trendSeries(
  period: QuantOverviewPeriodResponse | null | undefined,
  metric: WealthTrendMetric
): MonthlySnapshot[] {
  if (!period) return []
  if (metric === 'net_worth') {
    return period.positions.map((point) => ({
      month: point.date,
      // biome-ignore lint/style/useNamingConvention: chart contract uses the generated field.
      net_worth: point.net_worth,
    }))
  }
  if (metric === 'cash') {
    if (period.positions.some((point) => point.liquid_assets == null)) return []
    return period.positions.map((point) => ({
      month: point.date,
      // biome-ignore lint/style/useNamingConvention: chart contract uses the generated field.
      net_worth: point.liquid_assets as number,
    }))
  }
  return period.flows.map((bucket) => ({
    month: bucket.end_date,
    // biome-ignore lint/style/useNamingConvention: chart contract uses the generated field.
    net_worth: bucket[metric],
  }))
}

function CategoryBreakdown({
  categories,
  baseCurrency,
}: {
  categories: SpendOverviewCategory[]
  baseCurrency: string
}) {
  const [highlightedKey, setHighlightedKey] = useState<string | null>(null)
  const segments = categories.map((row) => ({
    key: row.key,
    label: iconLabelFromCategoryPath(row.categoryPath),
    amount: row.amount,
  }))
  const colors = createBudgetCompositionColorMap(segments)

  return (
    <div className="vestry-type-small mt-3 min-w-0">
      <span className="font-medium text-foreground">Top categories</span>

      {segments.length > 0 ? (
        <>
          <BudgetCompositionStrip
            segments={segments}
            colors={colors}
            highlightedKey={highlightedKey}
            onHighlightedKeyChange={setHighlightedKey}
            ariaLabel="Top category spending composition"
            className="mt-3"
          />

          <ul className="mt-4 flex min-w-0 flex-col gap-2.5">
            {categories.map((row) => {
              const label = iconLabelFromCategoryPath(row.categoryPath)
              const active = highlightedKey === row.key
              const muted = highlightedKey !== null && !active
              return (
                <li
                  key={row.key}
                  className={cn(
                    'flex min-w-0 items-center gap-2 transition-opacity duration-150',
                    muted ? 'opacity-45' : 'opacity-100'
                  )}
                  onMouseEnter={() => setHighlightedKey(row.key)}
                  onMouseLeave={() => setHighlightedKey(null)}
                >
                  <span
                    className="size-2.5 shrink-0 rounded-[3px]"
                    style={{ backgroundColor: colors.get(row.key) }}
                    aria-hidden
                  />
                  <div className="flex min-w-0 flex-1 items-baseline justify-between gap-3">
                    <p className="min-w-0 truncate font-medium text-foreground">{label}</p>
                    <p className="shrink-0 tabular-nums text-muted-foreground">
                      <MoneyParts
                        amount={row.amount}
                        currency={baseCurrency}
                        options={MONEY_OPTIONS}
                        animated
                      />
                    </p>
                  </div>
                </li>
              )
            })}
          </ul>
        </>
      ) : (
        <p className="mt-3 text-xs text-muted-foreground">No category breakdown for this period.</p>
      )}
    </div>
  )
}

function WealthTrendHeader({
  comparison,
  baseCurrency,
  metric,
}: {
  comparison: QuantOverviewMetricComparison | null
  baseCurrency: string
  metric: WealthTrendMetric
}) {
  const showPeriodChange = metric === 'net_worth'
  const changeIsUp = (comparison?.absolute_change ?? 0) >= 0
  const changeIsGood = metric === 'expense' ? !changeIsUp : changeIsUp

  return (
    <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
      <div className="vestry-type-money text-foreground">
        {comparison?.current != null ? (
          <MoneyParts
            amount={comparison.current}
            currency={baseCurrency}
            options={MONEY_OPTIONS}
            animated
          />
        ) : comparison ? (
          <span aria-label="Liquidity unclassified">—</span>
        ) : (
          <Skeleton className="inline-block h-8 w-36 rounded-md bg-zinc-100 align-baseline" />
        )}
      </div>

      {showPeriodChange && comparison?.absolute_change != null ? (
        <span
          className={cn(
            'inline-flex items-baseline gap-x-1 text-sm tabular-nums',
            changeIsGood ? 'text-emerald-600' : 'text-rose-600'
          )}
        >
          <MoneyParts
            amount={Math.abs(comparison.absolute_change)}
            currency={baseCurrency}
            options={MONEY_OPTIONS}
            sign={changeIsUp ? '+' : '-'}
            animated
          />
          <span aria-hidden>{changeIsUp ? '↗' : '↘'}</span>
          {comparison.percentage_state === 'available' && comparison.percentage_change != null ? (
            <NumberFlow
              value={Math.abs(comparison.percentage_change) / 100}
              locales={SPEND_DELTA_LOCALES}
              format={SPEND_DELTA_PERCENT_FORMAT}
              className="tabular-nums"
            />
          ) : (
            <span className="text-muted-foreground">
              {comparison.percentage_unavailable_reason === 'crosses_zero'
                ? 'crossed zero'
                : 'no baseline'}
            </span>
          )}
        </span>
      ) : null}
    </div>
  )
}

function WealthTrendMetricToggle({
  metric,
  onChange,
}: {
  metric: WealthTrendMetric
  onChange: (metric: WealthTrendMetric) => void
}) {
  return (
    <div className="flex items-center gap-1" role="tablist" aria-label="Trend metric">
      {(Object.keys(TREND_METRIC_LABELS) as WealthTrendMetric[]).map((key) => (
        <button
          key={key}
          type="button"
          role="tab"
          aria-selected={metric === key}
          onClick={() => onChange(key)}
          className={cn(
            'h-6 rounded-md px-2 !font-medium transition-colors',
            metric === key
              ? 'bg-zinc-100 !text-[12px] text-zinc-950'
              : '!text-[11px] text-zinc-500 hover:bg-zinc-50 hover:text-zinc-800'
          )}
        >
          {TREND_METRIC_LABELS[key]}
        </button>
      ))}
    </div>
  )
}

function WealthTrendCard({
  period,
  resilienceFloor,
  baseCurrency,
  isLoading,
  fixedMetric,
  showMetricToggle,
}: {
  period: QuantOverviewPeriodResponse | null | undefined
  resilienceFloor?: ResilienceFloor | null
  baseCurrency: string
  isLoading: boolean
  fixedMetric?: WealthTrendMetric
  showMetricToggle: boolean
}) {
  const navigate = useNavigate()
  const [selectedMetric, setSelectedMetric] = useState<WealthTrendMetric>('net_worth')
  const metric = fixedMetric ?? selectedMetric
  const snapshots = useMemo(() => trendSeries(period, metric), [period, metric])
  const comparison = period ? comparisonForMetric(period, metric) : null
  const isNetWorth = metric === 'net_worth'
  const safetyFloorValue =
    isNetWorth &&
    typeof resilienceFloor?.value === 'number' &&
    Number.isFinite(resilienceFloor.value)
      ? resilienceFloor.value
      : null
  const safetyFloorLabel =
    safetyFloorValue != null
      ? `Safety Floor ${moneyDisplayString(
          safetyFloorValue,
          resilienceFloor?.currency ?? baseCurrency,
          {
            minimumFractionDigits: 0,
            maximumFractionDigits: 0,
          }
        )}`
      : undefined
  const granularity =
    metric === 'net_worth' ? period?.position_granularity : period?.flow_granularity

  return (
    <MetricCard
      padding="md"
      className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}
      label={`${TREND_METRIC_LABELS[metric]} trend`}
      labelClassName="vestry-type-small quant-overview-title"
      headerEnd={
        showMetricToggle ? (
          <WealthTrendMetricToggle metric={metric} onChange={setSelectedMetric} />
        ) : undefined
      }
      contentClassName="pt-2"
    >
      <section className="min-w-0">
        <WealthTrendHeader comparison={comparison} baseCurrency={baseCurrency} metric={metric} />

        <div className="mt-4 h-[320px] min-w-0">
          {isLoading && !period ? (
            <Skeleton className="h-full w-full rounded-lg bg-zinc-100" />
          ) : (
            <NetWorthTrendChart
              data={snapshots}
              period="all"
              showPeriodSelector={false}
              baseCurrency={baseCurrency}
              variant="overview"
              baselineValue={safetyFloorValue}
              baselineLabel={safetyFloorLabel}
              baselineTooltipLabel={safetyFloorValue != null ? 'Vs Safety Floor' : undefined}
              granularity={granularity ?? 'month'}
              tooltipValueLabel={TREND_METRIC_LABELS[metric]}
              upColor={metric === 'expense' ? NET_WORTH_DOWN_COLOR : NET_WORTH_UP_COLOR}
              downColor={metric === 'expense' ? NET_WORTH_UP_COLOR : NET_WORTH_DOWN_COLOR}
              onAddTransaction={() => navigate('/transactions?new=1')}
            />
          )}
        </div>
      </section>
    </MetricCard>
  )
}

function SpendingOverviewCard({
  spend,
  comparison,
  isLoading,
  baseCurrency,
  currentPeriod,
  className,
}: {
  spend: { total: number; categories: SpendOverviewCategory[] }
  comparison: QuantOverviewMetricComparison | null
  isLoading: boolean
  baseCurrency: string
  currentPeriod: string
  className?: string
}) {
  const delta = comparison?.percentage_state === 'available' ? comparison.percentage_change : null
  const deltaIsUp = (delta ?? 0) > 0

  return (
    <section
      className={cn('flex min-w-0 flex-col', className)}
      aria-labelledby="overview-spending-heading"
    >
      <OverviewSectionTitle id="overview-spending-heading">
        Current cycle spending
      </OverviewSectionTitle>
      <MetricCard padding="md" className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}>
        <div className="flex w-fit flex-wrap items-baseline gap-x-3 gap-y-1">
          <p className="vestry-type-money text-foreground">
            {isLoading ? (
              '—'
            ) : (
              <MoneyParts
                amount={spend.total}
                currency={baseCurrency}
                options={MONEY_OPTIONS}
                animated
              />
            )}
          </p>
          <p className="flex items-center gap-x-1 text-sm tabular-nums">
            {delta != null ? (
              <>
                <span
                  className={cn(
                    'inline-flex items-center gap-x-0.5',
                    deltaIsUp ? 'text-rose-600' : 'text-emerald-600'
                  )}
                >
                  <span aria-hidden>{deltaIsUp ? '↑ +' : '↓ '}</span>
                  <NumberFlow
                    value={Math.abs(delta) / 100}
                    locales={SPEND_DELTA_LOCALES}
                    format={SPEND_DELTA_PERCENT_FORMAT}
                    className="tabular-nums"
                  />
                </span>
                <span className="text-muted-foreground">vs prior period</span>
              </>
            ) : (
              <span className="text-muted-foreground">{currentPeriod}</span>
            )}
          </p>
        </div>

        <CategoryBreakdown categories={spend.categories} baseCurrency={baseCurrency} />
      </MetricCard>
    </section>
  )
}

export function OverviewWealthTrendPanel({
  period,
  resilienceFloor,
  isLoading,
  baseCurrency = 'HKD',
  metric,
  showMetricToggle = true,
  className,
}: OverviewWealthTrendPanelProps) {
  return (
    <div className={cn('min-w-0', className)}>
      <WealthTrendCard
        period={period}
        resilienceFloor={resilienceFloor}
        baseCurrency={baseCurrency}
        isLoading={isLoading}
        fixedMetric={metric}
        showMetricToggle={showMetricToggle}
      />
    </div>
  )
}

export function OverviewSpendingPanel({
  period,
  startDate,
  endDate,
  isLoading,
  baseCurrency = 'HKD',
  className,
}: OverviewSpendingPanelProps) {
  const spend = useSpendOverview({ period, startDate, endDate })
  const currentPeriod = formatPeriodRangeLabel(startDate, endDate)

  return (
    <div className={cn('flex min-w-0 flex-col gap-4', className)}>
      <SpendingOverviewCard
        spend={spend}
        comparison={period?.expense ?? null}
        isLoading={isLoading}
        baseCurrency={baseCurrency}
        currentPeriod={currentPeriod}
      />
    </div>
  )
}

export function OverviewWealthSpendPanel({
  period,
  resilienceFloor,
  startDate,
  endDate,
  timezone,
  isLoading,
  baseCurrency,
  className,
}: OverviewWealthSpendPanelProps) {
  return (
    <div
      className={cn(
        'grid w-full grid-cols-1 gap-8 lg:grid-cols-[minmax(0,2fr)_minmax(320px,1fr)]',
        className
      )}
    >
      <div className="flex min-w-0 flex-col gap-8">
        <OverviewWealthTrendPanel
          period={period}
          resilienceFloor={resilienceFloor}
          isLoading={isLoading}
          baseCurrency={baseCurrency}
        />
        <OverviewRecentActivity startDate={startDate} endDate={endDate} timezone={timezone} />
      </div>
      <OverviewSpendingPanel
        period={period}
        startDate={startDate}
        endDate={endDate}
        isLoading={isLoading}
        baseCurrency={baseCurrency}
      />
    </div>
  )
}
