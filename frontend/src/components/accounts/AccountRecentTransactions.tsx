import { MoneyParts } from '@/components/common/MoneyParts'
import { useTransactionsList } from '@/components/transactions/api'
import type { TransactionResponse } from '@/components/transactions/types'
import { currencyMoneyOptions } from '@/shared/currencyMoney'

/** Use the selected leg of an FX transfer, never its reporting-currency total. */
function transactionMoney(transaction: TransactionResponse, accountId: string) {
  const incoming =
    transaction.type === 'income' ||
    (transaction.type === 'transfer' && transaction.destination_account_id === accountId)
  if (
    transaction.type === 'transfer' &&
    !incoming &&
    transaction.original_amount != null &&
    transaction.original_currency
  ) {
    return {
      amount: transaction.original_amount,
      currency: transaction.original_currency,
      sign: '-',
    }
  }
  return {
    amount: transaction.settled_amount ?? transaction.amount,
    currency: transaction.settled_currency ?? transaction.currency,
    sign: incoming ? '+' : '-',
  }
}

export function AccountRecentTransactions({ accountId }: { accountId: string }) {
  const { data, isPending, isError, refetch, isFetching } = useTransactionsList({
    accountId,
    page: 1,
    limit: 3,
  })

  return (
    <section className="account-card-information mt-7" aria-label="Recent transactions">
      <h3 className="account-card-drawer-heading">Recent transactions</h3>
      <div className="account-card-drawer-panel account-card-recent-panel" aria-busy={isPending}>
        {isPending ? (
          <>
            <output className="sr-only">Loading transactions…</output>
            <div aria-hidden="true" className="account-card-recent-rows">
              {[0, 1, 2].map((slot) => (
                <div key={slot} className="account-card-drawer-row">
                  <div className="flex flex-col gap-2">
                    <span className="h-3 w-28 rounded bg-foreground/5" />
                    <span className="h-2 w-16 rounded bg-foreground/5" />
                  </div>
                  <span className="h-3 w-16 rounded bg-foreground/5" />
                </div>
              ))}
            </div>
          </>
        ) : isError ? (
          <div className="account-card-drawer-row">
            <span role="alert" className="text-foreground/50">
              Unable to load transactions.
            </span>
            <button
              type="button"
              onClick={() => void refetch()}
              disabled={isFetching}
              className="shrink-0 underline underline-offset-4"
            >
              Retry
            </button>
          </div>
        ) : !data?.transactions.length ? (
          <div className="account-card-drawer-row text-foreground/50">No transactions yet.</div>
        ) : (
          <ul className="account-card-recent-rows m-0 list-none p-0">
            {data.transactions.map((transaction) => {
              const money = transactionMoney(transaction, accountId)
              return (
                <li key={transaction.id} className="account-card-drawer-row">
                  <div className="min-w-0 flex-1">
                    <div
                      className="truncate"
                      title={transaction.description || transaction.category_name || 'Transaction'}
                    >
                      {transaction.description || transaction.category_name || 'Transaction'}
                    </div>
                    <time dateTime={transaction.date} className="vestry-type-small text-foreground/50">
                      {transaction.date.slice(0, 10)}
                    </time>
                  </div>
                  <MoneyParts
                    {...money}
                    options={currencyMoneyOptions(money.currency)}
                    className="shrink-0 proportional-nums"
                  />
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </section>
  )
}
