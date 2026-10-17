import { MoneyParts } from '@/components/common/MoneyParts'
import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import { AccountMentionPill } from '@/pages/ChatPage/mentions/AccountMentionPill'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { useInfiniteQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { shortBudgetDate } from './BudgetDayPreview'
import { budgetPeriodTransactionsQuery } from './budgetPeriodTransactionsQuery'

export function BudgetPeriodTransactions({
  plan,
  categoryId,
  variant = 'transactions',
}: {
  plan: BudgetPlanResponse
  categoryId: string
  variant?: 'transactions' | 'activity'
}) {
  const options = budgetPeriodTransactionsQuery(plan, categoryId)
  const history = useInfiniteQuery(options)
  const transactions = history.data?.pages[0]?.transactions.slice(0, 5) ?? []
  const allUrl = `/transactions?${new URLSearchParams({
    category: categoryId,
    start_date: plan.period_start,
    end_date:
      plan.as_of_date < plan.period_start
        ? plan.period_end
        : plan.period_end < plan.as_of_date
          ? plan.period_end
          : plan.as_of_date,
  })}`
  const loading = options.enabled && history.isPending

  return (
    <section
      className={cn(
        'mt-5 border-t border-border/50 pt-4',
        variant === 'activity' && 'budget-notification-activity mt-8 pt-5'
      )}
      aria-label={variant === 'activity' ? 'Period activity' : 'Period transactions'}
      aria-busy={loading}
    >
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="text-sm font-medium">
          {variant === 'activity' ? 'Activity' : 'Transactions'}
        </h4>
        <Link to={allUrl} className="text-sm text-muted-foreground hover:text-foreground">
          See all
        </Link>
      </div>
      {!loading && !history.isError && transactions.length === 0 && (
        <p className="py-4 text-xs text-muted-foreground">No transactions in this period.</p>
      )}
      <ul className="space-y-1">
        {transactions.map((transaction) => {
          const incoming = transaction.type === 'income'
          const accountId = incoming
            ? transaction.destination_account_id || transaction.source_account_id
            : transaction.source_account_id || transaction.destination_account_id
          const accountName = incoming
            ? transaction.destination_account || transaction.source_account
            : transaction.source_account || transaction.destination_account
          return (
            <li key={transaction.id} className="flex min-w-0 items-center gap-2 py-2 text-[13px]">
              <span className="flex w-5 shrink-0 items-center">
                {accountId && (
                  <AccountMentionPill
                    compact
                    iconOnly
                    mention={{
                      type: 'account',
                      id: accountId,
                      label_snapshot: accountName || 'Account',
                    }}
                  />
                )}
              </span>
              <div className="flex min-w-0 flex-1 items-baseline gap-1 text-muted-foreground">
                <span
                  className="truncate text-foreground"
                  title={transaction.description || transaction.category_name || 'Transaction'}
                >
                  {transaction.description || transaction.category_name || 'Transaction'}
                </span>
                <span aria-hidden="true">·</span>
                <time dateTime={transaction.date} className="shrink-0 whitespace-nowrap text-xs">
                  {shortBudgetDate(transaction.date.slice(0, 10))}
                </time>
              </div>
              {transaction.exclude_from_budget && (
                <span
                  className="shrink-0 text-[10px] text-muted-foreground"
                  title="Excluded from budget"
                >
                  Excluded
                </span>
              )}
              <MoneyParts
                amount={transaction.amount}
                currency={transaction.currency}
                sign={incoming ? '+' : undefined}
                options={currencyMoneyOptions(transaction.currency)}
                className="shrink-0 tabular-nums"
              />
            </li>
          )
        })}
      </ul>
      {history.isError && (
        <div className="flex items-center justify-between gap-2 py-3 text-xs text-muted-foreground">
          <span role="alert">Unable to load transactions.</span>
          <Button
            size="xs"
            variant="ghost"
            disabled={history.isFetching}
            onClick={() => void history.refetch()}
          >
            Retry
          </Button>
        </div>
      )}
    </section>
  )
}
