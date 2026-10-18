import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { motion, useReducedMotion } from 'framer-motion'
import { Pencil, Trash2 } from '@/components/icons/AppIcons'
import { Link } from 'react-router'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import {
  FREQUENCY_SHORT,
  classifyDue,
  daysUntil,
  formatDateLabel,
  getCurrencySymbol,
  getDueText,
} from './utils'

interface SubscriptionCardProps {
  subscription: SubscriptionResponse
  index?: number
  /** Display name of the charging account (resolved by the parent). */
  accountName?: string
  onEdit: (sub: SubscriptionResponse) => void
  onDelete: (sub: SubscriptionResponse) => void
}

const DUE_TEXT: Record<string, string> = {
  overdue: 'text-rose-ink',
  today: 'text-foreground font-medium',
  soon: 'text-foreground',
  normal: 'text-muted-foreground',
}

export function SubscriptionCard({
  subscription: sub,
  index = 0,
  accountName,
  onEdit,
  onDelete,
}: SubscriptionCardProps) {
  const reduceMotion = useReducedMotion()
  const currencySymbol = getCurrencySymbol(sub.currency)
  const days = sub.next_due_date ? daysUntil(sub.next_due_date) : Number.POSITIVE_INFINITY
  const dueState = classifyDue(days)
  const dueTextClass = DUE_TEXT[dueState]
  const dateLabel = sub.next_due_date ? formatDateLabel(sub.next_due_date) : 'No upcoming charge'
  const cadence =
    FREQUENCY_SHORT[sub.schedule.frequency] ?? `/${sub.schedule.frequency.slice(0, 2)}`

  return (
    <motion.div
      layout
      initial={reduceMotion ? undefined : { opacity: 0, y: 12 }}
      animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
      transition={
        reduceMotion
          ? { duration: 0 }
          : { delay: index * 0.025, type: 'spring', stiffness: 260, damping: 26 }
      }
      className={cn(
        'group relative flex items-center gap-4 border-b border-border/60 px-2 py-3.5 transition-colors duration-200 last:border-b-0',
        'hover:bg-surface-soft/60',
        !sub.active && 'opacity-55'
      )}
    >
      {/* Stretched link covers the whole row; action buttons sit above it via z-index. */}
      <Link
        to={`/subscriptions/${sub.id}`}
        aria-label={`Open ${sub.name} subscription details`}
        className={cn(
          'absolute inset-0 z-0 rounded-sm',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background'
        )}
      />

      {/* Left rail: brand mark */}
      <div className="pointer-events-none relative">
        <SubscriptionBrandMark
          name={sub.name}
          sourceUrl={sub.source_url}
          iconSource={sub.icon_source}
          iconUrl={sub.icon_url}
          size="md"
          dimmed={!sub.active}
        />
      </div>

      {/* Identity column */}
      <div className="pointer-events-none flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex items-center gap-2">
          <h3 className="truncate text-[14px] font-medium leading-tight text-foreground">
            {sub.name}
          </h3>
          {sub.auto_post && (
            <span className="hidden shrink-0 rounded-sm border border-border/70 bg-background px-1.5 py-px text-[10px] font-normal text-muted-foreground sm:inline-block">
              Auto
            </span>
          )}
          {!sub.active && (
            <span className="shrink-0 rounded-sm bg-muted px-1.5 py-px text-[10px] font-normal text-muted-foreground">
              Paused
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 text-xs">
          <span className={cn('tabular-nums', dueTextClass)}>{getDueText(days, dateLabel)}</span>
          {accountName && (
            <>
              <span className="text-muted-foreground/40" aria-hidden>
                ·
              </span>
              <span className="truncate text-muted-foreground">{accountName}</span>
            </>
          )}
        </div>
      </div>

      {/* Cadence chip (desktop) */}
      <div className="pointer-events-none hidden w-12 items-center justify-center md:flex">
        <span className="rounded-md border border-border/60 px-1.5 py-1 text-[10px] uppercase tracking-[0.16em] text-muted-foreground">
          {cadence}
        </span>
      </div>

      {/* Amount column (right-aligned, tabular) */}
      <div className="pointer-events-none flex flex-col items-end gap-0.5">
        <p className="text-[17px] font-light leading-none tabular-nums tracking-tight text-foreground">
          {currencySymbol}
          {sub.amount.toLocaleString()}
        </p>
        <p className="text-[10px] uppercase tracking-[0.14em] text-muted-foreground/70">
          {sub.currency}
        </p>
      </div>

      {/* Hover-revealed actions — kept above the stretched link via z-10 + relative. */}
      <div
        className={cn(
          'relative z-10 flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity duration-200',
          'group-hover:opacity-100 group-focus-within:opacity-100'
        )}
      >
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={`Edit ${sub.name}`}
          className="text-muted-foreground hover:bg-muted hover:text-foreground"
          onClick={(e) => {
            e.stopPropagation()
            onEdit(sub)
          }}
        >
          <Pencil className="size-3.5" />
        </Button>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={`Delete ${sub.name}`}
          className="text-muted-foreground hover:bg-rose-soft hover:text-rose-ink"
          onClick={(e) => {
            e.stopPropagation()
            onDelete(sub)
          }}
        >
          <Trash2 className="size-3.5" />
        </Button>
      </div>
    </motion.div>
  )
}
