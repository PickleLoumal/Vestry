import { Card, CardContent } from '@/components/ui/Card'
import { cn, formatCurrency } from '@/lib/utils'

/** Sentinel from the backend meaning "income-stable, non-depleting" runway. */
const RUNWAY_STABLE_THRESHOLD = 9000

function KpiCard({
  label,
  meta,
  value,
  sub,
  tone = 'neutral',
}: {
  label: string
  meta?: string
  value: string
  sub?: { text: string; tone?: 'neutral' | 'positive' | 'negative' }
  tone?: 'neutral' | 'positive' | 'negative'
}) {
  return (
    <Card className="rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]">
      <div className="flex h-[29px] items-center justify-between gap-3 px-1">
        <span className="min-w-0 truncate text-xs font-normal text-muted-foreground">{label}</span>
        {meta ? (
          <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground/70">{meta}</span>
        ) : null}
      </div>
      <Card className="relative overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.025),0_5px_14px_rgba(0,0,0,0.03)] ring-1 ring-black/[0.02]">
        <CardContent className="flex h-[96px] flex-col justify-center gap-1.5 p-4">
          <p
            className={cn(
              'min-w-0 truncate text-3xl font-light leading-none tabular-nums tracking-tight text-foreground',
              tone === 'positive' && 'text-emerald-600',
              tone === 'negative' && 'text-red-600'
            )}
          >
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
        </CardContent>
      </Card>
    </Card>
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

function netTone(netWorth: number | null): Tone {
  if (netWorth == null || netWorth === 0) return 'neutral'
  return netWorth > 0 ? 'positive' : 'negative'
}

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
  const formatMoney = (value: number) =>
    formatCurrency(value, reportingCurrency, {
      minimumFractionDigits: 0,
      maximumFractionDigits: 0,
    })

  const netValue = netWorth == null ? '—' : formatMoney(netWorth)
  const cashValue = liquidAssets == null ? '—' : formatMoney(liquidAssets)
  const burnValue =
    burnRate == null || burnRate <= 0 ? formatMoney(0) : `-${formatMoney(Math.abs(burnRate))}`

  return (
    <section
      aria-label="Accounts summary"
      className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      <KpiCard
        label="Net worth"
        value={netValue}
        tone={netTone(netWorth)}
        sub={momSubModel(momChange)}
      />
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
