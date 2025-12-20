import { useState, useEffect, useRef } from 'react';
import { 
  Check,
  Zap,
  LayoutGrid,
  Globe,
  Database,
  Layers,
  ChevronRight,
  Menu,
  TrendingUp,
  TrendingDown,
  Activity,
  ExternalLink,
  ToggleLeft,
  ToggleRight,
} from 'lucide-react';

// --- SOURCES STACK COMPONENT (OpenAI-style) ---
interface SourceItem {
  url: string;
  domain: string;
  favicon: string;
  initial: string;
}

const SourcesStack = ({ citations }: { citations: string[] }) => {
  // Extract unique domains from citation URLs
  const sources: SourceItem[] = citations
    .filter(url => url && url.startsWith('http'))
    .map(url => {
      try {
        const domain = new URL(url).hostname.replace('www.', '');
        return {
          url,
          domain,
          favicon: `https://www.google.com/s2/favicons?domain=${domain}&sz=32`,
          initial: domain.charAt(0).toUpperCase(),
        };
      } catch {
        return null;
      }
    })
    .filter((s): s is SourceItem => s !== null)
    .filter((s, i, arr) => arr.findIndex(x => x.domain === s.domain) === i) // unique by domain
    .slice(0, 5); // max 5 visible

  if (sources.length === 0) return null;

  return (
    <div className="flex items-center gap-2 group cursor-pointer">
      {/* Stacked source icons */}
      <div className="flex items-center">
        {sources.map((source, i) => (
          <div
            key={source.domain}
            className="w-6 h-6 rounded-full bg-white border border-[#E6E6E6] flex items-center justify-center overflow-hidden shadow-sm hover:z-10 hover:scale-110 transition-transform"
            style={{ 
              marginLeft: i > 0 ? '-8px' : '0',
              zIndex: sources.length - i,
            }}
            title={source.domain}
          >
            <img
              src={source.favicon}
              alt={source.domain}
              className="w-4 h-4"
              onError={(e) => {
                // Fallback to initial letter if favicon fails
                (e.target as HTMLImageElement).style.display = 'none';
                (e.target as HTMLImageElement).nextElementSibling?.classList.remove('hidden');
              }}
            />
            <span className="hidden text-[9px] font-bold text-[#666]">{source.initial}</span>
          </div>
        ))}
      </div>
      
      {/* Sources count */}
      <span className="text-[10px] font-mono text-[#888] group-hover:text-black transition-colors">
        {citations.filter(url => url && url.startsWith('http')).length} sources
      </span>
      
      {/* Expand icon on hover */}
      <ExternalLink size={10} className="text-[#CCC] group-hover:text-[#888] transition-colors" />
    </div>
  );
};

/**
 * VESTRY TERMINAL - SWISS INTELLIGENCE CHAT
 * ------------------------------------
 * Design Philosophy: International Typographic Style (Swiss Style).
 * Functionality: Full streaming API integration with multi-agent orchestration.
 */

// --- THEME TOKENS ---
const THEME = {
  bg: 'bg-[#FFFFFF]',
  ink: 'text-[#000000]',
  secondary: 'text-[#666666]',
  line: 'border-[#E6E6E6]',
  accent: 'text-[#000000]',
};

// --- MARKET DATA INTERFACE ---
interface MarketQuote {
  symbol: string;
  label: string;
  price: number | null;
  change_percent: number | null;
  trend: 'up' | 'down' | 'neutral';
  error?: string;
}

interface MarketDataResponse {
  fx_rates: MarketQuote[];
  indices: MarketQuote[];
  crypto: MarketQuote[];
  timestamp: string;
}

// Metrics will be populated from API response

// --- INTERFACES ---
// Re-use centralized types from @/shared/api/types
import type { 
  ChatResponse, 
  ExecutionLogEntry,
} from '@/shared/api/types';
import type { WidgetResponse } from '@/components/widgets/types';
import { LayoutRenderer } from '@/components/widgets';

interface ChatMessage {
  id: number;
  role: 'user' | 'strategist' | 'system';
  content: string;
  timestamp: string;
  verified?: boolean;
  ref?: string;
  response?: ChatResponse;
  isLoading?: boolean;
  sduiResponse?: WidgetResponse; // SDUI widget layout
}

// --- HELPER FUNCTIONS ---
// Special value to represent infinite runway (avoid magic number confusion)
const RUNWAY_INFINITE = -1;

const formatRunway = (val: number | string | null | undefined): string => {
  if (val === 'inf' || val === 'Infinity' || val === Infinity) return '∞';
  if (val === null || val === undefined) return '—';
  if (typeof val === 'number') {
    if (val === RUNWAY_INFINITE || val >= 999) return '∞';
    if (val > 100) return '100+';
    return val.toFixed(1);
  }
  return String(val);
};

