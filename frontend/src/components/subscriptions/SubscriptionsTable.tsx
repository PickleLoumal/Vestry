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
import { ChevronRight, Pencil, Trash2 } from 'lucide-react'
import { useState } from 'react'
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
  /** Group label rendered in the collapsible header (e.g. "Monthly"). */
  label: string
  /** Right-aligned subtotal display in the group header (e.g. "HK$420 /mo equiv."). */
  subtotal?: string
  subscriptions: SubscriptionResponse[]
  /** Map of `account_id` → display name. Missing entries render `—`. */
  accountNameById: Map<string, string>
  onEdit: (sub: SubscriptionResponse) => void
  onDelete: (sub: SubscriptionResponse) => void
  defaultOpen?: boolean
}

const DUE_CLASSES: Record<string, string> = {
  overdue: 'text-rose-600',
  today: 'text-zinc-900',
  soon: 'text-zinc-900',
  normal: 'text-zinc-500',
}

/**
 * Subscription variant of the credit-card statement activity group:
 * collapsible zinc header (chevron · label · count · subtotal), then a flat
 * table with 11px column heads and 13px rows. Row click opens the detail page.
 */
export function SubscriptionsTable({
  label,
  subtotal,
  subscriptions,
  accountNameById,
  onEdit,
  onDelete,
  defaultOpen = true,
}: SubscriptionsTableProps) {
  const navigate = useNavigate()
  const [open, setOpen] = useState(defaultOpen)

  if (subscriptions.length === 0) return null

  return (
    <div className="border-t border-zinc-100 py-2 first:border-t-0">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex min-h-9 w-full items-center justify-between gap-3 rounded-lg bg-zinc-100/80 px-4 py-2 text-left transition-colors hover:bg-zinc-100"
        aria-expanded={open}
      >
        <span className="flex items-center gap-2">
          <ChevronRight
            className={cn(
              'size-3 shrink-0 text-zinc-400 transition-transform',
              open && 'rotate-90'
            )}
            strokeWidth={2}
            aria-hidden
          />
          <span className="text-[13px] font-normal text-zinc-700">{label}</span>
          <span className="text-[12px] tabular-nums text-zinc-500">{subscriptions.length}</span>
        </span>
        {subtotal && <span className="text-[12px] tabular-nums text-zinc-500">{subtotal}</span>}
      </button>

      {open ? (
        <Table className="mt-1">
          <TableHeader>
            <TableRow className="border-zinc-100 hover:bg-transparent">
              <TableHead className="h-8 w-[32%] pl-4 text-[11px] font-normal text-zinc-400">
                Vendor
              </TableHead>
              <TableHead className="h-8 w-[26%] text-[11px] font-normal text-zinc-400">
                Next charge
              </TableHead>
              <TableHead className="hidden h-8 w-[22%] text-[11px] font-normal text-zinc-400 md:table-cell">
                Account
              </TableHead>
              <TableHead className="h-8 w-36 pr-4 text-right text-[11px] font-normal text-zinc-400">
                Amount
              </TableHead>
              <TableHead className="h-8 w-16 pr-2" aria-label="Actions" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {subscriptions.map((sub) => {
              const days = daysUntil(sub.next_due_date)
              const dueState = classifyDue(days)
              const dueText = getDueText(days, formatDateLabel(sub.next_due_date))
              const cadence = FREQUENCY_SHORT[sub.frequency] ?? `/${sub.frequency.slice(0, 2)}`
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
                    'group cursor-pointer border-zinc-100 transition-colors hover:bg-zinc-50/60',
                    'focus-visible:outline-none focus-visible:bg-zinc-50/60 focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-zinc-300',
                    !sub.active && 'opacity-55'
                  )}
                >
                  {/* Vendor */}
                  <TableCell className="w-[32%] min-w-0 py-3 pl-4 pr-3 align-middle">
                    <div className="flex min-w-0 items-center gap-2.5">
                      <SubscriptionBrandMark
                        name={sub.name}
                        sourceUrl={sub.source_url}
                        iconKey={sub.icon_key}
                        iconUrl={sub.icon_url}
                        size="sm"
                        dimmed={!sub.active}
                      />
                      <div className="flex min-w-0 flex-col">
                        <span className="truncate text-[13px] font-normal leading-snug text-zinc-900">
                          {sub.name}
                        </span>
                        {(sub.auto_post || !sub.active) && (
                          <span className="mt-0.5 text-[10px] text-zinc-400">
                            {!sub.active ? 'paused' : 'auto-post'}
                          </span>
                        )}
                      </div>
                    </div>
                  </TableCell>

                  {/* Next charge */}
                  <TableCell className="w-[26%] py-3 pl-3 pr-3 align-middle">
                    <span className={cn('text-[13px] tabular-nums', DUE_CLASSES[dueState])}>
                      {dueText}
                    </span>
                  </TableCell>

                  {/* Account */}
                  <TableCell className="hidden w-[22%] py-3 pl-3 pr-3 align-middle md:table-cell">
                    <span className="block truncate text-[13px] leading-snug text-zinc-900">
                      {accountName}
                    </span>
                  </TableCell>

                  {/* Amount */}
                  <TableCell className="w-36 py-3 pl-3 pr-4 text-right align-middle">
                    <span className="text-[14px] font-normal tabular-nums tracking-tight text-zinc-900">
                      <span className="text-zinc-400">{symbol}</span>
                      {sub.amount.toLocaleString()}
                      <span className="ml-1 text-[10px] text-zinc-400">{cadence}</span>
                    </span>
                  </TableCell>

                  {/* Actions (hover-revealed) */}
                  <TableCell className="w-16 py-2 pr-2 align-middle">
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
      ) : null}
    </div>
  )
}
