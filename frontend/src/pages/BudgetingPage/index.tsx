import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { BudgetScopeTable, type BudgetScopeTableRow } from '@/components/budgeting/BudgetScopeTable'
import { BudgetSummaryCards } from '@/components/budgeting/BudgetSummaryCards'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from '@/components/ui/field'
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
import { useListCategoriesCategoriesGet } from '@/shared/api/generated/endpoints/categories/categories'
import type {
  BudgetComparisonItem,
  BudgetComparisonResponse,
  BudgetResponse,
  BudgetUpsertRequest,
  CategoryResponse,
} from '@/shared/api/generated/model'
import { businessTagKeysForLookup, resolveBusinessTagOptions } from '@/shared/businessTags'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { useBudgetBusinessTags } from './useBudgetBusinessTags'

type PeriodTab = 'month' | 'year' | 'week' | 'day'
type BudgetSummary = {
  budget: number
  spent: number
  remaining: number
  utilizationPct: number
}

// Scope family type used to key separate API queries
type ScopeFamily = 'category' | 'tag'

// Extend params type to allow scope_family (codegen may not include it yet)
type BudgetListParams = { period_type: string; scope_family?: ScopeFamily }
type BudgetComparisonParams = {
  period_type: string
  period_value: string
  template_period_value?: string
  scope_family?: ScopeFamily
}

const MONTH_BUDGET_LIST_PARAMS_TAG: BudgetListParams = { period_type: 'month', scope_family: 'tag' }
const MONTH_BUDGET_LIST_PARAMS_CATEGORY: BudgetListParams = {
  period_type: 'month',
  scope_family: 'category',
}

const PERIOD_TABS: Array<{ value: PeriodTab; label: string }> = [
  { value: 'month', label: 'Month' },
  { value: 'year', label: 'Year' },
  { value: 'week', label: 'Week' },
  { value: 'day', label: 'Day' },
]
const DEFAULT_CURRENCY = 'HKD'
const DISPLAY_AMOUNT_PRECISION = 2
const BUDGET_NUMERIC_PATTERN = /^-?(?:(?:\d{1,3}(?:,\d{3})+)|\d+)(?:\.\d+)?$|^-?\.\d+$/

