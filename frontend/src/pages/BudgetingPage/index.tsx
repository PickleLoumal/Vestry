import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { BudgetScopeTable, type BudgetScopeTableRow } from '@/components/budgeting/BudgetScopeTable'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Field, FieldContent, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Skeleton } from '@/components/ui/skeleton'
import { cn, formatCurrency } from '@/lib/utils'
import {
  type BudgetPlanCategoryItem,
  type BudgetPlanPace,
  type BudgetPlanResponse,
  type BudgetPlanSaveScope,
  type BudgetPlanTagItem,
  getBudgetPlanQueryKey,
  useBudgetPlan,
  useSaveBudgetPlan,
} from '@/shared/api/budgetPlan'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'

const DEFAULT_CURRENCY = 'HKD'
const BUDGET_NUMERIC_PATTERN = /^-?(?:(?:\d{1,3}(?:,\d{3})+)|\d+)(?:\.\d+)?$|^-?\.\d+$/
const PACE_TICK_FALLBACK_COUNT = 240
const PACE_TICK_EMPTY_FILL = 'rgba(228, 228, 231, 0.7)'
const PACE_TICK_MARKER_FILL = '#f2b705'
const PACE_TICK_CRITICAL_FILL = '#dc2626'
const PACE_TICK_WIDTH = 2
const PACE_TICK_GAP = 2
const PACE_TICK_HEIGHT = 12

type CategoryDrafts = Record<string, string>
type TagDrafts = Record<string, string>

function padNumber(value: number): string {
  return String(value).padStart(2, '0')
}

function formatMonthValue(date: Date): string {
  return `${date.getFullYear()}-${padNumber(date.getMonth() + 1)}`
}

function monthValueToDate(monthValue: string): Date {
  const [yearString, monthString] = monthValue.split('-')
  const year = Number.parseInt(yearString, 10)
  const month = Number.parseInt(monthString, 10)
  if (!Number.isFinite(year) || !Number.isFinite(month)) return new Date()
  return new Date(year, month - 1, 1)
}

function formatMonthLabel(monthValue: string): string {
  return new Intl.DateTimeFormat('en-US', {
    month: 'long',
    year: 'numeric',
  }).format(monthValueToDate(monthValue))
}

function formatShortDate(dateValue: string): string {
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
  }).format(new Date(`${dateValue}T00:00:00`))
}

function clampPercent(value: number): number {
  if (!Number.isFinite(value)) return 0
  return Math.min(100, Math.max(0, value))
}

function formatWholePercent(value: number): string {
  if (!Number.isFinite(value)) return '0%'
  return `${Math.round(Math.abs(value))}%`
}

function parseBudgetDraft(value: string): number | null {
  const trimmedValue = value.trim()
  if (!trimmedValue) return null
  if (!BUDGET_NUMERIC_PATTERN.test(trimmedValue)) return null
  const parsed = Number.parseFloat(trimmedValue.replaceAll(',', ''))
  return Number.isFinite(parsed) ? parsed : null
}

function formatDraftValue(amount: number | null | undefined): string {
  if (amount == null || Number.isNaN(amount)) return ''
  return Number.isInteger(amount) ? String(amount) : amount.toFixed(2)
}

function roundToTwo(value: number): number {
  return Math.round(value * 100) / 100
}

function getErrorMessage(error: unknown): string {
  if (error instanceof Error && error.message.trim()) return error.message
  return 'Request failed, please try again.'
}

function buildStatus(
  budget: number,
  remaining: number
): Pick<BudgetScopeTableRow, 'statusLabel' | 'statusVariant' | 'statusClassName'> {
  if (budget <= 0 && remaining < 0) {
    return {
      statusLabel: 'Over allocation',
      statusVariant: 'destructive',
      statusClassName: 'text-red-700',
    }
  }
  if (budget <= 0) {
    return {
      statusLabel: 'Unallocated',
      statusVariant: 'outline',
      statusClassName: 'text-zinc-600',
    }
  }
  if (remaining < 0) {
    return {
      statusLabel: 'Over allocation',
      statusVariant: 'destructive',
      statusClassName: 'text-red-700',
    }
  }
  return {
    statusLabel: 'Within allocation',
    statusVariant: 'secondary',
    statusClassName: 'text-emerald-700',
  }
}

function getPlanSourceLabel(sourceType: string, effectiveMonth: string | null): string {
  if (sourceType === 'override') return 'This month override'
  if (sourceType === 'template' && effectiveMonth) {
    return `Template from ${formatMonthLabel(effectiveMonth)}`
  }
  return 'No saved plan'
}

