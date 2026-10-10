import {
  type BudgetUtilizationMonthPoint,
  NO_PLAN_BUDGET_AMOUNT,
  useBudgetUtilizationHistory,
} from '@/components/budgeting/useBudgetUtilizationHistory'
import { MoneyParts } from '@/components/common/MoneyParts'
import { type Period, PeriodSelector } from '@/components/transactions/PeriodSelector'
import { TransactionDateRangeDialog } from '@/components/transactions/TransactionDateRangeDialog'
import { getPeriodDates } from '@/components/transactions/periodRange'
import { MetricCard } from '@/components/ui/MetricCard'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { type KeyboardEvent as ReactKeyboardEvent, useMemo, useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

const MONEY_OPTS = { minimumFractionDigits: 2 } as const
/** Low-saturation financial trend fills (over / under). */
/** Match Overview KPI sparkline favorable / liability colors. */
const BAR_UNDER_FILL = '#2F7D45'
const BAR_OVER_FILL = '#B45A66'
const BAR_EMPTY_FILL = 'var(--border)'
const AVG_LINE_STROKE = 'var(--muted-foreground)'

function formatOneDecimalPercent(value: number): string {
  if (!Number.isFinite(value)) return '0.0%'
  return `${value.toFixed(1)}%`
}

function compactMoney(value: number): string {
  if (!Number.isFinite(value)) return '0'
  return new Intl.NumberFormat('en-US', {
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(value)
}

type ChartRow = {
  month: string
  label: string
  spent: number
  utilization: number
  hasData: boolean
  over: boolean
  isCurrentMonth: boolean
  point: BudgetUtilizationMonthPoint
}

type HistoryTooltipEntry = {
  payload?: ChartRow
  value?: string | number
}

type HistoryTooltipProps = {
  active?: boolean
  payload?: readonly HistoryTooltipEntry[]
}

function HistoryTooltip({ active, payload }: HistoryTooltipProps) {
  if (!active || !payload?.length) return null
  const row = payload[0]?.payload
  if (!row) return null
  const { point } = row

  return (
    <div className="min-w-44 rounded-xl border border-border bg-background/95 px-3 py-2.5 shadow-lg backdrop-blur">
      <p className="mb-2 text-xs font-medium text-strong">
        {point.longLabel}
        {point.isCurrentMonth ? ' · MTD' : ''}
      </p>
      {point.availability === 'loading' ? (
        <p className="text-xs text-muted-foreground">Loading…</p>
      ) : point.availability === 'error' ? (
        <p className="text-xs text-muted-foreground">Could not load</p>
      ) : point.availability === 'unavailable' || !row.hasData ? (
        <p className="text-xs text-muted-foreground">No plan</p>
      ) : (
        <div className="space-y-1.5">
          {point.budgetAssumed ? (
            <p className="text-xs text-muted-foreground">
              No saved plan · budget assumed {NO_PLAN_BUDGET_AMOUNT.toLocaleString()}
            </p>
          ) : null}
          <div className="flex items-center justify-between gap-5 text-xs">
            <span className="flex items-center gap-2 text-muted-foreground">
              <span
                className="size-2 rounded-sm"
                style={{ backgroundColor: row.over ? BAR_OVER_FILL : BAR_UNDER_FILL }}
              />
              Spent
            </span>
            <span className="font-medium tabular-nums text-strong">
              <MoneyParts
                amount={point.spent ?? 0}
                currency={point.currency}
                options={MONEY_OPTS}
              />
            </span>
          </div>
          <div className="flex items-center justify-between gap-5 text-xs">
            <span className="text-muted-foreground">Utilization</span>
            <span
              className={cn(
                'font-medium tabular-nums',
                row.over ? 'text-red-ink/80' : 'text-emerald-ink/80'
              )}
            >
              {formatOneDecimalPercent(point.utilizationPct ?? 0)}
            </span>
          </div>
          {point.totalAmount != null ? (
            <div className="flex items-center justify-between gap-5 text-xs">
              <span className="text-muted-foreground">Budget</span>
              <span className="font-medium tabular-nums text-strong">
                <MoneyParts
                  amount={point.totalAmount}
                  currency={point.currency}
                  options={MONEY_OPTS}
                />
              </span>
            </div>
          ) : null}
        </div>
      )}
    </div>
  )
}

function barFill(row: ChartRow): string {
  if (!row.hasData) return BAR_EMPTY_FILL
  return row.over ? BAR_OVER_FILL : BAR_UNDER_FILL
}

export function HistoryBarShape({
  x = 0,
  y = 0,
  width = 0,
  height = 0,
  payload,
  onSelectMonth,
}: {
  x?: number
  y?: number
  width?: number
  height?: number
  payload?: ChartRow
  onSelectMonth: (month: string) => void
}) {
  if (!payload) return null
  const selectMonth = () => onSelectMonth(payload.month)
  const handleKeyDown = (event: ReactKeyboardEvent<SVGRectElement>) => {
    if (event.key !== 'Enter' && event.key !== ' ') return
    event.preventDefault()
    selectMonth()
  }
  const label = `Select ${payload.point.longLabel}${payload.isCurrentMonth ? ' MTD' : ''}`
  const interactiveProps = { role: 'button' as const }

  return (
    <rect
      x={x}
      y={height > 0 ? y : y - 2}
      width={width}
      height={Math.max(height, 2)}
      rx={3}
      ry={3}
      fill={barFill(payload)}
      {...interactiveProps}
      tabIndex={0}
      focusable="true"
      aria-label={label}
      className="cursor-pointer outline-none focus-visible:stroke-foreground focus-visible:stroke-2"
      onClick={selectMonth}
      onKeyDown={handleKeyDown}
    >
      <title>{label}</title>
    </rect>
  )
}

function UtilizationChart({
  rows,
  averageSpent,
  currency,
  onSelectMonth,
}: {
  rows: ChartRow[]
  averageSpent: number | null
  currency: string | null
  onSelectMonth: (month: string) => void
}) {
  if (rows.length === 0) {
    return (
      <div className="flex h-[300px] items-center justify-center border-y border-border-soft text-sm text-subtle">
        Budget history will appear after you save a monthly plan.
      </div>
    )
  }

  const yMax = Math.max(...rows.map((row) => (row.hasData ? row.spent : 0)), averageSpent ?? 0, 1)

  return (
    <figure
      className="h-[320px] w-full [&_.recharts-wrapper]:outline-none [&_.recharts-surface]:outline-none [&_svg]:outline-none"
      aria-label="Monthly spending chart"
    >
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} margin={{ top: 16, right: 4, bottom: 4, left: -18 }}>
          <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
          <XAxis
            dataKey="label"
            axisLine={false}
            tickLine={false}
            minTickGap={16}
            tick={{ fill: 'var(--muted-foreground)', fontSize: 11 }}
          />
          <YAxis
            axisLine={false}
            tickLine={false}
            domain={[0, yMax]}
            tickFormatter={compactMoney}
            tick={{ fill: 'var(--muted-foreground)', fontSize: 11 }}
          />
          <Tooltip cursor={{ fill: 'var(--muted)' }} content={<HistoryTooltip />} />
          {averageSpent != null ? (
            <ReferenceLine
              y={averageSpent}
              stroke={AVG_LINE_STROKE}
              strokeDasharray="2 3"
              strokeWidth={1}
              ifOverflow="extendDomain"
              label={{
                value: `Avg ${compactMoney(averageSpent)}${currency ? ` ${currency}` : ''}`,
                position: 'insideTopRight',
                fill: 'var(--muted-foreground)',
                fontSize: 10,
              }}
            />
          ) : null}
          <Bar
            data={rows}
            dataKey="spent"
            name="Spent"
            maxBarSize={34}
            shape={<HistoryBarShape onSelectMonth={onSelectMonth} />}
          />
        </BarChart>
      </ResponsiveContainer>
    </figure>
  )
}

export function BudgetUtilizationHistory({
  timezone,
  selectedMonth,
  onSelectMonth,
  className,
}: {
  timezone: string
  selectedMonth: string
  onSelectMonth: (month: string) => void
  className?: string
}) {
  const [period, setPeriod] = useState<Period>('6m')
  const [customStartDate, setCustomStartDate] = useState('')
  const [customEndDate, setCustomEndDate] = useState('')
  const [customPickerOpen, setCustomPickerOpen] = useState(false)

  const periodDates = useMemo(() => getPeriodDates(period, timezone), [period, timezone])
  const requestedStartDate = period === 'custom' ? customStartDate : (periodDates?.start ?? '')
  const requestedEndDate = period === 'custom' ? customEndDate : (periodDates?.end ?? '')

  const { points, isLoading, isError, averageSpent, range } = useBudgetUtilizationHistory({
    timezone,
    startDate: requestedStartDate,
    endDate: requestedEndDate,
  })
  const displayedStartDate = range?.startDate ?? ''
  const displayedEndDate = range?.endDate ?? ''

  const rows = useMemo<ChartRow[]>(
    () =>
      points.map((point) => {
        const hasData = point.availability === 'available' && point.spent != null
        const spent = hasData ? (point.spent ?? 0) : 0
        const utilization = hasData ? (point.utilizationPct ?? 0) : 0
        return {
          month: point.month,
          label: point.shortLabel,
          spent,
          utilization,
          hasData,
          over: hasData && utilization > 100,
          isCurrentMonth: point.isCurrentMonth,
          point,
        }
      }),
    [points]
  )

  const chartCurrency =
    points.find((point) => point.month === selectedMonth)?.currency ??
    points.find((point) => point.currency != null)?.currency ??
    null

  return (
    <section className={cn('min-w-0', className)} aria-labelledby="budgeting-history-heading">
      <div className="mb-3 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
        <OverviewSectionTitle id="budgeting-history-heading" className="mb-0 shrink-0">
          Budget history
        </OverviewSectionTitle>
        <PeriodSelector
          value={period}
          onChange={setPeriod}
          onCustomRequest={() => setCustomPickerOpen(true)}
          startDate={displayedStartDate || undefined}
          endDate={displayedEndDate || undefined}
          timezone={timezone}
          aria-label="Budget history date range"
          className="min-w-0 sm:justify-end"
        />
      </div>
      <TransactionDateRangeDialog
        open={customPickerOpen}
        onOpenChange={setCustomPickerOpen}
        startDate={customStartDate || displayedStartDate}
        endDate={customEndDate || displayedEndDate}
        onApply={(nextStart, nextEnd) => {
          setCustomStartDate(nextStart)
          setCustomEndDate(nextEnd)
          setPeriod('custom')
          setCustomPickerOpen(false)
        }}
      />
      <MetricCard
        padding="md"
        className={cn('relative w-full', OVERVIEW_OUTER_CARD_SHADOW_CLASS)}
        contentClassName="p-5"
      >
        {isLoading && points.every((point) => point.availability === 'loading') ? (
          <Skeleton className="h-[320px] w-full rounded-lg" />
        ) : isError ? (
          <p className="text-sm text-muted-foreground">Could not load budget history.</p>
        ) : (
          <div className="flex min-w-0 flex-col gap-4">
            <div className="flex flex-wrap items-center gap-3 text-[11px] text-subtle">
              <span className="flex items-center gap-1.5">
                <span className="size-2 rounded-sm" style={{ backgroundColor: BAR_UNDER_FILL }} />
                Under budget
              </span>
              <span className="flex items-center gap-1.5">
                <span className="size-2 rounded-sm" style={{ backgroundColor: BAR_OVER_FILL }} />
                Over budget
              </span>
              <span className="flex items-center gap-1.5">
                <span
                  className="h-px w-3 border-t border-dashed"
                  style={{ borderColor: AVG_LINE_STROKE }}
                />
                Average completed-month spend
              </span>
            </div>

            <UtilizationChart
              rows={rows}
              averageSpent={averageSpent}
              currency={chartCurrency}
              onSelectMonth={onSelectMonth}
            />
          </div>
        )}
      </MetricCard>
    </section>
  )
}
