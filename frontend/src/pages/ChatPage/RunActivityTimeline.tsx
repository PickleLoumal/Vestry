import { readActivityIcon } from './toolActivityDescription'
import { Shimmer } from '@/components/ai-elements/shimmer'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useCoordinatedDisclosure } from './ChatScrollLayoutContext'
import { CommentaryDisclosure } from './CommentaryDisclosure'
import { PluginLogo } from '@/components/plugins/PluginLogo'
import {
  ChevronRightIcon,
  ClockIcon,
  CommentaryBookIcon,
  CommentaryGlobeIcon,
  CommentarySearchIcon,
  CommentaryTerminalIcon,
  CommentaryWrenchIcon,
  ContextCompactionIcon,
} from '@/components/ui/Icons'
import { pluginForTool } from '@/lib/pluginPresentation'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { memo, useId, useLayoutEffect, useMemo, useRef } from 'react'
import type { ReactNode } from 'react'
import { webToolAction } from './WebSearchActivity'
import { StreamingAgentMessage } from './StreamingAgentMessage'
import { isEvidenceCheck, isPreparationActivity, workStatusLabels } from './workActivity'
import { isActivityPhaseControl, isAnalysisTool, isRenderableRunTimelineItem, toolActivityStatus } from './chatStreamUtils'
import type { RunTimelineItem, WorkActivityItem } from './types'
import { isNativeVqlTool, vqlMetricExpressions } from './vqlActivity'

type ToolItem = Extract<RunTimelineItem, { kind: 'tool' }>
type WebMember = WorkActivityItem & { activityKey: 'web_search' }
const isWebMember = (item: RunTimelineItem): item is WebMember => item.kind === 'work_activity' && item.activityKey === 'web_search'
type WorkMember = Extract<RunTimelineItem, { kind: 'tool' | 'context_compaction' }> | WebMember
type SummaryItem = Extract<RunTimelineItem, { kind: 'reasoning_summary' }>
export type RunActivityItem = Exclude<RunTimelineItem, { kind: 'commentary' | 'reasoning_summary' }>
export type RunTimelineRenderContext = {
  isActive: boolean
  leadingVisual?: ReactNode
  matchingTool?: ToolItem
}
type RenderItem = (item: RunActivityItem, context: RunTimelineRenderContext) => ReactNode
const isActiveItem = (item: RunTimelineItem): boolean => {
  switch (item.kind) {
    case 'commentary':
    case 'reasoning_summary':
      return item.completedAtMs === null
    case 'activity': {
      const status = item.step.metadata?.status
      return status === 'running' || status === 'inProgress' || status === 'started'
    }
    case 'tool':
      return toolActivityStatus(item) === 'running'
    case 'work_activity':
    case 'context_compaction':
      return item.status === 'started'
    case 'permission':
    case 'ask_question':
      return item.permission.status === 'pending'
    case 'proposal':
      return item.proposalGroup.status === 'pending'
    default:
      return false
  }
}
const itemKey = (item: RunTimelineItem): string => {
  switch (item.kind) {
    case 'tool':
    case 'permission':
    case 'ask_question':
      return `${item.kind}:${item.callId}`
    case 'proposal':
      return `proposal:${item.groupId}`
    default:
      return `${item.kind}:${item.itemId}`
  }
}

const lastMatchingIndex = <T,>(items: T[], predicate: (item: T) => boolean): number => {
  for (let index = items.length - 1; index >= 0; index--) if (predicate(items[index])) return index
  return -1
}

type ActivityPhase = { id: string; running?: string }

type WorkSlice = {
  userMessage?: Extract<RunTimelineItem, { kind: 'steering_user_message' }>
  items: RunTimelineItem[]
}

