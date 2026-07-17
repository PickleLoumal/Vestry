import { MoneyParts } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import { cn } from '@/lib/utils'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import type { ReactNode } from 'react'

/** Sentinel from the backend meaning "income-stable, non-depleting" runway. */
const RUNWAY_STABLE_THRESHOLD = 9000

function KpiCard({
  label,
  meta,
  value,
  sub,
}: {
  label: string
  meta?: string
  value: ReactNode
  sub?: { text: string; tone?: 'neutral' | 'positive' | 'negative' }
}) {
  return (
    <MetricCard layout="kpi" label={label} meta={meta}>
      <p className="min-w-0 truncate text-[28px] font-light leading-none tabular-nums tracking-tight text-foreground">
        {value}
      </p>
      {sub ? (
        <p
          className={cn(
            'min-w-0 truncate text-[11px] tabular-nums text-muted-foreground',
            sub.tone === 'positive' && 'text-emerald-600',
            sub.tone === 'negative' && 'text-rose-600'
          )}
        >
          {sub.text}
        </p>
      ) : null}
    </MetricCard>
  )
}

export interface AccountsSummaryKpiRowProps {
  reportingCurrency: string
  netWorth: number | null
  liquidAssets: number | null
  /** Average monthly burn (positive magnitude). */
  burnRate: number | null
  runwayMonths: number | null
  runwayStatus?: string | null
  momChange?: number | null
}

type Tone = 'neutral' | 'positive' | 'negative'

function formatRunway(runwayMonths: number | null): string {
  if (runwayMonths == null) return '—'
  if (runwayMonths >= RUNWAY_STABLE_THRESHOLD) return 'Stable'
  const rounded = Math.round(runwayMonths)
  return `${rounded} ${rounded === 1 ? 'month' : 'months'}`
}

function runwaySubModel(
  runwayStatus: string | null | undefined
): { text: string; tone: Tone } | undefined {
  const status = runwayStatus?.trim()
  if (!status) return undefined
  const lowered = status.toLowerCase()
  const tone: Tone = lowered === 'critical' || lowered === 'warning' ? 'negative' : 'neutral'
  return { text: status, tone }
}

function momSubModel(
  momChange: number | null | undefined
): { text: string; tone: Tone } | undefined {
  if (momChange == null) return undefined
  const positive = momChange >= 0
  return {
    text: `${positive ? '+' : ''}${momChange.toFixed(1)}% vs prior month`,
    tone: positive ? 'positive' : 'negative',
  }
}

function cashSubModel(
  liquidAssets: number | null,
  netWorth: number | null
): { text: string; tone: Tone } | undefined {
  if (liquidAssets == null || netWorth == null || netWorth <= 0) return undefined
  return { text: `${Math.round((liquidAssets / netWorth) * 100)}% of net worth`, tone: 'neutral' }
}

function burnSubModel(burnRate: number | null): { text: string; tone: Tone } | undefined {
  if (burnRate == null || burnRate <= 0) return { text: 'No outflow tracked', tone: 'neutral' }
  return undefined
}

export function AccountsSummaryKpiRow({
  reportingCurrency,
  netWorth,
  liquidAssets,
  burnRate,
  runwayMonths,
  runwayStatus,
  momChange,
}: AccountsSummaryKpiRowProps) {
  const moneyValue = (amount: number, sign = '') => (
    <MoneyParts
      amount={amount}
      currency={reportingCurrency}
      sign={sign}
      options={currencyMoneyOptions(reportingCurrency)}
      currencyClassName="text-[0.58em] text-zinc-400"
      minorClassName="text-[0.72em] text-zinc-500"
    />
  )

  const netValue = netWorth == null ? '—' : moneyValue(netWorth)
  const cashValue = liquidAssets == null ? '—' : moneyValue(liquidAssets)
  const burnValue =
    burnRate == null || burnRate <= 0 ? moneyValue(0) : moneyValue(Math.abs(burnRate), '−')

  return (
    <section
      aria-label="Accounts summary"
      className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      <KpiCard label="Net worth" value={netValue} sub={momSubModel(momChange)} />
      <KpiCard
        label="Cash"
        meta="Liquid"
        value={cashValue}
        sub={cashSubModel(liquidAssets, netWorth)}
      />
      <KpiCard label="Burn" meta="Avg / mo" value={burnValue} sub={burnSubModel(burnRate)} />
      <KpiCard
        label="Runway"
        value={formatRunway(runwayMonths)}
        sub={runwaySubModel(runwayStatus)}
      />
    </section>
  )
}
