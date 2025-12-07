import React, { useState, useEffect, useRef } from 'react';
import { Icon, Icons } from '../components/common';
import { formatTextWithHighlights } from '../components/landing/AgentChatDemo';

// ------------------------------------------------------------------
// API INTERFACE
// ------------------------------------------------------------------

interface ExecutionLogEntry {
  agent: string;
  action: string;
  timestamp: number;
}

interface ChatResponse {
  query: string;
  plan?: any;
  result?: {
    status: string;
    advice: string;
  assessment: {
    cash_flow_status: string;
    runway_status: string;
    recommendation: string;
  };
  tactical_options: string[];
  };
  scout_data?: {
    summary: string;
    signals: any[];
    market_data: any;
  };
  quant_data?: {
    simulation?: {
        liquid_assets_pre: number;
        liquid_assets_post: number;
        runway_pre_months: number;
        runway_post_months: number;
        expense_buffered_hkd: number;
    };
    metrics?: {
        avg_monthly_income: number;
        avg_monthly_expense: number;
        avg_monthly_net_flow: number;
    };
  };
  // Legacy fields support (optional)
  proposed_expense?: any;
  current_position?: any;
  post_trip_projection?: any;
  assessment?: any;
  tactical_options?: any;
  scout_intel?: any;
  
  execution_logs?: ExecutionLogEntry[];
}

const AGENTS = [
  { id: 'Scout', label: 'Scout', color: 'bg-blue-500', shadow: 'shadow-blue-500/50', desc: 'Data Ingestion' },
  { id: 'Quant', label: 'Quant', color: 'bg-purple-500', shadow: 'shadow-purple-500/50', desc: 'Computation' },
  { id: 'Guardian', label: 'Guardian', color: 'bg-red-500', shadow: 'shadow-red-500/50', desc: 'Risk Control' },
  { id: 'Strategist', label: 'Strategist', color: 'bg-amber-500', shadow: 'shadow-amber-500/50', desc: 'Synthesis' },
];

// ------------------------------------------------------------------
// LEFT RAIL
// ------------------------------------------------------------------

