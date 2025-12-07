import { Card } from '../ui'
import { formatCurrency } from '../../lib/utils'
import type { AnomalyReport, RebalancingResult } from '@/shared/api/types'

export interface InsightsPanelProps {
  anomalies: AnomalyReport | null | undefined
  rebalancing: RebalancingResult | null | undefined
}

export function InsightsPanel({ anomalies, rebalancing }: InsightsPanelProps) {
  const spikes = anomalies?.monthly_expense_spikes || []
  const dupes = anomalies?.duplicate_transactions || []
  const hasAnomalies = spikes.length > 0 || dupes.length > 0
  const targets = rebalancing?.targets || []

  return (
    <Card className="p-6 h-full flex flex-col">
      <div className="flex justify-between items-center mb-6">
        <h3 className="text-lg font-serif italic text-brown-900">Strategic Insights</h3>
        {hasAnomalies && (
          <span className="flex items-center gap-1.5 text-[9px] font-mono uppercase tracking-widest text-red-700 bg-red-50 px-2 py-1 rounded-full border border-red-100">
            <span className="w-1.5 h-1.5 bg-red-600 rounded-full animate-pulse"></span>
            Attention Needed
          </span>
        )}
      </div>

      <div className="flex-1 overflow-y-auto pr-2 space-y-6">
        {/* Anomalies Section */}
        {hasAnomalies ? (
          <div className="space-y-3">
            <div className="text-[10px] font-mono uppercase tracking-widest text-brown-900/40">Detected Anomalies</div>
            {spikes.map((s, i) => (
              <div key={`spike-${i}`} className="text-xs bg-red-50/50 p-3 rounded border border-red-100/50 flex justify-between items-center">
                <div>
                  <span className="text-red-800 font-medium block mb-0.5">Expense Spike</span>
                  <span className="text-brown-900/60">{s.period} (Z: {s.zscore.toFixed(1)})</span>
                </div>
                <span className="font-mono text-red-800">{formatCurrency(s.expense)}</span>
              </div>
            ))}
            {dupes.map((d, i) => (
              <div key={`dupe-${i}`} className="text-xs bg-brown-50/50 p-3 rounded border border-brown-100/50">
                <div className="text-brown-800 font-medium mb-1">Possible Duplicate</div>
                <div className="flex justify-between text-brown-900/60">
                  <span>{d.date}: {d.description}</span>
                  <span className="font-mono">{formatCurrency(d.amount)}</span>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="flex items-center gap-2 text-xs text-green-700/80 bg-green-50/30 p-3 rounded border border-green-100/30">
            <span className="w-1.5 h-1.5 bg-green-600 rounded-full"></span>
            System Clean. No anomalies detected.
          </div>
        )}

        {/* Rebalancing Section */}
        {targets.length > 0 && (
          <div className="space-y-3">
            <div className="text-[10px] font-mono uppercase tracking-widest text-brown-900/40 pt-2">Rebalancing Opportunities</div>
            <div className="space-y-0">
              {targets.filter(t => t.action !== 'Hold').map((item, i) => {
                const isBuy = item.action === 'Buy'
                const percentageChange = Math.abs(item.target_allocation - item.current_allocation) * 100
                const currentPct = item.current_allocation * 100
                const targetPct = item.target_allocation * 100

                return (
                  <div key={i} className="group flex items-center justify-between text-xs py-3 border-b border-brown-900/5 last:border-0 hover:bg-brown-50/30 transition-colors -mx-2 px-2 rounded-sm">
                    <div className="flex items-start gap-3 flex-1">
                      <div className={`mt-0.5 min-w-[40px] text-center text-[9px] font-bold uppercase tracking-widest px-1.5 py-1 rounded border ${
                        isBuy 
                          ? 'bg-green-50 text-green-700 border-green-200/50' 
                          : 'bg-red-50 text-red-700 border-red-200/50'
                      }`}>
                        {item.action}
                      </div>
                      <div className="flex-1 pr-4">
                        <div className="font-medium text-brown-900 mb-1">{item.asset_class}</div>
                        
                        {/* Progress Bar */}
                        <div className="relative w-full h-1.5 bg-brown-900/10 rounded-full mb-1.5 overflow-hidden">
                          {/* Current Allocation Bar */}
                          <div 
                            className={`absolute left-0 top-0 bottom-0 rounded-full transition-all duration-500 ${
                              isBuy ? 'bg-brown-400' : 'bg-red-400'
                            }`}
                            style={{ width: `${Math.min(currentPct, 100)}%` }}
                          />
                          {/* Target Marker Line */}
                          <div 
                            className="absolute top-0 bottom-0 w-0.5 bg-green-600 z-10 shadow-[0_0_4px_rgba(255,255,255,1)]"
                            style={{ left: `${Math.min(targetPct, 100)}%` }}
                          />
                        </div>

                        <div className="flex items-center justify-between text-[10px] text-brown-900/50 font-mono">
                          <span>Curr: {currentPct.toFixed(1)}%</span>
                          <span className="text-green-700 font-medium">Tgt: {targetPct.toFixed(1)}%</span>
                        </div>
                      </div>
                    </div>
                    <div className="text-right min-w-[80px]">
                      <div className="font-mono text-brown-900 font-medium">
                        {formatCurrency(item.amount)}
                      </div>
                      <div className={`text-[10px] font-mono ${isBuy ? 'text-green-600/70' : 'text-red-600/70'}`}>
                         {isBuy ? '+' : '-'}{percentageChange.toFixed(1)}%
                      </div>
                    </div>
                  </div>
                )
              })}
              {targets.every(t => t.action === 'Hold') && (
                <div className="text-xs text-brown-900/40 italic px-2">Portfolio is balanced. No action needed.</div>
              )}
            </div>
          </div>
        )}
      </div>
    </Card>
  )
}

