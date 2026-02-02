import { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import type { ChatMessage } from './types';
import type { MarketDataResponse } from '@/shared/api';
import { parseStreamingResponse, type LogChunk, type ResultChunk } from '@/shared/api/streaming';
import { getTimeCode } from './utils';
import { GlobalNav } from '@/components/ui/GlobalNav';
import { MarketIntelligenceStrip } from './MarketIntelligenceStrip';
import { TranscriptRow } from './TranscriptRow';
import { WealthSidebar } from './WealthSidebar';
import { ChatInput } from './ChatInput';
import { ChatSessionSidebar } from './ChatSessionSidebar';
import GradualBlur from '@/components/ui/GradualBlur';
import { motion, AnimatePresence } from 'framer-motion';

// =============================================================================
// Constants for Performance Optimization
// =============================================================================

/** Maximum thinking steps to retain (prevents memory issues in long conversations) */
const MAX_THINKING_STEPS = 200;

/** Throttle interval for UI updates during streaming (milliseconds) */
const THROTTLE_INTERVAL_MS = 50;

/** Persist last active session between refreshes */
const SESSION_STORAGE_KEY = 'vestry_active_session';

const getStorageItem = (key: string): string | null => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};

const setStorageItem = (key: string, value: string): void => {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Ignore storage errors (private mode, disabled storage).
  }
};

// =============================================================================
// Utility: Batched Throttle for Streaming Updates
// =============================================================================

/**
 * Creates a throttled function that BATCHES all calls during the interval.
 * Unlike a normal throttle that only keeps the last call, this accumulates
 * all items and flushes them together - critical for streaming data.
 */
function createBatchedThrottle<T>(
  fn: (items: T[]) => void,
  interval: number
): { add: (item: T) => void; flush: () => void } {
  let batch: T[] = [];
  let timeoutId: ReturnType<typeof setTimeout> | null = null;
  let lastExecution = 0;

  const flushBatch = () => {
    if (batch.length > 0) {
      fn(batch);
      batch = [];
      lastExecution = Date.now();
    }
    if (timeoutId) {
      clearTimeout(timeoutId);
      timeoutId = null;
    }
  };

  const add = (item: T) => {
    batch.push(item);
    
    const now = Date.now();
    const timeSinceLastExecution = now - lastExecution;

    if (timeSinceLastExecution >= interval) {
      // Enough time has passed, flush immediately
      flushBatch();
    } else if (!timeoutId) {
      // Schedule a flush
      timeoutId = setTimeout(flushBatch, interval - timeSinceLastExecution);
    }
  };

  return { add, flush: flushBatch };
}

/**
 * VESTRY TERMINAL - SWISS INTELLIGENCE CHAT
 * ------------------------------------
 * Design Philosophy: International Typographic Style (Swiss Style).
 * Refined Layout: Clean grids, purposeful whitespace, and structured hierarchy.
 */

