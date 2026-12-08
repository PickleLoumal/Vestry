import type { AnalysisOutcomes } from '@/shared/api/ws'
import type { PostHocVerificationRecord } from '@/shared/api/posthocVerification'
import type { ArtifactPayload } from '@/shared/api/streaming'
import type {
  AnswerDocument,
  AttributionGraphSnapshot,
  MaterializedToolEvidence,
} from '@vestry/runtime-contracts'
import {
  appendThinkingSteps,
  mergeRunTimelineItems,
  finishTimelineTools,
  resolveTimelineToolPermission,
  upsertProposalGroups,
  upsertToolPermissions,
} from './chatStreamUtils'
import type { ProposalGroupView } from './proposals/types'
import type {
  AnswerRevealOrigin,
  ChatMessage,
  RunTimelineItem,
  ThinkingTimelineEvent,
  ToolPermissionState,
} from './types'

export type ChatHistoryState = ChatMessage[]

export type ChatPageAction =
  | { type: 'replace_history'; history: ChatMessage[] }
  | { type: 'clear_conversation' }
  | { type: 'append_user_message'; message: ChatMessage }
  | { type: 'append_loading_message'; message: ChatMessage }
  | { type: 'remove_message'; messageId: number }
  | { type: 'remove_loading_message'; messageId: number }
  | { type: 'set_message_interaction_id'; messageId: number; interactionId: string }
  | { type: 'set_message_timestamp'; messageId: number; timestamp: string }
  | {
      type: 'set_message_streaming_state'
      messageId: number
      isLoading: boolean
      streamComplete: boolean
    }
  | {
      type: 'set_message_turn_timing'
      messageId: number
      thinkingStartTime: number | null
      durationMs: number | null
    }
  | { type: 'append_thinking_chunks'; messageId: number; chunks: ThinkingTimelineEvent[] }
  | {
      type: 'upsert_run_timeline_items'
      messageId: number
      items: RunTimelineItem[]
      workSequence?: number
    }
  | {
      type: 'set_canonical_assistant_item'
      messageId: number
      itemId: string
      text: string
      revealOrigin: AnswerRevealOrigin
      finalItemSequence?: number
    }
  | { type: 'retract_canonical_assistant_item'; messageId: number; itemId: string }
  | {
      type: 'set_evidence_frontier'
      messageId: number
      frontier: NonNullable<ChatMessage['evidenceFrontier']>
    }
  | { type: 'upsert_artifact'; messageId: number; artifact: ArtifactPayload }
  | { type: 'upsert_proposal_group'; messageId: number; group: ProposalGroupView }
  | { type: 'upsert_tool_permission'; messageId: number; permission: ToolPermissionState }
  | {
      type: 'upsert_live_evidence'
      messageId: number
      evidence: MaterializedToolEvidence[]
    }
  | {
      type: 'set_message_feedback'
      messageId: number
      feedback: ChatMessage['feedback']
      pending: boolean
    }
  | {
      type: 'set_attributed_answer'
      messageId: number
      itemId: string
      revealOrigin: AnswerRevealOrigin
      document: AnswerDocument
      attribution: AttributionGraphSnapshot
      memoryCitation?: ChatMessage['memoryCitation']
    }
  | { type: 'provider_retry'; messageId: number; retrying: boolean }
  | { type: 'commit_assistant_error'; messageId: number; errorMessage: string }
  | {
      type: 'mark_stream_complete'
      failureMessage?: string
      messageId: number
      analysisOutcomes?: AnalysisOutcomes
      outcome?: 'completed' | 'failed' | 'interrupted'
    }
  | {
      /**
       * Merge the `session_state` sidecar frame (VES-168 a-session-state) into
       * the transcript: per-interaction feedback votes, hydrated proposal
       * groups, and persisted post-hoc verification. Keyed by `interactionId`
       * (not frontend `message.id`) and applied
       * only to the answer (strategist) row of each interaction — the user row
       * shares the same `interactionId` but carries no answer-side state.
       * Idempotent (upsert), so it is safe to re-apply after `replace_history`.
       */
      type: 'merge_session_state'
      feedbackVotes: Record<string, ChatMessage['feedback']>
      proposalGroups: Record<string, ProposalGroupView[]>
      postHocVerifications: Record<string, PostHocVerificationRecord>
    }

