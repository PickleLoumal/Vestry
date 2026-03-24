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
  VerificationMap,
} from '@/shared/api/streaming';

// Re-export for convenience
export type { MarketQuote, MarketDataResponse } from '@/shared/api/generated/model';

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
  /** Thinking chain steps using standard LogChunk format */
  thinkingSteps?: LogChunk[];
  /** Timestamp when thinking started (for "Thought for Xs" display) */
  thinkingStartTime?: number;
  /** Markdown response for strategist outputs */
  markdown?: string;
  /** Accumulated streaming markdown (token-by-token, replaced by final ResultChunk) */
  streamingMarkdown?: string;
  /** Source URLs from Scout web search */
  sourceUrls?: string[];
  /** LaTeX formulas from Quant engine (for transparent calculations) */
  formulas?: Record<string, string>;
  /** Flat analysis parts from the simplified SSE/native result chunks */
  parts?: AnalysisPart[] | null;
  /** Structured facts backing the narrative */
  facts?: FactRow[];
  /** Formula-to-fact linkage for evidence tracing */
  formulaFactIds?: FormulaFactIds;
  /** Structured stream version for compatibility routing */
  streamVersion?: string | null;
  /** Transitional markdown fallback used when no structured document is available */
  markdownCompat?: string | null;
  /** Currently selected fact in the evidence panel */
  selectedFactId?: string | null;
  /** Data source references for citation provenance tracking */
  references?: DataReference[];
  /** Offline/manual verification result (not used by primary structured evidence UX) */
  verificationMap?: VerificationMap | null;
  /** Offline/manual verification loading state */
  isVerifying?: boolean;
}

