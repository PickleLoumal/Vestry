import { Shimmer } from '@/components/ai-elements/shimmer'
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
} from '@/components/ui/Icons'
import { pluginActivityLabel, pluginForTool } from '@/lib/pluginPresentation'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { memo, useId, useMemo } from 'react'
import type { ReactNode } from 'react'
import { webToolAction } from './WebSearchActivity'
import { StreamingAgentMessage } from './StreamingAgentMessage'
import { isAnalysisTool, isRenderableRunTimelineItem, toolActivityStatus } from './chatStreamUtils'
import type { RunTimelineItem } from './types'
import { nativeVqlActivity, vqlActivity, vqlGroupTarget, type VqlActivity } from './vqlActivity'

type ToolItem = Extract<RunTimelineItem, { kind: 'tool' }>
type NonCommentaryItem = Exclude<RunTimelineItem, { kind: 'commentary' }>
export type RunTimelineRenderContext = {
  isActive: boolean
  timelineActive: boolean
  leadingVisual?: ReactNode
  matchingTool?: ToolItem
}
type RenderItem = (item: NonCommentaryItem, context: RunTimelineRenderContext) => ReactNode
export const isToolTimelineItemTerminal = (item: ToolItem): boolean =>
  toolActivityStatus(item) !== 'running'
