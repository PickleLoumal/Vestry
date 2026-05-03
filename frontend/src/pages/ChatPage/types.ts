// Type definitions for ChatPage

// Import OpenAPI-generated types
import type { ChatResponse } from '@/shared/api'

// Import streaming types for thinking chain + verification
import type {
  AnalysisPart,
  ArtifactPayload,
  DataReference,
  FactRow,
  FormulaFactIds,
  LogChunk,
  SourceRow,
  ToolPermissionRequestEvent,
  ToolPermissionResolvedEvent,
  UsageSummary,
  VerifiedClaim,
} from '@/shared/api/streaming'
import type { ChatMention } from './mentions/types'

// Re-export for convenience
export type { MarketQuote, MarketDataResponse } from '@/shared/api/generated/model'

export type ReasoningDeltaEvent = {
  type: 'reasoning_delta'
  text: string
  timestamp: number
  elapsed_ms: number
}

export type ThinkingTimelineEvent = LogChunk | ReasoningDeltaEvent

/** Grouped transaction proposals from tool output or session history (snake_case, API-aligned). */
export type ProposalRevisionView = {
  revision_id: string
  supersedes_revision_id?: string | null
  summary: string
  details: Record<string, unknown>
  impact_snapshot: Record<string, unknown>
  payload: Record<string, unknown>
  status: string
  created_at?: string
}

export type ProposalItemView = {
  item_id: string
  display_order: number
  action_type: string
  status: string
  execution_result: Record<string, unknown> | null
  legacy_proposal_id?: string | null
  current_revision: ProposalRevisionView
}

export type ProposalGroupView = {
  group_id: string
  kind: string
  status: string
  title: string
  summary: string
  version: number
  created_at?: string
  approved_at?: string | null
  executed_at?: string | null
  expires_at?: string | null
  items: ProposalItemView[]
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
}

export type ToolPermissionRuntimeEvent = ToolPermissionRequestEvent | ToolPermissionResolvedEvent
export type MessageFeedback = 'up' | 'down'

export interface ChatMessage {
  id: number
  role: 'user' | 'strategist' | 'system'
  content: string
  mentions?: ChatMention[]
  timestamp: string
  interactionId?: string
  ref?: string
  response?: ChatResponse
  isLoading?: boolean
  /** False until the analyze SSE HTTP stream closes; omit/undefined = already complete (history). */
  sseComplete?: boolean
  progress?: number // Progress percentage (0.0 - 1.0) for loading messages
  /** Responses-native thinking timeline (plus legacy log chunks for history compatibility) */
  thinkingSteps?: ThinkingTimelineEvent[]
  /** Timestamp when thinking started (for "Thought for Xs" display) */
  thinkingStartTime?: number
  /** Streaming reasoning summary text from the model's thinking phase */
  reasoningText?: string
  /** Source URLs from Scout web search */
  sourceUrls?: string[]
  /** LaTeX formulas from Quant engine (for transparent calculations) */
  formulas?: Record<string, string>
  /** Flat analysis parts from the simplified SSE/native result chunks */
  parts?: AnalysisPart[] | null
  /** Structured facts backing the narrative */
  facts?: FactRow[]
  /** Renderable artifacts referenced inline by structured answer parts */
  artifacts?: ArtifactPayload[]
  /** Deterministic Guardian verification results for this answer */
  verifiedClaims?: VerifiedClaim[]
  /** Structured external sources emitted by native tools */
  sources?: SourceRow[]
  /** Grouped bookkeeping proposals (batch transaction table) */
  proposalGroups?: ProposalGroupView[]
  /** Permission cards for tool calls gated by runtime policy */
  toolPermissions?: ToolPermissionState[]
  /** Final token accounting for the assistant turn */
  usage?: UsageSummary | null
  /** End-to-end pipeline duration */
  durationMs?: number | null
  /** Formula-to-fact linkage for evidence tracing */
  formulaFactIds?: FormulaFactIds
  /** Currently selected fact in the evidence panel */
  selectedFactId?: string | null
  /** User feedback for RAG success-case learning. */
  feedback?: MessageFeedback | null
  feedbackPending?: boolean
  /** Data source references for citation provenance tracking */
  references?: DataReference[]
}