const LeftRail = ({ activeAgent, logs }: { activeAgent: string | null, logs: any[] }) => {
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [logs]);

  return (
    <div className="w-64 bg-[#13100e] border-r border-[#3a322e] flex flex-col py-6 relative z-20 shrink-0">
      {/* Agents List */}
      <div className="px-6 mb-8">
        <div className="opacity-40 text-[9px] font-mono tracking-widest uppercase mb-6">Active Protocol</div>
        <div className="flex flex-col gap-4">
          {AGENTS.map(agent => {
            const isActive = activeAgent === agent.id;
            return (
              <div key={agent.id} className={`flex items-center gap-4 transition-all duration-300 ${isActive ? 'opacity-100 translate-x-1' : 'opacity-30'}`}>
                <div className={`w-1.5 h-1.5 rounded-full ${agent.color} ${isActive ? `animate-pulse shadow-[0_0_10px] ${agent.shadow} scale-125` : ''}`}></div>
                <div>
                  <div className="text-[11px] font-medium text-[#EAE0D5] tracking-wide">{agent.label}</div>
                  <div className="text-[9px] font-mono text-[#a89f91]">{agent.desc}</div>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* System Logs */}
      <div className="flex-1 overflow-hidden flex flex-col border-t border-[#3a322e]/50 bg-[#0f0d0c]">
        <div className="px-6 py-3 text-[9px] font-mono uppercase tracking-widest text-[#8C6B50]/40 bg-[#13100e] sticky top-0 flex justify-between items-center">
          <span>System Logs</span>
          {activeAgent && (
            <div className={`w-1.5 h-1.5 rounded-full animate-pulse ${AGENTS.find(a => a.id === activeAgent)?.color}`}></div>
          )}
        </div>
        <div ref={scrollRef} className="flex-1 overflow-y-auto p-6 custom-scrollbar font-mono text-[10px] leading-relaxed text-[#a89f91]/70">
          {logs.length === 0 && (
            <div className="opacity-30 italic">System Idle. Waiting for input...</div>
          )}
          <div className="flex flex-col gap-4">
            {logs.map((log, i) => (
              <div key={i} className="flex flex-col gap-1 animate-fade-in-up">
                <span className={`font-bold tracking-widest ${AGENTS.find(a => a.id === log.agent)?.color.replace('bg-', 'text-') || 'text-[#8C6B50]'}`}>
                  [{log.agent.toUpperCase()}]
                </span>
                <span className="opacity-90 text-[#EAE0D5] leading-relaxed">
                  {log.action}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
      
       {/* System Status */}
      <div className="mt-auto px-6 pt-4 border-t border-[#3a322e]/50 opacity-30 text-[9px] font-mono space-y-1">
        <div className="flex justify-between"><span>CPU LOAD</span> <span>32%</span></div>
        <div className="flex justify-between"><span>MEMORY</span> <span>2.1GB</span></div>
        <div className="flex justify-between"><span>LATENCY</span> <span>24ms</span></div>
      </div>
    </div>
  );
};


const formatRunway = (val: any) => {
  if (val === 'inf' || val === 'Infinity' || val === Infinity || val === null || val === undefined) return '99';
  if (typeof val === 'number') return val > 100 ? '100+' : val.toFixed(1);
  return val;
};

const LiveLedger = ({ data }: { data?: ChatResponse }) => {
    // Adapt new generic response to UI model
    const liquidAssets = data?.quant_data?.simulation?.liquid_assets_pre ?? 
                         data?.current_position?.liquid_assets ?? 0;
                         
    const runway = data?.quant_data?.simulation?.runway_pre_months ?? 
                   data?.current_position?.current_runway_months;

    // Post-trip data
    const newRunway = data?.quant_data?.simulation?.runway_post_months ?? 
                      data?.post_trip_projection?.new_runway_months;
                      
    // Calculate net flow impact
    const avgNet = data?.quant_data?.metrics?.avg_monthly_net_flow ?? 
                   data?.current_position?.avg_net_flow ?? 0;
    const expense = data?.quant_data?.simulation?.expense_buffered_hkd ?? 
                    data?.post_trip_projection?.simulated_expense ?? 0;
    const simulatedNetFlow = avgNet - expense;

    // Status
    const runwayStatus = data?.result?.assessment?.runway_status ?? 
                         data?.assessment?.runway_status;

    return (
    <div className="w-80 bg-[#1c1917] border-l border-[#3a322e] flex-col hidden xl:flex relative z-20 shrink-0">
        <div className="px-6 py-4 border-b border-[#3a322e] bg-[#13100e]">
        <div className="text-[10px] font-mono uppercase tracking-widest text-[#8C6B50]">Live Ledger State</div>
        </div>
        <div className="p-6 space-y-8">
        {/* Net Worth */}
        <div>
            <div className="text-[10px] text-[#8C6B50]/60 uppercase tracking-widest mb-1">Liquid Assets</div>
            <div className="text-2xl font-serif text-[#EAE0D5]">HK$ {liquidAssets.toLocaleString()}</div>
        </div>

        {/* Runway */}
        <div>
            <div className="text-[10px] text-[#8C6B50]/60 uppercase tracking-widest mb-1">Survival Runway</div>
            <div className="flex items-end gap-2">
            <div className="text-2xl font-serif text-[#EAE0D5]">{formatRunway(runway)}</div>
            <div className="text-xs text-[#8C6B50]/60 mb-1">Months</div>
            </div>
        </div>

        {/* Post Trip Preview (If data exists) */}
        {data && newRunway !== undefined && (
            <div className="pt-8 border-t border-[#3a322e] opacity-80">
                 <div className="text-[10px] text-[#8C6B50]/60 uppercase tracking-widest mb-3">Post-Trip Simulation</div>
                 <div className="space-y-3">
                    <div>
                         <div className="text-[10px] text-[#a89f91]">Projected Runway</div>
                         <div className={`text-xl font-serif ${
                             runwayStatus === 'CRITICAL' ? 'text-red-400' : 
                             runwayStatus === 'TIGHT' ? 'text-amber-400' : 'text-[#EAE0D5]'
                         }`}>
                            {formatRunway(newRunway)} Months
                         </div>
                    </div>
                    <div>
                         <div className="text-[10px] text-[#a89f91]">Net Cash Flow Impact</div>
                         <div className={`text-sm font-mono ${simulatedNetFlow < 0 ? 'text-red-400' : 'text-green-400'}`}>
                            HK$ {simulatedNetFlow > 0 ? '+' : ''}{Math.round(simulatedNetFlow).toLocaleString()}
                         </div>
                    </div>
                 </div>
            </div>
        )}
        </div>
    </div>
    );
};


// ------------------------------------------------------------------
// MAIN PAGE
// ------------------------------------------------------------------

export default function ChatDemoPage() {
  const [query, setQuery] = useState("If I spend 30k HKD on a Tokyo trip next month, is my cash flow safe?");
  const [isLoading, setIsLoading] = useState(false);
  const [logs, setLogs] = useState<any[]>([]);
  const [response, setResponse] = useState<ChatResponse | null>(null);
  const [activeAgent, setActiveAgent] = useState<string | null>(null);
  const [inputDisabled, setInputDisabled] = useState(false);
  
  // New state for typewriter effect
  const [reasoningText, setReasoningText] = useState("");

  // Effect for typewriter animation on the CURRENT active log
  useEffect(() => {
    if (!activeAgent || logs.length === 0) {
        setReasoningText("");
        return;
    }

    const currentLog = logs[logs.length - 1];
    if (!currentLog || !currentLog.agent || !currentLog.action) {
        setReasoningText("");
        return;
    }

    const agentName = (currentLog.agent || 'SYSTEM').toUpperCase();
    const fullText = `[${agentName}] ${currentLog.action}`;
    
    // Reset and start typing from scratch
    setReasoningText("");
    let charIndex = 0;

    const typeWriter = setInterval(() => {
        if (charIndex < fullText.length) {
            setReasoningText(fullText.substring(0, charIndex + 1));
            charIndex++;
        } else {
            clearInterval(typeWriter);
        }
    }, 20); // Typing speed

    return () => clearInterval(typeWriter);
  }, [activeAgent, logs.length]); // Re-run when a new log is added

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isLoading) return;

    setIsLoading(true);
    setInputDisabled(true);
    setLogs([]);
    setResponse(null);
    setActiveAgent(null);

    // 2. Show initial status
    setLogs([{ agent: "System", action: `Starting analysis pipeline...` }]);
    setActiveAgent("System");

    // 3. Log queue for throttled display (minimum 120ms between logs)
    const LOG_DISPLAY_INTERVAL = 1200; // ms between each log display
    const logQueue: Array<{agent: string, action: string}> = [];
    let displayInterval: ReturnType<typeof setInterval> | null = null;
    let pendingResult: any = null;

    const startLogDisplay = () => {
      if (displayInterval) return;
      displayInterval = setInterval(() => {
        if (logQueue.length > 0) {
          const log = logQueue.shift()!;
          setLogs(prev => [...prev, log]);
          setActiveAgent(log.agent);
        } else if (pendingResult) {
          // All logs displayed, now show result
          setResponse(pendingResult);
          setLogs(prev => [...prev, { agent: "System", action: "Analysis complete" }]);
          pendingResult = null;
          if (displayInterval) {
            clearInterval(displayInterval);
            displayInterval = null;
          }
          setActiveAgent(null);
          setIsLoading(false);
          setInputDisabled(false);
        }
      }, LOG_DISPLAY_INTERVAL);
    };

    try {
      // 4. Make API Call with Streaming Response (New Generic Endpoint)
      const response = await fetch('http://127.0.0.1:8000/agents/chat/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer dev-token'
        },
        body: JSON.stringify({
          query: query
        })
      });

      if (!response.ok) {
        throw new Error(`API Error: ${response.status} ${response.statusText}`);
      }

      if (!response.body) {
        throw new Error("ReadableStream not supported in this browser.");
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      // Start the display interval
      startLogDisplay();

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || ''; 

        for (const line of lines) {
            if (line.trim() === '') continue;
            try {
                const msg = JSON.parse(line);
                
                if (msg.type === 'log') {
                    // Add to queue instead of displaying immediately
                    logQueue.push({ agent: msg.agent, action: msg.action });
                } else if (msg.type === 'result') {
                    // Store result to display after all logs are shown
                    pendingResult = msg.data;
                } else if (msg.type === 'error') {
                    logQueue.push({ agent: "System", action: `Error: ${msg.detail}` });
                }
            } catch (e) {
                console.error("Failed to parse JSON chunk", line, e);
            }
        }
      }

      // Stream ended - wait for queue to drain
      // The interval will handle showing the result once queue is empty

    } catch (error) {
      console.error("Analysis failed", error);
      if (displayInterval) {
        clearInterval(displayInterval);
      }
      setLogs(prev => [...prev, { agent: "System", action: `Error: ${error}` }]);
      setActiveAgent(null);
      setIsLoading(false);
      setInputDisabled(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#0f0d0c] text-[#EAE0D5] font-sans flex items-center justify-center p-4 lg:p-8">
      <div className="w-full max-w-[1600px] h-[90vh] flex rounded-sm shadow-2xl overflow-hidden border border-[#3a322e] bg-[#1a1614] relative">
        
        {/* Left Rail */}
        <LeftRail activeAgent={activeAgent} logs={logs} />

        {/* Center: Conversation */}
        <div className="flex-1 flex flex-col relative bg-[#1a1614] min-h-0">
                {/* Header */}
            <div className="px-8 py-4 border-b border-[#3a322e] flex justify-between items-center bg-[#1a1614]/50 backdrop-blur z-10 shrink-0">
                <div className="text-[#8C6B50] text-xs uppercase tracking-widest font-mono flex items-center gap-2">
                    <Icon size={14}>{Icons.Activity}</Icon> VESTRY LIVE ANALYSIS
                </div>
                {/* Enhanced Thinking Indicator in Header */}
                <div className="text-[#8C6B50] text-[10px] font-mono flex items-center gap-3">
                    {isLoading ? (
                        <>
                            <div className="flex gap-1">
                                <div className="w-1 h-1 bg-[#8C6B50] rounded-full animate-bounce delay-0"></div>
                                <div className="w-1 h-1 bg-[#8C6B50] rounded-full animate-bounce delay-150"></div>
                                <div className="w-1 h-1 bg-[#8C6B50] rounded-full animate-bounce delay-300"></div>
                            </div>
                            <span className="animate-pulse">
                                {activeAgent ? `AGENT: ${activeAgent.toUpperCase()}` : "PROCESSING..."}
                            </span>
                        </>
                    ) : "SYSTEM READY"}
                </div>
            </div>

            {/* Content */}
            <div className="flex-1 overflow-y-auto custom-scrollbar p-8 lg:p-12 pb-32">
                {!response && !isLoading && logs.length === 0 && (
                    <div className="flex flex-col justify-center items-center h-full text-center opacity-50">
                        <div className="w-16 h-16 bg-[#8C6B50]/20 rounded-full flex items-center justify-center mb-6 text-[#8C6B50]">
                            <Icon size={32}>{Icons.Terminal}</Icon>
                        </div>
                        <h2 className="text-2xl font-serif text-[#EAE0D5] mb-2">Ask a financial question</h2>
                        <p className="text-[#a89f91] font-light max-w-md">Try the example below or type your own scenario.</p>
                    </div>
                )}

                {/* User Query Display */}
                {(isLoading || response) && (
                    <div className="flex justify-end mb-12 animate-fade-in-up">
                         <div className="bg-[#2a2420] text-[#eaddcf] px-6 py-4 rounded-2xl rounded-tr-sm max-w-[80%] text-lg font-light leading-relaxed shadow-lg border border-[#3a322e]">
                            {query}
                         </div>
                    </div>
                )}

                {/* Reasoning / Thinking Stream (Typewriter Style) */}
                {isLoading && (
                    <div className="mb-12 max-w-[80%] animate-fade-in-up">
                        <div className="flex flex-col gap-2 border-l-2 border-[#8C6B50]/30 pl-6 py-2">
                            <div className="flex items-center gap-2 text-[#8C6B50] text-xs font-mono tracking-widest uppercase mb-1">
                                {activeAgent && (
                                    <div className={`w-1.5 h-1.5 rounded-full animate-pulse ${AGENTS.find(a => a.id === activeAgent)?.color || 'bg-[#8C6B50]'}`}></div>
                                )}
                                Deep Reasoning Chain
                            </div>
                            <div className="text-[#EAE0D5] font-mono text-sm leading-relaxed min-h-[24px]">
                                {reasoningText || (activeAgent && logs.length > 0 ? `[${logs[logs.length - 1]?.agent?.toUpperCase() || 'SYSTEM'}] Processing...` : 'Processing...')}
                                <span className="animate-blink inline-block w-2 h-4 bg-[#8C6B50] ml-1 align-middle"></span>
                            </div>
                         </div>
                    </div>
                )}

                {/* Response */}
                {response && (
                     <div className="flex gap-6 animate-fade-in-up">
                         <div className="w-10 h-10 rounded-full bg-[#8C6B50] flex items-center justify-center text-[#1a1614] font-serif italic text-xl shrink-0 shadow-glow">V</div>
                         
                         <div className="flex-1 bg-[#221e1c] rounded-sm border border-[#3a322e] overflow-hidden shadow-2xl">
                            {/* Verdict Header */}
                            <div className="px-6 py-4 border-b border-[#3a322e] flex justify-between items-center bg-[#2a2420]">
                                <div className="flex items-center gap-3">
                                    <div className={`w-2 h-2 rounded-full ${
                                        (response.result?.assessment.cash_flow_status ?? response.assessment?.cash_flow_status) === 'STRAINED' ? 'bg-red-500 shadow-[0_0_8px_rgba(239,68,68,0.5)]' : 
                                        (response.result?.assessment.cash_flow_status ?? response.assessment?.cash_flow_status) === 'MANAGEABLE' ? 'bg-yellow-500' : 
                                        'bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.5)]'
                                    }`}></div>
                                    <span className="font-bold text-[#EAE0D5] tracking-wide uppercase text-xs">{response.result?.assessment.cash_flow_status ?? response.assessment?.cash_flow_status}</span>
                                </div>
                                <div className="text-[#8C6B50] text-[10px] font-mono">QUANT ENGINE v2.1</div>
                            </div>

                            <div className="p-6 lg:p-8 space-y-8">
                                {/* Main Recommendation */}
                                <div className="font-serif text-xl text-[#EAE0D5] leading-relaxed italic border-l-2 border-[#8C6B50] pl-6">
                                    "{response.result?.assessment.recommendation ?? response.assessment?.recommendation}"
                                </div>

                                {/* Metrics Grid - Only show if simulation data exists */}
                                {(response.quant_data?.simulation || response.post_trip_projection) && (
                                <div className="grid grid-cols-2 gap-4 bg-[#1a1614] p-4 rounded border border-[#3a322e]/50">
                                    <div>
                                        <div className="text-[10px] text-[#8C6B50]/60 uppercase tracking-widest mb-1">Post-Trip Net Flow</div>
                                        <div className={`text-lg font-mono ${(response.quant_data?.metrics?.avg_monthly_net_flow ?? response.current_position?.avg_net_flow ?? 0) - (response.quant_data?.simulation?.expense_buffered_hkd ?? response.post_trip_projection?.simulated_expense ?? 0) < 0 ? 'text-red-400' : 'text-green-400'}`}>
                                            HK$ {Math.round((response.quant_data?.metrics?.avg_monthly_net_flow ?? response.current_position?.avg_net_flow ?? 0) - (response.quant_data?.simulation?.expense_buffered_hkd ?? response.post_trip_projection?.simulated_expense ?? 0)).toLocaleString()}
                                        </div>
                                    </div>
                                    <div>
                                        <div className="text-[10px] text-[#8C6B50]/60 uppercase tracking-widest mb-1">Runway Impact</div>
                                        <div className="text-lg font-mono text-[#EAE0D5]">
                                            {formatRunway(response.quant_data?.simulation?.runway_pre_months ?? response.current_position?.current_runway_months)}
                                            <span className="text-[#8C6B50]/40 mx-2">→</span>
                                            {formatRunway(response.quant_data?.simulation?.runway_post_months ?? response.post_trip_projection?.new_runway_months)} mo
                                        </div>
                                    </div>
                                </div>
                                )}

                                {/* Tactical Options */}
                                <div>
                                    <div className="text-[10px] text-[#8C6B50]/60 uppercase tracking-widest mb-3 font-mono">Tactical Options</div>
                                    <div className="space-y-2">
                                        {(response.result?.tactical_options ?? response.tactical_options ?? []).map((opt: string, i: number) => (
                                            <div key={i} className="flex gap-3 items-start text-sm text-[#a89f91] font-light">
                                                <span className="text-[#8C6B50] font-mono text-xs pt-0.5">0{i+1}</span>
                                                <span>{formatTextWithHighlights(opt)}</span>
                                            </div>
                                        ))}
                                    </div>
                                </div>

                                {/* Scout Intel - Always show if we have any scout data */}
                                {(response.scout_data || response.scout_intel) && (
                                    <div className="pt-6 border-t border-[#3a322e]/50">
                                        <div className="text-[10px] text-[#8C6B50]/60 uppercase tracking-widest mb-3 font-mono flex items-center gap-2">
                                            <Icon size={10}>{Icons.Globe}</Icon> Market Intelligence
                                        </div>
                                        
                                        {/* Summary */}
                                        {(() => {
                                            const summary = response.scout_data?.summary ?? response.scout_intel?.summary;
                                            if (summary && summary !== "Scout data unavailable") {
                                                return (
                                            <div className="text-xs text-[#a89f91]/80 mb-4 leading-relaxed">
                                                        {summary}
                                            </div>
                                                );
                                            }
                                            return null;
                                        })()}
                                        
                                        {/* Market Data (FX Rates) */}
                                        {(() => {
                                            const marketData = response.scout_data?.market_data ?? response.scout_intel?.market_data;
                                            if (marketData && Object.keys(marketData).length > 0) {
                                                return (
                                            <div className="mb-4 flex flex-wrap gap-3">
                                                        {Object.entries(marketData).map(([ticker, data]: [string, any]) => (
                                                    <div key={ticker} className="bg-[#13100e] px-3 py-2 rounded border border-[#3a322e]/50">
                                                        <div className="text-[9px] text-[#8C6B50]/50 uppercase">{ticker.replace('=X', '')}</div>
                                                        <div className="text-sm text-[#EAE0D5] font-mono">
                                                            {data.price?.toFixed(4) || 'N/A'}
                                                            {data.change_percent && (
                                                                <span className={`ml-2 text-xs ${data.change_percent > 0 ? 'text-green-400' : 'text-red-400'}`}>
                                                                    {data.change_percent > 0 ? '+' : ''}{data.change_percent.toFixed(2)}%
                                                                </span>
                                                            )}
                                                        </div>
                                                    </div>
                                                ))}
                                            </div>
                                                );
                                            }
                                            return null;
                                        })()}
                                        
                                        {/* Signals */}
                                        {(() => {
                                            const signals = response.scout_data?.signals ?? response.scout_intel?.signals;
                                            if (signals && signals.length > 0) {
                                                return (
                                            <div className="space-y-2">
                                                        {signals.slice(0, 3).map((signal: any, i: number) => (
                                                    <div key={i} className="text-xs text-[#a89f91]/80 flex gap-2 flex-col">
                                                        <div className="flex gap-2">
                                                            <span className={signal.type === 'opportunity' ? 'text-green-400' : signal.type === 'risk' ? 'text-red-400' : 'text-amber-400'}>
                                                                {signal.type === 'opportunity' ? '▲' : signal.type === 'risk' ? '▼' : '⚠️'}
                                                            </span>
                                                            <span>{signal.description}</span>
                                                        </div>
                                                        {signal.citation && signal.citation.startsWith('http') && (
                                                            <a href={signal.citation} target="_blank" rel="noreferrer" className="text-[9px] text-[#8C6B50]/50 pl-5 hover:text-[#8C6B50] transition-colors truncate">
                                                                SOURCE: {(() => { try { return new URL(signal.citation).hostname.replace('www.', '').toUpperCase(); } catch { return signal.citation.substring(0, 30).toUpperCase(); } })()}
                                                            </a>
                                                        )}
                                                    </div>
                                                ))}
                                            </div>
                                                );
                                            }
                                            return null;
                                        })()}
                                    </div>
                                )}
                            </div>
                            
                            {/* Actions Footer */}
                            <div className="bg-[#13100e] px-6 py-4 flex gap-4 border-t border-[#3a322e]">
                                <button className="px-4 py-2 border border-[#3a322e] rounded-sm text-[9px] uppercase tracking-widest text-[#8C6B50] hover:bg-[#EAE0D5] hover:text-[#1a1614] hover:border-[#EAE0D5] transition-all duration-300">
                                    Adjust Budget
                                </button>
                                <button className="px-4 py-2 border border-[#3a322e] rounded-sm text-[9px] uppercase tracking-widest text-[#8C6B50] hover:bg-[#EAE0D5] hover:text-[#1a1614] hover:border-[#EAE0D5] transition-all duration-300">
                                    Export PDF
                                </button>
                            </div>
                         </div>
                     </div>
                )}
            </div>

            {/* Input Bar */}
            <div className="absolute bottom-0 left-0 right-0 p-6 bg-gradient-to-t from-[#1a1614] via-[#1a1614] to-transparent z-20">
                <form onSubmit={handleSubmit} className="relative flex items-center max-w-3xl mx-auto">
                    <div className="absolute left-4 top-1/2 -translate-y-1/2 text-[#8C6B50]">
                        <Icon size={16}>{Icons.Terminal}</Icon>
                    </div>
                    <input 
                        type="text" 
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        disabled={inputDisabled}
                        placeholder="Ask Vestry about your wealth..."
                        className="w-full bg-[#13100e] border border-[#3a322e] rounded-lg py-4 pl-12 pr-12 text-[#EAE0D5] placeholder-[#8C6B50]/30 focus:outline-none focus:border-[#8C6B50]/50 transition-colors font-mono text-xs shadow-lg disabled:opacity-50"
                    />
                    <div className="absolute right-4 top-1/2 -translate-y-1/2">
                        <button 
                            type="submit"
                            disabled={inputDisabled}
                            className="p-1.5 bg-[#8C6B50] rounded-md text-[#13100e] hover:bg-[#EAE0D5] transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                        >
                        <Icon size={14}>{isLoading ? Icons.Loader : Icons.ArrowRight}</Icon>
                        </button>
                    </div>
                </form>
            </div>
        </div>

        {/* Right Rail */}
        <LiveLedger data={response || undefined} />

      </div>
    </div>
  );
}

