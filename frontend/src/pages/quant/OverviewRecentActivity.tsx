import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { TransactionActivityTable } from '@/components/transactions/TransactionActivityTable'
import { useTransactionsList } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import { Alert02Icon, TransactionIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo } from 'react'
import { Link } from 'react-router-dom'

const RECENT_ACTIVITY_LIMIT = 12

export function OverviewRecentActivity({
  startDate,
  endDate,
}: {
  startDate?: string
  endDate?: string
}) {
  const { data, isLoading, isError } = useTransactionsList({
    page: 1,
    limit: RECENT_ACTIVITY_LIMIT,
    startDate,
    endDate,
  })
  const { data: accountsResponse } = useListAccountsAccountsGet()
  const transactions = data?.transactions ?? []
  const accounts = useMemo(() => {
    if (
      !accountsResponse ||
      !('data' in accountsResponse) ||
      !Array.isArray(accountsResponse.data)
    ) {
      return null
    }
    return accountsResponse.data.map((account) => ({
      id: account.id,
      name: account.name,
      card_last4: account.card_last4,
      card_network: account.card_network,
      currency_code: account.currency_code,
      current_balance: account.current_balance,
    }))
  }, [accountsResponse])

  return (
    <section aria-labelledby="overview-recent-activity-title">
      <VestryCard>
        <header className="vestry-type-small flex h-6 w-full shrink-0 items-start justify-between gap-3 px-3 pt-2.5 text-xs font-normal text-muted-foreground">
          <h2
            id="overview-recent-activity-title"
            className="min-w-0 truncate text-xs font-normal text-muted-foreground"
          >
            Recent activity
          </h2>
          <Button
            asChild
            variant="ghost"
            size="sm"
            className="h-6 shrink-0 rounded-md px-2 text-[11px] font-medium text-zinc-500 shadow-none hover:bg-zinc-50 hover:text-zinc-800"
          >
            <Link to="/transactions">
              View transactions
              <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.7} aria-hidden />
            </Link>
          </Button>
        </header>

        {isError ? (
          <div className="flex min-h-36 items-center justify-center px-4 pb-4">
            <VestryStatusPill
              tone="warning"
              icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
            >
              Recent activity is unavailable.
            </VestryStatusPill>
          </div>
        ) : !isLoading && transactions.length === 0 ? (
          <div className="flex min-h-36 flex-col items-center justify-center px-4 pb-4 text-center">
            <HugeiconsIcon
              icon={TransactionIcon}
              size={20}
              strokeWidth={1.6}
              className="text-zinc-500"
              aria-hidden
            />
            <p className="mt-2 text-[13px] tracking-[-0.01em] text-zinc-500">No recent activity.</p>
          </div>
        ) : (
          <div className="px-3 pb-2 pt-2">
            <TransactionActivityTable
              transactions={transactions}
              accounts={accounts}
              amountBasis="reporting"
              loading={isLoading}
              horizontalScroll
            />
          </div>
        )}
      </VestryCard>
    </section>
  )
}
