import {
  ArrowDown01Icon,
  ArrowDown02Icon,
  ArrowUp02Icon,
} from '@/components/common/sharpArrowIcons'
import { SETTINGS_PAGES, SETTINGS_FIELDS as fields } from '@/components/layout/settingsNavigation'
import { AiCostSummary, AiCurrencyProvider, AiMoney } from '@/components/settings/AiCost'
import { SettingsPage } from '@/components/settings/SettingsPage'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import { TokenActivity } from '@/components/settings/TokenActivity'
import { useAiReportingCurrency } from '@/components/settings/useAiReportingCurrency'
import { type Period, PeriodSelector } from '@/components/transactions/PeriodSelector'
import { TransactionDateRangeDialog } from '@/components/transactions/TransactionDateRangeDialog'
import { getPeriodDates } from '@/components/transactions/periodRange'
import {
  OVERVIEW_KPI_GRID_CLASS_NAME,
  OverviewKpiCard,
  OverviewKpiValueRow,
} from '@/components/ui/OverviewKpiCard'
import { VestryDataTable } from '@/components/ui/VestryDataTable'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { customFetch } from '@/shared/api'
import type {
  AiUsageTotals as TokenTotals,
  AiUsageDailyPoint as UsageDailyPoint,
  AiUsageMetricComparison as UsageMetricComparison,
  AiUsageRecentRow as UsageRecentRow,
  AiUsageRecentGroup as UsageRecentGroup,
  AiUsageResponse as UsageResponse,
} from '@/shared/api/generated/model'
import { AiBrain01Icon, Analytics01Icon, ApiIcon, RefreshIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { type ReactNode, useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

type UsagePageSize = 25 | 50 | 100 | 200

const PAGE_SIZES: UsagePageSize[] = [25, 50, 100, 200]
const DEFAULT_PAGE_SIZE: UsagePageSize = 100

function isUsagePageSize(value: unknown): value is UsagePageSize {
  return typeof value === 'number' && PAGE_SIZES.includes(value as UsagePageSize)
}

const EMPTY_TOTALS: TokenTotals = {
  requests: 0,
  cost_usd_ticks: 0,
  costed_requests: 0,
  actual_cost_usd_ticks: 0,
  estimated_cost_usd_ticks: 0,
  actual_cost_requests: 0,
  estimated_cost_requests: 0,
  missing_cost_requests: 0,
  input_tokens: 0,
  cached_input_tokens: 0,
  output_tokens: 0,
  reasoning_tokens: 0,
  total_tokens: 0,
  shadow_credit_microcredits: 0,
  shadow_cost_usd_ticks: 0,
  glm_credit_microcredits: 0,
  voyage_credit_microcredits: 0,
  deepseek_credit_microcredits: 0,
}

function compactNumber(value = 0): string {
  return new Intl.NumberFormat('en-US', {
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(value)
}

function fullNumber(value = 0): string {
  return new Intl.NumberFormat('en-US').format(value)
}

function totalTokens(totals: Pick<TokenTotals, 'total_tokens'>): number {
  return totals.total_tokens
}

export function formatShadowCredits(microcredits: number | null): string {
  if (microcredits == null || !Number.isFinite(microcredits)) return '—'
  if (microcredits === 0) return '0'
  const credits = microcredits / 1_000_000
  if (credits < 0.001) return '<0.001'
  if (credits < 10) return credits.toFixed(3)
  if (credits < 100) return credits.toFixed(2)
  return credits.toFixed(1)
}

function utcDateKey(date: Date): string {
  return date.toISOString().slice(0, 10)
}

export function fillUsageDays(
  points: UsageDailyPoint[],
  startDate: string | null,
  endDate: string | null = null
): UsageDailyPoint[] {
  if (points.length === 0) return []

  const byDate = new Map(points.map((point) => [point.date, point]))
  const firstDate = startDate ?? points[0]?.date
  if (!firstDate) return points

  const cursor = new Date(`${firstDate}T00:00:00Z`)
  const end = endDate
    ? new Date(`${endDate}T00:00:00Z`)
    : (() => {
        const today = new Date()
        today.setUTCHours(0, 0, 0, 0)
        return today
      })()
  if (Number.isNaN(cursor.getTime()) || Number.isNaN(end.getTime()) || cursor > end) {
    return points
  }

  const filled: UsageDailyPoint[] = []
  while (cursor <= end) {
    const date = utcDateKey(cursor)
    filled.push(
      byDate.get(date) ?? { date, ...EMPTY_TOTALS, cost_usd_ticks: 0, costed_requests: 0 }
    )
    cursor.setUTCDate(cursor.getUTCDate() + 1)
  }
  return filled
}

function shortDate(value: string): string {
  const date = new Date(`${value}T00:00:00Z`)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  })
}

function requestTime(value: string, timezone: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: timezone,
  })
}

