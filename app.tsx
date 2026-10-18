import React, { useState, useEffect, useRef } from 'react';
import { 
  ArrowRight,
  Check,
  Search,
  Lock,
  Zap,
  LayoutGrid,
  Globe,
  Database,
  Layers,
  ChevronRight,
  Menu,
  MoreHorizontal,
  TrendingUp,
  TrendingDown,
  Clock,
  Circle,
  Activity
} from './frontend/src/components/icons/AppIcons';

/**
 * VESTRY TERMINAL v17.5 "THE SWISS INTELLIGENCE"
 * ------------------------------------
 * Design Philosophy: International Typographic Style (Swiss Style).
 * - Grid: Visible, strict, mathematical.
 * - Header: Integrated Market Intelligence without clutter.
 * - Typography: High contrast Serif (Value) vs Mono (Label).
 */

// --- TOKENS ---
const THEME = {
  bg: 'bg-[#FFFFFF]', // Absolute White
  ink: 'text-[#000000]', // Absolute Black
  secondary: 'text-[#666666]', // Neutral Gray
  line: 'border-[#E6E6E6]', // Structural Border
  accent: 'text-[#000000]', 
};

// --- MARKET DATA (NEW) ---
const MARKET_INDICES = [
  { label: 'S&P 500', value: '4,783.45', delta: '+0.45%', trend: 'up' },
  { label: 'VIX', value: '12.45', delta: '-1.20%', trend: 'down', alert: false },
  { label: 'BTC/USD', value: '64,230', delta: '+2.1%', trend: 'up' },
  { label: 'US 10Y', value: '4.215%', delta: '+0.05', trend: 'up', alert: true },
];

const METRICS = [
  { label: 'NET ASSET VALUE', value: '2,450,800.00', unit: 'USD', trend: '+1.24%' },
  { label: 'LIQUIDITY RUNWAY', value: '18.5', unit: 'MONTHS', trend: 'STABLE' },
];

