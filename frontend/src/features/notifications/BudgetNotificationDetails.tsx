import { BudgetHealthStatus } from '@/components/budgeting/BudgetHealthStatus'
import { BudgetScopeTable } from '@/components/budgeting/BudgetScopeTable'
import { CategoryBudgetForecast } from '@/components/budgeting/CategoryBudgetForecast'
import { MonthlyPaceCard } from '@/components/budgeting/MonthlyPaceCard'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { defaultColorForName } from '@/features/categories/categoryTree'
import { useCategories } from '@/features/categories/hooks'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import type { Notification } from '@/shared/api/generated/model'

// Published by notifications/monitor.py. Names and notification copy are not identities.
export function budgetNotificationTarget(eventKey: string) {
  const match = /^budget:([^:]+):(\d{4}-(?:0[1-9]|1[0-2]))(?::(category|tag):(.+))?:\d+$/.exec(
    eventKey
  )
  return match
    ? {
        ledgerId: match[1],
        month: match[2],
        kind: match[3] as 'category' | 'tag' | undefined,
        identity: match[4],
      }
    : null
}

function BudgetDetailContent({
  target,
}: {
  target: NonNullable<ReturnType<typeof budgetNotificationTarget>>
}) {
  const timezone = useProfileTimezone()
  const query = useBudgetPlan(target.month, { asOfDate: getLocalDateKey(new Date(), timezone) })
  if (query.isPending) return <span hidden data-notification-detail-loading />
  if (query.isError)
    return (
      <div role="alert" className="text-sm text-muted-foreground">
        Could not load budget details.{' '}
        <button type="button" className="underline" onClick={() => void query.refetch()}>
          Retry
        </button>
      </div>
    )
  const plan = query.data
  if (!plan || plan.ledger_id !== target.ledgerId || plan.month !== target.month) {
    return (
      <p className="text-sm text-muted-foreground">
        This budget is unavailable in the current ledger.
      </p>
    )
  }
  if (plan.availability !== 'available') {
    return (
      <p className="text-sm text-muted-foreground">No saved budget is available for this month.</p>
    )
  }
  if (target.kind === 'category') {
    if (!plan.categories.some((category) => category.category_id === target.identity)) {
      return (
        <p className="text-sm text-muted-foreground">
          This category is no longer available in the budget.
        </p>
      )
    }
    return <CategoryBudgetForecast plan={plan} focusedCategoryId={target.identity} />
  }
  if (target.kind === 'tag') {
    const tag = plan.tags.find((entry) => entry.tag === target.identity)
    if (!tag)
      return (
        <p className="text-sm text-muted-foreground">
          This business tag is no longer available in the budget.
        </p>
      )
    return (
      <BudgetScopeTable
        rows={[
          {
            key: tag.tag,
            label: tag.tag,
            budget: tag.allocated_amount,
            budgetInput: String(tag.allocated_amount),
            spent: tag.spent,
            remaining: tag.remaining,
            utilizationPct: tag.utilization_pct,
            currency: plan.currency,
            editable: false,
            inputLabel: `${tag.tag} budget`,
            allocationPct: tag.allocation_pct,
            forecast: tag.forecast,
            dailyBudget: tag.daily_budget_amount,
            periodDailyBudget: tag.period_daily_budget_amount,
            allocationStats: tag.allocation_stats,
          },
        ]}
      />
    )
  }
  return <MonthlyPaceCard plan={plan} />
}

function BudgetCategoryTitle({
  categoryId,
  fallbackTitle,
}: { categoryId: string; fallbackTitle: string }) {
  const { data } = useCategories()
  const category = data?.items.find((entry) => entry.id === categoryId)
  const name = category?.name ?? fallbackTitle.replace(/ budget$/i, '')
  return (
    <>
      <CategoryTreeMarker
        color={category?.color || defaultColorForName(name)}
        group={category ? !category.is_leaf : false}
      />
      {name}
    </>
  )
}

function BudgetCategoryHealth({
  target,
}: {
  target: NonNullable<ReturnType<typeof budgetNotificationTarget>>
}) {
  const timezone = useProfileTimezone()
  const { data: plan } = useBudgetPlan(target.month, {
    asOfDate: getLocalDateKey(new Date(), timezone),
  })
  if (
    plan?.availability !== 'available' ||
    plan.ledger_id !== target.ledgerId ||
    plan.month !== target.month
  )
    return null
  const pace =
    target.kind === 'category'
      ? plan.categories.find((entry) => entry.category_id === target.identity)?.forecast?.pace
      : target.kind === 'tag'
        ? plan.tags.find((entry) => entry.tag === target.identity)?.forecast?.pace
        : plan.pace
  return <BudgetHealthStatus health={pace?.health} />
}

export default function BudgetNotificationDetails({ item }: { item: Notification }) {
  const timezone = useProfileTimezone()
  const target = budgetNotificationTarget(item.event_key)
  return (
    <div>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="flex items-center gap-2 text-xl font-medium tracking-[-0.03em] text-black dark:text-white">
          {target?.kind === 'category' ? (
            <BudgetCategoryTitle categoryId={target.identity} fallbackTitle={item.title} />
          ) : (
            item.title
          )}
        </h1>
        {target && <BudgetCategoryHealth target={target} />}
      </div>
      <time dateTime={item.occurred_at} className="mt-3 block text-xs text-muted-foreground">
        {new Date(item.occurred_at).toLocaleString(undefined, {
          timeZone: timezone,
          dateStyle: 'medium',
          timeStyle: 'short',
        })}
      </time>
      <div className="mt-8">
        {target ? (
          <BudgetDetailContent target={target} />
        ) : (
          <p className="whitespace-pre-wrap text-sm text-muted-foreground">{item.body}</p>
        )}
      </div>
    </div>
  )
}
