import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { GoalCreateDialog } from '@/components/goals/GoalCreateDialog'
import { GoalFundingActions } from '@/components/goals/GoalFundingActions'
import {
  type GoalFundingBindingAction,
  GoalFundingBindingDialog,
} from '@/components/goals/GoalFundingBindingDialog'
import {
  type Goal,
  type GoalFactorAssessment,
  type GoalHealth,
  type GoalHealthSeriesPoint,
  type GoalLifecycleState,
  useGoalHealthSeries,
  useGoalHealthSeriesBatch,
  useGoals,
  useTransitionGoalLifecycle,
} from '@/components/goals/api'
import { createGoalCommandIdempotencyKey, goalExpectedState } from '@/components/goals/goalCommand'
import {
  compareGoalDecimals,
  formatGoalDecimalValue,
  goalDecimalToNumber,
} from '@/components/goals/goalDecimal'
import { Button } from '@/components/ui/Button'
import { MetricCard } from '@/components/ui/MetricCard'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { cn } from '@/lib/utils'
import {
  Add01Icon,
  Alert02Icon,
  ChartLineData02Icon,
  Target02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

const HEALTH_LABEL: Record<GoalHealth, string> = {
  healthy: 'Healthy',
  at_risk: 'At risk',
  critical: 'Critical',
  unknown: 'Unknown',
}

const HEALTH_TONE: Record<GoalHealth, string> = {
  healthy: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  at_risk: 'bg-amber-50 text-amber-700 ring-amber-200',
  critical: 'bg-rose-50 text-rose-700 ring-rose-200',
  unknown: 'bg-zinc-100 text-zinc-600 ring-zinc-200',
}

const HEALTH_DOT: Record<GoalHealth, string> = {
  healthy: 'bg-emerald-500',
  at_risk: 'bg-amber-500',
  critical: 'bg-rose-500',
  unknown: 'bg-zinc-400',
}

export const FACTOR_CHART_LINE_STYLES = {
  actual: { type: 'monotone', strokeDasharray: null },
  healthy: { type: 'stepAfter', strokeDasharray: '7 5' },
  critical: { type: 'stepAfter', strokeDasharray: '3 5' },
} as const

export const FACTOR_BOARD_SYNC_ID = 'goal-factor-board'
export const FACTOR_GAP_AREA_STYLE = {
  type: 'monotone',
  connectNulls: false,
  fill: '#a1a1aa',
  fillOpacity: 0.16,
} as const
export const FACTOR_PARTIAL_SERIES_STYLE = {
  stroke: 'transparent',
  strokeWidth: 0,
  connectNulls: false,
  dot: { r: 4, fill: '#ffffff', stroke: '#18181b', strokeWidth: 2 },
} as const

const FACTOR_BOARD_TOOLTIP_CURSOR = { stroke: '#a1a1aa', strokeDasharray: '3 3' } as const
const GOALS_WORKSPACE_LIFECYCLE_STATES = [
  'draft',
  'active',
  'paused',
] as const satisfies readonly GoalLifecycleState[]

function formatValue(value: string | number | null | undefined, unit: string) {
  const decimal = typeof value === 'number' ? String(value) : value
  return formatGoalDecimalValue(decimal, unit, { monthsLabel: 'mo' }) ?? 'Unavailable'
}

function compactValue(value: number) {
  return new Intl.NumberFormat('en-US', {
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(value)
}

function shortDate(value: string) {
  return new Intl.DateTimeFormat('en-US', { month: 'short', year: '2-digit' }).format(
    new Date(`${value}T00:00:00`)
  )
}

function HealthPill({ health }: { health: GoalHealth }) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset',
        HEALTH_TONE[health]
      )}
    >
      {HEALTH_LABEL[health]}
    </span>
  )
}

function enabledFactors(goal: Goal) {
  return goal.definition.factors.filter((factor) => factor.enabled)
}

function factorPlotValue(assessment: GoalFactorAssessment | null | undefined) {
  if (
    !assessment ||
    assessment.health === 'unknown' ||
    assessment.observation.availability !== 'available' ||
    assessment.observation.is_partial
  ) {
    return null
  }
  return goalDecimalToNumber(assessment.observation.canonical_value)
}

function factorPartialPlotValue(assessment: GoalFactorAssessment | null | undefined) {
  if (
    !assessment ||
    assessment.health === 'unknown' ||
    (!assessment.observation.is_partial && assessment.observation.availability !== 'partial')
  ) {
    return null
  }
  return goalDecimalToNumber(assessment.observation.canonical_value)
}

export function factorGapRange(actual: number | null, healthyBoundary: number | null) {
  return actual == null || healthyBoundary == null
    ? null
    : ([Math.min(actual, healthyBoundary), Math.max(actual, healthyBoundary)] as [number, number])
}

export function factorGapDecimalRange(
  actual: string | null,
  healthyBoundary: string | null
): [string, string] | null {
  if (actual === null || healthyBoundary === null) return null
  const comparison = compareGoalDecimals(actual, healthyBoundary)
  if (comparison === null) return null
  return comparison <= 0 ? [actual, healthyBoundary] : [healthyBoundary, actual]
}

function PortfolioSummary({ goals }: { goals: Goal[] }) {
  const monitoredGoals = goals.filter(
    (goal) => goal.lifecycle_state !== 'archived' && enabledFactors(goal).length > 0
  )
  const count = (health: GoalHealth) =>
    monitoredGoals.filter((goal) => (goal.assessment?.health ?? 'unknown') === health).length
  return (
    <section
      aria-label="Goal health summary"
      className="grid grid-cols-2 items-start gap-3 lg:grid-cols-4"
    >
      {(['healthy', 'at_risk', 'critical', 'unknown'] as GoalHealth[]).map((health) => (
        <MetricCard
          key={health}
          layout="compact-kpi"
          label={
            <span className="flex items-center gap-2">
              <span className={cn('size-2 rounded-full', HEALTH_DOT[health])} />
              {HEALTH_LABEL[health]}
            </span>
          }
        >
          <p
            aria-label={`${HEALTH_LABEL[health]} Goals`}
            className="text-[28px] font-light leading-none tracking-tight tabular-nums text-zinc-900"
          >
            {count(health)}
          </p>
        </MetricCard>
      ))}
    </section>
  )
}

