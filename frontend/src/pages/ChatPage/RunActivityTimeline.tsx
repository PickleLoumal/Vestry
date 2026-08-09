import { Shimmer } from '@/components/ai-elements/shimmer'
import { ChevronRightIcon } from '@/components/ui/Icons'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import type { NormalizedToolDisplay } from '@/shared/api/streaming'
import { Fragment, useId, useState } from 'react'
import type { ReactNode } from 'react'
import { StreamingAgentMessage } from './StreamingAgentMessage'
import type { RunTimelineItem } from './types'

type ToolTimelineItem = Extract<RunTimelineItem, { kind: 'tool' }>
type NonCommentaryTimelineItem = Exclude<RunTimelineItem, { kind: 'commentary' }>
type TimelineRenderContext = { isActive: boolean }
type ToolCapability = NormalizedToolDisplay['capability_kind'] | 'unknown'
type CapabilitySummaryPart = {
  verb: string
  count: number
  unit: string
}

type ToolGroupMode = 'parallel' | 'consecutive'

type TimelineSegment =
  | { kind: 'item'; item: RunTimelineItem }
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
      return { verb: active ? 'Learning' : 'Learned', count, unit: plural('skill') }
    case 'read':
      return { verb: active ? 'Reading' : 'Read', count, unit: plural('book') }
    case 'search':
      return { verb: active ? 'Searching' : 'Searched', count, unit: plural('source') }
    case 'command':
      return { verb: active ? 'Running' : 'Ran', count, unit: plural('command') }
    case 'action':
      return { verb: active ? 'Running' : 'Completed', count, unit: plural('action') }
    case 'analysis':
      return { verb: active ? 'Loading' : 'Loaded', count, unit: plural('tool') }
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
    <span className="inline-flex min-w-0 max-w-full items-center gap-1" data-tool-group-active>
      {shimmer ? (
        <Shimmer as="span" className="shrink-0 font-normal text-zinc-400" textSwapOnChange={false}>
          {verb}
        </Shimmer>
      ) : (
        <span className="shrink-0 font-normal text-zinc-400">{verb}</span>
      )}
      <span className="min-w-0 truncate text-zinc-700">{name}</span>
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
    <span className="inline-flex min-w-0 max-w-full items-center gap-1" data-tool-group-summary>
      <span className="min-w-0 truncate">
        {parts.map((part, index) => (
          <Fragment key={`${part.verb}-${part.unit}-${index}`}>
            {index > 0 ? <span className="text-zinc-400">,</span> : null}
            {index > 0 ? ' ' : null}
            {isActive && index === 0 ? (
              <Shimmer as="span" className="font-normal text-zinc-400" textSwapOnChange={false}>
                {part.verb}
              </Shimmer>
            ) : (
              <span
                className={
                  index > 0 ? 'ml-1 font-normal text-zinc-400' : 'font-normal text-zinc-400'
                }
                {...(index === 0 ? { 'data-tool-group-summary-verb': '' } : {})}
              >
                {part.verb}
              </span>
            )}{' '}
            <span className="text-zinc-700">{part.count}</span>{' '}
            <span className="text-zinc-500">{part.unit}</span>
          </Fragment>
        ))}
      </span>
      {chevron}
    </span>
  )
}

const buildTimelineSegments = (items: RunTimelineItem[]): TimelineSegment[] => {
  const segments: TimelineSegment[] = []
  for (const item of items) {
    if (item.kind !== 'tool') {
      segments.push({ kind: 'item', item })
      continue
    }
    const group = item.executionGroup
    if (!group || group.mode !== 'parallel' || group.size <= 1) {
      const previous = segments.at(-1)
      if (previous?.kind === 'tool_group' && previous.mode === 'consecutive') {
        previous.tools.push(item)
        previous.size = previous.tools.length
      } else {
        segments.push({
          kind: 'tool_group',
          mode: 'consecutive',
          groupId: item.callId,
          stableKey: `consecutive:${item.callId}`,
          size: 1,
          tools: [item],
        })
      }
      continue
    }

    const previous = segments.at(-1)
    if (
      previous?.kind === 'tool_group' &&
      previous.mode === 'parallel' &&
      previous.groupId === group.id
    ) {
      previous.tools.push(item)
      previous.size = Math.max(previous.size, group.size)
      continue
    }

    segments.push({
      kind: 'tool_group',
      mode: 'parallel',
      groupId: group.id,
      stableKey: `parallel:${group.id}:${item.callId}`,
      size: group.size,
      tools: [item],
    })
  }

  return segments.flatMap((segment, index): TimelineSegment[] => {
    if (segment.kind !== 'tool_group') {
      return [segment]
    }
    if (segment.mode === 'consecutive') {
      return segment.tools.length === 1 ? [{ kind: 'item', item: segment.tools[0] }] : [segment]
    }
    if (segment.tools.length >= segment.size) {
      return [segment]
    }

    // Once a later timeline boundary exists, or every visible member is terminal,
    // no further visible member can legitimately join this segment.
    const isSealed = index < segments.length - 1 || segment.tools.every(isToolTimelineItemTerminal)
    if (!isSealed) {
      return [segment]
    }
    if (segment.tools.length === 1) {
      return [{ kind: 'item', item: segment.tools[0] }]
    }
    return [{ ...segment, size: segment.tools.length }]
  })
}