export function formatUsageModelLabel(
  row: Pick<UsageRecentRow, 'model' | 'model_label' | 'reasoning_effort'>
): string {
  if (row.model_label?.trim()) return row.model_label
  if (row.reasoning_effort?.trim()) return `${row.model}-${row.reasoning_effort}`
  return row.model
}

export function usageShowingRange(
  page: number,
  pageSize: number,
  total: number
): { from: number; to: number } {
  if (total <= 0 || pageSize <= 0) return { from: 0, to: 0 }
  const from = (page - 1) * pageSize + 1
  const to = Math.min(page * pageSize, total)
  return { from, to }
}

/** Pagination counts groups; summary totals still count provider requests. */
export function resolveUsageRecentTotal(
  data: Pick<UsageResponse, 'recent_total' | 'recent'> | null | undefined
): number {
  if (!data) return 0
  return typeof data.recent_total === 'number' && Number.isFinite(data.recent_total)
    ? Math.max(0, data.recent_total)
    : (data.recent?.length ?? 0)
}

type UsageTooltipEntry = {
  dataKey?: string | number
  color?: string
  name?: string | number
  value?: string | number
  payload?: Partial<UsageDailyPoint>
}

type UsageTooltipProps = {
  active?: boolean
  payload?: readonly UsageTooltipEntry[]
  label?: unknown
}

export function UsageTooltip({ active, payload, label }: UsageTooltipProps) {
  if (!active || !payload?.length) return null
  const day = payload.find((entry) => entry.payload)?.payload
  return (
    <div className="min-w-44 rounded-xl border border-border bg-background/95 px-3 py-2.5 shadow-lg backdrop-blur">
      <p className="mb-2 text-xs font-medium text-strong">{shortDate(String(label))}</p>
      <div className="space-y-1.5">
        {payload.map((entry) => (
          <div
            key={String(entry.dataKey)}
            className="flex items-center justify-between gap-5 text-xs"
          >
            <span className="flex items-center gap-2 text-muted-foreground">
              <span
                className="size-2 rounded-sm"
                style={{ backgroundColor: entry.color ?? 'var(--muted-foreground)' }}
              />
              {entry.name}
            </span>
            <span className="font-medium tabular-nums text-strong">
              {compactNumber(Number(entry.value ?? 0))}
            </span>
          </div>
        ))}
        <div className="flex items-center justify-between gap-5 border-t border-border pt-1.5 text-xs">
          <span className="text-muted-foreground">Cost</span>
          <span className="font-medium tabular-nums text-strong">
            <AiCostSummary totals={day} />
          </span>
        </div>
      </div>
    </div>
  )
}

