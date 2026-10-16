import type { AccountOption } from '@/components/transactions/types'
import { AccountMentionPill } from '@/pages/ChatPage/mentions/AccountMentionPill'
import { AccountValueDash } from '@/components/accounts/AccountValueDash'
import { HoldingsTable } from '@/components/ui/holdings-table'
import { cn } from '@/lib/utils'
import type { MarketQuote, SubscriptionResponse } from '@/shared/api/generated/model'
import { PauseIcon, RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { SubscriptionAmountStack } from './SubscriptionAmountStack'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import { FREQUENCY_LABEL, classifyDue, daysUntil } from './utils'

interface SubscriptionsTableProps {
  subscriptions: SubscriptionResponse[]
  accountsById: Map<string, AccountOption>
  baseCurrency: string
  fxRates?: MarketQuote[]
  onEdit: (sub: SubscriptionResponse) => void
}

export function SubscriptionsTable({
  subscriptions,
  accountsById,
  baseCurrency,
  fxRates,
  onEdit,
}: SubscriptionsTableProps) {
  if (subscriptions.length === 0) return null
  return (
    <HoldingsTable label="Subscriptions table">
      <colgroup>
        <col style={{ width: '27%' }} />
        <col style={{ width: '13%' }} />
        <col style={{ width: '16%' }} />
        <col style={{ width: '22%' }} />
        <col style={{ width: '22%' }} />
      </colgroup>
      <thead>
        <tr>
          <th scope="col" data-align="left">
            Name
          </th>
          <th scope="col" data-align="left">
            Frequency
          </th>
          <th scope="col">Next charge</th>
          <th scope="col">Account</th>
          <th scope="col">Amount</th>
        </tr>
      </thead>
      <tbody>
        {subscriptions.map((sub) => {
          const days = sub.next_due_date ? daysUntil(sub.next_due_date) : Number.POSITIVE_INFINITY
          const account = accountsById.get(sub.account_id)
          const dueText = !sub.next_due_date
            ? 'No upcoming charge'
            : days < 0
              ? `${Math.abs(days)} d overdue`
              : days === 0
                ? 'today'
                : `in ${days} d`
          return (
            // biome-ignore lint/a11y/useKeyWithClickEvents: The native name button owns keyboard activation.
            <tr
              key={sub.id}
              className={cn('vestry-holdings-row cursor-pointer', !sub.active && 'opacity-55')}
              onClick={(event) => {
                if (!(event.target as Element).closest('button')) onEdit(sub)
              }}
            >
              <td data-align="left">
                <button
                  type="button"
                  className="vestry-holdings-security w-full border-0 bg-transparent p-0 text-left cursor-pointer"
                  onClick={() => onEdit(sub)}
                  aria-label={`Open ${sub.name}`}
                >
                  <SubscriptionBrandMark
                    name={sub.name}
                    sourceUrl={sub.source_url}
                    iconSource={sub.icon_source}
                    iconUrl={sub.icon_url}
                    size="sm"
                    dimmed={!sub.active}
                  />
                  <span className="vestry-holdings-security-name" title={sub.name}>
                    {sub.name}
                  </span>
                  {sub.auto_post && sub.active ? (
                    <HugeiconsIcon
                      icon={RepeatIcon}
                      size={12}
                      strokeWidth={1.8}
                      className="size-3 shrink-0 text-emerald-ink"
                      aria-label="Automatic posting enabled"
                    />
                  ) : null}
                  {!sub.active ? (
                    <HugeiconsIcon
                      icon={PauseIcon}
                      size={12}
                      strokeWidth={1.8}
                      className="size-3 shrink-0 text-subtle"
                      aria-label="Paused"
                    />
                  ) : null}
                </button>
              </td>
              <td className="vestry-holdings-account-cell">
                <code className="vestry-holdings-account">
                  {FREQUENCY_LABEL[sub.schedule.frequency] ?? sub.schedule.frequency}
                </code>
              </td>
              <td
                className={
                  classifyDue(days) === 'overdue' ? 'text-rose-ink' : 'vestry-holdings-muted'
                }
              >
                {dueText}
              </td>
              <td>
                {account ? (
                  <AccountMentionPill
                    compact
                    mention={{
                      type: 'account',
                      id: account.id,
                      label_snapshot: account.name,
                      card_last4: account.card_last4,
                      card_network: account.card_network,
                    }}
                  />
                ) : (
                  <AccountValueDash />
                )}
              </td>
              <td>
                <SubscriptionAmountStack
                  subscription={sub}
                  baseCurrency={baseCurrency}
                  fxRates={fxRates}
                  presentation="tag"
                />
              </td>
            </tr>
          )
        })}
      </tbody>
    </HoldingsTable>
  )
}
