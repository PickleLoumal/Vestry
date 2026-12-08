import { getActiveProfileTimezone } from '@/shared/profileTimezone'
import { humanizeToolName } from '@/features/automations/capabilityName'
import { marketActivityLabel } from './marketActivity'
import type { NormalizedToolDisplay } from '@/shared/api/streaming'
import type { ToolActivityDetails } from './types'
import { workStatusLabels } from './workActivity'

const structuredToolVerb = (display: NormalizedToolDisplay, isActive = false): string => {
  if (display.interaction_kind === 'permission') {
    if (display.state === 'allow' || display.state === 'success') return 'Authorized'
    if (display.state === 'deny' || display.state === 'error') return 'Denied'
    if (display.state === 'passthrough') return 'Bypassed'
    return 'Authorizing'
  }
  if (isActive || display.state === 'running') {
    switch (display.capability_kind) {
      case 'skill':
        return 'Learning'
      case 'read':
        return 'Reading'
      case 'search':
        return 'Searching'
      case 'command':
      case 'action':
        return 'Running'
      case 'analysis':
        return 'Loading'
    }
  }
  if (display.state === 'success') {
    switch (display.capability_kind) {
      case 'skill':
        return 'Learned'
      case 'read':
        return 'Read'
      case 'search':
        return 'Searched'
      case 'command':
        return 'Ran'
      case 'analysis':
        return 'Loaded'
      case 'action':
        return 'Completed'
    }
  }
  if (display.state === 'error') return 'Failed'
  if (display.state === 'pending' || display.state === 'ask') return 'Approval'
  if (display.state === 'allow') return 'Approved'
  if (display.state === 'deny') return 'Denied'
  if (display.state === 'passthrough') return 'Bypassed'
  const unreachableState: never = display.state
  return unreachableState
}

export function meaningfulToolLabel(label: string | null | undefined, name: string | null, display?: NormalizedToolDisplay | null) {
  const value = label?.trim()
  if (!value || value === name || value === 'Tool completed') return undefined
  const generated = /^(Calling|Running|Executing|Executed|Completed|Failed) (.+)$/.exec(value)
  return generated && ([name, display?.user_facing_name].includes(generated[2]) || (!name && /^[a-z]+(?:_[a-z0-9]+)+$/.test(generated[2]))) ? undefined : value
}

export function toolActivityLabel(name: string | null, display: NormalizedToolDisplay | null | undefined,
  phase: ToolActivityDetails['status'] | undefined, fallback?: string) {
  const staleModelTitle = display?.label_source === 'model' && phase !== 'inProgress'
  const previous = staleModelTitle ? undefined : meaningfulToolLabel(fallback, name, display)
  if (!name && previous) return previous
  if (phase === 'unknown') return display?.action_label ?? display?.user_facing_name ?? (name ? humanizeToolName(name) : 'Work')
  const authored = staleModelTitle ? undefined : meaningfulToolLabel(display?.label, name, display)
  if (authored) return authored
  const subject = display?.user_facing_name
  if (display && subject && subject !== 'Tool' && subject !== name) return `${structuredToolVerb(display, phase === 'inProgress')} ${subject}`
  if (previous) return previous
  return (phase === 'error' ? 'Tool call failed'
    : phase === 'success' ? 'Completed work' : phase === 'inProgress' ? 'Working' : 'Work')
}

const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
const text = (value: unknown) => typeof value === 'string' ? value : ''

export function skillReadDescription(args: unknown, output: unknown, phase: ToolActivityDetails['status'], displayName?: string | null) {
  const input = record(args), result = record(output)
  const id = text(result.skill_id) || text(input.skill)
  const resource = text(result.resource) || text(input.resource) || 'SKILL.md'
  const companion = resource !== 'SKILL.md'
  const title = companion ? resource : text(result.display_name) || displayName || id || 'Skill'
  const labels = workStatusLabels()
  const verb = phase === 'error' ? labels.readFailed : phase === 'unknown' ? ''
    : companion ? (phase === 'inProgress' ? labels.reading : labels.read)
    : phase === 'inProgress' ? labels.learning : labels.learned
  return { id, resource, title, verb, label: [verb, title].filter(Boolean).join(' ') }
}

export type StandardToolTableCell = {
  value: number | string | null
  currency?: string | null
  format?: 'money' | 'state' | 'percent' | 'text' | 'evidence' | 'attachment'
  href?: string
}

export type StandardToolTableData = {
  ariaLabel: string
  caption?: string
  emptyMessage?: string
  columns: Array<{ key: string; label: string; align?: 'left' | 'right' }>
  rows: Array<{ key: string; cells: Record<string, StandardToolTableCell> }>
}

type ReceiptCell = string | number | undefined

