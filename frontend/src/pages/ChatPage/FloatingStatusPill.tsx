import { TrendingUp, TrendingDown } from 'lucide-react';
import type { MarketDataResponse } from '@/shared/api/generated/model';
import { useRef, useState } from 'react';
import GlassSurface from '@/components/ui/GlassSurface';

interface FloatingStatusPillProps {
  isProcessing: boolean;
  activeAgent: string | null;
  marketLoading: boolean;
  marketData: MarketDataResponse | null;
}

/**
 * FLOATING STATUS PILL
 * ---------------------
 * A sleek, hovering capsule that consolidates:
 * - System status indicator
 * - Brand identity
 * - Live market ticker tape
 * 
 * Design: React Bits GlassSurface + Swiss precision
 */
export const FloatingStatusPill = ({
  isProcessing,
  activeAgent,
  marketLoading,
  marketData,
}: FloatingStatusPillProps) => {
  const tickerRef = useRef<HTMLDivElement>(null);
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

  // 动画常量
  const TOTAL_WIDTH = 800;
  const AGENT_WIDTH = 160;
  const GAP = 16;
  const currentTickerWidth = isProcessing ? TOTAL_WIDTH - AGENT_WIDTH - GAP : TOTAL_WIDTH;

  return (
    <div 
      className="fixed top-6 left-1/2 -translate-x-1/2 z-50 pointer-events-none flex items-center gap-4 transition-all duration-700 ease-[cubic-bezier(0.23,1,0.32,1)]"
      style={{ width: `${TOTAL_WIDTH}px` }}
    >
      {/* PART 1: Main Ticker Pill - Using GlassSurface */}
      <div 
        className="transition-all duration-700 ease-[cubic-bezier(0.23,1,0.32,1)]"
        style={{ width: `${currentTickerWidth}px` }}
      >
        <GlassSurface
          width={currentTickerWidth}
          height={56}
          borderRadius={50}
          backgroundOpacity={0.75}
          saturation={0}
          borderWidth={0}
          brightness={50}
          opacity={0.98}
          blur={13}
          displace={2.7}
          distortionScale={-180}
          redOffset={17}
          greenOffset={17}
          blueOffset={20}
          className="pointer-events-auto w-full"
        >
          <div className="flex items-center gap-0 h-full w-full">
            {/* Market Ticker Tape */}
            <div 
              className="flex-1 h-full overflow-hidden relative"
              onMouseEnter={() => setIsPaused(true)}
              onMouseLeave={() => setIsPaused(false)}
            >
              {/* Fade edges - transparent to blend with glass */}
              <div className="absolute left-0 top-0 bottom-0 w-16 bg-gradient-to-r from-white/60 to-transparent z-10 pointer-events-none" />
              <div className="absolute right-0 top-0 bottom-0 w-16 bg-gradient-to-l from-white/60 to-transparent z-10 pointer-events-none" />
              
              {marketLoading ? (
                <div className="h-full flex items-center justify-center gap-3">
                  <div className="flex gap-1.5">
                    <div className="w-1.5 h-1.5 rounded-full bg-[#28374A]/20 animate-bounce [animation-delay:-0.3s]" />
                    <div className="w-1.5 h-1.5 rounded-full bg-[#28374A]/20 animate-bounce [animation-delay:-0.15s]" />
                    <div className="w-1.5 h-1.5 rounded-full bg-[#28374A]/20 animate-bounce" />
                  </div>
                  <span className="text-[11px] font-mono text-[#28374A]/40 tracking-widest uppercase">
                    ESTABLISHING SECURE FEED...
                  </span>
                </div>
              ) : tickerItems.length > 0 ? (
                <div 
                  ref={tickerRef}
                  className="h-full flex items-center animate-ticker"
                  style={{
                    animationPlayState: isPaused ? 'paused' : 'running',
                  }}
                >
                  {[...tickerItems, ...tickerItems].map((item, idx) => (
                    <div 
                      key={`${item.label}-${idx}`}
                      className="flex items-center gap-3 px-6 h-full group cursor-default hover:bg-[#28374A]/[0.02] transition-colors"
                    >
                      <span className="text-[11px] font-mono font-bold text-[#28374A]/40 tracking-widest uppercase whitespace-nowrap">
                        {item.label}
                      </span>
                      <span className="text-[14px] font-medium text-[#28374A] tabular-nums whitespace-nowrap font-financial">
                        {item.price}
                      </span>
                      <span 
                        className={`
                          flex items-center gap-1 text-[11px] font-mono tabular-nums whitespace-nowrap font-medium
                          ${item.trend === 'up' 
                            ? 'text-emerald-600' 
                            : 'text-rose-600'
                          }
                        `}
                      >
                        {item.trend === 'up' 
                          ? <TrendingUp size={11} strokeWidth={2.5} /> 
                          : <TrendingDown size={11} strokeWidth={2.5} />
                        }
                        {item.change}
                      </span>
                      <div className="w-[1px] h-4 bg-[#28374A]/10 ml-3" />
                    </div>
                  ))}
                </div>
              ) : (
                <div className="h-full flex items-center justify-center">
                  <span className="text-[11px] font-mono text-[#28374A]/30 tracking-widest uppercase">
                    MARKET FEED OFFLINE
                  </span>
                </div>
              )}
            </div>
          </div>
        </GlassSurface>
      </div>

      {/* PART 2: Liquid Glass Agent Status Button */}
      <div 
        className="transition-all duration-700 ease-[cubic-bezier(0.23,1,0.32,1)] rounded-full"
        style={{ 
          width: isProcessing ? `${AGENT_WIDTH}px` : '0px',
          opacity: isProcessing ? 1 : 0,
          transform: isProcessing ? 'translateX(0)' : 'translateX(20px)',
          pointerEvents: isProcessing ? 'auto' : 'none'
        }}
      >
        <GlassSurface
          width={AGENT_WIDTH}
          height={56}
          borderRadius={50}
          backgroundOpacity={0}
          saturation={0}
          borderWidth={0}
          brightness={50}
          opacity={0.98}
          blur={13}
          displace={2.7}
          distortionScale={-180}
          redOffset={17}
          greenOffset={17}
          blueOffset={20}
          className="cursor-default"
        >
          <div className="flex items-center justify-center gap-4 px-6 h-full w-full">
            {/* Breathing LED Dot */}
            <div className="w-2.5 h-2.5 rounded-full liquid-glass-dot active shrink-0" />
            
            {/* Status Text Group */}
            <div className="flex flex-col justify-center min-w-0">
              <span className="status-value truncate text-center">
                {activeAgent || 'Analyzing'}
              </span>
            </div>
          </div>
        </GlassSurface>
      </div>
    </div>
  );
};

export default FloatingStatusPill;
