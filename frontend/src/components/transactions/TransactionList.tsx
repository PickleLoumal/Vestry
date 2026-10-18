import { useNavigationState } from '@/components/layout/NavigationState'
import { Button, workspaceAddButtonClassName } from '@/components/ui/Button'
import { FlowTrendKpiCard } from '@/components/ui/FlowTrendKpiCard'
import {
  OVERVIEW_KPI_GRID_CLASS_NAME,
  OverviewKpiCard,
  OverviewKpiValueRow,
} from '@/components/ui/OverviewKpiCard'
import { useCategories } from '@/features/categories/hooks'
import type { CategoryRecord, CategoryType } from '@/features/categories/types'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { toggleFilterSelection as toggleSelection } from '@/lib/filterSelection'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import {
  FilterMailIcon,
  MoneyReceive01Icon,
  MoneySend01Icon,
  PlusSignIcon,
  TransactionIcon,
  Wallet01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import NumberFlow, { type Format, NumberFlowGroup } from '@number-flow/react'
import { memo, useEffect, useMemo, useState } from 'react'
import { cn } from '../../lib/utils'
import { MoneyParts } from '../common/MoneyParts'
import { StatementTimeline } from '../timeline/StatementTimeline'
import { Popover, PopoverTrigger } from '../ui/popover'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuOption,
} from '../ui/vestry-selection-menu'
import { FilteredTransactionsEmpty } from './FilteredTransactionsEmpty'
import { type Period, PeriodSelector } from './PeriodSelector'
import { TransactionCard } from './TransactionCard'
import { TransactionDateRangeDialog } from './TransactionDateRangeDialog'
import { type TransactionFilterOperator, useTransactionSummary, useTransactionsList } from './api'
import { getComparisonSummaryParams, parseLocalYmd } from './periodRange'
import { type TransactionDateRange, transactionListView } from './transactionListView'
import type { TransactionResponse } from './types'
import { resolveBusinessTagOptions, useTransactionBusinessTags } from './useTransactionBusinessTags'

type MetricKind = 'expense' | 'income' | 'balance'

interface TransactionListProps {
  onEdit?: (transaction: TransactionResponse) => void
  onAddTransaction?: () => void
  activeTags?: string[]
  onTagsChange?: (tags: string[]) => void
  tagOperator?: TransactionFilterOperator
  /** Active category leaf ids from the page (repeatable URL filters). */
  categoryIds?: string[]
  onCategoryIdsChange?: (categoryIds: string[]) => void
  categoryOperator?: TransactionFilterOperator
  accountId?: string | null
  onAccountIdChange?: (accountId: string | null) => void
  dateRange?: TransactionDateRange
  onDateRangeChange?: (range: TransactionDateRange | undefined) => void
  className?: string
}

type FilterCascade = 'tag' | 'category' | 'account' | null

type CategoryFilterGroup = { parent: CategoryRecord; items: CategoryRecord[] }

type CategoryFilterModel = {
  groups: CategoryFilterGroup[]
  rootLeaves: CategoryRecord[]
}

/** Label row + All option above the category-type rows. */
const CATEGORY_CASCADE_HEADER_OFFSET_PX = 48
const CATEGORY_CASCADE_LABEL_OFFSET_PX = 20
const CATEGORY_CASCADE_ROW_HEIGHT_PX = 32
const CATEGORY_TYPES: Array<{ value: CategoryType; label: string }> = [
  { value: 'expense', label: 'Expense' },
  { value: 'income', label: 'Income' },
]

function compareCategoryLabels(a: CategoryRecord, b: CategoryRecord): number {
  const sortOrder =
    (a.sort_order ?? Number.MAX_SAFE_INTEGER) - (b.sort_order ?? Number.MAX_SAFE_INTEGER)
  if (sortOrder !== 0) return sortOrder
  return (a.full_path || a.name).localeCompare(b.full_path || b.name, 'zh-Hans')
}

function categoryFilterLabel(category: CategoryRecord | null | undefined): string {
  if (!category) return 'Unknown category'
  return category.name || category.full_path || 'Unknown category'
}

function selectionSummary(labels: string[]): string {
  if (labels.length === 0) return 'All'
  if (labels.length === 1) return labels[0]
  return `${labels.length} selected`
}

