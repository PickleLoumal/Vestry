import { Shimmer } from '@/components/ai-elements/shimmer'
import {
  ChevronRightIcon,
  CommentaryBookIcon,
  CommentarySearchIcon,
  CommentaryTerminalIcon,
  CommentaryWrenchIcon,
} from '@/components/ui/Icons'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import type { NormalizedToolDisplay } from '@/shared/api/streaming'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { Fragment, memo, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useChatScrollLayoutChange, useCoordinatedDisclosure } from './ChatScrollLayoutContext'
import { CommentaryDisclosure, DeferredCommentaryHeader } from './CommentaryDisclosure'
import { StreamingAgentMessage } from './StreamingAgentMessage'
import { isRenderableRunTimelineItem } from './chatStreamUtils'
import type { RunTimelineItem } from './types'

type ToolTimelineItem = Extract<RunTimelineItem, { kind: 'tool' }>
type WorkActivityTimelineItem = Extract<RunTimelineItem, { kind: 'work_activity' }>
type NonCommentaryTimelineItem = Exclude<RunTimelineItem, { kind: 'commentary' }>
export type RunTimelineRenderContext = {
  /** Whether this item is the timeline's current foreground activity. */
  isActive: boolean
  /** Whether the owning run is still live, independent of foreground item changes. */
  timelineActive: boolean
  leadingVisual?: ReactNode
  matchingTool?: ToolTimelineItem
}
type ToolCapability = NormalizedToolDisplay['capability_kind'] | 'unknown'
type CapabilitySummaryPart = {
  verb: string
  count: number
  unit: string
}

type ToolGroupMode = 'parallel' | 'consecutive'

type TimelineDisclosureGroupProps = {
  children: ReactNode
  collapsible?: boolean
  expanded: boolean
  header: ReactNode
  label: string
  onToggle: () => void
  onAnimationComplete: () => void
  panelId: string
  timelineKind: 'tool_group' | 'work_activity_group'
  consecutiveGroupId?: string
  parallelGroupId?: string
  testId?: string
}

type TimelineSegment =
  | { kind: 'item'; item: RunTimelineItem }
  | {
      kind: 'work_activity_group'
      stableKey: string
      items: WorkActivityTimelineItem[]
    }
  | {
      kind: 'tool_group'
      mode: ToolGroupMode
      groupId: string
      stableKey: string
      size: number
      tools: ToolTimelineItem[]
    }

const timelineItemKey = (item: RunTimelineItem): string => {
  switch (item.kind) {
    case 'tool':
    case 'ask_question':
    case 'permission':
      return `${item.kind}:${item.callId}`
    case 'proposal':
      return `proposal:${item.groupId}`
    default:
      return `${item.kind}:${item.itemId}`
  }
}

const asRecord = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null

const nonBlankString = (value: unknown): string | null =>
  typeof value === 'string' && value.trim().length > 0 ? value.trim() : null

const toolDisplay = (item: ToolTimelineItem): NormalizedToolDisplay | null =>
  item.display ?? normalizeToolDisplay(asRecord(item.step.metadata)?.display)

const resolveToolCapability = (item: ToolTimelineItem): ToolCapability =>
  toolDisplay(item)?.capability_kind ?? 'unknown'

export const isToolTimelineItemTerminal = (item: ToolTimelineItem): boolean => {
  const metadata = asRecord(item.step.metadata)
  const status = nonBlankString(metadata?.status)?.toLowerCase()
  const displayState = toolDisplay(item)?.state.toLowerCase()
  return (
    status === 'success' ||
    status === 'error' ||
    displayState === 'success' ||
    displayState === 'error' ||
    /^(Completed|Failed|Generated)\b/.test(item.step.action)
  )
}

const isActiveTimelineCandidate = (item: RunTimelineItem): boolean => {
  switch (item.kind) {
    case 'work_activity':
    case 'context_compaction':
      return item.status === 'started'
    case 'tool':
      return !isToolTimelineItemTerminal(item)
    case 'thinking':
      return item.completedAtMs === null
    case 'ask_question':
    case 'permission':
      return item.permission.status === 'pending'
    case 'proposal':
      return item.proposalGroup.status === 'pending'
    default:
      return false
  }
}

