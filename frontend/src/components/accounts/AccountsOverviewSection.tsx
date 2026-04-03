import { useTransactionsList } from '@/components/transactions/api'
import type { TransactionResponse } from '@/components/transactions/types'
import { cn, formatCurrency } from '@/lib/utils'
import type { AccountResponse, LedgerResponse } from '@/shared/api'
import {
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Legend,
  LinearScale,
  Tooltip,
  type TooltipItem,
} from 'chart.js'
import { eachDayOfInterval, format, subDays } from 'date-fns'
import { useMemo } from 'react'
import { Bar } from 'react-chartjs-2'

ChartJS.register(Tooltip, Legend, BarElement, CategoryScale, LinearScale)

const SPENDING_LOOKBACK_DAYS = 14

function useAccountsOverviewModel(accounts: AccountResponse[], ledger: LedgerResponse) {
  return useMemo(() => {
    const baseCurrency = ledger.base_currency
    const assetOrLiability = accounts.filter((a) => a.type === 'asset' || a.type === 'liability')
    const mixedCurrency = assetOrLiability.some((a) => a.currency_code !== baseCurrency)

    let assetsTotal = 0
    let liabilitiesTotal = 0
    let includedMoneyAccounts = 0

    for (const a of assetOrLiability) {
      if (!a.include_net_worth) continue
      if (a.currency_code !== baseCurrency) continue
      includedMoneyAccounts += 1
      if (a.type === 'asset') assetsTotal += a.current_balance
      else liabilitiesTotal += a.current_balance
    }

    const netTotal = assetsTotal + liabilitiesTotal

    return {
      baseCurrency,
      accountCount: accounts.length,
      assetsTotal,
      liabilitiesTotal,
      netTotal,
      mixedCurrency,
      includedMoneyAccounts,
    }
  }, [accounts, ledger])
}

function buildDailySpendingSeries(
  transactions: TransactionResponse[],
  dayKeys: string[]
): { label: string; iso: string; total: number }[] {
  const byDay = new Map<string, number>()
  for (const k of dayKeys) {
    byDay.set(k, 0)
  }

  for (const t of transactions) {
    if (t.type !== 'expense') continue
    if (t.exclude_from_ei) continue
    const iso = t.date.slice(0, 10)
    if (!byDay.has(iso)) continue
    byDay.set(iso, (byDay.get(iso) ?? 0) + t.amount_base)
  }

  return dayKeys.map((iso) => ({
    iso,
    label: format(new Date(`${iso}T12:00:00`), 'MMM d'),
    total: byDay.get(iso) ?? 0,
  }))
}

function HeroMetric({
  label,
  value,
  valueClassName,
  sub,
}: {
  label: string
  value: string
  valueClassName?: string
  sub?: string
}) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <div className="text-[10px] font-medium uppercase tracking-wider text-zinc-500">{label}</div>
      <div
        className={cn(
          'truncate text-sm font-medium tabular-nums tracking-tight text-zinc-900 sm:text-base',
          valueClassName
        )}
      >
        {value}
      </div>
      {sub ? <div className="text-[10px] text-zinc-500">{sub}</div> : null}
    </div>
  )
}

export interface AccountsOverviewSectionProps {
  ledger: LedgerResponse
  accounts: AccountResponse[]
}

