import {
  type AnswerDocument,
  type AttributionGraphSnapshot,
  parseAttributedAnswer,
} from '@/shared/api/attribution'
import type { PostHocVerificationRecord } from '@/shared/api/posthocVerification'
import type { ArtifactPayload, UsageSummary } from '@/shared/api/streaming'
import {
  appendThinkingSteps,
  mergeRunTimelineItems,
  settleRunningRunTimelineTools,
  upsertProposalGroups,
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

export type AnswerPreviewOperation =
  | { kind: 'append'; text: string }
  | { kind: 'retract'; chars: number }
  | { kind: 'reset' }

const applyAnswerPreviewOperations = (
  initial: string,
  operations: AnswerPreviewOperation[]
): string | undefined => {
  let preview = initial
  for (const operation of operations) {
    switch (operation.kind) {
      case 'append':
        preview += operation.text
        break
      case 'retract':
        preview = preview.slice(0, -Math.max(0, operation.chars))
        break
      case 'reset':
        preview = ''
        break
    }
  }
  return preview || undefined
}

export interface CommitAssistantDonePayload {
  messageId: number
  interactionId: string
  document: AnswerDocument
  attribution: AttributionGraphSnapshot
  artifacts: ArtifactPayload[]
  proposalGroups: ProposalGroupView[]
  usage: UsageSummary | null
  durationMs: number | null
  providerModel?: string | null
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
  | { type: 'append_thinking_chunks'; messageId: number; chunks: ThinkingTimelineEvent[] }
  | { type: 'upsert_run_timeline_items'; messageId: number; items: RunTimelineItem[] }
  | { type: 'append_reasoning_text'; messageId: number; text: string }
  | { type: 'append_answer_preview'; messageId: number; delta: string }
  | { type: 'retract_answer_preview'; messageId: number; chars: number }
  | { type: 'reset_answer_preview'; messageId: number }
  | {
      type: 'apply_answer_preview_operations'
      messageId: number
      operations: AnswerPreviewOperation[]
    }
  | { type: 'upsert_artifact'; messageId: number; artifact: ArtifactPayload }
  | { type: 'upsert_proposal_group'; messageId: number; group: ProposalGroupView }
  | { type: 'upsert_tool_permission'; messageId: number; permission: ToolPermissionState }
  | {
      type: 'set_message_feedback'
      messageId: number
      feedback: ChatMessage['feedback']
      pending: boolean
    }
  | {
      type: 'set_attributed_answer'
      messageId: number
      document: AnswerDocument
      attribution: AttributionGraphSnapshot
    }
  | { type: 'commit_assistant_done'; payload: CommitAssistantDonePayload }
  | { type: 'commit_assistant_error'; messageId: number; errorMessage: string }
  | { type: 'settle_run_timeline_tools'; messageId: number; summary: string }
  | { type: 'mark_sse_complete'; messageId: number }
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

const appendMessage = (state: ChatHistoryState, message: ChatMessage): ChatHistoryState => [
  ...state,
  message,
]

const updateMessageById = (
  state: ChatHistoryState,
  messageId: number,
  updater: (message: ChatMessage) => ChatMessage
): ChatHistoryState => {
  const index = state.findIndex((message) => message.id === messageId)
  if (index < 0) return state
  const nextMessage = updater(state[index])
  if (nextMessage === state[index]) return state
  const nextState = state.slice()
  nextState[index] = nextMessage
  return nextState
}

const removeLoadingMessage = (state: ChatHistoryState, messageId: number): ChatHistoryState =>
  state.filter((message) => message.id !== messageId || !message.isLoading)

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
  const answer = parseAttributedAnswer({
    document: payload.document,
    attribution: payload.attribution,
  })
  const persistedReasoningText = message.reasoningText?.trim().length
    ? message.reasoningText
    : undefined

  return {
    ...message,
    isLoading: false,
    content: answer.document.plain_text,
    document: answer.document,
    answerPreview: undefined,
    attribution: answer.attribution,
    artifacts: mergeArtifacts(message.artifacts, payload.artifacts),
    proposalGroups: (payload.proposalGroups ?? []).reduce(
      (groups, group) => upsertProposalGroups(groups, group),
      message.proposalGroups ?? []
    ),
    usage: payload.usage ?? null,
    durationMs: payload.durationMs ?? null,
    providerModel: payload.providerModel ?? null,
    reasoningText: persistedReasoningText,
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
  upsertRunTimelineItems: (messageId: number, items: RunTimelineItem[]): ChatPageAction => ({
    type: 'upsert_run_timeline_items',
    messageId,
    items,
  }),
  appendReasoningText: (messageId: number, text: string): ChatPageAction => ({
    type: 'append_reasoning_text',
    messageId,
    text,
  }),
  appendAnswerPreview: (messageId: number, delta: string): ChatPageAction => ({
    type: 'append_answer_preview',
    messageId,
    delta,
  }),
  retractAnswerPreview: (messageId: number, chars: number): ChatPageAction => ({
    type: 'retract_answer_preview',
    messageId,
    chars,
  }),
  resetAnswerPreview: (messageId: number): ChatPageAction => ({
    type: 'reset_answer_preview',
    messageId,
  }),
  applyAnswerPreviewOperations: (
    messageId: number,
    operations: AnswerPreviewOperation[]
  ): ChatPageAction => ({
    type: 'apply_answer_preview_operations',
    messageId,
    operations,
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
  setAttributedAnswer: (
    messageId: number,
    document: AnswerDocument,
    attribution: AttributionGraphSnapshot
  ): ChatPageAction => ({
    type: 'set_attributed_answer',
    messageId,
    document,
    attribution,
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

    case 'set_message_streaming_state':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        isLoading: action.isLoading,
        sseComplete: action.sseComplete,
      }))

    case 'append_thinking_chunks':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        thinkingSteps: appendThinkingSteps(message.thinkingSteps, action.chunks),
      }))

    case 'upsert_run_timeline_items':
      if (action.items.length === 0) return state
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        runTimeline: mergeRunTimelineItems(message.runTimeline, action.items),
      }))

    case 'append_reasoning_text':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        reasoningText: (message.reasoningText ?? '') + action.text,
      }))

    case 'append_answer_preview':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        answerPreview: `${message.answerPreview ?? ''}${action.delta}`,
      }))

    case 'retract_answer_preview':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        answerPreview: (message.answerPreview ?? '').slice(0, -Math.max(0, action.chars)),
      }))

    case 'reset_answer_preview':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        answerPreview: undefined,
      }))

    case 'apply_answer_preview_operations':
      return updateMessageById(state, action.messageId, (message) => ({
        ...message,
        answerPreview: applyAnswerPreviewOperations(message.answerPreview ?? '', action.operations),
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

    case 'set_attributed_answer':
      return updateMessageById(state, action.messageId, (message) => {
        const answer = parseAttributedAnswer({
          document: action.document,
          attribution: action.attribution,
        })
        return {
          ...message,
          content: answer.document.plain_text,
          document: answer.document,
          attribution: answer.attribution,
          answerPreview: undefined,
        }
      })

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
        document: null,
        attribution: null,
        answerPreview: undefined,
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
          verification.result.graphHash === message.attribution?.graph_hash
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