// Omit columns the receipt did not supply. An explicitly empty collection still has a result.
function receiptTable(ariaLabel: string, headings: string[], records: ReceiptCell[][],
  caption?: string, attachmentColumn?: number): StandardToolTableData {
  const columns = headings.map((label, index) => ({key: String(index), label, index})).filter(
    column => records.length === 0 || records.some(row => row[column.index] != null && row[column.index] !== '')
  )
  const rows = records.map((values, index) => {
    const cells: Record<string, StandardToolTableCell> = {}
    for (const column of columns) {
      cells[column.key] = {
        value: values[column.index] === '' ? null : values[column.index] ?? null,
        format: column.index === attachmentColumn ? 'attachment' : 'text',
      }
    }
    return { key: String(index), cells }
  })
  return { ariaLabel, caption, emptyMessage: workStatusLabels().table.empty, columns, rows }
}

function displayTime(value: unknown) {
  const iso = text(value)
  if (!iso) return undefined
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString(navigator.language, {dateStyle: 'medium', timeStyle: 'short', timeZone: getActiveProfileTimezone()})
}

function documentActivity(name: string | null, args: unknown, output: unknown, phase: ToolActivityDetails['status'] | undefined) {
  if (name !== 'view_image' && name !== 'spreadsheet_read') return undefined
  const input = record(args), result = record(output), image = record(result.image)
  const isImage = name === 'view_image'
  const file = text(image.name ?? result.name) || text(input.path).split('/').pop() || text(input.source_id ?? result.source_id ?? image.source_id)
  const operation = result.action ?? input.action
  const area = isImage || operation === 'inspect' ? '' : [result.sheet ?? input.sheet, result.range ?? input.range].filter(Boolean).join('!')
  const target = [file, area].filter(Boolean).join(' · ') || (isImage ? 'image' : 'workbook')
  const labels = workStatusLabels()
  const verb = operation === 'search' ? labels.document.search : operation === 'inspect' ? labels.document.inspect : [labels.reading, labels.read]
  const label = phase === 'success' ? `${verb[1]} ${target}` : phase === 'inProgress' ? `${verb[0]} ${target}`
    : phase === 'error' ? `${target} · ${labels.market.error}` : target
  const h = labels.table
  const path = text(input.path)
  const location = path && path.split('/').pop() === file ? path : file
  const cellCount = typeof result.cell_count === 'number' ? result.cell_count : Array.isArray(result.cells) ? result.cells.length : undefined
  let table: StandardToolTableData | undefined
  if (isImage && location) {
    table = receiptTable(h.file, [h.file, h.dimensions], [[location, image.width && image.height ? `${image.width} × ${image.height}` : undefined]], undefined, 0)
  } else if (Array.isArray(result.sheets) && operation === 'inspect') {
    table = receiptTable(h.sheet, [h.sheet, h.rows, h.columns], result.sheets.map(sheet => {
      const s = record(sheet)
      return [text(s.name), typeof s.rows === 'number' ? s.rows : undefined, typeof s.columns === 'number' ? s.columns : undefined]
    }))
  } else if (!isImage && (area || location || cellCount !== undefined)) {
    table = receiptTable(h.sheet, [h.file, h.sheet, h.range, h.query, h.result], [[location, text(result.sheet ?? input.sheet),
      text(result.range ?? input.range), text(result.query ?? input.query),
      operation === 'search' && cellCount !== undefined ? labels.matches(cellCount, result.truncated === true) : undefined]])
  }
  return { label, table, image: isImage ? { metadata: image, file } : undefined }
}

const automationQueryIcons = {
  list: 'search', capabilities: 'search', skills: 'search',
  get: 'book', memory: 'book', runs: 'clock',
} as const

/** Older query receipts predate the action field. Use recorded arguments or result shape. */
function automationQueryKey(input: Record<string, unknown>, result: Record<string, unknown>) {
  const action = text(result.action ?? input.action)
  if (action) {
    if (action === 'search') return 'list'
    return Object.hasOwn(automationQueryIcons, action) ? action as keyof typeof automationQueryIcons : undefined
  }
  if ('automation' in result) return 'get'
  if ('automations' in result) return 'list'
  if ('runs' in result) return 'runs'
  if ('content' in result) return 'memory'
  const first = record(Array.isArray(result.items) ? result.items[0] : undefined)
  if ('capability_kind' in first) return 'capabilities'
  if ('id' in first) return 'skills'
}

export function readActivityIcon(name: string, args: unknown, output: unknown) {
  if (name === 'view_image' || name === 'spreadsheet_read') return 'book'
  if (name !== 'automation_query') return undefined
  const key = automationQueryKey(record(args), record(output))
  return key ? automationQueryIcons[key] : 'book'
}

