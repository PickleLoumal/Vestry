import { TrendingUp, TrendingDown } from 'lucide-react';
import type { MarketDataResponse } from '@/shared/api/generated/model';
import { useRef, useState } from 'react';

interface MarketIntelligenceStripProps {
  isProcessing: boolean;
  activeAgent: string | null;
  marketLoading: boolean;
  marketData: MarketDataResponse | null;
}

// Map backend agent names to display names
const normalizeAgentName = (agent: string | null): string => {
  if (!agent) return 'IDLE';
  const lower = agent.toLowerCase();
  if (lower === 'system') return 'ORCHESTRATOR';
  return agent.toUpperCase();
};

export const MarketIntelligenceStrip = ({
  isProcessing,
  activeAgent,
  marketLoading,
  marketData,
}: MarketIntelligenceStripProps) => {
  const [isPaused, setIsPaused] = useState(false);

  // Format market items for ticker
  const formatPrice = (price: number | null, decimals: number = 2) => {
    if (price === null) return '—';
    return price.toLocaleString(undefined, { 
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals 
    });
  };

  const formatChange = (change: number | null) => {
    if (change === null) return '—';
    const sign = change >= 0 ? '+' : '';
    return `${sign}${change.toFixed(2)}%`;
  };

  // Combine all market data into a single ticker array
  const tickerItems = marketData ? [
    ...marketData.fx_rates.map(m => ({
      label: m.label,
      price: formatPrice(m.price ?? null, 4),
      change: formatChange(m.change_percent ?? null),
      trend: m.trend,
      type: 'fx' as const
    })),
    ...marketData.indices.map(m => ({
      label: m.label,
      price: formatPrice(m.price ?? null, 2),
      change: formatChange(m.change_percent ?? null),
      trend: m.trend,
      type: 'index' as const
    })),
    ...marketData.crypto.map(m => ({
      label: m.label,
      price: formatPrice(m.price ?? null, 0),
      change: formatChange(m.change_percent ?? null),
      trend: m.trend,
      type: 'crypto' as const
    })),
  ] : [];

  return (
    <div className="w-full h-12 min-h-[48px] bg-white border-b border-zinc-100 flex items-center px-6">
      {/* Left: Agent Status */}
      <div className="flex items-center gap-4 border-r border-zinc-100 pr-6 mr-6 h-full shrink-0 min-w-[200px]">
        <div className="flex items-center gap-2">
          <div className={`w-1.5 h-1.5 rounded-full transition-colors duration-500 ${
            isProcessing ? 'bg-emerald-500 animate-pulse' : 'bg-zinc-300'
          }`} />
          <span className="text-[10px] font-mono font-medium tracking-widest text-zinc-500">
            STATUS:
          </span>
        </div>
        <span className={`text-[10px] font-mono font-bold tracking-widest uppercase transition-colors duration-300 ${
          isProcessing ? 'text-zinc-900' : 'text-zinc-400'
        }`}>
          {isProcessing ? normalizeAgentName(activeAgent) : 'READY'}
        </span>
      </div>

      {/* Right: Market Ticker */}
      <div 
        className="flex-1 h-full overflow-hidden relative flex items-center"
        onMouseEnter={() => setIsPaused(true)}
        onMouseLeave={() => setIsPaused(false)}
      >
        {/* Fade edges */}
        <div className="absolute left-0 top-0 bottom-0 w-8 bg-gradient-to-r from-white to-transparent z-10 pointer-events-none" />
        <div className="absolute right-0 top-0 bottom-0 w-8 bg-gradient-to-l from-white to-transparent z-10 pointer-events-none" />
        
        {marketLoading ? (
          <div className="flex items-center gap-2 opacity-50">
            <div className="w-1 h-1 bg-zinc-400 rounded-full animate-bounce" />
            <div className="w-1 h-1 bg-zinc-400 rounded-full animate-bounce delay-75" />
            <div className="w-1 h-1 bg-zinc-400 rounded-full animate-bounce delay-150" />
          </div>
        ) : tickerItems.length > 0 ? (
          <div 
            className="flex items-center animate-ticker"
            style={{
              animationPlayState: isPaused ? 'paused' : 'running',
            }}
          >
            {[...tickerItems, ...tickerItems].map((item, idx) => (
              <div 
                key={`${item.label}-${idx}`}
                className="flex items-center gap-3 px-6 shrink-0"
              >
                <span className="text-[10px] font-mono font-bold text-zinc-400 tracking-widest uppercase">
                  {item.label}
                </span>
                <span className="text-[11px] font-medium text-zinc-900 tabular-nums font-mono">
                  {item.price}
                </span>
                <span 
                  className={`
                    flex items-center gap-0.5 text-[10px] font-mono tabular-nums font-medium
                    ${item.trend === 'up' 
                      ? 'text-emerald-600' 
                      : 'text-rose-600'
                    }
                  `}
                >
                  {item.trend === 'up' 
                    ? <TrendingUp size={10} strokeWidth={2.5} /> 
                    : <TrendingDown size={10} strokeWidth={2.5} />
                  }
                  {item.change}
                </span>
                <div className="w-px h-3 bg-zinc-100 ml-3" />
              </div>
            ))}
          </div>
        ) : (
          <span className="text-[10px] font-mono text-zinc-300 tracking-widest uppercase">
            MARKET FEED OFFLINE
          </span>
        )}
      </div>
    </div>
  );
};
