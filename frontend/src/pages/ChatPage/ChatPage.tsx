import { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import type { ChatMessage } from './types';
import { parseStreamingResponse, VerificationMapSchema, type LogChunk, type ResultChunk, type TextStreamChunk } from '@/shared/api/streaming';
import { getTimeCode } from './utils';
import { TranscriptRow } from './TranscriptRow';
import { WealthSidebar } from './WealthSidebar';
import { ChatInput } from './ChatInput';
import { ChatSessionSidebar } from './ChatSessionSidebar';
import GradualBlur from '@/components/ui/GradualBlur';
import { Select } from '@/components/ui/Select';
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
  
  // LLM Provider selection (persisted in localStorage)
  const [provider, setProvider] = useState<'xai' | 'gemini'>(() => {
    const stored = getStorageItem('vestry_llm_provider');
    return (stored === 'gemini' ? 'gemini' : 'xai') as 'xai' | 'gemini';
  });
  
  // Session ID for conversation memory continuity
  const initialSessionId = useMemo(() => getStorageItem(SESSION_STORAGE_KEY), []);
  const [sessionId, setSessionId] = useState<string>(
    () => initialSessionId ?? crypto.randomUUID()
  );
  const hasRestoredSession = useRef(false);
  
  // Persist provider selection + notify backend
  useEffect(() => {
    setStorageItem('vestry_llm_provider', provider);
    // Ping backend so it logs the switch immediately
    fetch('http://127.0.0.1:8000/agents/provider', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer dev-token',
      },
      body: JSON.stringify({ provider }),
    }).then(res => res.json())
      .then(data => console.log(`[provider] switched → ${data.provider} (${data.model})`))
      .catch(() => { /* backend offline, ignore */ });
  }, [provider]);
  
  // Real metrics from API response (SSOT: QuantReport.metrics)
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const [quantMetrics, setQuantMetrics] = useState<any | null>(null);
  
  // Trigger to refresh session sidebar after message sent
  const [sessionRefreshTrigger, setSessionRefreshTrigger] = useState(0);
  
  // Start with empty history - shows centered greeting for new sessions
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([]);
  
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);

  // Fetch quant metrics on mount
  useEffect(() => {
    const fetchQuantMetrics = async () => {
      try {
        const response = await fetch('http://127.0.0.1:8000/quant/deepscan', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer dev-token'
          },
          body: JSON.stringify({})
        });

        if (response.ok) {
          const data = await response.json();
          if (data.metrics) {
            setQuantMetrics(data.metrics);
          }
        } else {
          console.log('Initial metrics fetch failed, will populate on first query');
        }
      } catch {
        console.log('Initial metrics parse failed');
      }
    };

    fetchQuantMetrics();
  }, []);

  // Auto-scroll: on send + during streaming if user is near bottom
  // Uses instant scroll during streaming to avoid smooth-animation race condition
  // (smooth scroll can't keep up with growing content → isNearBottom goes false)
  const scrollToUserMessage = useRef(false);
  const isNearBottom = useRef(true);
  const lastProgrammaticScroll = useRef(0);

  const handleScroll = useCallback(() => {
    // Ignore scroll events caused by our own programmatic scrolling
    if (Date.now() - lastProgrammaticScroll.current < 150) return;
    const container = scrollContainerRef.current;
    if (!container) return;
    const threshold = 150; // px from bottom
    isNearBottom.current =
      container.scrollHeight - container.scrollTop - container.clientHeight < threshold;
  }, []);
  
  useEffect(() => {
    const shouldScroll = scrollToUserMessage.current || (isProcessing && isNearBottom.current);
    if (shouldScroll) {
      if (scrollToUserMessage.current) {
        // User just sent message — smooth scroll to bottom
        messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
        scrollToUserMessage.current = false;
      } else {
        // Streaming update — instant scroll (no animation conflict)
        const container = scrollContainerRef.current;
        if (container) {
          container.scrollTop = container.scrollHeight;
          lastProgrammaticScroll.current = Date.now();
          isNearBottom.current = true; // We know we're at bottom
        }
      }
    }
  }, [chatHistory, isProcessing]);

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
          // Empty history - show centered greeting
          setChatHistory([]);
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
          
          const markdown = typeof item.markdown === 'string' && item.markdown.trim().length > 0
            ? item.markdown
            : (item.response_summary ?? 'Analysis complete.');
          const sourceUrls = Array.isArray(item.source_urls) ? item.source_urls : [];
          const references = Array.isArray(item.references) ? item.references : [];

          messages.push({
            id: msgId++,
            role: 'strategist',
            content: markdown,
            markdown,
            sourceUrls,
            references,
            timestamp,
            ref: `HIST-${item.id.slice(0, 4).toUpperCase()}`,
            thinkingSteps: hasThinkingSteps ? thinkingSteps : undefined,
            thinkingStartTime: hasThinkingSteps ? thinkingStartTime : undefined,
          });
        }
        
        setChatHistory(messages);
        
        // Scroll to top when loading history
        setTimeout(() => {
          scrollContainerRef.current?.scrollTo({ top: 0, behavior: 'smooth' });
        }, 100);
      } else {
        // API error - show empty greeting instead of error message
        setChatHistory([]);
      }
    } catch (error) {
      console.error('Failed to fetch session history:', error);
      // Network error - show empty greeting instead of error message
      setChatHistory([]);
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

    // ── Throttled token streaming (ChatGPT/Claude pattern) ──
    // Accumulate tokens in a local buffer, flush to React state at ~20fps.
    // This prevents 100s of setChatHistory calls per second.
    let streamBuffer = '';
    let streamFlushTimer: ReturnType<typeof setTimeout> | null = null;

    const flushStreamBuffer = () => {
      if (streamFlushTimer) {
        clearTimeout(streamFlushTimer);
        streamFlushTimer = null;
      }
      if (!streamBuffer) return;
      const current = streamBuffer;
      setChatHistory(prev => prev.map(m => {
        if (!m.isLoading) return m;
        return {
          ...m,
          streamingMarkdown: current,
          content: current,
        };
      }));
    };

    const handleTextStream = (chunk: TextStreamChunk) => {
      streamBuffer += chunk.content;
      // Throttle: flush at most every 50ms (20fps) for smooth rendering
      if (!streamFlushTimer) {
        streamFlushTimer = setTimeout(flushStreamBuffer, 50);
      }
    };

    // ── In-place result transition (no DOM replacement) ──
    // Same message element transitions: loading → complete.
    // ThinkingBlock goes from isComplete=false to true, streaming
    // markdown is replaced by authoritative final version with citations.
    const handleResult = (chunk: ResultChunk) => {
      if (hasResult) return;
      hasResult = true;

      // Flush any remaining buffered tokens before final transition
      if (streamFlushTimer) {
        clearTimeout(streamFlushTimer);
        streamFlushTimer = null;
      }

      const markdown = typeof chunk.markdown === 'string' ? chunk.markdown : '';

      // In-place update: same message ID, same DOM position, no flash
      setChatHistory(prev => prev.map(m => {
        if (!m.isLoading) return m;
        return {
          ...m,
          isLoading: false,
          content: markdown,
          markdown,
          streamingMarkdown: undefined, // Clear streaming buffer
          sourceUrls: chunk.source_urls ?? [],
          formulas: chunk.formulas ?? {},
          references: chunk.references ?? [],
          timestamp: getTimeCode(),
          ref: `REC-${Math.floor(Math.random() * 900) + 100}`,
          // thinkingSteps & thinkingStartTime preserved from loading state
        };
      }));
    };

    try {
      // Use streaming endpoint for real-time progress (v4.0 architecture)
      const response = await fetch('http://127.0.0.1:8000/agents/analyze/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer dev-token'
        },
        body: JSON.stringify({ query: input, session_id: sessionId, provider })
      });

      await parseStreamingResponse(response, {
        onLog: (chunk) => {
          setActiveAgent(chunk.agent);
          addThinkingStep(chunk);
        },
        onTextStream: (chunk) => {
          handleTextStream(chunk);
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
      // Clean up stream timer on error
      if (streamFlushTimer) {
        clearTimeout(streamFlushTimer);
        streamFlushTimer = null;
      }
      // In-place transition to error state (same message, no flash)
      setChatHistory(prev => prev.map(m => {
        if (!m.isLoading) return m;
        return {
          ...m,
          isLoading: false,
          role: 'system' as const,
          content: `Error: ${errorMessage}`,
          streamingMarkdown: undefined,
        };
      }));
    } finally {
      flushThinkingSteps();
      // Final cleanup of stream timer (safety net)
      if (streamFlushTimer) {
        clearTimeout(streamFlushTimer);
      }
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
    // Empty chat history for new session - shows centered greeting
    setChatHistory([]);
  };

  // ── Guardian Verification (Phase 2) ──
  const handleVerify = useCallback(async (msg: ChatMessage) => {
    // Set loading state on the message
    setChatHistory(prev => prev.map(m =>
      m.id === msg.id ? { ...m, isVerifying: true } : m
    ));

    try {
      const response = await fetch('http://127.0.0.1:8000/agents/verify', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer dev-token',
        },
        body: JSON.stringify({
          session_id: sessionId,
          markdown: msg.markdown ?? msg.content,
        }),
      });

      if (!response.ok) {
        throw new Error(`Verification failed: ${response.status}`);
      }

      const raw = await response.json();
      const parsed = VerificationMapSchema.safeParse(raw);
      const map = parsed.success ? parsed.data : raw;

      setChatHistory(prev => prev.map(m =>
        m.id === msg.id ? { ...m, verificationMap: map, isVerifying: false } : m
      ));
    } catch (error) {
      console.error('Verification failed:', error);
      setChatHistory(prev => prev.map(m =>
        m.id === msg.id ? { ...m, isVerifying: false } : m
      ));
    }
  }, [sessionId]);

  // Detect if this is a fresh/empty session (no real conversation yet)
  const isEmptySession = chatHistory.length === 0 || 
    (chatHistory.length === 1 && chatHistory[0].role === 'strategist' && chatHistory[0].ref?.startsWith('SYS-'));

  return (
    <div className="h-screen bg-white text-zinc-900 font-sans text-[16px] font-normal tracking-[-0.01em] selection:bg-zinc-900 selection:text-white overflow-hidden flex flex-col pt-[54px]">
      {/* TRIPTYCH LAYOUT - Three independent scrolling columns */}
      <div className="flex flex-1 min-h-0">
        
        {/* LEFT COLUMN: Sessions - Independent scroll */}
        <aside className="w-[380px] flex-shrink-0 border-r border-zinc-100 overflow-y-auto scrollbar-hide bg-zinc-50/50">
          <ChatSessionSidebar 
            currentSessionId={sessionId}
            onSessionSelect={handleSessionSelect}
            onNewSession={handleNewSession}
            refreshTrigger={sessionRefreshTrigger}
          />
        </aside>

        {/* CENTER COLUMN: Chat - Independent scroll + floating input */}
        <main className="flex-1 flex flex-col min-w-0 min-h-0 relative overflow-hidden bg-white">
          
          {isEmptySession ? (
            /* EMPTY SESSION: Centered greeting + input (input-centered, not title-centered) */
            <div className="flex-1 flex flex-col items-center justify-center px-8 md:px-16 pb-24">
              <div className="w-full max-w-3xl flex flex-col items-center">
                {/* Greeting */}
                <motion.div
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.6, ease: [0.23, 1, 0.32, 1] }}
                  className="mb-10 text-center"
                >
                  <h1 className="text-[32px] md:text-[40px] font-normal text-zinc-900 tracking-tight leading-[1.1] mb-3">
                    What would you like to know?
                  </h1>
                  <p className="text-[15px] text-zinc-400 font-normal">
                    Ask about your finances, market trends, or spending decisions
                  </p>
                </motion.div>
                
                {/* Provider Selector */}
                <motion.div
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.6, ease: [0.23, 1, 0.32, 1], delay: 0.1 }}
                  className="mb-6 w-full max-w-xs"
                >
                  <Select
                    id="llm-provider"
                    label="AI Provider"
                    value={provider}
                    onChange={(value) => setProvider(value as 'xai' | 'gemini')}
                    options={[
                      { id: 'xai', name: 'xAI / Grok' },
                      { id: 'gemini', name: 'Google Gemini' },
                    ]}
                  />
                </motion.div>
                
                {/* Centered Input */}
                <motion.div 
                  layoutId="chat-input-container"
                  layout="position"
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ 
                    layout: {
                      type: "spring", 
                      stiffness: 120, 
                      damping: 20,
                      mass: 1
                    }
                  }}
                  className="w-full max-w-3xl"
                >
                  <ChatInput 
                    input={input}
                    setInput={setInput}
                    isProcessing={isProcessing}
                    handleSend={handleSend}
                  />
                </motion.div>
              </div>
            </div>
          ) : (
            /* ACTIVE SESSION: Normal chat layout */
            <>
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
              
              {/* Provider Selector - Fixed at top */}
              <div className="absolute top-4 right-8 z-20 w-48">
                <Select
                  id="llm-provider-top"
                  label="AI Provider"
                  value={provider}
                  onChange={(value) => setProvider(value as 'xai' | 'gemini')}
                  options={[
                    { id: 'xai', name: 'xAI / Grok' },
                    { id: 'gemini', name: 'Google Gemini' },
                  ]}
                />
              </div>
              
              {/* Scrollable transcript area */}
              <div ref={scrollContainerRef} onScroll={handleScroll} className="absolute inset-0 overflow-y-auto scrollbar-hide">
                <div className="max-w-6xl mx-auto px-8 md:px-16 pt-12 pb-48">
                  {/* Messages - top to bottom */}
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
                          <TranscriptRow msg={msg} onVerify={handleVerify} />
                        </motion.div>
                      ))}
                    </AnimatePresence>
                  </div>
                  
                  <div ref={messagesEndRef} />
                </div>
              </div>

              {/* FLOATING INPUT - Absolute positioned with gradient fade */}
              <div className="absolute bottom-0 left-0 right-0 z-20 pointer-events-none px-8 md:px-16 pb-10 pt-32 bg-gradient-to-t from-white via-white/95 to-transparent flex justify-center">
                <motion.div 
                  layoutId="chat-input-container"
                  layout="position"
                  className="w-full max-w-3xl"
                  transition={{ 
                    layout: {
                      type: "spring", 
                      stiffness: 120, 
                      damping: 20,
                      mass: 1
                    }
                  }}
                >
                  <ChatInput 
                    input={input}
                    setInput={setInput}
                    isProcessing={isProcessing}
                    handleSend={handleSend}
                  />
                </motion.div>
              </div>
            </>
          )}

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