function buildCategoryFilterModel(categories: CategoryRecord[]): CategoryFilterModel {
  const categoryById = new Map(categories.map((category) => [category.id, category]))
  const groups = new Map<string, CategoryFilterGroup>()
  const rootLeaves: CategoryRecord[] = []

  for (const category of categories) {
    const parent = category.parent_id ? categoryById.get(category.parent_id) : null
    if (parent) {
      const group = groups.get(parent.id) ?? { parent, items: [] }
      group.items.push(category)
      groups.set(parent.id, group)
    } else if (category.is_leaf) {
      rootLeaves.push(category)
    } else {
      groups.set(category.id, groups.get(category.id) ?? { parent: category, items: [] })
    }
  }

  return {
    groups: Array.from(groups.values())
      .map((group) => ({
        ...group,
        items: group.items.sort(compareCategoryLabels),
      }))
      .sort((a, b) => compareCategoryLabels(a.parent, b.parent)),
    rootLeaves: rootLeaves.sort(compareCategoryLabels),
  }
}

interface GroupedTransactions {
  date: string
  /** "June 9" — statement-timeline date voice. */
  dateLabel: string
  /** "Monday" */
  weekday: string
  isToday: boolean
  transactions: TransactionResponse[]
  totalExpense: number
  totalIncome: number
}

const DELTA_PCT_FORMAT: Format = {
  style: 'percent',
  maximumFractionDigits: 1,
  minimumFractionDigits: 0,
  signDisplay: 'never',
}

const TRANSACTION_MONEY_OPTIONS = {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
} as const

const DELTA_TONE = {
  up: 'text-emerald-ink',
  down: 'text-rose-ink',
  neutral: 'text-subtle',
} as const

const SUMMARY_METRIC_ICONS: Record<MetricKind, IconSvgElement> = {
  expense: MoneySend01Icon,
  income: MoneyReceive01Icon,
  balance: Wallet01Icon,
}

function relChangeRatio(current: number, prior: number): number | null {
  if (prior === 0) {
    if (current === 0) return 0
    return null
  }
  return (current - prior) / prior
}

function metricDeltaUi(
  kind: MetricKind,
  current: number,
  prior: number
):
  | { mode: 'dash' }
  | { mode: 'flow'; sign: '+' | '-' | null; absRatio: number; tone: keyof typeof DELTA_TONE } {
  const r = relChangeRatio(current, prior)
  if (r === null) return { mode: 'dash' }
  if (Math.abs(r) < 1e-12) {
    return { mode: 'flow', sign: null, absRatio: 0, tone: 'neutral' }
  }
  const up = r > 0
  const sign = up ? ('+' as const) : ('-' as const)
  const absRatio = Math.abs(r)
  if (kind === 'expense') {
    return { mode: 'flow', sign, absRatio, tone: up ? 'down' : 'up' }
  }
  return { mode: 'flow', sign, absRatio, tone: up ? 'up' : 'down' }
}

/**
 * Overview-KPI metric: quiet overline label, semibold tabular number,
 * trend delta in small emerald/rose type underneath.
 */
function SummaryRowWithDelta({
  label,
  kind,
  current,
  prior,
  currency,
  mainClassName,
  summarySkeleton,
  showComparison,
  priorLoading,
  showDelta = true,
  trend,
  invertTrend = false,
}: {
  label: string
  kind: MetricKind
  current: number
  prior: number
  currency: string
  mainClassName: string
  summarySkeleton: boolean
  showComparison: boolean
  priorLoading: boolean
  showDelta?: boolean
  trend?: number[]
  invertTrend?: boolean
}) {
  const delta = showDelta ? metricDeltaUi(kind, current, prior) : null

  const change =
    showDelta && showComparison && delta != null ? (
      <div className="flex items-baseline gap-0.5 text-[11px]">
        {priorLoading ? (
          <span className="tabular-nums text-subtle">{'\u2026'}</span>
        ) : delta.mode === 'dash' ? (
          <span
            aria-label="No comparison"
            className="inline-block h-px w-2 self-center bg-surface-strong"
          />
        ) : (
          <>
            {delta.sign != null ? (
              <span className={cn('tabular-nums', DELTA_TONE[delta.tone])}>{delta.sign}</span>
            ) : null}
            <NumberFlow
              value={delta.absRatio}
              locales="en-HK"
              format={DELTA_PCT_FORMAT}
              animated={!summarySkeleton}
              className={cn('tabular-nums', DELTA_TONE[delta.tone])}
            />
          </>
        )}
      </div>
    ) : null

  const value = (
    <MoneyParts
      amount={current}
      currency={currency}
      options={TRANSACTION_MONEY_OPTIONS}
      sign={kind === 'balance' ? (current < 0 ? '−' : '+') : ''}
      animated={!summarySkeleton}
    />
  )
  const valueClassName = cn(mainClassName, summarySkeleton && 'animate-pulse text-disabled')

  return (
    <NumberFlowGroup>
      {trend ? (
        <FlowTrendKpiCard
          title={label}
          titleIcon={SUMMARY_METRIC_ICONS[kind]}
          value={value}
          change={change}
          trend={trend}
          invertTrend={invertTrend}
          valueClassName={valueClassName}
          data-transaction-summary-card={kind}
        />
      ) : (
        <OverviewKpiCard
          label={label}
          titleIcon={SUMMARY_METRIC_ICONS[kind]}
          data-transaction-summary-card={kind}
        >
          <OverviewKpiValueRow value={value} change={change} valueClassName={valueClassName} />
          <div className="min-h-4" aria-hidden />
        </OverviewKpiCard>
      )}
    </NumberFlowGroup>
  )
}

