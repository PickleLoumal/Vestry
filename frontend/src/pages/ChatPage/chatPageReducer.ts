import type {
  AnalysisPart,
  ArtifactPayload,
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
  mergeRunTimelineItems,
  settleRunningRunTimelineTools,
  upsertFactRows,
  upsertProposalGroups,
  upsertSourceRows,
  upsertToolPermissions,
} from './chatStreamUtils'
import type { ProposalGroupView } from './proposals/types'
import type {
  ChatMessage,
  RunTimelineItem,
  ThinkingTimelineEvent,
  ToolPermissionState,
} from './types'

export type ChatHistoryState = ChatMessage[]

export interface CommitAssistantDonePayload {
  messageId: number
  interactionId: string
  parts: AnalysisPart[] | null
  facts: FactRow[]
  verifiedClaims: VerifiedClaim[]
  sources: SourceRow[]
  artifacts: ArtifactPayload[]
  proposalGroups: ProposalGroupView[]
  usage: UsageSummary | null
  durationMs: number | null
  providerModel?: string | null
  formulas: Record<string, string>
  formulaFactIds: ChatMessage['formulaFactIds']
  timestamp: string
  ref: string
}

export type ChatPageAction =
  | { type: 'replace_history'; history: ChatMessage[] }
  | { type: 'clear_conversation' }
  | { type: 'append_user_message'; message: ChatMessage }
  | { type: 'append_loading_message'; message: ChatMessage }
  | { type: 'remove_message'; messageId: number }
  | { type: 'remove_loading_message'; messageId: number }
  | { type: 'set_message_interaction_id'; messageId: number; interactionId: string }
  | {
      type: 'set_message_streaming_state'
      messageId: number
      isLoading: boolean
      sseComplete: boolean
    }
  | { type: 'select_fact'; messageId: number; factId: string | null }
  | { type: 'append_thinking_chunks'; messageId: number; chunks: ThinkingTimelineEvent[] }
  | { type: 'upsert_run_timeline_item'; messageId: number; item: RunTimelineItem }
  | { type: 'append_reasoning_text'; messageId: number; text: string }
  | { type: 'upsert_fact'; messageId: number; fact: FactRow }
  | { type: 'upsert_source'; messageId: number; source: SourceRow }
  | { type: 'upsert_artifact'; messageId: number; artifact: ArtifactPayload }
  | { type: 'upsert_proposal_group'; messageId: number; group: ProposalGroupView }
  | { type: 'upsert_tool_permission'; messageId: number; permission: ToolPermissionState }
  | {
      type: 'set_message_feedback'
      messageId: number
      feedback: ChatMessage['feedback']
      pending: boolean
    }
  | { type: 'append_text_part'; messageId: number; text: string }
  | { type: 'append_ref_part'; messageId: number; factId: string }
  | { type: 'commit_assistant_done'; payload: CommitAssistantDonePayload }
  | { type: 'commit_assistant_error'; messageId: number; errorMessage: string }
  | { type: 'settle_run_timeline_tools'; messageId: number; summary: string }
  | { type: 'mark_sse_complete'; messageId: number }
  | {
      /**
       * Merge the `session_state` sidecar frame (VES-168 a-session-state) into
       * the transcript: per-interaction feedback votes and hydrated proposal
       * groups. Keyed by `interactionId` (not frontend `message.id`) and applied
       * only to the answer (strategist) row of each interaction — the user row
       * shares the same `interactionId` but carries no vote/proposal state.
       * Idempotent (upsert), so it is safe to re-apply after `replace_history`.
       */
      type: 'merge_session_state'
      feedbackVotes: Record<string, ChatMessage['feedback']>
      proposalGroups: Record<string, ProposalGroupView[]>
    }

const appendMessage = (state: ChatHistoryState, message: ChatMessage): ChatHistoryState => [
  ...state,
  message,
]

const tokenizedMarkdownFromParts = (parts: AnalysisPart[] | null | undefined): string =>
  ensureAnalysisParts(parts)
    .map((part) => {
      if (part.type === 'text') return part.text
      if (part.type === 'ref') return `{{FACT:${part.fact_id}}}`
      if (part.type === 'artifact_ref') return `{{ARTIFACT:${part.artifact_id}}}`
      return `{{PROPOSAL:${part.group_id}}}`
    })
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

