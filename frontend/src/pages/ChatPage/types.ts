// Type definitions for ChatPage

// Import OpenAPI-generated types
import type { ChatResponse } from '@/shared/api';

// Import streaming types for thinking chain + verification
import type { LogChunk, DataReference, VerificationMap } from '@/shared/api/streaming';

// Re-export for convenience (used in MarketIntelligenceStrip)
export type { MarketQuote, MarketDataResponse } from '@/shared/api/generated/model';

// Frontend-only types (not in OpenAPI)
export interface SourceItem {
  url: string;
  domain: string;
  favicon: string;
  initial: string;
}

export interface ChatMessage {
  id: number;
  role: 'user' | 'strategist' | 'system';
  content: string;
  timestamp: string;
  ref?: string;
  response?: ChatResponse;
  isLoading?: boolean;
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
  /** Data source references for citation provenance tracking */
  references?: DataReference[];
  /** Verification result from Guardian (null = not verified, undefined = not requested) */
  verificationMap?: VerificationMap | null;
  /** Whether verification is currently in progress */
  isVerifying?: boolean;
}

