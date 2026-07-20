import '@/lib/chartjsLineRegister'
import { useGoals } from '@/components/goals/api'
import {
  type SavingsGoalKpi,
  aggregateSavingsGoalKpi,
  savingsGoalKpiUnavailableText,
} from '@/components/goals/savingsTotals'
import { useSubscriptions } from '@/components/subscriptions/api'
import { useQuantDeepscan, useTransactionsList } from '@/components/transactions/api'
import type { TransactionResponse } from '@/components/transactions/types'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import type { MarketDataResponse, SubscriptionResponse } from '@/shared/api/generated/model'
import type { CashFlowItem, QuantMetrics, QuantReport } from '@/shared/api/types'
import { useGSAP } from '@gsap/react'
import { ArrowDownIcon, ArrowUpIcon } from '@radix-ui/react-icons'
import type { ChartData, ChartOptions } from 'chart.js'
import { format, parseISO } from 'date-fns'
import gsap from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { ArrowRight, DatabaseZap, RadioTower, ShieldAlert } from 'lucide-react'
import type { ReactNode } from 'react'
import { useMemo, useRef } from 'react'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { Line } from 'react-chartjs-2'
import { Link } from 'react-router-dom'
import { BloombergShell } from './BloombergShell'
import { formatMarketQuoteForTerminal, formatTerminalMoney, terminalToneForDelta } from './model'

gsap.registerPlugin(ScrollTrigger)

const BLOOMBERG_CASHFLOW_MONTHS = 60
const PANEL =
  'bb-panel border border-[#34342d] bg-[#151513] shadow-[inset_0_1px_0_rgba(255,250,240,0.035)]'
const PANEL_HEADER =
  'flex min-h-10 items-center justify-between border-b border-[#34342d] px-3 text-[10px] uppercase tracking-[0.12em]'
const KPI_SKELETON_KEYS = ['net', 'income', 'expense', 'savings'] as const

type BloombergQuantPageProps = {
  marketData?: MarketDataResponse | null
  marketLoading?: boolean
}

type ExtendedQuantMetrics = QuantMetrics &
  Partial<
    Record<
      'income_mtd_month',
      Partial<Record<'current_mtd_income' | 'prior_mtd_income', number | null>> | null
    >
  > &
  Partial<
    Record<
      'expense_mtd_month',
      Partial<Record<'current_mtd_expense' | 'prior_mtd_expense', number | null>> | null
    >
  >

type KpiTile = {
  code: string
  title: string
  amount: number | null
  currency: string
  delta: number | null
  favorableWhenPositive?: boolean
  sparkline: number[]
  unavailableText?: string | null
}

function numberOrZero(value: number | null | undefined): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

function safeDateLabel(value: string): string {
  try {
    return format(parseISO(value), 'MMM d')
  } catch {
    return value
  }
}

function parseQuantTupleAmount(value: string | number | null | undefined): number {
  if (typeof value === 'number') return Number.isFinite(value) ? value : 0
  if (!value) return 0
  const parsed = Number.parseFloat(String(value).replace(/[^0-9.-]/g, ''))
  return Number.isFinite(parsed) ? parsed : 0
}

function sortCashFlow(cashFlow: CashFlowItem[] | undefined): CashFlowItem[] {
  return [...(cashFlow ?? [])].sort((a, b) => a.period.localeCompare(b.period))
}

function TerminalMoney({
  amount,
  currency,
  className,
  fractionClassName,
}: {
  amount: number
  currency: string
  className?: string
  fractionClassName?: string
}) {
  const parts = formatTerminalMoney(amount, currency)
  return (
    <span className={cn('whitespace-nowrap tabular-nums', className)}>
      {parts.major}
      <span className={cn('text-current/45', fractionClassName)}>{parts.fraction}</span>
    </span>
  )
}

function TerminalPanel({
  code,
  title,
  action,
  children,
  className,
}: {
  code: string
  title: string
  action?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={cn(PANEL, className)}>
      <div className={PANEL_HEADER}>
        <div className="flex min-w-0 items-center gap-2">
          <span className="border border-[#c28a2c] bg-[#c28a2c] px-1.5 py-0.5 font-semibold text-[#11110f]">
            {code}
          </span>
          <span className="truncate text-[#d8d4c7]">{title}</span>
        </div>
        {action ? <div className="shrink-0 text-[#8f8a7a]">{action}</div> : null}
      </div>
      {children}
    </section>
  )
}