/** User input is a boundary between work that can be folded together. */
export function projectRunActivities(items: RunTimelineItem[], active = false) {
  const visible: RunTimelineItem[] = []
  const toolsByCall = new Map<string, ToolItem>()
  const permissionsByCall = new Map<string, Extract<RunTimelineItem, { kind: 'permission' }>['permission']>()
  const phases = new Map<RunTimelineItem, ActivityPhase>()
  let phase: ActivityPhase | undefined
  for (const item of items) {
    if (item.kind === 'steering_user_message') phase = undefined
    if (isActivityPhaseControl(item)) {
      const args = item.details?.arguments ?? item.step.metadata?.arguments ?? item.details?.output
      if (['running', 'success'].includes(toolActivityStatus(item))) {
        phase = { id: item.callId }
        if (args && typeof args === 'object' && 'running' in args &&
          typeof args.running === 'string') {
          phase = { ...phase, running: args.running }
        }
      }
      continue
    }
    if (item.kind === 'tool') toolsByCall.set(item.callId, item)
    if (!isRenderableRunTimelineItem(item)) continue
    if (phase) phases.set(item, phase)
    visible.push(item)
    if (item.kind === 'permission') permissionsByCall.set(item.callId, item.permission)
  }
  const result: RunTimelineItem[] = []
  let workSlices: WorkSlice[] | undefined
  let current: WorkSlice | undefined
  for (const item of visible) {
    if (item.kind === 'work_update' || (isPreparationActivity(item) && item.status !== 'failed')) continue
    if (item.kind === 'reasoning_summary' && (!active || item.completedAtMs !== null)) continue
    if (item.kind === 'permission') {
      const tool = toolsByCall.get(item.callId)
      if (tool && item.permission.status !== 'denied' && isRenderableRunTimelineItem(tool)) {
        const status = toolActivityStatus(tool)
        if (item.permission.status !== 'pending' || (status !== 'running' && status !== 'unknown')) continue
      }
    } else if (item.kind === 'tool') {
      const permission = permissionsByCall.get(item.callId)
      if (permission?.status === 'pending') {
        const status = toolActivityStatus(item)
        if (status === 'running' || status === 'unknown') continue
      }
      if (permission?.status === 'denied' && toolOutcome(item)?.error_code === 'tool_permission_denied') continue
    }
    if (item.kind === 'steering_user_message') {
      workSlices ??= [{ items: result.slice() }]
      current = { userMessage: item, items: [] }
      workSlices.push(current)
    } else current?.items.push(item)
    result.push(item)
  }
  return { visibleItems: result, toolsByCall, workSlices, phases }
}

const webActionForItem = (item: ToolItem) => webToolAction(item.toolName, item.details?.arguments ?? item.step.metadata?.arguments)

function toolOutcome(item: ToolItem): Record<string, unknown> | undefined {
  const outcome = item.details?.outcome ?? item.step.metadata?.outcome
  return outcome && typeof outcome === 'object' && !Array.isArray(outcome)
    ? outcome as Record<string, unknown> : undefined
}

function usesGroupWorkSurface(display: ReturnType<typeof normalizeToolDisplay>) {
  return display?.interaction_kind === 'none' &&
    display.activity_surface === 'work' && display.result_surface === 'work'
}

function canGroupTool(item: ToolItem) {
  const display = item.display ?? normalizeToolDisplay(item.step.metadata?.display)
  const name = item.toolName.split('.').pop()
  if (name === 'ask_user_question' || name === 'proposal') return false
  if (display && !usesGroupWorkSurface(display)) return false
  const action = toolOutcome(item)?.response_action
  if (action === 'reconcile') return false
  return !isNativeVqlTool(item.toolName) || toolActivityStatus(item) !== 'error' ||
    action === 'repair_call' || action === 'retry_runtime' || action === 'continue_without_result'
}
const activityIcons = {
  clock: ClockIcon, globe: CommentaryGlobeIcon, book: CommentaryBookIcon, wrench: CommentaryWrenchIcon,
  terminal: CommentaryTerminalIcon, search: CommentarySearchIcon, compaction: ContextCompactionIcon,
}
type ActivityIcon = keyof typeof activityIcons | NonNullable<ReturnType<typeof pluginForTool>>

function itemToolIcon(item: ToolItem): ActivityIcon {
  const readIcon = readActivityIcon(item.toolName, item.details?.arguments ?? item.step.metadata?.arguments,
    item.details?.output ?? item.step.metadata?.output ?? item.step.metadata?.result)
  if (readIcon) return readIcon
  if (webActionForItem(item) || item.toolName.split('.').pop()?.startsWith('market_')) return 'globe'
  if (isNativeVqlTool(item.toolName) && vqlMetricExpressions(item.details?.arguments ?? item.step.metadata?.arguments).length) return 'terminal'
  const plugin = pluginForTool(item.toolName)
  if (plugin) return plugin
  const kind = (item.display ?? normalizeToolDisplay(item.step.metadata?.display))?.capability_kind
  if (kind === 'command' || isAnalysisTool(item)) return 'terminal'
  if (kind === 'read' || kind === 'skill' || isNativeVqlTool(item.toolName)) return 'book'
  return kind === 'search' ? 'search' : 'wrench'
}