export const hasActiveRunTimelineCandidate = (items: RunTimelineItem[]): boolean =>
  items.some(isActiveTimelineCandidate)

const isToolGroupRunning = (segment: Extract<TimelineSegment, { kind: 'tool_group' }>): boolean =>
  (segment.mode === 'parallel' && segment.tools.length < segment.size) ||
  segment.tools.some((item) => !isToolTimelineItemTerminal(item))

const capabilitySummaryPart = (
  capability: ToolCapability,
  count: number,
  active: boolean
): CapabilitySummaryPart => {
  const plural = (singular: string, pluralForm = `${singular}s`) =>
    count === 1 ? singular : pluralForm
  switch (capability) {
    case 'skill':
      return {
        verb: active ? 'Learning' : 'Learned',
        count,
        unit: plural('skill'),
      }
    case 'read':
      return { verb: active ? 'Reading' : 'Read', count, unit: plural('book') }
    case 'search':
      return {
        verb: active ? 'Searching' : 'Searched',
        count,
        unit: plural('source'),
      }
    case 'command':
      return {
        verb: active ? 'Running' : 'Ran',
        count,
        unit: plural('command'),
      }
    case 'action':
      return {
        verb: active ? 'Running' : 'Completed',
        count,
        unit: plural('action'),
      }
    case 'analysis':
      return {
        verb: active ? 'Loading' : 'Loaded',
        count,
        unit: plural('tool'),
      }
    case 'unknown':
      return { verb: active ? 'Running' : 'Ran', count, unit: plural('tool') }
  }
}

const summarizeTools = (
  tools: ToolTimelineItem[],
  size: number,
  active: boolean
): CapabilitySummaryPart[] => {
  const orderedCounts = new Map<ToolCapability, number>()
  for (const item of tools) {
    const capability = resolveToolCapability(item)
    orderedCounts.set(capability, (orderedCounts.get(capability) ?? 0) + 1)
  }
  const notYetObserved = Math.max(0, size - tools.length)
  if (notYetObserved > 0) {
    orderedCounts.set('unknown', (orderedCounts.get('unknown') ?? 0) + notYetObserved)
  }

  return [...orderedCounts.entries()].map(([capability, count]) =>
    capabilitySummaryPart(capability, count, active)
  )
}

const toolGroupSummaryLabel = (parts: CapabilitySummaryPart[]): string =>
  parts.map((part) => `${part.verb} ${part.count} ${part.unit}`).join(', ')

const latestRunningTool = (tools: ToolTimelineItem[]): ToolTimelineItem | null => {
  for (let index = tools.length - 1; index >= 0; index -= 1) {
    if (!isToolTimelineItemTerminal(tools[index])) {
      return tools[index]
    }
  }
  return null
}

const activeToolLabel = (item: ToolTimelineItem): { verb: string; name: string; label: string } => {
  const display = toolDisplay(item)
  const verb = capabilitySummaryPart(resolveToolCapability(item), 1, true).verb
  const name = display?.user_facing_name ?? item.toolName
  return { verb, name, label: `${verb} ${name}` }
}

const ToolCapabilityIcon = ({
  capability,
  marker,
}: {
  capability: ToolCapability
  marker?: 'group' | 'child'
}) => {
  const markerProps =
    marker === 'group'
      ? { 'data-tool-group-summary-icon': '' }
      : marker === 'child'
        ? { 'data-tool-group-child-icon': '' }
        : {}
  const className = 'vcw-activity-icon'
  switch (capability) {
    case 'skill':
    case 'read':
      return <CommentaryBookIcon className={className} {...markerProps} />
    case 'search':
      return <CommentarySearchIcon className={className} {...markerProps} />
    case 'command':
      return <CommentaryTerminalIcon className={className} {...markerProps} />
    case 'action':
    case 'analysis':
    case 'unknown':
      return <CommentaryWrenchIcon className={className} {...markerProps} />
  }
}

