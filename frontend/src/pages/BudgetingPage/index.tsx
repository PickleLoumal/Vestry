import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { BudgetScopeTable, type BudgetScopeTableRow } from '@/components/budgeting/BudgetScopeTable'
import { MonthlyPaceCard } from '@/components/budgeting/MonthlyPaceCard'
import { Button } from '@/components/ui/Button'
import { Card, CardContent } from '@/components/ui/Card'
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
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { cn, formatCurrency } from '@/lib/utils'
import {
  type BudgetPlanCategoryItem,
  type BudgetPlanSaveScope,
  type BudgetPlanTagItem,
  getBudgetPlanQueryKey,
  useBudgetPlan,
  useSaveBudgetPlan,
} from '@/shared/api/budgetPlan'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

const DEFAULT_CURRENCY = 'HKD'
const BUDGET_NUMERIC_PATTERN = /^-?(?:(?:\d{1,3}(?:,\d{3})+)|\d+)(?:\.\d+)?$|^-?\.\d+$/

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

function getPlanSourceLabel(sourceType: string, effectiveMonth: string | null): string {
  if (sourceType === 'override') return 'This month override'
  if (sourceType === 'template' && effectiveMonth) {
    return `Template from ${formatMonthLabel(effectiveMonth)}`
  }
  return 'No saved plan'
}

function BudgetPlanSkeleton() {
  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }).map((_, index) => (
          <Card key={`budget-plan-skeleton-${index}`} className="border-zinc-200/70 shadow-none">
            <CardContent className="p-6">
              <Skeleton className="h-4 w-20 mb-2" />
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
    <Card className="w-full min-w-0 overflow-hidden rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none">
      <div className="flex h-[29px] w-full items-center px-1">
        <span className="text-xs font-normal text-muted-foreground">{title}</span>
      </div>
      <CardContent className="min-w-0 overflow-hidden rounded-xl bg-white p-4 ring-1 ring-black/[0.02] shadow-[0_1px_2px_rgba(0,0,0,0.025),0_5px_14px_rgba(0,0,0,0.03)]">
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
        <p className="mt-1 text-xs text-zinc-400">{footer}</p>
      </CardContent>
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
        allocationPct: category.allocation_pct,
        dailyBudget: category.daily_budget_amount,
        periodDailyBudget: category.period_daily_budget_amount,
        onBudgetInputChange: (value: string) =>
          setCategoryDrafts((current) => ({
            ...current,
            [category.category_id]: value,
          })),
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
        allocationPct: tag.allocation_pct,
        dailyBudget: tag.daily_budget_amount,
        periodDailyBudget: tag.period_daily_budget_amount,
        onBudgetInputChange: (value: string) =>
          setTagDrafts((current) => ({
            ...current,
            [tag.tag]: value,
          })),
      }
    })
  }, [currency, plan?.tags, tagDrafts])

  const allocatedAmount = roundToTwo(categoryRows.reduce((total, row) => total + row.budget, 0))
  const tagAllocatedAmount = roundToTwo(tagRows.reduce((total, row) => total + row.budget, 0))
  const categoryBuffer = Math.max(0, roundToTwo(totalAmount - allocatedAmount))
  const tagBuffer = Math.max(0, roundToTwo(totalAmount - tagAllocatedAmount))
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
          <header className="flex flex-col gap-2">
            <h1 className="text-2xl font-medium tracking-tight text-zinc-950">Budgeting</h1>
            <p className="max-w-3xl text-sm leading-6 text-zinc-500">
              Set one global monthly budget, then allocate it by root expense category and required
              business tag. Both allocation views share the same global cap.
            </p>
          </header>

          <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
            <div className="flex flex-col gap-2">
              <Label htmlFor="budget-month">Budget month</Label>
              <Input
                id="budget-month"
                type="text"
                placeholder="YYYY-MM"
                value={selectedMonth}
                onChange={(event) => setSelectedMonth(event.target.value)}
                className="w-full max-w-sm"
              />
              {plan && (
                <p className="text-xs text-zinc-400">
                  {getPlanSourceLabel(plan.source_type, plan.effective_month)}
                </p>
              )}
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="global-budget">Global monthly budget</Label>
              <Input
                id="global-budget"
                inputMode="decimal"
                value={totalDraft}
                onChange={(event) => setTotalDraft(event.target.value)}
                placeholder="0.00"
                className="w-full max-w-sm text-right tabular-nums"
                aria-label="Global monthly budget"
              />
            </div>
          </div>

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
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-100 pb-3">
                  <div>
                    <h2 className="text-lg font-semibold tracking-tight text-zinc-950">
                      Category allocations
                    </h2>
                    <p className="text-xs text-zinc-400 mt-0.5">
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

                <div className="min-w-0 overflow-x-auto">
                  {categoryRows.length > 0 ? (
                    <BudgetScopeTable
                      rows={categoryRows}
                      bufferAmount={categoryBuffer}
                      mixLabel="Category mix"
                    />
                  ) : (
                    <div className="py-8 text-center text-sm text-zinc-500">
                      No budgetable root expense categories found.
                    </div>
                  )}
                </div>
              </section>

              <section className="flex flex-col gap-4">
                <div className="border-b border-zinc-100 pb-3">
                  <h2 className="text-lg font-semibold tracking-tight text-zinc-950">
                    Business tag allocations
                  </h2>
                  <p className="text-xs text-zinc-400 mt-0.5">
                    Required proposal tags use the same global monthly budget cap. This is an
                    allocation view, not a separate tag budget.
                  </p>
                </div>

                <div className="min-w-0 overflow-x-auto">
                  {tagRows.length > 0 ? (
                    <BudgetScopeTable rows={tagRows} bufferAmount={tagBuffer} mixLabel="Tag mix" />
                  ) : (
                    <div className="py-8 text-center text-sm text-zinc-500">
                      No business tags found for this plan.
                    </div>
                  )}
                </div>
              </section>

              <Dialog open={saveDialogOpen} onOpenChange={setSaveDialogOpen}>
                <DialogContent className="sm:rounded-[18px] rounded-[18px]">
                  <DialogHeader>
                    <DialogTitle>Save budget changes</DialogTitle>
                    <DialogDescription>
                      Save this as a one-month exception or make it the default template from{' '}
                      {formatMonthLabel(selectedMonth)} onward.
                    </DialogDescription>
                  </DialogHeader>
                  <DialogFooter className="grid w-full grid-cols-1 gap-3 sm:grid-cols-3 sm:space-x-0">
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