const formatTextWithHighlights = (text: string) => {
  const regex = /((?:HK\$|USD\$|¥|CNY|€|£)[0-9,.]+(?:k|K)?|[0-9,.]+(?:%|mo|months?|k|K)|[0-9]+(?:\.[0-9]+)?)/g;
  const parts = text.split(regex);
  return parts.map((part, i) => {
    if (regex.test(part) && part.length > 1 && !part.startsWith('0')) {
      return <span key={i} className="font-bold underline decoration-black/20 underline-offset-4 decoration-1">{part}</span>;
    }
    return part;
  });
};

const getTimeCode = () => new Date().toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });

// --- SUB COMPONENTS ---

const NavIcon = ({ icon: Icon, active, label }: { icon: React.ElementType; active?: boolean; label?: string }) => (
  <div className={`
    p-3 cursor-pointer transition-all duration-300 border-l-2 group relative
    ${active ? 'text-black border-black pl-4' : 'text-[#999] border-transparent hover:text-black hover:pl-4'}
  `}>
    <Icon size={20} strokeWidth={1.5} />
    {label && (
      <div className="absolute left-full ml-2 top-1/2 -translate-y-1/2 bg-black text-white text-[9px] px-2 py-1 whitespace-nowrap opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none">
        {label}
      </div>
    )}
  </div>
);

