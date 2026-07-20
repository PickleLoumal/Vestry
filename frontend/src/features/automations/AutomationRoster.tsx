import { Button } from '@/components/ui/Button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import {
  Delete02Icon,
  Edit02Icon,
  MoreHorizontalIcon,
  PauseIcon,
  PlayIcon,
  Search01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactNode, useMemo, useState } from 'react'
import { automationScheduleLabel } from './AutomationCard'
import type { Automation, AutomationStatus } from './types'

type RosterFilter = 'all' | 'active' | 'paused'

type AutomationRosterProps = {
  automations: Automation[]
  loading?: boolean
  selectedId?: string
  compact?: boolean
  headerAction?: ReactNode
  onSelect: (automation: Automation) => void
  onEdit?: (automation: Automation) => void
  onRunNow?: (automation: Automation) => void
  onPause?: (automation: Automation) => void
  onResume?: (automation: Automation) => void
  onDelete?: (automation: Automation) => void
  busyAction?: string | null
}

type AutomationRosterRowProps = Omit<
  AutomationRosterProps,
  'automations' | 'loading' | 'compact'
> & {
  automation: Automation
}

function relativeNextRun(value: string | null) {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  const difference = date.getTime() - Date.now()
  const hours = Math.round(difference / 3_600_000)
  const days = Math.round(difference / 86_400_000)
  const formatter = new Intl.RelativeTimeFormat('en', { numeric: 'always' })
  return Math.abs(hours) < 36 ? formatter.format(hours, 'hour') : formatter.format(days, 'day')
}

function TaskMarker({ status }: { status: AutomationStatus }) {
  if (status === 'paused') {
    return (
      <span className="flex size-3 items-center justify-center rounded-full border border-zinc-300 text-zinc-400">
        <HugeiconsIcon icon={PauseIcon} size={6} strokeWidth={2.2} aria-hidden />
      </span>
    )
  }
  return (
    <span
      className={cn(
        'block size-3 rounded-full border bg-white',
        status === 'completed' ? 'border-zinc-300' : 'border-zinc-400'
      )}
      aria-hidden
    />
  )
}

function AutomationActions({
  automation,
  onEdit,
  onRunNow,
  onPause,
  onResume,
  onDelete,
  busyAction,
}: Omit<AutomationRosterRowProps, 'selectedId' | 'onSelect'>) {
  const [open, setOpen] = useState(false)
  const isBusy = busyAction?.startsWith(`${automation.id}:`) ?? false
  if (!onEdit && !onRunNow && !onPause && !onResume && !onDelete) return null

  const runAction = (action: ((item: Automation) => void) | undefined) => {
    setOpen(false)
    action?.(automation)
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          className="absolute right-2.5 top-3 size-7 rounded-lg text-zinc-400 opacity-0 hover:bg-white hover:text-zinc-900 group-hover:opacity-100 data-[state=open]:bg-white data-[state=open]:opacity-100"
          aria-label={`Actions for ${automation.name}`}
        >
          <HugeiconsIcon icon={MoreHorizontalIcon} size={15} strokeWidth={1.7} />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" sideOffset={4} className="w-44 rounded-xl p-1.5">
        {onRunNow && automation.status !== 'completed' ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => runAction(onRunNow)}
            disabled={isBusy}
            className="w-full justify-start rounded-lg text-[12px]"
            aria-label={`Run ${automation.name} now`}
          >
            <HugeiconsIcon icon={PlayIcon} size={13} strokeWidth={1.8} />
            Run now
          </Button>
        ) : null}
        {automation.status === 'paused' && onResume ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => runAction(onResume)}
            disabled={isBusy}
            className="w-full justify-start rounded-lg text-[12px]"
          >
            <HugeiconsIcon icon={PlayIcon} size={13} strokeWidth={1.8} />
            Resume
          </Button>
        ) : automation.status === 'active' && onPause ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => runAction(onPause)}
            disabled={isBusy}
            className="w-full justify-start rounded-lg text-[12px]"
          >
            <HugeiconsIcon icon={PauseIcon} size={13} strokeWidth={1.8} />
            Pause
          </Button>
        ) : null}
        {onEdit ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => runAction(onEdit)}
            className="w-full justify-start rounded-lg text-[12px]"
            aria-label={`Edit ${automation.name}`}
          >
            <HugeiconsIcon icon={Edit02Icon} size={13} strokeWidth={1.8} />
            Edit
          </Button>
        ) : null}
        {onDelete ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => runAction(onDelete)}
            disabled={isBusy}
            className="w-full justify-start rounded-lg text-[12px] text-red-600 hover:bg-red-50 hover:text-red-700"
            aria-label={`Delete ${automation.name}`}
          >
            <HugeiconsIcon icon={Delete02Icon} size={13} strokeWidth={1.8} />
            Delete
          </Button>
        ) : null}
      </PopoverContent>
    </Popover>
  )
}