function ToolIcon({ icon }: { icon: ActivityIcon }) {
  if (typeof icon !== 'string') return <PluginLogo plugin={icon} size="mention" />
  const Icon = activityIcons[icon]
  return <Icon className="vcw-activity-icon" data-tool-group-child-icon="" />
}

function GroupIcon({ icon }: { icon?: ActivityIcon }) {
  const reduceMotion = useReducedMotion()
  const iconKey = typeof icon === 'string' ? icon : icon?.id
  return <span data-tool-icon-slot data-has-icon={Boolean(icon)} className="vcw-group-icon-slot">
    <AnimatePresence initial={false}>
      {icon && <motion.span key={iconKey} data-tool-icon={iconKey} className="col-start-1 row-start-1 inline-flex"
        initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
        transition={{ duration: reduceMotion ? 0 : 0.15 }}>
        <ToolIcon icon={icon} />
      </motion.span>}
    </AnimatePresence>
  </span>
}

const TimelineRow = memo(function TimelineRow({
  item,
  active,
  matchingTool,
  renderItem,
}: {
  item: RunActivityItem
  active: boolean
  matchingTool?: ToolItem
  renderItem: RenderItem
}) {
  const content = renderItem(item, {
    isActive: active,
    matchingTool,
    leadingVisual: item.kind === 'tool' ? <ToolIcon icon={itemToolIcon(item)} /> : undefined,
  })
  return content == null ? null : <div data-step-call={item.kind === 'tool' ? item.callId : undefined}
    data-work-entry={isEvidenceCheck(item) ? itemKey(item) : undefined}
    data-run-timeline-item={item.kind} data-spacing={item.kind === 'tool' || item.kind === 'context_compaction' || isEvidenceCheck(item) ? 'activity' : undefined}>{content}</div>
})

type WorkGroup = {
  kind: 'work'
  key: string
  members: WorkMember[]
  phase?: ActivityPhase
  fallback?: { running: string; completed: string }
  scope?: string
}
type TranscriptRow = WorkGroup | { kind: 'item'; item: Exclude<RunTimelineItem, SummaryItem> }

function projectTranscriptRows(items: RunTimelineItem[], phases: Map<RunTimelineItem, ActivityPhase>) {
  const rows: TranscriptRow[] = []
  let group: WorkGroup | undefined
  let boundary = 'start'
  const append = (item: WorkMember | SummaryItem) => {
    const phase = phases.get(item)
    const display = item.kind === 'reasoning_summary' ? null : memberDisplay(item)
    const scope = display?.group_title ? display.group : undefined
    // Native and ordinary receipts use the same backend scope. Transient
    // thinking and compaction belong to the work already in progress.
    const changedScope = !phase && group && scope && group.scope && scope !== group.scope
    if (!group || group.phase?.id !== phase?.id || changedScope) {
      if (changedScope) boundary = itemKey(item)
      group = { kind: 'work', key: JSON.stringify([boundary, phase?.id]), members: [], phase }
      rows.push(group)
    }
    if (scope && !group.scope) {
      group.scope = scope
      group.fallback = display?.group_title ?? undefined
    }
    if (item.kind !== 'reasoning_summary') group.members.push(item)
  }
  for (const item of items) {
    if (item.kind === 'reasoning_summary') {
      if (item === items.at(-1)) {
        // Standalone receipts own their disclosure; keep it mounted during reasoning.
        if (group && usesStandaloneReceipt(group)) {
          boundary = itemKey(item)
          group = undefined
        }
        append(item)
      }
      continue
    }
    const groupedWeb = isWebMember(item) && usesGroupWorkSurface(normalizeToolDisplay(item.metadata.display))
    if (item.kind === 'context_compaction' || groupedWeb || (item.kind === 'tool' && canGroupTool(item))) {
      append(item)
      continue
    }
    boundary = itemKey(item)
    group = undefined
    rows.push({ kind: 'item', item })
  }
  return rows
}

function isQueryOrCommand(item: WorkMember) {
  return item.kind === 'tool' && (isNativeVqlTool(item.toolName) || isAnalysisTool(item))
}

function usesStandaloneReceipt({ members, phase, fallback }: WorkGroup) {
  if (members.length !== 1) return false
  const [item] = members
  if (item.kind === 'context_compaction') return true
  return !phase && !fallback && !isQueryOrCommand(item)
}