function Sparkline({
  values,
  className,
  stroke = '#f5a623',
}: {
  values: number[]
  className?: string
  stroke?: string
}) {
  const data = useMemo<ChartData<'line'>>(
    () => ({
      labels: values.map((_, index) => String(index + 1)),
      datasets: [
        {
          data: values,
          borderColor: stroke,
          borderWidth: 1.8,
          pointRadius: 0,
          pointHoverRadius: 0,
          tension: 0.34,
          fill: false,
        },
      ],
    }),
    [values, stroke]
  )
  const options = useMemo<ChartOptions<'line'>>(
    () => ({
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: 'nearest', intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: { enabled: false },
      },
      scales: {
        x: { display: false },
        y: { display: false },
      },
    }),
    []
  )

  return (
    <div className={cn('h-14 w-full', className)} aria-hidden>
      <Line data={data} options={options} />
    </div>
  )
}

function KpiTerminalTile({ tile }: { tile: KpiTile }) {
  const tone = terminalToneForDelta(tile.delta, tile.favorableWhenPositive ?? true)
  const ToneIcon = tile.delta != null && tile.delta < 0 ? ArrowDownIcon : ArrowUpIcon
  return (
    <div className="group flex min-h-[176px] flex-col justify-between border border-[#34342d] bg-[#1a1a16] p-3 transition-colors hover:border-[#c28a2c]/70 hover:bg-[#202018]">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="bb-mono text-[10px] uppercase tracking-[0.08em] text-[#c28a2c]">
            {tile.code}
          </p>
          <h3 className="mt-1 text-[12px] uppercase tracking-[0.08em] text-[#8f8a7a]">
            {tile.title}
          </h3>
        </div>
        <span
          className={cn(
            'inline-flex items-center gap-1 text-[11px] tabular-nums',
            tone === 'positive' && 'text-[#3aa76d]',
            tone === 'negative' && 'text-[#c75346]',
            tone === 'flat' && 'text-[#8f8a7a]'
          )}
        >
          {tile.delta == null ? null : <ToneIcon className="size-3" />}
          {tile.delta == null ? 'N/A' : `${tile.delta >= 0 ? '+' : ''}${tile.delta.toFixed(1)}%`}
        </span>
      </div>
      <div>
        {tile.amount === null ? (
          <div className="flex h-[74px] flex-col justify-end gap-3">
            <span
              aria-label={tile.unavailableText ?? 'Total unavailable'}
              className="bb-mono text-[clamp(1.55rem,2.2vw,2.55rem)] font-semibold leading-none text-[#ede8dc]"
            >
              —
            </span>
            <p className="text-[10px] uppercase tracking-[0.08em] text-[#777264]">
              {tile.unavailableText ?? 'Total unavailable'}
            </p>
          </div>
        ) : (
          <>
            <TerminalMoney
              amount={tile.amount}
              currency={tile.currency}
              className="bb-mono text-[clamp(1.55rem,2.2vw,2.55rem)] font-semibold leading-none tracking-[-0.04em] text-[#ede8dc]"
            />
            <Sparkline
              values={tile.sparkline}
              stroke={tone === 'negative' ? '#c75346' : '#c28a2c'}
              className="mt-4 opacity-90 transition-transform duration-700 ease-out group-hover:scale-[1.03]"
            />
          </>
        )}
      </div>
    </div>
  )
}

