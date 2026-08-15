import { VestryLogo } from '@/components/brand/VestryLogo'
import {
  ThumbDownFilledWithSlit,
  ThumbUpFilledWithSlit,
} from '@/components/icons/feedback-thumbs-filled'
import { IconSwapPair } from '@/components/ui/icon-swap'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { AttributedAnswerRenderer } from '@/components/widgets'
import { answerPresentation } from '@/components/widgets/answerPresentation'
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
  ThumbsDownIcon,
  ThumbsUpIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  type ReactElement,
  type ReactNode,
  type RefObject,
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { toast } from 'sonner'
import { ASK_USER_QUESTION_TOOL_NAME } from './AskQuestionCard'
import { RunActivityTimeline } from './RunActivityTimeline'
import type { RunTimelineRenderContext } from './RunActivityTimeline'
import { StreamingAgentMessage } from './StreamingAgentMessage'
import { ThinkingBlock, ToolActivityRow } from './ThinkingBlock'
import { ThinkingTimelineRow } from './ThinkingTimelineRow'
import { ToolPermissionCard } from './ToolPermissionCard'
import { resolveTimelineToolPermission } from './chatStreamUtils'
import { copyTextToClipboard } from './clipboard'
import { responsePhaseForMessage } from './responsePhase'
import type { ChatMessage, MessageFeedback, RunTimelineItem, ToolPermissionState } from './types'

// Shared empties keep the derived `useMemo`s and child `memo` comparisons
// stable on rows whose optional collections are absent.
const NO_THINKING_STEPS: NonNullable<ChatMessage['thinkingSteps']> = []
const NO_RUN_TIMELINE: NonNullable<ChatMessage['runTimeline']> = []
const NO_PROPOSAL_GROUPS: NonNullable<ChatMessage['proposalGroups']> = []
const NO_TOOL_PERMISSIONS: NonNullable<ChatMessage['toolPermissions']> = []
const ANSWER_HANDOFF_DURATION_MS = 160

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
  dockedProposalGroupId?: string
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
  onEditProposalGroupItem?: (
    messageId: number,
    groupId: string,
    itemId: string,
    version: number,
    patch: Record<string, unknown>
  ) => Promise<void> | void
  onToolPermissionDecision: (
    messageId: number,
    permission: NonNullable<ChatMessage['toolPermissions']>[number],
    approved: boolean
  ) => Promise<void> | void
  onAskUserQuestionSubmit?: (
    messageId: number,
    permission: NonNullable<ChatMessage['toolPermissions']>[number],
    answers: Record<string, string>
  ) => Promise<void> | void
  onFeedback?: (messageId: number, feedback: MessageFeedback | null) => Promise<void> | void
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

type ProposalGroup = NonNullable<ChatMessage['proposalGroups']>[number]

/**
 * Keep the proposal's first timeline position while resolving its card from the newest snapshot.
 * Session hydration may carry a later version/status than the immutable event snapshot, and live
 * projection may briefly expose both surfaces. One ordered map handles both paths without duplicate
 * cards or history-only ordering drift.
 */
export const mergeProposalGroupsForDisplay = (
  runTimeline: RunTimelineItem[],
  hydratedGroups: ProposalGroup[]
): ProposalGroup[] => {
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

  return orderedIds.flatMap((groupId) => {
    const group = latestById.get(groupId)
    return group ? [group] : []
  })
}

