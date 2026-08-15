import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { BudgetPaceKpiRow } from '@/components/budgeting/BudgetPaceKpiRow'
import { BudgetScopeTable, type BudgetScopeTableRow } from '@/components/budgeting/BudgetScopeTable'
import { BudgetUtilizationHistory } from '@/components/budgeting/BudgetUtilizationHistory'
import { MonthlyPaceCard, setMonthlyBudgetChatHref } from '@/components/budgeting/MonthlyPaceCard'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import {
  SETTINGS_GROUP_DIVIDER_CLASS,
  SETTINGS_GROUP_SURFACE_CLASS,
} from '@/components/settings/settingsSurface'
import { Button } from '@/components/ui/Button'
import { MetricCard } from '@/components/ui/MetricCard'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { Skeleton } from '@/components/ui/skeleton'
import { VestrySelection } from '@/components/ui/vestry-selection-menu'
import { getLocalDateKey, getLocalMonthKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import {
  type BudgetPlanCategoryItem,
  type BudgetPlanSaveScope,
  type BudgetPlanTagItem,
  getBudgetPlanQueryKey,
  useBudgetPlan,
  useSaveBudgetPlan,
} from '@/shared/api/budgetPlan'
import { shortBusinessTagLabel } from '@/shared/businessTags'
import { currencyMinorUnits } from '@/shared/currencyMoney'
import { Edit01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'

const BUDGET_NUMERIC_PATTERN = /^-?(?:(?:\d{1,3}(?:,\d{3})+)|\d+)(?:\.\d+)?$|^-?\.\d+$/

type CategoryDrafts = Record<string, string>
type TagDrafts = Record<string, string>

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

function shiftMonthKey(monthValue: string, deltaMonths: number): string {
  const date = monthValueToDate(monthValue)
  date.setMonth(date.getMonth() + deltaMonths)
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  return `${year}-${month}`
}

function buildBudgetMonthOptions(
  currentMonth: string,
  selectedMonth: string
): { value: string; label: string }[] {
  const months = new Set<string>()
  for (let offset = -24; offset <= 6; offset += 1) {
    months.add(shiftMonthKey(currentMonth, offset))
  }
  months.add(selectedMonth)
  return [...months]
    .sort((left, right) => right.localeCompare(left))
    .map((value) => ({ value, label: formatMonthLabel(value) }))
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

function formatGroupedBudgetDraft(rawValue: string, currency: string): string {
  const sanitized = rawValue.replaceAll(',', '').replace(/[^\d.]/g, '')
  if (!sanitized) return ''

  const [rawInteger = '', ...fractionParts] = sanitized.split('.')
  const integer = rawInteger.replace(/^0+(?=\d)/, '') || '0'
  const groupedInteger = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  if (!sanitized.includes('.')) return groupedInteger

  const fraction = fractionParts.join('').slice(0, currencyMinorUnits(currency))
  return `${groupedInteger}.${fraction}`
}

function formatGlobalBudgetDraft(amount: number, currency: string): string {
  const fractionDigits = currencyMinorUnits(currency)
  return amount.toLocaleString('en-US', {
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  })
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
      <Skeleton className="h-72 w-full rounded-lg" />
    </div>
  )
}

export function BudgetingPage() {
  const timezone = useProfileTimezone()
  const queryClient = useQueryClient()
  const { currency: reportingCurrency, isLoading: reportingCurrencyLoading } =
    useReportingCurrency()
  const currentMonth = getLocalMonthKey(new Date(), timezone)
  const [selectedMonth, setSelectedMonth] = useState(currentMonth)
  const budgetAsOfDate = getLocalDateKey(new Date(), timezone)
  const planQuery = useBudgetPlan(selectedMonth, { asOfDate: budgetAsOfDate })
  const savePlan = useSaveBudgetPlan()
  const planResult = planQuery.data ?? null
  const plan = planResult?.availability === 'available' ? planResult : null
  const currency = reportingCurrency ?? ''
  const monthOptions = useMemo(
    () => buildBudgetMonthOptions(currentMonth, selectedMonth),
    [currentMonth, selectedMonth]
  )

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
    if (!plan) {
      if (planResult?.availability === 'unavailable') {
        setTotalDraft('')
        setCategoryDrafts({})
        setTagDrafts({})
      }
      return
    }
    setTotalDraft(formatGlobalBudgetDraft(plan.total_amount, currency))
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
  }, [plan?.total_amount, categoryKey, tagKey, plan, planResult?.availability, currency])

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
      const displayTag = shortBusinessTagLabel(tag.tag)
      return {
        key: `tag-${tag.tag}`,
        label: displayTag,
        budget: allocated,
        budgetInput: tagDrafts[tag.tag] ?? '',
        spent: tag.spent,
        remaining,
        utilizationPct,
        currency,
        editable: true,
        inputLabel: `Monthly allocation for ${displayTag}`,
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
  const allocationExceeded = allocatedAmount > totalAmount || tagAllocatedAmount > totalAmount

  function validateDrafts(): boolean {
    const total = parseBudgetDraft(totalDraft)
    if (total == null || total <= 0 || Object.is(total, -0)) {
      toast.error('Enter a valid positive global monthly budget.')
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
    if (!validateDrafts()) return
    setSaveDialogOpen(true)
  }

  async function commitSave(scope: BudgetPlanSaveScope) {
    try {
      await savePlan.mutateAsync({
        scope,
        month: selectedMonth,
        total_amount: totalAmount,
        currency,
        allocations: (plan?.categories ?? []).map((category) => ({
          category_id: category.category_id,
          amount: parseBudgetDraft(categoryDrafts[category.category_id] ?? '') ?? 0,
        })),
        tag_allocations: (plan?.tags ?? []).map((tag) => ({
          tag: tag.tag,
          amount: parseBudgetDraft(tagDrafts[tag.tag] ?? '') ?? 0,
        })),
      })
      await queryClient.invalidateQueries({
        queryKey: getBudgetPlanQueryKey(selectedMonth, budgetAsOfDate),
      })
      await queryClient.invalidateQueries({ queryKey: ['/budgets/plan'] })
      setSaveDialogOpen(false)
      toast.success(scope === 'this_month' ? 'Monthly budget saved.' : 'Budget template saved.')
    } catch (error) {
      toast.error(getErrorMessage(error))
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Budgeting' }]} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <main className="px-8 pb-20 pt-10 lg:px-16 lg:pt-12">
          <div className="mx-auto flex w-full max-w-6xl flex-col gap-8">
            <header>
              <h1 className="text-2xl font-medium tracking-[-0.03em] text-zinc-950">Budgeting</h1>
              <p className="mt-2 text-sm leading-6 text-zinc-500">
                Set a monthly plan and track how spending is pacing against it.
              </p>
            </header>

            {plan ? <BudgetPaceKpiRow plan={plan} /> : null}

            <section aria-labelledby="budgeting-plan-settings-heading">
              <OverviewSectionTitle id="budgeting-plan-settings-heading">
                Plan settings
              </OverviewSectionTitle>
              <div
                className={`${SETTINGS_GROUP_SURFACE_CLASS} ${SETTINGS_GROUP_DIVIDER_CLASS} w-full`}
              >
                <div className="grid gap-3 px-4 py-3 sm:grid-cols-[minmax(0,1fr)_minmax(16rem,1fr)] sm:items-center sm:gap-8">
                  <div className="min-w-0">
                    <label className="text-sm font-normal text-zinc-900" htmlFor="budget-month">
                      Budget month
                    </label>
                    {plan ? (
                      <p className="mt-1 text-xs leading-5 text-zinc-400">
                        {getPlanSourceLabel(plan.source_type, plan.effective_month)}
                      </p>
                    ) : null}
                  </div>
                  <div className="w-full sm:w-60 sm:max-w-full sm:justify-self-end">
                    <VestrySelection
                      id="budget-month"
                      ariaLabel="Budget month"
                      value={selectedMonth}
                      options={monthOptions}
                      onValueChange={setSelectedMonth}
                      placeholder="Select month"
                      triggerClassName="h-8 rounded-[9px] px-2.5 text-[13px]"
                      contentClassName="overflow-hidden"
                      viewportClassName="max-h-72 overflow-y-auto overscroll-contain"
                    />
                  </div>
                </div>

                <div className="grid gap-3 px-4 py-3 sm:grid-cols-[minmax(0,1fr)_minmax(16rem,1fr)] sm:items-center sm:gap-8">
                  <div className="min-w-0">
                    <SettingsRowTitle as="h3">Global monthly budget</SettingsRowTitle>
                  </div>
                  <div className="w-full sm:w-60 sm:max-w-full sm:justify-self-end">
                    <CurrencyAmountInput
                      id="global-budget"
                      currency={currency}
                      currencyOptions={currency ? [currency] : []}
                      userCurrencyCodes={currency ? [currency] : []}
                      amount={totalDraft}
                      onCurrencyChange={() => undefined}
                      onAmountChange={(value) =>
                        setTotalDraft(formatGroupedBudgetDraft(value, currency))
                      }
                      onAmountBlur={() => {
                        const amount = parseBudgetDraft(totalDraft)
                        if (amount != null) setTotalDraft(formatGlobalBudgetDraft(amount, currency))
                      }}
                      amountAriaLabel="Global monthly budget"
                      amountPlaceholder="0.00"
                      hideCurrencyPicker
                      currencyReadOnly
                      className="h-8 rounded-[9px] border-zinc-200 px-2.5 shadow-none focus-within:border-zinc-200 focus-within:ring-2 focus-within:ring-zinc-300"
                      amountInputClassName="text-left text-[13px] font-normal tracking-normal sm:text-[13px]"
                      currencyLabelClassName="text-[13px] font-normal tracking-normal sm:text-[13px]"
                    />
                  </div>
                </div>
              </div>
            </section>

            {planQuery.isLoading || reportingCurrencyLoading || !reportingCurrency ? (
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

                <MonthlyPaceCard plan={plan} />

                <BudgetUtilizationHistory
                  timezone={timezone}
                  selectedMonth={selectedMonth}
                  onSelectMonth={setSelectedMonth}
                />

                <section aria-labelledby="budgeting-category-allocations-heading">
                  <OverviewSectionTitle id="budgeting-category-allocations-heading">
                    Category allocations
                  </OverviewSectionTitle>
                  <MetricCard padding="md" className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}>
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
                  </MetricCard>
                </section>
                <section aria-labelledby="budgeting-tag-allocations-heading">
                  <OverviewSectionTitle id="budgeting-tag-allocations-heading">
                    Business tag allocations
                  </OverviewSectionTitle>
                  <MetricCard padding="md" className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}>
                    <div className="min-w-0 overflow-x-auto">
                      {tagRows.length > 0 ? (
                        <BudgetScopeTable
                          rows={tagRows}
                          bufferAmount={tagBuffer}
                          mixLabel="Tag mix"
                        />
                      ) : (
                        <div className="py-8 text-center text-sm text-zinc-500">
                          No business tags found for this plan.
                        </div>
                      )}
                    </div>
                  </MetricCard>
                </section>
              </>
            ) : planResult?.availability === 'unavailable' ? (
              <>
                <Alert>
                  <AlertTitle>No budget plan for this month</AlertTitle>
                  <AlertDescription>
                    Enter a global monthly budget, then save it for this month or as a template.
                  </AlertDescription>
                </Alert>
                <BudgetUtilizationHistory
                  timezone={timezone}
                  selectedMonth={selectedMonth}
                  onSelectMonth={setSelectedMonth}
                />
              </>
            ) : null}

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
          </div>
        </main>
      </div>

      <footer className="shrink-0 bg-white px-8 py-3 lg:px-16">
        <div className="mx-auto flex w-full max-w-6xl items-center justify-end gap-2">
          <Button asChild variant="outline" size="sm">
            <Link to={setMonthlyBudgetChatHref()}>
              <HugeiconsIcon icon={Edit01Icon} size={13} strokeWidth={1.7} aria-hidden />
              <span className="relative -top-px">Set for you</span>
            </Link>
          </Button>
          <Button
            type="button"
            size="sm"
            onClick={requestSave}
            disabled={savePlan.isPending || !planResult}
          >
            Save budget
          </Button>
        </div>
      </footer>
    </div>
  )
}
