import type { RebalancingResult } from '@/shared/api/types'
import { formatCurrency } from '../../lib/utils'
import { Card } from '../ui'

export interface RebalancingWidgetProps {
  data: RebalancingResult | undefined
}

export function RebalancingWidget({ data }: RebalancingWidgetProps) {
  if (!data) return null

  return (
    <Card className="p-8">
      <h3 className="text-lg font-sans italic text-brown-900 mb-6">Portfolio Drift</h3>
      <ul className="space-y-4 text-xs font-mono h-[300px] overflow-y-auto pr-2">
        {data.targets.map((item, i) => {
          const isBuy = item.action === 'Buy'
          const color = isBuy
            ? 'text-green-700'
            : item.action === 'Sell'
              ? 'text-red-700'
              : 'text-brown-900/40'

          return (
            <li key={i} className="py-3 border-b border-brown-900/5 last:border-0">
              <div className="flex justify-between items-center mb-2">
                <span className="font-bold text-brown-900">{item.asset_class}</span>
                <span className={`uppercase tracking-widest font-bold ${color}`}>
                  {item.action}
                </span>
              </div>
              <div className="flex justify-between text-brown-900/60 mb-2">
                <span>Current: {(item.current_allocation * 100).toFixed(1)}%</span>
                <span>Target: {(item.target_allocation * 100).toFixed(1)}%</span>
              </div>
              {item.action !== 'Hold' && (
                <div className="text-right font-sans text-sm text-brown-900">
                  {isBuy ? '+' : '-'}
                  {formatCurrency(item.amount)}
                </div>
              )}
              {/* Visual Drift Bar */}
              <div className="relative h-1 bg-brown-900/5 rounded-full mt-2 overflow-hidden">
                {/* Target Marker */}
                <div
                  className="absolute top-0 bottom-0 w-0.5 bg-brown-900/30 z-10"
                  style={{ left: `${item.target_allocation * 100}%` }}
                />
                {/* Current Bar */}
                <div
                  className={`absolute top-0 bottom-0 rounded-full ${Math.abs(item.drift) > 0.05 ? 'bg-red-400' : 'bg-green-400'}`}
                  style={{
                    left: 0,
                    width: `${item.current_allocation * 100}%`,
                  }}
                />
              </div>
            </li>
          )
        })}
      </ul>
    </Card>
  )
}
