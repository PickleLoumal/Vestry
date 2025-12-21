import { TrendingUp, TrendingDown } from 'lucide-react';
import type { MarketDataResponse } from '@/shared/api/generated/model';
import { THEME } from './constants';

interface MarketIntelligenceStripProps {
  isProcessing: boolean;
  activeAgent: string | null;
  marketLoading: boolean;
  marketData: MarketDataResponse | null;
}

export const MarketIntelligenceStrip = ({ 
  isProcessing, 
  activeAgent, 
  marketLoading, 
  marketData 
}: MarketIntelligenceStripProps) => {
  return (
    <div className={`h-20 border-b ${THEME.line} flex items-stretch bg-white z-20`}>
      
      {/* Section A: Brand Identity */}
      <div className={`w-[220px] flex flex-col justify-center px-6 border-r ${THEME.line} shrink-0`}>
        <div className="flex items-center gap-2 mb-1">
          <div className={`w-1.5 h-1.5 rounded-full ${isProcessing ? 'bg-amber-500 animate-pulse' : 'bg-emerald-500'}`}></div>
          <span className="text-[9px] font-mono font-medium text-[#28374A]/40 tracking-[0.15em] uppercase">
            {isProcessing ? 'Processing' : 'System Ready'}
          </span>
        </div>
        <span className="font-serif text-xl font-medium tracking-tight text-[#28374A]">Sovereign Counsel</span>
      </div>

      {/* Section B: UNIFIED MARKET INTELLIGENCE STRIP */}
      <div className={`flex-1 flex items-stretch border-r ${THEME.line} bg-[#FDFBF7] overflow-hidden`}>
        {marketLoading ? (
          <div className="flex-1 flex items-center justify-center bg-[#FDFBF7]">
            <div className="flex items-center gap-3">
              <div className="w-1 h-1 rounded-full bg-[#28374A] animate-bounce [animation-delay:-0.3s]"></div>
              <div className="w-1 h-1 rounded-full bg-[#28374A] animate-bounce [animation-delay:-0.15s]"></div>
              <div className="w-1 h-1 rounded-full bg-[#28374A] animate-bounce"></div>
              <span className="text-[10px] font-mono text-[#28374A]/30 tracking-widest uppercase ml-2">Synchronizing Market Intelligence...</span>
            </div>
          </div>
        ) : marketData ? (
          <div className="flex-1 flex items-stretch divide-x divide-[#D3C7AD]/30">
            {/* FX Rates */}
            {marketData.fx_rates.map((m, i) => (
              <div key={`fx-${i}`} className="flex-1 min-w-[110px] flex flex-col justify-center px-4 group hover:bg-[#F0EBE0] transition-colors cursor-default">
                <div className="flex justify-between items-center mb-1">
                  <span className="text-[9px] font-mono font-bold tracking-[0.1em] uppercase text-[#28374A]/40 whitespace-nowrap">{m.label}</span>
                  {m.trend === 'up' 
                    ? <TrendingUp size={10} className="text-emerald-600" /> 
                    : <TrendingDown size={10} className="text-red-600" />
                  }
                </div>
                <div className="flex flex-col">
                  <span className="text-sm font-medium text-[#28374A] tabular-nums">{m.price?.toFixed(4) ?? '—'}</span>
                  <span className={`text-[9px] font-mono ${m.trend === 'up' ? 'text-emerald-700' : 'text-red-700'}`}>
                    {m.change_percent !== null ? `${m.change_percent >= 0 ? '+' : ''}${m.change_percent.toFixed(2)}%` : '—'}
                  </span>
                </div>
              </div>
            ))}

            {/* Indices */}
            {marketData.indices.map((m, i) => (
              <div key={`idx-${i}`} className="flex-1 min-w-[110px] flex flex-col justify-center px-4 group hover:bg-[#F0EBE0] transition-colors cursor-default">
                <div className="flex justify-between items-center mb-1">
                  <span className="text-[9px] font-mono font-bold tracking-[0.1em] uppercase text-[#28374A]/40 whitespace-nowrap">{m.label}</span>
                  {m.trend === 'up' 
                    ? <TrendingUp size={10} className="text-emerald-600" /> 
                    : <TrendingDown size={10} className="text-red-600" />
                  }
                </div>
                <div className="flex flex-col">
                  <span className="text-sm font-medium text-[#28374A] tabular-nums whitespace-nowrap">{m.price?.toLocaleString(undefined, { maximumFractionDigits: 2 }) ?? '—'}</span>
                  <span className={`text-[9px] font-mono ${m.trend === 'up' ? 'text-emerald-700' : 'text-red-700'}`}>
                    {m.change_percent !== null ? `${m.change_percent >= 0 ? '+' : ''}${m.change_percent.toFixed(2)}%` : '—'}
                  </span>
                </div>
              </div>
            ))}

            {/* Crypto */}
            {marketData.crypto.map((m, i) => (
              <div key={`crypto-${i}`} className="flex-1 min-w-[110px] flex flex-col justify-center px-4 group hover:bg-[#F0EBE0] transition-colors cursor-default">
                <div className="flex justify-between items-center mb-1">
                  <span className="text-[9px] font-mono font-bold tracking-[0.1em] uppercase text-[#28374A]/40 whitespace-nowrap">{m.label}</span>
                  {m.trend === 'up' 
                    ? <TrendingUp size={10} className="text-emerald-600" /> 
                    : <TrendingDown size={10} className="text-red-600" />
                  }
                </div>
                <div className="flex flex-col">
                  <span className="text-sm font-medium text-[#28374A] tabular-nums whitespace-nowrap">{m.price?.toLocaleString(undefined, { maximumFractionDigits: 0 }) ?? '—'}</span>
                  <span className={`text-[9px] font-mono ${m.trend === 'up' ? 'text-emerald-700' : 'text-red-700'}`}>
                    {m.change_percent !== null ? `${m.change_percent >= 0 ? '+' : ''}${m.change_percent.toFixed(2)}%` : '—'}
                  </span>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="flex-1 flex items-center justify-center">
            <span className="text-[9px] font-mono text-[#28374A]/40 uppercase tracking-widest">Market Feed Offline</span>
          </div>
        )}
      </div>
      
      {/* Section C: Agent Status (Fixed Anchor) */}
      <div className="w-[240px] flex flex-col justify-center px-8 shrink-0">
          <div className="flex justify-between items-center mb-1">
          <span className="text-[10px] font-mono font-bold text-[#28374A]/40 tracking-[0.15em] uppercase">Agent Status</span>
          </div>
        <div className="flex items-baseline gap-2 overflow-hidden">
          <span className={`text-xl font-serif tracking-tight uppercase truncate ${isProcessing ? 'text-[#28374A]' : 'text-[#D3C7AD]'}`}>
            {isProcessing ? (activeAgent || 'Processing') : 'Idle'}
            </span>
          {isProcessing && (
            <div className="flex gap-0.5 ml-2 shrink-0">
              <div className="w-1 h-1 rounded-full bg-[#28374A] animate-bounce [animation-delay:-0.3s]"></div>
              <div className="w-1 h-1 rounded-full bg-[#28374A] animate-bounce [animation-delay:-0.15s]"></div>
              <div className="w-1 h-1 rounded-full bg-[#28374A] animate-bounce"></div>
          </div>
          )}
        </div>
          </div>
        </div>
  );
};