function factorSignature(rule: Goal['definition']['factors'][number]) {
  return [
    rule.metric_key,
    JSON.stringify(rule.scope ?? { type: 'ledger' }),
    rule.window.kind,
    rule.window.months ?? '',
  ].join(':')
}

export function buildFactorHistoryRows(
  points: GoalHealthSeriesPoint[],
  currentRule: Goal['definition']['factors'][number]
) {
  const signature = factorSignature(currentRule)
  return points.map((point) => {
    const rule = point.factor_rules.find(
      (candidate) => candidate.enabled && factorSignature(candidate) === signature
    )
    const assessment = rule
      ? point.factors.find((factor) => factor.factor_rule_id === rule.id)
      : null
    return {
      date: point.period_end,
      definitionEffectiveFrom: point.definition_effective_from,
      actual: factorPlotValue(assessment),
      actualDecimal:
        assessment?.observation.availability === 'available' &&
        !assessment.observation.is_partial &&
        assessment.health !== 'unknown'
          ? assessment.observation.canonical_value
          : null,
      partialActual: factorPartialPlotValue(assessment),
      partialActualDecimal:
        assessment &&
        assessment.health !== 'unknown' &&
        (assessment.observation.is_partial || assessment.observation.availability === 'partial')
          ? assessment.observation.canonical_value
          : null,
      healthy: goalDecimalToNumber(rule?.healthy_boundary),
      healthyDecimal: rule?.healthy_boundary ?? null,
      critical: goalDecimalToNumber(rule?.critical_boundary),
      criticalDecimal: rule?.critical_boundary ?? null,
      gap: goalDecimalToNumber(assessment?.signed_gap),
      gapDecimal: assessment?.signed_gap ?? null,
      health: assessment?.health ?? 'unknown',
      availability: assessment?.observation.availability ?? 'unavailable',
    }
  })
}

export function goalHistoryStartDate(asOf: string, months: number) {
  const [year, month] = asOf.split('-').map(Number)
  const inclusiveMonths = Math.min(60, Math.max(1, Math.trunc(months)))
  return new Date(Date.UTC(year, month - inclusiveMonths, 1)).toISOString().slice(0, 10)
}

export function goalHistoryRangeError(startDate: string, endDate: string, asOf: string) {
  if (!startDate || !endDate) return 'Choose both a start and end date.'
  if (startDate > endDate) return 'Custom range start must be on or before its end.'
  if (endDate > asOf) return `Custom range cannot end after ${asOf}.`
  const [startYear, startMonth] = startDate.split('-').map(Number)
  const [endYear, endMonth] = endDate.split('-').map(Number)
  const inclusiveMonths = (endYear - startYear) * 12 + endMonth - startMonth + 1
  if (inclusiveMonths > 60) {
    return 'Custom range cannot exceed 60 inclusive calendar months.'
  }
  return null
}

