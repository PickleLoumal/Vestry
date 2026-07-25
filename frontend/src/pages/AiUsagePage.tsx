import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { type Period, PeriodSelector } from '@/components/transactions/PeriodSelector'
import { TransactionDateRangeDialog } from '@/components/transactions/TransactionDateRangeDialog'
import { getPeriodDates } from '@/components/transactions/periodRange'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { customFetch } from '@/shared/api'
import { Analytics01Icon, RefreshIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

type UsagePageSize = 25 | 50 | 100 | 200

type TokenTotals = {
  requests: number
  input_tokens: number
  cached_input_tokens: number
  output_tokens: number
  reasoning_tokens: number
  total_tokens: number
  shadow_credit_microcredits: number
  shadow_cost_usd_ticks: number
  glm_credit_microcredits: number
  voyage_credit_microcredits: number
  deepseek_credit_microcredits: number
}

type UsageDailyPoint = TokenTotals & { date: string }

type UsageRecentRow = Omit<TokenTotals, 'requests'> & {
  id: string
  created_at: string
  scenario: string
  provider: string
  provider_request_id: string | null
  model: string
  model_label: string
  reasoning_effort: string | null
  cost_usd_ticks: number | null
  cost_source: 'actual' | 'estimated' | null
  duration_ms: number | null
  run_id: string | null
  session_id: string | null
  credit_receipt_id: string | null
  credit_microcredits: number | null
  usage_kind: 'inference' | 'embedding' | null
  input_type: 'query' | 'document' | null
  credit_pricing_version: string | null
  provider_pricing_version: string | null
  billing_scope: 'user' | 'platform' | null
}

type UsageResponse = {
  range: string | null
  start_date: string | null
  end_date: string | null
  totals: TokenTotals
  daily: UsageDailyPoint[]
  recent: UsageRecentRow[]
  recent_total: number
  page: number
  page_size: UsagePageSize
}

const PAGE_SIZES: UsagePageSize[] = [25, 50, 100, 200]
const DEFAULT_PAGE_SIZE: UsagePageSize = 100

function isUsagePageSize(value: unknown): value is UsagePageSize {
  return typeof value === 'number' && PAGE_SIZES.includes(value as UsagePageSize)
}

const FEATURE_NAMES = new Map([
  ['chat', 'Chat'],
  ['skill_discovery', 'Skill discovery'],
  ['transaction_suggestions', 'Transaction suggestions'],
  ['transaction_parse', 'Transaction parsing'],
  ['session_title', 'Session titles'],
  ['context_compaction', 'Context compaction'],
  ['attribution_evaluator', 'Attribution evaluator'],
  ['memory_extractor', 'Memory extraction'],
  ['voyage_embedding', 'Voyage embedding'],
  ['csv_import', 'CSV import AI'],
  ['scout', 'Scout research'],
  ['onboarding', 'Onboarding'],
  ['automations', 'Automations'],
  ['other', 'Other'],
])

const EMPTY_TOTALS: TokenTotals = {
  requests: 0,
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

function compactNumber(value: number): string {
  return new Intl.NumberFormat('en-US', {
    notation: value >= 10_000 ? 'compact' : 'standard',
    maximumFractionDigits: value >= 10_000 ? 1 : 0,
  }).format(value)
}

function fullNumber(value: number): string {
  return new Intl.NumberFormat('en-US').format(value)
}

function totalTokens(totals: Omit<TokenTotals, 'requests'>): number {
  return totals.total_tokens
}

export function formatUsageCost(
  costUsdTicks: number | null,
  source: UsageRecentRow['cost_source']
): string {
  if (costUsdTicks == null || !Number.isFinite(costUsdTicks)) return '—'
  if (costUsdTicks === 0) return 'Free'
  const usd = costUsdTicks / 10_000_000_000
  const prefix = source === 'estimated' ? '~' : ''
  if (usd < 0.0001) return `${prefix}$${usd.toFixed(6)}`
  if (usd < 0.01) return `${prefix}$${usd.toFixed(4)}`
  return `${prefix}$${usd.toFixed(2)}`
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

export function formatUsageTableValue(value: string): string {
  return value === '—' ? 'Free' : value
}

function formatShadowCost(costUsdTicks: number): string {
  return formatUsageCost(costUsdTicks, 'actual')
}

function usageTypeLabel(request: UsageRecentRow): string {
  if (request.usage_kind === 'embedding') {
    return request.input_type === 'query' ? 'Query embedding' : 'Document embedding'
  }
  if (request.usage_kind === 'inference') return 'Inference'
  return 'Unreceipted'
}

function usageCostTitle(request: UsageRecentRow): string {
  if (request.cost_usd_ticks == null) return 'No usage cost charged'
  if (request.cost_source === 'actual') return 'Exact provider-reported cost'
  return 'Estimated from published on-demand token rates'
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
    filled.push(byDate.get(date) ?? { date, ...EMPTY_TOTALS })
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

/** Prefer explicit page total; fall back to aggregate request count. */
export function resolveUsageRecentTotal(
  data: Pick<UsageResponse, 'recent_total' | 'totals' | 'recent'> | null | undefined
): number {
  if (!data) return 0
  const fromRecent =
    typeof data.recent_total === 'number' && Number.isFinite(data.recent_total)
      ? data.recent_total
      : 0
  const fromTotals =
    typeof data.totals?.requests === 'number' && Number.isFinite(data.totals.requests)
      ? data.totals.requests
      : 0
  // Visible page length is a last-resort floor when the server omits totals.
  return Math.max(fromRecent, fromTotals, data.recent?.length ?? 0)
}

type UsageTooltipEntry = {
  dataKey?: string | number
  color?: string
  name?: string | number
  value?: string | number
}

type UsageTooltipProps = {
  active?: boolean
  payload?: readonly UsageTooltipEntry[]
  label?: unknown
}

function UsageTooltip({ active, payload, label }: UsageTooltipProps) {
  if (!active || !payload?.length) return null
  return (
    <div className="min-w-44 rounded-xl border border-zinc-200 bg-white/95 px-3 py-2.5 shadow-lg backdrop-blur">
      <p className="mb-2 text-xs font-medium text-zinc-700">{shortDate(String(label))}</p>
      <div className="space-y-1.5">
        {payload.map((entry) => (
          <div
            key={String(entry.dataKey)}
            className="flex items-center justify-between gap-5 text-xs"
          >
            <span className="flex items-center gap-2 text-zinc-500">
              <span
                className="size-2 rounded-sm"
                style={{ backgroundColor: entry.color ?? '#a1a1aa' }}
              />
              {entry.name}
            </span>
            <span className="font-medium tabular-nums text-zinc-800">
              {fullNumber(Number(entry.value ?? 0))}
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}

function UsageChart({ points }: { points: UsageDailyPoint[] }) {
  const data = points.map((point) => ({
    ...point,
    uncached_input_tokens: Math.max(0, point.input_tokens - point.cached_input_tokens),
  }))
  if (data.length === 0) {
    return (
      <div className="flex h-[300px] items-center justify-center border-y border-zinc-100 text-sm text-zinc-400">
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
          <CartesianGrid vertical={false} stroke="#f1f1f3" />
          <XAxis
            dataKey="date"
            axisLine={false}
            tickLine={false}
            tickFormatter={shortDate}
            minTickGap={26}
            tick={{ fill: '#a1a1aa', fontSize: 11 }}
          />
          <YAxis
            axisLine={false}
            tickLine={false}
            tickFormatter={compactNumber}
            tick={{ fill: '#a1a1aa', fontSize: 11 }}
          />
          <Tooltip cursor={{ fill: '#f7f7f8' }} content={<UsageTooltip />} />
          <Bar
            dataKey="uncached_input_tokens"
            name="Input"
            stackId="tokens"
            fill="#52525b"
            maxBarSize={34}
          />
          <Bar
            dataKey="cached_input_tokens"
            name="Cached input"
            stackId="tokens"
            fill="#a1a1aa"
            maxBarSize={34}
          />
          <Bar
            dataKey="output_tokens"
            name="Output"
            stackId="tokens"
            fill="#d4d4d8"
            maxBarSize={34}
          />
          <Bar
            dataKey="reasoning_tokens"
            name="Reasoning"
            stackId="tokens"
            fill="#e4e4e7"
            radius={[3, 3, 0, 0]}
            maxBarSize={34}
          />
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

function Stat({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="min-w-0 px-5 py-5 first:pl-0 last:pr-0">
      <p className="text-xs font-medium text-zinc-400">{label}</p>
      <p className="mt-2 text-2xl font-medium tracking-[-0.04em] tabular-nums text-zinc-900">
        {value}
      </p>
      <p className="mt-1 truncate text-xs text-zinc-400">{note}</p>
    </div>
  )
}

export function AiUsagePage() {
  const timezone = useProfileTimezone()
  const [period, setPeriod] = useState<Period>('30d')
  const [customStartDate, setCustomStartDate] = useState('')
  const [customEndDate, setCustomEndDate] = useState('')
  const [customPickerOpen, setCustomPickerOpen] = useState(false)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState<UsagePageSize>(DEFAULT_PAGE_SIZE)
  const [rowsMenuOpen, setRowsMenuOpen] = useState(false)
  const [data, setData] = useState<UsageResponse | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  const periodDates = useMemo(() => getPeriodDates(period, timezone), [period, timezone])
  const startDate = period === 'custom' ? customStartDate : periodDates?.start
  const endDate = period === 'custom' ? customEndDate : periodDates?.end
  const dateRangeReady = Boolean(startDate && endDate)

  useEffect(() => {
    if (!dateRangeReady || !startDate || !endDate) return
    const controller = new AbortController()
    // Keep prior KPIs/chart/table mounted while refetching (stale-while-revalidate)
    // so PeriodSelector changes do not flash the whole page to skeletons.
    setIsLoading(true)
    const params = new URLSearchParams({
      start_date: startDate,
      end_date: endDate,
      page: String(page),
      page_size: String(pageSize),
    })
    void customFetch<UsageResponse>(`/ai/usage?${params.toString()}`, {}, controller.signal)
      .then((response) => {
        setData(response)
        setError(null)
        if (typeof response.page === 'number' && response.page !== page) {
          setPage(response.page)
        }
        if (isUsagePageSize(response.page_size) && response.page_size !== pageSize) {
          setPageSize(response.page_size)
        }
      })
      .catch((loadError) => {
        if (controller.signal.aborted) return
        console.error('Failed to load AI usage:', loadError)
        setError('AI usage could not be loaded.')
      })
      .finally(() => {
        if (!controller.signal.aborted) setIsLoading(false)
      })
    return () => controller.abort()
  }, [startDate, endDate, dateRangeReady, page, pageSize, reloadKey])

  const totals = data?.totals ?? EMPTY_TOTALS
  const tokenTotal = totalTokens(totals)
  // Chart bounds follow the loaded response, not the in-flight picker range,
  // so the x-axis does not collapse/expand before the matching series arrives.
  const dailyPoints = useMemo(
    () =>
      fillUsageDays(
        data?.daily ?? [],
        data?.start_date ?? startDate ?? null,
        data?.end_date ?? endDate ?? null
      ),
    [data?.daily, data?.start_date, data?.end_date, startDate, endDate]
  )
  const recentTotal = resolveUsageRecentTotal(data)
  const showing = usageShowingRange(page, pageSize, recentTotal)
  const totalPages = Math.max(1, Math.ceil(recentTotal / pageSize) || 1)

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-white font-sans text-zinc-900">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'AI usage', icon: Analytics01Icon }]} />

      <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-20 pt-10 lg:px-16 lg:pt-12">
        <div className="mx-auto w-full max-w-4xl">
          <header className="mb-8">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">AI usage</h1>
            <p className="mt-2 text-sm leading-6 text-zinc-500">
              Token activity across chat, background intelligence, imports, research, and
              automations.
            </p>
            <div className="mt-5">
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
                aria-label="AI usage date range"
              />
            </div>
          </header>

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
            <div className="mb-6 flex items-center justify-between border-y border-red-100 py-3 text-sm text-red-600">
              <span>{error}</span>
              <button
                type="button"
                onClick={() => setReloadKey((value) => value + 1)}
                className="flex items-center gap-1.5 font-medium text-red-700"
              >
                <HugeiconsIcon icon={RefreshIcon} size={14} strokeWidth={1.6} />
                Retry
              </button>
            </div>
          ) : null}

          {isLoading && data === null ? (
            <div className="space-y-8">
              <div className="grid grid-cols-2 border-y border-zinc-100 md:grid-cols-4">
                {[0, 1, 2, 3].map((index) => (
                  <div key={index} className="px-5 py-5 first:pl-0">
                    <Skeleton className="h-3 w-20" />
                    <Skeleton className="mt-3 h-7 w-24" />
                  </div>
                ))}
              </div>
              <Skeleton className="h-[320px] w-full rounded-xl" />
            </div>
          ) : (
            <>
              <section className="grid grid-cols-2 border-y border-zinc-100 md:grid-cols-4">
                <Stat
                  label="Requests"
                  value={fullNumber(totals.requests)}
                  note="Successful calls"
                />
                <Stat
                  label="Total tokens"
                  value={compactNumber(tokenTotal)}
                  note={fullNumber(tokenTotal)}
                />
                <Stat
                  label="Shadow credits"
                  value={formatShadowCredits(totals.shadow_credit_microcredits)}
                  note="1 Credit = $0.0025 · not deducted"
                />
                <Stat
                  label="Provider cost"
                  value={formatShadowCost(totals.shadow_cost_usd_ticks)}
                  note={`${formatShadowCredits(totals.glm_credit_microcredits)} GLM · ${formatShadowCredits(totals.voyage_credit_microcredits)} Voyage · ${formatShadowCredits(totals.deepseek_credit_microcredits)} DeepSeek`}
                />
              </section>

              <section className="mt-10">
                <div className="mb-2 flex flex-wrap items-end justify-between gap-3">
                  <div>
                    <h2 className="text-base font-medium tracking-[-0.02em]">Token activity</h2>
                    <p className="mt-1 text-xs leading-5 text-zinc-400">
                      Input includes cached input; the stacked chart separates cache hits.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-3 text-[11px] text-zinc-400">
                    {[
                      ['#52525b', 'Input'],
                      ['#a1a1aa', 'Cached'],
                      ['#d4d4d8', 'Output'],
                      ['#e4e4e7', 'Reasoning'],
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

              <section className="mt-12">
                <h2 className="text-base font-medium tracking-[-0.02em]">Recent requests</h2>
                {(data?.recent.length ?? 0) === 0 ? (
                  <div className="mt-5 flex min-h-32 items-center justify-center rounded-2xl border border-zinc-200/80 px-6 text-center text-sm text-zinc-400">
                    No requests in this range. Usage is collected from this release onward.
                  </div>
                ) : (
                  <>
                    <div className="mt-5 overflow-x-auto rounded-2xl border border-zinc-200/80 bg-white">
                      <table className="w-full min-w-[960px] table-fixed text-left text-xs font-normal">
                        <thead className="text-xs font-normal text-zinc-400">
                          <tr>
                            <th className="w-40 px-4 py-2.5 font-normal">Date</th>
                            <th className="w-48 px-4 py-2.5 font-normal">Feature</th>
                            <th className="px-4 py-2.5 font-normal">Model</th>
                            <th className="w-36 px-4 py-2.5 font-normal">Type</th>
                            <th className="w-28 px-4 py-2.5 text-right font-normal">Tokens</th>
                            <th className="w-28 px-4 py-2.5 text-right font-normal">Credits</th>
                            <th className="w-28 px-4 py-2.5 text-right font-normal">Cost</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-zinc-100 border-t border-zinc-100 font-normal">
                          {data?.recent.map((request) => {
                            const modelLabel = formatUsageModelLabel(request)
                            return (
                              <tr key={request.id} className="hover:bg-zinc-50/70">
                                <td className="whitespace-nowrap px-4 py-2.5 font-normal text-zinc-400">
                                  {requestTime(request.created_at, timezone)}
                                </td>
                                <td className="truncate px-4 py-2.5 font-normal text-zinc-700">
                                  {FEATURE_NAMES.get(request.scenario) ?? request.scenario}
                                </td>
                                <td
                                  className="truncate px-4 py-2.5 font-normal tabular-nums text-zinc-600"
                                  title={`${request.provider} · ${modelLabel}`}
                                >
                                  {modelLabel}
                                </td>
                                <td
                                  className="truncate px-4 py-2.5 font-normal text-zinc-500"
                                  title={usageTypeLabel(request)}
                                >
                                  {usageTypeLabel(request)}
                                </td>
                                <td
                                  className="whitespace-nowrap px-4 py-2.5 text-right font-normal tabular-nums text-zinc-700"
                                  title={`${fullNumber(request.input_tokens)} input · ${fullNumber(request.cached_input_tokens)} cached · ${fullNumber(request.output_tokens)} output · ${fullNumber(request.reasoning_tokens)} reasoning`}
                                >
                                  {compactNumber(request.total_tokens)}
                                </td>
                                <td
                                  className="whitespace-nowrap px-4 py-2.5 text-right font-normal tabular-nums text-zinc-700"
                                  title={
                                    request.credit_receipt_id
                                      ? `Vestry-funded Credit receipt ${request.credit_receipt_id}`
                                      : 'No Credits charged'
                                  }
                                >
                                  {formatUsageTableValue(
                                    formatShadowCredits(request.credit_microcredits)
                                  )}
                                </td>
                                <td
                                  className="whitespace-nowrap px-4 py-2.5 text-right font-normal tabular-nums text-zinc-700"
                                  title={usageCostTitle(request)}
                                >
                                  {formatUsageTableValue(
                                    formatUsageCost(request.cost_usd_ticks, request.cost_source)
                                  )}
                                </td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    </div>
                    {recentTotal > 0 ? (
                      <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                        <div className="flex flex-wrap items-center gap-3">
                          <Popover open={rowsMenuOpen} onOpenChange={setRowsMenuOpen}>
                            <PopoverTrigger asChild>
                              <button
                                type="button"
                                aria-label={`Rows per page: ${pageSize}`}
                                className="inline-flex h-7 items-center gap-1.5 rounded-[8px] border border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 transition-colors hover:bg-zinc-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
                              >
                                <span className="tabular-nums">Rows: {pageSize}</span>
                                <HugeiconsIcon
                                  icon={ArrowDown01Icon}
                                  size={13}
                                  strokeWidth={1.7}
                                  className="shrink-0 text-zinc-400"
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
                          <p className="text-xs tabular-nums text-zinc-500">
                            Showing {fullNumber(showing.from)}-{fullNumber(showing.to)} of{' '}
                            {fullNumber(recentTotal)}
                          </p>
                        </div>
                        <div className="ml-auto flex items-center gap-1.5">
                          <p
                            className="mr-1 whitespace-nowrap text-[12px] font-medium tabular-nums text-zinc-700"
                            aria-live="polite"
                          >
                            Page {page} of {totalPages}
                          </p>
                          <button
                            type="button"
                            aria-label="Previous page"
                            disabled={page <= 1}
                            onClick={() => setPage((current) => Math.max(1, current - 1))}
                            className="inline-flex h-7 items-center rounded-[8px] border border-zinc-200 bg-white px-2.5 text-[12px] font-medium text-zinc-700 transition-colors hover:bg-zinc-50 disabled:cursor-not-allowed disabled:opacity-40"
                          >
                            Previous
                          </button>
                          <button
                            type="button"
                            aria-label="Next page"
                            disabled={page >= totalPages}
                            onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                            className="inline-flex h-7 items-center rounded-[8px] border border-zinc-200 bg-white px-2.5 text-[12px] font-medium text-zinc-700 transition-colors hover:bg-zinc-50 disabled:cursor-not-allowed disabled:opacity-40"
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
        </div>
      </main>
    </div>
  )
}
