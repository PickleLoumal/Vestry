import { 
  Check,
  Globe,
} from 'lucide-react';
import type { ChatMessage } from './types';
import { formatRunway, formatTextWithHighlights } from './utils';
import { SourcesStack } from './SourcesStack';
import { LayoutRenderer } from '@/components/widgets';

interface TranscriptRowProps {
  msg: ChatMessage;
}

export const TranscriptRow = ({ msg }: TranscriptRowProps) => {
  const isUser = msg.role === 'user';
  
  // User message - same style as strategist
  if (isUser) {
    return (
      <div className="flex gap-12 animate-slide-up pr-20">
        <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1">
          <span className="text-[10px] font-bold text-[#28374A] uppercase tracking-[0.2em] font-sans">Principal</span>
          <span className="text-[10px] font-mono text-[#28374A]/40">{msg.timestamp}</span>
        </div>
        <div className="flex-1 border-l border-[#D3C7AD] pl-10 py-1">
          <div className="text-lg leading-8 text-[#28374A] font-serif whitespace-pre-wrap">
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
    const currentAgent = (latestEvent?.agent || 'System').toLowerCase();
    
    // Line color mapping
    const agentLineClass = `line-${currentAgent}`;
    
    return (
      <div className="flex gap-12 animate-slide-up pr-20 group">
        <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1">
          <span className="text-[10px] font-bold text-[#28374A] uppercase tracking-[0.2em] font-sans opacity-10">Thinking</span>
          <span className="text-[10px] font-mono text-[#28374A]/30">{msg.timestamp}</span>
        </div>
        
        {/* Absolute Alignment: Line must overlap exactly with border-l of other rows */}
        <div className="flex-1 relative pl-10 flex items-center h-9">
          {/* Precise 1px Guide Line - Absolute positioned to left:0 */}
          <div className={`absolute left-0 top-1/2 -translate-y-1/2 w-px h-4 transition-colors duration-700 ease-in-out ${agentLineClass}`}></div>
          
          <div className="flex items-center gap-3 overflow-hidden">
            <div className="thought-shimmer-wrapper">
              <span className="text-[11px] font-serif tracking-wide text-[#28374A]/40">
                {latestEvent ? latestEvent.message : 'Initiating Analysis...'}
              </span>
            </div>
            
            {latestEvent?.duration_ms && (
              <span className="text-[9px] font-mono text-[#DDD] shrink-0 animate-fade-in">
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
    
    // IMPACT box only shows when there's simulation data (before/after comparison)
    // If no simulation, the sidebar (WealthSidebar) shows the financial overview
    const hasSimulation = !!simulation;
    
    // For IMPACT display: use simulation data only (not fallback to metrics)
    const liquidAssetsPre = simulation?.liquid_assets_pre ?? 0;
    const liquidAssetsPost = simulation?.liquid_assets_post;
    
    // Use emergency runway (burn-only calculation) - simpler and more conservative
    const runwayPre = simulation?.runway_pre_months;
    const runwayPost = simulation?.runway_post_months;
    const expense = simulation?.expense_buffered_hkd ?? 0;
    
    // Risk assessment metrics
    const concentrationRatio = riskAssessment?.concentration_ratio;
    const concentrationLevel = riskAssessment?.concentration_risk_level;
    const opportunityCost = riskAssessment?.opportunity_cost_10yr;
    const liquidityCoverage = riskAssessment?.liquidity_coverage_post;
    const emergencyFundStatus = riskAssessment?.emergency_fund_status;
    const debtQualityScore = riskAssessment?.debt_quality_score;
    const recommendation = riskAssessment?.recommendation;
    const netWorth = riskAssessment?.net_worth;
    
    return (
      <div className="flex gap-12 animate-slide-up pr-20">
        <div className="w-[120px] shrink-0 text-right pt-2 flex flex-col items-end gap-1">
          <span className="text-[10px] font-bold text-[#28374A] uppercase tracking-[0.2em] font-sans">Strategist</span>
          <span className="text-[10px] font-mono text-[#28374A]/40">{msg.timestamp}</span>
          {msg.ref && (
            <span className="text-[9px] font-mono text-[#28374A]/30 uppercase tracking-widest mt-2 border border-[#D3C7AD]/30 px-1 py-px">REF: {msg.ref}</span>
          )}
        </div>
        <div className="flex-1 border-l border-[#D3C7AD] pl-10 py-1">
          
          <div className="flex flex-col lg:flex-row gap-8">
            
            {/* Left Column: SDUI Layout Content */}
            <div className="flex-1 min-w-0">
              {msg.sduiResponse.health_warning && (
                <div className="mb-4 p-3 bg-[#FFFDF5] border border-[#D3C7AD]/30 text-amber-800 text-[10px] font-mono uppercase tracking-wider rounded-sm">
                  {msg.sduiResponse.health_warning}
                </div>
              )}
              <div className="max-w-3xl">
                <LayoutRenderer layout={msg.sduiResponse.layout} />
              </div>
              {msg.verified && (
                <div className="mt-6 flex items-center gap-2 group cursor-pointer w-fit opacity-40 hover:opacity-100 transition-opacity">
                  <div className="w-5 h-5 rounded-full border border-[#D3C7AD]/30 flex items-center justify-center bg-white">
                    <Check size={10} className="text-[#28374A]" strokeWidth={2} />
                  </div>
                  <span className="text-[9px] text-[#28374A]/60 font-bold uppercase tracking-[0.15em] font-sans">
                    Verified by Guardian Protocol
                  </span>
                </div>
              )}
            </div>

            {/* Right Column: IMPACT Widget - Only show when simulation data exists (before/after comparison) */}
            {hasSimulation && (
              <div className="w-full lg:w-[320px] shrink-0 pt-2">
                  <div className="border border-[#D3C7AD]/30 bg-[#FDFBF7] p-5 rounded-xl shadow-sm sticky top-4">
                    {/* Header with Verdict */}
                    <div className="flex items-center justify-between mb-5 pb-3 border-b border-[#D3C7AD]/20">
                      <span className="text-[9px] font-mono text-[#28374A]/40 uppercase tracking-[0.15em]">Ledger Data</span>
                      {(() => {
                        const rec = recommendation || simulation?.status || 'Unknown';
                        const colorMap: Record<string, { dot: string; text: string }> = {
                          Approve: { dot: 'bg-emerald-500', text: 'text-emerald-600' },
                          Safe: { dot: 'bg-emerald-500', text: 'text-emerald-600' },
                          Caution: { dot: 'bg-amber-500', text: 'text-amber-600' },
                          Warning: { dot: 'bg-amber-500', text: 'text-amber-600' },
                          Reject: { dot: 'bg-red-500', text: 'text-red-600' },
                          Critical: { dot: 'bg-red-500', text: 'text-red-600' },
                          Bankrupt: { dot: 'bg-red-700', text: 'text-red-700' },
                        };
                        const colors = colorMap[rec] || { dot: 'bg-gray-400', text: 'text-gray-600' };
                        
                        return (
                          <div className="flex items-center gap-1.5">
                            <div className={`w-1.5 h-1.5 rounded-full ${colors.dot}`}></div>
                            <span className={`text-[8px] font-mono uppercase font-bold ${colors.text}`}>{rec}</span>
                          </div>
                        );
                      })()}
                    </div>
                    
                    <div className="space-y-4">
                      {/* Primary Metrics: Net Worth & Runway */}
                      <div className="grid grid-cols-2 gap-4">
                        <div>
                          <div className="text-[8px] font-mono text-[#28374A]/40 uppercase tracking-widest mb-1">Assets</div>
                          <div className="text-base font-serif">
                            {liquidAssetsPre !== 0 ? (
                              <span>HK$ {(liquidAssetsPre / 1000000).toFixed(2)}M</span>
                            ) : (
                              <span className="text-[#28374A]/40">—</span>
                            )}
                          </div>
                          {liquidAssetsPost !== undefined && liquidAssetsPost !== liquidAssetsPre && (
                            <div className={`text-xs font-mono mt-0.5 ${liquidAssetsPost < liquidAssetsPre ? 'text-red-600' : 'text-emerald-600'}`}>
                              → HK$ {(liquidAssetsPost / 1000000).toFixed(2)}M
                            </div>
                          )}
                        </div>
                        
                        <div>
                          <div className="text-[8px] font-mono text-[#28374A]/40 uppercase tracking-widest mb-1">Runway</div>
                          <div className="text-base font-serif">
                            {runwayPre !== undefined ? (
                              <span>{formatRunway(runwayPre)} <span className="text-[9px] text-[#28374A]/40">mo</span></span>
                            ) : (
                              <span className="text-[#28374A]/40">—</span>
                            )}
                          </div>
                          {runwayPost !== undefined && runwayPost !== runwayPre && (
                            <div className={`text-xs font-mono mt-0.5 ${Number(runwayPost) < Number(runwayPre) ? 'text-red-600' : 'text-emerald-600'}`}>
                              → {formatRunway(runwayPost)} mo
                            </div>
                          )}
                        </div>
                      </div>

                      {/* Expense Info */}
                      {expense > 0 && (
                        <div className="pt-3 border-t border-[#D3C7AD]/20">
                          <div className="flex justify-between items-baseline">
                            <span className="text-[8px] font-mono text-[#28374A]/40 uppercase">Expense</span>
                            <span className="text-sm font-mono font-bold text-[#28374A]">
                              HK$ {Math.round(expense).toLocaleString()}
                            </span>
                          </div>
                        </div>
                      )}

                      {/* Risk Metrics Section */}
                      {riskAssessment && (
                        <div className="pt-3 border-t border-[#D3C7AD]/20 space-y-2">
                          <div className="text-[8px] font-mono text-[#28374A]/40 uppercase tracking-widest mb-2">Risk Metrics</div>
                          
                          {/* Concentration */}
                          {concentrationRatio !== undefined && (
                            <div className="flex justify-between items-center">
                              <span className="text-[10px] text-[#28374A]/60">Concentration</span>
                              <div className="flex items-center gap-1.5">
                                <span className={`text-xs font-mono font-bold ${
                                  concentrationRatio > 0.5 ? 'text-red-600' : 
                                  concentrationRatio > 0.2 ? 'text-amber-600' : 'text-emerald-600'
                                }`}>
                                  {(concentrationRatio * 100).toFixed(1)}%
                                </span>
                                {concentrationLevel && (
                                  <span className={`text-[8px] font-mono px-1 py-0.5 rounded ${
                                    concentrationLevel === 'Extreme' ? 'bg-red-100 text-red-700' :
                                    concentrationLevel === 'High' ? 'bg-amber-100 text-amber-700' :
                                    'bg-emerald-100 text-emerald-700'
                                  }`}>
                                    {concentrationLevel}
                                  </span>
                                )}
                              </div>
                            </div>
                          )}

                          {/* Opportunity Cost */}
                          {opportunityCost !== undefined && opportunityCost > 0 && (
                            <div className="flex justify-between items-center">
                              <span className="text-[10px] text-[#28374A]/60">10yr Opp. Cost</span>
                              <span className="text-xs font-mono font-bold text-amber-600">
                                HK$ {Math.round(opportunityCost).toLocaleString()}
                              </span>
                            </div>
                          )}

                          {/* Liquidity Coverage */}
                          {liquidityCoverage !== undefined && (
                            <div className="flex justify-between items-center">
                              <span className="text-[10px] text-[#28374A]/60">Emergency Fund</span>
                              <div className="flex items-center gap-1.5">
                                <span className="text-xs font-mono font-bold text-[#28374A]">
                                  {liquidityCoverage.toFixed(1)} mo
                                </span>
                                {emergencyFundStatus && (
                                  <span className={`text-[8px] font-mono px-1 py-0.5 rounded ${
                                    emergencyFundStatus === 'Critical' ? 'bg-red-100 text-red-700' :
                                    emergencyFundStatus === 'Low' ? 'bg-amber-100 text-amber-700' :
                                    'bg-emerald-100 text-emerald-700'
                                  }`}>
                                    {emergencyFundStatus}
                                  </span>
                                )}
                              </div>
                            </div>
                          )}

                          {/* Debt Quality Score */}
                          {debtQualityScore !== undefined && (
                            <div className="flex justify-between items-center">
                              <span className="text-[10px] text-[#28374A]/60">Debt Quality</span>
                              <span className={`text-xs font-mono font-bold ${
                                debtQualityScore >= 90 ? 'text-emerald-600' :
                                debtQualityScore >= 70 ? 'text-amber-600' : 'text-red-600'
                              }`}>
                                {debtQualityScore.toFixed(0)}/100
                              </span>
                            </div>
                          )}

                          {/* Net Worth (if different from liquid assets) */}
                          {netWorth !== undefined && netWorth !== liquidAssetsPre && (
                            <div className="flex justify-between items-center">
                              <span className="text-[10px] text-[#28374A]/60">Net Worth</span>
                              <span className={`text-xs font-mono font-bold ${netWorth < 0 ? 'text-red-600' : 'text-[#28374A]'}`}>
                                HK$ {(netWorth / 1000000).toFixed(2)}M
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
          <span className="text-[10px] font-bold text-[#28374A] uppercase tracking-[0.2em] font-sans">Strategist</span>
          <span className="text-[10px] font-mono text-[#28374A]/40">{msg.timestamp}</span>
          {msg.ref && (
            <span className="text-[9px] font-mono text-[#28374A]/30 uppercase tracking-widest mt-2 border border-[#D3C7AD]/30 px-1 py-px">REF: {msg.ref}</span>
          )}
        </div>
        <div className="flex-1 border-l border-[#D3C7AD] pl-10 py-1">
          <div className="text-lg leading-8 text-[#28374A] font-serif whitespace-pre-wrap">
            {msg.content}
          </div>
          {msg.verified && (
            <div className="mt-6 flex items-center gap-2 group cursor-pointer w-fit opacity-40 hover:opacity-100 transition-opacity">
              <div className="w-5 h-5 rounded-full border border-[#D3C7AD]/30 flex items-center justify-center bg-white">
                <Check size={10} className="text-[#28374A]" strokeWidth={2} />
              </div>
              <span className="text-[9px] text-[#28374A]/60 font-bold uppercase tracking-[0.15em] font-sans">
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
        <span className="text-[10px] font-bold text-[#28374A] uppercase tracking-[0.2em] font-sans">Strategist</span>
        <span className="text-[10px] font-mono text-[#28374A]/40">{msg.timestamp}</span>
        {msg.ref && (
          <span className="text-[9px] font-mono text-[#28374A]/30 uppercase tracking-widest mt-2 border border-[#D3C7AD]/30 px-1 py-px">REF: {msg.ref}</span>
        )}
      </div>

      {/* Content Column */}
      <div className="flex-1 border-l border-[#D3C7AD] pl-10 py-1">
        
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
                  <span className="text-[11px] font-bold uppercase tracking-[0.15em]">{cashFlowStatus}</span>
                </div>

                {/* Main Recommendation */}
                <div className="text-lg leading-8 text-[#28374A] font-serif whitespace-pre-wrap mb-8">
                  "{formatTextWithHighlights(recommendation)}"
                </div>

                {/* Tactical Options - ELEGANT LIST */}
                {tacticalOptions.length > 0 && (
                  <div className="mb-8">
                    <div className="text-[9px] font-mono text-[#28374A]/40 uppercase tracking-widest mb-4 flex items-center gap-2">
                      <span className="w-4 h-px bg-[#D3C7AD]/60"></span>
                      Tactical Options
                    </div>
                    <div className="space-y-3 pl-6">
                      {tacticalOptions.map((opt: string, i: number) => (
                        <div key={i} className="group flex gap-4 items-start relative">
                          <div className="absolute -left-6 top-1.5 w-1.5 h-1.5 rounded-full bg-[#D3C7AD]/40 group-hover:bg-[#28374A] transition-colors"></div>
                          <span className="font-mono text-[10px] text-[#28374A]/40 pt-0.5 w-6 group-hover:text-[#28374A] transition-colors">0{i + 1}</span>
                          <span className="text-sm text-[#28374A] leading-relaxed group-hover:text-[#1A2530] transition-colors">{formatTextWithHighlights(opt)}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Market Intelligence */}
                {(scoutSummary || (marketData && Object.keys(marketData).length > 0) || (signals && signals.length > 0)) && (
                  <div className="border-t border-[#D3C7AD]/20 pt-6 mt-6">
                    <div className="flex items-center justify-between mb-4">
                      <div className="flex items-center gap-3">
                        <Globe size={12} className="text-[#28374A]/60" />
                        <span className="text-[9px] font-mono text-[#28374A]/40 uppercase tracking-widest">Market Intelligence</span>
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
                      <p className="text-sm text-[#28374A]/70 mb-4 leading-relaxed">{scoutSummary}</p>
                    )}
                    
                    {marketData && Object.keys(marketData).length > 0 && (
                      <div className="flex flex-wrap gap-3 mb-4">
                        {Object.entries(marketData as Record<string, { price?: number; change_percent?: number } | null>)
                          .filter(([, data]) => data !== null)
                          .map(([ticker, data]) => (
                          <div key={ticker} className="bg-[#F0EBE0] px-3 py-2 border border-[#D3C7AD]/20 rounded-lg">
                            <div className="text-[9px] text-[#28374A]/40 uppercase">{ticker.replace('=X', '')}</div>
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
                          <div key={i} className="flex gap-2 text-xs text-[#28374A]/70">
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
                    <div className="w-5 h-5 rounded-full border border-[#D3C7AD]/30 flex items-center justify-center bg-white">
                      <Check size={10} className="text-[#28374A]" strokeWidth={2} />
                    </div>
                    <span className="text-[9px] text-[#28374A]/60 font-bold uppercase tracking-[0.15em] font-sans">
                      Verified by Guardian Protocol
                    </span>
                  </div>
                )}
            </div>

            {/* Right Column: Metrics Widget - Swiss Style - SIDEBAR MODE */}
            {(runwayPre !== undefined || liquidAssets > 0) && (
              <div className="w-full lg:w-[280px] shrink-0 pt-2">
                  <div className="border border-[#D3C7AD]/30 bg-[#FDFBF7] p-5 rounded-xl shadow-sm sticky top-4">
                    <div className="flex items-center justify-between mb-6">
                      <span className="text-[9px] font-mono text-[#28374A]/40 uppercase tracking-[0.15em]">Impact Analysis</span>
                    </div>
                    
                    <div className="space-y-6">
                      <div>
                        <div className="text-[8px] font-mono text-[#28374A]/40 uppercase tracking-widest mb-1">Liquid Assets</div>
                        <div className="text-xl font-serif">HK$ {liquidAssets.toLocaleString()}</div>
                      </div>
                      
                      <div>
                        <div className="text-[8px] font-mono text-[#28374A]/40 uppercase tracking-widest mb-1">Runway Impact</div>
                        <div className="text-xl font-serif flex items-baseline gap-2 flex-wrap">
                          {formatRunway(runwayPre)}
                          {runwayPost !== undefined && (
                            <>
                              <span className="text-xs text-[#28374A]/40">→</span>
                              <span className={runwayPost !== undefined && Number(runwayPost) < Number(runwayPre) ? 'text-red-600' : ''}>{formatRunway(runwayPost)}</span>
                            </>
                          )}
                          <span className="text-[9px] font-mono text-[#28374A]/40">mo</span>
                        </div>
                      </div>

                      {expense > 0 && (
                        <div className="pt-4 border-t border-[#D3C7AD]/20">
                          <div className="flex justify-between items-baseline">
                            <span className="text-[8px] font-mono text-[#28374A]/40 uppercase">Post-Impact Flow</span>
                            <span className={`text-xs font-mono font-bold ${simulatedNetFlow < 0 ? 'text-red-600' : 'text-emerald-600'}`}>
                              HK$ {simulatedNetFlow > 0 ? '+' : ''}{Math.round(simulatedNetFlow).toLocaleString()}
                            </span>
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

