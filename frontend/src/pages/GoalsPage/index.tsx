import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { MoneyParts } from '@/components/common/MoneyParts'
import { SavingsGoalActions } from '@/components/goals/SavingsGoalActions'
import { SavingsGoalCreateDialog } from '@/components/goals/SavingsGoalCreateDialog'
import {
  type Goal,
  type GoalGuardrail,
  type GoalMetricOperator,
  type GoalMetricTarget,
  type GoalSavings,
  type GoalStatus,
  useEvaluateGoals,
  useGoals,
  useUpdateGoalStatus,
} from '@/components/goals/api'
import { goalMoneyOptions } from '@/components/goals/goalFundsMoney'
import { useQuantDeepscan } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { MetricCard } from '@/components/ui/MetricCard'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'
import { cn } from '@/lib/utils'
import type { QuantReport } from '@/shared/api/types'
import { PlusSignIcon, Target02Icon } from '@hugeicons/core-free-icons'
import { ArrowReloadHorizontalIcon } from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useMemo, useState } from 'react'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'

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
    path: 'metrics.net_worth.financial_structure.liquidity_coverage.months',
    format: 'months',
  },
  {
    id: 'survival_runway',
    label: 'Net-burn runway',
    path: 'metrics.survival_runway.months',
    format: 'months',
  },
  {
    id: 'savings_rate_percent',
    label: 'Savings rate',
    path: 'metrics.savings_rate_percent',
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
  liquidity_coverage_months: 'metrics.net_worth.financial_structure.liquidity_coverage.months',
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

function formatMetricValue(
  value: number | null,
  format: Exclude<MetricFormat, 'currency'>
): string {
  if (value === null) return '-'
  if (format === 'percent') return `${formatNumber(value)}%`
  if (format === 'months') return `${formatNumber(value)} mo`
  return formatNumber(value)
}

function isSavingsGoal(goal: Goal): goal is Goal & { kind: 'savings'; savings: GoalSavings } {
  return goal.kind === 'savings' && goal.savings != null
}

function savingsProgress(savings: GoalSavings): number | null {
  if (typeof savings.percentage === 'number' && Number.isFinite(savings.percentage)) {
    return Math.max(0, Math.min(100, savings.percentage))
  }
  if (savings.target_amount == null || savings.target_amount <= 0) return null
  return Math.max(0, Math.min(100, (savings.current_amount / savings.target_amount) * 100))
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

function metricCurrency(metric?: GoalMetricTarget | GoalGuardrail | null): string | null {
  const unit = metric?.unit?.trim().toUpperCase() ?? ''
  return /^[A-Z]{3}$/.test(unit) ? unit : null
}

function QuantifiedMetricValue({
  value,
  metric,
  className,
}: {
  value: number | null
  metric?: GoalMetricTarget | GoalGuardrail | null
  className?: string
}) {
  if (value === null) return <>-</>
  const currency = metricCurrency(metric)
  if (currency) {
    return (
      <MoneyParts
        amount={value}
        currency={currency}
        options={goalMoneyOptions(currency)}
        className={className}
        currencyClassName="text-[0.72em] font-normal text-zinc-400"
      />
    )
  }
  const unit = metric?.unit?.trim()
  return (
    <span className={className}>
      {formatNumber(value)}
      {unit ? ` ${unit}` : ''}
    </span>
  )
}

function QuantifiedMetricTarget({
  metric,
  className,
}: {
  metric?: GoalMetricTarget | GoalGuardrail | null
  className?: string
}) {
  if (!metric) return <>No target set</>
  return (
    <span className={cn('inline-flex items-baseline gap-1', className)}>
      <span>{OPERATOR_SYMBOL[metric.operator] ?? '>='}</span>
      <QuantifiedMetricValue value={metric.target_value} metric={metric} />
    </span>
  )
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

function lifecycleDotTone(status: GoalStatus): string {
  if (status === 'active') return 'bg-[#504B04]'
  if (status === 'draft') return 'bg-amber-500'
  if (status === 'paused') return 'bg-zinc-400'
  if (status === 'completed') return 'bg-emerald-500'
  return 'bg-zinc-300'
}

function LifecycleBadge({ status }: { status: GoalStatus }) {
  return (
    <span className="inline-flex h-6 items-center gap-1.5 rounded-full bg-zinc-50 px-2.5 text-xs text-zinc-600 ring-1 ring-inset ring-zinc-200/70">
      <span
        className={cn('size-1.5 shrink-0 rounded-full', lifecycleDotTone(status))}
        aria-hidden
      />
      {titleCaseStatus(status)}
    </span>
  )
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
  const options = isSavingsGoal(goal)
    ? STATUS_OPTIONS.filter((option) => option.value !== 'archived')
    : STATUS_OPTIONS

  if (isSavingsGoal(goal) && goal.status === 'archived') {
    return <span className="text-[13px] text-zinc-500">Archived</span>
  }

  return (
    <label className="flex items-center gap-2 text-[13px] text-zinc-500">
      Status
      <select
        value={goal.status}
        disabled={updateStatus.isPending}
        onChange={(event) =>
          updateStatus.mutate({ goalId: goal.id, status: event.target.value as GoalStatus })
        }
        className="h-8 rounded-lg border border-zinc-200 bg-white px-2.5 text-[13px] font-medium text-zinc-900 outline-none transition-colors hover:border-zinc-300 focus:border-zinc-500 disabled:opacity-50"
      >
        {options.map((option) => (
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
  const savings = isSavingsGoal(goal) ? goal.savings : null
  const current = savings
    ? savings.current_amount
    : goalCurrentValue(goal, goal.primary_metric, quantReport)
  const target = savings ? savings.target_amount : (goal.primary_metric?.target_value ?? null)
  const valueCurrency = savings?.funding_account.currency_code ?? currency
  const progress =
    savings != null
      ? savingsProgress(savings)
      : current !== null && typeof target === 'number' && target !== 0
        ? Math.max(0, Math.min(100, (current / target) * 100))
        : null

  return (
    <button
      type="button"
      onClick={onSelect}
      className={cn(
        'group w-full rounded-xl px-3.5 py-3.5 text-left transition-[background-color,box-shadow] duration-200',
        active
          ? 'bg-[#504B04]/[0.06] shadow-[inset_0_0_0_1px_rgba(80,75,4,0.06)] hover:bg-[#504B04]/[0.09]'
          : 'bg-transparent hover:bg-zinc-100/80'
      )}
      aria-pressed={active}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="truncate text-[13px] font-medium text-zinc-950">{goal.title}</div>
          <div className="mt-1 truncate text-xs text-zinc-500">
            {savings
              ? `Savings · ${savings.funding_account.name}`
              : metricLabel(goal.primary_metric)}
          </div>
        </div>
        <LifecycleBadge status={goal.status} />
      </div>

      <div className="mt-3.5 grid grid-cols-2 gap-3 text-[13px]">
        <div>
          <div className="text-xs text-zinc-500">Current</div>
          <div className="mt-0.5 truncate font-medium tabular-nums text-zinc-950">
            {savings && current !== null ? (
              <MoneyParts
                amount={current}
                currency={valueCurrency}
                options={goalMoneyOptions(valueCurrency)}
                currencyClassName="text-zinc-500"
              />
            ) : (
              <QuantifiedMetricValue value={current} metric={goal.primary_metric} />
            )}
          </div>
        </div>
        <div>
          <div className="text-xs text-zinc-500">Target</div>
          <div className="mt-0.5 truncate font-medium tabular-nums text-zinc-950">
            {savings ? (
              target == null ? (
                'No limit'
              ) : (
                <MoneyParts
                  amount={target}
                  currency={valueCurrency}
                  options={goalMoneyOptions(valueCurrency)}
                  currencyClassName="text-zinc-500"
                />
              )
            ) : (
              <QuantifiedMetricTarget metric={goal.primary_metric} />
            )}
          </div>
        </div>
      </div>

      {progress !== null ? (
        <div className="mt-3.5 h-1 overflow-hidden rounded-full bg-zinc-200/80">
          <div
            className="h-full rounded-full bg-[#504B04] transition-[width] duration-500"
            style={{ width: `${progress}%` }}
          />
        </div>
      ) : null}
    </button>
  )
}

function SavingsGoalDetail({ goal }: { goal: Goal & { kind: 'savings'; savings: GoalSavings } }) {
  const { savings } = goal
  const currency = savings.funding_account.currency_code
  const progress = savingsProgress(savings)

  return (
    <MetricCard as="section" contentClassName="p-0">
      <div className="flex flex-col gap-4 px-5 py-5 sm:px-6 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <LifecycleBadge status={goal.status} />
            <Badge variant="outline" size="sm">
              Savings
            </Badge>
            {savings.funded ? (
              <Badge variant="default" size="sm">
                Funded
              </Badge>
            ) : null}
            <Badge variant="outline" size="sm">
              {titleCaseStatus(goal.priority)}
            </Badge>
          </div>
          <h2 className="mt-3 text-xl font-medium tracking-tight text-zinc-950">{goal.title}</h2>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <StatusControl goal={goal} />
          <SavingsGoalActions goal={goal} />
        </div>
      </div>

      <div className="border-y border-zinc-100 px-5 py-6 sm:px-6">
        <div className="grid gap-5 md:grid-cols-[minmax(0,1.5fr)_minmax(140px,0.75fr)_minmax(120px,0.6fr)] md:items-end">
          <div className="min-w-0">
            <div className="text-xs text-zinc-500">Saved</div>
            <div className="mt-2 min-w-0">
              <MoneyParts
                amount={savings.current_amount}
                currency={currency}
                options={goalMoneyOptions(currency)}
                className="text-4xl font-light tracking-[-0.045em] text-zinc-950"
                minorClassName="text-[0.62em] text-zinc-500"
                currencyClassName="text-[0.42em] font-medium tracking-normal text-zinc-400"
              />
            </div>
          </div>
          <div>
            <div className="text-xs text-zinc-500">Target</div>
            <div className="mt-2 text-lg font-light tracking-tight tabular-nums text-zinc-950">
              {savings.target_amount == null ? (
                'Open-ended'
              ) : (
                <MoneyParts
                  amount={savings.target_amount}
                  currency={currency}
                  options={goalMoneyOptions(currency)}
                  currencyClassName="text-[0.62em] text-zinc-400"
                />
              )}
            </div>
          </div>
          <div>
            <div className="text-xs text-zinc-500">Progress</div>
            <div className="mt-2 text-lg font-light tracking-tight tabular-nums text-zinc-950">
              {progress == null ? 'No limit' : `${formatNumber(progress)}%`}
            </div>
          </div>
        </div>

        {progress != null ? (
          <div
            className="mt-5 h-1.5 overflow-hidden rounded-full bg-zinc-100"
            role="progressbar"
            tabIndex={0}
            aria-label={`${goal.title} savings progress`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={progress}
          >
            <div
              className="h-full rounded-full bg-[#504B04] transition-[width] duration-500"
              style={{ width: `${progress}%` }}
            />
          </div>
        ) : null}
      </div>

      <div className="space-y-6 px-5 py-5 sm:px-6">
        <div>
          <div className="flex items-baseline justify-between gap-3 border-b border-zinc-100 pb-3">
            <h3 className="text-[13px] font-medium text-zinc-950">Funding account</h3>
            <span className="text-xs text-zinc-500">
              {savings.funding_mode === 'virtual' ? 'Goal account' : 'Existing account'}
            </span>
          </div>
          <div className="flex items-center justify-between gap-4 py-4 text-[13px]">
            <div className="min-w-0">
              <div className="truncate font-medium text-zinc-900">
                {savings.funding_account.name}
              </div>
              <div className="mt-1 text-xs text-zinc-500">
                {savings.funding_account.is_virtual
                  ? 'Funds can only move through transfers.'
                  : 'The full account balance tracks this goal.'}
              </div>
            </div>
            <div className="shrink-0 text-right font-medium tabular-nums text-zinc-950">
              <MoneyParts
                amount={savings.funding_account.current_balance}
                currency={currency}
                options={goalMoneyOptions(currency)}
                currencyClassName="text-zinc-500"
              />
            </div>
          </div>
        </div>

        {savings.source_breakdown.length > 0 ? (
          <div>
            <div className="flex items-baseline justify-between gap-3 border-b border-zinc-100 pb-3">
              <h3 className="text-[13px] font-medium text-zinc-950">Funding sources</h3>
              <span className="text-xs tabular-nums text-zinc-500">
                {savings.source_breakdown.length} source
                {savings.source_breakdown.length === 1 ? '' : 's'}
              </span>
            </div>
            {savings.source_breakdown.map((source, index) => (
              <div
                key={source.account_id ?? `${source.account_name}-${index}`}
                className="flex items-center justify-between gap-4 border-b border-zinc-100 py-3 text-[13px] last:border-b-0"
              >
                <div className="min-w-0 truncate text-zinc-700">{source.account_name}</div>
                <div className="shrink-0 font-medium tabular-nums text-zinc-950">
                  <MoneyParts
                    amount={source.outstanding_amount}
                    currency={currency}
                    options={goalMoneyOptions(currency)}
                    currencyClassName="text-zinc-500"
                  />
                </div>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </MetricCard>
  )
}

function MetricRow({
  metric,
  goal,
  quantReport,
}: {
  metric: GoalMetricTarget | GoalGuardrail
  goal: Goal
  quantReport: QuantReport | null | undefined
}) {
  const current = goalCurrentValue(goal, metric, quantReport)

  return (
    <div className="grid grid-cols-[minmax(0,1fr)_100px_116px] items-center gap-3 border-t border-zinc-100 py-3 text-[13px] first:border-t-0 sm:grid-cols-[minmax(0,1fr)_120px_130px]">
      <div className="min-w-0">
        <div className="truncate font-medium text-zinc-900">{metricLabel(metric)}</div>
        <div className="mt-0.5 truncate text-xs text-zinc-400">{metric.metric_id}</div>
      </div>
      <div className="text-right font-medium tabular-nums text-zinc-950">
        <QuantifiedMetricValue value={current} metric={metric} />
      </div>
      <div className="text-right text-zinc-500">
        <QuantifiedMetricTarget metric={metric} />
      </div>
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
    <MetricCard
      as="section"
      label="Financial indicators"
      headerEnd={<span className="tabular-nums">{metrics.length} available</span>}
      contentClassName="pt-2"
    >
      <div className="grid grid-cols-2 gap-x-5 gap-y-4 md:grid-cols-3 xl:grid-cols-6">
        {metrics.map((metric) => (
          <div key={metric.id} className="min-w-0 border-t border-zinc-100 pt-3">
            <div className="truncate text-xs text-zinc-500">{metric.label}</div>
            <div className="mt-1 truncate text-sm font-medium tabular-nums text-zinc-900">
              {metric.format === 'currency' ? (
                metric.value !== null ? (
                  <MoneyParts
                    amount={metric.value}
                    currency={currency}
                    options={goalMoneyOptions(currency)}
                  />
                ) : (
                  '-'
                )
              ) : (
                formatMetricValue(metric.value, metric.format)
              )}
            </div>
          </div>
        ))}
      </div>
    </MetricCard>
  )
}

function GoalDetail({
  goal,
  quantReport,
}: {
  goal: Goal
  quantReport: QuantReport | null | undefined
}) {
  if (isSavingsGoal(goal)) return <SavingsGoalDetail goal={goal} />

  const trackingMetrics = [goal.primary_metric, ...(goal.guardrails ?? [])].filter(
    Boolean
  ) as Array<GoalMetricTarget | GoalGuardrail>
  const current = goalCurrentValue(goal, goal.primary_metric, quantReport)
  const health =
    typeof goal.latest_snapshot?.health_score === 'number'
      ? `${formatNumber(goal.latest_snapshot.health_score)}%`
      : 'Not evaluated'

  return (
    <MetricCard as="section" contentClassName="p-5 sm:p-6">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <LifecycleBadge status={goal.status} />
            <Badge variant={evaluationTone(goal.latest_snapshot?.status)} size="sm">
              {titleCaseStatus(goal.latest_snapshot?.status)}
            </Badge>
            <Badge variant="outline" size="sm">
              {titleCaseStatus(goal.priority)}
            </Badge>
          </div>
          <h2 className="mt-3 text-xl font-medium tracking-tight text-zinc-950">{goal.title}</h2>
        </div>
        <StatusControl goal={goal} />
      </div>

      <div className="mt-6 space-y-6">
        <div className="grid rounded-xl bg-zinc-50/80 px-4 md:grid-cols-3 md:divide-x md:divide-zinc-200/70">
          <div className="py-4 md:pr-5">
            <div className="text-xs text-zinc-500">Current</div>
            <div className="mt-2 text-2xl font-light tracking-tight tabular-nums text-zinc-950">
              <QuantifiedMetricValue value={current} metric={goal.primary_metric} />
            </div>
          </div>
          <div className="border-t border-zinc-200/70 py-4 md:border-t-0 md:px-5">
            <div className="text-xs text-zinc-500">Target</div>
            <div className="mt-2 text-2xl font-light tracking-tight tabular-nums text-zinc-950">
              <QuantifiedMetricTarget metric={goal.primary_metric} />
            </div>
          </div>
          <div className="border-t border-zinc-200/70 py-4 md:border-t-0 md:pl-5">
            <div className="text-xs text-zinc-500">Health</div>
            <div className="mt-2 text-2xl font-light tracking-tight tabular-nums text-zinc-950">
              {health}
            </div>
          </div>
        </div>

        <div className="flex items-center justify-between gap-3">
          <h3 className="text-[13px] font-medium text-zinc-950">Tracking metrics</h3>
          <span className="text-xs text-zinc-500">{trackingMetrics.length} thresholds</span>
        </div>
        <div className="border-y border-zinc-100">
          {trackingMetrics.map((metric) => (
            <MetricRow
              key={`${metric.metric_id}-${metric.target_value}`}
              metric={metric}
              goal={goal}
              quantReport={quantReport}
            />
          ))}
        </div>
      </div>
    </MetricCard>
  )
}

function GoalsOverviewRail({
  summary,
}: {
  summary: Array<{ label: string; value: number }>
}) {
  return (
    <section
      aria-label="Goals overview"
      className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      {summary.map((item) => (
        <MetricCard key={item.label} layout="compact-kpi" label={item.label}>
          <div className="text-[28px] font-light leading-none tracking-tight tabular-nums text-zinc-900">
            {item.value}
          </div>
        </MetricCard>
      ))}
    </section>
  )
}

export function GoalsPage() {
  const { currency: reportingCurrency } = useReportingCurrency()
  const [createOpen, setCreateOpen] = useState(false)
  const goalsQuery = useGoals(false)
  const evaluateGoals = useEvaluateGoals()
  const { data: quantReport } = useQuantDeepscan({ cashFlowMonths: 12 })
  const goals = goalsQuery.data?.goals ?? []
  const { selectedGoal, selectedId, setSelectedId } = useSelectedGoal(goals)
  const activeGoals = goals.filter((goal) => goal.status === 'active')
  const savingsGoals = goals.filter(isSavingsGoal)
  const evaluatedGoals = goals.filter((goal) => goal.latest_snapshot).length
  const currency = reportingCurrency ?? ''

  const summary = useMemo(
    () => [
      { label: 'Total goals', value: goals.length },
      { label: 'Active', value: activeGoals.length },
      { label: 'Savings goals', value: savingsGoals.length },
      { label: 'Evaluated', value: evaluatedGoals },
    ],
    [activeGoals.length, evaluatedGoals, goals.length, savingsGoals.length]
  )

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Goals' }]}
        actions={
          <>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={evaluateGoals.isPending}
              onClick={() => evaluateGoals.mutate({ cash_flow_months: 12 })}
              className="h-8 px-2.5 text-[13px] font-medium text-muted-foreground shadow-none hover:text-foreground"
            >
              <HugeiconsIcon
                icon={ArrowReloadHorizontalIcon}
                size={14}
                strokeWidth={1.7}
                className={cn(evaluateGoals.isPending && 'animate-spin')}
                aria-hidden
              />
              {evaluateGoals.isPending ? 'Evaluating…' : 'Evaluate goals'}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setCreateOpen(true)}
              className="h-7 gap-1.5 rounded-[8px] border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 shadow-none hover:bg-zinc-50 hover:text-zinc-700"
            >
              <HugeiconsIcon
                icon={PlusSignIcon}
                size={14}
                strokeWidth={1.8}
                className="shrink-0 text-zinc-500"
                aria-hidden
              />
              New savings goal
            </Button>
          </>
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container flex min-h-full w-full flex-col gap-8 overflow-x-hidden p-4 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Goals"
        >
          <h1 className="sr-only">Goals</h1>

          {!goalsQuery.isLoading && !goalsQuery.isError && goals.length === 0 ? (
            <div
              className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center"
              role="status"
            >
              <HugeiconsIcon
                icon={Target02Icon}
                size={20}
                strokeWidth={1.6}
                className="text-zinc-500"
                aria-hidden
              />
              <div className="flex max-w-sm flex-col gap-1.5">
                <p className="text-[13px] tracking-[-0.01em] text-zinc-500">No goals yet</p>
                <p className="text-[13px] tracking-[-0.01em] text-zinc-400">
                  Create a savings goal here, or use Vestry to define a quantified target.
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setCreateOpen(true)}
                className="h-7 gap-1.5 rounded-[8px] border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 shadow-none hover:bg-zinc-50 hover:text-zinc-700"
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={14}
                  strokeWidth={1.8}
                  className="shrink-0 text-zinc-500"
                  aria-hidden
                />
                Create savings goal
              </Button>
            </div>
          ) : (
            <>
              <GoalsOverviewRail summary={summary} />

              <Separator className="bg-zinc-200/70" decorative />

              {goalsQuery.isLoading ? (
                <div className="py-16 text-center text-sm text-zinc-500">Loading goals…</div>
              ) : goalsQuery.isError ? (
                <div className="flex flex-col items-center gap-3 py-16 text-center">
                  <p className="text-sm text-zinc-600">Goals could not be loaded.</p>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => goalsQuery.refetch()}
                  >
                    Retry
                  </Button>
                </div>
              ) : goals.length && selectedGoal ? (
                <div className="grid min-w-0 items-start gap-6 xl:grid-cols-[320px_minmax(0,1fr)]">
                  <section className="min-w-0" aria-label="Goal portfolio">
                    <div className="mb-3 flex items-baseline justify-between gap-3 px-1">
                      <h2 className="text-[13px] font-medium text-zinc-900">Goal portfolio</h2>
                      <span className="text-xs tabular-nums text-zinc-400">
                        {goals.length} total
                      </span>
                    </div>
                    <div className="flex flex-col gap-1">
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
                    </div>
                  </section>
                  <GoalDetail goal={selectedGoal} quantReport={quantReport} />
                </div>
              ) : null}

              <Separator className="bg-zinc-200/70" decorative />

              <DashboardMetricGrid quantReport={quantReport} currency={currency} />
            </>
          )}
        </main>
      </div>

      <SavingsGoalCreateDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        defaultCurrency={currency}
      />
    </div>
  )
}

export default GoalsPage