function PortfolioFactorBoard({ goals, asOf }: { goals: Goal[]; asOf: string }) {
  const monitored = goals.filter(
    (goal) => goal.lifecycle_state !== 'archived' && enabledFactors(goal).length > 0
  )
  const [range, setRange] = useState<3 | 6 | 12 | 'custom'>(12)
  const [customStart, setCustomStart] = useState(() => goalHistoryStartDate(asOf, 12))
  const [customEnd, setCustomEnd] = useState(asOf)
  useEffect(() => {
    setCustomStart(goalHistoryStartDate(asOf, 12))
    setCustomEnd(asOf)
  }, [asOf])
  const startDate = range === 'custom' ? customStart : goalHistoryStartDate(asOf, range)
  const endDate = range === 'custom' ? customEnd : asOf
  const rangeError = range === 'custom' ? goalHistoryRangeError(startDate, endDate, asOf) : null
  const seriesQuery = useGoalHealthSeriesBatch(rangeError ? [] : monitored.map((goal) => goal.id), {
    startDate,
    endDate,
  })
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const [pinnedId, setPinnedId] = useState<string | null>(null)
  const highlightedId = hoveredId ?? pinnedId
  const seriesByGoal = new Map(
    (seriesQuery.data?.series ?? []).map((series) => [series.goal_id, series] as const)
  )
  const groups = new Map<
    string,
    Array<{ goal: Goal; rule: Goal['definition']['factors'][number] }>
  >()
  for (const goal of monitored) {
    for (const rule of enabledFactors(goal)) {
      const key = factorSignature(rule)
      groups.set(key, [...(groups.get(key) ?? []), { goal, rule }])
    }
  }

  if (monitored.length === 0) return null
  return (
    <section aria-label="Factor health board">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-4">
        <h2 className="text-[13px] font-medium text-zinc-900">Factor health</h2>
        <div className="space-y-2">
          <div className="flex flex-wrap justify-end gap-1" aria-label="Factor history period">
            {([3, 6, 12] as const).map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => setRange(preset)}
                aria-pressed={range === preset}
                className={cn(
                  'rounded-md px-2.5 py-1 text-xs font-medium',
                  range === preset ? 'bg-zinc-100 text-zinc-900' : 'text-zinc-500 hover:bg-zinc-50'
                )}
              >
                {preset}M
              </button>
            ))}
            <button
              type="button"
              onClick={() => setRange('custom')}
              aria-pressed={range === 'custom'}
              className={cn(
                'rounded-md px-2.5 py-1 text-xs font-medium',
                range === 'custom' ? 'bg-zinc-100 text-zinc-900' : 'text-zinc-500 hover:bg-zinc-50'
              )}
            >
              Custom
            </button>
          </div>
          {range === 'custom' ? (
            <div className="flex flex-wrap justify-end gap-2">
              <label className="text-[11px] text-zinc-500">
                Custom start
                <input
                  type="date"
                  value={customStart}
                  min={goalHistoryStartDate(customEnd || asOf, 60)}
                  max={customEnd || asOf}
                  onChange={(event) => setCustomStart(event.target.value)}
                  className="ml-1.5 h-8 rounded-[9px] border border-zinc-200 bg-white px-2.5 text-[13px] text-zinc-700"
                />
              </label>
              <label className="text-[11px] text-zinc-500">
                Custom end
                <input
                  type="date"
                  value={customEnd}
                  min={customStart}
                  max={asOf}
                  onChange={(event) => setCustomEnd(event.target.value)}
                  className="ml-1.5 h-8 rounded-[9px] border border-zinc-200 bg-white px-2.5 text-[13px] text-zinc-700"
                />
              </label>
            </div>
          ) : null}
          <div className="flex flex-wrap justify-end gap-2">
            {monitored.map((goal) => {
              const selected = highlightedId === goal.id
              return (
                <button
                  key={goal.id}
                  type="button"
                  onMouseEnter={() => setHoveredId(goal.id)}
                  onMouseLeave={() => setHoveredId(null)}
                  onFocus={() => setHoveredId(goal.id)}
                  onBlur={() => setHoveredId(null)}
                  onClick={() => setPinnedId((current) => (current === goal.id ? null : goal.id))}
                  aria-pressed={pinnedId === goal.id}
                  data-highlighted={selected}
                  className={cn(
                    'rounded-full border-[0.5px] border-black/[0.08] px-3 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
                    selected
                      ? 'bg-zinc-100 text-zinc-950'
                      : 'bg-white text-zinc-600 hover:bg-zinc-50'
                  )}
                >
                  {goal.definition.title}
                </button>
              )
            })}
          </div>
        </div>
      </div>
      {rangeError ? (
        <p className="mt-5 text-center text-xs text-red-600" role="alert">
          {rangeError}
        </p>
      ) : seriesQuery.isLoading ? (
        <div className="mt-5 grid gap-5 xl:grid-cols-2" aria-label="Loading factor health history">
          <div className="h-72 animate-pulse rounded-xl bg-zinc-100" />
          <div className="h-72 animate-pulse rounded-xl bg-zinc-100" />
        </div>
      ) : seriesQuery.isError ? (
        <div className="mt-5 flex min-h-32 items-center justify-center" role="alert">
          <VestryStatusPill
            tone="warning"
            icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
          >
            Factor health history could not be loaded.
          </VestryStatusPill>
        </div>
      ) : (seriesQuery.data?.series ?? []).every((series) => series.points.length === 0) ? (
        <output className="mt-5 flex min-h-32 items-center justify-center text-xs text-zinc-500">
          No factor health history is available for this period.
        </output>
      ) : (
        <div className="grid gap-3 xl:grid-cols-2">
          {[...groups.entries()].map(([signature, entries]) => {
            const first = entries[0]
            const dates = new Map<
              string,
              Record<string, string | number | null | [number, number] | [string, string]>
            >()
            for (const { goal, rule } of entries) {
              for (const point of seriesByGoal.get(goal.id)?.points ?? []) {
                const pointRule = point.factor_rules.find(
                  (candidate) =>
                    candidate.enabled && factorSignature(candidate) === factorSignature(rule)
                )
                const assessment = pointRule
                  ? point.factors.find((candidate) => candidate.factor_rule_id === pointRule.id)
                  : null
                const row = dates.get(point.period_end) ?? { date: point.period_end }
                const actual = factorPlotValue(assessment)
                const partialActual = factorPartialPlotValue(assessment)
                const actualDecimal =
                  actual === null ? null : assessment?.observation.canonical_value
                const partialActualDecimal =
                  partialActual === null ? null : assessment?.observation.canonical_value
                if (row.actual == null && actual != null) {
                  row.actual = actual
                  row.actualDecimal = actualDecimal ?? null
                }
                if (row.partialActual == null && partialActual != null) {
                  row.partialActual = partialActual
                  row.partialActualDecimal = partialActualDecimal ?? null
                }
                const healthyDecimal = pointRule?.healthy_boundary ?? null
                const criticalDecimal = pointRule?.critical_boundary ?? null
                const healthy = goalDecimalToNumber(healthyDecimal)
                row[`actual:${goal.id}`] = actual
                row[`actualDecimal:${goal.id}`] = actualDecimal ?? null
                row[`partialActual:${goal.id}`] = partialActual
                row[`partialActualDecimal:${goal.id}`] = partialActualDecimal ?? null
                row[`healthy:${goal.id}`] = healthy
                row[`healthyDecimal:${goal.id}`] = healthyDecimal
                row[`critical:${goal.id}`] = goalDecimalToNumber(criticalDecimal)
                row[`criticalDecimal:${goal.id}`] = criticalDecimal
                row[`gap:${goal.id}`] = factorGapRange(actual, healthy)
                row[`gapDecimal:${goal.id}`] = factorGapDecimalRange(
                  actualDecimal ?? null,
                  healthyDecimal
                )
                row[`definitionEffectiveFrom:${goal.id}`] = point.definition_effective_from
                dates.set(point.period_end, row)
              }
            }
            const rows = [...dates.values()].sort((a, b) =>
              String(a.date).localeCompare(String(b.date))
            )
            const focused = entries.find((entry) => entry.goal.id === highlightedId) ?? first
            const focusedSeries = seriesByGoal.get(focused.goal.id)
            const latestPoint = focusedSeries?.points.at(-1)
            const latestRule = latestPoint?.factor_rules.find(
              (rule) => rule.enabled && factorSignature(rule) === factorSignature(focused.rule)
            )
            const latestAssessment = latestRule
              ? latestPoint?.factors.find((factor) => factor.factor_rule_id === latestRule.id)
              : null
            const latestGap = goalDecimalToNumber(latestAssessment?.signed_gap)
            const latestGapDecimal = latestAssessment?.signed_gap ?? null
            const highlightedEntry = entries.find((entry) => entry.goal.id === highlightedId)
            return (
              <VestryCard key={signature} padding="md">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <h3 className="text-sm font-medium text-zinc-900">{first.rule.label}</h3>
                    <p className="mt-1 text-xs capitalize text-zinc-500">
                      {first.rule.window.kind.replaceAll('_', ' ')}
                      {first.rule.window.months ? ` · ${first.rule.window.months} months` : ''}
                    </p>
                  </div>
                  {latestAssessment ? (
                    <div className="text-right">
                      <p className="text-sm font-medium tabular-nums text-zinc-900">
                        {formatValue(latestAssessment.observation.canonical_value, first.rule.unit)}
                      </p>
                      <p
                        className={cn(
                          'mt-1 text-xs tabular-nums',
                          latestGap !== null && latestGap < 0 ? 'text-rose-600' : 'text-zinc-500'
                        )}
                      >
                        Gap {latestGap !== null && latestGap >= 0 ? '+' : ''}
                        {formatValue(latestGapDecimal, first.rule.unit)}
                        {latestAssessment.observation.is_partial ? ' · Partial period' : ''}
                      </p>
                    </div>
                  ) : null}
                </div>
                <div className="mt-4 h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <ComposedChart
                      data={rows}
                      margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
                      syncId={FACTOR_BOARD_SYNC_ID}
                      syncMethod="value"
                    >
                      <CartesianGrid vertical={false} stroke="#e4e4e7" strokeDasharray="2 4" />
                      <XAxis
                        dataKey="date"
                        tickFormatter={shortDate}
                        tickLine={false}
                        axisLine={false}
                        fontSize={10}
                      />
                      <YAxis
                        tickFormatter={compactValue}
                        tickLine={false}
                        axisLine={false}
                        width={48}
                        fontSize={10}
                      />
                      <Tooltip
                        cursor={FACTOR_BOARD_TOOLTIP_CURSOR}
                        labelFormatter={(label) => shortDate(String(label))}
                        formatter={(value, name, item) => {
                          const tooltipItem = item as {
                            dataKey?: string
                            payload?: Record<
                              string,
                              string | number | null | [number, number] | [string, string]
                            >
                          }
                          const dataKey = tooltipItem.dataKey ?? ''
                          const decimalKey =
                            dataKey === 'actual'
                              ? 'actualDecimal'
                              : dataKey === 'partialActual'
                                ? 'partialActualDecimal'
                                : dataKey.startsWith('healthy:')
                                  ? dataKey.replace('healthy:', 'healthyDecimal:')
                                  : dataKey.startsWith('critical:')
                                    ? dataKey.replace('critical:', 'criticalDecimal:')
                                    : dataKey.startsWith('gap:')
                                      ? dataKey.replace('gap:', 'gapDecimal:')
                                      : ''
                          const exactValue = decimalKey
                            ? tooltipItem.payload?.[decimalKey]
                            : undefined
                          const displaySource = exactValue ?? value
                          const displayValue = Array.isArray(displaySource)
                            ? `${formatValue(displaySource[0], first.rule.unit)} – ${formatValue(displaySource[1], first.rule.unit)}`
                            : formatValue(displaySource as string | number, first.rule.unit)
                          const goalId = dataKey.includes(':')
                            ? dataKey.slice(dataKey.indexOf(':') + 1)
                            : null
                          const definitionEffectiveFrom = goalId
                            ? tooltipItem.payload?.[`definitionEffectiveFrom:${goalId}`]
                            : null
                          const boundaryRevision =
                            (dataKey.startsWith('healthy:') || dataKey.startsWith('critical:')) &&
                            typeof definitionEffectiveFrom === 'string'
                              ? ` · Definition effective ${shortDate(definitionEffectiveFrom)}`
                              : ''
                          return [
                            `${displayValue}${name === 'Partial actual' ? ' · Partial' : ''}${boundaryRevision}`,
                            String(name).replace(' healthy', '').replace(' critical', ''),
                          ]
                        }}
                        contentStyle={{ borderRadius: 12, borderColor: '#e4e4e7', fontSize: 11 }}
                      />
                      {highlightedEntry ? (
                        <Area
                          type={FACTOR_GAP_AREA_STYLE.type}
                          dataKey={`gap:${highlightedEntry.goal.id}`}
                          name={`${highlightedEntry.goal.definition.title} actual-to-healthy gap`}
                          stroke="none"
                          fill={FACTOR_GAP_AREA_STYLE.fill}
                          fillOpacity={FACTOR_GAP_AREA_STYLE.fillOpacity}
                          connectNulls={FACTOR_GAP_AREA_STYLE.connectNulls}
                          isAnimationActive={false}
                        />
                      ) : null}
                      <Line
                        type={FACTOR_CHART_LINE_STYLES.actual.type}
                        dataKey="actual"
                        name="Actual"
                        stroke="#18181b"
                        strokeWidth={2.4}
                        dot={false}
                        connectNulls={false}
                        isAnimationActive={false}
                      />
                      <Line
                        type={FACTOR_CHART_LINE_STYLES.actual.type}
                        dataKey="partialActual"
                        name="Partial actual"
                        stroke={FACTOR_PARTIAL_SERIES_STYLE.stroke}
                        strokeWidth={FACTOR_PARTIAL_SERIES_STYLE.strokeWidth}
                        dot={FACTOR_PARTIAL_SERIES_STYLE.dot}
                        activeDot={FACTOR_PARTIAL_SERIES_STYLE.dot}
                        connectNulls={FACTOR_PARTIAL_SERIES_STYLE.connectNulls}
                        isAnimationActive={false}
                      />
                      {entries.flatMap(({ goal }) => {
                        const emphasized = highlightedId === goal.id
                        const opacity = highlightedId ? (emphasized ? 1 : 0.1) : 0.28
                        return [
                          <Line
                            key={`healthy:${goal.id}`}
                            type={FACTOR_CHART_LINE_STYLES.healthy.type}
                            dataKey={`healthy:${goal.id}`}
                            name={`${goal.definition.title} healthy`}
                            stroke={emphasized ? '#16a34a' : '#71717a'}
                            strokeOpacity={opacity}
                            strokeWidth={emphasized ? 2 : 1.2}
                            strokeDasharray={FACTOR_CHART_LINE_STYLES.healthy.strokeDasharray}
                            dot={false}
                            connectNulls={false}
                            isAnimationActive={false}
                          />,
                          <Line
                            key={`critical:${goal.id}`}
                            type={FACTOR_CHART_LINE_STYLES.critical.type}
                            dataKey={`critical:${goal.id}`}
                            name={`${goal.definition.title} critical`}
                            stroke={emphasized ? '#e11d48' : '#a1a1aa'}
                            strokeOpacity={opacity}
                            strokeWidth={emphasized ? 2 : 1.2}
                            strokeDasharray={FACTOR_CHART_LINE_STYLES.critical.strokeDasharray}
                            dot={false}
                            connectNulls={false}
                            isAnimationActive={false}
                          />,
                        ]
                      })}
                    </ComposedChart>
                  </ResponsiveContainer>
                </div>
              </VestryCard>
            )
          })}
        </div>
      )}
    </section>
  )
}

