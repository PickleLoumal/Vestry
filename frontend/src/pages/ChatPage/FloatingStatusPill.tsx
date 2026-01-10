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

// Map backend agent names to display names
const normalizeAgentName = (agent: string | null): string => {
  if (!agent) return 'Analyzing';
  const lower = agent.toLowerCase();
  // Map "system" to "Orchestrator" for display
  if (lower === 'system') return 'Orchestrator';
  // Capitalize first letter
  return agent.charAt(0).toUpperCase() + agent.slice(1).toLowerCase();
};

// Agent color mapping - dot colors (bg + glow) - LOW SATURATION palette
const getAgentDotStyle = (agent: string | null): React.CSSProperties => {
  const agentLower = normalizeAgentName(agent).toLowerCase();
  
  // Desaturated, muted color palette for elegant, understated appearance
  const colorMap: Record<string, { color: string; glowMin: string; glowMax: string }> = {
    orchestrator: { 
      color: '#8b9298', 
      glowMin: 'rgba(139, 146, 152, 0.3)', 
      glowMax: 'rgba(139, 146, 152, 0.5)' 
    }, // Muted slate
    scout: { 
      color: '#7a9bb8', 
      glowMin: 'rgba(122, 155, 184, 0.3)', 
      glowMax: 'rgba(122, 155, 184, 0.5)' 
    }, // Dusty blue
    strategist: { 
      color: '#7aaa9c', 
      glowMin: 'rgba(122, 170, 156, 0.3)', 
      glowMax: 'rgba(122, 170, 156, 0.5)' 
    }, // Sage green
    quant: { 
      color: '#c4a882', 
      glowMin: 'rgba(196, 168, 130, 0.3)', 
      glowMax: 'rgba(196, 168, 130, 0.5)' 
    }, // Warm sand
    guardian: { 
      color: '#a89bb8', 
      glowMin: 'rgba(168, 155, 184, 0.3)', 
      glowMax: 'rgba(168, 155, 184, 0.5)' 
    }, // Dusty lavender
  };

  // Default to Slate (Orchestrator) if unknown
  const colors = colorMap[agentLower] || colorMap.orchestrator;
  
  return {
    '--agent-color': colors.color,
    '--agent-glow-active-min': colors.glowMin,
    '--agent-glow-active-max': colors.glowMax,
  } as React.CSSProperties;
};

/**
 * FLOATING STATUS PILL
 * ---------------------
 * A sleek, hovering capsule that consolidates:
 * - Agent status indicator (breathing LED, color-coded by role)
 * - Brand identity
 * - Live market ticker tape
 * 
 * LED Colors by Agent:
 * - Orchestrator: Slate
 * - Scout: Blue
 * - Strategist: Emerald
 * - Quant: Amber
 * - Guardian: Purple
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
  const TOTAL_WIDTH = 1000;
  const AGENT_WIDTH = 180; // Increased to fit longer agent names like "Strategist"
  const GAP = 16;
  const currentTickerWidth = isProcessing ? TOTAL_WIDTH - AGENT_WIDTH - GAP : TOTAL_WIDTH;

  return (
    <div className="fixed top-6 left-20 right-[320px] z-50 pointer-events-none">
      <div 
        className="mx-auto flex items-center gap-4 transition-all duration-700 ease-[cubic-bezier(0.23,1,0.32,1)]"
        style={{ width: `${TOTAL_WIDTH}px` }}
      >
      {/* PART 1: Main Ticker Pill - Using GlassSurface */}
      <div 
        className="transition-all duration-[1200ms] ease-[cubic-bezier(0.23,1,0.32,1)]"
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
        className="transition-all duration-[1200ms] ease-[cubic-bezier(0.23,1,0.32,1)] rounded-full"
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
          className="cursor-default"
        >
          <div className="flex items-center justify-center gap-4 px-6 h-full w-full">
            {/* Breathing LED Dot - Color changes by agent */}
            <div 
              className="w-2.5 h-2.5 rounded-full liquid-glass-dot active shrink-0" 
              style={getAgentDotStyle(activeAgent)}
            />
            
            {/* Status Text Group */}
            <div className="flex flex-col justify-center">
              <span className="status-value text-center whitespace-nowrap">
                {normalizeAgentName(activeAgent)}
              </span>
            </div>
          </div>
        </GlassSurface>
      </div>
      </div>
    </div>
  );
};

export default FloatingStatusPill;
