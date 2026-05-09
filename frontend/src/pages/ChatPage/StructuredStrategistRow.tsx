import {
  ThumbDownFilledWithSlit,
  ThumbUpFilledWithSlit,
} from '@/components/icons/feedback-thumbs-filled'
import { IconSwapPair } from '@/components/ui/icon-swap'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import {
  FormulaAccordion,
  Markdown,
  ReferenceList,
  StructuredDocumentRenderer,
} from '@/components/widgets'
import {
  CheckmarkCircle01Icon,
  Copy01Icon,
  MoreHorizontalIcon,
  Refresh01Icon,
  ThumbsDownIcon,
  ThumbsUpIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactElement, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import { ASK_USER_QUESTION_TOOL_NAME, AskQuestionCard } from './AskQuestionCard'
import { ThinkingBlock } from './ThinkingBlock'
import { ToolPermissionCard } from './ToolPermissionCard'
import {
  EMPTY_PARTS,
  deriveMarkdownFromParts,
  deriveSourceUrlsFromFacts,
  hasAnalysisParts,
} from './chatStreamUtils'
import { copyTextToClipboard } from './clipboard'
import type { ChatMessage, MessageFeedback, ToolPermissionState } from './types'

/** Resolved permissions echoed on the *next* assistant message use empty arguments; hide those without dropping the original request card (still has payload). */
const shouldShowToolPermissionCard = (permission: ToolPermissionState): boolean => {
  if (permission.status === 'pending') {
    return true
  }
  return Object.keys(permission.arguments ?? {}).length > 0
}

const shouldShowAnsweredAskQuestionCard = (permission: ToolPermissionState): boolean => {
  if (permission.toolName !== ASK_USER_QUESTION_TOOL_NAME || permission.status !== 'allowed') {
    return false
  }
  const questions = permission.arguments?.questions
  if (!Array.isArray(questions) || questions.length === 0) {
    return false
  }
  const answers = permission.arguments?.answers
  if (!answers || typeof answers !== 'object' || Array.isArray(answers)) {
    return false
  }
  return Object.values(answers).some(
    (value) => typeof value === 'string' && value.trim().length > 0
  )
}

export interface StructuredStrategistRowProps {
  msg: ChatMessage
  onFactSelect: (messageId: number, factId: string) => void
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
}

const getDomain = (url: string): string => {
  try {
    return new URL(url).hostname.replace('www.', '')
  } catch {
    return url.slice(0, 30)
  }
}

const ThinkingSection = ({
  msg,
  thinkingSteps,
}: {
  msg: ChatMessage
  thinkingSteps: NonNullable<ChatMessage['thinkingSteps']>
}) => {
  if (msg.isLoading) {
    return (
      <ThinkingBlock
        steps={thinkingSteps}
        startTime={msg.thinkingStartTime ?? Date.now()}
        isComplete={false}
        reasoningText={msg.reasoningText}
      />
    )
  }

  if (thinkingSteps.length === 0 && !msg.reasoningText) {
    return null
  }

  return (
    <div className="mb-6">
      <ThinkingBlock
        steps={thinkingSteps}
        startTime={msg.thinkingStartTime ?? Date.now()}
        isComplete={true}
        reasoningText={msg.reasoningText}
        completedDurationMs={msg.durationMs ?? null}
      />
    </div>
  )
}

const NarrativeSection = ({
  msg,
  parts,
  facts,
  messageScopeId,
  onFactSelect,
}: {
  msg: ChatMessage
  parts: NonNullable<ChatMessage['parts']>
  facts: NonNullable<ChatMessage['facts']>
  messageScopeId: string
  onFactSelect: (factId: string) => void
}) => {
  const hasStructuredNarrative = hasAnalysisParts(parts)
  const hasFallbackContent = !hasStructuredNarrative && msg.content.trim().length > 0
  const containerClassName = msg.isLoading ? 'mt-4 max-w-5xl' : 'max-w-5xl'

  if (hasStructuredNarrative) {
    return (
      <div className={containerClassName}>
        <StructuredDocumentRenderer
          parts={parts}
          facts={facts}
          artifacts={msg.artifacts}
          verifiedClaims={msg.verifiedClaims}
          selectedFactId={msg.selectedFactId ?? null}
          onFactSelect={onFactSelect}
        />
      </div>
    )
  }

  if (!hasFallbackContent) {
    return null
  }

  return (
    <div className={containerClassName}>
      <Markdown
        content={msg.content}
        scopeId={messageScopeId}
        showFormulaAccordion={false}
        formulas={msg.formulas}
        references={msg.references}
      />
    </div>
  )
}

const ProposalGroupSection = ({
  isLoading,
  proposalGroups,
  messageId,
  canAct,
  facts,
  verifiedClaims,
  selectedFactId,
  onFactSelect,
  onApproveProposalGroup,
  onApproveProposalGroupItem,
  onRejectProposalGroup,
  onEditProposalGroupItem,
}: {
  isLoading?: boolean
  proposalGroups: NonNullable<ChatMessage['proposalGroups']>
  messageId: number
  canAct: boolean
  facts?: ChatMessage['facts']
  verifiedClaims?: ChatMessage['verifiedClaims']
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
  onApproveProposalGroup?: StructuredStrategistRowProps['onApproveProposalGroup']
  onApproveProposalGroupItem?: StructuredStrategistRowProps['onApproveProposalGroupItem']
  onRejectProposalGroup?: StructuredStrategistRowProps['onRejectProposalGroup']
  onEditProposalGroupItem?: StructuredStrategistRowProps['onEditProposalGroupItem']
}) => {
  if (isLoading || proposalGroups.length === 0) {
    return null
  }

  return (
    <div className="mt-4 max-w-3xl space-y-3">
      {proposalGroups.map((group) => (
        <ToolPermissionCard
          key={group.group_id}
          proposalGroup={group}
          messageId={messageId}
          canAct={canAct}
          facts={facts}
          verifiedClaims={verifiedClaims}
          selectedFactId={selectedFactId}
          onFactSelect={onFactSelect}
          onApproveProposalGroup={onApproveProposalGroup}
          onApproveProposalGroupItem={onApproveProposalGroupItem}
          onRejectProposalGroup={onRejectProposalGroup}
          onEditProposalGroupItem={onEditProposalGroupItem}
        />
      ))}
    </div>
  )
}

const ToolPermissionSection = ({
  isLoading,
  visibleToolPermissions,
  toolPermissions,
  messageId,
  canResolveToolPermissions,
  onToolPermissionDecision,
}: {
  isLoading?: boolean
  visibleToolPermissions: ToolPermissionState[]
  toolPermissions: ToolPermissionState[]
  messageId: number
  canResolveToolPermissions: boolean
  onToolPermissionDecision: StructuredStrategistRowProps['onToolPermissionDecision']
}) => {
  if (isLoading || visibleToolPermissions.length === 0) {
    return null
  }

  return (
    <div className="mt-4 max-w-xl space-y-3">
      {visibleToolPermissions.map((permission) => (
        <ToolPermissionCard
          key={permission.callId}
          permission={permission}
          onDecision={
            canResolveToolPermissions
              ? (callId, approved) => {
                  const nextPermission =
                    toolPermissions.find((candidate) => candidate.callId === callId) ?? permission
                  return onToolPermissionDecision(messageId, nextPermission, approved)
                }
              : undefined
          }
        />
      ))}
    </div>
  )
}

const AskQuestionSection = ({
  isLoading,
  answeredAskQuestions,
  facts,
  verifiedClaims,
  selectedFactId,
  onFactSelect,
}: {
  isLoading?: boolean
  answeredAskQuestions: ToolPermissionState[]
  facts: NonNullable<StructuredStrategistRowProps['msg']['facts']>
  verifiedClaims?: StructuredStrategistRowProps['msg']['verifiedClaims']
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
}) => {
  if (isLoading || answeredAskQuestions.length === 0) {
    return null
  }

  return (
    <div className="mt-4 max-w-3xl space-y-3">
      {answeredAskQuestions.map((permission) => (
        <AskQuestionCard
          key={permission.callId}
          permission={permission}
          className="w-full"
          facts={facts}
          verifiedClaims={verifiedClaims}
          selectedFactId={selectedFactId}
          onFactSelect={onFactSelect}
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

const MessageFooterToolbar = ({
  sourceUrls,
  msg,
  onFeedback,
  onRegenerate,
}: {
  sourceUrls: string[]
  msg: ChatMessage
  onFeedback?: StructuredStrategistRowProps['onFeedback']
  onRegenerate?: StructuredStrategistRowProps['onRegenerate']
}) => {
  const showToolbar = !msg.isLoading && msg.sseComplete !== false
  const showFeedback = showToolbar && !!msg.interactionId && !!onFeedback
  const showRegenerate = showToolbar && !!msg.interactionId && !!onRegenerate
  const hasSources = sourceUrls.length > 0

  const textToCopy = useMemo(() => {
    const parts = msg.parts ?? EMPTY_PARTS
    const facts = msg.facts ?? []
    if (hasAnalysisParts(parts)) {
      const fromParts = deriveMarkdownFromParts(parts, facts).trim()
      if (fromParts.length > 0) {
        return fromParts
      }
    }
    return msg.content.trim()
  }, [msg.content, msg.facts, msg.parts])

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

  const handleCopySourceLinks = useCallback(async () => {
    if (sourceUrls.length === 0) {
      return
    }
    try {
      await copyTextToClipboard(sourceUrls.join('\n'))
      toast.success('Copied', { description: 'Source links are on the clipboard.' })
    } catch {
      toast.error('Could not copy', { description: 'Clipboard permission may be blocked.' })
    }
  }, [sourceUrls])

  const feedback = msg.feedback ?? null
  const iconButtonClass = (active: boolean): string =>
    [
      'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded p-0 transition-colors',
      'disabled:cursor-not-allowed disabled:opacity-50',
      active ? 'text-zinc-900' : 'text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700',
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

        <Popover>
          <MessageFooterIconTooltip label="More options">
            <PopoverTrigger asChild>
              <button type="button" aria-label="More options" className={inactiveIcon}>
                <HugeiconsIcon icon={MoreHorizontalIcon} size={15} strokeWidth={1.6} aria-hidden />
              </button>
            </PopoverTrigger>
          </MessageFooterIconTooltip>
          <PopoverContent align="start" sideOffset={6} className="w-auto p-2">
            {hasSources ? (
              <button
                type="button"
                className="w-full rounded px-2 py-1.5 text-left text-[12px] text-zinc-700 hover:bg-zinc-100"
                onClick={() => {
                  void handleCopySourceLinks()
                }}
              >
                Copy source links
              </button>
            ) : (
              <p className="px-2 py-1 text-[11px] text-zinc-500">
                No extra actions for this message.
              </p>
            )}
          </PopoverContent>
        </Popover>

        <SourcesGroup sourceUrls={sourceUrls} />
      </div>
    </TooltipProvider>
  )
}

export const StructuredStrategistRow = ({
  msg,
  onFactSelect,
  onApproveProposalGroup,
  onApproveProposalGroupItem,
  onRejectProposalGroup,
  onEditProposalGroupItem,
  onToolPermissionDecision,
  onFeedback,
  onRegenerate,
}: StructuredStrategistRowProps) => {
  const thinkingSteps = msg.thinkingSteps ?? []
  const parts = msg.parts ?? EMPTY_PARTS
  const facts = msg.facts ?? []
  const proposalGroups = msg.proposalGroups ?? []
  const toolPermissions = msg.toolPermissions ?? []
  const visibleToolPermissions = toolPermissions.filter(
    (permission) =>
      permission.toolName !== ASK_USER_QUESTION_TOOL_NAME &&
      !permission.toolName.startsWith('propose_') &&
      shouldShowToolPermissionCard(permission)
  )
  const answeredAskQuestions = toolPermissions.filter(shouldShowAnsweredAskQuestionCard)
  const messageScopeId = `message-${msg.id}`
  const sourceUrls = deriveSourceUrlsFromFacts(facts, msg.sourceUrls, msg.sources)
  const hasFormulas = !!msg.formulas && Object.keys(msg.formulas).length > 0
  /** History rows omit `sseComplete`; only an active stream uses `false` until the HTTP chunk completes. */
  const canResolveToolPermissions = msg.sseComplete !== false

  return (
    <div className="py-1">
      <ThinkingSection msg={msg} thinkingSteps={thinkingSteps} />

      <NarrativeSection
        msg={msg}
        parts={parts}
        facts={facts}
        messageScopeId={messageScopeId}
        onFactSelect={(factId) => onFactSelect(msg.id, factId)}
      />

      <AskQuestionSection
        isLoading={msg.isLoading}
        answeredAskQuestions={answeredAskQuestions}
        facts={facts}
        verifiedClaims={msg.verifiedClaims}
        selectedFactId={msg.selectedFactId ?? null}
        onFactSelect={(factId) => onFactSelect(msg.id, factId)}
      />

      <ProposalGroupSection
        isLoading={msg.isLoading}
        proposalGroups={proposalGroups}
        messageId={msg.id}
        canAct={canResolveToolPermissions}
        facts={facts}
        verifiedClaims={msg.verifiedClaims}
        selectedFactId={msg.selectedFactId ?? null}
        onFactSelect={(factId) => onFactSelect(msg.id, factId)}
        onApproveProposalGroup={onApproveProposalGroup}
        onApproveProposalGroupItem={onApproveProposalGroupItem}
        onRejectProposalGroup={onRejectProposalGroup}
        onEditProposalGroupItem={onEditProposalGroupItem}
      />

      <ToolPermissionSection
        isLoading={msg.isLoading}
        visibleToolPermissions={visibleToolPermissions}
        toolPermissions={toolPermissions}
        messageId={msg.id}
        canResolveToolPermissions={canResolveToolPermissions}
        onToolPermissionDecision={onToolPermissionDecision}
      />

      {!msg.isLoading && hasFormulas && msg.formulas && (
        <div className="max-w-5xl">
          <FormulaAccordion formulas={msg.formulas} />
        </div>
      )}

      {!msg.isLoading && msg.sseComplete !== false && facts.length > 0 && (
        <ReferenceList
          scopeId={messageScopeId}
          facts={facts}
          verifiedClaims={msg.verifiedClaims}
          references={msg.references}
          selectedFactId={msg.selectedFactId ?? null}
        />
      )}

      <MessageFooterToolbar
        sourceUrls={sourceUrls}
        msg={msg}
        onFeedback={onFeedback}
        onRegenerate={onRegenerate}
      />
    </div>
  )
}
