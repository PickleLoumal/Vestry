import { TransactionActivityTable } from '@/components/transactions/TransactionActivityTable'
import { useTransactionsList } from '@/components/transactions/api'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { Alert02Icon, TransactionIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'

const RECENT_ACTIVITY_LIMIT = 5

export function OverviewRecentActivity({
  startDate,
  endDate,
  className,
}: {
  startDate?: string
  endDate?: string
  className?: string
}) {
  const { data, isLoading, isError } = useTransactionsList({
    page: 1,
    limit: RECENT_ACTIVITY_LIMIT,
    startDate,
    endDate,
  })
  const transactions = data?.transactions ?? []

  return (
    <section aria-label="Recent activity" className={className}>
      <VestryCard padding="md" className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}>
        {isError ? (
          <div className="flex min-h-36 items-center justify-center">
            <VestryStatusPill
              tone="warning"
              icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
            >
              Recent activity is unavailable.
            </VestryStatusPill>
          </div>
        ) : !isLoading && transactions.length === 0 ? (
          <div className="flex min-h-36 flex-col items-center justify-center text-center">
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
          <div>
            <TransactionActivityTable
              transactions={transactions}
              amountBasis="reporting"
              loading={isLoading}
              showAccount={false}
              showCategory={false}
              headerSurface
            />
          </div>
        )}
      </VestryCard>
    </section>
  )
}
