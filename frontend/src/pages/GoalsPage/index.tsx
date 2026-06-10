import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  type Goal,
  type GoalGuardrail,
  type GoalMetricOperator,
  type GoalMetricTarget,
  type GoalStatus,
  useEvaluateGoals,
  useGoals,
  useUpdateGoalStatus,
} from '@/components/goals/api'
import { useQuantDeepscan } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardHeader } from '@/components/ui/Card'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { QuantReport } from '@/shared/api/types'
import { ArrowReloadHorizontalIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useMemo, useState } from 'react'

const OPERATOR_SYMBOL: Record<GoalMetricOperator, string> = {
  gte: '>=',
  lte: '<=',
  eq: '=',
}

const STATUS_OPTIONS: Array<{ value: GoalStatus; label: string }> = [
  { value: 'draft', label: 'Draft' },
  { value: 'active', label: 'Active' },
  { value: 'paused', label: 'Paused' },
  { value: 'completed', label: 'Completed' },
  { value: 'archived', label: 'Archived' },
]

type MetricFormat = 'currency' | 'number' | 'percent' | 'months'

type DashboardMetric = {
  id: string
  label: string
  path: string
  format: MetricFormat
}

const METRIC_CATALOG: DashboardMetric[] = [
  {
    id: 'liquid_assets',
    label: 'Liquid assets',
    path: 'metrics.net_worth.financial_structure.liquid_assets',
    format: 'currency',
  },
  {
    id: 'liquidity_coverage',
    label: 'Emergency runway',
    path: 'metrics.net_worth.financial_structure.liquidity_coverage_months',
    format: 'months',
  },
  {
    id: 'survival_runway',
    label: 'Net-burn runway',
    path: 'metrics.survival_runway.months',
    format: 'months',
  },
  {
    id: 'savings_rate',
    label: 'Savings rate',
    path: 'metrics.savings_rate',
    format: 'percent',
  },
  {
    id: 'avg_income',
    label: 'Avg monthly income',
    path: 'metrics.avg_monthly_income',
    format: 'currency',
  },
  {
    id: 'avg_expense',
    label: 'Avg monthly expense',
    path: 'metrics.avg_monthly_expense',
    format: 'currency',
  },
  {
    id: 'avg_net_flow',
    label: 'Avg net cash flow',
    path: 'metrics.avg_monthly_net_flow',
    format: 'currency',
  },
  {
    id: 'net_worth',
    label: 'Net worth',
    path: 'metrics.net_worth.net_worth',
    format: 'currency',
  },
  {
    id: 'total_assets',
    label: 'Total assets',
    path: 'metrics.net_worth.total_assets',
    format: 'currency',
  },
  {
    id: 'total_liabilities',
    label: 'Total liabilities',
    path: 'metrics.net_worth.total_liabilities',
    format: 'currency',
  },
  {
    id: 'operational_net_worth',
    label: 'Operational net worth',
    path: 'metrics.net_worth.financial_structure.operational_net_worth',
    format: 'currency',
  },
  {
    id: 'debt_quality',
    label: 'Debt quality',
    path: 'metrics.net_worth.financial_structure.debt_quality_score',
    format: 'percent',
  },
  {
    id: 'mortgage_debt',
    label: 'Mortgage debt',
    path: 'metrics.net_worth.financial_structure.mortgage_debt',
    format: 'currency',
  },
  {
    id: 'other_debt',
    label: 'Other debt',
    path: 'metrics.net_worth.financial_structure.other_debt',
    format: 'currency',
  },
  {
    id: 'installments',
    label: 'Installment commitments',
    path: 'metrics.net_worth.financial_structure.installment_commitments',
    format: 'currency',
  },
  {
    id: 'burn_mean',
    label: 'Mean burn',
    path: 'metrics.burn_rate.mean',
    format: 'currency',
  },
  {
    id: 'burn_median',
    label: 'Median burn',
    path: 'metrics.burn_rate.median',
    format: 'currency',
  },
  {
    id: 'shock_runway',
    label: 'Stress runway',
    path: 'metrics.shock_case.new_runway_months',
    format: 'months',
  },
]

