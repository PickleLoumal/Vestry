// Type definitions for ChatPage

// Import OpenAPI-generated types
import type {
  ChatResponse,
  ResponseType,
  StrategicSimulationMatrix,
  WidgetResponse,
} from '@/shared/api';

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
 * NOTE: This is a frontend-specific type for the chat UI.
 * The backend sends events with type='event' which includes additional fields
 * like duration_ms, elapsed_ms, and progress that aren't in the standard LogChunk.
 * 
 * Consider migrating to use LogChunk/ProgressChunk from @/shared/api/streaming
 * if the backend format aligns with the standard streaming schema.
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
  streamingEvents?: StreamingEvent[]; // Full event log for loading state
  sduiResponse?: WidgetResponse; // SDUI widget layout (from OpenAPI)
  contractResponse?: StrategicSimulationMatrix; // Contract-based response (simulation_matrix)
  responseType?: ResponseType; // ResponseType for routing
}

