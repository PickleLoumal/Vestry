import { CheckIcon, ShieldCheckIcon } from '@/components/ui/Icons';
import type { ChatMessage } from './types';
import type { LogChunk } from '@/shared/api/streaming';
import { formatRunway } from './utils';
import { LayoutRenderer } from '@/components/widgets';
import { SimulationMatrixCard } from '@/components/contracts/SimulationMatrixCard';
import { ThinkingBlock } from './ThinkingBlock';
import { motion } from 'framer-motion';

interface TranscriptRowProps {
  msg: ChatMessage;
}

export const TranscriptRow = ({ msg }: TranscriptRowProps) => {
  const isUser = msg.role === 'user';
  
  // User message - Clean minimal style
  if (isUser) {
    return (
      <div className="py-1">
        <div className="text-[16px] font-normal leading-relaxed text-zinc-900 whitespace-pre-wrap max-w-4xl">
          {msg.content}
        </div>
      </div>
    );
  }

  // System/Loading message - Only thinking block, no content yet
  if (msg.isLoading) {
    // Convert legacy streamingEvents to LogChunk format for backward compatibility
    const thinkingSteps: LogChunk[] = msg.thinkingSteps ?? (
      msg.streamingEvents?.map(event => ({
        type: 'log' as const,
        agent: (event.agent?.toLowerCase() || 'orchestrator') as LogChunk['agent'],
        action: event.message,
        timestamp: event.timestamp ? new Date(event.timestamp).getTime() : undefined,
        elapsed_ms: event.elapsed_ms,
      })) ?? []
    );
    
    return (
      <div className="py-1">
        <ThinkingBlock 
          steps={thinkingSteps}
          startTime={msg.thinkingStartTime ?? Date.now()}
          isComplete={false}
          placeholderText={msg.content || 'Initiating analysis…'}
        />
      </div>
    );
  }

  // Check if we have thinking steps to display (OpenAI style - above content)
  const hasThinkingSteps = msg.thinkingSteps && msg.thinkingSteps.length > 0;

  // Contract Response - render using specialized contract cards
  if (msg.contractResponse && msg.responseType === 'simulation_matrix') {
    return (
      <div className="py-1">
        {/* Thinking Block - OpenAI style, above content */}
        {hasThinkingSteps && (
          <div className="mb-6">
            <ThinkingBlock 
              steps={msg.thinkingSteps!}
              startTime={msg.thinkingStartTime ?? Date.now()}
              isComplete={true}
            />
          </div>
        )}
        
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
      <div className="py-1">
        {/* Thinking Block - OpenAI style, above content */}
        {hasThinkingSteps && (
          <div className="mb-6">
            <ThinkingBlock 
              steps={msg.thinkingSteps!}
              startTime={msg.thinkingStartTime ?? Date.now()}
              isComplete={true}
            />
          </div>
        )}

        {/* Impact Card - Inline above content */}
        {showImpactCard && (
          <motion.div 
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, delay: 0.2 }}
            className="mb-8 max-w-md"
          >
            <div className="py-6 border-t border-zinc-100">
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
        
        {/* SDUI Content */}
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
    );
  }

  // Simple text message (fallback)
  return (
    <div className="py-1">
      {/* Thinking Block - OpenAI style, above content */}
      {hasThinkingSteps && (
        <div className="mb-6">
          <ThinkingBlock 
            steps={msg.thinkingSteps!}
            startTime={msg.thinkingStartTime ?? Date.now()}
            isComplete={true}
          />
        </div>
      )}
      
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
  );
};