function GoalRail({
  goals,
  selectedId,
  onSelect,
}: {
  goals: Goal[]
  selectedId: string | null
  onSelect: (id: string) => void
}) {
  return (
    <VestryCard className="overflow-hidden" aria-label="Goal portfolio">
      <div className="flex items-center justify-between border-b border-zinc-100 px-4 py-3">
        <h2 className="text-[13px] font-medium tracking-[-0.01em] text-zinc-900">Goals</h2>
        <span className="text-xs tabular-nums text-zinc-400">{goals.length}</span>
      </div>
      <div className="divide-y divide-zinc-100">
        {goals.map((goal) => {
          const health = goal.assessment?.health ?? 'unknown'
          const hasFactorHealth = enabledFactors(goal).length > 0
          const hasDisabledFactors = goal.definition.factors.length > 0 && !hasFactorHealth
          const selected = goal.id === selectedId
          return (
            <button
              key={goal.id}
              type="button"
              onClick={() => onSelect(goal.id)}
              aria-pressed={selected}
              className={cn(
                'w-full px-4 py-3 text-left transition-colors hover:bg-zinc-100/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-300',
                selected && 'bg-[#504B04]/[0.06] text-zinc-950 hover:bg-[#504B04]/[0.09]'
              )}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-[13px] font-medium tracking-[-0.01em]">
                    {goal.definition.title}
                  </p>
                  <p
                    className={cn(
                      'mt-1 text-xs capitalize text-zinc-500',
                      selected && 'text-zinc-500'
                    )}
                  >
                    {goal.definition.importance} · {goal.lifecycle_state}
                  </p>
                </div>
                {hasFactorHealth ? (
                  <span className={cn('mt-1 size-2 shrink-0 rounded-full', HEALTH_DOT[health])} />
                ) : (
                  <span className="shrink-0 text-[11px] text-zinc-500">
                    {hasDisabledFactors ? 'Factors disabled' : 'Funding-only'}
                  </span>
                )}
              </div>
            </button>
          )
        })}
      </div>
    </VestryCard>
  )
}