function UsageChart({ points }: { points: UsageDailyPoint[] }) {
  const data = useMemo(
    () =>
      points.map((point) => ({
        ...point,
        uncached_input_tokens: Math.max(0, point.input_tokens - point.cached_input_tokens),
      })),
    [points]
  )
  if (data.length === 0) {
    return (
      <div className="flex h-[300px] items-center justify-center border-y border-border-soft text-sm text-subtle">
        Usage will appear after the next AI request.
      </div>
    )
  }
  return (
    <div className="h-[320px] w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart
          accessibilityLayer
          data={data}
          margin={{ top: 16, right: 4, bottom: 4, left: -18 }}
        >
          <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
          <XAxis
            dataKey="date"
            axisLine={false}
            tickLine={false}
            tickFormatter={shortDate}
            minTickGap={26}
            tick={{ fill: 'var(--muted-foreground)', fontSize: 11 }}
          />
          <YAxis
            axisLine={false}
            tickLine={false}
            tickFormatter={compactNumber}
            tick={{ fill: 'var(--muted-foreground)', fontSize: 11 }}
          />
          <Tooltip cursor={{ fill: 'var(--muted)' }} content={<UsageTooltip />} />
          <Bar
            dataKey="uncached_input_tokens"
            name="Input"
            stackId="tokens"
            fill="var(--strong)"
            maxBarSize={34}
          />
          <Bar
            dataKey="cached_input_tokens"
            name="Cached input"
            stackId="tokens"
            fill="var(--muted-foreground)"
            maxBarSize={34}
          />
          <Bar
            dataKey="output_tokens"
            name="Output"
            stackId="tokens"
            fill="var(--border-strong)"
            maxBarSize={34}
          />
          <Bar
            dataKey="reasoning_tokens"
            name="Reasoning"
            stackId="tokens"
            fill="var(--border)"
            radius={[3, 3, 0, 0]}
            maxBarSize={34}
          />
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

function Stat({
  label,
  icon,
  value,
  comparison,
}: {
  label: string
  icon: IconSvgElement
  value: ReactNode
  comparison: UsageMetricComparison | undefined
}) {
  const change =
    comparison?.percent != null && comparison.direction != null ? (
      <span
        className="flex items-center gap-1 text-muted-foreground"
        aria-label={`${label} ${comparison.direction} ${comparison.percent.toFixed(1)} percent`}
      >
        {comparison.direction === 'up' ? (
          <HugeiconsIcon icon={ArrowUp02Icon} size={12} strokeWidth={1.7} aria-hidden />
        ) : comparison.direction === 'down' ? (
          <HugeiconsIcon icon={ArrowDown02Icon} size={12} strokeWidth={1.7} aria-hidden />
        ) : null}
        <span>{comparison.percent.toFixed(1)}%</span>
      </span>
    ) : null

  return (
    <OverviewKpiCard label={label} titleIcon={icon}>
      <OverviewKpiValueRow value={value} change={change} valueClassName="text-foreground" />
      <div className="min-h-4" aria-hidden />
    </OverviewKpiCard>
  )
}

function UsageRequestRow({
  request,
  timezone,
  modelContent,
  detail = false,
  missingCosts = 0,
}: {
  request: UsageRecentRow | UsageRecentGroup
  timezone: string
  modelContent?: ReactNode
  detail?: boolean
  missingCosts?: number
}) {
  const modelLabel = formatUsageModelLabel(request)
  return (
    <tr>
      <td
        className="whitespace-nowrap text-subtle"
        title={new Date(request.created_at).toLocaleString('en-US', { timeZone: timezone })}
      >
        <span className={detail ? 'pl-5' : undefined}>
          {requestTime(request.created_at, timezone)}
        </span>
      </td>
      <td title={`${request.provider} · ${modelLabel}`}>
        <div className={detail ? 'pl-5' : undefined}>
          {modelContent ?? <span className="block truncate">{modelLabel}</span>}
        </div>
      </td>
      <td
        className="whitespace-nowrap text-right tabular-nums"
        title={`${fullNumber(request.input_tokens)} input · ${fullNumber(request.cached_input_tokens)} cached · ${fullNumber(request.output_tokens)} output · ${fullNumber(request.reasoning_tokens)} reasoning`}
      >
        {compactNumber(request.total_tokens)}
      </td>
      <td className="whitespace-nowrap text-right tabular-nums">
        <span title={missingCosts ? `Partial total: ${missingCosts} unpriced` : undefined}>
          <AiMoney
            usd={request.cost_usd_ticks == null ? null : request.cost_usd_ticks / 10_000_000_000}
          />
          {missingCosts > 0 && request.cost_usd_ticks != null ? (
            <span aria-label={`${missingCosts} unpriced requests`}>*</span>
          ) : null}
        </span>
      </td>
    </tr>
  )
}

function UsageRequestGroup({ group, timezone }: { group: UsageRecentGroup; timezone: string }) {
  const [expanded, setExpanded] = useState(false)
  const modelLabel = formatUsageModelLabel(group)
  return (
    <>
      <UsageRequestRow
        request={group}
        timezone={timezone}
        missingCosts={group.missing_cost_requests}
        modelContent={
          group.request_count > 1 ? (
            <button
              type="button"
              className="flex w-full min-w-0 items-center gap-2 rounded text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              aria-expanded={expanded}
              aria-label={`${expanded ? 'Collapse' : 'Expand'} ${group.request_count} requests for ${modelLabel}`}
              onClick={() => setExpanded((value) => !value)}
            >
              <span className="truncate">{modelLabel}</span>
              <span className="shrink-0 text-muted-foreground">×{group.request_count}</span>
            </button>
          ) : undefined
        }
      />
      {expanded
        ? group.requests.map((request) => (
            <UsageRequestRow key={request.id} request={request} timezone={timezone} detail />
          ))
        : null}
    </>
  )
}

export function AiUsagePage() {
  const conversion = useAiReportingCurrency()
  const { me } = useUserAuth()
  const timezone = useProfileTimezone()
  const [searchParams] = useSearchParams()
  const linkedStart = searchParams.get('start_date') ?? ''
  const linkedEnd = searchParams.get('end_date') ?? ''
  const [period, setPeriod] = useState<Period>(linkedStart && linkedEnd ? 'custom' : '30d')
  const [customStartDate, setCustomStartDate] = useState(linkedStart)
  const [customEndDate, setCustomEndDate] = useState(linkedEnd)
  const [customPickerOpen, setCustomPickerOpen] = useState(false)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState<UsagePageSize>(DEFAULT_PAGE_SIZE)
  const [rowsMenuOpen, setRowsMenuOpen] = useState(false)

  useEffect(() => {
    setPeriod(linkedStart && linkedEnd ? 'custom' : '30d')
    setCustomStartDate(linkedStart)
    setCustomEndDate(linkedEnd)
    setPage(1)
  }, [linkedStart, linkedEnd])

  const periodDates = useMemo(() => getPeriodDates(period, timezone), [period, timezone])
  const startDate = period === 'custom' ? customStartDate : periodDates?.start
  const endDate = period === 'custom' ? customEndDate : periodDates?.end
  const dateRangeReady = Boolean(startDate && endDate)

  const query = useQuery({
    queryKey: ['ai-usage', 'analytics', me?.id, timezone, startDate, endDate, page, pageSize],
    enabled: Boolean(me?.id && dateRangeReady),
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({
        start_date: startDate!,
        end_date: endDate!,
        page: String(page),
        page_size: String(pageSize),
      })
      return customFetch<UsageResponse>(`/ai/usage?${params}`, {}, signal)
    },
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === me?.id ? keepPreviousData(previous) : undefined,
    staleTime: 60_000,
  })
  const data = query.data ?? null
  const isLoading = query.isPending
  const error = query.isError ? 'Analytics could not be loaded.' : null
  useEffect(() => {
    if (!data || query.isPlaceholderData) return
    if (data.page != null && data.page !== page) setPage(data.page)
    if (isUsagePageSize(data.page_size) && data.page_size !== pageSize) setPageSize(data.page_size)
  }, [data, page, pageSize, query.isPlaceholderData])

  const totals = data?.totals ?? EMPTY_TOTALS
  const tokenTotal = totalTokens(totals)
  // Chart bounds follow the loaded response, not the in-flight picker range,
  // so the x-axis does not collapse/expand before the matching series arrives.
  const chartStartDate = data?.start_date ?? startDate ?? null
  const chartEndDate = data?.end_date ?? endDate ?? null
  const dailyPoints = useMemo(
    () => fillUsageDays(data?.daily ?? [], chartStartDate, chartEndDate),
    [data?.daily, chartStartDate, chartEndDate]
  )
  const recentTotal = resolveUsageRecentTotal(data)
  const showing = usageShowingRange(page, pageSize, recentTotal)
  const totalPages = Math.max(1, Math.ceil(recentTotal / pageSize) || 1)

  return (
    <AiCurrencyProvider value={conversion}>
      <SettingsPage title={SETTINGS_PAGES.usage.text}>
        <TokenActivity />
        <PeriodSelector
          value={period}
          onChange={(next) => {
            setPage(1)
            setPeriod(next)
          }}
          onCustomRequest={() => setCustomPickerOpen(true)}
          startDate={startDate}
          endDate={endDate}
          timezone={timezone}
          aria-label="Analytics date range"
        />

        <TransactionDateRangeDialog
          open={customPickerOpen}
          onOpenChange={setCustomPickerOpen}
          startDate={customStartDate || startDate || ''}
          endDate={customEndDate || endDate || ''}
          onApply={(nextStart, nextEnd) => {
            setCustomStartDate(nextStart)
            setCustomEndDate(nextEnd)
            setPeriod('custom')
            setPage(1)
            setCustomPickerOpen(false)
          }}
        />

        {error ? (
          <div className="mb-6 flex items-center justify-between border-y border-red-edge py-3 text-sm text-red-ink">
            <span>{error}</span>
            <button
              type="button"
              onClick={() => void query.refetch()}
              className="flex items-center gap-1.5 font-medium text-red-ink"
            >
              <HugeiconsIcon icon={RefreshIcon} size={14} strokeWidth={1.6} />
              Retry
            </button>
          </div>
        ) : null}

        {isLoading && data === null ? (
          <div className="space-y-8">
            <div className={OVERVIEW_KPI_GRID_CLASS_NAME}>
              {[0, 1, 2, 3].map((index) => (
                <OverviewKpiCard key={index} label={<Skeleton className="h-3 w-20" />}>
                  <Skeleton className="h-7 w-24" />
                  <div className="min-h-4" aria-hidden />
                </OverviewKpiCard>
              ))}
            </div>
            <Skeleton className="h-[320px] w-full rounded-xl" />
          </div>
        ) : (
          <>
            <section aria-label="Analytics summary" className="grid gap-4 sm:grid-cols-3">
              <Stat
                label="Requests"
                icon={ApiIcon}
                value={compactNumber(totals.requests)}
                comparison={data?.comparison.requests}
              />
              <Stat
                label="Total tokens"
                icon={AiBrain01Icon}
                value={compactNumber(tokenTotal)}
                comparison={data?.comparison.total_tokens}
              />
              <Stat
                label="Provider cost"
                icon={Analytics01Icon}
                value={<AiCostSummary totals={data?.totals} />}
                comparison={undefined}
              />
            </section>

            <section id={fields.activity.id} tabIndex={-1} className="settings-target space-y-3">
              <div className="mb-2 flex flex-wrap items-end justify-between gap-3">
                <SettingsSectionTitle>{fields.activity.text}</SettingsSectionTitle>
                <div className="flex flex-wrap items-center gap-3 text-[11px] text-subtle">
                  {[
                    ['var(--strong)', 'Input'],
                    ['var(--muted-foreground)', 'Cached'],
                    ['var(--border-strong)', 'Output'],
                    ['var(--border)', 'Reasoning'],
                  ].map(([color, label]) => (
                    <span key={label} className="flex items-center gap-1.5">
                      <span className="size-2 rounded-sm" style={{ backgroundColor: color }} />
                      {label}
                    </span>
                  ))}
                </div>
              </div>
              <UsageChart points={dailyPoints} />
            </section>

            <section id={fields.requests.id} tabIndex={-1} className="settings-target space-y-3">
              <SettingsSectionTitle>{fields.requests.text}</SettingsSectionTitle>
              {(data?.recent.length ?? 0) === 0 ? (
                <div className="mt-5 flex min-h-32 items-center justify-center rounded-2xl border border-border/80 px-6 text-center text-sm text-subtle">
                  No requests in this range.
                </div>
              ) : (
                <>
                  <VestryDataTable shellClassName="mt-5" className="min-w-[760px]">
                    <thead className="bg-muted text-xs font-normal text-subtle">
                      <tr>
                        <th className="w-40 px-4 py-2.5 font-normal">Date</th>
                        <th className="px-4 py-2.5 font-normal">Model</th>
                        <th className="w-28 px-4 py-2.5 text-right font-normal">Tokens</th>
                        <th className="w-28 px-4 py-2.5 text-right font-normal">Cost</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border-soft border-t border-border-soft font-normal">
                      {data?.recent.map((group) => (
                        <UsageRequestGroup key={group.id} group={group} timezone={timezone} />
                      ))}
                    </tbody>
                  </VestryDataTable>
                  {recentTotal > 0 ? (
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                      <div className="flex flex-wrap items-center gap-3">
                        <Popover open={rowsMenuOpen} onOpenChange={setRowsMenuOpen}>
                          <PopoverTrigger asChild>
                            <button
                              type="button"
                              aria-label={`Rows per page: ${pageSize}`}
                              className="inline-flex h-7 items-center gap-1.5 rounded-[8px] border border-border bg-background px-2.5 text-[12px] font-medium text-strong transition-colors hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
                            >
                              <span className="tabular-nums">Rows: {pageSize}</span>
                              <HugeiconsIcon
                                icon={ArrowDown01Icon}
                                size={13}
                                strokeWidth={1.7}
                                className="shrink-0 text-subtle"
                                aria-hidden
                              />
                            </button>
                          </PopoverTrigger>
                          <VestrySelectionMenuContent align="start" className="w-[120px]">
                            <VestrySelectionMenuLabel>Rows</VestrySelectionMenuLabel>
                            {PAGE_SIZES.map((size) => (
                              <VestrySelectionMenuOption
                                key={size}
                                label={String(size)}
                                selected={size === pageSize}
                                onSelect={() => {
                                  setPage(1)
                                  setPageSize(size)
                                  setRowsMenuOpen(false)
                                }}
                              />
                            ))}
                          </VestrySelectionMenuContent>
                        </Popover>
                        <p className="text-xs tabular-nums text-muted-foreground">
                          Showing {fullNumber(showing.from)}-{fullNumber(showing.to)} of{' '}
                          {fullNumber(recentTotal)} groups
                        </p>
                      </div>
                      <div className="ml-auto flex items-center gap-1.5">
                        <p
                          className="mr-1 whitespace-nowrap text-[12px] font-medium tabular-nums text-strong"
                          aria-live="polite"
                        >
                          Page {page} of {totalPages}
                        </p>
                        <button
                          type="button"
                          aria-label="Previous page"
                          disabled={page <= 1}
                          onClick={() => setPage((current) => Math.max(1, current - 1))}
                          className="inline-flex h-7 items-center rounded-[8px] border border-border bg-background px-2.5 text-[12px] font-medium text-strong transition-colors hover:bg-surface-soft disabled:cursor-not-allowed disabled:opacity-40"
                        >
                          Previous
                        </button>
                        <button
                          type="button"
                          aria-label="Next page"
                          disabled={page >= totalPages}
                          onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                          className="inline-flex h-7 items-center rounded-[8px] border border-border bg-background px-2.5 text-[12px] font-medium text-strong transition-colors hover:bg-surface-soft disabled:cursor-not-allowed disabled:opacity-40"
                        >
                          Next
                        </button>
                      </div>
                    </div>
                  ) : null}
                </>
              )}
            </section>
          </>
        )}
      </SettingsPage>
    </AiCurrencyProvider>
  )
}
