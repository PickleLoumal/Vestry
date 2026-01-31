import React from 'react'
import { cn, formatCurrency } from '../../lib/utils'
import type { StatCardWidget } from './types'
import { TrendingUp, TrendingDown, Minus } from 'lucide-react';

export const StatCard: React.FC<StatCardWidget> = ({
  title,
  value,
  unit,
  subtitle,
  trend,
  trend_value,
  status = 'ok',
}) => {
  const trendIcon = {
    up: <TrendingUp className="w-2.5 h-2.5" />,
    down: <TrendingDown className="w-2.5 h-2.5" />,
    neutral: <Minus className="w-2.5 h-2.5" />,
  }

  const formatValue = (val: string | number) => {
    if (typeof val === 'number') {
      if (unit === 'HKD') return formatCurrency(val)
      return val.toLocaleString()
    }
    return val
  }

  return (
    <div className="flex flex-col min-w-[140px] group py-2">
      {/* Label */}
      <div className="flex justify-between items-center mb-2">
        <span className="text-[9px] font-medium uppercase tracking-[0.2em] text-[#999] group-hover:text-black transition-colors">
          {title}
        </span>
      </div>
      
      {/* Value */}
      <div className="flex items-baseline gap-2">
        <span className="text-2xl text-black tracking-tight leading-none">
          {formatValue(value)}
        </span>
        {unit && unit !== 'HKD' && (
          <span className="text-[9px] font-medium text-[#AAA] uppercase tracking-[0.2em]">{unit}</span>
        )}
      </div>

      {/* Meta (Subtitle / Trend) */}
      {(subtitle || trend) && (
        <div className="flex items-center gap-3 mt-2">
          {trend && (
            <div className={cn(
              "flex items-center gap-1 text-[10px] font-medium tabular-nums leading-none",
              trend === 'up' ? "text-emerald-700" : 
              trend === 'down' ? "text-red-700" : 
              "text-[#AAA]"
            )}>
              {trendIcon[trend]}
              {trend_value}
            </div>
          )}
          
          {subtitle && (
            <span className="text-[10px] text-[#888] leading-none font-normal italic">
              {subtitle}
            </span>
          )}
        </div>
      )}
    </div>
  )
}
