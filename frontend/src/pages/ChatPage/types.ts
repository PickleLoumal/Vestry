// Type definitions for ChatPage

// Import OpenAPI-generated types
import type { ChatResponse } from '@/shared/api';

// Import streaming types for thinking chain + verification
import type {
  AnalysisPart,
  LogChunk,
  DataReference,
  FactRow,
  FormulaFactIds,
  ApprovalRow,
  SourceRow,
  ToolPermissionRequestEvent,
  ToolPermissionResolvedEvent,
  UsageSummary,
  VerifiedClaim,
} from '@/shared/api/streaming';

// Re-export for convenience
export type { MarketQuote, MarketDataResponse } from '@/shared/api/generated/model';

export type ReasoningDeltaEvent = {
  type: 'reasoning_delta';
  text: string;
  timestamp: number;
  elapsed_ms: number;
};

export type ThinkingTimelineEvent =
  | LogChunk
  | ReasoningDeltaEvent;

export type ApprovalRequest = ApprovalRow & {
  status?: 'pending' | 'approved' | 'rejected'
  executionResult?: Record<string, unknown> | null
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

export type ToolPermissionRuntimeEvent =
  | ToolPermissionRequestEvent
  | ToolPermissionResolvedEvent

export interface ChatMessage {
  id: number;
  role: 'user' | 'strategist' | 'system';
  content: string;
  timestamp: string;
  ref?: string;
  response?: ChatResponse;
  isLoading?: boolean;
  /** False until the analyze SSE HTTP stream closes; omit/undefined = already complete (history). */
  sseComplete?: boolean;
  progress?: number; // Progress percentage (0.0 - 1.0) for loading messages
  /** Responses-native thinking timeline (plus legacy log chunks for history compatibility) */
  thinkingSteps?: ThinkingTimelineEvent[];
  /** Timestamp when thinking started (for "Thought for Xs" display) */
  thinkingStartTime?: number;
  /** Streaming reasoning summary text from the model's thinking phase */
  reasoningText?: string;
  /** Source URLs from Scout web search */
  sourceUrls?: string[];
  /** LaTeX formulas from Quant engine (for transparent calculations) */
  formulas?: Record<string, string>;
  /** Flat analysis parts from the simplified SSE/native result chunks */
  parts?: AnalysisPart[] | null;
  /** Structured facts backing the narrative */
  facts?: FactRow[];
  /** Deterministic Guardian verification results for this answer */
  verifiedClaims?: VerifiedClaim[];
  /** Structured external sources emitted by native tools */
  sources?: SourceRow[];
  /** Approval cards for pending ledger mutations */
  approvals?: ApprovalRequest[];
  /** Permission cards for tool calls gated by runtime policy */
  toolPermissions?: ToolPermissionState[];
  /** Final token accounting for the assistant turn */
  usage?: UsageSummary | null;
  /** End-to-end pipeline duration */
  durationMs?: number | null;
  /** Formula-to-fact linkage for evidence tracing */
  formulaFactIds?: FormulaFactIds;
  /** Currently selected fact in the evidence panel */
  selectedFactId?: string | null;
  /** Data source references for citation provenance tracking */
  references?: DataReference[];
}