function NetWorthCommandDeck({
  report,
  savingsKpi,
  isLoading,
}: {
  report: QuantReport | null | undefined
  savingsKpi: SavingsGoalKpi
  isLoading: boolean
}) {
  const { currency: savedReportingCurrency } = useReportingCurrency()
  const metrics = report?.metrics as ExtendedQuantMetrics | undefined
  const netWorth = metrics?.net_worth
  const cashFlow = sortCashFlow(metrics?.cash_flow)
  const snapshots = [...(metrics?.monthly_snapshots ?? [])].sort((a, b) =>
    a.month.localeCompare(b.month)
  )
  const reportingCurrency = savedReportingCurrency ?? ''
  const lastCashFlow = cashFlow[cashFlow.length - 1]
  const incomeMtd = metrics?.income_mtd_month?.current_mtd_income
  const expenseMtd = metrics?.expense_mtd_month?.current_mtd_expense
  const priorIncomeMtd = metrics?.income_mtd_month?.prior_mtd_income
  const priorExpenseMtd = metrics?.expense_mtd_month?.prior_mtd_expense
  const monthIncome = numberOrZero(incomeMtd ?? lastCashFlow?.income)
  const monthExpense = numberOrZero(expenseMtd ?? lastCashFlow?.expense)
  const incomeDelta =
    typeof incomeMtd === 'number' &&
    typeof priorIncomeMtd === 'number' &&
    Math.abs(priorIncomeMtd) > 1e-9
      ? ((incomeMtd - priorIncomeMtd) / Math.abs(priorIncomeMtd)) * 100
      : null
  const expenseDelta =
    typeof expenseMtd === 'number' &&
    typeof priorExpenseMtd === 'number' &&
    Math.abs(priorExpenseMtd) > 1e-9
      ? ((expenseMtd - priorExpenseMtd) / Math.abs(priorExpenseMtd)) * 100
      : null
  const netSeries = snapshots.map((s) => s.net_worth)
  const savingsTotal = savingsKpi.savingsTotal

  const tiles: KpiTile[] = [
    {
      code: 'NW',
      title: 'Net wealth',
      amount: numberOrZero(netWorth?.net_worth),
      currency: reportingCurrency,
      delta: netWorth?.mom_change ?? null,
      sparkline: netSeries,
    },
    {
      code: 'INC',
      title: 'Month income',
      amount: monthIncome,
      currency: reportingCurrency,
      delta: incomeDelta,
      sparkline: cashFlow.slice(-12).map((row) => row.income),
    },
    {
      code: 'EXP',
      title: 'Month expense',
      amount: monthExpense,
      currency: reportingCurrency,
      delta: expenseDelta,
      favorableWhenPositive: false,
      sparkline: cashFlow.slice(-12).map((row) => row.expense),
    },
    {
      code: 'SVG',
      title: 'Savings vault',
      amount: savingsTotal,
      currency: reportingCurrency,
      delta: null,
      sparkline:
        savingsTotal === null
          ? []
          : [savingsTotal * 0.72, savingsTotal * 0.81, savingsTotal * 0.88, savingsTotal],
      unavailableText: savingsGoalKpiUnavailableText(savingsKpi.unavailableReason),
    },
  ]

  if (isLoading) {
    return (
      <TerminalPanel code="OVR" title="Command deck" className="xl:col-span-7">
        <div className="grid gap-3 p-3 md:grid-cols-2">
          {KPI_SKELETON_KEYS.map((key) => (
            <Skeleton key={key} className="h-[176px] rounded-none bg-[#202018]" />
          ))}
        </div>
      </TerminalPanel>
    )
  }

  return (
    <TerminalPanel
      code="OVR"
      title="Command deck"
      action={<span>Reporting {reportingCurrency}</span>}
      className="xl:col-span-7"
    >
      <div className="grid grid-flow-dense gap-3 p-3 md:grid-cols-2">
        {tiles.map((tile) => (
          <KpiTerminalTile key={tile.code} tile={tile} />
        ))}
      </div>
    </TerminalPanel>
  )
}

