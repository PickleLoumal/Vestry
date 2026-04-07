import { BudgetScopeTable, type BudgetScopeTableRow } from '@/components/budgeting/BudgetScopeTable'
import { BudgetSummaryCards } from '@/components/budgeting/BudgetSummaryCards'
import { Button } from '@/components/ui/Button'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/Card'
import { Field, FieldContent, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/Input'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { getListBudgetsBudgetsGetQueryKey } from '@/shared/api/generated/endpoints/budgets/budgets'
import {
  getBudgetComparisonBudgetsComparisonGetQueryKey,
  useBudgetComparisonBudgetsComparisonGet,
  useDeleteBudgetBudgetsBudgetIdDelete,
  useListBudgetsBudgetsGet,
  useUpsertBudgetBudgetsPut,
} from '@/shared/api/generated/endpoints/budgets/budgets'
import type { BudgetComparisonItem, BudgetComparisonResponse, BudgetResponse, BudgetUpsertRequest } from '@/shared/api/generated/model'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { useEffect, useMemo, useState } from 'react'

type PeriodTab = 'month' | 'year' | 'week' | 'day'
type EditableScopeLabel = (typeof EDITABLE_SCOPE_LABELS)[number]
type BudgetSummary = {
  budget: number
  spent: number
  remaining: number
  utilizationPct: number
}

const MONTH_BUDGET_LIST_PARAMS = { period_type: 'month' } as const
const EDITABLE_SCOPE_LABELS = ['固定', '日常', '意外'] as const
const EDITABLE_SCOPE_LABEL_SET = new Set<string>(EDITABLE_SCOPE_LABELS)
const PERIOD_TABS: Array<{ value: PeriodTab; label: string }> = [
  { value: 'month', label: 'Month' },
  { value: 'year', label: 'Year' },
  { value: 'week', label: 'Week' },
  { value: 'day', label: 'Day' },
]
const DEFAULT_CURRENCY = 'HKD'
const DISPLAY_AMOUNT_PRECISION = 2
const BUDGET_NUMERIC_PATTERN = /^-?(?:(?:\d{1,3}(?:,\d{3})+)|\d+)(?:\.\d+)?$|^-?\.\d+$/

function isEditableScopeLabel(value: string): value is EditableScopeLabel {
  return EDITABLE_SCOPE_LABEL_SET.has(value)
}

function isPeriodTab(value: string): value is PeriodTab {
  return PERIOD_TABS.some((tab) => tab.value === value)
}

function createEmptyDrafts(): Record<EditableScopeLabel, string> {
  return {
    固定: '',
    日常: '',
    意外: '',
  }
}

function padNumber(value: number): string {
  return String(value).padStart(2, '0')
}

function formatMonthValue(date: Date): string {
  return `${date.getFullYear()}-${padNumber(date.getMonth() + 1)}`
}

function formatDayValue(date: Date): string {
  return `${date.getFullYear()}-${padNumber(date.getMonth() + 1)}-${padNumber(date.getDate())}`
}

function monthValueToDate(monthValue: string): Date {
  const [yearString, monthString] = monthValue.split('-')
  const year = Number.parseInt(yearString, 10)
  const month = Number.parseInt(monthString, 10)

  if (!Number.isFinite(year) || !Number.isFinite(month)) {
    return new Date()
  }

  return new Date(year, month - 1, 1)
}

function formatMonthLabel(monthValue: string): string {
  return new Intl.DateTimeFormat('en-US', {
    month: 'long',
    year: 'numeric',
  }).format(monthValueToDate(monthValue))
}

function getIsoWeekValue(date: Date): string {
  const utcDate = new Date(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()))
  const weekDay = utcDate.getUTCDay() || 7
  utcDate.setUTCDate(utcDate.getUTCDate() + 4 - weekDay)
  const isoYear = utcDate.getUTCFullYear()
  const yearStart = new Date(Date.UTC(isoYear, 0, 1))
  const weekNumber = Math.ceil((((utcDate.getTime() - yearStart.getTime()) / 86400000) + 1) / 7)

  return `${isoYear}-W${padNumber(weekNumber)}`
}

function getDerivedPeriodContext(monthValue: string) {
  const monthDate = monthValueToDate(monthValue)
  const today = new Date()
  const anchorDate =
    formatMonthValue(today) === monthValue
      ? today
      : new Date(monthDate.getFullYear(), monthDate.getMonth(), 1)

  return {
    month: monthValue,
    monthLabel: formatMonthLabel(monthValue),
    year: String(monthDate.getFullYear()),
    week: getIsoWeekValue(anchorDate),
    day: formatDayValue(anchorDate),
  }
}

