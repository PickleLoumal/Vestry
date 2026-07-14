import { ChevronRightIcon } from '@/components/ui/Icons'
import { Markdown } from '@/components/widgets'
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
type ToolSemanticIcon = 'skill' | 'read' | 'search' | 'command' | 'tool'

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

const toolDisplay = (item: ToolTimelineItem): Record<string, unknown> | null =>
  asRecord(asRecord(item.step.metadata)?.display)

const resolveToolSemanticIcon = (item: ToolTimelineItem): ToolSemanticIcon => {
  const metadata = asRecord(item.step.metadata)
  const display = toolDisplay(item)
  const collapseKind = nonBlankString(display?.collapse_kind)?.toLowerCase()
  const canonicalToolName = nonBlankString(metadata?.tool) ?? item.toolName
  if (collapseKind === 'skill' || canonicalToolName === 'Skill') {
    return 'skill'
  }
  if (collapseKind === 'read') {
    return 'read'
  }
  if (collapseKind === 'search') {
    return 'search'
  }
  const commandMetadata = [display?.group, display?.tag, display?.user_facing_name]
    .map(nonBlankString)
    .filter((value): value is string => value !== null)
  if (commandMetadata.some((value) => /\b(command|shell|terminal)\b/i.test(value))) {
    return 'command'
  }
  return 'tool'
}

const semanticIcon = {
  skill: BookOpen01Icon,
  read: BookOpen01Icon,
  search: Search01Icon,
  command: ComputerTerminal01Icon,
  tool: Wrench01Icon,
} as const

const isToolTerminal = (item: ToolTimelineItem): boolean => {
  const metadata = asRecord(item.step.metadata)
  const status = nonBlankString(metadata?.status)?.toLowerCase()
  const displayState = nonBlankString(toolDisplay(item)?.state)?.toLowerCase()
  return (
    status === 'success' ||
    status === 'error' ||
    displayState === 'success' ||
    displayState === 'error' ||
    /^(Completed|Failed|Generated)\b/.test(item.step.action)
  )
}

const formatPhraseList = (items: string[]): string => {
  if (items.length <= 1) {
    return items[0] ?? ''
  }
  if (items.length === 2) {
    return `${items[0]} and ${items[1]}`
  }
  return `${items.slice(0, -1).join(', ')}, and ${items.at(-1)}`
}

const ACTIVE_DISPLAY_VERBS = new Set([
  'calling',
  'searching',
  'reading',
  'listing',
  'loading',
  'fetching',
  'running',
  'calculating',
  'checking',
  'analyzing',
  'comparing',
])

const COMPLETED_DISPLAY_VERBS = new Set([
  'searched',
  'read',
  'listed',
  'loaded',
  'fetched',
  'ran',
  'calculated',
  'checked',
  'analyzed',
  'compared',
  'generated',
  'prepared',
  'retrieved',
  'found',
  'saved',
  'updated',
  'created',
])

const summarizeParallelTools = (
  tools: ToolTimelineItem[],
  size: number,
  active: boolean,
  semanticKinds: ToolSemanticIcon[]
): string => {
  const skillCount = semanticKinds.filter((kind) => kind === 'skill').length
  const allCallsObserved = tools.length === size
  if (allCallsObserved && skillCount === size) {
    return active
      ? `Learning ${size} ${size === 1 ? 'skill' : 'skills'}`
      : `Learned ${size} ${size === 1 ? 'skill' : 'skills'}`
  }

  const includesSkill = skillCount > 0
  const fallback = includesSkill
    ? active
      ? `Running ${size} activities`
      : `Completed ${size} activities`
    : active
      ? `Running ${size} tools`
      : `Ran ${size} tools`
  const firstKind = semanticKinds[0]
  const hasMixedSemanticIcons = semanticKinds.some((kind) => kind !== firstKind)
  if (hasMixedSemanticIcons) {
    return fallback
  }
  const labels = tools.map((item) => nonBlankString(toolDisplay(item)?.label))
  if (labels.some((label) => label === null)) {
    return fallback
  }
  const parsed = (labels as string[]).map((label) => {
    const match = label.match(/^([A-Za-z][A-Za-z-]*)\s+(.+)$/)
    return match ? { verb: match[1], detail: match[2].trim() } : null
  })
  if (parsed.some((item) => item === null)) {
    return fallback
  }
  const phrases = parsed as Array<{ verb: string; detail: string }>
  const verb = phrases[0]?.verb ?? ''
  const allowedVerbs = active ? ACTIVE_DISPLAY_VERBS : COMPLETED_DISPLAY_VERBS
  if (
    !verb ||
    !allowedVerbs.has(verb.toLowerCase()) ||
    phrases.some((phrase) => phrase.verb.toLowerCase() !== verb.toLowerCase())
  ) {
    return fallback
  }
  const details = [...new Set(phrases.map((phrase) => phrase.detail).filter(Boolean))]
  const summary = `${verb} ${formatPhraseList(details)}`
  return details.length > 0 && summary.length <= 72 ? summary : fallback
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
  return segments
}

const ParallelToolGroup = ({
  groupId,
  size,
  tools,
  renderItem,
}: {
  groupId: string
  size: number
  tools: ToolTimelineItem[]
  renderItem: (item: NonCommentaryTimelineItem) => ReactNode
}) => {
  const panelId = useId()
  const [userExpanded, setUserExpanded] = useState<boolean | null>(null)
  const active = tools.length < size || tools.some((item) => !isToolTerminal(item))
  const expanded = userExpanded ?? active
  const childIconKinds = tools.map(resolveToolSemanticIcon)
  const firstIconKind = childIconKinds[0] ?? 'tool'
  const hasMixedSemanticIcons = childIconKinds.some((kind) => kind !== firstIconKind)
  const summaryIconKind = hasMixedSemanticIcons ? 'tool' : firstIconKind
  const summary = summarizeParallelTools(tools, size, active, childIconKinds)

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

      <div id={panelId} hidden={!expanded} className="mt-2 space-y-3 pl-6">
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
                icon={semanticIcon[childIconKinds[index] ?? 'tool']}
                size={14}
                strokeWidth={1.6}
                aria-hidden
              />
            </span>
            <div className="min-w-0 flex-1">{renderItem(item)}</div>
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
}: {
  items: RunTimelineItem[]
  messageScopeId: string
  renderItem: (item: NonCommentaryTimelineItem) => ReactNode
}) => {
  if (items.length === 0) {
    return null
  }

  return (
    <div className="max-w-5xl" data-run-activity-timeline>
      {buildTimelineSegments(items).map((segment) => {
        if (segment.kind === 'parallel_tool_group') {
          return (
            <ParallelToolGroup
              key={`parallel:${segment.stableKey}`}
              groupId={segment.groupId}
              size={segment.size}
              tools={segment.tools}
              renderItem={renderItem}
            />
          )
        }

        const { item } = segment
        if (item.kind === 'commentary') {
          return (
            <div key={timelineItemKey(item)} className="my-4" data-run-timeline-item="commentary">
              <Markdown
                content={item.text}
                scopeId={`${messageScopeId}-commentary-${item.itemId}`}
                showFormulaAccordion={false}
              />
            </div>
          )
        }

        const renderedItem = renderItem(item)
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
