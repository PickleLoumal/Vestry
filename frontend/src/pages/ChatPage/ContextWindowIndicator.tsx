import { cn } from '@/lib/utils'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { ContextWindowUsage } from './types'

interface ContextWindowIndicatorProps {
  usage: ContextWindowUsage
  className?: string
}

const formatCompactTokens = (tokens: number): string => {
  const value = Math.max(0, Math.round(tokens))
  if (value >= 1_000_000) {
    const millions = value / 1_000_000
    return `${millions >= 10 ? Math.round(millions) : Number(millions.toFixed(1))}m`
  }
  if (value >= 1_000) return `${Math.round(value / 1_000)}k`
  return String(value)
}

export function ContextWindowIndicator({ usage, className }: ContextWindowIndicatorProps) {
  const usedPercent = Math.min(
    100,
    Math.max(0, Math.round((usage.activeContextTokens / usage.modelContextWindow) * 100))
  )
  const circumference = 2 * Math.PI * 7
  const dashOffset = circumference * (1 - usedPercent / 100)
  const measurement = {
    provider: 'Last provider usage',
    compaction: 'Estimate after compaction',
    request_estimate: 'Estimated next request',
  }[usage.source]
  const accessibleLabel = `${measurement}, context window ${usedPercent}% full, ${formatCompactTokens(usage.activeContextTokens)} of ${formatCompactTokens(usage.modelContextWindow)} tokens used`

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={accessibleLabel}
          className={cn(
            'flex size-7 items-center justify-center rounded-full text-subtle transition-colors hover:bg-control-hover hover:text-secondary-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle/50',
            className
          )}
        >
          <svg viewBox="0 0 18 18" className="size-[14px] -rotate-90" aria-hidden>
            <title>Context window usage</title>
            <circle
              cx="9"
              cy="9"
              r="7"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.5"
              className="opacity-20"
            />
            <circle
              cx="9"
              cy="9"
              r="7"
              fill="none"
              stroke={usedPercent > 80 ? 'var(--destructive)' : 'var(--primary)'}
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeDasharray={circumference}
              strokeDashoffset={dashOffset}
              className="transition-all duration-500"
            />
          </svg>
        </button>
      </TooltipTrigger>
      <TooltipContent side="top" className="text-center leading-5 normal-nums">
        <span className="block text-muted-foreground">{measurement}</span>
        <span className="block text-muted-foreground">{usedPercent}% full</span>
        <span className="mt-0.5 block text-foreground">
          {formatCompactTokens(usage.activeContextTokens)} /{' '}
          {formatCompactTokens(usage.modelContextWindow)} tokens used
        </span>
      </TooltipContent>
    </Tooltip>
  )
}
