import { ActivityHeatmap, ActivityViewSelector } from '@/components/settings/ActivityHeatmap'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import type { ActivityView } from '@/components/settings/bookkeepingActivityChart'
import { Button } from '@/components/ui/Button'
import { GROUPED_FORM_SURFACE_CLASS } from '@/components/ui/grouped-form-surface'
import { Skeleton } from '@/components/ui/skeleton'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { customFetch } from '@/shared/api'
import type { AiTokenActivityResponse } from '@/shared/api/generated/model'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

export function TokenActivity() {
  const { me } = useUserAuth()
  const timezone = useProfileTimezone()
  const today = useLocalDateKey(timezone)
  const start = new Date(`${today}T00:00:00Z`)
  start.setUTCDate(start.getUTCDate() - 364)
  const startDate = start.toISOString().slice(0, 10)
  const [view, setView] = useState<ActivityView>('daily')
  const query = useQuery({
    queryKey: ['ai-usage', 'activity', me?.id, timezone, startDate, today],
    enabled: Boolean(me?.id),
    queryFn: ({ signal }) =>
      customFetch<AiTokenActivityResponse>(
        `/ai/usage/activity?start_date=${startDate}&end_date=${today}`,
        {},
        signal
      ),
    staleTime: 60_000,
  })

  return (
    <section className="space-y-3" aria-label="Token heatmap">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SettingsSectionTitle>Token heatmap</SettingsSectionTitle>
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
            Could not load token activity.
            <Button type="button" size="sm" variant="ghost" onClick={() => void query.refetch()}>
              Retry
            </Button>
          </div>
        ) : (
          <ActivityHeatmap
            key={view}
            label="Token activity"
            unit="token"
            view={view}
            data={{
              start_date: startDate,
              end_date: today,
              days: query.data.days,
            }}
          />
        )}
      </div>
    </section>
  )
}
