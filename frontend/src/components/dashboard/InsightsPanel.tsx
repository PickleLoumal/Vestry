import type { AnomalyReport, RebalancingResult } from '@/shared/api/types'
import { formatCurrency } from '../../lib/utils'

export interface InsightsPanelProps {
  anomalies: AnomalyReport | null | undefined
  rebalancing: RebalancingResult | null | undefined
}

export function InsightsPanel({ anomalies, rebalancing }: InsightsPanelProps) {
  const spikes = anomalies?.monthly_expense_spikes || []
  const dupes = anomalies?.duplicate_review_groups || []
  const hasAnomalies = spikes.length > 0 || dupes.length > 0
  const targets = rebalancing?.targets || []

  return (
    <div className="h-full flex flex-col">
      <div className="flex justify-between items-center mb-6">
        <div className="text-[10px] font-mono uppercase tracking-widest text-zinc-400">
          Analysis Feed
        </div>
        {hasAnomalies && (
          <span className="flex items-center gap-1.5 text-[9px] font-mono uppercase tracking-widest text-rose-600">
            <span className="w-1.5 h-1.5 bg-rose-600 rounded-full animate-pulse" />
            Attention
          </span>
        )}
      </div>

      <div className="flex-1 overflow-y-auto pr-2 space-y-8 custom-scrollbar">
        {/* Anomalies Section */}
        {hasAnomalies ? (
          <div className="space-y-4">
            <div className="text-[10px] font-mono uppercase tracking-widest text-zinc-300">
              Anomalies
            </div>
            {spikes.map((s, i) => (
              <div
                key={`spike-${i}`}
                className="text-xs bg-rose-50/50 p-4 border-l-2 border-rose-500 flex justify-between items-center"
              >
                <div>
                  <span className="text-rose-900 font-medium block mb-1">Expense Spike</span>
                  <span className="text-rose-700/60 font-mono">
                    {s.period} (Z: {(s.zscore ?? 0).toFixed(1)})
                  </span>
                </div>
                <span className="font-mono text-rose-900">{formatCurrency(s.expense ?? 0)}</span>
              </div>
            ))}
            {dupes.map((d, i) => (
              <div key={`dupe-${i}`} className="text-xs bg-zinc-50 p-4 border-l-2 border-zinc-300">
                <div className="text-zinc-900 font-medium mb-1">Possible Duplicate</div>
                <div className="flex justify-between text-zinc-500">
                  <span className="truncate pr-4">
                    {d.representative_date}: {d.representative_description}
                  </span>
                  <span className="font-mono whitespace-nowrap">
                    {formatCurrency(d.representative_amount)}
                  </span>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="flex items-center gap-3 text-xs text-emerald-700/80 bg-emerald-50/30 p-4 border-l-2 border-emerald-500/30">
            <span className="w-1.5 h-1.5 bg-emerald-500 rounded-full" />
            System Clean. No anomalies detected.
          </div>
        )}

        {/* Rebalancing Section */}
        {targets.length > 0 && (
          <div className="space-y-4">
            <div className="text-[10px] font-mono uppercase tracking-widest text-zinc-300 pt-2">
              Rebalancing
            </div>
            <div className="space-y-0 divide-y divide-zinc-50">
              {targets
                .filter((t) => t.action !== 'Hold')
                .map((item, i) => {
                  const isBuy = item.action === 'Buy'
                  const percentageChange =
                    Math.abs(item.target_allocation - item.current_allocation) * 100
                  const currentPct = item.current_allocation * 100
                  const targetPct = item.target_allocation * 100

                  return (
                    <div
                      key={i}
                      className="group flex items-center justify-between text-xs py-4 hover:bg-zinc-50/50 transition-colors -mx-2 px-2"
                    >
                      <div className="flex items-start gap-4 flex-1">
                        <div
                          className={`mt-0.5 min-w-[40px] text-center text-[9px] font-bold uppercase tracking-widest px-1.5 py-1 border ${
                            isBuy
                              ? 'bg-emerald-50 text-emerald-700 border-emerald-100'
                              : 'bg-rose-50 text-rose-700 border-rose-100'
                          }`}
                        >
                          {item.action}
                        </div>
                        <div className="flex-1 pr-4">
                          <div className="font-medium text-zinc-900 mb-2">{item.asset_class}</div>

                          {/* Progress Bar */}
                          <div className="relative w-full h-px bg-zinc-100 mb-2">
                            {/* Current Allocation Bar */}
                            <div
                              className={`absolute left-0 top-0 bottom-0 transition-all duration-500 ${
                                isBuy ? 'bg-zinc-400' : 'bg-rose-400'
                              }`}
                              style={{ width: `${Math.min(currentPct, 100)}%` }}
                            />
                            {/* Target Marker Line */}
                            <div
                              className="absolute top-[-3px] bottom-[-3px] w-0.5 bg-emerald-500 z-10"
                              style={{ left: `${Math.min(targetPct, 100)}%` }}
                            />
                          </div>

                          <div className="flex items-center justify-between text-[10px] text-zinc-400 font-mono">
                            <span>Curr: {currentPct.toFixed(1)}%</span>
                            <span className="text-emerald-600 font-medium">
                              Tgt: {targetPct.toFixed(1)}%
                            </span>
                          </div>
                        </div>
                      </div>
                      <div className="text-right min-w-[80px]">
                        <div className="font-mono text-zinc-900 font-medium mb-1">
                          {formatCurrency(item.amount)}
                        </div>
                        <div
                          className={`text-[10px] font-mono ${isBuy ? 'text-emerald-600' : 'text-rose-600'}`}
                        >
                          {isBuy ? '+' : '-'}
                          {percentageChange.toFixed(1)}%
                        </div>
                      </div>
                    </div>
                  )
                })}
              {targets.every((t) => t.action === 'Hold') && (
                <div className="text-xs text-zinc-400 italic px-2">
                  Portfolio is balanced. No action needed.
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