const ToolGroup = ({
  mode,
  groupId,
  size,
  tools,
  renderItem,
  isActive,
  timelineActive,
}: {
  mode: ToolGroupMode
  groupId: string
  size: number
  tools: ToolTimelineItem[]
  renderItem: (item: NonCommentaryTimelineItem, context: TimelineRenderContext) => ReactNode
  isActive: boolean
  timelineActive: boolean
}) => {
  const panelId = useId()
  const [userExpanded, setUserExpanded] = useState<boolean | null>(null)
  const groupRunning =
    (mode === 'parallel' && tools.length < size) ||
    tools.some((item) => !isToolTimelineItemTerminal(item))
  // A serial tool run briefly has no running child between a tool result and
  // the next tool call. Keep the group open for the lifetime of the run so it
  // does not collapse and reopen at every one of those event boundaries.
  const autoExpanded = timelineActive || groupRunning
  const expanded = userExpanded ?? autoExpanded
  const activeTool = latestRunningTool(tools)
  const summaryParts = summarizeTools(tools, size, groupRunning)
  const summaryLabel = activeTool
    ? activeToolLabel(activeTool).label
    : toolGroupSummaryLabel(summaryParts)
  const chevron = (
    <span
      aria-hidden="true"
      className={`inline-flex size-4 shrink-0 items-center justify-center text-zinc-400 transition-transform duration-150 ease-out ${expanded ? 'rotate-90' : ''}`}
    >
      <ChevronRightIcon className="size-3" strokeWidth={1.5} />
    </span>
  )

  return (
    <div
      className="my-4 flex flex-col gap-1.5"
      data-run-timeline-item="tool_group"
      data-parallel-tool-group={mode === 'parallel' ? groupId : undefined}
      data-consecutive-tool-group={mode === 'consecutive' ? groupId : undefined}
      data-testid={`${mode}-tool-group-${groupId}`}
    >
      <button
        type="button"
        data-work-status-text
        className="vestry-type-normal group inline-flex max-w-full items-center text-left text-zinc-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300/70"
        aria-expanded={expanded}
        aria-controls={panelId}
        aria-label={summaryLabel}
        onClick={() => setUserExpanded((current) => !(current ?? autoExpanded))}
      >
        {activeTool ? (
          <ToolGroupActiveText tool={activeTool} shimmer={isActive} chevron={chevron} />
        ) : (
          <ToolGroupSummaryText parts={summaryParts} isActive={false} chevron={chevron} />
        )}
      </button>

      {/* Match the tool timeline's 1.5 row rhythm; do not add a second mt-* here. */}
      <div id={panelId} hidden={!expanded} className="flex flex-col gap-1.5">
        {tools.map((item) => (
          <div
            key={item.callId}
            className="min-w-0"
            data-run-timeline-item="tool"
            data-call-id={item.callId}
          >
            {renderItem(item, { isActive: false })}
          </div>
        ))}
      </div>
    </div>
  )
}

export const RunActivityTimeline = ({
  items,
  messageScopeId,
  renderItem,
  active = false,
}: {
  items: RunTimelineItem[]
  messageScopeId: string
  renderItem: (item: NonCommentaryTimelineItem, context: TimelineRenderContext) => ReactNode
  active?: boolean
}) => {
  if (items.length === 0) {
    return null
  }

  const segments = buildTimelineSegments(items)
  let activeSegmentIndex = -1
  if (active) {
    for (let index = segments.length - 1; index >= 0; index -= 1) {
      const segment = segments[index]
      const segmentIsActive =
        segment.kind === 'tool_group'
          ? isToolGroupRunning(segment)
          : isActiveTimelineCandidate(segment.item)
      if (segmentIsActive) {
        activeSegmentIndex = index
        break
      }
    }
  }

  return (
    <div className="max-w-5xl" data-run-activity-timeline data-message-scope-id={messageScopeId}>
      {segments.map((segment, segmentIndex) => {
        if (segment.kind === 'tool_group') {
          return (
            <ToolGroup
              key={segment.stableKey}
              mode={segment.mode}
              groupId={segment.groupId}
              size={segment.size}
              tools={segment.tools}
              renderItem={renderItem}
              isActive={segmentIndex === activeSegmentIndex}
              timelineActive={active}
            />
          )
        }

        const { item } = segment
        if (item.kind === 'commentary') {
          return (
            <div key={timelineItemKey(item)} className="my-4" data-run-timeline-item="commentary">
              <StreamingAgentMessage
                markdown={item.text}
                isStreaming={active && item.completedAtMs === null}
              />
            </div>
          )
        }

        const renderedItem = renderItem(item, { isActive: segmentIndex === activeSegmentIndex })
        if (renderedItem == null) {
          return null
        }

        return (
          <div key={timelineItemKey(item)} className="my-4" data-run-timeline-item={item.kind}>
            {renderedItem}
          </div>
        )
      })}
    </div>
  )
}
