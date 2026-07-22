import { NetWorthTrendChart, type TrendPeriod } from '@/components/dashboard/NetWorthTrendChart'
import { useQuantDeepscan } from '@/components/transactions/api'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { cn, formatCurrency } from '@/lib/utils'
import type { AccountResponse, LedgerResponse } from '@/shared/api'
import type { NetWorth } from '@/shared/api/types'
import { useId, useMemo, useState } from 'react'

/** Months of cash-flow history requested for deepscan (API max 60). Same pipeline as Quant → monthly snapshots. */
const ACCOUNTS_TRAJECTORY_CASHFLOW_MONTHS = 60

/** 1px tick every 3 viewBox units (matches prior CSS mask rhythm). viewBox width is a multiple of 3 so tiles don’t truncate. */
const STRIP_VB_W = 900
const STRIP_VB_H = 16
const STRIP_TICK_PERIOD = 3

function GrossCompositionStrip({
  assetPct,
  ariaLabel,
}: {
  assetPct: number
  ariaLabel: string
}) {
  const uid = useId().replace(/:/g, '')
  const gradId = `${uid}-grad`
  const patId = `${uid}-tick`
  const maskId = `${uid}-mask`
  const t = Math.min(100, Math.max(0, assetPct)) / 100

  return (
    <svg
      className="h-4 w-full block"
      preserveAspectRatio="none"
      viewBox={`0 0 ${STRIP_VB_W} ${STRIP_VB_H}`}
      role="img"
      aria-label={ariaLabel}
    >
      <defs>
        <linearGradient id={gradId} gradientUnits="objectBoundingBox" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#10b981" />
          <stop offset={t} stopColor="#10b981" />
          <stop offset={t} stopColor="#f43f5e" />
          <stop offset="1" stopColor="#f43f5e" />
        </linearGradient>
        <pattern
          id={patId}
          width={STRIP_TICK_PERIOD}
          height={STRIP_VB_H}
          patternUnits="userSpaceOnUse"
        >
          <rect width="1" height={STRIP_VB_H} fill="white" shapeRendering="crispEdges" />
        </pattern>
        <mask
          id={maskId}
          maskUnits="userSpaceOnUse"
          maskContentUnits="userSpaceOnUse"
          x="0"
          y="0"
          width={STRIP_VB_W}
          height={STRIP_VB_H}
        >
          <rect width={STRIP_VB_W} height={STRIP_VB_H} fill={`url(#${patId})`} />
        </mask>
      </defs>
      <rect
        width={STRIP_VB_W}
        height={STRIP_VB_H}
        fill={`url(#${gradId})`}
        mask={`url(#${maskId})`}
        shapeRendering="crispEdges"
      />
    </svg>
  )
}

function useAccountsOverviewModel(
  accounts: AccountResponse[],
  ledger: LedgerResponse,
  netWorth: NetWorth | null | undefined
) {
  return useMemo(() => {
    const reportingCurrency = netWorth?.reporting_currency ?? ledger.reporting_currency
    const assetOrLiability = accounts.filter(
      (a) => a.type === 'asset' || a.type === 'liability' || a.type === 'credit_card'
    )
    const assetAccountCount = accounts.filter((a) => a.type === 'asset').length
    const liabilityAccountCount = accounts.filter(
      (a) => a.type === 'liability' || a.type === 'credit_card'
    ).length
    const mixedCurrency = assetOrLiability.some((a) => a.currency_code !== reportingCurrency)
    let includedMoneyAccounts = 0

    for (const a of assetOrLiability) {
      if (!a.include_net_worth) continue
      if (a.currency_code !== reportingCurrency) continue
      includedMoneyAccounts += 1
    }

    return {
      reportingCurrency,
      accountCount: accounts.length,
      assetAccountCount,
      liabilityAccountCount,
      assetsTotal: netWorth?.total_assets ?? null,
      liabilitiesTotal: netWorth?.total_liabilities ?? null,
      netTotal: netWorth?.net_worth ?? null,
      mixedCurrency,
      includedMoneyAccounts,
      hasQuantSummary: Boolean(netWorth),
    }
  }, [accounts, ledger, netWorth])
}

