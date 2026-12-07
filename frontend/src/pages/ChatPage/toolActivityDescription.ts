import { modelActivityTitle } from './ToolActivityHost'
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
  if (phase === 'unknown') return 'Tool outcome unknown'
  const authored = staleModelTitle ? undefined : meaningfulToolLabel(display?.label, name, display)
  if (authored) return authored
  const subject = display?.user_facing_name
  if (display && subject && subject !== 'Tool' && subject !== name) return `${structuredToolVerb(display, phase === 'inProgress')} ${subject}`
  if (previous) return previous
  return (phase === 'error' ? 'Tool call failed'
    : phase === 'success' ? 'Completed work' : phase === 'inProgress' ? 'Working' : 'Tool outcome unknown')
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
  const verb = phase === 'error' ? labels.readFailed : phase === 'unknown' ? labels.market.unknown
    : companion ? (phase === 'inProgress' ? labels.reading : labels.read)
    : phase === 'inProgress' ? labels.learning : labels.learned
  return { id, resource, title, verb, label: `${verb} ${title}` }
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
    : `${target} · ${phase === 'error' ? labels.market.error : labels.market.unknown}`
  const sheets = operation === 'inspect' && Array.isArray(result.sheets) ? result.sheets.map(s => text(record(s).name)).join(', ') : ''
  const path = text(input.path)
  const location = path && path.split('/').pop() === file ? path : file
  const cellCount = typeof result.cell_count === 'number' ? result.cell_count : Array.isArray(result.cells) ? result.cells.length : undefined
  const matches = operation === 'search' && cellCount !== undefined ? labels.matches(cellCount, result.truncated === true) : ''
  const detail = [location, area, sheets, text(result.query ?? input.query), matches, image.width && image.height ? `${image.width} × ${image.height}` : ''].filter(Boolean).join(' · ')
  return { label, detail, image, file }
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

function automationQueryActivity(name: string | null, args: unknown, output: unknown,
  phase?: ToolActivityDetails['status']) {
  if (name !== 'automation_query') return undefined
  const input = record(args), result = record(output)
  const key = automationQueryKey(input, result)
  const search = key === 'list' || key === 'capabilities' || key === 'skills'
  const labels = workStatusLabels()
  const subject = key ? labels.automation[key] : labels.automation.list
  const target = text(record(result.automation).name) || text(input.query)
  const title = target ? `${subject} · ${target}` : subject
  const [running, completed] = search ? labels.document.search : [labels.reading, labels.read]
  const label = phase === 'success' ? `${completed} ${title}` : phase === 'inProgress' ? `${running} ${title}`
    : `${title} · ${phase === 'error' ? labels.market.error : labels.market.unknown}`
  const rows = result.automations ?? result.items ?? result.runs
  const lines = Array.isArray(rows) ? rows.map(row => {
    const item = record(row)
    return text(item.display_name ?? item.name) || [item.status, item.created_at ?? item.id].filter(Boolean).join(' · ')
  }).filter(Boolean) : []
  if (Array.isArray(rows) && typeof result.total === 'number') lines.unshift(`${rows.length} / ${result.total}`)
  if (key === 'get') {
    const config = record(result.automation)
    lines.push(text(config.name))
    const tools = record(config.execution_config).enabled_tool_names
    if (Array.isArray(tools)) lines.push(...tools.map(text))
  }
  if (key === 'memory') lines.push(text(result.content))
  return { label, detail: lines.filter(Boolean).join('\n') }
}

/** A recorded read has the same subject and disclosure in a group or a standalone row. */
export function readActivity(name: string | null, args: unknown, output: unknown, phase?: ToolActivityDetails['status'], summary?: string | null) {
  const activity = documentActivity(name, args, output, phase) ?? automationQueryActivity(name, args, output, phase)
  if (!activity) return undefined
  if (phase === 'error') {
    const error = text(record(output).message) || text(record(output).error) || meaningfulToolLabel(summary, name)
    if (error) return { ...activity, detail: [activity.detail, error].filter(Boolean).join(' · ') }
  }
  return activity
}

/** The receipt owns terminal facts in every presentation of this call. */
export function describeActivity(name: string | null, args: unknown, output: unknown,
  phase: ToolActivityDetails['status'], display: NormalizedToolDisplay | null | undefined,
  details?: ToolActivityDetails | null, cancelled = false) {
  const runningTitle = modelActivityTitle(display, phase)
  const read = readActivity(name, args, output, phase, details?.summary)
  const label = marketActivityLabel(name ?? undefined, args, output, cancelled ? 'cancelled' : phase, runningTitle)
    ?? runningTitle ?? read?.label
  const hasReadDetails = Boolean(read?.detail || display?.artifact_ref || details?.artifacts?.length)
  return { read, label, runningTitle, hasReadDetails }
}
