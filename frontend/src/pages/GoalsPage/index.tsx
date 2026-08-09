import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { MoneyParts } from '@/components/common/MoneyParts'
import { GoalCreateDialog } from '@/components/goals/GoalCreateDialog'
import {
  type Goal,
  type GoalHealth,
  type GoalHealthSeries,
  type GoalLifecycleState,
  useGoalHealthSeriesBatch,
  useGoals,
} from '@/components/goals/api'
import {
  addGoalDecimals,
  compareGoalDecimals,
  divideGoalDecimals,
  goalDecimalToNumber,
  multiplyGoalDecimals,
  normalizeGoalDecimal,
  roundGoalDecimal,
} from '@/components/goals/goalDecimal'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { cn } from '@/lib/utils'
import {
  Add01Icon,
  Alert02Icon,
  ChartLineData02Icon,
  PlusSignIcon,
  Target02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useMemo, useState } from 'react'
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

function goalHealthLabel(health: GoalHealth) {
  if (health === 'at_risk') return 'At risk'
  return health.charAt(0).toUpperCase() + health.slice(1)
}

function goalHealthDot(health: GoalHealth) {
  if (health === 'healthy') return 'bg-emerald-500'
  if (health === 'at_risk') return 'bg-amber-500'
  if (health === 'critical') return 'bg-rose-500'
  return 'bg-zinc-400'
}

const GOALS_WORKSPACE_LIFECYCLE_STATES = [
  'draft',
  'active',
  'paused',
] as const satisfies readonly GoalLifecycleState[]

const MONEY_FORMAT = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const
const INDEXED_SERIES_COLORS = [
  '#18181b',
  '#475569',
  '#0369a1',
  '#6d28d9',
  '#a16207',
  '#0f766e',
  '#be123c',
  '#4d7c0f',
] as const

export type GoalBaselineRow = {
  id: string
  goalId: string
  goalTitle: string
  label: string
  unit: string
  actual: string | null
  critical: string
  healthy: string
  direction: 'at_least' | 'at_most'
  health: GoalHealth
  partial: boolean
  kind: 'factor' | 'funding'
}

function isMoneyUnit(unit: string) {
  return /^[A-Z]{3}$/.test(unit)
}

export function formatTwoDecimalValue(value: string | null | undefined) {
  if (value == null) return null
  const rounded = roundGoalDecimal(value, 2)
  if (rounded == null) return null
  const negative = rounded.startsWith('-')
  const unsigned = negative ? rounded.slice(1) : rounded
  const [whole, fraction = ''] = unsigned.split('.')
  const groupedWhole = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return `${negative ? '-' : ''}${groupedWhole}.${fraction.padEnd(2, '0')}`
}

function GoalValue({
  value,
  unit,
  className,
}: {
  value: string | null | undefined
  unit: string
  className?: string
}) {
  const rounded = value == null ? null : roundGoalDecimal(value, 2)
  if (rounded == null) return <span className={cn('text-zinc-400', className)}>Unavailable</span>
  if (isMoneyUnit(unit)) {
    return (
      <MoneyParts amount={rounded} currency={unit} options={MONEY_FORMAT} className={className} />
    )
  }
  const formatted = formatTwoDecimalValue(rounded)
  return (
    <span className={cn('whitespace-nowrap tabular-nums', className)}>
      {formatted}
      {unit === 'percent' ? '%' : unit === 'months' ? ' months' : unit ? ` ${unit}` : ''}
    </span>
  )
}

function fundingHealth(goal: Goal): GoalHealth {
  const current = Number(goal.funding?.current_amount)
  const target = Number(goal.definition.funding_plan?.target_amount)
  if (!Number.isFinite(current) || !Number.isFinite(target) || target <= 0) return 'unknown'
  if (current >= target) return 'healthy'
  if (current <= 0) return 'critical'
  return 'at_risk'
}

