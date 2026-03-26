import { Button } from '@/components/ui/Button'
import { Card, CardContent } from '@/components/ui/Card'
import { cn } from '@/lib/utils'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { motion, useReducedMotion } from 'framer-motion'

const FREQUENCY_LABEL: Record<string, string> = {
  weekly: 'Weekly',
  monthly: 'Monthly',
  quarterly: 'Quarterly',
  yearly: 'Yearly',
}

interface SubscriptionCardProps {
  subscription: SubscriptionResponse
  index?: number
  onEdit: (sub: SubscriptionResponse) => void
  onDelete: (sub: SubscriptionResponse) => void
}

function getDueText(daysUntilBilling: number, dateLabel: string): string {
  if (daysUntilBilling < 0) return `Overdue by ${Math.abs(daysUntilBilling)}d`
  if (daysUntilBilling === 0) return 'Due today'
  return `Due in ${daysUntilBilling}d · ${dateLabel}`
}

export function SubscriptionCard({
  subscription: sub,
  index = 0,
  onEdit,
  onDelete,
}: SubscriptionCardProps) {
  const reduceMotion = useReducedMotion()
  const currencySymbol = sub.currency === 'HKD' ? 'HK$' : sub.currency

  const daysUntilBilling = Math.ceil(
    (new Date(sub.next_billing_date).getTime() - Date.now()) / (1000 * 60 * 60 * 24)
  )

  const dueStateClass =
    daysUntilBilling < 0
      ? 'text-red-600'
      : daysUntilBilling <= 3
        ? 'text-amber-600'
        : 'text-zinc-500'

  return (
    <motion.article
      layout
      initial={reduceMotion ? undefined : { opacity: 0, y: 20 }}
      animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
      transition={
        reduceMotion
          ? { duration: 0 }
          : { delay: index * 0.04, type: 'spring', stiffness: 240, damping: 24 }
      }
    >
      <Card
        className={cn(
          'group border-0 bg-white shadow-none outline-none ring-0 transition-colors duration-300 hover:bg-white',
          !sub.active && 'opacity-55'
        )}
      >
        <CardContent className="space-y-7 p-7 font-sans tracking-[-0.01em]">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0 space-y-2">
              <h3 className="truncate text-xl font-medium leading-tight text-zinc-900">
                {sub.name}
              </h3>
              <div className="flex flex-wrap items-center gap-2 text-sm text-zinc-500">
                <span>{FREQUENCY_LABEL[sub.frequency] ?? sub.frequency}</span>
                {sub.auto_post && <span>· auto</span>}
                {!sub.active && <span>· inactive</span>}
              </div>
            </div>

            <div className="shrink-0 text-right">
              <p className="text-xs text-zinc-500">{currencySymbol}</p>
              <p className="text-3xl font-semibold tracking-tight text-zinc-900 tabular-nums">
                {sub.amount.toLocaleString()}
              </p>
            </div>
          </div>

          <p className={cn('text-sm', dueStateClass)}>
            {getDueText(daysUntilBilling, sub.next_billing_date)}
          </p>

          <div className="flex items-center justify-end gap-2 opacity-100 transition-all duration-300 md:translate-y-1 md:opacity-0 md:group-hover:translate-y-0 md:group-hover:opacity-100">
            <Button variant="ghost" size="sm" onClick={() => onEdit(sub)}>
              Edit
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="text-red-600 hover:bg-red-50 hover:text-red-700"
              onClick={() => onDelete(sub)}
            >
              Delete
            </Button>
          </div>
        </CardContent>
      </Card>
    </motion.article>
  )
}
