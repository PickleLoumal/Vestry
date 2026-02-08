// Type definitions for ChatPage

// Import OpenAPI-generated types
import type { ChatResponse } from '@/shared/api';

// Import streaming types for thinking chain
import type { LogChunk, DataReference } from '@/shared/api/streaming';

// Re-export for convenience (used in MarketIntelligenceStrip)
export type { MarketQuote, MarketDataResponse } from '@/shared/api/generated/model';

// Frontend-only types (not in OpenAPI)
export interface SourceItem {
  url: string;
  domain: string;
  favicon: string;
  initial: string;
}

/**
 * Streaming event for UI display
 * 
 * @deprecated Use LogChunk from @/shared/api/streaming instead.
 * Kept for backward compatibility during migration.
 */
export interface StreamingEvent {
  agent: string;
  message: string;
  timestamp?: string;
  duration_ms?: number;
  elapsed_ms?: number;
  progress?: number;
}

export interface ChatMessage {
  id: number;
  role: 'user' | 'strategist' | 'system';
  content: string;
  timestamp: string;
  verified?: boolean;
  ref?: string;
  response?: ChatResponse;
  isLoading?: boolean;
  progress?: number; // Progress percentage (0.0 - 1.0) for loading messages
  /** @deprecated Use thinkingSteps instead */
  streamingEvents?: StreamingEvent[]; // Full event log for loading state
  /** Thinking chain steps using standard LogChunk format */
  thinkingSteps?: LogChunk[];
  /** Timestamp when thinking started (for "Thought for Xs" display) */
  thinkingStartTime?: number;
  /** Markdown response for strategist outputs */
  markdown?: string;
  /** Accumulated streaming markdown (token-by-token, replaced by final ResultChunk) */
  streamingMarkdown?: string;
  /** Source URLs for citations */
  sourceUrls?: string[];
  /** LaTeX formulas from Quant engine (for transparent calculations) */
  formulas?: Record<string, string>;
  /** Data source references for citation provenance tracking */
  references?: DataReference[];
}

