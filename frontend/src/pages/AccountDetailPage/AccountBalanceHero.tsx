import { Area } from '@/components/charts/area'
import { AreaChart } from '@/components/charts/area-chart'
import { Grid } from '@/components/charts/grid'
import { ChartTooltip } from '@/components/charts/tooltip'
import { XAxis } from '@/components/charts/x-axis'
import {
  ACCOUNT_BALANCE_TYPOGRAPHY,
  MoneyParts,
  moneyDisplayString,
} from '@/components/common/MoneyParts'
import { type Period, PeriodSelector } from '@/components/transactions/PeriodSelector'
import { TransactionDateRangeDialog } from '@/components/transactions/TransactionDateRangeDialog'
import { getPeriodDates } from '@/components/transactions/periodRange'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import { customFetch } from '@/shared/api'
import type { AccountBalanceHistoryResponse } from '@/shared/api/generated/endpoints/accounts/account-balance-history'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { keepPreviousData, queryOptions, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import NumberFlow, { NumberFlowGroup } from '@number-flow/react'

const LINE_COLOR = '#879bc6'

// Both prefetch and the visible observer use this exact cache/request contract.
function balanceHistoryOptions(accountId: string, range: { start: string; end: string }) {
  const params = new URLSearchParams({ start_date: range.start, end_date: range.end })
  return queryOptions({
    queryKey: ['accounts', accountId, 'balance-history', range.start, range.end],
    queryFn: async ({ signal }) => {
      const data = await customFetch<AccountBalanceHistoryResponse>(
        `/accounts/${encodeURIComponent(accountId)}/balance-history?${params}`, {}, signal
      )
      return { ...data, rangeStart: range.start, rangeEnd: range.end,
        revealSignature: `${accountId}:${range.start}:${range.end}` }
    },
    staleTime: 60_000,
  })
}
const PREFETCH_PERIODS = ['mtd', 'last_month', 'ytd', '3m', '6m', '30d'] as const

export function AccountBalanceHero({
  accountId,
  currency,
  view = 'overview',
  onRangeChange,
  controlsContainer,
}: {
  accountId: string
  currency: string
  view?: 'overview' | 'history'
  controlsContainer?: HTMLElement | null
  onRangeChange?: (range: { start: string; end: string }) => void
}) {
  const timezone = useProfileTimezone()
  const [period, setPeriod] = useState<Period>('30d')
  const [customRange, setCustomRange] = useState<{ start: string; end: string } | null>(null)
  const [customPickerOpen, setCustomPickerOpen] = useState(false)
  const range = (period === 'custom' ? customRange : getPeriodDates(period, timezone))!
  useEffect(() => {
    onRangeChange?.({ start: range.start, end: range.end })
  }, [range.start, range.end, onRangeChange])
  const queryClient = useQueryClient()
  const history = useQuery({
    ...balanceHistoryOptions(accountId, range),
    enabled: view === 'overview',
    placeholderData: keepPreviousData,
  })
  const hasHistory = history.data !== undefined
  // Warm bounded preset queries after the first result; one background request
  // at a time. Query deduplication also covers a click on an in-flight prefetch.
  useEffect(() => {
    if (!hasHistory || view !== 'overview') return
    let stopped = false
    async function warmPresets() {
      for (const preset of PREFETCH_PERIODS) {
        if (stopped) return
        const bounds = getPeriodDates(preset, timezone)
        if (!bounds) continue
        await queryClient.prefetchQuery(balanceHistoryOptions(accountId, bounds))
      }
    }
    void warmPresets()
    return () => { stopped = true }
  }, [accountId, hasHistory, queryClient, timezone, view])
  const points = useMemo(
    () =>
      (history.data?.points ?? []).map((point) => ({
        date: new Date(`${point.date}T00:00:00Z`),
        balance: point.balance,
      })),
    [history.data?.points]
  )
  // The API clips history to the account's actual coverage. Let the chart
  // derive its domain from those points, not the requested calendar bounds.
  const available = points.length > 0 && points.every((point) => point.balance != null)
  const firstBalance = available ? points[0]?.balance : null
  const lastBalance = available ? points.at(-1)?.balance : null
  const change = points.length > 1 && firstBalance != null && lastBalance != null
    ? lastBalance - firstBalance : null
  const changePercent = change != null && firstBalance != null && firstBalance !== 0
    ? change / Math.abs(firstBalance) : null
  const periodControls = (
    <PeriodSelector
      value={period}
      onChange={setPeriod}
      onCustomRequest={() => setCustomPickerOpen(true)}
      startDate={range.start}
      endDate={range.end}
      timezone={timezone}
      className={controlsContainer ? 'w-max flex-nowrap' : undefined}
      aria-label="Balance history period"
    />
  )
  return (
    <section aria-label="Account balance history" className={cn('min-w-0 shrink-0 pt-6', (view === 'overview' || !controlsContainer) && 'mb-8')}>
      <div hidden={view !== 'overview'}>
        {/* Grouped digits measure every member when any value changes. Mount
            them only while visible so cached range updates cannot store zero
            widths; keep the chart mounted independently below. */}
        {view === 'overview' && (
          <NumberFlowGroup>
            <div className="mb-6 flex flex-wrap items-baseline gap-x-4 gap-y-2">
              <div
                aria-label="Balance at period end"
                className={cn(ACCOUNT_BALANCE_TYPOGRAPHY, 'text-[32px] leading-tight sm:text-[40px]')}
              >
                {lastBalance == null ? '—' : <MoneyParts
                  animated
                  amount={lastBalance}
                  currency={currency}
                  options={currencyMoneyOptions(currency)}
                />}
              </div>
              {change != null && (
                <div
                  aria-label="Balance change in displayed period"
                  title="Change from the first to the last available balance in this period"
                  className={cn('flex flex-wrap items-baseline gap-x-2 text-lg tabular-nums sm:text-xl',
                    change > 0 ? 'text-green-ink' : change < 0 ? 'text-rose-ink' : 'text-muted-foreground')}
                >
                  <span><MoneyParts animated sign={change > 0 ? '+' : change < 0 ? '−' : ''}
                    amount={Math.abs(change)} currency={currency} options={currencyMoneyOptions(currency)}
                  /></span>
                  <span>{change > 0 ? '↗' : change < 0 ? '↘' : '–'} {changePercent == null ? '—' : <NumberFlow value={Math.abs(changePercent)} locales="en-HK" format={{
                    style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2,
                  }} />}</span>
                </div>
              )}
            </div>
          </NumberFlowGroup>
        )}
        <section
          className="h-[260px] min-w-0 sm:h-[340px]"
          aria-label="Balance trend"
          aria-busy={history.isFetching}
        >
          {!available ? (
            <output
              className="flex h-full items-center justify-center text-sm text-muted-foreground"
            >
              {history.isPending
                ? 'Loading balance history…'
                : history.isError
                  ? 'Balance history is unavailable.'
                  : 'No complete balance history for this period.'}
            </output>
          ) : null}
          <div hidden={!available} className="h-full">
            <AreaChart
              data={available ? points : []}
              style={{ height: '100%' }}
              margin={{ top: 24, right: 16, bottom: 32, left: 16 }}
              revealSignature={history.data?.revealSignature}
              dateFormatter={(date) =>
                new Intl.DateTimeFormat('en', {
                  month: 'short',
                  day: 'numeric',
                  timeZone: 'UTC',
                }).format(date)
              }
            >
              <Grid numTicksRows={3} strokeDasharray="" strokeOpacity={0.45} />
              <Area
                dataKey="balance"
                stroke={LINE_COLOR}
                fill={LINE_COLOR}
                fillOpacity={0.3}
                strokeWidth={2}
              />
              <XAxis numTicks={6} />
              <ChartTooltip
                rows={(point) => [
                  {
                    label: 'Balance',
                    color: LINE_COLOR,
                    value: moneyDisplayString(
                      Number(point.balance),
                      currency,
                      currencyMoneyOptions(currency)
                    ),
                  },
                ]}
              />
            </AreaChart>
          </div>
        </section>
      </div>
      {controlsContainer ? createPortal(periodControls, controlsContainer) : (
        <div className={view === 'overview' ? 'mt-4 border-t border-border-soft pt-3' : ''}>
          {periodControls}
        </div>
      )}
      <TransactionDateRangeDialog
        open={customPickerOpen}
        onOpenChange={setCustomPickerOpen}
        startDate={range.start}
        endDate={range.end}
        onApply={(start, end) => {
          setCustomRange({ start, end })
          setPeriod('custom')
          setCustomPickerOpen(false)
        }}
      />
    </section>
  )
}
