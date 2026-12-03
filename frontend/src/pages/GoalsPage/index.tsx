import { compareDecimals } from '@/lib/decimal'
import { toastIcons } from '@/components/ui/toast-icons'
import { GoalFundingArchiveDialog } from '@/components/goals/GoalFundingArchiveDialog'
import {
  AccountIdentityPicker,
  uniqueRealAssetAccounts,
} from '@/components/accounts/AccountIdentityPicker'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { BudgetPaceTickStrip } from '@/components/budgeting/MonthlyPaceCard'
import { moneyDisplayString } from '@/components/common/MoneyParts'
import {
  GoalFundingActions,
  GoalFundingManagementMenu,
} from '@/components/goals/GoalFundingActions'
import {
  type GoalFundingBindingAction,
  GoalFundingBindingDialog,
} from '@/components/goals/GoalFundingBindingDialog'
import { GoalFundingLedger } from '@/components/goals/GoalFundingLedger'
import {
  GoalMetricChart,
  GoalMetricValue,
  type MetricPoint,
  formatMetric,
  isMoneyUnit,
} from '@/components/goals/GoalMetricChart'
import { GOAL_PRIORITY_OPTIONS } from '@/components/goals/GoalPriorityIcon'
import { LinearGoalHealthStatus } from '@/components/goals/LinearGoalHealthStatus'
import {
  type Goal,
  type GoalDefinitionInput,
  type GoalFactorCatalogItem,
  type GoalFactorRule,
  type GoalFactorRuleInput,
  type GoalFactorWindow,
  type GoalFunding,
  type GoalFundingMode,
  type GoalLifecycleState,
  type GoalMetricSeries,
  useBindGoalFunding,
  useCreateGoal,
  useGoal,
  useGoalFactorCatalog,
  useGoalMetricSeries,
  useGoals,
  usePreviewGoalFundingBinding,
  useReviseGoalDefinition,
  useTransitionGoalLifecycle,
} from '@/components/goals/api'
import { createGoalCommandIdempotencyKey, goalExpectedState } from '@/components/goals/goalCommand'
import {
  formatGoalDecimalInput,
  goalDecimalToNumber,
  normalizeGoalDecimalPrecision,
  roundGoalDecimal,
} from '@/components/goals/goalDecimal'
import { goalFactorSetValidationError } from '@/components/goals/goalFactorValidation'
import { goalCurrencyFractionDigits } from '@/components/goals/goalFundsMoney'
import { type Period, PeriodSelector } from '@/components/transactions/PeriodSelector'
import { TransactionDateRangeDialog } from '@/components/transactions/TransactionDateRangeDialog'
import { useTransactionAccounts } from '@/components/transactions/api'
import { getPeriodDates } from '@/components/transactions/periodRange'
import { Button, workspaceAddButtonClassName } from '@/components/ui/Button'
import { VestryDatePicker } from '@/components/ui/VestryDatePicker'
import { VestryFilterPill } from '@/components/ui/VestryFilterPill'
import { VestryMultiSelection } from '@/components/ui/VestryMultiSelection'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { GROUPED_FORM_SURFACE_CLASS } from '@/components/ui/grouped-form-surface'
import { Switch } from '@/components/ui/switch'
import { VestryItemAlignedSelection } from '@/components/ui/vestry-selection-menu'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { cn } from '@/lib/utils'
import {
  Alert02Icon,
  Cancel01Icon,
  PauseIcon,
  PlayIcon,
  PlusSignIcon,
  Target02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { motion, useAnimationControls, useReducedMotion } from 'framer-motion'
import { type FormEvent, type KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { toast } from 'sonner'

const GOALS_WORKSPACE_LIFECYCLE_STATES = [
  'active',
  'paused',
  'archived',
] as const satisfies readonly GoalLifecycleState[]

const GOAL_MONEY_FORMAT = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const
const INVALID_CONTROL_CLASS =
  'border-destructive outline-2 outline-destructive/20 outline-offset-0 focus:border-destructive'
const CODEX_CHART_BLUE = '#2e9bf4'
const METRIC_SELECTOR_CLASS =
  'h-auto min-h-8 w-fit max-w-full rounded-[9px] px-2.5 py-1 text-[14px] [overflow-wrap:anywhere]'
const METRIC_CHART_COLORS = [
  CODEX_CHART_BLUE,
  '#8b5cf6',
  '#f59e0b',
  '#14b8a6',
  '#f97316',
  '#6366f1',
  '#ec4899',
  '#84a12f',
] as const

function formatUpdated(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? '—'
    : new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric' }).format(date)
}

function GoalPageError({ retry }: { retry: () => void }) {
  return (
    <div
      className="flex min-h-80 flex-col items-center justify-center gap-3 text-center"
      role="alert"
    >
      <HugeiconsIcon icon={Alert02Icon} size={20} strokeWidth={1.6} className="text-amber-ink" />
      <p className="text-sm text-muted-foreground">Unable to load goals</p>
      <Button type="button" variant="outline" size="sm" onClick={retry}>
        Retry
      </Button>
    </div>
  )
}

function GoalLibraryRow({ goal }: { goal: Goal }) {
  return (
    <Link
      to={`/goals/${goal.id}`}
      aria-label={`Open ${goal.definition.title}`}
      data-appgen-row
      className="group relative col-span-full grid min-h-12 min-w-0 grid-cols-subgrid items-center overflow-hidden rounded-xl px-3 py-2 hover:bg-muted/70 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-subtle focus-visible:ring-inset"
    >
      <span className="pointer-events-none relative z-10 min-w-0 truncate text-sm leading-5 font-medium text-foreground">
        {goal.definition.title}
      </span>
      <span className="pointer-events-none relative z-10 text-xs leading-[18px] text-muted-foreground tabular-nums">
        {formatUpdated(goal.updated_at)}
      </span>
      <span className="relative z-10 flex min-w-0 items-center justify-end">
        <LinearGoalHealthStatus health={goal.assessment?.health} showLabel={false} />
      </span>
    </Link>
  )
}

type GoalLibraryFilter = 'all' | 'active' | 'paused' | 'archived'

export default function GoalsPage() {
  const portfolio = useGoals(GOALS_WORKSPACE_LIFECYCLE_STATES)
  const goals = portfolio.data?.goals ?? []
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<GoalLibraryFilter>('all')
  const navigate = useNavigate()
  const filterOptions = useMemo(
    () => [
      { value: 'all' as const, label: 'All', count: goals.length },
      {
        value: 'active' as const,
        label: 'Active',
        count: goals.filter((goal) => goal.lifecycle_state === 'active').length,
      },
      {
        value: 'paused' as const,
        label: 'Paused',
        count: goals.filter((goal) => goal.lifecycle_state === 'paused').length,
      },
      {
        value: 'archived' as const,
        label: 'Archived',
        count: goals.filter((goal) => goal.lifecycle_state === 'archived').length,
      },
    ],
    [goals]
  )
  const filtered = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase()
    return goals.filter((goal) => {
      if (filter !== 'all' && goal.lifecycle_state !== filter) return false
      return !normalizedQuery || goal.definition.title.toLocaleLowerCase().includes(normalizedQuery)
    })
  }, [filter, goals, query])
  const currentGoals = filtered.filter((goal) => goal.lifecycle_state !== 'archived')
  const archivedGoals = filtered.filter((goal) => goal.lifecycle_state === 'archived')

  return (
    <div className="vestry-compact-typography flex min-h-0 w-full flex-1 flex-col bg-background font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Goals' }]}
        actions={
          <Button
            type="button"
            variant="outline"
            size="sm"
            className={workspaceAddButtonClassName}
            onClick={() => navigate('/goals/new')}
          >
            <HugeiconsIcon
              icon={PlusSignIcon}
              size={14}
              strokeWidth={1.8}
              className="shrink-0 text-muted-foreground"
              aria-hidden
            />
            New goal
          </Button>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container flex min-h-full w-full flex-col overflow-x-hidden p-4 select-none"
          aria-label="Goals"
        >
          <h1 className="sr-only">Goals</h1>
          <div className="mx-auto w-full max-w-[800px]">
            <div className="flex items-center justify-between gap-3">
              <fieldset className="m-0 flex min-w-0 flex-wrap gap-2 border-0 p-0">
                <legend className="sr-only">Filter goals</legend>
                {filterOptions.map((option) => (
                  <VestryFilterPill
                    key={option.value}
                    label={option.label}
                    count={option.count}
                    selected={filter === option.value}
                    onClick={() => setFilter(option.value)}
                  />
                ))}
              </fieldset>
            </div>

            <VestrySearchInput
              label="Search goals"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search goals"
              containerClassName="mt-5"
            />

            <div className="mt-7 grid grid-cols-[minmax(0,1fr)_minmax(120px,160px)_auto] gap-x-4 @container">
              {portfolio.isLoading ? (
                <div
                  className="col-span-full h-12 animate-pulse rounded-xl bg-surface-soft"
                  aria-label="Loading goals"
                />
              ) : portfolio.error ? (
                <div className="col-span-full">
                  <GoalPageError retry={() => portfolio.refetch()} />
                </div>
              ) : filtered.length === 0 ? (
                <output className="col-span-full flex min-h-72 flex-col items-center justify-center gap-4 px-4 text-center">
                  {goals.length === 0 ? (
                    <>
                      <HugeiconsIcon
                        icon={Target02Icon}
                        size={20}
                        strokeWidth={1.6}
                        className="text-muted-foreground"
                        aria-hidden
                      />
                      <div className="flex max-w-sm flex-col gap-1.5">
                        <p className="text-[13px] tracking-[-0.01em] text-muted-foreground">No goals yet</p>
                        <p className="text-[13px] tracking-[-0.01em] text-subtle">
                          Create a goal to start tracking progress toward your financial priorities.
                        </p>
                      </div>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => navigate('/goals/new')}
                        className={workspaceAddButtonClassName}
                      >
                        <HugeiconsIcon
                          icon={PlusSignIcon}
                          size={14}
                          strokeWidth={1.8}
                          className="shrink-0 text-muted-foreground"
                          aria-hidden
                        />
                        New goal
                      </Button>
                    </>
                  ) : (
                    <p className="text-[13px] tracking-[-0.01em] text-muted-foreground">
                      No matching goals
                    </p>
                  )}
                </output>
              ) : (
                <>
                  {currentGoals.map((goal) => (
                    <GoalLibraryRow key={goal.id} goal={goal} />
                  ))}
                  {archivedGoals.length > 0 ? (
                    <div className="col-span-full mt-5 px-3 py-2 text-xs leading-[18px] text-subtle">
                      Archived
                    </div>
                  ) : null}
                  {archivedGoals.map((goal) => (
                    <GoalLibraryRow key={goal.id} goal={goal} />
                  ))}
                </>
              )}
            </div>
          </div>
        </main>
      </div>
    </div>
  )
}

