import { TransactionActivityTable } from '@/components/transactions/TransactionActivityTable'
import { useTransactionsList } from '@/components/transactions/api'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { cn } from '@/lib/utils'
import { Alert02Icon, TransactionIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { OverviewSectionTitle } from './OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'

const RECENT_ACTIVITY_LIMIT = 5

function RecentActivityBody({
  startDate,
  endDate,
  compact = false,
}: {
  startDate?: string
  endDate?: string
  compact?: boolean
}) {
  const { data, isLoading, isError } = useTransactionsList({
    page: 1,
    limit: RECENT_ACTIVITY_LIMIT,
    startDate,
    endDate,
  })
  const transactions = data?.transactions ?? []
  const emptyMinHeight = compact ? 'min-h-24' : 'min-h-36'

  if (isError) {
    return (
      <div className={cn('flex items-center justify-center', emptyMinHeight)}>
        <VestryStatusPill
          tone="warning"
          icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
        >
          Recent activity is unavailable.
        </VestryStatusPill>
      </div>
    )
  }

  if (!isLoading && transactions.length === 0) {
    return (
      <div className={cn('flex flex-col items-center justify-center text-center', emptyMinHeight)}>
        <HugeiconsIcon
          icon={TransactionIcon}
          size={20}
          strokeWidth={1.6}
          className="text-zinc-500"
          aria-hidden
        />
        <p className="mt-2 text-[13px] tracking-[-0.01em] text-zinc-500">No recent activity.</p>
      </div>
    )
  }

  return (
    <TransactionActivityTable
      transactions={transactions}
      amountBasis="reporting"
      loading={isLoading}
      showAccount={false}
      showCategory={false}
      density={compact ? 'compact' : 'default'}
    />
  )
}

export function OverviewRecentActivity({
  startDate,
  endDate,
  className,
  embedded = false,
}: {
  startDate?: string
  endDate?: string
  className?: string
  /** Render inside another card (no outer VestryCard). */
  embedded?: boolean
}) {
  if (embedded) {
    return (
      <div aria-label="Recent activity" className={cn('mt-5', className)}>
        <RecentActivityBody startDate={startDate} endDate={endDate} compact />
      </div>
    )
  }

  return (
    <section
      aria-labelledby="overview-recent-transactions-heading"
      className={cn('flex min-w-0 flex-col', className)}
    >
      <OverviewSectionTitle id="overview-recent-transactions-heading">
        Recent transactions
      </OverviewSectionTitle>
      <VestryCard padding="md" className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}>
        <RecentActivityBody startDate={startDate} endDate={endDate} />
      </VestryCard>
    </section>
  )
}
