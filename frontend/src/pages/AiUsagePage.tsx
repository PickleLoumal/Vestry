import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { customFetch } from '@/shared/api'
import { ChartHistogramIcon, RefreshIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

type UsageRange = '7d' | '30d' | '90d' | 'all'

type TokenTotals = {
  requests: number
  input_tokens: number
  cached_input_tokens: number
  output_tokens: number
  reasoning_tokens: number
  total_tokens: number
}

type UsageDailyPoint = TokenTotals & { date: string }

type UsageRecentRow = Omit<TokenTotals, 'requests'> & {
  id: string
  created_at: string
  scenario: string
  provider: string
  model: string
  cost_usd_ticks: number | null
  cost_source: 'actual' | 'estimated' | null
  duration_ms: number | null
}

type UsageResponse = {
  range: UsageRange
  start_date: string | null
  totals: TokenTotals
  daily: UsageDailyPoint[]
  recent: UsageRecentRow[]
}

const FEATURE_NAMES = new Map([
  ['chat', 'Chat'],
  ['skill_discovery', 'Skill discovery'],
  ['transaction_suggestions', 'Transaction suggestions'],
  ['transaction_parse', 'Transaction parsing'],
  ['session_title', 'Session titles'],
  ['context_compaction', 'Context compaction'],
  ['ai_critic', 'AI critic'],
  ['memory_extractor', 'Memory extraction'],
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
}

const RANGE_LABELS: Record<UsageRange, string> = {
  '7d': '7D',
  '30d': '30D',
  '90d': '90D',
  all: 'All',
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

function usageCostTitle(request: UsageRecentRow): string {
  if (request.cost_usd_ticks == null) return 'Pricing unavailable for this model'
  if (request.cost_source === 'actual') return 'Exact provider-reported cost'
  return 'Estimated from published on-demand token rates'
}

function utcDateKey(date: Date): string {
  return date.toISOString().slice(0, 10)
}

export function fillUsageDays(
  points: UsageDailyPoint[],
  startDate: string | null
): UsageDailyPoint[] {
  if (points.length === 0) return []

  const byDate = new Map(points.map((point) => [point.date, point]))
  const firstDate = startDate ?? points[0]?.date
  if (!firstDate) return points

  const cursor = new Date(`${firstDate}T00:00:00Z`)
  const today = new Date()
  today.setUTCHours(0, 0, 0, 0)
  if (Number.isNaN(cursor.getTime()) || cursor > today) return points

  const filled: UsageDailyPoint[] = []
  while (cursor <= today) {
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

function requestTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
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
  const [selectedRange, setSelectedRange] = useState<UsageRange>('30d')
  const [data, setData] = useState<UsageResponse | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setIsLoading(true)
    void customFetch<UsageResponse>(
      `/ai/usage?range=${encodeURIComponent(selectedRange)}`,
      {},
      controller.signal
    )
      .then((response) => {
        setData(response)
        setError(null)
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
  }, [selectedRange, reloadKey])

  const totals = data?.totals ?? EMPTY_TOTALS
  const tokenTotal = totalTokens(totals)
  const cacheRate = totals.input_tokens
    ? Math.round((totals.cached_input_tokens / totals.input_tokens) * 100)
    : 0
  const dailyPoints = useMemo(
    () => fillUsageDays(data?.daily ?? [], data?.start_date ?? null),
    [data?.daily, data?.start_date]
  )

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-white font-sans text-zinc-900">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'AI usage', icon: ChartHistogramIcon }]} />

      <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-20 pt-10 lg:px-16 lg:pt-12">
        <div className="mx-auto w-full max-w-4xl">
          <header className="mb-8 flex flex-wrap items-start justify-between gap-5">
            <div>
              <h1 className="text-2xl font-medium tracking-[-0.03em]">AI usage</h1>
              <p className="mt-2 max-w-2xl text-sm leading-6 text-zinc-500">
                Token activity across chat, background intelligence, imports, research, and
                automations. Prompts and responses are never stored here.
              </p>
            </div>
            <Tabs
              value={selectedRange}
              onValueChange={(value) => setSelectedRange(value as UsageRange)}
            >
              <TabsList className="h-8 rounded-lg bg-zinc-100 p-0.5">
                {(Object.keys(RANGE_LABELS) as UsageRange[]).map((range) => (
                  <TabsTrigger
                    key={range}
                    value={range}
                    className="h-7 rounded-md px-2.5 py-0 text-xs shadow-none data-[state=active]:shadow-sm"
                  >
                    {RANGE_LABELS[range]}
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
          </header>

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
                  label="Cached input"
                  value={compactNumber(totals.cached_input_tokens)}
                  note={`${cacheRate}% of input tokens`}
                />
                <Stat
                  label="Reasoning"
                  value={compactNumber(totals.reasoning_tokens)}
                  note={`${compactNumber(totals.output_tokens)} output tokens`}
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
                <p className="mt-1 text-xs leading-5 text-zinc-400">
                  The latest 50 successful calls. Costs are exact when reported by the provider;
                  otherwise they are estimated from published rates.
                </p>
                {(data?.recent.length ?? 0) === 0 ? (
                  <div className="mt-5 flex min-h-32 items-center justify-center rounded-2xl border border-zinc-200/80 px-6 text-center text-sm text-zinc-400">
                    No requests in this range. Usage is collected from this release onward.
                  </div>
                ) : (
                  <div className="mt-5 overflow-x-auto rounded-2xl border border-zinc-200/80 bg-white">
                    <table className="w-full min-w-[780px] table-fixed text-left text-sm">
                      <thead className="text-sm text-zinc-400">
                        <tr>
                          <th className="w-40 px-4 py-2.5 font-medium">Date</th>
                          <th className="w-48 px-4 py-2.5 font-medium">Feature</th>
                          <th className="px-4 py-2.5 font-medium">Model</th>
                          <th className="w-28 px-4 py-2.5 text-right font-medium">Tokens</th>
                          <th className="w-28 px-4 py-2.5 text-right font-medium">Cost</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-zinc-100 border-t border-zinc-100">
                        {data?.recent.map((request) => (
                          <tr key={request.id} className="hover:bg-zinc-50/70">
                            <td className="whitespace-nowrap px-4 py-2.5 text-zinc-400">
                              {requestTime(request.created_at)}
                            </td>
                            <td className="truncate px-4 py-2.5 text-zinc-700">
                              {FEATURE_NAMES.get(request.scenario) ?? request.scenario}
                            </td>
                            <td
                              className="truncate px-4 py-2.5 text-zinc-600"
                              title={`${request.provider} · ${request.model}`}
                            >
                              {request.model}
                            </td>
                            <td
                              className="whitespace-nowrap px-4 py-2.5 text-right font-medium tabular-nums text-zinc-700"
                              title={`${fullNumber(request.input_tokens)} input · ${fullNumber(request.cached_input_tokens)} cached · ${fullNumber(request.output_tokens)} output · ${fullNumber(request.reasoning_tokens)} reasoning`}
                            >
                              {compactNumber(request.total_tokens)}
                            </td>
                            <td
                              className="whitespace-nowrap px-4 py-2.5 text-right font-medium tabular-nums text-zinc-700"
                              title={usageCostTitle(request)}
                            >
                              {formatUsageCost(request.cost_usd_ticks, request.cost_source)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      </main>
    </div>
  )
}
