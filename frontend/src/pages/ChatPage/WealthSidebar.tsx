import { ShieldCheck } from 'lucide-react';
import { THEME } from './constants';

interface WealthSidebarProps {
  netAssetValue: number | null;
}

export const WealthSidebar = ({ netAssetValue }: WealthSidebarProps) => {
  return (
    <div className={`w-[320px] border-l ${THEME.line} bg-white flex flex-col overflow-y-auto custom-scrollbar z-10`}>
      
      {/* A. Profile Header - Minimalist & Elite */}
      <div className="p-8 border-b border-[#F0EBE0]">
        <div className="flex items-center gap-4">
          <div className="relative">
            <div className="w-12 h-12 bg-[#28374A] rounded-full flex items-center justify-center text-white font-serif text-xl">H</div>
            <div className="absolute -bottom-1 -right-1 w-4 h-4 bg-white rounded-full flex items-center justify-center shadow-sm border border-[#D3C7AD]/30">
              <ShieldCheck size={10} className="text-emerald-600" />
            </div>
          </div>
          <div className="flex flex-col">
            <div className="flex items-center gap-2">
              <span className="text-lg font-serif font-medium text-[#28374A]">Henry</span>
              <span className="text-[8px] font-mono bg-[#F0EBE0] px-1.5 py-0.5 rounded text-[#28374A]/60 tracking-tighter uppercase">Tier 1</span>
            </div>
            <span className="text-[9px] font-mono text-[#28374A]/30 tracking-[0.15em] uppercase">Principal Counsel</span>
          </div>
        </div>
      </div>

      {/* B. Financial Pulse - Conceptually Grouped */}
      <div className="p-8 space-y-12">
        
        {/* Group 1: Capital Structure (Assets & Liabilities) */}
        <div className="space-y-6">
          <div className="flex flex-col gap-1">
            <span className="text-[9px] font-mono text-[#28374A]/30 tracking-[0.2em] uppercase">Total Net Worth</span>
            <div className="text-3xl font-serif text-[#28374A] tracking-tighter tabular-nums leading-tight">
              {netAssetValue !== null ? `HK$ ${netAssetValue.toLocaleString()}` : '— —'}
            </div>
          </div>

          {/* VISUALIZATION: Assets vs Debt Ratio */}
          <div className="space-y-3">
            <div className="w-full h-2 flex rounded-full overflow-hidden bg-[#F0EBE0]">
              <div className="h-full bg-[#28374A]" style={{ width: '75%' }}></div>
              <div className="h-full bg-red-500/20 border-l border-white/50" style={{ width: '25%' }}></div>
            </div>
            <div className="flex justify-between items-start">
              <div className="flex flex-col">
                <div className="flex items-center gap-1.5 mb-1 h-3">
                  <div className="w-1.5 h-1.5 rounded-full bg-[#28374A] shrink-0"></div>
                  <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase leading-none">Total Assets</span>
                </div>
                <span className="text-base font-serif text-[#28374A] tabular-nums">HK$ 5.35M</span>
              </div>
              <div className="flex flex-col items-end text-right">
                <div className="flex items-center gap-1.5 mb-1 h-3">
                  <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase leading-none">Liabilities</span>
                  <div className="w-1.5 h-1.5 rounded-full bg-red-500/20 shrink-0"></div>
                </div>
                <span className="text-base font-serif text-[#28374A]/40 tabular-nums">HK$ 1.24M</span>
              </div>
            </div>
          </div>
        </div>

        {/* Group 2: Cash Flow Efficiency (Velocity) */}
        <div className="pt-8 border-t border-[#F0EBE0] space-y-6">
          <span className="text-[9px] font-mono text-[#28374A]/30 tracking-[0.2em] uppercase block">Cash Flow Velocity</span>
          <div className="grid grid-cols-2 gap-8 relative">
            {/* Vertical separator */}
            <div className="absolute left-1/2 top-0 bottom-0 w-px bg-[#F0EBE0]"></div>
            
            <div className="space-y-1">
              <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase">Monthly Burn</span>
              <div className="text-lg font-serif text-[#28374A] tabular-nums">HK$ 42,500</div>
            </div>
            <div className="space-y-1 pl-4">
              <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase">Savings Rate</span>
              <div className="text-lg font-serif text-[#28374A] tabular-nums">32.5%</div>
            </div>
          </div>
        </div>

        {/* Group 3: Financial Resilience (Sustainability) */}
        <div className="pt-8 border-t border-[#F0EBE0] space-y-6">
          <span className="text-[9px] font-mono text-[#28374A]/30 tracking-[0.2em] uppercase block">Resilience Index</span>
          <div className="grid grid-cols-2 gap-8 relative">
            <div className="absolute left-1/2 top-0 bottom-0 w-px bg-[#F0EBE0]"></div>
            
            <div className="space-y-1">
              <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase">Runway Index</span>
              <div className="text-lg font-serif text-[#28374A] tabular-nums">82.4</div>
            </div>
            <div className="space-y-1 pl-4">
              <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase">Risk Score</span>
              <div className="text-lg font-serif text-emerald-600 tabular-nums">Low Risk</div>
            </div>
          </div>
        </div>

        {/* Allocation Visualization - Unitary Bar Style */}
        <div className="pt-8 border-t border-[#F0EBE0] space-y-6">
          <span className="text-[9px] font-mono text-[#28374A]/30 tracking-[0.2em] uppercase block">Asset Allocation</span>
          <div className="space-y-4">
            <div className="w-full h-1.5 flex rounded-full overflow-hidden bg-[#F0EBE0]">
              <div className="h-full bg-[#28374A]" style={{ width: '45%' }}></div>
              <div className="h-full bg-[#D3C7AD]" style={{ width: '35%' }}></div>
              <div className="h-full bg-[#D3C7AD]/50" style={{ width: '20%' }}></div>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div className="flex flex-col">
                <span className="text-[8px] font-mono text-[#28374A] font-bold">45%</span>
                <span className="text-[7px] font-mono text-[#28374A]/30 uppercase">Cash</span>
              </div>
              <div className="flex flex-col">
                <span className="text-[8px] font-mono text-[#28374A] font-bold">35%</span>
                <span className="text-[7px] font-mono text-[#28374A]/30 uppercase">Invest</span>
              </div>
              <div className="flex flex-col">
                <span className="text-[8px] font-mono text-[#28374A] font-bold">20%</span>
                <span className="text-[7px] font-mono text-[#28374A]/30 uppercase">Fixed</span>
              </div>
            </div>
          </div>
        </div>

        {/* Legal & Security Note */}
        <div className="pt-8 border-t border-[#F0EBE0]">
          <div className="flex items-center gap-2 mb-2 opacity-30">
            <ShieldCheck size={12} className="text-[#28374A]" />
            <span className="text-[8px] font-mono font-bold uppercase tracking-[0.2em]">Guardian V2.1</span>
          </div>
          <p className="text-[9px] leading-relaxed text-[#D3C7AD] font-sans italic">
            Deterministic local analysis engaged. All tactical recommendations are numerically grounded and cross-verified via private ledger protocols.
          </p>
        </div>

      </div>
    </div>
  );
};

