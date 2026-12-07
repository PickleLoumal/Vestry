import { marketActivityLabel } from './marketActivity'
import { Shimmer } from '@/components/ai-elements/shimmer'
import { modelActivityTitle, ToolActivityHost } from './ToolActivityHost'
import { analysisActivityPresentation } from './AnalysisActivity'
import { commandActivityLabel } from './CommandActivitySummary'
import { prepareNativeVqlPage } from './NativeVqlRow'
import { type ReadVqlEvidence, VqlEvidenceReader } from './vqlEvidence'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useCoordinatedDisclosure } from './ChatScrollLayoutContext'
import { CommentaryDisclosure } from './CommentaryDisclosure'
import { PluginLogo } from '@/components/plugins/PluginLogo'
import {
  ChevronRightIcon,
  CommentaryBookIcon,
  CommentaryGlobeIcon,
  CommentarySearchIcon,
  CommentaryTerminalIcon,
  CommentaryWrenchIcon,
  ContextCompactionIcon,
} from '@/components/ui/Icons'
import { pluginActivityLabel, pluginForTool } from '@/lib/pluginPresentation'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { memo, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { webActivityLabel, webToolAction } from './WebSearchActivity'
import { StreamingAgentMessage } from './StreamingAgentMessage'
import { compactionLabel, isEvidenceCheck, isPreparationActivity, workStatusLabels } from './workActivity'
import { isActivityPhaseControl, isAnalysisTool, isRenderableRunTimelineItem, legacyToolActivityDetails, toolActivityStatus } from './chatStreamUtils'
import type { RunTimelineItem, WorkActivityItem } from './types'
import { isNativeVqlTool, nativeVqlActivity, nativeVqlPresentation, vqlActivity, vqlMetricExpressions } from './vqlActivity'

type ToolItem = Extract<RunTimelineItem, { kind: 'tool' }>
type WebMember = WorkActivityItem & { activityKey: 'web_search' }
const isWebMember = (item: RunTimelineItem): item is WebMember => item.kind === 'work_activity' && item.activityKey === 'web_search'
type WorkMember = Extract<RunTimelineItem, { kind: 'tool' | 'context_compaction' }> | WebMember
type SummaryItem = Extract<RunTimelineItem, { kind: 'reasoning_summary' }>
export type RunActivityItem = Exclude<RunTimelineItem, { kind: 'commentary' | 'reasoning_summary' }>
export type RunTimelineRenderContext = {
  isActive: boolean
  timelineActive: boolean
  leadingVisual?: ReactNode
  matchingTool?: ToolItem
}
type RenderItem = (item: RunActivityItem, context: RunTimelineRenderContext) => ReactNode
export const isToolTimelineItemTerminal = (item: ToolItem): boolean =>
  toolActivityStatus(item) !== 'running'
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
      return !isToolTimelineItemTerminal(item)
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

type ActivityPhase = { id: string; running?: string; completed?: string }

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
      const args = item.details?.arguments ?? item.step.metadata?.arguments
      if (['running', 'success'].includes(toolActivityStatus(item))) {
        phase = { id: item.callId }
        if (args && typeof args === 'object' && 'running' in args && 'completed' in args &&
          typeof args.running === 'string' && typeof args.completed === 'string') {
          phase = { ...phase, running: args.running, completed: args.completed }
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
  const activeSlice = workSlices && lastMatchingIndex(workSlices, slice => slice.items.some(isActiveItem))
  return { visibleItems: result, toolsByCall, workSlices, activeSlice, phases }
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
const TOOL_ACTIONS: Record<string, { completed: string; running: string }> = {
  memories_read: { completed: 'personalized', running: 'Personalizing' },
  ledger_accounts_read: { completed: 'read accounts', running: 'Reading accounts' },
  ledger_transactions_query: { completed: 'queried transactions', running: 'Querying transactions' },
}
function ownsToolResult(item: ToolItem) {
  if (isNativeVqlTool(item.toolName) || isAnalysisTool(item)) return true
  const name = item.toolName.split('.').pop() ?? ''
  if (name === 'Skill') return false
  if (name === 'memories_read') return true
  if (name.startsWith('memories_') || pluginForTool(item.toolName) || webActionForItem(item)) return false
  const kind = (item.display ?? normalizeToolDisplay(item.step.metadata?.display))?.capability_kind
  return kind === 'read' || kind === 'search' || kind === 'command' || kind === 'analysis'
}

const activityIcons = {
  globe: CommentaryGlobeIcon, book: CommentaryBookIcon, wrench: CommentaryWrenchIcon,
  terminal: CommentaryTerminalIcon, search: CommentarySearchIcon, compaction: ContextCompactionIcon,
}
type ActivityIcon = keyof typeof activityIcons | NonNullable<ReturnType<typeof pluginForTool>>

function itemToolIcon(item: ToolItem): ActivityIcon {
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
  timelineActive,
  matchingTool,
  renderItem,
}: {
  item: RunActivityItem
  active: boolean
  timelineActive: boolean
  matchingTool?: ToolItem
  renderItem: RenderItem
}) {
  const content = renderItem(item, {
    isActive: active,
    timelineActive,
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
  fallback?: Pick<ActivityPhase, 'running' | 'completed'>
  scope?: string
}
type TranscriptRow = WorkGroup | { kind: 'item'; item: Exclude<RunTimelineItem, SummaryItem> }

function projectTranscriptRows(items: RunTimelineItem[], phases: Map<RunTimelineItem, ActivityPhase>) {
  const rows: TranscriptRow[] = []
  let group: WorkGroup | undefined
  let boundary = 'start'
  const append = (item: WorkMember | SummaryItem) => {
    const phase = phases.get(item)
    const display = item.kind === 'tool'
      ? item.display ?? normalizeToolDisplay(item.step.metadata?.display)
      : isWebMember(item) ? normalizeToolDisplay(item.metadata.display) : null
    const scope = phase || !display?.group_title ? undefined : display.group
    // Native and ordinary receipts use the same backend scope. Transient
    // thinking and compaction belong to the work already in progress.
    const changedScope = group && scope && group.scope && scope !== group.scope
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
      if (item === items.at(-1)) append(item)
      continue
    }
    const groupedWeb = isWebMember(item) && usesGroupWorkSurface(normalizeToolDisplay(item.metadata.display))
    if (item.kind === 'context_compaction' || groupedWeb || (item.kind === 'tool' && canGroupTool(item))) {
      append(item)
      continue
    }
    const start = item.kind === 'commentary' ? item.startedAtMs : null
    const after = start != null && group ? group.members.filter(tool => {
      if (tool.kind !== 'tool') return false
      const end = tool.details?.completedAtMs
      return end != null ? end > start : toolActivityStatus(tool) === 'running'
    }) : []
    if (group && after.length) {
      const moving = new Set(after)
      group.members = group.members.filter(member => !moving.has(member))
      if (!group.members.length) rows.pop()
    }
    boundary = itemKey(item)
    group = undefined
    if (item.kind === 'tool' && ownsToolResult(item) &&
      (!item.display || item.display.interaction_kind === 'none') && toolOutcome(item)?.response_action !== 'reconcile') {
      rows.push({ kind: 'work', key: boundary, members: [item], phase: phases.get(item) })
    } else rows.push({ kind: 'item', item })
    after.forEach(append)
  }
  return rows
}

function completedToolLabel(item: ToolItem) {
  const status = toolActivityStatus(item)
  const display = item.display ?? normalizeToolDisplay(item.step.metadata?.display)
  if (status === 'error') return 'Tool call failed'
  if (status === 'cancelled') return 'Tool call stopped'
  if (status !== 'success') return 'Tool outcome unknown'
  const web = webActionForItem(item)
  if (web) return web === 'open_page' ? 'Read a page' : 'Searched sources'
  const name = item.toolName.split('.').pop() ?? item.toolName
  const action = TOOL_ACTIONS[name]?.completed
  if (action) return action.charAt(0).toUpperCase() + action.slice(1)
  const plugin = pluginForTool(item.toolName)
  if (plugin) return `Used ${plugin.name}`
  switch (display?.capability_kind) {
    case 'skill': return 'Read a skill'
    case 'read': return `Read ${display.user_facing_name || name.replaceAll('_', ' ')}`
    case 'search': return 'Searched sources'
    case 'command': return 'Ran a command'
    case 'action': return 'Performed an action'
    default: return 'Called a tool'
  }
}

// Only homogeneous historical reads have a shared subject. A mixed phase gets a
// short heading; the child receipts carry every operation and its outcome.
function settledGroupLabel(items: ToolItem[], latest: string): string {
  if (items.length === 1) return latest
  if (items.every(item => toolActivityStatus(item) === 'error')) return `${items.length} tool calls failed`
  const last = items[items.length - 1]
  const display = last.display ?? normalizeToolDisplay(last.step.metadata?.display)
  if (display?.label_source === 'model' || toolActivityStatus(last) !== 'success') return latest
  if (!items.every(item => item.toolName === last.toolName && toolActivityStatus(item) === 'success')) return latest
  if (isNativeVqlTool(last.toolName)) {
    const subjects = items.flatMap(item => {
      const activity = nativeVqlActivity(item.toolName, item.details?.arguments ?? item.step.metadata?.arguments,
        item.details?.output ?? item.step.metadata?.output)
      return activity?.operation === 'query' ? activity.queries.map(query => query.subject) : []
    })
    return subjects.length && subjects.every(subject => subject === subjects[0]) ? `Queried ${subjects[0]}` : latest
  }
  return latest === 'Called a tool' ? 'Called tools' : latest
}

function presentTool(
  selected: ToolItem, active: boolean,
  read: ReadVqlEvidence | null,
  liveEvidence: MaterializedToolEvidence[],
) {
  const rawStatus = toolActivityStatus(selected)
  const running = active && rawStatus === 'running'
  const phase = rawStatus === 'running' ? active ? 'inProgress' : 'unknown'
    : rawStatus === 'success' || rawStatus === 'error' ? rawStatus : 'unknown'
  const currentAction = TOOL_ACTIONS[selected.toolName.split('.').pop() ?? selected.toolName]
  const display = selected.display ?? normalizeToolDisplay(selected.step.metadata?.display)
  const webAction = webActionForItem(selected)
  const presentation = isNativeVqlTool(selected.toolName)
    ? nativeVqlPresentation(
        selected.toolName, selected.details?.arguments ?? selected.step.metadata?.arguments,
        selected.details?.output ?? selected.step.metadata?.output ?? selected.step.metadata?.result, phase, toolOutcome(selected),
      )
    : undefined
  const prepare = presentation && phase === 'success'
    ? () => prepareNativeVqlPage(read, presentation, selected.details?.arguments ?? selected.step.metadata?.arguments, liveEvidence)
    : undefined
  const analysis = isAnalysisTool(selected) ? analysisActivityPresentation(
    selected.details ?? legacyToolActivityDetails(selected.step, selected.toolName), active,
  ) : undefined
  const domainAction = analysis && vqlActivity(analysis.output, analysis.status === 'failed' || analysis.status === 'cancelled')
  const commandLabel = analysis ? (domainAction
    || !analysis.formulaOnly
    ? commandActivityLabel({
        command: analysis.output.vql_activity ? 'command' : analysis.command, activity: domainAction,
        status: phase === 'unknown' ? 'unknown' : analysis.status, expanded: false,
      }, selected.details?.durationMs)
    : `${analysis.verb} ${analysis.name}`) : undefined
  const output = selected.details?.output ?? selected.step.metadata?.output
  const source = output && typeof output === 'object' && !Array.isArray(output) ? output as Record<string, unknown> : {}
  const name = selected.toolName.split('.').pop()
  const sourceTitle = name === 'memories_read' && typeof source.title === 'string' ? source.title :
    name === 'Skill' && typeof source.display_name === 'string' ? source.display_name : null
  const args = selected.details?.arguments ?? selected.step.metadata?.arguments
  const resource = source.resource ?? (args && typeof args === 'object' && 'resource' in args ? args.resource : null)
  const companion = name === 'Skill' && typeof resource === 'string' && resource !== 'SKILL.md' ? resource : null
  const labels = workStatusLabels()
  const readLabel = companion && phase === 'success' ? `${labels.read} ${companion}` : sourceTitle && phase === 'success' ? `${name === 'Skill' ? labels.learned : labels.read} ${sourceTitle}` : undefined
  const authored = modelActivityTitle(display, phase)
  const marketLabel = marketActivityLabel(selected.toolName, args, output, rawStatus === 'cancelled' ? rawStatus : phase, authored)
  const actionLabel = marketLabel ?? authored ?? readLabel ?? presentation?.label ?? commandLabel ??
      (running ? (webAction === 'open_page' ? 'Reading a page' : webAction === 'search' ? 'Searching sources' : currentAction?.running)
        || pluginActivityLabel(selected.toolName, rawStatus, selected.details?.arguments ?? selected.step.metadata?.arguments, selected.details?.output)
        || display?.label || display?.user_facing_name || 'Using a tool'
      : display?.label || completedToolLabel(selected))
  const icon = itemToolIcon(selected)
  const hasGenericResult = selected.details?.output != null || selected.step.metadata?.output != null
    || selected.step.metadata?.result != null || Boolean(selected.details?.summary ?? selected.step.metadata?.summary)
    || Boolean(selected.details?.error ?? selected.step.metadata?.error)
  const hasDetails = (presentation && vqlMetricExpressions(selected.details?.arguments ?? selected.step.metadata?.arguments).length > 0) || (presentation ? phase === 'error' || (presentation.items.length > 0 && !presentation.emptyInHeader)
    : analysis || hasGenericResult)
  return { label: actionLabel, icon, active: running, hasDetails, prepare, callId: selected.callId, modelTitle: Boolean(modelActivityTitle(display, phase)) }
}

type WorkRowProps = {
  group: WorkGroup
  live: boolean
  foreground?: RunTimelineItem
  renderItem: RenderItem
  liveEvidence: MaterializedToolEvidence[]
}

type ActivityHeading = {
  label: string
  source: string
  lastCall?: string
  icon?: ActivityIcon
  thinking: boolean
  active: boolean
  waiting: boolean
}

// Sample only the live caption. Membership, results, and disclosure take the
// current protocol snapshot immediately, even while a caption is in transition.
function usePresentedHeading(candidate: ActivityHeading, cadenced: boolean, betweenItems: boolean) {
  const [shown, setShown] = useState(candidate)
  const lastChange = useRef(-Infinity)
  useLayoutEffect(() => {
    if (shown === candidate) return
    // Closing a reasoning window and starting its next call are separate events.
    // A gap between them must not replay the receipt from before that window.
    if (betweenItems && shown.thinking && shown.lastCall === candidate.lastCall && !candidate.thinking) return
    const changed = shown.label !== candidate.label
    const publish = () => {
      if (changed) lastChange.current = performance.now()
      setShown(candidate)
    }
    if (!cadenced || !changed) {
      publish()
      return
    }
    let timer: number | undefined
    const schedule = () => {
      window.clearTimeout(timer)
      if (document.hidden) return
      const interval = shown.thinking ? 1000 : 3500
      const remaining = lastChange.current + interval - performance.now()
      if (remaining <= 0) publish()
      else timer = window.setTimeout(publish, remaining)
    }
    schedule()
    document.addEventListener('visibilitychange', schedule)
    return () => {
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', schedule)
    }
  }, [candidate, shown, cadenced, betweenItems])
  return shown
}

// The work group owns its history. Only the contents of its live heading follow
// the stream. A new summary must never open, close or replace the user's selection.
function WorkRow({ group, live, foreground, renderItem, liveEvidence }: WorkRowProps) {
  const { members, phase } = group
  const tools = useMemo(() => members.filter(member => member.kind === 'tool'), [members])
  const panelId = useId()
  const { read } = useContext(VqlEvidenceReader)
  const first = members[0]
  const groupTitle = phase?.completed ? phase : members.length > 1 ? group.fallback : undefined
  const reading = live && foreground?.kind === 'reasoning_summary'
  const single = members.length === 1 && (first.kind === 'context_compaction' ? !reading : !phase)
  const current = foreground && (foreground.kind === 'tool' || foreground.kind === 'context_compaction' || isWebMember(foreground)) &&
    members.includes(foreground) ? foreground : members.at(-1)
  const web = current?.kind === 'work_activity' ? current : undefined
  const compaction = current?.kind === 'context_compaction' ? current : undefined
  const selected = current?.kind === 'tool' ? current : undefined
  const tool = useMemo(() => selected && presentTool(selected, live, read, liveEvidence),
    [selected, selected?.display, selected?.details, live, read, liveEvidence])
  const waitKey = live && !foreground && tool ? tool.callId : null
  const [elapsedWait, setElapsedWait] = useState<string | null>(null)
  useEffect(() => {
    if (waitKey === null) return
    const timer = window.setTimeout(() => setElapsedWait(waitKey), 5000)
    return () => window.clearTimeout(timer)
  }, [waitKey])
  const waiting = waitKey !== null && waitKey === elapsedWait
  const lastRunning = useRef<{ id: string; label: string } | null>(null)
  useLayoutEffect(() => {
    if (tool?.active) lastRunning.current = { id: tool.callId, label: tool.label }
  }, [tool?.active, tool?.callId, tool?.label])
  const successful = tools.every(item => toolActivityStatus(item) === 'success')
  const between = live && !tool?.active && !tool?.modelTitle && successful && lastRunning.current?.id === tool?.callId
  let title = tool?.label ?? workStatusLabels().thinking
  if (!live && tool && (!groupTitle?.completed || !successful)) title = settledGroupLabel(tools, tool.label)
  if (groupTitle?.completed && !live && tool && toolActivityStatus(tools[tools.length - 1]) === 'success') title = groupTitle.completed
  else if (live && !tool?.modelTitle && tools.length === 1 && phase?.running && (successful || tool?.active)) title = phase.running
  else if (live && groupTitle?.running && !tool?.modelTitle && (successful || tool?.active)) title = groupTitle.running
  else if (between && lastRunning.current) title = lastRunning.current.label
  const thinking = reading || waiting
  if (thinking) title = workStatusLabels().thinking
  else if (web) title = web.status === 'completed' && !live && groupTitle?.completed ? groupTitle.completed
    : live && groupTitle?.running && web.status !== 'failed' ? groupTitle.running : webActivityLabel(web.details, web.status)
  else if (compaction) title = compactionLabel(compaction)
  const source = reading ? foreground.itemId : web?.itemId ?? compaction?.itemId ?? tool?.callId ?? group.key
  const active = thinking || (live && web?.status === 'started') || (live && compaction?.status === 'started') || Boolean(tool?.active)
  const icon: ActivityIcon | undefined = thinking ? undefined : web ? 'globe' : compaction ? 'compaction' : tool?.icon
  const lastCall = tool?.callId
  const candidate = useMemo(() => ({ label: title, source, lastCall, icon, thinking, active, waiting }),
    [title, source, lastCall, icon, thinking, active, waiting])
  const immediateFailure = !thinking && selected && toolActivityStatus(selected) === 'error'
  const heading = usePresentedHeading(candidate, live && !single && !compaction && !waiting && !immediateFailure,
    live && !foreground && !compaction)
  const disclosure = useCoordinatedDisclosure({
    autoExpanded: false, source: 'timeline-group', targetId: panelId, label: heading.label,
  })
  const hasDetails = first && (!single || tool?.hasDetails)
  const openedCall = useRef<string | undefined>(undefined)

  const direct = single && !reading && (first.kind !== 'tool' || !ownsToolResult(first))
  const firstActive = first === foreground
  const directContent = useMemo(() => direct ? renderItem(first, {
    isActive: firstActive, timelineActive: live, leadingVisual: first.kind === 'tool' ? <ToolIcon icon={itemToolIcon(first)} /> : undefined,
  }) : null, [direct, first, firstActive, live, renderItem])
  // Keep the same element when a standalone tool becomes a group during its entrance.
  const rowProps = {
    'data-work-entry': group.key,
    'data-spacing': 'activity',
    'data-step-call': single && first.kind === 'tool' ? first.callId : undefined,
    'data-run-timeline-item': single ? first.kind : undefined,
  }
  if (direct) return directContent == null ? null : <section {...rowProps}>{directContent}</section>

  return <section {...rowProps} className="vcw-activity-group" data-tool-activity-group={!single || undefined}>
    <button type="button" className="vcw-group-header vestry-type-normal group" aria-label={heading.label}
      role={hasDetails ? undefined : first ? 'presentation' : 'status'} disabled={!hasDetails}
      onPointerEnter={single ? tool?.prepare : undefined} onFocus={single ? tool?.prepare : undefined}
      aria-expanded={hasDetails ? disclosure.expanded : undefined} aria-controls={hasDetails ? panelId : undefined}
      onClick={() => {
        openedCall.current = single && first.kind === 'tool' && !disclosure.expanded ? first.callId : undefined
        disclosure.toggle()
      }}>
      <span className="vcw-group-summary-with-icon">
        <GroupIcon icon={heading.icon} />
        <Shimmer as="span" className="min-w-0 truncate" cadenced active={heading.active}
          activityKey={live ? heading.source : undefined} fallback={heading.waiting}>{heading.label}</Shimmer>
      </span>
      {hasDetails && <span className={`vcw-chevron${disclosure.expanded ? ' is-expanded' : ''}`} aria-hidden><ChevronRightIcon /></span>}
    </button>
    {hasDetails && <CommentaryDisclosure id={panelId} open={disclosure.expanded}
      innerClassName={single ? '' : 'vcw-activity-steps'}
      onAnimationComplete={disclosure.finishLayoutChange}>
      {members.map(member => {
        if (member.kind !== 'tool') {
          return <TimelineRow key={itemKey(member)} item={member} active={live && member.status === 'started'}
            timelineActive={live} renderItem={renderItem} />
        }
        const running = live && toolActivityStatus(member) === 'running'
        return <ToolActivityHost.Provider key={itemKey(member)} value={{
          direct: single, initiallyExpanded: openedCall.current === member.callId, timelineActive: live, foreground: running,
        }}>
          <TimelineRow item={member} active={running} timelineActive={live} renderItem={renderItem} />
        </ToolActivityHost.Provider>
      })}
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
      // An ongoing call can move across a commentary boundary. It already appeared.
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
          return <WorkRow key={row.key} group={row} live={row === lastRow && active}
            foreground={foreground} renderItem={renderItem} liveEvidence={liveEvidence} />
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
            active={item === foreground}
            timelineActive={active}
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
