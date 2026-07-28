import { ArrowLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import { Avatar } from '@/components/ui/avatar'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { automationCreateAiPrefill } from '@/features/automations/AutomationCreateMenu'
import { getAutomationRunPreview, listAutomationRuns } from '@/features/automations/api'
import { automationExpertIdentity } from '@/features/automations/avatar'
import {
  automationKeys,
  useAutomationSkills,
  useAutomations,
  useMarkAutomationRunReviewed,
  useRunAutomationNow,
} from '@/features/automations/hooks'
import type {
  Automation,
  AutomationRun,
  AutomationRunPreview,
  AutomationSkill,
} from '@/features/automations/types'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import { PlayIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueries } from '@tanstack/react-query'
import BoringAvatar from 'boring-avatars'
import { ChevronDown, Plus } from 'lucide-react'
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { toast } from 'sonner'

const OVERVIEW_AUTOMATION_STORAGE_KEY = 'vestry:overview-automation-id'
const OVERVIEW_CARD_EDGE_CLASS =
  'shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_1px_2px_-1px_rgba(0,0,0,0.06),0_8px_20px_-14px_rgba(0,0,0,0.14)]'

export type OverviewAutomationExpert = {
  automation: Automation
  run: AutomationRun | null
  preview: AutomationRunPreview | null
  isLoading?: boolean
  isPreviewLoading?: boolean
}

function latestRun(runs: AutomationRun[] | undefined): AutomationRun | null {
  if (!runs?.length) return null
  return (
    [...runs].sort((left, right) => {
      return new Date(right.updated_at).getTime() - new Date(left.updated_at).getTime()
    })[0] ?? null
  )
}

function formatRunTime(value: string | null | undefined) {
  if (!value) return 'Not run yet'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('en-HK', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  }).format(date)
}

function previewText(
  automation: Automation,
  run: AutomationRun | null,
  preview: AutomationRunPreview | null
) {
  if (preview?.summary) return preview.summary
  if (run?.status === 'running' || run?.status === 'queued') {
    return 'Vestry is reviewing the latest changes. Its verified summary will appear here when the run completes.'
  }
  if (run?.status === 'needs_approval') {
    return 'This expert needs one decision from you before the review can continue.'
  }
  if (run?.status === 'failed') {
    return run.error || 'The latest review did not complete. Open the automation to inspect it.'
  }
  return automation.instruction
}

function humanizeIdentifier(value: string) {
  return value
    .replace(/[-_]+/g, ' ')
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
    .trim()
}

function skillSummary(automation: Automation, skills: AutomationSkill[]) {
  const skillNames = new Map(skills.map((skill) => [skill.id, skill.display_name]))
  const configuredSkills = automation.execution_config.skill_ids
    .map((skillId) => skillNames.get(skillId) || humanizeIdentifier(skillId))
    .filter(Boolean)
    .slice(0, 3)
  if (configuredSkills.length) return configuredSkills.join(' · ')

  const capabilities = automation.execution_config.enabled_tool_names
    .map(humanizeIdentifier)
    .slice(0, 3)
  if (capabilities.length) return capabilities.join(' · ')
  return 'Financial review · evidence · follow-through'
}

function AutomationPersonaAvatar({
  automation,
  className,
}: {
  automation: Automation
  className?: string
}) {
  const { avatar } = automationExpertIdentity(automation)
  return (
    <Avatar className={cn('size-10 rounded-full', className)}>
      <BoringAvatar
        size="100%"
        name={avatar.seed}
        variant={avatar.variant}
        colors={avatar.colors}
        className="size-full"
        aria-hidden
      />
    </Avatar>
  )
}

