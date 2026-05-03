import { Card, CardContent } from '@/components/ui/Card'
import { cn } from '@/lib/utils'
import type { InstallmentResponse } from '@/shared/api/generated/model'
import { motion, useReducedMotion } from 'framer-motion'
import { collectDueWithin, formatMoney, normalizeMonthlyAmount, outstandingAmount } from './utils'

interface InstallmentStatRailProps {
  installments: InstallmentResponse[]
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
        className={cn('border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none')}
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

export function InstallmentStatRail({
  installments,
  baseCurrency = 'HKD',
}: InstallmentStatRailProps) {
  const active = installments.filter((p) => (p.status ?? 'active') === 'active')
  const inactiveCount = installments.length - active.length

  const monthlyEquivalent = active.reduce((sum, p) => sum + normalizeMonthlyAmount(p), 0)
  const outstanding = active.reduce((sum, p) => sum + outstandingAmount(p), 0)

  const dueIn7 = collectDueWithin(active, 7)
  const dueIn7Total = dueIn7.reduce((sum, item) => sum + item.installment.installment_amount, 0)

  const activeMeta =
    inactiveCount > 0
      ? `${active.length} of ${installments.length} · ${inactiveCount} closed`
      : active.length > 0
        ? `${active.length} active · all live`
        : 'No active plans'

  const dueMeta =
    dueIn7.length === 0
      ? 'Calm week ahead · no charges'
      : `${formatMoney(dueIn7Total, baseCurrency)} clearing`

  const outstandingMeta =
    active.length === 0
      ? 'Nothing left to clear'
      : `Across ${active.length} ${active.length === 1 ? 'plan' : 'plans'}`

  return (
    <section
      aria-label="Installment overview"
      className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      <KpiCard
        index={0}
        label="Monthly equivalent"
        value={formatMoney(monthlyEquivalent, baseCurrency)}
        meta="Normalized across all cadences"
      />
      <KpiCard
        index={1}
        label="Outstanding"
        value={formatMoney(outstanding, baseCurrency)}
        meta={outstandingMeta}
      />
      <KpiCard index={2} label="Active plans" value={String(active.length)} meta={activeMeta} />
      <KpiCard index={3} label="Due in 7 days" value={String(dueIn7.length)} meta={dueMeta} />
    </section>
  )
}
