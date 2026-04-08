import {
  FormulaAccordion,
  Markdown,
  ReferenceList,
  StructuredDocumentRenderer,
} from '@/components/widgets'
import { ApprovalCard } from './ApprovalCard'
import { ProposalTableCard } from './ProposalTableCard'
import { ThinkingBlock } from './ThinkingBlock'
import { ToolPermissionCard } from './ToolPermissionCard'
import { EMPTY_PARTS, deriveSourceUrlsFromFacts, hasAnalysisParts } from './chatStreamUtils'
import type { ChatMessage } from './types'

export interface StructuredStrategistRowProps {
  msg: ChatMessage
  onFactSelect: (messageId: number, factId: string) => void
  onApprovalDecision: (
    messageId: number,
    proposalId: string,
    approved: boolean
  ) => Promise<void> | void
  onApproveProposalGroup?: (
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
}

const getDomain = (url: string): string => {
  try {
    return new URL(url).hostname.replace('www.', '')
  } catch {
    return url.slice(0, 30)
  }
}

export const StructuredStrategistRow = ({
  msg,
  onFactSelect,
  onApprovalDecision,
  onApproveProposalGroup,
  onEditProposalGroupItem,
  onToolPermissionDecision,
}: StructuredStrategistRowProps) => {
  const thinkingSteps = msg.thinkingSteps ?? []
  const parts = msg.parts ?? EMPTY_PARTS
  const facts = msg.facts ?? []
  const approvals = msg.approvals ?? []
  const proposalGroups = msg.proposalGroups ?? []
  const legacyIdsInGroups = new Set(
    proposalGroups.flatMap((g) =>
      g.items.map((i) => i.legacy_proposal_id).filter((x): x is string => !!x)
    )
  )
  const approvalCards = approvals.filter((a) => !legacyIdsInGroups.has(a.proposal_id))
  const toolPermissions = msg.toolPermissions ?? []
  const messageScopeId = `message-${msg.id}`
  const sourceUrls = deriveSourceUrlsFromFacts(facts, msg.sourceUrls, msg.sources)
  const hasStructuredNarrative = hasAnalysisParts(parts)
  const hasFallbackContent = !hasStructuredNarrative && msg.content.trim().length > 0
  const hasSourceUrls = sourceUrls.length > 0
  const hasFormulas = !!msg.formulas && Object.keys(msg.formulas).length > 0
  const canResolveToolPermissions = msg.sseComplete !== undefined

  return (
    <div className="py-1">
      {msg.isLoading ? (
        <ThinkingBlock
          steps={thinkingSteps}
          startTime={msg.thinkingStartTime ?? Date.now()}
          isComplete={false}
          reasoningText={msg.reasoningText}
        />
      ) : thinkingSteps.length > 0 || msg.reasoningText ? (
        <div className="mb-6">
          <ThinkingBlock
            steps={thinkingSteps}
            startTime={msg.thinkingStartTime ?? Date.now()}
            isComplete={true}
            reasoningText={msg.reasoningText}
          />
        </div>
      ) : null}

      {hasStructuredNarrative ? (
        <div className={msg.isLoading ? 'mt-4 max-w-5xl' : 'max-w-5xl'}>
          <StructuredDocumentRenderer
            parts={parts}
            facts={facts}
            verifiedClaims={msg.verifiedClaims}
            selectedFactId={msg.selectedFactId ?? null}
            onFactSelect={(factId) => onFactSelect(msg.id, factId)}
          />
        </div>
      ) : hasFallbackContent ? (
        <div className={msg.isLoading ? 'mt-4 max-w-5xl' : 'max-w-5xl'}>
          <Markdown
            content={msg.content}
            scopeId={messageScopeId}
            showFormulaAccordion={false}
            formulas={msg.formulas}
            references={msg.references}
          />
        </div>
      ) : null}

      {!msg.isLoading && proposalGroups.length > 0 && onApproveProposalGroup && (
        <div className="mt-4 max-w-3xl space-y-3">
          {proposalGroups.map((group) => (
            <ProposalTableCard
              key={group.group_id}
              group={group}
              messageId={msg.id}
              canAct={canResolveToolPermissions}
              onApproveAll={onApproveProposalGroup}
              onEditItem={onEditProposalGroupItem}
              onRowDecision={(messageId, proposalId, approved) =>
                onApprovalDecision(messageId, proposalId, approved)
              }
            />
          ))}
        </div>
      )}

      {!msg.isLoading && approvalCards.length > 0 && (
        <div className="mt-4 max-w-3xl space-y-3">
          {approvalCards.map((approval) => (
            <ApprovalCard
              key={approval.proposal_id}
              approval={approval}
              onDecision={(proposalId, approved) =>
                onApprovalDecision(msg.id, proposalId, approved)
              }
            />
          ))}
        </div>
      )}

      {!msg.isLoading && toolPermissions.length > 0 && (
        <div className="mt-4 max-w-3xl space-y-3">
          {toolPermissions.map((permission) => (
            <ToolPermissionCard
              key={permission.callId}
              permission={permission}
              onDecision={
                canResolveToolPermissions
                  ? (callId, approved) => {
                      const nextPermission =
                        toolPermissions.find((candidate) => candidate.callId === callId) ??
                        permission
                      return onToolPermissionDecision(msg.id, nextPermission, approved)
                    }
                  : undefined
              }
            />
          ))}
        </div>
      )}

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

      {hasSourceUrls && (
        <div className="mt-8 flex items-center gap-4">
          <div className="flex items-center gap-2">
            <div className="flex items-center -space-x-1.5">
              {sourceUrls.slice(0, 5).map((url, index) => {
                const domain = getDomain(url)
                const faviconUrl = `https://www.google.com/s2/favicons?domain=${domain}&sz=16`

                return (
                  <a
                    key={index}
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
      )}
    </div>
  )
}