function MarketPulsePanel({ marketData }: { marketData?: MarketDataResponse | null }) {
  const rows =
    marketData == null
      ? []
      : [
          ...marketData.indices.slice(0, 4).map(formatMarketQuoteForTerminal),
          ...marketData.crypto.slice(0, 2).map(formatMarketQuoteForTerminal),
        ]

  return (
    <TerminalPanel code="MKT" title="Market pulse" className="xl:col-span-5">
      <div className="grid min-h-[404px] grid-cols-1 content-start gap-0 p-3">
        {rows.length === 0 ? (
          <div className="flex h-40 items-center justify-center border border-dashed border-[#34342d] text-[12px] uppercase tracking-[0.1em] text-[#777264]">
            Market feed standby
          </div>
        ) : (
          rows.map((row) => {
            const tone = row.trend === 'down' ? 'negative' : terminalToneForDelta(row.change)
            return (
              <div
                key={`${row.symbol}-${row.label}`}
                className="grid grid-cols-[4.5rem_1fr_auto_auto] items-center border-b border-[#2a2a23] py-3 text-[12px]"
              >
                <span className="text-[#a97532]">{row.symbol}</span>
                <span className="truncate uppercase tracking-[0.08em] text-[#d8d4c7]">
                  {row.label}
                </span>
                <span className="bb-mono px-4 tabular-nums text-[#8f8a7a]">{row.priceLabel}</span>
                <span
                  className={cn(
                    'tabular-nums',
                    'bb-mono',
                    tone === 'positive' && 'text-[#3aa76d]',
                    tone === 'negative' && 'text-[#c75346]',
                    tone === 'flat' && 'text-[#8f8a7a]'
                  )}
                >
                  {row.changeLabel}
                </span>
              </div>
            )
          })
        )}
      </div>
    </TerminalPanel>
  )
}

function CashFlowTerminalChart({ cashFlow }: { cashFlow: CashFlowItem[] }) {
  const rows = cashFlow.slice(-12)
  const data = useMemo<ChartData<'line'>>(
    () => ({
      labels: rows.map((row) => row.period),
      datasets: [
        {
          label: 'Income',
          data: rows.map((row) => row.income),
          borderColor: '#21d07a',
          backgroundColor: 'rgba(58, 167, 109, 0.14)',
          borderWidth: 2,
          pointRadius: 0,
          pointHoverRadius: 3,
          pointHoverBorderWidth: 0,
          tension: 0.28,
          fill: true,
        },
        {
          label: 'Expense',
          data: rows.map((row) => row.expense),
          borderColor: '#c28a2c',
          backgroundColor: 'rgba(194, 138, 44, 0.1)',
          borderWidth: 2,
          pointRadius: 0,
          pointHoverRadius: 3,
          pointHoverBorderWidth: 0,
          tension: 0.28,
          fill: true,
        },
      ],
    }),
    [rows]
  )
  const options = useMemo<ChartOptions<'line'>>(
    () => ({
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: {
          display: true,
          align: 'start',
          labels: {
            boxWidth: 8,
            boxHeight: 8,
            color: '#8f8a7a',
            font: {
              family: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
              size: 10,
            },
          },
        },
        tooltip: {
          enabled: true,
          backgroundColor: '#11110f',
          borderColor: '#4a463a',
          borderWidth: 1,
          titleColor: '#ede8dc',
          bodyColor: '#d8d4c7',
          displayColors: true,
        },
      },
      scales: {
        x: {
          border: { color: '#34342d' },
          grid: { color: 'rgba(52,52,45,0.6)' },
          ticks: {
            color: '#777264',
            font: {
              family: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
              size: 10,
            },
            maxRotation: 0,
          },
        },
        y: {
          border: { color: '#34342d' },
          grid: { color: 'rgba(52,52,45,0.78)' },
          ticks: {
            color: '#777264',
            font: {
              family: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
              size: 10,
            },
          },
        },
      },
    }),
    []
  )

  return (
    <div className="h-[360px] w-full min-w-0" role="img" aria-label="Cashflow terminal chart">
      <Line data={data} options={options} />
    </div>
  )
}

