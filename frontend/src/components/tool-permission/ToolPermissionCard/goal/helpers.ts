import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { getActiveProfileTimezone } from '@/shared/profileTimezone'
import type { ProposalItemView } from '../../proposals/types'
import { asRecord, formatCellValue, humanizeKey } from '../shared/formatters'

export type GoalMetricView = {
  metricId: string
  operator: string
  targetValue: number | null
  unit: string | null
  label: string | null
  enabled: boolean | null
  /** Ledger value at proposal-creation time (deterministic snapshot); null when not captured. */
  currentValue: number | null
  /** Evaluator progress toward target, 0–1; drives the comparison bar. */
  progressRatio: number | null
  /** Whether the current value already clears the target threshold. */
  passed: boolean | null
}

export type GoalMetaRow = {
  key: string
  label: string
  value: string
}

export type GoalTargetDateMeta = {
  absolute: string
  relative: string | null
  overdue: boolean
}

export type GoalSavingsInitialContributionView = {
  sourceAccountId: string | null
  sourceAccountDisplay: string | null
  sourceCurrency: string | null
  destinationAccountDisplay: string | null
  destinationCurrency: string | null
  amount: number | null
  settledAmount: number | null
  executedFxRate: number | null
  fxFeeAmount: number | null
  fxFeeCurrency: string | null
}

export type GoalSavingsView = {
  fundingMode: string
  existingAccountId: string | null
  fundingAccountDisplay: string | null
  currency: string | null
  targetAmount: number | null
  initialContribution: GoalSavingsInitialContributionView | null
}

export type GoalFundsView = {
  direction: 'contribute' | 'release'
  goalId: string | null
  goalDisplay: string | null
  sourceAccountId: string | null
  sourceAccountDisplay: string | null
  destinationAccountId: string | null
  destinationAccountDisplay: string | null
  amount: number | null
  settledAmount: number | null
  sourceCurrency: string | null
  destinationCurrency: string | null
  executedFxRate: number | null
  fxFeeAmount: number | null
  fxFeeCurrency: string | null
}

export type GoalCardModel = {
  isUpdate: boolean
  goalId: string | null
  title: string
  status: string | null
  priority: string | null
  scopeText: string | null
  primaryMetric: GoalMetricView | null
  guardrails: GoalMetricView[]
  savings: GoalSavingsView | null
  funds: GoalFundsView | null
  targetDate: GoalTargetDateMeta | null
  metadataRows: GoalMetaRow[]
  /** Field keys actually present in this proposal — drives the "what changed" framing for updates. */
  presentKeys: Set<string>
}

const GOAL_OPERATOR_SYMBOL: Record<string, string> = { gte: '\u2265', lte: '\u2264', eq: '=' }
const INITIAL_CONTRIBUTION_KEY = 'initial_contribution'

export const goalOperatorSymbol = (operator: string | undefined): string =>
  GOAL_OPERATOR_SYMBOL[
    String(operator ?? 'gte')
      .trim()
      .toLowerCase()
  ] ?? '\u2265'

const readNumber = (value: unknown): number | null => {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value.replace(/,/g, '').trim())
    return Number.isFinite(parsed) ? parsed : null
  }
  return null
}

const readString = (value: unknown): string | null =>
  typeof value === 'string' && value.trim() !== '' ? value.trim() : null

const parseSavingsInitialContribution = (
  value: unknown
): GoalSavingsInitialContributionView | null => {
  const record = asRecord(value)
  if (Object.keys(record).length === 0) return null
  return {
    sourceAccountId: readString(record.source_account_id),
    sourceAccountDisplay: readString(record.source_account_display),
    sourceCurrency: readString(record.source_currency),
    destinationAccountDisplay: readString(record.destination_account_display),
    destinationCurrency: readString(record.destination_currency),
    amount: readNumber(record.amount),
    settledAmount: readNumber(record.settled_amount),
    executedFxRate: readNumber(record.executed_fx_rate),
    fxFeeAmount: readNumber(record.fx_fee_amount),
    fxFeeCurrency: readString(record.fx_fee_currency),
  }
}

