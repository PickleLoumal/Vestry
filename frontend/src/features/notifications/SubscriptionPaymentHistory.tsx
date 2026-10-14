import { MoneyParts } from '@/components/common/MoneyParts'
import { formatDistanceToNowStrict } from 'date-fns'
import { useTransactionAccounts, useTransactionsInfiniteList } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { dateFromLocalDateKey } from '@/hooks/useLocalDateKey'
import { AccountMentionPill } from '@/pages/ChatPage/mentions/AccountMentionPill'
import { CreditCardChangeIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

export function SubscriptionPaymentHistory({ subscriptionId }: { subscriptionId: string }) {
  const history = useTransactionsInfiniteList({ subscriptionId, limit: 25 })
  const accounts = useTransactionAccounts()
  // A new payment inserted between page reads can shift the offset by one.
  const payments = [
    ...new Map(
      history.data?.pages
        .flatMap((page) => page.transactions)
        .map((payment) => [payment.id, payment])
    ).values(),
  ]

  return (
    <section className="mt-8 border-t border-border-soft pt-6" aria-label="Payment history">
      {accounts.isPending && <span hidden data-notification-detail-loading />}
      <h2 className="mb-5 text-sm font-medium text-foreground">Payment history</h2>
      {history.isPending && (
        <span hidden data-notification-detail-loading />
      )}
      {!history.isPending && !history.isError && payments.length === 0 && (
        <p className="text-[13px] text-muted-foreground">No payments yet</p>
      )}
      <ol>
        {payments.map((payment) => {
          const account = accounts.data?.source_accounts.find(
            (candidate) => candidate.id === payment.source_account_id
          )
          const hasOriginal = payment.original_amount != null && Boolean(payment.original_currency)
          return (
            <li key={payment.id} className="group flex gap-3 text-[13px] text-muted-foreground">
              <div className="flex w-5 shrink-0 flex-col items-center">
                <HugeiconsIcon
                  icon={CreditCardChangeIcon}
                  size={16}
                  strokeWidth={1.6}
                  className="my-1 shrink-0"
                  aria-hidden
                />
                <span className="my-1 w-px flex-1 bg-border group-last:hidden" aria-hidden />
              </div>
              <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 pb-5 pt-0.5 group-last:pb-0">
                <MoneyParts
                  amount={hasOriginal ? payment.original_amount! : payment.amount}
                  currency={hasOriginal ? payment.original_currency! : payment.currency}
                  options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                  className="text-[13px]"
                />
                {payment.source_account_id && (
                  <AccountMentionPill
                    compact
                    mention={{
                      type: 'account',
                      id: payment.source_account_id,
                      label_snapshot: account?.name ?? payment.source_account,
                      card_network: account?.card_network,
                      card_last4: account?.card_last4,
                    }}
                  />
                )}
                <span aria-hidden>·</span>
                <time
                  dateTime={payment.date}
                  className="transition-colors hover:text-foreground"
                  title={dateFromLocalDateKey(payment.date).toLocaleDateString(undefined, {
                    month: 'short',
                    day: 'numeric',
                    year: 'numeric',
                  })}
                >
                  {formatDistanceToNowStrict(dateFromLocalDateKey(payment.date), {
                    addSuffix: true,
                  })}
                </time>
              </div>
            </li>
          )
        })}
      </ol>
      {history.isError ? (
        <div className="mt-4 flex items-center gap-2 text-[13px] text-muted-foreground">
          <span>Could not load payments</span>
          <Button
            size="xs"
            variant="ghost"
            onClick={() =>
              void (history.isFetchNextPageError ? history.fetchNextPage() : history.refetch())
            }
          >
            Retry
          </Button>
        </div>
      ) : (
        history.hasNextPage && (
          <Button
            size="xs"
            variant="ghost"
            className="mt-4 ml-8"
            disabled={history.isFetching}
            onClick={() => void history.fetchNextPage()}
          >

            Load more
          </Button>
        )
      )}
    </section>
  )
}