function CashFlowPanel({ metrics }: { metrics: ExtendedQuantMetrics | undefined }) {
  const cashFlow = sortCashFlow(metrics?.cash_flow)
  const last = cashFlow[cashFlow.length - 1]
  const avgExpense = numberOrZero(metrics?.avg_monthly_expense)
  const burn = last ? last.expense - last.income : 0
  const burnTone = terminalToneForDelta(burn, false)

  return (
    <TerminalPanel
      code="CF"
      title="Cashflow matrix"
      action={
        <span
          className={cn(
            'tabular-nums',
            burnTone === 'positive' && 'text-[#21d07a]',
            burnTone === 'negative' && 'text-[#ff5f57]'
          )}
        >
          burn {burn >= 0 ? '+' : ''}
          {burn.toFixed(0)}
        </span>
      }
      className="xl:col-span-8"
    >
      <div className="grid gap-4 p-3 lg:grid-cols-[1fr_15rem]">
        <div className="min-w-0 border border-[#2a2a23] bg-[#11110f] p-3">
          {cashFlow.length === 0 ? (
            <div className="flex h-[320px] items-center justify-center text-[12px] uppercase tracking-[0.1em] text-[#777264]">
              Cashflow feed unavailable
            </div>
          ) : (
            <CashFlowTerminalChart cashFlow={cashFlow} />
          )}
        </div>
        <div className="grid content-start gap-3">
          <div className="border border-[#34342d] bg-[#1a1a16] p-3">
            <p className="text-[10px] uppercase tracking-[0.1em] text-[#8f8a7a]">Latest period</p>
            <p className="bb-mono mt-2 text-xl font-semibold text-[#ede8dc]">
              {last?.period ?? 'N/A'}
            </p>
          </div>
          <div className="border border-[#34342d] bg-[#1a1a16] p-3">
            <p className="text-[10px] uppercase tracking-[0.1em] text-[#8f8a7a]">
              Income / Expense
            </p>
            <div className="mt-3 grid gap-2 text-[12px]">
              <div className="flex justify-between gap-3">
                <span className="text-[#3aa76d]">Income</span>
                <span className="bb-mono tabular-nums text-[#d8d4c7]">
                  {numberOrZero(last?.income).toFixed(0)}
                </span>
              </div>
              <div className="flex justify-between gap-3">
                <span className="text-[#c75346]">Expense</span>
                <span className="bb-mono tabular-nums text-[#d8d4c7]">
                  {numberOrZero(last?.expense).toFixed(0)}
                </span>
              </div>
              <div className="flex justify-between gap-3 border-t border-[#34342d] pt-2">
                <span className="text-[#8f8a7a]">Avg expense</span>
                <span className="bb-mono tabular-nums text-[#c28a2c]">{avgExpense.toFixed(0)}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </TerminalPanel>
  )
}

function CategoryPanel({ metrics }: { metrics: ExtendedQuantMetrics | undefined }) {
  const rows = (metrics?.top_expenses ?? [])
    .map(([label, value]) => ({
      label,
      amount: parseQuantTupleAmount(value),
    }))
    .sort((a, b) => b.amount - a.amount)
    .slice(0, 8)
  const max = Math.max(...rows.map((row) => row.amount), 1)

  return (
    <TerminalPanel code="CAT" title="Category heat" className="xl:col-span-4">
      <div className="grid min-h-[386px] content-start gap-3 p-3">
        {rows.length === 0 ? (
          <div className="flex h-40 items-center justify-center border border-dashed border-[#2a2f32] text-[12px] uppercase tracking-[0.16em] text-[#6e7681]">
            No category heat
          </div>
        ) : (
          rows.map((row, index) => (
            <div key={`${row.label}-${index}`} className="group">
              <div className="mb-1 flex items-center justify-between gap-3 text-[11px]">
                <span className="truncate uppercase tracking-[0.12em] text-[#c9d1d9]">
                  {row.label}
                </span>
                <span className="tabular-nums text-[#8b949e]">{row.amount.toFixed(0)}</span>
              </div>
              <div className="h-3 overflow-hidden bg-[#161d26]">
                <div
                  className="h-full bg-[#f5a623] transition-transform duration-700 ease-out group-hover:scale-x-105"
                  style={{ width: `${Math.max(4, (row.amount / max) * 100)}%` }}
                />
              </div>
            </div>
          ))
        )}
      </div>
    </TerminalPanel>
  )
}

