import { Badge } from '../common'

export function HeroSection() {
  return (
    <section className="relative min-h-[90vh] flex flex-col justify-center px-6 border-b border-brown-900/5">
      <div className="absolute inset-0 bg-grid-pattern opacity-60 pointer-events-none"></div>
      <div className="max-w-[1600px] mx-auto w-full relative z-10 grid lg:grid-cols-12 gap-16 items-center pt-20">
        
        <div className="lg:col-span-7 animate-fade-in-up">
          <div className="mb-12">
            <Badge>Sovereign Wealth Intelligence</Badge>
          </div>
          <h1 className="text-[5rem] leading-[0.9] md:text-[7rem] lg:text-[9rem] font-serif text-brown-900 tracking-tighter mb-12">
            Wealth,<br/>
            <span className="text-brown-600 italic font-light opacity-90">Decoded.</span>
          </h1>
          <p className="text-xl md:text-3xl text-brown-900/70 max-w-2xl font-sans font-light leading-relaxed mb-16 text-balance border-l border-brown-900/20 pl-8">
            The first AI Family Office for the high-earning individual. <br/>No hallucinations. No hidden fees. Just pure financial logic.
          </p>
          <div className="flex flex-col sm:flex-row gap-8 items-center sm:items-start">
            <button className="px-10 py-5 bg-brown-900 text-paper-light rounded-sm font-mono text-xs tracking-widest uppercase hover:bg-brown-800 transition-all shadow-2xl shadow-brown-900/20 hover:scale-105 duration-500">
              Request Access
            </button>
            <div className="flex items-center gap-4 py-5 text-xs font-mono text-brown-900/50 uppercase tracking-wide">
              <span className="w-2 h-2 bg-green-600 rounded-full animate-pulse shadow-[0_0_8px_rgba(22,163,74,0.4)]"></span>
              System Operational
            </div>
          </div>
        </div>
        
        {/* Hero Visual */}
        <div className="lg:col-span-5 relative lg:h-[600px] flex items-center">
          <div className="w-full aspect-[4/5] bg-paper-light/40 backdrop-blur-md border border-white/30 rounded-sm shadow-2xl shadow-brown-900/5 p-6 relative overflow-hidden transform rotate-1 hover:rotate-0 transition-transform duration-700 ease-out">
            <div className="flex justify-between items-center mb-8 opacity-40 font-mono text-[10px] uppercase tracking-widest">
              <span>Vestry_Core</span>
              <span>v2.4.0</span>
            </div>
            
            <div className="space-y-6">
              <div className="h-32 bg-brown-900/5 rounded-sm border border-brown-900/5 relative overflow-hidden">
                <svg className="absolute bottom-0 left-0 w-full h-full text-brown-900/20" preserveAspectRatio="none">
                  <path d="M0 100 Q 50 50 100 80 T 200 40 T 300 60 T 400 20" fill="none" stroke="currentColor" strokeWidth="1.5" />
                </svg>
              </div>
              
              <div className="font-mono text-[10px] leading-relaxed text-brown-900/60 space-y-2">
                <div className="flex gap-2"><span className="text-brown-900/30">09:41:22</span> <span>&gt; CONNECTING TO SEC EDGAR...</span></div>
                <div className="flex gap-2"><span className="text-brown-900/30">09:41:23</span> <span>&gt; PARSING 10-K [AAPL, MSFT]</span></div>
                <div className="flex gap-2"><span className="text-brown-900/30">09:41:24</span> <span>&gt; DETECTED RSU VESTING SCHEDULE</span></div>
                <div className="flex gap-2"><span className="text-brown-900/30">09:41:25</span> <span className="text-brown-600">&gt; OPTIMIZING TAX LIABILITY...</span></div>
              </div>

              <div className="pt-8 border-t border-brown-900/5 grid grid-cols-2 gap-4">
                <div className="p-3 bg-white/40 border border-white/50 rounded-sm">
                  <div className="text-[9px] uppercase tracking-widest text-brown-900/40 mb-1">Net Worth</div>
                  <div className="text-lg font-serif text-brown-900">$2.4M <span className="text-[10px] text-green-700 font-mono">▲ 12%</span></div>
                </div>
                <div className="p-3 bg-white/40 border border-white/50 rounded-sm">
                  <div className="text-[9px] uppercase tracking-widest text-brown-900/40 mb-1">Risk Score</div>
                  <div className="text-lg font-serif text-brown-900">Low <span className="text-[10px] text-brown-900/40 font-mono">14/100</span></div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}