const parseGoalSavings = (value: unknown): GoalSavingsView | null => {
  const record = asRecord(value)
  if (Object.keys(record).length === 0) return null
  const existingAccountId = readString(record.existing_account_id)
  return {
    fundingMode: readString(record.funding_mode) ?? (existingAccountId ? 'existing' : ''),
    existingAccountId,
    fundingAccountDisplay: readString(
      record.funding_account_display ?? record.existing_account_display
    ),
    currency: readString(record.currency ?? record.funding_account_currency),
    targetAmount: readNumber(record.target_amount),
    initialContribution: parseSavingsInitialContribution(record.initial_contribution),
  }
}

const parseGoalFunds = (
  item: ProposalItemView,
  payload: Record<string, unknown>
): GoalFundsView | null => {
  const direction =
    item.action_type === 'contribute_goal_funds'
      ? 'contribute'
      : item.action_type === 'release_goal_funds'
        ? 'release'
        : null
  if (!direction) return null

  const details = asRecord(item.current_revision.details)
  const source = { ...payload, ...details }
  return {
    direction,
    goalId: readString(source.goal_id),
    goalDisplay: readString(source.goal_display),
    sourceAccountId: readString(source.source_account_id),
    sourceAccountDisplay: readString(source.source_account_display),
    destinationAccountId: readString(source.destination_account_id),
    destinationAccountDisplay: readString(source.destination_account_display),
    amount: readNumber(source.amount),
    settledAmount: readNumber(source.settled_amount),
    sourceCurrency: readString(source.source_currency ?? source.currency),
    destinationCurrency: readString(source.destination_currency ?? source.settled_currency),
    executedFxRate: readNumber(source.executed_fx_rate),
    fxFeeAmount: readNumber(source.fx_fee_amount),
    fxFeeCurrency: readString(source.fx_fee_currency),
  }
}

export const parseGoalMetric = (value: unknown): GoalMetricView | null => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const record = value as Record<string, unknown>
  const metricId = readString(record.metric_id)
  const targetValue = readNumber(record.target_value)
  if (metricId === null && targetValue === null) return null
  return {
    metricId: metricId ?? '',
    operator: readString(record.operator) ?? 'gte',
    targetValue,
    unit: readString(record.unit),
    label: readString(record.label),
    enabled: typeof record.enabled === 'boolean' ? record.enabled : null,
    currentValue: null,
    progressRatio: null,
    passed: null,
  }
}

type MetricSnapshotEntry = {
  currentValue: number | null
  progressRatio: number | null
  passed: boolean | null
}

const parseSnapshotEntry = (value: unknown): MetricSnapshotEntry | null => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const record = value as Record<string, unknown>
  return {
    currentValue: readNumber(record.current_value),
    progressRatio: readNumber(record.progress_ratio),
    passed: typeof record.passed === 'boolean' ? record.passed : null,
  }
}

/** Index guardrail snapshots by metric_id (the evaluator skips disabled rows, so align by id, not order). */
const buildSnapshotMap = (value: unknown): Map<string, MetricSnapshotEntry> => {
  const map = new Map<string, MetricSnapshotEntry>()
  if (!Array.isArray(value)) return map
  for (const entry of value) {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) continue
    const id = readString((entry as Record<string, unknown>).metric_id)
    const parsed = parseSnapshotEntry(entry)
    if (id && parsed) map.set(id, parsed)
  }
  return map
}

const applySnapshot = (
  metric: GoalMetricView | null,
  snapshot: MetricSnapshotEntry | null | undefined
): GoalMetricView | null => {
  if (!metric || !snapshot) return metric
  return {
    ...metric,
    currentValue: snapshot.currentValue,
    progressRatio: snapshot.progressRatio,
    passed: snapshot.passed,
  }
}

export const parseGoalGuardrails = (value: unknown): GoalMetricView[] =>
  Array.isArray(value)
    ? value
        .map((entry) => parseGoalMetric(entry))
        .filter((metric): metric is GoalMetricView => metric !== null)
    : []

export const formatGoalTargetValue = (value: number | null): string => {
  if (value === null) return '\u2014'
  return value.toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 2 })
}

export const goalMetricName = (metric: GoalMetricView): string => {
  if (metric.label) return metric.label
  if (!metric.metricId) return 'Metric'
  // No `label` from the proposal → humanize the full id so the user never sees a raw
  // technical key like `survival_runway.months`.
  return humanizeKey(metric.metricId.replace(/\./g, '_'))
}

const PERCENT_PATTERN = /(rate|ratio|pct|percent|utilization)/i

