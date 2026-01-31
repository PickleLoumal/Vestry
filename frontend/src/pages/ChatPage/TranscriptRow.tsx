import { CheckIcon, ShieldCheckIcon } from '@/components/ui/Icons';
import type { ChatMessage } from './types';
import { formatRunway } from './utils';
import { LayoutRenderer } from '@/components/widgets';
import { SimulationMatrixCard } from '@/components/contracts/SimulationMatrixCard';
import { TextShimmer } from '@/components/core/text-shimmer';
import { motion } from 'framer-motion';

interface TranscriptRowProps {
  msg: ChatMessage;
}

export const TranscriptRow = ({ msg }: TranscriptRowProps) => {
  const isUser = msg.role === 'user';
  
  // User message - Refined Swiss Style
  if (isUser) {
    return (
      <div className="flex gap-8 md:gap-12 group">
        <div className="w-[100px] md:w-[120px] shrink-0 text-right pt-1.5 flex flex-col items-end gap-1">
          <span className="text-[11px] font-medium text-zinc-500">Principal</span>
          <span className="text-[11px] text-zinc-400 tabular-nums">{msg.timestamp}</span>
        </div>
        <div className="flex-1 border-l border-zinc-50 pl-8 md:pl-10 py-1">
          <div className="text-[16px] font-normal leading-relaxed text-zinc-900 whitespace-pre-wrap max-w-4xl">
            {msg.content}
          </div>
        </div>
      </div>
    );
  }

  // System/Loading message - "Fluid Intellect" OpenAI-style implementation
  if (msg.isLoading) {
    const events = msg.streamingEvents ?? [];
    const latestEvent = events.length > 0 ? events[events.length - 1] : null;
    
    return (
      <div className="flex gap-8 md:gap-12 group">
        <div className="w-[100px] md:w-[120px] shrink-0 text-right pt-1.5 flex flex-col items-end gap-1">
          <span className="text-[11px] font-medium text-zinc-500 opacity-70">Thinking</span>
          <span className="text-[11px] text-zinc-400 opacity-70 tabular-nums">{msg.timestamp}</span>
        </div>
        
        <div className="flex-1 relative pl-8 md:pl-10 flex items-center h-10">
          <div className={`absolute left-0 top-1/2 -translate-y-1/2 w-px h-4 bg-zinc-200 transition-colors duration-700 ease-in-out`}></div>
          
          <div className="flex items-center gap-4 overflow-hidden">
            <TextShimmer 
              className='text-[11px] font-medium [--base-color:rgba(24,24,27,0.4)] [--base-gradient-color:#18181b]' 
              duration={2}
            >
              {latestEvent ? latestEvent.message : 'Initiating Analysis…'}
            </TextShimmer>
            
            {latestEvent?.duration_ms && (
              <span className="text-[10px] text-zinc-400 shrink-0 tabular-nums">
                {latestEvent.duration_ms}ms
              </span>
            )}
          </div>
        </div>
      </div>
    );
  }

  // Contract Response - render using specialized contract cards (same layout as SDUI)
  if (msg.contractResponse && msg.responseType === 'simulation_matrix') {
    return (
      <div className="flex gap-8 md:gap-12">
        {/* Left Column: Metadata */}
        <div className="w-[100px] md:w-[120px] shrink-0 text-right pt-1.5 flex flex-col items-end gap-1">
          <span className="text-[11px] font-medium text-zinc-500">Strategist</span>
          <span className="text-[11px] text-zinc-400 tabular-nums">{msg.timestamp}</span>
          {msg.ref && (
            <span className="text-[10px] font-medium text-zinc-500 mt-3 border border-zinc-100 px-1.5 py-0.5 rounded-sm">REF: {msg.ref}</span>
          )}
        </div>
        
        {/* Right Column: Contract Content */}
        <div className="flex-1 border-l border-zinc-50 pl-8 md:pl-10 py-1">
          <div className="max-w-5xl">
            <SimulationMatrixCard {...msg.contractResponse} />
          </div>
          {msg.verified && (
            <div className="mt-10 flex items-center gap-3 group cursor-pointer w-fit opacity-30 hover:opacity-100 transition-all duration-500">
              <div className="w-5 h-5 rounded-full border border-zinc-200 flex items-center justify-center bg-white group-hover:bg-emerald-50 group-hover:border-emerald-100 transition-colors">
                <CheckIcon className="w-3 h-3 text-zinc-400 group-hover:text-emerald-600 transition-colors" strokeWidth={2} />
              </div>
              <span className="text-[11px] font-medium text-zinc-500 group-hover:text-zinc-600">
                Verified by Guardian Protocol
              </span>
            </div>
          )}
        </div>
      </div>
    );
  }

  // SDUI Widget Response - render using LayoutRenderer
  if (msg.sduiResponse?.layout) {
    const metadata = msg.sduiResponse.metadata || {};
    const quantData = (metadata as any)?.quant_data;
    const simulation = quantData?.simulation;
    const riskAssessment = quantData?.risk_assessment;
    const metrics = quantData?.metrics;
    const netWorthData = metrics?.net_worth;
    const survivalRunway = metrics?.survival_runway;
    const financialStructure = netWorthData?.financial_structure;
    
    const hasSimulation = !!simulation;
    const hasMetrics = !!metrics && (!!netWorthData || !!survivalRunway);
    const showImpactCard = hasSimulation || hasMetrics;
    
    const liquidAssetsPre = simulation?.liquid_assets_pre ?? 
                           financialStructure?.liquid_assets ?? 
                           netWorthData?.total_assets ?? 0;
    const liquidAssetsPost = simulation?.liquid_assets_post;
    
    const runwayPre = simulation?.runway_pre_months ?? survivalRunway?.months;
    const runwayPost = simulation?.runway_post_months;
    
    const concentrationRatio = riskAssessment?.concentration_ratio;
    const liquidityCoverage = riskAssessment?.liquidity_coverage_post ?? 
                              financialStructure?.liquidity_coverage_months;
    const recommendation = riskAssessment?.recommendation ?? 
                           simulation?.status ?? 
                           survivalRunway?.status;
    const netWorth = riskAssessment?.net_worth ?? netWorthData?.net_worth;
    
    return (
      <div className="flex gap-8 md:gap-12">
        {/* Left Column: Metadata + Impact Card */}
        <div className="w-[100px] md:w-[120px] shrink-0 text-right pt-1.5 flex flex-col items-end gap-1">
          <span className="text-[11px] font-medium text-zinc-500">Strategist</span>
          <span className="text-[11px] text-zinc-400 tabular-nums">{msg.timestamp}</span>
          {msg.ref && (
            <span className="text-[10px] font-medium text-zinc-500 mt-3 border border-zinc-100 px-1.5 py-0.5 rounded-sm">REF: {msg.ref}</span>
          )}
          
          {showImpactCard && (
            <motion.div 
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.5, delay: 0.2 }}
              className="w-[260px] md:w-[300px] mt-8 text-left"
            >
              <div className="py-6 border-t border-zinc-50">
                {/* Audit Report Header */}
                {(() => {
                  const rec = recommendation || simulation?.status || 'Unknown';
                  const colorMap: Record<string, { dot: string; text: string; bg: string }> = {
                    Approve: { dot: 'bg-emerald-500', text: 'text-emerald-700', bg: 'bg-emerald-50' },
                    Safe: { dot: 'bg-emerald-500', text: 'text-emerald-700', bg: 'bg-emerald-50' },
                    Caution: { dot: 'bg-amber-500', text: 'text-amber-700', bg: 'bg-amber-50' },
                    Warning: { dot: 'bg-amber-500', text: 'text-amber-700', bg: 'bg-amber-50' },
                    Reject: { dot: 'bg-red-500', text: 'text-red-700', bg: 'bg-red-50' },
                    Critical: { dot: 'bg-red-500', text: 'text-red-700', bg: 'bg-red-50' },
                    Bankrupt: { dot: 'bg-red-900', text: 'text-red-900', bg: 'bg-red-100' },
                  };
                  const colors = colorMap[rec] || { dot: 'bg-zinc-400', text: 'text-zinc-600', bg: 'bg-zinc-50' };
                  
                  return (
                    <div className="mb-6 flex items-center justify-between">
                      <span className="text-[11px] font-medium text-zinc-500">Audit Report</span>
                      <div className="flex items-center gap-2">
                        <div className={`w-1.5 h-1.5 rounded-full ${colors.dot}`}></div>
                        <span className={`text-[11px] font-medium ${colors.text}`}>{rec}</span>
                      </div>
                    </div>
                  );
                })()}
                
                {/* Primary Metrics */}
                <div className="space-y-8">
                  <div className="grid grid-cols-2 gap-6">
                    <div>
                      <div className="text-[11px] font-medium text-zinc-500 mb-2">Assets</div>
                      {liquidAssetsPost !== undefined && liquidAssetsPost !== liquidAssetsPre ? (
                        <div className="flex flex-col">
                          <span className="text-xs text-zinc-400 line-through tabular-nums">{(liquidAssetsPre / 1000000).toFixed(2)}M</span>
                          <div className={`text-xl font-medium tabular-nums flex items-center gap-1.5 ${liquidAssetsPost < liquidAssetsPre ? 'text-red-600' : 'text-emerald-600'}`}>
                            {(liquidAssetsPost / 1000000).toFixed(2)}M
                          </div>
                        </div>
                      ) : (
                        <div className="text-xl font-medium text-zinc-900 tabular-nums">
                          {liquidAssetsPre !== 0 ? `${(liquidAssetsPre / 1000000).toFixed(2)}M` : '—'}
                        </div>
                      )}
                    </div>
                    
                    <div>
                      <div className="text-[11px] font-medium text-zinc-500 mb-2">Runway</div>
                      {runwayPost !== undefined && runwayPost !== runwayPre ? (
                        <div className="flex flex-col">
                          <span className="text-xs text-zinc-400 line-through tabular-nums">{formatRunway(runwayPre)}</span>
                          <div className={`text-xl font-medium tabular-nums flex items-center gap-1.5 ${Number(runwayPost) < Number(runwayPre) ? 'text-red-600' : 'text-emerald-600'}`}>
                            {formatRunway(runwayPost)} <span className="text-[11px] opacity-40">MO</span>
                          </div>
                        </div>
                      ) : (
                        <div className="text-xl font-medium text-zinc-900 tabular-nums">
                          {runwayPre !== undefined ? (
                            <>
                              {formatRunway(runwayPre)} <span className="text-[11px] text-zinc-500">MO</span>
                            </>
                          ) : '—'}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Risk Profile Section */}
                  {riskAssessment && (
                    <div className="pt-6 border-t border-zinc-100 space-y-3.5">
                      <div className="flex justify-between items-center">
                        <span className="text-[11px] font-medium text-zinc-500">Concentration</span>
                        <span className={`text-[11px] font-medium tabular-nums ${
                          concentrationRatio && concentrationRatio > 0.5 ? 'text-red-600' : 
                          concentrationRatio && concentrationRatio > 0.2 ? 'text-amber-600' : 'text-zinc-900'
                        }`}>
                          {concentrationRatio ? `${(concentrationRatio * 100).toFixed(1)}%` : '0.0%'}
                        </span>
                      </div>

                      <div className="flex justify-between items-center">
                        <span className="text-[11px] font-medium text-zinc-500">Emergency</span>
                        <span className="text-[11px] font-medium text-zinc-900 tabular-nums">
                          {liquidityCoverage ? `${liquidityCoverage.toFixed(1)} MO` : '—'}
                        </span>
                      </div>

                      <div className="flex justify-between items-center pt-4 border-t border-zinc-100">
                        <span className="text-[11px] font-medium text-zinc-500">Equity</span>
                        <span className="text-[11px] font-medium text-zinc-900 tabular-nums">
                          {netWorth ? `${(netWorth / 1000000).toFixed(2)}M` : '—'}
                        </span>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </motion.div>
          )}
        </div>
        
        {/* Right Column: SDUI Content */}
        <div className="flex-1 border-l border-zinc-50 pl-8 md:pl-10 py-1">
          {msg.sduiResponse.health_warning && (
            <div className="mb-8 p-5 bg-amber-50/30 border border-amber-100/30 text-amber-900 text-[11px] font-medium rounded-sm flex items-start gap-3">
              <ShieldCheckIcon className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-600" />
              <p className="leading-relaxed">{msg.sduiResponse.health_warning}</p>
            </div>
          )}
          <div className="max-w-5xl">
            <LayoutRenderer layout={msg.sduiResponse.layout} />
          </div>
          {msg.verified && (
            <div className="mt-10 flex items-center gap-3 group cursor-pointer w-fit opacity-30 hover:opacity-100 transition-all duration-500">
              <div className="w-5 h-5 rounded-full border border-zinc-200 flex items-center justify-center bg-white group-hover:bg-emerald-50 group-hover:border-emerald-100 transition-colors">
                <CheckIcon className="w-3 h-3 text-zinc-400 group-hover:text-emerald-600 transition-colors" strokeWidth={2} />
              </div>
              <span className="text-[11px] font-medium text-zinc-500 group-hover:text-zinc-600">
                Verified by Guardian Protocol
              </span>
            </div>
          )}
        </div>
      </div>
    );
  }

  // Simple text message (fallback)
  return (
    <div className="flex gap-8 md:gap-12">
      <div className="w-[100px] md:w-[120px] shrink-0 text-right pt-1.5 flex flex-col items-end gap-1">
        <span className="text-[11px] font-medium text-zinc-500">Strategist</span>
        <span className="text-[11px] text-zinc-400 tabular-nums">{msg.timestamp}</span>
      </div>
      <div className="flex-1 border-l border-zinc-50 pl-8 md:pl-10 py-1">
        <div className="text-[16px] font-normal leading-relaxed text-zinc-900 whitespace-pre-wrap max-w-4xl">
          {msg.content}
        </div>
        {msg.verified && (
          <div className="mt-10 flex items-center gap-3 group cursor-pointer w-fit opacity-30 hover:opacity-100 transition-all duration-500">
            <div className="w-5 h-5 rounded-full border border-zinc-200 flex items-center justify-center bg-white group-hover:bg-emerald-50 group-hover:border-emerald-100 transition-colors">
              <CheckIcon className="w-3 h-3 text-zinc-400 group-hover:text-emerald-600 transition-colors" strokeWidth={2} />
            </div>
            <span className="text-[11px] font-medium text-zinc-500 group-hover:text-zinc-600">
              Verified by Guardian Protocol
            </span>
          </div>
        )}
      </div>
    </div>
  );
};