export default function App() {
  const [input, setInput] = useState('');
  const [isProcessing, setIsProcessing] = useState(false);
  const [inflationRate, setInflationRate] = useState(4.0);
  
  const [chatHistory, setChatHistory] = useState([
    {
      id: 1,
      role: 'strategist',
      content: "Morning briefing. Asian markets closed mixed. Your portfolio beta remains hedged (0.85). \n\nPending: A liquidity event is projected for Q4.",
      timestamp: '08:01:23',
      verified: true,
      ref: 'MEMO-294'
    }
  ]);
  
  const messagesEndRef = useRef(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatHistory, isProcessing]);

  const handleSend = async () => {
    if (!input.trim()) return;
    
    const timeCode = new Date().toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute:'2-digit' });
    const userMsg = { id: Date.now(), role: 'user', content: input, timestamp: timeCode };
    
    setChatHistory(prev => [...prev, userMsg]);
    setInput('');
    setIsProcessing(true);
    
    await new Promise(r => setTimeout(r, 1200));

    const responseMsg = {
      id: Date.now() + 1,
      role: 'strategist',
      content: "Analysis complete. Purchasing the asset at 4.0% inflation compresses liquidity below safety thresholds. Recommendation: HOLD.",
      timestamp: new Date().toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute:'2-digit' }),
      verified: true,
      ref: 'REC-892',
      widget: {
        type: 'slider',
        title: 'INFLATION SENSITIVITY',
        min: 2.0, max: 8.0, val: 4.0
      }
    };
    
    setChatHistory(prev => [...prev, responseMsg]);
    setIsProcessing(false);
  };

  return (
    <div className={`flex h-screen w-full ${THEME.bg} text-black font-sans overflow-hidden selection:bg-[#EEEEEE]`}>
      
      {/* 1. LEFT NAVIGATION (Architectural Column) */}
      <div className={`w-[80px] flex flex-col items-center py-6 border-r ${THEME.line} bg-white z-30 shrink-0`}>
         <div className="w-10 h-10 bg-black text-white flex items-center justify-center font-serif font-bold text-xl mb-16">V</div>
         <nav className="flex flex-col gap-8 w-full items-center flex-1">
            <NavIcon icon={<LayoutGrid size={20} strokeWidth={1.5} />} active />
            <NavIcon icon={<Globe size={20} strokeWidth={1.5} />} />
            <NavIcon icon={<Database size={20} strokeWidth={1.5} />} />
            <NavIcon icon={<Layers size={20} strokeWidth={1.5} />} />
         </nav>
         <div className="mt-auto pb-8 opacity-40 hover:opacity-100 transition-opacity cursor-pointer">
            <Menu size={20} strokeWidth={1.5} />
         </div>
      </div>

      {/* 2. MAIN CANVAS */}
      <div className="flex-1 flex flex-col relative bg-white">
        
        {/* HEADER: THE DATA STRIP (Enhanced with Market Intelligence) */}
        <div className={`h-24 border-b ${THEME.line} flex items-stretch bg-white z-20`}>
           
           {/* Section A: Brand Identity */}
           <div className={`w-[260px] flex flex-col justify-center px-8 border-r ${THEME.line}`}>
              <div className="flex items-center gap-2 mb-2">
                 <div className="w-1.5 h-1.5 rounded-full bg-[#000] animate-pulse"></div>
                 <span className="text-[10px] font-mono font-medium text-[#888] tracking-[0.2em] uppercase">Private Office</span>
              </div>
              <span className="font-serif text-2xl font-medium tracking-tight text-black">Sovereign Counsel</span>
           </div>

           {/* Section B: MARKET INTELLIGENCE (New) */}
           <div className={`flex-[1.2] flex items-stretch border-r ${THEME.line} bg-white`}>
              {MARKET_INDICES.map((m, i) => (
                 <div key={i} className="flex-1 flex flex-col justify-center px-6 border-r border-[#F0F0F0] last:border-none group hover:bg-[#F5F5F5] transition-colors cursor-default">
                    <div className="flex justify-between items-center mb-1">
                       <span className={`text-[9px] font-mono font-bold tracking-[0.15em] uppercase ${m.alert ? 'text-red-600' : 'text-[#888]'}`}>{m.label}</span>
                       {m.trend === 'up' 
                          ? <TrendingUp size={10} className="text-[#000]" /> 
                          : <TrendingDown size={10} className="text-[#000]" />
                       }
                    </div>
                    <div className="flex flex-col">
                       <span className="text-sm font-medium text-black tabular-nums">{m.value}</span>
                       <span className={`text-[9px] font-mono ${m.trend === 'up' ? 'text-emerald-700' : 'text-red-700'}`}>{m.delta}</span>
                    </div>
                 </div>
              ))}
           </div>
           
           {/* Section C: Internal Metrics (NAV & Runway) */}
           <div className="flex-1 flex items-stretch">
              {METRICS.map((m, i) => (
                 <div key={i} className={`flex-1 flex flex-col justify-center px-8 border-r ${THEME.line} last:border-none`}>
                    <div className="flex justify-between items-center mb-1">
                       <span className="text-[10px] font-mono font-bold text-[#888] tracking-[0.15em] uppercase">{m.label}</span>
                       <span className="text-[10px] font-mono font-bold text-black bg-[#F5F5F5] px-1.5 py-0.5">{m.trend}</span>
                    </div>
                    <div className="flex items-baseline gap-2">
                       <span className="text-3xl font-serif text-black tracking-tight">{m.value}</span>
                       <span className="text-[10px] font-mono font-medium text-[#888]">{m.unit}</span>
                    </div>
                 </div>
              ))}
           </div>
        </div>

        {/* 3. CENTER STAGE: THE TRANSCRIPT */}
        <div className="flex-1 overflow-y-auto relative scrollbar-hide">
           {/* Vertical Guide Line */}
           <div className="absolute top-0 bottom-0 left-[260px] w-px bg-[#F5F5F5] pointer-events-none"></div>

           <div className="max-w-5xl mx-auto px-12 py-20 min-h-full flex flex-col justify-end">
              
              {/* Messages */}
              <div className="space-y-20">
                 {chatHistory.map((msg) => (
                    <TranscriptRow 
                       key={msg.id} 
                       msg={msg} 
                       inflationRate={inflationRate} 
                       setInflationRate={setInflationRate} 
                    />
                 ))}
              </div>

              {/* Processing State */}
              {isProcessing && (
                 <div className="mt-20 ml-[100px] flex items-center gap-4 animate-fade-in">
                    <div className="w-px h-8 bg-black"></div>
                    <div className="flex flex-col gap-1">
                       <span className="text-[10px] font-mono text-black tracking-[0.2em] uppercase">Processing</span>
                       <span className="text-[9px] font-mono text-[#999] tracking-wider">SECURE ENCLAVE COMPUTING...</span>
                    </div>
                 </div>
              )}
              <div ref={messagesEndRef} />
              
              {/* Spacer */}
              <div className="h-48"></div>
           </div>
        </div>

        {/* 4. THE INPUT: FLOATING PRECISION */}
        <div className="absolute bottom-0 left-0 right-0 z-30 pointer-events-none">
           <div className="max-w-4xl mx-auto pb-16 pointer-events-auto px-12">
              <div className="bg-white border border-[#E6E6E6] shadow-[0_12px_40px_-12px_rgba(0,0,0,0.06)] flex items-center transition-all hover:shadow-[0_16px_48px_-12px_rgba(0,0,0,0.1)] hover:border-[#D0D0D0]">
                 <div className="w-16 h-16 flex items-center justify-center border-r border-[#E6E6E6] bg-white text-[#888]">
                    <ChevronRight size={20} strokeWidth={1.5} />
                 </div>
                 <input 
                    className="flex-1 bg-transparent text-xl font-serif text-black placeholder:text-[#BBB] outline-none h-16 px-8"
                    placeholder="Issue a directive..."
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && handleSend()}
                    autoFocus
                 />
                 <button 
                    onClick={handleSend}
                    className="h-16 px-10 bg-black text-white text-[10px] font-bold font-mono uppercase tracking-[0.2em] hover:bg-[#222] transition-colors"
                 >
                    Execute
                 </button>
              </div>
           </div>
        </div>

      </div>
    </div>
  );
}