const METRIC_ALIAS_PATHS: Record<string, string> = {
  liquid_assets: 'metrics.net_worth.financial_structure.liquid_assets',
  liquidity_coverage_months: 'metrics.net_worth.financial_structure.liquidity_coverage_months',
  monthly_expense: 'metrics.avg_monthly_expense',
  monthly_income: 'metrics.avg_monthly_income',
  monthly_net_flow: 'metrics.avg_monthly_net_flow',
  net_worth: 'metrics.net_worth.net_worth',
  total_assets: 'metrics.net_worth.total_assets',
  total_liabilities: 'metrics.net_worth.total_liabilities',
}

function titleCaseStatus(status?: string): string {
  if (!status) return 'Not evaluated'
  const text = status.split('_').join(' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

function resolvePath(source: unknown, path: string): unknown {
  let current = source
  for (const part of path.split('.')) {
    if (!part) continue
    if (current && typeof current === 'object' && part in current) {
      current = (current as Record<string, unknown>)[part]
      continue
    }
    return undefined
  }
  return current
}

function toNumber(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string') {
    const parsed = Number(value.replaceAll(',', '').trim())
    return Number.isFinite(parsed) ? parsed : null
  }
  return null
}

function metricCurrentValue(goal: Goal, metricId?: string): number | null {
  if (!metricId) return null
  const snapshot = goal.latest_snapshot
  if (snapshot?.primary_metric_value?.metric_id === metricId) {
    return toNumber(snapshot.primary_metric_value.current_value)
  }
  const guardrailValue = snapshot?.guardrail_values?.find((item) => item.metric_id === metricId)
  return toNumber(guardrailValue?.current_value)
}

function quantMetricValue(
  report: QuantReport | null | undefined,
  metricId?: string
): number | null {
  if (!report || !metricId) return null
  const alias = METRIC_ALIAS_PATHS[metricId]
  if (alias) {
    const aliasValue = toNumber(resolvePath(report, alias))
    if (aliasValue !== null) return aliasValue
  }
  const direct = toNumber(resolvePath(report, metricId))
  if (direct !== null) return direct
  return metricId.startsWith('metrics.')
    ? null
    : toNumber(resolvePath(report, `metrics.${metricId}`))
}

function formatNumber(value: number, maximumFractionDigits = 1): string {
  return new Intl.NumberFormat('en-US', {
    maximumFractionDigits,
  }).format(value)
}

function formatMetricValue(value: number | null, format: MetricFormat, currency = 'HKD'): string {
  if (value === null) return '-'
  if (format === 'currency') {
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency,
      maximumFractionDigits: 0,
    }).format(value)
  }
  if (format === 'percent') return `${formatNumber(value)}%`
  if (format === 'months') return `${formatNumber(value)} mo`
  return formatNumber(value)
}

function metricLabel(metric?: GoalMetricTarget | GoalGuardrail | null): string {
  if (!metric) return 'Unquantified'
  return metric.label || readableMetricName(metric.metric_id)
}

function readableMetricName(metricId: string): string {
  const catalog = METRIC_CATALOG.find((item) =>
    metricId.endsWith(item.path.replace(/^metrics\./, ''))
  )
  if (catalog) return catalog.label
  const tail = metricId.split('.').at(-1) || metricId
  return tail.replaceAll('_', ' ')
}

function metricTargetText(
  metric?: GoalMetricTarget | GoalGuardrail | null,
  currency = 'HKD'
): string {
  if (!metric) return 'No target set'
  const op = OPERATOR_SYMBOL[metric.operator] ?? '>='
  const unit = metric.unit || (metric.metric_id.includes('hkd') ? currency : '')
  const value =
    unit === currency || unit === 'HKD'
      ? formatMetricValue(metric.target_value, 'currency', currency)
      : `${formatNumber(metric.target_value)}${unit ? ` ${unit}` : ''}`
  return `${op} ${value}`
}

function goalCurrentValue(
  goal: Goal,
  metric: GoalMetricTarget | GoalGuardrail | null | undefined,
  quantReport: QuantReport | null | undefined
): number | null {
  if (!metric) return null
  return (
    metricCurrentValue(goal, metric.metric_id) ?? quantMetricValue(quantReport, metric.metric_id)
  )
}

