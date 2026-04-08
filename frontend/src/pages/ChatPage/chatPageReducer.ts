import type {
  AnalysisPart,
  FactRow,
  SourceRow,
  UsageSummary,
  VerifiedClaim,
} from '@/shared/api/streaming'
import {
  EMPTY_PARTS,
  analysisPartsFromMarkdown,
  appendAnalysisPart,
  appendThinkingSteps,
  deriveMarkdownFromParts,
  ensureAnalysisParts,
  formatReasoningTokenSummary,
  upsertApprovalRequests,
  upsertFactRows,
  upsertProposalGroups,
  upsertSourceRows,
  upsertToolPermissions,
} from './chatStreamUtils'
import type {
  ApprovalRequest,
  ChatMessage,
  ProposalGroupView,
  ThinkingTimelineEvent,
  ToolPermissionState,
} from './types'

export type ChatHistoryState = ChatMessage[]

export interface CommitAssistantDonePayload {
  messageId: number
  parts: AnalysisPart[]
  facts: FactRow[]
  verifiedClaims: VerifiedClaim[]
  sources: SourceRow[]
  approvals: ApprovalRequest[]
  proposalGroups: ProposalGroupView[]
  usage: UsageSummary | null
  durationMs: number | null
  formulas: Record<string, string>
  formulaFactIds: ChatMessage['formulaFactIds']
  timestamp: string
  ref: string
}

export interface ApplyApprovalDecisionPayload {
  messageId: number
  proposalId: string
  status: 'approved' | 'rejected' | 'pending'
  executionResult: Record<string, unknown> | null
}

export type ChatPageAction =
  | { type: 'replace_history'; history: ChatMessage[] }
  | { type: 'clear_conversation' }
  | { type: 'append_user_message'; message: ChatMessage }
  | { type: 'append_loading_message'; message: ChatMessage }
  | { type: 'remove_loading_message'; messageId: number }
  | { type: 'select_fact'; messageId: number; factId: string }
  | { type: 'append_thinking_chunks'; messageId: number; chunks: ThinkingTimelineEvent[] }
  | { type: 'append_reasoning_text'; messageId: number; text: string }
  | { type: 'upsert_fact'; messageId: number; fact: FactRow }
  | { type: 'upsert_source'; messageId: number; source: SourceRow }
  | { type: 'upsert_approval'; messageId: number; approval: ApprovalRequest }
  | { type: 'upsert_proposal_group'; messageId: number; group: ProposalGroupView }
  | { type: 'upsert_tool_permission'; messageId: number; permission: ToolPermissionState }
  | { type: 'append_text_part'; messageId: number; text: string }
  | { type: 'append_ref_part'; messageId: number; factId: string }
  | { type: 'commit_assistant_done'; payload: CommitAssistantDonePayload }
  | { type: 'commit_assistant_error'; messageId: number; errorMessage: string }
  | { type: 'mark_sse_complete'; messageId: number }
  | { type: 'apply_approval_decision'; payload: ApplyApprovalDecisionPayload }

const appendMessage = (state: ChatHistoryState, message: ChatMessage): ChatHistoryState => [
  ...state,
  message,
]

const tokenizedMarkdownFromParts = (parts: AnalysisPart[] | null | undefined): string =>
  ensureAnalysisParts(parts)
    .map((part) => (part.type === 'text' ? part.text : `{{FACT:${part.fact_id}}}`))
    .join('')

const updateMessageById = (
  state: ChatHistoryState,
  messageId: number,
  updater: (message: ChatMessage) => ChatMessage
): ChatHistoryState => {
  let found = false

  const nextState = state.map((message) => {
    if (message.id !== messageId) {
      return message
    }

    found = true
    return updater(message)
  })

  return found ? nextState : state
}

const removeLoadingMessage = (state: ChatHistoryState, messageId: number): ChatHistoryState =>
  state.filter((message) => message.id !== messageId || !message.isLoading)

const commitAssistantDone = (
  message: ChatMessage,
  payload: CommitAssistantDonePayload
): ChatMessage => {
  const nextFacts = payload.facts ?? []
  const nextParts = ensureAnalysisParts(payload.parts)
  const derivedContent = deriveMarkdownFromParts(nextParts, nextFacts)
  const nextSelectedFactId =
    message.selectedFactId && nextFacts.some((fact) => fact.id === message.selectedFactId)
      ? message.selectedFactId
      : null
  const persistedReasoningText = message.reasoningText?.trim().length
    ? message.reasoningText
    : formatReasoningTokenSummary(payload.usage)

  return {
    ...message,
    isLoading: false,
    content: derivedContent,
    parts: nextParts,
    facts: nextFacts,
    verifiedClaims: payload.verifiedClaims ?? [],
    sources: payload.sources ?? [],
    approvals: payload.approvals ?? [],
    proposalGroups: payload.proposalGroups ?? message.proposalGroups ?? [],
    usage: payload.usage ?? null,
    durationMs: payload.durationMs ?? null,
    formulas: payload.formulas ?? {},
    formulaFactIds: payload.formulaFactIds ?? {},
    reasoningText: persistedReasoningText,
    selectedFactId: nextSelectedFactId,
    timestamp: payload.timestamp,
    ref: payload.ref,
  }
}