// --- SUB COMPONENTS ---

const NavIcon = ({ icon, active }) => (
  <div className={`
    p-3 cursor-pointer transition-all duration-300 rounded-none border-l-2
    ${active ? 'text-black border-black pl-4' : 'text-[#999] border-transparent hover:text-black hover:pl-4'}
  `}>
     {icon}
  </div>
);

const TranscriptRow = ({ msg, inflationRate, setInflationRate }) => {
  const isUser = msg.role === 'user';
  
  if (isUser) {
     return (
        <div className="flex flex-col items-end opacity-100 animate-slide-up pl-20">
           <div className="flex items-center gap-4 mb-4">
              <span className="text-[10px] font-mono text-black">{msg.timestamp}</span>
              <div className="h-px w-6 bg-black"></div>
              <span className="text-[10px] font-bold text-black uppercase tracking-[0.2em] font-sans">Principal</span>
           </div>
           <div className="text-3xl font-serif italic text-black leading-tight text-right">
              "{msg.content}"
           </div>
        </div>
     )
  }

  return (
    <div className="flex gap-12 animate-slide-up pr-20">
       {/* Metadata Column */}
       <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1">
          <span className="text-[10px] font-bold text-black uppercase tracking-[0.2em] font-sans">Strategist</span>
          <span className="text-[10px] font-mono text-[#888]">{msg.timestamp}</span>
          <span className="text-[9px] font-mono text-[#AAA] uppercase tracking-widest mt-2 border border-[#E6E6E6] px-1 py-px">REF: {msg.ref}</span>
       </div>

       {/* Content Column */}
       <div className="flex-1 border-l border-[#E6E6E6] pl-10 py-1">
          <div className="text-lg leading-8 text-[#111] font-serif whitespace-pre-wrap">
             {msg.content}
          </div>

          {/* Widget Area - Swiss Style */}
          {msg.widget && (
             <div className="mt-10 border border-[#E6E6E6] bg-white p-8 max-w-lg">
                <div className="flex justify-between items-center mb-8">
                   <div className="flex items-center gap-3">
                      <Zap size={14} className="text-[#666]" />
                      <span className="text-[10px] font-bold uppercase tracking-[0.25em] text-[#666] font-sans">{msg.widget.title}</span>
                   </div>
                   <div className="flex items-center gap-2">
                      <span className="text-[10px] font-mono text-[#888]">ADJ</span>
                      <span className="text-sm font-mono font-bold text-black bg-white border border-[#E6E6E6] px-2 py-0.5">
                         {inflationRate.toFixed(1)}%
                      </span>
                   </div>
                </div>
                
                <input 
                   type="range" min={msg.widget.min} max={msg.widget.max} step={0.1}
                   value={inflationRate} onChange={(e) => setInflationRate(parseFloat(e.target.value))}
                   className="w-full h-0.5 bg-[#CCC] appearance-none cursor-pointer accent-black rounded-none"
                />
                
                <div className="flex justify-between mt-4 font-mono text-[9px] text-[#888] tracking-widest">
                   <span>MIN {msg.widget.min}%</span>
                   <span>MAX {msg.widget.max}%</span>
                </div>
             </div>
          )}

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