export function buildGoalBaselineRows(goals: Goal[]): GoalBaselineRow[] {
  return goals.flatMap((goal) => {
    const assessments = new Map(
      (goal.assessment?.factors ?? []).map((factor) => [factor.factor_rule_id, factor])
    )
    const factorRows = goal.definition.factors
      .filter((factor) => factor.enabled)
      .map<GoalBaselineRow>((factor) => {
        const assessment = assessments.get(factor.id)
        const row = {
          id: `${goal.id}:${factor.id}`,
          goalId: goal.id,
          goalTitle: goal.definition.title,
          label: factor.label,
          unit: factor.unit,
          actual:
            assessment?.observation.availability === 'unavailable'
              ? null
              : (assessment?.observation.canonical_value ?? null),
          critical: factor.critical_boundary,
          healthy: factor.healthy_boundary,
          direction: factor.direction,
          health: assessment?.health ?? 'unknown',
          partial: assessment?.observation.is_partial ?? false,
          kind: 'factor' as const,
        }
        return row
      })

    const plan = goal.definition.funding_plan
    if (!plan?.target_amount) return factorRows
    const fundingRow = {
      id: `${goal.id}:funding`,
      goalId: goal.id,
      goalTitle: goal.definition.title,
      label: 'Funding',
      unit: plan.currency,
      actual: goal.funding?.current_amount ?? null,
      critical: '0',
      healthy: plan.target_amount,
      direction: 'at_least' as const,
      health: fundingHealth(goal),
      partial: false,
      kind: 'funding' as const,
    }
    return [...factorRows, fundingRow]
  })
}

type IndexedChartDatum = Record<string, string | number | null> & { date: string }

export type IndexedGoalSeries = {
  id: string
  dataKey: string
  rawKey: string
  criticalKey: string
  healthyKey: string
  goalId: string
  goalTitle: string
  label: string
  unit: string
  color: string
}

export type IndexedGoalChartModel = {
  rows: IndexedChartDatum[]
  series: IndexedGoalSeries[]
}

function negateGoalDecimal(value: string) {
  const normalized = normalizeGoalDecimal(value)
  if (normalized == null || normalized === '0') return normalized
  return normalized.startsWith('-') ? normalized.slice(1) : `-${normalized}`
}

function subtractGoalDecimals(left: string, right: string) {
  const negativeRight = negateGoalDecimal(right)
  return negativeRight == null ? null : addGoalDecimals(left, negativeRight)
}

export function normalizeGoalAttainment(
  actual: string,
  critical: string,
  healthy: string,
  direction: 'at_least' | 'at_most'
) {
  const numerator =
    direction === 'at_least'
      ? subtractGoalDecimals(actual, critical)
      : subtractGoalDecimals(critical, actual)
  const denominator =
    direction === 'at_least'
      ? subtractGoalDecimals(healthy, critical)
      : subtractGoalDecimals(critical, healthy)
  if (numerator == null || denominator == null || compareGoalDecimals(denominator, '0') !== 1) {
    return null
  }
  const ratio = divideGoalDecimals(numerator, denominator, 8)
  const percentage = ratio == null ? null : multiplyGoalDecimals(ratio, '100', 4)
  return goalDecimalToNumber(percentage)
}

function factorSignature(rule: Goal['definition']['factors'][number]) {
  return [
    rule.metric_key,
    rule.unit,
    JSON.stringify(rule.scope ?? { type: 'ledger' }),
    rule.window.kind,
    rule.window.months ?? '',
  ].join(':')
}

export function goalHistoryStartDate(asOf: string, months: number) {
  const [year, month] = asOf.split('-').map(Number)
  return new Date(Date.UTC(year, month - Math.max(1, Math.trunc(months)), 1))
    .toISOString()
    .slice(0, 10)
}

function shortDate(value: string) {
  return new Intl.DateTimeFormat('en-US', { month: 'short', year: '2-digit' }).format(
    new Date(`${value}T00:00:00`)
  )
}

function createIndexedSeries({
  id,
  goal,
  label,
  unit,
  index,
}: {
  id: string
  goal: Goal
  label: string
  unit: string
  index: number
}): IndexedGoalSeries {
  return {
    id,
    dataKey: `index:${id}`,
    rawKey: `raw:${id}`,
    criticalKey: `criticalRaw:${id}`,
    healthyKey: `healthyRaw:${id}`,
    goalId: goal.id,
    goalTitle: goal.definition.title,
    label,
    unit,
    color: INDEXED_SERIES_COLORS[index % INDEXED_SERIES_COLORS.length],
  }
}

function setIndexedPoint(
  dates: Map<string, IndexedChartDatum>,
  date: string,
  series: IndexedGoalSeries,
  actual: string | null,
  critical: string,
  healthy: string,
  direction: 'at_least' | 'at_most'
) {
  if (actual == null) return false
  const indexValue = normalizeGoalAttainment(actual, critical, healthy, direction)
  if (indexValue == null) return false
  const row = dates.get(date) ?? { date }
  row[series.dataKey] = indexValue
  row[series.rawKey] = actual
  row[series.criticalKey] = critical
  row[series.healthyKey] = healthy
  dates.set(date, row)
  return true
}