function resolveBudgetScopeType(item: {
  category_id?: string | null | undefined
  scope_type?: 'total' | 'category' | 'tag'
  scope_value?: string | null
}): 'total' | 'category' | 'tag' {
  if (item.scope_type) return item.scope_type
  if (item.scope_value) return 'tag'
  if (item.category_id) return 'category'
  return 'total'
}

function resolveComparisonLabel(item: BudgetComparisonItem): string {
  return resolveBudgetScopeType(item) === 'tag' && item.scope_value ? item.scope_value : item.category_name
}

function parseBudgetDraft(value: string): number | null {
  const trimmedValue = value.trim()
  if (!trimmedValue) return null
  if (!BUDGET_NUMERIC_PATTERN.test(trimmedValue)) return null
  const parsed = Number.parseFloat(trimmedValue.replaceAll(',', ''))
  return Number.isFinite(parsed) ? parsed : null
}

function isNegativeBudgetDraft(value: string): boolean {
  const parsed = parseBudgetDraft(value)
  return parsed != null && parsed < 0
}

function isNegativeZeroBudgetDraft(value: string): boolean {
  const trimmedValue = value.trim()
  if (!trimmedValue.startsWith('-')) return false
  const parsed = parseBudgetDraft(trimmedValue)
  return parsed != null && parsed === 0
}

function formatDraftValue(amount: number | null | undefined): string {
  if (amount == null || Number.isNaN(amount)) return ''
  return Number.isInteger(amount) ? String(amount) : amount.toFixed(2)
}

function roundToTwo(value: number): number {
  return Math.round(value * 100) / 100
}

function roundToDisplayPrecision(value: number, precision = DISPLAY_AMOUNT_PRECISION): number {
  const factor = 10 ** precision
  return Math.round(value * factor) / factor
}

function materiallyMatchesPersistedAmount(
  draftAmount: number,
  persistedAmount: number,
  precision = DISPLAY_AMOUNT_PRECISION
): boolean {
  return roundToDisplayPrecision(draftAmount, precision) === roundToDisplayPrecision(persistedAmount, precision)
}

function getErrorMessage(error: unknown): string {
  if (error instanceof Error && error.message.trim()) {
    return error.message
  }
  return 'Request failed, please try again.'
}

function getRowStatus(
  budget: number,
  remaining: number,
  label: string
): Pick<BudgetScopeTableRow, 'statusLabel' | 'statusVariant' | 'statusClassName'> {
  if (label === 'Unbudgeted') {
    return {
      statusLabel: 'Needs budget',
      statusVariant: 'outline',
      statusClassName: 'text-zinc-600',
    }
  }

  if (budget <= 0) {
    return {
      statusLabel: 'Set budget',
      statusVariant: 'outline',
      statusClassName: 'text-zinc-600',
    }
  }

  if (remaining < 0) {
    return {
      statusLabel: 'Over budget',
      statusVariant: 'destructive',
      statusClassName: 'text-red-700',
    }
  }

  return {
    statusLabel: 'Within budget',
    statusVariant: 'secondary',
    statusClassName: 'text-emerald-700',
  }
}

function BudgetingPageSkeleton() {
  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }).map((_, index) => (
          <Card key={`summary-skeleton-${index}`} className="border-zinc-200/70 shadow-none">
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
      <Card className="border-zinc-200/70 shadow-none">
        <CardHeader className="gap-3">
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-4 w-80 max-w-full" />
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          {Array.from({ length: 4 }).map((_, index) => (
            <Skeleton key={`row-skeleton-${index}`} className="h-12 w-full" />
          ))}
        </CardContent>
      </Card>
    </div>
  )
}