export function buildMetricSeries(
  response: GoalMetricSeries | undefined,
  factor: GoalFactorRule | undefined
): MetricPoint[] {
  if (!response || !factor) return []
  const series = response.series.find((item) => item.factor_rule_id === factor.id)
  if (!series) return []
  return series.points.map((point) => {
    const raw =
      point.observation.availability === 'unavailable'
        ? null
        : (point.observation.canonical_value ?? null)
    return {
      date: point.period_end,
      label: new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric' }).format(
        new Date(`${point.period_end}T00:00:00`)
      ),
      value: raw == null ? null : goalDecimalToNumber(raw),
      raw,
      health: 'unknown',
    }
  })
}

type GoalFactorDraft = {
  key: string
  persisted: boolean
  metricKey: string
  enabled: boolean
  windowKind: GoalFactorWindow['kind']
  windowMonths: string
  presentationRole: 'primary' | 'supporting'
  healthEffect: 'required' | 'informational'
  direction: 'at_least' | 'at_most'
  healthyBoundary: string
  criticalBoundary: string
}

function factorBoundaryUnit(item: GoalFactorCatalogItem, reportingCurrency: string) {
  if (item.unit_kind === 'reporting_currency') return reportingCurrency
  return item.unit_kind === 'percent' ? '%' : 'months'
}

function factorBoundaryFractionDigits(unit: string) {
  if (isMoneyUnit(unit)) return goalCurrencyFractionDigits(unit)
  return unit === 'months' ? 1 : 2
}

function roundedFactorBoundary(value: string, unit: string) {
  return roundGoalDecimal(value, factorBoundaryFractionDigits(unit)) ?? value
}

function GoalBoundaryInput({
  label,
  ariaLabel,
  value,
  unit,
  disabled,
  onChange,
  onCommit,
  compact = false,
  invalid = false,
}: {
  label: string
  ariaLabel: string
  value: string
  unit: string
  disabled: boolean
  onChange: (value: string) => void
  onCommit: () => void
  compact?: boolean
  invalid?: boolean
}) {
  const money = isMoneyUnit(unit)
  return (
    <label
      className={
        compact
          ? 'relative block w-[132px] shrink-0'
          : 'flex min-w-0 flex-col gap-1.5 text-xs text-muted-foreground'
      }
    >
      {compact ? null : label}
      <span className="relative block min-w-0">
        <input
          aria-label={ariaLabel}
          aria-invalid={invalid || undefined}
          className={cn(
            `h-8 w-full min-w-0 rounded-[9px] border border-border bg-background py-0 ps-2.5 text-[13px] text-foreground outline-none focus:border-subtle ${unit.length > 3 ? 'pe-20' : 'pe-14'}`,
            invalid && INVALID_CONTROL_CLASS
          )}
          disabled={disabled}
          inputMode="decimal"
          value={money ? formatGoalDecimalInput(value) : value}
          onBlur={onCommit}
          onChange={(event) =>
            onChange(money ? event.target.value.replaceAll(',', '') : event.target.value)
          }
        />
        <span
          aria-hidden
          className="pointer-events-none absolute inset-y-0 end-2.5 flex items-center text-[11px] text-subtle"
        >
          {unit}
        </span>
      </span>
    </label>
  )
}

function factorDraftFromRule(factor: GoalFactorRule): GoalFactorDraft {
  return {
    key: factor.id,
    persisted: true,
    metricKey: factor.metric_key,
    enabled: factor.enabled ?? true,
    windowKind: factor.window.kind,
    windowMonths: factor.window.months?.toString() ?? '3',
    presentationRole: factor.presentation_role ?? 'supporting',
    healthEffect: factor.health_effect ?? 'required',
    direction: factor.direction,
    healthyBoundary: roundedFactorBoundary(factor.healthy_boundary, factor.unit),
    criticalBoundary: roundedFactorBoundary(factor.critical_boundary, factor.unit),
  }
}

function newFactorDraft(item: GoalFactorCatalogItem): GoalFactorDraft {
  return {
    key: crypto.randomUUID(),
    persisted: false,
    metricKey: item.key,
    enabled: true,
    windowKind: item.supported_windows[0] ?? 'current_position',
    windowMonths: '3',
    presentationRole: 'supporting',
    healthEffect: 'required',
    direction: item.direction,
    healthyBoundary: '',
    criticalBoundary: '',
  }
}

function reconcilePrimaryFactor(drafts: GoalFactorDraft[]): GoalFactorDraft[] {
  const enabled = drafts.filter((factor) => factor.enabled)
  if (enabled.length === 0) return drafts
  const primary = enabled.find((factor) => factor.presentationRole === 'primary') ?? enabled[0]
  return drafts.map((factor) => ({
    ...factor,
    presentationRole:
      factor.enabled && factor.key === primary.key ? ('primary' as const) : ('supporting' as const),
  }))
}

function factorDraftsMatchGoal(drafts: GoalFactorDraft[], factors: GoalFactorRule[]) {
  if (drafts.length !== factors.length) return false
  return drafts.every((draft, index) => {
    const factor = factors[index]
    return (
      factor !== undefined &&
      draft.metricKey === factor.metric_key &&
      draft.enabled === factor.enabled &&
      draft.windowKind === factor.window.kind &&
      draft.windowMonths === (factor.window.months?.toString() ?? '3') &&
      draft.presentationRole === factor.presentation_role &&
      draft.healthEffect === factor.health_effect &&
      draft.direction === factor.direction &&
      compareDecimals(draft.healthyBoundary, factor.healthy_boundary) === 0 &&
      compareDecimals(draft.criticalBoundary, factor.critical_boundary) === 0
    )
  })
}

function normalizeFactorDrafts(
  drafts: GoalFactorDraft[],
  catalog: GoalFactorCatalogItem[]
): { factors: GoalFactorRuleInput[]; fieldErrors: Record<string, string> } {
  const factors: GoalFactorRuleInput[] = []
  const fieldErrors: Record<string, string> = {}
  for (const draft of reconcilePrimaryFactor(drafts)) {
    const item = catalog.find((candidate) => candidate.key === draft.metricKey)
    if (!item) {
      fieldErrors.metrics = 'Choose an available metric.'
      continue
    }
    const healthy = normalizeGoalDecimalPrecision(draft.healthyBoundary, 6, 24)
    const critical = normalizeGoalDecimalPrecision(draft.criticalBoundary, 6, 24)
    if (healthy === null) {
      fieldErrors[`${draft.key}.healthy`] = `Enter a valid healthy boundary for ${item.label}.`
    }
    if (critical === null) {
      fieldErrors[`${draft.key}.critical`] = `Enter a valid critical boundary for ${item.label}.`
    }
    const boundaryOrder =
      healthy !== null && critical !== null ? compareDecimals(critical, healthy) : null
    if (
      (item.direction === 'at_least' && boundaryOrder !== null && boundaryOrder >= 0) ||
      (item.direction === 'at_most' && boundaryOrder !== null && boundaryOrder <= 0)
    ) {
      const message =
        item.direction === 'at_least'
          ? `${item.label}: critical must be below healthy.`
          : `${item.label}: critical must be above healthy.`
      fieldErrors[`${draft.key}.healthy`] = message
      fieldErrors[`${draft.key}.critical`] = message
    }
    if (!item.supported_windows.includes(draft.windowKind)) {
      fieldErrors.metrics = `${item.label}: choose a supported observation window.`
    }
    const trailingMonths = Number(draft.windowMonths)
    if (
      draft.windowKind === 'trailing_months' &&
      (!Number.isInteger(trailingMonths) || trailingMonths < 1 || trailingMonths > 24)
    ) {
      fieldErrors[`${draft.key}.months`] =
        `${item.label}: trailing months must be a whole number from 1 to 24.`
    }
    if (healthy === null || critical === null) continue
    factors.push({
      metric_key: item.key,
      enabled: draft.enabled,
      scope: { type: 'ledger' },
      window: {
        kind: draft.windowKind,
        ...(draft.windowKind === 'trailing_months' ? { months: trailingMonths } : {}),
      },
      presentation_role: draft.presentationRole,
      health_effect: draft.healthEffect,
      direction: item.direction,
      healthy_boundary: healthy,
      critical_boundary: critical,
    })
  }
  if (Object.keys(fieldErrors).length === 0) {
    const factorSetError = goalFactorSetValidationError(factors)
    if (factorSetError) fieldErrors.metrics = factorSetError
  }
  return { factors, fieldErrors }
}

