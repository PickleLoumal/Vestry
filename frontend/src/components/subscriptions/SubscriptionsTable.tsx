import { Button } from '@/components/ui/Button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { Pencil, Trash2 } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import {
  FREQUENCY_SHORT,
  classifyDue,
  daysUntil,
  formatDateLabel,
  getCurrencySymbol,
  getDueText,
} from './utils'

interface SubscriptionsTableProps {
  subscriptions: SubscriptionResponse[]
  /** Map of `account_id` → display name. Missing entries render `—`. */
  accountNameById: Map<string, string>
  onEdit: (sub: SubscriptionResponse) => void
  onDelete: (sub: SubscriptionResponse) => void
}

const DUE_CLASSES: Record<string, string> = {
  overdue: 'text-rose-600 font-medium',
  today: 'text-foreground font-medium',
  soon: 'text-foreground',
  normal: 'text-muted-foreground',
}

const DUE_DOT: Record<string, string> = {
  overdue: 'bg-rose-500',
  today: 'bg-rose-500',
  soon: 'bg-amber-500',
  normal: 'bg-zinc-300',
}

/**
 * Compact, dense schedule view of all subscriptions in a group.
 * Row click navigates to the detail page; action buttons stop propagation.
 */
export function SubscriptionsTable({
  subscriptions,
  accountNameById,
  onEdit,
  onDelete,
}: SubscriptionsTableProps) {
  const navigate = useNavigate()

  return (
    <Table className="text-[13px]">
      <TableHeader>
        <TableRow className="border-zinc-200/70 hover:bg-transparent">
          <TableHead className="h-8 px-2 text-[9px] font-normal uppercase tracking-[0.15em] text-muted-foreground/70">
            Vendor
          </TableHead>
          <TableHead className="hidden h-8 px-2 text-[9px] font-normal uppercase tracking-[0.15em] text-muted-foreground/70 md:table-cell">
            Account
          </TableHead>
          <TableHead className="h-8 w-[88px] px-2 text-[9px] font-normal uppercase tracking-[0.15em] text-muted-foreground/70">
            Cadence
          </TableHead>
          <TableHead className="h-8 px-2 text-[9px] font-normal uppercase tracking-[0.15em] text-muted-foreground/70">
            Next charge
          </TableHead>
          <TableHead className="h-8 px-2 pr-1 text-right text-[9px] font-normal uppercase tracking-[0.15em] text-muted-foreground/70">
            Amount
          </TableHead>
          <TableHead className="h-8 w-[64px] px-1" aria-label="Actions" />
        </TableRow>
      </TableHeader>
      <TableBody>
        {subscriptions.map((sub) => {
          const days = daysUntil(sub.next_billing_date)
          const dueState = classifyDue(days)
          const dueText = getDueText(days, formatDateLabel(sub.next_billing_date))
          const cadence = FREQUENCY_SHORT[sub.frequency] ?? sub.frequency.slice(0, 2).toUpperCase()
          const symbol = getCurrencySymbol(sub.currency)
          const accountName = accountNameById.get(sub.account_id) ?? '—'

          return (
            <TableRow
              key={sub.id}
              tabIndex={0}
              onClick={() => navigate(`/subscriptions/${sub.id}`)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault()
                  navigate(`/subscriptions/${sub.id}`)
                }
              }}
              className={cn(
                'group cursor-pointer border-zinc-200/60 hover:bg-zinc-50/70',
                'focus-visible:outline-none focus-visible:bg-zinc-50/70 focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-zinc-300',
                !sub.active && 'opacity-55'
              )}
            >
              {/* Vendor */}
              <TableCell className="px-2 py-2.5">
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className="relative shrink-0">
                    <SubscriptionBrandMark name={sub.name} size="sm" dimmed={!sub.active} />
                    {sub.active && (
                      <span
                        aria-hidden="true"
                        className={cn(
                          'absolute -right-0.5 -top-0.5 h-1.5 w-1.5 rounded-full ring-2 ring-white',
                          DUE_DOT[dueState]
                        )}
                      />
                    )}
                  </span>
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span className="truncate font-medium text-foreground">{sub.name}</span>
                    {sub.auto_post && (
                      <span className="hidden shrink-0 rounded-[3px] border border-zinc-200/50 px-1 py-px text-[9px] font-normal uppercase tracking-wider text-muted-foreground/70 sm:inline-block">
                        Auto
                      </span>
                    )}
                    {!sub.active && (
                      <span className="shrink-0 rounded-[3px] bg-zinc-100 px-1 py-px text-[9px] font-normal uppercase tracking-wider text-muted-foreground">
                        Paused
                      </span>
                    )}
                  </div>
                </div>
              </TableCell>

              {/* Account */}
              <TableCell className="hidden px-2 py-2.5 text-muted-foreground md:table-cell">
                <span className="truncate">{accountName}</span>
              </TableCell>

              {/* Cadence */}
              <TableCell className="px-2 py-2.5">
                <span className="rounded-[3px] border border-zinc-200/50 px-1.5 py-0.5 text-[9px] uppercase tracking-[0.15em] text-muted-foreground/70">
                  {cadence}
                </span>
              </TableCell>

              {/* Next charge */}
              <TableCell className="px-2 py-2.5">
                <span className={cn('tabular-nums', DUE_CLASSES[dueState])}>{dueText}</span>
              </TableCell>

              {/* Amount */}
              <TableCell className="px-2 py-2.5 pr-1 text-right">
                <span className="tabular-nums text-foreground">
                  <span className="text-muted-foreground/70">{symbol} </span>
                  {sub.amount.toLocaleString()}
                </span>
              </TableCell>

              {/* Actions (hover-revealed) */}
              <TableCell className="px-1 py-1.5">
                <div className="flex items-center justify-end gap-0.5 opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-within:opacity-100">
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    aria-label={`Edit ${sub.name}`}
                    className="text-muted-foreground hover:bg-zinc-200/60 hover:text-foreground"
                    onClick={(e) => {
                      e.stopPropagation()
                      onEdit(sub)
                    }}
                  >
                    <Pencil className="size-3" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    aria-label={`Delete ${sub.name}`}
                    className="text-muted-foreground hover:bg-rose-50 hover:text-rose-600"
                    onClick={(e) => {
                      e.stopPropagation()
                      onDelete(sub)
                    }}
                  >
                    <Trash2 className="size-3" />
                  </Button>
                </div>
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}