const proposalActivityNoun = (group: ProposalGroup): string => {
  const count = Math.max(1, group.items.length)
  const plural = count === 1 ? '' : 's'
  switch (group.kind) {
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
  WorkActivityItem['activityKey'],
  Record<WorkActivityItem['status'], string>
> = {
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
  starting_analysis: {
    started: 'Starting model analysis',
    completed: 'Started model analysis',
    failed: 'Could not start model analysis',
  },
  context_compaction: {
    started: 'Condensing prior analysis',
    completed: 'Condensed prior analysis',
    failed: 'Could not condense prior analysis',
  },
}

const workActivityAction = (item: WorkActivityItem): string => {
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
    context: { isActive: boolean }
  ) => ReactElement | null
  runTimelineOverride?: NonNullable<ChatMessage['runTimeline']>
  messageScopeId?: string
}) {
  const allRunTimeline = runTimelineOverride ?? msg.runTimeline ?? NO_RUN_TIMELINE
  const runTimeline = useMemo(
    () =>
      allRunTimeline.filter(
        (
          item
        ): item is Exclude<
          RunTimelineItem,
          { kind: 'work_update' } | { kind: 'final_answer' } | { kind: 'error' }
        > => item.kind !== 'work_update' && item.kind !== 'final_answer' && item.kind !== 'error'
      ),
    [allRunTimeline]
  )
  // A row with no recorded start keeps its first-render clock rather than
  // minting a new `startTime` — and defeating ThinkingBlock's memo — each pass.
  const startTime = useMemo(() => msg.thinkingStartTime ?? Date.now(), [msg.thinkingStartTime])
  const hasWorkUpdate = allRunTimeline.some((item) => item.kind === 'work_update')
  const hasCommentary = allRunTimeline.some((item) => item.kind === 'commentary')
  const hasCanonicalAnswer = Boolean(msg.document && msg.attribution)
  const responsePhase = responsePhaseForMessage(msg)

  if (runTimeline.length > 0) {
    const hasPendingInteraction = runTimeline.some((item) =>
      isPendingTimelineInteraction(item, msg)
    )
    const hasTerminal = allRunTimeline.some(
      (item) =>
        (item.kind === 'final_answer' && item.status === 'completed') || item.kind === 'error'
    )
    const isComplete =
      hasCanonicalAnswer ||
      responsePhase === 'final_answer' ||
      hasTerminal ||
      (!hasPendingInteraction && !msg.isLoading && msg.streamComplete !== false)
    const hasVisibleCompletion =
      hasCanonicalAnswer ||
      msg.content.trim().length > 0 ||
      allRunTimeline.some((item) => item.kind === 'error')
    return (
      <ThinkingBlock
        steps={NO_THINKING_STEPS}
        runTimeline={runTimeline}
        messageScopeId={messageScopeId ?? `message-${msg.id}`}
        startTime={startTime}
        isComplete={isComplete}
        completedDurationMs={msg.durationMs ?? null}
        usage={msg.usage}
        pricingModelId={msg.providerModel}
        renderRunItem={renderRunItem}
        collapseOnComplete={!hasPendingInteraction && hasVisibleCompletion}
      />
    )
  }

  if (
    !hasCanonicalAnswer &&
    !hasCommentary &&
    (msg.isLoading || (hasWorkUpdate && msg.streamComplete === false))
  ) {
    return (
      <ThinkingBlock
        steps={thinkingSteps}
        startTime={startTime}
        isComplete={false}
        reasoningText={msg.reasoningText}
        usage={msg.usage}
        pricingModelId={msg.providerModel}
      />
    )
  }

  if (thinkingSteps.length === 0) {
    return null
  }

  return (
    <ThinkingBlock
      steps={thinkingSteps}
      startTime={startTime}
      isComplete={true}
      reasoningText={msg.reasoningText}
      completedDurationMs={msg.durationMs ?? null}
      usage={msg.usage}
      pricingModelId={msg.providerModel}
    />
  )
})

type CanonicalAnswer = {
  document: NonNullable<ChatMessage['document']>
  attribution: NonNullable<ChatMessage['attribution']>
}

type AnswerHandoffPhase = 'preview' | 'staging' | 'revealing' | 'canonical'

const answerHandoffContainerClass = (phase: AnswerHandoffPhase): string =>
  `grid min-w-0 transition-[height] duration-150 motion-reduce:transition-none ${
    phase === 'staging' || phase === 'revealing' ? 'overflow-hidden' : ''
  }`

const answerHandoffLayerClass = (visible: boolean): string =>
  `col-start-1 row-start-1 min-w-0 transition-opacity duration-150 motion-reduce:transition-none ${
    visible ? 'opacity-100' : 'pointer-events-none opacity-0'
  }`