/** Matches backend `vestry.ledger.tag_query.TAG_QUERY_UNTAGGED`. */
export const TAG_FILTER_UNTAGGED = '__untagged__' as const

const STATIC_TAG_VIEW_PREFIX = [{ value: 'all', label: 'All' }] as const
const STATIC_TAG_VIEW_SUFFIX = [{ value: TAG_FILTER_UNTAGGED, label: '未分类' }] as const

function buildTagViewOptions(businessTags: string[]): { value: string; label: string }[] {
  return [
    ...STATIC_TAG_VIEW_PREFIX,
    ...businessTags.map((tag) => ({ value: tag, label: tag })),
    ...STATIC_TAG_VIEW_SUFFIX,
  ]
}

/**
 * Memoized: the page-level create/edit dialog toggles page state, and without
 * memo every open/close re-reconciles the whole journal (up to 500 rows) in
 * the same frame the dialog mounts. Handlers passed in must be stable.
 */
export const TransactionList = memo(function TransactionList({
  onEdit,
  onAddTransaction,
  activeTags,
  onTagsChange,
  tagOperator = 'any',
  categoryIds,
  onCategoryIdsChange,
  categoryOperator = 'any',
  accountId,
  onAccountIdChange,
  dateRange,
  onDateRangeChange,
  className,
}: TransactionListProps) {
  const [internalTags, setInternalTags] = useState<string[]>([])
  const [internalCategoryIds, setInternalCategoryIds] = useState<string[]>([])
  const [internalAccountId, setInternalAccountId] = useState<string | null>(null)
  const [storedPeriod, setPeriod] = useNavigationState<Period>('transactions:period', 'mtd')
  const [page, setPage] = useNavigationState('transactions:page', 1)
  const [storedStartDate, setCustomStartDate] = useNavigationState(
    'transactions:customStartDate',
    ''
  )
  const [storedEndDate, setCustomEndDate] = useNavigationState('transactions:customEndDate', '')
  const period = dateRange ? 'custom' : storedPeriod
  const customStartDate = dateRange?.start ?? storedStartDate
  const customEndDate = dateRange?.end ?? storedEndDate
  const [customPickerOpen, setCustomPickerOpen] = useState(false)
  const [filterPickerOpen, setFilterPickerOpen] = useState(false)
  const [filterCascade, setFilterCascade] = useState<FilterCascade>(null)
  const [categoryType, setCategoryType] = useState<CategoryType | null>(null)
  const [categoryGroupId, setCategoryGroupId] = useState<string | null>(null)
  const profileTimezone = useProfileTimezone()
  const { currency: reportingCurrency, isLoading: reportingCurrencyLoading } =
    useReportingCurrency()

  const selectedTags = activeTags ?? internalTags
  const selectedCategoryIds = categoryIds ?? internalCategoryIds
  const selectedAccountId = accountId === undefined ? internalAccountId : accountId
  const setSelectedAccountId = onAccountIdChange ?? setInternalAccountId
  const setSelectedTags = onTagsChange ?? setInternalTags
  const setSelectedCategoryIds = onCategoryIdsChange ?? setInternalCategoryIds

  const { data: businessTagsData } = useTransactionBusinessTags()
  const { data: categoriesData } = useCategories()
  const categoriesById = useMemo(
    () => new Map((categoriesData?.items ?? []).map((category) => [category.id, category])),
    [categoriesData?.items]
  )
  const { data: accountsResponse } = useListAccountsAccountsGet()
  const tagViewOptions = useMemo(
    () => buildTagViewOptions(resolveBusinessTagOptions(businessTagsData)),
    [businessTagsData]
  )
  const selectedTagLabels = selectedTags.map(
    (tag) => tagViewOptions.find((option) => option.value === tag)?.label ?? tag
  )
  const selectedTagLabel = selectionSummary(selectedTagLabels)
  const categoryFilterModel = useMemo(
    () => buildCategoryFilterModel(categoriesData?.items ?? []),
    [categoriesData?.items]
  )
  const selectedCategoryLabels = selectedCategoryIds.map((categoryId) =>
    categoryFilterLabel(
      (categoriesData?.items ?? []).find((category) => category.id === categoryId)
    )
  )
  const selectedCategoryLabel = selectionSummary(selectedCategoryLabels)
  const filtersActive =
    selectedTags.length > 0 || selectedCategoryIds.length > 0 || Boolean(selectedAccountId)
  const activeCategoryGroups = categoryType
    ? categoryFilterModel.groups.filter((group) => group.parent.type === categoryType)
    : []
  const activeCategoryRootLeaves = categoryType
    ? categoryFilterModel.rootLeaves.filter((category) => category.type === categoryType)
    : []
  const activeCategoryGroup =
    activeCategoryGroups.find((group) => group.parent.id === categoryGroupId) ?? null
  const accountsById = useMemo(
    () => new Map((accountsResponse?.data ?? []).map((account) => [account.id, account])),
    [accountsResponse]
  )
  const selectedAccountLabel = selectedAccountId
    ? (accountsById.get(selectedAccountId)?.name ?? 'Unknown account')
    : 'All'

  const handleFilterOpenChange = (next: boolean) => {
    setFilterPickerOpen(next)
    if (!next) {
      setFilterCascade(null)
      setCategoryType(null)
      setCategoryGroupId(null)
    }
  }

  const openFilterCascade = (next: FilterCascade) => {
    setFilterCascade((current) => {
      const resolved = current === next ? null : next
      if (resolved !== 'category') {
        setCategoryType(null)
        setCategoryGroupId(null)
      }
      return resolved
    })
  }

  const { startDate, endDate, isShortPeriod, limit, summaryParams, filterKey } = useMemo(
    () =>
      transactionListView({
        period,
        timezone: profileTimezone,
        customStartDate,
        customEndDate,
        accountId: selectedAccountId,
        tags: selectedTags,
        categoryIds: selectedCategoryIds,
        tagOperator,
        categoryOperator,
      }),
    [
      period,
      profileTimezone,
      customStartDate,
      customEndDate,
      selectedAccountId,
      selectedTags,
      selectedCategoryIds,
      tagOperator,
      categoryOperator,
    ]
  )
  const [previousFilterKey, setPreviousFilterKey] = useNavigationState(
    'transactions:filterKey',
    filterKey
  )
  const effectivePage = previousFilterKey === filterKey ? page : 1
  useEffect(() => {
    if (previousFilterKey === filterKey) return
    setPreviousFilterKey(filterKey)
    setPage(1)
  }, [filterKey, previousFilterKey, setPage, setPreviousFilterKey])

  const { data, isPending, isError, error, refetch } = useTransactionsList({
    ...summaryParams,
    page: effectivePage,
    limit,
  })
  const showListSkeleton = (isPending && data === undefined) || reportingCurrencyLoading

  const { data: summaryData, isPending: summaryPending } = useTransactionSummary(summaryParams)
  const summarySkeleton =
    (summaryPending && summaryData === undefined) || reportingCurrencyLoading || !reportingCurrency

  const comparisonSummaryParams = useMemo(
    () => getComparisonSummaryParams(startDate, endDate),
    [startDate, endDate]
  )
  const showComparison = comparisonSummaryParams !== null

  const { data: priorSummaryData, isPending: priorSummaryPending } = useTransactionSummary({
    accountId: selectedAccountId || undefined,
    ...(comparisonSummaryParams ?? {}),
    tag: selectedTags,
    categoryId: selectedCategoryIds,
    tagOperator,
    categoryOperator,
    enabled: showComparison,
  })
  const priorLoading = showComparison && priorSummaryPending && priorSummaryData === undefined
  const priorExpense = priorSummaryData?.expense ?? 0
  const priorIncome = priorSummaryData?.income ?? 0
  const priorBalance = priorSummaryData?.balance ?? 0

  const summary = summaryData ?? {
    income: 0,
    expense: 0,
    balance: 0,
    entries: 0,
    flow_buckets: [],
  }
  const incomeTrend = summary.flow_buckets.map((bucket) => bucket.income)
  const expenseTrend = summary.flow_buckets.map((bucket) => bucket.expense)
  const balanceTrend = summary.flow_buckets.map((bucket) => bucket.income - bucket.expense)
  const entriesTrend = summary.flow_buckets.map((bucket) => bucket.entries)
  const summaryCurrency = reportingCurrency ?? ''
  const entryCount = summaryData?.entries ?? data?.total ?? 0

  // Group transactions by date
  const groupedTransactions = useMemo<GroupedTransactions[]>(() => {
    if (!data?.transactions) return []

    const groups = new Map<string, TransactionResponse[]>()

    for (const tx of data.transactions) {
      const dateKey = tx.date
      if (!groups.has(dateKey)) {
        groups.set(dateKey, [])
      }
      groups.get(dateKey)!.push(tx)
    }

    // Sort by date descending
    const sortedDates = Array.from(groups.keys()).sort((a, b) => b.localeCompare(a))
    const todayKey = getLocalDateKey(new Date(), profileTimezone)

    return sortedDates.map((date) => {
      const txs = groups.get(date)!
      const totalExpense = txs
        .filter((tx) => tx.type === 'expense')
        .reduce((sum, tx) => sum + (tx.amount_base ?? tx.amount), 0)
      const totalIncome = txs
        .filter((tx) => tx.type === 'income')
        .reduce((sum, tx) => sum + (tx.amount_base ?? tx.amount), 0)

      const dateObj = parseLocalYmd(date)

      return {
        date,
        dateLabel: dateObj.toLocaleDateString('en-US', { month: 'long', day: 'numeric' }),
        weekday: dateObj.toLocaleDateString('en-US', { weekday: 'long' }),
        isToday: date === todayKey,
        transactions: txs,
        totalExpense,
        totalIncome,
      }
    })
  }, [data?.transactions, profileTimezone])

  const totalPages = data ? Math.ceil(data.total / limit) : 1
  const hasMore = page < totalPages

  return (
    <div className={cn('relative flex min-h-0 flex-1 flex-col font-sans', className)}>
      {/* Header — tag views, period control, KPI strip */}
      <div className="mb-10 flex shrink-0 flex-col gap-8">
        <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
          <PeriodSelector
            value={period}
            onChange={(next) => {
              onDateRangeChange?.(undefined)
              setPeriod(next)
            }}
            startDate={startDate}
            endDate={endDate}
            timezone={profileTimezone}
            onCustomRequest={() => {
              // Open without rewriting custom dates — dialog seeds from
              // `customStartDate || startDate`, avoiding an extra journal
              // list re-render before the picker paints.
              setCustomPickerOpen(true)
            }}
          />
          <div className="flex flex-wrap items-center gap-2 xl:justify-end">
            <Popover open={filterPickerOpen} onOpenChange={handleFilterOpenChange}>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  aria-label={`Filter${
                    filtersActive
                      ? ` by tag ${selectedTagLabel}${
                          selectedCategoryIds.length > 0
                            ? `, category ${selectedCategoryLabel}`
                            : ''
                        }${selectedAccountId ? `, account ${selectedAccountLabel}` : ''}`
                      : ''
                  }`}
                  title={
                    filtersActive
                      ? `Filter: ${selectedTagLabel}${
                          selectedCategoryIds.length > 0 ? ` · ${selectedCategoryLabel}` : ''
                        }${selectedAccountId ? ` · ${selectedAccountLabel}` : ''}`
                      : 'Filter'
                  }
                  className={cn(
                    'inline-flex h-7 w-7 items-center justify-center rounded-full border bg-background transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong',
                    filtersActive
                      ? 'border-border-strong text-foreground'
                      : 'border-border text-muted-foreground hover:bg-surface-soft hover:text-strong'
                  )}
                >
                  <HugeiconsIcon
                    icon={FilterMailIcon}
                    size={14}
                    strokeWidth={1.8}
                    className="shrink-0"
                    aria-hidden
                  />
                </button>
              </PopoverTrigger>
              <VestrySelectionMenuContent
                align="end"
                sideOffset={8}
                className="w-[200px] overflow-visible pt-1 pb-1"
              >
                <div className="relative flex flex-col">
                  <VestrySelectionMenuNavRow
                    label="Tag"
                    value={selectedTagLabel}
                    active={filterCascade === 'tag'}
                    onSelect={() => openFilterCascade('tag')}
                  />
                  <VestrySelectionMenuNavRow
                    label="Category"
                    value={selectedCategoryLabel}
                    active={filterCascade === 'category'}
                    onSelect={() => openFilterCascade('category')}
                  />
                  <VestrySelectionMenuNavRow
                    label="Account"
                    value={selectedAccountLabel}
                    active={filterCascade === 'account'}
                    onSelect={() => openFilterCascade('account')}
                  />

                  {filterCascade === 'account' ? (
                    <VestrySelectionMenuCascade side="right" style={{ top: 64 }}>
                      <VestrySelectionMenuLabel>Account</VestrySelectionMenuLabel>
                      <VestrySelectionMenuOption
                        label="All"
                        selected={!selectedAccountId}
                        onSelect={() => setSelectedAccountId(null)}
                      />
                      {(accountsResponse?.data ?? []).map((account) => (
                        <VestrySelectionMenuOption
                          key={account.id}
                          label={account.name}
                          selected={selectedAccountId === account.id}
                          onSelect={() => setSelectedAccountId(account.id)}
                        />
                      ))}
                    </VestrySelectionMenuCascade>
                  ) : null}

                  {filterCascade === 'tag' ? (
                    <VestrySelectionMenuCascade side="right" style={{ top: 0 }}>
                      <VestrySelectionMenuLabel>Tag</VestrySelectionMenuLabel>
                      {tagViewOptions.map((option) => (
                        <VestrySelectionMenuOption
                          key={option.value}
                          label={option.label}
                          selected={
                            option.value === 'all'
                              ? selectedTags.length === 0
                              : selectedTags.includes(option.value)
                          }
                          onSelect={() =>
                            setSelectedTags(
                              option.value === 'all'
                                ? []
                                : toggleSelection(selectedTags, option.value)
                            )
                          }
                        />
                      ))}
                    </VestrySelectionMenuCascade>
                  ) : null}

                  {filterCascade === 'category' ? (
                    <VestrySelectionMenuCascade
                      side="right"
                      style={{ top: 32 }}
                      reserveColumns={activeCategoryGroup ? 3 : categoryType ? 2 : 1}
                    >
                      <VestrySelectionMenuLabel>Category</VestrySelectionMenuLabel>
                      <VestrySelectionMenuOption
                        label="All"
                        selected={selectedCategoryIds.length === 0}
                        onSelect={() => {
                          setCategoryType(null)
                          setCategoryGroupId(null)
                          setSelectedCategoryIds([])
                        }}
                      />
                      {CATEGORY_TYPES.map((option) => {
                        const selectedCount = (categoriesData?.items ?? []).filter(
                          (category) =>
                            category.type === option.value &&
                            selectedCategoryIds.includes(category.id)
                        ).length
                        return (
                          <VestrySelectionMenuNavRow
                            key={option.value}
                            label={option.label}
                            value={selectedCount > 0 ? `${selectedCount} selected` : ''}
                            active={categoryType === option.value}
                            onSelect={() => {
                              setCategoryType((current) =>
                                current === option.value ? null : option.value
                              )
                              setCategoryGroupId(null)
                            }}
                          />
                        )
                      })}
                    </VestrySelectionMenuCascade>
                  ) : null}

                  {/* L3: parent categories within the selected Expense/Income branch. */}
                  {filterCascade === 'category' && categoryType ? (
                    <VestrySelectionMenuCascade
                      side="right"
                      stackIndex={1}
                      reserveColumns={activeCategoryGroup ? 3 : 2}
                      style={{
                        top:
                          32 +
                          CATEGORY_CASCADE_HEADER_OFFSET_PX +
                          Math.max(
                            0,
                            CATEGORY_TYPES.findIndex((option) => option.value === categoryType)
                          ) *
                            CATEGORY_CASCADE_ROW_HEIGHT_PX,
                      }}
                    >
                      <VestrySelectionMenuLabel>
                        {CATEGORY_TYPES.find((option) => option.value === categoryType)?.label}
                      </VestrySelectionMenuLabel>
                      {activeCategoryGroups.map((group) => {
                        const selectedCount = [group.parent, ...group.items].filter((item) =>
                          selectedCategoryIds.includes(item.id)
                        ).length
                        return (
                          <VestrySelectionMenuNavRow
                            key={group.parent.id}
                            label={group.parent.name || group.parent.full_path}
                            value={selectedCount > 0 ? `${selectedCount} selected` : ''}
                            active={categoryGroupId === group.parent.id}
                            onSelect={() =>
                              setCategoryGroupId((current) =>
                                current === group.parent.id ? null : group.parent.id
                              )
                            }
                          />
                        )
                      })}
                      {activeCategoryRootLeaves.map((category) => (
                        <VestrySelectionMenuOption
                          key={category.id}
                          label={category.name || category.full_path}
                          selected={selectedCategoryIds.includes(category.id)}
                          onSelect={() => {
                            setCategoryGroupId(null)
                            setSelectedCategoryIds(
                              toggleSelection(selectedCategoryIds, category.id)
                            )
                          }}
                        />
                      ))}
                    </VestrySelectionMenuCascade>
                  ) : null}

                  {/* L4: the parent itself plus any more specific child categories. */}
                  {filterCascade === 'category' && activeCategoryGroup ? (
                    <VestrySelectionMenuCascade
                      side="right"
                      stackIndex={2}
                      reserveColumns={3}
                      style={{
                        top:
                          32 +
                          CATEGORY_CASCADE_HEADER_OFFSET_PX +
                          Math.max(
                            0,
                            CATEGORY_TYPES.findIndex((option) => option.value === categoryType)
                          ) *
                            CATEGORY_CASCADE_ROW_HEIGHT_PX +
                          CATEGORY_CASCADE_LABEL_OFFSET_PX +
                          Math.max(
                            0,
                            activeCategoryGroups.findIndex(
                              (group) => group.parent.id === activeCategoryGroup.parent.id
                            )
                          ) *
                            CATEGORY_CASCADE_ROW_HEIGHT_PX,
                      }}
                    >
                      <VestrySelectionMenuLabel>
                        {activeCategoryGroup.parent.name || activeCategoryGroup.parent.full_path}
                      </VestrySelectionMenuLabel>
                      <VestrySelectionMenuOption
                        label={
                          activeCategoryGroup.parent.name || activeCategoryGroup.parent.full_path
                        }
                        selected={selectedCategoryIds.includes(activeCategoryGroup.parent.id)}
                        onSelect={() =>
                          setSelectedCategoryIds(
                            toggleSelection(selectedCategoryIds, activeCategoryGroup.parent.id)
                          )
                        }
                      />
                      {activeCategoryGroup.items.map((category) => (
                        <VestrySelectionMenuOption
                          key={category.id}
                          label={category.name || category.full_path}
                          selected={selectedCategoryIds.includes(category.id)}
                          onSelect={() =>
                            setSelectedCategoryIds(
                              toggleSelection(selectedCategoryIds, category.id)
                            )
                          }
                        />
                      ))}
                    </VestrySelectionMenuCascade>
                  ) : null}
                </div>
              </VestrySelectionMenuContent>
            </Popover>
            {onAddTransaction ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                aria-label="Add transaction"
                onClick={onAddTransaction}
                className={workspaceAddButtonClassName}
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={14}
                  strokeWidth={1.8}
                  className="shrink-0 text-muted-foreground"
                  aria-hidden
                />
                Add transaction
              </Button>
            ) : null}
          </div>
        </div>

        <TransactionDateRangeDialog
          open={customPickerOpen}
          onOpenChange={setCustomPickerOpen}
          startDate={customStartDate || startDate || ''}
          endDate={customEndDate || endDate || ''}
          onApply={(nextStartDate, nextEndDate) => {
            setCustomStartDate(nextStartDate)
            setCustomEndDate(nextEndDate)
            setPeriod('custom')
            onDateRangeChange?.({ start: nextStartDate, end: nextEndDate })
            setPage(1)
            setCustomPickerOpen(false)
          }}
        />

        <section aria-label="Transaction summary" className={OVERVIEW_KPI_GRID_CLASS_NAME}>
          <SummaryRowWithDelta
            label="Expenses"
            kind="expense"
            current={summary.expense}
            prior={priorExpense}
            currency={summaryCurrency}
            mainClassName="text-foreground"
            summarySkeleton={summarySkeleton}
            showComparison={showComparison}
            priorLoading={priorLoading}
            trend={expenseTrend}
            invertTrend
          />
          <SummaryRowWithDelta
            label="Income"
            kind="income"
            current={summary.income}
            prior={priorIncome}
            currency={summaryCurrency}
            mainClassName="text-foreground"
            summarySkeleton={summarySkeleton}
            showComparison={showComparison}
            priorLoading={priorLoading}
            trend={incomeTrend}
          />
          <SummaryRowWithDelta
            label="Balance"
            kind="balance"
            current={summary.balance}
            prior={priorBalance}
            currency={summaryCurrency}
            mainClassName="text-foreground"
            summarySkeleton={summarySkeleton}
            showComparison={showComparison}
            priorLoading={priorLoading}
            showDelta={false}
            trend={balanceTrend}
          />
          <FlowTrendKpiCard
            title="Entries"
            titleIcon={TransactionIcon}
            value={
              <NumberFlow
                value={entryCount}
                locales="en-HK"
                format={{ maximumFractionDigits: 0, minimumFractionDigits: 0 }}
                animated={!summarySkeleton}
                className="tabular-nums"
              />
            }
            trend={entriesTrend}
            valueClassName={cn('text-foreground', summarySkeleton && 'animate-pulse text-disabled')}
            data-transaction-summary-card="entries"
          />
        </section>
      </div>

      {/* Content Area — fills remaining column so empty states can sit mid-pane */}
      <div className="relative flex min-h-0 flex-1 flex-col">
        {/* Loading */}
        {showListSkeleton && (
          <div className="flex flex-1 flex-col items-center justify-center text-[13px] text-subtle">
            <span className="animate-pulse">Loading journal{'\u2026'}</span>
          </div>
        )}

        {/* Error */}
        {isError && (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 text-center">
            <p className="text-[13px] text-muted-foreground">
              {error?.message || 'Unable to load transactions'}
            </p>
            <button
              type="button"
              onClick={() => refetch()}
              className="border-b border-foreground pb-px text-[12px] font-medium text-strong transition-colors hover:text-foreground"
            >
              Retry
            </button>
          </div>
        )}

        {/* Empty */}
        {!showListSkeleton &&
          !isError &&
          groupedTransactions.length === 0 &&
          (filtersActive ? (
            <FilteredTransactionsEmpty />
          ) : (
            <div className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center">
              <HugeiconsIcon
                icon={TransactionIcon}
                size={20}
                strokeWidth={1.6}
                className="text-muted-foreground"
                aria-hidden
              />
              <p className="text-[13px] text-muted-foreground">No activity in this period.</p>
              {onAddTransaction ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  aria-label="Add transaction"
                  onClick={onAddTransaction}
                  className={workspaceAddButtonClassName}
                >
                  <HugeiconsIcon
                    icon={PlusSignIcon}
                    size={14}
                    strokeWidth={1.8}
                    className="shrink-0 text-muted-foreground"
                    aria-hidden
                  />
                  Add transaction
                </Button>
              ) : null}
            </div>
          ))}

        {/* List — statement-style day timeline: node, hairline rail, day header, rows */}
        {!showListSkeleton && !isError && groupedTransactions.length > 0 && (
          <>
            <StatementTimeline
              days={groupedTransactions.map((group) => ({
                key: group.date,
                dateLabel: group.dateLabel,
                weekday: group.weekday,
                isToday: group.isToday,
                count: group.transactions.length,
                summary: (
                  <div className="flex shrink-0 items-center gap-4 text-[12px] tabular-nums text-muted-foreground">
                    {group.totalIncome > 0 ? (
                      <MoneyParts
                        amount={group.totalIncome}
                        currency={summaryCurrency}
                        options={TRANSACTION_MONEY_OPTIONS}
                        sign="+"
                      />
                    ) : null}
                    {group.totalExpense > 0 ? (
                      <MoneyParts
                        amount={group.totalExpense}
                        currency={summaryCurrency}
                        options={TRANSACTION_MONEY_OPTIONS}
                        sign="−"
                      />
                    ) : null}
                  </div>
                ),
                children: (
                  <div className="flex flex-col">
                    {group.transactions.map((tx) => (
                      <TransactionCard
                        key={tx.id}
                        transaction={tx}
                        categoryIconKey={
                          tx.category_id ? categoriesById.get(tx.category_id)?.icon_key : undefined
                        }
                        accountsById={accountsById}
                        onEdit={onEdit}
                      />
                    ))}
                  </div>
                ),
              }))}
            />

            {/* Pagination - Only for longer periods */}
            {data && data.total > limit && !isShortPeriod && (
              <div className="mt-10 flex items-center justify-between border-t border-border-soft pt-5">
                <span className="text-[12px] tabular-nums text-subtle">
                  Page {page} of {totalPages}
                </span>
                <div className="flex gap-8 text-[12px] font-medium text-muted-foreground">
                  <button
                    type="button"
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    disabled={page === 1}
                    className="transition-colors hover:text-foreground disabled:cursor-not-allowed disabled:opacity-20"
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    onClick={() => setPage((p) => p + 1)}
                    disabled={!hasMore}
                    className="transition-colors hover:text-foreground disabled:cursor-not-allowed disabled:opacity-20"
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
})