const ToolGroupActiveText = ({
  tool,
  chevron,
  shimmer,
}: {
  tool: ToolTimelineItem
  chevron: ReactNode
  shimmer: boolean
}) => {
  const { verb, name } = activeToolLabel(tool)
  return (
    <span className="vcw-group-summary-with-icon" data-tool-group-active>
      <ToolCapabilityIcon capability={resolveToolCapability(tool)} marker="group" />
      {shimmer ? (
        <Shimmer
          as="span"
          cadenced
          className="shrink-0 font-normal text-subtle"
          textSwapOnChange={false}
        >
          {verb}
        </Shimmer>
      ) : (
        <span className="shrink-0 font-normal text-subtle">{verb}</span>
      )}
      <span className="vcw-tool-name">{name}</span>
      {chevron}
    </span>
  )
}

const ToolGroupSummaryText = ({
  parts,
  chevron,
  isActive,
}: {
  parts: CapabilitySummaryPart[]
  chevron: ReactNode
  isActive: boolean
}) => {
  if (parts.length === 0) return null
  return (
    <span className="vcw-group-summary-with-icon" data-tool-group-summary>
      <CommentaryWrenchIcon className="vcw-activity-icon" data-tool-group-summary-icon="" />
      <span className="min-w-0 truncate">
        {parts.map((part, index) => (
          <Fragment key={`${part.verb}-${part.unit}-${index}`}>
            {index > 0 ? <span className="text-subtle">,</span> : null}
            {index > 0 ? ' ' : null}
            {isActive && index === 0 ? (
              <Shimmer
                as="span"
                cadenced
                className="font-normal text-subtle"
                textSwapOnChange={false}
              >
                {part.verb}
              </Shimmer>
            ) : (
              <span
                className={index > 0 ? 'ml-1 font-normal text-subtle' : 'font-normal text-subtle'}
                {...(index === 0 ? { 'data-tool-group-summary-verb': '' } : {})}
              >
                {part.verb}
              </span>
            )}{' '}
            <span className="text-strong">{part.count}</span>{' '}
            <span className="text-muted-foreground">{part.unit}</span>
          </Fragment>
        ))}
      </span>
      {chevron}
    </span>
  )
}

const appendWorkActivity = (segments: TimelineSegment[], item: WorkActivityTimelineItem) => {
  const previous = segments.at(-1)
  if (previous?.kind === 'work_activity_group') {
    previous.items.push(item)
    return
  }
  segments.push({
    kind: 'work_activity_group',
    stableKey: `work-activity:${item.itemId}`,
    items: [item],
  })
}

const appendTool = (segments: TimelineSegment[], item: ToolTimelineItem) => {
  const group = item.executionGroup
  const mode: ToolGroupMode =
    group?.mode === 'parallel' && group.size > 1 ? 'parallel' : 'consecutive'
  const groupId = mode === 'parallel' && group ? group.id : item.callId
  const previous = segments.at(-1)
  const joinsPrevious =
    previous?.kind === 'tool_group' &&
    previous.mode === mode &&
    (mode === 'consecutive' || previous.groupId === groupId)
  if (previous?.kind === 'tool_group' && joinsPrevious) {
    previous.tools.push(item)
    previous.size =
      mode === 'parallel' && group ? Math.max(previous.size, group.size) : previous.tools.length
    return
  }
  segments.push({
    kind: 'tool_group',
    mode,
    groupId,
    stableKey: `${mode}:${groupId}:${item.callId}`,
    size: mode === 'parallel' && group ? group.size : 1,
    tools: [item],
  })
}