function memberDisplay(item: WorkMember) {
  return item.kind === 'tool' ? item.display ?? normalizeToolDisplay(item.step.metadata?.display)
    : isWebMember(item) ? normalizeToolDisplay(item.metadata.display) : null
}

function activitySubject(item: WorkMember) {
  if (item.kind === 'context_compaction') return 'Context'
  if (isWebMember(item)) return 'Web research'
  const display = memberDisplay(item)
  const plugin = pluginForTool(item.toolName)
  if (plugin) return plugin.name
  if (display?.group && display.group !== 'runtime') {
    return display.group.charAt(0).toUpperCase() + display.group.slice(1).replaceAll('_', ' ')
  }
  // Saved receipts can predate display metadata.
  if (isNativeVqlTool(item.toolName)) return 'Ledger'
  if (isAnalysisTool(item)) return 'Analysis'
  if (item.toolName.startsWith('memories_')) return 'Memory'
  if (item.toolName.startsWith('automation_')) return 'Automations'
  if (item.toolName === 'view_image' || item.toolName === 'spreadsheet_read') return 'Documents'
  if (item.toolName === 'Skill' || display?.capability_kind === 'skill') return 'Skills'
  return display?.user_facing_name && display.user_facing_name !== item.toolName ? display.user_facing_name : 'Work'
}

function groupHeading(group: WorkGroup, successful: boolean) {
  if (group.fallback) return group.fallback[successful ? 'completed' : 'running']
  const subjects = new Set(group.members.map(activitySubject))
  return subjects.size === 1 ? activitySubject(group.members[0]) : 'Work'
}

type WorkRowProps = {
  group: WorkGroup
  live: boolean
  foreground?: RunTimelineItem
  renderItem: RenderItem
}

function WorkRow({ group, live, foreground, renderItem }: WorkRowProps) {
  const { members, phase } = group
  const panelId = useId()
  const first = members[0]
  const standalone = usesStandaloneReceipt(group)
  const running = members.some(isActiveItem)
  const reading = !running && foreground?.kind === 'reasoning_summary'
  const current = members[lastMatchingIndex(members, isActiveItem)] ?? members.at(-1)
  const icon = reading || !current ? undefined : current.kind === 'tool' ? itemToolIcon(current)
    : current.kind === 'context_compaction' ? 'compaction' : 'globe'
  const successful = members.every(item => item.kind === 'tool'
    ? toolActivityStatus(item) === 'success' : item.status === 'completed')
  const title = reading || !first ? workStatusLabels().thinking : phase?.running ?? groupHeading(group, successful)
  const disclosure = useCoordinatedDisclosure({
    autoExpanded: live && members.some(isQueryOrCommand),
    source: 'timeline-group', targetId: panelId, label: title,
  })
  const standaloneActive = live && Boolean(first && isActiveItem(first))
  const content = useMemo(() => standalone ? renderItem(first, {
    isActive: standaloneActive, leadingVisual: first.kind === 'tool' ? <ToolIcon icon={itemToolIcon(first)} /> : undefined,
  }) : null, [standalone, first, standaloneActive, renderItem])
  if (standalone) return content == null ? null : <section data-work-entry={group.key} data-spacing="activity"
    data-step-call={first.kind === 'tool' ? first.callId : undefined} data-run-timeline-item={first.kind}>{content}</section>

  return <section data-work-entry={group.key} data-spacing="activity" className="vcw-activity-group"
    data-tool-activity-group={first ? true : undefined}>
    <button type="button" className="vcw-group-header vestry-type-normal group" aria-label={title}
      role={first ? undefined : 'status'} disabled={!first}
      aria-expanded={first ? disclosure.expanded : undefined} aria-controls={first ? panelId : undefined}
      onClick={disclosure.toggle}>
      <span className="vcw-group-summary-with-icon">
        <GroupIcon icon={icon} />
        <Shimmer as="span" className="min-w-0 truncate" cadenced active={live && (reading || running)}
          activityKey={title}>{title}</Shimmer>
      </span>
      {first && <span className={`vcw-chevron${disclosure.expanded ? ' is-expanded' : ''}`} aria-hidden><ChevronRightIcon /></span>}
    </button>
    {first && <CommentaryDisclosure id={panelId} open={disclosure.expanded} innerClassName="vcw-activity-steps"
      onAnimationComplete={disclosure.finishLayoutChange}>
      {members.map(member => <TimelineRow key={itemKey(member)} item={member}
        active={live && isActiveItem(member)} renderItem={renderItem} />)}
    </CommentaryDisclosure>}
  </section>
}