function isPeriodTab(value: string): value is PeriodTab {
  return PERIOD_TABS.some((tab) => tab.value === value)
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
  const weekNumber = Math.ceil(((utcDate.getTime() - yearStart.getTime()) / 86400000 + 1) / 7)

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
  const scopeType = resolveBudgetScopeType(item)
  if (scopeType === 'tag' && item.scope_value) return item.scope_value
  if (scopeType === 'category') {
    // Use scope_ref_id as key for category rows, fall back to category_name
    return item.scope_ref_id ?? item.category_name
  }
  return item.category_name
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
  return (
    roundToDisplayPrecision(draftAmount, precision) ===
    roundToDisplayPrecision(persistedAmount, precision)
  )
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

function isBudgetableCategory(cat: CategoryResponse & { is_budgetable?: boolean | null }): boolean {
  const t = (cat.type ?? '').toLowerCase().trim()
  // Root expense rows only; is_budgetable false excludes income (backend) and user-disabled roots.
  return t === 'expense' && cat.parent_id == null && cat.is_budgetable !== false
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

// ─── Tag Budget Section ───────────────────────────────────────────────────────

type TagDrafts = Record<string, string>

function useTagBudgetSection(
  selectedMonth: string,
  selectedTab: PeriodTab,
  derivedPeriods: ReturnType<typeof getDerivedPeriodContext>,
  comparisonParams: BudgetComparisonParams
) {
  const tagComparisonParams = useMemo(
    () => ({ ...comparisonParams, scope_family: 'tag' as const }),
    [comparisonParams]
  )
  const tagListParams = MONTH_BUDGET_LIST_PARAMS_TAG

  const listQuery = useListBudgetsBudgetsGet(
    tagListParams as Parameters<typeof useListBudgetsBudgetsGet>[0]
  )
  const comparisonQuery = useBudgetComparisonBudgetsComparisonGet(
    tagComparisonParams as Parameters<typeof useBudgetComparisonBudgetsComparisonGet>[0]
  )

  const businessTagsQuery = useBudgetBusinessTags()

  const tagLabels = useMemo<string[]>(
    () => resolveBusinessTagOptions(businessTagsQuery.data),
    [businessTagsQuery.data]
  )

  const monthBudgetItems = useMemo(
    () =>
      (listQuery.data?.items ?? []).filter(
        (item) =>
          item.period_value === selectedMonth &&
          resolveBudgetScopeType(item) === 'tag' &&
          typeof item.scope_value === 'string'
      ),
    [listQuery.data, selectedMonth]
  )

  const monthBudgetMap = useMemo(() => {
    const next = new Map<string, BudgetResponse>()
    for (const item of monthBudgetItems) {
      if (item.scope_value) {
        for (const k of businessTagKeysForLookup(item.scope_value)) {
          next.set(k, item)
        }
      }
    }
    return next
  }, [monthBudgetItems])

  const [drafts, setDrafts] = useState<TagDrafts>({})

  // Stable serialized keys prevent infinite loops when API mocks return new object references
  const tagLabelsKey = tagLabels.join('\x00')
  const budgetMapKey = useMemo(
    () =>
      Array.from(monthBudgetMap.entries())
        .map(([k, v]) => `${k}:${v.amount}`)
        .join('\x00'),
    [monthBudgetMap]
  )

  useEffect(() => {
    const next: TagDrafts = {}
    for (const label of tagLabels) {
      next[label] = formatDraftValue(monthBudgetMap.get(label)?.amount)
    }
    setDrafts(next)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tagLabelsKey, budgetMapKey])

  const comparisonPayload: BudgetComparisonResponse | null = comparisonQuery.data ?? null
  const comparisonItems = comparisonPayload?.items ?? []

  const comparisonMap = useMemo(() => {
    const next = new Map<string, BudgetComparisonItem>()
    for (const item of comparisonItems) {
      const label = resolveComparisonLabel(item)
      next.set(label, item)
      if (resolveBudgetScopeType(item) === 'tag' && item.scope_value) {
        for (const k of businessTagKeysForLookup(item.scope_value)) {
          next.set(k, item)
        }
      }
    }
    return next
  }, [comparisonItems])

  const displayCurrency =
    comparisonItems[0]?.currency ?? monthBudgetItems[0]?.currency ?? DEFAULT_CURRENCY

  const rows = useMemo<BudgetScopeTableRow[]>(() => {
    const nextRows = tagLabels.map((label) => {
      const comparisonItem = comparisonMap.get(label)
      const draftBudget = parseBudgetDraft(drafts[label] ?? '') ?? 0
      const budget = selectedTab === 'month' ? draftBudget : (comparisonItem?.amount ?? 0)
      const spent = comparisonItem?.spent ?? 0
      const remaining = roundToTwo(budget - spent)
      const utilizationPct = budget > 0 ? roundToTwo((spent / budget) * 100) : 0
      const rowCurrency =
        comparisonItem?.currency ?? monthBudgetMap.get(label)?.currency ?? displayCurrency

      return {
        key: `tag-${label}`,
        label,
        budget,
        budgetInput: drafts[label] ?? '',
        spent,
        remaining,
        utilizationPct,
        currency: rowCurrency,
        editable: selectedTab === 'month',
        inputLabel: `Monthly budget for ${label}`,
        onBudgetInputChange:
          selectedTab === 'month'
            ? (value: string) => setDrafts((current) => ({ ...current, [label]: value }))
            : undefined,
        ...getRowStatus(budget, remaining, label),
      }
    })

    const unbudgeted = comparisonMap.get('Unbudgeted')
    if (unbudgeted) {
      nextRows.push({
        key: 'tag-Unbudgeted',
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
  }, [comparisonMap, displayCurrency, drafts, monthBudgetMap, selectedTab, tagLabels])

  const summary = useMemo<BudgetSummary>(() => {
    const budget =
      selectedTab === 'month'
        ? roundToTwo(
            rows.reduce((total, row) => total + (row.label === 'Unbudgeted' ? 0 : row.budget), 0)
          )
        : (comparisonPayload?.total_budget ?? 0)
    const spent = comparisonPayload?.total_spent ?? 0
    const remaining = roundToTwo(budget - spent)
    const utilizationPct = budget > 0 ? roundToTwo((spent / budget) * 100) : 0
    return { budget, spent, remaining, utilizationPct }
  }, [comparisonPayload, rows, selectedTab])

  return {
    listQuery,
    comparisonQuery,
    tagLabels,
    monthBudgetMap,
    drafts,
    rows,
    summary,
    displayCurrency,
    tagListParams,
    tagComparisonParams,
  }
}

// ─── Category Budget Section ──────────────────────────────────────────────────

type CategoryDrafts = Record<string, string>

function useCategoryBudgetSection(
  selectedMonth: string,
  selectedTab: PeriodTab,
  comparisonParams: BudgetComparisonParams
) {
  const catComparisonParams = useMemo(
    () => ({ ...comparisonParams, scope_family: 'category' as const }),
    [comparisonParams]
  )
  const catListParams = MONTH_BUDGET_LIST_PARAMS_CATEGORY

  const listQuery = useListBudgetsBudgetsGet(
    catListParams as Parameters<typeof useListBudgetsBudgetsGet>[0]
  )
  const comparisonQuery = useBudgetComparisonBudgetsComparisonGet(
    catComparisonParams as Parameters<typeof useBudgetComparisonBudgetsComparisonGet>[0]
  )
  const categoriesQuery = useListCategoriesCategoriesGet()

  // Root expense categories that are budgetable
  const budgetableCategories = useMemo<
    (CategoryResponse & { is_budgetable?: boolean | null })[]
  >(() => {
    const items = (categoriesQuery.data?.items ?? []) as (CategoryResponse & {
      is_budgetable?: boolean | null
    })[]
    return items.filter(isBudgetableCategory)
  }, [categoriesQuery.data])

  const monthBudgetItems = useMemo(
    () =>
      (listQuery.data?.items ?? []).filter(
        (item) => item.period_value === selectedMonth && resolveBudgetScopeType(item) === 'category'
      ),
    [listQuery.data, selectedMonth]
  )

  // Map by scope_ref_id (category id)
  const monthBudgetMap = useMemo(() => {
    const next = new Map<string, BudgetResponse>()
    for (const item of monthBudgetItems) {
      const key = item.scope_ref_id ?? item.category_id
      if (key) next.set(key, item)
    }
    return next
  }, [monthBudgetItems])

  const [drafts, setDrafts] = useState<CategoryDrafts>({})

  // Stable serialized keys prevent infinite loops when API mocks return new object references
  const catIdsKey = budgetableCategories.map((c) => c.id).join('\x00')
  const catBudgetMapKey = useMemo(
    () =>
      Array.from(monthBudgetMap.entries())
        .map(([k, v]) => `${k}:${v.amount}`)
        .join('\x00'),
    [monthBudgetMap]
  )

  useEffect(() => {
    const next: CategoryDrafts = {}
    for (const cat of budgetableCategories) {
      next[cat.id] = formatDraftValue(monthBudgetMap.get(cat.id)?.amount)
    }
    setDrafts(next)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [catIdsKey, catBudgetMapKey])

  const comparisonPayload: BudgetComparisonResponse | null = comparisonQuery.data ?? null
  const comparisonItems = comparisonPayload?.items ?? []

  // Map comparison items by scope_ref_id or category_name
  const comparisonMap = useMemo(() => {
    const next = new Map<string, BudgetComparisonItem>()
    for (const item of comparisonItems) {
      const key = item.scope_ref_id ?? resolveComparisonLabel(item)
      next.set(key, item)
    }
    return next
  }, [comparisonItems])

  const displayCurrency =
    comparisonItems[0]?.currency ?? monthBudgetItems[0]?.currency ?? DEFAULT_CURRENCY

  const rows = useMemo<BudgetScopeTableRow[]>(() => {
    const nextRows = budgetableCategories.map((cat) => {
      const comparisonItem = comparisonMap.get(cat.id)
      const draftBudget = parseBudgetDraft(drafts[cat.id] ?? '') ?? 0
      const budget = selectedTab === 'month' ? draftBudget : (comparisonItem?.amount ?? 0)
      const spent = comparisonItem?.spent ?? 0
      const remaining = roundToTwo(budget - spent)
      const utilizationPct = budget > 0 ? roundToTwo((spent / budget) * 100) : 0
      const rowCurrency =
        comparisonItem?.currency ?? monthBudgetMap.get(cat.id)?.currency ?? displayCurrency

      return {
        key: `cat-${cat.id}`,
        label: cat.name,
        budget,
        budgetInput: drafts[cat.id] ?? '',
        spent,
        remaining,
        utilizationPct,
        currency: rowCurrency,
        editable: selectedTab === 'month',
        inputLabel: `Monthly budget for ${cat.name}`,
        onBudgetInputChange:
          selectedTab === 'month'
            ? (value: string) => setDrafts((current) => ({ ...current, [cat.id]: value }))
            : undefined,
        ...getRowStatus(budget, remaining, cat.name),
      }
    })

    const unbudgeted = comparisonMap.get('Unbudgeted')
    if (unbudgeted) {
      nextRows.push({
        key: 'cat-Unbudgeted',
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
  }, [budgetableCategories, comparisonMap, displayCurrency, drafts, monthBudgetMap, selectedTab])

  const summary = useMemo<BudgetSummary>(() => {
    const budget =
      selectedTab === 'month'
        ? roundToTwo(
            rows.reduce((total, row) => total + (row.label === 'Unbudgeted' ? 0 : row.budget), 0)
          )
        : (comparisonPayload?.total_budget ?? 0)
    const spent = comparisonPayload?.total_spent ?? 0
    const remaining = roundToTwo(budget - spent)
    const utilizationPct = budget > 0 ? roundToTwo((spent / budget) * 100) : 0
    return { budget, spent, remaining, utilizationPct }
  }, [comparisonPayload, rows, selectedTab])

  return {
    listQuery,
    comparisonQuery,
    categoriesQuery,
    budgetableCategories,
    monthBudgetMap,
    drafts,
    rows,
    summary,
    displayCurrency,
    catListParams,
    catComparisonParams,
  }
}

// ─── Main Page ────────────────────────────────────────────────────────────────

export function BudgetingPage() {
  const queryClient = useQueryClient()
  const [selectedTab, setSelectedTab] = useState<PeriodTab>('month')
  const [selectedMonth, setSelectedMonth] = useState(() => formatMonthValue(new Date()))

  const derivedPeriods = useMemo(() => getDerivedPeriodContext(selectedMonth), [selectedMonth])
  const comparisonParams = useMemo<BudgetComparisonParams>(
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
      ...(selectedTab === 'month' ? {} : { template_period_value: derivedPeriods.month }),
    }),
    [derivedPeriods, selectedTab]
  )

  const upsertBudget = useUpsertBudgetBudgetsPut()
  const deleteBudget = useDeleteBudgetBudgetsBudgetIdDelete()

  const tagSection = useTagBudgetSection(
    selectedMonth,
    selectedTab,
    derivedPeriods,
    comparisonParams
  )
  const categorySection = useCategoryBudgetSection(selectedMonth, selectedTab, comparisonParams)

  const activePeriodLabel =
    selectedTab === 'month'
      ? derivedPeriods.monthLabel
      : selectedTab === 'year'
        ? derivedPeriods.year
        : selectedTab === 'week'
          ? derivedPeriods.week
          : derivedPeriods.day

  const tagErrorMessage = tagSection.listQuery.isError
    ? getErrorMessage(tagSection.listQuery.error)
    : tagSection.comparisonQuery.isError
      ? getErrorMessage(tagSection.comparisonQuery.error)
      : null

  const categoryErrorMessage = categorySection.listQuery.isError
    ? getErrorMessage(categorySection.listQuery.error)
    : categorySection.comparisonQuery.isError
      ? getErrorMessage(categorySection.comparisonQuery.error)
      : null

  const isTagLoading = tagSection.listQuery.isLoading || tagSection.comparisonQuery.isLoading
  const isCategoryLoading =
    categorySection.listQuery.isLoading || categorySection.comparisonQuery.isLoading

  function validateDrafts(drafts: Record<string, string>, labels: string[]): string[] {
    return labels.filter((key) => {
      const value = drafts[key]
      return (
        value != null &&
        value.trim().length > 0 &&
        (parseBudgetDraft(value) === null ||
          isNegativeBudgetDraft(value) ||
          isNegativeZeroBudgetDraft(value))
      )
    })
  }

  const handleSaveTagBudgets = async () => {
    if (selectedTab !== 'month') return

    const invalidKeys = validateDrafts(tagSection.drafts, tagSection.tagLabels)
    if (invalidKeys.length > 0) {
      toast.error(`Enter valid non-negative monthly amounts for ${invalidKeys.join(' / ')}.`)
      return
    }

    const operations = tagSection.tagLabels.flatMap((label) => {
      const existingBudget = tagSection.monthBudgetMap.get(label)
      const amount = parseBudgetDraft(tagSection.drafts[label] ?? '')
      if (amount != null && amount > 0) {
        if (existingBudget && materiallyMatchesPersistedAmount(amount, existingBudget.amount)) {
          return []
        }
        const payload: BudgetUpsertRequest = {
          period_type: 'month',
          period_value: selectedMonth,
          amount,
          currency: existingBudget?.currency ?? tagSection.displayCurrency,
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
          await upsertBudget.mutateAsync({ data: operation.payload })
        } else {
          await deleteBudget.mutateAsync({ budgetId: operation.budgetId })
        }
      }

      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: getListBudgetsBudgetsGetQueryKey(
            tagSection.tagListParams as Parameters<typeof getListBudgetsBudgetsGetQueryKey>[0]
          ),
        }),
        queryClient.invalidateQueries({
          queryKey: getBudgetComparisonBudgetsComparisonGetQueryKey({
            period_type: 'month',
            period_value: selectedMonth,
            scope_family: 'tag',
          } as Parameters<typeof getBudgetComparisonBudgetsComparisonGetQueryKey>[0]),
        }),
        queryClient.invalidateQueries({
          queryKey: getBudgetComparisonBudgetsComparisonGetQueryKey(
            tagSection.tagComparisonParams as Parameters<
              typeof getBudgetComparisonBudgetsComparisonGetQueryKey
            >[0]
          ),
        }),
      ])

      toast.success('Monthly budgets saved.')
    } catch (error) {
      toast.error(getErrorMessage(error))
    }
  }

  const handleSaveCategoryBudgets = async () => {
    if (selectedTab !== 'month') return

    const catIds = categorySection.budgetableCategories.map((c) => c.id)
    const invalidKeys = validateDrafts(categorySection.drafts, catIds)
    if (invalidKeys.length > 0) {
      const names = invalidKeys.map(
        (id) => categorySection.budgetableCategories.find((c) => c.id === id)?.name ?? id
      )
      toast.error(`Enter valid non-negative monthly amounts for ${names.join(' / ')}.`)
      return
    }

    const operations = categorySection.budgetableCategories.flatMap((cat) => {
      const existingBudget = categorySection.monthBudgetMap.get(cat.id)
      const amount = parseBudgetDraft(categorySection.drafts[cat.id] ?? '')
      if (amount != null && amount > 0) {
        if (existingBudget && materiallyMatchesPersistedAmount(amount, existingBudget.amount)) {
          return []
        }
        const payload: BudgetUpsertRequest = {
          period_type: 'month',
          period_value: selectedMonth,
          amount,
          currency: existingBudget?.currency ?? categorySection.displayCurrency,
          comparison_policy: 'fixed_at_create',
          scope_type: 'category',
          scope_ref_id: cat.id,
          category_id: cat.id,
        }
        return [{ kind: 'upsert' as const, payload }]
      }
      if (existingBudget && (amount == null || amount === 0)) {
        return [{ kind: 'delete' as const, budgetId: existingBudget.id }]
      }
      return []
    })

    if (operations.length === 0) {
      toast.success('No monthly category budget changes to save.')
      return
    }

    try {
      for (const operation of operations) {
        if (operation.kind === 'upsert') {
          await upsertBudget.mutateAsync({ data: operation.payload })
        } else {
          await deleteBudget.mutateAsync({ budgetId: operation.budgetId })
        }
      }

      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: getListBudgetsBudgetsGetQueryKey(
            categorySection.catListParams as Parameters<typeof getListBudgetsBudgetsGetQueryKey>[0]
          ),
        }),
        queryClient.invalidateQueries({
          queryKey: getBudgetComparisonBudgetsComparisonGetQueryKey({
            period_type: 'month',
            period_value: selectedMonth,
            scope_family: 'category',
          } as Parameters<typeof getBudgetComparisonBudgetsComparisonGetQueryKey>[0]),
        }),
        queryClient.invalidateQueries({
          queryKey: getBudgetComparisonBudgetsComparisonGetQueryKey(
            categorySection.catComparisonParams as Parameters<
              typeof getBudgetComparisonBudgetsComparisonGetQueryKey
            >[0]
          ),
        }),
      ])

      toast.success('Monthly category budgets saved.')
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
            <p className="max-w-3xl text-sm leading-6 text-zinc-500">
              Monthly budgets are the editable source of truth. Year, week, and day views are
              derived from those saved monthly budgets and remain read-only on this page.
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
                      Save monthly budgets here. The derived tabs below use this month context for
                      their read-only comparison views.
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

            <TabsContent value={selectedTab} className="mt-0 flex flex-col gap-8">
              <Alert className="border-zinc-200/70 bg-zinc-50">
                <AlertTitle>
                  {selectedTab === 'month' ? 'Editable monthly source' : 'Derived view'}
                </AlertTitle>
                <AlertDescription>
                  {selectedTab === 'month'
                    ? `Edit the monthly targets for ${derivedPeriods.monthLabel}. Year, week, and day tabs roll up targets using the month you set above as the template.`
                    : `${PERIOD_TABS.find((tab) => tab.value === selectedTab)?.label} targets for ${activePeriodLabel} repeat the amounts saved for ${derivedPeriods.monthLabel} across each calendar month in this window (then prorated to the week or day where needed). Spending always matches the real dates.`}
                </AlertDescription>
              </Alert>

              {/* ── Business Tag Budgets ─────────────────────────────────────── */}
              <section className="flex flex-col gap-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h2 className="text-lg font-medium tracking-tight text-zinc-900">
                      Business Tag Budgets
                    </h2>
                    <p className="text-sm text-zinc-500">
                      Monthly spending targets by business tag (固定支出 / 日常开支 / 意外支出 and
                      any custom tags).
                    </p>
                  </div>
                  {selectedTab === 'month' && (
                    <Button
                      type="button"
                      size="sm"
                      onClick={handleSaveTagBudgets}
                      disabled={upsertBudget.isPending || deleteBudget.isPending}
                    >
                      Save Tag Budgets
                    </Button>
                  )}
                </div>

                {tagErrorMessage ? (
                  <Alert variant="destructive">
                    <AlertTitle>Tag budget data unavailable</AlertTitle>
                    <AlertDescription>{tagErrorMessage}</AlertDescription>
                  </Alert>
                ) : null}

                {isTagLoading ? (
                  <BudgetingPageSkeleton />
                ) : (
                  <>
                    <BudgetSummaryCards
                      budget={tagSection.summary.budget}
                      spent={tagSection.summary.spent}
                      remaining={tagSection.summary.remaining}
                      utilizationPct={tagSection.summary.utilizationPct}
                      currency={tagSection.displayCurrency}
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
                          Tag Scope Budgets
                        </CardTitle>
                        <CardDescription>
                          Rows cover business tag budgets. Unbudgeted appears only when comparison
                          data finds spending without a matching budget tag.
                        </CardDescription>
                      </CardHeader>
                      <CardContent className="pt-0">
                        <BudgetScopeTable rows={tagSection.rows} />
                      </CardContent>
                    </Card>
                  </>
                )}
              </section>

              {/* ── Root Category Budgets ────────────────────────────────────── */}
              <section className="flex flex-col gap-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h2 className="text-lg font-medium tracking-tight text-zinc-900">
                      Root Category Budgets
                    </h2>
                    <p className="text-sm text-zinc-500">
                      Monthly spending targets by top-level expense category.
                    </p>
                  </div>
                  {selectedTab === 'month' && (
                    <Button
                      type="button"
                      size="sm"
                      onClick={handleSaveCategoryBudgets}
                      disabled={upsertBudget.isPending || deleteBudget.isPending}
                    >
                      Save Category Budgets
                    </Button>
                  )}
                </div>

                {categoryErrorMessage ? (
                  <Alert variant="destructive">
                    <AlertTitle>Category budget data unavailable</AlertTitle>
                    <AlertDescription>{categoryErrorMessage}</AlertDescription>
                  </Alert>
                ) : null}

                {isCategoryLoading ? (
                  <BudgetingPageSkeleton />
                ) : categorySection.budgetableCategories.length === 0 ? (
                  <Card className="border-zinc-200/70 shadow-none">
                    <CardContent className="py-8 text-center text-sm text-zinc-500">
                      No budgetable root expense categories found. Add expense categories to enable
                      category budgets.
                    </CardContent>
                  </Card>
                ) : (
                  <>
                    <BudgetSummaryCards
                      budget={categorySection.summary.budget}
                      spent={categorySection.summary.spent}
                      remaining={categorySection.summary.remaining}
                      utilizationPct={categorySection.summary.utilizationPct}
                      currency={categorySection.displayCurrency}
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
                          Category Scope Budgets
                        </CardTitle>
                        <CardDescription>
                          Rows cover root expense categories. Unbudgeted appears only when
                          comparison data finds spending without a matching category budget.
                        </CardDescription>
                      </CardHeader>
                      <CardContent className="pt-0">
                        <BudgetScopeTable rows={categorySection.rows} />
                      </CardContent>
                    </Card>
                  </>
                )}
              </section>
            </TabsContent>
          </Tabs>
        </div>
      </div>
    </div>
  )
}