function ExpertAutomationCard({
  item,
  skills,
  onOpen,
}: {
  item: OverviewAutomationExpert
  skills: AutomationSkill[]
  onOpen?: (item: OverviewAutomationExpert) => void
}) {
  const profile = automationExpertIdentity(item.automation)
  const finding = previewText(item.automation, item.run, item.preview)

  if (item.isLoading) {
    return (
      <VestryCard className={cn('w-[21.5rem] shrink-0 snap-start p-4', OVERVIEW_CARD_EDGE_CLASS)}>
        <div className="flex items-center gap-2">
          <Skeleton className="size-5 rounded-full" />
          <Skeleton className="h-3.5 w-36" />
        </div>
        <Skeleton className="mt-6 h-4 w-full" />
        <Skeleton className="mt-2 h-4 w-4/5" />
      </VestryCard>
    )
  }

  return (
    <VestryCard
      className={cn(
        'group w-[min(21.5rem,calc(100vw-3rem))] shrink-0 snap-start transition-[transform,box-shadow] duration-200 hover:-translate-y-0.5 hover:shadow-md',
        OVERVIEW_CARD_EDGE_CLASS
      )}
    >
      <button
        type="button"
        onClick={() => onOpen?.(item)}
        className="flex h-full min-h-[12.5rem] w-full flex-col p-4 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-inset"
        aria-label={`Open ${item.automation.name}`}
      >
        <span className="flex items-center gap-2">
          <AutomationPersonaAvatar automation={item.automation} className="size-5" />
          <span className="min-w-0 flex-1 truncate text-[14px] font-medium tracking-[-0.015em] text-zinc-950">
            {profile.name}
          </span>
        </span>

        <span className="vestry-type-xs mt-4 block truncate text-zinc-400">
          {skillSummary(item.automation, skills)}
        </span>
        {item.isPreviewLoading ? (
          <span className="mt-3 space-y-2">
            <Skeleton className="block h-3.5 w-full" />
            <Skeleton className="block h-3.5 w-4/5" />
          </span>
        ) : (
          <span className="mt-3 line-clamp-2 text-[13px] leading-5 text-zinc-500">{finding}</span>
        )}

        <span className="vestry-type-xs mt-auto flex items-center justify-between gap-3 pt-5 text-zinc-400">
          <span className="truncate">
            {item.run ? `Last run ${formatRunTime(item.run.updated_at)}` : item.automation.name}
          </span>
          <HugeiconsIcon
            icon={ArrowRight01Icon}
            size={14}
            strokeWidth={1.8}
            className="shrink-0 text-zinc-700 transition-transform duration-200 group-hover:translate-x-0.5"
            aria-hidden
          />
        </span>
      </button>
    </VestryCard>
  )
}

export type OverviewAutomationPreviewViewProps = {
  automations: Automation[]
  automation: Automation | null
  run: AutomationRun | null
  preview: AutomationRunPreview | null
  experts?: OverviewAutomationExpert[]
  skills?: AutomationSkill[]
  greetingName?: string
  dateLabel?: string
  isLoading?: boolean
  isPreviewLoading?: boolean
  isRunningNow?: boolean
  className?: string
  kpiRow?: ReactNode
  onSelectAutomation?: (automationId: string) => void
  onRunNow?: () => void
  onOpenRun?: () => void
  onOpenExpert?: (item: OverviewAutomationExpert) => void
}