function AutomationRosterRow({
  automation,
  selectedId,
  onSelect,
  ...actionProps
}: AutomationRosterRowProps) {
  const profileTimezone = useProfileTimezone()
  const nextRun = relativeNextRun(automation.next_run_at)
  return (
    <div
      className={cn(
        'group relative rounded-xl transition-colors hover:bg-zinc-50',
        selectedId === automation.id && 'bg-zinc-100 hover:bg-zinc-100',
        automation.status === 'completed' && 'opacity-55'
      )}
      data-testid={`automation-card-${automation.id}`}
    >
      <button
        type="button"
        onClick={() => onSelect(automation)}
        className="flex min-h-[68px] w-full items-start gap-3 rounded-xl px-3 py-3 pr-11 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-1"
      >
        <span className="flex h-5 shrink-0 items-center">
          <TaskMarker status={automation.status} />
        </span>
        <span className="min-w-0">
          <span className="block truncate text-[13px] font-medium leading-5 text-zinc-900">
            {automation.name}
          </span>
          <span className="mt-0.5 block truncate text-[12px] leading-4 text-zinc-400">
            {automationScheduleLabel(automation, profileTimezone)}
            {nextRun && automation.status === 'active' ? ` · Next run ${nextRun}` : ''}
          </span>
        </span>
      </button>
      <AutomationActions automation={automation} {...actionProps} />
    </div>
  )
}

export function AutomationRoster({
  automations,
  loading = false,
  selectedId,
  compact = false,
  headerAction,
  onSelect,
  onEdit,
  onRunNow,
  onPause,
  onResume,
  onDelete,
  busyAction,
}: AutomationRosterProps) {
  const [filter, setFilter] = useState<RosterFilter>('all')
  const [search, setSearch] = useState('')
  const visibleAutomations = useMemo(() => {
    const query = search.trim().toLocaleLowerCase()
    return automations.filter((automation) => {
      if (filter !== 'all' && automation.status !== filter) return false
      return (
        !query || `${automation.name} ${automation.instruction}`.toLocaleLowerCase().includes(query)
      )
    })
  }, [automations, filter, search])

  return (
    <div className="min-w-0">
      <div className={cn('flex items-center justify-between gap-3', compact && 'pr-1')}>
        <Tabs value={filter} onValueChange={(value) => setFilter(value as RosterFilter)}>
          <TabsList className="h-auto gap-0.5 bg-transparent p-0">
            {(['all', 'active', 'paused'] as const).map((value) => (
              <TabsTrigger
                key={value}
                value={value}
                className="h-7 rounded-lg px-2.5 text-[13px] font-normal capitalize text-zinc-500 shadow-none data-[state=active]:bg-zinc-100 data-[state=active]:text-zinc-950 data-[state=active]:shadow-none"
              >
                {value}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
        {headerAction}
      </div>

      <label className={cn('relative mt-5 block', compact && 'mt-7')}>
        <HugeiconsIcon
          icon={Search01Icon}
          size={16}
          strokeWidth={1.6}
          className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-zinc-500"
          aria-hidden
        />
        <span className="sr-only">Search scheduled tasks</span>
        <input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search scheduled tasks"
          className="h-9 w-full rounded-full border border-zinc-200 bg-white pl-10 pr-4 text-[13px] text-zinc-900 outline-none transition-colors placeholder:text-zinc-400 focus:border-zinc-400"
        />
      </label>

      <div className="mt-7 space-y-1" aria-live="polite">
        {loading ? (
          [0, 1, 2].map((item) => (
            <div key={item} className="h-[68px] animate-pulse rounded-xl bg-zinc-50" />
          ))
        ) : visibleAutomations.length ? (
          visibleAutomations.map((automation) => (
            <AutomationRosterRow
              key={automation.id}
              automation={automation}
              selectedId={selectedId}
              onSelect={onSelect}
              onEdit={onEdit}
              onRunNow={onRunNow}
              onPause={onPause}
              onResume={onResume}
              onDelete={onDelete}
              busyAction={busyAction}
            />
          ))
        ) : (
          <div className="px-3 py-10 text-center text-[12px] text-zinc-400">
            No scheduled tasks match this view.
          </div>
        )}
      </div>
    </div>
  )
}