export default function ChatPage() {
  const [input, setInput] = useState('');
  const [isProcessing, setIsProcessing] = useState(false);
  const [activeAgent, setActiveAgent] = useState<string | null>(null);
  
  // Session ID for conversation memory continuity
  const initialSessionId = useMemo(() => getStorageItem(SESSION_STORAGE_KEY), []);
  const [sessionId, setSessionId] = useState<string>(
    () => initialSessionId ?? crypto.randomUUID()
  );
  const hasRestoredSession = useRef(false);
  
  // Real metrics from API response (SSOT: QuantReport.metrics)
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const [quantMetrics, setQuantMetrics] = useState<any | null>(null);
  
  // Real market data from yfinance
  const [marketData, setMarketData] = useState<MarketDataResponse | null>(null);
  const [marketLoading, setMarketLoading] = useState(true);
  
  // Trigger to refresh session sidebar after message sent
  const [sessionRefreshTrigger, setSessionRefreshTrigger] = useState(0);
  
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([
    {
      id: 1,
      role: 'strategist',
      content: "Morning briefing. Your ledger is synced and markets are open. Ready for analysis.",
      timestamp: '08:01:23',
      verified: true,
      ref: 'SYS-001'
    }
  ]);
  
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const isInitialMarketFetch = useRef(true);

  // Fetch initial data on mount - parallelized to eliminate waterfall
  useEffect(() => {
    const fetchInitialData = async () => {
      // Only show loading on initial fetch, not on refresh
      if (isInitialMarketFetch.current) {
        setMarketLoading(true);
      }

      // Start both fetches in parallel
      const metricsPromise = fetch('http://127.0.0.1:8000/quant/deepscan', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer dev-token'
        },
        body: JSON.stringify({})
      });

      const marketPromise = fetch('http://127.0.0.1:8000/market/dashboard', {
        method: 'GET',
        headers: {
          'Authorization': 'Bearer dev-token'
        }
      });

      // Await both in parallel
      const [metricsResult, marketResult] = await Promise.allSettled([
        metricsPromise,
        marketPromise
      ]);

      // Handle metrics response
      if (metricsResult.status === 'fulfilled' && metricsResult.value.ok) {
        try {
          const data = await metricsResult.value.json();
          if (data.metrics) {
            setQuantMetrics(data.metrics);
          }
        } catch {
          console.log('Initial metrics parse failed');
        }
      } else {
        console.log('Initial metrics fetch failed, will populate on first query');
      }

      // Handle market data response
      if (marketResult.status === 'fulfilled') {
        try {
          if (!marketResult.value.ok) {
            throw new Error(`HTTP ${marketResult.value.status}: ${marketResult.value.statusText}`);
          }
          
          const data: MarketDataResponse = await marketResult.value.json();
          
          // Validate data structure
          if (data && Array.isArray(data.fx_rates) && Array.isArray(data.indices) && Array.isArray(data.crypto)) {
            setMarketData(data);
            setMarketLoading(false);
            isInitialMarketFetch.current = false;
          } else {
            console.error('Invalid market data structure:', data);
            if (isInitialMarketFetch.current) {
              setMarketLoading(false);
              isInitialMarketFetch.current = false;
            }
          }
        } catch (error) {
          console.error('Market data parse failed:', error);
          if (isInitialMarketFetch.current) {
            setMarketLoading(false);
            isInitialMarketFetch.current = false;
          }
        }
      } else {
        console.error('Market data fetch failed:', marketResult.reason);
        if (isInitialMarketFetch.current) {
          setMarketLoading(false);
          isInitialMarketFetch.current = false;
        }
      }
    };

    // Fetch market data for interval refresh (only market, not metrics)
    const refreshMarketData = async () => {
      try {
        const response = await fetch('http://127.0.0.1:8000/market/dashboard', {
          method: 'GET',
          headers: {
            'Authorization': 'Bearer dev-token'
          }
        });
        
        if (!response.ok) {
          throw new Error(`HTTP ${response.status}: ${response.statusText}`);
        }
        
        const data: MarketDataResponse = await response.json();
        
        if (data && Array.isArray(data.fx_rates) && Array.isArray(data.indices) && Array.isArray(data.crypto)) {
          setMarketData(data);
        }
      } catch (error) {
        console.error('Market data refresh failed:', error);
      }
    };
    
    fetchInitialData();
    
    // Refresh market data every 60 seconds
    const interval = setInterval(refreshMarketData, 60000);
    return () => clearInterval(interval);
  }, []); // Only run on mount

  // Scroll to user's new message only (not to AI response)
  const scrollToUserMessage = useRef(false);
  
  useEffect(() => {
    if (scrollToUserMessage.current) {
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
      scrollToUserMessage.current = false;
    }
  }, [chatHistory]);

  const loadSessionHistory = useCallback(async (id: string) => {
    try {
      const response = await fetch(`http://127.0.0.1:8000/agents/sessions/${id}/history`, {
        headers: {
          'Authorization': 'Bearer dev-token'
        }
      });
      
      if (response.ok) {
        const history = await response.json();
        
        if (history.length === 0) {
          setChatHistory([{
            id: Date.now(),
            role: 'strategist',
            content: "Session restored. No previous messages found.",
            timestamp: getTimeCode(),
            verified: true,
            ref: 'SYS-RESTORE'
          }]);
          return;
        }
        
        // Convert history to ChatMessage format
        const messages: ChatMessage[] = [];
        let msgId = Date.now();
        for (const item of history) {
          const timestamp = new Date(item.created_at).toLocaleTimeString('en-US', { 
            hour12: false, 
            hour: '2-digit', 
            minute: '2-digit', 
            second: '2-digit' 
          });

          const rawThinkingSteps = Array.isArray(item.thinking_steps) ? item.thinking_steps : [];
          const thinkingSteps = rawThinkingSteps.map((step: LogChunk) => ({
            ...step,
            timestamp: typeof step.timestamp === 'string'
              ? Number(step.timestamp)
              : step.timestamp,
          }));
          const thinkingStartTime = typeof item.thinking_start_ms === 'number'
            ? item.thinking_start_ms
            : (thinkingSteps[0]?.timestamp ?? new Date(item.created_at).getTime());
          const hasThinkingSteps = thinkingSteps.length > 0;
          
          // Add user message
          messages.push({
            id: msgId++,
            role: 'user',
            content: item.query,
            timestamp,
          });
          
          const responseType = item.output_schema;
          if (!responseType) {
            continue;
          }

          if (responseType === 'simulation_matrix') {
            if (!item.contract_response) {
              continue;
            }
            messages.push({
              id: msgId++,
              role: 'strategist',
              content: '',
              timestamp,
              verified: true,
              ref: `HIST-${item.id.slice(0, 4).toUpperCase()}`,
              contractResponse: item.contract_response,
              responseType: responseType,
              thinkingSteps: hasThinkingSteps ? thinkingSteps : undefined,
              thinkingStartTime: hasThinkingSteps ? thinkingStartTime : undefined,
            });
          } else {
            if (!item.widget_response) {
              continue;
            }
            messages.push({
              id: msgId++,
              role: 'strategist',
              content: '',
              timestamp,
              verified: true,
              ref: `HIST-${item.id.slice(0, 4).toUpperCase()}`,
              sduiResponse: item.widget_response,
              responseType: responseType,
              thinkingSteps: hasThinkingSteps ? thinkingSteps : undefined,
              thinkingStartTime: hasThinkingSteps ? thinkingStartTime : undefined,
            });
          }
        }
        
        setChatHistory(messages);
        
        // Scroll to top when loading history
        setTimeout(() => {
          scrollContainerRef.current?.scrollTo({ top: 0, behavior: 'smooth' });
        }, 100);
      } else {
        setChatHistory([{
          id: Date.now(),
          role: 'strategist',
          content: "Failed to load session history.",
          timestamp: getTimeCode(),
        }]);
      }
    } catch (error) {
      console.error('Failed to fetch session history:', error);
      setChatHistory([{
        id: Date.now(),
        role: 'strategist',
        content: "Error loading session history.",
        timestamp: getTimeCode(),
      }]);
    }
  }, []);

  useEffect(() => {
    if (!initialSessionId || hasRestoredSession.current) {
      return;
    }
    hasRestoredSession.current = true;
    void loadSessionHistory(initialSessionId);
  }, [initialSessionId, loadSessionHistory]);

  useEffect(() => {
    setStorageItem(SESSION_STORAGE_KEY, sessionId);
  }, [sessionId]);

  const handleSend = async () => {
    if (!input.trim() || isProcessing) return;
    
    const userMsg: ChatMessage = {
      id: Date.now(),
      role: 'user',
      content: input,
      timestamp: getTimeCode()
    };
    
    setChatHistory(prev => [...prev, userMsg]);
    setInput('');
    setIsProcessing(true);
    setActiveAgent('Orchestrator');
    scrollToUserMessage.current = true; // Scroll to user's message

    // Add loading message
    const thinkingStartTime = Date.now();
    const loadingMsg: ChatMessage = {
      id: Date.now() + 1,
      role: 'strategist',
      content: 'Initiating secure analysis pipeline…',
      timestamp: getTimeCode(),
      isLoading: true,
      thinkingSteps: [],
      thinkingStartTime
    };
    setChatHistory(prev => [...prev, loadingMsg]);

    const updateThinkingSteps = (chunks: LogChunk[]) => {
      setChatHistory(prev => prev.map(m => {
        if (!m.isLoading) return m;
        const steps = [...(m.thinkingSteps ?? []), ...chunks];
        const trimmed = steps.length > MAX_THINKING_STEPS
          ? [steps[0], ...steps.slice(-(MAX_THINKING_STEPS - 1))]
          : steps;
        return {
          ...m,
          thinkingSteps: trimmed,
        };
      }));
    };

    const { add: addThinkingStep, flush: flushThinkingSteps } = createBatchedThrottle(
      updateThinkingSteps,
      THROTTLE_INTERVAL_MS
    );

    let hasResult = false;

    const handleResult = (chunk: ResultChunk) => {
      if (hasResult) return;
      hasResult = true;

      // NOTE: Sidebar (WealthSidebar) is completely independent of chat content.
      // It shows static financial overview from initial /quant/deepscan call only.
      // SDUI response data is for IMPACT box in TranscriptRow, NOT for sidebar.
      if (!chunk.response_type) {
        throw new Error('Missing response_type in result payload');
      }

      const isSimulation = chunk.response_type === 'simulation_matrix';
      if (isSimulation && !chunk.contract_response) {
        throw new Error('Missing contract_response for simulation_matrix');
      }
      if (!isSimulation && !(chunk.data as { layout?: unknown })?.layout) {
        throw new Error('Missing SDUI payload for non-simulation response');
      }

      setChatHistory(prev => {
        // Extract thinking steps from loading message before removing it
        const loadingMsg = prev.find(m => m.isLoading);
        const preservedThinkingSteps = loadingMsg?.thinkingSteps;
        const preservedThinkingStartTime = loadingMsg?.thinkingStartTime;

        const responseMsg: ChatMessage = {
          id: Date.now() + 2,
          role: 'strategist',
          content: '',
          timestamp: getTimeCode(),
          verified: true,
          ref: `REC-${Math.floor(Math.random() * 900) + 100}`,
          sduiResponse: isSimulation ? undefined : (chunk.data as unknown as ChatMessage['sduiResponse']),
          contractResponse: isSimulation
            ? (chunk.contract_response as unknown as ChatMessage['contractResponse'])
            : undefined,
          responseType: chunk.response_type,
          // Preserve thinking chain for display after completion
          thinkingSteps: preservedThinkingSteps,
          thinkingStartTime: preservedThinkingStartTime,
        };

        return [
          ...prev.filter(m => !m.isLoading),
          responseMsg
        ];
      });
    };

    try {
      // Use streaming endpoint for real-time progress (v4.0 architecture)
      const response = await fetch('http://127.0.0.1:8000/agents/analyze/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer dev-token'
        },
        body: JSON.stringify({ query: input, session_id: sessionId })
      });

      await parseStreamingResponse(response, {
        onLog: (chunk) => {
          setActiveAgent(chunk.agent);
          addThinkingStep(chunk);
        },
        onResult: (chunk) => {
          flushThinkingSteps();
          handleResult(chunk);
        },
        onError: (chunk) => {
          throw new Error(chunk.detail || 'Unknown error');
        },
        onValidationError: (error, rawLine) => {
          if (import.meta.env?.DEV) {
            console.warn('[ChatPage] Stream validation failed:', error.format(), '\nRaw:', rawLine);
          }
        },
      });
    } catch (error) {
      console.error("Analysis failed", error);
      const errorMessage = error instanceof Error ? error.message : String(error);
      setChatHistory(prev => [
        ...prev.filter(m => !m.isLoading),
        {
          id: Date.now() + 2,
          role: 'system',
          content: `Error: ${errorMessage}`,
          timestamp: getTimeCode()
        }
      ]);
    } finally {
      flushThinkingSteps();
      setActiveAgent(null);
      setIsProcessing(false);
      // Refresh session list to show updated preview/time
      setSessionRefreshTrigger(prev => prev + 1);
    }
  };

  const handleSessionSelect = async (id: string) => {
    setSessionId(id);
    setStorageItem(SESSION_STORAGE_KEY, id);
    await loadSessionHistory(id);
  };

  const handleNewSession = () => {
    const newId = crypto.randomUUID();
    setSessionId(newId);
    setStorageItem(SESSION_STORAGE_KEY, newId);
    setChatHistory([{
      id: Date.now(),
      role: 'strategist',
      content: "New session started. Ready for analysis.",
      timestamp: getTimeCode(),
      verified: true,
      ref: 'SYS-NEW'
    }]);
  };

  return (
    <div className="h-screen bg-[#FDFDFD] text-zinc-900 font-sans text-[16px] font-normal tracking-[-0.01em] selection:bg-zinc-900 selection:text-white overflow-hidden flex flex-col pt-[48px]">
      
      {/* GlobalNav is position:fixed, so it's outside the flow */}
      <GlobalNav />
      
      {/* FIXED HEADER - below the fixed GlobalNav */}
      {/* <div className="flex-shrink-0 z-30">
        <MarketIntelligenceStrip 
          isProcessing={isProcessing}
          activeAgent={activeAgent}
          marketLoading={marketLoading}
          marketData={marketData}
        />
      </div> */}


      {/* TRIPTYCH LAYOUT - Three independent scrolling columns */}
      <div className="flex flex-1 min-h-0">
        
        {/* LEFT COLUMN: Sessions - Independent scroll */}
        <aside className="w-[240px] flex-shrink-0 border-r border-zinc-100 overflow-y-auto scrollbar-hide bg-zinc-50/50">
          <ChatSessionSidebar 
            currentSessionId={sessionId}
            onSessionSelect={handleSessionSelect}
            onNewSession={handleNewSession}
            refreshTrigger={sessionRefreshTrigger}
          />
        </aside>

        {/* CENTER COLUMN: Chat - Independent scroll + floating input */}
        <main className="flex-1 flex flex-col min-w-0 min-h-0 relative overflow-hidden bg-white">
          
          {/* Top GradualBlur overlay */}
          <GradualBlur 
            position="top" 
            height="4rem"
            exponential={true}
            strength={0}
            divCount={4}
            opacity={0.8}
            zIndex={10}
            className="pointer-events-none"
          />
          
          {/* Scrollable transcript area */}
          <div ref={scrollContainerRef} className="absolute inset-0 overflow-y-auto scrollbar-hide">
            <div className="max-w-6xl mx-auto px-8 md:px-16 pt-12 pb-48 min-h-full flex flex-col">
              
              {/* Spacer - pushes content to bottom when few messages */}
              <div className="flex-1" />
              
              {/* Messages */}
              <div className="space-y-16 md:space-y-24">
                <AnimatePresence initial={false}>
                  {chatHistory.map((msg, index) => (
                    <motion.div
                      key={msg.id}
                      initial={{ opacity: 0, y: 20 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ 
                        duration: 0.5, 
                        ease: [0.23, 1, 0.32, 1],
                        delay: index === chatHistory.length - 1 ? 0 : 0.1
                      }}
                    >
                      <TranscriptRow msg={msg} />
                    </motion.div>
                  ))}
                </AnimatePresence>
              </div>
              
              <div ref={messagesEndRef} />
            </div>
          </div>

          {/* FLOATING INPUT - Absolute positioned with gradient fade */}
          <div className="absolute bottom-0 left-0 right-0 z-20 pointer-events-none px-8 md:px-16 pb-10 pt-32 bg-gradient-to-t from-white via-white/95 to-transparent">
            <div className="max-w-5xl mx-auto w-full">
              <ChatInput 
                input={input}
                setInput={setInput}
                isProcessing={isProcessing}
                handleSend={handleSend}
              />
            </div>
          </div>

        </main>

        {/* RIGHT COLUMN: Wealth Sidebar - Independent scroll */}
        <aside className="w-[380px] hidden xl:flex flex-col flex-shrink-0 border-l border-zinc-100 bg-white min-h-0">
          <div className="flex-1 overflow-y-auto scrollbar-hide">
            <WealthSidebar quantMetrics={quantMetrics} />
          </div>
        </aside>

      </div>
    </div>
  );
}
