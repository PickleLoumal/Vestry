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
  return generated && [name, display?.user_facing_name].includes(generated[2]) ? undefined : value
}

export function toolActivityLabel(name: string | null, display: NormalizedToolDisplay | null | undefined,
  phase: ToolActivityDetails['status'] | undefined, fallback?: string) {
  if (!name && fallback) return fallback
  if (phase === 'unknown') return 'Tool outcome unknown'
  const authored = meaningfulToolLabel(display?.label, name, display)
  if (authored) return authored
  const subject = display?.user_facing_name
  if (display && subject && subject !== name) return `${structuredToolVerb(display, phase === 'inProgress')} ${subject}`
  const previous = meaningfulToolLabel(fallback, name, display)
  if (previous) return previous
  return (phase === 'error' ? 'Tool call failed'
    : phase === 'success' ? 'Completed work' : phase === 'inProgress' ? 'Working' : 'Tool outcome unknown')
}

const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
const text = (value: unknown) => typeof value === 'string' ? value : ''

export function documentActivity(name: string | null, args: unknown, output: unknown, phase: ToolActivityDetails['status'] | undefined) {
  if (name !== 'view_image' && name !== 'spreadsheet_read') return undefined
  const input = record(args), result = record(output), image = record(result.image)
  const isImage = name === 'view_image'
  const file = text(image.name ?? result.name) || text(input.path).split('/').pop() || text(input.source_id ?? result.source_id ?? image.source_id)
  const area = [result.sheet ?? input.sheet, result.range ?? input.range].filter(Boolean).join('!')
  const target = [file, area].filter(Boolean).join(' · ') || (isImage ? 'image' : 'workbook')
  const labels = workStatusLabels()
  const operation = result.action ?? input.action
  const verb = operation === 'search' ? labels.document.search : operation === 'inspect' ? labels.document.inspect : [labels.reading, labels.read]
  const label = phase === 'success' ? `${verb[1]} ${target}` : phase === 'inProgress' ? `${verb[0]} ${target}`
    : `${target} · ${phase === 'error' ? labels.market.error : labels.market.unknown}`
  const sheets = operation === 'inspect' && Array.isArray(result.sheets) ? result.sheets.map(s => text(record(s).name)).join(', ') : ''
  const location = text(input.path) || file
  const detail = [location, area, sheets, text(input.query), image.width && image.height ? `${image.width} × ${image.height}` : ''].filter(Boolean).join(' · ')
  return { label, detail, image, file }
}
