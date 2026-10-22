import { toastIcons } from '@/components/ui/toast-icons'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { UnreadIndicator } from '@/components/common/UnreadIndicator'
import { Button } from '@/components/ui/Button'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { GROUPED_FORM_SURFACE_CLASS } from '@/components/ui/grouped-form-surface'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import {
  AutomationCreateMenu,
  automationCreateAiPrefill,
} from '@/features/automations/AutomationCreateMenu'
import { AutomationRoster } from '@/features/automations/AutomationRoster'
import { AutomationModelRows } from '@/features/automations/ModelReasoningRows'
import {
  useAutomation,
  useAutomationMemory,
  useAutomationRuns,
  useAutomations,
  useMarkAutomationRunsRead,
  usePauseAutomation,
  useResetAutomationMemory,
  useResumeAutomation,
  useRunAutomationNow,
  useUnreadAutomationRunCount,
  useUpdateAutomation,
} from '@/features/automations/hooks'
import type { AutomationRun, AutomationUpsertInput } from '@/features/automations/types'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import {
  CHAT_MODEL_PROVIDERS,
  chatModelIdForEffort,
  getModelById,
  providerForChatModel,
} from '@/pages/ChatPage/chatModelSelection'
import {
  Cancel01Icon,
  CheckmarkCircle04Icon,
  InformationCircleIcon,
  MoreHorizontalIcon,
  PauseIcon,
  PlayIcon,
  RefreshIcon,
  WorkHistoryIcon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { ChevronRight } from '@/components/icons/AppIcons'
import { useEffect, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import { Link, useNavigate, useParams } from 'react-router'
import remarkGfm from 'remark-gfm'
import { toast } from 'sonner'

function formatDate(value: string | null, timezone: string) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat('en-HK', {
        month: 'short',
        day: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
        timeZone: timezone,
      }).format(date)
}

function shortAge(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  const hours = Math.max(0, Math.round((Date.now() - date.getTime()) / 3_600_000))
  if (hours < 24) return `${hours || 1}h`
  const days = Math.round(hours / 24)
  return days < 7 ? `${days}d` : `${Math.round(days / 7)}w`
}

function selectedProvider(model: string | null, mode: unknown) {
  if (typeof mode === 'string') return providerForChatModel(mode)
  if (typeof model === 'string') {
    return (
      CHAT_MODEL_PROVIDERS.find((provider) => provider.providerModel === model) ??
      CHAT_MODEL_PROVIDERS[0]
    )
  }
  return CHAT_MODEL_PROVIDERS[0]
}

function cronParts(expression: string) {
  const parts = expression.trim().split(/\s+/)
  return parts.length === 5 ? parts : ['0', '9', '*', '*', '1-5']
}

export function AutomationDetailPage() {
  const profileTimezone = useProfileTimezone()
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const automation = useAutomation(id)
  const automations = useAutomations()
  const memory = useAutomationMemory(id)
  const runs = useAutomationRuns(id)
  const unreadCounts = useUnreadAutomationRunCount()
  const resetMemory = useResetAutomationMemory()
  const updateAutomation = useUpdateAutomation()
  const runNow = useRunAutomationNow()
  const pause = usePauseAutomation()
  const resume = useResumeAutomation()
  const markRunsRead = useMarkAutomationRunsRead()
  const [resetOpen, setResetOpen] = useState(false)
  const [memoryOpen, setMemoryOpen] = useState(false)
  const [instructionDraft, setInstructionDraft] = useState('')

  useEffect(() => {
    setInstructionDraft(automation.data?.instruction ?? '')
  }, [automation.data?.instruction])

  if (automation.isLoading) {
    return (
      <div className="flex min-h-0 flex-1 flex-col bg-background font-sans text-foreground">
        <AccountsWorkspaceHeader
          breadcrumbs={[
            { label: 'Automations', to: '/automations', icon: WorkflowCircle06Icon },
            { label: 'Automation' },
          ]}
        />
        <main className="vestry-page-container flex min-h-0 flex-1 items-center justify-center p-6 text-sm text-muted-foreground">
          Loading automation…
        </main>
      </div>
    )
  }
  if (!automation.data) {
    return (
      <div className="flex min-h-0 flex-1 flex-col bg-background font-sans text-foreground">
        <AccountsWorkspaceHeader
          breadcrumbs={[
            { label: 'Automations', to: '/automations', icon: WorkflowCircle06Icon },
            { label: 'Automation' },
          ]}
        />
        <main className="vestry-page-container flex min-h-0 flex-1 flex-col items-center justify-center p-6">
          <p className="text-sm text-red-ink">Automation could not be loaded.</p>
          <Button asChild variant="outline" className="mt-4">
            <Link to="/automations">Back to automations</Link>
          </Button>
        </main>
      </div>
    )
  }

  const item = automation.data
  const triggerPreview = item.trigger_summary
  const performStatusAction = async (action: 'run' | 'pause' | 'resume') => {
    const actionMeta = {
      run: { mutate: runNow.mutateAsync, success: 'Run queued', icon: toastIcons.queue },
      pause: { mutate: pause.mutateAsync, success: 'Automation paused', icon: toastIcons.pause },
      resume: { mutate: resume.mutateAsync, success: 'Automation resumed', icon: toastIcons.resume },
    }[action]
    try {
      await actionMeta.mutate(item.id)
      toast.success(actionMeta.success, { icon: actionMeta.icon })
    } catch (error) {
      toast.error(`Could not ${action} automation`, {
        description: error instanceof Error ? error.message : 'Try again.',
      })
    }
  }

  const updateInline = async (patch: Partial<AutomationUpsertInput>) => {
    const input: AutomationUpsertInput = {
      name: patch.name ?? item.name,
      instruction: (patch.instruction ?? instructionDraft.trim()) || item.instruction,
      meta: patch.meta ?? item.meta,
      triggers: patch.triggers ?? item.triggers,
      execution_config: patch.execution_config ?? item.execution_config,
    }
    try {
      await updateAutomation.mutateAsync({ id: item.id, input })
    } catch (error) {
      toast.error('Could not save changes', {
        description: error instanceof Error ? error.message : 'Try again.',
      })
    }
  }

  const configuredMode = item.execution_config.options.mode
  const provider = selectedProvider(item.execution_config.model, configuredMode)
  const modeId =
    typeof configuredMode === 'string'
      ? getModelById(configuredMode).id
      : chatModelIdForEffort(provider, 'high')
  const primarySchedule =
    'kind' in item.triggers.root && item.triggers.root.kind === 'schedule'
      ? item.triggers.root.schedule
      : null
  const scheduleFields =
    primarySchedule?.kind === 'cron' ? cronParts(primarySchedule.expression) : null
  const scheduleTime =
    primarySchedule?.kind === 'interval'
      ? primarySchedule.local_time
      : scheduleFields
        ? `${scheduleFields[1].padStart(2, '0')}:${scheduleFields[0].padStart(2, '0')}`
        : null

  const openPreviousRun = (run: AutomationRun) => {
    const attempt = run.attempts.at(-1)
    if (!attempt?.session_id) return
    navigate(`/chat?session=${encodeURIComponent(attempt.session_id)}`)
  }

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-background font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[
          { label: 'Automations', to: '/automations', icon: WorkflowCircle06Icon },
          { label: item.name },
        ]}
      />

      <div className="flex min-h-0 flex-1 overflow-hidden">
        <aside className="hidden w-[390px] shrink-0 overflow-y-auto border-r border-border px-4 pb-10 pt-4 lg:block xl:w-[420px]">
          <AutomationRoster
            compact
            automations={automations.data ?? [item]}
            unreadCounts={unreadCounts.data?.by_automation}
            loading={automations.isLoading}
            selectedId={item.id}
            onSelect={(selected) => navigate(`/automations/${encodeURIComponent(selected.id)}`)}
            headerAction={
              <AutomationCreateMenu
                onCreateWithAI={() =>
                  navigate(`/chat?new=1&prefill=${encodeURIComponent(automationCreateAiPrefill())}`)
                }
                onManualSetup={() => navigate('/automations/new')}
              />
            }
          />
        </aside>

        <main className="min-w-0 flex-1 overflow-y-auto">
          <div className="mx-auto w-full max-w-[1220px] px-6 pb-16 pt-5 md:px-10 lg:px-7 xl:px-10">
            <div className="flex items-center justify-between gap-4">
              <span className="text-[12px] font-medium capitalize text-blue-ink">
                {item.status}
              </span>
              <div className="flex items-center gap-1">
                <Popover>
                  <PopoverTrigger asChild>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-xs"
                      className="size-8 rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] text-muted-foreground"
                      aria-label={`Actions for ${item.name}`}
                    >
                      <HugeiconsIcon icon={MoreHorizontalIcon} size={16} strokeWidth={1.7} />
                    </Button>
                  </PopoverTrigger>
                  <VestrySelectionMenuContent align="end" className="w-44 pt-1 pb-1">
                    <VestrySelectionMenuOption
                      label="Run now"
                      selected={false}
                      showCheck={false}
                      onSelect={() => void performStatusAction('run')}
                      icon={<HugeiconsIcon icon={PlayIcon} size={13} strokeWidth={1.8} />}
                    />
                    <VestrySelectionMenuOption
                      label={item.status === 'paused' ? 'Resume' : 'Pause'}
                      selected={false}
                      showCheck={false}
                      onSelect={() =>
                        void performStatusAction(item.status === 'paused' ? 'resume' : 'pause')
                      }
                      icon={
                        <HugeiconsIcon
                          icon={item.status === 'paused' ? PlayIcon : PauseIcon}
                          size={13}
                          strokeWidth={1.8}
                        />
                      }
                    />
                    <VestrySelectionMenuOption
                      label="Edit details"
                      selected={false}
                      showCheck={false}
                      onSelect={() => navigate(`/automations/${encodeURIComponent(item.id)}/edit`)}
                    />
                    <VestrySelectionMenuOption
                      label="Reset memory"
                      selected={false}
                      showCheck={false}
                      onSelect={() => setResetOpen(true)}
                      icon={<HugeiconsIcon icon={RefreshIcon} size={13} strokeWidth={1.8} />}
                    />
                  </VestrySelectionMenuContent>
                </Popover>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-xs"
                  onClick={() =>
                    void performStatusAction(item.status === 'paused' ? 'resume' : 'pause')
                  }
                  className="size-8 rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] text-muted-foreground"
                  aria-label={item.status === 'paused' ? 'Resume' : 'Pause'}
                >
                  <HugeiconsIcon
                    icon={item.status === 'paused' ? PlayIcon : PauseIcon}
                    size={15}
                    strokeWidth={1.7}
                  />
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-xs"
                  onClick={() => navigate('/automations')}
                  className="size-8 rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] text-muted-foreground"
                  aria-label="Close automation details"
                >
                  <HugeiconsIcon icon={Cancel01Icon} size={15} strokeWidth={1.7} />
                </Button>
              </div>
            </div>

            <h1 className="mt-2 text-[17px] font-medium tracking-[-0.02em] text-foreground">
              {item.name}
            </h1>

            <section className="mt-6" aria-labelledby="runner-instruction-heading">
              <h2
                id="runner-instruction-heading"
                className="mb-2 px-1 text-[13px] font-normal text-subtle"
              >
                Instruction
              </h2>
              <textarea
                aria-label="Instruction"
                value={instructionDraft}
                onChange={(event) => setInstructionDraft(event.target.value)}
                onBlur={() => {
                  const nextInstruction = instructionDraft.trim()
                  if (nextInstruction && nextInstruction !== item.instruction) {
                    void updateInline({ instruction: nextInstruction })
                  }
                }}
                className={cn(
                  GROUPED_FORM_SURFACE_CLASS,
                  'min-h-[140px] w-full resize-y overflow-auto px-5 py-5 text-[13px] leading-6 text-strong shadow-none outline-none transition-colors placeholder:text-subtle hover:border-black/[0.1] focus:border-black/[0.14]'
                )}
              />
            </section>

            <section className="mt-7" aria-labelledby="automation-memory-heading">
              <div className="mb-2 flex items-center justify-between gap-4 px-1">
                <button
                  type="button"
                  id="automation-memory-heading"
                  aria-expanded={memoryOpen}
                  aria-controls="automation-memory-panel"
                  onClick={() => setMemoryOpen((open) => !open)}
                  className="group flex min-w-0 items-center gap-1 text-[13px] font-normal text-subtle transition-colors hover:text-strong"
                >
                  <span>Automation memory</span>
                  <ChevronRight
                    size={14}
                    strokeWidth={1.6}
                    className={cn(
                      'shrink-0 opacity-60 transition-transform duration-150 group-hover:opacity-100',
                      memoryOpen && 'rotate-90'
                    )}
                    aria-hidden
                  />
                </button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setResetOpen(true)}
                  disabled={resetMemory.isPending}
                  className="h-7 rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] px-2 text-[11px] font-normal text-subtle hover:text-foreground"
                >
                  <HugeiconsIcon icon={RefreshIcon} size={12} strokeWidth={1.7} />
                  Reset
                </Button>
              </div>
              {memoryOpen ? (
                <div
                  id="automation-memory-panel"
                  className={cn(GROUPED_FORM_SURFACE_CLASS, 'min-h-[120px] px-5 py-4')}
                >
                  {memory.isLoading ? (
                    <p className="text-[12px] text-subtle">Loading memory…</p>
                  ) : memory.data?.content ? (
                    <div className="max-w-none text-[12px] leading-5 text-strong">
                      <ReactMarkdown
                        remarkPlugins={[remarkGfm]}
                        components={{
                          h1: ({ children }) => (
                            <h3 className="text-[13px] font-medium text-foreground">{children}</h3>
                          ),
                          h2: ({ children }) => (
                            <p className="mt-3 text-[11px] text-subtle">{children}</p>
                          ),
                          ul: ({ children }) => (
                            <ul className="mt-3 list-disc space-y-1.5 pl-5 marker:text-subtle">
                              {children}
                            </ul>
                          ),
                          li: ({ children }) => <li className="pl-0.5">{children}</li>,
                          hr: () => <hr className="my-4 border-border-soft" />,
                        }}
                      >
                        {memory.data.content}
                      </ReactMarkdown>
                    </div>
                  ) : (
                    <p className="text-[12px] text-subtle">No memory has been recorded yet.</p>
                  )}
                </div>
              ) : null}
            </section>

            <section className="mt-7" aria-labelledby="details-heading">
              <div className="mb-2 flex items-center justify-between px-1">
                <h2 id="details-heading" className="text-[13px] font-normal text-subtle">
                  Details
                </h2>
                <HugeiconsIcon
                  icon={InformationCircleIcon}
                  size={14}
                  strokeWidth={1.6}
                  className="text-subtle"
                />
              </div>
              <AutomationModelRows
                modeId={modeId}
                onModeChange={(nextMode) => {
                  void updateInline({
                    execution_config: {
                      ...item.execution_config,
                      provider: null,
                      model: null,
                      options: { mode: nextMode },
                    },
                  })
                }}
              />
            </section>

            <section className="mt-7" aria-labelledby="frequency-heading">
              <h2
                id="frequency-heading"
                className="mb-2 px-1 text-[13px] font-normal text-subtle"
              >
                Triggers
              </h2>
              <div className={GROUPED_FORM_SURFACE_CLASS}>
                <div className="flex h-[46px] items-center justify-between border-b border-border-soft px-4 text-[12px]">
                  <span className="text-strong">Condition</span>
                  <span className="max-w-[70%] truncate text-right text-muted-foreground">
                    {triggerPreview || 'Validating trigger…'}
                  </span>
                </div>
                {primarySchedule ? (
                  <label className="flex h-[46px] w-full items-center justify-between px-4 text-[12px] hover:bg-surface-soft">
                    <span className="text-strong">Repeat</span>
                    <select
                      value={
                        primarySchedule.kind === 'cron'
                          ? primarySchedule.expression
                          : primarySchedule.kind
                      }
                      onChange={(event) => {
                        if (event.target.value === 'once' || event.target.value === 'interval') {
                          return
                        }
                        void updateInline({
                          triggers: {
                            version: 1,
                            root: {
                              kind: 'schedule',
                              schedule: {
                                kind: 'cron',
                                expression: event.target.value,
                                timezone: profileTimezone,
                              },
                            },
                          },
                        })
                      }}
                      className="max-w-[70%] cursor-pointer bg-transparent text-right text-foreground outline-none"
                      aria-label="Repeat schedule"
                    >
                      {primarySchedule?.kind === 'cron' &&
                      ![
                        '0 8 * * *',
                        '0 9 * * *',
                        '0 20 * * *',
                        '0 8 * * 1-5',
                        '0 9 * * 1-5',
                        '0 20 * * 0',
                      ].includes(primarySchedule.expression) ? (
                        <option value={primarySchedule.expression}>{item.trigger_summary}</option>
                      ) : null}
                      {primarySchedule?.kind === 'once' ? (
                        <option value="once">One time</option>
                      ) : null}
                      {primarySchedule?.kind === 'interval' ? (
                        <option value="interval">{item.trigger_summary}</option>
                      ) : null}
                      <option value="0 8 * * *">Daily at 8:00 AM</option>
                      <option value="0 9 * * *">Daily at 9:00 AM</option>
                      <option value="0 20 * * *">Daily at 8:00 PM</option>
                      <option value="0 8 * * 1-5">Weekdays at 8:00 AM</option>
                      <option value="0 9 * * 1-5">Weekdays at 9:00 AM</option>
                      <option value="0 20 * * 0">Sundays at 8:00 PM</option>
                    </select>
                  </label>
                ) : null}
                {scheduleTime ? (
                  <label className="flex h-[46px] items-center justify-between border-t border-border-soft px-4 text-[12px] hover:bg-surface-soft">
                    <span className="text-strong">At</span>
                    <input
                      type="time"
                      defaultValue={scheduleTime}
                      onBlur={(event) => {
                        const [hour, minute] = event.target.value.split(':')
                        if (!hour || !minute) return
                        if (!primarySchedule) return
                        if (primarySchedule.kind === 'interval') {
                          void updateInline({
                            triggers: {
                              version: 1,
                              root: {
                                kind: 'schedule',
                                schedule: {
                                  ...primarySchedule,
                                  local_time: `${hour}:${minute}`,
                                  timezone: profileTimezone,
                                },
                              },
                            },
                          })
                          return
                        }
                        if (primarySchedule.kind !== 'cron' || !scheduleFields) return
                        void updateInline({
                          triggers: {
                            version: 1,
                            root: {
                              kind: 'schedule',
                              schedule: {
                                kind: 'cron',
                                expression: [minute, hour, ...scheduleFields.slice(2)].join(' '),
                                timezone: profileTimezone,
                              },
                            },
                          },
                        })
                      }}
                      className="bg-transparent text-foreground outline-none"
                      aria-label="Schedule time"
                    />
                  </label>
                ) : null}
                <div className="flex h-[46px] items-center justify-between border-t border-border-soft px-4 text-[12px]">
                  <span className="text-strong">Next run</span>
                  <span className="text-foreground">
                    {formatDate(item.next_run_at, profileTimezone)}
                  </span>
                </div>
              </div>
            </section>

            <section className="mt-10" aria-labelledby="runs-heading">
              <div className="flex items-center justify-between px-1">
                <h2 id="runs-heading" className="text-[13px] font-normal text-subtle">
                  Previous runs
                </h2>
                <button
                  type="button"
                  aria-label="Mark all runs as read"
                  title="Read all"
                  aria-busy={markRunsRead.isPending}
                  disabled={
                    markRunsRead.isPending || !runs.data?.some((run) => run.read_state?.is_unread)
                  }
                  onClick={async () => {
                    try {
                      await markRunsRead.mutateAsync(runs.data ?? [])
                    } catch (error) {
                      toast.error('Could not mark all runs as read', {
                        description: error instanceof Error ? error.message : 'Try again.',
                      })
                    }
                  }}
                  className="-my-1.5 inline-flex h-7 items-center justify-center gap-1.5 rounded-md px-1.5 text-[12px] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong disabled:pointer-events-none disabled:opacity-40"
                >
                  <HugeiconsIcon
                    icon={CheckmarkCircle04Icon}
                    size={15}
                    strokeWidth={1.7}
                    aria-hidden
                  />
                  <span>Read all</span>
                </button>
              </div>
              <div className="mt-3">
                {runs.isLoading ? (
                  <p className="px-2 py-4 text-[12px] text-subtle">Loading runs…</p>
                ) : runs.isError ? (
                  <div role="alert" className="px-2 py-4 text-[12px] text-muted-foreground">
                    <p>Could not load previous runs.</p>
                    <button
                      type="button"
                      onClick={() => void runs.refetch()}
                      className="mt-2 underline"
                    >
                      Try again
                    </button>
                  </div>
                ) : runs.data?.length ? (
                  runs.data.map((run) => {
                    return (
                      <button
                        key={run.id}
                        type="button"
                        onClick={() => void openPreviousRun(run)}
                        disabled={!run.attempts.at(-1)?.session_id}
                        className="group flex h-9 w-full items-center gap-3 rounded-lg px-2 text-left text-[12px] text-muted-foreground hover:bg-surface-soft hover:text-foreground disabled:cursor-default disabled:opacity-60"
                      >
                        <UnreadIndicator
                          isUnread={run.read_state?.is_unread ?? false}
                          label="Unread run"
                        />
                        <span className="truncate text-secondary-text group-hover:text-foreground">
                          {item.name}
                        </span>
                        <span className="truncate text-disabled">Vestry</span>
                        <span className="ml-auto shrink-0 text-disabled">
                          {shortAge(run.updated_at)}
                        </span>
                      </button>
                    )
                  })
                ) : (
                  <output className="flex min-h-40 flex-col items-center justify-center gap-4 px-4 text-center">
                    <HugeiconsIcon
                      icon={WorkHistoryIcon}
                      size={20}
                      strokeWidth={1.6}
                      className="text-muted-foreground"
                      aria-hidden
                    />
                    <div className="flex max-w-sm flex-col gap-1.5">
                      <p className="text-[13px] tracking-[-0.01em] text-muted-foreground">No runs yet</p>
                      <p className="text-[13px] tracking-[-0.01em] text-subtle">
                        Run this automation to start building its history.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => void performStatusAction('run')}
                      disabled={runNow.isPending}
                      className="inline-flex h-7 items-center gap-1.5 rounded-[8px] border border-border bg-background px-2.5 text-[12px] font-medium tracking-[-0.01em] text-strong transition-colors hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong disabled:pointer-events-none disabled:opacity-50"
                    >
                      <HugeiconsIcon
                        icon={PlayIcon}
                        size={14}
                        strokeWidth={1.8}
                        className="shrink-0 text-muted-foreground"
                        aria-hidden
                      />
                      Run now
                    </button>
                  </output>
                )}
              </div>
            </section>
          </div>
        </main>
      </div>

      <AlertDialog open={resetOpen} onOpenChange={setResetOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Reset automation memory?</AlertDialogTitle>
            <AlertDialogDescription>
              The current memory will be archived locally, then reset to its title. Run and Chat
              history will remain.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction asChild>
              <Button
                type="button"
                onClick={async () => {
                  try {
                    await resetMemory.mutateAsync(id)
                    toast.success('Automation memory reset', { icon: toastIcons.reset })
                    setResetOpen(false)
                  } catch (error) {
                    toast.error('Could not reset automation memory', {
                      description: error instanceof Error ? error.message : 'Try again.',
                    })
                  }
                }}
              >
                Reset memory
              </Button>
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