/** Whether a metric reads as a 0–100 percentage (drives the restrained comparison bar). */
export const isPercentMetric = (metric: GoalMetricView): boolean => {
  const unit = (metric.unit ?? '').trim().toLowerCase()
  if (unit === '%' || unit === 'percent' || unit === 'pct' || unit === 'percentage') return true
  if (unit) return false
  return PERCENT_PATTERN.test(metric.metricId)
}

/** Display unit shown after the target number (percent metrics collapse to `%`). */
export const goalMetricUnitLabel = (metric: GoalMetricView): string | null => {
  if (isPercentMetric(metric)) return '%'
  return metric.unit
}

export const goalMetricCurrencyUnit = (metric: GoalMetricView): string | null => {
  const unit = metric.unit?.trim().toUpperCase() ?? ''
  return /^[A-Z]{3}$/.test(unit) ? unit : null
}

/** Target fill (0–100) for the percentage comparison bar; null for non-percent metrics. */
export const goalMetricFillPercent = (metric: GoalMetricView): number | null => {
  if (!isPercentMetric(metric) || metric.targetValue === null) return null
  return Math.max(0, Math.min(100, metric.targetValue))
}

/**
 * Progress toward target as 0–100 for the comparison bar.
 * Prefers the captured snapshot (current ÷ target); falls back to the percent-metric
 * target fill when no snapshot was captured, so the bar never regresses.
 */
export const goalMetricProgressPercent = (metric: GoalMetricView): number | null => {
  if (metric.progressRatio !== null) {
    return Math.max(0, Math.min(100, metric.progressRatio * 100))
  }
  return goalMetricFillPercent(metric)
}

const goalMetricValueWithUnit = (metric: GoalMetricView, value: number): string => {
  const formatted = formatGoalTargetValue(value)
  const unit = goalMetricUnitLabel(metric)
  if (!unit) return formatted
  return unit === '%' ? `${formatted}%` : `${formatted} ${unit}`
}

/** "Now" annotation — the current ledger value formatted with its unit; null when not captured. */
export const goalMetricCurrentText = (metric: GoalMetricView): string | null => {
  if (metric.currentValue === null) return null
  return goalMetricValueWithUnit(metric, metric.currentValue)
}

/**
 * Distance to target as a short caption (e.g. "6% to go", "2 months over").
 * null when the target is already met or there is no captured value.
 */
export const goalMetricGapText = (metric: GoalMetricView): string | null => {
  if (metric.currentValue === null || metric.targetValue === null) return null
  if (metric.passed === true) return null
  const operator = (metric.operator || 'gte').toLowerCase()
  if (operator === 'lte') {
    const over = metric.currentValue - metric.targetValue
    return over > 0 ? `${goalMetricValueWithUnit(metric, over)} over` : null
  }
  if (operator === 'eq') {
    const diff = metric.currentValue - metric.targetValue
    return diff === 0 ? null : `${goalMetricValueWithUnit(metric, Math.abs(diff))} off`
  }
  const gap = metric.targetValue - metric.currentValue
  return gap > 0 ? `${goalMetricValueWithUnit(metric, gap)} to go` : null
}

export const goalMetricTargetText = (metric: GoalMetricView): string => {
  const op = goalOperatorSymbol(metric.operator)
  const value = formatGoalTargetValue(metric.targetValue)
  const unit = goalMetricUnitLabel(metric)
  if (!unit) return `${op} ${value}`
  return unit === '%' ? `${op} ${value}%` : `${op} ${value} ${unit}`
}

const GOAL_SCOPE_LABEL: Record<string, string> = {
  ledger: 'Entire ledger',
  account: 'Account',
  category: 'Category',
  tag: 'Tag',
}

export const goalScopeText = (
  scopeType: string | null,
  scopeRefId: string | null,
  scopeValue: string | null
): string | null => {
  if (!scopeType) return null
  const base = GOAL_SCOPE_LABEL[scopeType] ?? humanizeKey(scopeType)
  if (scopeType === 'ledger') return base
  const detail = scopeValue ?? scopeRefId
  return detail ? `${base} \u00b7 ${detail}` : base
}

const goalRelativeDateLabel = (target: Date): string | null => {
  const startOfToday = dateFromLocalDateKey(getLocalDateKey(new Date(), getActiveProfileTimezone()))
  const days = Math.round((target.getTime() - startOfToday.getTime()) / 86_400_000)
  if (days === 0) return 'today'
  const abs = Math.abs(days)
  const span =
    abs < 14
      ? `${abs} days`
      : abs < 60
        ? `${Math.round(abs / 7)} weeks`
        : abs < 365
          ? `${Math.round(abs / 30)} months`
          : `${Math.round((abs / 365) * 10) / 10} years`
  return days > 0 ? `in ${span}` : `${span} ago`
}

