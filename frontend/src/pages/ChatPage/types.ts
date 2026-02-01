// Type definitions for ChatPage

// Import OpenAPI-generated types
import type {
  ChatResponse,
  ResponseType,
  StrategicSimulationMatrix,
  WidgetResponse,
} from '@/shared/api';

// Import streaming types for thinking chain
import type { LogChunk } from '@/shared/api/streaming';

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
  sduiResponse?: WidgetResponse; // SDUI widget layout (from OpenAPI)
  contractResponse?: StrategicSimulationMatrix; // Contract-based response (simulation_matrix)
  responseType?: ResponseType; // ResponseType for routing
}