function lifecycleTone(status: GoalStatus): string {
  if (status === 'active') return 'border-zinc-900 bg-zinc-950 text-white'
  if (status === 'draft') return 'border-amber-200 bg-amber-50 text-amber-900'
  if (status === 'paused') return 'border-zinc-200 bg-zinc-100 text-zinc-700'
  if (status === 'completed') return 'border-emerald-200 bg-emerald-50 text-emerald-800'
  return 'border-zinc-200 bg-white text-zinc-500'
}

function evaluationTone(
  status?: string
): 'default' | 'warning' | 'muted' | 'destructive' | 'outline' {
  if (status === 'on_track') return 'default'
  if (status === 'at_risk') return 'warning'
  if (status === 'blocked') return 'destructive'
  if (status === 'unknown') return 'muted'
  return 'outline'
}

function useSelectedGoal(goals: Goal[]) {
  const [selectedId, setSelectedId] = useState<string | null>(null)

  useEffect(() => {
    if (!goals.length) {
      setSelectedId(null)
      return
    }
    if (!selectedId || !goals.some((goal) => goal.id === selectedId)) {
      setSelectedId(goals[0].id)
    }
  }, [goals, selectedId])

  return {
    selectedGoal: goals.find((goal) => goal.id === selectedId) ?? goals[0] ?? null,
    selectedId,
    setSelectedId,
  }
}

