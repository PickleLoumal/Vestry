import { Check, Globe } from 'lucide-react';
import type { ChatMessage } from './types';
import { formatRunway, formatTextWithHighlights, FinancialValue } from './utils';
import { SourcesStack } from './SourcesStack';
import { LayoutRenderer } from '@/components/widgets';
import { TextShimmer } from '@/components/core/text-shimmer';

interface TranscriptRowProps {
  msg: ChatMessage;
}

export const TranscriptRow = ({ msg }: TranscriptRowProps) => {
  const isUser = msg.role === 'user';
  
  // User message - same style as strategist
  if (isUser) {
    return (
      <div className="flex gap-12 animate-slide-up pr-20">
        <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1.5">
          <span className="text-[10px] font-mono text-zinc-400 uppercase tracking-[0.2em]">Principal</span>
          <span className="text-[10px] font-mono text-zinc-400">{msg.timestamp}</span>
        </div>
        <div className="flex-1 border-l border-zinc-200 pl-10 py-1">
          <div className="text-xl font-light leading-relaxed text-zinc-900 whitespace-pre-wrap tracking-tight">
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
    // Map "system" to "orchestrator" for consistent styling
    const rawAgent = latestEvent?.agent || 'orchestrator';
    const currentAgent = rawAgent.toLowerCase() === 'system' ? 'orchestrator' : rawAgent.toLowerCase();
    
    // Line color mapping
    const agentLineClass = `line-${currentAgent}`;
    
    return (
      <div className="flex gap-12 animate-slide-up pr-20 group">
        <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1.5">
          <span className="text-[10px] font-mono text-zinc-400 uppercase tracking-[0.2em] opacity-50">Thinking</span>
          <span className="text-[10px] font-mono text-zinc-400 opacity-50">{msg.timestamp}</span>
        </div>
        
        {/* Absolute Alignment: Line must overlap exactly with border-l of other rows */}
        <div className="flex-1 relative pl-10 flex items-center h-9">
          {/* Precise 1px Guide Line - Absolute positioned to left:0 */}
          <div className={`absolute left-0 top-1/2 -translate-y-1/2 w-px h-4 transition-colors duration-700 ease-in-out ${agentLineClass}`}></div>
          
          <div className="flex items-center gap-3 overflow-hidden">
            <TextShimmer 
              className='text-[10px] font-mono font-medium tracking-widest uppercase [--base-color:rgba(24,24,27,0.4)] [--base-gradient-color:#18181b]' 
              duration={1.2}
            >
              {latestEvent ? latestEvent.message : 'Initiating Analysis…'}
            </TextShimmer>
            
            {latestEvent?.duration_ms && (
              <span className="text-[9px] font-mono text-zinc-300 shrink-0 animate-fade-in">
                {latestEvent.duration_ms}ms
              </span>
            )}
          </div>
        </div>
      </div>
    );
  }

  // SDUI Widget Response - render using LayoutRenderer
  if (msg.sduiResponse?.layout) {
    // Extract metrics from SDUI metadata
    const metadata = msg.sduiResponse.metadata || {};
    
    // Try to extract quant data from metadata
    const quantData = (metadata as any)?.quant_data;
    
    // Extract simulation data if available (for expense impact analysis)
    const simulation = quantData?.simulation;
    
    // Extract risk assessment data (comprehensive metrics)
    const riskAssessment = quantData?.risk_assessment;
    
    // Extract QuantReport metrics (for deep_scan mode without simulation)
    const metrics = quantData?.metrics;
    const netWorthData = metrics?.net_worth;
    const survivalRunway = metrics?.survival_runway;
    const financialStructure = netWorthData?.financial_structure;
    
    // IMPACT box shows when there's simulation data OR QuantReport metrics
    // This ensures affordability queries show financial context even without price extraction
    const hasSimulation = !!simulation;
    const hasMetrics = !!metrics && (!!netWorthData || !!survivalRunway);
    const showImpactCard = hasSimulation || hasMetrics;
    
    // For IMPACT display: prefer simulation data, fallback to metrics
    const liquidAssetsPre = simulation?.liquid_assets_pre ?? 
                           financialStructure?.liquid_assets ?? 
                           netWorthData?.total_assets ?? 0;
    const liquidAssetsPost = simulation?.liquid_assets_post;
    
    // Use emergency runway (burn-only calculation) - simpler and more conservative
    const runwayPre = simulation?.runway_pre_months ?? survivalRunway?.months;
    const runwayPost = simulation?.runway_post_months;
    const expense = simulation?.expense_buffered_hkd ?? 0;
    
    // Risk assessment metrics (from simulation or financial structure)
    const concentrationRatio = riskAssessment?.concentration_ratio;
    const liquidityCoverage = riskAssessment?.liquidity_coverage_post ?? 
                              financialStructure?.liquidity_coverage_months;
    const debtQualityScore = riskAssessment?.debt_quality_score ?? 
                             financialStructure?.debt_quality_score;
    const recommendation = riskAssessment?.recommendation ?? 
                           simulation?.status ?? 
                           survivalRunway?.status;
    const netWorth = riskAssessment?.net_worth ?? netWorthData?.net_worth;
    
    return (
      <div className="flex gap-12 animate-slide-up pr-20">
        {/* Left Column: Metadata + Impact Card (stacked vertically) */}
        <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1.5">
          <span className="text-[10px] font-mono text-zinc-400 uppercase tracking-[0.2em]">Strategist</span>
          <span className="text-[10px] font-mono text-zinc-400">{msg.timestamp}</span>
          {msg.ref && (
            <span className="text-[9px] font-mono text-zinc-400 uppercase tracking-widest mt-2 border border-zinc-200 px-1 py-px">REF: {msg.ref}</span>
          )}
          
          {/* IMPACT Card - Below metadata, extends beyond column width */}
          {/* Shows for simulation results OR when metrics are available */}
          {showImpactCard && (
            <div className="w-[280px] mt-6 text-left">
              <div className="border border-zinc-200 bg-white p-6 rounded-sm shadow-[0_20px_40px_-10px_rgba(0,0,0,0.05)]">
                {/* Audit Report Header */}
                {(() => {
                  const rec = recommendation || simulation?.status || 'Unknown';
                  const colorMap: Record<string, { dot: string; text: string }> = {
                    Approve: { dot: 'bg-emerald-500', text: 'text-emerald-700' },
                    Safe: { dot: 'bg-emerald-500', text: 'text-emerald-700' },
                    Caution: { dot: 'bg-amber-500', text: 'text-amber-700' },
                    Warning: { dot: 'bg-amber-500', text: 'text-amber-700' },
                    Reject: { dot: 'bg-red-500', text: 'text-red-700' },
                    Critical: { dot: 'bg-red-500', text: 'text-red-700' },
                    Bankrupt: { dot: 'bg-red-900', text: 'text-red-900' },
                  };
                  const colors = colorMap[rec] || { dot: 'bg-zinc-400', text: 'text-zinc-600' };
                  
                  return (
                    <div className="mb-6 pb-4 border-b border-zinc-100 flex items-center justify-between">
                      <span className="text-[9px] font-mono uppercase tracking-[0.2em] text-zinc-400">Audit Report</span>
                      <div className="flex items-center gap-2">
                        <div className={`w-1.5 h-1.5 rounded-full ${colors.dot}`}></div>
                        <span className={`text-[9px] uppercase font-mono tracking-widest ${colors.text}`}>{rec}</span>
                      </div>
                    </div>
                  );
                })()}
                
                {/* Primary Metrics: Assets & Runway */}
                <div className="space-y-6">
                  <div className="grid grid-cols-2 gap-8">
                        <div>
                          <div className="text-[9px] font-mono uppercase tracking-widest text-zinc-400 mb-2">Liquid Assets</div>
                          {liquidAssetsPost !== undefined && liquidAssetsPost !== liquidAssetsPre ? (
                            <>
                              <div className="text-xs text-zinc-400 tracking-tight mb-1">
                                {liquidAssetsPre !== 0 ? (
                                  <span>{(liquidAssetsPre / 1000000).toFixed(2)}M</span>
                                ) : (
                                  <span>—</span>
                                )}
                              </div>
                              <div className={`text-lg font-light flex items-center gap-1 ${liquidAssetsPost < liquidAssetsPre ? 'text-red-600' : 'text-emerald-600'}`}>
                                <span className="opacity-30 text-xs">→</span> {(liquidAssetsPost / 1000000).toFixed(2)}M
                              </div>
                            </>
                          ) : (
                            <div className="text-lg font-light text-zinc-900 tracking-tight">
                              {liquidAssetsPre !== 0 ? (
                                <span>{(liquidAssetsPre / 1000000).toFixed(2)}M</span>
                              ) : (
                                <span className="text-zinc-300">—</span>
                              )}
                            </div>
                          )}
                        </div>
                        
                        <div>
                          <div className="text-[9px] font-mono uppercase tracking-widest text-zinc-400 mb-2">Runway</div>
                          {runwayPost !== undefined && runwayPost !== runwayPre ? (
                            <>
                              <div className="text-xs text-zinc-400 tracking-tight mb-1">
                                {runwayPre !== undefined ? (
                                  <span>{formatRunway(runwayPre)} <span className="text-[9px]">MO</span></span>
                                ) : (
                                  <span>—</span>
                                )}
                              </div>
                              <div className={`text-lg font-light flex items-center gap-1 ${Number(runwayPost) < Number(runwayPre) ? 'text-red-600' : 'text-emerald-600'}`}>
                                <span className="opacity-30 text-xs">→</span> {formatRunway(runwayPost)} <span className="text-[9px] text-current/40">MO</span>
                              </div>
                            </>
                          ) : (
                            <div className="text-lg font-light text-zinc-900 tracking-tight">
                              {runwayPre !== undefined ? (
                                <span>{formatRunway(runwayPre)} <span className="text-[9px] text-zinc-400">MO</span></span>
                              ) : (
                                <span className="text-zinc-300">—</span>
                              )}
                            </div>
                          )}
                    </div>
                  </div>

                  {/* Expense Info */}
                  {expense > 0 && (
                    <div className="pt-4 border-t border-zinc-100">
                      <div className="flex justify-between items-center">
                        <span className="text-[9px] font-mono uppercase tracking-widest text-zinc-400">Audit Impact</span>
                        <span className="text-xs font-medium text-zinc-900 tabular-nums">
                          {Math.round(expense).toLocaleString()}
                        </span>
                      </div>
                    </div>
                  )}

                  {/* Risk Profile Section */}
                  {riskAssessment && (
                    <div className="pt-4 border-t border-zinc-100 space-y-3">
                      {/* Concentration */}
                      {concentrationRatio !== undefined && (
                        <div className="flex justify-between items-center">
                          <span className="text-[9px] font-medium text-zinc-400 uppercase tracking-wide">Concentration</span>
                          <span className={`text-[10px] font-medium ${
                            concentrationRatio > 0.5 ? 'text-red-600' : 
                            concentrationRatio > 0.2 ? 'text-amber-600' : 'text-zinc-900'
                          }`}>
                            {(concentrationRatio * 100).toFixed(1)}%
                          </span>
                        </div>
                      )}

                      {/* Liquidity Coverage */}
                      {liquidityCoverage !== undefined && (
                        <div className="flex justify-between items-center">
                          <span className="text-[9px] font-medium text-zinc-400 uppercase tracking-wide">Emergency Reserve</span>
                          <span className="text-[10px] font-medium text-zinc-900">
                            {liquidityCoverage.toFixed(1)} MO
                          </span>
                        </div>
                      )}

                      {/* Debt Quality Score */}
                      {debtQualityScore !== undefined && (
                        <div className="flex justify-between items-center">
                          <span className="text-[9px] font-medium text-zinc-400 uppercase tracking-wide">Liability Quality</span>
                          <span className={`text-[10px] font-medium ${
                            debtQualityScore >= 90 ? 'text-emerald-600' :
                            debtQualityScore >= 70 ? 'text-amber-600' : 'text-red-600'
                          }`}>
                            {debtQualityScore.toFixed(0)}/100
                          </span>
                        </div>
                      )}

                      {/* Net Worth */}
                      {netWorth !== undefined && (
                        <div className="flex justify-between items-center pt-3 border-t border-dashed border-zinc-100">
                          <span className="text-[9px] font-mono uppercase tracking-widest text-zinc-400">Global Equity</span>
                          <span className={`text-[10px] font-medium`} style={{ color: '#5B242A' }}>
                            {(netWorth / 1000000).toFixed(2)}M
                          </span>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
        
        {/* Right Column: SDUI Content - with vertical line */}
        <div className="flex-1 border-l border-zinc-200 pl-10 py-1">
          {msg.sduiResponse.health_warning && (
            <div className="mb-6 p-4 bg-amber-50 border border-amber-100 text-amber-900 text-[10px] font-mono uppercase font-mono tracking-[0.15em] rounded-sm">
              {msg.sduiResponse.health_warning}
            </div>
          )}
          <div className="max-w-3xl">
            <LayoutRenderer layout={msg.sduiResponse.layout} />
          </div>
          {msg.verified && (
            <div className="mt-8 flex items-center gap-2 group cursor-pointer w-fit opacity-30 hover:opacity-100 transition-opacity">
              <div className="w-5 h-5 rounded-full border border-zinc-200 flex items-center justify-center bg-white">
                <Check size={10} className="text-zinc-900" strokeWidth={2} aria-hidden="true" />
              </div>
              <span className="text-[9px] font-mono uppercase tracking-[0.15em] text-zinc-500">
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
          <span className="text-[10px] font-mono text-zinc-400 uppercase tracking-[0.2em]">Strategist</span>
          <span className="text-[10px] font-mono text-zinc-400">{msg.timestamp}</span>
          {msg.ref && (
            <span className="text-[9px] font-mono text-zinc-300 uppercase tracking-widest mt-2 border border-zinc-200 px-1 py-px">REF: {msg.ref}</span>
          )}
        </div>
        <div className="flex-1 border-l border-zinc-200 pl-10 py-1">
          <div className="text-xl font-light leading-relaxed text-zinc-900 whitespace-pre-wrap">
            {msg.content}
          </div>
          {msg.verified && (
            <div className="mt-8 flex items-center gap-2 group cursor-pointer w-fit opacity-40 hover:opacity-100 transition-opacity">
              <div className="w-5 h-5 rounded-full border border-zinc-200 flex items-center justify-center bg-white">
                <Check size={10} className="text-zinc-900" strokeWidth={2} aria-hidden="true" />
              </div>
              <span className="text-[9px] text-zinc-500 font-mono uppercase tracking-[0.15em]">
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
  // Use emergency runway (burn-only calculation) - simpler and more conservative
  const runwayPre = emergencyRunwayPre;
  const runwayPost = emergencyRunwayPost;
  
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
        <span className="text-[10px] font-mono text-zinc-900 uppercase tracking-[0.2em]">Strategist</span>
        <span className="text-[10px] font-mono text-zinc-400">{msg.timestamp}</span>
        {msg.ref && (
          <span className="text-[9px] font-mono text-zinc-300 uppercase tracking-widest mt-2 border border-zinc-200 px-1 py-px">REF: {msg.ref}</span>
        )}
      </div>

      {/* Content Column */}
      <div className="flex-1 border-l border-zinc-200 pl-10 py-1">
        
        <div className="flex flex-col lg:flex-row gap-8">
            
            {/* Left Column: Recommendations & Market Intel */}
            <div className="flex-1 min-w-0">
                {/* Status Badge */}
                <div className="flex items-center gap-3 mb-6">
                  <div className={`w-2 h-2 rounded-full ${
                    cashFlowStatus === 'STRAINED' || cashFlowStatus === 'CRITICAL' ? 'bg-red-500' :
                    cashFlowStatus === 'MANAGEABLE' || cashFlowStatus === 'TIGHT' ? 'bg-amber-500' :
                    'bg-emerald-500'
                  }`} />
                  <span className="text-[11px] font-mono uppercase tracking-[0.15em]">{cashFlowStatus}</span>
                </div>

                {/* Main Recommendation */}
                <div className="text-xl font-light leading-relaxed text-zinc-900 whitespace-pre-wrap mb-8">
                  "{formatTextWithHighlights(recommendation)}"
                </div>

                {/* Tactical Options - ELEGANT LIST */}
                {tacticalOptions.length > 0 && (
                  <div className="mb-8">
                    <div className="text-[9px] font-mono text-zinc-400 uppercase tracking-widest mb-4 flex items-center gap-2">
                      <span className="w-4 h-px bg-zinc-300"></span>
                      Tactical Options
                    </div>
                    <div className="space-y-3 pl-6">
                      {tacticalOptions.map((opt: string, i: number) => (
                        <div key={i} className="group flex gap-4 items-start relative">
                          <div className="absolute -left-6 top-1.5 w-1.5 h-1.5 rounded-full bg-zinc-200 group-hover:bg-zinc-900 transition-colors"></div>
                          <span className="font-mono text-[10px] text-zinc-300 pt-0.5 w-6 group-hover:text-zinc-900 transition-colors">0{i + 1}</span>
                          <span className="text-sm text-zinc-900 leading-relaxed group-hover:text-zinc-900 transition-colors">{formatTextWithHighlights(opt)}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Market Intelligence */}
                {(scoutSummary || (marketData && Object.keys(marketData).length > 0) || (signals && signals.length > 0)) && (
                  <div className="border-t border-zinc-100 pt-6 mt-6">
                    <div className="flex items-center justify-between mb-4">
                      <div className="flex items-center gap-3">
                        <Globe size={12} className="text-zinc-400" aria-hidden="true" />
                        <span className="text-[9px] font-mono text-zinc-300 uppercase tracking-widest">Market Intelligence</span>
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
                      <p className="text-sm text-zinc-600 mb-4 leading-relaxed">{scoutSummary}</p>
                    )}
                    
                    {marketData && Object.keys(marketData).length > 0 && (
                      <div className="flex flex-wrap gap-3 mb-4">
                        {Object.entries(marketData as Record<string, { price?: number; change_percent?: number } | null>)
                          .filter(([, data]) => data !== null)
                          .map(([ticker, data]) => (
                          <div key={ticker} className="bg-zinc-50 px-3 py-2 border border-zinc-200 rounded-lg">
                            <div className="text-[9px] text-zinc-400 uppercase">{ticker.replace('=X', '')}</div>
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
                          <div key={i} className="flex gap-2 text-xs text-zinc-600">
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
                    <div className="w-5 h-5 rounded-full border border-zinc-200 flex items-center justify-center bg-white">
                      <Check size={10} className="text-zinc-900" strokeWidth={2} aria-hidden="true" />
                    </div>
                    <span className="text-[9px] text-zinc-500 font-mono uppercase tracking-[0.15em]">
                      Verified by Guardian Protocol
                    </span>
                  </div>
                )}
            </div>

            {/* Right Column: Metrics Widget - Swiss Style - SIDEBAR MODE */}
            {(runwayPre !== undefined || liquidAssets > 0) && (
              <div className="w-full lg:w-[280px] shrink-0 pt-2">
                  <div className="border border-zinc-200 bg-zinc-50/50 p-5 rounded-xl shadow-sm sticky top-4">
                    <div className="flex items-center justify-between mb-6">
                      <span className="text-[9px] font-mono text-zinc-400 uppercase tracking-[0.15em]">Impact Analysis</span>
                    </div>
                    
                    <div className="space-y-6">
                      <div>
                        <div className="text-label mb-1 opacity-40">Liquid Assets</div>
                        <div className="text-xl font-semibold">
                          <FinancialValue value={liquidAssets} />
                        </div>
                      </div>
                      
                      <div>
                        <div className="text-label mb-1 opacity-40">Runway Impact</div>
                        <div className="text-xl font-semibold flex items-baseline gap-2 flex-wrap">
                          {formatRunway(runwayPre)}
                          {runwayPost !== undefined && (
                            <>
                              <span className="text-xs text-zinc-400">→</span>
                              <span className={runwayPost !== undefined && Number(runwayPost) < Number(runwayPre) ? 'text-red-600' : ''}>{formatRunway(runwayPost)}</span>
                            </>
                          )}
                          <span className="text-label opacity-30 ml-1">mo</span>
                        </div>
                      </div>

                      {expense > 0 && (
                        <div className="pt-4 border-t border-zinc-200">
                          <div className="flex justify-between items-baseline">
                            <span className="text-label">Post-Impact Flow</span>
                            <div className={`text-xs font-mono font-mono ${simulatedNetFlow < 0 ? 'text-red-600' : 'text-emerald-600'}`}>
                              {simulatedNetFlow > 0 ? '+' : ''}
                              <FinancialValue value={Math.round(simulatedNetFlow)} />
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
              </div>
            )}
        </div>
      </div>
    </div>
  );
};
