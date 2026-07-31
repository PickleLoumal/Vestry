import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { CategoryTreeBranch } from '@/components/common/CategoryTreeBranch'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { Calendar } from '@/components/ui/calendar'
import { Checkbox } from '@/components/ui/checkbox'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Textarea } from '@/components/ui/textarea'
import {
  VestryItemAlignedSelection,
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuOption,
  vestrySelectionMenuShellClassName,
} from '@/components/ui/vestry-selection-menu'
import { workspaceAccountFormSelectTriggerClassName } from '@/components/ui/workspace-form-dialog'
import { CategoryPicker } from '@/components/transactions/CategoryPicker'
import { TransactionFilterChipShell } from '@/components/transactions/TransactionFilterChips'
import {
  resolveBusinessTagOptions,
  useTransactionBusinessTags,
} from '@/components/transactions/useTransactionBusinessTags'
import { useCategories } from '@/features/categories/hooks'
import type { CategoryRecord } from '@/features/categories/types'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import { ChatModelEffortPicker } from '@/pages/ChatPage/ChatModelEffortPicker'
import {
  CHAT_MODEL_PROVIDERS,
  DEFAULT_CHAT_MODEL_ID,
  chatModelModeIdsForProvider,
  getModelById,
} from '@/pages/ChatPage/chatModelSelection'
import currencyCodes from '@/shared/currency-codes.json'
import {
  Cancel01Icon,
  File02Icon,
  FilterMailIcon,
  Search01Icon,
  Settings02Icon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { ChevronDown, ChevronLeft, ChevronRight, Plus, Undo2, X } from 'lucide-react'
import { type MonthCaptionProps, useDayPicker } from 'react-day-picker'
import { useEffect, useMemo, useState } from 'react'
import { createAutomationAvatarDefinition } from './avatar'
import { useAutomationSkills, useAutomationToolCapabilities } from './hooks'
import type {
  Automation,
  AutomationSchedule,
  AutomationTriggerNode,
  AutomationUpsertInput,
} from './types'

type AutomationFormProps = {
  automation: Automation | null
  saving: boolean
  onCancel: () => void
  onSubmit: (input: AutomationUpsertInput) => Promise<void>
}

type FormScheduleKind = 'recurring' | 'once' | 'transaction' | 'signal'
type TransactionEventType =
  | 'ledger.transaction.created'
  | 'ledger.transaction.updated'
  | 'ledger.transaction.deleted'
type TransactionConditionField =
  | 'description'
  | 'transaction_type'
  | 'amount'
  | 'category'
  | 'currency'
  | 'tags'
type TransactionConditionOperator = 'eq' | 'ne' | 'gt' | 'gte' | 'lt' | 'lte' | 'contains' | 'in'

function parseCategoryEventValues(value: string): string[] {
  if (!value.trim()) return []
  try {
    const parsed: unknown = JSON.parse(value)
    if (Array.isArray(parsed)) {
      return parsed.filter(
        (item): item is string => typeof item === 'string' && item.trim().length > 0
      )
    }
  } catch {
    return [value]
  }
  return [value]
}

function serializeCategoryEventValues(values: string[]): string {
  return JSON.stringify([...new Set(values.filter(Boolean))])
}
type SignalFunction = 'count' | 'sum'
type SignalWindowUnit = 'hour' | 'day' | 'week'

const TRANSACTION_CURRENCY_OPTIONS = (currencyCodes as string[]).map((currency) => ({
  value: currency,
  label: currency,
}))

type ScheduleEditorState = {
  id: string
  scheduleKind: FormScheduleKind
  onceAt: string
  cronExpression: string
  recurrenceEvery: number
  recurrenceDaysOfWeek: number[] | null
  intervalAnchorDate: string
  eventType: TransactionEventType
  eventField: TransactionConditionField
  eventOperator: TransactionConditionOperator
  eventValue: string
  eventFilterEnabled: boolean
  signalFunction: SignalFunction
  signalWindowValue: number
  signalWindowUnit: SignalWindowUnit
  signalOperator: Extract<TransactionConditionOperator, 'gt' | 'gte' | 'lt' | 'lte' | 'eq'>
  signalValue: string
}

type FormState = {
  name: string
  instruction: string
  triggerMode: 'schedule' | 'advanced'
  scheduleKind: FormScheduleKind
  onceAt: string
  cronExpression: string
  recurrenceEvery: number
  recurrenceDaysOfWeek: number[] | null
  intervalAnchorDate: string
  eventType: TransactionEventType
  eventField: TransactionConditionField
  eventOperator: TransactionConditionOperator
  eventValue: string
  eventFilterEnabled: boolean
  signalFunction: SignalFunction
  signalWindowValue: number
  signalWindowUnit: SignalWindowUnit
  signalOperator: Extract<TransactionConditionOperator, 'gt' | 'gte' | 'lt' | 'lte' | 'eq'>
  signalValue: string
  additionalSchedules: ScheduleEditorState[]
  triggerOperator: 'and' | 'or'
  timezone: string
  modelMode: string
  skillIds: string[]
  toolNames: string[]
}

const MODEL_IDS = new Set(
  CHAT_MODEL_PROVIDERS.flatMap((provider) => chatModelModeIdsForProvider(provider))
)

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

function scheduleEditorFromSchedule(
  schedule: AutomationSchedule | null,
  timezone: string,
  id: string
): ScheduleEditorState {
  const intervalSchedule = schedule?.kind === 'interval' ? schedule : null
  const intervalCronExpression = intervalSchedule
    ? cronForPreset(intervalSchedule.unit, intervalSchedule.local_time)
    : null
  const cronExpression =
    schedule?.kind === 'cron' ? schedule.expression : (intervalCronExpression ?? '0 9 * * *')
  const parsedRecurrence = recurrenceControls(cronExpression)
  return {
    id,
    scheduleKind: schedule?.kind === 'once' ? 'once' : 'recurring',
    onceAt: toLocalDateTime(schedule?.kind === 'once' ? schedule.run_at : null, timezone),
    cronExpression,
    recurrenceEvery: intervalSchedule?.every ?? 1,
    recurrenceDaysOfWeek:
      intervalSchedule?.days_of_week ??
      (schedule?.kind === 'cron' ? parsedRecurrence.daysOfWeek : null),
    intervalAnchorDate: intervalSchedule?.anchor_date ?? currentDateInTimezone(timezone),
    eventType: 'ledger.transaction.created',
    eventField: 'description',
    eventOperator: 'contains',
    eventValue: '',
    eventFilterEnabled: false,
    signalFunction: 'count',
    signalWindowValue: 7,
    signalWindowUnit: 'day',
    signalOperator: 'gte',
    signalValue: '1',
  }
}

function triggerEditorFromNode(
  node: AutomationTriggerNode | null,
  timezone: string,
  id: string
): ScheduleEditorState | null {
  if (!node) return scheduleEditorFromSchedule(null, timezone, id)
  if ('kind' in node && node.kind === 'schedule') {
    return scheduleEditorFromSchedule(node.schedule, timezone, id)
  }
  if (!('kind' in node) || node.kind !== 'event') return null

  const editor = scheduleEditorFromSchedule(null, timezone, id)
  const condition = node.condition
  const eventType = node.event_type as TransactionEventType
  if (
    ![
      'ledger.transaction.created',
      'ledger.transaction.updated',
      'ledger.transaction.deleted',
    ].includes(eventType)
  ) {
    return null
  }
  if (condition.op === 'compare') {
    const field = String(condition.field) as TransactionConditionField
    const operator = String(condition.operator) as TransactionConditionOperator
    if (
      !['description', 'transaction_type', 'amount', 'category', 'currency', 'tags'].includes(
        field
      ) ||
      !['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'contains', 'in'].includes(operator) ||
      (field === 'category' && !['eq', 'in'].includes(operator))
    ) {
      return null
    }
    const categoryValues =
      field === 'category'
        ? Array.isArray(condition.value)
          ? condition.value.filter(
              (item): item is string => typeof item === 'string' && item.trim().length > 0
            )
          : typeof condition.value === 'string' && condition.value.trim()
            ? [condition.value]
            : []
        : []
    return {
      ...editor,
      scheduleKind: 'transaction',
      eventType,
      eventField: field,
      eventOperator: field === 'category' ? 'in' : operator,
      eventValue:
        field === 'category'
          ? serializeCategoryEventValues(categoryValues)
          : String(condition.value ?? ''),
      eventFilterEnabled: !(
        field === 'description' &&
        operator === 'contains' &&
        String(condition.value ?? '') === ''
      ),
    }
  }
  if (condition.op === 'aggregate') {
    const signalFunction = condition.function === 'sum' ? 'sum' : 'count'
    const windowSeconds = Number(condition.window_seconds)
    const [signalWindowUnit, unitSeconds]: [SignalWindowUnit, number] =
      windowSeconds % 604_800 === 0
        ? ['week', 604_800]
        : windowSeconds % 86_400 === 0
          ? ['day', 86_400]
          : ['hour', 3_600]
    const signalOperator = String(condition.operator) as ScheduleEditorState['signalOperator']
    if (
      !Number.isFinite(windowSeconds) ||
      windowSeconds <= 0 ||
      !['eq', 'gt', 'gte', 'lt', 'lte'].includes(signalOperator)
    ) {
      return null
    }
    return {
      ...editor,
      scheduleKind: 'signal',
      eventType,
      signalFunction,
      signalWindowValue: Math.max(1, Math.round(windowSeconds / unitSeconds)),
      signalWindowUnit,
      signalOperator,
      signalValue: String(condition.value ?? ''),
    }
  }
  return null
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
  // Legacy aliases resolve through the canonical connected model catalog.
  if (typeof configured === 'string') {
    const resolved = getModelById(configured)
    if (MODEL_IDS.has(resolved.id)) return resolved.id
  }
  return DEFAULT_CHAT_MODEL_ID
}

function currentDateInTimezone(timezone: string) {
  try {
    const parts = datePartsInTimezone(new Date(), timezone)
    return `${parts.year}-${parts.month}-${parts.day}`
  } catch {
    return new Date().toISOString().slice(0, 10)
  }
}

function dateKeyToLocalDate(value: string): Date | undefined {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  if (!match) return undefined
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
  return date.getFullYear() === Number(match[1]) &&
    date.getMonth() === Number(match[2]) - 1 &&
    date.getDate() === Number(match[3])
    ? date
    : undefined
}

function localDateToDateKey(date: Date) {
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, '0'),
    String(date.getDate()).padStart(2, '0'),
  ].join('-')
}