export interface AccountsOverviewSectionProps {
  ledger: LedgerResponse
  accounts: AccountResponse[]
}

export function AccountsOverviewSection({ ledger, accounts }: AccountsOverviewSectionProps) {
  const [period, setPeriod] = useState<TrendPeriod>('6m')

  const {
    data: quantReport,
    isLoading: quantLoading,
    isError: quantError,
  } = useQuantDeepscan({ cashFlowMonths: ACCOUNTS_TRAJECTORY_CASHFLOW_MONTHS })

  const netWorth = quantReport?.metrics?.net_worth
  const m = useAccountsOverviewModel(accounts, ledger, netWorth)
  const monthlySnapshots = quantReport?.metrics?.monthly_snapshots
  const quantMomChange = netWorth?.mom_change ?? null
  const trajectorySummaryNet = m.netTotal
  const assetsTotal = m.assetsTotal
  const liabilitiesTotal = m.liabilitiesTotal
  const netTotal = m.netTotal

  const netTone =
    netTotal == null
      ? 'text-zinc-400'
      : netTotal > 0
        ? 'text-emerald-600'
        : netTotal < 0
          ? 'text-red-600'
          : 'text-zinc-900'

  const gross = assetsTotal != null && liabilitiesTotal != null ? assetsTotal + liabilitiesTotal : 0
  const assetPct = gross > 0 && assetsTotal != null ? (assetsTotal / gross) * 100 : 0
  const liabilityPct = gross > 0 && liabilitiesTotal != null ? (liabilitiesTotal / gross) * 100 : 0

  return (
    <section className="rounded-xl border border-zinc-200 bg-white" aria-label="Accounts overview">
      <div className="border-b border-zinc-100 px-5 py-6 sm:px-7 sm:py-7 lg:px-8">
        <div className="space-y-8">
          <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
            <div>
              <h2 className="text-lg font-semibold tracking-tight text-zinc-900 sm:text-xl">
                Accounts overview
              </h2>
              <p className="mt-1 text-sm text-zinc-500">
                {ledger.name}
                <span className="text-zinc-400"> · </span>
                Reporting {m.reportingCurrency}
                <span className="text-zinc-400"> · </span>
                {m.includedMoneyAccounts} in net-worth totals
                {!m.hasQuantSummary ? (
                  <>
                    <span className="text-zinc-400"> · </span>
                    <span className="font-medium text-zinc-800">Loading overview</span>
                  </>
                ) : null}
                {m.mixedCurrency ? (
                  <>
                    <span className="text-zinc-400"> · </span>
                    <span className="font-medium text-zinc-800">Mixed currencies</span>
                  </>
                ) : null}
              </p>
            </div>

            <div className="sm:text-right">
              <div className="mb-1 text-[11px] font-medium text-zinc-500">
                Net position ({m.reportingCurrency})
              </div>
              <div className={cn('text-3xl font-semibold tabular-nums tracking-tight', netTone)}>
                {netTotal == null
                  ? '—'
                  : formatCurrency(netTotal, m.reportingCurrency, {
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                    })}
              </div>
            </div>
          </div>

          <div className="relative mt-8 w-full">
            <div className="mb-5 flex flex-col gap-8 sm:flex-row sm:justify-between">
              <div className="sm:flex-1">
                <div className="text-[11px] font-medium text-zinc-500">
                  Assets ({m.reportingCurrency})
                </div>
                <div className="mt-1 truncate tabular-nums text-3xl font-semibold tracking-tight text-zinc-900 sm:text-4xl">
                  {assetsTotal == null
                    ? '—'
                    : formatCurrency(assetsTotal, m.reportingCurrency, {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2,
                      })}
                </div>
                <div className="mt-2 text-sm text-zinc-400">
                  {m.assetAccountCount} asset accounts
                </div>
              </div>

              <div className="sm:min-w-[240px]">
                <div className="text-[11px] font-medium text-zinc-500">
                  Liabilities ({m.reportingCurrency})
                </div>
                <div className="mt-1 truncate tabular-nums text-3xl font-semibold tracking-tight text-zinc-900 sm:text-4xl">
                  {liabilitiesTotal == null
                    ? '—'
                    : formatCurrency(liabilitiesTotal, m.reportingCurrency, {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2,
                      })}
                </div>
                <div className="mt-2 text-sm text-zinc-400">
                  {m.liabilityAccountCount} liability accounts
                </div>
              </div>
            </div>

            <GrossCompositionStrip
              assetPct={assetPct}
              ariaLabel={`Gross composition: ${assetPct.toFixed(0)}% assets, ${liabilityPct.toFixed(0)}% liabilities`}
            />
          </div>
        </div>
      </div>

      <div className="px-5 py-6 sm:px-7 lg:px-8">
        <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h3 className="text-base font-medium text-zinc-900">Wealth Trajectory</h3>
            <div className="mt-2 flex items-baseline gap-3">
              <span className="text-2xl font-semibold tabular-nums tracking-tight text-zinc-900">
                {trajectorySummaryNet == null
                  ? '—'
                  : formatCurrency(trajectorySummaryNet, m.reportingCurrency, {
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                    })}
              </span>
              {quantMomChange != null && (
                <span
                  className={cn(
                    'text-sm font-medium tabular-nums',
                    quantMomChange >= 0 ? 'text-emerald-600' : 'text-rose-600'
                  )}
                >
                  MoM {quantMomChange >= 0 ? '+' : ''}
                  {quantMomChange.toFixed(1)}%
                </span>
              )}
            </div>
          </div>
          <Tabs
            value={period}
            onValueChange={(v) => setPeriod(v as TrendPeriod)}
            className="w-full sm:w-auto"
          >
            <TabsList className="flex h-9 w-full bg-zinc-100/80 p-1 sm:w-auto">
              <TabsTrigger value="3m" className="flex-1 px-3 text-xs sm:flex-none">
                3M
              </TabsTrigger>
              <TabsTrigger value="6m" className="flex-1 px-3 text-xs sm:flex-none">
                6M
              </TabsTrigger>
              <TabsTrigger value="1y" className="flex-1 px-3 text-xs sm:flex-none">
                1Y
              </TabsTrigger>
              <TabsTrigger value="all" className="flex-1 px-3 text-xs sm:flex-none">
                All
              </TabsTrigger>
            </TabsList>
          </Tabs>
        </div>

        <p className="sr-only" id="accounts-net-wealth-chart-summary">
          Net worth at the end of the trajectory series:{' '}
          {trajectorySummaryNet == null
            ? 'not available'
            : formatCurrency(trajectorySummaryNet, m.reportingCurrency, {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
              })}
          .
        </p>

        {quantError ? (
          <div className="flex h-[280px] items-center justify-center rounded-lg border border-dashed border-zinc-200 bg-zinc-50/50 text-center text-sm text-zinc-500">
            Could not load wealth trajectory. Check that the API is reachable.
          </div>
        ) : quantLoading && !monthlySnapshots?.length ? (
          <div className="flex h-[280px] items-center justify-center text-sm text-zinc-500">
            Loading wealth trajectory…
          </div>
        ) : (
          <div
            className="h-[280px] w-full min-h-[240px]"
            role="img"
            aria-labelledby="accounts-net-wealth-chart-summary"
          >
            <NetWorthTrendChart
              data={monthlySnapshots}
              period={period}
              showPeriodSelector={false}
              reportingCurrency={m.reportingCurrency}
            />
          </div>
        )}
      </div>

      {m.mixedCurrency ? (
        <div className="border-t border-zinc-100 px-5 py-4 sm:px-7 lg:px-8">
          <p className="text-xs leading-relaxed text-zinc-500">
            Asset and liability totals above include only accounts denominated in {m.reportingCurrency}.
            Other currencies appear on individual cards but are not converted here.
          </p>
        </div>
      ) : null}
    </section>
  )
}