const useCanonicalAnswerHandoff = (
  canonicalKey: string | null,
  previewRef: RefObject<HTMLDivElement | null>,
  canonicalRef: RefObject<HTMLDivElement | null>
): { phase: AnswerHandoffPhase; height: number | null } => {
  const previousCanonicalKeyRef = useRef(canonicalKey)
  const [handoff, setHandoff] = useState<{
    phase: AnswerHandoffPhase
    height: number | null
  }>(() => ({
    phase: canonicalKey ? 'canonical' : 'preview',
    height: null,
  }))

  const enteringCanonical =
    canonicalKey !== null && previousCanonicalKeyRef.current === null

  useLayoutEffect(() => {
    const previousCanonicalKey = previousCanonicalKeyRef.current
    previousCanonicalKeyRef.current = canonicalKey

    if (canonicalKey === null) {
      setHandoff({ phase: 'preview', height: null })
      return undefined
    }
    if (previousCanonicalKey === canonicalKey) return undefined
    if (previousCanonicalKey !== null) {
      setHandoff({ phase: 'canonical', height: null })
      return undefined
    }

    const previewHeight = previewRef.current?.getBoundingClientRect().height ?? 0
    const canonicalHeight = canonicalRef.current?.getBoundingClientRect().height ?? 0
    setHandoff({
      phase: 'staging',
      height: previewHeight > 0 ? previewHeight : null,
    })

    let settleTimer: number | null = null
    const revealFrame = window.requestAnimationFrame(() => {
      setHandoff({
        phase: 'revealing',
        height: canonicalHeight > 0 ? canonicalHeight : null,
      })
      settleTimer = window.setTimeout(() => {
        setHandoff({ phase: 'canonical', height: null })
      }, ANSWER_HANDOFF_DURATION_MS)
    })

    return () => {
      window.cancelAnimationFrame(revealFrame)
      if (settleTimer !== null) window.clearTimeout(settleTimer)
    }
  }, [canonicalKey, canonicalRef, previewRef])

  return enteringCanonical ? { phase: 'staging', height: handoff.height } : handoff
}

type AnswerPreviewSnapshot = {
  markdown: string
  liveEvidence: ChatMessage['liveEvidence']
  isStreaming: boolean
}

const AnswerPreviewLayer = ({
  layerRef,
  preview,
  visible,
  canonicalPresent,
}: {
  layerRef: RefObject<HTMLDivElement | null>
  preview: AnswerPreviewSnapshot
  visible: boolean
  canonicalPresent: boolean
}) => (
  <div
    aria-hidden={canonicalPresent && !visible ? true : undefined}
    className={answerHandoffLayerClass(visible)}
    data-answer-preview
    inert={canonicalPresent && !visible}
    ref={layerRef}
  >
    <StreamingAgentMessage
      markdown={preview.markdown}
      isStreaming={!canonicalPresent && preview.isStreaming}
      liveEvidence={preview.liveEvidence}
      renderRoot={false}
    />
  </div>
)

const CanonicalAnswerLayer = ({
  layerRef,
  msg,
  answer,
  visible,
  renderProposalRef,
  postHocVerification,
  postHocVerificationPending,
}: {
  layerRef: RefObject<HTMLDivElement | null>
  msg: ChatMessage
  answer: CanonicalAnswer
  visible: boolean
  renderProposalRef: (groupId: string) => ReactNode
  postHocVerification?: PostHocVerificationResult | null
  postHocVerificationPending: boolean
}) => (
  <div
    aria-hidden={!visible ? true : undefined}
    className={answerHandoffLayerClass(visible)}
    data-answer-canonical
    inert={!visible}
    ref={layerRef}
  >
    <AttributedAnswerRenderer
      answer={answer}
      artifacts={msg.artifacts}
      renderProposalRef={renderProposalRef}
      postHocVerification={postHocVerification}
      postHocVerificationPending={postHocVerificationPending}
      renderRoot={false}
    />
  </div>
)

