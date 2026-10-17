import { AiCurrencyProvider } from '@/components/settings/AiCost'
import { PlanUsageCard } from '@/components/settings/PlanUsageCard'
import { useAiReportingCurrency } from '@/components/settings/useAiReportingCurrency'
import { usePlanUsage } from '@/components/settings/usePlanUsage'
import { usePlanUsagePreferences } from '@/components/settings/usePlanUsagePreferences'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { getLocalMonthKey, useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import type { Notification } from '@/shared/api/generated/model'
import { toast } from 'sonner'

export default function UsageNotificationDetails({ item }: { item: Notification }) {
  const { me } = useUserAuth()
  const timezone = useProfileTimezone()
  const today = useLocalDateKey(timezone)
  const month =
    /^usage:(\d{4}-(?:0[1-9]|1[0-2])):/.exec(item.event_key)?.[1] ??
    getLocalMonthKey(new Date(item.occurred_at), timezone)
  const query = usePlanUsage(month, today, timezone)
  const conversion = useAiReportingCurrency()
  const { preferences, updatePreferences } = usePlanUsagePreferences(me?.id)

  return (
    <AiCurrencyProvider value={conversion}>
      {query.isPending && <span hidden data-notification-detail-loading />}
      <h1 className="text-xl font-medium tracking-[-0.03em] text-black dark:text-white">
        {item.title}
      </h1>
      <time dateTime={item.occurred_at} className="mt-3 block text-xs text-muted-foreground">
        {new Date(item.occurred_at).toLocaleString(undefined, {
          timeZone: timezone,
          dateStyle: 'medium',
          timeStyle: 'short',
        })}
      </time>
      <div className="mt-8">
        <PlanUsageCard
          query={query}
          today={today}
          extraUsage={preferences.extraUsage}
          canEnableExtraUsage={Boolean(me?.id)}
          onEnableExtraUsage={() => {
            if (!me?.id) return
            try {
              updatePreferences({ extraUsage: true })
            } catch {
              toast.error('Could not save plan preferences', {
                description: 'Allow local storage and try again.',
              })
            }
          }}
        />
      </div>
    </AiCurrencyProvider>
  )
}
