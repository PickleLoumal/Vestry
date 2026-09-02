import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import type { AccountOption, MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactNode, useState } from 'react'
import { SubscriptionAmountStack } from './SubscriptionAmountStack'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import { classifyDue, daysUntil } from './utils'

function formatNextCharge(days: number): string {
  if (days < 0) return `${Math.abs(days)} d overdue`
  if (days === 0) return 'today'
  return `in ${days} d`
}

interface SubscriptionsTableProps {
  /** Group label rendered in the collapsible header (e.g. "Monthly"). */
  label: string
  /** Right-aligned subtotal display in the group header. */
  subtotal?: ReactNode
  subscriptions: SubscriptionResponse[]
  accountsById: Map<string, AccountOption>
  baseCurrency: string
  fxRates?: MarketQuote[]
  onEdit: (sub: SubscriptionResponse) => void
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
  accountsById,
  baseCurrency,
  fxRates,
  onEdit,
  defaultOpen = true,
}: SubscriptionsTableProps) {
  const [open, setOpen] = useState(defaultOpen)

  if (subscriptions.length === 0) return null

  return (
    <div className="border-t border-zinc-100 py-2 first:border-t-0">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex min-h-9 w-full items-center justify-between gap-3 rounded-[10px] bg-zinc-50 px-3 py-2 text-left transition-colors hover:bg-zinc-100/80"
        aria-expanded={open}
      >
        <span className="flex items-center gap-2">
          <HugeiconsIcon
            icon={ArrowRight01Icon}
            size={12}
            strokeWidth={1.7}
            className={cn(
              'size-3 shrink-0 text-zinc-400 transition-transform',
              open && 'rotate-90'
            )}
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
            </TableRow>
          </TableHeader>
          <TableBody>
            {subscriptions.map((sub) => {
              const days = sub.next_due_date
                ? daysUntil(sub.next_due_date)
                : Number.POSITIVE_INFINITY
              const dueState = classifyDue(days)
              const dueText = sub.next_due_date ? formatNextCharge(days) : 'No upcoming charge'
              const account = accountsById.get(sub.account_id)

              return (
                <TableRow
                  key={sub.id}
                  tabIndex={0}
                  onClick={() => onEdit(sub)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      onEdit(sub)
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
                        iconSource={sub.icon_source}
                        iconUrl={sub.icon_url}
                        size="sm"
                        dimmed={!sub.active}
                      />
                      <div className="flex min-w-0 flex-col">
                        <span className="flex min-w-0 items-center gap-1.5 text-[13px] font-normal leading-snug text-zinc-900">
                          <span className="truncate">{sub.name}</span>
                          {sub.auto_post && sub.active ? (
                            <HugeiconsIcon
                              icon={RepeatIcon}
                              size={12}
                              strokeWidth={1.8}
                              className="size-3 shrink-0 text-emerald-600"
                              aria-label="Automatic posting enabled"
                            />
                          ) : null}
                        </span>
                        {!sub.active ? (
                          <span className="mt-0.5 text-[10px] text-zinc-400">paused</span>
                        ) : null}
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
                    {account ? (
                      <AccountCardPill
                        value={account.name}
                        accountName={account.name}
                        cardLast4={account.card_last4}
                        network={account.card_network}
                        variant="account"
                        size="xs"
                        className="max-w-[11rem] border-transparent bg-zinc-50/80"
                        textClassName="max-w-[7rem]"
                      />
                    ) : (
                      <span className="text-[11px] text-zinc-400">—</span>
                    )}
                  </TableCell>

                  {/* Amount */}
                  <TableCell className="w-36 py-3 pl-3 pr-4 text-right align-middle">
                    <SubscriptionAmountStack
                      subscription={sub}
                      baseCurrency={baseCurrency}
                      fxRates={fxRates}
                    />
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