function addFactorIndexedSeries({
  dates,
  output,
  goal,
  rule,
  history,
  asOf,
}: {
  dates: Map<string, IndexedChartDatum>
  output: IndexedGoalSeries[]
  goal: Goal
  rule: Goal['definition']['factors'][number]
  history: GoalHealthSeries | undefined
  asOf: string
}) {
  const series = createIndexedSeries({
    id: `${goal.id}:${rule.id}`,
    goal,
    label: rule.label,
    unit: rule.unit,
    index: output.length,
  })
  output.push(series)
  const signature = factorSignature(rule)
  let hasPoint = false
  for (const point of history?.points ?? []) {
    const pointRule = point.factor_rules.find(
      (candidate) => candidate.enabled && factorSignature(candidate) === signature
    )
    if (!pointRule) continue
    const assessment = point.factors.find((candidate) => candidate.factor_rule_id === pointRule.id)
    const actual =
      assessment?.observation.availability === 'unavailable'
        ? null
        : (assessment?.observation.canonical_value ?? null)
    hasPoint =
      setIndexedPoint(
        dates,
        point.period_end,
        series,
        actual,
        pointRule.critical_boundary,
        pointRule.healthy_boundary,
        pointRule.direction
      ) || hasPoint
  }
  if (hasPoint) return
  const current = goal.assessment?.factors.find((item) => item.factor_rule_id === rule.id)
  const actual =
    current?.observation.availability === 'unavailable'
      ? null
      : (current?.observation.canonical_value ?? null)
  setIndexedPoint(
    dates,
    asOf,
    series,
    actual,
    rule.critical_boundary,
    rule.healthy_boundary,
    rule.direction
  )
}

function addFundingIndexedSeries(
  dates: Map<string, IndexedChartDatum>,
  output: IndexedGoalSeries[],
  goal: Goal,
  asOf: string
) {
  const plan = goal.definition.funding_plan
  if (!plan?.target_amount) return
  const series = createIndexedSeries({
    id: `${goal.id}:funding`,
    goal,
    label: 'Funding progress',
    unit: plan.currency,
    index: output.length,
  })
  output.push(series)
  setIndexedPoint(
    dates,
    asOf,
    series,
    goal.funding?.current_amount ?? null,
    '0',
    plan.target_amount,
    'at_least'
  )
}

export function buildIndexedGoalChartModel(
  goals: Goal[],
  history: GoalHealthSeries[],
  startDate: string,
  asOf: string
): IndexedGoalChartModel {
  const dates = new Map<string, IndexedChartDatum>([
    [startDate, { date: startDate }],
    [asOf, { date: asOf }],
  ])
  const output: IndexedGoalSeries[] = []
  const historyByGoal = new Map(history.map((item) => [item.goal_id, item] as const))
  for (const goal of goals) {
    for (const rule of goal.definition.factors.filter((factor) => factor.enabled)) {
      addFactorIndexedSeries({
        dates,
        output,
        goal,
        rule,
        history: historyByGoal.get(goal.id),
        asOf,
      })
    }
    addFundingIndexedSeries(dates, output, goal, asOf)
  }
  return {
    rows: [...dates.values()].sort((left, right) => left.date.localeCompare(right.date)),
    series: output,
  }
}

function indexedSeriesStyle(goalId: string, selectedGoalId: string | null) {
  if (selectedGoalId == null || selectedGoalId === goalId) return { opacity: 1, width: 2.2 }
  return { opacity: 0.26, width: 1.4 }
}

function IndexedSeriesLegend({
  series,
  selectedGoalId,
}: {
  series: IndexedGoalSeries[]
  selectedGoalId: string | null
}) {
  return (
    <div
      className="flex flex-wrap gap-x-5 gap-y-2 border-t border-zinc-100 px-4 py-3"
      aria-label="Metric series"
    >
      {series.map((item) => (
        <span
          key={item.id}
          className={cn(
            'inline-flex min-w-0 items-baseline gap-2 transition-opacity',
            selectedGoalId && selectedGoalId !== item.goalId && 'opacity-35'
          )}
        >
          <span
            className="inline-block h-0.5 w-5 shrink-0 self-center"
            style={{ backgroundColor: item.color }}
            aria-hidden
          />
          <span className="text-xs font-medium text-zinc-800">{item.label}</span>
          <span className="max-w-48 truncate text-[11px] text-zinc-400">{item.goalTitle}</span>
        </span>
      ))}
    </div>
  )
}

