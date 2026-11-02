import { AnswerFollowUps } from './AnswerFollowUps'
import { WebSearchActivity } from './WebSearchActivity'
import { SourceFavicon } from '@/components/widgets/SourceFavicon'
import { VestryIcon } from '@/components/icons/VestryIcon'
import { toastIcons } from '@/components/ui/toast-icons'
import type { ProposalCardProps } from '@/components/tool-permission/ToolPermissionCard/types'
import { AccountReconciliationProposalStack } from '@/components/tool-permission/ToolPermissionCard/accountReconciliation'
import { VestryLogo } from '@/components/brand/VestryLogo'
import { IconSwapPair } from '@/components/ui/icon-swap'
import { VestryCard } from '@/components/ui/VestryCard'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import {
  AttributedAnswerRenderer,
  isPendingAnswerItemId,
  pendingAnswerItemId,
} from '@/components/widgets'
import { postHocVerificationWaveDurationMs } from '@/lib/postHocVerificationAnimation'
import { hasPostHocVerifiableNumericEvidence } from '@/lib/postHocVerificationCoverage'
import { customFetch } from '@/shared/api/fetcher'
import type {
  PostHocVerificationRecord,
  PostHocVerificationResult,
} from '@/shared/api/posthocVerification'
import { parsePostHocVerificationRecord } from '@/shared/api/posthocVerification'
import {
  CheckmarkCircle01Icon,
  Copy01Icon,
  Refresh01Icon,
  SecurityCheckIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  type AnswerBlock,
  attributedAnswerDisplayText,
  evidenceDisplayValue,
} from '@vestry/runtime-contracts'
import {
  type ReactElement,
  type ReactNode,
  memo,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { toast } from 'sonner'
import { collectChatSources, type ChatSourceBrowseEntry } from './chatSources'
import { ASK_USER_QUESTION_TOOL_NAME } from './AskQuestionCard'
import { RunActivityTimeline } from './RunActivityTimeline'
import type { RunTimelineRenderContext } from './RunActivityTimeline'
import { ThinkingBlock, ToolActivityRow } from './ThinkingBlock'
import { ThinkingTimelineRow } from './ThinkingTimelineRow'
import { ToolPermissionCard } from './ToolPermissionCard'
import { ChatSourceAttachment } from './ChatCsvPreview'
import { MessageTimestamp } from './MessageTimestamp'
import { GoodResponseIcon } from './GoodResponseIcon'
import { BadResponseIcon } from './BadResponseIcon'
import { proposalSource } from './chatWorkspaceFiles'
import { SteeringUserMessageBubble } from './TranscriptRow'
import { resolveTimelineToolPermission } from './chatStreamUtils'
import { copyTextToClipboard } from './clipboard'
import type { ChatMessage, MessageFeedback, RunTimelineItem, ToolPermissionState } from './types'

// Shared empties keep the derived `useMemo`s and child `memo` comparisons
// stable on rows whose optional collections are absent.
const NO_THINKING_STEPS: NonNullable<ChatMessage['thinkingSteps']> = []
const NO_RUN_TIMELINE: NonNullable<ChatMessage['runTimeline']> = []
const NO_PROPOSAL_GROUPS: NonNullable<ChatMessage['proposalGroups']> = []
const NO_TOOL_PERMISSIONS: NonNullable<ChatMessage['toolPermissions']> = []

/** Resolved permissions echoed on the *next* assistant message use empty arguments; hide those without dropping the original request card (still has payload). */
const shouldShowToolPermissionCard = (permission: ToolPermissionState): boolean => {
  if (permission.status === 'pending') {
    return true
  }
  return Object.keys(permission.arguments ?? {}).length > 0
}

export interface StructuredStrategistRowProps {
  msg: ChatMessage
  dockedToolPermissionCallId?: string
  proposalDecisionContainer?: HTMLElement | null
  proposalDecisionSources?: ReadonlyMap<string, { messageId: number }>
  onApproveProposalGroup?: (
    messageId: number,
    groupId: string,
    version: number
  ) => Promise<void> | void
  onApproveProposalGroupItem?: (
    messageId: number,
    groupId: string,
    itemId: string,
    version: number,
    patch: Record<string, unknown>,
    supersedePendingSiblings: boolean
  ) => Promise<void> | void
  onRejectProposalGroup?: (
    messageId: number,
    groupId: string,
    version: number
  ) => Promise<void> | void
  onRejectProposalGroupItem?: (
    messageId: number,
    groupId: string,
    itemId: string,
    version: number
  ) => Promise<void> | void
  onEditProposalGroupItem?: ProposalCardProps['onEditProposalGroupItem']
  onToolPermissionDecision: (
    messageId: number,
    permission: NonNullable<ChatMessage['toolPermissions']>[number],
    approved: boolean,
    answers?: Record<string, string>
  ) => Promise<void> | void
  onAskUserQuestionSubmit?: (
    messageId: number,
    permission: NonNullable<ChatMessage['toolPermissions']>[number],
    answers: Record<string, string>
  ) => Promise<void> | void
  onFeedback?: (
    messageId: number,
    feedback: MessageFeedback | null,
    /** Resolves true after the effect finishes, false if cancelled or unmounted. */
    animationComplete?: Promise<boolean>
  ) => Promise<void> | void
  onRegenerate?: (messageId: number) => Promise<void> | void
  showLogo?: boolean
}

const getDomain = (url: string): string => {
  try {
    return new URL(url).hostname.replace('www.', '')
  } catch {
    return url.slice(0, 30)
  }
}

const isPendingTimelineInteraction = (item: RunTimelineItem, msg: ChatMessage): boolean => {
  if (item.kind !== 'permission' && item.kind !== 'ask_question') {
    return false
  }
  const current = (msg.toolPermissions ?? []).find(
    (permission) => permission.callId === item.callId
  )
  return (current?.status ?? item.permission.status) === 'pending'
}

/** Live turns become complete only after their canonical terminal frame. */
const isTurnComplete = (msg: ChatMessage): boolean =>
  msg.streamComplete === true || (msg.streamComplete === undefined && msg.isLoading !== true)

type ProposalGroup = NonNullable<ChatMessage['proposalGroups']>[number]
const mergedProposalGroups = new WeakMap<RunTimelineItem[], WeakMap<ProposalGroup[], ProposalGroup[]>>()

/**
 * Keep the proposal's first timeline position while resolving its card from the newest snapshot.
 * Session hydration may carry a later version/status than the immutable event snapshot, and live
 * projection may briefly expose both surfaces. One ordered map handles both paths without duplicate
 * cards or history-only ordering drift.
 */
export const mergeProposalGroupsForDisplay = (
  runTimeline: RunTimelineItem[] = NO_RUN_TIMELINE,
  hydratedGroups: ProposalGroup[] = NO_PROPOSAL_GROUPS
): ProposalGroup[] => {
  let hydrated = mergedProposalGroups.get(runTimeline)
  const cached = hydrated?.get(hydratedGroups)
  if (cached) return cached
  const orderedIds: string[] = []
  const latestById = new Map<string, ProposalGroup>()

  const upsert = (group: ProposalGroup) => {
    if (!latestById.has(group.group_id)) {
      orderedIds.push(group.group_id)
    }
    const current = latestById.get(group.group_id)
    // The later source wins on an equal version. Hydrated groups are processed after timeline
    // snapshots, so same-version status/approval timestamps from the API remain authoritative.
    if (!current || group.version >= current.version) {
      latestById.set(group.group_id, group)
    }
  }

  runTimeline.forEach((item) => {
    if (item.kind === 'proposal') {
      upsert(item.proposalGroup)
    }
  })
  hydratedGroups.forEach(upsert)

  const result = orderedIds.flatMap((groupId) => {
    const group = latestById.get(groupId)
    return group ? [group] : []
  })
  if (!hydrated) {
    hydrated = new WeakMap()
    mergedProposalGroups.set(runTimeline, hydrated)
  }
  hydrated.set(hydratedGroups, result)
  return result
}

const proposalActivityNoun = (group: ProposalGroup): string => {
  const count = Math.max(1, group.items.length)
  const plural = count === 1 ? '' : 's'
  switch (group.kind) {
    case 'transaction_change':
      return `${count} transaction ${count === 1 ? 'change' : 'changes'}`
    case 'transaction_batch':
      return `${count} transaction proposal${plural}`
    case 'budget_plan':
      return `${count} budget proposal${plural}`
    case 'create_subscription':
    case 'subscription_change':
      return `${count} subscription proposal${plural}`
    case 'create_installment':
      return `${count} installment proposal${plural}`
    case 'goal':
      return `${count} goal proposal${plural}`
    case 'goal_funds':
      return `${count} goal funds proposal${plural}`
    default:
      return `${count} proposal${plural}`
  }
}

const proposalActivityAction = (group: ProposalGroup): string => {
  const noun = proposalActivityNoun(group)
  switch (group.status) {
    case 'approved':
      return `Approved ${noun}`
    case 'partially_approved':
      return `Partially approved ${noun}`
    case 'rejected':
      return `Rejected ${noun}`
    case 'failed':
      return `Failed ${noun}`
    case 'expired':
      return `Expired ${noun}`
    default:
      return `Prepared ${noun}`
  }
}

const workActivityCount = (value: unknown): number | null =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : null

type WorkActivityItem = Extract<RunTimelineItem, { kind: 'work_activity' }>

const WORK_ACTIVITY_COPY: Record<
  Exclude<WorkActivityItem['activityKey'], 'web_search'>,
  Record<WorkActivityItem['status'], string>
> = {
  context_compaction: {
    started: 'Compacting context',
    completed: 'Compacted context',
    failed: 'Could not compact context',
  },
  preparing: {
    started: 'Preparing your request',
    completed: 'Prepared your request',
    failed: 'Could not prepare your request',
  },
  reviewing_context: {
    started: 'Reviewing relevant context',
    completed: 'Reviewed relevant context',
    failed: 'Could not review relevant context',
  },
  matching_capabilities: {
    started: 'Matching relevant capabilities',
    completed: 'Checked relevant capabilities',
    failed: 'Could not match relevant capabilities',
  },
  assembling_context: {
    started: 'Assembling analysis context',
    completed: 'Assembled analysis context',
    failed: 'Could not assemble analysis context',
  },
  preparing_verification: {
    started: 'Preparing source verification',
    completed: 'Prepared source verification',
    failed: 'Could not prepare source verification',
  },
  composing_answer: {
    started: 'Preparing answer',
    completed: 'Prepared answer',
    failed: 'Could not prepare answer',
  },
  checking_evidence: {
    started: 'Evidence checking',
    completed: 'Evidence checked',
    failed: 'Could not check evidence',
  },
  starting_analysis: {
    started: 'Starting model analysis',
    completed: 'Started model analysis',
    failed: 'Could not start model analysis',
  },
}

const workActivityAction = (item: WorkActivityItem): string => {
  if (item.activityKey === 'web_search') return 'Searching the web'
  if (item.activityKey === 'checking_evidence') {
    const checked = workActivityCount(item.metadata.checked_mention_count)
    const total = workActivityCount(item.metadata.total_mention_count)
    const progress = checked !== null && total !== null && total > 0 ? ` ${checked}/${total}` : ''
    if (item.status === 'started') return `Evidence checking${progress}`
    if (item.status === 'failed') return 'Evidence checks failed'
    return `Evidence checked${progress}${item.metadata.verification_status === 'flagged' ? ' · Issues flagged' : ''}`
  }
  if (item.status !== 'completed') return WORK_ACTIVITY_COPY[item.activityKey][item.status]

  if (item.activityKey === 'reviewing_context') {
    const count = workActivityCount(item.metadata.item_count)
    if (count !== null && count > 0) {
      return `Reviewed ${count} relevant ${count === 1 ? 'item' : 'items'}`
    }
  }
  if (item.activityKey === 'matching_capabilities') {
    const count = workActivityCount(item.metadata.match_count)
    if (count !== null && count > 0) {
      return `Matched ${count} ${count === 1 ? 'skill' : 'skills'}`
    }
  }
  return WORK_ACTIVITY_COPY[item.activityKey].completed
}

const ThinkingSection = memo(function ThinkingSection({
  msg,
  thinkingSteps,
  renderRunItem,
  runTimelineOverride,
  messageScopeId,
}: {
  msg: ChatMessage
  thinkingSteps: NonNullable<ChatMessage['thinkingSteps']>
  renderRunItem: (
    item: Exclude<RunTimelineItem, { kind: 'commentary' }>,
    context: RunTimelineRenderContext
  ) => ReactElement | null
  runTimelineOverride?: NonNullable<ChatMessage['runTimeline']>
  messageScopeId?: string
}) {
  const allRunTimeline = runTimelineOverride ?? msg.runTimeline ?? NO_RUN_TIMELINE
  const preparingAnswer = Boolean(
    msg.answerItemId && !msg.content && !msg.document && !isTurnComplete(msg)
  )
  const runTimeline = useMemo(() => {
    const items = allRunTimeline.filter(
      (item): item is Exclude<RunTimelineItem, { kind: 'work_update' } | { kind: 'error' }> =>
        item.kind !== 'work_update' && item.kind !== 'error'
    )
    // The canonical answer start arrives while its body is still private.
    // Reuse the checking row's identity so that real verification replaces it.
    if (preparingAnswer && !items.some(
      (item) => item.kind === 'work_activity' && item.activityKey === 'checking_evidence'
    )) {
      items.push({
        kind: 'work_activity',
        itemId: `${msg.interactionId}:checking-evidence`,
        activityKey: 'composing_answer',
        status: 'started',
        metadata: {},
      })
    }
    return items
  }, [allRunTimeline, preparingAnswer, msg.interactionId])
  // A row with no recorded start keeps its first-render clock rather than
  // minting a new `startTime` — and defeating ThinkingBlock's memo — each pass.
  const startTime = useMemo(() => msg.thinkingStartTime ?? Date.now(), [msg.thinkingStartTime])
  const hasWorkUpdate = allRunTimeline.some((item) => item.kind === 'work_update')
  const hasCanonicalAnswer = Boolean(msg.document && msg.attribution)
  const turnComplete = isTurnComplete(msg)
  // Draft previews may be retracted while the authoring loop continues.
  // Only a verified document or the turn terminal can finish the work block.
  const workComplete = turnComplete || hasCanonicalAnswer

  if (runTimeline.length > 0) {
    const hasPendingInteraction = runTimeline.some((item) =>
      isPendingTimelineInteraction(item, msg)
    )
    const hasVisibleCompletion =
      hasCanonicalAnswer ||
      msg.content.trim().length > 0 ||
      allRunTimeline.some((item) => item.kind === 'error')
    return (
      <ThinkingBlock
        steps={NO_THINKING_STEPS}
        runTimeline={runTimeline}
        liveEvidence={msg.liveEvidence}
        messageScopeId={messageScopeId ?? `message-${msg.id}`}
        startTime={startTime}
        isComplete={workComplete}
        completedDurationMs={msg.durationMs ?? null}
        renderRunItem={renderRunItem}
        collapseOnComplete={workComplete && !hasPendingInteraction && hasVisibleCompletion}
      />
    )
  }

  if (!workComplete && (msg.isLoading || msg.streamComplete === false || hasWorkUpdate)) {
    return (
      <ThinkingBlock
        steps={thinkingSteps}
        startTime={startTime}
        isComplete={false}
        reasoningText={msg.reasoningText}
      />
    )
  }

  if (thinkingSteps.length === 0) {
    if (msg.thinkingStartTime === undefined) return null
    return (
      <ThinkingBlock
        steps={NO_THINKING_STEPS}
        startTime={startTime}
        isComplete={workComplete}
        completedDurationMs={msg.durationMs ?? null}
        collapseOnComplete={workComplete && (hasCanonicalAnswer || msg.content.trim().length > 0)}
      />
    )
  }

  return (
    <ThinkingBlock
      steps={thinkingSteps}
      startTime={startTime}
      isComplete={workComplete}
      reasoningText={msg.reasoningText}
      completedDurationMs={msg.durationMs ?? null}
    />
  )
})

const NarrativeSection = memo(function NarrativeSection({
  msg,
  renderProposalRef,
  postHocVerification,
  postHocVerificationPending,
  onRevealComplete,
}: {
  msg: ChatMessage
  renderProposalRef: (groupId: string) => ReactNode
  postHocVerification?: PostHocVerificationResult | null
  postHocVerificationPending: boolean
  onRevealComplete: (documentDigest: string) => void
}) {
  const source = useMemo(() => {
    const revealOrigin = msg.answerRevealOrigin ?? (isTurnComplete(msg) ? 'immediate' : 'live')
    if (msg.document && msg.attribution && msg.answerItemId) {
      return {
        kind: 'canonical' as const,
        itemId: msg.answerItemId,
        revealOrigin,
        document: msg.document,
        attribution: msg.attribution,
      }
    }
    if (msg.answerItemId || msg.isLoading || msg.streamComplete === false) {
      return {
        kind: 'preview' as const,
        itemId: msg.answerItemId ?? pendingAnswerItemId(msg.id),
        revealOrigin,
        markdown: msg.content,
        liveEvidence: msg.liveEvidence ?? [],
      }
    }
    return null
  }, [
    msg.answerItemId,
    msg.answerRevealOrigin,
    msg.attribution,
    msg.content,
    msg.document,
    msg.id,
    msg.isLoading,
    msg.liveEvidence,
    msg.streamComplete,
  ])

  const hasTimelineError = (msg.runTimeline ?? NO_RUN_TIMELINE).some(
    (item) => item.kind === 'error'
  )
  if (!hasTimelineError && !msg.isLoading && msg.content.startsWith('Error:')) {
    return (
      <p role="alert" className="max-w-3xl text-[14px] leading-6 text-red-ink">
        {msg.content}
      </p>
    )
  }

  if (source) {
    const isPlaceholder =
      source.kind === 'preview' &&
      isPendingAnswerItemId(source.itemId) &&
      source.markdown.length === 0
    return (
      <div
        className={isPlaceholder ? undefined : 'vestry-chat-markdown mt-4 max-w-5xl'}
        data-final-answer-body={isPlaceholder ? undefined : ''}
        data-answer-surface={source.kind}
      >
        <AttributedAnswerRenderer
          source={source}
          artifacts={msg.artifacts}
          renderProposalRef={renderProposalRef}
          postHocVerification={postHocVerification}
          postHocVerificationPending={postHocVerificationPending}
          streamComplete={msg.streamComplete}
          onRevealComplete={onRevealComplete}
        />
      </div>
    )
  }

  return null
})

const ToolPermissionSection = ({
  visibleToolPermissions,
  toolPermissions,
  messageId,
  onToolPermissionDecision,
}: {
  visibleToolPermissions: ToolPermissionState[]
  toolPermissions: ToolPermissionState[]
  messageId: number
  onToolPermissionDecision: StructuredStrategistRowProps['onToolPermissionDecision']
}) => {
  if (visibleToolPermissions.length === 0) {
    return null
  }

  return (
    <div className="mt-4 max-w-3xl space-y-3">
      {visibleToolPermissions.map((permission) => (
        <ToolPermissionCard
          key={permission.callId}
          permission={permission}
          onDecision={(callId, approved, answers) => {
            const nextPermission =
              toolPermissions.find((candidate) => candidate.callId === callId) ?? permission
            return onToolPermissionDecision(messageId, nextPermission, approved, answers)
          }}
        />
      ))}
    </div>
  )
}

const SourcesGroup = ({ entries }: { entries: ChatSourceBrowseEntry[] }) => {
  const sourceUrls = [...new Set(entries.filter((entry) => !entry.kind).map((entry) => entry.url))]
  if (sourceUrls.length === 0) {
    return null
  }

  return (
    <div className="vestry-type-small inline-flex h-6 cursor-pointer items-center gap-1.5 rounded-full px-1 transition-colors hover:bg-muted focus-within:bg-muted">
      <div className="flex items-center -space-x-1.5">
        {sourceUrls.slice(0, 3).map((url, index) => {
          const domain = getDomain(url)

          return (
            <a
              key={url}
              href={url}
              target="_blank"
              rel="noopener noreferrer"
              title={domain}
              aria-label={`Open source ${domain}`}
              className="relative inline-flex size-4 shrink-0 items-center justify-center outline-none hover:z-10 focus-visible:z-10 focus-visible:ring-2 focus-visible:ring-subtle"
              style={{ zIndex: 10 - index }}
            >
              <SourceFavicon domain={url} />
            </a>
          )
        })}
      </div>
      <span className="shrink-0 text-[11px] leading-4 text-muted-foreground">
        {sourceUrls.length} source{sourceUrls.length > 1 ? 's' : ''}
      </span>
    </div>
  )
}

const AnimatedStrategistLogo = () => (
  <svg
    width="348"
    height="417"
    viewBox="0 0 348 417"
    fill="none"
    xmlns="http://www.w3.org/2000/svg"
    className="size-7 overflow-visible text-disabled"
    role="img"
    aria-label="Vestry work"
  >
    <style>
      {`
        .vestry-thinking-mark {
          filter: drop-shadow(0 2px 3px rgb(0 0 0 / 0.06));
          transform-box: fill-box;
          transform-origin: center;
          animation: vestry-thinking-presence 1800ms cubic-bezier(0.22, 1, 0.36, 1) infinite;
        }

        .vestry-thinking-part {
          transform-box: fill-box;
          transform-origin: center;
          will-change: opacity, transform;
        }

        .vestry-thinking-top {
          animation: vestry-thinking-top 1800ms cubic-bezier(0.18, 0.9, 0.2, 1) infinite;
        }

        .vestry-thinking-inner {
          animation: vestry-thinking-inner 1800ms cubic-bezier(0.18, 0.9, 0.2, 1) infinite;
        }

        .vestry-thinking-left {
          animation: vestry-thinking-left 1800ms cubic-bezier(0.18, 0.9, 0.2, 1) infinite;
        }

        .vestry-thinking-right {
          animation: vestry-thinking-right 1800ms cubic-bezier(0.18, 0.9, 0.2, 1) infinite;
        }

        .vestry-thinking-ridge {
          animation: vestry-thinking-ridge 1800ms cubic-bezier(0.18, 0.9, 0.2, 1) infinite;
        }

        @keyframes vestry-thinking-presence {
          0%, 100% { opacity: 0.5; transform: translateY(1px) scale(0.96); }
          42%, 72% { opacity: 0.82; transform: translateY(0) scale(1); }
        }

        @keyframes vestry-thinking-top {
          0%, 100% { opacity: 0.32; transform: translate(-20px, -12px) rotate(-5deg) scale(0.94); }
          38%, 76% { opacity: 1; transform: translate(0, 0) rotate(0deg) scale(1); }
        }

        @keyframes vestry-thinking-inner {
          0%, 14%, 100% { opacity: 0.28; transform: translate(14px, -10px) rotate(4deg) scale(0.92); }
          46%, 78% { opacity: 0.96; transform: translate(0, 0) rotate(0deg) scale(1); }
        }

        @keyframes vestry-thinking-left {
          0%, 24%, 100% { opacity: 0.28; transform: translate(-28px, 10px) rotate(-4deg) scale(0.91); }
          56%, 82% { opacity: 0.95; transform: translate(0, 0) rotate(0deg) scale(1); }
        }

        @keyframes vestry-thinking-right {
          0%, 28%, 100% { opacity: 0.28; transform: translate(28px, 10px) rotate(4deg) scale(0.91); }
          58%, 82% { opacity: 0.95; transform: translate(0, 0) rotate(0deg) scale(1); }
        }

        @keyframes vestry-thinking-ridge {
          0%, 34%, 100% { opacity: 0.28; transform: translate(16px, 4px) rotate(3deg) scale(0.93); }
          64%, 84% { opacity: 0.94; transform: translate(0, 0) rotate(0deg) scale(1); }
        }

        @media (prefers-reduced-motion: reduce) {
          .vestry-thinking-mark,
          .vestry-thinking-part {
            animation: none;
            opacity: 0.66;
            transform: none;
          }
        }
      `}
    </style>
    <g className="vestry-thinking-mark" fill="currentColor">
      <path
        className="vestry-thinking-part vestry-thinking-left"
        d="M74.6995 116.022C76.999 117.308 84.886 119.541 88.0285 120.604C95.6417 123.18 103.877 126.004 111.399 128.616C116.355 130.338 131.789 134.782 135.379 136.939C136.547 137.641 142.523 158.623 143.391 161.4L158.701 210.797C163.113 224.37 167.394 237.987 171.541 251.645C173.326 257.527 175.174 263.39 177.085 269.232C178.095 272.352 180.512 278.812 180.748 281.847C182.297 301.727 180.432 321.862 181.152 341.802C178.005 340.792 173.746 338.98 170.6 337.717L151.125 329.765L99.967 308.8C91.7747 305.447 82.3007 301.305 74.1552 298.285C74.0167 297.762 73.9165 297.232 73.8552 296.697C73.7032 295.397 73.698 293.945 73.7007 292.632C73.7255 279.897 73.451 267.127 73.8877 254.402C73.9427 252.797 74.009 251.255 74.0155 249.648L74.011 148.894C74.0085 140.078 73.8312 125.809 74.221 116.624C74.4082 116.389 74.5675 116.188 74.6995 116.022Z"
      />
      <path
        className="vestry-thinking-part vestry-thinking-right"
        d="M297.87 119.167C298.065 119.773 297.668 141.853 297.675 144.683L297.613 217.5C297.785 243.179 297.74 268.86 297.473 294.54C297.453 295.753 297.39 297.222 296.983 298.362C293.445 300.13 289.153 301.522 285.403 303.08C256.75 314.98 228.103 326.857 199.287 338.362C196.389 339.52 193.536 340.962 190.59 341.9C190.29 340.897 190.318 331.155 190.316 329.503C190.234 318.705 190.352 307.907 190.672 297.115C190.794 292.982 190.79 288.222 191.157 284.142C194.975 282.035 218.223 273.707 219.526 271.622C225.297 262.387 231.241 249.708 236.262 239.782L267.958 177.314L287.673 138.97C291.16 132.218 294.578 126.084 297.87 119.167Z"
      />
      <path
        className="vestry-thinking-part vestry-thinking-ridge"
        d="M199.157 140.944C200.601 136.743 206.429 126.226 208.67 121.71L219.023 100.54C220.035 98.4515 224.727 87.916 226.153 87.093C228.556 87.45 238.952 91.2698 241.744 92.2335L277.2 104.5C280.742 105.711 289.205 108.886 292.38 109.691C291.342 112.883 287.245 119.614 285.44 123.101L269.315 154.413L242.012 207.87C237.438 217.135 232.796 226.367 228.089 235.565C226.911 237.819 216.883 257.318 216.388 257.57C215.589 255.995 215.784 254.173 215.525 252.483C215.688 249.363 215.467 243.971 215.459 240.639L215.351 212.307L215.352 183.207C215.371 176.578 215.55 168.82 215.129 162.282C215.056 161.638 214.985 160.75 214.856 160.138C212.226 156.976 200.392 143.595 199.157 140.944Z"
      />
      <path
        className="vestry-thinking-part vestry-thinking-top"
        d="M184.879 73.5227C188.076 73.2632 208.466 81.6902 214.005 82.6902C208.774 86.392 201.041 90.6442 195.314 94.0872L157.807 116.361C153.966 118.629 150.151 120.941 146.363 123.295C144.077 124.713 141.092 126.731 138.671 127.749C131.861 125.682 125.113 123.416 118.435 120.957C115.167 119.874 82.7585 109.012 82.5505 108.799C82.979 108.269 84.0352 107.742 84.6825 107.554C90.9587 105.728 97.1042 103.523 103.276 101.393L184.879 73.5227Z"
      />
      <path
        className="vestry-thinking-part vestry-thinking-inner"
        d="M211.054 95.2441C211.198 95.3826 211.169 95.4719 211.236 95.7331C206.722 104.558 202.295 113.428 197.955 122.34C196.002 126.382 192.266 135.999 189.75 138.974C188.086 140.941 157.485 159.685 154.045 161.112C152.943 160.41 152.101 156.96 151.659 155.562C149.486 148.087 147.432 143.035 145.56 134.9C149.831 131.944 156.546 128.323 161.187 125.533L194.999 105.223C199.791 102.343 206.705 98.4366 211.054 95.2441Z"
      />
    </g>
  </svg>
)

const StrategistRowLogo = ({ active }: { active: boolean }) => (
  <div
    aria-hidden="true"
    className="pointer-events-none absolute top-4 -left-10 hidden size-7 items-center justify-center md:flex"
    data-testid="strategist-row-logo"
  >
    {active ? <AnimatedStrategistLogo /> : <VestryLogo variant="muted" className="size-7" />}
  </div>
)

/** Bottom toolbar: copy → feedback → more → sources (left-aligned, reference layout). */
function MessageFooterIconTooltip({
  label,
  children,
}: {
  label: string
  children: ReactElement
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent
        side="top"
        className="mb-0.5"
      >
        {label}
      </TooltipContent>
    </Tooltip>
  )
}

const verificationButtonLabel = (
  verification: PostHocVerificationResult | null | undefined,
  pending: boolean
): string => {
  if (pending) return 'Verifying cited numbers'
  if (verification?.status === 'passed') {
    return `Verified ${verification.checkedNumericEvidenceCount} cited numbers`
  }
  if (verification?.status === 'failed') return 'Citation verification found issues'
  if (verification?.status === 'unverifiable') {
    return 'Some citations lack generation-time proofs'
  }
  return 'Verify cited numbers'
}

const PostHocVerificationButton = ({
  visible,
  verification,
  pending,
  className,
  onVerify,
}: {
  visible: boolean
  verification?: PostHocVerificationResult | null
  pending: boolean
  className: string
  onVerify: () => Promise<void>
}) => {
  if (!visible) return null
  return (
    <MessageFooterIconTooltip label={verificationButtonLabel(verification, pending)}>
      <button
        type="button"
        aria-label="Verify cited numbers"
        aria-pressed={verification != null}
        className={className}
        disabled={pending}
        onClick={() => {
          void onVerify()
        }}
      >
        <HugeiconsIcon icon={SecurityCheckIcon} size={15} strokeWidth={1.6} aria-hidden />
      </button>
    </MessageFooterIconTooltip>
  )
}

const MessageFooterToolbar = ({
  sourceEntries,
  msg,
  onFeedback,
  onRegenerate,
  postHocVerification,
  verificationPending,
  onVerifyCitations,
}: {
  sourceEntries: ChatSourceBrowseEntry[]
  msg: ChatMessage
  onFeedback?: StructuredStrategistRowProps['onFeedback']
  onRegenerate?: StructuredStrategistRowProps['onRegenerate']
  postHocVerification?: PostHocVerificationResult | null
  verificationPending: boolean
  onVerifyCitations: () => Promise<void>
}) => {
  const showToolbar = !msg.isLoading && msg.streamComplete !== false
  const showFeedback = showToolbar && !!msg.interactionId && !!onFeedback
  const showRegenerate = showToolbar && !!msg.interactionId && !!onRegenerate
  const canVerify = !!msg.interactionId && hasPostHocVerifiableNumericEvidence(msg.attribution)

  const textToCopy = useMemo(() => {
    return msg.document && msg.attribution
      ? attributedAnswerDisplayText({
          document: msg.document,
          attribution: msg.attribution,
        }).trim()
      : msg.content.trim()
  }, [msg.content, msg.document, msg.attribution])

  const [copyIconState, setCopyIconState] = useState<'a' | 'b'>('a')
  const [positiveFeedbackBurst, setPositiveFeedbackBurst] = useState(0)
  const [negativeFeedbackGloom, setNegativeFeedbackGloom] = useState(0)
  const negativeFeedbackCompletionRef = useRef<((completed: boolean) => void) | null>(null)
  const copyRevertTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const finishNegativeFeedbackAnimation = useCallback(() => {
    negativeFeedbackCompletionRef.current?.(true)
    negativeFeedbackCompletionRef.current = null
    setNegativeFeedbackGloom(0)
  }, [])

  useEffect(() => {
    if (!negativeFeedbackGloom) return
    const preference = window.matchMedia?.('(prefers-reduced-motion: reduce)')
    const finishIfReduced = () => {
      if (preference?.matches) finishNegativeFeedbackAnimation()
    }
    preference?.addEventListener('change', finishIfReduced)
    finishIfReduced()
    return () => preference?.removeEventListener('change', finishIfReduced)
  }, [negativeFeedbackGloom, finishNegativeFeedbackAnimation])

  useEffect(() => {
    return () => {
      negativeFeedbackCompletionRef.current?.(false)
      negativeFeedbackCompletionRef.current = null
      if (copyRevertTimeoutRef.current !== null) {
        clearTimeout(copyRevertTimeoutRef.current)
      }
    }
  }, [])

  const handleCopyResponse = useCallback(async () => {
    if (copyRevertTimeoutRef.current !== null) {
      clearTimeout(copyRevertTimeoutRef.current)
      copyRevertTimeoutRef.current = null
    }
    try {
      await copyTextToClipboard(textToCopy)
      setCopyIconState('b')
      copyRevertTimeoutRef.current = setTimeout(() => {
        setCopyIconState('a')
        copyRevertTimeoutRef.current = null
      }, 2000)
      toast.success('Copied', { icon: toastIcons.copy })
    } catch {
      toast.error('Could not copy', {
        description: 'Clipboard permission may be blocked.',
      })
    }
  }, [textToCopy])

  const feedback = msg.feedback ?? null
  const iconButtonClass = (active: boolean, verified = false): string =>
    [
      'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded p-0 transition-colors',
      'disabled:cursor-not-allowed disabled:opacity-50',
      verified
        ? 'text-amber-ink hover:bg-amber-soft hover:text-amber-ink'
        : active
          ? 'text-foreground'
          : 'text-subtle hover:bg-muted hover:text-strong',
    ].join(' ')

  const inactiveIcon = iconButtonClass(false)

  if (!showToolbar) {
    return null
  }

  return (
    <TooltipProvider delayDuration={150}>
      <div className="mt-4 flex max-w-5xl flex-wrap items-center gap-0">
        <MessageFooterIconTooltip label={copyIconState === 'b' ? 'Copied' : 'Copy'}>
          <button
            type="button"
            aria-label={copyIconState === 'b' ? 'Copied' : 'Copy response'}
            className={inactiveIcon}
            disabled={textToCopy.length === 0}
            onClick={() => {
              void handleCopyResponse()
            }}
          >
            <IconSwapPair
              state={copyIconState}
              iconA={<VestryIcon name="copy" classicIcon={Copy01Icon} size={15} aria-hidden />}
              iconB={
                <HugeiconsIcon
                  icon={CheckmarkCircle01Icon}
                  size={15}
                  strokeWidth={1.6}
                  aria-hidden
                />
              }
            />
          </button>
        </MessageFooterIconTooltip>

        {showFeedback ? (
          <>
            <MessageFooterIconTooltip label="Good response">
              <button
                type="button"
                aria-label="like response"
                aria-pressed={feedback === 'up'}
                className={iconButtonClass(feedback === 'up')}
                onClick={() => {
                  const nextFeedback = feedback === 'up' ? null : 'up'
                  negativeFeedbackCompletionRef.current?.(false)
                  negativeFeedbackCompletionRef.current = null
                  setNegativeFeedbackGloom(0)
                  if (
                    nextFeedback === 'up' &&
                    !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
                  ) {
                    setPositiveFeedbackBurst((current) => current + 1)
                  } else {
                    setPositiveFeedbackBurst(0)
                  }
                  void onFeedback?.(msg.id, nextFeedback)
                }}
              >
                <GoodResponseIcon
                  active={feedback === 'up'}
                  burst={positiveFeedbackBurst}
                  onBurstComplete={() => setPositiveFeedbackBurst(0)}
                />
              </button>
            </MessageFooterIconTooltip>
            <MessageFooterIconTooltip label="Bad response">
              <button
                type="button"
                aria-label="dislike response"
                aria-pressed={feedback === 'down'}
                className={iconButtonClass(feedback === 'down')}
                onClick={() => {
                  const nextFeedback = feedback === 'down' ? null : 'down'
                  setPositiveFeedbackBurst(0)
                  negativeFeedbackCompletionRef.current?.(false)
                  negativeFeedbackCompletionRef.current = null
                  if (
                    nextFeedback === 'down' &&
                    !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
                  ) {
                    const animationComplete = new Promise<boolean>((resolve) => {
                      negativeFeedbackCompletionRef.current = resolve
                    })
                    setNegativeFeedbackGloom((current) => current + 1)
                    void onFeedback?.(msg.id, nextFeedback, animationComplete)
                  } else {
                    setNegativeFeedbackGloom(0)
                    void onFeedback?.(msg.id, nextFeedback)
                  }
                }}
              >
                <BadResponseIcon
                  active={feedback === 'down'}
                  gloom={negativeFeedbackGloom}
                  onGloomComplete={finishNegativeFeedbackAnimation}
                />
              </button>
            </MessageFooterIconTooltip>
          </>
        ) : null}

        {showRegenerate ? (
          <MessageFooterIconTooltip label="Regenerate response">
            <button
              type="button"
              aria-label="Regenerate response"
              className={inactiveIcon}
              onClick={() => {
                void onRegenerate?.(msg.id)
              }}
            >
              <VestryIcon name="ui_regenerate" classicIcon={Refresh01Icon} size={15} aria-hidden />
            </button>
          </MessageFooterIconTooltip>
        ) : null}

        <PostHocVerificationButton
          visible={canVerify}
          verification={postHocVerification}
          pending={verificationPending}
          className={iconButtonClass(false, postHocVerification != null)}
          onVerify={onVerifyCitations}
        />

        <SourcesGroup entries={sourceEntries} />
        <MessageTimestamp
          timestamp={msg.timestamp}
          className="px-1 group-hover/assistant-message:opacity-100"
        />
      </div>
    </TooltipProvider>
  )
}

export const StructuredStrategistRow = memo(function StructuredStrategistRow({
  msg,
  dockedToolPermissionCallId,
  proposalDecisionContainer,
  proposalDecisionSources,
  onApproveProposalGroup,
  onApproveProposalGroupItem,
  onRejectProposalGroup,
  onRejectProposalGroupItem,
  onEditProposalGroupItem,
  onToolPermissionDecision,
  onFeedback,
  onRegenerate,
  showLogo = false,
}: StructuredStrategistRowProps) {
  const [postHocRecord, setPostHocRecord] = useState<PostHocVerificationRecord | null>(() =>
    msg.postHocVerification?.result.graphHash === msg.attribution?.graph_hash
      ? (msg.postHocVerification ?? null)
      : null
  )
  const [verificationPending, setVerificationPending] = useState(false)
  const [revealedDocumentDigest, setRevealedDocumentDigest] = useState<string | null>(null)
  const thinkingSteps = msg.thinkingSteps ?? NO_THINKING_STEPS
  const runTimeline = msg.runTimeline ?? NO_RUN_TIMELINE
  const proposalGroups = msg.proposalGroups ?? NO_PROPOSAL_GROUPS
  const toolPermissions = msg.toolPermissions ?? NO_TOOL_PERMISSIONS
  const visibleToolPermissions = useMemo(
    () =>
      toolPermissions.filter(
        (permission) =>
          permission.callId !== dockedToolPermissionCallId &&
          permission.toolName !== ASK_USER_QUESTION_TOOL_NAME &&
          !permission.toolName.startsWith('propose_') &&
          shouldShowToolPermissionCard(permission)
      ),
    [dockedToolPermissionCallId, toolPermissions]
  )
  const messageScopeId = `message-${msg.id}`
  const sourceEntries = useMemo(() => collectChatSources([msg]), [msg])
  const verificationWaveCharacterCount = useMemo(
    () =>
      Math.max(
        1,
        ...(msg.attribution?.evidence ?? [])
          .filter((evidence) => evidence.quantity !== null)
          .map((evidence) => Array.from(evidenceDisplayValue(evidence)).length)
      ),
    [msg.attribution?.evidence]
  )
  const canActOnProposalGroups = msg.streamComplete !== false
  const timelinePermissionIds = useMemo(
    () =>
      new Set(
        runTimeline.flatMap((item) =>
          item.kind === 'permission' || item.kind === 'ask_question' ? [item.callId] : []
        )
      ),
    [runTimeline]
  )
  const projectedProposalGroups = useMemo(
    () => mergeProposalGroupsForDisplay(runTimeline, proposalGroups),
    [proposalGroups, runTimeline]
  )
  // A new timeline array need not change its proposal projection. Keep the
  // ordered group identities stable so unrelated deltas do not replace the
  // timeline renderer callback. New snapshots, removals and reordering still
  // invalidate it, including same-version hydrated status changes.
  const previousProposalProjection = useRef(projectedProposalGroups)
  if (
    previousProposalProjection.current.length !== projectedProposalGroups.length ||
    previousProposalProjection.current.some(
      (group, index) => group !== projectedProposalGroups[index]
    )
  ) {
    previousProposalProjection.current = projectedProposalGroups
  }
  const displayedProposalGroups = previousProposalProjection.current
  // Adjacency is authored intent: prose and container boundaries keep cards
  // separate. Group presentation only; each proposal keeps its approval identity.
  const proposalBatches = useMemo(() => {
    const byId = new Map(displayedProposalGroups.map((group) => [group.group_id, group]))
    const batches = new Map<string, ProposalGroup[] | false>()
    const collect = (blocks: AnswerBlock[]) => {
      let run: ProposalGroup[] = []
      for (const block of blocks) {
        const group = block.type === 'proposal_ref' ? byId.get(block.group_id) : undefined
        if (group && ['category_change', 'account_reconciliation'].includes(group.kind)) {
          if (run.length && run[0].kind === group.kind) {
            run.push(group)
            batches.set(group.group_id, false)
          } else {
            run = [group]
            batches.set(group.group_id, run)
          }
        } else {
          run = []
        }
        if (block.type === 'blockquote') collect(block.blocks)
        if (block.type === 'list') {
          for (const item of block.items) collect(item.blocks)
        }
      }
    }
    collect(msg.document?.blocks ?? [])
    return batches
  }, [displayedProposalGroups, msg.document?.blocks])
  const fallbackToolPermissions = useMemo(
    () =>
      visibleToolPermissions.filter((permission) => !timelinePermissionIds.has(permission.callId)),
    [timelinePermissionIds, visibleToolPermissions]
  )

  useEffect(() => {
    const graphHash = msg.attribution?.graph_hash
    setPostHocRecord(
      msg.postHocVerification?.result.graphHash === graphHash
        ? (msg.postHocVerification ?? null)
        : null
    )
  }, [msg.attribution?.graph_hash, msg.postHocVerification])

  const handleVerifyCitations = useCallback(async () => {
    const sessionId = msg.attribution?.session_id
    const interactionId = msg.interactionId
    if (!sessionId || !interactionId || verificationPending) return
    setVerificationPending(true)
    try {
      const [value] = await Promise.all([
        customFetch<unknown>(
          `/agents/sessions/${encodeURIComponent(sessionId)}/interactions/${encodeURIComponent(
            interactionId
          )}/posthoc-verification`,
          { method: 'POST' }
        ),
        new Promise<void>((resolve) =>
          window.setTimeout(
            resolve,
            postHocVerificationWaveDurationMs(verificationWaveCharacterCount)
          )
        ),
      ])
      const record = parsePostHocVerificationRecord(value)
      setPostHocRecord(record)
      if (record.result.status === 'passed') {
        toast.success('Citations verified', {
          icon: toastIcons.verify,
          description: `${record.result.checkedNumericEvidenceCount} cited numbers passed snapshot verification.`,
        })
      } else if (record.result.status === 'failed') {
        toast.error('Citation issues found', {
          description: 'Open a citation to inspect its verified confidence.',
        })
      } else if (record.result.status === 'unverifiable') {
        toast.warning('Some citations could not be verified', {
          description: 'Their original confidence is preserved because a source proof is missing.',
        })
      } else {
        toast.info('No cited numbers to verify')
      }
    } catch (error) {
      toast.error('Could not verify citations', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    } finally {
      setVerificationPending(false)
    }
  }, [
    msg.attribution?.session_id,
    msg.interactionId,
    verificationPending,
    verificationWaveCharacterCount,
  ])

  const latestPermission = useCallback(
    (item: Extract<RunTimelineItem, { kind: 'permission' | 'ask_question' }>) =>
      resolveTimelineToolPermission(
        item.permission,
        toolPermissions.find((permission) => permission.callId === item.callId)
      ),
    [toolPermissions]
  )

  const renderProposalRef = useCallback(
    (groupId: string): ReactNode => {
      const proposalGroup = displayedProposalGroups.find((group) => group.group_id === groupId)
      if (!proposalGroup) {
        return null
      }
      const isCategory = proposalGroup.kind === 'category_change'
      const isReconciliation = proposalGroup.kind === 'account_reconciliation'
      const batch = proposalBatches.get(groupId)
      if (batch === false) return false
      const groups = batch ?? [proposalGroup]

      const cards = groups.map((group) => (
        <ToolPermissionCard
          key={group.group_id}
          proposalGroup={group}
          categoryRowsOnly={isCategory}
          hideDetails={isReconciliation}
          messageId={msg.id}
          canAct={canActOnProposalGroups}
          decisionContainer={
            proposalDecisionSources?.get(group.group_id)?.messageId === msg.id
              ? proposalDecisionContainer
              : null
          }
          onApproveProposalGroup={onApproveProposalGroup}
          onApproveProposalGroupItem={onApproveProposalGroupItem}
          onRejectProposalGroup={onRejectProposalGroup}
          onRejectProposalGroupItem={onRejectProposalGroupItem}
          onEditProposalGroupItem={onEditProposalGroupItem}
        />
      ))
      return isCategory ? (
        <VestryCard padding="md" className="max-w-3xl space-y-3" data-category-proposal-card="">
          {cards}
        </VestryCard>
      ) : (
        <div className="max-w-3xl">
          {isReconciliation && <AccountReconciliationProposalStack groups={groups} />}
          {cards}
        </div>
      )
    },
    [
      canActOnProposalGroups,
      proposalBatches,
      displayedProposalGroups,
      proposalDecisionContainer,
      proposalDecisionSources,
      msg.id,
      onApproveProposalGroup,
      onApproveProposalGroupItem,
      onEditProposalGroupItem,
      onRejectProposalGroup,
      onRejectProposalGroupItem,
    ]
  )

  // Identity matters: `ThinkingBlock` compares this prop, so an inline
  // definition would re-render every past turn's timeline on each stream tick.
  const renderTimelineItem = useCallback(
    (
      item: Exclude<RunTimelineItem, { kind: 'commentary' }>,
      context?: RunTimelineRenderContext
    ) => {
      const isActive = context?.isActive ?? false
      const timelineActive = context?.timelineActive ?? false
      switch (item.kind) {
        case 'context_compaction':
          return (
            <ToolActivityRow
              step={{
                type: 'log',
                agent: 'orchestrator',
                action: WORK_ACTIVITY_COPY.context_compaction[item.status],
                metadata: {
                  status: item.status,
                  source: item.source,
                  ...(item.durationMs != null ? { duration_ms: item.durationMs } : {}),
                },
              }}
              isActive={isActive && item.status === 'started'}
            />
          )

        case 'work_activity': {
          if (item.activityKey === 'web_search') return <WebSearchActivity item={item} active={isActive} />
          return <ToolActivityRow step={{ type: 'log', agent: 'orchestrator', action: workActivityAction(item), metadata: { ...item.metadata, status: item.status } }} isActive={isActive && item.status === 'started'} />
        }

        case 'work_update':
          // Runtime-only progress is not a durable work row.
          return null

        case 'steering_user_message':
          return <SteeringUserMessageBubble item={item} />

        case 'activity':
        case 'verification':
          return <ToolActivityRow step={item.step} isActive={isActive} />

        case 'tool': {
          const questionPermission = item.toolName === ASK_USER_QUESTION_TOOL_NAME
            ? toolPermissions.find(permission => permission.callId === item.callId)
            : undefined
          return (
            <ToolActivityRow
              step={item.step}
              toolName={item.toolName}
              liveEvidence={msg.liveEvidence}
              details={questionPermission ? {
                ...item.details,
                status: item.details?.status ?? (questionPermission.status === 'pending' ? 'inProgress' : questionPermission.status === 'denied' ? 'error' : 'success'),
                arguments: questionPermission.arguments,
              } : item.details}
              isActive={isActive}
              leadingVisual={context?.leadingVisual}
            />
          )
        }

        case 'thinking':
          return <ThinkingTimelineRow item={item} runActive={timelineActive} />

        case 'ask_question': {
          const permission = latestPermission(item)
          const questions = permission.arguments?.questions
          const questionCount = Array.isArray(questions) ? Math.max(1, questions.length) : 1
          if (permission.status === 'pending') {
            if (permission.callId === dockedToolPermissionCallId) return null
            return (
              <ToolActivityRow
                isActive={isActive}
                step={{
                  type: 'log',
                  agent: 'orchestrator',
                  action: `Asking ${questionCount} ${questionCount === 1 ? 'question' : 'questions'}`,
                  metadata: {
                    tool: ASK_USER_QUESTION_TOOL_NAME,
                    call_id: permission.callId,
                    status: permission.status,
                  },
                }}
              />
            )
          }

          // One completed tool row owns the Q&A, using the saved interaction's
          // arguments above. Older sessions without that row render here.
          const hasCanonicalToolResult =
            context?.matchingTool?.toolName === ASK_USER_QUESTION_TOOL_NAME
          if (hasCanonicalToolResult) return null

          const action =
            permission.status === 'denied'
              ? 'Question cancelled'
              : `Asked ${questionCount} ${questionCount === 1 ? 'question' : 'questions'}`
          return (
            <ToolActivityRow
              isActive={false}
              liveEvidence={msg.liveEvidence}
              step={{
                type: 'log',
                agent: 'orchestrator',
                action,
                metadata: {
                  tool: ASK_USER_QUESTION_TOOL_NAME,
                  call_id: permission.callId,
                  status: permission.status,
                  ...(permission.status === 'allowed' ? { arguments: permission.arguments } : {}),
                },
              }}
            />
          )
        }

        case 'permission': {
          const permission = latestPermission(item)
          const matchingTool = context?.matchingTool
          const toolDisplay = matchingTool?.kind === 'tool' ? matchingTool.display : null
          const fallbackName = permission.toolName
            .split(/[.@]/, 1)[0]
            .replaceAll('_', ' ')
            .replace(/^./, (letter) => letter.toUpperCase())
          const displayState =
            permission.status === 'pending'
              ? 'pending'
              : permission.status === 'denied'
                ? 'deny'
                : permission.status === 'passthrough'
                  ? 'passthrough'
                  : 'allow'
          return (
            <ToolActivityRow
              isActive={isActive && permission.status === 'pending'}
              leadingVisual={context?.leadingVisual}
              step={{
                type: 'log',
                agent: 'orchestrator',
                action: `${permission.status === 'pending' ? 'Authorizing' : 'Authorized'} ${toolDisplay?.user_facing_name ?? fallbackName}`,
                metadata: {
                  tool: permission.toolName,
                  call_id: permission.callId,
                  status: permission.status,
                  display: {
                    schema_version: 2,
                    user_facing_name: toolDisplay?.user_facing_name ?? fallbackName,
                    group: toolDisplay?.group ?? 'runtime',
                    capability_kind: toolDisplay?.capability_kind ?? 'action',
                    interaction_kind: 'permission',
                    activity_surface: 'work',
                    result_surface: 'work',
                    collapse_kind: toolDisplay?.collapse_kind ?? 'default',
                    result_kind: 'approval',
                    transparent_wrapper: false,
                    render_grouped: false,
                    hidden: false,
                    state: displayState,
                  },
                },
              }}
            />
          )
        }

        case 'proposal': {
          const proposalGroup =
            displayedProposalGroups.find((group) => group.group_id === item.groupId) ??
            item.proposalGroup
          return (
            <ToolActivityRow
              isActive={isActive}
              step={{
                type: 'log',
                agent: 'orchestrator',
                action: proposalActivityAction(proposalGroup),
                metadata: {
                  tool: 'proposal',
                  proposal_group_id: proposalGroup.group_id,
                  proposal_kind: proposalGroup.kind,
                  proposal_status: proposalGroup.status,
                  proposal_count: proposalGroup.items.length,
                },
              }}
            />
          )
        }

        case 'error':
          return (
            <p role="alert" className="max-w-3xl text-[14px] leading-6 text-red-ink">
              {item.message}
            </p>
          )
      }
    },
    [displayedProposalGroups, dockedToolPermissionCallId, latestPermission, msg.liveEvidence, toolPermissions]
  )

  const terminalTimeline = useMemo(
    () => runTimeline.filter((item) => item.kind === 'error'),
    [runTimeline]
  )

  const csvSource = useMemo(() => proposalSource(
    msg.id,
    displayedProposalGroups.map((proposalGroup) => ({
      proposalGroup,
      messageId: msg.id,
      canAct: canActOnProposalGroups,
      onEditProposalGroupItem,
    }))
  ), [msg.id, displayedProposalGroups, canActOnProposalGroups, onEditProposalGroupItem])

  return (
    <div className="group/assistant-message relative py-1">
      {showLogo ? (
        <StrategistRowLogo active={msg.isLoading || msg.streamComplete === false} />
      ) : null}

      <ThinkingSection
        msg={msg}
        thinkingSteps={thinkingSteps}
        renderRunItem={renderTimelineItem}
        messageScopeId={messageScopeId}
      />

      <RunActivityTimeline
        items={terminalTimeline}
        messageScopeId={messageScopeId}
        renderItem={renderTimelineItem}
      />

      <NarrativeSection
        msg={msg}
        renderProposalRef={renderProposalRef}
        postHocVerification={postHocRecord?.result}
        postHocVerificationPending={verificationPending}
        onRevealComplete={setRevealedDocumentDigest}
      />

      <ToolPermissionSection
        visibleToolPermissions={fallbackToolPermissions}
        toolPermissions={toolPermissions}
        messageId={msg.id}
        onToolPermissionDecision={onToolPermissionDecision}
      />

      {csvSource && (
        <div className="mt-4 max-w-3xl" data-reply-csv="">
          <ChatSourceAttachment file={csvSource} />
        </div>
      )}

      <MessageFooterToolbar
        sourceEntries={sourceEntries}
        msg={msg}
        onFeedback={onFeedback}
        onRegenerate={onRegenerate}
        postHocVerification={postHocRecord?.result}
        verificationPending={verificationPending}
        onVerifyCitations={handleVerifyCitations}
      />
      <AnswerFollowUps
        document={msg.document}
        complete={msg.streamComplete === true && revealedDocumentDigest === msg.document?.digest}
      />
    </div>
  )
})
