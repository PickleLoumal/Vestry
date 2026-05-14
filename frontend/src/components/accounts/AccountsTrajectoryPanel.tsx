import { NetWorthTrendChart, type TrendPeriod } from '@/components/dashboard/NetWorthTrendChart'
import { Card, CardContent } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { cn, formatCurrency } from '@/lib/utils'
import type { MonthlySnapshot } from '@/shared/api/generated/model'
import { useState } from 'react'

const PERIOD_TABS: Array<{ value: TrendPeriod; label: string }> = [
  { value: '3m', label: '3M' },
  { value: '6m', label: '6M' },
  { value: '1y', label: '1Y' },
  { value: 'all', label: 'All' },
]

function TrendRangeTabs({
  value,
  onChange,
}: {
  value: TrendPeriod
  onChange: (value: TrendPeriod) => void
}) {
  return (
    <div
      role="tablist"
      aria-label="Net worth trend range"
      className="inline-flex w-fit shrink-0 items-center gap-1 rounded-[12px] bg-[#F7F7F7] p-1 shadow-[0_1px_2px_rgba(0,0,0,0.018),0_3px_8px_rgba(0,0,0,0.018)]"
    >
      {PERIOD_TABS.map((option) => {
        const active = value === option.value
        return (
          <button
            key={option.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(option.value)}
            className={cn(
              'relative min-h-8 min-w-14 rounded-lg px-3 text-[12px] font-normal transition-[background-color,color,box-shadow,transform] duration-200 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
              active
                ? 'bg-white text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,0.03),0_5px_12px_rgba(0,0,0,0.03)]'
                : 'text-zinc-500 hover:text-zinc-900'
            )}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
}

export interface AccountsTrajectoryPanelProps {
  reportingCurrency: string
  netTotal: number | null
  momChange: number | null
  monthlySnapshots: MonthlySnapshot[] | null | undefined
  isLoading: boolean
  isError: boolean
}

export function AccountsTrajectoryPanel({
  reportingCurrency,
  netTotal,
  momChange,
  monthlySnapshots,
  isLoading,
  isError,
}: AccountsTrajectoryPanelProps) {
  const [period, setPeriod] = useState<TrendPeriod>('6m')

  const formatHeadline = (value: number | null) =>
    value == null
      ? '—'
      : formatCurrency(value, reportingCurrency, {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        })

  const hasMom = momChange != null
  const momPositive = (momChange ?? 0) >= 0

  return (
    <Card className="rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]">
      <div className="flex h-[29px] w-full shrink-0 items-center justify-between gap-3 px-1 pr-[30px]">
        <span className="min-w-0 truncate text-xs font-normal text-muted-foreground">
          Net worth trend
        </span>
        <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground/70">
          Net position · {reportingCurrency}
        </span>
      </div>
      <Card className="min-w-0 overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)] ring-1 ring-black/[0.02]">
        <CardContent className="min-w-0 p-0">
          <section className="min-w-0 px-5 py-5 pr-[30px]">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
              <div>
                <p className="text-[28px] font-light leading-none tabular-nums tracking-tight text-foreground">
                  {formatHeadline(netTotal)}
                </p>
                <p className="mt-2 text-sm tabular-nums">
                  {hasMom ? (
                    <>
                      <span className={momPositive ? 'text-emerald-600' : 'text-rose-600'}>
                        {momPositive ? '↑ +' : '↓ '}
                        {Math.abs(momChange).toFixed(1)}%
                      </span>
                      <span className="ml-2 text-muted-foreground">vs prior month</span>
                    </>
                  ) : (
                    <span className="text-muted-foreground">— MoM</span>
                  )}
                </p>
              </div>
              <TrendRangeTabs value={period} onChange={setPeriod} />
            </div>
            <div className="mt-5 h-[320px] min-w-0">
              {isError ? (
                <div className="flex h-full items-center justify-center rounded-lg border border-dashed border-zinc-200 bg-zinc-50/50 px-6 text-center text-sm text-zinc-500">
                  Could not load wealth trajectory. Check that the API is reachable.
                </div>
              ) : isLoading && !monthlySnapshots?.length ? (
                <Skeleton className="h-full w-full rounded-lg bg-zinc-100" />
              ) : (
                <NetWorthTrendChart
                  data={monthlySnapshots}
                  period={period}
                  onPeriodChange={setPeriod}
                  showPeriodSelector={false}
                  baseCurrency={reportingCurrency}
                  variant="overview"
                />
              )}
            </div>
          </section>
        </CardContent>
      </Card>
    </Card>
  )
}