function dateKeyDisplayLabel(value: string) {
  const date = dateKeyToLocalDate(value)
  if (!date) return 'Select date'
  return new Intl.DateTimeFormat('en-US', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(date)
}

function AutomationDatePicker({
  value,
  minimumValue,
  onChange,
  ariaLabel = 'Schedule starting date',
}: {
  value: string
  minimumValue: string
  onChange: (value: string) => void
  ariaLabel?: string
}) {
  const [open, setOpen] = useState(false)
  const selected = dateKeyToLocalDate(value)
  const minimumDate = dateKeyToLocalDate(minimumValue)
  const currentMonth = minimumDate ?? new Date()
  const [calendarMonth, setCalendarMonth] = useState(selected ?? currentMonth)
  function CalendarMonthHeader({
    calendarMonth: displayedMonth,
    displayIndex: _displayIndex,
    className,
    ...props
  }: MonthCaptionProps) {
    const { previousMonth, nextMonth, goToMonth } = useDayPicker()
    const displayedDate = displayedMonth.date
    const isViewingCurrentMonth =
      displayedDate.getFullYear() === currentMonth.getFullYear() &&
      displayedDate.getMonth() === currentMonth.getMonth()
    const navigationButtonClassName =
      'flex size-7 items-center justify-center rounded-md text-zinc-600 transition-colors hover:bg-zinc-100 hover:text-zinc-950 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50'

    return (
      <div
        {...props}
        className={cn(className, 'flex w-full items-center justify-between gap-3 pl-1')}
      >
        <span className="select-none text-[12px] font-medium text-zinc-800">
          {displayedDate.toLocaleDateString('en-US', {
            month: 'long',
            year: 'numeric',
          })}
        </span>
        <div
          className="ml-auto flex shrink-0 items-center gap-1"
          aria-label="Calendar month navigation"
        >
          {!isViewingCurrentMonth ? (
            <button
              type="button"
              aria-label="Back to current month"
              onClick={() => goToMonth(currentMonth)}
              className={navigationButtonClassName}
            >
              <Undo2 className="size-3" strokeWidth={1.8} aria-hidden />
            </button>
          ) : null}
          <button
            type="button"
            aria-label="Previous month"
            disabled={!previousMonth}
            onClick={() => previousMonth && goToMonth(previousMonth)}
            className={navigationButtonClassName}
          >
            <ChevronLeft className="size-3.5" strokeWidth={1.8} aria-hidden />
          </button>
          <button
            type="button"
            aria-label="Next month"
            disabled={!nextMonth}
            onClick={() => nextMonth && goToMonth(nextMonth)}
            className={navigationButtonClassName}
          >
            <ChevronRight className="size-3.5" strokeWidth={1.8} aria-hidden />
          </button>
        </div>
      </div>
    )
  }

  return (
    <Popover
      open={open}
      onOpenChange={(nextOpen) => {
        if (nextOpen) setCalendarMonth(selected ?? currentMonth)
        setOpen(nextOpen)
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={ariaLabel}
          className="h-7 w-[7.75rem] shrink-0 rounded-[8px] border border-zinc-200 bg-white px-2 text-left text-[13px] tabular-nums text-zinc-900 transition-colors hover:bg-zinc-50 focus-visible:border-zinc-300 focus-visible:outline-none data-[state=open]:border-zinc-300 data-[state=open]:ring-2 data-[state=open]:ring-zinc-300/60"
        >
          {dateKeyDisplayLabel(value)}
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        side="bottom"
        sideOffset={6}
        className={cn(vestrySelectionMenuShellClassName, 'w-72 rounded-[14px] p-3')}
      >
        <div className="relative w-full">
          <Calendar
            mode="single"
            month={calendarMonth}
            onMonthChange={setCalendarMonth}
            selected={selected}
            disabled={minimumDate ? { before: minimumDate } : undefined}
            onSelect={(nextDate) => {
              if (!nextDate || (minimumDate && nextDate < minimumDate)) return
              onChange(localDateToDateKey(nextDate))
              setOpen(false)
            }}
            weekStartsOn={1}
            showOutsideDays
            fixedWeeks
            components={{
              Nav: () => <></>,
              MonthCaption: CalendarMonthHeader,
            }}
            className="w-full p-0 [--cell-size:2.25rem] [&_[data-day-highlight]]:size-6"
            classNames={{
              months: 'relative flex w-full flex-col',
              month: 'flex w-full flex-col gap-4',
              month_caption: 'flex h-[--cell-size] w-full items-center',
              weekdays: 'flex border-b border-zinc-200 pb-3',
              weekday: 'flex-1 select-none text-[12px] font-normal text-zinc-500',
              week: 'mt-1.5 flex h-[--cell-size] w-full',
            }}
          />
        </div>
      </PopoverContent>
    </Popover>
  )
}

function formFromAutomation(automation: Automation | null, profileTimezone: string): FormState {
  const root = automation?.triggers.root
  const timezone = profileTimezone
  const candidateNodes: AutomationTriggerNode[] =
    root && 'op' in root ? root.children : root ? [root] : []
  const parsedEditors = candidateNodes.map((node, index) =>
    triggerEditorFromNode(node, timezone, index === 0 ? 'primary' : `trigger-${index}`)
  )
  const editorsAreSupported = parsedEditors.every(
    (editor): editor is ScheduleEditorState => editor !== null
  )
  const editors = editorsAreSupported ? parsedEditors : []
  const primaryEditor =
    editors[0] ??
    triggerEditorFromNode(null, timezone, 'primary') ??
    scheduleEditorFromSchedule(null, timezone, 'primary')
  return {
    name: automation?.name ?? '',
    instruction: automation?.instruction ?? '',
    triggerMode: automation && editors.length === 0 ? 'advanced' : 'schedule',
    scheduleKind: primaryEditor.scheduleKind,
    onceAt: primaryEditor.onceAt,
    cronExpression: primaryEditor.cronExpression,
    recurrenceEvery: primaryEditor.recurrenceEvery,
    recurrenceDaysOfWeek: primaryEditor.recurrenceDaysOfWeek,
    intervalAnchorDate: primaryEditor.intervalAnchorDate,
    eventType: primaryEditor.eventType,
    eventField: primaryEditor.eventField,
    eventOperator: primaryEditor.eventOperator,
    eventValue: primaryEditor.eventValue,
    eventFilterEnabled: primaryEditor.eventFilterEnabled,
    signalFunction: primaryEditor.signalFunction,
    signalWindowValue: primaryEditor.signalWindowValue,
    signalWindowUnit: primaryEditor.signalWindowUnit,
    signalOperator: primaryEditor.signalOperator,
    signalValue: primaryEditor.signalValue,
    additionalSchedules: editors.slice(1),
    triggerOperator: root && 'op' in root ? root.op : 'or',
    timezone,
    modelMode: selectedModelMode(automation),
    skillIds: automation?.execution_config.skill_ids ?? [],
    toolNames: [
      ...new Set([
        ...(automation?.execution_config.enabled_tool_names ?? []),
        ...(automation?.execution_config.web_search ? ['web_search'] : []),
      ]),
    ],
  }
}

function humanizeToolName(toolName: string) {
  return toolName.replace(/[_-]+/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

type RecurrencePreset = 'day' | 'week' | 'month' | 'custom'

type DayRecurrenceOption = {
  value: string
  label: string
  daysOfWeek: number[] | null
}

const DAY_RECURRENCE_OPTIONS: DayRecurrenceOption[] = [
  { value: 'every-day', label: 'Every day', daysOfWeek: null },
  { value: 'weekdays', label: 'Weekdays', daysOfWeek: [1, 2, 3, 4, 5] },
  { value: 'weekends', label: 'Weekends', daysOfWeek: [0, 6] },
  { value: 'monday', label: 'Monday', daysOfWeek: [1] },
  { value: 'tuesday', label: 'Tuesday', daysOfWeek: [2] },
  { value: 'wednesday', label: 'Wednesday', daysOfWeek: [3] },
  { value: 'thursday', label: 'Thursday', daysOfWeek: [4] },
  { value: 'friday', label: 'Friday', daysOfWeek: [5] },
  { value: 'saturday', label: 'Saturday', daysOfWeek: [6] },
  { value: 'sunday', label: 'Sunday', daysOfWeek: [0] },
]

function normalizedWeekdays(daysOfWeek: number[] | null | undefined) {
  return daysOfWeek ? [...new Set(daysOfWeek)].sort((left, right) => left - right) : null
}

function sameWeekdays(left: number[] | null | undefined, right: number[] | null | undefined) {
  const normalizedLeft = normalizedWeekdays(left)
  const normalizedRight = normalizedWeekdays(right)
  if (normalizedLeft === null || normalizedRight === null) {
    return normalizedLeft === normalizedRight
  }
  return (
    normalizedLeft.length === normalizedRight.length &&
    normalizedLeft.every((weekday, index) => weekday === normalizedRight[index])
  )
}

function dayRecurrenceLabel(daysOfWeek: number[] | null | undefined) {
  return DAY_RECURRENCE_OPTIONS.find((option) => sameWeekdays(option.daysOfWeek, daysOfWeek))?.label
}

type TriggerEditorNode = {
  id: 'trigger' | 'schedule'
  children: TriggerEditorNode[]
}

const TRIGGER_EDITOR_TREE: TriggerEditorNode = {
  id: 'trigger',
  children: [{ id: 'schedule', children: [] }],
}

type AutomationSelectionOption<T extends string> = {
  value: T
  label: string
}

function AutomationSelection<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
  widthClassName,
  contentClassName,
  triggerClassName,
}: {
  value: T
  options: AutomationSelectionOption<T>[]
  onChange: (value: T) => void
  ariaLabel: string
  widthClassName: string
  contentClassName?: string
  triggerClassName?: string
}) {
  return (
    <VestryItemAlignedSelection
      value={value}
      options={options}
      onValueChange={(nextValue) => {
        const nextOption = options.find((option) => option.value === nextValue)
        if (nextOption) onChange(nextOption.value)
      }}
      ariaLabel={ariaLabel}
      triggerClassName={cn(
        workspaceAccountFormSelectTriggerClassName,
        'h-7 shrink-0 rounded-[8px] px-2 leading-none [&_span]:leading-none focus-visible:border-zinc-200 focus-visible:ring-0 focus-visible:ring-offset-0',
        widthClassName,
        triggerClassName
      )}
      contentClassName={cn(widthClassName, contentClassName)}
    />
  )
}

function RecurrenceSelection({
  preset,
  daysOfWeek,
  onChange,
}: {
  preset: RecurrencePreset
  daysOfWeek: number[] | null
  onChange: (preset: Exclude<RecurrencePreset, 'custom'>, daysOfWeek: number[] | null) => void
}) {
  const [open, setOpen] = useState(false)
  const [dayCascadeOpen, setDayCascadeOpen] = useState(false)
  const selectedDayLabel =
    preset === 'day'
      ? 'Every day'
      : preset === 'week' && daysOfWeek
        ? (dayRecurrenceLabel(daysOfWeek) ?? 'Selected days')
        : null
  const triggerLabel = selectedDayLabel ?? (preset === 'custom' ? 'advanced' : preset)

  const handleOpenChange = (nextOpen: boolean) => {
    setOpen(nextOpen)
    if (!nextOpen) setDayCascadeOpen(false)
  }

  const selectRecurrence = (
    nextPreset: Exclude<RecurrencePreset, 'custom'>,
    nextDaysOfWeek: number[] | null
  ) => {
    onChange(nextPreset, nextDaysOfWeek)
    setOpen(false)
    setDayCascadeOpen(false)
  }

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label="Schedule interval"
          aria-expanded={open}
          className={cn(
            workspaceAccountFormSelectTriggerClassName,
            'h-7 w-28 shrink-0 rounded-[8px] px-2 leading-none focus-visible:border-zinc-200 focus-visible:ring-0 focus-visible:ring-offset-0'
          )}
        >
          <span className="min-w-0 truncate leading-none">{triggerLabel}</span>
          <ChevronDown className="size-3.5 shrink-0 text-zinc-400" strokeWidth={1.75} aria-hidden />
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        sideOffset={6}
        className="w-[174px] overflow-visible pt-1 pb-1"
      >
        <div className="relative flex flex-col">
          <VestrySelectionMenuNavRow
            label="day"
            value={selectedDayLabel ?? ''}
            active={dayCascadeOpen}
            onSelect={() => setDayCascadeOpen((current) => !current)}
          />
          <VestrySelectionMenuOption
            label="week"
            selected={preset === 'week' && daysOfWeek === null}
            onMouseEnter={() => setDayCascadeOpen(false)}
            onSelect={() => selectRecurrence('week', null)}
          />
          <VestrySelectionMenuOption
            label="month"
            selected={preset === 'month'}
            onMouseEnter={() => setDayCascadeOpen(false)}
            onSelect={() => selectRecurrence('month', null)}
          />

          {dayCascadeOpen ? (
            <VestrySelectionMenuCascade side="right" style={{ top: 0 }}>
              <VestrySelectionMenuLabel>day</VestrySelectionMenuLabel>
              {DAY_RECURRENCE_OPTIONS.map((option) => {
                const selected =
                  option.daysOfWeek === null
                    ? preset === 'day'
                    : preset === 'week' && sameWeekdays(daysOfWeek, option.daysOfWeek)
                return (
                  <VestrySelectionMenuOption
                    key={option.value}
                    label={option.label}
                    selected={selected}
                    onSelect={() =>
                      selectRecurrence(
                        option.daysOfWeek === null ? 'day' : 'week',
                        option.daysOfWeek
                      )
                    }
                  />
                )
              })}
            </VestrySelectionMenuCascade>
          ) : null}
        </div>
      </VestrySelectionMenuContent>
    </Popover>
  )
}

function TransactionFilterMenu<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
  edge = 'mid',
  contentClassName,
}: {
  value: T
  options: AutomationSelectionOption<T>[]
  onChange: (value: T) => void
  ariaLabel: string
  edge?: 'start' | 'mid'
  contentClassName?: string
}) {
  const [open, setOpen] = useState(false)
  const selected = options.find((option) => option.value === value)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={ariaLabel}
          className={cn(
            'inline-flex h-full min-w-0 items-center px-2 text-[13px] font-medium leading-4 tracking-[-0.01em] text-zinc-700 transition-colors hover:bg-zinc-50 hover:text-zinc-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-300 data-[state=open]:bg-zinc-50',
            edge !== 'start' && 'border-l border-zinc-200/90'
          )}
        >
          <span className="-translate-y-px truncate">{selected?.label ?? value}</span>
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        sideOffset={6}
        className={cn('w-40 pt-1 pb-1', contentClassName)}
      >
        {options.map((option) => (
          <VestrySelectionMenuOption
            key={option.value}
            label={option.label}
            selected={option.value === value}
            onSelect={() => {
              onChange(option.value)
              setOpen(false)
            }}
          />
        ))}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

function TransactionTriggerFilter({
  editor,
  onChange,
  currencyOptions,
  categories,
  tagOptions,
}: {
  editor: ScheduleEditorState
  onChange: (patch: Partial<ScheduleEditorState>) => void
  currencyOptions: AutomationSelectionOption<string>[]
  categories: CategoryRecord[]
  tagOptions: AutomationSelectionOption<string>[]
}) {
  const [addFilterOpen, setAddFilterOpen] = useState(false)
  const fieldOptions: AutomationSelectionOption<TransactionConditionField>[] = [
    { value: 'description', label: 'Description' },
    { value: 'transaction_type', label: 'Type' },
    { value: 'amount', label: 'Amount' },
    { value: 'category', label: 'Category' },
    { value: 'currency', label: 'Currency' },
    { value: 'tags', label: 'Tag' },
  ]
  const operatorOptions: AutomationSelectionOption<TransactionConditionOperator>[] =
    editor.eventField === 'category'
      ? [{ value: 'in', label: 'is' }]
      : editor.eventField === 'amount'
        ? [
            { value: 'gte', label: 'is at least' },
            { value: 'gt', label: 'is greater than' },
            { value: 'lte', label: 'is at most' },
            { value: 'lt', label: 'is less than' },
            { value: 'eq', label: 'is' },
            { value: 'ne', label: 'is not' },
          ]
        : editor.eventField === 'description' || editor.eventField === 'tags'
          ? [
              { value: 'contains', label: 'contains' },
              { value: 'eq', label: 'is' },
              { value: 'ne', label: 'is not' },
            ]
          : [
              { value: 'eq', label: 'is' },
              { value: 'ne', label: 'is not' },
            ]

  const selectedValueOptions =
    editor.eventField === 'currency'
      ? currencyOptions
      : editor.eventField === 'tags'
        ? tagOptions
        : null
  const selectedCategoryPaths =
    editor.eventField === 'category' ? parseCategoryEventValues(editor.eventValue) : []
  const selectedCategories = categories.filter(
    (category) =>
      category.is_leaf && selectedCategoryPaths.includes(category.full_path || category.name)
  )
  const selectedCategoryIds = selectedCategories.map((category) => category.id)

  const chooseField = (eventField: TransactionConditionField) => {
    const defaultValue =
      eventField === 'transaction_type'
        ? 'expense'
        : eventField === 'amount'
          ? '0'
          : eventField === 'currency'
            ? (currencyOptions.find((option) => option.value === 'HKD')?.value ??
              currencyOptions[0]?.value ??
              '')
            : eventField === 'category'
              ? (() => {
                  const category = categories.find((item) => item.is_leaf)
                  const path = category?.full_path || category?.name
                  return path ? serializeCategoryEventValues([path]) : ''
                })()
              : eventField === 'tags'
                ? (tagOptions[0]?.value ?? '')
                : ''
    onChange({
      eventFilterEnabled: true,
      eventField,
      eventOperator:
        eventField === 'category'
          ? 'in'
          : eventField === 'description' || eventField === 'tags'
            ? 'contains'
            : 'eq',
      eventValue: defaultValue,
    })
  }

  if (!editor.eventFilterEnabled) {
    return (
      <Popover open={addFilterOpen} onOpenChange={setAddFilterOpen}>
        <PopoverTrigger asChild>
          <button
            type="button"
            className="inline-flex h-7 items-center gap-2 rounded-full border border-zinc-200 bg-white px-3 text-[13px] font-medium text-zinc-700 transition-colors hover:bg-zinc-50 hover:text-zinc-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
          >
            <HugeiconsIcon icon={FilterMailIcon} size={14} strokeWidth={1.8} aria-hidden />
            Add filter
          </button>
        </PopoverTrigger>
        <VestrySelectionMenuContent align="start" sideOffset={6} className="w-40 pt-1 pb-1">
          {fieldOptions.map((option) => (
            <VestrySelectionMenuOption
              key={option.value}
              label={option.label}
              selected={false}
              showCheck={false}
              onSelect={() => {
                chooseField(option.value)
                setAddFilterOpen(false)
              }}
            />
          ))}
        </VestrySelectionMenuContent>
      </Popover>
    )
  }

  return (
    <TransactionFilterChipShell className="h-7 max-w-full rounded-[10px]">
      <TransactionFilterMenu
        value={editor.eventField}
        options={fieldOptions}
        onChange={chooseField}
        ariaLabel="Transaction filter field"
        edge="start"
      />
      <TransactionFilterMenu
        value={editor.eventOperator}
        options={operatorOptions}
        onChange={(eventOperator) => onChange({ eventOperator })}
        ariaLabel="Transaction filter operator"
      />
      {editor.eventField === 'transaction_type' ? (
        <TransactionFilterMenu
          value={editor.eventValue || 'expense'}
          options={[
            { value: 'expense', label: 'Expense' },
            { value: 'income', label: 'Income' },
            { value: 'transfer', label: 'Transfer' },
          ]}
          onChange={(eventValue) => onChange({ eventValue })}
          ariaLabel="Transaction type"
        />
      ) : editor.eventField === 'category' ? (
        <CategoryPicker
          value={selectedCategoryIds[0] ?? ''}
          values={selectedCategoryIds}
          categories={categories}
          allowClear={false}
          hierarchy="type-group"
          searchable={false}
          onValuesChange={(categoryIds) => {
            const paths = categoryIds.flatMap((categoryId) => {
              const category = categories.find((item) => item.id === categoryId && item.is_leaf)
              return category ? [category.full_path || category.name] : []
            })
            onChange({
              eventOperator: 'in',
              eventValue: serializeCategoryEventValues(paths),
            })
          }}
          trigger={
            <button
              type="button"
              aria-label="Transaction category value"
              className="inline-flex h-full min-w-0 items-center border-l border-zinc-200/90 px-2 text-[13px] font-medium leading-4 tracking-[-0.01em] text-zinc-700 transition-colors hover:bg-zinc-50 hover:text-zinc-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-300 data-[state=open]:bg-zinc-50"
            >
              <span className="-translate-y-px truncate">
                {selectedCategories.length > 1
                  ? `${selectedCategories.length} selected`
                  : selectedCategories[0]?.name || 'Select…'}
              </span>
            </button>
          }
        />
      ) : selectedValueOptions ? (
        <TransactionFilterMenu
          value={editor.eventValue}
          options={selectedValueOptions}
          onChange={(eventValue) => onChange({ eventValue })}
          ariaLabel={`Transaction ${editor.eventField} value`}
          contentClassName="max-h-72 w-56 overflow-y-auto"
        />
      ) : (
        <input
          value={editor.eventValue}
          onChange={(event) => onChange({ eventValue: event.target.value })}
          type={editor.eventField === 'amount' ? 'number' : 'text'}
          inputMode={editor.eventField === 'amount' ? 'decimal' : undefined}
          aria-label="Transaction filter value"
          placeholder="Value"
          className="h-full min-w-24 border-0 border-l border-zinc-200/90 bg-transparent px-2 pb-px text-[13px] font-medium leading-4 text-zinc-800 outline-none placeholder:text-zinc-400"
        />
      )}
      <button
        type="button"
        onClick={() => onChange({ eventFilterEnabled: false, eventValue: '' })}
        aria-label="Remove transaction filter"
        className="inline-flex h-full shrink-0 items-center border-l border-zinc-200/90 px-2 text-zinc-400 transition-colors hover:bg-zinc-50 hover:text-zinc-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-300"
      >
        <HugeiconsIcon icon={Cancel01Icon} size={12} strokeWidth={1.9} aria-hidden />
      </button>
    </TransactionFilterChipShell>
  )
}

function ScheduleTriggerEditor({
  editor,
  timezone,
  onChange,
  onRemove,
  currencyOptions,
  categories,
  tagOptions,
}: {
  editor: ScheduleEditorState
  timezone: string
  onChange: (patch: Partial<ScheduleEditorState>) => void
  onRemove?: () => void
  currencyOptions: AutomationSelectionOption<string>[]
  categories: CategoryRecord[]
  tagOptions: AutomationSelectionOption<string>[]
}) {
  const recurrence = recurrenceControls(editor.cronExpression)
  const onceDate = editor.onceAt.slice(0, 10)
  const onceTime = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(editor.onceAt)
    ? editor.onceAt.slice(11, 16)
    : '09:00'

  return (
    <div className="relative min-w-0">
      {onRemove ? (
        <button
          type="button"
          aria-label="Remove trigger"
          onClick={onRemove}
          className="absolute top-0 right-0 z-10 flex size-7 items-center justify-center rounded-[8px] text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300/60"
        >
          <X className="size-3.5" strokeWidth={1.8} aria-hidden />
        </button>
      ) : null}
      <CategoryTreeBranch
        node={TRIGGER_EDITOR_TREE}
        getNodeId={(node) => node.id}
        getChildren={(node) => node.children}
        childrenListClassName="space-y-0"
        childConnectorClassName="h-3.5"
        renderNode={(node) =>
          node.id === 'trigger' ? (
            <div className="flex h-7 min-w-0 items-center gap-3 text-[13px] text-zinc-700">
              <AutomationSelection
                value={editor.scheduleKind}
                onChange={(scheduleKind) => onChange({ scheduleKind })}
                options={[
                  { value: 'recurring', label: 'Schedule' },
                  { value: 'once', label: 'One time' },
                  { value: 'transaction', label: 'Transaction' },
                  { value: 'signal', label: 'Signal accumulation' },
                ]}
                ariaLabel="Trigger type"
                contentClassName="w-44 min-w-44"
                widthClassName={
                  editor.scheduleKind === 'transaction'
                    ? 'w-28 min-w-28'
                    : editor.scheduleKind === 'signal'
                      ? 'w-44 min-w-44'
                      : 'w-24 min-w-24'
                }
              />
              {editor.scheduleKind === 'transaction' ? (
                <>
                  <span>is</span>
                  <AutomationSelection
                    value={editor.eventType}
                    onChange={(eventType) => onChange({ eventType })}
                    options={[
                      { value: 'ledger.transaction.created', label: 'created' },
                      { value: 'ledger.transaction.updated', label: 'updated' },
                      { value: 'ledger.transaction.deleted', label: 'deleted' },
                    ]}
                    ariaLabel="Transaction event"
                    widthClassName="w-24 min-w-24"
                  />
                </>
              ) : null}
            </div>
          ) : editor.scheduleKind === 'recurring' ? (
            <div className="flex h-7 min-w-0 items-center">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-3 text-[13px] text-zinc-700">
                  <span>Starting</span>
                  <AutomationDatePicker
                    value={editor.intervalAnchorDate}
                    minimumValue={currentDateInTimezone(timezone)}
                    onChange={(intervalAnchorDate) => onChange({ intervalAnchorDate })}
                  />
                  <span>every</span>
                  <AutomationSelection
                    value={String(editor.recurrenceEvery)}
                    onChange={(every) => onChange({ recurrenceEvery: Number(every) })}
                    options={Array.from({ length: 12 }, (_, index) => ({
                      value: String(index + 1),
                      label: String(index + 1),
                    }))}
                    ariaLabel="Schedule frequency"
                    widthClassName="w-14 min-w-14"
                    contentClassName="max-h-64 w-20 min-w-20"
                  />
                  <RecurrenceSelection
                    preset={recurrence.preset}
                    daysOfWeek={editor.recurrenceDaysOfWeek}
                    onChange={(preset, recurrenceDaysOfWeek) =>
                      onChange({
                        cronExpression: cronForPreset(preset, recurrence.time),
                        recurrenceDaysOfWeek,
                      })
                    }
                  />
                  {recurrence.preset !== 'custom' ? (
                    <>
                      <span>around</span>
                      <AutomationSelection
                        value={recurrence.time}
                        onChange={(time) =>
                          onChange({
                            cronExpression: cronForPreset(
                              recurrence.preset as 'day' | 'week' | 'month',
                              time
                            ),
                          })
                        }
                        options={scheduleTimeOptions(recurrence.time)}
                        ariaLabel="Schedule time"
                        widthClassName="w-20 min-w-20"
                      />
                    </>
                  ) : null}
                </div>
              </div>
            </div>
          ) : editor.scheduleKind === 'once' ? (
            <div className="flex h-7 min-w-0 items-center">
              <div className="flex flex-wrap items-center gap-3 text-[13px] text-zinc-700">
                <span>Run</span>
                <AutomationDatePicker
                  value={onceDate}
                  minimumValue={currentDateInTimezone(timezone)}
                  ariaLabel="One-time run date"
                  onChange={(date) => onChange({ onceAt: `${date}T${onceTime}` })}
                />
                <span>at</span>
                <AutomationSelection
                  value={onceTime}
                  onChange={(time) => onChange({ onceAt: `${onceDate}T${time}` })}
                  options={scheduleTimeOptions(onceTime)}
                  ariaLabel="One-time run time"
                  widthClassName="w-20 min-w-20"
                />
              </div>
            </div>
          ) : editor.scheduleKind === 'transaction' ? (
            <div className="flex min-h-7 min-w-0 items-center">
              <TransactionTriggerFilter
                editor={editor}
                onChange={onChange}
                currencyOptions={currencyOptions}
                categories={categories}
                tagOptions={tagOptions}
              />
            </div>
          ) : (
            <div className="flex min-h-7 min-w-0 items-center">
              <div className="flex min-w-0 items-center gap-3 text-[13px] text-zinc-700">
                <AutomationSelection
                  value={editor.eventType}
                  onChange={(eventType) => onChange({ eventType })}
                  options={[
                    { value: 'ledger.transaction.created', label: 'created' },
                    { value: 'ledger.transaction.updated', label: 'updated' },
                    { value: 'ledger.transaction.deleted', label: 'deleted' },
                  ]}
                  ariaLabel="Accumulated transaction event"
                  widthClassName="w-24 min-w-24"
                />
                <AutomationSelection
                  value={editor.signalFunction}
                  onChange={(signalFunction) => onChange({ signalFunction })}
                  options={[
                    { value: 'count', label: 'count' },
                    { value: 'sum', label: 'sum' },
                  ]}
                  ariaLabel="Signal aggregation"
                  widthClassName="w-20 min-w-20"
                />
                <span>over</span>
                <AutomationSelection
                  value={String(editor.signalWindowValue)}
                  onChange={(value) => onChange({ signalWindowValue: Number(value) })}
                  options={Array.from({ length: 12 }, (_, index) => ({
                    value: String(index + 1),
                    label: String(index + 1),
                  }))}
                  ariaLabel="Signal window value"
                  widthClassName="w-14 min-w-14"
                />
                <AutomationSelection
                  value={editor.signalWindowUnit}
                  onChange={(signalWindowUnit) => onChange({ signalWindowUnit })}
                  options={[
                    { value: 'hour', label: 'hour' },
                    { value: 'day', label: 'day' },
                    { value: 'week', label: 'week' },
                  ]}
                  ariaLabel="Signal window unit"
                  widthClassName="w-20 min-w-20"
                />
                <AutomationSelection
                  value={editor.signalOperator}
                  onChange={(signalOperator) => onChange({ signalOperator })}
                  options={[
                    { value: 'gte', label: '≥' },
                    { value: 'gt', label: '>' },
                    { value: 'lte', label: '≤' },
                    { value: 'lt', label: '<' },
                    { value: 'eq', label: '=' },
                  ]}
                  ariaLabel="Signal threshold operator"
                  widthClassName="w-14 min-w-14"
                />
                <Input
                  value={editor.signalValue}
                  onChange={(event) => onChange({ signalValue: event.target.value })}
                  type="number"
                  inputMode="decimal"
                  aria-label="Signal threshold"
                  placeholder="Value"
                  className="h-7 w-24 rounded-[8px] border-zinc-200 px-2 text-[13px] shadow-none focus-visible:ring-1 focus-visible:ring-zinc-300"
                />
              </div>
            </div>
          )
        }
      />
    </div>
  )
}

function parseCronDaysOfWeek(value: string) {
  if (!value || value === '*' || value.includes('/')) return null
  const weekdays = new Set<number>()
  for (const part of value.split(',')) {
    const [startText, endText] = part.split('-')
    if (!/^\d$/.test(startText ?? '') || (endText !== undefined && !/^\d$/.test(endText))) {
      return null
    }
    const start = Number(startText)
    const end = endText === undefined ? start : Number(endText)
    if (start < 0 || start > 7 || end < 0 || end > 7 || start > end) return null
    for (let weekday = start; weekday <= end; weekday += 1) {
      weekdays.add(weekday === 7 ? 0 : weekday)
    }
  }
  return weekdays.size > 0 ? [...weekdays].sort((left, right) => left - right) : null
}

function recurrenceControls(expression: string) {
  const [minute, hour, day, month, weekday] = expression.trim().split(/\s+/)
  const validTime =
    /^\d{1,2}$/.test(minute ?? '') &&
    /^\d{1,2}$/.test(hour ?? '') &&
    Number(minute) >= 0 &&
    Number(minute) <= 59 &&
    Number(hour) >= 0 &&
    Number(hour) <= 23
  const time = validTime
    ? `${String(Number(hour)).padStart(2, '0')}:${String(Number(minute)).padStart(2, '0')}`
    : '09:00'
  const parsedDaysOfWeek =
    day === '*' && month === '*' && weekday !== '*' ? parseCronDaysOfWeek(weekday ?? '') : null
  const preset: RecurrencePreset =
    day === '*' && month === '*' && weekday === '*'
      ? 'day'
      : day === '*' && month === '*' && parsedDaysOfWeek
        ? 'week'
        : day === '1' && month === '*' && weekday === '*'
          ? 'month'
          : 'custom'
  return {
    preset,
    time,
    daysOfWeek: preset === 'week' ? parsedDaysOfWeek : null,
  }
}

function cronForPreset(preset: Exclude<RecurrencePreset, 'custom'>, time: string) {
  const [hour = '9', minute = '0'] = time.split(':')
  const dayOfMonth = preset === 'month' ? '1' : '*'
  const dayOfWeek = preset === 'week' ? '1' : '*'
  return `${Number(minute)} ${Number(hour)} ${dayOfMonth} * ${dayOfWeek}`
}

function scheduleTimeLabel(value: string) {
  const [hourText = '0', minuteText = '0'] = value.split(':')
  const hour = Number(hourText)
  const minute = Number(minuteText)
  const suffix = hour < 12 ? 'AM' : 'PM'
  const clockHour = hour % 12 || 12
  return `${clockHour}${minute === 0 ? '' : `:${String(minute).padStart(2, '0')}`}${suffix}`
}

const SCHEDULE_HOUR_OPTIONS = Array.from({ length: 24 }, (_, hour) => {
  const value = `${String(hour).padStart(2, '0')}:00`
  return { value, label: scheduleTimeLabel(value) }
})

function scheduleTimeOptions(currentValue: string) {
  if (SCHEDULE_HOUR_OPTIONS.some((option) => option.value === currentValue)) {
    return SCHEDULE_HOUR_OPTIONS
  }
  return [...SCHEDULE_HOUR_OPTIONS, { value: currentValue, label: scheduleTimeLabel(currentValue) }]
    .filter((option) => /^\d{2}:\d{2}$/.test(option.value))
    .sort((left, right) => left.value.localeCompare(right.value))
}

function scheduleFromEditor(
  editor: Pick<
    ScheduleEditorState,
    | 'scheduleKind'
    | 'onceAt'
    | 'cronExpression'
    | 'recurrenceEvery'
    | 'recurrenceDaysOfWeek'
    | 'intervalAnchorDate'
  >,
  timezone: string
): AutomationSchedule | null {
  try {
    new Intl.DateTimeFormat('en', { timeZone: timezone.trim() }).format(new Date())
  } catch {
    return null
  }
  if (editor.scheduleKind === 'once') {
    const runAt = zonedLocalDateTimeToIso(editor.onceAt, timezone.trim())
    if (!runAt || new Date(runAt).getTime() <= Date.now()) return null
    return { kind: 'once', run_at: runAt, timezone: timezone.trim() }
  }
  const recurrence = recurrenceControls(editor.cronExpression)
  if (recurrence.preset !== 'custom') {
    if (
      !Number.isInteger(editor.recurrenceEvery) ||
      editor.recurrenceEvery < 1 ||
      editor.recurrenceEvery > 12 ||
      !/^\d{4}-\d{2}-\d{2}$/.test(editor.intervalAnchorDate)
    ) {
      return null
    }
    return {
      kind: 'interval',
      every: editor.recurrenceEvery,
      unit: recurrence.preset,
      ...(recurrence.preset === 'week' && editor.recurrenceDaysOfWeek
        ? { days_of_week: normalizedWeekdays(editor.recurrenceDaysOfWeek) }
        : {}),
      local_time: recurrence.time,
      anchor_date: editor.intervalAnchorDate,
      timezone: timezone.trim(),
    }
  }
  const fields = editor.cronExpression.trim().split(/\s+/)
  if (fields.length !== 5) return null
  return {
    kind: 'cron',
    expression: editor.cronExpression.trim(),
    timezone: timezone.trim(),
  }
}

function triggerNodeFromEditor(
  editor: ScheduleEditorState,
  timezone: string
): AutomationTriggerNode | null {
  if (editor.scheduleKind === 'transaction') {
    if (!editor.eventFilterEnabled) {
      return {
        kind: 'event',
        event_type: editor.eventType,
        condition: {
          op: 'compare',
          field: 'description',
          operator: 'contains',
          value: '',
        },
        coalesce_seconds: 300,
      }
    }
    const rawValue = editor.eventValue.trim()
    if (!rawValue) return null
    const value =
      editor.eventField === 'category' && editor.eventOperator === 'in'
        ? parseCategoryEventValues(rawValue)
        : editor.eventField === 'amount'
          ? Number.isFinite(Number(rawValue))
            ? Number(rawValue)
            : null
          : rawValue
    if (value === null || (Array.isArray(value) && value.length === 0)) return null
    return {
      kind: 'event',
      event_type: editor.eventType,
      condition: {
        op: 'compare',
        field: editor.eventField,
        operator: editor.eventOperator,
        value,
      },
      coalesce_seconds: 300,
    }
  }
  if (editor.scheduleKind === 'signal') {
    const threshold = Number(editor.signalValue)
    if (
      !Number.isFinite(threshold) ||
      !Number.isInteger(editor.signalWindowValue) ||
      editor.signalWindowValue < 1 ||
      editor.signalWindowValue > 12
    ) {
      return null
    }
    const unitSeconds: Record<SignalWindowUnit, number> = {
      hour: 3_600,
      day: 86_400,
      week: 604_800,
    }
    return {
      kind: 'event',
      event_type: editor.eventType,
      condition: {
        op: 'aggregate',
        function: editor.signalFunction,
        ...(editor.signalFunction === 'sum' ? { field: 'reporting_amount' } : {}),
        window_seconds: editor.signalWindowValue * unitSeconds[editor.signalWindowUnit],
        operator: editor.signalOperator,
        value: threshold,
      },
      coalesce_seconds: 300,
    }
  }
  const schedule = scheduleFromEditor(editor, timezone)
  return schedule ? { kind: 'schedule', schedule } : null
}

/** Page-level editor used by the automation create and edit child routes. */
export function AutomationForm({ automation, saving, onCancel, onSubmit }: AutomationFormProps) {
  const profileTimezone = useProfileTimezone()
  const [form, setForm] = useState<FormState>(() => formFromAutomation(automation, profileTimezone))
  const [skillSearch, setSkillSearch] = useState('')
  const [capabilitySearch, setCapabilitySearch] = useState('')
  const skills = useAutomationSkills()
  const capabilities = useAutomationToolCapabilities()
  const categories = useCategories()
  const businessTags = useTransactionBusinessTags()

  const enabledToolNames = useMemo(() => [...new Set(form.toolNames)].sort(), [form.toolNames])

  const transactionTagOptions = useMemo(
    () =>
      resolveBusinessTagOptions(businessTags.data).map((tag) => ({
        value: tag,
        label: tag,
      })),
    [businessTags.data]
  )

  useEffect(() => {
    const nextForm = formFromAutomation(automation, profileTimezone)
    setForm(nextForm)
    setSkillSearch('')
    setCapabilitySearch('')
  }, [automation, profileTimezone])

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

  const primaryScheduleEditor: ScheduleEditorState = {
    id: 'primary',
    scheduleKind: form.scheduleKind,
    onceAt: form.onceAt,
    cronExpression: form.cronExpression,
    recurrenceEvery: form.recurrenceEvery,
    recurrenceDaysOfWeek: form.recurrenceDaysOfWeek,
    intervalAnchorDate: form.intervalAnchorDate,
    eventType: form.eventType,
    eventField: form.eventField,
    eventOperator: form.eventOperator,
    eventValue: form.eventValue,
    eventFilterEnabled: form.eventFilterEnabled,
    signalFunction: form.signalFunction,
    signalWindowValue: form.signalWindowValue,
    signalWindowUnit: form.signalWindowUnit,
    signalOperator: form.signalOperator,
    signalValue: form.signalValue,
  }
  const scheduleEditors = [primaryScheduleEditor, ...form.additionalSchedules]
  const triggerNodes =
    form.triggerMode === 'schedule'
      ? scheduleEditors.map((editor) => triggerNodeFromEditor(editor, form.timezone))
      : []
  const triggersAreValid =
    triggerNodes.length === scheduleEditors.length && triggerNodes.every((node) => node !== null)
  const triggerIsValid = form.triggerMode === 'advanced' ? automation !== null : triggersAreValid
  const canSubmit =
    Boolean(
      form.name.trim() && form.instruction.trim() && form.timezone.trim() && triggerIsValid
    ) && !saving

  const submit = async () => {
    if (!canSubmit) return
    const editorNodes = triggerNodes.filter((node): node is AutomationTriggerNode => node !== null)
    const scheduleRoot: AutomationTriggerNode | null =
      editorNodes.length === 1
        ? editorNodes[0]
        : editorNodes.length > 1
          ? form.triggerOperator === 'and'
            ? {
                op: 'and',
                children: editorNodes,
                window_seconds: 86_400,
              }
            : {
                op: 'or',
                children: editorNodes,
              }
          : null
    const triggers =
      form.triggerMode === 'advanced' && automation
        ? automation.triggers
        : scheduleRoot
          ? { version: 1 as const, root: scheduleRoot }
          : null
    if (!triggers) return
    await onSubmit({
      name: form.name.trim(),
      instruction: form.instruction.trim(),
      meta: {
        avatar: automation?.meta?.avatar ?? createAutomationAvatarDefinition(form.name.trim()),
      },
      triggers,
      execution_config: {
        options: { mode: form.modelMode },
        web_search:
          enabledToolNames.includes('web_search') || enabledToolNames.includes('x_search'),
        skill_ids: form.skillIds,
        enabled_tool_names: enabledToolNames,
      },
    })
  }

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[
          { label: 'Automations', to: '/automations', icon: WorkflowCircle06Icon },
          { label: automation ? 'Edit automation' : 'New automation' },
        ]}
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container flex min-h-full w-full flex-col overflow-x-hidden p-4 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label={automation ? 'Edit automation' : 'New automation'}
        >
          <h1 className="sr-only">{automation ? 'Edit automation' : 'New automation'}</h1>
          <div className="mx-auto w-full max-w-[760px] py-6 md:py-8">
            <div className="mb-10 flex min-w-0 items-center justify-between gap-6 px-1">
              <div className="flex min-w-0 flex-1 items-center gap-3">
                <span className="flex size-9 shrink-0 items-center justify-center rounded-[10px] bg-zinc-200/70 text-zinc-500">
                  <HugeiconsIcon icon={File02Icon} size={17} strokeWidth={1.7} aria-hidden />
                </span>
                <input
                  id="automation-name-input"
                  value={form.name}
                  onChange={(event) =>
                    setForm((current) => ({ ...current, name: event.target.value }))
                  }
                  placeholder={automation ? 'Untitled automation' : 'New automation'}
                  maxLength={160}
                  className="min-w-0 flex-1 border-0 bg-transparent p-0 text-[24px] font-semibold tracking-[-0.035em] text-zinc-950 outline-none placeholder:text-zinc-400"
                  data-testid="automation-name"
                  aria-label="Automation name"
                />
              </div>
              <ChatModelEffortPicker
                model={form.modelMode}
                onModelChange={(modelMode) => setForm((current) => ({ ...current, modelMode }))}
                ariaLabel="Select automation model"
              />
            </div>

            <div className="space-y-8">
              <div className="space-y-8">
                <section aria-labelledby="automation-instructions-heading">
                  <h3
                    id="automation-instructions-heading"
                    className="mb-3 px-1 text-[15px] font-medium tracking-[-0.02em] text-zinc-900"
                  >
                    Instructions
                  </h3>
                  <Textarea
                    id="automation-instruction-input"
                    value={form.instruction}
                    onChange={(event) =>
                      setForm((current) => ({ ...current, instruction: event.target.value }))
                    }
                    placeholder="Define how this automation should work…"
                    maxLength={12_000}
                    className="min-h-44 resize-y rounded-[16px] border-zinc-200 bg-white px-5 py-4 text-[13px] leading-6 shadow-[0_1px_2px_rgba(0,0,0,0.025)] focus-visible:ring-1 focus-visible:ring-zinc-300"
                    data-testid="automation-instruction"
                  />
                </section>

                <section aria-labelledby="automation-schedule-heading">
                  <div className="mb-3 flex items-center justify-between gap-3 px-1">
                    <h3
                      id="automation-schedule-heading"
                      className="text-[15px] font-medium tracking-[-0.02em] text-zinc-900"
                    >
                      Trigger
                    </h3>
                    {form.triggerMode === 'schedule' ? (
                      <button
                        type="button"
                        aria-label="Add trigger"
                        onClick={() =>
                          setForm((current) => ({
                            ...current,
                            additionalSchedules: [
                              ...current.additionalSchedules,
                              scheduleEditorFromSchedule(
                                null,
                                current.timezone,
                                `schedule-${Date.now()}-${current.additionalSchedules.length}`
                              ),
                            ],
                          }))
                        }
                        className="flex size-7 items-center justify-center rounded-[8px] text-zinc-500 transition-colors hover:bg-zinc-100 hover:text-zinc-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300/60"
                      >
                        <Plus className="size-4" strokeWidth={1.8} aria-hidden />
                      </button>
                    ) : null}
                  </div>
                  <div className="rounded-[16px] border border-zinc-200 bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.025)]">
                    {form.triggerMode === 'advanced' && automation ? (
                      <div
                        className="rounded-[11px] border border-zinc-200 bg-zinc-50 px-4 py-3"
                        data-testid="automation-advanced-trigger"
                      >
                        <div className="text-[12px] font-medium text-zinc-800">
                          Event or compound trigger
                        </div>
                        <p className="mt-1 text-[12px] leading-5 text-zinc-600">
                          {automation.trigger_summary}
                        </p>
                        <p className="mt-2 text-[11px] leading-4 text-zinc-400">
                          This trigger remains unchanged when other settings are saved. Use Chat to
                          change event conditions or multi-trigger logic.
                        </p>
                      </div>
                    ) : (
                      <>
                        {scheduleEditors.map((editor, index) => (
                          <div key={editor.id}>
                            {index > 0 ? (
                              <div className="my-4 flex items-center gap-3">
                                <span className="h-px flex-1 bg-zinc-200" />
                                <AutomationSelection
                                  value={form.triggerOperator}
                                  onChange={(triggerOperator) =>
                                    setForm((current) => ({ ...current, triggerOperator }))
                                  }
                                  options={[
                                    { value: 'and', label: 'AND' },
                                    { value: 'or', label: 'OR' },
                                  ]}
                                  ariaLabel="Trigger operator"
                                  widthClassName="w-auto min-w-[3.75rem]"
                                  contentClassName="w-20 min-w-20"
                                  triggerClassName="h-6 justify-center gap-1 rounded-full border-0 bg-zinc-100 px-3 text-[11px] font-medium text-zinc-600 shadow-none hover:bg-zinc-200/80 hover:text-zinc-900 focus-visible:border-0 focus-visible:ring-2 focus-visible:ring-zinc-300/60"
                                />
                                <span className="h-px flex-1 bg-zinc-200" />
                              </div>
                            ) : null}
                            <ScheduleTriggerEditor
                              editor={editor}
                              timezone={form.timezone}
                              currencyOptions={TRANSACTION_CURRENCY_OPTIONS}
                              categories={categories.data?.items ?? []}
                              tagOptions={transactionTagOptions}
                              onChange={(patch) =>
                                setForm((current) =>
                                  index === 0
                                    ? {
                                        ...current,
                                        ...patch,
                                      }
                                    : {
                                        ...current,
                                        additionalSchedules: current.additionalSchedules.map(
                                          (schedule) =>
                                            schedule.id === editor.id
                                              ? { ...schedule, ...patch }
                                              : schedule
                                        ),
                                      }
                                )
                              }
                              onRemove={
                                index === 0
                                  ? undefined
                                  : () =>
                                      setForm((current) => ({
                                        ...current,
                                        additionalSchedules: current.additionalSchedules.filter(
                                          (schedule) => schedule.id !== editor.id
                                        ),
                                      }))
                              }
                            />
                          </div>
                        ))}
                      </>
                    )}
                  </div>
                </section>
              </div>

              <aside className="space-y-8">
                <section
                  aria-labelledby="automation-capabilities-heading"
                  className="rounded-[16px] border border-zinc-200 bg-white p-5 shadow-[0_1px_2px_rgba(0,0,0,0.025)]"
                >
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
                      className="h-8 rounded-full border-zinc-200 pl-8 text-[12px] shadow-none focus-visible:ring-1 focus-visible:ring-zinc-300"
                    />
                  </div>
                  <div
                    className="max-h-72 space-y-1 overflow-y-auto pr-1"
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
                            </span>
                          </label>
                        )
                      })
                    )}
                  </div>
                </section>

                <section
                  aria-labelledby="automation-skills-heading"
                  className="rounded-[16px] border border-zinc-200 bg-white p-5 shadow-[0_1px_2px_rgba(0,0,0,0.025)]"
                >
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
                    className="max-h-72 space-y-1 overflow-y-auto pr-1"
                    data-testid="automation-skill-list"
                  >
                    {skills.isLoading ? (
                      <p className="py-4 text-center text-[11px] text-zinc-400">Loading skills…</p>
                    ) : filteredSkills.length === 0 ? (
                      <p className="py-4 text-center text-[11px] text-zinc-400">
                        No matching skills
                      </p>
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
              </aside>
            </div>
          </div>
        </main>
      </div>

      <footer className="shrink-0 border-t border-zinc-200 bg-white px-6 py-4">
        <div className="mx-auto flex w-full max-w-[760px] items-center justify-between gap-3">
          <p className="hidden text-[11px] text-zinc-400 sm:block">
            Selected capabilities define this Automation&apos;s access.
          </p>
          <div className="ml-auto flex items-center gap-2">
            <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
              Cancel
            </Button>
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
        </div>
      </footer>
    </div>
  )
}