export function OverviewAutomationPreviewView({
  automations,
  automation,
  run,
  preview,
  experts,
  skills = [],
  greetingName = 'there',
  dateLabel,
  isLoading = false,
  isPreviewLoading = false,
  isRunningNow = false,
  className,
  kpiRow,
  onSelectAutomation,
  onRunNow,
  onOpenRun,
  onOpenExpert,
}: OverviewAutomationPreviewViewProps) {
  const [selectorOpen, setSelectorOpen] = useState(false)
  const carouselRef = useRef<HTMLDivElement>(null)
  const resolvedExperts =
    experts ??
    automations.map((item) => ({
      automation: item,
      run: item.id === automation?.id ? run : null,
      preview: item.id === automation?.id ? preview : null,
      isPreviewLoading: item.id === automation?.id && isPreviewLoading,
    }))

  const scrollExperts = (direction: -1 | 1) => {
    carouselRef.current?.scrollBy({ left: direction * 368, behavior: 'smooth' })
  }

  if (isLoading) {
    return (
      <section className={cn('space-y-6', className)} aria-label="Automation overview">
        <div>
          <Skeleton className="h-3 w-32" />
          <Skeleton className="mt-3 h-7 w-56" />
        </div>
        <Skeleton className="h-[20rem] rounded-[22px]" />
        <Skeleton className="h-[15rem] rounded-[18px]" />
      </section>
    )
  }

  if (!automation) {
    return (
      <section className={cn('space-y-6', className)} aria-label="Automation overview">
        <header>
          <p className="vestry-type-xs font-medium uppercase tracking-[0.13em] text-zinc-400">
            {dateLabel || 'Your financial day'}
          </p>
          <h1 className="mt-2">
            <strong className="block text-[28px] font-medium leading-tight tracking-[-0.035em] text-zinc-950 sm:text-[30px]">
              Good morning, {greetingName}
            </strong>
          </h1>
        </header>
        <VestryCard className={cn('bg-muted/40', OVERVIEW_CARD_EDGE_CLASS)}>
          <div className="px-5 py-6 sm:px-7 sm:py-7">
            <div className="max-w-2xl">
              <p className="vestry-type-xs font-medium uppercase tracking-[0.13em] text-zinc-500">
                Daily briefing
              </p>
              <h2 className="mt-5 text-balance text-[24px] font-medium leading-[1.22] tracking-[-0.035em] text-zinc-950 sm:text-[28px]">
                Put your finances on a daily review cycle.
              </h2>
              <Button asChild className="mt-6 h-8 rounded-lg bg-zinc-950 px-3 text-xs text-white">
                <Link
                  to={`/chat?new=1&prefill=${encodeURIComponent(
                    automationCreateAiPrefill(
                      'Help me create a weekday morning Automation for my Overview. It should combine the right financial skills and produce one concise daily summary with evidence, risks, and next actions.'
                    )
                  )}`}
                >
                  Create daily briefing
                  <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.8} />
                </Link>
              </Button>
            </div>
          </div>
          {kpiRow ? <div className="px-3 pb-3 sm:px-4 sm:pb-4">{kpiRow}</div> : null}
        </VestryCard>
      </section>
    )
  }

  const mainText = previewText(automation, run, preview)
  const isActiveRun = run?.status === 'queued' || run?.status === 'running'
  const canOpenRun = Boolean(run?.attempts.at(-1)?.session_id && onOpenRun)
  return (
    <section className={cn('min-w-0 space-y-7', className)} aria-label="Automation overview">
      <header>
        <div>
          <p className="vestry-type-xs font-medium uppercase tracking-[0.13em] text-zinc-400">
            {dateLabel || 'Your financial day'}
          </p>
          <h1 className="mt-2">
            <strong className="block text-[28px] font-medium leading-tight tracking-[-0.035em] text-zinc-950 sm:text-[30px]">
              Good morning, {greetingName}
            </strong>
          </h1>
        </div>
      </header>

      <VestryCard className={cn('bg-muted/40', OVERVIEW_CARD_EDGE_CLASS)}>
        <div className="px-5 pt-5 sm:px-7 sm:pt-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <Popover
              open={selectorOpen}
              onOpenChange={(open) => setSelectorOpen(automations.length > 1 && open)}
            >
              <PopoverTrigger asChild>
                <button
                  type="button"
                  disabled={automations.length <= 1}
                  className="group -my-1.5 -ml-2 flex min-w-0 items-center gap-2 rounded-full px-2 py-1.5 text-left transition-colors hover:bg-black/[0.045] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300 aria-expanded:bg-black/[0.045] disabled:pointer-events-none"
                  aria-label="Choose daily briefing automation"
                >
                  <AutomationPersonaAvatar automation={automation} className="size-5" />
                  <span className="vestry-type-small block max-w-56 truncate text-zinc-800">
                    {automation.name}
                  </span>
                  {automations.length > 1 ? (
                    <ChevronDown
                      className="size-3.5 shrink-0 text-zinc-400 transition-transform group-aria-expanded:rotate-180"
                      aria-hidden
                    />
                  ) : null}
                </button>
              </PopoverTrigger>
              {automations.length > 1 ? (
                <VestrySelectionMenuContent align="start" className="w-72 pb-1 pt-1">
                  {automations.map((item) => (
                    <VestrySelectionMenuOption
                      key={item.id}
                      icon={<AutomationPersonaAvatar automation={item} className="size-4" />}
                      label={item.name}
                      selected={item.id === automation.id}
                      className="h-9 rounded-full"
                      onSelect={() => {
                        setSelectorOpen(false)
                        onSelectAutomation?.(item.id)
                      }}
                    />
                  ))}
                </VestrySelectionMenuContent>
              ) : null}
            </Popover>
          </div>

          <div className="mt-5 grid gap-6 pb-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
            <div className="max-w-[52rem]">
              <p className="vestry-type-small text-zinc-500">
                {run
                  ? `Prepared ${formatRunTime(run.updated_at)} · ${resolvedExperts.length} experts on call`
                  : `Configured for ${automation.trigger_summary}`}
              </p>
              {isPreviewLoading ? (
                <div className="mt-3 space-y-2">
                  <Skeleton className="h-6 w-11/12 bg-white/60" />
                  <Skeleton className="h-6 w-4/5 bg-white/60" />
                  <Skeleton className="h-6 w-3/5 bg-white/60" />
                </div>
              ) : (
                <h2 className="mt-3 line-clamp-3 text-pretty text-[22px] leading-[1.3] tracking-[-0.032em] text-zinc-950 sm:text-[25px]">
                  <strong className="font-medium">{mainText}</strong>
                </h2>
              )}
            </div>

            <div className="flex shrink-0 items-center gap-2">
              {canOpenRun ? (
                <Button type="button" onClick={onOpenRun} size="sm" className="vestry-type-small">
                  Review
                  <HugeiconsIcon icon={ArrowRight01Icon} size={12} strokeWidth={1.8} />
                </Button>
              ) : (
                <Button
                  type="button"
                  onClick={onRunNow}
                  disabled={isRunningNow || isActiveRun || automation.status === 'paused'}
                  size="sm"
                >
                  <HugeiconsIcon icon={PlayIcon} size={13} strokeWidth={1.8} />
                  {isRunningNow ? 'Starting…' : isActiveRun ? 'Reviewing…' : 'Run briefing'}
                </Button>
              )}
              <Button
                asChild
                variant="ghost"
                className="h-8 rounded-lg px-2.5 text-[12px] text-zinc-600 hover:bg-white/70 hover:text-zinc-950"
              >
                <Link to={`/automations/${encodeURIComponent(automation.id)}`}>Settings</Link>
              </Button>
            </div>
          </div>
        </div>

        {kpiRow ? <div className="px-3 pb-3 sm:px-4 sm:pb-4">{kpiRow}</div> : null}
      </VestryCard>

      <section aria-labelledby="expert-team-heading">
        <div className="mb-3 flex items-center justify-between gap-4">
          <div className="flex items-center gap-2">
            <h2
              id="expert-team-heading"
              className="text-[16px] font-medium tracking-[-0.02em] text-zinc-950"
            >
              Your expert team
            </h2>
            <span className="flex h-4 min-w-4 items-center justify-center rounded-full bg-zinc-100 px-1 text-[10px] font-medium text-zinc-500">
              {resolvedExperts.length}
            </span>
          </div>
          <div className="flex items-center gap-1">
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={() => scrollExperts(-1)}
              className="rounded-lg text-zinc-500 hover:bg-zinc-100 hover:text-zinc-950"
              aria-label="Previous experts"
            >
              <HugeiconsIcon icon={ArrowLeft01Icon} size={14} strokeWidth={1.8} />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={() => scrollExperts(1)}
              className="rounded-lg text-zinc-500 hover:bg-zinc-100 hover:text-zinc-950"
              aria-label="Next experts"
            >
              <HugeiconsIcon icon={ArrowRight01Icon} size={14} strokeWidth={1.8} />
            </Button>
          </div>
        </div>

        <div
          ref={carouselRef}
          className="scrollbar-hide -mx-2 -mt-2 flex snap-x snap-mandatory scroll-px-2 gap-3 overflow-x-auto px-2 pb-3 pt-4 scroll-smooth"
        >
          {resolvedExperts.map((item) => (
            <ExpertAutomationCard
              key={item.automation.id}
              item={item}
              skills={skills}
              onOpen={onOpenExpert}
            />
          ))}
          <VestryCard className="w-48 shrink-0 snap-start border border-dashed border-border shadow-none">
            <Link
              to={`/chat?new=1&prefill=${encodeURIComponent(
                automationCreateAiPrefill(
                  'Help me create another financial expert for my Overview. Ask what role it should own, then choose the right skills and schedule for its Automation.'
                )
              )}`}
              className="group flex min-h-[12.5rem] flex-col items-center justify-center gap-3 p-4 text-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
            >
              <Plus className="size-5 text-zinc-400" strokeWidth={1.6} aria-hidden />
              <span className="block text-[13px] font-medium text-zinc-400">
                Shape another expert
              </span>
            </Link>
          </VestryCard>
        </div>
      </section>
    </section>
  )
}

