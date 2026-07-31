import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { CategoryTreeBranch } from '@/components/common/CategoryTreeBranch'
import { CategoryPicker } from '@/components/transactions/CategoryPicker'
import { TransactionFilterChipShell } from '@/components/transactions/TransactionFilterChips'
import {
  resolveBusinessTagOptions,
  useTransactionBusinessTags,
} from '@/components/transactions/useTransactionBusinessTags'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { Calendar } from '@/components/ui/calendar'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Textarea } from '@/components/ui/textarea'
import {
  VestryItemAlignedSelection,
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuOption,
  VestrySelectionMenuSearchInput,
  vestrySelectionMenuShellClassName,
} from '@/components/ui/vestry-selection-menu'
import { workspaceAccountFormSelectTriggerClassName } from '@/components/ui/workspace-form-dialog'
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
  Edit01Icon,
  FilterMailIcon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { ChevronDown, ChevronLeft, ChevronRight, Loader2, Plus, Undo2, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { type MonthCaptionProps, useDayPicker } from 'react-day-picker'
import { toast } from 'sonner'
import { improveAutomationInstruction } from './api'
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

type TransactionFilterState = {
  id: string
  eventField: TransactionConditionField
  eventOperator: TransactionConditionOperator
  eventValue: string
}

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

function transactionFilterFromCondition(
  condition: AutomationEventCondition,
  id: string
): TransactionFilterState | null {
  if (condition.op !== 'compare') return null
  const eventField = String(condition.field) as TransactionConditionField
  const eventOperator = String(condition.operator) as TransactionConditionOperator
  if (
    !['description', 'transaction_type', 'amount', 'category', 'currency', 'tags'].includes(
      eventField
    ) ||
    !['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'contains', 'in'].includes(eventOperator) ||
    (eventField === 'category' && !['eq', 'in'].includes(eventOperator))
  ) {
    return null
  }
  const categoryValues =
    eventField === 'category'
      ? Array.isArray(condition.value)
        ? condition.value.filter(
            (item): item is string => typeof item === 'string' && item.trim().length > 0
          )
        : typeof condition.value === 'string' && condition.value.trim()
          ? [condition.value]
          : []
      : []
  return {
    id,
    eventField,
    eventOperator: eventField === 'category' ? 'in' : eventOperator,
    eventValue:
      eventField === 'category'
        ? serializeCategoryEventValues(categoryValues)
        : String(condition.value ?? ''),
  }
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
  additionalEventFilters: TransactionFilterState[]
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
  additionalEventFilters: TransactionFilterState[]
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
    additionalEventFilters: [],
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
  if (condition.op === 'compare' || condition.op === 'and') {
    const filterConditions =
      condition.op === 'and' && Array.isArray(condition.children) ? condition.children : [condition]
    const filters = filterConditions.map((item, index) =>
      item && typeof item === 'object'
        ? transactionFilterFromCondition(
            item as AutomationEventCondition,
            index === 0 ? 'primary-filter' : `filter-${index}`
          )
        : null
    )
    if (filters.length === 0 || filters.some((filter) => filter === null)) return null
    const [primaryFilter, ...additionalEventFilters] = filters as TransactionFilterState[]
    return {
      ...editor,
      scheduleKind: 'transaction',
      eventType,
      eventField: primaryFilter.eventField,
      eventOperator: primaryFilter.eventOperator,
      eventValue: primaryFilter.eventValue,
      eventFilterEnabled: !(
        filters.length === 1 &&
        primaryFilter.eventField === 'description' &&
        primaryFilter.eventOperator === 'contains' &&
        primaryFilter.eventValue === ''
      ),
      additionalEventFilters,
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
    displayIndex: DisplayIndex,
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
    additionalEventFilters: primaryEditor.additionalEventFilters,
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

type AutomationMultiSelectionOption = {
  value: string
  label: string
  badge?: string
  disabled?: boolean
  ariaLabel: string
}

function AutomationMultiSelection({
  selectedValues,
  options,
  search,
  onSearchChange,
  onToggle,
  placeholder,
  searchPlaceholder,
  emptyText,
  ariaLabel,
  loading = false,
  error = false,
  onRetry,
}: {
  selectedValues: string[]
  options: AutomationMultiSelectionOption[]
  search: string
  onSearchChange: (value: string) => void
  onToggle: (value: string, selected: boolean) => void
  placeholder: string
  searchPlaceholder: string
  emptyText: string
  ariaLabel: string
  loading?: boolean
  error?: boolean
  onRetry?: () => void
}) {
  const [open, setOpen] = useState(false)
  const contentId = `${ariaLabel.toLowerCase().replaceAll(' ', '-')}-menu`
  const selectedCount = selectedValues.length
  const orderedOptions = useMemo(
    () =>
      [...options].sort(
        (left, right) =>
          Number(selectedValues.includes(right.value)) - Number(selectedValues.includes(left.value))
      ),
    [options, selectedValues]
  )

  return (
    <Popover
      open={open}
      onOpenChange={(nextOpen) => {
        setOpen(nextOpen)
        if (!nextOpen) onSearchChange('')
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          // biome-ignore lint/a11y/useSemanticElements: multi-select popover follows the ARIA combobox button pattern.
          role="combobox"
          aria-expanded={open}
          aria-controls={contentId}
          aria-label={ariaLabel}
          className={cn(
            workspaceAccountFormSelectTriggerClassName,
            'flex h-11 w-full items-center justify-between gap-3 rounded-[14px] border-zinc-200 bg-white px-4 text-left text-[13px] shadow-[0_1px_2px_rgba(0,0,0,0.025)] transition-colors hover:bg-zinc-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300/60'
          )}
        >
          <span className={cn('min-w-0 truncate', selectedCount === 0 && 'text-zinc-400')}>
            {selectedCount === 0 ? placeholder : `${selectedCount} selected`}
          </span>
          <ChevronDown className="size-3.5 shrink-0 text-zinc-400" aria-hidden />
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        id={contentId}
        align="start"
        side="bottom"
        sideOffset={6}
        className="w-[var(--radix-popover-trigger-width)] min-w-[260px] overflow-hidden pt-1 pb-1"
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
      >
        <div className="flex max-h-[min(22rem,var(--radix-popover-content-available-height,22rem))] flex-col">
          <VestrySelectionMenuSearchInput
            autoFocus
            value={search}
            onChange={(event) => onSearchChange(event.target.value)}
            placeholder={searchPlaceholder}
            aria-label={searchPlaceholder}
          />
          <div className="-mx-3 min-h-0 flex-1 touch-pan-y overflow-y-auto overscroll-contain px-1 scrollbar-hide">
            {loading ? (
              <p className="px-2 py-3 text-[12px] text-zinc-400">Loading…</p>
            ) : error ? (
              <div className="px-2 py-3">
                <p className="text-[12px] text-red-600">Could not load options.</p>
                {onRetry ? (
                  <button
                    type="button"
                    className="mt-1 text-[11px] font-medium text-zinc-600 hover:text-zinc-950"
                    onClick={onRetry}
                  >
                    Try again
                  </button>
                ) : null}
              </div>
            ) : orderedOptions.length === 0 ? (
              <p className="px-2 py-3 text-[12px] text-zinc-400">{emptyText}</p>
            ) : (
              orderedOptions.map((option) => {
                const selected = selectedValues.includes(option.value)
                return (
                  <VestrySelectionMenuOption
                    key={option.value}
                    className="mx-0 w-full"
                    label={option.label}
                    value={option.badge}
                    selected={selected}
                    disabled={option.disabled}
                    aria-label={option.ariaLabel}
                    onSelect={() => onToggle(option.value, !selected)}
                  />
                )
              })
            )}
          </div>
        </div>
      </VestrySelectionMenuContent>
    </Popover>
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
  triggerClassName,
}: {
  value: T
  options: AutomationSelectionOption<T>[]
  onChange: (value: T) => void
  ariaLabel: string
  edge?: 'start' | 'mid'
  contentClassName?: string
  triggerClassName?: string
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
            edge !== 'start' && 'border-l border-zinc-200/90',
            triggerClassName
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

const TRANSACTION_FILTER_FIELD_OPTIONS: AutomationSelectionOption<TransactionConditionField>[] = [
  { value: 'description', label: 'Description' },
  { value: 'transaction_type', label: 'Type' },
  { value: 'amount', label: 'Amount' },
  { value: 'category', label: 'Category' },
  { value: 'currency', label: 'Currency' },
  { value: 'tags', label: 'Tag' },
]

function createTransactionFilter(
  eventField: TransactionConditionField,
  id: string,
  currencyOptions: AutomationSelectionOption<string>[],
  categories: CategoryRecord[],
  tagOptions: AutomationSelectionOption<string>[]
): TransactionFilterState {
  const eventValue =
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
  return {
    id,
    eventField,
    eventOperator:
      eventField === 'category'
        ? 'in'
        : eventField === 'description' || eventField === 'tags'
          ? 'contains'
          : 'eq',
    eventValue,
  }
}

function TransactionFilterChip({
  filter,
  onChange,
  onRemove,
  currencyOptions,
  categories,
  tagOptions,
}: {
  filter: TransactionFilterState
  onChange: (patch: Partial<TransactionFilterState>) => void
  onRemove: () => void
  currencyOptions: AutomationSelectionOption<string>[]
  categories: CategoryRecord[]
  tagOptions: AutomationSelectionOption<string>[]
}) {
  const operatorOptions: AutomationSelectionOption<TransactionConditionOperator>[] =
    filter.eventField === 'category'
      ? [{ value: 'in', label: 'is' }]
      : filter.eventField === 'amount'
        ? [
            { value: 'gte', label: 'is at least' },
            { value: 'gt', label: 'is greater than' },
            { value: 'lte', label: 'is at most' },
            { value: 'lt', label: 'is less than' },
            { value: 'eq', label: 'is' },
            { value: 'ne', label: 'is not' },
          ]
        : filter.eventField === 'description' || filter.eventField === 'tags'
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
    filter.eventField === 'currency'
      ? currencyOptions
      : filter.eventField === 'tags'
        ? tagOptions
        : null
  const selectedCategoryPaths =
    filter.eventField === 'category' ? parseCategoryEventValues(filter.eventValue) : []
  const selectedCategories = categories.filter(
    (category) =>
      category.is_leaf && selectedCategoryPaths.includes(category.full_path || category.name)
  )
  const selectedCategoryIds = selectedCategories.map((category) => category.id)

  const chooseField = (eventField: TransactionConditionField) => {
    onChange(
      createTransactionFilter(eventField, filter.id, currencyOptions, categories, tagOptions)
    )
  }

  return (
    <TransactionFilterChipShell className="h-7 max-w-full rounded-[10px]">
      <TransactionFilterMenu
        value={filter.eventField}
        options={TRANSACTION_FILTER_FIELD_OPTIONS}
        onChange={chooseField}
        ariaLabel="Transaction filter field"
        edge="start"
      />
      <TransactionFilterMenu
        value={filter.eventOperator}
        options={operatorOptions}
        onChange={(eventOperator) => onChange({ eventOperator })}
        ariaLabel="Transaction filter operator"
        triggerClassName="text-zinc-400 hover:text-zinc-600"
      />
      {filter.eventField === 'transaction_type' ? (
        <TransactionFilterMenu
          value={filter.eventValue || 'expense'}
          options={[
            { value: 'expense', label: 'Expense' },
            { value: 'income', label: 'Income' },
            { value: 'transfer', label: 'Transfer' },
          ]}
          onChange={(eventValue) => onChange({ eventValue })}
          ariaLabel="Transaction type"
        />
      ) : filter.eventField === 'category' ? (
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
          value={filter.eventValue}
          options={selectedValueOptions}
          onChange={(eventValue) => onChange({ eventValue })}
          ariaLabel={`Transaction ${filter.eventField} value`}
          contentClassName="max-h-72 w-56 overflow-y-auto"
        />
      ) : (
        <input
          value={filter.eventValue}
          onChange={(event) => onChange({ eventValue: event.target.value })}
          type={filter.eventField === 'amount' ? 'number' : 'text'}
          inputMode={filter.eventField === 'amount' ? 'decimal' : undefined}
          aria-label="Transaction filter value"
          placeholder="Value"
          size={Math.max(5, Math.min(filter.eventValue.length || 5, 24))}
          className="h-full min-w-16 max-w-48 border-0 border-l border-zinc-200/90 bg-transparent px-2 pb-px text-[13px] font-medium leading-4 text-zinc-800 outline-none placeholder:text-zinc-400"
        />
      )}
      <button
        type="button"
        onClick={onRemove}
        aria-label="Remove transaction filter"
        className="inline-flex h-full shrink-0 items-center border-l border-zinc-200/90 px-2 text-zinc-400 transition-colors hover:bg-zinc-50 hover:text-zinc-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-300"
      >
        <HugeiconsIcon icon={Cancel01Icon} size={12} strokeWidth={1.9} aria-hidden />
      </button>
    </TransactionFilterChipShell>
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
  const filters: TransactionFilterState[] = editor.eventFilterEnabled
    ? [
        {
          id: 'primary-filter',
          eventField: editor.eventField,
          eventOperator: editor.eventOperator,
          eventValue: editor.eventValue,
        },
        ...editor.additionalEventFilters,
      ]
    : []

  const addFilter = (eventField: TransactionConditionField) => {
    const filter = createTransactionFilter(
      eventField,
      `filter-${Date.now()}-${editor.additionalEventFilters.length}`,
      currencyOptions,
      categories,
      tagOptions
    )
    if (!editor.eventFilterEnabled) {
      onChange({
        eventFilterEnabled: true,
        eventField: filter.eventField,
        eventOperator: filter.eventOperator,
        eventValue: filter.eventValue,
      })
    } else {
      onChange({
        additionalEventFilters: [...editor.additionalEventFilters, filter],
      })
    }
    setAddFilterOpen(false)
  }

  const updateFilter = (filterId: string, patch: Partial<TransactionFilterState>) => {
    if (filterId === 'primary-filter') {
      onChange({
        ...(patch.eventField ? { eventField: patch.eventField } : {}),
        ...(patch.eventOperator ? { eventOperator: patch.eventOperator } : {}),
        ...(patch.eventValue !== undefined ? { eventValue: patch.eventValue } : {}),
      })
      return
    }
    onChange({
      additionalEventFilters: editor.additionalEventFilters.map((filter) =>
        filter.id === filterId ? { ...filter, ...patch } : filter
      ),
    })
  }

  const removeFilter = (filterId: string) => {
    if (filterId !== 'primary-filter') {
      onChange({
        additionalEventFilters: editor.additionalEventFilters.filter(
          (filter) => filter.id !== filterId
        ),
      })
      return
    }
    const [nextPrimary, ...remainingFilters] = editor.additionalEventFilters
    if (!nextPrimary) {
      onChange({
        eventFilterEnabled: false,
        eventValue: '',
        additionalEventFilters: [],
      })
      return
    }
    onChange({
      eventField: nextPrimary.eventField,
      eventOperator: nextPrimary.eventOperator,
      eventValue: nextPrimary.eventValue,
      additionalEventFilters: remainingFilters,
    })
  }

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      {filters.map((filter) => (
        <TransactionFilterChip
          key={filter.id}
          filter={filter}
          onChange={(patch) => updateFilter(filter.id, patch)}
          onRemove={() => removeFilter(filter.id)}
          currencyOptions={currencyOptions}
          categories={categories}
          tagOptions={tagOptions}
        />
      ))}
      {filters.length < 16 ? (
        <Popover open={addFilterOpen} onOpenChange={setAddFilterOpen}>
          <PopoverTrigger asChild>
            <button
              type="button"
              aria-label="Add transaction filter"
              className={cn(
                'inline-flex h-7 shrink-0 items-center justify-center text-[13px] font-medium text-zinc-500 transition-colors hover:text-zinc-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300/60',
                filters.length === 0
                  ? 'gap-2 rounded-full border border-zinc-200 bg-white px-3 hover:bg-zinc-50'
                  : 'w-7 rounded-[8px] hover:bg-zinc-100'
              )}
            >
              {filters.length === 0 ? (
                <HugeiconsIcon icon={FilterMailIcon} size={14} strokeWidth={1.8} aria-hidden />
              ) : (
                <Plus className="size-4" strokeWidth={1.8} aria-hidden />
              )}
              {filters.length === 0 ? 'Add filter' : null}
            </button>
          </PopoverTrigger>
          <VestrySelectionMenuContent align="start" sideOffset={6} className="w-40 pt-1 pb-1">
            {TRANSACTION_FILTER_FIELD_OPTIONS.map((option) => (
              <VestrySelectionMenuOption
                key={option.value}
                label={option.label}
                selected={false}
                showCheck={false}
                onSelect={() => addFilter(option.value)}
              />
            ))}
          </VestrySelectionMenuContent>
        </Popover>
      ) : null}
    </div>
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
              <div className="flex min-w-0 flex-wrap items-center gap-3 text-[13px] text-zinc-700">
                <span className="shrink-0 text-zinc-500">Run when</span>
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
                    {
                      value: 'hour',
                      label: editor.signalWindowValue === 1 ? 'hour' : 'hours',
                    },
                    {
                      value: 'day',
                      label: editor.signalWindowValue === 1 ? 'day' : 'days',
                    },
                    {
                      value: 'week',
                      label: editor.signalWindowValue === 1 ? 'week' : 'weeks',
                    },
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
    const filters: TransactionFilterState[] = [
      {
        id: 'primary-filter',
        eventField: editor.eventField,
        eventOperator: editor.eventOperator,
        eventValue: editor.eventValue,
      },
      ...editor.additionalEventFilters,
    ]
    const conditions = filters.map((filter) => {
      const rawValue = filter.eventValue.trim()
      if (!rawValue) return null
      const value =
        filter.eventField === 'category' && filter.eventOperator === 'in'
          ? parseCategoryEventValues(rawValue)
          : filter.eventField === 'amount'
            ? Number.isFinite(Number(rawValue))
              ? Number(rawValue)
              : null
            : rawValue
      if (value === null || (Array.isArray(value) && value.length === 0)) return null
      return {
        op: 'compare',
        field: filter.eventField,
        operator: filter.eventOperator,
        value,
      }
    })
    if (conditions.some((condition) => condition === null)) return null
    return {
      kind: 'event',
      event_type: editor.eventType,
      condition:
        conditions.length === 1
          ? conditions[0]!
          : {
              op: 'and',
              children: conditions,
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
  const [improvingInstruction, setImprovingInstruction] = useState(false)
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
    additionalEventFilters: form.additionalEventFilters,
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

  const improveInstruction = async () => {
    const instruction = form.instruction.trim()
    if (!instruction || improvingInstruction) return
    setImprovingInstruction(true)
    try {
      const improved = await improveAutomationInstruction({
        instruction,
        model_mode: form.modelMode,
        enabled_tool_names: enabledToolNames,
        skill_ids: form.skillIds,
      })
      setForm((current) => ({ ...current, instruction: improved }))
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : 'Unable to improve the Automation instruction'
      )
    } finally {
      setImprovingInstruction(false)
    }
  }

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
                <span className="flex size-9 shrink-0 items-center justify-center rounded-[10px] bg-zinc-100/80 text-zinc-400">
                  <HugeiconsIcon
                    icon={WorkflowCircle06Icon}
                    size={17}
                    strokeWidth={1.7}
                    aria-hidden
                  />
                </span>
                <input
                  id="automation-name-input"
                  value={form.name}
                  onChange={(event) =>
                    setForm((current) => ({ ...current, name: event.target.value }))
                  }
                  placeholder={automation ? 'Untitled automation' : 'New automation'}
                  maxLength={160}
                  className="min-w-0 flex-1 border-0 bg-transparent p-0 text-[24px] font-semibold tracking-[-0.035em] text-zinc-950 outline-none placeholder:tracking-[-0.025em] placeholder:text-zinc-400"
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
                  <div className="mb-3 flex items-center justify-between gap-3 px-1">
                    <h3
                      id="automation-instructions-heading"
                      className="text-[15px] font-medium tracking-[-0.02em] text-zinc-900"
                    >
                      Instructions
                    </h3>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => void improveInstruction()}
                      disabled={!form.instruction.trim() || improvingInstruction}
                      aria-busy={improvingInstruction}
                      className="h-7 rounded-full border-zinc-200 bg-white px-2.5 text-[11px] font-medium leading-none tracking-[-0.01em] text-zinc-700 shadow-[0_1px_2px_rgba(0,0,0,0.035)] hover:bg-zinc-50"
                    >
                      {improvingInstruction ? (
                        <Loader2 className="size-3.5 animate-spin" aria-hidden />
                      ) : (
                        <HugeiconsIcon icon={Edit01Icon} size={13} strokeWidth={1.7} aria-hidden />
                      )}
                      <span className="relative -top-px">Improve for you</span>
                    </Button>
                  </div>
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
                                  widthClassName="w-auto min-w-[3.25rem]"
                                  contentClassName="w-20 min-w-20 [&_[role=option]]:text-[11px]"
                                  triggerClassName="h-6 justify-center gap-1 rounded-full border-0 bg-zinc-100 px-2.5 text-[11px] font-medium text-zinc-600 shadow-none hover:bg-zinc-200/80 hover:text-zinc-900 focus-visible:border-0 focus-visible:ring-2 focus-visible:ring-zinc-300/60"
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
                <section aria-labelledby="automation-capabilities-heading">
                  <h3
                    id="automation-capabilities-heading"
                    className="mb-3 px-1 text-[15px] font-medium tracking-[-0.02em] text-zinc-900"
                  >
                    Capabilities
                  </h3>
                  <AutomationMultiSelection
                    selectedValues={form.toolNames}
                    options={filteredCapabilities.map((capability) => ({
                      value: capability.name,
                      label: capability.display_name,
                      badge: suggestedToolNames.has(capability.name) ? 'Suggested' : undefined,
                      disabled:
                        !capability.is_executable && !form.toolNames.includes(capability.name),
                      ariaLabel: `Enable ${capability.display_name}`,
                    }))}
                    search={capabilitySearch}
                    onSearchChange={setCapabilitySearch}
                    onToggle={(name, selected) =>
                      setForm((current) => ({
                        ...current,
                        toolNames: selected
                          ? [...current.toolNames, name]
                          : current.toolNames.filter((toolName) => toolName !== name),
                      }))
                    }
                    placeholder="Select capabilities"
                    searchPlaceholder="Find a capability"
                    emptyText="No matching capabilities"
                    ariaLabel="Select automation capabilities"
                    loading={capabilities.isLoading}
                    error={Boolean(capabilities.error)}
                    onRetry={() => void capabilities.refetch()}
                  />
                </section>

                <section aria-labelledby="automation-skills-heading">
                  <h3
                    id="automation-skills-heading"
                    className="mb-3 px-1 text-[15px] font-medium tracking-[-0.02em] text-zinc-900"
                  >
                    Skills
                  </h3>
                  <AutomationMultiSelection
                    selectedValues={form.skillIds}
                    options={filteredSkills.map((skill) => ({
                      value: skill.id,
                      label: skill.display_name,
                      ariaLabel: `Use ${skill.display_name}`,
                    }))}
                    search={skillSearch}
                    onSearchChange={setSkillSearch}
                    onToggle={(id, selected) =>
                      setForm((current) => ({
                        ...current,
                        skillIds: selected
                          ? [...current.skillIds, id]
                          : current.skillIds.filter((skillId) => skillId !== id),
                      }))
                    }
                    placeholder="Select skills"
                    searchPlaceholder="Find a skill"
                    emptyText="No matching skills"
                    ariaLabel="Select automation skills"
                    loading={skills.isLoading}
                    error={Boolean(skills.error)}
                    onRetry={() => void skills.refetch()}
                  />
                </section>
              </aside>

              <div className="flex items-center justify-end gap-2 px-1 pt-1">
                <Button type="button" variant="outline" size="sm" onClick={onCancel}>
                  Cancel
                </Button>
                <Button
                  type="button"
                  size="sm"
                  onClick={() => void submit()}
                  disabled={!canSubmit}
                  data-testid="automation-save"
                >
                  {saving ? 'Saving…' : 'Confirm'}
                </Button>
              </div>
            </div>
          </div>
        </main>
      </div>
    </div>
  )
}
