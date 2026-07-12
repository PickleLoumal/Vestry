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
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  automationPrimarySchedule,
  automationScheduleLabel,
} from '@/features/automations/AutomationCard'
import {
  AutomationCreateMenu,
  automationCreateAiPrefill,
} from '@/features/automations/AutomationCreateMenu'
import { AutomationFormDialog } from '@/features/automations/AutomationFormDialog'
import { AutomationRoster } from '@/features/automations/AutomationRoster'
import { compileAutomationTrigger } from '@/features/automations/api'
import {
  useAutomation,
  useAutomationMemory,
  useAutomationRuns,
  useAutomations,
  useCreateAutomation,
  useMarkAutomationRunReviewed,
  usePauseAutomation,
  useResetAutomationMemory,
  useResumeAutomation,
  useRunAutomationNow,
  useUpdateAutomation,
} from '@/features/automations/hooks'
import type { AutomationRun, AutomationUpsertInput } from '@/features/automations/types'
import { CHAT_MODEL_PROVIDERS } from '@/pages/ChatPage/chatModelSelection'
import {
  Cancel01Icon,
  InformationCircleIcon,
  MoreHorizontalIcon,
  PauseIcon,
  PlayIcon,
  RefreshIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import { Link, useNavigate, useParams } from 'react-router-dom'
import remarkGfm from 'remark-gfm'
import { toast } from 'sonner'

function formatDate(value: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat('en-HK', {
        month: 'short',
        day: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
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

function selectedProvider(providerId: string | null, model: string | null) {
  return (
    CHAT_MODEL_PROVIDERS.find(
      (provider) => provider.provider === providerId || provider.fastModel === model
    ) ?? CHAT_MODEL_PROVIDERS[0]
  )
}

function cronParts(expression: string) {
  const parts = expression.trim().split(/\s+/)
  return parts.length === 5 ? parts : ['0', '9', '*', '*', '1-5']
}

export function AutomationDetailPage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const automation = useAutomation(id)
  const automations = useAutomations()
  const memory = useAutomationMemory(id)
  const runs = useAutomationRuns(id)
  const resetMemory = useResetAutomationMemory()
  const updateAutomation = useUpdateAutomation()
  const createAutomation = useCreateAutomation()
  const runNow = useRunAutomationNow()
  const pause = usePauseAutomation()
  const resume = useResumeAutomation()
  const markReviewed = useMarkAutomationRunReviewed()
  const [resetOpen, setResetOpen] = useState(false)
  const [editOpen, setEditOpen] = useState(false)
  const [createOpen, setCreateOpen] = useState(false)
  const [instructionDraft, setInstructionDraft] = useState('')
  const [triggerDraft, setTriggerDraft] = useState('')
  const [triggerPreview, setTriggerPreview] = useState('')

  useEffect(() => {
    setInstructionDraft(automation.data?.instruction ?? '')
  }, [automation.data?.instruction])

  useEffect(() => {
    if (!automation.data) return
    let cancelled = false
    void compileAutomationTrigger({ triggers: automation.data.triggers }).then((result) => {
      if (!cancelled) setTriggerPreview(result.preview)
    })
    return () => {
      cancelled = true
    }
  }, [automation.data])

  if (automation.isLoading) {
    return <div className="flex-1 bg-white p-10 text-sm text-zinc-500">Loading automation…</div>
  }
  if (!automation.data) {
    return (
      <div className="flex-1 bg-white p-10">
        <p className="text-sm text-red-600">Automation could not be loaded.</p>
        <Button asChild variant="outline" className="mt-4">
          <Link to="/automations">Back to automations</Link>
        </Button>
      </div>
    )
  }

  const item = automation.data
  const performStatusAction = async (action: 'run' | 'pause' | 'resume') => {
    const actionMeta = {
      run: { mutate: runNow.mutateAsync, success: 'Run queued' },
      pause: { mutate: pause.mutateAsync, success: 'Automation paused' },
      resume: { mutate: resume.mutateAsync, success: 'Automation resumed' },
    }[action]
    try {
      await actionMeta.mutate(item.id)
      toast.success(actionMeta.success)
    } catch (error) {
      toast.error(`Could not ${action} automation`, {
        description: error instanceof Error ? error.message : 'Try again.',
      })
    }
  }

  const saveAutomation = async (input: AutomationUpsertInput) => {
    try {
      await updateAutomation.mutateAsync({ id: item.id, input })
      toast.success('Automation updated')
      setEditOpen(false)
    } catch (error) {
      toast.error('Could not update automation', {
        description: error instanceof Error ? error.message : 'Try again.',
      })
    }
  }

  const createNewAutomation = async (input: AutomationUpsertInput) => {
    try {
      const created = await createAutomation.mutateAsync(input)
      toast.success('Automation created')
      setCreateOpen(false)
      navigate(`/automations/${encodeURIComponent(created.id)}`)
    } catch (error) {
      toast.error('Could not create automation', {
        description: error instanceof Error ? error.message : 'Try again.',
      })
    }
  }

  const updateInline = async (patch: Partial<AutomationUpsertInput>) => {
    const input: AutomationUpsertInput = {
      name: patch.name ?? item.name,
      instruction: (patch.instruction ?? instructionDraft.trim()) || item.instruction,
      triggers: patch.triggers ?? item.triggers,
      execution_config: patch.execution_config ?? item.execution_config,
      grants: patch.grants ?? item.grants,
    }
    try {
      await updateAutomation.mutateAsync({ id: item.id, input })
    } catch (error) {
      toast.error('Could not save changes', {
        description: error instanceof Error ? error.message : 'Try again.',
      })
    }
  }

  const provider = selectedProvider(item.execution_config.provider, item.execution_config.model)
  const configuredMode = item.execution_config.options.mode
  const reasoningMode = configuredMode === provider.fastId ? 'fast' : 'thinking'
  const primarySchedule = automationPrimarySchedule(item)
  const scheduleFields =
    primarySchedule?.kind === 'cron' ? cronParts(primarySchedule.expression) : null

  const compileInlineTrigger = async () => {
    if (!triggerDraft.trim()) return
    try {
      const result = await compileAutomationTrigger({
        description: triggerDraft.trim(),
        timezone: primarySchedule?.timezone ?? 'Asia/Hong_Kong',
      })
      setTriggerPreview(result.preview)
      await updateInline({ triggers: result.triggers })
      setTriggerDraft('')
    } catch (error) {
      toast.error('Could not update trigger', {
        description: error instanceof Error ? error.message : 'Try a more specific description.',
      })
    }
  }

  const openPreviousRun = async (run: AutomationRun) => {
    const attempt = run.attempts.at(-1)
    if (!attempt?.session_id) return
    if (!run.reviewed_at && run.status !== 'needs_approval') {
      try {
        await markReviewed.mutateAsync(run.id)
      } catch (error) {
        toast.error('Could not mark this run as read', {
          description: error instanceof Error ? error.message : 'The Chat will still open.',
        })
      }
    }
    navigate(`/chat?session=${encodeURIComponent(attempt.session_id)}`)
  }

  return (
    <div className="flex min-h-0 flex-1 overflow-hidden bg-white text-zinc-950 antialiased">
      <aside className="hidden w-[390px] shrink-0 overflow-y-auto border-r border-zinc-200 px-4 pb-10 pt-4 lg:block xl:w-[420px]">
        <AutomationRoster
          compact
          automations={automations.data ?? [item]}
          loading={automations.isLoading}
          selectedId={item.id}
          onSelect={(selected) => navigate(`/automations/${encodeURIComponent(selected.id)}`)}
          headerAction={
            <AutomationCreateMenu
              onCreateWithAI={() =>
                navigate(`/chat?new=1&prefill=${encodeURIComponent(automationCreateAiPrefill())}`)
              }
              onManualSetup={() => setCreateOpen(true)}
            />
          }
        />
      </aside>

      <main className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-[1220px] px-6 pb-16 pt-5 md:px-10 lg:px-7 xl:px-10">
          <div className="flex items-center justify-between gap-4">
            <span className="text-[12px] font-medium capitalize text-blue-600">{item.status}</span>
            <div className="flex items-center gap-1">
              <Popover>
                <PopoverTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    className="size-8 rounded-lg text-zinc-500"
                    aria-label={`Actions for ${item.name}`}
                  >
                    <HugeiconsIcon icon={MoreHorizontalIcon} size={16} strokeWidth={1.7} />
                  </Button>
                </PopoverTrigger>
                <PopoverContent align="end" className="w-44 rounded-xl p-1.5">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => void performStatusAction('run')}
                    className="w-full justify-start rounded-lg text-[12px]"
                  >
                    <HugeiconsIcon icon={PlayIcon} size={13} strokeWidth={1.8} /> Run now
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      void performStatusAction(item.status === 'paused' ? 'resume' : 'pause')
                    }
                    className="w-full justify-start rounded-lg text-[12px]"
                  >
                    <HugeiconsIcon
                      icon={item.status === 'paused' ? PlayIcon : PauseIcon}
                      size={13}
                      strokeWidth={1.8}
                    />
                    {item.status === 'paused' ? 'Resume' : 'Pause'}
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setEditOpen(true)}
                    className="w-full justify-start rounded-lg text-[12px]"
                  >
                    Edit details
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setResetOpen(true)}
                    className="w-full justify-start rounded-lg text-[12px]"
                  >
                    <HugeiconsIcon icon={RefreshIcon} size={13} strokeWidth={1.8} /> Reset memory
                  </Button>
                </PopoverContent>
              </Popover>
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                onClick={() =>
                  void performStatusAction(item.status === 'paused' ? 'resume' : 'pause')
                }
                className="size-8 rounded-lg text-zinc-500"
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
                className="size-8 rounded-lg text-zinc-500"
                aria-label="Close automation details"
              >
                <HugeiconsIcon icon={Cancel01Icon} size={15} strokeWidth={1.7} />
              </Button>
            </div>
          </div>

          <h1 className="mt-2 text-[17px] font-medium tracking-[-0.02em] text-zinc-950">
            {item.name}
          </h1>

          <section className="mt-6" aria-labelledby="runner-instruction-heading">
            <h2
              id="runner-instruction-heading"
              className="mb-2 px-1 text-[13px] font-normal text-zinc-400"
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
              className="min-h-[140px] w-full resize-y rounded-2xl border border-zinc-200 bg-transparent px-5 py-5 text-[13px] leading-6 text-zinc-800 outline-none transition-colors placeholder:text-zinc-400 hover:border-zinc-300 focus:border-zinc-400"
            />
          </section>

          <section className="mt-7" aria-labelledby="automation-memory-heading">
            <div className="mb-2 flex items-center justify-between gap-4 px-1">
              <div>
                <h2
                  id="automation-memory-heading"
                  className="text-[13px] font-normal text-zinc-400"
                >
                  Automation memory
                </h2>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setResetOpen(true)}
                disabled={resetMemory.isPending}
                className="h-7 rounded-lg px-2 text-[11px] font-normal text-zinc-400 hover:text-zinc-900"
              >
                <HugeiconsIcon icon={RefreshIcon} size={12} strokeWidth={1.7} />
                Reset
              </Button>
            </div>
            <div className="min-h-[120px] rounded-2xl border border-zinc-200 px-5 py-4">
              {memory.isLoading ? (
                <p className="text-[12px] text-zinc-400">Loading memory…</p>
              ) : memory.data?.content ? (
                <div className="max-w-none text-[12px] leading-5 text-zinc-700">
                  <ReactMarkdown
                    remarkPlugins={[remarkGfm]}
                    components={{
                      h1: ({ children }) => (
                        <h3 className="text-[13px] font-medium text-zinc-900">{children}</h3>
                      ),
                      h2: ({ children }) => (
                        <p className="mt-3 text-[11px] text-zinc-400">{children}</p>
                      ),
                      ul: ({ children }) => (
                        <ul className="mt-3 list-disc space-y-1.5 pl-5 marker:text-zinc-400">
                          {children}
                        </ul>
                      ),
                      li: ({ children }) => <li className="pl-0.5">{children}</li>,
                      hr: () => <hr className="my-4 border-zinc-100" />,
                    }}
                  >
                    {memory.data.content}
                  </ReactMarkdown>
                </div>
              ) : (
                <p className="text-[12px] text-zinc-400">No memory has been recorded yet.</p>
              )}
            </div>
          </section>

          <section className="mt-7" aria-labelledby="details-heading">
            <div className="mb-2 flex items-center justify-between px-1">
              <h2 id="details-heading" className="text-[13px] font-normal text-zinc-400">
                Details
              </h2>
              <HugeiconsIcon
                icon={InformationCircleIcon}
                size={14}
                strokeWidth={1.6}
                className="text-zinc-400"
              />
            </div>
            <div className="overflow-hidden rounded-2xl border border-zinc-200">
              <label className="flex h-[46px] items-center justify-between gap-6 border-b border-zinc-100 px-4 text-[12px] hover:bg-zinc-50">
                <span className="text-zinc-700">Model</span>
                <select
                  value={provider.provider}
                  onChange={(event) => {
                    const nextProvider = CHAT_MODEL_PROVIDERS.find(
                      (candidate) => candidate.provider === event.target.value
                    )
                    if (!nextProvider) return
                    const nextMode =
                      reasoningMode === 'thinking' ? nextProvider.thinkingId : nextProvider.fastId
                    void updateInline({
                      execution_config: {
                        ...item.execution_config,
                        provider: nextProvider.provider,
                        model:
                          reasoningMode === 'thinking'
                            ? nextProvider.thinkingModel
                            : nextProvider.fastModel,
                        options: { ...item.execution_config.options, mode: nextMode },
                      },
                    })
                  }}
                  className="cursor-pointer bg-transparent text-right text-zinc-900 outline-none"
                  aria-label="Model"
                >
                  {CHAT_MODEL_PROVIDERS.map((option) => (
                    <option key={option.provider} value={option.provider}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex h-[46px] items-center justify-between gap-6 px-4 text-[12px] hover:bg-zinc-50">
                <span className="text-zinc-700">Reasoning</span>
                <select
                  value={reasoningMode}
                  onChange={(event) => {
                    const thinking = event.target.value === 'thinking'
                    void updateInline({
                      execution_config: {
                        ...item.execution_config,
                        provider: provider.provider,
                        model: thinking ? provider.thinkingModel : provider.fastModel,
                        options: {
                          ...item.execution_config.options,
                          mode: thinking ? provider.thinkingId : provider.fastId,
                        },
                      },
                    })
                  }}
                  className="cursor-pointer bg-transparent text-right text-zinc-900 outline-none"
                  aria-label="Reasoning"
                >
                  <option value="fast">Fast</option>
                  <option value="thinking">Thinking</option>
                </select>
              </label>
            </div>
          </section>

          <section className="mt-7" aria-labelledby="frequency-heading">
            <h2 id="frequency-heading" className="mb-2 px-1 text-[13px] font-normal text-zinc-400">
              Triggers
            </h2>
            <div className="overflow-hidden rounded-2xl border border-zinc-200">
              <div className="border-b border-zinc-100 px-4 py-3 text-[12px]">
                <div className="flex items-center justify-between gap-4">
                  <span className="text-zinc-700">Condition</span>
                  <span className="max-w-[70%] text-right text-zinc-500">
                    {triggerPreview || 'Validating trigger…'}
                  </span>
                </div>
                <div className="mt-2 flex gap-2">
                  <input
                    value={triggerDraft}
                    onChange={(event) => setTriggerDraft(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') void compileInlineTrigger()
                    }}
                    placeholder="Describe a new trigger in natural language"
                    className="min-w-0 flex-1 rounded-lg border border-zinc-200 px-3 py-2 outline-none focus:border-zinc-400"
                    aria-label="Trigger description"
                  />
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => void compileInlineTrigger()}
                    disabled={!triggerDraft.trim()}
                    className="shadow-none"
                  >
                    Apply
                  </Button>
                </div>
              </div>
              {primarySchedule ? (
                <label className="flex h-[46px] w-full items-center justify-between px-4 text-[12px] hover:bg-zinc-50">
                  <span className="text-zinc-700">Repeat</span>
                  <select
                    value={primarySchedule?.kind === 'cron' ? primarySchedule.expression : 'once'}
                    onChange={(event) => {
                      if (event.target.value === 'once') return
                      void updateInline({
                        triggers: {
                          version: 1,
                          root: {
                            kind: 'schedule',
                            schedule: {
                              kind: 'cron',
                              expression: event.target.value,
                              timezone: primarySchedule?.timezone ?? 'Asia/Hong_Kong',
                            },
                          },
                        },
                      })
                    }}
                    className="max-w-[70%] cursor-pointer bg-transparent text-right text-zinc-900 outline-none"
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
                      <option value={primarySchedule.expression}>
                        {automationScheduleLabel(item)}
                      </option>
                    ) : null}
                    {primarySchedule?.kind === 'once' ? (
                      <option value="once">One time</option>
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
              {scheduleFields ? (
                <label className="flex h-[46px] items-center justify-between border-t border-zinc-100 px-4 text-[12px] hover:bg-zinc-50">
                  <span className="text-zinc-700">At</span>
                  <input
                    type="time"
                    defaultValue={`${scheduleFields[1].padStart(2, '0')}:${scheduleFields[0].padStart(2, '0')}`}
                    onBlur={(event) => {
                      const [hour, minute] = event.target.value.split(':')
                      if (!hour || !minute) return
                      void updateInline({
                        triggers: {
                          version: 1,
                          root: {
                            kind: 'schedule',
                            schedule: {
                              kind: 'cron',
                              expression: [minute, hour, ...scheduleFields.slice(2)].join(' '),
                              timezone: primarySchedule?.timezone ?? 'Asia/Hong_Kong',
                            },
                          },
                        },
                      })
                    }}
                    className="bg-transparent text-zinc-900 outline-none"
                    aria-label="Schedule time"
                  />
                </label>
              ) : null}
              <div className="flex h-[46px] items-center justify-between border-t border-zinc-100 px-4 text-[12px]">
                <span className="text-zinc-700">Next run</span>
                <span className="text-zinc-900">{formatDate(item.next_run_at)}</span>
              </div>
            </div>
          </section>

          <section className="mt-10" aria-labelledby="runs-heading">
            <div className="flex items-center justify-between px-1">
              <h2 id="runs-heading" className="text-[13px] font-normal text-zinc-400">
                Previous runs
              </h2>
              <HugeiconsIcon
                icon={MoreHorizontalIcon}
                size={15}
                strokeWidth={1.7}
                className="text-zinc-500"
              />
            </div>
            <div className="mt-3">
              {runs.isLoading ? (
                <p className="px-2 py-4 text-[12px] text-zinc-400">Loading runs…</p>
              ) : runs.data?.length ? (
                runs.data.map((run) => {
                  return (
                    <button
                      key={run.id}
                      type="button"
                      onClick={() => void openPreviousRun(run)}
                      disabled={!run.attempts.at(-1)?.session_id}
                      className="group flex h-9 w-full items-center gap-3 rounded-lg px-2 text-left text-[12px] text-zinc-500 hover:bg-zinc-50 hover:text-zinc-900 disabled:cursor-default disabled:opacity-60"
                    >
                      <span
                        className={
                          run.reviewed_at
                            ? 'size-2 shrink-0 rounded-full bg-zinc-300'
                            : 'size-2 shrink-0 rounded-full bg-orange-500'
                        }
                        aria-label={run.reviewed_at ? 'Read run' : 'Unread run'}
                      />
                      <span className="truncate text-zinc-600 group-hover:text-zinc-900">
                        {item.name}
                      </span>
                      <span className="truncate text-zinc-300">Vestry</span>
                      <span className="ml-auto shrink-0 text-zinc-300">
                        {shortAge(run.updated_at)}
                      </span>
                    </button>
                  )
                })
              ) : (
                <p className="px-2 py-4 text-[12px] text-zinc-400">No runs yet.</p>
              )}
            </div>
          </section>
        </div>
      </main>

      <AutomationFormDialog
        open={editOpen}
        automation={item}
        saving={updateAutomation.isPending}
        onOpenChange={setEditOpen}
        onSubmit={saveAutomation}
      />

      <AutomationFormDialog
        open={createOpen}
        automation={null}
        saving={createAutomation.isPending}
        onOpenChange={setCreateOpen}
        onSubmit={createNewAutomation}
      />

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
                    toast.success('Automation memory reset')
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