function IndexedTooltipValue({
  series,
  datum,
  indexValue,
}: {
  series: IndexedGoalSeries
  datum: IndexedChartDatum
  indexValue: string
}) {
  const raw = datum[series.rawKey]
  const critical = datum[series.criticalKey]
  const healthy = datum[series.healthyKey]
  return (
    <span className="inline-flex flex-col items-end gap-0.5">
      <span className="inline-flex items-baseline gap-2">
        <GoalValue value={typeof raw === 'string' ? raw : null} unit={series.unit} />
        <span className="text-[10px] tabular-nums text-zinc-400">
          Index {formatTwoDecimalValue(indexValue)}
        </span>
      </span>
      <span className="text-[10px] text-zinc-400">
        Critical{' '}
        <GoalValue value={typeof critical === 'string' ? critical : null} unit={series.unit} /> ·
        Healthy{' '}
        <GoalValue value={typeof healthy === 'string' ? healthy : null} unit={series.unit} />
      </span>
    </span>
  )
}

function indexedDomainMin(value: number) {
  return Number.isFinite(value) ? Math.min(-25, Math.floor(value / 25) * 25) : -25
}

function indexedDomainMax(value: number) {
  return Number.isFinite(value) ? Math.max(125, Math.ceil(value / 25) * 25) : 125
}

function GoalPerformanceChart({
  goals,
  asOf,
  selectedGoalId,
}: {
  goals: Goal[]
  asOf: string
  selectedGoalId: string | null
}) {
  const monitored = useMemo(
    () => goals.filter((goal) => goal.definition.factors.some((factor) => factor.enabled)),
    [goals]
  )
  const startDate = goalHistoryStartDate(asOf, 12)
  const seriesQuery = useGoalHealthSeriesBatch(
    monitored.map((goal) => goal.id),
    { startDate, endDate: asOf }
  )
  const model = useMemo(
    () => buildIndexedGoalChartModel(goals, seriesQuery.data?.series ?? [], startDate, asOf),
    [asOf, goals, seriesQuery.data?.series, startDate]
  )
  const seriesByDataKey = useMemo(
    () => new Map(model.series.map((item) => [item.dataKey, item] as const)),
    [model.series]
  )

  return (
    <VestryCard className="w-full overflow-hidden" aria-label="Goal performance">
      <div className="flex items-center justify-between gap-4 px-4 py-3">
        <div className="flex items-center gap-2">
          <HugeiconsIcon icon={ChartLineData02Icon} size={15} strokeWidth={1.7} aria-hidden />
          <h2 className="text-[13px] font-medium tracking-[-0.01em] text-zinc-900">
            Goal performance
          </h2>
        </div>
        <span className="text-[11px] tabular-nums text-zinc-400">Indexed · 12 months</span>
      </div>
      {seriesQuery.isLoading ? (
        <div className="h-[430px] w-full animate-pulse border-t border-zinc-100 bg-zinc-50" />
      ) : seriesQuery.isError ? (
        <div
          className="flex min-h-72 w-full items-center justify-center border-t border-zinc-100"
          role="alert"
        >
          <VestryStatusPill
            tone="warning"
            icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
          >
            Goal performance history could not be loaded.
          </VestryStatusPill>
        </div>
      ) : model.series.length === 0 ? (
        <output className="flex min-h-72 w-full items-center justify-center border-t border-zinc-100 text-[13px] text-zinc-500">
          No measurable baselines yet.
        </output>
      ) : (
        <figure
          className="w-full border-t border-zinc-100"
          aria-label="Goal performance index chart"
        >
          <IndexedSeriesLegend series={model.series} selectedGoalId={selectedGoalId} />
          <div className="h-[360px] w-full px-2 pb-4 pt-2">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart
                data={model.rows}
                margin={{ top: 14, right: 24, bottom: 0, left: 8 }}
                accessibilityLayer
              >
                <CartesianGrid vertical={false} stroke="#e4e4e7" strokeDasharray="2 4" />
                <XAxis
                  dataKey="date"
                  tickFormatter={shortDate}
                  tickLine={false}
                  axisLine={false}
                  fontSize={10}
                  minTickGap={48}
                />
                <YAxis
                  domain={[indexedDomainMin, indexedDomainMax]}
                  tickFormatter={(value) => formatTwoDecimalValue(String(value)) ?? '—'}
                  tickLine={false}
                  axisLine={false}
                  width={62}
                  fontSize={10}
                />
                <ReferenceLine
                  y={100}
                  stroke="#16a34a"
                  strokeWidth={1.2}
                  strokeDasharray="7 5"
                  ifOverflow="extendDomain"
                  label={{
                    value: 'Healthy 100.00',
                    position: 'insideTopRight',
                    fill: '#15803d',
                    fontSize: 10,
                  }}
                />
                <ReferenceLine
                  y={0}
                  stroke="#e11d48"
                  strokeWidth={1.2}
                  strokeDasharray="3 5"
                  ifOverflow="extendDomain"
                  label={{
                    value: 'Critical 0.00',
                    position: 'insideBottomRight',
                    fill: '#be123c',
                    fontSize: 10,
                  }}
                />
                <Tooltip
                  cursor={{ stroke: '#a1a1aa', strokeDasharray: '3 3' }}
                  labelFormatter={(label) => shortDate(String(label))}
                  formatter={(value, _name, item) => {
                    const tooltipItem = item as {
                      dataKey?: string
                      payload?: IndexedChartDatum
                    }
                    const series = seriesByDataKey.get(tooltipItem.dataKey ?? '')
                    if (!series || !tooltipItem.payload) return [String(value ?? ''), '']
                    return [
                      <IndexedTooltipValue
                        key="value"
                        series={series}
                        datum={tooltipItem.payload}
                        indexValue={String(value ?? '')}
                      />,
                      `${series.label} · ${series.goalTitle}`,
                    ]
                  }}
                  contentStyle={{ borderRadius: 12, borderColor: '#e4e4e7', fontSize: 11 }}
                />
                {model.series.map((series) => {
                  const style = indexedSeriesStyle(series.goalId, selectedGoalId)
                  return (
                    <Line
                      key={series.id}
                      type="monotone"
                      dataKey={series.dataKey}
                      name={series.label}
                      stroke={series.color}
                      strokeOpacity={style.opacity}
                      strokeWidth={style.width}
                      dot={{ r: 2.2, fill: series.color, strokeWidth: 0 }}
                      activeDot={{ r: 4, fill: series.color, stroke: '#ffffff', strokeWidth: 2 }}
                      connectNulls={false}
                      isAnimationActive={false}
                    />
                  )
                })}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </figure>
      )}
    </VestryCard>
  )
}

