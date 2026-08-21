import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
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
  const accessibleLabel = `Context window ${usedPercent}% full, ${formatCompactTokens(usage.activeContextTokens)} of ${formatCompactTokens(usage.modelContextWindow)} tokens used`

  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            aria-label={accessibleLabel}
            className={cn(
              'flex size-7 items-center justify-center rounded-full text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/50',
              className
            )}
            >
            <svg viewBox="0 0 18 18" className="size-[18px] -rotate-90" aria-hidden>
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
                stroke="currentColor"
                strokeWidth="2.5"
                strokeLinecap="round"
                strokeDasharray={circumference}
                strokeDashoffset={dashOffset}
              />
            </svg>
          </button>
        </TooltipTrigger>
        <TooltipContent side="top" className="px-4 py-3 text-center text-[13px] leading-5">
          <span className="block text-zinc-500">Context window:</span>
          <span className="block text-zinc-500">{usedPercent}% full</span>
          <span className="mt-0.5 block font-medium text-zinc-900">
            {formatCompactTokens(usage.activeContextTokens)} /{' '}
            {formatCompactTokens(usage.modelContextWindow)} tokens used
          </span>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  )
}