const CanonicalAnswerHandoff = memo(function CanonicalAnswerHandoff({
  msg,
  answer,
  renderProposalRef,
  postHocVerification,
  postHocVerificationPending,
}: {
  msg: ChatMessage
  answer: CanonicalAnswer | null
  renderProposalRef: (groupId: string) => ReactNode
  postHocVerification?: PostHocVerificationResult | null
  postHocVerificationPending: boolean
}) {
  const canonicalKey = answer ? `${answer.document.document_id}:${answer.document.revision}` : null
  const previewLayerRef = useRef<HTMLDivElement>(null)
  const canonicalLayerRef = useRef<HTMLDivElement>(null)
  const lastPreviewRef = useRef({
    markdown: msg.content,
    liveEvidence: msg.liveEvidence,
    isStreaming: msg.streamComplete === false || msg.isLoading === true,
  })
  const handoff = useCanonicalAnswerHandoff(canonicalKey, previewLayerRef, canonicalLayerRef)

  if (!answer) {
    lastPreviewRef.current = {
      markdown: msg.content,
      liveEvidence: msg.liveEvidence,
      isStreaming: msg.streamComplete === false || msg.isLoading === true,
    }
  }

  const showPreview = answer === null || handoff.phase !== 'canonical'
  const previewVisible = handoff.phase === 'preview' || handoff.phase === 'staging'
  const canonicalVisible = handoff.phase === 'revealing' || handoff.phase === 'canonical'
  const preview = lastPreviewRef.current

  return (
    <div
      className={answerHandoffContainerClass(handoff.phase)}
      data-answer-handoff={handoff.phase}
      style={handoff.height === null ? undefined : { height: handoff.height }}
    >
      {showPreview ? (
        <AnswerPreviewLayer
          canonicalPresent={answer !== null}
          layerRef={previewLayerRef}
          preview={preview}
          visible={previewVisible}
        />
      ) : null}
      {answer ? (
        <CanonicalAnswerLayer
          answer={answer}
          layerRef={canonicalLayerRef}
          msg={msg}
          postHocVerification={postHocVerification}
          postHocVerificationPending={postHocVerificationPending}
          renderProposalRef={renderProposalRef}
          visible={canonicalVisible}
        />
      ) : null}
    </div>
  )
})

const NarrativeSection = memo(function NarrativeSection({
  msg,
  renderProposalRef,
  postHocVerification,
  postHocVerificationPending,
}: {
  msg: ChatMessage
  renderProposalRef: (groupId: string) => ReactNode
  postHocVerification?: PostHocVerificationResult | null
  postHocVerificationPending: boolean
}) {
  // A fresh object literal here would re-parse the whole attribution graph on
  // every render, for every past answer in the session.
  const answer = useMemo(
    () =>
      msg.document && msg.attribution
        ? { document: msg.document, attribution: msg.attribution }
        : null,
    [msg.document, msg.attribution]
  )

  if (!msg.isLoading && msg.content.startsWith('Error:')) {
    return (
      <p role="alert" className="max-w-3xl text-[14px] leading-6 text-red-700">
        {msg.content}
      </p>
    )
  }

  if (answer || msg.content) {
    const isStreaming = !answer && (msg.streamComplete === false || msg.isLoading === true)
    return (
      <div
        className="vestry-chat-markdown mt-4 max-w-5xl"
        data-final-answer-body
        data-answer-surface={answer ? 'canonical' : 'streaming'}
      >
        <article
          className={`attributed-answer ${answerPresentation.article}`}
          data-agent-message
          data-streaming-agent-message={isStreaming ? 'true' : undefined}
          data-answer-document={answer ? msg.document?.document_id : undefined}
          data-answer-revision={answer ? msg.document?.revision : undefined}
          data-posthoc-verification={answer && postHocVerificationPending ? 'running' : undefined}
          aria-busy={answer ? postHocVerificationPending || undefined : isStreaming}
        >
          <CanonicalAnswerHandoff
            msg={msg}
            answer={answer}
            renderProposalRef={renderProposalRef}
            postHocVerification={postHocVerification}
            postHocVerificationPending={postHocVerificationPending}
          />
        </article>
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
          onDecision={(callId, approved) => {
            const nextPermission =
              toolPermissions.find((candidate) => candidate.callId === callId) ?? permission
            return onToolPermissionDecision(messageId, nextPermission, approved)
          }}
        />
      ))}
    </div>
  )
}