function getPaceStatusLabel(pace: BudgetPlanPace): string {
  if (pace.status === 'reserve') return `${formatWholePercent(pace.delta_pct)} in reserve`
  if (pace.status === 'deficit') return `${formatWholePercent(pace.delta_pct)} over pace`
  if (pace.status === 'past') return 'Period complete'
  if (pace.status === 'future') return 'Planned month'
  if (pace.status === 'no_budget') return 'No budget set'
  return 'On pace'
}

function getPaceResetLabel(plan: BudgetPlanResponse): string | null {
  const pace = plan.pace
  if (pace.status === 'past' || pace.status === 'future' || pace.status === 'no_budget') {
    return null
  }
  return `Resets in ${plan.remaining_day_count}d`
}

function getPaceOutcomeLabel(pace: BudgetPlanPace): string | null {
  if (pace.status === 'past' || pace.status === 'future' || pace.status === 'no_budget') {
    return null
  }
  if (pace.eta_status === 'runs_out_before_month_end' && pace.eta_date) {
    return `Runs out ${formatShortDate(pace.eta_date)}`
  }
  if (pace.eta_status === 'already_over_budget') return 'Already over budget'
  if (pace.eta_status === 'available_after_first_elapsed_day') {
    return 'ETA pending'
  }
  return 'Lasts until reset'
}

function getPaceRunOutRiskPct(pace: BudgetPlanPace): number {
  if (pace.historical_risk_pct != null) return pace.historical_risk_pct
  if (
    pace.eta_status === 'runs_out_before_month_end' ||
    pace.eta_status === 'already_over_budget'
  ) {
    return 100
  }
  return 0
}

function paceTickFillColor(filledIndex: number, filledCount: number): string {
  if (filledCount <= 0) return PACE_TICK_EMPTY_FILL
  const t = filledIndex / Math.max(filledCount - 1, 1)
  if (t < 0.35) return '#5a9a88'
  if (t < 0.7) return '#6dad95'
  return '#77bba6'
}

function BudgetPaceTickStrip({
  ratio,
  paceMarkerRatio,
  criticalRisk = false,
}: {
  ratio: number
  paceMarkerRatio?: number
  criticalRisk?: boolean
}) {
  const stripRef = useRef<HTMLDivElement | null>(null)
  const [tickCount, setTickCount] = useState(PACE_TICK_FALLBACK_COUNT)
  const tickIndices = useMemo(() => Array.from({ length: tickCount }, (_, tick) => tick), [tickCount])
  const r = Number.isFinite(ratio) ? Math.min(1, Math.max(0, ratio)) : 0
  const marker =
    paceMarkerRatio != null && Number.isFinite(paceMarkerRatio)
      ? Math.min(1, Math.max(0, paceMarkerRatio))
      : null
  const filled = Math.round(r * tickCount)
  const markerIdx =
    marker == null
      ? null
      : Math.min(tickCount - 1, Math.max(0, Math.round(marker * tickCount) - 1))
  const paceMarkerLabel =
    marker == null ? '' : `, pace marker at ${(marker * 100).toFixed(0)} percent`

  useEffect(() => {
    const strip = stripRef.current
    if (!strip) return

    const updateTickCount = () => {
      const width = strip.clientWidth
      const nextTickCount = Math.max(
        1,
        Math.floor((width + PACE_TICK_GAP) / (PACE_TICK_WIDTH + PACE_TICK_GAP))
      )
      setTickCount((current) => (current === nextTickCount ? current : nextTickCount))
    }

    updateTickCount()

    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', updateTickCount)
      return () => window.removeEventListener('resize', updateTickCount)
    }

    const observer = new ResizeObserver(updateTickCount)
    observer.observe(strip)
    return () => observer.disconnect()
  }, [])

  return (
    <div
      className="flex w-full items-center py-0"
      role="img"
      aria-label={`About ${(r * 100).toFixed(0)} percent; ${filled} filled segments${paceMarkerLabel}`}
    >
      <div
        ref={stripRef}
        className="flex w-full items-end overflow-hidden"
        style={{ gap: PACE_TICK_GAP }}
        aria-hidden="true"
      >
        {tickIndices.map((tick) => {
          const isPaceMarker = markerIdx === tick
          const isCriticalOverPace =
            criticalRisk && markerIdx != null && tick > markerIdx && tick < filled
          return (
            <span
              key={`budget-pace-tick-${tick}`}
              className="block shrink-0 rounded-full"
              style={{
                height: PACE_TICK_HEIGHT,
                width: PACE_TICK_WIDTH,
                backgroundColor: isPaceMarker
                  ? PACE_TICK_MARKER_FILL
                  : isCriticalOverPace
                    ? PACE_TICK_CRITICAL_FILL
                  : tick < filled
                    ? paceTickFillColor(tick, filled)
                    : PACE_TICK_EMPTY_FILL,
              }}
            />
          )
        })}
      </div>
    </div>
  )
}

