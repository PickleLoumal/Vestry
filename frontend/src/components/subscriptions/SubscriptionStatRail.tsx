import { Card, CardContent } from '@/components/ui/Card'
import { cn } from '@/lib/utils'
import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { motion, useReducedMotion } from 'framer-motion'
import {
  type ConvertedMoneySummary,
  summarizeConvertedMoney,
  summarizeConvertedSubscriptionPeriod,
} from './currency'
import { collectUpcomingBills, formatMoney } from './utils'

interface SubscriptionStatRailProps {
  subscriptions: SubscriptionResponse[]
  baseCurrency?: string
  fxRates?: MarketQuote[]
  layout?: 'grid' | 'vertical'
}

interface KpiCardProps {
  label: string
  value: string
  meta: string
  index: number
  compact?: boolean
}

function KpiCard({ label, value, meta, index, compact = false }: KpiCardProps) {
  const reduceMotion = useReducedMotion()

  return (
    <motion.div
      initial={reduceMotion ? undefined : { opacity: 0, y: 8 }}
      animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
      transition={
        reduceMotion
          ? { duration: 0 }
          : { delay: 0.04 + index * 0.04, duration: 0.32, ease: 'easeOut' }
      }
    >
      <Card
        className={cn(
          'w-full rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]'
        )}
      >
        <div className="flex flex-col">
          <div className="flex h-[29px] w-full items-center px-1">
            <span className="min-w-0 truncate text-xs font-normal text-muted-foreground">
              {label}
            </span>
          </div>
          <Card className="rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.025),0_5px_14px_rgba(0,0,0,0.03)] ring-1 ring-black/[0.02]">
            <CardContent
              className={cn(
                'flex flex-col justify-between p-4',
                compact ? 'h-[102px]' : 'h-[130px]'
              )}
            >
              <p
                className={cn(
                  'min-w-0 truncate font-light leading-none tabular-nums tracking-tight text-foreground',
                  compact ? 'text-3xl' : 'text-4xl'
                )}
              >
                {value}
              </p>
              <p className="text-xs leading-snug text-muted-foreground">{meta}</p>
            </CardContent>
          </Card>
        </div>
      </Card>
    </motion.div>
  )
}

function formatSummaryAmount(summary: ConvertedMoneySummary, currency: string): string {
  if (summary.totalCount > 0 && summary.convertedCount === 0) return 'FX pending'
  const suffix = summary.convertedCount === summary.totalCount ? '' : '+'
  return `${formatMoney(summary.amount, currency)}${suffix}`
}

function appendFxPending(meta: string, summary: ConvertedMoneySummary): string {
  if (summary.missingCurrencies.length === 0) return meta
  return `${meta} · ${summary.missingCurrencies.join('/')} FX pending`
}

export function SubscriptionStatRail({
  subscriptions,
  baseCurrency = 'HKD',
  fxRates,
  layout = 'grid',
}: SubscriptionStatRailProps) {
  const active = subscriptions.filter((sub) => sub.active)

  const monthlyBurn = summarizeConvertedSubscriptionPeriod(active, baseCurrency, fxRates, 'monthly')
  const yearlyCommitment = summarizeConvertedSubscriptionPeriod(
    active,
    baseCurrency,
    fxRates,
    'yearly'
  )
  const upcoming7d = collectUpcomingBills(active, 7)
  const upcoming7dTotal = summarizeConvertedMoney(
    upcoming7d,
    baseCurrency,
    fxRates,
    (bill) => bill.subscription.amount,
    (bill) => bill.subscription.currency
  )

  const inactiveCount = subscriptions.length - active.length
  const activeMeta =
    inactiveCount > 0
      ? `${active.length} of ${subscriptions.length} · ${inactiveCount} paused`
      : `${active.length} active · all live`

  const dueMeta =
    upcoming7d.length === 0
      ? 'Calm week ahead · no bills'
      : `${formatSummaryAmount(upcoming7dTotal, baseCurrency)} clearing`

  return (
    <section
      aria-label="Subscription overview"
      className={cn(
        'w-full',
        layout === 'vertical'
          ? 'flex flex-col items-stretch gap-2'
          : 'grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4'
      )}
    >
      <KpiCard
        index={0}
        label="Monthly burn"
        value={formatSummaryAmount(monthlyBurn, baseCurrency)}
        meta={appendFxPending('Normalized across all cadences', monthlyBurn)}
        compact={layout === 'vertical'}
      />
      <KpiCard
        index={1}
        label="Annualized"
        value={formatSummaryAmount(yearlyCommitment, baseCurrency)}
        meta={appendFxPending('12-month forward commitment', yearlyCommitment)}
        compact={layout === 'vertical'}
      />
      <KpiCard
        index={2}
        label="Active roster"
        value={String(active.length)}
        meta={activeMeta}
        compact={layout === 'vertical'}
      />
      <KpiCard
        index={3}
        label="Due in 7 days"
        value={String(upcoming7d.length)}
        meta={dueMeta}
        compact={layout === 'vertical'}
      />
    </section>
  )
}
