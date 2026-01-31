import { useState, useEffect, useRef } from 'react';
import type { ChatMessage, StreamingEvent } from './types';
import type { MarketDataResponse } from '@/shared/api';
import { getTimeCode } from './utils';
import { GlobalNav } from '@/components/ui/GlobalNav';
import { MarketIntelligenceStrip } from './MarketIntelligenceStrip';
import { TranscriptRow } from './TranscriptRow';
import { WealthSidebar } from './WealthSidebar';
import { ChatInput } from './ChatInput';
import { ChatSessionSidebar } from './ChatSessionSidebar';
import GradualBlur from '@/components/ui/GradualBlur';
import { motion, AnimatePresence } from 'framer-motion';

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
  const [sessionId, setSessionId] = useState<string>(() => crypto.randomUUID());
  
  // Real metrics from API response (SSOT: QuantReport.metrics)
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const [quantMetrics, setQuantMetrics] = useState<any | null>(null);
  
  // Real market data from yfinance
  const [marketData, setMarketData] = useState<MarketDataResponse | null>(null);
  const [marketLoading, setMarketLoading] = useState(true);
  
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
    const loadingMsg: ChatMessage = {
      id: Date.now() + 1,
      role: 'strategist',
      content: 'Initiating secure analysis pipeline…',
      timestamp: getTimeCode(),
      isLoading: true
    };
    setChatHistory(prev => [...prev, loadingMsg]);

    // Streaming state
    let pendingResult: any = null;
    let buffer = '';
    const eventLog: StreamingEvent[] = []; // Accumulate all events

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

      if (!response.ok) {
        throw new Error(`API Error: ${response.status} ${response.statusText}`);
      }

      if (!response.body) {
        throw new Error('Response body is null');
      }

      // Stream NDJSON events
      const reader = response.body.getReader();
      const decoder = new TextDecoder();

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || ''; // Keep incomplete line in buffer

        for (const line of lines) {
          if (!line.trim()) continue;

          try {
            const event = JSON.parse(line);

            if (event.type === 'event') {
              // Update UI with real-time event
              setActiveAgent(event.agent);
              
              // Add to accumulated event log
              const streamEvent: StreamingEvent = {
                agent: event.agent,
                message: event.message,
                timestamp: event.timestamp,
                duration_ms: event.duration_ms,
                elapsed_ms: event.elapsed_ms,
                progress: event.progress,
              };
              eventLog.push(streamEvent);
              
              // Update loading message with full event log
              setChatHistory(prev => prev.map(m => 
                m.isLoading ? { 
                  ...m, 
                  content: event.message,
                  progress: event.progress,
                  streamingEvents: [...eventLog], // Copy to trigger re-render
                } : m
              ));
            } else if (event.type === 'result') {
              pendingResult = event;
            } else if (event.type === 'error') {
              throw new Error(event.detail || 'Unknown error');
            }
          } catch (e) {
            console.error('Failed to parse event:', line, e);
          }
        }
      }

      // Show final result
      if (pendingResult) {
        // NOTE: Sidebar (WealthSidebar) is completely independent of chat content.
        // It shows static financial overview from initial /quant/deepscan call only.
        // SDUI response data is for IMPACT box in TranscriptRow, NOT for sidebar.
        if (!pendingResult.response_type) {
          throw new Error('Missing response_type in result payload');
        }

        const isSimulation = pendingResult.response_type === 'simulation_matrix';
        if (isSimulation && !pendingResult.contract_response) {
          throw new Error('Missing contract_response for simulation_matrix');
        }
        if (!isSimulation && !pendingResult.data?.layout) {
          throw new Error('Missing SDUI payload for non-simulation response');
        }
        
        const responseMsg: ChatMessage = {
          id: Date.now() + 2,
          role: 'strategist',
          content: '',
          timestamp: getTimeCode(),
          verified: true,
          ref: `REC-${Math.floor(Math.random() * 900) + 100}`,
          sduiResponse: isSimulation ? undefined : pendingResult.data,
          contractResponse: isSimulation ? pendingResult.contract_response : undefined,
          responseType: pendingResult.response_type,
        };
        
        setChatHistory(prev => [
          ...prev.filter(m => !m.isLoading),
          responseMsg
        ]);
      }
      
      setActiveAgent(null);
      setIsProcessing(false);

    } catch (error) {
      console.error("Analysis failed", error);
      setChatHistory(prev => [
        ...prev.filter(m => !m.isLoading),
        {
          id: Date.now() + 2,
          role: 'system',
          content: `Error: ${error}`,
          timestamp: getTimeCode()
        }
      ]);
      setActiveAgent(null);
      setIsProcessing(false);
    }
  };

  const handleSessionSelect = async (id: string) => {
    setSessionId(id);
    
    // Fetch history for this session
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
  };

  const handleNewSession = () => {
    const newId = crypto.randomUUID();
    setSessionId(newId);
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
      <div className="flex-shrink-0 z-30">
        <MarketIntelligenceStrip 
          isProcessing={isProcessing}
          activeAgent={activeAgent}
          marketLoading={marketLoading}
          marketData={marketData}
        />
      </div>


      {/* TRIPTYCH LAYOUT - Three independent scrolling columns */}
      <div className="flex flex-1 min-h-0">
        
        {/* LEFT COLUMN: Sessions - Independent scroll */}
        <aside className="w-[240px] flex-shrink-0 border-r border-zinc-100 overflow-y-auto scrollbar-hide bg-zinc-50/50">
          <ChatSessionSidebar 
            currentSessionId={sessionId}
            onSessionSelect={handleSessionSelect}
            onNewSession={handleNewSession}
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