const SourcesGroup = ({ sourceUrls }: { sourceUrls: string[] }) => {
  if (sourceUrls.length === 0) {
    return null
  }

  return (
    <div className="ml-1 flex items-center gap-2 border-l border-zinc-200 pl-2">
      <span className="shrink-0 text-[11px] text-zinc-500">Sources</span>
      <div className="flex items-center -space-x-1.5">
        {sourceUrls.slice(0, 5).map((url, index) => {
          const domain = getDomain(url)
          const faviconUrl = `https://www.google.com/s2/favicons?domain=${encodeURIComponent(domain)}&sz=16`

          return (
            <a
              key={url}
              href={url}
              target="_blank"
              rel="noopener noreferrer"
              title={domain}
              aria-label={`Open source ${domain}`}
              className="relative flex h-5 w-5 items-center justify-center overflow-hidden rounded-full border border-zinc-200 bg-white transition-transform hover:z-10 hover:scale-110"
              style={{ zIndex: 10 - index }}
            >
              <img
                src={faviconUrl}
                alt=""
                className="size-3"
                onError={(event) => {
                  ;(event.target as HTMLImageElement).style.display = 'none'
                  ;(event.target as HTMLImageElement).nextElementSibling?.classList.remove('hidden')
                }}
              />
              <span className="hidden text-[8px] font-medium uppercase text-zinc-600">
                {domain.charAt(0)}
              </span>
            </a>
          )
        })}
      </div>
      <span className="sr-only">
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
    className="size-7 overflow-visible text-zinc-300"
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
        className="mb-0.5 rounded-lg border border-zinc-200/80 bg-white px-2.5 py-1.5 text-[12px] font-normal leading-none text-zinc-900 shadow-[0_6px_18px_-10px_rgba(0,0,0,0.24),0_1px_5px_-3px_rgba(0,0,0,0.16)]"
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
  sourceUrls,
  msg,
  onFeedback,
  onRegenerate,
  postHocVerification,
  verificationPending,
  onVerifyCitations,
}: {
  sourceUrls: string[]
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
    return msg.document?.plain_text.trim() ?? msg.content.trim()
  }, [msg.content, msg.document])

  const [copyIconState, setCopyIconState] = useState<'a' | 'b'>('a')
  const copyRevertTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    return () => {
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
      toast.success('Copied', { description: 'Response text is on the clipboard.' })
    } catch {
      toast.error('Could not copy', { description: 'Clipboard permission may be blocked.' })
    }
  }, [textToCopy])

  const feedback = msg.feedback ?? null
  const iconButtonClass = (active: boolean, verified = false): string =>
    [
      'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded p-0 transition-colors',
      'disabled:cursor-not-allowed disabled:opacity-50',
      verified
        ? 'text-amber-600 hover:bg-amber-50 hover:text-amber-600'
        : active
          ? 'text-zinc-900'
          : 'text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700',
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
              iconA={<HugeiconsIcon icon={Copy01Icon} size={15} strokeWidth={1.6} aria-hidden />}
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
                  void onFeedback?.(msg.id, nextFeedback)
                }}
              >
                {feedback === 'up' ? (
                  <ThumbUpFilledWithSlit className="h-3.5 w-3.5 shrink-0" />
                ) : (
                  <HugeiconsIcon icon={ThumbsUpIcon} size={15} strokeWidth={1.6} aria-hidden />
                )}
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
                  void onFeedback?.(msg.id, nextFeedback)
                }}
              >
                {feedback === 'down' ? (
                  <ThumbDownFilledWithSlit className="h-3.5 w-3.5 shrink-0" />
                ) : (
                  <HugeiconsIcon icon={ThumbsDownIcon} size={15} strokeWidth={1.6} aria-hidden />
                )}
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
              <HugeiconsIcon icon={Refresh01Icon} size={15} strokeWidth={1.6} aria-hidden />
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

        <SourcesGroup sourceUrls={sourceUrls} />
      </div>
    </TooltipProvider>
  )
}