function automationActivity(name: string | null, args: unknown, output: unknown, phase?: ToolActivityDetails['status']) {
  if (name !== 'automation_query' && name !== 'automation_manage' && name !== 'automation_finalize') return
  const input = record(args), result = record(output)
  const config = record(result.automation)
  const labels = workStatusLabels(), h = labels.table
  const key = automationQueryKey(input, result)
  const subject = key ? labels.automation[key] : labels.automation.list
  const target = text(config.name) || text(input.query)
  const title = target ? `${subject} · ${target}` : subject
  const search = key === 'list' || key === 'capabilities' || key === 'skills'
  const [running, completed] = search ? labels.document.search : [labels.reading, labels.read]
  const state = (value: unknown) => labels.states[text(value) as keyof typeof labels.states] ?? humanizeToolName(text(value))
  let label: string | undefined
  if (name === 'automation_query') {
    if (phase === 'success') label = `${completed} ${title}`
    else if (phase === 'inProgress') label = `${running} ${title}`
    else label = phase === 'error' ? `${title} · ${labels.market.error}` : title
  } else if (phase === 'success') {
    const action = name === 'automation_finalize' ? 'finalize' : result.run ? 'run_now' : text(input.action)
    const description = labels.automationChanges[action as keyof typeof labels.automationChanges]
    const target = result.run ? state(record(result.run).status) : text(config.name)
    label = description ? [description, target].filter(Boolean).join(' · ') : text(result.summary) || undefined
  }
  let table: StandardToolTableData | undefined
  const paged = result.automations ?? result.items ?? result.runs
  const entries = Array.isArray(paged) ? paged.map(record) : result.run ? [record(result.run)] : undefined
  const caption = entries && typeof result.total === 'number' && entries.length < result.total ? h.page(entries.length, result.total) : undefined
  if (entries) {
    if (key === 'runs' || result.run) {
      table = receiptTable(labels.automation.runs, [h.status, h.time, h.run, h.error], entries.map(run =>
        [state(run.status), displayTime(run.created_at), run.created_at ? undefined : text(run.id), text(run.error)]), caption)
    } else if (key === 'list') {
      table = receiptTable(subject, [h.name, h.status, h.next], entries.map(item =>
        [text(item.name), state(item.status), displayTime(item.next_run_at)]), caption)
    } else {
      table = receiptTable(subject, [h.name, h.description], entries.map(item =>
        [text(item.display_name) || (key === 'capabilities' && text(item.name).includes('_') ? humanizeToolName(text(item.name)) : text(item.name)) || text(item.id), text(item.description)]), caption)
    }
  } else if (result.automation) {
    const execution = record(config.execution_config)
    const fields = [[h.status, state(config.status)], [h.next, displayTime(config.next_run_at)], [h.instruction, text(config.instruction)],
      [h.model, text(execution.model)], [h.tools, Array.isArray(execution.enabled_tool_names) ? execution.enabled_tool_names.map(v => humanizeToolName(text(v))).join('\n') : ''],
      [h.skills, Array.isArray(execution.skill_ids) ? execution.skill_ids.map(v => humanizeToolName(text(v))).join('\n') : '']]
      .filter(([, value]) => value)
    if (fields.length) table = receiptTable(subject, [h.field, h.value], fields)
  } else if (typeof result.content === 'string') {
    table = receiptTable(labels.automation.memory, [h.content], result.content ? [[result.content]] : [])
  } else if (result.finalization) {
    const publication = record(result.finalization)
    table = receiptTable(h.result, [h.name, h.description], [[text(publication.title), text(publication.summary)]])
  }
  return { label, table }
}

type ReceiptActivity = {
  label?: string
  table?: StandardToolTableData
  image?: { metadata: Record<string, unknown>; file: string }
}

/** Live calls and saved receipts use the same projection. */
function readActivity(name: string | null, args: unknown, output: unknown, phase: ToolActivityDetails['status'], details?: ToolActivityDetails | null): ReceiptActivity | undefined {
  const activity = documentActivity(name, args, output, phase) ?? automationActivity(name, args, output, phase)
  if (!activity) return
  if (phase === 'error') {
    const error = text(record(output).message) || text(record(output).error) || text(record(details?.error).message)
      || text(details?.error) || meaningfulToolLabel(details?.summary, name)
    if (error) {
      const field = workStatusLabels().table.error
      return { ...activity, table: receiptTable(field, [field], [[error]]) }
    }
  }
  return activity
}

/** The receipt owns terminal facts in every presentation of this call. */
export function describeActivity(name: string | null, args: unknown, output: unknown,
  phase: ToolActivityDetails['status'], display: NormalizedToolDisplay | null | undefined,
  details?: ToolActivityDetails | null, cancelled = false) {
  const action = display?.action_label ?? undefined
  const read = display?.interaction_kind === 'permission' ? undefined : readActivity(name, args, output, phase, details)
  const label = marketActivityLabel(name ?? undefined, args, output, cancelled ? 'cancelled' : phase, action)
    ?? (action && (cancelled || phase === 'error'
      ? `${action} · ${workStatusLabels().market[cancelled ? 'cancelled' : 'error']}` : action)) ?? read?.label
  const hasReadDetails = Boolean(read?.table || display?.artifact_ref || details?.artifacts?.length)
  return { read, label, hasReadDetails }
}