function BudgetPlanSkeleton() {
  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }).map((_, index) => (
          <Card key={`budget-plan-skeleton-${index}`} className="border-zinc-200/70 shadow-none">
            <CardHeader className="gap-3">
              <Skeleton className="h-4 w-20" />
              <Skeleton className="h-4 w-16" />
            </CardHeader>
            <CardContent>
              <Skeleton className="h-9 w-28" />
            </CardContent>
          </Card>
        ))}
      </div>
      <Skeleton className="h-72 w-full rounded-lg" />
    </div>
  )
}

function MetricCard({
  title,
  value,
  footer,
  tone = 'default',
}: {
  title: string
  value: string
  footer: string
  tone?: 'default' | 'good' | 'bad'
}) {
  return (
    <Card className="border-zinc-200/70 shadow-none">
      <CardHeader className="gap-2 pb-3">
        <CardTitle className="text-sm font-medium tracking-tight text-zinc-700">{title}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        <div
          className={cn(
            'text-2xl font-light tracking-tight tabular-nums',
            tone === 'good' && 'text-emerald-700',
            tone === 'bad' && 'text-red-600',
            tone === 'default' && 'text-zinc-900'
          )}
        >
          {value}
        </div>
        <p className="text-xs text-zinc-500">{footer}</p>
      </CardContent>
    </Card>
  )
}

function MonthlyPaceCard({ plan }: { plan: BudgetPlanResponse }) {
  const pace = plan.pace
  const actualPct = clampPercent(pace.actual_pct)
  const expectedPct = clampPercent(pace.expected_pct)
  const statusLabel = getPaceStatusLabel(pace)
  const resetLabel = getPaceResetLabel(plan)
  const outcomeLabel = getPaceOutcomeLabel(pace)
  const criticalRisk = pace.historical_risk_band === 'critical'
  const runOutRiskPct = getPaceRunOutRiskPct(pace)
  const riskLabel = `≈ ${formatWholePercent(runOutRiskPct)} run-out risk`
  const outcomeWithRisk = [outcomeLabel, riskLabel].filter(Boolean).join(' · ')

  return (
    <Card className="relative rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]">
      <div className="flex flex-col">
        <div className="flex h-[29px] items-center justify-between gap-3 px-1 pb-0 pt-0">
          <span className="min-w-0 truncate text-xs font-normal text-muted-foreground">
            Monthly pace
          </span>
        </div>
        <Card className="relative overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.025),0_5px_14px_rgba(0,0,0,0.03)] ring-1 ring-black/[0.02]">
          <CardContent className="flex flex-col gap-5 p-4">
            <BudgetPaceTickStrip
              ratio={actualPct / 100}
              paceMarkerRatio={expectedPct / 100}
              criticalRisk={criticalRisk}
            />

            <div className="grid gap-x-6 gap-y-2 sm:grid-cols-[minmax(0,1fr)_auto]">
              <p className="text-sm font-medium leading-tight tabular-nums text-zinc-900">
                {formatWholePercent(pace.actual_pct)} used
              </p>
              {resetLabel ? (
                <p className="text-sm font-normal leading-tight tabular-nums text-zinc-500 sm:text-right">
                  {resetLabel}
                </p>
              ) : null}
              <p className="text-sm font-normal leading-tight tabular-nums text-zinc-500">
                {statusLabel}
              </p>
              {outcomeWithRisk ? (
                <p className="text-sm font-normal leading-tight tabular-nums text-zinc-500 sm:text-right">
                  {outcomeWithRisk}
                </p>
              ) : null}
            </div>
          </CardContent>
        </Card>
      </div>
    </Card>
  )
}