export const StructuredStrategistRow = memo(function StructuredStrategistRow({
  msg,
  dockedToolPermissionCallId,
  dockedProposalGroupId,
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
      ? msg.postHocVerification
      : null
  )
  const [verificationPending, setVerificationPending] = useState(false)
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
  const sourceUrls = useMemo(
    () => [
      ...new Set(
        msg.attribution?.sources.flatMap((source) => (source.uri ? [source.uri] : [])) ?? []
      ),
    ],
    [msg.attribution?.sources]
  )
  const verificationWaveCharacterCount = useMemo(
    () =>
      Math.max(
        1,
        ...(msg.attribution?.evidence ?? [])
          .filter((evidence) => evidence.quantity !== null)
          .map((evidence) => Array.from(evidence.display_value).length)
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
  const hasTimelineError = useMemo(
    () => runTimeline.some((item) => item.kind === 'error'),
    [runTimeline]
  )
  const displayedProposalGroups = useMemo(
    () => mergeProposalGroupsForDisplay(runTimeline, proposalGroups),
    [proposalGroups, runTimeline]
  )
  const fallbackToolPermissions = useMemo(
    () =>
      visibleToolPermissions.filter((permission) => !timelinePermissionIds.has(permission.callId)),
    [timelinePermissionIds, visibleToolPermissions]
  )

  useEffect(() => {
    const graphHash = msg.attribution?.graph_hash
    setPostHocRecord(
      msg.postHocVerification?.result.graphHash === graphHash ? msg.postHocVerification : null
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

      return (
        <div className="max-w-3xl">
          <ToolPermissionCard
            proposalGroup={proposalGroup}
            messageId={msg.id}
            canAct={canActOnProposalGroups}
            hideActions={proposalGroup.group_id === dockedProposalGroupId}
            onApproveProposalGroup={onApproveProposalGroup}
            onApproveProposalGroupItem={onApproveProposalGroupItem}
            onRejectProposalGroup={onRejectProposalGroup}
            onRejectProposalGroupItem={onRejectProposalGroupItem}
            onEditProposalGroupItem={onEditProposalGroupItem}
          />
        </div>
      )
    },
    [
      canActOnProposalGroups,
      displayedProposalGroups,
      dockedProposalGroupId,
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
        case 'work_activity':
          return (
            <ToolActivityRow
              step={{
                type: 'log',
                agent: 'orchestrator',
                action: workActivityAction(item),
                metadata: {
                  ...item.metadata,
                  activity_key: item.activityKey,
                  status: item.status,
                  ...(item.durationMs != null ? { duration_ms: item.durationMs } : {}),
                },
              }}
              isActive={isActive && item.status === 'started'}
              leadingVisual={context?.leadingVisual}
            />
          )

        case 'work_update':
          // Runtime-only progress is not a durable work row.
          return null

        case 'activity':
        case 'verification':
          return <ToolActivityRow step={item.step} isActive={isActive} />

        case 'tool':
          return (
            <ToolActivityRow
              step={item.step}
              details={item.details}
              isActive={isActive}
              leadingVisual={context?.leadingVisual}
            />
          )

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

          const action =
            permission.status === 'denied'
              ? 'Question cancelled'
              : `Asked ${questionCount} ${questionCount === 1 ? 'question' : 'questions'}`
          return (
            <ToolActivityRow
              isActive={false}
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
          const action =
            permission.status === 'pending'
              ? 'Waiting for authorization'
              : permission.status === 'denied'
                ? 'Authorization declined'
                : 'Tool authorized'
          return (
            <ToolActivityRow
              isActive={isActive && permission.status === 'pending'}
              step={{
                type: 'log',
                agent: 'orchestrator',
                action,
                metadata: {
                  tool: permission.toolName,
                  call_id: permission.callId,
                  status: permission.status,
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

        case 'final_answer':
          // Narrative owns one stable answer slot below the work timeline.
          // The verified document completes the same canonical agent item.
          return null

        case 'error':
          return (
            <p role="alert" className="max-w-3xl text-[14px] leading-6 text-red-700">
              {item.message}
            </p>
          )
      }
    },
    [displayedProposalGroups, dockedToolPermissionCallId, latestPermission]
  )

  const terminalTimeline = useMemo(
    () => runTimeline.filter((item) => item.kind === 'error'),
    [runTimeline]
  )

  return (
    <div className="relative py-1">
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

      {!hasTimelineError ? (
        <NarrativeSection
          msg={msg}
          renderProposalRef={renderProposalRef}
          postHocVerification={postHocRecord?.result}
          postHocVerificationPending={verificationPending}
        />
      ) : null}

      <ToolPermissionSection
        visibleToolPermissions={fallbackToolPermissions}
        toolPermissions={toolPermissions}
        messageId={msg.id}
        onToolPermissionDecision={onToolPermissionDecision}
      />

      <MessageFooterToolbar
        sourceUrls={sourceUrls}
        msg={msg}
        onFeedback={onFeedback}
        onRegenerate={onRegenerate}
        postHocVerification={postHocRecord?.result}
        verificationPending={verificationPending}
        onVerifyCitations={handleVerifyCitations}
      />
    </div>
  )
})