function ActivityTape({ rows }: { rows: TransactionResponse[] }) {
  return (
    <TerminalPanel
      code="ACT"
      title="Ledger activity tape"
      action={
        <Link
          to="/transactions"
          className="inline-flex items-center gap-1 text-[#f5a623] hover:text-[#ffd27a]"
        >
          Open <ArrowRight className="size-3" />
        </Link>
      }
      className="xl:col-span-8"
    >
      <div className="grid p-3">
        {rows.length === 0 ? (
          <div className="flex h-40 items-center justify-center border border-dashed border-[#2a2f32] text-[12px] uppercase tracking-[0.16em] text-[#6e7681]">
            No ledger activity
          </div>
        ) : (
          rows.slice(0, 10).map((tx) => {
            const signed =
              tx.type === 'expense'
                ? -Math.abs(tx.amount_base)
                : tx.type === 'income'
                  ? Math.abs(tx.amount_base)
                  : tx.amount_base
            const tone = terminalToneForDelta(signed)
            return (
              <div
                key={tx.id}
                className="grid grid-cols-[5rem_1fr_auto] items-center border-b border-[#1f262e] py-2.5 text-[12px]"
              >
                <span className="text-[#6e7681]">{safeDateLabel(tx.date)}</span>
                <div className="min-w-0 px-3">
                  <p className="truncate text-[#d7dde5]">{tx.description}</p>
                  <p className="truncate text-[10px] uppercase tracking-[0.12em] text-[#6e7681]">
                    {tx.category_path ?? tx.category_name ?? tx.category ?? tx.type}
                  </p>
                </div>
                <span
                  className={cn(
                    'tabular-nums',
                    tone === 'positive' && 'text-[#21d07a]',
                    tone === 'negative' && 'text-[#ff5f57]',
                    tone === 'flat' && 'text-[#8b949e]'
                  )}
                >
                  {signed >= 0 ? '+' : ''}
                  {signed.toFixed(2)}
                </span>
              </div>
            )
          })
        )}
      </div>
    </TerminalPanel>
  )
}

function PaymentRadar({ subscriptions }: { subscriptions: SubscriptionResponse[] }) {
  const upcoming = [...subscriptions]
    .filter((subscription) => subscription.active)
    .sort((a, b) => a.next_due_date.localeCompare(b.next_due_date))
    .slice(0, 6)

  return (
    <TerminalPanel code="PAY" title="Payment radar" className="xl:col-span-4">
      <div className="grid min-h-[335px] content-start gap-3 p-3">
        {upcoming.length === 0 ? (
          <div className="flex h-40 items-center justify-center border border-dashed border-[#2a2f32] text-[12px] uppercase tracking-[0.16em] text-[#6e7681]">
            No active payment radar
          </div>
        ) : (
          upcoming.map((subscription) => (
            <div key={subscription.id} className="border border-[#1f262e] bg-[#0d1218] p-3">
              <div className="flex items-start justify-between gap-3 text-[12px]">
                <span className="min-w-0 truncate uppercase tracking-[0.12em] text-[#d7dde5]">
                  {subscription.name}
                </span>
                <span className="tabular-nums text-[#f5a623]">
                  {subscription.amount.toFixed(2)}
                </span>
              </div>
              <div className="mt-2 flex items-center justify-between gap-3 text-[10px] uppercase tracking-[0.14em] text-[#6e7681]">
                <span>{safeDateLabel(subscription.next_due_date)}</span>
                <span>{subscription.frequency}</span>
              </div>
            </div>
          ))
        )}
      </div>
    </TerminalPanel>
  )
}

function SystemFooter() {
  return (
    <div className="bb-panel flex flex-col gap-3 border border-[#2a2f32] bg-[#090d12] p-4 text-[11px] uppercase tracking-[0.16em] text-[#8b949e] md:flex-row md:items-center md:justify-between xl:col-span-12">
      <div className="flex flex-wrap items-center gap-4">
        <span className="inline-flex items-center gap-2 text-[#21d07a]">
          <RadioTower className="size-4" />
          Data live
        </span>
        <span className="inline-flex items-center gap-2">
          <DatabaseZap className="size-4 text-[#f5a623]" />
          Quant deepscan source
        </span>
        <span className="inline-flex items-center gap-2">
          <ShieldAlert className="size-4 text-[#6e7681]" />
          Classic route preserved
        </span>
      </div>
      <Link
        to="/quant"
        className="inline-flex items-center gap-2 text-[#f5a623] hover:text-[#ffd27a]"
      >
        Switch to classic overview <ArrowRight className="size-3" />
      </Link>
    </div>
  )
}

