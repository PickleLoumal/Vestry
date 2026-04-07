import { useSubscriptions } from '@/components/subscriptions/api'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/Card'
import { Separator } from '@/components/ui/separator'
import { Skeleton } from '@/components/ui/skeleton'
import { cn, formatCurrency } from '@/lib/utils'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { format, parseISO } from 'date-fns'
import { useMemo } from 'react'
import { MonthlyBudgetUsageCard } from './MonthlyBudgetUsageCard'

function upcomingSubscriptions(items: SubscriptionResponse[]) {
  return [...items]
    .filter((s) => s.active)
    .sort((a, b) => a.next_billing_date.localeCompare(b.next_billing_date))
    .slice(0, 6)
}

export interface OverviewSidebarProps {
  className?: string
}

export function OverviewSidebar({ className }: OverviewSidebarProps) {
  const { data: subData, isLoading: subLoading } = useSubscriptions(true)
  const subscriptionItems = subData?.items ?? []
  const upcoming = useMemo(() => upcomingSubscriptions(subscriptionItems), [subscriptionItems])

  return (
    <div className={cn('flex flex-col gap-6', className)}>
      <MonthlyBudgetUsageCard />

      <Card>
        <CardHeader className="flex flex-col gap-1.5">
          <CardTitle>Upcoming payments</CardTitle>
          <CardDescription>Subscriptions with the next charge date.</CardDescription>
        </CardHeader>
        <CardContent>
          {subLoading ? (
            <Skeleton className="h-48 w-full rounded-md" />
          ) : upcoming.length === 0 ? (
            <p className="text-sm text-muted-foreground">No active subscriptions.</p>
          ) : (
            <ul className="flex flex-col gap-0">
              {upcoming.map((s, i) => (
                <li key={s.id}>
                  {i > 0 ? <Separator className="my-3" /> : null}
                  <div className="flex flex-col gap-1">
                    <div className="flex items-start justify-between gap-2">
                      <span className="font-medium leading-tight">{s.name}</span>
                      <span className="shrink-0 tabular-nums text-sm text-muted-foreground">
                        {formatCurrency(s.amount, s.currency)}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
                      <span>
                        {(() => {
                          try {
                            return format(parseISO(s.next_billing_date), 'MMM d, yyyy')
                          } catch {
                            return s.next_billing_date
                          }
                        })()}
                      </span>
                      <span>·</span>
                      <span className="capitalize">{s.frequency}</span>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
