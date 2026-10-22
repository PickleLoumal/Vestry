import { useUserAuth } from '@/contexts/UserAuthContext'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { customFetch } from '@/shared/api/fetcher'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import type { OverviewInsights } from '@/shared/api/generated/model'
import { runAutomationNow } from './api'
import { automationKeys } from './hooks'

export type { InsightItem } from '@/shared/api/generated/model'

export function useOverviewInsights() {
  const { me } = useUserAuth()
  const timezone = useProfileTimezone()
  const today = useLocalDateKey(timezone)
  const client = useQueryClient()
  const query = useQuery({
    queryKey: [...automationKeys.runLists(), 'insights', me?.id, timezone, today],
    queryFn: ({ signal }) =>
      customFetch<OverviewInsights>('/automations/insights', { method: 'GET', signal }),
    enabled: Boolean(me?.authenticated && me.id),
    staleTime: 10_000,
  })
  const retry = async (automationId: string) => {
    await runAutomationNow(automationId)
    await client.invalidateQueries({ queryKey: automationKeys.runLists() })
  }
  return { ...query, retry, today }
}