function BloombergOverviewScreen({
  marketData,
}: {
  marketData?: MarketDataResponse | null
}) {
  const { currency: savedReportingCurrency } = useReportingCurrency()
  const rootRef = useRef<HTMLDivElement>(null)
  const { data: quantReport, isLoading: quantLoading } = useQuantDeepscan(BLOOMBERG_CASHFLOW_MONTHS)
  const { data: goalsData, isLoading: goalsLoading } = useGoals(false)
  const { data: txData } = useTransactionsList({ page: 1, limit: 25 })
  const { data: subData } = useSubscriptions(true)

  useGSAP(
    () => {
      const scroller = rootRef.current
      if (!scroller || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return

      gsap.from('.bb-reveal-word', {
        opacity: 0.1,
        yPercent: 18,
        stagger: 0.04,
        duration: 0.7,
        ease: 'power3.out',
      })

      const panels = gsap.utils.toArray<HTMLElement>('.bb-panel', scroller)
      const animations = panels.map((panel) =>
        gsap.fromTo(
          panel,
          { opacity: 0.28, y: 28, scale: 0.985 },
          {
            opacity: 1,
            y: 0,
            scale: 1,
            ease: 'none',
            scrollTrigger: {
              trigger: panel,
              scroller,
              start: 'top 92%',
              end: 'top 52%',
              scrub: 0.7,
            },
          }
        )
      )

      return () => {
        for (const animation of animations) {
          animation.scrollTrigger?.kill()
          animation.kill()
        }
      }
    },
    { scope: rootRef }
  )

  const metrics = quantReport?.metrics as ExtendedQuantMetrics | undefined
  const reportingCurrency = savedReportingCurrency ?? ''
  const savingsKpi = useMemo(
    () => aggregateSavingsGoalKpi(goalsData?.goals, reportingCurrency),
    [goalsData?.goals, reportingCurrency]
  )

  return (
    <div
      ref={rootRef}
      className="h-full overflow-y-auto overflow-x-hidden bg-[#050608] text-[#d7dde5]"
    >
      <div className="flex w-full max-w-full flex-col gap-3 p-2 sm:p-3 lg:p-4">
        <section className="bb-panel border border-[#2a2f32] bg-[#090d12]">
          <div className="grid min-h-9 grid-cols-1 border-b border-[#2a2f32] text-[11px] uppercase tracking-[0.16em] md:grid-cols-[auto_1fr_auto]">
            <div className="flex items-center gap-2 border-b border-[#2a2f32] px-3 py-2 md:border-r md:border-b-0">
              <span className="bg-[#b01818] px-2 py-0.5 font-semibold text-white">OVR</span>
              <span className="text-[#d7dde5]">Accounts Overview</span>
            </div>
            <div className="flex min-w-0 items-center px-3 py-2 text-[#8b949e]">
              <span className="truncate">
                Net worth, cashflow matrix, expense heat, ledger tape, payment radar
              </span>
            </div>
            <div className="flex items-center gap-3 border-t border-[#2a2f32] px-3 py-2 text-[#6e7681] md:border-t-0 md:border-l">
              <span>Source: Quant Deepscan</span>
              <span className="text-[#21d07a]">Live</span>
            </div>
          </div>
        </section>

        <div className="grid w-full grid-flow-dense gap-3 xl:grid-cols-12">
          <NetWorthCommandDeck
            report={quantReport}
            savingsKpi={savingsKpi}
            isLoading={quantLoading || goalsLoading}
          />
          <MarketPulsePanel marketData={marketData} />
          <CashFlowPanel metrics={metrics} />
          <CategoryPanel metrics={metrics} />
          <ActivityTape rows={txData?.transactions ?? []} />
          <PaymentRadar subscriptions={subData?.items ?? []} />
          <SystemFooter />
        </div>
      </div>
    </div>
  )
}

export function BloombergQuantPage({ marketData, marketLoading = false }: BloombergQuantPageProps) {
  return (
    <BloombergShell marketData={marketData} marketLoading={marketLoading}>
      <BloombergOverviewScreen marketData={marketData} />
    </BloombergShell>
  )
}

export default BloombergQuantPage