function StatusControl({ goal }: { goal: Goal }) {
  const updateStatus = useUpdateGoalStatus()

  return (
    <label className="flex items-center gap-2 text-sm text-zinc-600">
      Status
      <select
        value={goal.status}
        disabled={updateStatus.isPending}
        onChange={(event) =>
          updateStatus.mutate({ goalId: goal.id, status: event.target.value as GoalStatus })
        }
        className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-sm font-medium text-zinc-950 outline-none transition-colors hover:border-zinc-400 focus:border-zinc-900 disabled:opacity-50"
      >
        {STATUS_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  )
}

function GoalListItem({
  goal,
  active,
  onSelect,
  quantReport,
  currency,
}: {
  goal: Goal
  active: boolean
  onSelect: () => void
  quantReport: QuantReport | null | undefined
  currency: string
}) {
  const current = goalCurrentValue(goal, goal.primary_metric, quantReport)
  const target = goal.primary_metric?.target_value ?? null
  const progress =
    current !== null && typeof target === 'number' && target !== 0
      ? Math.max(0, Math.min(100, (current / target) * 100))
      : null

  return (
    <button
      type="button"
      onClick={onSelect}
      className={cn(
        'group w-full border-l-2 px-4 py-4 text-left transition-colors',
        active
          ? 'border-l-zinc-950 bg-white'
          : 'border-l-transparent bg-transparent hover:bg-zinc-50'
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="truncate text-sm font-semibold text-zinc-950">{goal.title}</div>
          <div className="mt-1 text-xs text-zinc-500">{metricLabel(goal.primary_metric)}</div>
        </div>
        <span className={cn('rounded-full border px-2 py-0.5 text-xs', lifecycleTone(goal.status))}>
          {titleCaseStatus(goal.status)}
        </span>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-3 text-sm">
        <div>
          <div className="text-xs text-zinc-500">Current</div>
          <div className="mt-0.5 font-medium text-zinc-950">
            {formatMetricValue(
              current,
              goal.primary_metric?.unit === 'HKD' ? 'currency' : 'number',
              currency
            )}
          </div>
        </div>
        <div>
          <div className="text-xs text-zinc-500">Target</div>
          <div className="mt-0.5 font-medium text-zinc-950">
            {metricTargetText(goal.primary_metric, currency)}
          </div>
        </div>
      </div>

      {progress !== null ? (
        <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-zinc-200">
          <div className="h-full rounded-full bg-zinc-950" style={{ width: `${progress}%` }} />
        </div>
      ) : null}
    </button>
  )
}

function MetricRow({
  metric,
  goal,
  quantReport,
  currency,
}: {
  metric: GoalMetricTarget | GoalGuardrail
  goal: Goal
  quantReport: QuantReport | null | undefined
  currency: string
}) {
  const current = goalCurrentValue(goal, metric, quantReport)

  return (
    <div className="grid grid-cols-[minmax(0,1fr)_120px_130px] items-center gap-3 border-t border-zinc-100 py-3 text-sm first:border-t-0">
      <div className="min-w-0">
        <div className="truncate font-medium text-zinc-950">{metricLabel(metric)}</div>
        <div className="mt-0.5 text-xs text-zinc-500">{metric.metric_id}</div>
      </div>
      <div className="text-right font-medium text-zinc-950">
        {formatMetricValue(current, metric.unit === 'HKD' ? 'currency' : 'number', currency)}
      </div>
      <div className="text-right text-zinc-500">{metricTargetText(metric, currency)}</div>
    </div>
  )
}

function DashboardMetricGrid({
  quantReport,
  currency,
}: {
  quantReport: QuantReport | null | undefined
  currency: string
}) {
  const metrics = METRIC_CATALOG.map((metric) => ({
    ...metric,
    value: toNumber(resolvePath(quantReport, metric.path)),
  })).filter((metric) => metric.value !== null)

  return (
    <Card className="border-zinc-200/70 shadow-none">
      <CardHeader className="flex flex-row items-center justify-between gap-3 space-y-0 pb-4">
        <h2 className="text-base font-semibold tracking-tight text-zinc-950">
          Financial indicators
        </h2>
        <Badge variant="outline" size="sm">
          {metrics.length} metrics
        </Badge>
      </CardHeader>
      <CardContent className="grid grid-cols-2 gap-x-6 gap-y-4 md:grid-cols-3 xl:grid-cols-6">
        {metrics.map((metric) => (
          <div key={metric.id} className="min-w-0 border-t border-zinc-100 pt-3">
            <div className="truncate text-xs text-zinc-500">{metric.label}</div>
            <div className="mt-1 truncate text-sm font-semibold text-zinc-950">
              {formatMetricValue(metric.value, metric.format, currency)}
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

function GoalDetail({
  goal,
  quantReport,
  currency,
}: {
  goal: Goal
  quantReport: QuantReport | null | undefined
  currency: string
}) {
  const trackingMetrics = [goal.primary_metric, ...(goal.guardrails ?? [])].filter(
    Boolean
  ) as Array<GoalMetricTarget | GoalGuardrail>
  const current = goalCurrentValue(goal, goal.primary_metric, quantReport)
  const health =
    typeof goal.latest_snapshot?.health_score === 'number'
      ? `${formatNumber(goal.latest_snapshot.health_score)}%`
      : 'Not evaluated'

  return (
    <Card className="border-zinc-200/70 shadow-none">
      <CardHeader className="flex flex-col gap-4 space-y-0 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={cn('rounded-full border px-2.5 py-1 text-xs', lifecycleTone(goal.status))}
            >
              {titleCaseStatus(goal.status)}
            </span>
            <Badge variant={evaluationTone(goal.latest_snapshot?.status)} size="sm">
              {titleCaseStatus(goal.latest_snapshot?.status)}
            </Badge>
            <Badge variant="outline" size="sm">
              {titleCaseStatus(goal.priority)}
            </Badge>
          </div>
          <h2 className="mt-3 text-xl font-semibold tracking-tight text-zinc-950">{goal.title}</h2>
        </div>
        <StatusControl goal={goal} />
      </CardHeader>

      <CardContent className="space-y-6">
        <div className="grid border-y border-zinc-100 md:grid-cols-3 md:divide-x md:divide-zinc-100">
          <div className="py-4 md:pr-5">
            <div className="text-sm text-zinc-500">Current</div>
            <div className="mt-2 text-2xl font-semibold tracking-tight text-zinc-950">
              {formatMetricValue(
                current,
                goal.primary_metric?.unit === 'HKD' ? 'currency' : 'number',
                currency
              )}
            </div>
          </div>
          <div className="border-t border-zinc-100 py-4 md:border-t-0 md:px-5">
            <div className="text-sm text-zinc-500">Target</div>
            <div className="mt-2 text-2xl font-semibold tracking-tight text-zinc-950">
              {metricTargetText(goal.primary_metric, currency)}
            </div>
          </div>
          <div className="border-t border-zinc-100 py-4 md:border-t-0 md:pl-5">
            <div className="text-sm text-zinc-500">Health</div>
            <div className="mt-2 text-2xl font-semibold tracking-tight text-zinc-950">{health}</div>
          </div>
        </div>

        <div className="flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-zinc-950">Tracking metrics</h3>
          <span className="text-sm text-zinc-500">{trackingMetrics.length} thresholds</span>
        </div>
        <div className="border-y border-zinc-100">
          {trackingMetrics.map((metric) => (
            <MetricRow
              key={`${metric.metric_id}-${metric.target_value}`}
              metric={metric}
              goal={goal}
              quantReport={quantReport}
              currency={currency}
            />
          ))}
        </div>
      </CardContent>
    </Card>
  )
}

export function GoalsPage() {
  const goalsQuery = useGoals(false)
  const evaluateGoals = useEvaluateGoals()
  const { data: quantReport } = useQuantDeepscan({ cashFlowMonths: 12 })
  const goals = goalsQuery.data?.goals ?? []
  const { selectedGoal, selectedId, setSelectedId } = useSelectedGoal(goals)
  const activeGoals = goals.filter((goal) => goal.status === 'active')
  const evaluatedGoals = goals.filter((goal) => goal.latest_snapshot).length
  const currency = quantReport?.metrics?.net_worth?.reporting_currency ?? 'HKD'

  const summary = useMemo(
    () => [
      { label: 'Total goals', value: goals.length },
      { label: 'Active', value: activeGoals.length },
      { label: 'Evaluated', value: evaluatedGoals },
      {
        label: 'Indicators',
        value: METRIC_CATALOG.filter(
          (metric) => toNumber(resolvePath(quantReport, metric.path)) !== null
        ).length,
      },
    ],
    [activeGoals.length, evaluatedGoals, goals.length, quantReport]
  )

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-zinc-50 font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Goals' }]} />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="flex w-full flex-col gap-5 p-4 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Goals"
        >
          <Card className="border-zinc-200/70 shadow-none">
            <CardHeader className="flex flex-col gap-5 space-y-0 lg:flex-row lg:items-center lg:justify-between">
              <div className="min-w-0">
                <h1 className="text-2xl font-semibold tracking-tight text-zinc-950">Goals</h1>
              </div>
              <Button
                type="button"
                variant="outline"
                disabled={evaluateGoals.isPending}
                onClick={() => evaluateGoals.mutate({ cash_flow_months: 12 })}
              >
                <HugeiconsIcon
                  icon={ArrowReloadHorizontalIcon}
                  size={16}
                  strokeWidth={1.7}
                  className={cn(evaluateGoals.isPending && 'animate-spin')}
                  aria-hidden
                />
                Evaluate
              </Button>
            </CardHeader>

            <CardContent className="grid grid-cols-2 border-t border-zinc-100 p-0 lg:grid-cols-4 lg:divide-x lg:divide-zinc-100">
              {summary.map((item) => (
                <div key={item.label} className="border-b border-zinc-100 p-5 lg:border-b-0">
                  <div className="text-sm text-zinc-500">{item.label}</div>
                  <div className="mt-1 text-2xl font-semibold tracking-tight text-zinc-950">
                    {item.value}
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>

          <DashboardMetricGrid quantReport={quantReport} currency={currency} />

          {goalsQuery.isLoading ? (
            <Card className="border-zinc-200/70 shadow-none">
              <CardContent className="p-8 text-sm text-zinc-500">Loading goals...</CardContent>
            </Card>
          ) : goals.length && selectedGoal ? (
            <div className="grid min-w-0 gap-5 xl:grid-cols-[380px_minmax(0,1fr)]">
              <section className="min-w-0 divide-y divide-zinc-200 border-y border-zinc-200 bg-white">
                {goals.map((goal) => (
                  <GoalListItem
                    key={goal.id}
                    goal={goal}
                    active={goal.id === selectedId}
                    onSelect={() => setSelectedId(goal.id)}
                    quantReport={quantReport}
                    currency={currency}
                  />
                ))}
              </section>
              <GoalDetail goal={selectedGoal} quantReport={quantReport} currency={currency} />
            </div>
          ) : (
            <Card className="border-dashed border-zinc-300 shadow-none">
              <CardContent className="p-8 text-sm text-zinc-500">
                No quantified goals yet.
              </CardContent>
            </Card>
          )}
        </main>
      </div>
    </div>
  )
}

export default GoalsPage
