import {
  FormulaAccordion,
  Markdown,
  ReferenceList,
  StructuredDocumentRenderer,
} from '@/components/widgets'
import { AskQuestionCard, ASK_USER_QUESTION_TOOL_NAME } from './AskQuestionCard'
import { ThinkingBlock } from './ThinkingBlock'
import { ToolPermissionCard } from './ToolPermissionCard'
import { EMPTY_PARTS, deriveSourceUrlsFromFacts, hasAnalysisParts } from './chatStreamUtils'
import type { ChatMessage, ToolPermissionState } from './types'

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
  return Object.values(answers).some((value) => typeof value === 'string' && value.trim().length > 0)
}

export interface StructuredStrategistRowProps {
  msg: ChatMessage
  onFactSelect: (messageId: number, factId: string) => void
  onApproveProposalGroup?: (
    messageId: number,
    groupId: string,
    version: number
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
  onApproveProposalGroup,
  onRejectProposalGroup,
  onEditProposalGroupItem,
}: {
  isLoading?: boolean
  proposalGroups: NonNullable<ChatMessage['proposalGroups']>
  messageId: number
  canAct: boolean
  onApproveProposalGroup?: StructuredStrategistRowProps['onApproveProposalGroup']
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
          onApproveProposalGroup={onApproveProposalGroup}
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
}: {
  isLoading?: boolean
  answeredAskQuestions: ToolPermissionState[]
}) => {
  if (isLoading || answeredAskQuestions.length === 0) {
    return null
  }

  return (
    <div className="mt-4 max-w-3xl space-y-3">
      {answeredAskQuestions.map((permission) => (
        <AskQuestionCard key={permission.callId} permission={permission} className="w-full" />
      ))}
    </div>
  )
}

const SourceLinksSection = ({ sourceUrls }: { sourceUrls: string[] }) => {
  if (sourceUrls.length === 0) {
    return null
  }

  return (
    <div className="mt-8 flex items-center gap-4">
      <div className="flex items-center gap-2">
        <div className="flex items-center -space-x-1.5">
          {sourceUrls.slice(0, 5).map((url, index) => {
            const domain = getDomain(url)
            const faviconUrl = `https://www.google.com/s2/favicons?domain=${domain}&sz=16`

            return (
              <a
                key={url}
                href={url}
                target="_blank"
                rel="noopener noreferrer"
                title={domain}
                className="relative w-4 h-4 rounded-full bg-white border border-zinc-200 flex items-center justify-center overflow-hidden hover:z-10 hover:scale-125 transition-transform"
                style={{ zIndex: 10 - index }}
              >
                <img
                  src={faviconUrl}
                  alt={domain}
                  className="w-2.5 h-2.5"
                  onError={(event) => {
                    ;(event.target as HTMLImageElement).style.display = 'none'
                    ;(event.target as HTMLImageElement).nextElementSibling?.classList.remove(
                      'hidden'
                    )
                  }}
                />
                <span className="hidden text-[7px] font-medium text-zinc-500">
                  {domain.charAt(0)}
                </span>
              </a>
            )
          })}
        </div>
        <span className="text-[11px] text-zinc-400">
          {sourceUrls.length} source{sourceUrls.length > 1 ? 's' : ''}
        </span>
      </div>
    </div>
  )
}

export const StructuredStrategistRow = ({
  msg,
  onFactSelect,
  onApproveProposalGroup,
  onRejectProposalGroup,
  onEditProposalGroupItem,
  onToolPermissionDecision,
  onAskUserQuestionSubmit,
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
      />

      <ProposalGroupSection
        isLoading={msg.isLoading}
        proposalGroups={proposalGroups}
        messageId={msg.id}
        canAct={canResolveToolPermissions}
        onApproveProposalGroup={onApproveProposalGroup}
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

      <SourceLinksSection sourceUrls={sourceUrls} />
    </div>
  )
}