const isActiveItem = (item: RunTimelineItem): boolean => {
  switch (item.kind) {
    case 'tool':
      return !isToolTimelineItemTerminal(item)
    case 'thinking':
      return item.completedAtMs === null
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
export const hasActiveRunTimelineCandidate = (items: RunTimelineItem[]): boolean =>
  items.some((item) => isRenderableRunTimelineItem(item) && isActiveItem(item))

const PREPARATION = new Set([
  'preparing',
  'reviewing_context',
  'matching_capabilities',
  'assembling_context',
  'starting_analysis',
  'preparing_verification',
])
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

/** Scheduler batches are execution metadata, not user-facing task groups. */
function visibleItemsFor(items: RunTimelineItem[], active: boolean): RunTimelineItem[] {
  const visible = items.filter((item) => isRenderableRunTimelineItem(item, active))
  const toolsByCall = new Map(
    visible.flatMap((item) => (item.kind === 'tool' ? [[item.callId, item] as const] : []))
  )
  const result: RunTimelineItem[] = []
  const lastPreparation = lastMatchingIndex(
    visible,
    (item) =>
      item.kind === 'work_activity' &&
      PREPARATION.has(item.activityKey) &&
      item.status === 'started'
  )
  for (const [index, item] of visible.entries()) {
    if (
      item.kind === 'work_activity' &&
      PREPARATION.has(item.activityKey) &&
      item.status !== 'failed'
    ) {
      if (
        !active ||
        index !== lastPreparation ||
        visible
          .slice(index + 1)
          .some((later) => later.kind !== 'work_update' && later.kind !== 'work_activity')
      )
        continue
    }
    if (item.kind === 'permission') {
      const tool = toolsByCall.get(item.callId)
      if (tool && (item.permission.status !== 'pending' || isToolTimelineItemTerminal(tool)))
        continue
    }
    result.push(item)
  }
  return result
}

const webActionForItem = (item: ToolItem) => webToolAction(item.toolName, item.details?.arguments ?? item.step.metadata?.arguments)
const TOOL_ACTIONS: Record<string, { completed: string; running: string }> = {
  memories_read: { completed: 'personalized', running: 'Personalizing' },
  ledger_accounts_read: { completed: 'read accounts', running: 'Reading accounts' },
  ledger_transactions_query: { completed: 'queried transactions', running: 'Querying transactions' },
}
const ToolIcon = ({ item }: { item: ToolItem }) => {
  if (webActionForItem(item)) return <CommentaryGlobeIcon className="vcw-activity-icon" />
  const plugin = pluginForTool(item.toolName)
  if (plugin) return <PluginLogo plugin={plugin} size="mention" />
  const display = item.display ?? normalizeToolDisplay(item.step.metadata?.display)
  const Icon =
    display?.capability_kind === 'command' || isAnalysisTool(item)
      ? CommentaryTerminalIcon
      : display?.capability_kind === 'search'
        ? CommentarySearchIcon
        : display?.capability_kind === 'read' || display?.capability_kind === 'skill'
          ? CommentaryBookIcon
          : CommentaryWrenchIcon
  return <Icon className="vcw-activity-icon" data-tool-group-child-icon="" />
}

const TimelineRow = memo(function TimelineRow({
  item,
  active,
  timelineActive,
  matchingTool,
  renderItem,
}: {
  item: NonCommentaryItem
  active: boolean
  timelineActive: boolean
  matchingTool?: ToolItem
  renderItem: RenderItem
}) {
  const content = renderItem(item, {
    isActive: active,
    timelineActive,
    matchingTool,
    leadingVisual: item.kind === 'tool' ? <ToolIcon item={item} /> : undefined,
  })
  return content == null ? null : <div data-run-timeline-item={item.kind}>{content}</div>
})

type ActivitySegment =
  | { kind: 'item'; item: RunTimelineItem }
  | { kind: 'tools'; items: ToolItem[] }
function activitySegments(items: RunTimelineItem[]): ActivitySegment[] {
  const segments: ActivitySegment[] = []
  for (const item of items) {
    // Group adjacent calls; each row owns its actual result details.
    if (item.kind === 'tool') {
      const previous = segments[segments.length - 1]
      if (previous?.kind === 'tools') previous.items.push(item)
      else segments.push({ kind: 'tools', items: [item] })
    } else segments.push({ kind: 'item', item })
  }
  return segments
}
function completedActivityLabel(items: ToolItem[]) {
  const actions = new Map<string, number>()
  const vqlGroups = new Map<string, VqlActivity[]>()
  for (const item of items) {
    const analysis = isAnalysisTool(item)
    const status = toolActivityStatus(item)
    const interrupted = status === 'error' || status === 'cancelled'
    const vql = (status === 'success' && nativeVqlActivity(item.toolName, item.details?.arguments ?? item.step.metadata?.arguments)) || (analysis && (status === 'success' || interrupted)
      ? vqlActivity(item.details?.output, interrupted) : null)
    if (vql) {
      const key = `vql:${vql.operation}`
      const group = vqlGroups.get(key) ?? []
      group.push(vql)
      vqlGroups.set(key, group)
      actions.set(key, group.length)
      if (!interrupted) continue
    }
    if (status !== 'success') {
      let action: string = status
      if (analysis && (vql || item.details?.status === 'success')) {
        if (status === 'error') action = 'failed-command'
        if (status === 'cancelled') action = 'stopped-command'
      }
      actions.set(action, (actions.get(action) ?? 0) + 1)
      continue
    }
    const webAction = webActionForItem(item)
    if (webAction) {
      actions.set(webAction, (actions.get(webAction) ?? 0) + 1)
      continue
    }
    const toolName = item.toolName.split('.').pop() ?? item.toolName
    if (Object.hasOwn(TOOL_ACTIONS, toolName)) {
      actions.set(`named:${toolName}`, 1)
      continue
    }
    const plugin = pluginForTool(item.toolName)
    if (plugin) {
      actions.set(`plugin:${plugin.name}`, 1)
      continue
    }
    const display = item.display ?? normalizeToolDisplay(item.step.metadata?.display)
    const kind = display?.capability_kind
    const action =
      kind === 'command' || analysis
        ? 'command'
        : kind === 'read'
          ? `read:${display?.user_facing_name || toolName.replaceAll('_', ' ')}`
          : kind === 'skill'
            ? 'skill'
            : kind === 'search'
              ? 'search'
              : kind === 'action'
                ? 'action'
                : 'tool'
    actions.set(action, (actions.get(action) ?? 0) + 1)
  }
  const parts = [...actions].map(([action, count]) => {
    if (action.startsWith('named:')) return TOOL_ACTIONS[action.slice(6)].completed
    if (action.startsWith('read:')) return `read ${action.slice(5)}`
    if (action.startsWith('plugin:')) return `used ${action.slice('plugin:'.length)}`
    const vqlGroup = vqlGroups.get(action)
    if (vqlGroup) return `${vqlGroup[0].completed.toLowerCase()} ${vqlGroupTarget(vqlGroup)}`
    switch (action) {
      case 'unknown':
        return count === 1 ? 'command result unavailable' : `${count} command results unavailable`
      case 'error':
      case 'cancelled':
      case 'running':
        return `${count} tool ${count === 1 ? 'call' : 'calls'} ${action === 'error' ? 'failed' : action}`
      case 'failed-command':
        return count === 1 ? 'command failed' : `${count} commands failed`
      case 'stopped-command':
        return count === 1 ? 'command stopped' : `${count} commands stopped`
      case 'command':
        return count === 1 ? 'ran a command' : 'ran commands'
      case 'skill':
        return count === 1 ? 'read a skill' : 'read skills'
      case 'open_page':
        return count === 1 ? 'read a page' : 'read pages'
      case 'search':
        return 'searched sources'
      case 'action':
        return 'performed actions'
      default:
        return count === 1 ? 'called a tool' : 'called tools'
    }
  })
  return parts.map((label, index) =>
    index === 0 ? label.charAt(0).toUpperCase() + label.slice(1) : label
  ).join(', ')
}
function ToolActivities({
  items,
  active,
  foreground,
  renderItem,
}: {
  items: ToolItem[]
  active: boolean
  foreground: RunTimelineItem | undefined
  renderItem: RenderItem
}) {
  const panelId = useId()
  const running = active && items.some((item) => !isToolTimelineItemTerminal(item))
  const failed = items.some((item) => ['error', 'cancelled'].includes(toolActivityStatus(item)))
  const current = items.find((item) => item === foreground)
  const currentAction = current ? TOOL_ACTIONS[current.toolName.split('.').pop() ?? current.toolName] : undefined
  const display = current?.display ?? normalizeToolDisplay(current?.step.metadata?.display)
  const webAction = current && webActionForItem(current)
  const native = current && nativeVqlActivity(current.toolName, current.details?.arguments ?? current.step.metadata?.arguments)
  const label = running && current
    ? (native ? `${native.running} ${native.target}` : undefined) || (webAction === 'open_page' ? 'Reading a page' : webAction === 'search' ? 'Searching sources' : currentAction?.running) || pluginActivityLabel(current.toolName, toolActivityStatus(current),
        current.details?.arguments ?? current.step.metadata?.arguments, current.details?.output)
      || display?.label || current.step.action
    : completedActivityLabel(items)
  const plugin = pluginForTool(items[0].toolName)
  const sharedPlugin = plugin && items.every(item => pluginForTool(item.toolName)?.id === plugin.id)
    ? plugin : null
  const disclosure = useCoordinatedDisclosure({
    autoExpanded: running || failed,
    source: 'timeline-group',
    targetId: panelId,
    label,
    timelineKind: 'tool_group',
  })
  // A single call stays direct, with the same owner when the next activity arrives.
  if (items.length === 1)
    return (
      <TimelineRow
        item={items[0]}
        active={items[0] === foreground}
        timelineActive={active}
        renderItem={renderItem}
      />
    )
  return (
    <section className="vcw-activity-group" data-tool-activity-group>
      <button
        type="button"
        className="vcw-group-header vestry-type-normal group"
        aria-label={label}
        aria-expanded={disclosure.expanded}
        aria-controls={panelId}
        onClick={disclosure.toggle}
      >
        <span className="vcw-group-summary-with-icon">
          {sharedPlugin
            ? <PluginLogo plugin={sharedPlugin} size="mention" />
            : items.every(webActionForItem)
            ? <CommentaryGlobeIcon className="vcw-activity-icon" />
            : <CommentaryWrenchIcon className="vcw-activity-icon" />}
          {running && current ? (
            <Shimmer as="span" className="min-w-0 truncate" cadenced textSwapOnChange={false}>
              {label}
            </Shimmer>
          ) : (
            <span className="min-w-0 truncate">
              {label}
            </span>
          )}
        </span>
        <span
          className={`vcw-chevron${disclosure.expanded ? ' is-expanded' : ''}`}
          aria-hidden="true"
        >
          <ChevronRightIcon />
        </span>
      </button>
      <CommentaryDisclosure
        id={panelId}
        open={disclosure.expanded}
        innerClassName="vcw-activity-body-inner"
        scrollFade
        onAnimationComplete={disclosure.finishLayoutChange}
      >
        {items.map((item) => (
          <TimelineRow
            key={item.callId}
            item={item}
            active={false}
            timelineActive={active}
            renderItem={renderItem}
          />
        ))}
      </CommentaryDisclosure>
    </section>
  )
}

const EMPTY_EVIDENCE: MaterializedToolEvidence[] = []
export const RunActivityTimeline = memo(function RunActivityTimeline({
  items,
  messageScopeId,
  renderItem,
  active = false,
  liveEvidence = EMPTY_EVIDENCE,
}: {
  items: RunTimelineItem[]
  messageScopeId: string
  renderItem: RenderItem
  active?: boolean
  liveEvidence?: MaterializedToolEvidence[]
}) {
  const visibleItems = useMemo(() => visibleItemsFor(items, active), [items, active])
  const foreground = active
    ? visibleItems[lastMatchingIndex(visibleItems, isActiveItem)]
    : undefined
  const segments = useMemo(() => activitySegments(visibleItems), [visibleItems])
  const tools = new Map(
    items.flatMap((item) => (item.kind === 'tool' ? [[item.callId, item] as const] : []))
  )
  if (!visibleItems.length) return null
  return (
    <div
      className="vcw-turn-stack max-w-5xl"
      data-run-activity-timeline
      data-message-scope-id={messageScopeId}
    >
      {segments.map((segment) => {
        if (segment.kind === 'tools')
          return (
            <ToolActivities
              key={itemKey(segment.items[0])}
              items={segment.items}
              active={active}
              foreground={foreground}
              renderItem={renderItem}
            />
          )
        const item = segment.item
        if (item.kind === 'commentary')
          return (
            <div key={itemKey(item)} data-run-timeline-item="commentary">
              <StreamingAgentMessage
                markdown={item.text}
                isStreaming={active && item.completedAtMs === null}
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
                ? tools.get(item.callId)
                : undefined
            }
          />
        )
      })}
    </div>
  )
})
