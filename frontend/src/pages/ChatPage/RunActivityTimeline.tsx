import { ChevronRightIcon } from '@/components/ui/Icons'
import { StructuredDocumentRenderer } from '@/components/widgets'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import type { FactRow, NormalizedToolDisplay, VerifiedClaim } from '@/shared/api/streaming'
import {
  BookOpen01Icon,
  ComputerTerminal01Icon,
  Search01Icon,
  Wrench01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useId, useState } from 'react'
import type { ReactNode } from 'react'
import type { RunTimelineItem } from './types'

type ToolTimelineItem = Extract<RunTimelineItem, { kind: 'tool' }>
type NonCommentaryTimelineItem = Exclude<RunTimelineItem, { kind: 'commentary' }>
type TimelineRenderContext = { isActive: boolean }
type ToolCapability = NormalizedToolDisplay['capability_kind']
type ToolSemanticIcon = ToolCapability | 'mixed'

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

const semanticIcon = {
  skill: BookOpen01Icon,
  read: BookOpen01Icon,
  search: Search01Icon,
  command: ComputerTerminal01Icon,
  analysis: Wrench01Icon,
  action: Wrench01Icon,
  legacy_unknown: Wrench01Icon,
  mixed: Wrench01Icon,
} as const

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

const capabilityPhrase = (capability: ToolCapability, count: number, active: boolean): string => {
  const plural = (singular: string, pluralForm = `${singular}s`) =>
    count === 1 ? singular : pluralForm
  switch (capability) {
    case 'skill':
      return `${active ? 'Learning' : 'Learned'} ${count} ${plural('skill')}`
    case 'read':
      return `${active ? 'Reading' : 'Read'} ${count} ${plural('book')}`
    case 'search':
      return `${active ? 'Searching' : 'Searched'} ${count} ${plural('source')}`
    case 'command':
      return `${active ? 'Running' : 'Ran'} ${count} ${plural('command')}`
    case 'action':
      return `${active ? 'Running' : 'Completed'} ${count} ${plural('action')}`
    case 'analysis':
      return `${active ? 'Loading' : 'Loaded'} ${count} ${plural('tool')}`
    case 'legacy_unknown':
      return `${active ? 'Running' : 'Ran'} ${count} ${plural('tool')}`
  }
}

const summarizeParallelTools = (
  tools: ToolTimelineItem[],
  size: number,
  active: boolean
): string => {
  const orderedCounts = new Map<ToolCapability, number>()
  for (const item of tools) {
    const capability = resolveToolCapability(item)
    orderedCounts.set(capability, (orderedCounts.get(capability) ?? 0) + 1)
  }
  const notYetObserved = Math.max(0, size - tools.length)
  if (notYetObserved > 0) {
    orderedCounts.set('legacy_unknown', (orderedCounts.get('legacy_unknown') ?? 0) + notYetObserved)
  }

  return [...orderedCounts.entries()]
    .map(([capability, count], index) => {
      const phrase = capabilityPhrase(capability, count, active)
      return index === 0 ? phrase : `${phrase.charAt(0).toLowerCase()}${phrase.slice(1)}`
    })
    .join(', ')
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
  const childIconKinds = tools.map(resolveToolCapability)
  const firstIconKind = childIconKinds[0] ?? 'legacy_unknown'
  const hasMixedSemanticIcons = childIconKinds.some((kind) => kind !== firstIconKind)
  const summaryIconKind: ToolSemanticIcon = hasMixedSemanticIcons ? 'mixed' : firstIconKind
  const summary = summarizeParallelTools(tools, size, active)

  return (
    <div
      className="my-4"
      data-run-timeline-item="tool_group"
      data-parallel-tool-group={groupId}
      data-testid={`parallel-tool-group-${groupId}`}
    >
      <button
        type="button"
        className="group flex w-full items-center gap-2 text-left text-[13px] leading-relaxed text-zinc-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300/70"
        aria-expanded={expanded}
        aria-controls={panelId}
        onClick={() => setUserExpanded((current) => !(current ?? active))}
      >
        <span
          className="inline-flex size-4 shrink-0 items-center justify-center text-zinc-400"
          data-tool-group-summary-icon={summaryIconKind}
        >
          <HugeiconsIcon
            icon={semanticIcon[summaryIconKind]}
            size={14}
            strokeWidth={1.6}
            aria-hidden
          />
        </span>
        <span className="min-w-0 flex-1 truncate">{summary}</span>
        <span
          aria-hidden="true"
          className={`inline-flex size-4 shrink-0 items-center justify-center text-zinc-400 transition-transform duration-150 ease-out ${expanded ? 'rotate-90' : ''}`}
        >
          <ChevronRightIcon className="size-3" strokeWidth={1.5} />
        </span>
      </button>

      <div id={panelId} hidden={!expanded} className="mt-2 space-y-3">
        {tools.map((item, index) => (
          <div
            key={item.callId}
            className="flex min-w-0 items-start gap-2"
            data-run-timeline-item="tool"
            data-call-id={item.callId}
          >
            <span
              className="mt-0.5 inline-flex size-4 shrink-0 items-center justify-center text-zinc-400"
              data-tool-group-child-icon={childIconKinds[index]}
            >
              <HugeiconsIcon
                icon={semanticIcon[childIconKinds[index] ?? 'legacy_unknown']}
                size={14}
                strokeWidth={1.6}
                aria-hidden
              />
            </span>
            <div className="min-w-0 flex-1">
              {renderItem(item, { isActive: isActive && index === tools.length - 1 })}
            </div>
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
