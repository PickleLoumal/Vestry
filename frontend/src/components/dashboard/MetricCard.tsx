import { Card } from '../ui'
import { cn } from '../../lib/utils'

export interface MetricCardProps {
  label: string
  value: string
  subtitle?: string
  valueClassName?: string
  indicator?: 'critical' | 'warning' | 'safe' | 'none'
}

export function MetricCard({ 
  label, 
  value, 
  subtitle, 
  valueClassName,
  indicator = 'none'
}: MetricCardProps) {
  const indicatorColors = {
    critical: 'bg-red-600',
    warning: 'bg-yellow-500',
    safe: 'bg-green-600',
    none: 'bg-brown-900/10'
  }

  return (
    <Card className="p-6 relative overflow-hidden">
      {indicator !== 'none' && (
        <div className={cn(
          'absolute top-0 left-0 w-1 h-full',
          indicatorColors[indicator]
        )} />
      )}
      <div className="text-[10px] font-mono uppercase tracking-widest text-brown-900/40 mb-3">
        {label}
      </div>
      <div className={cn('text-3xl font-serif text-brown-900', valueClassName)}>
        {value}
      </div>
      {subtitle && (
        <div className="text-[10px] font-mono text-brown-900/50 mt-2">
          {subtitle}
        </div>
      )}
    </Card>
  )
}

