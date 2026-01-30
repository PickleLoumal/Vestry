import { useState, useEffect, useRef } from 'react';
import type { ChatMessage, StreamingEvent } from './types';
import type { MarketDataResponse } from '@/shared/api/generated/model';
import { getTimeCode } from './utils';
import { GlobalNav } from '@/components/ui/GlobalNav';
import { FloatingStatusPill } from './FloatingStatusPill';
import { TranscriptRow } from './TranscriptRow';
import { WealthSidebar } from './WealthSidebar';
import { ChatInput } from './ChatInput';
import { ChatSessionSidebar } from './ChatSessionSidebar';
import GradualBlur from '@/components/ui/GradualBlur';

/**
 * VESTRY TERMINAL - SWISS INTELLIGENCE CHAT
 * ------------------------------------
 * Design Philosophy: International Typographic Style (Swiss Style).
 * Functionality: Full streaming API integration with multi-agent orchestration.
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
      content: 'Initiating secure analysis pipeline...',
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
              pendingResult = event.data;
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
        
        const responseMsg: ChatMessage = {
          id: Date.now() + 2,
          role: 'strategist',
          content: '',
          timestamp: getTimeCode(),
          verified: true,
          ref: `REC-${Math.floor(Math.random() * 900) + 100}`,
          sduiResponse: pendingResult,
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

  const handleSessionSelect = (id: string) => {
    setSessionId(id);
    setChatHistory([]); // Clear history or fetch history for that session (not implemented yet)
    // In a real app, we would fetch history here using GET /agents/history/{id}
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
    <div className="min-h-screen bg-white text-zinc-900 font-sans selection:bg-zinc-900 selection:text-white overflow-hidden">
      
      {/* FLOATING STATUS PILL - Fixed at top center */}
      <FloatingStatusPill 
        isProcessing={isProcessing}
        activeAgent={activeAgent}
        marketLoading={marketLoading}
        marketData={marketData}
      />
      
      <GlobalNav />

      {/* MAIN LAYOUT */}
      <div className="flex pt-[48px] h-screen">
        
        {/* LEFT SIDEBAR: SESSIONS */}
        <ChatSessionSidebar 
          currentSessionId={sessionId}
          onSessionSelect={handleSessionSelect}
          onNewSession={handleNewSession}
        />

        {/* MAIN CONTENT AREA */}
        <main className="flex-1 relative flex flex-col min-w-0">
          
          {/* TOP GRADUAL BLUR */}
          <GradualBlur 
            position="top" 
            height="3rem"
            exponential={true}
            strength={0}
            divCount={4}
            opacity={0.6}
            zIndex={10}
            className="pointer-events-none"
          />
          
          {/* TRANSCRIPT */}
          <div className="flex-1 overflow-y-auto relative scrollbar-hide pr-[340px]">
            <div className="max-w-5xl mx-auto px-12 py-16 min-h-full flex flex-col justify-end">
              
              {/* Messages */}
              <div className="space-y-16">
                {chatHistory.map((msg) => (
                  <TranscriptRow 
                    key={msg.id} 
                    msg={msg}
                  />
                ))}
              </div>
              
              <div ref={messagesEndRef} />
              
              {/* Spacer for Input */}
              <div className="h-40"></div>
            </div>
          </div>

          {/* INPUT */}
          <div className="absolute bottom-8 left-0 right-[340px] z-30 pointer-events-none px-12">
             <ChatInput 
              input={input}
              setInput={setInput}
              isProcessing={isProcessing}
              handleSend={handleSend}
            />
          </div>

        </main>

        {/* RIGHT SIDEBAR: WEALTH INTELLIGENCE */}
        {/* We wrap it to position it correctly within the flex layout if needed, 
            but WealthSidebar is fixed. We need to adjust its top position. */}
        <div className="w-[340px] hidden xl:block relative">
           {/* This div reserves space in the flex layout */}
           <WealthSidebar quantMetrics={quantMetrics} />
        </div>

      </div>
    </div>
  );
}
