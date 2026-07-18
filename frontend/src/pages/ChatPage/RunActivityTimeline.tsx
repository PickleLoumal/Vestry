import { ChevronRightIcon } from '@/components/ui/Icons'
import { StructuredDocumentRenderer } from '@/components/widgets'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import type { FactRow, NormalizedToolDisplay, VerifiedClaim } from '@/shared/api/streaming'
import { Fragment, useId, useState } from 'react'
import type { ReactNode } from 'react'
import type { RunTimelineItem } from './types'

type ToolTimelineItem = Extract<RunTimelineItem, { kind: 'tool' }>
type NonCommentaryTimelineItem = Exclude<RunTimelineItem, { kind: 'commentary' }>
type TimelineRenderContext = { isActive: boolean }
type ToolCapability = NormalizedToolDisplay['capability_kind']
type CapabilitySummaryPart = {
  verb: string
  count: number
  unit: string
}

type TimelineSegment =
  | { kind: 'item'; item: RunTimelineItem }
  | {
      kind: 'parallel_tool_group'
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
  toolDisplay(item)?.capability_kind ?? 'legacy_unknown'

const isToolTerminal = (item: ToolTimelineItem): boolean => {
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
    case 'legacy_unknown':
      return { verb: active ? 'Running' : 'Ran', count, unit: plural('tool') }
  }
}

const summarizeParallelTools = (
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
    orderedCounts.set('legacy_unknown', (orderedCounts.get('legacy_unknown') ?? 0) + notYetObserved)
  }

  return [...orderedCounts.entries()].map(([capability, count]) =>
    capabilitySummaryPart(capability, count, active)
  )
}

const parallelSummaryLabel = (parts: CapabilitySummaryPart[]): string =>
  parts.map((part) => `${part.verb} ${part.count} ${part.unit}`).join(', ')

