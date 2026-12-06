// Type definitions for ChatPage

// Import OpenAPI-generated types

import type { ChatFileAttachment, ChatImageAttachment } from '@/components/chat/chatTurnQueue'
import type { PostHocVerificationRecord } from '@/shared/api/posthocVerification'
// Import streaming types for thinking chain + verification
import type {
  ArtifactPayload,
  ContextWindowUsageEvent,
  LogChunk,
  NormalizedToolDisplay,
  ToolExecutionGroup,
  ToolPermissionRequestEvent,
  ToolPermissionResolvedEvent,
  ToolResultEvent,
  UsageSummary,
} from '@/shared/api/streaming'
import type {
  AnswerDocument,
  AttributionGraphSnapshot,
  MaterializedToolEvidence,
  MemoryCitation,
} from '@vestry/runtime-contracts'
import type { WebSearchActivityDetails } from '@vestry/runtime-contracts'
import type { ChatMention } from './mentions/types'
import type { ProposalGroupView } from './proposals/types'

// Re-export for convenience
export type { MarketQuote, MarketDataResponse } from '@/shared/api/generated/model'
export type { ProposalGroupView, ProposalItemView, ProposalRevisionView } from './proposals/types'

export type ReasoningDeltaEvent = {
  type: 'reasoning_delta'
  text: string
  timestamp: number
  elapsed_ms: number
}

export type ThinkingTimelineEvent = LogChunk | ReasoningDeltaEvent

/** Canonical, inspectable invocation details shared by live and restored tool rows. */
export type ToolActivityDetails = {
  completedAtMs?: number | null
  startedAtMs?: number | null
  status: 'inProgress' | 'success' | 'error' | 'unknown'
  arguments?: unknown
  summary?: string | null
  output?: unknown
  error?: unknown
  artifacts?: ArtifactPayload[]
  durationMs?: number | null
  outcome?: ToolResultEvent['outcome']
}

/** Ordered, replayable user-visible items produced while a run is in progress. */
export type WorkActivityItem = {
  kind: 'work_activity'
  itemId: string
  activityKey:
    | 'preparing'
    | 'reviewing_context'
    | 'matching_capabilities'
    | 'assembling_context'
    | 'preparing_verification'
    | 'checking_evidence'
    | 'starting_analysis'
    | 'web_search'
  status: 'started' | 'completed' | 'failed'
  durationMs?: number | null
  metadata: Record<string, unknown>
  /** Typed provider-native search details; present only when activityKey is web_search. */
  details?: WebSearchActivityDetails | null
}

export type ContextCompactionItem = {
  kind: 'context_compaction'
  itemId: string
  status: 'started' | 'completed' | 'failed'
  source: 'automatic' | 'manual'
  durationMs?: number | null
}

export type RunTimelineItem =
  | WorkActivityItem
  | ContextCompactionItem
  | {
      /**
       * A follow-up applied to the currently running turn. This is a distinct
       * canonical turn item, not a second top-level transcript message.
       */
      kind: 'steering_user_message'
      itemId: string
      targetTurnId: string
      clientUserMessageId?: string
      content: string
      mentions?: ChatMention[]
      images?: ChatImageAttachment[]
      files?: ChatFileAttachment[]
      timestamp?: string
    }
  | {
      kind: 'work_update'
      itemId: string
      providerTurn: number
      state: 'working'
      labelKey: 'working'
      relatedCallIds: string[]
    }
  | {
      kind: 'commentary'
      itemId: string
      phase: 'commentary'
      startedAtMs?: number | null
      text: string
      /** Canonical item completion; null remains valid after a turn interruption. */
      completedAtMs: number | null
    }
  | {
      kind: 'activity'
      itemId: string
      step: LogChunk
    }
  | {
      /** Historical transcript item, excluded from chat rendering. */
      kind: 'thinking'
      itemId: string
      text: string
      /** Canonical item lifecycle timestamp; activity is derived with the owning turn. */
      completedAtMs: number | null
      /** Request-to-window-completion duration supplied by the server. */
      durationMs?: number | null
      finishReason?: string | null
      reasoningTokens?: number
    }
  | {
      /** Transient group heading signal. Reasoning text is never part of the work timeline. */
      kind: 'reasoning_summary'
      itemId: string
      completedAtMs: number | null
    }
  | {
      kind: 'tool'
      callId: string
      toolName: string
      itemId?: string | null
      outputIndex?: number | null
      providerTurn?: number | null
      step: LogChunk
      /** Canonical display contract when the tool owns a visible surface. */
      display?: NormalizedToolDisplay | null
      executionGroup?: ToolExecutionGroup
      /** Normalized invocation inputs and terminal result for the row disclosure. */
      details?: ToolActivityDetails
      /** Per-invocation output chunks for one execution; polling never creates a second row. */
      executionCalls?: Record<string, ToolActivityDetails>
    }
  | {
      kind: 'ask_question'
      callId: string
      permission: ToolPermissionState
    }
  | {
      kind: 'permission'
      callId: string
      permission: ToolPermissionState
    }
  | {
      kind: 'proposal'
      groupId: string
      proposalGroup: ProposalGroupView
    }
  | {
      kind: 'verification'
      itemId: string
      verifier: string
      status: 'passed' | 'flagged' | 'failed'
      summary: string
      step: LogChunk
    }
  | {
      kind: 'error'
      itemId: string
      message: string
      code?: string | null
      retryable?: boolean
    }

