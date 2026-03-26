import { Button } from '@/components/ui/Button'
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

  const dueClass =
    daysUntilBilling < 0
      ? 'text-destructive'
      : daysUntilBilling <= 3
        ? 'font-medium text-foreground'
        : 'text-muted-foreground'

  const metaParts = [
    FREQUENCY_LABEL[sub.frequency] ?? sub.frequency,
    sub.auto_post ? 'Auto-post' : null,
    !sub.active ? 'Inactive' : null,
  ].filter(Boolean)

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
      <div
        className={cn(
          'group rounded-xl px-5 py-4 transition-colors duration-200 hover:bg-muted/50',
          !sub.active && 'opacity-55'
        )}
      >
        <div className="flex items-start justify-between gap-4">
          <div className="flex min-w-0 flex-col gap-1">
            <h3 className="truncate text-[15px] font-medium leading-tight text-foreground">
              {sub.name}
            </h3>
            <p className="text-xs text-muted-foreground">{metaParts.join(' · ')}</p>
          </div>
          <p className="shrink-0 text-xl font-semibold tracking-tight tabular-nums text-foreground">
            {currencySymbol} {sub.amount.toLocaleString()}
          </p>
        </div>
        <div className="mt-3 flex items-center justify-between">
          <p className={cn('text-xs', dueClass)}>
            {getDueText(daysUntilBilling, sub.next_billing_date)}
          </p>
          <div className="flex gap-1">
            <Button
              variant="ghost"
              size="sm"
              className="h-7 px-2 text-xs text-muted-foreground"
              onClick={() => onEdit(sub)}
            >
              Edit
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="h-7 px-2 text-xs text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
              onClick={() => onDelete(sub)}
            >
              Delete
            </Button>
          </div>
        </div>
      </div>
    </motion.article>
  )
}
