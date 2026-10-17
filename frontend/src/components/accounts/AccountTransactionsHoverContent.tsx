import { CompactMoney } from '@/components/common/CompactMoney'
import { SidebarTitle } from '@/components/layout/SidebarTitle'
import { MenuTimeline, MENU_TIMELINE_ROW_CLASS } from '@/components/ui/MenuTimeline'
import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { AccountMentionPill } from '@/pages/ChatPage/mentions/AccountMentionPill'
import type { AccountResponse } from '@/shared/api'
import { AccountHoverMetadata } from './AccountHoverMetadata'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'motion/react'
import { useMemo } from 'react'
import {
  accountPreviewAmount,
  accountRecentTransactionsQueryOptions,
} from './accountTransactionsPreviewQuery'

const dateFormat = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
  timeZone: 'UTC',
})

export function AccountTransactionsHoverContent({ account, loadData = true }: { account: AccountResponse; loadData?: boolean }) {
  const client = useQueryClient()
  const options = useMemo(
    () => accountRecentTransactionsQueryOptions(client, account.id),
    [client, account.id]
  )
  const query = useQuery({ ...options, enabled: loadData })
  const reducedMotion = usePrefersReducedMotion()
  return (
    <div className="codex-session-hover-body">
      <div className="flex min-w-0 items-center py-1">
        <AccountMentionPill
          mention={{
            type: 'account',
            id: account.id,
            label_snapshot: account.name,
            card_network: account.card_network,
            card_last4: account.card_last4,
          }}
          labelClassName="font-medium"
        />
      </div>
      <hr className="my-1 h-px border-0 bg-border-soft dark:bg-[var(--session-hover-border)]" />
      <AccountHoverMetadata account={account} loadData={loadData} />
      <hr className="my-1 h-px border-0 bg-border-soft dark:bg-[var(--session-hover-border)]" />
      <p className="text-xs font-normal leading-4 tracking-[-0.01em] text-[var(--session-hover-description)]">
        Recent transactions
      </p>
      {query.isPending ? (
        <output className="session-message-preview">
          Loading transactions…
        </output>
      ) : (
        <motion.div
          initial={{ height: 0, opacity: 0 }}
          animate={{ height: 'auto', opacity: 1 }}
          transition={{ duration: reducedMotion ? 0 : 0.2, ease: [0.16, 1, 0.3, 1] }}
          className="overflow-hidden"
        >
          {query.data ? (
            query.data.transactions.length > 0 ? (
              <MenuTimeline>
                <ul className="flex flex-col">
                  {query.data.transactions.map((transaction) => {
                    const amount = accountPreviewAmount(transaction, account.id)
                    const date = new Date(`${transaction.date.slice(0, 10)}T00:00:00Z`)
                    return (
                      <li
                        key={transaction.id}
                        className={`group grid min-w-0 grid-cols-[16px_minmax(0,1fr)_auto_3rem] items-center ${MENU_TIMELINE_ROW_CLASS}`}
                        data-sidebar-title-row
                      >
                        <span aria-hidden className="flex size-4 items-center justify-center">
                          <span
                            className={`relative z-10 size-1.5 rounded-full ${amount.incoming ? 'bg-[#40A876] dark:bg-emerald-ink' : 'bg-red-400 dark:bg-red-ink'}`}
                          />
                        </span>
                        <p className="min-w-0">
                          <SidebarTitle animate={!reducedMotion}>
                            {transaction.description || transaction.category_name || 'Transaction'}
                          </SidebarTitle>
                          {transaction.type === 'transfer' && (
                            <span className="sr-only">
                              {' '}
                              · {amount.incoming ? 'Transfer in' : 'Transfer out'}
                            </span>
                          )}
                        </p>
                        <span className="whitespace-nowrap tabular-nums">
                          <CompactMoney
                            amount={amount.amount}
                            currency={amount.currency}
                            sign={amount.sign}
                          />
                        </span>
                        <time
                          dateTime={transaction.date}
                          className="whitespace-nowrap text-right text-[11px] text-[var(--session-hover-description)]"
                        >
                          {Number.isNaN(date.getTime()) ? '—' : dateFormat.format(date)}
                        </time>
                      </li>
                    )
                  })}
                </ul>
              </MenuTimeline>
            ) : (
              <p className="session-message-preview">No transactions yet.</p>
            )
          ) : (
            <p className="session-message-preview">
              Could not load transactions.{' '}
              <button
                type="button"
                className="underline underline-offset-2"
                onClick={() => void query.refetch()}
              >
                Retry
              </button>
            </p>
          )}
        </motion.div>
      )}
    </div>
  )
}