const EMPTY_EVIDENCE: MaterializedToolEvidence[] = []

export const RunActivityTimeline = memo(function RunActivityTimeline({
  items,
  projection,
  visibleItems: selectedItems,
  messageScopeId,
  renderItem,
  active = false,
  liveEvidence = EMPTY_EVIDENCE,
}: {
  items: RunTimelineItem[]
  projection?: ReturnType<typeof projectRunActivities>
  visibleItems?: RunTimelineItem[]
  messageScopeId: string
  renderItem: RenderItem
  active?: boolean
  liveEvidence?: MaterializedToolEvidence[]
}) {
  const projected = useMemo(() => projection ?? projectRunActivities(items, active), [projection, items, active])
  const visibleItems = selectedItems ?? projected.visibleItems
  const tail = visibleItems.at(-1)
  const foreground = active ? visibleItems[lastMatchingIndex(visibleItems, (item) =>
    isActiveItem(item) && (item === tail || (item.kind !== 'commentary' && item.kind !== 'reasoning_summary'))
  )] : undefined
  const rows = useMemo(() => projectTranscriptRows(visibleItems, projected.phases), [visibleItems, projected.phases])
  const lastRow = rows.at(-1)
  const root = useRef<HTMLDivElement>(null)
  const previous = useRef<{
    scope: string
    entries: Set<string>
    calls: typeof projected.toolsByCall
  } | undefined>(undefined)
  useLayoutEffect(() => {
    const prior = previous.current?.scope === messageScopeId ? previous.current : undefined
    const calls = projected.toolsByCall
    const entries = new Set<string>()
    const newEntries = new Set<string>()
    for (const row of rows) {
      if (row.kind === 'item' && row.item.kind !== 'commentary' && !isEvidenceCheck(row.item)) continue
      const id = row.kind === 'work' ? row.key : itemKey(row.item)
      entries.add(id)
      if (!active || prior?.entries.has(id)) continue
      const first = row.kind === 'work' ? row.members[0] : undefined
      if (first?.kind === 'tool' && prior?.calls.has(first.callId)) continue
      if (prior || (row === lastRow && (foreground || row.kind === 'item'))) newEntries.add(id)
    }
    previous.current = { scope: messageScopeId, entries, calls }
    if (!active || !root.current) return
    if (newEntries.size) {
      for (const node of root.current.children) {
        const id = node.getAttribute('data-work-entry')
        if (id !== null && newEntries.has(id)) node.setAttribute('data-work-enter', '')
      }
    }
    const added = new Set<string>()
    for (const [id, item] of calls) {
      if (prior ? !prior.calls.has(id) : toolActivityStatus(item) === 'running') added.add(id)
    }
    if (!added.size) return
    // Actual call insertion owns the entrance. Opening history or updating a receipt
    // doesn't introduce a call ID and therefore cannot start another animation.
    for (const row of root.current.querySelectorAll<HTMLElement>(
      ':scope > [data-step-call]:not([data-work-entry]), .vcw-activity-steps > [data-step-call]'
    )) {
      if (added.has(row.dataset.stepCall!) && !row.closest('[inert]')) row.classList.add('vcw-step-enter')
    }
  }, [active, projected.toolsByCall, rows, lastRow, foreground, messageScopeId])
  if (!visibleItems.length) return null
  return (
    <div
      className="vcw-turn-stack max-w-5xl"
      ref={root}
      data-run-activity-timeline
      data-message-scope-id={messageScopeId}
    >
      {rows.map(row => {
        if (row.kind === 'work') {
          return <WorkRow key={row.key} group={row} live={active}
            foreground={row === lastRow ? foreground : undefined} renderItem={renderItem} />
        }
        const item = row.item
        if (item.kind === 'commentary')
          return (
            <div key={itemKey(item)} data-work-entry={itemKey(item)} data-run-timeline-item="commentary">
              <StreamingAgentMessage
                markdown={item.text}
                isStreaming={item === foreground}
                liveEvidence={liveEvidence}
              />
            </div>
          )
        return (
          <TimelineRow
            key={itemKey(item)}
            item={item}
            active={active && isActiveItem(item)}
            renderItem={renderItem}
            matchingTool={
              item.kind === 'permission' || item.kind === 'ask_question'
                ? projected.toolsByCall.get(item.callId)
                : undefined
            }
          />
        )
      })}
    </div>
  )
})