export type ToolPermissionStatus = 'pending' | 'allowed' | 'denied' | 'passthrough'

export type ToolPermissionState = {
  callId: string
  toolName: string
  arguments: Record<string, unknown>
  decision: ToolPermissionResolvedEvent['decision'] | 'ask'
  status: ToolPermissionStatus
  reason?: string | null
  matchedRule?: string | null
  itemId?: string | null
  outputIndex?: number | null
  providerTurn?: number | null
}

export type ToolPermissionRuntimeEvent = ToolPermissionRequestEvent | ToolPermissionResolvedEvent
export type MessageFeedback = 'up' | 'down'
export type AnswerRevealOrigin = 'live' | 'immediate'

/** Latest active provider context for the selected session. */
export interface ContextWindowUsage {
  activeContextTokens: number
  modelContextWindow: number
  providerModel: string
  source: ContextWindowUsageEvent['source']
}

export interface ChatMessage {
  providerRetryCount?: number
  id: number
  role: 'user' | 'strategist' | 'system'
  content: string
  /** Stable Codex client identity used to reconcile optimistic user items. */
  clientUserMessageId?: string
  mentions?: ChatMention[]
  images?: ChatImageAttachment[]
  files?: ChatFileAttachment[]
  /** Full ISO instant; presentation applies the actor's timezone and relative date. */
  timestamp: string
  interactionId?: string
  ref?: string
  isLoading?: boolean
  /** False while the canonical Turn stream is open; omitted means persisted history. */
  streamComplete?: boolean
  /** Stable identity of the one assistant item rendered in the answer surface. */
  answerItemId?: string
  /** Position of an explicitly final assistant item in this turn's protocol. */
  answerItemSequence?: number
  /** Position where the most recent visible work item first appeared. */
  latestWorkItemSequence?: number
  turnOutcome?: 'completed' | 'interrupted' | 'failed'
  memoryCitation?: MemoryCitation | null
  /**
   * How the next mount of this answer should reveal. `live` typewriters on
   * first presentation of an unsettled identity. Settlement, replay, and
   * persisted history write `immediate` so a later mount paints in place.
   * Same-instance reconcile keeps an in-flight cursor when origin flips.
   */
  answerRevealOrigin?: AnswerRevealOrigin
  progress?: number // Progress percentage (0.0 - 1.0) for loading messages
  /** Ordered runtime thinking timeline. */
  thinkingSteps?: ThinkingTimelineEvent[]
  /** Timestamp when work started (for the "Worked for Xs" display). */
  thinkingStartTime?: number
  /** Commentary and tool activity in the exact order first observed on the runtime stream. */
  runTimeline?: RunTimelineItem[]
  /** Canonical final-answer document. This is the sole answer rendering contract. */
  document?: AnswerDocument | null
  /** Claim-to-evidence graph bound to {@link document}. */
  attribution?: AttributionGraphSnapshot | null
  /** Run-local references available before the verified answer graph commits. */
  liveEvidence?: MaterializedToolEvidence[]
  evidenceFrontier?: { runId: string; version: number }
  /** Persisted verification hydrated with session history; null means none exists. */
  postHocVerification?: PostHocVerificationRecord | null
  /** Renderable artifacts referenced inline by the answer document. */
  artifacts?: ArtifactPayload[]
  /** Grouped bookkeeping proposals (batch transaction table) */
  proposalGroups?: ProposalGroupView[]
  /** Permission cards for tool calls gated by runtime policy */
  toolPermissions?: ToolPermissionState[]
  /** Final token accounting for the assistant turn */
  usage?: UsageSummary | null
  /** Synthesis model id used for run-level cost estimates */
  providerModel?: string | null
  /** End-to-end pipeline duration */
  durationMs?: number | null
  /** User feedback for RAG success-case learning. */
  feedback?: MessageFeedback | null
  feedbackPending?: boolean
}