export function BudgetingPage() {
  const queryClient = useQueryClient()
  const [selectedMonth, setSelectedMonth] = useState(() => formatMonthValue(new Date()))
  const planQuery = useBudgetPlan(selectedMonth)
  const savePlan = useSaveBudgetPlan()
  const plan = planQuery.data ?? null
  const currency = plan?.currency ?? DEFAULT_CURRENCY

  const [totalDraft, setTotalDraft] = useState('')
  const [categoryDrafts, setCategoryDrafts] = useState<CategoryDrafts>({})
  const [tagDrafts, setTagDrafts] = useState<TagDrafts>({})
  const [saveDialogOpen, setSaveDialogOpen] = useState(false)

  const categoryKey = useMemo(
    () =>
      (plan?.categories ?? [])
        .map((category) => `${category.category_id}:${category.allocated_amount}`)
        .join('\x00'),
    [plan?.categories]
  )
  const tagKey = useMemo(
    () => (plan?.tags ?? []).map((tag) => `${tag.tag}:${tag.allocated_amount}`).join('\x00'),
    [plan?.tags]
  )

  useEffect(() => {
    if (!plan) return
    setTotalDraft(formatDraftValue(plan.total_amount))
    const nextCategories: CategoryDrafts = {}
    for (const category of plan.categories) {
      nextCategories[category.category_id] = formatDraftValue(category.allocated_amount)
    }
    setCategoryDrafts(nextCategories)
    const nextTags: TagDrafts = {}
    for (const tag of plan.tags ?? []) {
      nextTags[tag.tag] = formatDraftValue(tag.allocated_amount)
    }
    setTagDrafts(nextTags)
  }, [plan?.total_amount, categoryKey, tagKey, plan])

  const totalAmount = parseBudgetDraft(totalDraft) ?? 0
  const categoryRows = useMemo<BudgetScopeTableRow[]>(() => {
    return (plan?.categories ?? []).map((category: BudgetPlanCategoryItem) => {
      const allocated = parseBudgetDraft(categoryDrafts[category.category_id] ?? '') ?? 0
      const remaining = roundToTwo(allocated - category.spent)
      const utilizationPct = allocated > 0 ? roundToTwo((category.spent / allocated) * 100) : 0
      return {
        key: `category-${category.category_id}`,
        label: category.category_name,
        budget: allocated,
        budgetInput: categoryDrafts[category.category_id] ?? '',
        spent: category.spent,
        remaining,
        utilizationPct,
        currency,
        editable: true,
        inputLabel: `Monthly allocation for ${category.category_name}`,
        onBudgetInputChange: (value: string) =>
          setCategoryDrafts((current) => ({
            ...current,
            [category.category_id]: value,
          })),
        ...buildStatus(allocated, remaining),
      }
    })
  }, [categoryDrafts, currency, plan?.categories])

  const tagRows = useMemo<BudgetScopeTableRow[]>(() => {
    return (plan?.tags ?? []).map((tag: BudgetPlanTagItem) => {
      const allocated = parseBudgetDraft(tagDrafts[tag.tag] ?? '') ?? 0
      const remaining = roundToTwo(allocated - tag.spent)
      const utilizationPct = allocated > 0 ? roundToTwo((tag.spent / allocated) * 100) : 0
      return {
        key: `tag-${tag.tag}`,
        label: tag.tag,
        budget: allocated,
        budgetInput: tagDrafts[tag.tag] ?? '',
        spent: tag.spent,
        remaining,
        utilizationPct,
        currency,
        editable: true,
        inputLabel: `Monthly allocation for ${tag.tag}`,
        onBudgetInputChange: (value: string) =>
          setTagDrafts((current) => ({
            ...current,
            [tag.tag]: value,
          })),
        ...buildStatus(allocated, remaining),
      }
    })
  }, [currency, plan?.tags, tagDrafts])

  const allocatedAmount = roundToTwo(categoryRows.reduce((total, row) => total + row.budget, 0))
  const tagAllocatedAmount = roundToTwo(tagRows.reduce((total, row) => total + row.budget, 0))
  const spent = plan?.spent ?? 0
  const tagUnallocatedAmount =
    plan?.unallocated_amount ?? roundToTwo(totalAmount - tagAllocatedAmount)
  const remaining = plan?.remaining ?? roundToTwo(totalAmount - spent)
  const utilizationPct =
    plan?.utilization_pct ?? (totalAmount > 0 ? roundToTwo((spent / totalAmount) * 100) : 0)
  const allocationExceeded = allocatedAmount > totalAmount || tagAllocatedAmount > totalAmount

  function validateDrafts(): boolean {
    const total = parseBudgetDraft(totalDraft)
    if (total == null || total < 0 || Object.is(total, -0)) {
      toast.error('Enter a valid non-negative global monthly budget.')
      return false
    }
    for (const category of plan?.categories ?? []) {
      const value = categoryDrafts[category.category_id] ?? ''
      const amount = parseBudgetDraft(value)
      if (value.trim() && (amount == null || amount < 0 || Object.is(amount, -0))) {
        toast.error(`Enter a valid non-negative allocation for ${category.category_name}.`)
        return false
      }
    }
    for (const tag of plan?.tags ?? []) {
      const value = tagDrafts[tag.tag] ?? ''
      const amount = parseBudgetDraft(value)
      if (value.trim() && (amount == null || amount < 0 || Object.is(amount, -0))) {
        toast.error(`Enter a valid non-negative allocation for ${tag.tag}.`)
        return false
      }
    }
    if (allocatedAmount > total) {
      toast.error('Category allocations cannot exceed the global monthly budget.')
      return false
    }
    if (tagAllocatedAmount > total) {
      toast.error('Tag allocations cannot exceed the global monthly budget.')
      return false
    }
    return true
  }

  function requestSave() {
    if (!plan) return
    if (!validateDrafts()) return
    setSaveDialogOpen(true)
  }

  async function commitSave(scope: BudgetPlanSaveScope) {
    if (!plan) return
    try {
      await savePlan.mutateAsync({
        scope,
        month: selectedMonth,
        total_amount: totalAmount,
        currency,
        allocations: plan.categories.map((category) => ({
          category_id: category.category_id,
          amount: parseBudgetDraft(categoryDrafts[category.category_id] ?? '') ?? 0,
        })),
        tag_allocations: (plan.tags ?? []).map((tag) => ({
          tag: tag.tag,
          amount: parseBudgetDraft(tagDrafts[tag.tag] ?? '') ?? 0,
        })),
      })
      await queryClient.invalidateQueries({ queryKey: getBudgetPlanQueryKey(selectedMonth) })
      await queryClient.invalidateQueries({ queryKey: ['/budgets/plan'] })
      setSaveDialogOpen(false)
      toast.success(scope === 'this_month' ? 'Monthly budget saved.' : 'Budget template saved.')
    } catch (error) {
      toast.error(getErrorMessage(error))
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Budgeting' }]} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-6xl flex-col gap-8 p-6 lg:p-8">
          <header className="flex flex-col gap-3">
            <h1 className="text-2xl font-medium tracking-tight text-zinc-950">Budgeting</h1>
            <p className="max-w-3xl text-sm leading-6 text-zinc-500">
              Set one global monthly budget, then allocate it by root expense category and required
              business tag. Both allocation views share the same global cap.
            </p>
          </header>

          <section className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_18rem]">
            <Field>
              <FieldLabel htmlFor="budget-month">Budget month</FieldLabel>
              <FieldContent>
                <Input
                  id="budget-month"
                  type="month"
                  value={selectedMonth}
                  onChange={(event) => setSelectedMonth(event.target.value)}
                  className="max-w-[14rem]"
                />
                <FieldDescription>
                  {plan
                    ? getPlanSourceLabel(plan.source_type, plan.effective_month)
                    : 'Loading budget plan'}
                </FieldDescription>
              </FieldContent>
            </Field>
            <Field>
              <FieldLabel htmlFor="global-budget">Global monthly budget</FieldLabel>
              <FieldContent>
                <Input
                  id="global-budget"
                  inputMode="decimal"
                  value={totalDraft}
                  onChange={(event) => setTotalDraft(event.target.value)}
                  placeholder="0.00"
                  className="text-right tabular-nums"
                  aria-label="Global monthly budget"
                />
              </FieldContent>
            </Field>
          </section>

          {planQuery.isLoading ? (
            <BudgetPlanSkeleton />
          ) : planQuery.isError ? (
            <Alert variant="destructive">
              <AlertTitle>Budget plan unavailable</AlertTitle>
              <AlertDescription>{getErrorMessage(planQuery.error)}</AlertDescription>
            </Alert>
          ) : plan ? (
            <>
              {allocationExceeded ? (
                <Alert variant="destructive">
                  <AlertTitle>Allocations exceed the global budget</AlertTitle>
                  <AlertDescription>
                    Reduce category or tag allocations, or raise the global monthly budget before
                    saving.
                  </AlertDescription>
                </Alert>
              ) : null}

              <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
                <MetricCard
                  title="Global budget"
                  value={formatCurrency(totalAmount, currency)}
                  footer={
                    plan
                      ? `${formatCurrency(plan.daily_budget_amount, currency, {
                          minimumFractionDigits: 2,
                          maximumFractionDigits: 2,
                        })} / day · ${plan.remaining_day_count} days left`
                      : formatMonthLabel(selectedMonth)
                  }
                />
                <MetricCard
                  title="Allocated"
                  value={formatCurrency(allocatedAmount, currency)}
                  footer={`Categories: ${totalAmount > 0 ? ((allocatedAmount / totalAmount) * 100).toFixed(1) : '0.0'}%`}
                />
                <MetricCard
                  title="Tag allocated"
                  value={formatCurrency(tagAllocatedAmount, currency)}
                  footer={`Tags: ${totalAmount > 0 ? ((tagAllocatedAmount / totalAmount) * 100).toFixed(1) : '0.0'}%`}
                  tone={tagUnallocatedAmount < 0 ? 'bad' : 'default'}
                />
                <MetricCard
                  title="Spent"
                  value={formatCurrency(spent, currency)}
                  footer={`${utilizationPct.toFixed(1)}% of global budget used`}
                  tone={remaining < 0 ? 'bad' : 'default'}
                />
              </section>

              <MonthlyPaceCard plan={plan} />

              <section className="flex flex-col gap-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="text-lg font-medium tracking-tight text-zinc-900">
                      Category allocations
                    </h2>
                    <p className="text-sm text-zinc-500">
                      Allocate the global budget across root expense categories. Child category
                      spending rolls up automatically.
                    </p>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    onClick={requestSave}
                    disabled={savePlan.isPending || !plan}
                  >
                    Save budget
                  </Button>
                </div>

                <Card className="border-zinc-200/70 shadow-none">
                  <CardHeader className="gap-2">
                    <CardTitle className="text-xl font-medium tracking-tight text-zinc-900">
                      Root category plan
                    </CardTitle>
                    <CardDescription>
                      Categories with no allocation still show spending, so unplanned spend is
                      visible instead of hidden.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="pt-0">
                    {categoryRows.length > 0 ? (
                      <BudgetScopeTable rows={categoryRows} />
                    ) : (
                      <div className="py-8 text-center text-sm text-zinc-500">
                        No budgetable root expense categories found.
                      </div>
                    )}
                  </CardContent>
                </Card>
              </section>

              <section className="flex flex-col gap-4">
                <div>
                  <h2 className="text-lg font-medium tracking-tight text-zinc-900">
                    Business tag allocations
                  </h2>
                  <p className="text-sm text-zinc-500">
                    Required proposal tags use the same global monthly budget cap. This is an
                    allocation view, not a separate tag budget.
                  </p>
                </div>

                <Card className="border-zinc-200/70 shadow-none">
                  <CardHeader className="gap-2">
                    <CardTitle className="text-xl font-medium tracking-tight text-zinc-900">
                      Required tag plan
                    </CardTitle>
                    <CardDescription>
                      Tag allocations can help compare fixed, daily, unexpected, and custom tagged
                      spend without creating a second budget total.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="pt-0">
                    {tagRows.length > 0 ? (
                      <BudgetScopeTable rows={tagRows} />
                    ) : (
                      <div className="py-8 text-center text-sm text-zinc-500">
                        No business tags found for this plan.
                      </div>
                    )}
                  </CardContent>
                </Card>
              </section>

              <Dialog open={saveDialogOpen} onOpenChange={setSaveDialogOpen}>
                <DialogContent>
                  <DialogHeader>
                    <DialogTitle>Save budget changes</DialogTitle>
                    <DialogDescription>
                      Save this as a one-month exception or make it the default template from{' '}
                      {formatMonthLabel(selectedMonth)} onward.
                    </DialogDescription>
                  </DialogHeader>
                  <DialogFooter className="gap-2 sm:space-x-0">
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => setSaveDialogOpen(false)}
                      disabled={savePlan.isPending}
                    >
                      Cancel
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => {
                        void commitSave('this_month')
                      }}
                      disabled={savePlan.isPending}
                    >
                      Only this month
                    </Button>
                    <Button
                      type="button"
                      onClick={() => {
                        void commitSave('from_month')
                      }}
                      disabled={savePlan.isPending}
                    >
                      From this month onward
                    </Button>
                  </DialogFooter>
                </DialogContent>
              </Dialog>
            </>
          ) : null}
        </div>
      </div>
    </div>
  )
}
