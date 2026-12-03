import { Skeleton } from '@/components/ui/skeleton'
import { VestryCard } from '@/components/ui/VestryCard'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { VestryIcon } from '@/components/icons/VestryIcon'
import { useOverviewInsights, type InsightItem } from '@/features/automations/insights'
import { DailyTransactions } from './DailyTransactions'
import { useNavigationState } from '@/components/layout/NavigationState'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { cn } from '@/lib/utils'
import { memo, useMemo } from 'react'
import { useTransactionsList } from '@/components/transactions/api'
import type { TransactionResponse } from '@/components/transactions/types'
import type { TransactionCategoryRecord } from '@/components/transactions/categoryResolve'
import { useCategories } from '@/features/categories/hooks'
import { useSubscriptionYearChargeCounts } from '@/components/subscriptions/ledger'
import { motion, useReducedMotion } from 'framer-motion'
import { OverviewSectionTitle } from './OverviewSectionTitle'
import { HeightReveal } from '@/components/ui/HeightReveal'
import {
  TransactionPillMenuProvider,
  useTransactionPillMenu,
} from '@/components/transactions/TransactionPillMenu'

// Expansion must not re-run Motion's global layout projection for an unchanged count.
const SummaryCount = memo(function SummaryCount({ count }: { count: number }) {
  const reducedMotion = useReducedMotion()
  return (
    <motion.span
      layout="size"
      layoutDependency={count}
      transition={
        reducedMotion
          ? { duration: 0 }
          : { type: 'spring', stiffness: 2000, damping: 100, restDelta: 0.01 }
      }
      className="overflow-hidden rounded px-1 text-xs tabular-nums text-foreground"
    >
      {count}
    </motion.span>
  )
})

const EMPTY_ROWS: TransactionResponse[] = []
const DailySummary = memo(function DailySummary({
  item,
  isToday,
  rows,
  categoriesById,
  chargeCounts,
  pending,
  failed,
  onRetry,
}: {
  item: InsightItem
  isToday: boolean
  rows: TransactionResponse[]
  categoriesById: ReadonlyMap<string, TransactionCategoryRecord>
  chargeCounts: Readonly<Record<string, number>> | null
  pending: boolean
  failed: boolean
  onRetry: () => void
}) {
  const { dismissDate } = useTransactionPillMenu()
  const [expandedChoice, setExpanded] = useNavigationState<boolean | null>(
    `overview:daily:${item.date}:expanded`,
    null
  )
  const expanded = expandedChoice ?? isToday
  const date = new Intl.DateTimeFormat(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  }).format(new Date(`${item.date}T12:00:00Z`))
  const id = `daily-summary-${item.date}`
  return (
    <article data-daily-summary={item.date} className="vestry-type-normal px-5 py-4">
      <button
        type="button"
        className="-m-2 flex min-h-9 w-[calc(100%+1rem)] items-center justify-between gap-4 rounded-lg p-2 text-left outline-none focus-visible:ring-1 focus-visible:ring-border-strong"
        aria-expanded={expanded}
        aria-controls={id}
        onClick={() => {
          if (expanded) dismissDate(item.date)
          setExpanded(!expanded)
        }}
      >
        <span className="flex min-w-0 flex-1 items-center gap-3">
          <span className="shrink-0 text-xs text-muted-foreground">{date}</span>
          {item.title ? (
            <span className="font-medium">{item.title}</span>
          ) : item.status === 'failed' ? (
            <span className="text-sm text-muted-foreground">Summary unavailable</span>
          ) : (
            <Skeleton variant="shimmer" className="h-4 w-64 max-w-[65%]" />
          )}
        </span>
        <span className="flex shrink-0 items-center gap-2">
          {pending ? (
            <Skeleton aria-label="Loading transaction count" className="h-3 w-4" />
          ) : failed ? (
            <span
              aria-label="Transaction count unavailable"
              className="px-1 text-xs text-muted-foreground"
            >
              –
            </span>
          ) : (
            <SummaryCount count={rows.length} />
          )}
          <VestryIcon
            name="ui_chevron_down"
            size={16}
            className="shrink-0 text-muted-foreground transition-transform duration-150 motion-reduce:transition-none"
            style={{ transform: expanded ? 'rotate(0deg)' : 'rotate(-90deg)' }}
          />
        </span>
      </button>
      <HeightReveal open={expanded} keepMounted id={id} className="-mx-2 px-2">
        <div className="min-h-0">
          {item.text ? (
            <p className="vestry-text-muted pt-2 leading-relaxed">{item.text}</p>
          ) : item.status === 'failed' ? (
            <p className="pt-2 text-sm text-muted-foreground">
              Couldn’t update this day’s summary.
            </p>
          ) : (
            <div className="space-y-2 pt-3">
              <Skeleton variant="shimmer" className="h-3 w-full" />
              <Skeleton variant="shimmer" className="h-3 w-4/5" />
            </div>
          )}
          {item.stale && item.status !== 'refreshing' ? (
            <p className="pt-2 text-xs text-muted-foreground">Previous summary</p>
          ) : null}
          <DailyTransactions
            date={item.date}
            rows={rows}
            categoriesById={categoriesById}
            chargeCounts={chargeCounts}
            pending={pending}
            failed={failed}
            onRetry={onRetry}
          />
        </div>
      </HeightReveal>
    </article>
  )
})