function primaryGoalRow(goal: Goal, rows: GoalBaselineRow[]) {
  const primaryFactor = goal.definition.factors.find(
    (factor) => factor.enabled && factor.presentation_role === 'primary'
  )
  return (
    (primaryFactor
      ? rows.find((row) => row.goalId === goal.id && row.id.endsWith(`:${primaryFactor.id}`))
      : undefined) ??
    rows.find((row) => row.goalId === goal.id && row.kind === 'factor') ??
    rows.find((row) => row.goalId === goal.id)
  )
}

function GoalList({
  goals,
  baselineRows,
  selectedId,
  onSelect,
}: {
  goals: Goal[]
  baselineRows: GoalBaselineRow[]
  selectedId: string | null
  onSelect: (id: string) => void
}) {
  return (
    <section aria-label="All goals">
      <div className="mb-3 flex items-center justify-between px-1">
        <h2 className="text-[13px] font-medium tracking-[-0.01em] text-zinc-900">Goals</h2>
        <span className="text-xs tabular-nums text-zinc-400">{goals.length}</span>
      </div>
      <VestryCard className="overflow-hidden">
        <div className="divide-y divide-zinc-100">
          {goals.map((goal) => {
            const selected = goal.id === selectedId
            const summary = primaryGoalRow(goal, baselineRows)
            const health = summary?.health ?? goal.assessment?.health ?? 'unknown'
            return (
              <button
                key={goal.id}
                type="button"
                onClick={() => onSelect(goal.id)}
                aria-pressed={selected}
                className={cn(
                  'grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-5 px-4 py-3.5 text-left transition-colors hover:bg-zinc-100/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-300',
                  selected && 'bg-[#504B04]/[0.06] hover:bg-[#504B04]/[0.09]'
                )}
              >
                <span className="min-w-0">
                  <span className="block truncate text-[13px] font-medium tracking-[-0.01em] text-zinc-900">
                    {goal.definition.title}
                  </span>
                  <span className="mt-1 block truncate text-xs capitalize text-zinc-500">
                    {goal.definition.importance} · {goal.lifecycle_state}
                    {summary ? ` · ${summary.label}` : ''}
                  </span>
                </span>
                <span className="flex items-center gap-4 text-right">
                  {summary ? (
                    <GoalValue
                      value={summary.actual}
                      unit={summary.unit}
                      className="text-[13px] font-medium text-zinc-900"
                    />
                  ) : (
                    <span className="text-xs text-zinc-400">No baseline</span>
                  )}
                  <span className="inline-flex min-w-[70px] items-center justify-end gap-2 text-xs text-zinc-500">
                    <span className={cn('size-1.5 rounded-full', goalHealthDot(health))} />
                    {goalHealthLabel(health)}
                  </span>
                </span>
              </button>
            )
          })}
        </div>
      </VestryCard>
    </section>
  )
}

