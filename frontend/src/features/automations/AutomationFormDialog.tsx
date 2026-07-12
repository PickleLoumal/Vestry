import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'
import { CHAT_MODEL_PROVIDERS, getModelById } from '@/pages/ChatPage/chatModelSelection'
import {
  AiSecurity02Icon,
  Calendar03Icon,
  CheckmarkCircle02Icon,
  Clock03Icon,
  File02Icon,
  Globe02Icon,
  Search01Icon,
  Settings02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { automationPrimarySchedule } from './AutomationCard'
import { compileAutomationTrigger } from './api'
import {
  useAutomationSkills,
  useAutomationToolCapabilities,
  useInferAutomationGrants,
} from './hooks'
import type {
  Automation,
  AutomationGrant,
  AutomationSchedule,
  AutomationTriggers,
  AutomationUpsertInput,
} from './types'

type AutomationFormDialogProps = {
  open: boolean
  automation: Automation | null
  saving: boolean
  onOpenChange: (open: boolean) => void
  onSubmit: (input: AutomationUpsertInput) => Promise<void>
}

type FormState = {
  name: string
  instruction: string
  scheduleKind: AutomationSchedule['kind']
  onceAt: string
  cronExpression: string
  timezone: string
  triggerMode: 'schedule' | 'natural'
  triggerDescription: string
  compiledTriggers: AutomationTriggers | null
  triggerPreview: string
  modelMode: string
  webSearch: boolean
  skillIds: string[]
  toolNames: string[]
}

const MODEL_IDS = new Set(
  CHAT_MODEL_PROVIDERS.flatMap((provider) => [provider.fastId, provider.thinkingId])
)

function systemTimezone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

function datePartsInTimezone(date: Date, timezone: string) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(date)
  return Object.fromEntries(parts.map((part) => [part.type, part.value]))
}