export function WeeklySummary() {
  const query = useOverviewInsights()
  const timezone = useProfileTimezone()
  const today = useLocalDateKey(timezone)
  const feed = query.data?.daily_transactions
  const items = feed?.items ?? []
  const dates = items.map((item) => item.date).sort()
  // One canonical weekly read warms rows and supplies every collapsed count.
  const transactions = useTransactionsList({
    startDate: dates[0],
    endDate: dates.at(-1),
    allPages: true,
    limit: 500,
    enabled: dates.length > 0,
  })
  const categories = useCategories()
  const categoriesById = useMemo(
    () => new Map((categories.data?.items ?? []).map((item) => [item.id, item])),
    [categories.data]
  )
  const rowsByDate = useMemo(() => {
    const grouped = new Map<string, TransactionResponse[]>()
    for (const row of transactions.data?.transactions ?? []) {
      const group = grouped.get(row.date)
      if (group) group.push(row)
      else grouped.set(row.date, [row])
    }
    return grouped
  }, [transactions.data])
  const chargeCounts = useSubscriptionYearChargeCounts(
    transactions.data?.transactions.some((row) => row.entry_kind === 'subscription_charge') ?? false
  )
  const updated = items
    .map((item) => item.generated_at)
    .filter((value): value is string => Boolean(value))
    .sort((a, b) => Date.parse(a) - Date.parse(b))
    .at(-1)
  const failed = query.isError || feed?.items[0]?.status === 'failed'
  return (
    <TransactionPillMenuProvider>
      <section className="min-w-0 space-y-3" aria-labelledby="weekly-summary-heading">
        <div className="flex items-baseline justify-between gap-4 px-1">
          <OverviewSectionTitle id="weekly-summary-heading" className="mb-0">
            Weekly summary
          </OverviewSectionTitle>
          {updated ? (
            <p className="text-xs text-muted-foreground">
              Updated{' '}
              {new Intl.DateTimeFormat(undefined, {
                month: 'short',
                day: 'numeric',
                hour: 'numeric',
                minute: '2-digit',
                timeZone: timezone,
              }).format(new Date(updated))}
            </p>
          ) : null}
        </div>
        <VestryCard className={cn('divide-y divide-border/40', OVERVIEW_OUTER_CARD_SHADOW_CLASS)}>
          {items.map((item) => (
            <DailySummary
              key={item.date}
              item={item}
              isToday={item.date === today}
              rows={rowsByDate.get(item.date) ?? EMPTY_ROWS}
              categoriesById={categoriesById}
              chargeCounts={chargeCounts}
              pending={
                transactions.isPlaceholderData || (!transactions.data && transactions.isPending)
              }
              failed={!transactions.data && transactions.isError}
              onRetry={transactions.refetch}
            />
          ))}
          {!items.length ? (
            failed ? (
              <p className="px-5 py-4 text-sm text-muted-foreground">
                Couldn’t update your summary.
              </p>
            ) : (
              <div aria-label="Loading weekly summaries">
                {Array.from({ length: 7 }, (_, index) => (
                  <div
                    key={index}
                    className="flex items-center gap-3 border-b border-border/40 px-5 py-4 last:border-b-0"
                  >
                    <Skeleton variant="shimmer" className="h-3 w-20" />
                    <Skeleton variant="shimmer" className="h-4 w-64 max-w-[65%]" />
                  </div>
                ))}
              </div>
            )
          ) : null}
          {failed && feed ? (
            <div className="flex items-baseline gap-3 px-5 py-3 text-xs text-muted-foreground">
              <span>Couldn’t update today’s summary.</span>
              <button
                type="button"
                className="text-foreground underline underline-offset-4"
                onClick={() => void query.retry(feed.automation_id)}
              >
                Retry
              </button>
            </div>
          ) : null}
        </VestryCard>
      </section>
    </TransactionPillMenuProvider>
  )
}
