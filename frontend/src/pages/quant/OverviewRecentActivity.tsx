import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import { StatementTimeline } from '@/components/timeline/StatementTimeline'
import { TransactionCard } from '@/components/transactions/TransactionCard'
import { TransactionEditorDialog } from '@/components/transactions/TransactionEditorDialog'
import { useTransactionsList } from '@/components/transactions/api'
import { parseLocalYmd } from '@/components/transactions/periodRange'
import type { TransactionResponse } from '@/components/transactions/types'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { useCategories } from '@/features/categories/hooks'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { cn } from '@/lib/utils'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import { Alert02Icon, TransactionIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo, useState } from 'react'
import { useOutletContext } from 'react-router'
import { OverviewSectionTitle } from './OverviewSectionTitle'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'

export const OVERVIEW_RECENT_ACTIVITY_LIMIT = 10
type RecentActivityDay = {
  date: string
  dateLabel: string
  weekday: string
  isToday: boolean
  transactions: TransactionResponse[]
}

function RecentTransactionEditor({
  transaction,
  onClose,
}: {
  transaction: TransactionResponse
  onClose: () => void
}) {
  const categoriesQuery = useCategories()
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()

  return (
    <TransactionEditorDialog
      open
      transaction={transaction}
      categories={categoriesQuery.data?.items ?? []}
      fxRates={layoutContext?.marketData?.fx_rates}
      fxRatesLoading={layoutContext?.marketLoading ?? false}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    />
  )
}

function groupRecentTransactions(
  transactions: TransactionResponse[],
  timezone: string
): RecentActivityDay[] {
  const groups = new Map<string, TransactionResponse[]>()
  for (const transaction of transactions) {
    const group = groups.get(transaction.date) ?? []
    group.push(transaction)
    groups.set(transaction.date, group)
  }

  const todayKey = getLocalDateKey(new Date(), timezone)
  return [...groups.keys()]
    .sort((left, right) => right.localeCompare(left))
    .map((date) => {
      const items = groups.get(date) ?? []
      const dateValue = parseLocalYmd(date)
      return {
        date,
        dateLabel: dateValue.toLocaleDateString('en-US', { month: 'long', day: 'numeric' }),
        weekday: dateValue.toLocaleDateString('en-US', { weekday: 'long' }),
        isToday: date === todayKey,
        transactions: items,
      }
    })
}

function RecentActivityBody({
  startDate,
  endDate,
  timezone,
  compact = false,
}: {
  startDate?: string
  endDate?: string
  timezone: string
  compact?: boolean
}) {
  const [editingTransaction, setEditingTransaction] = useState<TransactionResponse | null>(null)
  const { data: accountsResponse } = useListAccountsAccountsGet()
  const accountsById = useMemo(
    () => new Map((accountsResponse?.data ?? []).map((account) => [account.id, account])),
    [accountsResponse]
  )
  const { data: categoriesData } = useCategories()
  const categoriesById = useMemo(
    () => new Map((categoriesData?.items ?? []).map((category) => [category.id, category])),
    [categoriesData?.items]
  )
  const { data, isLoading, isError } = useTransactionsList({
    page: 1,
    limit: OVERVIEW_RECENT_ACTIVITY_LIMIT,
    startDate,
    endDate,
  })
  const transactions = data?.transactions ?? []
  const days = useMemo(
    () => groupRecentTransactions(transactions, timezone),
    [transactions, timezone]
  )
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
          className="text-muted-foreground"
          aria-hidden
        />
        <p className="mt-2 text-[13px] tracking-[-0.01em] text-muted-foreground">No recent activity.</p>
      </div>
    )
  }

  if (isLoading) {
    return (
      <div aria-label="Loading recent activity" className="space-y-3 py-1">
        {['one', 'two', 'three'].map((key) => (
          <div className="flex h-9 items-center gap-3" key={key}>
            <span className="size-1.5 rounded-full bg-surface-pressed" />
            <span className="h-3 w-24 animate-pulse rounded-sm bg-muted" />
            <span className="ms-auto h-3 w-20 animate-pulse rounded-sm bg-muted" />
          </div>
        ))}
      </div>
    )
  }

  return (
    <>
      <div aria-label="Recent transaction timeline">
        <StatementTimeline
          className={cn(compact && 'pt-1')}
          dayClassName="[&>div:last-child]:pb-4"
          layout="header"
          days={days.map((day) => ({
            key: day.date,
            dateLabel: day.dateLabel,
            weekday: day.weekday,
            isToday: day.isToday,
            children: (
              <div className="flex flex-col">
                {day.transactions.map((transaction) => (
                  <TransactionCard
                    className={cn(
                      '[&>:first-child]:hidden',
                      'rounded-[10px] px-2 -mx-2 outline-none hover:bg-surface-soft/80 focus-visible:bg-surface-soft focus-visible:ring-2 focus-visible:ring-border',
                      compact ? 'py-2 [&_[data-transaction-meta]]:hidden' : 'py-3'
                    )}
                    key={transaction.id}
                    transaction={transaction}
                    accountsById={accountsById}
                    categoryIconKey={transaction.category_id ? categoriesById.get(transaction.category_id)?.icon_key : undefined}
                    onEdit={setEditingTransaction}
                  />
                ))}
              </div>
            ),
          }))}
        />
      </div>

      {editingTransaction ? (
        <RecentTransactionEditor
          transaction={editingTransaction}
          onClose={() => setEditingTransaction(null)}
        />
      ) : null}
    </>
  )
}

export function OverviewRecentActivity({
  startDate,
  endDate,
  timezone,
  className,
  embedded = false,
}: {
  startDate?: string
  endDate?: string
  timezone: string
  className?: string
  /** Render inside another card (no outer VestryCard). */
  embedded?: boolean
}) {
  if (embedded) {
    return (
      <div aria-label="Recent activity" className={cn('mt-5', className)}>
        <RecentActivityBody startDate={startDate} endDate={endDate} timezone={timezone} compact />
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
        <RecentActivityBody startDate={startDate} endDate={endDate} timezone={timezone} />
      </VestryCard>
    </section>
  )
}
