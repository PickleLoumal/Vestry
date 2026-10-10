import { Button } from '@/components/ui/Button'
import { VestryFilterPill } from '@/components/ui/VestryFilterPill'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { EmptyFilterIllustration } from '@/components/ui/empty-filter-illustration'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import {
  Delete02Icon,
  Edit02Icon,
  MoreHorizontalIcon,
  PauseIcon,
  PlayIcon,
  PlusSignIcon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactNode, useMemo, useState } from 'react'
import type { Automation, AutomationStatus } from './types'

type RosterFilter = 'all' | 'active' | 'paused'

type AutomationRosterProps = {
  automations: Automation[]
  unreadCounts?: Record<string, number>
  loading?: boolean
  selectedId?: string
  compact?: boolean
  headerAction?: ReactNode
  onCreateAutomation?: () => void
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
  'automations' | 'unreadCounts' | 'loading' | 'compact' | 'headerAction' | 'onCreateAutomation'
> & {
  automation: Automation
  unreadCount?: number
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
      <span className="flex size-3 items-center justify-center rounded-full border border-border-strong text-subtle">
        <HugeiconsIcon icon={PauseIcon} size={6} strokeWidth={2.2} aria-hidden />
      </span>
    )
  }
  return (
    <span
      className={cn(
        'block size-3 rounded-full border bg-background',
        status === 'completed' ? 'border-border-strong' : 'border-subtle'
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
          className="absolute right-2.5 top-3 size-7 rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] text-subtle opacity-0 hover:bg-background hover:text-foreground group-hover:opacity-100 data-[state=open]:bg-background data-[state=open]:opacity-100"
          aria-label={`Actions for ${automation.name}`}
        >
          <HugeiconsIcon icon={MoreHorizontalIcon} size={15} strokeWidth={1.7} />
        </Button>
      </PopoverTrigger>
      <VestrySelectionMenuContent align="end" sideOffset={4} className="w-44 pt-1 pb-1">
        {onRunNow && automation.status !== 'completed' ? (
          <VestrySelectionMenuOption
            label="Run now"
            selected={false}
            showCheck={false}
            onSelect={() => runAction(onRunNow)}
            disabled={isBusy}
            aria-label={`Run ${automation.name} now`}
            icon={<HugeiconsIcon icon={PlayIcon} size={13} strokeWidth={1.8} />}
          />
        ) : null}
        {automation.status === 'paused' && onResume ? (
          <VestrySelectionMenuOption
            label="Resume"
            selected={false}
            showCheck={false}
            onSelect={() => runAction(onResume)}
            disabled={isBusy}
            icon={<HugeiconsIcon icon={PlayIcon} size={13} strokeWidth={1.8} />}
          />
        ) : automation.status === 'active' && onPause ? (
          <VestrySelectionMenuOption
            label="Pause"
            selected={false}
            showCheck={false}
            onSelect={() => runAction(onPause)}
            disabled={isBusy}
            icon={<HugeiconsIcon icon={PauseIcon} size={13} strokeWidth={1.8} />}
          />
        ) : null}
        {onEdit ? (
          <VestrySelectionMenuOption
            label="Edit"
            selected={false}
            showCheck={false}
            onSelect={() => runAction(onEdit)}
            aria-label={`Edit ${automation.name}`}
            icon={<HugeiconsIcon icon={Edit02Icon} size={13} strokeWidth={1.8} />}
          />
        ) : null}
        {onDelete ? (
          <VestrySelectionMenuOption
            label="Delete"
            selected={false}
            showCheck={false}
            onSelect={() => runAction(onDelete)}
            disabled={isBusy}
            className="text-red-ink hover:bg-red-soft hover:text-red-ink"
            aria-label={`Delete ${automation.name}`}
            icon={<HugeiconsIcon icon={Delete02Icon} size={13} strokeWidth={1.8} />}
          />
        ) : null}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

function AutomationRosterRow({
  automation,
  selectedId,
  onSelect,
  unreadCount = 0,
  ...actionProps
}: AutomationRosterRowProps) {
  const nextRun = relativeNextRun(automation.next_run_at)
  return (
    <div
      className={cn(
        'group relative rounded-xl transition-colors hover:bg-surface-soft',
        selectedId === automation.id && 'bg-muted hover:bg-muted',
        automation.status === 'completed' && 'opacity-55'
      )}
      data-testid={`automation-card-${automation.id}`}
    >
      <button
        type="button"
        onClick={() => onSelect(automation)}
        className="flex min-h-[68px] w-full items-start gap-3 rounded-xl px-3 py-3 pr-11 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle focus-visible:ring-offset-1"
      >
        <span className="flex h-5 shrink-0 items-center">
          <TaskMarker status={automation.status} />
        </span>
        <span className="min-w-0">
          <span className="flex items-center gap-2 text-[13px] font-medium leading-5 text-foreground">
            <span className="truncate">{automation.name}</span>
            {unreadCount > 0 ? (
              <span
                aria-label={`${unreadCount} unread ${unreadCount === 1 ? 'run' : 'runs'}`}
                className="shrink-0 rounded-full bg-blue-soft px-1.5 text-[11px] font-medium text-blue-ink"
              >
                {unreadCount} unread
              </span>
            ) : null}
          </span>
          <span className="mt-0.5 block truncate text-[12px] leading-4 text-subtle">
            {automation.trigger_summary}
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
  unreadCounts,
  loading = false,
  selectedId,
  compact = false,
  headerAction,
  onCreateAutomation,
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
  const filterOptions = useMemo(
    () => [
      { value: 'all' as const, label: 'All', count: automations.length },
      {
        value: 'active' as const,
        label: 'Active',
        count: automations.filter((automation) => automation.status === 'active').length,
      },
      {
        value: 'paused' as const,
        label: 'Paused',
        count: automations.filter((automation) => automation.status === 'paused').length,
      },
    ],
    [automations]
  )
  const visibleAutomations = useMemo(() => {
    const query = search.trim().toLocaleLowerCase()
    return automations.filter((automation) => {
      if (filter !== 'all' && automation.status !== filter) return false
      return (
        !query || `${automation.name} ${automation.instruction}`.toLocaleLowerCase().includes(query)
      )
    })
  }, [automations, filter, search])
  const hasActiveFilter = filter !== 'all' || search.trim().length > 0

  return (
    <div className="min-w-0">
      <div className={cn('flex items-center justify-between gap-3', compact && 'pr-1')}>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Filter scheduled tasks">
          {filterOptions.map((option) => (
            <VestryFilterPill
              key={option.value}
              label={option.label}
              count={option.count}
              selected={filter === option.value}
              onClick={() => setFilter(option.value)}
            />
          ))}
        </div>
        {headerAction}
      </div>

      <VestrySearchInput
        label="Search scheduled tasks"
        value={search}
        onChange={(event) => setSearch(event.target.value)}
        placeholder="Search scheduled tasks"
        containerClassName={cn('mt-5', compact && 'mt-7')}
      />

      <div className="mt-7 space-y-1" aria-live="polite">
        {loading ? (
          [0, 1, 2].map((item) => (
            <div key={item} className="h-[68px] animate-pulse rounded-xl bg-surface-soft" />
          ))
        ) : visibleAutomations.length ? (
          visibleAutomations.map((automation) => (
            <AutomationRosterRow
              key={automation.id}
              automation={automation}
              unreadCount={unreadCounts?.[automation.id]}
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
          <div
            className="flex min-h-44 flex-col items-center justify-center gap-4 px-3 text-center"
            role="status"
          >
            {hasActiveFilter ? (
              <EmptyFilterIllustration />
            ) : (
              <HugeiconsIcon
                icon={WorkflowCircle06Icon}
                size={20}
                strokeWidth={1.6}
                className="text-muted-foreground"
                aria-hidden
              />
            )}
            <p className="text-[13px] font-normal tracking-[-0.01em] text-muted-foreground">
              {hasActiveFilter
                ? 'No scheduled tasks matching the filters'
                : 'No scheduled tasks yet'}
            </p>
            {!hasActiveFilter && onCreateAutomation ? (
              <button
                type="button"
                onClick={onCreateAutomation}
                className="inline-flex h-7 items-center gap-1.5 rounded-[8px] border border-border bg-background px-2.5 text-[12px] font-medium tracking-[-0.01em] text-strong transition-colors hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={14}
                  strokeWidth={1.8}
                  className="shrink-0 text-muted-foreground"
                  aria-hidden
                />
                Create automation
              </button>
            ) : null}
          </div>
        )}
      </div>
    </div>
  )
}
