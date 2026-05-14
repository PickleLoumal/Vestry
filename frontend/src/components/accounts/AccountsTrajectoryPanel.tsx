import { NetWorthTrendChart, type TrendPeriod } from '@/components/dashboard/NetWorthTrendChart'
import { Card, CardContent } from '@/components/ui/Card'
import { cn, formatCurrency } from '@/lib/utils'
import type { MonthlySnapshot } from '@/shared/api/generated/model'
import { motion } from 'framer-motion'
import { useState } from 'react'

const PERIOD_TABS: Array<{ value: TrendPeriod; label: string }> = [
  { value: '3m', label: '3M' },
  { value: '6m', label: '6M' },
  { value: '1y', label: '1Y' },
  { value: 'all', label: 'All' },
]

export interface AccountsTrajectoryPanelProps {
  reportingCurrency: string
  netTotal: number | null
  momChange: number | null
  monthlySnapshots: MonthlySnapshot[] | null | undefined
  isLoading: boolean
  isError: boolean
}

/**
 * Big right-side trajectory pane — analogous to the central chart card in the
 * reference layout. Houses the period tab strip, headline numbers, and the
 * Wealth Trajectory area chart inside the standard gray-shell + white-inner
 * card pattern used by SubscriptionInsights.
 */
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
          minimumFractionDigits: 0,
          maximumFractionDigits: 0,
        })

  const hasMom = momChange != null
  const momPositive = (momChange ?? 0) >= 0

  return (
    <Card className="h-full w-full border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none">
      <div className="flex h-[29px] w-full items-center justify-between px-1">
        <span className="text-xs font-normal text-muted-foreground">Wealth trajectory</span>
        <span className="text-[11px] tabular-nums text-muted-foreground/70">
          Net position · {reportingCurrency}
        </span>
      </div>
      <Card className="h-full border-zinc-200/80 bg-white shadow-sm" style={{ height: 463 }}>
        <CardContent
          className="flex h-full flex-col gap-5 p-5 lg:p-6"
          style={{ height: 507 }}
        >
          <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
            <div className="flex flex-col gap-2">
              <div className="flex items-baseline gap-2">
                <span className="text-[36px] font-light leading-none tabular-nums tracking-tight text-zinc-900">
                  {formatHeadline(netTotal)}
                </span>
                {hasMom ? (
                  <span
                    className={cn(
                      'text-xs font-medium tabular-nums',
                      momPositive ? 'text-emerald-600' : 'text-rose-600'
                    )}
                    aria-label={`Month over month change ${momPositive ? 'up' : 'down'} ${Math.abs(momChange).toFixed(1)} percent`}
                  >
                    {momPositive ? '↑ +' : '↓ '}
                    {Math.abs(momChange).toFixed(1)}% MoM
                  </span>
                ) : null}
              </div>
              <p className="text-[11px] uppercase tracking-[0.08em] text-zinc-400">
                Total balance over time
              </p>
            </div>

            {/* Period tab strip — matches Subscriptions filter pill rail */}
            <div
              role="tablist"
              aria-label="Trajectory range"
              className="inline-flex w-fit shrink-0 items-center gap-1 rounded-lg border border-zinc-200/70 bg-zinc-50/60 p-1"
            >
              {PERIOD_TABS.map((option) => {
                const isActive = period === option.value
                return (
                  <button
                    key={option.value}
                    role="tab"
                    type="button"
                    aria-selected={isActive}
                    onClick={() => setPeriod(option.value)}
                    className={cn(
                      'relative h-7 rounded-md px-3 text-xs font-medium tracking-tight transition-colors',
                      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                      isActive
                        ? 'text-foreground'
                        : 'text-muted-foreground hover:text-foreground'
                    )}
                  >
                    {isActive && (
                      <motion.span
                        layoutId="trajectory-period-pill"
                        className="absolute inset-0 rounded-md bg-white shadow-sm ring-1 ring-zinc-200/70"
                        transition={{ type: 'spring', stiffness: 320, damping: 28 }}
                      />
                    )}
                    <span className="relative">{option.label}</span>
                  </button>
                )
              })}
            </div>
          </div>

          <div className="w-full">
            {isError ? (
              <div className="flex h-[300px] items-center justify-center rounded-lg border border-dashed border-zinc-200 bg-zinc-50/50 px-6 text-center text-sm text-zinc-500">
                Could not load wealth trajectory. Check that the API is reachable.
              </div>
            ) : isLoading && !monthlySnapshots?.length ? (
              <div className="flex h-[300px] items-center justify-center text-sm text-zinc-400">
                Loading wealth trajectory…
              </div>
            ) : (
              <div className="h-[300px] w-full min-h-[260px]">
                <NetWorthTrendChart
                  data={monthlySnapshots}
                  period={period}
                  showPeriodSelector={false}
                  reportingCurrency={reportingCurrency}
                />
              </div>
            )}
          </div>
        </CardContent>
      </Card>
    </Card>
  )
}