export function BudgetingPage() {
  const queryClient = useQueryClient()
  const [selectedTab, setSelectedTab] = useState<PeriodTab>('month')
  const [selectedMonth, setSelectedMonth] = useState(() => formatMonthValue(new Date()))
  const [monthlyDrafts, setMonthlyDrafts] = useState<Record<EditableScopeLabel, string>>(
    createEmptyDrafts()
  )

  const derivedPeriods = useMemo(() => getDerivedPeriodContext(selectedMonth), [selectedMonth])
  const comparisonParams = useMemo(
    () => ({
      period_type: selectedTab,
      period_value:
        selectedTab === 'month'
          ? derivedPeriods.month
          : selectedTab === 'year'
            ? derivedPeriods.year
            : selectedTab === 'week'
              ? derivedPeriods.week
              : derivedPeriods.day,
      ...(selectedTab === 'month'
        ? {}
        : { template_period_value: derivedPeriods.month }),
    }),
    [derivedPeriods, selectedTab]
  )

  const listBudgetsQuery = useListBudgetsBudgetsGet(MONTH_BUDGET_LIST_PARAMS)
  const comparisonQuery = useBudgetComparisonBudgetsComparisonGet(comparisonParams)
  const upsertBudget = useUpsertBudgetBudgetsPut()
  const deleteBudget = useDeleteBudgetBudgetsBudgetIdDelete()

  const monthBudgetItems = useMemo(
    () =>
      (listBudgetsQuery.data?.items ?? []).filter(
        (item) =>
          item.period_value === selectedMonth &&
          resolveBudgetScopeType(item) === 'tag' &&
          typeof item.scope_value === 'string'
      ),
    [listBudgetsQuery.data, selectedMonth]
  )

  const monthBudgetMap = useMemo(() => {
    const next = new Map<EditableScopeLabel, BudgetResponse>()
    for (const item of monthBudgetItems) {
      if (item.scope_value && isEditableScopeLabel(item.scope_value)) {
        next.set(item.scope_value, item)
      }
    }
    return next
  }, [monthBudgetItems])

  useEffect(() => {
    const nextDrafts = createEmptyDrafts()
    for (const label of EDITABLE_SCOPE_LABELS) {
      nextDrafts[label] = formatDraftValue(monthBudgetMap.get(label)?.amount)
    }
    setMonthlyDrafts(nextDrafts)
  }, [monthBudgetMap])

  const comparisonPayload: BudgetComparisonResponse | null = comparisonQuery.data ?? null
  const comparisonItems = comparisonPayload?.items ?? []

  const comparisonMap = useMemo(() => {
    const next = new Map<string, BudgetComparisonItem>()
    for (const item of comparisonItems) {
      next.set(resolveComparisonLabel(item), item)
    }
    return next
  }, [comparisonItems])

  const displayCurrency =
    comparisonItems[0]?.currency ?? monthBudgetItems[0]?.currency ?? DEFAULT_CURRENCY

  const rows = useMemo<BudgetScopeTableRow[]>(() => {
    const nextRows = EDITABLE_SCOPE_LABELS.map((label) => {
      const comparisonItem = comparisonMap.get(label)
      const draftBudget = parseBudgetDraft(monthlyDrafts[label]) ?? 0
      const budget = selectedTab === 'month' ? draftBudget : comparisonItem?.amount ?? 0
      const spent = comparisonItem?.spent ?? 0
      const remaining = roundToTwo(budget - spent)
      const utilizationPct = budget > 0 ? roundToTwo((spent / budget) * 100) : 0
      const rowCurrency = comparisonItem?.currency ?? monthBudgetMap.get(label)?.currency ?? displayCurrency

      return {
        key: label,
        label,
        budget,
        budgetInput: monthlyDrafts[label],
        spent,
        remaining,
        utilizationPct,
        currency: rowCurrency,
        editable: selectedTab === 'month',
        inputLabel: `Monthly budget for ${label}`,
        onBudgetInputChange:
          selectedTab === 'month'
            ? (value: string) => setMonthlyDrafts((current) => ({ ...current, [label]: value }))
            : undefined,
        ...getRowStatus(budget, remaining, label),
      }
    })

    const unbudgeted = comparisonMap.get('Unbudgeted')
    if (unbudgeted) {
      nextRows.push({
        key: 'Unbudgeted',
        label: 'Unbudgeted',
        budget: unbudgeted.amount,
        budgetInput: '',
        spent: unbudgeted.spent,
        remaining: unbudgeted.remaining,
        utilizationPct: unbudgeted.utilization_pct,
        currency: unbudgeted.currency,
        editable: false,
        inputLabel: 'Computed unbudgeted spending',
        ...getRowStatus(unbudgeted.amount, unbudgeted.remaining, 'Unbudgeted'),
      })
    }

    return nextRows
  }, [comparisonMap, displayCurrency, monthBudgetMap, monthlyDrafts, selectedTab])

  const summary = useMemo<BudgetSummary>(() => {
    const budget =
      selectedTab === 'month'
        ? roundToTwo(rows.reduce((total, row) => total + (row.label === 'Unbudgeted' ? 0 : row.budget), 0))
        : comparisonPayload?.total_budget ?? 0
    const spent = comparisonPayload?.total_spent ?? 0
    const remaining = roundToTwo(budget - spent)
    const utilizationPct = budget > 0 ? roundToTwo((spent / budget) * 100) : 0

    return {
      budget,
      spent,
      remaining,
      utilizationPct,
    }
  }, [comparisonPayload, rows, selectedTab])

  const activePeriodLabel =
    selectedTab === 'month'
      ? derivedPeriods.monthLabel
      : selectedTab === 'year'
        ? derivedPeriods.year
        : selectedTab === 'week'
          ? derivedPeriods.week
          : derivedPeriods.day

  const errorMessage = listBudgetsQuery.isError
    ? getErrorMessage(listBudgetsQuery.error)
    : comparisonQuery.isError
      ? getErrorMessage(comparisonQuery.error)
      : null

  const isLoading = listBudgetsQuery.isLoading || comparisonQuery.isLoading

  const handleSave = async () => {
    if (selectedTab !== 'month') return

    const invalidRows = EDITABLE_SCOPE_LABELS.filter((label) => {
      const value = monthlyDrafts[label]
      return (
        value.trim().length > 0 &&
        (parseBudgetDraft(value) === null ||
          isNegativeBudgetDraft(value) ||
          isNegativeZeroBudgetDraft(value))
      )
    })

    if (invalidRows.length > 0) {
      toast.error(`Enter valid non-negative monthly amounts for ${invalidRows.join(' / ')}.`)
      return
    }

    const operations = EDITABLE_SCOPE_LABELS.flatMap((label) => {
      const existingBudget = monthBudgetMap.get(label)
      const amount = parseBudgetDraft(monthlyDrafts[label])
      if (amount != null && amount > 0) {
        if (existingBudget && materiallyMatchesPersistedAmount(amount, existingBudget.amount)) {
          return []
        }

        const payload: BudgetUpsertRequest = {
          period_type: 'month',
          period_value: selectedMonth,
          amount,
          currency: existingBudget?.currency ?? displayCurrency,
          comparison_policy: 'fixed_at_create',
          scope_type: 'tag',
          scope_value: label,
        }

        return [{ kind: 'upsert' as const, payload }]
      }

      if (existingBudget && (amount == null || amount === 0)) {
        return [{ kind: 'delete' as const, budgetId: existingBudget.id }]
      }

      return []
    })

    if (operations.length === 0) {
      toast.success('No monthly budget changes to save.')
      return
    }

    try {
      for (const operation of operations) {
        if (operation.kind === 'upsert') {
          await upsertBudget.mutateAsync({
            data: operation.payload,
          })
          continue
        }

        await deleteBudget.mutateAsync({
          budgetId: operation.budgetId,
        })
      }

      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: getListBudgetsBudgetsGetQueryKey(MONTH_BUDGET_LIST_PARAMS),
        }),
        queryClient.invalidateQueries({
          queryKey: getBudgetComparisonBudgetsComparisonGetQueryKey({
            period_type: 'month',
            period_value: selectedMonth,
          }),
        }),
        queryClient.invalidateQueries({
          queryKey: getBudgetComparisonBudgetsComparisonGetQueryKey(comparisonParams),
        }),
      ])

      toast.success('Monthly budgets saved.')
    } catch (error) {
      toast.error(getErrorMessage(error))
    }
  }

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-8 p-6 lg:p-8">
      <header className="flex flex-col gap-3">
        <h1 className="text-4xl font-light tracking-tight text-zinc-900">Budgeting</h1>
        <p className="max-w-3xl text-sm leading-6 text-zinc-500">
          Monthly budgets are the editable source of truth. Year, week, and day views are derived
          from those saved monthly budgets and remain read-only on this page.
        </p>
      </header>

      <Card className="border-zinc-200/70 shadow-none">
        <CardHeader className="gap-2">
          <CardTitle className="text-xl font-medium tracking-tight text-zinc-900">
            Budgeting Context
          </CardTitle>
          <CardDescription>
            Edit the month, then review how the same saved monthly targets roll up into derived
            year, week, and day views.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-6">
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor="budget-month">Editable month</FieldLabel>
              <FieldContent>
                <Input
                  id="budget-month"
                  type="month"
                  value={selectedMonth}
                  onChange={(event) => setSelectedMonth(event.target.value)}
                  className="max-w-[14rem]"
                />
                <FieldDescription>
                  Save monthly budgets here. The derived tabs below use this month context for their
                  read-only comparison views.
                </FieldDescription>
              </FieldContent>
            </Field>
            <div className="grid gap-4 md:grid-cols-3">
              <Field>
                <FieldLabel htmlFor="budget-derived-year">Derived year</FieldLabel>
                <FieldContent>
                  <Input
                    id="budget-derived-year"
                    value={derivedPeriods.year}
                    readOnly
                    className="bg-zinc-50 text-zinc-500"
                  />
                </FieldContent>
              </Field>
              <Field>
                <FieldLabel htmlFor="budget-derived-week">Derived week</FieldLabel>
                <FieldContent>
                  <Input
                    id="budget-derived-week"
                    value={derivedPeriods.week}
                    readOnly
                    className="bg-zinc-50 text-zinc-500"
                  />
                </FieldContent>
              </Field>
              <Field>
                <FieldLabel htmlFor="budget-derived-day">Derived day</FieldLabel>
                <FieldContent>
                  <Input
                    id="budget-derived-day"
                    value={derivedPeriods.day}
                    readOnly
                    className="bg-zinc-50 text-zinc-500"
                  />
                </FieldContent>
              </Field>
            </div>
          </FieldGroup>
        </CardContent>
      </Card>

      {errorMessage ? (
        <Alert variant="destructive">
          <AlertTitle>Budget data unavailable</AlertTitle>
          <AlertDescription>{errorMessage}</AlertDescription>
        </Alert>
      ) : null}

      <Tabs
        value={selectedTab}
        onValueChange={(value) => {
          if (isPeriodTab(value)) {
            setSelectedTab(value)
          }
        }}
        className="flex flex-col gap-6"
      >
        <TabsList className="grid w-full max-w-md grid-cols-4">
          {PERIOD_TABS.map((tab) => (
            <TabsTrigger key={tab.value} value={tab.value}>
              {tab.label}
            </TabsTrigger>
          ))}
        </TabsList>

        <TabsContent value={selectedTab} className="mt-0 flex flex-col gap-6">
          <Alert className="border-zinc-200/70 bg-zinc-50">
            <AlertTitle>{selectedTab === 'month' ? 'Editable monthly source' : 'Derived view'}</AlertTitle>
            <AlertDescription>
              {selectedTab === 'month'
                ? `Edit the monthly targets for ${derivedPeriods.monthLabel}. Year, week, and day tabs roll up targets using the month you set above as the template.`
                : `${PERIOD_TABS.find((tab) => tab.value === selectedTab)?.label} targets for ${activePeriodLabel} repeat the amounts saved for ${derivedPeriods.monthLabel} across each calendar month in this window (then prorated to the week or day where needed). Spending always matches the real dates.`}
            </AlertDescription>
          </Alert>

          {isLoading ? (
            <BudgetingPageSkeleton />
          ) : (
            <>
              <BudgetSummaryCards
                budget={summary.budget}
                spent={summary.spent}
                remaining={summary.remaining}
                utilizationPct={summary.utilizationPct}
                currency={displayCurrency}
                periodLabel={`${PERIOD_TABS.find((tab) => tab.value === selectedTab)?.label}: ${activePeriodLabel}`}
                budgetFooter={
                  selectedTab === 'month'
                    ? 'Saved monthly targets'
                    : `Template: ${derivedPeriods.monthLabel}`
                }
              />

              <Card className="border-zinc-200/70 shadow-none">
                <CardHeader className="gap-2">
                  <CardTitle className="text-xl font-medium tracking-tight text-zinc-900">
                    Scope Budgets
                  </CardTitle>
                  <CardDescription>
                    Rows cover the default budgeting tags. Unbudgeted appears only when comparison
                    data finds spending without a matching budget tag.
                  </CardDescription>
                </CardHeader>
                <CardContent className="pt-0">
                  <BudgetScopeTable rows={rows} />
                </CardContent>
              </Card>
            </>
          )}
        </TabsContent>
      </Tabs>

      <div className="flex justify-end">
        <Button
          type="button"
          onClick={handleSave}
          disabled={selectedTab !== 'month' || upsertBudget.isPending || deleteBudget.isPending}
        >
          Save Monthly Budget
        </Button>
      </div>
    </div>
  )
}