// A replay owns its unpublished array. Reuse the ordinary reducer while building
// it, then publish one immutable array at the boundary instead of copying every
// historical prefix once per event.
const drafts = new WeakSet<ChatHistoryState>()
export const createChatHistoryDraft = (): ChatHistoryState => {
  const state: ChatHistoryState = []
  drafts.add(state)
  return state
}
export const finishChatHistoryDraft = (state: ChatHistoryState): ChatHistoryState => {
  drafts.delete(state)
  return state.slice()
}

export const insertChatHistoryMessage = (
  state: ChatHistoryState,
  message: ChatMessage,
  at = state.length
): ChatHistoryState => {
  const next = drafts.has(state) ? state : state.slice()
  next.splice(at, 0, message)
  const indexes = messageIndexes.get(state)
  if (indexes && drafts.has(state)) {
    for (let position = at; position < next.length; position++)
      indexes.set(next[position].id, position)
  }
  const clients = clientIndexes.get(state)
  if (clients && drafts.has(state) && message.clientUserMessageId)
    clients.set(message.clientUserMessageId, message.id)
  return next
}

const appendMessage = insertChatHistoryMessage

// Point updates preserve order/IDs, so their immutable arrays share one index.
// Structural edits fall through to a new index; duplicate IDs retain first-match semantics.
const messageIndexes = new WeakMap<ChatHistoryState, Map<number, number>>()
const clientIndexes = new WeakMap<ChatHistoryState, Map<string, number>>()
const messageIndex = (state: ChatHistoryState) => {
  let index = messageIndexes.get(state)
  if (!index) {
    const created = new Map<number, number>()
    state.forEach((message, position) => {
      if (!created.has(message.id)) created.set(message.id, position)
    })
    messageIndexes.set(state, created)
    index = created
  }
  return index
}

export const getChatHistoryClientMessage = (state: ChatHistoryState, clientId: string) => {
  let clients = clientIndexes.get(state)
  if (!clients) {
    clients = new Map()
    for (const row of state)
      if (row.clientUserMessageId && !clients.has(row.clientUserMessageId))
        clients.set(row.clientUserMessageId, row.id)
    clientIndexes.set(state, clients)
  }
  const id = clients.get(clientId)
  return id === undefined ? undefined : getChatHistoryMessage(state, id)
}

export const getChatHistoryMessageIndex = (state: ChatHistoryState, messageId: number) =>
  messageIndex(state).get(messageId)

export const getChatHistoryMessage = (state: ChatHistoryState, messageId: number) => {
  const index = messageIndex(state).get(messageId)
  return index === undefined ? undefined : state[index]
}

export const updateMessageById = (
  state: ChatHistoryState,
  messageId: number,
  updater: (message: ChatMessage) => ChatMessage
): ChatHistoryState => {
  const indexes = messageIndex(state)
  const index = indexes.get(messageId) ?? -1
  if (index < 0) return state
  const nextMessage = updater(state[index])
  if (nextMessage === state[index]) return state
  const nextState = drafts.has(state) ? state : state.slice()
  nextState[index] = nextMessage
  if (nextMessage.id === state[index].id) messageIndexes.set(nextState, indexes)
  const clients = clientIndexes.get(state)
  if (clients && nextMessage.clientUserMessageId === state[index].clientUserMessageId)
    clientIndexes.set(nextState, clients)
  return nextState
}

const removeLoadingMessage = (state: ChatHistoryState, messageId: number): ChatHistoryState =>
  state.filter((message) => message.id !== messageId || !message.isLoading)