export const chatPageActions = {
  replaceHistory: (history: ChatMessage[]): ChatPageAction => ({
    type: 'replace_history',
    history,
  }),
  clearConversation: (): ChatPageAction => ({
    type: 'clear_conversation',
  }),
  appendUserMessage: (message: ChatMessage): ChatPageAction => ({
    type: 'append_user_message',
    message,
  }),
  appendLoadingMessage: (message: ChatMessage): ChatPageAction => ({
    type: 'append_loading_message',
    message,
  }),
  removeLoadingMessage: (messageId: number): ChatPageAction => ({
    type: 'remove_loading_message',
    messageId,
  }),
  selectFact: (messageId: number, factId: string): ChatPageAction => ({
    type: 'select_fact',
    messageId,
    factId,
  }),
  appendThinkingChunks: (messageId: number, chunks: ThinkingTimelineEvent[]): ChatPageAction => ({
    type: 'append_thinking_chunks',
    messageId,
    chunks,
  }),
  appendReasoningText: (messageId: number, text: string): ChatPageAction => ({
    type: 'append_reasoning_text',
    messageId,
    text,
  }),
  upsertFact: (messageId: number, fact: FactRow): ChatPageAction => ({
    type: 'upsert_fact',
    messageId,
    fact,
  }),
  upsertSource: (messageId: number, source: SourceRow): ChatPageAction => ({
    type: 'upsert_source',
    messageId,
    source,
  }),
  upsertApproval: (messageId: number, approval: ApprovalRequest): ChatPageAction => ({
    type: 'upsert_approval',
    messageId,
    approval,
  }),
  upsertProposalGroup: (messageId: number, group: ProposalGroupView): ChatPageAction => ({
    type: 'upsert_proposal_group',
    messageId,
    group,
  }),
  upsertToolPermission: (messageId: number, permission: ToolPermissionState): ChatPageAction => ({
    type: 'upsert_tool_permission',
    messageId,
    permission,
  }),
  appendTextPart: (messageId: number, text: string): ChatPageAction => ({
    type: 'append_text_part',
    messageId,
    text,
  }),
  appendRefPart: (messageId: number, factId: string): ChatPageAction => ({
    type: 'append_ref_part',
    messageId,
    factId,
  }),
  commitAssistantDone: (payload: CommitAssistantDonePayload): ChatPageAction => ({
    type: 'commit_assistant_done',
    payload,
  }),
  commitAssistantError: (messageId: number, errorMessage: string): ChatPageAction => ({
    type: 'commit_assistant_error',
    messageId,
    errorMessage,
  }),
  markSseComplete: (messageId: number): ChatPageAction => ({
    type: 'mark_sse_complete',
    messageId,
  }),
  applyApprovalDecision: (payload: ApplyApprovalDecisionPayload): ChatPageAction => ({
    type: 'apply_approval_decision',
    payload,
  }),
}

export const chatPageReducer = (
  state: ChatHistoryState,
  action: ChatPageAction
): ChatHistoryState => {
  switch (action.type) {
    case 'replace_history':
      return action.history

    case 'clear_conversation':
      return []

    case 'append_user_message':
    case 'append_loading_message':
      return appendMessage(state, action.message)

    case 'remove_loading_message':
      return removeLoadingMessage(state, action.messageId)

    case 'select_fact':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        selectedFactId: action.factId,
      }))

    case 'append_thinking_chunks':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        thinkingSteps: appendThinkingSteps(message.thinkingSteps, action.chunks),
      }))

    case 'append_reasoning_text':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        reasoningText: (message.reasoningText ?? '') + action.text,
      }))

    case 'upsert_fact':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        facts: upsertFactRows(message.facts, action.fact),
      }))

    case 'upsert_source':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        sources: upsertSourceRows(message.sources, action.source),
      }))

    case 'upsert_approval':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        approvals: upsertApprovalRequests(message.approvals, action.approval),
      }))

    case 'upsert_proposal_group':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        proposalGroups: upsertProposalGroups(message.proposalGroups ?? [], action.group),
      }))

    case 'upsert_tool_permission':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        toolPermissions: upsertToolPermissions(message.toolPermissions, action.permission),
      }))

    case 'append_text_part':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        parts: analysisPartsFromMarkdown(tokenizedMarkdownFromParts(message.parts) + action.text),
      }))

    case 'append_ref_part':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        parts: appendAnalysisPart(message.parts, {
          type: 'ref',
          fact_id: action.factId,
        }),
      }))

    case 'commit_assistant_done':
      return updateMessageById(state, action.payload.messageId, (message) =>
        commitAssistantDone(message, action.payload)
      )

    case 'commit_assistant_error':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        isLoading: false,
        role: 'system',
        content: `Error: ${action.errorMessage}`,
        parts: EMPTY_PARTS,
        facts: [],
        sources: [],
        approvals: [],
        proposalGroups: [],
        usage: null,
        durationMs: null,
      }))

    case 'mark_sse_complete':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        sseComplete: true,
      }))

    case 'apply_approval_decision':
      return updateMessageById(state, action.payload.messageId, (message) => {
        const nextApprovals = (message.approvals ?? []).map((approval) =>
          approval.proposal_id === action.payload.proposalId
            ? {
                ...approval,
                status: action.payload.status,
                executionResult: action.payload.executionResult,
              }
            : approval
        )
        const itemStatus =
          action.payload.status === 'approved'
            ? 'approved'
            : action.payload.status === 'rejected'
              ? 'rejected'
              : 'pending'
        const nextGroups = (message.proposalGroups ?? []).map((g) => ({
          ...g,
          items: g.items.map((it) =>
            it.legacy_proposal_id === action.payload.proposalId
              ? {
                  ...it,
                  status: itemStatus,
                  execution_result: action.payload.executionResult,
                }
              : it
          ),
        }))
        return { ...message, approvals: nextApprovals, proposalGroups: nextGroups }
      })

    default:
      return state
  }
}
