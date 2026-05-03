import { Card, CardContent } from '@/components/ui/Card'
import { cn } from '@/lib/utils'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { motion, useReducedMotion } from 'framer-motion'
import {
  collectUpcomingBills,
  formatMoney,
  normalizeMonthlyAmount,
  normalizeYearlyAmount,
} from './utils'

interface SubscriptionStatRailProps {
  subscriptions: SubscriptionResponse[]
  baseCurrency?: string
}

interface KpiCardProps {
  label: string
  value: string
  meta: string
  index: number
}

function KpiCard({ label, value, meta, index }: KpiCardProps) {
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
          'border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none'
        )}
      >
        <div className="flex flex-col">
          <div className="flex h-[29px] w-full items-center px-1">
            <span className="min-w-0 truncate text-xs font-normal text-muted-foreground">
              {label}
            </span>
          </div>
          <Card className="border-zinc-200/80 bg-white shadow-sm">
            <CardContent className="flex h-[130px] flex-col justify-between p-4">
              <p className="text-4xl font-light tabular-nums tracking-tight text-foreground">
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

export function SubscriptionStatRail({
  subscriptions,
  baseCurrency = 'HKD',
}: SubscriptionStatRailProps) {
  const active = subscriptions.filter((sub) => sub.active)

  const monthlyBurn = active.reduce((sum, sub) => sum + normalizeMonthlyAmount(sub), 0)
  const yearlyCommitment = active.reduce((sum, sub) => sum + normalizeYearlyAmount(sub), 0)
  const upcoming7d = collectUpcomingBills(active, 7)
  const upcoming7dTotal = upcoming7d.reduce((sum, bill) => sum + bill.subscription.amount, 0)

  const inactiveCount = subscriptions.length - active.length
  const activeMeta =
    inactiveCount > 0
      ? `${active.length} of ${subscriptions.length} · ${inactiveCount} paused`
      : `${active.length} active · all live`

  const dueMeta =
    upcoming7d.length === 0
      ? 'Calm week ahead · no bills'
      : `${formatMoney(upcoming7dTotal, baseCurrency)} clearing`

  return (
    <section
      aria-label="Subscription overview"
      className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      <KpiCard
        index={0}
        label="Monthly burn"
        value={formatMoney(monthlyBurn, baseCurrency)}
        meta="Normalized across all cadences"
      />
      <KpiCard
        index={1}
        label="Annualized"
        value={formatMoney(yearlyCommitment, baseCurrency)}
        meta="12-month forward commitment"
      />
      <KpiCard
        index={2}
        label="Active roster"
        value={String(active.length)}
        meta={activeMeta}
      />
      <KpiCard
        index={3}
        label="Due in 7 days"
        value={String(upcoming7d.length)}
        meta={dueMeta}
      />
    </section>
  )
}