function GoalIdentityFields({
  title,
  purpose,
  disabled,
  error,
  appearance = 'detail',
  titlePlaceholder,
  onTitleChange,
  onPurposeChange,
  onBlur,
  onKeyDown,
}: {
  title: string
  purpose: string
  disabled: boolean
  error: string | null
  appearance?: 'detail' | 'creation'
  titlePlaceholder?: string
  onTitleChange: (value: string) => void
  onPurposeChange: (value: string) => void
  onBlur?: () => void
  onKeyDown?: (event: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => void
}) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <input
        aria-label="Goal name"
        aria-invalid={Boolean(error)}
        className={cn(
          'w-full border-0 bg-transparent outline-none placeholder:text-subtle disabled:opacity-50',
          appearance === 'creation'
            ? 'min-w-0 p-0 text-[24px] font-semibold tracking-[-0.035em] text-foreground placeholder:tracking-[-0.025em]'
            : 'vestry-type-display -mx-1 px-1 font-normal text-foreground',
          error && 'rounded-sm outline-2 outline-offset-4 outline-destructive'
        )}
        disabled={disabled}
        maxLength={255}
        placeholder={titlePlaceholder}
        value={title}
        onChange={(event) => onTitleChange(event.target.value)}
        onBlur={onBlur}
        onKeyDown={onKeyDown}
      />
      <textarea
        rows={1}
        aria-label="Goal purpose"
        className={cn(
          'field-sizing-content w-full resize-none border-0 bg-transparent text-muted-foreground outline-none placeholder:text-subtle disabled:opacity-50',
          appearance === 'creation'
            ? 'mt-2 p-0 text-[13px] tracking-[-0.01em]'
            : '-mx-1 mt-1.5 px-1 text-xs'
        )}
        disabled={disabled}
        placeholder="Why does this goal matter?"
        value={purpose}
        onChange={(event) => onPurposeChange(event.target.value)}
        onBlur={onBlur}
        onKeyDown={onKeyDown}
      />
      {error ? (
        <p className="text-xs text-red-ink" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  )
}

type GoalDefinitionPanelProps =
  | {
      mode: 'create'
      reportingCurrency: string
      saving: boolean
      locked: boolean
      onCancel: () => void
      onSubmit: (submission: GoalCreateSubmission) => Promise<void>
      goal?: never
    }
  | { mode?: 'edit'; goal: Goal; reportingCurrency?: never }

type GoalCreateFundingSetup = {
  mode: GoalFundingMode
  accountId: string | null
  includeAccountBalance: boolean
}

type GoalCreateSubmission = {
  definition: GoalDefinitionInput
  funding: GoalCreateFundingSetup | null
}

function GoalDefinitionPanel(props: GoalDefinitionPanelProps) {
  const timeZone = useProfileTimezone()
  const creating = props.mode === 'create'
  const goal = creating ? null : props.goal
  const navigate = useNavigate()
  const revise = useReviseGoalDefinition(goal?.id ?? '')
  const transition = useTransitionGoalLifecycle()
  const [archiveOpen, setArchiveOpen] = useState(false)
  const isArchived = goal?.lifecycle_state === 'archived'
  const catalogQuery = useGoalFactorCatalog()
  const catalog = catalogQuery.data?.factors ?? []
  const [title, setTitle] = useState(goal?.definition.title ?? '')
  const [purpose, setPurpose] = useState(goal?.definition.purpose ?? '')
  const [priority, setPriority] = useState(goal?.definition.priority ?? 'none')
  const [effectiveFrom, setEffectiveFrom] = useState(
    () => goal?.definition.effective_from ?? getLocalDateKey(new Date(), timeZone)
  )
  const [factorDrafts, setFactorDrafts] = useState<GoalFactorDraft[]>(() =>
    goal ? goal.definition.factors.map(factorDraftFromRule) : []
  )
  const [includeFunding, setIncludeFunding] = useState(false)
  const [fundingTarget, setFundingTarget] = useState('')
  const [fundingMode, setFundingMode] = useState<GoalFundingMode>('virtual')
  const [fundingAccountId, setFundingAccountId] = useState('')
  const [includeAccountBalance, setIncludeAccountBalance] = useState(true)
  const [factorSearch, setFactorSearch] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [validationAttempted, setValidationAttempted] = useState(false)
  const formRef = useRef<HTMLFormElement>(null)
  const submitShake = useAnimationControls()
  const reduceMotion = useReducedMotion()
  const createLocked = creating && props.locked
  const busy = creating ? props.saving : revise.isPending || transition.isPending
  const definitionDisabled = busy || createLocked
  const enabledFactorDrafts = factorDrafts.filter((factor) => factor.enabled)
  const selectedMetricKeys = Array.from(
    new Set(enabledFactorDrafts.map((factor) => factor.metricKey))
  )
  const reportingCurrency = creating
    ? props.reportingCurrency
    : (goal?.definition.factors.find((factor) => isMoneyUnit(factor.unit))?.unit ??
      goal?.assessment?.factors.find(
        (factor) => factor.observation.scope_payload?.reporting_currency
      )?.observation.scope_payload.reporting_currency ??
      goal?.definition.funding_plan?.currency ??
      'currency')
  const accountsQuery = useTransactionAccounts({
    enabled: creating && includeFunding && fundingMode === 'existing',
  })
  const fundingAccounts = useMemo(
    () =>
      uniqueRealAssetAccounts([
        accountsQuery.data?.source_accounts,
        accountsQuery.data?.destination_accounts,
      ]).filter((account) => account.currency_code === reportingCurrency),
    [accountsQuery.data, reportingCurrency]
  )
  const dirty =
    creating ||
    (goal !== null &&
      (priority !== goal.definition.priority ||
        effectiveFrom !== goal.definition.effective_from ||
        !factorDraftsMatchGoal(factorDrafts, goal.definition.factors)))

  const normalized = normalizeFactorDrafts(factorDrafts, catalog)
  const normalizedFundingTarget = fundingTarget.trim()
    ? normalizeGoalDecimalPrecision(
        fundingTarget,
        goalCurrencyFractionDigits(reportingCurrency),
        24
      )
    : null
  const validationErrors: Record<string, string> = {}
  if (creating && !title.trim()) validationErrors.title = 'Enter a goal name'
  if (
    enabledFactorDrafts.length === 0 &&
    (creating ? !includeFunding : !goal?.definition.funding_plan)
  ) {
    validationErrors.metrics = 'Select at least one metric or add funding'
  }
  Object.assign(validationErrors, normalized.fieldErrors)
  if (creating && includeFunding) {
    if (
      fundingTarget.trim() &&
      (normalizedFundingTarget === null || compareDecimals(normalizedFundingTarget, '0') !== 1)
    ) {
      validationErrors.fundingTarget = 'Funding target must be greater than zero'
    }
    if (
      fundingMode === 'existing' &&
      !fundingAccounts.some((account) => account.id === fundingAccountId)
    ) {
      validationErrors.fundingAccount = `Choose an existing ${reportingCurrency} funding account`
    }
  }
  const fieldErrors = creating && validationAttempted ? validationErrors : {}
  const validationMessage = Object.values(fieldErrors)[0]
  const dependenciesUnavailable =
    (!createLocked &&
      enabledFactorDrafts.length > 0 &&
      (catalogQuery.isLoading || catalogQuery.isError)) ||
    (creating &&
      includeFunding &&
      fundingMode === 'existing' &&
      (accountsQuery.isLoading || accountsQuery.isError))

  const updateFactorDraft = (key: string, patch: Partial<GoalFactorDraft>) => {
    setFactorDrafts((current) =>
      reconcilePrimaryFactor(
        current.map((factor) => (factor.key === key ? { ...factor, ...patch } : factor))
      )
    )
  }

  const toggleMetric = (metricKey: string, selected: boolean) => {
    setFactorDrafts((current) => {
      const existing = current.find((factor) => factor.metricKey === metricKey)
      if (existing) {
        if (!selected && !existing.persisted) {
          return reconcilePrimaryFactor(
            current.filter((factor) => factor.metricKey !== metricKey || factor.persisted)
          )
        }
        return reconcilePrimaryFactor(
          current.map((factor) =>
            factor.metricKey === metricKey ? { ...factor, enabled: selected } : factor
          )
        )
      }
      const item = catalog.find((candidate) => candidate.key === metricKey)
      return item && selected ? reconcilePrimaryFactor([...current, newFactorDraft(item)]) : current
    })
  }

  const replaceMetric = (draftKey: string, metricKey: string) => {
    const item = catalog.find((candidate) => candidate.key === metricKey)
    if (!item) return
    setFactorDrafts((current) => {
      if (current.some((factor) => factor.key !== draftKey && factor.metricKey === metricKey)) {
        return current
      }
      return reconcilePrimaryFactor(
        current.map((factor) => {
          if (factor.key !== draftKey) return factor
          return {
            ...newFactorDraft(item),
            key: factor.key,
            persisted: factor.persisted,
            presentationRole: factor.presentationRole,
          }
        })
      )
    })
  }

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (busy || dependenciesUnavailable) return
    setError(null)
    const firstError = Object.values(validationErrors)[0]
    if (firstError) {
      if (!creating) {
        setError(firstError)
        return
      }
      setValidationAttempted(true)
      if (!reduceMotion) {
        submitShake.stop()
        submitShake.set({ x: 0 })
        void submitShake.start({
          x: [0, -4, 4, -4, 4, 0],
          transition: { duration: 0.32, ease: 'easeInOut' },
        })
      }
      requestAnimationFrame(() => {
        formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
      })
      return
    }
    try {
      if (creating) {
        await props.onSubmit({
          definition: {
            title: title.trim(),
            purpose: purpose.trim() || null,
            priority,
            effective_from: effectiveFrom,
            factors: normalized.factors,
            funding_plan: includeFunding
              ? { currency: reportingCurrency, target_amount: normalizedFundingTarget }
              : null,
          },
          funding: includeFunding
            ? {
                mode: fundingMode,
                accountId: fundingMode === 'existing' ? fundingAccountId : null,
                includeAccountBalance: fundingMode === 'existing' && includeAccountBalance,
              }
            : null,
        })
        return
      }
      if (!goal) return
      const definitionChanged =
        priority !== goal.definition.priority ||
        effectiveFrom !== goal.definition.effective_from ||
        !factorDraftsMatchGoal(factorDrafts, goal.definition.factors)
      if (definitionChanged) {
        await revise.mutateAsync({
          idempotency_key: createGoalCommandIdempotencyKey('settings', goal.id),
          expected_state: goalExpectedState(goal),
          definition: {
            title: goal.definition.title,
            purpose: goal.definition.purpose ?? null,
            priority,
            effective_from: effectiveFrom,
            factors: normalized.factors,
            funding_plan: goal.definition.funding_plan ?? null,
          },
        })
      }
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : creating
            ? 'Unable to create goal'
            : 'Unable to save goal settings'
      )
    }
  }

  const archive = async () => {
    if (!goal) return
    setError(null)
    if (!isArchived && goal.funding) {
      setArchiveOpen(true)
      return
    }
    try {
      await transition.mutateAsync({
        goal_id: goal.id,
        idempotency_key: createGoalCommandIdempotencyKey(isArchived ? 'unarchive' : 'archive', goal.id),
        expected_state: goalExpectedState(goal),
        to_state: isArchived ? 'active' : 'archived',
        reason: isArchived ? 'Unarchived from Goal settings' : 'Archived from Goal settings',
      })
      toast.success(isArchived ? 'Goal unarchived' : 'Goal archived', {
        icon: isArchived ? toastIcons.restore : toastIcons.archive,
      })
      navigate('/goals')
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Unable to update goal'
      setError(message)
      toast.error(isArchived ? 'Could not unarchive goal' : 'Could not archive goal', {
        description: message,
      })
    }
  }

  return (
    <form
      ref={formRef}
      noValidate
      role={creating ? undefined : 'tabpanel'}
      aria-label={creating ? 'Create goal' : 'Settings'}
      className={creating ? 'flex flex-col gap-8' : 'flex flex-col gap-10'}
      onSubmit={save}
    >
      {creating ? (
        <div className="mb-2 flex min-w-0 items-start gap-3 px-1">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-[10px] bg-muted/80 text-subtle">
            <HugeiconsIcon icon={Target02Icon} size={17} strokeWidth={1.7} aria-hidden />
          </span>
          <div className="min-w-0 flex-1">
            <GoalIdentityFields
              title={title}
              purpose={purpose}
              disabled={definitionDisabled}
              error={fieldErrors.title ?? null}
              appearance="creation"
              titlePlaceholder="New goal"
              onTitleChange={setTitle}
              onPurposeChange={setPurpose}
            />
          </div>
        </div>
      ) : null}
      <section className="flex flex-col gap-3">
        <header className="px-2">
          <h2 className="text-[15px] font-medium tracking-[-0.02em] text-foreground">General</h2>
        </header>
        <div className={`${GROUPED_FORM_SURFACE_CLASS} px-4`}>
          <div className="flex min-h-[60px] items-center justify-between gap-6 border-b border-border-soft py-3">
            <span className="text-sm font-medium text-foreground">Priority</span>
            <VestryItemAlignedSelection
              ariaLabel="Goal priority"
              disabled={definitionDisabled}
              value={priority}
              onValueChange={(value) => setPriority(value as Goal['definition']['priority'])}
              options={GOAL_PRIORITY_OPTIONS}
              triggerClassName="h-7 w-40 rounded-[8px] px-2 text-[14px]"
              contentClassName="w-40"
              itemClassName="text-[14px]"
            />
          </div>
          <div className="flex min-h-[60px] items-center justify-between gap-6 py-3">
            <span className="text-sm font-medium text-foreground">Effective from</span>
            <VestryDatePicker
              value={effectiveFrom}
              onChange={setEffectiveFrom}
              ariaLabel="Goal effective date"
              disabled={definitionDisabled}
            />
          </div>
        </div>
      </section>

      <section className="flex flex-col gap-3" aria-labelledby="goal-metrics-heading">
        <div className="flex items-center justify-between gap-3 px-2">
          <div>
            <h2
              id="goal-metrics-heading"
              className="text-[15px] font-medium tracking-[-0.02em] text-foreground"
            >
              Metrics
            </h2>
          </div>
          <VestryMultiSelection
            selectedValues={selectedMetricKeys}
            options={catalog
              .filter((item) =>
                item.label.toLocaleLowerCase().includes(factorSearch.toLocaleLowerCase())
              )
              .map((item) => ({
                value: item.key,
                label: item.label,
                badge: item.unit_kind === 'reporting_currency' ? reportingCurrency : item.unit_kind,
                ariaLabel: item.label,
              }))}
            search={factorSearch}
            onSearchChange={setFactorSearch}
            onToggle={toggleMetric}
            placeholder="Select metrics"
            searchPlaceholder="Search metrics"
            emptyText="No metrics found"
            ariaLabel="Goal metrics"
            ariaInvalid={Boolean(fieldErrors.metrics)}
            triggerClassName={
              fieldErrors.metrics
                ? 'border border-destructive outline-2 outline-destructive/20'
                : undefined
            }
            loading={catalogQuery.isLoading}
            error={catalogQuery.isError}
            onRetry={() => catalogQuery.refetch()}
            triggerVariant="add"
            disabled={definitionDisabled}
          />
        </div>
        <div
          className={cn(
            GROUPED_FORM_SURFACE_CLASS,
            'p-4',
            fieldErrors.metrics && INVALID_CONTROL_CLASS
          )}
        >
          {enabledFactorDrafts.map((draft) => {
            const item = catalog.find((candidate) => candidate.key === draft.metricKey)
            if (!item) return null
            const boundaryUnit = factorBoundaryUnit(item, reportingCurrency)
            const factorIndex = enabledFactorDrafts.findIndex((factor) => factor.key === draft.key)
            const usesPeriodEndBalance =
              draft.windowKind === 'current_position' && item.supported_windows.length === 1
            return (
              <div
                key={draft.key}
                className={factorIndex > 0 ? 'mt-4 border-t border-border pt-4' : ''}
                aria-label={`${item.label} metric rule`}
              >
                <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
                  <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
                    <VestryItemAlignedSelection
                      ariaLabel={`${item.label} metric type`}
                      disabled={definitionDisabled}
                      value={item.key}
                      onValueChange={(value) => replaceMetric(draft.key, value)}
                      options={catalog
                        .filter(
                          (candidate) =>
                            candidate.key === item.key ||
                            !selectedMetricKeys.includes(candidate.key)
                        )
                        .map((candidate) => ({ value: candidate.key, label: candidate.label }))}
                      triggerClassName={METRIC_SELECTOR_CLASS}
                      contentClassName="w-56"
                      itemClassName="text-[14px]"
                    />
                    <VestryItemAlignedSelection
                      ariaLabel={`${item.label} health effect`}
                      disabled={definitionDisabled}
                      value={draft.healthEffect}
                      onValueChange={(value) =>
                        updateFactorDraft(draft.key, {
                          healthEffect: value as GoalFactorDraft['healthEffect'],
                        })
                      }
                      options={[
                        { value: 'required', label: 'Required' },
                        { value: 'informational', label: 'Informational' },
                      ]}
                      triggerClassName={METRIC_SELECTOR_CLASS}
                      itemClassName="text-[14px]"
                    />
                  </div>
                  <span className="flex shrink-0 items-center gap-2">
                    <span className="text-xs text-subtle">
                      {draft.presentationRole === 'primary' ? 'Primary' : 'Supporting'}
                    </span>
                    {factorIndex > 0 ? (
                      <button
                        type="button"
                        aria-label={`Remove ${item.label} metric`}
                        disabled={definitionDisabled}
                        className="flex size-7 items-center justify-center rounded-[8px] text-subtle transition-colors hover:bg-muted hover:text-foreground disabled:opacity-40"
                        onClick={() => toggleMetric(item.key, false)}
                      >
                        <HugeiconsIcon
                          icon={Cancel01Icon}
                          size={14}
                          strokeWidth={1.7}
                          aria-hidden
                        />
                      </button>
                    ) : null}
                  </span>
                </div>
                <div className="mt-1 flex min-w-0 items-start gap-3 ps-3">
                  <span
                    aria-hidden
                    className="h-8 w-4 shrink-0 rounded-bl-[10px] border-b border-l border-border"
                  />
                  <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2.5 gap-y-2 pt-4 text-[13px] text-secondary-text">
                    {usesPeriodEndBalance ? null : (
                      <>
                        <span>Observe</span>
                        <VestryItemAlignedSelection
                          ariaLabel={`${item.label} window`}
                          disabled={definitionDisabled}
                          value={draft.windowKind}
                          onValueChange={(value) =>
                            updateFactorDraft(draft.key, {
                              windowKind: value as GoalFactorWindow['kind'],
                            })
                          }
                          options={item.supported_windows.map((window) => ({
                            value: window,
                            label: window.replaceAll('_', ' '),
                          }))}
                          triggerClassName={METRIC_SELECTOR_CLASS}
                          itemClassName="text-[14px]"
                        />
                      </>
                    )}
                    {draft.windowKind === 'trailing_months' ? (
                      <label className="inline-flex items-center gap-2.5">
                        <span>over</span>
                        <input
                          aria-label={`${item.label} trailing months`}
                          aria-invalid={Boolean(fieldErrors[`${draft.key}.months`]) || undefined}
                          className={cn(
                            'h-8 w-16 rounded-[9px] border border-border bg-background px-2.5 text-[13px] text-foreground outline-none focus:border-subtle',
                            fieldErrors[`${draft.key}.months`] && INVALID_CONTROL_CLASS
                          )}
                          disabled={definitionDisabled}
                          type="number"
                          min="1"
                          max="24"
                          value={draft.windowMonths}
                          onChange={(event) =>
                            updateFactorDraft(draft.key, { windowMonths: event.target.value })
                          }
                        />
                        <span>months</span>
                      </label>
                    ) : null}
                    <span>{usesPeriodEndBalance ? 'Healthy at' : 'healthy at'}</span>
                    <GoalBoundaryInput
                      label="Healthy boundary"
                      ariaLabel={`${item.label} healthy boundary`}
                      invalid={Boolean(fieldErrors[`${draft.key}.healthy`])}
                      value={draft.healthyBoundary}
                      unit={boundaryUnit}
                      disabled={definitionDisabled}
                      compact
                      onChange={(value) => updateFactorDraft(draft.key, { healthyBoundary: value })}
                      onCommit={() =>
                        updateFactorDraft(draft.key, {
                          healthyBoundary: roundedFactorBoundary(
                            draft.healthyBoundary,
                            boundaryUnit
                          ),
                        })
                      }
                    />
                    <span>critical at</span>
                    <GoalBoundaryInput
                      label="Critical boundary"
                      ariaLabel={`${item.label} critical boundary`}
                      invalid={Boolean(fieldErrors[`${draft.key}.critical`])}
                      value={draft.criticalBoundary}
                      unit={boundaryUnit}
                      disabled={definitionDisabled}
                      compact
                      onChange={(value) =>
                        updateFactorDraft(draft.key, { criticalBoundary: value })
                      }
                      onCommit={() =>
                        updateFactorDraft(draft.key, {
                          criticalBoundary: roundedFactorBoundary(
                            draft.criticalBoundary,
                            boundaryUnit
                          ),
                        })
                      }
                    />
                    {usesPeriodEndBalance ? <span>measured at each period end</span> : null}
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      </section>

      {creating ? (
        <section className="flex flex-col gap-3" aria-labelledby="goal-create-funding-heading">
          <div className="flex items-center justify-between gap-3 px-2">
            <h2
              id="goal-create-funding-heading"
              className="text-[15px] font-medium tracking-[-0.02em] text-foreground"
            >
              Funding
            </h2>
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={definitionDisabled}
              onClick={() => {
                setIncludeFunding((current) => !current)
                setError(null)
              }}
            >
              {includeFunding ? 'Remove funding' : 'Add funding'}
            </Button>
          </div>
          {includeFunding ? (
            <div className={`${GROUPED_FORM_SURFACE_CLASS} px-4`}>
              <div className="flex min-h-[60px] items-center justify-between gap-6 border-b border-border-soft py-3">
                <span className="text-sm font-medium text-foreground">Target amount</span>
                <GoalBoundaryInput
                  label="Funding target"
                  ariaLabel="Funding target amount"
                  invalid={Boolean(fieldErrors.fundingTarget)}
                  value={fundingTarget}
                  unit={reportingCurrency}
                  disabled={definitionDisabled}
                  compact
                  onChange={setFundingTarget}
                  onCommit={() =>
                    setFundingTarget(roundedFactorBoundary(fundingTarget, reportingCurrency))
                  }
                />
              </div>
              <div className="flex min-h-[60px] items-center justify-between gap-6 border-b border-border-soft py-3">
                <span className="text-sm font-medium text-foreground">Funding account</span>
                <VestryItemAlignedSelection
                  ariaLabel="Funding account type"
                  disabled={busy}
                  value={fundingMode}
                  onValueChange={(value) => {
                    setFundingMode(value as GoalFundingMode)
                    setFundingAccountId('')
                    setError(null)
                  }}
                  options={[
                    { value: 'virtual', label: 'Virtual account' },
                    { value: 'existing', label: 'Existing account' },
                  ]}
                  triggerClassName="h-7 w-40 rounded-[8px] px-2 text-[14px]"
                  contentClassName="w-40"
                  itemClassName="text-[14px]"
                />
              </div>
              {fundingMode === 'existing' ? (
                <>
                  <div className="flex min-h-[60px] items-center justify-between gap-6 border-b border-border-soft py-3">
                    <span className="text-sm font-medium text-foreground">Account</span>
                    <AccountIdentityPicker
                      id="goal-create-funding-account"
                      label="Funding account"
                      ariaInvalid={Boolean(fieldErrors.fundingAccount)}
                      value={fundingAccountId}
                      accounts={fundingAccounts}
                      onValueChange={(value) => {
                        setFundingAccountId(value)
                        setError(null)
                      }}
                      placeholder={`Choose a ${reportingCurrency} account`}
                      emptyMessage={`No ${reportingCurrency} asset accounts found.`}
                      loading={accountsQuery.isLoading}
                      disabled={busy}
                      className={cn(
                        'h-8 w-64 rounded-[9px]',
                        fieldErrors.fundingAccount && INVALID_CONTROL_CLASS
                      )}
                      contentClassName="w-64"
                    />
                  </div>
                  <div className="flex min-h-[60px] items-center justify-between gap-6 py-3">
                    <label
                      className="text-sm font-medium text-foreground"
                      htmlFor="goal-create-include-balance"
                    >
                      Include account balance
                    </label>
                    <Switch
                      id="goal-create-include-balance"
                      checked={includeAccountBalance}
                      onCheckedChange={setIncludeAccountBalance}
                      disabled={busy}
                    />
                  </div>
                </>
              ) : null}
            </div>
          ) : null}
          {includeFunding && fundingMode === 'existing' && accountsQuery.isError ? (
            <div
              className="flex items-center justify-between gap-3 px-2 text-[13px] text-red-ink"
              role="alert"
            >
              <span>Accounts could not be loaded.</span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => accountsQuery.refetch()}
              >
                Retry
              </Button>
            </div>
          ) : null}
        </section>
      ) : null}

      {creating ? null : (
        <section className="flex flex-col gap-3">
          <header className="px-2">
            <h2 className="text-[15px] font-medium tracking-[-0.02em] text-foreground">
              Danger zone
            </h2>
          </header>
          <div className={`${GROUPED_FORM_SURFACE_CLASS} px-4`}>
            <div className="flex min-h-[60px] items-center justify-between gap-6 py-3">
              <span className="text-sm font-medium text-foreground">{isArchived ? 'Unarchive goal' : 'Archive goal'}</span>
              <Button
                type="button"
                variant={isArchived ? 'outline' : 'destructive'}
                size="sm"
                disabled={definitionDisabled}
                onClick={archive}
              >
                {isArchived ? 'Unarchive goal' : 'Archive goal'}
              </Button>
            </div>
          </div>
        </section>
      )}

      {archiveOpen && goal?.funding ? (
        <GoalFundingArchiveDialog goal={{ ...goal, funding: goal.funding }} onClose={() => setArchiveOpen(false)} />
      ) : null}

      {creating ? (
        <>
          {error || (validationMessage && !fieldErrors.title) ? (
            <p className="px-1 text-[13px] text-red-ink" role="alert">
              {error ?? validationMessage}
            </p>
          ) : null}
          <motion.div
            className="flex items-center justify-end gap-2 px-1 pt-1"
            animate={submitShake}
          >
            <Button type="button" variant="outline" size="sm" onClick={props.onCancel}>
              Cancel
            </Button>
            <Button
              type="submit"
              size="sm"
              disabled={busy || dependenciesUnavailable}
              aria-busy={busy}
            >
              {createLocked ? 'Retry funding' : 'Confirm'}
            </Button>
          </motion.div>
        </>
      ) : (
        <div className="flex items-center justify-between gap-4 px-4 py-3">
          <p className="text-sm text-red-ink" role={error ? 'alert' : undefined}>
            {error}
          </p>
          <Button
            className="ms-auto"
            type="submit"
            size="sm"
            disabled={!dirty || busy || catalogQuery.isLoading || catalogQuery.isError}
          >
            Save
          </Button>
        </div>
      )}
    </form>
  )
}

function GoalFundingControls({
  goal,
  funding,
  virtualFundsNeedRelease,
  onBindingAction,
}: {
  goal: Goal
  funding: GoalFunding | null
  virtualFundsNeedRelease: boolean
  onBindingAction: (action: GoalFundingBindingAction) => void
}) {
  if (!funding) {
    return (
      <Button type="button" size="sm" onClick={() => onBindingAction('bind')}>
        Bind funding account
      </Button>
    )
  }

  return (
    <>
      <GoalFundingActions
        goal={{ ...goal, funding }}
        onChangeBinding={() => onBindingAction('rebind')}
        onRemoveBinding={virtualFundsNeedRelease ? undefined : () => onBindingAction('unbind')}
        showManagementMenu={false}
      />
    </>
  )
}

function GoalFundingAccountControl({
  goal,
  funding,
  virtualFundsNeedRelease,
  onBindingAction,
}: {
  goal: Goal
  funding: GoalFunding
  virtualFundsNeedRelease: boolean
  onBindingAction: (action: GoalFundingBindingAction) => void
}) {
  const accountIdentity = (
    <span className="vestry-type-normal inline-flex min-w-0 max-w-full items-center gap-1.5">
      <AccountCardThumbnail
        account={{
          id: funding.funding_account.id,
          name: funding.funding_account.name,
          card_network: null,
        }}
        width={24}
      />
      <span className="min-w-0 max-w-[16rem] truncate font-semibold">
        {funding.funding_account.name}
      </span>
    </span>
  )

  if (goal.lifecycle_state === 'archived') return accountIdentity

  return (
    <GoalFundingManagementMenu
      goal={{ ...goal, funding }}
      onChangeBinding={() => onBindingAction('rebind')}
      onRemoveBinding={virtualFundsNeedRelease ? undefined : () => onBindingAction('unbind')}
      trigger={
        <button
          type="button"
          aria-label={`Funding account ${funding.funding_account.name} menu`}
          className="group -m-1.5 inline-flex min-w-0 max-w-full cursor-pointer rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] supports-[corner-shape:squircle]:[corner-shape:squircle] p-1.5 text-left transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong data-[state=open]:bg-muted"
        >
          {accountIdentity}
        </button>
      }
    />
  )
}

function GoalFundingPanel({ goal }: { goal: Goal }) {
  const [bindingAction, setBindingAction] = useState<GoalFundingBindingAction | null>(null)
  const plan = goal.definition.funding_plan
  const funding = goal.funding

  if (!plan) return null

  const virtualFundsNeedRelease =
    funding?.funding_mode === 'virtual' && compareDecimals(funding.current_amount, '0') === 1
  const currentAmount = goalDecimalToNumber(funding?.current_amount)
  const targetAmount = goalDecimalToNumber(plan.target_amount)
  const fundingRatio =
    currentAmount !== null && targetAmount !== null && targetAmount > 0
      ? Math.max(0, currentAmount / targetAmount)
      : null
  const fundingProgress = fundingRatio === null ? null : Math.min(100, fundingRatio * 100)
  const fundingPercentage =
    fundingRatio === null
      ? '—'
      : `${moneyDisplayString(fundingRatio * 100, null, GOAL_MONEY_FORMAT)}%`
  const fundingAccountName = funding?.funding_account.name ?? 'No funding account bound'

  return (
    <section className="flex flex-col gap-3" aria-labelledby="goal-funding-heading">
      <header className="px-2">
        <h2
          id="goal-funding-heading"
          className="text-[15px] font-medium tracking-[-0.02em] text-foreground"
        >
          Funding
        </h2>
      </header>
      <div className={`${GROUPED_FORM_SURFACE_CLASS} p-5`}>
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
          {funding ? (
            <GoalFundingAccountControl
              goal={goal}
              funding={funding ?? null}
              virtualFundsNeedRelease={virtualFundsNeedRelease}
              onBindingAction={setBindingAction}
            />
          ) : null}
          {goal.lifecycle_state !== 'archived' ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <GoalFundingControls
                goal={goal}
                funding={funding ?? null}
                virtualFundsNeedRelease={virtualFundsNeedRelease}
                onBindingAction={setBindingAction}
              />
            </div>
          ) : null}
        </div>
        <div className="mt-5 space-y-1.5">
          <GoalMetricValue
            value={funding?.current_amount ?? null}
            unit={plan.currency}
            className="vestry-type-money block py-3 text-center text-foreground"
          />
          <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-3">
            {plan.target_amount ? (
              <p className="flex flex-wrap items-baseline gap-x-1.5 text-xs text-muted-foreground">
                <span>Target</span>
                <GoalMetricValue value={plan.target_amount} unit={plan.currency} />
              </p>
            ) : null}
            <p className="flex items-baseline gap-1.5 text-xs text-muted-foreground">
              <span className="tabular-nums text-foreground">{fundingPercentage}</span>
              <span>funded</span>
            </p>
          </div>
        </div>
        {fundingProgress !== null ? (
          <BudgetPaceTickStrip
            ratio={fundingProgress / 100}
            progressbarLabel={`Funding progress for ${fundingAccountName}`}
            className="mt-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
          />
        ) : null}

        {funding ? <GoalFundingLedger goal={goal} /> : null}
      </div>
      {bindingAction ? (
        <GoalFundingBindingDialog
          goal={goal}
          action={bindingAction}
          onClose={() => setBindingAction(null)}
        />
      ) : null}
    </section>
  )
}

function GoalAnalyticsPanel({
  goal,
  series,
  period,
  startDate,
  endDate,
  timezone,
  loading,
  onPeriodChange,
  onCustomRequest,
}: {
  goal: Goal
  series: GoalMetricSeries | undefined
  period: Period
  startDate?: string
  endDate?: string
  timezone: string
  loading: boolean
  onPeriodChange: (period: Period) => void
  onCustomRequest: () => void
}) {
  const enabledFactors = goal.definition.factors.filter((item) => item.enabled)
  const defaultFactor =
    enabledFactors.find((item) => item.presentation_role === 'primary') ?? enabledFactors[0]
  const [selectedFactorId, setSelectedFactorId] = useState<string | null>(defaultFactor?.id ?? null)
  const factor = enabledFactors.find((item) => item.id === selectedFactorId) ?? defaultFactor
  const factorIndex = factor ? enabledFactors.findIndex((item) => item.id === factor.id) : 0
  const chartColor = METRIC_CHART_COLORS[Math.max(factorIndex, 0) % METRIC_CHART_COLORS.length]
  const allPoints = useMemo(() => buildMetricSeries(series, factor), [series, factor])
  const visiblePoints = allPoints
  const current = goal.assessment?.factors.find((item) => item.factor_rule_id === factor?.id)
  const baseline = factor ? goalDecimalToNumber(factor.healthy_boundary) : null

  return (
    <div
      id="goal-analytics-overview"
      className="flex flex-col gap-6"
      aria-label="Analytics"
      role="tabpanel"
    >
      <div className="flex flex-wrap items-center gap-x-8 gap-y-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <div className="truncate text-xs text-muted-foreground">Current value</div>
          <div className="flex min-h-6 items-end truncate text-base font-medium text-foreground">
            <GoalMetricValue
              value={current?.observation.canonical_value}
              unit={factor?.unit ?? ''}
            />
          </div>
        </div>
        <div className="flex min-w-0 flex-col gap-0.5">
          <div className="truncate text-xs text-muted-foreground">Health</div>
          <div className="flex min-h-6 items-end">
            <LinearGoalHealthStatus health={current?.health} />
          </div>
        </div>
        <PeriodSelector
          value={period}
          onChange={onPeriodChange}
          onCustomRequest={onCustomRequest}
          startDate={startDate}
          endDate={endDate}
          timezone={timezone}
          className="ms-auto flex-nowrap"
          aria-label="Goal analytics period"
        />
      </div>
      <section
        className="flex min-w-0 flex-col gap-4 rounded-[16px] border border-border p-4"
        aria-busy={loading}
      >
        <div className="flex min-h-5 items-center justify-between gap-4">
          <h2 className="text-sm font-medium text-foreground">
            {factor ? `${factor.label} over time` : 'Metric over time'}
          </h2>
          {loading ? (
            <output className="inline-flex items-center gap-1.5 text-xs text-subtle">
              <span
                aria-hidden
                className="size-3 animate-spin rounded-full border border-border border-t-muted-foreground"
              />
              Updating
            </output>
          ) : null}
        </div>
        {factor && visiblePoints.some((point) => point.value != null) ? (
          <div
            className={`flex flex-col gap-4 transition-opacity duration-200 ${loading ? 'opacity-55' : 'opacity-100'}`}
          >
            <GoalMetricChart
              points={visiblePoints}
              baseline={baseline}
              unit={factor.unit}
              title={factor.label}
              color={chartColor}
              baselineLabel={
                baseline === null
                  ? undefined
                  : `Baseline ${formatMetric(factor.healthy_boundary, factor.unit)}`
              }
            />
            <div className="flex flex-wrap items-center justify-center gap-3 text-xs text-muted-foreground">
              <span className="flex items-center gap-1.5">
                <span className="size-2 rounded-full" style={{ backgroundColor: chartColor }} />
                {factor.label}
              </span>
            </div>
          </div>
        ) : (
          <div className="flex h-72 items-center justify-center text-sm text-subtle">
            No metric history in this period
          </div>
        )}
      </section>
      <div className="min-w-0 overflow-x-auto rounded-2xl border border-border/80 bg-background">
        <table className="w-full min-w-[480px] border-collapse text-start text-sm">
          <thead className="border-b border-border text-foreground">
            <tr>
              <th className="w-7/12 py-3 pe-4 ps-3 text-start font-medium" scope="col">
                <h2 className="text-sm font-medium">Metric</h2>
              </th>
              <th className="px-4 py-3 text-end font-medium" scope="col">
                Current
              </th>
              <th className="py-3 pe-3 ps-4 text-end font-medium" scope="col">
                Baseline
              </th>
            </tr>
          </thead>
          <tbody>
            {enabledFactors.map((item) => {
              const assessment = goal.assessment?.factors.find(
                (candidate) => candidate.factor_rule_id === item.id
              )
              const selected = item.id === factor?.id
              return (
                <tr
                  key={item.id}
                  aria-selected={selected}
                  className={`cursor-pointer border-b border-border transition-colors last:border-b-0 hover:bg-surface-soft/70 focus-within:bg-surface-soft ${selected ? 'bg-surface-soft' : ''}`}
                >
                  <td className="max-w-0 text-foreground">
                    <button
                      type="button"
                      aria-label={`Show ${item.label} analytics`}
                      aria-pressed={selected}
                      className={`block w-full truncate py-2 pe-4 ps-3 text-start outline-none ${selected ? 'font-medium' : ''}`}
                      onClick={() => setSelectedFactorId(item.id)}
                    >
                      {item.label}
                    </button>
                  </td>
                  <td className="text-end text-foreground tabular-nums">
                    <button
                      type="button"
                      aria-label={`Show ${item.label} analytics from current value`}
                      aria-pressed={selected}
                      className="block w-full px-4 py-2 text-end outline-none"
                      onClick={() => setSelectedFactorId(item.id)}
                    >
                      <GoalMetricValue
                        value={assessment?.observation.canonical_value}
                        unit={item.unit}
                      />
                    </button>
                  </td>
                  <td className="text-end text-foreground tabular-nums">
                    <button
                      type="button"
                      aria-label={`Show ${item.label} analytics from baseline`}
                      aria-pressed={selected}
                      className="block w-full py-2 pe-3 ps-4 text-end outline-none"
                      onClick={() => setSelectedFactorId(item.id)}
                    >
                      <GoalMetricValue value={item.healthy_boundary} unit={item.unit} />
                    </button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function GoalAnalyticsSkeleton() {
  return (
    <output className="flex flex-col gap-6" aria-label="Loading goal analytics">
      <div className="flex flex-wrap items-center gap-x-8 gap-y-3">
        {['Current value', 'Health'].map((label) => (
          <div key={label} className="flex min-w-0 flex-col gap-1.5">
            <div className="text-xs text-muted-foreground">{label}</div>
            <div className="h-5 w-14 animate-pulse rounded-md bg-muted" />
          </div>
        ))}
        <div className="ms-auto h-8 w-72 animate-pulse rounded-lg bg-muted" />
      </div>
      <section className="flex min-w-0 flex-col gap-4 rounded-[16px] border border-border bg-surface-soft p-4">
        <div className="flex flex-col gap-1.5">
          <h2 className="text-sm font-medium text-foreground">Performance over time</h2>
          <div className="h-4 w-16 animate-pulse rounded-md bg-muted" />
        </div>
        <div className="h-72 animate-pulse rounded-xl bg-muted" />
      </section>
      <section className="flex min-w-0 flex-col gap-4 rounded-[16px] border border-border bg-surface-soft p-4">
        <div className="overflow-hidden">
          <div className="grid grid-cols-[minmax(0,1fr)_120px_120px] border-b border-border py-3 text-sm font-medium text-foreground">
            <span>History</span>
            <span className="text-end">Value</span>
            <span className="text-end">Health</span>
          </div>
          {[0, 1, 2, 3].map((row) => (
            <div
              key={row}
              className="grid grid-cols-[minmax(0,1fr)_120px_120px] border-b border-border py-3 last:border-b-0"
            >
              <span className="h-4 w-28 animate-pulse rounded-md bg-muted" />
              <span className="ms-auto h-4 w-12 animate-pulse rounded-md bg-muted" />
              <span className="ms-auto h-4 w-12 animate-pulse rounded-md bg-muted" />
            </div>
          ))}
        </div>
      </section>
    </output>
  )
}

function GoalInlineIdentity({ goal }: { goal: Goal }) {
  const revise = useReviseGoalDefinition(goal.id)
  const [title, setTitle] = useState(goal.definition.title)
  const [purpose, setPurpose] = useState(goal.definition.purpose ?? '')
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setTitle(goal.definition.title)
    setPurpose(goal.definition.purpose ?? '')
  }, [goal.definition.purpose, goal.definition.title])

  const save = async () => {
    const nextTitle = title.trim()
    const nextPurpose = purpose.trim()
    if (!nextTitle) {
      setTitle(goal.definition.title)
      setError('Goal name is required')
      return
    }
    if (nextTitle === goal.definition.title && nextPurpose === (goal.definition.purpose ?? '')) {
      return
    }

    setError(null)
    try {
      await revise.mutateAsync({
        idempotency_key: createGoalCommandIdempotencyKey('identity', goal.id),
        expected_state: goalExpectedState(goal),
        definition: {
          title: nextTitle,
          purpose: nextPurpose || null,
          priority: goal.definition.priority,
          effective_from: goal.definition.effective_from,
          factors: goal.definition.factors,
          funding_plan: goal.definition.funding_plan ?? null,
        },
      })
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to save Goal details')
    }
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (event.nativeEvent.isComposing) return
    if (event.shiftKey && event.key === 'Enter' && event.currentTarget instanceof HTMLTextAreaElement) return
    if (event.key === 'Enter') {
      event.preventDefault()
      event.currentTarget.blur()
    }
    if (event.key === 'Escape') {
      setTitle(goal.definition.title)
      setPurpose(goal.definition.purpose ?? '')
      event.currentTarget.blur()
    }
  }

  return (
    <GoalIdentityFields
      title={title}
      purpose={purpose}
      disabled={revise.isPending}
      error={error}
      onTitleChange={setTitle}
      onPurposeChange={setPurpose}
      onBlur={() => void save()}
      onKeyDown={handleKeyDown}
    />
  )
}

export function GoalCreatePage() {
  const navigate = useNavigate()
  const createGoal = useCreateGoal()
  const previewFunding = usePreviewGoalFundingBinding()
  const bindFunding = useBindGoalFunding()
  const {
    currency: reportingCurrency,
    isLoading: reportingCurrencyLoading,
    isError: reportingCurrencyError,
  } = useReportingCurrency()
  const createCommandKey = useRef(createGoalCommandIdempotencyKey('create'))
  const bindingCommandKey = useRef(createGoalCommandIdempotencyKey('bind'))
  const [createdGoal, setCreatedGoal] = useState<Goal | null>(null)

  const submitGoal = async (submission: GoalCreateSubmission) => {
    let goal = createdGoal
    try {
      if (!goal) {
        goal = (
          await createGoal.mutateAsync({
            idempotency_key: createCommandKey.current,
            definition: submission.definition,
          })
        ).goal
        setCreatedGoal(goal)
      }
      if (submission.funding) {
        const actionability = await previewFunding.mutateAsync({
          goal_id: goal.id,
          request:
            submission.funding.mode === 'existing'
              ? {
                  action: 'bind',
                  funding_mode: 'existing',
                  existing_account_id: submission.funding.accountId as string,
                  include_account_balance: submission.funding.includeAccountBalance,
                }
              : {
                  action: 'bind',
                  funding_mode: 'virtual',
                  include_account_balance: false,
                },
        })
        if (!actionability.can_execute) {
          throw new Error(actionability.blockers[0] ?? 'This funding account cannot be bound')
        }
        if (!actionability.funding_mode) {
          throw new Error('Funding account type is unavailable')
        }
        if (actionability.funding_mode === 'existing' && !actionability.selected_account_id) {
          throw new Error('Choose an existing funding account')
        }
        await bindFunding.mutateAsync({
          goal_id: goal.id,
          binding:
            actionability.funding_mode === 'existing'
              ? {
                  idempotency_key: bindingCommandKey.current,
                  expected_state: actionability.expected_state,
                  funding_mode: 'existing',
                  existing_account_id: actionability.selected_account_id as string,
                  include_account_balance: submission.funding.includeAccountBalance,
                }
              : {
                  idempotency_key: bindingCommandKey.current,
                  expected_state: actionability.expected_state,
                  funding_mode: 'virtual',
                  include_account_balance: false,
                },
        })
      }
      toast.success('Goal created', { icon: toastIcons.add })
      navigate(`/goals/${encodeURIComponent(goal.id)}`)
    } catch (error) {
      toast.error(goal ? 'Could not bind funding' : 'Could not create goal', {
        description: error instanceof Error ? error.message : 'Try again in a moment.',
      })
    }
  }

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-background font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Goals', to: '/goals', icon: Target02Icon }, { label: 'New goal' }]}
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container flex min-h-full w-full flex-col overflow-x-hidden p-4 select-none [&_input]:select-text"
          aria-label="New goal"
        >
          <h1 className="sr-only">New goal</h1>
          <div className="mx-auto w-full max-w-[760px] py-6 md:py-8">
            {reportingCurrencyLoading ? (
              <p className="px-1 text-[13px] text-muted-foreground">Loading goal setup…</p>
            ) : reportingCurrencyError || !reportingCurrency ? (
              <div className="px-1">
                <p className="text-[13px] text-red-ink">Reporting currency is unavailable.</p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="mt-4"
                  onClick={() => navigate('/goals')}
                >
                  Back to goals
                </Button>
              </div>
            ) : (
              <GoalDefinitionPanel
                mode="create"
                reportingCurrency={reportingCurrency}
                saving={createGoal.isPending || previewFunding.isPending || bindFunding.isPending}
                locked={createdGoal !== null}
                onCancel={() =>
                  navigate(createdGoal ? `/goals/${encodeURIComponent(createdGoal.id)}` : '/goals')
                }
                onSubmit={submitGoal}
              />
            )}
          </div>
        </main>
      </div>
    </div>
  )
}

export function GoalDetailPage() {
  const { goalId = '' } = useParams()
  const timezone = useProfileTimezone()
  const [period, setPeriod] = useState<Period>('3m')
  const [customStartDate, setCustomStartDate] = useState('')
  const [customEndDate, setCustomEndDate] = useState('')
  const [customPickerOpen, setCustomPickerOpen] = useState(false)
  const periodDates = useMemo(() => getPeriodDates(period, timezone), [period, timezone])
  const startDate = period === 'custom' ? customStartDate : periodDates?.start
  const endDate = period === 'custom' ? customEndDate : periodDates?.end
  const goalQuery = useGoal(goalId || null)
  const seriesQuery = useGoalMetricSeries(goalId || null, { startDate, endDate })
  const lifecycleTransition = useTransitionGoalLifecycle()
  const [tab, setTab] = useState<'settings' | 'analytics'>('analytics')
  const [lifecycleError, setLifecycleError] = useState<string | null>(null)
  const goal = goalQuery.data

  const toggleLifecycle = async () => {
    if (!goal || goal.lifecycle_state === 'archived') return
    const toState = goal.lifecycle_state === 'active' ? 'paused' : 'active'
    setLifecycleError(null)
    try {
      await lifecycleTransition.mutateAsync({
        goal_id: goal.id,
        idempotency_key: createGoalCommandIdempotencyKey('lifecycle', goal.id),
        expected_state: goalExpectedState(goal),
        to_state: toState,
        reason: toState === 'active' ? 'Resumed from Goal details' : 'Paused from Goal details',
      })
      toast.success(toState === 'paused' ? 'Goal paused' : 'Goal resumed', {
        icon: toState === 'paused' ? toastIcons.pause : toastIcons.resume,
      })
    } catch (cause) {
      setLifecycleError(cause instanceof Error ? cause.message : 'Unable to update Goal lifecycle')
    }
  }

  return (
    <div className="vestry-compact-typography flex min-h-0 w-full flex-1 flex-col bg-background font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[
          { label: 'Goals', to: '/goals' },
          { label: goal?.definition.title ?? 'Goal' },
        ]}
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <main
          className="mx-auto flex w-full max-w-3xl flex-col gap-6 pb-8"
          aria-label="Goal detail"
        >
          {goalQuery.isLoading ? (
            <div className="h-96 animate-pulse rounded-xl bg-muted" aria-label="Loading goal" />
          ) : goalQuery.error || !goal ? (
            <GoalPageError retry={() => goalQuery.refetch()} />
          ) : (
            <>
              <div className="min-w-0 pt-4">
                <GoalInlineIdentity goal={goal} />
              </div>
              <div>
                <div className="flex min-w-0 items-center gap-3">
                  <div
                    role="tablist"
                    aria-label="Goal details"
                    className="flex min-w-0 items-center gap-0.5"
                  >
                    {(['settings', 'analytics'] as const).map((key) => (
                      <div key={key} className="relative flex shrink-0 items-center">
                        <button
                          type="button"
                          role="tab"
                          aria-selected={tab === key}
                          aria-pressed={tab === key}
                          onClick={() => setTab(key)}
                          className={`vestry-type-small flex min-w-0 cursor-pointer items-center gap-1.5 rounded-md px-2 py-1 ${tab === key ? 'bg-muted text-foreground' : 'text-muted-foreground hover:bg-muted'}`}
                        >
                          {key === 'settings' ? 'Settings' : 'Analytics'}
                        </button>
                      </div>
                    ))}
                  </div>
                  {goal.lifecycle_state !== 'archived' ? (
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-xs"
                      className="ms-auto size-8 rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] text-muted-foreground"
                      aria-label={goal.lifecycle_state === 'active' ? 'Pause goal' : 'Resume goal'}
                      title={goal.lifecycle_state === 'active' ? 'Pause goal' : 'Resume goal'}
                      disabled={lifecycleTransition.isPending}
                      onClick={() => void toggleLifecycle()}
                    >
                      <HugeiconsIcon
                        icon={goal.lifecycle_state === 'active' ? PauseIcon : PlayIcon}
                        size={15}
                        strokeWidth={1.7}
                        aria-hidden
                      />
                    </Button>
                  ) : null}
                </div>
                {lifecycleError ? (
                  <p className="mt-2 text-xs text-red-ink" role="alert">
                    {lifecycleError}
                  </p>
                ) : null}
              </div>
              <GoalFundingPanel goal={goal} />
              {tab === 'settings' ? (
                <GoalDefinitionPanel goal={goal} />
              ) : seriesQuery.isLoading && !seriesQuery.data ? (
                <GoalAnalyticsSkeleton />
              ) : (
                <GoalAnalyticsPanel
                  goal={goal}
                  series={seriesQuery.data}
                  period={period}
                  startDate={startDate}
                  endDate={endDate}
                  timezone={timezone}
                  loading={seriesQuery.isFetching}
                  onPeriodChange={setPeriod}
                  onCustomRequest={() => setCustomPickerOpen(true)}
                />
              )}
            </>
          )}
        </main>
      </div>
      <TransactionDateRangeDialog
        open={customPickerOpen}
        onOpenChange={setCustomPickerOpen}
        startDate={customStartDate || startDate || ''}
        endDate={customEndDate || endDate || ''}
        onApply={(nextStart, nextEnd) => {
          setCustomStartDate(nextStart)
          setCustomEndDate(nextEnd)
          setPeriod('custom')
          setCustomPickerOpen(false)
        }}
      />
    </div>
  )
}