function GoalLifecycleControl({ goal }: { goal: Goal }) {
  const transition = useTransitionGoalLifecycle()
  const expectedState = goalExpectedState(goal)
  const commandSignature = JSON.stringify([goal.id, expectedState])
  const commandRef = useRef<{ signature: string; key: string } | null>(null)
  if (commandRef.current?.signature !== commandSignature) {
    commandRef.current = {
      signature: commandSignature,
      key: createGoalCommandIdempotencyKey('lifecycle', goal.id),
    }
  }
  const lifecycleCommandKey = commandRef.current.key
  const options: GoalLifecycleState[] = goal.allowed_lifecycle_targets
  if (options.length === 0) return null
  return (
    <Select
      value={goal.lifecycle_state}
      disabled={transition.isPending}
      onValueChange={(value) =>
        transition.mutate({
          goal_id: goal.id,
          idempotency_key: lifecycleCommandKey,
          expected_state: expectedState,
          to_state: value as GoalLifecycleState,
          reason: 'Changed from Goals workspace',
        })
      }
    >
      <SelectTrigger className="h-8 w-32 rounded-[9px] text-[13px] capitalize">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={goal.lifecycle_state}>{goal.lifecycle_state}</SelectItem>
        {options.map((state) => (
          <SelectItem key={state} value={state}>
            {state}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

function FactorTable({ goal }: { goal: Goal }) {
  const assessments = new Map(
    (goal.assessment?.factors ?? []).map((factor) => [factor.factor_rule_id, factor])
  )
  return (
    <VestryCard className="overflow-hidden">
      <div className="border-b border-zinc-100 px-5 py-4">
        <h2 className="text-[13px] font-medium tracking-[-0.01em] text-zinc-900">Factor matrix</h2>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-left text-[13px]">
          <thead className="bg-zinc-50 text-xs text-zinc-500">
            <tr>
              <th className="px-5 py-3 font-medium">Factor</th>
              <th className="px-4 py-3 font-medium">Actual</th>
              <th className="px-4 py-3 font-medium">Gap</th>
              <th className="px-4 py-3 font-medium">Healthy boundary</th>
              <th className="px-4 py-3 font-medium">Critical boundary</th>
              <th className="px-4 py-3 font-medium">Effect</th>
              <th className="px-5 py-3 text-right font-medium">Health</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-100">
            {goal.definition.factors.map((rule) => {
              const assessment = assessments.get(rule.id)
              const signedGap = goalDecimalToNumber(assessment?.signed_gap)
              return (
                <tr key={rule.id}>
                  <td className="px-5 py-4">
                    <div className="flex items-center gap-2">
                      <p className="font-medium text-zinc-900">{rule.label}</p>
                      {!rule.enabled ? (
                        <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[10px] font-medium text-zinc-500">
                          Disabled
                        </span>
                      ) : null}
                    </div>
                    <p className="mt-1 text-xs capitalize text-zinc-500">
                      {rule.presentation_role} · {rule.window.kind.replaceAll('_', ' ')}
                    </p>
                  </td>
                  <td className="px-4 py-4 tabular-nums text-zinc-900">
                    {rule.enabled
                      ? formatValue(assessment?.observation.canonical_value, rule.unit)
                      : 'Not assessed'}
                    {rule.enabled && assessment?.observation.is_partial ? (
                      <span className="ml-1.5 text-xs text-amber-600">Partial</span>
                    ) : null}
                  </td>
                  <td
                    className={cn(
                      'px-4 py-4 tabular-nums',
                      signedGap !== null && signedGap < 0 ? 'text-rose-600' : 'text-zinc-600'
                    )}
                  >
                    {!rule.enabled
                      ? 'Not assessed'
                      : signedGap == null
                        ? 'Unavailable'
                        : `${signedGap >= 0 ? '+' : ''}${formatValue(assessment?.signed_gap, rule.unit)}`}
                  </td>
                  <td className="px-4 py-4 tabular-nums text-zinc-600">
                    {rule.direction === 'at_least' ? '≥ ' : '≤ '}
                    {formatValue(rule.healthy_boundary, rule.unit)}
                  </td>
                  <td className="px-4 py-4 tabular-nums text-zinc-600">
                    {rule.direction === 'at_least' ? '< ' : '> '}
                    {formatValue(rule.critical_boundary, rule.unit)}
                  </td>
                  <td className="px-4 py-4 capitalize text-zinc-500">{rule.health_effect}</td>
                  <td className="px-5 py-4 text-right">
                    {rule.enabled ? (
                      <HealthPill health={assessment?.health ?? 'unknown'} />
                    ) : (
                      <span className="text-xs text-zinc-500">Disabled</span>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </VestryCard>
  )
}

function FactorChart({ goal }: { goal: Goal }) {
  const availableFactors = enabledFactors(goal)
  const [factorRuleId, setFactorRuleId] = useState(availableFactors[0]?.id ?? '')
  useEffect(() => {
    setFactorRuleId(enabledFactors(goal)[0]?.id ?? '')
  }, [goal.id, goal.definition.id])
  const series = useGoalHealthSeries(goal.id)
  const currentRule = availableFactors.find((rule) => rule.id === factorRuleId)
  const rows = useMemo(
    () => (currentRule ? buildFactorHistoryRows(series.data?.points ?? [], currentRule) : []),
    [currentRule, series.data]
  )

  return (
    <VestryCard padding="md">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-center gap-2">
          <HugeiconsIcon icon={ChartLineData02Icon} size={15} strokeWidth={1.6} aria-hidden />
          <h2 className="text-[13px] font-medium tracking-[-0.01em] text-zinc-900">
            Factor history
          </h2>
        </div>
        {availableFactors.length > 0 ? (
          <Select value={factorRuleId} onValueChange={setFactorRuleId}>
            <SelectTrigger
              className="h-8 w-52 rounded-[9px] text-[13px]"
              aria-label="Factor history series"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {availableFactors.map((factor) => (
                <SelectItem key={factor.id} value={factor.id}>
                  {factor.label}
                  {availableFactors.filter(
                    (candidate) => candidate.metric_key === factor.metric_key
                  ).length > 1
                    ? ` · ${factor.window.kind === 'trailing_months' ? `${factor.window.months} months` : factor.window.kind.replaceAll('_', ' ')}`
                    : ''}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : null}
      </div>
      {series.isLoading ? (
        <div className="mt-5 h-72 animate-pulse rounded-xl bg-zinc-100" />
      ) : series.isError ? (
        <div className="mt-5 flex h-72 items-center justify-center" role="alert">
          <VestryStatusPill
            tone="warning"
            icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
          >
            Factor history could not be loaded.
          </VestryStatusPill>
        </div>
      ) : !currentRule || rows.length === 0 ? (
        <div className="mt-5 flex h-72 items-center justify-center rounded-xl border border-dashed border-zinc-200 text-sm text-zinc-500">
          No factor history is available.
        </div>
      ) : (
        <div className="mt-5 h-72 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={rows} margin={{ top: 12, right: 12, bottom: 4, left: 4 }}>
              <CartesianGrid vertical={false} stroke="#e4e4e7" strokeDasharray="2 4" />
              <XAxis
                dataKey="date"
                tickFormatter={shortDate}
                tickLine={false}
                axisLine={false}
                fontSize={11}
              />
              <YAxis
                tickFormatter={compactValue}
                tickLine={false}
                axisLine={false}
                width={54}
                fontSize={11}
              />
              <Tooltip
                labelFormatter={(label) => shortDate(String(label))}
                formatter={(value, name, item) => {
                  const row = item.payload as {
                    gap?: number | null
                    gapDecimal?: string | null
                    health?: string
                    availability?: string
                    definitionEffectiveFrom?: string
                    actualDecimal?: string | null
                    partialActualDecimal?: string | null
                    healthyDecimal?: string | null
                    criticalDecimal?: string | null
                  }
                  const suffix =
                    name === 'Actual' && row.gap != null
                      ? ` · Gap ${row.gap >= 0 ? '+' : ''}${formatValue(row.gapDecimal, currentRule.unit)} · ${HEALTH_LABEL[(row.health as GoalHealth) ?? 'unknown']}${row.availability === 'partial' ? ' · Partial period' : ''}`
                      : name === 'Partial actual'
                        ? ' · Partial'
                        : (name === 'Healthy boundary' || name === 'Critical boundary') &&
                            row.definitionEffectiveFrom
                          ? ` · Definition effective ${shortDate(row.definitionEffectiveFrom)}`
                          : ''
                  const exactValue =
                    name === 'Actual'
                      ? row.actualDecimal
                      : name === 'Partial actual'
                        ? row.partialActualDecimal
                        : name === 'Healthy boundary'
                          ? row.healthyDecimal
                          : name === 'Critical boundary'
                            ? row.criticalDecimal
                            : null
                  return [
                    `${formatValue(exactValue ?? (value as string | number), currentRule.unit)}${suffix}`,
                    name,
                  ]
                }}
                contentStyle={{ borderRadius: 12, borderColor: '#e4e4e7', fontSize: 12 }}
              />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Line
                type={FACTOR_CHART_LINE_STYLES.actual.type}
                dataKey="actual"
                name="Actual"
                stroke="#18181b"
                strokeWidth={2.5}
                dot={false}
                connectNulls={false}
              />
              <Line
                type={FACTOR_CHART_LINE_STYLES.actual.type}
                dataKey="partialActual"
                name="Partial actual"
                stroke={FACTOR_PARTIAL_SERIES_STYLE.stroke}
                strokeWidth={FACTOR_PARTIAL_SERIES_STYLE.strokeWidth}
                dot={FACTOR_PARTIAL_SERIES_STYLE.dot}
                activeDot={FACTOR_PARTIAL_SERIES_STYLE.dot}
                connectNulls={FACTOR_PARTIAL_SERIES_STYLE.connectNulls}
                isAnimationActive={false}
              />
              <Line
                type={FACTOR_CHART_LINE_STYLES.healthy.type}
                dataKey="healthy"
                name="Healthy boundary"
                stroke="#16a34a"
                strokeWidth={1.5}
                strokeDasharray={FACTOR_CHART_LINE_STYLES.healthy.strokeDasharray}
                dot={false}
                connectNulls={false}
              />
              <Line
                type={FACTOR_CHART_LINE_STYLES.critical.type}
                dataKey="critical"
                name="Critical boundary"
                stroke="#e11d48"
                strokeWidth={1.5}
                strokeDasharray={FACTOR_CHART_LINE_STYLES.critical.strokeDasharray}
                dot={false}
                connectNulls={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </VestryCard>
  )
}

function FundingPanel({ goal }: { goal: Goal }) {
  const [bindingAction, setBindingAction] = useState<GoalFundingBindingAction | null>(null)
  const plan = goal.definition.funding_plan
  const funding = goal.funding
  if (!plan) return null
  const currency = plan.currency
  const currentAmount = goalDecimalToNumber(funding?.current_amount)
  const targetAmount = goalDecimalToNumber(plan.target_amount)
  const ratio =
    funding && currentAmount !== null && targetAmount !== null && targetAmount > 0
      ? Math.max(0, Math.min(1, currentAmount / targetAmount))
      : null
  const virtualFundsNeedRelease =
    funding?.funding_mode === 'virtual' && compareGoalDecimals(funding.current_amount, '0') === 1
  return (
    <>
      <VestryCard padding="md">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-[13px] font-medium tracking-[-0.01em] text-zinc-900">Funding</h2>
            <p className="mt-3 text-[28px] font-light leading-none tracking-tight tabular-nums text-zinc-900">
              {funding ? formatValue(funding.current_amount, currency) : 'No account bound'}
            </p>
            <p className="mt-2 text-[13px] text-zinc-500">
              {plan.target_amount
                ? `Target ${formatValue(plan.target_amount, currency)}`
                : `Open-ended · ${currency}`}
              {funding ? ` · ${funding.funding_account.name}` : ''}
            </p>
          </div>
          {funding ? (
            <GoalFundingActions goal={{ ...goal, funding }} />
          ) : goal.lifecycle_state !== 'archived' ? (
            <Button type="button" size="sm" onClick={() => setBindingAction('bind')}>
              Bind funding account
            </Button>
          ) : null}
        </div>
        {ratio != null ? (
          <div className="mt-5">
            <div className="h-2 overflow-hidden rounded-full bg-zinc-100">
              <div
                className="h-full rounded-full bg-zinc-900"
                style={{ width: `${ratio * 100}%` }}
              />
            </div>
            <p className="mt-2 text-xs tabular-nums text-zinc-500">
              {Math.round(ratio * 100)}% funded
            </p>
          </div>
        ) : null}
        {funding && goal.lifecycle_state !== 'archived' ? (
          <div className="mt-4 border-t border-zinc-100 pt-4">
            {virtualFundsNeedRelease ? (
              <p className="text-xs leading-5 text-zinc-500">
                Release all funds before changing or removing this funding account.
              </p>
            ) : (
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => setBindingAction('rebind')}
                >
                  Change binding
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="text-zinc-500"
                  onClick={() => setBindingAction('unbind')}
                >
                  Remove binding
                </Button>
              </div>
            )}
          </div>
        ) : null}
      </VestryCard>
      {bindingAction ? (
        <GoalFundingBindingDialog
          goal={goal}
          action={bindingAction}
          onClose={() => setBindingAction(null)}
        />
      ) : null}
    </>
  )
}

function GoalDetail({ goal }: { goal: Goal }) {
  const activeFactors = enabledFactors(goal)
  const primary = activeFactors.find((factor) => factor.presentation_role === 'primary')
  const primaryAssessment = goal.assessment?.factors.find(
    (factor) => factor.factor_rule_id === primary?.id
  )
  const archive = useTransitionGoalLifecycle()
  const archiveExpectedState = goalExpectedState(goal)
  const archiveCommandSignature = JSON.stringify([goal.id, archiveExpectedState])
  const archiveCommandRef = useRef<{ signature: string; key: string } | null>(null)
  if (archiveCommandRef.current?.signature !== archiveCommandSignature) {
    archiveCommandRef.current = {
      signature: archiveCommandSignature,
      key: createGoalCommandIdempotencyKey('archive', goal.id),
    }
  }
  const archiveCommandKey = archiveCommandRef.current.key
  return (
    <div className="min-w-0 space-y-5">
      <VestryCard padding="md">
        <div className="flex flex-wrap items-start justify-between gap-5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              {activeFactors.length > 0 ? (
                <HealthPill health={goal.assessment?.health ?? 'unknown'} />
              ) : (
                <span className="rounded-full bg-zinc-100 px-2.5 py-1 text-xs font-medium text-zinc-600 ring-1 ring-inset ring-zinc-200">
                  {goal.definition.factors.length > 0 ? 'Factors disabled' : 'Funding-only'}
                </span>
              )}
              <span className="text-xs capitalize text-zinc-500">{goal.definition.importance}</span>
            </div>
            <h2 className="mt-3 text-xl font-medium tracking-[-0.025em] text-zinc-950">
              {goal.definition.title}
            </h2>
            {goal.definition.purpose ? (
              <p className="mt-1.5 max-w-3xl text-[13px] leading-5 text-zinc-500">
                {goal.definition.purpose}
              </p>
            ) : null}
          </div>
          <GoalLifecycleControl goal={goal} />
        </div>
        {!goal.funding && goal.lifecycle_state !== 'archived' ? (
          <div className="mt-4 flex justify-end">
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={archive.isPending}
              className="text-zinc-500"
              onClick={() =>
                archive.mutate({
                  goal_id: goal.id,
                  idempotency_key: archiveCommandKey,
                  expected_state: archiveExpectedState,
                  to_state: 'archived',
                  reason: 'Archived from Goals workspace',
                })
              }
            >
              Archive goal
            </Button>
          </div>
        ) : null}
      </VestryCard>
      <section className="grid gap-3 sm:grid-cols-3" aria-label="Selected goal summary">
        <MetricCard layout="compact-kpi" label="Primary actual">
          <p className="text-lg font-medium tabular-nums text-zinc-950">
            {primary
              ? formatValue(primaryAssessment?.observation.canonical_value, primary.unit)
              : goal.definition.factors.length > 0
                ? 'Factors disabled'
                : 'Funding-only'}
          </p>
        </MetricCard>
        <MetricCard layout="compact-kpi" label="Completeness">
          <p className="text-lg font-medium capitalize text-zinc-950">
            {activeFactors.length > 0 ? (goal.assessment?.completeness ?? 'none') : 'Not assessed'}
          </p>
        </MetricCard>
        <MetricCard layout="compact-kpi" label="Effective from">
          <p className="text-lg font-medium tabular-nums text-zinc-950">
            {goal.definition.effective_from}
          </p>
        </MetricCard>
      </section>
      {activeFactors.length > 0 ? <FactorChart goal={goal} /> : null}
      {goal.definition.factors.length > 0 ? <FactorTable goal={goal} /> : null}
      <FundingPanel goal={goal} />
    </div>
  )
}

export default function GoalsPage() {
  const portfolio = useGoals(GOALS_WORKSPACE_LIFECYCLE_STATES)
  const goals = portfolio.data?.goals ?? []
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [createOpen, setCreateOpen] = useState(false)

  useEffect(() => {
    if (goals.length === 0) {
      setSelectedId(null)
      return
    }
    if (!selectedId || !goals.some((goal) => goal.id === selectedId)) setSelectedId(goals[0].id)
  }, [goals, selectedId])

  const selected = goals.find((goal) => goal.id === selectedId) ?? null
  const defaultCurrency =
    goals.find((goal) => goal.definition.funding_plan)?.definition.funding_plan?.currency ??
    goals
      .flatMap((goal) => goal.definition.factors)
      .find((factor) => /^[A-Z]{3}$/.test(factor.unit))?.unit ??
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
          className="vestry-page-container flex min-h-full w-full flex-col gap-8 overflow-x-hidden p-4 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Goals"
        >
          <h1 className="sr-only">Goals</h1>
          {portfolio.isLoading ? (
            <>
              <section
                className="grid grid-cols-2 items-start gap-3 lg:grid-cols-4"
                aria-label="Loading goal health summary"
              >
                {[0, 1, 2, 3].map((index) => (
                  <MetricCard key={index} layout="compact-kpi">
                    <div className="h-7 w-12 animate-pulse rounded-md bg-zinc-100" />
                  </MetricCard>
                ))}
              </section>
              <div className="grid gap-5 lg:grid-cols-[280px_minmax(0,1fr)]">
                <div className="h-80 animate-pulse rounded-[18px] bg-zinc-100" />
                <div className="h-[520px] animate-pulse rounded-[18px] bg-zinc-100" />
              </div>
            </>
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
              <p className="text-[13px] tracking-[-0.01em] text-zinc-500">No goals yet</p>
              <Button variant="outline" size="sm" onClick={() => setCreateOpen(true)}>
                <HugeiconsIcon icon={Add01Icon} size={14} strokeWidth={1.7} aria-hidden />
                New goal
              </Button>
            </output>
          ) : (
            <>
              <PortfolioSummary goals={goals} />
              <PortfolioFactorBoard goals={goals} asOf={portfolio.data?.as_of ?? ''} />
              <div className="grid items-start gap-5 lg:grid-cols-[280px_minmax(0,1fr)]">
                <GoalRail goals={goals} selectedId={selectedId} onSelect={setSelectedId} />
                {selected ? <GoalDetail goal={selected} /> : null}
              </div>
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