const mergeVerifiedClaims = (
  existing: VerifiedClaim[] | undefined,
  next: VerifiedClaim[] | undefined
): VerifiedClaim[] => {
  const byFactId = new Map<string, VerifiedClaim>()
  for (const claim of existing ?? []) {
    byFactId.set(claim.fact_id, claim)
  }
  for (const claim of next ?? []) {
    byFactId.set(claim.fact_id, claim)
  }
  return [...byFactId.values()]
}

const mergeArtifacts = (
  existing: ArtifactPayload[] | undefined,
  next: ArtifactPayload[] | undefined
): ArtifactPayload[] => {
  const current = existing ?? []
  const knownIds = new Set(current.map((artifact) => artifact.artifact_id))
  return [...current, ...(next ?? []).filter((artifact) => !knownIds.has(artifact.artifact_id))]
}

const commitAssistantDone = (
  message: ChatMessage,
  payload: CommitAssistantDonePayload
): ChatMessage => {
  const nextFacts = (payload.facts ?? []).reduce(
    (facts, fact) => upsertFactRows(facts, fact),
    message.facts ?? []
  )
  const nextParts =
    payload.parts === null ? ensureAnalysisParts(message.parts) : ensureAnalysisParts(payload.parts)
  const derivedContent = deriveMarkdownFromParts(nextParts, nextFacts)
  const nextSelectedFactId =
    message.selectedFactId && nextFacts.some((fact) => fact.id === message.selectedFactId)
      ? message.selectedFactId
      : null
  const persistedReasoningText = message.reasoningText?.trim().length
    ? message.reasoningText
    : undefined

  return {
    ...message,
    isLoading: false,
    content: derivedContent,
    parts: nextParts,
    facts: nextFacts,
    verifiedClaims: mergeVerifiedClaims(message.verifiedClaims, payload.verifiedClaims),
    sources: (payload.sources ?? []).reduce(
      (sources, source) => upsertSourceRows(sources, source),
      message.sources ?? []
    ),
    artifacts: mergeArtifacts(message.artifacts, payload.artifacts),
    proposalGroups: (payload.proposalGroups ?? []).reduce(
      (groups, group) => upsertProposalGroups(groups, group),
      message.proposalGroups ?? []
    ),
    usage: payload.usage ?? null,
    durationMs: payload.durationMs ?? null,
    providerModel: payload.providerModel ?? null,
    formulas: payload.formulas ?? {},
    formulaFactIds: payload.formulaFactIds ?? {},
    reasoningText: persistedReasoningText,
    selectedFactId: nextSelectedFactId,
    timestamp: payload.timestamp,
    interactionId: payload.interactionId,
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
  removeMessage: (messageId: number): ChatPageAction => ({
    type: 'remove_message',
    messageId,
  }),
  setMessageInteractionId: (messageId: number, interactionId: string): ChatPageAction => ({
    type: 'set_message_interaction_id',
    messageId,
    interactionId,
  }),
  setMessageStreamingState: (
    messageId: number,
    isLoading: boolean,
    sseComplete: boolean
  ): ChatPageAction => ({
    type: 'set_message_streaming_state',
    messageId,
    isLoading,
    sseComplete,
  }),
  selectFact: (messageId: number, factId: string | null): ChatPageAction => ({
    type: 'select_fact',
    messageId,
    factId,
  }),
  appendThinkingChunks: (messageId: number, chunks: ThinkingTimelineEvent[]): ChatPageAction => ({
    type: 'append_thinking_chunks',
    messageId,
    chunks,
  }),
  upsertRunTimelineItem: (messageId: number, item: RunTimelineItem): ChatPageAction => ({
    type: 'upsert_run_timeline_item',
    messageId,
    item,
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
  upsertArtifact: (messageId: number, artifact: ArtifactPayload): ChatPageAction => ({
    type: 'upsert_artifact',
    messageId,
    artifact,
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
  setMessageFeedback: (
    messageId: number,
    feedback: ChatMessage['feedback'],
    pending = false
  ): ChatPageAction => ({
    type: 'set_message_feedback',
    messageId,
    feedback,
    pending,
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
  settleRunTimelineTools: (messageId: number, summary: string): ChatPageAction => ({
    type: 'settle_run_timeline_tools',
    messageId,
    summary,
  }),
  markSseComplete: (messageId: number): ChatPageAction => ({
    type: 'mark_sse_complete',
    messageId,
  }),
  mergeSessionState: (input: {
    feedbackVotes: Record<string, ChatMessage['feedback']>
    proposalGroups: Record<string, ProposalGroupView[]>
  }): ChatPageAction => ({
    type: 'merge_session_state',
    feedbackVotes: input.feedbackVotes,
    proposalGroups: input.proposalGroups,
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

    case 'remove_message':
      return state.filter((message) => message.id !== action.messageId)

    case 'remove_loading_message':
      return removeLoadingMessage(state, action.messageId)

    case 'set_message_interaction_id':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        interactionId: action.interactionId,
      }))

    case 'set_message_streaming_state':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        isLoading: action.isLoading,
        sseComplete: action.sseComplete,
      }))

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

    case 'upsert_run_timeline_item':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        runTimeline: mergeRunTimelineItems(message.runTimeline, [action.item]),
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

    case 'upsert_artifact':
      return updateMessageById(state, action.messageId, (message) => {
        const current = message.artifacts ?? []
        const nextIndex = current.findIndex(
          (artifact) => artifact.artifact_id === action.artifact.artifact_id
        )
        const artifacts =
          nextIndex < 0
            ? [...current, action.artifact]
            : current.map((artifact, index) => (index === nextIndex ? action.artifact : artifact))
        return { ...message, artifacts }
      })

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

    case 'set_message_feedback':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        feedback: action.feedback ?? null,
        feedbackPending: action.pending,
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
        role: 'strategist',
        content: `Error: ${action.errorMessage}`,
        parts: EMPTY_PARTS,
        facts: [],
        sources: [],
        artifacts: [],
        proposalGroups: [],
        usage: null,
        durationMs: null,
        runTimeline: settleRunningRunTimelineTools(message.runTimeline, action.errorMessage),
      }))

    case 'settle_run_timeline_tools':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        runTimeline: settleRunningRunTimelineTools(message.runTimeline, action.summary),
      }))

    case 'mark_sse_complete':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        sseComplete: true,
        isLoading: false,
      }))

    case 'merge_session_state': {
      const { feedbackVotes, proposalGroups } = action
      let changed = false
      const nextState = state.map((message) => {
        // Vote + proposal hydration belong to the answer row only; the user row
        // shares the interactionId but carries no such state.
        if (message.role === 'user' || !message.interactionId) {
          return message
        }
        const interactionId = message.interactionId
        const hasVote = interactionId in feedbackVotes
        const groups = proposalGroups[interactionId]
        if (!hasVote && (!groups || groups.length === 0)) {
          return message
        }
        let nextMessage = message
        if (hasVote) {
          const vote = feedbackVotes[interactionId] ?? null
          if ((message.feedback ?? null) !== vote && !message.feedbackPending) {
            nextMessage = { ...nextMessage, feedback: vote }
          }
        }
        if (groups && groups.length > 0) {
          let mergedGroups = nextMessage.proposalGroups ?? []
          let mergedTimeline = nextMessage.runTimeline
          for (const group of groups) {
            mergedGroups = upsertProposalGroups(mergedGroups, group)
            if (
              mergedTimeline?.some(
                (item) => item.kind === 'proposal' && item.groupId === group.group_id
              )
            ) {
              mergedTimeline = mergeRunTimelineItems(mergedTimeline, [
                {
                  kind: 'proposal',
                  groupId: group.group_id,
                  proposalGroup: group,
                },
              ])
            }
          }
          if (mergedGroups !== (nextMessage.proposalGroups ?? [])) {
            nextMessage = {
              ...nextMessage,
              proposalGroups: mergedGroups,
              runTimeline: mergedTimeline,
            }
          }
        }
        if (nextMessage !== message) {
          changed = true
        }
        return nextMessage
      })
      return changed ? nextState : state
    }

    default:
      return state
  }
}
