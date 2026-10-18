import { useQuery } from '@tanstack/react-query'
import { formatDistanceStrict, formatDistanceToNowStrict } from 'date-fns'
import { CircleX, Clock3, Play, Radio, CalendarDays } from '@/components/icons/AppIcons'
import { lazy, Suspense } from 'react'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { cn } from '@/lib/utils'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { listAutomationRuns } from '@/features/automations/api'
import { automationKeys, useAutomation } from '@/features/automations/hooks'
import { useUserAuth } from '@/contexts/UserAuthContext'
import type { Notification } from '@/shared/api/generated/model'

const AutomationEvidenceAnswer = lazy(() =>
  import('./AutomationEvidenceAnswer').then((module) => ({
    default: module.AutomationEvidenceAnswer,
  }))
)

export function AutomationNotificationDetails({ item }: { item: Notification }) {
  const { me } = useUserAuth()
  const automationId = item.source_id ?? item.href.split('/automations/')[1]?.split('?')[0] ?? ''
  const runId = item.event_key.split(':')[1]
  const automation = useAutomation(automationId)
  const query = useQuery({
    queryKey: [...automationKeys.runs(automationId), me?.id, runId],
    queryFn: ({ signal }) => listAutomationRuns(automationId, runId, signal),
    enabled: Boolean(automationId && runId && me?.authenticated),
    staleTime: 30_000,
  })
  const run = query.data?.find((candidate) => candidate.id === runId)
  const attempt = run?.attempts.at(-1)
  const TriggerIcon =
    run?.trigger === 'manual' ? Play : run?.trigger === 'event' ? Radio : CalendarDays
  return (
    <>
      {automation.isPending && <span hidden data-notification-detail-loading />}
      <h1 className="text-xl font-medium tracking-[-0.03em] text-black dark:text-white">
        {run?.result?.title ?? item.title}
      </h1>
      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-muted-foreground">
        <span>{automation.data?.name ?? item.body}</span>
        {item.severity === 'error' && (
          <Tooltip>
            <TooltipTrigger asChild>
              <span tabIndex={0} aria-label="Failed">
                <CircleX size={14} className="text-destructive" />
              </span>
            </TooltipTrigger>
            <TooltipContent>Failed</TooltipContent>
          </Tooltip>
        )}
        <time dateTime={item.occurred_at} className="transition-colors hover:text-foreground">
          {formatDistanceToNowStrict(new Date(item.occurred_at), { addSuffix: true })}
        </time>
        {run && (
          <Tooltip>
            <TooltipTrigger asChild>
              <span tabIndex={0} aria-label={run.trigger}>
                <TriggerIcon size={14} />
              </span>
            </TooltipTrigger>
            <TooltipContent>
              {run.trigger === 'manual'
                ? 'Manual run'
                : run.trigger === 'event'
                  ? 'Event triggered'
                  : 'Scheduled run'}
            </TooltipContent>
          </Tooltip>
        )}
        {attempt?.started_at && attempt.completed_at && (
          <span className="inline-flex items-center gap-1.5">
            <Clock3 size={13} aria-hidden />
            {formatDistanceStrict(new Date(attempt.started_at), new Date(attempt.completed_at))}
          </span>
        )}
      </div>
      {run?.result?.summary?.trim() && (
        <VestryCard
          className={cn(
            'mt-6 bg-[#f1f1f1] [--summary-glow:rgba(255,255,255,0.85)] dark:bg-[#111111] dark:[--summary-glow:rgba(255,255,255,0.05)] px-6 py-10 sm:-mx-6 sm:px-8 sm:py-12 lg:-mx-8',
            OVERVIEW_OUTER_CARD_SHADOW_CLASS
          )}
          style={{
            backgroundImage:
              'radial-gradient(ellipse 45% 65% at 50% 100%, var(--summary-glow), transparent 100%)',
            backgroundOrigin: 'border-box',
            backgroundClip: 'border-box',
          }}
        >
          <p className="whitespace-pre-wrap text-sm font-medium leading-relaxed text-black dark:text-white">
            {run.result.summary}
          </p>
        </VestryCard>
      )}
      {query.isPending ? (
        <span hidden data-notification-detail-loading />
      ) : query.isError ? (
        <div className="mt-8 flex items-center gap-3 text-sm text-muted-foreground">
          Could not load this run
          <Button size="xs" variant="ghost" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      ) : (
        <div className={run?.result?.summary?.trim() ? 'mt-2' : 'mt-8'}>
          {run?.error && (
            <p className="mb-6 whitespace-pre-wrap text-sm text-destructive">{run.error}</p>
          )}
          {attempt?.session_id ? (
            <Suspense
              fallback={<span hidden data-notification-detail-loading />}
            >
              <AutomationEvidenceAnswer attempt={attempt} result={run?.result ?? null} />
            </Suspense>
          ) : (
            !run?.error && <p className="text-sm text-muted-foreground">No saved result</p>
          )}
        </div>
      )}
    </>
  )
}
