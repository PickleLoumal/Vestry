import { SETTINGS_FIELDS } from '@/components/layout/settingsNavigation'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import { transactionKeys } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { GROUPED_FORM_SURFACE_CLASS } from '@/components/ui/grouped-form-surface'
import { Skeleton } from '@/components/ui/skeleton'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { customFetch } from '@/shared/api'
import type { BookkeepingActivityResponse } from '@/shared/api/generated/model'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { ActivityHeatmap, ActivityViewSelector } from './ActivityHeatmap'
import type { ActivityView } from './bookkeepingActivityChart'

export function BookkeepingActivity() {
  const timezone = useProfileTimezone()
  const [view, setView] = useState<ActivityView>('daily')
  const query = useQuery({
    queryKey: [...transactionKeys.all, 'bookkeeping-activity', timezone],
    queryFn: () => customFetch<BookkeepingActivityResponse>('/transactions/activity'),
  })
  return (
    <section
      id={SETTINGS_FIELDS.bookkeeping.id}
      tabIndex={-1}
      className="settings-target space-y-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SettingsSectionTitle>{SETTINGS_FIELDS.bookkeeping.text}</SettingsSectionTitle>
        <ActivityViewSelector view={view} onChange={setView} />
      </div>
      <div className={`${GROUPED_FORM_SURFACE_CLASS} p-4`}>
        {query.isPending ? (
          <Skeleton className="h-40 w-full" />
        ) : query.isError ? (
          <div
            role="alert"
            className="flex items-center justify-between gap-4 text-sm text-muted-foreground"
          >
            Could not load bookkeeping activity.
            <Button type="button" size="sm" variant="ghost" onClick={() => void query.refetch()}>
              Retry
            </Button>
          </div>
        ) : (
          <ActivityHeatmap key={view} data={query.data} view={view} label="Bookkeeping activity" />
        )}
      </div>
    </section>
  )
}