const ParallelToolSummaryText = ({
  parts,
  chevron,
}: {
  parts: CapabilitySummaryPart[]
  chevron: ReactNode
}) => {
  if (parts.length === 0) return null
  return (
    <span className="inline-flex min-w-0 max-w-full items-baseline gap-1" data-tool-group-summary>
      <span className="min-w-0 truncate">
        {parts.map((part, index) => (
          <Fragment key={`${part.verb}-${part.unit}-${index}`}>
            {index > 0 ? <span className="text-zinc-400">,</span> : null}
            {index > 0 ? ' ' : null}
            <span
              className={index > 0 ? 'ml-1 font-normal text-zinc-400' : 'font-normal text-zinc-400'}
              {...(index === 0 ? { 'data-tool-group-summary-verb': '' } : {})}
            >
              {part.verb}
            </span>{' '}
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
    const group = item.kind === 'tool' ? item.executionGroup : undefined
    if (!group || group.mode !== 'parallel' || group.size <= 1) {
      segments.push({ kind: 'item', item })
      continue
    }

    const previous = segments.at(-1)
    if (previous?.kind === 'parallel_tool_group' && previous.groupId === group.id) {
      previous.tools.push(item)
      previous.size = Math.max(previous.size, group.size)
      continue
    }

    segments.push({
      kind: 'parallel_tool_group',
      groupId: group.id,
      stableKey: `${group.id}:${item.callId}`,
      size: group.size,
      tools: [item],
    })
  }

  return segments.flatMap((segment, index): TimelineSegment[] => {
    if (segment.kind !== 'parallel_tool_group' || segment.tools.length >= segment.size) {
      return [segment]
    }

    // Scheduler-authored groups are emitted before their results. Once a later
    // timeline boundary exists, or every visible member is terminal, no further
    // visible member can legitimately join this segment. Older events could
    // count hidden runtime calls in `size`; normalize those histories to the
    // members the user can actually inspect instead of leaving a phantom runner.
    const isSealed = index < segments.length - 1 || segment.tools.every(isToolTerminal)
    if (!isSealed) {
      return [segment]
    }
    if (segment.tools.length === 1) {
      return [{ kind: 'item', item: segment.tools[0] }]
    }
    return [{ ...segment, size: segment.tools.length }]
  })
}

const ParallelToolGroup = ({
  groupId,
  size,
  tools,
  renderItem,
  isActive,
}: {
  groupId: string
  size: number
  tools: ToolTimelineItem[]
  renderItem: (item: NonCommentaryTimelineItem, context: TimelineRenderContext) => ReactNode
  isActive: boolean
}) => {
  const panelId = useId()
  const [userExpanded, setUserExpanded] = useState<boolean | null>(null)
  const active = tools.length < size || tools.some((item) => !isToolTerminal(item))
  const expanded = userExpanded ?? active
  const summaryParts = summarizeParallelTools(tools, size, active)
  const summaryLabel = parallelSummaryLabel(summaryParts)

  return (
    <div
      className="my-4 flex flex-col gap-2"
      data-run-timeline-item="tool_group"
      data-parallel-tool-group={groupId}
      data-testid={`parallel-tool-group-${groupId}`}
    >
      <button
        type="button"
        className="group inline-flex max-w-full items-baseline text-left text-[13px] leading-relaxed text-zinc-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300/70"
        aria-expanded={expanded}
        aria-controls={panelId}
        aria-label={summaryLabel}
        onClick={() => setUserExpanded((current) => !(current ?? active))}
      >
        <ParallelToolSummaryText
          parts={summaryParts}
          chevron={
            <span
              aria-hidden="true"
              className={`inline-flex size-4 shrink-0 items-center justify-center text-zinc-400 transition-transform duration-150 ease-out ${expanded ? 'rotate-90' : ''}`}
            >
              <ChevronRightIcon className="size-3" strokeWidth={1.5} />
            </span>
          }
        />
      </button>

      {/* Same gap-2 as header→first row; do not add a second mt-* here. */}
      <div id={panelId} hidden={!expanded} className="flex flex-col gap-2">
        {tools.map((item, index) => (
          <div
            key={item.callId}
            className="min-w-0"
            data-run-timeline-item="tool"
            data-call-id={item.callId}
          >
            {renderItem(item, { isActive: isActive && index === tools.length - 1 })}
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
  facts = [],
  verifiedClaims = [],
  selectedFactId,
  onFactSelect,
}: {
  items: RunTimelineItem[]
  messageScopeId: string
  renderItem: (item: NonCommentaryTimelineItem, context: TimelineRenderContext) => ReactNode
  active?: boolean
  facts?: FactRow[]
  verifiedClaims?: VerifiedClaim[]
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
}) => {
  if (items.length === 0) {
    return null
  }

  const segments = buildTimelineSegments(items)
  let activeSegmentIndex = -1
  if (active) {
    for (let index = segments.length - 1; index >= 0; index -= 1) {
      const segment = segments[index]
      if (
        segment.kind === 'parallel_tool_group' ||
        segment.item.kind === 'activity' ||
        segment.item.kind === 'tool' ||
        segment.item.kind === 'ask_question' ||
        segment.item.kind === 'proposal' ||
        segment.item.kind === 'verification'
      ) {
        activeSegmentIndex = index
        break
      }
    }
  }

  return (
    <div className="max-w-5xl" data-run-activity-timeline data-message-scope-id={messageScopeId}>
      {segments.map((segment, segmentIndex) => {
        if (segment.kind === 'parallel_tool_group') {
          return (
            <ParallelToolGroup
              key={`parallel:${segment.stableKey}`}
              groupId={segment.groupId}
              size={segment.size}
              tools={segment.tools}
              renderItem={renderItem}
              isActive={segmentIndex === activeSegmentIndex}
            />
          )
        }

        const { item } = segment
        if (item.kind === 'commentary') {
          return (
            <div key={timelineItemKey(item)} className="my-4" data-run-timeline-item="commentary">
              <StructuredDocumentRenderer
                parts={[{ type: 'text', text: item.text }]}
                facts={facts}
                verifiedClaims={verifiedClaims}
                selectedFactId={selectedFactId}
                onFactSelect={onFactSelect}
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