const buildGoalTargetDateMeta = (value: string | null): GoalTargetDateMeta | null => {
  if (!value) return null
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) {
    return { absolute: value, relative: null, overdue: false }
  }
  const timezone = getActiveProfileTimezone()
  const startOfToday = dateFromLocalDateKey(getLocalDateKey(new Date(), timezone))
  return {
    absolute: parsed.toLocaleDateString(undefined, { dateStyle: 'medium', timeZone: timezone }),
    relative: goalRelativeDateLabel(parsed),
    overdue: parsed.getTime() < startOfToday.getTime(),
  }
}

export const buildGoalCardModel = (item: ProposalItemView): GoalCardModel => {
  const payload = asRecord(item.current_revision.payload)
  const revisionDetails = asRecord(item.current_revision.details)
  const isUpdate = item.action_type === 'update_goal'
  const source = isUpdate ? asRecord(payload.patch) : payload
  const presentKeys = new Set(Object.keys(source))

  // Current-value snapshot captured by the backend at proposal-creation time.
  const snapshot = asRecord(revisionDetails.metric_snapshot)
  const primarySnapshot = parseSnapshotEntry(snapshot.primary_metric)
  const guardrailSnapshots = buildSnapshotMap(snapshot.guardrails)

  const status = readString(source.status)
  const priority = readString(source.priority)
  const scopeType = readString(source.scope_type)
  const scopeRefId = readString(source.scope_ref_id)
  const scopeValue = readString(source.scope_value)
  const metadata = asRecord(source.metadata)
  const savingsPayload = asRecord(source.savings)
  const savingsDetails = asRecord(revisionDetails.savings)
  const initialContributionPayload = asRecord(savingsPayload.initial_contribution)
  const initialContributionDetails = asRecord(savingsDetails.initial_contribution)
  const savings = parseGoalSavings(
    Object.keys(savingsPayload).length > 0 || Object.keys(savingsDetails).length > 0
      ? {
          ...savingsPayload,
          ...savingsDetails,
          [INITIAL_CONTRIBUTION_KEY]:
            Object.keys(initialContributionPayload).length > 0 ||
            Object.keys(initialContributionDetails).length > 0
              ? { ...initialContributionPayload, ...initialContributionDetails }
              : null,
        }
      : null
  )
  const funds = parseGoalFunds(item, payload)

  const metadataRows: GoalMetaRow[] = Object.entries(metadata)
    .map(([key, value]) => ({
      key,
      label: humanizeKey(key),
      value: formatCellValue(key, value),
    }))
    .filter((row) => row.value !== '\u2014')

  return {
    isUpdate,
    goalId: readString(payload.goal_id) ?? funds?.goalId ?? null,
    title:
      readString(source.title) ??
      readString(revisionDetails.title) ??
      (item.current_revision.summary || (isUpdate ? 'Goal update' : 'Goal')),
    status,
    priority,
    scopeText: goalScopeText(scopeType, scopeRefId, scopeValue),
    primaryMetric: applySnapshot(parseGoalMetric(source.primary_metric), primarySnapshot),
    guardrails: parseGoalGuardrails(source.guardrails).map(
      (metric) => applySnapshot(metric, guardrailSnapshots.get(metric.metricId)) as GoalMetricView
    ),
    savings,
    funds,
    targetDate: buildGoalTargetDateMeta(readString(source.target_date)),
    metadataRows,
    presentKeys,
  }
}

const GOAL_STATUS_TONE: Record<string, string> = {
  active: 'border-transparent bg-zinc-900 text-white',
  draft: 'border-amber-200 bg-amber-50 text-amber-800',
  paused: 'border-zinc-200 bg-zinc-100 text-zinc-600',
  completed: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  archived: 'border-zinc-200 bg-white text-zinc-400',
}

export const goalStatusTone = (status: string | null): string =>
  (status && GOAL_STATUS_TONE[status]) ?? 'border-zinc-200 bg-zinc-50 text-zinc-600'

export const goalLabel = (value: string | null): string => (value ? humanizeKey(value) : '')