function toLocalDateTime(iso: string | null | undefined, timezone: string) {
  const date = iso ? new Date(iso) : new Date(Date.now() + 60 * 60 * 1000)
  if (Number.isNaN(date.getTime())) return ''
  try {
    const parts = datePartsInTimezone(date, timezone)
    return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`
  } catch {
    const offset = date.getTimezoneOffset() * 60_000
    return new Date(date.getTime() - offset).toISOString().slice(0, 16)
  }
}

function zonedLocalDateTimeToIso(value: string, timezone: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value)
  if (!match) return null
  const [, year, month, day, hour, minute] = match
  const wallClockUtc = Date.UTC(
    Number(year),
    Number(month) - 1,
    Number(day),
    Number(hour),
    Number(minute)
  )
  try {
    const offsetFor = (instant: number) => {
      const parts = datePartsInTimezone(new Date(instant), timezone)
      return (
        Date.UTC(
          Number(parts.year),
          Number(parts.month) - 1,
          Number(parts.day),
          Number(parts.hour),
          Number(parts.minute),
          Number(parts.second)
        ) - instant
      )
    }
    let instant = wallClockUtc - offsetFor(wallClockUtc)
    instant = wallClockUtc - offsetFor(instant)
    const iso = new Date(instant).toISOString()
    return toLocalDateTime(iso, timezone) === value ? iso : null
  } catch {
    const fallback = new Date(value)
    return Number.isNaN(fallback.getTime()) ? null : fallback.toISOString()
  }
}

function selectedModelMode(automation: Automation | null) {
  const configured = automation?.execution_config.options.mode
  if (typeof configured === 'string' && MODEL_IDS.has(configured)) return configured
  const provider = CHAT_MODEL_PROVIDERS.find(
    (candidate) => candidate.provider === automation?.execution_config.provider
  )
  return provider?.thinkingId ?? 'reasoning'
}

function formFromAutomation(automation: Automation | null): FormState {
  const schedule = automation ? automationPrimarySchedule(automation) : null
  const timezone = schedule?.timezone ?? systemTimezone()
  return {
    name: automation?.name ?? '',
    instruction: automation?.instruction ?? '',
    scheduleKind: schedule?.kind ?? 'cron',
    onceAt: toLocalDateTime(schedule?.kind === 'once' ? schedule.run_at : null, timezone),
    cronExpression: schedule?.kind === 'cron' ? schedule.expression : '0 9 * * 1-5',
    timezone,
    triggerMode: !automation || schedule ? 'schedule' : 'natural',
    triggerDescription: '',
    compiledTriggers: automation?.triggers ?? null,
    triggerPreview: '',
    modelMode: selectedModelMode(automation),
    webSearch: automation?.execution_config.web_search ?? false,
    skillIds: automation?.execution_config.skill_ids ?? [],
    toolNames: automation?.execution_config.enabled_tool_names ?? [],
  }
}

function humanizeToolName(toolName: string) {
  return toolName.replace(/[_-]+/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function grantScopeLabel(scope: Record<string, unknown>) {
  const entries = Object.entries(scope)
  if (entries.length === 0) return 'Current user account'
  return entries
    .map(([key, value]) => {
      const label = humanizeToolName(key)
      if (Array.isArray(value)) return `${label}: ${value.join(', ')}`
      if (value && typeof value === 'object') return `${label}: ${JSON.stringify(value)}`
      return `${label}: ${String(value)}`
    })
    .join(' · ')
}

function grantApprovalKey(grant: AutomationGrant) {
  return `${grant.tool_name}:${JSON.stringify(grant.scope)}`
}

function signatureForReview(enabledToolNames: string[]) {
  return JSON.stringify([...enabledToolNames].sort())
}

function scheduleFromForm(form: FormState): AutomationSchedule | null {
  try {
    new Intl.DateTimeFormat('en', { timeZone: form.timezone.trim() }).format(new Date())
  } catch {
    return null
  }
  if (form.scheduleKind === 'once') {
    const runAt = zonedLocalDateTimeToIso(form.onceAt, form.timezone.trim())
    if (!runAt || new Date(runAt).getTime() <= Date.now()) return null
    return { kind: 'once', run_at: runAt, timezone: form.timezone.trim() }
  }
  const fields = form.cronExpression.trim().split(/\s+/)
  if (fields.length !== 5) return null
  return {
    kind: 'cron',
    expression: form.cronExpression.trim(),
    timezone: form.timezone.trim(),
  }
}

function ModelOptionLabel({ modelId }: { modelId: string }) {
  const provider = CHAT_MODEL_PROVIDERS.find(
    (candidate) => candidate.fastId === modelId || candidate.thinkingId === modelId
  )
  if (!provider) return <>{modelId}</>
  const thinking = provider.thinkingId === modelId
  return (
    <span className="flex items-center gap-2">
      <span className="flex size-4 items-center justify-center">{provider.icon(15)}</span>
      <span>{provider.label}</span>
      <span className="text-zinc-400">· {thinking ? 'Thinking' : 'Fast'}</span>
    </span>
  )
}

export function AutomationFormDialog({
  open,
  automation,
  saving,
  onOpenChange,
  onSubmit,
}: AutomationFormDialogProps) {
  const [form, setForm] = useState<FormState>(() => formFromAutomation(automation))
  const [skillSearch, setSkillSearch] = useState('')
  const [capabilitySearch, setCapabilitySearch] = useState('')
  const [reviewedSignature, setReviewedSignature] = useState<string | null>(null)
  const [grants, setGrants] = useState<AutomationGrant[]>(automation?.grants ?? [])
  const [approvedTools, setApprovedTools] = useState<Set<string>>(
    () => new Set(automation?.grants.map(grantApprovalKey) ?? [])
  )
  const skills = useAutomationSkills({ enabled: open })
  const capabilities = useAutomationToolCapabilities({ enabled: open })
  const inferGrants = useInferAutomationGrants()
  const resetGrantInference = inferGrants.reset

  const enabledToolNames = useMemo(() => [...new Set(form.toolNames)].sort(), [form.toolNames])

  const reviewSignature = useMemo(() => signatureForReview(enabledToolNames), [enabledToolNames])

  useEffect(() => {
    if (!open) return
    const nextForm = formFromAutomation(automation)
    const nextGrants = automation?.grants ?? []
    setForm(nextForm)
    setSkillSearch('')
    setCapabilitySearch('')
    setGrants(nextGrants)
    setApprovedTools(new Set(nextGrants.map(grantApprovalKey)))
    setReviewedSignature(
      automation ? signatureForReview(automation.execution_config.enabled_tool_names) : null
    )
    resetGrantInference()
  }, [automation, open, resetGrantInference])

  useEffect(() => {
    if (!open || !automation || automationPrimarySchedule(automation)) return
    let cancelled = false
    void compileAutomationTrigger({ triggers: automation.triggers }).then((result) => {
      if (!cancelled) {
        setForm((current) => ({ ...current, triggerPreview: result.preview }))
      }
    })
    return () => {
      cancelled = true
    }
  }, [automation, open])

  const filteredSkills = useMemo(() => {
    const query = skillSearch.trim().toLowerCase()
    if (!query) return skills.data ?? []
    return (skills.data ?? []).filter((skill) =>
      [skill.display_name, skill.id, skill.description].join(' ').toLowerCase().includes(query)
    )
  }, [skillSearch, skills.data])

  const suggestedToolNames = useMemo(() => {
    const selectedSkills = new Set(form.skillIds)
    return new Set(
      (skills.data ?? [])
        .filter((skill) => selectedSkills.has(skill.id))
        .flatMap((skill) => skill.allowed_tools)
    )
  }, [form.skillIds, skills.data])

  const filteredCapabilities = useMemo(() => {
    const byName = new Map(
      (capabilities.data ?? []).map((capability) => [capability.name, capability])
    )
    for (const name of form.toolNames) {
      if (byName.has(name)) continue
      byName.set(name, {
        name,
        display_name: humanizeToolName(name),
        description: 'Saved on this automation but unavailable in the current runtime.',
        group: 'Unavailable',
        is_read_only: false,
        requires_user_interaction: false,
        is_executable: false,
      })
    }
    const query = capabilitySearch.trim().toLowerCase()
    return [...byName.values()]
      .filter((capability) => {
        if (!query) return true
        return [capability.name, capability.display_name, capability.description, capability.group]
          .join(' ')
          .toLowerCase()
          .includes(query)
      })
      .sort((left, right) => {
        const suggestionDelta =
          Number(suggestedToolNames.has(right.name)) - Number(suggestedToolNames.has(left.name))
        return (
          suggestionDelta ||
          left.group.localeCompare(right.group) ||
          left.display_name.localeCompare(right.display_name)
        )
      })
  }, [capabilities.data, capabilitySearch, form.toolNames, suggestedToolNames])

  const schedule = scheduleFromForm(form)
  const accessIsCurrent = reviewedSignature === reviewSignature
  const allGrantsApproved = grants.every((grant) => approvedTools.has(grantApprovalKey(grant)))
  const canSubmit =
    Boolean(
      form.name.trim() &&
        form.instruction.trim() &&
        (form.triggerMode === 'schedule' ? form.timezone.trim() && schedule : form.compiledTriggers)
    ) &&
    accessIsCurrent &&
    allGrantsApproved &&
    !saving

  const reviewAccess = async () => {
    if (!form.instruction.trim()) {
      toast.error('Add instructions before reviewing access.')
      return
    }
    try {
      const result = await inferGrants.mutateAsync({
        instruction: form.instruction.trim(),
        enabled_tool_names: enabledToolNames,
      })
      setGrants(result.grants)
      setApprovedTools(new Set())
      setReviewedSignature(signatureForReview(enabledToolNames))
    } catch (error) {
      toast.error('Could not review access', {
        description: error instanceof Error ? error.message : 'Try again in a moment.',
      })
    }
  }

  const submit = async () => {
    if (!canSubmit || (form.triggerMode === 'schedule' && !schedule)) return
    const selection = getModelById(form.modelMode)
    await onSubmit({
      name: form.name.trim(),
      instruction: form.instruction.trim(),
      triggers:
        form.triggerMode === 'natural' && form.compiledTriggers
          ? form.compiledTriggers
          : { version: 1, root: { kind: 'schedule', schedule: schedule! } },
      execution_config: {
        provider: selection.provider,
        model: selection.providerModel,
        options: { mode: form.modelMode },
        web_search: form.webSearch,
        skill_ids: form.skillIds,
        enabled_tool_names: enabledToolNames,
      },
      grants,
    })
  }

  const compileNaturalTrigger = async () => {
    if (!form.triggerDescription.trim()) {
      toast.error('Describe when this automation should run.')
      return
    }
    try {
      const result = await compileAutomationTrigger({
        description: form.triggerDescription.trim(),
        timezone: form.timezone.trim() || systemTimezone(),
      })
      setForm((current) => ({
        ...current,
        compiledTriggers: result.triggers,
        triggerPreview: result.preview,
      }))
    } catch (error) {
      setForm((current) => ({ ...current, compiledTriggers: null, triggerPreview: '' }))
      toast.error('Could not compile trigger', {
        description: error instanceof Error ? error.message : 'Try a more specific description.',
      })
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex h-[min(900px,calc(100vh-32px))] max-w-[920px] flex-col gap-0 p-0">
        <DialogHeader className="shrink-0 border-b border-zinc-200 px-7 py-6 pr-14 text-left">
          <DialogTitle className="text-[20px] font-semibold tracking-[-0.025em] text-zinc-950">
            {automation ? 'Edit automation' : 'New automation'}
          </DialogTitle>
          <DialogDescription className="mt-1 text-[13px] text-zinc-500">
            Give Vestry standing instructions, a schedule, and only the access it needs.
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 flex-1 overflow-y-auto px-7 py-6">
          <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_320px]">
            <div className="space-y-8">
              <section aria-labelledby="automation-brief-heading">
                <div className="mb-4 flex items-center gap-2">
                  <span className="flex size-7 items-center justify-center rounded-full bg-stone-100 text-stone-600">
                    <HugeiconsIcon icon={File02Icon} size={14} strokeWidth={1.7} />
                  </span>
                  <h3
                    id="automation-brief-heading"
                    className="text-[13px] font-semibold text-zinc-900"
                  >
                    Brief
                  </h3>
                </div>
                <div className="space-y-4">
                  <label htmlFor="automation-name-input" className="block space-y-1.5">
                    <span className="text-[12px] font-medium text-zinc-600">Name</span>
                    <Input
                      id="automation-name-input"
                      value={form.name}
                      onChange={(event) =>
                        setForm((current) => ({ ...current, name: event.target.value }))
                      }
                      placeholder="Monday cash-flow brief"
                      maxLength={160}
                      className="h-10 rounded-[10px] border-zinc-200 shadow-none focus-visible:ring-1 focus-visible:ring-zinc-300"
                      data-testid="automation-name"
                    />
                  </label>
                  <label htmlFor="automation-instruction-input" className="block space-y-1.5">
                    <span className="text-[12px] font-medium text-zinc-600">Instructions</span>
                    <Textarea
                      id="automation-instruction-input"
                      value={form.instruction}
                      onChange={(event) =>
                        setForm((current) => ({ ...current, instruction: event.target.value }))
                      }
                      placeholder="Review upcoming obligations, flag material changes, and leave a concise briefing in this automation's chat."
                      maxLength={12_000}
                      className="min-h-32 resize-y rounded-[10px] border-zinc-200 leading-6 shadow-none focus-visible:ring-1 focus-visible:ring-zinc-300"
                      data-testid="automation-instruction"
                    />
                  </label>
                </div>
              </section>

              <section aria-labelledby="automation-schedule-heading">
                <div className="mb-4 flex items-center gap-2">
                  <span className="flex size-7 items-center justify-center rounded-full bg-stone-100 text-stone-600">
                    <HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />
                  </span>
                  <h3
                    id="automation-schedule-heading"
                    className="text-[13px] font-semibold text-zinc-900"
                  >
                    Triggers
                  </h3>
                </div>
                <div className="mb-4 grid grid-cols-2 gap-1 rounded-[11px] bg-zinc-100 p-1">
                  {(['schedule', 'natural'] as const).map((mode) => (
                    <button
                      key={mode}
                      type="button"
                      className={cn(
                        'h-8 rounded-[8px] text-[12px] font-medium transition-colors',
                        form.triggerMode === mode
                          ? 'bg-white text-zinc-950 shadow-[0_1px_2px_rgba(0,0,0,0.08)]'
                          : 'text-zinc-500 hover:text-zinc-800'
                      )}
                      onClick={() => setForm((current) => ({ ...current, triggerMode: mode }))}
                      aria-pressed={form.triggerMode === mode}
                    >
                      {mode === 'schedule' ? 'Schedule' : 'Event or condition'}
                    </button>
                  ))}
                </div>
                {form.triggerMode === 'schedule' ? (
                  <>
                    <div className="grid grid-cols-2 gap-1 rounded-[11px] bg-zinc-100 p-1">
                      {(['cron', 'once'] as const).map((kind) => (
                        <button
                          key={kind}
                          type="button"
                          className={cn(
                            'h-8 rounded-[8px] text-[12px] font-medium transition-colors',
                            form.scheduleKind === kind
                              ? 'bg-white text-zinc-950 shadow-[0_1px_2px_rgba(0,0,0,0.08)]'
                              : 'text-zinc-500 hover:text-zinc-800'
                          )}
                          onClick={() => setForm((current) => ({ ...current, scheduleKind: kind }))}
                          aria-pressed={form.scheduleKind === kind}
                        >
                          {kind === 'cron' ? 'Recurring' : 'One time'}
                        </button>
                      ))}
                    </div>
                    <div className="mt-4 grid gap-4 sm:grid-cols-2">
                      {form.scheduleKind === 'cron' ? (
                        <label htmlFor="automation-cron-input" className="block space-y-1.5">
                          <span className="text-[12px] font-medium text-zinc-600">
                            Cron expression
                          </span>
                          <Input
                            id="automation-cron-input"
                            value={form.cronExpression}
                            onChange={(event) =>
                              setForm((current) => ({
                                ...current,
                                cronExpression: event.target.value,
                              }))
                            }
                            className="h-10 rounded-[10px] border-zinc-200 font-mono text-[13px] shadow-none focus-visible:ring-1 focus-visible:ring-zinc-300"
                            placeholder="0 9 * * 1-5"
                            data-testid="automation-cron"
                          />
                          <span className="block text-[11px] leading-4 text-zinc-400">
                            Minute · hour · day · month · weekday
                          </span>
                        </label>
                      ) : (
                        <label htmlFor="automation-once-input" className="block space-y-1.5">
                          <span className="text-[12px] font-medium text-zinc-600">Run at</span>
                          <Input
                            id="automation-once-input"
                            type="datetime-local"
                            value={form.onceAt}
                            onChange={(event) =>
                              setForm((current) => ({ ...current, onceAt: event.target.value }))
                            }
                            className="h-10 rounded-[10px] border-zinc-200 text-[13px] shadow-none focus-visible:ring-1 focus-visible:ring-zinc-300"
                            data-testid="automation-once-at"
                          />
                        </label>
                      )}
                      <label htmlFor="automation-timezone-input" className="block space-y-1.5">
                        <span className="text-[12px] font-medium text-zinc-600">Timezone</span>
                        <div className="relative">
                          <HugeiconsIcon
                            icon={Clock03Icon}
                            size={14}
                            strokeWidth={1.7}
                            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-zinc-400"
                          />
                          <Input
                            id="automation-timezone-input"
                            value={form.timezone}
                            onChange={(event) =>
                              setForm((current) => ({ ...current, timezone: event.target.value }))
                            }
                            className="h-10 rounded-[10px] border-zinc-200 pl-9 text-[13px] shadow-none focus-visible:ring-1 focus-visible:ring-zinc-300"
                            placeholder="Asia/Hong_Kong"
                            data-testid="automation-timezone"
                          />
                        </div>
                      </label>
                    </div>
                    {!schedule ? (
                      <p className="mt-2 text-[10px] leading-4 text-red-600" role="alert">
                        Check the run time, five-field cron expression, and IANA timezone.
                      </p>
                    ) : null}
                  </>
                ) : (
                  <div className="space-y-3">
                    <label htmlFor="automation-trigger-description" className="block space-y-1.5">
                      <span className="text-[12px] font-medium text-zinc-600">
                        Describe when it should run
                      </span>
                      <Textarea
                        id="automation-trigger-description"
                        value={form.triggerDescription}
                        onChange={(event) =>
                          setForm((current) => ({
                            ...current,
                            triggerDescription: event.target.value,
                            compiledTriggers: null,
                          }))
                        }
                        placeholder="当出现 Apple transaction 之后运行"
                        className="min-h-20 resize-y rounded-[10px] border-zinc-200 shadow-none"
                        data-testid="automation-trigger-description"
                      />
                    </label>
                    <Button type="button" variant="outline" onClick={compileNaturalTrigger}>
                      Compile trigger
                    </Button>
                    {form.triggerPreview ? (
                      <p className="rounded-[10px] bg-zinc-50 px-3 py-2 text-[11px] text-zinc-600">
                        {form.triggerPreview}
                      </p>
                    ) : null}
                  </div>
                )}
              </section>

              <section aria-labelledby="automation-runtime-heading">
                <div className="mb-4 flex items-center gap-2">
                  <span className="flex size-7 items-center justify-center rounded-full bg-stone-100 text-stone-600">
                    <HugeiconsIcon icon={Globe02Icon} size={14} strokeWidth={1.7} />
                  </span>
                  <h3
                    id="automation-runtime-heading"
                    className="text-[13px] font-semibold text-zinc-900"
                  >
                    Runtime
                  </h3>
                </div>
                <div className="space-y-4">
                  <label htmlFor="automation-model-trigger" className="block space-y-1.5">
                    <span className="text-[12px] font-medium text-zinc-600">Model</span>
                    <Select
                      value={form.modelMode}
                      onValueChange={(modelMode) =>
                        setForm((current) => ({ ...current, modelMode }))
                      }
                    >
                      <SelectTrigger
                        id="automation-model-trigger"
                        className="h-10 rounded-[10px] border-zinc-200 shadow-none focus:ring-1 focus:ring-zinc-300"
                      >
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {CHAT_MODEL_PROVIDERS.flatMap((provider) => [
                          <SelectItem key={provider.fastId} value={provider.fastId}>
                            <ModelOptionLabel modelId={provider.fastId} />
                          </SelectItem>,
                          <SelectItem key={provider.thinkingId} value={provider.thinkingId}>
                            <ModelOptionLabel modelId={provider.thinkingId} />
                          </SelectItem>,
                        ])}
                      </SelectContent>
                    </Select>
                  </label>
                  <div className="flex items-center justify-between rounded-[12px] border border-zinc-200 px-3.5 py-3">
                    <div className="pr-4">
                      <p className="text-[12px] font-medium text-zinc-800">Web search</p>
                      <p className="mt-0.5 text-[11px] leading-4 text-zinc-400">
                        Allow current public-web research during each run.
                      </p>
                    </div>
                    <Switch
                      checked={form.webSearch}
                      onCheckedChange={(webSearch) =>
                        setForm((current) => ({ ...current, webSearch }))
                      }
                      className="h-5 w-9 border-0 data-[state=checked]:bg-zinc-900 data-[state=unchecked]:bg-zinc-200 [&>span]:size-4 [&>span]:data-[state=checked]:translate-x-4"
                      aria-label="Allow web search"
                    />
                  </div>
                </div>
              </section>
            </div>

            <aside className="space-y-7 lg:border-l lg:border-zinc-200 lg:pl-6">
              <section aria-labelledby="automation-capabilities-heading">
                <div className="mb-3 flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2">
                    <HugeiconsIcon
                      icon={Settings02Icon}
                      size={14}
                      strokeWidth={1.7}
                      className="text-zinc-500"
                    />
                    <h3
                      id="automation-capabilities-heading"
                      className="text-[12px] font-semibold text-zinc-900"
                    >
                      Capabilities
                    </h3>
                  </div>
                  <span className="text-[11px] tabular-nums text-zinc-400">
                    {enabledToolNames.length} enabled
                  </span>
                </div>
                <p className="mb-2.5 text-[10px] leading-4 text-zinc-500">
                  Explicit tool allowlist for every unattended run.
                </p>
                <div className="relative mb-2.5">
                  <HugeiconsIcon
                    icon={Search01Icon}
                    size={13}
                    strokeWidth={1.7}
                    className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-zinc-400"
                  />
                  <Input
                    type="search"
                    value={capabilitySearch}
                    onChange={(event) => setCapabilitySearch(event.target.value)}
                    placeholder="Find a capability"
                    aria-label="Search automation capabilities"
                    className="h-8 rounded-[9px] border-zinc-200 pl-8 text-[12px] shadow-none focus-visible:ring-1 focus-visible:ring-zinc-300"
                  />
                </div>
                <div
                  className="max-h-64 space-y-1 overflow-y-auto pr-1"
                  data-testid="automation-capability-list"
                >
                  {capabilities.isLoading ? (
                    <p className="py-4 text-center text-[11px] text-zinc-400">
                      Loading capabilities…
                    </p>
                  ) : capabilities.error ? (
                    <div className="py-3 text-center">
                      <p className="text-[11px] text-red-600">Could not load capabilities.</p>
                      <button
                        type="button"
                        className="mt-1 text-[10px] font-medium text-zinc-600 hover:text-zinc-950"
                        onClick={() => void capabilities.refetch()}
                      >
                        Try again
                      </button>
                    </div>
                  ) : filteredCapabilities.length === 0 ? (
                    <p className="py-4 text-center text-[11px] text-zinc-400">
                      No matching capabilities
                    </p>
                  ) : (
                    filteredCapabilities.map((capability) => {
                      const checked = form.toolNames.includes(capability.name)
                      const suggested = suggestedToolNames.has(capability.name)
                      const disabled = !capability.is_executable && !checked
                      return (
                        <label
                          key={capability.name}
                          htmlFor={`automation-capability-${encodeURIComponent(capability.name)}`}
                          className={cn(
                            'flex items-start gap-2.5 rounded-[10px] px-2.5 py-2 transition-colors',
                            disabled ? 'cursor-not-allowed opacity-50' : 'cursor-pointer',
                            checked ? 'bg-stone-100' : !disabled && 'hover:bg-zinc-50'
                          )}
                        >
                          <Checkbox
                            id={`automation-capability-${encodeURIComponent(capability.name)}`}
                            checked={checked}
                            disabled={disabled}
                            onCheckedChange={(next) =>
                              setForm((current) => ({
                                ...current,
                                toolNames: next
                                  ? [...current.toolNames, capability.name]
                                  : current.toolNames.filter((name) => name !== capability.name),
                              }))
                            }
                            className="mt-0.5 size-3.5 rounded-[4px] border-zinc-300 data-[state=checked]:border-zinc-900 data-[state=checked]:bg-zinc-900"
                            aria-label={`Enable ${capability.display_name}`}
                          />
                          <span className="min-w-0 flex-1">
                            <span className="flex min-w-0 items-center gap-1.5">
                              <span className="truncate text-[11px] font-medium text-zinc-800">
                                {capability.display_name}
                              </span>
                              {suggested ? (
                                <span className="shrink-0 rounded-full bg-stone-200/80 px-1.5 py-0.5 text-[8px] font-medium text-stone-600">
                                  Suggested
                                </span>
                              ) : null}
                            </span>
                            <span className="mt-0.5 line-clamp-2 block text-[10px] leading-4 text-zinc-400">
                              {capability.group} ·{' '}
                              {!capability.is_executable
                                ? 'Unavailable'
                                : capability.is_read_only
                                  ? 'Read only'
                                  : 'Can change data'}
                              {capability.is_executable && capability.requires_user_interaction
                                ? ' · Requires interaction'
                                : ''}
                            </span>
                          </span>
                        </label>
                      )
                    })
                  )}
                </div>
              </section>

              <section aria-labelledby="automation-skills-heading">
                <div className="mb-3 flex items-center justify-between gap-3">
                  <h3
                    id="automation-skills-heading"
                    className="text-[12px] font-semibold text-zinc-900"
                  >
                    Skills
                  </h3>
                  <span className="text-[11px] tabular-nums text-zinc-400">
                    {form.skillIds.length} selected
                  </span>
                </div>
                <p className="mb-2.5 text-[10px] leading-4 text-zinc-500">
                  Skills shape behavior and only suggest capabilities; they never grant access.
                </p>
                <div className="relative mb-2.5">
                  <HugeiconsIcon
                    icon={Search01Icon}
                    size={13}
                    strokeWidth={1.7}
                    className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-zinc-400"
                  />
                  <Input
                    type="search"
                    value={skillSearch}
                    onChange={(event) => setSkillSearch(event.target.value)}
                    placeholder="Find a skill"
                    aria-label="Search skills for automation"
                    className="h-8 rounded-[9px] border-zinc-200 pl-8 text-[12px] shadow-none focus-visible:ring-1 focus-visible:ring-zinc-300"
                  />
                </div>
                <div
                  className="max-h-64 space-y-1 overflow-y-auto pr-1"
                  data-testid="automation-skill-list"
                >
                  {skills.isLoading ? (
                    <p className="py-4 text-center text-[11px] text-zinc-400">Loading skills…</p>
                  ) : filteredSkills.length === 0 ? (
                    <p className="py-4 text-center text-[11px] text-zinc-400">No matching skills</p>
                  ) : (
                    filteredSkills.map((skill) => {
                      const checked = form.skillIds.includes(skill.id)
                      return (
                        <label
                          key={skill.id}
                          htmlFor={`automation-skill-${encodeURIComponent(skill.id)}`}
                          className={cn(
                            'flex cursor-pointer items-start gap-2.5 rounded-[10px] px-2.5 py-2 transition-colors',
                            checked ? 'bg-stone-100' : 'hover:bg-zinc-50'
                          )}
                        >
                          <Checkbox
                            id={`automation-skill-${encodeURIComponent(skill.id)}`}
                            checked={checked}
                            onCheckedChange={(next) =>
                              setForm((current) => ({
                                ...current,
                                skillIds: next
                                  ? [...current.skillIds, skill.id]
                                  : current.skillIds.filter((id) => id !== skill.id),
                              }))
                            }
                            className="mt-0.5 size-3.5 rounded-[4px] border-zinc-300 data-[state=checked]:border-zinc-900 data-[state=checked]:bg-zinc-900"
                            aria-label={`Use ${skill.display_name}`}
                          />
                          <span className="min-w-0">
                            <span className="block truncate text-[11px] font-medium text-zinc-800">
                              {skill.display_name}
                            </span>
                            {skill.description ? (
                              <span className="mt-0.5 line-clamp-2 block text-[10px] leading-4 text-zinc-400">
                                {skill.description}
                              </span>
                            ) : null}
                          </span>
                        </label>
                      )
                    })
                  )}
                </div>
              </section>

              <section aria-labelledby="automation-access-heading">
                <div className="mb-3 flex items-center gap-2">
                  <HugeiconsIcon
                    icon={AiSecurity02Icon}
                    size={14}
                    strokeWidth={1.7}
                    className="text-zinc-500"
                  />
                  <h3
                    id="automation-access-heading"
                    className="text-[12px] font-semibold text-zinc-900"
                  >
                    Access review
                  </h3>
                </div>
                <p className="text-[11px] leading-4 text-zinc-500">
                  Build a grant draft from the capabilities selected above, then confirm every scope
                  before unattended runs are enabled.
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => void reviewAccess()}
                  disabled={inferGrants.isPending}
                  className="mt-3 w-full rounded-[9px] border-zinc-200 bg-white"
                  data-testid="automation-review-access"
                >
                  {inferGrants.isPending
                    ? 'Reviewing…'
                    : accessIsCurrent
                      ? 'Review access again'
                      : 'Review access'}
                </Button>

                {accessIsCurrent ? (
                  <div className="mt-3 space-y-1.5" data-testid="automation-grant-review">
                    {grants.length === 0 ? (
                      <div className="flex gap-2 rounded-[10px] bg-stone-50 px-3 py-2.5 text-[11px] text-zinc-500">
                        <HugeiconsIcon
                          icon={CheckmarkCircle02Icon}
                          size={14}
                          strokeWidth={1.8}
                          className="mt-0.5 shrink-0 text-zinc-600"
                        />
                        No tool grants are required.
                      </div>
                    ) : (
                      grants.map((grant) => {
                        const approvalKey = grantApprovalKey(grant)
                        return (
                          <label
                            key={approvalKey}
                            htmlFor={`automation-grant-${encodeURIComponent(approvalKey)}`}
                            className="flex cursor-pointer items-start gap-2.5 rounded-[10px] border border-zinc-200 px-2.5 py-2.5"
                          >
                            <Checkbox
                              id={`automation-grant-${encodeURIComponent(approvalKey)}`}
                              checked={approvedTools.has(approvalKey)}
                              onCheckedChange={(checked) =>
                                setApprovedTools((current) => {
                                  const next = new Set(current)
                                  if (checked) next.add(approvalKey)
                                  else next.delete(approvalKey)
                                  return next
                                })
                              }
                              className="mt-0.5 size-3.5 rounded-[4px] border-zinc-300 data-[state=checked]:border-zinc-900 data-[state=checked]:bg-zinc-900"
                              aria-label={`Confirm ${grant.tool_name}`}
                            />
                            <span className="min-w-0">
                              <span className="block break-words text-[11px] font-medium text-zinc-800">
                                {humanizeToolName(grant.tool_name)}
                              </span>
                              <span className="mt-0.5 block text-[10px] leading-4 text-zinc-400">
                                Invoke · {grantScopeLabel(grant.scope)}
                              </span>
                            </span>
                          </label>
                        )
                      })
                    )}
                  </div>
                ) : (
                  <p className="mt-2 text-[10px] leading-4 text-amber-700">
                    Review is required after changing the capability allowlist.
                  </p>
                )}
              </section>
            </aside>
          </div>
        </div>

        <DialogFooter className="shrink-0 flex-row items-center justify-between gap-3 border-t border-zinc-200 bg-zinc-50/70 px-7 py-4">
          <p className="hidden text-[11px] text-zinc-400 sm:block">
            {accessIsCurrent && allGrantsApproved
              ? 'Ready to save'
              : 'Complete the access review to continue'}
          </p>
          <div className="ml-auto flex items-center gap-2">
            <DialogClose asChild>
              <Button type="button" variant="ghost" size="sm">
                Cancel
              </Button>
            </DialogClose>
            <Button
              type="button"
              size="sm"
              onClick={() => void submit()}
              disabled={!canSubmit}
              className="min-w-28 bg-zinc-950 text-white hover:bg-zinc-800"
              data-testid="automation-save"
            >
              {saving ? 'Saving…' : automation ? 'Save changes' : 'Create automation'}
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