const TranscriptRow = ({ msg }: { msg: ChatMessage }) => {
  const isUser = msg.role === 'user';
  
  // User message - same style as strategist
  if (isUser) {
    return (
      <div className="flex gap-12 animate-slide-up pr-20">
        <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1">
          <span className="text-[10px] font-bold text-black uppercase tracking-[0.2em] font-sans">Principal</span>
          <span className="text-[10px] font-mono text-[#888]">{msg.timestamp}</span>
        </div>
        <div className="flex-1 border-l border-[#E6E6E6] pl-10 py-1">
          <div className="text-lg leading-8 text-[#111] font-serif whitespace-pre-wrap">
            {msg.content}
          </div>
        </div>
      </div>
    );
  }

  // System/Loading message - no vertical line
  if (msg.isLoading) {
    return (
      <div className="flex gap-12 animate-slide-up pr-20">
        <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1">
          <span className="text-[10px] font-bold text-black uppercase tracking-[0.2em] font-sans">Strategist</span>
          <span className="text-[10px] font-mono text-[#888]">{msg.timestamp}</span>
        </div>
        <div className="flex-1 border-l border-[#E6E6E6] pl-10 py-1">
          <div className="flex flex-col gap-1">
            <span className="text-[10px] font-mono text-black tracking-[0.2em] uppercase">Processing</span>
            <span className="text-[9px] font-mono text-[#999] tracking-wider animate-pulse">{msg.content}</span>
          </div>
        </div>
      </div>
    );
  }

  // SDUI Widget Response - render using LayoutRenderer
  if (msg.sduiResponse?.layout) {
    return (
      <div className="flex gap-12 animate-slide-up pr-20">
        <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1">
          <span className="text-[10px] font-bold text-black uppercase tracking-[0.2em] font-sans">Strategist</span>
          <span className="text-[10px] font-mono text-[#888]">{msg.timestamp}</span>
          {msg.ref && (
            <span className="text-[9px] font-mono text-[#AAA] uppercase tracking-widest mt-2 border border-[#E6E6E6] px-1 py-px">REF: {msg.ref}</span>
          )}
        </div>
        <div className="flex-1 border-l border-[#E6E6E6] pl-10 py-1">
          {msg.sduiResponse.health_warning && (
            <div className="mb-4 p-3 bg-[#FFFDF5] border border-[#E6E6E6] text-amber-800 text-[10px] font-mono uppercase tracking-wider rounded-sm">
              {msg.sduiResponse.health_warning}
            </div>
          )}
          <div className="max-w-3xl">
            <LayoutRenderer layout={msg.sduiResponse.layout} />
          </div>
          {msg.verified && (
            <div className="mt-6 flex items-center gap-2 group cursor-pointer w-fit opacity-40 hover:opacity-100 transition-opacity">
              <div className="w-5 h-5 rounded-full border border-[#CCC] flex items-center justify-center bg-white">
                <Check size={10} className="text-black" strokeWidth={2} />
              </div>
              <span className="text-[9px] text-[#666] font-bold uppercase tracking-[0.15em] font-sans">
                Verified by Guardian Protocol
              </span>
            </div>
          )}
        </div>
      </div>
    );
  }

  // Simple text message (no response data - like welcome message)
  const response = msg.response;
  if (!response) {
    return (
      <div className="flex gap-12 animate-slide-up pr-20">
        <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1">
          <span className="text-[10px] font-bold text-black uppercase tracking-[0.2em] font-sans">Strategist</span>
          <span className="text-[10px] font-mono text-[#888]">{msg.timestamp}</span>
          {msg.ref && (
            <span className="text-[9px] font-mono text-[#AAA] uppercase tracking-widest mt-2 border border-[#E6E6E6] px-1 py-px">REF: {msg.ref}</span>
          )}
        </div>
        <div className="flex-1 border-l border-[#E6E6E6] pl-10 py-1">
          <div className="text-lg leading-8 text-[#111] font-serif whitespace-pre-wrap">
            {msg.content}
          </div>
          {msg.verified && (
            <div className="mt-6 flex items-center gap-2 group cursor-pointer w-fit opacity-40 hover:opacity-100 transition-opacity">
              <div className="w-5 h-5 rounded-full border border-[#CCC] flex items-center justify-center bg-white">
                <Check size={10} className="text-black" strokeWidth={2} />
              </div>
              <span className="text-[9px] text-[#666] font-bold uppercase tracking-[0.15em] font-sans">
                Verified by Guardian Protocol
              </span>
            </div>
          )}
        </div>
      </div>
    );
  }

  const assessment = response.result?.assessment ?? response.assessment;
  const cashFlowStatus = assessment?.cash_flow_status ?? 'ANALYZING';
  const recommendation = assessment?.recommendation ?? 'Processing your request...';
  const tacticalOptions = response.result?.tactical_options ?? response.tactical_options ?? [];
  
  // Runway mode toggle state (true = include future income, false = emergency mode)
  const [includeFutureIncome, setIncludeFutureIncome] = useState(false);
  
  // Quant data - support both old (simulation) and new (metrics) structures
  const liquidAssets = 
    response.quant_data?.metrics?.net_worth?.total_assets ??  // New structure
    response.quant_data?.simulation?.liquid_assets_pre ??      // Old structure
    response.current_position?.liquid_assets ?? 
    0;
  
  // Extract both runway calculation modes
  // New structure: metrics.survival_runway.months
  // Old structure: simulation.runway_pre_months
  const emergencyRunwayPre = 
    response.quant_data?.metrics?.survival_runway?.months ??   // New structure
    response.quant_data?.simulation?.runway_pre_months ??      // Old structure
    response.current_position?.current_runway_months;
  const emergencyRunwayPost = 
    response.quant_data?.simulation?.runway_post_months ?? 
    response.post_trip_projection?.new_runway_months;
  const theoreticalRunway = response.quant_data?.simulation?.theoretical_runway ?? 9999.0;
  
  // Use appropriate runway based on toggle
  // When includeFutureIncome=true: use theoretical runway (converts 9999 sentinel to Infinity)
  // When includeFutureIncome=false: use emergency runway (burn-only calculation)
  const runwayPre = includeFutureIncome 
    ? (theoreticalRunway >= 9999 ? Infinity : theoreticalRunway) 
    : emergencyRunwayPre;
  const runwayPost = includeFutureIncome 
    ? (theoreticalRunway >= 9999 ? Infinity : theoreticalRunway)  // Post uses same theoretical for now
    : emergencyRunwayPost;
  
  const avgNet = response.quant_data?.metrics?.avg_monthly_net_flow ?? response.current_position?.avg_net_flow ?? 0;
  const expense = response.quant_data?.simulation?.expense_buffered_hkd ?? response.post_trip_projection?.simulated_expense ?? 0;
  const simulatedNetFlow = avgNet - expense;
  
  // Scout data
  const scoutSummary = response.scout_data?.summary ?? (response.scout_intel as { summary?: string })?.summary;
  const marketData = response.scout_data?.market_data ?? (response.scout_intel as { market_data?: Record<string, unknown> })?.market_data;
  const signals = response.scout_data?.signals ?? (response.scout_intel as { signals?: Array<{ type: string; description: string; citation?: string }> })?.signals;

  return (
    <div className="flex gap-12 animate-slide-up pr-20">
      {/* Metadata Column */}
      <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1">
        <span className="text-[10px] font-bold text-black uppercase tracking-[0.2em] font-sans">Strategist</span>
        <span className="text-[10px] font-mono text-[#888]">{msg.timestamp}</span>
        {msg.ref && (
          <span className="text-[9px] font-mono text-[#AAA] uppercase tracking-widest mt-2 border border-[#E6E6E6] px-1 py-px">REF: {msg.ref}</span>
        )}
      </div>

      {/* Content Column */}
      <div className="flex-1 border-l border-[#E6E6E6] pl-10 py-1">
        {/* Status Badge */}
        <div className="flex items-center gap-3 mb-6">
          <div className={`w-2 h-2 rounded-full ${
            cashFlowStatus === 'STRAINED' || cashFlowStatus === 'CRITICAL' ? 'bg-red-500' :
            cashFlowStatus === 'MANAGEABLE' || cashFlowStatus === 'TIGHT' ? 'bg-amber-500' :
            'bg-emerald-500'
          }`} />
          <span className="text-[11px] font-bold uppercase tracking-[0.15em]">{cashFlowStatus}</span>
        </div>

        {/* Main Recommendation */}
        <div className="text-lg leading-8 text-[#111] font-serif whitespace-pre-wrap mb-8">
          "{formatTextWithHighlights(recommendation)}"
        </div>

        {/* Metrics Widget - Swiss Style */}
        {(runwayPre !== undefined || liquidAssets > 0) && (
          <div className="border border-[#E6E6E6] bg-[#FAFAFA] p-6 mb-8 max-w-xl">
            <div className="flex items-center justify-between mb-6">
              <div className="flex items-center gap-3">
                <Zap size={14} className="text-[#666]" />
                <span className="text-[10px] font-bold uppercase tracking-[0.25em] text-[#666] font-sans">QUANTITATIVE ANALYSIS</span>
              </div>
              {/* Income Toggle Button */}
              <button
                onClick={() => setIncludeFutureIncome(!includeFutureIncome)}
                className="flex items-center gap-2 px-2 py-1 rounded border border-[#E6E6E6] hover:border-[#999] transition-colors group"
                title={includeFutureIncome ? "Currently showing theoretical runway (with income)" : "Currently showing emergency runway (income stops)"}
              >
                {includeFutureIncome ? (
                  <ToggleRight size={16} className="text-emerald-600" />
                ) : (
                  <ToggleLeft size={16} className="text-[#888]" />
                )}
                <span className="text-[9px] font-mono text-[#666] group-hover:text-black transition-colors">
                  {includeFutureIncome ? "With Income" : "No Income"}
                </span>
              </button>
            </div>
            
            <div className="grid grid-cols-2 gap-6">
              <div>
                <div className="text-[9px] font-mono text-[#888] uppercase tracking-widest mb-1">Liquid Assets</div>
                <div className="text-2xl font-serif">HK$ {liquidAssets.toLocaleString()}</div>
              </div>
              <div>
                <div className="text-[9px] font-mono text-[#888] uppercase tracking-widest mb-1">Runway Impact</div>
                <div className="text-2xl font-serif flex items-baseline gap-2">
                  {formatRunway(runwayPre)}
                  {runwayPost !== undefined && (
                    <>
                      <span className="text-sm text-[#888]">→</span>
                      <span className={runwayPost !== undefined && Number(runwayPost) < Number(runwayPre) ? 'text-red-600' : ''}>{formatRunway(runwayPost)}</span>
                    </>
                  )}
                  <span className="text-[10px] font-mono text-[#888]">mo</span>
                </div>
              </div>
            </div>

            {expense > 0 && (
              <div className="mt-6 pt-4 border-t border-[#E6E6E6]">
                <div className="flex justify-between">
                  <span className="text-[9px] font-mono text-[#888] uppercase">Post-Impact Cash Flow</span>
                  <span className={`text-sm font-mono font-bold ${simulatedNetFlow < 0 ? 'text-red-600' : 'text-emerald-600'}`}>
                    HK$ {simulatedNetFlow > 0 ? '+' : ''}{Math.round(simulatedNetFlow).toLocaleString()}/mo
                  </span>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Tactical Options */}
        {tacticalOptions.length > 0 && (
          <div className="mb-8">
            <div className="text-[9px] font-mono text-[#888] uppercase tracking-widest mb-4">Tactical Options</div>
            <div className="space-y-3">
              {tacticalOptions.map((opt: string, i: number) => (
                <div key={i} className="flex gap-4 items-start">
                  <span className="font-mono text-[10px] text-[#888] pt-0.5 w-6">0{i + 1}</span>
                  <span className="text-sm text-[#333]">{formatTextWithHighlights(opt)}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Market Intelligence */}
        {(scoutSummary || (marketData && Object.keys(marketData).length > 0) || (signals && signals.length > 0)) && (
          <div className="border-t border-[#E6E6E6] pt-6 mt-6">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-3">
                <Globe size={12} className="text-[#666]" />
                <span className="text-[9px] font-mono text-[#888] uppercase tracking-widest">Market Intelligence</span>
              </div>
              
              {/* Sources Stack - OpenAI style */}
              {signals && signals.length > 0 && (
                <SourcesStack 
                  citations={signals
                    .map(s => s.citation)
                    .filter((c): c is string => !!c)
                  } 
                />
              )}
            </div>
            
            {scoutSummary && scoutSummary !== "Scout data unavailable" && (
              <p className="text-sm text-[#555] mb-4 leading-relaxed">{scoutSummary}</p>
            )}
            
            {marketData && Object.keys(marketData).length > 0 && (
              <div className="flex flex-wrap gap-3 mb-4">
                {Object.entries(marketData as Record<string, { price?: number; change_percent?: number } | null>)
                  .filter(([, data]) => data !== null)
                  .map(([ticker, data]) => (
                  <div key={ticker} className="bg-[#F5F5F5] px-3 py-2 border border-[#E6E6E6]">
                    <div className="text-[9px] text-[#888] uppercase">{ticker.replace('=X', '')}</div>
                    <div className="text-sm font-mono">
                      {data?.price?.toFixed(4) || 'N/A'}
                      {data?.change_percent && (
                        <span className={`ml-2 text-xs ${data.change_percent > 0 ? 'text-emerald-600' : 'text-red-600'}`}>
                          {data.change_percent > 0 ? '+' : ''}{data.change_percent.toFixed(2)}%
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {signals && signals.length > 0 && (
              <div className="space-y-2">
                {signals.slice(0, 3).map((signal, i) => (
                  <div key={i} className="flex gap-2 text-xs text-[#555]">
                    <span className={signal.type === 'opportunity' ? 'text-emerald-600' : signal.type === 'risk' ? 'text-red-600' : 'text-amber-600'}>
                      {signal.type === 'opportunity' ? '▲' : signal.type === 'risk' ? '▼' : '●'}
                    </span>
                    <span>{signal.description}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Verification Badge */}
        {msg.verified && (
          <div className="mt-8 flex items-center gap-2 group cursor-pointer w-fit opacity-40 hover:opacity-100 transition-opacity">
            <div className="w-5 h-5 rounded-full border border-[#CCC] flex items-center justify-center bg-white">
              <Check size={10} className="text-black" strokeWidth={2} />
            </div>
            <span className="text-[9px] text-[#666] font-bold uppercase tracking-[0.15em] font-sans">
              Verified by Guardian Protocol
            </span>
          </div>
        )}
      </div>
    </div>
  );
};

// --- MAIN COMPONENT ---

export default function ChatPage() {
  const [input, setInput] = useState('');
  const [isProcessing, setIsProcessing] = useState(false);
  const [activeAgent, setActiveAgent] = useState<string | null>(null);
  const [logs, setLogs] = useState<ExecutionLogEntry[]>([]);
  
  // Real metrics from API response
  const [netAssetValue, setNetAssetValue] = useState<number | null>(null);
  const [liquidityRunway, setLiquidityRunway] = useState<number | null>(null);
  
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

  // Fetch initial metrics on mount
  useEffect(() => {
    const fetchInitialMetrics = async () => {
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
          // Extract metrics from QuantReport
          // Net worth / liquid assets
          if (data.metrics?.net_worth?.total_assets !== undefined) {
            setNetAssetValue(data.metrics.net_worth.total_assets);
          }
          // Survival runway
          if (data.metrics?.survival_runway?.months !== undefined) {
            const months = data.metrics.survival_runway.months;
            // Use RUNWAY_INFINITE constant for infinite values
            if (months === 'inf' || months === Infinity || months === 'Infinity') {
              setLiquidityRunway(RUNWAY_INFINITE);
            } else if (typeof months === 'number' && months >= 999) {
              setLiquidityRunway(RUNWAY_INFINITE);
            } else {
              setLiquidityRunway(typeof months === 'number' ? months : parseFloat(months));
            }
          }
        }
      } catch (error) {
        console.log('Initial metrics fetch failed, will populate on first query');
      }
    };
    
    fetchInitialMetrics();
  }, []);

  // Fetch real market data from yfinance backend
  useEffect(() => {
    const fetchMarketData = async () => {
      setMarketLoading(true);
      try {
        const response = await fetch('http://127.0.0.1:8000/market/dashboard', {
          method: 'GET',
          headers: {
            'Authorization': 'Bearer dev-token'
          }
        });
        
        if (response.ok) {
          const data: MarketDataResponse = await response.json();
          setMarketData(data);
        }
      } catch (error) {
        console.log('Market data fetch failed:', error);
      } finally {
        setMarketLoading(false);
      }
    };
    
    fetchMarketData();
    
    // Refresh market data every 60 seconds
    const interval = setInterval(fetchMarketData, 60000);
    return () => clearInterval(interval);
  }, []);

  // Auto-scroll on new messages
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatHistory, isProcessing]);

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
    setLogs([]);
    setActiveAgent('System');

    // Add loading message
    const loadingMsg: ChatMessage = {
      id: Date.now() + 1,
      role: 'strategist',
      content: 'Initiating secure analysis pipeline...',
      timestamp: getTimeCode(),
      isLoading: true
    };
    setChatHistory(prev => [...prev, loadingMsg]);

    // Log queue for throttled display
    const LOG_DISPLAY_INTERVAL = 1200;
    const logQueue: ExecutionLogEntry[] = [];
    let displayInterval: ReturnType<typeof setInterval> | null = null;
    let pendingResult: ChatResponse | null = null;

    const startLogDisplay = () => {
      if (displayInterval) return;
      displayInterval = setInterval(() => {
        if (logQueue.length > 0) {
          const log = logQueue.shift()!;
          setLogs(prev => [...prev, log]);
          setActiveAgent(log.agent);
          // Update loading message content
          setChatHistory(prev => prev.map(m => 
            m.isLoading ? { ...m, content: log.action } : m
          ));
        } else if (pendingResult) {
          // All logs displayed, show result
          const responseMsg: ChatMessage = {
            id: Date.now() + 2,
            role: 'strategist',
            content: '',
            timestamp: getTimeCode(),
            verified: true,
            ref: `REC-${Math.floor(Math.random() * 900) + 100}`,
            response: pendingResult
          };
          
          // NOTE: Header metrics are now INDEPENDENT of chat responses.
          // They are fetched via /quant/deepscan on mount and should NOT be overwritten by chat.
          // This prevents chat responses with incomplete data from corrupting the header display.
          
          setChatHistory(prev => [
            ...prev.filter(m => !m.isLoading),
            responseMsg
          ]);
          
          pendingResult = null;
          if (displayInterval) {
            clearInterval(displayInterval);
            displayInterval = null;
          }
          setActiveAgent(null);
          setIsProcessing(false);
        }
      }, LOG_DISPLAY_INTERVAL);
    };

    try {
      // Use SDUI endpoint for structured widget response
      const response = await fetch('http://127.0.0.1:8000/agents/sdui/analyze', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer dev-token'
        },
        body: JSON.stringify({ query: input })
      });

      if (!response.ok) {
        throw new Error(`API Error: ${response.status} ${response.statusText}`);
      }

      // SDUI returns JSON response, not NDJSON stream
      const sduiResponse = await response.json();
      
      // Clear the loading message and show widget response
      if (displayInterval) {
        clearInterval(displayInterval);
        displayInterval = null;
      }
      
      // Store SDUI response for widget rendering
      const responseMsg: ChatMessage = {
        id: Date.now() + 2,
        role: 'strategist',
        content: '', // Widgets will be rendered separately
        timestamp: getTimeCode(),
        verified: true,
        ref: `REC-${Math.floor(Math.random() * 900) + 100}`,
        sduiResponse: sduiResponse, // Store WidgetResponse for rendering
      };
      
      setChatHistory(prev => [
        ...prev.filter(m => !m.isLoading),
        responseMsg
      ]);
      
      setActiveAgent(null);
      setIsProcessing(false);

    } catch (error) {
      console.error("Analysis failed", error);
      if (displayInterval) {
        clearInterval(displayInterval);
      }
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

  return (
    <div className={`flex h-screen w-full ${THEME.bg} text-black font-sans overflow-hidden selection:bg-[#EEEEEE]`}>
      
      {/* 1. LEFT NAVIGATION (Architectural Column) */}
      <div className={`w-[80px] flex flex-col items-center py-6 border-r ${THEME.line} bg-white z-30 shrink-0`}>
        <div className="w-10 h-10 bg-black text-white flex items-center justify-center font-serif font-bold text-xl mb-16">V</div>
        
        <nav className="flex flex-col gap-2 w-full items-center flex-1">
          <NavIcon icon={LayoutGrid} active label="Dashboard" />
          <NavIcon icon={Database} label="Ledger" />
          <NavIcon icon={Layers} label="Reports" />
        </nav>
        
        <div className="mt-auto pb-8 opacity-40 hover:opacity-100 transition-opacity cursor-pointer">
          <Menu size={20} strokeWidth={1.5} />
        </div>
      </div>

      {/* 2. MAIN CANVAS */}
      <div className="flex-1 flex flex-col relative bg-white">
        
        {/* HEADER: MARKET INTELLIGENCE STRIP */}
        <div className={`h-20 border-b ${THEME.line} flex items-stretch bg-white z-20`}>
          
          {/* Section A: Brand Identity */}
          <div className={`w-[220px] flex flex-col justify-center px-6 border-r ${THEME.line}`}>
            <div className="flex items-center gap-2 mb-1">
              <div className={`w-1.5 h-1.5 rounded-full ${isProcessing ? 'bg-amber-500 animate-pulse' : 'bg-emerald-500'}`}></div>
              <span className="text-[9px] font-mono font-medium text-[#888] tracking-[0.15em] uppercase">
                {isProcessing ? 'Processing' : 'System Ready'}
              </span>
            </div>
            <span className="font-serif text-xl font-medium tracking-tight text-black">Sovereign Counsel</span>
          </div>

          {/* Section B: MARKET INTELLIGENCE - Real yfinance Data */}
          <div className={`flex-[1.2] flex items-stretch border-r ${THEME.line} bg-[#FAFAFA]`}>
            {marketLoading ? (
              <div className="flex-1 flex items-center justify-center">
                <span className="text-[9px] font-mono text-[#888] animate-pulse">Loading market data...</span>
              </div>
            ) : marketData ? (
              <>
                {/* FX Rates */}
                {marketData.fx_rates.map((m, i) => (
                  <div key={`fx-${i}`} className="flex-1 flex flex-col justify-center px-4 border-r border-[#F0F0F0] group hover:bg-[#F5F5F5] transition-colors cursor-default">
                    <div className="flex justify-between items-center mb-1">
                      <span className="text-[9px] font-mono font-bold tracking-[0.1em] uppercase text-[#888]">{m.label}</span>
                      {m.trend === 'up' 
                        ? <TrendingUp size={10} className="text-emerald-600" /> 
                        : <TrendingDown size={10} className="text-red-600" />
                      }
                    </div>
                    <div className="flex flex-col">
                      <span className="text-sm font-medium text-black tabular-nums">{m.price?.toFixed(4) ?? '—'}</span>
                      <span className={`text-[9px] font-mono ${m.trend === 'up' ? 'text-emerald-700' : 'text-red-700'}`}>
                        {m.change_percent !== null ? `${m.change_percent >= 0 ? '+' : ''}${m.change_percent.toFixed(2)}%` : '—'}
                      </span>
                    </div>
                  </div>
                ))}
                {/* Indices */}
                {marketData.indices.map((m, i) => (
                  <div key={`idx-${i}`} className="flex-1 flex flex-col justify-center px-4 border-r border-[#F0F0F0] group hover:bg-[#F5F5F5] transition-colors cursor-default">
                    <div className="flex justify-between items-center mb-1">
                      <span className="text-[9px] font-mono font-bold tracking-[0.1em] uppercase text-[#888]">{m.label}</span>
                      {m.trend === 'up' 
                        ? <TrendingUp size={10} className="text-emerald-600" /> 
                        : <TrendingDown size={10} className="text-red-600" />
                      }
                    </div>
                    <div className="flex flex-col">
                      <span className="text-sm font-medium text-black tabular-nums">{m.price?.toLocaleString(undefined, { maximumFractionDigits: 2 }) ?? '—'}</span>
                      <span className={`text-[9px] font-mono ${m.trend === 'up' ? 'text-emerald-700' : 'text-red-700'}`}>
                        {m.change_percent !== null ? `${m.change_percent >= 0 ? '+' : ''}${m.change_percent.toFixed(2)}%` : '—'}
                      </span>
                    </div>
                  </div>
                ))}
                {/* Crypto - only first one */}
                {marketData.crypto.slice(0, 1).map((m, i) => (
                  <div key={`crypto-${i}`} className="flex-1 flex flex-col justify-center px-4 last:border-none group hover:bg-[#F5F5F5] transition-colors cursor-default">
                    <div className="flex justify-between items-center mb-1">
                      <span className="text-[9px] font-mono font-bold tracking-[0.1em] uppercase text-[#888]">{m.label}</span>
                      {m.trend === 'up' 
                        ? <TrendingUp size={10} className="text-emerald-600" /> 
                        : <TrendingDown size={10} className="text-red-600" />
                      }
                    </div>
                    <div className="flex flex-col">
                      <span className="text-sm font-medium text-black tabular-nums">{m.price?.toLocaleString(undefined, { maximumFractionDigits: 0 }) ?? '—'}</span>
                      <span className={`text-[9px] font-mono ${m.trend === 'up' ? 'text-emerald-700' : 'text-red-700'}`}>
                        {m.change_percent !== null ? `${m.change_percent >= 0 ? '+' : ''}${m.change_percent.toFixed(2)}%` : '—'}
                      </span>
                    </div>
                  </div>
                ))}
              </>
            ) : (
              <div className="flex-1 flex items-center justify-center">
                <span className="text-[9px] font-mono text-[#888]">Market data unavailable</span>
              </div>
            )}
          </div>
          
          {/* Section C: Internal Metrics (NAV & Runway) - Real Data */}
          <div className="flex-1 flex items-stretch">
            {/* NET ASSET VALUE */}
            <div className={`flex-1 flex flex-col justify-center px-6 border-r ${THEME.line}`}>
              <div className="flex justify-between items-center mb-1">
                <span className="text-[10px] font-mono font-bold text-[#888] tracking-[0.15em] uppercase">NET ASSET VALUE</span>
              </div>
              <div className="flex items-baseline gap-2">
                <span className="text-xl font-serif text-black tracking-tight tabular-nums">
                  {netAssetValue !== null ? `HK$ ${netAssetValue.toLocaleString()}` : '— —'}
                </span>
              </div>
            </div>
            
            {/* LIQUIDITY RUNWAY */}
            <div className={`flex-1 flex flex-col justify-center px-6 border-r ${THEME.line}`}>
              <div className="flex justify-between items-center mb-1">
                <span className="text-[10px] font-mono font-bold text-[#888] tracking-[0.15em] uppercase">RUNWAY</span>
              </div>
              <div className="flex items-baseline gap-2">
                <span className="text-xl font-serif text-black tracking-tight tabular-nums">
                  {liquidityRunway !== null ? formatRunway(liquidityRunway) : '— —'}
                </span>
                {liquidityRunway !== null && <span className="text-[10px] font-mono font-medium text-[#888]">MONTHS</span>}
              </div>
            </div>

            {/* Active Agent Indicator */}
            <div className={`w-[140px] flex flex-col justify-center px-4 ${isProcessing ? 'bg-[#FFFDF5]' : ''}`}>
              <div className="flex items-center gap-2 mb-1">
                <Activity size={10} className={isProcessing ? 'text-amber-600 animate-pulse' : 'text-[#888]'} />
                <span className="text-[9px] font-mono font-bold text-[#888] tracking-[0.1em] uppercase">AGENT</span>
              </div>
              <span className={`text-sm font-mono font-bold uppercase tracking-wide ${isProcessing ? 'text-amber-700' : 'text-[#888]'}`}>
                {activeAgent || 'IDLE'}
              </span>
            </div>
          </div>
        </div>

        {/* 3. CENTER STAGE: THE TRANSCRIPT */}
        <div className="flex-1 overflow-y-auto relative scrollbar-hide">
          {/* Vertical Guide Line */}
          <div className="absolute top-0 bottom-0 left-[220px] w-px bg-[#F5F5F5] pointer-events-none"></div>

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
            
            {/* Spacer */}
            <div className="h-40"></div>
          </div>
        </div>

        {/* 4. THE INPUT: FLOATING PRECISION */}
        <div className="absolute bottom-0 left-0 right-0 z-30 pointer-events-none">
          <div className="max-w-4xl mx-auto pb-12 pointer-events-auto px-12">
            <div className="bg-white border border-[#E6E6E6] shadow-[0_12px_40px_-12px_rgba(0,0,0,0.06)] flex items-center transition-all hover:shadow-[0_16px_48px_-12px_rgba(0,0,0,0.1)] hover:border-[#D0D0D0]">
              <div className="w-14 h-14 flex items-center justify-center border-r border-[#E6E6E6] bg-[#FAFAFA] text-[#888]">
                <ChevronRight size={18} strokeWidth={1.5} />
              </div>
              <input 
                className="flex-1 bg-transparent text-lg font-serif text-black placeholder:text-[#BBB] outline-none h-14 px-6"
                placeholder="Issue a directive..."
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSend()}
                disabled={isProcessing}
                autoFocus
              />
              <button 
                onClick={handleSend}
                disabled={isProcessing}
                className="h-14 px-8 bg-black text-white text-[10px] font-bold font-mono uppercase tracking-[0.2em] hover:bg-[#222] transition-colors disabled:bg-[#999] disabled:cursor-not-allowed"
              >
                {isProcessing ? 'Processing' : 'Execute'}
              </button>
            </div>
          </div>
        </div>

      </div>
    </div>
  );
}

