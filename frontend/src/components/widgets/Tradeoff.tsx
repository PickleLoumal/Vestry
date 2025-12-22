import React from 'react'
import { TrendingUp, TrendingDown, AlertTriangle, CheckCircle, XCircle } from 'lucide-react'
import { cn } from '../../lib/utils'

interface TradeoffProps {
  verdict: 'approve' | 'caution' | 'reject'
  verdict_label: string
  bull_factors: string[]
  bear_factors: string[]
  concentration_pct?: number | null
  opportunity_cost?: number | null
  runway_post?: number | null
  currency?: string
}

const verdictConfig = {
  approve: {
    icon: CheckCircle,
    bg: 'bg-emerald-50',
    border: 'border-emerald-200',
    text: 'text-emerald-700',
    iconColor: 'text-emerald-500',
  },
  caution: {
    icon: AlertTriangle,
    bg: 'bg-amber-50',
    border: 'border-amber-200',
    text: 'text-amber-700',
    iconColor: 'text-amber-500',
  },
  reject: {
    icon: XCircle,
    bg: 'bg-red-50',
    border: 'border-red-200',
    text: 'text-red-700',
    iconColor: 'text-red-500',
  },
}

export const Tradeoff: React.FC<TradeoffProps> = ({
  verdict,
  verdict_label,
  bull_factors,
  bear_factors,
  concentration_pct,
  opportunity_cost,
  runway_post,
  currency = 'HKD',
}) => {
  const config = verdictConfig[verdict] || verdictConfig.caution
  const VerdictIcon = config.icon

  return (
    <div className="mt-6 border border-[#D3C7AD]/30 rounded-xl overflow-hidden bg-[#FDFBF7]">
      {/* Verdict Header */}
      <div className={cn('px-5 py-3 flex items-center gap-3', config.bg, config.border, 'border-b')}>
        <VerdictIcon className={cn('w-5 h-5', config.iconColor)} />
        <span className={cn('text-sm font-bold uppercase tracking-wider', config.text)}>
          {verdict_label}
        </span>
      </div>

      {/* Key Metrics Row */}
      {(concentration_pct || opportunity_cost || runway_post) && (
        <div className="px-5 py-4 border-b border-[#D3C7AD]/20 flex flex-wrap gap-6">
          {concentration_pct !== null && concentration_pct !== undefined && (
            <div>
              <div className="text-[8px] font-mono text-[#28374A]/40 uppercase tracking-widest mb-0.5">
                Concentration
              </div>
              <div className={cn(
                'text-lg font-serif',
                concentration_pct > 20 ? 'text-red-600' : 'text-[#28374A]'
              )}>
                {concentration_pct.toFixed(1)}%
              </div>
            </div>
          )}
          {opportunity_cost !== null && opportunity_cost !== undefined && (
            <div>
              <div className="text-[8px] font-mono text-[#28374A]/40 uppercase tracking-widest mb-0.5">
                10yr Opportunity Cost
              </div>
              <div className="text-lg font-serif text-[#28374A]">
                {currency} {opportunity_cost.toLocaleString()}
              </div>
            </div>
          )}
          {runway_post !== null && runway_post !== undefined && (
            <div>
              <div className="text-[8px] font-mono text-[#28374A]/40 uppercase tracking-widest mb-0.5">
                Runway After
              </div>
              <div className={cn(
                'text-lg font-serif',
                runway_post < 6 ? 'text-red-600' : runway_post < 12 ? 'text-amber-600' : 'text-[#28374A]'
              )}>
                {runway_post.toFixed(1)} <span className="text-xs text-[#28374A]/40">mo</span>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Bull / Bear Columns */}
      <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-[#D3C7AD]/20">
        {/* Bull Case */}
        <div className="p-5">
          <div className="flex items-center gap-2 mb-4">
            <TrendingUp className="w-4 h-4 text-emerald-500" />
            <span className="text-[10px] font-mono text-emerald-600 uppercase tracking-widest font-bold">
              Bull Case
            </span>
          </div>
          {bull_factors.length > 0 ? (
            <ul className="space-y-2">
              {bull_factors.map((factor, i) => (
                <li key={i} className="flex gap-2 text-sm text-[#28374A]/80">
                  <span className="text-emerald-500 shrink-0">+</span>
                  <span>{factor}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-[#28374A]/40 italic">No supporting factors identified</p>
          )}
        </div>

        {/* Bear Case */}
        <div className="p-5">
          <div className="flex items-center gap-2 mb-4">
            <TrendingDown className="w-4 h-4 text-red-500" />
            <span className="text-[10px] font-mono text-red-600 uppercase tracking-widest font-bold">
              Bear Case
            </span>
          </div>
          {bear_factors.length > 0 ? (
            <ul className="space-y-2">
              {bear_factors.map((factor, i) => (
                <li key={i} className="flex gap-2 text-sm text-[#28374A]/80">
                  <span className="text-red-500 shrink-0">−</span>
                  <span>{factor}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-[#28374A]/40 italic">No risk factors identified</p>
          )}
        </div>
      </div>
    </div>
  )
}