export default function GoalsPage() {
  const portfolio = useGoals(GOALS_WORKSPACE_LIFECYCLE_STATES)
  const goals = portfolio.data?.goals ?? []
  const asOf = portfolio.data?.as_of ?? new Date().toISOString().slice(0, 10)
  const baselineRows = useMemo(() => buildGoalBaselineRows(goals), [goals])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [createOpen, setCreateOpen] = useState(false)

  useEffect(() => {
    if (goals.length === 0) {
      setSelectedId(null)
      return
    }
    if (!selectedId || !goals.some((goal) => goal.id === selectedId)) setSelectedId(goals[0].id)
  }, [goals, selectedId])

  const defaultCurrency =
    goals.find((goal) => goal.definition.funding_plan)?.definition.funding_plan?.currency ??
    goals.flatMap((goal) => goal.definition.factors).find((factor) => isMoneyUnit(factor.unit))
      ?.unit ??
    'HKD'

  return (
    <div className="vestry-compact-typography flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Goals' }]}
        actions={
          <Button type="button" variant="outline" size="sm" onClick={() => setCreateOpen(true)}>
            <HugeiconsIcon icon={Add01Icon} size={14} strokeWidth={1.7} aria-hidden />
            New goal
          </Button>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container flex min-h-full w-full flex-col gap-6 overflow-x-hidden p-4 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Goals"
        >
          <h1 className="sr-only">Goals</h1>
          {portfolio.isLoading ? (
            <div className="flex flex-col gap-6" aria-label="Loading goals">
              <div className="h-72 animate-pulse rounded-[18px] bg-zinc-100" />
              <div className="border-t border-zinc-100" />
              <div className="h-64 animate-pulse rounded-[18px] bg-zinc-100" />
            </div>
          ) : portfolio.error ? (
            <div
              className="flex min-h-80 flex-col items-center justify-center gap-3 text-center"
              role="alert"
            >
              <VestryStatusPill
                tone="warning"
                icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
              >
                Goal portfolio could not be loaded.
              </VestryStatusPill>
              <Button type="button" variant="outline" size="sm" onClick={() => portfolio.refetch()}>
                Retry
              </Button>
            </div>
          ) : goals.length === 0 ? (
            <output className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center">
              <HugeiconsIcon
                icon={Target02Icon}
                size={20}
                strokeWidth={1.6}
                className="text-zinc-500"
                aria-hidden
              />
              <p className="!text-[13px] !tracking-[-0.01em] text-zinc-500">No goals yet</p>
              <button
                type="button"
                onClick={() => setCreateOpen(true)}
                className="vestry-type-small inline-flex h-7 items-center gap-1.5 rounded-[8px] border border-zinc-200 bg-white px-2.5 text-zinc-700 transition-colors hover:bg-zinc-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={14}
                  strokeWidth={1.8}
                  className="shrink-0 text-zinc-500"
                  aria-hidden
                />
                <span className="font-medium tracking-[-0.01em]">New goal</span>
              </button>
            </output>
          ) : (
            <>
              <GoalPerformanceChart goals={goals} asOf={asOf} selectedGoalId={selectedId} />
              <div className="border-t border-zinc-100" />
              <GoalList
                goals={goals}
                baselineRows={baselineRows}
                selectedId={selectedId}
                onSelect={setSelectedId}
              />
            </>
          )}
        </main>
      </div>
      <GoalCreateDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        defaultCurrency={defaultCurrency}
        onCreated={setSelectedId}
      />
    </div>
  )
}