export function OverviewAutomationPreview({
  className,
  kpiRow,
}: {
  className?: string
  kpiRow?: ReactNode
}) {
  const navigate = useNavigate()
  const { me } = useUserAuth()
  const timezone = useProfileTimezone()
  const automationsQuery = useAutomations()
  const skillsQuery = useAutomationSkills()
  const [selectedId, setSelectedId] = useState<string | null>(() => {
    if (typeof window === 'undefined') return null
    return window.localStorage.getItem(OVERVIEW_AUTOMATION_STORAGE_KEY)
  })
  const automations = automationsQuery.data ?? []

  const runQueries = useQueries({
    queries: automations.map((automation) => ({
      queryKey: automationKeys.runs(automation.id),
      queryFn: () => listAutomationRuns(automation.id),
      enabled: Boolean(automation.id),
      refetchInterval: 60_000,
    })),
  })
  const runs = runQueries.map((query) => latestRun(query.data))
  const sessionIds = runs.map((run) => run?.attempts.at(-1)?.session_id ?? '')
  const previewQueries = useQueries({
    queries: sessionIds.map((sessionId, index) => ({
      queryKey: automationKeys.runPreview(sessionId),
      queryFn: () => getAutomationRunPreview(sessionId),
      enabled: Boolean(sessionId),
      refetchInterval:
        runs[index]?.status === 'queued' || runs[index]?.status === 'running' ? 5_000 : false,
    })),
  })
  const expertItems: OverviewAutomationExpert[] = automations.map((automation, index) => ({
    automation,
    run: runs[index] ?? null,
    preview: previewQueries[index]?.data ?? null,
    isLoading: runQueries[index]?.isLoading,
    isPreviewLoading: Boolean(sessionIds[index]) && previewQueries[index]?.isLoading,
  }))
  const automation = useMemo(() => {
    return (
      automations.find((item) => item.id === selectedId) ??
      automations.find((item) => item.status === 'active') ??
      automations[0] ??
      null
    )
  }, [automations, selectedId])
  const briefing = expertItems.find((item) => item.automation.id === automation?.id) ?? null
  const runNow = useRunAutomationNow()
  const markReviewed = useMarkAutomationRunReviewed()

  useEffect(() => {
    if (!automation || selectedId === automation.id) return
    setSelectedId(automation.id)
  }, [automation, selectedId])

  const selectAutomation = (automationId: string) => {
    setSelectedId(automationId)
    window.localStorage.setItem(OVERVIEW_AUTOMATION_STORAGE_KEY, automationId)
  }

  const openExpert = async (item: OverviewAutomationExpert) => {
    const sessionId = item.run?.attempts.at(-1)?.session_id
    if (!sessionId) {
      navigate(`/automations/${encodeURIComponent(item.automation.id)}`)
      return
    }
    if (item.run && !item.run.reviewed_at) {
      try {
        await markReviewed.mutateAsync(item.run.id)
      } catch {
        // Opening the result is more important than the unread marker.
      }
    }
    navigate(`/chat?session=${encodeURIComponent(sessionId)}`)
  }

  const startRun = async () => {
    if (!automation) return
    try {
      await runNow.mutateAsync(automation.id)
    } catch (error) {
      toast.error('Could not start this automation', {
        description: error instanceof Error ? error.message : 'Try again.',
      })
    }
  }

  const currentDate = useMemo(
    () =>
      new Intl.DateTimeFormat('en-HK', {
        timeZone: timezone,
        weekday: 'long',
        month: 'long',
        day: 'numeric',
      })
        .format(new Date())
        .toUpperCase(),
    [timezone]
  )
  const greetingName = useMemo(() => {
    const candidate = me?.displayName?.trim() || me?.username?.split('@')[0]?.trim()
    return candidate?.split(/\s+/)[0] || 'there'
  }, [me?.displayName, me?.username])

  return (
    <OverviewAutomationPreviewView
      automations={automations}
      automation={automation}
      run={briefing?.run ?? null}
      preview={briefing?.preview ?? null}
      experts={expertItems}
      skills={skillsQuery.data ?? []}
      greetingName={greetingName}
      dateLabel={currentDate}
      isLoading={automationsQuery.isLoading}
      isPreviewLoading={briefing?.isPreviewLoading}
      isRunningNow={runNow.isPending}
      className={className}
      kpiRow={kpiRow}
      onSelectAutomation={selectAutomation}
      onRunNow={() => void startRun()}
      onOpenRun={() => {
        if (briefing) void openExpert(briefing)
      }}
      onOpenExpert={(item) => void openExpert(item)}
    />
  )
}