const buildTimelineSegments = (items: RunTimelineItem[], active: boolean): TimelineSegment[] => {
  const segments: TimelineSegment[] = []
  const toolsByCallId = new Map(
    items
      .filter((item): item is ToolTimelineItem => item.kind === 'tool')
      .map((item) => [item.callId, item])
  )
  for (const item of items) {
    if (item.kind === 'permission') {
      const matchingTool = toolsByCallId.get(item.callId)
      const executionOwnsVisibleLifecycle =
        matchingTool != null &&
        (item.permission.status !== 'pending' || isToolTimelineItemTerminal(matchingTool))
      if (executionOwnsVisibleLifecycle) continue
    }
    if (item.kind === 'work_activity' && item.activityKey !== 'web_search') {
      appendWorkActivity(segments, item)
    } else if (item.kind === 'tool') {
      appendTool(segments, item)
    } else {
      segments.push({ kind: 'item', item })
    }
  }

  return segments.flatMap((segment, index): TimelineSegment[] => {
    if (segment.kind !== 'tool_group') {
      return [segment]
    }
    if (segment.mode === 'consecutive') {
      return [segment]
    }
    if (segment.tools.length >= segment.size) {
      return [segment]
    }

    // Once a later timeline boundary exists, or every visible member is terminal,
    // no further visible member can legitimately join this segment.
    const isSealed = index < segments.length - 1 || segment.tools.every(isToolTimelineItemTerminal)
    if (active) {
      return isSealed ? [{ ...segment, size: segment.tools.length }] : [segment]
    }
    if (!isSealed) {
      return [segment]
    }
    if (segment.tools.length === 1) {
      return [{ kind: 'item', item: segment.tools[0] }]
    }
    return [{ ...segment, size: segment.tools.length }]
  })
}

const activeTimelineSegmentIndex = (segments: TimelineSegment[], active: boolean): number => {
  if (!active) return -1
  for (let index = segments.length - 1; index >= 0; index -= 1) {
    const segment = segments[index]
    if (!segment) continue
    if (segment.kind === 'tool_group') {
      if (isToolGroupRunning(segment)) return index
      continue
    }
    if (segment.kind === 'work_activity_group') {
      if (segment.items.some(isActiveTimelineCandidate)) return index
      continue
    }
    if (isActiveTimelineCandidate(segment.item)) return index
  }
  return -1
}

const TimelineDisclosureGroup = ({
  children,
  collapsible = true,
  consecutiveGroupId,
  expanded,
  header,
  label,
  onToggle,
  onAnimationComplete,
  panelId,
  parallelGroupId,
  testId,
  timelineKind,
}: TimelineDisclosureGroupProps) => {
  return (
    <section
      className="vcw-activity-group"
      data-run-timeline-item={timelineKind}
      data-parallel-tool-group={parallelGroupId}
      data-consecutive-tool-group={consecutiveGroupId}
      data-testid={testId}
    >
      {collapsible ? (
        <button
          type="button"
          data-work-status-text
          className="vcw-group-header vestry-type-normal group"
          aria-expanded={expanded}
          aria-controls={panelId}
          aria-label={label}
          onClick={onToggle}
        >
          {header}
        </button>
      ) : (
        <div data-work-status-text className="vcw-group-header vestry-type-normal">
          {header}
        </div>
      )}

      {collapsible ? (
        <CommentaryDisclosure
          id={panelId}
          open={expanded}
          innerClassName="vcw-activity-body-inner"
          scrollFade
          onAnimationComplete={onAnimationComplete}
        >
          {children}
        </CommentaryDisclosure>
      ) : null}
    </section>
  )
}

type ToolGroupProps = {
  mode: ToolGroupMode
  groupId: string
  size: number
  tools: ToolTimelineItem[]
  renderItem: (item: NonCommentaryTimelineItem, context: RunTimelineRenderContext) => ReactNode
  isActive: boolean
  settled: boolean
  timelineActive: boolean
}