const clearPendingInteractions = (message: ChatMessage): ChatMessage => {
  const storedPermissionsByCallId = new Map(
    (message.toolPermissions ?? []).map((permission) => [permission.callId, permission] as const)
  )
  const runTimeline = (message.runTimeline ?? []).flatMap((item): RunTimelineItem[] => {
    if (item.kind !== 'ask_question' && item.kind !== 'permission') return [item]
    const permission = resolveTimelineToolPermission(
      item.permission,
      storedPermissionsByCallId.get(item.callId)
    )
    return permission.status === 'pending' ? [] : [{ ...item, permission }]
  })

  return {
    ...message,
    toolPermissions: (message.toolPermissions ?? []).filter(
      (permission) => permission.status !== 'pending'
    ),
    runTimeline,
  }
}

const writeRevealOrigin = (
  message: ChatMessage,
  incoming: AnswerRevealOrigin,
  continuesIdentity: boolean
): AnswerRevealOrigin => {
  if (message.streamComplete === true) return 'immediate'
  if (continuesIdentity && message.answerRevealOrigin) return message.answerRevealOrigin
  return incoming
}

const upsertLiveEvidence = (
  existing: MaterializedToolEvidence[] | undefined,
  incoming: MaterializedToolEvidence[]
): MaterializedToolEvidence[] => {
  if (incoming.length === 0) return existing ?? []
  const byEvidenceId = new Map((existing ?? []).map((entry) => [entry.item.evidence_id, entry]))
  incoming.forEach((entry) => {
    const previous = byEvidenceId.get(entry.item.evidence_id)
    byEvidenceId.set(entry.item.evidence_id, {
      ...entry,
      references: [...new Set([...(previous?.references ?? []), ...(entry.references ?? [])])],
    })
  })
  return Array.from(byEvidenceId.values()).sort(
    (left, right) => Number(left.model_ref.slice(1)) - Number(right.model_ref.slice(1))
  )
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
  setMessageTimestamp: (messageId: number, timestamp: string): ChatPageAction => ({
    type: 'set_message_timestamp',
    messageId,
    timestamp,
  }),
  setMessageStreamingState: (
    messageId: number,
    isLoading: boolean,
    streamComplete: boolean
  ): ChatPageAction => ({
    type: 'set_message_streaming_state',
    messageId,
    isLoading,
    streamComplete,
  }),
  setMessageTurnTiming: (
    messageId: number,
    timing: { thinkingStartTime: number | null; durationMs: number | null }
  ): ChatPageAction => ({
    type: 'set_message_turn_timing',
    messageId,
    thinkingStartTime: timing.thinkingStartTime,
    durationMs: timing.durationMs,
  }),
  appendThinkingChunks: (messageId: number, chunks: ThinkingTimelineEvent[]): ChatPageAction => ({
    type: 'append_thinking_chunks',
    messageId,
    chunks,
  }),
  upsertRunTimelineItem: (messageId: number, item: RunTimelineItem): ChatPageAction => ({
    type: 'upsert_run_timeline_items',
    messageId,
    items: [item],
  }),
  upsertRunTimelineItems: (
    messageId: number,
    items: RunTimelineItem[],
    workSequence?: number
  ): ChatPageAction => ({
    type: 'upsert_run_timeline_items',
    messageId,
    items,
    workSequence,
  }),
  setCanonicalAssistantItem: (
    messageId: number,
    itemId: string,
    text: string,
    revealOrigin: AnswerRevealOrigin,
    finalItemSequence?: number
  ): ChatPageAction => ({
    type: 'set_canonical_assistant_item',
    messageId,
    itemId,
    text,
    revealOrigin,
    finalItemSequence,
  }),
  retractCanonicalAssistantItem: (messageId: number, itemId: string): ChatPageAction => ({
    type: 'retract_canonical_assistant_item',
    messageId,
    itemId,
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
  setEvidenceFrontier: (
    messageId: number,
    frontier: NonNullable<ChatMessage['evidenceFrontier']>
  ): ChatPageAction => ({
    type: 'set_evidence_frontier',
    messageId,
    frontier,
  }),
  upsertLiveEvidence: (
    messageId: number,
    evidence: MaterializedToolEvidence[]
  ): ChatPageAction => ({
    type: 'upsert_live_evidence',
    messageId,
    evidence,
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
  setAttributedAnswer: (
    messageId: number,
    itemId: string,
    revealOrigin: AnswerRevealOrigin,
    document: AnswerDocument,
    attribution: AttributionGraphSnapshot,
    memoryCitation?: ChatMessage['memoryCitation']
  ): ChatPageAction => ({
    type: 'set_attributed_answer',
    messageId,
    itemId,
    revealOrigin,
    document,
    attribution,
    memoryCitation,
  }),
  commitAssistantError: (messageId: number, errorMessage: string): ChatPageAction => ({
    type: 'commit_assistant_error',
    messageId,
    errorMessage,
  }),
  markStreamComplete: (
    messageId: number,
    outcome?: 'completed' | 'failed' | 'interrupted',
    analysisOutcomes?: AnalysisOutcomes,
    failureMessage?: string
  ): ChatPageAction => ({
    type: 'mark_stream_complete',
    messageId,
    failureMessage,
    analysisOutcomes,
    outcome,
  }),
  mergeSessionState: (input: {
    feedbackVotes: Record<string, ChatMessage['feedback']>
    proposalGroups: Record<string, ProposalGroupView[]>
    postHocVerifications?: Record<string, PostHocVerificationRecord>
  }): ChatPageAction => ({
    type: 'merge_session_state',
    feedbackVotes: input.feedbackVotes,
    proposalGroups: input.proposalGroups,
    postHocVerifications: input.postHocVerifications ?? {},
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

    case 'set_message_timestamp':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        timestamp: action.timestamp,
      }))

    case 'set_message_streaming_state':
      return updateMessageById(state, action.messageId, (message) => {
        const nextMessage = {
          ...message,
          isLoading: action.isLoading,
          streamComplete: action.streamComplete,
          turnOutcome: action.streamComplete ? message.turnOutcome : undefined,
          ...(action.streamComplete ? { answerRevealOrigin: 'immediate' as const } : {}),
        }
        return action.streamComplete ? clearPendingInteractions(nextMessage) : nextMessage
      })

    case 'set_message_turn_timing':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        ...(action.thinkingStartTime !== null
          ? { thinkingStartTime: action.thinkingStartTime }
          : {}),
        durationMs: action.durationMs,
      }))

    case 'append_thinking_chunks':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        thinkingSteps: appendThinkingSteps(message.thinkingSteps, action.chunks),
      }))

    case 'upsert_run_timeline_items':
      if (action.items.length === 0) return state
      return updateMessageById(state, action.messageId, (message) => {
        const timeline = mergeRunTimelineItems(message.runTimeline, action.items)
        return {
          ...message,
          runTimeline: message.streamComplete ? finishTimelineTools(timeline) : timeline,
          ...(action.workSequence !== undefined && {
            latestWorkItemSequence: Math.max(message.latestWorkItemSequence ?? 0, action.workSequence),
          }),
        }
      })

    case 'set_canonical_assistant_item':
      return updateMessageById(state, action.messageId, (message) => {
        const continuesCurrentAnswer = message.answerItemId === action.itemId
        const keepsCanonicalAnswer =
          continuesCurrentAnswer && Boolean(message.document && message.attribution)
        return {
          ...message,
          role: 'strategist',
          answerItemId: action.itemId,
          answerItemSequence:
            action.finalItemSequence ?? (continuesCurrentAnswer ? message.answerItemSequence : undefined),
          answerRevealOrigin: writeRevealOrigin(
            message,
            action.revealOrigin,
            continuesCurrentAnswer
          ),
          content: keepsCanonicalAnswer ? (message.document?.plain_text ?? '') : action.text,
          document: continuesCurrentAnswer ? message.document : null,
          attribution: continuesCurrentAnswer ? message.attribution : null,
        }
      })

    case 'retract_canonical_assistant_item':
      return updateMessageById(state, action.messageId, (message) => {
        if (message.answerItemId !== action.itemId) return message
        return {
          ...message,
          answerItemId: undefined,
          answerItemSequence: undefined,
          answerRevealOrigin: undefined,
          content: '',
          document: null,
          attribution: null,
        }
      })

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

    case 'set_evidence_frontier':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        evidenceFrontier: action.frontier,
      }))

    case 'upsert_live_evidence':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        liveEvidence: upsertLiveEvidence(message.liveEvidence, action.evidence),
      }))

    case 'set_message_feedback':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        feedback: action.feedback ?? null,
        feedbackPending: action.pending,
      }))

    case 'set_attributed_answer':
      return updateMessageById(state, action.messageId, (message) => {
        return {
          ...message,
          answerItemId: action.itemId,
          answerRevealOrigin: writeRevealOrigin(
            message,
            action.revealOrigin,
            message.answerItemId === action.itemId
          ),
          content: action.document.plain_text,
          document: action.document,
          memoryCitation: action.memoryCitation ?? null,
          attribution: action.attribution,
        }
      })

    case 'commit_assistant_error':
      return updateMessageById(state, action.messageId, (message) => {
        const hasVisibleAnswer =
          message.content.trim().length > 0 || Boolean(message.document && message.attribution)
        const settledTimeline = finishTimelineTools(message.runTimeline)
        return {
          ...message,
          isLoading: false,
          role: 'strategist',
          ...(hasVisibleAnswer
            ? {}
            : {
                content: `Error: ${action.errorMessage}`,
                document: null,
                attribution: null,
                artifacts: [],
                proposalGroups: [],
                usage: null,
                durationMs: null,
              }),
          runTimeline: mergeRunTimelineItems(settledTimeline, [
            {
              kind: 'error',
              itemId: `error:${message.id}`,
              message: action.errorMessage,
              retryable: false,
            },
          ]),
        }
      })

    case 'provider_retry':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        providerRetryCount: action.retrying ? (message.providerRetryCount ?? 0) + 1 : undefined,
      }))

    case 'mark_stream_complete':
      return updateMessageById(state, action.messageId, (message) => {
        const errors = message.runTimeline?.filter((item) => item.kind === 'error' && !item.retryable)
        let timeline = message.runTimeline?.filter((item) => {
          if (item.kind === 'reasoning_summary') return false
          if (item.kind === 'work_activity' || item.kind === 'context_compaction') {
            return item.status !== 'started' || (
              action.outcome === 'interrupted' && item.kind === 'work_activity' && item.activityKey === 'web_search'
            )
          }
          return item.kind !== 'error' || (!action.outcome && !item.retryable)
        })
        if (action.outcome === 'failed') {
          const diagnostic = errors?.at(-1)
          timeline = [...(timeline ?? []), {
            kind: 'error', itemId: `error:${message.id}`,
            message: action.failureMessage || (diagnostic?.kind === 'error' && diagnostic.message) || 'Chat turn failed',
          }]
        }
        return clearPendingInteractions({
          ...message,
          providerRetryCount: undefined,
          streamComplete: true,
          isLoading: false,
          turnOutcome: action.outcome ?? message.turnOutcome,
          answerRevealOrigin: 'immediate',
          runTimeline: finishTimelineTools(timeline, { outcomes: action.analysisOutcomes }),
        })
      })

    case 'merge_session_state': {
      const { feedbackVotes, proposalGroups, postHocVerifications } = action
      let changed = false
      const nextState = state.map((message) => {
        // Mutable answer-state hydration belongs to the strategist row only;
        // the user row shares the interactionId but carries none of it.
        if (message.role === 'user' || !message.interactionId) {
          return message
        }
        const interactionId = message.interactionId
        const hasVote = interactionId in feedbackVotes
        const groups = proposalGroups[interactionId]
        const verification = postHocVerifications[interactionId]
        const matchingVerification =
          verification?.result.interactionId === interactionId &&
          (verification.result.projectionGraphHash ?? verification.result.graphHash) ===
            message.attribution?.graph_hash
            ? verification
            : undefined
        if (!hasVote && (!groups || groups.length === 0) && !matchingVerification) {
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
        if (
          matchingVerification &&
          nextMessage.postHocVerification?.result.verificationId !==
            matchingVerification.result.verificationId
        ) {
          nextMessage = {
            ...nextMessage,
            postHocVerification: matchingVerification,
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