export function AccountsOverviewSection({ ledger, accounts }: AccountsOverviewSectionProps) {
  const m = useAccountsOverviewModel(accounts, ledger)

  const endDate = format(new Date(), 'yyyy-MM-dd')
  const startDate = format(subDays(new Date(), SPENDING_LOOKBACK_DAYS - 1), 'yyyy-MM-dd')

  const { data: txRes, isLoading: txLoading } = useTransactionsList({
    limit: 500,
    startDate,
    endDate,
  })
  const transactions = txRes?.transactions ?? []

  const dayKeys = useMemo(() => {
    const end = new Date()
    const start = subDays(end, SPENDING_LOOKBACK_DAYS - 1)
    return eachDayOfInterval({ start, end }).map((d) => format(d, 'yyyy-MM-dd'))
  }, [])

  const spendingSeries = useMemo(
    () => buildDailySpendingSeries(transactions, dayKeys),
    [transactions, dayKeys]
  )

  const spendingTotal = useMemo(
    () => spendingSeries.reduce((s, x) => s + x.total, 0),
    [spendingSeries]
  )

  const netTone =
    m.netTotal > 0 ? 'text-emerald-600' : m.netTotal < 0 ? 'text-red-600' : 'text-zinc-900'

  const spendingChartData = useMemo(
    () => ({
      labels: spendingSeries.map((s) => s.label),
      datasets: [
        {
          data: spendingSeries.map((s) => s.total),
          backgroundColor: 'rgba(63, 63, 70, 0.9)',
          borderWidth: 0,
          borderRadius: 4,
        },
      ],
    }),
    [spendingSeries]
  )

  const spendingChartOptions = useMemo(
    () => ({
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: 'rgba(24, 24, 27, 0.92)',
          titleColor: '#f4f4f5',
          bodyColor: '#e4e4e7',
          padding: 10,
          cornerRadius: 4,
          callbacks: {
            title: (items: TooltipItem<'bar'>[]) => {
              const i = items[0]?.dataIndex
              if (i === undefined) return ''
              const iso = spendingSeries[i]?.iso
              return iso ?? ''
            },
            label: (ctx: TooltipItem<'bar'>) => {
              const v = ctx.raw as number
              return formatCurrency(v, m.baseCurrency, {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
              })
            },
          },
        },
      },
      scales: {
        x: {
          grid: { display: false },
          ticks: {
            color: '#71717a',
            font: { size: 10 },
            maxRotation: 0,
            autoSkip: true,
            maxTicksLimit: 8,
          },
        },
        y: {
          beginAtZero: true,
          grid: { color: 'rgba(228, 228, 231, 0.9)' },
          ticks: {
            color: '#71717a',
            font: { size: 10, family: 'ui-monospace, monospace' },
            callback: (value: number | string) =>
              formatCurrency(Number(value), m.baseCurrency, { maximumFractionDigits: 0 }),
          },
        },
      },
    }),
    [m.baseCurrency, spendingSeries]
  )

  return (
    <section className="rounded-xl border border-zinc-200 bg-white" aria-label="Accounts overview">
      <div className="border-b border-zinc-100 px-5 py-6 sm:px-7 sm:py-7 lg:px-8">
        <div className="space-y-5">
          <div>
            <p className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              Portfolio snapshot
            </p>
            <h2 className="mt-1 text-lg font-semibold tracking-tight text-zinc-900 sm:text-xl">
              Accounts overview
            </h2>
            <p className="mt-1.5 text-sm text-zinc-600">
              {ledger.name}
              <span className="text-zinc-400"> · </span>
              Base {m.baseCurrency}
              <span className="text-zinc-400"> · </span>
              {m.includedMoneyAccounts} in net-worth totals
              {m.mixedCurrency ? (
                <>
                  <span className="text-zinc-400"> · </span>
                  <span className="font-medium text-zinc-800">Mixed currencies</span>
                </>
              ) : null}
            </p>
          </div>

          <div>
            <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              Net position ({m.baseCurrency})
            </div>
            <div className={cn('mt-1 text-3xl font-semibold tabular-nums sm:text-4xl', netTone)}>
              {formatCurrency(m.netTotal, m.baseCurrency, {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
              })}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
            <HeroMetric label="Accounts" value={String(m.accountCount)} />
            <HeroMetric
              label={`Assets (${m.baseCurrency})`}
              value={formatCurrency(m.assetsTotal, m.baseCurrency, {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
              })}
            />
            <HeroMetric
              label={`Liabilities (${m.baseCurrency})`}
              value={formatCurrency(m.liabilitiesTotal, m.baseCurrency, {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
              })}
            />
            <HeroMetric
              label="Included in totals"
              value={String(m.includedMoneyAccounts)}
              sub="Same currency, net-worth on"
            />
          </div>
        </div>
      </div>

      <div className="px-5 py-6 sm:px-7 lg:px-8">
        <div className="mb-4">
          <h3 className="text-sm font-medium text-zinc-900">Recent spending</h3>
          <p className="mt-0.5 text-xs text-zinc-500">
            Expense entries by day, last {SPENDING_LOOKBACK_DAYS} days ({m.baseCurrency}, excludes
            “exclude from income/expense” rows).
          </p>
        </div>

        <p className="sr-only" id="accounts-spending-chart-summary">
          Total expenses in this window:{' '}
          {formatCurrency(spendingTotal, m.baseCurrency, {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          })}
          .
        </p>

        {txLoading && transactions.length === 0 ? (
          <div className="flex h-52 items-center justify-center text-sm text-zinc-500">
            Loading spending…
          </div>
        ) : spendingTotal === 0 ? (
          <div className="flex h-52 items-center justify-center rounded-lg border border-dashed border-zinc-200 bg-zinc-50/50 text-center text-sm text-zinc-500">
            No expense activity in this period.
          </div>
        ) : (
          <div
            className="h-56 w-full min-h-[200px]"
            role="img"
            aria-labelledby="accounts-spending-chart-summary"
          >
            <Bar data={spendingChartData} options={spendingChartOptions} />
          </div>
        )}
      </div>

      {m.mixedCurrency ? (
        <div className="border-t border-zinc-100 px-5 py-4 sm:px-7 lg:px-8">
          <p className="text-xs leading-relaxed text-zinc-500">
            Asset and liability totals above include only accounts denominated in {m.baseCurrency}.
            Other currencies appear on individual cards but are not converted here.
          </p>
        </div>
      ) : null}
    </section>
  )
}