const GroupedTools = ({
  mode,
  groupId,
  size,
  tools,
  renderItem,
  isActive,
  settled,
  timelineActive,
}: ToolGroupProps) => {
  const panelId = useId()
  const groupRunning =
    (mode === 'parallel' && tools.length < size) ||
    tools.some((item) => !isToolTimelineItemTerminal(item))
  // Consecutive tools remain open across the brief gap before a possible next
  // call. Once a later timeline segment seals the group, completion owns the
  // default collapsed state. An explicit user choice always wins.
  const autoExpanded = groupRunning || !settled
  const activeTool = latestRunningTool(tools)
  const summaryParts = summarizeTools(tools, size, groupRunning)
  const summaryLabel = activeTool
    ? activeToolLabel(activeTool).label
    : toolGroupSummaryLabel(summaryParts)
  const disclosure = useCoordinatedDisclosure({
    autoExpanded,
    source: 'timeline-group',
    targetId: panelId,
    label: summaryLabel,
    timelineKind: 'tool_group',
  })
  const expanded = disclosure.expanded
  const chevron = (
    <span aria-hidden="true" className={`vcw-chevron${expanded ? ' is-expanded' : ''}`}>
      <ChevronRightIcon />
    </span>
  )
  const headerIdentity = activeTool
    ? `active:${activeTool.callId}:${summaryLabel}`
    : `summary:${summaryLabel}`
  const headerContent = activeTool ? (
    <ToolGroupActiveText tool={activeTool} shimmer={isActive} chevron={chevron} />
  ) : (
    <ToolGroupSummaryText parts={summaryParts} isActive={false} chevron={chevron} />
  )

  return (
    <TimelineDisclosureGroup
      consecutiveGroupId={mode === 'consecutive' ? groupId : undefined}
      expanded={expanded}
      header={
        <DeferredCommentaryHeader identity={headerIdentity} immediate={!activeTool}>
          {headerContent}
        </DeferredCommentaryHeader>
      }
      label={summaryLabel}
      onToggle={disclosure.toggle}
      onAnimationComplete={disclosure.finishLayoutChange}
      panelId={panelId}
      parallelGroupId={mode === 'parallel' ? groupId : undefined}
      testId={`${mode}-tool-group-${groupId}`}
      timelineKind="tool_group"
    >
      {tools.map((item) => (
        <div
          key={item.callId}
          className="vcw-grouped-item"
          data-run-timeline-item="tool"
          data-call-id={item.callId}
        >
          <div aria-hidden="true" className="vcw-grouped-item-spacer" />
          {renderItem(item, {
            isActive: false,
            timelineActive,
            leadingVisual: (
              <ToolCapabilityIcon capability={resolveToolCapability(item)} marker="child" />
            ),
          })}
        </div>
      ))}
    </TimelineDisclosureGroup>
  )
}

const ToolGroup = (props: ToolGroupProps) => {
  const { mode, groupId, tools, renderItem, isActive, timelineActive } = props
  const shouldGroup = mode === 'parallel' || tools.length > 1
  const [grouped, setGrouped] = useState(shouldGroup)
  const topologyChange = useChatScrollLayoutChange()

  useLayoutEffect(() => {
    if (grouped === shouldGroup) return
    topologyChange.beginLayoutChange({
      source: 'timeline-group',
      action: shouldGroup ? 'auto-expand' : 'auto-collapse',
      targetId: `tool-group:${groupId}`,
      label: shouldGroup ? 'Tool group created' : 'Tool group removed',
      timelineKind: 'tool_group',
    })
    setGrouped(shouldGroup)
    requestAnimationFrame(topologyChange.finishLayoutChange)
  }, [groupId, grouped, shouldGroup, topologyChange])

  if (!grouped) {
    const item = tools[0]
    if (!item) return null
    const renderedTool = renderItem(item, {
      isActive,
      timelineActive,
      leadingVisual: <ToolCapabilityIcon capability={resolveToolCapability(item)} marker="child" />,
    })
    if (renderedTool == null) return null
    return <div data-run-timeline-item="tool">{renderedTool}</div>
  }

  return <GroupedTools {...props} />
}

const WorkActivityGroup = ({
  items,
  renderItem,
  isActive,
  settled,
  timelineActive,
}: {
  items: WorkActivityTimelineItem[]
  renderItem: (item: NonCommentaryTimelineItem, context: RunTimelineRenderContext) => ReactNode
  isActive: boolean
  settled: boolean
  timelineActive: boolean
}) => {
  const panelId = useId()
  const groupRunning = items.some((item) => item.status === 'started')
  const autoExpanded = groupRunning || !settled
  const summaryLabel = groupRunning ? 'Preparing model analysis' : 'Prepared model analysis'
  const disclosure = useCoordinatedDisclosure({
    autoExpanded,
    source: 'timeline-group',
    targetId: panelId,
    label: summaryLabel,
    timelineKind: 'work_activity_group',
  })
  const expanded = disclosure.expanded
  const chevron = (
    <span aria-hidden="true" className={`vcw-chevron${expanded ? ' is-expanded' : ''}`}>
      <ChevronRightIcon />
    </span>
  )
  const header = (
    <span className="vcw-group-summary-with-icon">
      <CommentaryWrenchIcon className="vcw-activity-icon" data-tool-group-summary-icon="" />
      {isActive ? (
        <Shimmer
          as="span"
          cadenced
          className="shrink-0 font-normal text-subtle"
          textSwapOnChange={false}
        >
          {summaryLabel}
        </Shimmer>
      ) : (
        <span>{summaryLabel}</span>
      )}
      {chevron}
    </span>
  )

  return (
    <TimelineDisclosureGroup
      expanded={expanded}
      header={header}
      label={summaryLabel}
      onToggle={disclosure.toggle}
      onAnimationComplete={disclosure.finishLayoutChange}
      panelId={panelId}
      testId="work-activity-group"
      timelineKind="work_activity_group"
    >
      {items.map((item) => (
        <div
          key={timelineItemKey(item)}
          className="vcw-grouped-item"
          data-run-timeline-item="work_activity"
        >
          <div aria-hidden="true" className="vcw-grouped-item-spacer" />
          {renderItem(item, {
            isActive: isActive && item.status === 'started',
            timelineActive,
            leadingVisual: (
              <CommentaryWrenchIcon className="vcw-activity-icon" data-tool-group-child-icon="" />
            ),
          })}
        </div>
      ))}
    </TimelineDisclosureGroup>
  )
}

const TimelineItemView = memo(function TimelineItemView({
  item,
  segmentActive,
  timelineActive,
  renderItem,
  liveEvidence,
  matchingTool,
}: {
  item: RunTimelineItem
  segmentActive: boolean
  timelineActive: boolean
  renderItem: (item: NonCommentaryTimelineItem, context: RunTimelineRenderContext) => ReactNode
  liveEvidence: MaterializedToolEvidence[]
  matchingTool?: ToolTimelineItem
}) {
  if (item.kind === 'commentary') {
    return (
      <div data-run-timeline-item="commentary">
        <StreamingAgentMessage
          markdown={item.text}
          isStreaming={timelineActive && item.completedAtMs === null}
          liveEvidence={liveEvidence}
        />
      </div>
    )
  }

  if (item.kind === 'tool') {
    const renderedTool = renderItem(item, {
      isActive: segmentActive,
      timelineActive,
      matchingTool,
      leadingVisual: <ToolCapabilityIcon capability={resolveToolCapability(item)} marker="child" />,
    })
    if (renderedTool == null) return null
    return <div data-run-timeline-item="tool">{renderedTool}</div>
  }

  if (item.kind === 'permission') {
    const renderedPermission = renderItem(item, {
      isActive: segmentActive,
      timelineActive,
      matchingTool,
      leadingVisual: <ToolCapabilityIcon capability="action" marker="child" />,
    })
    if (renderedPermission == null) return null
    return <div data-run-timeline-item="permission">{renderedPermission}</div>
  }

  if (item.kind === 'work_activity' && item.activityKey === 'web_search') {
    const renderedSearch = renderItem(item, {
      isActive: segmentActive,
      timelineActive,
      matchingTool,
      leadingVisual: <CommentarySearchIcon className="vcw-activity-icon" />,
    })
    if (renderedSearch == null) return null
    return <div data-run-timeline-item="work_activity">{renderedSearch}</div>
  }

  const renderedItem = renderItem(item, {
    isActive: segmentActive,
    timelineActive,
    matchingTool,
  })
  if (renderedItem == null) return null
  return <div data-run-timeline-item={item.kind}>{renderedItem}</div>
})

const TimelineSegmentView = memo(function TimelineSegmentView({
  segment,
  segmentActive,
  hasLaterSegment,
  timelineActive,
  renderItem,
  liveEvidence,
  matchingTool,
}: {
  segment: TimelineSegment
  segmentActive: boolean
  hasLaterSegment: boolean
  timelineActive: boolean
  renderItem: (item: NonCommentaryTimelineItem, context: RunTimelineRenderContext) => ReactNode
  liveEvidence: MaterializedToolEvidence[]
  matchingTool?: ToolTimelineItem
}) {
  if (segment.kind === 'work_activity_group') {
    const settled =
      !segment.items.some((item) => item.status === 'started') &&
      (hasLaterSegment || !timelineActive)
    return (
      <WorkActivityGroup
        items={segment.items}
        renderItem={renderItem}
        isActive={segmentActive}
        settled={settled}
        timelineActive={timelineActive}
      />
    )
  }

  if (segment.kind === 'tool_group') {
    const settled =
      !isToolGroupRunning(segment) &&
      (segment.mode === 'parallel' || hasLaterSegment || !timelineActive)
    return (
      <ToolGroup
        mode={segment.mode}
        groupId={segment.groupId}
        size={segment.size}
        tools={segment.tools}
        renderItem={renderItem}
        isActive={segmentActive}
        settled={settled}
        timelineActive={timelineActive}
      />
    )
  }

  return (
    <TimelineItemView
      item={segment.item}
      segmentActive={segmentActive}
      timelineActive={timelineActive}
      renderItem={renderItem}
      liveEvidence={liveEvidence}
      matchingTool={matchingTool}
    />
  )
})

const sameItems = <T,>(left: T[], right: T[]): boolean =>
  left.length === right.length && left.every((item, index) => item === right[index])

const segmentKey = (segment: TimelineSegment): string =>
  segment.kind === 'item' ? timelineItemKey(segment.item) : segment.stableKey

const sameSegment = (left: TimelineSegment, right: TimelineSegment): boolean => {
  if (left.kind === 'item' && right.kind === 'item') return left.item === right.item
  if (left.kind === 'work_activity_group' && right.kind === 'work_activity_group')
    return sameItems(left.items, right.items)
  return (
    left.kind === 'tool_group' &&
    right.kind === 'tool_group' &&
    left.mode === right.mode &&
    left.groupId === right.groupId &&
    left.size === right.size &&
    sameItems(left.tools, right.tools)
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
  renderItem: (item: NonCommentaryTimelineItem, context: RunTimelineRenderContext) => ReactNode
  active?: boolean
  /** Run-local evidence used to resolve commentary value/citation markers. */
  liveEvidence?: MaterializedToolEvidence[]
}) {
  const previousSegments = useRef<TimelineSegment[]>([])
  const segments = useMemo(() => {
    const previous = new Map(
      previousSegments.current.map((segment) => [segmentKey(segment), segment])
    )
    const next = buildTimelineSegments(
      items.filter((item) => isRenderableRunTimelineItem(item, active)),
      active
    ).map((segment) => {
      const existing = previous.get(segmentKey(segment))
      return existing && sameSegment(existing, segment) ? existing : segment
    })
    previousSegments.current = next
    return next
  }, [items, active])
  const toolsByCallId = useMemo(
    () =>
      new Map(
        items.flatMap((item) => (item.kind === 'tool' ? [[item.callId, item] as const] : []))
      ),
    [items]
  )
  const activeSegmentIndex = activeTimelineSegmentIndex(segments, active)
  if (segments.length === 0) return null

  return (
    <div
      className="vcw-turn-stack max-w-5xl"
      data-run-activity-timeline
      data-message-scope-id={messageScopeId}
    >
      {segments.map((segment, segmentIndex) => (
        <TimelineSegmentView
          key={segment.kind === 'item' ? timelineItemKey(segment.item) : segment.stableKey}
          segment={segment}
          segmentActive={segmentIndex === activeSegmentIndex}
          hasLaterSegment={segmentIndex < segments.length - 1}
          timelineActive={active}
          renderItem={renderItem}
          liveEvidence={liveEvidence}
          matchingTool={
            segment.kind === 'item' && 'callId' in segment.item
              ? toolsByCallId.get(segment.item.callId)
              : undefined
          }
        />
      ))}
    </div>
  )
})
